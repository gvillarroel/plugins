#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["Pillow>=11,<13", "playwright>=1.51,<2"]
# ///
"""Build, audit and render narrated tours of already captured website screenshots."""
import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from PIL import Image
from inspect_focus import browser_path
from local_scene import open_local_scene
from tour_outputs import check_outputs

SKILL = Path(__file__).resolve().parent.parent
BUILD_FILES = ('tour.json', 'tour.js', 'website-tour.js', 'focus.js', 'index.html', 'preview.html')


def read(path): return json.loads(path.read_text(encoding='utf-8-sig'))
def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=True) + '\n', encoding='utf-8')
def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()
def stable(data): return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
def probe(path): return json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)], text=True))
def finite(value): return type(value) in [int, float] and math.isfinite(value)


class ArticleReader(HTMLParser):
    """Read saved HTML as text only. Never run scripts or request external assets."""
    void = set("area base br col embed hr img input link meta param source track wbr".split())
    ignored = set("script style noscript template svg nav aside footer form button iframe dialog".split())
    paragraphs = set("h1 h2 h3 h4 h5 h6 p li dt dd tr caption figcaption blockquote pre".split())
    containers = set("main article section div header body table figure".split())

    def __init__(self):
        super().__init__()
        self.stack = []
        self.blocks = []
        self.parts = []
        self.title = ""
        self.language = ""
        self.article = 0
        self.kind = "text"

    def flush(self):
        text = " ".join("".join(self.parts).split())
        if text:
            _, hidden, main, article = self.stack[-1] if self.stack else ("", False, False, 0)
            if not hidden:
                self.blocks.append({"kind": self.kind, "text": text, "main": main, "article": article})
        self.kind, self.parts = "text", []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "html":
            self.language = attrs.get("lang") or ""
        _, hidden, main, article = self.stack[-1] if self.stack else ("", False, False, 0)
        role = (attrs.get("role") or "").lower()
        style = re.sub(r"\s+", "", attrs.get("style") or "").lower()
        hidden = (hidden or tag in self.ignored or "hidden" in attrs
                  or (attrs.get("aria-hidden") or "").lower() == "true"
                  or role in {"navigation", "contentinfo", "complementary", "dialog"}
                  or "display:none" in style or "visibility:hidden" in style)
        if not hidden:
            if tag in self.paragraphs or tag in self.containers:
                self.flush()
            if tag in self.paragraphs:
                self.kind = tag
            if tag == "article" or role == "article":
                self.article += 1
                article = self.article
            main = main or tag == "main" or role == "main"
            if tag == "br":
                self.parts.append(" ")
            if tag in {"td", "th"} and "".join(self.parts).strip():
                self.parts.append(" | ")
        if tag not in self.void:
            self.stack.append((tag, hidden, main, article))

    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1, -1, -1):
            if self.stack[i][0] == tag:
                if not self.stack[-1][1] and (tag in self.containers or tag in self.paragraphs):
                    self.flush()
                del self.stack[i:]
                break

    def handle_data(self, data):
        if self.stack and self.stack[-1][1]:
            return
        if self.stack and self.stack[-1][0] == "title":
            self.title += data
        elif not any(s[0] == "head" for s in self.stack):
            self.parts.append(data)


def article_text(path):
    raw = path.read_bytes()
    parser = ArticleReader()
    parser.feed(raw.decode("utf-8-sig"))
    parser.close()
    parser.flush()
    blocks = parser.blocks
    scope = "document"
    if any(b["main"] for b in blocks):
        blocks = [b for b in blocks if b["main"]]
        scope = "main"
    elif any(b["article"] for b in blocks):
        blocks = [b for b in blocks if b["article"]]
        scope = "article"
    if not blocks:
        raise ValueError("No static article text found. Use a saved document containing the rendered text.")
    heading = None
    for i, block in enumerate(blocks, 1):
        del block["main"]
        block["id"] = i
        if block["kind"].startswith("h"):
            heading = i
        elif heading and blocks[heading-1]["article"] == block["article"]:
            block["headingBlock"] = heading
    return {"articleSha256": hashlib.sha256(raw).hexdigest(), "title": " ".join(parser.title.split()),
            "language": parser.language, "scope": scope, "blocks": blocks}


