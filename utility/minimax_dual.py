"""MiniMax 双机：I12700 @ 192.168.1.36 + asus-ai @ 192.168.1.185。

2026-12-08g: ComfyUI 和 tela 两种都能双机。全集里每台一个工人，每台同时只做一场；
场按顺序排队，哪台先空出来就拿下一场（动态分配，不再固定轮流）。一场里拆开的几段 / 几节
都留在拿到这一场的那台。一台连不上就不再给它分场，失败的场换另一台再试一次；两台都不行才报失败。
生成、下载在工人线程里，导入（原声 · Clip · 替换）通过 post 回主线程、一场一场地做。
"""
import os
import threading
import time
from collections import deque

import requests

import config

DUAL_KEY = "minimax_dual"
_PREF_LAST = "minimax_dual_last"
_pick_lock = threading.Lock()


def dual_servers(backend=None, engine=None) -> list:
    """2026-12-08g: tela → tela bridge 列表；其它 → ComfyUI 列表。
    2026-12-31: engine='pih3' 只返回支持 PI-H3 的 tela 机器；engine='all' 返回 FastH3 + PI-H3 合并列表（去重保序）。"""
    if backend is not None and config.is_tela(backend):
        eng = str(engine or "").strip().lower()
        if eng == "pih3":
            return list(getattr(config, "TELA_PIH3_VARIANTS", {}))
        if eng == "all":
            out = list(config.TELA_VARIANTS)
            for k in getattr(config, "TELA_PIH3_VARIANTS", {}):
                if k not in out:
                    out.append(k)
            return out
        return list(config.TELA_VARIANTS)
    return list(config.MINIMAX_VARIANTS)


def is_ltx25_key(key: str) -> bool:
    return str(key or "").strip().lower() == str(getattr(config, "LTX25_SERVER_KEY", "ltx25_asus_ai")).lower()


def is_longcat_key(key: str) -> bool:
    return str(key or "").strip().lower() == str(getattr(config, "LONGCAT_SERVER_KEY", "longcat_asus_ai")).lower()


def is_infinitetalk_4_key(key: str) -> bool:
    return str(key or "").strip().lower() == str(getattr(config, "INFINITETALK_4_SERVER_KEY", "infinitetalk_4_asus_ai")).lower()


def is_infinitetalk_key(key: str) -> bool:
    return (str(key or "").strip().lower() == str(getattr(config, "INFINITETALK_SERVER_KEY", "infinitetalk_asus_ai")).lower()
            or is_infinitetalk_4_key(key))


def job_video_model(extra, server_key: str = "") -> str:
    """t509u: Determine selected video model (minimax / ltx / longcat) from extra / server_key.
    Explicit extra["video_model"] always wins over video_kind; legacy use_ltx25 / talk without video_model -> ltx."""
    ex = extra or {}
    vm = str(ex.get("video_model") or "").strip().lower()
    if vm in ("minimax", "ltx", "longcat", "infinitetalk", "infinitetalk_4"):
        return vm
    if is_infinitetalk_key(server_key) or bool(ex.get("use_infinitetalk")):
        if is_infinitetalk_4_key(server_key):
            return "infinitetalk_4"
        if bool(ex.get("use_infinitetalk")) and str(ex.get("infinitetalk_steps") or "") == "4":
            return "infinitetalk_4"
        return "infinitetalk"
    if is_longcat_key(server_key) or bool(ex.get("use_longcat")):
        return "longcat"
    if is_ltx25_key(server_key) or bool(ex.get("use_ltx25")):
        return "ltx"
    if str(ex.get("video_kind") or "").strip().lower() == "talk":
        return "ltx"
    return "minimax"


def is_ltx25_job(extra) -> bool:
    return job_video_model(extra) == "ltx"


def is_longcat_job(extra) -> bool:
    return job_video_model(extra) == "longcat"


def server_label(key: str) -> str:
    if is_ltx25_key(key):
        return str(getattr(config, "LTX25_SERVER_LABEL", "LTX-2.5 ComfyUI asus-ai"))
    if is_longcat_key(key):
        return str(getattr(config, "LONGCAT_SERVER_LABEL", "LongCat ComfyUI asus-ai"))
    if is_infinitetalk_4_key(key):
        return str(getattr(config, "INFINITETALK_4_SERVER_LABEL", "InfiniteTalk 4步 ComfyUI asus-ai"))
    if is_infinitetalk_key(key):
        return str(getattr(config, "INFINITETALK_SERVER_LABEL", "InfiniteTalk ComfyUI asus-ai"))
    for table in (config.MINIMAX_VARIANTS, getattr(config, "TELA_VARIANTS", {}), getattr(config, "TELA_PIH3_VARIANTS", {})):
        if key in table:
            return table[key]["label"]
    return str(key)


