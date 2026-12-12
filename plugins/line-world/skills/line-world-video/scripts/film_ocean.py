# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26", "Pillow>=11"]
# ///
"""Plan and deliver one silent, periodic ocean shot on the enclosing film clock."""
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import film_assembly as assembly
from ocean_grid import cell_size, horizon_for


OPTIONS = {"cell","density","horizon","seed","sun","birds","lighthouse","ink","paper"}
SCRIPTS = Path(__file__).resolve().parent


def _renderer_hash():
    result = hashlib.sha256()
    for source in (SCRIPTS/"one_bit_sea.py", SCRIPTS/"ink_movie.py", SCRIPTS/"ocean_grid.py",
                   SCRIPTS.parent/"assets/palettes/colorsets.json"):
        result.update(hashlib.sha256(source.read_bytes()).digest())
    return result.hexdigest()


def _color(token):
    if not isinstance(token,str) or not re.fullmatch("#[0-9a-fA-F]{6}",token):
        raise ValueError("Choose an exact #RRGGBB ink or paper token from the palette.")
    return token.lower()


def _plan(request,fmt):
    from ink_movie import choose_ink
    from one_bit_sea import DENSITIES

    if not isinstance(request,dict) or set(request)-{"ocean","title","totalDuration","width","height","fps"}:
        raise ValueError("An ocean shot takes ocean options and optional totalDuration, title and format.")
    options = request.get("ocean")
    if not isinstance(options,dict) or set(options)-OPTIONS:
        raise ValueError("Use an ocean object with these options: "+", ".join(sorted(OPTIONS)))
    if not isinstance(fmt,dict):
        raise ValueError("The ocean needs a film width, height and fps.")
    width,height,fps = (fmt.get(k) for k in ("width","height","fps"))
    if (not all(type(x) is int and 320<=x<=4096 and x%2==0 for x in (width,height))
            or type(fps) is not int or not 12<=fps<=60):
        raise ValueError("Expected even film dimensions from 320 to 4096 and integer 12–60 fps.")
    if any(key in request and (type(request[key]) is not int or request[key]!=fmt[key])
           for key in ("width","height","fps")):
        raise ValueError("Ocean dimensions or fps conflict with the film.")
    seconds = request.get("totalDuration",8)
    if type(seconds) not in (int,float) or not math.isfinite(seconds) or seconds<=0:
        raise ValueError("totalDuration must be a positive finite number of seconds.")
    frames = math.ceil(Fraction(str(seconds))*fps)
    if frames<2:
        raise ValueError("An animated ocean needs at least two frames.")
    cell = options.get("cell",cell_size(width,height))
    if (type(cell) is not int or cell<1 or width%cell or height%cell
            or not (96<=width//cell<=2048 and 72<=height//cell<=2048)):
        raise ValueError("cell must divide both dimensions and produce a grid of 96–2048 columns and 72–2048 rows.")
    density = options.get("density","sparse")
    horizon = options.get("horizon",horizon_for(width,height))
    seed = options.get("seed",7)
    sun = options.get("sun","right")
    birds,lighthouse = options.get("birds",False),options.get("lighthouse",False)
    if not isinstance(density,str) or density not in DENSITIES:
        raise ValueError("Choose sparse, medium or rich ocean density.")
    if type(horizon) not in (float,int) or not .36<=horizon<=.76:
        raise ValueError("Ocean horizon must be between .36 and .76.")
    if type(seed) is not int or seed<0:
        raise ValueError("Ocean seed must be a nonnegative integer.")
    if sun not in ("left","right","none") or type(birds) is not bool or type(lighthouse) is not bool:
        raise ValueError("Choose sun left, right or none and boolean birds and lighthouse.")
    paper = _color(options.get("paper","#ffffff"))
    ink,colorset = choose_ink(_color(options["ink"]) if "ink" in options else None,paper)
    return dict(width=width,height=height,fps=fps,frames=frames,duration_s=frames/fps,audio=False,
                seed=seed,density=density,horizon=horizon,sun=sun,birds=birds,lighthouse=lighthouse,
                cell=cell,ink=ink,paper=paper,colorset=colorset,renderer_sha256=_renderer_hash())


def _render(request,plan,target):
    from ink_movie import export_movie
    from one_bit_sea import Ocean

    if target.suffix.lower()!=".mp4" or target.exists() or target.is_symlink():
        raise ValueError("Choose an unused .mp4 ocean destination.")
    cell = plan["cell"]
    sea = Ocean(plan["width"]//cell,plan["height"]//cell,
                **{key:plan[key] for key in ("density","seed","horizon","sun","birds","lighthouse")})
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent,prefix=".ocean-") as tmp:
        movie = Path(tmp)/"ocean.mp4"
        # Pass the requested seconds. Rounding frames/fps back to a decimal
        # and applying ceil a second time can add a spurious frame.
        receipt = export_movie(movie,sea.frame,seconds=request.get("totalDuration",8),
                               **{key:plan[key] for key in ("width","height","fps","cell","ink","paper")})
        shot = assembly._inspect(movie)
        if (shot.format!=(plan["width"],plan["height"],plan["fps"]) or shot.channels
                or shot.frames!=plan["frames"] or receipt["frames"]!=plan["frames"]):
            raise ValueError("The encoded ocean does not match its planned dimensions, sound or duration.")
        pictures = assembly._pictures(movie,shot)
        if not any(frame!=pictures[0] for frame in pictures):
            raise ValueError("The encoded ocean lost its motion.")
        if os.name=="nt":
            movie.rename(target)
        else:
            os.link(movie,target)
    return {**plan,**receipt,"verification":dict(decoded_frames=len(pictures),continuous_pts=True,
                                                audio_channels=0,closing_pose_distinct=pictures[0]!=pictures[-1])}


def _local_worker(payload):
    """The parent film CLI can be running in an isolated standard-library environment."""
    script = str(Path(__file__).resolve())
    python = shutil.which("python")
    if python and subprocess.run([python,"-c","import numpy, PIL"],capture_output=True).returncode==0:
        command = [python,script]
    elif uv:=shutil.which("uv"):
        command = [uv,"run","--offline","--script",script]
    else:
        raise ValueError("Ocean rendering needs a local Python with NumPy and Pillow or a cached uv environment.")
    proc = subprocess.run([*command,"--worker"],input=json.dumps(payload).encode(),capture_output=True)
    if proc.returncode:
        raise ValueError("Ocean worker failed: "+proc.stderr.decode("utf-8","replace").strip()[-1400:])
    return json.loads(proc.stdout)


def _dispatch(request,fmt,metadata=None,target=None):
    try:
        plan = _plan(request,fmt)
    except ModuleNotFoundError as exc:
        if __name__=="__main__" or exc.name not in {"numpy","PIL"}:
            raise
        return _local_worker(dict(request=request,fmt=fmt,metadata=metadata,
                                  target=str(target.absolute()) if target is not None else None))
    if target is None:
        return plan
    if plan!=metadata:
        raise ValueError("The ocean or film format changed after planning. Plan the shot again.")
    return _render(request,plan,Path(target))


def inspect_ocean(request:dict,fmt:dict) -> dict:
    return _dispatch(request,fmt)


def render_ocean(request:dict,fmt:dict,metadata:dict,target:Path) -> dict:
    return _dispatch(request,fmt,metadata,target)


if __name__=="__main__":
    if sys.argv[1:]!=["--worker"]:
        sys.exit("Use an ocean shot in from-brief or film.")
    try:
        print(json.dumps(_dispatch(**json.load(sys.stdin))))
    except (OSError,ValueError,ImportError,subprocess.SubprocessError) as error:
        sys.exit(str(error))
