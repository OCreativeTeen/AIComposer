import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from utility.story_list_store import find_story_row
from utility.story_projects import (
    config_row_for_pid,
    delete_story_project,
    fold_extra_project_rows,
    is_extra_project_row,
    preserved_project_row,
    projects_for_story,
    remember_previous_project,
    upsert_project_profile,
)
from project_manager import apply_project_name_to_row


class StoryProjectTest(unittest.TestCase):
    def test_new_project_preserves_old_binding_and_story_identity(self):
        source = {"id": "s1", "story_id": "s1",
                  "project_profile": {"pid": "p1", "video_title": "Original"}}
        retained = preserved_project_row(source)
        self.assertNotEqual(retained["id"], source["id"])
        self.assertEqual(retained["story_id"], "s1")
        self.assertEqual(retained["project_profile"]["pid"], "p1")
        with tempfile.TemporaryDirectory() as folder:
            channel = Path(folder)
            lists = channel / "list_by_topic"
            lists.mkdir()
            source["project_profile"] = {"pid": "p2", "video_title": "Second"}
            file = lists / "stories.json"
            file.write_text(json.dumps([source, retained]), encoding="utf-8")
            projects = projects_for_story(folder, source)
            self.assertEqual({item["title"] for item in projects}, {"Original", "Second"})
            data = channel / "project/p1/media"
            data.mkdir(parents=True)
            (data / "scene.txt").write_text("media")
            shared = channel / "avatar/s1"
            shared.mkdir(parents=True)
            (shared / "portrait.png").write_bytes(b"portrait")

            def edit(path, action):
                rows = json.loads(Path(path).read_text())
                action(rows)
                Path(path).write_text(json.dumps(rows))
            with patch.dict("sys.modules", {"config": SimpleNamespace(edit_channel_list_json=edit)}):
                trash = delete_story_project(folder, "s1", "p1")
                with self.assertRaises(ValueError):
                    delete_story_project(folder, "s1", "../outside")
            self.assertTrue((Path(trash) / "media/scene.txt").is_file())
            self.assertTrue((shared / "portrait.png").is_file())
            self.assertEqual([p["pid"] for p in projects_for_story(folder, source)], ["p2"])

    def test_failed_delete_restores_project_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "list_by_topic").mkdir()
            (root / "list_by_topic/one.json").write_text(
                json.dumps([{"id": "s", "project_profile": {"pid": "p"}}]))
            (root / "project/p").mkdir(parents=True)
            def fail(*args):
                raise OSError("save failed")
            with patch.dict("sys.modules", {"config": SimpleNamespace(edit_channel_list_json=fail)}):
                with self.assertRaises(OSError):
                    delete_story_project(folder, "s", "p")
            self.assertTrue((root / "project/p").is_dir())

    def test_another_project_stays_on_the_story_and_does_not_rename_it(self):
        story = {"id": "s1", "story_id": "s1", "title": "冯渊案",
                 "project_profile": {"pid": "p1", "video_title": "第一段", "story_id": "s1"}}
        remember_previous_project(story)
        story["project_profile"] = {"pid": "p2", "video_title": "第二段", "story_id": "s1"}
        self.assertEqual(story["id"], "s1")
        self.assertFalse(is_extra_project_row(story))
        with tempfile.TemporaryDirectory() as folder:
            lists = Path(folder) / "list_by_topic"
            lists.mkdir()
            (lists / "stories.json").write_text(json.dumps([story]), encoding="utf-8")
            projects = projects_for_story(folder, story)
        self.assertEqual([item["pid"] for item in projects], ["p1", "p2"])
        self.assertEqual([item["title"] for item in projects], ["第一段", "第二段"])
        apply_project_name_to_row(story, "改了第二段", "p2")
        self.assertEqual(story["title"], "冯渊案")
        self.assertEqual(story["projects"][0]["video_title"], "第一段")
        self.assertEqual(story["project_profile"]["video_title"], "改了第二段")
        apply_project_name_to_row(story, "改了第一段", "p1")
        self.assertEqual(story["project_profile"]["video_title"], "改了第二段")
        self.assertEqual(story["projects"][0]["video_title"], "改了第一段")
        rows = [story, {"id": "story_copy", "story_id": "s1", "project_profile": {"pid": "p1", "video_title": "旧行"}}]
        self.assertTrue(is_extra_project_row(rows[1]))
        self.assertIs(find_story_row(rows, pid="p1"), story)
        upsert_project_profile(story, {"pid": "p1", "video_title": "写回第一段", "story_id": "s1"})
        self.assertEqual(story["project_profile"]["pid"], "p2")
        self.assertEqual(story["projects"][0]["video_title"], "写回第一段")

    def test_split_comic_rows_fold_back_into_one_story(self):
        rows = [
            {"id": "keep", "story_id": "keep", "title": "别的故事"},
            {"id": "story_a", "story_id": "p1", "title": "紅塵權網誤初心",
             "scene_source_range": {"start": 28, "end": 41},
             "project_profile": {"pid": "p1", "video_title": "紅塵權網誤初心"}},
            {"id": "story_b", "story_id": "p1", "title": "恩義終成煙雲散",
             "scene_source_range": {"start": 16, "end": 27},
             "project_profile": {"pid": "p2", "video_title": "紅樓夢 · 甄家痛失英蓮"}},
            {"id": "story_c", "story_id": "p1", "title": "馮淵案",
             "scene_source_range": {"start": 45, "end": 60},
             "project_profile": {"pid": "p3", "video_title": "第1集 · 馮淵初見"}},
        ]
        self.assertTrue(fold_extra_project_rows(rows))
        self.assertEqual([row["id"] for row in rows], ["keep", "p1"])
        story = rows[1]
        self.assertEqual(story["title"], "馮淵案")
        self.assertEqual(story["story_id"], "p1")
        self.assertEqual(story["project_profile"]["video_title"], "第1集 · 馮淵初見")
        self.assertEqual([item["pid"] for item in story["projects"]], ["p1", "p2"])
        self.assertEqual(story["projects"][0]["scene_source_range"]["start"], 28)
        opened = config_row_for_pid(story, "p2")
        self.assertEqual(opened["project_profile"]["pid"], "p2")
        self.assertEqual(opened["scene_source_range"]["start"], 16)
        self.assertFalse(fold_extra_project_rows(rows))

    def test_template_copy_keeps_its_own_scenes(self):
        template = {"id": "faith-default", "story_id": "faith-default", "title": "模板"}
        story = {
            "id": "s202612091756476822",
            "story_id": "faith-default",
            "title": "囤積智慧",
            "scene_content": [{"caption": "第1集", "visual": "蘑菇村"}],
            "project_profile": {"pid": "pnew", "video_title": "囤积智慧的困境与出路"},
        }
        rows = [template, story]
        self.assertFalse(is_extra_project_row(story))
        self.assertFalse(fold_extra_project_rows(rows))
        self.assertEqual([row["id"] for row in rows], ["faith-default", "s202612091756476822"])
        self.assertEqual(rows[1]["scene_content"][0]["caption"], "第1集")

    def test_project_save_keeps_story_scenes_and_records_project_path(self):
        from project_manager import sync_channel_list_item_from_full_config

        story = {
            "id": "s1",
            "story_id": "s1",
            "title": "原稿",
            "scene_content": [{"caption": "原来的一场", "visual": "村口"}],
            "projects": [{"pid": "p-old", "channel": "counseling", "video_title": "上一个"}],
        }
        sync_channel_list_item_from_full_config(story, {
            "pid": "p-new",
            "channel": "counseling",
            "video_title": "这个项目",
            "scene_content": [{"caption": "拆开以后", "visual": "不该写回故事", "clip": "x.mp4"}],
            "analyzed_content": "分析还在",
        })
        self.assertEqual(story["scene_content"][0]["caption"], "原来的一场")
        self.assertNotIn("clip", story["scene_content"][0])
        self.assertEqual(story["analyzed_content"], "分析还在")
        self.assertEqual(story["project_profile"]["pid"], "p-new")
        new_path = story["project_profile"]["project_path"].replace("/", "\\")
        old_path = story["projects"][0]["project_path"].replace("/", "\\")
        self.assertTrue(new_path.endswith("counseling\\project\\p-new"), new_path)
        self.assertTrue(old_path.endswith("counseling\\project\\p-old"), old_path)
