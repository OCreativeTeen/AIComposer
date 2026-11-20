"""Gemini 网页图生图：和 Grok Imagine 同一条 Chrome（CDP 9222）。

贴图顺序：第一张是基础图，后面是人物参考图。再贴提示词并发送。
生成结束后，点结果图下面的「⋯」→「复制图片」，从剪贴板取回 PIL 图。

在工作线程里调用，不要在 Tk 主线程里调用。
"""
from __future__ import annotations
from utility.zh_convert import to_simplified as _to_simplified  # t210u

import hashlib
import os
import re
import time
from typing import Callable, Optional

from utility import grok_cdp

Status = Optional[Callable[[str], None]]
GEMINI_URL = "https://gemini.google.com/app"
MAX_IMAGES = 5
GEN_TIMEOUT_S = 240.0
TEXT_TIMEOUT_S = 180.0
# 对话里用的模型（模型选择按钮里的名字，按文字匹配）。.env GEMINI_MODEL 可改。
GEMINI_MODEL_DEFAULT = "3.8 Flash"


def gemini_model() -> str:
    return (os.environ.get("GEMINI_MODEL") or GEMINI_MODEL_DEFAULT).strip()

_COPY_NAME = re.compile(r"复制图片|複製圖片|Copy image", re.I)
_MORE_LABEL = re.compile(
    r"更多选项|更多操作|显示更多|^更多$|More options|More actions|^More$",
    re.I,
)


def _say(status: Status, msg: str) -> None:
    print(f"[gemini_cdp] {msg}")
    if status:
        try:
            status(msg)
        except Exception:
            pass


def _fingerprint(img) -> tuple:
    from PIL import Image

    if not isinstance(img, Image.Image):
        return ((0, 0), "")
    rgb = img.convert("RGB")
    small = rgb.resize((32, 32))
    return (rgb.size, hashlib.md5(small.tobytes()).hexdigest())


def _file_fingerprint(path: str):
    from PIL import Image

    try:
        with Image.open(path) as im:
            im.load()
            return _fingerprint(im)
    except Exception:
        return None


def _clipboard_image():
    from PIL import Image, ImageGrab

    try:
        clip = ImageGrab.grabclipboard()
    except Exception:
        return None
    if clip is None:
        return None
    try:
        if isinstance(clip, list):
            src = next((p for p in clip if isinstance(p, str) and p and os.path.isfile(p)), "")
            if not src:
                return None
            with Image.open(src) as opened:
                opened.load()
                return opened.copy()
        if not hasattr(clip, "copy"):
            return None
        clip.load()
        return clip.copy()
    except Exception:
        return None


def _mark_clipboard() -> None:
    try:
        import win32clipboard

        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText("gemini-image-pending")
        finally:
            win32clipboard.CloseClipboard()
    except Exception:
        pass


def _context_with_grok(browser):
    """用正在看 Grok 的那个窗口，不要开到另一个 Chrome。"""
    contexts = list(browser.contexts or [])
    for ctx in contexts:
        for pg in list(ctx.pages):
            try:
                if "grok.com" in (pg.url or ""):
                    return ctx, pg
            except Exception:
                continue
    if not contexts:
        return browser.new_context(), None
    ctx = max(contexts, key=lambda c: len(list(c.pages)))
    return ctx, None


def _page_ok(pg) -> bool:
    """标签还能用：没关、没崩、能跑脚本。"""
    try:
        if pg is None or pg.is_closed():
            return False
        pg.evaluate("() => 1")
        return True
    except Exception:
        return False


def _check_page(page) -> None:
    """等待循环里调用：标签被关掉 / 崩了就立刻报错，不要对着一个死标签一直等（还占着 Chrome 锁）。"""
    if not _page_ok(page):
        raise RuntimeError("Gemini 标签被关掉了（或崩溃了），这次任务停止。下次会重新打开 Gemini。")


def _connect_browser(p, port: int):
    return p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=30_000)


def _gemini_tab(browser, status: Status, want: str = "app"):
    """每次重新扫一遍标签，找能用的 Gemini 标签；没有就在同一个 Chrome 窗口里新开，再切到前台。
    want="app"：图片 / 文字用普通对话。/videos 标签不直接用，导航到 /app（或另开）。
    want="videos"：视频用 /videos（导航由 _fresh_videos_page 做）。"""
    from utility import chrome_account

    ctx, _grok_page = _context_with_grok(browser)
    chrome_account.ensure_known(browser, GEMINI_URL if want != "videos" else GEMINI_VIDEOS_URL, status)
    gem = []
    for pg in chrome_account.filter_pages(list(ctx.pages)):  # t129u: 只用当前账户的标签
        if not _page_ok(pg):
            continue
        try:
            href = str(pg.evaluate("() => location.href") or "")
        except Exception:
            continue
        if "gemini.google.com" in href:
            gem.append((pg, href))
    page = None
    if want == "videos":
        gem.sort(key=lambda t: 0 if "/videos" in t[1] else 1)
    else:
        gem.sort(key=lambda t: 1 if "/videos" in t[1] else 0)  # 不在 /videos 的优先
    if gem:
        page, href = gem[0]
        _say(status, f"使用已经打开的 Gemini 标签（{href}）…")
        if want == "app" and "/videos" in href:
            _say(status, "这个 Gemini 标签在视频页，换到普通对话 /app …")
            page.goto(GEMINI_URL, wait_until="domcontentloaded", timeout=60_000)
    else:
        _say(status, "没有可用的 Gemini 标签，新开一个 …")
        target = GEMINI_URL if want != "videos" else GEMINI_VIDEOS_URL
        page = chrome_account.new_page(browser, target, status)
        if page is None:
            page = ctx.new_page()
        if "gemini.google.com" not in (page.url or ""):
            page.goto(target, wait_until="domcontentloaded", timeout=60_000)
    try:
        page.bring_to_front()
    except Exception as exc:  # noqa: BLE001
        print(f"[gemini_cdp] bring_to_front failed: {exc}")
    return page


def _open_gemini(browser, status: Status):
    """图片 / 文字：普通对话 /app 的 Gemini 标签（见 _gemini_tab）。"""
    return _gemini_tab(browser, status, "app")


def _prompt_landed(text: str, prompt: str) -> bool:
    """Quill 会把换行拆成多个 <p>，innerText 比原文多空行。比的时候去掉空白。"""
    body = re.sub(r"\s+", "", text or "")
    want = re.sub(r"\s+", "", (prompt or "").strip())
    if len(want) < 6:
        return bool(want) and want in body
    return want[:30] in body


_COMPOSER_JS = """() => {
    const roots = [...document.querySelectorAll(
        'input-area-v2 rich-textarea .ql-editor, input-area-v2 .ql-editor[contenteditable="true"]'
    )];
    if (!roots.length) {
        const all = [...document.querySelectorAll('rich-textarea .ql-editor, div.ql-editor[contenteditable="true"]')];
        return all.length ? all[all.length - 1] : null;
    }
    return roots[roots.length - 1];
}"""


def _composer_text(page) -> str:
    """只读最下面那个输入框。发出去的那条消息也是 ql-editor，不能拿页面上的第一个。"""
    try:
        return page.evaluate(
            "() => { const el = (" + _COMPOSER_JS + ")(); return el ? (el.innerText || '') : ''; }"
        ) or ""
    except Exception:
        return ""


def _insert_prompt(page, prompt: str) -> bool:
    """写进 Gemini 的 Quill 输入框。只走页面内部，不点击、不按 Ctrl，避免键盘事件打进魔法工作台。"""
    try:
        ok = page.evaluate(
            """(text) => {
                const el = (""" + _COMPOSER_JS + """)();
                if (!el) return false;
                el.focus();
                const sel = window.getSelection();
                const range = document.createRange();
                range.selectNodeContents(el);
                sel.removeAllRanges();
                sel.addRange(range);
                document.execCommand('insertText', false, text);
                el.blur();
                const got = (el.innerText || '').replace(/\\s+/g, '');
                const want = String(text || '').trim().replace(/\\s+/g, '');
                return want.slice(0, 30).length > 0 && got.includes(want.slice(0, 30));
            }""",
            prompt,
        )
        return bool(ok)
    except Exception as exc:
        print(f"[gemini_cdp] insertText failed: {exc}")
        return False


def _send_prompt(page) -> None:
    clicked = page.evaluate(
        """() => {
            const labels = ['Send message', '发送消息', 'Send', '发送'];
            const buttons = [...document.querySelectorAll('button')];
            const btn = buttons.find((b) => {
                const label = b.getAttribute('aria-label') || '';
                return labels.some((name) => label === name || label.startsWith(name));
            });
            if (!btn || btn.disabled) return false;
            btn.click();
            return true;
        }"""
    )
    if not clicked:
        raise RuntimeError("Gemini 输入框里已经有提示词，但没有找到可点的发送按钮")


def _turn_sent(page, prompt: str) -> bool:
    """提示词已经出现在发出去的消息里，或者 Gemini 已经在生成。"""
    want = re.sub(r"\s+", "", (prompt or "").strip())[:30]
    try:
        return bool(page.evaluate(
            """(want) => {
                const norm = (t) => (t || '').replace(/\\s+/g, '');
                const sent = !!want && [...document.querySelectorAll('user-query')]
                    .some((q) => norm(q.innerText).includes(want));
                if (sent) return true;
                return !!document.querySelector(
                    'button[aria-label*="停止"], button[aria-label*="Stop" i], thinking-dots-animation, .thinking-dots'
                );
            }""",
            want,
        ))
    except Exception:
        return False


def _submit_prompt(page, prompt: str, status: Status) -> None:
    if not _insert_prompt(page, prompt):
        got = re.sub(r"\s+", " ", _composer_text(page)).strip()
        tail = f"（框里现在是：{got[:40]}）" if got else "（输入框是空的）"
        raise RuntimeError(f"提示词没能写进 Gemini 输入框{tail}")
    _say(status, "提示词已写入，发送 …")
    before = _composer_text(page)
    _send_prompt(page)
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        if _turn_sent(page, prompt):
            return
        now = re.sub(r"\s+", "", _composer_text(page))
        if len(now) < 12 or not _prompt_landed(now, prompt):
            return
        time.sleep(0.3)
    if _turn_sent(page, prompt):
        return
    if _prompt_landed(before, prompt) and _prompt_landed(_composer_text(page), prompt):
        raise RuntimeError("提示词已经在 Gemini 输入框里，但没有发出去。请在那个标签里按一次发送。")


def _new_chat(page) -> None:
    for sel in (
        'button[aria-label*="新对话"]',
        'a[aria-label*="新对话"]',
        'button[aria-label*="New chat" i]',
        'a[aria-label*="New chat" i]',
    ):
        loc = page.locator(sel)
        try:
            if loc.count() and loc.first.is_visible():
                loc.first.click(timeout=3000)
                time.sleep(0.8)
                return
        except Exception:
            continue
    try:
        page.goto(GEMINI_URL, wait_until="domcontentloaded", timeout=60_000)
        time.sleep(1.0)
    except Exception as exc:
        print(f"[gemini_cdp] new chat skipped: {exc}")


