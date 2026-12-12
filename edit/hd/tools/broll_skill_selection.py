"""Coordinate reviewed native Skill choices; never generate media or motion.

The host judges meaning, visual quality and shared visual patterns. Discovery
is not runtime readiness: existing preflight and adapter validators still apply.
"""
from __future__ import annotations
from scripts.package_paths import PACKAGE_ROOT

import ast
import copy
import hashlib
import importlib.util
import json
import math
import re
from collections import defaultdict
from pathlib import Path
from typing import Mapping

from . import contract_artifacts

_ADAPTERS = (
    "hyperframes_native_adapter", "doudou_adapter", "hypit_native_adapter",
    "adu_native_adapter", "wise_motion_adapter",
    "paper_collage_adapter", "paper_hyperframes_adapter", "whiteboard_adapter",
    "talkcraft_native_adapter", "data_rollup_adapter", "hyperframes_notification_adapter",
    "hyperframes_chatgpt_exchange_adapter",
    "openfilm_motion_adapter",
    "upstream_scene_adapter",
    "riso_native_adapter",
    "datamagic_native_adapter",
    "lemo_wake_adapter",
)
_REGISTRY_DEPENDENT = {
    "data_rollup_adapter",
    "hyperframes_notification_adapter", "hyperframes_chatgpt_exchange_adapter",
}


def talkcraft_candidates(project_root: Path) -> list[dict]:
    """Read original callable recipes and retain their actual native role."""
    source = Path(project_root) / 'scripts/talkcraft_skill_adapter.py'
    spec = importlib.util.spec_from_file_location('_talkcraft_native_catalog', source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return [{"candidate_id": module.DEPENDENCY_ID + ':' + card['card_id'],
             "skill_id": module.DEPENDENCY_ID, "dependency_id": module.DEPENDENCY_ID,
             "entrypoint": module.ENTRY, "template_id": module.DEPENDENCY_ID + '/' + card['card_id'],
             "producer_version": module.VERSION, "source_route": card['card_id'],
             "role": "native" if card['native_role'] == 'scene' else "component",
             "native_role": card['native_role'], "status": "supported",
             "adapter_module": "talkcraft_skill_adapter", "capacity": None,
             "semantic_families": [], "limitations": [
                 "Complete original TalkCraft Skill and recipe; opaque scene output only",
                 "Transitions, camera moves and annotations are components, not standalone B-roll or transparent overlays"]}
            for card in module.load_card_catalog(project_root)]


def native_timing_minimum(template: Mapping, *, variant_keys=None) -> float:
    """Necessary native phase budget in seconds; never a demo's total length.

    Different named phases are sequential; repeated constraints on one phase
    share its maximum. With no selected variant, retain the least demanding
    native choice. This is a lower bound, not proof that choreography fits.
    """
    requirements = template.get('timing_requirements', [])
    if not isinstance(requirements, list):
        raise ValueError('Native timing requirements must be a list')
    variants = {style['key'] for style in template.get('styles', [])}
    if variant_keys is not None:
        if (not isinstance(variant_keys, (list, tuple)) or not variant_keys
                or any(key not in variants for key in variant_keys)):
            raise ValueError('Native timing requires known selected variants')
        choices = list(variant_keys)
    else:
        choices = sorted(variants) or [None]
    budgets = []
    for choice in choices:
        phases = {}
        for requirement in requirements:
            required = {'phase', 'minimum_seconds', 'evidence_quote'}
            optional = {'source_frames', 'source_fps', 'variant_keys'}
            if (not isinstance(requirement, dict) or not required <= set(requirement)
                    or set(requirement) - required - optional
                    or any(not isinstance(requirement[k], str) or not requirement[k].strip()
                           for k in ('phase', 'evidence_quote'))):
                raise ValueError('Native timing requirement is incomplete')
            seconds = requirement['minimum_seconds']
            if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds <= 0:
                raise ValueError('Native timing budget must be positive seconds')
            if ('source_frames' in requirement) != ('source_fps' in requirement):
                raise ValueError('Native frame budget requires its original fps')
            if 'source_frames' in requirement:
                frames, fps = requirement['source_frames'], requirement['source_fps']
                if (any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0
                        for v in (frames, fps)) or abs(frames / fps - seconds) > 1e-9):
                    raise ValueError('Native frame budget differs from its original fps')
            keys = requirement.get('variant_keys')
            if keys is not None and (not isinstance(keys, list) or not keys
                    or len(set(keys)) != len(keys) or any(key not in variants for key in keys)):
                raise ValueError('Native timing budget names an unknown variant')
            if keys is None or choice in keys:
                phases[requirement['phase']] = max(phases.get(requirement['phase'], 0), seconds)
        budgets.append(sum(phases.values()))
    return (max(budgets) if variant_keys is not None else min(budgets)) if budgets else 0.0


def motion_native_candidates(project_root: Path) -> list[dict]:
    """Whole creative workflows; their shared browser is not a source channel."""
    source = Path(project_root) / 'scripts/motion_native_skill_adapter.py'
    spec = importlib.util.spec_from_file_location('_motion_native_catalog', source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    rows = []
    for dependency in module.SOURCES:
        for template in module.load_template_catalog(project_root, dependency_id=dependency):
            if template.get('production_eligible') is False:
                continue
            identity = template['candidate_id']
            native_id = identity.split(':', 1)[1]
            # Barty/Bang expose complete creation workflows. The broader
            # recipe catalogs explicitly distinguish scenes from components.
            native_role = ('scene' if dependency in {'barty-motion-graphics', 'bang-motion'}
                           else template['native_role'])
            uses = template.get('uses', ['broll'] if native_role in {'scene', 'product_promo'} else ['component'])
            rows.append({'candidate_id': identity, 'skill_id': dependency, 'dependency_id': dependency,
                'entrypoint': module.ENTRY, 'template_id': native_id, 'producer_version': module.VERSION,
                'source_route': native_id,
                'role': 'native' if 'broll' in uses else 'component', 'uses': uses,
                'native_role': native_role, 'status': 'supported',
                'adapter_module': 'motion_native_skill_adapter', 'capacity': None,
                'semantic_families': [], 'limitations': [
                    'Invoke the complete pinned native Skill; its workflow owns design and motion',
                    'Review this scene and freeze its actual native result before production']})
            rows[-1].update({field: template[field] for field in
                             ('min_duration_seconds', 'max_duration_seconds', 'timing_requirements',
                              'variant_capabilities', 'styles', 'broll_variant_keys',
                              'canonical_template', 'style_origin', 'cinecode_branches') if field in template})
            if template.get('timing_requirements'):
                source_text = (Path(project_root) / template['native_source']).read_text(encoding='utf-8')
                if any(requirement['evidence_quote'] not in source_text
                       for requirement in template['timing_requirements']):
                    raise ValueError('Native timing budget lacks its original source evidence')
                minimum = native_timing_minimum(template)
                rows[-1]['min_duration_seconds'] = max(
                    rows[-1].get('min_duration_seconds', 0), minimum)
    for module_name in ('papercraft_native_adapter', 'anidoodle_native_adapter', 'sweety_native_adapter', 'garden_native_adapter', 'lemo_animi_native_adapter'):
        spec = importlib.util.spec_from_file_location('_catalog_' + module_name, Path(project_root) / 'scripts' / (module_name + '.py'))
        adapter = importlib.util.module_from_spec(spec); spec.loader.exec_module(adapter)
        for template in adapter.load_template_catalog(project_root):
            identity = template['candidate_id']; native_id = identity.split(':', 1)[1]
            uses = template['uses']
            if 'broll' not in uses:
                uses = list(dict.fromkeys([*uses, 'component']))
            rows.append({'candidate_id': identity, 'skill_id': adapter.DEPENDENCY_ID,
                'dependency_id': adapter.DEPENDENCY_ID, 'entrypoint': adapter.ENTRY,
                'template_id': native_id, 'producer_version': adapter.VERSION,
                'source_route': native_id, 'role': 'native' if 'broll' in uses else 'component',
                'native_role': template['native_role'], 'uses': uses, 'status': 'supported',
                'adapter_module': module_name, 'capacity': None, 'semantic_families': [],
                'limitations': template.get('limitations', [
                    'Invoke the complete original Skill and selected native template',
                    'Native output use, approved inputs and resource authorization remain binding'])})
            rows[-1]['min_duration_seconds'] = template.get('min_duration_seconds', 1 / 24)
            if adapter.DEPENDENCY_ID == 'sweety-handdraw-video' and template['native_template_group'] == 'web_motion':
                rows[-1]['max_duration_seconds'] = 30

    return rows


def _declarations(path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            try:
                value = ast.literal_eval(node.value)
            except (ValueError, TypeError):
                continue
            for target in node.targets:
                if isinstance(target, ast.Name):
                    values[target.id] = value
    return values, tree


def _literal_field(tree, name):
    values = []
    for node in ast.walk(tree):
        expressions = []
        if isinstance(node, ast.Dict):
            expressions = [v for k, v in zip(node.keys, node.values)
                           if isinstance(k, ast.Constant) and k.value == name]
        elif isinstance(node, ast.keyword) and node.arg == name:
            expressions = [node.value]
        elif (isinstance(node, ast.Compare) and isinstance(node.left, ast.Subscript)
              and isinstance(node.left.slice, ast.Constant) and node.left.slice.value == name):
            expressions = list(node.comparators)
        for expression in expressions:
            try:
                value = ast.literal_eval(expression)
            except (ValueError, TypeError):
                continue
            if value not in values:
                values.append(value)
    return values[0] if len(values) == 1 else None


def _native_frame_floor(tree):
    """Read the two existing chained frame-clock guards without importing runtimes."""
    return _native_frame_bounds(tree)[0]


def _native_frame_bounds(tree, *, minimum=None):
    floors = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Compare) and len(node.ops) == 2
                and all(isinstance(op, ast.LtE) for op in node.ops)
                and ((isinstance(node.comparators[0], ast.Subscript)
                      and isinstance(node.comparators[0].slice, ast.Constant)
                      and node.comparators[0].slice.value == "frames")
                     or isinstance(node.comparators[0], ast.Name) and node.comparators[0].id == "frames")
                and isinstance(node.comparators[1], ast.Constant)
                and type(node.comparators[1].value) is int):
            if isinstance(node.left, ast.Constant) and type(node.left.value) is int:
                floor = node.left.value / 24
            elif (minimum is not None and isinstance(node.left, ast.BinOp)
                  and isinstance(node.left.op, ast.Mult)
                  and isinstance(node.left.left, ast.Subscript)
                  and isinstance(node.left.left.value, ast.Name)
                  and node.left.left.value.id == "MIN_SECONDS"
                  and isinstance(node.left.right, ast.Constant) and node.left.right.value == 24):
                floor = minimum
            else:
                raise ValueError("Native frame-clock lower bound changed")
            floors.append((floor, node.comparators[1].value / 24))
    if len(floors) != 1:
        raise ValueError("Native frame-clock declaration changed; review its duration limit")
    return floors[0]


def _native_seconds_ceiling(tree):
    limits = [node.comparators[1].value for node in ast.walk(tree)
              if isinstance(node, ast.Compare) and len(node.ops) == 2
              and isinstance(node.ops[0], ast.Lt) and isinstance(node.ops[1], ast.LtE)
              and isinstance(node.left, ast.Constant) and node.left.value == 0
              and isinstance(node.comparators[0], ast.Name) and node.comparators[0].id == "duration"
              and isinstance(node.comparators[1], ast.Constant)
              and type(node.comparators[1].value) in (int, float)]
    if len(limits) != 1:
        raise ValueError("Native duration limit changed; review its clock")
    return limits[0]


