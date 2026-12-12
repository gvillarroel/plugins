/* Seekable Canvas 2D components. Load as a classic script, including from file://. */
(() => {
  "use strict";
  const clamp = x => Math.max(0, Math.min(1, x));
  const ease = x => { x = clamp(x); return x * x * (3 - 2 * x); };
  const phase = (time, start, seconds) => seconds > 0 ? ease((time - start) / seconds) : Number(time >= start);
  // The default Line World colorset1 on a white field. Photographs and caller-supplied
  // painting callbacks keep their original colors. Fractional coverage on glyph and
  // path edges is canvas antialiasing, never a translucent graphic surface.
  const theme = {paper:"#ffffff", light:"#ffffff", ink:"#333e48", accent:"#9e1b32",
    muted:"#696969", neutral:"#b5b5b5", quiet:"#e7e7e7", line:"#cfcfcf", font:"Arial, sans-serif"};
  const transitions = ["cut", "dissolve", "tint-bridge", "iris-fill", "iris-close", "shutter-close", "step-blocks", "band-pass", "push-down", "push-left"];
  const diagrams = Object.freeze(["field-packing", "layer-preview", "isometric-layers", "module-transfer",
    "vertex-remap", "command-lanes", "shared-host", "split-clock", "pass-strip", "import-footprint", "contact-transfer", "object-route",
    "ring-handoff", "bit-probe", "message-ladder", "detail-callout", "radix-ladder", "token-gate", "resolution-fan", "queue-router", "staged-network", "interval-refinement", "trajectory-trace", "rigid-rearrangement", "pivot-rotation"]);
  const artifacts = ["speaker-id", "question-card", "caption-overlay", "editorial-split", "slide-pip", "insight-band", "dashboard-stack", "icon-card", "disc-endcard", "chart-focus", "corner-card", "orbital-caption", "numbered-step", "keypoint-list", "chart-ring",
    "guest-grid", "type-title", "cta-card", "brand-slate", "metric-callout", "concept-diagram", "circle-window", "data-chart", ...diagrams];
  const isolated = new WeakMap();

  function saved(ctx, draw) {
    ctx.save();
    try { draw(); } finally { ctx.restore(); }
  }
  function rect(ctx, x, y, w, h, color) {
    ctx.fillStyle = color; ctx.fillRect(x, y, w, h);
  }
  function disc(ctx, x, y, r, color) {
    ctx.beginPath(); ctx.arc(x, y, Math.max(0, r), 0, 2 * Math.PI);
    ctx.fillStyle = color; ctx.fill();
  }
  function clip(ctx, drawPath, drawLayer) {
    saved(ctx, () => { ctx.beginPath(); drawPath(); ctx.clip(); drawLayer(); });
  }
  function text(ctx, value, x, y, size, color, options = {}) {
    if (!(size > 0) || value == null || value === "") return;
    const family = options.font || theme.font, weight = options.weight || 400;
    const lines = String(value).split("\n");
    ctx.font = weight + " " + size + "px " + family;
    if (options.width > 0) {
      const longest = Math.max(...lines.map(line => ctx.measureText(line).width));
      if (longest > options.width) size *= options.width / longest;
    }
    const leading = options.leading || 1.16;
    if (options.height > 0) size = Math.min(size,options.height / (1+(lines.length-1)*leading));
    ctx.font = weight + " " + size + "px " + family;
    ctx.textAlign = options.align || "left"; ctx.textBaseline = "middle"; ctx.fillStyle = color;
    const gap = size * leading;
    const draw = () => lines.forEach((line,i) => ctx.fillText(line,x,y+(i-(lines.length-1)/2)*gap));
    const reveal = options.reveal ?? 1;
    if (reveal >= 1) draw();
    else if (reveal > 0) {
      const band = lines.length*gap + size*.5;
      // Uncover the type in place; already-visible areas keep their exact fill.
      clip(ctx, () => ctx.rect(x-ctx.canvas.width,y-band/2,2*ctx.canvas.width,band*reveal),draw);
    }
  }
  // Measure once per composition. Reusing the same breaks through a reveal
  // keeps the lines still, even when the surrounding panel changes width.
  const editorialLayouts = new WeakMap();
  function editorialLayout(ctx,value,font,weight,size,width,height,maxRows) {
    let cache=editorialLayouts.get(ctx);
    if(!cache) editorialLayouts.set(ctx,cache=new Map());
    const source=String(value??""), key=JSON.stringify([source,font,weight,size,width,height,maxRows]);
    if(cache.has(key)) return cache.get(key);
    ctx.font=weight+" "+size+"px "+font;
    const paragraphs=source.split("\n"), leading=1.16;
    const measure=line=>ctx.measureText(line).width;
    function fit(rows) {
      const units=1+(rows.length-1)*leading;
      const longest=Math.max(...rows.map(measure));
      const scale=Math.min(1,width/(longest||1),height/(units*size));
      return {rows,size:size*scale,width:longest*scale,height:source?units*size*scale:0,weight};
    }
    let best=fit(paragraphs);
    if(best.size<size*.80 && paragraphs.length<maxRows) {
      // Balance the lines by finding the narrowest measure for each row
      // count. Hard breaks and non-breaking spaces remain authoritative.
      const words=paragraphs.map(line=>line.match(/[^ \t]+[ \t]*/g)||[""]);
      const wrap=limit=>words.flatMap(tokens=>{
        const rows=[];
        let line="";
        for(const word of tokens) {
          if(line && measure((line+word).trimEnd())>limit) {
            rows.push(line.trimEnd());line="";
          }
          line+=word;
        }
        return [...rows,line.trimEnd()];
      });
      let right=Math.max(...paragraphs.map(measure));
      for(let count=paragraphs.length+1;count<=maxRows;count++) {
        if(height/(1+(count-1)*leading)<=best.size) break;
        let left=0;
        for(let pass=0;pass<10;pass++) {
          const mid=(left+right)/2;
          if(wrap(mid).length<=count) right=mid;
          else left=mid;
        }
        const candidate=fit(wrap(right));
        if(candidate.size>best.size*1.06) best=candidate;
        if(best.size>=size*.95) break;
      }
    }
    if(cache.size>=96) cache.clear();
    cache.set(key,best);
    return best;
  }
  function solidPaint(ctx, value, fallback) {
    if (typeof value !== "string") return fallback;
    ctx.save();
    ctx.fillStyle = fallback;
    ctx.fillStyle = value;
    const parsed = ctx.fillStyle;
    ctx.restore();
    // Canvas normalizes opaque CSS named, rgb, hsl and hex colors to six-digit sRGB.
    return /^#[0-9a-f]{6}$/i.test(parsed) ? parsed : fallback;
  }
  function resolveTheme(ctx, options={}) {
    if (!options.theme) return theme;
    const colors = {...theme};
    for (const token of Object.keys(theme)) {
      if (token === "font") colors.font = options.theme.font || theme.font;
      else if (options.theme[token]) colors[token] = solidPaint(ctx,options.theme[token],theme[token]);
    }
    return colors;
  }
  function foreground(fill, c) {
    const luminance = hex => {
      const rgb = [1,3,5].map(offset => parseInt(hex.slice(offset,offset+2),16)/255)
        .map(v => v <= .04045 ? v / 12.92 : ((v+.055)/1.055)**2.4);
      return rgb[0]*.2126 + rgb[1]*.7152 + rgb[2]*.0722;
    };
    const l = luminance(fill);
    const contrast = color => {const other = luminance(color);return (Math.max(l,other)+.05)/(Math.min(l,other)+.05);};
    return contrast(c.ink) >= contrast(c.light) ? c.ink : c.light;
  }
  function inBox(ctx, source, x, y, w, h, faceBox) {
    if (!source || w <= 0 || h <= 0) return;
    clip(ctx, () => ctx.rect(x, y, w, h), () => {
      ctx.translate(x, y);
      if (typeof source === "function") { source(ctx, w, h); return; }
      const item = source.lineWorldMedia ? source.element : source;
      if (!item) return;
      const iw = item.videoWidth || item.naturalWidth || item.width;
      const ih = item.videoHeight || item.naturalHeight || item.height;
      if (!(iw > 0 && ih > 0)) return;
      if (faceBox) {
        const [left, top, width, height] = faceBox;
        const scale = Math.min(.70*h/(height*ih),.64*w/(width*iw));
        const centerX = (left + width/2)*iw*scale;
        const centerY = (top + height/2)*ih*scale;
        rect(ctx,0,0,w,h,theme.quiet);
        ctx.drawImage(item, w/2-centerX, h/2-centerY, iw*scale, ih*scale);
        return;
      }
      const contain=source.fit==="contain", s=(contain?Math.min:Math.max)(w/iw,h/ih);
      const [fx,fy]=source.focal || [.5,.5];
      const align=(size,scaled,focus)=>contain?(size-scaled)/2:
          Math.min(0,Math.max(size-scaled,size/2-focus*scaled));
      if(contain) rect(ctx,0,0,w,h,theme.paper);
      ctx.drawImage(item,align(w,iw*s,fx),align(h,ih*s,fy),iw*s,ih*s);
    });
  }
  function composite(ctx, source, w, h, opacity) {
    if (opacity <= 0) return;
    let target = isolated.get(ctx);
    if (!target || target.width !== w || target.height !== h) {
      target = document.createElement("canvas"); target.width = w; target.height = h;
      isolated.set(ctx, target);
    }
    const other = target.getContext("2d");
    other.clearRect(0, 0, w, h);
    inBox(other, source, 0, 0, w, h);
    saved(ctx, () => { ctx.globalAlpha *= opacity; ctx.drawImage(target, 0, 0, w, h); });
  }
  function sampleTrack(progress, keys) {
    const i = keys.findIndex(([position]) => position >= progress);
    if (i <= 0) return keys[i === 0 ? 0 : keys.length - 1][1];
    const [a, v] = keys[i - 1], [b, next] = keys[i];
    return v + (next - v) * (progress - a) / (b - a);
  }
  function transition(ctx, id, progress, from, to, options = {}) {
    if (!transitions.includes(id)) throw new RangeError("Unknown transition: " + id);
    if (!Number.isFinite(progress)) throw new TypeError("progress must be finite");
    const p = clamp(progress), w = options.width || ctx.canvas.width, h = options.height || ctx.canvas.height;
    const c = resolveTheme(ctx,options), reference = options.mode === "reference";
    const layer = src => inBox(ctx, src, 0, 0, w, h);
    if (p === 0 || p === 1 || id === "cut") {
      layer(p === 1 || (id === "cut" && p >= .5) ? to : from); return;
    }
    saved(ctx, () => {
      if (id !== "push-left" && id !== "push-down" && id !== "iris-close") layer(from);
      switch (id) {
        case "dissolve": {
          if (reference) {composite(ctx,to,w,h,p);break;}
          // Solid adaptation: the diagonal reveal advances once. There is no
          // checkerboard shimmer and the two complete images never crossfade.
          const slant=.20*w, right=(w+slant)*ease(p);
          clip(ctx,()=>{
            ctx.moveTo(-slant,0);ctx.lineTo(right,0);ctx.lineTo(right-slant,h);ctx.lineTo(-slant,h);ctx.closePath();
          },()=>layer(to));break;
        }
        case "tint-bridge":
          if (!reference) {
            const band=.045*w, edge=(w+band)*ease(p);
            clip(ctx,()=>ctx.rect(0,0,Math.max(0,edge-band),h),()=>layer(to));
            rect(ctx,Math.max(0,edge-band),0,Math.min(band,edge),h,c.accent);
            break;
          }
          if (p < .5) {
            ctx.globalAlpha *= ease(p*2); rect(ctx,0,0,w,h,c.accent);
          } else {
            rect(ctx,0,0,w,h,c.accent); composite(ctx,to,w,h,ease((p-.5)*2));
          }
          break;
        case "iris-fill":
        case "iris-close": {
          const closing = id === "iris-close";
          const x = w*((options.x ?? .5) + (closing ? 0 : (options.drift ?? -.025)*p)), y = h*(options.y ?? .5);
          const radius = Math.hypot(Math.max(x,w-x), Math.max(y,h-y));
          const amount = closing ? 1-ease(p) : sampleTrack(p,[[0,0],[.125,.044],[.25,.122],[.375,.226],[.5,.36],[.625,.507],[.75,.663],[.875,.82],[1,1]]);
          if (closing) layer(to);
          clip(ctx, () => ctx.arc(x,y,radius*amount,0,Math.PI*2), () => layer(closing ? from : to)); break;
        }
        case "shutter-close": {
          const seam = clamp(options.y ?? 150/360);
          const top = h*seam*sampleTrack(p,[[0,0],[4/18,0],[6/18,.22],[9/18,.66],[13/18,.92],[17/18,1],[1,1]]);
          const bottom = h*(1-seam)*sampleTrack(p,[[0,0],[1/18,.029],[3/18,.176],[6/18,.643],[9/18,.852],[13/18,.957],[17/18,.995],[1,1]]);
          clip(ctx, () => { ctx.rect(0,0,w,top); ctx.rect(0,h-bottom,w,bottom); }, () => layer(to)); break;
        }
        case "push-left": {
          const offset = Math.round(ease(p)*w);
          inBox(ctx,from,-offset,0,w,h); inBox(ctx,to,w-offset,0,w,h); break;
        }
        case "push-down": {
          const y = Math.round(ease(p)*h);
          inBox(ctx,from,0,y,w,h); inBox(ctx,to,0,y-h,w,h); break;
        }
        case "step-blocks": {
          // Leave the outgoing plane visible behind each staggered strip.
          if (reference) rect(ctx,0,0,w,h,c.light);
          clip(ctx, () => {
            for (let i=0;i<5;i++) {
              const reveal = phase(p, .07+i*.085, .55);
              ctx.rect(0, Math.floor(h*i/5), w*reveal, Math.ceil(h/5)+1);
            }
          }, () => layer(to)); break;
        }
        case "band-pass": {
          const band = reference ? .85 : .08;
          const front = Math.min(1,ease(p)*(1+band))*h;
          const back = Math.max(0,ease(p)*(1+band)-band)*h;
          clip(ctx, () => ctx.rect(0,0,w,back), () => layer(to));
          rect(ctx,0,back,w,front-back,c.accent); break;
        }
      }
    });
  }
  // Keep comparable bars together in groups of two or three. Previously
  // drawn bars stay in place while the next measurements arrive.
  function barGroup(index, count) {
    const groups=Math.ceil(count/3);
    if (groups<=1) return 0;
    const short=Math.floor(count/groups), longGroups=count%groups;
    const longBars=(short+1)*longGroups;
    return index<longBars ? Math.floor(index/(short+1)) : longGroups+Math.floor((index-longBars)/short);
  }
  const barGroupPause=.25;
  const percentNumber=new Intl.NumberFormat("es",{useGrouping:false,maximumSignificantDigits:17});
  const percentageLabel=value=>percentNumber.format(value)+" %";

  function chart(ctx, w, h, series, c=theme, options={}) {
    rect(ctx,0,0,w,h,c.paper);
    const entries=(series || []).map((value,index)=>({value,index})).filter(item=>Number.isFinite(item.value));
    if (!entries.length) return;
    const values=entries.map(item=>item.value);
    const [low,high]=options.domain || [Math.min(0,...values),Math.max(0,...values)];
    const span=high-low||1, step=w*.85/entries.length, plotTop=h*(options.unit ? .24 : .12);
    const plotBottom=h*(options.labels?.length ? .77 : .88), plotHeight=plotBottom-plotTop;
    const baseline=plotTop+plotHeight*(high===low?1:high/span);
    if(options.unit) text(ctx,options.unit,.07*w,.08*h,.088*h,c.muted,{font:c.font,width:.84*w});
    entries.forEach(({value,index},i) => {
      const progress=options.barProgress ? options.barProgress(i,entries.length) : (options.progress??1);
      const x=w*.075+(i+.5)*step, top=baseline-plotHeight*value/span*progress;
      rect(ctx,x-.3*step,Math.min(top,baseline),step*.6,Math.abs(top-baseline),index===options.highlightIndex?c.accent:c.neutral);
      if (options.labels?.length) {
        if(progress>.96)
          text(ctx,String(value),x,top+(value<0?.05:-.05)*h,.084*h,c.ink,{font:c.font,align:"center",width:.95*step});
        text(ctx,options.labels[index],x,.94*h,.078*h,c.ink,{font:c.font,align:"center",width:.95*step});
      }
    });
  }
  function lineIcon(ctx, x, y, size, points, progress, color) {
    if (!points || points.length<2) return;
    const lengths = points.slice(1).map(([px,py],i) => Math.hypot(px-points[i][0],py-points[i][1]));
    let left = clamp(progress) * lengths.reduce((sum,len)=>sum+len,0);
    ctx.beginPath(); ctx.moveTo(x+points[0][0]*size, y+points[0][1]*size);
    for (let i=0;i<lengths.length && left>0;i++) {
      const [ax,ay]=points[i], [bx,by]=points[i+1], t=Math.min(1,left/(lengths[i]||1));
      ctx.lineTo(x+(ax+(bx-ax)*t)*size,y+(ay+(by-ay)*t)*size); left-=lengths[i];
    }
    ctx.strokeStyle=color; ctx.lineWidth=size*.022; ctx.lineJoin="round"; ctx.lineCap="round"; ctx.stroke();
  }

  // 'time' is elapsed scene time in seconds. 'props' contains user content.
  function artifact(ctx, id, time, props = {}, options = {}) {
    if (!artifacts.includes(id)) throw new RangeError("Unknown artifact: " + id);
    if (!Number.isFinite(time)) throw new TypeError("time must be finite");
    if (time < 0) return;
    const w=options.width || ctx.canvas.width, h=options.height || ctx.canvas.height, c=resolveTheme(ctx,options);
    if (diagrams.includes(id)) {
      if (!globalThis.LineWorldDiagrams) throw new Error("Load diagram-motion.js before drawing " + id);
      saved(ctx, () => globalThis.LineWorldDiagrams.draw(ctx,id,time,props,{width:w,height:h,theme:c}));
      return;
    }
    const reference=options.mode==="reference";
    const paint=(value,fallback)=>solidPaint(ctx,value,fallback);
    const title=props.title || "", detail=props.detail || "", mid={align:"center",font:c.font};
    const label=(value,x,y,size,color,opts={})=>text(ctx,value,x*w,y*h,size*h,color,{font:c.font,...opts});
    const media=()=>inBox(ctx, props.media,0,0,w,h);
    // A half-width panel on a square screen leaves too little room for a name.
    // Use the full editorial column there too. Charts have their own geometry.
    const column=h>=w;
    function layout(value,size,width,height,rows,weight=600) {
      const block=editorialLayout(ctx,value,c.font,weight,size,width,height,rows);
      options.onTextLayout?.(String(value??""),block.rows);
      return block;
    }
    function write(block,x,y,color,reveal=1,align="left") {
      text(ctx,block.rows.join("\n"),x,y,block.size,color,{font:c.font,weight:block.weight,align,reveal});
    }
    function dimensions(source) {
      const item=source?.lineWorldMedia ? source.element : source;
      return [item?.videoWidth || item?.naturalWidth || item?.width,
              item?.videoHeight || item?.naturalHeight || item?.height];
    }
    function fittedMark(mark,cx,cy,width,height) {
      const [iw,ih]=dimensions(mark);
      if(iw>0 && ih>0) {
        const scale=Math.min(width/iw,height/ih);
        width=iw*scale; height=ih*scale;
      }
      inBox(ctx,mark,cx-width/2,cy-height/2,width,height);
    }
    function stack(rows) {
      let height=0;
      const blocks=[];
      for (const [block,color,reveal,gap=0] of rows) {
        if (!block.height) continue;
        if (blocks.length) height+=gap;
        blocks.push({block,color,reveal,center:height+block.height/2});
        height+=block.height;
      }
      return {height,draw(x,y,align="left"){
        for(const row of blocks) write(row.block,x,y+row.center,row.color,row.reveal,align);
      }};
    }
    saved(ctx, () => {
      switch(id) {
        case "speaker-id": {
          if(options.deferMediaLabels) break;
          const limit=(column?.90:.44)*w, pad=(column?.04:.022)*w;
          const name=layout(title,Math.min(.085*h,.097*w),limit-2*pad,detail?(column?.145:.17)*h:.26*h,2,650);
          const role=layout(detail,Math.min(.064*h,.071*w),limit-2*pad,(column?.15:.162)*h,3,400);
          const width=column ? Math.min(limit,Math.max(.50*w,Math.max(name.width,role.width)+2*pad)) : limit;
          const x=props.side==="left"?.05*w:.95*w-width;
          const gap=detail?(column?.017:.022)*h:0, content=name.height+gap+role.height;
          const height=Math.max(content+(column?.04:.058)*h,column?.13*h:.17*h), y=.935*h-height;
          const visible=Number.isFinite(props.exitAt)?1-phase(time,props.exitAt,props.exitDuration??.55):1;
          const intro=phase(time,-.02,.45);
          clip(ctx,()=>ctx.rect(x,y,column && !reference ? width*intro : width,height*visible),()=>{
            if (!reference) rect(ctx,x,y,width*intro,height,c.paper);
            rect(ctx,x,y,(column?.012:.006)*w,height*intro,reference?c.light:c.accent);
            const top=y+(height-content)/2;
            write(name,x+pad,top+name.height/2,reference?c.light:c.ink,phase(time,.14,.33));
            write(role,x+pad,top+content-role.height/2,reference?c.light:c.muted,phase(time,.59,.40));
          });break;
        }
        case "question-card": {
          if(options.deferMediaLabels) break;
          const u=phase(time,0,.62), x=(column?.055:.05)*w;
          const bw=(column?.89:.49)*w, pad=(column?.038:.023)*w, fill=paint(props.fill,c.paper);
          const question=layout(title,Math.min(.070*h,.091*w),bw-2*pad,.24*h,column?5:3);
          const bh=question.height+(column?.047:.075)*h,y=.925*h-bh;
          clip(ctx,()=>ctx.rect(x,y,bw*u,bh),()=>{
            rect(ctx,x,y,bw,bh,fill);rect(ctx,x,y,(column?.012:.005)*w,bh,c.accent);
            if(!column || u>=1) write(question,x+pad,y+bh*.5,foreground(fill,c));
          });break;
        }
        case "caption-overlay": {
          media();
          if(options.deferMediaLabels) break;
          const caption=layout(title,Math.min(.069*h,.084*w),.80*w,.23*h,column?5:3);
          const bw=caption.width+.06*w;
          const bh=caption.height+(column?.045:.064)*h,x=(w-bw)/2;
          const subjectY=props.media?.focal?.[1]??.5;
          const overlay=props.media?.lineWorldMedia || (column && props.media);
          const position=props.position || (overlay ? (subjectY>.60?"top":"bottom") : "center");
          const y=position==="bottom"?h-bh-.065*h:position==="top"?.065*h:(h-bh)/2;
          const fill=paint(props.scrim,c.paper);
          rect(ctx,x,y,bw*phase(time,0,.46),bh,fill);
          if(time>=.46) write(caption,w/2,y+bh/2,foreground(fill,c),1,"center");
          break;
        }
        case "editorial-split": {
          rect(ctx,0,0,w,h,reference?c.accent:c.paper);
          const share=Math.min(.78,Math.max(.18,props.share??.5)), slide=1-share*phase(time,0,props.moveDuration??1.2);
          if(column) inBox(ctx,props.media,0,h*slide,w,h*share);
          else inBox(ctx,props.media,w*slide,0,w*share,h);
          const available=w*(column?.89:1-share-.10), area=h*(column?1-share:1), entry=phase(time,.12,.65);
          const head=layout(title,Math.min(.089*h,.112*w),available,area*(detail?.47:.77),5,650);
          const sub=layout(detail,Math.min(.064*h,.075*w),available,area*.27,3,400);
          const gap=detail?.058*area:0;
          write(head,.055*w,(area-gap-sub.height)/2,reference?c.light:c.ink,entry);
          write(sub,.055*w,(area+gap+head.height)/2,reference?c.light:c.muted,entry); break;
        }
        case "slide-pip": {
          let box=reference?[.858,.049,.122,.126]:column?[.70,.055,.25,.22]:[.74,.08,.20,.20];
          let slideX=0, slideY=0, slideW=w, slideH=h;
          if (column && !reference && !props.box) {
            const [iw,ih]=dimensions(props.slide);
            if (iw>0 && ih>0) {
              // A supplied slide can have content in every corner. Keep its
              // aspect ratio and reserve a separate region for the presenter.
              const scale=Math.min(.94*w/iw,(props.media ? .66 : .94)*h/ih);
              slideW=iw*scale; slideH=ih*scale;
              slideX=(w-slideW)/2;
              slideY=props.media ? .945*h-slideH : (h-slideH)/2;
              if (props.media) {
                const cameraH=slideY-.10*h, cameraW=Math.min(.78*w,cameraH*1.25);
                box=[(1-cameraW/w)/2,.05,cameraW/w,cameraH/h];
              }
            } else if (typeof props.slide==="function" && w===h) {
              // Allow responsive slides to flow inside a square's side margins.
              slideX=.035*w; slideW=.93*w;
            }
          }
          const [x,y,bw,bh]=props.box || box;
          const drawSlide=()=>inBox(ctx,props.slide,slideX,slideY,slideW,slideH);
          rect(ctx,0,0,w,h,c.paper);
          if(!props.presenter) {
            drawSlide();
            inBox(ctx,props.media,w*x,h*y,w*bw,h*bh,props.faceBox);
            break;
          }
          const entry=column?[.14,.13,.72,.52]:[.52,.13,.42,.74];
          const progress=phase(time,1.40,.78);
          const interpolate=(start,end)=>start+progress*(end-start);
          if(time<1.40) {
            if(column) {
              const name=layout(props.presenter,Math.min(.066*h,.081*w),.84*w,.23*h,3,650);
              write(name,w/2,.79*h,c.ink,1,"center");
            } else label(props.presenter,.07,.50,.078,c.ink,{weight:650,width:.42*w,height:.24*h});
          }
          if(progress>=1) {
            const reveal=phase(time,2.18,.40);
            clip(ctx,()=>ctx.rect(slideX,slideY,slideW,slideH*reveal),drawSlide);
          }
          inBox(ctx,props.media,w*interpolate(entry[0],x),h*interpolate(entry[1],y),
            w*interpolate(entry[2],bw),h*interpolate(entry[3],bh),props.faceBox);
          break;
        }
        case "insight-band": {
          media(); if(options.deferMediaLabels) break;
          const bottom=props.side==="bottom", y=bottom?.69:0;
          const fill=paint(props.fill,reference?c.accent:c.paper), ink=foreground(fill,c), enter=phase(time,0,.64);
          if (column) {
            const gap=Math.min(.018*h,.022*w);
            const block=stack([
              [layout(props.kicker,Math.min(.049*h,.056*w),.89*w,.085*h,2,500),ink,enter],
              [layout(title,Math.min(.076*h,.085*w),.89*w,.19*h,4,650),ink,enter,gap],
              [layout(detail,Math.min(.062*h,.066*w),.89*w,.16*h,3,400),ink,enter,gap],
            ]);
            const height=Math.max(.31*h,block.height+Math.min(.07*h,.092*w));
            const top=bottom?h-height:0;
            rect(ctx,0,top,w,height,fill);
            block.draw(.055*w,top+(height-block.height)/2);
            break;
          }
          rect(ctx,0,y*h,w,.31*h,fill);
          const kicker=Boolean(props.kicker);
          if(kicker) label(props.kicker,.055,y+.064,.052,ink,{width:.89*w,reveal:enter});
          label(title,.055,y+(kicker?.150:detail?.109:.155),.076,ink,
            {weight:650,width:.89*w,height:.105*h,reveal:enter});
          label(detail,.055,y+(kicker?.245:.220),.062,ink,
            {width:.89*w,height:.085*h,reveal:enter}); break;
        }
        case "dashboard-stack": {
          rect(ctx,0,0,w,h,c.paper);
          const cards=props.cards||[],beat=props.beat??2.8;
          const portrait=h>w, columns=portrait?1:Math.max(1,Math.ceil(Math.sqrt(cards.length)));
          const rows=Math.ceil(cards.length/columns);
          const cellW=.92/columns, cellH=.84/Math.max(1,rows);
          const domains=new Map();
          for(const item of cards) {
            if(item.media || !Array.isArray(item.values)) continue;
            const key=item.unit||"", previous=domains.get(key)||[0,0];
            domains.set(key,[Math.min(previous[0],...item.values),Math.max(previous[1],...item.values)]);
          }
          let nextStart=0;
          cards.forEach((item,i)=>{
            const groups=item.media ? 1 : Math.max(1,Math.ceil((item.values?.length??0)/3));
            const groupSeconds=Math.max(groups>1?.8:0,Math.min(.9,beat*.28));
            const start=nextStart;
            nextStart+=Math.max(beat,groups*groupSeconds+(groups-1)*barGroupPause+.4);
            if(time<start)return;
            const arrive=phase(time,start,groupSeconds);
            const x=(.04+(i%columns)*cellW)*w, y=(.13+Math.floor(i/columns)*cellH)*h;
            const cw=w*(cellW-.035), ch=h*(cellH-(portrait?.17*cellH:.11));
            text(ctx,item.title,x,y-h*.033,h*.036,c.ink,{font:c.font,width:cw});
            const params={...item,domain:domains.get(item.unit||""),progress:arrive};
            if(groups>1) params.barProgress=(i,n)=>phase(time,start+barGroup(i,n)*(groupSeconds+barGroupPause),groupSeconds);
            inBox(ctx,item.media||((sub,sw,sh)=>chart(sub,sw,sh,item.values,c,params)),x,y,cw,ch);
          }); break;
        }
        case "icon-card": {
          rect(ctx,0,0,w,h,c.paper);
          if (reference) rect(ctx,0,h*.91,w,h*.09,c.accent);
          const right=props.side==="right", ix=w*(right?.67:.10), tx=right?.08:.47;
          const size=Math.min(.43*h,.32*w);
          lineIcon(ctx,ix,column ? .53*h-size/2 : .27*h,size,props.points,phase(time,0,.84),c.accent);
          if (column) {
            const block=layout(title,Math.min(.077*h,.078*w),.44*w,.44*h,6,650);
            rect(ctx,w*tx,.53*h-block.height/2-.052*w,.075*w*phase(time,0,.40),.012*w,c.accent);
            write(block,tx*w,.53*h,c.ink,phase(time,.12,.68));
          } else {
            rect(ctx,w*tx,h*.28,.075*w*phase(time,0,.40),h*.009,c.accent);
            label(title,tx,.53,.077,c.ink,{weight:650,width:.44*w,height:.5*h,reveal:phase(time,.12,.68)});
          }
          break;
        }
        case "disc-endcard": {
          const fill=paint(props.fill,reference?c.accent:c.paper),face=paint(props.discFill,reference?c.light:c.accent);
          rect(ctx,0,0,w,h,fill);
          const hold=props.hold??(reference?1.45:2.4),move=props.moveDuration??(reference?.47:1.4);
          const settle=phase(time,hold,move),enter=phase(time,0,props.enterDuration??.70);
          const scale=Math.min(h,.44*w/.31);
          const edge=.195*scale/h+.025;
          const anchor=column ? Math.max(edge,Math.min(1-edge,props.finalY??.34)) : props.finalY??.34;
          const r=scale*(.31-.115*settle)*enter,cy=h*(.50+(anchor-.5)*settle);
          if(r>0){disc(ctx,w*.5,cy,r,face);
            if(props.mark && column) fittedMark(props.mark,w*.5,cy,r*1.34,r*.86);
            else if(props.mark) inBox(ctx,props.mark,w*.5-r*.67,cy-r*.43,r*1.34,r*.86);
            else text(ctx,title,w*.5,cy,r*.55,foreground(face,c),{...mid,weight:650,width:r*1.53,height:r*1.2});}
          const reveal=phase(time,hold+move*.78,.55);
          if (column && detail) {
            // Reserve the disc's final footprint throughout the reveal.
            const finalY=anchor*h;
            const extent=.195*scale;
            const below=finalY<=h/2;
            const available=(below?h-finalY:finalY)-extent-.09*h;
            const copy=layout(detail,Math.min((props.detailScale??.052)*h,.067*w),.83*w,
              Math.min(.28*h,available),4,500);
            const y=below ? Math.max(.76*h,finalY+extent+.03*h+copy.height/2)
              : Math.min(.24*h,finalY-extent-.03*h-copy.height/2);
            write(copy,w/2,y,foreground(fill,c),reveal,"center");
          } else label(detail,.5,.76,props.detailScale??.052,foreground(fill,c),{...mid,width:.8*w,height:.16*h,reveal});
          break;
        }
        case "chart-focus": {
          const box=props.box||[.18,.26,.49,.40];
          const pad=(props.padding??.055)*h;
          const x=Math.max(1,box[0]*w-pad),y=Math.max(1,box[1]*h-pad);
          const bw=Math.min(w-1,(box[0]+box[2])*w+pad)-x,bh=Math.min(h-1,(box[1]+box[3])*h+pad)-y;
          ctx.strokeStyle=c.accent;ctx.lineWidth=.006*h;
          ctx.setLineDash([2*(bw+bh),2*(bw+bh)]);
          ctx.lineDashOffset=2*(bw+bh)*(1-phase(time,0,.8));
          ctx.strokeRect(x,y,bw,bh);break;
        }
        case "corner-card": {
          rect(ctx,0,0,w,h,reference?c.accent:c.paper);
          rect(ctx,0,0,.13*w,.18*h,reference?c.ink:c.quiet);
          rect(ctx,.90*w,.79*h,.10*w,.21*h,reference?c.ink:c.quiet);
          rect(ctx,.032*w,.88*h,.07*w,.12*h,reference?c.light:c.neutral);
          if (column) {
            const copy=layout(title,Math.min(.082*h,.095*w),.72*w,.47*h,6,650);
            const rule=Math.max(.12*h,copy.height);
            rect(ctx,.105*w,.49*h-rule/2,.011*w,rule,reference?c.light:c.accent);
            write(copy,.16*w,.49*h,reference?c.light:c.ink);
          } else {
            rect(ctx,.27*w,.40*h,.005*w,.18*h,reference?c.light:c.accent);
            label(title,.30,.49,.072,reference?c.light:c.ink,{weight:600,width:.58*w,height:.34*h});
          }
          break;
        }
        case "orbital-caption": {
          if(options.deferMediaLabels) break;
          const radius=props.anchor ? .122*Math.min(h,1.05*w) : column ? Math.min(.18*h,.20*w) : .18*h;
          const edge=radius+.018*w;
          const inside=(value,span)=>column ? Math.min(span-edge,Math.max(edge,value)) : value;
          const cx=inside(w*(props.x??.72),w), cy=inside(h*(props.y??.40),h);
          if(props.anchor) {
            const [ax,ay]=[props.anchor[0]*w,props.anchor[1]*h];
            const delay=props.delay??2;
            const travel=phase(time,0,Math.max(.35,delay));
            const scale=Math.min(h,1.05*w);
            const dx=cx-ax, dy=cy-ay;
            const distance=Math.hypot(dx,dy), length=Math.max(0,distance-radius);
            const fraction=length*travel/(distance||1);
            const endX=ax+dx*fraction, endY=ay+dy*fraction;
            for(const [ink,width] of [[c.paper,.017],[c.ink,.007]]) {
              ctx.beginPath();ctx.moveTo(ax,ay);ctx.lineTo(endX,endY);
              ctx.strokeStyle=ink;ctx.lineWidth=width*scale;ctx.lineCap="round";ctx.stroke();
            }
            disc(ctx,ax,ay,.018*scale,c.paper);
            disc(ctx,ax,ay,.010*scale,c.accent);
            const entry=phase(time,Math.max(.35,delay),.45), r=entry*radius;
            if(r>0) {
              const fill=paint(props.fill,c.paper);
              disc(ctx,cx,cy,r,fill);
              ctx.strokeStyle=c.ink;ctx.lineWidth=.005*scale;ctx.stroke();
              text(ctx,title,cx,cy,.069*scale,foreground(fill,c),{...mid,weight:650,
                width:1.72*radius,height:1.40*radius,reveal:entry});
            }
            break;
          }
          const delay=props.delay??2.0, travel=phase(time,0,Math.max(.35,delay));
          const r=radius*phase(time,delay,.68), x0=.12*w, y0=.70*h;
          const arc = u => [x0+(cx-x0)*u,y0+(cy-y0)*u+.13*h*Math.sin(Math.PI*u)];
          ctx.beginPath();ctx.moveTo(x0,y0);
          for(let i=1;i<=40;i++) ctx.lineTo(...arc(travel*i/40));
          ctx.strokeStyle=c.muted;ctx.lineWidth=Math.max(1,.0025*h);ctx.stroke();
          disc(ctx,...arc(travel),.013*h,c.accent);
          if(r>0){
            const face=paint(props.fill,c.paper);
            disc(ctx,cx,cy,r,face);ctx.strokeStyle=c.muted;ctx.lineWidth=.0025*h;ctx.stroke();
            text(ctx,title,cx,cy,r*.33,foreground(face,c),{...mid,width:r*1.62,height:r*1.4});
          }break;
        }
        case "numbered-step": {
          rect(ctx,0,0,w,h,c.paper);
          const scale=Math.min(h,.13*w/.22), x=column?.19*w:.22*w,y=.50*h,r=.22*scale;
          ctx.beginPath();ctx.arc(x,y,r,-Math.PI/2,-Math.PI/2+Math.PI*1.86*phase(time,0,.56));
          ctx.lineWidth=.009*scale;ctx.strokeStyle=c.ink;ctx.stroke();
          text(ctx,props.number??1,x,y,r*1.31,c.accent,{...mid,width:r*1.54,height:r*1.40,weight:650});
          const left=x+r+.05*w;
          const step=layout(title,Math.min(.087*h,.086*w),.945*w-left,.56*h,column?8:4);
          write(step,left,y,c.ink,phase(time,.10,.65)); break;
        }
        case "keypoint-list": {
          const items=props.items||[], x=props.x??.11;
          const auto=column && props.y==null && props.spacing==null;
          const pitch=auto ? Math.min(.28,.84/Math.max(1,items.length)) : .16;
          const top=props.y ?? (auto ? .50-(items.length-1)*pitch/2 : .28);
          const spacing=Math.min(props.spacing??pitch,(.91-top)/Math.max(1,items.length-1));
          const indent=column?.055:.032;
          const lines=items.map(item=>layout(typeof item==="object"?item?.text:item,Math.min(.067*h,.080*w,spacing*.7*h),
            w*(1-x-indent-.058),h*spacing*.84,column?4:2));
          const size=Math.min(...lines.map(line=>line.size));
          items.forEach((item,i)=>saved(ctx,()=>{
            const p=phase(time,props.starts?.[i]??i*(props.beat??1.5),.60);
            const y=top+i*spacing;
            const isObject=item && typeof item==="object";
            const accent=isObject&&item.accent;
            const block=lines[i],first=h*y-(block.rows.length-1)*size*.58;
            disc(ctx,w*x,first,Math.min(size*.16,w*indent*.31)*p,accent?c.accent:c.muted);
            write({...block,size},(x+indent)*w,h*y,accent?c.accent:c.ink,p);
          }));break;
        }
        case "chart-ring": {
          const progress=phase(time,0,props.duration??1.8), val=clamp((props.value??0)/100);
          const scale=Math.min(h,.43*w/.241);
          const x=w*.5,y=h*(props.label?.44:.5),r=.22*scale, fractional=props.fractional??!reference;
          ctx.beginPath();ctx.arc(x,y,r,0,Math.PI*2);ctx.strokeStyle=paint(props.track,c.quiet);ctx.lineWidth=.042*scale;ctx.stroke();
          ctx.beginPath();ctx.arc(x,y,r,-Math.PI/2,-Math.PI/2-Math.PI*2*(fractional?val:1)*progress,true);ctx.strokeStyle=paint(props.fill,c.accent);ctx.stroke();
          if(val>0) {
            const angle=-Math.PI/2-Math.PI*2*(fractional?val:1)*progress;
            const guideRadius=r+.045*scale;
            disc(ctx,x+guideRadius*Math.cos(angle),y+guideRadius*Math.sin(angle),.012*scale,c.ink);
          }
          text(ctx,percentageLabel(props.value??0),x,y,.13*scale,c.ink,{...mid,weight:650,width:1.62*r,height:.84*r});
          label(props.label,.5,.77,.045,c.ink,{...mid,width:.80*w,height:.13*h});break;
        }
        case "guest-grid": {
          rect(ctx,0,0,w,h,c.paper);
          const guests=(props.guests || []).slice(0,4);
          const videos=guests.filter(({media})=>media?.kind==="video" || media?.tagName==="VIDEO").length;
          const fixedNames=options.completeGuestNames || guests.length+videos>3;
          const columns=guests.length===2 && h>=1.25*w ? 1 : Math.min(2,guests.length);
          const rows=Math.ceil(guests.length/Math.max(1,columns));
          const gap=.009*w;
          const cellWidth=(.88*w-gap*(columns-1))/Math.max(1,columns);
          const cellHeight=Math.min(.86*h/Math.max(1,rows)-gap/2,cellWidth*(column?1.35:.93));
          const top=(h-rows*cellHeight-(rows-1)*gap)/2;
          // All faces share one crop height even when only one name wraps.
          const names=column?guests.map(guest=>layout(guest.name,Math.min(.061*w,.15*cellHeight),
            .93*cellWidth,.43*cellHeight,3,650)):[];
          const band=column ? Math.max(.19*cellHeight,...names.map(name=>name.height+.065*cellHeight))
            : Math.min(.129*h,.29*cellHeight);
          guests.forEach((guest,index)=>{
            const row=Math.floor(index/columns);
            const rowCount=Math.min(columns,guests.length-row*columns);
            const x=(w-cellWidth*rowCount-gap*(rowCount-1))/2+(index%columns)*(cellWidth+gap);
            const y=top+row*(cellHeight+gap);
            rect(ctx,x,y,cellWidth,cellHeight,c.quiet);
            inBox(ctx,guest.media,x,y,cellWidth,cellHeight-band,guest.faceBox);
            if(!guest.name) return;
            const nameReveal=fixedNames?1:phase(time,0,.6);
            saved(ctx,()=>{
              clip(ctx,()=>ctx.rect(x,y+cellHeight-band,cellWidth*nameReveal,band),()=>{
                rect(ctx,x,y+cellHeight-band,cellWidth,band,c.paper);
                if(options.deferMediaLabels) return;
                if(column) write(names[index],x+cellWidth/2,y+cellHeight-band/2,c.ink,1,"center");
                else text(ctx,guest.name,x+.035*cellWidth,y+cellHeight-band/2,band*.65,c.ink,
                  {font:c.font,weight:650,width:.93*cellWidth,height:.85*band});
              });
            });
          });
          break;
        }
        case "type-title": {
          rect(ctx,0,0,w,h,c.paper);
          const head=layout(title,Math.min(.111*h,.121*w),.84*w,(detail?.40:.65)*h,column?6:4,650);
          const sub=layout(detail,Math.min(.067*h,.075*w,head.size*.80),.84*w,.24*h,column?5:3,400);
          const gap=detail?(column?.038:.053)*h:0;
          write(head,w/2,(h-gap-sub.height)/2,c.ink,phase(time,0,.74),"center");
          write(sub,w/2,(h+gap+head.height)/2,c.muted,phase(time,.40,.60),"center");
          break;
        }
        case "cta-card": {
          const fill=reference?c.accent:c.paper, ink=foreground(fill,c);
          rect(ctx,0,0,w,h,fill);
          const entry=phase(time,0,.70);
          if (column) {
            const block=stack([
              [layout(title,Math.min(.09*h,.105*w),.84*w,.25*h,4,650),ink,entry],
              [layout(detail,Math.min(.064*h,.068*w),.84*w,.22*h,4,400),ink,entry,Math.min(.04*h,.055*w)],
              [layout(props.cta,Math.min(.078*h,.085*w),.84*w,.20*h,3,650),
                reference?c.light:c.accent,phase(time,.42,.74),Math.min(.07*h,.12*w)]
            ]);
            block.draw(w/2,(h-block.height)/2,"center");
            break;
          }
          label(title,.5,.34,.077,ink,{...mid,weight:650,width:.84*w,height:.17*h,reveal:entry});
          label(detail,.5,.50,.067,ink,{...mid,width:.84*w,height:.14*h,reveal:entry});
          if(props.cta) {
            label(props.cta,.5,.69,.071,reference?c.light:c.accent,{...mid,weight:650,width:.82*w,height:.14*h,reveal:phase(time,.42,.74)});
          }
          break;
        }
        case "brand-slate": {
          rect(ctx,0,0,w,h,c.paper);
          const mark=props.mark;
          if(!mark) {
            if(column) write(layout(title,Math.min(.093*h,.108*w),.82*w,.64*h,6,700),w/2,h/2,c.ink,1,"center");
            else label(title,.5,.5,.093,c.ink,{...mid,weight:700,width:.76*w});
            break;
          }
          let mw=.48*w,mh=.44*h;
          const cy=(title?.41:.5)*h;
          if(!column && typeof mark!=="function"){
            const iw=mark.videoWidth || mark.naturalWidth || mark.width;
            const ih=mark.videoHeight || mark.naturalHeight || mark.height;
            if(iw>0 && ih>0){const scale=Math.min(mw/iw,mh/ih);mw=iw*scale;mh=ih*scale;}
          }
          if(column) fittedMark(mark,w/2,cy,mw,mh);
          else inBox(ctx,mark,(w-mw)/2,cy-mh/2,mw,mh);
          if(column) write(layout(title,Math.min(.064*h,.074*w),.82*w,.24*h,4),w/2,.78*h,c.ink,1,"center");
          else label(title,.5,.72,.05,c.ink,{...mid,weight:600,width:.76*w});
          break;
        }
        case "metric-callout": {
          rect(ctx,0,0,w,h,c.paper);
          if(props.media) inBox(ctx,props.media,0,0,column?w:w*.46,column?.36*h:h);
          const x=props.media&&!column?.73*w:.50*w, width=props.media&&!column?.46*w:.85*w;
          const area=props.media&&column?.64*h:h;
          const value=layout(props.value,Math.min(.217*area,.25*w),width,.24*area,1,650);
          const name=layout(props.label,Math.min(.081*area,.099*w),width,.23*area,column?4:3,650);
          const context=layout(detail,Math.min(.064*area,.073*w),width,.20*area,column?4:3,400);
          const gap1=name.height?.048*area:0,gap2=detail?.035*area:0;
          const top=h-(area+value.height+gap1+name.height+gap2+context.height)/2;
          write(value,x,top+value.height/2,c.accent,phase(time,0,.80),"center");
          write(name,x,top+value.height+gap1+name.height/2,c.ink,phase(time,.24,.68),"center");
          write(context,x,top+value.height+gap1+name.height+gap2+context.height/2,c.muted,phase(time,.38,.68),"center");
          break;
        }
        case "concept-diagram": {
          rect(ctx,0,0,w,h,c.paper);
          const nodes=props.nodes || [],cx=.50*w,cy=.50*h;
          const centerRadius=Math.min(.150*h,.13*w);
          function nodeLabel(value,x,y,r,ink){
            const size=Math.min(.071*h,.56*r),limit=1.69*r;
            ctx.font="600 "+size+"px "+c.font;
            const lines=String(value??"").split("\n").flatMap(paragraph=>{
              const rows=[""];
              for(const word of (paragraph.match(/\S+\s+\d+(?=\s|$)|\S+/g)||[])){
                const last=rows.length-1;
                const candidate=rows[last]?rows[last]+" "+word:word;
                if(rows[last] && ctx.measureText(candidate).width>limit) rows.push(word);
                else rows[last]=candidate;
              }
              return rows;
            });
            text(ctx,lines.join("\n"),x,y,Math.min(size,1.38*r/lines.length),ink,
              {...mid,weight:600,width:limit,leading:1.03});
          }
          const centers=nodes.map((node,i)=>{
            const a=2*Math.PI*i/nodes.length-Math.PI/2;
            return {x:cx+Math.cos(a)*.33*w,y:cy+Math.sin(a)*.33*h,node};
          });
          centers.forEach(({x,y,node},i)=>{
            const dx=x-cx,dy=y-cy,distance=Math.hypot(dx,dy);
            const separation=Math.min(...centers.map((other,j)=>i===j?Infinity:Math.hypot(x-other.x,y-other.y)));
            const radius=Math.min(.153*h,.13*w,separation*.45,distance-centerRadius-.017*h);
            if(radius<=0) return;
            const start=.28+.70*i;
            const edge=phase(time,start,.32);
            if(edge<=0) return;
            const leading=centerRadius/distance, end=(distance-radius)/distance;
            const head=leading+(end-leading)*edge;
            ctx.beginPath();ctx.moveTo(cx+leading*dx,cy+leading*dy);ctx.lineTo(cx+head*dx,cy+head*dy);
            ctx.strokeStyle=c.muted;ctx.lineWidth=.005*h;ctx.stroke();
            const grow=phase(time,start+.32,.38);
            if(grow>0) disc(ctx,x,y,radius*grow,c.quiet);
            if(grow>=1) nodeLabel(node,x,y,radius,c.ink);
          });
          disc(ctx,cx,cy,centerRadius,c.accent);
          nodeLabel(title,cx,cy,centerRadius,foreground(c.accent,c));
          break;
        }
        case "circle-window": {
          rect(ctx,0,0,w,h,c.paper);
          const side=props.side || (title?"left":"center");
          const x=w*(side==="left"?.28:side==="right"?.72:.5);
          const y=h*.5, radius=Math.min(.32*h,column && title ? .206*w : .26*w);
          const visible=radius*phase(time,0,.92);
          clip(ctx,()=>ctx.arc(x,y,visible,0,2*Math.PI),()=>{
            rect(ctx,x-radius,y-radius,2*radius,2*radius,c.accent);
            inBox(ctx,props.media,x-radius,y-radius,2*radius,2*radius);
          });
          if(title && column) {
            const copy=layout(title,Math.min(.072*h,.077*w),.425*w,.56*h,7,650);
            write(copy,(side==="right"?.264:.736)*w,h/2,c.ink,1,"center");
          } else if(title) label(title,side==="right"?.28:.72,.5,.072,c.ink,{...mid,weight:650,width:.42*w});
          break;
        }
        case "data-chart": {
          rect(ctx,0,0,w,h,c.paper);
          const showLabels=!options.deferMediaLabels;
          const entries=(props.values || []).map((value,i)=>({value,label:props.labels?.[i],index:i}))
            .filter(item=>Number.isFinite(item.value));
          if(!entries.length) break;
          const values=entries.map(item=>item.value);
          const low=Math.min(0,...values),high=Math.max(0,...values);
          const plotTop=detail?.34:.25, span=high-low||1, plotHeight=(.75-plotTop)*h, left=.10*w;
          const base=plotTop*h+plotHeight*(high===low?1:high/span);
          const slot=.80*w/entries.length;
          const grow=props.duration??1.25, focusHold=props.focusHold??0;
          const focusIndex=entries.findIndex(item=>item.index===(props.highlightIndex??props.activeIndex));
          const advancing=entries.length-Number(focusHold>0 && focusIndex>=0);
          const numericLabel=(value)=>{
            const unit=String(props.unit||"").trim();
            return String(value)+(unit && !["%","‰","°"].includes(unit)?" ":"")+unit;
          };
          // Preserve the wide chart when its columns can carry the words at
          // phone size. Decide from all entries before revealing any of them.
          const minimum=Math.max(.021*h,12*Math.max(1,w/390));
          ctx.font="600 "+minimum+"px "+c.font;
          const narrow=w<=h*1.25 || entries.some(({label,value})=>
            ctx.measureText(label).width>.92*slot || ctx.measureText(numericLabel(value)).width>.91*slot);
          let row;
          if(narrow) {
            const pad=.065*w, width=w-2*pad;
            const heading=layout(title,Math.min(.073*w,.085*h),width,.15*h,2,650);
            const sub=layout(detail,Math.min(.049*w,.054*h),width,.10*h,2,400);
            const head=heading.height+sub.height+(detail?.018*h:0);
            const gap=head?.04*h:0;
            const pitch=Math.min(.33*w,(.91*h-head-gap)/entries.length);
            const top=(h-head-gap-pitch*entries.length)/2;
            const inline=w>1.32*h;
            const em=Math.min((inline?.036:.052)*w,.60*pitch);
            ctx.font="600 "+em+"px "+c.font;
            const numbers=Math.min(width*(inline?.25:.43),Math.max(...values.map(n=>ctx.measureText(numericLabel(n)).width)));
            const names=inline ? Math.min(.34*w,Math.max(...entries.map(e=>ctx.measureText(e.label).width))) :
              width-numbers-.035*w;
            const plotWidth=inline ? width-names-numbers-.06*w : width;
            const baseline=pad+(inline ? names+.025*w : 0)-low/span*plotWidth;
            if(showLabels) {
              write(heading,pad,top+heading.height/2,c.ink);
              if(detail) write(sub,pad,top+head-sub.height/2,c.muted);
            }
            row=(i,category,value,focus,reveal,valueReveal,showCategory)=>{
              const y=top+head+gap+i*pitch, end=baseline+plotWidth*value/span*reveal;
              const thickness=Math.min(.046*w,(inline?.39:.18)*pitch);
              const barY=inline ? y+(pitch-thickness)/2 : y+.62*pitch;
              rect(ctx,Math.min(baseline,end),barY,Math.abs(end-baseline),thickness,focus?c.accent:c.muted);
              if(low<0) rect(ctx,baseline-.0015*w,barY-.025*pitch,.003*w,thickness+.05*pitch,c.muted);
              if(!showLabels) return;
              const middle=y+(inline?.5:.31)*pitch, ink=focus?c.accent:c.ink;
              if(showCategory) {
                const block=layout(category,em,names,(inline?.86:.54)*pitch,2,focus?600:500);
                write(block,pad,middle,ink);
              }
              text(ctx,numericLabel(value),w-pad,middle,em,ink,
                   {font:c.font,weight:600,align:"right",width:numbers,reveal:valueReveal});
            };
          } else {
            if(showLabels) {
              label(title,.10,detail?.097:.13,.065,c.ink,{weight:650,width:.80*w});
              if(detail) label(detail,.10,.174,.048,c.muted,{width:.80*w});
            }
            ctx.beginPath();ctx.moveTo(left,base);ctx.lineTo(w*.90,base);
            ctx.strokeStyle=c.muted;ctx.lineWidth=.003*h;ctx.stroke();
          }
          entries.forEach(({value,label:category},i)=>{
            const x=left+(i+.5)*slot, focus=i===focusIndex;
            const rank=i-Number(focusHold>0 && focusIndex>=0 && i>focusIndex);
            const start=focusHold+barGroup(rank,advancing)*(grow+barGroupPause);
            const p=phase(time,start,grow);
            // Keep the selected observation and scale fixed while admitting its peers.
            const visible=focusHold ? (focus?1:p) : 1;
            if(visible<=0)return;
            // A horizontal bar's center moves as it grows. Keep the source
            // identity stable across orientations, tied values and focus holds.
            options.onChartRow?.(focus,entries[i].index);
            const valueReveal=focusHold ? Number(focus || p>=.82) :
              (advancing>3 ? Number(p>=1) : phase(time,grow,.48));
            const showCategory=!focusHold || focus || p>=.34;
            if(row) {
              row(i,category,value,focus,focusHold?visible:p,valueReveal,showCategory);
              return;
            }
            const barH=value/span*plotHeight*(focusHold?1:p), barW=.64*slot*visible;
            rect(ctx,x-barW/2,Math.min(base,base-barH),barW,Math.abs(barH),focus?c.accent:c.neutral);
            if(!showLabels)return;
            text(ctx,numericLabel(value),x,base-barH+(value<0?.043:-.043)*h,focusHold?.067*h:.055*h,c.ink,
              {...mid,weight:600,width:.91*slot,reveal:valueReveal});
            if(showCategory)
              text(ctx,category,x,.865*h,focusHold?.058*h:.054*h,c.ink,{...mid,width:.92*slot});
          });
          break;
        }
      }
    });
  }
  globalThis.LineWorldMotion = Object.freeze({transition,artifact,media:inBox,chart,percentageLabel,resolveTheme,diagrams,transitions:Object.freeze(transitions),artifacts:Object.freeze(artifacts),theme:Object.freeze(theme)});
})();
