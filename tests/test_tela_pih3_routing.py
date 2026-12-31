"""2026-12-31: MiniMax Tela PI-H3 1.5 / FastH3 自动分流单元测试。"""
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from utility import minimax_dual as mmd  # noqa: E402
from utility import tela_video as tv  # noqa: E402


class TelaPiH3DecisionTest(unittest.TestCase):
    def test_no_speech_uses_pih3(self):
        prompt = (
            "integrated_multimodal_description: [Shot 1] Wide shot of a quiet forest at dawn, mist drifting over pine trees.\n\n"
            "overall_soundscape: Gentle wind through leaves and distant birds.\n\n"
            "non_diegetic_music: Soft acoustic guitar."
        )
        self.assertFalse(tv.scene_needs_lipsync(prompt=prompt, audio_path="", extra={"audio_mode": "none", "video_kind": "action"}))
        self.assertEqual(tv.choose_tela_engine(prompt=prompt, audio_path="", extra={"audio_mode": "none"}), "pih3")

    def test_speech_audio_or_dialogue_uses_fasth3(self):
        self.assertTrue(tv.scene_needs_lipsync(prompt="calm scene", audio_path="scene.wav"))
        self.assertEqual(tv.choose_tela_engine(prompt="calm scene", extra={"scene_audio": "a.wav"}), "fasth3")
        self.assertEqual(tv.choose_tela_engine(prompt="calm scene", extra={"audio_mode": "talk"}), "fasth3")
        self.assertEqual(tv.choose_tela_engine(prompt="calm scene", extra={"audio_mode": "sing"}), "fasth3")
        self.assertEqual(tv.choose_tela_engine(prompt="calm scene", extra={"video_kind": "talk"}), "fasth3")
        self.assertEqual(tv.choose_tela_engine(prompt="[Shot 1] <d>[English] Hello world</d>"), "fasth3")

    def test_flag_disables_pih3(self):
        with mock.patch.object(config, "MINIMAX_TELA_PIH3_ENABLED", False):
            self.assertEqual(tv.choose_tela_engine(prompt="quiet sunset", audio_path="", extra={}), "fasth3")

    def test_prepare_pih3_prompt_strips_dialogue_and_portrait_lines(self):
        raw = (
            "No subtitles.\n"
            "- <Picture 2> is the portrait of Alice.\n"
            "- Reference image 3 is the portrait of Bob.\n"
            "[Shot 1] Alice walks across the courtyard. <d>[English] Hi there</d>\n\n"
            "overall_soundscape: Footsteps on stone.\n"
            "non_diegetic_music: Light piano."
        )
        out = tv.prepare_pih3_prompt(raw)
        self.assertNotIn("<d>", out)
        self.assertNotIn("Hi there", out)
        self.assertNotIn("is the portrait", out)
        self.assertIn("overall_soundscape: Footsteps on stone.", out)
        self.assertIn("non_diegetic_music: Light piano.", out)
        self.assertIn("Alice walks across the courtyard.", out)


