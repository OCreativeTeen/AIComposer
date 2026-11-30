"""t453u: MiniMax H3 给单独动作拍（不说话的开头 / 结尾动作）留时间。

问题：讲话≈18.9 秒 > MiniMax 上限 13.67 秒，整场按 0.723 压缩；提示词又要求「0.0 秒就开口、不许闭嘴开场」、
「动作在说话时做」，单独动作拍不在 <d> 对话时间线里，所以模型不给它们时间。
修正：不加音频（audio_mode none）且有单独动作拍时，把动作拍按顺序写进对话时间线（秒数按语速档换算），
改掉 0.0 秒开口那句，语速句 / On camera 句说明动作拍，soundscape 写呼吸 / 叹气（非语言声音）。
"""
import importlib
import os
import re
import unittest

SA = ("<1>(坐在蓬車內，望著窗外遠山輕嘆)<1>方才那幾畝薄田也已變賣了，往後的日子只能靠岳丈家接濟"
      "<2>也只能這樣了……唉..<2>(坐在一旁，神色黯然)")
SPEAKING = "<1>方才那幾畝薄田也已變賣了，往後的日子只能靠岳丈家接濟<2>也只能這樣了……唉.."
ACTOR = "人物1: man/middle/chinese/甄士隐\n人物2: woman/middle/chinese/封氏"
OPEN_CLAUSE = "lip sync starts at 0.0 s on the very first syllable"


def setUpModule():
    global cp, sb, pp
    try:
        from tests.test_video_speaker_semantics import _install_stubs
        _install_stubs()
    except Exception:  # noqa: BLE001
        pass
    cp = importlib.import_module("config_prompt")
    sb = importlib.import_module("utility.speak_beats")
    pp = importlib.import_module("utility.prompt_polish")


def _scene(sa=SA, speaking=SPEAKING):
    return {"id": 15, "visual": "蓬车内。", "speak_action": sa, "speaking": speaking, "actor": ACTOR}


def _h3(sc=None, *, audio_mode="none", speed=0.743, seconds=13.67):  # t454u: 18.4 秒 → 0.743
    return cp.build_h3_prompt([sc or _scene()], language="zh", audio_mode=audio_mode, use_visual=True,
                              use_speaking=True, seconds=seconds, speech_speed=speed)


def _desc(p):
    return p.split("integrated_multimodal_description:", 1)[1].split("\n\noverall_soundscape:", 1)[0]


