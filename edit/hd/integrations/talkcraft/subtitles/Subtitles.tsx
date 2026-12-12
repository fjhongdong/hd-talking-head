import React from 'react';
import {AbsoluteFill, Img, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import type {SubtitleInput} from './types';

// The cloth tips as it lands. The letters share its center, never its rotation.
const pose = (elapsed: number) => {
  const t = Math.max(0, elapsed);
  if (t <= 3) {
    const q = t / 3;
    return {scale: .90 + .21 * (1 - (1 - q) ** 2), dy: Math.round(3 - 10 * q), angle: 2 - 5 * q};
  }
  const rest = Math.max(0, 1 - (t - 3) / 5);
  return {scale: 1 + .11 * rest ** 2, dy: Math.round(-7 * rest), angle: -3 * rest};
};

export const Subtitles: React.FC<SubtitleInput> = ({cues, layers}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const index = cues.findIndex(c => c.start <= frame / fps && frame / fps < c.end);
  if (index < 0 || cues[index].native_caption) return null;
  const cue = cues[index];
  const {top, base, tag} = layers[index]!;
  const {scale, dy, angle} = pose(frame - Math.ceil((cue.emphasis?.start ?? 0) * fps - 1e-8));
  return (
    <AbsoluteFill style={{top, height: 416, pointerEvents: 'none'}} aria-label={cue.text}>
      <Img src={staticFile(base)} style={{width: 1080, height: 416}} />
      {tag && <div style={{
        position: 'absolute', left: tag.x - tag.width / 2, top: tag.y - tag.height / 2 + dy,
        width: tag.width, height: tag.height, transform: `scale(${scale})`,
      }}>
        <Img src={staticFile(tag.patch)} style={{
          position: 'absolute', inset: 0, transform: `rotate(${angle}deg)`,
          filter: 'drop-shadow(4px 10px 13px rgba(42,24,21,.56))',
        }} />
        <Img src={staticFile(tag.letters)} style={{position: 'absolute', inset: 0}} />
      </div>}
    </AbsoluteFill>
  );
};
