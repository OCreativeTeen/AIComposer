"""t494u (MWCA-18 跟进): Grok / Gemini 按讲话估算自动选 6 / 10 / 15 秒；导入按比例放慢（20 秒讲话 / 15 秒视频 = 0.75）。

ffmpeg / ffprobe 全部 mock；不生成、不联网。"""
import importlib
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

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


def _scene(path, target=20.0, backend="grok", speed=1.0):
    return {"video_speech_speed": {
        "speed": speed, "length": "15s", "normal_seconds": 0.0, "backend": backend,
        "at": round(time.time() - 60, 1), "file": os.path.basename(path),
        "no_speech": False, "target_seconds": target,
    }}


class ThresholdTest(unittest.TestCase):
    def test_boundaries(self):
        f = cp.std_length_for_speech
        self.assertEqual(f(7.0), "6s")
        self.assertEqual(f(7.01), "10s")
        self.assertEqual(f(12.0), "10s")
        self.assertEqual(f(12.01), "15s")

    def test_other_values(self):
        f = cp.std_length_for_speech
        self.assertEqual(f(0.5), "6s")
        self.assertEqual(f(5), "6s")
        self.assertEqual(f(19.5), "15s")
        self.assertEqual(f(40), "15s")
        self.assertEqual(f(0), "")  # 没有讲话：不动现在选的
        self.assertEqual(f(None), "")
        self.assertEqual(f("x"), "")

    def test_scenes_std_length_uses_speech_label_seconds(self):
        sc = {"speak_action": "<1> 你好，我们今天一起来读这一段经文，看看耶稣怎么说。"}
        secs, pick = cp.scenes_std_length([sc])
        self.assertEqual(secs, cp.scene_speech_seconds(sc))
        self.assertEqual(pick, cp.std_length_for_speech(secs))
        self.assertEqual(cp.scenes_std_length([{}]), (0.0, ""))
        with mock.patch.object(cp, "scene_speech_seconds", return_value=20.0):
            self.assertEqual(cp.scenes_std_length([{}]), (20.0, "15s"))


class RatioTest(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".mp4")
        os.close(fd)
        self.addCleanup(os.remove, self.path)

    def test_20_over_15_is_075(self):
        s, f, w = cp.stretch_speed_for(15.0, 20.0)
        self.assertEqual(s, 0.75)
        self.assertAlmostEqual(15.0 / s, 20.0)
        self.assertEqual(w, "")

    def test_plan_records_target_20(self):
        with mock.patch.object(cp, "_resolved_speech_seconds", return_value=(20.0, "估算", "")):
            target, pace, _why = cp.fixed_length_speech_plan("x", "15s")
        self.assertEqual(target, 20.0)
        self.assertEqual(pace, 0.75)

    def test_import_speed_20_15(self):
        s, why = cp.import_speed_for_video(_scene(self.path), self.path, 15.0)
        self.assertEqual(s, 0.75)
        self.assertIn("20.00", why)

    def test_short_speech_no_speedup(self):
        with mock.patch.object(cp, "_resolved_speech_seconds", return_value=(5.0, "估算", "")):
            self.assertEqual(cp.fixed_length_speech_plan("x", "6s")[:2], (0.0, 1.0))
        self.assertEqual(cp.import_speed_for_video(_scene(self.path, target=5.0), self.path, 6.0)[0], 1.0)
        self.assertEqual(cp.import_speed_for_video(_scene(self.path, target=0.0), self.path, 6.0)[0], 1.0)


class _FakeWF:
    def __init__(self, scene, dur):
        self.scene = scene
        self.scenes = [scene]
        self.ffmpeg_processor = mock.Mock()
        self.ffmpeg_processor.get_duration = mock.Mock(return_value=dur)

    def get_scene_by_index(self, _i):
        return self.scene


