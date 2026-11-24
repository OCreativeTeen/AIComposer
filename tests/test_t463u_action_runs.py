"""t463u: MiniMax 单独动作拆节：连着的动作合成一节、只在挨着讲话时才拆；拆出来的动作短片 1.5–4.5 秒。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tests.test_t457u_action_segments import _sdp  # noqa: E402
from tests.test_video_speaker_semantics import _install_stubs  # noqa: E402

ALL_ACTION = ("<1>(將撥浪鼓輕輕放在石桌上，起身整理袖口)\n<2>(跨過門檻，見有人出來，連忙拱手)\n"
              "<3>(低頭護住孩子，輕聲哄慰，轉身退入內院)")
MIXED = "<1>(放下撥浪鼓)\n<2>(跨過門檻)\n<1>老爷请留步。\n<2>(拱手)\n<3>(轉身退入內院)\n<2>请进。"
ACTOR = "人物1: man/middle/chinese/甄士隐\n人物2: woman/middle/chinese/封氏\n人物3: woman/young/chinese/丫鬟"


class ActionRunGroupingTest(unittest.TestCase):
    def setUp(self):
        _install_stubs()

    def test_all_action_scene_is_one_segment(self):
        from utility.speaking_marks import speaking_segment_count, speaking_segment_turns
        from utility import video_segments as vs

        self.assertEqual(speaking_segment_count(ALL_ACTION, True), 1)
        self.assertEqual(speaking_segment_count(ALL_ACTION), 1)
        self.assertEqual(len(speaking_segment_turns(ALL_ACTION, True)[0]), 3)
        self.assertIsNone(vs.plan_first_segment({"speak_action": ALL_ACTION}, True))
        scenes = [{"id": 5, "speak_action": ALL_ACTION}]
        self.assertIsNone(vs.split_first_segment(scenes, scenes[0], clone_images=lambda a, b: None,
                                                 split_actions=True))
        self.assertEqual(len(scenes), 1)
        self.assertFalse(vs.is_split_action_clip(scenes[0]))  # 没拆：照常按整场长度生成
        # 动作段带 <Ns> 也不拆开；手工 <s> 照旧
        self.assertEqual(speaking_segment_count("<1>(起身)<1s>(叹气)<2>(坐下)", True), 1)
        self.assertEqual(speaking_segment_count("<1>(起身)<s><2>(坐下)", True), 2)

    def test_runs_next_to_speech_become_one_clip_each(self):
        from utility.speaking_marks import speaking_segment_turns

        groups = speaking_segment_turns(MIXED, True)
        self.assertEqual([len(g) for g in groups], [2, 1, 2, 1])
        self.assertEqual([t.speaker for t in groups[0]], [1, 2])
        self.assertEqual([t.speaker for t in groups[2]], [2, 3])
        # 讲话 + 动作写在同一段：算讲话，不拆
        self.assertEqual(len(speaking_segment_turns("<1>(点头)好的。<2>(笑)请。", True)), 1)
        # Grok / Gemini（不拆动作）不变
        self.assertEqual(len(speaking_segment_turns(MIXED)), 1)

    def test_sections_stay_separate_in_text(self):
        from utility import video_segments as vs

        scenes = [{"id": 7, "speak_action": MIXED}]
        sc = scenes[0]
        clones = []
        while True:
            tok = vs.split_first_segment(scenes, sc, clone_images=lambda a, b: None, split_actions=True)
            if not tok:
                break
            clones.append(tok["clone"])
        self.assertEqual(len(scenes), 4)
        first = clones[0]["speak_action"]
        self.assertIn("<1> (放下撥浪鼓)", first)
        self.assertIn("<2> (跨過門檻)", first)  # 两段各留自己的 <N>，文字不合并
        self.assertTrue(clones[0][vs.ACTION_CLIP_KEY])
        self.assertNotIn(vs.ACTION_CLIP_KEY, clones[1])
        self.assertTrue(clones[2][vs.ACTION_CLIP_KEY])
        self.assertIn("<2> (拱手)", clones[2]["speak_action"])
        self.assertIn("<3> (轉身退入內院)", clones[2]["speak_action"])
        self.assertNotIn(vs.ACTION_CLIP_KEY, sc)
        self.assertTrue(vs.is_split_action_clip(clones[0]))
        self.assertTrue(vs.is_split_action_clip(clones[2]))
        self.assertFalse(vs.is_split_action_clip(clones[1]))

    def test_trailing_run_marks_original_and_undo_restores(self):
        from utility import video_segments as vs

        with tempfile.TemporaryDirectory() as td:
            wav = os.path.join(td, "a.wav")
            Path(wav).write_bytes(b"x")
            scenes = [{"id": 9, "speak_action": "<1>老爷请留步。\n<2>(拱手)\n<3>(退下)", "clip_audio": wav}]
            sc = scenes[0]

            def store(s, k, e, p):
                s[k] = p

            tok = vs.split_first_segment(scenes, sc, clone_images=lambda a, b: None, cut_audio=lambda *a: None,
                                         audio_seconds=lambda p: 3.0, store_media=store, split_actions=True)
            self.assertEqual(tok["segments"], 2)
            self.assertEqual(tok["clone"].get("clip_audio"), wav)
            self.assertNotIn("clip_audio", sc)
            self.assertTrue(sc[vs.ACTION_CLIP_KEY])
            self.assertTrue(vs.is_split_action_clip(sc))
            self.assertTrue(vs.undo_first_segment(scenes, tok))
            self.assertNotIn(vs.ACTION_CLIP_KEY, sc)
            self.assertEqual(sc.get("clip_audio"), wav)


class ActionClipDurationTest(unittest.TestCase):
    def setUp(self):
        _install_stubs()

    def test_grid_options_and_nearest(self):
        ns = _sdp()
        self.assertEqual(ns["minimax_action_clip_frame_options"](), [39, 56, 73, 90, 107])
        frames = ns["minimax_action_clip_frames"]
        self.assertEqual(frames(1.5), 39)
        self.assertEqual(frames(1.9), 39)
        self.assertEqual(frames(2.0), 56)
        self.assertEqual(frames(3.3), 73)
        self.assertEqual(frames(3.4), 90)
        self.assertEqual(frames(4.1), 90)
        self.assertEqual(frames(4.2), 107)
        self.assertEqual(frames(4.5), 107)
        self.assertEqual(frames(9), 107)
        for f in ns["minimax_action_clip_frame_options"]():
            self.assertEqual((f - 5) % 17, 0)
            self.assertTrue(1.5 <= f / 24 <= 4.5)

    def test_mapping_is_monotonic_in_characters(self):
        import config_prompt as cp

        ns = _sdp()
        last_s, last_f = 0.0, 0
        for n in range(0, 60):
            text = "<1>(" + "动" * n + ")" if n else "<1>()"
            s = cp.action_clip_seconds(text)
            f = ns["minimax_action_clip_frames"](s)
            self.assertGreaterEqual(s, last_s)
            self.assertGreaterEqual(f, last_f)
            self.assertTrue(1.5 <= s <= 4.5)
            last_s, last_f = s, f
        self.assertEqual(cp.action_clip_seconds(ALL_ACTION), 4.5)  # 46 字 → 最长
        self.assertEqual(cp.action_clip_units(ALL_ACTION), 46)
        self.assertEqual(cp.action_clip_seconds("<1>(" + "动" * 16 + ")"), 2.5)

    def test_submit_clamped_to_range(self):
        dual = Path(ROOT, "utility/minimax_dual.py").read_text(encoding="utf-8")
        self.assertNotIn("min(_opts[-1], max(_opts[0], int(extra.get(\"h3_frames\"))))", dual)
        self.assertNotIn('if extra.get("action_only"):', dual)

    def test_dialog_only_split_clips_use_short_length(self):
        dlg = Path(ROOT, "gui/video_prompt_dialog.py").read_text(encoding="utf-8")
        self.assertNotIn("_vseg.is_split_action_clip(scenes[0])", dlg)
        self.assertNotIn("_sdpa.minimax_action_clip_frames(_want)", dlg)
        self.assertIn("不再把单独动作压成 4.5 秒短片", dlg)


class ActionRunPromptTest(unittest.TestCase):
    def setUp(self):
        _install_stubs()

    def test_multi_action_clip_prompt_lists_in_order(self):
        import config_prompt as cp

        sc = {"id": 5, "visual": "院门口。", "speak_action": ALL_ACTION, "actor": ACTOR}
        p = cp.build_h3_prompt([sc], language="zh", audio_mode="none", use_visual=True, use_speaking=True,
                               seconds=124 / 24, speech_speed=1.0)
        self.assertIn("these actions happen one after another in this order", p)
        a = p.index("將撥浪鼓輕輕放在石桌上")
        b = p.index("跨過門檻，見有人出來")
        c = p.index("低頭護住孩子")
        self.assertLess(a, b)
        self.assertLess(b, c)
        self.assertNotIn("the speaker's lips move in sync", p)


if __name__ == "__main__":
    unittest.main()
