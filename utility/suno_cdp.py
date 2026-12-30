"""t471u: Suno（suno.com/create）在 Chrome 里自动生成音效 / 背景音乐（llm_api 手动窗口的 CLI自动，cli_kind="suno"）。

和 Grok / Gemini / NotebookLM 同一条 Chrome：CDP 端口 9222，user-data-dir = HermesChromeCDP（grok_cdp.ensure_chrome，
端口没开才按原来的方式启动 Chrome）。Suno 登录的是 ocreativeteen@gmail.com：先复用任何已经开着的 suno.com 标签；
没有才用 chrome_account.use("oct") 在那个账户里开 suno.com/create。从不登录、不碰密码。

流程（make_sounds）：
1. 找到 / 打开 suno.com/create，切到 Songs + Simple（或 Sounds），把提示贴进描述框。
2. 记下右边列表里已有的 clip id（/song/<uuid>），点 Create。
3. 等新出现的 2 个 clip 都变成 data-clip-status="complete"（有超时）。
4. 每个 clip：「More options」→ 菜单「Download」→ 弹出「Download '<标题>'」对话框（M4A / MP3 / WAV / MP4 video asset /
   Stems & MIDI 是开关按钮，选中的白底带 ✓；Suno 记得上次的选择）→ 只让 MP3 选中 →「Unlock & Download」
  （或「Download」）→ Playwright 接住下载，按 Suno 给的文件名（<标题>.mp3）存进 Windows「下载」文件夹；
   接不住就看「下载」文件夹里新出现的 mp3。
5. 返回「下载」文件夹里的路径列表（生成顺序）；之后 sfx_music.attach_audios 拷进项目 media，
   改名 soundeffect_<场景id>_<序号>.mp3。
t472u：只下载（download_only）——不贴提示、不点 Create，直接取列表最上面 want 个已完成的 clip。

页面结构（2026-11-29 在 AI-ACER 的 9222 Chrome 上只读看过）：
- 描述框 textarea[aria-label="Song Description"]；Create 是 button[aria-label="Create song"]（字是 Create）
- 顶部 role=tab：Songs / Speech / Sounds / Visuals；模式 role=tab：Simple / Advanced；模型按钮 aria-label="v6 Model"
- 右边每一行 div[data-testid="clip-row"][data-clip-status="complete"][aria-label=<标题>]，
  里面 a[href="/song/<uuid>"]、播放块 aria-label="Play <标题>"（时长 0:25）、button[aria-label="More options"]
- More options 菜单 role=menu / role=menuitem：Remix, Edit, Publish, Share, Create visual, Download, Manage, …, Move to trash
- t472u：Download 弹窗 div[role="dialog"]（标题 h2「Download / '<标题>'」），格式按钮是普通 <button>（选中：class 有
  bg-foreground-primary、里面有 ✓ 的 svg；再点一次就取消，全不选时「Unlock & Download」是 disabled），
  主按钮 button.hxc-btn-variant-primary「Unlock & Download」，下面 Plan / Downloads / Refreshes。下载是 blob: 链接。
  t471u 卡住的原因：MP3 本来就选中，脚本又点了一次 → 取消 → 主按钮变灰没点 → 一直等下载。
t480u（MWCA-11 错拿旧片段）：2026-11-29 21:08 生成后下到的是列表第 3、4 个（Cold Hall Wind / Empty Hall Whistle，
上一次别的场生成的），21:10「下载最新 2 个」又拿了它们。原因：① 新开的标签列表还没加载完就记了「Create 前的 id」（基线
是空的/不全），点 Create 后新行还没插到顶上时，旧的已完成行全被当成「新的」，前两个又都是 complete → 马上判定完成去下载；
② 只下载时跳过没完成的行，最上面两个新片段还在生成 → 往下拿了第 3、4 个；③ 下载后不核对文件名 / 标题。
现在：基线等列表加载稳定再记；新片段 = 不在基线里、且（被看到过「生成中」或排在基线最上面一行之上）的 clip，
等它们 complete 再按 clip id 找行下载；只下载时刷新、按视觉顶部取前 want 个，没完成的等完成，不跳过往下拿；
下载弹窗标题和下载文件名都要和该 clip 的标题对上（或带 clip id），对不上就报错、不挂。
t486u：「生成 (Suno)」先用 ocreativeteen 里已经开着的 suno.com 标签（/create 优先，几个就用最近活动的那个），
没有才新开（以前每次都新开，认不出账户时就等 25 秒报「没等到 … 的 Chrome 窗口」，详见 chrome_account）。
所有选择器都在下面的常量里；找不到时按文字（英文 / 中文）再找一次。阻塞函数，只在工作线程里调用。
"""
from __future__ import annotations

import os
import re
import shutil
import time
from pathlib import Path
from typing import Callable, Optional

Status = Optional[Callable[[str], None]]

SUNO_HOST = "suno.com"
SUNO_CREATE_URL = "https://suno.com/create"
SUNO_ACCOUNT = "oct"  # chrome_account：ocreativeteen@gmail.com

MODE_SONGS = "songs"
MODE_SOUNDS = "sounds"
DEFAULT_MODE = MODE_SONGS
MODE_LABELS = {MODE_SONGS: "Songs · Simple", MODE_SOUNDS: "Sounds"}
TAB_LABELS = {MODE_SONGS: ("Songs", "歌曲"), MODE_SOUNDS: ("Sounds", "音效", "声音")}
SIMPLE_LABELS = ("Simple", "简单")
# Simple 描述框 3000 字，Sounds 描述框 500 字（Suno 页面上的上限）
PROMPT_LIMITS = {MODE_SONGS: 3000, MODE_SOUNDS: 500}

PROMPT_SELECTORS = (
    'textarea[aria-label="Song Description"]',
    'textarea[aria-label*="escri"]',
    'textarea[aria-label*="ound"]',
    'textarea[placeholder]',
    "textarea",
)
CREATE_SELECTORS = ('button[aria-label="Create song"]', 'button[aria-label="Create sound"]', 'button[aria-label^="Create"]')
CREATE_LABELS = ("Create", "创作", "创建", "生成")
CLIP_ROW_SEL = '[data-testid="clip-row"]'
MORE_LABELS = ("More options", "More", "更多选项", "更多")
DOWNLOAD_LABELS = ("Download", "下载")
MP3_LABELS = ("MP3", "MP3 Audio")
# t472u: Download 弹窗里的格式开关（只留 MP3 选中）
FORMAT_LABELS = ("M4A", "MP3", "MP3 Audio", "WAV", "MP4 video asset", "MP4")
CONFIRM_LABELS = ("Unlock & Download", "Unlock and Download", "Unlock & download", "Unlock and download",
                  "Download", "Download anyway", "Download Anyway", "解锁并下载", "下载", "Continue", "继续")
