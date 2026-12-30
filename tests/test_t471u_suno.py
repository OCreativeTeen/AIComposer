# -*- coding: utf-8 -*-
"""t471u: Suno 自动生成（utility/suno_cdp.py）用假的 CDP 页面测；llm_api / 音效窗口 / 存档的接线。不连 Chrome / Suno。"""
import ast
import contextlib
import os
import re
import sys
import tempfile
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from utility import sfx_music as sm  # noqa: E402
from utility import suno_cdp as sc  # noqa: E402

A = "a8071dd9-ae2e-4bf2-b6e1-5eb9c783887a"
B = "3cb36fbd-1841-4018-959e-e57b605ac177"
N1 = "11111111-2222-3333-4444-555555555555"
N2 = "66666666-7777-8888-9999-000000000000"
MP3 = b"ID3" + b"x" * 20000


def _w(path, data):
    with open(path, "wb") as fh:
        fh.write(data)


TITLES = {N1: "Clip 1", N2: "Clip 2", A: "Old A", B: "Old B"}  # t480u: 下载的文件名 = 那一行的标题


def _clip(cid, status="complete", title=""):
    return {"id": cid, "status": status, "title": title or TITLES.get(cid, cid[:8]), "duration": "0:25", "text": ""}


class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


class FakeLocator:
    def __init__(self, page, sel):
        self.page, self.sel = page, sel

    def count(self):
        return 1 if self._exists() else 0

    def _exists(self):
        if self.sel.startswith("textarea"):
            return self.sel in self.page.prompt_selectors
        if self.sel.startswith("button[aria-label"):
            return self.sel in self.page.create_selectors
        return True

    def nth(self, _i):
        return self

    @property
    def first(self):
        return self

    @property
    def last(self):
        return self

    def is_visible(self):
        return self._exists()

    def is_enabled(self):
        return True

    def fill(self, text):
        self.page.prompt = text
        self.page.log.append(("fill", len(text)))

    def click(self, timeout=None):
        self.page.log.append(("click", self.sel))
        if "Create" in self.sel:
            self.page.created = True
        if "More options" in self.sel:
            self.page.menu_open = True
            m = re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", self.sel)
            self.page.menu_clip = m.group(0) if m else ""

    def hover(self, timeout=None):
        pass

    def scroll_into_view_if_needed(self, timeout=None):
        pass

    def locator(self, sel):
        return FakeLocator(self.page, self.sel + " " + sel)

    def get_by_role(self, role, name="", exact=False):
        return FakeRole(self.page, role, name, in_dialog=self.sel == sc.DIALOG_SEL)


class FakeRole:
    """page.get_by_role("menuitem", name="Download") / dialog.get_by_role("button", name="MP3")。"""

    def __init__(self, page, role, name, in_dialog=False):
        self.page, self.role, self.name, self.in_dialog = page, role, name, in_dialog

    @property
    def first(self):
        return self

    def count(self):
        if self.role == "menuitem":
            return 1 if self.page.menu_open and self.name == "Download" else 0
        return 1

    def click(self, timeout=None):
        self.page.log.append((self.role, self.name))
        self.page.press(self.role, self.name)


class FakeDownload:
    def __init__(self, data, name="Market to Banquet.mp3"):
        self.data, self.suggested_filename = data, name

    def save_as(self, path):
        with open(path, "wb") as fh:
            fh.write(self.data)


class FakeKeyboard:
    def __init__(self, page):
        self.page = page

    def press(self, key):
        self.page.log.append(("key", key))
        self.page.menu_open = False
        self.page.dialog_open = False