def inspect_article(path, max_chars=5000, start_block=1, offset=0):
    article = article_text(path)
    blocks = article.pop("blocks")
    if type(max_chars) is not int or max_chars < 1 or type(start_block) is not int or not 1 <= start_block <= len(blocks):
        raise ValueError("Choose a positive text budget and a one-based block number present in the article.")
    if type(offset) is not int or not 0 <= offset < len(blocks[start_block-1]["text"]):
        raise ValueError("Choose a character offset inside the selected block.")
    remaining = min(12000, max_chars)
    selected = []
    continuation = 0
    for block in blocks[start_block-1:]:
        text = block["text"][offset:]
        if len(text)>remaining and selected:
            break  # Keep a complete paragraph for the next request.
        if len(text)>remaining:
            continuation = offset+remaining
        selected.append({**block, "text": text[:remaining], "partial": bool(offset or continuation)})
        remaining -= len(text)
        if continuation:
            break
        offset = 0
    last = selected[-1]
    next_block = last["id"] if continuation else last["id"]+1 if last["id"] < len(blocks) else None
    return {**article, "blocks": selected, "blockCount": len(blocks), "maxChars": min(max_chars, 12000),
            "truncated": next_block is not None, "nextBlock": next_block, "nextOffset": continuation,
            "textScope": "Saved HTML only. Verify the captured state and CSS visibility before narration."}


def canvas_size(story):
    width, height = story.get('width', 1920), story.get('height', 1080)
    if ('width' in story) != ('height' in story) or any(type(n) is not int or n < 2 or n % 2 for n in (width, height)):
        raise ValueError('Specify both width and height as positive, even pixel dimensions.')
    return width, height


def theme_audit(crop):
    sample = crop.resize((120, 80))
    pixels = sample.get_flattened_data() if hasattr(sample, "get_flattened_data") else sample.getdata()
    count = len(pixels)
    dark = sum(max(p) - min(p) <= 40 and max(p) <= 105 for p in pixels) / count
    light = sum(min(p) >= 180 for p in pixels) / count
    if dark > .4 and dark > light * 2:
        raise ValueError('Screenshot region appears to use a dark theme. Select the native light theme and recapture; do not recolor website pixels.')
    return {'method': 'sampled-neutral-background', 'darkFraction': round(dark, 4), 'lightFraction': round(light, 4), 'likelyDark': False, 'scope': 'A dark-UI regression heuristic, not certification of the native theme setting.'}


def owned(root, value):
    path = (root / value).resolve()
    if not path.is_relative_to(root.resolve()): raise ValueError('Keep screenshot, audio and generated paths inside the project.')
    return path


def source_paths(project, story):
    if 'articleHtml' in story['source']:
        yield owned(project, story['source']['articleHtml'])
    for scene in story['scenes']:
        yield owned(project, scene['capture'])
        if scene.get('audio'):
            yield owned(project, scene['audio'])