def server_url(key: str) -> str:
    if is_ltx25_key(key):
        return str(getattr(config, "LTX25_COMFY_URL", "http://192.168.1.185:8188"))
    if is_longcat_key(key):
        return str(getattr(config, "LONGCAT_COMFY_URL", getattr(config, "LTX25_COMFY_URL", "http://192.168.1.185:8188")))
    if is_infinitetalk_key(key):
        return str(getattr(config, "INFINITETALK_COMFY_URL", getattr(config, "LTX25_COMFY_URL", "http://192.168.1.185:8188")))
    if config.is_tela(key):
        return config.tela_variant(key)["url"]
    return config.minimax_variant(key)["url"]


def tela_server_info(url: str, timeout: float = 4.0):
    """tela bridge GET /health → {'load': int, 'engines': set[str]}；连不上返回 None。"""
    try:
        r = requests.get(str(url).rstrip("/") + "/health", timeout=timeout)
        r.raise_for_status()
        d = r.json() or {}
        from utility.tela_video import tela_bridge_engines
        return {
            "load": (1 if d.get("busy") else 0) + int(d.get("queued") or 0),
            "engines": tela_bridge_engines(d),
        }
    except Exception:  # noqa: BLE001
        return None


def tela_queue_load(url: str, timeout: float = 4.0):
    """tela bridge GET /health → 正在跑 + 排队的任务数；连不上返回 None。"""
    info = tela_server_info(url, timeout=timeout)
    return None if info is None else info["load"]


def probe_tela_engines(keys, timeout: float = 4.0) -> dict:
    """并发查多台 tela bridge 的 /health：{key: {'load': int, 'engines': set} 或 None}。"""
    keys = list(keys or [])
    out = {}

    def one(k):
        out[k] = tela_server_info(server_url(k), timeout)

    ts = [threading.Thread(target=one, args=(k,), daemon=True) for k in keys]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout + 2)
    return {k: out.get(k) for k in keys}


def allowed_engines_for_servers(info: dict) -> dict:
    """按配置池 + 动态 /health 能力生成 {server_key: set[engine]}：
    - fasth3 只分配给 TELA_VARIANTS 里的在线机器（不自动把 fasth3 路由给未加入 TELA_VARIANTS 的机器如 AI-ACER）；
    - pih3 只分配给 TELA_PIH3_VARIANTS 里且 /health 报告包含 'pih3' 的在线机器。"""
    pih3_pool = getattr(config, "TELA_PIH3_VARIANTS", {})
    out = {}
    for k, v in (info or {}).items():
        if not v:
            continue
        engs = set()
        reported = set(v.get("engines") or set())
        if k in config.TELA_VARIANTS and ("fasth3" in reported or not reported):
            engs.add("fasth3")
        if k in pih3_pool and "pih3" in reported:
            engs.add("pih3")
        if engs:
            out[k] = engs
    return out


def comfy_queue_load(url: str, timeout: float = 4.0):
    """GET /queue → 正在跑 + 排队的任务数；连不上返回 None。"""
    try:
        r = requests.get(str(url).rstrip("/") + "/queue", timeout=timeout)
        r.raise_for_status()
        d = r.json() or {}
        return len(d.get("queue_running") or []) + len(d.get("queue_pending") or [])
    except Exception:  # noqa: BLE001
        return None


def probe_servers(keys=None, timeout: float = 4.0) -> dict:
    """两台一起查（ComfyUI /queue，tela /health）：{key: 任务数 或 None（连不上）}。"""
    keys = list(keys or dual_servers())
    out = {}

    def one(k):
        if config.is_tela(k):
            out[k] = tela_queue_load(server_url(k), timeout)
        else:
            out[k] = comfy_queue_load(server_url(k), timeout)

    ts = [threading.Thread(target=one, args=(k,), daemon=True) for k in keys]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout + 2)
    return {k: out.get(k) for k in keys}


def rotate_key(servers, last: str = "", index: int = 0) -> str:
    """从上次用过的下一台开始，按顺序取第 index 台。servers 为空返回 ''。"""
    servers = [k for k in servers if k]
    if not servers:
        return ""
    start = (servers.index(last) + 1) % len(servers) if last in servers else 0
    return servers[(start + int(index)) % len(servers)]


def choose_server(loads: dict, last: str = "") -> str:
    """固定轮流：上次用过的下一台。排队多少不影响。连不上的跳过。都连不上返回 ''。"""
    return rotate_key([k for k, v in loads.items() if v is not None], last, 0)


