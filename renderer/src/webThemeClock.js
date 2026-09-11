// Shared by the standalone/LIVE page and Remotion. Never edit authored CSS
// to fit a short cue: adjust the browser animation timing, deterministically.
(function (runtime) {
  const captionReady = new WeakMap();
  runtime.__2bytePrepareCaption = function(root) {
    if(!root)return Promise.resolve(null);
    const first=root.firstElementChild;
    const prior=captionReady.get(root);
    if(prior&&prior.first===first)return prior.promise;
    root.style.visibility='hidden';
    const promise=(async()=>{
      root.getBoundingClientRect();
      const nodes=Array.from(root.querySelectorAll('[data-caption-text]'));
      const fontRequests=nodes.map(node=>{
        const css=getComputedStyle(node);
        return document.fonts.load(`${css.fontStyle} ${css.fontWeight} ${css.fontSize} ${css.fontFamily}`,node.textContent);
      });
      let timer;
      const loaded=await Promise.race([Promise.all(fontRequests).then(()=>document.fonts.ready).then(()=>true,()=>false),
        new Promise(resolve=>{timer=setTimeout(()=>resolve(false),1500);})]);
      clearTimeout(timer);
      if(root.firstElementChild!==first)return null;
      const scope=root.closest('.wt-scope');
      const available=(scope?.clientWidth||1920)*.90;
      const context=document.createElement('canvas').getContext('2d');
      const records=nodes.map(node=>{
        const css=getComputedStyle(node);
        const family=loaded&&document.fonts.check(`${css.fontSize} ${css.fontFamily}`)?css.fontFamily:'Arial, sans-serif';
        const size=parseFloat(css.fontSize)||52;
        context.font=`${css.fontStyle} ${css.fontWeight} ${size}px ${family}`;
        const spacing=parseFloat(css.letterSpacing)||0;
        const measured=context.measureText(node.textContent).width+Math.max(0,node.textContent.length-1)*spacing;
        // Legacy themes may have a narrower authored text well beside a
        // mascot. Use its real layout width, not the whole video safe width.
        // A stroke layer is often a max-content grid item. Its own width
        // can exceed the authored text well, so include bounded ancestors.
        let usable=available, parent=node.parentElement;
        while(parent && parent!==root){
          if(parent.clientWidth>0)usable=Math.min(usable,parent.clientWidth);
          parent=parent.parentElement;
        }
        return {node,family,size,spacing,measured,ratio:Math.min(1,usable/Math.max(1,measured))};
      });
      const ratio=Math.min(1,...records.map(row=>row.ratio));
      for(const row of records){
        for(const [key,value] of Object.entries({whiteSpace:'nowrap',wordBreak:'keep-all',overflowWrap:'normal',
          fontFamily:row.family,fontSize:`${row.size*ratio}px`,letterSpacing:`${row.spacing}px`})) row.node.style[key]=value;
      }
      const result={fontLoaded:loaded,lineCount:nodes.length?1:0,maxWidth:available,
        fitted:records.map(row=>({fontFamily:row.family,fontSize:row.size*ratio,width:row.measured*ratio})),locked:true};
      root.__captionLayout=result;
      root.style.visibility='';
      return result;
    })();
    captionReady.set(root,{first,promise});return promise;
  };
  runtime.__2byteApplyPlacement = function (host, value) {
    if (!host) return;
    const p=value || {};
    const n=(key,fallback)=>Number.isFinite(Number(p[key])) && p[key] != null ? Number(p[key]) : fallback;
    const x=n('x',.5), y=n('y',.5), ox=n('originX',.5), oy=n('originY',.5);
    const fixed={position:'absolute',inset:'0',width:'100%',height:'100%',margin:'0',padding:'0',
      animation:'none',transition:'none',background:'transparent',border:'none',
      'transform-origin':`${ox*100}% ${oy*100}%`,
      transform:`translate(${(x-ox)*100}%, ${(y-oy)*100}%) rotate(${n('rotation',0)}deg) scale(${n('scaleX',1)}, ${n('scaleY',1)})`};
    for (const [key,value] of Object.entries(fixed)) host.style.setProperty(key,value,'important');
  };
  const original = new WeakMap();
  const fitted = new WeakMap();
  runtime.__2byteFitCueAnimations = function (root, durationMs) {
    if (!root || !(durationMs > 0)) return;
    const animations = root.getAnimations({subtree: true});
    const prior = fitted.get(root);
    if (prior && prior.durationMs === durationMs && prior.count === animations.length) return;
    fitted.set(root, {durationMs, count:animations.length});
    let entryEnd = 0, exitDuration = 0;
    const rows = animations.map(animation => {
      let timing = original.get(animation);
      if (!timing || (prior && prior.durationMs !== durationMs)) {
        timing = animation.effect.getTiming();
        const css = getComputedStyle(animation.effect.target);
        const names = css.animationName.split(',').map(s => s.trim());
        const index = Math.max(0, names.indexOf(animation.animationName));
        const milliseconds = (field) => {
          const entries = field.split(',');
          const raw = entries[index % entries.length].trim();
          return (parseFloat(raw) || 0) * (/ms$/.test(raw) ? 1 : 1000);
        };
        timing.duration = milliseconds(css.animationDuration);
        timing.delay = milliseconds(css.animationDelay);
        original.set(animation, {...timing});
      }
      const duration = Number(timing.duration) || 0;
      const finite = Number.isFinite(timing.iterations);
      const exit = finite && /(?:^|-)(out|exit|retract|leave|hide)(?:-|$)/i.test(animation.animationName || '');
      if (exit) exitDuration = Math.max(exitDuration, duration * timing.iterations);
      else if (finite) entryEnd = Math.max(entryEnd, timing.delay + duration * timing.iterations);
      return {animation, timing, duration, finite, exit};
    });
    // Preserve a readable hold even at 100/300/500ms. Normal-length themes
    // retain their original timing verbatim, including negative delays.
    const scale = Math.min(1, durationMs * .8 / Math.max(1, entryEnd + exitDuration));
    if (scale === 1 && !prior) return;
    for (const row of rows) {
      if (scale === 1) {
        row.animation.effect.updateTiming(row.timing);
        continue;
      }
      let delay = row.timing.delay * scale;
      if (row.exit) {
        const originalTail = Math.max(0, durationMs - row.timing.delay - row.duration*row.timing.iterations);
        delay = Math.max(0, durationMs - (row.duration*row.timing.iterations + originalTail)*scale);
      }
      row.animation.effect.updateTiming({delay,
        duration: row.finite ? row.duration*scale : row.duration});
    }
  };
  runtime.__2byteDriveAnimations = async function (root, timeMs) {
    if (!root) return 0;
    const motion=runtime.__2byteSeekMotion?.(root,timeMs);
    if(motion!=null)return motion;
    const animations = root.getAnimations({subtree:true});
    for (const animation of animations) animation.pause();
    let timer;
    try {
      await Promise.race([
        Promise.all(animations.map(animation => animation.ready.catch(error => {
          // CSS re-resolution may replace a pending animation while React
          // commits tokens. That old animation's cancellation is expected.
          if (error.name !== 'AbortError') throw error;
        }))),
        new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('animation pause timeout')), 1000); })
      ]);
    } finally { clearTimeout(timer); }
    const current = root.getAnimations({subtree:true});
    for (const animation of current) {
      animation.pause();
      animation.currentTime = Math.max(0, timeMs);
    }
    return current.length;
  };
})(globalThis);
