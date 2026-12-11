"""Compile the single authored storyboard into existing native production inputs.

Input v1: opening, rows, scenes, production, and optional tail/keyword_style.
Rows carry stable shot_id, exact start_word/end_word/quote, scene_id, picture, screen,
audio, depth, transition, keywords, rear_keywords and optional dialogue_bubbles.
Keyword and dialogue windows use absolute edited-body frames. Scene IDs are physical segment IDs;
a scene is described once and may span consecutive sentence rows. Production
contains native treatment metadata; beat_sheet and semantic_lists are derived.
No files, Jobs, media generation or production state are changed here.
"""
from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass
from typing import Mapping

FPS = 24
SHOT_NUMBERING = "full-film-v1"
TRANSITION_LABELS = {"continuous": "延续", "cut": "直接切", "match": "匹配切",
                     "motion": "动作接切", "occlusion": "遮挡揭示", "dissolve": "叠化"}
REVEAL_DIRECTIONS = {"left": "从左侧揭开", "right": "从右侧揭开",
                     "up": "从顶部揭开", "down": "从底部揭开"}
EVIDENCE_LABELS = {"claim": "画面要讲清的关系", "hero": "叙事主体",
                   "start_state": "初态", "interaction": "实际作用",
                   "result": "看得见的结果", "framing": "成片构图"}


class StoryboardError(ValueError):
    pass


@dataclass(frozen=True)
class Storyboard:
    director: dict
    treatment: dict
    plan: dict


def _spoken_characters(text):
    return re.sub(r'[\s，。！？、；：,.!?;:“”‘’"「」『』]', '', text)


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise StoryboardError(f"{label} must be nonempty text")
    return value


def _integer(value, label, minimum=0):
    if type(value) is not int or value < minimum:
        raise StoryboardError(f"{label} must be an integer >= {minimum}")
    return value


def _transition(value, label, *, last=False):
    if value is None:
        value = {"kind": "cut", "anchor": "直接切换", "action": "沿当前画面结束", "frames": 0}
    if not isinstance(value, dict) or not {"kind", "anchor", "action", "frames"} <= set(value):
        raise StoryboardError(f"{label} needs kind, anchor, action and frames")
    if set(value) - {"kind", "anchor", "action", "frames", "direction"}:
        raise StoryboardError(f"{label} contains unknown transition fields")
    kind = value["kind"]
    if kind not in TRANSITION_LABELS:
        raise StoryboardError(f"{label} has an unsupported kind")
    _text(value["anchor"], label + ".anchor")
    _text(value["action"], label + ".action")
    frames = _integer(value["frames"], label + ".frames")
    if (kind in {"occlusion", "dissolve"} and frames < 2) or (kind not in {"occlusion", "dissolve"} and frames):
        raise StoryboardError(f"{label} frames do not match its kind")
    if kind == "occlusion":
        if value.get("direction") not in REVEAL_DIRECTIONS:
            raise StoryboardError(f"{label} needs a valid occlusion direction")
    elif "direction" in value:
        raise StoryboardError(f"{label} direction is only used by occlusion")
    if last and (kind != "cut" or frames):
        raise StoryboardError("the final row must end with a zero-frame cut")
    return copy.deepcopy(value)


def _speech(words, body_frames):
    if not isinstance(words, list) or not words:
        raise StoryboardError("approved speech words are required")
    previous = 0.0
    for index, word in enumerate(words):
        if not isinstance(word, dict):
            raise StoryboardError("approved speech word must be an object")
        _text(word.get("text"), f"word {index}.text")
        start, end = word.get("start"), word.get("end")
        if (any(type(v) not in (int, float) or not math.isfinite(v) for v in (start, end))
                or not 0 <= start < end <= body_frames / FPS + 1e-6 or start < previous - 1e-6):
            raise StoryboardError("approved speech must use the ordered edited-body clock")
        previous = start


def _aroll(scene_id, text):
    return {"segment_id": scene_id, "content_item_ids": [], "visible_text": [],
            "visual_intent": {"segment_id": scene_id, "statement": text,
                "semantic_goals": ["contextualize"], "claims": [], "entities": [], "relations": [],
                "requirements": {key: "low" for key in ("verifiability", "realism", "abstraction", "product_specificity", "emotional_intensity")},
                "presenter_presence": "required"},
            "visual_strategy": {"schema_version": 1, "segment_id": scene_id, "mode": "none",
                "rationale": text, "components": [], "composition": {"family": "no_broll",
                    "presenter_mode": "full_frame", "reading_order": [], "component_dependencies": []}},
            "candidate_snapshots": {}, "bindings": {}, "strategy_revision": 1}


