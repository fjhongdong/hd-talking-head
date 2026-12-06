"""Run a prepared Lemo Animi film as a silent, exact-clock talking-head scene."""
from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

SOURCE_PIN = "13f11846500b184ff53aaaa2023b723b01ea6f3e"
STYLES = frozenset({"clay", "papercraft", "tin", "felt", "cardboard", "wood", "crochet", "fabric"})


def _paths(skill_root):
    root = Path(skill_root).resolve(strict=True)
    source = root / "vendor/lemo-animi/plugin/skills/lemo-animi"
    scripts = source / "scripts"
    runtime = root / "runtime/talking-head-python312"
    if not (scripts / "film_template.py").is_file() or not (scripts / "animi.py").is_file():
        raise ValueError("Lemo Animi original film template and renderer are required")
    return root, source, scripts, runtime


def _python():
    python = shutil.which("python3.12")
    if not python:
        raise ValueError("Lemo Animi requires the Python 3.12 runtime")
    return str(Path(python).resolve(strict=True))


def _environment(scripts, runtime):
    env = os.environ.copy()
    env["LEMO_ANIMI_SKILL"] = str(scripts)
    env["PYTHONPATH"] = os.pathsep.join((str(runtime), str(scripts)))
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def check_runtime(skill_root):
    """Check the dependencies used by the native silent picture renderer."""
    _, source, scripts, runtime = _paths(skill_root)
    python = _python()
    tools = {name: shutil.which(name) for name in ("ffmpeg", "ffprobe")}
    if not all(tools.values()):
        raise ValueError("Lemo Animi requires ffmpeg and ffprobe")
    command = [python, "-B", "-c", "import cv2, numpy, PIL, kit, animi, layers"]
    result = subprocess.run(command, env=_environment(scripts, runtime), capture_output=True, text=True)
    if result.returncode:
        raise ValueError("Lemo Animi native picture runtime is unavailable: " + result.stderr[-2000:])
    return {"status": "ready", "python": python, "source_path": str(source), "source_revision": SOURCE_PIN,
            "ffmpeg": tools["ffmpeg"], "ffprobe": tools["ffprobe"]}


def _setting(tree, name):
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name
                                                for target in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError(f"Lemo Animi project is missing its {name} setting")


def _native_template(script, template):
    authored = ast.parse(script.read_text(encoding="utf-8"), filename=str(script))
    upstream = ast.parse(template.read_text(encoding="utf-8"), filename=str(template))
    def functions(tree):
        return {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    actual, original = functions(authored), functions(upstream)
    for name in ("main", "_render_pic", "draw", "post"):
        if name not in actual or ast.dump(actual[name]) != ast.dump(original[name]):
            raise ValueError(f"Lemo Animi native template function {name} was changed")
    return authored


def project_hold(script, template, style_hold=None, *, historical=False, tree=None):
    """Read the actual authored clock; old completed template projects keep their style clock."""
    tree = tree or _native_template(script, template)
    assignments = [node for node in tree.body if isinstance(node, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == 'ON' for t in node.targets)]
    if len(assignments) != 1:
        raise ValueError('Lemo Animi project must define one native drawing clock')
    value = assignments[0].value
    if isinstance(value, ast.Constant) and type(value.value) is int and value.value == 1:
        hold = 1
    else:
        original = ast.parse(template.read_text(encoding='utf-8'))
        original_on = next(node.value for node in original.body if isinstance(node, ast.Assign)
                           and any(isinstance(t, ast.Name) and t.id == 'ON' for t in node.targets))
        explicit_style_hold = (isinstance(value, ast.Constant) and type(value.value) is int
                               and value.value == style_hold)
        if not historical or not (ast.dump(value) == ast.dump(original_on) or explicit_style_hold):
            raise ValueError('Lemo Animi new projects must set ON = 1')
        if type(style_hold) is not int or style_hold < 1:
            raise ValueError('Lemo Animi historical style clock is invalid')
        hold = style_hold
    build = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'build')
    clocks = [node for node in ast.walk(build) if isinstance(node, ast.Call)
              and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name)
              and node.func.value.id == 'animi' and node.func.attr == 'Timesheet']
    if not historical:
        def uses(keyword, name):
            return any(k.arg == keyword and isinstance(k.value, ast.Name) and k.value.id == name
                       for k in clocks[0].keywords)
        if len(clocks) != 1 or not uses('on', 'ON') or not uses('fps', 'FPS'):
            raise ValueError('Lemo Animi timesheet must use fps=FPS and on=ON')
    return hold


def _probe(path, ffprobe):
    result = subprocess.run([ffprobe, "-v", "error", "-show_entries",
                             "stream=codec_type,width,height,r_frame_rate,nb_frames,pix_fmt", "-of", "json", str(path)],
                            check=True, capture_output=True, text=True)
    return json.loads(result.stdout)["streams"]


