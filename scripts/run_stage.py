#!/usr/bin/env python3
"""Produce directly from real inputs and authorization; the user accepts the final film."""
from __future__ import annotations
from package_paths import PACKAGE_ROOT

import argparse
import copy
from functools import wraps
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter

SKILL = PACKAGE_ROOT


def _creative_adapters():
    from edit.hd.tools.dependency_contracts import CREATIVE_SKILL_ADAPTERS
    return CREATIVE_SKILL_ADAPTERS


def _operation(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        project = kwargs.get('project', args[1] if function.__name__ == 'execute_stage' and len(args) > 1 else None)
        setup_paths(project)
        from edit.hd.tools.startup import operation_scope
        with operation_scope() as operation:
            try:
                result = function(*args, **kwargs)
            except Exception as error:
                error.add_note('operation_timing=' + json.dumps(operation.metrics()))
                raise
            return {**result, 'operation_timing': operation.metrics()}
    return wrapped


def verify_skill_package(root: Path | None = None) -> dict:
    from verify_skill_release import verify_release
    report = verify_release(root or SKILL)
    if report['status'] != 'pass':
        raise ValueError('Skill package verification failed: ' + '; '.join(report['failures']))
    return report


def setup_paths(project_root: str | Path | None = None) -> Path:
    project = Path(project_root or SKILL).resolve()
    for path in (project, SKILL / 'scripts'):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))
    return project


def _json(path: Path) -> dict:
    value = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise ValueError(f'Expected a JSON object: {path}')
    return value