DIALOG_SEL = '[role="dialog"]'
# 下载这一步只在菜单 / 弹窗里点，绝不点创作面板上的按钮（比如「+ Audio」）
MENU_ROLES = ['[role="menuitem"]', '[role="menu"] button', '[role="dialog"] button', '[role="alertdialog"] button']
NEVER_CLICK = ("Upgrade", "Subscribe", "Buy", "Purchase", "Trash", "Delete", "Publish", "升级", "订阅", "购买", "删除", "发布")

DONE_STATUSES = ("complete",)
FAIL_STATUSES = ("error", "failed")
EXPECT_CLIPS = 2
GEN_TIMEOUT_S = 10 * 60
GEN_POLL_S = 3.0
APPEAR_TIMEOUT_S = 90.0
DOWNLOAD_TIMEOUT_S = 90.0
MENU_STEP_S = 6.0
FOLDER_WAIT_S = 20.0
MIN_AUDIO_BYTES = 10_000
LIST_WAIT_S = 20.0  # t480u: Create 前等右边列表加载稳定再记基线
LIST_POLL_S = 1.0
LATEST_WAIT_S = 5 * 60  # t480u: 只下载时最上面的还在生成就等它完成

_ID_RE = re.compile(r"/song/([0-9a-fA-F-]{36})")

CLIPS_JS = r"""() => {
  const out = [], seen = new Set();
  const rows = [...document.querySelectorAll('[data-testid="clip-row"]')];
  for (const r of rows) {
    const a = r.querySelector('a[href*="/song/"]');
    let m = a && (a.getAttribute('href') || '').match(/\/song\/([0-9a-fA-F-]{36})/);
    // t480u: 生成中的行可能还没有 /song/ 链接：从行里任何属性里的 uuid 认 id
    if (!m) m = (r.outerHTML || '').match(/([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})/);
    if (!m || seen.has(m[1])) continue;
    seen.add(m[1]);
    const play = r.querySelector('[aria-label^="Play "]');
    const len = r.querySelector('[id$="-song-length"]');
    out.push({id: m[1], status: (r.getAttribute('data-clip-status') || '').toLowerCase(),
              title: r.getAttribute('aria-label') || ((a && a.innerText) || '').trim(),
              duration: ((len && len.innerText) || (play && play.innerText) || '').trim(),
              top: Math.round(r.getBoundingClientRect().top + (window.scrollY || 0)),
              text: (r.innerText || '').slice(0, 200)});
  }
  if (!rows.length) {
    for (const a of document.querySelectorAll('a[href*="/song/"]')) {
      const m = (a.getAttribute('href') || '').match(/\/song\/([0-9a-fA-F-]{36})/);
      if (!m || seen.has(m[1])) continue;
      seen.add(m[1]);
      out.push({id: m[1], status: '', title: (a.innerText || '').trim(), duration: '', text: ''});
    }
  }
  return out;
}"""

# 按文字 / aria-label 找一个看得见的可点元素并点它（找不到选择器时的后备）。args: {labels, roles, scope, exact, never}
CLICK_BY_TEXT_JS = r"""(args) => {
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const norm = s => (s || '').replace(/\s+/g, ' ').trim().toLowerCase();
  const root = args.scope ? document.querySelector(args.scope) : document;
  if (!root) return '';
  const roles = args.roles || ['button', '[role="button"]', '[role="menuitem"]', '[role="tab"]', 'a'];
  const els = [...root.querySelectorAll(roles.join(','))].filter(vis);
  const never = (args.never || []).map(norm);
  for (const want of args.labels.map(norm)) {
    for (const e of els) {
      const t = norm(e.innerText), a = norm(e.getAttribute('aria-label'));
      const hit = args.exact ? (t === want || a === want) : (t === want || a === want || t.startsWith(want) || a.startsWith(want));
      if (!hit) continue;
      if (never.some(n => t.includes(n) || a.includes(n))) continue;
      if (e.disabled || e.getAttribute('aria-disabled') === 'true') continue;
      for (const type of ['pointerdown', 'mousedown', 'pointerup', 'mouseup']) e.dispatchEvent(new MouseEvent(type, {bubbles: true}));
      e.click();
      return (e.innerText || e.getAttribute('aria-label') || '').trim().slice(0, 60);
    }
  }
  return '';
}"""

TAB_STATE_JS = r"""(labels) => {
  const norm = s => (s || '').replace(/\s+/g, ' ').trim().toLowerCase();
  const want = labels.map(norm);
  for (const t of document.querySelectorAll('[role="tab"]')) {
    if (want.includes(norm(t.innerText)) || want.includes(norm(t.getAttribute('aria-label'))))
      return {found: true, selected: t.getAttribute('aria-selected') === 'true' || t.hasAttribute('data-selected') || t.getAttribute('data-state') === 'active'};
  }
  return {found: false, selected: false};
}"""

SET_PROMPT_JS = r"""(args) => {
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  for (const sel of args.selectors) {
    for (const t of document.querySelectorAll(sel)) {
      if (!vis(t)) continue;
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
      t.focus();
      setter.call(t, args.text);
      t.dispatchEvent(new Event('input', {bubbles: true}));
      t.dispatchEvent(new Event('change', {bubbles: true}));
      return t.value.length;
    }
  }
  return -1;
}"""

GET_PROMPT_JS = r"""(selectors) => {
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  for (const sel of selectors) for (const t of document.querySelectorAll(sel)) if (vis(t)) return t.value;
  return null;
}"""

OPEN_MENUS_JS = r"""() => document.querySelectorAll('[role="menu"],[role="dialog"]').length"""

# t480u: 右边列表滚回顶部（只滚动，不点）
SCROLL_TOP_JS = r"""() => {
  const row = document.querySelector('[data-testid="clip-row"]');
  let n = 0;
  for (let e = row && row.parentElement; e; e = e.parentElement) {
    if (e.scrollHeight > e.clientHeight + 4 && e.scrollTop > 0) { e.scrollTop = 0; n++; }
  }
  window.scrollTo(0, 0);
  return n;
}"""

