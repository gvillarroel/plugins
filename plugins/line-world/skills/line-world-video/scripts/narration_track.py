"""Attach a measured voice recording to a verified visual export without re-encoding the picture."""
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import subprocess
import tempfile


RATE = 48000


def metadata(path, stream):
    out=subprocess.check_output(["ffprobe","-v","error","-protocol_whitelist","file","-select_streams",stream,"-show_entries",
        "stream=codec_name,duration,duration_ts,time_base,nb_frames,avg_frame_rate,start_time,start_pts,sample_rate,channels",
        "-of","json",str(path)])
    rows=json.loads(out)["streams"]
    if not rows: raise ValueError(f"Falta la pista {stream} en {path.name}.")
    return rows[0]


def stream_hash(path,stream):
    return subprocess.check_output(["ffmpeg","-nostdin","-v","error","-protocol_whitelist","file","-i",str(path),"-map","0:"+stream,
        "-c","copy","-f","streamhash","-hash","sha256","-"],text=True).strip()


def picture_hash(path):
    return stream_hash(path,"v:0")


def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for data in iter(lambda:f.read(1024*1024),b""): h.update(data)
    return h.hexdigest()


def check_recording(source, narration, length):
    try:
        voice_length=float(metadata(source,"a:0").get("duration","nan"))
    except (subprocess.CalledProcessError, ValueError) as exc:
        raise ValueError(f"No se puede leer la grabación {source.name}.") from exc
    if not math.isfinite(voice_length) or voice_length<=0 or abs(voice_length-narration["duration_s"])>.08:
        raise ValueError("La duración de la grabación debe coincidir con su reloj de menciones.")
    # A clock such as 29 fps can end between two audio samples. Allow the
    # nearest representable end and ffprobe's microsecond rounding only.
    if voice_length>max(length, round(length * RATE) / RATE)+.000001:
        raise ValueError(f"La grabación supera la imagen por {(voice_length-length)*1000:.2f} ms. "
                         "Extiende el plano o ajusta la toma sin cortar la voz.")
    return voice_length


def attach(movie, receipt, narration, request_dir):
    source=(request_dir/narration["audio"]).resolve(strict=True)
    if source in {movie.resolve(),receipt.resolve()}:
        raise ValueError("La grabación debe tener una ruta distinta de la película y su informe.")
    with tempfile.TemporaryDirectory(dir=movie.parent) as directory:
        mux(movie,receipt,narration,source,Path(directory)/"narrated.mp4")


def mux(movie,receipt,narration,source,out):
    visual=metadata(movie,"v:0")
    fps = Fraction(visual["avg_frame_rate"])
    # An input MP4 edit list can truncate the last frame to milliseconds.
    # Use all intended frames, including the display span of the final one.
    duration = int(visual["nb_frames"]) / fps
    samples = round(duration * RATE)
    timescale = math.lcm(RATE, int(fps)) if fps.denominator == 1 and 12 <= fps <= 60 else RATE
    length = float(duration)
    voice_length=check_recording(source,narration,length)
    audio=metadata(source,"a:0")
    copy=(source.suffix.lower() in {".m4a",".mp4",".mov"} and audio["codec_name"]=="aac"
          and audio["sample_rate"]=="48000" and audio["channels"] in {1,2}
          and audio.get("start_pts")==0
          and Fraction(audio["time_base"]) * audio.get("duration_ts",0) == Fraction(samples, RATE))
    # Limit only the resampled voice. A global -t may also cut the video.
    filters = f"asetpts=PTS-STARTPTS,aresample={RATE},apad=whole_len={samples},atrim=end_sample={samples}"
    options=["-c:a","copy"] if copy else [
        "-c:a","aac","-ar",str(RATE),"-b:a","144k","-af",filters]
    subprocess.run(["ffmpeg","-nostdin","-v","error","-xerror","-i",str(movie),"-protocol_whitelist","file",
                    "-i",str(source),"-map","0:v:0","-map","1:a:0","-c:v","copy",*options,
                    "-map_chapters","0","-movie_timescale",str(timescale),"-movflags","+faststart",str(out)],check=True)
    packets=picture_hash(out); sound=metadata(out,"a:0")
    if packets!=picture_hash(movie) or metadata(out,"v:0")["nb_frames"]!=visual["nb_frames"]:
        raise ValueError("El mux cambió los fotogramas de la película.")
    if (sound.get("duration_ts") != samples or Fraction(sound["time_base"]) != Fraction(1, RATE)
            or sound.get("start_pts")!=0
            or sound["channels"]!=audio["channels"]):
        raise ValueError("El audio exportado no ocupa la línea de tiempo prevista.")
    if copy and stream_hash(source,"a:0")!=stream_hash(out,"a:0"):
        raise ValueError("La copia cambió los paquetes de audio de la grabación.")
    qa=json.loads(receipt.read_text(encoding="utf-8"))
    qa["narration"]={"audio_sha256":digest(source),"audio_duration_s":voice_length,
        "audio_mode":"copy" if copy else "encode","source_start_s":float(audio.get("start_time",0)),
        "encoded_audio_duration_s":samples / RATE,"audio_samples":samples,"unchanged_video_stream":packets,
        "visual_export_sha256":qa["output_sha256"]}
    qa["output_sha256"]=digest(out)
    out.replace(movie)
    receipt.write_text(json.dumps(qa,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
