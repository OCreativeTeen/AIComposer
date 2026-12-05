"""t493u (MWCA-18): Grok / Gemini 固定长度（6 / 10 / 15 秒）比讲话短 → 导入时放慢拉到讲话长度。

ffmpeg / ffprobe 全部 mock（get_duration、default_video_range、_build_volume_adjusted_mp4_wav_pair），不生成、不联网。"""
import importlib
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

# 别的测试会往 sys.modules 塞假的 project_manager / gui.*；在隔离的 sys.modules 里导入真模块，测完还原。
_ROOTS = {"project_manager", "magic_workflow", "config", "config_prompt", "config_channel", "gui", "utility"}
_mods = None
cp = wf_import = wf_flows = mp4_pick = None


def setUpModule():
    global _mods, cp, wf_import, wf_flows, mp4_pick
    _mods = mock.patch.dict(sys.modules)
    _mods.start()
    for name in list(sys.modules):
        if name.split(".")[0] in _ROOTS:
            sys.modules.pop(name, None)
    cp = importlib.import_module("config_prompt")
    wf_import = importlib.import_module("gui.workflow.wf_media_import")
    wf_flows = importlib.import_module("gui.workflow.wf_prompt_flows")
    mp4_pick = importlib.import_module("gui.mp4_pick_preview_dialog")


def tearDownModule():
    if _mods is not None:
        _mods.stop()


def _scene(path, backend="Grok", target=19.5, speed=1.0, no_speech=False):
    return {"video_speech_speed": {
        "speed": speed, "length": "15s", "normal_seconds": 0.0, "backend": backend,
        "at": round(time.time() - 60, 1), "file": os.path.basename(path),
        "no_speech": no_speech, "target_seconds": target,
    }}


class StretchMathTest(unittest.TestCase):
    def test_factor_math(self):
        s, f, w = cp.stretch_speed_for(15.0, 19.5)
        self.assertAlmostEqual(f, 1.3)
        self.assertAlmostEqual(s, round(1 / 1.3, 4))
        self.assertAlmostEqual(15.0 / s, 19.5, delta=0.01)
        self.assertEqual(w, "")

    def test_noop_equal_within_tolerance_or_longer(self):
        self.assertEqual(cp.stretch_speed_for(15.0, 15.0), (1.0, 1.0, ""))
        self.assertEqual(cp.stretch_speed_for(15.0, 15.08), (1.0, 1.0, ""))
        self.assertEqual(cp.stretch_speed_for(15.0, 12.0), (1.0, 1.0, ""))  # 更长：不加速
        self.assertEqual(cp.stretch_speed_for(0, 19.5), (1.0, 1.0, ""))
        self.assertLess(cp.stretch_speed_for(15.0, 15.2)[0], 1.0)

    def test_threshold_caps_at_2x_with_warning(self):
        s, f, w = cp.stretch_speed_for(6.0, 19.5)
        self.assertEqual(f, 2.0)
        self.assertEqual(s, 0.5)
        self.assertIn("⚠️", w)
        s2, f2, w2 = cp.stretch_speed_for(10.0, 20.0)
        self.assertEqual((s2, f2, w2), (0.5, 2.0, ""))

    def test_plan_for_fixed_length(self):
        with mock.patch.object(cp, "_resolved_speech_seconds", return_value=(19.5, "估算", "")):
            t, pace, why = cp.fixed_length_speech_plan("x", "15s")
        self.assertEqual(t, 19.5)
        self.assertAlmostEqual(pace, round(15 / 19.5, 3))
        self.assertIn("放慢", why)
        with mock.patch.object(cp, "_resolved_speech_seconds", return_value=(14.0, "估算", "")):
            self.assertEqual(cp.fixed_length_speech_plan("x", "15s")[:2], (0.0, 1.0))
        with mock.patch.object(cp, "_resolved_speech_seconds", return_value=(40.0, "估算", "")):
            t, pace, why = cp.fixed_length_speech_plan("x", "15s")
        self.assertEqual(pace, cp.AUTO_SPEED_FLOOR)
        self.assertIn("⚠️", why)

    def test_label_uses_same_seconds(self):
        sc = {"speak_action": "<1> 你好，我们今天一起来读这一段经文，看看耶稣怎么说。"}
        secs = cp.scene_speech_seconds(sc)
        self.assertGreater(secs, 0)
        self.assertEqual(cp.scene_speech_label(sc), f"讲话≈{secs:.1f}秒")
        self.assertEqual(cp.scene_speech_label({}), "讲话 —")