class FakePage:
    """按 JS 常量分派的假 Suno 页面。Download 弹窗：格式按钮是开关（Suno 记得上次选的），全不选时主按钮是灰的。"""

    def __init__(self, before, after_seq, *, tabs=None, dl_mode="playwright", dl_dir="", formats=None):
        self.before, self.after_seq = before, list(after_seq)
        self.tabs = tabs or {"Songs": True, "Simple": False, "Sounds": False}
        self.prompt = "old text"
        self.prompt_selectors = {'textarea[aria-label="Song Description"]'}
        self.create_selectors = {'button[aria-label="Create song"]'}
        self.created = False
        self.menu_open = False
        self.dialog_open = False
        self.formats0 = dict(formats or {"M4A": False, "MP3": True, "WAV": False, "MP4 video asset": False})
        self.formats = dict(self.formats0)
        self.dl_mode, self.dl_dir = dl_mode, dl_dir
        self.log, self.clicked_text = [], []
        self.keyboard = FakeKeyboard(self)
        self.url = "https://suno.com/create?wid=default"
        self._pending = None
        self.downloads = 0
        self.menu_clip = ""
        self.titles = {}

    def _title(self):
        return self.titles.get(self.menu_clip) or TITLES.get(self.menu_clip) or f"Clip {self.downloads}"

    def locator(self, sel):
        return FakeLocator(self, sel)

    def get_by_role(self, role, name="", exact=False):
        return FakeRole(self, role, name)

    def press(self, role, name):
        if role == "menuitem":
            if not self.menu_open:
                raise TimeoutError("menu closed")
            self.menu_open = False
            self.dialog_open = True
            return
        if not self.dialog_open:
            raise TimeoutError("no dialog")
        if name in self.formats:
            self.formats[name] = not self.formats[name]
            return
        if name in ("Unlock & Download", "Download"):
            if not any(self.formats.values()):
                raise TimeoutError("button disabled")
            self.dialog_open = False
            self.downloads += 1
            self.formats0 = dict(self.formats)  # Suno 记得这次的选择
            if self.dl_mode == "folder":
                with open(os.path.join(self.dl_dir, f"{self._title().lower()}.mp3"), "wb") as fh:
                    fh.write(MP3)
            elif self.dl_mode == "playwright":
                self._pending = f"{self._title()}.mp3"
            return
        raise TimeoutError(name)

    def evaluate(self, js, arg=None):
        if js is sc.CLIPS_JS:
            if not self.created:
                cur = self.before
            else:
                cur = self.after_seq[0] if len(self.after_seq) == 1 else self.after_seq.pop(0)
            self.titles.update({c["id"]: c.get("title") for c in cur})
            return [dict(c) for c in cur]
        if js is sc.SCROLL_TOP_JS:
            return 0
        if js is sc.TAB_STATE_JS:
            for lab in arg:
                if lab in self.tabs:
                    return {"found": True, "selected": self.tabs[lab]}
            return {"found": False, "selected": False}
        if js is sc.CLICK_BY_TEXT_JS:
            labels = arg["labels"]
            self.clicked_text.append((tuple(labels), tuple(arg.get("roles") or ())))
            for lab in labels:
                if lab in self.tabs:
                    self.tabs[lab] = True
                    if lab == "Sounds":
                        self.tabs["Songs"] = False
                    return lab
            return ""
        if js is sc.DL_DIALOG_JS:
            if not self.dialog_open:
                return {"open": False, "title": "", "formats": [], "confirm": []}
            return {"open": True, "title": f"Download '{self._title()}'",
                    "formats": [{"text": k, "selected": v, "disabled": False} for k, v in self.formats.items()],
                    "confirm": [{"text": "Unlock & Download", "disabled": not any(self.formats.values())}]}
        if js is sc.DIALOG_CLICK_JS:
            self.press("button", arg)
            return arg
        if js is sc.GET_PROMPT_JS:
            return self.prompt
        if js is sc.SET_PROMPT_JS:
            self.prompt = arg["text"]
            return len(self.prompt)
        if js is sc.OPEN_MENUS_JS:
            return 1 if (self.menu_open or self.dialog_open) else 0
        raise AssertionError("unexpected js")

    @contextlib.contextmanager
    def expect_download(self, timeout=None):
        holder = type("I", (), {})()
        try:
            yield holder
        finally:
            self.dialog_open = self.dialog_open and False
        if self._pending is None:
            raise TimeoutError("no download")
        holder.value = FakeDownload(MP3, self._pending)
        self._pending = None


