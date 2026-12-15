"""Grok in Chrome over CDP, for the manual LLM window's "CLI自动" button.

Text:  grok.com chat -> paste prompt -> submit -> wait -> copy last response.
Image: grok.com/imagine -> attach image + prompt -> submit -> wait -> fetch output image.

Chrome connection reuses ``cli.browser_tasks`` (same approach as the CLI):
connect over CDP on port 9222. When nothing answers on 9222 we launch Chrome
the way the user does by hand:

    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"
        --remote-debugging-port=9222
        --user-data-dir="%LOCALAPPDATA%\\HermesChromeCDP"

That user-data-dir already holds the logged-in Grok profile (see CHROME_PROFILES_JSON in .env);
we reuse it as is and never create or switch profiles here.

Everything here is blocking; call it from a worker thread, never the Tk thread.
Grok's DOM changes often: all selectors live in the constants below.
"""
from __future__ import annotations
from utility.zh_convert import to_simplified as _to_simplified  # t210u

import base64
import io
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Callable, Optional

import config

CDP_PORT = int(getattr(config, "GROK_CDP_PORT", 9222) or 9222)
CHROME_EXE = (getattr(config, "CHROME_EXE", "") or "").strip() or r"C:\Program Files\Google\Chrome\Application\chrome.exe"
# The logged-in Grok profile lives in this user-data-dir (HermesChromeCDP).
CHROME_USER_DATA_DIR = (getattr(config, "CHROME_CDP_USER_DATA_DIR", "") or "").strip() or os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local"), "HermesChromeCDP"
)
CHROME_LAUNCH_WAIT_S = 30.0

GROK_CHAT_URL = "https://grok.com/"
GROK_IMAGINE_URL = "https://grok.com/imagine"

# ---- grok.com chat selectors (tried in order) ----
# Chat input: ProseMirror contenteditable inside the chat-input box; older builds used a textarea.
CHAT_INPUT_SELECTORS = (
    'div[data-testid="chat-input"] div[contenteditable="true"]',
    'form div.ProseMirror[contenteditable="true"]',
    '[contenteditable="true"][aria-label]',
    'form textarea',
    'textarea',
)
# Send button (blue up arrow). Enter key is the fallback.
CHAT_SUBMIT_SELECTORS = (
    'button[data-testid="chat-submit"]',
    'button[type="submit"]',
    'button[aria-label="Submit"]',
    'button[aria-label="提交"]',
    'button[aria-label="Send"]',
    'button[aria-label="发送"]',
)
# Visible while Grok is still streaming the answer.
CHAT_STOP_SELECTORS = (
    'button[aria-label="Stop model response"]',
    'button[aria-label*="Stop"]',
    'button[aria-label*="停止"]',
)
# Every chat turn is a div[id^="response-"]. The user's turn has class items-end and an
# "Edit" button; Grok's turn has items-start. Grok's answer text lives in
# .response-content-markdown (the "worked for 8s" thinking header sits outside it).
CHAT_TURN_SEL = 'div[id^="response-"]'
CHAT_REPLY_TEXT_SEL = '.response-content-markdown'
# Copy button in the action row under Grok's reply (copy / link / like / dislike /
# regenerate / more). The user's own message has a plain "复制"/"Copy" button, so the
# reply's labels are matched first and the search is scoped to the reply's own turn.
CHAT_REPLY_COPY_LABELS = ("复制响应", "Copy response", "Copy", "复制")
CHAT_REPLY_JS = """() => {
  const textOf = (el) => ((el && (el.innerText || el.textContent)) || '').trim();
  const pack = (el, count) => {
    if (!el) return {count: 0, id: '', text: ''};
    const md = el.querySelectorAll ? el.querySelectorAll('.response-content-markdown') : [];
    let text = '';
    if (md && md.length) text = [...md].map(textOf).filter(Boolean).join('\\n');
    if (!text) {
      const bub = (el.querySelector && (el.querySelector('.message-bubble') || el.querySelector('pre'))) || el;
      const clone = bub.cloneNode(true);
      clone.querySelectorAll('.thinking-container, button').forEach((e) => e.remove());
      text = textOf(clone);
    }
    const host = (el.closest && el.closest('[id]')) || el;
    return {count: count || 1, id: (host && host.id) || el.id || '', text: text.trim()};
  };
  // 用户自己的话是 items-end。不再因为回答里也有 Edit 按钮就把回答丢掉。
  const turns = [...document.querySelectorAll('div[id^="response-"]')].filter((r) =>
    !/(^|\\s)items-end(\\s|$)/.test(String(r.className)));
  if (turns.length) {
    const got = pack(turns[turns.length - 1], turns.length);
    if (got.text) return got;
  }
  const composer = document.querySelector('[data-testid="chat-input"]');
  const blocks = [...document.querySelectorAll('.response-content-markdown, .message-bubble')].filter((e) => {
    if (composer && composer.contains(e)) return false;
    const r = e.getBoundingClientRect();
    return r.width > 8 && r.height > 8;
  });
  if (blocks.length) {
    const got = pack(blocks[blocks.length - 1], blocks.length);
    if (got.text) return got;
  }
  // grok.com/bot 的纯文本回答不一定套在 response- 里。说话人结果是一行一个「编号: 人」。
  let best = null;
  for (const el of document.querySelectorAll('div, pre, p')) {
    if (composer && composer.contains(el)) continue;
    const t = textOf(el);
    if (!t || t.length > 20000) continue;
    const lines = t.split(/\\n/).map((s) => s.trim()).filter(Boolean);
    if (lines.length < 5) continue;
    const hits = lines.filter((l) => /^\\d+\\s*[:：]\\s*[1-4]\\s*$/.test(l)).length;
    if (hits < lines.length * 0.7) continue;
    if (!best || t.length < best.length) best = t;
  }
  if (best) return {count: 1, id: '', text: best};
  return {count: 0, id: '', text: ''};
}"""
# Logged-out grok.com: shows 登录/注册 and a "sign up to continue" card instead of answering.
LOGGED_OUT_JS = """() => {
  const t = (document.body && document.body.innerText) || '';
  if (/注册以无缝继续|Sign up to continue|Sign in to continue/i.test(t)) return true;
  return [...document.querySelectorAll('a[href*="sign-in"], a[href*="/login"], a[href*="accounts.x.ai"]')]
    .some((a) => a.getBoundingClientRect().width > 0);
}"""
CHAT_TIMEOUT_S = 10 * 60
CHAT_STABLE_POLLS = 3          # text unchanged this many polls in a row (and no stop button) = done
CHAT_POLL_S = 1.5

# ---- grok.com/imagine ----
# Composer, file input and submit come from cli.browser_tasks (GROK_EDITOR_SEL, GROK_FILE_INPUT_SEL,
# _GROK_FIND_SUBMIT_BUTTON_JS ...). Output image = biggest <img> outside the composer that was not
# there before submit.
IMAGINE_OUTPUT_IMAGES_JS = """() => {
  const composer = document.querySelector('[data-testid="chat-input"]');
  return [...document.querySelectorAll('img')].filter((img) => {
    if (!img.src || (composer && composer.contains(img))) return false;
    const r = img.getBoundingClientRect();
    return r.width > 120 && r.height > 120 && img.complete && img.naturalWidth > 0;
  }).sort((a, b) => {
    const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
    return rb.width * rb.height - ra.width * ra.height;
  }).map((img) => img.currentSrc || img.src);
}"""
FETCH_AS_B64_JS = """async (src) => {
  const r = await fetch(src, {credentials: 'include'});
  if (!r.ok) throw new Error('HTTP ' + r.status);
  const buf = new Uint8Array(await r.arrayBuffer());
  let s = '';
  for (let i = 0; i < buf.length; i += 0x8000) s += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
  return btoa(s);
}"""
IMAGINE_TIMEOUT_S = 6 * 60
IMAGINE_DONE_TIMEOUT_S = 180
IMAGINE_SUBMIT_CONFIRM_S = 15
IMAGINE_SUBMIT_ENABLE_S = 30  # t117u: wait this long for a disabled send arrow (upload processing)

# Real DOM (grok.com/imagine, Oct 2026; dump in %TEMP%\\mpp\\grok_imagine_dom.json):
# - editor: [data-testid="chat-input"] div.ProseMirror[contenteditable], placeholder
#   "描述你的编辑内容，输入 @ 引用图片"
# - submit: the round arrow button right of the editor; on a post page aria-label="编辑"
#   (disabled while the editor is empty). Other builds: Submit / 提交 / Send / 发送.
# - finished post: URL /imagine/post/<id>
# - older UI: canvas <img> inside [data-testid="drop-ui"]; action row 复制图像 + 下载
# - Dec 2026 UI: no drop-ui, no Thumbnail buttons, no 复制图像. The finished picture is
#   the largest visible <img> whose src contains /generated/<uuid>/image.jpg.
#   Side buttons are Download All / Regenerate / Share, not the old action row.
# - left filmstrip (older UI): button[aria-label="Thumbnail N"] (N=1 is the input; the
#   highest N is the newest generation). Focus stays on Thumbnail 1 until clicked.
# - focused NEW result src: .../generated/<uuid>/image.jpg (not .../<postId>/content)
IMAGINE_SUBMIT_LABELS = ("编辑", "Edit", "Submit", "提交", "Send", "发送", "生成", "Generate", "生成视频", "Generate video")

# Video mode (read-only DOM check, Oct 2026), all next to the composer:
# - mode: button[role="radio"][aria-label="视频"] (image: aria-label="图片")
# - resolution: button[aria-label="视频分辨率"][aria-haspopup="menu"] -> [role="menuitemradio"] "480p|720p|1080p"
# - duration:   button[aria-label="视频时长"][aria-haspopup="menu"]   -> [role="menuitemradio"] "6s|10s|15s"
# - (also 视频音频 toggle, 宽高比 menu)
# t251u: Video mode button may be icon-only (video-camera SVG). Use exact aria-label/title only.
IMAGINE_VIDEO_MODE_LABELS = ("视频", "Video")
# t251u: Additional exact aria-label / title patterns for icon-only video toggle (NOT navigation/library)
IMAGINE_VIDEO_ICON_ARIA_LABELS = ("video", "Video", "视频", "影片", "Create video", "生成视频")
# t251u: Highly specific SVG icon identifiers (lucide, heroicons, data-icon attrs)
# Note: data-lucide="video" means lucideIcon="video", so we check if lucideIcon equals "video"
IMAGINE_VIDEO_ICON_SVG_IDS = ("lucide-video", "heroicon-video", "video-camera", "videocam", "video")
IMAGINE_VIDEO_RES_LABELS = ("视频分辨率", "Video resolution", "Resolution")
IMAGINE_VIDEO_DUR_LABELS = ("视频时长", "Video duration", "Duration")
# t491u: 宽高比按钮在 720p / 10s 右边，文字是当前比例（例如「2:3」，前面一个比例图标），点开才有比例菜单。
# 先按 aria-label 找（宽高比 / Aspect ratio …，可能带当前值），找不到就找文字只有「数字:数字」的菜单按钮。
IMAGINE_VIDEO_ASPECT_LABELS = ("宽高比", "画面比例", "比例", "Aspect ratio", "Aspect Ratio", "aspect ratio", "Aspect")
_RATIO_RE = re.compile(r"(?<!\d)(\d{1,2})\s*[:：]\s*(\d{1,2})(?!\d)")
IMAGINE_VIDEO_TIMEOUT_S = 15 * 60

