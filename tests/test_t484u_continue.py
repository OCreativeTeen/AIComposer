# -*- coding: utf-8 -*-
"""t484u (MWCA-13): LLM 手动窗口里「重新拷贝提示词」换成「继续」。

自动那一步失败、人已经手动做完后按「继续」：
- 文件类（Suno mp3 / 视频 mp4 / NotebookLM 产物）：到「下载」等文件夹找窗口打开之后新下的完整文件，
  需要时拷（不移）到 file_dest_dir，当作 CLI自动 的 FileResult 交回；Suno 要最新 2 个；
- 图片类：剪贴板里的图贴进「返回的图」再按确定（交回 PIL 图）；
- 文字类：和「确定」一样。
窗口用一个假的 tkinter 跑（不开真窗口、不连 Chrome / Suno / 任何模型）。"""
import importlib.util
import os
import shutil
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

LLM_PATH = os.path.join(ROOT, "utility", "llm_api.py")


def _src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


# ---------------- 假的 tkinter ----------------

class _TclError(Exception):
    pass


class _Reg:
    def __init__(self):
        self.widgets = []
        self.clip_text = ""
        self.on_wait = None


REG = _Reg()


class _W:
    def __init__(self, master=None, *args, **kw):
        self.master = master
        self.kw = dict(kw)
        self.alive = True
        self.binds = {}
        self.flags = []
        REG.widgets.append(self)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: None

    def config(self, **kw):
        self.kw.update(kw)

    configure = config

    def cget(self, key):
        return self.kw.get(key)

    def bind(self, seq, fn=None, add=None):
        self.binds[seq] = fn

    def state(self, flags=None):
        if flags is not None:
            self.flags.append(list(flags))
        return ()

    def winfo_exists(self):
        return self.alive

    def winfo_screenwidth(self):
        return 1920

    def winfo_screenheight(self):
        return 1080

    def winfo_toplevel(self):
        return self

    def focus_get(self):
        return None

    def destroy(self):
        self.alive = False

    def after(self, _ms, fn=None, *args):
        return "after#1"

    def clipboard_get(self):
        if not REG.clip_text:
            raise _TclError("empty")
        return REG.clip_text

    def clipboard_clear(self):
        REG.clip_text = ""

    def clipboard_append(self, text):
        REG.clip_text += str(text)

    def wait_window(self, *_a):
        if REG.on_wait is not None:
            REG.on_wait(self)


class _Text(_W):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.value = ""

    def insert(self, _index, text):
        self.value += str(text)

    def get(self, *_a):
        return self.value + "\n"

    def delete(self, *_a):
        self.value = ""

    def index(self, what):
        if what in ("sel.first", "sel.last"):
            raise _TclError("no selection")
        return "1.0"


class _Var:
    def __init__(self, master=None, value=None):
        self.value = value
        self.traces = []

    def get(self):
        return self.value

    def set(self, value):
        self.value = value
        for fn in self.traces:
            fn()

    def trace(self, _mode, fn):
        self.traces.append(fn)


