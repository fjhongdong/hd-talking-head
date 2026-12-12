"""Invoke whole pinned native motion Skills and consume their completed outputs.

Creative work belongs to the original Skill. This bridge passes a task, verifies
its original renderer execution, and binds that actual result to the Job.
"""
from __future__ import annotations
import argparse
import hashlib
import functools
import http.server
import threading
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
from urllib.parse import quote, unquote, urlsplit

if __name__ == '__main__' and Path(__file__).name == '<stdin>':
    bootstrap = argparse.ArgumentParser(add_help=False)
    bootstrap.add_argument('--skill-root', required=True, type=Path)
    SKILL = bootstrap.parse_known_args()[0].skill_root.resolve(strict=True)
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from package_paths import PACKAGE_ROOT
    SKILL = PACKAGE_ROOT
PROJECT = SKILL
sys.path[:0] = [str(PROJECT), str(SKILL / 'scripts')]
from adapter_kit import sha256_file as sha, validate_source_binding
from edit.hd.tools import contract_artifacts as artifacts

ENTRY = 'scripts/motion_native_skill_adapter.py'
VERSION = '2.0.0'
SOURCES = {
    'barty-motion-graphics': ('barty-motion', '3d83d987d658601d8a1269eb691622bdcd427335',
                              '44ab2c8d4ddab4385a685d293bfa88b067ddabfe90046bb69c2c06c99a6beef9'),
    'bang-motion': ('bang-motion', 'c1aa65e921c970d858705fcb4a53a8294d1a4131',
                    '6a102e77afea48c6506b517cac5963039a17d2666b9305ab85d63d7ca48ae8c2'),
}
SOURCES.update({
    'huashu-art-motion': ('huashu-art-motion', 'ca7faa69ef7fd4e811a097ed4363d04810767157',
                          '10510799aa6c0dd703073c081bd807b3ad85330a89968f465ff9c7ef319de753'),
    'mg-styles-15': ('mg-styles-15', '3164c24e188899fd79b155124cfa7eefc7a906e9',
                     'ff5a90e26ff06faf97cbce87f427ccfac3411965cbd437cf187065438d36978a'),
    'video-shotcraft': ('video-shotcraft', '1152363da5c824b32dba6d8a2ef7f935b677e445',
                        'a525b45874924e0e00a550e00e8071de3aebf3fbd01990e9c7382256625f3a2e'),
    'bb-video': ('bb-video', '0b6e90e20cac5d64d55049dbc618abf9b3f87481',
                 '56e29dce54c4e11f187ff97858c326a47e4216234f4c53e5af3bb5e02c944cf7'),
    'cinecode': ('cinecode', 'c8a3e7552699360a2b0142c9620882af2069eedb',
                 'b379d9ac442f32f4edd8b1f788802146b12baef39a0ae19d96c3a19996916f54'),
})

def primary_renderer(dependency_id):
    return 'Remotion' if dependency_id == 'video-shotcraft' else 'HTMLCanvas'


def _execution_job(job_dir):
    from edit.hd.tools.startup import require_job_directory_identity
    return require_job_directory_identity(job_dir, project_root=PROJECT)


BARTY_TEMPLATES = {'motion-broll', 'explainer-default', 'explainer-engaging', 'explainer-high-energy'}
CINECODE_BROWSER_FLAGS = ('--proxy-server=http://127.0.0.1:9 '
                          '--proxy-bypass-list=<-loopback> --disable-background-networking')


def relative(value):
    if (not isinstance(value, str) or not value or '\\' in value or Path(value).is_absolute()
            or '..' in Path(value).parts or Path(value).as_posix() != value):
        raise ValueError('Native motion requires a canonical relative path')
    return Path(value)


def path(root, value):
    root = Path(root).resolve(strict=True)
    target = root / relative(value)
    if not target.resolve().is_relative_to(root):
        raise ValueError('Native motion path escapes its root')
    return target


def descriptor(root, target):
    target = Path(target).resolve(strict=True)
    return {'job_path': target.relative_to(Path(root).resolve(strict=True)).as_posix(),
            'sha256': sha(target), 'byte_count': target.stat().st_size}


def exact(root, record, *, input_fact=False):
    if (not isinstance(record, dict) or set(record) != {'job_path', 'sha256', 'byte_count'}
            or not re.fullmatch('[a-f0-9]{64}', str(record['sha256']))
            or type(record['byte_count']) is not int or record['byte_count'] < 1):
        raise ValueError('Invalid native motion file descriptor')
    target = path(root, record['job_path'])
    def digest():
        if input_fact:
            from native_result_reuse import input_hashes
            return input_hashes(1, lambda: sha(target))
        return sha(target)
    if target.stat().st_size != record['byte_count'] or digest() != record['sha256']:
        raise ValueError('Native motion input, source or result changed: ' + record['job_path'])
    return target


def source_root(project=PROJECT, *, dependency_id):
    if dependency_id not in SOURCES:
        raise ValueError('Unknown native motion dependency')
    name, commit, digest = SOURCES[dependency_id]
    project = Path(project).resolve(strict=True)
    record_path = project / 'references' / (name + '-native-source.json')
    record_bytes = record_path.read_bytes()
    if hashlib.sha256(record_bytes).hexdigest() != digest:
        raise ValueError('Native motion source identity record changed')
    record = json.loads(record_bytes)
    if record['commit'] != commit:
        raise ValueError('Native motion source revision changed')
    root = path(project, record['source_root'])
    def verify(inventory):
        actual = {p.relative_to(root).as_posix() for p in inventory if p.is_file() and not p.is_symlink()}
        links = {p.relative_to(root).as_posix(): str(p.readlink()) for p in inventory if p.is_symlink()}
        if links != record.get('symlinks', {}) or any(not (root / name).resolve().is_relative_to(root) for name in links):
            raise ValueError('Complete native motion source symlinks changed')
        if actual != set(record['files']):
            raise ValueError('Complete unmodified native motion source is required')
        for name, expected in record['files'].items():
            item = root / relative(name)
            if item.is_symlink() or sha(item) != expected:
                raise ValueError('Native motion source changed: ' + name)
    from native_result_reuse import source_unchanged
    return source_unchanged(project, ('motion', dependency_id), root, verify, records=(record_path,))


def load_template_catalog(project=PROJECT, *, dependency_id):
    source_root(project, dependency_id=dependency_id)
    if dependency_id == 'cinecode':
        from scripts.cinecode_catalog import load_template_catalog as load_cinecode_catalog
        return load_cinecode_catalog(project)
    name = SOURCES[dependency_id][0]
    catalog = json.loads((Path(project) / 'references' /
                          (name + '-template-catalog.json')).read_bytes())
    if 'native_paths' in catalog:
        return catalog['native_paths']
    return [{'candidate_id': identity, **row} for identity, row in catalog['execution'].items()]


def _selected_template(brief, rows):
    dependency = brief['dependency_id']
    identity = dependency + ':' + dependency + '/' + brief['template_id']
    selected = next((row for row in rows if row['candidate_id'] == identity), None)
    if selected is None:
        raise ValueError('Unknown original native motion template')
    return selected


def _template(brief, project=PROJECT):
    dependency = brief['dependency_id']
    rows = load_template_catalog(project, dependency_id=dependency)
    selected = _selected_template(brief, rows)
    if selected.get('production_eligible') is False:
        raise ValueError('This native route is outside the current qualified portrait output: ' + brief['template_id'])
    duration = brief['composition']['frames'] / brief['composition']['fps']
    if ((selected.get('min_duration_seconds') is not None and duration < selected['min_duration_seconds'])
            or (selected.get('max_duration_seconds') is not None and duration > selected['max_duration_seconds'])):
        raise ValueError('Native motion clock is outside the explicitly declared original template duration')
    if dependency == 'barty-motion-graphics' and brief['template_id'] not in BARTY_TEMPLATES:
        raise ValueError('Unknown original Barty workflow')
    groups = {row['candidate_id'].split('/')[-1]: row.get('native_template_group') for row in rows}
    if dependency == 'huashu-art-motion':
        from huashu_motion_adapter import native_templates
        original = native_templates(project)
        choice = original.get(brief['template_id'])
        if (choice is None or any(option not in original for option in brief['native_options'])
                or selected.get('alpha') != choice['alpha']
                or selected.get('native_state') != choice['state']
                or selected.get('grammar') != choice.get('grammar')
                or (brief['alpha'] and not choice['alpha'])):
            raise ValueError('Huashu selected route, options or alpha differ from its original Skill')
        eligible = {row['template_id'] for row in rows if row.get('production_eligible') is not False}
        if any(option not in eligible for option in brief['native_options']):
            raise ValueError('Huashu native options are outside the current qualified portrait output')
        return source_root(project, dependency_id=dependency)
    if dependency == 'bb-video':
        if any(option not in selected['native_option_ids'] for option in brief['native_options']):
            raise ValueError('Unknown original BB Video workflow option')
        if len(brief['native_options']) > 1:
            raise ValueError('BB Video requires one native workflow for the selected style')
        return source_root(project, dependency_id=dependency)
    if dependency == 'cinecode':
        return source_root(project, dependency_id=dependency)
    if dependency == 'video-shotcraft':
        if any(option not in {style['key'] for style in selected.get('styles', [])} for option in brief['native_options']):
            raise ValueError('Unknown selected native Shotcraft style variant')
        if selected['native_role'] not in {'scene', 'product_promo'}:
            raise ValueError('Shotcraft component requires real main content and cannot be the primary B-roll template')
        broll_variants = selected.get('broll_variant_keys')
        if broll_variants is not None and not set(brief['native_options']).intersection(broll_variants):
            raise ValueError('Shotcraft primary B-roll requires an explicitly selected narrative variant')
        _check_native_timing(selected, brief['native_options'], duration)
        return source_root(project, dependency_id=dependency)
    if any(option not in groups for option in brief['native_options']):
        raise ValueError('Unknown original native motion option')
    narrative = [identity for identity in [brief['template_id'], *brief['native_options']]
                 if groups[identity] in {'opener', 'explainer'}]
    if narrative and brief['template_id'] != narrative[0]:
        raise ValueError('The selected native narrative workflow must remain the primary template')
    return source_root(project, dependency_id=dependency)


def _check_native_timing(selected, variants, duration):
    from edit.hd.tools.broll_skill_selection import native_timing_minimum
    minimum = native_timing_minimum(selected, variant_keys=variants or None)
    if duration + 1e-6 < minimum:
        raise ValueError('Native motion clock cannot fit the original required action and hold budget')


def parent_input_facts(brief):
    """Keep presentation options outside the parent input comparison."""
    return {key: brief[key] for key in ('transcript', 'semantic_goal', 'task_source',
            'word_anchors', 'speech', 'source_binding', 'materials', 'authorization') if key in brief}


