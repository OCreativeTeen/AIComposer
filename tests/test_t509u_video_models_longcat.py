"""Unit tests for t509u: 「视频模型」 (MiniMax FastH3 / LTX / LongCat) selector & LongCat workflow."""
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

from PIL import Image

import config
import config_prompt
from utility import longcat_video as lc
from utility import ltx25_video as ltx
from utility import minimax_dual as mmd
from utility import sd_image_processor as sdp


class VideoModelConfigAndFastH3Test(unittest.TestCase):
    def test_minimax_always_fasth3(self):
        self.assertEqual(sdp.normalize_h3_workflow("r2v_pika6"), "r2v_fast8")
        self.assertEqual(sdp.normalize_h3_workflow("r2v_fast8"), "r2v_fast8")
        self.assertEqual(sdp.normalize_h3_workflow("i2v"), "r2v_fast8")
        self.assertEqual(sdp.normalize_h3_workflow(""), "r2v_fast8")
        self.assertEqual(sdp.minimax_workflow_for("r2v_pika6"), sdp.MINIMAX_H3_FAST8_WORKFLOW)
        self.assertEqual(sdp.minimax_workflow_for(""), sdp.MINIMAX_H3_FAST8_WORKFLOW)

    def test_video_model_options_and_defaults(self):
        self.assertEqual(
            config.VIDEO_MODEL_OPTIONS,
            (("minimax", "MiniMax H3"), ("infinitetalk", "InfiniteTalk"), ("ltx", "LTX"), ("longcat", "LongCat")),
        )
        self.assertEqual(config.default_video_model("talk"), "ltx")
        for k in ("speak", "bg", "still", "story_link", "story_chain", "story_fit", ""):
            self.assertEqual(config.default_video_model(k), "minimax")
        self.assertEqual(config.normalize_video_model("r2v_pika6", video_kind="bg"), "minimax")
        self.assertEqual(config.normalize_video_model("longcat", video_kind="talk"), "longcat")
        self.assertEqual(config.normalize_video_model("minimax", video_kind="talk"), "minimax")
        self.assertEqual(config.normalize_video_model("", video_kind="talk"), "ltx")