IMAGINE_VIDEO_STATE_JS = """() => {
  const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const drop = document.querySelector('[data-testid="drop-ui"]');
  const root = drop || document;
  // Dec 2026 post page has no drop-ui. The finished clip is a <video> whose src is
  // .../generated/<id>/generated_video.mp4. A second empty <video> can be the same size.
  const vids = [...root.querySelectorAll('video')].filter((node) => {
    const r = node.getBoundingClientRect();
    const s = node.currentSrc || node.src || '';
    return (r.width > 40 && r.height > 40) || /generated_video|\\.mp4/.test(s);
  }).sort((a, b) => {
    const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
    const ag = /generated_video/.test(a.currentSrc || a.src || '') ? 1 : 0;
    const bg = /generated_video/.test(b.currentSrc || b.src || '') ? 1 : 0;
    return (bg - ag) || (rb.width * rb.height - ra.width * ra.height);
  });
  const v = vids[0] || null;
  let src = v ? (v.currentSrc || v.src || '') : '';
  if (v && !src) { const s = v.querySelector('source'); src = s ? (s.src || '') : ''; }
  const m = location.pathname.match(/\\/imagine\\/post\\/([^/?#]+)/);
  // Do not scan the whole page. The prompt stays in the composer and often contains
  // "5%" or "Generating", which used to keep progress true after the video was done.
  const composer = document.querySelector('[data-testid="chat-input"]');
  const inComposer = (el) => !!(composer && el && composer.contains(el));
  const player = (v && v.parentElement) || drop;
  const spin = !!(player && [...player.querySelectorAll('[role="progressbar"], [aria-busy="true"], [class*="shimmer"], [class*="animate-pulse"], [class*="animate-spin"]')].some((el) => vis(el) && !inComposer(el)));
  let text = player ? (player.innerText || '') : '';
  if (composer && player && player.contains(composer)) text = text.replace(composer.innerText || '', '');
  const progress = spin || /正在生成|生成中|Generating|\\b\\d{1,2}%/i.test(text);
  const thumbs = [...document.querySelectorAll('button[aria-label^="Thumbnail"]')].filter(vis).length;
  const dl = [...document.querySelectorAll('button')].some((b) => vis(b) && ['下载', 'Download'].includes((b.getAttribute('aria-label') || '').trim()));
  return {url: location.href, postId: m ? m[1] : '', src, ready: !!(v && (v.readyState >= 2 || v.duration > 0) && !v.error),
          duration: v ? (v.duration || 0) : 0, vw: v ? v.videoWidth : 0, vh: v ? v.videoHeight : 0,
          progress, thumbCount: thumbs, download: dl};
}"""
IMAGINE_COPY_LABELS = ("复制图像", "Copy image")
IMAGINE_DOWNLOAD_LABELS = ("下载", "Download")

IMAGINE_FIND_SUBMIT_JS = """(labels) => {
  // t240u: also match the round blue up-arrow (often no / empty aria-label) inside the composer.
  const input = document.querySelector('[data-testid="chat-input"]');
  if (!input) return null;
  const ed = input.querySelector('[contenteditable="true"]') || input;
  const er = ed.getBoundingClientRect();
  const vis = (b) => { const r = b.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  let scope = input;
  for (let i = 0; i < 6 && scope.parentElement; i++) scope = scope.parentElement;
  const form = ed.closest('form') || input.closest('form') || scope;
  const all = [...scope.querySelectorAll('button')].filter(vis);
  const labOf = (b) => (b.getAttribute('aria-label') || b.getAttribute('title') || '').trim();
  const labelled = (b) => {
    const a = labOf(b);
    if (labels.includes(a)) return true;
    return /^(Submit|Send|提交|发送|生成|Generate|Edit|编辑)$/i.test(a);
  };
  const hasUpArrow = (b) => {
    const svg = b.querySelector('svg');
    if (!svg) return false;
    const paths = [...svg.querySelectorAll('path, polyline, line, polygon')].map(
      (el) => (el.getAttribute('d') || '') + ' ' + (el.getAttribute('points') || '')
    ).join(' ').toLowerCase();
    // common up-arrow / send chevron path fragments, or lucide/heroicons arrow-up
    if (/arrow|send|m12 19|m5 12|l12 5|l19 12|0 -1|v-/.test(paths)) return true;
    if (/arrow-up|lucide-arrow|icon-arrow|send/i.test(svg.getAttribute('class') || '' + (svg.outerHTML || '').slice(0, 200))) return true;
    // round-ish button (aspect ~1) containing any svg, sitting bottom-right of composer
    const r = b.getBoundingClientRect();
    const roundish = r.width >= 28 && r.width <= 64 && Math.abs(r.width - r.height) <= 12;
    return roundish && !!svg;
  };
  const inComposerRight = ({r}) => r.left >= er.left + er.width * 0.45
    && r.top + r.height / 2 >= er.top - 40 && r.top <= er.bottom + 180;
  const mark = (b) => {
    const r = b.getBoundingClientRect();
    b.setAttribute('data-grok-cdp-submit', '1');
    return {aria: labOf(b) || (b.type === 'submit' ? 'type=submit' : 'arrow'),
            disabled: !!b.disabled || b.getAttribute('aria-disabled') === 'true',
            x: r.left + r.width / 2, y: r.top + r.height / 2};
  };
  // 1) type=submit + known label
  let cands = all.filter((b) => b.type === 'submit' && labelled(b));
  // 2) labelled or type=submit in the composer right zone
  if (!cands.length) cands = all.filter((b) => labelled(b) || b.type === 'submit');
  let ranked = cands.map((b) => ({b, r: b.getBoundingClientRect()})).filter(inComposerRight)
    .sort((x, y) => y.r.left - x.r.left);
  if (ranked.length) return mark(ranked[0].b);
  // 3) form's own submit
  if (form) {
    const fs = [...form.querySelectorAll('button[type="submit"], button')].filter(vis)
      .filter((b) => b.type === 'submit' || labelled(b) || hasUpArrow(b));
    const fr = fs.map((b) => ({b, r: b.getBoundingClientRect()})).filter(inComposerRight)
      .sort((x, y) => y.r.left - x.r.left);
    if (fr.length) return mark(fr[0].b);
  }
  // 4) round up-arrow svg button bottom-right of composer (current grok.com/imagine UI)
  const arrows = all.filter(hasUpArrow).map((b) => ({b, r: b.getBoundingClientRect()}))
    .filter(inComposerRight).sort((x, y) => (y.r.left - x.r.left) || (y.r.top - x.r.top));
  if (arrows.length) return mark(arrows[0].b);
  return null;
}"""

IMAGINE_STATE_JS = """(args) => {
  const [copyLabels, downloadLabels] = args;
  const input = document.querySelector('[data-testid="chat-input"]');
  const ed = input && (input.querySelector('[contenteditable="true"]') || input);
  const editorText = ed ? (ed.innerText || '').trim() : '';
  const m = location.pathname.match(/\\/imagine\\/post\\/([^/?#]+)/);
  const postId = m ? m[1] : '';
  const drop = document.querySelector('[data-testid="drop-ui"]');
  const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const byArea = (a, b) => {
    const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
    return rb.width * rb.height - ra.width * ra.height;
  };
  let img = null;
  if (drop) {
    img = [...drop.querySelectorAll('img')].filter(vis).sort(byArea)[0] || null;
  }
  // Dec 2026 post page has no drop-ui. Take the largest visible /generated/ image.
  // Do not fall back to any other img: sidebar avatars are also <img>.
  if (!img) {
    img = [...document.querySelectorAll('img')].filter((im) => vis(im) && /\\/generated\\//.test(im.currentSrc || im.src || '')).sort(byArea)[0] || null;
  }
  const src = img ? (img.currentSrc || img.src || '') : '';
  const area = drop || (img && img.parentElement) || null;
  const progress = !!(area && (
    [...area.querySelectorAll('[role="progressbar"], [aria-busy="true"], [class*="shimmer"], [class*="animate-pulse"], [class*="animate-spin"]')].some(vis)
    || /正在生成|生成中|Generating|\\b\\d{1,2}%/i.test(area.innerText || '')
  ));
  const btn = (labels) => [...document.querySelectorAll('button')].find((b) => vis(b) && labels.includes((b.getAttribute('aria-label') || '').trim()));
  const copyBtn = btn(copyLabels), dlBtn = btn(downloadLabels);
  const rowOk = !!(copyBtn && dlBtn && copyBtn.parentElement === dlBtn.parentElement);
  const thumbs = [...document.querySelectorAll('button[aria-label^="Thumbnail"]')].filter(vis).map((b) => {
    const a = (b.getAttribute('aria-label') || '').trim();
    const n = parseInt(a.replace(/\\D/g, ''), 10) || 0;
    return {n, aria: a, ring: /(?:^|\\s)ring-2(?:\\s|$)/.test(String(b.className))};
  }).sort((a, b) => a.n - b.n);
  const generated = /\\/generated\\//.test(src);
  return {url: location.href, postId, editorText, src, nw: img ? img.naturalWidth : 0, nh: img ? img.naturalHeight : 0,
          complete: img ? img.complete : false, progress, actionRow: rowOk, copyEnabled: !!(copyBtn && !copyBtn.disabled),
          thumbCount: thumbs.length, newestThumb: thumbs.length ? thumbs[thumbs.length - 1].n : 0,
          focusedGenerated: generated};
}"""

IMAGINE_FOCUS_NEWEST_THUMB_JS = """() => {
  const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const thumbs = [...document.querySelectorAll('button[aria-label^="Thumbnail"]')].filter(vis)
    .map((b) => ({b, n: parseInt((b.getAttribute('aria-label') || '').replace(/\\D/g, ''), 10) || 0}))
    .filter((t) => t.n > 0).sort((a, b) => a.n - b.n);
  if (!thumbs.length) return {ok: false, reason: 'no-thumbs'};
  const newest = thumbs[thumbs.length - 1];
  newest.b.click();
  return {ok: true, n: newest.n, count: thumbs.length};
}"""

IMAGINE_CLICK_COPY_JS = """(args) => {
  const [copyLabels, downloadLabels] = args;
  const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const dl = [...document.querySelectorAll('button')].find((b) => vis(b) && downloadLabels.includes((b.getAttribute('aria-label') || '').trim()));
  const row = dl ? dl.parentElement : document;
  const c = [...row.querySelectorAll('button')].find((b) => vis(b) && copyLabels.includes((b.getAttribute('aria-label') || '').trim()));
  if (!c || c.disabled) return false;
  c.click();
  return true;
}"""

Status = Optional[Callable[[str], None]]


def _bt():
    from cli import browser_tasks
    return browser_tasks


def _say(status: Status, msg: str) -> None:
    print(f"[grok_cdp] {msg}")
    if status:
        try:
            status(msg)
        except Exception:
            pass


