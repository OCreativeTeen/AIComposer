# -*- coding: utf-8 -*-
"""图片修改：只有勾了「人物」才把肖像一起发。图1 = 本场图，图2.. = 本场 actor 里有肖像文件的人；
没勾「人物」时一张肖像都不发。提示词写清楚「图N 是谁的肖像」；放不下的人退回文字描述。"""
import importlib
import os
import unittest
from unittest import mock


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pr = cpdf = None

LIN = {"label": "人物", "role": "person", "name": "woman/mature/chinese/林芳", "pos": 2, "look": "妻子",
       "image": "/p/林芳.png"}
CHEN = {"label": "人物", "role": "person", "name": "man/mature/chinese/陈强", "pos": 3, "look": "丈夫",
        "image": "/p/陈强.png"}
NOPIC = {"label": "人物", "role": "person", "name": "girl/child/chinese/小雨", "pos": 4, "look": "女儿", "image": ""}
HOST_NOPIC = {"label": "讲员", "role": "host", "name": "man/mature/chinese", "pos": 1, "look": "", "image": ""}


def setUpModule():
    global pr, cpdf
    try:  # 和其它测试一样：没有 tk / 外部服务的环境先装上替身
        from tests.test_video_speaker_semantics import _install_stubs
        _install_stubs()
    except Exception:  # noqa: BLE001
        pass
    pr = importlib.import_module("utility.portrait_refs")
    cpdf = importlib.import_module("utility.content_pdf")


class PortraitRowsTest(unittest.TestCase):
    def test_actor_unchecked_sends_no_portraits(self):
        rows = pr.scene_portrait_rows([HOST_NOPIC, LIN, NOPIC, CHEN], use_actor=False)
        self.assertEqual(rows, [])

    def test_actor_checked_keeps_people_without_portrait_but_not_host(self):
        rows = pr.scene_portrait_rows([HOST_NOPIC, LIN, NOPIC], use_actor=True)
        self.assertEqual([r["role"] for r in rows], ["person", "person"])
        self.assertEqual(rows[1]["portrait"], "")

    def test_web_numbering_from_image2_and_shared_file(self):
        twin = dict(CHEN, name="man/mature/chinese/陈强", pos=5)
        rows, refs = pr.number_web_rows(pr.scene_portrait_rows([LIN, CHEN, twin], use_actor=True), "/s/base.png", "grok")
        self.assertEqual(refs, ["/p/林芳.png", "/p/陈强.png"])
        self.assertEqual([r["image_no"] for r in rows], [2, 3, 3])

    def test_web_cap_drops_to_text(self):
        many = [dict(LIN, name=f"woman/mature/chinese/人{i}", image=f"/p/{i}.png", pos=i) for i in range(1, 7)]
        rows, refs = pr.number_web_rows(pr.scene_portrait_rows(many, use_actor=True), "/s/b.png", "gemini")
        self.assertEqual(len(refs), 4)  # 5 张 = 图1 + 4 张肖像
        self.assertEqual([r["image_no"] for r in rows][-2:], [0, 0])
        text = "\n".join(pr.portrait_reference_lines(rows, backend="gemini"))
        self.assertIn("人5（妻子）这次没有附肖像", text)

    def test_backend_limits(self):
        self.assertEqual(pr.max_images("grok"), 5)
        self.assertEqual(pr.max_images("gemini"), 5)
        self.assertEqual(pr.max_images("qn"), 3)
        self.assertEqual(pr.max_images("moss"), 4)
        cp = importlib.import_module("config_prompt")
        self.assertEqual(cp.COMFY_MAX_REFS["qn"] + 1, pr.max_images("qn"))
        self.assertEqual(cp.COMFY_MAX_REFS["moss"] + 1, pr.max_images("moss"))
        self.assertEqual(cpdf.MAX_INPUT_IMAGES, pr.max_images("grok"))