def _path(job, value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else job.job_dir / path


def _startup(job, project: Path) -> None:
    """Refresh stale checks without rewriting identity or configuration approval."""
    from edit.hd.tools import startup, state
    try:
        startup.require_startup(job)
        return
    except state.WorkflowError as error:
        if not any(message in str(error) for message in (
            'preflight is stale', 'preflight does not match the approved visual plan',
        )):
            raise
    command = [sys.executable, str(SKILL / 'scripts/project_python.py'),
               '--project-root', str(project), '--', str(SKILL / 'scripts/dependency_preflight.py'),
               '--manifest', str(SKILL / 'references/dependency-manifest.json'),
               '--project-root', str(project), '--job-context', str(job.root / 'job-context.json'),
               '--output', str(job.job_dir / 'manifests/dependency-preflight.json'), '--summary-only']
    plan = job.job_dir / '07-visual-direction/visual-plan.json'
    if plan.is_file() and job.stages['visual_direction']['status'] == 'completed':
        command += ['--visual-plan', str(plan)]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode:
        raise ValueError('Dependency preflight failed: ' + (result.stdout or result.stderr)[-2000:])
    startup.require_startup(job)


def _summary(job, stage: str, **extra) -> dict:
    result = {'job_id': job.job_id, 'job_dir': str(job.job_dir),
              'stage': stage, 'status': job.stages[stage]['status'],
              'revision': job.revision, 'artifacts': job.stages[stage]['artifacts'], **extra}
    if stage == 'cover' and result['status'] == 'completed':
        from edit.hd.tools import cover
        result['cover'] = cover.opening_cover_record(job)
        result['opening_cover_confirmed'] = cover.opening_cover_approval(job) is not None
        if not result['opening_cover_confirmed']:
            result['actions'] = [_confirm_cover_action(result['cover'])]
    if stage == 'visual_direction' and result['status'] == 'ready':
        table = next((r['path'] for r in result['artifacts']
                      if r['path'].endswith('/storyboard.md')), None)
        if table:
            result['storyboard'] = table
            if not result.get('user_confirmed') and not any(
                r['path'].startswith('manifests/visual-authorization-r') for r in result['artifacts']
            ):
                result['storyboard_markdown'] = (job.job_dir / table).read_text(encoding='utf-8')
                result.setdefault('next', '把八列全片分镜和表尾生成用量直接贴在聊天正文，请用户确认一次。')
    if stage == 'delivery' and result['status'] == 'completed':
        from edit.hd.tools import delivery_approval
        result.update(delivery_approval.current_delivery_status(job))
        if result['delivery_status'] == 'delivered':
            from export_delivery import preview_cover_paths
            result.update(preview_cover_paths(job))
            result['next'] = '请用户观看本版视频并确认，确认后发布到正式作品目录。'
        elif result['delivery_status'] == 'accepted':
            from export_delivery import exported_paths
            result.update(exported_paths(job))
    return result


def _finish_stage(job_dir: Path, stage: str, **extra) -> dict:
    from edit.hd.tools import state, delivery_approval
    job = state.load_job(job_dir)
    if job.stages[stage]['status'] == 'ready':
        state.complete(job, stage)
    if stage == 'delivery' and job.stages[stage]['status'] == 'completed':
        receipt = delivery_approval.record_delivery(job)
        acceptance = receipt.with_name('accepted.json')
        if acceptance.exists() or acceptance.is_symlink():
            from export_delivery import export_delivery
            export_delivery(job)
    return _summary(job, stage, **extra)


def _review(job, stage: str, review: dict) -> dict:
    """Record real adoption of the current cover, storyboard or delivered film."""
    from edit.hd.tools import cover, delivery_approval, visual_confirmation, state
    if (review.get('stage') != stage
            or (stage == 'visual_direction' and (type(review.get('revision')) is not int
                                                 or not 0 <= review['revision'] <= job.revision))
            or review.get('job_id') != job.job_id or review.get('job_dir') != str(job.job_dir)
            or review.get('artifacts') != job.stages[stage]['artifacts']
            or not isinstance(review.get('user_confirmation'), str)
            or not review['user_confirmation'].strip()):
        raise ValueError('User confirmation must identify this Job, revision and exact current artifacts')
    if stage == 'cover':
        cover.confirm_opening_cover(job, review.get('cover'), review['user_confirmation'])
        return _summary(job, stage)
    if stage == 'visual_direction':
        visual_confirmation.save_user_confirmation(job, {**review, 'revision': job.revision})
        return _summary(job, stage, user_confirmed=True)
    if stage == 'delivery':
        final = next(r for r in job.stages[stage]['artifacts'] if r['path'] == '12-delivery/final.mp4')
        manifest = next(r for r in job.stages[stage]['artifacts'] if r['path'] == '12-delivery/delivery-manifest.json')
        delivery_approval.approve_delivery(job, delivery_manifest_sha256=manifest['sha256'],
            delivery_sha256=final['sha256'], user_confirmation=review['user_confirmation'])
        from export_delivery import export_delivery
        export_delivery(job)
        return _summary(state.load_job(job.job_dir), stage)
    raise ValueError('Only the final 9:16 cover, storyboard and delivered film consume user confirmation')


def _confirm_cover_action(record):
    return {'action': 'confirm_opening_cover', 'stage': 'cover', 'cover': record,
            'required': '展示这张实际的 9:16 封面，收到用户采用原话后提交 cover 确认。'}


def run_speech_cleanup(job_dir: Path, project: Path, video_use_result: Path | None = None,
                       invocation_path: Path | None = None, cleanup_plan: Path | None = None,
                       *, word_timing_review: dict | list[dict] | None = None) -> dict:
    from edit.hd.tools import speech_edit_v2, state
    job = state.load_job(job_dir)
    generation = job_dir / '05-speech-cleanup'
    if video_use_result is not None:
        if invocation_path is None:
            return _summary(job, 'speech_cleanup', actions=[{'action':'provide_transcription_invocation', 'argument':'--invocation-json'}])
        speech_edit_v2.prepare_transcription(
            job, video_use_result=_path(job, video_use_result),
            invocation=_json(_path(job, invocation_path)), word_timing_review=word_timing_review,
        )
        job = state.load_job(job_dir)
    elif not (generation / 'report.json').is_file():
        return _summary(job, 'speech_cleanup', actions=[{'action':'provide_transcription_result', 'arguments':['--video-use-result', '--invocation-json']}])
    if cleanup_plan is not None:
        speech_edit_v2.prepare_cleanup_proposal(job, plan=_json(_path(job, cleanup_plan)))
    result = _summary(state.load_job(job_dir), 'speech_cleanup')
    if not (generation / 'cleanup-proposal.json').is_file():
        result['actions'] = [{'action':'provide_cleanup_plan', 'argument':'--cleanup-plan'}]
        result['next'] = '按原稿校对并提供 --cleanup-plan，复用当前转写，不重复识别。'
    return result


def run_visual_direction(job_dir: Path, project: Path, director_brief: Path | None = None,
                         treatment: Path | None = None, reviewed_visual_text: Path | None = None,
                         *, confirmed_local_list=None, storyboard_plan=None, storyboard_source=None) -> dict:
    from edit.hd.tools import state, visual_plan, visual_confirmation, avatar_profile, contract_artifacts
    job = state.load_job(job_dir)
    if director_brief is None or treatment is None:
        return _summary(job, 'visual_direction', actions=[{
            'action': 'provide_visual_plan', 'arguments': ['--director-brief', '--treatment'],
            'portrait_design': _portrait_design(),
            'next': '用 references/visual-quality-contract.md 从剪后原话一次定齐贴片和 B-roll，先设计画面再选模板。'
                    '先定整段的场景风格、主色和材质，同一人物或物件跨镜保留可辨识的外观，'
                    '让上一镜的结果能接上下一镜的动作。按全片安排不同的场景、机位和主体动作，'
                    '从每句的看点决定用人物互动、动作特写还是资料局部。真人表情或手势承担主要含义时留给真人。'
                    '每项 visual_task 写清观众能看见谁或什么、在什么场景、因什么开始、如何作用于哪个对象、'
                    '以及结束时停在哪个可辨的结果。对照写清同屏比较的两个具体对象。'
                    '贴片用 overlay_action，有动作的 B-roll 用组件的 scene_action 写主体 subject、起点 initial_state、'
                    '运动 movement 和落点 result。用组件 timing 绑定口播中的起势、落定和阅读停留。'
                    '用 portrait_design 的竖屏和字号定主体尺度、视觉重心、留白、文字的位置与占用空间，'
                    '把关键道具、动作接触点或屏内结果留给主要画面，必要时在动作落定后切到同一物件的近景。'
                    '并列时给双方相称的空间，核心文字在对应口播前后以实色稳定出现。'
                    '完整动作给脸、手势、字幕、小窗和编号留位。名称、数值和结果优先放在对应物件的可见面。'
                    'visible_text 只写观众需要读的字。需要辨认的原文、资料或数值可直接作为主要画面。'
                    '需要展示完整操作时安排为 B-roll。按本镜所需的具体物件、动作和可读空间匹配一次，'
                    '在适配候选内依次最大化渠道、最大化模板并校时。'}])
    reviewed = _json(_path(job, reviewed_visual_text)) if reviewed_visual_text else None
    director = _json(_path(job, director_brief))
    planned = avatar_profile.plan_avatar_policy(director['segments'])
    if planned['actions']:
        return _summary(job, 'visual_direction', prepared=False, needs_visual_preparation=True,
            actions=planned['actions'],
            next='宿主按目标时窗延续原生末态，保留原声与编号；重新准备brief、绑定、完整口播引用、阅读窗和真实头像采样后重入本阶段。未支持安全末态保持时先内部调整草稿，不请求额外用户确认。')
    if planned['segments'] != director['segments']:
        director = {**director, 'segments': planned['segments']}
        digest = contract_artifacts.sha256_json(director)[:16]
        normalized = job.job_dir / '07-visual-confirmation' / 'drafts' / (digest + '.json')
        normalized.parent.mkdir(parents=True, exist_ok=True)
        contract_artifacts.write_json_artifact(normalized, director)
        director_brief = normalized
    source = visual_confirmation.prepare_visual_confirmation(job, _path(job, director_brief),
        _path(job, treatment), reviewed_visual_text=reviewed, confirmed_local_list=confirmed_local_list,
        storyboard_plan=storyboard_plan, storyboard_source=storyboard_source)
    current = state.load_job(job_dir)
    result = (resume_visual_direction(current, project) if confirmed_local_list is not None
              else _summary(current, 'visual_direction'))
    result['confirmation_source'] = str(source.relative_to(job.job_dir))
    return result


def run_storyboard(job_dir: Path, project: Path, source: object, reviewed_visual_text=None,
                   *, compile_only: bool = False) -> dict:
    from edit.hd.tools import contract_artifacts, motion_capabilities, state, storyboard, visual_confirmation, visual_plan

    job = state.load_job(job_dir)
    if source is None:
        return _summary(job, 'visual_direction', actions=[{
            'action': 'provide_storyboard',
            'argument': '--storyboard',
            'reference': 'references/storyboard-contract.md',
            'required': 'Submit one full-film storyboard with one cleaned spoken sentence per body shot.',
            'next': ('先按全片安排有独立含义的贴片、真人口播的身后大字和整屏 B-roll。'
                     '在开场、转折、证据、结果和收尾找有画面价值的时窗。'
                     '逐镜写清主体、动作、必要近景和结果，再选原生渠道。'
                     '用现有 overlay、rear_keywords 和 dialogue_bubbles 记录具体内容与词钟。'),
        }])
    if type(compile_only) is not bool:
        raise ValueError('storyboard_compile_only must be a boolean')
    state.require_runnable(job, 'visual_direction')
    payload = _json(_path(job, source)) if isinstance(source, (str, Path)) else source
    speech = motion_capabilities._approved_speech(job.job_dir)
    if not speech:
        raise ValueError('storyboard requires the approved edited speech clock')
    timeline = _json(visual_plan._approved_artifact(
        job, 'edit_structure', '06-edit-structure/timeline-map.json'))
    reused = payload.get('reuse_generation_steps', [])
    if reused:
        stage = job.stages['visual_direction']
        lineage = [{k: record[k] for k in ('path', 'sha256', 'bytes')} for record in stage['lineage']
                   if record['path'].endswith('/' + visual_confirmation.MAPPING)]
        if (stage['status'] != 'needs_revision' or len(lineage) != 1 or not isinstance(reused, list)
                or any(not isinstance(step_id, str) for step_id in reused) or len(set(reused)) != len(reused)):
            raise ValueError('generation reuse requires unique step IDs and the current scoped revision')
        mapping = _json(visual_confirmation._exact(job.job_dir, lineage[0]))
        _, prior = visual_confirmation._validate_source(job.job_dir, mapping['source_approval'], job_id=job.job_id)
        completed = {item['step_id'] for item in visual_confirmation._completed_generations(job, prior)}
        previous_steps = {step['id']: step for step in prior['generation_steps']}
        proposed_steps = {step['id']: step for step in visual_confirmation._steps(payload.get('production', {}))}
        if any(step_id not in completed or proposed_steps.get(step_id) != previous_steps[step_id] for step_id in reused):
            raise ValueError('generation reuse requires an exact completed step from the previous storyboard')
    compiled = storyboard.compile_storyboard(payload, speech, body_frames=round(timeline['output_duration'] * 24),
                                             reused_generation_steps=frozenset(reused))
    directory = job.job_dir / '07-visual-confirmation' / 'storyboard-drafts' / contract_artifacts.sha256_json(payload)[:16]
    directory.mkdir(parents=True, exist_ok=True)
    director_path, treatment_path = (directory / 'director.json', directory / 'treatment.json')
    contract_artifacts.write_json_artifact(director_path, compiled.director)
    contract_artifacts.write_json_artifact(treatment_path, compiled.treatment)
    if compile_only:
        return _summary(job, 'visual_direction', storyboard_compiled=True, actions=[],
                        compiled_director=str(director_path), compiled_treatment=str(treatment_path))
    return run_visual_direction(job_dir, project, director_path, treatment_path, reviewed_visual_text,
                                storyboard_plan=compiled.plan, storyboard_source=payload)


def _validate_prepared_native_inputs(job, project, director, treatment, *, planned=(), check_expressions=False):
    # Only exact future-input bindings are absent from this view. Prepared
    # bindings, even broken ones next to a planned item, retain every gate.
    prepared = {**director, 'segments': [{**segment, 'bindings': {
        cid: binding for cid, binding in segment.get('bindings', {}).items()
        if (segment['segment_id'], cid) not in planned}} for segment in director['segments']]}
    from lemo_wake_adapter import validate_selected_inputs
    from talkcraft_skill_adapter import validate_selected_inputs as validate_talkcraft_inputs
    from motion_native_skill_adapter import validate_selected_inputs as validate_motion_inputs
    validate_selected_inputs(job, prepared, treatment)
    validate_talkcraft_inputs(job, prepared, treatment)
    validate_motion_inputs(job, prepared, treatment)
    for name in ('papercraft_native_adapter', 'anidoodle_native_adapter', 'sweety_native_adapter', 'garden_native_adapter', 'lemo_animi_native_adapter'):
        _module(name).validate_selected_inputs(job, prepared, treatment)
    _validate_selected_native_sources(job, prepared, treatment)
    _validate_existing_native_schemas(job, project, prepared, treatment, check_expressions=check_expressions)
    _validate_selected_lemo_workflows(job, project, prepared, treatment)
    _validate_selected_native_parent_layouts(job, prepared, treatment)
    _validate_selected_hw_word_anchors(job, prepared, treatment)


def _validate_existing_native_schemas(job, project, director, treatment, *, check_expressions=False):
    from edit.hd.tools import motion_capabilities as motion
    from edit.hd.tools.motion_match_cache import selected_expression_bases, validate_native_expression
    from edit.hd.tools.semantic_visual_plan import component_semantic_rows, component_use
    targets = [(segment, component, segment.get('bindings', {}).get(component['component_id'], {}))
               for segment in director['segments'] for component in segment['visual_strategy']['components']
               if segment.get('bindings', {}).get(component['component_id'], {}).get('producer_type') == 'dependency']
    if not targets:
        return
    semantic_rows = component_semantic_rows(treatment) if check_expressions else {}
    expressions = selected_expression_bases(treatment) if check_expressions else {}
    catalog = motion.load_catalog(project)
    selection = treatment.get('skill_selection', {})
    selected = {(a['segment_id'], a['component_id']): a['candidate_id']
                for a in [*selection.get('assignments', []), *selection.get('overlay_assignments', [])]}
    scenes = {(s.get('segment_id'), s.get('component_id')): s for s in treatment.get('scenes', [])}
    for segment, component, binding in targets:
        cid = component['component_id']
        candidates = [row for row in catalog if all(row.get(field) == binding.get(field)
                      for field in ('dependency_id', 'entrypoint', 'template_id'))
                      and (selected.get((segment['segment_id'], cid)) is None
                           or row['candidate_id'] == selected[(segment['segment_id'], cid)])]
        if len(candidates) != 1:
            raise ValueError('existing native brief has no exact selected route validator')
        key = (segment['segment_id'], cid)
        brief = _json(_path(job, scenes[key]['brief_path']))
        report = motion._native_input_check(project, candidates[0], brief, job_dir=job.job_dir,
            segment=segment, component_id=cid, use=component_use(segment, component))
        if report['status'] != 'pass':
            raise ValueError('existing native brief is invalid: ' + str(report))
        if check_expressions:
            validate_native_expression(brief, semantic_rows[key], expressions.get(key))


def _validate_selected_native_sources(job, director: dict, treatment: dict) -> None:
    """Catch missing or changed native inputs before approving their execution."""
    from edit.hd.tools.startup import _operation_cache
    from native_result_reuse import input_file_digest
    cache = _operation_cache(SKILL)
    scenes = {(s.get('segment_id'), s.get('component_id')): s
              for s in treatment.get('scenes', [])}
    for segment in director.get('segments', []):
        for cid, binding in segment.get('bindings', {}).items():
            if binding.get('producer_type') != 'dependency':
                continue
            scene = scenes.get((segment['segment_id'], cid))
            if not scene or not isinstance(scene.get('brief_path'), str):
                raise ValueError('selected native input is missing its scene brief')
            payload = _path(job, scene['brief_path']).read_bytes()
            if hashlib.sha256(payload).hexdigest() != binding.get('brief_sha256'):
                raise ValueError('selected native input brief differs from its binding')
            brief = json.loads(payload)
            inputs = brief.get('assets', []) + brief.get('files', [])
            inputs.extend(brief.get('materials', []))
            inputs.extend(brief[field] for field in ('hand', 'image', 'speech') if isinstance(brief.get(field), dict))
            if isinstance(brief.get('entry'), dict):
                inputs.append(brief['entry'])
            for item in inputs:
                records = [(item.get('job_path'), item.get('sha256'))]
                provenance = item.get('provenance', {})
                if 'record_path' in provenance:
                    records.append((provenance['record_path'], provenance.get('record_sha256')))
                for name, digest in records:
                    if name is None:
                        continue
                    source = _path(job, name)
                    if (source.is_symlink() or not source.resolve().is_relative_to(job.job_dir.resolve())
                            or input_file_digest(job.job_dir, source, cache=cache) != digest):
                        raise ValueError(f'selected native source changed: {segment["segment_id"]}/{cid}: {name}')
            if (binding.get('dependency_id') == 'hyperframes-native-adaptation'
                    and binding.get('entrypoint') == 'scripts/hyperframes_native_adapter.py'):
                from hyperframes_native_adapter import check_runtime, sha
                runtime, _ = check_runtime(SKILL)
                if sha(runtime['route_sources'][brief['upstream_route']]) != brief['source_pins']['sha256']:
                    raise ValueError('selected HyperFrames original source pin differs from the actual registered route')
                text = _path(job, brief['entry']['job_path']).read_text()
                if not (re.search(r'<head(?:\s|>)', text, re.I) and re.search(r'<body(?:\s|>)', text, re.I)):
                    raise ValueError('selected HyperFrames scene needs an explicit head and body to retain mounted styles')
                if re.search(r'<template(?:\s|>)', text, re.I) and 'data-composition-src' not in text:
                    raise ValueError('selected HyperFrames mountable template needs a full scene host')
                urls = re.findall(r'''(?:src|url)\s*(?:=|\()\s*["']?([^"')\s>]+)''', text)
                allowed = {'vendor/gsap.min.js', *(a['scene_path'] for a in brief['assets'])}
                if (any(url not in allowed for url in urls)
                        or re.search(r'fetch\s*\(|https?://|<audio|<video|@import',
                                     text.replace('http://www.w3.org/2000/svg', ''))):
                    raise ValueError('selected HyperFrames entry differs from its frozen local assets')


def _validate_selected_lemo_workflows(job, project: Path, director: dict, treatment: dict) -> None:
    """Read the actual native workflow before freezing or paying for a plan."""
    from upstream_scene_adapter import validate_brief, validate_workflow
    scenes = {(s.get('segment_id'), s.get('component_id')): s
              for s in treatment.get('scenes', [])}
    for segment in director.get('segments', []):
        for cid, binding in segment.get('bindings', {}).items():
            if binding.get('dependency_id') != 'lemo-opuscar':
                continue
            scene = scenes.get((segment['segment_id'], cid))
            if not scene or not isinstance(scene.get('brief_path'), str):
                raise ValueError('selected Lemo workflow is missing its scene brief')
            payload = _path(job, scene['brief_path']).read_bytes()
            if hashlib.sha256(payload).hexdigest() != binding.get('brief_sha256'):
                raise ValueError('selected Lemo workflow brief differs from its binding')
            brief = validate_brief(payload)
            with tempfile.TemporaryDirectory(prefix='.lemo-input-check-', dir=job.job_dir) as directory:
                root = Path(directory)
                for item in brief['files']:
                    source = _path(job, item['job_path'])
                    if source.is_symlink() or not source.resolve().is_relative_to(job.job_dir.resolve()):
                        raise ValueError('selected Lemo source must belong to this Job')
                    data = source.read_bytes()
                    if hashlib.sha256(data).hexdigest() != item['sha256']:
                        raise ValueError('selected Lemo workflow source changed')
                    target = root / item['scene_path']
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                validate_workflow(brief, root, project / 'vendor/lemo-opuscar')


def _validate_selected_native_parent_layouts(job, director: dict, treatment: dict) -> None:
    """Check selected native parent geometry against the real compiler."""
    from edit.hd.tools import visual_plan
    from overlay_studio_adapter import validate_brief, validate_parent_layout
    from huashu_stat_adapter import validate_brief as validate_stat_brief
    scenes = {(s.get('segment_id'), s.get('component_id')): s
              for s in treatment.get('scenes', [])}
    for segment in director.get('segments', []):
        selected = {cid: b for cid, b in segment.get('bindings', {}).items()
                    if b.get('dependency_id') in {'overlay-studio-native', 'useanimations'}
                    or (b.get('dependency_id') == 'huashu-motion-native'
                        and b.get('template_id') == 'huashu-motion/talking-head-stat')}
        if not selected:
            continue
        strategy = segment['visual_strategy']
        router = visual_plan._load_router_module()
        components = {component['component_id']: router.component_geometry(
            component, strategy['composition'], round((segment['end'] - segment['start']) * 24),
            index=index, dependency_id=selected[component['component_id']]['dependency_id'])
            for index, component in enumerate(strategy['components']) if component['component_id'] in selected}
        for cid, binding in selected.items():
            scene = scenes.get((segment['segment_id'], cid))
            if not scene or not isinstance(scene.get('brief_path'), str):
                raise ValueError('selected native parent layout is missing its scene brief')
            payload = _path(job, scene['brief_path']).read_bytes()
            if hashlib.sha256(payload).hexdigest() != binding.get('brief_sha256'):
                raise ValueError('selected native parent layout brief differs from its binding')
            if binding['dependency_id'] == 'overlay-studio-native':
                validate_parent_layout(validate_brief(payload), components[cid])
            elif binding['dependency_id'] == 'useanimations':
                from useanimations_native_adapter import validate_brief as validate_icon_brief
                if validate_icon_brief(payload)['parent_safe_zone'] != components[cid]['render_window']['safe_zone']:
                    raise ValueError('useAnimations parent safe zone differs from the compiled layout')
            elif validate_stat_brief(payload)['parent_safe_zone'] != components[cid]['render_window']['safe_zone']:
                raise ValueError('selected Stat parent safe zone differs from the compiled layout')


def _validate_selected_hw_word_anchors(job, director: dict, treatment: dict) -> None:
    """Validate selected HW briefs before the visual proposal is frozen."""
    from hyperframes_hw_pipeline_adapter import _checked_brief, _validate_word_anchors

    scenes = {(item.get('segment_id'), item.get('component_id')): item
              for item in treatment.get('scenes', []) if isinstance(item, dict)}
    segments = {item.get('segment_id'): item for item in director.get('segments', [])}
    node = Path(shutil.which('node') or 'node')
    for segment_id, segment in segments.items():
        for component in segment.get('visual_strategy', {}).get('components', []):
            component_id = component.get('component_id')
            binding = segment.get('bindings', {}).get(component_id, {})
            if (binding.get('dependency_id') != 'hyperframes'
                    or binding.get('entrypoint') != 'scripts/render_hyperframes_hw_pipeline.cjs'):
                continue
            scene = scenes.get((segment_id, component_id))
            if not scene or not isinstance(scene.get('brief_path'), str):
                raise ValueError('selected HW component is missing its treatment scene brief')
            brief_path = _path(job, scene['brief_path'])
            payload = brief_path.read_bytes()
            if hashlib.sha256(payload).hexdigest() != binding.get('brief_sha256'):
                raise ValueError('selected HW brief does not match its binding')
            brief = _checked_brief(node, payload)
            try:
                _validate_word_anchors(job, segment, brief)
            except ValueError as error:
                raise ValueError(
                    f"HW word-anchor validation failed for {segment_id}/{component_id}: {error}") from error


def _parent_subtitle_layout(segment: dict) -> dict:
    from edit.hd.tools.subtitles_v2 import subtitle_layout

    strategy = segment['visual_strategy']
    bindings = segment.get('bindings', {})
    base_template = next((bindings.get(component['component_id'], {}).get('template_id')
                          for component in strategy['components'] if component.get('layer_role') == 'base'), None)
    zones, placement = subtitle_layout(strategy['mode'], strategy.get('composition', {}),
                                       base_template=base_template)
    return {'safe_zones': zones, 'placement': placement}


def _portrait_design() -> dict:
    defaults = _json(SKILL / 'references/production-defaults.json')
    return {'canvas': defaults['canvas'], 'target_font_px': defaults['motion_text']['target_font_px']}


def _visual_layout_requirements(segment: dict) -> dict:
    from edit.hd.tools.visual_strategy import PHONE_TOP_SAFE_Y

    requirements = {'parent_subtitle_layout': _parent_subtitle_layout(segment),
                    'portrait_content_top_px': PHONE_TOP_SAFE_Y}
    if segment['visual_strategy'].get('composition', {}).get('family') == 'aroll_with_overlay':
        from edit.hd.tools.segment_render import overlay_group_target

        requirements['overlay_group_target'] = overlay_group_target()
    return requirements


def resume_visual_direction(job, project: Path, payload: dict | None = None) -> dict:
    """Continue approved work; real host tool results arrive via input-json."""
    from edit.hd.tools import state, visual_confirmation as confirmation, visual_plan
    from edit.hd.tools import generation_channels, generation_queue, contract_artifacts
    data = payload or {}
    authorized = confirmation.validate_visual_authorization(job)
    if any(r['path'].endswith('/' + confirmation.MAPPING) for r in job.stages['visual_direction']['artifacts']):
        confirmation.validate_visual_authorization(job, require_realized=True)
        state.complete(job, 'visual_direction')
        return _summary(state.load_job(job.job_dir), 'visual_direction', production_completed=True)
    for result in data.get('generation_results', []):
        generation_channels.record_result(job.job_dir, result['action'], result['response'],
            queried_task_ids=result.get('queried_task_ids'))
    preparations = data.get('gbro_frame_preparations', [])
    if not isinstance(preparations, list):
        raise ValueError('gbro_frame_preparations must contain actual preparation descriptors')
    for descriptor in preparations:
        confirmation.record_gbro_frame_preparation(job, descriptor)
    proposal = authorized['source']
    inputs = proposal['inputs']
    realized = data.get('realization') or {}
    director = _path(job, realized.get('director_brief', inputs['director']['path']))
    treatment = _path(job, realized.get('treatment', inputs['treatment']['path']))
    reviewed = realized.get('reviewed_visual_text') or inputs.get('reviewed_visual_text', {}).get('path')
    draft, scene_plan = _json(director), _json(treatment)
    confirmation.validate_realization_draft(job, draft, scene_plan, native_targets=set())
    frozen_treatment = confirmation._read(confirmation._exact(job.job_dir, inputs['treatment']))
    handoffs = confirmation._semantic_handoffs(frozen_treatment, authorized['payload']['source'])
    segments_by_id = {segment['segment_id']: segment for segment in draft['segments']}
    scene_order = sorted(draft['segments'], key=lambda segment: segment['start'])
    previous_scenes = {current['segment_id']: previous['segment_id']
                       for previous, current in zip(scene_order, scene_order[1:])}
    evidence_by_scene = {}
    for (sid, _), handoff in handoffs.items():
        row = handoff['semantic_row']
        if row.get('visual_evidence'):
            evidence_by_scene.setdefault(sid, {})[row['row_id']] = row
    storyboard = (confirmation.load_approved_storyboard(job, authorization=authorized)
                  if 'storyboard' in inputs else None)
    dialogue_by_scene = {}
    for row in storyboard['rows'] if storyboard is not None else ():
        if cues := row.get('dialogue_bubbles'):
            dialogue_by_scene.setdefault(row['segment_id'], []).extend(cues)
    for (sid, cid), handoff in handoffs.items():
        if evidence := handoff['semantic_row'].get('visual_evidence'):
            direction = {'visual_evidence': copy.deepcopy(evidence)}
            previous_rows = evidence_by_scene.get(previous_scenes.get(sid), {})
            if len(previous_rows) == 1:
                row = next(iter(previous_rows.values()))
                direction['previous_scene'] = {'semantic_row_id': row['row_id'], 'quote': row['quote'],
                                               'visual_evidence': copy.deepcopy(row['visual_evidence'])}
            handoff['production_direction'] = direction
        if sid in dialogue_by_scene:
            handoff['parent_dialogue'] = dialogue_by_scene[sid]
        segment = segments_by_id[sid]
        strategy = segment['visual_strategy']
        if strategy['composition']['family'] == 'aroll_with_overlay':
            labels = segment.get('visible_text', [])
            if len(strategy['components']) > 1:
                terms = {term for item in handoff['semantic_row'].get('required_content', {}).values()
                         for term in item.get('terms', [])}
                labels = [label for label in labels if label in terms]
            handoff['overlay_labels'] = list(dict.fromkeys(labels))
        action = next((ref['scene_action'] for ref in handoff['semantic_row']['components']
                       if ref['segment_id'] == sid and ref['component_id'] == cid and 'scene_action' in ref),
                      handoff.get('overlay_action'))
        if action is not None:
            frames = {'opening_frame': 0}
            if 'timing' in handoff:
                start_frame = round(segment['start'] * 24)
                local_timing = {cue: frame - start_frame for cue, frame in handoff['timing'].items()}
                frames.update(local_timing)
                if 'overlay_action' in handoff:
                    handoff['overlay_local_timing'] = local_timing
            handoff['scene_action'] = {**action, 'frames': frames}

    pending = confirmation.unprepared_template_targets(draft, scene_plan)
    errors, invalid, native_actions = [], set(), {}
    parent_inputs = None
    if any(binding.get('dependency_id') and (segment['segment_id'], cid) not in pending
           for segment in draft['segments'] for cid, binding in segment.get('bindings', {}).items()):
        parent_inputs = (confirmation._read(confirmation._exact(job.job_dir, inputs['director'])),
                         frozen_treatment)
    unfinished = set(pending)
    for segment in draft['segments']:
        for cid in segment.get('bindings', {}):
            key = (segment['segment_id'], cid)
            if key in pending:
                continue
            scoped = {**draft, 'segments': [{**segment, 'bindings': {cid: segment['bindings'][cid]}}]}
            try:
                if segment['bindings'][cid].get('dependency_id'):
                    confirmation._validate_authorized_native_inputs(job.job_dir, proposal, *parent_inputs,
                        draft, scene_plan, targets={key})
                _validate_prepared_native_inputs(job, project, scoped, scene_plan)
                actions = pending_native_actions(job, scoped, scene_plan)
                native_actions[key] = actions
                if actions:
                    unfinished.add(key)
            except (ValueError, OSError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as error:
                invalid.add(key)
                errors.append({'segment_id': key[0], 'component_id': key[1], 'error': str(error)})
    generation_candidates = confirmation.generation_actions(job, account_limit=data.get('account_limit'),
        defer_submission=True, excluded_targets=invalid, errors=errors)
    queue = generation_queue.status(job.job_dir) if proposal['generation_steps'] else {'items': {}}
    steps = {}
    for step in proposal['generation_steps']:
        key = (step['segment_id'], step['component_id'])
        try:
            steps[step['id']] = confirmation.generation_item(queue, proposal, step, job)[1]
        except (ValueError, OSError, KeyError, TypeError, RuntimeError) as error:
            steps[step['id']] = None
            if key not in invalid:
                errors.append({'segment_id': key[0], 'component_id': key[1], 'step_id': step['id'], 'error': str(error)})
            invalid.add(key)
    invalid.update((error['segment_id'], error['component_id']) for error in errors
                   if 'segment_id' in error and 'component_id' in error)
    blocked = invalid | {(step['segment_id'], step['component_id']) for step in proposal['generation_steps']
                         if (steps[step['id']] or {}).get('status') != 'completed'}
    unfinished.update(blocked)
    dependency_blocked = set()
    for segment in draft['segments']:
        dependencies = segment['visual_strategy'].get('composition', {}).get('component_dependencies', [])
        # Components are a small validated DAG; only their real prerequisites wait.
        for _ in dependencies:
            for edge in dependencies:
                if any((segment['segment_id'], cid) in unfinished for cid in edge['depends_on']):
                    key = (segment['segment_id'], edge['component_id'])
                    blocked.add(key)
                    dependency_blocked.add(key)
                    unfinished.add(key)
    portrait_design = _portrait_design() if handoffs else {}
    evidence_instruction = (
        ' Start production from production_direction.visual_evidence: make claim visible through hero, '
        'start_state, interaction and result, using the approved framing. Use cue only when supplied; '
        'do not turn the full claim into a caption. Design the actual start, contact/change and landed '
        'poses before authoring or preparing image frames, and hold the result at the spoken cue. '
        'Set the hero and deciding detail at their real relative scale on the final phone canvas; '
        'if context makes the detail too small, show the action then close in on that same object. '
        'Attach approved short labels to the physical object or immediately beside its visible detail. '
        'Use solid high-contrast lettering at portrait_design target sizes, widen the label surface '
        'instead of shrinking its type, and keep type clear of material texture. On the smoky overlay '
        'backing use light lettering, or give dark lettering a solid light inset. '
        'For a fixed route, keep its native geometry and action and fill only the approved '
        'expression_basis.content slots; realize the planned meaning within that actual capability. '
        'For an authored route, compose the scene and poses within its real native workflow and supplied '
        'layout constraints. Use production_direction.previous_scene only to preserve shared people, '
        'objects, colors and materials across the cut; let the current claim determine framing and action.')
    creative_context = (
        'Use semantic_row as the confirmed task: preserve its quote, meaning, visible subject, relationship '
        'or change, and every required_content item. Fill the selected fixed route\'s approved content slots '
        'from expression_basis.content when present. In a creative route, build the concrete scene from '
        'semantic_row.visual_task and scene_action. Block the starting, interaction and landed poses first. '
        'Show the physical contact or change that explains the outcome: what the actor moves, where a prop goes, '
        'or how two objects actually meet and compare. Keep the whole movement in frame. '
        'When a character picks up or passes a prop, animate the hand and prop together through contact and release. '
        'Carry eye direction, weight transfer and the reacting expression across connected poses. '
        'For an interface link, show the finger or pointer hitting the actual target, the pressed feedback, '
        'and the destination opening in the same device. For a missed object, show what blocks the actor\'s '
        'view, finish the actor\'s pass, then move the camera to reveal the object. Keep the obstruction fixed '
        'in the scene and move its foreground projection with the same camera as the background. '
        'Show the result in the same object the viewer just saw being acted on. In a short opening or bridge, '
        'use one unmistakable action on the subject and show its visible effect or the recipient’s reaction. '
        'For a pointed diagram, match-cut to the fingertip and the exact spot; show the before and after at that scale. '
        'Keep planned parent_dialogue out of the generated artwork and reserve its screen-space placement through any close-up. '
        'For a large figure, measure the numeric value, suffix and unit as one group and animate that group without masking glyphs. '
        'Hold the relevant objects and result together. When copying, show the original and the copy reaching its destination. '
        'When comparing, give the deciding detail on both sides enough space. Keep a recurring person or prop '
        'recognizable across adjacent rows and use a consistent subject-appropriate palette, material and lighting. '
        'Use scale, position and contrast to establish a focal point and balance the group. '
        'Give the deciding prop or screen detail the main portion of the composition at phone scale. When the wider scene '
        'makes that detail small, move into a close-up of the same object after the decisive action and hold the result. '
        'Put a label beside its prop when the prop face is too small. '
        'For authored scenes prefer a light background and light large surfaces. Keep the original colors of source media. '
        'Use scene_action.frames as the native 24fps keyframes when supplied. Start the movement at '
        'action_start_frame, finish by settled_frame, and hold the result through the frame before visible_until_frame. '
        'For still evidence use the reading window in timing, measured on the edited-body clock. '
        'Put short, approved labels on the visible part of the object or directly beside the detail they identify. '
        'Have key text reach its solid, high-contrast state by the spoken cue. Hold it still and trim repeated supporting text. '
        'Give each short label its own approved scene-local interval with an inclusive start and exclusive end. '
        'Let the audience read it before the cut. Render transparent outside its interval and use a transparent '
        'empty cell for any shared text atlas. '
        'Use the supplied portrait_design canvas and target font sizes at final displayed scale, along with '
        'parent_subtitle_layout. Lay out and measure the visible object and its labels as one group. '
        'The parent centers and animates the backing and contents of freestanding transparent overlays as a unit. '
        'Reserve inner space for the rounded corners and keep authored callout anchors fixed. '
        'Reserve the complete movement path around the actual face, key gestures, subtitles, presenter window and badge. '
        'Size cards from the wrapped text and its padding before animating them. Give the label layout a real '
        'available width inside a position-only anchor before measuring the text. '
        'For authored HTML cards, apply hd-text-card to the body and hd-text-card-content to its editable text. '
        'Set a minimum height if needed and put motion transforms on the outer layer. Include data-hd-text-cards on the '
        'HTML root if JavaScript creates the cards. For supported authored React scenes, put a comment '
        'containing hd-text-card in the entry if the marked component is imported. The renderer supplies the shared styles. '
        'Give key source text a large reading area using original crops. Keep both passages fully visible together when their comparison '
        'is the point. Cue each evidence change to its spoken beat and hold the text still to be read. '
        'Use a fixed animation whose action and final visible state fit the spoken meaning. When a drawn person '
        'carries the meaning, give them a natural pose and clear gesture. Use objects and their actions for '
        'relationships they can express directly. '
        'Refer to the confirmed proposal for other rows using '
        'this route so each has a distinct treatment grounded in its own meaning. Use the planned setting, framing and action '
        'to give the edit variety while preserving continuity for repeated objects. The native workflow '
        'owns creative design and its technical QA.')
    onetake_targets = {(row['segment_id'], row['component_id'])
                       for row in frozen_treatment.get('skill_selection', {}).get('assignments', [])
                       if row['skill_id'] == 'onetake'}
    actions = []
    for sid, cid in sorted(pending):
        if (sid, cid) in blocked:
            continue
        required = [step for step in proposal['generation_steps']
                    if (step['segment_id'], step['component_id']) == (sid, cid)]
        if any((steps[step['id']] or {}).get('status') != 'completed' for step in required):
            continue
        action = {'action': 'prepare_template_inputs', 'segment_id': sid, 'component_id': cid,
            'completed_generations': [steps[step['id']] for step in required],
            'return_fields': ['realization.director_brief', 'realization.treatment'],
            'next': creative_context, **handoffs[(sid, cid)]}
        segment = segments_by_id[sid]
        action['portrait_design'] = portrait_design
        action.update(_visual_layout_requirements(segment))
        if 'production_direction' in action:
            action['next'] += evidence_instruction
        binding = segment.get('bindings', {}).get(cid, {})
        if 'overlay_group_target' in action:
            action['next'] += (
                ' Lay out the moving subject and any supporting type or cards together against '
                'overlay_group_target on the portrait canvas before drawing frames. '
                'Reserve the complete motion path and keep authored target anchors.'
            )
        if (sid, cid) in onetake_targets:
            action['native_skill'] = str(project / 'vendor/onetake/SKILL.md')
            action['native_integration'] = str(project / 'references/onetake-integration.md')
            action['next'] += (' Read the OneTake Skill and integration guide, then author the scene using its original motion.js. '
                               'Freeze index.html, the original library, the local assets and the workflow file in the OneTake brief.')
        if binding.get('producer_type') == 'dependency':
            action['speech_input_contract'] = {
                'argv_prefix': [shutil.which('ffmpeg') or 'ffmpeg', '-v', 'error', '-i',
                    str(job.job_dir / '06-edit-structure/edited-aroll.mp4'), '-ss', str(segment['start']),
                    '-t', str(segment['end'] - segment['start']), '-vn', '-ac', '1', '-ar', '16000', '-c:a', 'pcm_s16le'],
                'output_argument': 'Append a new Job-local .wav path and bind its actual SHA/bytes as speech; no audio filters or replacement narration.',
                'word_anchors': 'Use every overlapping approved word, clipped to this segment and shifted to its local clock.'}
        actions.append(action)
    for key, native in native_actions.items():
        if key not in blocked:
            try:
                for action in native:
                    confirmation.freeze_native_dispatch(job, proposal, frozen_treatment, key,
                                                        action['dependency_id'], Path(action['brief_path']),
                                                        action['brief_sha256'])
                    action.update(handoffs[key])
                    action['portrait_design'] = portrait_design
                    action['next'] = (action.get('next', '') + ' ' + creative_context).strip()
                    if 'production_direction' in action:
                        action.update(_visual_layout_requirements(segments_by_id[key[0]]))
                        action['next'] += evidence_instruction
            except (ValueError, OSError, KeyError, TypeError, RuntimeError) as error:
                invalid.add(key)
                errors.append({'segment_id': key[0], 'component_id': key[1], 'error': str(error)})
                continue
            actions.extend(native)
    candidates = [candidate for candidate in generation_candidates
                  if (candidate.get('segment_id'), candidate.get('component_id')) not in invalid | dependency_blocked]
    for candidate in candidates:
        if candidate['action'] == 'prepare_template_inputs':
            key = (candidate.get('segment_id'), candidate.get('component_id'))
            if key not in handoffs:
                continue
            candidate['portrait_design'] = portrait_design
            candidate.update(_visual_layout_requirements(segments_by_id[key[0]]))
            if (scene_action := handoffs[key].get('scene_action')) is not None:
                candidate['scene_action'] = scene_action
            if dialogue := handoffs[key].get('parent_dialogue'):
                candidate['parent_dialogue'] = dialogue
                candidate['next'] += ' 给 parent_dialogue 中的母片气泡留位置，生图关键帧不画气泡，近景继续避开该区域。'
            candidate['next'] += (' 用同一组主体、取景、portrait_design 和实际字幕、小窗预留区构图首尾帧。'
                                  '若有 scene_action，以它的初态、动作和局部落点帧安排画面。'
                                  '关键文字落在对应物件的可见面，按口播在落定画面显示为实色并留出停留。'
                                  '首尾帧及运动范围都把关键信息布置在 portrait_content_top_px 以下。'
                                  '关键道具或屏内证据太小时，沿同一对象切近景，减少重复小字。')
            if direction := handoffs[key].get('production_direction'):
                candidate['production_direction'] = copy.deepcopy(direction)
                candidate['next'] += evidence_instruction
    if actions or candidates or pending or errors or any((item or {}).get('status') != 'completed' for item in steps.values()):
        response = _summary(job, 'visual_direction', actions=actions, errors=errors,
            next='宿主可并行执行所列就绪项；错误项及其依赖暂停，回传生成结果或 realization 后继续。无需用户再次确认。')
        contract_artifacts.canonical_json_bytes(response)
        # Tool issuance keeps paid arguments exact; scene direction belongs to returned action copies.
        generation_handoffs = {}
        for step in proposal['generation_steps']:
            key = (step['segment_id'], step['component_id'])
            if key in handoffs and 'production_direction' in handoffs[key]:
                generation_handoffs[step['id']] = {
                    'production_direction': copy.deepcopy(handoffs[key]['production_direction']),
                    'portrait_design': portrait_design,
                    **_visual_layout_requirements(segments_by_id[key[0]])}
        contract_artifacts.canonical_json_bytes(generation_handoffs)
        result = generation_channels.issue_actions(job, candidates, response, account_limit=data.get('account_limit'))
        for index, issued in enumerate(result['actions']):
            if (issued.get('action') == 'submit'
                    and issued.get('step_id') in generation_handoffs):
                result['actions'][index] = {**issued, **generation_handoffs[issued['step_id']],
                    'next': (issued.get('next', '') + evidence_instruction).strip()}
        return result
    # Recheck the complete realization only at the final join.
    confirmation.validate_realization_draft(job, draft, scene_plan)
    # Join once: no partial realization may enter compilation or final mapping.
    prepare_visual_dependencies(project, draft, job=job, treatment=scene_plan)
    visual_plan.prepare_visual_direction(job, director, job.job_dir / 'official-previews',
        treatment_path=treatment, reviewed_visual_text=_json(_path(job, reviewed)) if reviewed else None)
    job = state.load_job(job.job_dir)
    confirmation.write_realization_mapping(job, director_path=director, treatment_path=treatment)
    state.complete(job, 'visual_direction')
    confirmation.validate_visual_authorization(job, require_realized=True)
    return _summary(state.load_job(job.job_dir), 'visual_direction', production_completed=True)


def pending_native_actions(job, director: dict, treatment: dict) -> list:
    """Only after whole-list approval: hand off missing native creative work."""
    native_modules = {'lemo-wake': 'lemo_wake_adapter', 'video-talkcraft': 'talkcraft_skill_adapter',
                      'barty-motion-graphics': 'motion_native_skill_adapter', 'bang-motion': 'motion_native_skill_adapter',
                         'mg-styles-15': 'motion_native_skill_adapter', 'video-shotcraft': 'motion_native_skill_adapter', 'bb-video': 'motion_native_skill_adapter', **_creative_adapters()}
    scenes = {(s.get('segment_id'), s.get('component_id')): s for s in treatment.get('scenes', [])}
    actions = []
    for segment in director['segments']:
        for component in segment['visual_strategy']['components']:
            cid = component['component_id']
            binding = segment.get('bindings', {}).get(cid, {})
            dependency = binding.get('dependency_id')
            if dependency not in native_modules:
                continue
            module = _module(native_modules[dependency])
            scene = scenes.get((segment['segment_id'], cid), {})
            brief_path = _path(job, scene['brief_path'])
            payload = brief_path.read_bytes()
            if hashlib.sha256(payload).hexdigest() != binding['brief_sha256']:
                raise ValueError('Native Skill brief changed after visual approval')
            brief = module.validate_brief(payload)
            result_path = _path(job, brief['result_record_path'])
            if not result_path.exists() and not result_path.is_symlink():
                options = ({'approved_task_source': module.task_source(director, treatment, segment['segment_id'], cid)}
                           if dependency in _creative_adapters() else {})
                if dependency != 'lemo-wake':
                    options['defer_runtime'] = True
                action = module.native_task(job, {'segment_id': segment['segment_id']},
                    {**binding, 'component_id': cid}, brief_path, **options)
                if dependency == 'barty-motion-graphics':
                    directory = _path(job, brief['project_directory'])
                    output = directory / 'out'
                    if (not directory.absolute().is_relative_to(job.job_dir / 'native-projects')
                            or output.resolve() != output.absolute()):
                        raise ValueError('Native output directory must remain in this Job project')
                    output.mkdir(parents=True, exist_ok=True)
                    action['output_directory'] = str(output)
                    action['next'] += ' The parent has prepared output_directory. Write the native media directly into it; prepare any authored subdirectory before capture_render.'
                action['requirements'].update(_visual_layout_requirements(segment))
                actions.append(action)
            else:
                module.inspect_result(job.job_dir, payload)
    return actions


def _module(name: str):
    spec = importlib.util.spec_from_file_location('hd_stage_' + name, SKILL / 'scripts' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Default constructor bindings; selection and preparation use these same IDs.
_NATIVE_MODULES = {
    'barty-motion-graphics': ('motion_native_skill_adapter', 'python'),
    'bang-motion': ('motion_native_skill_adapter', 'python'),
    'mg-styles-15': ('motion_native_skill_adapter', 'python'),
    'cinecode': ('motion_native_skill_adapter', 'python'),
    'video-shotcraft': ('motion_native_skill_adapter', 'python'),
    'bb-video': ('motion_native_skill_adapter', 'python'),
    'video-talkcraft': ('talkcraft_skill_adapter', 'python'),
    'hyperframes-native-adaptation': ('hyperframes_native_adapter', 'python'),
    'eian-riso-broll': ('riso_native_adapter', 'python'),
    'datamagic': ('datamagic_native_adapter', 'python'),
    'huashu-art-motion': ('motion_native_skill_adapter', 'python'),
    'papercraft': ('papercraft_native_adapter', 'python'),
    'anidoodle': ('anidoodle_native_adapter', 'python'),
    'sweety-handdraw-video': ('sweety_native_adapter', 'python'),
    'garden-motion-showreel': ('garden_native_adapter', 'python'),
    'lemo-animi': ('lemo_animi_native_adapter', 'python'),
    'useanimations': ('useanimations_native_adapter', 'python'),
    'overlay-studio-native': ('overlay_studio_adapter', 'python'),
    'openfilm-motion-graphics': ('openfilm_motion_adapter', 'python'),
    'huashu-motion-native': ('huashu_stat_adapter', 'python'),
    'motion-graphics-native': ('motion_graphics_adapter', 'python'),
    'doudou-remotion-whiteboard': ('doudou_adapter', 'node'),
    'talkcraft-native-adaptation': ('talkcraft_native_adapter', 'node'),
    'wise-motion': ('wise_motion_adapter', 'node'),
    'adu-motion-video': ('adu_native_adapter', 'node'),
    'hypit-native-chat': ('hypit_native_adapter', 'node'),
    'paper-collage-hyperframes': ('paper_hyperframes_adapter', 'python'),
    'lemo-opuscar': ('upstream_scene_adapter', 'python'),
    'onetake': ('upstream_scene_adapter', 'python'),
    'lemo-wake': ('lemo_wake_adapter', 'python'),
}
_HYPERFRAMES_MODULES = {
    'scripts/render_hyperframes_hw_pipeline.cjs': 'hyperframes_hw_pipeline_adapter',
    'scripts/render_hyperframes_notification.cjs': 'hyperframes_notification_adapter',
    'scripts/render_hyperframes_chatgpt_exchange.cjs': 'hyperframes_chatgpt_exchange_adapter',
}


def _check_default_binding(binding):
    dependency = binding.get('dependency_id')
    if dependency not in {*_NATIVE_MODULES, 'hyperframes', 'html-video', 'paper-collage-ad', 'whiteboard-video'}:
        raise ValueError(f'Selected dependency {dependency} has no default execution binding')
    if dependency == 'html-video' and binding.get('entrypoint') != 'scripts/render_data_rollup.cjs':
        raise ValueError('Selected html-video entrypoint has no default execution binding')
    if dependency == 'hyperframes' and binding.get('entrypoint') not in _HYPERFRAMES_MODULES:
        raise ValueError('Selected HyperFrames entrypoint has no default execution binding')
    if dependency == 'motion-graphics-native' and (
            binding.get('entrypoint') != 'scripts/render_motion_graphics.cjs'
            or binding.get('template_id') != 'motion-graphics-native/callout_pin'):
        raise ValueError('Selected motion graphics route has no default execution binding; use the connected callout-pin route')


def _validate_previous_native_result(job, module, payload, segment_id, component_id, binding):
    """A completed file must still match any registered reviewed version."""
    from edit.hd.tools import visual_confirmation as confirmation
    stage = job.stages['visual_direction']
    for record in [*stage.get('artifacts', []), *stage.get('lineage', [])]:
        if not record.get('path', '').endswith('/execution-mapping.json'):
            continue
        descriptor = {key: record[key] for key in ('path', 'sha256', 'bytes')}
        mapping = confirmation._read(confirmation._exact(job.job_dir, descriptor))
        matches = [item for item in mapping.get('native_inputs', [])
                   if (item.get('segment_id'), item.get('component_id')) == (segment_id, component_id)
                   and item.get('artifact', {}).get('sha256') == binding.get('brief_sha256')]
        if len(matches) > 1:
            raise ValueError('Previous native result mapping is ambiguous')
        if not matches:
            continue
        receipt, _ = confirmation._validate_source(job.job_dir, mapping['source_approval'], job_id=job.job_id)
        if mapping.get('proposal') != receipt['source']:
            raise ValueError('Previous native result differs from its approved proposal')
        if confirmation._exact(job.job_dir, matches[0]['artifact']).read_bytes() != payload:
            raise ValueError('Native reuse differs from its previously reviewed brief')
        module.load_result(job.job_dir, payload, expected_record=matches[0]['result_record'],
                           expected_renderer_version=binding['renderer_version'])


def prepare_visual_dependencies(project: Path, director: dict, *, job, treatment: dict, planned=()) -> None:
    """Prepare only ready execution bindings after visual authorization."""
    router = _module('broll_capability_router')
    scenes = {(scene.get('segment_id'), scene.get('component_id')): scene
              for scene in treatment.get('scenes', [])}
    motion = _creative_adapters()
    bindings = []
    for segment in director['segments']:
        for component in segment['visual_strategy']['components']:
            if component['kind'] != 'code_generated':
                continue
            if component['component_id'] not in segment.get('bindings', {}):
                continue  # A scoped ready view excludes deferred component bindings.
            binding = segment.get('bindings', {}).get(component['component_id'], {})
            _check_default_binding(binding)
            fields = ('dependency_id', 'entrypoint', 'producer_version', 'primary_renderer')
            if any(not isinstance(binding.get(key), str) or not binding[key] for key in fields):
                raise ValueError('Selected template needs its actual execution binding before confirmation')
            key = (segment['segment_id'], component['component_id'])
            if binding['dependency_id'] in motion and key not in planned:
                scene = scenes.get(key, {})
                if not isinstance(scene.get('brief_path'), str):
                    raise ValueError('Selected native motion requires its existing task brief')
                payload = _path(job, scene['brief_path']).read_bytes()
                if hashlib.sha256(payload).hexdigest() != binding.get('brief_sha256'):
                    raise ValueError('Native brief differs from its selected binding')
                module = _module(_creative_adapters()[binding['dependency_id']])
                brief = module.validate_brief(payload, dependency_id=binding['dependency_id'])
                if brief['job_id'] != job.job_id:
                    raise ValueError('Native brief belongs to another Job')
                result = _path(job, brief['result_record_path'])
                if result.exists() or result.is_symlink():
                    module.inspect_result(job.job_dir, payload)
                    _validate_previous_native_result(job, module, payload, *key, binding)
                    continue
            selected = {key: binding[key] for key in fields}
            selected.update(executor=router._executor(component['kind'], binding))
            if selected not in bindings:
                bindings.append(selected)
    if bindings:
        from motion_native_skill_adapter import check_selected_template_dependencies
        check_selected_template_dependencies(job, director, treatment)
        from project_python import project_environment, prepare_environment
        environment, packages = project_environment(project)
        prepare_environment(project, environment, packages,
                            {binding['dependency_id'] for binding in bindings}, bindings)


def _approved_native_brief(job, evidence):
    """Bind a loader to one fully checked factory call and persisted workflow."""
    from edit.hd.tools import visual_confirmation as confirmation
    fields = ('job_dir', 'job_id', 'revision', 'expected_sha256', 'expected_bytes')
    identity = tuple(getattr(job, field) for field in fields)
    workflow = {'path': 'workflow.json', 'sha256': job.expected_sha256, 'bytes': job.expected_bytes}
    statuses = {name: stage['status'] for name, stage in job.stages.items()}
    visual_stage = copy.deepcopy(job.stages['visual_direction'])
    mappings = [r for r in visual_stage['artifacts'] if r['path'].endswith('/' + confirmation.MAPPING)]
    if visual_stage['status'] != 'completed' or len(mappings) != 1:
        raise ValueError('Approved native mapping is missing or ambiguous')
    mapping_ref, approval_ref = mappings[0], copy.deepcopy(evidence['artifact'])
    mapping = confirmation._read(confirmation._exact(job.job_dir, mapping_ref))
    if mapping != evidence['mapping'] or mapping.get('source_approval') != approval_ref:
        raise ValueError('Approved native mapping differs from its verified confirmation')
    confirmation._exact(job.job_dir, workflow)
    confirmation._exact(job.job_dir, approval_ref)

    def load(current, recipe, component):
        if (tuple(getattr(current, field) for field in fields) != identity
                or {name: stage['status'] for name, stage in current.stages.items()} != statuses
                or current.stages['visual_direction'] != visual_stage):
            raise ValueError('Native adapters belong to another workflow revision or stage')
        confirmation._exact(current.job_dir, workflow)
        confirmation._exact(current.job_dir, approval_ref)
        mapping = confirmation._read(confirmation._exact(current.job_dir, mapping_ref))
        if mapping.get('source_approval') != approval_ref:
            raise ValueError('Approved native mapping differs from its verified confirmation')
        matches = [item for item in mapping['native_inputs']
                   if item.get('segment_id') == recipe['segment_id']
                   and item.get('component_id') == component['component_id']]
        if len(matches) != 1 or matches[0].get('artifact', {}).get('sha256') != component['brief_sha256']:
            raise ValueError('Approved native brief is missing or ambiguous')
        return confirmation._exact(current.job_dir, matches[0]['artifact']).read_bytes()

    return load


def native_component_adapters(project: Path, job) -> dict:
    """Prepare only native dependencies selected by this Job."""
    from edit.hd.tools import visual_canary
    plan = visual_canary.load_approved_visual_plan(job)
    selected = [c for s in plan['segments'] for c in s['shot_recipe']['components']]
    noncode = [c for c in selected if c['kind'] != 'code_generated']
    dependencies = {c['dependency_id'] for c in selected if c['kind'] == 'code_generated'}
    for component in selected:
        if component['kind'] == 'code_generated':
            _check_default_binding(component)

    evidence = None
    if dependencies or any(c['kind'] == 'ai_generated' for c in noncode):
        from edit.hd.tools import visual_confirmation as confirmation
        evidence = confirmation.validate_visual_authorization(job, require_realized=True)
    brief_loader = _approved_native_brief(job, evidence) if dependencies else None

    adapters = {}
    for dependency in sorted(dependencies):
        if dependency == 'hyperframes':
            runtime = _module('hyperframes_runtime').resolve_runtime(
                project / 'runtime/hyperframes-0.9.100')['root']
            registry = {}
            for segment in plan['segments']:
                for component in segment['shot_recipe']['components']:
                    if component.get('dependency_id') != dependency:
                        continue
                    registry[(segment['segment_id'], component['component_id'])] = _module(
                        _HYPERFRAMES_MODULES[component['entrypoint']]).create_adapter(
                            runtime_root=runtime, node_executable=shutil.which('node'),
                            browser_executable='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
                            ffmpeg_executable=shutil.which('ffmpeg'), brief_loader=brief_loader)
            adapters[dependency] = registry
        elif dependency == 'html-video':
            adapters[dependency] = _module('data_rollup_adapter').create_default_adapter(project, brief_loader)
        elif dependency == 'paper-collage-ad':
            adapters[dependency] = _module('paper_collage_adapter').create_adapter(
                project / 'vendor/paper-collage-ad-codex', sys.executable,
                shutil.which('node'), shutil.which('ffmpeg'), shutil.which('ffprobe'), brief_loader)
        elif dependency == 'whiteboard-video':
            vendor = project / 'vendor'
            engine = vendor / 'whiteboard-video-engine'
            adapters[dependency] = _module('whiteboard_adapter').create_adapter(
                vendor / 'codex-whiteboard-video-skill', engine, sys.executable,
                engine / '.venv/bin/python', shutil.which('ffmpeg'), shutil.which('ffprobe'), brief_loader)
        elif dependency == 'video-talkcraft' or dependency in _creative_adapters():
            module = _module('talkcraft_skill_adapter' if dependency == 'video-talkcraft' else _creative_adapters()[dependency])
            options = {} if dependency == 'video-talkcraft' else {'dependency_id': dependency}
            adapters[dependency] = {
                (segment['segment_id'], component['component_id']): module.create_adapter(
                    project, sys.executable, brief_loader, renderer_version=component['renderer_version'], **options)
                for segment in plan['segments'] for component in segment['shot_recipe']['components']
                if component.get('dependency_id') == dependency}
        elif dependency == 'huashu-motion-native':
            module = _module('huashu_stat_adapter')
            adapters[dependency] = {
                (segment['segment_id'], component['component_id']): module.create_adapter(
                    project, sys.executable, brief_loader,
                    execution_mode=module.validate_brief(brief_loader(
                        job, segment['shot_recipe'], component))['execution_mode'])
                for segment in plan['segments'] for component in segment['shot_recipe']['components']
                if component.get('dependency_id') == dependency}
        else:
            name, launcher_kind = _NATIVE_MODULES[dependency]
            launcher = sys.executable if launcher_kind == 'python' else shutil.which('node')
            module = _module(name)
            adapters[dependency] = (module.create_adapter(project, dependency, launcher, brief_loader)
                                    if dependency in {'lemo-opuscar', 'onetake'}
                                    else module.create_adapter(project, launcher, brief_loader))
    result = {'code_generated': adapters}
    if any(c['kind'] == 'ai_generated' for c in noncode):
        records = [_json(confirmation._exact(job.job_dir, ref))
                   for ref in evidence['mapping']['completed_records']]
        generic_targets = {(seg['segment_id'], c['component_id']) for seg in plan['segments']
                           for c in seg['shot_recipe']['components'] if c['executor'] == 'generated_media'}
        generic = [record for record in records if (record['segment_id'], record['component_id']) in generic_targets]
        registry = _module('generated_media').create_job_adapter(job, generic)
        for record in records:
            key = (record['segment_id'], record['component_id'])
            if key not in registry:
                registry[key] = _module('lovart_existing_video_adapter').create_adapter(job, record)
        result['ai_generated'] = registry
    from edit.hd.tools import material_adapter
    for kind in ('local_material', 'external_stock', 'official_material'):
        entries = [(seg['segment_id'], c) for seg in plan['segments']
                   for c in seg['shot_recipe']['components'] if c['kind'] == kind]
        if entries:
            result[kind] = {(sid, c['component_id']): material_adapter.create_adapter(
                kind, c['media_type'], shutil.which('ffmpeg'), shutil.which('ffprobe')) for sid, c in entries}
    # The dispatcher probes both direct images and native opaque/alpha videos.
    result['artifact_probe'] = material_adapter.create_artifact_probe(ffprobe_executable=shutil.which('ffprobe'))
    return result


def _execute_one_stage(job_dir: Path, project: Path, stage: str | None = None, *, payload: dict | None = None,
                  video_use_result: Path | None = None, invocation_path: Path | None = None,
                  cleanup_plan: Path | None = None, storyboard_input: Path | None = None,
                  reviewed_visual_text: Path | None = None,
                  review: dict | None = None, component_adapters: dict | None = None,
                  adapter_factory: Path | None = None) -> dict:
    from edit.hd.tools import state
    job = state.load_job(job_dir)
    current = state.current_stage(job)
    stage = stage or (review.get('stage') if review is not None else None) or current
    if stage is None and review is not None:
        if review.get('stage') != 'delivery':
            raise ValueError('Completed production only consumes delivered-film acceptance')
        stage = 'delivery'
    if stage is None:
        return _finish_stage(job_dir, 'delivery', reused=True)
    if stage not in job.stages:
        raise ValueError('Unknown stage: ' + stage)
    if job.stages[stage]['status'] == 'completed':
        if review is not None and stage in {'cover', 'delivery'}:
            return _review(job, stage, review)
        if stage == 'delivery':
            return _finish_stage(job_dir, stage, reused=True)
        if any(value is not None for value in (payload, video_use_result, invocation_path, cleanup_plan,
                                               storyboard_input, reviewed_visual_text, review)):
            raise ValueError('Stage already completed; explicitly revise it before changing inputs')
        return _summary(job, stage, reused=True)
    _startup(job, project)
    if stage in {'visual_assets', 'subtitles', 'preview', 'delivery'}:
        from edit.hd.tools import delivery_approval
        delivery_approval.validate_visual_plan_approval(job)
    if review is not None:
        _review(job, stage, review)
        return resume_visual_direction(job, project, payload)
    status = job.stages[stage]['status']
    if status == 'blocked':
        return _summary(job, stage, blocked=job.stages[stage]['reason'])
    completing_cleanup = (stage == 'speech_cleanup' and cleanup_plan is not None
                          and not (job_dir / '05-speech-cleanup/cleanup-proposal.json').is_file())
    if status == 'ready' and not completing_cleanup:
        if stage == 'speech_cleanup' and not (job_dir / '05-speech-cleanup/cleanup-proposal.json').is_file():
            return _summary(job, stage, actions=[{'action': 'provide_cleanup_plan', 'argument': '--cleanup-plan'}])
        if stage == 'visual_direction':
            from edit.hd.tools import visual_confirmation
            try:
                visual_confirmation.validate_visual_authorization(job)
            except (ValueError, OSError):
                summary = _summary(job, stage)
                summary['actions'] = [{'action': 'confirm_storyboard',
                    'storyboard': summary.get('storyboard'),
                    'required': 'actual user_confirmation matching this Job/revision/artifacts'}]
                return summary
            return resume_visual_direction(job, project, payload)
        if stage == 'preview':
            from edit.hd.tools import preview_v2
            preview_v2.prepare_preview_v2(job)
        return _finish_stage(job_dir, stage, reused=True)
    if not completing_cleanup:
        state.require_runnable(job, stage)
    data = payload or {}
    needed = {'content_analysis': ('analysis',), 'cover_direction': ('direction',), 'cover': ('image', 'prompt')}.get(stage, ())
    missing = [field for field in needed if field not in data]
    if missing:
        return _summary(job, stage, actions=[{'action': 'provide_stage_input', 'stage': stage, 'fields': missing}])
    if stage == 'inspect':
        from edit.hd.tools import inspect_inputs
        inspect_inputs.inspect_job(job)
    elif stage == 'content_analysis':
        from edit.hd.tools import content_analysis
        content_analysis.prepare_content_analysis(job, data['analysis'])
    elif stage == 'cover_direction':
        from edit.hd.tools import cover_direction
        preview = _path(job, data['direction_preview']) if data.get('direction_preview') else None
        cover_direction.prepare_cover_direction(job, data['direction'], direction_preview=preview)
    elif stage == 'cover':
        from edit.hd.tools import cover
        image = _path(job, data['image'])
        cover.prepare_cover(job, approved_preview=image, approved_preview_sha256=hashlib.sha256(image.read_bytes()).hexdigest(),
                            approved_preview_prompt=data['prompt'])
    elif stage == 'speech_cleanup':
        result = run_speech_cleanup(job_dir, project, video_use_result, invocation_path, cleanup_plan,
                                    word_timing_review=data.get('word_timing_review'))
        if ((job_dir / '05-speech-cleanup/cleanup-proposal.json').is_file()
                and result.get('status') == 'ready' and not result.get('actions')):
            return _finish_stage(job_dir, stage)
        return result
    elif stage == 'edit_structure':
        from edit.hd.tools import speech_edit_v2
        speech_edit_v2.render_edit(job)
    elif stage == 'visual_direction':
        if data.get('realization') is not None:
            return resume_visual_direction(job, project, data)
        source = storyboard_input if storyboard_input is not None else data.get('storyboard')
        return run_storyboard(job_dir, project, source, reviewed_visual_text,
                              compile_only=data.get('storyboard_compile_only', False))
    elif stage == 'visual_assets':
        if component_adapters is None and adapter_factory is not None:
            spec = importlib.util.spec_from_file_location('hd_job_adapters', _path(job, adapter_factory))
            factory = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(factory)
            component_adapters = factory.create_adapters(job, project)
        adapters = component_adapters if component_adapters is not None else native_component_adapters(project, job)
        from edit.hd.tools import visual_assets_v2
        visual_assets_v2.prepare_visual_assets_v2(job, component_adapters=adapters)
    elif stage == 'subtitles':
        from edit.hd.tools import subtitles
        subtitles.prepare_subtitles(job)
    elif stage == 'preview':
        from edit.hd.tools import cover, preview_v2, startup, visual_confirmation

        approved = visual_confirmation.validate_visual_authorization(job)
        storyboard = visual_confirmation.load_approved_storyboard(job, authorization=approved)
        opening = data.get('opening')
        uses_cover = (storyboard['opening']['mode'] != 'none' if storyboard is not None
                      else opening is not None or visual_confirmation.approved_body_opening(job) is None)
        if uses_cover:
            cover_approval = cover.opening_cover_approval(job)
            if cover_approval is None:
                return _summary(job, 'cover')
            cover_sha = cover_approval['cover']['sha256']
        if storyboard is not None:
            planned_opening = storyboard['opening']
            mode = planned_opening['mode']
            if mode == 'none':
                if opening is not None:
                    raise ValueError('the approved storyboard has no separate cover opening')
            elif mode == 'static':
                if opening is not None:
                    raise ValueError('the static opening is set in the approved storyboard')
                opening = {'hold_frames': planned_opening['duration_frames'], 'transition_frames': 0,
                           'user_confirmation': cover_approval['user_confirmation'], 'cover_sha256': cover_sha}
            elif opening is None:
                return _summary(job, stage, actions=[{
                    'action': 'provide_stage_input', 'stage': stage, 'fields': ['opening'],
                    'cover': cover_approval['cover'],
                    'required': 'Bind the approved cover opening movie as opening.video.',
                    'production': (
                        'Use the mode and channel in the opening row of the confirmed storyboard. '
                        'Supply the real silent 1080×1920 clip at 24 fps. For layered paper cutouts, '
                        'use the whole approved cover and let the person settle after landing.'
                    ),
                }])
            elif not isinstance(opening, dict) or 'video' not in opening:
                raise ValueError('the approved dynamic storyboard opening requires its video')
        elif opening is None and visual_confirmation.approved_body_opening(job) is None:
            config = _json(job.job_dir / 'manifests/provider-config.json')
            if 'video' in startup.selected_channels(config):
                return _summary(job, stage, actions=[{'action': 'provide_stage_input',
                    'stage': stage, 'fields': ['opening'], 'cover': cover_approval['cover'],
                    'required': 'Bind cover opening as opening.video.'}])
            defaults = _json(SKILL / 'references/production-defaults.json')['opening']
            opening = {'hold_frames': defaults['static_hold_frames'],
                       'transition_frames': defaults['transition_frames'],
                       'user_confirmation': cover_approval['user_confirmation'], 'cover_sha256': cover_sha}
        preview_v2.prepare_preview_v2(job, opening=opening, music=data.get('music'),
                                      broll_bubbles=data.get('broll_bubbles'),
                                      keyword_style=data.get('keyword_style'))
        return _finish_stage(job_dir, stage)
    elif stage == 'delivery':
        from edit.hd.tools import qa_delivery_v2
        qa_delivery_v2.prepare_delivery_v2(job)
    return _finish_stage(job_dir, stage)


@_operation
def execute_stage(job_dir: Path, project: Path, stage: str | None = None, **options) -> dict:
    """Continue available machine stages until an actual creative input is missing."""
    from edit.hd.tools import state
    explicit = stage is not None
    payload = options.pop('payload', None)
    per_stage = payload.get('stages') if isinstance(payload, dict) else None
    current_options = dict(options)
    while True:
        current = state.current_stage(state.load_job(job_dir))
        review = current_options.get('review')
        storyboard_stage = 'visual_direction' if current_options.get('storyboard_input') is not None else None
        requested = stage or (review.get('stage') if review is not None else None) or storyboard_stage or current
        data = per_stage.get(requested) if isinstance(per_stage, dict) else payload
        from edit.hd.tools.startup import current_operation
        operation = current_operation()
        started = perf_counter()
        timing = {'stage': requested, 'status': 'failed'}
        try:
            result = _execute_one_stage(job_dir, project, requested, payload=data, **current_options)
            timing['status'] = result.get('status', 'pending')
        finally:
            timing['elapsed_seconds'] = round(perf_counter() - started, 6)
            if operation is not None:
                operation.stage_timings.append(timing)
        if explicit or result.get('status') != 'completed' or requested == 'delivery':
            return result
        after = state.current_stage(state.load_job(job_dir))
        if after == current:
            return result
        stage = None
        payload = None
        if requested == 'visual_direction':
            for name in ('storyboard_input', 'reviewed_visual_text'):
                current_options.pop(name, None)
        current_options.pop('review', None)


@_operation
def check_stage(job_dir: Path, stage: str | None = None) -> dict:
    """Read the same runnable gate before invoking an external stage tool."""
    from edit.hd.tools import state
    job = state.load_job(job_dir)
    current = state.current_stage(job)
    stage = stage or current
    if stage is None:
        raise ValueError('No unfinished stage to execute')
    try:
        state.require_runnable(job, stage)
    except state.WorkflowError as error:
        error.add_note(f'Current unfinished stage is {current}; requested {stage}')
        raise
    return {'job_id': job.job_id, 'job_dir': str(job.job_dir), 'stage': stage,
            'status': job.stages[stage]['status'], 'revision': job.revision, 'runnable': True}


@_operation
def check_opening(job_dir: Path) -> dict:
    """Expose the exact adopted cover before any local or external opening work."""
    from edit.hd.tools import cover, state
    job = state.load_job(job_dir)
    approval = cover.require_opening_cover_approval(job)
    return {'job_id': job.job_id, 'job_dir': str(job.job_dir), 'cover': approval['cover'],
            'user_confirmation': approval['user_confirmation']}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--job-context', required=True, type=Path)
    parser.add_argument('--stage', help='Run one stage only; omit to continue until delivery or required input')
    checks = parser.add_mutually_exclusive_group()
    checks.add_argument('--check-only', action='store_true',
                        help='Read-only runnable check; do not refresh preflight or execute tools')
    checks.add_argument('--check-opening', action='store_true',
                        help='Read the user-confirmed 9:16 cover before producing the opening')
    parser.add_argument('--project-root', type=Path)
    for option in ('input-json', 'review-json', 'video-use-result', 'invocation-json', 'cleanup-plan',
                   'storyboard', 'reviewed-visual-text', 'adapter-factory'):
        parser.add_argument('--' + option, type=Path)
    args = parser.parse_args()
    try:
        context = _json(args.job_context)
        project = setup_paths(args.project_root or context['project_root'])
        if args.check_only or args.check_opening:
            if any(getattr(args, key) is not None for key in ('input_json', 'review_json',
                    'video_use_result', 'invocation_json', 'cleanup_plan', 'storyboard',
                    'reviewed_visual_text', 'adapter_factory')):
                raise ValueError('Read-only checks do not consume stage inputs')
            if args.check_opening:
                if args.stage is not None:
                    raise ValueError('--check-opening reads the approved cover directly')
                result = check_opening(Path(context['job_dir']))
            else:
                result = check_stage(Path(context['job_dir']), args.stage)
        else:
            result = execute_stage(Path(context['job_dir']), project, args.stage,
                payload=_json(args.input_json) if args.input_json else None,
                review=_json(args.review_json) if args.review_json else None,
                video_use_result=args.video_use_result, invocation_path=args.invocation_json,
                cleanup_plan=args.cleanup_plan, storyboard_input=args.storyboard,
                reviewed_visual_text=args.reviewed_visual_text, adapter_factory=args.adapter_factory)
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        result = {'error': str(error)}
        if getattr(error, '__notes__', None):
            result['diagnostics'] = list(error.__notes__)
    except Exception as error:
        # WorkflowError and adapter boundary failures are user-facing results.
        result = {'error': str(error)}
        if getattr(error, '__notes__', None):
            result['diagnostics'] = list(error.__notes__)
    print(json.dumps(result, ensure_ascii=False))
    return int('error' in result or 'blocked' in result or result.get('status') == 'inconsistent')


if __name__ == '__main__':
    raise SystemExit(main())