# t472u: Download 弹窗的状态：{open, title, formats:[{text, selected, disabled}], confirm:[{text, disabled}]}
DL_DIALOG_JS = r"""(args) => {
  const norm = s => (s || '').replace(/\s+/g, ' ').trim();
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const fmts = args.formats.map(s => s.toLowerCase()), confs = args.confirm.map(s => s.toLowerCase());
  const dialogs = [...document.querySelectorAll('[role="dialog"],[role="alertdialog"]')].filter(vis);
  for (const d of dialogs.reverse()) {
    const h = d.querySelector('h1,h2,h3,[id^="base-ui"]');
    const title = norm(h ? h.innerText : d.innerText).slice(0, 160);
    const formats = [], confirm = [];
    for (const b of d.querySelectorAll('button')) {
      if (!vis(b)) continue;
      const t = norm(b.innerText), low = t.toLowerCase();
      if (fmts.includes(low)) {
        const cls = String(b.className || '');
        const sel = b.getAttribute('aria-pressed') === 'true' || b.getAttribute('aria-checked') === 'true'
          || b.getAttribute('aria-selected') === 'true' || /(^|\s)bg-foreground-primary(\s|$)/.test(cls)
          || (!!b.querySelector('svg') && !cls.includes('hxc-btn-base'));
        formats.push({text: t, selected: sel, disabled: !!b.disabled});
      } else if (confs.includes(low)) {
        confirm.push({text: t, disabled: !!b.disabled || b.getAttribute('aria-disabled') === 'true'});
      }
    }
    if (formats.length || /^download/i.test(title)) return {open: true, title, formats, confirm, text: norm(d.innerText).slice(0, 400)};
  }
  return {open: false, title: '', formats: [], confirm: []};
}"""

# t472u: 在最上面那个弹窗里按字（完全一样）点一个按钮（Playwright 点不到时的后备）
DIALOG_CLICK_JS = r"""(label) => {
  const norm = s => (s || '').replace(/\s+/g, ' ').trim().toLowerCase();
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const d = [...document.querySelectorAll('[role="dialog"],[role="alertdialog"]')].filter(vis).pop();
  if (!d) return '';
  for (const b of d.querySelectorAll('button')) {
    if (!vis(b) || b.disabled || norm(b.innerText) !== norm(label)) continue;
    b.click();
    return (b.innerText || '').trim();
  }
  return '';
}"""


def _say(status: Status, msg: str) -> None:
    print(f"[suno_cdp] {msg}")
    if status:
        try:
            status(msg)
        except Exception:  # noqa: BLE001
            pass


def normalize_mode(mode) -> str:
    m = str(mode or "").strip().lower()
    return MODE_SOUNDS if m.startswith("sound") or m in ("音效", "声音") else MODE_SONGS


def clip_id_from(text: str) -> str:
    m = _ID_RE.search(str(text or ""))
    if m:
        return m.group(1).lower()
    m = re.search(r"suno_([0-9a-fA-F-]{36})", str(text or ""))
    return m.group(1).lower() if m else ""


# ---------------- 纯逻辑（测试直接用） ----------------

def new_clips(before_ids, clips) -> list:
    """列表里 before_ids 没有的 clip（保持页面顺序：最新的在上面）。"""
    seen = {str(i).lower() for i in (before_ids or [])}
    return [c for c in (clips or []) if str(c.get("id") or "").lower() not in seen]


def clips_state(fresh, want: int) -> str:
    """'waiting' / 'done' / 'failed'：要的个数都 complete 才 done；有失败的就 failed。"""
    fresh = list(fresh or [])
    if any(str(c.get("status") or "") in FAIL_STATUSES for c in fresh):
        return "failed"
    done = [c for c in fresh if str(c.get("status") or "") in DONE_STATUSES]
    return "done" if len(fresh) >= want and len(done) >= want else "waiting"


class NewClipTracker:
    """t480u: 点 Create 之后哪些行是这次新生成的（按页面顺序）。
    不在基线 before_ids 里，并且 ① 轮询时见过它「没完成」（submitted / queued / streaming …，Suno 生成至少几十秒），
    或者 ② 基线不空、它排在基线里最上面那一行的上面。第一次看到就已完成、又不在已知行上面的，当成旧的
    （基线记早了 / 列表晚加载），永远不算新的 —— 宁可超时报错，也不下错。"""

    def __init__(self, before_ids):
        self.before = {str(i).lower() for i in (before_ids or []) if i}
        self.pending = set()
        self.old = set()

    def update(self, clips) -> list:
        clips = list(clips or [])
        ids = [str(c.get("id") or "").lower() for c in clips]
        top_known = next((k for k, i in enumerate(ids) if i in self.before), None)
        out = []
        for k, (c, cid) in enumerate(zip(clips, ids)):
            if not cid or cid in self.before or cid in self.old:
                continue
            st = str(c.get("status") or "")
            if st not in DONE_STATUSES:
                self.pending.add(cid)
            above = top_known is not None and k < top_known
            if cid in self.pending or above:
                out.append(c)
            else:
                self.old.add(cid)
        return out


def sort_by_top(clips) -> list:
    """t480u: 按行在页面上的位置（视觉顺序）排；没有位置的保持原顺序。"""
    clips = list(clips or [])
    if clips and all(isinstance(c.get("top"), (int, float)) for c in clips):
        return [c for _k, c in sorted(enumerate(clips), key=lambda kc: (kc[1]["top"], kc[0]))]
    return clips


def top_for_download(clips, want: int) -> tuple:
    """t480u（只下载）：列表视觉最上面 want 个（失败的跳过）→ (已完成的, 还在生成的)。不跳过没完成的去拿下面的旧片段。"""
    top = [c for c in sort_by_top(clips) if str(c.get("status") or "") not in FAIL_STATUSES][:max(int(want or 1), 1)]
    done = [c for c in top if str(c.get("status") or "") in DONE_STATUSES]
    return done, [c for c in top if c not in done]


def _name_key(text: str) -> str:
    s = os.path.splitext(os.path.basename(str(text or "")))[0] if str(text or "").lower().endswith(
        (".mp3", ".m4a", ".wav", ".mp4")) else str(text or "")
    s = re.sub(r"\s*\(\d+\)$", "", s.strip())
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", s.lower())


def title_matches(title: str, name: str, clip_id: str = "") -> bool:
    """t480u: 下载的文件名 / 弹窗标题是不是这个 clip 的（标题一样，或带 clip id；Windows 会把 : ? 等换成 _，长标题可能截断）。"""
    if clip_id and clip_id.lower() in str(name or "").lower():
        return True
    t, n = _name_key(title), _name_key(name)
    if not t or not n:
        return False
    return t == n or (len(n) >= 8 and t.startswith(n)) or (len(t) >= 8 and n.startswith(t)) or t in n


