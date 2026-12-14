"use strict";
// A message grows from its sending port. Its receiver reacts only on arrival.
function routeMotion(x1,x2,y,p,{lost=false, pending=false, color=red, showGuide=true}={}) {
  const end=lost ? lerp(x1,x2,.53) : x2;
  if (pending) {
    line(x1,y,x2,y,slate,5,[12,16]);
    if(showGuide)guideOn(x1,y,(x1+x2)/2,y,p);
    return;
  }
  const travel=trace(clamp(p/.82));
  if(lost) {
    line(x1,y,lerp(x1,end,travel),y,color,6);
    if(p>=.82) {
      const r=20*phase(p,.82,.90);
      if (r)cross(end,y,r,red);
    }
  } else {
    arrow(x1,x2,y,travel,color);
  }
  if (showGuide) {
    const dir=Math.sign(end-x1);
    // The guide trails the tip. It never hides a completed arrowhead.
    const distance=Math.abs(end-x1);
    const stop=Math.max(0,travel*distance-51);
    guideAt(x1+dir*stop,y,phase(p,.69,.97));
  }
}
function spotlight(scene,i,p) {
  const a=actor(scene.nodes[0]), u=trace(p);
  const center=960;
  shape("M394 174 Q960 39 1526 174",null,ink,8);
  shape("M428 191 Q960 68 1492 191",null,gray,6);
  for(let r=0;r<3;r++) {
    for(let n=-4;n<=4;n++) {
      if(r===2 && n===0) continue;
      const x=center+n*(161+r*16);
      const y=267+151*r+(4-Math.abs(n))*9;
      const extra=n===0 ? 0 : Math.sign(n)*phase(p,0,.4)*12;
      icon({...a,code:""},x+extra,y,.55+r*.025,false);
    }
  }
  const mag=lerp(.60,.91,phase(p,0,.58));
  icon(a,center,652,mag,true);
  arc(center,652,120,-Math.PI/2,-Math.PI/2+full*u,red,5);
  guideAt(center+120*Math.sin(full*u),652-120*Math.cos(full*u),p);
  label(a.label,960,829,66,790,ink,1000);
  label(scene.steps[i].value,960,926,48,720,red,1000);
}
function race(scene,i,p) {
  const step=scene.steps[i], parts=scene.nodes.map(actor);
  const {action}=step;
  const towards=action==="in";
  const ask=action==="hold",result=action==="result";
  const broken=action==="conflict";
  const t=trace(p), u=phase(p,0,.15);
  const x=[309,960,1611], y=482;
  const reach=phase(p,.70,.89);
  const on=towards || broken ? reach : 1-reach;
  const s=1.43+.13*on;
  for (const k of [0,2]) {
    const sign=k===0 ? 1 : -1;
    const a=parts[k];
    const shift=towards? t*30 : ask?30:0;
    const cx=x[k]+sign*shift;
    const wins=result && (step.winner==="left")===(k===0);
    icon(a,cx,y,1.36,(wins && t>.60) || (towards && p<.38),p);
    label(a.label,x[k],727,59,760,ink,400);
    if(!result||t>.60)label(k===0?step.left:step.right,x[k],822,44,650,broken||wins?red:dark,448);
    const outer=x[k]+sign*220,inner=960-sign*218;
    if (result) {
      if(wins) {
        const q=phase(p,0,.65);
        const tx=lerp(960,x[k],q),ty=lerp(236,186,q)-63*Math.sin(q*Math.PI);
        icon({icon:"ticket",code:parts[1].code},tx,ty,.90,true);
        if(q===1)check((outer+inner)/2,y,43,red,phase(p,.65,.84));
        guideAt(tx+sign*133,ty,q);
      } else if(t>.60) {
        cross((outer+inner)/2,y,31,dark);
      }
    } else if (broken) {
      line(outer,y,inner,y,slate,5,[13,15]);cross((outer+inner)/2,y,26+6*t);
    } else if (ask) {
      label("?",(outer+inner)/2,y,85,700,red);
    } else if(towards) {
      arrow(outer,inner,y,trace(clamp(p/.76)),red);
    } else {
      arrow(inner,outer,y,trace(clamp(p/.76)),ink);
    }
  }
  icon(parts[1],960,y,s,true,p);
  label(parts[1].label,960,727,59,780,ink,529);
  if (broken) {
    dot(960,188,53,red);
    label("!",960,188,68,790,white,80,"center",red);
  }
  if (result) return;
  const r=203;
  const a=-Math.PI*.81, b= a+Math.PI*.62*t;
  arc(960,y,r,a,b,red,5);
  guideAt(960+Math.cos(b)*r,y+Math.sin(b)*r,u);
}
function flow(scene,i,p) {
  const current=scene.steps[i], edge=current.edge;
  const nodes=scene.nodes.map(actor);
  const x=[283,960,1637], y=498;
  const origin=edge+(current.reverse?1:0);
  const target=edge+(current.reverse?0:1);
  const direction=current.reverse?-1:1;
  const from=x[origin]+direction*182, to=x[target]-direction*182;
  const labels=[null,null];
  for(let k=0;k<i;k++) labels[scene.steps[k].edge]=scene.steps[k];
  for(const k of [0,1]) {
    if (k===edge) continue;
    const previous=labels[k];
    const l=x[k]+182,r=x[k+1]-182;
    if (!previous || previous.lost) line(l,y,r,y,slate,5,[10,16]);
    else arrow(previous.reverse?r:l,previous.reverse?l:r,y,1,slate);
  }
  for(let k=0;k<nodes.length;k++) {
    const arrival=current.lost ? 0 : phase(p,.73,.94);
    const s=1.37+(k===origin ? .08*(1-phase(p,0,.34)) : k===target ? .08*arrival : 0);
    icon(nodes[k],x[k],y,s,k===origin || k===target && arrival>.5,p);
    label(nodes[k].label,x[k],727,52,770,ink,414);
  }
  label(current.label,(from+to)/2,y-92,43,720,ink,365);
  routeMotion(from,to,y,p,{lost:current.lost});
  label(current.value,960,887,58,730,red,1320);
}
function sequence(scene,i,p) {
  const left=actor(scene.nodes[0]), right=actor(scene.nodes[1]);
  const xs=[375,1545], n=scene.steps.length;
  for(const [k,a] of [left,right].entries()) {
    icon(a,xs[k],185,.84,k===(scene.steps[i].direction==="right"?0:1),p);
    label(a.label,xs[k],324,50,760,ink,540);
    line(xs[k],393,xs[k],932,slate,4,[12,13]);
  }
  for(let j=0;j<=i;j++) {
    const step=scene.steps[j];
    const u=j===i?p:1;
    const y= n===1 ? 671 : 486+(j*(n===2?312:422/(n-1)))+(n===2?50:0);
    const dir=step.direction==="right"?1:-1;
    const x1=dir>0?xs[0]:xs[1], x2=dir>0?xs[1]:xs[0];
    const color=j===i ? red:dark;
    if(step.receipt) {
      const local=step.direction==="left"?x2:x1;
      const r=33;
      dot(local,y,r,white,red,5);
      check(local,y,18,red,phase(u,0,.4));
      const offset=local===xs[0]?1:-1;
      line(local+offset*65,y,lerp(local+offset*65,local+offset*392,trace(u)),y,red,6);
      if(j===i)guideOn(local+offset*65,y,local+offset*392,y,u);
      label(step.label,local+offset*240,y-57,48,735,ink,445);
      continue;
    }
    if(!step.pause) {
      dot(x1,y,11,color);
      if (!step.lost && u>=.82)dot(x2,y,12,color);
    }
    label(step.label,960,y-57,48,j===i?745:610,j===i?ink:dark,940);
    routeMotion(x1+dir*21,x2-dir*22,y,u,{lost:step.lost,pending:step.pause,color,showGuide:j===i});
  }
}
function proof(scene,i,p) {
  const a=actor(scene.nodes[0]), n=scene.steps.length;
  if(scene.steps[i].code!==undefined)a.code=scene.steps[i].code;
  const cx=429, cy=467;
  const size=["ticket","database","tray","document","server"].includes(a.icon)?1.68:1.88;
  icon(a,cx,cy,size,true,(i+trace(p))/n);
  label(a.label,cx,796,55,760,ink,640);
  const start=-Math.PI/2;
  for(let k=0;k<n;k++) {
    const angle=start+k*full/n+.04, stop=start+(k+1)*full/n-.04;
    arc(cx,cy,262,angle,stop,gray,6);
    const u=k<i?1:k===i?trace(p):0;
    arc(cx,cy,262,angle,lerp(angle,stop,u),red,9);
  }
  const step=n===2?303:n===3?260:220;
  const mid=539-(n-1)*step/2;
  for(let j=0;j<n;j++) {
    const y=mid+j*step, x=864, hot=j===i;
    if(j<n-1)line(x,y+48,x,y+step-48,gray,6);
    if(j>i) {dot(x,y,13,gray); continue;}
    const lineColor=hot?red:ink;
    if(hot){
      dot(x,y,32,white,red,5);
      if(p>.72)check(x,y,15,red,phase(p,.72,.89));
      guideAt(x+44*Math.sin(full*trace(p)),y-44*Math.cos(full*trace(p)),phase(p,.8,1));
    } else {
      dot(x,y,29,light);
      check(x,y,14,ink);
    }
    const row=scene.steps[j];
    label(row.label,x+92,y-41,39,735,hot?red:dark,822,"left");
    label(row.value,x+92,y+37,55,hot?760:620,lineColor,855,"left");
  }
}
function bundle(scene,i,p) {
  const [a,b,c]=scene.nodes.map(actor);
  const records=[[a,301],[b,718]];
  for (const [j,[item,y]] of records.entries()) {
    if (j>i)continue;
    icon(item,380,y,1.36,true,p);
    label(item.label,380,y+184,46,730,ink,585);
    line(584,y,747,y,ink,5);
    dot(584,y,8,ink);
  }
  const t=trace(p);
  const top=301, bottom=718;
  const corner=821;
  const y0=i===0?lerp(top,509,t):509;
  line(747,top,corner,top,ink,5);
  line(corner,top,corner,y0,ink,5);
  if(i===1) {
    line(747,bottom,corner,bottom,ink,5);
    line(corner,bottom,corner,lerp(bottom,509,t),ink,5);
  }
  if(i===2) {
    line(747,bottom,corner,bottom,ink,5);
    line(corner,bottom,corner,509,ink,5);
  }
  dot(corner,509,17,i===2?red:gray);
  if (i===2)routeMotion(853,1302,509,p);
  else {
    line(853,509,1302,509,slate,5,[13,12]);
    guideAt(corner,i===0?y0:lerp(bottom,509,t),p);
  }
  icon(c,1549,509,1.65,i===2,p);
  label(c.label,1549,779,49,730,ink,530);
  label(scene.steps[i].label,1112,355,48,730,red,492);
}
function budget(scene,i,p) {
  const {total,errors,slow,target,good,minimum,met,label:period}=scene.sample;
  const cols=Math.ceil(Math.sqrt(total)), rows=Math.ceil(total/cols);
  const pitch=Math.min(123,664/rows,779/cols);
  const r=pitch*.34;
  const cx=539,cy=536;
  const x0=cx-(cols-1)*pitch/2,y0=cy-(rows-1)*pitch/2;
  const pos=k=>[x0+(k%cols)*pitch,y0+Math.floor(k/cols)*pitch];
  const reveal=Math.max(1,Math.ceil(total*trace(p)));
  const missing=total-good;
  const last=i===0?reveal-1:i===1?Math.min(total-1,good+Math.floor(missing*trace(p))):Math.max(0,minimum-1);
  for(let k=0;k<total;k++) {
    const [x,y]=pos(k);
    const visible=i===0?k<reveal:k<good||k<=last||i===2;
    if(!visible || i===0 || i===1&&k<good) {
      dot(x,y,r,i===0&&!visible?light:slate);
    } else if(k<good) {
      dot(x,y,r,red);check(x,y,r*.47,white);
    } else if(k<good+slow) {
      dot(x,y,r-2,white,ink,4);
      line(x,y,x,y-r*.53,ink,4);line(x,y,x+r*.46,y+r*.12,ink,4);
    } else {
      cross(x,y,r*.70,ink);
    }
  }
  const [gx,gy]=pos(last);
  if(i<2) {
    // A separate pointer in the row gutter leaves every observation intact.
    const x=x0+(cols-.25)*pitch;
    const row=i===0?trace(p)*(rows-1):Math.floor(Math.min(total-1,good)/cols);
    guideAt(x,y0+row*pitch,p);
  } else {
    const rr=r+pitch*.12;
    arc(gx,gy,rr,-Math.PI/2,-Math.PI/2+full*trace(p),ink,4);
    guideAt(x0+(cols-.25)*pitch,gy,p);
  }
  label(period,cx,953,42,660,dark,856);
  const x=1422;
  if (i===0) {
    label(String(total),x,446,215,800,red,682);
    label(scene.steps[0].label,x,655,62,690,ink,720);
  } else if(i===1) {
    for(const [j,n] of [slow,errors].entries()) {
      const y=371+j*262;
      if(j===0){
        dot(1142,y,52,white,ink,7);
        line(1142,y,1142,y-27,ink,7);line(1142,y,1164,y+6,ink,7);
      } else cross(1142,y,34,ink);
      label(String(n),1280,y,106,820,red,145);
      label(j===0?"lentas":"con error",1395,y,55,700,ink,420,"left");
    }
    label(scene.steps[1].label,x,837,48,710,dark,750);
  } else {
    label(good+" / "+total,x,316,123,810,red,722);
    label("Meta ≥ "+target+" %",x,500,55,665,ink,688);
    const x1=1090, x2=1754, y=658;
    rect(x1,y-24,x2-x1,48,6,light);
    const end=lerp(x1,x2,good/total),goal=lerp(x1,x2,target/100);
    if(good)rect(x1,y-24,end-x1,48,3,red);
    line(goal,y-51,goal,y+51,ink,7);
    if(met)check(1146,827,32,red,phase(p,.05,.42));
    else cross(1146,827,27,red);
    label(met?"Cumple":"No cumple",1478,827,72,795,ink,495);
  }
}

