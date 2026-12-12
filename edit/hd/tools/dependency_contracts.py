"""Shared static execution identities and the one parent output policy."""
from __future__ import annotations
import json
from typing import Any, Mapping

from scripts.package_paths import REFERENCES

SWEETY_DEPENDENCY = "sweety-handdraw-video"

DEPENDENCY_CONTRACTS = {
    'html-video': {"executor": 'reference_adapter', "renderer": 'HyperFrames', "output": 'alpha_video'},
    'hyperframes': {"executor": 'reference_adapter', "renderer": 'HyperFrames', "output": 'alpha_video'},
    'hd-talking-head-local-canonical': {"executor": 'reference_adapter', "renderer": 'HyperFrames', "output": 'alpha_video'},
    'hd-talking-head-relation-motion': {"executor": 'reference_adapter', "renderer": 'RelationMotion', "output": 'opaque_video'},
    'hd-talking-head-semantic-state': {"executor": 'reference_adapter', "renderer": 'SemanticState', "output": 'opaque_video'},
    'hd-talking-head-talkcraft': {"executor": 'reference_adapter', "renderer": 'Remotion', "output": 'opaque_video'},
    'hd-talking-head-talkcraft-overlay': {"executor": 'reference_adapter', "renderer": 'Remotion', "output": 'alpha_video'},
    'paper-collage-ad': {"executor": 'reference_adapter', "renderer": 'PaperCollage', "output": 'opaque_video'},
    'whiteboard-video': {"executor": 'reference_adapter', "renderer": 'Whiteboard', "output": 'opaque_video'},
    'doudou-remotion-whiteboard': {"executor": 'reference_adapter', "renderer": 'Remotion', "output": 'opaque_video'},
    'talkcraft-native-adaptation': {"executor": 'reference_adapter', "renderer": 'Remotion', "output": 'opaque_video'},
    'hyperframes-native-adaptation': {"executor": 'reference_adapter', "renderer": 'HyperFrames', "output": 'by_composition'},
    'paper-collage-hyperframes': {"executor": 'reference_adapter', "renderer": 'HyperFrames', "output": 'opaque_video'},
    'lemo-opuscar': {"executor": 'reference_adapter', "renderer": 'HTMLCanvas', "output": 'opaque_video'},
    'onetake': {"executor": 'reference_adapter', "renderer": 'HTMLCanvas', "output": 'opaque_video'},
    'adu-motion-video': {"executor": 'reference_adapter', "renderer": 'HTMLCanvas', "output": 'opaque_video'},
    'hypit-native-chat': {"executor": 'reference_adapter', "renderer": 'HTMLCanvas', "output": 'opaque_video'},
    'huashu-art-motion': {"executor": 'reference_adapter', "renderer": 'HTMLCanvas', "output": 'by_composition'},
    'eian-riso-broll': {"executor": 'reference_adapter', "renderer": 'HTMLCanvas', "output": 'opaque_video'},
    'datamagic': {"executor": 'reference_adapter', "renderer": 'Remotion', "output": 'opaque_video'},
    'wise-motion': {"executor": 'reference_adapter', "renderer": 'Remotion', "output": 'opaque_video'},
    'openfilm-motion-graphics': {"executor": 'reference_adapter', "renderer": 'OpenFilm', "output": 'opaque_video'},
    'overlay-studio-native': {"executor": 'reference_adapter', "renderer": 'OverlayStudio', "output": 'alpha_video'},
    'huashu-motion-native': {"executor": 'reference_adapter', "renderer": 'HuashuMotion', "output": 'alpha_video'},
    'motion-graphics-native': {"executor": 'reference_adapter', "renderer": 'HyperFrames', "output": 'alpha_video'},
    'lemo-wake': {"executor": 'reference_adapter', "renderer": 'HTMLCanvas', "output": 'opaque_video'},
    'video-talkcraft': {"executor": 'reference_adapter', "renderer": 'Remotion', "output": 'opaque_video'},
    'barty-motion-graphics': {"executor": 'reference_adapter', "renderer": 'HTMLCanvas', "output": 'by_composition'},
    'mg-styles-15': {"executor": 'reference_adapter', "renderer": 'HTMLCanvas', "output": 'opaque_video'},
    'cinecode': {"executor": 'reference_adapter', "renderer": 'HTMLCanvas', "output": 'opaque_video'},
    'video-shotcraft': {"executor": 'reference_adapter', "renderer": 'Remotion', "output": 'opaque_video'},
    'bb-video': {"executor": 'reference_adapter', "renderer": 'HTMLCanvas', "output": 'opaque_video'},
    'bang-motion': {"executor": 'reference_adapter', "renderer": 'HTMLCanvas', "output": 'opaque_video'},
    'papercraft': {"executor": 'reference_adapter', "renderer": 'HTMLCanvas', "output": 'by_composition'},
    'anidoodle': {"executor": 'reference_adapter', "renderer": 'HTMLCanvas', "output": 'by_composition'},
    'sweety-handdraw-video': {"executor": 'reference_adapter', "renderer": 'HTMLCanvas', "output": 'by_composition'},
    'garden-motion-showreel': {"executor": 'reference_adapter', "renderer": 'HTMLCanvas', "output": 'opaque_video'},
    'lemo-animi': {"executor": 'reference_adapter', "renderer": 'Python', "output": 'opaque_video'},
    'useanimations': {"executor": 'reference_adapter', "renderer": 'Lottie', "output": 'alpha_video'},
}