def unique_path(dest_dir: str, clip_id: str, ext: str = ".mp3") -> str:
    os.makedirs(dest_dir, exist_ok=True)
    base = f"suno_{clip_id or time.strftime('%Y%m%d_%H%M%S')}"
    path = os.path.join(dest_dir, base + ext)
    n = 2
    while os.path.exists(path):
        path = os.path.join(dest_dir, f"{base}_{n}{ext}")
        n += 1
    return path


def download_target(dl_dir: str, suggested: str, clip_id: str = "") -> str:
    """t472u: Suno 给的文件名（<标题>.mp3）存进「下载」文件夹；重名就像 Chrome 一样加 (1)、(2)，不覆盖。"""
    os.makedirs(dl_dir, exist_ok=True)
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", os.path.basename(str(suggested or "")).strip()).strip(" .")
    if not name:
        name = f"suno_{clip_id or time.strftime('%Y%m%d_%H%M%S')}.mp3"
    stem, ext = os.path.splitext(name)
    if not ext:
        ext = ".mp3"
    path = os.path.join(dl_dir, stem + ext)
    n = 1
    while os.path.exists(path):
        path = os.path.join(dl_dir, f"{stem} ({n}){ext}")
        n += 1
    return path


def latest_done(clips, want: int) -> list:
    """t472u（只下载）：列表最上面（最新）want 个已完成的 clip。"""
    out = [c for c in (clips or []) if str(c.get("status") or "") in DONE_STATUSES]
    return out[:max(int(want or 1), 1)]


def downloads_dir() -> str:
    try:
        import config

        d = (getattr(config, "SUNO_DOWNLOADS_DIR", "") or "").strip()
        if d:
            return os.path.expandvars(d)
    except Exception:  # noqa: BLE001
        pass
    return str(Path.home() / "Downloads")


def snapshot_dir(path: str) -> dict:
    out = {}
    try:
        for name in os.listdir(path):
            full = os.path.join(path, name)
            if os.path.isfile(full):
                out[name] = os.path.getmtime(full)
    except OSError:
        pass
    return out


def _browser_of(page):
    ctx = getattr(page, "context", None)
    return getattr(ctx, "browser", None) if ctx is not None else None


def arm_chrome_downloads(page, dl_dir: str):
    """让这个 Chrome 把下载直接存进「下载」文件夹，并返回 CDP 会话。

    Playwright 用 CDP 接上已开着的 Chrome 时，会把下载改存到临时目录。Suno 的 MP3 是 blob 下载，
    再经 save_as 拷到「下载」时，文件名在、内容却是空的。改回 Chrome 自己存盘后，文件夹里才是完整音频。
    假页面没有 CDP，返回 None，调用方继续走原来的下载事件。
    """
    browser = _browser_of(page)
    if browser is None or not hasattr(browser, "new_browser_cdp_session"):
        return None
    os.makedirs(dl_dir, exist_ok=True)
    session = None
    try:
        session = browser.new_browser_cdp_session()
        params = {
            "behavior": "allow",
            "downloadPath": os.path.abspath(dl_dir),
            "eventsEnabled": True,
        }
        ctx_id = _page_browser_context_id(page)
        if ctx_id:
            params["browserContextId"] = ctx_id
        session.send("Browser.setDownloadBehavior", params)
        return session
    except Exception as exc:  # noqa: BLE001
        print(f"[suno_cdp] 没能让 Chrome 直接存到「下载」：{exc}")
        if session is not None:
            try:
                session.detach()
            except Exception:  # noqa: BLE001
                pass
        return None


def _page_browser_context_id(page) -> str:
    try:
        session = page.context.new_cdp_session(page)
    except Exception:  # noqa: BLE001
        return ""
    try:
        info = session.send("Target.getTargetInfo") or {}
        target = info.get("targetInfo") if isinstance(info, dict) else None
        if isinstance(target, dict):
            return str(target.get("browserContextId") or "")
        return ""
    except Exception:  # noqa: BLE001
        return ""
    finally:
        try:
            session.detach()
        except Exception:  # noqa: BLE001
            pass


def restore_chrome_downloads(session) -> None:
    """下载结束后把 Chrome 的下载方式交还给浏览器自己，避免一直改着用户的下载目录。"""
    if session is None:
        return
    try:
        session.send("Browser.setDownloadBehavior", {"behavior": "default"})
    except Exception:  # noqa: BLE001
        pass
    try:
        session.detach()
    except Exception:  # noqa: BLE001
        pass


def _download_still_writing(before: dict, path: str) -> bool:
    now = snapshot_dir(path)
    for name, mt in now.items():
        low = name.lower()
        if not (low.endswith(".crdownload") or low.endswith(".tmp") or low.endswith(".mp3")):
            continue
        if name not in before or before[name] < mt:
            full = os.path.join(path, name)
            try:
                if low.endswith(".mp3") and os.path.getsize(full) >= MIN_AUDIO_BYTES:
                    continue
            except OSError:
                pass
            return True
    return False


def wait_new_audio(before: dict, dl_dir: str, *, check: str = "", cid: str = "", title: str = "",
                   timeout_s: float = DOWNLOAD_TIMEOUT_S, sleep=time.sleep, now=time.monotonic) -> str:
    """等「下载」里出现这个 clip 的完整音频。文件还在变大、或还留着 .crdownload 时继续等。"""
    deadline = now() + max(float(timeout_s), 0.0)
    last_size = {}
    while True:
        hits = new_audio_files(before, dl_dir)
        good = [h for h in hits if not check or title_matches(check, h, cid)]
        ready = []
        for path in good:
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
            if last_size.get(path) == size and size >= MIN_AUDIO_BYTES:
                ready.append(path)
            last_size[path] = size
        if ready and not _download_still_writing(before, dl_dir):
            return ready[0]
        if now() >= deadline and not _download_still_writing(before, dl_dir):
            if hits and not good:
                raise RuntimeError(
                    f"「{title or check}」：「下载」里新出现的是 {os.path.basename(hits[0])}，和标题对不上：没有挂到场景"
                )
            return ""
        sleep(1.0)


def new_audio_files(before: dict, path: str, exts=(".mp3", ".m4a", ".wav")) -> list:
    """「下载」文件夹里比 before 多出来（或改过）的完整音频（不算 .crdownload / .tmp），最新的在前。"""
    now = snapshot_dir(path)
    hits = []
    for name, mt in now.items():
        low = name.lower()
        if not low.endswith(tuple(exts)):
            continue
        if name in before and before[name] >= mt:
            continue
        full = os.path.join(path, name)
        try:
            if os.path.getsize(full) < MIN_AUDIO_BYTES:
                continue
        except OSError:
            continue
        hits.append((mt, full))
    return [p for _mt, p in sorted(hits, reverse=True)]