// FIFO: new jobs join at the back, and the oldest leave at the front.
// Draw the same identifiers through the handoff, including across a cut.
function queue(scene,i,p) {
  const [source,buffer,worker]=scene.nodes.map(actor);
  const {waiting,arrivals,capacity,processed,remaining,minute,firstJob}=scene.steps[i];
  const count=waiting+arrivals;
  const entering=phase(p,0,.36),leaving=phase(p,.43,.81);
  const gap=86,front=1347;
  const position=k=>front-gap*k;
  let number=0, completed=0;
  const sourceInk=source.paint||dark, workerInk=worker.paint||dark;
  icon(source,255,486,1.25,true,entering);
  icon(worker,1665,486,1.25,true,leaving);
  label(source.label,255,694,50,720,ink,355);
  label(worker.label,1665,694,50,720,ink,355);
  label("Minuto "+minute,960,154,53,770,ink,700);
  label("Llegan "+arrivals,255,266,46,720,sourceInk,360);
  label("Capacidad "+capacity,1665,266,46,720,workerInk,380);
  line(487,370,1433,370,slate,6);
  line(487,594,1433,594,slate,6);
  arrow(407,477,485,1,sourceInk);
  arrow(1443,1513,485,1,workerInk);
  for(let j=0;j<count;j++){
    const newJob=j>=waiting, done=j<processed;
    const landed=entering===1;
    // Both moving batches share a rigid displacement. Earlier jobs
    // remain closer to the printer as space opens up in front of them.
    const advance=processed*gap*leaving;
    let x=position(j)+advance;
    if(newJob&&!landed) x=lerp(449-(j-waiting)*gap, position(j), entering);
    if(done && x>=1397) { completed++; continue; }
    if(x<525) continue;
    number++;
    const fill=newJob&&!landed?sourceInk:done&&leaving>0?workerInk:buffer.paint||red;
    const font=palette.textOnFill[fill];
    group(x,484,1,()=>{
      shape("M-36 -54 H10 L36 -28 V54 H-36Z",fill);
      shape("M10 -54 V-28 H36",null,font,3);
      label(firstJob+j,0,10,32,790,font,61,"center",fill);
      line(-18,36,18,36,font,3);
    });
  }
  if (p===1 && (number!==remaining || completed!==processed)) issues.push("Unexpected queue state");
  const gx=lerp(487,1433,trace(p));
  line(487,636,gx,636,red,4);
  guideAt(gx,636,phase(p,.78,1));
  label(buffer.label+" · "+number,960,863,80,800,red,740);
  label("Terminados · "+completed,1634,864,42,730,ink,432);
}

