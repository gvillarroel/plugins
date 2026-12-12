"""Create an MP4 with open captions in a separate band below its entire picture."""
import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import tempfile
import unicodedata
import zlib
from fractions import Fraction
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from caption_tracks import extract,parse_srt,plain,reading_summary


DEFAULT_FONT=Path(__file__).resolve().parents[1]/"assets"/"fonts"/"space-grotesk.ttf"


def output(*cmd):
    return subprocess.check_output(cmd, stderr=subprocess.PIPE)


def probe(movie):
    return json.loads(output("ffprobe","-v","error","-show_streams","-show_chapters","-of","json",str(movie)))


def verify_audio_copy(movie,path,source,rendered):
    def audio(info):
        return [stream for stream in info["streams"] if stream["codec_type"]=="audio"]
    original,copy=audio(source),audio(rendered)
    def hashes(file):
        return output("ffmpeg","-nostdin","-v","error","-xerror","-i",str(file),
                      "-map","0:a","-c","copy","-f","streamhash","-hash","sha256","-")
    if len(copy)!=len(original) or (original and hashes(movie)!=hashes(path)):
        raise ValueError("El audio de la copia difiere del original.")
    for index,(before,after) in enumerate(zip(original,copy),1):
        if (any(before.get(k)!=after.get(k) for k in ("codec_name","sample_rate","channels"))
                or before.get("tags",{}).get("language","und")!=after.get("tags",{}).get("language","und")
                or any(abs(float(before.get(k,0))-float(after.get(k,0)))>.002 for k in ("start_time","duration"))):
            raise ValueError(f"El idioma, el formato o los tiempos de la pista de audio {index} cambiaron.")


NUMBERS=set(("cero un uno una dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince "
             "dieciséis diecisiete dieciocho diecinueve veinte treinta cuarenta cincuenta sesenta setenta ochenta "
             "noventa cien ciento doscientos trescientos cuatrocientos quinientos seiscientos setecientos "
             "ochocientos novecientos mil millón millones").split())


def number(word):
    return bool(re.search(r"\d",word) or word in NUMBERS or word.startswith("veinti") or
                (word.endswith("cientas") and word.removesuffix("cientas")+"cientos" in NUMBERS))


UNIT_SYMBOLS=set("% ‰ ° °c °f mg g kg lb ml km cm mm km/h mph m/s ms hz khz mhz ghz kw kwh mb gb tb".split())


def currency_symbol(word):
    return len(word)==1 and unicodedata.category(word)=="Sc"


def safe_breaks(words, spanish=True):
    normal=[w.casefold().strip("¿¡.,:;?!()") for w in words]
    protected=set()
    for i in range(1,len(words)):
        prev,cur=normal[i-1],normal[i]
        if (spanish and number(prev) and number(cur)) or (re.search(r"\d",prev) and re.search(r"\d",cur)):
            protected.add(i)
        if spanish and cur in {"y","coma"} and i+1<len(words) and number(prev) and number(normal[i+1]):
            protected.update((i,i+1))
        if spanish and cur=="por" and i+1<len(words) and number(prev) and normal[i+1]=="ciento":
            protected.update((i,i+1))
        if (cur in UNIT_SYMBOLS or currency_symbol(cur)) and number(prev):
            protected.add(i)
        if (prev in {"+","-","−","±"} or currency_symbol(prev)) and number(cur):
            protected.add(i)
    return [i for i in range(1,len(words)) if i not in protected]


class CaptionOverflow(ValueError):
    """A valid caption needs more room than the available band."""


JOINERS={"al","del","de","los","las","la","el","que","y","por","un","una","en","a"}


def caption_tokens(cue,spanish):
    tokens=list(re.finditer(r"\S+",cue["text"]))
    words=[token.group() for token in tokens]
    if not words:
        raise ValueError(f"Empty caption {cue['cue']}.")
    # Render no-break spaces with the font's regular space but honor the author's grouping.
    allowed=[i for i in safe_breaks(words,spanish)
             if not re.search(r"[\u00a0\u202f]",cue["text"][tokens[i-1].end():tokens[i].start()])]
    return tokens,words,allowed