def last_server() -> str:
    try:
        return config.minimax_variant_key(config.load_yt_tools_prefs().get(_PREF_LAST) or "")
    except Exception:  # noqa: BLE001
        return ""


def remember_last(key: str) -> None:
    if not key:
        return
    try:
        config.save_yt_tools_prefs({_PREF_LAST: key})
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ 双机上次用的机器没有记下：{exc}")


def pick_single_server(backend, status=None, engine=None) -> str:
    """2026-12-08g: 单场（不是全集）只用一台：连得上、任务最少的那台（一样多时用第一台）。
    2026-12-31: engine='pih3' 时仅在支持 PI-H3 且 /health 列出 'pih3' 的 tela bridge 里挑。"""
    eng = str(engine or "").strip().lower()
    if eng == "pih3" and config.is_tela(backend):
        keys = dual_servers(backend, engine="pih3")
        info = probe_tela_engines(keys)
        up = [k for k in keys if info.get(k) is not None and "pih3" in (info[k].get("engines") or set())]
        if not up:
            raise RuntimeError("MiniMax PI-H3：没有在线且支持 pih3 的 tela 机器（" + "、".join(server_label(k) for k in keys) + "）")
        key = min(up, key=lambda k: (info[k]["load"], keys.index(k)))
        def _fmt_pih3(k):
            v = info.get(k)
            if v is None:
                return f"{server_label(k)} 连不上"
            if "pih3" not in v["engines"]:
                return f"{server_label(k)} 不支持pih3"
            return f"{server_label(k)} {v['load']} 个任务"
        msg = "MiniMax PI-H3：这一场用 " + server_label(key) + "（" + "，".join(_fmt_pih3(k) for k in keys) + "）"
        print("🎬 " + msg)
        if callable(status):
            status(msg)
        return key
    keys = dual_servers(backend)
    loads = probe_servers(keys)
    up = [k for k in keys if loads.get(k) is not None]
    if not up:
        raise RuntimeError("MiniMax：两台都连不上（" + "、".join(server_label(k) for k in keys) + "）")
    key = min(up, key=lambda k: (loads[k], keys.index(k)))
    msg = "MiniMax：这一场用 " + server_label(key) + "（" + "，".join(
        f"{server_label(k)} {'连不上' if v is None else f'{v} 个任务'}" for k, v in loads.items()) + "）"
    print("🎬 " + msg)
    if callable(status):
        status(msg)
    return key


def pick_dual_server(status=None, backend=None) -> str:
    """下一场用上次的另一台。这一场拆开的几段不要再调，调用方把返回的 key 留住。
    t500u: backend 是 tela 的 key 时只在两台 tela 里挑（以前永远查 ComfyUI 的 8188，tela 双机会误报“两台 ComfyUI 都连不上”）。"""
    with _pick_lock:
        last = last_server()
        loads = probe_servers(dual_servers(backend))
        key = choose_server(loads, last)
        if not key:
            _kind = "tela" if (backend is not None and config.is_tela(backend)) else "ComfyUI"
            _n = "两台" if _kind == "ComfyUI" else f"{len(loads)} 台"
            raise RuntimeError(f"MiniMax 双机：{_n} {_kind} 都连不上（"
                               + "、".join(server_label(k) for k in loads) + "）")
        remember_last(key)
        msg = "MiniMax 双机：用 " + server_label(key) + "（" + "，".join(
            f"{server_label(k)} {'连不上' if v is None else f'{v} 个任务'}" for k, v in loads.items()) + "）"
        print("🎬 " + msg)
        if callable(status):
            status(msg)
        return key


