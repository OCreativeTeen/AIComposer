"""Ctrl+C / Ctrl+V 只复制故事模板，不把原来的项目带过来。"""
import json
import tempfile
import unittest
from pathlib import Path

from gui.dl import list_store
from utility.story_projects import projects_for_story


class StoryCopyNoProjectsTest(unittest.TestCase):
    def test_copy_keeps_story_text_and_drops_projects(self):
        source = {
            "id": "s-original",
            "story_id": "s-original",
            "title": "信仰框架下的人生心理探索",
            "analyzed_content": "故事正文",
            "project_profile": {"pid": "p-new", "video_title": "第1集 · 误判的AI大洪水"},
            "projects": [{"pid": "p-old", "video_title": "第1集 · 自由降临"}],
            "pid": "p-new",
        }
        copied = list_store._copy_story_list_row(source, "s-copy")
        self.assertEqual(copied["id"], "s-copy")
        self.assertEqual(copied["story_id"], "s-copy")
        self.assertEqual(copied["title"], "信仰框架下的人生心理探索")
        self.assertEqual(copied["analyzed_content"], "故事正文")
        self.assertNotIn("project_profile", copied)
        self.assertNotIn("projects", copied)
        self.assertNotIn("pid", copied)
        self.assertEqual(source["project_profile"]["pid"], "p-new")
        self.assertEqual(source["projects"][0]["pid"], "p-old")

    def test_copied_story_does_not_list_the_original_projects(self):
        source = {
            "id": "s-original",
            "story_id": "s-original",
            "title": "信仰框架下的人生心理探索",
            "project_profile": {"pid": "p-new", "video_title": "误判的AI大洪水"},
            "projects": [{"pid": "p-old", "video_title": "自由降临"}],
        }
        copied = list_store._copy_story_list_row(source, "s-copy")
        with tempfile.TemporaryDirectory() as folder:
            lists = Path(folder) / "list_by_topic"
            lists.mkdir()
            (lists / "stories.json").write_text(
                json.dumps([source, copied], ensure_ascii=False),
                encoding="utf-8",
            )
            self.assertEqual(
                {item["pid"] for item in projects_for_story(folder, source)},
                {"p-old", "p-new"},
            )
            self.assertEqual(projects_for_story(folder, copied), [])


if __name__ == "__main__":
    unittest.main()
