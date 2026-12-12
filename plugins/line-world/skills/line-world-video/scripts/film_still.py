# /// script
# requires-python = ">=3.11"
# dependencies = ["Pillow>=11", "numpy>=1.26", "playwright>=1.52"]
# ///
"""Hold an oriented local raster or a bundled one-ink illustration for a film shot."""
from fractions import Fraction
import hashlib
import io
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import film_assembly as assembly
from film_clip import _local


ASSETS = Path(__file__).resolve().parents[1]/"assets"
VENDOR = ASSETS/"vendor/photo-onebit"
PALETTES = ASSETS/"palettes/colorsets.json"
FORMATS = {".png":"PNG", ".jpg":"JPEG", ".jpeg":"JPEG", ".webp":"WEBP"}


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def _engine_hash(stylized):
    files = [Path(__file__).resolve()]
    if stylized:
        files.extend((PALETTES, VENDOR/"one_bit_layer.py", VENDOR/"sea_scene.py",
                      VENDOR/"stylize_svg.py", VENDOR/"colorset_contract.py", VENDOR/"provenance.json"))
    return hashlib.sha256("".join(_digest(path) for path in files).encode()).hexdigest()


def _settings(base,request,fmt):
    if not isinstance(request,dict) or set(request)-{"still","totalDuration","title","width","height","fps"}:
        raise ValueError("Supply still, totalDuration and optional title and film format.")
    options = request.get("still")
    if not isinstance(options,dict) or set(options)-{"scene","source","fit","style"}:
        raise ValueError("Use a still object with source or scene and optional fit and style.")
    if ("source" in options)==("scene" in options):
        raise ValueError("Choose exactly one still source or scene.")
    if "title" in request and (not isinstance(request["title"],str) or not request["title"].strip()):
        raise ValueError("A still title must be nonempty text.")
    if not isinstance(fmt,dict):
        raise ValueError("Specify the film width, height and fps.")
    width,height,fps = (fmt.get(k) for k in ("width","height","fps"))
    if (not all(type(x) is int and 320<=x<=4096 and x%2==0 for x in (width,height))
            or type(fps) is not int or not 12<=fps<=60):
        raise ValueError("Expected even film dimensions from 320 to 4096 and integer 12–60 fps.")
    if any(k in request and (type(request[k]) is not int or request[k]!=fmt[k]) for k in ("width","height","fps")):
        raise ValueError("Still dimensions or fps conflict with the film.")
    duration = request.get("totalDuration",4)
    if (type(duration) not in (int,float) or duration<=0
            or type(duration) is float and not math.isfinite(duration)):
        raise ValueError("totalDuration must be a positive finite number of seconds.")
    frames = math.ceil(Fraction(str(duration))*fps)
    if frames>2**31-1:
        raise ValueError("The requested hold exceeds FFmpeg's frame counter.")
    scene = options.get("scene")
    if "scene" in options and scene not in ("gioconda","sea"):
        raise ValueError("Use scene gioconda or sea, or supply a local source.")
    fit = options.get("fit","contain")
    style = options.get("style","one-bit" if scene else "original")
    if fit not in ("contain","cover") or style not in ("original","one-bit"):
        raise ValueError("Choose fit contain or cover and style original or one-bit.")
    if scene and style!="one-bit":
        raise ValueError("Bundled scenes are one-bit illustrations. Use source for an original photo.")
    if scene:
        path = VENDOR/("gioconda.png" if scene=="gioconda" else "sea_scene.py")
    else:
        source = options["source"]
        if not isinstance(source,str) or not source.strip():
            raise ValueError("Specify a local still image path.")
        _local(source)
        _local(base)
        path = (base/source).resolve(strict=True)
        _local(path)
        if not path.is_file() or path.suffix.lower() not in FORMATS:
            raise ValueError("Choose a local JPEG, PNG or non-animated WebP image.")
    plan = dict(width=width,height=height,fps=fps,frames=frames,duration_s=frames/fps,audio=False,
                style=style,fit=fit,scene=scene,paper="#ffffff",warnings=[])
    return plan,path