// A labelled number line can explain a deadline, a size or a service threshold.
// The measured outcome is computed once in Python, including equality.
function threshold(scene,i,p) {
  const {from,to,limit,op,metric,pass,fail}=scene.scale;
  const current=scene.steps[i],last=i?scene.steps[i-1]:current;
  const x=v=>218+(v-from)*1484/(to-from);
  const inclusive=op.endsWith("="),lower=op.startsWith("<");
  const sy=568,lx=x(limit),lo=x(from),hi=x(to),u=trace(clamp(p/.65));
  const pos=lerp(x(last.at),x(current.at),u);
  const comparison={"<=":"≤",">=":"≥","<":"<",">":">"}[op];
  label(metric+" "+comparison+" "+limit,960,116,65,765,ink,1520);
  line(lo,sy,hi,sy,gray,10);
  line(lower?lo:lx,sy,lower?lx:hi,sy,red,10);
  for(let j=from;j<=to;j++) {
    const v=x(j);
    dot(v,sy,j===limit?20:9,j===limit?(inclusive?red:white):ink,j===limit?red:null,5);
    label(j,v,sy+80,46,j===limit?795:640,j===limit?red:ink,99);
  }
  line(lx,sy+126,lx,sy+161,red,5);
  label(inclusive?"Incluido":"Excluido",lx,sy+211,44,760,red,283);
  const gap=Math.min(1,Math.abs(last.at-current.at));
  const lift=gap*54*Math.sin(Math.PI*u);
  icon(actor(scene.nodes[0]),pos,321-lift,.94+.06*(1-gap)*Math.sin(Math.PI*p),true,p);
  if(last.at===current.at||p>=.63){
    const center=Math.min(1594,Math.max(326,pos));
    label(current.label,center,475,47,730,ink,496);
  }
  const travel=gap?Math.sin(Math.PI*u):0;
  const ring=24+7*travel;
  dot(pos,sy,ring,white,ink,4);
  const angle=(gap?u:p)*full;
  guideAt(pos+6*Math.sin(angle),sy-6*Math.cos(angle),phase(p,.66,.93));
  if(current.expect!==undefined && (!gap||p>=.65)) {
    const key=current.accepted?pass:fail;
    const text=current.at+"   ·   "+key;
    ctx.font="770 58px 'Open Sans'";
    const start=960-Math.min(1224,ctx.measureText(text).width)/2;
    if(current.accepted) check(start-41,923,24,red,gap?phase(p,.65,.83):1);
    else cross(start-41,923,19,ink);
    label(text,995,923,58,770,current.accepted?red:ink,1224);
  }
}