def _discover_native_candidates(project_root: Path, *, native_rows=None, profiles=None) -> list[dict]:
    """Read actual bridge routes and qualified cards, not caller favorites."""
    project = Path(project_root).resolve(strict=True)
    skill = project
    registry = contract_artifacts.read_json_artifact(
        skill / "references/verified-template-registry.json")
    templates = {t["template_id"]: t for t in registry["templates"]
                 if t["template_origin"] == "verified_third_party"}
    found = []

    def add(dep, entry, template, version, *, route=None, families=(),
            capacity=None, role="native", limitations=(), status="supported"):
        found.append({"candidate_id": f"{dep}:{route or template}", "skill_id": dep,
                      "dependency_id": dep, "entrypoint": entry,
                      "template_id": template, "producer_version": version,
                      "source_route": route or template, "role": role,
                      "semantic_families": sorted(families), "capacity": capacity,
                      "status": status, "limitations": list(limitations)})

    for module in _ADAPTERS:
        first = len(found)
        values, tree = _declarations(skill / "scripts" / (module + ".py"))
        dep = ("lemo-opuscar" if module == "upstream_scene_adapter" else
               values.get("DEPENDENCY_ID") or _literal_field(tree, "dependency_id"))
        entry, version = values["ENTRY"], values["VERSION"]
        if not isinstance(dep, str) or not (skill / entry).is_file():
            raise ValueError(f"B-roll discovery entry is incomplete: {module}")
        if module == "upstream_scene_adapter":
            from scripts.upstream_scene_adapter import ONETAKE_TEMPLATE_ID, lemo_styles
            official_styles = lemo_styles(project)
            prefix = f"{dep}:{dep}/"
            if profiles is None:
                from .motion_capabilities import load_profiles
                profiles = load_profiles(project, native_rows=native_rows)
            slugs = {candidate_id.removeprefix(prefix) for candidate_id in profiles
                     if candidate_id.startswith(prefix)}
            if not slugs or not slugs <= official_styles.keys():
                raise ValueError("A registered Lemo style is missing from the official source")
            for slug in sorted(slugs):
                add(dep, entry, dep + "/" + slug, version, route=dep + "/" + slug,
                    limitations=("Invoke the complete original Lemo Skill and selected STYLE; freeze its topic-specific project before native rendering",
                                 "Opaque B-roll only; verify actual materials, Chinese text and subject action for this content"))
            add("onetake", entry, ONETAKE_TEMPLATE_ID, version,
                limitations=("Use the complete OneTake Skill and its original motion.js to author a continuous portrait scene",
                             "Use silent opaque B-roll with locally bound assets and the approved frame clock"))
            found[-1]["max_duration_seconds"] = 60.0
        elif module == "hyperframes_native_adapter":
            routes = values.get("BROLL_ROUTES")
            if not isinstance(routes, (tuple, list)):
                raise ValueError(f"B-roll HyperFrames routes are undeclared: {module}")
            if any(route not in values["ROUTES"] for route in routes):
                raise ValueError(f"B-roll HyperFrames route has no native entry: {module}")
            for route in sorted(routes):
                add(dep, entry, route.replace("/", "-") + "-portrait-adaptation",
                    version, route=route,
                    limitations=("Public native slots only; review duration, Chinese capacity and subject action",))
        elif module == "lemo_wake_adapter":
            add(dep, entry, values["TEMPLATE_ID"], version, route="wake",
                limitations=("Complete native image-to-motion Skill; existing bound image required",
                             "First body shot uses approved cover with hidden presenter; body scenes match semantics"))
        elif module == "openfilm_motion_adapter":
            add(dep, entry, values["TEMPLATE_ID"], version, route="motion-graphics",
                limitations=("Registered native creation template: read its Skill, author the subject-specific scene, and freeze it before rendering; new scenes do not create new template identities",
                             "Opaque B-roll only; inspect real subject action, word anchors, reading time and neighboring visual patterns"))
        elif module == "riso_native_adapter":
            for route, family in sorted(values["FAMILIES"].items()):
                add(dep, entry, dep + "/" + route, version, route=route, families=[family],
                    limitations=("DATA-only native Riso information graphics; not a person/action scene or transparent A-roll overlay",))
                found[-1]["min_duration_seconds"] = values["MIN_SECONDS"][route]
        elif module == "datamagic_native_adapter":
            add(dep, entry, values["TEMPLATE_ID"], version, route=values["ROUTE"],
                families=[values["FAMILY"]], capacity={"min_units": 2, "max_units": 2},
                limitations=("Exactly two sourced comparable rows; opaque full-frame B-roll with a bottom-right presenter window only",))
            found[-1]["candidate_id"] = dep + ":" + values["TEMPLATE_ID"].split("/", 1)[1]
            clock = values["COMPOSITION"]
            found[-1]["min_duration_seconds"] = found[-1]["max_duration_seconds"] = clock["frames"] / clock["fps"]
        elif module == "huashu_motion_adapter":
            for name, families in sorted(values["FAMILIES"].items()):
                template = dep + "/" + name
                if module in _REGISTRY_DEPENDENT and template not in templates:
                    continue
                add(dep, entry, template, version, families=families,
                    capacity=templates[template]["capacity"],
                    limitations=("Only the registered grammar; review source media and reading time",))
        elif module == "paper_hyperframes_adapter":
            add(dep, entry, 'paper-collage-ad-hyperframes-portrait-adaptation', version,
                route=values['ROUTE'], limitations=(
                    "Complete Paper Collage Ad Skill, original Route B authoring and HyperFrames export",
                    "Real paper assets and existing source/clock validation are required",))
        elif module == "talkcraft_native_adapter":
            function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "check_runtime")
            original_files = next(ast.literal_eval(n.value) for n in ast.walk(function)
                                  if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "expected" for t in n.targets))
            for filename in sorted(original_files):
                add(dep, entry, _literal_field(tree, "template_id"), version,
                    route="template/cards/" + filename,
                    limitations=("Use this original native card; only static layout, public props and clock adaptation",))
                if filename == "source-converge.tsx":
                    # Native centering ends at 4.4s and requires a >=1.2s hold.
                    found[-1]["min_duration_seconds"] = 5.6
        else:
            template = values.get("TEMPLATE_ID") or _literal_field(tree, "template_id")
            if not isinstance(template, str):
                raise ValueError(f"B-roll discovery template is incomplete: {module}")
            record = templates.get(template, {})
            # Qualified adapters need an active record, not just source files.
            if module in _REGISTRY_DEPENDENT and not record:
                continue
            families = record.get("semantic_families") or _literal_field(tree, "semantic_families") or ()
            if values.get("FAMILY"):
                families = [values["FAMILY"]]
            add(dep, entry, template, version, families=families,
                capacity=record.get("capacity") or _literal_field(tree, "capacity"),
                limitations=("Use current adapter validation and native components; not a generic scene API",))
            if module == "data_rollup_adapter":
                # render_data_rollup.cjs requires a complete 3-second, 24fps clock.
                found[-1]["min_duration_seconds"] = 3.0
        for row in found[first:]:
            row["adapter_module"] = module
            if module in {"adu_native_adapter", "hypit_native_adapter"}:
                row["min_duration_seconds"] = _native_frame_floor(tree)

    for dep, relative in (
        ("muyang-flat-animation", "muyang-flat-animation/muyang-flat-animation/SKILL.md"),
        ("gbro-collage-broll", "gbro-collage-broll/SKILL.md"),
    ):
        source = project / "vendor" / relative
        if not source.is_file():
            raise ValueError(f"B-roll design Skill is unavailable: {dep}")
        add(dep, str(source.relative_to(project)), dep + "/design", "source",
            role="design", limitations=("Design/image source; execute through this Job selected generation channels after complete-list approval",))
    found.extend(row for row in talkcraft_candidates(project) if row['native_role'] == 'scene')
    found.extend(row for row in (native_rows if native_rows is not None else motion_native_candidates(project)) if row['role'] == 'native')
    ids = [row["candidate_id"] for row in found]
    if len(ids) != len(set(ids)):
        raise ValueError("B-roll discovery returned duplicate identities")
    shared_with_cinecode = {r['canonical_template'] for r in found if r.get('style_origin') == 'lemo-opuscar'}
    for row in found:
        if row['skill_id'] == 'lemo-opuscar' and row['template_id'] in shared_with_cinecode:
            row['cinecode_peer'] = True
    return sorted(found, key=lambda row: row["candidate_id"])


def discover_candidates(project_root: Path) -> list[dict]:
    from .motion_capabilities import describe_candidates, load_profiles

    profiles = load_profiles(project_root)
    candidates = _discover_native_candidates(project_root, profiles=profiles)
    return describe_candidates(project_root, candidates, use="broll", profiles=profiles)

def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"B-roll {label} is required")
    return value


def _duration(row):
    start, end = row.get("start"), row.get("end")
    if (type(start) not in (int, float) or type(end) not in (int, float)
            or not math.isfinite(start) or not math.isfinite(end) or not 0 <= start < end):
        raise ValueError("B-roll semantic window is invalid")
    return end - start


_CHANNEL_ALIASES = {"hyperframes-native-adaptation": "hyperframes",
                    "talkcraft-native-adaptation": "video-talkcraft",
                    "paper-collage-hyperframes": "paper-collage-ad"}
_TALKCRAFT_TEMPLATE_ALIASES = {
    alias: card
    for card in ("info-term-card", "number-counter", "numbered-step-stack", "source-converge")
    for alias in ("template/cards/" + card + ".tsx", "video-talkcraft/" + card)
}


def canonical_identity(row: Mapping) -> tuple[str, str | None]:
    """Resolve reviewed source/template aliases without changing execution IDs."""
    skill = row["skill_id"]
    channel = _CHANNEL_ALIASES.get(skill, skill)
    if not row.get("template_id"):
        return channel, None
    template = row.get("source_route") or row["template_id"]
    if channel == 'cinecode':
        template = row.get('canonical_template', template)
    if channel == "video-talkcraft":
        template = _TALKCRAFT_TEMPLATE_ALIASES.get(template, template)
    return channel, template


def source_channel(skill_id):
    """Count native routes and component adapters under their actual source."""
    return canonical_identity({"skill_id": skill_id})[0]


def _template_identity(row):
    """Count a registered template equally, including native creation styles."""
    channel, template = canonical_identity(row)
    if channel == 'cinecode' and template is not None:
        channel = template.split('/', 1)[0]
    return (channel, template) if template is not None else None


def approved_creative_identity(job, generation, *, segment_id, component_id):
    """Resolve identity from the existing approved request, never its provider."""
    from . import visual_confirmation as confirmation
    if not isinstance(generation, dict):
        raise ValueError("completed generation evidence must be an object")
    authorization, request = generation.get("approved_plan"), generation.get("approved_request")
    if authorization is None and request is None:
        return None
    if not isinstance(authorization, dict) or not isinstance(request, dict):
        raise ValueError("completed media needs its complete approved request reference")
    if generation.get("approved_request_id") != request.get("id"):
        raise ValueError("completed media approved request identity changed")
    checked = confirmation.validate_generation_request(job, authorization, request)
    for reference in request.get("input_files", []):
        confirmation._exact(job.job_dir, reference)
    step = checked["step"]
    if (step["segment_id"], step["component_id"]) != (segment_id, component_id):
        raise ValueError("completed media belongs to another approved visual item")
    proposal = confirmation._read(confirmation._exact(job.job_dir, checked["receipt"]["source"]))
    treatment = confirmation._read(confirmation._exact(job.job_dir, proposal["inputs"]["treatment"]))
    selection = treatment.get("skill_selection", {})
    assignments = [a for a in [*selection.get("assignments", []), *selection.get("overlay_assignments", [])]
                   if (a["segment_id"], a["component_id"]) == (segment_id, component_id)]
    if len(assignments) > 1:
        raise ValueError("approved creative assignment is duplicated")
    if not assignments:
        # The approved plan explicitly selected a standalone generation flow.
        # This is stronger evidence than a provider name on an output receipt.
        from . import generation_channels
        provider = generation_channels.selected_channel(job, request["purpose"])
        return {"skill_id": source_channel(provider["provider"]), "template_id": None,
                "candidate_id": "ai-generated/direct"}
    assignment = assignments[0]
    for field in ("skill_id", "template_id", "candidate_id"):
        _text(assignment.get(field), "approved " + field)
    # source_route distinguishes registered cards that share a wrapper ID.
    return ({field: assignment[field] for field in ("skill_id", "template_id", "candidate_id")}
            | {field: assignment[field] for field in ('source_route', 'canonical_template')
               if assignment.get(field)})


