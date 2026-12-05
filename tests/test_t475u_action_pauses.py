# -*- coding: utf-8 -*-
"""t475u / t476u: speak_action 里的 (动作)[音效] 在 MiniMax 提示词里是真的停顿、音效听得见；
纯动作 / 音效段按复杂度空 1–2 秒，有对白的段只按说话算（动作边说边做，不另加）；TTS 不再丢掉动作段。
fixture = 红楼梦「金榜題名」那一场（p20261127094633 scene 10000）。不调 LLM / MiniMax / TTS。"""
import ast
import os
import re
import sys
import textwrap
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from utility import speak_beats as sb  # noqa: E402

SPEAK = ("<1>(抬頭望向皇榜)[遠處鑼鼓聲]<2>(微笑拱手)[衣袖輕拂聲]<1> 兄台快看，我真中了，中了進士啦！唉呀，唉呀 "
         "<2>(微笑拱手)[衣袖輕拂聲]<2> 恭喜雨村兄金榜題名，往後定是前程似錦！哈哈，兄台 往后富贵莫相望哦 "
         "<1>(雙手撫胸，仰面大笑)哈哈，哈哈，那是自然<1>(抬頭望向皇榜)[遠處鑼鼓聲]")
SCENE = {
    "id": 10000, "caption": "金榜題名",
    "visual": "明代京城青石板長街，白牆高懸紅邊皇榜。賈雨村仰頭望向榜文。身旁同科舉子微笑拱手致賀。",
    "speak_action": SPEAK,
    "actor": ("man/mature/chinese/賈雨村（穿青色圓領襴衫戴黑儒巾，眉飛色舞挺胸仰面大笑） | "
              "man/youth/chinese/人物2（身著深色長袍拱手微笑，立於雨村側旁恭賀）"),
}


def _cp():
    try:
        import config_prompt as cp
    except ImportError as exc:  # 没装全依赖的机器
        raise unittest.SkipTest(f"config_prompt 导入不了：{exc}")
    return cp


class BeatSecondsTest(unittest.TestCase):
    def test_formula(self):
        self.assertEqual(sb.action_beat_seconds("微笑拱手"), 1.0)  # 简单
        self.assertEqual(sb.action_beat_seconds("点头"), 1.0)
        self.assertEqual(sb.action_beat_seconds("抬頭望向皇榜"), 1.5)  # 一句里几个动词（≥5 个字）
        self.assertEqual(sb.action_beat_seconds("雙手撫胸，仰面大笑"), 1.5)  # 两句短语
        self.assertEqual(sb.action_beat_seconds("站起，走到窗前，推开窗"), 2.0)  # 三句
        self.assertEqual(sb.action_beat_seconds("缓缓转过身来望着远方的城门"), 1.5)  # 一句、13 个字
        self.assertEqual(sb.action_beat_seconds("缓缓转过身来望着远方被晚霞染红的城门楼"), 2.0)  # ≥16 个字
        self.assertEqual(sb.action_beat_seconds(""), 0.0)
        self.assertEqual(sb.action_beat_seconds("", has_sound=True), sb.ACTION_SFX_MIN_SECONDS)
        self.assertEqual(sb.action_beat_seconds("(点头)[嗯]"), 1.0)  # 方括号的字不算动作

    def test_configurable(self):
        old = sb.ACTION_BEAT_SIMPLE_SECONDS, sb.ACTION_SFX_MIN_SECONDS
        try:
            sb.ACTION_BEAT_SIMPLE_SECONDS, sb.ACTION_SFX_MIN_SECONDS = 0.8, 1.2
            self.assertEqual(sb.action_beat_seconds("点头"), 0.8)
            self.assertEqual(sb.action_beat_seconds("点头", has_sound=True), 1.2)
        finally:
            sb.ACTION_BEAT_SIMPLE_SECONDS, sb.ACTION_SFX_MIN_SECONDS = old

    def test_fixture_beats(self):
        beats = sb.speak_beats(SPEAK)
        self.assertEqual([(b.speaker, b.silent, b.seconds) for b in beats],
                         [(1, True, 1.5), (2, True, 1.0), (1, False, 0.0), (2, True, 1.0), (2, False, 0.0),
                          (1, False, 0.0), (1, True, 1.5)])
        self.assertEqual(beats[0].sounds, ["[遠處鑼鼓聲]"])
        self.assertEqual(beats[5].action_text, "雙手撫胸，仰面大笑")  # 动作 + 说话：按说话算
        self.assertEqual(sb.silent_beat_seconds(SPEAK), 5.0)


