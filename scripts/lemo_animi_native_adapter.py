"""Lemo Animi: bind the original stop-motion Skill and its actual silent render."""
from __future__ import annotations
import argparse, hashlib, json, math, os, re, shutil, subprocess, sys
from pathlib import Path
if __file__ == '<stdin>':
    p=argparse.ArgumentParser(add_help=False); p.add_argument('--skill-root', required=True, type=Path)
    SKILL=p.parse_known_args()[0].skill_root.resolve(strict=True)
else:
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from package_paths import PACKAGE_ROOT as SKILL
sys.path[:0]=[str(SKILL),str(SKILL/'scripts')]
from adapter_kit import sha256_file as sha, validate_source_binding
from edit.hd.tools import contract_artifacts as artifacts
from motion_native_skill_adapter import relative, path, descriptor, exact, task_source, _inputs, probe
ENTRY='scripts/lemo_animi_native_adapter.py'
DEPENDENCY_ID='lemo-animi'
VERSION='1.0.0'
RENDERER_VERSION='lemo-animi-13f11846500b'
SOURCE_PIN='13f11846500b184ff53aaaa2023b723b01ea6f3e'
PROJECT=SKILL

def source_root(project=SKILL, *, dependency_id=DEPENDENCY_ID):
    if dependency_id != DEPENDENCY_ID:
        raise ValueError('Unknown Lemo Animi source')
    project = Path(project).resolve(strict=True)
    record_path = project / 'references/lemo-animi-native-source.json'
    if sha(record_path) != '026e3c72c5d5d56d57dee698ff97254bbeb9f575b495a7050a1281712b1f4a31':
        raise ValueError('Lemo Animi source identity record changed')
    record = json.loads(record_path.read_bytes())
    if record['commit'] != SOURCE_PIN or record['source_root'] != 'vendor/lemo-animi':
        raise ValueError('Lemo Animi source identity changed')
    root = path(project, record['source_root'])
    def verify(inventory):
        files = {item.relative_to(root).as_posix() for item in inventory if item.is_file() and not item.is_symlink()}
        links = {item.relative_to(root).as_posix(): str(item.readlink()) for item in inventory if item.is_symlink()}
        if files != set(record['files']) or links != record.get('symlinks', {}):
            raise ValueError('Complete original Lemo Animi source required')
        for name, expected in record['files'].items():
            if sha(root / relative(name)) != expected:
                raise ValueError('Lemo Animi source changed: ' + name)
    from native_result_reuse import source_unchanged
    return source_unchanged(project, DEPENDENCY_ID, root, verify, records=(record_path,))

def load_template_catalog(project=SKILL, *, dependency_id=DEPENDENCY_ID):
    source_root(project,dependency_id=dependency_id)
    return json.loads((Path(project)/'references/lemo-animi-template-catalog.json').read_bytes())['native_paths']

def _template(b,project=SKILL):
    rows=load_template_catalog(project)
    row=next((r for r in rows if r['template_id']==b['template_id'] or r['template_id']==DEPENDENCY_ID+'/'+b['template_id']),None)
    if not row or row.get('native_template_group')!='style' or b['alpha']:
        raise ValueError('Lemo Animi requires an original opaque creative style')
    return row

def check_runtime(project_root=SKILL, mode='reuse', project_directory=None):
    source_root(project_root)
    from lemo_animi_native_runtime import check_runtime as native_check
    return native_check(Path(project_root))

