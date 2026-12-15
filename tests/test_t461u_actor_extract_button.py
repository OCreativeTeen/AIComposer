"""t461u: 人物窗「提取肖像」（只这一位）替换「用这张」；图片修改里去掉「提取人物肖像」。"""
from __future__ import annotations

import ast
import glob
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from utility.actor_portrait_extract import (  # noqa: E402
    REVIEW_IGNORED,
    REVIEW_OK,
    STATUS_FAILED,
    STATUS_IGNORED,
    STATUS_OK,
    STATUS_REPLACED,
    actor_identity,
    extract_single_actor_portrait,
)


def _src(rel):
    return Path(ROOT, rel).read_text(encoding="utf-8")


def _seg(rel, name):
    src = _src(rel)
    node = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == name)
    return ast.get_source_segment(src, node)


class SingleActorExtractTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="t461_")
        self.avatar = os.path.join(self.tmp, "avatar")
        os.makedirs(self.avatar)
        self.scene_img = os.path.join(self.tmp, "scene.png")
        Path(self.scene_img).write_bytes(b"SCENE")
        self.a = {"role": "person", "body": "woman/mature/chinese/林氏", "label": "人物1", "note": "青衫，低头"}
        self.b = {"role": "person", "body": "man/youth/chinese/霍啟", "label": "人物2", "note": "坐在窗边"}
        self.scene = {"clip_image": self.scene_img, "actor_refs": [dict(self.a), dict(self.b)], "speaking": "<1>台词。"}
        self.gen, self.reviews = [], []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _dest(self, role, name, avatar_dir="", style=None):
        return os.path.join(avatar_dir, actor_identity(name).replace("/", "_") + ".png")

    def _path(self, role, name, avatar_dir="", style=None):
        p = self._dest(role, name, avatar_dir)
        return p if os.path.isfile(p) else ""

    def _run(self, actor, answer=REVIEW_OK, scene=None, fail=False):
        def generate(image, row, prompt):
            self.gen.append((os.path.basename(image), row["body"], prompt))
            if fail:
                return ""
            p = os.path.join(self.tmp, f"grok_{len(self.gen)}.png")
            Path(p).write_bytes(b"NEW")
            return p

        def review(row, path, kind):
            self.reviews.append((row["body"], kind, Path(path).read_bytes()))
            return answer

        return extract_single_actor_portrait(
            self.scene if scene is None else scene, actor, self.avatar, generate=generate, review=review,
            portrait_path=self._path, portrait_dest=self._dest,
        )

    def test_only_the_opened_actor_is_extracted(self):
        out = self._run(dict(self.b, body="man/youth/chinese/霍啟（站着）"))  # 括号不算身份
        self.assertEqual(len(self.gen), 1)
        self.assertEqual(self.gen[0][:2], ("scene.png", "man/youth/chinese/霍啟"))
        self.assertIn("坐在窗边", self.gen[0][2])  # 这一场 actor 栏里那一行的形象描述
        self.assertEqual(self.reviews, [("man/youth/chinese/霍啟", "replace", b"NEW")])
        self.assertEqual(out["results"][0]["status"], STATUS_OK)
        self.assertEqual(Path(self._dest("person", self.b["body"], self.avatar)).read_bytes(), b"NEW")
        self.assertFalse(os.path.isfile(self._dest("person", self.a["body"], self.avatar)))
        self.assertEqual(Path(self.scene_img).read_bytes(), b"SCENE")  # 场景图不动

    def test_existing_portrait_reextracted_ok_replaces_ignore_keeps(self):
        old = self._dest("person", self.a["body"], self.avatar)
        Path(old).write_bytes(b"OLD")
        out = self._run(self.a, answer=REVIEW_IGNORED)
        self.assertEqual(len(self.gen), 1)  # 已有肖像也重新提取
        self.assertEqual(out["results"][0]["status"], STATUS_IGNORED)
        self.assertEqual(Path(old).read_bytes(), b"OLD")
        self.assertEqual(glob.glob(os.path.join(self.avatar, "*.bak*")), [])
        out = self._run(self.a, answer=REVIEW_OK)
        self.assertEqual(out["results"][0]["status"], STATUS_REPLACED)
        self.assertEqual(Path(old).read_bytes(), b"NEW")
        baks = glob.glob(os.path.join(self.avatar, "*.bak*"))
        self.assertEqual([Path(p).read_bytes() for p in baks], [b"OLD"])

    def test_grok_failure_keeps_old(self):
        old = self._dest("person", self.a["body"], self.avatar)
        Path(old).write_bytes(b"OLD")
        out = self._run(self.a, fail=True)
        self.assertEqual(out["results"][0]["status"], STATUS_FAILED)
        self.assertEqual(self.reviews, [])
        self.assertEqual(Path(old).read_bytes(), b"OLD")

    def test_narrator_and_missing_clip_image(self):
        out = self._run({"role": "host", "body": "man/elder/chinese/讲员甲"})
        self.assertEqual((out["reason"], self.gen), ("host", []))
        out = self._run(self.a, scene={"actor_refs": [self.a]})
        self.assertEqual((out["reason"], self.gen), ("no_scene_clip_image", []))
        out = self._run(self.a, scene={"clip_image": os.path.join(self.tmp, "gone.png"), "actor_refs": [self.a]})
        self.assertEqual(out["reason"], "no_scene_clip_image")

    def test_actor_not_in_scene_still_extracted(self):
        other = {"role": "person", "body": "man/elder/chinese/甄士隐"}
        out = self._run(other)
        self.assertEqual([g[1] for g in self.gen], ["man/elder/chinese/甄士隐"])
        self.assertEqual(out["results"][0]["status"], STATUS_OK)


