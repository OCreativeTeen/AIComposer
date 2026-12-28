"""场景生成要用分析报告编辑区里还没点保存的草稿。"""
import unittest

from gui.dl.scene_editor import _commit_analyzed_draft, _story_analysis_text


class SceneUsesAnalyzedDraftTest(unittest.TestCase):
    def test_draft_fills_missing_analyzed_content(self):
        row = {"title": "阿格"}
        scene_ui = {"read_analyzed_draft": lambda: "阿格 你就轻轻地唱啊"}
        self.assertEqual(_story_analysis_text(row, scene_ui), "阿格 你就轻轻地唱啊")
        self.assertEqual(_commit_analyzed_draft(row, scene_ui), "阿格 你就轻轻地唱啊")
        self.assertEqual(row["analyzed_content"], "阿格 你就轻轻地唱啊")

    def test_saved_analyzed_content_still_works_without_draft_reader(self):
        row = {"analyzed_content": "已经保存的分析报告", "language": "tw"}
        self.assertEqual(_commit_analyzed_draft(row, {}), "已经保存的分析报告")
        self.assertEqual(row["analyzed_content"], "已经保存的分析报告")