def ensure_chrome(status: Status = None) -> int:
    """Return the CDP port, launching Chrome with the HermesChromeCDP profile when 9222 is closed."""
    bt = _bt()
    if bt.cdp_ready(CDP_PORT):
        return CDP_PORT
    if not os.path.isfile(CHROME_EXE):
        raise RuntimeError(f"找不到 Chrome: {CHROME_EXE}")
    _say(status, f"启动 Chrome (端口 {CDP_PORT}) …")
    # t130u: 带 --profile-directory（Tom 的 profile），不弹「Who's using Chrome?」选人窗口。
    # 别的账户之后由 chrome_account 再跑 chrome.exe --profile-directory 在同一个 Chrome 里开窗口。
    from utility import chrome_account

    tom_dir = chrome_account.profile_dir(chrome_account.TOM) or "Default"
    subprocess.Popen(
        [CHROME_EXE, f"--remote-debugging-port={CDP_PORT}", f"--user-data-dir={CHROME_USER_DATA_DIR}",
         f"--profile-directory={tom_dir}", GROK_CHAT_URL],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + CHROME_LAUNCH_WAIT_S
    while time.monotonic() < deadline:
        if bt.cdp_ready(CDP_PORT):
            return CDP_PORT
        time.sleep(1.0)
    raise RuntimeError(
        f"Chrome 端口 {CDP_PORT} 没有打开。如果 HermesChromeCDP 的 Chrome 已经开着但没带 "
        "--remote-debugging-port=9222，请先关掉它再试。"
    )


def _first(page, selectors, *, visible=True):
    for sel in selectors:
        loc = page.locator(sel)
        try:
            n = loc.count()
        except Exception:
            continue
        for i in range(n):
            item = loc.nth(i)
            try:
                if not visible or item.is_visible():
                    return item
            except Exception:
                continue
    return None


def _host_of(url: str) -> str:
    from urllib.parse import urlparse

    try:
        return (urlparse(url or "").hostname or "").lower()
    except Exception:
        return ""


def site_page(ctx, host: str, url: str = "", *, close_duplicates: bool = True, front: bool = True):
    """每个站点只用一个常驻标签页：找到 host 相同的第一个标签复用，没有才新建（并打开 ``url``）。

    ``close_duplicates``：同一 host 的多余标签关掉（只关这个 host，绝不碰别的网站）。
    复用的标签从不关闭。
    """
    from utility import chrome_account

    host = (host or "").lower()
    # t129u: 只看当前账户（Chrome profile）的标签；别的账户的标签不复用、也不关
    same = chrome_account.filter_pages([p for p in ctx.pages if _host_of(p.url) == host])
    page = same[0] if same else None
    if close_duplicates:
        for extra in same[1:]:
            try:
                extra.close()
                print(f"[grok_cdp] closed duplicate {host} tab")
            except Exception:
                pass
    if page is None:
        page = chrome_account.new_page(ctx.browser, url or f"https://{host}/") if ctx.browser else None
        if page is None:
            page = ctx.new_page()
            if url:
                page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    if front:
        try:
            page.bring_to_front()
        except Exception:
            pass
    return page


def _page_for(ctx, url_part: str, exclude: str = ""):
    from utility import chrome_account

    for p in chrome_account.filter_pages(list(ctx.pages)):  # t133u: 只看当前账户的标签
        u = p.url or ""
        if url_part in u and not (exclude and exclude in u):
            return p
    if "grok.com" in url_part:
        return site_page(ctx, "grok.com")  # 复用唯一的 Grok 标签（调用方再 goto）
    return ctx.new_page()


def _reply_state(page) -> dict:
    """{count, id, text} for Grok's newest reply (assistant turns only)."""
    try:
        return page.evaluate(CHAT_REPLY_JS) or {"count": 0, "id": "", "text": ""}
    except Exception:
        return {"count": 0, "id": "", "text": ""}


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _copy_matches(copied: str, dom_text: str) -> bool:
    """Copy-button text (markdown) vs DOM innerText: same start/end and similar length."""
    a, b = _norm(copied), _norm(dom_text)
    if not a or not b:
        return False
    if not (0.8 <= len(a) / len(b) <= 1.3):
        return False
    strip = lambda t: re.sub(r"[`*_#>\-]", "", t)
    a, b = strip(a), strip(b)
    return a[:15] == b[:15] and a[-15:] == b[-15:]


def _logged_out(page) -> bool:
    try:
        return bool(page.evaluate(LOGGED_OUT_JS))
    except Exception:
        return False


def _stop_visible(page) -> bool:
    return _first(page, CHAT_STOP_SELECTORS) is not None


def _copy_last_response(page, reply: dict) -> str:
    """Scroll Grok's last reply into view, click the copy button in ITS action row,
    wait for the clipboard to leave a sentinel, and accept it only if it matches the
    reply's DOM text. Returns '' when the copy can't be trusted (caller uses DOM text)."""
    bt = _bt()
    turn_id = (reply or {}).get("id") or ""
    dom_text = (reply or {}).get("text") or ""
    if not turn_id:
        return ""
    turn = page.locator(f'[id="{turn_id}"]')
    try:
        turn.evaluate("(e) => e.scrollIntoView({block: 'end'})")
        time.sleep(0.4)
        turn.hover(timeout=3000)
    except Exception as exc:
        print(f"[grok_cdp] scroll/hover reply failed: {exc}")
    btn = None
    for label in CHAT_REPLY_COPY_LABELS:
        loc = turn.locator(f'button[aria-label="{label}"]')
        try:
            if loc.count():
                btn = loc.last
                break
        except Exception:
            continue
    if btn is None:
        print("[grok_cdp] copy button not found in reply action row")
        return ""
    sentinel = f"__grok_cdp_{time.time()}__"
    try:
        bt.write_windows_clipboard(sentinel)
    except Exception as exc:
        print(f"[grok_cdp] clipboard unavailable ({exc}); using DOM text")
        return ""
    try:
        btn.scroll_into_view_if_needed(timeout=3000)
        btn.click(timeout=5000)
    except Exception as exc:
        print(f"[grok_cdp] copy click failed: {exc}")
        return ""
    for _ in range(20):
        time.sleep(0.25)
        try:
            text = bt.read_windows_clipboard() or ""
        except Exception:
            text = ""
        if text and text != sentinel:
            text = text.strip()
            if _copy_matches(text, dom_text):
                return text
            print(f"[grok_cdp] copied text does not match reply ({len(text)} vs {len(dom_text)} chars); using DOM text")
            return ""
    print("[grok_cdp] clipboard never changed after copy click; using DOM text")
    return ""


def extract_last_reply(status: Status = None) -> str:
    """Re-read Grok's last reply on the open grok.com/c/ tab (no new prompt)."""
    port = ensure_chrome(status)
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        page = _page_for(ctx, "grok.com/c/")
        reply = _reply_state(page)
        return _copy_last_response(page, reply) or reply.get("text") or ""


def ask_text(prompt: str, status: Status = None) -> str:
    """Send ``prompt`` to a new grok.com chat and return the reply text."""
    prompt = (prompt or "").strip()
    if not prompt:
        raise RuntimeError("提示词是空的")
    port = ensure_chrome(status)
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        page = _page_for(ctx, "grok.com", exclude="/imagine")
        page.bring_to_front()
        _say(status, "打开 grok.com 新对话 …")
        page.goto(GROK_CHAT_URL, wait_until="domcontentloaded", timeout=45_000)
        editor = None
        deadline = time.monotonic() + 25
        while editor is None and time.monotonic() < deadline:
            editor = _first(page, CHAT_INPUT_SELECTORS)
            if editor is None:
                time.sleep(0.5)
        if _logged_out(page):
            raise RuntimeError("Chrome 里的 grok.com 没有登录，请先在这个 Chrome (端口 9222) 里登录 Grok")
        if editor is None:
            raise RuntimeError("找不到 Grok 输入框")
        _say(status, f"粘贴提示词 ({len(prompt)} 字) …")
        time.sleep(1.5)  # editor shows up before the page is hydrated; typing too early is lost
        probe = prompt[:20].strip()
        for _attempt in range(3):
            editor = _first(page, CHAT_INPUT_SELECTORS) or editor
            editor.click(timeout=8000)
            page.keyboard.press("Control+A")
            page.keyboard.press("Delete")
            page.keyboard.insert_text(prompt)
            time.sleep(0.8)
            try:
                got = editor.inner_text(timeout=3000) or editor.input_value(timeout=1000)
            except Exception:
                got = ""
            if probe in (got or "").replace("\n", " ") or probe.split()[0] in (got or ""):
                break
            time.sleep(1.5)
        else:
            raise RuntimeError("提示词没有贴进 Grok 输入框")
        before = int(_reply_state(page).get("count") or 0)
        btn = _first(page, CHAT_SUBMIT_SELECTORS)
        clicked = False
        if btn is not None:
            for _ in range(20):  # aria-disabled="true" until the editor content registers
                try:
                    if btn.get_attribute("aria-disabled") != "true" and btn.is_enabled():
                        btn.click(timeout=8000)
                        clicked = True
                        break
                except Exception:
                    pass
                time.sleep(0.5)
        if not clicked:
            editor.click(timeout=5000)
            page.keyboard.press("Enter")
        _say(status, "等待 Grok 回答 …")
        started = time.monotonic()
        last, same, reply = "", 0, {}
        while time.monotonic() - started < CHAT_TIMEOUT_S:
            time.sleep(CHAT_POLL_S)
            if _logged_out(page):
                raise RuntimeError("Chrome 里的 grok.com 没有登录，请先在这个 Chrome (端口 9222) 里登录 Grok")
            reply = _reply_state(page)
            text = reply.get("text") or ""
            if int(reply.get("count") or 0) <= before or not text:
                continue
            if text == last:
                same += 1
                # 停止按钮还在时多等一会儿。文字已经停住，就采用这段，不再一直等到超时。
                if same >= (CHAT_STABLE_POLLS if not _stop_visible(page) else CHAT_STABLE_POLLS * 4):
                    break
            else:
                same = 0
                last = text
            _say(status, f"等待 Grok 回答 … {int(time.monotonic() - started)}s, {len(text)} 字")
        else:
            raise RuntimeError("Grok 回答超时")
        _say(status, "拷贝回答 …")
        copied = _copy_last_response(page, reply)
        return copied or last


def _fetch_image_bytes(page, ctx, src: str) -> bytes:
    if src.startswith("data:"):
        return base64.b64decode(src.split(",", 1)[1])
    try:
        return base64.b64decode(page.evaluate(FETCH_AS_B64_JS, src))
    except Exception as exc:
        print(f"[grok_cdp] in-page fetch failed ({exc}); trying requests")
    import requests
    r = requests.get(src, cookies=_bt()._grok_cdp_cookies_for_download(ctx), timeout=120)
    r.raise_for_status()
    return r.content


def _imagine_page(ctx, *, want_image: bool):
    """Imagine tab: the one whose composer already holds an image when ``want_image``."""
    from utility import chrome_account

    bt = _bt()
    pages = chrome_account.filter_pages([p for p in ctx.pages if "grok.com/imagine" in (p.url or "")])
    if want_image:
        for p in pages:
            if bt._grok_composer_has_image_page(p):
                return p
        return None
    return pages[0] if pages else None


IMAGINE_MAX_INPUT_IMAGES = 5  # xAI docs: image edit takes up to 5 source images

# Count the attachment thumbnails in the Imagine composer (one per attached input image).
IMAGINE_COMPOSER_IMAGE_COUNT_JS = """() => {
  const chat = document.querySelector('[data-testid="chat-input"]');
  let root = chat;
  for (let up = 0; up < 8 && root && root.parentElement; up++) {
    if (root.querySelector('button[aria-label="Remove image"], button[aria-label*="Remove"]')) break;
    root = root.parentElement;
  }
  root = root || document;
  const removes = root.querySelectorAll('button[aria-label="Remove image"]');
  if (removes.length) return removes.length;
  let n = 0;
  for (const img of root.querySelectorAll('img')) {
    const src = img.currentSrc || img.src || '';
    if (!/^(blob:|data:image)/i.test(src)) continue;
    const r = img.getBoundingClientRect();
    if (r.width >= 20 && r.height >= 20) n++;
  }
  return n;
}"""


def _composer_image_count(page) -> int:
    try:
        return int(page.evaluate(IMAGINE_COMPOSER_IMAGE_COUNT_JS) or 0)
    except Exception as exc:
        print(f"[grok_cdp] composer image count probe failed: {exc}")
        return -1


def _attach_more_images(page, pngs: list, status: Status) -> None:
    """Attach extra input images one at a time (keeps their order), waiting for each thumbnail to appear."""
    bt = _bt()
    for n, png in enumerate(pngs, start=2):
        before = _composer_image_count(page)
        _say(status, f"上传第 {n} 张图 …")
        done = False
        for sel in (bt.GROK_FILE_INPUT_SEL, 'input[type="file"]'):
            loc = page.locator(sel)
            if loc.count() < 1:
                continue
            loc.first.set_input_files(str(png), timeout=20_000)
            done = True
            break
        if not done:
            raise RuntimeError(f"第 {n} 张图没有地方上传（找不到文件输入框）")
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            now = _composer_image_count(page)
            if before < 0 or now < 0 or now > before:
                break
            time.sleep(0.4)
        else:
            raise RuntimeError(f"第 {n} 张图没有出现在 Grok Imagine 输入框里（仍是 {before} 张），没有提交")
    total = _composer_image_count(page)
    if total >= 0 and total != len(pngs) + 1:
        print(f"[grok_cdp] composer shows {total} images, expected {len(pngs) + 1}")
        if total < len(pngs) + 1:
            raise RuntimeError(f"Grok Imagine 输入框里只有 {total} 张图，应有 {len(pngs) + 1} 张，没有提交")


def prepare_imagine(image_path, status: Status = None) -> None:
    """Open/reuse a Grok Imagine tab and attach the input image(s) to its composer, in order. Does NOT submit.

    ``image_path`` is one path or a list of paths (base picture first, then reference portraits; at most 5).
    """
    from PIL import Image

    bt = _bt()
    paths = [image_path] if isinstance(image_path, str) else [p for p in (image_path or []) if p]
    if not paths:
        raise RuntimeError("没有输入图片")
    if len(paths) > IMAGINE_MAX_INPUT_IMAGES:
        raise RuntimeError(f"Grok Imagine 最多 {IMAGINE_MAX_INPUT_IMAGES} 张输入图，这次有 {len(paths)} 张")
    for one in paths:
        if not os.path.isfile(one):
            raise RuntimeError(f"找不到输入图片: {one}")
    image_path = paths[0]
    port = ensure_chrome(status)
    from playwright.sync_api import sync_playwright

    stamp = int(time.time())
    tmp_pngs = []
    for k, one in enumerate(paths, start=1):
        tmp = Path(os.environ.get("TEMP", ".")) / f"grok_cdp_in_{stamp}_{k}.png"
        with Image.open(one) as im:
            im.convert("RGB").save(tmp, "PNG")
        tmp_pngs.append(tmp)
    tmp_png = tmp_pngs[0]
    try:
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            from utility import chrome_account

            chrome_account.ensure_known(browser, GROK_IMAGINE_URL, status)  # t129u: 其他账户先认出它的 profile
            page = _imagine_page(ctx, want_image=False) or site_page(ctx, "grok.com", GROK_IMAGINE_URL)
            page.bring_to_front()
            _say(status, "打开 Grok Imagine …")
            page.goto(GROK_IMAGINE_URL, wait_until="domcontentloaded", timeout=45_000)
            if _logged_out(page):
                raise RuntimeError("Chrome 里的 grok.com 没有登录，请先在这个 Chrome (端口 9222) 里登录 Grok")
            _say(status, "上传图片 …" if len(tmp_pngs) == 1 else f"上传第 1 / {len(tmp_pngs)} 张图 …")
            if not bt._grok_paste_cover_image_cdp(page, tmp_png):
                raise RuntimeError("图片没有贴进 Grok Imagine 输入框")
            if len(tmp_pngs) > 1:
                _attach_more_images(page, tmp_pngs[1:], status)
    finally:
        for tmp in tmp_pngs:
            try:
                tmp.unlink()
            except OSError:
                pass


def _imagine_state(page) -> dict:
    try:
        return page.evaluate(IMAGINE_STATE_JS, [list(IMAGINE_COPY_LABELS), list(IMAGINE_DOWNLOAD_LABELS)]) or {}
    except Exception as exc:
        print(f"[grok_cdp] imagine state probe failed: {exc}")
        return {}


def _imagine_submitted(st: dict, before: dict) -> bool:
    """Submit counts as done once the prompt left the editor, the URL moved to a new post, or a progress
    indicator shows. The arrow button may vanish while generating, so it is not required."""
    if not st:
        return False
    if st.get("postId") and st.get("postId") != before.get("postId"):
        return True
    if st.get("progress"):
        return True
    return bool(before.get("editorText")) and not st.get("editorText")


def _find_submit(page):
    try:
        return page.evaluate(IMAGINE_FIND_SUBMIT_JS, list(IMAGINE_SUBMIT_LABELS))
    except Exception as exc:
        print(f"[grok_cdp] submit probe failed: {exc}")
        return None


def _wait_submit_enabled(page, status: Status, timeout_s: float = IMAGINE_SUBMIT_ENABLE_S):
    """Find the send arrow and wait while it is disabled (image upload still processing)."""
    deadline = time.monotonic() + timeout_s
    pt = _find_submit(page)
    told = False
    while time.monotonic() < deadline:
        if pt and not pt.get("disabled"):
            return pt
        if pt and not told:
            _say(status, "提交按钮还不能点（图片可能还在上传）, 等一下 …")
            told = True
        time.sleep(0.5)
        pt = _find_submit(page)
    return pt


def _click_submit(page, pt: dict) -> None:
    loc = page.locator('button[data-grok-cdp-submit="1"]').first
    try:
        loc.scroll_into_view_if_needed(timeout=2000)
        box = loc.bounding_box()
        if box:
            page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)  # real mouse click
            return
    except Exception as exc:
        print(f"[grok_cdp] submit mouse click via locator failed: {exc}")
    try:
        loc.click(timeout=5000)
    except Exception:
        page.mouse.click(pt["x"], pt["y"])