def validate_brief(payload, *, dependency_id=DEPENDENCY_ID):
    b = json.loads(payload) if isinstance(payload, (str, bytes)) else payload
    required = {'schema_version', 'dependency_id', 'job_id', 'source_binding', 'composition', 'alpha',
                'canvas_transport', 'template_request', 'template_id', 'semantic_goal', 'transcript',
                'word_anchors', 'speech', 'materials', 'authorization', 'project_directory',
                'result_record_path', 'task_source', 'native_options'}
    if (type(b) is not dict or set(b) != required or b['schema_version'] != 2
            or dependency_id != DEPENDENCY_ID or b['dependency_id'] != DEPENDENCY_ID
            or b['native_options'] != [] or b['canvas_transport'] != 'identity'
            or type(b['alpha']) is not bool):
        raise ValueError('Invalid Lemo Animi native task brief')
    validate_source_binding(b['source_binding'], 'Invalid Lemo Animi speech clock')
    c = b['composition']
    if (type(c) is not dict or set(c) != {'width', 'height', 'fps', 'frames'}
            or any(type(c[k]) is not int for k in c) or (c['width'], c['height'], c['fps']) != (1080, 1920, 24)
            or c['frames'] < 1 or abs((b['source_binding']['end']-b['source_binding']['start'])*24-c['frames']) > 1e-6):
        raise ValueError('Lemo Animi requires the exact portrait 24fps parent clock')
    for key in ('job_id', 'template_id', 'semantic_goal', 'transcript'):
        if not isinstance(b[key], str) or not b[key].strip():
            raise ValueError('Lemo Animi requires real content and identity')
    task = b['task_source']
    if (type(task) is not dict or set(task) != {'semantic_row_id','quote','semantic','required_change','component_brief'}
            or any(not isinstance(v, str) or not v.strip() for v in task.values())
            or task['semantic'] != b['semantic_goal']):
        raise ValueError('Lemo Animi task must derive from its approved semantic row')
    r = b['template_request']
    if (type(r) is not dict or set(r) != {'semantic_family','information_units','numeric_values','numeric_scale'}
            or not isinstance(r['semantic_family'], str) or not r['semantic_family']
            or type(r['information_units']) is not int or r['information_units'] < 1
            or type(r['numeric_values']) is not list
            or any(type(v) not in (int,float) or not math.isfinite(v) for v in r['numeric_values'])
            or r['numeric_scale'] not in ({'linear','log'} if r['numeric_values'] else {'not_applicable'})):
        raise ValueError('Invalid Lemo Animi semantic request')
    if not isinstance(b['word_anchors'], list) or not b['word_anchors']:
        raise ValueError('Lemo Animi needs the existing real word clock')
    for word in b['word_anchors']:
        if (type(word) is not dict or set(word) != {'text','start','end'}
                or not isinstance(word['text'], str) or not word['text']
                or any(type(word[k]) not in (int,float) or not math.isfinite(word[k]) for k in ('start','end'))
                or not 0 <= word['start'] < word['end'] <= c['frames']/24):
            raise ValueError('Lemo Animi word clock must be scene-local and real')
    if not isinstance(b['materials'], list) or not isinstance(b['authorization'], dict):
        raise ValueError('Lemo Animi needs actual materials and resource authorization')
    if relative(b['project_directory']).parts[0] != 'native-projects':
        raise ValueError('Lemo Animi project belongs in the current Job native-projects directory')
    if relative(b['result_record_path']).parts[0] != 'native-inputs':
        raise ValueError('Lemo Animi completion belongs in native-inputs')
    _template(b)
    return b


def _execution_job(job_dir):
    from edit.hd.tools.startup import require_job_directory_identity
    return require_job_directory_identity(job_dir, project_root=SKILL)


def validate_selected_inputs(job, director, treatment, *, dependency_id=None):
    from edit.hd.tools.visual_plan import _approved_artifact
    from edit.hd.tools.motion_capabilities import _approved_speech
    from edit.hd.tools.visual_confirmation import local_word_anchors_match
    if dependency_id not in {None, DEPENDENCY_ID}:
        return
    scenes = {(s.get('segment_id'),s.get('component_id')):s for s in treatment.get('scenes',[])}
    for segment in director.get('segments',[]):
        for cid,binding in segment.get('bindings',{}).items():
            if binding.get('dependency_id') != DEPENDENCY_ID:
                continue
            scene = scenes.get((segment['segment_id'],cid),{})
            if not isinstance(scene.get('brief_path'),str):
                raise ValueError('Selected Lemo Animi task requires its actual brief')
            brief_path=path(job.job_dir,scene['brief_path']);payload=brief_path.read_bytes();b=validate_brief(payload)
            expected=task_source(director,treatment,segment['segment_id'],cid)
            beats=[beat for group in ('beats','overlay_beats') for beat in treatment.get('skill_selection',{}).get(group,[])
                   if (beat.get('segment_id'),beat.get('component_id'))==(segment['segment_id'],cid)]
            arroll=sha(_approved_artifact(job,'edit_structure','06-edit-structure/edited-aroll.mp4'))
            words=_approved_speech(Path(job.job_dir))
            anchors=[{'text':w['text'],'start':max(0,w['start']-segment['start']),
                      'end':min(segment['end'],w['end'])-segment['start']}
                     for w in words or [] if w['start']<segment['end'] and w['end']>segment['start']]
            if (b['task_source']!=expected
                    or len(beats)!=1 or b['transcript']!=beats[0].get('transcript')
                    or sha(brief_path)!=binding.get('brief_sha256') or b['job_id']!=job.job_id
                    or b['source_binding']!={'aroll_sha256':arroll,'segment_id':segment['segment_id'],
                                             'start':segment['start'],'end':segment['end']}
                    or not local_word_anchors_match(b['word_anchors'],anchors)
                    or binding.get('template_id')!=DEPENDENCY_ID+'/'+b['template_id']):
                raise ValueError('Lemo Animi selected inputs differ from approved meaning, source or word clock')
            _template(b);_inputs(job.job_dir,b)


