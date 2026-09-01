import React from 'react';
import {AbsoluteFill, useCurrentFrame, useVideoConfig} from 'remotion';
import {TrustedSubtitle} from './components/TrustedSubtitle';
import {VisualDesignGraphSubtitle} from './components/VisualDesignGraphSubtitle';

export type Cue = {id: string; text: string; startMs: number; endMs: number; styleId: string; visual?: Recipe; snapshotHash?: string};
export type Recipe = {
  name: string;
  components: string[];
  typography: {fontFamily: string; fontSize: number; bold: boolean; italic: boolean; spacing: number};
  fill: {type: 'solid'; color: string} | {type: 'gradient'; kind?: 'linear'|'radial'; angle: number; stops: {color: string; pos: number}[]};
  strokes: {color: string; width: number}[];
  glow: {color: string; blur: number; opacity: number};
  shadow: {enabled: boolean; color: string; opacity: number; offsetX: number; offsetY: number; blur: number; spread: number};
  background: {
    enabled: boolean; type: string; color: string; opacity: number;
    gradient: {colors: string[]; angle: number};
    paddingX: number; paddingY: number; radius: number;
    border: {color: string; width: number};
    shadow: {color: string; offsetX: number; offsetY: number; blur: number};
    texture: {type: string; opacity: number; scale: number; seed: number};
    transform: {rotation: number; scale: number; offsetX: number; offsetY: number};
  };
  mask: {type: string; softness: number; direction: string};
  decorations: string[];
  motion: {mode?: 'none'|'explicit'; entrance?: Record<string, unknown>; hold?: Record<string, unknown>; exit?: Record<string, unknown>; entry?: string; duration?: number};
  layout: {alignment: number; marginV?: number; positionX?: number; positionY?: number; playResX?: number; playResY?: number; anchorX?: number; anchorY?: number; scaleX?: number; scaleY?: number; rotation?: number};
  visualGraph?: any;
};
export type SubtitleProps = {
  schemaVersion: number; width: number; height: number; fps: number; durationInFrames: number;
  cues: Cue[]; recipes: Record<string, Recipe>;
};

export const SubtitleComposition: React.FC<SubtitleProps> = ({cues, recipes}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const nowMs = frame / fps * 1000;
  return <AbsoluteFill style={{backgroundColor: 'transparent'}}>
    {cues.filter((cue) => nowMs >= cue.startMs && nowMs < cue.endMs).map((cue) => {
      const recipe = cue.visual ?? recipes[cue.styleId];
      if (!recipe) return null;
      const localFrame = Math.max(0, frame - Math.round(cue.startMs / 1000 * fps));
      const durationFrames = Math.max(1, Math.round((cue.endMs - cue.startMs) / 1000 * fps));
      return recipe.visualGraph
        ? <VisualDesignGraphSubtitle key={cue.id} text={cue.text} recipe={recipe} graph={recipe.visualGraph} frame={localFrame} fps={fps}/>
        : <TrustedSubtitle key={cue.id} text={cue.text} recipe={recipe} frame={localFrame} durationFrames={durationFrames} fps={fps}/>;
    })}
  </AbsoluteFill>;
};