def layout(cue,font_file,w,h,preferred,minimum,spanish=True):
    _,words,allowed=caption_tokens(cue,spanish)
    original=cue["text"].splitlines()
    original_cut=len(original[0].split()) if len(original)==2 else None
    guard=max(10,round(w*.028))
    for px in range(preferred,minimum-1,-1):
        font=ImageFont.truetype(str(font_file),px)
        if px==preferred:
            missing=font.getmask("\u0378")
            signature=(missing.size,bytes(missing))
            for ch in set("".join(words)):
                mask=font.getmask(ch)
                if (mask.size,bytes(mask))==signature:
                    raise ValueError(f"El subtítulo {cue['cue']} necesita el carácter {ch!r}. Usa --font con cobertura de ese idioma.")
        # Avoid quadratic line construction when a whole paragraph is pasted.
        if len(words)>2 and font.getlength(" ".join(words))>2*w:
            continue
        plans=[(None,[" ".join(words)])]+[(i,[" ".join(words[:i])," ".join(words[i:])]) for i in allowed]
        candidates=[]
        for cut,lines in plans:
            if spanish and cut and cut!=original_cut and words[cut-1].casefold() in JOINERS:
                continue
            widths=[font.getlength(line) for line in lines]
            if max(widths)<=w-2*guard:
                criteria=(0 if cut==original_cut else 1,len(lines),max(widths)-min(widths))
                candidates.append((criteria,lines))
        if not candidates:
            continue
        strip=Image.new("L",(w,h),32)
        paint=ImageDraw.Draw(strip)
        ascent,descent=font.getmetrics()
        step=ascent+descent+round(px*.12)
        # A preferred two-line break can be too tall for a wide film. Try the
        # remaining layouts at this size before reducing legibility.
        for _,lines in sorted(candidates,key=lambda candidate:candidate[0]):
            boxes=[paint.textbbox((w/2,i*step),line,font=font,anchor="ms") for i,line in enumerate(lines)]
            top=min(b[1] for b in boxes)
            bottom=max(b[3] for b in boxes)
            if bottom-top>h-8 or any(b[0]<4 or b[2]>w-4 for b in boxes):
                continue
            offset=(h-bottom+top)//2-top
            for i,line in enumerate(lines):
                paint.text((w/2,i*step+offset),line,font=font,fill=250,anchor="ms")
            boxes=[[x,y+offset,r,b+offset] for x,y,r,b in boxes]
            assert " ".join(lines)==" ".join(words)
            return strip, dict(lines=lines,fontPx=px,boxes=boxes)
    raise CaptionOverflow(f"El subtítulo {cue['cue']} excede dos líneas a {minimum} px. Divide ese subtítulo en el origen.")


def page_texts(cue,font_file,w,h,minimum,spanish):
    """Minimize page turns first, then favor balanced lines and phrase endings."""
    tokens,words,allowed=caption_tokens(cue,spanish)
    cuts=[0]+[i for i in allowed if not spanish or words[i-1].casefold() not in JOINERS]+[len(words)]
    font=ImageFont.truetype(str(font_file),minimum)
    limit=w-2*max(10,round(w*.028))
    lines={}
    for position,start in enumerate(cuts):
        lines[start]=[]
        for j in range(position+1,len(cuts)):
            end=cuts[j]
            text=" ".join(words[start:end])
            width=font.getlength(text)
            if width>limit:
                break
            box=font.getbbox(text,anchor="ms")
            if box[3]-box[1]<=h-8:
                lines[start].append((end,(1-width/limit)**2,box))
    step=sum(font.getmetrics())+round(minimum*.12)
    best={len(words):(0,0,None)}
    for start in reversed(cuts[:-1]):
        choices=[]
        for middle,cost,box in lines[start]:
            options=[(middle,1.0)]
            options.extend((end,ragged) for end,ragged,next_box in lines[middle]
                           if step+next_box[3]-box[1]<=h-8)
            for end,second_cost in options:
                if end in best:
                    pages,score,_=best[end]
                    penalty=0 if words[end-1].endswith((".","?","!","…",",",";",":")) else .16
                    choices.append((pages+1,score+cost+second_cost+penalty,end))
        if choices:
            best[start]=min(choices)
    if 0 not in best:
        raise CaptionOverflow(f"El subtítulo {cue['cue']} contiene un grupo indivisible que no cabe a {minimum} px.")
    texts=[]
    start=0
    while start<len(words):
        end=best[start][2]
        texts.append(cue["text"][tokens[start].start():tokens[end-1].end()])
        start=end
    return texts


