"""Check the actual number on an arc and count distinct bars whose geometry moves."""
import unittest

from playwright.sync_api import sync_playwright
from generate_motion import launch,setup
from motion_recipe import reveal_time

TRACE = """({kind,props,width,height,fps,frames}) => {
  const c=document.createElement('canvas'); c.width=width; c.height=height;
  const ctx=c.getContext('2d'); let bars,labels,circles; let labelWidth=0;
  const fill=ctx.fillRect, text=ctx.fillText, arc=ctx.arc;
  const {neutral,accent,muted}=LineWorldMotion.theme;
  let pending=null;
  // Use the source row only for identity. Measure the actual painted rectangle
  // before any signed-zero tick, including bars growing leftwards from zero.
  const onChartRow=(_focus,index)=>{
    if(pending!==null||!Number.isInteger(index)) throw Error("Missing or unbound data bar");
    pending=index;
  };
  ctx.fillRect=function(x,y,w,h){
    const card=kind==="dashboard-stack"&&[neutral,accent].includes(this.fillStyle);
    if(pending!==null||card){
      if(![neutral,accent,muted].includes(this.fillStyle)) throw Error("Unexpected bar paint");
      const matrix=this.getTransform();
      const point=new DOMPoint(x+w/2,0).matrixTransform(matrix);
      const id=card?[matrix.e.toFixed(1),matrix.f.toFixed(1),point.x.toFixed(1)].join('/'):String(pending);
      if(id in bars) throw Error("Duplicate data bar");
      bars[id]=[x,y,w,h];
      pending=null;
    }
    return fill.apply(this,arguments);
  };
  ctx.fillText=function(t){
    labels.push(t);
    if(t.includes('%')) labelWidth=Math.max(labelWidth,this.measureText(t).width);
    return text.apply(this,arguments);
  };
  ctx.arc=function(x,y,r,a,b){circles.push([x,y,r,a,b]);return arc.apply(this,arguments);};
  const digits=new Set(), activeCounts=[], moving=new Set();
  let last=null,lastLabels=[],first=null,currentArcs=[],seenMarker=false,firstTip=null;
  for(let frame=0;frame<frames;frame++){
    bars={};labels=[];circles=[];
    LineWorldMotion.artifact(ctx,kind,frame/fps,props,{width,height,mode:'solid',onChartRow});
    if(pending!==null) throw Error("Unpainted data bar");
    for(const t of labels) if(t.includes('%')) digits.add(t);
    if(last){
      let active=0;
      for(const id of new Set([...Object.keys(bars),...Object.keys(last)])){
        const a=last[id] || [0,0,0,0], b=bars[id] || [0,0,0,0];
        if((a[2]*a[3] || b[2]*b[3]) && a.some((v,k)=>Math.abs(v-b[k])>.0001)){
          active++;moving.add(id);
        }
      }
      activeCounts.push(active);
    }
    if(frame===0) first=labels.filter(t=>t.includes('%'));
    const tip=circles.find(a=>a[2]>0 && a[2]<Math.min(width,height)*.035);
    if(tip && firstTip && Math.hypot(tip[0]-firstTip[0],tip[1]-firstTip[1])>.1) seenMarker=true;
    if(tip && !firstTip)firstTip=tip;
    last=bars;lastLabels=labels;currentArcs=circles;
  }
  return {distinctNumbers:[...digits],labelWidth,first,final:lastLabels,arcs:currentArcs,seenMarker,peak:Math.max(0,...activeCounts),
          counts:[...new Set(activeCounts)],moving:[...moving],finalBars:last};
}"""


