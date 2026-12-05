"""t498u (MWCA-19): MiniMax 分辨率三档 + 最长 277 帧（11.54 秒），去掉 311 帧（12.96 秒）档。

≤192 帧 1344x768；193–209 帧 1312x736；210–277 帧 1184x672；竖屏对调。不跑 ComfyUI、不生成。"""
import importlib
import os
import sys
import unittest
from unittest import mock

_ROOTS = {"project_manager", "magic_workflow", "config", "config_prompt", "config_channel", "gui", "utility"}
_mods = None
sdp = cp = cfg = seg = None


def _load_sdp_slice():
    """和 test_minimax_dynamic_length 一样只切 sd_image_processor 的帧数 / 分辨率那一段来跑
    （整个模块会导入 rembg / scipy，整套测试里重复导入会出错）。config 用一个假的命名空间，值和 config.py 默认一样。"""
    import math
    import types
    from pathlib import Path

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = Path(root, "utility/sd_image_processor.py").read_text(encoding="utf-8")
    a = src.index("def _align_h3_frames")
    b = src.index("\ndef _find_nodes")
    p0 = src.index("def _parse_size")
    d = src.index("\ndef crop_to_aspect")
    chunk = "import math\nMINIMAX_H3_FPS = 24\n" + src[a:b] + "\n" + src[p0:d]
    ns = {"math": math, "os": os, "config": types.SimpleNamespace(
        MINIMAX_SIZE_6S="1344x768", MINIMAX_SIZE_XLARGE="1312x736", MINIMAX_SIZE_LARGE="1184x672")}
    exec(compile(chunk, "sd_image_processor.py", "exec"), ns)
    return types.SimpleNamespace(**{k: v for k, v in ns.items() if not k.startswith("__")}), ns["config"]


def setUpModule():
    global _mods, sdp, cp, cfg, seg
    _mods = mock.patch.dict(sys.modules)
    _mods.start()
    for name in list(sys.modules):
        if name.split(".")[0] in _ROOTS:
            sys.modules.pop(name, None)
    sdp, cfg = _load_sdp_slice()
    cp = importlib.import_module("config_prompt")
    seg = importlib.import_module("utility.minimax_segments")


def tearDownModule():
    if _mods is not None:
        _mods.stop()


HI, MID, LOW = (1344, 768), (1312, 736), (1184, 672)


