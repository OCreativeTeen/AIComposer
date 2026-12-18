"""2026-12-08d: MiniMax tela 长度：上限 362 帧（15.08 秒）；对话文字估算 +1 秒（前后各 0.5）后向上取 17k+5 格。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config_prompt as cp  # noqa: E402
from utility import sd_image_processor as sdp  # noqa: E402

GRID = {17 * k + 5 for k in range(0, 30)}


class FrameFormulaTest(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(sdp.TELA_MAX_FRAMES, 362)
        self.assertAlmostEqual(sdp.TELA_MAX_SECONDS, 362 / 24)
        self.assertIn(362, GRID)
        self.assertEqual(sdp.MINIMAX_MAX_FRAMES, 277)  # ComfyUI 单机不变

    def test_exactly_on_grid_stays(self):
        # (s + 1) * 24 正好等于 17k+5：不再多进一格（没有额外安全帧）
        for frames in (124, 141, 158, 277, 294, 345, 362):
            s = frames / 24 - 1.0
            self.assertEqual(sdp.tela_frames_for_text_estimate(s), max(124, frames), frames)
            self.assertEqual(cp._tela_frames_for_text_estimate(s), max(124, frames), frames)

    def test_just_above_grid_goes_up(self):
        for frames, nxt in ((141, 158), (158, 175), (277, 294), (345, 362)):
            s = frames / 24 - 1.0 + 0.01
            self.assertEqual(sdp.tela_frames_for_text_estimate(s), nxt, frames)
            self.assertEqual(cp._tela_frames_for_text_estimate(s), nxt, frames)

    def test_caps_at_362(self):
        for s in (14.09, 14.1, 15.0, 15.1, 20.0, 60.0):
            self.assertEqual(sdp.tela_frames_for_text_estimate(s), 362, s)
            self.assertEqual(cp._tela_frames_for_text_estimate(s), 362, s)

    def test_minimum_and_no_speech(self):
        self.assertEqual(sdp.tela_frames_for_text_estimate(0), 124)
        self.assertEqual(sdp.tela_frames_for_text_estimate(-1), 124)
        self.assertEqual(sdp.tela_frames_for_text_estimate(1.0), 124)  # 2 秒 → 最短 124 帧（5.17 秒）

    def test_always_on_grid(self):
        s = 0.0
        while s < 20:
            f = sdp.tela_frames_for_text_estimate(s)
            self.assertIn(f, GRID)
            self.assertLessEqual(f, 362)
            self.assertGreaterEqual(f, 124)
            if 0 < s and (s + 1) * 24 <= 362:
                self.assertGreaterEqual(f, (s + 1) * 24 - 1e-6)  # 向上取，至少放得下 s + 1 秒
            s += 0.037


class AutoChoiceTest(unittest.TestCase):
    def _choice(self, secs, tela):
        with mock.patch.object(cp, "_resolved_speech_seconds", return_value=(secs, "估算", "")), \
                mock.patch.object(cp, "scene_action_beat_seconds", return_value=0.0):
            return cp.auto_minimax_dynamic_choice("x", None, tela=tela)

    def test_tela_adds_one_second(self):
        pick, speed, normal, why = self._choice(12.0, True)  # 13 秒 → 312 帧 → 328
        self.assertEqual(round(float(pick[:-1]) * 24), 328)
        self.assertEqual(speed, 1.0)
        self.assertGreater(float(pick[:-1]), sdp.MINIMAX_MAX_SECONDS)

    def test_comfy_unchanged(self):
        pick, speed, normal, why = self._choice(12.0, False)  # 最长 277 帧，说快
        self.assertEqual(round(float(pick[:-1]) * 24), 277)
        self.assertLess(speed, 1.0)
        pick2, speed2, _n, _w = self._choice(7.0, False)
        self.assertEqual(round(float(pick2[:-1]) * 24), cp._minimax_frames_for_speech(7.0))
        self.assertEqual(speed2, 1.0)

    def test_tela_cap_then_speed_up_keeps_margin(self):
        pick, speed, normal, why = self._choice(16.0, True)
        self.assertEqual(round(float(pick[:-1]) * 24), 362)
        self.assertAlmostEqual(speed, round((362 / 24 - 1.0) / 16.0, 3), places=3)  # 讲话压进 14.08 秒
        pick, speed, normal, why = self._choice(14.0, True)  # 14 + 1 = 15 秒 ≤ 15.08：不用说快
        self.assertEqual(round(float(pick[:-1]) * 24), 362)
        self.assertEqual(speed, 1.0)

    def test_no_speech_no_pad(self):
        pick, speed, normal, why = self._choice(0.0, True)
        self.assertEqual(round(float(pick[:-1]) * 24), 124)


class LimitPlumbingTest(unittest.TestCase):
    def test_submit_seconds(self):
        d = 362 / 24
        self.assertEqual(round(sdp.minimax_submit_seconds(f"{d:.10g}s") * 24), 277)  # 默认仍夹 277
        self.assertEqual(round(sdp.minimax_submit_seconds(f"{d:.10g}s", max_frames=362) * 24), 362)
        # 手选的固定档（旧 6s / 9s / 12s）：tela 也不变（12s = 11.5 秒 = 277 帧）
        self.assertEqual(round(sdp.minimax_submit_seconds("12s", max_frames=362) * 24), 277)
        self.assertEqual(round(sdp.minimax_submit_seconds("6s", max_frames=362) * 24), 158)

    def test_audio_video_seconds_real_length_no_pad(self):
        self.assertAlmostEqual(sdp.minimax_audio_video_seconds(30.0), 277 / 24)
        self.assertAlmostEqual(sdp.minimax_audio_video_seconds(30.0, max_frames=362), 362 / 24)
        f = round(sdp.minimax_audio_video_seconds(13.0, max_frames=362) * 24)
        self.assertEqual(f, sdp.minimax_frames_for_speech(13.0, min_frames=107, max_frames=362))  # 真实音频：没有 +1 秒
        self.assertEqual(round(sdp.minimax_audio_video_seconds(8.0, max_frames=362) * 24),
                         round(sdp.minimax_audio_video_seconds(8.0) * 24))

    def test_size_tiers(self):
        w, h, _ = sdp.minimax_size_for("landscape", 362 / 24, False, None, max_frames=362)
        self.assertEqual((w, h), (1184, 672))
        w, h, _ = sdp.minimax_size_for("portrait", 362 / 24, False, None, max_frames=362)
        self.assertEqual((w, h), (672, 1184))
        w, h, _ = sdp.minimax_size_for("landscape", 362 / 24, False, None)  # 不传 = 以前的夹法
        self.assertEqual((w, h), (1184, 672))
        w, h, _ = sdp.minimax_size_for("landscape", 5.17, False, None, max_frames=362)
        self.assertEqual((w, h), (1344, 768))

    def test_plan_segments_seg_max(self):
        from utility import minimax_segments as seg

        self.assertGreater(len(seg.plan_segments(14.0)), 1)  # 277 帧上限：14 秒要分段
        self.assertEqual(len(seg.plan_segments(14.0, seg_max=362 / 24)), 1)  # tela：一段
        plan = seg.plan_segments(20.0, seg_max=362 / 24)
        self.assertEqual(len(plan), 2)
        self.assertTrue(all(b - a <= 362 / 24 + 1e-6 for a, b, _s in plan))


class RoutingTest(unittest.TestCase):
    def _run(self, backend, duration, h3_frames=None):
        import config
        from utility import minimax_dual as mmd

        seen = {}

        def fake_one(_sdp, img, p, secs, w, h, out, v, st, aud, last, refs=None):
            seen.update(secs=secs, w=w, h=h, tela=bool(v.get("tela")))
            return out

        with tempfile.TemporaryDirectory() as d:
            imgs = [os.path.join(d, "scene.png"), os.path.join(d, "face.png")]
            for p in imgs:
                Path(p).write_bytes(b"x")
            extra = {"duration": duration, "portrait_refs": 1, "h3_workflow": "r2v_fast8"}
            if h3_frames:
                extra["h3_frames"] = h3_frames
            with mock.patch.object(mmd, "_generate_one", fake_one):
                mmd.minimax_generate("p", None, imgs, extra, d, backend, status=lambda m: None)
        return seen

    def test_tela_gets_362(self):
        d = 362 / 24
        s = self._run("minimax_tela", f"{d:.10g}s", 362)
        self.assertTrue(s["tela"])
        self.assertEqual(sdp.minimax_h3_frames(s["secs"]), 362)
        self.assertEqual((s["w"], s["h"]), (1344, 768))  # 2026-12-08e: tela 超过 277 帧不降分辨率

    def test_comfy_single_still_277(self):
        d = 362 / 24
        s = self._run("minimax_5070ti", f"{d:.10g}s", 362)
        self.assertFalse(s["tela"])
        self.assertEqual(sdp.minimax_h3_frames(s["secs"]), 277)


class DialogSourceTest(unittest.TestCase):
    def test_dialog_passes_tela(self):
        src = (ROOT / "gui" / "video_prompt_dialog.py").read_text(encoding="utf-8")
        self.assertIn("auto_minimax_dynamic_choice(\n                        _sp, _norm, tela=_is_tela,  # 2026-12-08d", src.replace("\r\n", "\n"))  # t283: 后面多了 max_seconds
        self.assertIn("max_frames=_mf", src)


if __name__ == "__main__":
    unittest.main()