def validate_brief(payload, *, dependency_id=None):
    brief = json.loads(payload)
    required = {'schema_version', 'dependency_id', 'job_id', 'source_binding', 'composition', 'alpha',
                'canvas_transport', 'template_request', 'template_id', 'semantic_goal', 'transcript', 'word_anchors',
                'speech', 'materials', 'authorization', 'project_directory', 'result_record_path',
                'task_source', 'native_options'}
    if isinstance(brief, dict) and brief.get('dependency_id') == 'cinecode':
        from scripts.cinecode_catalog import MATERIAL_BRANCHES
        branches = MATERIAL_BRANCHES.get(brief.get('template_id')) if isinstance(brief.get('template_id'), str) else None
        if branches:
            if brief.get('cinecode_material_branch') not in branches:
                raise ValueError('Select an original CineCode material branch for this template')
            required.add('cinecode_material_branch')
    if (not isinstance(brief, dict) or set(brief) != required or brief['schema_version'] != 2
            or brief['dependency_id'] not in SOURCES
            or (dependency_id is not None and brief['dependency_id'] != dependency_id)
            or any(not isinstance(brief[k], str) or not brief[k].strip()
                   for k in ('job_id', 'template_id', 'semantic_goal', 'transcript'))
            or not re.fullmatch('[a-z0-9][a-z0-9-]{0,63}', brief['template_id'])):
        raise ValueError('Invalid native motion task brief')
    task = brief['task_source']
    if (not isinstance(task, dict) or set(task) != {'semantic_row_id', 'quote', 'semantic', 'required_change', 'component_brief'}
            or any(not isinstance(value, str) or not value.strip() for value in task.values())
            or brief['semantic_goal'] != task['semantic']):
        raise ValueError('Native motion requires its approved semantic task source')
    options = brief['native_options']
    if (not isinstance(options, list) or any(not isinstance(v, str) or not re.fullmatch('[a-z][a-z0-9-]{0,63}', v) for v in options)
            or len(options) != len(set(options))
            or (brief['dependency_id'] != 'video-shotcraft' and brief['template_id'] in options)
            or (brief['dependency_id'] not in {'bang-motion', 'video-shotcraft', 'bb-video', 'huashu-art-motion'} and options)):
        raise ValueError('Invalid original native motion options')
    if brief['canvas_transport'] != ('quarter_turn_cw' if brief['dependency_id'] == 'bang-motion' else 'identity'):
        raise ValueError('Invalid native canvas transport')
    validate_source_binding(brief['source_binding'], 'Invalid native motion source clock')
    c = brief['composition']
    if (not isinstance(c, dict) or set(c) != {'width', 'height', 'fps', 'frames'}
            or (c['width'], c['height'], c['fps']) != (1080, 1920, 24)
            or type(c['frames']) is not int or c['frames'] < 1
            or abs((brief['source_binding']['end'] - brief['source_binding']['start']) * 24 - c['frames']) > 1e-6):
        raise ValueError('Native motion requires the exact approved portrait 24fps clock')
    if brief['dependency_id'] == 'huashu-art-motion':
        from huashu_motion_adapter import native_templates
        native_alpha = native_templates(PROJECT).get(brief['template_id'], {}).get('alpha', False)
        if type(brief['alpha']) is not bool or (brief['alpha'] and not native_alpha):
            raise ValueError('Only Huashu original grammar alpha paths support transparent ProRes output')
    elif type(brief['alpha']) is not bool or (brief['alpha'] and
            (brief['dependency_id'] != 'barty-motion-graphics' or brief['template_id'] != 'motion-broll')):
        raise ValueError('Only original Barty motion-broll supports transparent ProRes output')
    request = brief['template_request']
    if (not isinstance(request, dict) or set(request) != {'semantic_family', 'information_units', 'numeric_values', 'numeric_scale'}
            or not isinstance(request['semantic_family'], str) or not request['semantic_family'].strip()
            or type(request['information_units']) is not int or request['information_units'] < 1
            or not isinstance(request['numeric_values'], list)
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in request['numeric_values'])
            or request['numeric_scale'] not in ({'linear', 'log'} if request['numeric_values'] else {'not_applicable'})):
        raise ValueError('Invalid native motion semantic or numeric input')
    if (not isinstance(brief['materials'], list) or not isinstance(brief['authorization'], dict)
            or not isinstance(brief['word_anchors'], list) or not brief['word_anchors']):
        raise ValueError('Native motion requires real inputs, word times and resource authorization')
    if brief.get('cinecode_material_branch') not in (None, 'drawn') and not brief['materials']:
        raise ValueError('The selected CineCode material branch requires approved materials')
    for word in brief['word_anchors']:
        if (not isinstance(word, dict) or set(word) != {'text', 'start', 'end'}
                or not isinstance(word['text'], str) or not word['text']
                or any(type(word[k]) not in (int, float) or not math.isfinite(word[k]) for k in ('start', 'end'))
                or not 0 <= word['start'] < word['end'] <= c['frames'] / 24):
            raise ValueError('Native motion word anchors must use the scene local clock')
    if relative(brief['project_directory']).parts[0] != 'native-projects':
        raise ValueError('Native motion project must be separate from user inputs')
    result = relative(brief['result_record_path'])
    if result.parts[0] != 'native-inputs' or result.suffix != '.json':
        raise ValueError('Native motion result must be a native-inputs JSON record')
    return brief


def task_source(director, treatment, segment_id, component_id):
    """Derive the task from the parent semantic row, never from a self-certified brief."""
    key = (segment_id, component_id)
    rows = [row for group in ('overlay', 'broll') for row in treatment.get('semantic_lists', {}).get(group, [])
            if any((ref.get('segment_id'), ref.get('component_id')) == key
                   for ref in row.get('components', []))]
    beats = [beat for group in ('beats', 'overlay_beats')
             for beat in treatment.get('skill_selection', {}).get(group, [])
             if (beat.get('segment_id'), beat.get('component_id')) == (segment_id, component_id)]
    components = [component for segment in director['segments'] if segment['segment_id'] == segment_id
                  for component in segment['visual_strategy']['components'] if component['component_id'] == component_id]
    if len(rows) != 1 or len(beats) != 1 or len(components) != 1:
        raise ValueError('Native motion requires one actual parent semantic row and beat')
    row, beat, component = rows[0], beats[0], components[0]
    if (beat.get('semantic_row_id') != row['row_id']
            or ('component_brief' in beat and beat['component_brief'] != component['brief'])):
        raise ValueError('Native motion task differs from the selected parent component')
    return {'semantic_row_id': row['row_id'], 'quote': row['quote'], 'semantic': row['semantic'],
            'required_change': beat['required_change'], 'component_brief': component['brief']}


def approved_task(brief):
    """Execution locations may change before result approval; the creative request may not."""
    return {key: value for key, value in brief.items() if key not in {'project_directory', 'result_record_path'}}


def _inputs(root, brief):
    from native_result_reuse import inspect_inputs
    inspect_inputs(PROJECT, root, brief, _check_inputs)
    if (brief['dependency_id'], brief['template_id']) == ('cinecode', 'variety-captions'):
        return _cinecode_caption_material(root, brief)


def _check_inputs(root, brief):
    from native_result_reuse import input_probe
    records = [brief['speech'], *brief['materials']]
    for record in records:
        exact(root, record, input_fact=True)
    data = json.loads(input_probe(lambda: subprocess.check_output([shutil.which('ffprobe') or 'ffprobe', '-v', 'error',
        '-show_streams', '-show_format', '-of', 'json', str(path(root, brief['speech']['job_path']))], text=True)))
    if (len(data['streams']) != 1 or data['streams'][0].get('codec_type') != 'audio'
            or abs(float(data['format']['duration']) - brief['composition']['frames'] / 24) > 1 / 24):
        raise ValueError('Native motion speech must be the approved scene audio clip')


def _cinecode_caption_material(root, brief):
    from native_result_reuse import input_probe
    branch = brief['cinecode_material_branch']
    if branch == 'drawn':
        return set()
    ffprobe = shutil.which('ffprobe') or 'ffprobe'
    matching = set()
    still_formats = {'apng', 'avif', 'heif', 'image2', 'image2pipe', 'jpeg_pipe', 'png_pipe',
                     'webp_pipe', 'bmp_pipe', 'tiff_pipe', 'gif', 'gif_pipe'}
    for record in brief['materials']:
        material = path(root, record['job_path'])
        probe = input_probe(lambda: subprocess.run([ffprobe, '-v', 'error', '-select_streams', 'V',
            '-show_entries', 'stream=codec_type,width,height,duration:format=duration,format_name',
            '-of', 'json', str(material)],
            capture_output=True, text=True, timeout=15))
        if probe.returncode:
            continue
        media = json.loads(probe.stdout)
        info = media.get('format', {})
        still = bool(still_formats.intersection(info.get('format_name', '').split(','))) or material.suffix.lower() == '.avif'
        for stream in media['streams']:
            if stream.get('codec_type') != 'video' or min(stream.get('width', 0), stream.get('height', 0)) < 1:
                continue
            duration = stream.get('duration') or info.get('duration')
            if duration == 'N/A':
                duration = info.get('duration')
            if (branch == 'photo' and still
                    or branch == 'video' and not still and duration not in {None, 'N/A'} and float(duration) > 0):
                matching.add((record['sha256'], record['byte_count']))
    if not matching:
        raise ValueError('CineCode variety-captions requires actual approved ' + branch + ' material')
    return matching


def _verify_cinecode_caption_material(brief, loaded, materials):
    branch = brief['cinecode_material_branch']
    if branch == 'drawn':
        return
    destination = 'image' if branch == 'photo' else 'video'
    if not any(destination in item['destinations'] and
               (item['file']['sha256'], item['file']['byte_count']) in materials for item in loaded):
        raise ValueError('CineCode variety-captions must load a local copy of its approved ' + branch + ' material')


def check_selected_template_dependencies(job, director, treatment):
    """Run selected-only preparation gates even for planned future inputs."""
    from motion_native_runtime import prepare_template_dependencies
    scenes = {(row.get('segment_id'), row.get('component_id')): row for row in treatment.get('scenes', [])}
    for segment in director.get('segments', []):
        for cid, binding in segment.get('bindings', {}).items():
            if (binding.get('dependency_id'), binding.get('template_id')) != ('mg-styles-15', 'mg-styles-15/3d-render'):
                continue
            scene = scenes.get((segment['segment_id'], cid), {})
            relative_brief = scene.get('brief_path')
            if isinstance(relative_brief, str) and path(job.job_dir, relative_brief).is_file():
                brief_path = path(job.job_dir, relative_brief)
                payload = brief_path.read_bytes(); brief = validate_brief(payload, dependency_id='mg-styles-15')
                if sha(brief_path) != binding.get('brief_sha256') or brief['template_id'] != '3d-render':
                    raise ValueError('Selected native 3D task differs from its actual binding')
                if path(job.job_dir, brief['result_record_path']).is_file():
                    inspect_result(job.job_dir, payload)
                    continue
            prepare_template_dependencies(PROJECT, dependency_id='mg-styles-15', template_id='3d-render')


def validate_selected_inputs(job, director, treatment, *, dependency_id=None):
    from edit.hd.tools.visual_plan import _approved_artifact
    scenes = {(s.get('segment_id'), s.get('component_id')): s for s in treatment.get('scenes', [])}
    for segment in director.get('segments', []):
        for cid, binding in segment.get('bindings', {}).items():
            dependency = binding.get('dependency_id')
            if dependency not in SOURCES or (dependency_id is not None and dependency != dependency_id):
                continue
            scene = scenes.get((segment['segment_id'], cid), {})
            if not isinstance(scene.get('brief_path'), str):
                raise ValueError('Selected native motion requires its existing task brief')
            payload = path(job.job_dir, scene['brief_path']).read_bytes()
            brief = validate_brief(payload, dependency_id=dependency)
            expected_task = task_source(director, treatment, segment['segment_id'], cid)
            beats = [beat for group in ('beats', 'overlay_beats')
                     for beat in treatment['skill_selection'].get(group, [])
                     if (beat['segment_id'], beat['component_id']) == (segment['segment_id'], cid)]
            if (any(brief['task_source'].get(field) != expected_task.get(field)
                    for field in ('semantic_row_id', 'quote', 'semantic'))
                    or brief['transcript'] != beats[0]['transcript']):
                raise ValueError('Native motion task must derive from the approved parent semantic row')
            approved = sha(_approved_artifact(job, 'edit_structure', '06-edit-structure/edited-aroll.mp4'))
            if (hashlib.sha256(payload).hexdigest() != binding.get('brief_sha256') or brief['job_id'] != job.job_id
                    or brief['source_binding'] != {'aroll_sha256': approved, 'segment_id': segment['segment_id'],
                                                   'start': segment['start'], 'end': segment['end']}
                    or binding.get('template_id') != dependency + '/' + brief['template_id']):
                raise ValueError('Native motion selected inputs differ from approved source, template or clock')
            _template(brief)
            _inputs(job.job_dir, brief)