def minimax_generate(prompt, image_path, image_paths, extra, dest_dir, backend, status=None, server_key=None) -> str:
    """t190u: 原来 llm_api 里的 MiniMax 分支（单场提交和双机全集共用）。返回 mp4 路径。
    t503u: 「配说话唱歌」(video_kind == 'talk' 或 extra['use_ltx25']) 走 asus-ai (192.168.1.185) ComfyUI LTX-2.5。"""
    _vmodel = job_video_model(extra, server_key or "")
    if _vmodel == "ltx":
        from utility import ltx25_video as _ltx

        _ex = dict(extra or {})
        _st = status if callable(status) else (lambda m: print("🎬 " + str(m)))
        _img = image_path or (image_paths[0] if image_paths else "")
        _aud = str(_ex.get("scene_audio") or "").strip()
        if not _img:
            raise ValueError("LTX-2.5 没有起始图")
        if not _aud:
            raise ValueError("LTX-2.5 需要场景音频，当前场景没有音频，请改选 MiniMax 或先添加场景音频。")
        _dest = dest_dir or config.WORKING_DIR
        os.makedirs(_dest, exist_ok=True)
        _out = os.path.join(_dest, time.strftime("ltx25_%Y%m%d_%H%M%S") + "_asus_ai.mp4")
        return _ltx.generate_ltx25_video(
            image_path=_img,
            audio_path=_aud,
            prompt=str(prompt or ""),
            output_path=_out,
            orientation=str(_ex.get("orientation") or "landscape"),
            comfy_url=str(getattr(config, "LTX25_COMFY_URL", "http://192.168.1.185:8188")),
            video_kind=str(_ex.get("video_kind") or "talk"),
            cap_seconds=_ex.get("video_cap_seconds"),
            status=_st,
        )
    if _vmodel == "longcat":
        from utility import longcat_video as _lc

        _ex = dict(extra or {})
        _st = status if callable(status) else (lambda m: print("🎬 " + str(m)))
        _img = image_path or (image_paths[0] if image_paths else "")
        _aud = str(_ex.get("scene_audio") or "").strip()
        if not _img:
            raise ValueError("LongCat 没有起始图")
        if not _aud:
            raise ValueError("LongCat 需要场景音频，当前场景没有音频，请改选 MiniMax 或先添加场景音频。")
        _dest = dest_dir or config.WORKING_DIR
        os.makedirs(_dest, exist_ok=True)
        _out = os.path.join(_dest, time.strftime("longcat_%Y%m%d_%H%M%S") + "_asus_ai.mp4")
        return _lc.generate_longcat_video(
            image_path=_img,
            audio_path=_aud,
            prompt=str(prompt or ""),
            output_path=_out,
            orientation=str(_ex.get("orientation") or "landscape"),
            comfy_url=str(getattr(config, "LONGCAT_COMFY_URL", getattr(config, "LTX25_COMFY_URL", "http://192.168.1.185:8188"))),
            video_kind=str(_ex.get("video_kind") or "talk"),
            cap_seconds=_ex.get("video_cap_seconds"),
            status=_st,
        )
    if _vmodel in ("infinitetalk", "infinitetalk_4"):
        from utility import infinitetalk_video as _it

        _ex = dict(extra or {})
        _st = status if callable(status) else (lambda m: print("🎬 " + str(m)))
        _img = image_path or (image_paths[0] if image_paths else "")
        _aud = str(_ex.get("scene_audio") or "").strip()
        if not _img:
            raise ValueError("InfiniteTalk 没有起始图")
        if not _aud:
            raise ValueError("InfiniteTalk 需要场景音频，当前场景没有音频，请改选 MiniMax 或先添加场景音频。")
        _dest = dest_dir or config.WORKING_DIR
        os.makedirs(_dest, exist_ok=True)
        _out = os.path.join(_dest, time.strftime("infinitetalk_%Y%m%d_%H%M%S") + "_asus_ai.mp4")
        return _it.generate_infinitetalk_video(
            image_path=_img,
            audio_path=_aud,
            prompt=str(prompt or ""),
            output_path=_out,
            orientation=str(_ex.get("orientation") or "landscape"),
            comfy_url=str(getattr(config, "INFINITETALK_COMFY_URL", getattr(config, "LTX25_COMFY_URL", "http://192.168.1.185:8188"))),
            video_kind=str(_ex.get("video_kind") or "talk"),
            status=_st,
            steps=4 if _vmodel == "infinitetalk_4" else 6,
        )
    try:  # t244 / t321u: 提交前保证禁字幕句只有一句，且在第一行（旧的重复句清掉）
        from config_prompt import ensure_h3_monologue_no_lipsync_rules, ensure_video_no_subtitle_first_line
        prompt = ensure_video_no_subtitle_first_line(prompt)
        from config_prompt import prepare_h3_spoken_text
        prompt = prepare_h3_spoken_text(prompt)  # t336u: 台词只在 <d> 一处 +「Exact speech:」一句
        from config_prompt import ensure_portrait_reference_rule
        prompt = ensure_portrait_reference_rule(prompt)  # t340u: 肖像只认人，不切到肖像
        prompt = ensure_h3_monologue_no_lipsync_rules(
            prompt, has_monologue=("Self-talk:" in (prompt or "") or "Entire-scene self-talk:" in (prompt or "")))
    except Exception as _e:  # noqa: BLE001
        print(f"[MiniMax] 禁字幕句核对跳过：{_e}")
    from utility import sd_image_processor as _sdp

    extra = dict(extra or {})
    _st = status if callable(status) else (lambda m: print("🎬 " + str(m)))
    pinned = str(extra.get("minimax_server") or "").strip()
    # 2026-12-08g: 机器 key 可以是 ComfyUI（minimax_5070ti / minimax_5060）或 tela（minimax_tela / minimax_tela_i12700）。
    #   全集双机由 DualRunner 传 server_key；单场由窗口钉住（extra['minimax_server']）；都没有就按 backend。
    _want_tela = config.is_tela(backend)
    if server_key:
        key = server_key
    elif pinned and (config.is_tela(pinned) == _want_tela) and (pinned in config.MINIMAX_VARIANTS or config.is_tela(pinned)):
        key = pinned  # 这一场已经分好机器：拆开的几段都用它
    elif str(backend or "").strip().lower() == DUAL_KEY:
        key = pick_dual_server(_st, extra.get("video_backend"))  # t500u: 按窗口里选的是 tela 还是 ComfyUI 挑机器
    else:
        key = config.minimax_variant_key(backend) or config.MINIMAX_DEFAULT_VARIANT
    if config.is_tela(key):
        v = config.tela_variant(key)  # tela：后面的分段 / 命名 / 导入都和 ComfyUI 一样
    else:
        v = config.minimax_variant(key)
    # 2026-12-08d: tela 上限 362 帧（15.08 秒）；ComfyUI 单机不传 = 277 帧
    _mf = _sdp.TELA_MAX_FRAMES if v.get("tela") else None
    _maxs = (_mf or _sdp.MINIMAX_MAX_FRAMES) / _sdp.MINIMAX_H3_FPS
    try:
        _cap = float(extra.get("segment_max_seconds") or 0)
    except (TypeError, ValueError):
        _cap = 0.0
    if _cap > 0:
        _maxs = min(_maxs, _cap)
    _secs = _sdp.minimax_submit_seconds(extra.get("duration") or "", max_frames=_mf)
    if extra.get("h3_frames"):
        try:
            _secs = _sdp.minimax_submit_seconds(_sdp.minimax_seconds_from_frames(int(extra.get("h3_frames"))),
                                                max_frames=_mf)
        except Exception:  # noqa: BLE001
            pass
    _imgs = [p for p in (image_paths or []) if p] if isinstance(image_paths, (list, tuple)) else []
    if not image_path and _imgs:
        image_path = _imgs[0]
    _two = extra.get("frames") == "two" and len(_imgs) > 1
    _last = _imgs[1] if _two else None
    # 有尾帧时：图1 首帧、图2 尾帧、图3 起是人物肖像。没有尾帧时：图1 首帧、图2 起是人物肖像。
    _refs = None
    _wf_choice = str(extra.get("h3_workflow") or "")
    if _sdp.minimax_workflow_for(_wf_choice):  # t395u: 总是 r2v_fast8 / r2v_pika6
        v = dict(v)
        v["workflow"] = _sdp.minimax_workflow_for(_wf_choice)
        _n = int(extra.get("portrait_refs") or 0)
        _off = 2 if _two else 1
        _refs = list(_imgs[_off:_off + _n])[: _sdp.R2V_MAX_REFS - _off]
    _audio = str(extra.get("scene_audio") or "").strip() or None
    _adur = _sdp.h3_audio_seconds(_audio) if _audio and os.path.isfile(_audio) else 0.0
    _w, _h, _why = _sdp.minimax_size_for(str(extra.get("orientation") or "landscape"), _secs, bool(_audio), _adur,
                                         max_frames=_mf, tela=bool(v.get("tela")))  # 2026-12-08e: tela 不降分辨率
    _vsecs = _sdp.minimax_audio_video_seconds(_adur, max_frames=_mf) if _audio else _secs
    _tela_eng = ""
    if v.get("tela"):
        from utility.tela_video import ENGINE_FASTH3, ENGINE_PIH3, choose_tela_engine
        _tela_eng = choose_tela_engine(prompt=prompt, audio_path=_audio or "", extra=extra)
        if _tela_eng == ENGINE_PIH3:
            _pih3_pool = getattr(config, "TELA_PIH3_VARIANTS", {})
            if key not in (config.MINIMAX_TELA_KEY,) and key not in _pih3_pool:
                _tela_eng = ENGINE_FASTH3
        v = dict(v, engine=_tela_eng)
    _mode_tag = ("tela · PI-H3 1.5 4步（首尾帧，无人物参考图）" if _tela_eng == "pih3"
                 else ("tela · FastH3 8步" if v.get("tela") else "ComfyUI"))
    _st(f"CLI自动：{v['label']}（{_mode_tag}，实际发送=窗口里的 H3 格式提示词）生成视频 {_w}×{_h}（{_why}） "
        + f"{_vsecs:g}秒" + ("（跟场景音频）" if _audio else "") + ("，含结束图" if _last else "")
        + (f"，语速档 {float(extra['speech_speed']):g}（说快，导入时放慢）" if float(extra.get("speech_speed") or 1) < 0.999 else "")
        + " …")
    _dest = dest_dir or config.WORKING_DIR  # temp gen output goes to D:\AI_MEDIA\working, not Downloads
    _name = time.strftime("minimax_h3_%Y%m%d_%H%M%S") + "_" + key.replace("minimax_", "") + ".mp4"
    try:
        _chain = float(extra.get("chain_seconds") or 0)
    except (TypeError, ValueError):
        _chain = 0.0
    _chain_audio = str(extra.get("chain_audio") or "").strip()
    if extra.get("no_audio_split"):
        # 按图分段：这一段已经按上限准备好。超长的音频加快或截到这一段，回来再缩回原来的长度。
        pass
    elif _chain > _maxs + 0.05 or (_audio and _adur > _maxs):
        # 超过一节：同一台机器上分段依次生成再接起来。对口型换上原声；表演故事不送原讲话，留下音效。
        from utility import minimax_segments as _seg
        from utility.video_segments import enhance_segment_last_frame

        _lip = bool(_audio) and not _chain
        _cover = _adur if _lip else _chain
        _plan_audio = _audio if _lip else _chain_audio

        def _repair(frame, _mode=str(extra.get("last_frame_enhance") or ""), _style=str(extra.get("visual_style") or "")):
            if _lip:
                return frame
            out, _ok, note = enhance_segment_last_frame(frame, mode=_mode, style=_style, status=_st)
            _st(f"末帧：{note}")
            return out

        _orient = str(extra.get("orientation") or "landscape")

        def _one(img, p, secs, aud, last, out, st):
            # t178u/t498u: 每段按自己的长度挑分辨率（≤ 192 帧 1344x768，209 帧 1312x736，210–277 帧 1184x672）
            sw, sh, swhy = _sdp.minimax_size_for(
                _orient, secs, bool(aud), secs if aud else 0, max_frames=_mf, tela=bool(v.get("tela")))
            st(f"分段 {secs:.2f} 秒 → {sw}×{sh}（{swhy}）")
            return _generate_one(_sdp, img, p, secs, sw, sh, out, v, st, aud, last, refs=_refs)

        return _seg.run_segmented(
            gen_one=_one, image_path=image_path, prompt=prompt, audio_path=_plan_audio, audio_seconds=_cover,
            dest_dir=_dest, base_name=_name[:-4], last_image_path=_last, status=_st, is_unreachable=is_unreachable,
            timeline=extra.get("speaker_timeline"), seg_max=_maxs, attach_audio=_lip, repair_frame=_repair)
    return _generate_one(_sdp, image_path, prompt, _secs, _w, _h, os.path.join(_dest, _name), v, _st, _audio, _last,
                         refs=_refs)


