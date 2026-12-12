expected => {
  const root=document.querySelector("#stage"), data=window.VIDEO_DATA;
  const elements=sel=>Array.from(root.querySelectorAll(sel));
  const frame=root.getBoundingClientRect();
  const boxes=elements("text").map(e=>{
    const b=e.getBoundingClientRect(), m=e.getScreenCTM();
    return {text:e.textContent,b,size:parseFloat(getComputedStyle(e).fontSize)*Math.hypot(m.a,m.b)};
  });
  const outside=boxes.filter(({b})=>b.left<frame.left-.5||b.top<frame.top-.5||b.right>frame.right+.5||b.bottom>frame.bottom+.5).map(d=>d.text);
  const overlaps=[];
  for(let i=0;i<boxes.length;i++) for(let j=i+1;j<boxes.length;j++){
    const a=boxes[i].b,b=boxes[j].b;
    if(Math.min(a.right,b.right)-Math.max(a.left,b.left)>1 && Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>1)
      overlaps.push([boxes[i].text,boxes[j].text]);
  }
  // SVG line boxes omit stroke width. Include the painted ends and the full
  // bar height when checking a wrapped label against its neighboring rows.
  const markOverlaps=[];
  for(const mark of elements(".mark line,.mark circle,.record rect,.zero")){
    const bounds=mark.getBoundingClientRect(), style=getComputedStyle(mark), m=mark.getScreenCTM();
    const pad=style.stroke==="none"?0:parseFloat(style.strokeWidth)*Math.hypot(m.a,m.b)/2;
    if(style.visibility==="hidden" || !bounds.width && !pad) continue;
    for(const {text,b} of boxes){
      if(b.right>bounds.left-pad && b.left<bounds.right+pad && b.bottom>bounds.top-pad && b.top<bounds.bottom+pad)
        markOverlaps.push([text,mark.getAttribute("class")]);
    }
  }
  const roles=expected?.palette ?? window.VIDEO_PALETTE;
  const css=hex=>d3.color(hex).formatRgb();
  const allowed=new Set(["none",...Object.values(roles).map(css)]);
  const selection=expected?.selection ?? window.VIDEO_SELECTION;
  const paletteMatchesScene=root.dataset.colorset===selection.selected
    && selection.requested===(data.colorset??"auto")
    && window.snapshot().palette===root.dataset.colorset
    && Object.entries(roles).every(([key,hex])=>!window.VIDEO_PALETTE||window.VIDEO_PALETTE[key]===hex);
  const solidPaint=elements("rect,path,circle,line,text,tspan,polygon,polyline,ellipse").filter(el=>!el.closest("defs")).every(el=>{
    const style=getComputedStyle(el);
    return +style.opacity===1 && +style.fillOpacity===1 && +style.strokeOpacity===1
      && (style.fill==="none"||allowed.has(style.fill)||el.tagName==="line") && allowed.has(style.stroke);
  });
  const consistent=values=>values.length<2||Math.max(...values)-Math.min(...values)<1e-6*Math.max(1,...values.map(Math.abs));
  const locale=data.locale||"en", spanish=locale.toLowerCase().startsWith("es");
  const missingText=spanish?"Sin dato":"No data";
  const fmt=new Intl.NumberFormat(locale,{maximumSignificantDigits:21});
  const sci=new Intl.NumberFormat(locale,{notation:"scientific",maximumSignificantDigits:21});
  const show=v=>v==null?missingText:(Math.abs(v)>0 && Math.abs(v)<1e-8?sci.format(v):fmt.format(v)).replace(/^-/, "−");
  const compact=s=>s.replace(/\s/gu,"");
  const eq=(a,b)=>compact(a)===compact(b);
  const visible=e=>!!e && getComputedStyle(e).visibility==="visible" && e.getBoundingClientRect().width>0;
  // Wrapped labels split across tspans. Verify the displayed fragments as well as the complete name.
  const matches=(el,s)=>visible(el) && (el.hasAttribute("aria-label")
    ? el.getAttribute("aria-label")===s && eq(el.textContent,s) : el.textContent===s);
  const title=root.querySelector(".chart-title");
  const titleMatchesSource=data.title?matches(title||root.querySelector(".content > text"),data.title):!visible(title);
  let localizedLabels=document.documentElement.lang===locale && (root.getAttribute("lang")||locale)===locale;
  const caption=s=>elements("text").some(node=>eq(node.textContent,s));
  if(data.encoding==="paired-change")
    localizedLabels &&= caption(spanish?"○ Antes ● Después":"○ Before ● After");
  if(data.encoding==="rate-comparison")
    localizedLabels &&= caption(spanish?"Casos / total observado":"Cases / observed total");
  if(data.encoding==="pooled-rate"){
    const keys=spanish
      ? ["Casos / total de cada grupo","Suma de los casos","Suma de las bases","Porcentaje conjunto"]
      : ["Cases / total in each group","Sum of cases","Sum of group totals","Overall percentage"];
    if(data.records.every(d=>d.denominator))
      keys.push(spanish?"Media con igual peso por grupo":"Mean with equal weight per group");
    localizedLabels &&= keys.every(caption);
  }
  let sourceLabels=true;
  if(data.kind!=="time-series"){
    const rows=elements(".record"), rate=["rate-comparison","pooled-rate"].includes(data.encoding);
    sourceLabels=rows.length===data.records.length && data.records.every((d,i)=>{
      const counts=rate?" · "+show(d.numerator)+" / "+show(d.denominator):"";
      return rows[i].dataset.entityId===d.id && matches(rows[i].querySelector(".source-label"),d.label+counts);
    });
  }
  let numericTimeSpacing=true,timeUnitVisible=true,thresholdMatchesScale=true;
  let values=[],scale=true,validMarks=true,calendarSpacing=true,visibleNumbers=true;
  if(data.kind==="time-series"){
    const circles=elements(".observation"), missing=elements(".missing");
    if(missing.length){
      localizedLabels &&= elements("text").some(el=>visible(el)&&eq(el.textContent,"× "+missingText))
        && missing.every(el=>el.querySelector("title")?.textContent.endsWith(" · "+missingText));
    }
    const numericTime=data.timeUnit!==undefined, key=numericTime?"t":"date";
    const points=new Map(circles.map(e=>[e.dataset[key],{value:+e.dataset.value,x:+e.getAttribute("cx"),y:+e.getAttribute("cy"),shown:visible(e)}]));
    for(const e of missing) points.set(e.dataset[key],{value:null,x:e.getBBox().x+e.getBBox().width/2,shown:visible(e)});
    const ordered=data.observations.map(d=>points.get(String(d[key])));
    values=ordered.map(d=>d?.value);
    const lastShown=ordered.findLastIndex(p=>p?.shown);
    const current=data.observations[lastShown];
    const dateFormat=new Intl.DateTimeFormat(locale,{timeZone:"UTC",day:"numeric",month:"short",year:"numeric"});
    sourceLabels=!!current && root.querySelector("#timeline")?.dataset.entityId===(data.id||"series")
      && matches(root.querySelector(".last-date"),numericTime
        ? data.timeUnit+" · "+show(current.t) : dateFormat.format(Date.parse(current.date)));
    visibleNumbers=!!current && matches(root.querySelector(".last-value"),show(current.value));
    const ySlopes=[];
    const present=ordered.filter(d=>d && d.value!==null);
    if(data.threshold){
      const level=root.querySelector(".threshold-line"), key=root.querySelector(".threshold-key");
      const label=root.querySelector(".threshold-label");
      const dashed=node=>visible(node) && getComputedStyle(node).strokeDasharray!=="none"
        && getComputedStyle(node).stroke===css(roles.reference);
      thresholdMatchesScale=dashed(level) && dashed(key)
        && matches(label,data.threshold.label+" · "+show(data.threshold.value))
        && Math.abs(+level.getAttribute("x1")-ordered[0].x)<.01
        && Math.abs(+level.getAttribute("x2")-ordered.at(-1).x)<.01
        && level.getAttribute("y1")===level.getAttribute("y2");
      if(thresholdMatchesScale){
        const b=key.getBoundingClientRect();
        thresholdMatchesScale=b.left>=frame.left && !boxes.some(({b:r})=>
          b.left<r.right && b.right>r.left && b.top>=r.top && b.bottom<=r.bottom);
        present.push({value:data.threshold.value,y:+level.getAttribute("y1")});
      }
    }
    for(let i=1;i<present.length;i++) if(present[i].value!==present[0].value)
      ySlopes.push((present[i].y-present[0].y)/(present[i].value-present[0].value));
    scale=consistent(ySlopes)&&ySlopes.every(s=>s<0)
      && present.every(d=>d.value!==present[0].value || Math.abs(d.y-present[0].y)<.01);
    const coordinates=data.observations.map(d=>numericTime ? d.t : Date.parse(d.date));
    const start=coordinates[0],span=coordinates.at(-1)-start;
    const firstX=ordered[0]?.x,lastX=ordered.at(-1)?.x;
    const spacing=lastX>firstX && ordered.every((point,i)=>{
      const expected=firstX+(coordinates[i]-start)/span*(lastX-firstX);
      return point && Math.abs(point.x-expected)<.01;
    });
    if(numericTime){
      numericTimeSpacing=spacing;
      const date=root.querySelector(".last-date");
      timeUnitVisible=sourceLabels && (date.getAttribute("aria-label")||date.textContent).startsWith(data.timeUnit+" · ");
    } else calendarSpacing=spacing;
    const segments=data.observations.filter((d,i)=>d.value!==null&&(i===0||data.observations[i-1].value===null)).length;
    const moves=(root.querySelector(".trend")?.getAttribute("d")||"").match(/M/g)||[];
    const complete=!data.revealObservations || window.snapshot().seconds>=data.duration*.65;
    validMarks=lastShown>=0 && (!complete || lastShown===ordered.length-1)
      && ordered.every((p,i)=>p && p.shown===(i<=lastShown))
      && circles.length+missing.length===data.observations.length&&moves.length===segments;
  } else if(data.encoding==="pooled-rate"){
    const rows=elements(".record"), counts=data.records, widths=[], starts=[];
    const pool=expected?.pool??window.VIDEO_POOL;
    for(const [i,d] of counts.entries()){
      const row=rows[i];
      if(!row || row.dataset.entityId!==d.id){validMarks=false;continue;}
      const value=row.querySelector(".source-value");
      if(!value){visibleNumbers=false;continue;}
      values.push(JSON.parse(value.dataset.value));
      visibleNumbers &&= matches(value,d.value==null?missingText:show(d.value)+" %");
      for(const field of ["numerator","denominator"]){
        const mark=row.querySelector("."+field);
        const width=+mark.getAttribute("width");
        starts.push(+mark.getAttribute("x"));
        if(d[field]) widths.push(width/d[field]); else validMarks &&= width===0;
      }
    }
    scale=consistent(starts)&&consistent(widths)&&widths.every(s=>s>0);
    const expression=key=>root.querySelector(".pooled-"+key+" .expression")?.textContent||"";
    const total=field=>counts.reduce((a,d)=>a+d[field],0);
    for(const field of ["numerator","denominator"]){
      const expected=counts.map(d=>show(d[field])).join("+")+"="+show(total(field));
      validMarks &&= eq(expression(field),expected);
    }
    const part=total("numerator"), base=total("denominator");
    if(base){
      visibleNumbers &&= pool?.result!=null && eq(expression("result"),
        show(part)+"/"+show(base)+(pool.resultExact?"=":"≈")+show(pool.result)+"%");
    }else validMarks &&= eq(expression("result"),spanish?"0 / 0 · Sin porcentaje definido":"0 / 0 · Percentage undefined");
    if(counts.every(d=>d.denominator)){
      const lhs="("+counts.map(d=>show(d.value)+"%").join("+")+")÷"+show(counts.length);
      visibleNumbers &&= pool?.mean!=null && eq(expression("mean"),lhs+(pool.meanExact?"=":"≈")+show(pool.mean)+"%");
    }else validMarks &&= !expression("mean");
  } else {
    const texts=elements(".source-value"), marks=elements(".mark");
    values=texts.map(e=>e.hasAttribute("data-value")?JSON.parse(e.dataset.value):+e.textContent);
    visibleNumbers=texts.length===data.records.length && data.records.every((d,i)=>{
      const label=data.encoding==="paired-change" ? show(d.before)+" → "+show(d.after)
        : (data.signed && d.value>0?"+":"")+show(d.value)+(data.encoding==="rate-comparison" && d.value!=null?" %":"");
      return texts[i].closest(".record")?.dataset.entityId===d.id && matches(texts[i],label);
    });
    const slopes=[], zeros=[];
    for(let i=0;i<data.records.length;i++){
      const d=data.records[i], mark=marks[i], line=mark?.querySelector(".value-mark");
      if(data.encoding==="paired-change"){
        if(!mark || mark.dataset.entityId!==d.id){validMarks=false;continue}
        const cx=el=>+el.getAttribute("cx"), link=mark.querySelector(".pair-link");
        if(!!link!==(d.before!=null && d.after!=null)) validMarks=false;
        for(const role of ["before","after"]){
          const dot=mark.querySelector("."+role);
          if(!!dot!==(d[role]!=null)){validMarks=false;continue}
          if(!dot) continue;
          const origin=elements(".zero")[0];
          if(!origin){validMarks=false;continue}
          const zero=+origin.getAttribute("x1");
          if(d[role]!==0) slopes.push((cx(dot)-zero)/d[role]);
          else if(Math.abs(cx(dot)-zero)>1e-6) validMarks=false;
          if(link && Math.abs(cx(dot)-Number(link.getAttribute(role==="before"?"x1":"x2")))>1e-6)
            validMarks=false;
        }
        continue;
      }
      if(!mark||mark.dataset.entityId!==d.id||((d.value===null)!==(!line))){validMarks=false;continue}
      if(!line) continue;
      const x1=+line.getAttribute("x1"), x2=+line.getAttribute("x2");
      zeros.push(x1);
      if(d.value!==0) slopes.push((x2-x1)/d.value);
      else if(Math.abs(x2-x1)>1e-6) validMarks=false;
    }
    scale=consistent(zeros)&&consistent(slopes)&&slopes.every(s=>s>0);
  }
  return {outside,overlaps,markOverlaps,values,scale,validMarks,calendarSpacing,numericTimeSpacing,timeUnitVisible,solidPaint,visibleNumbers,
    sourceLabels,titleMatchesSource,localizedLabels,paletteMatchesScene,thresholdMatchesScale:thresholdMatchesScale&&scale,
    minFontPx:Math.min(...boxes.map(b=>b.size)),unitsVisible:matches(root.querySelector(".unit"),data.unit)};
}