def fixed_identity(row, *, job_dir=None):
    """Keep proven creation identity; an execution receipt alone is insufficient."""
    reference = row.get("completed_record")
    if reference is None:
        # These are direct material sources, not inferred creation Skills.
        if row.get("skill_id") in {"local_material", "official_material", "external_stock"}:
            return {"skill_id": row["skill_id"], "template_id": None}
        return None
    if job_dir is None:
        raise ValueError("fixed creative provenance requires --job-dir")
    from types import SimpleNamespace
    from . import visual_confirmation as confirmation
    root = Path(job_dir).resolve(strict=True)
    if not isinstance(reference, dict) or set(reference) != {"job_path", "sha256", "byte_count"}:
        raise ValueError("fixed material needs a frozen completed-record descriptor")
    record_path = confirmation._path(root, reference["job_path"])
    if (record_path.stat().st_size != reference["byte_count"]
            or contract_artifacts.sha256_file(record_path) != reference["sha256"]):
        raise ValueError("fixed completed record changed")
    record = confirmation._read(record_path)
    workflow = contract_artifacts.read_json_artifact(root / "workflow.json")
    if record.get("status") != "completed" or record.get("job_id") != workflow["job_id"]:
        raise ValueError("fixed creation record belongs to another Job or is incomplete")
    if (record.get("segment_id"), record.get("component_id")) != (row.get("segment_id"), row.get("component_id")):
        raise ValueError("fixed creation record belongs to another visual item")
    media = record["media"]
    path = confirmation._path(root, media["job_path"])
    if (contract_artifacts.sha256_file(path) != media["sha256"]
            or path.stat().st_size != media["byte_count"]):
        raise ValueError("fixed creation media changed")
    identity = approved_creative_identity(SimpleNamespace(job_dir=root, job_id=workflow["job_id"]),
        record["generation"], segment_id=record["segment_id"], component_id=record["component_id"])
    if identity and any(row.get(k) != identity[k] for k in ("skill_id", "template_id")):
        raise ValueError("fixed material differs from its approved creative identity")
    return identity


