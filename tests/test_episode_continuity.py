"""本集理顺讲话：只写回 speak_action。"""
import unittest

from utility.episode_continuity import apply_speak_action_fixes, parse_continuity_reply


class ApplyFixesTest(unittest.TestCase):
    def test_only_speak_action_changes(self):
        scenes = [
            {"id": 1, "visual": "门口", "actor": "人物1:甲", "speak_action": "<1>我走了。"},
            {"id": 2, "visual": "门口", "actor": "人物1:甲", "speak_action": "<1>我再去找他。"},
        ]
        changed = apply_speak_action_fixes(scenes, [
            {
                "id": 2,
                "speak_action": "<1>人已经送走了，不必再追。",
                "visual": "不该写上",
                "actor": "人物9:乙",
            },
        ])
        self.assertEqual(changed, [2])
        self.assertEqual(scenes[0]["speak_action"], "<1>我走了。")
        self.assertEqual(scenes[0]["visual"], "门口")
        self.assertEqual(scenes[0]["actor"], "人物1:甲")
        self.assertEqual(scenes[1]["speak_action"], "<1>人已经送走了，不必再追。")
        self.assertEqual(scenes[1]["visual"], "门口")
        self.assertEqual(scenes[1]["actor"], "人物1:甲")

    def test_same_text_unknown_id_and_blank_are_skipped(self):
        scenes = [{"id": 7, "visual": "堂", "actor": "人物1:甲", "speak_action": "<1>好。"}]
        changed = apply_speak_action_fixes(scenes, [
            {"id": 7, "speak_action": "<1>好。"},
            {"id": 7, "speak_action": "   "},
            {"id": 99, "speak_action": "<1>别人。"},
            {"speak_action": "<1>没有编号。"},
        ])
        self.assertEqual(changed, [])
        self.assertEqual(scenes[0]["speak_action"], "<1>好。")
        self.assertEqual(scenes[0]["actor"], "人物1:甲")

    def test_parse_fenced_json(self):
        parsed = parse_continuity_reply('说明\n```json\n[{"id": 3, "speak_action": "<1>改过"}]\n```')
        self.assertEqual(parsed, [{"id": 3, "speak_action": "<1>改过"}])


if __name__ == "__main__":
    unittest.main()
