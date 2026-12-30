# -*- coding: utf-8 -*-
"""t527u: Suno Advanced-mode song generation over Chrome CDP (reuses utility.suno_cdp)."""
from __future__ import annotations

import time
from typing import Optional

from utility import suno_cdp
from utility.suno_cdp import (
    EXPECT_CLIPS,
    MODE_SONGS,
    PROMPT_SELECTORS,
    SET_PROMPT_JS,
    Status,
    TAB_LABELS,
    TAB_STATE_JS,
    _first_visible,
    _say,
    _suno_page,
    _tab,
    click_create,
    click_text,
    download_clips,
    downloads_dir,
    wait_list_loaded,
    wait_new_clips,
)

ADVANCED_LABELS = ("Advanced", "Custom", "高级", "自定义")
INSTRUMENTAL_LABELS = ("Instrumental", "纯音乐")
LYRICS_SELECTORS = (
    'div[role="textbox"][aria-label="Lyrics editor"][contenteditable="true"]',
    '[aria-label="Lyrics editor"][contenteditable="true"]',
    '.lyrics-editor-content[contenteditable="true"]',
    'textarea[aria-label="Lyrics"]',
    'textarea[placeholder*="lyrics" i]',
)
STYLES_SELECTORS = (
    'textarea[aria-label="Styles"]',
    'textarea[aria-label*="Style" i]',
    'textarea[placeholder*="style" i]',
)
TITLE_SELECTORS = (
    'input[placeholder="Song Title (Optional)"]',
    'input[placeholder*="Song Title" i]',
    'input[aria-label*="Title" i]',
)
SONG_GEN_TIMEOUT_S = 6 * 60


# ---------------- t527u: Advanced 模式生成完整歌曲（Lyrics + Styles + Title） ----------------

SET_INPUT_JS = r"""(args) => {
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  for (const sel of args.selectors) {
    for (const el of document.querySelectorAll(sel)) {
      if (!vis(el)) continue;
      try { el.scrollIntoView({block: 'center'}); } catch (_) {}
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      el.focus();
      setter.call(el, args.text);
      el.dispatchEvent(new Event('input', {bubbles: true}));
      el.dispatchEvent(new Event('change', {bubbles: true}));
      return el.value.length;
    }
  }
  return -1;
}"""

GET_INPUT_JS = r"""(selectors) => {
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  for (const sel of selectors) for (const el of document.querySelectorAll(sel)) if (vis(el)) return el.value;
  return null;
}"""

PAGE_STATE_JS = r"""() => {
  const txt = (document.body && document.body.innerText || '').slice(0, 6000);
  const low = txt.toLowerCase();
  const hasTabs = document.querySelectorAll('[role="tab"]').length > 0;
  const loginHint = !hasTabs && (/sign in|log in|continue with google|create an account/.test(low) || /sign-in|login/.test(location.href.toLowerCase()));
  const creditMatch = low.match(/insufficient credits|not enough credits|out of credits|no credits left|0 credits remaining|buy more credits/);
  return {hasTabs, loginHint, creditError: creditMatch ? creditMatch[0] : ''};
}"""


def _check_page_errors(page) -> None:
    try:
        st = page.evaluate(PAGE_STATE_JS) or {}
    except Exception:  # noqa: BLE001
        return
    if st.get("loginHint"):
        raise RuntimeError("Suno 尚未登录（ocreativeteen@gmail.com）：请先在 Chrome 里登录 suno.com 后再试。")
    if st.get("creditError"):
        raise RuntimeError(f"Suno 积分不足（{st['creditError']}），无法生成歌曲。")


def _wait_song_ready(page, timeout_s: float = 30.0, sleep=time.sleep, now=time.monotonic) -> None:
    deadline = now() + timeout_s
    all_sels = STYLES_SELECTORS + PROMPT_SELECTORS
    while now() < deadline:
        _check_page_errors(page)
        if _first_visible(page, all_sels) is not None:
            return
        if _tab(page, TAB_LABELS[MODE_SONGS]).get("found"):
            return
        sleep(1.0)
    _check_page_errors(page)
    raise RuntimeError("Suno 页面没有加载出创作界面：是不是没登录（ocreativeteen@gmail.com）？")


