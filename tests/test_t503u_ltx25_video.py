"""Unit tests for t503u: 192.168.1.185 -> ComfyUI LTX-2.5 for 配说话唱歌."""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

import numpy as np
from PIL import Image

import config
from utility import ltx25_video as ltx
from utility import minimax_check as mcheck
from utility import minimax_dual as mmd


def _make_wav(path: str, seconds: float, freq: float = 440.0, sr: int = 16000) -> str:
    n = int(round(seconds * sr))
    t = np.arange(n, dtype=np.float32) / sr
    samples = (np.sin(2.0 * np.pi * freq * t) * 16000.0).astype(np.int16)
    import wave

    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(samples.tobytes())
    return path


def _make_synthetic_mp4(path: str, n_frames: int, fps: int, w: int, h: int, blur_indices=None) -> str:
    blur_set = set(blur_indices or ())
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    with tempfile.TemporaryDirectory() as td:
        for i in range(n_frames):
            arr = np.full((h, w, 3), 120, dtype=np.uint8)
            if i not in blur_set:
                # High-frequency checkerboard pattern -> high Laplacian variance
                yy, xx = np.indices((h, w))
                checker = (((yy // 4) + (xx // 4) + i) % 2) * 200
                arr[..., 0] = checker.astype(np.uint8)
                arr[..., 1] = ((checker + 40) % 255).astype(np.uint8)
                arr[..., 2] = 60
            Image.fromarray(arr).save(os.path.join(td, f"f_{i:06d}.png"))
        subprocess.run(
            [
                ffmpeg, "-y", "-v", "error",
                "-framerate", str(fps),
                "-i", os.path.join(td, "f_%06d.png"),
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "12",
                path,
            ],
            check=True,
            capture_output=True,
        )
    return path


class ConfigAndHealthTest(unittest.TestCase):
    def test_185_removed_from_minimax_and_tela(self):
        for spec in config.MINIMAX_VARIANTS.values():
            self.assertNotIn("192.168.1.185", spec["url"])
        for spec in config.TELA_VARIANTS.values():
            self.assertNotIn("192.168.1.185", spec["url"])
        self.assertEqual(list(config.TELA_VARIANTS), ["minimax_tela_i12700", "minimax_tela_amd5600"])
        self.assertEqual(list(config.MINIMAX_VARIANTS), ["minimax_5070ti"])
        self.assertTrue(config.is_tela("minimax_tela"))
        self.assertNotIn("192.168.1.185", config.tela_variant("minimax_tela")["url"])
        self.assertNotIn("192.168.1.185", config.minimax_variant("minimax_5060")["url"])
        self.assertIn("192.168.1.185:8188", config.LTX25_COMFY_URL)

    def test_startup_check_reports_185_as_ltx25_comfyui(self):
        rows = mcheck.minimax_machines()
        by_host = {r["host"]: r for r in rows}
        self.assertEqual(sorted(by_host.keys()), ["192.168.1.102", "192.168.1.185", "192.168.1.36"])
        self.assertEqual(by_host["192.168.1.185"]["role"], "ltx25")
        self.assertEqual(by_host["192.168.1.185"]["tela_url"], "")
        self.assertIn("192.168.1.185:8188", by_host["192.168.1.185"]["comfy_url"])

        tela_called = []

        def fake_tela(url, timeout=3.0):
            tela_called.append(url)
            return {"ok": True, "busy": "", "queued": 0, "gpu_free_mb": 15000}

        with mock.patch("utility.minimax_check.ping_host", return_value=(True, 3)), \
             mock.patch("utility.minimax_check.tela_health", side_effect=fake_tela), \
             mock.patch("utility.minimax_check.comfy_queue_load", return_value=0):
            report = mcheck.check_minimax_machines()

        self.assertTrue(report["ready"])
        self.assertFalse(any("192.168.1.185" in u for u in tela_called))
        by_name = {r["name"]: r for r in report["machines"]}
        self.assertTrue(by_name["asus-ai"]["ok"])
        self.assertEqual(by_name["asus-ai"]["role"], "ltx25")
        self.assertEqual(by_name["asus-ai"]["comfy"], "空闲")

        # When 185 ComfyUI is unreachable, asus-ai is marked not ready
        with mock.patch("utility.minimax_check.ping_host", return_value=(True, 3)), \
             mock.patch("utility.minimax_check.tela_health", side_effect=fake_tela), \
             mock.patch("utility.minimax_check.comfy_queue_load", return_value=None):
            report2 = mcheck.check_minimax_machines()
        self.assertFalse(report2["ready"])
        by_name2 = {r["name"]: r for r in report2["machines"]}
        self.assertFalse(by_name2["asus-ai"]["ok"])


class Ltx25MathAndPromptTest(unittest.TestCase):
    def test_align_ltx_frames(self):
        self.assertEqual(ltx.align_ltx_frames(1), 9)
        self.assertEqual(ltx.align_ltx_frames(9), 9)
        self.assertEqual(ltx.align_ltx_frames(10), 17)
        self.assertEqual(ltx.align_ltx_frames(97), 97)
        self.assertEqual(ltx.align_ltx_frames(545), 545)
        self.assertEqual(ltx.align_ltx_frames(549), 553)

    def test_dimensions(self):
        self.assertEqual(ltx.ltx25_dimensions("landscape"), (960, 544, 1920, 1080))
        self.assertEqual(ltx.ltx25_dimensions("portrait"), (544, 960, 1080, 1920))

    def test_plan_segments(self):
        p1 = ltx.plan_ltx25_segments(25.0)
        self.assertEqual(p1["parts"], 1)
        p2 = ltx.plan_ltx25_segments(30.0)
        self.assertEqual(p2["parts"], 1)
        p3 = ltx.plan_ltx25_segments(45.4)
        self.assertEqual(p3["parts"], 2)
        self.assertAlmostEqual(p3["approx_part_seconds"], 22.7, places=2)
        p4 = ltx.plan_ltx25_segments(75.0)
        self.assertEqual(p4["parts"], 3)
        with self.assertRaises(ValueError):
            ltx.plan_ltx25_segments(0)

    def test_build_ltx25_prompt(self):
        tpl = {
            "6": {"class_type": "LoadImage", "inputs": {"image": "a.png"}},
            "7": {"class_type": "LoadAudio", "inputs": {"audio": "a.wav"}},
            "8": {"class_type": "CLIPTextEncode", "inputs": {"text": ""}},
            "9": {"class_type": "CLIPTextEncode", "inputs": {"text": ""}},
            "10": {"class_type": "LTXVConditioning", "inputs": {"frame_rate": 24}},
            "12": {"class_type": "EmptyLTXVLatentVideo", "inputs": {"width": 960, "height": 544, "length": 97}},
            "13": {"class_type": "LTXVImgToVideoInplace", "inputs": {"strength": 0.7}},
            "17": {"class_type": "RandomNoise", "inputs": {"noise_seed": 1}},
            "26": {"class_type": "RandomNoise", "inputs": {"noise_seed": 1}},
            "31": {"class_type": "CreateVideo", "inputs": {"fps": 24}},
            "32": {"class_type": "SaveVideo", "inputs": {"filename_prefix": "x"}},
        }
        wf = ltx.build_ltx25_prompt(
            tpl, image_name="f.png", audio_name="s.wav", prompt="singing",
            length=545, width=544, height=960, fps=24, seed=999, filename_prefix="p1",
        )
        self.assertEqual(wf["6"]["inputs"]["image"], "f.png")
        self.assertEqual(wf["7"]["inputs"]["audio"], "s.wav")
        self.assertEqual(wf["8"]["inputs"]["text"], ltx.LTX25_LOCKED_PROMPT)
        self.assertEqual(wf["12"]["inputs"]["width"], 544)
        self.assertEqual(wf["12"]["inputs"]["height"], 960)
        self.assertEqual(wf["12"]["inputs"]["length"], 545)
        self.assertEqual(wf["17"]["inputs"]["noise_seed"], 999)
        self.assertEqual(wf["26"]["inputs"]["noise_seed"], 999)
        self.assertEqual(tpl["12"]["inputs"]["length"], 97)  # template not mutated


class Ltx25PipelineAndRoutingTest(unittest.TestCase):
    def test_two_segment_sharpest_handoff_and_exact_length(self):
        with tempfile.TemporaryDirectory() as td:
            img = os.path.join(td, "first.png")
            Image.new("RGB", (64, 36), (100, 120, 140)).save(img)
            aud = _make_wav(os.path.join(td, "speech.wav"), seconds=3.0)
            out_mp4 = os.path.join(td, "out.mp4")

            calls = []

            def fake_runner(**kw):
                calls.append(dict(kw))
                n_f = kw["length"]
                # On segment 1, blur lookback-2 (idx = seg_target-3) so lookback-3 (idx = seg_target-4) is sharpest!
                blur = set()
                if len(calls) == 1:
                    seg_target = 36  # total_frames=72 -> half=36; lookback 2..3 => indices 32, 33
                    blur = {33}
                return _make_synthetic_mp4(kw["output_path"], n_f, kw["fps"], 160, 90, blur_indices=blur)

            res = ltx.generate_ltx25_video(
                image_path=img, audio_path=aud, prompt="speaking",
                output_path=out_mp4, orientation="landscape",
                fps=24, max_seconds=2.0, segment_runner=fake_runner,
            )
            self.assertEqual(res, out_mp4)
            self.assertTrue(os.path.isfile(out_mp4))
            self.assertEqual(len(calls), 2)
            # Frame 32 is sharpest (frame 33 was blurred) -> segment 2 uses frame_000033.png (1-based ffmpeg naming for index 32)
            self.assertTrue(calls[1]["image_path"].endswith("frame_000033.png"))
            # Remaining = 72 - 33 = 39; seg2 target = 40 -> align_ltx_frames(40) = 41
            self.assertEqual(calls[1]["length"], 41)
            dur = ltx.probe_audio_duration(out_mp4)
            self.assertAlmostEqual(dur, 3.0, delta=0.12)

    def test_three_segment_guard_over_2x_max(self):
        with tempfile.TemporaryDirectory() as td:
            img = os.path.join(td, "first.png")
            Image.new("RGB", (64, 36), (80, 90, 100)).save(img)
            aud = _make_wav(os.path.join(td, "long.wav"), seconds=3.5)
            out_mp4 = os.path.join(td, "out3.mp4")
            calls = []

            def fake_runner(**kw):
                calls.append(dict(kw))
                return _make_synthetic_mp4(kw["output_path"], kw["length"], kw["fps"], 128, 72)

            ltx.generate_ltx25_video(
                image_path=img, audio_path=aud, prompt="long song",
                output_path=out_mp4, fps=24, max_seconds=1.5, segment_runner=fake_runner,
            )
            self.assertEqual(len(calls), 3)
            self.assertTrue(os.path.isfile(out_mp4))

    def test_serialization_lock(self):
        active = {"n": 0, "max": 0}
        lock = threading.Lock()

        with tempfile.TemporaryDirectory() as td:
            img = os.path.join(td, "first.png")
            Image.new("RGB", (64, 36), (50, 60, 70)).save(img)
            aud = _make_wav(os.path.join(td, "a.wav"), seconds=1.0)

            def slow_runner(**kw):
                with lock:
                    active["n"] += 1
                    active["max"] = max(active["max"], active["n"])
                time.sleep(0.15)
                out = _make_synthetic_mp4(kw["output_path"], kw["length"], kw["fps"], 96, 54)
                with lock:
                    active["n"] -= 1
                return out

            ts = [
                threading.Thread(
                    target=ltx.generate_ltx25_video,
                    kwargs=dict(
                        image_path=img, audio_path=aud, prompt="p",
                        output_path=os.path.join(td, f"o{i}.mp4"),
                        fps=24, max_seconds=30.0, segment_runner=slow_runner,
                    ),
                )
                for i in range(2)
            ]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            self.assertEqual(active["max"], 1)

    def test_minimax_generate_routes_only_talk_to_ltx25(self):
        with mock.patch("utility.ltx25_video.generate_ltx25_video", return_value="/tmp/ltx.mp4") as m_ltx:
            out = mmd.minimax_generate(
                "singing prompt", "img.png", ["img.png"],
                {"video_kind": "talk", "scene_audio": "a.wav", "orientation": "portrait"},
                tempfile.gettempdir(), "minimax_tela",
            )
        self.assertEqual(out, "/tmp/ltx.mp4")
        m_ltx.assert_called_once()
        self.assertEqual(m_ltx.call_args.kwargs["orientation"], "portrait")
        self.assertIn("192.168.1.185:8188", m_ltx.call_args.kwargs["comfy_url"])
        self.assertFalse(mmd.is_ltx25_job({"video_kind": "still"}))
        self.assertFalse(mmd.is_ltx25_job({"video_kind": "speak"}))
        self.assertTrue(mmd.is_ltx25_job({"video_kind": "talk"}))


    def test_clean_ltx25_prompt_strips_minimax_markup(self):
        raw = (
            "A woman <Picture 1> sings softly by the river.\n"
            "Use <Picture 2> only for character appearance, do not cut to portrait.\n"
            "Start from the first frame and end on the last frame.\n"
            "Exact speech: hello world\n"
            "<d>Gentle hand gesture</d> in warm evening light."
        )
        cleaned = ltx.clean_ltx25_prompt(raw)
        self.assertNotIn("<Picture", cleaned)
        self.assertNotIn("Exact speech", cleaned)
        self.assertNotIn("first frame and end on the last frame", cleaned)
        self.assertNotIn("<d>", cleaned)
        self.assertIn("A woman sings softly by the river.", cleaned)
        self.assertIn("Gentle hand gesture in warm evening light.", cleaned)

    def test_installed_workflow_json_loads_and_populates(self):
        wf = ltx.load_ltx25_workflow()
        self.assertIn("1", wf)
        self.assertIn("32", wf)
        built = ltx.build_ltx25_prompt(
            wf, image_name="img.png", audio_name="aud.wav",
            prompt="Singing <Picture 1> softly", length=145, width=960, height=544, seed=77,
        )
        self.assertEqual(built["6"]["inputs"]["image"], "img.png")
        self.assertEqual(built["7"]["inputs"]["audio"], "aud.wav")
        self.assertEqual(built["8"]["inputs"]["text"], ltx.LTX25_LOCKED_PROMPT)
        self.assertEqual(built["12"]["inputs"]["length"], 145)
        self.assertEqual(built["17"]["inputs"]["noise_seed"], 77)
        self.assertEqual(built["26"]["inputs"]["noise_seed"], 77)

    def test_optimized_workflow_is_default_and_all_filled_nodes_match(self):
        expected_file = "LTX25_16GB_1080p_Audio2Video_Split30s_LowVRAM_Locked_API.json"
        if not os.environ.get("LTX25_WORKFLOW_FILE"):
            self.assertEqual(config.LTX25_WORKFLOW_FILE, expected_file)
            self.assertEqual(os.path.basename(ltx.default_workflow_path()), expected_file)
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "workflow", expected_file)
        wf = ltx.load_ltx25_workflow(path)
        expected = {
            "6": "LoadImage", "7": "LoadAudio", "8": "CLIPTextEncode", "9": "CLIPTextEncode",
            "10": "LTXVConditioning", "11": "LTXVPreprocess", "12": "EmptyLTXVLatentVideo",
            "13": "LTXVImgToVideoInplace", "17": "RandomNoise", "24": "LTXVImgToVideoInplace",
            "26": "RandomNoise", "31": "CreateVideo", "32": "SaveVideo",
            "40": "LTX2MemoryEfficientSageAttentionPatch", "41": "LTXVChunkFeedForward",
            "42": "easy cleanGpuUsed", "43": "LTXVContextWindows", "44": "LTXVDualCFGGuider",
        }
        for nid, cls in expected.items():
            self.assertIn(nid, wf)
            self.assertEqual(wf[nid]["class_type"], cls, nid)
        self.assertEqual((wf["12"]["inputs"]["width"], wf["12"]["inputs"]["height"]), (960, 544))
        self.assertEqual(wf["11"]["inputs"]["image"], ["6", 0])
        self.assertEqual(wf["13"]["inputs"]["image"], ["11", 0])
        self.assertEqual(wf["24"]["inputs"]["image"], ["11", 0])
        self.assertEqual(wf["21"]["inputs"]["guider"], ["20", 0])
        self.assertEqual(wf["28"]["inputs"]["guider"], ["44", 0])
        self.assertEqual(wf["44"]["inputs"]["model"], ["43", 0])
        self.assertEqual(wf["15"]["class_type"], "LTXVFreezeLatent")
        self.assertEqual(wf["15"]["inputs"]["latent"], ["14", 0])
        self.assertEqual(wf["16"]["inputs"]["audio_latent"], ["15", 0])
        self.assertEqual(wf["25"]["inputs"]["audio_latent"], ["15", 0])
        self.assertAlmostEqual(wf["13"]["inputs"]["strength"], 0.65, places=3)
        self.assertAlmostEqual(wf["24"]["inputs"]["strength"], 0.85, places=3)
        self.assertEqual(wf["31"]["inputs"]["audio"], ["7", 0])
        self.assertEqual(config.LTX25_MAX_SECONDS, 30.0)
        self.assertEqual(ltx.LTX25_MAX_SECONDS, 30.0)
        import inspect
        timeout = inspect.signature(ltx.run_comfy_ltx25_segment).parameters["timeout_s"].default
        self.assertGreaterEqual(timeout, 1200)
        for orientation in ("landscape", "portrait"):
            w, h, _, _ = ltx.ltx25_dimensions(orientation)
            for length in (9, 185, 193, 201, 721):
                built = ltx.build_ltx25_prompt(
                    wf, image_name="new.png", audio_name="new.wav", prompt="speaking",
                    negative="bad", length=length, width=w, height=h, fps=24, seed=123,
                    filename_prefix="test_prefix", strength_stage1=0.6,
                )
                changed = {}
                for nid in wf:
                    for key, value in built[nid]["inputs"].items():
                        if wf[nid]["inputs"].get(key) != value:
                            changed[(nid, key)] = value
                wanted = {
                    ("6", "image"): "new.png", ("7", "audio"): "new.wav",
                    ("8", "text"): ltx.LTX25_LOCKED_PROMPT, ("9", "text"): "bad",
                    ("10", "frame_rate"): 24.0, ("12", "width"): w, ("12", "height"): h,
                    ("12", "length"): length, ("13", "strength"): 0.6,
                    ("17", "noise_seed"): 123, ("26", "noise_seed"): 123,
                    ("31", "fps"): 24.0, ("32", "filename_prefix"): "test_prefix",
                }
                for (nid, key), value in wanted.items():
                    self.assertEqual(built[nid]["inputs"][key], value)
                self.assertFalse(set(changed) - set(wanted))

    def test_encode_crops_alignment_pixels_without_distortion(self):
        ffprobe = shutil.which("ffprobe")
        cases = [
            ((1920, 1088), (1920, 1080), "y"),
            ((1088, 1920), (1080, 1920), "x"),
            ((160, 90), (1920, 1080), None),
        ]
        with tempfile.TemporaryDirectory() as td:
            aud = _make_wav(os.path.join(td, "audio.wav"), seconds=0.5)
            for idx, (src_size, dst_size, axis) in enumerate(cases):
                w, h = src_size
                arr = np.full((h, w, 3), 128, dtype=np.uint8)
                if axis == "y":
                    arr[:4, :, :] = (255, 0, 0)
                    arr[-4:, :, :] = (255, 0, 0)
                elif axis == "x":
                    arr[:, :4, :] = (255, 0, 0)
                    arr[:, -4:, :] = (255, 0, 0)
                frame = os.path.join(td, f"frame_{idx}.png")
                Image.fromarray(arr).save(frame)
                out = os.path.join(td, f"out_{idx}.mp4")
                ltx.encode_and_mux([frame, frame, frame], aud, out, fps=24, out_w=dst_size[0], out_h=dst_size[1])
                decoded = subprocess.run(
                    [shutil.which("ffmpeg") or "ffmpeg", "-v", "error", "-i", out,
                     "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                    capture_output=True, check=True,
                ).stdout
                if ffprobe:
                    info = subprocess.run(
                        [ffprobe, "-v", "error", "-select_streams", "v:0",
                         "-show_entries", "stream=width,height", "-of", "json", out],
                        capture_output=True, text=True, check=True,
                    ).stdout
                    stream = json.loads(info)["streams"][0]
                    self.assertEqual((stream["width"], stream["height"]), dst_size)
                self.assertEqual(len(decoded), dst_size[0] * dst_size[1] * 3)
                image = np.frombuffer(decoded, dtype=np.uint8).reshape(dst_size[1], dst_size[0], 3).astype(int)
                if axis:
                    # Only the red alignment borders should be removed.
                    self.assertLess(float(np.abs(image - 128).max()), 25)


    def test_locked_prompt_ignores_minimax_and_chinese_noise(self):
        noisy = "千万别把说话的内容写在视频画面里\n不要加入画面中没有的人物\nREFERENCE PICTURES: (S1)/(S2)"
        p = ltx.build_locked_ltx25_prompt(noisy)
        self.assertEqual(p, ltx.LTX25_LOCKED_PROMPT)
        self.assertNotIn("千万", p)
        self.assertNotIn("REFERENCE", p)
        self.assertIn("exact same person from the first frame", p)
        self.assertIn("lip-sync", p)
        self.assertIn("speaks aloud", ltx.build_locked_ltx25_prompt(noisy, mode="speak"))
        self.assertIn("sings aloud", ltx.build_locked_ltx25_prompt(noisy, mode="sing"))
        # Dialog skips Strata when _use_ltx25 is True
        dlg_src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gui", "video_prompt_dialog.py"), encoding="utf-8-sig").read()
        self.assertIn("if _use_ltx25:", dlg_src)
        self.assertIn("build_locked_ltx25_prompt(prompt, video_kind=_kind)", dlg_src)

    def test_import_does_not_dub_or_restretch_ltx25(self):
        import config_prompt

        scene = {"video_speech_speed": {"video_kind": "talk", "ltx25": True, "no_speech": False}}
        self.assertFalse(config_prompt.import_should_dub(scene))


if __name__ == "__main__":
    unittest.main()