def build(project, story_path):
    project = project.resolve(); story = read(story_path); fps = story.get('fps', 30)
    width, height = canvas_size(story)
    if fps not in [24, 25, 30, 60]: raise ValueError('Use 24, 25, 30 or 60 fps.')
    scenes = story.get('scenes'); ids = set()
    if not scenes or not isinstance(story.get('source'), dict) or not story['source']:
        raise ValueError('Supply scenes and truthful screenshot source/provenance.')
    if story['source'].get('theme', 'light') != 'light': raise ValueError('Use the native light theme for website screenshots and record theme: light.')
    source = story['source']
    article = None
    if 'articleHtml' in source:
        article = article_text(owned(project, source['articleHtml']))
        if source.get('articleSha256', article['articleSha256']) != article['articleSha256']:
            raise ValueError('The saved article changed. Inspect it again before selecting excerpts.')
        source['articleSha256'] = article['articleSha256']
    for scene in scenes:
        if not re.fullmatch('[a-z0-9]+(?:-[a-z0-9]+)*', scene['id']) or scene['id'] in ids: raise ValueError('Use unique stable scene IDs.')
        if not isinstance(scene.get('cut', False), bool): raise ValueError('Scene cut must be true or false.')
        ids.add(scene['id']); capture = owned(project, scene['capture'])
        with Image.open(capture) as im:
            scene['width'], scene['height'] = im.size
            region = scene.get('region', [0, 0, im.width, im.height]); scene['region'] = region
            if len(region) != 4 or not all(finite(v) for v in region) or not (0 <= region[0] < region[2] <= im.width and 0 <= region[1] < region[3] <= im.height): raise ValueError('Crop must stay within the actual screenshot: ' + scene['id'])
            crop = im.crop(tuple(region)).convert('RGB')
            if max(high - low for low, high in crop.getextrema()) < 15: raise ValueError('Screenshot region has no meaningful visible content: ' + scene['id'])
            scene['themeAudit'] = theme_audit(crop)
        scene['captureSha256'] = sha(capture)
        duration = scene.get('duration', 0)
        if not finite(duration) or not 0 < duration <= 180: raise ValueError('Scene duration must be finite and above zero, up to 180 seconds.')
        scene['frames'] = math.ceil(duration * fps - 1e-7); scene['duration'] = scene['frames'] / fps
        scene['scale'] = scene.get('scale', 1.8)
        if not finite(scene['scale']) or not .2 <= scene['scale'] <= 4: raise ValueError('Choose a readable screenshot scale between 0.2 and 4.')
        previous = -1
        for cue in scene.get('cues', []):
            if not finite(cue.get('at')) or not 0 <= cue['at'] < scene['duration'] or cue['at'] <= previous: raise ValueError('Use ordered scene-local cue times inside the scene.')
            if 'sourceBlock' in cue or 'excerpt' in cue:
                number, excerpt = cue.get('sourceBlock'), cue.get('excerpt')
                if not article or type(number) is not int or not 1 <= number <= len(article['blocks']):
                    raise ValueError('Select a sourceBlock from the saved source.articleHtml file.')
                excerpt = ' '.join(excerpt.split()) if isinstance(excerpt, str) else ''
                text = article['blocks'][number-1]['text']
                # A substring of a signed number is not an exact measurement.
                start = r'(?<![\w.,+−-])' if excerpt and excerpt[0].isdigit() else r'(?<!\w)'
                if not excerpt or not re.search(start + re.escape(excerpt) + r'(?!\w|[.,]\d)', text):
                    raise ValueError(f'Excerpt does not match article block {number}. Keep a paraphrase in phrase.')
            previous = cue['at']; target = scene['targets'][cue['target']]; b = target['box']; port = target['port']
            if len(b) != 4 or not all(finite(v) for v in b) or min(b[2:]) <= 0 or len(port) != 2 or not all(finite(v) for v in port): raise ValueError('Use source-pixel [x,y,width,height] controls and adjacent [x,y] ports.')
            if b[0] < region[0] or b[1] < region[1] or b[0] + b[2] > region[2] or b[1] + b[3] > region[3]: raise ValueError('A spoken control is cut by its selected screenshot region: ' + cue['target'])
        if previous < 0: raise ValueError('Each scene needs at least one semantic cue.')
        # The camera considers the next target as soon as its pan window starts.
        # Never let a third cue preempt the first while it is still being spoken.
        pan = scene.get('panSeconds', 1.6)
        if not finite(pan) or pan <= 0:
            raise ValueError('Use positive, finite panSeconds for camera travel.')
        if len(scene['cues']) > 1:
            gap = min(b['at'] - a['at'] for a,b in zip(scene['cues'],scene['cues'][1:]))
            scene['panSeconds'] = min(pan, gap - min(1/fps, gap/4))
        if scene.get('audio'):
            audio = owned(project, scene['audio']); p = probe(audio)
            if not any(s['codec_type'] == 'audio' for s in p['streams']): raise ValueError('Narration input has no audio stream.')
            observed = float(p['format']['duration']); lead = scene.get('audioLead', 0)
            if lead < 0 or lead + observed > scene['duration'] + .001: raise ValueError('Measured speech exceeds its scene. Extend the duration instead of cutting speech.')
            scene['audioSha256'] = sha(audio); scene['observedAudioSeconds'] = observed
    story['fps'] = fps; story['duration'] = sum(s['duration'] for s in scenes)
    check_outputs([story_path, *source_paths(project, story)], [project / name for name in BUILD_FILES])
    project.mkdir(parents=True, exist_ok=True); save(project / 'tour.json', story)
    (project / 'tour.js').write_text('window.WEBSITE_STORY=' + json.dumps(story, ensure_ascii=True) + ';', encoding='utf-8')
    shutil.copyfile(SKILL / 'assets/runtime/website-tour.js', project / 'website-tour.js')
    shutil.copyfile(SKILL / 'assets/runtime/focus.js', project / 'focus.js')
    (project / 'index.html').write_text(f'<!doctype html><html><meta charset="utf-8"><style>html,body{{margin:0;background:white;width:100%;height:100%;overflow:hidden}}svg{{display:block;width:100vw;height:100vh}}</style><svg id="stage" viewBox="0 0 {width} {height}" role="img" aria-label="Guided original website screenshots"></svg><script src="tour.js"></script><script src="focus.js"></script><script src="website-tour.js"></script></html>', encoding='utf-8')
    # A portable preview uses the same pure renderer and supplied audio clips.
    preview = '''<!doctype html><meta charset="utf-8"><style>body{margin:0;background:#fff;font:16px Arial}iframe{width:100vw;height:calc(100vh - 60px);border:0}footer{display:flex;gap:12px;align-items:center;padding:12px}input{flex:1}</style><iframe src="index.html"></iframe><footer><button id="play">Play</button><input id="seek" type="range" min="0" step="0.01"><output></output></footer><script src="tour.js"></script><script>const frame=document.querySelector('iframe'),seek=document.querySelector('#seek'),out=document.querySelector('output'),audios=WEBSITE_STORY.scenes.map(s=>s.audio?new Audio(s.audio):null);seek.max=WEBSITE_STORY.duration;let playing=false,time=0,old=0;function paint(){frame.contentWindow.renderAt(time);out.value=time.toFixed(2)+' / '+WEBSITE_STORY.duration.toFixed(2);seek.value=time;let t=time,i=0;while(i<WEBSITE_STORY.scenes.length-1&&t>=WEBSITE_STORY.scenes[i].duration){t-=WEBSITE_STORY.scenes[i].duration;i++}audios.forEach((a,n)=>{if(!a)return;let at=t-(WEBSITE_STORY.scenes[i].audioLead||0);if(n===i&&at>=0&&at<a.duration&&playing){if(Math.abs(a.currentTime-at)>.12)a.currentTime=at;if(a.paused)a.play()}else a.pause()})}seek.oninput=()=>{time=+seek.value;paint()};document.querySelector('#play').onclick=()=>{playing=!playing;document.querySelector('#play').textContent=playing?'Pause':'Play';if(!playing)audios.forEach(a=>a?.pause())};frame.onload=()=>frame.contentWindow.ready.then(paint);function tick(now){if(playing){time=Math.min(+seek.max,time+(now-old)/1000);paint();if(time===+seek.max){playing=false;audios.forEach(a=>a?.pause())}}old=now;requestAnimationFrame(tick)}requestAnimationFrame(tick);</script>'''
    (project / 'preview.html').write_text(preview, encoding='utf-8')
    return {'ok': True, 'scenes': len(scenes), 'duration': story['duration'], 'fps': fps}


