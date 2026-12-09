from __future__ import annotations

from array import array
import copy
import json
import math
import os
import random
import stat
import tempfile
import subprocess
import unittest
import wave
from pathlib import Path
from unittest import mock

from edit.hd.tools import (
    content_analysis, contract_artifacts, edit_timeline, speech_edit_v2, state,
)


class FormalSpeechCleanupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name).resolve()
        video = self.root / "source.mp4"
        script = self.root / "script.md"
        video.write_bytes(b"video")
        script.write_text("你好AI", encoding="utf-8")
        self.job = state.create_job(
            self.root, video, script, profile="full-v2"
        )
        inspect = self.job.job_dir / "01-inspect" / "report.json"
        contract_artifacts.write_json_artifact(
            inspect,
            {
                "version": 1,
                "streams": {"video": 1, "audio": 1},
                "video": {"duration": 2.0},
                "audio": {"duration": 2.0},
            },
        )
        state.mark_ready(self.job, "inspect", (inspect,))
        state.complete(self.job, "inspect")
        content_analysis.prepare_content_analysis(self.job, {
            "thesis": "你好AI",
            "hook": "你好AI",
            "sections": [{"id": "section-1", "title": "你好AI", "source_span": [0, 4]}],
            "items": [{
                "id": "item-1", "source_text": "你好AI", "source_span": [0, 4],
                "priority": "high", "keywords": ["AI"], "semantic_type": "thesis",
                "evidence_status": "supported", "broll_priority": "high",
            }],
            "claims": [],
        })
        state.complete(self.job, "content_analysis")
        for stage_id, relative in (
            ("cover_direction", "03-cover-direction/cover-direction.json"),
            ("cover", "04-cover/cover-report.json"),
        ):
            path = self.job.job_dir / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}\n", encoding="utf-8")
            state.mark_ready(self.job, stage_id, (path,))
            state.complete(self.job, stage_id)
        speech = self.job.job_dir / "05-speech-cleanup"
        speech.mkdir()
        with wave.open(str(speech / "speech-16k.wav"), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(16000)
            audio.writeframes(array("h", (
                int(6000 * math.sin(2 * math.pi * 220 * index / 16000))
                if index < 16000 else 0
                for index in range(32000)
            )).tobytes())
        (speech / "scribe.json").write_text("{}\n", encoding="utf-8")
        words = [
            {
                "text": value,
                "start": round(index * 0.3 + 0.1, 2),
                "end": round(index * 0.3 + 0.3, 2),
            }
            for index, value in enumerate(("你", "好", "AI"))
        ]
        contract_artifacts.write_json_artifact(
            speech / "report.json",
            {
                "version": 1,
                "runtime": {"engine": "video-use/elevenlabs-scribe"},
                "script": {"sha256": self.job.inputs["script"]["sha256"], "bytes": 8, "coverage": 1.0},
                "transcript": {"word_count": 3, "first": 0.1, "last": 0.9, "words": words},
            },
        )
        state.mark_ready(
            self.job,
            "speech_cleanup",
            tuple(speech / name for name in ("speech-16k.wav", "scribe.json", "report.json")),
        )
        self.plan = {
            "version": 1,
            "segments": [{
                "action": "keep",
                "word_start": 0,
                "word_end": 3,
                "source_start": 0.1,
                "source_end": 0.9,
                "original_sentence": "你好AI",
                "cleaned_sentence": "你好AI",
                "reason": "保留原句",
                "breathing_padding": {"before": 0.0, "after": 0.0},
            }],
        }

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _publication_stage(
        self,
        token: str,
        names: tuple[str, ...],
        marker: bytes,
    ) -> Path:
        stage = self.job.job_dir / f".05-speech-cleanup.stage-{token:0<32}"
        stage.mkdir()
        for name in names:
            (stage / name).write_bytes(marker + name.encode("utf-8"))
        return stage

    def test_cleanup_extends_same_stage_to_one_seven_file_review(self) -> None:
        path = speech_edit_v2.prepare_cleanup_proposal(self.job, self.plan)

        self.assertEqual(path.parent.name, "05-speech-cleanup")
        self.assertEqual(
            {item.name for item in path.parent.iterdir()},
            {
                "speech-16k.wav", "scribe.json", "report.json",
                "word-transcript.json", "diff-summary.json",
                "cleanup-proposal.json", "estimated-duration.json",
                "material-usage.json",
            },
        )
        self.assertEqual(
            self.job.stages["speech_cleanup"]["status"], "ready"
        )
        self.assertIn(
            "05-speech-cleanup/material-usage.json",
            {
                item["path"]
                for item in self.job.stages["speech_cleanup"]["artifacts"]
            },
        )

    def test_edit_structure_publication_binds_material_usage_receipt(self) -> None:
        speech_edit_v2.prepare_cleanup_proposal(self.job, self.plan)
        state.complete(self.job, "speech_cleanup")
        target = self.job.job_dir / "06-edit-structure"
        stage = self.job.job_dir / f".06-edit-structure.stage-{'b' * 32}"
        stage.mkdir()
        names = ("edit-plan.json", "edited-aroll.mp4", "timeline-map.json")
        for name in names:
            (stage / name).write_bytes(name.encode("utf-8"))

        speech_edit_v2._publish(
            self.job, stage, target, names, stage_id="edit_structure"
        )

        self.assertTrue((target / "material-usage.json").is_file())
        self.assertIn(
            "06-edit-structure/material-usage.json",
            {
                item["path"]
                for item in self.job.stages["edit_structure"]["artifacts"]
            },
        )

    def test_cleanup_risk_report_is_published_and_refreshed_without_approval(self) -> None:
        path = speech_edit_v2.prepare_cleanup_proposal(self.job, self.plan)
        summary = path.parent / "diff-summary.json"
        first_hash = contract_artifacts.sha256_file(summary)
        payload = contract_artifacts.read_json_artifact(summary)
        self.assertIn("risk_assessment", payload)
        self.assertEqual(payload["risk_assessment"]["candidates"], [])
        state.complete(self.job, "speech_cleanup")
        state.revise(self.job, "speech_cleanup", "核听发现局部口误")
        revised = {**self.plan, "version": 2, "reviewed_cut_ranges": [{
            "source_start": 0.32, "source_end": 0.44,
            "reason": "人工核听词内重复", "evidence": "当前源音频试听",
        }]}
        speech_edit_v2.prepare_cleanup_proposal(self.job, revised)
        payload = contract_artifacts.read_json_artifact(summary)
        self.assertNotEqual(contract_artifacts.sha256_file(summary), first_hash)
        self.assertEqual(payload["risk_assessment"]["counts"]["review"], 1)
        current = state.load_job(self.job.job_dir)
        self.assertEqual(current.stages["speech_cleanup"]["status"], "ready")
        self.assertEqual(current.stages["edit_structure"]["status"], "pending")
        record = next(item for item in current.stages["speech_cleanup"]["artifacts"]
                      if item["path"].endswith("/diff-summary.json"))
        self.assertEqual(record["sha256"], contract_artifacts.sha256_file(summary))

    def test_cleanup_summary_consumes_approved_content_terms(self) -> None:
        path = speech_edit_v2.prepare_cleanup_proposal(self.job, self.plan)
        payload = contract_artifacts.read_json_artifact(path.parent / "diff-summary.json")
        approved = content_analysis.load_approved_content_analysis(self.job)

        terminology = payload["terminology_review"]
        self.assertEqual(terminology["content_analysis_sha256"], approved["analysis_sha256"])
        self.assertEqual(terminology["approved_terms"], ["AI"])
        self.assertFalse(terminology["report"]["automatic_replacement"])

    def test_cleanup_proposal_can_be_rebuilt_after_review_revision(self) -> None:
        speech_edit_v2.prepare_cleanup_proposal(self.job, self.plan)
        state.complete(self.job, "speech_cleanup")
        state.revise(self.job, "speech_cleanup", "补充清理重字")
        revised = {
            **self.plan,
            "version": 2,
            "reviewed_cut_ranges": [{
                "source_start": 0.32,
                "source_end": 0.44,
                "reason": "人工核听确认词内口吃",
                "evidence": "whisper-dtw+人工复核",
            }],
        }

        path = speech_edit_v2.prepare_cleanup_proposal(self.job, revised)

        self.assertTrue(path.is_file())
        self.assertEqual(
            self.job.stages["speech_cleanup"]["status"], "ready"
        )
        self.assertEqual(self.job.stages["edit_structure"]["status"], "pending")

    def test_cleanup_revision_retains_corrected_transcript_and_history(self) -> None:
        speech_edit_v2.prepare_cleanup_proposal(self.job, self.plan)
        state.complete(self.job, "speech_cleanup")
        transcript = self.job.job_dir / "05-speech-cleanup/word-transcript.json"
        manifest = self.root / "corrections.json"
        manifest.write_text(json.dumps({
            "version": 1,
            "source": {
                "path": "05-speech-cleanup/word-transcript.json",
                "sha256": contract_artifacts.sha256_file(transcript),
                "bytes": transcript.stat().st_size,
            },
            "corrections": [{
                "word_start": 0, "word_end": 1,
                "expected_words": [{"text": "你", "start": 0.1, "end": 0.3}],
                "replacement_texts": ["您"], "reason": "人工核听",
            }],
        }, ensure_ascii=False), encoding="utf-8")
        state.revise(self.job, "speech_cleanup", "修正口误")
        edit_timeline.generate_corrected_cleanup_proposal(self.job, manifest)
        state.complete(self.job, "speech_cleanup")
        state.revise(self.job, "speech_cleanup", "重新调整节奏")

        revised_plan = copy.deepcopy(self.plan)
        revised_plan["segments"][0]["original_sentence"] = "您好AI"
        revised_plan["segments"][0]["cleaned_sentence"] = "您好AI"
        speech_edit_v2.prepare_cleanup_proposal(self.job, revised_plan)
        corrected = contract_artifacts.read_json_artifact(transcript)
        summary = contract_artifacts.read_json_artifact(
            self.job.job_dir / "05-speech-cleanup/diff-summary.json"
        )
        self.assertEqual(corrected["words"][0]["text"], "您")
        self.assertEqual(corrected["words"][0]["start"], 0.1)
        self.assertEqual(corrected["words"][0]["end"], 0.3)
        self.assertEqual(len(summary["transcript_corrections"]["runs"]), 1)
        self.assertEqual(summary["terminology_review"]["report"]["history_run_count"], 1)
        self.assertEqual(
            summary["transcript_corrections"]["runs"][0]["changes"][0]["after"],
            ["您"],
        )

    def test_publish_mark_ready_failure_restores_generation_and_retry_succeeds(
        self,
    ) -> None:
        names = ("speech-16k.wav", "scribe.json", "report.json")
        target = self.job.job_dir / "05-speech-cleanup"
        previous = {name: (target / name).read_bytes() for name in names}
        state.revise(self.job, "speech_cleanup", "重新生成口播整理")
        first = self._publication_stage("1", names, b"new-")

        with mock.patch.object(
            speech_edit_v2.state,
            "mark_ready",
            side_effect=RuntimeError("injected ready failure"),
        ), self.assertRaises(RuntimeError):
            speech_edit_v2._publish(
                self.job, first, target, names, stage_id="speech_cleanup"
            )

        self.assertEqual(
            {name: (target / name).read_bytes() for name in names}, previous
        )
        self.assertEqual(
            state.load_job(self.job.job_dir).stages["speech_cleanup"]["status"],
            "needs_revision",
        )
        self.assertFalse(
            (self.job.job_dir / ".05-speech-cleanup.generation.marker").exists()
        )

        retry = self._publication_stage("2", names, b"new-")
        published = speech_edit_v2._publish(
            self.job, retry, target, names, stage_id="speech_cleanup"
        )

        self.assertEqual(published, target)
        self.assertEqual(
            self.job.stages["speech_cleanup"]["status"], "ready"
        )

    def test_publish_deduplicates_two_independent_job_snapshots(self) -> None:
        names = ("speech-16k.wav", "scribe.json", "report.json")
        target = self.job.job_dir / "05-speech-cleanup"
        state.revise(self.job, "speech_cleanup", "重新生成口播整理")
        first_job = state.load_job(self.job.job_dir)
        second_job = state.load_job(self.job.job_dir)
        first = self._publication_stage("3", names, b"same-")
        second = self._publication_stage("4", names, b"same-")

        speech_edit_v2._publish(
            first_job, first, target, names, stage_id="speech_cleanup"
        )
        published = speech_edit_v2._publish(
            second_job, second, target, names, stage_id="speech_cleanup"
        )

        self.assertEqual(published, target)
        self.assertFalse(second.exists())
        self.assertEqual(second_job.revision, first_job.revision)
        self.assertEqual(
            second_job.stages["speech_cleanup"]["status"], "ready"
        )

    def test_publish_interruption_is_recovered_by_the_next_retry(self) -> None:
        names = ("speech-16k.wav", "scribe.json", "report.json")
        target = self.job.job_dir / "05-speech-cleanup"
        state.revise(self.job, "speech_cleanup", "重新生成口播整理")
        interrupted = self._publication_stage("5", names, b"retry-")

        def stop_after_journal(name: str) -> None:
            if name == "marker_durable":
                raise KeyboardInterrupt

        with mock.patch.object(
            speech_edit_v2.edit_timeline,
            "_crash_checkpoint",
            side_effect=stop_after_journal,
        ), self.assertRaises(KeyboardInterrupt):
            speech_edit_v2._publish(
                self.job,
                interrupted,
                target,
                names,
                stage_id="speech_cleanup",
            )

        self.assertTrue(
            (self.job.job_dir / ".05-speech-cleanup.generation.marker").is_file()
        )
        self.assertTrue(
            speech_edit_v2._publication_owns_stage(
                self.job, target, interrupted
            )
        )
        retry_job = state.load_job(self.job.job_dir)
        retry = self._publication_stage("6", names, b"retry-")

        speech_edit_v2._publish(
            retry_job, retry, target, names, stage_id="speech_cleanup"
        )

        self.assertEqual(
            retry_job.stages["speech_cleanup"]["status"], "ready"
        )
        self.assertFalse(
            (self.job.job_dir / ".05-speech-cleanup.generation.marker").exists()
        )

    def test_publish_fsyncs_every_stage_file_and_directory_before_journal_and_state(
        self,
    ) -> None:
        names = ("speech-16k.wav", "scribe.json", "report.json")
        target = self.job.job_dir / "05-speech-cleanup"
        state.revise(self.job, "speech_cleanup", "重新生成口播整理")
        stage = self._publication_stage("7", names, b"ordered-")
        file_identities = {
            (status.st_dev, status.st_ino): name
            for name in names
            for status in ((stage / name).stat(),)
        }
        directory_status = stage.stat()
        directory_identity = (directory_status.st_dev, directory_status.st_ino)
        events: list[str] = []
        real_fsync = os.fsync
        real_marker = speech_edit_v2.edit_timeline._write_generation_marker
        real_ready = speech_edit_v2.state.mark_ready

        def record_fsync(descriptor: int) -> None:
            status = os.fstat(descriptor)
            identity = (status.st_dev, status.st_ino)
            if identity in file_identities:
                self.assertTrue(stat.S_ISREG(status.st_mode))
                events.append(f"file:{file_identities[identity]}")
            elif identity == directory_identity:
                self.assertTrue(stat.S_ISDIR(status.st_mode))
                events.append("stage-directory")
            real_fsync(descriptor)

        def record_marker(*args, **kwargs):
            events.append("journal")
            return real_marker(*args, **kwargs)

        def record_ready(*args, **kwargs):
            events.append("workflow")
            return real_ready(*args, **kwargs)

        with mock.patch.object(
            speech_edit_v2.os, "fsync", side_effect=record_fsync,
        ), mock.patch.object(
            speech_edit_v2.edit_timeline,
            "_write_generation_marker",
            side_effect=record_marker,
        ), mock.patch.object(
            speech_edit_v2.state,
            "mark_ready",
            side_effect=record_ready,
        ):
            speech_edit_v2._publish(
                self.job, stage, target, names, stage_id="speech_cleanup"
            )

        self.assertEqual(
            events,
            [
                "stage-directory",
                *(f"file:{name}" for name in sorted(names)),
                "stage-directory",
                "journal",
                "workflow",
            ],
        )

    def test_stage_file_fsync_failure_keeps_old_generation_and_retry_succeeds(
        self,
    ) -> None:
        names = ("speech-16k.wav", "scribe.json", "report.json")
        target = self.job.job_dir / "05-speech-cleanup"
        previous = {name: (target / name).read_bytes() for name in names}
        state.revise(self.job, "speech_cleanup", "重新生成口播整理")
        workflow_before = copy.deepcopy(
            state.load_job(self.job.job_dir).stages["speech_cleanup"]
        )
        stage = self._publication_stage("8", names, b"durable-")
        stage_identities = {
            (status.st_dev, status.st_ino)
            for name in names
            for status in ((stage / name).stat(),)
        }
        real_fsync = os.fsync
        stage_file_calls = 0

        def fail_second_stage_file(descriptor: int) -> None:
            nonlocal stage_file_calls
            status = os.fstat(descriptor)
            if (status.st_dev, status.st_ino) in stage_identities:
                stage_file_calls += 1
                if stage_file_calls == 2:
                    raise OSError("injected stage fsync failure")
            real_fsync(descriptor)

        with mock.patch.object(
            speech_edit_v2.os,
            "fsync",
            side_effect=fail_second_stage_file,
        ), self.assertRaises(speech_edit_v2.SpeechEditV2Error):
            speech_edit_v2._publish(
                self.job, stage, target, names, stage_id="speech_cleanup"
            )

        self.assertEqual(stage_file_calls, 2)
        self.assertEqual(
            {name: (target / name).read_bytes() for name in names}, previous
        )
        self.assertEqual(
            state.load_job(self.job.job_dir).stages["speech_cleanup"],
            workflow_before,
        )
        self.assertFalse(
            (self.job.job_dir / ".05-speech-cleanup.generation.marker").exists()
        )
        self.assertTrue(stage.is_dir())

        published = speech_edit_v2._publish(
            self.job, stage, target, names, stage_id="speech_cleanup"
        )

        self.assertEqual(published, target)
        self.assertEqual(
            self.job.stages["speech_cleanup"]["status"], "ready"
        )

    def test_stage_sync_rejects_unexpected_and_nonregular_entries(self) -> None:
        names = ("speech-16k.wav", "scribe.json", "report.json")
        target = self.job.job_dir / "05-speech-cleanup"
        previous = {name: (target / name).read_bytes() for name in names}
        state.revise(self.job, "speech_cleanup", "重新生成口播整理")
        workflow_before = copy.deepcopy(
            state.load_job(self.job.job_dir).stages["speech_cleanup"]
        )
        unexpected = self._publication_stage("9", names, b"unexpected-")
        (unexpected / "extra.json").write_text("{}\n", encoding="utf-8")
        nonregular = self._publication_stage("a", names, b"nonregular-")
        (nonregular / "report.json").unlink()
        (nonregular / "report.json").mkdir()

        for stage in (unexpected, nonregular):
            with self.subTest(stage=stage.name), self.assertRaises(
                speech_edit_v2.SpeechEditV2Error
            ):
                speech_edit_v2._publish(
                    self.job, stage, target, names, stage_id="speech_cleanup"
                )

        self.assertEqual(
            {name: (target / name).read_bytes() for name in names}, previous
        )
        self.assertEqual(
            state.load_job(self.job.job_dir).stages["speech_cleanup"],
            workflow_before,
        )
        self.assertFalse(
            (self.job.job_dir / ".05-speech-cleanup.generation.marker").exists()
        )

    def test_cleanup_rejects_reviewed_cut_that_only_targets_silence(self) -> None:
        silent_cut = {
            **self.plan,
            "version": 2,
            "reviewed_cut_ranges": [{
                "source_start": 1.20,
                "source_end": 1.30,
                "reason": "词内口吃",
                "evidence": "人工复核",
            }],
        }

        with self.assertRaisesRegex(
            speech_edit_v2.SpeechEditV2Error,
            "does not overlap audible speech",
        ):
            speech_edit_v2.prepare_cleanup_proposal(self.job, silent_cut)

    def test_video_use_renderer_requires_a_bound_preflight_dependency(self) -> None:
        repository = self.root / "video-use"
        renderer = repository / "helpers" / "render.py"
        renderer.parent.mkdir(parents=True)
        renderer.write_text("print('fixture')\n", encoding="utf-8")
        manifests = self.job.job_dir / "manifests"
        manifests.mkdir(exist_ok=True)
        contract_artifacts.write_json_artifact(
            manifests / "dependency-preflight.json",
            {
                "schema_version": 2,
                "dependencies": [{
                    "id": "video-use-runtime",
                    "status": "bound",
                    "availability_level": "bound",
                    "resolved_path": str(repository),
                }],
            },
        )

        self.assertEqual(speech_edit_v2._video_use_renderer(self.job), renderer)

    def test_video_use_renderer_rejects_directory_only_availability(self) -> None:
        repository = self.root / "video-use"
        (repository / "helpers").mkdir(parents=True)
        (repository / "helpers" / "render.py").write_text(
            "print('fixture')\n", encoding="utf-8"
        )
        manifests = self.job.job_dir / "manifests"
        manifests.mkdir(exist_ok=True)
        contract_artifacts.write_json_artifact(
            manifests / "dependency-preflight.json",
            {
                "schema_version": 2,
                "dependencies": [{
                    "id": "video-use-runtime",
                    "status": "available",
                    "availability_level": "installed",
                    "resolved_path": str(repository),
                }],
            },
        )

        with self.assertRaises(speech_edit_v2.SpeechEditV2Error):
            speech_edit_v2._video_use_renderer(self.job)

    def test_video_use_render_receives_the_approved_kept_ranges(self) -> None:
        renderer = self.root / "render.py"
        renderer.write_text("print('fixture')\n", encoding="utf-8")
        source = self.root / "source-real.mp4"
        source.write_bytes(b"video")
        stage = self.root / "stage"
        stage.mkdir()
        output = stage / "edited-aroll.mp4"
        calls = []

        def fake_run(command, **_kwargs):
            calls.append(command)
            if len(calls) == 1:
                self.assertEqual(command[0], str(Path(__import__('sys').executable)))
                self.assertEqual(command[1], str(renderer))
                self.assertIn("--no-subtitles", command)
                self.assertIn("--no-loudnorm", command)
                Path(command[command.index("-o") + 1]).write_bytes(b"square-render")
                clips = stage / "clips_graded"
                clips.mkdir()
                for index in range(2):
                    (clips / f"seg_{index:02d}_aroll.mp4").write_bytes(b"graded-video")
            else:
                self.assertEqual(command[0], "ffmpeg")
                filters = command[command.index("-filter_complex") + 1]
                self.assertIn(speech_edit_v2.PORTRAIT_NORMALIZE_FILTER, filters)
                self.assertIn("atrim=start=1.800000000:end=3.000000000", filters)
                self.assertIn("aresample=48000,asplit=2", filters)
                self.assertIn("apad=whole_len=58000,atrim=end_sample=58000", filters)
                self.assertIn("concat=n=2:v=0:a=1", filters)
                self.assertEqual(command[command.index("-c:a") + 1], "aac")
                self.assertEqual(command[-1], str(output))
                output.write_bytes(b"normalized-render")
            return mock.Mock(returncode=0)

        with mock.patch.object(speech_edit_v2.subprocess, "run", side_effect=fake_run):
            speech_edit_v2._render_with_video_use(
                renderer,
                source,
                [(0.0, 1.2), (1.8, 3.0)],
                output,
                stage,
                timeout=60,
            )

        self.assertEqual(len(calls), 2)
        self.assertEqual(output.read_bytes(), b"normalized-render")
        self.assertFalse((stage / "video-use-edl.json").exists())
        self.assertFalse((stage / "video-use-render.mp4").exists())

    def test_formal_audio_keeps_exact_sample_clock_and_rejects_packet_changes(self) -> None:
        source = self.root / "clock-source.mp4"
        subprocess.run([
            "ffmpeg", "-v", "error", "-nostdin", "-y",
            "-f", "lavfi", "-i", "color=c=black:s=32x32:r=24:d=1",
            "-f", "lavfi", "-i", "sine=frequency=500:sample_rate=44100:duration=1",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ac", "2", str(source),
        ], check=True, capture_output=True)
        intervals = [(0.0, 0.12), (0.5, 0.67)]
        segments, duration = speech_edit_v2._frame_aligned_timeline(intervals, fps=24)
        self.assertEqual(round(duration * 48000), 16000)
        target = self.job.job_dir / "06-edit-structure"
        target.mkdir()
        stage = self.root / "clock-render"
        stage.mkdir()
        renderer = self.root / "fixture-render.py"
        original_run = subprocess.run

        def render(command, **kwargs):
            if str(renderer) in command:
                (stage / "video-use-render.mp4").write_bytes(source.read_bytes())
                clips = stage / "clips_graded"
                clips.mkdir()
                for index in range(len(intervals)):
                    (clips / f"seg_{index:02d}_aroll.mp4").write_bytes(source.read_bytes())
                return subprocess.CompletedProcess(command, 0)
            return original_run(command, **kwargs)

        media = target / "edited-aroll.mp4"
        with mock.patch.object(speech_edit_v2.subprocess, "run", side_effect=render):
            speech_edit_v2._render_with_video_use(
                renderer, source, intervals, media, stage, timeout=60)
        cleanup = self.job.job_dir / "05-speech-cleanup/cleanup-proposal.json"
        contract_artifacts.write_json_artifact(cleanup, {})
        contract_artifacts.write_json_artifact(target / "edit-plan.json", {
            "cleanup_proposal": {}, "canvas": {"width": 1080, "height": 1920, "fps": 24},
            "audio_policy": "video-use-audio-clock-30ms-edge-fades",
        })
        contract_artifacts.write_json_artifact(target / "timeline-map.json", {
            "segments": segments, "output_duration": duration,
        })
        self.job.inputs["video"] = {"path": source.relative_to(self.root).as_posix(),
            "sha256": contract_artifacts.sha256_file(source), "bytes": source.stat().st_size}
        self.job.stages["speech_cleanup"].update(status="completed", artifacts=[])
        self.job.stages["edit_structure"]["artifacts"] = [{
            "path": path.relative_to(self.job.job_dir).as_posix(),
            "sha256": contract_artifacts.sha256_file(path), "bytes": path.stat().st_size,
        } for path in (target / name for name in speech_edit_v2._EDIT_NAMES)]
        receipt = {"job_id": self.job.job_id, "job_dir": str(self.job.job_dir),
            "stage": "speech_cleanup", "passed": True, "reviewed_by": "user", "artifacts": [],
            "speech_cleanup_audio_review": {"clock": segments}}
        contract_artifacts.write_json_artifact(
            self.job.job_dir / "manifests/local-qa-speech_cleanup-r0.json", receipt)
        results = {}

        def capture(command, **kwargs):
            result = original_run(command, **kwargs)
            results[tuple(command)] = result
            return result

        # The separate audition-review tests cover approval; here the production
        # renderer, AAC encoder, MP4 muxer and strict audio verifier all run.
        with mock.patch.object(speech_edit_v2, "validate_cleanup_review"), \
                mock.patch.object(speech_edit_v2.subprocess, "run", side_effect=capture):
            binding = speech_edit_v2.edit_user_audio_binding(self.job)
        self.assertEqual(binding["formal_duration"], duration)
        actual_command = next(command for command in results
                              if "framehash" in command and "copy" in command)
        packet_lines = [row for row in results[actual_command].stdout.splitlines()
                        if row and not row.startswith("#")]
        for index, row in enumerate(packet_lines):
            packet = [part.strip() for part in row.split(",")[:6]]
            self.assertEqual(int(packet[1]), (index - 1) * 1024)
            self.assertEqual(int(packet[2]), (index - 1) * 1024)
        probe_command = next(command for command in results if "-show_streams" in command)
        audio = next(stream for stream in json.loads(results[probe_command].stdout)["streams"]
                     if stream["codec_type"] == "audio")
        self.assertEqual(audio["duration_ts"], 16000)
        first_command = next(command for command in results if "-show_packets" in command)
        for defect in ("payload", "pts", "duration", "header", "audio_length", "priming"):
            changed = copy.deepcopy(results)
            if defect in {"payload", "pts", "duration"}:
                text = changed[actual_command].stdout
                fields = packet_lines[1].split(",")
                column = {"payload": 5, "pts": 2, "duration": 3}[defect]
                fields[column] = "0" * 64 if defect == "payload" else str(int(fields[column]) + 1)
                changed[actual_command].stdout = text.replace(packet_lines[1], ",".join(fields), 1)
            elif defect == "header":
                changed[actual_command].stdout = changed[actual_command].stdout.replace(
                    "#sample_rate 0: 48000", "#sample_rate 0: 44100")
            elif defect == "audio_length":
                probe = json.loads(changed[probe_command].stdout)
                next(s for s in probe["streams"] if s["codec_type"] == "audio")["duration_ts"] += 1
                changed[probe_command].stdout = json.dumps(probe)
            else:
                probe = json.loads(changed[first_command].stdout)
                probe["packets"][0]["side_data_list"][0]["skip_samples"] += 1
                changed[first_command].stdout = json.dumps(probe)
            with self.subTest(defect=defect), \
                    mock.patch.object(speech_edit_v2, "validate_cleanup_review"), \
                    mock.patch.object(speech_edit_v2.subprocess, "run",
                                      side_effect=lambda command, **kwargs: changed[tuple(command)]):
                with self.assertRaises(speech_edit_v2.SpeechEditV2Error):
                    speech_edit_v2.edit_user_audio_binding(self.job)

    def test_portrait_normalization_resets_non_square_source_pixels(self) -> None:
        output = self.root / "normalized.mp4"
        subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                "-f", "lavfi", "-i", "color=c=black:s=1080x1080:r=1:d=1",
                "-vf", f"setsar=9/16,{speech_edit_v2.PORTRAIT_NORMALIZE_FILTER}",
                "-frames:v", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                str(output),
            ],
            check=True,
            capture_output=True,
        )
        probe = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height,sample_aspect_ratio,display_aspect_ratio",
                "-of", "default=noprint_wrappers=1", str(output),
            ],
            check=True,
            capture_output=True,
            text=True,
        ).stdout

        self.assertIn("width=1080", probe)
        self.assertIn("height=1920", probe)
        self.assertIn("sample_aspect_ratio=1:1", probe)
        self.assertIn("display_aspect_ratio=9:16", probe)

    def test_video_use_pacing_splits_long_silence_without_deleting_words(self) -> None:
        words = [
            {"text": "先", "start": 0.10, "end": 0.30},
            {"text": "说", "start": 0.32, "end": 0.52},
            {"text": "再", "start": 1.20, "end": 1.40},
            {"text": "说", "start": 1.42, "end": 1.62},
        ]
        plan = {
            "version": 1,
            "segments": [{
                "action": "keep",
                "word_start": 0,
                "word_end": 4,
                "source_start": 0.10,
                "source_end": 1.62,
                "original_sentence": "先说再说",
                "cleaned_sentence": "先说再说",
                "reason": "保留原句",
                "breathing_padding": {"before": 0.0, "after": 0.0},
            }],
        }

        silent = self.root / "pacing-silence.wav"
        with wave.open(str(silent), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(16000)
            audio.writeframes(array("h", [0] * 32000).tobytes())
        paced = speech_edit_v2._apply_video_use_pacing(plan, words, silent)
        intervals = speech_edit_v2._video_use_intervals(paced, 2.0)

        breathing_plan = copy.deepcopy(plan)
        breathing_plan["segments"][0]["breathing_padding"] = {"before": 0.16, "after": 0.18}
        breathing = speech_edit_v2._apply_video_use_pacing(breathing_plan, words, silent)
        self.assertEqual(breathing["segments"][0]["breathing_padding"]["before"], 0.16)
        self.assertEqual(breathing["segments"][-1]["breathing_padding"]["after"], 0.18)
        self.assertAlmostEqual(breathing["segments"][0]["breathing_padding"]["after"], 0.16)
        self.assertAlmostEqual(breathing["segments"][-1]["breathing_padding"]["before"], 0.16, delta=1/16000)

        self.assertEqual(len(paced["segments"]), 2)
        self.assertEqual(
            [(round(start, 2), round(end, 2)) for start, end in intervals],
            [(0.0, 0.68), (1.04, 1.62)],
        )
        audible = speech_edit_v2._apply_video_use_pacing(
            plan, words, self.job.job_dir / "05-speech-cleanup/speech-16k.wav"
        )
        self.assertEqual(len(audible["segments"]), 1)

    def test_first_pass_cuts_embedded_pause_and_maps_the_complete_word_once(self) -> None:
        from edit.hd.tools import subtitles
        rate = 16000
        words = [{"text": "你好", "start": 0.1, "end": 1.8},
                 {"text": "后", "start": 1.82, "end": 2.0}]
        plan = copy.deepcopy(self.plan)
        plan["segments"][0].update(word_end=2, source_end=2.0,
                                    original_sentence="你好后", cleaned_sentence="你好后")
        wav = self.root / "embedded-pause.wav"
        with wave.open(str(wav), "wb") as audio:
            audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(rate)
            audio.writeframes(array("h", (
                int(6000 * math.sin(2 * math.pi * 220 * index / rate))
                if index < 0.4 * rate or index >= 1.4 * rate else 0
                for index in range(2 * rate)
            )).tobytes())
        original = copy.deepcopy(words)
        paced = speech_edit_v2._apply_video_use_pacing(plan, words, wav)
        self.assertEqual(words, original)
        self.assertNotIn("reviewed_cut_ranges", paced)
        cut = paced["automatic_pause_ranges"][0]
        self.assertGreaterEqual(cut["source_start"], 0.52)
        self.assertLessEqual(cut["source_end"], 1.28)
        self.assertGreater(cut["source_end"] - cut["source_start"], 0.6)
        intervals = speech_edit_v2._video_use_intervals(paced, 2.0)
        timeline, duration = speech_edit_v2._frame_aligned_timeline(intervals, fps=24)
        mapped = subtitles._map_words(words, {"segments": timeline})
        self.assertEqual([word["text"] for word in mapped], ["你好", "后"])
        self.assertGreater(mapped[0]["end"], timeline[0]["timeline_end"] + 0.2)
        self.assertLessEqual(mapped[-1]["end"], duration)
        proposal = edit_timeline.build_cleanup_proposal("你好后", words, paced, media_duration=2.0)
        self.assertEqual(proposal["diff_summary"]["automatic_pause_ranges"], paced["automatic_pause_ranges"])
        self.assertLess(proposal["estimated_duration"]["seconds"], 1.4)
        self.assertEqual(speech_edit_v2._apply_video_use_pacing(paced, words, wav), paced)
        tampered = copy.deepcopy(paced)
        tampered["automatic_pause_ranges"][0].update(source_start=0.2, source_end=1.7)
        self.assertEqual(speech_edit_v2._apply_video_use_pacing(tampered, words, wav), paced)
        tampered["automatic_pause_ranges"][0].update(source_start=0.1, source_end=2.0)
        with self.assertRaises(edit_timeline.EditTimelineError):
            edit_timeline.validate_edit_plan(tampered, words)

    def test_first_pass_distinguishes_steady_noise_from_soft_voice_and_breaths(self) -> None:
        rate = 16000
        words = [{"text": "先", "start": 0.1, "end": 0.4},
                 {"text": "后", "start": 1.8, "end": 2.2}]
        plan = copy.deepcopy(self.plan)
        plan["segments"][0].update(word_end=2, source_end=2.2,
                                    original_sentence="先后", cleaned_sentence="先后")
        for kind in ("noise", "voice", "breath"):
            randomizer = random.Random(51)
            samples = array("h")
            for index in range(round(2.3 * rate)):
                if 0.4 * rate <= index < 1.8 * rate:
                    position = (index / rate - 0.4) / 1.4
                    if kind == "voice":
                        value = 120 * math.sin(2 * math.pi * 220 * index / rate)
                    else:
                        amplitude = 320 if kind == "noise" else 100 * math.sin(math.pi * position)
                        value = randomizer.uniform(-amplitude, amplitude)
                else:
                    value = 6000 * math.sin(2 * math.pi * 220 * index / rate)
                samples.append(round(value))
            wav = self.root / f"local-{kind}.wav"
            with wave.open(str(wav), "wb") as audio:
                audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(rate)
                audio.writeframes(samples.tobytes())
            with self.subTest(kind=kind):
                paced = speech_edit_v2._apply_video_use_pacing(plan, words, wav)
                if kind == "noise":
                    self.assertEqual(len(paced["segments"]), 2)
                    self.assertLess(sum(b-a for a, b in speech_edit_v2._video_use_intervals(paced, 2.3)), 1.4)
                else:
                    self.assertEqual(paced, plan)
                    # Transcription's earlier edge derivation must not hide the
                    # same quiet voice or breath before the pacing pass sees it.
                    token = speech_edit_v2.transcribe.Word("原话", 0.1, 1.8)
                    derived, adjustments = speech_edit_v2._derive_pcm_edge_trimmed_words(
                        [token], rate, samples,
                    )
                    self.assertEqual(derived, [token])
                    self.assertEqual(adjustments, [])

    def test_pcm_edge_silence_is_trimmed_without_changing_word_identity(self) -> None:
        rate = 16000
        wav = array("h", (
            0 if index < int(1.2 * rate) else 6000
            for index in range(int(2.0 * rate))
        ))
        words = [speech_edit_v2.transcribe.Word("。Kimi ", 0.0, 2.0)]
        derived, adjustments = speech_edit_v2._derive_pcm_edge_trimmed_words(
            words, rate, wav
        )
        self.assertEqual([(word.text, word.start, word.end) for word in words],
                         [("。Kimi ", 0.0, 2.0)])
        self.assertEqual(derived[0].text, words[0].text)
        self.assertAlmostEqual(derived[0].start, 1.12, delta=1 / rate)
        self.assertEqual(derived[0].end, 2.0)
        self.assertEqual(adjustments[0]["word_index"], 0)

        both_edges = array("h", (
            0 if index < int(0.9 * rate) or index >= int(1.5 * rate) else 6000
            for index in range(int(2.4 * rate))
        ))
        two_sided, two_sided_adjustments = speech_edit_v2._derive_pcm_edge_trimmed_words(
            [speech_edit_v2.transcribe.Word("两侧", 0.0, 2.4)], rate, both_edges
        )
        self.assertGreater(two_sided[0].start, 0.0)
        self.assertLess(two_sided[0].end, 2.4)
        self.assertEqual(len(two_sided_adjustments), 1)

    def test_pcm_steady_low_noise_does_not_hide_a_long_word_edge_pause(self) -> None:
        rate = 16000
        samples = array("h", [168, -168] * (rate * 2))
        samples.extend([3000, -3000] * rate)
        words = [speech_edit_v2.transcribe.Word("。AI", 0.0, 6.0)]

        derived, adjustments = speech_edit_v2._derive_pcm_edge_trimmed_words(
            words, rate, samples
        )

        self.assertEqual(derived[0].text, "。AI")
        self.assertAlmostEqual(derived[0].start, 3.92, delta=1 / rate)
        self.assertEqual(derived[0].end, 6.0)
        self.assertEqual(len(adjustments), 1)

    def test_pcm_all_silent_word_is_not_trimmed_to_zero(self) -> None:
        words = [speech_edit_v2.transcribe.Word("静音", 0.0, 1.0)]
        samples = array("h", [0] * 16000)
        derived, adjustments = speech_edit_v2._derive_pcm_edge_trimmed_words(
            words, 16000, samples
        )
        self.assertEqual(derived, words)
        self.assertEqual(adjustments, [])
        plan = {"version": 1, "segments": [
            {"action": "delete", "word_start": 0, "word_end": 1,
             "source_start": 0.0, "source_end": 1.0,
             "original_sentence": "静音", "cleaned_sentence": "静音",
             "reason": "删除无声段"},
            {"action": "keep", "word_start": 1, "word_end": 2,
             "source_start": 1.0, "source_end": 2.0,
             "original_sentence": "有声", "cleaned_sentence": "有声",
             "reason": "保留", "breathing_padding": {"before": 0.0, "after": 0.0}},
        ]}
        words_with_audible_tail = [
            {"text": "静音", "start": 0.0, "end": 1.0},
            {"text": "有声", "start": 1.0, "end": 2.0},
        ]
        self.assertEqual(speech_edit_v2._internal_word_silence_candidates(
            words_with_audible_tail, plan, 16000,
            array("h", [0] * 16000 + [6000] * 16000), 2.0
        ), [])

    def test_cleanup_reports_retained_internal_word_silence(self) -> None:
        words = [{"text": "长词", "start": 0.1, "end": 1.9}]
        rate = 16000
        wav = array("h", (
            int(6000 * math.sin(2 * math.pi * 220 * index / rate))
            if index < int(0.5 * rate) or index >= int(1.3 * rate) else 0
            for index in range(int(2.0 * rate))
        ))
        plan = {"version": 1, "segments": [{
            "action": "keep", "word_start": 0, "word_end": 1,
            "source_start": 0.1, "source_end": 1.9,
            "original_sentence": "长词", "cleaned_sentence": "长词",
            "reason": "保留", "breathing_padding": {"before": 0.0, "after": 0.0},
        }]}
        candidates = speech_edit_v2._internal_word_silence_candidates(
            words, plan, rate, wav, 2.0
        )
        self.assertTrue(any(c["kind"] == "retained_word_silence" for c in candidates))

    def test_optional_cleanup_annotations_do_not_gate_machine_completion(self) -> None:
        speech_edit_v2.prepare_cleanup_proposal(self.job, self.plan)
        candidates = [{"candidate_id": "repeat-one"}]
        with mock.patch.object(speech_edit_v2, "cleanup_check_candidates", return_value=candidates):
            with self.assertRaises(speech_edit_v2.SpeechEditV2Error):
                speech_edit_v2.validate_cleanup_review(self.job, {})
            review = {"speech_cleanup_resolutions": [{
                "candidate_id": "repeat-one", "decision": "keep",
                "reason": "已核听为有意重复强调，保留原语气",
            }]}
            speech_edit_v2.validate_cleanup_review(self.job, review)
            state.complete(self.job, "speech_cleanup")
            self.assertEqual(state.load_job(self.job.job_dir).stages["speech_cleanup"]["status"], "completed")
            self.assertFalse(hasattr(speech_edit_v2, "_require_cleanup_review"))
            self.assertFalse(list((self.job.job_dir / "manifests").glob("local-qa-*.json")))

    def test_user_review_binds_actual_audition_cuts_and_preserves_reviewer(self) -> None:
        import importlib.util
        speech_edit_v2.prepare_cleanup_proposal(self.job, self.plan)
        speech = self.job.job_dir / "05-speech-cleanup"
        rate, source = speech_edit_v2._pacing_audio(speech / "speech-16k.wav")
        plan = json.loads((speech / "cleanup-proposal.json").read_text())
        heard = array("h")
        for start, end in speech_edit_v2._video_use_intervals(plan, len(source) / rate):
            clip = source[round(start * rate):round(end * rate)]
            fade = round(rate * 0.03)
            for i in range(fade):
                clip[i] = round(clip[i] * i / fade)
                clip[-1 - i] = round(clip[-1 - i] * i / fade)
            heard.extend(clip)
        audition = self.root / "actual-audition.wav"
        with wave.open(str(audition), "wb") as audio:
            audio.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            audio.writeframes(heard.tobytes())
        candidates = [{"candidate_id": "lexical-one", "kind": "zero_duration_lexical"}]
        with mock.patch.object(speech_edit_v2, "cleanup_check_candidates", return_value=candidates):
            binding = speech_edit_v2.cleanup_user_audio_binding(self.job, audition)
            self.assertFalse(binding["formal_difference"]["final_track_listened"])
            self.assertGreaterEqual(binding["formal_duration"], binding["audition_duration"])
            review = {
                "job_id": self.job.job_id, "job_dir": str(self.job.job_dir),
                "stage": "speech_cleanup", "revision": self.job.revision,
                "artifacts": self.job.stages["speech_cleanup"]["artifacts"],
                "passed": True, "note": "用户已听实际草稿；未冒称已听正式编码音轨",
                "reviewed_by": "user", "audio_listened": True,
                "user_confirmation": "已听，顺畅，继续制作",
                "speech_cleanup_audio_review": binding,
                "speech_cleanup_resolutions": [{"candidate_id": "lexical-one",
                    "decision": "keep", "reason": "用户听过该字及剪口，确认顺畅并保留原音"}],
            }
            for invalid in (
                {"user_confirmation": ""}, {"audio_listened": False},
                {"speech_cleanup_resolutions": []}, {"reviewed_by": "automatic"},
                {"speech_cleanup_audio_review": {**binding, "formal_duration": 100}},
            ):
                with self.subTest(invalid=invalid), self.assertRaises(speech_edit_v2.SpeechEditV2Error):
                    speech_edit_v2.validate_cleanup_review(self.job, {**review, **invalid})
            # Optional listening notes cannot create an intermediate approval gate.
            script = Path(__file__).resolve().parents[3] / "scripts/run_stage.py"
            spec = importlib.util.spec_from_file_location("speech_user_run_stage", script)
            runner = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(runner)
            with self.assertRaisesRegex(ValueError, "Machine stages complete automatically"):
                runner._review(self.job, "speech_cleanup", review)
            self.assertFalse(list((self.job.job_dir / "manifests").glob("local-qa-*.json")))
            with mock.patch.object(speech_edit_v2, "cleanup_check_candidates", return_value=[
                    {**candidates[0], "source_start": 0.25}]):
                with self.assertRaises(speech_edit_v2.SpeechEditV2Error):
                    speech_edit_v2.validate_cleanup_review(self.job, review)
            # Same size, different content: stale source plans and audio are rejected.
            original = (speech / "cleanup-proposal.json").read_bytes()
            (speech / "cleanup-proposal.json").write_bytes(original.replace(b'"version":1', b'"version":2'))
            with self.assertRaises(speech_edit_v2.SpeechEditV2Error):
                speech_edit_v2.validate_cleanup_review(self.job, review)
            (speech / "cleanup-proposal.json").write_bytes(original)
            audition.write_bytes(audition.read_bytes()[:-2] + b"\x01\x01")
            with self.assertRaises(speech_edit_v2.SpeechEditV2Error):
                speech_edit_v2.validate_cleanup_review(self.job, review)

    def test_inherited_edit_review_preserves_pending_listening_and_rejects_stale_binding(self) -> None:
        import importlib.util
        speech_edit_v2.prepare_cleanup_proposal(self.job, self.plan)
        state.complete(self.job, "speech_cleanup")
        artifact = self.job.job_dir / "06-edit-structure/edited-aroll.mp4"
        artifact.parent.mkdir()
        artifact.write_bytes(b"current formal media")
        state.mark_ready(self.job, "edit_structure", [artifact])
        binding = {"scope": "user_reviewed_cuts_verified_against_actual_AAC_and_clock",
                   "final_track_listened": False, "final_audio_review": "pending"}
        review = {"job_id": self.job.job_id, "job_dir": str(self.job.job_dir),
                  "stage": "edit_structure", "revision": self.job.revision,
                  "artifacts": self.job.stages["edit_structure"]["artifacts"],
                  "passed": True, "note": "沿用用户已听剪口；实际AAC和时钟核对通过，正式声音待验",
                  "reviewed_by": "user", "audio_listened": False,
                  "edit_structure_audio_review": binding}
        with mock.patch.object(speech_edit_v2, "edit_user_audio_binding", return_value=binding):
            for invalid in ({"audio_listened": True}, {"audio_listened": None},
                            {"reviewed_by": "automatic"},
                            {"edit_structure_audio_review": {**binding, "final_audio_review": "pass"}}):
                with self.subTest(invalid=invalid), self.assertRaises(speech_edit_v2.SpeechEditV2Error):
                    speech_edit_v2.validate_edit_review(self.job, {**review, **invalid})
            script = Path(__file__).resolve().parents[3] / "scripts/run_stage.py"
            spec = importlib.util.spec_from_file_location("edit_user_run_stage", script)
            runner = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(runner)
            with self.assertRaises(ValueError):
                runner._review(self.job, "edit_structure", review)
        self.assertFalse(list((self.job.job_dir / "manifests").glob("local-qa-*.json")))
        state.complete(self.job, "edit_structure")
        self.assertEqual(state.load_job(self.job.job_dir).stages["edit_structure"]["status"], "completed")

    def test_pacing_finds_quiet_middle_after_audible_word_tail(self) -> None:
        words = [
            {"text": "第二。", "start": 0.1, "end": 0.4},
            {"text": "这次", "start": 3.6, "end": 3.9},
        ]
        plan = {"version": 1, "segments": [{
            "action": "keep", "word_start": 0, "word_end": 2,
            "source_start": 0.1, "source_end": 3.9,
            "original_sentence": "第二。这次", "cleaned_sentence": "第二。这次",
            "reason": "保留", "breathing_padding": {"before": 0.5, "after": 0.5},
        }]}
        wav = self.root / "word-tail.wav"
        with wave.open(str(wav), "wb") as audio:
            audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(16000)
            audio.writeframes(array("h", (
                int(6000 * math.sin(2 * math.pi * 220 * i / 16000))
                if i < 0.62 * 16000 or i >= 3.48 * 16000 else 20
                for i in range(64000)
            )).tobytes())
        paced = speech_edit_v2._apply_video_use_pacing(plan, words, wav)
        self.assertEqual(len(paced["segments"]), 2)
        left, right = paced["segments"]
        self.assertGreaterEqual(left["source_end"] + left["breathing_padding"]["after"], 0.62)
        self.assertLessEqual(right["source_start"] - right["breathing_padding"]["before"], 3.48)
        self.assertLess(left["breathing_padding"]["after"] + right["breathing_padding"]["before"], 0.8)
        self.assertEqual(speech_edit_v2._apply_video_use_pacing(paced, words, wav), paced)
        # A different keep partition must not hide the same retained long pause.
        split = copy.deepcopy(plan)
        split["segments"] = [dict(plan["segments"][0]), dict(plan["segments"][0])]
        for segment, index in zip(split["segments"], (0, 1)):
            segment.update(word_start=index, word_end=index + 1,
                           source_start=words[index]["start"], source_end=words[index]["end"],
                           original_sentence=words[index]["text"], cleaned_sentence=words[index]["text"])
        result = speech_edit_v2._apply_video_use_pacing(split, words, wav)
        self.assertLess(sum(result["segments"][i]["breathing_padding"][k]
                            for i, k in ((0, "after"), (1, "before"))), 0.8)

    def test_video_use_pacing_preserves_and_applies_reviewed_cut_ranges(self) -> None:
        words = [
            {"text": "你", "start": 0.10, "end": 0.30},
            {"text": "好", "start": 0.30, "end": 0.60},
        ]
        plan = {
            "version": 2,
            "segments": [{
                "action": "keep",
                "word_start": 0,
                "word_end": 2,
                "source_start": 0.10,
                "source_end": 0.60,
                "original_sentence": "你好",
                "cleaned_sentence": "你好",
                "reason": "保留",
                "breathing_padding": {"before": 0.0, "after": 0.0},
            }],
            "reviewed_cut_ranges": [{
                "source_start": 0.32,
                "source_end": 0.44,
                "reason": "人工核听确认词内口吃",
                "evidence": "whisper-dtw+人工复核",
            }],
        }

        paced = speech_edit_v2._apply_video_use_pacing(
            plan, words, self.job.job_dir / "05-speech-cleanup/speech-16k.wav"
        )
        intervals = speech_edit_v2._video_use_intervals(paced, 1.0)

        self.assertEqual(paced["version"], 2)
        self.assertEqual(
            paced["reviewed_cut_ranges"], plan["reviewed_cut_ranges"]
        )
        self.assertEqual(
            [(round(start, 2), round(end, 2)) for start, end in intervals],
            [(0.0, 0.32), (0.44, 0.6)],
        )

    def test_video_use_intervals_do_not_restore_long_recording_lead_in(self) -> None:
        plan = {
            "segments": [
                {"action": "keep", "source_start": 3.14, "source_end": 4.46,
                 "original_sentence": "学AI看这里。",
                 "breathing_padding": {"before": 0.08, "after": 0.08}},
                {"action": "keep", "source_start": 5.72, "source_end": 9.04,
                 "original_sentence": "国庆假期过半。",
                 "breathing_padding": {"before": 0.08, "after": 0.08}},
                {"action": "delete", "source_start": 9.50, "source_end": 10.0},
            ],
        }
        intervals = speech_edit_v2._video_use_intervals(plan, 10.0)
        self.assertEqual(
            [(round(start, 2), round(end, 2)) for start, end in intervals],
            [(3.06, 4.54), (5.64, 9.12)],
        )

    def test_video_use_intervals_omit_padding_only_micro_segments(self) -> None:
        plan = {
            "segments": [
                {"action": "keep", "source_start": 0.10, "source_end": 0.30,
                 "original_sentence": "你", "breathing_padding": {"before": 0.08, "after": 0.08}},
                {"action": "delete", "source_start": 0.30, "source_end": 0.34},
                {"action": "keep", "source_start": 0.80, "source_end": 0.82,
                 "original_sentence": "，", "breathing_padding": {"before": 0.08, "after": 0.08}},
                {"action": "keep", "source_start": 1.40, "source_end": 1.60,
                 "original_sentence": "好", "breathing_padding": {"before": 0.08, "after": 0.08}},
            ],
        }
        intervals = speech_edit_v2._video_use_intervals(plan, 2.0)
        self.assertEqual(
            [(round(start, 2), round(end, 2)) for start, end in intervals],
            [(0.0, 0.30), (1.32, 1.68)],
        )

    def test_video_use_timeline_uses_complete_rendered_frames(self) -> None:
        segments, duration = speech_edit_v2._frame_aligned_timeline(
            [(0.0, 1.01), (2.0, 3.01)], fps=24,
        )

        self.assertAlmostEqual(segments[0]["timeline_end"], 25 / 24)
        self.assertAlmostEqual(segments[1]["timeline_start"], 25 / 24)
        self.assertAlmostEqual(duration, 50 / 24)

    def test_video_use_zero_duration_words_keep_verbatim_text(self) -> None:
        payload = {"words": [
            {"type": "word", "text": "最", "start": 0.1, "end": 0.3},
            {"type": "word", "text": "近", "start": 0.3, "end": 0.3},
            {"type": "spacing", "text": " "},
            {"type": "word", "text": "AI", "start": 0.4, "end": 0.7},
            {"type": "audio_event", "text": "(noise)", "start": 0.8, "end": 0.9},
        ]}

        words, merged = speech_edit_v2._normalize_video_use_words(payload, 1.0)

        self.assertEqual(merged, 1)
        self.assertEqual([(word.text, word.start, word.end) for word in words], [
            ("最近 ", 0.1, 0.3), ("AI", 0.4, 0.7),
        ])

    def test_video_use_rejects_overlapping_words(self) -> None:
        payload = {"words": [
            {"type": "word", "text": "你", "start": 0.1, "end": 0.3},
            {"type": "word", "text": "好", "start": 0.2, "end": 0.4},
        ]}

        with self.assertRaisesRegex(speech_edit_v2.SpeechEditV2Error, "overlap"):
            speech_edit_v2._normalize_video_use_words(payload, 1.0)

    def test_video_use_zero_duration_punctuation_does_not_extend_previous_word(self) -> None:
        for punctuation in ("，", "…", "——"):
            with self.subTest(punctuation=punctuation):
                payload = {"words": [
                    {"type": "word", "text": "多", "start": 78.40, "end": 78.44},
                    {"type": "word", "text": punctuation, "start": 84.16, "end": 84.16},
                    {"type": "word", "text": "靠", "start": 84.40, "end": 84.42},
                ]}
                words, _ = speech_edit_v2._normalize_video_use_words(payload, 90.0)
                self.assertEqual([(word.text, word.start, word.end) for word in words], [
                    ("多" + punctuation, 78.40, 78.44), ("靠", 84.40, 84.42),
                ])

    def test_video_use_positive_duration_punctuation_is_attached(self) -> None:
        for punctuation in ("，", "…", "——"):
            with self.subTest(punctuation=punctuation):
                payload = {"words": [
                    {"type": "word", "text": "你好", "start": 0.10, "end": 0.30},
                    {"type": "word", "text": punctuation, "start": 0.30, "end": 0.80},
                    {"type": "word", "text": "世界", "start": 0.90, "end": 1.10},
                ]}
                words, _ = speech_edit_v2._normalize_video_use_words(payload, 2.0)
                self.assertEqual([(word.text, word.start, word.end) for word in words], [
                    ("你好" + punctuation, 0.10, 0.30), ("世界", 0.90, 1.10),
                ])

    def test_video_use_semantic_symbols_keep_their_timing(self) -> None:
        payload = {"words": [
            {"type": "word", "text": "%", "start": 0.10, "end": 0.20},
            {"type": "word", "text": "你好，", "start": 0.30, "end": 0.60},
        ]}
        words, _ = speech_edit_v2._normalize_video_use_words(payload, 1.0)
        self.assertEqual([(word.text, word.start, word.end) for word in words], [
            ("%", 0.10, 0.20), ("你好，", 0.30, 0.60),
        ])

    def test_video_use_zero_duration_lexical_word_requires_endpoint(self) -> None:
        payload = {"words": [
            {"type": "word", "text": "前", "start": 0.10, "end": 0.30},
            {"type": "word", "text": "图", "start": 0.60, "end": 0.60},
        ]}
        with self.assertRaisesRegex(speech_edit_v2.SpeechEditV2Error, "separated"):
            speech_edit_v2._normalize_video_use_words(payload, 1.0)

    def test_video_use_zero_duration_lexical_word_at_endpoint_keeps_text(self) -> None:
        payload = {"words": [
            {"type": "word", "text": "前", "start": 0.10, "end": 0.30},
            {"type": "word", "text": "图", "start": 0.30, "end": 0.30},
        ]}
        words, _ = speech_edit_v2._normalize_video_use_words(payload, 1.0)
        self.assertEqual([(word.text, word.start, word.end) for word in words], [
            ("前图", 0.10, 0.30),
        ])

    def test_video_use_separated_zero_duration_forms_one_bounded_word_group(self) -> None:
        payload = {"words": [
            {"type": "word", "text": "自", "start": 63.36, "end": 63.52, "speaker_id": "speaker_0"},
            {"type": "word", "text": "己", "start": 63.54, "end": 63.54, "speaker_id": "speaker_0"},
            {"type": "word", "text": "走", "start": 63.70, "end": 63.86, "speaker_id": "speaker_0"},
        ]}
        original = copy.deepcopy(payload)
        words, merged = speech_edit_v2._normalize_video_use_words(payload, 102.0)
        self.assertEqual([(w.text, w.start, w.end) for w in words], [("自己走", 63.36, 63.86)])
        self.assertEqual(merged, 1)
        self.assertEqual(payload, original)
        # This short, indivisible group cannot enter the >=0.8s edge trim.
        rate = 16000
        samples = array("h", [0] * (rate * 65))
        derived, changes = speech_edit_v2._derive_pcm_edge_trimmed_words(words, rate, samples)
        self.assertEqual(derived, words)
        self.assertEqual(changes, [])

    def test_video_use_separated_zero_duration_rejects_unsafe_neighbors(self) -> None:
        base = {"words": [
            {"type": "word", "text": "自", "start": 0.10, "end": 0.25, "speaker_id": "speaker_0"},
            {"type": "word", "text": "己", "start": 0.27, "end": 0.27, "speaker_id": "speaker_0"},
            {"type": "word", "text": "走", "start": 0.40, "end": 0.55, "speaker_id": "speaker_0"},
        ]}
        cases = []
        for index, updates in (
            (0, {"text": "自，"}), (2, {"text": "，"}),
            (1, {"speaker_id": "speaker_1"}), (2, {"speaker_id": "speaker_1"}),
            (2, {"start": 0.40, "end": 0.40}),
            (2, {"start": 2.11, "end": 2.20}),
            (2, {"start": 0.26}), (2, {"end": float("nan")}),
        ):
            case = copy.deepcopy(base)
            case["words"][index].update(updates)
            cases.append(case)
        cases.append({"words": base["words"][:2]})
        case = copy.deepcopy(base)
        for event in case["words"]:
            event.pop("speaker_id")
        cases.append(case)
        for payload in cases:
            with self.subTest(payload=payload):
                with self.assertRaises(speech_edit_v2.SpeechEditV2Error):
                    speech_edit_v2._normalize_video_use_words(payload, 3.0)

    def test_video_use_direct_zero_word_protects_gap_and_keeps_next_word(self) -> None:
        for before, zero, after in (
            ((47.14, 47.16), 47.30, (47.98, 48.14)),
            ((0.10, 0.25), 0.27, (0.70, 0.80)),
            ((0.10, 0.25), 0.27, (0.40, 0.95)),
        ):
            with self.subTest(after=after):
                payload = {"words": [
                    {"type": "word", "text": "到", "start": before[0], "end": before[1],
                     "speaker_id": "speaker_0"},
                    {"type": "word", "text": "手", "start": zero, "end": zero,
                     "speaker_id": "speaker_0"},
                    {"type": "word", "text": "直", "start": after[0], "end": after[1],
                     "speaker_id": "speaker_0"},
                ]}
                original = copy.deepcopy(payload)
                groups = []
                words, merged = speech_edit_v2._normalize_video_use_words(
                    payload, 50.0, protected_groups=groups,
                )
                self.assertEqual([(w.text, w.start, w.end) for w in words], [
                    ("到手", before[0], after[0]), ("直", after[0], after[1]),
                ])
                self.assertEqual(merged, 1)
                self.assertEqual(payload, original)
                self.assertEqual(groups[0]["raw_event_indices"], [0, 1])
                self.assertEqual(groups[0]["word_index"], 0)
                self.assertEqual(groups[0]["raw_zero_duration_time"], zero)
                self.assertEqual(groups[0]["end_semantics"],
                                 "conservative_protection_limit_not_speech_end")

    def test_consecutive_zero_duration_words_share_one_protected_group(self) -> None:
        payload = {"words": [
            {"type": "word", "text": "给", "start": 30.04, "end": 30.18, "speaker_id": "speaker_0"},
            {"type": "word", "text": "你", "start": 30.36, "end": 30.36, "speaker_id": "speaker_0"},
            {"type": "word", "text": "讲", "start": 30.36, "end": 30.36, "speaker_id": "speaker_0"},
            {"type": "word", "text": "个", "start": 30.36, "end": 30.48, "speaker_id": "speaker_0"},
        ]}
        original = copy.deepcopy(payload)
        groups = []
        words, merged = speech_edit_v2._normalize_video_use_words(payload, 31.0, protected_groups=groups)
        self.assertEqual([(w.text, w.start, w.end) for w in words], [
            ("给你讲", 30.04, 30.36), ("个", 30.36, 30.48),
        ])
        self.assertEqual(merged, 2)
        self.assertEqual(payload, original)
        self.assertEqual([g["raw_event_indices"] for g in groups], [[0, 1, 2]])
        payload["words"][2]["speaker_id"] = "speaker_1"
        with self.assertRaisesRegex(speech_edit_v2.SpeechEditV2Error, "separated"):
            speech_edit_v2._normalize_video_use_words(payload, 31.0)

    def test_consecutive_zero_words_starting_at_left_endpoint_keep_real_anchors(self) -> None:
        payload = {"words": [
            {"type": "word", "text": "上", "start": 13.82, "end": 14.0, "speaker_id": "speaker_0"},
            {"type": "word", "text": "什", "start": 14.0, "end": 14.0, "speaker_id": "speaker_0"},
            {"type": "word", "text": "么", "start": 14.18, "end": 14.18, "speaker_id": "speaker_0"},
            {"type": "word", "text": "样", "start": 14.2, "end": 14.42, "speaker_id": "speaker_0"},
        ]}
        original = copy.deepcopy(payload)
        groups = []
        words, merged = speech_edit_v2._normalize_video_use_words(payload, 15.0, protected_groups=groups)
        self.assertEqual([(w.text, w.start, w.end) for w in words], [
            ("上什么", 13.82, 14.2), ("样", 14.2, 14.42),
        ])
        self.assertEqual(merged, 2)
        self.assertEqual(payload, original)
        self.assertEqual(groups[0]["raw_event_indices"], [0, 1, 2])
        self.assertEqual(groups[0]["interval"], {"start": 13.82, "end": 14.2})
        self.assertEqual(groups[0]["end_semantics"], "conservative_protection_limit_not_speech_end")
        for event_index, updates in (
            (2, {"speaker_id": "speaker_1"}),
            (2, {"start": 14.3, "end": 14.3}),
            (3, {"start": 16.0, "end": 16.2}),
            (3, {"end": float("nan")}),
        ):
            case = copy.deepcopy(payload)
            case["words"][event_index].update(updates)
            with self.subTest(updates=updates), self.assertRaises(speech_edit_v2.SpeechEditV2Error):
                speech_edit_v2._normalize_video_use_words(case, 17.0)

    def test_pcm_edge_trim_preserves_protected_group_but_trims_other_words(self) -> None:
        rate = 16000
        samples = array("h", [6000] * int(0.3 * rate) + [0] * int(1.1 * rate))
        samples.extend(array("h", [6000] * int(0.2 * rate) + [0] * int(1.1 * rate)))
        words = [
            speech_edit_v2.transcribe.Word("到手", 0.10, 1.40),
            speech_edit_v2.transcribe.Word("原话", 1.40, 2.70),
        ]
        derived, adjustments = speech_edit_v2._derive_pcm_edge_trimmed_words(
            words, rate, samples, protected_word_indices=frozenset({0}),
        )
        self.assertEqual(derived[0], words[0])
        self.assertAlmostEqual(derived[1].end, 1.68, delta=1 / rate)
        self.assertEqual([item["word_index"] for item in adjustments], [1])

    def test_video_use_event_bridged_zero_word_keeps_next_word_independent(self) -> None:
        payload = {"words": [
            {"type": "word", "text": "裸", "start": 20.72, "end": 20.80, "speaker_id": "speaker_0"},
            {"type": "word", "text": "辞", "start": 20.98, "end": 20.98, "speaker_id": "speaker_0"},
            {"type": "spacing", "text": " ", "start": 20.98, "end": 20.98, "speaker_id": "speaker_0"},
            {"type": "audio_event", "text": "[拍桌子]", "start": 20.98, "end": 21.20, "speaker_id": "speaker_0"},
            {"type": "word", "text": "，", "start": 21.30, "end": 21.30, "speaker_id": "speaker_0"},
            {"type": "word", "text": "它", "start": 22.20, "end": 22.32, "speaker_id": "speaker_0"},
        ]}
        original = copy.deepcopy(payload)
        groups = []
        words, merged = speech_edit_v2._normalize_video_use_words(payload, 23.0, protected_groups=groups)
        self.assertEqual([(word.text, word.start, word.end) for word in words], [
            ("裸辞 ，", 20.72, 22.20), ("它", 22.20, 22.32),
        ])
        self.assertEqual(merged, 2)
        self.assertEqual(payload, original)
        self.assertEqual(groups[0]["raw_event_indices"], [0, 1, 2, 3, 4])
        self.assertEqual(groups[0]["zero_duration_event_index"], 1)
        self.assertEqual(groups[0]["raw_zero_duration_time"], 20.98)
        self.assertEqual(groups[0]["left_anchor"]["event_index"], 0)
        self.assertEqual(groups[0]["right_anchor"]["event_index"], 5)
        self.assertEqual(groups[0]["interval"], {"start": 20.72, "end": 22.20})
        self.assertEqual(groups[0]["end_semantics"], "conservative_protection_limit_not_speech_end")
        self.assertEqual(groups[0]["risk"], "unknown_internal_word_boundary")

        cases = []
        for index, updates in (
            (0, {"text": "裸。"}), (4, {"text": "。"}),
            (1, {"speaker_id": "speaker_1"}), (3, {"speaker_id": "speaker_1"}),
            (5, {"speaker_id": "speaker_1"}), (5, {"start": 23.0, "end": 23.1}),
        ):
            case = copy.deepcopy(payload)
            case["words"][index].update(updates)
            cases.append(case)
        extra_zero = copy.deepcopy(payload)
        extra_zero["words"].insert(5, {"type": "word", "text": "啊", "start": 21.5, "end": 21.5,
                                       "speaker_id": "speaker_0"})
        cases.append(extra_zero)
        chained = copy.deepcopy(payload)
        chained["words"][:1] = [
            {"type": "word", "text": "想", "start": 20.3, "end": 20.5, "speaker_id": "speaker_0"},
            {"type": "word", "text": "要", "start": 20.6, "end": 20.6, "speaker_id": "speaker_0"},
            payload["words"][0],
        ]
        cases.append(chained)
        for case in cases:
            with self.subTest(case=case):
                with self.assertRaises(speech_edit_v2.SpeechEditV2Error):
                    speech_edit_v2._normalize_video_use_words(case, 25.0)

    def test_zero_duration_lexical_events_require_audio_review_even_with_internal_cuts(self) -> None:
        raw = {"words": [
            {"type": "word", "text": "热", "start": 21.74, "end": 21.90},
            {"type": "word", "text": "闹", "start": 21.90, "end": 21.90},
            {"type": "word", "text": "，", "start": 22.02, "end": 22.50},
            {"type": "word", "text": "事", "start": 22.50, "end": 22.70},
            {"type": "word", "text": "AI", "start": 43.94, "end": 44.26},
            {"type": "word", "text": "啊", "start": 44.26, "end": 44.26},
            {"type": "word", "text": "，", "start": 44.50, "end": 44.50},
            {"type": "word", "text": "别", "start": 47.20, "end": 47.42},
            {"type": "word", "text": "自", "start": 63.36, "end": 63.52, "speaker_id": "speaker_0"},
            {"type": "word", "text": "己", "start": 63.54, "end": 63.54, "speaker_id": "speaker_0"},
            {"type": "word", "text": "走", "start": 63.70, "end": 63.86, "speaker_id": "speaker_0"},
        ]}
        original = copy.deepcopy(raw)
        words, _ = speech_edit_v2._normalize_video_use_words(raw, 70.0)
        words = [vars(word) for word in words]
        plan = {"segments": [{"action": "keep", "word_start": 0, "word_end": len(words),
                              "source_start": 21.74, "source_end": 63.86,
                              "original_sentence": "".join(word["text"] for word in words),
                              "breathing_padding": {"before": 0, "after": 0}}],
                "reviewed_cut_ranges": [{"source_start": 63.53, "source_end": 63.69}]}
        candidates = speech_edit_v2._zero_duration_lexical_candidates(raw, plan, 70.0)
        self.assertEqual([c["text"] for c in candidates], ["闹", "啊", "己"])
        self.assertAlmostEqual(candidates[0]["audition_range"]["source_start"], 21.39)
        self.assertAlmostEqual(candidates[0]["audition_range"]["source_end"], 23.05)
        self.assertTrue(all(c["evidence"] == "zero_duration_lexical_event_has_unknown_audio_boundary" for c in candidates))
        with self.assertRaises(speech_edit_v2.SpeechEditV2Error):
            speech_edit_v2._validate_cleanup_resolutions(candidates, [])
        self.assertEqual(raw, original)


class WordTimingReviewTests(unittest.TestCase):
    def setUp(self) -> None:
        from types import SimpleNamespace

        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.result = self.root / "scribe.json"
        self.raw = {"words": [
            {"type": "word", "text": text, "start": start, "end": end,
             "speaker_id": "speaker_0"}
            for text, start, end in (
                ("给", 30.04, 30.18), ("你", 30.36, 30.36),
                ("讲", 30.36, 30.36), ("个", 30.36, 30.48),
                ("到", 47.14, 47.16), ("手", 47.30, 47.30),
                ("直", 47.98, 48.14), ("好", 65.08, 65.14),
                ("好", 67.2, 67.2), ("好在", 68.38, 68.54),
            )
        ]}
        contract_artifacts.write_json_artifact(self.result, self.raw)
        self.entrypoint = self.root / "transcribe.py"
        self.job = SimpleNamespace(inputs={"video": {"sha256": "a" * 64}})
        self.invocation = {
            "entrypoint": str(self.entrypoint), "exit_code": 0,
            "source_sha256": "a" * 64,
            "result_sha256": contract_artifacts.sha256_file(self.result),
        }
        self.review = {
            "source_sha256": self.invocation["source_sha256"],
            "result_sha256": self.invocation["result_sha256"],
            "event_index": 8, "text": "好", "start": 67.162, "end": 67.423,
        }

    def test_local_review_keeps_raw_and_other_zero_word_protections(self) -> None:
        original = self.result.read_bytes()
        with mock.patch.object(speech_edit_v2, "_video_use_entrypoint", return_value=self.entrypoint):
            with self.assertRaisesRegex(speech_edit_v2.SpeechEditV2Error, "separated"):
                speech_edit_v2._transcribe_with_video_use(
                    self.job, self.result, self.invocation, 70.0,
                )
            words, runtime = speech_edit_v2._transcribe_with_video_use(
                self.job, self.result, self.invocation, 70.0,
                word_timing_review=self.review,
            )
        self.assertEqual([(word.text, word.start, word.end) for word in words], [
            ("给你讲", 30.04, 30.36), ("个", 30.36, 30.48),
            ("到手", 47.14, 47.98), ("直", 47.98, 48.14),
            ("好", 65.08, 65.14), ("好", 67.162, 67.423), ("好在", 68.38, 68.54),
        ])
        self.assertEqual(runtime["merged_zero_duration_events"], 3)
        self.assertEqual([group["raw_event_indices"]
                          for group in runtime["protected_zero_duration_groups"]], [[0, 1, 2], [4, 5]])
        self.assertEqual(runtime["word_timing_review"], {
            **self.review, "source": "local_pcm_review", "raw_event": self.raw["words"][8],
            "raw_scribe_unchanged": True,
        })
        self.assertEqual(self.result.read_bytes(), original)

    def test_local_review_rejects_wrong_binding_event_and_interval(self) -> None:
        invalid = [
            {**self.review, key: value}
            for key, value in (
                ("source_sha256", "b" * 64), ("result_sha256", "c" * 64),
                ("event_index", True), ("event_index", 10), ("event_index", 7),
                ("text", "坏"), ("start", 67.3), ("end", 67.1),
                ("start", 65.1), ("end", 68.4), ("start", float("nan")),
                ("end", float("inf")), ("start", True),
            )
        ]
        invalid.extend([{}, {**self.review, "unexpected": True}])
        with mock.patch.object(speech_edit_v2, "_video_use_entrypoint", return_value=self.entrypoint):
            for review in invalid:
                with self.subTest(review=review), self.assertRaises(speech_edit_v2.SpeechEditV2Error):
                    speech_edit_v2._transcribe_with_video_use(
                        self.job, self.result, self.invocation, 70.0, word_timing_review=review,
                    )


if __name__ == "__main__":
    unittest.main()


class DirectSpeechProductionTests(unittest.TestCase):
    def test_render_consumes_actual_cleanup_plan_without_listening_receipt(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            speech = root / '05-speech-cleanup'; speech.mkdir()
            source = root / 'source.mp4'; source.write_bytes(b'source')
            words = [{'text':'原话','start':0.0,'end':1.0}]
            plan = {'version':1,'segments':[{'action':'keep','word_start':0,'word_end':1,
                'source_start':0.0,'source_end':1.0,'original_sentence':'原话','cleaned_sentence':'原话',
                'reason':'保留原话','breathing_padding':{'before':0.0,'after':0.0}}]}
            contract_artifacts.write_json_artifact(speech / 'word-transcript.json', {'words':words})
            contract_artifacts.write_json_artifact(speech / 'cleanup-proposal.json', plan)
            job = SimpleNamespace(job_dir=root,stages={'speech_cleanup':{'status':'completed'}})
            with mock.patch.object(state,'require_runnable'), \
                 mock.patch.object(speech_edit_v2,'_input',return_value=source), \
                 mock.patch.object(speech_edit_v2,'_inspect',return_value={'video':{'duration':1.0}}), \
                 mock.patch.object(speech_edit_v2,'cleanup_check_candidates',side_effect=AssertionError('no listening gate')), \
                 mock.patch.object(speech_edit_v2.subprocess,'run') as render, \
                 mock.patch.object(speech_edit_v2,'_publish') as publish:
                result = speech_edit_v2.render_edit(job)
            render.assert_called_once()
            publish.assert_called_once()
            self.assertEqual(result, root / '06-edit-structure/edited-aroll.mp4')
            staged = publish.call_args.args[1]
            actual = contract_artifacts.read_json_artifact(staged / 'edit-plan.json')
            self.assertEqual(actual['cleanup_proposal'], plan)
            timeline = contract_artifacts.read_json_artifact(staged / 'timeline-map.json')
            self.assertEqual(timeline['output_duration'], 1.0)
            self.assertFalse((root / 'manifests').exists())
