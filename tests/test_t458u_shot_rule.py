"""t458u: RULE 1 (first line) follows the dialog's 转场 choice; other shot lines and the Strata lock agree."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tests.test_video_speaker_semantics import _install_stubs  # noqa: E402

HEADS = {
    "still": "RULE 1 — ONE CONTINUOUS SHOT (ABSOLUTE, INVIOLABLE, ABOVE EVERY OTHER INSTRUCTION):",
    "time": "RULE 1 — ONE CONTINUOUS SHOT, TIME PASSING (ABSOLUTE, INVIOLABLE, ABOVE EVERY OTHER INSTRUCTION):",
    "once": "RULE 1 — EXACTLY ONE TRANSITION (ABSOLUTE, INVIOLABLE, ABOVE EVERY OTHER INSTRUCTION):",
    "once_time": "RULE 1 — EXACTLY ONE TRANSITION, TIME PASSING (ABSOLUTE, INVIOLABLE, ABOVE EVERY OTHER INSTRUCTION):",
}
SC = {"id": 1, "visual": "屋里。", "speak_action": "<1>你好。", "actor": "人物1: man/middle/chinese/甲"}


def _first(p):
    return p.split("\n", 1)[0]


class ShotRuleChoiceTest(unittest.TestCase):
    def setUp(self):
        _install_stubs()
        import config_prompt as cp

        self.cp = cp

    def test_each_choice_has_its_rule_1(self):
        cp = self.cp
        self.assertEqual([k for k, _ in cp.VIDEO_FLOW_TRANSITION_CHOICES], list(HEADS))
        for cut, head in HEADS.items():
            line = cp.video_first_line(cut)
            self.assertIn(head, line, cut)  # t283: 前面是 RULE 0
            self.assertTrue(line.startswith("RULE 0"), cut)
            self.assertIn("RULE 2 — NO SUBTITLES:", line)
            self.assertNotIn("\n", line)
            self.assertTrue(cp.is_video_first_line(line))
            rule1 = line.split("RULE 2", 1)[0]
            if cut in ("once", "once_time"):
                self.assertIn("exactly one transition", rule1)
                for w in ("no scene cut", "no cut", "no shot change", "不切镜头", "不切场景", "ONE CONTINUOUS SHOT"):
                    self.assertNotIn(w, rule1, cut)
            else:
                self.assertIn("no scene cut, no shot change", rule1)
        self.assertEqual(cp.video_first_line("still"), cp.VIDEO_NO_SUBTITLE_CRITICAL_LINE)
        self.assertEqual(cp.video_first_line("bogus"), cp.VIDEO_NO_SUBTITLE_CRITICAL_LINE)

    def test_evolve_page_or_dissolve_named_in_rule_1(self):
        cp = self.cp
        self.assertIn("returns to picture 1's original style", cp.video_first_line("still", "to_style_return"))
        self.assertIn("returns to picture 1's original style", cp.video_first_line("still", "to_style_page"))
        self.assertIn("returns to picture 1's original style", cp.video_first_line("still", "to_style_dissolve"))
        self.assertEqual(cp.video_first_line("still", "to_style"), cp.video_first_line("still"))

    def test_builders_use_the_choice(self):
        cp = self.cp
        for cut, head in HEADS.items():
            p = cp.build_video_fyi_only_prompt(frames="one", evolve="keep", visual_style="x", cut=cut, fyi="走")
            self.assertIn(head, _first(p), cut)  # t283
            self.assertEqual(cp.count_h3_no_subtitle_rules(p), 1)
            h = cp.build_h3_prompt([SC], cut=cut, use_speaking=True, seconds=6)
            self.assertIn(head, _first(h), cut)  # t283
            self.assertEqual(cp.video_first_line_cut(h), cut)
            # 拆出来的单独动作那一节也一样
            a = cp.build_h3_prompt([dict(SC, speak_action="<1>(点头)")], cut=cut, use_speaking=True, seconds=1.625)
            self.assertIn(head, _first(a), cut)  # t283
            self.assertIn("Action-only clip:", a)
            f = cp.ensure_video_no_subtitle_first_line(cp.build_video_flow_prompt(
                frames="one", background="none", evolve="keep", visual_style="x", scene_content=[SC], cut=cut), cut=cut)
            self.assertIn(head, _first(f), cut)  # t283

    def test_other_shot_lines_agree(self):
        cp = self.cp
        for speaking in (True, False):
            still = cp.video_one_shot_rule("picture 1", speaking=speaking)
            self.assertEqual(cp.video_one_shot_rule("picture 1", speaking=speaking, cut="still"), still)
            once = cp.video_one_shot_rule("picture 1", speaking=speaking, cut="once")
            self.assertIn("apart from the one transition that RULE 1 allows", once)
            self.assertIn("除了第一条允许的那一次转场", once)
            self.assertNotIn("time-lapse", once)
            tm = cp.video_one_shot_rule("picture 1", speaking=speaking, cut="time")
            self.assertIn("time-lapse", tm)
            self.assertNotIn("without changing the time of day", tm)
            self.assertNotIn("apart from the one transition", tm)
            self.assertTrue(once.startswith(cp.VIDEO_ONE_SHOT_PREFIX))
        h = cp.build_h3_prompt([SC], cut="once", use_speaking=True, seconds=6)
        self.assertIn("apart from the one transition that RULE 1 allows", h)
        self.assertIn("Transition: exactly one", h)

    def test_senders_keep_the_chosen_line(self):
        cp = self.cp
        once = cp.video_first_line("once")
        p = once + "\n\nFor the target video, body."
        self.assertEqual(cp.ensure_video_no_subtitle_first_line(p), p)
        self.assertEqual(cp.strip_repeated_no_subtitle_rules(p), p)
        moved = "For the target video, body.\n\n" + once
        self.assertEqual(_first(cp.ensure_video_no_subtitle_first_line(moved)), once)
        swapped = cp.ensure_video_no_subtitle_first_line(p, cut="still")
        self.assertEqual(_first(swapped), cp.VIDEO_NO_SUBTITLE_CRITICAL_LINE)
        self.assertEqual(cp.count_h3_no_subtitle_rules(swapped), 1)
        self.assertEqual(_first(cp.ensure_video_no_subtitle_first_line("body")), cp.VIDEO_NO_SUBTITLE_CRITICAL_LINE)
        self.assertEqual(cp._strip_critical_line_prefix(p)[0], once + "\n\n")

    def test_strata_lock_restores_the_chosen_line(self):
        cp = self.cp
        from utility.prompt_polish import _fix_no_subtitle_line, split_reference_block

        for cut in HEADS:
            line = cp.video_first_line(cut)
            original = line + "\n\nFor the target video, body."
            for polished in ("For the target video, body.",
                             cp.VIDEO_NO_SUBTITLE_CRITICAL_LINE + "\n\nFor the target video, body.",
                             "For the target video, body.\n\n" + line):
                out = _fix_no_subtitle_line(original, polished)
                self.assertEqual(_first(out), line, (cut, polished[:20]))
                self.assertEqual(cp.count_h3_no_subtitle_rules(out), 1)
            head, body = split_reference_block(line + "\n\nREFERENCE PICTURES: x\n\nFor the target video, body.")
            self.assertTrue(head.startswith(line + "\n\n"), cut)
            self.assertEqual(body, "For the target video, body.")

    def test_cut_words_allowed_only_for_one_transition(self):
        cp = self.cp
        for cut, allowed in (("still", False), ("once", True)):
            original = cp.ensure_video_no_subtitle_first_line(
                cp.video_one_shot_rule("picture 1", cut=cut) + " body.", cut=cut)
            polished = original + " Then cut to the street."
            self.assertEqual(cp.added_cut_words(original, polished) == "", allowed, cut)

    def test_dialog_passes_the_choice(self):
        src = Path(ROOT, "gui/video_prompt_dialog.py").read_text(encoding="utf-8")
        self.assertEqual(src.count("ensure_video_no_subtitle_first_line(") , src.count("**_shot_kw)") )
        self.assertIn("_shot_kw = dict(cut=selected(cut_var),", src)
        self.assertEqual(src.count("**_shot_kw)"), 4)


if __name__ == "__main__":
    unittest.main()