class VideoModelRoutingAndLockTest(unittest.TestCase):
    def test_routing_follows_video_model_not_video_kind(self):
        self.assertEqual(mmd.job_video_model({"video_kind": "talk", "video_model": "minimax"}), "minimax")
        self.assertEqual(mmd.job_video_model({"video_kind": "bg", "video_model": "ltx"}), "ltx")
        self.assertEqual(mmd.job_video_model({"video_kind": "story_chain", "video_model": "longcat"}), "longcat")
        self.assertEqual(mmd.job_video_model({"video_kind": "talk"}), "ltx")

        with mock.patch("utility.longcat_video.generate_longcat_video", return_value="/tmp/lc.mp4") as m_lc:
            out = mmd.minimax_generate(
                "prompt", "img.png", ["img.png"],
                {"video_kind": "talk", "video_model": "longcat", "scene_audio": "a.wav", "orientation": "landscape"},
                dest_dir=tempfile.gettempdir(), backend="minimax_5070ti",
            )
            self.assertEqual(out, "/tmp/lc.mp4")
            self.assertTrue(m_lc.called)
            self.assertEqual(m_lc.call_args.kwargs["video_kind"], "talk")

        with mock.patch("utility.ltx25_video.generate_ltx25_video", return_value="/tmp/ltx.mp4") as m_ltx:
            out = mmd.minimax_generate(
                "prompt", "img.png", ["img.png"],
                {"video_kind": "bg", "video_model": "ltx", "scene_audio": "a.wav", "video_cap_seconds": 10.125},
                dest_dir=tempfile.gettempdir(), backend="minimax_5070ti",
            )
            self.assertEqual(out, "/tmp/ltx.mp4")
            self.assertEqual(m_ltx.call_args.kwargs["video_kind"], "bg")
            self.assertEqual(m_ltx.call_args.kwargs["cap_seconds"], 10.125)

    def test_ltx_and_longcat_share_single_gpu_lock(self):
        self.assertIs(ltx._ASUS_AI_GPU_LOCK, ltx._LTX25_LOCK)
        active = {"n": 0, "max": 0}
        guard = threading.Lock()

        def worker():
            with ltx._ASUS_AI_GPU_LOCK:
                with guard:
                    active["n"] += 1
                    active["max"] = max(active["max"], active["n"])
                time.sleep(0.08)
                with guard:
                    active["n"] -= 1

        ts = [threading.Thread(target=worker) for _ in range(4)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(active["max"], 1)

    def test_no_audio_raises_clear_error_for_ltx_and_longcat(self):
        with tempfile.TemporaryDirectory() as td:
            img = os.path.join(td, "first.png")
            Image.new("RGB", (64, 36), (80, 90, 100)).save(img)
            with self.assertRaises(ValueError) as e1:
                ltx.generate_ltx25_video(img, "", "prompt")
            self.assertIn("音频", str(e1.exception))
            with self.assertRaises(ValueError) as e2:
                lc.generate_longcat_video(img, "", "prompt")
            self.assertIn("音频", str(e2.exception))


class LongCatWorkflowAndPromptsTest(unittest.TestCase):
    def test_installed_longcat_workflow_loads_and_populates(self):
        wf = lc.load_longcat_workflow()
        expected_nodes = {
            "2": "LongCatAvatarModelLoader",
            "3": "CLIPLoader",
            "4": "CLIPTextEncode",
            "5": "VAELoader",
            "6": "LoadImage",
            "7": "LoadAudio",
            "8": "AudioEncoderLoader",
            "9": "LongCatAvatarAudioEncode",
            "10": "LongCatAvatarVideo",
            "11": "SaveVideo",
            "12": "easy cleanGpuUsed",
            "13": "GetVideoComponents",
            "14": "RTXVideoSuperResolution",
            "15": "CreateVideo",
        }
        for nid, cls in expected_nodes.items():
            self.assertEqual(wf[nid]["class_type"], cls, nid)

        for orient, exp_dim in (("landscape", (832, 480, 1920, 1080)), ("portrait", (480, 832, 1080, 1920))):
            w, h, ow, oh = lc.longcat_dimensions(orient)
            self.assertEqual((w, h, ow, oh), exp_dim)
            built = lc.build_longcat_workflow(
                wf, image_name="f.png", audio_name="a.wav", prompt="test",
                width=w, height=h, out_w=ow, out_h=oh, seed=77, max_segments=0,
                filename_prefix="longcat16_run/test", video_kind="talk",
            )
            self.assertEqual(built["6"]["inputs"]["image"], "f.png")
            self.assertEqual(built["7"]["inputs"]["audio"], "a.wav")
            self.assertEqual(built["10"]["inputs"]["width"], w)
            self.assertEqual(built["10"]["inputs"]["height"], h)
            self.assertEqual(built["10"]["inputs"]["seed"], 77)
            self.assertEqual(built["10"]["inputs"]["max_segments"], 0)
            self.assertEqual(built["14"]["inputs"]["resize_type.width"], ow)
            self.assertEqual(built["14"]["inputs"]["resize_type.height"], oh)

    def test_prompts_by_video_kind(self):
        self.assertEqual(ltx.build_locked_ltx25_prompt("noise", video_kind="talk"), ltx.LTX25_LOCKED_PROMPT)
        self.assertIn("lip-sync", lc.build_longcat_prompt_text("noise", video_kind="talk"))
        bg_ltx = ltx.build_locked_ltx25_prompt("noise", video_kind="bg")
        bg_lc = lc.build_longcat_prompt_text("noise", video_kind="still")
        self.assertIn("closed lips", bg_ltx)
        self.assertNotIn("lip-sync", bg_ltx)
        self.assertIn("closed lips", bg_lc)
        self.assertNotIn("lip-sync", bg_lc)
        self.assertFalse(config_prompt.import_should_dub({"video_speech_speed": {"longcat": True}}))

    def test_dialog_wiring_and_lf(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        dlg_path = os.path.join(root, "gui", "video_prompt_dialog.py")
        with open(dlg_path, "rb") as f:
            raw = f.read()
        self.assertNotIn(b"\r\n", raw)
        src = raw.decode("utf-8-sig")
        self.assertIn('text="视频模型"', src)
        self.assertNotIn('text="MiniMax 工作流"', src)
        self.assertIn("VIDEO_MODEL_OPTIONS", src)
        self.assertIn("video_model_by_kind", src)
        self.assertIn("LONGCAT_SERVER_KEY", src)
        self.assertIn("build_longcat_prompt_text", src)


class T509uReviewFixesTest(unittest.TestCase):
    """t509u review: no audio truncation, fixed prompts, scaled LongCat timeout, dialog gating."""

    LEAK = (
        "The others keep their lips closed. Do not add people who are not in the picture.\n"
        "<Picture 1> is the first frame. Exact speech: hello there my friend, how are you today"
    )

    def test_speak_and_story_prompts_use_fixed_templates_only(self):
        for kind in ("speak", "story_link", "story_chain", "story_fit"):
            self.assertEqual(ltx.build_locked_ltx25_prompt(self.LEAK, video_kind=kind), ltx.LTX25_LOCKED_PROMPT_ACT, kind)
            self.assertEqual(lc.build_longcat_prompt_text(self.LEAK, video_kind=kind), lc.LONGCAT_PROMPT_ACT, kind)
        for kind in ("bg", "still", "report", "city", "site"):
            self.assertEqual(ltx.build_locked_ltx25_prompt(self.LEAK, video_kind=kind), ltx.LTX25_LOCKED_PROMPT_BG, kind)
            self.assertEqual(lc.build_longcat_prompt_text(self.LEAK, video_kind=kind), lc.LONGCAT_PROMPT_BG, kind)
        self.assertEqual(ltx.build_locked_ltx25_prompt(self.LEAK, video_kind="talk"), ltx.LTX25_LOCKED_PROMPT)
        self.assertEqual(lc.build_longcat_prompt_text(self.LEAK, video_kind="talk"), lc.LONGCAT_PROMPT_TALK)

    def test_ltx_cap_is_per_segment_maximum_and_keeps_full_audio(self):
        from tests.test_t503u_ltx25_video import _make_synthetic_mp4, _make_wav

        with tempfile.TemporaryDirectory() as td:
            img = os.path.join(td, "first.png")
            Image.new("RGB", (64, 36), (90, 100, 110)).save(img)
            aud = _make_wav(os.path.join(td, "a.wav"), seconds=3.0)
            out = os.path.join(td, "out.mp4")
            calls = []

            def runner(**kw):
                calls.append(dict(kw))
                return _make_synthetic_mp4(kw["output_path"], kw["length"], kw["fps"], 128, 72)

            ltx.generate_ltx25_video(
                image_path=img, audio_path=aud, prompt="p", output_path=out, fps=24,
                video_kind="bg", cap_seconds=1.5, segment_runner=runner,
            )
            # 3.0 s audio with a 1.5 s cap -> 2 chained segments, not a 1.5 s truncation
            self.assertEqual(len(calls), 2)
            for c in calls:
                self.assertLessEqual(c["length"] / 24.0, 1.5 + 8 / 24.0)
            self.assertAlmostEqual(ltx.probe_audio_duration(out), 3.0, delta=0.15)

    def test_ltx_talk_keeps_30s_segment_limit_without_cap(self):
        p = ltx.plan_ltx25_segments(45.4, max_seconds=min(ltx.LTX25_MAX_SECONDS, 10.125))
        self.assertEqual(p["parts"], 5)
        self.assertLessEqual(p["approx_part_seconds"], 10.125)

    def test_longcat_never_truncates_audio_and_scales_timeout(self):
        with tempfile.TemporaryDirectory() as td:
            img = os.path.join(td, "first.png")
            Image.new("RGB", (64, 36), (90, 100, 110)).save(img)
            aud = os.path.join(td, "a.wav")
            open(aud, "wb").write(b"RIFF")
            seen = {}

            def runner(**kw):
                seen.update(kw)
                return kw["output_path"]

            with mock.patch.object(ltx, "probe_audio_duration", return_value=40.0):
                lc.generate_longcat_video(
                    img, aud, "p", output_path=os.path.join(td, "o.mp4"),
                    video_kind="bg", cap_seconds=10.125, job_runner=runner,
                )
            self.assertEqual(seen["audio_path"], aud)
            self.assertEqual(seen["max_segments"], 0)
            self.assertEqual(seen["timeout_s"], lc.longcat_timeout_seconds(40.0))

    def test_longcat_timeout_scaling(self):
        self.assertEqual(lc.longcat_timeout_seconds(6.0), 2400.0)
        self.assertAlmostEqual(lc.longcat_timeout_seconds(45.4), 900.0 + 120.0 * 45.4)
        self.assertAlmostEqual(lc.longcat_timeout_seconds(60.0), 900.0 + 120.0 * 60.0)
        self.assertGreater(lc.longcat_timeout_seconds(120.0), lc.longcat_timeout_seconds(60.0))
        # generous vs the asus-ai trial (~39 s runtime per second of audio at worst)
        for d in (6.0, 45.4, 90.0, 180.0):
            self.assertGreaterEqual(lc.longcat_timeout_seconds(d), 3 * 39.0 * d)

    def test_dialog_review_wiring(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "gui", "video_prompt_dialog.py"), encoding="utf-8-sig") as f:
            src = f.read()
        # 5: initial model only from video_model_by_kind
        self.assertIn('_init_model = _model_by_kind.get(_init_kind0) or _cfg_prefs.default_video_model(_init_kind0)', src)
        self.assertNotIn('_sv.get("video_model")', src)
        # 3: segmented single submit gated on the MiniMax backend
        self.assertIn('if (_cfg_prefs.is_minimax(selected(backend_var)) and _vm_now not in ("ltx", "longcat", "infinitetalk", "infinitetalk_4")', src)
        # 2: story paths bypassed for LTX / LongCat
        self.assertIn("if story_on and isinstance(live_scene, dict) and _use_asus_model:", src)
        self.assertIn('_link_episode = _dual and _ep_kind == "story_link" and not _ep_asus', src)
        self.assertIn("and not _ep_asus\n        )", src)
        # 1: no truncation of the audio for non-talk LTX / LongCat
        self.assertNotIn("min(_clip_audio_seconds, _mm_cap_seconds)", src)
        with open(os.path.join(root, "utility", "longcat_video.py"), encoding="utf-8") as f:
            self.assertNotIn("capped.wav", f.read())
        with open(os.path.join(root, "utility", "ltx25_video.py"), encoding="utf-8") as f:
            self.assertNotIn("dur = _cap", f.read())


if __name__ == "__main__":
    unittest.main()
