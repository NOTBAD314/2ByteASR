import type {Paint} from './components/EffectPaint';
import React, {useEffect, useLayoutEffect, useMemo, useState} from 'react';
import {AbsoluteFill, useCurrentFrame, useVideoConfig, delayRender, continueRender, cancelRender} from 'remotion';
import {TrustedSubtitle} from './components/TrustedSubtitle';
import {VisualDesignGraphSubtitle} from './components/VisualDesignGraphSubtitle';
import {WebThemeCue, WebThemeStage} from './components/WebThemeSubtitle';
import {bundledThemeFontCss, cssFontStack} from './webThemeFonts';
import {clearCaptionInkAnchors} from './components/captionInkAnchor';
import type {WordAnimation} from './components/TimedText';

export type CaptionLayout = {
  version: number; playResX: number; playResY: number; lineCount: number; lineHeightPx: number;
  maxWidthPx: number; availableHeightPx: number; overflow: boolean; boundsPx: number[];
  lines: {text: string; sourceStart: number; sourceEnd: number; displayStart: number; displayEnd: number;
    breakAfter: 'manual'|'automatic'|'none'; widthPx: number; baselinePx: number}[];
};
export type Cue = {poses?: number[][]; poseFirst?: number; pivot?: number[]; id: string; text: string; speaker?: string; translation?: string; startMs: number; endMs: number; localOffsetMs?: number; cueDurationMs?: number; styleId: string; visual?: Recipe; snapshotHash?: string; lineCount?: number; layout?: CaptionLayout};
export type Recipe = {
  wordAnimation?: WordAnimation;
  name: string;
  components: string[];
  typography: {fontFamily: string; fontSize: number; fontWeight?: number; bold: boolean; italic: boolean; spacing: number};
  fill: {type: 'solid'; color: string} | {type: 'gradient'; kind?: 'linear'|'radial'; radius?: number; angle: number; stops: {color: string; pos: number}[]};
  strokes: {color: string; width: number; paint?: Paint}[];
  glow: {color: string; blur: number; opacity: number; paint?: Paint};
  shadow: {enabled: boolean; color: string; paint?: Paint; opacity: number; offsetX: number; offsetY: number; blur: number; spread: number};
  background: {
    enabled: boolean; type: string; color: string; paint?: Paint; opacity: number;
    gradient: {colors: string[]; angle: number};
    paddingX: number; paddingY: number; radius: number;
    paddingTop?: number; paddingRight?: number; paddingBottom?: number; paddingLeft?: number;
    border: {color: string; width: number};
    shadow: {color: string; offsetX: number; offsetY: number; blur: number};
    texture: {type: string; opacity: number; scale: number; seed: number};
    transform: {rotation: number; scale: number; offsetX: number; offsetY: number};
  };
  mask: {type: string; softness: number; direction: string};
  decorations: string[];
  motion: {mode?: 'none'|'explicit'; entrance?: Record<string, unknown>; hold?: Record<string, unknown>; exit?: Record<string, unknown>; entry?: string; duration?: number};
  layout: {alignment: number; marginV?: number; positionX?: number; positionY?: number; playResX?: number; playResY?: number; anchorX?: number; anchorY?: number; scaleX?: number; scaleY?: number; rotation?: number;
    singleLine?: boolean; fitLocked?: boolean; lineCount?: number; lineHeightPx?: number; maxWidthPx?: number; captionLayout?: CaptionLayout};
  visualGraph?: any;
  webTheme?: any;
};
export type SubtitleProps = {
  schemaVersion: number; width: number; height: number; fps: number; durationInFrames: number;
  cues: Cue[]; recipes: Record<string, Recipe>;
  fontFaces?: {family: string; weight: number; style: 'normal'|'italic'; source: string; sha256: string}[];
};

function cueIndex(cues: Cue[]) {
  const rows = cues.map((cue, order) => ({cue, order}))
    .filter(({cue}) => cue.startMs < cue.endMs)
    .sort((a, b) => a.cue.startMs - b.cue.startMs);
  let end = -Infinity;
  const maxEnds = rows.map(({cue}) => (end = Math.max(end, cue.endMs)));
  return {rows, maxEnds};
}

