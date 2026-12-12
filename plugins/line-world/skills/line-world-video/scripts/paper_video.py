#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pymupdf>=1.26,<2", "playwright>=1.51,<2", "pillow>=11,<13"]
# ///
"""Cache real PDF page captures, compile a paper tour, audit and render exact clocks."""
from __future__ import annotations
import argparse, hashlib, json, math, re, shutil
from pathlib import Path
import pymupdf
from tour_outputs import OutputConflict, check_outputs

RESOURCE = Path(__file__).resolve().parent.parent / "assets/paper-video"
BUILD_FILES = ("index.html", "paper-motion.js", "paper.js", "story.js", "timing.json", "attribution.json")

def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))

def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")

def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def page_bounds(page, coordinates):
    """Map PyMuPDF text geometry to the displayed, rotated capture in PDF points."""
    box = pymupdf.Rect(coordinates[:4]) * page.rotation_matrix
    return [round(v, 3) for v in box]

def extracted_text(page, box):
    """Preserve source order and signs when collecting words inside a selected region."""
    x,y,r,b = box
    return " ".join(word for left,top,right,bottom,word in page["words"]
                    if x <= (left+right)/2 <= r and y <= (top+bottom)/2 <= b)

def cue_page(scene, cue):
    return next((shot["page"] for shot in reversed(scene.get("shots", []))
                 if shot["at"] <= cue["at"]), scene["page"])

def scene_evidence(scene):
    return [{**cue,"page":cue_page(scene,cue),"rect":scene["targets"][cue["target"]]}
            for cue in scene["cues"]]

def verify_files(project, manifest):
    if digest(project/"source.pdf") != manifest["pdfSha256"]:
        raise ValueError("The source PDF changed. Prepare it again and review all evidence.")
    for page in manifest["pages"]:
        image=(project/page["image"]).resolve()
        if not image.is_relative_to(project.resolve()) or digest(image) != page["sha256"]:
            raise ValueError("A captured page changed. Prepare the PDF again before building.")

def compiled_story(story, project):
    pages=(project/"paper.json").read_text(encoding="utf-8")
    return "window.PAPER_STORY="+json.dumps(story,ensure_ascii=False)+";\nwindow.PAPER_PAGES="+pages+";\n"

def finite(value):
    return not isinstance(value, bool) and isinstance(value, (int,float)) and math.isfinite(value)

def rect(value, bounds):
    if not isinstance(value, list) or len(value)!=4 or not all(map(finite,value)):
        raise ValueError("Regions must be four finite PDF-point coordinates.")
    x,y,r,b=value
    if x<0 or y<0 or r<=x or b<=y or r>bounds[0] or b>bounds[1]:
        raise ValueError("Region exceeds the original PDF page or has no area.")

def validate_camera(value):
    if not isinstance(value,dict): raise ValueError("Camera settings must be an object.")
    if value.get("mode","pan") not in ("pan","static"): raise ValueError("Use pan or static camera mode; per-cue zoom pulses are not supported.")
    ranges={"zoom":(1,2.5),"enterSeconds":(1.8,12),"travelSeconds":(1.4,12),"minTravelSeconds":(1.2,8),"minHoldSeconds":(.8,12),"safeInset":(24,150),"maxPanSpeed":(100,800)}
    for key,val in value.items():
        if key=="mode":continue
        if key not in ranges or not finite(val) or not ranges[key][0]<=val<=ranges[key][1]: raise ValueError("Invalid or abrupt camera setting: "+key)
    if (value.get('zoom',1.3)-1)*1.875/value.get('enterSeconds',2.6)>.35: raise ValueError("Slow the camera entry for this zoom factor.")

