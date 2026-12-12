import React from 'react';
import {Composition, registerRoot} from 'remotion';
import {Subtitles} from './Subtitles';
import type {SubtitleInput} from './types';

export const RemotionRoot: React.FC = () => (
  <Composition<any, SubtitleInput>
    id="TalkCraftSubtitles"
    component={Subtitles}
    defaultProps={{schema_version: 3, canvas: {width: 1080, height: 1920, fps: 24, frames: 1}, cues: [], layers: []}}
    durationInFrames={1}
    fps={24}
    width={1080}
    height={1920}
    calculateMetadata={async ({props}) => {
      if (props.cues.length !== props.layers.length) throw new Error('Caption layers do not match their cues');
      return {
        durationInFrames: props.canvas.frames,
        fps: props.canvas.fps,
        width: props.canvas.width,
        height: props.canvas.height,
      };
    }}
  />
);

export default RemotionRoot;

registerRoot(RemotionRoot);