class TtsPausesTest(unittest.TestCase):
    def test_action_turns_become_silence(self):
        self.assertEqual(sb.tts_turn_texts(SPEAK), [
            (1, "<2.50>兄台快看，我真中了，中了進士啦！唉呀，唉呀"),
            (2, "<1.00>恭喜雨村兄金榜題名，往後定是前程似錦！哈哈，兄台 往后富贵莫相望哦"),
            (1, "哈哈，哈哈，那是自然<1.50>"),
        ])
        self.assertEqual(sb.tts_turn_texts("<1>(点头)[嗯]"), [])  # 没有一句话：不送 TTS
        self.assertEqual(sb.pause_seconds_for_tts("兄台(点头)[嗯]"), 0.0)  # 有对白：按说话算
        self.assertEqual(sb.pause_seconds_for_tts("[遠處鑼鼓聲]"), 1.0)

    def test_voicebox_reads_the_marks(self):
        src = open(os.path.join(ROOT, "utility", "voicebox_speech_service.py"), encoding="utf-8").read()
        m = re.search(r'_VB_SILENCE_MARKER_RE = re\.compile\(r"(.+?)"\)', src)
        pat = re.compile(m.group(1))
        self.assertEqual(pat.findall("<2.50>兄台快看<1.00>"), ["2.50", "1.00"])

    def test_clip_audio_voice_turns_keep_pauses(self):
        path = os.path.join(ROOT, "gui", "workflow", "wf_clip_audio.py")
        src = open(path, encoding="utf-8").read()
        node = next(n for n in ast.walk(ast.parse(src))
                    if isinstance(n, ast.FunctionDef) and n.name == "_speaking_voice_turns")
        ns = {"project_manager": types.SimpleNamespace(
            actor_entries=lambda a: [{"body": "v1"}, {"body": "v2"}], resolve_actor_voice=lambda b: "VOICE_" + b)}
        exec(textwrap.dedent(ast.get_source_segment(src, node)), ns)
        from unittest import mock

        from utility.speaking_marks import split_speaking_turns
        vb = types.SimpleNamespace(split_speaking_turns=split_speaking_turns)  # 不导入 voicebox（要 config）
        with mock.patch.dict(sys.modules, {"utility.voicebox_speech_service": vb}):
            turns = ns["_speaking_voice_turns"](None, {"speak_action": SPEAK, "actor": SCENE["actor"]})
        self.assertEqual([v for v, _t in turns], ["VOICE_v1", "VOICE_v2", "VOICE_v1"])
        self.assertTrue(turns[0][1].startswith("<2.50>"))
        self.assertTrue(turns[-1][1].endswith("<1.50>"))
        self.assertIn("pause_seconds_for_tts(body)", src)  # 按时间记录生成时：动作段的静音也按新公式