def native_task(job, recipe, component, brief_path, *, approved_task_source, defer_runtime=False):
    brief_path = Path(brief_path)
    brief = validate_brief(brief_path.read_bytes())
    root = _template(brief)
    if defer_runtime:
        command = [sys.executable, str(PROJECT / 'scripts/motion_native_runtime.py'),
                   '--project-root', str(PROJECT), '--dependency-id', brief['dependency_id']]
        runtime = {'status': 'pending', 'prepare_argv': command, 'check_argv': [*command, '--check']}
        selected = [*command, '--template-id', brief['template_id']]
        preparation_runtime = {'status': 'pending', 'prepare_argv': selected,
                               'check_argv': [*selected, '--check']}
    else:
        from motion_native_runtime import check, check_template_dependencies
        runtime = check(PROJECT, dependency_id=brief['dependency_id'])
        preparation_runtime = check_template_dependencies(PROJECT, dependency_id=brief['dependency_id'], template_id=brief['template_id'])
    if (brief['job_id'] != job.job_id or sha(brief_path) != component['brief_sha256']
            or any(brief['task_source'].get(field) != approved_task_source.get(field)
                   for field in ('semantic_row_id', 'quote', 'semantic'))):
        raise ValueError('Native motion task differs from confirmed binding')
    _inputs(job.job_dir, brief)
    selected = _selected_template(brief, load_template_catalog(dependency_id=brief['dependency_id']))
    original_skill = PROJECT / selected['skill_path']
    action = {'action': 'execute_native_skill', 'dependency_id': brief['dependency_id'],
            'native_template': selected,
            'native_instructions': selected.get('native_instructions', [selected['skill_path']]),
            'native_options': brief['native_options'], 'task_source': brief['task_source'],
            'template_id': brief['dependency_id'] + '/' + brief['template_id'],
            'skill_path': str(original_skill), 'job_dir': str(job.job_dir), 'brief_path': str(brief_path),
            'brief_sha256': component['brief_sha256'], 'project_directory': str(path(job.job_dir, brief['project_directory'])),
            'runtime': runtime, 'segment_id': recipe['segment_id'], 'component_id': component['component_id'],
            'requirements': {**brief['composition'], 'alpha': brief['alpha'], 'silent': True, 'canvas_transport': brief['canvas_transport'],
                'semantic_goal': brief['semantic_goal'], 'transcript': brief['transcript'],
                'word_anchors': brief['word_anchors'], 'authorization': brief['authorization']},
            'speech': str(path(job.job_dir, brief['speech']['job_path'])),
            'speech_window': {'start': 0, 'end': brief['composition']['frames'] / 24},
            'source_binding': brief['source_binding'],
            'materials': [str(path(job.job_dir, r['job_path'])) for r in brief['materials']],
            'result_record_path': brief['result_record_path'],
            'next': native_workflow_instructions(brief)}

    if brief['dependency_id'] == 'video-shotcraft':
        action['native_catalog'] = load_template_catalog(dependency_id='video-shotcraft')
        action['native_usage_contract'] = {'card_id': 'original card slug, or ink-press',
            'variant': 'original Gallery key; null only for ink-press', 'purpose': 'actual use in this task',
            'implementation_refs': 'descriptors of actual implementation files frozen in the render call'}
    if brief['dependency_id'] == 'huashu-art-motion':
        action['native_catalog'] = load_template_catalog(dependency_id='huashu-art-motion')
        action['native_usage_contract'] = {'card_id': 'original Huashu grammar/style/scene template id',
            'variant': None, 'purpose': 'actual use in this task',
            'implementation_refs': 'descriptors of the actual authored spec, eras/scenes or treatment frozen in the render call'}
    if brief['dependency_id'] == 'cinecode':
        if 'cinecode_material_branch' in brief:
            action['requirements']['cinecode_material_branch'] = brief['cinecode_material_branch']
        action['native_usage_contract'] = {'card_id': brief['template_id'], 'variant': None,
            'purpose': 'actual use of the approved CineCode look or recipe in this scene',
            'implementation_refs': 'descriptor of the captured HTML entry and any other actual authored JavaScript loaded during capture'}
        action['capture_argv'] = [runtime.get('tools', {}).get('node', '<runtime.tools.node>'),
            str(root / 'scripts/capture.mjs'), '--url', 'film.html', '--params', 'w=1080&h=1920',
            '--flags', CINECODE_BROWSER_FLAGS, '--video', 'out/native.mp4']
    if defer_runtime:
        action['native_preparation_runtime'] = preparation_runtime
        action['next'] = ('Before native execution, use runtime.check_argv for an already prepared environment; '
                          'otherwise run runtime.prepare_argv once and use its real checked output. Use the '
                          'same choice for native_preparation_runtime and this selected template. '
                          'A pending runtime is not readiness evidence. ' + action['next'])
    if preparation_runtime.get('status') == 'ready' or (defer_runtime and brief['dependency_id'] == 'mg-styles-15' and brief['template_id'] == '3d-render'):
        action['native_preparation_runtime'] = preparation_runtime
        action['next'] += (' For 3d-render pass native_preparations to capture_render: each step has the actual Blender argv, '
            'inputs and outputs as Job-relative paths. Declare the generated blend and every final PNG frame outside the project out/ directory. '
            'The bridge records the real Blender execution, then freezes those generated assets as inputs to the unchanged native harness.')
    return action

def native_workflow_instructions(brief):
    shared = ('Execute the complete pinned native workflow and selected native instructions. The approved task_source, transcript, real materials and output specifications are inputs; the native workflow owns treatment, look, layout, choreography and scene code. Preserve every vendor file. Author this Job project only. Keep voice, ordinary subtitles and final composition in the parent. Render the exact portrait 24fps clock without audio; use alpha only when the selected native route and approved brief support it. Publish_completed records native execution completion after its original checks finish. Stop and diagnose failure; never retry automatically. This handoff is pending creative work, not completed evidence. ')
    if brief['dependency_id'] == 'huashu-art-motion':
        from huashu_motion_adapter import native_workflow_instructions as instructions
        return shared + instructions(brief, PROJECT)
    if brief['dependency_id'] == 'barty-motion-graphics':
        return shared + ('Read the complete original Skill and selected native instructions. For motion-broll call the original engine/build.py then engine/render.js at 24fps, preserving the selected alpha output when requested. For explainers save the complete original embedded render.mjs verbatim in the Job project and link its node_modules to runtime.node_modules. Keep authored inputs outside out/. Use capture_render, then publish_completed with actual execution evidence.')
    if brief['dependency_id'] == 'bang-motion':
        return shared + ('Read the full original SKILL and selected native instructions, author the whole portrait design, place only its outer 1080x1920 root at transform-origin:0 0 with transform:translateX(1920px) rotate(90deg), mark it data-native-canvas-transport=quarter_turn_cw, and preserve the internal OPENER clock. Copy scripts/export-frames.mjs verbatim into this Job project and link node_modules to runtime.node_modules. capture_render runs its original exporter and native FFmpeg encoding with transpose=2 to restore the entire portrait board without scaling, cropping or retiming. Keep authored inputs outside out/. Use capture_render and publish_completed for actual execution evidence.')
    if brief['dependency_id'] == 'bb-video':
        return shared + ('Read the complete skills/bb-video/SKILL.md, selected styles/<style>/STYLE.md, the appropriate explainer/GUIDE.md or promo/GUIDE.md and every referenced instruction needed for this task. The style is the primary template; explainer/promo, quick and hand-written authoring are internal workflow choices, never additional templates. Follow the complete native research, fact sheet, storyboard, creation and self-review workflow. Use the original explainer/scripts/new.mjs or promo/scripts/new.mjs with --style <approved style> to create the current Job project and copy its original runtime and starter files; do not modify vendor or replace creation with a renderer-only call. Reuse the approved speech and exact local word anchors instead of synthesizing replacement narration. Keep all original lib runtime files unchanged. Honor requirements.parent_subtitle_layout from the parent, including its actual avatar and subtitle safe zones; the native workflow chooses the composition. Disable all internal captions, chapter chrome and ending holds using existing public APIs. For native whiteboard/riso/ink boards use WB/RISO/INK.board({T:<approved local timeline>,captions:false,chapters:false}); for an appropriate native compose use duration:<approved seconds>,tail:0,captions:false,chapters:false. PROMO.film quick has a default four-second tail and does not forward captions/tail; a voiced board kit forces internal captions, so choose a native public route that actually disables them, rather than assuming outer compose switches disable a nested board. Do not force every style into quick mode or compress parable below its original 15–45 second narrative range. Run native checks and inspect real full-size frames before final rendering. Fonts and optional Three.js CDN assets require actual availability checks; this zero-npm runtime does not imply offline rendering. Never use --force, --draft or --allow-font-fallback to bypass final checks. Pass capture_render the direct original explainer/scripts/render.mjs or promo/scripts/render.mjs argv: [node,<original render.mjs>,<absolute project_directory>,--aspect,9:16,--fps,24,--from,0,--to,<approved frames/24>,--no-audio,--no-bgm,--workers,1,--out,native.mp4]. --out accepts a filename; the native media is project_directory/out/native.mp4. Explicit from/to preserve authored review inputs while native lint, font and final frame checks still run. Use capture_render and publish_completed for the actual output, preserving the original source, command, tool versions and honest QA.')
    if brief['dependency_id'] == 'mg-styles-15':
        return shared + ('MG has no SKILL.md: read README.md, the full selected prompts/*.md, its native source demo and rubric.md. Follow treatment → cue sheet → key-frame inspection → native motion → final render → honest critique. Replace creative seed and output specifications for this task; retain every selected signature feature. Omit soundtrack because this parent requires silent B-roll. Copy harness/render.mjs verbatim into project_directory/harness/render.mjs; link project_directory/node_modules to runtime.node_modules. Author scene/index.html with window.DEMO={width:1080,height:1920,fps:24,duration:<approved seconds>}, deterministic window.renderAt(t), window.__ready=true. For the 3d-render style follow its full Blender source workflow and render assets before the native browser compositor; missing Blender stops that selected style. Call capture_render with [node,harness/render.mjs,scene,--out,out/native.mp4,--w,1080,--h,1920,--fps,24,--duration,<seconds>,--workers,1,--noaudio]. Do not substitute an unrelated helper or copy an old film.')
    if brief['dependency_id'] == 'video-shotcraft':
        return shared + ('Read SKILL.md, selected recipe card (or template/TEMPLATE.md for ink-press), gallery/api/library.json and the exact demo TSX specified by the recipe. The complete native_catalog is available: the native workflow may select complementary cards, camera, transition and rhythm components for this task, preserving the approved primary template and native_options. Read every actually used card and its exact demo; preserve tuned motion and explicit action/hold budgets at their original fps. Use native single-shot mode for a selected card; use the full original multi-shot workflow for ink-press. Follow native requirements for authentic materials, visual direction, frame inspection and final review. Build the current task Remotion project with src/index.ts, a NativeScene composition at 1080x1920, 24fps and the approved frame count. Link node_modules to runtime.node_modules. Render via the original @remotion/cli/remotion-cli.js render src/index.ts NativeScene out/native.mp4 --codec=h264 --pixel-format=yuv420p --color-space=bt709 --image-format=png --muted --concurrency=1 --browser-executable=<runtime.browser> --bundle-cache=false; pass this exact argv to capture_render. Disable the original optional bundle cache so build products never enter the frozen authored project. In publish_completed native_usage list every actual original card/variant, its purpose and frozen implementation_refs; only the selected primary template counts in parent selection. Do not count sample variants or complementary cards as extra templates or substitute an unchanged demo for current-task creation.')
    if brief['dependency_id'] == 'cinecode':
        branch_instructions = {
            'video': 'Load a byte-identical Job copy of the approved video as the base layer with a browser video element. ',
            'photo': 'Load a byte-identical Job copy of the approved photo as the base layer with a browser image element. ',
            'drawn': 'Author and render the original drawn-scene base layer in this Job project. ',
        }
        branch = brief.get('cinecode_material_branch') if brief['template_id'] == 'variety-captions' else None
        return shared + ('Read the selected native_instructions and follow the original CineCode picture workflow: '
            'plan the shot, test the intended look in a still, inspect motion and readability, then render the approved '
            'picture-only scene. Keep the parent narration and subtitle safe areas. Author the chosen look or recipe '
            'into a local Quick film.html or Film engine page exposing READY and captureFrame(i), with the approved '
            'portrait dimensions, fps and exact frame count. Freeze licensed assets and fonts as regular local Job '
            'project files. capture_render localizes the exact pinned starter MathJax, Three.js and postprocessing '
            'URLs to verified Job copies before freezing the project. Use the provided capture_argv with the actual '
            'runtime.tools.node and the current local page. Review the encoded scene and the captured key frames, '
            'then publish_completed with exactly one native_usage row citing the actual entry for the approved '
            'template. ' + branch_instructions.get(branch, '') +
            ('Place reaction captions above the parent subtitle area. ' if branch else '') +
            'The parent handles sound and composition.')
    return ''


