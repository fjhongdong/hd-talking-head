"""Render one job-authored scene through the bundled Papercraft 3D kit."""
from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from adapter_kit import sha256_file
from package_paths import PACKAGE_ROOT as ROOT

RENDERER_VERSION = 'papercraft-popup-3d-v1'
UPSTREAM = Path('vendor/papercraft/skills/papercraft')
THREE = Path('scripts/papercraft_three')
PREFIX = Path('runtime/handdraw-python312')
HTML = """<!doctype html><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'self'; script-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'">
<link rel="icon" href="data:,"><style>body{margin:0;overflow:hidden}</style>
<script type="importmap">{"imports":{"three":"./three/three.module.js","papercraft/":"./"}}</script>
<script type="module" src="./papercraft_host.js"></script>"""


def check(project=ROOT, *, mode='render'):
    project = Path(project).resolve(strict=True)
    tools = {key: shutil.which(key) for key in ('ffmpeg', 'ffprobe')}
    if not all(tools.values()):
        raise ValueError('Papercraft requires FFmpeg and FFprobe')
    runtime = {'status': 'ready', 'renderer_version': RENDERER_VERSION, 'tools': tools}
    if mode == 'reuse':
        return runtime
    if mode != 'render' or sys.version_info[:2] != (3, 12):
        raise ValueError('Papercraft uses the shared Python 3.12 Playwright runtime')
    browser = Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
    if not browser.is_file():
        found = shutil.which('google-chrome') or shutil.which('google-chrome-stable')
        if not found:
            raise ValueError('Papercraft requires Google Chrome with WebGL2')
        browser = Path(found)
    from prepare_handdraw_runtime import missing_packages
    if missing_packages(project / PREFIX, project / 'references/handdraw-python312-requirements.txt'):
        raise ValueError('Prepare the shared Python runtime with scripts/prepare_handdraw_runtime.py')
    tools['chrome'] = str(browser)
    runtime['environment'] = {'PYTHONPATH': str(project / PREFIX), 'PYTHONDONTWRITEBYTECODE': '1'}
    runtime['runtime_identity'] = identity(project)
    return runtime


def identity(project):
    three = project / THREE
    meta = three / 'source.json'
    if sha256_file(meta) != 'ae549c860d5a6cb55cea6424e9ad4f19c8486b71520622adad288e009582e7f0':
        raise ValueError('Papercraft Three.js dependency metadata changed')
    record = json.loads(meta.read_bytes())
    for name, digest in record['files'].items():
        if sha256_file(three / name) != digest:
            raise ValueError('Papercraft Three.js dependency changed: ' + name)
    return {'version': RENDERER_VERSION, 'three': record['version'],
            'host': sha256_file(project / 'scripts/papercraft_host.js'),
            'renderer': sha256_file(project / 'scripts/papercraft_render.py'),
            'python_lock': sha256_file(project / 'references/handdraw-python312-requirements.txt')}


def render_alpha(folder, frames, output, tools):
    # The upstream world is opaque. Read straight RGBA from the isolated
    # WebGL canvas instead of keying the colour of paper out of a finished film.
    sys.path.insert(0, str(ROOT / PREFIX))
    sys.path.insert(0, str(ROOT / UPSTREAM / 'scripts'))
    from playwright.sync_api import sync_playwright
    from capture import serve
    port, _ = serve(str(folder), {})
    encoder = [tools['ffmpeg'], '-nostdin', '-v', 'error', '-f', 'image2pipe', '-framerate', '24',
               '-c:v', 'png', '-i', 'pipe:0', '-an', '-c:v', 'prores_ks', '-profile:v', '4',
               '-pix_fmt', 'yuva444p10le', '-color_range', 'tv', '-threads', '4', str(output)]
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=tools['chrome'], headless=True,
                                     args=['--enable-gpu', '--ignore-gpu-blocklist'])
        page = browser.new_page(viewport={'width': 1080, 'height': 1920})
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(f'http://127.0.0.1:{port}/?capture')
        if errors:
            raise ValueError('Papercraft scene: ' + str(errors))
        page.wait_for_function('typeof window.paperFrame === "function"', timeout=60000)
        with subprocess.Popen(encoder, stdin=subprocess.PIPE) as proc:
            for index in range(frames):
                data = page.evaluate('i => window.paperFrame(i)', index)
                if errors or not data:
                    raise ValueError(f'Papercraft RGBA capture failed at frame {index}: {errors}')
                proc.stdin.write(base64.b64decode(data, validate=True))
            proc.stdin.close()
            if proc.wait(timeout=120):
                raise ValueError('Failed to encode Papercraft transparent ProRes 4444')
        browser.close()


def render(scene, brief, output):
    runtime = check()
    spec = brief['composition']
    alpha = brief['alpha']
    if ((spec['width'], spec['height'], spec['fps']) != (1080, 1920, 24)
            or type(spec['frames']) is not int or spec['frames'] < 1 or type(alpha) is not bool
            or output.suffix != ('.mov' if alpha else '.mp4')):
        raise ValueError('Use the approved portrait frame clock and .mp4 for B-roll or .mov for a cutout')
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    upstream = ROOT / UPSTREAM
    with TemporaryDirectory(prefix='papercraft-', dir=output.parent.resolve()) as work:
        stage = Path(work)
        folder = stage / 'web'
        project = folder / 'project'
        project.mkdir(parents=True)
        shutil.copyfile(scene, project / 'scene.js')
        assets = scene.parent / 'assets'
        if assets.exists():
            if assets.is_symlink() or any(p.is_symlink() for p in assets.rglob('*')):
                raise ValueError('Use real local files for Papercraft scene assets')
            shutil.copytree(assets, project / 'assets')
        shutil.copytree(upstream / 'assets/lib', folder / 'lib')
        shutil.copytree(ROOT / THREE, folder / 'three')
        shutil.copyfile(upstream / 'assets/templates/popup-3d/harness.js', folder / 'harness.js')
        shutil.copyfile(ROOT / 'scripts/papercraft_host.js', folder / 'papercraft_host.js')
        (folder / 'index.html').write_text(HTML)
        shot = {k: brief[k] for k in ('alpha', 'composition', 'transcript', 'word_anchors', 'semantic_goal',
                                      'template_request', 'task_source') if k in brief}
        (folder / 'shot.json').write_text(json.dumps(shot, ensure_ascii=False))
        if alpha:
            video = stage / 'clip.mov'
            render_alpha(folder, spec['frames'], video, runtime['tools'])
        else:
            video = stage / 'clip.mp4'
            argv = [sys.executable, '-B', str(upstream / 'scripts/capture.py'), str(folder),
                    f"clip:timeline={spec['frames']/24},24", '--size', 'reel', '--out', str(stage)]
            subprocess.run(argv, cwd=folder, env={**os.environ, **runtime['environment']}, check=True)
        video.rename(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scene', required=True, type=Path)
    parser.add_argument('--brief', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    render(args.scene.resolve(strict=True), json.loads(args.brief.read_bytes()), args.output.resolve())
