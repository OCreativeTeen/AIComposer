"""t466u: 场扩展「细化本场」讲话写得更细腻：每句配表情、在场没话的人加话、按名单分 <N>、讲员 / 无讲员；
场变换里的「场景变换」（按现在的人物重写本场讲话）去掉。"""
from __future__ import annotations

import ast
import os
import re
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STRUCT = "gui/workflow/wf_scene_structure.py"


def _src(rel):
    return Path(ROOT, rel).read_text(encoding="utf-8-sig")


def _module_ns():
    """只取 wf_scene_structure 里几条规则和 refine_cast_rules，不导入 tkinter。"""
    src = _src(STRUCT)
    tree = ast.parse(src)
    want_assign = {"_SPEAK_FORMAT_RULE", "_SECTION_RULE", "_KEEP_WORDS", "_REFINE_FORMAT_RULE", "REFINE_SPEECH_RULE"}
    body = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") in want_assign for t in node.targets):
            body.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name == "refine_cast_rules":
            body.append(node)
    ns = {}
    exec(compile(ast.Module(body=body, type_ignores=[]), STRUCT, "exec"), ns)
    return ns


def _rows(spec):
    return [{"role": role, "label": role, "body": body} for role, body in spec]


def _cast(ns, rows, speak_action):
    kind = None
    if rows:
        a = rows[0]["role"]
        b = rows[1]["role"] if len(rows) > 1 else None
        kind = {
            ("person", "person"): "dialogue",
            ("host", "person"): "narrator_then_person",
            ("person", "host"): "person_then_narrator",
        }.get((a, b)) or ("narrator_only" if a == "host" else "person_only")

    def turns(text):
        out = []
        for m in re.finditer(r"<(\d+)>([^<]*)", text or ""):
            out.append(SimpleNamespace(speaker=int(m.group(1)), text=m.group(2)))
        return out

    def flat(text):
        return re.sub(r"[（(][^（()）]*[）)]|\s+", "", text or "")

    ns.update(
        project_manager=SimpleNamespace(active_actor_entries=lambda _t: rows),
        config_prompt=SimpleNamespace(scene_speech_transform=lambda _t: (kind, "") if kind else None),
        parse_speaking_turns=turns,
        spoken_flat=flat,
    )
    import sys
    import types

    fake = types.ModuleType("utility.actor_format")
    fake.ref_who = lambda row, pos=None, zh=False: f"{row['name']}（actor 第{pos}位）"
    saved = sys.modules.get("utility.actor_format")
    pkg = sys.modules.get("utility")
    saved_attr = getattr(pkg, "actor_format", None) if pkg else None
    sys.modules["utility.actor_format"] = fake
    if pkg is not None:
        pkg.actor_format = fake
    try:
        return ns["refine_cast_rules"]("x", speak_action)
    finally:
        if saved is not None:
            sys.modules["utility.actor_format"] = saved
        else:
            sys.modules.pop("utility.actor_format", None)
        if pkg is not None:
            if saved_attr is not None:
                pkg.actor_format = saved_attr
            else:
                try:
                    delattr(pkg, "actor_format")
                except AttributeError:
                    pass


class RefineRuleTextTest(unittest.TestCase):
    def setUp(self):
        self.ns = _module_ns()

    def test_no_more_verbatim_rule(self):
        fmt = self.ns["_REFINE_FORMAT_RULE"]
        self.assertIn(self.ns["_KEEP_WORDS"], self.ns["_SPEAK_FORMAT_RULE"])  # 别的提示照旧
        self.assertNotIn("不要改、不要删原来已经说出来的字", fmt)
        self.assertIn("不要原样照抄", fmt)
        self.assertIn("圆括号", fmt)

    def test_speech_rule(self):
        rule = self.ns["REFINE_SPEECH_RULE"]
        self.assertIn("不要照抄原来的句子", rule)
        self.assertIn("更细腻", rule)
        self.assertIn("每一句说出来的话，都在同一段里配一对圆括号", rule)
        self.assertIn("<1>(皱着眉)这事不能再拖了", rule)
        self.assertIn("不要写只有圆括号的一段", rule)
        self.assertIn("动作后面是方括号", rule)
        self.assertIn("还没有话的人（只出镜的第四位除外），给他加几句自己的话", rule)
        self.assertIn("不要另编一套关系", rule)
        self.assertIn("不要拉长一倍", rule)

    def test_section_rule_kept(self):
        sec = self.ns["_SECTION_RULE"]
        self.assertIn("不要合并成一段", sec)
        self.assertIn("不要写成列表或数组", sec)


