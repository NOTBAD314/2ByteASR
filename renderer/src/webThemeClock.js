// Shared by the standalone/LIVE page and Remotion. Never edit authored CSS
// to fit a short cue: adjust the browser animation timing, deterministically.
(function (runtime) {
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
