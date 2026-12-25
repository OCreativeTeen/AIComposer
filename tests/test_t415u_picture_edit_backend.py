"""t415u: 图片修改窗口里直接选生图后端（默认 QN = Qwen 图片编辑，ComfyUI），提交 / 全集提交都用它。"""
from __future__ import annotations

import ast
import os
import sys
import textwrap
import types
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DLG = Path(ROOT, "gui/picture_prompt_dialog.py").read_text(encoding="utf-8").replace("\r\n", "\n")


def _module_ns():
    """只取模块级的后端常量和 picture_edit_backend / _clean_choice，不导入 tkinter / config。"""
    tree = ast.parse(DLG)
    want = {"_DEFAULT_CHOICE", "PICTURE_CONTENT_CHOICES", "PICTURE_LIGHT_CHOICES", "PICTURE_CAMERA_CHOICES",
            "PICTURE_EDIT_BACKENDS", "DEFAULT_PICTURE_EDIT_BACKEND", "COMFY_PICTURE_BACKENDS",
            "PICTURE_BACKGROUND_CHOICES",
            "picture_edit_backend", "_clean_choice"}
    parts = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") in want for t in node.targets):
            parts.append(ast.get_source_segment(DLG, node))
        elif isinstance(node, ast.FunctionDef) and node.name in want:
            parts.append(ast.get_source_segment(DLG, node))
    cp = types.SimpleNamespace(
        STORY_STYLE_CHOICES=(("podcast", "播客"), ("story_speak", "故事对话"), ("story_act", "故事表演")),
        PICTURE_FLOW_TEXT_CHOICES=(("keep", ""),),
    )
    slots = types.ModuleType("utility.scene_image_slots")
    slots.IMAGE_CHOICE_KEYS = ("clip_image",)
    prev = sys.modules.get("utility.scene_image_slots")
    sys.modules["utility.scene_image_slots"] = slots
    ns = {"config_prompt": cp, "clean_fyi_history": lambda saved: []}
    exec("\n\n".join(parts), ns)
    ns["_restore"] = lambda: (sys.modules.__setitem__("utility.scene_image_slots", prev) if prev is not None
                              else sys.modules.pop("utility.scene_image_slots", None))
    return ns


class BackendChoiceTest(unittest.TestCase):
    def setUp(self):
        self.ns = _module_ns()
        self.addCleanup(self.ns["_restore"])

    def test_options_and_default_qn(self):
        keys = [k for k, _t in self.ns["PICTURE_EDIT_BACKENDS"]]
        # 2026-12-08: Qwen 2511 / SeedVR2 / Qwen + SeedVR2（原 MOSS 选项改成 SeedVR2）
        self.assertEqual(keys, ["qn", "seedvr2", "qn_seedvr2", "grok", "gemini"])
        self.assertEqual(self.ns["DEFAULT_PICTURE_EDIT_BACKEND"], "qn")
        self.assertEqual(self.ns["_DEFAULT_CHOICE"]["backend"], "qn")
        self.assertEqual(set(self.ns["COMFY_PICTURE_BACKENDS"]), {"qn", "seedvr2", "qn_seedvr2"})

    def test_normalise(self):
        f = self.ns["picture_edit_backend"]
        self.assertEqual(f(None), "qn")
        self.assertEqual(f("bogus"), "qn")
        self.assertEqual(f(" MOSS "), "seedvr2")  # 记过的旧 MOSS → SeedVR2
        self.assertEqual(f("seedvr2"), "seedvr2")
        self.assertEqual(f("qn_seedvr2"), "qn_seedvr2")
        self.assertEqual(f("Qwen + SeedVR2"), "qn_seedvr2")
        self.assertEqual(f("grok"), "grok")
        self.assertEqual(f("gemini"), "gemini")

    def test_clean_choice_persists_backend(self):
        cc = self.ns["_clean_choice"]
        self.assertEqual(cc(None)["backend"], "qn")
        self.assertEqual(cc({})["backend"], "qn")
        self.assertEqual(cc({"backend": "grok"})["backend"], "grok")
        self.assertEqual(cc({"backend": "minimax"})["backend"], "qn")


    def test_legacy_narrative_does_not_select_picture_content(self):
        clean = self.ns["_clean_choice"]
        self.assertEqual(clean({"narrative": "tech"})["content_mode"], "keep")
        self.assertEqual(clean({"narrative": "exec"})["content_mode"], "keep")
        self.assertEqual(clean({"content_mode": "story_act"})["content_mode"], "keep")
        for task in ("keep", "restyle", "extract"):
            self.assertNotIn("task", clean({"task": task}))


