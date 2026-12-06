"""故事名和项目名分开：改故事名、记下一次新建项目的名字，都不能改已有项目。"""
import unittest

import project_manager
from gui.dl.list_store import _sync_project_video_title_on_list_row


class StoryProjectNameTest(unittest.TestCase):
    def test_project_rename_does_not_change_story_title(self):
        row = {
            "title": "馮淵案",
            "project_profile": {"pid": "p1", "video_title": "紅樓覆網誤初心"},
        }
        project_manager.apply_project_name_to_row(row, "手工新名")
        self.assertEqual(row["title"], "馮淵案")
        self.assertEqual(row["project_profile"]["video_title"], "手工新名")

    def test_pending_name_does_not_overwrite_an_existing_project(self):
        row = {
            "title": "馮淵案",
            "project_title": "逢源安",
            "project_profile": {"pid": "p1", "video_title": "紅樓覆網誤初心"},
        }
        _sync_project_video_title_on_list_row(row)
        self.assertEqual(row["project_profile"]["video_title"], "紅樓覆網誤初心")
        self.assertEqual(row["project_title"], "逢源安")
        self.assertEqual(row["title"], "馮淵案")

    def test_pending_name_fills_only_a_nameless_new_project(self):
        row = {
            "title": "馮淵案",
            "project_title": "逢源安",
            "project_profile": {"pid": "p2", "video_title": "新项目"},
        }
        _sync_project_video_title_on_list_row(row)
        self.assertEqual(row["project_profile"]["video_title"], "逢源安")
        self.assertNotIn("project_title", row)
        self.assertEqual(row["title"], "馮淵案")


if __name__ == "__main__":
    unittest.main()