def encode_clip(page, index, scene, fps, clip):
    """Encode an audited renderClip scene, replacing the previous clip only after success."""
    with tempfile.TemporaryDirectory(prefix=".website-clip-", dir=clip.parent) as directory:
        staged = Path(directory) / "scene.mp4"
        # The browser still holds the page while FFmpeg encodes. Bound the
        # decoder, filter and lookahead queues independently of CPU count.
        cmd = ["ffmpeg", "-nostdin", "-y", "-v", "error", "-filter_threads", "1",
               "-f", "image2pipe", "-vcodec", "mjpeg", "-framerate", str(fps), "-threads:v", "1", "-i", "pipe:0",
               "-frames:v", str(scene["frames"]), "-an", "-c:v", "libx264", "-threads:v", "2",
               "-preset", "fast", "-crf", "18", "-x264-params", "rc-lookahead=12:sync-lookahead=0",
               "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(staged)]
        previous = None
        captures = 0
        with tempfile.TemporaryFile() as diagnostics, subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=diagnostics) as proc:
            write_error = None
            try:
                for frame_index in range(scene["frames"]):
                    state = page.evaluate("([i,t])=>renderClip(i,t)", [index, frame_index / fps])
                    if state.get("issues"):
                        raise ValueError(f"Scene failed at frame {frame_index}: {state['issues']}")
                    pose_key = json.dumps(state, sort_keys=True)
                    if pose_key != previous:
                        frame = page.screenshot(type="jpeg", quality=97)
                        previous = pose_key
                        captures += 1
                    proc.stdin.write(frame)
            except OSError as error:
                write_error = error
            except BaseException:
                proc.kill()
                raise
            finally:
                try:
                    proc.stdin.close()
                except OSError as error:
                    write_error = write_error or error
            if proc.wait() or write_error:
                diagnostics.seek(0)
                message = diagnostics.read().decode("utf-8", "replace").strip()
                raise ValueError(message or write_error or "FFmpeg failed to encode the clip.")
        if shutil.which("ffprobe"):
            stream=next(s for s in probe(staged)["streams"] if s["codec_type"]=="video")
            if int(stream["nb_frames"]) != scene["frames"]:
                raise ValueError("Encoded clip frame count differs from its scene clock.")
        staged.replace(clip)
    return captures


