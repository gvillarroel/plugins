#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["Pillow>=11"]
# ///
"""Verify a change of colour matrix cannot reset a timed layer at a cut."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import compose_insert
import film_assembly
import open_captions


def ffmpeg(*args):
    return subprocess.check_output(["ffmpeg","-v","error",*map(str,args)])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"Requires FFmpeg")
class MixedMatrices(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.movie = self.folder/"master.mp4"
        self.out = self.folder/"out.mp4"
        paths = []
        for matrix in ("bt709","bt470bg"):
            path=self.folder/(matrix+".mp4")
            ffmpeg("-f","lavfi","-i","smptebars=s=640x360:r=24:d=1","-pix_fmt","yuv420p",
                   "-c:v","libx264","-colorspace",matrix,"-color_range","tv",path)
            paths.append(path)
        film_assembly.assemble(paths,self.movie)

    def test_inserts_appear_on_their_own_frames_after_a_matrix_change(self):
        png=self.folder/"caption.png"
        ffmpeg("-f","lavfi","-i","color=black@0:s=640x360,format=rgba,"
               "drawbox=x=220:y=80:w=200:h=200:color=red:t=fill:replace=1",
               "-frames:v","1","-pix_fmt","rgba",png)
        compose_insert.compose(self.movie,insert=png,at="30f",until="36f",output=self.out)
        data=ffmpeg("-i",self.out,"-vf","crop=2:2:320:128","-f","rawvideo","-pix_fmt","rgb24","-")
        self.assertEqual(len(data),48*12)
        red=[i for i in range(48) if data[12*i]>220 and data[12*i+1]<32]
        self.assertEqual(red,list(range(30,36)))

    def test_caption_after_cut_is_neither_lost_nor_repeated(self):
        srt=self.folder/"words.srt"
        srt.write_text("1\n00:00:01,250 --> 00:00:01,750\nSegundo plano.\n",encoding="utf-8")
        plan=open_captions.encode(self.movie,self.out,language="spa",srt=srt)
        _,top,w,h=plan["band"]
        data=ffmpeg("-i",self.out,"-vf",f"crop={w}:{h}:0:{top}","-f","rawvideo","-pix_fmt","gray","-")
        self.assertEqual(len(data),48*w*h)
        # The accessibility band uses pale lettering on a charcoal background.
        text_frames=[i for i in range(48) if max(data[i*w*h:(i+1)*w*h])>205]
        self.assertEqual(text_frames,list(range(30,42)))


if __name__=="__main__":
    unittest.main()
