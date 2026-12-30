"""t516u offline tests: InfiniteTalk 6-step (saved key) and 4-step options."""
import ast
import json
import os
import re
import tempfile
import textwrap
import unittest
from unittest import mock

from PIL import Image

import config
from utility import infinitetalk_video as it
from utility import minimax_dual as mmd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src():
    with open(os.path.join(ROOT, "gui", "video_prompt_dialog.py"), encoding="utf-8") as f:
        return f.read()


class InfiniteTalkFourStepTest(unittest.TestCase):
    def test_options_and_saved_preferences(self):
        self.assertEqual(
            [v for v, _ in config.VIDEO_MODEL_OPTIONS],
            ["minimax", "infinitetalk", "ltx", "longcat"],
        )
        self.assertEqual([l for _, l in config.VIDEO_MODEL_OPTIONS], ["MiniMax H3", "InfiniteTalk", "LTX", "LongCat"])
        for kind in ("talk", "speak", "still", "story_link", "story_chain", "story_fit"):
            self.assertEqual(config.normalize_video_model("infinitetalk", video_kind=kind), "infinitetalk")
            self.assertEqual(config.normalize_video_model("infinitetalk_4", video_kind=kind), "infinitetalk")
        self.assertEqual(config.default_video_model("talk"), "ltx")
        self.assertEqual(config.default_video_model("speak"), "minimax")

    def test_routing(self):
        self.assertEqual(mmd.job_video_model({"video_model": "infinitetalk_4"}), "infinitetalk_4")
        self.assertEqual(mmd.job_video_model({"video_model": "infinitetalk"}), "infinitetalk")
        self.assertEqual(mmd.job_video_model({}, config.INFINITETALK_4_SERVER_KEY), "infinitetalk_4")
        self.assertEqual(mmd.job_video_model({"use_infinitetalk": True, "infinitetalk_steps": 4}), "infinitetalk_4")
        self.assertEqual(mmd.job_video_model({"use_infinitetalk": True}), "infinitetalk")
        self.assertEqual(mmd.server_url(config.INFINITETALK_4_SERVER_KEY), mmd.server_url(config.INFINITETALK_SERVER_KEY))
        self.assertIn("4步", mmd.server_label(config.INFINITETALK_4_SERVER_KEY))

    def test_dispatch_passes_steps(self):
        for model, server, steps in (
            ("infinitetalk", config.INFINITETALK_SERVER_KEY, 6),
            ("infinitetalk_4", config.INFINITETALK_4_SERVER_KEY, 4),
            ("", config.INFINITETALK_4_SERVER_KEY, 4),
        ):
            with self.subTest(model=model, server=server):
                with mock.patch("utility.infinitetalk_video.generate_infinitetalk_video", return_value="o.mp4") as m:
                    mmd.minimax_generate(
                        "p", "img.png", ["img.png"],
                        {"video_model": model, "video_kind": "speak", "scene_audio": "a.wav"},
                        dest_dir=tempfile.gettempdir(), backend="minimax_5070ti",
                        status=lambda s: None, server_key=server,
                    )
                self.assertEqual(m.call_args.kwargs["steps"], steps)
        with self.assertRaises(ValueError):
            mmd.minimax_generate("p", "img.png", ["img.png"], {"video_model": "infinitetalk_4"},
                                 dest_dir=tempfile.gettempdir(), backend="minimax_5070ti", status=lambda s: None)

    def test_generated_graphs_differ_only_in_steps(self):
        # Other tests may reload utility.ltx25_video; patch the module this generator actually uses.
        ltx = it._ltx

        with tempfile.TemporaryDirectory() as td:
            img = os.path.join(td, "f.png")
            Image.new("RGB", (64, 36)).save(img)
            aud = os.path.join(td, "a.wav")
            with open(aud, "wb") as f:
                f.write(b"RIFF")
            seen = {}
            logs = {}
            for steps in (None, 6, 4):
                box = {}
                logs[steps] = []

                def runner(**kw):
                    box.update(kw)
                    return kw["output_path"]

                extra = {} if steps is None else {"steps": steps}
                with mock.patch.object(ltx, "probe_audio_duration", return_value=45.4):
                    it.generate_infinitetalk_video(img, aud, "p", output_path=os.path.join(td, "o.mp4"),
                                                   seed=42, job_runner=runner, status=logs[steps].append, **extra)
                seen[steps] = box
            for steps in (6, 4):
                self.assertEqual(
                    {v["inputs"]["steps"] for v in seen[steps]["workflow"].values() if v["class_type"] == "BasicScheduler"},
                    {steps},
                )
                self.assertTrue(any(f"{steps} 步" in m for m in logs[steps]))
                self.assertEqual(seen[steps]["timeout_s"], it.infinitetalk_timeout_seconds(45.4))
            for v in seen[4]["workflow"].values():
                if v["class_type"] == "WanInfiniteTalkToVideo":
                    self.assertEqual((v["inputs"]["width"], v["inputs"]["height"]), (832, 480))
            self.assertEqual(sum(v["class_type"] == "PathchSageAttentionKJ" for v in seen[4]["workflow"].values()), 1)
            self.assertEqual(
                {v["inputs"]["steps"] for v in seen[None]["workflow"].values() if v["class_type"] == "BasicScheduler"},
                {6},
            )

            def norm(wf):
                s = json.dumps(wf, sort_keys=True, ensure_ascii=False)
                return json.loads(re.sub(r"infinitetalk_(?:vsr_)?\d{8}_\d{6}_[0-9a-f]{6}", "X", s))

            a, b = norm(seen[6]["workflow"]), norm(seen[4]["workflow"])
            for v in b.values():
                if v["class_type"] == "BasicScheduler":
                    v["inputs"]["steps"] = 6
            self.assertEqual(a, b)
            with self.assertRaises(ValueError):
                it.generate_infinitetalk_video(img, aud, "p", steps=8, job_runner=lambda **kw: None)

    def test_saved_four_step_workflow(self):
        with open(os.path.join(ROOT, "workflow", config.INFINITETALK_4_WORKFLOW_FILE), encoding="utf-8") as f:
            saved = json.load(f)
        built = it.build_infinitetalk_workflow(
            image_name="first_frame.png", audio_name="scene_audio.wav",
            target_frames=it.plan_infinitetalk_windows(5.944)["target_frames"], steps=4,
        )
        self.assertEqual(saved, built)

    def test_dialog_model_list_uses_six_step_infinitetalk(self):
        src = _src()
        self.assertIn('("grok", "Grok"), ("gemini", "Gemini")', src)
        self.assertIn("VIDEO_MODEL_OPTIONS", src)
        self.assertNotIn("InfiniteTalk 4步", src)
        self.assertNotIn("InfiniteTalk 6步", src)
        self.assertEqual(
            [label for _, label in config.VIDEO_MODEL_OPTIONS],
            ["MiniMax H3", "InfiniteTalk", "LTX", "LongCat"],
        )

    def _exec_lines(self, src, marker_start, count_end, env):
        lines = src.splitlines()
        i = next(i for i, l in enumerate(lines) if marker_start in l)
        j = next(j for j in range(i, len(lines)) if count_end in lines[j])
        return lines, i, j

    def test_dialog_selection_and_servers(self):
        src = _src()
        lines = src.splitlines()
        tree = ast.parse(src)

        def find_if(test_text):
            for n in ast.walk(tree):
                if isinstance(n, ast.If) and ast.get_source_segment(src, n.test) == test_text:
                    return n
            raise AssertionError(test_text)

        for model, steps, server in (
            ("infinitetalk", 6, config.INFINITETALK_SERVER_KEY),
            ("infinitetalk_4", 4, config.INFINITETALK_4_SERVER_KEY),
        ):
            for backend_ok in (True, False):
                env = {
                    "_cfg_mm": config, "_selected_model": model,
                    "backend": "minimax_5070ti" if backend_ok else "grok",
                    "_use_ltx25": False, "_use_longcat": False,
                }
                block = [l for l in lines if re.match(r"\s*_(use_infinitetalk|it_steps|use_asus_model) =", l)]
                exec(textwrap.dedent("\n".join(block)), env)
                self.assertEqual(env["_use_infinitetalk"], backend_ok)
                self.assertEqual(env["_use_asus_model"], backend_ok)
                self.assertEqual(env["_it_steps"], steps)

            single = find_if('_vm_s in ("infinitetalk", "infinitetalk_4")')
            env = {"_vm_s": model, "state": {}, "_cfg_prefs": config}
            exec(compile(ast.fix_missing_locations(ast.Module(body=[ast.If(test=single.test, body=single.body, orelse=[])], type_ignores=[])), "<s>", "exec"), env)
            self.assertEqual(env["state"]["server"], server)

            batch = find_if('_batch_vmodel in ("infinitetalk", "infinitetalk_4")')
            env = {"_batch_vmodel": model, "_cfg_prefs": config}
            exec(compile(ast.fix_missing_locations(ast.Module(body=[batch.__class__(test=batch.test, body=batch.body, orelse=[])], type_ignores=[])), "<b>", "exec"), env)
            self.assertEqual(env["_servers"], [server])
            self.assertIn(f"{steps}步", env["_kind"])

        self.assertIn('extra["infinitetalk_steps"] = _it_steps', src)
        self.assertIn('_rec["infinitetalk_steps"] = _it_steps', src)
        self.assertLess(src.index('_rec["infinitetalk_steps"] = _it_steps'), src.index('record_scenes[0]["video_speech_speed"] = _rec'))


if __name__ == "__main__":
    unittest.main()
