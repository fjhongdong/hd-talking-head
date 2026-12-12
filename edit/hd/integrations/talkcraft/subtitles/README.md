# TalkCraft subtitles adapter

CLI:

```sh
node render.mjs --input /abs/input.json --output /abs/subtitles.webm
```

The input contract is `{schema_version: 3, canvas: {width, height, fps, frames}, cues}`. Cue and word windows are exact half-open seconds (`start <= t < end`); no hold is added. Text offsets are UTF-16 offsets, and `emphasis` is one whole phrase span per cue. The number of emphasized cues is determined by the approved content map and timing rules, not a global cap. Empty cues render transparent frames.

The production B style uses 80px Hiragino Sans GB W6, cream letters, a dark outline and a feathered shadow. The parent planner and the local layer painter share the same glyph metrics and reserve the full 112% felt slot before wrapping. Clause boundaries and intact reading units govern both cue changes and UTF-16 line breaks.

The CLI uses the packaged Python environment and Pillow to make temporary transparent text, stitched patch and lettering layers. Remotion places these at the real cue times, raises the patch to 111% over three frames and settles it over five. Only the cloth rotates. A-roll and B-roll use the same renderer. Native captions own their own time windows.
