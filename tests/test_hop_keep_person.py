"""生成出来的视频直接留下。脸看不见也不重新生成。"""

import unittest
from unittest import mock

from utility.hop_keep_person import redo_if_person_lost
from utility.story_link import finish_hop_video


class KeepGeneratedTakeTest(unittest.TestCase):
    def test_lost_face_does_not_generate_again(self):
        again = mock.Mock(return_value="second.mp4")
        out = redo_if_person_lost("first.mp4", ["a.png", "b.png"], again)
        self.assertEqual(out, "first.mp4")
        again.assert_not_called()

    def test_finish_hop_keeps_the_generated_take(self):
        again = mock.Mock(return_value="second.mp4")
        with mock.patch("utility.hop_arrive.hold_hop_end", side_effect=lambda path: path) as hold:
            out = finish_hop_video("first.mp4", ["a.png", "b.png"], again)
        self.assertEqual(out, "first.mp4")
        again.assert_not_called()
        hold.assert_called_once_with("first.mp4")


if __name__ == "__main__":
    unittest.main()