def validate(story, manifest):
    if not finite(story.get("fps",30)) or not 1<=story.get("fps",30)<=120:
        raise ValueError("Frame rate must be a finite number between 1 and 120.")
    source=story.get("source",{})
    if not source.get("license") or not (source.get("url") or source.get("file")):
        raise ValueError("Record the paper URL or local file, version and reviewed reuse license.")
    if not source.get("url") and source["file"] not in ("source.pdf", manifest.get("sourceName")):
        raise ValueError("Use the captured PDF filename for local attribution.")
    if source.get("pdfSha256",manifest["pdfSha256"]) != manifest["pdfSha256"]:
        raise ValueError("The story identifies a different source PDF.")
    if not story["source"].get("version") or not story.get("scenes"):
        raise ValueError("A pinned paper version and at least one scene are required.")
    pages={p["page"]:p for p in manifest["pages"]};ids=set()
    for s in story["scenes"]:
        if not isinstance(s.get("id"),str) or not s["id"].strip() or s["id"] in ids:
            raise ValueError("Scene IDs must be unique nonempty strings.")
        ids.add(s["id"])
        if s.get("layout") not in ("paper","table-side","table-stack"):
            raise ValueError("Unknown paper layout.")
        validate_camera(s.get("camera",{}))
        if s.get("emphasis","margin") not in ("margin","none"): raise ValueError("Use margin emphasis or none; ink must not frame through source content.")
        if s["page"] not in pages: raise ValueError("Capture each requested PDF page first.")
        if not finite(s.get("duration")) or s["duration"]<=1: raise ValueError("Scene duration must exceed one second.")
        bounds=pages[s["page"]]["size"];rect(s["view"],bounds)
        if not isinstance(s.get("targets"),dict) or not s["targets"]:
            raise ValueError("Supply named focus targets from the captured pages.")
        for r in s.get("avoid",[]): rect(r,bounds)
        last=-1
        for c in s.get("cues",[]):
            if c.get("target") not in s["targets"]: raise ValueError("Focus target must identify a source region.")
            if not finite(c.get("at")) or not 0<=c["at"]<s["duration"] or c["at"]<=last:
                raise ValueError("Cues must be strictly ordered and remain inside the measured scene.")
            last=c["at"]
        if s.get("entry"):
            e=s["entry"]
            if e["page"] not in pages: raise ValueError("Capture the entry page first.")
            rect(e["view"],pages[e["page"]]["size"])
        last_cut=0
        for shot in s.get("shots",[]):
            validate_camera(shot.get("camera",{}))
            if not finite(shot.get("at")) or not last_cut<shot["at"]<s["duration"]:
                raise ValueError("Shot changes must be ordered inside the same native scene.")
            last_cut=shot["at"]
            if shot["page"] not in pages: raise ValueError("Capture each shot's original page first.")
            rect(shot["view"],pages[shot["page"]]["size"])
        cuts=[0]+[shot["at"] for shot in s.get("shots",[])]+[s["duration"]]
        if any(not any(a<=c["at"]<b for c in s.get("cues",[])) for a,b in zip(cuts,cuts[1:])):
            raise ValueError("Every paper shot needs a focus cue inside its interval.")
        used=set()
        for c in s["cues"]:
            page=pages[cue_page(s,c)]
            box=s["targets"][c["target"]]
            used.add(c["target"])
            rect(box,page["size"])
            if c.get("view"): rect(c["view"],page["size"])
            if "excerpt" in c:
                quote=" ".join(c["excerpt"].split()) if isinstance(c["excerpt"],str) else ""
                text=" ".join(extracted_text(page,box).split())
                start=r"(?<![\w.,+−-])" if quote and quote[0].isdigit() else r"(?<!\w)"
                if not quote or not re.search(start+re.escape(quote)+r"(?!\w|[.,]\d)",text):
                    raise ValueError(f"Excerpt does not match target {c['target']} on page {page['page']}.")
        for name in set(s["targets"])-used:
            rect(s["targets"][name],bounds)
        if not s.get("chart") and any(c.get("guide")=="chart" for c in s["cues"]):
            raise ValueError("A chart guide needs a chart.")
        if s.get("chart"):
            ch=s["chart"];cols=ch["columns"];rows=ch["rows"]
            if not cols or not rows or len({r["id"] for r in rows})!=len(rows):
                raise ValueError("Chart rows and columns need stable identities.")
            for row in rows:
                if len(row["values"])!=len(cols) or not all(finite(v) and 0<=v<=100 for v in row["values"]):
                    raise ValueError("Percentage charts need one exact 0-100 value per column.")
            for c in s.get("cues",[]):
                if type(c.get("column",0)) is not int or not 0<=c.get("column",0)<len(cols):
                    raise ValueError("Cue column is outside the table.")
                if c.get("guide")=="chart" and c.get("row",c["target"]) not in {r["id"] for r in rows}:
                    raise ValueError("A chart guide must identify its source row.")
    return story