def _image_srcs(page) -> list:
    try:
        return page.evaluate(
            """() => [...document.querySelectorAll('img')].filter((img) => {
                const r = img.getBoundingClientRect();
                return r.width >= 64 && r.height >= 64;
            }).map((img) => (img.currentSrc || img.src || ''))"""
        ) or []
    except Exception:
        return []


_FILE_INPUT_SELECTORS = (
    'input[type="file"][accept*="image"]',
    'input[type="file"]',
)

_UPLOAD_MENU_BUTTONS = (
    'button[aria-label*="打开上传文件菜单"]',
    'button[aria-label*="Open upload file menu" i]',
    'button[aria-label*="上传文件菜单"]',
    'button[aria-label*="upload file menu" i]',
    'button[aria-label*="添加文件"]',
    'button[aria-label*="Add files" i]',
    'button[aria-label*="上传"]',
    'button[aria-label*="Upload" i]',
    'uploader button',
    'button:has(mat-icon[fonticon="add"])',
    'button:has(mat-icon[data-mat-icon-name="add"])',
    'button:has(mat-icon:text-is("add"))',
)

_UPLOAD_MENU_ITEMS = (
    '[role="menuitem"]:has-text("上传文件")',
    '[role="menuitem"]:has-text("Upload files")',
    '[role="menuitem"]:has-text("Upload file")',
    'button:has-text("上传文件")',
    'button:has-text("Upload files")',
    '[data-test-id*="local-image-file-uploader"]',
    '[data-test-id*="uploader"]',
)


def _image_input(page):
    """页面里任何 input[type=file]（隐藏的也算；Playwright 的 CSS 会穿进打开的 shadow root）。"""
    for sel in _FILE_INPUT_SELECTORS:
        loc = page.locator(sel)
        try:
            if loc.count() >= 1:
                return loc.first
        except Exception:
            continue
    return None


def _click_first_visible(page, selectors) -> str:
    for sel in selectors:
        loc = page.locator(sel)
        try:
            n = loc.count()
        except Exception:
            continue
        for i in range(min(n, 4)):
            item = loc.nth(i)
            try:
                if item.is_visible():
                    item.click(timeout=3000)
                    return sel
            except Exception:
                continue
    return ""


def _paste_files(page, paths: list) -> bool:
    """最后一招：在输入框上发一个带 File 的 paste 事件（DataTransfer）。"""
    import base64
    import mimetypes
    files = []
    for p in paths:
        with open(p, "rb") as fh:
            data = base64.b64encode(fh.read()).decode("ascii")
        files.append({"name": os.path.basename(p), "type": mimetypes.guess_type(str(p))[0] or "image/png", "b64": data})
    try:
        return bool(page.evaluate(
            """(files) => {
                const el = document.querySelector('rich-textarea .ql-editor')
                    || document.querySelector('div.ql-editor[contenteditable="true"]');
                if (!el) return false;
                const dt = new DataTransfer();
                for (const f of files) {
                    const bin = atob(f.b64);
                    const buf = new Uint8Array(bin.length);
                    for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
                    dt.items.add(new File([buf], f.name, {type: f.type}));
                }
                el.focus();
                const ev = new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true});
                el.dispatchEvent(ev);
                el.blur();
                return true;
            }""",
            files,
        ))
    except Exception as exc:
        print(f"[gemini_cdp] synthetic paste failed: {exc}")
        return False


def _file_name_shown(blob: str, path: str) -> bool:
    """Gemini 的文件卡片会把长文件名从中间截断，整段文件名对不上，头尾还在。"""
    name = os.path.basename(str(path))
    stem = os.path.splitext(name)[0]
    compact = re.sub(r"\s+", "", blob or "")
    if name and name in compact:
        return True
    if stem and stem in compact:
        return True
    head = stem[:10]
    tail = stem[-8:] if len(stem) > 12 else ""
    return bool(head and head in compact and (not tail or tail in compact))


def _attachments_landed(page, paths: list, before_images: int) -> bool:
    """输入框里已经能看到刚放进去的图或 PDF。PDF 不是缩略图，只认文件卡片。"""
    n = len(paths)
    if not n:
        return True
    now = _image_srcs(page)
    if (len(now) - before_images) >= n:
        return True
    try:
        chips = page.locator(
            'button[aria-label*="移除"], button[aria-label*="删除"], button[aria-label*="关闭附件"], '
            'button[aria-label*="Remove" i], button[aria-label*="取消"]'
        ).count()
    except Exception:
        chips = 0
    if chips >= n:
        return True
    try:
        blob = page.locator("body").inner_text(timeout=1000)
    except Exception:
        blob = ""
    pdfs = [p for p in paths if str(p).lower().endswith(".pdf")]
    if pdfs and len(pdfs) == n:
        try:
            previews = page.locator(
                'uploader-file-preview, .file-preview, [class*="file-preview"], [data-test-id*="file-preview"]'
            ).count()
        except Exception:
            previews = 0
        if previews >= n:
            return True
        # 卡片上写着 PDF，文件名从中间被截成两行，整名对不上。
        if not re.search(r"PDF", blob or "", re.I):
            return False
        return sum(1 for p in pdfs if _file_name_shown(blob, p)) >= n
    return sum(1 for p in paths if _file_name_shown(blob, p)) >= n


def _upload(page, paths: list, status: Status) -> None:
    files = [str(p) for p in paths]
    steps = []
    before_count = len(_image_srcs(page))
    if all(str(p).lower().endswith(".pdf") for p in files):  # t272: PDF 文件（场景生成：整份选中页的 PDF 一起发给 Gemini）
        _say(status, f"上传 PDF（{', '.join(os.path.basename(p) for p in files)}）…")
    else:
        _say(status, f"上传 {len(paths)} 张图（第 1 张是基础图，后面是人物参考）…")
    done = False
    # (a) 页面上已经有 file input：直接设文件（CDP DOM.setFileInputFiles）。
    target = _image_input(page)
    if target is not None:
        try:
            target.set_input_files(files, timeout=20_000)
            done = True
            steps.append("直接设置 file input：成功")
        except Exception as exc:
            steps.append(f"直接设置 file input 失败（{str(exc)[:60]}）")
    else:
        steps.append("页面上没有 file input")
    # (b) 点「+」打开上传菜单，再点「上传文件」，拦截文件对话框。
    if not done:
        btn = _click_first_visible(page, _UPLOAD_MENU_BUTTONS)
        if not btn:
            steps.append("找不到输入框左边的「+」上传菜单按钮")
        else:
            time.sleep(0.5)
            try:
                with page.expect_file_chooser(timeout=8_000) as fc:
                    item = _click_first_visible(page, _UPLOAD_MENU_ITEMS)
                    if not item:
                        raise RuntimeError("no menu item")
                fc.value.set_files(files)
                done = True
                steps.append("「+」→「上传文件」：成功")
            except Exception as exc:
                steps.append(f"「+」菜单里点「上传文件」没有弹出文件选择（{str(exc)[:60]}）")
                target = _image_input(page)
                if target is not None:
                    try:
                        target.set_input_files(files, timeout=20_000)
                        done = True
                        steps.append("菜单打开后出现的 file input：成功")
                    except Exception as exc2:
                        steps.append(f"菜单后的 file input 失败（{str(exc2)[:60]}）")
            if not done:
                try:
                    page.keyboard.press("Escape")
                except Exception:
                    pass
    # (c) 合成 paste 事件。
    if not done:
        if _paste_files(page, files):
            steps.append("已尝试合成粘贴")
            done = True
        else:
            steps.append("合成粘贴失败")
    print("[gemini_cdp] upload steps: " + " / ".join(steps))
    if not done:
        raise RuntimeError("Gemini 图片上传失败：" + "；".join(steps))
    before = before_count
    pdfs = all(str(p).lower().endswith(".pdf") for p in paths)
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        if _attachments_landed(page, paths, before):
            return
        time.sleep(0.4)
    what = "PDF" if pdfs else "图片"
    raise RuntimeError(f"{what}没有出现在 Gemini 输入框里，没有发送（上传步骤：" + "；".join(steps) + "）")


def _large_results(page) -> list:
    try:
        return page.evaluate(
            """() => [...document.querySelectorAll('img')]
              // 只要模型回复里的图；自己发出去的图（user-query 里）不算结果
              .filter((img) => !img.closest('user-query') && (img.closest('model-response') || !document.querySelector('model-response')))
              .map((img) => {
                const r = img.getBoundingClientRect();
                return {
                    src: img.currentSrc || img.src || '',
                    nw: img.naturalWidth || 0,
                    nh: img.naturalHeight || 0,
                    w: r.width,
                    h: r.height,
                    top: r.top,
                    bottom: r.bottom,
                };
            }).filter((x) => ((x.nw >= 200 && x.nh >= 200) || x.w >= 200) && x.w >= 120 && x.h >= 120)"""
        ) or []
    except Exception:
        return []


def _generating(page) -> bool:
    """还在生成：有「停止」按钮，或最后一条回复只有「Gemini 说」这样的抬头（思考中）。"""
    try:
        n = page.locator(
            'button[aria-label*="停止"], button[aria-label*="Stop" i], '
            'button.stop, [data-test-id*="stop"]'
        ).count()
        if n:
            return True
    except Exception:
        pass
    rows = _responses(page)
    return bool(rows) and not rows[-1]


def _wait_result(page, before_srcs: set, status: Status) -> dict:
    _say(status, "等待 Gemini 生成图片 …")
    started = time.monotonic()
    last_say = 0.0
    stable = None
    stable_n = 0
    while time.monotonic() - started < GEN_TIMEOUT_S:
        _check_page(page)
        fresh = [
            row for row in _large_results(page)
            if row.get("src") and row["src"] not in before_srcs
        ]
        if fresh and not _generating(page):
            pick = max(fresh, key=lambda row: (row.get("top") or 0, (row.get("nw") or 0) * (row.get("nh") or 0)))
            if stable and stable.get("src") == pick.get("src"):
                stable_n += 1
            else:
                stable = pick
                stable_n = 1
            if stable_n >= 2:
                return pick
        else:
            stable = None
            stable_n = 0
        elapsed = time.monotonic() - started
        if elapsed - last_say >= 20:
            _say(status, f"等待 Gemini 生成图片 … {int(elapsed)} 秒")
            last_say = elapsed
        time.sleep(1.5)
    raise RuntimeError(f"等了 {int(GEN_TIMEOUT_S)} 秒，Gemini 还没有新的结果图")