def _revision_selection_locks(selection, beats, job_dir, director, treatment):
    """Keep confirmed choices outside an explicitly requested local revision."""
    revision = selection.get("revision_locks")
    if revision is None:
        return {}
    if (job_dir is None or not isinstance(director, dict) or not isinstance(treatment, dict)
            or not isinstance(revision, dict)
            or set(revision) != {"previous_receipt", "user_confirmation", "changes"}
            or not isinstance(revision["user_confirmation"], str)
            or not revision["user_confirmation"].strip()
            or not isinstance(revision["changes"], list) or not revision["changes"]):
        raise ValueError("local revision needs the previous confirmation and actual user change")
    if treatment.get("skill_selection") != selection:
        raise ValueError("local revision selection differs from the current treatment")
    from . import visual_confirmation as confirmation
    root = Path(job_dir).resolve(strict=True)
    workflow = contract_artifacts.read_json_artifact(root / "workflow.json")
    _, proposal = confirmation._validate_source(root, revision["previous_receipt"],
                                                  job_id=workflow.get("job_id"))
    previous = confirmation._read(confirmation._exact(root, proposal["inputs"]["treatment"]))
    previous_director = confirmation._read(confirmation._exact(root, proposal["inputs"]["director"]))
    # Once this revision is confirmed, its own receipt becomes the latest.
    # It must carry the same actual decision and the frozen revision record.
    approved = []
    for path in (root / "manifests").glob("visual-authorization-r*.json"):
        payload = confirmation._read(path)
        if (payload.get("source_schema") != confirmation.SCHEMA
                or payload.get("job_id") != workflow.get("job_id")
                or payload.get("authorized_by") != "user"
                or payload.get("authorization_scope") != "visual_plan_and_generation"
                or not str(payload.get("user_confirmation", "")).strip()):
            continue
        checked, source = confirmation._validate_source(root, confirmation._record(root, path),
                                                         job_id=workflow.get("job_id"))
        if type(checked.get("revision")) is not int:
            raise ValueError("confirmed revision has no valid workflow revision")
        approved.append((checked["revision"], confirmation._record(root, path), checked, source))
    if not approved:
        raise ValueError("local revision needs the latest confirmed visual source")
    latest_revision = max(item[0] for item in approved)
    latest = [item for item in approved if item[0] == latest_revision]
    if len(latest) != 1:
        raise ValueError("latest visual confirmation is ambiguous")
    _, latest_ref, latest_receipt, latest_proposal = latest[0]
    compared_director, compared_treatment = director, treatment
    if latest_ref != revision["previous_receipt"]:
        frozen_treatment = confirmation._read(confirmation._exact(root, latest_proposal["inputs"]["treatment"]))
        previous_numbering = proposal.get("numbering", {})
        latest_numbering = latest_proposal.get("numbering", {})
        current_rows = {row["row_id"] for rows in treatment.get("semantic_lists", {}).values() for row in rows}
        instruction = revision["user_confirmation"]
        reply = latest_receipt["user_confirmation"]
        # The same revision instruction may be recorded with a separate usage reply.
        # Its exact frozen plan and numbering still have to match the receipt.
        if (frozen_treatment.get("skill_selection", {}).get("revision_locks") != revision
                or (reply != instruction and not reply.startswith(instruction + "\n"))
                or any(latest_numbering.get(key) != value for key, value in previous_numbering.items())
                or set(latest_numbering) != set(previous_numbering) | current_rows
                or latest_proposal.get("numbering_scope_id") != proposal.get("numbering_scope_id")):
            raise ValueError("local revision does not reference the latest visual confirmation")
        frozen_director = confirmation._read(confirmation._exact(root, latest_proposal["inputs"]["director"]))
        pending = confirmation.unprepared_template_targets(frozen_director, frozen_treatment)
        prepared = {(segment['segment_id'], cid): binding
                    for segment in director['segments'] for cid, binding in segment.get('bindings', {}).items()
                    if (segment['segment_id'], cid) in pending and binding.get('dependency_id')
                    and binding.get('brief_sha256')}
        if prepared:
            confirmation._validate_draft_against_source(root, latest_proposal, director, treatment,
                                                         native_targets=set(prepared))
        compared_director, compared_treatment = confirmation._validate_motion_realization(
            root, frozen_director, frozen_treatment, director, treatment)
        compared_director, compared_treatment = confirmation._normalize_lemo_typography(
            root, frozen_director, frozen_treatment, compared_director, compared_treatment)
        compared_director = confirmation._normalize_verified_technical_revisions(
            frozen_director, frozen_treatment, director, treatment, compared_director)
        if prepared and not frozen_treatment.get('overlay_selection'):
            compared_treatment['overlay_selection'] = frozen_treatment.get('overlay_selection')
        for frozen_segment, compared_segment in zip(frozen_director['segments'], compared_director['segments']):
            for cid, binding in frozen_segment.get('bindings', {}).items():
                if (frozen_segment['segment_id'], cid) in prepared:
                    compared_segment['bindings'][cid] = copy.deepcopy(binding)
        for group in ('beats', 'overlay_beats'):
            frozen_beats = {(beat['segment_id'], beat['component_id']): beat
                            for beat in frozen_treatment['skill_selection'].get(group, [])}
            for beat in compared_treatment['skill_selection'].get(group, []):
                key = (beat['segment_id'], beat['component_id'])
                if key not in prepared:
                    continue
                if beat.get('binding_snapshot') != prepared[key]:
                    raise ValueError('first native binding snapshot is stale')
                if 'binding_snapshot' in frozen_beats[key]:
                    beat['binding_snapshot'] = copy.deepcopy(frozen_beats[key]['binding_snapshot'])
                else:
                    del beat['binding_snapshot']
        # The local request is already confirmed. Technical realization must
        # match that frozen selection, not replay its earlier semantic edit.
        fields = ('semantic_lists', 'motion_queries', 'motion_matches', 'skill_selection',
                  'numbering_scope_id', 'beat_sheet', 'generation_plan', 'overlay_selection')
        if (compared_director != frozen_director
                or any(compared_treatment.get(field) != frozen_treatment.get(field) for field in fields)):
            raise ValueError('technical realization changed the confirmed visual selection')
        choices = {(a['segment_id'], a['component_id']):a['candidate_id'] for a in
                   [*selection.get('assignments', []), *selection.get('overlay_assignments', [])]}
        choices.update({(c['segment_id'],c['component_id']):c['candidate_id'] for c in revision['changes']})
        return choices
    # A later local edit starts from the verified published realization.  The
    # proposal may still contain pre-render inputs for earlier accepted repairs.
    stage = workflow.get("stages", {}).get("visual_direction", {})
    realized = []
    for inventory in (stage.get("artifacts", []), stage.get("lineage", [])):
        records = [{k: item[k] for k in ("path", "sha256", "bytes")} for item in inventory]
        for ref in records:
            if not ref["path"].endswith("/" + confirmation.MAPPING):
                continue
            mapping = confirmation._read(confirmation._exact(root, ref))
            if mapping.get("source_approval") != revision["previous_receipt"]:
                continue
            evidence = confirmation.validate_realization_evidence(root,
                {"visual_direction": {"artifacts": records}}, workflow["revision"],
                revision["previous_receipt"], job_id=workflow.get("job_id"))
            if evidence["mapping"] not in realized:
                realized.append(evidence["mapping"])
        if realized:
            break
    if len(realized) > 1:
        raise ValueError("local revision realized baseline is ambiguous")
    if realized:
        inputs = realized[0]["realization_inputs"]
        previous_director = confirmation._read(confirmation._exact(root, inputs["director"]))
        previous = confirmation._read(confirmation._exact(root, inputs["treatment"]))
    if (treatment.get("numbering_scope_id") != previous.get("numbering_scope_id")
            or proposal.get("numbering_scope_id") != previous.get("numbering_scope_id")):
        raise ValueError("local revision changed the confirmed numbering scope")
    compared_director, compared_treatment = confirmation._normalize_prepared_paper(
        root, proposal, previous_director, previous, compared_director, compared_treatment)
    old = previous["skill_selection"]
    old_beats = {(b["segment_id"], b["component_id"]): b for b in
                 [*old.get("beats", []), *old.get("overlay_beats", [])]}
    old_choices = {(a["segment_id"], a["component_id"]): a["candidate_id"] for a in
                   [*old.get("assignments", []), *old.get("overlay_assignments", [])]}
    previous_rows = {row["semantic_row_id"] for row in proposal["rows"]}
    old_items = [(kind, row) for kind in ("broll", "overlay")
                 for row in previous.get("semantic_lists", {}).get(kind, [])]
    new_items = [(kind, row) for kind in ("broll", "overlay")
                 for row in compared_treatment.get("semantic_lists", {}).get(kind, [])]
    old_rows = {row["row_id"]: row for _, row in old_items}
    new_rows = {row["row_id"]: row for _, row in new_items}
    if (len(old_rows) != len(old_items) or len(new_rows) != len(new_items)
            or set(old_rows) != previous_rows or not set(old_rows) <= set(new_rows)):
        raise ValueError("local revision changed confirmed semantic rows or numbering")
    old_kinds = {row["row_id"]: kind for kind, row in old_items}
    new_kinds = {row["row_id"]: kind for kind, row in new_items}
    if any(new_kinds[key] != kind for key, kind in old_kinds.items()):
        raise ValueError("local revision changed confirmed semantic rows or numbering")
    added_rows = set(new_rows) - previous_rows
    old_segments = {segment["segment_id"]: segment for segment in previous_director["segments"]}
    changes, changed_rows = {}, set()
    for change in revision["changes"]:
        if (not isinstance(change, dict)
                or set(change) - {"semantic_row_id", "segment_id", "component_id", "candidate_id", "segment_changes"}
                or not {"semantic_row_id", "segment_id", "component_id", "candidate_id"} <= set(change)
                or any(not isinstance(change[k], str) or not change[k].strip()
                       for k in ("semantic_row_id", "segment_id", "component_id", "candidate_id"))
                or change["semantic_row_id"] not in new_rows):
            raise ValueError("local revision change must identify a visual row and candidate")
        key = (change["segment_id"], change["component_id"])
        if change["semantic_row_id"] in added_rows:
            before = old_segments.get(change["segment_id"], {})
            strategy = before.get("visual_strategy", {})
            composition = strategy.get("composition", {})
            if (strategy.get("components") != [] or before.get("visible_text") != []
                    or composition.get("family") != "no_broll"
                    or composition.get("presenter_mode") != "full_frame"
                    or new_kinds[change["semantic_row_id"]] != "overlay"):
                raise ValueError("local revision can add a semantic row only on existing plain A-roll")
        if key in changes:
            raise ValueError("local revision change is duplicated")
        changes[key] = change
        changed_rows.add(change["semantic_row_id"])
    checked_selection = compared_treatment.get("skill_selection", {})
    checked_beats = [*checked_selection.get("beats", []), *checked_selection.get("overlay_beats", [])]
    current = {(b["segment_id"], b["component_id"]): b for b in checked_beats}
    if len(current) != len(checked_beats) or set(current) != {(b["segment_id"], b["component_id"]) for b in beats}:
        raise ValueError("local revision selection differs from the current treatment")
    if any(key not in current or current[key].get("semantic_row_id") != change["semantic_row_id"]
           for key, change in changes.items()):
        raise ValueError("local revision change is not an actual matching semantic beat")
    if not added_rows <= changed_rows or any(b.get("semantic_row_id") not in new_rows for b in beats):
        raise ValueError("local revision cannot add an unrequested semantic row")
    untouched_old = {key for key, beat in old_beats.items()
                     if beat.get("semantic_row_id") not in changed_rows}
    untouched_new = {key for key, beat in current.items()
                     if beat.get("semantic_row_id") not in changed_rows}
    if untouched_old != untouched_new or not untouched_old.issubset(old_choices):
        raise ValueError("local revision changed an unaffected visual selection")
    semantic_fields = ("semantic_row_id", "start", "end", "transcript", "semantic_goal",
                       "required_change", "intent_statement", "component_brief", "candidates", "skill_reviews",
                       "binding_snapshot")
    if any(any(current[key].get(field) != old_beats[key].get(field) for field in semantic_fields)
           for key in untouched_old):
        raise ValueError("local revision changed an unaffected semantic beat or candidate review")
    if any(key not in changes for key, beat in current.items()
           if beat.get("semantic_row_id") in changed_rows):
        raise ValueError("every changed adjustable component needs the user's selected candidate")
    editable = {"components", "semantic", "visual_task", "overlay_action", "required_content", "visual_evidence"}
    for row_id, old_row in old_rows.items():
        after = new_rows[row_id]
        if row_id in changed_rows:
            if {k: v for k, v in old_row.items() if k not in editable} != {
                    k: v for k, v in after.items() if k not in editable}:
                raise ValueError("local revision changed the confirmed row original words or clock")
            if ({item["segment_id"] for item in old_row["components"]} !=
                    {item["segment_id"] for item in after["components"]}):
                raise ValueError("local revision changed the confirmed row's segments")
        elif after != old_row:
            raise ValueError("local revision changed an unaffected semantic row")
    for row_id in added_rows:
        refs = new_rows[row_id].get("components", [])
        if (not refs or any((ref["segment_id"], ref["component_id"]) not in changes
                or changes[(ref["segment_id"], ref["component_id"])]["semantic_row_id"] != row_id
                for ref in refs)):
            raise ValueError("local revision added an unrequested semantic component")
    new_segments = {segment["segment_id"]: segment for segment in compared_director["segments"]}
    changed_segments = {change["segment_id"] for change in changes.values()}
    if set(old_segments) != set(new_segments) or any(old_segments[sid] != new_segments[sid]
            for sid in old_segments if sid not in changed_segments):
        raise ValueError("local revision changed an unaffected component or binding")
    if any(any(old_segments[sid].get(field) != new_segments[sid].get(field)
               for field in ("start", "end", "content_item_ids", "visual_intent"))
           for sid in changed_segments):
        raise ValueError("local revision changed the confirmed time or semantic intent")
    for sid in changed_segments:
        before, after = old_segments[sid], new_segments[sid]
        updates = [c["segment_changes"] for c in changes.values()
                   if c["segment_id"] == sid and "segment_changes" in c]
        allowed = {"bindings", "visual_strategy"}
        if updates:
            update = updates[0]
            if (any(item != update for item in updates) or not isinstance(update, dict)
                    or set(update) != {"visible_text", "strategy_revision"}
                    or not isinstance(update["visible_text"], list)
                    or any(not isinstance(text, str) or not text.strip() for text in update["visible_text"])
                    or type(update["strategy_revision"]) is not int
                    or type(before.get("strategy_revision")) is not int
                    or update["strategy_revision"] != before["strategy_revision"] + 1
                    or any(after.get(k) != value for k, value in update.items())):
                raise ValueError("local revision differs from its explicit text and strategy change")
            allowed.update(update)
        if ({k: v for k, v in before.items() if k not in allowed}
                != {k: v for k, v in after.items() if k not in allowed}):
            raise ValueError("local revision changed an unapproved segment field")
        old_strategy, new_strategy = before["visual_strategy"], after["visual_strategy"]
        if ({k: v for k, v in old_strategy.items() if k not in {"mode", "components", "composition"}}
                != {k: v for k, v in new_strategy.items() if k not in {"mode", "components", "composition"}}):
            raise ValueError("local revision changed an unapproved visual strategy field")
        old_composition, new_composition = old_strategy.get("composition", {}), new_strategy.get("composition", {})
        old_components = {c["component_id"]: c for c in old_strategy["components"]}
        new_components = {c["component_id"]: c for c in new_strategy["components"]}
        added = set(new_components) - set(old_components)
        if (len(old_components) != len(old_strategy["components"])
                or len(new_components) != len(new_strategy["components"])
                or set(old_components) - set(new_components)
                or any((sid, cid) not in changes for cid in added)):
            raise ValueError("local revision changed an unapproved visual component")
        for cid, component in old_components.items():
            if (sid, cid) in changes:
                continue
            old_binding = before.get("bindings", {}).get(cid, {})
            new_binding = after.get("bindings", {}).get(cid, {})
            if (new_components[cid] != component or not isinstance(new_binding, dict)
                    or any(new_binding.get(key) != value for key, value in old_binding.items())):
                raise ValueError("local revision changed an unapproved visual component")
        permitted = {"family", "reading_order", "component_dependencies"}
        if ({k: v for k, v in old_composition.items() if k not in permitted}
                != {k: v for k, v in new_composition.items() if k not in permitted}):
            raise ValueError("local revision changed an unapproved presentation or avatar")
        if not added and old_composition != new_composition:
            raise ValueError("local revision changed an unapproved composition")
    old_component_rows = {(r["segment_id"], r["component_id"]): r["semantic_row_id"] for r in proposal["rows"]}
    for (sid, cid), row_id in old_component_rows.items():
        if row_id in changed_rows:
            continue
        before, after = old_segments[sid], new_segments[sid]
        original = [c for c in before["visual_strategy"]["components"] if c["component_id"] == cid]
        current_component = [c for c in after["visual_strategy"]["components"] if c["component_id"] == cid]
        if (len(original) != 1 or current_component != original
                or before.get("bindings", {}).get(cid) != after.get("bindings", {}).get(cid)):
            raise ValueError("local revision changed an unaffected component or binding")
    old_fixed = {(r["segment_id"], r["component_id"]): r for r in old.get("fixed_context", [])}
    new_fixed = {(r["segment_id"], r["component_id"]): r for r in checked_selection.get("fixed_context", [])}
    if (any(key not in old_component_rows for key in old_fixed)
            or {k: v for k, v in old_fixed.items() if old_component_rows[k] not in changed_rows}
            != {k: v for k, v in new_fixed.items() if k in old_component_rows
                and old_component_rows[k] not in changed_rows}):
        raise ValueError("local revision changed an unaffected fixed material")
    new_component_rows = {(ref["segment_id"], ref["component_id"]): row_id
                          for row_id, row in new_rows.items() for ref in row["components"]}
    if any(key not in new_component_rows or (new_component_rows[key] not in changed_rows and key not in old_fixed)
           for key in new_fixed):
        raise ValueError("local revision added an unaffected fixed material")
    locks = {key: old_choices[key] for key in untouched_old}
    locks.update({key: change["candidate_id"] for key, change in changes.items()})
    return locks


def _verified_supplement_routes(job_dir, director, treatment):
    """Separate execution choices only after the existing realization proof.

    The semantic row and numbering remain shared. Its approved primary choices
    stay locked; a supplement is not another opportunity to reroute the table.
    """
    if not isinstance(treatment, Mapping) or not treatment.get('native_supplements'):
        return set(), {}
    if job_dir is None or not isinstance(director, Mapping):
        raise ValueError('native supplement selection requires its actual approved Job and director')
    from . import state, visual_confirmation as confirmation
    root = Path(job_dir)
    authorized = confirmation.validate_visual_authorization(state.load_job(root))
    proposal = authorized['source']
    frozen = confirmation._read(confirmation._exact(root, proposal['inputs']['director']))
    previous = confirmation._read(confirmation._exact(root, proposal['inputs']['treatment']))
    confirmation._normalize_native_supplements(root, proposal, frozen, previous, director, treatment)
    originals = {s['segment_id']:s for s in frozen['segments']}
    current = {s['segment_id']:s for s in director['segments']}
    keys = set()
    locks = {(a['segment_id'],a['component_id']):a['candidate_id']
             for group in ('assignments','overlay_assignments')
             for a in previous.get('skill_selection', {}).get(group, [])}
    for revision in treatment['native_supplements']:
        sid, base, action = (revision[k] for k in ('segment_id','base_component_id','action_component_id'))
        key = (sid,action)
        before, after = originals[sid], current[sid]
        if (key in keys or any(before.get(k) != after.get(k) for k in
                ('start','end','content_item_ids','visual_intent','strategy_revision'))
                or any(after.get('bindings', {}).get(base, {}).get(k) != value
                       for k,value in before.get('bindings', {}).get(base, {}).items())):
            raise ValueError('native supplement selection changed the approved source, clock or row identity')
        keys.add(key)
        locks[key] = 'barty-motion-graphics:barty-motion-graphics/motion-broll'
    return keys, locks


def _execution_identity(beat, supplements):
    key = (beat['segment_id'],beat['component_id'])
    return (('native_supplement', *key) if key in supplements else
            beat.get('semantic_row_id') or (beat['segment_id'] + ':' + beat['component_id']))