class RefineCastRulesTest(unittest.TestCase):
    def setUp(self):
        self.ns = _module_ns()

    def test_no_narrator_and_missing_speaker(self):
        rows = _rows([("person", "小美"), ("person", "阿明")])
        out = _cast(self.ns, rows, "<1>你来了。<2>(点头)")
        self.assertIn("<1> 是 小美（actor 第1位）：用这个人自己的口气说话。", out)
        self.assertIn("这场没有讲员：只由人物自己说话，不要加讲员或旁白。", out)
        self.assertIn("这几个人在对话", out)
        self.assertIn("<2> 阿明（actor 第2位） 在场，但现在没有话", out)  # 只有动作不算有话
        self.assertIn("不出现」的人不算，不占号", out)

    def test_everyone_speaks_no_missing_line(self):
        rows = _rows([("person", "小美"), ("person", "阿明")])
        out = _cast(self.ns, rows, "<1>你来了。<2>来了。")
        self.assertNotIn("现在没有话", out)

    def test_narrator_first(self):
        rows = _rows([("host", "讲员甲"), ("person", "小美"), ("person", "阿明")])
        out = _cast(self.ns, rows, "<1>那天下着雨。<2>你好。")
        self.assertIn("<1> 是 讲员甲（actor 第1位）：讲员，用旁白口吻、第三人称讲述", out)
        self.assertNotIn("这场没有讲员", out)
        self.assertIn("讲员先用旁白口吻把这场讲清楚，人物再回应。", out)
        self.assertIn("<3> 阿明（actor 第3位） 在场，但现在没有话", out)
        self.assertNotIn("<1> 讲员甲（actor 第1位） 在场", out)

    def test_fourth_only_on_screen(self):
        rows = _rows([("person", "甲"), ("person", "乙"), ("person", "丙"), ("person", "丁")])
        out = _cast(self.ns, rows, "<1>走吧。<2>好。<3>等等。<4>我也去。")
        self.assertIn("第4位是 丁（actor 第4位）：只出现在画面里，不要给他台词，不要写 <4>。", out)
        self.assertIn("指向只出镜的第四位的话，改给名单里合适的人说", out)
        self.assertNotIn("<4> 是", out)

    def test_narrator_only(self):
        rows = _rows([("host", "讲员甲")])
        out = _cast(self.ns, rows, "")
        self.assertIn("只有讲员开口", out)
        self.assertNotIn("现在没有话", out)

    def test_empty_cast(self):
        out = _cast(self.ns, [], "")
        self.assertIn("人物名单是空的", out)


class RefineWiringTest(unittest.TestCase):
    def test_refine_uses_new_rules(self):
        src = _src(STRUCT).replace("\r\n", "\n")
        body = src[src.index("    def _refine_current_scene("):]
        body = body[: body.index("\n    def ", 10)]
        self.assertIn("+ REFINE_SPEECH_RULE", body)
        self.assertIn('+ _REFINE_FORMAT_RULE + "\\n" + _SECTION_RULE + "\\n"', body)
        self.assertNotIn("_SPEAK_FORMAT_RULE", body)
        self.assertIn("refine_cast_rules(actor_text, speech_now)", body)
        self.assertIn("ensure_scene_edge_actions(", body)
        self.assertIn("separate_leading_actions(new_speech, speech_now)", body)
        self.assertNotIn('scene["speaking"] =', body)


class OldTransformGoneTest(unittest.TestCase):
    def test_dialog_and_handler(self):
        src = _src(STRUCT)
        self.assertNotIn('"t1"', src)
        self.assertIn('elif picked in ("t2", "t3"):', src)
        self.assertIn("def apply_scene_speech_transform(self, span: int = 2)", src)
        self.assertNotIn("fetch = 1 if span <= 1", src)

    def test_prompt_single_scene_branch_gone(self):
        cp = _src("config_prompt.py")
        start = cp.index("def build_scene_speech_transform_prompt(")
        body = cp[start: cp.index("\ndef ", start + 10)]
        self.assertNotIn("span == 1", body)
        self.assertNotIn("10 到 12 秒", body)
        self.assertIn("16 到 20 秒", body)
        self.assertIn("22 到 28 秒", body)


if __name__ == "__main__":
    unittest.main()
