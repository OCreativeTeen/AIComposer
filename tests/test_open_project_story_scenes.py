# -*- coding: utf-8 -*-
"""新项目还没有 scenes.json 时，主题分表的项目行没有 scene_content，要从故事行取场景。"""
import json
import os
import tempfile
import unittest
from unittest import mock

import config
import project_manager as pm
from utility import story_scenes


SCENES = [
    {"caption": "And, march!", "visual": "这一段声音所在的现场。", "actor": "woman/youth/chinese/人物1"},
    {"caption": "第二场", "visual": "现场。", "speak_action": "<1> hello"},
]


class OpenUsesStoryScenes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="story_scenes_")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, True))
        self.story_list = os.path.join(self.tmp, "story.json")
        self.topic_list = os.path.join(self.tmp, "topic.json")
        story_id = "story_demo"
        pid = "p_demo_new"
        with open(self.story_list, "w", encoding="utf-8") as f:
            json.dump([{
                "id": "s_demo",
                "story_id": story_id,
                "scene_content": SCENES,
                "project_profile": {"pid": pid, "story_id": story_id},
            }], f, ensure_ascii=False)
        with open(self.topic_list, "w", encoding="utf-8") as f:
            json.dump([{
                "id": pid,
                "story_id": story_id,
                "project_profile": {"pid": pid, "story_id": story_id, "channel": "comic"},
            }], f, ensure_ascii=False)
        self.pid = pid
        self.story_id = story_id

    def test_topic_row_without_scenes_opens_from_story(self):
        with open(self.topic_list, encoding="utf-8") as f:
            topic_row = json.load(f)[0]
        cfg = pm.project_config_from_list_item(topic_row, self.topic_list, 0)
        self.assertNotIn("scene_content", cfg)
        with mock.patch.object(pm, "iter_channel_list_json_files", return_value=[self.topic_list, self.story_list]), \
             mock.patch.object(config, "scenes_json_path", return_value=os.path.join(self.tmp, "missing", "scenes.json")):
            self.assertEqual(story_scenes.project_open_problem(cfg, pid=self.pid), "")
            filled = dict(cfg)
            self.assertTrue(pm.fill_scene_content_from_story(filled))
            self.assertEqual(len(filled["scene_content"]), 2)

    def test_existing_scenes_json_does_not_take_story_scenes(self):
        scenes_path = os.path.join(self.tmp, "scenes.json")
        with open(scenes_path, "w", encoding="utf-8") as f:
            json.dump([{"caption": "项目里的场"}], f, ensure_ascii=False)
        cfg = {"pid": self.pid, "story_id": self.story_id}
        with mock.patch.object(pm, "iter_channel_list_json_files", return_value=[self.story_list]), \
             mock.patch.object(config, "scenes_json_path", return_value=scenes_path):
            self.assertFalse(pm.fill_scene_content_from_story(cfg))
            self.assertNotIn("scene_content", cfg)
            self.assertEqual(story_scenes.project_open_problem(cfg, pid=self.pid), "")


if __name__ == "__main__":
    unittest.main()