def prepare(pdf, project, pages, dpi):
    if not 120<=dpi<=450: raise ValueError("Use capture resolution between 120 and 450 DPI.")
    with pymupdf.open(pdf) as doc:
        if not pages or any(type(n) is not int or not 1<=n<=len(doc) for n in pages):
            raise ValueError("Page number is outside the PDF.")
        if doc.needs_pass:
            raise ValueError("Prepare an accessible copy of the PDF.")
    assets=project/"pages"
    target=project/"source.pdf"
    previous=read(project/"paper.json") if (project/"paper.json").exists() else {}
    in_place=pdf.resolve()==target.resolve()
    destinations=[project/"paper.json", *(assets/f"page-{n:03}.png" for n in sorted(set(pages)))]
    if not in_place:
        destinations.append(target)
    check_outputs([pdf], destinations)
    preserve_original = in_place and previous.get("sourceInPlace",True)
    copy_pdf = not in_place
    if not in_place and target.exists():
        existing=digest(target)
        preserve_original = previous.get("sourceInPlace",False) or previous.get("pdfSha256")!=existing
        copy_pdf = existing!=digest(pdf)
        if copy_pdf and preserve_original:
            raise OutputConflict("The existing source.pdf is an original or was edited. Choose a new project.")
    project.mkdir(parents=True, exist_ok=True);assets.mkdir(exist_ok=True)
    if copy_pdf: shutil.copyfile(pdf,target)
    sha=digest(target)
    cached={p["page"]:p for p in previous.get("pages",[])} if (
        previous.get("schemaVersion")==2 and previous.get("pdfSha256")==sha and previous.get("dpi")==dpi) else {}
    result=[];reused=0
    with pymupdf.open(target) as doc:
        for n in sorted(set(pages)):
            if not 1<=n<=len(doc): raise ValueError("Page number is outside the PDF.")
            page=doc[n-1];image=assets/f"page-{n:03}.png"
            if n in cached and image.exists() and digest(image)==cached[n]["sha256"]:
                result.append(cached[n]);reused+=1;continue
            page.get_pixmap(dpi=dpi,alpha=False).save(image)
            words=[page_bounds(page,w)+[w[4]] for w in page.get_text("words")]
            result.append({"page":n,"size":[page.rect.width,page.rect.height],"rotation":page.rotation,
                           "image":image.relative_to(project).as_posix(),"sha256":digest(image),"words":words})
    name=previous.get("sourceName",pdf.name) if pdf.resolve()==target.resolve() and previous.get("pdfSha256")==sha else pdf.name
    manifest={"schemaVersion":2,"sourceName":name,"pdfSha256":sha,"dpi":dpi,"pages":result,
              "sourceInPlace":preserve_original}
    write(project/"paper.json",manifest)
    return {"ok":True,"pages":len(result),"reused":reused,"pdfSha256":sha}

def source_paths(project, manifest):
    return [project/"paper.json", project/"source.pdf", *(project/p["image"] for p in manifest["pages"])]


def build(project, story_path):
    manifest=read(project/"paper.json")
    verify_files(project,manifest)
    story=validate(read(story_path),manifest)
    destinations=[project/name for name in BUILD_FILES]
    copy_story=story_path.resolve()!=(project/"story.json").resolve()
    if copy_story:
        destinations.append(project/"story.json")
    check_outputs([story_path, *source_paths(project,manifest)], destinations)
    for name in ("index.html","paper-motion.js","paper.js"):
        shutil.copyfile(RESOURCE/name,project/name)
    (project/"story.js").write_text(compiled_story(story,project),encoding="utf-8")
    if copy_story: write(project/"story.json",story)
    cursor=0;timing=[]
    for s in story["scenes"]:
        frames=math.ceil(s["duration"]*story.get("fps",30)-1e-7)
        duration=frames/story.get("fps",30)
        timing.append({"id":s["id"],"start":cursor,"end":cursor+duration,"duration":duration,"frames":frames})
        cursor+=duration
    write(project/"timing.json",{"clock":"scene-local seconds; measured voice alignment must be recorded separately","duration":cursor,"scenes":timing})
    write(project/"attribution.json",{**story["source"],"pdfSha256":manifest["pdfSha256"],
          "evidence":[{"scene":s["id"],"cues":scene_evidence(s)} for s in story["scenes"]]})
    return {"ok":True,"scenes":len(timing),"duration":cursor,"project":str(project)}