class ChartAttention(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime=cls.enterClassContext(sync_playwright())
        browser=launch(runtime,None)
        cls.addClassCleanup(browser.close)
        cls.page,_,_=setup(browser)

    def sample(self,kind,props,size=(390,844),fps=24):
        duration=reveal_time(kind,props)
        return self.page.evaluate(TRACE,{"kind":kind,"props":props,"width":size[0],"height":size[1],
                                        "fps":fps,"frames":round((duration+.5)*fps)+1})

    def test_ring_names_the_requested_quantity_during_the_entire_trace(self):
        for value,number in [(0,"0"),(.125,"0,125"),(62.5,"62,5"),(75,"75"),(100,"100")]:
            for size in [(640,360),(390,844)]:
                with self.subTest(value=value,size=size):
                    row=self.sample("chart-ring",{"value":value,"duration":2.4,"label":"Ocupación del andén"},size)
                    self.assertEqual(row["distinctNumbers"],[number+" %"])
                    self.assertEqual(row["first"],row["distinctNumbers"])
                    self.assertLessEqual(row["labelWidth"],1.63*row["arcs"][0][2])
                    self.assertEqual(row["seenMarker"],value>0)
                    self.assertAlmostEqual(abs(row["arcs"][1][4]-row["arcs"][1][3])/(2*3.141592653589793),value/100)

    def test_larger_comparisons_keep_at_most_three_bars_moving(self):
        for n in [2,3,4,5,7,8,10]:
            values=[([2,-3,9,4,-6,8,11,-5,7,3])[i] for i in range(n)]
            labels=[chr(65+i) for i in range(n)]
            for focus in [False,True]:
                props={"title":"Medidas","labels":labels,"values":values,"duration":1.2}
                if focus: props.update(focusHold=1.5,highlightIndex=n//2)
                data=self.sample("data-chart",props)
                with self.subTest(n=n,focus=focus):
                    self.assertLessEqual(data["peak"],3)
                    self.assertGreaterEqual(data["peak"],min(2,n-int(focus)))
                    self.assertEqual(len(data["finalBars"]),n)
                    expected=set(range(n)) - ({n//2} if focus else set())
                    self.assertEqual(set(map(int,data["moving"])),expected)
                    bars=[data["finalBars"][str(i)] for i in range(n)]
                    self.assertEqual(len({y+h/2 for x,y,w,h in bars}),n)
                    self.assertTrue(all(w>0 and h>0 for x,y,w,h in bars))
                    zero,scale=bars[0][0],bars[0][2]/values[0]
                    for (x,y,w,h),value in zip(bars,values):
                        self.assertAlmostEqual(x if value>0 else x+w,zero)
                        self.assertAlmostEqual(w,abs(value)*scale)
                    self.assertTrue(set(labels).issubset(data["final"]))
                    self.assertTrue({str(v) for v in values}.issubset(data["final"]))

    def test_group_boundaries_are_settled_at_delivery_rates(self):
        props={"title":"Lecturas","values":[5,8,11,2,4,1,6,3],"labels":list("ABCDEFGH"),"duration":.85}
        for size in ((640,360),(360,640),(360,360)):
            for fps in (12,15,24,25,30,50,60):
                with self.subTest(fps=fps,size=size):
                    result=self.sample("data-chart",props,size,fps)
                    self.assertEqual(result["peak"],3)
                    self.assertEqual(set(result["counts"]),{0,2,3})
                    self.assertEqual(set(map(int,result["moving"])),set(range(8)))
                    bars=result["finalBars"].values()
                    centers={x+w/2 if size[0]>size[1] else y+h/2 for x,y,w,h in bars}
                    self.assertEqual(len(centers),8)

    def test_two_dashboard_cards_complete_their_comparisons_in_order(self):
        for n in (4,7,11):
            cards=[{"title":title,"values":list(range(1,n+1)),"labels":[chr(65+i) for i in range(n)]}
                   for title in ("Primera","Segunda")]
            result=self.sample("dashboard-stack",{"cards":cards,"beat":2.0})
            with self.subTest(n=n):
                self.assertGreaterEqual(result["peak"],2)
                self.assertLessEqual(result["peak"],3)
                self.assertEqual(len(result["finalBars"]),2*n)


if __name__=="__main__":
    unittest.main()
