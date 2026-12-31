// The single MotionSpec compiler used by HTML, Studio LIVE and Remotion.
// GSAP owns motion; consumers supply only a cue-relative time in milliseconds.
(function(runtime){
  const mounted=new WeakMap();let serial=0;
  runtime.__timelines=runtime.__timelines||{};
  // SourceGraphic is the browser's already laid-out RGBA, including real
  // glyphs, border paint and alpha. Only the masks are generated. No DOM text
  // copies, screenshot per tick, video sampling, callbacks or second clock.
  const pixelHash=(x,y,seed)=>{let n=(Math.imul(x+11,73856093)^Math.imul(y+7,19349663)^seed)>>>0;
    n=Math.imul(n^(n>>>16),0x7feb352d);return ((n^(n>>>15))>>>0)/4294967295;};
  const clamp=v=>Math.max(0,Math.min(1,v));
  const extendedSpec=spec=>spec.version===3||spec.version===4;
  function checkAtmosphere(a){
    if(!a||(!atlasFamilies.has(a.mode)&&!['snow','signal','dust','embers','off'].includes(a.mode))
       ||!Number.isSafeInteger(a.seed)||a.seed<0||a.seed>2147483647||!Number.isInteger(a.count)||a.count<0||a.count>240
       ||!Number.isFinite(a.wind)||Math.abs(a.wind)>1
       ||![a.color,a.accent].every(c=>typeof c==='string'&&/^#[a-f0-9]{6}$/i.test(c))){
      throw new Error('Invalid atmosphere');
    }
  }
  // Static, straight-alpha stamps. No frame-dependent shader, external image or blur filter.
  function stamp(doc,kind,color){
    const canvas=doc.createElement('canvas');
    canvas.width=canvas.height=96;
    const g=canvas.getContext('2d');
    g.translate(48,48);
    const haze=g.createRadialGradient(0,0,0,0,0,48);
    haze.addColorStop(0,color);haze.addColorStop(.27,color+'79');haze.addColorStop(1,color+'00');
    g.fillStyle=haze;
    if(kind==='mist'||kind==='dust'||kind==='embers')g.fillRect(-48,-48,96,96);
    if(kind==='mist')return canvas;
    g.strokeStyle=color;g.lineWidth=4;g.lineJoin='bevel';g.fillStyle=color;
    if(kind==='star'){
      g.fillStyle=haze;g.fillRect(-48,-48,96,96);g.fillStyle='white';
      g.beginPath();g.moveTo(0,-42);g.lineTo(3,-3);g.lineTo(46,0);g.lineTo(3,3);
      g.lineTo(0,42);g.lineTo(-3,3);g.lineTo(-46,0);g.lineTo(-3,-3);g.fill();
    }else if(kind==='snow'){
      for(let i=0;i<6;i++){
        g.rotate(Math.PI/3);g.beginPath();
        g.moveTo(0,0);g.lineTo(0,-43);g.moveTo(-11,-32);g.lineTo(0,-20);g.lineTo(11,-32);
        g.stroke();
      }
    }else if(kind==='signal'){
      g.beginPath();g.moveTo(-46,7);g.lineTo(-6,-5);g.lineTo(2,3);g.lineTo(44,-8);g.stroke();
    }else if(kind==='shard'){
      g.beginPath();g.moveTo(0,-45);g.lineTo(14,-4);g.lineTo(-4,42);g.lineTo(-12,4);g.fill();
      g.fillStyle='white';g.beginPath();g.moveTo(0,-45);g.lineTo(3,-7);g.lineTo(-4,42);g.fill();
    }else{
      g.beginPath();g.ellipse(0,0,7,kind==='embers'?19:7,0,0,Math.PI*2);g.fill();
    }
    return canvas;
  }
  // Each new family has three cached marks, ordered from atmosphere to detail.
  // Dimensions are in local design pixels; alpha is capped independently of the palette.
  const atlasFamilies=new Map([
    ['ink', [['wash',166,112,.19],['blot',23,20,.67],['brush',59,17,.49]]],
    ['pixel', [['chip',8,8,.56],['drop',16,24,.87],['spark',20,20,.96]]],
    ['voxel', [['chip',8,8,.55],['cube',20,20,.81],['orb',16,16,.95]]],
    ['tide', [['shaft',107,477,.16],['bubble',17,17,.75],['foam',53,23,.6]]],
    ['pop', [['wave',82,72,.42],['tag',23,14,.82],['bolt',27,32,.88]]]
  ]);
  function atlasStamp(doc,kind,color){
    const c=doc.createElement('canvas');
    // Grid stamps are drawn in whole source pixels and scaled by integer factors only.
    const tiles={
      chip:['11','12'],
      drop:['0010','0010','0111','1211','1111','0330'],
      spark:['00100','00100','11211','00100','00100'],
      cube:['22222','21113','21113','21113','13333'],
      orb:['0110','1211','1111','0330']
    };
    const tile=tiles[kind];
    c.width=tile?tile[0].length:96;c.height=tile?tile.length:96;
    const g=c.getContext('2d');
    if(tile){
      const colors=['',color,'#ffffff','#101728'];
      tile.forEach((row,y)=>[...row].forEach((v,x)=>{
        if(v!=='0'){g.fillStyle=colors[v];g.fillRect(x,y,1,1);}
      }));
      return c;
    }
    g.translate(48,48);g.fillStyle=g.strokeStyle=color;
    if(kind==='wash'||kind==='blot'){
      // Overlapping scalloped washes simulate pigment pooling at the margins.
      for(let pass=0;pass<5;pass++){
        g.globalAlpha=kind==='wash'?.17:.42;
        g.beginPath();
        for(let i=0;i<64;i++){
          const r=(32+pixelHash(i,pass,173)*10)*(1-pass*.135),t=i*Math.PI/32;
          g.lineTo(r*Math.cos(t),r*Math.sin(t));
        }
        g.closePath();g.fill();g.stroke();
      }
    }else if(kind==='brush'){
      for(let i=0;i<12;i++){
        g.globalAlpha=.2+.76*pixelHash(i,20,201);
        g.beginPath();g.moveTo(-44+i,32-i*3);
        g.quadraticCurveTo(-8,-30,46-i*3,15-i*3);g.lineWidth=2+i%4;g.stroke();
      }
    }else if(kind==='shaft'){
      const beam=g.createLinearGradient(-48,0,48,0);
      for(const [stop,alpha] of [[0,'00'],[.22,'a8'],[.26,'37'],[.65,'bb'],[.85,'1e'],[1,'00']])
        beam.addColorStop(stop,color+alpha);
      g.fillStyle=beam;g.fillRect(-48,-48,96,96);
      g.globalCompositeOperation='destination-in';
      const fade=g.createLinearGradient(0,-48,0,48);
      fade.addColorStop(0,'transparent');fade.addColorStop(.36,'white');fade.addColorStop(1,'transparent');
      g.fillStyle=fade;g.fillRect(-48,-48,96,96);
    }else if(kind==='bubble'){
      g.lineWidth=4;g.beginPath();g.arc(0,0,40,0,Math.PI*2);g.stroke();
      g.globalAlpha=.19;g.fill();g.globalAlpha=1;g.strokeStyle='white';
      g.lineWidth=8;g.beginPath();g.arc(0,0,31,3.64,4.43);g.stroke();
    }else if(kind==='wave'){
      g.lineWidth=6;
      for(let r=14;r<45;r+=14){g.beginPath();g.arc(0,0,r,-1.12,.83);g.stroke();}
    }else if(kind==='foam'){
      g.lineWidth=5;g.beginPath();g.moveTo(-44,16);g.bezierCurveTo(-16,-28,5,20,44,-14);g.stroke();
      g.beginPath();g.arc(-14,-18,5,0,Math.PI*2);g.fill();
    }else{
      const path=kind==='bolt'?'M9 -45L-32 4L-6 2L-22 45L33 -13L6 -10Z':
        'M-45 12L18 -42L29 -20L-35 32ZM-22 39L36 -14L44 8Z';
      g.fill(new Path2D(path));
    }
    return c;
  }
  function atlasPainter(doc,ctx,a,W,H,end){
    const family=atlasFamilies.get(a.mode),cache=new Map();
    const grid=a.mode==='pixel'||a.mode==='voxel';
    if(grid){ctx.imageSmoothingEnabled=false;ctx.canvas.style.imageRendering='pixelated';}
    const parts=[];
    for(let i=0;i<a.count;i++){
      const random=j=>pixelHash(i,j,a.seed);
      const layer=i<3?0:1+(random(1)>.68?1:0);
      const [kind,w,h,alpha]=family[layer];
      const color=random(2)<.66?a.color:a.accent,key=kind+color;
      if(!cache.has(key))cache.set(key,atlasStamp(doc,kind,color));
      const image=cache.get(key),s=.42+random(3)*.84;
      const unit=Math.max(1,Math.round(w*s/image.width));
      parts.push({image,kind,w:grid?image.width*unit:w*s,h:grid?image.height*unit:h*s,
        alpha,phase:random(4)*Math.PI*2,x:random(5),y:random(6),speed:.65+random(7)*.68,
        sign:random(8)>.5?1:-1,burst:i>2&&i%5===0});
    }
    return ms=>{
      ctx.clearRect(0,0,W,H);
      const t=ms*.001,left=end-t;
      if(t<=0||left<=0)return;
      const gate=clamp(t/.17)*clamp(left/.32),release=left<.44;
      const flight=clamp(release?1-left/.44:(t-.09)/.72);
      for(const p of parts){
        const u=t*p.speed,phase=p.phase,beat=.5+.5*Math.sin(phase+u*3.7);
        let x=p.x*2-1,y=p.y*2-1,angle=p.sign*.42,size=1,opacity=.47+.51*beat;
        if(p.burst){
          const radius=(1-(1-flight)**3)*p.speed;
          x=radius*Math.cos(phase);y=radius*Math.sin(phase)+.27*flight*flight;
          opacity=Math.sin(flight*Math.PI);angle=phase+flight*3;
        }else{
          x+=a.wind*u*.13+.055*Math.sin(u+phase);
          if(a.mode==='ink'){
            const life=(u*.36+p.x)%1;
            size=.28+life*1.42;opacity=Math.sin(life*Math.PI);
            y+=.07*u;angle+=.13*Math.sin(u);
          }else if(a.mode==='tide'){
            const ray=p.kind==='shaft';
            y-=ray?.08*Math.sin(u):u*.32;
            angle=ray?.36+.09*Math.sin(u+phase):.17*Math.cos(u+phase);
            size=.84+beat*.32;
          }else if(a.mode==='pop'){
            const pulse=(u*1.19+p.x)%1;
            angle+=p.sign*(p.kind==='wave'?.2:1.5)*u;
            size=p.kind==='wave'?.35+pulse:pulse<.18?.7+pulse*2:1.06;
            y-=u*.23;opacity=Math.sin(pulse*Math.PI)**.55;
          }else{
            y+=u*(p.kind==='drop'?.45:p.kind==='cube'?.18:-.29);
            opacity=.28+.68*Math.round(beat*3)/3;
          }
          x-=2*Math.floor((x+1)*.5);y-=2*Math.floor((y+1)*.5);
        }
        const edge=clamp((1-Math.max(Math.abs(x),Math.abs(y)))*4);
        const fade=p.alpha*gate*opacity*edge*clamp(.12+Math.hypot(x,y)*1.32);
        if(fade<.01)continue;
        ctx.globalAlpha=fade;
        const px=(x+1)*W/2,py=(y+1)*H/2;
        if(grid){
          ctx.drawImage(p.image,2*Math.round((px-p.w/2)/2),2*Math.round((py-p.h/2)/2),p.w,p.h);
        }else{
          const cs=Math.cos(angle)*size,sn=Math.sin(angle)*size;
          ctx.setTransform(cs,sn,-sn,cs,px,py);
          ctx.drawImage(p.image,-p.w/2,-p.h/2,p.w,p.h);
        }
      }
      ctx.resetTransform();ctx.globalAlpha=1;
    };
  }
  function atmosphereSurface(root,a,duration,clearAt){
    const rig=root.querySelector('.mg-rig'),host=rig||root;
    const doc=root.ownerDocument,canvas=doc.createElement('canvas');
    const W=1600,H=720,signal=a.mode==='signal',snow=a.mode==='snow';
    canvas.width=W;canvas.height=H;canvas.setAttribute('aria-hidden','true');
    canvas.style.cssText='position:absolute;left:50%;top:50%;pointer-events:none;transform:translate(-50%,-50%);z-index:-1;'+
      (rig?'width:133.333%;height:150%':'width:83.333%;height:66.667%');
    const ctx=canvas.getContext('2d'),sprites=new Map();
    if(atlasFamilies.has(a.mode)){
      const paint=atlasPainter(doc,ctx,a,W,H,Math.min(clearAt,duration-.045));
      host.appendChild(canvas);
      return {paint,destroy(){canvas.remove();canvas.width=0;}};
    }
    const sprite=(kind,c,soft)=>{
      const key=kind+c+soft;
      if(!sprites.has(key)){
        const texture=stamp(doc,kind,c);
        if(soft){
          // Single blur at creation, never a per-particle filter at playback.
          const near=doc.createElement('canvas');near.width=near.height=96;
          const g=near.getContext('2d');g.filter='blur(3px)';g.drawImage(texture,0,0);
          sprites.set(key,near);
        }else sprites.set(key,texture);
      }
      return sprites.get(key);
    };
    const particles=[];
    for(let plane=0;plane<3;plane++){
      for(let i=plane;i<a.count;i+=3){
        const rand=j=>pixelHash(i,j,a.seed);
        const burst=i%5===2;
        const kind=i<3?'mist':burst&&!signal?'shard':rand(3)<.42?a.mode:rand(3)<.58?'star':'dust';
        const size=(kind==='mist'?490:kind==='signal'?64:kind==='dust'?14:kind==='star'?26:22)*(.42+rand(1)*.76)*(.68+.42*plane);
        const theta=rand(6)*Math.PI*2;
        particles.push({image:sprite(kind,rand(8)<.68?a.color:a.accent,plane===2&&!signal&&kind!=='mist'),
          width:size,height:kind==='mist'?size*.43:kind==='signal'?size*.25:size,
          x:rand(0)*2-1,y:rand(4)*2-1,dx:Math.cos(theta),dy:Math.sin(theta),
          spin:signal?-.19:(rand(5)-.5)*4,phase:rand(7)*6.28,
          speed:(.56+.4*plane)*(.6+rand(2)*.8),alpha:kind==='mist'?.125:.45+.20*plane,burst});
      }
    }
    const wrap=v=>v-2*Math.floor((v+1)/2);
    const end=Math.min(clearAt,duration-.045);
    function paint(ms){
      ctx.clearRect(0,0,W,H);
      const t=ms*.001,left=end-t;
      if(t<=0||left<=0)return;
      const gate=clamp(t/.19)*clamp(left/.29);
      const release=left<.41;
      const flight=clamp(release?( .41-left)/.41:(t-.11)/.67);
      for(const p of particles){
        let x,y,opacity;
        if(p.burst){
          const r=1-Math.pow(1-flight,3);
          x=p.dx*p.speed*r*.9;y=p.dy*p.speed*r*.89;
          opacity=Math.sin(Math.PI*flight);
        }else{
          const u=t*p.speed;
          x=wrap(p.x+u*(signal?.34:.122)*a.wind+.055*Math.sin(p.phase+u*1.3));
          y=wrap(p.y+u*(signal?-.04:snow?.206:-.168));
          opacity=.70+.30*Math.sin(p.phase+t*(1.7+p.speed));
        }
        const feather=clamp((1-Math.max(Math.abs(x),Math.abs(y)))*5);
        const fade=gate*feather*opacity*p.alpha*clamp(.18+1.4*Math.hypot(x,y));
        if(fade<.01)continue;
        const angle=signal?p.spin:p.spin*(t*.45+1),cs=Math.cos(angle),sn=Math.sin(angle);
        ctx.setTransform(cs,sn,-sn,cs,(x+1)*W/2,(y+1)*H/2);
        ctx.globalAlpha=fade;
        ctx.drawImage(p.image,-p.width/2,-p.height/2,p.width,p.height);
      }
      ctx.resetTransform();ctx.globalAlpha=1;
    }
    host.appendChild(canvas);
    return {paint,destroy(){canvas.remove();canvas.width=0;particles.length=0;sprites.clear();}};
  }
  // Sample the fully loaded font in a fixed design grid, not at playback resolution.
  // A canvas belongs to its real semantic glyph. Line wrapping, stagger and visibility
  // probes therefore act on the same pixels as the master, including backwards seeks.
  function gridGlyph(doc,text,font,palette,block,compact,mass){
    const [ink,light,energy,metal,accent]=palette;
    const em=compact?36:48,depth=mass?(compact?6:10):(compact?3:6);
    const size=em*2,raw=doc.createElement('canvas');
    raw.width=raw.height=size;
    const g=raw.getContext('2d',{willReadFrequently:true});
    g.font=(mass?'900 ':'')+em+'px '+font;
    const metrics=g.measureText(text);
    const width=Math.ceil(metrics.actualBoundingBoxLeft+metrics.actualBoundingBoxRight);
    if(!width||width>size-16)return null;
    g.fillText(text,Math.round((size-metrics.width)/2),
      Math.round((size+metrics.actualBoundingBoxAscent-metrics.actualBoundingBoxDescent)/2)-(mass?4:2));
    const mask=g.getImageData(0,0,size,size).data;
    const hit=i=>mask[4*i+3]>110;
    const points=[];
    for(let y=2;y<size-depth-3;y++)for(let x=2;x<size-3;x++){
      const i=y*size+x;
      // Thicken the lit face by one grid step, retaining the counters of dense Han.
      if(hit(i)||(!mass&&(hit(i-1)||(!compact&&hit(i-size)))))points.push(i);
    }
    if(!points.length)return null;
    g.clearRect(0,0,size,size);
    const face=new Set(points);
    const dot=(i,color,w=1,h=1)=>{
      g.fillStyle=color;g.fillRect(i%size,Math.floor(i/size),w,h);
    };
    const edge=mass?(compact?2:3):(compact?1:2);
    for(const i of points)dot(i-edge*(size+1),ink,2*edge+1,2*edge+depth+1);
    for(const i of points)dot(i,block?energy:metal,1,depth);
    for(const i of points)dot(i,block?metal:energy,1,Math.ceil(depth*.58));
    // The lower face may cast a deep shadow outside the glyph, never into
    // the tight counters between strokes. Cut those back to the dark ink.
    for(const i of points){
      if(face.has(i-size))continue;
      let gap=1;
      while(gap<=depth+1&&!face.has(i-size*gap))gap++;
      if(gap<=depth+1)for(let k=1;k<gap;k++)dot(i-size*k,ink);
    }
    const matrix=[0,8,2,10,12,4,14,6,3,11,1,9,15,7,13,5];
    for(const i of points){
      const x=i%size,y=Math.floor(i/size);
      const bayer=matrix[(x%4)+4*(y%4)]/16;
      const level=(y-em*.5+2)/em;
      let fill;
      if(mass){
        // Broad stone planes. Restrict fine cut marks to short stepped seams.
        const seam=(x+Math.floor(y/4)*2+text.codePointAt(0))%29;
        fill=level>.75?accent:light;
        if(seam===0&&level>.33&&level<.55)fill=metal;
      }else if(block){
        const stone=pixelHash(x>>2,y>>2,23);
        fill=level+stone*.32>bayer*.58+.62?metal:light;
        if((x+2*y)%37<3&&stone>.58)fill=accent;
      }else{
        fill=level<.32?light:level<.49?accent:energy;
        if(Math.abs(level-.47)<.19)fill=bayer>(level-.28)/.38?accent:energy;
        if(level<.33)fill=bayer>level*2.8?light:accent;
      }
      if(!face.has(i+size))fill=metal;
      if(!face.has(i-size))fill=light;
      dot(i,fill);
    }
    // A second precomputed face is copied only along the travelling specular band.
    const sheen=doc.createElement('canvas');
    sheen.width=sheen.height=size;
    const h=sheen.getContext('2d');
    h.drawImage(raw,0,0);
    h.fillStyle=block?accent:light;
    for(const i of points)h.fillRect(i%size,Math.floor(i/size),1,1);
    return {raw,sheen,size};
  }

  function gridTitle(root,duration,schedule,shortCue){
    const scene=root.querySelector('.mg-scene.ax-grid');
    if(!scene||!scene.querySelector('.ax-print'))return null;
    const block=scene.classList.contains('ax-block');
    const mass=block&&scene.classList.contains('ax-mass');
    if(!block&&!scene.classList.contains('ax-grain'))return null;
    const type=scene.querySelector('.mg-type');
    if(!type)return null;
    const words=Array.from(type.querySelectorAll('.mg-main[data-semantic-text="true"] [data-caption-text] .wt-w'));
    if(!words.length||words.length>128)return null;
    const css=getComputedStyle(scene);
    const palette=['ink','light','energy','metal','accent'].map(key=>css.getPropertyValue('--ax-'+key).trim());
    if(!palette.every(color=>/^#[a-f0-9]{6}$/i.test(color)))return null;
    const doc=root.ownerDocument,cache=new Map(),glyphs=[];
    const compact=words.length>12||words[0].parentElement.textContent.includes('\n');
    const font=getComputedStyle(words[0]).fontFamily;
    for(const word of words){
      const text=word.textContent;
      if(!text.trim())continue;
      if(!cache.has(text))cache.set(text,gridGlyph(doc,text,font,palette,block,compact,mass));
      const glyph=cache.get(text);
      if(!glyph)return null;
      const canvas=doc.createElement('canvas');
      canvas.width=canvas.height=glyph.size;
      canvas.setAttribute('aria-hidden','true');
      const height=compact?1.91:block?2.04:2.28;
      canvas.style.cssText='position:absolute;pointer-events:none;image-rendering:pixelated;'+
        'left:50%;top:50%;width:1.94em;height:'+height+'em;margin-left:-.97em;margin-top:-'+height/2+'em';
      const ctx=canvas.getContext('2d');
      ctx.imageSmoothingEnabled=false;
      glyphs.push({word,canvas,ctx,...glyph});
    }
    if(!glyphs.length)return null;
    const restore=[];
    function set(node,key,value){
      const style=node.style,prior=style.getPropertyValue(key),priority=style.getPropertyPriority(key);
      restore.push(()=>prior?style.setProperty(key,prior,priority):style.removeProperty(key));
      style.setProperty(key,value,'important');
    }
    for(const item of type.querySelectorAll('.mg-outline,.ax-echo,.ax-sheen'))set(item,'visibility','hidden');
    for(const {word,canvas} of glyphs){
      set(word,'position','relative');
      set(word,'-webkit-text-fill-color','transparent');
      set(word,'-webkit-text-stroke-width','0px');
      set(word,'text-shadow','none');
      set(word,'background-image','none');
      word.appendChild(canvas);
    }
    const entrance=schedule.find(r=>r.phase==='build'&&r.selector==='.mg-main .wt-w');
    const exit=schedule.find(r=>r.phase==='resolve'&&r.selector==='.mg-main .wt-w');
    const start=entrance?.start_ms||0,settled=entrance?.end_ms||Math.min(650,duration*240);
    const leave=exit?.start_ms??duration*880,finished=exit?.end_ms??duration*1000;
    let last=-1;
    function paint(ms){
      const frame=Math.floor(ms*.024);
      if(last===frame)return;
      last=frame;
      const t=frame*1000/24;
      const assemble=shortCue||mass?1:clamp((t-start)/Math.max(1,settled-start));
      const dissolve=shortCue?0:clamp((t-leave)/Math.max(1,finished-leave));
      for(let k=0;k<glyphs.length;k++){
        const {ctx,raw,sheen,size}=glyphs[k];
        ctx.clearRect(0,0,size,size);
        if(!assemble||dissolve>=1)continue;
        if(assemble<1||dissolve>0){
          const step=size/8;
          for(let y=1;y<7;y++)for(let x=1;x<7;x++){
            const delay=pixelHash(x,y,k)*.45;
            const d=dissolve?clamp((dissolve-delay)*2):clamp((1-assemble-delay)*2);
            if(d>=1)continue;
            const dx=Math.round((x-3.5)*d*step);
            const dy=Math.round((y-3.5+(block?1:-1))*d*step);
            ctx.drawImage(raw,x*step,y*step,step,step,x*step+dx,y*step+dy,step,step);
          }
        }else{
          ctx.drawImage(raw,0,0);
          const glint=(Math.floor(frame/2)+36-Math.floor(k*15/glyphs.length))%36;
          if(!mass&&glint<12){
            const y=Math.floor(size*(.2+.047*glint));
            ctx.drawImage(sheen,0,y,size,3,0,y,size,3);
          }
        }
      }
    }
    if(shortCue)paint(0);
    return {paint,destroy(){
      for(const {canvas} of glyphs)canvas.remove();
      for(const undo of restore)undo();
      glyphs.length=0;
    }};
  }
  function pixelSurface(root,target,entries,scale){
    const owner=target,originalChildren=Array.from(owner.children);let layer=null,children=[];
    if(!(target instanceof HTMLElement)||!target.offsetWidth||!target.offsetHeight)throw new Error('pixels requires a visible HTML surface with layout dimensions');
    if(entries[0].pixels.surface==='panel'){
      // One temporary paint layer around the existing non-text children.
      // Original glyph DOM stays above it; no text or artwork is copied.
      children=Array.from(owner.children).filter(n=>!n.matches('[data-semantic-text="true"]'));
      layer=document.createElement('div');layer.dataset.pixelPaintLayer='panel';
      layer.style.cssText='position:absolute;inset:0;pointer-events:none';
      owner.insertBefore(layer,owner.firstChild);for(const child of children)layer.appendChild(child);
      target=layer;
    }
    if(!(target instanceof HTMLElement))throw new Error('pixels requires an HTML surface with layout dimensions');
    const width=target.offsetWidth,height=target.offsetHeight;
    if(!width||!height)throw new Error('pixels target has no visible layout size');
    const ns='http://www.w3.org/2000/svg',id=`wt-pixel-${++serial}`,pad=Math.ceil(80*scale);
    const node=(name,attrs,parent)=>{const e=document.createElementNS(ns,name);
      for(const [k,v] of Object.entries(attrs||{}))e.setAttribute(k,String(v));if(parent)parent.appendChild(e);return e;};
    const svg=node('svg',{'aria-hidden':'true',width:0,height:0},root);
    svg.style.cssText='position:absolute;width:0;height:0;pointer-events:none';
    const filter=node('filter',{id,filterUnits:'userSpaceOnUse',primitiveUnits:'userSpaceOnUse',
      x:-pad,y:-pad,width:width+2*pad,height:height+2*pad,'color-interpolation-filters':'sRGB'},svg);
    const original=target.style.filter,originalClip=target.style.clipPath;let current=null,groups=[];
    const settled=()=>{target.style.filter=original;target.style.clipPath=entries[0].pixels.clipToBounds?'inset(0% 0% 0% 0%)':originalClip;target.style.visibility='';};
    function prepare(parameters){
      filter.replaceChildren();groups=[];
      const factor={draft:1.75,standard:1.25,full:1}[parameters.quality||'full'];
      const layered=parameters.surface&&parameters.surface!=='whole';
      const cell=Math.max(2,Math.round(parameters.blockSize*scale*factor*(parameters.mode==='mineral'&&!layered?2:1)));
      const edge=parameters.clipToBounds?0:Math.ceil(6*scale),cols=Math.ceil((width+2*edge)/cell),rows=Math.ceil((height+2*edge)/cell),buckets=new Map();
      function addCell(index,px,py,w,h){
        const bucket=buckets.get(index)||{rects:[],x:0,y:0,n:0,r:pixelHash(index,71,parameters.seed)};
        bucket.rects.push(`<rect x="${px+edge}" y="${py+edge}" width="${w}" height="${h}"/>`);
        bucket.x+=px+w/2;bucket.y+=py+h/2;bucket.n++;buckets.set(index,bucket);
      }
      for(let y=0;y<rows;y++)for(let x=0;x<cols;x++){
        const r=pixelHash(x,y,parameters.seed),sx=Math.min(5,Math.floor(x/cols*6)),sy=Math.min(1,Math.floor(y/rows*2));
        const index=parameters.mode==='mineral'&&!layered?y*cols+x:layered?Math.min(4,Math.floor(x/cols*5))*4+Math.floor(r*4):(sy*6+sx)*3+Math.floor(r*3);
        const px=x*cell-edge,py=y*cell-edge,w=Math.min(cell,width+edge-px),h=Math.min(cell,height+edge-py);
        if(layered&&r<.42&&cell>=4){
          const half=cell/2,lane=Math.floor(index/4)*4;
          for(let yy=0;yy<h;yy+=half)for(let xx=0;xx<w;xx+=half){
            const rank=Math.floor(pixelHash(x*2+xx/half,y*2+yy/half,parameters.seed)*4);
            addCell(lane+rank,px+xx,py+yy,Math.min(half,w-xx),Math.min(half,h-yy));
          }
        }else addCell(index,px,py,w,h);
      }
      let i=0;
      for(const bucket of buckets.values()){
        const prefix='p'+i++,x=bucket.x/bucket.n,y=bucket.y/bucket.n;
        const mask=`<svg xmlns="${ns}" width="${width+2*edge}" height="${height+2*edge}"><g fill="white" shape-rendering="crispEdges">${bucket.rects.join('')}</g></svg>`;
        node('feImage',{href:'data:image/svg+xml,'+encodeURIComponent(mask),x:-edge,y:-edge,
          width:width+2*edge,height:height+2*edge,preserveAspectRatio:'none',result:prefix+'mask'},filter);
        node('feComposite',{in:'SourceGraphic',in2:prefix+'mask',operator:'in',result:prefix+'cut'},filter);
        const offset=node('feOffset',{in:prefix+'cut',dx:0,dy:0,result:prefix+'moved'},filter);
        const tint=node('feColorMatrix',{in:prefix+'moved',type:'matrix',result:prefix+'paint'},filter);
        groups.push({...bucket,x,y,offset,tint,result:prefix+'paint',cell});
      }
      const merge=node('feMerge',{},filter);for(const g of groups)node('feMergeNode',{in:g.result},merge);
      current=parameters;
    }
    const paint=(time)=>{
      const active=entries.find(e=>time<e.start_ms||time<=e.end_ms);
      if(!active){settled();target.style.visibility=entries.at(-1).phase==='build'?'':'hidden';return;}
      const build=active.phase==='build',parameters=active.pixels;
      // Between entrance and exit, exact original artwork and live details.
      if(!build&&time<active.start_ms){settled();return;}
      const p=clamp((time-active.start_ms)/Math.max(.001,active.end_ms-active.start_ms));
      if(build&&p>=1){settled();return;}
      if(p===0&&build||p===1&&!build){target.style.filter=original;target.style.visibility='hidden';return;}
      if(current!==parameters)prepare(parameters);
      target.style.visibility='';target.style.clipPath=originalClip;target.style.filter=`url(#${id})`;
      const strength=parameters.intensity*(active.short_cue_settled?.5:1),quant=Math.max(1,Math.round(2*scale));
      for(const g of groups){
        const anchorX=g.x<width/2?0:width,anchorY=height*.5;
        const distance=Math.hypot((g.x-anchorX)/width,(g.y-anchorY)/Math.max(height,1));
        const rank=parameters.mode==='sigil'?clamp(distance*.7+g.r*.3):parameters.mode==='mineral'?clamp(g.y/height*.45+g.r*.55):g.r;
        const delay=rank*(build?.48:.38),q=clamp((p-delay)/(1-delay));
        let dx=0,dy=0,alpha=1,tint=0,color=[1,.68,.25];
        if(parameters.surface&&parameters.surface!=='whole'){
          const role=parameters.surface,brief=active.cue_tier==='short';
          const edgeRank=clamp(Math.min(g.x,width-g.x)/Math.max(width*.3,1)*.45+Math.min(g.y,height-g.y)/Math.max(height*.5,1)*.3+g.r*.25);
          const rank=build?g.r:edgeRank;
          const local=clamp((p-rank*(build?.32:.30))/(1-rank*(build?.32:.30)));
          const rem=(1-local)**3;
          const travel=(role==='text'?6:role==='ornament'?8:14)*scale*(brief?.18:1);
          if(build){
            alpha=local>0?1:0;
            dx=(g.r-.5)*travel*rem;
            dy=travel*(parameters.mode==='mineral'?-1:1)*rem;
            if(parameters.mode==='sigil')dx=(anchorX-g.x)*.12*rem*(brief?.1:1);
          }else{
            // Support is lost at different edges before each source fragment
            // drifts away. No blanket opacity fade or reverse build path.
            const released=local<.14?0:(local-.14)/.86;
            dx=(g.r-.42)*travel*2*released;
            dy=-(travel*.8*released+travel*2*released*released);
            if(parameters.mode==='mineral')dy=travel*(released+3*released*released);
            if(parameters.mode==='sigil')dx=(anchorX-g.x)*released*released*.6;
            alpha=local<.6?1:clamp((1-local)/.4);
            tint=brief?0:Math.min(.28,released*.28);
          }
        }else if(parameters.mode==='alchemy'){
          if(build){const rem=(1-q)**2;dx=(g.r-.5)*16*scale*rem;dy=12*scale*rem;alpha=q>0?1:0;tint=q<.18?.35:0;}
          else{dx=(12+g.r*18)*scale*q*(parameters.direction||1);dy=-(14*q+26*q*q)*scale;alpha=q<.82?1:clamp((1-q)/.18);tint=q>0?(q<.3?.35:q<.65?.72:1):0;color=q<.65?[1,.71,.27]:[.76,.32,.12];}
        }else if(parameters.mode==='mineral'){
          if(build){const rem=(1-q)**2;dx=(g.r-.5)*36*scale*rem;dy=-32*scale*rem+Math.sin(q*Math.PI*2)*2*scale*(1-q);alpha=q>0?1:0;}
          else{dx=(g.r-.35)*26*scale*q;dy=(10*q+56*q*q)*scale;alpha=q<.72?1:clamp((1-q)/.28);}
        }else{
          const travel=build?(1-q)**2:q*q;
          dx=(anchorX-g.x)*travel*.72;dy=(anchorY-g.y)*travel*.72;
          alpha=build?(q>0?1:0):(q<.8?1:clamp((1-q)/.2));
          tint=(build?1-q:q)*.65;color=[.72,.81,.45];
        }
        dx=Math.round(dx*strength/quant)*quant;dy=Math.round(dy*strength/quant)*quant;
        g.offset.setAttribute('dx',dx);g.offset.setAttribute('dy',dy);
        const keep=1-tint;
        g.tint.setAttribute('values',`${keep} 0 0 0 ${color[0]*tint} 0 ${keep} 0 0 ${color[1]*tint} 0 0 ${keep} 0 ${color[2]*tint} 0 0 0 ${alpha} 0`);
      }
    };
    return {paint,destroy:()=>{target.style.filter=original;target.style.clipPath=originalClip;target.style.visibility='';svg.remove();
      if(layer){for(const child of originalChildren)owner.appendChild(child);layer.remove();}}};
  }
  // Seeded C2-continuous value noise, sampled from absolute cue time. No
  // random state, callbacks, ticker or wall clock is involved in the result.
  const smooth=t=>t*t*t*(t*(t*6-15)+10);
  const noise=(time,seed)=>{
    const hash=cell=>{let n=(cell^(seed>>>0))>>>0;n=Math.imul(n^(n>>>16),0x7feb352d);
      n=Math.imul(n^(n>>>15),0x846ca68b);return ((n^(n>>>16))>>>0)/4294967295*2-1;};
    const cell=Math.floor(time),mix=smooth(time-cell);
    return hash(cell)*(1-mix)+hash(cell+1)*mix;
  };
  runtime.__2byteSampleWiggle=function(cueTimeMs,startMs,endMs,parameters,scale=1){
    // Match the schedule's integer-microsecond domain. GSAP rounds its driver
    // property whereas seconds * 1000 can retain a ~1e-13 ms residue. Without
    // canonicalization a backwards seek before a delayed burst can write a
    // ~1e-42 transform; Chromium then composites SVG filters differently from
    // exact identity even though the geometry is visually indistinguishable.
    const cueTick=Math.floor(cueTimeMs*1000+.5),startTick=Math.floor(startMs*1000+.5),endTick=Math.floor(endMs*1000+.5);
    const elapsed=(cueTick-startTick)/1000,remaining=(endTick-cueTick)/1000;
    if(elapsed<=0||remaining<=0||!parameters.intensity)return {x:0,y:0,rotation:0};
    const envelope=smooth(parameters.fadeInMs?Math.min(1,elapsed/parameters.fadeInMs):1)*
      smooth(parameters.fadeOutMs?Math.min(1,remaining/parameters.fadeOutMs):1)*parameters.intensity;
    const time=cueTick/1000000*parameters.frequency,seed=parameters.seed;
    return {x:noise(time,seed^0x68bc21eb)*parameters.amplitudeX*scale*envelope,
      y:noise(time,seed^0x02e5be93)*parameters.amplitudeY*scale*envelope,
      rotation:noise(time,seed^0x967a889b)*parameters.rotation*envelope};
  };
  // At or below this length a caption stands still in its reading pose.
  const settledBelow=spec=>spec.timingProfile==='readable-pixel'?260:spec.timingProfile==='natural'?200:spec.version>=2?700:100;
  // Canonical integer microseconds; see motion_ownership.py. Adjacent phase
  // endpoints are shared integers, never independently accumulated floats.
  runtime.__2byteMotionSchedule=function(spec,durationMs){
    const readable=spec.timingProfile==='readable-pixel',natural=spec.timingProfile==='natural';
    const extended=extendedSpec(spec);
    if(spec.version===4)checkAtmosphere(spec.atmosphere);
    if(extended && (spec.tracks.length>128 || spec.tracks.filter(t=>t.phase==='breathe').length>24
        || !(spec.buildMs>=0 && spec.buildMs<=1600 && spec.resolveMs>=0 && spec.resolveMs<=1000))){
      throw new Error('MotionSpec v3 timing or track budget exceeded');
    }
    const short=durationMs<=settledBelow(spec),ticks=ms=>Math.floor(ms*1000+.5);
    const duration=ticks(Math.max(50,short?1000:durationMs));
    let build=Math.min(ticks(spec.buildMs),Math.floor(duration*(extended ? .27 : .20)+.5));
    let resolve=Math.min(ticks(spec.resolveMs),Math.floor(duration*(extended ? .18 : .15)+.5));
    if(spec.version===4&&!short&&durationMs<1800){build=Math.min(build,ticks(300));resolve=Math.min(resolve,ticks(175));}
    else if(spec.version>=2&&!short&&durationMs<1600){build=Math.min(build,ticks(160));resolve=Math.min(resolve,ticks(100));}
    const boundaries={build:[0,build],breathe:[build,duration-resolve],resolve:[duration-resolve,duration]};
    if(spec.version>=2&&!short){
      const clear=Math.min(ticks(45),Math.floor(resolve*.45+.5));
      boundaries.resolve=[duration-resolve,duration-clear];
    }
    const tier=durationMs>3000?'full':durationMs>=1800?'compact':'short';
    if(readable){
      build=ticks(Math.min(spec.buildMs,tier==='full'?620:tier==='compact'?320:110,durationMs*.3));
      resolve=ticks(Math.min(spec.resolveMs,tier==='full'?500:tier==='compact'?280:110,durationMs*.25));
      const clear=Math.min(ticks(45),Math.floor(resolve*.45+.5));
      boundaries.build=[0,build];boundaries.breathe=[build,duration-resolve];boundaries.resolve=[duration-resolve,duration-clear];
    }
    if(natural){
      // The author's own times, held to a share of the caption; see motion_ownership.py.
      build=Math.min(ticks(spec.buildMs),Math.floor(duration*.36+.5));
      resolve=Math.min(ticks(spec.resolveMs),Math.floor(duration*.26+.5));
      const clear=Math.min(ticks(45),Math.floor(resolve*.2+.5));
      boundaries.build=[0,build];boundaries.breathe=[build,duration-resolve];boundaries.resolve=[duration-resolve,duration-clear];
    }
    return spec.tracks.map((track,index)=>{
      const [begin,finish]=boundaries[track.phase],span=finish-begin;
      const start=begin+Math.floor(track.start*span+.5);let end=begin+Math.floor(track.end*span+.5);
      const requested=track.repeat??0,yoyo=track.yoyo??false;
      if(!Number.isInteger(requested)||requested<0||requested>24||typeof yoyo!=='boolean'||(requested&&track.phase!=='breathe'))throw new Error('MotionSpec requires bounded material repetition');
      const cycle=track.durationMs;
      if(cycle!==undefined&&(!Number.isFinite(cycle)||cycle<120||cycle>30000||track.phase!=='breathe'))throw new Error('MotionSpec durationMs requires a bounded reading cadence');
      if(track.sustain!==undefined&&(typeof track.sustain!=='boolean'||spec.version<2||track.phase!=='breathe'||cycle===undefined||requested))throw new Error('MotionSpec sustain requires v2 reading cadence without repeat');
      if(cycle!==undefined&&!track.sustain)end=Math.min(end,start+ticks(cycle)*(requested+1));
      return {track_index:index,selector:track.selector,phase:track.phase,start_tick:start,end_tick:end,
        start_ms:start/1000,end_ms:end/1000,repeat:track.sustain?Math.max(0,Math.ceil((end-start)/ticks(cycle))-1):cycle!==undefined?requested:Math.min(requested,Math.max(0,Math.floor((end-start)/120000)-1)),
        ...(cycle!==undefined?{cycle_ms:cycle}:{}),
        ...(track.sustain?{sustain:true}:{}),
        ...(track.minCueMs!==undefined?{min_cue_ms:track.minCueMs,omitted_for_duration:durationMs<track.minCueMs}:{}),
        ...(track.wiggle?{procedural:'wiggle'}:{}),
        ...(readable?{cue_tier:tier}:{}),
        requested_repeat:requested,yoyo,properties:Object.keys(track.to),source:'authored',short_cue_settled:short};
    });
  };
  runtime.__2bytePreflightMotion=function(root,spec,durationMs){
    const rows=runtime.__2byteMotionSchedule(spec,durationMs),nodes=Array.from(root.querySelectorAll('*'));
    const ownership=new Map(),issues=[],prepared=[];
    let bindings=0,properties=0;
    for(const row of rows){
      const targets=Array.from(root.querySelectorAll(row.selector));
      const track=spec.tracks[row.track_index];
      if(!targets.length&&spec.version>=2&&track.optional)continue;
      if(extendedSpec(spec)){
        bindings+=targets.length;
        properties+=targets.length*row.properties.length;
        if(bindings>2048||properties>4096)throw new Error('MotionSpec v3 expanded target budget exceeded');
      }
      prepared.push({...row,targets});
      if(!targets.length){issues.push({category:'motion_target',path:`motionSpec.tracks[${row.track_index}].selector`,
        track_indices:[row.track_index],selector:row.selector,actual:'selector匹配0个实际节点',duration_ms:durationMs});continue;}
      if(row.end_tick===row.start_tick)continue;
      for(const element of targets){
        const properties=ownership.get(element)||new Map();ownership.set(element,properties);
        for(const property of row.properties){
          const intervals=properties.get(property)||[];
          for(const prior of intervals)if(row.start_tick<prior.end_tick&&row.end_tick>prior.start_tick)
            issues.push({category:'motion_conflict',path:`motionSpec.tracks[${row.track_index}]`,
              track_indices:[prior.track_index,row.track_index],node:{index:nodes.indexOf(element),tag:element.tagName.toLowerCase(),classes:Array.from(element.classList).sort()},
              property,intervals:[prior,row],duration_ms:durationMs,
              actual:`节点${nodes.indexOf(element)}的${property}由tracks[${prior.track_index}]和tracks[${row.track_index}]在重叠时间写入`});
          intervals.push(row);properties.set(property,intervals);
        }
      }
    }
    if(issues.length){const error=new Error('MotionSpec preflight: '+issues.map(i=>`${i.path}: ${i.actual}`).join('; '));
      error.name='MotionOwnershipError';error.issues=issues;throw error;}
    return prepared;
  };
  runtime.__2byteUnmountMotion=function(root){
    const old=mounted.get(root);if(!old)return;
    old.context.revert();for(const surface of old.pixelSurfaces||[])surface.destroy();if(old.templateCleanup)old.templateCleanup();delete runtime.__timelines[old.id];mounted.delete(root);
  };
  runtime.__2byteMountMotion=function(root,spec,durationMs,compositionId){
    if(!root||!spec)return false;
    const signature=JSON.stringify([spec,durationMs,root.clientWidth,root.clientHeight]);
    const prior=mounted.get(root);
    if(prior&&prior.signature===signature&&prior.first===root.firstElementChild)return prior.timeline;
    runtime.__2byteUnmountMotion(root);
    if(!runtime.gsap)throw new Error('GSAP runtime is missing');
    // Validate before creating a timeline, including short-cue settled poses.
    const schedule=runtime.__2bytePreflightMotion(root,spec,durationMs);
    const duration=Math.max(.001,durationMs/1000);
    const shortCue=durationMs<=settledBelow(spec);
    const exits=schedule.filter(row=>row.phase==='resolve'&&!row.omitted_for_duration).map(row=>row.end_ms/1000);
    let clearAt=spec.version>=2&&!shortCue&&exits.length?Math.max(...exits):duration;
    const scale=(root.closest('.wt-scope')?.clientHeight||1080)/1080;
    // Legacy step-authored scenes already sampled time. For a spatially
    // quantized impact keep GSAP's eased trajectory and round only its output.
    const snapMass=spec.version===4&&!spec.template&&root.querySelector('.ax-block.ax-mass')&&
      spec.tracks.some(t=>t.phase==='build'&&t.selector==='.ax-actor'&&!t.ease.startsWith('steps(')&&
        ['x','y'].some(axis=>axis in t.to&&t.to[axis]!==t.from[axis]));
    const snap=value=>Math.round(value/(2*scale))*2*scale;
    const snapPose=pose=>{
      if(snapMass)for(const axis of ['x','y'])if(axis in pose)pose[axis]=snap(pose[axis]);
      return pose;
    };
    const snapPx=value=>snap(parseFloat(value))+'px';
    const id=compositionId||root.dataset.compositionId||`2byte-cue-${++serial}`;
    if(!compositionId)root.dataset.compositionId=id;
    root.dataset.duration=String(duration);
    const initial=new Map();const prepared=[];const animationMap=[];const pixelSurfaces=[];let timeline,templateCleanup=null;
    if(!shortCue){
      const pixelTargets=new Map();
      for(const row of schedule){
        const pixels=spec.tracks[row.track_index].pixels;if(!pixels)continue;
        for(const target of row.targets){const entries=pixelTargets.get(target)||[];entries.push({...row,pixels});pixelTargets.set(target,entries);}
      }
      // Charge the worst grid for each surface before allocating any SVG masks.
      if(extendedSpec(spec)){
        let cells=0,groups=0;
        for(const [target,entries] of pixelTargets){
          let maxCells=0,maxGroups=0;
          for(const {pixels} of entries){
            const layered=pixels.surface&&pixels.surface!=='whole';
            const mineral=pixels.mode==='mineral'&&!layered;
            const edge=pixels.clipToBounds?0:Math.ceil(6*scale);
            const size=Math.max(2,Math.round(pixels.blockSize*scale*(mineral?2:1)));
            const count=Math.ceil((target.offsetWidth+edge*2)/size)*Math.ceil((target.offsetHeight+edge*2)/size);
            maxCells=Math.max(maxCells,count*(layered?4:1));
            maxGroups=Math.max(maxGroups,mineral?count:layered?20:36);
          }
          cells+=maxCells;groups+=maxGroups;
          if(cells>65536||groups>512)throw new Error('MotionSpec v3 pixel surface budget exceeded');
        }
      }
      try {
        if(spec.version===4&&spec.atmosphere?.count&&spec.atmosphere.mode!=='off'&&!spec.template)
          pixelSurfaces.push(atmosphereSurface(root,spec.atmosphere,duration,clearAt));
        for(const [target,entries] of pixelTargets)pixelSurfaces.push(pixelSurface(root,target,entries.sort((a,b)=>a.start_ms-b.start_ms),scale));
      } catch(error) {
        for(const surface of pixelSurfaces)surface.destroy();
        throw error;
      }
    }
    const context=runtime.gsap.context(()=>{},root);
    try{context.add(()=>{
      timeline=runtime.gsap.timeline({paused:true});
      timeline.set(root,{opacity:1},0);
      if(spec.version===4&&!spec.template){
        const title=gridTitle(root,duration,schedule,shortCue);
        if(title)pixelSurfaces.push(title);
      }
      if(spec.template){
        // An application-owned motion template (webThemeTemplates.js). The AI
        // only chose it and its bounded parameters; every frame is still a
        // property on this one paused timeline, seeked by cue time.
        const build=runtime.__2byteTemplates&&runtime.__2byteTemplates[spec.template.id];
        if(!build)throw new Error('Unknown caption template: '+spec.template.id);
        const out=build({root,gsap:runtime.gsap,timeline,params:spec.template.params||{},
          durationMs,duration,scale,shortCue,id})||{};
        for(const row of out.animationMap||[])animationMap.push({source:'template',template:spec.template.id,...row});
        templateCleanup=typeof out.cleanup==='function'?out.cleanup:null;
        if(Number.isFinite(out.clearAt))clearAt=Math.min(duration,Math.max(0,out.clearAt));
        timeline.set(root,{opacity:0},clearAt);
        return;
      }
      if(shortCue){
        // Below a few display frames, preserve the author's settled reading
        // pose for the entire cue. Never extend it or borrow the previous cue.
        const poses=new Map();
        const tracks=extendedSpec(spec)?[...spec.tracks].sort((a,b)=>a.start-b.start):spec.tracks;
        for(const phase of ['build','breathe','resolve'])for(const track of tracks){
          if(track.phase!==phase)continue;
          const targets=Array.from(root.querySelectorAll(track.selector));
          if(!targets.length&&spec.version>=2&&track.optional)continue;
          if(!targets.length)throw new Error(`MotionSpec selector has no target: ${track.selector}`);
          for(const target of targets){
            const pose=poses.get(target)||{};
            if(track.pixels?.clipToBounds)pose.clipPath='inset(0% 0% 0% 0%)';
            for(const [property,value] of Object.entries(phase==='build'?track.to:track.from)){
              if(phase==='build'||!(property in pose))pose[property]=
                property==='letterSpacing'?`${value*scale}px`:
                ['x','y','backgroundPositionX','backgroundPositionY'].includes(property)?value*scale:value;
            }
            poses.set(target,pose);
          }
        }
        for(const [target,pose] of poses)timeline.set(target,{...snapPose(pose),...(spec.version>=2?{force3D:false}:{})},0);
        timeline.set(root,{opacity:0},duration);
        return;
      }
      for(const row of schedule){
        const track=spec.tracks[row.track_index],targets=row.targets;
        if(track.pixels){
          const explicit=root.querySelector('[data-semantic-text="true"]');
          const textNodes=Array.from(root.querySelectorAll('[data-caption-text]')).filter(n=>
            !n.closest('[aria-hidden="true"]')&&(!explicit||n.closest('[data-semantic-text="true"]')));
          animationMap.push({...row,start:row.start_ms/1000,end:row.end_ms/1000,targets:targets.length,
            affects_text:targets.some(e=>textNodes.some(n=>e.contains(n)||n.contains(e))),procedural:'source_pixels',mode:track.pixels.mode});continue;
        }
        const start=row.start_tick/1000000,end=row.end_tick/1000000;
        const from={...track.from},to={...track.to};
        for(const state of [from,to]){
          for(const p of ['x','y','backgroundPositionX','backgroundPositionY'])if(p in state)state[p]*=scale;
          if('letterSpacing' in state)state.letterSpacing=`${state.letterSpacing*scale}px`;
        }
        const {repeat,yoyo}=row;
        for(const element of targets){
          for(const property of Object.keys(to)){
            const first=initial.get(element)||new Map();initial.set(element,first);
            if(!first.has(property)||start<first.get(property).start)first.set(property,{start,
              value:snapMass&&(property==='x'||property==='y')?snap(from[property]):from[property]});
          }
        }
        const stagger=spec.version>=2?track.stagger:null;
        if(row.omitted_for_duration){
          prepared.push({targets,settled:track.phase==='build'?to:from});
        }else if(stagger&&targets.length>1){
          const groups=Math.ceil(targets.length/stagger.groupSize);
          const ranks=Array.from({length:groups},(_,i)=>i);
          if(stagger.order==='reverse')ranks.reverse();
          if(stagger.order==='center')ranks.sort((a,b)=>Math.abs(a-(groups-1)/2)-Math.abs(b-(groups-1)/2)||a-b);
          // Total offset is capped, regardless of actual text length. No audio timestamps are inferred.
          const rankOf=[];
          ranks.forEach((group,rank)=>{rankOf[group]=rank;});
          const window=Math.min(stagger.amountMs/1000,(end-start)*.4);
          targets.forEach((target,index)=>{
            const rank=rankOf[Math.floor(index/stagger.groupSize)];
            const offset=groups>1?window*rank/(groups-1):0;
            prepared.push({targets:[target],from,to,start:start+offset,end:end-window+offset,ease:track.ease,repeat,yoyo});
          });
        }else prepared.push({targets,from,to,start,end,ease:track.ease,repeat,yoyo,cycleMs:row.cycle_ms,
          wiggle:track.wiggle});
        const explicit=root.querySelector('[data-semantic-text="true"]');
        const textNodes=Array.from(root.querySelectorAll('[data-caption-text]')).filter(n=>
          !n.closest('[aria-hidden="true"]')&&(!explicit||n.closest('[data-semantic-text="true"]')));
        const affectsText=targets.some(e=>textNodes.some(n=>e.contains(n)||n.contains(e)));
        animationMap.push({...row,start,end,targets:targets.length,affects_text:affectsText});
      }
      // A delayed entrance must already be in its FROM pose before it starts.
      // Otherwise GSAP restores the static hero on a backwards seek, then
      // jumps to the entry pose at the delayed start.
      for(const [element,properties] of initial)timeline.set(element,{...Object.fromEntries(
        Array.from(properties,([property,value])=>[property,value.value])),...(spec.version>=2?{force3D:false}:{})},0);
      for(const item of prepared){
        const grid=snapMass&&item.to?{modifiers:Object.fromEntries(
          ['x','y'].filter(axis=>axis in item.to).map(axis=>[axis,snapPx]))}:{};
        if(item.settled){
          // Omit secondary events instead of accelerating a long performance.
          // The author supplies a reading pose through build.to / other.from.
          timeline.set(item.targets,{...snapPose(item.settled),force3D:false},0);
        }
        else if(item.wiggle){
          const setters=item.targets.map(target=>({x:runtime.gsap.quickSetter(target,'x','px'),
            y:runtime.gsap.quickSetter(target,'y','px'),rotation:runtime.gsap.quickSetter(target,'rotation','deg')}));
          let cueMs=item.start*1000;
          const driver={};Object.defineProperty(driver,'cueMs',{get:()=>cueMs,set:value=>{
            cueMs=value;const pose=runtime.__2byteSampleWiggle(value,item.start*1000,item.end*1000,item.wiggle,scale);
            for(const setter of setters){setter.x(pose.x);setter.y(pose.y);setter.rotation(pose.rotation);}
          }});
          // GSAP writes properties even for seek(t,true), which suppresses
          // event callbacks. The existing timeline owns this driver and its
          // teardown, including when HyperFrames seeks __timelines directly.
          timeline.fromTo(driver,{cueMs:item.start*1000},{cueMs:item.end*1000,
            duration:item.end-item.start,ease:'none',immediateRender:false},item.start);
        }
        else if(item.start===item.end)timeline.set(item.targets,{...snapPose(item.to),...(spec.version>=2?{force3D:false}:{})},item.start);
        else if(item.cycleMs!==undefined){
          // A paused child retains real-time speed. The parent seeks only the
          // available prefix, so short cues omit later events instead of
          // accelerating an entire repeated material motion into the hold.
          const material=runtime.gsap.timeline({paused:true}).fromTo(item.targets,item.from,{...item.to,...grid,...(spec.version>=2?{force3D:false}:{}),
            duration:item.cycleMs/1000,repeat:item.repeat,yoyo:item.yoyo,ease:item.ease,immediateRender:false});
          // time() is one cycle only. A sustained yoyo must seek the full
          // repeated child, otherwise every cycle plays forward.
          const clock=extendedSpec(spec)?'totalTime':'time';
          timeline.fromTo(material,{[clock]:0},{[clock]:item.end-item.start,duration:item.end-item.start,
            ease:'none',immediateRender:false},item.start);
        }
        else timeline.fromTo(item.targets,{...item.from},{...item.to,...grid,...(spec.version>=2?{force3D:false}:{}),
          duration:(item.end-item.start)/(item.repeat+1),repeat:item.repeat,yoyo:item.yoyo,
          ease:item.ease,immediateRender:false},item.start);
      }
      timeline.set(root,{opacity:0},clearAt);
      if(pixelSurfaces.length){
        let cueMs=0;const driver={};Object.defineProperty(driver,'cueMs',{get:()=>cueMs,set:value=>{
          cueMs=value;for(const surface of pixelSurfaces)surface.paint(value);
        }});
        timeline.fromTo(driver,{cueMs:0},{cueMs:duration*1000,duration,ease:'none',immediateRender:false},0);
      }
    });}catch(error){context.revert();for(const surface of pixelSurfaces)surface.destroy();if(templateCleanup)templateCleanup();throw error;}
    // Rewind through the canonical initial pose. A backwards seek from a
    // partially transformed clip can otherwise retain Chromium's rasterized
    // clip edge even though computed transforms report the correct values.
    // Wrap the registered timeline as well, so direct consumers share this.
    const rawSeek=timeline.seek.bind(timeline);
    timeline.seek=function(position,suppressEvents){
      if(typeof position==='number'&&position>=0&&position<timeline.time()){
        rawSeek(0,true);
        const display=root.style.display;root.style.display='none';void root.offsetHeight;root.style.display=display;
      }
      return rawSeek(position,suppressEvents);
    };
    const state={signature,id,context,timeline,first:root.firstElementChild,duration,clearAt,animationMap,pixelSurfaces,templateCleanup};
    mounted.set(root,state);runtime.__timelines[id]=timeline;
    // Initialize every fromTo before the first exact-zero seek. GSAP defers
    // immediateRender:false tweens until they are visited; without this a
    // newly mounted t=0 differs from a backwards seek to t=0.
    timeline.pause().seek(duration,true).seek(0,true);return timeline;
  };
  runtime.__2byteSeekMotion=function(root,timeMs){
    const state=mounted.get(root);if(!state)return null;
    state.timeline.pause().seek(Math.max(0,Math.min(state.duration,timeMs/1000)),true);
    // Explicit boundaries also work when a consumer seeks backwards from EOF.
    root.style.opacity=timeMs<0||timeMs>=state.clearAt*1000?'0':'1';
    return state.animationMap.length;
  };
  runtime.__2byteMotionMap=function(root){return mounted.get(root)?.animationMap||[];};
})(globalThis);
