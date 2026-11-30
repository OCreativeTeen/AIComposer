# -*- coding: utf-8 -*-
"""t473u: Grok 修图固定用 Tom（bjtombj2023）的 Chrome profile，Suno 固定用 ocreativeteen；两边互不串。
用假的 CDP 浏览器 / 标签测 chrome_account 的账户识别和挑标签。不连 Chrome。"""
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    import config  # noqa: F401,E402
except ImportError:  # 没装全依赖的机器：chrome_account 只用到 config 的几个可选属性
    import types

    sys.modules["config"] = types.ModuleType("config")

from utility import chrome_account as ca  # noqa: E402

TOM_CTX = "F1A5C1541AA0"
OCT_CTX = "7787F0273366"
NTP_TOM = ["Google Account: tom bj  (bjtombj2023@gmail.com)"]
NTP_OCT = ["Google Account: Org Creative  (ocreativeteen@gmail.com)"]


class FakeFrame:
    def __init__(self, page, labels):
        self.page, self.labels = page, labels

    def evaluate(self, js, arg=None):
        if js is not ca.ACCOUNT_EMAIL_JS:
            raise AssertionError("unexpected js")
        self.page.probed += 1
        return list(self.labels)


class FakePage:
    def __init__(self, browser, url, ctx, labels=None, tid=""):
        self.browser_, self.url, self.ctx_id, self.tid = browser, url, ctx, tid or f"T{id(self)}"
        self.frames = [FakeFrame(self, labels or [])]
        self.probed = 0
        self.closed = False
        self.context = type("C", (), {"browser": browser})()

    def is_closed(self):
        return self.closed

    def close(self):
        self.closed = True
        self.browser_.ctx.pages.remove(self)

    def bring_to_front(self):
        pass


class FakeCDP:
    def __init__(self, browser):
        self.browser = browser

    def send(self, method, params=None):
        assert method == "Target.createTarget", method
        pg = FakePage(self.browser, params["url"], params["browserContextId"], tid=f"new{len(self.browser.ctx.pages)}")
        self.browser.ctx.pages.append(pg)
        self.browser.created.append((params["url"], params["browserContextId"]))
        return {"targetId": pg.tid}


class FakeCtx:
    def __init__(self, browser):
        self.browser, self.pages = browser, []

    def new_page(self):
        raise AssertionError("不该用 ctx.new_page()（不知道开在哪个 profile）")


class FakeBrowser:
    def __init__(self):
        self.ctx = FakeCtx(self)
        self.contexts = [self.ctx]
        self.created = []

    def new_browser_cdp_session(self):
        return FakeCDP(self)

    def add(self, url, ctx, labels=None):
        pg = FakePage(self, url, ctx, labels)
        self.ctx.pages.append(pg)
        return pg


def _live_browser():
    """AI-ACER 2026-11-29 的样子：grok.com 和 suno 在 ocreativeteen 的 context；Tom 的 context 里没有 grok 标签。"""
    b = FakeBrowser()
    b.add("https://grok.com/", OCT_CTX)
    b.add("https://xeno-canto.org/", TOM_CTX)
    b.add("chrome://new-tab-page/", TOM_CTX, NTP_TOM)
    b.add("https://suno.com/create?wid=default", OCT_CTX)
    b.add("https://gemini.google.com/app/x", TOM_CTX, NTP_TOM)
    b.add("chrome://new-tab-page/", OCT_CTX, NTP_OCT)
    return b


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patches = [
            mock.patch.object(ca, "CONTEXT_CACHE", Path(self.tmp.name) / "ctx.json"),
            mock.patch.object(ca, "_browser_key", lambda browser: "ws://run1"),
            mock.patch.object(ca, "_page_ctx_id", lambda page: page.ctx_id),
            mock.patch.object(ca, "_target_id", lambda page: page.tid),
            mock.patch.dict(os.environ, {"CHROME_PROFILE_TOM": "Default", "CHROME_PROFILE_OCT": "Profile 1"}),
            mock.patch.dict(ca._ctx_ids, {}, clear=True),
            mock.patch.dict(ca._learned, {}, clear=True),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)