class TierTableTest(unittest.TestCase):
    def test_each_valid_frame_count(self):
        want = {124: HI, 141: HI, 158: HI, 175: HI, 192: HI, 209: MID, 226: LOW, 243: LOW, 260: LOW, 277: LOW}
        for f, size in want.items():
            self.assertEqual(sdp.minimax_tier_size(f), size, f)

    def test_frame_boundaries(self):
        self.assertEqual(sdp.minimax_tier_size(192), HI)
        self.assertEqual(sdp.minimax_tier_size(193), MID)
        self.assertEqual(sdp.minimax_tier_size(209), MID)
        self.assertEqual(sdp.minimax_tier_size(210), LOW)
        self.assertEqual(sdp.minimax_tier_size(277), LOW)
        self.assertEqual(sdp.minimax_tier_size(278), LOW)  # 超过最长也不会变大

    def test_all_multiples_of_32(self):
        for _hi, name, fb in sdp.MINIMAX_SIZE_TIERS:
            for v in fb + sdp._parse_size(getattr(cfg, name), fb):
                self.assertEqual(v % 32, 0, (name, v))

    def test_config_defaults(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "config.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('_env("MINIMAX_SIZE_6S", "1344x768")', src)
        self.assertIn('_env("MINIMAX_SIZE_XLARGE", "1312x736")', src)
        self.assertIn('_env("MINIMAX_SIZE_LARGE", "1184x672")', src)

    def test_env_override_still_respected(self):
        with mock.patch.object(cfg, "MINIMAX_SIZE_LARGE", "1216x704", create=True):
            self.assertEqual(sdp.minimax_tier_size(277), (1216, 704))
        with mock.patch.object(cfg, "MINIMAX_SIZE_LARGE", "1200x670", create=True):
            self.assertEqual(sdp.minimax_tier_size(277), LOW)  # 不是 32 的倍数 → 用默认


class SizeForTest(unittest.TestCase):
    def _sz(self, frames, orient="landscape"):
        return sdp.minimax_size_for(orient, frames / 24.0, False)

    def test_seconds_boundaries(self):
        self.assertEqual(self._sz(192)[:2], HI)  # 8.00 秒（含）
        self.assertEqual(self._sz(193)[:2], MID)  # 对齐到 209
        self.assertEqual(self._sz(209)[:2], MID)
        self.assertEqual(self._sz(210)[:2], LOW)  # 对齐到 226
        self.assertEqual(self._sz(277)[:2], LOW)
        w, h, why = self._sz(278)  # 对齐到 294 → 夹到 277
        self.assertEqual((w, h), LOW)
        self.assertIn("277 帧", why)

    def test_eight_seconds_inclusive(self):
        self.assertEqual(sdp.minimax_size_for("landscape", 8.0, False)[:2], HI)
        self.assertEqual(sdp.minimax_size_for("landscape", 8.05, False)[:2], MID)

    def test_portrait_swaps(self):
        self.assertEqual(self._sz(158, "portrait")[:2], (768, 1344))
        self.assertEqual(self._sz(209, "portrait")[:2], (736, 1312))
        self.assertEqual(self._sz(277, "portrait")[:2], (672, 1184))

    def test_audio_longer_than_max(self):
        w, h, why = sdp.minimax_size_for("landscape", 0, True, 20.0)
        self.assertEqual((w, h), LOW)
        self.assertIn("11.54", why)
        self.assertEqual(sdp.minimax_size_for("landscape", 0, True, 7.0)[:2], HI)  # 7 秒 → 175 帧


class NewMaxTest(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(sdp.MINIMAX_MAX_FRAMES, 277)
        self.assertEqual((277 - 5) % 17, 0)
        self.assertAlmostEqual(sdp.MINIMAX_MAX_SECONDS, 277 / 24)
        self.assertEqual(cp.MINIMAX_MAX_FRAMES_PROMPT, sdp.MINIMAX_MAX_FRAMES)
        self.assertAlmostEqual(seg.SEG_MAX, 277 / 24)

    def test_clamps(self):
        self.assertEqual(sdp.minimax_frames_for_speech(30), 277)
        self.assertAlmostEqual(sdp.minimax_submit_seconds("12s"), 277 / 24)  # 旧 12s（294 帧）
        self.assertAlmostEqual(sdp.minimax_submit_seconds("15s"), 277 / 24)
        self.assertAlmostEqual(sdp.minimax_submit_seconds("20"), 277 / 24)
        self.assertAlmostEqual(sdp.minimax_submit_seconds("9s"), 226 / 24)
        self.assertAlmostEqual(sdp.minimax_audio_video_seconds(15.0), 277 / 24)
        self.assertAlmostEqual(sdp.minimax_audio_video_seconds(11.0), 277 / 24)  # 11*24+1=265 → 277
        self.assertEqual(cp._minimax_frames_for_speech(30), 277)
        self.assertAlmostEqual(cp._minimax_real_seconds(12), 277 / 24)

    def test_auto_choice_over_max_speeds_up(self):
        L, s, secs, why = cp.auto_minimax_dynamic_choice("<1> " + "我们今天一起来读这一段经文。" * 12, None)
        self.assertAlmostEqual(float(L.rstrip("s")), 277 / 24, places=6)
        self.assertLess(s, 1.0)
        self.assertIn("11.54", why)

    def test_no_old_max_left_in_ui_text(self):
        root = os.path.join(os.path.dirname(__file__), "..")
        for rel in ("gui/video_prompt_dialog.py", "config_prompt.py", "utility/sd_image_processor.py",
                    "utility/minimax_segments.py", "utility/minimax_dual.py"):
            with open(os.path.join(root, rel), encoding="utf-8") as fh:
                src = fh.read()
            self.assertNotIn("12.96", src, rel)
            self.assertNotIn("124–311", src, rel)


if __name__ == "__main__":
    unittest.main()
