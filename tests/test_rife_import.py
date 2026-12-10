"""20261209: 导入时低帧率视频走 RIFE 补帧（引擎用 mock），>=40fps 和补帧失败时走 ffmpeg。"""
import json
import os
import tempfile
import unittest
from unittest import mock

import config
from utility import ffmpeg_processor as fpm
from utility import rife_interpolator as ri


class ShouldInterpolateTest(unittest.TestCase):
    def test_threshold_40(self):
        with mock.patch.object(config, "VIDEO_IMPORT_RIFE_ENABLED", True), \
             mock.patch.object(config, "VIDEO_IMPORT_RIFE_MAX_SRC_FPS", 40.0):
            for f in (12, 23.976, 24, 25, 29.97, 30, 39):
                self.assertTrue(ri.should_interpolate(f), f)
            for f in (None, 0, 40, 48, 50, 59.94, 60, 120, "x"):
                self.assertFalse(ri.should_interpolate(f), f)

    def test_toggle_off(self):
        with mock.patch.object(config, "VIDEO_IMPORT_RIFE_ENABLED", False):
            self.assertFalse(ri.should_interpolate(24))

    def test_config_defaults(self):
        self.assertTrue(hasattr(config, "VIDEO_IMPORT_RIFE_ENABLED"))
        self.assertEqual(config.VIDEO_IMPORT_RIFE_MAX_SRC_FPS, 40.0)
        self.assertTrue(ri.rife_script().endswith(os.path.join("tools", "rife", "rife_interp.py")))


class ResizeRouteTest(unittest.TestCase):
    def _fp(self, w=1920, h=1080):
        with mock.patch.object(fpm.FfmpegProcessor, "_validate_and_fix_font_path", lambda self: None):
            return fpm.FfmpegProcessor("rife_test", "zh", w, h)

    def _resize(self, src_w, src_h, src_fps, rife_ok=True, enabled=True, h=1080, startx=None):
        fp = self._fp(1920 if src_w > src_h else 1080, h)
        cmds, rife_calls = [], []

        def fake_rife(video_path, output_path, fps, vf, enc, has_audio, ffmpeg="ffmpeg", ffprobe="ffprobe"):
            rife_calls.append(dict(fps=fps, vf=vf, enc=enc, has_audio=has_audio))
            return {"frames_out": 1} if rife_ok else None

        with mock.patch.object(fp, "_probe_video_size_and_fps", return_value=(src_w, src_h, src_fps)), \
             mock.patch.object(fp, "run_ffmpeg_command", side_effect=lambda c: cmds.append(c)), \
             mock.patch.object(fp, "has_audio_stream", return_value=True), \
             mock.patch.object(fp, "get_resolution", return_value=(src_w, src_h)), \
             mock.patch.object(fp, "_check_nvenc_availability", return_value=False), \
             mock.patch.object(config, "VIDEO_IMPORT_RIFE_ENABLED", enabled), \
             mock.patch.object(ri, "interpolate_and_encode", side_effect=fake_rife), \
             mock.patch("utility.ffmpeg_processor.config.get_temp_file", return_value="out.mp4"):
            out = fp.resize_video("in.mp4", width=None, height=h, startx=startx)
        return out, cmds, rife_calls

    def test_low_fps_uses_rife_not_ffmpeg(self):
        for f in (24, 25, 30):
            out, cmds, rc = self._resize(1344, 768, f)
            self.assertEqual(out, "out.mp4")
            self.assertEqual(cmds, [], f)
            self.assertEqual(len(rc), 1)
            self.assertEqual(rc[0]["fps"], 48)
            self.assertEqual(rc[0]["vf"], "scale=1920:1080")
            self.assertTrue(rc[0]["has_audio"])
            enc = rc[0]["enc"]
            self.assertEqual(enc[enc.index("-r") + 1], "48")
            self.assertIn("-c:a", enc)

    def test_portrait_low_fps(self):
        out, cmds, rc = self._resize(768, 1344, 24, h=1920)
        self.assertEqual(rc[0]["vf"], "scale=1080:1920")

    def test_crop_filter_passed_to_rife(self):
        out, cmds, rc = self._resize(1344, 768, 24, startx=10)
        self.assertTrue(rc[0]["vf"].startswith("crop="))

    def test_high_fps_uses_ffmpeg(self):
        for f in (50, 60):
            out, cmds, rc = self._resize(1920, 1080, f)
            self.assertEqual(rc, [], f)
            self.assertEqual(len(cmds), 1)
            self.assertEqual(cmds[0][cmds[0].index("-r") + 1], "48")

    def test_rife_failure_falls_back_to_ffmpeg(self):
        out, cmds, rc = self._resize(1344, 768, 24, rife_ok=False)
        self.assertEqual(len(rc), 1)
        self.assertEqual(out, "out.mp4")
        self.assertEqual(len(cmds), 1)
        self.assertEqual(cmds[0][cmds[0].index("-r") + 1], "48")

    def test_toggle_off_uses_ffmpeg(self):
        out, cmds, rc = self._resize(1344, 768, 24, enabled=False)
        self.assertEqual(rc, [])
        self.assertEqual(len(cmds), 1)

    def test_already_48_untouched(self):
        out, cmds, rc = self._resize(1920, 1080, 48)
        self.assertEqual(out, "in.mp4")
        self.assertEqual((cmds, rc), ([], []))