def _wait_submitted(page, before: dict, timeout_s: float) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if _imagine_submitted(_imagine_state(page), before):
            return True
        time.sleep(0.5)
    return False


def _imagine_submit(page, status: Status) -> None:
    """t117u / t240u: find the send arrow (aria-label / type=submit / round up-arrow svg), wait until
    enabled, real mouse click; if no button, press Enter. Verify generation started."""
    before = _imagine_state(page)
    pt = _wait_submit_enabled(page, status)
    if not pt:
        # t240u fallback: focus editor and press Enter (composer often submits on Enter)
        _say(status, "没找到提交按钮，试按 Enter 提交…")
        try:
            ed = page.locator('[data-testid="chat-input"] [contenteditable="true"]').first
            if ed.count():
                ed.click(timeout=3000)
            page.keyboard.press("Enter")
            if _wait_submitted(page, before, IMAGINE_SUBMIT_CONFIRM_S):
                return
        except Exception as exc:
            print(f"[grok_cdp] Enter submit fallback failed: {exc}")
        # continue into existing helper path below
    if pt and not pt.get("disabled"):
        for attempt in (1, 2):
            _say(status, f"提交生成（{pt.get('aria') or 'submit'}）…" + ("（重试）" if attempt == 2 else ""))
            _click_submit(page, pt)
            if _wait_submitted(page, before, IMAGINE_SUBMIT_CONFIRM_S if attempt == 1 else 10):
                return
            st = _imagine_state(page)
            if not (before.get("editorText") and st.get("editorText")):
                break  # cannot prove it is unsent -> do not risk a double submit
            print("[grok_cdp] submit click had no effect (prompt still in editor); retrying once")
            pt = _wait_submit_enabled(page, status, 5) or pt
        raise RuntimeError("Grok Imagine 点了提交按钮但没开始生成（提示词还在输入框里），已停止等待")
    if pt and pt.get("disabled"):
        raise RuntimeError(f"Grok Imagine 提交按钮 {IMAGINE_SUBMIT_ENABLE_S} 秒内一直不能点（图片可能没上传完），没有提交")
    else:
        # Fallback: the old multi-strategy helper. It raises when it cannot *see* generation start,
        # which is not proof that nothing was submitted, so check the page before giving up.
        try:
            _bt()._grok_click_generate_cdp(page, deep_image=False)
        except Exception as exc:
            if _imagine_submitted(_imagine_state(page), before):
                print(f"[grok_cdp] submit helper said {exc!r}, but the page shows it was submitted")
                return
            raise
    deadline = time.monotonic() + IMAGINE_SUBMIT_CONFIRM_S
    while time.monotonic() < deadline:
        if _imagine_submitted(_imagine_state(page), before):
            return
        time.sleep(0.5)
    # Never click a second time: a double submit would make two generations.
    raise RuntimeError("点了提交，但 15 秒内没看到开始生成（提示词还在输入框里）")


def _imagine_result_ready(st: dict, old_srcs: set, min_thumbs: int = 0) -> bool:
    """True when the Imagine page is showing a finished new picture.

    Older UI still needs the 复制图像 + 下载 row, plus a new thumbnail or a new
    ``/generated/`` src. The input canvas (``.../<postId>/content``) is not ready.

    Newer UI (Dec 2026) has no drop-ui, no Thumbnail buttons, and no that row.
    A fully loaded ``/generated/`` image that was not on the page before submit
    is enough. A progress spinner on that image still means not done.
    """
    src = st.get("src") or ""
    thumbs_ready = (st.get("thumbCount") or 0) > max(min_thumbs, 1)
    gen_src = bool(src) and "/generated/" in src and src not in old_srcs and (st.get("nw") or 0) > 0
    if st.get("progress"):
        return False
    if gen_src and st.get("complete"):
        return True
    return bool(st.get("actionRow") and st.get("complete") and (thumbs_ready or gen_src))


def _imagine_wait_done(page, old_srcs: set, status: Status, timeout_s: float = IMAGINE_DONE_TIMEOUT_S, *, min_thumbs: int = 0) -> dict:
    """等到新图不再转圈，而且地址和像素尺寸连续稳住，才算生成完。

    第一眼能看见的往往是没画完的预览。尺寸还在变、地址还在换，就继续等。
    输入图通过 ``old_srcs`` 排除。
    """
    _say(status, "等待生成图片 …")
    started = time.monotonic()
    deadline = started + timeout_s
    stable = 0
    last_key = None
    last = {}
    while time.monotonic() < deadline or (stable > 0 and time.monotonic() < deadline + 10):
        st = _imagine_state(page)
        last = st
        ready = _imagine_result_ready(st, old_srcs, min_thumbs)
        key = (st.get("src") or "", int(st.get("nw") or 0), int(st.get("nh") or 0))
        if ready and key[1] > 0 and key[2] > 0 and key == last_key:
            stable += 1
        elif ready and key[1] > 0 and key[2] > 0:
            if last_key and last_key != key:
                _say(status, f"图片还在变（{last_key[1]}×{last_key[2]} → {key[1]}×{key[2]}），继续等它生成完 …")
            stable = 1
            last_key = key
        else:
            stable = 0
            last_key = None
        if stable >= 4:
            _say(status, f"图片已生成完 {key[1]}×{key[2]}，开始取图")
            return st
        time.sleep(1.5)
    raise RuntimeError(
        f"等了 {int(timeout_s)} 秒 Grok 图片还没好（progress={last.get('progress')}, "
        f"thumbs={last.get('thumbCount')}, generated={last.get('focusedGenerated')}）"
    )


def _clipboard_seq() -> int:
    try:
        import ctypes

        return int(ctypes.windll.user32.GetClipboardSequenceNumber())
    except Exception:
        return -1