# ---------------- 页面操作 ----------------

def _first_visible(page, selectors):
    for sel in selectors:
        try:
            loc = page.locator(sel)
            n = loc.count()
        except Exception:  # noqa: BLE001
            continue
        for i in range(n):
            item = loc.nth(i)
            try:
                if item.is_visible():
                    return item
            except Exception:  # noqa: BLE001
                continue
    return None


def click_text(page, labels, *, roles=None, scope="", exact=False) -> str:
    try:
        return page.evaluate(CLICK_BY_TEXT_JS, {"labels": list(labels), "roles": roles, "scope": scope or None,
                                                "exact": bool(exact), "never": list(NEVER_CLICK)}) or ""
    except Exception as exc:  # noqa: BLE001
        print(f"[suno_cdp] 按文字点击失败：{exc}")
        return ""


def list_clips(page) -> list:
    try:
        rows = page.evaluate(CLIPS_JS) or []
    except Exception as exc:  # noqa: BLE001
        print(f"[suno_cdp] 读 clip 列表失败：{exc}")
        return []
    for r in rows:
        r["id"] = str(r.get("id") or "").lower()
    return sort_by_top(rows)


def _scroll_top(page) -> None:
    try:
        page.evaluate(SCROLL_TOP_JS)
    except Exception:  # noqa: BLE001
        pass


def wait_list_loaded(page, *, timeout_s: float = LIST_WAIT_S, sleep=time.sleep, now=time.monotonic) -> list:
    """t480u: 滚到顶部，等右边列表加载出来并且连续两次一样（新开的标签列表是慢慢加载的），再当基线。"""
    _scroll_top(page)
    deadline = now() + timeout_s
    last = None
    while True:
        clips = list_clips(page)
        ids = [c["id"] for c in clips]
        if ids and ids == last:
            return clips
        if now() >= deadline:
            if not ids:
                print("[suno_cdp] 右边列表一直是空的（新账户 / Filters？），基线为空")
            return clips
        last = ids
        sleep(LIST_POLL_S)


def _tab(page, labels) -> dict:
    try:
        return page.evaluate(TAB_STATE_JS, list(labels)) or {}
    except Exception:  # noqa: BLE001
        return {}


def select_mode(page, mode: str, status: Status = None, sleep=time.sleep) -> None:
    """Songs + Simple（默认）或 Sounds。已经选中的不再点。"""
    mode = normalize_mode(mode)
    st = _tab(page, TAB_LABELS[mode])
    if st.get("found") and not st.get("selected"):
        _say(status, f"切到 {MODE_LABELS[mode]} …")
        click_text(page, TAB_LABELS[mode], roles=['[role="tab"]'], exact=True)
        sleep(0.8)
    elif not st.get("found"):
        print(f"[suno_cdp] 没找到 {TAB_LABELS[mode][0]} 标签，按当前页面继续")
    if mode == MODE_SONGS:
        st = _tab(page, SIMPLE_LABELS)
        if st.get("found") and not st.get("selected"):
            click_text(page, SIMPLE_LABELS, roles=['[role="tab"]'], exact=True)
            sleep(0.6)


def fill_prompt(page, text: str, mode: str = DEFAULT_MODE) -> None:
    text = str(text or "").strip()
    limit = PROMPT_LIMITS[normalize_mode(mode)]
    if len(text) > limit:
        print(f"[suno_cdp] 提示 {len(text)} 字超过 {limit}，截短")
        text = text[:limit]
    box = _first_visible(page, PROMPT_SELECTORS)
    if box is not None:
        try:
            box.fill(text)
        except Exception as exc:  # noqa: BLE001
            print(f"[suno_cdp] fill 失败，改用脚本写入：{exc}")
    got = None
    try:
        got = page.evaluate(GET_PROMPT_JS, list(PROMPT_SELECTORS))
    except Exception:  # noqa: BLE001
        pass
    if (got or "").strip() != text:
        n = page.evaluate(SET_PROMPT_JS, {"selectors": list(PROMPT_SELECTORS), "text": text})
        if n is None or int(n) < 0:
            raise RuntimeError("没找到 Suno 的描述框（Song Description）")


def click_create(page, status: Status = None) -> None:
    btn = _first_visible(page, CREATE_SELECTORS)
    if btn is not None:
        try:
            if btn.is_enabled():
                btn.click()
                return
        except Exception as exc:  # noqa: BLE001
            print(f"[suno_cdp] Create 按钮点击失败，按文字再试：{exc}")
    if not click_text(page, CREATE_LABELS, roles=["button"], exact=True):
        raise RuntimeError("没找到 Suno 的 Create 按钮（或按钮是灰的）")


def wait_new_clips(page, before_ids, want: int = EXPECT_CLIPS, status: Status = None, *,
                   timeout_s: float = GEN_TIMEOUT_S, appear_s: float = APPEAR_TIMEOUT_S,
                   poll_s: float = GEN_POLL_S, sleep=time.sleep, now=time.monotonic) -> list:
    """点 Create 之后：等新出现的 clip 都 complete。返回新 clip（页面顺序）。"""
    start = now()
    last_note = ""
    fresh = []
    tracker = NewClipTracker(before_ids)  # t480u
    while True:
        fresh = tracker.update(list_clips(page))[:max(want, 1)]
        state = clips_state(fresh, want)
        if state == "done":
            return fresh
        if state == "failed":
            bad = [c for c in fresh if c.get("status") in FAIL_STATUSES]
            raise RuntimeError("Suno 生成失败：" + "、".join(c.get("title") or c["id"] for c in bad))
        el = now() - start
        if not fresh and el > appear_s:
            raise RuntimeError("点了 Create 之后右边没有出现新的 clip（检查 Suno 额度 / 右边的 Filters）")
        if el > timeout_s:
            done = [c for c in fresh if c.get("status") in DONE_STATUSES]
            if done:
                print(f"[suno_cdp] 超时，只拿到 {len(done)} 个完成的 clip")
                return done
            raise RuntimeError(f"Suno 生成超时（{timeout_s:.0f} 秒）")
        note = f"Suno 生成中 … 新 clip {len(fresh)}/{want}：" + "，".join(
            f"{(c.get('title') or c['id'][:8])[:16]} {c.get('status') or '?'}" for c in fresh)
        if note != last_note:
            _say(status, note)
            last_note = note
        sleep(poll_s)