def _click_more(page, result: dict) -> None:
    top = float(result.get("top") or 0)
    bottom = float(result.get("bottom") or top)
    clicked = page.evaluate(
        """([top, bottom]) => {
            const buttons = [...document.querySelectorAll('button')];
            const hits = buttons.filter((b) => {
                const label = (b.getAttribute('aria-label') || '') + ' ' + (b.innerText || '');
                const icon = [...b.querySelectorAll('mat-icon, .google-symbols, span')]
                    .map((el) => (el.textContent || '').trim()).join(' ');
                if (!/更多选项|更多操作|显示更多|更多|More options|More actions|\\bMore\\b|more_vert/.test(label + ' ' + icon)) {
                    return false;
                }
                const r = b.getBoundingClientRect();
                return r.width > 8 && r.height > 8 && r.top >= bottom - 8 && r.top <= bottom + 90 && r.top >= top;
            });
            const btn = hits.sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top)[0];
            if (!btn) return false;
            btn.click();
            return true;
        }""",
        [top, bottom],
    )
    if clicked:
        return
    loc = page.locator("button")
    try:
        n = loc.count()
    except Exception:
        n = 0
    for i in range(n):
        btn = loc.nth(i)
        try:
            label = (btn.get_attribute("aria-label") or "") + " " + (btn.inner_text(timeout=300) or "")
        except Exception:
            continue
        if not _MORE_LABEL.search(label):
            continue
        box = btn.bounding_box()
        if not box:
            continue
        if bottom - 8 <= box["y"] <= bottom + 90:
            btn.click(timeout=3000)
            return
    raise RuntimeError("结果图下面没有找到「⋯」菜单")


def _click_copy(page) -> None:
    time.sleep(0.35)
    try:
        item = page.get_by_role("menuitem", name=_COPY_NAME)
        if item.count():
            item.first.click(timeout=3000)
            return
    except Exception:
        pass
    clicked = page.evaluate(
        """() => {
            const nodes = [...document.querySelectorAll('[role="menuitem"], [role="menuitemcheckbox"], button, a, span')];
            const hit = nodes.find((el) => /^\\s*(复制图片|複製圖片|Copy image)\\s*$/i.test((el.innerText || '').trim()));
            if (!hit) return false;
            (hit.closest('[role="menuitem"], button, a') || hit).click();
            return true;
        }"""
    )
    if not clicked:
        raise RuntimeError("菜单里没有「复制图片」")


def _click_direct_copy(page, src: str) -> bool:
    try:
        return bool(page.evaluate(
            """(src) => {
                const imgs = [...document.querySelectorAll('model-response img')];
                const img = imgs.find((i) => (i.currentSrc || i.src) === src) || imgs[imgs.length - 1];
                const resp = img ? img.closest('model-response') : null;
                if (!resp) return false;
                const btn = [...resp.querySelectorAll('button')].find((b) =>
                    /^(复制图片|複製圖片|Copy image)$/i.test((b.getAttribute('aria-label') || '').trim()));
                if (!btn) return false;
                btn.click();
                return true;
            }""",
            src,
        ))
    except Exception as exc:
        print(f"[gemini_cdp] direct copy failed: {exc}")
        return False


def _copy_result(page, result: dict, reject: set, status: Status):
    from PIL import Image

    _mark_clipboard()
    # 实测：结果图所在回复里直接有「复制图片」按钮（不在「⋯」菜单里）。先点它，没有再走菜单。
    if not _click_direct_copy(page, result.get("src") or ""):
        _click_more(page, result)
        _click_copy(page)
    _say(status, "已点「复制图片」，读取剪贴板 …")
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        img = _clipboard_image()
        if isinstance(img, Image.Image) and _fingerprint(img) not in reject:
            img.load()
            return img
        time.sleep(0.25)
    src = result.get("src") or ""
    if src.startswith("http"):
        _say(status, "剪贴板没有新图，改为下载结果地址 …")
        data = grok_cdp._fetch_image_bytes(page, page.context, src)
        img = Image.open(__import__("io").BytesIO(data))
        img.load()
        if _fingerprint(img) in reject:
            raise RuntimeError("拿到的仍是输入图，不是 Gemini 生成的结果")
        return img
    raise RuntimeError("「复制图片」之后剪贴板里没有新图片")


# ---------------------------------------------------------------------------
# 模型选择：输入框下面的模型按钮（显示当前模型，如「Flash」「3.8 Flash」），点开后按文字选。
# 找不到就只记一条警告，不让任务失败。
# ---------------------------------------------------------------------------
_MODEL_WORDS = r"Flash|Pro|Argon|Thinking|Ultra|Lite|快速|思考"

_MODEL_BUTTON_SELECTORS = (
    'button[data-test-id="bard-mode-menu-button"]',
    '[data-test-id="bard-mode-menu-button"] button',
    'button[aria-label*="模式选择"]',
    'button[aria-label*="选择模型"]',
    'button[aria-label*="mode picker" i]',
    'button[aria-label*="model" i]',
    'button[aria-haspopup="menu"]',
    'button[aria-haspopup="true"]',
)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def _find_model_button(page):
    """返回 (locator, 当前显示的文字)。只认文字里有模型名字的按钮，优先输入框附近的。"""
    word = re.compile(_MODEL_WORDS, re.I)
    for sel in _MODEL_BUTTON_SELECTORS:
        try:
            loc = page.locator(sel)
            n = min(loc.count(), 20)
        except Exception:
            continue
        for i in range(n):
            btn = loc.nth(i)
            try:
                if not btn.is_visible():
                    continue
                label = (btn.inner_text(timeout=500) or "") + " " + (btn.get_attribute("aria-label") or "")
            except Exception:
                continue
            if word.search(label) and not re.search(r"升级|Upgrade|试用|Try |订阅|Subscribe|Google AI", label, re.I):
                return btn, label
    return None, ""


def _model_shown(label: str, btn, model: str) -> bool:
    """按钮显示的是不是这个模型。按钮只写短名（实测：文字「Flash」，aria-label「打开模式选择器，当前模式为“Flash”」）：
    3.8 Flash → Flash，3.1 Pro → Pro。短名 = 去掉版本号；「Flash」不等于「Flash-Lite」。"""
    want = _norm(model)
    if want in _norm(label):
        return True
    short = re.sub(r"^[\d.]+\s*", "", want).strip()
    try:
        shown = _norm(btn.inner_text(timeout=500)) if btn is not None else ""
    except Exception:
        shown = ""
    return bool(short) and shown == short


def _click_model_item(page, model: str) -> bool:
    """菜单打开后点名字以 model 开头（或包含 model）的那一项。"""
    want = _norm(model)
    try:
        return bool(page.evaluate(
            """(want) => {
                const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
                const nodes = [...document.querySelectorAll(
                    '[role="menuitem"], [role="menuitemradio"], [role="option"], mat-option, .mat-mdc-menu-item, button')];
                const vis = nodes.filter((el) => { const r = el.getBoundingClientRect(); return r.width > 4 && r.height > 4; });
                const first = (el) => norm((el.innerText || '').split('\\n')[0]);
                let hit = vis.find((el) => first(el) === want)
                    || vis.find((el) => first(el).startsWith(want))
                    || vis.find((el) => norm(el.innerText).includes(want));
                if (!hit) return false;
                hit.click();
                return true;
            }""",
            want,
        ))
    except Exception as exc:
        print(f"[gemini_cdp] model item click failed: {exc}")
        return False


def _select_model(page, status: Status, model: str = "") -> bool:
    """把对话切到 model（默认 GEMINI_MODEL / 3.8 Flash）。已经是就跳过。失败只警告，返回 False。"""
    model = (model or gemini_model()).strip()
    if not model:
        return True
    try:
        btn, label = _find_model_button(page)
        if btn is None:
            _say(status, f"⚠ 没找到 Gemini 模型选择按钮，按当前模型继续（想要 {model}）")
            return False
        if _model_shown(label, btn, model):
            print(f"[gemini_cdp] model already {model}")
            return True
        btn.click(timeout=3000)
        time.sleep(0.6)
        if _click_model_item(page, model):
            time.sleep(0.8)
            _btn2, label2 = _find_model_button(page)
            if not label2 or _model_shown(label2, _btn2, model):
                _say(status, f"已选 Gemini 模型 {model}")
                return True
            _say(status, f"⚠ 点了 {model}，但按钮显示「{label2.strip()[:30]}」，继续")
            return False
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        _say(status, f"⚠ 模型菜单里没有「{model}」，按当前模型（{label.strip()[:30]}）继续")
        return False
    except Exception as exc:  # noqa: BLE001
        _say(status, f"⚠ 选 Gemini 模型时出错，按当前模型继续：{exc}")
        return False


# ---------------------------------------------------------------------------
# 文字回复
# ---------------------------------------------------------------------------
_RESPONSES_JS = """() => {
    const nodes = [...document.querySelectorAll('model-response')];
    const list = nodes.length ? nodes : [...document.querySelectorAll('message-content')];
    // 只有图、没有字的回复（出图结果）也算有内容
    return list.map((el) => {
        // 正文在 model-response-content 里；thinking-overlay（「正在创建您的图片」）不算回复
        const body = el.querySelector('model-response-content') || el;
        const busy = el.querySelector('thinking-dots-animation, .image-gen-shimmer-placeholder, .gem-shimmer-active');
        if (busy) return '';
        const txt = (body.innerText || '').trim();
        const img = [...body.querySelectorAll('img')].some((i) => (i.naturalWidth || 0) >= 200 && (i.naturalHeight || 0) >= 200);
        return img ? (txt + ' [image]').trim() : txt;
    });
}"""


_REPLY_HEADER = re.compile(r"^\s*(Gemini\s*(说|說|said|says)[:：]?)\s*", re.I)


def _responses(page) -> list:
    """每条模型回复的正文（去掉「Gemini 说」抬头）。思考中的那条是空字符串。"""
    try:
        rows = page.evaluate(_RESPONSES_JS) or []
    except Exception:
        return []
    return [_REPLY_HEADER.sub("", r or "").strip() for r in rows]


def _wait_idle(page, status: Status, timeout_s: float = TEXT_TIMEOUT_S) -> bool:
    """等上一条回复（文字或图）生成完，再发下一条。超时返回 False。"""
    started = time.monotonic()
    said = False
    while time.monotonic() - started < timeout_s:
        if not _generating(page):
            return True
        if not said:
            _say(status, "Gemini 还在回复上一条，等它结束 …")
            said = True
        time.sleep(1.0)
    return False


def _wait_text_reply(page, before_n: int, status: Status, timeout_s: float = TEXT_TIMEOUT_S) -> str:
    """等对话里多出一条模型回复，并且停止生成、文字稳定。返回这条回复的文字。"""
    started = time.monotonic()
    last, same, last_say = None, 0, 0.0
    while time.monotonic() - started < timeout_s:
        _check_page(page)
        rows = _responses(page)
        txt = rows[-1] if len(rows) > before_n else ""
        if txt and not _generating(page):
            if txt == last:
                same += 1
                if same >= 2:
                    return txt
            else:
                last, same = txt, 0
        elapsed = time.monotonic() - started
        if elapsed - last_say >= 20:
            _say(status, f"等待 Gemini 回复 … {int(elapsed)} 秒")
            last_say = elapsed
        time.sleep(1.0)
    if last:
        return last
    raise RuntimeError(f"等了 {int(timeout_s)} 秒，Gemini 没有文字回复（回复数 {len(_responses(page))}，之前 {before_n}）")