def source_digest(project):
    sha=digest(project/"source.pdf")
    if (project/"paper.json").exists() and read(project/"paper.json")["pdfSha256"] != sha:
        raise ValueError("The source PDF changed. Prepare it again before selecting passages.")
    return sha

def locate_page(project, page_number, text):
    sha=source_digest(project)
    if not isinstance(text,str) or not text.strip():
        raise ValueError("Supply a nonempty source phrase.")
    with pymupdf.open(project/"source.pdf") as doc:
        if not 1<=page_number<=len(doc): raise ValueError("Page number is outside the PDF.")
        page=doc[page_number-1]
        return {"page":page_number,"rotation":page.rotation,"pdfSha256":sha,
                "matches":[page_bounds(page,list(r)) for r in page.search_for(text)]}

def inspect_page(project, page_number, max_chars=5000, start_block=1, offset=0):
    if isinstance(max_chars,bool) or not isinstance(max_chars,int) or max_chars<=0:
        raise ValueError("Inspection needs a positive character budget.")
    requested=max_chars;max_chars=min(max_chars,12000)
    sha=source_digest(project)
    with pymupdf.open(project/"source.pdf") as doc:
        if not 1<=page_number<=len(doc): raise ValueError("Page number is outside the PDF.")
        page=doc[page_number-1];remaining=max_chars;blocks=[]
        raw=[b for b in page.get_text("blocks") if b[6]==0 and b[4].strip()]
        if type(start_block) is not int or not 1<=start_block<=max(1,len(raw)):
            raise ValueError("Select a one-based text block present on this page.")
        if type(offset) is not int or not 0<=offset<(len(raw[start_block-1][4]) if raw else 1):
            raise ValueError("Choose a character offset inside the selected block.")
        continuation=0
        for i,block in enumerate(raw[start_block-1:],start_block):
            text=block[4][offset:]
            if len(text)>remaining and blocks: break
            if len(text)>remaining: continuation=offset+remaining
            value=text[:remaining];remaining-=len(value)
            blocks.append({"id":i,"rect":page_bounds(page,block),"text":value,"partial":bool(offset or continuation)})
            if continuation: break
            offset=0
        last=blocks[-1]["id"] if blocks else 0
        next_block=last if continuation else last+1 if last<len(raw) else None
        return {"page":page_number,"rotation":page.rotation,"pdfSha256":sha,
                "size":[page.rect.width,page.rect.height],"blocks":blocks,"blockCount":len(raw),
                "requestedMaxChars":requested,"maxChars":max_chars,"nextBlock":next_block,
                "nextOffset":continuation,"truncated":next_block is not None,
                "textScope":"Extractable PDF text, not OCR of embedded figures."}

def sample_times(scene, fps):
    times={0, .4, .8, 1.2, scene["duration"]-1/fps}
    for cue in scene["cues"]:
        at=cue["at"]
        times.update((at,at+min(.9,(scene["duration"]-at)/2)))
        if at>.2:
            times.add(at-.16)
    return sorted(times)