def _img_fingerprint(img) -> tuple:
    """(size, md5 of a 32x32 RGB thumbnail) — enough to tell input from a new generation."""
    import hashlib
    from PIL import Image as _Image

    if not isinstance(img, _Image.Image):
        return ((0, 0), "")
    rgb = img.convert("RGB")
    small = rgb.resize((32, 32))
    return (rgb.size, hashlib.md5(small.tobytes()).hexdigest())


def _focus_newest_thumbnail(page, status: Status = None, *, reject_fp=None) -> dict:
    """Click the highest Thumbnail N so the canvas and 复制图像 row belong to the NEW result.

    After generate, Grok leaves Thumbnail 1 (input) focused; Thumbnail N (highest) is the new one.
    Retries once if the canvas still looks like the input (``reject_fp``).
    """
    before = _imagine_state(page)
    try:
        info = page.evaluate(IMAGINE_FOCUS_NEWEST_THUMB_JS) or {}
    except Exception as exc:
        print(f"[grok_cdp] focus newest thumb failed: {exc}")
        info = {}
    if not info.get("ok"):
        _say(status, "没有找到左侧缩略图，按当前画面取图")
        return before
    _say(status, f"切到最新缩略图 Thumbnail {info.get('n')} …")
    deadline = time.monotonic() + 8
    st = before
    while time.monotonic() < deadline:
        time.sleep(0.4)
        st = _imagine_state(page)
        src = st.get("src") or ""
        if src and src != (before.get("src") or "") and (st.get("nw") or 0) > 0 and st.get("complete"):
            break
        if st.get("focusedGenerated") and (st.get("nw") or 0) > 0:
            break
    # If still looking like the input, click newest again (sometimes the first click is a no-op).
    if reject_fp is not None and not st.get("focusedGenerated"):
        try:
            page.evaluate(IMAGINE_FOCUS_NEWEST_THUMB_JS)
            time.sleep(0.8)
            st = _imagine_state(page)
        except Exception:
            pass
    return st


def _grab_focused_image(page, st: dict, status: Status = None):
    """复制图像 on the focused canvas, else fetch its src. Returns a PIL Image."""
    from PIL import Image, ImageGrab

    want = (int(st.get("nw") or 0), int(st.get("nh") or 0))
    seq = _clipboard_seq()
    try:
        clicked = page.evaluate(IMAGINE_CLICK_COPY_JS, [list(IMAGINE_COPY_LABELS), list(IMAGINE_DOWNLOAD_LABELS)])
    except Exception as exc:
        clicked = False
        print(f"[grok_cdp] copy-image click failed: {exc}")
    if clicked and seq >= 0:
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            if _clipboard_seq() != seq:
                time.sleep(0.3)
                try:
                    clip = ImageGrab.grabclipboard()
                except Exception as exc:
                    print(f"[grok_cdp] clipboard read failed: {exc}")
                    clip = None
                if isinstance(clip, Image.Image) and want[0] > 0 and want[1] > 0 and clip.size == want:
                    _say(status, f"已从「复制图像」拿到 {want[0]}×{want[1]}")
                    clip.load()
                    return clip
                if clip is not None:
                    print(f"[grok_cdp] clipboard image {getattr(clip, 'size', type(clip))} != {want}; fetching src")
                break
            time.sleep(0.2)
    src = st.get("src") or ""
    if not src:
        raise RuntimeError("当前画面没有可下载的图片地址")
    _say(status, "下载生成的图片 …")
    data = _fetch_image_bytes(page, page.context, src)
    img = Image.open(io.BytesIO(data))
    img.load()
    return img


def extract_imagine_result(page, st: dict, status: Status = None, *, reject_image=None):
    """Focus the newest filmstrip thumbnail, then copy/download that result.

    ``reject_image`` is the input (or any image that must NOT be returned). If the first grab
    matches it, focus the newest thumbnail again and retry once.
    """
    reject_fp = _img_fingerprint(reject_image) if reject_image is not None else None
    st = _focus_newest_thumbnail(page, status, reject_fp=reject_fp)
    st = _imagine_wait_done(page, set(), status, timeout_s=20)
    img = _grab_focused_image(page, st, status)
    if reject_fp is not None and _img_fingerprint(img) == reject_fp:
        _say(status, "拿到的是输入图，再切到最新缩略图重试 …")
        st = _focus_newest_thumbnail(page, status, reject_fp=reject_fp)
        st = _imagine_wait_done(page, set(), status, timeout_s=20)
        img = _grab_focused_image(page, st, status)
        if _img_fingerprint(img) == reject_fp:
            raise RuntimeError("复制/下载到的仍是输入图，不是新生成的结果")
    return img


def fetch_current_imagine_result(status: Status = None):
    """Read-only helper: take the result of the Imagine post page that is open now (no submit)."""
    port = ensure_chrome(status)
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        from utility import chrome_account

        page = next((pg for pg in chrome_account.filter_pages(list(ctx.pages))
                     if "grok.com/imagine/post/" in (pg.url or "")), None)
        if page is None:
            raise RuntimeError("没有打开的 grok.com/imagine/post/ 页面")
        st = _imagine_wait_done(page, set(), status, timeout_s=20)
        # Prefer the /generated/ result; no input image to reject in this read-only helper.
        return extract_imagine_result(page, st, status)


def run_imagine(prompt: str, status: Status = None, *, aspect: str = ""):
    """Use the already-prepared Imagine tab: add prompt, submit, wait, return the new image (PIL).

    aspect 如 ``16:9`` / ``9:16``：提交前在输入框的比例菜单里选上。空字符串不改页面上的。"""
    prompt = _to_simplified(prompt)  # t210u: 送出前转简体
    from PIL import Image

    bt = _bt()
    prompt = (prompt or "").strip()
    if not prompt:
        raise RuntimeError("提示词是空的")
    port = ensure_chrome(status)
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        page = _imagine_page(ctx, want_image=True)
        if page is None:
            raise RuntimeError("没找到已贴好图片的 Grok Imagine 标签，请先发图片（grokprep）")
        page.bring_to_front()
        _say(status, "粘贴提示词 …")
        bt._grok_paste_prompt_cdp(page, prompt, append=True)
        # t115u: 必须确认是「图片」模式才提交;确认不了就抛错(调用方转手动),绝不生成视频
        _ensure_image_mode(page, status)
        if aspect:
            _set_aspect(page, aspect, status)
        # Everything visible now (the input image, older results) is "old".
        before_st = _imagine_state(page)
        old = set(page.evaluate(IMAGINE_OUTPUT_IMAGES_JS) or [])
        old.add(before_st.get("src") or "")
        min_thumbs = int(before_st.get("thumbCount") or 0)
        reject = None
        try:
            if before_st.get("src"):
                reject = Image.open(io.BytesIO(_fetch_image_bytes(page, ctx, before_st["src"])))
                reject.load()
        except Exception as exc:
            print(f"[grok_cdp] could not snapshot input image for reject check: {exc}")
        _imagine_submit(page, status)
        st = _imagine_wait_done(page, old, status, min_thumbs=min_thumbs)
        return extract_imagine_result(page, st, status, reject_image=reject)


def _menu_pick(page, trigger_labels, item_text: str, status: Status = None) -> bool:
    """Open a composer popover menu (by aria-label) and pick the menuitemradio whose text starts with ``item_text``."""
    btn = None
    for lab in trigger_labels:
        loc = page.locator(f'button[aria-label="{lab}"]')
        try:
            if loc.count() and loc.first.is_visible():
                btn = loc.first
                break
        except Exception:
            continue
    if btn is None:
        _say(status, f"没找到 {trigger_labels[0]} 按钮")
        return False
    try:
        if (btn.inner_text() or "").strip() == item_text:
            return True
        btn.click(timeout=5000)
        item = page.locator('[role="menuitemradio"]').filter(has_text=item_text).first
        item.click(timeout=5000)
        time.sleep(0.4)
        ok = (btn.inner_text() or "").strip() == item_text
        if not ok:
            page.keyboard.press("Escape")
        return ok
    except Exception as exc:
        print(f"[grok_cdp] menu pick {trigger_labels[0]}={item_text} failed: {exc}")
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        return False


# t115u / t240u: Imagine 模式 pill（图片 / 视频）。旧 UI 是 role=radio + aria-checked;
# 新 UI 常是带「图片」文字的 pill，选中靠 aria-pressed / aria-selected / data-state / class。
IMAGINE_IMAGE_MODE_LABELS = ("图片", "Image")
IMAGINE_MODE_STATE_JS = """([imgLabels, vidLabels]) => {
  const vis = (b) => { const r = b.getBoundingClientRect(); return r.width > 4 && r.height > 4; };
  const labOf = (b) => (b.getAttribute('aria-label') || b.getAttribute('title') || '').trim();
  const textOf = (b) => (b.innerText || b.textContent || '').replace(/\\s+/g, ' ').trim();
  const matchLab = (b, labs) => {
    const a = labOf(b), t = textOf(b);
    if (labs.includes(a) || labs.includes(t)) return true;
    // pill may be "图片" with an icon; allow startsWith / contains exact token
    return labs.some((lab) => a === lab || t === lab || t.startsWith(lab) || new RegExp('(?:^|\\\\b)' + lab + '(?:\\\\b|$)').test(t));
  };
  const isSelected = (b) => {
    if (!b) return null;
    const ariaChecked = b.getAttribute('aria-checked');
    if (ariaChecked === 'true') return true;
    if (ariaChecked === 'false') return false;
    const pressed = b.getAttribute('aria-pressed');
    if (pressed === 'true') return true;
    if (pressed === 'false') return false;
    const selected = b.getAttribute('aria-selected');
    if (selected === 'true') return true;
    if (selected === 'false') return false;
    const ds = (b.getAttribute('data-state') || '').toLowerCase();
    if (['on', 'checked', 'active', 'selected', 'open'].includes(ds)) return true;
    if (['off', 'unchecked', 'inactive', 'closed'].includes(ds)) return false;
    const cls = (b.className && b.className.toString ? b.className.toString() : String(b.className || '')).toLowerCase();
    if (/\\b(selected|active|bg-\\S*primary|bg-\\S*accent|ring-|is-active|is-selected)\\b/.test(cls)) return true;
    // sibling radio group: if this one has a filled/elevated look vs peers — soft signal only
    return null;
  };
  // Prefer composer-scoped buttons (near chat-input); fall back to whole page.
  const input = document.querySelector('[data-testid="chat-input"]');
  let scope = input || document.body;
  for (let i = 0; i < 6 && scope && scope.parentElement; i++) scope = scope.parentElement;
  const pool = [...(scope || document).querySelectorAll('button, [role="radio"], [role="tab"]')].filter(vis);
  const pick = (labs) => pool.find((b) => matchLab(b, labs))
    || [...document.querySelectorAll('button, [role="radio"], [role="tab"]')].filter(vis).find((b) => matchLab(b, labs));
  const img = pick(imgLabels), vid = pick(vidLabels);
  let videoCtl = false;
  for (const b of document.querySelectorAll('button')) {
    if (!vis(b)) continue;
    const a = labOf(b);
    const t = textOf(b);
    if (/^(视频分辨率|视频时长|Video resolution|Video duration)$/i.test(a) || /^(480p|720p|1080p|6s|10s|15s)$/i.test(t)) { videoCtl = true; break; }
  }
  const imageSel = isSelected(img);
  const videoSel = isSelected(vid);
  return {
    hasImage: !!img, hasVideo: !!vid,
    image: imageSel,
    video: videoSel,
    videoCtl,
    imageLab: img ? (labOf(img) || textOf(img)).slice(0, 32) : '',
    videoLab: vid ? (labOf(vid) || textOf(vid)).slice(0, 32) : '',
  };
}"""