def caption_pages(cue,font_file,w,h,preferred,minimum,spanish,paginate,start,end,fps):
    """Preserve measured cue edges. Estimate only page turns explicitly requested."""
    def draw(text):
        return layout(dict(cue,text=text),font_file,w,h,preferred,minimum,spanish)
    try:
        strip,details=draw(cue["text"])
    except CaptionOverflow:
        if not paginate:
            raise
    else:
        yield strip,dict(**cue,**details,firstFrame=start,endFrameExclusive=end)
        return
    texts=page_texts(cue,font_file,w,h,minimum,spanish)
    hold=math.ceil(fps*Fraction(4,5))
    if end-start<len(texts)*hold:
        raise CaptionOverflow(f"El subtítulo {cue['cue']} requiere {len(texts)} páginas de al menos 0,8 s. "
                              "Ajusta el texto o los tiempos en el origen.")
    weights=[len(" ".join(text.split())) for text in texts]
    total=sum(weights)
    first=start
    cumulative=0
    for page,(text,weight) in enumerate(zip(texts,weights),1):
        cumulative+=weight
        target=start+round(Fraction((end-start)*cumulative,total))
        last=min(max(first+hold,target),end-hold*(len(texts)-page))
        strip,details=draw(text)
        yield strip,dict(cue=cue["cue"],text=text,**details,page=page,pages=len(texts),
                         startMs=cue["startMs"] if first==start else math.floor(first*1000/fps),
                         endMs=cue["endMs"] if last==end else math.floor(last*1000/fps),
                         firstFrame=first,endFrameExclusive=last)
        first=last


