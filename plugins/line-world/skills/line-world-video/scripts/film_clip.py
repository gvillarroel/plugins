"""Fit a local clip to the film clock, preserving compatible compressed streams."""
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile

import film_assembly as assembly
from narration_track import digest


DEMUXERS = {".mp4":"mov", ".mov":"mov", ".m4v":"mov", ".webm":"matroska", ".mkv":"matroska"}
KEYS = {"clip", "start", "totalDuration", "fit", "audio"}


def _local(value):
    """Reject URLs, UNC shares and device paths before opening an input."""
    name = str(value).replace("\\", "/")
    if (not name.strip() or name.startswith("//") or re.search(r"[\0\n\r]", name)
            or ":" in re.sub(r"^[A-Za-z]:/", "", name)):
        raise ValueError("Use a local clip path, without a URL or network share.")


def _seconds(value, label):
    if type(value) not in (float, int) or (type(value) is float and not math.isfinite(value)):
        raise ValueError(f"{label} must be a finite number of seconds.")
    return Fraction(str(value))


def _input(path):
    # Forcing a container demuxer prevents a renamed playlist from opening
    # additional files. MOV external data references stay disabled.
    return ["-protocol_whitelist", "file", "-f", DEMUXERS[path.suffix.lower()], "-i", str(path)]


def _run(command):
    result = subprocess.run(command, capture_output=True)
    if result.returncode or result.stderr.strip():
        message = result.stderr.decode("utf-8", "replace").strip()
        raise ValueError(f"Clip {command[0]} failed: {message or result.returncode}")
    return result.stdout


def _packet_hash(movie, stream):
    return _run([*assembly.FFMPEG,*_input(movie),"-map",stream,"-c","copy",
                 "-f","streamhash","-hash","sha256","-"])


def _picture_clock(path, video):
    """Measure the displayed interval, including a partial final video frame."""
    packets = _run(["ffprobe", "-v", "error", *_input(path), "-select_streams", "v:0",
                    "-show_entries", "packet=pts,duration,flags", "-of", "csv=p=0"])
    rows = []
    for line in packets.splitlines():
        if not line.strip():
            continue
        pts, duration, flags, *_ = line.split(b",")
        if b"D" not in flags:
            rows.append((int(pts), 0 if duration==b"N/A" else int(duration)))
    rows.sort()
    if not rows or any(a[0]>=b[0] for a,b in zip(rows,rows[1:])):
        raise ValueError("The clip has no usable video presentation clock.")
    tick = Fraction(video["time_base"])
    first = rows[0][0]
    last, tail = rows[-1]
    if not tail:
        tail = first + int(video.get("duration_ts",0)) - last
    if tick<=0 or tail<=0:
        raise ValueError("Missing the last frame duration in this clip.")
    duration = (last+tail-first)*tick
    nominal = video.get("avg_frame_rate")
    rate = Fraction(nominal) if nominal and nominal!="0/0" else len(rows)/duration
    if rate<=0:
        raise ValueError("The clip has no usable frame rate.")
    # WebM's millisecond packet timestamps can round a 24 fps endpoint down.
    step = 1/(tick*rate)
    if abs(len(rows)/rate-duration)<=tick and all(abs(t-first-i*step)<=1 for i,(t,_) in enumerate(rows)):
        duration = len(rows)/rate
    constant = step.denominator==1 and all(t-first==i*step and dt==step for i,(t,dt) in enumerate(rows))
    return first*tick, duration, rate, len(rows), constant


def _audio_clock(path, audio, origin):
    """Read playable audio bounds relative to the first displayed picture."""
    tick = Fraction(audio["time_base"])
    if "duration_ts" in audio and "start_pts" in audio:
        first = audio["start_pts"]*tick-origin
        last = first+audio["duration_ts"]*tick
    else:
        # Matroska streams often omit the duration. Decoded blocks honor
        # both Opus codec delay and discard padding on the last packet.
        frames = _run(["ffprobe","-v","error",*_input(path),"-select_streams","a:0",
                       "-show_entries","frame=pts,nb_samples","-of","csv=p=0"])
        rows = [line for line in frames.splitlines() if line.strip()]
        if not rows:
            raise ValueError("The clip has an empty audio stream.")
        first = int(rows[0].split(b",")[0])*tick-origin
        pts,samples,*_ = rows[-1].split(b",")
        last = int(pts)*tick + Fraction(int(samples),int(audio["sample_rate"]))-origin
    if first>=last:
        raise ValueError("Invalid clip audio presentation clock.")
    return first,last


