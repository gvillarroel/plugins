/* Source-timed diagram studies. A single normalized clock drives all connected figures. */
(() => {
  "use strict";
  const unit = value => Math.min(1, Math.max(0, value));
  const ease = value => { const t = unit(value); return t * t * (3 - 2 * t); };
  const ramp = (p, start, end) => ease((p - start) / (end - start));
  const mix = (a, b, t) => a + (b - a) * t;

  function box(g, x, y, w, h, fill, radius=0) {
    if (w <= 0 || h <= 0) return;
    g.fillStyle = fill;
    g.beginPath();
    g.roundRect(x, y, w, h, Math.min(radius, w/2, h/2));
    g.fill();
  }
  function dot(g, x, y, radius, fill) {
    if (radius <= 0) return;
    g.fillStyle = fill;
    g.beginPath();
    g.arc(x, y, radius, 0, 2*Math.PI);
    g.fill();
  }
  function line(g, x1, y1, x2, y2, color, width=2) {
    if (width <= 0) return;
    g.strokeStyle = color;
    g.lineWidth = width;
    g.beginPath();
    g.moveTo(x1, y1);
    g.lineTo(x2, y2);
    g.stroke();
  }
  function poly(g, points, color) {
    g.fillStyle = color;
    g.beginPath();
    points.forEach(([x,y], i) => i ? g.lineTo(x, y) : g.moveTo(x,y));
    g.closePath();
    g.fill();
  }
  const fonts = new WeakMap();
  function label(g, value, x, y, size, fill, align="left", maxWidth=Infinity, weight=500) {
    if (!value || size <= 0 || maxWidth <= 0) return;
    const family = fonts.get(g) || "Arial, sans-serif";
    g.font = weight + " " + size + "px " + family;
    const measured = g.measureText(value).width;
    if (measured > maxWidth) g.font = weight + " " + (size * maxWidth / measured) + "px " + family;
    g.textAlign = align;
    g.textBaseline = "middle";
    g.fillStyle = fill;
    g.fillText(value, x, y);
  }
  // These figures reflow in a 360-unit column on square and portrait canvases.
  // Balance two lines by measured width so a long title keeps its emphasis.
  function columnHeading(g, text, c) {
    if (!text) return 14;
    g.font = "650 22px " + fonts.get(g);
    const words = text.trim().split(/\s+/);
    let lines = [text], width = g.measureText(text).width;
    if (width > 320 || text.includes("\n")) {
      for (let cut = 1; cut < words.length; ++cut) {
        const pair = [words.slice(0,cut).join(" "), words.slice(cut).join(" ")];
        const longest = Math.max(...pair.map(v => g.measureText(v).width));
        if (longest < width) { lines = pair; width = longest; }
      }
    }
    const size = Math.min(22, 22 * 320 / width);
    lines.forEach((v,i) => label(g,v,20,30+i*26,size,c.ink,"left",320,650));
    return 51 + (lines.length-1)*26;
  }
  function fieldPacking(g, p, labels, c, props, column) {
    const split = ramp(p, .17, .33);
    // Keep the 16-byte grid at its original pitch and flow it below the fields.
    const height = column*440/360;
    if (column) g.scale(360/440,360/440);
    const w = column ? 389 : mix(524, 379, split);
    const h = column ? Math.min(250,height*.39) : mix(308, 265, split);
    const margin = column ? Math.max(20,(height-654)/4) : 0;
    const x = column ? 25 : mix(218, 50, split);
    const y = column ? mix((height-h)/2,margin,split) : mix(105, 100, split);
    const previewW = 389;
    const previewH = column ? Math.min(218,height*.30) : 218;
    const previewX = column ? 25 : mix(996, 515, split);
    // Bring the grid and output in together from below the moving field list.
    const entry = (height-h+previewH+89)/2 * (1-split);
    const previewY = column ? height-previewH-margin+entry : 100;
    const gridY = column ? (h+height-previewH-69)/2+entry : 348;
    const colors = [c.accent, c.neutral, c.ink, c.muted];
    const fields = [
      { first: 0, count: 12 }, { first: 12, count: 4 },
      { first: 16, count: 12 }, { first: 32, count: 12 },
    ];
    function fieldY(i) { return column ? y+(i+.5)*h/4 : y + 72 + i * (h - 107) / 3; }
    function cell(index) {
      return [previewX + 2 + (index % 16) * 24.3, gridY + Math.floor(index / 16) * 24.3];
    }

    // Field identity is stationary in the left panel while its byte copies leave.
    box(g, x, y, w, h, c.quiet, 10);
    for (let i = 0; i < 4; i++) {
      const arrive = ramp(p, .016 * i, .064 + .02 * i);
      g.save();
      const fy = fieldY(i);
      if (i > 0) {
        g.beginPath();
        g.rect(x+19,fy-21,(w-38)*arrive,48);
        g.clip();
      }
      label(g, labels[i], x + 30, fy, column ? 23 : 27, c.ink, "left", w - 118, 550);
      const separator = fy+(column ? h/8 : 24);
      if (i < 3) line(g, x + 30, separator, x + w - 30, separator, c.line, 1);
      box(g, x + w - 56, fy - 7, 14, 14, colors[i], 2);
      g.restore();
    }
    if (split <= 0) return;

    box(g, previewX, previewY, previewW, previewH, c.ink, 9);
    for (let i = 0; i < 48; i++) {
      const [cx, cy] = cell(i);
      box(g, cx, cy, 20, 20, c.quiet, 2);
    }

    const flights = [];
    fields.forEach(({ first, count }, field) => {
      const sourceX = x + w - 49;
      const sourceY = fieldY(field);
      for (let i = 0; i < count; i++) {
        const start = .30 + field * .081 + i * .0044;
        const u = ramp(p, start, start + .17);
        if (u <= 0) continue;
        const [cx, cy] = cell(first + i);
        const tx = cx + 10;
        const ty = cy + 10;
        // In a column use the outside margin to clear every other field marker.
        const bx = column
          ? mix(mix(sourceX,x+w+8,ramp(u,0,.22)),tx,ramp(u,.65,1))
          : (1-u)*(1-u)*sourceX + 2*(1-u)*u*(sourceX+10) + u*u*tx;
        const by = column
          ? mix(sourceY,ty,ramp(u,.12,.83))
          : (1-u)*(1-u)*sourceY + 2*(1-u)*u*(ty+8) + u*u*ty;
        const size = mix(8, 20, u);
        flights.push({bx, by, size, paint:colors[field]});
      }
    });
    flights.forEach(({bx,by,size,paint}) => box(g,bx-size/2,by-size/2,size,size,paint,2));

    const output = ramp(p,.736,.83);
    if (output > 0) {
      g.save();
      g.beginPath();
      g.rect(previewX + 3, previewY + 3, previewW - 6, previewH - 6);
      g.clip();
      for (let i = 0; i < Math.ceil(72*output); i++) {
        const drift = (p-.736) * 2.1;
        const u = ((i * .61803398875 + drift * (.05 + (i%3)*.024)) % 1 + 1) % 1;
        const v = ((i * .754877666 + Math.cos(i*.7+drift*3)*.045) % 1 + 1) % 1;
        const px = previewX + 8 + (previewW - 16)*u;
        const py = previewY + 9 + (previewH - 18)*v;
        dot(g, px, py, i%5 === 0 ? 3.8 : 1.6 + .45 * (i%3), i%4 === 0 ? c.paper : (i%3 ? c.neutral : c.accent));
      }
      g.restore();
    }
  }

  function layerPreview(g, p, labels, c, props, column) {
    const reframe = ramp(p, .04, .22);
    const stackX = column ? 20 : mix(287, 82, reframe);
    const stackW = column ? 320 : mix(385, 324, reframe);
    const pitch = column ? Math.min(46,column*.075) : 49;
    const baseH = column ? pitch*1.2 : 73, chipH = column ? pitch-3 : 34;
    const gap = column ? 12 : 18;
    const viewportScale = column ? Math.min(320/439,(column-5*pitch-baseH-gap-52)/261) : 1;
    const margin = (column-5*pitch-baseH-gap-261*viewportScale)/3;
    const baseY = column ? mix(column/2,margin+5*pitch+gap,reframe) : 355;
    const ceiling = baseY - gap - (column ? pitch : 39) - 4*pitch*ramp(p,.22,.40);
    const previewX = column ? (360-439*viewportScale)/2 : mix(990, 454, reframe);
    const previewY = column ? mix(column,column-margin-261*viewportScale,reframe) : 114;
    const viewport = { x: previewX, y: previewY, w: 439, h: 261 };
    const starts = [.392,.454,.518,.582];
    const levels = starts.map(t => ramp(p, t, t+.072));
    const siding = ramp(p, .68, .75) * (1-ramp(p, .80, .89));

    box(g, stackX, baseY, stackW, baseH, c.quiet, 5);
    label(g, "WebGPU", stackX+stackW/2, baseY + (column ? baseH/2 : 37), column ? 18 : 28, c.ink, "center", stackW - 30, 650);
    box(g, stackX, baseY - (column ? 9 : 12), stackW, column ? 6 : 9, c.accent, 2);
    const topLabels = ["Bucle", "Pases", "Shaders"];
    topLabels.forEach((v,i) => {
      const bw = (stackW - 8)/3;
      const chipX = stackX + i*(bw+4);
      box(g,chipX,ceiling,bw,chipH,c.quiet,3);
      label(g,v,chipX+bw/2,ceiling+chipH/2,17,c.ink,"center",bw-8,550);
    });
    if (reframe <= 0) return;

    for (let i = 0; i < 4; i++) {
      if (levels[i] <= 0) continue;
      const reveal = levels[i];
      const rowY = baseY - gap - (i+1)*pitch;
      const rowH = column ? pitch-3 : 44;
      const dy = column ? 0 : 6*(1-reveal);
      g.save();
      g.beginPath();
      g.rect(stackX,rowY,stackW*reveal,rowH+1);
      g.clip();
      const isLead = i === 3;
      const fill = isLead ? c.accent : [c.neutral, c.quiet, c.neutral][i];
      box(g, stackX, rowY+dy, stackW, rowH, fill, 3);
      label(g, labels[i], stackX+18, rowY+rowH/2+dy, column ? 17 : 23, isLead ? c.light : c.ink, "left", stackW-34, 550);
      g.restore();
    }
    if (siding > 0) {
      g.save();
      const y = baseY-gap-4*pitch, coverH = 4*pitch-2;
      g.beginPath();
      g.rect(stackX, y, stackW*siding, coverH);
      g.clip();
      box(g,stackX,y,stackW,coverH,c.ink,3);
      label(g,"Motor",stackX+stackW/2,y+coverH/2,column ? 21 : 32,c.light,"center",stackW-40,600);
      g.restore();
    }

    // This original pavilion holds the same camera pose as shading is assembled.
    const {x,y,w,h} = viewport;
    g.save();
    g.translate(x,y);
    if (column) g.scale(viewportScale,viewportScale);
    g.beginPath();
    g.roundRect(0,0,w,h,9);
    g.clip();
    box(g,0,0,w,h,c.quiet);
    const plate = ramp(p,.28,.41);
    const pyramid = [[219,70],[163,171],[275,171]];
    poly(g,pyramid,c.ink);
    g.beginPath();
    g.rect(0,0,w*plate,h);
    g.clip();
    box(g,0,0,w,h,c.quiet);
    const floor = [[20,185],[226,78],[423,172],[215,254]];
    poly(g,floor,c.line);
    function prism(cx,cy,rise,radius,front,right,roof) {
      const rightP=[cx+radius,cy], nose=[cx,cy+radius*.47], leftP=[cx-radius,cy];
      poly(g, [leftP,nose,[nose[0],nose[1]-rise],[leftP[0],leftP[1]-rise]],front);
      poly(g, [nose,rightP,[rightP[0],rightP[1]-rise],[nose[0],nose[1]-rise]],right);
      poly(g, [[cx-radius,cy-rise],[cx,cy-rise-radius*.47],[cx+radius,cy-rise],[cx,cy-rise+radius*.47]],roof);
    }
    const towers = [[143,151,61,28],[226,125,77,30],[303,158,54,26],[206,193,33,35]];
    g.save();
    g.beginPath();
    g.rect(0,0,w*levels[1],h);
    g.clip();
    towers.forEach(([ox,oy,rise,r]) => {
      const shift = rise*.62;
      poly(g,[[ox-r,oy],[ox,oy+r*.47],[ox+shift+4,oy+r*.47+17],[ox-r+shift,oy+15]],c.neutral);
    });
    g.restore();
    towers.forEach(([ox,oy,rise,r],i) => {
      prism(ox,oy,rise,r,c.neutral,c.muted,c.paper);
      if (levels[2] > 0) {
        g.save();
        g.beginPath();
        g.rect(0,0,w*levels[2],h);
        g.clip();
        prism(ox,oy,rise,r,i===1 ? c.accent : c.neutral,c.ink,c.paper);
        g.restore();
      }
    });
    if (levels[3] > 0) {
      g.save();
      g.beginPath();
      g.rect(0,0,w*levels[3],h);
      g.clip();
      line(g,38,192,213,258,c.paper,2);
      for (let i=0;i<5;i++) {
        const sx=62+i*28, sy=181+i*11;
        dot(g,sx,sy,2.5,c.accent);
      }
      g.restore();
    }
    g.restore();

  }
  // Front, side and top use the same projected axes as the receiving socket.
  function slab(g, x, y, w, d, h, name, selected, c, slope) {
    const a = [x, y], b = [x+w, y+w*slope], e = [x+d, y-d*.5], f = [b[0]+d, b[1]-d*.5];
    const down = v => [v[0], v[1]+h];
    poly(g, [a,b,down(b),down(a)], selected ? c.accent : c.quiet);
    poly(g, [b,f,down(f),down(b)], selected ? c.ink : c.neutral);
    poly(g, [a,e,f,b], selected ? c.accent : c.line);
    line(g, a[0],a[1],b[0],b[1], c.paper, 1.7);
    g.save();
    g.transform(1,slope,0,1,x+13,y+13*slope);
    label(g,name,0,h*.51,Math.min(20,h*.6), selected ? c.paper : c.ink,"left",w-26,600);
    g.restore();
  }

  function isometricLayers(g, p, labels, c, props, column) {
    const shift = ramp(p,.09,.37);
    const x = column ? mix(105,18,shift) : mix(354,112,shift);
    const y = column ? column*.56 : 301, step = column ? Math.min(54,column*.095) : 47;
    const w = column ? 124 : 184, d = column ? 26 : 68, h = step-1;
    const targetX = column ? 180 : 576, targetY = column ? column*.65 : 340;
    // A shallower projection keeps neighboring label bounds distinct in a square.
    const slope = column ? Math.min(.28,(step-20)/105) : .34;
    const floor = ramp(p,.17,.37);
    if (floor > 0) {
      // Construct the well around the resting slab's exact footprint.
      g.save();
      g.translate(targetX+(w+d)/2,targetY+h+(slope*w-.5*d)/2);
      g.scale(floor,floor);
      function rim(pad, color) {
        const a = w/2+pad, b = d/2+pad;
        const project = (u,v) => [u+v,slope*u-.5*v];
        poly(g,[project(-a,-b),project(-a,b),project(a,b),project(a,-b)],color);
      }
      rim(column ? 9 : 15,c.muted);
      rim(column ? 6 : 11,c.paper);
      rim(0,c.quiet);
      g.restore();
    }
    for (let i=0; i<labels.length-1; i++) {
      slab(g,x,y-i*step,w,d,h,labels[i],false,c,slope);
    }
    const travel = ramp(p,.39,.82);
    const lift = (column ? 24 : 56)*Math.sin(Math.PI*travel);
    const activeY = y - (labels.length - 1)*step;
    // Slide clear of the other faces before descending in the narrow lane.
    slab(g,mix(x,targetX,column ? ramp(travel,0,.53) : travel),
      mix(activeY,targetY,column ? ramp(travel,.49,1) : travel)-lift,
      w,d,h,labels.at(-1),true,c,slope);
  }

  // Split only at a word boundary and only when it buys legibility. Keep
  // both lines at the same size and leave the row's baseline fixed.
  function columnLabel(g, text, x, y, width, size, ink, align="left", weight=500) {
    g.font = weight + " " + size + "px " + fonts.get(g);
    const measure = value => g.measureText(value).width;
    const full = measure(text);
    let best = full, parts;
    if (full>width*1.1 && full<=width*4) {
      for (const match of text.matchAll(/\s+/g)) {
        const left = text.slice(0,match.index), right = text.slice(match.index+match[0].length);
        if (!left || !right) continue;
        const span = Math.max(measure(left),measure(right));
        if (span<best) { best=span; parts=[left,right]; }
      }
    }
    if (!parts || best>full*.90) return label(g,text,x,y,size,ink,align,width,weight);
    const em = Math.min(size,size*width/best);
    parts.forEach((part,i)=>label(g,part,x,y+(i-.5)*em*1.1,em,ink,align,width,weight));
  }

  function moduleTransfer(g, p, labels, c, props, column) {
    const focus = props.highlightIndex ?? 1;
    const left = column ? 19 : 48, top = column ? column*.06 : 75;
    const rowX = column ? 193 : 532, rowY = top+(column ? 7 : 17);
    const rowW = column ? 140 : 380, rowH = column ? Math.min(51,column*.078) : 56;
    const gap = column ? Math.min(13,column*.016) : 16;
    const frameW = column ? rowW+14 : 414, frameH = column ? 5*rowH+4*gap+14 : 378;
    const dock = column ? mix(frameH,rowH+14,ramp(p,.52,.65)) : frameH;
    box(g,left,top,frameW,dock,c.line,9);
    box(g,left+2,top+2,frameW-4,dock-4,c.paper,7);
    // Leave through the selected row's own slot before travelling up.
    // A diagonal path masks the remaining inventory, especially from row 5.
    const travel = column ? rowX-left-7 : 467;
    const bend = focus ? .16+.36*travel/(travel+focus*(rowH+gap)) : .52;
    const slide = ramp(p,.16,bend), rise = focus ? ramp(p,bend,.52) : 1;
    for (let i=0; i<labels.length; i++) {
      const y = rowY+i*(rowH+gap);
      if (i===focus) {
        box(g,rowX,y,rowW,rowH,c.line,4);
        box(g,rowX+2,y+2,rowW-4,rowH-4,c.paper,3);
        g.save();
        g.setLineDash([4,6]);
        line(g,rowX+12,y+rowH/2,rowX+rowW-12,y+rowH/2,c.line,2);
        g.restore();
      } else {
        box(g,rowX,y,rowW,rowH,c.quiet,4);
        label(g,labels[i],rowX+(column ? 8 : 18),y+rowH/2,column ? 17 : 26,c.ink,"left",rowW-(column ? 16 : 40));
      }
    }
    const x = mix(rowX,left+(column ? 7 : 17),slide), y = mix(rowY+focus*(rowH+gap),rowY,rise);
    box(g,x,y,rowW,rowH,c.accent,4);
    label(g,labels[focus],x+(column ? 8 : 18),y+rowH/2,column ? 17 : 26,c.paper,"left",rowW-(column ? 16 : 40),600);
    // Two columns are dependent on the arrival of the selected module.
    const columns = [
      {title:"Entradas", x:left+(column ? 2 : 20), items:props.inputs ?? ["root","tamaño","objetivo"], start:.55},
      {title:"Salidas", x:left+(column ? 174 : 218), items:props.outputs ?? ["vista","proyección"], start:.71}
    ];
    for (const col of columns) {
      const open = ramp(p,col.start,col.start+.16);
      if (!open) continue;
      const caption = column ? top+frameH+(column-top-frameH)*.22 : top+117;
      const rule = caption+(column ? 17 : 24), width = column ? 145 : 174;
      if (column) {
        const start = left+frameW/2, branch = top+frameH+7;
        const end = col === columns[0] ? start : col.x+width/2;
        line(g,start,top+dock,start,mix(top+dock,branch,open),c.line,2);
        if (open === 1) {
          line(g,start,branch,end,branch,c.line,2);
          line(g,end,branch,end,caption-16,c.line,2);
          dot(g,end,caption-16,3,c.accent);
        }
      }
      label(g,col.title,col.x,caption,column ? 18 : 24,c.ink,"left",width,600);
      line(g,col.x,rule,col.x+width*open,rule,c.line,2);
      col.items.forEach((item,i) => {
        const by = column ? rule+(column-rule)*(i+.68)/3.35 : top+181+i*67;
        if (open < (i+.3)/col.items.length) return;
        columnLabel(g,item,col.x,by,width,column ? 17 : 23,c.ink);
      });
    }
  }

  function sharedHost(g, p, labels, c, props, column) {
    const zoom = ramp(p,.26,.47), topology = ramp(p,.73,.96);
    const expand = ramp(topology,.64,1);
    const cx = column ? 180 : 480, cy = column ? column*mix(.5,.24,topology) : mix(262,134,topology);
    const cardW = column ? mix(mix(204,124,zoom),158,expand) : mix(292,242,zoom);
    const cardH = column ? mix(mix(192,150,zoom),84,topology) : mix(mix(239,202,zoom),104,topology);
    const adapterW = column ? mix(89,142,expand) : 246, adapterH = column ? 83 : mix(150,104,topology);
    const adapterY = column ? column*mix(.5,.75,topology) : mix(262,376,topology);
    const top = cy-cardH/2;
    // The two sockets are structural. Rendering sample API names here would
    // assert the same implementation for every user-supplied pair of clients.
    const ports = [0,1].map(i => ({
      y:cy+(i ? (column ? 44 : 60) : 12)*(1-topology),
      open:ramp(p,.07+.09*i,.16+.09*i)
    }));
    function adapter(side, open) {
      if (!open) return;
      const s = side ? 1 : -1;
      const center = cx+s*(column ? mix(123,87,expand) : mix(309,226,topology));
      const innerX = center - s*adapterW/2;
      const portX = cx+s*cardW/2;
      const cable = ramp(open,0,.23), unfold = ramp(open,.23,1);
      const endX = mix(portX,mix(innerX,center,topology),cable);
      for (const {y} of ports) {
        line(g,portX,y,endX,y,c.muted,3);
        // Once the adapter drops below its port, keep the elbow attached
        // throughout the descent. The card masks any interior segment.
        const joinY = Math.max(y,adapterY-adapterH/2);
        line(g,endX,y,endX,joinY,c.muted,3);
      }
      const width = adapterW*unfold;
      box(g,innerX+(s<0?-width:0),adapterY-adapterH/2,width,adapterH,c.quiet,6);
      if (unfold===1) {
        columnLabel(g,labels[side?2:0],center,adapterY,adapterW-(column ? 10 : 32),column ? 17 : 27,c.ink,"center",600);
      }
    }
    adapter(0,ramp(p,.27,.47));
    adapter(1,ramp(p,.48,.67));
    box(g,cx-cardW/2,top,cardW,cardH,c.accent,7);
    columnLabel(g,labels[1],cx,top+mix(column ? 37 : 47,cardH/2,ramp(topology,.33,1)),
      column ? cardW-16 : 220,column ? 19 : 28,c.paper,"center",650);
    for (const {y,open} of ports) {
      const width = (cardW-48)*open*(1-ramp(topology,0,.32));
      if (width>0) {
        box(g,cx-width/2,y-11,width,22,c.paper,11);
        if (width>48) {
          dot(g,cx-width/2+12,y,5,c.accent);
          dot(g,cx+width/2-12,y,5,c.accent);
        }
      }
      for (const s of [-1,1]) {
        const x=cx+s*cardW/2;
        dot(g,x,y,9*open,c.paper);
        dot(g,x,y,5.5*open,c.ink);
      }
    }
  }
  function passStrip(g, p, labels, c, props, column) {
    const x = 50, w = 860, top = 36, viewportH = 211;
    const lighting = ramp(p,.07,.17);
    const lamps = ramp(p,.17,.26);
    // The upper result holds its camera, even when attention moves down to the frame.
    g.save();
    const previewScale = 320/860, previewY = column*.056;
    if (column) {
      g.translate(20-x*previewScale,previewY-top*previewScale);
      g.scale(previewScale,previewScale);
    }
    g.beginPath();
    g.roundRect(x,top,w,viewportH,7);
    g.clip();
    box(g,x,top,w,viewportH,c.quiet);
    box(g,x,top+140,w,71,c.line);
    const postXs = [178, 378, 578, 778];
    const archTop = top + 43, baseline = top + 171;
    for (let i=0;i<3;i++) {
      const left=postXs[i], right=postXs[i+1], cx=(left+right)/2;
      box(g,left,archTop,right-left,baseline-archTop,c.neutral);
      g.fillStyle=c.ink;
      g.beginPath();
      g.moveTo(left+18,baseline);
      g.lineTo(left+18,archTop+97);
      g.bezierCurveTo(left+18,archTop+6,right-18,archTop+6,right-18,archTop+97);
      g.lineTo(right-18,baseline);
      g.closePath();
      g.fill();
      if (lighting>0) {
        g.save();
        g.beginPath();
        g.rect(left+18,archTop+14,(right-left-36)*lighting,baseline-archTop-13);
        g.clip();
        poly(g,[[left+18,baseline],[left+49,baseline-29],[left+96,baseline-23],[left+69,baseline]],c.muted);
        g.restore();
      }
      if (lamps>0) {
        line(g,cx,archTop+37,cx,archTop+55,c.muted,2);
        const radius=5+7*lamps;
        dot(g,cx,archTop+59,radius,c.accent);
        dot(g,cx,archTop+59,3+2*lamps,c.paper);
      }
    }
    postXs.forEach(px => {
      box(g,px-7,archTop+16,14,baseline-archTop-14,c.quiet);
      box(g,px-12,archTop+8,24,10,c.muted);
      box(g,px-14,baseline-4,28,8,c.muted);
    });
    box(g,postXs[0]-16,archTop-9,632,15,c.muted);
    box(g,postXs[0]-20,baseline+4,640,5,c.muted);
    g.restore();

    const stage = [0.32,.43,.54,.65];
    const progresses=stage.map(start=>ramp(p,start,start+.088));
    const submitted=ramp(p,.76,.84);
    const focused=submitted>0 ? -1 : stage.findLastIndex(start=>p>=start);
    if (column) {
      // Pair each pass with its own recording call in a single readable row.
      const begin = previewY + viewportH*previewScale + column*.05;
      const pitch = (column-begin-previewY)/6;
      const names = ["Encoder",...labels,"Submit"];
      const levels = [ramp(p,.25,.32),...progresses,submitted];
      box(g,138,begin+pitch,202,4*pitch-4,c.quiet,5);
      names.forEach((name,i) => {
        const progress = levels[i], y = begin+i*pitch, mid = y+pitch/2-2;
        const active = i === 5 || (i>0 && focused === i-1);
        if (progress > 0) {
          const ink = i===0 ? c.ink : active ? c.accent : c.neutral;
          box(g,20,y,94*progress,pitch-4,ink,4);
          if (progress>.97) label(g,name,67,mid,16,i===0 || active ? c.paper : c.ink,"center",86,600);
        }
        if (i===0 || i===5) return;
        if (active) box(g,138,y,4,pitch-4,c.accent,2);
        label(g,name+".record(frame)",149,mid,16,active ? c.accent : c.ink,"left",185,active ? 650 : 500);
        const annotate = ramp(p,.79+(i-1)*.032,.85+(i-1)*.032);
        if (annotate>0) line(g,137,mid,mix(137,116,annotate),mid,c.neutral,1.6);
        if (annotate>.95) dot(g,116,mid,3,c.muted);
      });
      return;
    }
    const stripY=263, stripH=40, startW=116, endW=120;
    const segmentW=(w-startW-endW-15)/4;
    const segmentXs=stage.map((_,i)=>x+startW+3+i*(segmentW+3));
    const endX=x+w-endW;
    if (p>.25) {
      const intro=ramp(p,.25,.32);
      g.save();
      g.beginPath();
      g.rect(x,stripY,startW*intro,stripH);
      g.clip();
      box(g,x,stripY,startW,stripH,c.ink,3);
      label(g,"Encoder",x+startW/2,stripY+stripH/2,22,c.paper,"center",startW-10,600);
      g.restore();
    }
    for (let i=0;i<4;i++) {
      if (progresses[i]<=0) continue;
      const sx=segmentXs[i];
      const active=focused===i;
      g.save();
      g.beginPath();
      g.rect(sx,stripY,segmentW*progresses[i],stripH);
      g.clip();
      box(g,sx,stripY,segmentW,stripH,active ? c.accent : c.neutral,3);
      label(g,labels[i],sx+segmentW/2,stripY+stripH/2,22,active ? c.paper : c.ink,"center",segmentW-12,600);
      g.restore();
    }
    if (submitted>0) {
      g.save();
      g.beginPath();
      g.rect(endX,stripY,endW*submitted,stripH);
      g.clip();
      box(g,endX,stripY,endW,stripH,c.accent,3);
      label(g,"Submit",endX+endW/2,stripY+stripH/2,22,c.paper,"center",endW-12,650);
      g.restore();
    }

    const codeY=325, codeH=176;
    box(g,x,codeY,w,codeH,c.quiet,6);
    for (let i=0;i<4;i++) {
      const rowY=codeY+25+i*41;
      const active=focused===i;
      if (active) box(g,x+1,rowY-14,5,28,c.accent,1);
      label(g,labels[i]+".record(frame)",x+24,rowY,23,active ? c.accent : c.ink,"left",w*.48,active ? 650 : 500);
      const annotate=ramp(p,.79+i*.032,.85+i*.032);
      if (annotate>0) {
        const ruleX=x+w*.50, end=x+w*.71;
        line(g,ruleX,rowY,mix(ruleX,end,annotate),rowY,c.neutral,1.6);
        if (annotate>.95) {
          dot(g,end,rowY,3,c.muted);
          label(g,labels[i],end+14,rowY,22,c.ink,"left",w*.25,550);
        }
      }
    }
  }
  function importFootprint(g, p, labels, c, props = {}, column) {
    // The source's light cells were counted in three individual frames. Shared
    // indices deliberately remain shared rather than partitioning the bundle.
    const data = props.footprint || {
      total: 212, unit: 'kB',
      groups: [
        [0,1,2,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,40,41,43,62,126,127,128,129,130,131,133,171,172,173,174,175],
        [1,2,7,14,40,41,42,43,60,61,126,127,128,129,130,133,146,147,148,149,150,151,152,153,154,155,156,157,158,159,160,161,164,170],
        [2,3,4,5,6,7,8,16,17,18,19,20,21,22,23,24,25,26]
      ]
    };
    const take = p < 0.60 ? 0 : p < 0.79 ? 1 : 2;
    const selected = new Set(data.groups[take]);
    const counting = p >= 0.27, breakdown = p >= 0.44;
    const zoom = ramp(p, 0.255, 0.44);
    const columns = Math.min(data.total, Math.ceil(Math.sqrt(data.total * 1.75)));
    const rows = Math.ceil(data.total / columns);
    const gridX = column ? 20 : 48, gridY = column ? Math.max(45,column*.098) : 107;
    const gridW = column ? 320 : 494, gridH = column ? Math.min(185,column*.29) : 273;
    const finalPitch = Math.min(gridW / columns, gridH / rows, 110);
    const pitch = mix(174, finalPitch, zoom);
    const gap = pitch * 0.13;
    const originX = gridX + mix(6, (gridW - finalPitch * columns) / 2, zoom) + gap/2;
    const originY = gridY + mix(6, (gridH - finalPitch * rows) / 2, zoom) + gap/2;
    const memberships = new Uint8Array(data.total);
    for (const group of data.groups) for (const cell of group) memberships[cell]++;

    label(g, data.total + ' ' + data.unit, gridX, column ? gridY/2+2 : 66, column ? 23 : 38, c.ink, 'left', gridW, 650);
    g.save();
    g.beginPath();
    g.rect(gridX,gridY,gridW,gridH);
    g.clip();
    for (let index=0; index<data.total; index++) {
      const x = originX + (index % columns) * pitch;
      const y = originY + Math.floor(index / columns) * pitch;
      const ink = breakdown && selected.has(index) ? c.accent : counting ? c.neutral : c.quiet;
      box(g,x,y,pitch-gap,pitch-gap,ink,Math.min(4,pitch*.065));
    }
    g.restore();

    // The same address always refers to the same cell, including when two
    // groups share it. Keep previous counts visible for a direct comparison.
    const listX = column ? 20 : 590, right = column ? 340 : 912;
    const caption = column ? gridY+gridH+column*.053 : 66;
    const footer = column ? column-Math.max(76,column*.2) : 407;
    const stride = column ? (footer-caption-15)/3 : 91;
    label(g, 'Por grupo', listX, caption, column ? 17 : 26, c.ink, 'left', 310, 600);
    labels.forEach((name,i) => {
      const y = column ? caption+15+(i+.5)*stride : 152+i*91;
      const lineY = y-(column ? stride/2 : 45);
      line(g,listX,lineY,right,lineY,c.line,column ? 1 : 2);
      const active = breakdown && take===i;
      const color = active ? c.accent : c.ink;
      const flag = column ? Math.min(37,.7*stride) : 44;
      if (active) box(g,listX,y-flag/2,6,flag,color,3);
      columnLabel(g,name,listX+20,y,226,column ? 17 : 24,color,'left',active?650:500);
      if (breakdown && i<=take) {
        label(g,String(data.groups[i].length),right,y,column ? 20 : 31,color,'right',66,650);
      }
    });
    if (breakdown) {
      // These three counts are disjoint, unlike the module totals above.
      const counts = [0,0,0];
      for (const n of memberships) counts[Math.min(n,2)]++;
      line(g,gridX,footer,right,footer,c.line,2);
      ['Sin grupo','En un grupo','En varios grupos'].forEach((name,i) => {
        if (column) {
          const center = 72+i*108;
          label(g,String(counts[i]),center,footer+(column-footer)*.26,20,c.ink,'center',96,650);
          columnLabel(g,name,center,footer+(column-footer)*.65,99,16,c.ink,'center');
          return;
        }
        const x = 48+i*288;
        label(g,String(counts[i]),x,459,31,c.ink,'left',60,650);
        label(g,name,x+72,459,22,c.ink,'left',202);
      });
    }
  }
  function vertexRemap(g, p, labels, c, props, column) {
    // The 15 by 25 parameter grid has 14 by 24 cells and two triangles per cell.
    const columns = 15, rows = 25;
    const codeTop = column ? column*.64 : 300;
    const center = column ? (codeTop+36)/2 : 156.5;
    const factor = column ? Math.min(.82,(codeTop-124)/200) : 1;
    const left = column ? 92-79*factor : 280, right = column ? 92+79*factor : 438;
    const top = center-89.5*factor, bottom = center+89.5*factor;
    const axis = column ? 273 : 687;
    const sample = (row, col) => {
      const u = col / (columns - 1), v = row / (rows - 1);
      const angle = u * Math.PI * 2 - Math.PI / 2;
      const tier = (3 * v) % 1;
      const radius = (1 - v) * (1 - 0.54 * tier) * 57*factor;
      return [axis + Math.cos(angle) * radius, bottom-2*factor - v*183*factor + Math.sin(angle) * radius * 0.21];
    };
    const surface = ramp(p, 0.65, 0.91);
    const triangles = (columns-1)*(rows-1)*2;
    if (column) {
      label(g,String(columns*rows),20,28,22,c.ink,"left",47,650);
      label(g,labels[0],70,28,16,c.muted,"left",106);
      if (surface > 0) {
        label(g,String(triangles),195,28,22,c.ink,"left",47,650);
        label(g,"triángulos",245,28,16,c.muted,"left",95);
      }
      line(g,20,48,340,48,c.line,1);
      box(g,15,codeTop,330,column-codeTop-14,c.quiet,7);
    } else {
      box(g, 48, 42, 864, 242, c.line, 9);
      box(g, 50, 44, 860, 238, c.paper, 8);
      box(g, 48, 300, 864, 197, c.quiet, 9);
      label(g, String(columns * rows), 72, 116, 48, c.ink, 'left', 154, 650);
      label(g, labels[0], 74, 148, 20, c.muted, 'left', 176);
      if (surface > 0) {
        label(g, String(triangles), 72, 211, 42, c.ink, 'left', 154, 650);
        label(g, 'triángulos', 74, 240, 20, c.muted);
      }
    }
    for (let col = 0; col < columns; col++) {
      const x = mix(left, right, col / (columns - 1));
      line(g, x, top, x, bottom, c.quiet, 1);
    }
    for (let row = 0; row < rows; row++) {
      const y = mix(bottom, top, row / (rows - 1));
      line(g, left, y, right, y, c.quiet, 1);
    }
    label(g, 'u', (left + right) / 2, bottom + 19, column ? 16 : 15, c.muted, 'center');
    label(g, 'v', left - 15, (top + bottom) / 2 + 5, column ? 16 : 15, c.muted, 'center');
    const route = ramp(p, 0.15, 0.22);
    if (route > 0) {
      const x = column ? right+10 : 463, y = column ? center : 162;
      const endpoint = mix(x,column ? axis-57*factor-10 : 578,route);
      line(g,x,y,endpoint,y,c.neutral);
      poly(g,[[endpoint,y],[endpoint-8,y-4],[endpoint-8,y+4]],c.muted);
      // Keep the caption above every vertex path during the transfer.
      label(g,'f (u, v)',column ? 183 : 519,column ? top-17 : 144,column ? 16 : 18,c.ink,'center');
    }
    // Paint the back of each ring before its front. The seam uses both u endpoints.
    const sectors = Array.from({ length: columns - 1 }, (_, col) => col)
      .sort((a, b) => Math.sin((a + 0.5) * 2 * Math.PI / (columns - 1) - Math.PI / 2)
        - Math.sin((b + 0.5) * 2 * Math.PI / (columns - 1) - Math.PI / 2));
    for (let row = 0; row < Math.floor(surface * (rows - 1) + 1e-7); row++) {
      for (const col of sectors) {
        const a = sample(row, col), b = sample(row, col + 1);
        const d = sample(row + 1, col), e = sample(row + 1, col + 1);
        poly(g, [a, b, d], c.accent);
        poly(g, [b, e, d], c.accent);
        line(g, b[0], b[1], d[0], d[1], c.neutral, 0.8);
        line(g, a[0], a[1], b[0], b[1], c.paper, 0.8);
      }
    }
    for (let row = 0; row < rows; row++) {
      const v = row / (rows - 1);
      for (let col = 0; col < columns; col++) {
        const u = col / (columns - 1);
        const launch = 0.25 + v * 0.235 + u * 0.026;
        const travel = ramp(p, launch, launch + 0.115);
        const [destinationX, destinationY] = sample(row, col);
        const x = mix(mix(left, right, u), destinationX, travel);
        const y = mix(mix(bottom, top, v), destinationY, travel);
        const filled = surface > 0 && v <= surface;
        dot(g,x,y,(filled ? 1.38 : 1.85)*Math.max(.75,factor),
          filled ? c.paper : travel > 0 && travel < 1 ? c.accent : c.ink);
      }
    }
    if (column) {
      const pitch = (column-codeTop-14)/4;
      const formula = "(x, y, z) = (r(v) cos θ, h × v, r(v) sin θ)";
      label(g,labels[1]+" (u, v)",31,codeTop+pitch*.56,17,c.ink,"left",296,600);
      if (p>=.13 && p<.68) box(g,22,codeTop+pitch,4,2*pitch,c.accent,2);
      label(g,"θ = 2πu",34,codeTop+pitch*1.5,16,c.muted);
      label(g,formula,34,codeTop+pitch*2.5,16,c.ink,"left",303);
      if (surface>0) {
        box(g,22,codeTop+pitch*3.08,4,pitch*.8,c.accent,2);
        label(g,"2 × 14 × 24 = 672",34,codeTop+pitch*3.5,16,c.ink);
      }
      return;
    }
    const codeX = 78, secondY = 394;
    label(g, labels[1] + ' (u, v)', codeX, 351, 23, c.ink, 'left', 760, 600);
    if (p >= 0.13 && p < 0.68) box(g, 62, secondY - 21, 4, 61, c.accent, 2);
    label(g, 'θ = 2πu', codeX + 20, secondY, 21, c.muted);
    label(g, '(x, y, z) = (r(v) cos θ, h × v, r(v) sin θ)', codeX + 20, 435, 21, c.ink, 'left', 780);
    if (surface > 0) {
      box(g, 62, 451, 4, 28, c.accent, 2);
      label(g, '2 × 14 × 24 = 672', codeX + 20, 473, 19, c.ink);
    }
  }

  function commandLanes(g, p, labels, c, props, column) {
    const spread = ramp(p, 0.29, 0.37);
    const result = ramp(p, 0.54, 0.65);
    const compare = ramp(p, 0.79, 0.88);
    const top = mix(173, 83, spread), bottom = mix(368, 464, spread);
    const busX = column ? 325 : 890, laneX = column ? 20 : 467;
    const stride = (column-59)/4;
    const ys = column ? labels.map((_,i) => 48+stride*(i+.58)) : [157, 235, mix(270, 313, spread), 391];
    if (column) {
      ys[2] = mix(column*.52,ys[2],spread);
      const start = mix(column*.52,ys[0],spread)-19;
      const end = mix(column*.52,ys[3],spread)+19;
      box(g,busX,start,12,end-start,c.muted,2);
      label(g,"GPU",338,start-15,17,c.ink,"right",64,650);
    } else {
      box(g, 52, top, 383, bottom - top, c.line, 10);
      box(g, 54, top + 2, 379, bottom - top - 4, c.paper, 9);
      box(g, busX, mix(204, 137, spread), 20, mix(133, 274, spread), c.muted, 2);
      label(g, 'GPU', busX + 10, mix(187, 120, spread), 18, c.ink, 'center', 80, 650);
    }
    const ops = ['beginPass', 'viewport', 'pipeline', 'bind', 'draw', 'end'];
    const fractions = [0.19, mix(0.94, 0.67, compare), 0.38, 0.28];
    const active = p > 0.65;
    for (let row = 0; row < 4; row++) {
      const expansion = row === 2 ? 1 : spread;
      if (expansion <= 0) continue;
      if (row !== 2 && (column ? spread < .6 : ys[row] < top + 25 || ys[row] > bottom - 25)) continue;
      const y = ys[row], selected = row === 1 && active;
      const strip = row === 2 ? mix(53, 30, spread) : 30 * spread;
      const laneWidth = (busX - laneX) * expansion;
      const textX = row === 2 ? mix(78, 82, spread) : 82;
      const textSize = row === 2 ? mix(32, 22, spread) : 22;
      if (column) {
        if (selected) box(g,20,y-43,4,19,c.accent,2);
        label(g,labels[row]+".record()",selected ? 32 : 20,y-(row===2 ? mix(45,33,spread) : 33),
          17,selected ? c.accent : c.ink,"left",248,selected ? 650 : 500);
      } else {
        if (selected) {
          box(g, 56, y - 21, 5, 41, c.accent, 2);
          box(g, 66, y - 20, 355, 40, c.quiet, 4);
        }
        label(g, labels[row] + '.record()', textX, y + 7, textSize, selected ? c.accent : c.ink, 'left', 337, selected ? 650 : 500);
        line(g, 435, y, laneX, y, c.neutral, 2);
      }
      box(g, laneX, y - strip / 2, laneWidth, strip, c.quiet, 2);
      g.save();
      g.beginPath(); g.rect(laneX, y - strip / 2, laneWidth, strip); g.clip();
      if (p < 0.55) {
        if (row === 2 && spread < 0.85) {
          const step = column ? 102 : 156, speed = column ? 2475 : 2850;
          for (let n = 0; n < ops.length; n++) {
            const width = column ? 94 : 117;
            const x = laneX - (column ? 94 : 110) + speed * p - n * step;
            box(g, x, y - 17, width, 34, c.neutral, 4);
            if (!column || (x>=laneX && x+width<=busX)) {
              label(g,ops[n],x+width/2,y+(column ? 0 : 6),16,c.ink,'center',width-8,600);
            }
          }
        } else {
          const step = 13, start = (p - 0.32) * 3500;
          for (let n = 0; n < 31; n++) {
            const x = laneX + start - n * step - row * 26;
            box(g, x, y - 7, 5 + (n % 3) * 2, 14, n % 3 ? c.neutral : c.muted);
          }
        }
      }
      if (result > 0) {
        const w = laneWidth * fractions[row] * result;
        box(g, busX - w, y - strip / 2, w, strip, selected ? c.accent : c.muted, 2);
        if (selected) label(g, compare > 0.5 ? 'toon' : 'PBR', busX - w + 12, y+(column ? 0 : 6), 17, c.paper, 'left', w - 20, 600);
      }
      g.restore();
    }
  }

  function splitClock(g, p, labels, c, props, column) {
    const origin = column ? 30 : 210, pitch = column ? 39 : 82;
    const top = column ? column*.34 : 212, bottom = column ? column*.71 : 337;
    const boxW = column ? 19 : 39, period = 8;
    if (column) {
      const caption = column*.122;
      box(g,20,caption-22,320,44,c.quiet,6);
      label(g,"render (",36,caption,19,c.ink);
      label(g,"worker",108,caption,19,c.accent,"left",96,650);
      label(g,")",177,caption,19,c.ink);
      label(g,labels[0],20,top-19,18,c.ink,"left",245,600);
      label(g,labels[1],20,bottom+86,18,c.ink,"left",320,600);
      label(g,"vsync",340,top-19,16,c.muted,"right");
    } else {
      box(g, 51, 57, 860, 59, c.quiet, 8);
      label(g, 'render (', 73, 95, 25, c.ink);
      label(g, 'worker', 166, 95, 25, c.accent, 'left', 130, 650);
      label(g, ')', 253, 95, 25, c.ink);
      label(g, labels[0], 52, top + 38, 21, c.ink, 'left', 132, 600);
      label(g, labels[1], 52, bottom + 38, 21, c.ink, 'left', 132, 600);
    }
    for (const y of [top,bottom]) box(g,origin-11,y,column ? 321 : 710,67,c.quiet,4);
    const overrun = ramp(p, 0.66, 0.78);
    for (let i = 0; i < period; i++) {
      const x = origin + pitch * i;
      const first = ramp(p, -0.028 + i * 0.014, 0.011 + i * 0.014);
      const second = ramp(p, 0.30 + i * 0.013, 0.37 + i * 0.013);
      if (first > 0) box(g, x + 6, top + 8, (column ? 15 : 25) * first, 51, c.muted, 2);
      // A longer worker frame absorbs the fifth dispatch; the UI keeps every beat.
      const dispatched = i === 4 ? 1 - overrun : 1;
      if (first * dispatched > 0) box(g, x, top + 8, 3 * first * dispatched, 51, c.ink);
      if (second * dispatched > 0) {
        const reach = (bottom - (top + 59)) * second * dispatched;
        line(g, x + 1.5, top + 59, x + 1.5, top + 59 + reach, c.neutral, 1.5);
      }
      const duration = i === 3 ? boxW + pitch * overrun : boxW * dispatched;
      if (second * duration > 0) box(g, x, bottom + 8, duration * second, 51, c.accent, 2);
    }
    if (!column) label(g, 'vsync', origin - 2, top - 14, 16, c.muted);
  }
  function objectRoute(g, p, unused, c, props, column) {
    const visits = props.stops;
    const named = s => typeof s === "string" && s.length > 0 && s.trim() === s;
    if (!named(props.objectLabel) || !Array.isArray(visits) || visits.length < 2 || !visits.every(named)) {
      throw new RangeError("object-route requires objectLabel and a sequence of named stops");
    }
    const stations = [...new Set(visits)];
    if (stations.length < 2 || stations.length > 8) throw new RangeError("object-route requires two to eight distinct stations");
    const header = column ? columnHeading(g,props.title,c) : 0;
    const inset = column ? header+62 : stations.length === 2 ? 198 : 129;
    const pitch = (column ? column-inset-34 : 960-2*inset) / (stations.length - 1);
    const stationX = new Map(stations.map((name, i) => [name, inset + pitch * i]));
    const baseline = column ? 108 : 333;
    const phase = p * (visits.length - 1);
    const leg = Math.min(visits.length - 2, Math.floor(phase));
    const progress = ramp(phase - leg, .18, .78);
    const start = stationX.get(visits[leg]), end = stationX.get(visits[leg + 1]);
    const lift = (a, b) => a === b ? 0 : column ?
      Math.min(62, 18 + Math.abs(b-a) * .16) + (a > b ? 14 : 0) :
      Math.min(128, 40 + Math.abs(b-a) * .13) + (a > b ? 26 : 0);

    function point(a, b, u) {
      return [mix(a,b,u), baseline - 4 * lift(a,b) * u * (1-u)];
    }
    function trail(a, b, u, paint) {
      if (a === b || u <= 0) return;
      const [x,y] = point(a,b,u);
      // Subdivide the quadratic at u so the trail always ends on the object.
      g.beginPath();
      g.moveTo(a, baseline);
      g.quadraticCurveTo(mix(a,b,u/2), baseline - 2 * lift(a,b) * u, x, y);
      g.strokeStyle = paint; g.lineWidth = 3; g.stroke();
      if (u >= .56) {
        const [mx,my] = point(a,b,.5);
        const dir = Math.sign(b-a);
        line(g,mx-6*dir,my-5,mx+dir,my,paint,2.5);
        line(g,mx-6*dir,my+5,mx+dir,my,paint,2.5);
      }
    }
    if (column) {
      label(g,props.objectLabel,20,header+15,19,c.accent,"left",320,700);
      // Transpose only the route, retaining upright station labels.
      g.save(); g.transform(0,1,1,0,0,0);
    } else label(g, props.title, 51, 61, 32, c.ink, "left", 858, 650);
    const visited = new Set(visits.slice(0, leg + 1));
    const past = new Set();
    for (let i = 0; i < leg; i++) {
      const a = stationX.get(visits[i]), b = stationX.get(visits[i+1]);
      const edge = a + "/" + b;
      if (!past.has(edge)) trail(a,b,1,c.line);
      past.add(edge);
    }
    trail(start,end,progress,c.muted);
    if (column) g.restore();
    if (progress === 1) visited.add(visits[leg + 1]);

    stations.forEach((name, index) => {
      const x = stationX.get(name);
      if (column) {
        const radius = Math.min(14,pitch*.41);
        dot(g,baseline,x,radius,visited.has(name) ? c.ink : c.neutral);
        dot(g,baseline,x,radius-3,c.paper);
        if (pitch >= 44) columnLabel(g,name,137,x,203,18,c.ink,"left",600);
        else label(g,name,137,x,16,c.ink,"left",203,600);
        return;
      }
      const stagger = stations.length > 4;
      const y = baseline + (stagger && index % 2 ? 108 : 55);
      const width = Math.min(229, pitch * (stagger ? 1.85 : .92));
      line(g,x,baseline+13,x,y-19,c.line,2);
      dot(g,x,baseline,15,visited.has(name) ? c.ink : c.neutral);
      dot(g,x,baseline,11,c.paper);
      g.font = "600 26px " + fonts.get(g);
      const words = name.split(/\s+/);
      if (words.length > 1 && g.measureText(name).width > width) {
        let cut = 1;
        while (cut < words.length - 1 && g.measureText(words.slice(0,cut+1).join(" ")).width <= width) cut++;
        label(g,words.slice(0,cut).join(" "),x,y,26,c.ink,"center",width,600);
        label(g,words.slice(cut).join(" "),x,y+29,26,c.ink,"center",width,600);
      } else {
        label(g,name,x,y,26,c.ink,"center",width,600);
      }
    });
    const position = point(start,end,progress);
    const [x,y] = column ? position.reverse() : position;
    poly(g, [[x-11,y-5],[x-5,y-12],[x+6,y-12],[x+12,y-5],
             [x+12,y+5],[x+6,y+12],[x-5,y+12],[x-11,y+5]], c.accent);
    dot(g,x,y,3,c.light);
    if (column) return;
    g.font = "700 27px " + fonts.get(g);
    const nameWidth = Math.min(228,g.measureText(props.objectLabel).width);
    box(g,x-nameWidth/2-4,y-50,nameWidth+8,32,c.paper,3);
    label(g,props.objectLabel,x,y-34,27,c.accent,"center",228,700);
  }

  function contactTransfer(g, p, labels, c, props, column) {
    const lever = (props.drive ?? "lever") === "lever";
    const displace = props.effect === "displace";
    const approach = ramp(p, .12, .50);
    const pressure = ramp(p, .50, .64);
    const release = ramp(p, .68, .88);
    const depth = displace ? 28 * pressure : 0;
    const axis = 472, rest = 302, surface = 380;
    const halfWidth = displace ? 44 : 66;
    const face = mix(mix(rest, surface, approach) + depth, rest, release);
    const pinY = face - 185;
    const pivotX = 295, pivotY = 174, radius = axis - pivotX;
    // The lever pin follows a circle. A short horizontal slot lets the rod
    // stay on its guide while taking the pin's full vertical displacement.
    const angle = Math.asin((pinY - pivotY) / radius);
    const pinX = pivotX + radius * Math.cos(angle);
    const gripX = pivotX + 300 * Math.cos(angle);
    const gripY = pivotY + 300 * Math.sin(angle);
    const capY = pinY - 13;
    // The same rigid mechanism fits a narrow frame when the unused left
    // margin is removed. Fan out only the leaders, never the moving joints.
    const compactScale = .45;
    let spread = 1;
    if (column) {
      const top = columnHeading(g,props.title,c);
      const room = column-top-20;
      spread = Math.min(2.25, (room-45)/(396*compactScale));
      g.save();
      g.translate(18-242*compactScale, top+room/2-264*compactScale);
      g.scale(compactScale,compactScale);
    } else label(g, props.title, 51, 43, 32, c.ink, "left", 862, 650);
    const guide = y => 264 + (y-264)*spread;

    // All callouts end at their physical part. Only the endpoints follow it.
    function partName(name, y, color) {
      if (column) {
        columnLabel(g,name,700,y,252,17/compactScale,color,"left",600);
        return;
      }
      g.font = "600 25px " + fonts.get(g);
      const words = name.trim().split(/\s+/);
      if (words.length > 1 && g.measureText(name).width > 215) {
        let cut = 1;
        while (cut < words.length - 1 && g.measureText(words.slice(0, cut + 1).join(" ")).width <= 215) cut++;
        label(g, words.slice(0, cut).join(" "), 700, y - 14, 25, color, "left", 215, 600);
        label(g, words.slice(cut).join(" "), 700, y + 14, 25, color, "left", 215, 600);
      } else {
        label(g, name, 700, y, 25, color, "left", 215, 600);
      }
    }
    function callout(name, x, y, labelY) {
      if (column && labelY===365 && !displace) {
        // Clear the paper edge before descending beside the print callout.
        line(g,x,y,648,y,c.neutral,1.5);
        x = 648;
      }
      labelY = guide(labelY);
      line(g, x, y, 661, labelY, c.neutral, 1.5);
      line(g, 661, labelY, 685, labelY, c.neutral, 1.5);
      partName(name, labelY, c.ink);
    }
    callout(labels[0], lever ? gripX : axis + 34, lever ? gripY : capY, 109);
    callout(labels[1], axis + halfWidth - 2, face - 24, 265);
    callout(labels[2], displace ? axis + 49 : 593, displace ? surface + depth + 10 : 380, 365);

    // Fixed casting, horizontal support and vertical guides.
    box(g, 242, 423, 375, 17, c.ink, 4);
    const postTop = lever ? 170 : 242;
    box(g, 278, postTop, 33, 423 - postTop, c.neutral, 4);
    box(g, 286, postTop + 9, 9, 410 - postTop, c.quiet);
    box(g, 291, 242, 203, 15, c.neutral, 3);
    box(g, 277, 410, 45, 15, c.muted, 2);
    if (displace) {
      // A plug descends into the opening between two stationary walls.
      for (const x of [353, 522]) {
        box(g, x, surface + 7, 69, 36, c.quiet);
        box(g, x, surface + 7, 69, 4, c.muted);
      }
      box(g, axis - 50, surface + depth, 100, 15, c.ink, 2);
      box(g, axis - 49, surface + depth, 98, 4, c.accent, 1);
      if (depth > 0) {
        line(g, 545, surface, 561, surface, c.muted, 2);
        line(g, 553, surface, 553, surface + depth, c.accent, 2);
        line(g, 545, surface + depth, 561, surface + depth, c.accent, 2);
      }
    } else {
      // The sheet sits on the bed. Three raised bars print their own footprint.
      box(g, 337, 393, 279, 30, c.neutral, 3);
      poly(g, [[337,393],[362,370],[640,370],[616,393]], c.quiet);
      poly(g, [[351,391],[382,363],[613,363],[582,391]], c.muted);
      poly(g, [[351,388],[382,360],[613,360],[582,388]], c.light);
      line(g, 351, 388, 382, 360, c.neutral, 1);
      line(g, 382, 360, 613, 360, c.neutral, 1);
      line(g, 613, 360, 582, 388, c.neutral, 1);
      if (pressure > 0) {
        for (const x of [axis - 36, axis - 6, axis + 24]) {
          const width = 13 * pressure, reach = 12 * pressure;
          poly(g, [[x,surface+2],[x+width,surface+2],[x+width+reach,surface+2-reach],
                   [x+reach,surface+2-reach]], c.accent);
        }
      }
    }

    box(g, axis - 8, pinY, 16, face - 24 - pinY, c.muted);
    box(g, axis - 26, 240, 52, 20, c.ink, 3);
    box(g, axis - 9, 240, 18, 20, c.neutral);
    if (lever) {
      box(g, axis - 25, pinY - 12, 50, 24, c.ink, 7);
      box(g, axis - 19, pinY - 5, 36, 10, c.paper, 4);
      g.save();
      g.lineCap = "round";
      line(g, pivotX, pivotY, gripX, gripY, c.ink, 12);
      line(g, gripX - 43 * Math.cos(angle), gripY - 43 * Math.sin(angle),
           gripX, gripY, c.accent, 18);
      g.restore();
      dot(g, pivotX, pivotY, 15, c.ink);
      dot(g, pivotX, pivotY, 7, c.paper);
      dot(g, pinX, pinY, 7, c.ink);
      dot(g, pinX, pinY, 3, c.paper);
    } else {
      box(g, axis - 12, capY, 24, 23, c.ink, 3);
      box(g, axis - 45, capY - 7, 90, 14, c.accent, 6);
    }
    const shoe = displace ? 0 : 9;
    box(g, axis - halfWidth, face - 31, halfWidth * 2, 31 - shoe, c.ink, 3);
    box(g, axis - halfWidth + 8, face - 28, halfWidth * 2 - 16, 4, c.neutral, 1);
    if (!displace) {
      for (const x of [axis - 36, axis - 6, axis + 24]) {
        box(g, x, face - shoe, 13, shoe, c.accent);
      }
    }
    if (pressure > 0) {
      // Lead the eye from the actual print / final level around the bed edge.
      // A straight diagonal to the caption would disappear behind the casting.
      const tipX = displace ? 561 : axis + 24 + 13 * pressure;
      const tipY = displace ? surface + depth : surface + 2;
      line(g, tipX, tipY, 631, tipY + 1, c.accent, 1.5);
      line(g, 631, tipY + 1, 665, guide(462), c.accent, 1.5);
      line(g, 665, guide(462), 685, guide(462), c.accent, 1.5);
      partName(labels[3], guide(462), c.accent);
    }
    if (column) g.restore();
  }

  function intervalRefinement(g, p, unused, c, props, column) {
    const input = props.intervals;
    const outward = input[1].low < input[0].low || input[1].high > input[0].high;
    const steps = outward ? input.slice().reverse() : input, root = steps[0];
    const left = column ? 20 : 66, right = column ? 340 : 894;
    if (outward) p = 1-p;
    const phase = unit(p) * (steps.length - 1);
    const i = Math.min(steps.length - 2, Math.floor(phase));
    const local = phase - i, parent = steps[i], child = steps[i + 1];
    const select = ramp(local, .13, .42), zoom = ramp(local, .52, .84);
    const low = mix(parent.low, child.low, zoom), high = mix(parent.high, child.high, zoom);
    const x = (v, a, b) => left + (right - left) * ((v-a)/(b-a));
    const fmt = v => Number(v.toPrecision(15)).toLocaleString("es-ES", {maximumSignificantDigits:15});
    const range = s => fmt(s.low) + " – " + fmt(s.high) + " " + props.unit;
    const active = select > 0 ? child : parent;
    let sourceY = 162, focusY = 289, thickness = 48;
    if (column) {
      const top = columnHeading(g, props.title, c);
      const padding = Math.max(0, (column - 360) / 6);
      sourceY = top + 63 + padding;
      focusY = column - 146 - padding;
      thickness = 30 + Math.min(16, padding/2);
      label(g,root.label,left,sourceY-42,17,c.muted,"left",320);
      label(g,range(root),left,sourceY-18,20,c.ink,"left",320,600);
    } else {
      label(g, props.title, left, 62, 31, c.ink, "left", right-left, 650);
      label(g, root.label, left, 136, 21, c.muted, "left", 390);
      label(g, range(root), right, 136, 22, c.ink, "right", 402);
    }
    box(g, left, sourceY, right-left, 15, c.quiet, 2);
    const a = x(low,root.low,root.high), b = x(high,root.low,root.high);
    box(g, a, sourceY, b-a, 15, c.accent);
    line(g, a, sourceY-5, a, sourceY+21, c.accent, 2);
    line(g, b, sourceY-5, b, sourceY+21, c.accent, 2);
    line(g, a, sourceY+28, left, focusY-5, c.line);
    line(g, b, sourceY+28, right, focusY-5, c.line);
    box(g, left, focusY, right-left, thickness, i > 0 && select === 0 ? c.accent : c.quiet, 3);
    const l = x(child.low,low,high), r = x(child.high,low,high);
    if (select > 0) {
      box(g,l,focusY,(r-l)*select,thickness,c.accent);
      for (const edge of [l,l+(r-l)*select]) line(g,edge,focusY-7,edge,focusY+thickness+7,c.ink,2);
    }
    if (zoom === 0 || zoom === 1) {
      const axis = zoom === 0 ? parent : child;
      const y = focusY + thickness + (column ? 22 : 28);
      label(g,fmt(axis.low),left,y,column ? 17 : 22,c.ink,"left",column ? 155 : 386);
      label(g,fmt(axis.high),right,y,column ? 17 : 22,c.ink,"right",column ? 155 : 386);
    }
    if (column) {
      const y = column - 62 - Math.max(0,column-360)/14;
      label(g,active.label,left,y,20,c.ink,"left",320,620);
      label(g,range(active),left,y+30,25,c.accent,"left",320,650);
      return;
    }
    label(g,active.label,left,449,30,c.ink,"left",388,620);
    label(g,range(active),right,449,30,c.accent,"right",414,650);
  }

  function trajectoryTrace(g, p, unused, c, props, column) {
    const data = props.samples, first = data[0], last = data[data.length-1];
    const time = mix(first.t, last.t, p);
    const extent = key => [Math.min(...data.map(s=>s[key])), Math.max(...data.map(s=>s[key]))];
    const [xmin,xmax] = extent("x"), [ymin,ymax] = extent("y");
    // Both views use the same vertical scale, also when stacked.
    const top = column ? columnHeading(g,props.title,c) : 0;
    const plotHeight = column ? (column-top-130)/2 : 230;
    const scale = Math.min(xmax > xmin ? 295/(xmax-xmin) : Infinity,
                           ymax > ymin ? (plotHeight-20)/(ymax-ymin) : Infinity);
    const k = Number.isFinite(scale) ? scale : 1;
    const px = s => (column ? 180 : 242) + (s.x-(xmin+(xmax-xmin)/2))*k;
    const py = s => (column ? top+32+plotHeight/2 : 286) - (s.y-(ymin+(ymax-ymin)/2))*k;
    const ty = s => py(s) + (column ? plotHeight+49 : 0);
    const tx = s => (column ? 62 : 532) + (column ? 273 : 350)*((s.t-first.t)/(last.t-first.t));
    const fmt = v => Number(v.toPrecision(4)).toLocaleString("es-ES",{maximumSignificantDigits:4});
    let j = data.findIndex(s=>s.t>time);
    if (j < 0) j = data.length;
    const prev = data[j-1], next = data[j] || prev;
    const f = prev === next ? 0 : unit((time-prev.t)/(next.t-prev.t));
    const current = {t:time, x:mix(prev.x,next.x,f), y:mix(prev.y,next.y,f)};
    if (column) {
      label(g,"Posición ("+props.unit+")",20,top+13,17,c.ink,"left",156,600);
      label(g,"y = "+fmt(current.y)+" "+props.unit,340,top+13,17,c.ink,"right",156,600);
      box(g,20,top+32,320,plotHeight,c.quiet,5);
      const second = top+plotHeight+61;
      label(g,"Altura ("+props.unit+")",20,second,17,c.ink,"left",150,600);
      label(g,"t = "+fmt(time)+" "+props.timeUnit,340,second,17,c.ink,"right",166,600);
      line(g,62,second+20,62,column-49,c.muted);
      line(g,62,column-49,335,column-49,c.muted);
    } else {
      label(g,props.title,56,61,32,c.ink,"left",850,650);
      label(g,"Posición ("+props.unit+")",56,135,26,c.ink,"left",360,600);
      label(g,"Altura ("+props.unit+")",510,135,26,c.ink,"left",374,600);
      box(g,54,170,373,230,c.quiet,5);
      line(g,532,172,532,403,c.muted); line(g,532,403,883,403,c.muted);
    }
    const ticks = py({y:ymin})-py({y:ymax})>32 ? [ymin,ymax] : [ymin];
    for (const y of ticks) {
      const yy=ty({y});
      line(g,column ? 58 : 528,yy,column ? 335 : 885,yy,c.line,1);
      label(g,fmt(y),column ? 53 : 518,yy,column ? 16 : 18,c.muted,"right",column ? 43 : 72);
    }
    const span = (a,b) => {
      line(g,px(a),py(a),px(b),py(b),c.ink,3);
      line(g,tx(a),ty(a),tx(b),ty(b),c.ink,3);
    };
    for (let i=1;i<j;i++) {
      span(data[i-1],data[i]);
    }
    span(prev,current);
    g.save(); g.setLineDash([4,7]);
    if (column) {
      line(g,px(current),py(current),340,py(current),c.muted,1.5);
      line(g,tx(current),ty(current),tx(current),column-49,c.muted,1.5);
    } else line(g,px(current),py(current),tx(current),py(current),c.muted,1.5);
    g.restore();
    dot(g,px(current),py(current),column ? 6 : 7,c.accent);
    dot(g,tx(current),ty(current),column ? 6 : 7,c.accent);
    if (column) {
      label(g,fmt(first.t),62,column-26,16,c.muted,"left",64);
      label(g,fmt(last.t),335,column-26,16,c.muted,"right",64);
      label(g,"Tiempo ("+props.timeUnit+")",198,column-26,16,c.ink,"center",137);
      return;
    }
    label(g,fmt(first.t),532,428,20,c.muted,"left",112);
    label(g,fmt(last.t),882,428,20,c.muted,"right",112);
    label(g,"Tiempo ("+props.timeUnit+")",707,431,20,c.ink,"center",160);
    label(g,"y = "+fmt(current.y)+" "+props.unit,56,476,25,c.ink,"left",380,600);
    label(g,"t = "+fmt(time)+" "+props.timeUnit,882,476,25,c.ink,"right",380,600);
  }

  // Test the entire translation, including times between exported frames. On each
  // axis the interiors overlap for one open interval of relative motion.
  function clearTranslation(start, end, pieces) {
    for (let i = 0; i < pieces.length; i++) {
      for (let j = 0; j < i; j++) {
        let enter = 0, leave = 1;
        for (const [axis, side] of [[0,"width"],[1,"height"]]) {
          const a = start[i][axis]-start[j][axis], b = end[i][axis]-end[j][axis];
          const tolerance = Math.min(pieces[i][side], pieces[j][side])*1e-12;
          const lo = -pieces[i][side]+tolerance, hi = pieces[j][side]-tolerance;
          if (a === b) {
            if (a <= lo || a >= hi) leave = -1;
          } else {
            const t0 = (lo-a)/(b-a), t1 = (hi-a)/(b-a);
            enter = Math.max(enter, Math.min(t0,t1));
            leave = Math.min(leave, Math.max(t0,t1));
          }
        }
        if (enter < leave) return false;
      }
    }
    return true;
  }

  function rearrangementRoute(pieces) {
    const start = pieces.map(s => s.from), end = pieces.map(s => s.to);
    if (clearTranslation(start,end,pieces)) return [start,end];
    for (const axis of [1,0]) {
      const bend = start.map((v,i) => axis === 1 ? [v[0],end[i][1]] : [end[i][0],v[1]]);
      if (clearTranslation(start,bend,pieces) && clearTranslation(bend,end,pieces)) return [start,bend,end];
    }
    // For a swap, first separate the source into columns ordered by its x centers.
    // These columns allow y to change freely. Disjoint rows in destination y order
    // then allow x to change freely. Closing those rows cannot cause an overlap.
    // Align the packing with the largest stationary piece whenever one exists.
    let anchor = 0;
    const still = (s,i) => start[i][0] === end[i][0] && start[i][1] === end[i][1] ? s.width*s.height : 0;
    pieces.forEach((s,i) => { if (still(s,i) > still(pieces[anchor],anchor)) anchor = i; });
    function lanes(pose, axis, side) {
      const indices = pieces.map((_,i) => i);
      const center = i => pose[i][axis]+pieces[i][side]/2;
      indices.sort((a,b) => center(a)-center(b) || a-b);
      const gap = .12*Math.max(...pieces.map(s => s[side]));
      let next = 0;
      const positions = [];
      for (const i of indices) { positions[i] = next; next += pieces[i][side]+gap; }
      return positions.map(v => v-positions[anchor]+pose[anchor][axis]);
    }
    const columns = lanes(start,0,"width"), rows = lanes(end,1,"height");
    return [start, start.map((v,i) => [columns[i],v[1]]), columns.map((x,i) => [x,rows[i]]),
      end.map((v,i) => [v[0],rows[i]]), end];
  }

  function rigidRearrangement(g, p, unused, c, props, column) {
    const pieces = props.pieces, route = rearrangementRoute(pieces);
    const lengths = route.slice(1).map((pose,k) => Math.max(...pose.map(([x,y],i) =>
      Math.hypot(x-route[k][i][0],y-route[k][i][1]))));
    const elapsed = unit((p-.1)/.78) * lengths.reduce((sum,v) => sum+v,0);
    let k = 0, prior = 0;
    while (k < lengths.length-1 && prior+lengths[k] <= elapsed) prior += lengths[k++];
    const u = lengths[k] ? ease((elapsed-prior)/lengths[k]) : 1;
    const points = route[k].map((v,i) => v.map((n,axis) => mix(n,route[k+1][i][axis],u)));
    const bounds = (axis,side) => [
      Math.min(...route.flatMap(pose => pose.map(v => v[axis]))),
      Math.max(...route.flatMap(pose => pose.map((v,i) => v[axis]+pieces[i][side])))];
    const [left,right] = bounds(0,"width"), [bottom,top] = bounds(1,"height");
    const header = column ? columnHeading(g,props.title,c) : 0;
    const plotTop = header+58, plotBottom = column-64;
    const scale = Math.min((column ? 314 : 830)/(right-left),
                           (column ? plotBottom-plotTop : 293)/(top-bottom));
    const x = v => (column ? 180 : 480)+(v-left-(right-left)/2)*scale;
    const y = v => (column ? (plotTop+plotBottom)/2 : 283)-(v-bottom-(top-bottom)/2)*scale;
    const fmt = v => v.toLocaleString("es-ES",{maximumSignificantDigits:15});
    const area = fmt(pieces.reduce((s,v) => s+v.width*v.height,0))+" "+props.unit+"²";
    if (column) {
      label(g,"Área de las piezas",20,header+15,17,c.muted,"left",155);
      label(g,area,340,header+15,23,c.accent,"right",160,650);
      line(g,20,header+38,340,header+38,c.line,1);
    } else {
      label(g,props.title,54,68,34,c.ink,"left",585,650);
      label(g,"Área de las piezas",905,41,19,c.muted,"right",235);
      label(g,area,905,75,33,c.accent,"right",250,650);
      line(g,54,112,906,112,c.line,1);
    }
    const outlines = [["from",c.muted,[3,5]],["to",c.accent,[10,5]]];
    for (const [key,color,dash] of outlines) {
      g.save(); g.setLineDash(dash); g.lineWidth = 2; g.strokeStyle = color;
      for (const s of pieces) {
        g.strokeRect(x(s[key][0]), y(s[key][1]+s.height), s.width*scale, s.height*scale);
      }
      g.restore();
    }
    const fills = [c.ink,c.accent,c.neutral,c.muted,c.quiet];
    pieces.forEach((s,i) => {
      const [a,b] = points[i], w = s.width*scale, h = s.height*scale;
      const fill = fills[i%fills.length];
      const l = x(a), t = y(b+s.height);
      g.fillStyle = fill;
      g.fillRect(l,t,w,h);
      // Keep a fine seam where two adjacent pieces share the same paint.
      g.strokeStyle = c.paper;
      g.lineWidth = Math.min(1.5,w/4,h/4);
      g.strokeRect(l+g.lineWidth/2,t+g.lineWidth/2,w-g.lineWidth,h-g.lineWidth);
      label(g,s.label,l+w/2,t+h/2,Math.min(column ? 22 : 28,h*.60),
        fill === c.neutral || fill === c.quiet ? c.ink : c.light,"center",w*.88,650);
    });
    for (const [i,[,color,dash]] of outlines.entries()) {
      const l = column ? 20+i*88 : 56+i*161, y = column ? column-33 : 485;
      const end = l+(column ? 24 : 34);
      g.save(); g.setLineDash(dash); line(g,l,y,end,y,color,2); g.restore();
      label(g,i ? "Final" : "Inicial",end+(column ? 6 : 10),y,column ? 16 : 21,c.ink);
    }
    const target = (column ? 54 : 105)/scale, power = 10**Math.floor(Math.log10(target));
    const ruler = ([5,2,1].find(n => n*power <= target) || 1)*power;
    const end = column ? 340 : 904, begin = end-ruler*scale, yRule = column ? column-33 : 480;
    line(g,begin,yRule,end,yRule,c.ink);
    for (const edge of [begin,end]) line(g,edge,yRule-5,edge,yRule+5,c.ink);
    label(g,fmt(ruler)+" "+props.unit,begin-12,yRule,column ? 16 : 19,c.ink,"right",column ? 82 : 180);
  }

  function pivotRotation(g, p, unused, c, props, column) {
    const compass = props.orientation === "compass";
    const header = column ? columnHeading(g,props.title,c) : 0;
    const top = header+(compass ? 40 : 16), bottom = column-151;
    const cx = column ? 180 : 308, cy = column ? (top+bottom)/2 : 295;
    const radius = column ? Math.min(124,(bottom-top)/2) : 147;
    const progress = ramp(p,.10,.88), turned = props.sweepAngle*progress;
    // Canvas angles grow clockwise from the right. Compass bearings start above.
    const start = (compass ? props.startAngle%360-90 : -props.startAngle%360)*Math.PI/180;
    const sign = compass ? 1 : -1;
    const theta = start+sign*(turned%360)*Math.PI/180;
    const x = a => cx+radius*Math.cos(a), y = a => cy+radius*Math.sin(a);
    const fmt = v => v.toLocaleString("es-ES",{maximumSignificantDigits:15});
    if (!column) {
      label(g,props.title,54,58,34,c.ink,"left",850,650);
      line(g,54,98,906,98,c.line,1);
    }
    // The circle, the reference direction and the initial ray all remain in place.
    g.save(); g.setLineDash([3,6]); g.lineWidth = 2; g.strokeStyle = c.neutral;
    g.beginPath(); g.arc(cx,cy,radius,0,2*Math.PI); g.stroke();
    line(g,cx,cy,x(start),y(start),c.muted,1.7); g.restore();
    const zero = compass ? -Math.PI/2 : 0;
    line(g,x(zero),y(zero),cx+(radius+8)*Math.cos(zero),cy+(radius+8)*Math.sin(zero),c.muted);
    label(g,compass ? "N · 0°" : "0°",compass ? cx : cx+radius+16,compass ? cy-radius-19 : cy,
      column ? 16 : 19,c.muted,compass ? "center" : "left");
    if (turned !== 0) {
      const sweep = sign*Math.sign(turned)*Math.min(360,Math.abs(turned))*Math.PI/180;
      g.strokeStyle = c.accent; g.lineWidth = 3;
      g.beginPath(); g.arc(cx,cy,radius,start,start+sweep,sweep<0); g.stroke();
    }
    dot(g,x(start),y(start),5,c.muted);
    line(g,cx,cy,x(theta),y(theta),c.ink,4);
    dot(g,cx,cy,9,c.ink); dot(g,cx,cy,3,c.paper);
    dot(g,x(theta),y(theta),10,c.accent);
    const shown = progress === 1 ? props.sweepAngle : Number(turned.toPrecision(3));
    if (column) {
      const y = column-120;
      label(g,"Radio",20,y,16,c.muted);
      label(g,fmt(props.radius)+" "+props.unit,20,y+24,22,c.ink,"left",146,650);
      label(g,"Giro desde el inicio",340,y,16,c.muted,"right",168);
      label(g,(shown>0 ? "+" : "")+fmt(shown)+"°",340,y+24,22,c.accent,"right",164,650);
      dot(g,26,y+54,6,c.ink); dot(g,26,y+54,2,c.paper);
      label(g,props.pivotLabel || "Pivote",39,y+54,16,c.ink,"left",130);
      dot(g,193,y+54,6,c.accent);
      label(g,props.pointLabel || "Marca",206,y+54,16,c.ink,"left",134);
      label(g,"Inicio  "+fmt(props.startAngle)+"°",20,y+81,16,c.ink,"left",320);
      label(g,compass ? "Desde el norte, giro horario positivo" : "Desde el este, giro antihorario positivo",
        20,y+101,16,c.muted,"left",320);
      return;
    }
    const left = 548;
    label(g,"Radio",left,174,22,c.muted);
    label(g,fmt(props.radius)+" "+props.unit,left,216,39,c.ink,"left",350,650);
    line(g,left,255,904,255,c.line,1);
    label(g,"Giro desde el inicio",left,287,22,c.muted);
    label(g,(shown>0 ? "+" : "")+fmt(shown)+"°",left,330,39,c.accent,"left",350,650);
    dot(g,left+6,386,6,c.ink); dot(g,left+6,386,2,c.paper);
    label(g,props.pivotLabel || "Pivote",left+24,386,21,c.ink,"left",306);
    dot(g,left+6,424,6,c.accent);
    label(g,props.pointLabel || "Marca",left+24,424,21,c.ink,"left",306);
    label(g,compass ? "Desde el norte, positivo en sentido horario" : "Desde el este, positivo en sentido antihorario",
      54,489,21,c.muted,"left",565);
    label(g,"Inicio  "+fmt(props.startAngle)+"°",905,489,21,c.ink,"right",250);
  }

  const renderers = Object.freeze({
    "pivot-rotation":pivotRotation,
    "rigid-rearrangement":rigidRearrangement,
    "trajectory-trace":trajectoryTrace,
    "interval-refinement":intervalRefinement,
    "pass-strip":passStrip, "import-footprint":importFootprint, "contact-transfer":contactTransfer, "object-route":objectRoute,
    "field-packing":fieldPacking, "layer-preview":layerPreview, "isometric-layers":isometricLayers,
    "module-transfer":moduleTransfer, "vertex-remap":vertexRemap, "command-lanes":commandLanes,
    "shared-host":sharedHost, "split-clock":splitClock
  });
  const tools = Object.freeze({unit,ease,ramp,mix,box,dot,line,poly,label});
  let systems;
  function draw(g, id, time, props, options) {
    const w = options.width, h = options.height;
    const column = w <= h && renderers[id] ? 360*h/w : 0;
    const scale = column ? w/360 : Math.min(w/960,h/540);
    fonts.set(g,options.theme.font);
    g.save();
    try {
      box(g,0,0,w,h,options.theme.paper);
      if (!column) g.translate((w-960*scale)/2,(h-540*scale)/2);
      g.scale(scale,scale);
      let render = renderers[id];
      if (!render) {
        systems ??= globalThis.LineWorldSystemPatterns?.(tools);
        render = systems?.[id];
        if (!render) throw new Error("Load systems-motion.js before drawing " + id);
      }
      const elapsed=unit(time/(props.duration ?? 5));
      let pose=elapsed;
      if (props.poseClock) {
        const clock=props.poseClock;
        const right=clock.findIndex(mark=>mark[0]>=elapsed);
        if (right<=0) pose=right===0 ? clock[0][1] : 1;
        else {
          const [a,from]=clock[right-1], [b,to]=clock[right];
          pose=mix(from,to,(elapsed-a)/(b-a));
        }
      }
      if (renderers[id]) render(g,pose,props.labels,options.theme,props,column);
      else render(g,pose,props.labels,options.theme,props,elapsed,options);
    } finally { g.restore(); }
  }
  globalThis.LineWorldDiagrams = Object.freeze({draw});
})();