class PureTest(unittest.TestCase):
    def test_new_clips_and_state(self):
        clips = [_clip(N1, "streaming"), _clip(N2, "submitted"), _clip(A), _clip(B)]
        fresh = sc.new_clips([A, B.upper()], clips)
        self.assertEqual([c["id"] for c in fresh], [N1, N2])
        self.assertEqual(sc.clips_state(fresh, 2), "waiting")
        self.assertEqual(sc.clips_state([_clip(N1), _clip(N2)], 2), "done")
        self.assertEqual(sc.clips_state([_clip(N1), _clip(N2, "error")], 2), "failed")
        self.assertEqual(sc.clips_state([_clip(N1)], 2), "waiting")

    def test_misc(self):
        self.assertEqual(sc.normalize_mode("Sounds"), "sounds")
        self.assertEqual(sc.normalize_mode(""), "songs")
        self.assertEqual(sc.clip_id_from(f"https://suno.com/song/{A}?x=1"), A)
        self.assertEqual(sc.clip_id_from(f"D:/m/suno_{B}.mp3"), B)
        self.assertEqual(sc.PROMPT_LIMITS, {"songs": 3000, "sounds": 500})
        with tempfile.TemporaryDirectory() as d:
            p1 = sc.unique_path(d, A)
            _w(p1, b"")
            self.assertTrue(sc.unique_path(d, A).endswith(f"suno_{A}_2.mp3"))

    def test_new_audio_files(self):
        with tempfile.TemporaryDirectory() as d:
            _w(os.path.join(d, "old.mp3"), MP3)
            before = sc.snapshot_dir(d)
            _w(os.path.join(d, "new.mp3"), MP3)
            _w(os.path.join(d, "tiny.mp3"), b"x")
            _w(os.path.join(d, "part.mp3.crdownload"), MP3)
            hits = sc.new_audio_files(before, d)
            self.assertEqual([os.path.basename(h) for h in hits], ["new.mp3"])