class TelaPiH3PayloadTest(unittest.TestCase):
    def test_build_pih3_request_no_refs_no_audio(self):
        with tempfile.TemporaryDirectory() as d:
            p1 = os.path.join(d, "first.png")
            p2 = os.path.join(d, "last.png")
            Path(p1).write_bytes(b"PNG1")
            Path(p2).write_bytes(b"PNG2")
            body = tv.build_tela_pih3_request(
                prompt="sunset over ocean", frames=124, width=1344, height=768, seed=42,
                first_path=p1, last_path=p2,
            )
            self.assertEqual(body["engine"], "pih3")
            self.assertEqual(body["steps"], 4)
            self.assertEqual(body["shift"], "12/3")
            self.assertEqual(body["audio_mode"], "generate")
            self.assertEqual(body["size"], "1344x768")
            self.assertEqual(body["frames"], 124)
            self.assertEqual(body["first_frame"]["name"], "p1_scene.png")
            self.assertEqual(body["last_frame"]["name"], "p2_last.png")
            self.assertNotIn("refs", body)
            self.assertNotIn("pins", body)
            self.assertNotIn("audio", body)

    def test_speech_scene_dry_run_routes_to_fasth3_with_refs_and_audio(self):
        captured = {}

        class FakePostResp:
            status_code = 202
            def json(self):
                return {"id": "job123"}

        class FakeGetResp:
            def __init__(self, payload=None, content=b""):
                self._p = payload
                self._c = content
            def json(self):
                return self._p
            def raise_for_status(self):
                pass
            def iter_content(self, _n):
                yield self._c
            def __enter__(self):
                return self
            def __exit__(self, *a):
                pass

        def fake_post(url, json=None, timeout=None):
            captured["url"] = url
            captured["body"] = json
            return FakePostResp()

        def fake_get(url, stream=False, timeout=None):
            if url.endswith("/content"):
                return FakeGetResp(content=b"FAKE_MP4")
            return FakeGetResp(payload={"status": "done", "elapsed_s": 1.0})

        with tempfile.TemporaryDirectory() as d:
            p1 = os.path.join(d, "scene.png")
            p2 = os.path.join(d, "face.png")
            aud = os.path.join(d, "speech.wav")
            Path(p1).write_bytes(b"PNG1")
            Path(p2).write_bytes(b"PNG2")
            Path(aud).write_bytes(b"RIFF")
            out_mp4 = os.path.join(d, "out.mp4")

            with mock.patch.object(tv.requests, "post", fake_post), \
                    mock.patch.object(tv.requests, "get", fake_get), \
                    mock.patch.object(tv.requests, "delete"), \
                    mock.patch("utility.sd_image_processor.h3_audio_seconds", return_value=5.0), \
                    mock.patch("utility.sd_image_processor.minimax_audio_video_seconds", return_value=5.17), \
                    mock.patch.object(tv.subprocess, "run") as mock_sub:
                def fake_ffmpeg(cmd, check=True):
                    Path(cmd[-1]).write_bytes(b"WAVDATA")
                mock_sub.side_effect = fake_ffmpeg
                res = tv.generate_video_tela(
                    p1, "[Shot 1] <d>[English] Hello</d>", 5.17, 1344, 768,
                    output_path=out_mp4, server="http://192.168.1.36:8766", crop=False,
                    audio_path=aud, ref_image_paths=[p2],
                )
            self.assertEqual(res, out_mp4)
            self.assertNotIn("engine", captured["body"])
            self.assertEqual(captured["body"]["steps"], 8)
            self.assertEqual([r["name"] for r in captured["body"]["refs"]], ["p1_scene.png", "p2_portrait.png"])
            self.assertIsNotNone(captured["body"]["audio"])


class TelaPiH3PoolRoutingTest(unittest.TestCase):
    def test_allowed_engines_separates_pih3_and_fasth3_pools(self):
        info = {
            "minimax_tela_i12700": {"load": 0, "engines": {"fasth3", "pih3"}},
            "minimax_tela_amd5600": {"load": 0, "engines": {"fasth3"}},
            "minimax_tela_ai_acer": {"load": 0, "engines": {"fasth3", "pih3"}},
        }
        allowed = mmd.allowed_engines_for_servers(info)
        self.assertEqual(allowed["minimax_tela_i12700"], {"fasth3", "pih3"})
        self.assertEqual(allowed["minimax_tela_amd5600"], {"fasth3"})
        self.assertEqual(allowed["minimax_tela_ai_acer"], {"pih3"})

    def test_dual_runner_routes_mixed_pih3_and_fasth3_jobs(self):
        servers = ["minimax_tela_i12700", "minimax_tela_amd5600", "minimax_tela_ai_acer"]
        srv_engines = {
            "minimax_tela_i12700": {"fasth3", "pih3"},
            "minimax_tela_amd5600": {"fasth3"},
            "minimax_tela_ai_acer": {"pih3"},
        }
        seen = []
        lock = threading.Lock()
        done = threading.Event()
        box = {}

        def gen(job, key, status):
            with lock:
                seen.append((job["i"], job["engine"], key))
            time.sleep(0.02)
            return __file__

        r = mmd.DualRunner(
            servers, gen, lambda fn: fn(), lambda sc, p, cb: cb(True, ""),
            lambda m: None, lambda rows: (box.setdefault("rows", rows), done.set()),
            server_engines=srv_engines,
        )
        r.start()
        jobs = [
            {"i": 0, "label": "s0", "scene": {}, "server": "", "engine": "pih3"},
            {"i": 1, "label": "s1", "scene": {}, "server": "", "engine": "fasth3"},
            {"i": 2, "label": "s2", "scene": {}, "server": "", "engine": "pih3"},
            {"i": 3, "label": "s3", "scene": {}, "server": "", "engine": "fasth3"},
            {"i": 4, "label": "s4", "scene": {}, "server": "", "engine": "pih3"},
        ]
        for j in jobs:
            r.add(j)
        r.close()
        self.assertTrue(done.wait(10))
        rows = box["rows"]
        self.assertEqual([x["i"] for x in rows], [0, 1, 2, 3, 4])
        self.assertTrue(all(x["ok"] for x in rows), rows)
        for idx, eng, key in seen:
            self.assertIn(eng, srv_engines[key], f"job {idx} ({eng}) ran on wrong server {key}")
            if eng == "pih3":
                self.assertNotEqual(key, "minimax_tela_amd5600")
            if eng == "fasth3":
                self.assertNotEqual(key, "minimax_tela_ai_acer")


if __name__ == "__main__":
    unittest.main()