class SceneLengthTest(unittest.TestCase):
    def test_fixture_length(self):
        cp = _cp()
        self.assertEqual(cp.scene_action_beat_seconds(SPEAK), 5.0)
        self.assertEqual(cp.minimax_speech_seconds(SPEAK), 11.1)
        self.assertEqual(cp.scene_clip_seconds(SPEAK), 16.1)
        dur, speed, normal, why = cp.auto_minimax_dynamic_choice(SPEAK, None)
        self.assertEqual(dur, "11.54166667s")  # t498u: 最长改成 277 帧（原 311 帧 12.958 秒）
        self.assertEqual(normal, 16.1)
        # t498u: (11.54 - 5) / (16.1 - 5) = 0.589 低于说快下限 0.7 → 用 0.7（说明里会警告尾巴可能说不完）
        self.assertAlmostEqual(speed, max(0.7, round((11.541667 - 5.0) / (16.1 - 5.0), 3)), places=3)  # 只压缩讲话
        self.assertIn("⚠️", why)

    def test_t476u_speech_section_timed_by_words_only(self):
        cp = _cp()
        self.assertEqual(cp.scene_action_beat_seconds("<1>兄台快看。(雙手撫胸)[笑聲]"), 0.0)
        self.assertEqual(cp.scene_action_beat_seconds("<1>(雙手撫胸，仰面大笑)哈哈，那是自然"), 0.0)
        self.assertEqual(cp.scene_clip_seconds("<1>兄台快看。(雙手撫胸)[笑聲]"), cp.minimax_speech_seconds("兄台快看。"))
        self.assertEqual(cp.scene_action_beat_seconds("<1>(微微一顿)[衣料声]<1>先生来了。"), 1.0)
        self.assertEqual(cp.scene_action_beat_seconds("<1>先生来了。<2>[遠處鑼鼓聲]"), 1.0)  # 只有音效也停 1 秒


class H3PromptTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cp = _cp()
        dur, speed, _n, _w = cp.auto_minimax_dynamic_choice(SPEAK, None)
        cls.secs = float(dur.rstrip("s"))
        cls.p = cp.build_h3_prompt([dict(SCENE)], seconds=cls.secs, speech_speed=speed, audio_mode="none",
                                   use_speaking=True, region="中国", era="明朝", style="写实 (Realistic)",
                                   language="Chinese")

    def test_every_action_and_sound_in_prompt(self):
        for frag in ("抬頭望向皇榜", "微笑拱手", "雙手撫胸，仰面大笑", "[遠處鑼鼓聲]", "[衣袖輕拂聲]"):
            self.assertIn(frag, self.p)

    def test_pauses_timed_and_sound_audible(self):
        p = self.p
        # 人名在整套测试里可能被别的测试改成 Speaker N，只认 (S1) / (S2)
        self.assertRegex(p, r"Separate section: from 0\.0 s to 1\.5 s \(a full 1\.5 s\), .{1,80}?\(S1\) does 抬頭望向皇榜 "
                            r"for a full 1\.5 s as a real pause: nobody speaks and all lips stay closed; the sound "
                            r"\[遠處鑼鼓聲\] is clearly heard during this pause")
        self.assertRegex(p, r"Separate section: from 1\.5 s to 2\.5 s \(a full 1\.0 s\), .{1,80}?\(S2\) does 微笑拱手")
        self.assertRegex(p, r"Separate section: from about \d+\.\d s to \d+\.\d s \(a full 1\.0 s\), after the previous "
                            r"section ends, .{1,80}?\(S2\) does 微笑拱手")
        # t498u: 片子最长 11.54 秒（原 12.96），最后 1.5 秒那一拍跟着提前
        self.assertRegex(p, r"Separate section: from 10\.04 s to 11\.54 s \(a full 1\.5 s\), .{1,80}?\(S1\) does 抬頭望向皇榜")
        self.assertIn("it lasts a full 1.5 s as a real pause (nobody speaks), the sound is [遠處鑼鼓聲], clearly heard", p)
        self.assertIn("while 雙手撫胸，仰面大笑 (done while speaking, no extra pause)", p)
        self.assertIn("5.0 s in total", p)
        self.assertRegex(p, r"about \d+\.\d–\d+\.\d s is a silent action by .{1,80}?\(S2\) between the lines")  # 中间那拍不再漏掉
        self.assertIn("timed only by its words; its action is done while speaking and adds no pause", p)  # t476u
        self.assertIn("a section that has spoken words is timed by its words only", p)

    def test_old_suppressing_words_gone(self):
        p = self.p
        self.assertNotIn("only soft breathing and the room tone are heard", p)
        self.assertNotIn("do not make the action longer because of them", p)
        self.assertNotIn("Quiet indoor ambience", p)
        self.assertNotIn("0.75", p)
        self.assertIn("clearly audible at its own moment", p)


if __name__ == "__main__":
    unittest.main()
