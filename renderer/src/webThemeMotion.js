// The single MotionSpec compiler used by HTML, Studio LIVE and Remotion.
// GSAP owns motion; consumers supply only a cue-relative time in milliseconds.
(function(runtime){
  const mounted=new WeakMap();let serial=0;
  runtime.__timelines=runtime.__timelines||{};
  // Canonical integer microseconds; see motion_ownership.py. Adjacent phase
  // endpoints are shared integers, never independently accumulated floats.
  runtime.__2byteMotionSchedule=function(spec,durationMs){
    const short=durationMs<=100,ticks=ms=>Math.floor(ms*1000+.5);
    const duration=ticks(Math.max(50,short?1000:durationMs));
    const build=Math.min(ticks(spec.buildMs),Math.floor(duration*.20+.5));
    const resolve=Math.min(ticks(spec.resolveMs),Math.floor(duration*.15+.5));
    const boundaries={build:[0,build],breathe:[build,duration-resolve],resolve:[duration-resolve,duration]};
    return spec.tracks.map((track,index)=>{
      const [begin,finish]=boundaries[track.phase],span=finish-begin;
      const start=begin+Math.floor(track.start*span+.5);let end=begin+Math.floor(track.end*span+.5);
      const requested=track.repeat??0,yoyo=track.yoyo??false;
      if(!Number.isInteger(requested)||requested<0||requested>24||typeof yoyo!=='boolean'||(requested&&track.phase!=='breathe'))throw new Error('MotionSpec requires bounded material repetition');
      const cycle=track.durationMs;
      if(cycle!==undefined&&(!Number.isFinite(cycle)||cycle<120||cycle>30000||track.phase!=='breathe'))throw new Error('MotionSpec durationMs requires a bounded reading cadence');
      if(cycle!==undefined)end=Math.min(end,start+ticks(cycle)*(requested+1));
      return {track_index:index,selector:track.selector,phase:track.phase,start_tick:start,end_tick:end,
        start_ms:start/1000,end_ms:end/1000,repeat:cycle!==undefined?requested:Math.min(requested,Math.max(0,Math.floor((end-start)/120000)-1)),
        ...(cycle!==undefined?{cycle_ms:cycle}:{}),
        requested_repeat:requested,yoyo,properties:Object.keys(track.to),source:'authored',short_cue_settled:short};
    });
  };
  runtime.__2bytePreflightMotion=function(root,spec,durationMs){
    const rows=runtime.__2byteMotionSchedule(spec,durationMs),nodes=Array.from(root.querySelectorAll('*'));
    const ownership=new Map(),issues=[],prepared=[];
    for(const row of rows){
      const targets=Array.from(root.querySelectorAll(row.selector));prepared.push({...row,targets});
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
    old.context.revert();delete runtime.__timelines[old.id];mounted.delete(root);
  };
  runtime.__2byteMountMotion=function(root,spec,durationMs,compositionId){
    if(!root||!spec)return false;
    const signature=JSON.stringify([spec,durationMs,root.clientHeight]);
    const prior=mounted.get(root);
    if(prior&&prior.signature===signature&&prior.first===root.firstElementChild)return prior.timeline;
    runtime.__2byteUnmountMotion(root);
    if(!runtime.gsap)throw new Error('GSAP runtime is missing');
    // Validate before creating a timeline, including short-cue settled poses.
    const schedule=runtime.__2bytePreflightMotion(root,spec,durationMs);
    const duration=Math.max(.05,durationMs/1000);
    const shortCue=durationMs<=100;
    const scale=(root.closest('.wt-scope')?.clientHeight||1080)/1080;
    const id=compositionId||root.dataset.compositionId||`2byte-cue-${++serial}`;
    if(!compositionId)root.dataset.compositionId=id;
    root.dataset.duration=String(duration);
    const initial=new Map();const prepared=[];const animationMap=[];let timeline;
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
      for(const row of schedule){
        const track=spec.tracks[row.track_index],targets=row.targets;
        const start=row.start_tick/1000000,end=row.end_tick/1000000;
        const from={...track.from},to={...track.to};
        for(const state of [from,to])for(const p of ['x','y','backgroundPositionX','backgroundPositionY'])if(p in state)state[p]*=scale;
        const {repeat,yoyo}=row;
        for(const element of targets){
          for(const property of Object.keys(to)){
            const first=initial.get(element)||new Map();initial.set(element,first);
            if(!first.has(property)||start<first.get(property).start)first.set(property,{start,value:from[property]});
          }
        }
        prepared.push({targets,from,to,start,end,ease:track.ease,repeat,yoyo,cycleMs:row.cycle_ms});
        const explicit=root.querySelector('[data-semantic-text="true"]');
        const textNodes=Array.from(root.querySelectorAll('[data-caption-text]')).filter(n=>
          !n.closest('[aria-hidden="true"]')&&(!explicit||n.closest('[data-semantic-text="true"]')));
        const affectsText=targets.some(e=>textNodes.some(n=>e.contains(n)||n.contains(e)));
        animationMap.push({...row,start,end,targets:targets.length,affects_text:affectsText});
      }
      // A delayed entrance must already be in its FROM pose before it starts.
      // Otherwise GSAP restores the static hero on a backwards seek, then
      // jumps to the entry pose at the delayed start.
      for(const [element,properties] of initial)timeline.set(element,Object.fromEntries(
        Array.from(properties,([property,value])=>[property,value.value])),0);
      for(const item of prepared){
        if(item.start===item.end)timeline.set(item.targets,item.to,item.start);
        else if(item.cycleMs!==undefined){
          // A paused child retains real-time speed. The parent seeks only the
          // available prefix, so short cues omit later events instead of
          // accelerating an entire repeated material motion into the hold.
          const material=runtime.gsap.timeline({paused:true}).fromTo(item.targets,item.from,{...item.to,
            duration:item.cycleMs/1000,repeat:item.repeat,yoyo:item.yoyo,ease:item.ease,immediateRender:false});
          timeline.fromTo(material,{time:0},{time:item.end-item.start,duration:item.end-item.start,
            ease:'none',immediateRender:false},item.start);
        }
        else timeline.fromTo(item.targets,item.from,{...item.to,
          duration:(item.end-item.start)/(item.repeat+1),repeat:item.repeat,yoyo:item.yoyo,
          ease:item.ease,immediateRender:false},item.start);
      }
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