class PictureContentPromptTest(unittest.TestCase):
    def test_style_only_preserves_cast_and_does_not_apply_scene_text(self):
        import config_prompt

        prompt, _ = config_prompt.build_picture_content_edit_prompt(
            {"visual": "scene-only text"}, [{"role": "host", "name": "Host", "image_no": 2}],
            content_mode="keep", visual_style="Realistic", scene_style="梦幻 (Dream)",
        )
        self.assertIn("same people, identities, poses, action and objects", prompt)
        self.assertIn("Scene style / 场景风格: Dream", prompt)
        self.assertNotIn("scene-only text", prompt)
        self.assertNotIn("portrait of", prompt)

    def test_cast_edit_only_shows_host_with_portrait(self):
        import config_prompt

        rows = [{"role": "host", "name": "woman/mature/chinese/Host", "image_no": 0},
                {"role": "person", "name": "man/mature/chinese/Guest", "image_no": 2}]
        for backend, ref in (("qn", "Picture"), ("moss", "image"), ("", "Image")):
            for mode in ("podcast", "story_speak", "story_act"):
                args = dict(content_mode=mode, visual_style="Realistic", backend=backend)
                prompt, _ = config_prompt.build_picture_content_edit_prompt({}, rows, **args)
                self.assertIn("Keep any narration off-screen", prompt)
                self.assertIn(f"{ref} 2 is the portrait of Guest", prompt)
                self.assertNotIn("portrait of Host", prompt)
                visible = [dict(rows[0], image_no=3), rows[1]]
                prompt, _ = config_prompt.build_picture_content_edit_prompt({}, visible, **args)
                self.assertIn(f"{ref} 3 is the portrait of Host", prompt)


class DialogWiringTest(unittest.TestCase):
    def test_backend_var_saved_and_row_always_shown(self):
        self.assertIn('backend_var = tk.StringVar(value=picture_edit_backend(last.get("backend")))', DLG)
        cur = DLG.split("def current_choice()", 1)[1].split("\n    def ", 1)[0]
        self.assertIn('"backend": picture_edit_backend(backend_var.get())', cur)
        row = DLG.split('text="生图后端"', 1)[0][-300:]
        self.assertNotIn('if mode != "portrait":', row)  # t461u: 没有提取人物肖像了，后端一直显示
        self.assertIn("for _v, _t in PICTURE_EDIT_BACKENDS:", DLG)

    def _on_submit(self, backend, mode="modify", picked=("grok", "Profile 1")):
        body = DLG.split("    def on_submit(scope: str = \"scene\") -> None:", 1)[1].split("\n    if mode != \"modify\":", 1)[0]
        ns = _module_ns()
        self.addCleanup(ns["_restore"])
        calls = []
        ns.update({
            "_submit_scope": {"v": "scene"}, "mode": mode, "dlg": None,
            "backend_var": types.SimpleNamespace(get=lambda: backend),
            "background_proc_var": types.SimpleNamespace(get=lambda: "none"),
            "_submit_background": lambda: calls.append(("background",)),
            "backend_available": lambda _b: True,
            "COMFY_PICTURE_BACKENDS": ns["COMFY_PICTURE_BACKENDS"],
            "messagebox": types.SimpleNamespace(showwarning=lambda *a, **k: None),
            "on_go": lambda b, a: calls.append(("go", b, a)),
            "_run_portrait_extract": lambda a: calls.append(("portrait", a)),
            "ask_llm_and_account": lambda *a, **k: calls.append(("ask", k.get("fixed_backend"))) or picked,
        })
        exec("def on_submit(scope='scene'):" + body, ns)
        return ns, calls

    def test_comfy_backends_go_direct_both_scopes(self):
        for b in ("qn", "seedvr2", "qn_seedvr2"):
            for scope in ("scene", "episode"):
                ns, calls = self._on_submit(b)
                ns["on_submit"](scope)
                self.assertEqual(calls, [("go", b, "")])
                self.assertEqual(ns["_submit_scope"]["v"], scope)

    def test_web_backends_ask_account_only(self):
        for b in ("grok", "gemini"):
            ns, calls = self._on_submit(b, picked=(b, "Profile 2"))
            ns["on_submit"]("episode")
            self.assertEqual(calls, [("ask", b), ("go", b, "Profile 2")])
        ns, calls = self._on_submit("grok", picked=None)
        ns["on_submit"]("scene")
        self.assertEqual(calls, [("ask", "grok")])

    def test_portrait_mode_removed(self):
        # t461u: 「提取人物肖像」移到人物窗；on_submit 不再有 portrait 分支
        ns, calls = self._on_submit("qn", mode="portrait", picked=("grok", "P"))
        ns["on_submit"]("episode")
        self.assertEqual(calls, [("go", "qn", "")])
        self.assertNotIn("_run_portrait_extract", DLG)


class ComfyPathTest(unittest.TestCase):
    def test_comfy_paths_exist_for_every_edit_type(self):
        go = DLG.split("    def on_go(", 1)[1].split("\n    def on_submit", 1)[0]
        self.assertIn("comfy = config_prompt.comfy_backend(backend)", go)
        for call in ("build_comfy_cover_step_prompt", "build_picture_content_edit_prompt", "build_comfy_upscale_prompt"):
            self.assertIn(call + "(", go)
        flows = Path(ROOT, "gui/workflow/wf_prompt_flows.py").read_text(encoding="utf-8")
        # 2026-12-08: 三个 ComfyUI 后端都经 generate_image_comfy(后端, ...) 分派
        self.assertIn("generate_image_comfy(comfy_b, prompt, list(images)", flows)
        self.assertIn('extra["image_backend"] = b', flows)


if __name__ == "__main__":
    unittest.main()