class LearnTest(Base):
    def test_learns_both_contexts_from_account_emails(self):
        b = _live_browser()
        self.assertEqual(ca.learn_contexts(b), {ca.TOM: TOM_CTX, ca.OCT: OCT_CTX})
        # 只读新标签页 / Google 页面，别的网站（grok / suno / xeno-canto）不去读
        for pg in b.ctx.pages:
            if "google" not in pg.url and "new-tab" not in pg.url:
                self.assertEqual(pg.probed, 0, pg.url)

    def test_cache_shared_between_processes(self):
        ca.learn_contexts(_live_browser())
        ca._ctx_ids.clear()
        ca._learned.clear()
        bare = FakeBrowser()  # 新进程：页面上认不出，但缓存里有这次 Chrome 运行的对照
        self.assertEqual(ca.learn_contexts(bare), {ca.TOM: TOM_CTX, ca.OCT: OCT_CTX})
        with mock.patch.object(ca, "_browser_key", lambda browser: "ws://run2"):  # Chrome 重开：旧对照不算
            ca._ctx_ids.clear()
            self.assertEqual(ca.learn_contexts(bare, force=True), {})

    def test_one_context_is_one_account(self):
        ca.remember("k", ca.TOM, "X")
        ca.remember("k", ca.OCT, "X")
        self.assertEqual({d: v for (k, d), v in ca._ctx_ids.items()}, {"Profile 1": "X"})

    def test_emails_and_probe(self):
        self.assertEqual(ca.emails_in(NTP_OCT + ["x"]), {"ocreativeteen@gmail.com"})
        self.assertEqual(ca.account_for_email("BJTOMBJ2023@gmail.com"), ca.TOM)
        self.assertTrue(ca._probe_page("chrome://new-tab-page/"))
        self.assertTrue(ca._probe_page("https://notebook.google.com/"))
        self.assertFalse(ca._probe_page("https://grok.com/imagine"))
        self.assertFalse(ca._probe_page("https://evilgoogle.com/"))