def _keyword_fields(raw, row):
    keywords = raw.get("keywords")
    if not isinstance(keywords, list) or any(not isinstance(k, str) or not k or k not in row["quote"] for k in keywords):
        raise StoryboardError(f"{row['shot_id']}.keywords must explicitly select exact spoken substrings")
    if len(set(keywords)) != len(keywords):
        raise StoryboardError("keywords must be unique within a sentence")
    rear = raw.get("rear_keywords")
    if not isinstance(rear, list):
        raise StoryboardError(f"{row['shot_id']}.rear_keywords must be explicitly supplied")
    previous = row["start_frame"]
    for item in rear:
        if (not isinstance(item, dict) or not {"text", "start_frame", "end_frame"} <= set(item)
                or set(item) - {"text", "display", "start_frame", "end_frame", "fit"}):
            raise StoryboardError("rear_keywords need exact text, start_frame and end_frame")
        text = item["text"]
        display = item.get("display", text)
        if not isinstance(text, str) or not text or text not in row["quote"]:
            raise StoryboardError("rear keyword text must be an exact spoken substring")
        if not isinstance(display, str) or not 2 <= len(display) <= 3:
            raise StoryboardError("rear keyword display must contain two or three characters")
        if "fit" in item and (item["fit"] != "compact" or len(display) != 2
                              or any(not "\u3400" <= char <= "\u9fff" for char in display)):
            raise StoryboardError("compact rear keyword fit requires two Chinese characters")
        start = _integer(item["start_frame"], "rear keyword start")
        end = _integer(item["end_frame"], "rear keyword end")
        if not row["start_frame"] <= start < row["end_frame"] or start >= end or start < previous:
            raise StoryboardError("rear keyword windows must start in their sentence and be ordered")
        previous = end
    row["keywords"], row["rear_keywords"] = copy.deepcopy(keywords), copy.deepcopy(rear)


def _dialogue_fields(cues, row, scene_end):
    """Keep dialogue on its spoken clock when a continuous B-roll scene changes framing."""
    from .visual_strategy import PHONE_TOP_SAFE_Y

    if not isinstance(cues, list) or row["decision"] != "broll":
        raise StoryboardError("parent dialogue bubbles belong to a B-roll row")
    result = []
    required = {"text", "start_frame", "end_frame", "x", "y"}
    for cue in cues:
        if not isinstance(cue, dict) or not required <= set(cue) or set(cue) - required - {"style", "tail_x"}:
            raise StoryboardError("a dialogue bubble needs text, body-frame timing and a position")
        text = _text(cue["text"], "dialogue text").strip()
        if not text.isprintable():
            raise StoryboardError("dialogue text must fit on one line")
        start = _integer(cue["start_frame"], "dialogue start")
        end = _integer(cue["end_frame"], "dialogue end")
        if not row["start_frame"] <= start < row["end_frame"] or not start + FPS <= end <= scene_end:
            raise StoryboardError("dialogue must start in its shot and stay within the shared scene for at least 24 frames")
        x = _integer(cue["x"], "dialogue x")
        y = max(_integer(cue["y"], "dialogue y"), PHONE_TOP_SAFE_Y)
        tail_x = cue.get("tail_x")
        if x >= 1080 or y >= 1920 or (tail_x is not None and _integer(tail_x, "dialogue tail x") >= 1080):
            raise StoryboardError("dialogue anchors must lie on the portrait canvas")
        style = cue.get("style", "paper")
        if style not in ("paper", "felt"):
            raise StoryboardError("dialogue style must be paper or felt")
        result.append({"text": text, "start_frame": start, "end_frame": end, "x": x,
                       "y": y, "tail_x": tail_x, "style": style})
    return result


def _boundary_checks(rows):
    rear_keywords = [word for row in rows for word in row["rear_keywords"]]
    span_ends = {row["scene_id"]: row["end_frame"] for row in rows}
    previous_rear_end = 0
    for row in rows:
        for word in row["rear_keywords"]:
            if word["start_frame"] < previous_rear_end or word["end_frame"] > span_ends[row["scene_id"]]:
                raise StoryboardError("rear keyword windows cannot overlap or extend beyond their continuous scene")
            previous_rear_end = word["end_frame"]
    previous_end = 0
    for index, row in enumerate(rows[:-1]):
        transition = row["transition"]
        if not transition["frames"]:
            continue
        following = rows[index + 1]
        if row["segment_id"] == following["segment_id"]:
            raise StoryboardError("a shared native scene must remain continuous across its sentence rows")
        before = transition["frames"] // 2
        start, end = row["end_frame"] - before, row["end_frame"] + transition["frames"] - before
        if start < row["start_frame"] or end > following["end_frame"] or start < previous_end:
            raise StoryboardError("transition windows must fit both rows and must not overlap")
        if any(word["start_frame"] < end and word["end_frame"] > start for word in rear_keywords):
            raise StoryboardError("rear keyword windows cannot overlap a rendered transition")
        previous_end = end