# Complete native creation workflows share the parent task/result contract.
CREATIVE_SKILL_ADAPTERS = {
    'barty-motion-graphics': 'motion_native_skill_adapter',
    'bang-motion': 'motion_native_skill_adapter',
    'mg-styles-15': 'motion_native_skill_adapter',
    'cinecode': 'motion_native_skill_adapter',
    'video-shotcraft': 'motion_native_skill_adapter',
    'bb-video': 'motion_native_skill_adapter',
    'huashu-art-motion': 'motion_native_skill_adapter',
    'papercraft': 'papercraft_native_adapter',
    'anidoodle': 'anidoodle_native_adapter',
    'sweety-handdraw-video': 'sweety_native_adapter',
    'garden-motion-showreel': 'garden_native_adapter',
    'lemo-animi': 'lemo_animi_native_adapter',
}


def creative_skill_adapter(binding):
    module = CREATIVE_SKILL_ADAPTERS.get(binding.get('dependency_id'))
    if module and binding.get('entrypoint') == 'scripts/' + module + '.py':
        return module
    return None

PRIMARY_RENDERERS = {key: value["renderer"] for key, value in DEPENDENCY_CONTRACTS.items()}
REFERENCE_ADAPTER_DEPENDENCIES = frozenset(DEPENDENCY_CONTRACTS)

def _contract(dependency_id):
    if not isinstance(dependency_id, str) or dependency_id not in DEPENDENCY_CONTRACTS:
        raise ValueError("code generation requires a registered dependency")
    return DEPENDENCY_CONTRACTS[dependency_id]


def executor_for(kind: str, binding: Mapping[str, Any]) -> str:
    if kind in {"local_material", "official_material", "external_stock"}:
        return {"local_material": "local-media", "official_material": "official-media", "external_stock": "external-stock"}[kind]
    if kind == "code_generated":
        return _contract(binding.get("dependency_id"))["executor"]
    model = binding.get("model")
    if not isinstance(model, str) or not model:
        model = "invalid-binding"
    if model == "grok-imagine-video":
        return "OpenMontage:GrokVideo"
    provider = binding.get("provider")
    if not isinstance(provider, str) or not provider:
        provider = "invalid-binding"
    return f"ai-provider:{provider}:{model}"


def is_sweety_web_template(dependency_id: Any, template_id: Any) -> bool:
    return (
        dependency_id == SWEETY_DEPENDENCY
        and isinstance(template_id, str)
        and template_id.startswith(SWEETY_DEPENDENCY + "/web-")
    )


def is_sweety_web_broll_template(template_id: str) -> bool:
    catalog = json.loads((REFERENCES / "sweety-handdraw-video-template-catalog.json").read_bytes())
    return any(
        row["candidate_id"] == f"{SWEETY_DEPENDENCY}:{template_id}"
        and row["native_template_group"] == "web_motion"
        and "broll" in row["uses"]
        for row in catalog["native_paths"]
    )


def output_alpha(kind: str, dependency_id: Any, family: Any, layer_role: Any,
                 *, template_id: Any = None) -> bool:
    if kind != "code_generated":
        return False
    mode = _contract(dependency_id)["output"]
    if is_sweety_web_template(dependency_id, template_id):
        return True
    if mode == "by_composition":
        return (family == "aroll_with_overlay" or
                (family == "evidence_with_data_overlay" and layer_role == "annotation"))
    return mode == "alpha_video"