def _generate_one(_sdp, image_path, prompt, secs, w, h, out_path, v, status, audio, last, refs=None):
    """一次 ComfyUI 生成（离线测试里换成假的）。refs: t216u 参考图工作流的人物肖像。
    2026-12-08c/g: v['tela'] 时同样的输入交给 v['url'] 那台的 tela bridge（utility.tela_video）。"""
    if v.get("tela"):
        from utility.tela_video import generate_video_tela

        _kw = {}
        if v.get("engine"):
            _kw["engine"] = v["engine"]
        return generate_video_tela(
            image_path, prompt, secs, w, h,
            output_path=out_path, server=v["url"], status=status,
            audio_path=audio, last_image_path=last, ref_image_paths=refs,
            **_kw,
        )
    return _sdp.generate_video_comfy(
        image_path, prompt, secs, w, h,
        output_path=out_path,
        server=v["url"], status=status, workflow_path=v["workflow"],
        audio_path=audio, last_image_path=last, ref_image_paths=refs,
    )


def is_unreachable(exc) -> bool:
    """连不上 / 超时（换另一台整场重来），其它错误同一台再试一次。"""
    e = exc
    while e is not None:
        if isinstance(e, (requests.ConnectionError, requests.Timeout)):
            return True
        e = e.__cause__ or e.__context__
    return False