# ---------------------------------------------------------------------------
# 同一个对话里连续发多条：批量图片修改用
# ---------------------------------------------------------------------------
class GeminiSession:
    """在一个 worker 线程里用：

        with GeminiSession(status) as gs:
            gs.send_text("…", images=[portraits])   # 文字回复
            img = gs.make_image(prompt, [base])      # 同一对话里出图，取最新一张

    整段时间占着 chrome_lock，连接一直开着，不会每次新开对话（除非 new_chat / restart）。
    """

    def __init__(self, status: Status = None, model: str = ""):
        self.status = status
        self.model = model
        self._lock = None
        self._pw = None
        self.browser = None
        self.page = None

    def __enter__(self):
        self._lock = grok_cdp.chrome_lock(status=self.status)
        self._lock.__enter__()
        try:
            self._connect()
            self.new_chat()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def set_status(self, status: Status) -> None:
        self.status = status

    def _connect(self) -> None:
        from playwright.sync_api import sync_playwright

        _say(self.status, "连接和 Grok 同一个 Chrome …")
        port = grok_cdp.ensure_chrome(self.status)
        if self._pw is None:
            self._pw = sync_playwright().start()
        self.browser = self._pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=30_000)
        self.page = _open_gemini(self.browser, self.status)
        try:
            self.page.wait_for_load_state("domcontentloaded", timeout=30_000)
        except Exception:
            pass
        from cli.browser_tasks import is_login_page

        if is_login_page(self.page):
            raise RuntimeError("这个 Chrome 里的 Gemini 还没登录。请在刚打开的 Gemini 标签里登录后再试。")

    def _alive(self) -> bool:
        try:
            return bool(self.browser) and self.browser.is_connected() and _page_ok(self.page)
        except Exception:
            return False

    def new_chat(self) -> None:
        if not self._alive():
            self._connect()
        _say(self.status, "打开新的 Gemini 对话 …")
        _new_chat(self.page)
        _select_model(self.page, self.status, self.model)

    def restart(self) -> None:
        """对话坏了：重新连接（必要时）并开新对话。调用方要重新发开场（人物形象图）。"""
        if not self._alive():
            try:
                if self.browser:
                    self.browser.close()
            except Exception:
                pass
            self.browser = self.page = None
        self.new_chat()

    def _attach(self, images) -> list:
        paths = [p for p in (images or []) if isinstance(p, str) and os.path.isfile(p)]
        if len(paths) > MAX_IMAGES:
            raise RuntimeError(f"Gemini 一条消息最多 {MAX_IMAGES} 张图，现在有 {len(paths)} 张")
        if paths:
            _upload(self.page, paths, self.status)
        return paths

    def send_text(self, prompt: str, images=None, timeout_s: float = TEXT_TIMEOUT_S) -> str:
        """发一条文字（可带图），等文字回复，返回回复文字。"""
        prompt = (prompt or "").strip()
        if not prompt:
            raise RuntimeError("提示词是空的")
        if not _wait_idle(self.page, self.status):
            raise RuntimeError("发送前：Gemini 上一条回复一直没结束")
        before_n = len(_responses(self.page))
        self._attach(images)
        _submit_prompt(self.page, prompt, self.status)
        _say(self.status, "等待 Gemini 回复 …")
        return _wait_text_reply(self.page, before_n, self.status, timeout_s)

    def make_image(self, prompt: str, images=None, reject_paths=None):
        """在当前对话里发 图 + 提示词，等新的结果图（取最新一张），返回 PIL Image。"""
        prompt = _to_simplified(prompt)  # t210u: 送出前转简体
        prompt = (prompt or "").strip()
        if not prompt:
            raise RuntimeError("提示词是空的")
        if not _wait_idle(self.page, self.status):
            raise RuntimeError("发送前：Gemini 上一条回复一直没结束")
        known = set(_image_srcs(self.page)) | {r.get("src") for r in _large_results(self.page)}
        try:
            paths = self._attach(images)
        except Exception as exc:
            raise RuntimeError(f"上传基础图：{exc}") from exc
        known |= set(_image_srcs(self.page))
        reject = {fp for fp in (_file_fingerprint(p) for p in list(paths) + list(reject_paths or [])) if fp}
        try:
            _submit_prompt(self.page, prompt, self.status)
        except Exception as exc:
            raise RuntimeError(f"发送提示词：{exc}") from exc
        try:
            result = _wait_result(self.page, known, self.status)
        except Exception as exc:
            raise RuntimeError(f"等结果图：{exc}") from exc
        try:
            return _copy_result(self.page, result, reject, self.status)
        except Exception as exc:
            raise RuntimeError(f"取回结果图：{exc}") from exc

    def close(self) -> None:
        try:
            if self._pw is not None:
                self._pw.stop()
        except Exception:
            pass
        self._pw = None
        self.browser = self.page = None
        if self._lock is not None:
            try:
                self._lock.__exit__(None, None, None)
            except Exception:
                pass
            self._lock = None


SCENE_TEXT_TIMEOUT_S = 600.0


def ask_text(prompt: str, status: Status = None, timeout_s: float = SCENE_TEXT_TIMEOUT_S) -> str:
    """t119u: Gemini 网页（同一个 Chrome, CDP）文字问答：新对话 → 贴提示词 → 发送 → 等回复文字。
    和 grok_cdp.ask_text 对应；在工作线程里调用。"""
    prompt = (prompt or "").strip()
    if not prompt:
        raise RuntimeError("提示词是空的")
    with GeminiSession(status=status, model=gemini_model()) as gs:
        return gs.send_text(prompt, timeout_s=timeout_s)


def ask_text_with_file(prompt: str, file_path: str, status: Status = None,
                       timeout_s: float = SCENE_TEXT_TIMEOUT_S) -> str:
    """t272: Gemini 网页文字问答，带一个文件（场景生成的 PDF）：新对话 → 上传文件 → 贴提示词 → 发送 → 等回复文字。
    上传走和图片一样的路径（file input / 「+」菜单 / 合成粘贴）；文件没了或提示词是空的就报错，不发送。"""
    prompt = (prompt or "").strip()
    if not prompt:
        raise RuntimeError("提示词是空的")
    if not (isinstance(file_path, str) and os.path.isfile(file_path)):
        raise RuntimeError(f"要发给 Gemini 的文件不存在：{file_path}")
    with GeminiSession(status=status, model=gemini_model()) as gs:
        return gs.send_text(prompt, images=[file_path], timeout_s=timeout_s)


def make_image(prompt: str, image_path, status: Status = None, *, allow_text: bool = False):
    """贴基础图和人物参考图，再贴提示词。返回生成结果的 PIL Image。

    t280: ``allow_text=True`` 时可以一张输入图都没有（文生图，只贴提示词）。"""
    prompt = _to_simplified(prompt)  # t210u: 送出前转简体
    prompt = (prompt or "").strip()
    if not prompt:
        raise RuntimeError("提示词是空的")
    paths = [image_path] if isinstance(image_path, str) else [p for p in (image_path or []) if p]
    paths = [p for p in paths if isinstance(p, str) and os.path.isfile(p)]
    if not paths and not allow_text:
        raise RuntimeError("没有输入图片")
    if len(paths) > MAX_IMAGES:
        raise RuntimeError(f"Gemini 这次最多 {MAX_IMAGES} 张输入图，现在有 {len(paths)} 张")
    reject = {fp for fp in (_file_fingerprint(p) for p in paths) if fp}

    with grok_cdp.chrome_lock(status=status):
        _say(status, "连接和 Grok 同一个 Chrome …")
        port = grok_cdp.ensure_chrome(status)
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = _connect_browser(p, port)
            page = _open_gemini(browser, status)
            try:
                page.wait_for_load_state("domcontentloaded", timeout=30_000)
            except Exception:
                pass
            from cli.browser_tasks import is_login_page

            if is_login_page(page):
                raise RuntimeError("这个 Chrome 里的 Gemini 还没登录。请在刚打开的 Gemini 标签里登录后再试。")
            _say(status, "打开新的 Gemini 对话 …")
            _new_chat(page)
            _select_model(page, status)
            known = set(_image_srcs(page))
            if paths:
                _upload(page, paths, status)
            known |= set(_image_srcs(page))
            _say(status, "把提示词写进 Gemini 输入框 …")
            _submit_prompt(page, prompt, status)
            result = _wait_result(page, known, status)
            return _copy_result(page, result, reject, status)


# ---------------------------------------------------------------------------
# Gemini 视频（https://gemini.google.com/videos）：起始图 + 提示词 → mp4
# 实测选择器（2026-10-21，只读查看）：
#   视频 chip：toolbox-drawer 里 gem-button[data-test-id="deselect-drawer-item-gem-button"]，
#             button aria-label="取消选择“视频”"（在 /videos 页面默认已选）
#   画面方向：input-companion-chip 里 gem-button.input-companion-chip-button > button，
#             aria-label="宽高比，横向 (16:9)"，文字「横向」；点开是菜单（另一项「纵向」）
#   上传：「+」按钮 aria-label="上传和工具"（同图片修改的上传）
#   输入框占位「描述视频」；模型按钮同对话页 data-test-id="bard-mode-menu-button"
# 结果视频和下载按钮当时页面上还没有，按 <video>（模型回复里）和「下载」类按钮查。
# ---------------------------------------------------------------------------
GEMINI_VIDEOS_URL = "https://gemini.google.com/videos"
VIDEO_TIMEOUT_S = 600.0
_ORIENT_WORDS = {"landscape": ("横向", "16:9", "Landscape"), "portrait": ("纵向", "9:16", "Portrait")}


def orientation_for_size(video_size: str = "", width=None, height=None) -> str:
    """1920x1080 → landscape（横向），1080x1920 → portrait（纵向）。"""
    try:
        if video_size and "x" in str(video_size):
            width, height = (int(v) for v in str(video_size).lower().split("x", 1))
        w, h = int(width), int(height)
        return "portrait" if h > w else "landscape"
    except (TypeError, ValueError):
        return "landscape"


def _url_path(page) -> str:
    try:
        from urllib.parse import urlparse

        return (urlparse(page.url or "").path or "").rstrip("/") or "/"
    except Exception:
        return ""


def _video_input_ready(page) -> bool:
    try:
        return page.locator('input-area-v2 [contenteditable="true"]').count() > 0
    except Exception:
        return False


def _video_input_disabled(page) -> bool:
    """Gemini 自己把视频输入框禁用了：fieldset[disabled] / 输入框 contenteditable=false。
    实测（2026-10-22）：/videos 加载 1~2 秒后整块输入区被禁用，「文件上传」点了没反应、也不能输入，页面上没有提示文字。
    多半是这个账号今天的视频额度用完了，或者还有一个视频在生成。"""
    try:
        return bool(page.evaluate(
            """() => {
                const fs = document.querySelector('input-area-v2 fieldset');
                const ed = document.querySelector('input-area-v2 [contenteditable]');
                return !!((fs && fs.disabled) || (ed && ed.getAttribute('contenteditable') === 'false'));
            }"""
        ))
    except Exception:
        return False