def create_adapter(project_root,python_executable,brief_loader,*,renderer_version=None,dependency_id=DEPENDENCY_ID):
    from edit.hd.tools.broll_component_executor import ReferenceProcessAdapter,ReferenceProcessMedia
    source_root(project_root,dependency_id=dependency_id)
    if renderer_version not in (None,RENDERER_VERSION):
        raise ValueError('Unknown Lemo Animi renderer')
    entry_sha=sha(SKILL/ENTRY);launcher=Path(python_executable).resolve(strict=True)
    def guard(job,recipe,component):
        from edit.hd.tools import visual_canary
        payload=brief_loader(job,recipe,component);b=validate_brief(payload)
        plan=visual_canary.load_approved_visual_plan(job)
        segment=next(s for s in plan['segments'] if s['segment_id']==recipe['segment_id'])
        ar=visual_canary.approved_aroll_record(job,plan)
        if (json.loads(json.dumps(recipe))!=segment['shot_recipe'] or b['job_id']!=job.job_id
                or b['source_binding']!={'aroll_sha256':ar['sha256'],'segment_id':segment['segment_id'],'start':segment['start'],'end':segment['end']}
                or b['template_request']!=json.loads(json.dumps(component['invocation_record']['template_request']))
                or component['template_id']!=DEPENDENCY_ID+'/'+b['template_id'] or component['source_sha256']!=entry_sha
                or sha(SKILL/ENTRY)!=entry_sha or component['renderer_version']!=RENDERER_VERSION
                or component['artifact_contract']!={'width':1080,'height':1920,'fps':24,'alpha':b['alpha']}
                or component['render_window'].get('start_frame')!=0 or component['render_window'].get('end_frame')!=b['composition']['frames']):
            raise ValueError('Lemo Animi component differs from its approved Job, input or clock')
        _inputs(job.job_dir,b);return payload
    def media_loader(job,recipe,component,payload):
        from edit.hd.tools.visual_confirmation import native_result_descriptor
        expected=native_result_descriptor(job,recipe['segment_id'],component['component_id'],hashlib.sha256(payload).hexdigest())
        result=load_result(job.job_dir,payload,expected_record=expected)
        return tuple(ReferenceProcessMedia('lemo-animi-'+hashlib.sha256(r['job_path'].encode()).hexdigest()[:32],r['job_path'],r['sha256'])
                     for r in [{'job_path':expected['path'],'sha256':expected['sha256']},result['media']])
    return ReferenceProcessAdapter(adapter_id='lemo-animi-native-skill-v1',dependency_id=DEPENDENCY_ID,
        approved_executor='reference_adapter',dependency_root=SKILL,entrypoint=ENTRY,entrypoint_sha256=entry_sha,
        producer_version=VERSION,primary_renderer='Python',renderer_version=RENDERER_VERSION,
        artifact_media_type='video',launcher=launcher,launcher_sha256=sha(launcher),self_contained_wrapper=True,
        brief_loader=guard,media_loader=media_loader,timeout_seconds=120,
        argv_template=('{launcher}','{entrypoint}','--skill-root',str(SKILL),'--brief','{brief_path}',
                       '--media-manifest','{media_manifest_fd}','--output','{output_path}'))