def run_browser(project, output, report_path, scenes, render, poster=None, poster_scene=None, poster_at=None):
    from PIL import Image
    from playwright.sync_api import sync_playwright
    from inspect_focus import browser_path
    from local_scene import open_local_scene
    from website_video import encode_clip
    shots=report_path.parent/(report_path.stem+"-frames")
    contact=report_path.parent/(report_path.stem+"-contact.jpg")
    manifest=read(project/"paper.json")
    sources=source_paths(project,manifest)+[project/name for name in (*BUILD_FILES,"story.json")]
    # Even an error report must never replace its own input.
    check_outputs(sources, [report_path,poster,contact])
    report={"ok":False,"renderer":"Isolated browser capture of original PDF pages","nativeVids":False,"textCoverage":"Extractable PDF words plus manually annotated focus bodies; embedded raster labels require visual review.","scenes":[],"errors":[]}
    files=[]
    try:
        verify_files(project,manifest)
        story=validate(read(project/"story.json"),manifest)
        fps=story.get("fps",30)
        if (project/"story.js").read_text(encoding="utf-8") != compiled_story(story,project):
            raise ValueError("The paper or story changed. Review the targets and rebuild before rendering.")
        if scenes and set(scenes)-{s["id"] for s in story["scenes"]}:
            raise ValueError("Every selected scene must exist in this story.")
        samples, videos = {}, {}
        for i,s in enumerate(story["scenes"]):
            if scenes and s["id"] not in scenes: continue
            samples[i]=[(t,shots/f"{i+1:02}-{t:06.3f}.png") for t in sample_times(s,fps)]
            if output is not None:
                name=re.sub(r"[^\w.-]+","-",s["id"])
                videos[i]=output/f"{i+1:02}-{name}.mp4"
        frame_paths={path for pairs in samples.values() for _,path in pairs}
        check_outputs(sources, [report_path,poster,contact,*videos.values(),*frame_paths])
        shots.mkdir(parents=True,exist_ok=True)
        report.update(source=story["source"],pdfSha256=manifest["pdfSha256"],fps=fps)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=browser_path(),headless=True)
            page=browser.new_page(viewport={"width":1920,"height":1080},device_scale_factor=1)
            page.on("pageerror",lambda e:report["errors"].append(str(e)))
            open_local_scene(page, project/"index.html", report["errors"], query="capture=1")
            page.evaluate("async()=>await window.ready")
            for i,s in enumerate(story["scenes"]):
                if scenes and s["id"] not in scenes: continue
                checks=[]
                for t,shot in samples[i]:
                    state=page.evaluate("([i,t])=>renderClip(i,t)",[i,t]);checks.append(state)
                    page.screenshot(path=str(shot))
                    files.append(shot)
                last_time=(math.ceil(s["duration"]*fps-1e-7)-1)/fps
                last=page.evaluate("([i,t])=>renderClip(i,t)",[i,last_time])
                page.evaluate("i=>renderClip(i,0)",i)
                if page.evaluate("([i,t])=>renderClip(i,t)",[i,last_time]) != last:
                    raise ValueError("Repeated seeking changed a scene.")
                trajectory=page.evaluate("""([i,fps])=>{let failures=[],frames=Math.ceil(PAPER_STORY.scenes[i].duration*fps-1e-7),previous=null,maxScaleRate=0,maxTranslationSpeed=0,zoomOutFrames=0;for(let n=0;n<frames;n++){let s=renderClip(i,n/fps);if(s.issues.length)failures.push({frame:n,issues:s.issues});if(previous&&previous.shot===s.shot&&!s.cover&&!previous.cover){let dk=(s.camera.k-previous.camera.k)*fps;maxScaleRate=Math.max(maxScaleRate,Math.abs(dk));maxTranslationSpeed=Math.max(maxTranslationSpeed,Math.hypot(s.camera.x-previous.camera.x,s.camera.y-previous.camera.y)*fps);if(dk<-.001)zoomOutFrames++}previous=s}return{frames,failures,maxScaleRate,maxTranslationSpeed,zoomOutFrames}}""",[i,fps])
                if trajectory['zoomOutFrames']:trajectory['failures'].append({'kind':'repeated-zoom-out','frames':trajectory['zoomOutFrames']})
                if trajectory['maxScaleRate']>.37:trajectory['failures'].append({'kind':'abrupt-scale-change','rate':trajectory['maxScaleRate']})
                if trajectory['maxTranslationSpeed']>820:trajectory['failures'].append({'kind':'abrupt-camera-translation','pixelsPerSecond':trajectory['maxTranslationSpeed']})
                item={"id":s["id"],"frames":math.ceil(s["duration"]*fps-1e-7),"samples":len(checks),"trajectoryFrames":trajectory["frames"],"motion":{k:trajectory[k] for k in ('maxScaleRate','maxTranslationSpeed','zoomOutFrames')},"findings":[v for c in checks for v in c["issues"]]+trajectory["failures"]}
                item["evidence"]=scene_evidence(s)
                report["scenes"].append(item)
                if render and not item["findings"] and not report["errors"]:
                    output.mkdir(parents=True,exist_ok=True)
                    video=videos[i]
                    captures=encode_clip(page,i,item,fps,video)
                    item.update(video=str(video),sha256=digest(video),capturedFrames=captures)
                    print(json.dumps({"rendered":s["id"],"frames":item["frames"],"captured":captures}),flush=True)
            if poster:
                indices=[i for i,s in enumerate(story["scenes"]) if s["id"]==(poster_scene or story["scenes"][-1]["id"])]
                if not indices: raise ValueError("Poster scene must be a known stable ID.")
                i=indices[0];at=poster_at if poster_at is not None else story["scenes"][i]["duration"]/2
                if not finite(at) or not 0<=at<story["scenes"][i]["duration"]: raise ValueError("Poster time must remain inside its scene.")
                state=page.evaluate("([i,t])=>renderClip(i,t)",[i,at]);poster.parent.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(poster));report["poster"]={"path":str(poster),"scene":story["scenes"][i]["id"],"seconds":at,"state":state}
            browser.close()
        columns=4;rows=math.ceil(len(files)/columns)
        sheet=Image.new("RGB",(480*columns,270*rows),"white")
        for i,p in enumerate(files):
            with Image.open(p) as im:sheet.paste(im.resize((480,270)),((i%columns)*480,(i//columns)*270))
        sheet.save(contact,quality=90)
        report["ok"]=not report["errors"] and all(not s["findings"] for s in report["scenes"])
    except OutputConflict:
        raise
    except Exception as e: report["errors"].append(str(e))
    write(report_path,report)
    return {"ok":report["ok"],"report":str(report_path),"errors":report["errors"],"findings":sum(len(s["findings"]) for s in report["scenes"])}

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="command",required=True)
    a=sub.add_parser("prepare");a.add_argument("--pdf",type=Path,required=True);a.add_argument("--pages",required=True);a.add_argument("--dpi",type=int,default=300)
    a=sub.add_parser("locate");a.add_argument("--page",type=int,required=True);a.add_argument("--text",required=True)
    a=sub.add_parser("inspect");a.add_argument("--page",type=int,required=True);a.add_argument("--max-chars",type=int,default=5000,help="Requested text budget, capped at 12000 characters without failing.")
    a.add_argument("--start-block",type=int,default=1)
    a.add_argument("--offset",type=int,default=0)
    a=sub.add_parser("build");a.add_argument("--story",type=Path,required=True)
    for name in ("audit","render"):
        a=sub.add_parser(name);a.add_argument("--report",type=Path,required=True);a.add_argument("--output",type=Path,default=Path("clips"));a.add_argument("--scene",action="append");a.add_argument("--poster",type=Path);a.add_argument("--poster-scene");a.add_argument("--poster-at",type=float)
    for a in sub.choices.values(): a.add_argument("--project",type=Path,required=True)
    a=p.parse_args();project=a.project.resolve()
    try:
        if project.is_relative_to(Path(__file__).resolve().parent.parent):
            raise ValueError("Keep generated projects outside the read-only skill bundle.")
        if a.command=="prepare":result=prepare(a.pdf,project,[int(v) for v in a.pages.split(",")],a.dpi)
        elif a.command=="build":result=build(project,a.story)
        elif a.command=="locate":result=locate_page(project,a.page,a.text)
        elif a.command=="inspect":result=inspect_page(project,a.page,a.max_chars,a.start_block,a.offset)
        else:result=run_browser(project,a.output.resolve(),a.report.resolve(),a.scene,a.command=="render",a.poster,a.poster_scene,a.poster_at)
        print(json.dumps(result,ensure_ascii=True));return 0 if result.get("ok",True) else 2
    except (ValueError,OSError,KeyError,TypeError) as e:
        print(json.dumps({"ok":False,"error":str(e)}));return 2

if __name__=="__main__":raise SystemExit(main())