function upperBound(count: number, atOrBefore: (i: number) => boolean) {
  let lo = 0, hi = count;
  while (lo < hi) {
    const mid = lo + Math.floor((hi - lo) / 2);
    if (atOrBefore(mid)) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

function activeCues({rows, maxEnds}: ReturnType<typeof cueIndex>, ms: number) {
  const stop = upperBound(rows.length, i => rows[i].cue.startMs <= ms);
  const first = upperBound(stop, i => maxEnds[i] <= ms);
  return rows.slice(first, stop).filter(row => ms < row.cue.endMs)
    .sort((a, b) => a.order - b.order).map(row => row.cue);
}

export const SubtitleComposition: React.FC<SubtitleProps> = ({cues, recipes, fontFaces}) => {
  const fonts = useMemo(()=>[...new Set(cues.map(cue=>cue.visual ?? recipes[cue.styleId]).filter(Boolean).map(recipe=>
    `${recipe.typography.italic?'italic ':''}${recipe.typography.fontWeight || (recipe.typography.bold?700:400)} 90px ${cssFontStack(recipe.typography.fontFamily)}`))], [cues,recipes]);
  const fontSignature = useMemo(() => JSON.stringify([fonts, (fontFaces ?? []).map(face =>
    [face.family, face.weight, face.style, face.sha256])]), [fonts, fontFaces]);
  const fontGate=useMemo(()=>({handle:delayRender('caption font faces'),released:false}),[fontSignature]);
  const [loadedFonts,setLoadedFonts]=useState('');
  const fontsReady=loadedFonts===fontSignature;
  useEffect(()=>{
    let active=true;
    Promise.all(fonts.map(font=>document.fonts.load(font,'字幕Aa')))
      .then(()=>document.fonts.ready).then(()=>{
        if(active){clearCaptionInkAnchors();setLoadedFonts(fontSignature);}
      }).catch(error=>{if(active)cancelRender(error);});
    return ()=>{active=false;if(!fontGate.released){fontGate.released=true;continueRender(fontGate.handle);}};
  }, [fontGate,fontSignature]);
  // Cue measurement must start after CSS font faces have been registered and
  // loaded. A nonzero first frame used to cache fallback ink metrics forever.
  useLayoutEffect(()=>{
    if(fontsReady&&!fontGate.released){fontGate.released=true;continueRender(fontGate.handle);}
  },[fontsReady,fontGate]);
  const frame = useCurrentFrame();
  const {fps, width, height, durationInFrames} = useVideoConfig();
  const nowMs = frame / fps * 1000;
  // Ambient web-theme layers persist across the whole composition (contract:
  // they must stay low-presence so they never fight the video itself).
  const activeStageTheme = useMemo(() => cues
    .map(cue => (cue.visual ?? recipes[cue.styleId])?.webTheme).find(Boolean), [cues, recipes]);
  const themeCss = useMemo(() => [...new Set(cues.map(cue =>
    (cue.visual ?? recipes[cue.styleId])?.typography.fontFamily).filter(Boolean))]
    .map(family => bundledThemeFontCss(family)).join('\n'), [cues, recipes]);
  const faceCss = useMemo(() => (fontFaces ?? [])
    .filter(face => /^data:font\/(ttf|otf);base64,[A-Za-z0-9+/]+=*$/.test(face.source))
    .map(face => `@font-face{font-family:${JSON.stringify(face.family)};src:url("${face.source}");font-weight:${Math.max(100,Math.min(900,face.weight))};font-style:${face.style==='italic'?'italic':'normal'};font-display:block;}`)
    .join('\n'), [fontFaces]);
  const index = useMemo(() => cueIndex(cues), [cues]);
  return <AbsoluteFill style={{backgroundColor: 'transparent'}}>
    <style>{themeCss}</style>
    <style>{faceCss}</style>
    {fontsReady && activeStageTheme
      ? <WebThemeStage key="wt-stage" theme={activeStageTheme} nowMs={nowMs} durationMs={durationInFrames / fps * 1000} width={width} height={height}/>
      : null}
    {fontsReady && activeCues(index, nowMs).map((cue) => {
      const recipe = cue.visual ?? recipes[cue.styleId];
      if (!recipe) return null;
      const localFrame = Math.max(0, frame - Math.round(cue.startMs / 1000 * fps)) + (cue.localOffsetMs || 0)/1000*fps;
      const durationFrames = Math.max(1, Math.round((cue.cueDurationMs ?? (cue.endMs - cue.startMs)) / 1000 * fps));
      const content = recipe.webTheme ? <WebThemeCue
          key={cue.id}
          theme={recipe.webTheme}
          text={cue.text}
          speaker={cue.speaker || ''}
          translation={cue.translation || ''}
          {...window.__2byteCueTime(nowMs, cue)}
          stageMs={nowMs}
          width={width}
          height={height}
          placement={(recipe.layout as any)?.webPlacement || {}}
          debug={Boolean(recipe.webTheme.debug)}
        /> : recipe.visualGraph
        ? <VisualDesignGraphSubtitle key={cue.id} text={cue.text} recipe={recipe} graph={recipe.visualGraph} frame={localFrame} fps={fps}/>
        : <TrustedSubtitle key={cue.id} text={cue.text} recipe={recipe} frame={localFrame} durationFrames={durationFrames} fps={fps}/>;
      const pose = cue.poses?.[frame - (cue.poseFirst ?? 0)];
      if (!pose || !cue.pivot) return content;
      const [dx, dy, rotation, sx, sy, opacity] = pose;
      return <AbsoluteFill key={cue.id} style={{opacity,
        transformOrigin: cue.pivot.map(v => v + 'px').join(' '),
        transform: `translate(${dx}px, ${dy}px) rotate(${rotation}deg) scale(${sx}, ${sy})`}}>{content}</AbsoluteFill>;
    })}
  </AbsoluteFill>;
};
