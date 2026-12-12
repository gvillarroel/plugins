"""Shorten a from-brief shot by removing only digital silence from its PCM recording."""
import argparse
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import tempfile
import wave

from brief_film import outside_plugin, prepare, read, resolve_rows, write_json
from caption_tracks import parse_srt


def clock_seconds(duration, fps):
    """Keep an exact frame boundary when the JSON decimal recurs, e.g. 1/30 s."""
    value = float(duration)
    if Fraction(str(value))*fps > math.ceil(duration*fps):
        value = math.nextafter(value, 0.0)
    return value


def trim_pcm(source, target, offset):
    """Retain the precise PCM suffix in every channel, including its final sample."""
    with wave.open(str(source), "rb") as original:
        channels, width, rate, count = original.getparams()[:4]
        if channels not in (1, 2) or width not in (2, 3, 4):
            raise ValueError("Usa un WAV PCM mono o estéreo de 16, 24 o 32 bits.")
        # The first sample at or after the cut prevents a partial sample
        # from adding another frame to the picture clock.
        skip = math.ceil(offset*rate)
        if not 0 < skip < count:
            raise ValueError("El recorte debe dejar una grabación con duración positiva.")
        for start in range(0, skip, rate):
            prefix = original.readframes(min(rate, skip-start))
            if prefix.strip(b"\x00"):
                raise ValueError("El recorte alcanza una señal de audio. Acorta solo la animación o reduce el corte.")
        fingerprint = hashlib.sha256()
        with wave.open(str(target), "wb") as out:
            out.setparams((channels, width, rate, count-skip, "NONE", ""))
            for start in range(skip, count, rate):
                size = min(rate, count-start)
                data = original.readframes(size)
                if len(data) != size*channels*width:
                    raise ValueError("La grabación WAV está incompleta.")
                out.writeframesraw(data)
                fingerprint.update(data)
    return dict(sampleRate=rate, removedSamples=skip, keptSamples=count-skip,
                retainedPcmSha256=fingerprint.hexdigest())


def shift_srt(source, target, offset, frames, fps):
    def stamp(ms):
        seconds, fraction = divmod(ms, 1000)
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        return f"{hours:02}:{minutes:02}:{seconds:02},{fraction:03}"

    rows = parse_srt(source.read_text(encoding="utf-8-sig"))
    if not rows or rows[0]["startMs"] < offset:
        raise ValueError("Faltan subtítulos o el recorte alcanza el primero.")
    if any(a["endMs"]>b["startMs"] for a,b in zip(rows,rows[1:])):
        raise ValueError("Se solapan dos subtítulos de la toma.")
    if rows[-1]["endMs"]-offset>math.ceil(Fraction(frames*1000, fps)):
        raise ValueError("El último subtítulo queda fuera de la toma recortada.")
    blocks = [f'{n}\n{stamp(row["startMs"]-offset)} --> {stamp(row["endMs"]-offset)}\n{row["text"]}'
              for n, row in enumerate(rows, 1)]
    target.write_text("\n\n".join(blocks)+"\n", encoding="utf-8")
    return len(rows)


def trim_intro(request, output, frames, captions=None):
    """Write a separate, renderable take. Recheck the bindings on its new clock."""
    if type(frames) is not int or frames <= 0:
        raise ValueError("Indica cuántos cuadros enteros de la intro debes quitar.")
    outside_plugin(output)
    if output.exists():
        raise FileExistsError("Elige una carpeta nueva para la toma recortada.")
    engines = {}
    original = prepare(request, engines)
    if original["audio"] is None:
        raise ValueError("La solicitud requiere narration.audio con una toma WAV.")
    fmt = original["notes"]["format"]
    fps = fmt["fps"]
    offset = Fraction(frames, fps)
    spec = read(request)
    # Snapshot CSV data so relative paths still work after moving the new take.
    resolve_rows(spec, request)
    voice = spec["narration"]
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp)/"take"
        stage.mkdir()
        report = trim_pcm(original["audio"], stage/"voice.wav", offset)
        rate = report["sampleRate"]
        duration = Fraction(report["keptSamples"], rate)
        original_duration = duration + Fraction(report["removedSamples"], rate)
        if abs(float(original_duration)-voice["duration_s"]) > .001:
            raise ValueError("Mide la toma antes de recortar. Su duración difiere de narration.duration_s.")
        if duration*fps > original["frames"]-frames:
            raise ValueError("El plano revisado cortaría el final de la grabación.")
        if "totalDuration" in spec:
            # Preserve any reading hold after the voice and debit only the intro.
            remaining = Fraction(str(spec["totalDuration"]))-offset
            if remaining < duration:
                raise ValueError("totalDuration cortaría el final de la grabación.")
            spec["totalDuration"] = clock_seconds(remaining, fps)
        for records, field in ((voice.get("words", []), "start_s"), (voice["cues"], "mention_s")):
            for record in records:
                if field in record:
                    shifted = Fraction(str(record[field]))-offset
                    if shifted < -Fraction(1, rate):
                        raise ValueError("El recorte alcanza una palabra o una mención.")
                    record[field] = max(0.0, float(shifted))
        voice.update(audio="voice.wav", duration_s=clock_seconds(duration, fps))
        write_json(stage/"request.json", spec)
        revised = prepare(stage/"request.json", engines)
        if revised["notes"]["format"] != fmt or revised["frames"] != original["frames"]-frames:
            raise ValueError("La nueva toma no conserva el formato o el número de cuadros esperado.")
        before = original["notes"]["narration"]["cues"]
        after = revised["notes"]["narration"]["cues"]
        if len(after)!=len(before) or any(a["frame"]-frames != b["frame"] for a,b in zip(before,after)):
            raise ValueError("El recorte cambia una pose respecto de la palabra original.")
        report.update(**fmt, removedFrames=frames, keptFrames=revised["frames"],
                      poseFrames=[cue["frame"] for cue in after],
                      originalSha256=original["sound"], voiceSha256=revised["sound"])
        if captions:
            report["subtitleShiftMs"] = round(offset*1000)
            report["captions"] = shift_srt(captions, stage/"captions.srt", report["subtitleShiftMs"],
                                           revised["frames"], fps)
        write_json(stage/"trim.json", report)
        stage.rename(output)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", type=Path)
    parser.add_argument("--frames", type=int, required=True, help="Cuadros iniciales que se quitarán a los fps de la toma.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--captions", type=Path, help="SRT sincronizado con la toma original.")
    args = parser.parse_args()
    try:
        print(json.dumps(trim_intro(args.request, args.output, args.frames, args.captions)))
    except (OSError, ValueError, KeyError, TypeError, EOFError, wave.Error) as error:
        parser.exit(2, f"{error}\n")