def _imagine_mode_state(page) -> dict:
    try:
        return page.evaluate(IMAGINE_MODE_STATE_JS, [list(IMAGINE_IMAGE_MODE_LABELS), list(IMAGINE_VIDEO_MODE_LABELS)]) or {}
    except Exception as exc:
        print(f"[grok_cdp] mode probe failed: {exc}")
        return {}


def _is_image_mode(st: dict) -> bool:
    """Strict: explicitly selected image, not video, no video controls."""
    return bool(st) and st.get("image") is True and not st.get("video") and not st.get("videoCtl")


def _image_mode_ok_enough(st: dict, *, clicked: bool = False) -> bool:
    """t240u: allow proceed when UI selection attrs are ambiguous but we are clearly not in video.
    If we already clicked the 图片 pill and video is not selected / no videoCtl, treat as OK."""
    if _is_image_mode(st):
        return True
    if not st:
        return False
    if st.get("video") is True or st.get("videoCtl"):
        return False
    if st.get("image") is True:
        return True
    # Uncertain selection attrs (null) but 图片 control exists and video is not on.
    if clicked and st.get("hasImage") and st.get("video") is not True and not st.get("videoCtl"):
        return True
    # Already looks like image selected via soft signals, video absent.
    if st.get("hasImage") and st.get("image") is not False and st.get("video") is not True and not st.get("videoCtl"):
        # Only soft-OK when image was detected as selected OR we never saw a video toggle on.
        if st.get("image") is True or (clicked and st.get("hasVideo") and st.get("video") is False):
            return True
        if clicked and st.get("hasImage") and not st.get("videoCtl"):
            return True
    return False


def _click_image_mode_button(page) -> bool:
    """Click the 图片 / Image mode pill. Tries several selectors for old+new Imagine UI."""
    selectors = []
    for lab in IMAGINE_IMAGE_MODE_LABELS:
        selectors.extend([
            f'button[role="radio"][aria-label="{lab}"]',
            f'button[aria-label="{lab}"]',
            f'[role="radio"][aria-label="{lab}"]',
            f'[role="tab"][aria-label="{lab}"]',
            f'button:has-text("{lab}")',
        ])
    for sel in selectors:
        loc = page.locator(sel)
        try:
            n = loc.count()
        except Exception:
            continue
        for i in range(min(n, 4)):
            try:
                el = loc.nth(i)
                if el.is_visible():
                    el.click(timeout=5000)
                    return True
            except Exception as exc:
                print(f"[grok_cdp] image mode click failed ({sel}): {exc}")
    # Last resort: JS find + click near composer
    try:
        ok = page.evaluate(
            """(labs) => {
              const vis = (b) => { const r = b.getBoundingClientRect(); return r.width > 4 && r.height > 4; };
              const input = document.querySelector('[data-testid="chat-input"]');
              let scope = input || document.body;
              for (let i = 0; i < 6 && scope.parentElement; i++) scope = scope.parentElement;
              const nodes = [...scope.querySelectorAll('button, [role="radio"], [role="tab"]')].filter(vis);
              const hit = nodes.find((b) => {
                const a = (b.getAttribute('aria-label') || '').trim();
                const t = (b.innerText || '').replace(/\\s+/g, ' ').trim();
                return labs.includes(a) || labs.includes(t) || labs.some((l) => t.startsWith(l));
              });
              if (!hit) return false;
              hit.click();
              return true;
            }""",
            list(IMAGINE_IMAGE_MODE_LABELS),
        )
        return bool(ok)
    except Exception as exc:
        print(f"[grok_cdp] image mode JS click failed: {exc}")
        return False


def _ensure_image_mode(page, status: Status = None) -> None:
    """切到「图片」模式并确认。t240u: 点了「图片」但选中态读不准时，只要不像视频就继续提交。"""
    st = _imagine_mode_state(page)
    if _image_mode_ok_enough(st, clicked=False):
        return
    clicked_any = False
    for attempt in range(2):
        clicked = _click_image_mode_button(page)
        clicked_any = clicked_any or clicked
        time.sleep(0.8)
        st = _imagine_mode_state(page)
        if _image_mode_ok_enough(st, clicked=clicked_any):
            _say(status, "已切到「图片」模式" if clicked_any else "已在「图片」模式")
            return
        if not clicked:
            break
    # t240u: if we did click 图片 and still uncertain (not clearly video), proceed rather than abort.
    if clicked_any and not st.get("video") and not st.get("videoCtl"):
        print(f"[grok_cdp] image mode uncertain after click, proceeding: {st}")
        _say(status, "「图片」模式未读到选中态，已点过「图片」，继续提交")
        return
    print(f"[grok_cdp] image mode not confirmed: {st}")
    raise RuntimeError("Grok Imagine 没能确认在「图片」模式（可能还是视频模式），没有提交")


def _video_mode_verified(page) -> bool:
    """t251u/t252u/t253u: Verify video mode is active: video selected AND image NOT selected.
    
    CRITICAL (t253 bug fix): Image explicitly selected MUST veto ALL success paths.
    Controls alone (720p/15s/9:16) are NEVER enough without affirmative video-mode evidence.
    Stale controls from previous session must not cause false positive when image selected.
    
    Detection requires BOTH:
    - Affirmative video evidence (video pill selected OR video controls + video pill found)
    - NO image veto (image not explicitly selected via aria-checked/pressed/selected)
    """
    st = _imagine_mode_state(page)
    
    # VETO: If image is explicitly selected, video mode is NOT active (even with stale controls)
    if st.get("image") is True:
        return False
    
    # Strategy 1: explicit video selection detected AND image not selected
    if st.get("video") is True:
        return True
    
    # Strategy 2: hasVideo pill AND videoCtl visible AND image not True
    # But ONLY if we also check for image veto in JS
    if st.get("hasVideo") and st.get("videoCtl") and st.get("image") is not True:
        # Double-check with JS that image is not explicitly selected
        pass  # Fall through to JS check which has image veto
    
    # Strategy 3 (t252u/t253u): JS probe with STRICT image veto
    try:
        confirmed = page.evaluate(
            """() => {
              const vis = (el) => { 
                if (!el) return false;
                const r = el.getBoundingClientRect(); 
                return r.width > 4 && r.height > 4; 
              };
              const input = document.querySelector('[data-testid="chat-input"]');
              if (!input) return false;
              let scope = input;
              for (let i = 0; i < 6 && scope.parentElement; i++) scope = scope.parentElement;
              
              const buttons = [...scope.querySelectorAll('button')].filter(vis);
              
              // Find image and video pills
              const imagePill = buttons.find((b) => {
                const text = (b.innerText || '').replace(/\\s+/g, '').trim();
                const label = (b.getAttribute('aria-label') || '').trim();
                return text === '图片' || label === '图片' || text.includes('图片') ||
                       text.toLowerCase() === 'image' || label.toLowerCase() === 'image';
              });
              const videoPill = buttons.find((b) => {
                const text = (b.innerText || '').replace(/\\s+/g, '').trim();
                const label = (b.getAttribute('aria-label') || '').trim();
                return text === '视频' || label === '视频' || text.includes('视频') ||
                       text.toLowerCase() === 'video' || label.toLowerCase() === 'video';
              });
              
              if (!videoPill) return false;
              
              // Check selection state helper
              const isSelected = (pill) => {
                if (!pill) return false;
                const pressed = pill.getAttribute('aria-pressed');
                const selected = pill.getAttribute('aria-selected');
                const checked = pill.getAttribute('aria-checked');
                const dataState = (pill.getAttribute('data-state') || '').toLowerCase();
                const cls = (pill.className || '').toString().toLowerCase();
                
                if (pressed === 'true' || selected === 'true' || checked === 'true') return true;
                if (['on', 'active', 'selected', 'checked'].includes(dataState)) return true;
                if (/\\b(active|selected|bg-.*primary|bg-.*accent|is-active|is-selected)\\b/.test(cls)) return true;
                return false;
              };
              
              // Check if explicitly NOT selected
              const isExplicitlyUnselected = (pill) => {
                if (!pill) return false;
                const pressed = pill.getAttribute('aria-pressed');
                const selected = pill.getAttribute('aria-selected');
                const checked = pill.getAttribute('aria-checked');
                return pressed === 'false' || selected === 'false' || checked === 'false';
              };
              
              const imageSelected = isSelected(imagePill);
              const videoSelected = isSelected(videoPill);
              const imageExplicitlyUnselected = isExplicitlyUnselected(imagePill);
              const videoExplicitlyUnselected = isExplicitlyUnselected(videoPill);
              
              // CRITICAL VETO: If image is explicitly selected, return false immediately
              if (imageSelected) return false;
              
              // If video is explicitly selected and image is not, confirmed
              if (videoSelected && !imageSelected) return true;
              
              // If video is explicitly unselected, not in video mode
              if (videoExplicitlyUnselected) return false;
              
              // Check for visible video controls
              const hasResolution = buttons.some((b) => {
                const t = (b.innerText || '').trim();
                const a = (b.getAttribute('aria-label') || '').toLowerCase();
                return /^(480p|720p|1080p)$/i.test(t) || a.includes('分辨率') || a.includes('resolution');
              });
              const hasDuration = buttons.some((b) => {
                const t = (b.innerText || '').trim();
                const a = (b.getAttribute('aria-label') || '').toLowerCase();
                return /^(6s|10s|15s)$/i.test(t) || a.includes('时长') || a.includes('duration');
              });
              const hasAspect = buttons.some((b) => {
                const t = (b.innerText || '').trim();
                const a = (b.getAttribute('aria-label') || '').toLowerCase();
                return /^(9:16|16:9|1:1)$/i.test(t) || a.includes('宽高比') || a.includes('aspect');
              });
              
              const controlsVisible = hasResolution && hasDuration;
              
              // Controls + video pill found + image explicitly UNselected = video mode
              // This handles the screenshot case: 视频 pill active, controls visible, image inactive
              if (controlsVisible && hasAspect && imageExplicitlyUnselected) return true;
              
              // Controls visible alone is NOT enough (could be stale) - need some video affirmative
              // Require video pill to have SOME selected-looking state or image to be explicitly off
              return false;
            }"""
        )
        if confirmed:
            return True
    except Exception as exc:
        print(f"[grok_cdp] video mode JS probe failed: {exc}")
    
    return False


