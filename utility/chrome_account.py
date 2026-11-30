"""Chrome 账户（HermesChromeCDP 里的 profile）切换：同一个 --user-data-dir、同一个 CDP 端口 9222。

做法：选了别的账户时，用同一个 --user-data-dir 再跑一次 chrome.exe --profile-directory=<目录> <网址>。
Chrome 已经开着，会把它交给正在跑的那个实例，在那个 profile 里开一个新窗口；CDP 里就多一个标签。
每个标签的 Target.getTargetInfo 里有 browserContextId（每个 profile 一个），记下「profile → browserContextId」，
之后挑标签、开新标签都按它来（Playwright connect_over_cdp 不一定把别的 profile 分成单独的 context）。

t473u：以前只有「这个进程自己用 chrome.exe 开过别的账户窗口」才记得它的 browserContextId；
Chrome 里已经开着的 ocreativeteen 窗口（Suno 在那里）不认识，就被当成 Tom 的——Grok 修图于是用了
ocreativeteen 窗口里的 grok.com 标签（site_page 还会把 Tom 自己的 grok 标签当「重复」关掉）。
现在 learn_contexts() 从新标签页 / Google 页面右上角的账户（aria-label 里的邮箱）认出每个 browserContextId
是哪个账户，记在内存和 %TEMP%\aic_chrome_contexts.json（按这次 Chrome 运行的 ws 地址区分）。
Tom 的 context 认出来以后，Tom 只用那个 context 的标签、新标签也开在那里；use() 改成按线程（Suno 线程切到
ocreativeteen 不会影响同时在跑的 Grok 线程）。

t486u（MWCA-11「没等到 ocreativeteen@gmail.com 的 Chrome 窗口（25 秒）」）：缓存里 ocreativeteen 的 browserContextId
（7787…）已经不在这次 Chrome 里了，Suno 标签实际在另一个 context（75C8…）。new_page() 先用旧 id 开标签失败，再用
chrome.exe 开窗口——窗口开出来了（所以 Chrome 里多了 Create | Suno 标签），但等待条件还要求「context == 旧 id」，
永远对不上，25 秒后报错。ocreativeteen 那边只有 suno.com 标签、没有新标签页 / Google 页面，learn_contexts() 也认不回来。
现在：① 扫描时用 Target.getTargets 看这次 Chrome 里还有哪些 context，缓存里不存在的 id 丢掉；② 只在某个账户用的网站
（SITE_ACCOUNTS：suno.com → ocreativeteen）开着、又不在 Tom 的 context 里的标签，也算那个账户的 context；
③ 已知 id 开标签失败就当它过期，等新窗口时不再要求旧 id（只要求不在 Tom 的 context）；④ recent_rank()：按 CDP /json 的
顺序（Chrome 按最近活动排）给标签排先后，几个可用标签时用最近活动的那个。

用法（工作线程里，chrome_lock 之内或之外都行）：
    with chrome_account.use("oct"):
        grok_cdp.make_image(...)
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import config

TOM = "tom"
OCT = "oct"
ACCOUNTS = (
    (TOM, "Tom（当前账户）"),
    (OCT, "ocreativeteen@gmail.com"),
)
ACCOUNT_EMAILS = {TOM: "bjtombj2023@gmail.com", OCT: "ocreativeteen@gmail.com"}
# t130u: 按邮箱找不到时，再按 Local State 的显示名 / gaia_name 找（小写包含）
ACCOUNT_NAMES = {TOM: ("tom bj", "your chrome"), OCT: ("org creative", "org")}
# profile 目录名：环境变量优先；然后按邮箱 / 显示名在 Local State 里找；都找不到用这里的默认值。
# （2026-10 HermesChromeCDP：Default = bjtombj2023 / tom bj，Profile 2 = ocreativeteen / Org Creative）
DEFAULT_PROFILE_DIRS = {TOM: "Default", OCT: "Profile 2"}
PROFILE_ENV = {TOM: "CHROME_PROFILE_TOM", OCT: "CHROME_PROFILE_OCT"}
OPEN_WAIT_S = 25.0

_local = threading.local()  # t473u: 当前账户按线程记（以前是全进程共用一个）
_ctx_ids: dict = {}  # (browser key, profile dir) -> browserContextId
_learned: dict = {}  # browser key -> 上次扫描的 time.monotonic()
LEARN_EVERY_S = 20.0
CONTEXT_CACHE = Path(tempfile.gettempdir()) / "aic_chrome_contexts.json"
# 新标签页 / Google 页面右上角头像：aria-label="Google Account: 名字 (邮箱)"
ACCOUNT_EMAIL_JS = """() => [...document.querySelectorAll('a[aria-label*="@"],[aria-label*="Google Account"],img[alt*="@"]')]
  .map(e => e.getAttribute('aria-label') || e.getAttribute('alt') || '').slice(0, 6)"""
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# t486u: 只在这个账户里用的网站：开着它、又不在 Tom 的 context 里的标签 → 那个 context 就是这个账户
SITE_ACCOUNTS = {"suno.com": OCT}


def user_data_dir() -> str:
    path = (getattr(config, "CHROME_CDP_USER_DATA_DIR", "") or "").strip()
    return os.path.expandvars(path) if path else str(Path.home() / "AppData" / "Local" / "HermesChromeCDP")


def chrome_exe() -> str:
    return (getattr(config, "CHROME_EXE", "") or "").strip() or r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def normalize(name: str) -> str:
    name = (name or "").strip().lower()
    return name if name in dict(ACCOUNTS) else TOM


def label(name: str) -> str:
    return dict(ACCOUNTS).get(normalize(name), name)


def profile_dir(name: str) -> str:
    """账户 → --profile-directory。找不到（还没建这个 profile）返回 ""。"""
    name = normalize(name)
    env = (os.environ.get(PROFILE_ENV[name]) or "").strip()
    if env:
        return env
    email = ACCOUNT_EMAILS.get(name, "").lower()
    try:
        data = json.loads((Path(user_data_dir()) / "Local State").read_text(encoding="utf-8"))
        cache = (data.get("profile") or {}).get("info_cache") or {}
    except Exception as exc:  # noqa: BLE001
        print(f"[chrome_account] Local State 读不出来：{exc}")
        cache = None
    if isinstance(cache, dict):
        if email:
            for dirname, info in cache.items():
                if isinstance(info, dict) and str(info.get("user_name") or "").strip().lower() == email:
                    return str(dirname)
        for want in ACCOUNT_NAMES.get(name, ()):
            for dirname, info in cache.items():
                if not isinstance(info, dict) or str(info.get("user_name") or "").strip():
                    if not isinstance(info, dict):
                        continue
                names = {str(info.get("gaia_name") or "").strip().lower(), str(info.get("name") or "").strip().lower()}
                if want in names:
                    return str(dirname)
        # Local State 里有这个默认目录才用（没建过的 profile 不要假装有）
        d = DEFAULT_PROFILE_DIRS.get(name, "")
        return d if d and d in cache else ""
    return DEFAULT_PROFILE_DIRS.get(name, "")


def missing_profile_message(name: str) -> str:
    return (
        f"HermesChromeCDP 里还没有登录 {label(name)} 的 Chrome 用户。\n"
        "在 9222 那个 Chrome 窗口右上角头像 → 添加 → 用这个 Google 账户登录，建好后再试。"
    )


@contextlib.contextmanager
def use(name: str):
    """这段时间里 Grok / Gemini 的 CDP 操作用这个账户。"""
    old = getattr(_local, "active", "")
    _local.active = normalize(name) if name else ""
    try:
        yield
    finally:
        _local.active = old


def active() -> str:
    return getattr(_local, "active", "") or TOM


def _browser_key(browser) -> str:
    """同一次 Chrome 运行里不变的键：CDP /json/version 的 webSocketDebuggerUrl（Chrome 重开就变）。
    每次任务都会重新 connect_over_cdp，所以不能用 id(browser)。"""
    try:
        import urllib.request

        port = int(getattr(config, "GROK_CDP_PORT", 9222) or 9222)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=3) as resp:
            ws = str((json.loads(resp.read().decode("utf-8")) or {}).get("webSocketDebuggerUrl") or "")
        if ws:
            return ws
    except Exception:  # noqa: BLE001
        pass
    return "chrome"


def _page_ctx_id(page) -> str:
    try:
        s = page.context.new_cdp_session(page)
        try:
            info = s.send("Target.getTargetInfo") or {}
        finally:
            try:
                s.detach()
            except Exception:  # noqa: BLE001
                pass
        return str((info.get("targetInfo") or {}).get("browserContextId") or "")
    except Exception:  # noqa: BLE001
        return ""


def _all_pages(browser) -> list:
    out = []
    for ctx in list(browser.contexts or []):
        for pg in list(ctx.pages):
            try:
                if not pg.is_closed():
                    out.append(pg)
            except Exception:  # noqa: BLE001
                continue
    return out


def _cdp_port() -> int:
    try:
        return int(getattr(config, "GROK_CDP_PORT", 9222) or 9222)
    except Exception:  # noqa: BLE001
        return 9222


def _live_page_contexts(browser):
    """t486u: 这次 Chrome 里所有标签 {targetId: browserContextId}；读不出来返回 None（那就不清缓存）。"""
    try:
        cdp = browser.new_browser_cdp_session()
        try:
            infos = (cdp.send("Target.getTargets") or {}).get("targetInfos") or []
        finally:
            try:
                cdp.detach()
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        return None
    out = {}
    for t in infos:
        if isinstance(t, dict) and t.get("type") == "page" and t.get("targetId"):
            out[str(t["targetId"])] = str(t.get("browserContextId") or "")
    return out or None


def recent_rank(port: int = 0) -> dict:
    """t486u: {targetId: 名次}，0 = 最近活动的标签（CDP /json 列表 Chrome 按最近活动时间排）。读不出来返回 {}。"""
    try:
        import urllib.request

        with urllib.request.urlopen(f"http://127.0.0.1:{port or _cdp_port()}/json", timeout=3) as resp:
            items = json.loads(resp.read().decode("utf-8")) or []
    except Exception:  # noqa: BLE001
        return {}
    pages = [str(t.get("id") or "") for t in items if isinstance(t, dict) and t.get("type") == "page"]
    return {tid: i for i, tid in enumerate(pages) if tid}


def _site_account(url: str) -> str:
    host = (url or "").lower().split("//", 1)[-1].split("/", 1)[0].split(":", 1)[0]
    for site, name in SITE_ACCOUNTS.items():
        if host == site or host.endswith("." + site):
            return name
    return ""


def forget(key: str, name: str) -> None:
    """t486u: 这个账户的 browserContextId 不可用了（context 不在了）：丢掉，下次重新认。"""
    pdir = profile_dir(name) or DEFAULT_PROFILE_DIRS.get(normalize(name), "")
    if _ctx_ids.pop((key, pdir), None):
        print(f"[chrome_account] {label(name)} 记下的 browserContextId 已经不在这次 Chrome 里，丢掉重认")
        _save_cache(key)


def _other_ids(browser, key: str = "") -> set:
    """非 Tom 账户已知的 browserContextId。"""
    key = key or _browser_key(browser)
    tom_dir = profile_dir(TOM)
    return {v for (k, d), v in _ctx_ids.items() if k == key and d != tom_dir and v}


def account_for_email(email: str) -> str:
    email = str(email or "").strip().lower()
    for name, em in ACCOUNT_EMAILS.items():
        if em.lower() == email:
            return name
    return ""


def emails_in(texts) -> set:
    out = set()
    for t in texts or []:
        out.update(e.lower() for e in _EMAIL_RE.findall(str(t or "")))
    return out


def _page_emails(page) -> set:
    found = set()
    for fr in list(getattr(page, "frames", None) or [page]):
        try:
            found |= emails_in(fr.evaluate(ACCOUNT_EMAIL_JS) or [])
        except Exception:  # noqa: BLE001
            continue
    return found


def _probe_page(url: str) -> bool:
    """只看新标签页和 Google 自己的页面（右上角有账户头像），别的网站不去读。"""
    u = (url or "").lower()
    if u.startswith(("chrome://new-tab-page", "chrome://newtab")):
        return True
    host = u.split("//", 1)[-1].split("/", 1)[0]
    return host == "google.com" or host.endswith(".google.com")


def _load_cache(key: str) -> None:
    try:
        data = json.loads(CONTEXT_CACHE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return
    for pdir, cid in ((data or {}).get(key) or {}).items():
        if cid and not _ctx_ids.get((key, pdir)):
            _ctx_ids[(key, pdir)] = cid


def _save_cache(key: str) -> None:
    try:
        data = json.loads(CONTEXT_CACHE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except Exception:  # noqa: BLE001
        data = {}
    data = {k: v for k, v in data.items() if k == key}  # 只留这次 Chrome 运行的
    data[key] = {d: v for (k, d), v in _ctx_ids.items() if k == key and v}
    try:
        CONTEXT_CACHE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        print(f"[chrome_account] 记不下 context 对照：{exc}")


def remember(key: str, name: str, ctx_id: str) -> None:
    """记下「账户 → browserContextId」；同一个 context 不能同时算两个账户。"""
    pdir = profile_dir(name) or DEFAULT_PROFILE_DIRS.get(normalize(name), "")
    if not (key and pdir and ctx_id):
        return
    for (k, d), v in list(_ctx_ids.items()):
        if k == key and v == ctx_id and d != pdir:
            del _ctx_ids[(k, d)]
    _ctx_ids[(key, pdir)] = ctx_id


def learn_contexts(browser, *, force: bool = False, now=time.monotonic) -> dict:
    """t473u：从新标签页 / Google 页面上的登录邮箱认出每个 browserContextId 是哪个账户。返回 {账户: context id}。"""
    key = _browser_key(browser)
    _load_cache(key)
    t = now()
    if force or t - _learned.get(key, -1e9) >= LEARN_EVERY_S:
        _learned[key] = t
        live = _live_page_contexts(browser)
        if live is not None:  # t486u: 缓存里这次 Chrome 已经没有的 context 丢掉
            alive = set(live.values())
            stale = [(k, d) for (k, d), v in _ctx_ids.items() if k == key and v not in alive]
            for kd in stale:
                del _ctx_ids[kd]
            if stale:
                print(f"[chrome_account] 丢掉 {len(stale)} 个已经不在的 browserContextId：{[d for _k, d in stale]}")
                _save_cache(key)
        seen = {}
        pages = _all_pages(browser)
        for pg in pages:
            try:
                if not _probe_page(pg.url):
                    continue
            except Exception:  # noqa: BLE001
                continue
            cid = _page_ctx_id(pg)
            if not cid or cid in seen:
                continue
            names = {account_for_email(e) for e in _page_emails(pg)} - {""}
            if len(names) == 1:
                seen[cid] = names.pop()
        # t486u: 只在某个账户用的网站（suno.com → ocreativeteen）：不在 Tom 的 context 里，就是那个账户的
        tom_id = next((c for c, n in seen.items() if n == TOM), "") or _ctx_ids.get((key, profile_dir(TOM)), "")
        if tom_id:
            for pg in pages:
                try:
                    site = _site_account(pg.url)
                except Exception:  # noqa: BLE001
                    continue
                if not site or site == TOM or site in seen.values():
                    continue
                cid = _page_ctx_id(pg)
                if cid and cid != tom_id and cid not in seen:
                    seen[cid] = site
        for cid, name in seen.items():
            remember(key, name, cid)
        if seen:
            _save_cache(key)
    return {name: _ctx_ids.get((key, profile_dir(name))) for name, _l in ACCOUNTS
            if _ctx_ids.get((key, profile_dir(name)))}


def context_id(browser, name: str) -> str:
    return learn_contexts(browser).get(normalize(name), "") or ""


def page_matches(page) -> bool:
    """这个标签属于当前账户吗？认得出这个账户的 context 就只认它；Tom 认不出时：不属于任何已知的其他账户。"""
    name = active()
    try:
        browser = page.context.browser
    except Exception:  # noqa: BLE001
        return name == TOM
    if browser is None:
        return name == TOM
    known = learn_contexts(browser)
    cid = _page_ctx_id(page)
    if known.get(name):
        return cid == known[name]
    if name == TOM:
        others = _other_ids(browser)
        return not others or cid not in others
    return False


def filter_pages(pages) -> list:
    return [p for p in pages if page_matches(p)]


def _pump(browser, seconds: float) -> None:
    """等一会儿，同时让 Playwright（同步 API）处理事件：只用 time.sleep 的话新开的标签永远进不了 ctx.pages。"""
    for pg in _all_pages(browser):
        try:
            pg.wait_for_timeout(seconds * 1000)
            return
        except Exception:  # noqa: BLE001
            continue
    time.sleep(seconds)


def _wait_page(browser, pred, timeout_s: float):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        for pg in _all_pages(browser):
            if pred(pg):
                return pg
        _pump(browser, 0.5)
    return None


def _open_in_context(browser, ctx_id: str, url: str):
    try:
        cdp = browser.new_browser_cdp_session()
        res = cdp.send("Target.createTarget", {"url": url or "about:blank", "browserContextId": ctx_id})
        tid = str(res.get("targetId") or "")
        return _wait_page(browser, lambda p: _target_id(p) == tid, 15.0)
    except Exception as exc:  # noqa: BLE001
        print(f"[chrome_account] 在已知 profile 里开标签失败：{exc}")
        return None


def new_page(browser, url: str, status=None):
    """在当前账户里开一个新标签打开 url，返回 Playwright Page。
    t473u：Tom 也一样用 chrome.exe --profile-directory=<Tom 的目录> 开（Tom 是 Chrome 启动时的默认 profile，
    CDP 的 Target.createTarget 找不到它的 context；不带 context 的 ctx.new_page() 会开在「最后用过的」profile 里，
    Suno 用过 ocreativeteen 之后 Grok 的新标签就跑到 ocreativeteen 那边去了）。"""
    name = active()
    pdir = profile_dir(name)
    if not pdir:
        if name == TOM:
            return None  # 没有 Local State：照旧 ctx.new_page()
        raise RuntimeError(missing_profile_message(name))
    learn_contexts(browser)
    key = (_browser_key(browser), pdir)
    ctx_id = _ctx_ids.get(key)
    if ctx_id and name != TOM:
        page = _open_in_context(browser, ctx_id, url)
        if page is not None:
            return page
        forget(key[0], name)  # t486u: 开不了 = 这个 context 不在了；别再拿它当等新窗口的条件
        ctx_id = ""
    # 第一次（或 context 不在了）：chrome.exe --profile-directory 交给正在跑的 Chrome，开一个新窗口
    before = {id(p) for p in _all_pages(browser)}
    if callable(status):
        try:
            status(f"用 {label(name)} 打开 Chrome 窗口 …")
        except Exception:  # noqa: BLE001
            pass
    subprocess.Popen(
        [chrome_exe(), f"--user-data-dir={user_data_dir()}", f"--profile-directory={pdir}", url or "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    host = (url or "").split("//")[-1].split("/")[0]
    want_id = ctx_id or ""
    tom_id = "" if name == TOM else (_ctx_ids.get((key[0], profile_dir(TOM))) or "")

    def _fresh(p) -> bool:
        if id(p) in before or (host and host not in (p.url or "")):
            return False
        if want_id:
            return _page_ctx_id(p) == want_id
        return not tom_id or _page_ctx_id(p) != tom_id  # t486u: 不知道 id 时：只要不是 Tom 的 context

    page = _wait_page(browser, _fresh, OPEN_WAIT_S)
    if page is None:
        raise RuntimeError(f"没等到 {label(name)} 的 Chrome 窗口（{OPEN_WAIT_S:.0f} 秒）")
    cid = _page_ctx_id(page)
    if not cid:
        raise RuntimeError("新窗口的 browserContextId 读不出来，没法区分账户")
    tom_any = [p for p in _all_pages(browser) if id(p) in before]
    if tom_any and all(_page_ctx_id(p) == cid for p in tom_any[:3]) and pdir != profile_dir(TOM):
        print("[chrome_account] 警告：新窗口和原来的标签 browserContextId 一样，可能没切到另一个 profile")
    if name == TOM or cid != _ctx_ids.get((key[0], profile_dir(TOM))):
        remember(key[0], name, cid)
        _save_cache(key[0])
    return page


def _target_id(page) -> str:
    try:
        s = page.context.new_cdp_session(page)
        try:
            return str(((s.send("Target.getTargetInfo") or {}).get("targetInfo") or {}).get("targetId") or "")
        finally:
            try:
                s.detach()
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        return ""


def ensure_known(browser, url: str, status=None) -> None:
    """非 Tom 账户：还不知道它的 browserContextId 时先开一个窗口认出来。"""
    name = active()
    if name == TOM:
        return
    pdir = profile_dir(name)
    if not pdir:
        raise RuntimeError(missing_profile_message(name))
    if not context_id(browser, name):
        new_page(browser, url, status)
