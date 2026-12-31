# -*- coding: utf-8 -*-
"""t527u: Suno Advanced-mode song generation over Chrome CDP (reuses utility.suno_cdp)."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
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


# ---------------- t531u: 每个 clip 单独下载，文件名和内容都对应 clip id ----------------

_EMBEDDED_SONG_RE = re.compile(
    rb"https?://(?:www\.)?suno\.com/song/([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    rb"[0-9a-fA-F]{4}-[0-9a-fA-F]{12})"
)


def _file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def embedded_clip_ids(path: str) -> set:
    """Suno 的 MP3 在 ID3 标签里写有 https://suno.com/song/<clip id>；没有标签时返回空集合。"""
    with open(path, "rb") as f:
        head = f.read(10)
        if len(head) < 10 or head[:3] != b"ID3":
            return set()
        size = 0
        for c in head[6:10]:
            size = (size << 7) | (c & 0x7F)
        if size > 10 * 1024 * 1024:
            return set()
        tag = f.read(size)
    return {m.group(1).decode("ascii").lower() for m in _EMBEDDED_SONG_RE.finditer(tag)}


def verify_story_clips(clips) -> None:
    """挂到故事之前核对：每个文件属于对应的 clip，且不同 clip 的内容不能相同。"""
    by_hash = {}
    seen_ids = set()
    for clip in clips:
        cid = str(clip.get("id") or "").strip().lower()
        path = str(clip.get("path") or "").strip()
        if not path or not os.path.isfile(path):
            raise FileNotFoundError(f"下载的音频文件不存在：{path}")
        if cid:
            if cid in seen_ids:
                raise RuntimeError(f"Suno clip {cid} 重复出现，没有挂到故事。")
            seen_ids.add(cid)
            embedded = embedded_clip_ids(path)
            if embedded and embedded != {cid}:
                raise RuntimeError(
                    f"下载的音频 {os.path.basename(path)} 属于 clip {', '.join(sorted(embedded))}，"
                    f"不是 clip {cid}：没有挂到故事。"
                )
        digest = _file_sha256(path)
        if digest in by_hash:
            other = by_hash[digest]
            raise RuntimeError(
                f"Suno 下载的音频内容重复：clip {other.get('id') or '?'}（{os.path.basename(str(other.get('path') or ''))}）"
                f"和 clip {cid or '?'}（{os.path.basename(path)}）的 SHA-256 相同（{digest[:12]}）。"
                "没有挂到故事，请按 clip id 重新下载。"
            )
        by_hash[digest] = clip


def _story_download_target(dl_dir: str, title: str, cid: str, ext: str = ".mp3") -> str:
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(title or "suno_song")).strip(" .")[:40].strip(" .")
    safe_id = re.sub(r'[^0-9A-Za-z_-]', "_", cid)
    ext = (ext or ".mp3").lower()
    if ext not in (".mp3", ".m4a", ".wav"):
        ext = ".mp3"
    base = os.path.join(dl_dir, f"{stem or 'suno_song'}_{safe_id}")
    path = base + ext
    n = 2
    while os.path.exists(path):
        path = f"{base}_{n}{ext}"
        n += 1
    return path


def _story_dir_state(path: str) -> dict:
    out = {}
    try:
        names = os.listdir(path)
    except OSError:
        return out
    for name in names:
        full = os.path.join(path, name)
        try:
            st = os.stat(full)
        except OSError:
            continue
        if os.path.isfile(full):
            out[name] = (st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)
    return out


def _story_wait_audio(dl_dir: str, before: dict, cid: str, title: str, check: str,
                      timeout_s: float, sleep, now, claimed=None) -> str:
    """只接受这次点击后新建（或改变）且没有被别的 clip 认领的音频，包括「标题 (1).mp3」。"""
    claimed = {os.path.normcase(os.path.abspath(p)) for p in (claimed or ())}
    deadline = now() + max(float(timeout_s), 0.0)
    last = {}
    wrong = []
    while True:
        cur = _story_dir_state(dl_dir)
        fresh = [n for n, sig in cur.items() if n not in before or before[n] != sig]
        pending = any(n.lower().endswith((".crdownload", ".tmp")) for n in fresh)
        ready = []
        wrong = []
        for name in fresh:
            full = os.path.join(dl_dir, name)
            if not name.lower().endswith((".mp3", ".m4a", ".wav")):
                continue
            if os.path.normcase(os.path.abspath(full)) in claimed:
                continue
            sig = cur[name]
            if sig[2] < suno_cdp.MIN_AUDIO_BYTES:
                pending = True
                continue
            stable = last.get(name) == sig
            last[name] = sig
            if not stable:
                pending = True
                continue
            embedded = embedded_clip_ids(full)
            if embedded and embedded != {cid}:
                wrong.append(f"{name}（属于 clip {', '.join(sorted(embedded))}）")
                continue
            if check and embedded != {cid} and not suno_cdp.title_matches(check, name, cid):
                wrong.append(name)
                continue
            ready.append(full)
        if len(ready) > 1:
            exact = [p for p in ready if embedded_clip_ids(p) == {cid}]
            if len(exact) == 1:
                ready = exact
            elif not pending:
                raise RuntimeError(
                    f"「{title}」({cid[:8]}) 下载后出现多个音频，无法确定对应文件："
                    + "、".join(os.path.basename(p) for p in ready)
                )
        if len(ready) == 1 and not pending:
            return ready[0]
        if now() >= deadline:
            if wrong:
                raise RuntimeError(
                    f"「{title}」({cid[:8]}) 下载到的是 {'、'.join(wrong)}，和这个 clip 对不上：没有挂到故事"
                )
            return ""
        sleep(1.0)