def probe(video, *, alpha=False, native_range=False):
    streams = json.loads(subprocess.check_output([shutil.which('ffprobe') or 'ffprobe', '-v', 'error',
        '-count_frames', '-show_streams', '-of', 'json', str(video)], text=True))['streams']
    if (len(streams) != 1 or streams[0].get('avg_frame_rate') != '24/1'
            or (streams[0].get('width'), streams[0].get('height')) != (1080, 1920)
            or (alpha and (streams[0].get('codec_name') != 'prores' or not streams[0].get('pix_fmt', '').startswith('yuva')))
            or (not alpha and (streams[0].get('codec_name') != 'h264' or streams[0].get('pix_fmt') not in ({'yuv420p', 'yuvj420p'} if native_range else {'yuv420p'})))):
        raise ValueError('Native motion output must be silent portrait 24fps with the requested codec and alpha')
    return {'width': 1080, 'height': 1920, 'fps': 24,
            'frames': int(streams[0].get('nb_read_frames') or streams[0]['nb_frames'])}


def embedded_renderer(skill):
    blocks = re.findall(r'^```js\n(.*?)^```', Path(skill).read_text(), re.M | re.S)
    matches = [b for b in blocks if b.startswith('// render.mjs:')]
    if len(matches) != 1:
        raise ValueError('Original Skill must contain its complete native renderer')
    return matches[0].encode()


def project_files(root, directory):
    directory = Path(directory).resolve(strict=True)
    directory.relative_to(Path(root).resolve(strict=True))
    # Output files are recorded separately. Native authored HTML/fragments and
    # their local assets remain bound; installed modules never belong to Job.
    return [descriptor(root, p) for p in sorted(directory.rglob('*')) if p.is_file()
            and p.relative_to(directory).parts[0] != 'out'
            and not set(p.relative_to(directory).parts) & {'node_modules', '.git'}]


def _cinecode_render_command(argv, runtime, directory, native):
    if (not isinstance(argv, list) or len(argv) != 10 or not all(isinstance(value, str) for value in argv)
            or argv[:3] != [runtime['tools']['node'], str(native / 'scripts/capture.mjs'), '--url']
            or argv[4:9] != ['--params', 'w=1080&h=1920', '--flags', CINECODE_BROWSER_FLAGS, '--video']):
        raise ValueError('CineCode capture requires the pinned native capture.mjs, portrait flags and picture-only output')
    if directory.resolve(strict=True) != directory:
        raise ValueError('CineCode requires a nonsymlinked Job project directory')
    scene_name, output_name = relative(argv[3]), relative(argv[-1])
    scene, output = path(directory, argv[3]), path(directory, argv[-1])
    if (scene_name.parts[0] == 'out' or scene.suffix != '.html' or not scene.is_file()
            or len(output_name.parts) != 2 or output_name.parts[0] != 'out' or output.suffix != '.mp4'):
        raise ValueError('CineCode requires a local Job HTML page and a separate MP4 in out/')
    for parent, folders, files in os.walk(directory):
        folders[:] = [name for name in folders if name != '.git']
        if any(name == 'node_modules' or (Path(parent) / name).is_symlink()
               for name in [*folders, *files]):
            raise ValueError('CineCode inputs must be regular local Job files frozen with the authored project')
    return directory, native / 'scripts/capture.mjs', output


def _cinecode_http_argv(argv, port):
    actual = list(argv)
    actual[3] = f'http://127.0.0.1:{port}/' + quote(argv[3])
    actual[7] = CINECODE_BROWSER_FLAGS.replace('<-loopback>', f'<-loopback>;127.0.0.1:{port}')
    return actual


def _capture_cinecode(root, directory, argv, environment, record):
    project_path = directory.relative_to(root)
    inputs = {Path(ref['job_path']).relative_to(project_path).as_posix(): ref for ref in record['project_files']}
    loaded = {}
    lock = threading.Lock()

    class JobFileHandler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send_head(self):
            name = unquote(urlsplit(self.path).path).removeprefix('/')
            item = directory / name
            if (name not in inputs or item.resolve() != item or not item.is_file()):
                self.send_error(404)
                return None
            size = inputs[name]['byte_count']
            self.loaded_name = name
            start, end = 0, size - 1
            requested = self.headers.get('Range')
            if requested is not None:
                match = re.fullmatch(r'bytes=(\d*)-(\d*)', requested)
                if match and match[1]:
                    start = int(match[1])
                    end = min(end, int(match[2])) if match[2] else end
                elif match and match[2]:
                    start = max(0, size - int(match[2]))
                if not match or not (match[1] or match[2]) or start > end:
                    self.send_error(416)
                    return None
            media = item.open('rb')
            media.seek(start)
            self.remaining = end - start + 1
            self.transfer_size = self.remaining
            self.send_response(206 if requested else 200)
            self.send_header('Content-Type', self.guess_type(str(item)))
            self.send_header('Content-Length', str(self.remaining))
            self.send_header('Accept-Ranges', 'bytes')
            if requested:
                self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
            self.send_header('Content-Security-Policy', "default-src 'self' data: blob:; "
                "script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; "
                "connect-src 'self'; object-src 'none'; base-uri 'none'")
            self.end_headers()
            return media

        def copyfile(self, source, output):
            destination = self.headers.get('Sec-Fetch-Dest', '')
            try:
                while self.remaining and (block := source.read(min(self.remaining, 1024 * 1024))):
                    output.write(block)
                    self.remaining -= len(block)
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                # Chrome may close a video range once it has the bytes needed to seek.
                if not self.remaining or (destination == 'video' and self.remaining < self.transfer_size):
                    with lock:
                        loaded.setdefault(self.loaded_name, set()).add(destination)

    with http.server.ThreadingHTTPServer(('127.0.0.1', 0), JobFileHandler) as server:
        actual = _cinecode_http_argv(argv, server.server_port)
        record['local_http'] = {'port': server.server_port, 'argv': actual}
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            return _run_native_process(actual, cwd=directory, env=environment)
        finally:
            server.shutdown()
            thread.join()
            with lock:
                record['local_http']['loaded_files'] = [
                    {'file': inputs[name], 'destinations': sorted(destinations)}
                    for name, destinations in sorted(loaded.items())]


def _cinecode_loaded_records(root, brief, call):
    transport = call.get('local_http', {})
    port = transport.get('port')
    loaded = transport.get('loaded_files')
    if (type(port) is not int or not 0 < port <= 65535 or not isinstance(loaded, list)
            or set(transport) != {'port', 'argv', 'loaded_files'}
            or transport['argv'] != _cinecode_http_argv(call['argv'], port)):
        raise ValueError('CineCode capture lacks its actual local browser inputs')
    frozen = {ref['job_path']: ref for ref in call['project_files']}
    prefix = brief['project_directory'] + '/'
    previous = ''
    for record in loaded:
        if not isinstance(record, dict) or set(record) != {'file', 'destinations'}:
            raise ValueError('Invalid CineCode loaded browser file')
        file = record['file']
        exact(root, file)
        name = file['job_path']
        destinations = record['destinations']
        if (file != frozen.get(name) or not name.startswith(prefix) or name <= previous
                or not isinstance(destinations, list) or not destinations
                or any(not isinstance(value, str) or re.fullmatch('[a-z-]*', value) is None for value in destinations)
                or destinations != sorted(set(destinations))):
            raise ValueError('CineCode loaded browser files differ from the frozen Job project')
        previous = name
    entry = prefix + call['argv'][3]
    if not any(record['file']['job_path'] == entry and 'document' in record['destinations'] for record in loaded):
        raise ValueError('CineCode capture did not load its actual HTML entry')
    return loaded


def loaded_project_files(root, brief, call):
    """Return the verified Job descriptors served during the native capture."""
    return [record['file'] for record in _cinecode_loaded_records(root, brief, call)]


def _render_command(root, brief, argv, runtime, *, check_runtime_links=True):
    native = _template(brief)
    directory = path(root, brief['project_directory'])
    if brief['dependency_id'] == 'huashu-art-motion':
        from huashu_motion_adapter import native_render_command
        return native_render_command(root, brief, argv, runtime, native,
                                     check_runtime_links=check_runtime_links)
    if brief['dependency_id'] == 'bb-video':
        return _bb_render_command(brief, argv, runtime, directory, native)
    if brief['dependency_id'] == 'cinecode':
        return _cinecode_render_command(argv, runtime, directory, native)
    if brief['dependency_id'] in {'mg-styles-15', 'video-shotcraft'}:
        return _new_native_render_command(root, brief, argv, runtime, directory, native, check_runtime_links=check_runtime_links)
    bang = brief['dependency_id'] == 'bang-motion'
    if (not isinstance(argv, list) or len(argv) < (4 if bang else 5) or argv[0] != runtime['tools']['node']
            or (not bang and argv[4] != '24')):
        raise ValueError('Capture requires a direct original native renderer call at 24fps')
    script = Path(argv[1]); script = script if script.is_absolute() else directory / script
    script = script.resolve(strict=True)
    html = Path(argv[2]); html = html if html.is_absolute() else directory / html
    html = html.resolve(strict=True); html.relative_to(directory.resolve())
    if 'out' in html.relative_to(directory.resolve()).parts:
        raise ValueError('Author native HTML outside the render output directory')
    if html.suffix != '.html':
        raise ValueError('Native rendering requires the authored HTML inside this Job project')
    output = Path(argv[3]); output = output if output.is_absolute() else directory / output
    if output.resolve().relative_to(directory.resolve()).parts[0] != 'out':
        raise ValueError('Native render outputs must stay in the separate project out directory')
    if bang:
        if (len(argv) != 4 or script != directory.resolve() / 'export-frames.mjs'
                or script.read_bytes() != (native / 'scripts/export-frames.mjs').read_bytes()
                or (check_runtime_links and (directory / 'node_modules').resolve(strict=True) != Path(runtime['node_modules']).resolve(strict=True))):
            raise ValueError('Bang must execute its verbatim original exporter with the prepared native runtime')
    elif brief['template_id'] == 'motion-broll':
        if script != native / 'skills/motion-broll/engine/render.js' or len(argv) != 5:
            raise ValueError('Capture must call the original Barty engine/render.js')
    else:
        if (script.parent != directory.resolve() or script.name != 'render.mjs'
                or script.read_bytes() != embedded_renderer(native / 'skills' / brief['template_id'] / 'SKILL.md')
                or not 5 <= len(argv) <= 7 or any(not v.isdigit() or int(v) < 1 for v in argv[5:])):
            raise ValueError('Explainer must execute its verbatim original embedded renderer')
        if check_runtime_links and (directory / 'node_modules').resolve(strict=True) != Path(runtime['node_modules']).resolve(strict=True):
            raise ValueError('Explainer must use the separately prepared native runtime')
        # The original explainer always creates this silent file, even when
        # optional audio is authored. The parent consumes that native output.
        output = output.with_name(output.stem + '_silent.mp4')
    if output.suffix != ('.mov' if brief['alpha'] else '.mp4'):
        raise ValueError('Native motion output extension differs from requested alpha')
    return directory, script, output


