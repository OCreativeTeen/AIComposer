# -*- coding: utf-8 -*-
"""按秒数从视频取一帧：小于等于 0 取第一帧，大于等于长度取最后一帧。"""
import os
import subprocess
import tempfile
import unittest

from utility.ffmpeg_processor import FfmpegProcessor, ffmpeg_path


class ExtractFrameAtTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.video = os.path.join(cls.tmp.name, "clip.mp4")
        subprocess.run(
            [
                ffmpeg_path, "-y",
                "-f", "lavfi", "-i", "color=c=red:s=64x64:d=1",
                "-f", "lavfi", "-i", "color=c=blue:s=64x64:d=1",
                "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0",
                "-pix_fmt", "yuv420p",
                cls.video,
            ],
            check=True,
            capture_output=True,
        )
        cls.fp = FfmpegProcessor("test_extract_frame_at", "chinese")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _color(self, path):
        from PIL import Image

        with Image.open(path) as im:
            pixel = im.convert("RGB").getpixel((8, 8))
        return pixel

    def test_zero_and_negative_take_the_first_frame(self):
        first = self.fp.extract_frame_at(self.video, 0)
        early = self.fp.extract_frame_at(self.video, -3)
        self.assertTrue(first and os.path.isfile(first))
        red = self._color(first)
        self.assertGreater(red[0], red[2])
        self.assertGreater(self._color(early)[0], self._color(early)[2])

    def test_past_the_end_takes_the_last_frame(self):
        last = self.fp.extract_frame_at(self.video, 99)
        blue = self._color(last)
        self.assertGreater(blue[2], blue[0])

    def test_middle_second_is_inside_the_video(self):
        mid = self.fp.extract_frame_at(self.video, 1.2)
        self.assertTrue(mid and os.path.isfile(mid))
        blue = self._color(mid)
        self.assertGreater(blue[2], blue[0])


if __name__ == "__main__":
    unittest.main()
