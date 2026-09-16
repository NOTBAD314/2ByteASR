// The single MotionSpec compiler used by HTML, Studio LIVE and Remotion.
// GSAP owns motion; consumers supply only a cue-relative time in milliseconds.
(function(runtime){
  const mounted=new WeakMap();let serial=0;
  runtime.__timelines=runtime.__timelines||{};
  runtime.__2byteUnmountMotion=function(root){
    const old=mounted.get(root);if(!old)return;
    old.context.revert();delete runtime.__timelines[old.id];mounted.delete(root);
  };
  runtime.__2byteMountMotion=function(root,spec,durationMs,compositionId){
    if(!root||!spec)return false;
    const signature=JSON.stringify([spec,durationMs,root.clientHeight]);
    const prior=mounted.get(root);
    if(prior&&prior.signature===signature&&prior.first===root.firstElementChild)return prior.timeline;
    runtime.__2byteUnmountMotion(root);
    if(!runtime.gsap)throw new Error('GSAP runtime is missing');
    const duration=Math.max(.05,durationMs/1000);
    const shortCue=durationMs<=100;
    const build=shortCue?0:Math.min(spec.buildMs/1000,duration*.20);
    const resolve=shortCue?0:Math.min(spec.resolveMs/1000,duration*.15);
    const hold=duration-build-resolve;
    const scale=(root.closest('.wt-scope')?.clientHeight||1080)/1080;
    const id=compositionId||root.dataset.compositionId||`2byte-cue-${++serial}`;
    if(!compositionId)root.dataset.compositionId=id;
    root.dataset.duration=String(duration);
    const ownership=new Map();const initial=new Map();const prepared=[];const animationMap=[];let timeline;
    const context=runtime.gsap.context(()=>{},root);
    try{context.add(()=>{
      timeline=runtime.gsap.timeline({paused:true});
      timeline.set(root,{opacity:1},0);
      if(shortCue){
        // Below a few display frames, preserve the author's settled reading
        // pose for the entire cue. Never extend it or borrow the previous cue.
        const poses=new Map();
        for(const phase of ['build','breathe','resolve'])for(const track of spec.tracks){
          if(track.phase!==phase)continue;
          const targets=Array.from(root.querySelectorAll(track.selector));
          if(!targets.length)throw new Error(`MotionSpec selector has no target: ${track.selector}`);
          for(const target of targets){
            const pose=poses.get(target)||{};
            for(const [property,value] of Object.entries(phase==='build'?track.to:track.from)){
              if(phase==='build'||!(property in pose))pose[property]=
                ['x','y','backgroundPositionX','backgroundPositionY'].includes(property)?value*scale:value;
            }
            poses.set(target,pose);
          }
        }
        for(const [target,pose] of poses)timeline.set(target,pose,0);
        timeline.set(root,{opacity:0},duration);
        return;
      }
      for(const track of spec.tracks){
        const targets=Array.from(root.querySelectorAll(track.selector));
        if(!targets.length)throw new Error(`MotionSpec selector has no target: ${track.selector}`);
        const phaseStart=track.phase==='build'?0:track.phase==='breathe'?build:duration-resolve;
        const span=track.phase==='build'?build:track.phase==='breathe'?hold:resolve;
        const start=phaseStart+track.start*span,end=phaseStart+track.end*span;
        const from={...track.from},to={...track.to};
        for(const state of [from,to])for(const p of ['x','y','backgroundPositionX','backgroundPositionY'])if(p in state)state[p]*=scale;
        const requestedRepeat=track.repeat??0,yoyo=track.yoyo??false;
        if(!Number.isInteger(requestedRepeat)||requestedRepeat<0||requestedRepeat>24||typeof yoyo!=='boolean'||(requestedRepeat&&track.phase!=='breathe'))throw new Error('MotionSpec requires bounded material repetition');
        // A 100ms cue must not cram twenty texture cycles into its reading span.
        const repeat=Math.min(requestedRepeat,Math.max(0,Math.floor((end-start)/.12)-1));
        for(const element of targets){
          const properties=ownership.get(element)||new Map();ownership.set(element,properties);
          for(const property of Object.keys(to)){
            const intervals=properties.get(property)||[];
            if(intervals.some(([a,b])=>start<b&&end>a))throw new Error(`MotionSpec property conflict: ${track.selector}.${property}`);
            intervals.push([start,end]);properties.set(property,intervals);
            const first=initial.get(element)||new Map();initial.set(element,first);
            if(!first.has(property)||start<first.get(property).start)first.set(property,{start,value:from[property]});
          }
        }
        prepared.push({targets,from,to,start,end,ease:track.ease,repeat,yoyo});
        const explicit=root.querySelector('[data-semantic-text="true"]');
        const textNodes=Array.from(root.querySelectorAll('[data-caption-text]')).filter(n=>
          !n.closest('[aria-hidden="true"]')&&(!explicit||n.closest('[data-semantic-text="true"]')));
        const affectsText=targets.some(e=>textNodes.some(n=>e.contains(n)||n.contains(e)));
        animationMap.push({selector:track.selector,phase:track.phase,start,end,repeat,yoyo,properties:Object.keys(to),targets:targets.length,affects_text:affectsText});
      }
      // A delayed entrance must already be in its FROM pose before it starts.
      // Otherwise GSAP restores the static hero on a backwards seek, then
      // jumps to the entry pose at the delayed start.
      for(const [element,properties] of initial)timeline.set(element,Object.fromEntries(
        Array.from(properties,([property,value])=>[property,value.value])),0);
      for(const item of prepared)timeline.fromTo(item.targets,item.from,{...item.to,
        duration:Math.max(.000001,(item.end-item.start)/(item.repeat+1)),repeat:item.repeat,yoyo:item.yoyo,
        ease:item.ease,immediateRender:false},item.start);
      timeline.set(root,{opacity:0},duration);
    });}catch(error){context.revert();throw error;}
    const state={signature,id,context,timeline,first:root.firstElementChild,duration,animationMap};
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
    root.style.opacity=timeMs<0||timeMs>=state.duration*1000?'0':'1';
    return state.animationMap.length;
  };
  runtime.__2byteMotionMap=function(root){return mounted.get(root)?.animationMap||[];};
})(globalThis);