def _bb_render_command(brief, argv, runtime, directory, native):
    """Both public BB entrypoints forward to the pinned zero-dependency core."""
    seconds = str(brief['composition']['frames'] / 24)
    if (not isinstance(argv, list) or not all(isinstance(value, str) for value in argv)
            or len(argv) != 17 or argv[0] != runtime['tools']['node']
            or argv[3:] != ['--aspect', '9:16', '--fps', '24', '--from', '0', '--to', seconds,
                             '--no-audio', '--no-bgm', '--workers', '1', '--out', argv[-1]]):
        raise ValueError('BB Video capture requires its exact approved portrait clock, one worker and silent final render')
    script = Path(argv[1]); script = script if script.is_absolute() else directory / script
    script = script.resolve(strict=True)
    entries = {native / 'skills/bb-video' / workflow / 'scripts/render.mjs' for workflow in ('explainer', 'promo')}
    if script not in entries:
        raise ValueError('BB Video must execute an original pinned public render.mjs entrypoint')
    if brief['template_id'] == 'supercut' and script != native / 'skills/bb-video/promo/scripts/render.mjs':
        raise ValueError('BB Video supercut requires its original promo workflow')
    if Path(argv[2]).resolve(strict=True) != directory.resolve(strict=True):
        raise ValueError('BB Video renderer must receive the current Job project')
    name = relative(argv[-1])
    if len(name.parts) != 1 or name.suffix != '.mp4':
        raise ValueError('BB Video --out requires a separate MP4 filename, not a path')
    scene = directory / 'index.html'
    if not scene.is_file() or not scene.resolve(strict=True).is_relative_to(directory.resolve()):
        raise ValueError('BB Video requires its authored index.html inside this Job project')
    _bb_runtime_sources(directory, native, brief['template_id'])
    output = directory / 'out' / name
    if not output.resolve().is_relative_to(directory.resolve() / 'out'):
        raise ValueError('BB Video output must stay in the current project out directory')
    return directory, script, output


def _bb_runtime_sources(directory, native, style):
    """Original runtimes copied by new.mjs stay original; task code is frozen separately."""
    skill = native / 'skills/bb-video'
    core = directory / 'lib/core.js'
    if not core.is_file() or core.read_bytes() != (skill / 'core/runtime/core.js').read_bytes():
        raise ValueError('BB Video must retain the original new.mjs core runtime in this Job project')
    roots = [skill / channel / 'runtime' for channel in ('core', 'promo', 'explainer')]
    fonts = {'whiteboard': 'fonts.css', 'riso': 'fonts-riso.css', 'ink': 'fonts-ink.css'}
    for item in (directory / 'lib').rglob('*'):
        if not item.is_file():
            continue
        relative_name = item.relative_to(directory / 'lib')
        originals = [base / relative_name for base in roots if (base / relative_name).is_file()]
        if relative_name.as_posix() == 'fonts.css' and style in fonts:
            originals = [skill / 'explainer/runtime' / fonts[style]]
        if originals and all(item.read_bytes() != original.read_bytes() for original in originals):
            raise ValueError('BB Video copied native runtime changed: ' + relative_name.as_posix())
        if not item.resolve(strict=True).is_relative_to(directory.resolve()):
            raise ValueError('BB Video runtime inputs must stay inside the current Job project')


def _new_native_render_command(root, brief, argv, runtime, directory, native, *, check_runtime_links):
    if not isinstance(argv, list) or not all(isinstance(v, str) for v in argv) or len(argv) < 3 or argv[0] != runtime['tools']['node']:
        raise ValueError('Capture requires the original selected native renderer')
    if check_runtime_links and (directory / 'node_modules').resolve(strict=True) != Path(runtime['node_modules']).resolve(strict=True):
        raise ValueError('Native project must use its separately prepared pinned runtime')
    script = Path(argv[1]); script = script if script.is_absolute() else directory / script
    script = script.resolve(strict=True) if check_runtime_links or brief['dependency_id'] == 'mg-styles-15' else script.absolute()
    if brief['dependency_id'] == 'mg-styles-15':
        if script != directory.resolve() / 'harness/render.mjs' or script.read_bytes() != (native / 'harness/render.mjs').read_bytes():
            raise ValueError('MG must execute its verbatim original harness renderer')
        seconds = str(brief['composition']['frames'] / 24)
        if len(argv) != 16 or argv[2] != 'scene' or argv[3] != '--out' or argv[5:] != ['--w','1080','--h','1920','--fps','24','--duration',seconds,'--workers','1','--noaudio']:
            raise ValueError('MG native capture requires the exact approved portrait clock, one worker and no audio')
        scene = directory / 'scene/index.html'
        output = Path(argv[4])
    else:
        expected = Path(runtime['node_modules']) / '@remotion/cli/remotion-cli.js'
        expected = expected.resolve(strict=True) if check_runtime_links else expected.absolute()
        if (script != expected or len(argv) not in ({14} if check_runtime_links else {13,14})
                or (len(argv) == 14 and argv[13] != '--bundle-cache=false')
                or argv[2:5] != ['render','src/index.ts','NativeScene']
                or argv[6:12] != ['--codec=h264','--pixel-format=yuv420p','--color-space=bt709','--image-format=png','--muted','--concurrency=1']):
            raise ValueError('Shotcraft must execute the original pinned Remotion CLI for the authored composition')
        browser = (runtime.get('browser') or runtime.get('runtime_identity', {}).get('browser', {}).get('path'))
        if browser and argv[12] != '--browser-executable=' + browser:
            raise ValueError('Shotcraft native browser differs from its checked runtime')
        if not argv[12].startswith('--browser-executable='):
            raise ValueError('Shotcraft requires its checked browser')
        scene = directory / 'src/index.ts'
        output = Path(argv[5])
    if not scene.resolve(strict=True).is_relative_to(directory.resolve()) or not scene.is_file():
        raise ValueError('Native authored scene must remain inside this Job project')
    output = output if output.is_absolute() else directory / output
    if output.resolve().relative_to(directory.resolve()).parts[0] != 'out' or output.suffix != '.mp4':
        raise ValueError('Native media must be a separate H264 project out artifact')
    return directory, script, output


def _frame_descriptors(root, frames):
    return [descriptor(root, p) for p in sorted(frames.glob('f*.png'))]


def _bang_encoding_command(runtime, frames, output):
    return [runtime['tools']['ffmpeg'], '-v','error','-n','-framerate','24','-i',str(frames / 'f%05d.png'),
            '-vf','transpose=2','-c:v','libx264','-pix_fmt','yuv420p','-crf','16','-video_track_timescale','24',str(output)]


def _capture_bang(root, directory, argv, output, brief, runtime, environment):
    """Serve authored native HTML, run the unchanged exporter, encode its PNGs."""
    frames = directory / 'out/native-frames'
    if frames.exists():
        raise ValueError('Preserve earlier original exported frames')
    html = Path(argv[2]); html = html if html.is_absolute() else directory / html
    class QuietHandler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    handler = functools.partial(QuietHandler, directory=str(directory))
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    from urllib.parse import quote
    url = 'http://127.0.0.1:' + str(server.server_port) + '/' + quote(html.relative_to(directory).as_posix())
    # Static geometry validation only. The original exporter exclusively owns
    # OPENER.seek/seekFrame and frame sampling.
    script = """const p=require('puppeteer');(async()=>{const b=await p.launch({headless:'new'});const page=await b.newPage();await page.setViewport({width:1920,height:1080});await page.goto(process.argv[1]);const v=await page.evaluate(()=>{const e=document.querySelector('[data-native-canvas-transport="quarter_turn_cw"]');if(!e)return null;const s=getComputedStyle(e),r=e.getBoundingClientRect(),m=new DOMMatrix(s.transform);return {w:e.offsetWidth,h:e.offsetHeight,origin:s.transformOrigin,matrix:[m.a,m.b,m.c,m.d,m.e,m.f],bounds:[r.x,r.y,r.width,r.height]}});console.log(JSON.stringify(v));await b.close()})().catch(e=>{console.error(e.message);process.exit(1)})"""
    try:
        check = _run_native_process([runtime['tools']['node'], '-e', script, url], cwd=directory,
                                    env=environment, check=True, timeout=30)
        geometry = json.loads(check.stdout)
        if geometry != {'w':1080,'h':1920,'origin':'0px 0px','matrix':[0,1,-1,0,1920,0],'bounds':[0,0,1920,1080]}:
            raise ValueError('Bang requires the complete portrait board rotated once without scaling or cropping')
        result = _run_native_process(argv, cwd=directory,
            env={**environment, 'URL':url, 'FPS':'24', 'OUT':str(frames), 'SCALE':'1'},
            timeout=1200)
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=5)
    transport = {'mode':'quarter_turn_cw','encoding_filter':'transpose=2','geometry':geometry,
                 'frames_directory':frames.relative_to(root).as_posix(), 'frames':_frame_descriptors(root,frames)}
    if not result.returncode:
        if len(transport['frames']) != brief['composition']['frames']:
            raise ValueError('Bang original exporter frame count differs from approved clock')
        for index, item in enumerate(transport['frames']):
            if Path(item['job_path']).name != f'f{index:05d}.png':
                raise ValueError('Bang original frame sequence is incomplete')
        output.parent.mkdir(parents=True, exist_ok=True)
        command = _bang_encoding_command(runtime, frames, output)
        encoding = _run_native_process(command)
        transport['encode_argv'] = command
        transport['encode_exit_code'] = encoding.returncode
        if encoding.returncode:
            raise ValueError('Bang native PNG encoding failed: ' + encoding.stderr[-1500:])
    return result, transport


def _normalization_command(runtime, source, output):
    return [runtime['tools']['ffmpeg'], '-v', 'error', '-n', '-i', str(source),
            '-vf', 'scale=in_range=auto:out_range=tv', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
            '-color_range', 'tv', '-crf', '16', '-an', '-video_track_timescale', '24', str(output)]


def _cinecode_native_sources(brief):
    selected = _selected_template(brief, load_template_catalog(dependency_id='cinecode'))
    result = []
    for name in selected['native_instructions']:
        source = path(PROJECT, name)
        result.append({'source_path': name, 'sha256': sha(source), 'byte_count': source.stat().st_size})
    return result


def _verify_cinecode_clock(brief, stdout):
    composition = brief['composition']
    expected = f"{composition['width']}x{composition['height']}, {composition['frames']} frames @ {composition['fps']} fps"
    reported = re.findall(r'^\[capture\] page: (.+)$', stdout, re.M)
    if reported != [expected]:
        raise ValueError('CineCode READY clock differs from the approved scene')


def _capture_cinecode_review(root, brief, output, ffmpeg):
    from cinecode_capture_evidence import has_visible_content, review_frames, review_indices, review_png
    indices = review_indices(brief['composition']['frames'])
    frames = review_frames(ffmpeg, output, indices)
    if not any(has_visible_content(pixels) for pixels in frames):
        raise ValueError('CineCode captured only blank review frames')
    directory = output.parent / 'cinecode-review'
    directory.mkdir()
    review = []
    for index, pixels in zip(indices, frames):
        target = directory / f'frame-{index:06d}.png'
        target.write_bytes(review_png(pixels))
        review.append({'index': index, 'file': descriptor(root, target)})
    return review


def _verify_cinecode_review(root, brief, output, review):
    from cinecode_capture_evidence import has_visible_content, review_frames, review_indices, review_png
    indices = review_indices(brief['composition']['frames'])
    if not isinstance(review, list) or len(review) != len(indices):
        raise ValueError('CineCode completion lacks key frames from its captured media')
    frames = review_frames(shutil.which('ffmpeg') or 'ffmpeg', output, indices)
    if not any(has_visible_content(pixels) for pixels in frames):
        raise ValueError('CineCode captured only blank review frames')
    for index, pixels, witness in zip(indices, frames, review):
        target = output.parent / 'cinecode-review' / f'frame-{index:06d}.png'
        if (not isinstance(witness, dict) or set(witness) != {'index', 'file'}
                or witness['index'] != index or exact(root, witness['file']) != target
                or target.read_bytes() != review_png(pixels)):
            raise ValueError('CineCode key frame differs from the captured media')


