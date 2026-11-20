import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

from utility import story_resources as resources
from utility.migrate_story_resources import run


class StoryResourcesTest(unittest.TestCase):
    def test_identity_is_shared_across_project_replacements(self):
        row = {"id": "story-alpha", "project_profile": {"pid": "project-one"}}
        self.assertEqual(resources.bind_story(row), "story-alpha")
        row["project_profile"] = {"pid": "project-two"}
        self.assertEqual(resources.bind_story(row), "story-alpha")
        self.assertEqual(row["project_profile"]["story_id"], "story-alpha")
        for invalid in ("../outside", "a/b", "..", "a:b"):
            with self.assertRaises(ValueError):
                resources.safe_id(invalid)

    def test_global_duplicates_are_repaired_and_project_pid_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            other = root / "other/list_by_topic/one.json"
            other.parent.mkdir(parents=True)
            other.write_text(json.dumps([{"id": "repeat"}]), encoding="utf-8")
            rows = [{"id": "repeat", "project_profile": {"pid": "pid-one"}}, {"id": "repeat"}]
            resources.ensure_unique_ids(folder, str(root / "comic/list_by_topic/two.json"), rows)
            self.assertEqual(len({row["id"] for row in rows}), 2)
            self.assertNotIn("repeat", {row["id"] for row in rows})
            self.assertEqual(rows[0]["project_profile"]["pid"], "pid-one")

    def test_two_projects_resolve_to_one_story_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            channel = Path(folder) / "comic"
            lists = channel / "list_by_topic"
            lists.mkdir(parents=True)
            rows = [{"id": "row-one", "story_id": "shared-story", "project_profile": {"pid": "p1"}},
                    {"id": "row-two", "story_id": "shared-story", "project_profile": {"pid": "p2"}}]
            (lists / "stories.json").write_text(json.dumps(rows), encoding="utf-8")
            cfg = SimpleNamespace(PROJECT_CONFIG=None)
            with patch.dict("sys.modules", {"project_manager": cfg}):
                self.assertEqual(resources.project_folder("p1", str(channel)),
                                 resources.project_folder("p2", str(channel)))

    def test_migration_verifies_moves_rewrites_and_preserves_conflicts(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            channel = root / "comic"
            lists = channel / "list_by_topic"
            lists.mkdir(parents=True)
            source = channel / "project/p1/media/avatar/person.png"
            source.parent.mkdir(parents=True)
            source.write_bytes(b"portrait")
            record = {"id": "s1", "project_profile": {"pid": "p1"}, "portrait": str(source)}
            file = lists / "stories.json"
            file.write_text(json.dumps([record]), encoding="utf-8")
            self.assertEqual(run(root, "comic")["files"], 1)
            self.assertTrue(source.exists())
            report = run(root, "comic", True)
            target = channel / "avatar/s1/person.png"
            self.assertEqual(target.read_bytes(), b"portrait")
            self.assertFalse(source.exists())
            self.assertEqual(json.loads(file.read_text())[0]["portrait"], str(target))
            self.assertTrue(Path(report["backup"]).is_dir())
            self.assertEqual(run(root, "comic")["files"], 0)
