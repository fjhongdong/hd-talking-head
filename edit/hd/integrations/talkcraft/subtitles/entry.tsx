import React from 'react';
import {Composition, registerRoot} from 'remotion';
import {Subtitles, SUBTITLE_CARD_METRICS, SUBTITLE_STANDARD_WIDTH, SUBTITLE_TEXT_STYLE} from './Subtitles';
import type {SubtitleInput} from './types';
import {lineUnits} from './line-units.mjs';

const validateLineCapacity = async (cues: SubtitleInput['cues']) => {
  if (!cues.length) return;
  const probe = document.createElement('span');
  Object.assign(probe.style, {
    position: 'absolute', visibility: 'hidden', whiteSpace: 'nowrap',
    fontFamily: SUBTITLE_TEXT_STYLE.fontFamily,
    fontSize: `${SUBTITLE_TEXT_STYLE.fontSize}px`,
    fontWeight: String(SUBTITLE_TEXT_STYLE.fontWeight),
    letterSpacing: `${SUBTITLE_TEXT_STYLE.letterSpacing}px`,
  });
  document.body.appendChild(probe);
  try {
    await document.fonts.ready;
    for (const cue of cues) {
      if (cue.native_caption) continue;
      const available = (cue.placement === 'standard' ? SUBTITLE_STANDARD_WIDTH : cue.width)
        - 2 * (SUBTITLE_CARD_METRICS.paddingX + SUBTITLE_CARD_METRICS.borderWidth);
      const units = cue.line_break === undefined
        ? lineUnits(cue.text, cue.emphasis, cue.protected_phrases)
        : [{start: 0, end: cue.line_break}, {start: cue.line_break, end: cue.text.length}];
      for (const unit of units) {
        probe.textContent = cue.text.slice(unit.start, unit.end);
        if (probe.getBoundingClientRect().width > available + 0.01) {
          throw new Error(`[TALKCRAFT_SUBTITLES_INVALID] ${cue.cue_id}: complete word at ${unit.start}:${unit.end} does not fit subtitle content width`);
        }
      }
    }
  } finally {
    probe.remove();
  }
};

export const Root: React.FC<SubtitleInput> = (input) => <Subtitles cues={input.cues} />;

export const RemotionRoot: React.FC = () => (
  <Composition<any, SubtitleInput>
    id="TalkCraftSubtitles"
    component={Root}
    defaultProps={{schema_version: 3, canvas: {width: 1080, height: 1920, fps: 24, frames: 1}, cues: []}}
    durationInFrames={1}
    fps={24}
    width={1080}
    height={1920}
    calculateMetadata={async ({props}) => {
      await validateLineCapacity(props.cues);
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