def _run_native_process(argv, *, cwd=None, env=None, timeout=1200, check=False):
    """Own this invocation and its children; a timeout never starts a retry."""
    process = subprocess.Popen(argv, cwd=cwd, env=env, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except BaseException as error:
        # Chrome may create a separate process group. Snapshot descendants
        # before stopping Node so detached browser/encoder children stay owned.
        descendants = {}
        try:
            table = subprocess.check_output(['ps', '-axo', 'pid=,ppid=,lstart='], text=True, timeout=5)
            rows = {int(parts[0]): (int(parts[1]), ' '.join(parts[2:]))
                    for line in table.splitlines() if len(parts := line.split()) >= 7}
            parents = {process.pid}
            while new := {pid for pid, (ppid, _) in rows.items() if ppid in parents} - parents:
                parents.update(new)
            descendants = {pid: rows[pid][1] for pid in parents - {process.pid}}
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        def stop(sig):
            try:
                os.killpg(process.pid, sig)
            except ProcessLookupError:
                pass
            for pid, started in descendants.items():
                try:
                    actual = ' '.join(subprocess.check_output(
                        ['ps', '-p', str(pid), '-o', 'lstart='], text=True, timeout=2).split())
                    if actual == started:
                        os.kill(pid, sig)
                except (OSError, subprocess.SubprocessError):
                    pass
        stop(signal.SIGTERM)
        try:
            stdout, stderr = process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            stop(signal.SIGKILL)
            stdout, stderr = process.communicate(timeout=5)
        # A detached child can survive after the parent's pipes are closed.
        stop(signal.SIGKILL)
        if isinstance(error, subprocess.TimeoutExpired):
            error.stdout, error.stderr = stdout, stderr
        raise
    result = subprocess.CompletedProcess(argv, process.returncode, stdout, stderr)
    if check:
        result.check_returncode()
    return result


def _source_changes(record, before, after):
    original = {item['job_path']: item for item in before}
    current = {item['job_path']: item for item in after}
    record['project_files_after'] = after
    record['source_changes'] = {
        'added': [current[key] for key in sorted(current.keys() - original.keys())],
        'removed': [original[key] for key in sorted(original.keys() - current.keys())],
        'changed': [{'before': original[key], 'after': current[key]}
                    for key in sorted(original.keys() & current.keys()) if original[key] != current[key]]}


def _run_native_preparations(root, directory, brief, specifications, blender, record, save):
    if not isinstance(specifications, list) or not specifications:
        raise ValueError('MG 3d-render requires actual recorded Blender preparation before the native compositor')
    from motion_native_runtime import blender_environment
    record['authored_project_files'] = record['project_files']
    record['native_preparations'] = []
    for specification in specifications:
        if (not isinstance(specification, dict) or set(specification) != {'argv', 'inputs', 'outputs'}
                or not isinstance(specification['argv'], list) or not specification['argv']
                or not all(isinstance(value, str) for value in specification['argv'])
                or specification['argv'][0] != blender['blender']
                or not isinstance(specification['inputs'], list) or not specification['inputs']
                or not isinstance(specification['outputs'], list) or not specification['outputs']
                or len(specification['outputs']) != len(set(specification['outputs']))):
            raise ValueError('Invalid native Blender preparation inputs, outputs or executable')
        command = specification['argv']
        flags = [index for index, value in enumerate(command[:-1]) if value in {'--python', '-P'}]
        if len(flags) != 1:
            raise ValueError('Native Blender preparation must name its frozen authored Python scene or renderer')
        script = Path(command[flags[0] + 1]); script = script if script.is_absolute() else directory / script
        script = script.resolve(strict=True); script.relative_to(directory)
        inputs = [descriptor(root, path(root, name)) for name in specification['inputs']]
        if script.suffix != '.py' or descriptor(root, script) not in inputs:
            raise ValueError('Native Blender script must be one of the actual frozen preparation inputs')
        outputs = [path(root, name) for name in specification['outputs']]
        for output in outputs:
            relative_output = output.relative_to(directory)
            if (relative_output.parts[0] in {'out', 'node_modules', '.git'} or output.exists() or output.is_symlink()):
                raise ValueError('Preserve native Blender assets and declare new frozen input paths outside out/')
        step = {'argv': command, 'runtime_identity': blender, 'inputs': inputs, 'outputs': [],
                'expected_outputs': specification['outputs'], 'status': 'running',
                'exit_code': None, 'stdout': '', 'stderr': ''}
        record['native_preparations'].append(step); save()
        before = project_files(root, directory)
        try:
            completed = _run_native_process(command, cwd=directory, env=blender_environment(PROJECT))
            step.update(exit_code=completed.returncode, stdout=completed.stdout, stderr=completed.stderr)
            if completed.returncode:
                raise ValueError('Original Blender preparation failed: ' + completed.stderr[-1500:])
            step['outputs'] = [descriptor(root, output) for output in outputs]
            expected = sorted([*before, *step['outputs']], key=lambda item: item['job_path'])
            after = project_files(root, directory)
            if after != expected:
                _source_changes(step, expected, after)
                raise ValueError('Native Blender preparation changed undeclared project inputs or outputs')
            record['project_files'] = after
            step['status'] = 'completed'
        except BaseException as error:
            step.update(status='failed', error_type=type(error).__name__, error=str(error))
            for key in ('stdout', 'stderr'):
                value = getattr(error, key, None)
                if value is not None:
                    step[key] = value.decode(errors='replace') if isinstance(value, bytes) else value
            raise
        finally:
            save()
    _verify_native_preparations(root, brief, record)


def _verify_native_preparations(root, brief, record):
    steps = record.get('native_preparations')
    if not isinstance(steps, list) or not steps:
        raise ValueError('MG 3d-render is missing its actual Blender execution and generated assets')
    frozen = {item['job_path']: item for item in record['project_files']}
    generated = {}
    for step in steps:
        identity = step.get('runtime_identity', {})
        command = step.get('argv', [])
        if (step.get('status') != 'completed' or step.get('exit_code') != 0
                or not command or command[0] != identity.get('blender')
                or not Path(identity.get('blender', '')).is_absolute()
                or identity.get('version', [])[:2] != [5, 1] or identity.get('cycles') is not True
                or not re.fullmatch('[a-f0-9]{64}', str(identity.get('executable_sha256')))
                or not step.get('inputs') or not step.get('outputs')
                or [item['job_path'] for item in step['outputs']] != step.get('expected_outputs')):
            raise ValueError('Frozen Blender preparation differs from its completed native execution')
        flags = [index for index, value in enumerate(command[:-1]) if value in {'--python', '-P'}]
        if len(flags) != 1:
            raise ValueError('Frozen Blender execution has no unique native script')
        script = Path(command[flags[0] + 1])
        if not script.is_absolute():
            script = path(root, brief['project_directory']) / script
        if descriptor(root, script) not in step['inputs']:
            raise ValueError('Frozen Blender script differs from its actual preparation inputs')
        for item in [*step['inputs'], *step['outputs']]:
            if item != frozen.get(item['job_path']):
                raise ValueError('Native Blender asset or source differs from its frozen project')
            exact(root, item)
        generated.update({item['job_path']: item for item in step['outputs']})
    authored = record.get('authored_project_files')
    if not isinstance(authored, list) or not authored:
        raise ValueError('Native Blender preparation lost its original authored project')
    for item in authored:
        if item != frozen.get(item['job_path']):
            raise ValueError('Native Blender changed its original authored inputs')
    if set(frozen) != {item['job_path'] for item in authored} | set(generated):
        raise ValueError('Native Blender project contains undeclared generated inputs')
    frames = [item for name, item in generated.items() if Path(name).suffix.lower() == '.png']
    if (len(frames) != brief['composition']['frames']
            or not any(Path(name).suffix == '.blend' for name in generated)):
        raise ValueError('Native Blender must generate its real scene and the exact complete portrait frame sequence')
    for item in frames:
        # Only verify the PNG container identity/dimensions here. The original
        # compositor decodes the real sequence; this is not a full PNG decode.
        with path(root, item['job_path']).open('rb') as stream:
            header = stream.read(24)
        if (len(header) != 24 or header[:16] != b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'
                or (int.from_bytes(header[16:20], 'big'), int.from_bytes(header[20:24], 'big')) != (1080, 1920)):
            raise ValueError('Native Blender PNG header differs from the approved portrait input dimensions')


def capture_render(job_dir, brief_path, argv, *, native_preparations=None):
    job = _execution_job(job_dir)
    root = Path(job_dir).resolve(strict=True)
    brief_path = Path(brief_path).resolve(strict=True); brief_path.relative_to(root)
    payload = brief_path.read_bytes(); brief = validate_brief(payload)
    if brief['job_id'] != job.job_id:
        raise ValueError('Native motion brief belongs to another Job')
    from edit.hd.tools.visual_confirmation import require_native_dispatch
    require_native_dispatch(job, brief['dependency_id'], brief_path, payload=payload)
    caption_material = _inputs(root, brief)
    from motion_native_runtime import check
    runtime = check(PROJECT, dependency_id=brief['dependency_id'])
    from motion_native_runtime import check_template_dependencies
    preparation_runtime = check_template_dependencies(PROJECT, dependency_id=brief['dependency_id'], template_id=brief['template_id'])
    directory, script, output = _render_command(root, brief, argv, runtime)
    argv = [argv[0], str(script), *argv[2:]]
    cinecode = brief['dependency_id'] == 'cinecode'
    result_path = Path(brief['result_record_path'])
    call_path = path(root, result_path.with_name(result_path.stem + '.render-call.json').as_posix())
    original_output = (directory / argv[3] if brief['dependency_id'] == 'barty-motion-graphics'
                       and brief['template_id'] != 'motion-broll' else None)
    if (output.exists() or call_path.exists() or (original_output is not None and original_output.exists())
            or cinecode and (output.parent / 'cinecode-review').exists()):
        raise ValueError('Preserve existing native output and use a new revision directory')
    if brief['dependency_id'] == 'huashu-art-motion':
        from huashu_motion_adapter import prepare_keynote_autosize
        prepare_keynote_autosize(root, brief, PROJECT / 'vendor/huashu-art-motion')
        _render_command(root, brief, argv, runtime)
    else:
        from text_card_layout import install_card_css, install_react_card_css
        html_entry = {
            'barty-motion-graphics': argv[2], 'bang-motion': argv[2],
            'bb-video': 'index.html', 'mg-styles-15': 'scene/index.html', 'cinecode': argv[3],
        }.get(brief['dependency_id'])
        if html_entry is not None:
            install_card_css(directory, html_entry)
        if brief['dependency_id'] == 'video-shotcraft':
            install_react_card_css(directory, 'src/index.ts')
    output.parent.mkdir(parents=True, exist_ok=True)
    before = project_files(root, directory)
    if cinecode:
        from cinecode_browser_assets import localize_browser_assets, verify_job_dependencies
        prefix = brief['project_directory'] + '/'
        verify_job_dependencies(PROJECT, brief['project_directory'], before)
        if localize_browser_assets(PROJECT, directory, [ref['job_path'][len(prefix):] for ref in before]):
            before = project_files(root, directory)
            verify_job_dependencies(PROJECT, brief['project_directory'], before)
    environment = {**os.environ, **runtime['environment']}
    if 'node_modules' in runtime:
        environment['NODE_PATH'] = runtime['node_modules']
    record = {'schema_version': 1, 'dependency_id': brief['dependency_id'],
              'request_sha256': hashlib.sha256(payload).hexdigest(), 'upstream_commit': SOURCES[brief['dependency_id']][1],
              'native_script_sha256': sha(script), 'argv': argv,
              'project_files': before, 'renderer_version': runtime['renderer_version'],
              'runtime_identity': runtime['runtime_identity'],
              'execution_runtime': {key: runtime[key] for key in ('tools', 'node_modules', 'renderer_version') if key in runtime},
              'status': 'running', 'exit_code': None, 'stdout': '', 'stderr': ''}
    if brief['dependency_id'] == 'huashu-art-motion':
        record['execution_runtime']['environment'] = runtime['environment']
    if cinecode:
        record['native_sources'] = _cinecode_native_sources(brief)
        record['execution_runtime']['environment'] = runtime['environment']
    call_path.parent.mkdir(parents=True, exist_ok=True)
    artifacts.write_json_artifact(call_path, record)
    try:
        if preparation_runtime.get('status') == 'ready':
            _run_native_preparations(root, directory, brief, native_preparations, preparation_runtime, record,
                lambda: artifacts.write_json_artifact(call_path, record))
            before = record['project_files']
        elif native_preparations is not None:
            raise ValueError('Native Blender preparation belongs only to the selected MG 3d-render workflow')
        if brief['dependency_id'] == 'bang-motion':
            result, transport = _capture_bang(root, directory, argv, output, brief, runtime, environment)
            record['canvas_transport'] = transport
        elif cinecode:
            result = _capture_cinecode(root, directory, argv, environment, record)
        else:
            result = _run_native_process(argv, cwd=directory, env=environment)
        record.update(exit_code=result.returncode, stdout=result.stdout, stderr=result.stderr)
        after = project_files(root, directory)
        if before != after:
            _source_changes(record, before, after)
            raise ValueError('Native project source changed during rendering')
        if result.returncode:
            raise ValueError('Original native motion render failed: ' + result.stderr[-1500:])
        if cinecode:
            _verify_cinecode_clock(brief, result.stdout)
            loaded = _cinecode_loaded_records(root, brief, record)
            if brief['template_id'] == 'variety-captions':
                _verify_cinecode_caption_material(brief, loaded, caption_material)
        if not result.returncode and brief['dependency_id'] == 'barty-motion-graphics' and brief['template_id'] != 'motion-broll':
            if probe(output, native_range=True) != brief['composition']:
                raise ValueError('Original native renderer differs from the approved clock')
            raw = output
            output = raw.with_name(raw.stem + '_delivery.mp4')
            command = _normalization_command(runtime, raw, output)
            _run_native_process(command, check=True)
            record['normalization'] = {'source': descriptor(root, raw), 'argv': command, 'exit_code': 0}
        if not result.returncode:
            if probe(output, alpha=brief['alpha']) != brief['composition']:
                raise ValueError('Native output differs from the exact approved clock')
            record['media'] = descriptor(root, output)
            if cinecode:
                record['review_frames'] = _capture_cinecode_review(root, brief, output, runtime['tools']['ffmpeg'])
        _template(brief)
        record['status'] = 'completed'
    except BaseException as error:
        record['status'] = 'failed'
        record['error_type'] = type(error).__name__
        record['artifact_check_error'] = str(error)
        for key in ('stdout', 'stderr'):
            value = getattr(error, key, None)
            if value is not None:
                record[key] = value.decode(errors='replace') if isinstance(value, bytes) else value
        raise
    finally:
        artifacts.write_json_artifact(call_path, record)
    return call_path


def _verify_call(root, brief, payload, call, *, caption_material=None):
    from motion_native_runtime import check, validate_runtime_identity
    check(PROJECT, dependency_id=brief['dependency_id'], mode='reuse')
    validate_runtime_identity(PROJECT, call['runtime_identity'], dependency_id=brief['dependency_id'])
    runtime = call['execution_runtime']
    if (runtime['renderer_version'] != call['runtime_identity']['renderer_version']
            or runtime['tools'] != {name: record['path'] for name, record in call['runtime_identity']['tools'].items()}):
        raise ValueError('Native execution runtime differs from its recorded identity')
    if brief['dependency_id'] == 'huashu-art-motion' and runtime.get('environment') != call['runtime_identity']['environment']:
        raise ValueError('Huashu execution differs from its recorded Python and browser environment')
    if brief['dependency_id'] == 'cinecode':
        if (runtime.get('environment') != {'CHROME_PATH': call['runtime_identity']['browser']['path']}
                or call.get('native_sources') != _cinecode_native_sources(brief)):
            raise ValueError('CineCode execution differs from the checked browser, local inputs or selected upstream sources')
        _verify_cinecode_clock(brief, call['stdout'])
    _, script, output = _render_command(root, brief, call['argv'], {**runtime, 'browser': call['runtime_identity']['browser']['path']}, check_runtime_links=False)
    if brief['dependency_id'] == 'barty-motion-graphics' and brief['template_id'] != 'motion-broll':
        original = output
        output = original.with_name(original.stem + '_delivery.mp4')
        normalization = call.get('normalization', {})
        if (normalization.get('argv') != _normalization_command(runtime, original, output)
                or normalization.get('exit_code') != 0 or exact(root, normalization['source']) != original.resolve(strict=True)
                or probe(original, native_range=True) != brief['composition']):
            raise ValueError('Native normalization differs from its original output')
    if (call['exit_code'] != 0 or ('status' in call and call['status'] != 'completed')
            or call['dependency_id'] != brief['dependency_id']
            or call['request_sha256'] != hashlib.sha256(payload).hexdigest()
            or call['upstream_commit'] != SOURCES[brief['dependency_id']][1]
            or not re.fullmatch('[a-f0-9]{64}', str(call['native_script_sha256']))
            or (brief['dependency_id'] != 'video-shotcraft' and call['native_script_sha256'] != sha(script))
            or call['renderer_version'] != runtime['renderer_version']
            or exact(root, call['media']) != output.resolve(strict=True)):
        raise ValueError('Native execution does not match the current request, source or output')
    if brief['dependency_id'] == 'bang-motion':
        transport = call.get('canvas_transport', {})
        if transport.get('mode') != 'quarter_turn_cw' or transport.get('encoding_filter') != 'transpose=2':
            raise ValueError('Bang result lacks the native whole-board transport')
        frames = path(root, transport['frames_directory'])
        if (transport.get('encode_argv') != _bang_encoding_command(runtime, frames, output)
                or transport.get('encode_exit_code') != 0
                or len(transport['frames']) != brief['composition']['frames']
                or _frame_descriptors(root, frames) != transport['frames']):
            raise ValueError('Bang original exported frames changed')
    if (brief['dependency_id'], brief['template_id']) == ('mg-styles-15', '3d-render'):
        _verify_native_preparations(root, brief, call)
    for item in call['project_files']:
        exact(root, item)
    if project_files(root, path(root, brief['project_directory'])) != call['project_files']:
        raise ValueError('Native authored project changed after rendering')
    if brief['dependency_id'] == 'cinecode':
        from cinecode_browser_assets import verify_job_dependencies
        verify_job_dependencies(PROJECT, brief['project_directory'], call['project_files'])
        loaded = _cinecode_loaded_records(root, brief, call)
        if brief['template_id'] == 'variety-captions':
            _verify_cinecode_caption_material(brief, loaded, caption_material)
        _verify_cinecode_review(root, brief, output, call.get('review_frames'))
    if probe(output, alpha=brief['alpha']) != brief['composition']:
        raise ValueError('Native motion media differs from approved clock')


def _validate_native_usage(root, brief, call, usage):
    """Record native choices against their actual frozen implementation files."""
    if brief['dependency_id'] == 'cinecode':
        return _validate_cinecode_usage(root, brief, call, usage)
    if brief['dependency_id'] == 'huashu-art-motion':
        from huashu_motion_adapter import native_templates
        choices = native_templates(PROJECT)
        eligible = {row['template_id'] for row in load_template_catalog(dependency_id='huashu-art-motion')
                    if row.get('production_eligible') is not False}
        frozen = {item['job_path']: item for item in call['project_files']}
        seen = set()
        if not isinstance(usage, list) or not usage:
            raise ValueError('Huashu completion requires actual native template usage')
        for item in usage:
            if (not isinstance(item, dict) or set(item) != {'card_id', 'variant', 'purpose', 'implementation_refs'}
                    or item['card_id'] not in choices or item['card_id'] in seen
                    or item['variant'] is not None or not isinstance(item['purpose'], str) or not item['purpose'].strip()
                    or not isinstance(item['implementation_refs'], list) or not item['implementation_refs']):
                raise ValueError('Huashu usage must name its actual original grammar/style/scene and purpose')
            if item['card_id'] not in eligible:
                raise ValueError('Huashu usage is outside the current qualified portrait output')
            seen.add(item['card_id'])
            for ref in item['implementation_refs']:
                actual = exact(root, ref)
                if (ref != frozen.get(ref['job_path']) or actual.suffix not in {'.json', '.js', '.mjs', '.html', '.md'}):
                    raise ValueError('Huashu usage must cite authored inputs frozen by the actual native render')
        if not {brief['template_id'], *brief['native_options']}.issubset(seen):
            raise ValueError('Huashu usage must retain the approved primary template and native options')
        return usage
    if not isinstance(usage, list) or not usage:
        raise ValueError('Shotcraft requires its actual native card and component usage')
    rows = {row['candidate_id'].rsplit('/', 1)[-1]: row
            for row in load_template_catalog(dependency_id='video-shotcraft')}
    frozen = {item['job_path']: item for item in call['project_files']}
    seen = set()
    primary = set()
    duration = brief['composition']['frames'] / 24
    for item in usage:
        if (not isinstance(item, dict)
                or set(item) != {'card_id', 'variant', 'purpose', 'implementation_refs'}
                or not isinstance(item.get('card_id'), str) or item['card_id'] not in rows
                or not (item.get('variant') is None or isinstance(item['variant'], str))
                or not isinstance(item.get('purpose'), str)
                or not item['purpose'].strip() or not isinstance(item['implementation_refs'], list)
                or not item['implementation_refs']):
            raise ValueError('Invalid actual Shotcraft native usage')
        card, variant = item['card_id'], item['variant']
        if ((card == 'ink-press' and variant is not None)
                or (card != 'ink-press' and variant not in {v['key'] for v in rows[card].get('styles', [])})
                or (card, variant) in seen):
            raise ValueError('Shotcraft usage requires unique original card and Gallery variant identities')
        seen.add((card, variant))
        if card == brief['template_id']:
            primary.add(variant)
        minimum = rows[card].get('min_duration_seconds')
        if minimum is not None and duration + 1e-6 < minimum:
            raise ValueError('Shotcraft usage cannot fit its original required action or hold')
        _check_native_timing(rows[card], [variant] if variant is not None else [], duration)
        for ref in item['implementation_refs']:
            actual = exact(root, ref)
            if (ref != frozen.get(ref['job_path'])
                    or actual.suffix not in {'.tsx', '.ts', '.jsx', '.js', '.mjs', '.html'}):
                raise ValueError('Shotcraft usage must cite actual implementation in the frozen native project')
    if not primary or not set(brief['native_options']).issubset(primary):
        raise ValueError('Shotcraft usage must retain the approved primary template and native options')
    return usage


def _validate_cinecode_usage(root, brief, call, usage):
    if not isinstance(usage, list) or len(usage) != 1 or not isinstance(usage[0], dict):
        raise ValueError('CineCode completion requires one approved original template usage')
    item = usage[0]
    if (set(item) != {'card_id', 'variant', 'purpose', 'implementation_refs'}
            or item['card_id'] != brief['template_id'] or item['variant'] is not None
            or not isinstance(item['purpose'], str) or not item['purpose'].strip()
            or not isinstance(item['implementation_refs'], list) or not item['implementation_refs']):
        raise ValueError('CineCode usage must retain the approved original template and actual purpose')
    loaded = {record['file']['job_path']: record for record in _cinecode_loaded_records(root, brief, call)}
    entry = brief['project_directory'] + '/' + call['argv'][3]
    used = set()
    for ref in item['implementation_refs']:
        actual = exact(root, ref)
        name = ref['job_path']
        record = loaded.get(name, {})
        if (ref != record.get('file') or name in used or
                (name != entry and (actual.suffix not in {'.js', '.mjs'} or 'script' not in record['destinations']
                                    or actual.is_relative_to(path(root, brief['project_directory']) / 'cinecode-deps')))):
            raise ValueError('CineCode usage must cite its captured HTML entry and loaded authored scripts')
        used.add(name)
    if entry not in used:
        raise ValueError('CineCode usage must include its captured HTML entry')
    return usage


def publish_completed(job_dir, brief_path, call_path, *, native_usage=None):
    job = _execution_job(job_dir)
    root = Path(job_dir).resolve(strict=True)
    brief_path = Path(brief_path).resolve(strict=True); brief_path.relative_to(root)
    payload = brief_path.read_bytes(); brief = validate_brief(payload)
    if brief['job_id'] != job.job_id:
        raise ValueError('Native motion brief belongs to another Job')
    from edit.hd.tools.visual_confirmation import require_native_dispatch
    require_native_dispatch(job, brief['dependency_id'], brief_path, payload=payload)
    caption_material = _inputs(root, brief)
    call = json.loads(Path(call_path).read_bytes()); _verify_call(root, brief, payload, call, caption_material=caption_material)
    target = path(root, brief['result_record_path'])
    if target.exists():
        raise ValueError('Preserve the completed native result and use a new revision')
    needs_usage = brief['dependency_id'] in {'cinecode', 'video-shotcraft', 'huashu-art-motion'}
    if needs_usage:
        _validate_native_usage(root, brief, call, native_usage)
    elif native_usage is not None:
        raise ValueError('Native card usage belongs to the Shotcraft workflow')
    result = {'schema_version': 3, 'status': 'completed', 'dependency_id': brief['dependency_id'],
              'job_id': brief['job_id'], 'template_id': brief['template_id'],
              'request_sha256': hashlib.sha256(payload).hexdigest(), 'media': call['media'],
              'media_probe': brief['composition'], 'alpha': brief['alpha'],
              'renderer_version': call['renderer_version'], 'render_call': descriptor(root, call_path)}
    if needs_usage:
        result['native_usage'] = native_usage
    artifacts.write_json_artifact(target, result)
    return target


def inspect_result(job_dir, payload, *, record_bytes=None):
    from native_result_reuse import inspect_unchanged
    brief = validate_brief(payload)
    source_root(dependency_id=brief['dependency_id'])
    data = record_bytes if record_bytes is not None else path(job_dir, brief['result_record_path']).read_bytes()
    return inspect_unchanged(PROJECT, job_dir, payload, data, brief, _inspect_result,
                             source_identity=('motion', brief['dependency_id']))


def _inspect_result(job_dir, payload, data):
    brief = validate_brief(payload); caption_material = _inputs(job_dir, brief); _template(brief)
    result = json.loads(data)
    schema = result.get('schema_version')
    if schema != 3:
        raise ValueError('Unknown native motion result schema')
    expected = {'status': 'completed', 'dependency_id': brief['dependency_id'],
                'job_id': brief['job_id'], 'template_id': brief['template_id'],
                'request_sha256': hashlib.sha256(payload).hexdigest(), 'media_probe': brief['composition'], 'alpha': brief['alpha']}
    if any(result.get(k) != v for k, v in expected.items()):
        raise ValueError('Native motion result differs from its request')
    call = json.loads(exact(job_dir, result['render_call']).read_bytes())
    _verify_call(job_dir, brief, payload, call, caption_material=caption_material)
    if brief['dependency_id'] in {'cinecode', 'video-shotcraft', 'huashu-art-motion'}:
        _validate_native_usage(job_dir, brief, call, result.get('native_usage'))
    elif 'native_usage' in result:
        raise ValueError('Native usage belongs to the Shotcraft workflow')
    if result['media'] != call['media'] or result['renderer_version'] != call['renderer_version']:
        raise ValueError('Native result differs from actual execution')
    return result


def load_result(job_dir, payload, *, expected_record, expected_renderer_version):
    brief = validate_brief(payload)
    if (not isinstance(expected_record, dict) or set(expected_record) != {'path', 'sha256', 'bytes'}
            or expected_record['path'] != brief['result_record_path']):
        raise ValueError('Approved native result descriptor is required')
    data = path(job_dir, expected_record['path']).read_bytes()
    if len(data) != expected_record['bytes'] or hashlib.sha256(data).hexdigest() != expected_record['sha256']:
        raise ValueError('Native result differs from frozen version')
    result = inspect_result(job_dir, payload, record_bytes=data)
    if result['renderer_version'] != expected_renderer_version:
        raise ValueError('Native renderer differs from frozen component')
    return result


def create_adapter(project_root, python_executable, brief_loader, *, dependency_id, renderer_version=None):
    from edit.hd.tools.broll_component_executor import ReferenceProcessAdapter, ReferenceProcessMedia
    requested = Path(project_root).absolute(); project = requested.resolve(strict=True)
    if requested != project:
        raise ValueError('Native motion project root must be canonical and nonsymlinked')
    source_root(project, dependency_id=dependency_id)
    from motion_native_runtime import check, renderer_version as runtime_renderer_version
    check(project, dependency_id=dependency_id, mode='reuse')
    renderer_version = renderer_version or runtime_renderer_version(dependency_id)
    entry_sha = sha(SKILL / ENTRY); launcher = Path(python_executable).absolute()
    launcher = launcher.parent.resolve(strict=True) / launcher.name

    def guarded_loader(job, recipe, component):
        from edit.hd.tools import visual_canary
        payload = brief_loader(job, recipe, component); brief = validate_brief(payload, dependency_id=dependency_id)
        plan = visual_canary.load_approved_visual_plan(job)
        segment = next(s for s in plan['segments'] if s['segment_id'] == recipe['segment_id'])
        arroll = visual_canary.approved_aroll_record(job, plan)
        if (json.loads(json.dumps(recipe)) != segment['shot_recipe'] or brief['job_id'] != job.job_id
                or brief['source_binding'] != {'aroll_sha256': arroll['sha256'], 'segment_id': segment['segment_id'],
                                               'start': segment['start'], 'end': segment['end']}
                or brief['template_request'] != json.loads(json.dumps(component['invocation_record']['template_request']))
                or component['template_id'] != dependency_id + '/' + brief['template_id']
                or component['source_sha256'] != entry_sha or sha(SKILL / ENTRY) != entry_sha
                or component['renderer_version'] != renderer_version
                or component['render_window'].get('start_frame') != 0
                or component['render_window'].get('end_frame') != brief['composition']['frames']
                or component['artifact_contract'] != {'width': 1080, 'height': 1920, 'fps': 24, 'alpha': brief['alpha']}):
            raise ValueError('Native motion differs from approved Job, recipe or clock')
        _template(brief, project); _inputs(job.job_dir, brief)
        return payload

    def media_loader(job, recipe, component, payload):
        from edit.hd.tools.visual_confirmation import native_result_descriptor
        expected = native_result_descriptor(job, recipe['segment_id'], component['component_id'], hashlib.sha256(payload).hexdigest())
        result = load_result(job.job_dir, payload, expected_record=expected, expected_renderer_version=renderer_version)
        rows = [{'job_path': expected['path'], 'sha256': expected['sha256']}, result['media']]
        return tuple(ReferenceProcessMedia('motion-' + hashlib.sha256(r['job_path'].encode()).hexdigest()[:32],
                                           r['job_path'], r['sha256']) for r in rows)

    return ReferenceProcessAdapter(adapter_id=dependency_id + '-native-skill-v1', dependency_id=dependency_id,
        approved_executor='reference_adapter', dependency_root=SKILL, entrypoint=ENTRY,
        entrypoint_sha256=entry_sha, producer_version=VERSION, primary_renderer=primary_renderer(dependency_id),
        renderer_version=renderer_version, artifact_media_type='video', launcher=launcher,
        launcher_sha256=sha(launcher), self_contained_wrapper=True, brief_loader=guarded_loader,
        media_loader=media_loader, timeout_seconds=120,
        argv_template=('{launcher}', '{entrypoint}', '--skill-root', str(SKILL), '--dependency-id', dependency_id,
                       '--brief', '{brief_path}', '--media-manifest', '{media_manifest_fd}', '--output', '{output_path}'))


def create_binding(adapter, brief_bytes):
    brief = validate_brief(brief_bytes, dependency_id=adapter.dependency_id)
    return {'producer_type': 'dependency', 'dependency_id': adapter.dependency_id, 'entrypoint': ENTRY,
            'producer_version': VERSION, 'primary_renderer': primary_renderer(adapter.dependency_id), 'renderer_version': adapter.renderer_version,
            'template_origin': 'custom_fallback', 'template_id': adapter.dependency_id + '/' + brief['template_id'],
            'template_version': VERSION, 'adaptation_level': 'structural',
            'verification_id': hashlib.sha256((adapter.entrypoint_sha256 + hashlib.sha256(brief_bytes).hexdigest()).encode()).hexdigest(),
            'source_entrypoint': ENTRY, 'source_sha256': adapter.entrypoint_sha256,
            'semantic_families': [brief['template_request']['semantic_family']],
            'capacity': {'min_units': 1, 'max_units': brief['template_request']['information_units']},
            'brief_sha256': hashlib.sha256(brief_bytes).hexdigest(),
            'invocation_record': {'argv': [str(adapter.launcher), ENTRY, '--dependency-id', adapter.dependency_id],
                                  'status': 'planned', 'exit_code': None, 'template_request': brief['template_request']}}


def create_artifact_probe(*, ffprobe_executable):
    from edit.hd.tools.material_adapter import create_artifact_probe as factory
    return factory(ffprobe_executable=ffprobe_executable)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skill-root', type=Path)
    parser.add_argument('--project-root', type=Path, default=PROJECT)
    parser.add_argument('--dependency-id', required=True, choices=SOURCES)
    parser.add_argument('--probe', action='store_true')
    parser.add_argument('--brief', type=Path); parser.add_argument('--job-dir', type=Path, default=os.environ.get('BROLL_JOB_DIR'))
    parser.add_argument('--capture-render', action='store_true'); parser.add_argument('--argv-json')
    parser.add_argument('--native-preparations-json', help='Selected MG 3D native Blender steps')
    parser.add_argument('--publish', action='store_true'); parser.add_argument('--call', type=Path)
    parser.add_argument('--native-usage', type=Path, help='Actual native template usage JSON array')
    parser.add_argument('--media-manifest', type=Path); parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.probe:
        from motion_native_runtime import check
        source_root(args.project_root, dependency_id=args.dependency_id)
        check(args.project_root, dependency_id=args.dependency_id)
        print(json.dumps({'schema_version': 1, 'dependency_id': args.dependency_id, 'entrypoint': ENTRY,
              'producer_version': VERSION, 'adapter_identity': {'adapter_type': 'ReferenceProcessAdapter',
              'approved_executor': 'reference_adapter', 'primary_renderer': primary_renderer(args.dependency_id)}}))
    elif args.capture_render:
        print(capture_render(args.job_dir, args.brief, json.loads(args.argv_json),
              native_preparations=json.loads(args.native_preparations_json) if args.native_preparations_json else None))
    elif args.publish:
        print(publish_completed(args.job_dir, args.brief, args.call,
              native_usage=json.loads(args.native_usage.read_bytes()) if args.native_usage else None))
    else:
        job = _execution_job(args.job_dir)
        payload = args.brief.read_bytes(); brief = validate_brief(payload, dependency_id=args.dependency_id)
        if brief['job_id'] != job.job_id:
            raise ValueError('Native motion brief belongs to another Job')
        manifest = json.loads(args.media_manifest.read_bytes())
        if manifest['brief_sha256'] != hashlib.sha256(payload).hexdigest():
            raise ValueError('Frozen native motion request differs')
        files = {r['media_ref']: r for r in manifest['media']}
        def read(name):
            row = files['motion-' + hashlib.sha256(name.encode()).hexdigest()[:32]]
            data = Path('/dev/fd/' + str(row['fd'])).read_bytes()
            if hashlib.sha256(data).hexdigest() != row['sha256'] or len(data) != row['byte_length']:
                raise ValueError('Frozen native motion file differs')
            return data
        result = json.loads(read(brief['result_record_path']))
        if (result['request_sha256'] != hashlib.sha256(payload).hexdigest() or result['status'] != 'completed'
                or result['dependency_id'] != args.dependency_id):
            raise ValueError('Frozen native motion result differs')
        video = read(result['media']['job_path'])
        if hashlib.sha256(video).hexdigest() != result['media']['sha256'] or len(video) != result['media']['byte_count']:
            raise ValueError('Frozen native media differs from frozen output')
        args.output.write_bytes(video)
        print(json.dumps({'dependency_id': args.dependency_id, 'template_id': brief['template_id'],
                          'output_sha256': hashlib.sha256(video).hexdigest()}))


if __name__ == '__main__':
    main()
