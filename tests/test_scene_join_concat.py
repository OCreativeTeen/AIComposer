# -*- coding: utf-8 -*-
"""成片场间一次接完：停顿、转场和帧数要和逐场拼接一致。"""
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from utility import ffmpeg_processor as fpm
from utility.ffmpeg_processor import ffmpeg_path


class SceneJoinConcatTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.fp = cls._processor()
        cls.clips = [
            cls._make("a.mp4", "red", 1.2, 24, "640x360"),
            cls._make("b.mp4", "green", 1.0, 30, "320x240"),
            cls._make("c.mp4", "blue", 0.8, 25, "400x300"),
            cls._make("d.mp4", "yellow", 1.1, 24, "640x360"),
        ]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def _processor(cls):
        with mock.patch.object(fpm.FfmpegProcessor, "_validate_and_fix_font_path", lambda self: None):
            return fpm.FfmpegProcessor("scene_join_concat_test", "zh", 320, 180)

    @classmethod
    def _make(cls, name, color, dur, fps, size):
        path = os.path.join(cls.tmp.name, name)
        subprocess.run(
            [
                ffmpeg_path, "-y", "-f", "lavfi",
                "-i", f"color=c={color}:s={size}:d={dur}:r={fps}",
                "-pix_fmt", "yuv420p", path,
            ],
            check=True,
            capture_output=True,
        )
        return path

    def _frames(self, path):
        return self.fp._count_video_frames(path)

    def _raw(self, path):
        result = subprocess.run(
            [ffmpeg_path, "-v", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            check=True,
            capture_output=True,
        )
        return result.stdout

    def _pairwise(self, paths, kinds):
        current = paths[0]
        for index, right in enumerate(paths[1:]):
            current = self.fp._join_pair(current, right, kinds[index])
        return current

    def _assert_same_join(self, kinds):
        paths = self.clips[: len(kinds) + 1]
        old = self._pairwise(paths, kinds)
        new = self.fp.concat_by_scene_joins(paths, kinds)
        self.assertEqual(self._frames(old), self._frames(new))
        old_raw, new_raw = self._raw(old), self._raw(new)
        self.assertEqual(len(old_raw), len(new_raw))
        frame_bytes = 320 * 180 * 3
        center = (90 * 320 + 160) * 3
        for offset in range(0, len(old_raw), frame_bytes):
            old_px = old_raw[offset + center : offset + center + 3]
            new_px = new_raw[offset + center : offset + center + 3]
            self.assertEqual(old_px, new_px)

    def test_two_scene_joins_match_pairwise(self):
        for kind in ("cut", "fade", "hold", "hold3", "black", "white", "black3", "white3"):
            with self.subTest(kind=kind):
                self._assert_same_join([kind])

    def test_chained_joins_match_pairwise(self):
        for kinds in (
            ["fade", "fade", "fade"],
            ["cut", "cut", "cut"],
            ["fade", "cut", "black"],
            ["white", "hold", "hold3"],
            ["black", "white", "black3"],
            ["hold", "hold3", "fade"],
        ):
            with self.subTest(kinds=kinds):
                self._assert_same_join(kinds)