def _confirmed_selection_locks(selection, approved_selection):
    """Accept only the complete route map supplied by the verified approval caller."""
    if approved_selection is None:
        return None
    if not isinstance(approved_selection, Mapping):
        raise ValueError("confirmed routes must identify every visual assignment")
    locks = {}
    for group, beats in (("assignments", "beats"), ("overlay_assignments", "overlay_beats")):
        rows = approved_selection.get(group, [])
        if not isinstance(rows, list):
            raise ValueError("confirmed routes must identify every visual assignment")
        keys = set()
        for row in rows:
            if not isinstance(row, Mapping):
                raise ValueError("invalid confirmed visual assignment")
            key = (_text(row.get("segment_id"), "confirmed segment"),
                   _text(row.get("component_id"), "confirmed component"))
            if key in locks:
                raise ValueError("duplicate confirmed visual assignment")
            locks[key] = _text(row.get("candidate_id"), "confirmed candidate")
            keys.add(key)
        if keys != {(row["segment_id"], row["component_id"]) for row in selection.get(beats, [])}:
            raise ValueError("confirmed routes must identify every visual assignment in its original group")
    return locks


def _write_assignments(result, beats, chosen, pool, overlay_keys):
    assignments = [
        {"segment_id": beat["segment_id"], "component_id": beat["component_id"],
         "candidate_id": choice["candidate_id"],
         **{key: pool[choice["candidate_id"]][key]
            for key in ("skill_id", "entrypoint", "template_id", "role", "limitations")},
         "visual_pattern": choice["visual_pattern"], "reason": choice["reason"]}
        | ({"design_plan": copy.deepcopy(choice["design_plan"])} if "design_plan" in choice else {})
        | {field: pool[choice['candidate_id']][field] for field in ('source_route', 'canonical_template')
           if pool[choice['candidate_id']].get(field) and
           (field != 'canonical_template' or pool[choice['candidate_id']]['skill_id'] == 'cinecode')}
        for beat, choice in zip(beats, chosen)
    ]
    result["assignments"] = [row for row in assignments if (row["segment_id"], row["component_id"]) not in overlay_keys]
    result["overlay_assignments"] = [row for row in assignments if (row["segment_id"], row["component_id"]) in overlay_keys]
    return result


def _assign_skills_once(project_root: Path, selection: Mapping, *, catalog, native_skills, job_dir=None,
                        temporarily_disabled=(), director=None, treatment=None,
                        verified_supplements=None, confirmed_locks=None) -> dict:
    """Choose all reviewed visual items jointly: exact channels, then templates."""
    if selection.get("schema_version") != 1 or not isinstance(selection.get("beats"), list):
        raise ValueError("B-roll skill_selection requires schema_version=1 and beats")
    from .visual_assignment import assign_candidates

    pool, skills = catalog, native_skills
    overlays = selection.get("overlay_beats", [])
    if not isinstance(overlays, list):
        raise ValueError("overlay_beats must be a list")
    beats = sorted([*copy.deepcopy(selection["beats"]), *copy.deepcopy(overlays)],
                   key=lambda row: (row["start"], row["segment_id"], row["component_id"]))
    overlay_keys = {(row["segment_id"], row["component_id"]) for row in overlays}
    keys = [(b["segment_id"], b["component_id"]) for b in beats]
    if len(keys) != len(set(keys)):
        raise ValueError("B-roll semantic component is duplicated")
    revision_locks = _revision_selection_locks(selection, beats, job_dir, director, treatment)
    supplements, source_locks = (verified_supplements if verified_supplements is not None else
                                _verified_supplement_routes(job_dir, director, treatment))
    if any(key in revision_locks and revision_locks[key] != value for key,value in source_locks.items()):
        raise ValueError('native supplement selection conflicts with an approved route lock')
    revision_locks.update(source_locks)
    # The treatment's existing first-beat/opening declaration narrows only the
    # first body item.  It does not remove Wake (or any other reviewed route)
    # from the candidate pool for later semantic items.
    first = selection.get("opening")
    if first is not None:
        if not isinstance(first, dict):
            raise ValueError("opening declaration must be an object")
        for field in ("segment_id", "component_id", "candidate_id"):
            _text(first.get(field), "opening " + field)
        if first["candidate_id"] != "lemo-wake:wake":
            raise ValueError("opening must use the registered lemo-wake/wake candidate")
    if first is not None and (first["segment_id"], first["component_id"]) not in keys:
        raise ValueError("opening declaration has no B-roll semantic beat")
    partial = any(c.get("fit") == "unreviewed" for b in beats for c in b.get("candidates", []))
    domains, optimistic_domains = [], []
    for beat in beats:
        _duration(beat)
        for field in ("transcript", "semantic_goal", "required_change"):
            _text(beat.get(field), field)
        reviews = beat.get("skill_reviews", {})
        is_overlay = (beat["segment_id"], beat["component_id"]) in overlay_keys
        if not is_overlay and set(reviews) != skills:
            raise ValueError("B-roll must review the full discovered Skill pool, not only favorite sources")
        for review in reviews.values():
            if review.get("fit") not in {"preferred", "equivalent", "unsuitable", "needs_adapter", "unreviewed"}:
                raise ValueError("B-roll Skill review status is invalid")
            _text(review.get("reason"), "Skill review reason")
        candidates = beat.get("candidates", [])
        if not isinstance(candidates, list) or len({c.get("candidate_id") for c in candidates}) != len(candidates):
            raise ValueError("B-roll concrete candidate reviews are invalid")
        eligible, optimistic = [], []
        for candidate in candidates:
            cid = candidate.get("candidate_id")
            if cid not in pool:
                raise ValueError(f"B-roll candidate was not discovered: {cid}")
            fit = candidate.get("fit")
            if fit not in {"preferred", "equivalent", "unsuitable", "needs_adapter", "unreviewed"}:
                raise ValueError("B-roll candidate fit is invalid")
            _text(candidate.get("reason"), "candidate reason")
            if fit in {"preferred", "equivalent", "unreviewed"}:
                if (cid.startswith("overlay:")) != is_overlay:
                    raise ValueError("visual candidate does not support the semantic item's use")
                if pool[cid]["status"] != "supported" or (not is_overlay and reviews[pool[cid]["skill_id"]]["fit"] in {"unsuitable", "needs_adapter"}):
                    raise ValueError("B-roll candidate is not callable or contradicts the Skill review")
                if fit != "unreviewed":
                    _text(candidate.get("visual_pattern"), "shared visual pattern")
                identity = _execution_identity(beat, supplements)
                if (identity, cid) not in temporarily_disabled:
                    optimistic.append(candidate)
                    if fit != "unreviewed":
                        eligible.append(candidate)
        if first is not None and (beat["segment_id"], beat["component_id"]) == (first["segment_id"], first["component_id"]):
            if beat["start"] != 0:
                raise ValueError("opening must start at 0")
            eligible = [candidate for candidate in eligible
                        if candidate["candidate_id"] == first["candidate_id"]]
            optimistic = [candidate for candidate in optimistic
                          if candidate["candidate_id"] == first["candidate_id"]]
            if (not optimistic and
                    (_execution_identity(beat, supplements), first["candidate_id"]) not in temporarily_disabled):
                raise ValueError("opening candidate is missing or not suitable")
        locked = revision_locks.get((beat["segment_id"], beat["component_id"]))
        if locked is not None:
            eligible = [candidate for candidate in eligible if candidate["candidate_id"] == locked]
            optimistic = [candidate for candidate in optimistic if candidate["candidate_id"] == locked]
            if (not optimistic and
                    (_execution_identity(beat, supplements), locked) not in temporarily_disabled):
                raise ValueError("confirmed revision candidate is not reviewed and feasible")
        domain = eligible
        if not optimistic:
            frames = round(_duration(beat) * 24)
            raise ValueError(f"{beat['segment_id']}:{beat['component_id']} has no timing-feasible candidate "
                             f"for {frames} frames ({beat['start']:.3f}-{beat['end']:.3f}s)")
        domains.append(sorted(domain, key=lambda c: c["candidate_id"]))
        optimistic_domains.append(sorted(optimistic, key=lambda c: c["candidate_id"]))

    recent = selection.get("recent_context", [])
    if not isinstance(recent, list):
        raise ValueError("B-roll recent context must be a list")
    for row in recent:
        for field in ("source_ref", "video_id", "skill_id", "visual_pattern"):
            _text(row.get(field), "recent " + field)
        _duration(row)
    if len({row["video_id"] for row in recent}) > 2:
        raise ValueError("B-roll recent context is limited to the last two videos")
    _text(selection.get("history_note"), "history availability note")
    fixed = selection.get("fixed_context", [])
    if not isinstance(fixed, list):
        raise ValueError("B-roll fixed material context must be a list")
    for row in fixed:
        for field in ("segment_id", "component_id", "visual_pattern", "source_ref", "skill_id"):
            _text(row.get(field), "fixed context " + field)
        _duration(row)
    fixed_routes = [(row, fixed_identity(row, job_dir=job_dir)) for row in fixed]
    # A logical item may span several physical segments. It still receives one
    # native route, one matching operation and one source/template reward.
    def semantic_reviews(domain):
        # Prepared assets and clocks belong to physical parts of the shared review.
        return [{key: value for key, value in candidate.items() if key not in {"native_input_clock", "cinecode_input"}}
                for candidate in domain]

    grouped, optimistic_grouped, group_order = {}, {}, []
    for beat, domain, optimistic in zip(beats, domains, optimistic_domains):
        identity = _execution_identity(beat, supplements)
        if identity not in grouped:
            grouped[identity] = domain
            optimistic_grouped[identity] = optimistic
            group_order.append(identity)
        elif (semantic_reviews(grouped[identity]) != semantic_reviews(domain)
              or semantic_reviews(optimistic_grouped[identity]) != semantic_reviews(optimistic)):
            raise ValueError("parts of one semantic visual item must share the same candidate reviews")
    def normalize(groups):
        return [[{**choice, "channel": source_channel(pool[choice["candidate_id"]]["skill_id"]),
                  "template_id": canonical_identity(pool[choice["candidate_id"]])[1],
                  "template_identity": _template_identity(pool[choice["candidate_id"]])}
                 for choice in groups[identity]] for identity in group_order]
    normalized = normalize(grouped)
    fixed_channels = tuple({source_channel(identity["skill_id"]) for _, identity in fixed_routes if identity})
    fixed_templates = tuple({_template_identity(identity) for _, identity in fixed_routes
                            if identity and _template_identity(identity)})
    def score(choices):
        return (len(set(fixed_channels) | {c["channel"] for c in choices}),
                len(set(fixed_templates) | {c['template_identity'] for c in choices if c['template_identity']}))

    evidence_scope = {"scope": "joint_broll_and_overlay_current_windows",
                      "evidence_scope": "planning_capabilities_not_produced_media"}
    result = copy.deepcopy(dict(selection))
    result.pop("_optimistic_assignments", None)
    if confirmed_locks is not None:
        chosen, choices_by_item = [], {}
        for beat, key, domain in zip(beats, keys, domains):
            cid = confirmed_locks[key]
            choice = next((candidate for candidate in domain if candidate["candidate_id"] == cid), None)
            if choice is None:
                raise ValueError(f"{key[0]}:{key[1]} confirmed candidate is not reviewed and eligible: {cid}")
            identity = _execution_identity(beat, supplements)
            if choices_by_item.setdefault(identity, cid) != cid:
                raise ValueError("parts of one confirmed semantic visual item must share one candidate")
            chosen.append(choice)
        confirmed = [next(choice for choice in group if choice["candidate_id"] == choices_by_item[identity])
                     for identity, group in zip(group_order, normalized)]
        result["diversity_review"] = {**evidence_scope, "selection_mode": "confirmed_assignment",
                                      "confirmed_counts": list(score(confirmed))}
        return _write_assignments(result, beats, chosen, pool, overlay_keys)

    exact = (assign_candidates(normalized,
        fixed_channels=fixed_channels, fixed_templates=fixed_templates)
        if all(normalized) else None)
    optimistic = exact
    optimistic_normalized = normalize(optimistic_grouped)
    if partial:
        optimistic = assign_candidates(optimistic_normalized,
            fixed_channels=fixed_channels, fixed_templates=fixed_templates)
    lower = score(exact) if exact is not None else None
    upper = score(optimistic)
    if lower != upper:
        # Keep a reviewed domain whenever the original solver can preserve
        # both maxima. Re-solving also handles channel rotations of any length.
        retained = optimistic_normalized
        for index, domain in enumerate(normalized):
            if optimistic[index]["fit"] != "unreviewed":
                retained = [*retained[:index], domain, *retained[index + 1:]]
                continue
            if not domain:
                continue
            trial_domains = [*retained[:index], domain, *retained[index + 1:]]
            trial = assign_candidates(trial_domains,
                fixed_channels=fixed_channels, fixed_templates=fixed_templates)
            if score(trial) == upper:
                retained, optimistic = trial_domains, trial
    result["diversity_review"] = {**evidence_scope,
                                  "reviewed_optimum": list(lower) if lower is not None else None,
                                  "reviewed_status": "complete" if exact is not None else "no_complete_assignment",
                                  "optimistic_upper_bound": list(upper)}
    if lower != upper:
        optimistic_by_row = {identity: choice for identity, choice in zip(group_order, optimistic)}
        # These temporary domain reductions are not timing exclusions. Every
        # retry rebuilds the complete domains from the unchanged match cache.
        result["_optimistic_assignments"] = [
            {"segment_id": beat["segment_id"], "component_id": beat["component_id"],
             "candidate_id": optimistic_by_row[_execution_identity(beat, supplements)]["candidate_id"],
             "fit": optimistic_by_row[_execution_identity(beat, supplements)]["fit"]}
            for beat in beats]
    if exact is None:
        result["assignments"], result["overlay_assignments"] = [], []
        return result
    exact_by_row = {identity: choice["candidate_id"] for identity, choice in zip(group_order, exact)}
    chosen = [next(choice for choice in domain if choice["candidate_id"] == exact_by_row[
        _execution_identity(beat, supplements)])
        for beat, domain in zip(beats, domains)]

    def cost(choices):
        patterns, sources = defaultdict(float), defaultdict(float)
        channels, templates = set(), set()
        adjacency = 0.0
        for row in recent:
            duration = _duration(row)
            patterns[row["visual_pattern"]] += duration
            sources[source_channel(row["skill_id"])] += duration
        sequence = [(row["start"], row["end"], row["visual_pattern"]) for row in fixed]
        for row, identity in fixed_routes:
            duration = _duration(row)
            patterns[row["visual_pattern"]] += duration
            if identity:
                channel = source_channel(identity["skill_id"])
                sources[channel] += duration
                channels.add(channel)
            template = _template_identity(identity) if identity else None
            if template:
                templates.add(template)
        for index, (beat, choice) in enumerate(zip(beats, choices)):
            duration = _duration(beat)
            patterns[choice["visual_pattern"]] += duration
            candidate = pool[choice["candidate_id"]]
            channel = source_channel(candidate["skill_id"])
            sources[channel] += duration
            channels.add(channel)
            template = _template_identity(candidate)
            if template:
                templates.add(template)
            sequence.append((beat["start"], beat["end"], choice["visual_pattern"]))
        sequence.sort()
        for previous, current in zip(sequence, sequence[1:]):
            if current[0] >= previous[1] and current[2] == previous[2]:
                adjacency += min(current[1] - current[0], previous[1] - previous[0])
        return (-len(channels), -len(templates), adjacency,
                sum(v * v for v in patterns.values()),
                sum(v * v for v in sources.values()),
                sum(choice["fit"] != "preferred" for choice in choices))

    # The exact maxima cannot be traded away for timing/adjacency preferences.
    # A multi-part item stays on its jointly selected route during refinement.
    identities = [_execution_identity(b, supplements) for b in beats]
    repeated_items = {identity for identity in identities if identities.count(identity) > 1}
    improved = True
    while improved:
        improved = False
        for index, domain in enumerate(domains):
            if identities[index] in repeated_items:
                continue
            current_cost, best = cost(chosen), chosen[index]
            for candidate in domain:
                trial = [*chosen[:index], candidate, *chosen[index + 1:]]
                candidate_cost = cost(trial)
                if candidate_cost < current_cost:
                    best, current_cost = candidate, candidate_cost
            if best != chosen[index]:
                chosen[index] = best
                improved = True
        if improved:
            continue
        # A joint move can escape a local minimum created by two mutually
        # reinforcing choices. Keep it bounded to the reviewed domains.
        best_pair, best_cost = None, cost(chosen)
        for left in range(len(domains)):
            for right in range(left + 1, len(domains)):
                if any(identities[i] in repeated_items for i in (left, right)):
                    continue
                for first in domains[left]:
                    for second in domains[right]:
                        trial = list(chosen)
                        trial[left], trial[right] = first, second
                        trial_cost = cost(trial)
                        if trial_cost < best_cost:
                            best_pair, best_cost = (left, first, right, second), trial_cost
        if best_pair:
            left, first, right, second = best_pair
            chosen[left], chosen[right] = first, second
            improved = True
    # Existing IDs are a preference only after proving the current maxima.
    # Rebuild their choices from today's feasible domains, never old metadata.
    old_groups = [selection.get("assignments", []), selection.get("overlay_assignments", [])]
    if all(isinstance(rows, list) for rows in old_groups):
        previous = [(row, is_overlay) for rows, is_overlay in zip(old_groups, (False, True)) for row in rows]
        if all(isinstance(row, Mapping)
               and all(isinstance(row.get(field), str) for field in ("segment_id", "component_id", "candidate_id"))
               and (((row["segment_id"], row["component_id"]) in overlay_keys) == is_overlay)
               for row, is_overlay in previous):
            previous_ids = {(row["segment_id"], row["component_id"]): row["candidate_id"] for row, _ in previous}
            if len(previous_ids) == len(previous) == len(beats) and set(previous_ids) == set(keys):
                retained = [next((c for c in domain if c["candidate_id"] == previous_ids[key]), None)
                            for key, domain in zip(keys, domains)]
                if all(c is not None for c in retained):
                    grouped_ids = defaultdict(set)
                    for identity, candidate in zip(identities, retained):
                        grouped_ids[identity].add(candidate["candidate_id"])
                    if all(len(ids) == 1 for ids in grouped_ids.values()) and cost(retained)[:2] == cost(chosen)[:2]:
                        chosen = retained
    return _write_assignments(result, beats, chosen, pool, overlay_keys)


