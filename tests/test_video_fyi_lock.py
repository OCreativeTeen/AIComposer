"""生场视频：Strata 打磨完以后，第一行是固定的那句，第二行是对话框里的 FYI（原样，不删字幕 / 文字）。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import config_prompt as cp  # noqa: E402

LOCK = "千万别把说话的内容写在视频画面里"
BODY = "One continuous shot of the room.\nThe woman turns toward the window."


class LockedVideoFyiTest(unittest.TestCase):
    def test_hardcode_is_first_line_and_dialog_fyi_is_second(self):
        note = "镜头再慢一点，不要切。"
        out = cp.prepend_locked_video_fyi(BODY, note)
        lines = out.splitlines()
        self.assertEqual(lines[0], LOCK)
        self.assertEqual(lines[1], note)
        self.assertIn(BODY, out)
        self.assertLess(out.index(LOCK), out.index(BODY))

    def test_caption_words_in_dialog_fyi_are_kept(self):
        note = "不要 caption，也不要字幕，别把文字写在画面里"
        out = cp.prepend_locked_video_fyi(BODY, note)
        self.assertEqual(out.splitlines()[1], note)
        self.assertEqual(cp.strip_caption_lines(note), note)

    def test_empty_or_same_as_hardcode_is_only_the_first_line(self):
        for note in ("", "   ", LOCK):
            lines = cp.prepend_locked_video_fyi(BODY, note).splitlines()
            self.assertEqual(lines[0], LOCK)
            self.assertNotEqual(lines[1], LOCK)
            self.assertTrue(lines[1].startswith("One continuous"))

    def test_already_prefixed_is_not_doubled(self):
        once = cp.prepend_locked_video_fyi(BODY, "再慢一点")
        self.assertEqual(cp.prepend_locked_video_fyi(once, "再慢一点"), once)
