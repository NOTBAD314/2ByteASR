// Thin entry into the exact production renderer, not a second animation.
import React from 'react';
import {interpolate,useCurrentFrame,useVideoConfig} from 'remotion';
import {WebThemeCue} from '../../../../renderer/src/components/WebThemeSubtitle';
import theme from './theme.json';
export const Caption=()=>{const frame=useCurrentFrame();const {fps,width,height}=useVideoConfig();
return <WebThemeCue theme={theme} text="啊感觉他就是你看" localMs={interpolate(frame,[0,3*fps],[0,3000])} durationMs={3000} width={width} height={height}/>;};
// Production: renderer/src/index.ts -> SubtitleOverlay, export-props.json.
