"""Command-line interface for the HD talking-head workflow."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .edit_timeline import EditTimelineError, generate_corrected_cleanup_proposal
from .state import (
    WorkflowError,
    block,
    current_stage,
    load_job,
    revise,
)


class _ArgumentParseError(Exception):
    pass


class _SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise _ArgumentParseError()


def _non_negative_int(value: str) -> int:
    try:
        result = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a non-negative integer") from exc
    if result < 0:
        raise argparse.ArgumentTypeError("must be a non-negative integer")
    return result


def _current_stage(job: Any) -> str | None:
    return current_stage(job)


def _summary(job: Any) -> dict[str, Any]:
    from .delivery_approval import current_delivery_status

    return {
        "version": job.version,
        "job_id": job.job_id,
        "revision": job.revision,
        "current_stage": _current_stage(job),
        "stages": {
            stage_id: {
                "status": stage["status"],
                "ai_attempts": stage["ai_attempts"],
                "artifact_count": len(stage["artifacts"]),
            }
            for stage_id, stage in job.stages.items()
        },
        **current_delivery_status(job),
    }


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def _status(args: argparse.Namespace) -> dict[str, Any]:
    return _summary(load_job(Path(args.job)))


def _review_cover(args: argparse.Namespace) -> dict[str, Any]:
    from .cover import CoverError, review_cover
    try:
        return review_cover(load_job(Path(args.job)))
    except CoverError as exc:
        raise WorkflowError("cover review is unavailable") from exc


def _review_subtitles(args: argparse.Namespace) -> dict[str, Any]:
    from .subtitles_v2 import SubtitlesV2Error, review_subtitles
    try:
        return review_subtitles(load_job(Path(args.job)))
    except SubtitlesV2Error as exc:
        raise WorkflowError("subtitle review is unavailable") from exc


def _search_reference(args: argparse.Namespace) -> dict[str, Any]:
    from . import reference_transcripts

    try:
        tracks = reference_transcripts.read_track_selection(Path(args.tracks))
        if getattr(args, "job", None):
            report = reference_transcripts.read_reference_transcript(
                Path(args.job), args.material_id, tracks=tracks, language=args.language)
        else:
            report = reference_transcripts.read_material_captions(
                Path(args.workspace), args.material_id, tracks=tracks, language=args.language)
        return {**report, "matches": reference_transcripts.search_cues(
            report["cues"], args.query, precision=report["precision"])}
    except (OSError, ValueError, RuntimeError) as exc:
        raise WorkflowError("reference transcript lookup is unavailable") from exc


def _cache_reference(args: argparse.Namespace) -> dict[str, Any]:
    from . import reference_transcripts

    try:
        tracks = reference_transcripts.read_track_selection(Path(args.tracks))
        return reference_transcripts.cache_reference_transcript(
            Path(args.job), args.material_id, tracks=tracks, language=args.language)
    except (OSError, ValueError, RuntimeError) as exc:
        raise WorkflowError("reference transcript cache is unavailable") from exc


def _revise(args: argparse.Namespace) -> dict[str, Any]:
    job = load_job(Path(args.job))
    scope = tuple(args.artifact_scope)
    if args.shot:
        from . import storyboard, visual_confirmation

        if scope:
            raise WorkflowError("use either storyboard shot numbers or artifact scope")
        plan = visual_confirmation.load_approved_storyboard(job)
        if plan is None:
            raise WorkflowError("the current Job has no approved storyboard")
        rows = ([plan["opening"]] if plan["opening"]["duration_frames"] else []) + plan["rows"]
        shots = {row["shot_id"]: row for row in rows}
        scenes = []
        for key in args.shot:
            if plan.get("shot_numbering") == storyboard.SHOT_NUMBERING and key.isdecimal():
                row = next((r for r in rows if r.get("number") == int(key)), None)
            else:
                row = shots.get(key)
                if row is None and key.isdecimal():
                    row = next((r for r in rows if r.get("number") == int(key)), None)
            if row is None:
                raise WorkflowError(f"unknown storyboard shot {key}")
            if row.get("segment_id") is not None:
                scenes.append(row["segment_id"])
            elif args.stage in {"visual_direction", "visual_assets"}:
                raise WorkflowError(f"shot {key} has no body scene; revise its opening or preview stage")
        scope = tuple(dict.fromkeys(scenes))
    revise(job, args.stage, args.reason, artifact_scope=scope)
    return _summary(job)


def _block(args: argparse.Namespace) -> dict[str, Any]:
    job = load_job(Path(args.job))
    block(job, args.stage, args.reason, args.ai_attempts)
    return _summary(job)


def _apply_cleanup_corrections(args: argparse.Namespace) -> dict[str, Any]:
    job = load_job(Path(args.job))
    generate_corrected_cleanup_proposal(job, Path(args.corrections))
    return _summary(job)


def _parser() -> argparse.ArgumentParser:
    parser = _SafeArgumentParser(prog="run.py job")
    commands = parser.add_subparsers(dest="command", required=True)

    reference = commands.add_parser("search-reference")
    reference_scope = reference.add_mutually_exclusive_group(required=True)
    reference_scope.add_argument("--workspace")
    reference_scope.add_argument("--job")
    reference.add_argument("--material-id", required=True)
    reference.add_argument("--tracks", required=True)
    reference.add_argument("--language", required=True)
    reference.add_argument("--query", required=True)
    reference.set_defaults(handler=_search_reference)

    cache_reference = commands.add_parser("cache-reference")
    cache_reference.add_argument("--job", required=True)
    cache_reference.add_argument("--material-id", required=True)
    cache_reference.add_argument("--tracks", required=True)
    cache_reference.add_argument("--language", required=True)
    cache_reference.set_defaults(handler=_cache_reference)

    corrections = commands.add_parser("apply-cleanup-corrections")
    corrections.add_argument("--job", required=True)
    corrections.add_argument("--corrections", required=True)
    corrections.set_defaults(handler=_apply_cleanup_corrections)

    review = commands.add_parser("review-subtitles")
    review.add_argument("--job", required=True)
    review.set_defaults(handler=_review_subtitles)

    cover_review = commands.add_parser("review-cover")
    cover_review.add_argument("--job", required=True)
    cover_review.set_defaults(handler=_review_cover)

    for name, handler in (("status", _status), ("revise", _revise), ("block", _block)):
        command = commands.add_parser(name)
        command.add_argument("--job", required=True)
        if name != "status":
            command.add_argument("--stage", required=True)
        if name in {"revise", "block"}:
            command.add_argument("--reason", required=True)
        if name == "block":
            command.add_argument("--ai-attempts", required=True, type=_non_negative_int)
        if name == "revise":
            command.add_argument("--artifact-scope", action="append", default=[])
            command.add_argument("--shot", action="append", default=[], help="Approved storyboard shot number")
        command.set_defaults(handler=handler)
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except _ArgumentParseError:
        print("错误: 无效的工作流请求", file=sys.stderr)
        return 2
    try:
        _emit(args.handler(args))
    except (WorkflowError, EditTimelineError, OSError, ValueError, TypeError):
        print("错误: 无效的工作流请求", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