def _overlay_tracks(raw, rows, body_frames):
    """Bind one independent sticker to every shot its body-frame window touches."""
    if not isinstance(raw, list):
        raise StoryboardError("overlay_tracks must be a list")
    tracks, ids = [], set()
    fields = {"id", "start_frame", "end_frame", "picture", "channel", "template", "media", "native_receipt"}
    for track in raw:
        if not isinstance(track, dict) or set(track) != fields:
            raise StoryboardError("an independent overlay needs its timing, picture, native route and media evidence")
        identifier = _text(track["id"], "overlay track id")
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", identifier) or identifier in ids:
            raise StoryboardError("overlay track id must be unique")
        ids.add(identifier)
        for field in ("picture", "channel", "template"):
            _text(track[field], f"{identifier}.{field}")
        start = _integer(track["start_frame"], f"{identifier}.start_frame")
        end = _integer(track["end_frame"], f"{identifier}.end_frame", 1)
        if not start < end <= body_frames:
            raise StoryboardError("independent overlay must fit the edited body clock")
        for field in ("media", "native_receipt"):
            ref = track[field]
            if (not isinstance(ref, dict) or set(ref) != {"path", "sha256", "bytes"}
                    or not isinstance(ref["path"], str) or not ref["path"]
                    or not isinstance(ref["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", ref["sha256"])
                    or type(ref["bytes"]) is not int or ref["bytes"] <= 0):
                raise StoryboardError("overlay media and native receipt need exact Job file references")
        covered = [row for row in rows if row["start_frame"] < end and start < row["end_frame"]]
        if not any(row["kind"] == "speech" for row in covered):
            raise StoryboardError("an independent overlay needs a spoken shot")
        normalized = {**copy.deepcopy(track), "shot_ids": [row["shot_id"] for row in covered]}
        tracks.append(normalized)
        for row in covered:
            row.setdefault("overlay_track_ids", []).append(identifier)
    return tracks


def set_full_frame_base_layout(strategy):
    """Place a single native full-frame base on its original canvas."""
    components = strategy.get("components", [])
    if strategy.get("composition", {}).get("family") != "single_full_frame" or len(components) != 1:
        return
    base = components[0]
    if (base.get("kind") == "code_generated" and base.get("layer_role") == "base"
            and base.get("layout_slot") == "main"):
        base["layout_slot"] = "full_frame"


def set_director_beat_fields(selection, director):
    """Take native handoff fields from the scene that owns the approved component."""
    segments = {segment["segment_id"]: segment for segment in director["segments"]}
    for group in ("beats", "overlay_beats"):
        for beat in selection.get(group, []):
            segment = segments[beat["segment_id"]]
            component = next(component for component in segment["visual_strategy"]["components"]
                             if component["component_id"] == beat["component_id"])
            beat.setdefault("intent_statement", segment["visual_intent"]["statement"])
            beat.setdefault("component_brief", component["brief"])


def compile_storyboard(payload, speech, *, body_frames, reused_generation_steps=frozenset()):
    """Return deterministic native director/treatment and the approved full plan.

    `body_frames` comes from the approved edited media, never the final word.
    Row boundaries use the next sentence's first word, rounded to 24fps; the
    first row starts at zero. The last row includes remaining body silence,
    unless an explicit tail describes that same final native scene's hold.
    """
    if not isinstance(payload, Mapping) or payload.get("schema_version") != 1:
        raise StoryboardError("storyboard schema_version must be 1")
    _integer(body_frames, "body_frames", 1)
    _speech(speech, body_frames)
    rows_in = payload.get("rows")
    if not isinstance(rows_in, list) or not rows_in:
        raise StoryboardError("storyboard rows are required")
    scenes_in = payload.get("scenes")
    if not isinstance(scenes_in, list) or not scenes_in:
        raise StoryboardError("storyboard scenes must describe each physical scene once")
    scenes = {}
    for scene in scenes_in:
        if not isinstance(scene, dict):
            raise StoryboardError("scene must be an object")
        identity = _text(scene.get("scene_id"), "scene_id")
        if re.fullmatch(r"seg-[A-Za-z0-9_-]+", identity) is None:
            raise StoryboardError("scene_id must be a renderable seg- identifier")
        if identity in scenes:
            raise StoryboardError("scene_id must be unique")
        scenes[identity] = scene
    production = copy.deepcopy(payload.get("production", {}))
    if not isinstance(production, dict) or {"semantic_lists", "beat_sheet"} & set(production):
        raise StoryboardError("production cannot author derived semantic_lists or beat_sheet")
    opening = copy.deepcopy(payload.get("opening", {}))
    if not isinstance(opening, dict):
        raise StoryboardError("opening must be an object")
    opening.setdefault("mode", "local")
    if opening["mode"] not in {"none", "static", "local", "video"}:
        raise StoryboardError("opening.mode must be none/static/local/video")
    opening.setdefault("duration_frames", 0 if opening["mode"] == "none" else FPS)
    offset = _integer(opening["duration_frames"], "opening.duration_frames")
    if (opening["mode"] == "none") != (offset == 0):
        raise StoryboardError("opening duration must match whether opening is enabled")
    if "production_note" in opening:
        _text(opening["production_note"], "opening.production_note")
    opening.update(shot_id=opening.get("shot_id", "opening"), kind="opening", start_frame=0, end_frame=offset,
                   picture=opening.get("picture", "封面分层轮廓剪纸飞入，人物落位后轻晃收稳"),
                   screen=opening.get("screen", "沿用已确认封面文字，前5帧保留原封面"),
                   audio="无声", depth=opening.get("depth", "封面人物、标题与道具分层"),
                   transition=_transition(opening.get("transition"), "opening.transition"), keywords=[], rear_keywords=[])
    if opening["transition"]["frames"]:
        raise StoryboardError("opening supports an editorial cut; rendered transition effects apply to body rows")
    opening.pop("number", None)
    if offset:
        opening["number"] = 1
    rows, cursor, ids, used = [], 0, {opening["shot_id"]}, []
    for index, raw in enumerate(rows_in):
        if not isinstance(raw, dict):
            raise StoryboardError("each sentence row must be an object")
        sid = _text(raw.get("shot_id"), "shot_id")
        if sid in ids:
            raise StoryboardError("shot_id must be unique and stable")
        ids.add(sid)
        number = index + 1 + bool(offset)
        start, end = raw.get("start_word"), raw.get("end_word")
        if type(start) is not int or type(end) is not int or start != cursor or not start < end <= len(speech):
            raise StoryboardError("sentence word spans must cover all approved speech without gaps or overlaps")
        quote = "".join(word["text"] for word in speech[start:end])
        if raw.get("quote") != quote:
            raise StoryboardError(f"{sid}.quote must exactly match the approved cleaned speech")
        display_quote = raw.get("display_quote")
        if display_quote is not None:
            display_quote = _text(display_quote, f"{sid}.display_quote")
            if _spoken_characters(display_quote) != _spoken_characters(quote):
                raise StoryboardError(f"{sid}.display_quote may adjust punctuation and spaces only")
        else:
            display_quote = quote.lstrip(" ，、,")
        scene_id = _text(raw.get("scene_id"), f"{sid}.scene_id")
        if scene_id not in scenes:
            raise StoryboardError("sentence references an unknown scene_id")
        if scene_id in used and used[-1] != scene_id:
            raise StoryboardError("shared scene rows must be contiguous; use a separate scene ID for a later appearance")
        if not used or used[-1] != scene_id:
            used.append(scene_id)
        begin = 0 if index == 0 else rows[-1]["end_frame"]
        finish = body_frames if end == len(speech) else round(speech[end]["start"] * FPS)
        if "end_frame" in raw:
            selected_end = _integer(raw["end_frame"], f"{sid}.end_frame", 1)
            lower = round(speech[end - 1]["end"] * FPS)
            if not lower <= selected_end <= finish or (end == len(speech) and selected_end != body_frames):
                raise StoryboardError("an authored boundary must lie in the silent gap before the next sentence")
            finish = selected_end
        if not begin < finish:
            raise StoryboardError("sentence row has no frames on the approved clock")
        row = {"shot_id": sid, "number": number, "kind": "speech", "scene_id": scene_id, "segment_id": scene_id,
               "start_word": start, "end_word": end, "quote": quote, "display_quote": display_quote,
               "start_frame": begin, "end_frame": finish,
               "picture": _text(raw.get("picture"), f"{sid}.picture"),
               "screen": _text(raw.get("screen"), f"{sid}.screen"), "audio": _text(raw.get("audio"), f"{sid}.audio"),
               "depth": _text(raw.get("depth"), f"{sid}.depth"), "transition": _transition(raw.get("transition"), f"{sid}.transition")}
        _keyword_fields(raw, row)
        if "overlay" in raw:
            row["overlay"] = _text(raw["overlay"], f"{sid}.overlay")
        if "dialogue_bubbles" in raw:
            row["dialogue_bubbles"] = raw["dialogue_bubbles"]
        rows.append(row); cursor = end
    if cursor != len(speech):
        raise StoryboardError("sentence rows must cover the complete approved speech")
    # ASR commas do not define semantic sentence boundaries. The host may
    # separate a complete thought at a word boundary, retaining exact text.
    # An already explicit hard stop may never be swallowed into a later row.
    for row in rows:
        stops = list(re.finditer(r'[。！？!?]+[”’」』）)\"]*', row["quote"]))
        if stops and (len(stops) > 1 or row["quote"][stops[0].end():].strip()):
            raise StoryboardError("a sentence row cannot contain an internal hard sentence stop")
    if set(used) != set(scenes):
        raise StoryboardError("every authored scene must be used")
    tail = payload.get("tail")
    if tail is not None:
        if not isinstance(tail, dict):
            raise StoryboardError("tail must be an object")
        begin = math.ceil(speech[-1]["end"] * FPS - 1e-8)
        if begin >= body_frames or begin <= rows[-1]["start_frame"]:
            raise StoryboardError("an explicit tail requires actual trailing silent frames")
        shot_id = _text(tail.get("shot_id", "tail"), "tail.shot_id")
        if shot_id in ids:
            raise StoryboardError("tail shot_id must be unique")
        number = len(rows) + 1 + bool(offset)
        rows[-1]["end_frame"] = begin
        if any(k["end_frame"] > begin for row in rows for k in row["rear_keywords"]):
            raise StoryboardError("rear keyword must end before the explicit silent tail")
        last = rows[-1]
        rows.append({"shot_id": shot_id, "number": number, "kind": "tail", "scene_id": last["scene_id"], "segment_id": last["segment_id"],
                     "start_frame": begin, "end_frame": body_frames, "quote": "", "picture": _text(tail.get("picture"), "tail.picture"),
                     "screen": _text(tail.get("screen"), "tail.screen"),
                     "audio": "无声", "depth": _text(tail.get("depth"), "tail.depth"),
                     "transition": _transition(tail.get("transition"), "tail.transition", last=True), "keywords": [], "rear_keywords": []})
    for index, (current, following) in enumerate(zip(rows, rows[1:])):
        if rows_in[index].get("transition") is None and current["scene_id"] == following["scene_id"]:
            current["transition"] = {"kind": "continuous", "anchor": "句界", "action": "同一场景继续", "frames": 0}
    rows[-1]["transition"] = _transition(rows[-1]["transition"], "final transition", last=True)
    _boundary_checks(rows)
    director = {"schema_version": 3, "segments": []}
    semantic = {"overlay": [], "broll": []}
    evidence_by_scene = {}
    beats = []
    from .semantic_visual_plan import OVERLAY_ACTION_FIELDS, component_use, validate_semantic_lists
    for scene_id in used:
        scene = scenes[scene_id]
        grouped = [row for row in rows if row["scene_id"] == scene_id]
        spoken = [row for row in grouped if row["kind"] == "speech"]
        visual = scene.get("visual_task") or "；".join(row["picture"] for row in spoken)
        description = _text(scene.get("semantic", visual), f"{scene_id}.semantic")
        segment = copy.deepcopy(scene.get("segment"))
        if segment is None and scene.get("mode") == "aroll":
            segment = _aroll(scene_id, description)
        if not isinstance(segment, dict):
            raise StoryboardError("visual scenes require their existing native segment descriptor")
        segment.update(segment_id=scene_id, start=grouped[0]["start_frame"] / FPS, end=grouped[-1]["end_frame"] / FPS)
        for key in ("visual_strategy", "visual_intent"):
            if isinstance(segment.get(key), dict):
                segment[key]["segment_id"] = scene_id
        strategy = segment.get("visual_strategy", {})
        set_full_frame_base_layout(strategy)
        components = strategy.get("components", [])
        refs = [{"segment_id": scene_id, "component_id": component["component_id"]} for component in components]
        uses = {component_use(segment, component) for component in components}
        if len(uses) > 1:
            raise StoryboardError("one physical scene must have a single B-roll or overlay use")
        decision = next(iter(uses), "aroll")
        if decision == "aroll" and strategy.get("composition", {}).get("family") != "no_broll":
            raise StoryboardError("component-free scenes must be full-frame A-roll")
        for row in grouped:
            presenter = strategy.get("composition", {}).get("presenter_mode")
            base = "AI 动效 B-roll" if any(c.get("kind") in {"ai_generated", "code_generated"} for c in components) else "素材 B-roll"
            row["type"] = {"aroll": "真人全屏", "overlay": "真人全屏＋贴片",
                           "broll": base + ("＋真人圆窗" if presenter == "bottom_window" else "")}[decision]
            row["decision"] = decision
            row["components"] = copy.deepcopy(refs)
            if "dialogue_bubbles" in row:
                row["dialogue_bubbles"] = _dialogue_fields(row["dialogue_bubbles"], row, grouped[-1]["end_frame"])
            if "overlay" in row and decision != "overlay":
                raise StoryboardError("an overlay description must reference a real transparent overlay")
            if row["rear_keywords"] and strategy.get("composition", {}).get("presenter_mode") != "full_frame":
                raise StoryboardError("rear keywords require a full-frame presenter window")
        if refs:
            if "visual_evidence" in scene:
                label = f"{scene_id}.visual_evidence"
                evidence = scene["visual_evidence"]
                if (not isinstance(evidence, dict) or not EVIDENCE_LABELS.keys() <= evidence.keys()
                        or evidence.keys() - EVIDENCE_LABELS.keys() - {"cue"}):
                    raise StoryboardError(f"{label} needs claim, hero, start_state, interaction, result and framing")
                evidence = {key: _text(value, f"{label}.{key}") for key, value in evidence.items()}
                evidence_text = "\n".join(f"【{name}】{evidence[key]}" for key, name in EVIDENCE_LABELS.items())
                if "cue" in evidence:
                    evidence_text += f"\n【短提示与停留】{evidence['cue']}"
                visual = f"{visual}\n{evidence_text}"
                evidence_by_scene[scene_id] = evidence_text
                grouped[0]["visual_evidence"] = evidence
            semantic_row = {"row_id": scene_id, "start_word": spoken[0]["start_word"], "end_word": spoken[-1]["end_word"],
                            "quote": "".join(row["quote"] for row in spoken), "semantic": description,
                            "visual_task": visual, "components": copy.deepcopy(refs)}
            if "visual_evidence" in grouped[0]:
                semantic_row["visual_evidence"] = grouped[0]["visual_evidence"]
            for field in ("overlay_action", "required_content"):
                if field in scene:
                    semantic_row[field] = copy.deepcopy(scene[field])
            timings = scene.get("timing", {})
            if not isinstance(timings, dict):
                raise StoryboardError("scene.timing must map component IDs to absolute body-frame timing")
            if set(timings) - {ref["component_id"] for ref in refs}:
                raise StoryboardError("scene timing references an unknown component")
            actions = scene.get("scene_actions", {})
            if not isinstance(actions, dict) or set(actions) - {ref["component_id"] for ref in refs}:
                raise StoryboardError("scene_actions must reference physical scene components")
            for action in actions.values():
                if (decision != "broll" or not isinstance(action, dict) or set(action) != set(OVERLAY_ACTION_FIELDS)
                        or any(not isinstance(value, str) or not value.strip() for value in action.values())):
                    raise StoryboardError("B-roll scene_actions need subject, initial_state, movement and result")
            for ref in semantic_row["components"]:
                if ref["component_id"] in timings:
                    ref["timing"] = copy.deepcopy(timings[ref["component_id"]])
                if ref["component_id"] in actions:
                    ref["scene_action"] = copy.deepcopy(actions[ref["component_id"]])
            semantic[decision].append(semantic_row)
        for row in spoken:
            beat = {"start_word": row["start_word"], "end_word": row["end_word"], "quote": row["quote"],
                    "decision": decision, "visual": row["picture"], "components": copy.deepcopy(refs)}
            if refs and len(spoken) > 1:
                beat["merge_reason"] = "相邻逐句共用同一连续原生场景，只渲染一次"
            elif len(refs) > 1:
                beat["merge_reason"] = "同一原生场景内的配合组件"
            if not refs:
                beat["reason"] = row["picture"]
            beats.append(beat)
        director["segments"].append(segment)
    treatment = {**production, "semantic_lists": semantic, "beat_sheet": beats}
    if "skill_selection" in treatment:
        set_director_beat_fields(treatment["skill_selection"], director)
    validate_semantic_lists(treatment, director, speech)
    from .visual_confirmation import _validate_beat_sheet
    _validate_beat_sheet(treatment, director, speech)
    targets = {(s["segment_id"], c["component_id"]) for s in director["segments"] for c in s["visual_strategy"]["components"]}
    steps = treatment.get("generation_plan", {}).get("steps", [])
    seen_steps = set()
    for step in steps:
        if not isinstance(step, dict) or not isinstance(step.get("id"), str) or not step["id"] or step["id"] in seen_steps:
            raise StoryboardError("generation steps require distinct stable IDs")
        if (step.get("segment_id"), step.get("component_id")) not in targets:
            raise StoryboardError("generation step must reference a compiled physical scene/component")
        if any(dep not in seen_steps for dep in step.get("depends_on", [])):
            raise StoryboardError("generation dependencies must reference earlier steps")
        seen_steps.add(step["id"])
        evidence_text = evidence_by_scene.get(step["segment_id"])
        arguments = step.get("arguments")
        if (step["id"] not in reused_generation_steps and evidence_text and isinstance(arguments, dict)
                and isinstance(arguments.get("prompt"), str) and arguments["prompt"].strip()):
            # The model receives the same scene direction approved in the storyboard.
            arguments["prompt"] += (
                "\n\n按本次素材任务指定的阶段与画幅制作，采用下列场景依据。"
                "动作表和近景沿用同一人物、道具与识别标记。短提示供排版留位；只有任务明确要求时才画字。\n"
                + evidence_text
            )
    style = payload.get("keyword_style", "plain")
    if style not in {"plain", "felt"}:
        raise StoryboardError("keyword_style must be plain or felt")
    for row in rows:
        row.update(final_start_frame=row["start_frame"] + offset, final_end_frame=row["end_frame"] + offset)
    plan = {"schema_version": 1, "shot_numbering": SHOT_NUMBERING,
            "fps": FPS, "body_frames": body_frames, "duration_frames": offset + body_frames,
            "opening": opening, "rows": rows, "keyword_style": style}
    if reused_generation_steps:
        plan["reused_generation_steps"] = sorted(reused_generation_steps)
    dialogue = sorted((cue for row in rows for cue in row.get("dialogue_bubbles", [])),
                      key=lambda cue: cue["start_frame"])
    if any(a["end_frame"] > b["start_frame"] for a, b in zip(dialogue, dialogue[1:])):
        raise StoryboardError("dialogue cues must take turns on the same screen")
    tracks = _overlay_tracks(payload.get("overlay_tracks", []), rows, body_frames)
    if tracks:
        plan["overlay_tracks"] = tracks
    from .storyboard_transitions import transition_windows
    transition_windows(plan)
    return Storyboard(director=director, treatment=treatment, plan=plan)


def _cell(value):
    return str(value).replace("|", "／").replace("\n", "<br>")


def _time(start, end):
    def stamp(frame):
        minutes, rest = divmod(round(frame * 100 / FPS), 6000)
        return f"{minutes}:{rest / 100:05.2f}"
    return f"{stamp(start)}–{stamp(end)}"


def _shot_label(row):
    return f"{row['number']:02d}" if "number" in row else row["shot_id"]


def markdown(plan, numbered_component_rows, generation_steps, cost_note):
    """Render eight columns using actual physical routes and generation IDs."""
    components = {}
    for component in numbered_component_rows:
        key = (component["segment_id"], component["component_id"])
        if key in components:
            raise StoryboardError("numbered components contain a duplicate physical ID")
        components[key] = component
    lines = ["| 镜号 | 成片起止时间 | 口播原话 | 口播关键词 | 分镜类型／画面与动作 | 屏显与口播节奏 | 接下一镜 | 制作备注 |",
             "|---|---|---|---|---|---|---|---|"]
    offset = plan["opening"]["duration_frames"]
    visible = ([plan["opening"]] if offset else []) + plan["rows"]
    seen, counted_steps = set(), set(plan.get("reused_generation_steps", []))
    scene_shots = {}
    independent = {track["id"]: track for track in plan.get("overlay_tracks", [])}
    shot_labels = {row["shot_id"]: _shot_label(row) for row in plan["rows"]}
    for row in plan["rows"]:
        if row["kind"] == "speech":
            scene_shots.setdefault(row["scene_id"], []).append(_shot_label(row))
    for row in visible:
        final_start = row.get("final_start_frame", row["start_frame"])
        final_end = row.get("final_end_frame", row["end_frame"])
        route = []
        for ref in row.get("components", []):
            key = (ref["segment_id"], ref["component_id"])
            if key not in components:
                raise StoryboardError("storyboard component has no actual numbered route")
            component = components[key]
            if key in seen:
                route.append(f"延续 {scene_shots[row['scene_id']][0]} 镜，共用同一份素材")
                continue
            seen.add(key)
            shots = scene_shots[row["scene_id"]]
            coverage = f"覆盖 {shots[0]}–{shots[-1]} 镜" if len(shots) > 1 else ""
            parts = [coverage, component.get("source") or "", component.get("channel") or "",
                     component.get("template") or "", component.get("generation_channel") or ""]
            own = [step for step in generation_steps if (step.get("segment_id"), step.get("component_id")) == key
                   and step["id"] not in counted_steps]
            counts = {}
            for step in own:
                counted_steps.add(step["id"])
                purpose = step.get("purpose", "other")
                counts[purpose] = counts.get(purpose, 0) + 1
            parts.extend(f"新增{ {'image': '图片', 'video': '视频'}.get(purpose, purpose) }{count}次" for purpose, count in counts.items())
            if own:
                parts.append("步骤 " + "、".join(step["id"] for step in own))
            route.append("；".join(str(part) for part in parts if part))
        if not route:
            opening_mode = {"local": "本地剪纸", "video": "外部视频", "static": "静态封面"}
            route = [opening_mode[row["mode"]] if row["kind"] == "opening" else "原口播素材"]
            if row["kind"] == "opening" and "production_note" in row:
                route.append(row["production_note"])
        sticker_notes = []
        for identifier in row.get("overlay_track_ids", []):
            track = independent[identifier]
            if row["shot_id"] == track["shot_ids"][0]:
                coverage = [shot_labels[shot_id] for shot_id in track["shot_ids"]]
                clock = _time(track["start_frame"] + plan["opening"]["duration_frames"],
                              track["end_frame"] + plan["opening"]["duration_frames"])
                route.append(f"贴片 {identifier}｜{track['channel']}／{track['template']}｜"
                             f"{clock}｜覆盖 {'、'.join(coverage)} 镜，同一份原生素材")
                sticker_notes.append(f"贴片 {identifier} 入场：{track['picture']}")
            else:
                sticker_notes.append(f"贴片 {identifier} 继续")
            if row["shot_id"] == track["shot_ids"][-1]:
                sticker_notes.append(f"贴片 {identifier} 按时退场")
        transition = row["transition"]
        transition_text = "；".join(v for v in (
            TRANSITION_LABELS[transition["kind"]], transition["anchor"], transition["action"],
            f"{transition['frames']} 帧" if transition["frames"] else "",
            REVEAL_DIRECTIONS.get(transition.get("direction"), ""),
        ) if v)
        for identifier in row.get("overlay_track_ids", []):
            if row["end_frame"] < independent[identifier]["end_frame"]:
                transition_text += f"；贴片 {identifier} 继续"
        highlights = [f"后景：{word.get('display', word['text'])}（原话：{word['text']}；{word['start_frame']}–{word['end_frame']}正文帧）" for word in row["rear_keywords"]]
        dialogue = [
            f"气泡「{cue['text']}」 {_time(cue['start_frame'] + offset, cue['end_frame'] + offset)}"
            for cue in row.get("dialogue_bubbles", [])
        ]
        picture_type = row["type"] if row["kind"] == "speech" else ("无声片头" if row["kind"] == "opening" else "无声尾段")
        evidence = row.get("visual_evidence")
        action = ""
        if evidence:
            action = (f"<br>看{evidence['hero']}。{evidence['start_state']} → {evidence['interaction']} → {evidence['result']}"
                      f"<br>构图｜{evidence['framing']}")
            if "cue" in evidence:
                highlights.append("短提示与停留｜" + evidence["cue"])
        values = (_shot_label(row), _time(final_start, final_end), row.get("display_quote") or row.get("quote") or "无口播",
                  "、".join(row["keywords"]) or "—", picture_type + "：" + row["picture"] +
                  ("<br>贴片：" + row["overlay"] if row.get("overlay") else "") +
                  action + "".join("<br>" + note for note in sticker_notes) + "<br>空间与景深：" + row["depth"],
                  "<br>".join([row["screen"], row["audio"], *highlights, *dialogue]), transition_text, "<br>".join(route))
        lines.append("| " + " | ".join(_cell(value) for value in values) + " |")
    reused = set(plan.get("reused_generation_steps", []))
    images = sum(step["purpose"] == "image" and step["id"] not in reused for step in generation_steps)
    videos = sum(step["purpose"] == "video" and step["id"] not in reused for step in generation_steps)
    lines += ["", f"正文新增生成计划：图片 {images} 次，视频 {videos} 次。",
              "生成费用说明：" + _text(cost_note, "cost_note"), ""]
    return "\n".join(lines)
