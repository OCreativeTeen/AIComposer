"""t457u: action-only <N>(…) sections become their own short segment (MiniMax), RULE 1 one continuous shot first."""
from __future__ import annotations

import math
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tests.test_video_speaker_semantics import _install_stubs  # noqa: E402

SCENE15 = ("<1>(坐在蓬車內，望著窗外遠山輕嘆)\n<1>老爷今天说了这些话。\n"
           "<2>妾身心里明白。\n<2>(坐在一旁，神色黯然)")
ACTOR = "人物1: man/middle/chinese/甄士隐\n人物2: woman/middle/chinese/封氏"


def _sdp():
    src = Path(ROOT, "utility/sd_image_processor.py").read_text(encoding="utf-8")
    a = src.index("def _align_h3_frames")
    b = src.index("\ndef _find_nodes")
    p0 = src.index("def _parse_size")
    d = src.index("\ndef crop_to_aspect")
    chunk = "import math\nMINIMAX_H3_FPS = 24\n" + src[a:b] + "\n" + src[p0:d]
    ns = {"math": math, "os": os, "config": SimpleNamespace(
        MINIMAX_SIZE_6S="1312x736", MINIMAX_SIZE_XLARGE="1280x704", MINIMAX_SIZE_LARGE="1120x640")}
    exec(compile(chunk, "sd_image_processor.py", "exec"), ns)
    return ns


class ActionSegmentSplitTest(unittest.TestCase):
    def setUp(self):
        _install_stubs()

    def test_action_only_turns_are_own_segments_only_when_asked(self):
        from utility.speaking_marks import speaking_segment_count, speaking_segment_turns

        self.assertEqual(speaking_segment_count(SCENE15), 1)
        self.assertEqual(speaking_segment_count(SCENE15, True), 3)
        groups = speaking_segment_turns(SCENE15, True)
        self.assertEqual([len(g) for g in groups], [1, 2, 1])
        self.assertIn("(坐在蓬車內", groups[0][0].text)
        # <s> 照旧；说话 + 动作同一段不拆
        self.assertEqual(speaking_segment_count("<1>(点头)好的。<2>嗯。", True), 1)
        self.assertEqual(speaking_segment_count("<1>好的。<s><2>嗯。", True), 2)

    def test_split_keeps_parentheses_and_chains(self):
        from utility import video_segments as vs

        scenes = [{"id": 15, "speak_action": SCENE15}]
        sc = scenes[0]
        clones = []
        while True:
            tok = vs.split_first_segment(scenes, sc, clone_images=lambda a, b: None, split_actions=True)
            if not tok:
                break
            clones.append(tok["clone"])
            self.assertEqual(tok["clone"][vs.SEGMENT_OF_KEY], 15)
        self.assertEqual(len(scenes), 3)
        self.assertIn("(坐在蓬車內，望著窗外遠山輕嘆)", clones[0]["speak_action"])
        self.assertIn("老爷今天说了这些话", clones[1]["speak_action"])
        self.assertNotIn("(坐在", clones[1]["speak_action"])
        self.assertIn("(坐在一旁，神色黯然)", sc["speak_action"])
        self.assertIs(scenes[2], sc)
        self.assertIsNone(vs.plan_first_segment(sc, True))

    def test_default_split_unchanged(self):
        from utility import video_segments as vs

        self.assertIsNone(vs.plan_first_segment({"speak_action": SCENE15}))

    def test_action_weight_zero(self):
        from utility import video_segments as vs

        self.assertEqual(vs._weight("(坐在一旁，神色黯然)"), 0)
        self.assertEqual(vs._weight("(点头)好的"), 3)

    def test_audio_stays_with_speech(self):
        from utility import video_segments as vs

        with tempfile.TemporaryDirectory() as td:
            wav = os.path.join(td, "a.wav")
            Path(wav).write_bytes(b"x")
            stored = []

            def store(s, k, e, p):
                stored.append((s, p))
                s[k] = p

            # 第 1 节只有动作：克隆不带音频，原场景音频不动
            scenes = [{"id": 1, "speak_action": SCENE15, "clip_audio": wav}]
            sc = scenes[0]
            tok = vs.split_first_segment(scenes, sc, clone_images=lambda a, b: None, cut_audio=lambda *a: None,
                                         audio_seconds=lambda p: 6.0, store_media=store, split_actions=True)
            self.assertNotIn("clip_audio", tok["clone"])
            self.assertEqual(sc.get("clip_audio"), wav)
            self.assertEqual(stored, [])
            # 第 2 节说话、剩下只有动作：整段音频给说话那一节，原场景不要
            tok = vs.split_first_segment(scenes, sc, clone_images=lambda a, b: None, cut_audio=lambda *a: None,
                                         audio_seconds=lambda p: 6.0, store_media=store, split_actions=True)
            self.assertEqual(tok["clone"].get("clip_audio"), wav)
            self.assertNotIn("clip_audio", sc)
            self.assertTrue(vs.undo_first_segment(scenes, tok))
            self.assertEqual(sc.get("clip_audio"), wav)