def initialize_scene(skill_root, project_directory, *, style_id, frames):
    """Initialize a new native project with the exact parent clock."""
    ready = check_runtime(skill_root)
    _, source, scripts, runtime = _paths(skill_root)
    if style_id not in STYLES or not (source / 'styles' / style_id / 'style.json').is_file():
        raise ValueError('Lemo Animi requires an installed native style')
    if type(frames) is not int or frames < 1:
        raise ValueError('Lemo Animi requires a positive exact frame count')
    project = Path(project_directory)
    if project.exists() or project.is_symlink():
        raise FileExistsError(project)
    project.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.lemo-init-', dir=project.parent) as work:
        scaffold = Path(work) / 'project'
        command = [ready['python'], '-B', str(scripts / 'init_film.py'), str(scaffold), '--style', style_id,
                   '--dur', '14', '--size', 'portrait', '--name', 'film', '--lang', 'zh']
        subprocess.run(command, env=_environment(scripts, runtime), check=True, capture_output=True, text=True)
        film = scaffold / 'tools/film.py'
        authored = film.read_text(encoding='utf-8')
        old = "ON = STYLE.get('on', 2)"
        if authored.count(old) != 1:
            raise ValueError('Lemo Animi native clock setting differs from its template')
        film.write_text(authored.replace(old, 'ON = 1', 1), encoding='utf-8')
        sound = scaffold / 'sound.json'
        sheet = json.loads(sound.read_text(encoding='utf-8'))
        sheet['dur'] = frames / 24
        sound.write_text(json.dumps(sheet, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        scaffold.rename(project)
    return project


def render_scene(skill_root, project_directory, output_path, *, style_id, frames):
    """Execute the authored native film template and return its actual output record."""
    ready = check_runtime(skill_root)
    _, source, scripts, runtime = _paths(skill_root)
    project = Path(project_directory).resolve(strict=True)
    script = project / "tools/film.py"
    if not script.is_file() or style_id not in STYLES or not (source / "styles" / style_id / "style.json").is_file():
        raise ValueError("Lemo Animi requires its authored project and an installed native style")
    if type(frames) is not int or frames < 1:
        raise ValueError("Lemo Animi requires a positive exact frame count")
    tree = _native_template(script, scripts / "film_template.py")
    if _setting(tree, "STYLE_ID") != style_id or _setting(tree, "SIZE") != "portrait" or _setting(tree, "FPS") != 24:
        raise ValueError("Lemo Animi project style, portrait canvas or clock differs from its selected task")
    hold = project_hold(script, scripts / 'film_template.py', tree=tree)
    name = _setting(tree, "NAME")
    if not isinstance(name, str) or not name or Path(name).name != name:
        raise ValueError("Lemo Animi project output name is invalid")
    native = project / "out" / f"{name}.mp4"
    destination = Path(output_path).resolve()
    if native == destination:
        raise ValueError("Lemo Animi project NAME must differ from the delivery output name")
    if native.exists() or destination.exists():
        raise ValueError("Lemo Animi output already exists; preserve and reconcile it before rendering")
    if (project / "audio/mix.wav").exists():
        raise ValueError("The parent scene requires a silent native picture, but a project mix is present")
    # The native template's worker pool defaults to all CPUs; one worker keeps this local render bounded.
    launch = ("import os,runpy,sys; os.cpu_count=lambda:2; "
              "sys.argv=[sys.argv[1]]; runpy.run_path(sys.argv[0],run_name='__main__')")
    command = [ready["python"], "-B", "-c", launch, str(script)]
    result = subprocess.run(command, cwd=project, env=_environment(scripts, runtime), capture_output=True,
                            text=True, timeout=1800)
    if result.returncode:
        raise RuntimeError("Lemo Animi native film render failed: " + (result.stderr or result.stdout)[-3000:])
    if not native.is_file():
        raise RuntimeError("Lemo Animi did not produce a final film; missing assets may have yielded a draft")
    streams = _probe(native, ready["ffprobe"])
    if len(streams) != 1 or streams[0].get("codec_type") != "video":
        raise ValueError("Lemo Animi native result is not a silent video")
    video = streams[0]
    native_frames = int(video.get("nb_frames", 0))
    if (video.get("width"), video.get("height"), video.get("r_frame_rate")) != (1080, 1920, "24/1"):
        raise ValueError(f"Lemo Animi native output differs from the approved portrait clock: {video}")
    if native_frames != frames:
        raise ValueError(f"Lemo Animi native frame count does not cover the approved window: {video}")
    with native.open("rb") as stream:
        native_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with native.open("rb") as source_stream, destination.open("xb") as dest_stream:
        shutil.copyfileobj(source_stream, dest_stream)
    with destination.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"status": "rendered", "style_id": style_id, "source_path": str(source), "frames": frames,
            "width": 1080, "height": 1920, "fps": 24, "native_output": str(native),
            "command": command, "renderer": "lemo-animi/film_template.py", "sha256": digest,
            "native_frames": native_frames, "native_hold": hold, "native_sha256": native_sha256,
            "trim_command": None,
            "stdout": result.stdout, "stderr": result.stderr}
