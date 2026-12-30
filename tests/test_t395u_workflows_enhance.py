"""t395u offline tests: 尾帧增强 defaults to Qwen; MiniMax workflows are only FastH3 8-step (default) and Pika 6-step,
old saved i2v / r2v map to 8-step; both use the t392u portraits-only-for-missing-speakers logic."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _src(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


class LastFrameEnhanceDefaultTest(unittest.TestCase):
    def test_default_is_qwen_saved_choice_kept(self):
        from utility import video_segments as vs

        # 2026-12-08: 默认 SeedVR2；旧的 moss / qn 读成 seedvr2
        self.assertEqual(vs.LAST_FRAME_ENHANCE_DEFAULT, "seedvr2")
        for raw, want in ((None, "seedvr2"), ("", "seedvr2"), ("bogus", "seedvr2"), ("moss", "seedvr2"),
                          ("qn", "seedvr2"), ("none", "none"), ("grok", "seedvr2")):
            self.assertEqual(vs.normalize_last_frame_enhance(raw), want)

    def test_no_moss_default_text_left(self):
        for rel in ("gui/video_prompt_dialog.py", "utility/video_segments.py", "utility/last_frame_chain.py"):
            self.assertNotIn("默认 MOSS", _src(rel))
        self.assertIn('enhance="seedvr2"', _src("gui/workflow/wf_prompt_flows.py"))


class MiniMaxWorkflowOptionsTest(unittest.TestCase):
    def setUp(self):
        # sd_image_processor needs the real config; like test_minimax_dynamic_length, run only the needed chunk
        import os
        import types

        src = _src("utility/sd_image_processor.py")
        a = src.index("MINIMAX_H3_FAST8_WORKFLOW = ")
        b = src.index("MINIMAX_MODEL_SOURCE_HINT")
        c = src.index("# t395u: 生场视频窗口里的 MiniMax 工作流")
        d = src.index("\n\n\n", src.index("def minimax_workflow_for"))
        ns = {"os": os, "__file__": str(ROOT / "utility" / "sd_image_processor.py")}
        exec(src[a:b] + "\n" + src[c:d], ns)
        self.sdp = types.SimpleNamespace(**{k: v for k, v in ns.items() if not k.startswith("__")})
        self.src = src

    def test_only_two_options_fast8_first(self):
        # t509u: MiniMax 固定 FastH3，只剩一个选项
        self.assertEqual([k for k, _ in self.sdp.MINIMAX_H3_WORKFLOW_OPTIONS], ["r2v_fast8"])
        self.assertEqual(self.sdp.MINIMAX_H3_WORKFLOW_DEFAULT, "r2v_fast8")

    def test_old_values_map_to_fast8(self):
        n = self.sdp.normalize_h3_workflow
        for raw in (None, "", "i2v", "r2v", "original", "bogus", "r2v_fast8"):
            self.assertEqual(n(raw), "r2v_fast8")
        self.assertEqual(n("r2v_pika6"), "r2v_fast8")  # t509u: 旧的 Pika 6 步也映射到 FastH3
        for raw in (None, "i2v", "r2v"):
            self.assertEqual(self.sdp.minimax_workflow_for(raw), self.sdp.MINIMAX_H3_FAST8_WORKFLOW)
        self.assertEqual(self.sdp.minimax_workflow_for("r2v_pika6"), self.sdp.MINIMAX_H3_FAST8_WORKFLOW)
        self.assertNotIn("MINIMAX_H3_R2V_WORKFLOW", self.src)

    def test_both_workflow_files_are_reference_workflows(self):
        import json

        for path in (self.sdp.MINIMAX_H3_FAST8_WORKFLOW, self.sdp.MINIMAX_H3_PIKA6_WORKFLOW):
            wf = json.loads(Path(path).read_text(encoding="utf-8"))
            self.assertTrue(any(isinstance(v, dict) and v.get("class_type") == "MiniMaxH3ReferenceToVideo"
                                for v in wf.values()), path)

    def test_dialog_has_no_removed_options(self):
        dlg = _src("gui/video_prompt_dialog.py")
        for gone in ("原工作流（无参考图）", "参考图工作流（人物肖像）", '("i2v", "r2v"'):
            self.assertNotIn(gone, dlg)
        # t509u: 窗口里不再有 MiniMax 工作流单选，改为「视频模型」（MiniMax 固定 FastH3 / LTX / LongCat）
        self.assertIn('text="视频模型"', dlg)
        self.assertIn("VIDEO_MODEL_OPTIONS", dlg)
        self.assertNotIn("MINIMAX_H3_WORKFLOW_OPTIONS", dlg)
        # the FastH3 workflow collects portraits, then the t392u presence check filters them
        self.assertIn("_spres.portraits_for_missing(", dlg)
        self.assertNotIn("原工作流（无参考图）", _src("utility/sd_image_processor.py"))


if __name__ == "__main__":
    unittest.main()