class GenerateTest(unittest.TestCase):
    def _run(self, page, mode="songs", prompt="Please generate a 10-second instrumental clip.", **kw):
        clock = Clock()
        with tempfile.TemporaryDirectory() as dl:
            if page.dl_mode == "folder":
                page.dl_dir = dl
            paths = sc.generate_on_page(page, prompt, dl, mode=mode, sleep=clock.sleep, now=clock.now, **kw)
            sizes = [os.path.getsize(p) for p in paths]
            names = [os.path.basename(p) for p in paths]
            self.assertTrue(all(os.path.dirname(p) == dl for p in paths))  # 都在「下载」文件夹
        return names, sizes, clock

    def _seq(self):
        return [[_clip(N1, "submitted"), _clip(N2, "submitted"), _clip(A), _clip(B)],
                [_clip(N1, "streaming"), _clip(N2, "streaming"), _clip(A), _clip(B)],
                [_clip(N1), _clip(N2), _clip(A), _clip(B)]]

    def test_songs_happy_path(self):
        page = FakePage([_clip(A), _clip(B)], self._seq())
        names, sizes, _c = self._run(page)
        self.assertEqual(names, ["Clip 1.mp3", "Clip 2.mp3"])  # Suno 给的名字
        self.assertTrue(all(s >= sc.MIN_AUDIO_BYTES for s in sizes))
        self.assertTrue(page.tabs["Simple"])  # Songs 已选中，Simple 被点上
        self.assertEqual(page.prompt, "Please generate a 10-second instrumental clip.")
        self.assertIn(("click", 'button[aria-label="Create song"]'), page.log)
        menus = [c for c in page.log if c[0] == "click" and "More options" in c[1]]
        self.assertEqual(len(menus), 2)
        # MP3 本来就选中：不能再点它（t471u 卡住的原因），直接点 Unlock & Download
        self.assertNotIn(("button", "MP3"), page.log)
        self.assertEqual(page.log.count(("button", "Unlock & Download")), 2)
        self.assertEqual(page.log.count(("menuitem", "Download")), 2)
        self.assertEqual(page.formats, {"M4A": False, "MP3": True, "WAV": False, "MP4 video asset": False})

    def test_dialog_selects_only_mp3(self):
        page = FakePage([_clip(A)], [[_clip(N1), _clip(N2), _clip(A)]],
                        formats={"M4A": True, "MP3": False, "WAV": True, "MP4 video asset": False})
        names, _s, _c = self._run(page)
        self.assertEqual(len(names), 2)
        self.assertEqual(page.formats, {"M4A": False, "MP3": True, "WAV": False, "MP4 video asset": False})
        self.assertEqual(page.log.count(("button", "MP3")), 1)  # 第二次已经记住 MP3，不再点

    def test_name_collision_in_downloads(self):
        clock = Clock()
        page = FakePage([_clip(A)], [[_clip(N1), _clip(A)]])
        with tempfile.TemporaryDirectory() as dl:
            _w(os.path.join(dl, "Clip 1.mp3"), b"old")
            paths = sc.generate_on_page(page, "P", dl, want=1, sleep=clock.sleep, now=clock.now)
            self.assertEqual(os.path.basename(paths[0]), "Clip 1 (1).mp3")
            with open(os.path.join(dl, "Clip 1.mp3"), "rb") as fh:
                self.assertEqual(fh.read(), b"old")  # 不覆盖

    def test_sounds_mode_and_limit(self):
        page = FakePage([_clip(A)], [[_clip(N1), _clip(N2), _clip(A)]],
                        tabs={"Songs": True, "Simple": True, "Sounds": False})
        self._run(page, mode="sounds", prompt="x" * 800)
        self.assertTrue(page.tabs["Sounds"])
        self.assertEqual(len(page.prompt), 500)

    def test_downloads_folder_fallback(self):
        page = FakePage([_clip(A)], [[_clip(N1), _clip(N2), _clip(A)]], dl_mode="folder")
        names, sizes, _c = self._run(page)
        self.assertEqual(sorted(names), ["clip 1.mp3", "clip 2.mp3"])

    def test_empty_save_is_dropped_and_folder_file_is_used(self):
        page = FakePage([_clip(A)], [[_clip(N1), _clip(A)]])
        clock = Clock()
        orig = page.expect_download

        def empty_download(timeout=None):
            cm = orig(timeout)

            class W:
                def __enter__(s):
                    s.h = cm.__enter__()
                    return s.h

                def __exit__(s, *a):
                    r = cm.__exit__(*a)
                    name = s.h.value.suggested_filename
                    s.h.value = FakeDownload(b"tiny", name)
                    return r
            return W()

        page.expect_download = empty_download
        with tempfile.TemporaryDirectory() as dl:
            page.dl_dir = dl
            real = os.path.join(dl, "Clip 1.mp3")

            def drop_real_after_click():
                if page.downloads and not os.path.isfile(real):
                    _w(real, MP3)

            orig_sleep = clock.sleep

            def sleep(s):
                drop_real_after_click()
                orig_sleep(s)

            path = sc.download_clip(page, _clip(N1), dl, sleep=sleep, now=clock.now)
            self.assertEqual(os.path.basename(path), "Clip 1.mp3")
            self.assertGreaterEqual(os.path.getsize(path), sc.MIN_AUDIO_BYTES)
            self.assertFalse(os.path.isfile(os.path.join(dl, "Clip 1.mp3")) and os.path.getsize(path) < sc.MIN_AUDIO_BYTES)

    def test_chrome_cdp_download_waits_for_downloads_folder(self):
        page = FakePage([_clip(A)], [[_clip(N1), _clip(A)]], dl_mode="folder")
        calls = []

        class Session:
            def send(self, method, params=None):
                calls.append((method, dict(params or {})))
                if method == "Target.getTargetInfo":
                    return {"targetInfo": {"browserContextId": "CTX1"}}
                return {}

            def detach(self):
                calls.append(("detach", {}))

        class Browser:
            def new_browser_cdp_session(self):
                return Session()

        class Context:
            browser = Browser()

            def new_cdp_session(self, page):
                return Session()

        page.context = Context()
        clock = Clock()
        with tempfile.TemporaryDirectory() as dl:
            page.dl_dir = dl
            path = sc.download_clip(page, _clip(N1), dl, sleep=clock.sleep, now=clock.now)
            self.assertEqual(os.path.basename(path), "clip 1.mp3")
            self.assertGreaterEqual(os.path.getsize(path), sc.MIN_AUDIO_BYTES)
        behaviors = [p.get("behavior") for m, p in calls if m == "Browser.setDownloadBehavior"]
        self.assertEqual(behaviors[0], "allow")
        self.assertEqual(behaviors[-1], "default")
        self.assertTrue(any(m == "Browser.setDownloadBehavior" and p.get("browserContextId") == "CTX1" for m, p in calls))

    def test_nothing_downloaded_raises(self):
        page = FakePage([_clip(A)], [[_clip(N1), _clip(N2), _clip(A)]], dl_mode="none")
        with self.assertRaises(RuntimeError) as cm:
            self._run(page)
        self.assertIn("没有下载下来", str(cm.exception))
        self.assertIn("Unlock & Download", str(cm.exception))  # 报出点过什么

    def test_download_only_takes_latest_done(self):
        page = FakePage([_clip(N1), _clip(N2, "streaming"), _clip(A), _clip(B)], [])
        names, _s, clock = self._run(page, prompt="", download_only=True)
        self.assertEqual(names, ["Clip 1.mp3"])  # t480u: N2 一直没完成 → 等到超时，只下 N1，不往下拿旧的 A
        self.assertGreaterEqual(clock.t, sc.LATEST_WAIT_S)
        self.assertFalse(page.created)  # 不点 Create
        self.assertFalse(any(c[0] == "fill" for c in page.log))
        rows = [c[1] for c in page.log if c[0] == "click" and "More options" in c[1]]
        self.assertEqual(len(rows), 1)
        self.assertIn(N1, rows[0])
        empty = FakePage([_clip(N1, "streaming")], [])
        with self.assertRaises(RuntimeError):
            self._run(empty, prompt="", download_only=True)

    def test_failed_clip(self):
        page = FakePage([_clip(A)], [[_clip(N1, "error"), _clip(N2, "streaming"), _clip(A)]])
        with self.assertRaises(RuntimeError) as cm:
            self._run(page)
        self.assertIn("生成失败", str(cm.exception))

    def test_no_new_clip_times_out(self):
        page = FakePage([_clip(A)], [[_clip(A)]])
        with self.assertRaises(RuntimeError) as cm:
            self._run(page)
        self.assertIn("没有出现新的 clip", str(cm.exception))

    def test_partial_after_timeout(self):
        page = FakePage([_clip(A)], [[_clip(N1), _clip(N2, "streaming"), _clip(A)]])
        names, _s, clock = self._run(page, timeout_s=30)
        self.assertEqual(names, ["Clip 1.mp3"])
        self.assertGreater(clock.t, 30)

    def test_create_by_text_fallback(self):
        page = FakePage([_clip(A)], [[_clip(N1), _clip(N2), _clip(A)]])
        page.create_selectors = set()
        orig = page.evaluate

        def ev(js, arg=None):
            if js is sc.CLICK_BY_TEXT_JS and "Create" in arg["labels"]:
                page.created = True
                return "Create"
            return orig(js, arg)

        page.evaluate = ev
        names, *_ = self._run(page)
        self.assertEqual(len(names), 2)

    def test_prompt_by_script_fallback(self):
        page = FakePage([_clip(A)], [[_clip(N1), _clip(N2), _clip(A)]])
        page.prompt_selectors = {"textarea"}
        self._run(page)
        self.assertEqual(page.prompt, "Please generate a 10-second instrumental clip.")

    def test_never_click_list(self):
        for w in ("Publish", "Move to trash", "Upgrade"):
            self.assertTrue(any(n.lower() in w.lower() for n in sc.NEVER_CLICK), w)
        self.assertNotIn("Audio", sc.MP3_LABELS)

    def test_format_plan_and_helpers(self):
        f = lambda **kw: {"formats": [{"text": k.replace("_", " "), "selected": v} for k, v in kw.items()]}
        self.assertEqual(sc.format_plan(f(M4A=False, MP3=True, WAV=False)), [])
        self.assertEqual(sc.format_plan(f(M4A=False, MP3=False)), ["MP3"])
        self.assertEqual(sc.format_plan(f(M4A=True, MP3=True, WAV=True)), ["M4A", "WAV"])
        self.assertEqual([c["id"] for c in sc.latest_done([_clip(N1, "streaming"), _clip(N2), _clip(A)], 2)], [N2, A])
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(os.path.basename(sc.download_target(d, "a/b:c?.mp3")), "b_c_.mp3")
            self.assertEqual(os.path.basename(sc.download_target(d, "", N1)), f"suno_{N1}.mp3")
        for frag in ("bg-foreground-primary", "Unlock & Download"):
            self.assertIn(frag, sc.DL_DIALOG_JS + " ".join(sc.CONFIRM_LABELS))


