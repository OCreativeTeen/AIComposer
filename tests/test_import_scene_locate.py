"""导入视频「项目」：按文件名里的场号定位到这一场的第一段。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from gui.mp4_pick_preview_dialog import first_index_for_scene  # noqa: E402


class SceneLocateTest(unittest.TestCase):
    def test_lands_on_first_file_of_this_scene(self):
        names = [
            "clip_10000_179579080533.mp4",
            "clip_10000_179579579672.mp4",
            "clip_10100_179579080559.mp4",
            "clip_10100_179579583149.mp4",
            "zero_10000_179580000000.mp4",
            "zero_10100_179580000001.mp4",
        ]
        self.assertEqual(first_index_for_scene(names, 10100), 2)
        self.assertEqual(first_index_for_scene(names, "10000"), 0)

    def test_shorter_id_does_not_match_a_longer_one(self):
        names = ["clip_10000_1.mp4", "clip_100_2.mp4"]
        self.assertEqual(first_index_for_scene(names, 100), 1)
        self.assertEqual(first_index_for_scene(names, "10000"), 0)

    def test_missing_scene_stays_at_the_first_file(self):
        names = ["clip_10000_1.mp4", "minimax_h3_20261127.mp4"]
        self.assertEqual(first_index_for_scene(names, 10802), 0)
        self.assertEqual(first_index_for_scene(names, ""), 0)
        self.assertEqual(first_index_for_scene([], 1), 0)


if __name__ == "__main__":
    unittest.main()
