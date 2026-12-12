import hashlib
from fractions import Fraction
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from open_captions import (CaptionOverflow,DEFAULT_FONT,caption_pages,encode,layout,
                           prepare,probe,safe_breaks,verify_audio_copy)

FONT=DEFAULT_FONT


class Captions(unittest.TestCase):
    def test_pagination_keeps_spanish_groups_and_fractional_clock(self):
        text="Quedan en el puerto 25\u202fpb de diferencia. La curva sube al cinco coma quince por ciento."
        fps=Fraction(24000,1001)
        def divide(words,end=132):
            row=dict(cue=7,text=words,startMs=271,endMs=int(end*1000/fps))
            return [record for _,record in caption_pages(row,FONT,320,72,17,14,True,True,7,end,fps)]
        pages=divide(text)
        self.assertEqual(len(pages),2)
        self.assertEqual(pages[0]["startMs"],271)
        self.assertEqual(pages[-1]["endMs"],int(132*1000/fps))
        self.assertEqual(pages[0]["endMs"],pages[1]["startMs"])
        self.assertEqual(pages[0]["endFrameExclusive"],pages[1]["firstFrame"])
        self.assertIn("25 pb"," ".join(pages[0]["lines"]))
        self.assertTrue(any("cinco coma quince por ciento." in line for line in pages[1]["lines"]))
        self.assertNotIn("page",divide("Un euro.")[0])
        with self.assertRaisesRegex(CaptionOverflow,"0,8 s"):
            divide(text,36)
        with self.assertRaisesRegex(CaptionOverflow,"indivisible"):
            divide(" ".join(["ciento cuarenta y nueve mil"]*6))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"Requires FFmpeg and ffprobe")
    def test_vertical_pages_have_clear_edges_and_copy_both_soundtracks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            words=("La primera ola recorre el puerto. "
                   "La segunda deja 25 kg de arena junto al faro y cubre la orilla.")
            srt=root/"voz.srt"
            srt.write_text("1\n00:00:00,271 --> 00:00:05,502\n"+words+"\n",encoding="utf-8")
            movie,dest=root/"mar.mp4",root/"vertical.mp4"
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=white:size=320x568:rate=12:duration=6",
                            "-f","lavfi","-i","sine=f=415:r=48000:d=6","-f","lavfi","-i","sine=f=680:r=48000:d=6",
                            "-i",str(srt),"-map","0:v","-map","1:a","-map","2:a","-map","3:s",
                            "-metadata:s:a:0","language=spa","-metadata:s:a:1","language=eng",
                            "-c:v","libx264","-threads","1","-c:a","aac","-c:s","mov_text",
                            "-metadata:s:s:0","language=spa",str(movie)],check=True)
            with self.assertRaises(CaptionOverflow):
                encode(movie,dest,language="spa")
            self.assertFalse(dest.exists())
            plan=encode(movie,dest,language="spa",paginate=True)
            self.assertEqual(plan["sourceCues"],1)
            self.assertEqual(len(plan["estimatedPageTurns"]),1)
            self.assertEqual(plan["reading"]["maxLines"],2)
            self.assertEqual(plan["reading"]["cueCount"],2)
            self.assertEqual(" ".join(line for page in plan["cues"] for line in page["lines"]),words)
            self.assertEqual([plan["cues"][0]["firstFrame"],plan["cues"][-1]["endFrameExclusive"]],[4,67])
            _,offset,width,height=plan["band"]
            pixels=subprocess.check_output(["ffmpeg","-v","error","-i",str(dest),"-vf",f"crop={width}:{height}:0:{offset}",
                                            "-pix_fmt","gray","-f","rawvideo","-"])
            size=width*height
            self.assertEqual(len(pixels),72*size)
            for frame in range(72):
                band=pixels[frame*size:(frame+1)*size]
                self.assertEqual(max(band)>150,4<=frame<67)
                self.assertLess(max(band[:3*width]+band[-3*width:]+band[::width]+band[width-1::width]),100)
            changed=probe(dest)
            next(s for s in changed["streams"] if s["codec_type"]=="audio")["start_time"]="0.010"
            with self.assertRaisesRegex(ValueError,"pista de audio 1"):
                verify_audio_copy(movie,dest,probe(movie),changed)

    def test_number_and_joining_words_stay_together(self):
        phrase="bajó del cinco coma quince al cuatro coma noventa y dos por ciento."
        words=phrase.split()
        self.assertEqual(safe_breaks(words),[1,2,5,6])
        self.assertNotIn(1,safe_breaks("doscientas mil acciones".split()))
        self.assertNotIn(1,safe_breaks("58.798,98 €".split()))

    def test_mobile_keeps_dollar_amount_on_one_line(self):
        line="y cerró por debajo\nde los cincuenta y nueve mil dólares."
        _,result=layout({"cue":13,"text":line},FONT,390,108,21,17)
        self.assertEqual(result["lines"],line.splitlines())
        self.assertGreaterEqual(result["fontPx"],17)
        for x,y,r,b in result["boxes"]:
            self.assertGreaterEqual(min(x,y,390-r,108-b),4)

    def test_currency_signs_and_units_stay_with_their_values(self):
        for amount in ("$ 123,50", "€ 20", "55 °C", "25 kg", "− 15 %", "35 km/h"):
            with self.subTest(amount=amount):
                self.assertEqual(safe_breaks(amount.split(),spanish=False),[])
                cue={"cue":4,"text":"Dato: "+amount.replace(" ","\n",1)}
                _,info=layout(cue,FONT,390,108,21,17,spanish=False)
                self.assertTrue(any(amount in line for line in info["lines"]))
        self.assertEqual(safe_breaks("down 25 percent today".split(),spanish=False),[1,2,3])

    def test_authored_nonbreaking_spaces_survive_mobile_reflow(self):
        for space in ("\u00a0","\u202f"):
            cue={"cue":4,"text":f"El índice de ventas subió 25{space}pb desde el último cierre."}
            _,info=layout(cue,FONT,290,108,21,15)
            self.assertEqual(len(info["lines"]),2)
            self.assertTrue(any("25 pb" in line for line in info["lines"]))

    def test_wide_picture_tries_a_single_line_before_shrinking(self):
        cue={"cue":3,"text":"Bajó 2,5 %\nen diciembre."}
        _,info=layout(cue,FONT,1920,88,52,38)
        self.assertEqual(info["fontPx"],52)
        self.assertEqual(info["lines"],["Bajó 2,5 % en diciembre."])
        for x,y,right,bottom in info["boxes"]:
            self.assertGreaterEqual(min(x,y,1920-right,88-bottom),4)

    def test_mobile_rejects_an_amount_that_cannot_fit(self):
        text=" ".join(["ciento cuarenta y nueve mil"]*6)
        with self.assertRaisesRegex(ValueError,"subtítulo 9 excede dos líneas"):
            layout({"cue":9,"text":text},FONT,390,108,21,17)

    def test_missing_font_glyph_fails_early(self):
        with self.assertRaisesRegex(ValueError,"--font"):
            layout({"cue":2,"text":"水"},FONT,390,108,21,17,spanish=False)

    def test_preexisting_output_is_protected_even_for_invalid_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest=Path(tmp)/"obra.mp4"
            dest.write_bytes(b"original")
            with self.assertRaises(FileExistsError):
                encode(Path(tmp)/"no-existe.mp4",dest,FONT)
            self.assertEqual(dest.read_bytes(),b"original")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"Requires FFmpeg and ffprobe")
    def test_normal_cli_selects_language_and_preserves_audio_chapter_and_pts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for stem,words in [("es","Un euro."),("en","One euro.")]:
                (root/(stem+".srt")).write_text(f"1\n00:00:00,270 --> 00:00:00,900\n{words}\n",encoding="utf-8")
            (root/"chapters.txt").write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1000\ntitle=Part one\n",encoding="ascii")
            movie,dest=root/"original.mp4",root/"open.mp4"
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=white:size=640x360:rate=24:duration=1",
                            "-f","lavfi","-i","sine=d=1","-i",str(root/"es.srt"),"-i",str(root/"en.srt"),
                            "-f","ffmetadata","-i",str(root/"chapters.txt"),"-map","0:v","-map","1:a",
                            "-map","2:s","-map","3:s","-map_chapters","4","-c:v","libx264","-threads","1",
                            "-c:a","aac","-c:s","mov_text","-metadata:s:s:0","language=spa",
                            "-metadata:s:s:1","language=eng","-disposition:s:0","0","-disposition:s:1","default",
                            str(movie)],check=True)
            plan,*_=prepare(movie)
            self.assertEqual(plan["language"],"eng")
            result=encode(movie,dest,language="spa")
            self.assertEqual(result["language"],"spa")
            self.assertEqual(result["streamIndex"],2)
            with self.assertRaisesRegex(ValueError,"stream 3"):
                prepare(movie,language="spa",stream_index=3)
            selected,*_=prepare(movie,stream_index=2)
            self.assertEqual(selected["cues"],result["cues"])
            self.assertEqual(result["cues"][0]["lines"],["Un euro."])
            self.assertEqual(result["cues"][0]["firstFrame"],7)
            self.assertEqual(result["cues"][0]["endFrameExclusive"],22)
            source,target=probe(movie),probe(dest)
            self.assertEqual(target["chapters"],source["chapters"])
            self.assertFalse(any(s["codec_type"]=="subtitle" for s in target["streams"]))
            def encoded_audio(path):
                return hashlib.sha256(subprocess.check_output(["ffmpeg","-v","error","-i",str(path),
                    "-map","0:a:0","-c:a","copy","-f","adts","-"])).digest()
            self.assertEqual(encoded_audio(dest),encoded_audio(movie))
            with self.assertRaisesRegex(ValueError,"language fra"):
                encode(movie,root/"missing.mp4",language="fra")
            self.assertFalse((root/"missing.mp4").exists())


if __name__=="__main__":
    unittest.main()
