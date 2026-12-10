"""20261209: 内部视频标准是 48 fps（单一来源 utility/video_standard.py），导入 / 重编码 / 成片都是它。"""
import unittest
from unittest import mock

from utility import ffmpeg_processor as fpm
from utility import video_standard


class VideoFpsStandardTest(unittest.TestCase):
    def _fp(self, w=1920, h=1080):
        with mock.patch.object(fpm.FfmpegProcessor, "_validate_and_fix_font_path", lambda self: None):
            return fpm.FfmpegProcessor("fps_std_test", "zh", w, h)

    def test_single_source_of_truth_is_48(self):
        self.assertEqual(video_standard.STANDARD_FPS, 48)
        self.assertEqual(fpm.STANDARD_FPS, 48)
        from gui.workflow import wf_common
        self.assertEqual(wf_common.STANDARD_FPS, 48)

    def test_no_near_standard_bypass_any_more(self):
        self.assertFalse(hasattr(fpm, "FPS_ENCODE_NEAR_STANDARD_TOLERANCE"))
        fp = self._fp()
        for src in (None, 0, 12, 24, 25, 30, 47, 48, 50, 59, 60, 120, 240):
            self.assertEqual(fp._output_fps_for_resize_encode(src), 48, src)

    def test_default_encode_args_use_standard_fps_and_one_second_gop(self):
        fp = self._fp()
        args = fp._get_video_output_args()
        self.assertEqual(args[args.index("-r") + 1], "48")
        self.assertEqual(args[args.index("-g") + 1], "48")
        self.assertIn("fps=48", fp._get_scale_filter())
        self.assertIn("fps=48", fp._get_simple_scale_filter())

    def _resize(self, src_w, src_h, src_fps, w=1920, h=1080):
        fp = self._fp(w, h)
        cmds = []
        with mock.patch.object(fp, "_probe_video_size_and_fps", return_value=(src_w, src_h, src_fps)), \
             mock.patch.object(fp, "run_ffmpeg_command", side_effect=lambda c: cmds.append(c)), \
             mock.patch.object(fp, "has_audio_stream", return_value=False), \
             mock.patch.object(fp, "_check_nvenc_availability", return_value=False), \
             mock.patch.object(fpm.config, "VIDEO_IMPORT_RIFE_ENABLED", False), \
             mock.patch("utility.ffmpeg_processor.config.get_temp_file", return_value="out.mp4"):
            out = fp.resize_video("in.mp4", width=None, height=h)
        return out, cmds

    def test_resize_reencodes_to_48_whatever_the_source_fps(self):
        for src_fps in (24, 30, 50, 60):
            out, cmds = self._resize(1344, 768, src_fps)
            self.assertEqual(out, "out.mp4")
            c = cmds[0]
            self.assertEqual(c[c.index("-r") + 1], "48", src_fps)

    def test_right_size_but_wrong_fps_is_still_reencoded(self):
        for src_fps in (24, 30, 60):
            out, cmds = self._resize(1920, 1080, src_fps)
            self.assertEqual(out, "out.mp4", src_fps)
            self.assertEqual(len(cmds), 1)

    def test_right_size_and_48_fps_is_left_alone(self):
        out, cmds = self._resize(1920, 1080, 48)
        self.assertEqual(out, "in.mp4")
        self.assertEqual(cmds, [])

    def test_portrait_standard(self):
        out, cmds = self._resize(768, 1344, 24, w=1080, h=1920)
        c = cmds[0]
        self.assertEqual(c[c.index("-r") + 1], "48")
        self.assertIn("scale=1080:1920", c[c.index("-vf") + 1])


if __name__ == "__main__":
    unittest.main()