def _load(path):
    from PIL import Image, ImageOps
    try:
        expected = FORMATS[path.suffix.lower()]
        with Image.open(path,formats=[expected]) as image:
            if image.format!=expected or getattr(image,"n_frames",1)!=1 or getattr(image,"is_animated",False):
                raise ValueError("Choose a single-frame JPEG, PNG or WebP matching its extension.")
            orientation = image.getexif().get(274,1)
            if orientation not in range(1,9):
                raise ValueError("The still has an invalid EXIF orientation.")
            mode = image.mode
            upright = ImageOps.exif_transpose(image)
            if expected=="PNG" and mode.startswith("I;16"):
                # Direct conversion clips every grayscale sample above 255.
                upright = upright.point(lambda value: value/257)
            upright = upright.convert("RGBA")
    except (Image.DecompressionBombError,OSError,SyntaxError) as error:
        raise ValueError(f"Could not decode the source image {path.name}.") from error
    low,high = upright.getchannel("A").getextrema()
    if not high:
        raise ValueError("The still is fully transparent.")
    return upright,dict(source_width=upright.width,source_height=upright.height,source_format=expected,source_mode=mode,
                        exif_orientation=orientation,source_alpha=low<255)


def _geometry(plan):
    w,h = plan["width"],plan["height"]
    sw,sh = plan["source_width"],plan["source_height"]
    if plan["fit"]=="contain":
        scale = min(w/sw,h/sh)
        pw,ph = round(sw*scale),round(sh*scale)
        if min(pw,ph)<1:
            raise ValueError("The source is too narrow for this film size.")
        if min(pw/w,ph/h)<.48:
            plan["warnings"].append("The image occupies a narrow part of the frame. Review small lettering on a phone.")
    else:
        scale = max(w/sw,h/sh)
        pw,ph = w,h
        lost = 1-w*h/(sw*sh*scale**2)
        if lost>.01:
            plan["warnings"].append(f"Center crop removes {lost:.0%} of the source area. Check faces, labels and credits.")
    if scale>1.5:
        plan["warnings"].append(f"The image is enlarged {scale:.1f}×. Check fine detail at delivery size.")
    if scale<.5 and not plan["scene"]:
        plan["warnings"].append("The source is reduced by more than half. Review labels and thin lines.")
    plan["picture"] = [(w-pw)//2,(h-ph)//2,pw,ph]


def _check_visibility(plan,image):
    """Warn on tonal loss and reject crops containing only transparent pixels."""
    from PIL import ImageOps
    alpha = image.getchannel("A") if plan["source_alpha"] else None
    if alpha is not None and plan["fit"]=="cover":
        scale = max(plan["width"]/image.width,plan["height"]/image.height)
        x = int((image.width-plan["width"]/scale)/2)
        y = int((image.height-plan["height"]/scale)/2)
        if not alpha.crop((x,y,image.width-x,image.height-y)).getbbox():
            raise ValueError("The center crop hides the entire visible image. Use fit contain.")
    if plan["style"]=="original":
        tone = image.convert("L")
        if alpha is not None:
            tone.paste(255,mask=ImageOps.invert(alpha))
        dark,light = tone.getextrema()
        if dark==255:
            plan["warnings"].append("This image is white on the white backing.")
        elif light-dark<24:
            plan["warnings"].append("Low tonal contrast. Check labels against the white backing.")


def _inspect(plan,path):
    """Populate the plan and retain the oriented pixels for original-color rendering."""
    image = None
    plan.update(source_sha256=_digest(path),renderer_sha256=_engine_hash(plan["style"]=="one-bit"))
    if plan["scene"]=="sea":
        plan.update(source_width=plan["width"],source_height=plan["height"],source_format="procedural",
                    seed=7,horizon=.66 if plan["height"]>plan["width"] else .55)
    else:
        image,info = _load(path)
        plan.update(info)
        if plan["scene"]=="gioconda":
            plan["credit"] = json.loads((VENDOR/"provenance.json").read_text(encoding="utf-8"))["portrait"]
        _check_visibility(plan,image)
        if plan["style"]=="one-bit" and not info["source_mode"].startswith("I;16"):
            # The vendored engine opens its own raster. Do not hold two large photos at once.
            image.close()
            image = None
    _geometry(plan)
    if plan["style"]=="one-bit":
        palette = json.loads(PALETTES.read_text(encoding="utf-8"))["colorsets"]["colorset1"]
        # Keep red dots on whole chroma blocks, even for compact deliveries.
        w,h = plan["width"],plan["height"]
        cell = max(2,2*round(max(w,h)/1920))
        while math.ceil(w/cell)*math.ceil(h/cell)>2_100_000:
            cell += 2
        plan.update(colorset="colorset1",ink=palette["roles"]["primary"],cell=cell,
                    dither="bayer" if plan["scene"]=="sea" else "engrave")
        if plan["fit"]=="contain":
            ratio = plan["source_width"]/plan["source_height"]
            if ratio>math.ceil(w/cell) or 1/ratio>math.ceil(h/cell):
                raise ValueError("The source is too narrow for the one-bit grid at this film size.")
        if not plan["scene"]:
            plan["warnings"].append("One-bit shading can hide small text. Check the illustration at delivery size.")
    return image


def _original(plan,source):
    from PIL import Image, ImageOps
    # Composite before filtering to avoid color fringes at transparent edges.
    paper = Image.new("RGB",source.size,"white")
    paper.paste(source,mask=source.getchannel("A"))
    x,y,w,h = plan["picture"]
    if plan["fit"]=="cover":
        return ImageOps.fit(paper,(w,h),method=Image.Resampling.LANCZOS)
    canvas = Image.new("RGB",(plan["width"],plan["height"]),"white")
    canvas.paste(paper.resize((w,h),Image.Resampling.LANCZOS,reducing_gap=3),(x,y))
    return canvas


def _illustration(plan,path,image):
    # The vendor uses sibling imports. Load it only in the isolated worker,
    # and pass a raster descriptor so its SVG/browser path is unreachable.
    sys.path.insert(0,str(VENDOR))
    import numpy as np
    from PIL import Image
    from stylize_svg import SourceInfo
    import one_bit_layer as engine

    colors = engine.paints(plan["colorset"],plan["ink"],plan["paper"],None)
    w,h,cell = plan["width"],plan["height"],plan["cell"]
    grid = math.ceil(w/cell),math.ceil(h/cell)
    if plan["scene"]=="sea":
        sea = engine.sea_scene(*grid,plan["seed"],plan["horizon"],"center")
        plate = 1-np.asarray(sea,dtype=np.float32)/255
    else:
        info = SourceInfo("raster",plan["source_format"],0,1,plan["source_width"],plan["source_height"])
        if plan["source_mode"].startswith("I;16"):
            # Feed the same normalized tones to the vendor's raster reader.
            path = io.BytesIO()
            image.save(path,format="PNG",compress_level=0)
            path.seek(0)
        plate,_ = engine.prepare_source(path,info,grid,(0,0,*grid),plan["fit"],"auto",False)
    bits = engine.screen(plate,plan["dither"],1)
    if not bits.any():
        raise ValueError("No visible ink remains. Choose original style or a source with stronger contrast.")
    pixels = bits.repeat(cell,axis=0).repeat(cell,axis=1)[:h,:w]
    art = Image.new("RGB",(w,h),colors["paper"])
    art.paste(colors["ink"],(0,0,w,h),Image.fromarray(pixels))
    return art


def _encode(frame,plan,movie):
    w,h,fps,n = (plan[key] for key in ("width","height","fps","frames"))
    if frame.mode!="RGB" or frame.size!=(w,h):
        raise ValueError("The still does not match its planned dimensions.")
    timescale = str(math.lcm(assembly.RATE,fps))
    # Encode one detailed keyframe. Re-quantizing residuals on an ordinary
    # static P-frame can make small letters or ink dots pulse over time.
    params = f"bframes=0:keyint={max(n,2)}:scenecut=0:qpstep=51:aq-mode=0:ref=1:weightp=0"
    if n>1:
        params += f":zones=1,{n-1},q=51"
    # One-bit dots already occupy whole 2x2 chroma blocks. Low-pass filtering
    # between adjacent red and white cells would wash out the chosen pigment.
    flags = "neighbor+accurate_rnd" if plan["style"]=="one-bit" else "accurate_rnd"
    filters = (f"scale=iw:ih:flags={flags}:out_color_matrix=bt709,format=yuv420p,"
               f"setsar=1,tpad=stop_mode=clone:stop={n-1}")
    command = [*assembly.FFMPEG,"-n","-f","rawvideo","-pixel_format","rgb24",
               "-video_size",f"{w}x{h}","-framerate",str(fps),"-i","pipe:0","-vf",filters,
               "-an","-c:v","libx264","-threads","1","-preset","veryfast","-qp","10",
               "-x264-params",params,"-colorspace","bt709","-color_primaries","bt709",
               "-color_trc","bt709","-movie_timescale",timescale,"-video_track_timescale",timescale,
               "-movflags","+faststart",str(movie)]
    proc = subprocess.run(command,input=frame.tobytes(),capture_output=True)
    if proc.returncode or proc.stderr.strip():
        raise ValueError("Still encoding failed: "+proc.stderr.decode("utf-8","replace").strip()[-1000:])


def _render(plan,path,target,image):
    _local(target)
    if target.suffix.lower()!=".mp4" or target.exists() or target.is_symlink():
        raise ValueError("Choose an unused .mp4 still destination.")
    stylized = plan["style"]=="one-bit"
    frame = _illustration(plan,path,image) if stylized else _original(plan,image)
    if image is not None:
        image.close()
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent,prefix=".still-") as tmp:
        movie = Path(tmp)/"still.mp4"
        _encode(frame,plan,movie)
        shot = assembly._inspect(movie)
        if (shot.format!=(plan["width"],plan["height"],plan["fps"]) or shot.channels
                or shot.frames!=plan["frames"]):
            raise ValueError("The encoded still does not match its planned dimensions, sound or duration.")
        pictures = assembly._pictures(movie,shot)
        if len(set(pictures))!=1:
            raise ValueError("The encoded still has inconsistent pictures across the hold.")
        if plan["source_sha256"]!=_digest(path) or plan["renderer_sha256"]!=_engine_hash(stylized):
            raise ValueError("The source or still renderer changed during export. Plan the shot again.")
        digest = _digest(movie)
        if os.name=="nt":
            movie.rename(target)
        else:
            os.link(movie,target)
    return {**plan,"output_sha256":digest,"codec":"h264","pixel_format":"yuv420p",
            "verification":dict(decoded_frames=len(pictures),continuous_pts=True,
                                audio_channels=0,static_picture=True)}


