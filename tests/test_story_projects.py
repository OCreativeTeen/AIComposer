import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from utility.story_projects import projects_for_story, preserved_project_row, delete_story_project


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