class _Mod(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return name.lower()  # tk.END / tk.WORD / tk.BOTH … 常量


def _fake_tk_modules():
    tk = _Mod("tkinter")
    tk.TclError = _TclError
    tk.Toplevel = tk.Tk = tk.Frame = tk.Canvas = _W
    tk.StringVar = tk.BooleanVar = tk.IntVar = tk.DoubleVar = _Var
    tk.SEL_FIRST, tk.SEL_LAST, tk.INSERT, tk.END = "sel.first", "sel.last", "insert", "end"
    tk._default_root = _W()
    ttk = _Mod("tkinter.ttk")
    for name in ("Frame", "LabelFrame", "Label", "Button", "Separator", "Checkbutton", "Radiobutton",
                 "Combobox", "Entry", "Progressbar", "Scrollbar"):
        setattr(ttk, name, _W)
    st = _Mod("tkinter.scrolledtext")
    st.ScrolledText = _Text
    mb = _Mod("tkinter.messagebox")
    fd = _Mod("tkinter.filedialog")
    tk.ttk, tk.scrolledtext, tk.messagebox, tk.filedialog = ttk, st, mb, fd
    return {"tkinter": tk, "tkinter.ttk": ttk, "tkinter.scrolledtext": st,
            "tkinter.messagebox": mb, "tkinter.filedialog": fd}


def _stub_if_missing(mods, name, **attrs):
    if importlib.util.find_spec(name.split(".")[0]) is None:
        m = types.ModuleType(name)
        for k, v in attrs.items():
            setattr(m, k, v)
        mods[name] = m


def _load_llm_api():
    mods = _fake_tk_modules()
    fake_imagetk = types.ModuleType("PIL.ImageTk")
    fake_imagetk.PhotoImage = lambda *a, **k: object()
    mods["PIL.ImageTk"] = fake_imagetk
    _stub_if_missing(mods, "openai", OpenAI=lambda *a, **k: object())
    _stub_if_missing(mods, "httpx", Client=lambda *a, **k: object(), Timeout=lambda *a, **k: None)
    if importlib.util.find_spec("PIL") is None:
        pil = types.ModuleType("PIL")
        img = types.ModuleType("PIL.Image")
        img.Resampling = types.SimpleNamespace(LANCZOS=1)
        pil.Image, pil.ImageTk = img, fake_imagetk
        mods["PIL"], mods["PIL.Image"] = pil, img
    with mock.patch.dict(sys.modules, mods):
        import utility  # noqa: F401

        spec = importlib.util.spec_from_file_location("utility._t484u_llm_api", LLM_PATH)
        mod = importlib.util.module_from_spec(spec)
        mod.__package__ = "utility"
        spec.loader.exec_module(mod)
    mod.ImageTk = fake_imagetk
    return mod


class _FakeImg:
    mode = "RGB"

    def copy(self):
        return self

    def thumbnail(self, *_a, **_k):
        return None

    def convert(self, *_a):
        return self

    def save(self, *_a, **_k):
        return None


def _write(path, size=20_000):
    with open(path, "wb") as fh:
        fh.write(b"\0" * size)
    return path


class _Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.L = _load_llm_api()

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="t484u_")
        self.dl = os.path.join(self.tmp, "Downloads")
        self.dest = os.path.join(self.tmp, "working")
        os.makedirs(self.dl)
        os.makedirs(self.dest)
        REG.__init__()
        p = mock.patch.object(self.L, "browser_downloads_dir", lambda: self.dl)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


# ---------------- 纯函数 ----------------

class HelperTest(_Base):
    def test_kind_per_window(self):
        L = self.L
        self.assertEqual(L.continue_kind(L.SUNO_CLI_KIND, "notebook"), "files")
        self.assertEqual(L.continue_kind("video", "video"), "files")
        for k in L.STUDIO_CLI_KINDS:
            self.assertEqual(L.continue_kind(k, "notebook"), "files")
        self.assertEqual(L.continue_kind(None, "image"), "image")
        self.assertEqual(L.continue_kind(L.TEXT_IMAGE_CLI_KIND, "image"), "image")
        self.assertEqual(L.continue_kind(None, "text"), "text")
        self.assertEqual(L.continue_kind(None, "file"), "text")

    def test_plan_suno_video_studio(self):
        L = self.L
        p = L.continue_plan(L.SUNO_CLI_KIND, self.dest, {"suno_mode": "songs"})
        self.assertEqual(p["dirs"], [self.dl])
        self.assertEqual(p["count"], 2)
        self.assertEqual(p["copy_to"], "")  # 音效窗口 attach_audios 自己拷进 media 改名
        self.assertIn(".mp3", p["exts"])
        v = L.continue_plan("video", self.dest, {})
        self.assertEqual((v["dirs"], v["count"], v["copy_to"]), ([self.dl, self.dest], 1, self.dest))
        self.assertIn(".mp4", v["exts"])
        s = L.continue_plan("slides", self.dest, {"studio_times": 2})
        self.assertEqual((s["count"], s["copy_to"]), (2, self.dest))
        self.assertEqual(s["exts"], (".pdf", ".pptx"))
        o = L.continue_plan("video", self.dest, {"continue_exts": ["MKV"], "continue_count": 3,
                                                 "continue_dirs": [self.tmp], "continue_copy_to": ""})
        self.assertEqual((o["exts"], o["count"], o["dirs"], o["copy_to"]), ((".mkv",), 3, [self.tmp], ""))

    def test_find_skips_partial_old_small_and_wrong_ext(self):
        L = self.L
        times = {}

        def at(name, t, size=20_000):
            path = _write(os.path.join(self.dl, name), size)
            times[path] = t
            return path

        at("old.mp3", 100)
        a = at("a.mp3", 1000)
        b = at("b.mp3", 1001)
        c = at("c.mp3", 1002)
        at("d.mp3.crdownload", 1003)
        at("e.mp3", 1004)
        _write(os.path.join(self.dl, "e.mp3.crdownload"))  # 同名的还在下
        at("f.tmp", 1005)
        at("small.mp3", 1006, size=100)
        at("g.mp4", 1007)
        got = L.find_continue_files([self.dl], (".mp3",), since=500, count=2, time_of=times.get)
        self.assertEqual(got, [b, c])  # 最新 2 个，旧的在前
        got1 = L.find_continue_files([self.dl], (".mp3",), since=500, count=5, time_of=times.get)
        self.assertEqual(got1, [a, b, c])
        self.assertEqual(L.find_continue_files([self.dl], (".mp3",), since=2000, count=2, time_of=times.get), [])
        self.assertEqual(L.find_continue_files([os.path.join(self.tmp, "nope")], (".mp3",), since=0), [])

    def test_copy_not_move(self):
        L = self.L
        src = _write(os.path.join(self.dl, "v.mp4"))
        _write(os.path.join(self.dest, "v.mp4"))
        out = L.copy_continue_files([src], self.dest)
        self.assertEqual(out, [os.path.join(self.dest, "v_1.mp4")])
        self.assertTrue(os.path.isfile(src))  # 原文件还在
        self.assertTrue(os.path.isfile(out[0]))
        self.assertEqual(L.copy_continue_files([src], ""), [src])
        same = _write(os.path.join(self.dest, "w.mp4"))
        self.assertEqual(L.copy_continue_files([same], self.dest), [same])