def _close_menus(page) -> None:
    for _ in range(3):
        try:
            if not page.evaluate(OPEN_MENUS_JS):
                return
            page.keyboard.press("Escape")
            time.sleep(0.2)
        except Exception:  # noqa: BLE001
            return


def _open_more_menu(page, clip_id: str) -> bool:
    row_sel = f'{CLIP_ROW_SEL}:has(a[href*="{clip_id}"])'
    try:
        row = page.locator(row_sel).first
        row.scroll_into_view_if_needed(timeout=5000)
        row.hover(timeout=5000)
        btn = row.locator('button[aria-label="More options"]').first
        btn.click(timeout=5000)
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[suno_cdp] 打开「More options」失败，按文字再试：{exc}")
    return bool(click_text(page, MORE_LABELS, roles=["button"], scope=row_sel, exact=True))


def _click_menu_download(page) -> str:
    """菜单里的「Download」：先用 Playwright 真点（role=menuitem），不行再按字点。"""
    for label in DOWNLOAD_LABELS:
        try:
            item = page.get_by_role("menuitem", name=label, exact=True).first
            if item.count():
                item.click(timeout=5000)
                return label
        except Exception as exc:  # noqa: BLE001
            print(f"[suno_cdp] 菜单 {label} 点不到，按字再试：{exc}")
    return click_text(page, DOWNLOAD_LABELS, roles=MENU_ROLES, exact=True)


def dialog_state(page) -> dict:
    try:
        st = page.evaluate(DL_DIALOG_JS, {"formats": list(FORMAT_LABELS), "confirm": list(CONFIRM_LABELS)}) or {}
    except Exception as exc:  # noqa: BLE001
        print(f"[suno_cdp] 读 Download 弹窗失败：{exc}")
        st = {}
    st.setdefault("open", False)
    st.setdefault("formats", [])
    st.setdefault("confirm", [])
    return st


def format_plan(state: dict) -> list:
    """要点哪些格式按钮，才能只剩 MP3 选中（它们是开关：点一下选中 / 再点取消）。"""
    clicks = []
    formats = list(state.get("formats") or [])
    mp3 = [f for f in formats if str(f.get("text") or "").upper().startswith("MP3")]
    for f in formats:
        if f in mp3:
            continue
        if f.get("selected"):
            clicks.append(f["text"])
    if mp3 and not mp3[0].get("selected"):
        clicks.append(mp3[0]["text"])
    return clicks


def _dialog_click(page, label: str) -> bool:
    try:
        btn = page.locator(DIALOG_SEL).last.get_by_role("button", name=label, exact=True).first
        btn.click(timeout=5000)
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[suno_cdp] 弹窗按钮「{label}」点不到，按字再试：{exc}")
    try:
        return bool(page.evaluate(DIALOG_CLICK_JS, label))
    except Exception:  # noqa: BLE001
        return False


def _wait_dialog(page, sleep=time.sleep, now=time.monotonic) -> dict:
    deadline = now() + MENU_STEP_S
    st = dialog_state(page)
    while not st.get("open") and now() < deadline:
        sleep(0.3)
        st = dialog_state(page)
    return st


def _choose_mp3_and_confirm(page, sleep=time.sleep, now=time.monotonic, title: str = "") -> list:
    """Download 弹窗：只让 MP3 选中，再点「Unlock & Download」/「Download」。返回点过的字（没点到主按钮就抛错）。
    t480u: title 非空时弹窗里必须写着这个标题（打开的是别的行的菜单就不点下载）。"""
    clicked = []
    st = _wait_dialog(page, sleep=sleep, now=now)
    if not st.get("open"):
        raise RuntimeError("点了 Download 但没有弹出下载对话框")
    shown = f"{st.get('title') or ''} {st.get('text') or ''}"
    if title and shown.strip() and not title_matches(title, shown):
        raise RuntimeError(f"下载对话框是「{(st.get('title') or '')[:60]}」，不是「{title}」：没有下载")
    for _round in range(3):
        todo = format_plan(st)
        if not todo:
            break
        for label in todo:
            if _dialog_click(page, label):
                clicked.append(label)
            sleep(0.3)
        st = dialog_state(page)
    mp3 = [f for f in st.get("formats") or [] if str(f.get("text") or "").upper().startswith("MP3")]
    if st.get("formats") and not (mp3 and mp3[0].get("selected")):
        raise RuntimeError("Download 对话框里没能选中 MP3")
    ready = [c for c in st.get("confirm") or [] if not c.get("disabled")]
    if not ready:
        raise RuntimeError("Download 对话框的「Unlock & Download」是灰的 / 找不到")
    label = ready[0]["text"]
    if not _dialog_click(page, label):
        raise RuntimeError(f"没点到「{label}」")
    clicked.append(label)
    return clicked


def _menu_download_clicks(page, sleep=time.sleep, now=time.monotonic, title: str = "") -> list:
    """菜单「Download」→ 弹窗只选 MP3 →「Unlock & Download」。返回点过的字。"""
    got = _click_menu_download(page)
    if not got:
        return []
    sleep(0.5)
    return [got] + _choose_mp3_and_confirm(page, sleep=sleep, now=now, title=title)


def _drop_empty_download(path: str) -> None:
    try:
        if path and os.path.isfile(path) and os.path.getsize(path) < MIN_AUDIO_BYTES:
            os.remove(path)
    except OSError:
        pass