def _local_worker(payload,stylized):
    """Keep the vendored renderer's sibling imports out of the film process."""
    script = str(Path(__file__).resolve())
    modules = "import PIL, numpy, playwright.sync_api" if stylized else "import PIL"
    for python in dict.fromkeys((sys.executable,shutil.which("python"))):
        if python and subprocess.run([python,"-B","-P","-c",modules],capture_output=True).returncode==0:
            command = [python,"-B",script]
            break
    else:
        uv = shutil.which("uv")
        if not uv:
            raise ValueError(f"Still rendering needs a local Python that can {modules} or a cached uv environment.")
        command = [uv,"run","--offline","--script",script]
    proc = subprocess.run([*command,"--worker"],input=json.dumps(payload).encode(),capture_output=True,
                          env={**os.environ,"PYTHONDONTWRITEBYTECODE":"1","PYTHONUTF8":"1"})
    if proc.returncode:
        raise ValueError("Still worker failed: "+proc.stderr.decode("utf-8","replace").strip()[-1400:])
    return json.loads(proc.stdout)


def _dispatch(base,request,fmt,metadata=None,target=None):
    base = Path(base)
    plan,path = _settings(base,request,fmt)
    stylized = target is not None and plan["style"]=="one-bit"
    if __name__!="__main__":
        try:
            import PIL
        except ModuleNotFoundError:
            PIL = None
        if stylized or (PIL is None and (target is not None or plan["scene"]!="sea")):
            return _local_worker(dict(base=str(base.absolute()),request=request,fmt=fmt,metadata=metadata,
                                      target=str(Path(target).absolute()) if target is not None else None),stylized)
    image = _inspect(plan,path)
    if image is not None and (target is None or plan!=metadata):
        image.close()
    if target is None:
        return plan
    if plan!=metadata:
        raise ValueError("The still or film format changed after planning. Plan the shot again.")
    return _render(plan,path,Path(target),image)


def inspect_still(base:Path,request:dict,fmt:dict) -> dict:
    return _dispatch(base,request,fmt)


def render_still(base:Path,request:dict,fmt:dict,metadata:dict,target:Path) -> dict:
    if target is None:
        raise ValueError("Specify an unused .mp4 destination for the still.")
    return _dispatch(base,request,fmt,metadata,target)


if __name__=="__main__":
    if sys.argv[1:]!=["--worker"]:
        sys.exit("Use a still shot in from-brief or film.")
    try:
        print(json.dumps(_dispatch(**json.load(sys.stdin))))
    except (OSError,ValueError,ImportError,subprocess.SubprocessError) as error:
        sys.exit(str(error))