def _upload_copy(path: str) -> str:
    """webp 之类先转成 PNG 再上传（视频页对 webp 不一定认）。"""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".png", ".jpg", ".jpeg"):
        return path
    try:
        from PIL import Image
        import tempfile

        out = os.path.join(tempfile.gettempdir(), "gemini_video_start_" + os.path.splitext(os.path.basename(path))[0] + ".png")
        Image.open(path).convert("RGB").save(out, "PNG")
        return out
    except Exception as exc:  # noqa: BLE001
        print(f"[gemini_cdp] 转 PNG 失败，用原图：{exc}")
        return path


def _open_videos_page(browser, status: Status):
    """视频：用 Tom 看得见的那个 Chrome 窗口里的 Gemini 标签（/videos 优先），没有或已关就新开；切到前台，任务完不关。"""
    return _gemini_tab(browser, status, "videos")


_VIDEO_PLACEHOLDER_JS = """() => {
    const re = /描述视频|描述你的视频|Describe (your )?video/i;
    const ed = document.querySelector('input-area-v2 [contenteditable], rich-textarea [contenteditable]');
    if (!ed) return false;
    const bits = [ed.getAttribute('data-placeholder'), ed.getAttribute('aria-label'), ed.getAttribute('placeholder')];
    for (const el of ed.querySelectorAll('[data-placeholder]')) bits.push(el.getAttribute('data-placeholder'));
    const wrap = ed.closest('rich-textarea') || ed.parentElement;
    if (wrap) bits.push(wrap.getAttribute('data-placeholder'), wrap.getAttribute('aria-label'));
    return bits.some((t) => re.test(t || ''));
}"""


def _video_placeholder_on(page) -> bool:
    """t131u: 输入框占位是「描述视频 / Describe your video」= 已经在视频模式。"""
    try:
        return bool(page.evaluate(_VIDEO_PLACEHOLDER_JS))
    except Exception:
        return False


def _video_chip_on(page) -> bool:
    try:
        if page.locator(
            'gem-button[data-test-id="deselect-drawer-item-gem-button"] button[aria-label*="视频"], '
            'gem-button[data-test-id="deselect-drawer-item-gem-button"] button[aria-label*="Video" i], '
            'button[aria-label*="取消选择"][aria-label*="视频"], button[aria-label*="Deselect" i][aria-label*="Video" i]'
        ).count() > 0:
            return True
    except Exception:
        pass
    return _video_placeholder_on(page)


def classify_gemini_url(url: str) -> str:
    """t136u: 'videos'（/videos）、'new_chat'（/app）、'conversation'（/app/<id>）、'other'。纯函数，可离线测。"""
    try:
        from urllib.parse import urlparse

        u = urlparse(url or "")
        if "gemini.google.com" not in (u.netloc or ""):
            return "other"
        path = (u.path or "").rstrip("/") or "/"
    except Exception:
        return "other"
    if path == "/videos":
        return "videos"
    if path == "/app":
        return "new_chat"
    if re.fullmatch(r"/app/[0-9a-zA-Z_-]{6,}", path):
        return "conversation"
    return "other"


def _videos_path_ok(page, allow_conversation: bool = False) -> bool:
    """t131u: /videos 现在会跳到 /app（新对话）。/videos 或没有对话 id 的 /app 都算视频页；/app/<id>（旧对话）不算，
    t136u: 同一对话里自动重发时 allow_conversation=True，/app/<id> 也算。"""
    try:
        kind = classify_gemini_url(_live_url(page))
    except Exception:
        kind = "other"
    return kind in ("videos", "new_chat") or (allow_conversation and kind == "conversation")


def _dismiss_popups(page) -> None:
    """t131u: 关掉页面里的菜单 / 对话框（Esc）。Chrome 的下载气泡是浏览器界面不在页面里，
    CDP 的鼠标 / 键盘事件直接发给页面，它挡不住自动操作；Esc 顺便也会让它收起。"""
    try:
        page.bring_to_front()
    except Exception:
        pass
    for _ in range(2):
        try:
            page.keyboard.press("Escape")
        except Exception:
            break
        time.sleep(0.2)


def _select_video_chip(page) -> bool:
    """「视频」没选上时用真实鼠标点输入框下面的「视频」按钮（不用 JS click）。
    选上的样子（实测）：gem-button[data-test-id="deselect-drawer-item-gem-button"] 里 aria-label「取消选择“视频”」。"""
    if _video_chip_on(page):
        return True
    try:
        cand = page.locator('input-area-v2 button, toolbox-drawer button').filter(has_text=re.compile(r"^\s*视频\s*$"))
        for k in range(cand.count()):
            btn = cand.nth(k)
            if "取消选择" in (btn.get_attribute("aria-label") or "") or not btn.is_visible():
                continue
            _mouse_click(page, btn)
            time.sleep(1.5)
            break
    except Exception as exc:
        print(f"[gemini_cdp] 点「视频」失败：{exc}")
    return _video_chip_on(page)

def _orientation_button(page):
    for sel in (
        'input-companion-chip button[aria-label*="宽高比"]',
        'input-companion-chip button[aria-label*="aspect" i]',
        'gem-button.input-companion-chip-button button',
        'input-companion-chip button',
    ):
        try:
            loc = page.locator(sel)
            if loc.count() and loc.first.is_visible():
                return loc.first
        except Exception:
            continue
    return None


def _set_orientation(page, orientation: str, status: Status) -> bool:
    """把方向 chip 设成 横向 / 纵向。找不到只警告。"""
    want = _ORIENT_WORDS.get(orientation, _ORIENT_WORDS["landscape"])
    try:
        btn = _orientation_button(page)
        if btn is None:
            _say(status, "⚠ 没找到 横向/纵向 选择，按页面当前方向继续")
            return False
        label = (btn.get_attribute("aria-label") or "") + " " + (btn.inner_text(timeout=500) or "")
        if any(w.lower() in label.lower() for w in want):
            return True
        btn.click(timeout=3000)
        time.sleep(0.6)
        clicked = page.evaluate(
            """(words) => {
                const nodes = [...document.querySelectorAll('[role="menuitem"], [role="menuitemradio"], [role="option"], .mat-mdc-menu-item')];
                const vis = nodes.filter((el) => { const r = el.getBoundingClientRect(); return r.width > 4 && r.height > 4; });
                const hit = vis.find((el) => words.some((w) => (el.innerText || '').includes(w)));
                if (!hit) return false;
                hit.click();
                return true;
            }""",
            list(want),
        )
        if not clicked:
            try:
                page.keyboard.press("Escape")
            except Exception:
                pass
            _say(status, f"⚠ 方向菜单里没有「{want[0]}」，按页面当前方向继续")
            return False
        time.sleep(0.6)
        btn2 = _orientation_button(page)
        label2 = (btn2.get_attribute("aria-label") or "") if btn2 is not None else ""
        ok = any(w.lower() in label2.lower() for w in want) or not label2
        _say(status, f"画面方向：{want[0]}" if ok else f"⚠ 点了「{want[0]}」，按钮显示「{label2[:30]}」")
        return ok
    except Exception as exc:  # noqa: BLE001
        _say(status, f"⚠ 设画面方向时出错，按页面当前方向继续：{exc}")
        return False


_VIDEO_STATE_JS = """() => {
    const resp = [...document.querySelectorAll('model-response')];
    const last = resp[resp.length - 1] || null;
    const vids = [...document.querySelectorAll('model-response video')].map((v) => ({
        src: v.currentSrc || v.src || (v.querySelector('source') || {}).src || '',
        w: v.videoWidth || 0, h: v.videoHeight || 0,
    })).filter((v) => v.src);
    const busy = !!(last && last.querySelector('thinking-dots-animation, .image-gen-shimmer-placeholder, .gem-shimmer-active'));
    const body = last ? (last.querySelector('model-response-content') || last) : null;
    return { n: resp.length, vids, busy, text: body ? (body.innerText || '').trim().slice(0, 300) : '' };
}"""


def _video_state(page) -> dict:
    try:
        return page.evaluate(_VIDEO_STATE_JS) or {}
    except Exception:
        return {}


# t134u/t135u: Gemini 有时不出视频、回一句「我只是一个语言模型……帮不上忙」；在同一个对话里重新上传图、贴提示词、发送。
VIDEO_MAX_AUTO_RETRIES = 3
VIDEO_TEXT_ONLY_S = 20.0  # 回复结束、只有文字、没有视频 / 进度，持续这么久就当没成功
_REFUSAL_RE = re.compile(
    r"只是一个语言模型|只是一個語言模型|语言模型|語言模型|帮不上忙|幫不上忙|不具备|不具備|无法|無法|没法|沒法|"
    r"做不到|提供这方面的帮助|提供這方面的幫助|"
    r"(I'?m|I am) (just|only) a language model|as a language model|I can'?t help|I cannot help|I can'?t assist|"
    r"I'?m not able to|I am not able to|I'?m unable to|I can'?t (create|generate|make|do that)",
    re.I,
)


def _is_refusal(text: str) -> bool:
    return bool(_REFUSAL_RE.search(text or ""))


def _resp_count(page) -> int:
    try:
        return page.locator("model-response").count()
    except Exception:
        return 0


_LAST_UQ_JS = """() => {
    const uq = [...document.querySelectorAll('user-query')];
    const last = uq[uq.length - 1];
    if (!last) return { n: 0, img: false, text: '' };
    return { n: uq.length, img: !!last.querySelector('img'), text: (last.innerText || '').replace(/\\s+/g, '').slice(0, 200) };
}"""


def _last_user_turn(page) -> dict:
    try:
        return page.evaluate(_LAST_UQ_JS) or {"n": 0}
    except Exception:
        return {"n": _user_query_count(page), "img": False, "text": ""}


def resubmit_verified(before_uq: int, after: dict, prompt: str) -> tuple:
    """t137u: 纯函数（可离线测）：重发算数 = 用户消息数正好 +1，最后一条里有图，且有提示词开头。返回 (ok, 原因)。"""
    n = int(after.get("n") or 0)
    if n != before_uq + 1:
        return False, f"用户消息数 {before_uq} → {n}（应 +1）"
    if not after.get("img"):
        return False, "新的用户消息里没有图"
    want = _re_ws.sub("", (prompt or "").strip())[:30]
    if want and want not in (after.get("text") or ""):
        return False, "新的用户消息里没有提示词"
    return True, "ok"


_re_ws = re.compile(r"\s+")


def _clear_composer_attachments(page) -> None:
    """上次没发出去的附件先删掉，免得重复上传。"""
    for _ in range(6):
        try:
            loc = page.locator(_ATTACH_CLOSE)
            if not loc.count():
                return
            _mouse_click(page, loc.first)
            time.sleep(0.6)
        except Exception:
            return