# ---------------- 窗口（假 tkinter） ----------------

class DialogTest(_Base):
    def _run(self, *, cli_kind=None, file_dest_dir=None, extra=None, before=None, clicks=("继续",)):
        L = self.L
        api = object.__new__(L.LLMApi)
        api.model, api.manual_fallback, api._last_source, api.last_error = None, True, "", ""
        api._image_from_clipboard = lambda: self.clip_img
        seen = {}

        def on_wait(dialog):
            if before:
                before()
            for text in clicks:
                btn = next(w for w in REG.widgets if w.kw.get("text") == text and "command" in w.kw)
                btn.kw["command"]()
                seen.setdefault("status", []).append(self._status())
            seen["alive"] = dialog.alive

        REG.widgets = []  # 每次一个新窗口
        REG.on_wait = on_wait
        model, resp = api._show_model_dialog("SYS", "USER", auto_cli=False, cli_kind=cli_kind,
                                             file_dest_dir=file_dest_dir, extra=extra)
        return model, resp, seen, api

    clip_img = None

    def _status(self):
        hits = [w.kw.get("text") for w in REG.widgets
                if isinstance(w.kw.get("text"), str) and w.kw.get("text", "").startswith("继续：")]
        return hits[-1] if hits else ""

    def _status_color(self):
        hits = [w.kw.get("foreground") for w in REG.widgets
                if isinstance(w.kw.get("text"), str) and w.kw.get("text", "").startswith("继续：")]
        return hits[-1] if hits else ""

    def test_button_replaced(self):
        _m, _r, _s, _a = self._run(clicks=())
        texts = [w.kw.get("text") for w in REG.widgets]
        self.assertIn("继续", texts)
        self.assertNotIn("重新拷贝提示词", texts)
        self.assertIn("SYS", REG.clip_text)  # 打开时照旧自动拷提示词

    def test_suno_picks_newest_two_from_downloads(self):
        L = self.L

        def download():
            _write(os.path.join(self.dl, "Market to Banquet.mp3"))
            time.sleep(0.02)
            _write(os.path.join(self.dl, "Market to Banquet (1).mp3"))
            _write(os.path.join(self.dl, "other.mp3.crdownload"))

        _write(os.path.join(self.dl, "older.mp3"))
        times = {os.path.join(self.dl, "older.mp3"): 1.0}
        real = L._continue_file_time
        with mock.patch.object(L, "_continue_file_time", lambda p: times.get(p) or real(p)):
            model, resp, seen, api = self._run(cli_kind=L.SUNO_CLI_KIND, file_dest_dir=self.dest,
                                                extra={"suno_mode": "songs"}, before=download)
        self.assertIsInstance(resp, L.FileResult)
        self.assertEqual(sorted(os.path.basename(p) for p in resp.paths),
                         ["Market to Banquet (1).mp3", "Market to Banquet.mp3"])
        self.assertTrue(all(os.path.dirname(p) == self.dl for p in resp.paths))  # 原地交回，音效窗口再拷进 media
        self.assertEqual(model, L.MANUAL)
        self.assertFalse(api._last_dialog_cancelled)
        self.assertFalse(seen["alive"])
        self.assertIn("Market to Banquet", seen["status"][0])

    def test_suno_nothing_found_stays_open_red(self):
        L = self.L
        _m, resp, seen, api = self._run(cli_kind=L.SUNO_CLI_KIND, file_dest_dir=self.dest)
        self.assertIsNone(resp)
        self.assertTrue(seen["alive"])
        self.assertIn("没有这个窗口打开之后下好的", seen["status"][0])
        self.assertEqual(self._status_color(), "#c00000")

    def test_video_copies_into_dest(self):
        L = self.L
        def download():
            _write(os.path.join(self.dl, "grok-video.mp4"))

        _m, resp, seen, _api = self._run(cli_kind="video", file_dest_dir=self.dest, before=download)
        self.assertIsInstance(resp, L.FileResult)
        self.assertEqual(str(resp), os.path.join(self.dest, "grok-video.mp4"))
        self.assertTrue(os.path.isfile(os.path.join(self.dl, "grok-video.mp4")))  # 拷，不移
        self.assertTrue(os.path.isfile(str(resp)))
        self.assertFalse(seen["alive"])

    def test_video_on_file_response_runs_downstream(self):
        L = self.L
        api = object.__new__(L.LLMApi)
        api.model, api.manual_fallback, api._last_source, api.last_error = None, True, "", ""
        api._image_from_clipboard = lambda: None
        got = []

        def on_wait(_d):
            _write(os.path.join(self.dl, "clip.mp4"))
            next(w for w in REG.widgets if w.kw.get("text") == "继续").kw["command"]()

        REG.on_wait = on_wait
        api.show_manual_window("P", cli_kind="video", file_dest_dir=self.dest, auto_cli=False,
                               on_file_response=lambda p, **_k: got.append(p))
        self.assertEqual(got, [os.path.join(self.dest, "clip.mp4")])

    def test_studio_slides(self):
        L = self.L

        def download():
            _write(os.path.join(self.dl, "deck.pdf"))

        _m, resp, _s, _a = self._run(cli_kind="slides", file_dest_dir=self.dest, extra={"studio_times": 1},
                                     before=download)
        self.assertEqual(str(resp), os.path.join(self.dest, "deck.pdf"))

    def test_image_from_clipboard(self):
        L = self.L
        self.clip_img = _FakeImg()
        try:
            model, resp, seen, api = self._run(cli_kind=L.TEXT_IMAGE_CLI_KIND)
        finally:
            self.clip_img = None
        self.assertIsInstance(resp, _FakeImg)
        self.assertEqual(model, L.MANUAL)
        self.assertFalse(seen["alive"])
        self.assertIn("剪贴板里的图", seen["status"][0])

    def test_image_no_clipboard_red(self):
        L = self.L
        _m, resp, seen, _a = self._run(cli_kind=L.TEXT_IMAGE_CLI_KIND)
        self.assertIsNone(resp)
        self.assertTrue(seen["alive"])
        self.assertIn("剪贴板里没有图片", seen["status"][0])
        self.assertEqual(self._status_color(), "#c00000")

    def test_text_behaves_like_ok(self):
        L = self.L

        def type_into_response():
            boxes = [w for w in REG.widgets if isinstance(w, _Text) and w.value not in ("SYS", "USER")]
            boxes[0].insert("1.0", "回答")

        model, resp, seen, _a = self._run(before=type_into_response)
        self.assertEqual(resp, "回答")
        self.assertFalse(seen["alive"])
        model2, resp2, seen2, _a2 = self._run()
        self.assertEqual(resp2, "")  # 空着也直接交回，和「确定」一样
        self.assertFalse(seen2["alive"])


class SourceTest(unittest.TestCase):
    def test_wiring(self):
        src = _src("utility/llm_api.py")
        self.assertNotIn('text="重新拷贝提示词"', src)
        self.assertIn('ttk.Button(action_box, text="继续", command=on_continue)', src)
        self.assertIn("continue_since = time.time() - CONTINUE_GRACE_S", src)
        self.assertIn("_finish_with_files(picked)", src)
        self.assertIn("+ CONTINUE_EXTRA_KEYS", src)


if __name__ == "__main__":
    unittest.main()