def _src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8-sig") as fh:
        return fh.read()


def _func(rel, name, ns):
    src = _src(rel)
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            exec(textwrap.dedent(ast.get_source_segment(src, node)), ns)
            return ns[name]
    raise AssertionError(name)


class WiringTest(unittest.TestCase):
    def test_make_sounds_attaches_like_grok(self):
        src = _src("utility/suno_cdp.py")
        for frag in ("grok_cdp.chrome_lock(status=status)", "grok_cdp.ensure_chrome(status)",
                     'connect_over_cdp(f"http://127.0.0.1:{port}")', "chrome_account.use(SUNO_ACCOUNT)"):
            self.assertIn(frag, src)

    def test_llm_api_suno_kind(self):
        src = _src("utility/llm_api.py")
        self.assertIn('SUNO_CLI_KIND = "suno"', src)
        self.assertIn("FILE_CLI_KINDS = (\"video\",) + STUDIO_CLI_KINDS + (SUNO_CLI_KIND,)", src)
        a = src.index("elif cli_kind == SUNO_CLI_KIND:")
        b = src.index('elif cli_kind == "video":', a)
        branch = src[a:b]
        for frag in ("suno_cdp.make_sounds(", "suno_prompt_text(prompt)", "_finish_with_files(suno_paths)",
                     'extra_params.get("suno_mode")', "suno_cdp.downloads_dir()", "download_only=suno_only",
                     'extra_params.get("suno_download_only")'):
            self.assertIn(frag, branch)
        fn = _func("utility/llm_api.py", "suno_prompt_text", {})
        self.assertEqual(fn("Please generate X \n\n ----- user-promt ----\n\n"), "Please generate X")
        self.assertEqual(fn("P \n\n ----- user-promt ----\n\nU"), "P\n\nU")

    def test_dialog_and_mixin(self):
        d = _src("gui/sfx_music_dialog.py")
        for frag in ('text="生成 (Suno)"', "suno_generate(p, mode, _status)", "sm.attach_audios(",
                     "threading.Thread(target=work", "sm.SUNO_LIMITS[_mode()]", "mode=_mode()",
                     'text="下载最新 2 个"', "download_only=True", "_media_dir()"):
            self.assertIn(frag, d)
        self.assertNotIn('text="导入音频…"', d)  # t472u: 去掉了
        self.assertNotIn("filedialog", d)
        m = _src("gui/workflow/wf_clip_audio.py")
        for frag in ("suno_generate=self._sfx_suno_generate", "media_dir=lambda: config.get_media_path(self.workflow.pid)",
                     "_show_model_dialog_from_thread(", "cli_kind=llm_api.SUNO_CLI_KIND",
                     'extra = {"suno_mode": mode}', 'extra["suno_download_only"] = True'):
            self.assertIn(frag, m)

    def test_edit_clip_lists_sound_effects_first(self):
        import types

        src = _src("gui/workflow/wf_media_import.py")
        self.assertIn("audio_sources=self._audio_source_specs()", src)  # 「编辑片段」用的音频来源
        with tempfile.TemporaryDirectory() as media:
            for n in (1, 2):
                _w(os.path.join(media, f"soundeffect_12_{n}.mp3"), MP3)
            _w(os.path.join(media, "soundeffect_3_1.mp3"), MP3)
            scene = {"id": 12, sm.SFX_AUDIO_KEY: os.path.join(media, "soundeffect_12_2.mp3")}
            fake_config = types.SimpleNamespace(get_media_path=lambda pid: media)
            ns = {"config": fake_config}
            sfx_src = _func("gui/workflow/wf_media_import.py", "_sound_effect_audio_source", ns)
            specs_fn = _func("gui/workflow/wf_media_import.py", "_audio_source_specs", ns)
            wf = types.SimpleNamespace(pid="p1", get_scene_by_index=lambda i: scene)
            obj = types.SimpleNamespace(workflow=wf, current_scene_index=0,
                                        _project_audio_source=lambda: ("P", []),
                                        _download_audio_source=lambda: ("D", ["x.mp3"]),
                                        _channel_audio_source=lambda: ("C", []))
            obj._sound_effect_audio_source = lambda: sfx_src(obj)
            specs = specs_fn(obj)
            self.assertEqual(specs[0], {"key": "sfx", "label": "音效", "folder": media,
                                        "choices": ["soundeffect_12_2.mp3", "soundeffect_12_1.mp3"]})
            self.assertEqual([s["key"] for s in specs], ["sfx", "project", "download", "channel"])
            scene["id"] = 99  # 没有音效的场：和原来一样
            self.assertEqual([s["key"] for s in specs_fn(obj)], ["project", "download", "channel"])