class ActorWindowWiringTest(unittest.TestCase):
    DLG = _seg("gui/workflow/wf_actors.py", "_open_portrait_dialog")

    def test_use_this_button_replaced_by_extract(self):
        self.assertNotIn('text="用这张"', self.DLG)
        self.assertNotIn("def use_picked", self.DLG)
        self.assertIn('extract_btn = ttk.Button(btns, text="提取肖像", command=extract_portrait)', self.DLG)
        btns = self.DLG[self.DLG.index("btns = ttk.Frame(dlg)"):]
        self.assertLess(btns.index('text="增加人物"'), btns.index('text="提取肖像"'))
        self.assertLess(btns.index('text="提取肖像"'), btns.index('text="肖像处理"'))
        self.assertIn("if not review:\n            extract_btn.pack(side=tk.LEFT, padx=6)", self.DLG)

    def test_confirm_still_applies_browsed_candidate(self):
        confirm = self.DLG[self.DLG.index("def confirm() -> None:"):self.DLG.index("def _commit_edited_person")]
        self.assertEqual(confirm.count("apply_picked(name)"), 2)  # 人物 / 讲员两条路都先设候选图为肖像
        self.assertIn("if browser.picked() and not apply_picked(name):", confirm)
        self.assertIn('browser.pick_hint = "确认 = 设为这一位的肖像"', self.DLG)

    def test_extract_runs_single_actor_off_ui_thread(self):
        run = self.DLG[self.DLG.index("def extract_portrait()"):self.DLG.index("def paste(")]
        for bit in ('if holder.get("mode") != "person"', 'get_file_path(scene, "clip_image")',
                    "这一场还没有场景图（clip_image），没法提取肖像。", 'fixed_backend="grok"',
                    "extract_single_actor_portrait(", "self._portrait_review_from_worker(actor, kind, parent=dlg)",
                    "threading.Thread(target=work, daemon=True).start()", "self.root.after(0, lambda: done(out))",
                    "reset_browser(current)", 'extract_btn.state(["disabled"])', "dlg.grab_set()"):
            self.assertIn(bit, run)
        self.assertNotIn("verify", run)
        self.assertNotIn("strata", run.lower())

    def test_narrator_disables_button(self):
        chrome = self.DLG[self.DLG.index("def apply_domain_chrome()"):self.DLG.index("def toggle_domain()")]
        self.assertIn('extract_btn.state(["disabled"] if holder["mode"] == "host" else ["!disabled"])', chrome)


class PictureDialogTest(unittest.TestCase):
    def test_option_removed(self):
        src = _src("gui/picture_prompt_dialog.py")
        modes = next(ast.literal_eval(n.value) for n in ast.parse(src).body
                     if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "PICTURE_EDIT_MODES")
        self.assertEqual([m[0] for m in modes], ["modify", "beats", "cover", "upscale"])
        self.assertNotIn("提取人物肖像", src.split("def open_picture_prompt_dialog", 1)[0].split("PICTURE_EDIT_MODES", 1)[1].split("def ", 1)[0])
        self.assertNotIn("review_portrait", src)
        self.assertNotIn('mode == "portrait":', src)
        self.assertIn('if mode in ("cast", "portrait")', src)  # 旧的记忆选择不会打开空窗口

    def test_auto_flow_unchanged(self):
        flows = _src("gui/workflow/wf_prompt_flows.py")
        step = flows[flows.index("def portrait_step(scene, label)"):flows.index("def scene_status(head)")]
        self.assertIn("review_portraits_for_scene(", step)
        self.assertIn("self._portrait_review_from_worker(act, kind)", step)
        self.assertNotIn("extract_single_actor_portrait", flows)


if __name__ == "__main__":
    unittest.main()
