"""Bridge a local, editable Three.js model into the same film clock as the other shots."""
from __future__ import annotations

from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile

from line_world import SKILL, producer_command
from narration_track import digest

ROOT = SKILL.parent / "line-world-threejs"
sys.path.insert(0, str(ROOT / "scripts"))
import three_shot


def inspect_model(request,fmt):
    if set(request)-{"three","totalDuration","colorset"}:
        raise ValueError("Use three with a scene, optional labels and an optional palette.")
    source = request["three"]
    if (not isinstance(source,dict) or "scene" not in source or
            set(source)-{"scene","labels","duration","colorset","width","height","fps"}):
        raise ValueError("three requires the scene name and optional model labels.")
    for field in ("width","height","fps","colorset"):
        expected = fmt if field in fmt else request
        if field in source and field in expected and source[field]!=expected[field]:
            raise ValueError(f"Conflicting {field} in Three.js input and film.")
    spec = {"labels":[],"duration":6,**source,**fmt}
    if "totalDuration" in request:
        spec["duration"] = request["totalDuration"]
    if "colorset" in request:
        spec["colorset"] = request["colorset"]
    three_shot.validate(spec)
    decision = three_shot.palette_decision(spec)
    frames = math.ceil(Fraction(str(spec["duration"]))*fmt["fps"])
    html = three_shot.html(spec,fmt["width"],fmt["height"])
    engine = [ROOT/"scripts/three_shot.py",SKILL/"scripts/insert_export.py",Path(__file__)]
    return dict(spec=spec,frames=frames,audio=False,**fmt,duration_s=frames/fmt["fps"],
                paletteDecision=decision,source_sha256=hashlib.sha256(html.encode()).hexdigest(),
                renderer_sha256=[digest(p) for p in engine])


def model_html(metadata):
    return three_shot.html(metadata["spec"],metadata["width"],metadata["height"])


def render_model(metadata,stage):
    with tempfile.TemporaryDirectory(dir=stage) as tmp:
        spec = Path(tmp)/"input.json"
        spec.write_text(json.dumps(metadata["spec"],allow_nan=False),encoding="utf8")
        dest = Path(tmp)/"model"
        run = subprocess.run([*producer_command(ROOT/"scripts/three_shot.py"),"--project",str(dest),
                              "--data",str(spec),"--render","mp4"],capture_output=True)
        if run.returncode:
            raise ValueError((run.stderr or run.stdout).decode("utf-8","replace").strip() or "Three.js export failed.")
        report = json.loads((dest/"receipt.json").read_text(encoding="utf8"))
        if (report["clock"]["frames"]!=metadata["frames"] or report["clock"]["fps"]!=metadata["fps"]
                or report["mp4"]["decoded_frames"]!=metadata["frames"]
                or report["paletteDecision"]["selected"]!=metadata["paletteDecision"]["selected"]
                or report["sha256"]["scene.html"]!=metadata["source_sha256"]
                or json.loads((dest/"scene.json").read_text(encoding="utf8"))!=metadata["spec"]):
            raise ValueError("The rendered Three.js scene differs from the planned model, palette or frame count.")
        for name in ("scene.html","scene.json","scene.png","scene.mp4"):
            if digest(dest/name)!=report["sha256"][name]:
                raise ValueError(f"The verified Three.js file changed: {name}")
            (dest/name).rename(stage/name)
        return {**report,**{k:metadata[k] for k in ("frames","fps","height","width","duration_s","audio")},
                "output_sha256":report["sha256"]["scene.mp4"]}