def _validate_partial_windows(selection, director):
    """A count proof cannot settle draft windows or competing presentations."""
    if not isinstance(director, Mapping) or not isinstance(director.get("segments"), list):
        raise ValueError("unreviewed candidates require the current director and resolved windows")
    segments = {}
    windows = []
    for segment in director["segments"]:
        sid = segment["segment_id"]
        if sid in segments:
            raise ValueError("director contains duplicate segment windows")
        _duration(segment)
        if any(abs(segment[k] * 24 - round(segment[k] * 24)) > 1e-6 for k in ("start", "end")):
            raise ValueError("partial review requires exact 24fps director windows")
        segments[sid] = segment
        windows.append((segment["start"], segment["end"]))
    windows.sort()
    if any(current[0] < previous[1] - 1e-8 for previous, current in zip(windows, windows[1:])):
        raise ValueError("director windows overlap; resolve B-roll and overlay presentation first")
    for group in ("beats", "overlay_beats"):
        for beat in selection.get(group, []):
            segment = segments.get(beat.get("segment_id"))
            if beat.get("window_status") != "resolved" or segment is None:
                raise ValueError("partial review requires every candidate window to be resolved")
            if any(beat[k] != segment[k] for k in ("start", "end")):
                raise ValueError("candidate window differs from the current director")
            strategy = segment["visual_strategy"]
            if (group == "overlay_beats") != (strategy["composition"]["family"] == "aroll_with_overlay"):
                raise ValueError("candidate window type differs from the director presentation")
            if beat["component_id"] not in {c["component_id"] for c in strategy["components"]}:
                raise ValueError("candidate window component is absent from the director")
    for row in selection.get("fixed_context", []):
        segment = segments.get(row.get("segment_id"))
        if segment is None or any(row[k] != segment[k] for k in ("start", "end")):
            raise ValueError("fixed material window differs from the current director")


def semantic_component_timing(treatment: Mapping | None, beat: Mapping) -> dict | None:
    """Read the component's single semantic timing declaration, without a second schema."""
    from .semantic_visual_plan import component_timing

    if not isinstance(treatment, Mapping):
        return None
    key = (beat.get("segment_id"), beat.get("component_id"))
    for rows in treatment.get("semantic_lists", {}).values():
        for row in rows:
            if row.get("row_id") == beat.get("semantic_row_id"):
                return component_timing(row, key)
    return None


def _planned_timing_failure(row, beat, timing):
    """Exclude only deadlines contradicted by an existing concrete native clock."""
    if timing is None:
        return None
    start = round(beat["start"] * 24)
    earliest = None
    if row.get("adapter_module") == "huashu_stat_adapter":
        target, _, _ = _stat_timing_bounds()
        earliest = start + target
    elif (row.get("candidate_id"), row.get("adapter_module")) == (
            "overlay:grid-card-assemble", "hyperframes_native_adapter"):
        from .overlay_alignment import _grid_tile_seconds
        source = (PACKAGE_ROOT / "vendor/hyperframes/registry/components/grid-card-assemble/grid-card-assemble.html").read_bytes()
        earliest = timing.get("action_start_frame", start) + _grid_tile_seconds(source, _duration(beat)) * 24
    elif (row.get("candidate_id"), row.get("adapter_module")) == (
            "overlay:pin-board", "overlay_studio_adapter"):
        landing, exit_seconds = _pinboard_timing_bounds()
        earliest = timing.get("action_start_frame", start) + landing * 24
        if timing["visible_until_frame"] > beat["end"] * 24 - exit_seconds * 24 + 1e-8:
            return (f"{beat['segment_id']}: PinBoard native exit precedes planned "
                    f"visible_until_frame={timing['visible_until_frame']}")
    if earliest is not None and timing["settled_frame"] + 1e-8 < earliest:
        return (f"{beat['segment_id']}: {row['candidate_id']} cannot finish its native action "
                f"by planned settled_frame={timing['settled_frame']}")
    return None


def _pinboard_timing_bounds():
    source = (PACKAGE_ROOT / "scripts/overlay_studio_adapter.py").read_text()
    bounds = re.findall(r'times\[-1\]\s*\+\s*([\d.]+)\s*\+\s*12\s*/\s*24\s*>\s*'
                        r'card\["end"\]\s*-\s*card\["start"\]\s*-\s*([\d.]+)', source)
    if len(bounds) != 1:
        raise ValueError("Native PinBoard timing declaration changed")
    return tuple(float(value) for value in bounds[0])


def _native_planned_timing_failure(beat, timing, events, *, name, action_times, landing, visible_until):
    """Compare already checked native inputs; movable cues require an input revision."""
    if timing is None:
        return None
    earliest_start = timing.get("action_start_frame", round(beat["start"] * 24)) / 24
    deadline = timing["settled_frame"] / 24
    if max(action_times) + landing > deadline + 1e-8:
        if all(e["basis"] == "current_clause" for e in events):
            earliest = max(max(earliest_start, e["anchor_time"] - 1 / 24) for e in events)
            if earliest + landing > deadline + 1e-8:
                return (f"{beat['segment_id']}: {name} word anchors and native landing cannot "
                        f"finish by planned settled_frame={timing['settled_frame']}")
        raise ValueError(f"{name} native cues miss the planned settled frame; revise the native input or plan")
    if min(action_times) < earliest_start - 1e-8:
        raise ValueError(f"{name} native cues precede the planned action start; revise the native input or plan")
    if visible_until + 1e-8 < timing["visible_until_frame"] / 24:
        raise ValueError(f"{name} native exit precedes planned visibility; revise the native input or plan")
    return None