class DualRunner:
    """全集双机调度（2026-12-08g：动态队列）。

    每台一个工人，每台同时只做一场。job['server'] 为空 = 还没分：哪台先空出来就拿走（按场的顺序），
    拿到后写进 job['server']，这一场拆开的几段 / 几节都在这台做。job['server'] 已经写了某台的，只有那台拿
    （那台连不上了才放给别的台）。
    失败：连不上的那台记为掉线，不再给它分场；这一场（不是分节的）换另一台再试一次，另一台也掉线才在原来那台再试。
    两台都掉线后剩下的场直接记失败（写清楚原因），不会悄悄丢掉。
    generate(job, key, status) → 路径（工人线程里跑）；post(fn) 把 fn 放回主线程；
    importer(scene, path, cb(ok, why)) 在主线程里调、一次只导一场；log(msg) / finish(results) 在主线程里调。
    """

    def __init__(self, servers, generate, post, importer, log, finish, should_stop=None, retry=True, server_engines=None):
        self.servers = list(servers)
        self.server_engines = {k: set(v) for k, v in (server_engines or {}).items()} if server_engines else None
        self.generate, self.post, self.importer = generate, post, importer
        self.log, self.finish = log, finish
        self.should_stop = should_stop or (lambda: False)
        self.retry = retry
        self.cv = threading.Condition()
        self.q = deque()
        self.closed = False
        self.busy = 0
        self.alive = 0
        self.results = {}
        self.down = set()  # 连不上的机器：不再分场
        self.gone = set()  # 2026-12-08h: 工人已经退出的机器（不能再接重试的场）
        self._imp_q = deque()
        self._imp_busy = False

    # ---- 主线程这边 ----
    def add(self, job: dict) -> None:
        job.setdefault("tried", [])
        with self.cv:
            self.q.append(job)
            self.cv.notify_all()

    def fail(self, job: dict, why: str) -> None:
        with self.cv:
            self.results[job["i"]] = {"label": job.get("label", ""), "server": "", "ok": False, "msg": why, "path": ""}

    def close(self) -> None:
        with self.cv:
            self.closed = True
            self.cv.notify_all()

    def start(self) -> None:
        self.alive = len(self.servers)
        for k in self.servers:
            threading.Thread(target=self._work, args=(k,), daemon=True, name=f"minimax-{k}").start()

    def _import(self, job, path, cb) -> None:
        self._imp_q.append((job, path, cb))
        self._next_import()

    def _next_import(self) -> None:
        if self._imp_busy or not self._imp_q:
            return
        job, path, cb = self._imp_q.popleft()
        self._imp_busy = True
        self.log(f"{job['label']}：视频已下载，自动导入（原声 · Clip · 替换）…")
        state = {"done": False}

        def done(ok, why=""):
            if state["done"]:
                return
            state["done"] = True
            cb(ok, why)

            def nxt():
                self._imp_busy = False
                self._next_import()
            self.post(nxt)

        try:
            self.importer(job["scene"], path, done)
        except Exception as exc:  # noqa: BLE001
            done(False, f"导入出错：{exc}")

    # ---- 工人线程 ----
    def _job_ok_on(self, j, key) -> bool:
        if not self.server_engines:
            return True
        eng = str((j or {}).get("engine") or "").strip().lower()
        if not eng:
            return True
        return eng in self.server_engines.get(key, set())

    def _others_ok(self, key, j=None) -> bool:
        return any(
            k != key and k not in self.down and k not in self.gone and (j is None or self._job_ok_on(j, k))
            for k in self.servers
        )

    def _can_take(self, j, key) -> bool:
        if not self._job_ok_on(j, key):
            return False
        sv = j.get("server") or ""
        if sv and sv != key and sv not in self.down:
            return False  # 已经钉在另一台（还在线）
        if j.get("avoid") == key and self._others_ok(key, j):
            return False  # 刚在这台失败过，另一台还在线：让另一台做
        return True

    def _any_runnable(self) -> bool:
        live = [k for k in self.servers if k not in self.down and k not in self.gone]
        if not live:
            return False
        return any(any(self._job_ok_on(j, k) for k in live) for j in self.q)

    def _take(self, key):
        """2026-12-08g: 按场的顺序拿第一场能做的。这台掉线了、另一台还在线，就不拿（留给另一台）。"""
        with self.cv:
            while True:
                if key not in self.down or not self._others_ok(key):
                    for j in list(self.q):
                        if self._can_take(j, key):
                            self.q.remove(j)
                            j["server"] = key
                            self.busy += 1
                            return j
                # 2026-12-08h: 要等到没有场在做（busy == 0）才退出；否则另一台正在做的场失败要换到这台重试时，
                #   这台已经走了，那一场没人拿（卡住或被丢掉）。
                if self.closed and ((not self.q and self.busy == 0)
                                    or (self.busy == 0 and not self._any_runnable())
                                    or (key in self.down and self._others_ok(key))):
                    return None
                self.cv.wait(0.5)

    def _work(self, key) -> None:
        from utility import minimax_segments as _seg

        _seg.set_should_stop(self.should_stop)  # t201u: 分段时每段开始前看一下停止
        try:
            while True:
                j = self._take(key)
                if j is None:
                    break
                try:
                    self._do(j, key)
                except Exception as exc:  # noqa: BLE001
                    self._result(j, key, False, f"出错：{exc}")
                finally:
                    with self.cv:
                        self.busy -= 1
                        self.cv.notify_all()
        finally:
            with self.cv:
                self.gone.add(key)
                self.alive -= 1
                last = self.alive == 0
                orphans = list(self.q) if last else []
                if last:
                    self.q.clear()
                self.cv.notify_all()
            for j in orphans:  # 2026-12-08h: 没有工人了还留在队里的场：写清楚失败，不悄悄丢掉
                self._result(j, key, False, "没有可用的机器，没有生成")
            if last:
                self.post(lambda: self.finish(self.ordered_results()))

    def _say(self, msg) -> None:
        self.post(lambda m=msg: self.log(m))

    def _result(self, j, key, ok, msg, path="") -> None:
        with self.cv:
            self.results[j["i"]] = {"label": j.get("label", ""), "server": server_label(key) if key else "",
                                    "ok": ok, "msg": msg, "path": path, "tried": [server_label(k) for k in j["tried"]]}

    def _do(self, j, key) -> None:
        lab, sv = j["label"], server_label(key)
        if self.down and all(k in self.down for k in self.servers) and j.get("tried"):
            self._say(f"❌ {lab}：两台都连不上，没有生成")
            self._result(j, key, False, "两台都连不上（" + "、".join(server_label(k) for k in self.servers) + "），没有生成")
            skip = j.get("on_skip")
            if callable(skip) and not j.get("next_started"):
                self.post(skip)
            return
        if self.should_stop():
            self._result(j, key, False, "已停止，没有提交")
            skip = j.get("on_skip")
            if callable(skip):
                self.post(skip)
            return
        self._say(f"{lab} → {sv}：生成中…")
        try:
            path = self.generate(j, key, lambda m, _j=j, _s=sv: self._say(f"{_j.get('label') or lab} @ {_s}：{m}"))
            # 分节导入会把下载文件移进项目。移走之后原路径不在了，但这一场已经导入，不能再报没拿到文件。
            if j.get("imported"):
                msg = j.get("result_msg") or "已导入"
                self._say(f"✅ {j.get('label') or lab} @ {sv}：{msg}")
                self._result(j, key, True, msg, str(path or ""))
                return
            if not (path and os.path.isfile(str(path))):
                raise RuntimeError("没有拿到视频文件")
        except Exception as exc:  # noqa: BLE001
            n = int(j.get("retries") or 0)
            j.setdefault("tried", []).append(key)
            if is_unreachable(exc):
                with self.cv:
                    self.down.add(key)
                    self.cv.notify_all()
                self._say(f"⚠️ {sv} 连不上了，后面的场都交给另一台")
            # 连不上的那次不算重试次数（最多两次），其它失败再试一次
            limit = 2 if is_unreachable(exc) else 1
            if self.retry and n < limit and not j.get("no_retry") and not self.should_stop():
                j["retries"] = n + 1
                with self.cv:
                    if self._others_ok(key, j):
                        j["server"] = ""
                        j["avoid"] = key
                        where = "换另一台再试"
                    else:
                        j["server"] = "" if key in self.down else key
                        j.pop("avoid", None)
                        where = "另一台不在线，仍在这台再试一次" if key not in self.down else "再试一次"
                    self.q.appendleft(j)
                    self.cv.notify_all()
                self._say(f"⚠️ {lab} 在 {sv} 失败（{exc}），{where}")
                return
            self._say(f"❌ {lab} 在 {sv} 失败：{exc}")
            self._result(j, key, False, f"生成失败：{exc}")
            skip = j.get("on_skip")
            if callable(skip) and not j.get("next_started"):
                self.post(skip)
            return
        if j.get("imported"):
            msg = j.get("result_msg") or "已导入"
            self._say(f"✅ {lab} @ {sv}：{msg}")
            self._result(j, key, True, msg, str(path))
            return
        ev = threading.Event()
        box = {}

        def cb(ok, why=""):
            box.update(ok=bool(ok), why=str(why or ""))
            ev.set()

        self.post(lambda: self._import(j, path, cb))
        if not ev.wait(timeout=1800):
            box.update(ok=False, why="导入超时")
        ok = box.get("ok", False)
        self._say(f"{'✅' if ok else '❌'} {lab} @ {sv}：" + ("已导入" if ok else f"导入失败：{box.get('why')}"))
        self._result(j, key, ok, "已导入" if ok else f"导入失败：{box.get('why')}", str(path))

    def ordered_results(self) -> list:
        with self.cv:
            return [dict(self.results[i], i=i) for i in sorted(self.results)]