def download_clip(page, clip: dict, dl_dir: str = "", status: Status = None, *,
                  timeout_s: float = DOWNLOAD_TIMEOUT_S, sleep=time.sleep, now=time.monotonic) -> str:
    """一个 clip → Windows「下载」文件夹里的 mp3（Suno 给的名字，例如「Market to Banquet.mp3」），返回路径。
    能让 Chrome 自己存盘时，等「下载」里出现完整音频。否则：① Playwright 接住下载事件，save_as 到「下载」；
    ② 接不住就等「下载」文件夹里新出现的 mp3。空文件不算下载成功。"""
    cid = str(clip.get("id") or "").lower()
    title = clip.get("title") or cid[:8]
    check = str(clip.get("title") or "")  # t480u: 有标题才核对
    dl_dir = dl_dir or downloads_dir()
    before = snapshot_dir(dl_dir)
    _say(status, f"下载「{title}」（{cid[:8]}）…")
    clicked = []
    wrong = ""
    session = arm_chrome_downloads(page, dl_dir)
    try:
        if session is not None:
            try:
                if not _open_more_menu(page, cid):  # 按 clip id 找那一行的 ⋯，不按标题 / 位置
                    raise RuntimeError("没打开 More options 菜单")
                sleep(0.6)
                clicked = _menu_download_clicks(page, sleep=sleep, now=now, title=check)
                if not clicked:
                    raise RuntimeError("菜单里没有 Download")
            except Exception as exc:  # noqa: BLE001
                print(f"[suno_cdp] 下载没点完（点过：{clicked}）：{exc}")
                if "不是「" in str(exc):
                    raise RuntimeError(f"「{title}」没有下载：{exc}") from exc
            finally:
                _close_menus(page)
            got = wait_new_audio(
                before, dl_dir, check=check, cid=cid, title=title,
                timeout_s=timeout_s if clicked else 0.0, sleep=sleep, now=now,
            )
            if got:
                _say(status, f"从「下载」文件夹取到 {os.path.basename(got)}")
                return got
            raise RuntimeError(f"「{title}」没有下载下来（点过：{'、'.join(clicked) or '无'}）")
        try:
            with page.expect_download(timeout=timeout_s * 1000) as info:
                if not _open_more_menu(page, cid):  # 按 clip id 找那一行的 ⋯，不按标题 / 位置
                    raise RuntimeError("没打开 More options 菜单")
                sleep(0.6)
                clicked = _menu_download_clicks(page, sleep=sleep, now=now, title=check)
                if not clicked:
                    raise RuntimeError("菜单里没有 Download")
            dl = info.value
            suggested = getattr(dl, "suggested_filename", "") or f"{title}.mp3"
            if check and not title_matches(check, suggested, cid):
                wrong = suggested
                raise RuntimeError(f"Suno 给的文件是「{suggested}」，不是「{check}」")
            path = download_target(dl_dir, suggested, cid)
            dl.save_as(path)
            if os.path.getsize(path) >= MIN_AUDIO_BYTES:
                _say(status, f"已下载：{os.path.basename(path)}")
                return path
            print(f"[suno_cdp] 下载的文件太小：{path}")
            _drop_empty_download(path)
        except Exception as exc:  # noqa: BLE001
            print(f"[suno_cdp] 下载事件没接住（点过：{clicked}）：{exc}")
            if "不是「" in str(exc) and not wrong:
                raise RuntimeError(f"「{title}」没有下载：{exc}") from exc
        finally:
            _close_menus(page)
        if wrong:
            raise RuntimeError(f"「{title}」({cid[:8]}) 下载到的是「{wrong}」，和标题对不上：没有挂到场景")
        got = wait_new_audio(
            before, dl_dir, check=check, cid=cid, title=title,
            timeout_s=FOLDER_WAIT_S if clicked else 0.0, sleep=sleep, now=now,
        )
        if got:
            _say(status, f"从「下载」文件夹取到 {os.path.basename(got)}")
            return got
        raise RuntimeError(f"「{title}」没有下载下来（点过：{'、'.join(clicked) or '无'}）")
    finally:
        restore_chrome_downloads(session)


def pick_suno_page(pages, ctx_of, oct_id: str = "", tom_id: str = "", rank_of=None):
    """t473u: 选 Suno 标签：ocreativeteen 的 context 认得出就只用它里面的；认不出时用不在 Tom context 里的。
    ctx_of(page) -> browserContextId。/create 优先。没有合适的返回 None。
    t486u: rank_of(page) -> 最近活动名次（0 最近，认不出给大数）；给了就在 /create 里用最近活动的那个。"""
    mine = []
    for pg in pages:
        cid = ctx_of(pg)
        if oct_id:
            if cid == oct_id:
                mine.append(pg)
        elif not (tom_id and cid == tom_id):
            mine.append(pg)
    # t480u: /create 优先；几个 /create 标签时用最后开的那个（最新）
    def _rank(pg):
        try:
            r = rank_of(pg) if rank_of else None
        except Exception:  # noqa: BLE001
            r = None
        return 10 ** 6 if r is None else r

    order = sorted(range(len(mine)), key=lambda k: (0 if "/create" in (getattr(mine[k], "url", "") or "") else 1,
                                                    _rank(mine[k]), -k))
    return mine[order[0]] if mine else None


def _suno_pages(browser) -> list:
    from utility import grok_cdp

    pages = []
    for ctx in list(browser.contexts or []):
        for pg in list(ctx.pages):
            try:
                if grok_cdp._host_of(pg.url).endswith(SUNO_HOST):
                    pages.append(pg)
            except Exception:  # noqa: BLE001
                continue
    return pages


def _rank_of():
    """t486u: page -> 最近活动名次（CDP /json 顺序）。"""
    from utility import chrome_account

    ranks = chrome_account.recent_rank()
    if not ranks:
        return None
    return lambda pg: ranks.get(chrome_account._target_id(pg))


def open_oct_suno_page(browser):
    """t486u: ocreativeteen 里已经开着的 suno.com 标签（认得出 ocreativeteen 的 context 才算）；没有返回 None。"""
    from utility import chrome_account

    known = chrome_account.learn_contexts(browser)
    oct_id = known.get(chrome_account.OCT, "")
    if not oct_id:
        return None
    return pick_suno_page(_suno_pages(browser), chrome_account._page_ctx_id, oct_id, known.get(chrome_account.TOM, ""),
                          _rank_of())


def _suno_page(browser, status: Status = None, fresh: bool = False):
    """Suno 只在 ocreativeteen（chrome_account "oct"）那个 profile 里：复用那里已经开着的 suno.com 标签，没有就在那里开。
    t473u：不碰 Tom（bjtombj2023）profile 里的标签；切账户只在这个线程里（chrome_account.use 按线程）。
    t474u：fresh=True（「生成 (Suno)」）每次都在 ocreativeteen 的 context 里新开一个 suno.com/create 标签，不复用旧标签。
    t486u：fresh=True 也先用 ocreativeteen 里已经开着的 suno.com 标签（最近活动的那个），没有才新开。"""
    from utility import chrome_account, grok_cdp

    if fresh:
        page = open_oct_suno_page(browser)
        if page is not None:
            _say(status, "用 ocreativeteen 已经开着的 Suno 标签 …")
        else:
            _say(status, "在 ocreativeteen 的 Chrome 里新开 suno.com/create …")
            with chrome_account.use(SUNO_ACCOUNT):
                page = chrome_account.new_page(browser, SUNO_CREATE_URL, status)
        if page is None:
            raise RuntimeError("没能在 ocreativeteen 的 Chrome 里打开 suno.com/create")
        try:
            page.wait_for_load_state("domcontentloaded", timeout=60_000)
        except Exception:  # noqa: BLE001
            pass
        if "/create" not in (page.url or ""):
            page.goto(SUNO_CREATE_URL, wait_until="domcontentloaded", timeout=60_000)
        try:
            page.bring_to_front()
        except Exception:  # noqa: BLE001
            pass
        return page

    pages = _suno_pages(browser)
    known = chrome_account.learn_contexts(browser)
    page = pick_suno_page(pages, chrome_account._page_ctx_id, known.get(chrome_account.OCT, ""),
                          known.get(chrome_account.TOM, ""), _rank_of())
    if page is None:
        _say(status, "打开 suno.com/create（ocreativeteen 账户）…")
        with chrome_account.use(SUNO_ACCOUNT):
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            page = grok_cdp.site_page(ctx, SUNO_HOST, SUNO_CREATE_URL, close_duplicates=False)
    if "/create" not in (page.url or ""):
        page.goto(SUNO_CREATE_URL, wait_until="domcontentloaded", timeout=60_000)
    try:
        page.bring_to_front()
    except Exception:  # noqa: BLE001
        pass
    return page