def _click_video_mode_button_scoped(page) -> bool:
    """t251u/t252u: Click video mode button with strict composer scoping.
    
    t252: User screenshot shows actual UI has "视频" pill (camera icon + text), no role="radio".
    Must detect and click this pill pattern, scoped strictly to composer area.
    
    Safety rules:
    - All selectors scoped to composer area (near chat-input)
    - Match "视频" text in button innerText (actual UI pattern from screenshot)
    - Also try exact aria-label/title matches
    - No generic 'sibling with SVG' heuristic (could click audio/mic/send)
    - Specific video icon attributes only as fallback (lucide-video, data-icon="video")
    - Fail safely if no confident match found
    """
    # Use JS for all button finding to ensure consistent scoping
    try:
        ok = page.evaluate(
            """([vidLabels, vidIconLabels, vidSvgIds, imgLabels]) => {
              const vis = (b) => { const r = b.getBoundingClientRect(); return r.width > 8 && r.height > 8; };
              const labOf = (b) => (b.getAttribute('aria-label') || '').trim();
              const titleOf = (b) => (b.getAttribute('title') || '').trim();
              const textOf = (b) => (b.innerText || '').replace(/\\s+/g, '').trim();
              
              // STRICT: Scope to composer area only (near chat-input)
              const input = document.querySelector('[data-testid="chat-input"]');
              if (!input) return false;
              let scope = input;
              for (let i = 0; i < 6 && scope.parentElement; i++) scope = scope.parentElement;
              
              // Only consider buttons INSIDE the scoped composer container
              const buttons = [...scope.querySelectorAll('button, [role="radio"], [role="tab"]')].filter(vis);
              
              // t252u: Primary strategy - find button with "视频" text (actual UI from screenshot)
              let vidBtn = buttons.find((b) => {
                const t = textOf(b);
                const a = labOf(b);
                // Match "视频" text exactly or as part of button text
                return t === '视频' || a === '视频' || vidLabels.includes(t) || vidLabels.includes(a);
              });
              
              // Fallback: try icon-only aria-label/title matches
              if (!vidBtn) {
                vidBtn = buttons.find((b) => {
                  const a = labOf(b), title = titleOf(b);
                  return vidIconLabels.includes(a) || vidIconLabels.includes(title);
                });
              }
              
              // Last resort: specific SVG icon identifiers on sibling of image button
              if (!vidBtn) {
                const imgBtn = buttons.find((b) => {
                  const t = textOf(b), a = labOf(b);
                  return t === '图片' || a === '图片' || imgLabels.includes(t) || imgLabels.includes(a);
                });
                if (imgBtn) {
                  const parent = imgBtn.parentElement;
                  if (parent) {
                    const siblings = [...parent.children].filter((el) => {
                      const b = el.matches('button') ? el : el.querySelector('button');
                      return b && b !== imgBtn && vis(b);
                    }).map((el) => el.matches('button') ? el : el.querySelector('button'));
                    
                    vidBtn = siblings.find((b) => {
                      if (!b) return false;
                      const svg = b.querySelector('svg');
                      if (!svg) return false;
                      const svgClass = (svg.getAttribute('class') || '').toLowerCase();
                      const svgId = (svg.getAttribute('id') || '').toLowerCase();
                      const dataIcon = (svg.getAttribute('data-icon') || b.getAttribute('data-icon') || '').toLowerCase();
                      const lucideIcon = (svg.getAttribute('data-lucide') || '').toLowerCase();
                      
                      for (const id of vidSvgIds) {
                        if (svgClass.includes(id) || svgId.includes(id) || dataIcon.includes(id) || lucideIcon.includes(id)) {
                          return true;
                        }
                      }
                      const svgLabel = (svg.getAttribute('aria-label') || '').toLowerCase();
                      return svgLabel && (svgLabel.includes('video') || svgLabel.includes('视频'));
                    });
                  }
                }
              }
              
              if (!vidBtn) return false;
              
              // Safety: don't click if this looks like send/mic/attach/remove/audio
              const a = labOf(vidBtn).toLowerCase();
              const t = titleOf(vidBtn).toLowerCase();
              const text = textOf(vidBtn).toLowerCase();
              const dangerLabels = ['send', 'submit', 'mic', 'microphone', 'attach', 'upload', 'remove', 'delete', 'close', 'audio', '发送', '麦克风', '上传', '删除', '音频'];
              for (const d of dangerLabels) {
                if (a.includes(d) || t.includes(d) || text.includes(d)) return false;
              }
              
              vidBtn.click();
              return true;
            }""",
            [list(IMAGINE_VIDEO_MODE_LABELS), list(IMAGINE_VIDEO_ICON_ARIA_LABELS), 
             list(IMAGINE_VIDEO_ICON_SVG_IDS), list(IMAGINE_IMAGE_MODE_LABELS)],
        )
        return bool(ok)
    except Exception as exc:
        print(f"[grok_cdp] video mode JS click failed: {exc}")
        return False


def aspect_for_size(size: str = "", orientation: str = "") -> str:
    """t491u: 项目画面大小 → Grok Imagine 要选的比例。1920x1080 → 16:9，1080x1920 → 9:16，其他按宽高约分
    （选的时候再取页面上最接近的一项）。没有大小时按方向：portrait → 9:16，其他 → 16:9。"""
    m = re.match(r"^\s*(\d+)\s*[x×X*]\s*(\d+)\s*$", str(size or ""))
    if m and int(m.group(1)) > 0 and int(m.group(2)) > 0:
        import math

        w, h = int(m.group(1)), int(m.group(2))
        g = math.gcd(w, h)
        return f"{w // g}:{h // g}"
    return "9:16" if str(orientation or "").strip().lower() == "portrait" else "16:9"


def _ratio_of(text: str):
    """'▯ 2:3' → (2, 3)；没有比例返回 None。"""
    m = _RATIO_RE.search(str(text or ""))
    return (int(m.group(1)), int(m.group(2))) if m and int(m.group(1)) and int(m.group(2)) else None


def _ratio_text(r) -> str:
    return f"{r[0]}:{r[1]}" if r else ""


def nearest_aspect(target: str, options) -> str:
    """t491u: 在页面给的比例里取和 target 最接近的（按 log(宽/高) 比较）；一样就是它。没有可选项返回 ''。"""
    import math

    t = _ratio_of(target)
    opts = [o for o in (_ratio_of(x) for x in options or []) if o]
    if not t or not opts:
        return ""
    want = math.log(t[0] / t[1])
    best = min(opts, key=lambda o: (abs(math.log(o[0] / o[1]) - want), o))
    return _ratio_text(best)


def _aspect_button(page):
    """宽高比菜单按钮：先 aria-label，再「文字只有 数字:数字」的菜单按钮。找不到返回 None。"""
    def _visible(loc) -> bool:
        try:
            return bool(loc.is_visible())
        except Exception:
            return False

    for lab in IMAGINE_VIDEO_ASPECT_LABELS:
        for sel in (f'button[aria-label="{lab}"]', f'button[aria-label^="{lab}"]'):
            try:
                loc = page.locator(sel)
                n = loc.count()
            except Exception:
                continue
            for i in range(n):
                if _visible(loc.nth(i)):
                    return loc.nth(i)
    for sel in ('button[aria-haspopup="menu"]', 'button'):
        try:
            loc = page.locator(sel)
            n = loc.count()
        except Exception:
            continue
        for i in range(n):
            b = loc.nth(i)
            try:
                txt = (b.inner_text() or "").strip()
            except Exception:
                continue
            if _visible(b) and _ratio_of(txt) and re.fullmatch(r"[^\w]*\d{1,2}\s*[:：]\s*\d{1,2}", txt):
                return b
    return None


def _aspect_of_button(btn) -> str:
    for get in (lambda: btn.inner_text(), lambda: btn.get_attribute("aria-label")):
        try:
            r = _ratio_of(get() or "")
        except Exception:
            r = None
        if r:
            return _ratio_text(r)
    return ""


def _set_aspect(page, aspect: str, status: Status = None) -> bool:
    """t491u: 点宽高比按钮，在弹出的菜单里选 aspect（页面上没有就选最接近的），再读回按钮确认。
    已经是这个比例就不点。找不到按钮 / 选不上只写警告，不让生成失败。返回是否确认是想要的比例。"""
    if not _ratio_of(aspect):
        return False
    btn = _aspect_button(page)
    if btn is None:
        _say(status, f"⚠ 没找到 Grok 的宽高比按钮，比例按页面当前的继续（想要 {aspect}）")
        return False
    cur = _aspect_of_button(btn)
    if cur == _ratio_text(_ratio_of(aspect)):
        _say(status, f"宽高比已是 {cur}")
        return True
    try:
        btn.click(timeout=5000)
        time.sleep(0.5)
        items = page.locator('[role="menuitemradio"], [role="menuitem"], [role="option"]')
        found = []
        for i in range(items.count()):
            it = items.nth(i)
            try:
                if not it.is_visible():
                    continue
                r = _ratio_of(it.inner_text() or "") or _ratio_of(it.get_attribute("aria-label") or "")
            except Exception:
                continue
            if r:
                found.append((_ratio_text(r), it))
        pick = nearest_aspect(aspect, [t for t, _it in found])
        if not pick:
            page.keyboard.press("Escape")
            _say(status, f"⚠ Grok 宽高比菜单里没有比例选项，按页面当前的 {cur or '?'} 继续（想要 {aspect}）")
            return False
        if pick == cur:
            page.keyboard.press("Escape")
            _say(status, f"⚠ Grok 没有 {aspect}，最接近的就是当前的 {cur}")
            return False
        dict(found)[pick].click(timeout=5000)
        time.sleep(0.4)
        now = _aspect_of_button(_aspect_button(page) or btn)
        if now != pick:
            try:
                page.keyboard.press("Escape")
            except Exception:
                pass
            _say(status, f"⚠ Grok 宽高比没设上：想要 {pick}，按钮现在是 {now or '?'}")
            return False
        _say(status, f"宽高比：{cur or '?'} → {now}" + ("" if pick == _ratio_text(_ratio_of(aspect)) else f"（没有 {aspect}，取最接近的）"))
        return pick == _ratio_text(_ratio_of(aspect))
    except Exception as exc:  # noqa: BLE001
        print(f"[grok_cdp] aspect {aspect} failed: {exc}")
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        _say(status, f"⚠ Grok 宽高比没设上（{exc}），按页面当前的继续")
        return False


def _set_video_mode(page, resolution: str, duration: str, status: Status = None, aspect: str = "") -> None:
    """t251u: Robust video mode selection with strict scoping and verification."""
    # Check if already in verified video mode
    if _video_mode_verified(page):
        _say(status, "已在「视频」模式")
    else:
        # Try to click video mode button (scoped to composer)
        clicked = _click_video_mode_button_scoped(page)
        if not clicked:
            raise RuntimeError("没找到 Grok Imagine 的「视频」模式按钮（可以继续手动粘贴）")
        time.sleep(0.8)
        # Verify video mode: must be selected AND image NOT selected
        if not _video_mode_verified(page):
            time.sleep(0.5)
            if not _video_mode_verified(page):
                raise RuntimeError("点击了疑似视频按钮但无法确认视频模式（需视频选中且图片未选中）")
    time.sleep(0.8)
    if not _menu_pick(page, IMAGINE_VIDEO_RES_LABELS, resolution, status):
        raise RuntimeError(f"没能把视频分辨率设成 {resolution}")
    if not _menu_pick(page, IMAGINE_VIDEO_DUR_LABELS, duration, status):
        raise RuntimeError(f"没能把视频时长设成 {duration}")
    if aspect:  # t491u: 宽高比跟项目画面大小（找不到只警告）
        _set_aspect(page, aspect, status)
    _say(status, f"视频模式：{resolution} · {duration}" + (f" · {aspect}" if aspect else ""))


def _video_state(page) -> dict:
    try:
        return page.evaluate(IMAGINE_VIDEO_STATE_JS) or {}
    except Exception as exc:
        print(f"[grok_cdp] video state probe failed: {exc}")
        return {}


def _video_result_ready(st: dict, before: dict) -> bool:
    """True when the Imagine page has a new playable video.

    A finished ``generated_video.mp4`` counts even if the page text still matches
    the old progress check. That check used to read the whole page, so "5%" inside
    the prompt kept the wait going after the video could already be downloaded.
    """
    src = st.get("src") or ""
    old = (before or {}).get("src") or ""
    playable = bool(src) and src != old and st.get("ready") and (st.get("duration") or 0) > 1 and (st.get("vw") or 0) > 0
    if not playable:
        return False
    if not st.get("progress"):
        return True
    return "/generated/" in src and "generated_video" in src


