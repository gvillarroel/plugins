"""Compare the delivered AAC and timed text against their authored source tracks."""
from contextlib import ExitStack
from fractions import Fraction
import json
import math
from pathlib import Path
import subprocess

import numpy as np
from caption_tracks import parse_srt, plain, reading_summary
from check_audio_channels import compare as compare_channels, metrics


def cues(text):
    """Compare displayed words, authored line breaks and times across codecs."""
    return [(row["startMs"],row["endMs"],plain(row["text"])) for row in parse_srt(text)]


def pcm(path):
    return subprocess.Popen(["ffmpeg","-v","error","-xerror","-i",str(path),"-map","0:a:0",
        "-ac","1","-ar","8000","-c:a","pcm_s16le","-f","s16le","pipe:1"],stdout=subprocess.PIPE)


def audio_clock(movie, stream, expected_seconds):
    """Raw PCM loses presentation gaps. Compare decoded timestamps with the sample clock."""
    rate = int(stream["sample_rate"])
    tick = Fraction(stream["time_base"]) * rate
    duration = float(stream["duration"])
    samples = 0
    worst = 0
    # Inspect decoded frames so the MP4 edit list removes AAC priming samples.
    command = ["ffprobe", "-v", "error", "-select_streams", "a:0",
               "-show_entries", "frame=pts,nb_samples", "-of", "csv=p=0", str(movie)]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as probe:
        for line in probe.stdout:
            if not line.strip():
                continue
            pts, size, *_ = line.split(b",")
            drift = int(pts) * tick - samples
            if abs(drift) > abs(worst):
                worst = drift
            samples += int(size)
        if probe.wait() or not samples:
            raise ValueError("Could not read the delivered audio presentation clock.")
    # MP4 track durations may be rounded to milliseconds. Frame timestamps
    # should agree with decoded samples within one sample or one time-base tick.
    return {"ok": abs(worst) <= max(1, tick) and abs(duration - expected_seconds) <= .002,
            "maxDriftMs": round(float(abs(worst)) * 1000 / rate, 4),
            "durationDifferenceMs": round((duration - expected_seconds) * 1000, 4)}


def audio_agreement(master,movie,scenes,rate):
    """Accumulate correlations per scene using 1 s blocks independent of film length."""
    results=[]
    with ExitStack() as resources:
        ref=resources.enter_context(pcm(master))
        mix=resources.enter_context(pcm(movie))
        try:
            pos=0
            for scene in scenes:
                start=pos
                end=round(scene["voice"]["end_sample"]*8000/rate)
                if end<=start:
                    raise ValueError("No voice samples to check in scene "+scene["id"])
                sums=np.zeros(3,dtype=np.float64)
                while pos<end:
                    frames=min(8000,end-pos)
                    original=ref.stdout.read(2*frames)
                    encoded=mix.stdout.read(2*frames)
                    if len(original)!=2*frames or len(encoded)!=2*frames:
                        raise ValueError("A voice track ended inside scene "+scene["id"])
                    a=np.frombuffer(original,"<i2").astype(np.float64)
                    b=np.frombuffer(encoded,"<i2").astype(np.float64)
                    sums+=[a@a,b@b,a@b]
                    pos+=frames
                # Resampling can spread a few samples across a silent intro's
                # boundary. Use the same noise floor as the full-rate channels.
                results.append({"id":scene["id"],**metrics(sums[:,None],end-start)[0]})
            # The last AAC packet can contain up to one codec frame of padding.
            for stream in (ref,mix):
                if len(stream.stdout.read(2*801))>2*800:
                    raise ValueError("An audio track runs more than 100 ms past the final voice scene.")
                if stream.wait(): raise ValueError("The final audio track could not be decoded.")
        finally:
            for stream in (ref,mix):
                if stream.poll() is None:
                    stream.kill()
                    stream.wait()
    return results


def verify(movie, master, subtitles, scenes, fps, language, rate, subtitle_language=None):
    metadata=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_chapters",
                                                 "-of","json",str(movie)]))
    audio=[s for s in metadata["streams"] if s["codec_type"]=="audio"]
    subs=[s for s in metadata["streams"] if s["codec_type"]=="subtitle"]
    videos=[s for s in metadata["streams"] if s["codec_type"]=="video"]
    if len(audio)!=1 or len(subs)!=1 or len(videos)!=1:
        raise ValueError("The narrated MP4 must contain one video, one audio and one subtitle stream.")
    subtitle_language=subtitle_language or language
    tracks_ok=all(len(rows)==1 and rows[0].get("tags",{}).get("language")==code
                  for rows,code in ((audio,language),(subs,subtitle_language)))
    extracted=subprocess.check_output(["ffmpeg","-v","error","-i",str(movie),"-map","0:s:0","-f","srt","pipe:1"])
    delivered=extracted.decode("utf-8-sig")
    actual=cues(delivered)
    expected=cues(Path(subtitles).read_text(encoding="utf-8-sig"))
    text_ok=len(actual)==len(expected)>0 and all(a[2]==b[2] and abs(a[0]-b[0])<=1 and abs(a[1]-b[1])<=1
            for a,b in zip(actual,expected))
    last_frame=scenes[-1]["end"]
    video=videos[0]
    video_ok=(int(video.get("nb_frames",0))==last_frame and abs(float(video["start_time"]))<=.002
              and abs(float(video["duration"])-last_frame/fps)<=.002)
    clock=audio_clock(movie,audio[0],scenes[-1]["voice"]["end_sample"]/rate)
    text_ok=text_ok and all(0<=s<e<=math.ceil(1000*last_frame/fps)+1 and words for s,e,words in actual)
    chapters=metadata.get("chapters",[])
    chapter_ok=len(chapters)==len(scenes) and all(ch.get("tags",{}).get("title")==scene["title"] and
        abs(float(ch["start_time"])-scene["start"]/fps)<=.002 and abs(float(ch["end_time"])-scene["end"]/fps)<=.002
        for ch,scene in zip(chapters,scenes))
    agreement=audio_agreement(master,movie,scenes,rate)
    full_band=compare_channels(master,movie,scenes,rate,audio[0]["channels"])
    return {"ok":bool(tracks_ok and text_ok and chapter_ok and video_ok and clock["ok"]
                      and full_band["ok"] and all(s["ok"] for s in agreement)),
            "audioClock":clock,"videoClockMatches":video_ok,
            "fullBandChannels":full_band,
            "audio":agreement,"streamLanguagesMatch":tracks_ok,"captionsMatch":bool(text_ok),
            "captionCount":len(actual),"captionReading":reading_summary(parse_srt(delivered)),
            "audioLanguage":language,"subtitleLanguage":subtitle_language,"chapterClockMatches":chapter_ok}