class ActionClipLengthTest(unittest.TestCase):
    def setUp(self):
        _install_stubs()

    def test_complexity_1_5_to_4_5_seconds(self):
        import config_prompt as cp

        # t463u: 1.5 + 0.1 ×（字数 − 6），夹在 1.5–4.5 秒
        self.assertAlmostEqual(cp.action_clip_seconds("<2>(坐在一旁，神色黯然)"), 1.7)  # 8 字
        self.assertAlmostEqual(cp.action_clip_seconds("<1>(坐在蓬車內，望著窗外遠山輕嘆)"), 2.2)  # 13 字
        self.assertAlmostEqual(cp.action_clip_seconds("<1>(缓缓站起身，走到窗前推开窗户，望着远处的山峦长叹一声)"), 3.3)  # 24 字
        self.assertEqual(cp.action_clip_seconds("<1>(点头)"), 1.5)
        self.assertTrue(cp.speak_action_is_action_only("<2>(坐在一旁)"))
        self.assertFalse(cp.speak_action_is_action_only("<2>(坐在一旁)嗯。"))

    def test_frames_bypass_minimax_minimum(self):
        ns = _sdp()
        f = ns["minimax_action_clip_seconds"]
        # t463u: 1.5–4.5 秒之间最近的 17n+5 帧（39 / 56 / 73 / 90 / 107）
        self.assertAlmostEqual(f(1), 39 / 24)
        self.assertAlmostEqual(f(2), 56 / 24)
        self.assertAlmostEqual(f(3), 73 / 24)
        self.assertAlmostEqual(f(0.2), 39 / 24)  # 至少 1.5 秒 → 39 帧
        self.assertAlmostEqual(f(5), 107 / 24)  # 最多 4.5 秒 → 107 帧
        self.assertLess(f(4.5), ns["MINIMAX_MIN_SECONDS"])
        w, h, _why = ns["minimax_size_for"]("landscape", f(2), False, 0.0)
        self.assertEqual((w, h), (1312, 736))

    def test_submit_paths_not_clamped(self):
        dual = Path(ROOT, "utility/minimax_dual.py").read_text(encoding="utf-8")
        dlg = Path(ROOT, "gui/video_prompt_dialog.py").read_text(encoding="utf-8")
        # 单独动作不再走 1.5–4.5 秒短片，也不再绕开最短约 5 秒。
        self.assertNotIn('if extra.get("action_only"):', dual)
        self.assertNotIn('extra["action_only"] = True', dlg)
        self.assertNotIn("_secs = _action_only_s", dlg)
        self.assertEqual(dlg.count('_seg_hook(episode["split"], target)'), 2)
        self.assertIn("return max(1, int(_seg_hook(fn, sc) or 1))", dlg)


