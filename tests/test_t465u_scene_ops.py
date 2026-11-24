"""t465u: 场景分合并进场变换（两栏分组），去掉播放窗口下的场景分合按钮；场加工改名场扩展。"""
from __future__ import annotations

import ast
import os
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STRUCT = "gui/workflow/wf_scene_structure.py"
LAYOUT = "gui/workflow/wf_layout.py"


def _src(rel):
    return Path(ROOT, rel).read_text(encoding="utf-8-sig")


def _class_attr(name):
    tree = ast.parse(_src(STRUCT))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise KeyError(name)


def _method(name, ns):
    src = _src(STRUCT)
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            code = ast.get_source_segment(src, node)
            lines = code.splitlines()
            pad = len(lines[0]) - len(lines[0].lstrip())
            code = "\n".join(ln[pad:] if ln[:pad].strip() == "" else ln for ln in lines)
            exec(compile(code, STRUCT, "exec"), ns)
            return ns[name]
    raise KeyError(name)


class DialogGroupsTest(unittest.TestCase):
    def setUp(self):
        self.left = _class_attr("SCENE_OPS_LEFT")
        self.right = _class_attr("SCENE_OPS_RIGHT")

    def test_sections_in_order(self):
        # t466u: 场景变换去掉；左栏合并、增删，右栏排序、拆分。
        self.assertEqual([h for h, _hint, _i in self.left], ["场景合并", "场景增删"])
        self.assertEqual([h for h, _hint, _i in self.right], ["场景排序", "场景拆分"])

    def test_all_actions_present_once(self):
        values = [v for col in (self.left, self.right) for _h, _hint, items in col for v, _l in items]
        self.assertEqual(
            values,
            ["t2", "t3", "merge_next", "merge_prev", "clone", "delete",
             "swap_next", "swap_prev", "s_content", "s_audio"],
        )

    def test_merge_labels_tell_rewrite_from_mechanical(self):
        labels = dict(item for _h, _hint, items in self.left for item in items)
        self.assertTrue(labels["t2"].startswith("话合成一段"))
        self.assertTrue(labels["t3"].startswith("话合成一段"))
        self.assertTrue(labels["merge_next"].startswith("整场合并"))
        self.assertTrue(labels["merge_prev"].startswith("整场合并"))
        hint = self.left[0][1]
        self.assertIn("只写回这一场", hint)
        self.assertIn("不经模型", hint)
        self.assertIn("⏱", hint)

    def test_t1_removed(self):  # t466u: 并进了场扩展的细化本场
        src = _src(STRUCT)
        self.assertNotIn('"t1"', src)
        self.assertNotIn('"按现在的人物重写本场讲话")', src)  # 按钮没了（注释里还提到它）

    def test_dialog_dispatch(self):
        src = _src(STRUCT)
        self.assertIn('dlg.title("场变换")', src)
        self.assertIn("columns = [self.SCENE_OPS_LEFT, self.SCENE_OPS_RIGHT]", src)
        self.assertIn(
            'if picked in ("delete", "clone", "merge_next", "merge_prev", "swap_next", "swap_prev"):\n'
            "            self._run_scene_structure(picked)",
            src.replace("\r\n", "\n"),
        )
        self.assertIn("self.apply_scene_speech_transform(int(picked[1]))", src)


class OldButtonGoneTest(unittest.TestCase):
    def test_layout(self):
        lay = _src(LAYOUT)
        self.assertNotIn("btn_scene_edit", lay)
        self.assertNotIn('text="场景分合"', lay)
        self.assertIn('text="场变换"', lay)
        self.assertIn('text="场扩展"', lay)
        self.assertNotIn('text="场加工"', lay)

    def test_no_old_entry(self):
        src = _src(STRUCT)
        self.assertNotIn("_ask_scene_structure", src)
        self.assertNotIn("btn_scene_edit", src)
        self.assertNotIn('"场景分合"', src)


class RunStructureTest(unittest.TestCase):
    def _run(self, picked, answer=True):
        calls = []
        asked = []
        box = SimpleNamespace(askyesno=lambda title, text, parent=None: asked.append((title, text)) or answer)
        ns = {"messagebox": box}
        fn = _method("_run_scene_structure", ns)
        me = SimpleNamespace(
            root=None,
            _clone_current_scene=lambda: calls.append("clone"),
            _delete_current_scene=lambda: calls.append("delete"),
            _merge_with_neighbor=lambda d: calls.append(("merge", d)),
            _swap_with_neighbor=lambda d: calls.append(("swap", d)),
        )
        fn(me, picked)
        return calls, asked

    def test_clone_no_confirm(self):
        self.assertEqual(self._run("clone"), (["clone"], []))

    def test_delete_confirms(self):
        calls, asked = self._run("delete")
        self.assertEqual(calls, ["delete"])
        self.assertEqual(asked[0][0], "场变换")
        self.assertIn("删掉以后回不来", asked[0][1])
        self.assertEqual(self._run("delete", answer=False)[0], [])

    def test_merge_and_swap(self):
        self.assertEqual(self._run("merge_next")[0], [("merge", 1)])
        self.assertEqual(self._run("merge_prev")[0], [("merge", -1)])
        self.assertEqual(self._run("swap_next")[0], [("swap", 1)])
        self.assertEqual(self._run("swap_prev")[0], [("swap", -1)])
        self.assertIn("⏱", self._run("merge_next")[1][0][1])

    def test_none_does_nothing(self):
        self.assertEqual(self._run(None), ([], []))


if __name__ == "__main__":
    unittest.main()
