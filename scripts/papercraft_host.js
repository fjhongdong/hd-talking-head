// The film uses the unmodified upstream camera/clock/post chain. A cutout needs a transparent
// WebGL canvas instead, as the world and the macro lens both flatten over an opaque sheet.
import * as THREE from 'three';
import * as kit from 'papercraft/lib/paperkit-3d.js';
import * as paper from 'papercraft/lib/paperkit-2d.js';
import * as motion from 'papercraft/lib/paper-motion.js';
import {createHarness} from './harness.js';
import * as authored from './project/scene.js';

const brief = await (await fetch('./shot.json')).json();
const {width, height, frames, fps} = brief.composition;
const {alpha} = brief;
const seconds = frames / fps;
const H = alpha ? null : createHarness({
  autoOpen: false, size: [width, height], ground: '#faefd9',
  light: {target: new THREE.Vector3(), shadowExtent: 14, mapSize: 2048},
  lens: {focusBand: .45, maxBlur: 10}, ...authored.options
});
const scene = H?.scene ?? new THREE.Scene();
const camera = H?.camera ?? new THREE.PerspectiveCamera(28, width / height, .1, 600);
const renderer = H?.renderer ?? new THREE.WebGLRenderer({alpha:true, antialias:true});
if (alpha) {
  renderer.setSize(width, height);
  renderer.setClearColor(0, 0);
  document.body.appendChild(renderer.domElement);
}
const draw = await authored.build({THREE, kit, paper, motion, H, scene, camera, renderer, alpha, brief, seconds});
await document.fonts.ready;
if (typeof draw !== 'function') throw new Error('scene.js must return a function of shot time');
if (H) {
  H.setCameraController((time, dt, ctx) => {
    draw(time, dt, ctx);
    ctx.post.focus.copy(ctx.target);
  });
  H.start();
} else {
  if (scene.background != null) throw new Error('Papercraft overlays require an isolated subject');
  window.paperFrame = i => {
    draw((i + 1) / fps, 1 / fps);
    renderer.render(scene, camera);
    return renderer.domElement.toDataURL('image/png').split(',')[1];
  };
}