class ImportSpeedTest(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".mp4")
        os.close(fd)
        self.addCleanup(os.remove, self.path)

    def test_grok_fixed_stretches(self):
        s, why = cp.import_speed_for_video(_scene(self.path), self.path, 15.0)
        self.assertAlmostEqual(s, round(15 / 19.5, 4))
        self.assertIn("1.300", why)

    def test_gemini_fixed_stretches(self):
        s, _ = cp.import_speed_for_video(_scene(self.path, backend="Gemini"), self.path, 10.0)
        self.assertAlmostEqual(s, round(10 / 19.5, 4))

    def test_minimax_unaffected(self):
        sc = _scene(self.path, backend="MiniMax 单机")
        self.assertEqual(cp.import_speed_for_video(sc, self.path, 12.96)[0], 1.0)
        self.assertEqual(cp.recorded_stretch_target(sc, self.path), 0.0)
        sc2 = _scene(self.path, backend="MiniMax 双机", speed=0.8, target=0)
        self.assertEqual(cp.import_speed_for_video(sc2, self.path, 12.96)[0], 0.8)  # 原来的语速档照旧

    def test_auto_speed_record_kept(self):
        sc = _scene(self.path, speed=0.77, target=0)
        self.assertEqual(cp.import_speed_for_video(sc, self.path, 15.0)[0], 0.77)

    def test_no_speech_and_other_file_and_equal(self):
        self.assertEqual(cp.import_speed_for_video(_scene(self.path, no_speech=True), self.path, 15.0)[0], 1.0)
        self.assertEqual(cp.import_speed_for_video(_scene("other.mp4"), self.path, 15.0)[0], 1.0)
        self.assertEqual(cp.import_speed_for_video(_scene(self.path, target=15.05), self.path, 15.0)[0], 1.0)
        self.assertEqual(cp.import_speed_for_video(_scene(self.path, target=0), self.path, 15.0)[0], 1.0)
        self.assertEqual(cp.import_speed_for_video({}, self.path, 15.0)[0], 1.0)


class _FakeWF:
    def __init__(self, scene, dur):
        self.scene = scene
        self.scenes = [scene]
        self.ffmpeg_processor = mock.Mock()
        self.ffmpeg_processor.get_duration = mock.Mock(return_value=dur)

    def get_scene_by_index(self, _i):
        return self.scene


class ManualImportPreselectTest(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".mp4")
        os.close(fd)
        self.addCleanup(os.remove, self.path)

    def _gui(self, scene, dur):
        g = type("G", (wf_import.MediaImportMixin,), {})()
        g.workflow = _FakeWF(scene, dur)
        g.current_scene_index = 0
        return g

    def test_preselect_uses_ffprobe_duration(self):
        g = self._gui(_scene(self.path), 15.04)
        with mock.patch.object(mp4_pick, "default_video_range", side_effect=RuntimeError("t494u: 没有区间就用 ffprobe")):
            s = g._recorded_speed_for_file(self.path)
        g.workflow.ffmpeg_processor.get_duration.assert_called_once_with(self.path)
        self.assertAlmostEqual(s, round(15.04 / 19.5, 4))

    def test_minimax_no_probe(self):
        g = self._gui(_scene(self.path, backend="MiniMax 单机", speed=0.8, target=0), 12.96)
        self.assertEqual(g._recorded_speed_for_file(self.path), 0.8)
        g.workflow.ffmpeg_processor.get_duration.assert_not_called()


class AutoImportTest(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".mp4")
        os.close(fd)
        self.addCleanup(os.remove, self.path)

    def _run(self, scene, rng=(0.0, 15.0)):
        g = type("G", (wf_flows.PromptFlowsMixin,), {})()
        g.workflow = _FakeWF(scene, rng[1])
        g.root = mock.Mock()
        g.root.after = lambda _ms, fn: fn()
        g._project_input_dir = lambda _k: tempfile.gettempdir()
        g._build_volume_adjusted_mp4_wav_pair = mock.Mock(return_value=("o.mp4", "o.wav"))
        g._apply_editor_pick = mock.Mock()

        class _SyncThread:
            def __init__(self, target=None, daemon=None):
                self.t = target

            def start(self):
                self.t()

        with mock.patch("threading.Thread", _SyncThread), \
                mock.patch.object(mp4_pick, "default_video_range", return_value=rng), \
                mock.patch.object(cp, "attach_video_prompt_file", mock.Mock()):
            g._auto_import_scene_video(scene, self.path, mock.Mock())
        return g

    def test_auto_import_stretches_grok(self):
        g = self._run(_scene(self.path), (0.0, 14.958))
        kw = g._build_volume_adjusted_mp4_wav_pair.call_args.kwargs
        self.assertAlmostEqual(kw["speed"], round(14.958 / 19.5, 4))
        g._apply_editor_pick.assert_called_once()
        self.assertEqual(g._apply_editor_pick.call_args[0][0]["radio"], "keep")

    def test_auto_import_minimax_unchanged(self):
        g = self._run(_scene(self.path, backend="MiniMax 单机", target=0), (0.0, 12.9))
        self.assertEqual(g._build_volume_adjusted_mp4_wav_pair.call_args.kwargs["speed"], 1.0)

    def test_auto_import_no_speech_unchanged(self):
        g = self._run(_scene(self.path, no_speech=True), (0.0, 15.0))
        self.assertEqual(g._build_volume_adjusted_mp4_wav_pair.call_args.kwargs["speed"], 1.0)
        self.assertEqual(g._apply_editor_pick.call_args[0][0]["radio"], "replace_speed")


class DialogPlumbingTest(unittest.TestCase):
    def test_dialog_records_target_and_paces(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "gui", "video_prompt_dialog.py"),
                  encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('_fixed_len = _dur if (_dur in _LEN_STD and not _cfg_mm.is_minimax(backend)) else ""', src)
        self.assertIn("config_prompt.fixed_length_speech_plan(", src)
        self.assertIn("config_prompt.STRETCH_TARGET_KEY: _stretch_target", src)
        self.assertIn("config_prompt.speech_pace_line(_pace_speed)", src)


if __name__ == "__main__":
    unittest.main()