class SilentBeatsHelperTest(unittest.TestCase):
    def test_nonverbal_hint(self):
        self.assertEqual(sb.nonverbal_hint("望著窗外遠山輕嘆"), "a quiet sigh")
        self.assertEqual(sb.nonverbal_hint("坐在一旁，神色黯然"), "soft breathing")

    def test_interleave_full_second_not_scaled(self):
        """t456u: 单独动作在片子里占满 1 秒，不按语速档压缩；写明 0.0–1.0 秒和最后一秒。"""
        rows = cp._scene_speakers(_scene())
        said = ["A says: <d>[Chinese] x</d>", "B says: <d>[Chinese] y</d>"]
        out, info = cp.h3_silent_beats(_scene(), rows, said, scale=0.7, seconds=13.6666667)
        self.assertEqual(len(out), 4)
        self.assertTrue(out[0].startswith("Separate section: from 0.0 s to 1.5 s (a full 1.5 s), "))
        self.assertIn("甄士隐 (S1) does 坐在蓬車內，望著窗外遠山輕嘆", out[0])
        self.assertIn("a quiet sigh", out[0])
        self.assertIn("This section plays by itself", out[0])
        self.assertEqual(out[1], "A says: <d>[Chinese] x</d>")
        self.assertEqual(out[2], "B says: <d>[Chinese] y</d>")
        self.assertTrue(out[3].startswith("Separate section: from 12.17 s to 13.67 s (a full 1.5 s), "))
        self.assertIn("封氏 (S2) does 坐在一旁，神色黯然 for a full 1.5 s as a real pause: nobody speaks and all lips "
                      "stay closed; the sound [sound effect or a short phrase of music] is clearly heard", out[3])  # t475u
        self.assertIn("The next section starts only after it ends.", out[3])
        self.assertEqual((info["opening"], info["closing"], info["total"], info["speech_seconds"]), (1.5, 1.5, 3.0, 10.7))
        self.assertIn("0.0–1.5 s is a silent action by 甄士隐 (S1) before the first word", info["summary"])
        self.assertIn("12.17–13.67 s is a silent action by 封氏 (S2) after the last word", info["summary"])
        self.assertIn("remaining 10.7 s", info["summary"])
        self.assertNotIn(". ", info["summary"][:-1])  # 一句话，Strata 锁定时整句换回
        self.assertNotIn(" 0.7 s", " ".join(out) + info["summary"])

    def test_no_silent_beats_or_mismatch_is_noop(self):
        rows = cp._scene_speakers(_scene())
        said = ["a", "b"]
        self.assertEqual(cp.h3_silent_beats(_scene(sa=SPEAKING), rows, said), (said, None))
        self.assertEqual(cp.h3_silent_beats(_scene(), rows, ["only one"]), (["only one"], None))

    def test_pace_line_speech_gets_remaining_seconds(self):
        base = cp.h3_speech_pace_line(0.711, 13.67)
        self.assertIn("so that all the lines fit into the 14 seconds;", base)
        line = cp.h3_speech_pace_line(0.711, 13.67, 2.0)
        self.assertIn("all the lines fit into the 11.7 seconds left after the silent action beats, which keep their "
                      "full 2.0 s of closed-lips action and are not spoken", line)
        self.assertNotIn(". ", line)  # 仍然是一句话（Strata 锁定整句）

    def test_beat_plan_silent_full_second(self):
        line = cp.speak_beat_plan_line(_scene(), 0.711)
        self.assertIn("pure action section, silent action only, mouth closed: the action is 坐在蓬車內，望著窗外遠山輕嘆, "
                      "it lasts a full 1.5 s", line)
        self.assertIn("it lasts a full 1.5 s", cp.speak_beat_plan_line(_scene()))
        sp = cp.minimax_speech_seconds("方才那幾畝薄田也已變賣了，往後的日子只能靠岳丈家接濟")
        self.assertIn(f"speaks, about {round(sp * 0.711, 1):g} s", line)  # 讲话仍按语速档压缩

    def test_auto_speed_compresses_only_speech(self):
        D = 311 / 24
        total = cp.scene_clip_seconds(SA)
        _len, speed, secs, _n = cp.auto_minimax_dynamic_choice(SA, None)
        self.assertEqual(secs, total)
        silent = cp.scene_action_beat_seconds(SA)
        if total > D:
            self.assertEqual(speed, round(max(cp.AUTO_SPEED_FLOOR, (D - silent) / (total - silent)), 3))
        long_plain = "<1>" + "我们今天一定要把这件事情说清楚，" * 6
        _l, s2, t2, _n2 = cp.auto_minimax_dynamic_choice(long_plain, None)
        self.assertEqual(s2, round(max(cp.AUTO_SPEED_FLOOR, D / t2), 3))  # 没有单独动作：照旧


