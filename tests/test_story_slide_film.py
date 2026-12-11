# -*- coding: utf-8 -*-
"""生成节目 · 故事：一场一页是电影画面，不是对着观众讲的演示文稿。播客仍是坐着讲。"""
import unittest

import config_prompt as cp
from gui.dl.prompts_notebooklm import build_program_cast_block


def _scene():
    return {
        "caption": "客厅",
        "visual": "现代客厅，雨夜",
        "speak_action": "<1> 我们出去走走。 <2> 好。",
        "actor": "man/senior/chinese/蓝爸爸 | woman/mature/chinese/沈知遥",
    }


class StorySlideFilm(unittest.TestCase):
    def test_deck_lock_tells_notebooklm_to_perform_the_scene(self):
        lock = cp.notebooklm_deck_lock(8, "三维卡通 (Pixar-Art-Cartoon)", text="keywords", story=True)
        self.assertIn(cp.NOTEBOOKLM_STORY_SLIDE_MARK, lock)
        self.assertIn("巴别塔", lock)
        self.assertIn("不要画两个人坐着谈话", lock)
        self.assertIn("关键词印在这个场景里", lock)
        self.assertNotIn("讲述由声音讲", lock)
        staged = cp.notebooklm_deck_lock(8, "三维卡通 (Pixar-Art-Cartoon)", text="keywords", story=True, stage="蓝精灵")
        self.assertIn("蓝精灵", staged)
        plain = cp.notebooklm_deck_lock(8, "三维卡通 (Pixar-Art-Cartoon)", text="keywords")
        self.assertNotIn(cp.NOTEBOOKLM_STORY_SLIDE_MARK, plain)
        self.assertIn("讲述由声音讲", plain)

    def test_topic_box_drops_the_chat_fyi_for_a_story_film(self):
        lock = cp.notebooklm_deck_lock(3, "写实 (Realistic)", text="express", story=True)
        prompt = cp.with_notebooklm_deck_lock("long", lock)
        box = cp.notebooklm_topic_box_text("slides", "玛拿与巴别塔", prompt=prompt)
        self.assertIn("素材", box)
        self.assertIn("巴别塔", box)
        self.assertNotIn("像聊天一样", box)
        podcast = cp.with_notebooklm_deck_lock("long", cp.notebooklm_deck_lock(3, "写实 (Realistic)"))
        podcast_box = cp.notebooklm_topic_box_text("slides", "玛拿与巴别塔", prompt=podcast)
        self.assertIn("像聊天一样", podcast_box)

    def test_long_prompt_for_story_is_a_film_and_podcast_stays_a_deck(self):
        story = cp.build_slide_flow_prompt(
            target="slideshow", text="keywords", visual_style="三维卡通 (Pixar-Art-Cartoon)",
            scene_content=[_scene()], narrative="story", output="slides",
            content_source="content.pdf", mode="story", use_actor=True,
        )
        self.assertIn("故事片，一场一页", story)
        self.assertIn("大洪水就画大洪水", story)
        self.assertNotIn("演示文稿（每场一页幻灯片）", story)
        self.assertNotIn("和大家聊这件事", story)
        podcast = cp.build_slide_flow_prompt(
            target="slideshow", text="keywords", visual_style="三维卡通 (Pixar-Art-Cartoon)",
            scene_content=[_scene()], narrative="story", output="slides",
            content_source="content.pdf", mode="podcast", use_actor=True,
        )
        self.assertIn("演示文稿（每场一页幻灯片）", podcast)
        self.assertIn("和大家聊这件事", podcast)

    def test_cast_block_for_story_slides_does_not_copy_the_video_rules(self):
        people = "man/senior/chinese/蓝爸爸 | woman/mature/chinese/沈知遥"
        block = build_program_cast_block({"story_actors": people}, "故事", "slides", "panel", host_case="none")
        self.assertIn("STORY FILM", block)
        self.assertIn("source material", block)
        self.assertNotIn("the same rules the scene window and the video window", block)
        host = "H man/senior/chinese/讲员 | " + people
        hosted = build_program_cast_block({"story_actors": host}, "故事", "slides", "panel", host_case="portrait")
        self.assertIn("guest cameo", hosted)
        self.assertNotIn("lip-sync", hosted)

    def test_story_pdf_relabels_the_talk_as_source_material(self):
        from utility.content_pdf import story_pdf_field

        label, text = story_pdf_field("讲话 / Dialogue", "<1> 巴别塔要倒了。")
        self.assertIn("素材", label)
        self.assertIn("不是台词", text)
        room, _body = story_pdf_field("场景描述 / Shown", "现代客厅")
        self.assertIn("不要画", room)


if __name__ == "__main__":
    unittest.main()
