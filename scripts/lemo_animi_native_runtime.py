"""Run a prepared Lemo Animi film as a silent, exact-clock talking-head scene."""
from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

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


def _probe(path, ffprobe):
    result = subprocess.run([ffprobe, "-v", "error", "-show_entries",
                             "stream=codec_type,width,height,r_frame_rate,nb_frames,pix_fmt", "-of", "json", str(path)],
                            check=True, capture_output=True, text=True)
    return json.loads(result.stdout)["streams"]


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
    hold = json.loads((source / "styles" / style_id / "style.json").read_text())["preset"].get("on", 2)
    if (video.get("width"), video.get("height"), video.get("r_frame_rate")) != (1080, 1920, "24/1"):
        raise ValueError(f"Lemo Animi native output differs from the approved portrait clock: {video}")
    if type(hold) is not int or hold < 1 or not frames <= native_frames < frames + hold:
        raise ValueError(f"Lemo Animi native frame count does not cover the approved window: {video}")
    with native.open("rb") as stream:
        native_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
    destination.parent.mkdir(parents=True, exist_ok=True)
    trim_command = None
    if native_frames != frames:
        trimmed = destination.with_name(destination.stem + ".trimmed.tmp.mp4")
        if trimmed.exists():
            raise ValueError("Lemo Animi trimmed output already exists")
        trim_command = [ready["ffmpeg"], "-v", "error", "-nostdin", "-i", str(native), "-frames:v", str(frames),
                        "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-movflags", "+faststart",
                        "-n", str(trimmed)]
        subprocess.run(trim_command, check=True, capture_output=True, text=True)
        trimmed_streams = _probe(trimmed, ready["ffprobe"])
        if len(trimmed_streams) != 1 or int(trimmed_streams[0].get("nb_frames", 0)) != frames:
            raise ValueError("Lemo Animi output could not be trimmed to the approved frame count")
        trimmed.replace(destination)
    elif native != destination.resolve():
        with native.open("rb") as source_stream, destination.open("xb") as dest_stream:
            shutil.copyfileobj(source_stream, dest_stream)
    with destination.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"status": "rendered", "style_id": style_id, "source_path": str(source), "frames": frames,
            "width": 1080, "height": 1920, "fps": 24, "native_output": str(native),
            "command": command, "renderer": "lemo-animi/film_template.py", "sha256": digest,
            "native_frames": native_frames, "native_hold": hold, "native_sha256": native_sha256,
            "trim_command": trim_command,
            "stdout": result.stdout, "stderr": result.stderr}