def _resubmit_video(page, image_path: str, prompt: str, status: Status, k: int, orientation: str = ""):
    """t137u: 只在同一个对话里完整重发：选上「视频」→ 删掉残留附件 → 重新上传起始图（等缩略图）→ 贴原提示词 →
    点发送 → 核实：用户消息数 +1、最后一条有图和提示词。不开新对话、不换标签。
    返回 (page, 发送前回复数, ok, 原因)。没核实到 ok=False（调用方算一次失败的重试）。"""
    prompt = _to_simplified(prompt)  # t210u: 送出前转简体
    url = _live_url(page)
    uq0 = _user_query_count(page)
    n0 = _resp_count(page)
    log = {"url": url, "uq_before": uq0, "upload": False, "send": ""}

    def _fail(why: str):
        log["why"] = why
        log["uq_after"] = _user_query_count(page)
        print(f"[gemini_cdp] 自动重试{k} 失败 {log}")
        _say(status, f"自动重试 {k}/{VIDEO_MAX_AUTO_RETRIES} 没发出去：{why}")
        return page, n0, False, why

    _say(status, f"自动重试 {k}/{VIDEO_MAX_AUTO_RETRIES}（重新上传图片和提示词）…")
    print(f"[gemini_cdp] 自动重试{k} 开始 url={url} kind={classify_gemini_url(url)} 用户消息={uq0} 回复={n0}")
    try:
        page.bring_to_front()
        _dismiss_popups(page)
        if not _select_video_chip(page):
            return _fail("「视频」选不上")
        _clear_composer_attachments(page)
        _video_upload(page, image_path, status, allow_conversation=True)
        log["upload"] = _attached(page)
        if not log["upload"]:
            return _fail("图没进输入框")
        if not _type_prompt_real(page, prompt):
            return _fail("提示词没写进输入框")
        time.sleep(2.5)
        if not _select_video_chip(page):
            return _fail("发送前「视频」被取消")
        _pre_send_check(page, prompt, f"自动重试{k}发送前", True)
        if _user_query_count(page) != uq0:
            return _fail("发送前用户消息数就变了")
        log["send"] = _click_video_send(page)
    except RuntimeError as exc:
        return _fail(str(exc))
    deadline = time.monotonic() + 60.0
    last = {}
    while time.monotonic() < deadline:
        last = _last_user_turn(page)
        if int(last.get("n") or 0) > uq0:
            time.sleep(1.5)  # 等图 / 字渲染完
            last = _last_user_turn(page)
            break
        time.sleep(0.5)
    ok, why = resubmit_verified(uq0, last, prompt)
    log["uq_after"] = int(last.get("n") or 0)
    if not ok:
        return _fail(f"点了发送但没核实到新消息（{why}）")
    print(f"[gemini_cdp] 自动重试{k} 已发出并核实 {log}")
    _say(status, f"自动重试 {k}/{VIDEO_MAX_AUTO_RETRIES}：已重新提交（核实到新消息），等 Gemini …")
    return page, n0, True, "ok"


def _wait_video(page, before: dict, status: Status, timeout_s: float = VIDEO_TIMEOUT_S, resubmit=None) -> str:
    """等新的 <video>（src 不在 before 里），返回 src。回复结束却只有文字（拒绝等）时调用 resubmit(page, k)
    在同一对话里完整重发，最多 VIDEO_MAX_AUTO_RETRIES 次；之后报出那段文字。"""
    old = {v.get("src") for v in before.get("vids") or []}
    base_n = before.get("n", 0)  # 只看这之后的新回复，旧回复（含已处理的拒绝）不算
    retries = 0  # 尝试次数（含没发出去的）
    verified = 0  # 真正发出去并核实的次数
    fails = []
    started = time.monotonic()
    last_say, text_since = 0.0, None
    while time.monotonic() - started < timeout_s:
        _check_page(page)
        st = _video_state(page)
        fresh = [v for v in st.get("vids") or [] if v.get("src") and v["src"] not in old]
        if fresh and not st.get("busy") and not _generating(page):
            return fresh[-1]["src"]
        done_text = (st.get("n", 0) > base_n and not st.get("busy") and not _generating(page)
                     and st.get("text") and not fresh and not re.search(r"正在生成视频|Generating (your )?video", st.get("text") or "", re.I))
        if done_text:
            text_since = text_since or time.monotonic()
            refusal = _is_refusal(st.get("text") or "")
            if refusal or time.monotonic() - text_since > VIDEO_TEXT_ONLY_S:
                reply = (st.get("text") or "")[:200]
                print(f"[gemini_cdp] 视频没出、只有文字（{'拒绝' if refusal else '超时'}）回复数={st.get('n')} base_n={base_n}：{reply!r}")
                old |= {v.get("src") for v in st.get("vids") or []}
                ok = False
                while resubmit is not None and retries < VIDEO_MAX_AUTO_RETRIES and not ok:
                    retries += 1
                    got = resubmit(page, retries)
                    page = got[0] or page
                    ok = bool(got[2])
                    if ok:
                        verified += 1
                        base_n = int(got[1])  # 发送前的回复数：旧回复（含刚才的拒绝）都不算
                    else:
                        fails.append(f"第{retries}次：{got[3]}")
                if not ok:
                    raise RuntimeError(
                        f"Gemini 没有出视频（拒绝 / 只回文字）。自动重试 {retries} 次，真正发出去并核实的 {verified} 次"
                        + (f"（没发出去：{'；'.join(fails)}）" if fails else "")
                        + f"。回复：{reply}"
                    )
                print(f"[gemini_cdp] stage=等视频（重试{retries}后，已核实 {verified} 次） url={_live_url(page)} base_n={base_n}")
                text_since = None
                time.sleep(3.0)
                continue
        else:
            text_since = None
        elapsed = time.monotonic() - started
        if elapsed - last_say >= 30:
            _say(status, f"等待 Gemini 生成视频 … {int(elapsed)} 秒（最多 {int(timeout_s)} 秒）")
            last_say = elapsed
        time.sleep(2.0)
    raise RuntimeError(f"等了 {int(timeout_s)} 秒，Gemini 还没有生成视频")


