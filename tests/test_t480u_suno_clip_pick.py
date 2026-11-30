# -*- coding: utf-8 -*-
"""t480u (MWCA-11): Suno 生成后错下了列表第 3、4 个旧片段（Cold Hall Wind / Empty Hall Whistle），
「下载最新 2 个」也一样。用假的 DOM 复现并测：基线没加载完、同标题、多标签、状态变化、文件名核对。不连 Chrome / Suno。"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tests.test_t471u_suno import MP3, Clock, FakeDownload, FakePage  # noqa: E402
from utility import suno_cdp as sc  # noqa: E402

M1 = "abd437e1-8bc1-427f-82bc-246a337efbcd"  # Moonlit River Nostalgia（新）
M2 = "70c77852-bc2e-4d0f-a077-8c68df78f1b8"  # Moonlit River Nostalgia（新，同标题）
COLD = "210d6756-483f-465c-9873-4a08940b56e2"
EMPTY = "3227a18e-1b9d-4e9d-af75-1813eaf94321"
SIL1 = "e0056327-db97-4b86-966b-04c97b888762"
SIL2 = "0b3b09a7-f939-4ca6-abf4-d9438b563be0"
TITLE = {M1: "Moonlit River Nostalgia", M2: "Moonlit River Nostalgia", COLD: "Cold Hall Wind",
         EMPTY: "Empty Hall Whistle", SIL1: "Silence Before the Strike", SIL2: "Silence Before the Strike"}


def C(cid, status="complete", top=None):
    d = {"id": cid, "status": status, "title": TITLE[cid], "duration": "0:09", "text": ""}
    if top is not None:
        d["top"] = top
    return d


OLD = [C(COLD), C(EMPTY), C(SIL1), C(SIL2)]


class LazyPage(FakePage):
    """新开的标签：右边列表头几次读是空的（还在加载），之后才出来。"""

    def __init__(self, before_seq, after_seq, **kw):
        super().__init__(before_seq[-1], after_seq, **kw)
        self.before_seq = list(before_seq)

    def evaluate(self, js, arg=None):
        if js is sc.CLIPS_JS and not self.created and len(self.before_seq) > 1:
            self.before = self.before_seq.pop(0)
        return super().evaluate(js, arg)


def _run(page, **kw):
    clock = Clock()
    with tempfile.TemporaryDirectory() as dl:
        if page.dl_mode == "folder":
            page.dl_dir = dl
        paths = sc.generate_on_page(page, kw.pop("prompt", "Please generate a 9.8-second clip."), dl,
                                    sleep=clock.sleep, now=clock.now, **kw)
        names = [os.path.basename(p) for p in paths]
    menus = [c[1] for c in page.log if c[0] == "click" and "More options" in c[1]]
    return names, menus, clock


class IncidentTest(unittest.TestCase):
    def test_old_logic_would_take_cold_and_empty(self):
        # 基线是空的（列表没加载），Create 后新行还没插上来：旧逻辑把 Cold / Empty 当新的，而且都 complete → 马上去下载
        fresh = sc.new_clips([], OLD)[:2]
        self.assertEqual([c["id"] for c in fresh], [COLD, EMPTY])
        self.assertEqual(sc.clips_state(fresh, 2), "done")
        self.assertEqual([c["id"] for c in sc.latest_done([C(M1, "streaming"), C(M2, "streaming")] + OLD, 2)],
                         [COLD, EMPTY])  # 只下载时跳过没完成的 → 第 3、4 个

    def test_generate_waits_for_list_then_downloads_the_two_new_by_id(self):
        page = LazyPage([[], [], OLD, OLD], [
            OLD,  # Create 刚点：新行还没出现
            [C(M1, "submitted"), C(M2, "submitted")] + OLD,
            [C(M1, "streaming"), C(M2, "streaming")] + OLD,
            [C(M1), C(M2, "streaming")] + OLD,
            [C(M1), C(M2)] + OLD])
        names, menus, _clock = _run(page)
        self.assertEqual(names, ["Moonlit River Nostalgia.mp3", "Moonlit River Nostalgia (1).mp3"])
        self.assertEqual(len(menus), 2)
        self.assertIn(M1, menus[0])  # 按 clip id 找行（同标题也分得开）
        self.assertIn(M2, menus[1])
        for old in (COLD, EMPTY, SIL1, SIL2):
            self.assertFalse(any(old in m for m in menus))

    def test_baseline_empty_and_new_rows_missed_pending_times_out_not_wrong(self):
        # 列表一直没加载出来当基线，Create 后只看到旧的已完成行：宁可超时报错也不下旧的
        page = LazyPage([[]], [OLD])
        with self.assertRaises(RuntimeError) as cm:
            _run(page, timeout_s=600)
        self.assertIn("没有出现新的 clip", str(cm.exception))
        self.assertEqual(page.downloads, 0)

    def test_new_rows_complete_on_first_sight_but_above_known_rows(self):
        page = LazyPage([OLD], [[C(M1), C(M2)] + OLD])
        names, menus, _c = _run(page)
        self.assertEqual(len(names), 2)
        self.assertIn(M1, menus[0])
        self.assertIn(M2, menus[1])


class TrackerTest(unittest.TestCase):
    def test_rules(self):
        t = sc.NewClipTracker([])
        self.assertEqual(t.update(OLD), [])  # 第一次看到就完成、基线空：旧的
        self.assertEqual([c["id"] for c in t.update([C(M1, "queued")] + OLD)], [M1])
        self.assertEqual([c["id"] for c in t.update([C(M1), C(M2, "streaming")] + OLD)], [M1, M2])
        t2 = sc.NewClipTracker([COLD.upper(), EMPTY])
        self.assertEqual([c["id"] for c in t2.update([C(M1), C(M2)] + OLD)], [M1, M2])  # 在已知最上面一行之上
        t3 = sc.NewClipTracker([COLD])
        self.assertEqual(t3.update([C(COLD), C(SIL1)]), [])  # 已知行下面、已完成：不是新的

    def test_visual_order_sort(self):
        rows = [C(COLD, top=494), C(M2, top=384), C(M1, top=274), C(EMPTY, top=604)]
        self.assertEqual([c["id"] for c in sc.sort_by_top(rows)], [M1, M2, COLD, EMPTY])
        self.assertEqual([c["id"] for c in sc.sort_by_top([C(COLD), C(M1, top=1)])], [COLD, M1])  # 没位置：原顺序

    def test_top_for_download(self):
        done, pending = sc.top_for_download([C(M1, "streaming"), C(M2)] + OLD, 2)
        self.assertEqual(([c["id"] for c in done], [c["id"] for c in pending]), ([M2], [M1]))
        done, pending = sc.top_for_download([C(M1, "error"), C(M2)] + OLD, 2)  # 失败的跳过
        self.assertEqual([c["id"] for c in done], [M2, COLD])


class DownloadOnlyTest(unittest.TestCase):
    def test_waits_for_top_two_to_finish(self):
        class Page(FakePage):
            seq = [[C(M1, "streaming"), C(M2, "streaming")] + OLD] * 3 + [[C(M1), C(M2, "streaming")] + OLD] * 2 \
                + [[C(M1), C(M2)] + OLD]

            def evaluate(self, js, arg=None):
                if js is sc.CLIPS_JS:
                    self.before = self.seq.pop(0) if len(self.seq) > 1 else self.seq[0]
                return super().evaluate(js, arg)

            def reload(self, **kw):
                self.log.append(("reload",))

        page = Page([], [])
        names, menus, _c = _run(page, prompt="", download_only=True)
        self.assertEqual(page.log[0], ("reload",))  # 先刷新
        self.assertEqual(names, ["Moonlit River Nostalgia.mp3", "Moonlit River Nostalgia (1).mp3"])
        self.assertIn(M1, menus[0])
        self.assertIn(M2, menus[1])
        self.assertFalse(page.created)

    def test_visual_top_not_dom_order(self):
        rows = [C(COLD, top=494), C(EMPTY, top=604), C(M1, top=274), C(M2, top=384)]
        page = FakePage(rows, [])
        names, menus, _c = _run(page, prompt="", download_only=True)
        self.assertIn(M1, menus[0])
        self.assertIn(M2, menus[1])


class VerifyTest(unittest.TestCase):
    def test_title_matches(self):
        t = "Moonlit River Nostalgia"
        for ok in ("Moonlit River Nostalgia.mp3", "Moonlit River Nostalgia (1).mp3", "moonlit river nostalgia (2).mp3",
                   f"suno_{M1}.mp3", "Download 'Moonlit River Nostalgia'"):
            self.assertTrue(sc.title_matches(t, ok, M1), ok)
        for bad in ("Empty Hall Whistle (2).mp3", "Cold Hall Wind.mp3", "Download 'Cold Hall Wind'"):
            self.assertFalse(sc.title_matches(t, bad, M1), bad)
        self.assertTrue(sc.title_matches("What? Now: Yes", "What_ Now_ Yes.mp3"))  # Windows 换掉的字符

    def test_wrong_file_is_not_returned(self):
        page = FakePage([C(M1)], [])
        page.titles[M1] = "Moonlit River Nostalgia"
        page._title = lambda: "Empty Hall Whistle"  # 菜单开到了别的行
        clock = Clock()
        with tempfile.TemporaryDirectory() as dl:
            with self.assertRaises(RuntimeError) as cm:
                sc.download_clips(page, [C(M1)], dl, sleep=clock.sleep, now=clock.now)
            self.assertEqual(os.listdir(dl), [])  # 没存、没返回 → 不会挂到场景
        self.assertIn("Empty Hall Whistle", str(cm.exception))
        self.assertNotIn(("button", "Unlock & Download"), page.log)  # 弹窗标题就对不上：不点下载

    def test_wrong_suggested_filename(self):
        page = FakePage([C(M1)], [])
        page.titles[M1] = TITLE[M1]  # 弹窗标题对，Suno 给的文件名不对
        clock = Clock()
        orig = page.expect_download

        def bad_download(timeout=None):
            cm = orig(timeout)

            class W:
                def __enter__(s):
                    s.h = cm.__enter__()
                    return s.h

                def __exit__(s, *a):
                    r = cm.__exit__(*a)
                    s.h.value = FakeDownload(MP3, "Empty Hall Whistle (2).mp3")
                    return r
            return W()

        page.expect_download = bad_download
        with tempfile.TemporaryDirectory() as dl:
            with self.assertRaises(RuntimeError) as cm:
                sc.download_clip(page, C(M1), dl, sleep=clock.sleep, now=clock.now)
            self.assertEqual(os.listdir(dl), [])
        self.assertIn("对不上", str(cm.exception))


class TabsTest(unittest.TestCase):
    def test_newest_create_tab_of_oct(self):
        P = type("P", (), {})
        pages = []
        for url, cid in (("https://suno.com/create?wid=default", "OCT"), ("https://suno.com/create", "TOM"),
                         ("https://suno.com/create?wid=default", "OCT"), ("https://suno.com/song/x", "OCT"),
                         ("https://suno.com/create?wid=default", "OCT")):
            p = P()
            p.url, p.cid = url, cid
            pages.append(p)
        self.assertIs(sc.pick_suno_page(pages, lambda p: p.cid, "OCT", "TOM"), pages[4])

    def test_sources(self):
        with open(os.path.join(ROOT, "utility", "suno_cdp.py"), encoding="utf-8") as fh:
            s = fh.read()
        for frag in ("outerHTML", "getBoundingClientRect().top", "wait_list_loaded(page, sleep=sleep, now=now)",
                     "NewClipTracker(before_ids)", "latest_on_page(page, want", "page.reload(",
                     "title_matches(check, suggested, cid)", "page = _suno_page(browser, status, fresh=not download_only)"):
            self.assertIn(frag, s)


if __name__ == "__main__":
    unittest.main()
