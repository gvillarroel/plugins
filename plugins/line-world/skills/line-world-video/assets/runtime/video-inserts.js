/* Transparent Line World inserts. The caller owns the clock and a dedicated canvas. */
(() => {
  "use strict";
  const palette = {paper:"#ffffff", ink:"#333e48", red:"#9e1b32", gray:"#696969", line:"#cfcfcf", quiet:"#e7e7e7"};
  const {paper, ink, red, gray, line, quiet} = palette;
  const layouts = {
    goal:       [668, 248, "label current goal unit"],
    bars:       [748, 350, "label rows unit"],
    checklist:  [702, 340, "label tasks done"],
    quote:      [748, 290, "quote author role"],
    speaker:    [650, 214, "name role team"],
    metric:     [570, 290, "icon label value unit detail"],
    comparison: [704, 286, "label before after unit"],
    fraction:   [692, 252, "label part total unit"],
    trend:      [714, 332, "label unit axis points"],
    step:       [720, 220, "index count title detail"],
    flow:       [780, 304, "label nodes"],
    callout:    [524, 152, "target label detail"],
    definition: [740, 258, "term meaning"],
    source:     [626, 142, "source detail"]
  };
  const clamp = x => Math.max(0,Math.min(1,x));
  const ease = x => (x=clamp(x), x*x*(3-2*x));
  const phase = (time,a,b) => ease((time-a)/(b-a));
  const format = n => n.toLocaleString("es-ES",{useGrouping:false, maximumSignificantDigits:17});
  function require(value, message) {
    if(!value) throw new Error(message);
  }
  function string(value, key) {
    require(typeof value==="string" && value.trim() && value.length<=180 && !/[\u0000-\u001f]/.test(value),
            "Revisa el texto de "+key+".");
  }
  function validate(s) {
    require(s && typeof s==="object" && typeof s.kind==="string" && Object.hasOwn(layouts,s.kind), "Plantilla desconocida.");
    const keys=layouts[s.kind][2].split(" ");
    const common=s.kind==="callout"?["kind","duration"]:["kind","duration","position","captionSafe","reelSafe"];
    for(const key of ["captionSafe","reelSafe"]) {
      if (key in s) require(typeof s[key]==="boolean","Usa true o false en "+key+".");
    }
    require(Object.keys(s).every(k=>keys.includes(k)||common.includes(k)), "Campo ajeno a la plantilla "+s.kind+".");
    require(Number.isFinite(s.duration) && s.duration>=3.5 && s.duration<=60,"Duración admitida de 3,5 a 60 s.");
    if ("position" in s) require(["top-left","top-right","bottom-left","bottom-right"].includes(s.position),"Posición de capa desconocida.");
    for(const k of keys) {
      if(["current","goal","rows","tasks","done","part","total","before","after","points","target","nodes","index","count"].includes(k)) continue;
      string(s[k],k);
    }
    const number = n => Number.isFinite(n) && Math.abs(n)<=1e9;
    const icon = id => require(globalThis.LineWorldInsertIcons?.names.includes(id),"Icono no disponible: "+id);
    if(s.kind==="goal") require(number(s.current)&&s.current>=0&&number(s.goal)&&s.goal>0,
      "Usa un avance no negativo y una meta positiva.");
    if(s.kind==="bars") {
      require(Array.isArray(s.rows)&&s.rows.length>=2&&s.rows.length<=4,"Usa de dos a cuatro categorías.");
      for(const row of s.rows) {
        require(row && Object.keys(row).length===2 && number(row.value) && row.value>=0,"Cada fila necesita label y un valor no negativo en value.");
        string(row.label,"label");
      }
    }
    if(s.kind==="checklist") {
      require(Array.isArray(s.tasks)&&s.tasks.length>=2&&s.tasks.length<=4&&Number.isInteger(s.done)&&
        s.done>=0&&s.done<=s.tasks.length,"Usa de dos a cuatro tareas y un recuento válido.");
      for(const task of s.tasks) string(task,"tasks");
    }
    if(s.kind==="metric") icon(s.icon);
    if(s.kind==="comparison") require([s.before,s.after].every(n=>number(n)&&n>=0),"Usa dos medidas no negativas, con la misma unidad.");
    if(s.kind==="fraction") require([s.part,s.total].every(Number.isSafeInteger) && s.part>=0 && s.part<=s.total &&
      s.total>0 && s.total<=1e9,"Indica recuentos enteros y una base positiva que incluya todos los casos.");
    if(s.kind==="step") require([s.index,s.count].every(Number.isInteger) && s.index>=1 && s.index<=s.count &&
      s.count>=2 && s.count<=12,"Revisa el número de paso y la cantidad de etapas.");
    if(s.kind==="flow") {
      require(Array.isArray(s.nodes) && [2,3,4].includes(s.nodes.length),"Usa de dos a cuatro etapas.");
      for(const n of s.nodes) {
        require(n && Object.keys(n).length===2,"Cada nodo necesita icon y label.");
        icon(n.icon); string(n.label,"label");
      }
    }
    if(s.kind==="callout") require(Array.isArray(s.target)&&s.target.length===2&&s.target.every(x=>number(x)&&x>=.03&&x<=.97),
        "Indica dos coordenadas de destino entre 0,03 y 0,97.");
    if(s.kind==="trend") {
      require(Array.isArray(s.points) && s.points.length>=2 && s.points.length<=36 && s.points.every((p,i)=>
        Array.isArray(p) && p.length===2 && number(p[0]) && (!i || p[0]>s.points[i-1][0]) &&
        (p[1]===null||number(p[1]))) && s.points.some(p=>p[1]!==null),
        "Usa de 2 a 36 pares [tiempo, valor] en orden creciente. Usa null para ausencias.");
    }
    return s;
  }

  function create(canvas, input) {
    const s=validate(structuredClone(input)), g=canvas.getContext("2d");
    const [w,h]=layouts[s.kind], normalScale=Math.min(canvas.width,canvas.height)/900;
    // Place the outer edge on a pixel boundary. Only shrink a plate if moving
    // it would encroach on the left margin. Keep text in the native canvas.
    const rightLimit=Math.floor(canvas.width*.85);
    const scale=s.reelSafe ? Math.min(normalScale,(rightLimit-Math.ceil(canvas.width*.055))/w) : normalScale;
    const W=canvas.width/scale, H=canvas.height/scale;
    require(g && Number.isFinite(W) && Number.isFinite(H) && scale>0,"El lienzo debe tener tamaño positivo.");
    const marginX=W*.055, marginY=H*.067;
    const position=s.position || "bottom-left";
    const rightEdge=s.reelSafe ? rightLimit/scale : W-marginX;
    let ox=position.endsWith("left")?marginX:rightEdge-w;
    let oy=position.startsWith("top")?marginY:H-(s.captionSafe?H*.24:marginY)-h;
    const point=s.target && [s.target[0]*W,s.target[1]*H];
    if(point) {
      const [x,y]=point;
      ox=x>W/2?marginX:W-marginX-w;
      oy=y>H/2?Math.max(marginY,y-h-145):Math.min(H-marginY-h,y+145);
    }
    // The encoder reuses the reading pose until the exit starts.
    const settled={speaker:.43,source:.43,metric:1.03,comparison:1.13,fraction:1.15,
      step:.94,flow:1.58,trend:1.4,callout:.84,definition:.9,goal:1.16,bars:1.36,checklist:1.36,quote:.83}[s.kind];
    const hold=[settled,s.duration-.36];
    const cache = new Map();
    let t;
    function box(x,y,width,height,fill) {
      g.fillStyle=fill; g.fillRect(x,y,width,height);
    }
    function stroke(points,width,color) {
      g.beginPath(); g.moveTo(...points[0]);
      for(const pt of points.slice(1)) g.lineTo(...pt);
      g.lineWidth=width; g.strokeStyle=color;g.stroke();
    }
    function disc(x,y,r,fill) {
      g.beginPath();g.arc(x,y,r,0,Math.PI*2);g.fillStyle=fill;g.fill();
    }
    function symbol(id,x,y,size,color) {
      globalThis.LineWorldInsertIcons.draw(g,id,x,y,size,color);
    }
    function font(size,weight) {return weight+' '+size+'px "Space Grotesk", Arial, sans-serif';}
    function fit(text,width,size,weight=600,min=26,lines=1) {
      const key=JSON.stringify([text,width,size,weight,min,lines]);
      if(cache.has(key)) return cache.get(key);
      for(let em=size;em>=min;em--) {
        g.font=font(em,weight);
        const rows=[];
        for(const word of text.trim().split(/\s+/)) {
          const i=rows.length-1;
          if(i>=0 && g.measureText(rows[i]+" "+word).width<=width) rows[i]+=" "+word;
          else rows.push(word);
        }
        if(rows.length<=lines && rows.every(row=>g.measureText(row).width<=width)) {
          // Balance adjacent lines without splitting words or shrinking the type.
          const measure = value => g.measureText(value).width;
          for(let pass=1;pass<rows.length;pass++) {
            for(let i=rows.length-1;i>0;i--) {
              while(rows[i-1].includes(" ")) {
                const split=rows[i-1].lastIndexOf(" ");
                const next=rows[i-1].slice(split+1)+" "+rows[i];
                if(measure(next)>=measure(rows[i-1]) || measure(next)>width) break;
                rows[i]=next;
                rows[i-1]=rows[i-1].slice(0,split);
              }
            }
          }
          const layout={rows,em,weight};
          cache.set(key,layout);
          return layout;
        }
      }
      throw new Error("Acorta el rótulo para que se lea sin recortes: "+text);
    }
    function text(value,x,y,width,size,color=ink,weight=600,align="left",min=26,lines=1) {
      const layout=fit(value,width,size,weight,min,lines);
      g.font=font(layout.em,layout.weight);g.fillStyle=color;g.textAlign=align;
      g.textBaseline="middle";
      layout.rows.forEach((row,i)=>g.fillText(row,x,y+(i-(layout.rows.length-1)/2)*layout.em*1.13));
    }
    function badge(id,x,y,side,color) {
      box(x,y,side,side,color);symbol(id,x+side/2,y+side/2,side*.57,color===red?paper:ink);
    }
    function heading(value) {
      box(34,33,10,36,red);
      text(value,62,51,w-96,36);
    }
    function plate() {
      box(0,0,w,h,paper);
      g.lineWidth=1.5;g.strokeStyle=line;g.strokeRect(.75,.75,w-1.5,h-1.5);
    }
    function goal() {
      heading(s.label);
      text(format(s.current),32,139,245,84,ink,700,"left",40);
      text("Meta "+format(s.goal)+" "+s.unit,w-34,148,w-330,32,red,600,"right",24);
      const length=w-68, max=Math.max(s.current,s.goal);
      const marker=34+length*(s.goal/max);
      box(34,198,length,16,quiet);
      box(34,198,length*(s.current/max)*phase(t,.31,1.16),16,red);
      box(marker-2,188,4,36,ink);
    }
    function bars() {
      heading(s.label+" · "+s.unit);
      const max=Math.max(...s.rows.map(row=>row.value));
      const size=Math.min(...s.rows.map(row=>fit(format(row.value),130,35,700,24).em));
      s.rows.forEach(({label,value},i)=>{
        const y=88+(i+.5)*236/s.rows.length, color=value===max&&max>0?red:ink;
        text(label,34,y,220,30,color,600,"left",24);
        box(276,y-12,292,24,quiet);
        if(value) box(276,y-12,292*(value/max)*phase(t,.27+.14*i,.94+.14*i),24,color);
        text(format(value),w-34,y,130,size,color,700,"right",24);
      });
    }
    function checklist() {
      heading(s.label);
      s.tasks.forEach((task,i)=>{
        const y=86+(i+.5)*230/s.tasks.length;
        const p=i<s.done?phase(t,.34+.22*i,.70+.22*i):0;
        g.lineWidth=3;g.strokeStyle=i<s.done?red:gray;
        g.strokeRect(37,y-16,32,32);
        if(p>0) {
          const a=Math.min(1,p*3), b=Math.max(0,(p*3-1)/2);
          stroke([[43,y],[43+7*a,y+7*a],[43+7*a+13*b,y+7*a-15*b]],4,red);
        }
        text(task,96,y,w-130,32,i<s.done?ink:gray,550,"left",25);
      });
    }
    function quote() {
      text("“",27,77,68,104,red,700);
      text(s.quote,98,107,w-136,40,ink,550,"left",29,3);
      box(98,198,(w-136)*phase(t,.28,.83),3,line);
      text(s.author,98,242,310,30,red,700,"left",24);
      text(s.role,w-38,242,278,27,gray,500,"right",23);
    }
    function speaker() {
      box(0,0,13,h,red);
      const tag=s.team.toLocaleUpperCase("es");
      text(tag,48,42,w-84,25,red,700,"left",23);
      text(s.name,46,104,w-82,58,ink,700,"left",37);
      text(s.role,48,165,w-84,34,gray,500);
    }
    function metric() {
      badge(s.icon,34,30,56,red);
      text(s.label,108,58,w-140,33);
      const value=fit(s.value,284,104,700,56);
      g.font=font(value.em,700);
      const end=34+g.measureText(s.value).width;
      text(s.value,34,155,284,104,ink,700,"left",56);
      text(s.unit,end+16,155+value.em*.18,w-end-50,43,red,600);
      box(34,216,(w-68)*phase(t,.37,1.03),3,line);
      text(s.detail,34,251,w-68,28,gray,500,"left",23);
    }
    function comparison() {
      heading(s.label);
      const max=Math.max(s.before,s.after)||1;
      const labels=["Antes","Después"], vals=[s.before,s.after];
      const measured=vals.map(v=>format(v)+" "+s.unit);
      const width=230;
      const size=Math.min(...measured.map(v=>fit(v,width,36,700,26).em));
      for(let i=0;i<2;i++) {
        const y=133+i*87;
        const color=i?red:gray;
        text(labels[i],34,y,143,30,color,600);
        const n=(w-196-width-58)*(vals[i]/max);
        // A wipe uncovers the measured length. A real zero stays at the origin.
        const progress=phase(t,.28+i*.28,.85+i*.28);
        if(n>0) box(196,y-15,n*progress,30,color);
        else disc(196,y,6,color);
        text(measured[i],w-34,y,width,size,i?red:ink,700,"right",26);
      }
      box(194,98,2,158,line);
    }
    function fraction() {
      const r=s.part/s.total, pct=Math.round(s.part*1000/s.total)/10, exact=(s.part*1000)%s.total===0;
      const label=!exact && pct===0?"<0,1":!exact && pct===100?">99,9":(exact?"":"≈")+format(pct);
      const cx=134,cy=h/2;
      const arc=(p,color)=>{
        g.strokeStyle=color;g.lineWidth=22;g.beginPath();
        g.arc(cx,cy,87,-Math.PI/2,Math.PI*(-.5+2*p));g.stroke();
      };
      arc(1,quiet);
      if(r) arc(r*phase(t,.25,1.15),red);
      text(label+" %",cx,cy,148,42,ink,700,"center",24);
      text(s.label,266,66,w-300,34,ink,600,"left",27,2);
      text(format(s.part)+" de "+format(s.total),266,142,w-300,48,red,700,"left",28);
      text(s.unit,266,197,w-300,30,gray,500);
    }
    function step() {
      const n=s.count, space=7, unit=(w-space*(n-1))/n;
      for(let i=0;i<n;i++) {
        const left=i*(unit+space);
        box(left,0,unit,10,i<s.index-1?gray:quiet);
        if(i===s.index-1) box(left,0,unit*phase(t,.32,.94),10,red);
      }
      const numbered=n=>String(n).padStart(2,"0");
      text("PASO  "+numbered(s.index)+" / "+numbered(n),34,51,w-68,26,red,700);
      text(s.title,32,108,w-64,48,ink,700,"left",32);
      text(s.detail,34,171,w-68,30,gray,500,"left",24,2);
    }
    function flow() {
      heading(s.label);
      const n=s.nodes.length, step=(w-48)/n, center=i=>24+step*(i+.5);
      const p=phase(t,.31,1.58)*(n-1);
      const active=Math.floor(p+1e-7), y=153;
      for(let i=0;i<n-1;i++) {
        const left=center(i)+57,right=center(i+1)-57;
        stroke([[left,y],[right,y]],3,gray);
        stroke([[right-11,y-9],[right,y],[right-11,y+9]],3,gray);
        if(i===active && p>i) disc(left+(right-left)*(p-i),y,8,red);
      }
      s.nodes.forEach((node,i)=>{
        badge(node.icon,center(i)-45,y-45,90,i===active?red:quiet);
        text(node.label,center(i),244,step-14,31,i===active?red:ink,600,"center",24,2);
      });
    }
    function trend() {
      const pts=s.points, vals=pts.map(p=>p[1]).filter(v=>v!==null);
      const lo=Math.min(...vals),hi=Math.max(...vals), first=pts[0][0], last=pts.at(-1)[0];
      const left=128,right=w-45,top=110,bottom=250;
      const X=v=>left+(v-first)/(last-first)*(right-left);
      const Y=v=>hi===lo?(bottom+top)/2:bottom-(v-lo)/(hi-lo)*(bottom-top);
      heading(s.label+" · "+s.unit);
      for(const v of new Set([lo,hi])) {
        text(format(v),left-21,Y(v),left-42,26,gray,500,"right",22);
        box(left,Y(v)-1,right-left,2,line);
      }
      text(format(first)+" "+s.axis,left,292,(right-left)/2-12,26,gray,500,"left",22);
      text(format(last)+" "+s.axis,right,292,(right-left)/2-12,26,gray,500,"right",22);
      const head=left+(right-left)*phase(t,.31,1.4);
      g.save();
      g.beginPath();g.rect(left-10,top-13,head-left+20,bottom-top+26);g.clip();
      for(let i=1;i<pts.length;i++) {
        const [a,av]=pts[i-1], [b,bv]=pts[i];
        if(av!==null && bv!==null) stroke([[X(a),Y(av)],[X(b),Y(bv)]],5,ink);
      }
      let selected=-1;
      for(const [i,[x,v]] of pts.entries()) {
        if(X(x)>head) break;
        if(v===null) continue;
        selected=i;
        disc(X(x),Y(v),6,ink);
      }
      if(selected>=0) {
        const [x,v]=pts[selected];
        disc(X(x),Y(v),10,red);
      }
      g.restore();
      for(const [x,v] of pts) if(v===null) {
        const pos=X(x),y=(top+bottom)/2;
        stroke([[pos-7,y-7],[pos+7,y+7]],4,gray);
        stroke([[pos-7,y+7],[pos+7,y-7]],4,gray);
      }
    }
    function definition() {
      text(s.term,36,56,w-72,45,ink,700,"left",33);
      box(36,98,(w-72)*phase(t,.15,.84),3,line);
      box(36,97,74*phase(t,.28,.9),5,red);
      text(s.meaning,36,173,w-72,33,ink,450,"left",28,3);
    }
    function source() {
      badge("book",26,31,80,quiet);
      text(s.source,128,49,w-160,32,ink,650);
      text(s.detail,128,96,w-160,27,gray,500,"left",23);
      box(0,0,7,h,red);
    }
    function leader() {
      const [x,y]=point;
      const xx=ox+(x<W/2?42:w-42), yy=oy+(y<H/2?0:h);
      const corner=yy+(y<yy?-42:42);
      const p=phase(t,0,.47);
      const points=[[x,y],[x+(xx-x)*p,y+(corner-y)*p]];
      if(p===1) points.push([xx,corner+(yy-corner)*phase(t,.47,.6)]);
      stroke(points,9,paper);stroke(points,4,ink);
      disc(x,y,18,paper);disc(x,y,12,red);disc(x,y,4,paper);
    }
    function callout() {
      box(0,0,w,8,red);
      text(s.label,28,57,w-56,36,ink,700,"left",27);
      text(s.detail,28,108,w-56,29,gray,500,"left",23);
    }
    const paint={goal,bars,checklist,quote,speaker,metric,comparison,fraction,step,flow,trend,definition,source,callout}[s.kind];
    function draw(seconds) {
      require(Number.isFinite(seconds),"Tiempo no válido.");
      g.save();
      try {
        g.resetTransform();g.clearRect(0,0,canvas.width,canvas.height);
        if(seconds<=0 || seconds>=s.duration) return;
        t=Math.min(seconds,settled);
        g.scale(scale,scale);
        g.lineJoin="round";g.lineCap="round";
        const exiting=phase(seconds,s.duration-.36,s.duration);
        if(point) {
          const q=t;
          if(exiting>0) t=.6*(1-exiting);
          leader();
          t=q;
        }
        const open=phase(t,point ? .44 : 0,point ? .84 : .43)*(1-exiting);
        if(open<=0) return;
        // Reveal the plate on its nearest edge. The contents retain their final positions.
        g.translate(ox,oy);
        const reverse=point?point[0]>W/2:position.endsWith("right");
        g.beginPath();g.rect(reverse?w*(1-open):0,0,w*open,h);g.clip();
        plate();paint();
        if(open<1) box(reverse?w*(1-open):w*open-7,0,7,h,red);
      } finally {g.restore();}
    }
    // Measure the whole reading pose up front, including any wrapped labels.
    draw(settled);
    const x0=point?Math.min(ox,point[0]-20):ox, y0=point?Math.min(oy,point[1]-20):oy;
    const x1=point?Math.max(ox+w,point[0]+20):ox+w, y1=point?Math.max(oy+h,point[1]+20):oy+h;
    return Object.freeze({draw,duration:s.duration,hold:Object.freeze(hold),
      previewBounds:Object.freeze([x0/W,y0/H,(x1-x0)/W,(y1-y0)/H]),
      bounds:Object.freeze([ox/W,oy/H,w/W,h/H])});
  }
  globalThis.LineWorldInserts=Object.freeze({create,validate,kinds:Object.freeze(Object.keys(layouts))});
})();