def _unique_gemini_video_path(dest_dir: str) -> str:
    os.makedirs(dest_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    path = os.path.join(dest_dir, f"gemini_video_{stamp}.mp4")
    n = 2
    while os.path.exists(path):
        path = os.path.join(dest_dir, f"gemini_video_{stamp}_{n}.mp4")
        n += 1
    return path


def _save_gemini_video(page, src: str, dest_dir: str, status: Status) -> str:
    import base64

    path = _unique_gemini_video_path(dest_dir)
    data = b""
    try:
        _say(status, "下载生成的视频 …")
        data = base64.b64decode(page.evaluate(grok_cdp.FETCH_AS_B64_JS, src))
    except Exception as exc:
        print(f"[gemini_cdp] in-page video fetch failed ({exc})")
    if len(data) > 10_000:
        with open(path, "wb") as f:
            f.write(data)
        return path
    _say(status, "用「下载」按钮保存视频 …")
    with page.expect_download(timeout=180_000) as dl_info:
        clicked = page.evaluate(
            """() => {
                const resp = [...document.querySelectorAll('model-response')].pop();
                if (!resp) return false;
                const btn = [...resp.querySelectorAll('button')].find((b) =>
                    /下载|Download/i.test((b.getAttribute('aria-label') || '') + ' ' + (b.innerText || '')));
                if (!btn) return false;
                btn.click();
                return true;
            }"""
        )
        if not clicked:
            raise RuntimeError("没找到视频的「下载」按钮，视频地址也取不到")
    dl_info.value.save_as(path)
    return path


def _on_videos(page) -> bool:
    try:
        return _videos_path_ok(page) and _video_chip_on(page)
    except Exception:
        return False


def _ensure_videos_page(page, status: Status, step: str) -> None:
    """确认在 /videos 且输入框里有「视频」chip；不在就 goto，再不行点侧栏「视频」。都不行立即报错。"""
    for how in ("check", "goto", "sidebar"):
        if how == "goto":
            _say(status, f"{step}：不在视频页（{page.url}），重新打开 /videos …")
            try:
                page.goto(GEMINI_VIDEOS_URL, wait_until="domcontentloaded", timeout=60_000)
            except Exception as exc:
                print(f"[gemini_cdp] goto /videos failed: {exc}")
        elif how == "sidebar":
            _say(status, f"{step}：点侧栏「视频」…")
            try:
                link = page.locator('a[href="/videos"], a[href$="/videos"]')
                if link.count():
                    link.first.click(timeout=5000)
            except Exception as exc:
                print(f"[gemini_cdp] sidebar 视频 click failed: {exc}")
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            if _on_videos(page):
                return
            if _videos_path_ok(page) and _select_video_chip(page):
                return
            time.sleep(0.5)
    raise RuntimeError(f"{step}：打不开 Gemini 视频页（现在是 {page.url}，没有选上「视频」）")


def _user_query_count(page) -> int:
    try:
        return page.locator("user-query").count()
    except Exception:
        return 0


_VIDEO_SEND_SELECTORS = (
    # 实测（/videos，写了字以后才出现）：input-area-v2 里 gem-button.send-button > button[aria-label="发送"]
    'input-area-v2 gem-button.send-button button',
    'input-area-v2 .send-button button',
    'input-area-v2 button[aria-label="发送"]',
    'input-area-v2 button[aria-label="Send" i]',
    'input-area-v2 button[aria-label="Send message" i]',
)


_MIC_BUTTON = 'input-area-v2 .speech_dictation_mic_button button, input-area-v2 button[aria-label*="语音输入"]'


def _click_video_send(page) -> str:
    """只点发送箭头：输入框空时右边是麦克风（语音输入），有图 / 字后才变成向上箭头 gem-button.send-button「发送」。
    等箭头出现且可点，用真实鼠标点它。不按 Enter（可能当成普通对话发出去），也绝不点麦克风。"""
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        for sel in _VIDEO_SEND_SELECTORS:
            try:
                loc = page.locator(sel)
                if not (loc.count() and loc.first.is_visible() and loc.first.is_enabled()):
                    continue
                label = loc.first.get_attribute("aria-label") or ""
                if "语音" in label or "mic" in label.lower():
                    continue
                if not _video_chip_on(page):
                    raise RuntimeError("发送前：「视频」被取消了，没有发送")
                _mouse_click(page, loc)
                return "鼠标点发送箭头"
            except RuntimeError:
                raise
            except Exception:
                continue
        time.sleep(0.5)
    mic = 0
    try:
        mic = page.locator(_MIC_BUTTON).count()
    except Exception:
        pass
    raise RuntimeError("发送：15 秒内没出现发送箭头" + ("（右边还是麦克风，说明图 / 提示词没进输入框）" if mic else "") + "，没有发送")


def _video_job_started(page, before_uq: int, before_resp: int, start_url: str) -> bool:
    """成功的样子（Tom 手动实测）：地址变成 /app/<id> 对话，里面有这条消息（图 + 提示词），
    回复「正在生成视频…」，之后出现 generated-video。光是 /app（没有 id）= 没提交。"""
    if not re.search(r"/app/[0-9a-f]{6,}", _live_url(page)):
        return False
    if _user_query_count(page) > before_uq:
        return True
    try:
        if page.locator("model-response").count() > before_resp:
            return True
        return _video_generating_announced(page)
    except Exception:
        return False


def _video_generating_announced(page) -> bool:
    """「正在生成视频…」：实测出现在回复里，也由 Angular 的 aria 播报区 div.cdk-live-announcer-element 播出。只读。"""
    try:
        return bool(page.evaluate(
            """() => [...document.querySelectorAll('div.cdk-live-announcer-element, model-response')]
                .some((e) => /正在生成视频|Generating (your )?video/i.test(e.textContent || ''))"""
        ))
    except Exception:
        return False


_ATTACH_CLOSE = 'input-area-v2 button[aria-label*="关闭附件"], input-area-v2 button[aria-label*="Remove" i]'


def _attached(page) -> bool:
    """输入框里有附件，而且缩略图已经加载完（img.complete）。"""
    try:
        return bool(page.evaluate(
            """(sel) => {
                const btns = document.querySelectorAll(sel);
                if (!btns.length) return false;
                const imgs = [...document.querySelectorAll('input-area-v2 img.gem-attachment-style-img, input-area-v2 img[alt="attachment"]')];
                return imgs.every((im) => im.complete && im.naturalWidth > 0);
            }""",
            _ATTACH_CLOSE,
        ))
    except Exception:
        return False


def _video_mode_ok(page) -> bool:
    """视频模式：只认 https://gemini.google.com/videos，且「视频」选上、视频输入框在。
    /app 里选「制作视频」虽然输入框看着一样，实测会被当成普通对话（回「我只是一个语言模型」），不用。"""
    return _videos_path_ok(page) and _video_chip_on(page) and _video_input_ready(page)  # t131u: /videos 会跳到 /app


def _pre_send_check(page, prompt: str, step: str, allow_conversation: bool = False) -> None:
    """发送前最后一刻确认三件事：视频模式、起始图在输入框里（加载完）、提示词在输入框里。缺哪个补哪个，补不上就不发。"""
    print(f"[gemini_cdp] stage={step} url={_live_url(page)} in_chat={allow_conversation}")
    if not _videos_path_ok(page, allow_conversation):
        raise RuntimeError(f"{step}：不在 Gemini 视频页 / 新对话（现在 {page.url}），没有发送")
    if not _select_video_chip(page):
        raise RuntimeError(f"{step}：「视频」工具没有选上（{page.url}），没有发送")
    deadline = time.monotonic() + 15.0
    while not _attached(page) and time.monotonic() < deadline:
        time.sleep(0.5)
    if not _attached(page):
        raise RuntimeError(f"{step}：起始图不在输入框里（或还没加载完）（{page.url}），没有发送")
    if not _prompt_landed(_composer_text(page), prompt):
        if not _type_prompt_real(page, prompt):
            got = re.sub(r"\s+", " ", _composer_text(page)).strip()
            raise RuntimeError(f"{step}：提示词没在输入框里（框里：{got[:40] or '空'}），没有发送")
    time.sleep(3.0)  # 「视频」确认选上后再等一会儿，让视频模式在页面里生效（Tom：别着急）
    if not _video_chip_on(page):
        raise RuntimeError(f"{step}：「视频」没有保持选中（{page.url}），没有发送")
    if not (_video_mode_ok(page) or (allow_conversation and _video_chip_on(page) and _video_input_ready(page))):
        raise RuntimeError(f"{step}：不在视频模式（{page.url}，「视频」{'已选' if _video_chip_on(page) else '没选'}），没有发送")


def _send_video_prompt(page, prompt: str, status: Status, already_typed: bool = False,
                       allow_conversation: bool = False) -> None:
    """只在 /videos 发送：发送前确认（视频模式 + 起始图 + 提示词），点视频输入框里的发送，确认视频任务开始。
    发送后落到 /app 新对话或普通对话（没有视频任务）就直接报错，绝不在对话页补发。"""
    prompt = _to_simplified(prompt)  # t210u: 送出前转简体
    if not already_typed:
        _type_prompt_real(page, prompt)
    _pre_send_check(page, prompt, "发送前", allow_conversation)
    before_uq = _user_query_count(page)
    try:
        before_resp = page.locator("model-response").count()
    except Exception:
        before_resp = 0
    start_url = page.url or ""
    how = _click_video_send(page)
    _say(status, f"已发送（{how}，{start_url}），等几秒让 Gemini 处理（不碰页面）…")
    # 发送后只做只读检查：不点、不写、不跳页、不刷新、不切前台。先静等几秒（Tom：别着急）。
    time.sleep(5.0)
    # 实测：点发送后输入框马上清空，但页面可能在 /videos 停留几分钟才跳到 /app/<id>。
    # 第一步（≤60 秒）：输入框清空（没字、没附件）或已到 /app/<id> 有我们的消息 = 已提交。
    deadline = time.monotonic() + 60.0
    submitted = ""
    while time.monotonic() < deadline:
        url = page.url or ""
        url = _live_url(page)
        if _video_job_started(page, before_uq, before_resp, start_url) or _find_video_chat(page, prompt, before_uq)[0] is not None:
            submitted = "chat"
            break
        if re.search(r"/app/?$", url) and _user_query_count(page) == 0 and time.monotonic() > deadline - 54.0:
            raise RuntimeError(f"发送：点了「{how}」后页面跳到了空的新对话 {url}，视频没有提交（不补发）")
        if _video_generating_announced(page):
            submitted = "chat"
            break
        if _videos_path_ok(page, allow_conversation) and _composer_cleared(page):
            submitted = "cleared"
            break
        time.sleep(0.5)
    if submitted == "chat":
        found, _why = _find_video_chat(page, prompt, before_uq)
        return found or page
    if not submitted:
        raise RuntimeError(f"发送：点了「{how}」，60 秒内输入框没清空、也没有进入视频对话（页面 {page.url}），没有补发")
    _say(status, f"已提交（{'输入框已清空' if submitted == 'cleared' else page.url}），等页面进入视频对话 …")
    # 第二步（≤5 分钟）：在所有 Gemini 标签里只读地找「视频对话」（地址用 location.href，不信 page.url），
    # 找到就返回那个标签，交给等视频 / 下载。实测（t72）：Gemini 已到 /app/<id> 且视频做好，page.url 还是 /videos。
    deadline = time.monotonic() + 300.0
    last_say = time.monotonic()
    while time.monotonic() < deadline:
        if not _page_ok(page) and not any(_page_ok(x) for x in _gemini_pages(page)[1:]):
            raise RuntimeError("已提交，但 Gemini 标签被关掉了：请在 Gemini 里查看，下载后按「确定」继续")
        found, why = _find_video_chat(page, prompt, before_uq)
        if found is not None:
            print(f"[gemini_cdp] video job started via {how}; {why}; url={_live_url(found)}")
            return found
        url = _live_url(page)
        if re.search(r"/app/?$", url) and _user_query_count(page) == 0 and not _composer_cleared(page):
            raise RuntimeError(f"发送：页面跳到了空的新对话 {url}，视频没有提交（不补发）")
        if time.monotonic() - last_say >= 30:
            _say(status, f"已提交，页面还在 {url}，等它进入视频对话 …")
            last_say = time.monotonic()
        time.sleep(1.0)
    raise RuntimeError(f"发送：已提交，但 5 分钟内在所有 Gemini 标签里都没找到这个视频对话（{_live_url(page)}）；请在 Gemini 里查看")


def _live_url(page) -> str:
    """当前真实地址：读 location.href（SPA pushState 后 page.url 可能没更新）。读不到才用 page.url。"""
    try:
        return str(page.evaluate("() => location.href") or "")
    except Exception:
        return page.url or ""


def _gemini_pages(page) -> list:
    """同一个浏览器里所有 Gemini 标签，原来那个排第一。"""
    pages = [page]
    try:
        for ctx in page.context.browser.contexts:
            for pg in ctx.pages:
                if pg is not page and "gemini.google.com" in _live_url(pg):
                    pages.append(pg)
    except Exception:
        pass
    return pages


_CHAT_SIGNS_JS = """(want) => {
    const norm = (t) => (t || '').replace(/\\s+/g, '');
    const uq = [...document.querySelectorAll('user-query')];
    return {
        uq: uq.length,
        mine: !!want && uq.some((q) => norm(q.innerText).includes(want)),
        resp: document.querySelectorAll('model-response').length,
        gen: [...document.querySelectorAll('div.cdk-live-announcer-element, model-response')]
            .some((e) => /正在生成视频|Generating (your )?video/i.test(e.textContent || '')),
        video: document.querySelectorAll('model-response generated-video, model-response video-player video').length,
    };
}"""


def _find_video_chat(page, prompt: str, before_uq: int):
    """只读：哪个 Gemini 标签已经是我们的视频对话。返回 (page, 原因) 或 (None, "")。
    算数的：地址 /app/<id>；或（不管地址）我们的提示词在 user-query 里 / 有 model-response / 「正在生成视频」/ 有 generated-video。"""
    want = re.sub(r"\s+", "", (prompt or "").strip())[:30]
    for pg in _gemini_pages(page):
        url = _live_url(pg)
        try:
            sig = pg.evaluate(_CHAT_SIGNS_JS, want) or {}
        except Exception:
            continue
        if sig.get("video") or sig.get("gen") or sig.get("mine"):
            return pg, f"页面信号 {sig}"
        if re.search(r"/app/[0-9a-f]{6,}", url) and (sig.get("uq", 0) > (before_uq if pg is page else 0) or sig.get("resp")):
            return pg, f"地址 {url}"
    return None, ""


def _composer_cleared(page) -> bool:
    """输入框空了：没有文字、没有附件。"""
    try:
        if page.locator(_ATTACH_CLOSE).count():
            return False
    except Exception:
        return False
    return not re.sub(r"\s+", "", _composer_text(page) or "")


def _fresh_videos_page(page, status: Status, step: str):
    """切到前台、关弹出 → 打开视频页，确认是视频页（/videos 或新对话 /app）、视频输入框在、「视频」选上。
    t131u：第 1 次 goto /videos；第 2 次开新对话 /app 再选「视频」；第 3 次新开一个 Gemini 标签（同一账户），
    成功后关掉旧标签。返回可用的 page（可能是新标签）。不就绪就报「打开视频页：…（实际网址）」。"""
    last = ""
    orig = page
    for attempt in range(1, 4):
        _dismiss_popups(page)
        try:
            if attempt == 3:
                from utility import chrome_account

                _say(status, f"{step}：新开一个 Gemini 标签重试 …")
                browser = page.context.browser
                newp = chrome_account.new_page(browser, GEMINI_URL, status) if browser else None
                if newp is None:
                    newp = page.context.new_page()
                page = newp
                _dismiss_popups(page)
            target = GEMINI_VIDEOS_URL if attempt == 1 else GEMINI_URL
            if attempt < 3 or "gemini.google.com" not in (page.url or ""):
                page.goto(target, wait_until="domcontentloaded", timeout=60_000)
            _say(status, f"{step}：已打开 {page.url}")
        except Exception as exc:
            last = f"第{attempt}次加载失败（网址 {page.url}）：{exc}"
            _say(status, f"{step}：{last}")
            continue
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            if (_videos_path_ok(page) and _video_input_ready(page)
                    and (_video_chip_on(page) or _select_video_chip(page))):
                time.sleep(3.0)  # Gemini 加载后 1~2 秒才决定禁不禁用输入框
                if _video_input_disabled(page):
                    raise RuntimeError(
                        f"打开视频页：Gemini 把视频输入框禁用了（{page.url}，不能输入也不能上传，页面没给原因）。"
                        "多半是今天的视频额度用完了，或者还有一个视频在生成；请在这个标签里手动试试能不能输入。"
                    )
                _say(status, f"{step}：视频页就绪（{page.url}）")
                if page is not orig:
                    try:
                        orig.close()  # 旧标签（同一账户、我们自己的 Gemini 标签）
                    except Exception:
                        pass
                return page
            time.sleep(0.7)
        last = (f"第{attempt}次：实际网址 {page.url}，路径 {_url_path(page)}，"
                f"视频输入框{'在' if _video_input_ready(page) else '不在'}，「视频」{'已选' if _video_chip_on(page) else '没选上'}")
        _say(status, f"{step}：视频页没就绪（{last}），换个方式重试 …")
    raise RuntimeError(f"打开视频页：{step}，试了 3 次（视频页 / 新对话 / 新标签）仍不是可用的 Gemini 视频页（{last}）")


def _os_clipboard_image(path: str) -> None:
    """把图片放到 Windows 系统剪贴板（CF_DIB），和在资源管理器 / 画图里复制图片一样。"""
    import io

    import win32clipboard
    from PIL import Image

    with Image.open(path) as im:
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "BMP")
    data = buf.getvalue()[14:]  # 去掉 BMP 文件头 = DIB
    for _ in range(10):
        try:
            win32clipboard.OpenClipboard()
            break
        except Exception:
            time.sleep(0.2)
    else:
        raise RuntimeError("打不开系统剪贴板")
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32clipboard.CF_DIB, data)
    finally:
        win32clipboard.CloseClipboard()


