# -*- coding: utf-8 -*-
"""场景生成：光标在某一条上时，可以只把这一条再拆细。"""
import unittest

from gui.dl.prompts_notebooklm import split_current_scene_prompt


class SplitCurrentScenePrompt(unittest.TestCase):
    def test_timed_scene_keeps_its_window_and_the_chosen_length(self):
        scene = {
            "episode": "1",
            "caption": "放下重筐走进大雨",
            "start": 955.0,
            "end": 1234.56,
            "speak_action": "我们这个社会啊。现在在充斥着大量毫无意义的操作工作。",
            "visual": "现代简约家庭客厅",
            "actor": "man/senior/chinese/蓝爸爸",
        }
        text = split_current_scene_prompt(scene, 10, 30)
        self.assertIn("ONE existing scene", text)
        self.assertIn("Split by meaning first", text)
        self.assertIn("10.12 to 30.17 seconds", text)
        self.assertIn("955.00", text)
        self.assertIn("1234.56", text)
        self.assertIn("放下重筐走进大雨", text)
        self.assertIn("Do not rewrite the spoken words", text)

    def test_scene_without_times_does_not_invent_them(self):
        text = split_current_scene_prompt({"caption": "只有文字"}, 15, 40)
        self.assertIn("Do not invent start or end", text)
        self.assertIn("15.08 to 40.58 seconds", text)


if __name__ == "__main__":
    unittest.main()