def prepare(movie,font=DEFAULT_FONT,language=None,paginate=False,srt=None,stream_index=None):
    info=probe(movie)
    videos=[s for s in info["streams"] if s["codec_type"]=="video"]
    if len(videos)!=1:
        raise ValueError("Se necesita una única pista de imagen.")
    if srt is None:
        track=extract(movie,language,stream_index)
    else:
        if stream_index is not None:
            raise ValueError("Elige un SRT externo o una pista del vídeo.")
        rows=parse_srt(srt.read_text(encoding="utf-8-sig"))
        track=dict(language=language or "und",cues=[dict(row,text=plain(row["text"])) for row in rows])
    if not track or not track["cues"]:
        raise ValueError("El archivo necesita una pista de subtítulos de texto con al menos un intervalo.")
    v=videos[0]
    w,h=v["width"],v["height"]
    if (v.get("sample_aspect_ratio","1:1") not in {"1:1","N/A"} or w%2 or h%2 or
            any(s.get("rotation",0)%360 for s in v.get("side_data_list",[]))):
        raise ValueError("La salida admite cuadros sin rotación con píxel cuadrado y dimensiones pares.")
    if v.get("color_transfer") in {"smpte2084","arib-std-b67"} or v.get("pix_fmt") not in {"yuv420p","yuvj420p"}:
        raise ValueError("Se necesita SDR YUV 4:2:0 de ocho bits.")
    fps=Fraction(v["avg_frame_rate"])
    frames=int(v["nb_frames"])
    time_base=Fraction(v["time_base"])
    timestamps=output("ffprobe","-v","error","-select_streams","v:0","-show_entries",
                      "packet=pts","-of","csv=p=0",str(movie))
    pts=sorted(int(i) for i in timestamps.splitlines() if i)
    if len(pts)!=frames or any(abs(t*time_base*fps-i)>Fraction(1,1000) for i,t in enumerate(pts)):
        raise ValueError("Se requiere cadencia constante con inicio en cero; los PTS del archivo no la confirman.")
    rows=[dict(cue=n,**cue) for n,cue in enumerate(track["cues"],1)]
    band=2*round(max(50,h*.15 if w>=h else h*.128)/2)
    if h<=band or w<64:
        raise ValueError("La imagen es demasiado pequeña para reservar una franja legible.")
    ph=h-band
    pw=2*round(w*ph/h/2)
    left=2*((w-pw)//4)  # Chroma samples in yuv420p start on even positions.
    portrait=w<h
    preferred=max(16,round(w*(.054 if portrait else .027)))
    minimum=max(14,round(w*(.043 if portrait else .020)))
    blank=bytes([32])*(w*band)
    bands=[zlib.compress(blank,1)]
    timeline=[0]*frames
    manifest=[]
    previous_end=0
    for row in rows:
        if row["startMs"]<previous_end:
            raise ValueError(f"El subtítulo {row['cue']} se solapa con el anterior.")
        previous_end=row["endMs"]
        start=math.ceil(Fraction(row["startMs"],1000)*fps)
        end=math.ceil(Fraction(row["endMs"],1000)*fps)
        # A final PTS can fall between integer SRT milliseconds.
        if row["endMs"]<=math.ceil(frames*1000/fps):
            end=min(end,frames)
        if not (0<=start<end<=frames):
            raise ValueError(f"El subtítulo {row['cue']} queda fuera de los PTS de imagen o carece de un cuadro.")
        spanish=track["language"] in {"spa","es"}
        for strip,entry in caption_pages(row,font,w,band,preferred,minimum,spanish,paginate,start,end,fps):
            idx=len(bands)
            bands.append(zlib.compress(strip.tobytes(),1))
            first,last=entry["firstFrame"],entry["endFrameExclusive"]
            timeline[first:last]=[idx]*(last-first)
            manifest.append(entry)
    plan=dict(width=w,height=h,picture=[left,0,pw,ph],band=[0,ph,w,band],fps=str(fps),
              color={k:v[k] for k in ("color_range","color_space","color_transfer","color_primaries")
                     if v.get(k) not in {None,"unknown"}},
              frames=frames,fontFile=font.name,fontSha256=hashlib.sha256(font.read_bytes()).hexdigest(),
              language=track["language"],streamIndex=track.get("index"),sourceCues=len(rows),cues=manifest,
              reading=reading_summary([dict(entry,text="\n".join(entry["lines"])) for entry in manifest]),
              estimatedPageTurns=[dict(cue=e["cue"],page=e["page"],frame=e["firstFrame"],timeMs=e["startMs"])
                                  for e in manifest if e.get("page",1)>1])
    return plan,bands,timeline


def encode(movie,destination,font=DEFAULT_FONT,language=None,paginate=False,srt=None,stream_index=None):
    if destination.exists():
        raise FileExistsError(f"La salida ya existe: {destination}. Elige una ruta nueva.")
    if not destination.parent.is_dir():
        raise ValueError("La carpeta de salida debe existir.")
    plan,bands,timeline=prepare(movie,font,language,paginate,srt,stream_index)
    w,h=plan["width"],plan["height"]
    x,_,pw,ph=plan["picture"]
    band=plan["band"][3]
    with tempfile.TemporaryDirectory(dir=destination.parent,prefix=".franja-") as tmp:
        path=Path(tmp)/"abierto.mp4"
        graph=(f"[0:v:0]scale={pw}:{ph}:flags=lanczos,setsar=1,pad={w}:{ph}:{x}:0:white[img];"
               "[1:v:0]scale=in_range=full:out_range=limited,format=yuv420p[bar];"
               "[img][bar]vstack=inputs=2:shortest=1[out]")
        tag={"color_range":"-color_range","color_space":"-colorspace","color_transfer":"-color_trc",
             "color_primaries":"-color_primaries"}
        color=[arg for key,value in plan["color"].items() for arg in (tag[key],value)]
        # Keep the subtitle stream on the film clock when the source switches
        # SDR colour matrix between shots. The scaler sees each input frame.
        cmd=["ffmpeg","-nostdin","-v","error","-threads","2","-reinit_filter:v","0","-i",str(movie),"-f","rawvideo",
             "-pixel_format","gray","-video_size",f"{w}x{band}","-framerate",plan["fps"],"-i","pipe:0",
             "-filter_complex_threads","1","-filter_complex",graph,"-map","[out]","-map","0:a?",
             "-map_chapters","0","-map_metadata","0","-c:v","libx264","-threads","2","-preset","veryfast",
             "-crf","15","-pix_fmt","yuv420p",*color,"-fps_mode","passthrough","-c:a","copy",
             "-movflags","+faststart",str(path)]
        # Keep diagnostics on disk only during the subprocess; never fill its stderr pipe.
        with (Path(tmp)/"encoder.log").open("wb+") as log:
            process=subprocess.Popen(cmd,stdin=subprocess.PIPE,stderr=log)
            try:
                previous=None
                for idx in timeline:
                    if idx!=previous:
                        pixels=zlib.decompress(bands[idx])
                        previous=idx
                    process.stdin.write(pixels)
            except BrokenPipeError:
                pass
            finally:
                process.stdin.close()
                code=process.wait()
            if code:
                log.seek(0)
                raise RuntimeError(log.read().decode(errors="replace")[-2000:])
        rendered=probe(path)
        source=probe(movie)
        streams=rendered["streams"]
        if (next(int(v["nb_frames"]) for v in streams if v["codec_type"]=="video")!=plan["frames"]
                or rendered["chapters"]!=source["chapters"] or any(s["codec_type"]=="subtitle" for s in streams)):
            raise ValueError("La copia no conservó los cuadros/capítulos o incluye otra pista de subtítulos.")
        verify_audio_copy(movie,path,source,rendered)
        # Publish exclusively even when another process creates the name mid-render.
        if os.name=="nt":
            path.rename(destination)  # Windows rename is exclusive, including on exFAT.
        else:
            os.link(path,destination)
    return plan


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("movie",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--font",type=Path,default=DEFAULT_FONT)
    inputs=parser.add_mutually_exclusive_group()
    inputs.add_argument("--srt",type=Path,help="Usa un SRT externo ya sincronizado con la película.")
    inputs.add_argument("--stream-index",type=int,help="Elige una pista de texto por su índice absoluto de ffprobe.")
    parser.add_argument("--paginate",action="store_true",help="Divide solo los subtítulos demasiado largos. "
                        "Estima los cambios de página por longitud sin mover el inicio ni el final.")
    parser.add_argument("--language",help="Código de idioma del SRT o de la pista del MP4, por ejemplo spa o eng.")
    args=parser.parse_args()
    try:
        plan=encode(args.movie.resolve(),args.output.resolve(),args.font.resolve(),args.language,args.paginate,
                    args.srt,args.stream_index)
    except (OSError,KeyError,ValueError,RuntimeError,ZeroDivisionError,subprocess.SubprocessError) as err:
        parser.exit(2,f"{err}\n")
    print(json.dumps({"output":str(args.output),"frames":plan["frames"],"picture":plan["picture"],
                      "band":plan["band"],"language":plan["language"],"cues":plan["sourceCues"],
                      "streamIndex":plan["streamIndex"],"pages":len(plan["cues"]),
                      "estimatedPageTurns":plan["estimatedPageTurns"],"reading":plan["reading"]},ensure_ascii=False))


if __name__=="__main__":
    main()