def create_binding(adapter,brief_bytes):
    b=validate_brief(brief_bytes);digest=hashlib.sha256(brief_bytes).hexdigest()
    return {'producer_type':'dependency','dependency_id':DEPENDENCY_ID,'entrypoint':ENTRY,'producer_version':VERSION,
        'primary_renderer':'Python','renderer_version':RENDERER_VERSION,'template_origin':'custom_fallback',
        'template_id':DEPENDENCY_ID+'/'+b['template_id'],'template_version':VERSION,'adaptation_level':'structural',
        'source_entrypoint':ENTRY,'source_sha256':adapter.entrypoint_sha256,'brief_sha256':digest,
        'verification_id':hashlib.sha256((adapter.entrypoint_sha256+digest).encode()).hexdigest(),
        'semantic_families':[b['template_request']['semantic_family']],
        'capacity':{'min_units':1,'max_units':b['template_request']['information_units']},
        'invocation_record':{'argv':[str(adapter.launcher),ENTRY],'status':'planned','exit_code':None,'template_request':b['template_request']}}


def create_artifact_probe(*,ffprobe_executable):
    from edit.hd.tools.material_adapter import create_artifact_probe as factory
    return factory(ffprobe_executable=ffprobe_executable)


def consume_result(payload,manifest,output):
    """Consume only the executor's hash-checked media descriptors, without rendering again."""
    b=validate_brief(payload)
    if manifest['brief_sha256']!=hashlib.sha256(payload).hexdigest():
        raise ValueError('Lemo Animi frozen request changed')
    rows={r['media_ref']:r for r in manifest['media']}
    def read(name):
        r=rows['lemo-animi-'+hashlib.sha256(name.encode()).hexdigest()[:32]]
        data=Path('/dev/fd/'+str(r['fd'])).read_bytes()
        if len(data)!=r['byte_length'] or hashlib.sha256(data).hexdigest()!=r['sha256']:
            raise ValueError('Lemo Animi frozen input changed')
        return data
    result=json.loads(read(b['result_record_path']))
    if (result.get('request_sha256')!=hashlib.sha256(payload).hexdigest() or result.get('status')!='completed'
            or result.get('dependency_id')!=DEPENDENCY_ID or result.get('template_id')!=b['template_id']):
        raise ValueError('Lemo Animi frozen completion changed')
    video=read(result['media']['job_path'])
    if hashlib.sha256(video).hexdigest()!=result['media']['sha256'] or len(video)!=result['media']['byte_count']:
        raise ValueError('Lemo Animi frozen video changed')
    target = Path(output)
    # The parent supplies an already opened output descriptor. Regular sample
    # paths still use exclusive creation so a result is never overwritten.
    mode = 'wb' if re.fullmatch(r'/dev/fd/[0-9]+', str(target)) else 'xb'
    with target.open(mode) as stream:
        stream.write(video)



def native_task(job, recipe, component, brief_path, *, approved_task_source, defer_runtime=False):
    payload=Path(brief_path).read_bytes(); b=validate_brief(payload); row=_template(b)
    if (b['job_id']!=job.job_id or sha(brief_path)!=component['brief_sha256'] or
        b['task_source']!=approved_task_source):
        raise ValueError('Lemo Animi task changed after selection')
    _inputs(job.job_dir,b)
    runtime={'status':'pending'} if defer_runtime else check_runtime()
    directory=path(job.job_dir,b['project_directory'])
    return {'action':'execute_native_skill','dependency_id':DEPENDENCY_ID,'native_template':row,
        'native_instructions':[str(path(SKILL,item)) for item in row['native_instructions']],'native_options':[], 'task_source':b['task_source'],
        'template_id':DEPENDENCY_ID+'/'+b['template_id'],'skill_path':str(SKILL/row['skill_path']),
        'job_dir':str(job.job_dir),'brief_path':str(brief_path),'brief_sha256':sha(brief_path),
        'project_directory':str(directory),'runtime':runtime,'segment_id':recipe['segment_id'],
        'component_id':component['component_id'],'requirements':{**b['composition'],'alpha':False,'silent':True,
        'canvas_transport':'identity','native_captions':False,'semantic_goal':b['semantic_goal'],
        'transcript':b['transcript'],'word_anchors':b['word_anchors'],'authorization':b['authorization']},
        'speech':str(path(job.job_dir,b['speech']['job_path'])),'source_binding':b['source_binding'],
        'materials':[str(path(job.job_dir,m['job_path'])) for m in b['materials']],
        'result_record_path':b['result_record_path'],
        'next': ('Read the original Lemo Animi Skill and selected material style. Initialize the isolated Job project '
            'with scripts/lemo_animi_native_adapter.py --job-dir <job_dir> --brief <brief_path> --init-project. '
            'This runs the original initializer and sets the exact parent clock. '
            'Author the native film template using the confirmed meaning, word anchors and authorized assets. '
            'The parent supplies narration and subtitles; do not synthesize audio or run an unrelated review workflow. '
            'Keep ON = 1 in tools/film.py and use animi.Timesheet(fps=FPS, on=ON, ...) '
            'in build(). Set sound.json dur and the authored timesheet to the exact approved frame count at 24 fps. '
            'Animate motion at each drawing; author any intentional holds explicitly. Leave main, _render_pic, draw and post '
            'from the native template intact and author only its settings, load, SHOTS/build and render. '
            'Run scripts/lemo_animi_native_adapter.py --job-dir <job_dir> --brief <brief_path> --capture-render, '
            'then --job-dir <job_dir> --brief <brief_path> --publish --call <returned-call-path>.')}