class SilentBeatsPromptTest(unittest.TestCase):
    def test_prompt_gives_silent_beats_full_second(self):
        p = _h3(speed=0.711, seconds=328 / 24)
        d = _desc(p)
        self.assertNotIn(OPEN_CLAUSE, p)
        self.assertIn("the clip opens with a full 1.5 s silent action beat with every mouth closed; lip sync starts on "
                      "the very first syllable of the first spoken line at 1.5 s", p)
        self.assertIn("except the silent action beats, which play on their own", p)
        self.assertIn("fit into the 10.7 seconds left after the silent action beats", p)
        self.assertIn("Silent beats: every action-only beat is a real pause that keeps its own time by how complex", p)
        self.assertIn("the action is 坐在蓬車內，望著窗外遠山輕嘆, it lasts a full 1.5 s", p)
        i_open = d.find("Separate section: from 0.0 s to 1.5 s (a full 1.5 s), 甄士隐 (S1) does 坐在蓬車內")
        i_d1 = d.find("<d>[Chinese] 方才")
        i_d2 = d.find("<d>[Chinese] 也只能")
        i_end = d.find("Separate section: from 12.17 s to 13.67 s (a full 1.5 s), 封氏 (S2) does 坐在一旁")
        self.assertTrue(0 <= i_open < i_d1 < i_d2 < i_end, (i_open, i_d1, i_d2, i_end))
        self.assertEqual(re.findall(r"<d>.*?</d>", d),
                         ["<d>[Chinese] 方才那幾畝薄田也已變賣了，往後的日子只能靠岳丈家接濟</d>",
                          "<d>[Chinese] 也只能這樣了……唉..</d>"])
        sound = p.split("overall_soundscape:", 1)[1].split("non_diegetic_music:", 1)[0]
        self.assertIn("During each silent action beat the action is not spoken", sound)
        self.assertIn("[sound effect or a short phrase of music]", sound)
        self.assertIn("That bracket is not spoken", sound)
        self.assertNotIn("<d>", sound)
        self.assertNotIn("At 00:", d)  # 不用镜头切换的时间戳写法
        self.assertNotIn(" 0.7 s", p)

    def test_no_silent_beats_prompt_unchanged(self):
        p = _h3(_scene(sa=SPEAKING))
        self.assertIn(OPEN_CLAUSE, p)
        self.assertNotIn("Silent beats:", p)
        self.assertNotIn("silent action beat", p)

    def test_talk_mode_audio_drives_no_interleave(self):
        p = _h3(audio_mode="talk", speed=1.0, seconds=13.67)
        self.assertNotIn("Silent beats:", p)
        self.assertNotIn("First, a silent opening", p)

    def test_strata_restore_keeps_silent_beats(self):
        p = _h3()
        body = p.split("integrated_multimodal_description:", 1)[1]
        polished = "[Shot 1] A man and a woman sit in a carriage. He says: <d>[Chinese] 方才</d> Then she replies."
        out = pp.restore_h3_locked_lines(body, pp.restore_h3_dialogue(body, polished))
        self.assertIn("Separate section: from 0.0 s to 1.5 s", out)
        self.assertIn("Silent beats: every action-only beat is a real pause that keeps its own time by how complex", out)
        self.assertIn("<d>[Chinese] 也只能這樣了……唉..</d>", out)

    def test_same_speaker_action_and_sound_stay_their_own_section(self):
        text = ("<1>好好的一个家，竟被烧成了残垣断壁"
                "<2> (神色黯然) [轻轻哭泣] <2> 也只能这样了，去投奔我父亲家")
        sc = _scene(sa=text, speaking=text)
        rows = cp._scene_speakers(sc)
        said = ["甄士隐 (S1) says: <d>[Chinese] 好好的一个家</d>",
                "封氏 (S2) says: <d>[Chinese] 也只能这样了</d>"]
        out, info = cp.h3_silent_beats(sc, rows, said, seconds=8)
        self.assertEqual(len(out), 3)
        self.assertIn("<d>[Chinese] 好好的一个家</d>", out[0])
        self.assertNotIn("神色黯然", out[0])
        self.assertNotIn("轻轻哭泣", out[2])
        self.assertIn("Separate section:", out[1])
        self.assertIn("封氏 (S2) does 神色黯然", out[1])
        self.assertIn("[轻轻哭泣]", out[1])
        self.assertIn("plays by itself", out[1])
        self.assertEqual(out[2], said[1])
        self.assertIsNotNone(info)


# t454u: 单独动作固定 1 秒；括号里的字在任何地方都不算讲话长度
SCENE15 = ("<1>(坐在蓬車內，望著窗外遠山輕嘆)<1>方才还立在那焦黑的残垣前叹息，又见这几十亩水田连年受旱的样子，"
           "过些日子, 咱们还是索性把这些田地都变卖了,<2>也只能这样了，去投奔我父亲家, 也得有些银两才好吧.. 唉..<2>(坐在一旁，神色黯然)")


