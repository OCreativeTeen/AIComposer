"""播放位置：用播放点前面或后面的音频，配整段加速后的画面。"""
import ast
import os
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = Path(ROOT, "gui/workflow/wf_timeline.py").read_text(encoding="utf-8-sig")


def _func(name):
    tree = ast.parse(SRC)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            code = ast.get_source_segment(SRC, node)
            ns = {}
            exec(compile(code, "wf_timeline.py", "exec"), ns)
            return ns[name]
    raise KeyError(name)


class RefitWindowTest(unittest.TestCase):
    def test_head_keeps_the_front_and_tail_keeps_the_rest(self):
        window = _func("refit_audio_window")
        self.assertEqual(window(10, 4.5, True), (0.0, 4.5))
        self.assertEqual(window(10, 4.5, False), (4.5, 5.5))

    def test_short_side_is_not_used(self):
        window = _func("refit_audio_window")
        self.assertIsNone(window(10, 0.05, True))
        self.assertIsNone(window(10, 9.9, False))
        self.assertIsNone(window(0.1, 0.05, True))

    def test_fade_shrinks_with_the_piece(self):
        fade = _func("refit_fade_seconds")
        self.assertEqual(fade(4.5), 0.35)
        self.assertEqual(fade(0.4), 0.1)
        self.assertEqual(fade(0.1), 0.0)

    def test_dialog_offers_both_sides(self):
        self.assertIn('text="用前面的音频配整段画面（加速，淡入）"', SRC)
        self.assertIn('text="用后面的音频配整段画面（加速，淡入）"', SRC)
        self.assertIn("adjust_video_to_duration", SRC)
        self.assertIn("audio_cut_fade", SRC)


if __name__ == "__main__":
    unittest.main()
