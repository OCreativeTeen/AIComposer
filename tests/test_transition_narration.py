import unittest

from gui.workflow.wf_scene_structure import (
    action_only_text, build_narrator_transition, clean_speak_action, keep_narrator_first, spoken_flat,
)


class NarratorTransitionTest(unittest.TestCase):
    def test_clean_speak_action_keeps_speech_and_round_parens(self):
        raw = '<1> 【微笑】“你好”\n<2> 「回头见」\n(点头)'
        self.assertEqual(clean_speak_action(raw), "<1> (微笑)你好\n<2> 回头见\n(点头)")
        self.assertEqual(clean_speak_action("<1>(慢慢站起)嗯…… [庭院虫鸣]"), "<1>(慢慢站起)嗯…… [庭院虫鸣]")
        self.assertEqual(spoken_flat("<1> 你好\n(点头)\n<1> 再见"), "你好再见")
        self.assertEqual(spoken_flat("<1>哈哈 [远处更鼓]"), "哈哈")

    def test_action_only_keeps_both_parenthesis_styles(self):
        self.assertEqual(action_only_text("(抬手)小姐快看（回头）"), "(抬手)（回头）")
        self.assertEqual(action_only_text("没有括号"), "")

    def test_before_puts_narrator_first_and_shifts_marks(self):
        actor, speech = build_narrator_transition(
            "man/youth/chinese/甄士隐 | woman/kids/chinese/英莲",
            "<1> (肩扛英莲，抬手指着花灯)小姐快看，前头有龙灯呢！\n<2> (高举双手)真好看",
            "元宵佳节来了。",
            "before",
            "H woman/mature/chinese/讲员甲",
        )
        self.assertEqual(
            actor,
            "H woman/mature/chinese/讲员甲 | man/youth/chinese/甄士隐 | woman/kids/chinese/英莲",
        )
        self.assertEqual(
            speech,
            "<1> 元宵佳节来了。\n<2> (肩扛英莲，抬手指着花灯)\n<3> (高举双手)",
        )

    def test_after_keeps_existing_host_and_drops_their_old_line(self):
        actor, speech = build_narrator_transition(
            "H woman/mature/chinese/讲员甲 | man/youth/chinese/甄士隐",
            "<1> 旧的解说，不要留下。\n<2> (抬手)小姐快看",
            "灯会还没完。",
            "after",
            "woman/mature/chinese/别人",
        )
        self.assertIn("讲员甲", actor)
        self.assertNotIn("别人", actor)
        self.assertEqual(speech, "<2> (抬手)\n<1> 灯会还没完。")

    def test_keep_narrator_first_keeps_spoken_lines(self):
        actor, speech = keep_narrator_first(
            "man/youth/chinese/甄士隐 | H woman/mature/chinese/讲员甲",
            "<1> 小姐快看\n<2> 元宵到了",
            "woman/mature/chinese/别人",
        )
        self.assertTrue(actor.startswith("H woman/mature/chinese/讲员甲"))
        self.assertNotIn("别人", actor)
        self.assertEqual(speech, "<2> 小姐快看\n<1> 元宵到了")

    def test_no_narrator_does_not_invent_one(self):
        self.assertIsNone(
            build_narrator_transition("man/youth/chinese/甄士隐", "<1> 你好", "一句", "before", "")
        )


if __name__ == "__main__":
    unittest.main()
