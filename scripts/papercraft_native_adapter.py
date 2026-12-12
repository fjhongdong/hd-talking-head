"""Call the complete pinned Papercraft Skill and consume its actual native result."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys

if __name__ == '__main__' and Path(__file__).name == '<stdin>':
    bootstrap = argparse.ArgumentParser(add_help=False)
    bootstrap.add_argument('--skill-root', required=True, type=Path)
    SKILL = bootstrap.parse_known_args()[0].skill_root.resolve(strict=True)
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from package_paths import PACKAGE_ROOT
    SKILL = PACKAGE_ROOT
sys.path[:0] = [str(SKILL), str(SKILL / 'scripts')]

from adapter_kit import sha256_file as sha, validate_source_binding, ffprobe_json
from edit.hd.tools import contract_artifacts as artifacts
from motion_native_skill_adapter import (relative, path, descriptor, exact, task_source,
    approved_task, parent_input_facts, project_files, _inputs, _execution_job, _run_native_process)
from papercraft_render import check as check_runtime, identity, RENDERER_VERSION

PROJECT = SKILL
ENTRY = 'scripts/papercraft_native_adapter.py'
DEPENDENCY_ID = 'papercraft'
VERSION = '1.0.0'
COMMIT = '30e9aaff8aa244e2237f3ea8921952dcd2e8cda8'
SOURCE_SHA256 = '884ab13a9b8829c6964e66767f9a725125b6e07702cc710ad1e9f7d52ffff34b'


def source_root(project=PROJECT, *, dependency_id=DEPENDENCY_ID):
    if dependency_id != DEPENDENCY_ID:
        raise ValueError('Unknown Papercraft dependency')
    project = Path(project).resolve(strict=True)
    record_path = project / 'references/papercraft-native-source.json'
    if sha(record_path) != SOURCE_SHA256:
        raise ValueError('Papercraft source identity record changed')
    record = json.loads(record_path.read_bytes())
    if record['commit'] != COMMIT:
        raise ValueError('Papercraft upstream revision changed')
    root = path(project, record['source_root'])
    def verify(inventory):
        files = {p.relative_to(root).as_posix() for p in inventory if p.is_file() and not p.is_symlink()}
        links = {p.relative_to(root).as_posix(): str(p.readlink()) for p in inventory if p.is_symlink()}
        if files != set(record['files']) or links != record.get('symlinks', {}):
            raise ValueError('The complete unchanged Papercraft repository is required')
        for name, digest in record['files'].items():
            target = root / relative(name)
            if target.is_symlink() or sha(target) != digest:
                raise ValueError('Papercraft vendor source changed: ' + name)
    from native_result_reuse import source_unchanged
    return source_unchanged(project, ('papercraft', DEPENDENCY_ID), root, verify, records=(record_path,))


def load_template_catalog(project=PROJECT, *, dependency_id=DEPENDENCY_ID):
    source_root(project, dependency_id=dependency_id)
    catalog = json.loads((Path(project) / 'references/papercraft-template-catalog.json').read_bytes())
    if catalog['repository_commit'] != COMMIT:
        raise ValueError('Papercraft source and catalog must share one revision')
    return catalog['native_paths']


def describe_candidates(project=PROJECT):
    return load_template_catalog(project)


def _template(brief, project=PROJECT):
    rows = load_template_catalog(project)
    row = next((r for r in rows if r['template_id'] == 'papercraft/' + brief['template_id']), None)
    if row is None:
        raise ValueError('Unknown Papercraft scene')
    return row


def validate_brief(payload, *, dependency_id=DEPENDENCY_ID):
    brief = json.loads(payload)
    fields = {'schema_version', 'dependency_id', 'job_id', 'source_binding', 'composition', 'alpha',
        'canvas_transport', 'template_request', 'template_id', 'semantic_goal', 'transcript', 'word_anchors',
        'speech', 'materials', 'authorization', 'project_directory', 'result_record_path', 'task_source', 'native_options'}
    if (not isinstance(brief, dict) or set(brief) != fields or brief['schema_version'] != 2
            or dependency_id != DEPENDENCY_ID or brief['dependency_id'] != DEPENDENCY_ID
            or any(not isinstance(brief[k], str) or not brief[k].strip()
                   for k in ('job_id', 'template_id', 'semantic_goal', 'transcript'))
            or brief['template_id'] != 'popup-3d'
            or brief['canvas_transport'] != 'identity' or brief['native_options'] != []
            or type(brief['alpha']) is not bool):
        raise ValueError('Invalid Papercraft native task brief')
    task = brief['task_source']
    if (not isinstance(task, dict) or set(task) != {'semantic_row_id', 'quote', 'semantic', 'required_change', 'component_brief'}
            or any(not isinstance(v, str) or not v.strip() for v in task.values())
            or brief['semantic_goal'] != task['semantic']):
        raise ValueError('Papercraft requires its approved semantic task source')
    validate_source_binding(brief['source_binding'], 'Invalid Papercraft approved source clock')
    c = brief['composition']
    if (not isinstance(c, dict) or set(c) != {'width', 'height', 'fps', 'frames'}
            or (c['width'], c['height'], c['fps']) != (1080, 1920, 24)
            or type(c['frames']) is not int or c['frames'] < 1
            or abs((brief['source_binding']['end'] - brief['source_binding']['start']) * 24 - c['frames']) > 1e-6):
        raise ValueError('Papercraft requires the approved portrait 24fps integer-frame clock')
    req = brief['template_request']
    if (not isinstance(req, dict) or set(req) != {'semantic_family', 'information_units', 'numeric_values', 'numeric_scale'}
            or not isinstance(req['semantic_family'], str) or not req['semantic_family'].strip()
            or type(req['information_units']) is not int or req['information_units'] < 1
            or not isinstance(req['numeric_values'], list)
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in req['numeric_values'])
            or req['numeric_scale'] not in ({'linear', 'log'} if req['numeric_values'] else {'not_applicable'})):
        raise ValueError('Invalid Papercraft semantic/numeric input')
    if not isinstance(brief['materials'], list) or not isinstance(brief['authorization'], dict):
        raise ValueError('Papercraft requires actual material and resource authorization')
    if not isinstance(brief['word_anchors'], list) or not brief['word_anchors']:
        raise ValueError('Papercraft requires exact local word anchors')
    for word in brief['word_anchors']:
        if (not isinstance(word, dict) or set(word) != {'text', 'start', 'end'}
                or not isinstance(word['text'], str) or not word['text']
                or any(type(word[k]) not in (int, float) or not math.isfinite(word[k]) for k in ('start', 'end'))
                or not 0 <= word['start'] < word['end'] <= c['frames'] / 24):
            raise ValueError('Papercraft word anchors must use the exact scene local clock')
    if relative(brief['project_directory']).parts[0] != 'native-projects':
        raise ValueError('Papercraft authored project belongs in native-projects')
    result = relative(brief['result_record_path'])
    if result.parts[0] != 'native-inputs' or result.suffix != '.json':
        raise ValueError('Papercraft result belongs in a native-inputs JSON record')
    return brief


def validate_selected_inputs(job, director, treatment, *, dependency_id=None):
    from edit.hd.tools.visual_plan import _approved_artifact
    scenes = {(s.get('segment_id'), s.get('component_id')): s for s in treatment.get('scenes', [])}
    for segment in director.get('segments', []):
        for cid, binding in segment.get('bindings', {}).items():
            if binding.get('dependency_id') != DEPENDENCY_ID or dependency_id not in {None, DEPENDENCY_ID}:
                continue
            scene = scenes.get((segment['segment_id'], cid), {})
            if not isinstance(scene.get('brief_path'), str):
                raise ValueError('Selected Papercraft task requires its actual brief')
            brief_path = path(job.job_dir, scene['brief_path'])
            payload = brief_path.read_bytes(); brief = validate_brief(payload)
            expected = task_source(director, treatment, segment['segment_id'], cid)
            beats = [b for group in ('beats', 'overlay_beats')
                     for b in treatment['skill_selection'].get(group, [])
                     if (b['segment_id'], b['component_id']) == (segment['segment_id'], cid)]
            arroll = sha(_approved_artifact(job, 'edit_structure', '06-edit-structure/edited-aroll.mp4'))
            if (any(brief['task_source'].get(k) != expected.get(k) for k in ('semantic_row_id', 'quote', 'semantic'))
                    or not beats or brief['transcript'] != beats[0]['transcript']
                    or sha(brief_path) != binding.get('brief_sha256') or brief['job_id'] != job.job_id
                    or brief['source_binding'] != {'aroll_sha256': arroll, 'segment_id': segment['segment_id'],
                                                   'start': segment['start'], 'end': segment['end']}
                    or binding.get('template_id') != 'papercraft/' + brief['template_id']):
                raise ValueError('Papercraft selected inputs differ from approved meaning, source or clock')
            _template(brief); _inputs(job.job_dir, brief)


def native_task(job, recipe, component, brief_path, *, approved_task_source, defer_runtime=False):
    brief_path = Path(brief_path)
    brief = validate_brief(brief_path.read_bytes())
    row = _template(brief)
    if (brief['job_id'] != job.job_id or sha(brief_path) != component['brief_sha256']
            or any(brief['task_source'].get(k) != approved_task_source.get(k)
                   for k in ('semantic_row_id', 'quote', 'semantic'))):
        raise ValueError('Papercraft task differs from the confirmed parent binding')
    _inputs(job.job_dir, brief)
    runtime = ({'status': 'pending', 'check_argv': [sys.executable, str(PROJECT / ENTRY), '--probe']}
               if defer_runtime else check_runtime(PROJECT))
    return {'action': 'execute_native_skill', 'dependency_id': DEPENDENCY_ID, 'native_template': row,
        'native_integration': str(PROJECT / 'references/papercraft-integration.md'),
        'native_instructions': row['native_instructions'], 'native_options': [], 'task_source': brief['task_source'],
        'template_id': row['template_id'], 'skill_path': str(PROJECT / row['skill_path']),
        'job_dir': str(job.job_dir), 'brief_path': str(brief_path), 'brief_sha256': sha(brief_path),
        'project_directory': str(path(job.job_dir, brief['project_directory'])), 'runtime': runtime,
        'segment_id': recipe['segment_id'], 'component_id': component['component_id'],
        'requirements': {**brief['composition'], 'alpha': brief['alpha'], 'silent': True,
            'canvas_transport': 'identity', 'semantic_goal': brief['semantic_goal'],
            'transcript': brief['transcript'], 'word_anchors': brief['word_anchors'],
            'authorization': brief['authorization']},
        'speech': str(path(job.job_dir, brief['speech']['job_path'])),
        'speech_window': {'start': 0, 'end': brief['composition']['frames'] / 24},
        'source_binding': brief['source_binding'],
        'materials': [str(path(job.job_dir, r['job_path'])) for r in brief['materials']],
        'result_record_path': brief['result_record_path'],
        'next': ('Read the bundled Papercraft SKILL.md and references/papercraft-integration.md. '
                 'Author a new scene.js in the assigned project_directory using the original 3D paper kit. '
                 'Export build({THREE,kit,paper,motion,H,scene,camera,renderer,brief,alpha,seconds}) returning '
                 'a function of local time in seconds. Use approved word anchors for the action, contact and '
                 'outcome. Use actual portrait safe zones. For alpha isolate the subject on the clear canvas '
                 'with its own lighting, no backdrop, captions or parent panel. For B-roll use the provided '
                 'native harness, with the original lights, focus and camera clock. Do not copy the example, '
                 'download resources, or add any sound. Run execute_argv to render and publish this shot.'),
        'execute_argv': [sys.executable, str(PROJECT / ENTRY), '--execute', '--job-dir', str(job.job_dir),
                         '--brief', str(brief_path)]}


def probe(video, *, alpha=False):
    data = ffprobe_json(shutil.which('ffprobe') or 'ffprobe', video)
    streams = data['streams']
    if (len(streams) != 1 or streams[0].get('codec_type') != 'video'
            or streams[0].get('avg_frame_rate') != '24/1'
            or (streams[0].get('width'), streams[0].get('height')) != (1080, 1920)
            or (alpha and (streams[0].get('codec_name') != 'prores'
                           or not streams[0].get('pix_fmt', '').startswith('yuva')))
            or (not alpha and (streams[0].get('codec_name') != 'h264'
                               or streams[0].get('pix_fmt') != 'yuv420p'))):
        raise ValueError('Papercraft delivery must be silent portrait 24fps with its requested real codec')
    return {'width': 1080, 'height': 1920, 'fps': 24,
            'frames': int(streams[0].get('nb_read_frames') or streams[0]['nb_frames'])}


def actual_alpha(video):
    pixels = subprocess.check_output([shutil.which('ffmpeg') or 'ffmpeg', '-v', 'error', '-i', str(video),
        '-vf', 'alphaextract,scale=64:114', '-pix_fmt', 'gray', '-f', 'rawvideo', '-'], timeout=120)
    size = 64 * 114
    frames = [pixels[i:i + size] for i in range(0, len(pixels), size)]
    if not frames or any(len(f) != size for f in frames):
        raise ValueError('Cannot decode Papercraft alpha pixels')
    visible = [f for f in frames if max(f) > 240]
    if not visible or any(min(f) >= 10 for f in frames):
        raise ValueError('Papercraft alpha output contains an opaque full-frame background')
    return {'decoded_frames': len(frames), 'visible_frames': len(visible),
            'min_alpha': min(min(f) for f in frames), 'max_alpha': max(max(f) for f in frames)}


def _render_command(root, brief, brief_path):
    directory = path(root, brief['project_directory'])
    scene = directory / 'scene.js'
    output = directory / 'out' / ('native.mov' if brief['alpha'] else 'native.mp4')
    if (scene.resolve(strict=True) != scene or output.resolve() != output
            or any(p.is_symlink() for p in directory.rglob('*'))):
        raise ValueError('Papercraft requires local, non-linked scene.js and project files')
    argv = [sys.executable, '-B', str(PROJECT / 'scripts/papercraft_render.py'),
            '--scene', str(scene), '--brief', str(brief_path), '--output', str(output)]
    return directory, output, argv


def _dispatch(job_dir, brief_path):
    from edit.hd.tools.visual_confirmation import require_native_dispatch
    job = _execution_job(job_dir)
    root = Path(job_dir).resolve(strict=True)
    brief_path = Path(brief_path).resolve(strict=True)
    brief_path.relative_to(root)
    payload = brief_path.read_bytes()
    brief = validate_brief(payload)
    if brief['job_id'] != job.job_id:
        raise ValueError('Papercraft brief belongs to another Job')
    require_native_dispatch(job, DEPENDENCY_ID, brief_path, payload=payload)
    _template(brief)
    _inputs(root, brief)
    return root, brief_path, payload, brief


def capture_render(job_dir, brief_path, argv=None, *, native_preparations=None):
    if native_preparations is not None:
        raise ValueError('Papercraft uses the pinned offline runtime')
    root, brief_path, payload, brief = _dispatch(job_dir, brief_path)
    runtime = check_runtime(PROJECT)
    directory, output, command = _render_command(root, brief, brief_path)
    if argv is not None and argv != command:
        raise ValueError('Use the Papercraft render command for this exact scene')
    target = path(root, brief['result_record_path'])
    call_path = target.with_suffix('.render-call.json')
    if any(p.exists() for p in (output, target, call_path)):
        raise ValueError('Use a new Papercraft revision directory to preserve previous outputs')
    call = {'schema_version': 1, 'dependency_id': DEPENDENCY_ID, 'request_sha256': hashlib.sha256(payload).hexdigest(),
            'brief': descriptor(root, brief_path), 'upstream_commit': COMMIT, 'argv': command,
            'project_files': project_files(root, directory), 'renderer_version': RENDERER_VERSION,
            'runtime_identity': runtime['runtime_identity'], 'status': 'running', 'exit_code': None}
    call_path.parent.mkdir(parents=True, exist_ok=True)
    artifacts.write_json_artifact(call_path, call)
    try:
        rendered = _run_native_process(command, cwd=directory, env={**os.environ, **runtime['environment']})
        call.update(exit_code=rendered.returncode, stdout=rendered.stdout, stderr=rendered.stderr)
        if rendered.returncode:
            raise ValueError('Papercraft render failed: ' + (rendered.stdout + rendered.stderr)[-2000:])
        if call['project_files'] != project_files(root, directory) or brief_path.read_bytes() != payload:
            raise ValueError('Papercraft inputs changed during render')
        source_root()
        if probe(output, alpha=brief['alpha']) != brief['composition']:
            raise ValueError('Papercraft output does not match the approved frame clock')
        if brief['alpha']:
            call['decoded_alpha'] = actual_alpha(output)
        call.update(status='completed', media=descriptor(root, output))
    except BaseException as error:
        call.update(status='failed', error=str(error))
        raise
    finally:
        artifacts.write_json_artifact(call_path, call)
    return call_path


def _verify_call(root, brief, payload, call):
    _template(brief)
    brief_path = exact(root, call['brief'])
    directory, output, argv = _render_command(root, brief, brief_path)
    if (call.get('status') != 'completed' or call.get('exit_code') != 0 or call.get('argv') != argv
            or call.get('request_sha256') != hashlib.sha256(payload).hexdigest()
            or brief_path.read_bytes() != payload or call.get('upstream_commit') != COMMIT
            or call.get('dependency_id') != DEPENDENCY_ID or call.get('renderer_version') != RENDERER_VERSION
            or call.get('runtime_identity') != identity(PROJECT)
            or call.get('project_files') != project_files(root, directory)
            or exact(root, call['media']) != output or probe(output, alpha=brief['alpha']) != brief['composition']
            or (brief['alpha'] and actual_alpha(output) != call.get('decoded_alpha'))):
        raise ValueError('Papercraft execution does not match the approved scene, source, clock or output')


def publish_completed(job_dir, brief_path, call_path, *, native_usage=None):
    if native_usage is not None:
        raise ValueError('Papercraft has a single native scene entry')
    root, brief_path, payload, brief = _dispatch(job_dir, brief_path)
    target = path(root, brief['result_record_path'])
    if Path(call_path).resolve(strict=True) != target.with_suffix('.render-call.json'):
        raise ValueError('Use the Papercraft call recorded for this scene')
    call = json.loads(Path(call_path).read_bytes())
    _verify_call(root, brief, payload, call)
    if target.exists():
        raise ValueError('Preserve completed Papercraft result and use a new revision')
    result = {'schema_version': 3, 'status': 'completed', 'dependency_id': DEPENDENCY_ID,
        'job_id': brief['job_id'], 'template_id': brief['template_id'], 'request_sha256': hashlib.sha256(payload).hexdigest(),
        'media': call['media'], 'media_probe': brief['composition'], 'alpha': brief['alpha'],
        'renderer_version': RENDERER_VERSION, 'render_call': descriptor(root, call_path)}
    artifacts.write_json_artifact(target, result)
    return target


def inspect_result(job_dir, payload, *, record_bytes=None):
    from native_result_reuse import inspect_unchanged
    brief = validate_brief(payload); source_root()
    data = record_bytes if record_bytes is not None else path(job_dir, brief['result_record_path']).read_bytes()
    return inspect_unchanged(PROJECT, job_dir, payload, data, brief, _inspect_result,
                             source_identity=('papercraft', DEPENDENCY_ID))


def _inspect_result(job_dir, payload, data):
    brief = validate_brief(payload); _inputs(job_dir, brief)
    result = json.loads(data)
    expected = {'schema_version': 3, 'status': 'completed', 'dependency_id': DEPENDENCY_ID,
        'job_id': brief['job_id'], 'template_id': brief['template_id'],
        'request_sha256': hashlib.sha256(payload).hexdigest(), 'media_probe': brief['composition'],
        'alpha': brief['alpha'], 'renderer_version': RENDERER_VERSION}
    if any(result.get(k) != v for k, v in expected.items()):
        raise ValueError('Papercraft result differs from its request')
    call = json.loads(exact(job_dir, result['render_call']).read_bytes())
    _verify_call(Path(job_dir).resolve(strict=True), brief, payload, call)
    if result['media'] != call['media']:
        raise ValueError('Papercraft result differs from its actual rendered media')
    return result


def load_result(job_dir, payload, *, expected_record, expected_renderer_version):
    brief = validate_brief(payload)
    if (not isinstance(expected_record, dict) or set(expected_record) != {'path', 'sha256', 'bytes'}
            or expected_record['path'] != brief['result_record_path']):
        raise ValueError('Approved Papercraft result descriptor is required')
    data = path(job_dir, expected_record['path']).read_bytes()
    if len(data) != expected_record['bytes'] or hashlib.sha256(data).hexdigest() != expected_record['sha256']:
        raise ValueError('Papercraft result changed after approval')
    result = inspect_result(job_dir, payload, record_bytes=data)
    if result['renderer_version'] != expected_renderer_version:
        raise ValueError('Papercraft renderer changed after approval')
    return result


def create_adapter(project_root, python_executable, brief_loader, *, dependency_id=DEPENDENCY_ID, renderer_version=None):
    from edit.hd.tools.broll_component_executor import ReferenceProcessAdapter, ReferenceProcessMedia
    project = Path(project_root).resolve(strict=True)
    source_root(project, dependency_id=dependency_id); check_runtime(project, mode='reuse')
    renderer_version = renderer_version or RENDERER_VERSION
    entry_sha = sha(SKILL / ENTRY)
    launcher = Path(python_executable).absolute()
    launcher = launcher.parent.resolve(strict=True) / launcher.name
    def guard(job, recipe, component):
        from edit.hd.tools import visual_canary
        payload = brief_loader(job, recipe, component); brief = validate_brief(payload)
        plan = visual_canary.load_approved_visual_plan(job)
        segment = next(s for s in plan['segments'] if s['segment_id'] == recipe['segment_id'])
        source = visual_canary.approved_aroll_record(job, plan)
        if (json.loads(json.dumps(recipe)) != segment['shot_recipe'] or brief['job_id'] != job.job_id
                or brief['source_binding'] != {'aroll_sha256': source['sha256'], 'segment_id': segment['segment_id'],
                                               'start': segment['start'], 'end': segment['end']}
                or brief['template_request'] != json.loads(json.dumps(component['invocation_record']['template_request']))
                or component['template_id'] != 'papercraft/' + brief['template_id']
                or component['source_sha256'] != entry_sha or sha(SKILL / ENTRY) != entry_sha
                or component['renderer_version'] != renderer_version
                or component['render_window'].get('start_frame') != 0
                or component['render_window'].get('end_frame') != brief['composition']['frames']
                or component['artifact_contract'] != {'width': 1080, 'height': 1920, 'fps': 24, 'alpha': brief['alpha']}):
            raise ValueError('Papercraft differs from the approved Job, recipe or clock')
        _template(brief, project); _inputs(job.job_dir, brief)
        return payload
    def media(job, recipe, component, payload):
        from edit.hd.tools.visual_confirmation import native_result_descriptor
        expected = native_result_descriptor(job, recipe['segment_id'], component['component_id'], hashlib.sha256(payload).hexdigest())
        result = load_result(job.job_dir, payload, expected_record=expected, expected_renderer_version=renderer_version)
        rows = [{'job_path': expected['path'], 'sha256': expected['sha256']}, result['media']]
        return tuple(ReferenceProcessMedia('motion-' + hashlib.sha256(r['job_path'].encode()).hexdigest()[:32],
            r['job_path'], r['sha256']) for r in rows)
    return ReferenceProcessAdapter(adapter_id='papercraft-native-skill-v1', dependency_id=DEPENDENCY_ID,
        approved_executor='reference_adapter', dependency_root=SKILL, entrypoint=ENTRY,
        entrypoint_sha256=entry_sha, producer_version=VERSION, primary_renderer='HTMLCanvas',
        renderer_version=renderer_version, artifact_media_type='video', launcher=launcher,
        launcher_sha256=sha(launcher), self_contained_wrapper=True, brief_loader=guard,
        media_loader=media, timeout_seconds=120,
        argv_template=('{launcher}', '{entrypoint}', '--skill-root', str(SKILL), '--dependency-id', DEPENDENCY_ID,
                       '--brief', '{brief_path}', '--media-manifest', '{media_manifest_fd}', '--output', '{output_path}'))


def create_binding(adapter, brief_bytes):
    brief = validate_brief(brief_bytes)
    digest = hashlib.sha256(brief_bytes).hexdigest()
    return {'producer_type': 'dependency', 'dependency_id': DEPENDENCY_ID, 'entrypoint': ENTRY,
        'producer_version': VERSION, 'primary_renderer': 'HTMLCanvas', 'renderer_version': adapter.renderer_version,
        'template_origin': 'custom_fallback', 'template_id': 'papercraft/' + brief['template_id'],
        'template_version': VERSION, 'adaptation_level': 'structural',
        'verification_id': hashlib.sha256((adapter.entrypoint_sha256 + digest).encode()).hexdigest(),
        'source_entrypoint': ENTRY, 'source_sha256': adapter.entrypoint_sha256,
        'semantic_families': [brief['template_request']['semantic_family']],
        'capacity': {'min_units': 1, 'max_units': brief['template_request']['information_units']},
        'brief_sha256': digest, 'invocation_record': {'argv': [str(adapter.launcher), ENTRY, '--dependency-id', DEPENDENCY_ID],
        'status': 'planned', 'exit_code': None, 'template_request': brief['template_request']}}


def create_artifact_probe(*, ffprobe_executable):
    from edit.hd.tools.material_adapter import create_artifact_probe as factory
    return factory(ffprobe_executable=ffprobe_executable)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skill-root', type=Path)
    parser.add_argument('--project-root', type=Path, default=PROJECT)
    parser.add_argument('--dependency-id', default=DEPENDENCY_ID, choices=[DEPENDENCY_ID])
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--probe', action='store_true')
    parser.add_argument('--brief', type=Path); parser.add_argument('--job-dir', type=Path, default=os.environ.get('BROLL_JOB_DIR'))
    parser.add_argument('--capture-render', action='store_true'); parser.add_argument('--argv-json')
    parser.add_argument('--publish', action='store_true'); parser.add_argument('--call', type=Path)
    parser.add_argument('--media-manifest', type=Path); parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.probe:
        source_root(args.project_root); check_runtime(args.project_root)
        print(json.dumps({'schema_version': 1, 'dependency_id': DEPENDENCY_ID, 'entrypoint': ENTRY,
            'producer_version': VERSION, 'adapter_identity': {'adapter_type': 'ReferenceProcessAdapter',
            'approved_executor': 'reference_adapter', 'primary_renderer': 'HTMLCanvas'}}))
    elif args.execute:
        call = capture_render(args.job_dir, args.brief)
        print(publish_completed(args.job_dir, args.brief, call))
    elif args.capture_render:
        print(capture_render(args.job_dir, args.brief, json.loads(args.argv_json) if args.argv_json else None))
    elif args.publish:
        print(publish_completed(args.job_dir, args.brief, args.call))
    else:
        job = _execution_job(args.job_dir)
        payload = args.brief.read_bytes(); brief = validate_brief(payload)
        if brief['job_id'] != job.job_id:
            raise ValueError('Papercraft brief belongs to another Job')
        manifest = json.loads(args.media_manifest.read_bytes())
        if manifest['brief_sha256'] != hashlib.sha256(payload).hexdigest():
            raise ValueError('Frozen Papercraft request changed')
        files = {r['media_ref']: r for r in manifest['media']}
        def read(name):
            ref = files['motion-' + hashlib.sha256(name.encode()).hexdigest()[:32]]
            data = Path('/dev/fd/' + str(ref['fd'])).read_bytes()
            if hashlib.sha256(data).hexdigest() != ref['sha256'] or len(data) != ref['byte_length']:
                raise ValueError('Frozen Papercraft input changed')
            return data
        result = json.loads(read(brief['result_record_path']))
        if (result['request_sha256'] != hashlib.sha256(payload).hexdigest() or result['status'] != 'completed'
                or result['dependency_id'] != DEPENDENCY_ID or result['alpha'] != brief['alpha']
                or result['media_probe'] != brief['composition'] or result['renderer_version'] != RENDERER_VERSION):
            raise ValueError('Frozen Papercraft result changed')
        video = read(result['media']['job_path'])
        if hashlib.sha256(video).hexdigest() != result['media']['sha256'] or len(video) != result['media']['byte_count']:
            raise ValueError('Frozen Papercraft media changed')
        args.output.write_bytes(video)
        print(json.dumps({'dependency_id': DEPENDENCY_ID, 'template_id': brief['template_id'], 'output_sha256': sha(args.output)}))


if __name__ == '__main__':
    main()