def project_files(root, directory):
    """Bind the authored native project and input assets, excluding native outputs."""
    root = Path(root).resolve(strict=True)
    directory = Path(directory).resolve(strict=True)
    directory.relative_to(root)
    records = []
    for parent, dirs, files in os.walk(directory, followlinks=False):
        parent = Path(parent)
        if parent == directory:
            dirs[:] = [name for name in dirs if name not in {'out', 'frames', '__pycache__'}]
        elif parent == directory / 'work':
            dirs[:] = [name for name in dirs if name == 'cells']
            files = [name for name in files if name.startswith('anchors_') and name.endswith('.json')]
        dirs[:] = [name for name in dirs if name != '__pycache__']
        for name in [*dirs, *files]:
            item = parent / name
            if item.is_symlink():
                raise ValueError('Lemo Animi project must not contain symbolic links')
            if item.is_file() and not item.name.endswith(('.pyc', '.pyo')):
                records.append(descriptor(root, item))
    return sorted(records, key=lambda item: item['job_path'])


def authored_sources(brief, call):
    return call['project_files']


def initialize_project(job_dir, brief_path):
    job = _execution_job(job_dir)
    root = Path(job_dir).resolve(strict=True)
    brief_path = Path(brief_path).resolve(strict=True)
    brief_path.relative_to(root)
    payload = brief_path.read_bytes()
    b = validate_brief(payload)
    if b['job_id'] != job.job_id:
        raise ValueError('Lemo Animi task belongs to another Job')
    _inputs(root, b)
    from edit.hd.tools.visual_confirmation import require_native_dispatch
    require_native_dispatch(job, DEPENDENCY_ID, brief_path, payload=payload)
    source_root()
    from lemo_animi_native_runtime import initialize_scene
    return initialize_scene(SKILL, path(root, b['project_directory']),
                            style_id=b['template_id'], frames=b['composition']['frames'])


def capture_render(job_dir, brief_path, argv=None, *, native_preparations=None):
    if argv is not None or native_preparations is not None:
        raise ValueError('Lemo Animi uses its original project renderer')
    job = _execution_job(job_dir)
    root = Path(job_dir).resolve(strict=True)
    brief_path = Path(brief_path).resolve(strict=True)
    brief_path.relative_to(root)
    payload = brief_path.read_bytes()
    b = validate_brief(payload)
    _inputs(root, b)
    if b['job_id'] != job.job_id:
        raise ValueError('Lemo Animi task belongs to another Job')
    from edit.hd.tools.visual_confirmation import require_native_dispatch
    require_native_dispatch(job, DEPENDENCY_ID, brief_path, payload=payload)
    directory = path(root, b['project_directory']).resolve(strict=True)
    if not (directory / 'tools/film.py').is_file():
        raise ValueError('Lemo Animi native project requires tools/film.py')
    target = directory / 'out/native.mp4'
    result_path = path(root, b['result_record_path'])
    call_path = result_path.with_name(result_path.stem + '.render-call.json')
    if target.exists() or call_path.exists() or result_path.exists():
        raise ValueError('Preserve completed Lemo Animi results')
    before = project_files(root, directory)
    call = {'schema_version': 1, 'status': 'running', 'dependency_id': DEPENDENCY_ID,
            'request_sha256': hashlib.sha256(payload).hexdigest(), 'upstream_commit': SOURCE_PIN,
            'renderer_version': RENDERER_VERSION, 'project_files': before}
    try:
        from lemo_animi_native_runtime import render_scene
        native = render_scene(SKILL, directory, target, style_id=b['template_id'], frames=b['composition']['frames'])
        if probe(target, alpha=False) != b['composition']:
            raise ValueError('Lemo Animi output differs from approved clock')
        if project_files(root, directory) != before:
            raise ValueError('Lemo Animi project changed during rendering')
        source_root()
        call.update(status='completed', media=descriptor(root, target), native=native)
    except BaseException as error:
        call.update(status='failed', error=str(error))
        raise
    finally:
        artifacts.write_json_artifact(call_path, call)
    return call_path