def select_advanced_mode(page, status: Status = None, sleep=time.sleep) -> None:
    """切到 Songs → Advanced（自定义歌词 + Styles + Title）。"""
    _say(status, "切换到 Suno Songs · Advanced 模式…")
    if not _tab(page, TAB_LABELS[MODE_SONGS]).get("selected"):
        click_text(page, TAB_LABELS[MODE_SONGS], roles=['[role="tab"]', "button"], exact=True)
        sleep(0.6)
    adv = _tab(page, ADVANCED_LABELS)
    if adv.get("found") and not adv.get("selected"):
        click_text(page, ADVANCED_LABELS, roles=['[role="tab"]', "button"], exact=True)
        sleep(0.8)
    for _ in range(12):
        if _first_visible(page, STYLES_SELECTORS) is not None:
            return
        sleep(0.4)
    _check_page_errors(page)
    raise RuntimeError("找不到 Suno Advanced 模式的 Styles 输入框，可能页面改版或未登录。")


def _set_instrumental_toggle(page, on: bool) -> bool:
    """如果页面上有 Instrumental 开关，按需切换；v6.1 Advanced 留空歌词即为纯音乐。"""
    for label in INSTRUMENTAL_LABELS:
        try:
            sw = page.get_by_role("switch", name=label).first
            if sw.count() and sw.is_visible():
                cur = sw.get_attribute("aria-checked") == "true"
                if cur != bool(on):
                    sw.click(timeout=3000)
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def _fill_lyrics(page, lyrics: str) -> tuple:
    """填 Lyrics（v6.1 是 contenteditable textbox，也兼容 textarea）。返回 (selector, 写入字符数)。"""
    text = str(lyrics or "")
    for sel in LYRICS_SELECTORS:
        try:
            loc = page.locator(sel).first
            if not loc.count() or not loc.is_visible():
                continue
            tag = (loc.evaluate("e => e.tagName") or "").upper()
            if tag == "TEXTAREA":
                n = page.evaluate(SET_PROMPT_JS, {"selectors": [sel], "text": text})
                if n >= 0:
                    return sel, int(n)
                continue
            loc.scroll_into_view_if_needed(timeout=3000)
            loc.click(timeout=3000)
            page.keyboard.press("Control+A")
            page.keyboard.press("Backspace")
            if text:
                page.keyboard.insert_text(text)
            got = (loc.inner_text() or "").strip()
            if text and not got:
                loc.fill(text)
                got = (loc.inner_text() or "").strip()
            return sel, len(got)
        except Exception:  # noqa: BLE001
            continue
    return "", -1


def fill_advanced_fields(page, *, style: str, lyrics: str = "", title: str = "",
                         instrumental: bool = False, status: Status = None) -> dict:
    """填充 Suno Advanced 的 Lyrics / Styles / Title。找不到关键框时抛清晰错误。"""
    style_clean = str(style or "").strip()[:1000]
    lyrics_clean = "" if instrumental else str(lyrics or "").strip()[:5000]
    title_clean = str(title or "").strip()[:100]

    inst_toggled = _set_instrumental_toggle(page, instrumental)

    _say(status, "填写歌词…" if lyrics_clean else "清空歌词（纯音乐）…")
    lyrics_sel, lyrics_len = _fill_lyrics(page, lyrics_clean)
    if lyrics_len < 0 and not instrumental:
        raise RuntimeError("找不到 Suno 的 Lyrics 输入框（div[aria-label='Lyrics editor']）。")

    _say(status, f"填写 Styles（{len(style_clean)} 字）…")
    style_sel = ""
    style_len = -1
    for sel in STYLES_SELECTORS:
        n = page.evaluate(SET_PROMPT_JS, {"selectors": [sel], "text": style_clean})
        if isinstance(n, int) and n >= 0:
            style_sel, style_len = sel, n
            break
    if style_len < 0:
        raise RuntimeError("找不到 Suno 的 Styles 输入框（textarea[aria-label='Styles']）。")

    title_sel = ""
    title_len = -1
    for sel in TITLE_SELECTORS:
        n = page.evaluate(SET_INPUT_JS, {"selectors": [sel], "text": title_clean})
        if isinstance(n, int) and n >= 0:
            title_sel, title_len = sel, n
            break

    return {
        "lyrics_len": lyrics_len,
        "style_len": style_len,
        "title_len": title_len,
        "title": title_clean,
        "instrumental": bool(instrumental),
        "instrumental_toggle": inst_toggled,
        "selectors": {
            "lyrics": lyrics_sel,
            "styles": style_sel,
            "title": title_sel,
        },
    }