def assign_skills(project_root: Path, selection: Mapping, *, job_dir=None, director=None, treatment=None,
                  approved_selection=None, planning_timing=True) -> dict:
    """Solve a new assignment or validate exact choices from a verified complete-list approval."""
    from .motion_capabilities import overlay_candidates

    beats = [*selection.get("beats", []), *selection.get("overlay_beats", [])]
    verified = _verified_supplement_routes(job_dir, director, treatment)
    supplements, _ = verified
    confirmed_locks = _confirmed_selection_locks(selection, approved_selection)
    partial = any(c.get("fit") == "unreviewed" for b in beats for c in b.get("candidates", []))
    if partial or confirmed_locks is not None:
        _validate_partial_windows(selection, director)
    native = discover_candidates(project_root)
    catalog = {row["candidate_id"]: row for row in [*native, *overlay_candidates(project_root)]}
    native_skills = {row["skill_id"] for row in native}
    if isinstance(treatment, Mapping) and "motion_matches" in treatment:
        from .motion_match_cache import validate_review_identities
        if selection != treatment.get("skill_selection"):
            raise ValueError("assignment selection differs from the current treatment reviews")
        validate_review_identities(director, treatment, catalog)
    disabled, feasibility_checks, causes = set(), {}, []
    while True:
        try:
            result = _assign_skills_once(project_root, selection, job_dir=job_dir,
                                         catalog=catalog, native_skills=native_skills,
                                         temporarily_disabled=disabled, director=director, treatment=treatment,
                                         verified_supplements=verified, confirmed_locks=confirmed_locks)
        except ValueError as error:
            if causes and 'no timing-feasible candidate' in str(error):
                raise ValueError(f'{error}: ' + '; '.join(dict.fromkeys(causes))) from error
            raise
        failures = []
        optimistic = result.pop("_optimistic_assignments", [])
        for assignment in [*result["assignments"], *result.get("overlay_assignments", []), *optimistic]:
            row = catalog[assignment["candidate_id"]]
            beat = next(b for b in [*selection["beats"], *selection.get("overlay_beats", [])]
                        if (b["segment_id"], b["component_id"]) ==
                        (assignment["segment_id"], assignment["component_id"]))
            cid = row["candidate_id"]
            check_key = (beat["segment_id"], beat["component_id"], cid)
            if check_key not in feasibility_checks:
                review = next(c for c in beat["candidates"] if c["candidate_id"] == cid)
                reason = timing_failure(row, beat, strict=partial or confirmed_locks is not None)
                timing = semantic_component_timing(treatment, beat) if planning_timing else None
                if reason is None:
                    reason = _planned_timing_failure(row, beat, timing)
                if reason is None and row['skill_id'] == 'cinecode' and review['fit'] != 'unreviewed':
                    from scripts.cinecode_catalog import validate_material_plan
                    try:
                        validate_material_plan(row['template_id'].split('/', 1)[1], review.get('cinecode_input'),
                            job_dir=job_dir, generation_steps=(treatment or {}).get('generation_plan', {}).get('steps', []),
                            key=check_key[:2])
                    except (OSError, ValueError) as error:
                        reason = f'{beat["segment_id"]}: {cid}: {error}'
                if reason is None and "native_input_clock" in review:
                    reason = _native_input_clock_failure(row, beat, review,
                        job_dir=job_dir, director=director, treatment=treatment, timing=timing)
                feasibility_checks[check_key] = reason
            reason = feasibility_checks[check_key]
            if reason:
                identity = _execution_identity(beat, supplements)
                failures.append(((identity, row["candidate_id"]), reason))
        if confirmed_locks is not None:
            if failures:
                raise ValueError("confirmed visual route failed its feasibility check: "
                                 + "; ".join(reason for _, reason in failures))
            return result
        if not failures:
            proof = result["diversity_review"]
            if proof["reviewed_optimum"] != proof["optimistic_upper_bound"]:
                pending = [{k: a[k] for k in ("segment_id", "component_id", "candidate_id")}
                           for a in optimistic if a["fit"] == "unreviewed"]
                gap = ("only unreviewed candidates can complete the assignment; complete their semantic review; "
                       if proof["reviewed_optimum"] is None else
                       "unreviewed candidates may increase the joint maximum: "
                       f"{proof['reviewed_optimum']} < {proof['optimistic_upper_bound']}; ")
                raise ValueError(gap +
                    "review only these current optimistic choices, then assign again from the same cache: "
                    + json.dumps(pending, ensure_ascii=False, sort_keys=True))
            return result
        before = len(disabled)
        causes.extend(reason for _, reason in failures)
        disabled.update(key for key, _ in failures)
        if len(disabled) == before:
            raise ValueError("B-roll timing assignment exhausted: " + "; ".join(reason for _, reason in failures))


def _native_input_clock_failure(row, beat, review, *, job_dir, director, treatment, timing=None):
    """Recheck one candidate's real clock; never turn arbitrary input errors into exclusions."""
    from types import SimpleNamespace
    from . import overlay_alignment, pinboard_alignment

    if (row.get("candidate_id"), row.get("adapter_module")) not in {
            ("overlay:pin-board", "overlay_studio_adapter"),
            ("overlay:grid-card-assemble", "hyperframes_native_adapter")}:
        raise ValueError("Native input clock evidence is only supported for PinBoard or Grid")
    evidence = review["native_input_clock"]
    if (not isinstance(evidence, dict) or set(evidence) != {"brief", "events"}
            or not isinstance(evidence["events"], list) or not evidence["events"]):
        raise ValueError("Native input clock needs its brief and actual anchor events")
    ref = evidence["brief"]
    if (not isinstance(ref, dict) or set(ref) != {"path", "sha256", "bytes"}
            or not isinstance(ref["sha256"], str) or not re.fullmatch("[a-f0-9]{64}", ref["sha256"])
            or type(ref["bytes"]) is not int or ref["bytes"] <= 0):
        raise ValueError("Native input clock brief identity is invalid")
    if job_dir is None or not isinstance(director, Mapping) or not isinstance(treatment, Mapping):
        raise ValueError("Native input clock needs the current Job, director and treatment")
    segments = [s for s in director.get("segments", []) if s.get("segment_id") == beat["segment_id"]]
    if (len(segments) != 1 or any(segments[0].get(k) != beat.get(k) for k in ("start", "end"))
            or segments[0]["visual_strategy"]["composition"]["family"] != "aroll_with_overlay"
            or beat["component_id"] not in {c["component_id"] for c in segments[0]["visual_strategy"]["components"]}):
        raise ValueError("Native input clock window or component differs from the current director")
    semantic = [s for s in treatment.get("semantic_lists", {}).get("overlay", [])
                if s.get("row_id") == beat.get("semantic_row_id") and
                any(all(ref.get(k) == beat[k] for k in ("segment_id", "component_id"))
                    for ref in s.get("components", []))]
    if len(semantic) != 1:
        raise ValueError("Native input clock belongs to another semantic row")
    root = Path(job_dir).resolve(strict=True)
    data = overlay_alignment._path(root, ref["path"]).read_bytes()
    if len(data) != ref["bytes"] or hashlib.sha256(data).hexdigest() != ref["sha256"]:
        raise ValueError("Native input clock brief checksum differs")
    brief = json.loads(data, object_pairs_hook=contract_artifacts._strict_object,
                       parse_constant=contract_artifacts._reject_nonfinite)
    workflow = contract_artifacts.read_json_artifact(overlay_alignment._path(root, "workflow.json"))
    job = SimpleNamespace(job_dir=root, stages=workflow["stages"])
    transcript, _ = overlay_alignment._approved(job, "speech_cleanup", "05-speech-cleanup/word-transcript.json")
    timeline, _ = overlay_alignment._approved(job, "edit_structure", "06-edit-structure/timeline-map.json")
    _, aroll_sha = overlay_alignment._approved(job, "edit_structure", "06-edit-structure/edited-aroll.mp4")
    expected = {"aroll_sha256": aroll_sha, **{k: segments[0][k] for k in ("segment_id", "start", "end")}}
    if not isinstance(brief, dict) or brief.get("source_binding") != expected:
        raise ValueError("Native input clock source binding differs from the approved A-roll segment")
    words = contract_artifacts.read_json_artifact(transcript)["words"]
    cuts = contract_artifacts.read_json_artifact(timeline)["segments"]
    if row["candidate_id"] == "overlay:grid-card-assemble":
        actual, source, duration = overlay_alignment.grid_input_clock(root, brief)
        events = overlay_alignment.validate_native_events(actual,
            segment={**segments[0], "visible_text": [e[2] for e in actual]},
            words=words, cuts=cuts, events=evidence["events"])
        try:
            overlay_alignment.validate_grid_clock(actual, source, duration)
        except overlay_alignment.GridClockConflict as error:
            if any(e["basis"] != "current_clause" for e in events):
                raise ValueError("Native clock exclusion needs current-clause word anchors")
            earliest = [(e["slot"], e["kind"], e["text"], max(0, e["anchor_time"] - beat["start"] - 1 / 24))
                        for e in events]
            try:
                overlay_alignment.validate_grid_clock(earliest, source, duration)
            except overlay_alignment.GridClockConflict:
                return str(error)
            raise ValueError("Grid clock can fit earlier word anchors; revise the native input instead of excluding it")
        if timing is None:
            return None
        return _native_planned_timing_failure(beat, timing, events, name="Grid",
            action_times=[beat["start"] + e[3] for e in actual],
            landing=overlay_alignment._grid_tile_seconds(source, duration), visible_until=beat["end"])
    native = pinboard_alignment.execution_contract()
    conflict = None
    try:
        native.validate_input_clock(brief)
    except native.ClockConflict as error:
        conflict = str(error)
    items = brief["doc"]["cards"][0]["params"]["items"].split("|")
    events = pinboard_alignment.validate_anchors(brief,
        segment={**segments[0], "aroll_sha256": aroll_sha, "visible_text": items},
        words=words, cuts=cuts, events=evidence["events"])
    if conflict is not None:
        # A late authoring choice must not masquerade as an unavoidable native budget.
        if any(e["basis"] != "current_clause" for e in events):
            raise ValueError("Native clock exclusion needs current-clause word anchors")
        earliest = copy.deepcopy(brief)
        card = earliest["doc"]["cards"][0]
        card.update(start=0, end=brief["composition"]["frames"] / 24)
        card["params"]["times"] = "|".join(str(max(0, e["anchor_time"] - beat["start"] - 1 / 24)) for e in events)
        try:
            native.validate_input_clock(earliest)
        except native.ClockConflict:
            return conflict
        raise ValueError("PinBoard clock can fit earlier word anchors; revise the native input instead of excluding it")
    if timing is not None:
        landing, exit_seconds = _pinboard_timing_bounds()
        return _native_planned_timing_failure(beat, timing, events, name="PinBoard",
            action_times=[e["effective_time"] for e in events], landing=landing,
            visible_until=beat["start"] + brief["doc"]["cards"][0]["end"] - exit_seconds)
    return None


def _stat_timing_bounds():
    source = (PACKAGE_ROOT / "scripts/huashu_stat_adapter.py").read_text()
    target = re.findall(r'm\["target_frame"\]\s*<\s*(\d+)', source)
    hold = re.findall(r'm\["hold_frames"\]\s*<\s*(\d+)', source)
    tail = re.findall(r'm\["target_frame"\]\s*\+\s*m\["hold_frames"\]\s*>\s*c\["frames"\]\s*-\s*(\d+)', source)
    if any(len(values) != 1 for values in (target, hold, tail)):
        raise ValueError("Native stat timing declaration changed")
    return tuple(int(values[0]) for values in (target, hold, tail))


