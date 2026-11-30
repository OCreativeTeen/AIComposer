# -*- coding: utf-8 -*-
"""t486u (MWCA-11): 「CLI自动 失败：没等到 ocreativeteen@gmail.com 的 Chrome 窗口（25 秒）」——Suno 标签明明开着。
根因：缓存里 ocreativeteen 的 browserContextId 已经不在这次 Chrome 里；新开窗口后还要求「context == 旧 id」，永远对不上。
测：过期 id 被丢掉、从 suno.com 标签认回 ocreativeteen 的 context、开不了就不再等旧 id、「生成」先用已开着的 Suno 标签
（最近活动的那个）。假的 CDP 浏览器（借 test_t473u 的），不连 Chrome。"""
import io
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (ROOT, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import test_t473u_chrome_accounts as T  # noqa: E402
from utility import chrome_account as ca  # noqa: E402
from utility import suno_cdp as sc  # noqa: E402

TOM_CTX = T.TOM_CTX
STALE = "7787F0273366"  # AI-ACER 2026-11-30 缓存里的旧 id
LIVE_OCT = "75C8F260938E"  # Suno 标签实际所在的 context


class LiveCDP(T.FakeCDP):
    """支持 Target.getTargets；Target.createTarget 遇到不在的 context 报错（像真的 Chrome）。"""

    def send(self, method, params=None):
        b = self.browser
        if method == "Target.getTargets":
            if not b.targets_ok:
                raise RuntimeError("no getTargets")
            return {"targetInfos": [{"type": "page", "targetId": p.tid, "browserContextId": p.ctx_id}
                                    for p in b.ctx.pages]}
        if method == "Target.createTarget" and params["browserContextId"] not in {p.ctx_id for p in b.ctx.pages}:
            b.failed.append(params["browserContextId"])
            raise RuntimeError("Failed to find browser context with id " + params["browserContextId"])
        return super().send(method, params)

    def detach(self):
        pass


class LiveBrowser(T.FakeBrowser):
    def __init__(self, targets_ok=True):
        super().__init__()
        self.targets_ok, self.failed = targets_ok, []

    def new_browser_cdp_session(self):
        return LiveCDP(self)


def _acer_now(targets_ok=True):
    """截图里的样子：Tom 的 context 有新标签页等；ocreativeteen 的 context 里只有两个 Create | Suno。"""
    b = LiveBrowser(targets_ok)
    b.add("https://xeno-canto.org/", TOM_CTX)
    b.add("chrome://new-tab-page/", TOM_CTX, T.NTP_TOM)
    s1 = b.add("https://suno.com/create", LIVE_OCT)
    b.add("https://gemini.google.com/app/x", TOM_CTX, T.NTP_TOM)
    s2 = b.add("https://suno.com/create", LIVE_OCT)
    return b, s1, s2


class Base(T.Base):
    def setUp(self):
        super().setUp()
        ca.CONTEXT_CACHE.write_text(json.dumps({"ws://run1": {"Default": TOM_CTX, "Profile 1": STALE}}),
                                    encoding="utf-8")


class StaleContextTest(Base):
    def test_stale_id_dropped_and_oct_learned_from_suno_tab(self):
        b, _s1, _s2 = _acer_now()
        self.assertEqual(ca.learn_contexts(b), {ca.TOM: TOM_CTX, ca.OCT: LIVE_OCT})
        cached = json.loads(ca.CONTEXT_CACHE.read_text(encoding="utf-8"))["ws://run1"]
        self.assertEqual(cached, {"Default": TOM_CTX, "Profile 1": LIVE_OCT})
        for pg in b.ctx.pages:  # 还是只读新标签页 / Google 页面上的邮箱，Suno 页面不去读
            if "suno" in pg.url:
                self.assertEqual(pg.probed, 0)

    def test_suno_in_tom_context_is_not_oct(self):
        b = LiveBrowser()
        b.add("chrome://new-tab-page/", TOM_CTX, T.NTP_TOM)
        b.add("https://suno.com/create", TOM_CTX)
        self.assertEqual(ca.learn_contexts(b, force=True), {ca.TOM: TOM_CTX})

    def test_site_rule_needs_tom_known(self):
        ca.CONTEXT_CACHE.unlink()
        b = LiveBrowser()
        b.add("https://suno.com/create", LIVE_OCT)
        self.assertEqual(ca.learn_contexts(b, force=True), {})  # 认不出 Tom：不猜

    def test_email_beats_site_rule(self):
        b, *_ = _acer_now()
        b.add("chrome://new-tab-page/", "OTHER", T.NTP_OCT)  # 页面上明说 ocreativeteen 在 OTHER
        self.assertEqual(ca.learn_contexts(b, force=True)[ca.OCT], "OTHER")

    def test_new_page_with_stale_id_does_not_wait_for_it(self):
        b = LiveBrowser(targets_ok=False)  # getTargets 读不出来：缓存里的旧 id 留着
        b.add("chrome://new-tab-page/", TOM_CTX, T.NTP_TOM)
        launched = []

        def fake_popen(args, **_kw):
            launched.append(args)
            b.add(args[-1], TOM_CTX)  # 同时在 Tom 那边冒出来的同网站标签不能算
            b.add(args[-1], LIVE_OCT)
        with mock.patch.object(ca.subprocess, "Popen", fake_popen), mock.patch.object(ca, "OPEN_WAIT_S", 2.0), \
                ca.use("oct"):
            page = ca.new_page(b, "https://suno.com/create")
        self.assertEqual(b.failed, [STALE])
        self.assertIn("--profile-directory=Profile 1", launched[0])
        self.assertEqual(page.ctx_id, LIVE_OCT)
        self.assertEqual(ca.context_id(b, ca.OCT), LIVE_OCT)  # 记住新的


class ExistingTabTest(Base):
    def _ranks(self, order):
        return mock.patch.object(ca, "recent_rank", lambda port=0: {p.tid: i for i, p in enumerate(order)})

    def test_generate_reuses_most_recent_oct_suno_tab(self):
        b, s1, s2 = _acer_now()
        for pg in (s1, s2):
            pg.goto = mock.Mock(side_effect=AssertionError("不该重新打开"))
            pg.wait_for_load_state = mock.Mock()
        with self._ranks([s2, s1]), \
                mock.patch.object(ca, "new_page", side_effect=AssertionError("不该新开窗口")):
            self.assertIs(sc._suno_page(b, None, fresh=True), s2)
        with self._ranks([s1, s2]), mock.patch.object(ca, "new_page", side_effect=AssertionError("不该新开窗口")):
            self.assertIs(sc._suno_page(b, None, fresh=True), s1)
        self.assertNotEqual(ca.active(), ca.OCT)

    def test_no_oct_tab_opens_new(self):
        b = LiveBrowser()
        b.add("chrome://new-tab-page/", TOM_CTX, T.NTP_TOM)
        tom_suno = b.add("https://suno.com/create", TOM_CTX)
        fresh = T.FakePage(b, "https://suno.com/create", LIVE_OCT)
        fresh.wait_for_load_state = mock.Mock()
        with mock.patch.object(ca, "new_page", lambda br, url, status=None: fresh):
            got = sc._suno_page(b, None, fresh=True)
        self.assertIs(got, fresh)
        self.assertIsNot(got, tom_suno)

    def test_pick_prefers_create_then_recent(self):
        P = type("P", (), {})
        a, b2, c = P(), P(), P()
        a.url, b2.url, c.url = "https://suno.com/song/x", "https://suno.com/create", "https://suno.com/create"
        for p in (a, b2, c):
            p.cid = "OCT"
        rank = {id(a): 0, id(b2): 2, id(c): 1}
        self.assertIs(sc.pick_suno_page([a, b2, c], lambda p: p.cid, "OCT", "TOM", lambda p: rank[id(p)]), c)
        self.assertIs(sc.pick_suno_page([b2, c], lambda p: p.cid, "OCT", "TOM", lambda p: None), c)  # 没名次：最后一个

    def test_recent_rank_reads_json_order(self):
        body = json.dumps([{"type": "iframe", "id": "X"}, {"type": "page", "id": "A"},
                           {"type": "worker", "id": "W"}, {"type": "page", "id": "B"}]).encode()
        with mock.patch("urllib.request.urlopen", lambda url, timeout=3: io.BytesIO(body)):
            self.assertEqual(ca.recent_rank(9222), {"A": 0, "B": 1})
        with mock.patch("urllib.request.urlopen", side_effect=OSError("down")):
            self.assertEqual(ca.recent_rank(9222), {})


if __name__ == "__main__":
    unittest.main()