def _geometry(video, width, height, fit):
    rotation = next((s["rotation"] for s in video.get("side_data_list",[]) if "rotation" in s),0)
    if rotation%90:
        raise ValueError("Apply non-right-angle rotation before adding this clip.")
    aspect = video.get("sample_aspect_ratio","1:1")
    sar = Fraction(aspect.replace(":", "/")) if aspect not in ("N/A","0:1") else Fraction(1)
    w,h = video["width"],video["height"]
    if rotation%180:
        w,h,sar = h,w,1/sar
    if w<2 or h<2 or sar<=0:
        raise ValueError("Invalid clip dimensions or pixel aspect ratio.")
    ratio = w*sar/h
    def even(value, bound):
        return min(bound, max(2, 2*round(value/2)))
    def center(outer, inner):
        # Place the first chroma sample on an even pixel.
        return 2*((outer-inner)//4)
    crop = [0,0,w,h]
    picture = [0,0,width,height]
    if fit=="contain":
        pw,ph = even(height*ratio,width), even(width/ratio,height)
        picture = [center(width,pw),center(height,ph),pw,ph]
    elif ratio!=Fraction(width,height):
        cw = even(h*width/(height*sar), w)
        ch = even(w*sar*height/width, h)
        crop = [center(w,cw),center(h,ch),cw,ch]
    return dict(rotation=rotation, pixel_aspect=str(sar), crop=crop, picture=picture)


def _plan(path, request, fmt):
    if not isinstance(request,dict) or set(request)-KEYS or not isinstance(request.get("clip"),str):
        raise ValueError("Supply clip and optional start, totalDuration, fit and audio.")
    _local(request["clip"])
    _local(path)
    path = path.resolve(strict=True)
    _local(path)
    if not path.is_file() or path.suffix.lower() not in DEMUXERS:
        raise ValueError("Choose a local MP4, MOV, M4V, MKV or WebM file.")
    if not isinstance(fmt,dict):
        raise ValueError("Supply the film width, height and fps.")
    width,height,fps = (fmt.get(k) for k in ("width","height","fps"))
    if (not all(type(x) is int and 320<=x<=4096 and x%2==0 for x in (width,height))
            or type(fps) is not int or not 12<=fps<=60):
        raise ValueError("Expected even film dimensions from 320 to 4096 and integer 12–60 fps.")
    fit, mode = request.get("fit","contain"),request.get("audio","keep")
    if fit not in ("contain","cover") or mode not in ("keep","mute"):
        raise ValueError("Choose fit contain or cover and audio keep or mute.")
    start = _seconds(request.get("start",0),"start")
    length = _seconds(request["totalDuration"],"totalDuration") if "totalDuration" in request else None
    if start<0 or (length is not None and length<=0):
        raise ValueError("Use nonnegative start and positive totalDuration.")
    data = json.loads(_run(["ffprobe","-v","error",*_input(path),"-show_streams","-of","json"]))
    streams = data["streams"]
    videos = [s for s in streams if s["codec_type"]=="video"]
    audios = [s for s in streams if s["codec_type"]=="audio"]
    if (len(videos)!=1 or len(audios)>1 or len(videos)+len(audios)!=len(streams)
            or videos[0].get("disposition",{}).get("attached_pic")):
        raise ValueError("A clip needs one video and at most one audio track. Select tracks and export subtitles separately.")
    video = videos[0]
    audio = audios[0] if audios and mode=="keep" else None
    if audio and audio.get("channels") not in (1,2):
        raise ValueError("Use mono or stereo audio, or explicitly mute this clip.")
    if video.get("color_transfer") in ("smpte2084","arib-std-b67"):
        raise ValueError("Convert the HDR clip to SDR before adding it to the film.")
    origin,duration,rate,count,cfr = _picture_clock(path,video)
    end = duration if length is None else start+length
    if not start<end<=duration:
        raise ValueError(f"Clip interval outside the video duration of {float(duration):.6f} s.")
    sound = {}
    if audio:
        first,last = _audio_clock(path,audio,origin)
        tolerance = Fraction(2,1000)
        if first < -tolerance and "start" not in request:
            raise ValueError("Audio starts before the picture. Extend the picture or set start=0 to cut the lead.")
        if last > duration+tolerance and length is None:
            raise ValueError("Audio ends after the picture. Extend the picture or specify totalDuration to trim the tail.")
        sound = dict(source_audio_start_s=float(first),source_audio_end_s=float(last))
    frames = math.ceil((end-start)*fps)
    geometry = _geometry(video,width,height,fit)
    entire = start==0 and end==duration and origin==0 and duration*fps==frames
    copy_video = bool(entire and cfr and rate==fps and video["codec_name"]=="h264"
                      and video.get("pix_fmt")=="yuv420p" and not geometry["rotation"]
                      and geometry["pixel_aspect"]=="1" and (video["width"],video["height"])==(width,height))
    copy_audio = bool(entire and audio and audio["codec_name"]=="aac" and audio.get("start_pts")==0
                      and audio.get("sample_rate")=="48000" and audio["time_base"]=="1/48000"
                      and abs(audio.get("duration_ts",0)-assembly._samples(frames,fps))<=96)
    metadata = dict(width=width,height=height,fps=fps,frames=frames,fit=fit,audio=bool(audio),
                    start_s=float(start),end_s=float(end),duration_s=frames/fps,
                    source_width=video["width"],source_height=video["height"],source_fps=float(rate),
                    source_frames=count,source_duration_s=float(duration),source_audio=bool(audios),
                    source_sha256=digest(path),geometry=geometry,**sound,
                    video_encoding="copy" if copy_video else "h264",
                    audio_encoding="copy" if copy_audio else "aac" if audio else "mute" if audios else "none")
    return metadata, video, audio, origin+start, origin+end


def inspect_clip(path:Path, request:dict, fmt:dict) -> dict:
    """Return serializable source and delivery facts without producing a file."""
    return _plan(path,request,fmt)[0]


def _picture_filter(meta, video, start, end):
    width,height,fps = meta["width"],meta["height"],meta["fps"]
    # Keep the picture displayed at the cut. A later input frame must only
    # become visible at the first output sample on or after its own PTS.
    ticks = math.lcm(Fraction(video["time_base"]).denominator,fps)
    if ticks>2**31-1:
        raise ValueError("The clip time base is too fine for this frame rate.")
    filters = [f"settb=1/{ticks}", f"trim=end_pts={math.ceil(end*ticks)}",
               f"setpts=PTS-({math.floor(start*ticks)})", "tpad=stop_mode=clone:stop=1",
               f"fps={fps}:start_time=0:round=up", f"trim=end_frame={meta['frames']}", "setpts=N"]
    geometry = meta["geometry"]
    x,y,w,h = geometry["crop"]
    left,top,pw,ph = geometry["picture"]
    if meta["fit"]=="cover":
        filters.append(f"crop={w}:{h}:{x}:{y}:exact=1")
    if (pw,ph)!=(w,h):
        filters.append(f"scale={pw}:{ph}:flags=lanczos")
    filters += ["setsar=1","format=yuv420p"]
    if (pw,ph)!=(width,height):
        filters.append(f"pad={width}:{height}:{left}:{top}:white")
    return ",".join(filters)


def _audio_filter(meta, audio, start, end):
    rate = int(audio["sample_rate"])
    first,last = math.ceil(start*rate),math.ceil(end*rate)
    total = assembly._samples(meta["frames"],meta["fps"])
    content = round((end-start)*assembly.RATE)
    # Use the source video origin for both tracks. Resetting the first audio
    # packet to zero here would erase any intentional leading silence.
    return (f"asettb=1/{rate},atrim=start_pts={first}:end_pts={last},asetpts=PTS-({first}),"
            f"aresample={assembly.RATE}:async=1:first_pts=0,atrim=end_sample={content},"
            f"apad=whole_len={total},atrim=end_sample={total},asetpts=N/SR/TB")


def render_clip(path:Path, request:dict, fmt:dict, metadata:dict, target:Path) -> dict:
    """Produce and verify a new MP4 shot while leaving every input intact."""
    _local(target)
    if target.suffix.lower()!=".mp4" or target.exists() or target.is_symlink():
        raise ValueError("Choose an unused .mp4 clip destination.")
    current,video,audio,start,end = _plan(path,request,fmt)
    if current!=metadata:
        raise ValueError("The clip or its edit changed after inspection. Plan the film again.")
    path = path.resolve(strict=True)
    width,height,fps = (metadata[k] for k in ("width","height","fps"))
    command = [*assembly.FFMPEG, "-n", "-copyts", "-threads", "2", *_input(path),
               "-map","0:v:0","-map_chapters","-1","-map_metadata","-1","-filter_threads","1"]
    if metadata["video_encoding"]=="copy":
        command += ["-c:v","copy"]
    else:
        command += ["-vf",_picture_filter(metadata,video,start,end),"-fps_mode","passthrough",
                    "-c:v","libx264","-threads","2","-preset","veryfast","-crf","17","-pix_fmt","yuv420p"]
    if audio:
        command += ["-map","0:a:0"]
        if metadata["audio_encoding"]=="copy":
            command += ["-c:a","copy"]
        else:
            command += ["-af",_audio_filter(metadata,audio,start,end),"-c:a","aac","-b:a","192k"]
    timescale = str(math.lcm(assembly.RATE,fps))
    command += ["-movie_timescale",timescale,"-video_track_timescale",timescale,"-movflags","+faststart"]
    _local(target.parent.resolve())
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent,prefix=".clip-") as tmp:
        candidate = Path(tmp)/"shot.mp4"
        _run([*command,str(candidate)])
        shot = assembly._inspect(candidate)
        if (shot.format!=(width,height,fps) or shot.frames!=metadata["frames"]
                or shot.channels!=(audio["channels"] if audio else 0)):
            raise ValueError("The encoded clip does not match the inspected picture or audio clock.")
        verified = len(assembly._pictures(candidate,shot))
        for key,stream in (("video_encoding","0:v:0"),("audio_encoding","0:a:0")):
            if metadata[key]=="copy" and _packet_hash(candidate,stream)!=_packet_hash(path,stream):
                raise ValueError(f"The copied {stream} packets changed during export.")
        if digest(path)!=metadata["source_sha256"]:
            raise ValueError("The source clip changed while rendering.")
        report = {**metadata,"output_sha256":digest(candidate),
                  "verification":dict(decoded_frames=verified,continuous_pts=True,
                                      audio_channels=shot.channels,audio_samples=shot.audio_samples)}
        if os.name=="nt":
            candidate.rename(target)
        else:
            os.link(candidate,target)
    return report