def _move_story_download(src: str, dst: str, sleep=time.sleep) -> str:
    """立即改名成带 clip id 的唯一文件；Chrome 刚释放文件时可能短暂占用，稍等重试。"""
    last_exc = None
    for attempt in range(10):
        if os.path.exists(dst):
            raise RuntimeError(f"下载目标已存在，没有覆盖：{dst}")
        try:
            if os.path.splitdrive(os.path.abspath(src))[0].lower() == os.path.splitdrive(os.path.abspath(dst))[0].lower():
                os.rename(src, dst)
            else:
                shutil.move(src, dst)
            return dst
        except PermissionError as exc:
            last_exc = exc
            sleep(0.3)
    raise RuntimeError(f"无法移动下载的音频 {src}：{last_exc}")


def download_story_clip(page, clip: dict, dl_dir: str = "", status: Status = None, *,
                        timeout_s: float = suno_cdp.DOWNLOAD_TIMEOUT_S, sleep=time.sleep,
                        now=time.monotonic, claimed=None) -> str:
    """按 clip id 下载一首歌，立刻保存为唯一的 <标题>_<clip id>.mp3。

    CDP 连接的 Chrome：让 Chrome 直接写进这个 clip 专属的空文件夹（Suno 是 blob 下载，
    Playwright save_as 在已打开的 Chrome 上可能得到空文件），完成后再移动。
    其他页面：page.expect_download() → download.save_as(唯一路径)，接不到再看文件夹。
    """
    cid = str(clip.get("id") or "").strip().lower()
    if not cid:
        raise RuntimeError("Suno clip 缺少 id，无法确定要下载哪一首。")
    title = str(clip.get("title") or cid[:8])
    check = str(clip.get("title") or "")
    dl_dir = os.path.abspath(dl_dir or downloads_dir())
    os.makedirs(dl_dir, exist_ok=True)
    safe_id = re.sub(r'[^0-9A-Za-z_-]', "_", cid)[:36]
    stage = tempfile.mkdtemp(prefix=f".suno_{safe_id}_", dir=dl_dir)
    session = None
    clicked = []
    fatal = None

    def trigger():
        nonlocal clicked
        if not suno_cdp._open_more_menu(page, cid):
            raise RuntimeError("没打开对应 clip 的 More options 菜单")
        sleep(0.6)
        clicked = suno_cdp._menu_download_clicks(page, sleep=sleep, now=now, title=check)
        if not clicked:
            raise RuntimeError("菜单里没有 Download")

    def finish(src: str, move: bool = True) -> str:
        if not os.path.isfile(src) or os.path.getsize(src) < suno_cdp.MIN_AUDIO_BYTES:
            raise RuntimeError(f"「{title}」({cid[:8]}) 下载的音频为空或不完整")
        if move:
            dst = _story_download_target(dl_dir, title, cid, os.path.splitext(src)[1])
            path = _move_story_download(src, dst, sleep=sleep)
        else:
            path = src
        embedded = embedded_clip_ids(path)
        if embedded and embedded != {cid}:
            try:
                os.remove(path)
            except OSError:
                pass
            raise RuntimeError(
                f"「{title}」下载到的音频属于 clip {', '.join(sorted(embedded))}，不是 clip {cid}：没有挂到故事"
            )
        if claimed is not None:
            claimed.add(os.path.normcase(os.path.abspath(path)))
        _say(status, f"已下载 clip {cid[:8]}：{os.path.basename(path)}")
        return path

    try:
        _say(status, f"下载「{title}」（{cid[:8]}）…")
        session = suno_cdp.arm_chrome_downloads(page, stage)
        before = _story_dir_state(stage)
        shared_before = _story_dir_state(dl_dir)
        if session is not None:
            try:
                trigger()
            except Exception as exc:  # noqa: BLE001
                if "不是「" in str(exc):
                    raise RuntimeError(f"「{title}」没有下载：{exc}") from exc
                print(f"[story_suno_cdp] 下载没点完（点过：{clicked}）：{exc}")
            finally:
                suno_cdp._close_menus(page)

            got = _story_wait_audio(
                stage, before, cid, title, check,
                timeout_s if clicked else 0.0, sleep, now,
            )
            if got:
                return finish(got)
            # Chrome 没有写进专属文件夹时，只接受这次操作后在「下载」里新出现的文件。
            got = ""
            changed = _story_dir_state(dl_dir)
            if any(k not in shared_before or shared_before[k] != v
                   for k, v in changed.items() if k.lower().endswith((".mp3", ".m4a", ".wav"))):
                got = _story_wait_audio(
                    dl_dir, shared_before, cid, title, check, 2.0, sleep, now, claimed=claimed,
                )
            if got:
                return finish(got)
            raise RuntimeError(f"「{title}」({cid[:8]}) 没有下载下来（点过：{'、'.join(clicked) or '无'}）")

        saved = ""
        try:
            with page.expect_download(timeout=timeout_s * 1000) as info:
                trigger()
            dl = info.value
            suggested = str(getattr(dl, "suggested_filename", "") or f"{title}.mp3")
            ext = os.path.splitext(suggested)[1].lower()
            if ext and ext not in (".mp3", ".m4a", ".wav"):
                fatal = RuntimeError(f"「{title}」({cid[:8]}) 下载到的是「{suggested}」，不是音频格式")
                raise fatal
            saved = os.path.join(stage, f"{safe_id}{ext or '.mp3'}")
            dl.save_as(saved)
        except Exception as exc:  # noqa: BLE001
            if fatal is not None:
                raise fatal
            if "不是「" in str(exc):
                raise RuntimeError(f"「{title}」没有下载：{exc}") from exc
            print(f"[story_suno_cdp] 下载事件没接住（点过：{clicked}）：{exc}")
        finally:
            suno_cdp._close_menus(page)

        if saved and os.path.isfile(saved) and os.path.getsize(saved) >= suno_cdp.MIN_AUDIO_BYTES:
            embedded = embedded_clip_ids(saved)
            if check and embedded != {cid} and not suno_cdp.title_matches(check, suggested, cid):
                raise RuntimeError(
                    f"「{title}」({cid[:8]}) 下载到的是「{suggested}」，和标题对不上：没有挂到故事"
                )
            return finish(saved)

        got = _story_wait_audio(
            dl_dir, shared_before, cid, title, check,
            suno_cdp.FOLDER_WAIT_S if clicked else 0.0, sleep, now, claimed=claimed,
        )
        if got:
            return finish(got)
        raise RuntimeError(f"「{title}」({cid[:8]}) 没有下载下来（点过：{'、'.join(clicked) or '无'}）")
    finally:
        try:
            if session is not None:
                suno_cdp.restore_chrome_downloads(session)
        finally:
            shutil.rmtree(stage, ignore_errors=True)