class ActionOnlyPromptTest(unittest.TestCase):
    def setUp(self):
        _install_stubs()

    def test_action_only_h3_prompt(self):
        import config_prompt as cp

        sc = {"id": 15, "visual": "蓬车内。", "speak_action": "<1>(坐在蓬車內，望著窗外遠山輕嘆)", "actor": ACTOR}
        p = cp.build_h3_prompt([sc], language="zh", audio_mode="none", use_visual=True, use_speaking=True,
                               seconds=39 / 24, speech_speed=1.0)
        self.assertTrue(p.startswith(cp.VIDEO_NO_SUBTITLE_CRITICAL_LINE))
        self.assertIn("Action-only clip: this whole 1.6 s clip is one silent action with no dialogue", p)
        self.assertIn("甄士隐 坐在蓬車內，望著窗外遠山輕嘆", p)
        self.assertNotIn("Beat plan:", p)
        self.assertNotIn("the speaker's lips move in sync", p)
        self.assertIn("quiet breath or sigh", p)


class OneShotFirstRuleTest(unittest.TestCase):
    def setUp(self):
        _install_stubs()

    def test_first_line_is_rule_1(self):
        import config_prompt as cp

        line = cp.VIDEO_NO_SUBTITLE_CRITICAL_LINE
        self.assertTrue(line.startswith(cp.VIDEO_NO_NEW_CHARACTERS_RULE))  # t283: 最前面是 RULE 0
        self.assertIn(cp.VIDEO_ONE_SHOT_FIRST_RULE, line)
        self.assertIn("RULE 1 — ONE CONTINUOUS SHOT (ABSOLUTE, INVIOLABLE", line)  # t283
        self.assertIn("no scene cut, no shot change", line)
        self.assertIn("no transition of any kind", line)
        self.assertIn("RULE 2 — NO SUBTITLES:", line)
        self.assertNotIn("\n", line)
        p = cp.ensure_video_no_subtitle_first_line("body")
        self.assertEqual(p.split("\n", 1)[0], line)
        self.assertEqual(p.count("RULE 1 — ONE CONTINUOUS SHOT"), 1)

    def test_old_first_line_replaced(self):
        import config_prompt as cp

        old = cp._OLD_VIDEO_NO_SUBTITLE_CRITICAL_LINE + "\n\nFor the target video, body."
        for fix in (cp.ensure_video_no_subtitle_first_line, cp.strip_repeated_no_subtitle_rules):
            out = fix(old)
            self.assertEqual(out.split("\n", 1)[0], cp.VIDEO_NO_SUBTITLE_CRITICAL_LINE)
            self.assertNotIn("MOST IMPORTANT / CRITICAL RULE", out)
            self.assertEqual(cp.count_h3_no_subtitle_rules(out), 1)

    def test_strata_cannot_drop_it(self):
        import config_prompt as cp
        from utility.prompt_polish import _fix_no_subtitle_line

        original = cp.ensure_video_no_subtitle_first_line("For the target video, body.")
        for polished in ("For the target video, body.",
                         "RULE 1 — one shot please.\n\nFor the target video, body.",
                         "For the target video, body.\n\n" + cp.VIDEO_NO_SUBTITLE_CRITICAL_LINE):
            out = _fix_no_subtitle_line(original, polished)
            self.assertEqual(out.split("\n", 1)[0], cp.VIDEO_NO_SUBTITLE_CRITICAL_LINE, polished)
            self.assertEqual(out.count("ONE CONTINUOUS SHOT"), 1, polished)

    def test_strata_system_prompts_name_rule_1(self):
        from utility.prompt_polish import _SYS_GENERAL, _SYS_H3

        for s in (_SYS_GENERAL, _SYS_H3):
            self.assertIn('starting "RULE 0 —"', s)  # t458u: 按转场选择
            self.assertNotIn('starting "NO SUBTITLES:"', s)


if __name__ == "__main__":
    unittest.main()