def _wait_video_done(page, before: dict, status: Status, timeout_s: float = IMAGINE_VIDEO_TIMEOUT_S) -> dict:
    """Done when :func:`_video_result_ready` stays true for two polls."""
    _say(status, "等待生成视频（可能要几分钟）…")
    started = time.monotonic()
    stable = 0
    last_say = 0.0
    last = {}
    old_src = before.get("src") or ""
    while time.monotonic() - started < timeout_s:
        st = _video_state(page)
        last = st
        moved = (st.get("postId") and st.get("postId") != before.get("postId")) or (
            (st.get("thumbCount") or 0) > (before.get("thumbCount") or 0)
        )
        if moved and not st.get("progress") and not (st.get("src") and st.get("src") != old_src and st.get("ready")):
            # Generation may be finished but focus still on the input thumbnail.
            try:
                page.evaluate(IMAGINE_FOCUS_NEWEST_THUMB_JS)
            except Exception:
                pass
            time.sleep(1.0)
            st = _video_state(page)
            last = st
        ready = _video_result_ready(st, before)
        stable = stable + 1 if ready else 0
        if stable >= 2:
            return st
        el = time.monotonic() - started
        if el - last_say >= 30:
            _say(status, f"等待生成视频 … {int(el)} 秒")
            last_say = el
        time.sleep(3.0)
    raise RuntimeError(
        f"等了 {int(timeout_s // 60)} 分钟 Grok 视频还没好（progress={last.get('progress')}, video={bool(last.get('src'))}）"
    )


def _unique_video_path(dest_dir: str) -> str:
    os.makedirs(dest_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    path = os.path.join(dest_dir, f"grok_video_{stamp}.mp4")
    n = 2
    while os.path.exists(path):
        path = os.path.join(dest_dir, f"grok_video_{stamp}_{n}.mp4")
        n += 1
    return path


def _save_video(page, st: dict, dest_dir: str, status: Status = None) -> str:
    """Fetch the focused <video> src (blob: or https). Fallback: the 下载 button in the action row."""
    path = _unique_video_path(dest_dir)
    src = st.get("src") or ""
    data = b""
    if src:
        try:
            _say(status, "下载生成的视频 …")
            data = base64.b64decode(page.evaluate(FETCH_AS_B64_JS, src))
        except Exception as exc:
            print(f"[grok_cdp] in-page video fetch failed ({exc})")
            if src.startswith("http"):
                try:
                    import requests

                    r = requests.get(src, cookies=_bt()._grok_cdp_cookies_for_download(page.context), timeout=300)
                    r.raise_for_status()
                    data = r.content
                except Exception as exc2:
                    print(f"[grok_cdp] requests video fetch failed ({exc2})")
    if len(data) > 10_000:
        with open(path, "wb") as f:
            f.write(data)
        return path
    _say(status, "用「下载」按钮保存视频 …")
    with page.expect_download(timeout=120_000) as dl_info:
        clicked = page.evaluate(IMAGINE_CLICK_COPY_JS.replace("copyLabels.includes", "downloadLabels.includes"),
                                [list(IMAGINE_DOWNLOAD_LABELS), list(IMAGINE_DOWNLOAD_LABELS)])
        if not clicked:
            raise RuntimeError("没找到视频的「下载」按钮")
    dl_info.value.save_as(path)
    return path


def run_imagine_video(prompt: str, dest_dir: str, status: Status = None, *,
                      resolution: str = "720p", duration: str = "10s", aspect: str = "") -> str:
    """Prepared Imagine tab (image attached): prompt, 视频 mode 720p/15s, submit, wait, save mp4 → path.
    t491u: aspect = 宽高比（例如 16:9），'' = 不改页面上的。"""
    try:  # t244: 最重要的禁字幕行必须是第一行（发送前最后一道保障）
        from config_prompt import ensure_video_no_subtitle_first_line
        prompt = ensure_video_no_subtitle_first_line(prompt)
    except Exception as _e:  # noqa: BLE001
        print(f"[Grok Video] 禁字幕第一行注入跳过：{_e}")
    prompt = _to_simplified(prompt)  # t210u: 送出前转简体
    bt = _bt()
    prompt = (prompt or "").strip()
    if not prompt:
        raise RuntimeError("提示词是空的")
    if not dest_dir:
        raise RuntimeError("没有给视频的保存目录")
    port = ensure_chrome(status)
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        page = _imagine_page(ctx, want_image=True)
        if page is None:
            raise RuntimeError("没找到已贴好图片的 Grok Imagine 标签")
        page.bring_to_front()
        _set_video_mode(page, resolution, duration, status, aspect=aspect)
        _say(status, "粘贴提示词 …")
        bt._grok_paste_prompt_cdp(page, prompt, append=True)
        before = _video_state(page)
        _imagine_submit(page, status)
        st = _wait_video_done(page, before, status)
        path = _save_video(page, st, dest_dir, status)
        _say(status, f"视频已保存：{os.path.basename(path)}")
        return path


def make_video(prompt: str, image_path: str, dest_dir: str, status: Status = None, *,
               resolution: str = "720p", duration: str = "10s", aspect: str = "16:9") -> str:
    """Grok Imagine image→video: attach ``image_path`` + ``prompt``; returns the saved mp4 path.
    t491u: ``aspect`` = 项目画面比例（aspect_for_size），'' = 不改页面上的。"""
    try:  # t244: 最重要的禁字幕行必须是第一行（发送前最后一道保障）
        from config_prompt import ensure_video_no_subtitle_first_line
        prompt = ensure_video_no_subtitle_first_line(prompt)
    except Exception as _e:  # noqa: BLE001
        print(f"[Grok Video] 禁字幕第一行注入跳过：{_e}")
    prompt = _to_simplified(prompt)  # t210u: 送出前转简体
    prepare_imagine(image_path, status)
    return run_imagine_video(prompt, dest_dir, status, resolution=resolution, duration=duration, aspect=aspect)


def make_image(prompt: str, image_path, status: Status = None, *, aspect: str = ""):
    """Grok Imagine: attach ``image_path`` (one path, or a list: base picture + reference portraits, in order)
    + ``prompt``, generate, return a PIL Image. aspect 如 ``16:9`` 时先选输入框里的比例。"""
    prompt = _to_simplified(prompt)  # t210u: 送出前转简体
    prepare_imagine(image_path, status)
    return run_imagine(prompt, status, aspect=aspect)


def make_image_from_text(prompt: str, status: Status = None):
    """t280: Grok Imagine 文生图（不贴输入图）：打开 Imagine，确认「图片」模式，贴提示词，提交，返回新图（PIL）。

    和 :func:`make_image` 走同一套提交 / 等待 / 取图；任何一步不确定就抛错，调用方（手动窗口）留给人手动粘贴。
    """
    prompt = (_to_simplified(prompt) or "").strip()
    if not prompt:
        raise RuntimeError("提示词是空的")
    bt = _bt()
    port = ensure_chrome(status)
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        from utility import chrome_account

        chrome_account.ensure_known(browser, GROK_IMAGINE_URL, status)
        page = _imagine_page(ctx, want_image=False) or site_page(ctx, "grok.com", GROK_IMAGINE_URL)
        page.bring_to_front()
        _say(status, "打开 Grok Imagine（文生图）…")
        page.goto(GROK_IMAGINE_URL, wait_until="domcontentloaded", timeout=45_000)
        if _logged_out(page):
            raise RuntimeError("Chrome 里的 grok.com 没有登录，请先在这个 Chrome (端口 9222) 里登录 Grok")
        _ensure_image_mode(page, status)  # 绝不生成视频
        _say(status, "粘贴提示词 …")
        bt._grok_paste_prompt_cdp(page, prompt)
        _ensure_image_mode(page, status)
        before_st = _imagine_state(page)
        old = set(page.evaluate(IMAGINE_OUTPUT_IMAGES_JS) or [])
        old.add(before_st.get("src") or "")
        min_thumbs = int(before_st.get("thumbCount") or 0)
        _imagine_submit(page, status)
        st = _imagine_wait_done(page, old, status, min_thumbs=min_thumbs)
        return extract_imagine_result(page, st, status)


# ---- cross-process lock: the Telegram bot and the app share one Chrome ----
# %LOCALAPPDATA%\AIComposer\grok_cdp.lock is held while one grok_cdp operation runs.
# Waits up to LOCK_WAIT_S, then raises so the caller falls back to manual.
import threading as _threading

LOCK_WAIT_S = float(getattr(config, "GROK_CDP_LOCK_WAIT_S", 120) or 120)
LOCK_PATH = os.path.join(os.environ.get("LOCALAPPDATA") or str(Path.home()), "AIComposer", "grok_cdp.lock")
_local_lock = _threading.RLock()
_held = {"depth": 0, "fh": None}


def _try_file_lock(fh) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock_file(fh) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass
    try:
        fh.close()
    except OSError:
        pass


class chrome_lock:
    """Re-entrant within this process (make_image -> prepare_imagine), exclusive across processes."""

    def __init__(self, wait_s: float | None = None, status: Status = None):
        self.wait_s = LOCK_WAIT_S if wait_s is None else float(wait_s)
        self.status = status

    def __enter__(self):
        deadline = time.monotonic() + self.wait_s
        # 只取一次（RLock，同一线程可重入）。取不到时先告诉界面是谁占着，再等。
        # （t77 修：以前先 acquire(0.3) 成功后又 acquire 一次，退出只放一次 → 每次成功都漏一层，锁永远不放。）
        if not _local_lock.acquire(timeout=0.3):
            owner = _held.get("owner") or "未知任务"
            since = _held.get("since")
            age = f"，已占 {int(time.monotonic() - since)} 秒" if since else ""
            _say(self.status, f"Chrome 正被本程序的另一个任务占用（{owner}{age}），排队等待 …")
            if not _local_lock.acquire(timeout=max(0.0, self.wait_s - 0.3)):
                raise RuntimeError(f"Chrome 正被本程序的另一个任务占用（{owner}），等了 {self.wait_s:.0f} 秒；"
                                   "请等那个任务结束（或重开程序）再试")
        if _held["depth"] > 0:
            _held["depth"] += 1
            return self
        try:
            os.makedirs(os.path.dirname(LOCK_PATH), exist_ok=True)
            told = False
            while True:
                fh = open(LOCK_PATH, "a+b")
                if _try_file_lock(fh):
                    _held["fh"] = fh
                    _held["depth"] = 1
                    _held["owner"] = _threading.current_thread().name
                    _held["since"] = time.monotonic()
                    return self
                fh.close()
                if time.monotonic() >= deadline:
                    raise RuntimeError(
                        f"Chrome 正被另一个程序（如 Telegram 机器人）占用，等了 {self.wait_s:.0f} 秒"
                    )
                if not told:
                    _say(self.status, "Chrome 正忙（另一个 Grok 任务），排队等待 …")
                    told = True
                time.sleep(0.5)
        except BaseException:
            _local_lock.release()
            raise

    def __exit__(self, *_exc):
        _held["depth"] -= 1
        if _held["depth"] == 0:
            if _held["fh"] is not None:
                _unlock_file(_held["fh"])
                _held["fh"] = None
            _held["owner"] = None
            _held["since"] = None
        _local_lock.release()
        return False


def _locked(fn):
    import functools

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with chrome_lock(status=kwargs.get("status")):
            return fn(*args, **kwargs)

    return wrapper


ask_text = _locked(ask_text)
extract_last_reply = _locked(extract_last_reply)
prepare_imagine = _locked(prepare_imagine)
fetch_current_imagine_result = _locked(fetch_current_imagine_result)
run_imagine = _locked(run_imagine)
make_image = _locked(make_image)
make_image_from_text = _locked(make_image_from_text)
run_imagine_video = _locked(run_imagine_video)
make_video = _locked(make_video)