class T454uTimingTest(unittest.TestCase):
    def test_action_only_is_exactly_one_second(self):
        self.assertEqual(sb.action_beat_seconds("点头"), 1.0)  # t475u: 简单动作 1 秒
        self.assertEqual(sb.action_beat_seconds("坐在蓬車內，望著窗外遠山輕嘆"), 1.5)
        self.assertEqual(sb.action_beat_seconds("坐在蓬車內，望著窗外遠山輕嘆，久久不語，眼眶泛紅，又低頭看著手中的田契"), 2.0)
        self.assertEqual(sb.action_beat_seconds("摊开双手，神情激动"), 1.5)
        self.assertEqual(sb.action_beat_seconds("摊开双手，神情激动，眉头紧锁"), 2.0)
        self.assertEqual(cp.scene_action_beat_seconds(SCENE15), 3.0)

    def test_parentheses_never_count_as_speech(self):
        plain = "<1>方才说了几句话<2>也只能这样了"
        with_acts = "<1>(坐在蓬車內，望著窗外遠山輕嘆，久久不語)方才说了几句话<2>也只能这样了(低头不语，眼眶泛红)"
        self.assertEqual(cp.minimax_speech_seconds(with_acts), cp.minimax_speech_seconds(plain))
        self.assertEqual(cp.speaking_seconds_estimate(with_acts)[0], cp.speaking_seconds_estimate(plain)[0])
        self.assertEqual(cp.scene_clip_seconds(with_acts), cp.scene_clip_seconds(plain))  # 边说边做不加时间
        self.assertEqual(cp.scene_clip_seconds(plain + "<2>(神色黯然)"), round(cp.scene_clip_seconds(plain) + 1.0, 2))

    def test_scene15_length(self):
        speech = cp.minimax_speech_seconds(SCENE15)
        self.assertEqual(speech, 15.4)  # 字数估算加快 6% 之后；「吧.. 唉..」四个点各算一个字
        self.assertEqual(cp.scene_clip_seconds(SCENE15), 18.4)  # 15.4 讲话 + 1.5 + 1.5 纯动作
        _len, speed, secs, _note = cp.auto_minimax_dynamic_choice(SCENE15, 17.32)
        self.assertEqual((secs, speed), (18.4, 0.7))

    def test_square_brackets_add_time_and_are_not_a_split(self):
        from utility.speak_beats import scene_sfx_seconds, sfx_cue_seconds
        from utility.speaking_marks import speaking_segment_count, turn_is_action_only
        from utility.speaking_marks import parse_speaking_turns

        self.assertEqual(sfx_cue_seconds("虫鸣"), 1.5)
        self.assertEqual(sfx_cue_seconds("一段中国传统丝竹，笛声缓缓从远处传来"), 3.0)
        self.assertAlmostEqual(scene_sfx_seconds("<1>你好 [虫鸣]"), 1.5)
        speech = cp.minimax_speech_seconds("<1>你好")
        self.assertEqual(cp.scene_clip_seconds("<1>你好 [虫鸣]"), speech)  # 方括号不另加秒
        self.assertEqual(cp.scene_clip_seconds("<1>(点头)[嗯]"), 1.0)  # 只有一句动作和方括号，按动作（t475u: 1 秒）
        said = cp.minimax_speech_seconds("这事不能再拖了")
        self.assertEqual(cp.scene_clip_seconds("<1>(点头)[嗯]这事不能再拖了"), said)  # 动作后面还有话说，按字数
        trail = "<2>(伏案，垂目看着杯中酒)唉……进京赶考的事。(轻叹一声)[酒杯放下的闷响]"
        self.assertEqual(
            cp.scene_clip_seconds(trail),
            cp.minimax_speech_seconds(trail),
        )  # t476u: 这一段有对白，只按说话算；话说完后的动作配方括号也边说边做，不另加
        long_act = "坐在蓬車內，望著窗外遠山輕嘆"
        self.assertEqual(sb.action_beat_seconds(f"({long_act})[一段中国传统丝竹，笛声缓缓从远处传来]"), 1.5)
        self.assertEqual(
            cp.scene_clip_seconds(f"<1>你好({long_act})[一段中国传统丝竹，笛声缓缓从远处传来]"),
            speech,
        )  # t476u: 同一段有对白：按说话算
        only = parse_speaking_turns("<1>[庭院虫鸣]")[0]
        self.assertFalse(turn_is_action_only(only))
        self.assertEqual(speaking_segment_count("<1>你好 [庭院虫鸣]<2>(拱手)", True), 2)
        self.assertEqual(speaking_segment_count("<1>你好 [庭院虫鸣]<2>请。", True), 1)

    def test_still_preview_ignores_parentheses(self):
        from utility.still_preview import estimate_speaking_preview_seconds as est
        self.assertEqual(est("<1>(坐在蓬車內，望著窗外遠山輕嘆)<1>方才说了许多话<2>(坐)"), est("<1>方才说了许多话") + 2.5)
        self.assertEqual(est("<1>(微笑，望著窗外遠山)方才说了许多话"), est("<1>方才说了许多话"))

    def test_tts_never_reads_parentheses(self):
        self.assertEqual(sb.strip_actions_for_tts("(坐在蓬車內，望著窗外遠山輕嘆)"), "")
        self.assertEqual(sb.strip_actions_for_tts("（微笑）你好<0.5>再见（点头）"), "你好<0.5>再见")
        with open(os.path.join(ROOT, "gui", "workflow", "wf_clip_audio.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertEqual(src.count("strip_actions_for_tts("), 1)  # 按时间轴生成：去掉括号
        self.assertIn("tts_texts_with_pauses(", src)  # t475u: 整段生成也去掉括号，动作段换成静音


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _method(rel, name, ns):
    """只取出 GUI 模块里的一个方法单独执行（不导入 tkinter）。"""
    import ast
    import textwrap
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        src = fh.read()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            exec(textwrap.dedent(ast.get_source_segment(src, node)), ns)
            return ns[name]
    raise AssertionError(name)


class T455uParenthesesKeptTest(unittest.TestCase):
    """t455u: 括号（动作）永远不从讲话 / 时间记录里删；只有送给 TTS 的字去掉括号。"""

    def test_reattach_actions(self):
        self.assertEqual(sb.reattach_actions("(坐在蓬車內)方才说了(叹气)", "方才所说"), "(坐在蓬車內)方才所说(叹气)")
        self.assertEqual(sb.reattach_actions("(坐在一旁，神色黯然)", "啊"), "(坐在一旁，神色黯然)")
        self.assertEqual(sb.reattach_actions("你好", "你好啊"), "你好啊")
        self.assertEqual(sb.reattach_actions("(笑)你好", ""), "(笑)你好")

    def test_timing_tts_keeps_parentheses_in_record(self):
        from types import SimpleNamespace

        sent = []

        class AP:
            def get_duration(self, wav):
                return 2.0

            def make_silence(self, secs):
                sent.append(("silence", secs))
                return f"sil{secs}"

            def concat_audios(self, chain):
                return "joined"

        class Speech:
            def synthesize_speaker_text_to_wav(self, voice, text, lang):
                sent.append(("tts", text))
                return "w.wav"

        stored = [
            {"speaker": 1, "start": 0.0, "end": 1.0, "text": "(坐在蓬車內，望著窗外遠山輕嘆)"},
            {"speaker": 1, "start": 1.2, "end": 5.0, "text": "(抬头)方才说了"},
            {"speaker": 2, "start": 5.3, "end": 7.0, "text": "也只能这样了"},
            {"speaker": 2, "start": 7.2, "end": 8.0, "text": "(坐在一旁，神色黯然)"},
        ]
        pm = SimpleNamespace(actor_entries=lambda a: [{"body": "甲"}, {"body": "乙"}],
                             resolve_actor_voice=lambda b: "v" + b)
        fn = _method("gui/workflow/wf_clip_audio.py", "_clip_wav_from_speaking_timing", {"project_manager": pm})
        me = SimpleNamespace(_timing_sections=lambda sc: stored, speech_service=Speech(), _MIN_SECTION_GAP_SEC=0.3,
                             workflow=SimpleNamespace(ffmpeg_audio_processor=AP(), language="zh"))
        wav, timing = fn(me, {"actor": "x", "speak_action": "..."})
        self.assertEqual(wav, "joined")
        self.assertEqual([t for k, t in sent if k == "tts"], ["方才说了", "也只能这样了"])  # TTS 不念括号
        self.assertEqual([t["text"] for t in timing], [s["text"] for s in stored])  # 记录原样（含括号、含单独动作段）
        self.assertEqual(timing[0]["end"], 1.5)  # 这段两句短语，1.5 秒，不念
        self.assertIn(("silence", 1.5), sent)

    def test_span_rows_not_merged(self):
        from types import SimpleNamespace

        stored = [
            {"speaker": 1, "start": 0.0, "end": 1.0, "text": "(坐在蓬車內)"},
            {"speaker": 1, "start": 1.0, "end": 4.0, "text": "方才说了"},
        ]
        fn = _method("gui/workflow/wf_span_audio.py", "_merged_timing_rows", {})
        me = SimpleNamespace(_timing_sections=lambda sc: stored)
        rows = fn(me, {"speak_action": "<1>(坐在蓬車內)<1>方才说了"})
        self.assertEqual([r[3] for r in rows], ["(坐在蓬車內)", "方才说了"])

    def test_transcribe_paths_reattach_actions(self):
        with open(os.path.join(ROOT, "gui", "workflow", "wf_span_audio.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("reattach_actions(body, spoken)", src)
        self.assertIn("reattach_actions(parts[index][1], text)", src)
        self.assertNotIn("spoken or body))", src)


if __name__ == "__main__":
    unittest.main()