class InterpolateAndEncodeTest(unittest.TestCase):
    """mock 掉子进程，检查命令行、进度解析、失败处理。"""

    class _P:
        def __init__(self, lines, rc):
            self.stdout = iter(lines); self._rc = rc
        def wait(self):
            return self._rc
        def kill(self):
            pass

    def _run(self, lines, rc=0, make_file=True, missing=None):
        d = tempfile.mkdtemp()
        out = os.path.join(d, "o.mp4")
        if make_file:
            with open(out, "wb") as f:
                f.write(b"x")
        seen = {}

        def popen(cmd, **kw):
            seen["cmd"] = cmd
            return self._P(lines, rc)
        with mock.patch.object(ri, "unavailable_reason", return_value=missing), \
             mock.patch.object(ri.subprocess, "Popen", side_effect=popen):
            res = ri.interpolate_and_encode("in.mp4", out, 48, "scale=1920:1080", ["-r", "48"], True)
        return res, seen.get("cmd")

    def test_success(self):
        r = {"src_fps": "30", "dst_fps": 48, "frames_in": 450, "frames_out": 720, "interpolated": 630}
        res, cmd = self._run(["PROGRESS 10 720\n", "PROGRESS 720 720\n", "RESULT " + json.dumps(r) + "\n"])
        self.assertEqual(res["frames_out"], 720)
        self.assertEqual(cmd[cmd.index("--fps") + 1], "48")
        self.assertEqual(cmd[cmd.index("--vf") + 1], "scale=1920:1080")
        self.assertEqual(json.loads(cmd[cmd.index("--enc-args") + 1]), ["-r", "48"])
        self.assertEqual(cmd[cmd.index("--audio") + 1], "1")

    def test_nonzero_rc_fails(self):
        res, _ = self._run(["Traceback boom\n"], rc=1)
        self.assertIsNone(res)

    def test_no_result_line_fails(self):
        res, _ = self._run(["PROGRESS 1 2\n"], rc=0)
        self.assertIsNone(res)

    def test_missing_output_fails(self):
        res, _ = self._run(["RESULT {}\n"], rc=0, make_file=False)
        self.assertIsNone(res)

    def test_unavailable_does_not_spawn(self):
        res, cmd = self._run([], missing="找不到")
        self.assertIsNone(res)
        self.assertIsNone(cmd)


if __name__ == "__main__":
    unittest.main()
