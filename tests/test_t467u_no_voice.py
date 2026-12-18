"""t467u (MWCA-2): 没有一句真话的场景（纯动作）视频里不要有人声。"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tests.test_video_speaker_semantics import _install_stubs  # noqa: E402

ACTOR = "人物1: man/mature/chinese/甄士隐\n人物2: woman/mature/chinese/封氏\n人物3: woman/kids/chinese/英莲"
TOM = ("<1>(将花锄轻轻靠在石桌旁，转身坐下，顺手调整了一下怀中英莲的坐姿，拿起桌上的拨浪鼓)"
       "<2>(端着茶盘走到右侧石凳坐下，双手交叠置于身前，目光温柔地落在父女身上)"
       "<1>(右手拿起拨浪鼓在英莲眼前轻轻摇晃，逗弄道)"
       "<3>(被父亲抱在怀里，仰起头盯着晃动的鼓面，眉心胭脂痣清晰可见，开心地张嘴咯咯笑)")


def _tom_prompt(cp, **kw):
    sc = {"id": 1, "visual": "明代江南庭院中，晨光柔和。", "speak_action": TOM, "actor": ACTOR}
    args = dict(frames="two", language="zh", audio_mode="none", use_visual=False, use_speaking=True,
                use_actor=True, seconds=6.58, speech_speed=1.0)
    args.update(kw)
    return cp.build_h3_prompt([sc], **args)


class SpeechVerbTailTest(unittest.TestCase):
    def setUp(self):
        _install_stubs()

    def test_strip(self):
        import config_prompt as cp

        f = cp.strip_speech_verb_tail
        self.assertEqual(f("右手拿起拨浪鼓在英莲眼前轻轻摇晃，逗弄道"), "右手拿起拨浪鼓在英莲眼前轻轻摇晃，逗弄")
        self.assertEqual(f("转过身，笑着说："), "转过身，笑着")
        self.assertEqual(f("抬头问道"), "抬头")
        self.assertEqual(f("低声道"), "低声")
        self.assertEqual(f("望着她，轻声说道。"), "望着她，轻声")
        self.assertEqual(f("拉着她追问"), "拉着她")
        self.assertEqual(f("朝门外大喊"), "朝门外")
        # 名词 / 不是说话的不动
        for keep in ("走过街道", "低头看小说", "点头表示知道", "闻到饭菜的味道", "坐下来", "开心地张嘴咯咯笑",
                     "请教一个学问", "沿着小道"):
            self.assertEqual(f(keep), keep)
        self.assertEqual(f("说道"), "说道")  # 去完什么都不剩就原样留着

    def test_moves_and_action_line_neutralised(self):
        import config_prompt as cp

        sc = {"speak_action": TOM, "actor": ACTOR}
        moves = dict((n, a) for n, a in cp.speak_action_moves(sc) if "拨浪鼓在英莲" in a)
        self.assertTrue(moves[1].endswith("轻轻摇晃，逗弄"))
        line = cp.h3_action_only_line(sc, 6.58)
        self.assertNotIn("逗弄道", line)
        self.assertIn("轻轻摇晃，逗弄;", line)


class NoVoicePromptTest(unittest.TestCase):
    def setUp(self):
        _install_stubs()

    def test_tom_scene(self):
        import config_prompt as cp

        p = cp.ensure_video_no_subtitle_first_line(_tom_prompt(cp))
        first, second = p.split("\n\n")[:2]
        self.assertTrue(cp.is_video_first_line(first))
        self.assertIn("RULE 2 — NO SUBTITLES", first)  # 禁字幕仍在最前
        self.assertEqual(second, cp.VIDEO_NO_VOICE_RULE)  # 紧接着：没有对白 / 旁白 / 画外音
        self.assertEqual(p.count(cp.VIDEO_NO_VOICE_RULE), 1)
        self.assertIn(cp.H3_NO_VOICE_SPOKEN_RULE, p)
        self.assertNotIn(cp.SPOKEN_SOURCE_RULE, p)  # 「只说这一场的讲话原文」不写
        self.assertNotIn("never says these words", p)
        self.assertNotIn("逗弄道", p)
        self.assertIn("Action-only clip:", p)
        sound = p.split("overall_soundscape:", 1)[1].split("non_diegetic_music:", 1)[0]
        self.assertIn(cp.ACTION_ONLY_SFX_RULE, sound)  # 音效那句照旧
        self.assertIn(cp.NO_VOICE_SOUND_LINE, sound)
        self.assertNotIn("lip-sync", p.lower().replace("lip sync", "lip-sync").split("rule 3")[0])

    def test_speaking_scene_unchanged(self):
        import config_prompt as cp

        sc = {"id": 2, "visual": "院门口。", "speak_action": "<1>(拱手)老爷请留步。<2>好。", "actor": ACTOR}
        p = cp.build_h3_prompt([sc], language="zh", audio_mode="none", use_visual=True, use_speaking=True,
                               seconds=6.0, speech_speed=1.0)
        self.assertNotIn(cp.VIDEO_NO_VOICE_RULE, p)
        self.assertNotIn(cp.H3_NO_VOICE_SPOKEN_RULE, p)
        self.assertNotIn(cp.NO_VOICE_SOUND_LINE, p)
        self.assertIn(cp.SPOKEN_SOURCE_RULE, p)

    def test_talk_audio_not_no_voice(self):
        import config_prompt as cp

        p = _tom_prompt(cp, audio_mode="talk")
        self.assertNotIn(cp.VIDEO_NO_VOICE_RULE, p)

    def test_ensure_moves_rule_after_first_line(self):
        import config_prompt as cp

        body = "REFERENCE PICTURES:\n- x\n\n" + cp.VIDEO_NO_VOICE_RULE + "\n\nintegrated_multimodal_description: [Shot 1] a."
        out = cp.ensure_video_no_subtitle_first_line(body)
        parts = out.split("\n\n")
        self.assertTrue(cp.is_video_first_line(parts[0]))
        self.assertEqual(parts[1], cp.VIDEO_NO_VOICE_RULE)
        self.assertTrue(parts[2].startswith("REFERENCE PICTURES:"))
        self.assertEqual(cp.ensure_video_no_subtitle_first_line(out), out)  # 幂等

    def test_restore_after_strata(self):
        import config_prompt as cp

        orig = cp.ensure_video_no_subtitle_first_line(_tom_prompt(cp))
        first = orig.split("\n", 1)[0]
        polished = (first + "\n\nintegrated_multimodal_description: [Shot 1] They sit. Spoken words: only this "
                    "scene's speaking transcript is spoken.\n\noverall_soundscape: Room tone.\n\nnon_diegetic_music: N/A")
        out = cp.restore_video_locked_rules(orig, polished)
        self.assertEqual(out.split("\n\n")[1], cp.VIDEO_NO_VOICE_RULE)
        self.assertIn(cp.H3_NO_VOICE_SPOKEN_RULE, out)
        self.assertIn("overall_soundscape: " + cp.NO_VOICE_SOUND_LINE, out)
        # 讲话规则核对不会再把「只说这一场的讲话原文」加回来
        self.assertNotIn(cp.SPOKEN_SOURCE_RULE, cp.ensure_speaker_semantics_rules(out))

    def test_no_binding_or_spoken_portrait_line(self):
        import config_prompt as cp

        sc = {"speak_action": TOM, "actor": ACTOR}
        self.assertEqual(cp.video_speaker_image_binding(sc), "")
        blk = cp.h3_portrait_reference_block([], has_last=True, spoken=False)
        self.assertNotIn("Each spoken line", blk)
        self.assertIn("Each spoken line", cp.h3_portrait_reference_block([], has_last=True))


class PolishSplitTest(unittest.TestCase):
    def setUp(self):
        _install_stubs()

    def test_no_voice_stays_in_locked_head(self):
        import config_prompt as cp
        from utility.prompt_polish import split_reference_block

        p = cp.ensure_video_no_subtitle_first_line(
            "REFERENCE PICTURES:\n- <Picture 1> is the scene.\n\n" + cp.VIDEO_NO_VOICE_RULE
            + "\n\nintegrated_multimodal_description: [Shot 1] a.")
        head, body = split_reference_block(p)
        self.assertIn(cp.VIDEO_NO_VOICE_RULE, head)
        self.assertIn("REFERENCE PICTURES:", head)
        self.assertTrue(body.startswith("integrated_multimodal_description:"))

    def test_dialog_wiring(self):
        dlg = Path(ROOT, "gui/video_prompt_dialog.py").read_text(encoding="utf-8")
        self.assertIn("config_prompt.VIDEO_NO_VOICE_RULE in p", dlg)
        self.assertIn("config_prompt.SPEAKING_STORY_SILENT_RULE in p", dlg)


if __name__ == "__main__":
    unittest.main()