class PromptLinesTest(unittest.TestCase):
    def _rows(self):
        rows, _ = pr.number_web_rows(pr.scene_portrait_rows([HOST_NOPIC, LIN, CHEN], use_actor=True), "/s/b.png")
        return rows

    def test_explicit_mapping_and_instructions(self):
        text = "\n".join(pr.portrait_reference_lines(self._rows(), backend="grok"))
        self.assertIn("图2 是林芳（妻子）的肖像", text)
        self.assertIn("图3 是陈强（丈夫）的肖像", text)
        self.assertIn("把图1里的林芳（妻子）调整成这张肖像里的人", text)
        self.assertIn("脸（最重要", text)
        self.assertIn("发型和衣服", text)
        self.assertIn("构图", text)
        self.assertIn("姿势", text)
        self.assertIn("Image 2 is the portrait of 林芳（妻子）", text)
        self.assertIn("Do not add or remove people", text)
        self.assertIn("最主要的那个人", text)
        self.assertIn("第二主要的那个人", text)
        self.assertIn("先数图1里有几个人", text)
        self.assertNotIn("讲员", text)

    def test_no_portraits_no_lines(self):
        self.assertEqual(pr.portrait_reference_lines([dict(NOPIC, portrait="")]), [])

    def test_comfy_english_with_backend_refs(self):
        cp = importlib.import_module("config_prompt")
        rows = pr.scene_portrait_rows([LIN, CHEN, dict(NOPIC, image="/p/小雨.png")], use_actor=True)
        rows, refs = cp.comfy_cast_rows(rows, "qn")
        self.assertEqual(len(refs), 2)
        text = "\n".join(pr.portrait_reference_lines(rows, backend="qn", comfy=True))
        self.assertIn("Picture 2 is the portrait of 林芳（妻子）", text)
        self.assertIn("Picture 3 is the portrait of 陈强（丈夫）", text)
        self.assertIn("小雨（女儿） has no portrait attached this time", text)
        self.assertNotIn("图2", text)
        moss = "\n".join(pr.portrait_reference_lines(cp.comfy_cast_rows(rows and pr.scene_portrait_rows(
            [LIN], use_actor=True), "moss")[0], backend="moss", comfy=True))
        self.assertIn("image 2 is the portrait of 林芳", moss)

    def test_labels(self):
        self.assertEqual(pr.person_label(dict(HOST_NOPIC, image="/p/h.png")), "讲员")
        self.assertEqual(pr.person_label({"role": "person", "name": "man/young/chinese", "pos": 3}), "第3位人物")
        long_note = dict(LIN, look="穿蓝色毛衣，低头看手机")
        self.assertEqual(pr.person_label(long_note), "林芳")
        self.assertIn("穿蓝色毛衣", pr.person_desc(long_note))

    def test_actor_checked_allows_adding(self):
        text = "\n".join(pr.portrait_reference_lines(self._rows(), backend="grok", use_actor=True))
        self.assertNotIn("Do not add or remove people", text)
        self.assertIn("没有肖像的人不要删", text)
        self.assertIn("keep about that many", text.lower())


class SceneLookupTest(unittest.TestCase):
    def test_scene_actor_reference_images_with_portrait_files(self):
        """场景 actor → 只有有肖像文件的人；讲员不在本场就没有；文件名 = 名字。"""
        found = {"woman/mature/chinese/林芳": "/a/woman_mature_chinese_林芳.png"}

        def fake(role, name, avatar_dir="", override_label="", style=None):
            return found.get(name, "")

        import sys

        from utility.actor_edit_fields import split_actor_edit_body

        scene = {"actor": "woman/mature/chinese/林芳（妻子） | man/mature/chinese/陈强（丈夫）"}
        entries = [{"label": "人物", "role": "person", "body": "woman/mature/chinese/林芳（妻子）"},
                   {"label": "人物", "role": "person", "body": "man/mature/chinese/陈强（丈夫）"}]
        pm = sys.modules.get("project_manager") or importlib.import_module("project_manager")
        with mock.patch.object(cpdf, "actor_image_for", side_effect=fake), \
                mock.patch("os.path.isfile", return_value=True), \
                mock.patch.object(pm, "actor_text_for_generation", lambda t: t, create=True), \
                mock.patch.object(pm, "active_actor_entries", lambda t: entries, create=True), \
                mock.patch.object(pm, "split_actor_motion", split_actor_edit_body, create=True), \
                mock.patch.object(pm, "actor_is_absent", lambda b: False, create=True):
            rows = cpdf.scene_actor_reference_images(scene, avatar_dir="/a", base_image="/s/b.png", style="x")
        self.assertEqual([r["role"] for r in rows], ["person", "person"])
        self.assertEqual(pr.scene_portrait_rows(rows, use_actor=False), [])
        picked = pr.scene_portrait_rows(rows, use_actor=True)
        self.assertEqual([r["name"] for r in picked], ["woman/mature/chinese/林芳", "man/mature/chinese/陈强"])
        rows2, refs = pr.number_web_rows(picked, os.path.abspath("/s/b.png"))
        self.assertEqual(rows2[0]["image_no"], 2)
        self.assertEqual(len(refs), 1)


class DialogWiringTest(unittest.TestCase):
    def test_build_request_skips_portraits_unless_actor_checked(self):
        with open(os.path.join(ROOT, "gui", "picture_prompt_dialog.py"), encoding="utf-8") as fh:
            src = fh.read()
        body = src[src.index("def build_request(scene: dict, quiet: bool = False):"):]
        body = body[:body.index("return prompt, [base, *refs], meta")].replace("\r\n", "\n")
        gate = body[body.index("if use_actor:"):]
        self.assertIn("rows = scene_actor_reference_images", gate)
        self.assertIn("scene_portrait_rows(", gate)
        self.assertIn("number_web_rows(rows, base, backend)", gate)
        self.assertIn("portrait_reference_lines(rows", body)
        self.assertIn("if use_actor else []", body)


if __name__ == "__main__":
    unittest.main()