def timing_failure(row: Mapping, beat: Mapping, *, strict=False) -> str | None:
    """Return the native 24fps duration conflict, if any, without changing state."""
    minimum = row.get("min_duration_seconds")
    maximum = row.get("max_duration_seconds")
    module = row.get("adapter_module")
    if module == 'motion_native_skill_adapter' and row.get('timing_requirements'):
        minimum = max(minimum or 0, native_timing_minimum(row))
    scripts = PACKAGE_ROOT / "scripts"
    if module in {"adu_native_adapter", "hypit_native_adapter", "motion_graphics_adapter",
                  "huashu_motion_adapter", "lemo_wake_adapter", "upstream_scene_adapter",
                  "talkcraft_native_adapter", "doudou_adapter", "riso_native_adapter"}:
        values, tree = _declarations(scripts / (module + ".py"))
        native_minimum = (values["MIN_SECONDS"][row["source_route"]]
                          if module == "riso_native_adapter" else None)
        lower, upper = _native_frame_bounds(tree, minimum=native_minimum)
        minimum = max(minimum or 0, lower)
        maximum = min(maximum, upper) if maximum is not None else upper
    elif module in {"whiteboard_adapter", "paper_collage_adapter"}:
        _, tree = _declarations(scripts / row["entrypoint"].split("/")[-1])
        upper = _native_seconds_ceiling(tree)
        maximum = min(maximum, upper) if maximum is not None else upper
    elif module == "hyperframes_hw_pipeline_adapter":
        source = (scripts / "render_hyperframes_hw_pipeline.cjs").read_text()
        bounds = re.search(r"b\.canvas\.frames\s*>=\s*(\d+)\s*&&\s*b\.canvas\.frames\s*<=\s*(\d+)", source)
        if bounds is None:
            raise ValueError("Native overlay frame-clock declaration changed")
        minimum, maximum = (int(v) / 24 for v in bounds.groups())
    elif module == "datamagic_native_adapter":
        values, _ = _declarations(scripts / (module + ".py"))
        clock = values["COMPOSITION"]
        minimum = maximum = clock["frames"] / clock["fps"]
    elif module in {"hyperframes_notification_adapter", "hyperframes_chatgpt_exchange_adapter"}:
        source = (scripts / row["entrypoint"].split("/")[-1]).read_text()
        frames = re.findall(r"b\.canvas\.duration_in_frames\s*===\s*(\d+)", source)
        if len(frames) != 1:
            raise ValueError("Native fixed frame-clock declaration changed")
        minimum = maximum = int(frames[0]) / 24
    elif module == "data_rollup_adapter":
        source = (scripts / row["entrypoint"].split("/")[-1]).read_text()
        frames = re.findall(r"c\.duration_in_frames\s*>=\s*(\d+)", source)
        if len(frames) != 1:
            raise ValueError("Native rollup frame-clock declaration changed")
        minimum = max(minimum or 0, int(frames[0]) / 24)
    elif module == "huashu_stat_adapter":
        minimum = max(minimum or 0, sum(_stat_timing_bounds()) / 24)
    elif strict and module is None and row.get("role") != "design":
        raise ValueError("Native timing contract is missing its adapter")
    elif strict and module not in {None, "hyperframes_native_adapter", "motion_native_skill_adapter",
                                   "openfilm_motion_adapter", "overlay_studio_adapter",
                                   "paper_hyperframes_adapter", "talkcraft_skill_adapter", "wise_motion_adapter",
                                   "papercraft_native_adapter", "anidoodle_native_adapter", "sweety_native_adapter", "garden_native_adapter", "lemo_animi_native_adapter",
                                   "useanimations_native_adapter"}:
        raise ValueError("Native timing contract is unknown: " + str(module))
    if minimum is None and maximum is None and not strict and row.get('skill_id') != 'cinecode':
        return None
    seconds = _duration(beat)
    frames = round(seconds * 24)
    if (abs(seconds * 24 - frames) > 1e-6 or row.get('skill_id') == 'cinecode'
            and (frames < 1 or any(abs(beat[k] * 24 - round(beat[k] * 24)) > 1e-6 for k in ('start', 'end')))):
        return f"{beat['segment_id']}: {row['candidate_id']} needs an exact 24fps window"
    if minimum is not None and frames < minimum * 24:
        return (f"{beat['segment_id']}: {row['candidate_id']} has {seconds:.3f}s but needs "
                f"at least {minimum}s on an exact 24fps clock")
    if maximum is not None and frames > maximum * 24:
        return f"{beat['segment_id']}: {row['candidate_id']} exceeds its native {maximum}s maximum"
    return None


def validate_fixed_materials(draft: Mapping, selection: Mapping, *, require_bindings=True, job_dir=None) -> None:
    """Only real direct materials may contribute fixed source coverage."""
    adjustable = {(b["segment_id"], b["component_id"])
                  for b in [*selection.get("beats", []), *selection.get("overlay_beats", [])]}
    expected = {}
    for segment in draft["segments"]:
        for component in segment["visual_strategy"]["components"]:
            key = (segment["segment_id"], component["component_id"])
            if component["kind"] != "code_generated" and key not in adjustable:
                expected[key] = (segment, component)
    fixed_rows = selection.get("fixed_context", [])
    fixed = {(row["segment_id"], row["component_id"]): row for row in fixed_rows}
    if len(fixed) != len(fixed_rows) or set(fixed) != set(expected):
        raise ValueError("fixed context must contain every direct material, without adjustable overlays")
    for key, row in fixed.items():
        segment, component = expected[key]
        if component["kind"] not in {"local_material", "official_material", "external_stock", "ai_generated"}:
            raise ValueError("fixed context must reference a direct material kind")
        if any(row[field] != segment[field] for field in ("start", "end")):
            raise ValueError("fixed material window changed")
        identity = fixed_identity(row, job_dir=job_dir)
        if (not row.get("completed_record") and identity
                and identity["skill_id"] != component["kind"]):
            raise ValueError("fixed direct material source differs from its real kind")
        if row.get("template_id") is not None and not identity:
            raise ValueError("fixed material cannot invent a channel or a reusable template")
        binding = segment.get("bindings", {}).get(component["component_id"], {})
        if not binding and not require_bindings:
            continue  # Planning records a proposed source, not verified media identity.
        if row.get("completed_record") is not None:
            from . import visual_confirmation as confirmation
            record = confirmation._read(confirmation._path(Path(job_dir), row["completed_record"]["job_path"]))
            if (binding.get("sha256") != record["media"]["sha256"]
                    or any(binding.get(k) != record.get(k) for k in
                           ("generation_id", "provider", "model", "endpoint_id", "prompt_sha256"))):
                raise ValueError("fixed material binding differs from its completed result")
        dependency = binding.get("dependency_id")
        if not dependency:
            continue
        channel = source_channel(dependency)
        if source_channel(row["skill_id"]) != channel:
            raise ValueError("fixed material cannot invent a channel or a reusable template")


def validate_selection(project_root: Path, draft: Mapping, treatment: Mapping, *, job_dir=None,
                       phase="completed", approved_selection=None) -> dict:
    if phase not in {"planning", "completed"}:
        raise ValueError("unknown visual selection phase")
    selection = treatment.get("skill_selection")
    if not isinstance(selection, dict):
        raise ValueError("B-roll treatment is missing skill_selection")
    # The production caller supplies frozen approved routes, so these are not
    # timed or optimized again. Unapproved standalone checks still use planning.
    computed = assign_skills(project_root, selection, job_dir=job_dir, director=draft, treatment=treatment,
                             approved_selection=approved_selection,
                             planning_timing=phase == "planning" or approved_selection is None)
    if (computed["assignments"] != selection.get("assignments")
            or computed["overlay_assignments"] != selection.get("overlay_assignments", [])):
        raise ValueError("B-roll assignment changed; run assign before building bindings")
    expected, overlay_expected = {}, {}
    for segment in draft["segments"]:
        for component in segment["visual_strategy"]["components"]:
            key = (segment["segment_id"], component["component_id"])
            is_overlay = segment["visual_strategy"]["composition"]["family"] == "aroll_with_overlay"
            if is_overlay and component["kind"] == "code_generated":
                overlay_expected[key] = (segment, component)
                continue
            if (component["kind"] in {"code_generated", "ai_generated"}
                    and (component["kind"] != "ai_generated" or any(
                        (b.get("segment_id"), b.get("component_id")) == (segment["segment_id"], component["component_id"])
                        for b in selection["beats"]))):
                expected[(segment["segment_id"], component["component_id"])] = (segment, component)
    beats = {(b["segment_id"], b["component_id"]): b for b in selection["beats"]}
    if set(beats) != set(expected):
        raise ValueError("B-roll selection must cover every code/AI B-roll component exactly once")
    overlay_beats = {(b["segment_id"], b["component_id"]): b for b in selection.get("overlay_beats", [])}
    if len(overlay_beats) != len(selection.get("overlay_beats", [])) or set(overlay_beats) != set(overlay_expected):
        raise ValueError("joint selection must include every native A-roll overlay as an adjustable item")
    validate_fixed_materials(draft, selection, job_dir=job_dir)
    from .motion_capabilities import overlay_candidates
    pool = {row["candidate_id"]: row for row in [*discover_candidates(project_root), *overlay_candidates(project_root)]}
    from .visual_confirmation import planned_generation_targets
    planned = (planned_generation_targets(project_root, draft, treatment, job_dir=job_dir)
               if phase == "planning" else set())
    all_beats, all_expected = {**beats, **overlay_beats}, {**expected, **overlay_expected}
    for assignment in [*computed["assignments"], *computed["overlay_assignments"]]:
        key = (assignment["segment_id"], assignment["component_id"])
        beat, (segment, component) = all_beats[key], all_expected[key]
        candidate = pool[assignment["candidate_id"]]
        if beat["start"] != segment["start"] or beat["end"] != segment["end"]:
            raise ValueError("B-roll semantic window drifted from the draft")
        if beat.get("intent_statement") != segment["visual_intent"]["statement"] or beat.get("component_brief") != component["brief"]:
            raise ValueError("B-roll semantic intent or component brief changed after selection")
        binding = segment["bindings"].get(component["component_id"])
        if not isinstance(binding, dict) or beat.get("binding_snapshot") != binding:
            raise ValueError("B-roll complete binding drifted from the selected inputs")
        if key in planned:
            continue  # Exact route/config/steps checked; actual inputs remain mandatory at publication.
        if candidate["role"] == "design":
            if (component["kind"] != "ai_generated"
                    or binding.get("execution_mode") not in {"reuse_completed_generated_media", "reuse_completed_lovart_video"}
                    or not binding.get("provider") or not binding.get("generation_id")
                    or (binding.get("execution_mode") == "reuse_completed_generated_media" and not binding.get("sha256"))):
                raise ValueError("B-roll design Skill must bind a completed generated-media result")
            if job_dir is not None:
                from . import motion_capabilities, state
                record, _ = motion_capabilities._ai_brief_evidence(job_dir, treatment, segment, assignment["component_id"])
                identity = approved_creative_identity(state.load_job(Path(job_dir)), record.get("generation", {}),
                    segment_id=segment["segment_id"], component_id=assignment["component_id"])
                if not identity or any(identity[k] != assignment[k] for k in ("skill_id", "template_id", "candidate_id")):
                    raise ValueError("generated media does not belong to the approved creative template")
        elif (component["kind"] != "code_generated"
              or any(binding.get(field) != candidate[field] for field in
                     ("dependency_id", "entrypoint", "template_id", "producer_version"))):
            raise ValueError("B-roll binding does not execute the selected native candidate")
    return {"status": "pass", "planned_inputs": sorted(planned), "assignments": computed["assignments"],
            "overlay_assignments": computed["overlay_assignments"],
            "diversity_review": computed["diversity_review"],
            "history_note": selection["history_note"],
            "recent_context": selection.get("recent_context", [])}
