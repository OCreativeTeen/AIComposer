# -*- coding: utf-8 -*-
"""t452u: 讲话动作里每个 <N> 段是单独的一拍，不再合并同一个人连着的段；
加工写回不再把 ``['`` 写进讲话；新加的单独动作自己成一段（<1>(动作)<1>说话）；单独动作多给 1 秒（t454u: 固定 1 秒）。"""
import ast
import importlib
import os
import re
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sb = cp = None

ORIGINAL = ("<1>方才還立在那焦黑的殘垣前嘆息...咱们还是索性把这些田地都變賣了,"
            "<2>(坐在一旁，神色黯然)也只能这样了，去投奔我父亲家, 也得有些银两才好吧..唉..<2>(坐在一旁，神色黯然)")


def _src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read().replace("\r\n", "\n")


def _func(rel, name, ns):
    """从源文件里取出一个函数（类里的方法也行）单独执行，不导入整个模块（有 tkinter）。"""
    src = _src(rel)
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            code = textwrap.dedent(ast.get_source_segment(src, node))
            exec(code, ns)
            return ns[name]
    raise AssertionError(name)


def setUpModule():
    global sb, cp
    try:
        from tests.test_video_speaker_semantics import _install_stubs
        _install_stubs()
    except Exception:  # noqa: BLE001
        pass
    sb = importlib.import_module("utility.speak_beats")
    cp = importlib.import_module("config_prompt")


class BeatsTest(unittest.TestCase):
    def test_each_section_is_a_beat_no_merge(self):
        beats = sb.speak_beats(ORIGINAL)
        self.assertEqual([(b.speaker, b.silent) for b in beats], [(1, False), (2, False), (2, True)])
        self.assertEqual(beats[2].action_text, "坐在一旁，神色黯然")
        self.assertTrue(sb.has_separate_beats(ORIGINAL))
        self.assertFalse(sb.has_separate_beats("<1>你好<2>(点头)嗯"))
        self.assertTrue(sb.has_separate_beats("<1>你好<1>再见"))

    def test_action_seconds(self):
        self.assertEqual(sb.action_beat_seconds("点头"), 1.0)  # t475u: 简单动作 1 秒
        self.assertEqual(sb.action_beat_seconds("坐在蓬車內，望著窗外遠山輕嘆，久久不語"), 2.0)
        self.assertEqual(sb.action_beat_seconds("坐在蓬車內，望著窗外遠山輕嘆，久久不語，眼眶泛紅，又低頭看著手中的田契"), 2.0)
        self.assertEqual(sb.silent_beat_seconds(ORIGINAL), 1.5)


class RemixCleanupTest(unittest.TestCase):
    def test_list_values_become_text(self):
        self.assertEqual(sb.coerce_llm_text(["<1>(a)b", "<2>c"]), "<1>(a)b\n<2>c")
        self.assertEqual(sb.coerce_llm_text("['<1>(望着)说', '<2>嗯']"), "<1>(望着)说\n<2>嗯")
        self.assertEqual(sb.coerce_llm_text({"text": ["<1>好"]}), "<1>好")
        self.assertEqual(sb.coerce_llm_text(None), "")

    def test_strip_list_junk(self):
        got = sb.strip_list_junk("<1> ['(坐在蓬車內，望著窗外遠山輕嘆)方才還立在那']")
        self.assertEqual(got, "<1> (坐在蓬車內，望著窗外遠山輕嘆)方才還立在那")
        self.assertEqual(sb.strip_list_junk("['<1>(a)说', '<2>嗯']"), "<1>(a)说\n<2>嗯")
        self.assertEqual(sb.strip_list_junk("<1>他说[笑]好"), "<1>他说[笑]好")

    def test_clean_speak_action_never_writes_list_repr(self):
        ns = {"re": re, "coerce_llm_text": sb.coerce_llm_text, "strip_list_junk": sb.strip_list_junk}
        src = _src("gui/workflow/wf_scene_structure.py")
        exec(src[src.index("_ACTION_PAREN_RE ="):src.index("def spoken_flat")], ns)
        clean = ns["clean_speak_action"]
        for value in (["<1>(坐在蓬車內，望著窗外遠山輕嘆)"], "['<1>(坐在蓬車內，望著窗外遠山輕嘆)']",
                      "<1> ['(坐在蓬車內，望著窗外遠山輕嘆)方才"):
            out = clean(value)
            self.assertNotIn("['", out)
            self.assertNotIn("']", out)
            self.assertIn("(坐在蓬車內，望著窗外遠山輕嘆)", out)

    def test_new_leading_action_gets_own_section(self):
        added = "<1>(坐在蓬車內，望著窗外遠山輕嘆)方才還立在那" + ORIGINAL[len("<1>方才還立在那"):]
        got = sb.separate_leading_actions(added, ORIGINAL)
        self.assertTrue(got.startswith("<1>(坐在蓬車內，望著窗外遠山輕嘆)方才"))  # 后面有话说，留在同一段，按字数
        self.assertEqual(sb.separate_leading_actions("<1> (叹气)\n好吧", ""), "<1> (叹气)\n好吧")
        self.assertEqual(sb.separate_leading_actions("<2s>(低头)我不知道", ""), "<2s>(低头)我不知道")
        self.assertEqual(sb.separate_leading_actions("<1>(点头)", ""), "<1>(点头)")
        self.assertEqual(sb.separate_leading_actions("<1>(拱手)[嗯]先生来了", ""), "<1>(拱手)[嗯]先生来了")

    def test_remix_prompts_and_writeback(self):
        src = _src("gui/workflow/wf_scene_structure.py")
        self.assertIn("<1>(望着窗外远山轻叹)[衣料声]", src)
        self.assertEqual(src.count('+ _SPEAK_FORMAT_RULE + "\\n" + _SECTION_RULE + "\\n"'), 7)  # t464u: 承接场也用
        self.assertEqual(src.count('+ _REFINE_FORMAT_RULE + "\\n" + _SECTION_RULE + "\\n"'), 1)  # t466u: 细化本场
        self.assertIn('separate_leading_actions(fields["speak_action"], speech_now)', src)
        self.assertIn("separate_leading_actions(new_speech, speech_now)", src)
        self.assertIn("不要写成列表或数组", src)