class ManualPreselectTest(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".mp4")
        os.close(fd)
        self.addCleanup(os.remove, self.path)

    def _gui(self, scene, dur):
        g = type("G", (wf_import.MediaImportMixin,), {})()
        g.workflow = _FakeWF(scene, dur)
        g.current_scene_index = 0
        return g

    def test_uses_dialog_range(self):
        g = self._gui(_scene(self.path), 15.0)
        with mock.patch.object(mp4_pick, "default_video_range", return_value=(0.0, 14.958)):
            s = g._recorded_speed_for_file(self.path)
        self.assertAlmostEqual(s, round(14.958 / 20.0, 4))
        self.assertAlmostEqual(14.958 / s, 20.0, delta=0.01)
        g.workflow.ffmpeg_processor.get_duration.assert_not_called()

    def test_falls_back_to_ffprobe(self):
        g = self._gui(_scene(self.path), 15.0)
        with mock.patch.object(mp4_pick, "default_video_range", side_effect=RuntimeError("no probe")):
            self.assertEqual(g._recorded_speed_for_file(self.path), 0.75)

    def test_short_speech_keeps_1(self):
        g = self._gui(_scene(self.path, target=5.0), 6.0)
        with mock.patch.object(mp4_pick, "default_video_range", return_value=(0.0, 5.958)):
            self.assertEqual(g._recorded_speed_for_file(self.path), 1.0)


class EpisodeAutoImportTest(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".mp4")
        os.close(fd)
        self.addCleanup(os.remove, self.path)

    def _run(self, scene, rng):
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
        return g._build_volume_adjusted_mp4_wav_pair.call_args.kwargs["speed"]

    def test_15s_video_20s_speech_imports_about_20s(self):
        spd = self._run(_scene(self.path), (0.0, 14.958))
        self.assertAlmostEqual(spd, round(14.958 / 20.0, 4))
        out = 14.958 / round(spd, 3)  # _build_volume_adjusted_mp4_wav_pair 把速度取 3 位小数
        self.assertAlmostEqual(out, 20.0, delta=0.05)

    def test_6s_video_5s_speech_unchanged(self):
        self.assertEqual(self._run(_scene(self.path, target=5.0), (0.0, 5.958)), 1.0)


class FfmpegCommandTest(unittest.TestCase):
    def test_trim_speed_command_setpts_atempo(self):
        fp_mod = importlib.import_module("utility.ffmpeg_processor")
        fp = object.__new__(fp_mod.FfmpegProcessor) if hasattr(fp_mod, "FfmpegProcessor") else None
        if fp is None:
            cls = next(v for k, v in vars(fp_mod).items()
                       if isinstance(v, type) and hasattr(v, "_build_trim_speed_command"))
            fp = object.__new__(cls)
        fp.has_audio_stream = lambda _p: True
        with mock.patch.object(type(fp), "_get_video_output_args", lambda self, **k: ["-r", "30"]), \
                mock.patch.object(type(fp), "_get_audio_encode_args", lambda self: ["-c:a", "aac"]), \
                mock.patch.object(type(fp), "_get_output_optimization_args", lambda self: []):
            cmd = fp._build_trim_speed_command("in.mp4", "out.mp4", 0.0, 14.958, 1.0, 0.748)
        fc = cmd[cmd.index("-filter_complex") + 1]
        self.assertIn("setpts=PTS/0.748000", fc)
        self.assertIn("atempo=0.748000", fc)
        self.assertIn("-r", cmd)


class DialogPlumbingTest(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "gui", "video_prompt_dialog.py"),
                  encoding="utf-8") as fh:
            self.src = fh.read()

    def test_on_go_picks_before_fixed_len_and_records_target(self):
        s = self.src
        i_pick = s.index("_sp_secs, _auto_len = config_prompt.scenes_std_length(scenes)")
        i_fixed = s.index('_fixed_len = _dur if (_dur in _LEN_STD and not _cfg_mm.is_minimax(backend)) else ""')
        self.assertLess(i_pick, i_fixed)  # 自动选的长度 → _fixed_len → target_seconds 照样记
        self.assertIn("config_prompt.STRETCH_TARGET_KEY: _stretch_target", s)
        self.assertIn('len_manual=_len_manual[0]', s)
        self.assertIn('not _len_manual_now', s)

    def test_ui_hooks(self):
        s = self.src
        self.assertIn('duration_var.trace_add("write", _on_len_write)', s)
        self.assertIn("_auto_pick_std_length(reset=_changed)", s)
        self.assertIn("_watch_len_scene()", s)
        self.assertIn("_set_len_quiet(_cur)", s)


if __name__ == "__main__":
    unittest.main()
