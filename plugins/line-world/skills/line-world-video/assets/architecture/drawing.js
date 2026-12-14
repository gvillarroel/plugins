// Original vector illustrations. All coordinates are in a 1920 × 1080 stage.
// An icon spans at most 240 units and uses its own local transform.
"use strict";
const {story, palette, decision, scenes, frames, fps} = window.production;
const {primary:red, ink, line:gray, quiet:light, muted:slate, surface:white,
       secondaryHighlight:dark} = palette.roles;
const sheet = document.getElementById("film");
const ctx = sheet.getContext("2d", {alpha:false});
sheet.width = story.width;
sheet.height = story.height;
const clamp = n => Math.max(0, Math.min(n, 1));
const ease = n => (n = clamp(n), n * n * (3 - 2 * n));
const lerp = (a,b,t) => a + (b-a)*t;
const phase = (t, a, b) => ease((t-a)/(b-a));
const trace = t => 0.45 * clamp(t) + 0.55 * ease(t);
const full = 2*Math.PI;
const textBoxes = [];
const paints = new Set();
const arrows = [];
const issues = [];
let guide;
let minContrast;
let minType;
function group(x,y,s,fn,angle=0) {
  ctx.save();
  ctx.translate(x,y);
  ctx.rotate(angle);
  ctx.scale(s,s);
  fn();
  ctx.restore();
}
function draw(path,fill,stroke,width=4) {
  if (fill) {paints.add(fill); ctx.fillStyle=fill; ctx.fill(path);}
  if (stroke) {paints.add(stroke); ctx.lineWidth=width; ctx.strokeStyle=stroke; ctx.stroke(path);}
}
function shape(d,fill,stroke,width) {
  draw(new Path2D(d),fill,stroke,width);
}
function line(x,y,u,v,color=ink,width=4,dash=[]) {
  const p = new Path2D();
  p.moveTo(x,y); p.lineTo(u,v);
  ctx.setLineDash(dash); draw(p,null,color,width);ctx.setLineDash([]);
}
function rect(x,y,w,h,r,fill,stroke,width) {
  const p = new Path2D();
  p.roundRect(x,y,w,h,r); draw(p,fill,stroke,width);
}
function oval(x,y,rx,ry,fill,stroke,width) {
  const p = new Path2D();
  p.ellipse(x,y,rx,ry,0,0,full); draw(p,fill,stroke,width);
}
function dot(x,y,r,fill,stroke,width) {oval(x,y,r,r,fill,stroke,width);}
function arc(x,y,r,a,b,color=ink,width=5) {
  if(b<=a) return;
  const p=new Path2D();p.arc(x,y,r,a,b);draw(p,null,color,width);
}
function luminance(hex) {
  return [0.2126,0.7152,0.0722].reduce((acc,k,i)=>{
    const v = parseInt(hex.slice(1+i*2,3+i*2),16)/255;
    return acc + k*(v<=0.04045 ? v/12.92 : ((v+.055)/1.055)**2.4);
  },0);
}
function contrast(a,b) {
  const [l,h] = [luminance(a),luminance(b)].sort((x,y)=>x-y);
  return (h+.05)/(l+.05);
}
function point(x,y) {
  const {x:u,y:v} = ctx.getTransform().transformPoint(new DOMPoint(x,y));
  return [u*1920/sheet.width,v*1080/sheet.height];
}
// Text is centred on its ink bounds, not on the alphabetic baseline. The
// exported measurements include the active camera and the loaded typeface.
function label(text,x,y,size,weight=650,color=ink,maxWidth=1500,align="center",backing=white) {
  const str=String(text);
  ctx.textBaseline="alphabetic"; ctx.textAlign=align;
  ctx.font=weight+" "+size+"px 'Open Sans'";
  const width=ctx.measureText(str).width;
  if(width>maxWidth) {
    size*=maxWidth/width;
    ctx.font=weight+" "+size+"px 'Open Sans'";
  }
  const m=ctx.measureText(str);
  const base=y+(m.actualBoundingBoxAscent-m.actualBoundingBoxDescent)/2;
  const [x1,y1]=point(x-m.actualBoundingBoxLeft,base-m.actualBoundingBoxAscent);
  const [x2,y2]=point(x+m.actualBoundingBoxRight,base+m.actualBoundingBoxDescent);
  const screenSize=size*ctx.getTransform().a*1920/sheet.width;
  minType=Math.min(minType,screenSize);
  minContrast=Math.min(minContrast,contrast(color,backing));
  if (screenSize<27) issues.push("Small type: "+str);
  if (x1<64 || y1<60 || x2>1856 || y2>1020) issues.push("Outside safe area: "+str);
  for (const b of textBoxes) {
    if (x1<b.x2+2 && x2>b.x1-2 && y1<b.y2+2 && y2>b.y1-2)
      issues.push("Overlapping labels: "+b.str+" / "+str);
  }
  textBoxes.push({x1,y1,x2,y2,str});
  paints.add(color); ctx.fillStyle=color;
  ctx.fillText(str,x,base);
}
function guideAt(x,y,k=0) {
  if (guide) issues.push("Multiple guides");
  const r=12+7*Math.sin(Math.PI*clamp(k));
  guide={x,y,r};
  dot(x,y,r+4,white);dot(x,y,r,red);
}
function guideOn(x1,y1,x2,y2,t) {
  const u=trace(t);
  guideAt(lerp(x1,x2,u),lerp(y1,y2,u),phase(t,.75,1));
}
function check(x,y,s,color=red,t=1) {
  const a=clamp(t*3), b=clamp((t-1/3)*1.5);
  if(a) line(x-s,y,x-s+0.67*s*a,y+0.66*s*a,color,s*.29);
  if(b) line(x-.33*s,y+.66*s,x-.33*s+1.38*s*b,y+.66*s-1.50*s*b,color,s*.29);
}
function cross(x,y,r,color=red) {
  line(x-r,y-r,x+r,y+r,color,.27*r); line(x-r,y+r,x+r,y-r,color,.27*r);
}
function arrow(x1,x2,y,t,color=ink,dashed=false) {
  const dir=Math.sign(x2-x1),end=lerp(x1,x2,clamp(t)),head=22;
  if (Math.abs(x1-end) < head+6) return;
  line(x1,y,end-dir*(head-4),y,color,6,dashed?[13,13]:[]);
  shape("M"+end+" "+y+"l"+(-dir*head)+" -13v26z",color);
  arrows.push({x1,x2:end,y,contrast:contrast(color,white),head});
}
function actor(id) {
  const a=story.actors[id];
  return {...a,id,paint:decision.actors[id]};
}
function icon(a,x,y,s,active,progress=1) {
  const c=a.paint || (active ? red : dark);
  const fill=a.paint || (active ? red : gray);
  const inside=palette.textOnFill[fill] || ink;
  const u=trace(progress);
  group(x,y,s,()=>{
    switch(a.icon) {
      case "seat": {
        rect(-78,-95,156,149,28,fill);
        shape("M-57 -56 Q-57 -75 -36 -75 H36 Q57 -75 57 -56",null,inside,3);
        rect(-84,46,168,30,13,c);
        rect(-65,78,23,18,4,ink);rect(42,78,23,18,4,ink);
        rect(-77,30,154,33,12,fill,white,4);
        for (const side of [-1,1]) {
          rect(side*91-16,3,32,69,11,c);
          rect(side*91-19,-7,38,23,10,fill,white,4);
        }
        if(a.code) label(a.code,0,-17,48,800,inside,115,"center",fill);
        break;
      }
      case "person": case "glasses": {
        const glasses=a.icon==="glasses";
        if(!glasses) {
          dot(-38,-84,30,c);
          shape("M-64 51 Q-96 -13 -68 -68 Q-10 -127 61 -65 Q91 -18 64 51Z",c);
        }
        shape("M-101 99 C-97 41 -54 31 0 31 C54 31 97 41 101 99Z",fill);
        shape("M-22 17 V39 Q0 68 22 39 V17",white,ink,4);
        oval(0,-27,56,63,white,ink,4);
        if (!glasses)
          shape("M-59 -26 Q-73 -97 -7 -97 Q62 -100 60 -29 Q30 -41 15 -70 Q-15 -36 -59 -26",c);
        else {
          shape("M-57 -43 Q-69 -76 -50 -83 Q-16 -108 51 -99 Q71 -73 53 -49 L41 -68 Q-25 -56 -45 -65Z",c);
          for (const t of [-1,1]) rect(t*25-20,-41,40,30,12,white,ink,4);
          line(-5,-30,5,-30);
        }
        for (const t of [-1,1]) dot(t*24+3,-26,4,ink);
        shape("M-13 4 Q0 14 13 4",null,ink,3.5);
        rect(19,42,59,67,10,white,ink,4);
        rect(33,51,31,5,2,gray);
        if(active) dot(49,81,8+4*u,red);
        break;
      }
      case "ticket": {
        shape("M-113 -71 H113 V-21 A21 21 0 0 0 113 21 V71 H-113 V21 A21 21 0 0 0 -113 -21 Z",fill);
        line(48,-65,48,65,inside,3,[6,8]);
        for (let j=0;j<13;j++) {
          const h= j%4===0?5:2;
          line(65,-46+j*7.5,87,-46+j*7.5,inside,h);
        }
        if (a.code) label(a.code,-28,0,56,820,inside,116,"center",fill);
        else check(-28,0,28,inside,u);
        break;
      }
      case "phone": {
        rect(-66,-111,132,222,23,white,ink,6);
        rect(-25,-102,50,9,5,ink);
        line(-20,98,20,98,ink,4);
        rect(-51,-78,102,60,8,fill);
        if (a.code) label(a.code,0,-48,34,800,inside,85,"center",fill);
        for(let i=0;i<2;i++) for(let j=0;j<3;j++)
          rect(-46+34*j,1+28*i,24,18,4,i===1&&j===1?c:gray);
        rect(-48,63,96,17,8,c);
        break;
      }
      case "server":
        for (let i=0;i<3;i++) {
          const top=-96+i*68;
          rect(-103,top,206,58,11,fill);
          for(let j=0;j<4;j++)line(-79+j*12,top+21,-79+j*12,top+37,inside,4);
          dot(73,top+29,8,inside);
          if(active && i===1) rect(-15,top+25,6+u*52,8,4,inside);
        }
        break;
      case "database":
        for(let i=2;i>=0;i--) {
          const top=-78+56*i;
          shape("M-96 "+top+"v48a96 26 0 0 0 192 0v-48Z",fill,white,4);
          oval(0,top,96,26,fill,white,4);
          dot(64,top+40,5,inside);
        }
        if (a.code) label(a.code,0,-77,30,780,inside,100,"center",fill);
        break;
      case "calendar": {
        rect(-100,-81,200,177,16,white,ink,7);
        rect(-96,-78,192,46,11,fill);
        for(const x of [-56,56]){
          dot(x,-60,10,white);
          line(x,-105,x,-60,ink,9);
        }
        if(a.code)label(a.code,0,28,85,800,ink,144);
        else for(let r=0;r<3;r++)for(let j=0;j<5;j++){
          const current=r*5+j===Math.floor(14*u);
          rect(-75+33*j,-6+27*r,19,16,3,current?c:gray);
        }
        break;
      }
      case "clock": {
        rect(-19,-118,38,17,4,ink);line(0,-103,0,-93,ink,10);
        line(66,-62,81,-77,ink,12);
        dot(0,6,95,white,ink,6);
        for(let i=0;i<12;i++) {
          const a=i*full/12;
          line(Math.cos(a)*73,6+Math.sin(a)*73,Math.cos(a)*82,6+Math.sin(a)*82,slate,3);
        }
        arc(0,6,60,-Math.PI/2,-Math.PI/2+Math.PI*u,c,9);
        line(0,6,55*Math.sin(Math.PI*u),6-55*Math.cos(Math.PI*u),c,6);
        dot(0,6,10,c);
        break;
      }
      case "key":
        group(-14,-18,1,()=>{
          dot(-46,0,51,white,c,22);dot(-46,0,15,c);
          line(6,0,116,0,c,22);line(101,0,101,34,c,20);line(68,0,68,23,c,17);
        },-.27);
        if(a.code)label(a.code,42,69,44,800,c,126);
        break;
      case "envelope":
        rect(-112,-68,224,151,14,fill);
        shape("M-104 -58 L-4 18 Q0 22 4 18 L104 -58 M-100 71 L-35 -6 M100 71 L35 -6",null,inside,6);
        break;
      case "tray":
        rect(-72,-101,144,143,11,white,c,6);
        for(let i=0;i<3;i++) line(-46,-73+i*25,46,-73+i*25,c,5);
        shape("M-104 -20 H-41 V14 Q-41 33 -20 33 H20 Q41 33 41 14 V-20 H104 V89 H-104Z",fill);
        line(-20,60,20,60,inside,5);
        break;
      case "document":
        shape("M-77 -103 H30 L77 -55 V103 H-77Z",fill);
        shape("M30 -103 V-55 H77",null,inside,4);
        line(-48,-62,2,-62,inside,7);
        line(-48,-32,43,-32,inside,7);
        if(a.code)label(a.code,0,32,48,800,inside,113,"center",fill);
        else for(let j=0;j<3;j++)line(-48,j*30,36,j*30,inside,6);
        break;
      case "browser":
        rect(-110,-86,220,172,10,white,ink,5);
        line(-108,-48,108,-48,ink,4);
        for(let i=0;i<3;i++)dot(-90+i*18,-67,5,c);
        rect(-90,-30,55,96,5,fill);line(-13,-15,82,-15,c,8);
        line(-13,16,54,16,gray,7);line(-13,47,66,47,gray,7);
        break;
      case "cloud":
        shape("M-65 60 A48 48 0 0 1 -67 -36 A69 69 0 0 1 65 -42 A52 52 0 1 1 69 60 Z",fill);
        check(0,0,25,inside,u);
        break;
      case "box":
        shape("M0 -103 L98 -53 V54 L0 105 L-98 54 V-53Z",fill);
        shape("M-98 -53 L0 -4 L98 -53 M0 -4 V105 M-50 -77 L49 -29 V6",null,inside,5);
        break;
      case "queue":
        for(let i=0;i<3;i++)rect(-102+72*i,-55,59,110,10,i===2?fill:gray);
        line(-102,-75,101,-75,ink,6);line(-102,75,101,75,ink,6);
        break;
      case "printer":
        rect(-67,-105,134,94,6,white,ink,5);
        line(-45,-79,45,-79,slate,5);
        rect(-108,-51,216,125,16,fill);
        dot(77,-23,7,inside);
        rect(-82,13,164,15,4,inside);
        rect(-63,22,126,48+32*u,4,white,ink,5);
        line(-42,41,42,41,ink,4);
        line(-42,58,13,58,ink,4);
        break;
      default: throw Error("Unknown icon "+a.icon);
    }
  });
}