class NoMergeTest(unittest.TestCase):
    def test_wf_speaking_no_collapse(self):
        collapse = _func("gui/workflow/wf_speaking.py", "_collapse_same_speaker_parts", {})
        self.assertEqual(collapse(None, [(1, "(叹)"), (1, "说"), (2, " "), (2, "嗯")]), [(1, "(叹)"), (1, "说"), (2, "嗯")])
        apply_ = _func("gui/workflow/wf_speaking.py", "_apply_collapsed_speaking", {})
        scene = {"speak_action": ORIGINAL}
        self.assertEqual(apply_(None, scene, ORIGINAL), ORIGINAL)
        self.assertEqual(scene["speak_action"], ORIGINAL)
        sections = _func("gui/workflow/wf_speaking.py", "_collapse_same_speaker_sections", {})
        got = sections(None, [{"speaker": 2, "start": 0, "end": 1, "text": "a"},
                              {"speaker": 2, "start": 1, "end": 2, "text": "(b)"}])
        self.assertEqual(len(got), 2)

    def test_remap_speaker_marks_keeps_sections(self):
        remap = _func("project_manager.py", "remap_speaker_marks", {})
        self.assertEqual(remap("<1>(叹)<1>说<2>嗯", {2: 1}), "<1> (叹) <1> 说 <1> 嗯")

    def test_dialogue_script_in_order(self):
        sc = {"speak_action": "<1>(望著窗外遠山輕嘆)<1>方才還立在那<2>(坐在一旁)也只能这样了<2>(坐在一旁，神色黯然)"}
        lines = cp.dialogue_script(sc)
        self.assertEqual(len(lines), 5)
        self.assertIn("only their action, mouth closed: 望著窗外遠山輕嘆", lines[0])
        self.assertIn("this action lasts 1.5 s as a real pause", lines[0])  # t475u: 一句 8 个字 = 复合动作
        self.assertIn("the sound is [sound effect or a short phrase of music]", lines[0])
        self.assertIn("says aloud: 方才還立在那", lines[1])
        self.assertIn("says aloud: 也只能这样了", lines[2])
        self.assertIn("while saying the line above", lines[3])
        self.assertIn("only their action, mouth closed: 坐在一旁，神色黯然", lines[4])
        self.assertIn("this action lasts 1.5 s", lines[4])
        two = cp.dialogue_script({"speak_action": "<1>你好<1>再见"})
        self.assertEqual(len(two), 2)  # 同一个人连着两段：两行，不合并

    def test_merged_chunks_no_longer_merge(self):
        self.assertEqual([c[1] for c in cp._merged_speaking_chunks({"speak_action": "<1>你好<1>再见"})], ["你好", "再见"])