class PromptAndStoreTest(unittest.TestCase):
    def setUp(self):
        self.plan = {"total": 10.6, "segments": [{"index": 0, "id": 1, "start": 0.0, "end": 6.6, "seconds": 6.6,
                                                  "full": True}, {"index": 1, "id": 2, "start": 6.6, "end": 10.6,
                                                                  "seconds": 4.0, "full": False}]}
        self.a = sm.normalize_analysis({"mood": "joyful", "sfx": ["crowd cheering", "firecrackers", "gongs",
                                                                  "paper rustle", "footsteps", "teacups", "wind"],
                                        "ambience": "busy Ming-dynasty street outside the examination hall"},
                                       self.plan)

    def test_first_sentence_and_limits(self):
        songs = sm.build_suno_prompt(self.a, self.plan, "中国", "明朝", region_en="China", era_en="the Ming dynasty")
        self.assertTrue(songs.startswith("Please generate a 10.6-second instrumental clip"))
        self.assertLessEqual(len(songs), sm.SUNO_PROMPT_MAX)
        sounds = sm.build_suno_prompt(self.a, self.plan, "中国", "明朝", region_en="China", mode="sounds")
        self.assertTrue(sounds.startswith("Please generate a 10.6-second sound effect: crowd cheering"))
        self.assertLessEqual(len(sounds), 500)
        self.assertIn("No vocals", sounds)
        tiny = sm.build_suno_sounds_prompt(self.a, self.plan, "中国", "明朝", limit=150)
        self.assertLessEqual(len(tiny), 150)

    def test_sound_effect_names(self):
        self.assertEqual(sm.sound_effect_name({"id": 7}, 1), "soundeffect_7_1.mp3")
        self.assertEqual(sm.sound_effect_name("a b/c", 3, "MP3"), "soundeffect_a_b_c_3.mp3")
        with tempfile.TemporaryDirectory() as d:
            _w(os.path.join(d, "soundeffect_7_1.mp3"), MP3)
            _w(os.path.join(d, "soundeffect_7_4.wav"), MP3)
            _w(os.path.join(d, "soundeffect_70_9.mp3"), MP3)
            got = [os.path.basename(p) for p in sm.next_sound_effect_paths(d, {"id": 7}, 2)]
            self.assertEqual(got, ["soundeffect_7_5.mp3", "soundeffect_7_6.mp3"])
            self.assertEqual(sm.scene_sound_effects(d, {"id": 7}), ["soundeffect_7_1.mp3", "soundeffect_7_4.wav"])

    def test_attach_audios_copies_and_renames(self):
        scene = {"id": 7}
        with tempfile.TemporaryDirectory() as dl, tempfile.TemporaryDirectory() as media:
            srcs = []
            for name in ("Market to Banquet.mp3", "Jiangnan Market Banquet.mp3"):
                p = os.path.join(dl, name)
                _w(p, MP3)
                srcs.append(p)
            out = sm.attach_audios(scene, srcs, {"prompt": "P"}, media, seconds_of=lambda p: 17.0, mode="songs")
            self.assertEqual([os.path.basename(p) for p in out], ["soundeffect_7_1.mp3", "soundeffect_7_2.mp3"])
            self.assertTrue(all(os.path.dirname(p) == media for p in out))
            self.assertTrue(all(os.path.exists(p) for p in srcs))  # 拷贝，「下载」里的原文件还在
            self.assertEqual(scene[sm.SFX_AUDIO_KEY], out[0])  # 第一个是默认
            rec = scene[sm.SFX_META_KEY]
            self.assertEqual([i["source"] for i in rec["audios"]], ["Market to Banquet.mp3", "Jiangnan Market Banquet.mp3"])
            self.assertEqual((rec["audio"], rec["audio_seconds"], rec["suno_mode"], rec["prompt"]),
                             (out[0], 17.0, "songs", "P"))
            # 再来一次：序号接着排，不覆盖；新的排在前面并成为默认
            out2 = sm.attach_audios(scene, srcs[:1], None, media)
            self.assertEqual(os.path.basename(out2[0]), "soundeffect_7_3.mp3")
            self.assertEqual(scene[sm.SFX_AUDIO_KEY], out2[0])
            self.assertEqual([i["path"] for i in scene[sm.SFX_META_KEY]["audios"]], out2 + out)
            self.assertNotIn("audio_seconds", scene[sm.SFX_META_KEY])
            self.assertTrue(sm.set_default_audio(scene, out[1]))
            self.assertEqual(scene[sm.SFX_AUDIO_KEY], out[1])
            self.assertFalse(sm.set_default_audio(scene, "/nope.mp3"))
            self.assertEqual(sm.scene_sound_effects(media, scene)[0], "soundeffect_7_2.mp3")
        with self.assertRaises(FileNotFoundError):
            sm.attach_audios({}, ["/no/such.mp3"], {}, "/tmp")


if __name__ == "__main__":
    unittest.main()
