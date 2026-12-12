/* Editable system-design diagrams on the shared 960 x 540 stage. */
(() => {
  "use strict";
  globalThis.LineWorldSystemPatterns = ({unit, ease, ramp, mix, box, dot, line, poly, label}) => {
    // All outlines are drawn on a unit circle so an object keeps its silhouette in transit.
    function drawSymbol(g, kind, x, y, radius, color, paper) {
      g.save();
      g.translate(x, y);
      g.scale(radius, radius);
      g.strokeStyle = g.fillStyle = color;
      g.lineWidth = .115;
      g.lineCap = g.lineJoin = "round";
      if (kind === "spiral") {
        g.beginPath();
        for (let i = 0; i <= 120; i++) {
          const t = i / 120, angle = t * 4.5 * Math.PI;
          const px = t * Math.cos(angle), py = t * Math.sin(angle);
          if (i === 0) g.moveTo(px, py);
          else g.lineTo(px, py);
        }
        g.stroke();
      } else if (kind === "fan") {
        const tip = .78, length = 1.52;
        g.beginPath();
        g.moveTo(0, tip);
        g.arc(0, tip, length, -Math.PI * .76, -Math.PI * .24);
        g.closePath();
        g.fill();
        for (const offset of [-.18, -.09, 0, .09, .18]) {
          const angle = Math.PI * (-.5 + offset);
          line(g, .18 * Math.cos(angle), tip + .18 * Math.sin(angle),
            (length - .11) * Math.cos(angle), tip + (length - .11) * Math.sin(angle), paper, .05);
        }
      } else if (kind === "circle") {
        dot(g, 0, 0, .90, color);
      } else if (kind === "square") {
        box(g, -.78, -.78, 1.56, 1.56, color);
      } else {
        const count = {triangle: 3, diamond: 4, star: 10}[kind];
        if (!count) throw new RangeError("Unknown symbol: " + kind);
        const points = Array.from({length: count}, (_, i) => {
          const angle = -Math.PI / 2 + 2 * Math.PI * i / count;
          const r = kind === "star" && i % 2 ? .44 : 1;
          return [r * Math.cos(angle), r * Math.sin(angle)];
        });
        poly(g, points, color);
      }
      g.restore();
    }

    // Resolve a balanced break once per node, using the emphasized typeface
    // even before a cue. The label must not reflow when focus changes.
    const layouts = new WeakMap();
    function boxType(g, node, font, source=node) {
      const text = node.label;
      const width = node.w * 960 * .90, height = node.h * 540;
      const size = Math.min(node.fontSize ?? 23, height * .58);
      const previous = layouts.get(source);
      if (previous && previous.text === text && previous.font === font &&
          previous.width === width && previous.height === height && previous.size === size &&
          previous.minFontSize === node.minFontSize)
        return previous;
      const plan = {text, font, width, height, size, minFontSize:node.minFontSize, lines: [text], em: size};
      layouts.set(source, plan);
      g.font = "700 " + size + "px " + font;
      const measure = line => g.measureText(line).width;
      const full = measure(text);
      if (full <= width) return plan;
      plan.em = size * width / full;
      const twoLines = Math.min(size, height * .39);
      const target = plan.em < (node.minFontSize ?? 0) ? plan.em : plan.em * 1.10;
      // If even a perfect split would fail the reading audit, avoid
      // measuring every word in an unbounded input. Let the audit reject it.
      if (twoLines <= target || plan.em * 2 < 540 / 50) return plan;
      let best = full;
      for (const space of text.matchAll(/ +/g)) {
        const first = text.slice(0, space.index);
        const second = text.slice(space.index + space[0].length);
        if (!first || !second) continue;
        const widest = Math.max(measure(first), measure(second));
        const em = Math.min(twoLines, size * width / widest);
        if (widest < best && em > target) {
          best = widest;
          plan.lines = [first, second];
          plan.em = em;
        }
      }
      return plan;
    }

    // Reflow only the horizontal chain emitted by relationship_layout.network.
    // A custom route, lateral branch, moving node or spatial study owns its geometry.
    function stackedSteps(props, viewport) {
      if (!viewport || viewport.width>1.33*viewport.height) return null;
      const {nodes,edges}=props, count=edges.length+1;
      const title=nodes[count]?.id==="sequence-title" && nodes[count].shape==="text";
      if (count<2 || count>5 || nodes.length!==count+Number(title)) return null;
      for (let i=0;i<count;i++) {
        const n=nodes[i], e=edges[i];
        if (!/^n\d+$/.test(n.id) || n.shape || n.moveFrom || !n.active || n.y!==nodes[0].y ||
            (e && (e.from!==n.id || e.to!==nodes[i+1].id || e.via || e.label ||
                   e.directed===false || n.x>=nodes[i+1].x))) return null;
      }
      // The existing stage is centered at (480,270). Use its full visible
      // height while keeping a uniform transform for lettering and tokens.
      const height=960*viewport.height/viewport.width;
      const head=title ? Math.min(.18*height,210) : 0;
      const step=Math.min((.91*height-head)/count,338);
      const top=270-(count*step+head)/2;
      return (node,index)=>index===count ?
        {...node,x:.5,y:(top+head*.43)/540,w:.95,h:head*.82/540,fontSize:56} :
        {...node,x:.5,y:(top+head+(index+.5)*step)/540,w:.785,h:Math.min(165,.69*step)/540,fontSize:Math.max(46,Math.ceil(height/50))};
    }

    // Only generated layouts opt in. Keep edge IDs, entry order and voice
    // anchors attached to the same source nodes across viewport changes.
    function responsiveNodes(props,viewport) {
      if (!viewport || viewport.width>1.33*viewport.height || !props.responsiveLayout) return null;
      const height=960*viewport.height/viewport.width;
      const kind=props.responsiveLayout, nodes=props.nodes;
      const em=Math.max(35,Math.min(height*.03,46));
      const clean=n=>({...n,label:n.label.replace(/\n/g," ")});
      // Phone screens can be taller than 9:16. Keep the reading floor in the
      // same coordinate system as the text, even for dense secondary nodes.
      const floor=Math.ceil(height/50);
      const position=(n,x,y,w,h,fontSize=em)=>({...clean(n),x,y:y/540,w,h:h/540,
                                               fontSize:Math.max(floor,fontSize),minFontSize:floor});
      const mapped=new Map();
      if (kind==="fan-in" || kind==="fan-out") {
        const span=Math.min(height*.74,(nodes.length-1)*258);
        const left=kind==="fan-out";
        for(const [i,n] of nodes.entries()) {
          const x=(i===0)===left ? .227 : .773;
          const y=270+(i ? (i-1)/(nodes.length-2)-.5 : 0)*span;
          mapped.set(n,position(n,x,y,.39,Math.min(176,span/(nodes.length-2)*.7)));
        }
      } else if (kind==="hierarchy") {
        const ys=[...new Set(nodes.map(n=>n.y))].sort((a,b)=>a-b);
        const columns=Math.max(...ys.map(y=>nodes.filter(n=>n.y===y).length));
        const span=Math.min(height*.73,386*(ys.length-1));
        const band=(.93-.90/columns)/.72;
        for (const n of nodes) {
          const y=270+(ys.indexOf(n.y)/(ys.length-1)-.5)*span;
          const x=.5+(n.x-.5)*band;
          const peers=nodes.filter(other=>other.y===n.y && other!==n);
          const width=Math.min(.52,2*Math.min(x,1-x)-.05,...peers.map(other=>Math.abs(n.x-other.x)*band-.018));
          const node=position(n,x,y,width,Math.min(152,.58*span/(ys.length-1)),Math.max(36,em-5));
          if(n.moveFrom) node.moveFrom=[x,(y+span*.25)/540,...n.moveFrom.slice(2)];
          mapped.set(n,node);
        }
      } else if (kind==="group-members") {
        const groups=[];
        for (const n of nodes) {
          if (n.shape==="group") groups.push([n]);
          else if(groups.length) groups.at(-1).push(n);
        }
        const rows=groups.map(g=>Math.ceil((g.length-1)/2));
        const total=rows.reduce((a,b)=>a+b,0);
        const pitch=Math.min(168,(height*.92-groups.length*(em*1.65+36))/total);
        const band=i=>rows[i]*pitch+em*1.65+36;
        let y=270-groups.reduce((sum,g,i)=>sum+band(i),0)/2;
        groups.forEach(([frame,...children],i)=>{
          mapped.set(frame,position(frame,.5,y+band(i)/2,.92,band(i)-24,em));
          children.forEach((n,j)=>{
            const single=!(j%2) && j===children.length-1;
            const cy=y+24+em*1.4+(Math.floor(j/2)+.5)*pitch;
            mapped.set(n,position(n,single ? .5 : j%2 ? .72 : .28,cy,single ? .855 : .414,pitch*.87));
          });
          y+=band(i);
        });
      } else if (kind==="parallel-states") {
        const count=(nodes.length-2)/3;
        const pitch=Math.min(228,(height*.89-88)/count);
        const h=count*pitch+em*1.9;
        for(const [index,n] of nodes.entries()) {
          const column=(index-2)%3;
          const isPanel=index<2;
          const row=Math.floor((index-2)/3);
          const y=isPanel?270:270-h*.5+em*1.57+(row+.5)*pitch;
          const x=isPanel ? [.49,.82][index] : [.158,.49,.82][column];
          const node=position(n,x,y,isPanel ? .313 : .288,isPanel ? h : pitch*.8,Math.max(36,em-4));
          if(n.moveFrom) node.moveFrom=[x+.15,node.y,...n.moveFrom.slice(2)];
          mapped.set(n,node);
        }
      } else if (kind==="table" || kind==="peers") {
        const rows=[...new Set(nodes.map(n=>n.y))].sort((a,b)=>a-b);
        const pitch=Math.min(198,.90*height/rows.length);
        nodes.forEach(n=>mapped.set(n,position(n,n.x,270+(rows.indexOf(n.y)-(rows.length-1)/2)*pitch,
                                               n.w,pitch*.87,Math.max(36,em-4))));
      }
      return mapped.size===nodes.length ? n=>mapped.get(n) : null;
    }

    // Preserve a concept's silhouette as its prominence changes. The scale
    // here is editorial and never applied to data marks.
    function conceptIcon(g, symbol, color, paper) {
      g.lineWidth=7; g.lineCap=g.lineJoin="round"; g.strokeStyle=color;
      const stroke = points => {
        g.beginPath();
        for (const [x,y] of points) g.lineTo(x,y);
        g.stroke();
      };
      const ring = (x,y,r) => {
        g.beginPath(); g.arc(x,y,r,0,Math.PI*2); g.stroke();
      };
      switch(symbol) {
        case "layers":
          stroke([[-64,-22],[0,-54],[64,-22],[0,10],[-64,-22]]);
          for(const y of [1,24]) stroke([[-64,y],[0,y+32],[64,y]]);
          break;
        case "search":
          ring(-11,-11,42); stroke([[19,19],[56,56]]);
          break;
        case "check":
          ring(0,0,56); stroke([[-26,0],[-7,19],[29,-19]]);
          break;
        case "clock":
          ring(0,0,56); stroke([[0,-34],[0,0],[26,15]]);
          break;
        case "document":
          stroke([[-42,-55],[13,-55],[42,-26],[42,55],[-42,55],[-42,-55]]);
          stroke([[13,-55],[13,-26],[42,-26]]);
          for(const y of [-5,14,33]) stroke([[-21,y],[y===33?5:21,y]]);
          break;
        default: drawSymbol(g,symbol || "circle",0,0,57,color,paper);
      }
    }

    function conceptFocus(g, c, path, seconds, viewport) {
      const {items, beats, move} = path;
      const get = id => items.find(node => node.id===id);
      const index = beats.findLastIndex(beat => beat.at<=seconds+1e-8);
      const active = get(beats[index].id), parent = get(active.parent);
      const next = beats[index+1], incoming = next && get(next.id);
      const u = next ? unit(1-(next.at-seconds)/move) : 0;
      const height = viewport ? Math.max(540,960*viewport.height/viewport.width) : 540;
      const zoom = Math.max(1,Math.min(1.72,height/925));
      const center = [480,270-77*zoom,zoom], corner = [150*zoom,270-.36*height,.5*zoom];
      const between = (a,b,t) => a.map((value,i) => mix(value,b[i],t));
      const pin = (item, [x,y,scale], selected, showText=true) => {
        if(!item || scale<=0) return;
        g.save();
        const margin=20+255*scale;
        g.translate(Math.max(margin,Math.min(960-margin,x)),y); g.scale(scale,scale);
        conceptIcon(g,item.symbol,selected?c.accent:c.muted,c.paper);
        if(showText) {
          const type=boxType(g,{label:item.label,w:.59,h:.22,fontSize:43},c.font,item);
          type.lines.forEach((row,i)=>label(g,row,0,112+(i-(type.lines.length-1)/2)*44,
            type.em,selected?c.ink:c.muted,"center",510,700));
        }
        g.restore();
      };
      const link = (item,t) => {
        if(!item || !t) return;
        g.save();
        g.strokeStyle=c.line; g.lineWidth=2.4; g.lineCap="round";
        const x=corner[0]+52*zoom, y=corner[1], end=center[1]-81*zoom;
        const length=480-x+end-y;
        g.beginPath(); g.moveTo(x,y); g.lineTo(452,y);
        g.quadraticCurveTo(480,y,480,y+28); g.lineTo(480,end);
        g.setLineDash([length*t,length+1]); g.stroke(); g.restore();
      };
      // Keep only the immediate parent. A return promotes the actual
      // peripheral mark. Siblings share an unmoving parent.
      if (!u) {
        link(parent,1);
        pin(parent,corner,false);
        pin(active,center,true);
        if (active.detail) {
          const shape = boxType(g,{label:active.detail,w:.92,h:.27,fontSize:27*zoom},c.font,path);
          for (const [i,row] of shape.lines.entries())
            label(g,row,480,270+(111+i*34)*zoom,shape.em,c.ink,"center",795,500);
        }
        return;
      }
      const future = get(incoming.parent);
      const descending = future===active, returning = incoming===parent;
      const keep = parent && parent===future;
      if(u<.25) link(parent,1-ramp(u,0,.25));
      if(u>.75) link(future,ramp(u,.75,1));
      const edge = [66,corner[1],0];
      if(keep) pin(parent,corner,false);
      else if(parent && !returning)
        pin(parent,between(corner,edge,ramp(u,0,.34)),false,u<.09);
      if(future && !keep && !descending)
        pin(future,between(edge,corner,ramp(u,.66,1)),false,u>.91);
      const bottom=270+.17*height;
      const leave = descending ? corner : returning ? [786,bottom,0] : [805,corner[1],0];
      const start = returning ? corner : descending ? [786,bottom,0] : [155,bottom,0];
      const out = between(center,leave,ramp(u,0,.88));
      const into = between(start,center,ramp(u,.12,1));
      if(!descending) out[2]=zoom*(1-ramp(u,.15,.96));
      if(!returning) into[2]=zoom*ramp(u,.04,.85);
      pin(active,out,u<.5,descending || out[2]>=zoom*.5);
      pin(incoming,into,u>=.5,returning || into[2]>=zoom*.5);
    }

    // Unit coordinates belong to the whole stage. Nodes keep their bounds as
    // other nodes appear; a path is published in order of distance travelled.
    function stagedNetwork(g, p, labels, c, props, elapsed=p, viewport) {
      if (props.conceptPath) return conceptFocus(g,c,props.conceptPath,elapsed*props.duration,viewport);
      const amount = time => !time ? 1 : time[1] === time[0] ? Number(p >= time[0]) : ramp(p,time[0],time[1]);
      const spoken = props.poseFocus?.filter(([,a,b])=>elapsed>=a && elapsed<b);
      const focus = spoken?.length ? spoken : props.readingFocus && p>=props.readingFocus[1] ? [props.readingFocus] : null;
      const stack=stackedSteps(props,viewport) || responsiveNodes(props,viewport);
      const stroke=stack ? 1.65 : 1;
      const nodes = props.nodes.map((source,index) => {
        const n=stack ? stack(source,index) : source;
        const move = n.moveFrom;
        const t = move ? amount(move.slice(2)) : 1;
        return {...n, x:960*(move ? mix(move[0],n.x,t) : n.x), y:540*(move ? mix(move[1],n.y,t) : n.y),
          w:n.w*960, h:n.h*540, visible:amount(n.enter),
          selected:focus?.length ? focus.some(([id])=>id===n.id) :
            n.active && p>=n.active[0] && (p<n.active[1] || n.active[1]===1),
          type:(!n.shape || n.shape==="box" || (n.shape==="text" && n.h>=.14)) &&
            !n.label.includes("\n") ? boxType(g,n,c.font,source) : null};
      });
      const byId = new Map(nodes.map(node => [node.id,node]));

      function boundary(n, toward) {
        const dx = toward[0]-n.x, dy = toward[1]-n.y;
        const ratio = n.shape === "circle"
          ? Math.hypot(dx/(n.w/2),dy/(n.h/2))
          : Math.max(Math.abs(dx)/(n.w/2), Math.abs(dy)/(n.h/2));
        return ratio ? [n.x+dx/ratio,n.y+dy/ratio] : [n.x,n.y];
      }
      function edge(e) {
        const from=byId.get(e.from), to=byId.get(e.to);
        const via=(e.via || []).map(([x,y])=>[x*960,y*540]);
        const points=[boundary(from,via[0] || [to.x,to.y]),...via,boundary(to,via.at(-1) || [from.x,from.y])];
        const segments=[];
        let total=0;
        for(let i=1;i<points.length;i++) {
          const a=points[i-1], b=points[i], length=Math.hypot(b[0]-a[0],b[1]-a[1]);
          if(length>0) { segments.push({a,b,length,offset:total}); total+=length; }
        }
        if (!segments.length) return;
        function position(fraction) {
          const distance=unit(fraction)*total;
          const s=segments.find(part => distance <= part.offset+part.length) || segments.at(-1);
          const u=unit((distance-s.offset)/s.length);
          return {x:mix(s.a[0],s.b[0],u), y:mix(s.a[1],s.b[1],u), angle:Math.atan2(s.b[1]-s.a[1],s.b[0]-s.a[0])};
        }
        const visible=amount(e.enter);
        if(visible===0) return;
        const end=position(visible);
        g.save();g.strokeStyle=c.muted;g.lineWidth=2.5*stroke;g.lineJoin="round";
        if(e.dashed) g.setLineDash([6,5]);
        g.beginPath();g.moveTo(points[0][0],points[0][1]);
        for(const s of segments) if(s.offset+s.length<visible*total) g.lineTo(s.b[0],s.b[1]);
        g.lineTo(end.x,end.y);g.stroke();g.restore();
        if(e.directed!==false && visible*total>10*stroke) {
          const dx=Math.cos(end.angle)*stroke,dy=Math.sin(end.angle)*stroke;
          poly(g,[[end.x,end.y],[end.x-11*dx+4.7*dy,end.y-11*dy-4.7*dx],
            [end.x-11*dx-4.7*dy,end.y-11*dy+4.7*dx]],c.muted);
        }
        if(e.token && p>=e.token[0] && p<e.token[1]){
          const t=position(Math.min(visible,amount(e.token)));
          dot(g,t.x,t.y,7*stroke,c.paper);dot(g,t.x,t.y,5.3*stroke,c.accent);
        }
        if(e.label && visible>=1) {
          const m=position(.5);
          label(g,e.label,m.x,m.y-13,15,c.ink,"center",Math.max(58,Math.min(190,total-15)));
        }
      }

      function drawNode(n) {
        if (!n.visible) return;
        const showLabel=elapsed>=(props.poseLabels?.[n.id] ?? 0);
        const x=n.x-n.w/2,y=n.y-n.h/2,w=n.w,h=n.h;
        const fill=n.selected ? c.accent : c.quiet;
        const ink=n.selected ? c.paper : c.ink;
        g.save();
        try {
          if(n.visible<1){g.beginPath();g.rect(x-2,y-2,(w+4)*n.visible,h+4);g.clip();}
          if(n.shape==="group") {
            box(g,x,y,w,h,n.selected ? c.accent : c.line,8);
            box(g,x+2,y+2,w-4,h-4,c.paper,6);
            const size=stack ? n.fontSize : 17;
            if(showLabel) label(g,n.label,x+13,y+size*.88,size,c.muted,"left",w-26,600);
            return;
          }
          if(n.shape==="symbol") {
            drawSymbol(g, n.symbol, n.x, y+h*.39, Math.min(w*.29,h*.32), n.selected?c.accent:c.muted, c.paper);
            if(showLabel) label(g,n.label,n.x,y+h*.84,n.fontSize??19,c.ink,"center",w*.94);
            return;
          }
          if(n.shape==="circle") {
            g.fillStyle=fill;g.beginPath();g.ellipse(n.x,n.y,w/2,h/2,0,0,Math.PI*2);g.fill();
          } else if(n.shape==="server") {
            box(g,x,y,w,h,fill,5);
            const notch=Math.min(12,h*.20);
            line(g,x+9,y+notch,x+w-9,y+notch,n.selected?c.paper:c.neutral,2);
            dot(g,x+12,y+notch/2,2,n.selected?c.paper:c.muted);
          } else if(n.shape==="database") {
            const r=Math.min(10,h*.14);
            box(g,x,y+r,w,h-2*r,fill);
            g.fillStyle=fill;g.beginPath();g.ellipse(n.x,y+h-r,w/2,r,0,0,Math.PI*2);g.fill();
            g.fillStyle=n.selected?c.accent:c.line;g.beginPath();g.ellipse(n.x,y+r,w/2,r,0,0,Math.PI*2);g.fill();
            g.beginPath();g.ellipse(n.x,y+r,w/2-1,r-.5,0,0,Math.PI);g.strokeStyle=n.selected?c.paper:c.neutral;g.lineWidth=1.2;g.stroke();
          } else if(n.shape==="page") {
            const fold=Math.min(w*.16,h*.20,16);
            poly(g,[[x,y],[x+w-fold,y],[x+w,y+fold],[x+w,y+h],[x,y+h]],fill);
            poly(g,[[x+w-fold,y],[x+w,y+fold],[x+w-fold,y+fold]],n.selected?c.paper:c.neutral);
          } else if(n.shape==="person") {
            const r=Math.min(w*.13,h*.15,11), cy=y+h*.19;
            dot(g,n.x,cy,r,n.selected?c.accent:c.muted);
            box(g,n.x-1.7*r,cy+r+2,3.4*r,1.64*r,n.selected?c.accent:c.muted,r*.8);
          } else if(n.shape!=="text") box(g,x,y,w,h,fill,6);
          if(!showLabel) return;
          const outside=n.shape==="text" || n.shape==="person";
          const textY=n.shape==="person"?y+h*.83:n.y+(["server","database","page"].includes(n.shape)?h*.08:0);
          const lines=n.type?.lines ?? String(n.label).split("\n");
          const fontSize=n.type?.em ?? Math.min(n.fontSize??23,h*(n.shape==="person"?.30:.58)/Math.max(1,lines.length*.72));
          for(let i=0;i<lines.length;i++){
            label(g,lines[i],n.x,textY+(i-(lines.length-1)/2)*fontSize*1.06,fontSize,
              outside?(n.selected?c.accent:c.ink):ink,"center",w*(n.shape==="circle"?.78:.9),n.selected?700:550);
          }
        } finally {g.restore();}
      }
      nodes.filter(n=>n.shape==="group").forEach(drawNode);
      props.edges.forEach(edge);
      nodes.filter(n=>n.shape!=="group").forEach(drawNode);
    }

    // Sample a curve only up to the shared playhead. Its tangent determines the arrowhead.
    function studyArrow(g, point, fraction, color, width=3, dashed=false, tip=9) {
      if (fraction <= 0) return;
      const stop = unit(fraction);
      const steps = Math.max(2, Math.ceil(55 * stop));
      g.save();
      g.strokeStyle = color;
      g.lineWidth = width;
      g.lineCap = "round";
      if (dashed) g.setLineDash([5, 7]);
      g.beginPath();
      g.moveTo(...point(0));
      for (let i=1; i<=steps; i++) g.lineTo(...point(stop * i / steps));
      g.stroke();
      g.restore();
      const [x,y] = point(stop);
      const [qx,qy] = point(Math.max(0, stop-.009));
      const angle = Math.atan2(y-qy, x-qx);
      const size = Math.min(tip, tip * stop * 9);
      poly(g, [[x,y],
        [x - size*Math.cos(angle-.47), y - size*Math.sin(angle-.47)],
        [x - size*Math.cos(angle+.47), y - size*Math.sin(angle+.47)]], color);
    }

    function studyCurve(start, control, end) {
      return function(t) {
        const u = 1-t;
        return [u*u*start[0] + 2*u*t*control[0] + t*t*end[0],
                u*u*start[1] + 2*u*t*control[1] + t*t*end[1]];
      };
    }

    function ringHandoff(g, p, labels, c, props) {
      const cx=484, cy=283, radius=159;
      function onRing(degrees) {
        const theta=(degrees-90)*Math.PI/180;
        return [cx+radius*Math.cos(theta),cy+radius*Math.sin(theta)];
      }
      const marks=["A","B","C","D","E"];
      const owners=[46,135,226,315,19];
      const keys=[349,97,194,260];
      const keyNames=[props.keyLabel || "K0","K1","K2","K3"];
      const launch=ramp(p,.21,.405), arrival=ramp(p,.024,.135);
      const lastX=196,lastY=378;
      const newPoint=onRing(owners[4]);
      const oldPoint=onRing(owners[0]);
      const keyPoint=onRing(keys[0]);
      const ringPoint=(x,y,text,fill,fg,r=18)=>{
        dot(g,x,y,r+2,c.ink);
        dot(g,x,y,r,fill);
        label(g,text,x,y,17,fg,"center",r*1.7,700);
      };
      label(g,"Nodos",83,112,22,c.muted,"left",134,620);
      labels.slice(0,5).forEach((value,i)=>{
        const y=162+i*54;
        const a=i===4?arrival:1;
        if (!a) return;
        g.save();g.beginPath();g.rect(79,y-22,147,44*a);g.clip();
        box(g,80,y-20,145,40,i===4?c.accent:c.quiet,7);
        label(g,value,92,y,19,i===4?c.paper:c.ink,"left",88,600);
        ringPoint(lastX,y,marks[i],c.paper,c.ink,13);
        g.restore();
      });
      g.beginPath();g.arc(cx,cy,radius,0,Math.PI*2);
      g.lineWidth=3;g.strokeStyle=c.muted;g.stroke();
      const newLink=ramp(p,.64,.85);
      const oldLink=ramp(p,.57,.76);
      studyArrow(g,studyCurve([keyPoint[0]-2,keyPoint[1]-17],
        [cx-9,cy-radius-89],[newPoint[0]-4,newPoint[1]-18]),newLink,c.accent,3);
      studyArrow(g,studyCurve([keyPoint[0]+4,keyPoint[1]+16],
        [cx+3,cy-radius+111],[oldPoint[0]-20,oldPoint[1]-3]),oldLink,c.muted,2,true);
      const cancel=ramp(p,.82,.89);
      if(cancel>0) {
        const x=cx+8,y=cy-radius+65;
        box(g,x-9,y-10,20,20,c.paper,3);
        line(g,x-7,y-7,x-7+14*cancel,y-7+14*cancel,c.accent,4);
        line(g,x+7,y-7,x+7-14*cancel,y-7+14*cancel,c.accent,4);
      }
      owners.slice(0,4).forEach((a,i)=>{
        const [x,y]=onRing(a);
        ringPoint(x,y,marks[i],c.ink,c.paper);
      });
      keys.forEach((a,i)=>{
        const [x,y]=onRing(a);
        ringPoint(x,y,keyNames[i],c.paper,c.ink,17);
      });
      if(launch>0) {
        const path=studyCurve([lastX,lastY],[330,238],newPoint);
        const [x,y]=path(launch);
        ringPoint(x,y,marks[4],c.accent,c.paper);
      }
      label(g,"Claves",733,164,22,c.muted,"left",141,620);
      keyNames.forEach((key,i)=>{
        const y=207+i*45;
        ringPoint(752,y,key,c.paper,c.ink,14);
        const mark=i===0 && cancel>0 ? 4:i;
        label(g,"→ "+(labels[mark] || marks[mark]),777,y,19,
          mark===4?c.accent:c.ink,"left",130,600);
      });
    }

    function bitProbe(g,p,labels,c,props) {
      const bits=props.bits || {size:10,groups:[[1,3,4],[0,4,8],[1,5,8]]};
      const size=bits.size, groups=bits.groups;
      const cell=Math.min(68,734/size), left=(960-size*cell)/2, rowY=267;
      const starts=[[362,103],[601,103],[461,430]];
      const windows=[[.025,.20],[.32,.48],[.645,.844]];
      const high=new Set();
      groups.forEach((indices,i)=>{
        const [begin,end]=windows[i];
        if (p<=begin) return;
        const [x,y]=starts[i],below=i===2;
        label(g,labels[i],x,y,25,i===1?c.accent:c.ink,"center",202,680);
        indices.forEach((index,k)=>{
          const step=(end-begin)*.52/Math.max(1,indices.length-1);
          const part=ramp(p,begin+k*step,end-(indices.length-1-k)*step);
          const tx=left+(index+.5)*cell;
          const ty=below?rowY+52:rowY-28;
          const start=[x+(k-(indices.length-1)/2)*8,y+(below?-17:18)];
          const path=studyCurve(start,[mix(x,tx,.82),mix(start[1],ty,.2)],[tx,ty]);
          studyArrow(g,path,part,below?c.muted:(i===1?c.accent:c.ink),2.4,below,8);
          if (!below && part>=1) high.add(index);
        });
      });
      for(let i=0;i<size;i++) {
        const x=left+i*cell;
        const match=p>=.844&&groups[2].includes(i);
        box(g,x+1,rowY-25,cell-2,50,high.has(i)?c.ink:c.quiet,4);
        if(match) box(g,x+1,rowY+20,cell-2,5,c.accent,2);
        label(g,high.has(i)?"1":"0",x+cell/2,rowY,27,high.has(i)?c.paper:c.ink,"center",cell-8,680);
        label(g,String(i),x+cell/2,rowY+39,15,c.muted,"center",cell-6,550);
      }
      const show=ramp(p,.857,.925);
      if(show>0) {
        const possible=groups[2].every(i=>high.has(i));
        line(g,575,430,575+42*show,430,c.muted,2);
        if(show>.42) {
          box(g,622,410,150,40,possible?c.ink:c.accent,6);
          label(g,possible?"Posible":"Descartado",697,430,19,c.paper,"center",136,640);
        }
      }
    }

    function messageLadder(g,p,labels,c,props,elapsed=p,viewport) {
      const msgs=props.exchanges || [
        {from:0,label:"SYN"}, {from:1,label:"SYN + ACK"}, {from:0,label:"ACK"}
      ];
      const compact=viewport && viewport.width<=viewport.height*1.33;
      const height=compact ? 960*viewport.height/viewport.width : 540;
      const em=Math.max(42,Math.ceil(height/50));
      const pitch=compact ? Math.min(259,(height*.9-145)/msgs.length) : Math.min(83,312/msgs.length);
      const left=compact?172:257, right=compact?788:704;
      const top=compact ? 270-(pitch*msgs.length-133)/2 : 134;
      const lane=[left,right], offset=compact ? pitch*.48 : 25;
      const slope=Math.min(compact?48:22,pitch*.35);
      const lastY=top+27+pitch*msgs.length;
      const start=.065, finish=.885, step=(finish-start)/msgs.length;
      let railEnd=top;
      msgs.forEach((msg,i)=>{
        const a=start+i*step, reach=ramp(p,a-.05,a+.84*step);
        if(reach>0) railEnd=Math.max(railEnd,mix(top,top+offset+13+i*pitch+slope,reach));
      });
      lane.forEach((x,i)=>{
        if(compact){
          box(g,x-150,top-121,300,115,c.quiet,8);
          label(g,labels[i],x,top-64,em,c.ink,"center",275,620);
        } else {
          box(g,x-87,80,174,51,c.quiet,8);
          label(g,labels[i],x,105,26,c.ink,"center",151,620);
        }
        if(railEnd>top) line(g,x,top,x,Math.min(lastY,railEnd),c.muted,compact?4:2);
      });
      msgs.forEach((msg,i)=>{
        const a=start+i*step, progress=ramp(p,a,a+.84*step);
        if(!progress) return;
        const x=lane[msg.from],tx=lane[1-msg.from],y=top+offset+i*pitch;
        const path=t=>[mix(x,tx,t),y+slope*t];
        studyArrow(g,path,progress,c.ink,compact?4.6:2.6,false,compact?20:11);
        dot(g,x,y,compact?7:3.5,c.accent);
        if(progress>.47 && elapsed>=(props.poseLabels?.["message-"+(i+1)] ?? 0)) {
          if(compact) {
            const type=boxType(g,{label:msg.label,w:.53,h:Math.min(144,pitch*.84)/540,
                                   fontSize:em,minFontSize:Math.ceil(height/50)},c.font,msg);
            const h=type.em*1.12*type.lines.length+12;
            const cy=y+slope/2;
            g.font="700 "+type.em+"px "+c.font;
            const gap=Math.min(490,Math.max(...type.lines.map(t=>g.measureText(t).width))+32);
            box(g,480-gap/2,cy-h/2,gap,h,c.paper,2);
            type.lines.forEach((t,j)=>label(g,t,480,cy+(j-(type.lines.length-1)/2)*type.em*1.12,type.em,c.ink,"center",465,630));
            return;
          }
          g.save();
          g.font=g.font.replace(/[\d.]+px/,"21px");
          const gap=Math.min(199,g.measureText(msg.label).width+16);
          g.restore();
          box(g,480-gap/2,y+slope/2-16,gap,31,c.paper,2);
          label(g,msg.label,480,y+slope/2,21,c.ink,"center",188,630);
        }
      });
    }

    function detailCallout(g,p,labels,c,props) {
      const parts=props.parts || ["https://","ejemplo.net","/archivo/","plano"];
      const focus=props.focusLabel || "Dirección";
      const zoom=ramp(p,.05,.195), back=ramp(p,.816,.955);
      const s=mix(mix(.12,1,zoom),.63,back);
      const x=mix(mix(399,133,zoom),445,back), y=mix(mix(170,130,zoom),71,back);
      const actorX=mix(mix(201,41,zoom),205,back);
      const actorY=mix(mix(175,385,zoom),219,back);
      const subjectScale=mix(mix(.85,.62,zoom),.92,back);
      g.save();g.translate(actorX,actorY);g.scale(subjectScale,subjectScale);
      dot(g,0,-59,11,c.ink);
      box(g,-16,-44,32,20,c.ink,8);
      label(g,focus,0,0,22,c.ink,"center",138,650);
      line(g,0,16,0,59,c.muted,2);
      box(g,-104,59,208,115,c.ink,7);
      box(g,-101,62,202,109,c.paper,5);
      box(g,-99,64,198,20,c.quiet,4);
      [0,1,2].forEach(i=>dot(g,-88+11*i,74,2.5,c.muted));
      box(g,-46,69,132,10,c.paper,3);
      g.restore();
      if(p<.025) return;
      line(g,actorX+56*subjectScale,actorY-5,x+2,y+205*s,c.muted,2);
      g.save();g.translate(x,y);g.scale(s,s);
      box(g,0,0,697,220,c.ink,9);
      box(g,3,3,691,214,c.paper,7);
      if(s>=.52) label(g,focus,348,38,26,c.ink,"center",633,650);
      // Give each contiguous part a little breathing room while preserving its relative length.
      const widths=parts.map(v=>Math.max(4,Math.min(21,String(v).length)));
      const denom=widths.reduce((a,b)=>a+b,0);
      const times=[.21,.40,.53,.625];
      let partX=27;
      parts.forEach((value,i)=>{
        const w=643*widths[i]/denom,mid=partX+w/2;
        const visible=ramp(p,times[i],times[i]+.067);
        box(g,partX,85,w-2,41,i%2?c.line:c.quiet,3);
        if(s>=.55) label(g,value,mid,105,23,c.ink,"center",w-11,610);
        if(visible>0) {
          line(g,mid,127,mid,127+27*visible,c.muted,2);
          if(visible>.65) {
            dot(g,mid,127,3,c.accent);
            label(g,labels[i],mid,179,20,c.ink,"center",w-6,600);
          }
        }
        partX+=w;
      });
      g.restore();
    }

    // Long division produces remainders downward; the endpoint reads them upward.
    function radixLadder(g, p, labels, c, props) {
      const finiteInteger = (n, fallback, max) => Number.isInteger(n) && n >= 0 && n <= max ? n : fallback;
      const candidate = finiteInteger(props.base, 62, 62);
      const base = candidate >= 2 ? candidate : 62;
      const value = finiteInteger(props.value, Math.min(11157, base ** 5 - 1), base ** 5 - 1);
      const alphabet = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ";
      const rows = [];
      let dividend = value;
      do {
        const quotient = Math.floor(dividend / base);
        const remainder = dividend % base;
        rows.push({ dividend, quotient, remainder, glyph: alphabet[remainder] });
        dividend = quotient;
      } while (dividend > 0);

      const spacing = Math.min(74, 250 / rows.length);
      const originY = 262 - (rows.length - 1) * spacing / 2;
      const frame = {x:75,y:95,w:810,h:350};
      box(g,frame.x,frame.y,frame.w,frame.h,c.line,9);
      box(g,frame.x+2,frame.y+2,frame.w-4,frame.h-4,c.paper,8);
      label(g,labels[0],142,132,21,c.ink,"left",165,600);
      label(g,labels[1],432,132,21,c.ink,"center",143,600);
      if (p >= .65) label(g,labels[2],619,132,21,c.ink,"center",138,600);
      const endpointX = 770;
      line(g,endpointX-66,285,endpointX+64,285,c.line,2);
      let encoded = "";
      rows.forEach(({dividend, quotient, remainder, glyph}, i) => {
        const y = originY + i * spacing;
        const x = 141 + i * 15;
        // Scaffolds are fixed throughout the computation, as in the reference.
        label(g,String(base),x-9,y,19,c.muted,"right",40);
        line(g,x,y-13,x,y+17,c.muted,1.8);
        line(g,x,y+17,x+67,y+17,c.muted,1.8);
        const start = .015 + .46 * i / rows.length;
        const close = start + .46 / rows.length;
        const computing = p>=start && p<close-.056;
        if (i === 0 || p >= start) label(g,String(dividend),x+7,y,23,computing ? c.accent : c.ink,"left",91,650);
        if (i === rows.length-1 && p >= close) label(g,String(quotient),x+23,y+spacing*.64,19,c.muted,"left",60);
        const remainderMove = ramp(p,close-.065,close+.035);
        if (remainderMove > 0) {
          const rx = mix(x+88,432,remainderMove);
          label(g,String(remainder),rx,y,24,remainderMove<1 ? c.accent : c.ink,"center",70,650);
        }
        const reverseIndex = rows.length - 1 - i;
        const decodeStart = .70 + .25 * reverseIndex / rows.length;
        const map = ramp(p,decodeStart,decodeStart+.11/rows.length);
        if (map > 0) {
          label(g,glyph,mix(462,619,map),y,26,c.accent,"center",56,700);
        }
      });
      for (let j=0; j<rows.length; j++) {
        if (p >= .70 + (.25*j+.16)/rows.length) encoded += rows[rows.length-1-j].glyph;
      }
      label(g,encoded,endpointX,260,34,c.accent,"center",137,700);
    }

    // Independent renditions share a lower-left corner and each retains its own input.
    function resolutionFan(g, p, labels, c) {
      const x=348, bottom=442;
      const startY=102, row=45;
      const fills=[c.ink,c.neutral,c.quiet,c.ink,c.neutral,c.quiet,c.accent];
      const originX=161, originY=268;
      for (let i=0; i<7; i++) {
        const start=.035+i*.113;
        const top=startY+i*row;
        const u=ramp(p,start,start+.064);
        if (u>0) line(g,originX+38,originY,mix(originX+38,x,u),mix(originY,top+17,u),c.muted,2.2);
      }
      box(g,originX-36,originY-28,72,56,c.ink,5);
      for (let n=0;n<5;n++) {
        box(g,originX-31+n*13,originY-24,7,4,c.paper);
        box(g,originX-31+n*13,originY+20,7,4,c.paper);
      }
      poly(g,[[originX-8,originY-13],[originX+13,originY],[originX-8,originY+13]],c.paper);
      label(g,labels[0],originX,originY+52,20,c.ink,"center",147,600);
      for (let i=0; i<7; i++) {
        const top=startY+i*row, width=493-i*49;
        const arrive=ramp(p,.067+i*.113,.115+i*.113);
        if (arrive<=0) continue;
        g.save();
        g.beginPath();
        g.rect(x,top,width*arrive,(bottom-top)*arrive);
        g.clip();
        box(g,x,top,width,bottom-top,c.line,7);
        box(g,x+1.5,top+1.5,width-3,bottom-top-3,fills[i],6);
        label(g,labels[i+1],x+14,top+18,20,i===0||i===3||i===6 ? c.light : c.ink,"left",width-28,650);
        g.restore();
      }
    }

    // Refill once; consume exactly one token for each admitted request.
    function tokenGate(g, p, labels, c, props) {
      const count = (n, fallback, lo) => Number.isInteger(n) && n >= lo && n <= 5 ? n : fallback;
      const tokens = count(props.tokens,1,0), requests = count(props.requests,2,1);
      const open = ramp(p,.342,.447);
      const centerX=480, bucketY=mix(264+73*ramp(p,.094,.202),201,open), decisionY=313;
      const admitted=Math.min(tokens,requests);
      function arrow(ax,ay,bx,by,u) {
        if (u<=0) return;
        const x=mix(ax,bx,u), y=mix(ay,by,u), a=Math.atan2(by-ay,bx-ax);
        line(g,ax,ay,x,y,c.muted,2);
        poly(g,[[x,y],[x-8*Math.cos(a)+4*Math.sin(a),y-8*Math.sin(a)-4*Math.cos(a)],[x-8*Math.cos(a)-4*Math.sin(a),y-8*Math.sin(a)+4*Math.cos(a)]],c.muted);
      }
      function capsule(x,y,color) {
        box(g,x-12,y-7,24,14,color,7);
      }
      if (p >= .095) {
        const refillY=bucketY-107;
        const enter=ramp(p,.095,.198);
        const dy=13*(1-enter);
        g.save();
        g.beginPath();
        g.rect(centerX-24,refillY-21+dy,137,81*enter);
        g.clip();
        box(g,centerX-10,refillY-17+dy,20,44,c.ink,8);
        poly(g,[[centerX-21,refillY+19+dy],[centerX+21,refillY+19+dy],[centerX,refillY+42+dy]],c.ink);
        dot(g,centerX,refillY-3+dy,3.6,c.paper);
        dot(g,centerX,refillY+9+dy,3.6,c.paper);
        label(g,labels[1],centerX+18,refillY+5+dy,19,c.ink,"left",94,650);
        g.restore();
      }
      let spent=0;
      const trips=[];
      for (let i=0; i<requests; i++) {
        const start=.49 + i*.42/requests;
        const move=ramp(p,start,start+.36/requests);
        const allowed=i<admitted;
        if (allowed && move>=.48) spent++;
        trips.push({move,allowed});
      }
      const stock=p<.22 ? 0 : tokens-spent;
      // Open rim and tapered walls identify a bucket even at zero stock.
      poly(g,[[424,bucketY-26],[536,bucketY-26],[526,bucketY+30],[434,bucketY+30]],c.ink);
      poly(g,[[428,bucketY-23],[532,bucketY-23],[523,bucketY+27],[437,bucketY+27]],c.paper);
      g.beginPath(); g.ellipse(centerX,bucketY-24,55,8,0,0,2*Math.PI); g.fillStyle=c.ink; g.fill();
      g.beginPath(); g.ellipse(centerX,bucketY-24,51,5.8,0,0,2*Math.PI); g.fillStyle=c.paper; g.fill();
      for(let i=0;i<stock;i++) dot(g,centerX+(i-(stock-1)/2)*15,bucketY+13,5,c.accent);
      if (open <= 0) return;
      arrow(centerX,bucketY+32,centerX,decisionY-44,open);
      arrow(259,decisionY,centerX-80,decisionY,open);
      arrow(centerX+80,decisionY,703,decisionY,open);
      arrow(centerX,decisionY+42,centerX,408,open);
      if (open<.55) return;
      box(g,112,decisionY-37,147,74,c.quiet,7);
      box(g,703,decisionY-37,147,74,c.quiet,7);
      box(g,405,410,150,55,c.quiet,7);
      poly(g,[[centerX,decisionY-42],[centerX+78,decisionY],[centerX,decisionY+42],[centerX-78,decisionY]],c.ink);
      label(g,"≥ 1",centerX,decisionY,27,c.light,"center",84,700);
      label(g,labels[0],185,decisionY-55,20,c.ink,"center",164,600);
      label(g,labels[2],776,decisionY-55,20,c.ink,"center",164,600);
      label(g,labels[3],480,488,20,c.ink,"center",190,600);
      trips.forEach(({move,allowed},i) => {
        const sx=137+(i%3)*37,sy=decisionY+(i>=3 ? 13 : requests>3 ? -12 : 0);
        const rank=allowed?i:i-admitted;
        const dx=(allowed?724:425)+(rank%3)*35,dy=(allowed?decisionY:438)+(rank>=3 ? 12 : -4);
        let x,y;
        if (move<=.48) {
          x=mix(sx,centerX,move/.48); y=mix(sy,decisionY+12,move/.48);
        } else if (allowed) {
          x=mix(centerX,dx,(move-.48)/.52); y=mix(decisionY+12,dy,(move-.48)/.52);
        } else {
          const outbound=(move-.48)/.52;
          x=mix(centerX,dx,ramp(outbound,.65,1)); y=mix(decisionY+12,dy,ramp(outbound,0,.78));
        }
        capsule(x,y,move>.48 && !allowed ? c.muted : c.accent);
      });
    }

    // Populate three priority shelves before revealing how a selector joins them.
    function queueRouter(g, p, labels, c, props) {
      const criteria=Array.isArray(props.criteria) ? props.criteria.slice(0,3) : [];
      const cx=mix(419,385,ramp(p,.025,.23)), cy=302, qx=514;
      const ys=[165,302,438];
      const mergeStart=criteria.length ? .785 : .55;
      const branch=(x1,y1,x2,y2,fraction) => {
        if (fraction>0) line(g,x1,y1,mix(x1,x2,fraction),mix(y1,y2,fraction),c.muted,2.5);
      };
      ys.forEach((y,i) => {
        const start=.045+i*.07, stroke=ramp(p,start,start+.1);
        branch(cx+47,cy,qx-42,y,stroke);
        const merge=ramp(p,mergeStart+i*.017,mergeStart+.096+i*.017);
        branch(qx+44,y,656,cy,merge);
        const arrive=ramp(p,start+.067,start+.15);
        if (arrive<=0) return;
        const n=Math.ceil(arrive*5);
        for (let j=n-1;j>=0;j--) {
          const sx=qx-38+j*3, sy=y-22-j*5;
          box(g,sx,sy,76,42,c.muted,3);
          box(g,sx+1.5,sy+1.5,73,39,c.paper,2);
        }
        label(g,labels[i+1],qx,y,19,c.ink,"center",67,650);
      });
      box(g,cx-49,cy-22,98,44,c.ink,6);
      label(g,labels[0],cx,cy,20,c.light,"center",84,650);
      const input=ramp(p,.30,.375);
      const inputLabel=typeof props.inputLabel === "string" ? props.inputLabel : "";
      if (inputLabel && input>0) {
        branch(169,cy,cx-52,cy,input);
        label(g,inputLabel,166,cy-16,18,c.ink,"center",192,550);
      }
      if (p<mergeStart && criteria.length) {
        criteria.forEach((criterion,i) => {
          const rise=ramp(p,.397+i*.039,.445+i*.039);
          if (rise<=0 || typeof criterion!=="string") return;
          box(g,584,114+i*35,137*rise,29,i===0?c.ink:c.quiet,3);
          if (rise>.94) label(g,criterion,652,128+i*35,15,i===0?c.light:c.ink,"center",124,550);
        });
      }
      const selector=ramp(p,mergeStart+.045,mergeStart+.12);
      if (selector>0) {
        box(g,655,cy-25,100*selector,50,c.accent,6);
        if (selector>.88) label(g,labels[4],705,cy,20,c.light,"center",86,650);
      }
    }
    return Object.freeze({
      "staged-network": stagedNetwork,
      "ring-handoff": ringHandoff,
      "bit-probe": bitProbe,
      "message-ladder": messageLadder,
      "detail-callout": detailCallout,
      "radix-ladder": radixLadder,
      "token-gate": tokenGate,
      "resolution-fan": resolutionFan,
      "queue-router": queueRouter
    });
  };
})();
