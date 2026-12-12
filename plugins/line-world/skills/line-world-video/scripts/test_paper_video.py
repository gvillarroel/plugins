#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pymupdf>=1.26,<2", "playwright>=1.51,<2", "pillow>=11,<13"]
# ///
"""Exercise PDF identity, cache invalidation, data bounds and actual browser seeking."""
import copy,io,json,shutil,tempfile,unittest
from pathlib import Path
import pymupdf
from paper_video import prepare,build,validate,read,run_browser,inspect_page,locate_page
from inspect_focus import browser_path
from local_scene import open_local_scene

class PaperVideoTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(prefix='.paper-video-tests-',dir=Path.cwd())
  self.root=Path(self.tmp.name);self.project=self.root/'film';self.pdf=self.root/'input.pdf'
  with pymupdf.open() as doc:
   for i in range(2):
    p=doc.new_page(width=300,height=400);p.insert_text((30,60),'Source evidence '+str(i+1),fontsize=14)
    p.insert_text((30,100),'Baseline 20    Method 50',fontsize=12)
   doc.save(self.pdf)
  prepare(self.pdf,self.project,[1,2],150)
  self.story={'source':{'url':'https://example.org/paper','version':'v1','license':'CC BY 4.0'},'fps':30,'scenes':[{'id':'method','script':'Explain the actual evidence.','duration':2.2,'page':1,'layout':'paper','cameraZoom':False,'view':[20,35,280,120],'targets':{'evidence':[28,42,172,64]},'cues':[{'target':'evidence','phrase':'evidence','at':.8}]}]}
 def tearDown(self):self.tmp.cleanup()
 def test_prepare_preserves_an_untracked_or_edited_original(self):
  for project in (self.root/"new",self.project):
   project.mkdir(exist_ok=True)
   original=project/"source.pdf"
   original.write_bytes(b"User-owned original")
   with self.subTest(project=project),self.assertRaisesRegex(ValueError,"original or was edited"):
    prepare(self.pdf,project,[1],150)
   self.assertEqual(original.read_bytes(),b"User-owned original")

 def test_prepare_in_place_preserves_the_original_on_a_later_source_change(self):
  project=self.root/"in-place";project.mkdir()
  original=project/"source.pdf";shutil.copyfile(self.pdf,original)
  prepare(original,project,[1],150)
  prepare(self.pdf,project,[1],150)
  before=original.read_bytes()
  with pymupdf.open(self.pdf) as doc:
   doc[0].insert_text((30,180),"Other paper");doc.save(self.root/"other.pdf")
  with self.assertRaisesRegex(ValueError,"original or was edited"):
   prepare(self.root/"other.pdf",project,[1],150)
  self.assertEqual(original.read_bytes(),before)

 def test_build_cannot_replace_the_authored_story_with_timing(self):
  request=self.project/"timing.json"
  request.write_text(json.dumps(self.story),encoding="utf-8")
  before=request.read_bytes()
  with self.assertRaisesRegex(ValueError,"distinct"):
   build(self.project,request)
  self.assertEqual(request.read_bytes(),before)
  self.assertFalse((self.project/"index.html").exists())

 def test_render_rejects_conflicting_report_poster_captures_and_clips(self):
  request=self.root/"request.json"
  request.write_text(json.dumps(self.story),encoding="utf-8")
  build(self.project,request)
  report=self.root/"review.json";clips=self.root/"clips"
  sources=[self.project/name for name in ("source.pdf","pages/page-001.png","story.json","paper.json")]
  before={p:p.read_bytes() for p in sources}
  cases=[(report,report),(report,self.root/"review-contact.jpg"),(report,self.root/"review-frames/01-00.000.png"),
         (clips/"01-method.mp4",None),(report,clips/"01-method.mp4"),(sources[0],None),
         (report,sources[1]),(sources[2],None),(sources[3],None)]
  for receipt,poster in cases:
   with self.subTest(receipt=receipt,poster=poster),self.assertRaisesRegex(ValueError,"distinct"):
    run_browser(self.project,clips,receipt,None,True,poster)
  with self.assertRaisesRegex(ValueError,"distinct"):
   run_browser(self.project,clips,clips/"01-method.mp4",None,False)
  self.assertEqual(before,{p:p.read_bytes() for p in sources})
  for path in (clips,report,self.root/"review-frames"):
   self.assertFalse(path.exists(),path)

 def test_cached_pages_reuse_verified_bytes(self):
  self.assertEqual(prepare(self.pdf,self.project,[1,2],150)['reused'],2)
 def test_corrupt_image_is_recaptured(self):
  (self.project/'pages/page-001.png').write_bytes(b'broken')
  self.assertEqual(prepare(self.pdf,self.project,[1,2],150)['reused'],1)
  self.assertGreater((self.project/'pages/page-001.png').stat().st_size,100)
 def test_changed_source_invalidates_all_pages(self):
  with pymupdf.open(self.pdf) as doc:
   doc[0].insert_text((30,180),'Changed evidence');doc.save(self.root/'changed.pdf')
  self.assertEqual(prepare(self.root/'changed.pdf',self.project,[1,2],150)['reused'],0)
 def test_out_of_page_region_is_rejected(self):
  self.story['scenes'][0]['view'][2]=301
  with self.assertRaisesRegex(ValueError,'exceeds'):validate(self.story,read(self.project/'paper.json'))
 def test_stale_late_cue_is_rejected(self):
  self.story['scenes'][0]['cues'][0]['at']=2.3
  with self.assertRaisesRegex(ValueError,'inside'):validate(self.story,read(self.project/'paper.json'))
 def test_missing_rights_is_rejected(self):
  del self.story['source']['license']
  with self.assertRaisesRegex(ValueError,'license'):validate(self.story,read(self.project/'paper.json'))
 def test_abrupt_camera_settings_are_rejected(self):
  self.story['scenes'][0]['camera']={'zoom':2,'enterSeconds':1.8}
  with self.assertRaisesRegex(ValueError,'Slow the camera'):validate(self.story,read(self.project/'paper.json'))
 def test_rectangular_emphasis_is_not_a_supported_default(self):
  self.story['scenes'][0]['emphasis']='rectangle'
  with self.assertRaisesRegex(ValueError,'margin emphasis'):validate(self.story,read(self.project/'paper.json'))
 def test_compact_inspection_uses_original_page_coordinates(self):
  value=inspect_page(self.project,2,100)
  self.assertEqual(value['page'],2);self.assertEqual(value['size'],[300,400])
  self.assertIn('Source evidence 2',value['blocks'][0]['text'])
  self.assertLessEqual(sum(len(v['text']) for v in value['blocks']),100)
 def test_large_inspection_request_is_bounded_without_a_failed_call(self):
  value=inspect_page(self.project,1,14000)
  self.assertEqual(value['requestedMaxChars'],14000);self.assertEqual(value['maxChars'],12000)

 def test_bounded_inspection_resumes_without_losing_a_word_or_measurement(self):
  full=inspect_page(self.project,1)
  chunk=inspect_page(self.project,1,9)
  self.assertTrue(chunk["blocks"][0]["partial"])
  rest=inspect_page(self.project,1,100,chunk["nextBlock"],chunk["nextOffset"])
  self.assertEqual(chunk["blocks"][0]["text"]+rest["blocks"][0]["text"],full["blocks"][0]["text"])
  self.assertEqual(rest["blocks"][1],full["blocks"][1])
  self.assertFalse(rest["truncated"])
  with self.assertRaisesRegex(ValueError,"outside"):
   locate_page(self.project,0,"evidence")

 def test_rotated_page_words_and_lookup_share_the_visible_capture_coordinates(self):
  pdf=self.root/"rotated.pdf"
  with pymupdf.open() as doc:
   page=doc.new_page(width=300,height=400)
   page.insert_text((40,345),"Cambio -12,5 % en nueve centros.")
   page.set_rotation(90)
   doc.save(pdf)
  prepare(pdf,self.project,[1],120)
  manifest=read(self.project/"paper.json")
  found=locate_page(self.project,1,"Cambio")
  self.assertEqual(found["matches"][0],manifest["pages"][0]["words"][0][:4])
  page=inspect_page(self.project,1)
  self.assertEqual((page["rotation"],page["size"]),(90,[400,300]))
  self.assertTrue(50<page["blocks"][0]["rect"][0]<55)
  self.assertLess(page["blocks"][0]["rect"][3],300)
  self.assertEqual(page["pdfSha256"],found["pdfSha256"])
  scene=self.story["scenes"][0]
  scene["view"]=[30,20,90,250]
  scene["targets"]["evidence"]=page["blocks"][0]["rect"]
  scene["cues"][0]["excerpt"]="-12,5 %"
  validate(self.story,manifest)
  scene["cues"][0]["excerpt"]="12,5 %"
  with self.assertRaisesRegex(ValueError,"Excerpt"):
   validate(self.story,manifest)

 def test_local_attribution_matches_the_page_at_each_cue_and_rejects_stale_exports(self):
  source=self.story["source"]
  del source["url"]
  source["file"]=self.pdf.name
  scene=self.story["scenes"][0]
  scene["shots"]=[{"at":1.3,"page":2,"view":scene["view"]}]
  scene["cues"][0]["excerpt"]="Source evidence 1"
  second={"target":"evidence","phrase":"Second result","at":1.6,"excerpt":"Source evidence 1"}
  scene["cues"].append(second)
  with self.assertRaisesRegex(ValueError,"page 2"):
   validate(self.story,read(self.project/"paper.json"))
  second["excerpt"]="Source evidence 2"
  story=self.root/"story.json"
  story.write_text(json.dumps(self.story),encoding="utf-8")
  build(self.project,story)
  ledger=read(self.project/"attribution.json")
  self.assertEqual([cue["page"] for cue in ledger["evidence"][0]["cues"]],[1,2])
  self.assertEqual(ledger["pdfSha256"],read(self.project/"paper.json")["pdfSha256"])
  report=self.root/"audit.json"
  check=lambda scenes=None:run_browser(self.project,self.root/"clips",report,scenes,False)
  self.assertFalse(check(["absent"])["ok"])
  self.assertIn("selected scene",read(report)["errors"][0])
  scene["script"]="Corrected after build"
  (self.project/"story.json").write_text(json.dumps(self.story),encoding="utf-8")
  self.assertFalse(check()["ok"])
  self.assertIn("rebuild",read(report)["errors"][0])
  (self.project/"pages/page-001.png").write_bytes(b"changed")
  self.assertFalse(check()["ok"])
  self.assertIn("captured page changed",read(report)["errors"][0])
  (self.project/"source.pdf").write_bytes(b"changed")
  with self.assertRaisesRegex(ValueError,"source PDF changed"):
   inspect_page(self.project,1)

 def test_negative_and_duplicate_cues_fail_before_rendering(self):
  scene=self.story["scenes"][0]
  for at in (-.2,.8):
   scene["cues"]=[dict(target="evidence",at=at),dict(target="evidence",at=.8)]
   with self.subTest(at=at), self.assertRaisesRegex(ValueError,"strictly ordered"):
    validate(self.story,read(self.project/"paper.json"))

 def test_chart_cues_must_point_to_existing_rows_and_integer_columns(self):
  scene=self.story["scenes"][0]
  scene["chart"]={"unit":"%","columns":["A","B"],"rows":[{"id":"base","label":"Baseline","values":[20,25.5]}]}
  cue=scene["cues"][0]
  cue.update(guide="chart",row="other")
  with self.assertRaisesRegex(ValueError,"source row"):
   validate(self.story,read(self.project/"paper.json"))
  cue.update(row="base",column=.5)
  with self.assertRaisesRegex(ValueError,"column"):
   validate(self.story,read(self.project/"paper.json"))
 def test_percentages_do_not_accept_invented_range(self):
  self.story['scenes'][0]['chart']={'columns':['A'],'rows':[{'id':'a','values':[101]}]}
  with self.assertRaisesRegex(ValueError,'0-100'):validate(self.story,read(self.project/'paper.json'))
 def test_empty_shot_is_rejected_before_render(self):
  self.story['scenes'][0]['shots']=[{'at':1,'page':2,'view':[20,35,280,120]}]
  with self.assertRaisesRegex(ValueError,'Every paper shot'):validate(self.story,read(self.project/'paper.json'))
 def test_build_preserves_values_and_frame_clock(self):
  self.story['scenes'][0]['chart']={'unit':'%','columns':['A','B'],'rows':[{'id':'a','label':'A','values':[20,25.5]}]}
  story=self.root/'story.json';story.write_text(json.dumps(self.story),encoding='utf-8');result=build(self.project,story)
  self.assertEqual(read(self.project/'story.json')['scenes'][0]['chart']['rows'][0]['values'],[20,25.5])
  self.assertEqual(read(self.project/'timing.json')['scenes'][0]['frames'],66);self.assertAlmostEqual(result['duration'],2.2)
 def test_long_hold_moves_only_safe_emphasis_ink_and_keeps_source_pixels(self):
  from PIL import Image,ImageChops,ImageDraw
  from playwright.sync_api import sync_playwright
  self.story['scenes'][0]['duration']=5
  story=self.root/'story.json';story.write_text(json.dumps(self.story),encoding='utf-8');build(self.project,story)
  with sync_playwright() as pw:
   browser=pw.chromium.launch(executable_path=browser_path(),headless=True)
   try:
    page=browser.new_page(viewport={'width':1920,'height':1080})
    errors=[]
    open_local_scene(page,self.project/'index.html',errors,query='capture=1')
    page.evaluate('async()=>await ready');page.add_style_tag(content='circle{visibility:hidden}')
    self.assertEqual(errors,[])
    self.assertTrue(page.evaluate('document.body.classList.contains("capture")'))
    a=page.evaluate('renderClip(0,1.2)');first=Image.open(io.BytesIO(page.screenshot())).convert('RGB')
    b=page.evaluate('renderClip(0,2.2)');second=Image.open(io.BytesIO(page.screenshot())).convert('RGB')
    self.assertEqual(a['camera'],b['camera']);self.assertEqual(a['target'],b['target']);self.assertNotEqual(a['emphasisPhase'],b['emphasisPhase'])
    diff=ImageChops.difference(first,second);self.assertIsNotNone(diff.getbbox())
    marks=page.locator('[data-role="paper-emphasis"]').evaluate_all('es=>es.map(e=>{const b=e.getBoundingClientRect();return [b.x-4,b.y-4,b.right+4,b.bottom+4]})')
    draw=ImageDraw.Draw(diff)
    for box in marks:draw.rectangle(box,fill='black')
    self.assertIsNone(diff.getbbox(),'Pixels outside the existing safe emphasis marks changed.')
    page.evaluate('renderClip(0,0);renderClip(0,1.2)');self.assertEqual(first.tobytes(),Image.open(io.BytesIO(page.screenshot())).convert('RGB').tobytes())
   finally:browser.close()

 def test_real_browser_can_seek_page_changes_without_collisions(self):
  s=self.story['scenes'][0];s['duration']=3.2;s['cues'].append({'target':'evidence','phrase':'second page','at':2.0});s['shots']=[{'at':1.3,'page':2,'view':s['view']}]
  story=self.root/'story.json';story.write_text(json.dumps(self.story),encoding='utf-8');build(self.project,story)
  report=self.root/'audit.json';poster=self.root/'review/exact-poster.png';result=run_browser(self.project,self.root/'clips',report,None,False,poster,'method',2.1)
  self.assertTrue(result['ok'],result);self.assertEqual(read(report)['scenes'][0]['trajectoryFrames'],96)
  from PIL import Image
  with Image.open(poster) as im:self.assertEqual(im.size,(1920,1080))

 @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"requires FFmpeg and ffprobe")
 def test_rendered_paper_clip_and_receipt_agree_on_quoted_evidence_and_frame_count(self):
  from website_video import probe
  self.story["fps"]=5
  self.story["scenes"][0]["cues"][0]["excerpt"]="Source evidence 1"
  story=self.root/"story.json"
  story.write_text(json.dumps(self.story),encoding="utf-8")
  build(self.project,story)
  report=self.root/"encoded.json"
  result=run_browser(self.project,self.root/"clips",report,None,True)
  self.assertTrue(result["ok"],result)
  item=read(report)["scenes"][0]
  self.assertEqual(item["evidence"][0]["excerpt"],"Source evidence 1")
  self.assertEqual(item["evidence"][0]["page"],1)
  self.assertEqual(int(probe(Path(item["video"]))["streams"][0]["nb_frames"]),11)
  self.assertEqual(item["frames"],11)

if __name__=='__main__':unittest.main()