def _verify_call(root, b, payload, call):
    directory = path(root, b['project_directory']).resolve(strict=True)
    target = directory / 'out/native.mp4'
    native = call.get('native', {})
    native_output = Path(native.get('native_output', '')).resolve()
    native_frames = native.get('native_frames')
    style_path = source_root() / 'plugin/skills/lemo-animi/styles' / b['template_id'] / 'style.json'
    style_hold = json.loads(style_path.read_bytes())['preset'].get('on', 2)
    from lemo_animi_native_runtime import project_hold
    hold = project_hold(directory / 'tools/film.py',
                        source_root() / 'plugin/skills/lemo-animi/scripts/film_template.py',
                        style_hold, historical=True)
    expected_frames = b['composition']['frames']
    if (type(native_frames) is not int or type(hold) is not int or hold < 1
            or not expected_frames <= native_frames < expected_frames + hold
            or native.get('native_hold') != hold):
        raise ValueError('Lemo Animi native frame timing changed')
    native_probe = {'width': 1080, 'height': 1920, 'fps': 24, 'frames': native_frames}
    trim = native.get('trim_command')
    if native_frames == expected_frames:
        if trim is not None or native.get('native_sha256') != native.get('sha256'):
            raise ValueError('Lemo Animi untrimmed output changed')
    else:
        expected_args = ['-v', 'error', '-nostdin', '-i', str(native_output), '-frames:v', str(expected_frames),
                         '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '18', '-movflags', '+faststart',
                         '-n', str(target.with_name(target.stem + '.trimmed.tmp.mp4'))]
        if (not isinstance(trim, list) or len(trim) != len(expected_args) + 1
                or not Path(trim[0]).is_absolute() or trim[1:] != expected_args):
            raise ValueError('Lemo Animi native hold trim changed')
    if (call.get('status') != 'completed' or call.get('dependency_id') != DEPENDENCY_ID
            or call.get('request_sha256') != hashlib.sha256(payload).hexdigest()
            or call.get('upstream_commit') != SOURCE_PIN or call.get('renderer_version') != RENDERER_VERSION
            or call.get('project_files') != project_files(root, directory)
            or native.get('status') != 'rendered' or native.get('style_id') != b['template_id']
            or native.get('frames') != expected_frames
            or (native.get('width'), native.get('height'), native.get('fps')) != (1080, 1920, 24)
            or native.get('renderer') != 'lemo-animi/film_template.py'
            or native.get('source_path') != str(source_root() / 'plugin/skills/lemo-animi')
            or not isinstance(native.get('command'), list) or len(native['command']) != 5
            or native['command'][1:3] != ['-B', '-c']
            or native['command'][-1] != str(directory / 'tools/film.py')
            or not native_output.is_relative_to(directory / 'out') or native_output == target
            or sha(native_output) != native.get('native_sha256')
            or probe(native_output, alpha=False) != native_probe
            or call['media']['sha256'] != native['sha256']
            or exact(root, call['media']) != target.resolve(strict=True)
            or probe(target, alpha=False) != b['composition']):
        raise ValueError('Lemo Animi result differs from the original completed render')


def publish_completed(job_dir,brief_path,call_path,*,native_usage=None):
    if native_usage is not None: raise ValueError('Lemo Animi uses one selected style')
    job=_execution_job(job_dir);payload=Path(brief_path).read_bytes();b=validate_brief(payload);_inputs(job_dir,b)
    if b['job_id']!=job.job_id: raise ValueError('Lemo Animi result belongs to another Job')
    from edit.hd.tools.visual_confirmation import require_native_dispatch
    require_native_dispatch(job, DEPENDENCY_ID, brief_path, payload=payload)
    target=path(job_dir,b['result_record_path'])
    expected_call=target.with_name(target.stem+'.render-call.json')
    if Path(call_path).resolve(strict=True) != expected_call.resolve(strict=True):
        raise ValueError('Lemo Animi render call differs from this Job task')
    call=json.loads(expected_call.read_bytes());_verify_call(job_dir,b,payload,call)
    if target.exists(): raise ValueError('Preserve completed Lemo Animi result')
    artifacts.write_json_artifact(target,{'schema_version':3,'status':'completed','dependency_id':DEPENDENCY_ID,
        'job_id':b['job_id'],'template_id':b['template_id'],'request_sha256':hashlib.sha256(payload).hexdigest(),
        'media':call['media'],'media_probe':b['composition'],'alpha':False,'renderer_version':RENDERER_VERSION,
        'render_call':descriptor(job_dir,call_path),'product_scope':'silent_visual_material',
        'native_captions':False,'subtitle_owner':'parent'})
    return target