def cue_capture(cache, index, cue_index, cue):
    name = re.sub(r'[^a-zA-Z0-9_-]+', '-', cue['target'])[:48]
    return cache / f'{index+1:02}-{cue_index+1:02}-{name}.png'


def render(project, output, report_path, audit_only=False, poster=None):
    from playwright.sync_api import sync_playwright
    project = project.resolve(); story = read(project / 'tour.json'); fps = story['fps']
    width, height = canvas_size(story)
    source = story['source']
    if 'articleHtml' in source and sha(owned(project, source['articleHtml'])) != source.get('articleSha256'):
        raise ValueError('Saved article bytes changed. Recheck excerpts and rebuild the tour.')
    for scene in story['scenes']:
        if sha(owned(project, scene['capture'])) != scene['captureSha256']: raise ValueError('Screenshot bytes changed. Rebuild the tour before rendering.')
        if scene.get('audio') and sha(owned(project, scene['audio'])) != scene['audioSha256']: raise ValueError('Narration bytes changed. Rebuild and remeasure cues before rendering.')
    expected_js = 'window.WEBSITE_STORY=' + json.dumps(story, ensure_ascii=True) + ';'
    if (project / 'tour.js').read_text(encoding='utf-8') != expected_js: raise ValueError('Compiled story differs. Edit source JSON and rebuild the tour.')
    # Validate before cache reuse and before the finally block that writes the report.
    cache = project / 'artifacts/website-render'
    sources = [project / name for name in (*BUILD_FILES, 'story.json')]
    sources.extend(source_paths(project, story))
    # An audit must not replace the movie it was asked to leave untouched.
    destinations = [report_path, poster, output]
    if not audit_only:
        destinations.append(cache / 'clips.txt')
    clips = []
    for i, scene in enumerate(story['scenes']):
        destinations.extend(cue_capture(cache, i, j, cue) for j, cue in enumerate(scene['cues']))
        clip = cache / f'{i+1:02}-{scene["id"]}.mp4'
        clips.append(clip)
        if not audit_only:
            destinations.extend([clip, clip.with_suffix('.json')])
    check_outputs(sources, destinations)
    runtime_key = [sha(Path(__file__)), *[sha(project / name) for name in ['website-tour.js', 'focus.js', 'index.html']]]
    key = stable([story, runtime_key, sha(project / 'tour.js')])
    if not audit_only and output.exists() and report_path.exists():
        prior = read(report_path)
        poster_ok = poster is None or (poster.is_file() and prior.get('poster', {}).get('sha256') == sha(poster))
        if prior.get('key') == key and prior.get('sha256') == sha(output) and poster_ok:
            return {'ok': prior['ok'], 'reused': True, 'output': str(output), 'duration': story['duration']}
    cache.mkdir(parents=True, exist_ok=True)
    report = {'ok': False, 'key': key, 'scenes': [], 'issues': [], 'nativeGoogleVids': False, 'source': story['source'], 'scope': 'Saved original screenshots, supplied semantic boxes/ports, all-frame source checks and actual encoded media. No live browser actions, OCR completeness or independent audio transcript certification.'}
    report.update(fps=fps, width=width, height=height)
    try:
        with sync_playwright() as pw:
            # Keep the raster identical after fading between screenshots and
            # seeking backwards. GPU compositing can round source pixels differently.
            browser = pw.chromium.launch(executable_path=browser_path(), headless=True, args=['--disable-gpu'])
            page = browser.new_page(viewport={'width': width, 'height': height}, device_scale_factor=1)
            page.on('pageerror', lambda e: report['issues'].append(str(e)))
            open_local_scene(page, project / 'index.html', report['issues'])
            page.evaluate('async()=>await window.ready')
            for i, scene in enumerate(story['scenes']):
                checked = page.evaluate('''([i,fps])=>{let issues=[],last=null,maxScaleRate=0,maxPanSpeed=0;const s=WEBSITE_STORY.scenes[i];for(let n=0;n<s.frames;n++){const p=renderClip(i,n/fps);if(p.issues.length&&issues.length<15)issues.push({frame:n,issues:p.issues});if(last){maxScaleRate=Math.max(maxScaleRate,Math.abs(p.camera.k-last.camera.k)*fps);maxPanSpeed=Math.max(maxPanSpeed,Math.hypot(p.camera.x-last.camera.x,p.camera.y-last.camera.y)*fps)}last=p}return{issues,maxScaleRate,maxPanSpeed}}''', [i, fps])
                states = []
                for j, cue in enumerate(scene['cues']):
                    state = page.evaluate('([i,t])=>renderClip(i,t)', [i, cue['at']]); states.append(state)
                    camera, guide = state['camera'], state['guide']
                    x,y = scene['targets'][cue['target']]['port']
                    distance = math.hypot(guide['x']-(x*camera['k']+camera['x']),
                                          guide['y']-(y*camera['k']+camera['y']))
                    if state['target'] != cue['target'] or distance > 1:
                        checked['issues'].append({'kind':'spoken-guide-off-target', 'target':cue['target'],
                                                  'at':cue['at'], 'distancePx':round(distance,3)})
                    page.screenshot(path=str(cue_capture(cache, i, j, cue)))
                page.evaluate('([i,t])=>renderClip(i,t)', [i, scene['duration'] / 2]); before = page.screenshot()
                page.evaluate('([i,t])=>renderClip(i,t)', [i, 0]); page.evaluate('([i,t])=>renderClip(i,t)', [i, scene['duration'] / 2])
                if before != page.screenshot(): checked['issues'].append({'kind': 'repeat-seek-differs'})
                item = {'id': scene['id'], 'frames': scene['frames'], 'checks': checked, 'cueStates': states,
                        'capture': scene['capture'], 'captureSha256': scene['captureSha256'], 'region': scene['region'],
                        'evidence': [{**cue, 'box': scene['targets'][cue['target']]['box']} for cue in scene['cues']]}
                report['scenes'].append(item)
                if checked['issues']: report['issues'].append(scene['id'] + ': ' + json.dumps(checked['issues']))
                clip = clips[i]; receipt = clip.with_suffix('.json')
                clip_key = stable([scene, story['scenes'][i-1] if i else None, runtime_key, fps, width, height])
                if not audit_only and not report['issues']:
                    reused = clip.exists() and receipt.exists() and read(receipt).get('key') == clip_key and read(receipt).get('sha256') == sha(clip)
                    if not reused:
                        captures = encode_clip(page, i, scene, fps, clip)
                        save(receipt, {'key': clip_key, 'sha256': sha(clip), 'capturedFrames': captures})
                    item['clipReused'] = reused; item['clip'] = str(clip)
                    print(json.dumps({'scene': scene['id'], 'frames': scene['frames'], 'reused': reused}), flush=True)
            if poster:
                # Prefer a complete actual community/control reading pose.
                i = min(1, len(story['scenes']) - 1); page.evaluate('([i,t])=>renderClip(i,t)', [i, story['scenes'][i]['cues'][0]['at'] + .4])
                poster.parent.mkdir(parents=True, exist_ok=True); page.screenshot(path=str(poster))
                report['poster'] = {'path': str(poster), 'sha256': sha(poster)}
            browser.close()
        if not audit_only and not report['issues']:
            listing = cache / 'clips.txt'; listing.write_text(''.join("file '" + str(p.resolve()).replace('\\', '/').replace("'", "'\\''") + "'\n" for p in clips), encoding='utf-8')
            has_audio = any(s.get('audio') for s in story['scenes'])
            args = ['ffmpeg', '-y', '-v', 'error', '-filter_complex_threads', '1', '-f', 'concat', '-safe', '0', '-i', str(listing)]
            if has_audio:
                filters = []; audio_index = 1
                for i, s in enumerate(story['scenes']):
                    samples = s['frames'] * 48000 // fps
                    if s.get('audio'):
                        args += ['-i', str(owned(project, s['audio']))]
                        filters.append(f'[{audio_index}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,adelay={round(s.get("audioLead",0)*1000)}:all=1,apad,atrim=end_sample={samples},asetpts=PTS-STARTPTS[a{i}]'); audio_index += 1
                    else: filters.append(f'anullsrc=r=48000:cl=stereo,atrim=end_sample={samples}[a{i}]')
                filters.append(''.join(f'[a{i}]' for i in range(len(story['scenes']))) + f'concat=n={len(story["scenes"])}:v=0:a=1[a]')
                args += ['-filter_complex', ';'.join(filters), '-map', '0:v:0', '-map', '[a]',
                         '-c:v', 'copy', '-c:a', 'aac', '-b:a', '160k']
            else:
                args += ['-c:v', 'copy', '-an']
            output.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".website-export-", dir=output.parent) as directory:
                staged = Path(directory) / "film.mp4"
                subprocess.run(args + ['-movflags', '+faststart', str(staged)], check=True, capture_output=True)
                observed = probe(staged); video = next(s for s in observed['streams'] if s['codec_type'] == 'video')
                if int(video['nb_frames']) != sum(s['frames'] for s in story['scenes']): raise ValueError('Final frame count differs from the actual scene clock.')
                if (video['width'], video['height']) != (width, height): raise ValueError('Final video dimensions differ from the story canvas.')
                subprocess.run(['ffmpeg', '-v', 'error', '-threads:v', '2', '-i', str(staged), '-f', 'null', '-'],
                               check=True, capture_output=True)
                staged.replace(output)
            report.update(output=str(output), sha256=sha(output), frames=int(video['nb_frames']), duration=float(video['duration']), width=width, height=height, audio=has_audio, fullDecode=True)
        report['ok'] = not report['issues']
    except Exception as error:
        report['issues'].append(str(error)); report['ok'] = False
    finally:
        save(report_path, report)
    return {'ok': report['ok'], 'report': str(report_path), 'issues': report['issues'], 'duration': story['duration'], 'output': str(output) if not audit_only else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__); sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('inspect', help='Extract static article text from a saved UTF-8 HTML file without loading a browser.')
    p.add_argument('--html', type=Path, required=True)
    p.add_argument('--max-chars', type=int, default=5000)
    p.add_argument('--start-block', type=int, default=1)
    p.add_argument('--offset', type=int, default=0)
    p = sub.add_parser('build'); p.add_argument('--project', type=Path, required=True); p.add_argument('--story', type=Path, required=True)
    p = sub.add_parser('render'); p.add_argument('--project', type=Path, required=True); p.add_argument('--output', type=Path, required=True); p.add_argument('--report', type=Path, required=True); p.add_argument('--audit-only', action='store_true'); p.add_argument('--poster', type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'inspect':
            print(json.dumps(inspect_article(args.html, args.max_chars, args.start_block, args.offset), ensure_ascii=True))
            return 0
        result = build(args.project, args.story) if args.command == 'build' else render(args.project, args.output, args.report, args.audit_only, args.poster)
        print(json.dumps(result)); return 0 if result['ok'] else 2
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as error:
        print(json.dumps({'ok': False, 'error': str(error)})); return 2


if __name__ == '__main__': raise SystemExit(main())