class PickTest(Base):
    def test_grok_uses_tom_context_only(self):
        b = _live_browser()
        grok = [p for p in b.ctx.pages if "grok.com" in p.url]
        self.assertEqual(ca.filter_pages(grok), [])  # ocreativeteen 窗口里的 grok 不算 Tom 的（t473u 的根因）
        with ca.use("oct"):
            self.assertEqual(ca.filter_pages(grok), grok)

    def _popen_into(self, b, launched):
        def fake_popen(args, **_kw):
            launched.append(args)
            pdir = [a for a in args if a.startswith("--profile-directory=")][0].split("=", 1)[1]
            ctx = {"Default": TOM_CTX, "Profile 1": OCT_CTX}[pdir]
            b.add("chrome://new-tab-page/", OCT_CTX)  # 别的 profile 里同时冒出来的标签不能被当成这次开的
            b.add(args[-1], ctx)
        return mock.patch.object(ca.subprocess, "Popen", fake_popen)

    def test_tom_new_page_opens_in_tom_profile(self):
        b = _live_browser()
        launched = []
        with self._popen_into(b, launched), mock.patch.object(ca, "OPEN_WAIT_S", 2.0):
            page = ca.new_page(b, "https://grok.com/imagine")
        self.assertEqual(page.ctx_id, TOM_CTX)
        self.assertIn("--profile-directory=Default", launched[0])
        self.assertEqual(b.created, [])  # Tom 是默认 profile：不走 Target.createTarget（会报找不到 context）

    def test_oct_new_page_uses_known_context(self):
        b = _live_browser()
        with ca.use("oct"):
            page = ca.new_page(b, "https://suno.com/create")
        self.assertEqual(page.ctx_id, OCT_CTX)
        self.assertEqual(b.created, [("https://suno.com/create", OCT_CTX)])

    def test_site_page_keeps_other_account_tab(self):
        from utility import grok_cdp

        b = _live_browser()
        with self._popen_into(b, []), mock.patch.object(ca, "OPEN_WAIT_S", 2.0):
            page = grok_cdp.site_page(b.ctx, "grok.com", "https://grok.com/imagine")
        self.assertEqual(page.ctx_id, TOM_CTX)
        self.assertTrue(any(p.ctx_id == OCT_CTX and "grok.com" in p.url for p in b.ctx.pages))  # 没被当重复关掉
        b.add("https://grok.com/", TOM_CTX)  # Tom 自己有两个 grok 标签时才关多余的那个
        again = grok_cdp.site_page(b.ctx, "grok.com", "https://grok.com/imagine")
        self.assertIs(again, page)
        self.assertEqual(len([p for p in b.ctx.pages if "grok.com" in p.url]), 2)

    def test_unknown_contexts_fall_back_to_old_rule(self):
        b = FakeBrowser()
        g = b.add("https://grok.com/", "A")
        self.assertEqual(ca.filter_pages([g]), [g])
        with ca.use("oct"):
            self.assertEqual(ca.filter_pages([g]), [])

    def test_wait_page_pumps_playwright_events(self):
        b = _live_browser()
        pumped = []

        def wait_for_timeout(ms):  # 同步 Playwright：只有调 API 时新标签才进 ctx.pages
            pumped.append(ms)
            if len(pumped) == 2:
                b.add("https://grok.com/imagine", TOM_CTX)

        b.ctx.pages[0].wait_for_timeout = wait_for_timeout
        with mock.patch.object(ca.time, "sleep", side_effect=AssertionError("不能只 sleep")):
            got = ca._wait_page(b, lambda p: "imagine" in p.url, 5.0)
        self.assertEqual(got.url, "https://grok.com/imagine")
        self.assertEqual(pumped, [500.0, 500.0])

    def test_use_is_per_thread(self):
        seen = {}
        started, release = threading.Event(), threading.Event()

        def suno_thread():
            with ca.use("oct"):
                started.set()
                release.wait(5)
                seen["suno"] = ca.active()

        t = threading.Thread(target=suno_thread)
        t.start()
        started.wait(5)
        seen["grok"] = ca.active()  # Suno 线程切到 ocreativeteen，不影响这里
        release.set()
        t.join(5)
        self.assertEqual(seen, {"grok": ca.TOM, "suno": ca.OCT})
        self.assertEqual(ca.active(), ca.TOM)


class SunoPickTest(unittest.TestCase):
    def test_pick_suno_page(self):
        from utility import suno_cdp as sc

        P = type("P", (), {})
        a, b2, c = P(), P(), P()
        a.url, a.cid = "https://suno.com/song/x", "OCT"
        b2.url, b2.cid = "https://suno.com/create", "TOM"
        c.url, c.cid = "https://suno.com/create", "OCT"
        ctx_of = lambda p: p.cid
        self.assertIs(sc.pick_suno_page([a, b2, c], ctx_of, "OCT", "TOM"), c)
        self.assertIsNone(sc.pick_suno_page([b2], ctx_of, "OCT", "TOM"))  # Tom 那边的 suno 不用
        self.assertIs(sc.pick_suno_page([b2, a], ctx_of, "", "TOM"), a)  # 认不出 oct：不在 Tom context 的
        self.assertIs(sc.pick_suno_page([b2], ctx_of, "", ""), b2)  # 都认不出：和以前一样


class WiringTest(unittest.TestCase):
    def test_sources(self):
        with open(os.path.join(ROOT, "utility", "suno_cdp.py"), encoding="utf-8") as fh:
            s = fh.read()
        self.assertIn("chrome_account.learn_contexts(browser)", s)
        self.assertIn("close_duplicates=False", s)
        with open(os.path.join(ROOT, "utility", "chrome_account.py"), encoding="utf-8-sig") as fh:
            c = fh.read()
        self.assertNotIn('_state["active"]', c)
        self.assertIn("threading.local()", c)


if __name__ == "__main__":
    unittest.main()