def _mouse_click(page, locator) -> None:
    """真实鼠标点击：移动到元素中心再按下（不用 JS click / dispatchEvent）。"""
    loc = locator.first
    loc.scroll_into_view_if_needed(timeout=3000)
    box = loc.bounding_box(timeout=3000)
    if not box:
        raise RuntimeError("元素没有位置（不可见）")
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.click(x, y)


_VIDEO_EDITOR = 'input-area-v2 rich-textarea .ql-editor'


def _type_prompt_real(page, prompt: str) -> bool:
    """像人一样写提示词：鼠标点输入框 → Ctrl+A / Delete 清掉 → keyboard.insert_text。
    旧的 _insert_prompt 用 execCommand + blur 直接改 DOM，Angular 不一定知道有字，发送时草稿是空的。"""
    try:
        page.bring_to_front()
        _mouse_click(page, page.locator(_VIDEO_EDITOR))
        if _prompt_landed(_composer_text(page), prompt):
            return True  # 已经在框里，别再写一遍（实测重复写会让提示词出现两次）
        page.keyboard.press("Control+A")
        page.keyboard.press("Delete")  # 只清文字；附件在编辑框外面，不受影响
        page.keyboard.insert_text(prompt)
        time.sleep(0.6)
    except Exception as exc:
        print(f"[gemini_cdp] type prompt failed: {exc}")
        return False
    return _prompt_landed(_composer_text(page), prompt)


def _video_upload(page, path: str, status: Status, allow_conversation: bool = False) -> None:
    """视频页上传起始图，模仿人手：PNG 放进系统剪贴板 → 鼠标点视频输入框 → 真实 Ctrl+V；
    不行再用输入框里的「文件上传」（真实文件选择框）。不用合成 paste 事件。"""
    print(f"[gemini_cdp] stage=上传前 url={_live_url(page)} kind={classify_gemini_url(_live_url(page))} in_chat={allow_conversation}")
    if not _videos_path_ok(page, allow_conversation) or not _video_input_ready(page):
        raise RuntimeError(f"上传起始图：上传前不在视频页 / 可用对话（实际网址 {_live_url(page)}）")
    if _video_input_disabled(page):
        raise RuntimeError(f"上传起始图：Gemini 视频输入框是禁用的（{page.url}），多半是视频额度用完或另一个视频在生成")
    path = _upload_copy(path)
    _say(status, f"上传起始图 …（{page.url}）")
    page.bring_to_front()
    try:
        _os_clipboard_image(path)
        _mouse_click(page, page.locator(_VIDEO_EDITOR))
        page.keyboard.press("Control+V")
        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            if _attached(page):
                time.sleep(2.5)  # 缩略图出来后再等一会儿，让上传真正完成
                return
            time.sleep(0.5)
    except Exception as exc:
        print(f"[gemini_cdp] clipboard Ctrl+V failed: {exc}")
    try:
        btn = page.locator('input-area-v2 button[aria-label="文件上传"], input-area-v2 button[aria-label*="Upload file" i]')
        if btn.count():
            with page.expect_file_chooser(timeout=10_000) as fc:
                _mouse_click(page, btn)
            fc.value.set_files([path])
            deadline = time.monotonic() + 25.0
            while time.monotonic() < deadline:
                if _attached(page):
                    time.sleep(2.5)  # 缩略图出来后再等一会儿，让上传真正完成
                    return
                time.sleep(0.5)
    except Exception as exc:
        print(f"[gemini_cdp] 文件上传 button failed: {exc}")
    raise RuntimeError(f"上传起始图：Ctrl+V 和「文件上传」都没能把图放进视频输入框（网址 {page.url}）")


def make_video(prompt: str, image_path: str, dest_dir: str, status: Status = None, *,
               orientation: str = "landscape", model: str = "") -> str:
    """Gemini 视频：/videos 页，选模型、设 横向/纵向、贴起始图、贴提示词、发送，等 mp4 下载到 dest_dir。返回路径。"""
    try:  # t244: 最重要的禁字幕行必须是第一行（发送前最后一道保障）
        from config_prompt import ensure_video_no_subtitle_first_line
        prompt = ensure_video_no_subtitle_first_line(prompt)
    except Exception as _e:  # noqa: BLE001
        print(f"[Gemini Video] 禁字幕第一行注入跳过：{_e}")
    prompt = _to_simplified(prompt)  # t210u: 送出前转简体
    prompt = (prompt or "").strip()
    if not prompt:
        raise RuntimeError("提示词是空的")
    if not (image_path and os.path.isfile(image_path)):
        raise RuntimeError("生成视频需要一张起始图")
    try:  # 只用调用方给的这张图（场景当前的 clip 图），不另外找
        from PIL import Image

        with Image.open(image_path) as _im:
            _say(status, f"起始图：{os.path.basename(image_path)}（{_im.size[0]}x{_im.size[1]}，方向 {orientation}）")
    except Exception:
        _say(status, f"起始图：{os.path.basename(image_path)}")
    if not dest_dir:
        raise RuntimeError("没有给视频的保存目录")
    with grok_cdp.chrome_lock(status=status):
        _say(status, "连接和 Grok 同一个 Chrome …")
        port = grok_cdp.ensure_chrome(status)
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = _connect_browser(p, port)
            page = _open_videos_page(browser, status)
            try:
                from cli.browser_tasks import is_login_page

                if is_login_page(page):
                    raise RuntimeError("这个 Chrome 里的 Gemini 还没登录。请在 Gemini 标签里登录后再试。")
                page = _fresh_videos_page(page, status, "打开视频页") or page
                _select_model(page, status, model)
                _set_orientation(page, orientation, status)
                last_err = None
                for attempt in range(1, 4):  # 发送前页面离开视频页 → 整页刷新重来（最多再试 2 次）
                    if attempt > 1:
                        _say(status, f"发送前页面不在视频模式（{last_err}），刷新视频页重来（第{attempt}次）…")
                        page = _fresh_videos_page(page, status, "重新打开视频页") or page
                        _set_orientation(page, orientation, status)
                    else:
                        page = _fresh_videos_page(page, status, "上传前刷新视频页") or page
                        _set_orientation(page, orientation, status)
                    print(f"[gemini_cdp] stage=第{attempt}次准备 url={_live_url(page)}")
                    try:
                        _video_upload(page, image_path, status)
                    except RuntimeError as exc:
                        if "上传前不在视频页" not in str(exc):
                            raise
                        last_err = str(exc)  # t136u: 停在旧对话 /app/<id> 等 → 走恢复梯子（视频页 / 新对话 / 新标签）
                        continue
                    if not _type_prompt_real(page, prompt):
                        got = re.sub(r"\s+", " ", _composer_text(page)).strip()
                        raise RuntimeError(f"写提示词：没能写进输入框（框里：{got[:40] or '空'}）")
                    time.sleep(2.5)  # 写完提示词静等一会儿再检查 / 发送
                    if not _videos_path_ok(page):
                        last_err = f"页面到了 {page.url}"
                        continue
                    if not _select_video_chip(page):
                        last_err = "「视频」被取消"
                        continue
                    break
                else:
                    raise RuntimeError(f"发送前：刷新 3 次后仍不在视频模式（{last_err}），没有发送")
                before = _video_state(page)
                sent_at = time.monotonic()
                page = _send_video_prompt(page, prompt, status, already_typed=True) or page
                left = max(60.0, VIDEO_TIMEOUT_S - (time.monotonic() - sent_at))  # 发送起总共 10 分钟
                try:
                    src = _wait_video(
                        page, {"n": 0, "vids": before.get("vids") or []}, status, timeout_s=left,
                        resubmit=lambda pg, k: _resubmit_video(pg, image_path, prompt, status, k, orientation),
                    )
                except RuntimeError as exc:
                    if "没有出视频" in str(exc):
                        raise RuntimeError(
                            f"{exc}\n（Gemini 当成普通对话回答了，没有生成视频。可按「重试」，或请在 Gemini 视频页手动贴图和提示词、"
                            "点发送箭头；视频下载到「下载」文件夹后，回到这个窗口按「确定」继续。）"
                        ) from exc
                    raise
                path = _save_gemini_video(page, src, dest_dir, status)
                _say(status, f"视频已保存：{os.path.basename(path)}")
                return path
            finally:
                # 不关标签：留在前台让 Tom 看到结果 / 出错时的页面（下次任务会复用并刷新它）
                try:
                    print(f"[gemini_cdp] 视频标签停在 {page.url}")
                except Exception:
                    pass