def inspect_result(job_dir,payload,*,record_bytes=None):
    b=validate_brief(payload);_inputs(job_dir,b)
    result=json.loads(record_bytes if record_bytes is not None else path(job_dir,b['result_record_path']).read_bytes())
    expected={'schema_version':3,'status':'completed','dependency_id':DEPENDENCY_ID,'job_id':b['job_id'],
        'template_id':b['template_id'],'request_sha256':hashlib.sha256(payload).hexdigest(),
        'media_probe':b['composition'],'alpha':False,'renderer_version':RENDERER_VERSION,
        'product_scope':'silent_visual_material','native_captions':False,'subtitle_owner':'parent'}
    if any(result.get(k)!=v for k,v in expected.items()): raise ValueError('Lemo Animi completion changed')
    result_path=path(job_dir,b['result_record_path'])
    expected_call=result_path.with_name(result_path.stem+'.render-call.json')
    if exact(job_dir,result['render_call']) != expected_call.resolve(strict=True):
        raise ValueError('Lemo Animi render call differs from this Job task')
    call=json.loads(expected_call.read_bytes());_verify_call(job_dir,b,payload,call)
    if result['media']!=call['media']: raise ValueError('Lemo Animi output changed')
    return result


def load_result(job_dir,payload,*,expected_record,expected_renderer_version=RENDERER_VERSION):
    b=validate_brief(payload)
    if expected_record.get('path')!=b['result_record_path'] or expected_renderer_version!=RENDERER_VERSION: raise ValueError('Lemo Animi result binding changed')
    data=path(job_dir,expected_record['path']).read_bytes()
    if len(data)!=expected_record['bytes'] or hashlib.sha256(data).hexdigest()!=expected_record['sha256']: raise ValueError('Lemo Animi result differs from frozen result')
    return inspect_result(job_dir,payload,record_bytes=data)


def main():
    p=argparse.ArgumentParser();p.add_argument('--skill-root',type=Path);p.add_argument('--project-root',type=Path,default=SKILL)
    p.add_argument('--dependency-id',default=DEPENDENCY_ID,choices=[DEPENDENCY_ID]);p.add_argument('--brief',type=Path)
    p.add_argument('--job-dir',type=Path,default=os.environ.get('BROLL_JOB_DIR'));p.add_argument('--capture-render',action='store_true')
    p.add_argument('--init-project',action='store_true')
    p.add_argument('--argv-json');p.add_argument('--publish',action='store_true');p.add_argument('--call',type=Path)
    p.add_argument('--probe',action='store_true');p.add_argument('--media-manifest',type=Path);p.add_argument('--output',type=Path)
    a=p.parse_args()
    if a.probe:
        check_runtime(a.project_root);print(json.dumps({'schema_version':1,'dependency_id':DEPENDENCY_ID,'entrypoint':ENTRY,'producer_version':VERSION,
            'adapter_identity':{'adapter_type':'ReferenceProcessAdapter','approved_executor':'reference_adapter','primary_renderer':'Python'}}))
    elif a.init_project: print(initialize_project(a.job_dir,a.brief))
    elif a.capture_render: print(capture_render(a.job_dir,a.brief,json.loads(a.argv_json) if a.argv_json else None))
    elif a.publish: print(publish_completed(a.job_dir,a.brief,a.call))
    else:
        job=_execution_job(a.job_dir);payload=a.brief.read_bytes()
        if validate_brief(payload)['job_id']!=job.job_id: raise ValueError('Lemo Animi frozen request belongs to another Job')
        consume_result(payload,json.loads(a.media_manifest.read_bytes()),a.output)

if __name__=='__main__': main()