def _wait_ready(page, timeout_s: float = 30.0, sleep=time.sleep, now=time.monotonic) -> None:
    deadline = now() + timeout_s
    while now() < deadline:
        if _first_visible(page, PROMPT_SELECTORS) is not None:
            return
        sleep(1.0)
    raise RuntimeError("Suno 页面没有描述框：是不是没登录（ocreativeteen@gmail.com）？")


def download_clips(page, clips, dl_dir: str = "", status: Status = None, *, sleep=time.sleep,
                   now=time.monotonic) -> list:
    """t472u: 一个个下载；全部失败才抛错。返回「下载」文件夹里的路径（页面顺序）。"""
    paths, errors = [], []
    for clip in clips:
        try:
            paths.append(download_clip(page, clip, dl_dir, status, sleep=sleep, now=now))
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
            print(f"[suno_cdp] {exc}")
    if not paths:
        raise RuntimeError("Suno 的音频没有下载下来：" + "；".join(errors))
    _say(status, f"Suno 完成：{len(paths)} 个 mp3 在「下载」文件夹" + (f"（{len(errors)} 个没下载）" if errors else ""))
    return paths


def latest_on_page(page, want: int = EXPECT_CLIPS, status: Status = None, *, wait_s: float = LATEST_WAIT_S,
                   sleep=time.sleep, now=time.monotonic) -> list:
    """t480u「下载最新 2 个」：刷新标签、滚到顶部，按视觉顺序取最上面 want 个；没完成的等它完成（不往下拿旧的）。"""
    try:
        page.reload(wait_until="domcontentloaded", timeout=60_000)
    except Exception as exc:  # noqa: BLE001
        print(f"[suno_cdp] 刷新 Suno 标签失败，按当前列表：{exc}")
    deadline = now() + wait_s
    clips = wait_list_loaded(page, sleep=sleep, now=now)
    last_note = ""
    while True:
        done, pending = top_for_download(clips, want)
        if not pending:
            break
        if now() >= deadline:
            print(f"[suno_cdp] 等了 {wait_s:.0f} 秒，最上面还有 {len(pending)} 个没完成，只下已完成的")
            break
        note = "最上面的还在生成，等完成再下载：" + "、".join(
            f"{(c.get('title') or c['id'][:8])[:16]} {c.get('status') or '?'}" for c in pending)
        if note != last_note:
            _say(status, note)
            last_note = note
        sleep(GEN_POLL_S)
        clips = list_clips(page)
    if not done:
        raise RuntimeError("Suno 列表最上面没有已完成的 clip（还在生成 / 检查右边的 Filters）")
    return done


def generate_on_page(page, prompt: str, dest_dir: str = "", *, mode: str = DEFAULT_MODE, want: int = EXPECT_CLIPS,
                     status: Status = None, timeout_s: float = GEN_TIMEOUT_S, sleep=time.sleep,
                     now=time.monotonic, dl_dir: str = "", download_only: bool = False) -> list:
    """已经在 suno.com/create 的页面：选模式、贴提示、Create、等、下载。返回「下载」文件夹里的 mp3 路径（页面顺序）。
    dest_dir：下载存放的文件夹（空 = Windows「下载」）；download_only=True 不生成，直接下最上面 want 个完成的。"""
    mode = normalize_mode(mode)
    dl_dir = dl_dir or dest_dir or downloads_dir()
    if download_only:
        fresh = latest_on_page(page, want, status, sleep=sleep, now=now)
        _say(status, "只下载：" + "、".join(f"{(c.get('title') or c['id'][:8])[:24]}（{c['id'][:8]}）" for c in fresh))
        return download_clips(page, fresh, dl_dir, status, sleep=sleep, now=now)
    _wait_ready(page, sleep=sleep, now=now)
    select_mode(page, mode, status, sleep=sleep)
    _say(status, f"贴提示（{len(prompt)} 字，{MODE_LABELS[mode]}）…")
    fill_prompt(page, prompt, mode)
    before = [c["id"] for c in wait_list_loaded(page, sleep=sleep, now=now)]  # t480u: 列表加载稳定后再记基线
    _say(status, f"Create 前右边列表有 {len(before)} 个 clip（基线）")
    _say(status, "点 Create …")
    click_create(page, status)
    fresh = wait_new_clips(page, before, want, status, timeout_s=timeout_s, sleep=sleep, now=now)
    _say(status, f"Suno 生成好了 {len(fresh)} 个，开始下载 …")
    return download_clips(page, fresh, dl_dir, status, sleep=sleep, now=now)


def make_sounds(prompt: str, dest_dir: str = "", status: Status = None, *, mode: str = DEFAULT_MODE,
                want: int = EXPECT_CLIPS, timeout_s: float = GEN_TIMEOUT_S, download_only: bool = False) -> list:
    """llm_api 手动窗口 CLI自动（cli_kind="suno"）：连 9222 Chrome，在 Suno 生成并下载到 Windows「下载」文件夹
    （dest_dir 非空就下到那里）。download_only=True：不生成，直接下最上面 want 个。返回 mp3 路径列表。"""
    prompt = str(prompt or "").strip()
    if not prompt and not download_only:
        raise RuntimeError("提示词是空的")
    from utility import grok_cdp

    with grok_cdp.chrome_lock(status=status):
        port = grok_cdp.ensure_chrome(status)
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            page = _suno_page(browser, status, fresh=not download_only)  # t474u: 生成每次新开标签
            return generate_on_page(page, prompt, dest_dir or downloads_dir(), mode=mode, want=want, status=status,
                                    timeout_s=timeout_s, download_only=download_only)