def download_story_clips(page, clips, dl_dir: str = "", status: Status = None, *,
                         sleep=time.sleep, now=time.monotonic) -> list:
    """逐个下载并返回带 id 和唯一 path 的记录；任何一个失败都报错，避免错配。"""
    dl_dir = dl_dir or downloads_dir()
    claimed = set()
    out = []
    ids = set()
    for clip in clips:
        cid = str(clip.get("id") or "").strip().lower()
        if not cid or cid in ids:
            raise RuntimeError(f"Suno clip id 缺失或重复：{cid or '(空)'}，没有挂到故事。")
        ids.add(cid)
        path = download_story_clip(
            page, clip, dl_dir, status, sleep=sleep, now=now, claimed=claimed,
        )
        out.append({**clip, "id": cid, "path": path})
    verify_story_clips(out)
    _say(status, f"Suno 完成：{len(out)} 个不同的音频已按 clip id 保存")
    return out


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
    downloaded = download_story_clips(page, fresh, dl_dir, status, sleep=sleep, now=now)
    clips_out = []
    for clip in downloaded:
        cid = str(clip.get("id") or "").lower()
        clips_out.append({
            "id": cid,
            "url": f"https://suno.com/song/{cid}" if cid else "",
            "title": str(clip.get("title") or title or "").strip(),
            "duration": str(clip.get("duration") or "").strip(),
            "path": clip["path"],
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