def generate_song_on_page(page, *, style: str, lyrics: str = "", title: str = "",
                          instrumental: bool = False, dest_dir: str = "", want: int = EXPECT_CLIPS,
                          status: Status = None, timeout_s: float = SONG_GEN_TIMEOUT_S,
                          dry_run: bool = False, clear_after_dry_run: bool = False,
                          sleep=time.sleep, now=time.monotonic) -> dict:
    """在已打开的 suno.com/create 上用 Advanced 模式填表、生成并下载歌曲。

    dry_run=True 时只填表验证、不点 Create、不消耗积分；clear_after_dry_run=True 时填完清空。
    """
    dl_dir = dest_dir or downloads_dir()
    _wait_song_ready(page, sleep=sleep, now=now)
    select_advanced_mode(page, status, sleep=sleep)
    filled = fill_advanced_fields(
        page, style=style, lyrics=lyrics, title=title, instrumental=instrumental, status=status
    )
    if dry_run:
        if clear_after_dry_run:
            fill_advanced_fields(page, style="", lyrics="", title="", instrumental=True, status=None)
        return {"dry_run": True, "filled": filled, "clips": []}

    _check_page_errors(page)
    before = [c["id"] for c in wait_list_loaded(page, sleep=sleep, now=now)]
    _say(status, f"Create 前右边列表有 {len(before)} 个 clip（基线）")
    _say(status, "点 Create 开始生成歌曲…")
    click_create(page, status)
    sleep(1.5)
    _check_page_errors(page)
    fresh = wait_new_clips(page, before, want, status, timeout_s=timeout_s, sleep=sleep, now=now)
    _say(status, f"Suno 已生成 {len(fresh)} 首，开始下载 MP3…")
    paths = download_clips(page, fresh, dl_dir, status, sleep=sleep, now=now)
    clips_out = []
    for clip, path in zip(fresh, paths):
        cid = str(clip.get("id") or "").lower()
        clips_out.append({
            "id": cid,
            "url": f"https://suno.com/song/{cid}" if cid else "",
            "title": str(clip.get("title") or title or "").strip(),
            "duration": str(clip.get("duration") or "").strip(),
            "path": path,
        })
    return {"dry_run": False, "filled": filled, "clips": clips_out}


def make_song(*, style: str, lyrics: str = "", title: str = "", instrumental: bool = False,
              dest_dir: str = "", want: int = EXPECT_CLIPS, status: Status = None,
              timeout_s: float = SONG_GEN_TIMEOUT_S, dry_run: bool = False,
              clear_after_dry_run: bool = False) -> dict:
    """连接 9222 Chrome（ocreativeteen@gmail.com），在 suno.com/create Advanced 模式生成并下载歌曲。"""
    style = str(style or "").strip()
    if not style and not dry_run:
        raise RuntimeError("Suno 风格描述是空的，请先生成提示词和歌词。")
    from utility import grok_cdp

    with grok_cdp.chrome_lock(status=status):
        try:
            port = grok_cdp.ensure_chrome(status)
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"无法连接或启动 Chrome CDP（端口 {getattr(grok_cdp, 'CDP_PORT', 9222)}）：{exc}") from exc
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            try:
                browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            except Exception as exc:  # noqa: BLE001
                raise RuntimeError(f"无法连接 Chrome CDP（http://127.0.0.1:{port}）：{exc}") from exc
            page = _suno_page(browser, status, fresh=True)
            return generate_song_on_page(
                page, style=style, lyrics=lyrics, title=title, instrumental=instrumental,
                dest_dir=dest_dir or downloads_dir(), want=want, status=status,
                timeout_s=timeout_s, dry_run=dry_run, clear_after_dry_run=clear_after_dry_run,
            )