class PromptRuleTest(unittest.TestCase):
    def test_transcript_has_rule_and_plan_only_when_needed(self):
        sc = {"speak_action": "<1>(望著窗外遠山輕嘆)<1>方才還立在那"}
        block = cp.format_spoken_transcript_block([sc])
        self.assertIn("Separate beats: every <N> section", block)
        self.assertIn("never merged", block)
        self.assertIn("Beat plan: 1) Speaker 1 pure action section, silent action only, mouth closed: "
                      "the action is 望著窗外遠山輕嘆, it lasts a full 1.5 s as a real pause (nobody speaks), "
                      "the sound is [sound effect or a short phrase of music], clearly heard; 2) Speaker 1 speaks, about",
                      block)
        self.assertLess(block.index("Separate beats:"), block.index("says aloud"))
        plain = cp.format_spoken_transcript_block([{"speak_action": "<1>你好<2>(点头)嗯"}])
        self.assertNotIn("Separate beats:", plain)
        self.assertNotIn("Beat plan:", plain)
        named = cp.speak_beat_plan_line({"speak_action": "<1>(微微一顿)[衣料声]<1>先生来了。", "actor": ""})
        self.assertIn("the action is 微微一顿, it lasts a full 1.0 s as a real pause (nobody speaks), "
                      "the sound is [衣料声], clearly heard", named)

    def test_bare_action_section_gets_a_sound_bracket(self):
        text = "<1>(望著窗外遠山輕嘆)<1>方才還立在那<1>(皱着眉)也只能这样了<1>(点一下头)"
        gaps = cp.bare_action_gaps(text)
        self.assertEqual([a for _pos, a in gaps], ["望著窗外遠山輕嘆", "点一下头"])
        filled = cp.apply_action_sounds(text, ["[远处风声]", "[嗯]"])
        self.assertIn("(望著窗外遠山輕嘆)[远处风声]<1>方才還立在那", filled)
        self.assertIn("(点一下头)[嗯]", filled)
        self.assertNotIn("[", text)
        self.assertEqual(cp.apply_action_sounds(text, ["[嗯]"]), text)
        self.assertEqual(cp.bare_action_gaps("<1>(微微一顿)[衣料声]<1>先生来了"), [])
        import utility.prompt_polish as pp
        self.assertEqual(pp._one_action_cue("衣料声"), "[衣料声]")
        self.assertEqual(pp._cues_from_reply('{"1":"[衣料声]","2":"轻叹"}', 2), ["[衣料声]", "[轻叹]"])
        opened = sb.ensure_scene_edge_actions("<1>(皱着眉)先生来了。")
        self.assertTrue(opened.startswith("<1> (皱着眉)[衣料声]"))
        self.assertIn("<1> 先生来了。", opened)
        self.assertTrue(opened.rstrip().endswith("(微微一顿)[衣料声]"))
        long_open = sb.ensure_scene_edge_actions("<1>(摊开双手，神情激动)这事不能再拖了")
        self.assertIn("(摊开双手)[衣料声]", long_open)
        self.assertIn("(神情激动)这事不能再拖了", long_open)
        kept = sb.ensure_scene_edge_actions("<1>(微微一顿)[衣料声]<1>先生来了。<1>(望着窗外远山轻叹)[衣料声]")
        self.assertIn("(微微一顿)[衣料声]", kept)
        self.assertIn("(望着窗外远山轻叹)[衣料声]", kept)
        self.assertNotIn("(望着窗外远山轻叹)[衣料声] <1>", kept)
        self.assertEqual(sb.ensure_scene_edge_actions(opened), opened)
        same = {"speak_action": "<1>(微微一顿)[衣料声]"}
        self.assertIs(pp.fill_scene_action_sounds(same), same)

    def test_strata_told_not_to_merge(self):
        pp = importlib.import_module("utility.prompt_polish")
        for sys_prompt in (pp._SYS_GENERAL, pp._SYS_H3):
            self.assertIn("Never merge two consecutive lines or sections of the same speaker", sys_prompt)
            self.assertLess(sys_prompt.index("Separate beats (t452u)"), sys_prompt.index("Output only the final prompt"))
        self.assertIn("Separate beats: ", pp._H3_LOCKED)
        self.assertIn("Beat plan: ", pp._H3_LOCKED)
        orig = "Speaker marks: x. Separate beats: every <N> section is its own beat. More."
        self.assertIn("Separate beats: every <N> section is its own beat.", pp.restore_h3_locked_lines(orig, "Speaker marks: x."))


class TimingTest(unittest.TestCase):
    def test_silent_action_adds_time(self):
        speech = cp.minimax_speech_seconds("你好")
        self.assertEqual(cp.scene_clip_seconds("<1>你好<1>(点头)"), round(speech + 1.0, 2))
        long_act = "坐在蓬車內，望著窗外遠山輕嘆，久久不語，眼眶泛紅，又低頭看著手中的田契"
        self.assertEqual(cp.scene_clip_seconds(f"<1>({long_act})<1>你好"), round(speech + 2.0, 1))
        self.assertEqual(cp.scene_clip_seconds("<1>(微笑)你好"), speech)  # 边说边做不加时间
        self.assertEqual(cp.scene_timing_extra(f"<1>({long_act})<1>你好"), (1, 0.0))
        self.assertEqual(cp.scene_action_beat_seconds(ORIGINAL), 1.5)

    def test_minimax_length_grows_with_silent_beat(self):
        text = "<1>" + "天" * 40
        L1 = cp.auto_length_for_backend(text, True)[2]
        L2 = cp.auto_length_for_backend(text + "<1>(转身望向远处的山)", True)[2]
        self.assertAlmostEqual(L2 - L1, 1.5, places=2)  # t475u: 一句 8 个字 = 复合动作 1.5 秒


if __name__ == "__main__":
    unittest.main()
