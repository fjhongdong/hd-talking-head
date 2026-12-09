"""Regression coverage for grouping, persistent numbers, and current-media QA."""
from __future__ import annotations
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _env import PROJECT, SKILL
sys.path.insert(0, str(SKILL / 'scripts'))
import run_stage
from test_avatar_profile import avatar_fixture
from edit.hd.tools import avatar_profile as ap, contract_artifacts as ca
from edit.hd.tools import cli, storyboard, preview_v2 as preview, visual_confirmation as vc, visual_review as vr


def segment(sid, start, end, avatar=False, overlay=False):
    comp = {'presenter_mode': 'bottom_window' if avatar else 'full_frame'}
    if avatar:
        comp['avatar'] = avatar_fixture(frames=round((end-start)*24))
    return {'segment_id': sid, 'start': start, 'end': end,
            'visual_strategy': {'composition': comp, 'components': [{}] if overlay else []}}


class PlanningAndNumberTests(unittest.TestCase):
    def storyboard(self, opening="local", *, tail=False):
        speech = [{"text": "第一句。", "start": 0, "end": .8},
                  {"text": "第二句。", "start": 1, "end": 1.7}]
        payload = {"schema_version": 1, "opening": {"mode": opening}, "production": {},
                   "rows": [{"shot_id": str(i + 1), "number": 90,
                             "start_word": i, "end_word": i + 1, "quote": word["text"],
                             "scene_id": "seg-shared", "picture": "真人讲话", "screen": "正式字幕",
                             "audio": "原声", "depth": "真人与背景", "keywords": [], "rear_keywords": []}
                            for i, word in enumerate(speech)],
                   "scenes": [{"scene_id": "seg-shared", "mode": "aroll"}]}
        if tail:
            payload["tail"] = {"shot_id": "tail", "picture": "真人收稳", "screen": "无新增文字", "depth": "保持原景深"}
        return storyboard.compile_storyboard(payload, speech, body_frames=48).plan

    def test_full_storyboard_numbering_and_badges_share_real_rows(self):
        for opening in ("local", "video", "static", "none"):
            with self.subTest(opening=opening):
                plan = self.storyboard(opening, tail=True)
                rows = vc.approved_storyboard_numbered_rows(None, storyboard=plan)
                expected = ["opening", "1", "2", "tail"] if opening != "none" else ["1", "2", "tail"]
                self.assertEqual([row["row_id"] for row in rows], expected)
                self.assertEqual([row["number"] for row in rows], list(range(1, len(expected) + 1)))
                self.assertEqual([round(row["start"] * 24) for row in rows],
                                 [0, 24, 48, 65] if opening != "none" else [0, 24, 41])
                self.assertTrue(all(row["start"] < row["end"] for row in rows))
                self.assertEqual(round(rows[-1]["end"] * 24), plan["duration_frames"])
                table = storyboard.markdown(plan, [], [], "无新增生成")
                labels = [line.split("|")[1].strip() for line in table.splitlines() if line.startswith("| ")][1:]
                self.assertEqual(labels, [f"{i:02d}" for i in range(1, len(expected) + 1)])
        plan = self.storyboard()
        self.assertEqual([row["number"] for row in plan["rows"]], [2, 3])
        self.assertEqual(len(plan["rows"]), 2)  # Trailing silence stays in the last spoken row.
        self.assertEqual(len({row["segment_id"] for row in plan["rows"]}), 1)

    def test_historical_storyboard_badges_keep_body_clock_and_speech_rows(self):
        plan = self.storyboard(tail=True)
        plan.pop("shot_numbering")
        for i, row in enumerate(plan["rows"], 1):
            row["number"] = i
        rows = vc.approved_storyboard_numbered_rows(None, storyboard=plan)
        self.assertEqual([(r["row_id"], r["number"], r["start"], r["end"]) for r in rows],
                         [("1", 1, 0, 1), ("2", 2, 1, 41/24)])
        self.assertNotEqual(preview._number_atlas([1]).tobytes(),
                            preview._number_atlas([1], min_digits=2).tobytes())

    def test_final_clock_badges_do_not_add_opening_offset_again(self):
        rows = vc.approved_storyboard_numbered_rows(None, storyboard=self.storyboard(tail=True))
        overlay = {"atlas": Path("number-badges.png"), "clock": "final", "rows": [
            {"start_frame": round(row["start"] * 24), "end_frame": round(row["end"] * 24)} for row in rows]}
        command = ["ffmpeg", "-i", "body.mp4", "-filter_complex", "[0:v]null[outv]", "-map", "0:a", "out.mp4"]
        actual = preview._with_number_overlay(command, overlay, {"body_offset_frames": 24})
        filters = actual[actual.index("-filter_complex") + 1]
        for start, end in ((0, 24), (24, 48), (48, 65), (65, 72)):
            self.assertIn(f"gte(n,{start})*lt(n,{end})", filters)
        self.assertEqual(actual[actual.index("-map") + 1], "0:a")

    def test_current_and_historical_badge_reports_reverify_their_own_clock_and_style(self):
        for current in (True, False):
            with self.subTest(current=current), tempfile.TemporaryDirectory() as tmp:
                plan = self.storyboard(tail=True)
                if not current:
                    plan.pop("shot_numbering")
                    for i, row in enumerate(plan["rows"], 1):
                        row["number"] = i
                root = Path(tmp)
                stage = root / "11-preview"
                stage.mkdir()
                rows = vc.approved_storyboard_numbered_rows(None, storyboard=plan)
                atlas = preview._write_number_atlas(stage / "number-badges.png",
                    [row["number"] for row in rows], min_digits=2 if current else 1)
                report = {"status": "completed", "scope": "technical", "evidence": [],
                          "number_badges": True,
                          "number_badge_layout": storyboard.SHOT_NUMBERING if current else "stacked-v1",
                          "number_badge_atlas_sha256": ca.sha256_file(atlas),
                          "storyboard_plan_sha256": ca.sha256_json(plan), "storyboard_transitions": [],
                          "number_badge_schedule": [
                              {"row_id": row["row_id"], "number": row["number"], "slot": 0,
                               "start_frame": round(row["start"] * 24) + (0 if current else 24),
                               "end_frame": round(row["end"] * 24) + (0 if current else 24)} for row in rows]}
                report["qa_report_sha256"] = ca.sha256_json(report)
                ca.write_json_artifact(stage / "qa-report.json", report)
                ca.write_json_artifact(stage / "source-manifest.json", {})
                (stage / "review.mp4").write_bytes(b"fixture media identity")
                direction = root / "07-visual-direction"
                direction.mkdir()
                ca.write_json_artifact(direction / "visual-plan.json", {"segments": []})
                def records(directory):
                    return [{"path": str(path.relative_to(root)), "sha256": ca.sha256_file(path),
                             "bytes": path.stat().st_size} for path in directory.iterdir()]
                job = SimpleNamespace(job_dir=root, stages={
                    "preview": {"status": "ready", "artifacts": records(stage)},
                    "visual_direction": {"status": "completed", "artifacts": records(direction)}})
                with mock.patch.object(vc, "load_approved_storyboard", return_value=plan), \
                     mock.patch.object(preview, "validate_preview_opening", return_value={"body_offset_frames": 24}):
                    self.assertEqual(preview._validate_published_preview_inventory(job, report), plan)
                    report["number_badge_schedule"][0]["start_frame"] += 1
                    report.pop("qa_report_sha256")
                    report["qa_report_sha256"] = ca.sha256_json(report)
                    with self.assertRaisesRegex(preview.PreviewV2Error, "schedule differs"):
                        preview._validate_published_preview_inventory(job, report)

    def test_revision_uses_displayed_number_before_numeric_stable_id(self):
        plan = self.storyboard(tail=True)
        job = SimpleNamespace()
        with mock.patch.object(cli, "load_job", return_value=job), \
             mock.patch.object(vc, "load_approved_storyboard", return_value=plan), \
             mock.patch.object(cli, "_summary", return_value={}), \
             mock.patch.object(cli, "revise") as revise:
            args = SimpleNamespace(job="fixture", artifact_scope=[], shot=["02", "3", "04"],
                                   stage="visual_assets", reason="fixture revision")
            cli._revise(args)
            revise.assert_called_once_with(job, "visual_assets", args.reason, artifact_scope=("seg-shared",))
            args.shot = ["1"]
            with self.assertRaisesRegex(cli.WorkflowError, "no body scene"):
                cli._revise(args)
            args.stage = "preview"
            cli._revise(args)
            revise.assert_called_with(job, "preview", args.reason, artifact_scope=())
            args.shot = ["5"]
            with self.assertRaisesRegex(cli.WorkflowError, "unknown storyboard shot"):
                cli._revise(args)

    def test_default_groups_are_complete_and_omission_is_rejected(self):
        source = [segment('a',0,2), segment('b',2,3,True),
                  segment('c',3,4,True), segment('d',4,6)]
        planned = ap.plan_avatar_policy(source)['segments']
        first, last = [s['visual_strategy']['composition']['avatar'] for s in planned[1:3]]
        self.assertIn('entrance',first); self.assertTrue(first['continuation'])
        self.assertNotIn('entrance',last); self.assertIn('exit',last)
        self.assertNotIn('continuation',last)
        ap.validate_avatar_plan_policy(planned)
        self.assertNotIn('entrance',source[1]['visual_strategy']['composition']['avatar'])
        del first['entrance']
        with self.assertRaises(ValueError): ap.validate_avatar_plan_policy(planned)
        boundary = ap.plan_avatar_policy([segment('only',0,1,True)])['segments']
        self.assertFalse(any(k in boundary[0]['visual_strategy']['composition']['avatar']
                             for k in ('entrance','exit','continuation')))
        with self.assertRaises(ValueError):
            ap.plan_avatar_policy([segment('a',0,2),segment('tiny',2,2.5,True),segment('c',2.5,4)])

    def test_short_gap_stops_before_dependencies_and_freezing(self):
        draft = {'segments':[segment('left',0,1,True),segment('gap',1,1.5),segment('right',1.5,2.5,True)]}
        action = ap.plan_avatar_policy(draft['segments'])['actions'][0]
        self.assertEqual((action['left_segment_id'],action['target_start'],action['target_end']),('left',0,1.5))
        self.assertEqual(action['absorbed_segment_ids'],['gap'])
        with self.assertRaises(ValueError): ap.validate_avatar_plan_policy(draft['segments'])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root/'draft.json').write_text(json.dumps(draft))
            job=SimpleNamespace(job_dir=root)
            with mock.patch('edit.hd.tools.state.load_job',return_value=job), \
                 mock.patch.object(run_stage,'_summary',side_effect=lambda j,s,**kw:kw), \
                 mock.patch.object(run_stage,'prepare_visual_dependencies') as dependencies, \
                 mock.patch.object(vc,'prepare_visual_confirmation') as freeze:
                result=run_stage.run_visual_direction(root,PROJECT,Path('draft.json'),Path('treatment.json'))
            self.assertIs(result['prepared'],False)
            dependencies.assert_not_called();freeze.assert_not_called()
            self.assertFalse((root/'07-visual-confirmation').exists())
        protected=copy.deepcopy(draft['segments']);protected[1]['visual_strategy']['components']=[{}]
        protected[2]=segment('right',1.5,3.5,True)
        self.assertFalse(ap.plan_avatar_policy(protected)['actions'])
        complete=[segment('left',0,1,True),segment('cut1',1,1.25),segment('cut2',1.25,2.25),segment('right',2.25,4.25,True)]
        self.assertFalse(ap.plan_avatar_policy(complete)['actions'])

    def test_approved_numbering_survives_delete_and_reorder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'manifests').mkdir();job=SimpleNamespace(job_dir=root,job_id='job',revision=10)
            p=root/'proposal.json';ca.write_json_artifact(p,{'kind':vc.SCHEMA,'job_id':'job','job_dir':str(root),
                'numbering_scope_id':'current-scope',
                'rows':[{'row_id':'b'}],'numbering':{'a':1,'b':2,'retired':3}})
            ref={'path':'proposal.json','sha256':ca.sha256_file(p),'bytes':p.stat().st_size}
            receipt={'source_schema':vc.SCHEMA,'job_id':'job','job_dir':str(root),'stage':'visual_direction',
                     'authorized_by':'user','authorization_scope':'visual_plan_and_generation','revision':9,'source':ref}
            ca.write_json_artifact(root/'manifests/visual-authorization-r9.json',receipt)
            mapping=vc._prior_numbering(job,'current-scope')
            self.assertEqual([r['number'] for r in vc.number_visual_rows([{'row_id':'new'},{'row_id':'b'}],mapping)],[4,2])
            p.write_text('{}')
            with self.assertRaises(ValueError):vc._prior_numbering(job,'current-scope')
        with self.assertRaises(ValueError):vc.number_visual_rows([{'row_id':'a'}],{'a':1,'b':1})

    def test_badge_slots_follow_identity_and_half_open_time(self):
        rows=[{'row_id':'late','number':3,'start':1,'end':2},
              {'row_id':'early','number':1,'start':0,'end':1},
              {'row_id':'other','number':4,'start':0,'end':2}]
        slots=preview._number_badge_slots(rows)
        self.assertEqual(slots['early'],slots['late'])
        self.assertNotEqual(slots['early'],slots['other'])
        with self.assertRaises(preview.PreviewV2Error):
            preview._number_badge_slots([{'row_id':str(i),'number':i+1,'start':0,'end':1} for i in range(4)])
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            sparse=Path(tmp)/'sparse.png'; single=Path(tmp)/'single.png'
            preview._write_number_atlas(sparse,[1,3]);preview._write_number_atlas(single,[3])
            with Image.open(sparse) as a,Image.open(single) as b:
                self.assertEqual(a.crop((0,44,64,88)).tobytes(),b.tobytes())


class CurrentMediaReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.job=SimpleNamespace(job_dir=self.root,job_id='job',stages={})
        self.plan={'duration':4,'segments':[{'segment_id':'s','start':2,'end':4,
            'visual_intent':{'statement':'对应负责人和待办'},'shot_recipe':{'components':[
                {'component_id':'a','render_window':{'start_frame':0,'end_frame':24}},
                {'component_id':'b','render_window':{'start_frame':24,'end_frame':48}}]}}]}
        self.plan['visual_plan_sha256']=ca.sha256_json(self.plan)
        self.plan_ref=self.write('plan.json',self.plan)
        self.auth={'source':{'rows':[{'row_id':'s:a'},{'row_id':'s:b'}],
                             'visual_review_policy':vr.POLICY_VERSION},'mapping':{'final_v3':self.plan_ref}}
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(vc,'validate_visual_authorization',side_effect=lambda *a,**kw:self.auth).start()
        for stage,folder,name in [('visual_canary','08-visual-canary','canary-manifest.json'),
                                  ('visual_assets','09-visual-assets','asset-manifest.json')]:
            media=self.write(folder+'/segments/s/segment.mp4',b'synthetic media identity')
            manifest={'visual_plan_sha256':self.plan['visual_plan_sha256'],'segment_ids':['s'],
                      'segments':[{'segment_id':'s','video_path':str(self.root/media['path']),
                                   'video_sha256':media['sha256'],'video_bytes':media['bytes']}]}
            m=self.write(folder+'/'+name,manifest)
            self.job.stages[stage]={'artifacts':[media,m]}
        media=self.write('11-preview/review.mp4',b'synthetic preview identity')
        opening=self.write('11-preview/opening-manifest.json',{'body_offset_frames':6,'total_frames':102,
                                                             'preview_sha256':media['sha256']})
        self.job.stages['preview']={'artifacts':[media,opening]}

    def write(self,path,value):
        p=self.root/path;p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(value) if isinstance(value,bytes) else p.write_text(json.dumps(value))
        return {'path':path,'sha256':ca.sha256_file(p),'bytes':p.stat().st_size}

    def review(self,stage):
        expected=vr.expected_observations(self.job,stage)
        return {'visual_review':{'policy_version':expected['policy_version'],'stage':stage,'plan_ref':expected['plan_ref'],
            'observations':[{'row_id':r['row_id'],'media_ref':r['media_ref'],'playback_window':r['window'],
                'conclusion':'synthetic fixture observation, not a watched production video',
                'design_review': {'verdict': 'pass',
                    'composition': 'Synthetic subject and label share a clear focal area.',
                    'typography': 'Synthetic primary label is distinct from secondary text.',
                    'finish': 'Synthetic flat surfaces and fine lines use one visual language.',
                    'focus': 'Synthetic state change stays on the current object.'},
                'size_position_clear':True,'unobstructed':True,'semantics_clear':True}
                for r in expected['observations']]}}

    def test_new_policy_requires_design_observations_and_refuses_unfinished_design(self):
        for stage in ('visual_canary','visual_assets','preview'):
            for field in ('composition','typography','finish','focus'):
                bad=self.review(stage)
                del bad['visual_review']['observations'][0]['design_review'][field]
                with self.subTest(stage=stage,missing=field), self.assertRaisesRegex(ValueError,'design review'):
                    vr.validate_stage_review(self.job,stage,bad)
            for verdict in ('revise','reselect'):
                bad=self.review(stage)
                bad['visual_review']['observations'][0]['design_review']['verdict']=verdict
                with self.subTest(stage=stage,verdict=verdict), self.assertRaisesRegex(ValueError,'design review'):
                    vr.validate_stage_review(self.job,stage,bad)
            vr.validate_stage_review(self.job,stage,self.review(stage))

    def test_frozen_v1_review_remains_read_only_and_cannot_downgrade_new_policy(self):
        old=self.review('preview')
        old['visual_review']['policy_version']='visual-review-v1'
        for row in old['visual_review']['observations']:
            row.pop('design_review')
        with self.assertRaises(ValueError):
            vr.validate_stage_review(self.job,'preview',old)
        self.auth['source']['visual_review_policy']='visual-review-v1'
        with self.assertRaisesRegex(ValueError,'read-only'):
            vr.validate_stage_review(self.job,'preview',old)
        self.job.stages['preview']['status']='approved'
        self.assertEqual(vr.validate_stage_review(self.job,'preview',old),old['visual_review'])

    def test_real_manifest_shape_and_current_component_clocks(self):
        for stage in ('visual_canary','visual_assets','preview'):
            expected=vr.expected_observations(self.job,stage)
            self.assertEqual([r['row_id'] for r in expected['observations']],['s:a','s:b'])
            self.assertEqual(expected['observations'][0]['window'],[2.25,3.25] if stage=='preview' else [0,1])
            vr.validate_stage_review(self.job,stage,self.review(stage))
        bad=self.review('preview');bad['visual_review']['observations'].pop()
        with self.assertRaises(ValueError):vr.validate_stage_review(self.job,'preview',bad)
        bad=self.review('preview');bad['visual_review']['observations'][0]['playback_window']=[2.25,2.5]
        with self.assertRaises(ValueError):vr.validate_stage_review(self.job,'preview',bad)
        bad=self.review('preview');bad['visual_review']['observations'][0]['playback_window']=[True,float('inf')]
        with self.assertRaises(ValueError):vr.validate_stage_review(self.job,'preview',bad)

    def test_delivery_runs_without_optional_preview_review_and_explicit_review_stays_bound(self):
        with self.assertRaises(ValueError):vr.require_preview_review(self.job)
        from edit.hd.tools import qa_delivery_v2
        from edit.hd.tests.test_qa_delivery import SemanticSourceDeliveryTests
        with tempfile.TemporaryDirectory() as temp:
            job = SemanticSourceDeliveryTests()._persisted_job(Path(temp), attribution_required=False)
            delivery = qa_delivery_v2.prepare_delivery_v2(job)
            self.assertTrue(delivery.directory.joinpath('final.mp4').is_file())
            self.assertFalse(list((job.job_dir / 'manifests').glob('local-qa-preview-r*.json')))
        receipt=self.review('preview')|{'job_id':'job','job_dir':str(self.root),'stage':'preview',
            'reviewed_by':'host','passed':True,'artifacts':self.job.stages['preview']['artifacts']}
        self.write('manifests/local-qa-preview-r10.json',receipt)
        vr.require_preview_review(self.job)
        old=self.review('preview')
        new=self.write('11-preview/review.mp4',b'changed synthetic media')
        self.job.stages['preview']['artifacts'][0]=new
        with self.assertRaises(ValueError):vr.validate_stage_review(self.job,'preview',old)
        self.auth['source'].pop('visual_review_policy')
        self.assertEqual(vr.expected_observations(self.job,'preview')['status'],'not_applicable')
        vr.require_preview_review(self.job)
