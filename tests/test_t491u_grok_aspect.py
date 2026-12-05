# -*- coding: utf-8 -*-
"""t491u (MWCA-16)：Grok Imagine 生视频时比例停在 2:3（竖），项目是 1920x1080。
720p / 10s 已经由自动化设好，宽高比没人管。现在按项目画面大小点宽高比按钮、在菜单里选比例、读回按钮确认。
全用假的 CDP 页面（不连 Chrome、不生成）。"""
from __future__ import annotations

import os
import sys
import time
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from utility import grok_cdp as gc  # noqa: E402


class FakeEl:
    def __init__(self, page, text="", aria=None, role=None, popup=None, visible=True, on_click=None):
        self.page, self.text, self.aria, self.role, self.popup = page, text, aria, role, popup
        self.visible, self.on_click, self.clicks = visible, on_click, 0

    def is_visible(self):
        return self.visible

    def inner_text(self):
        return self.text

    def get_attribute(self, name):
        return {"aria-label": self.aria, "role": self.role, "aria-haspopup": self.popup}.get(name)

    def click(self, timeout=None):
        self.clicks += 1
        self.page.log.append(("click", self.aria or self.text))
        if self.on_click:
            self.on_click(self)


class FakeLoc:
    def __init__(self, els):
        self.els = list(els)

    def count(self):
        return len(self.els)

    def nth(self, i):
        return self.els[i]

    @property
    def first(self):
        return self.els[0]


class FakePage:
    """宽高比按钮 + 点开才出现的菜单（menuitemradio）。sel 只认自动化用到的几种写法。"""

    def __init__(self, current="2:3", options=("2:3", "3:2", "1:1", "9:16", "16:9"), aria="宽高比",
                 sticky=False, has_button=True):
        self.log, self.menu_open = [], False
        self.keyboard = types.SimpleNamespace(press=lambda k: (self.log.append(("key", k)), self._close()))
        self.button = FakeEl(self, "▯ " + current, aria=aria, popup="menu", on_click=self._open) if has_button else None
        self.others = [FakeEl(self, "720p", aria="视频分辨率", popup="menu"), FakeEl(self, "10s", aria="视频时长", popup="menu")]

        def pick(el):
            if not sticky:
                self.button.text = "▯ " + el.text
            self._close()

        self.items = [FakeEl(self, o, role="menuitemradio", on_click=pick) for o in options]

    def _open(self, _el):
        self.menu_open = True

    def _close(self):
        self.menu_open = False

    def locator(self, sel):
        buttons = self.others + ([self.button] if self.button else [])
        if sel.startswith('button[aria-label="'):
            lab = sel.split('"')[1]
            return FakeLoc([b for b in buttons if b.aria == lab])
        if sel.startswith('button[aria-label^="'):
            lab = sel.split('"')[1]
            return FakeLoc([b for b in buttons if (b.aria or "").startswith(lab)])
        if sel == 'button[aria-haspopup="menu"]':
            return FakeLoc([b for b in buttons if b.popup == "menu"])
        if sel == "button":
            return FakeLoc(buttons)
        if "menuitemradio" in sel:
            return FakeLoc(self.items if self.menu_open else [])
        return FakeLoc([])


class AspectTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(time, "sleep", lambda *_a: None)
        p.start()
        self.addCleanup(p.stop)
        self.said = []

    def status(self, msg):
        self.said.append(msg)

    def test_aspect_for_size(self):
        self.assertEqual(gc.aspect_for_size("1920x1080"), "16:9")
        self.assertEqual(gc.aspect_for_size("1080x1920"), "9:16")
        self.assertEqual(gc.aspect_for_size("1024x1024"), "1:1")
        self.assertEqual(gc.aspect_for_size("", "portrait"), "9:16")
        self.assertEqual(gc.aspect_for_size("", "landscape"), "16:9")
        self.assertEqual(gc.aspect_for_size("bad"), "16:9")

    def test_nearest(self):
        opts = ("2:3", "3:2", "1:1")
        self.assertEqual(gc.nearest_aspect("16:9", opts), "3:2")
        self.assertEqual(gc.nearest_aspect("9:16", opts), "2:3")
        self.assertEqual(gc.nearest_aspect("4:3", ("2:3", "3:2", "1:1", "16:9")), "3:2")
        self.assertEqual(gc.nearest_aspect("16:9", ("2:3", "16:9")), "16:9")
        self.assertEqual(gc.nearest_aspect("16:9", ()), "")

    def test_tom_case_2_3_to_16_9(self):
        pg = FakePage(current="2:3")
        self.assertTrue(gc._set_aspect(pg, "16:9", self.status))
        self.assertEqual(pg.button.text, "▯ 16:9")
        self.assertEqual([x for x in pg.log if x[0] == "click"], [("click", "宽高比"), ("click", "16:9")])
        self.assertTrue(any("2:3 → 16:9" in s for s in self.said))

    def test_already_right_not_clicked(self):
        pg = FakePage(current="16:9")
        self.assertTrue(gc._set_aspect(pg, "16:9", self.status))
        self.assertEqual(pg.log, [])

    def test_portrait(self):
        pg = FakePage(current="16:9")
        self.assertTrue(gc._set_aspect(pg, "9:16", self.status))
        self.assertEqual(pg.button.text, "▯ 9:16")

    def test_found_by_text_without_aria(self):
        pg = FakePage(current="2:3", aria=None)
        self.assertTrue(gc._set_aspect(pg, "16:9", self.status))
        self.assertEqual(pg.button.text, "▯ 16:9")

    def test_aria_with_value_prefix(self):
        pg = FakePage(current="2:3", aria="宽高比 2:3")
        self.assertTrue(gc._set_aspect(pg, "16:9", self.status))

    def test_nearest_when_missing(self):
        pg = FakePage(current="2:3", options=("2:3", "3:2", "1:1"))
        self.assertFalse(gc._set_aspect(pg, "16:9", self.status))  # 不是想要的，但选了最接近的
        self.assertEqual(pg.button.text, "▯ 3:2")
        self.assertTrue(any("最接近" in s for s in self.said))

    def test_no_button_only_warns(self):
        pg = FakePage(has_button=False)
        self.assertFalse(gc._set_aspect(pg, "16:9", self.status))
        self.assertTrue(any("没找到" in s for s in self.said))

    def test_readback_mismatch_warns_and_closes(self):
        pg = FakePage(current="2:3", sticky=True)
        self.assertFalse(gc._set_aspect(pg, "16:9", self.status))
        self.assertIn(("key", "Escape"), pg.log)
        self.assertTrue(any("没设上" in s for s in self.said))

    def test_click_error_never_raises(self):
        pg = FakePage(current="2:3")

        def boom(_el):
            raise RuntimeError("detached")

        pg.button.on_click = boom
        self.assertFalse(gc._set_aspect(pg, "16:9", self.status))

    def test_video_mode_sets_aspect_after_res_and_duration(self):
        pg = FakePage(current="2:3")
        calls = []
        with mock.patch.object(gc, "_video_mode_verified", lambda page: True), \
                mock.patch.object(gc, "_menu_pick", lambda page, labs, item, st=None: calls.append(item) or True):
            gc._set_video_mode(pg, "720p", "10s", self.status, aspect="16:9")
        self.assertEqual(calls, ["720p", "10s"])
        self.assertEqual(pg.button.text, "▯ 16:9")
        with mock.patch.object(gc, "_video_mode_verified", lambda page: True), \
                mock.patch.object(gc, "_menu_pick", lambda *a, **k: True), \
                mock.patch.object(gc, "_set_aspect") as sa:
            gc._set_video_mode(pg, "720p", "10s", self.status)
        sa.assert_not_called()  # 不给 aspect 不动比例

    def test_plumbing(self):
        def src(*p):
            with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
                return f.read()

        llm = src("utility", "llm_api.py")
        self.assertIn('aspect=grok_cdp.aspect_for_size(', llm)
        self.assertIn('extra_params.get("video_size")', llm)
        self.assertIn('"video_size": _size,', src("gui", "video_prompt_dialog.py"))
        g = src("utility", "grok_cdp.py")
        self.assertIn("_set_video_mode(page, resolution, duration, status, aspect=aspect)", g)
        self.assertIn("resolution=resolution, duration=duration, aspect=aspect)", g)


if __name__ == "__main__":
    unittest.main()