// Orthogonal routes keep the two callers and two downstream components
// stable. The arrow always ends at the actual receiver, including replies.
function boundaryPath(points,progress,color,active,lost) {
  const delta=points.slice(1).map(([x,y],k)=>[x-points[k][0],y-points[k][1]]);
  const lengths=delta.map(([a,b])=>Math.hypot(a,b));
  const length=lengths.reduce((a,b)=>a+b,0);
  const pathLength=lost?length*.54:length;
  const distance=pathLength*trace(clamp(progress/.82));
  const at=d=>{
    for(let j=0;j<lengths.length;j++){
      if(d<=lengths[j])return points[j].map((v,k)=>v+delta[j][k]*(d/lengths[j]));
      d-=lengths[j];
    }
    return points.at(-1);
  };
  for(let j=0;j<lengths.length;j++)line(...points[j],...points[j+1],gray,4,[11,14]);
  let left=distance;
  for(let j=0;j<lengths.length && left>0;j++) {
    const d=Math.min(left,lengths[j]);
    const angle=Math.atan2(delta[j][1],delta[j][0]);
    group(...points[j],1,()=>{
      if(!lost&&left<=lengths[j]+.001&&d>=29)arrow(0,d,0,1,color);
      else line(0,0,d,0,color,6);
    },angle);
    left-=lengths[j];
  }
  if(lost&&progress>=.82)cross(...at(pathLength),23,red);
  if(active)guideAt(...at(Math.max(0,distance-47)),phase(progress,.74,.98));
}
function boundary(scene,i,p) {
  const current=scene.steps[i],nodes=scene.nodes.map(actor);
  rect(706,66,1138,817,38,white,slate,4);
  label(scene.scope,975,133,46,765,ink,455);
  const loc=[[244,238],[244,681],[956,465],[1627,238],[1627,681]];
  const statuses=[null,null,null,null];
  for(let j=0;j<=i;j++)statuses[scene.steps[j].edge]=scene.steps[j];
  let source,target;
  for(let k=0;k<4;k++){
    const active=k===current.edge;
    const left=k<2,top=k%2===0;
    const y=top?238:681,port=top?422:518;
    const pts=left?[[390,y],[622,y],[622,port],[796,port]]:[[1116,port],[1275,port],[1275,y],[1482,y]];
    const step=statuses[k];
    if(step?.reverse)pts.reverse();
    if(active){
      const side=left?k:k+1;
      const inward=left!==!!step.reverse;
      source=inward?side:2;target=inward?2:side;
      label(current.label,left?515:1375,y+(top?-85:85),42,750,ink,283);
    }
    boundaryPath(pts,active?p:step&&!step.lost?1:0,active?red:slate,active,active&&current.lost);
  }
  for(const [j,[x,y]] of loc.entries()){
    const lit=(j===source&&p<.8)||(j===target&&!current.lost&&p>=.76);
    const magnify=lit ? .05*Math.sin(Math.PI*p) : 0;
    icon(nodes[j],x,y,(j===2?1.18:1)+magnify,lit,p);
    label(nodes[j].label,x,y+(j===2?194:163),48,755,ink,j===2?431:396);
  }
  label(current.value,960,967,57,755,red,1450);
}
