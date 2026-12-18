"""启动自检：图片处理那台 ComfyUI（Qwen 改图、SeedVR2 增强修复）。

不健康就记下来。修改图片里的本机 ComfyUI 选项灰掉，生视频前的修复和提分辨率直接跳过。
还没自检过（例如测试）时，这些功能照旧可用。
"""
from urllib.parse import urlparse

import requests

import config

_STATE = {
    "checked": False,
    "qwen": True,
    "seedvr2": True,
}

_QWEN_NODES = {
    "TextEncodeQwenImageEditPlus",
    "CFGNorm",
    "FluxKontextMultiReferenceLatentMethod",
    "ModelSamplingAuraFlow",
}
_SEEDVR2_NODES = {
    "SeedVR2Conditioning",
    "SeedVR2PostProcessing",
    "SeedVR2Preprocess",
    "ResizeImageMaskNode",
}


def remember(report: dict) -> None:
    """自检结果记下。checked 之后，缺的工作流就不可用。"""
    _STATE["checked"] = True
    _STATE["qwen"] = bool(report.get("qwen"))
    _STATE["seedvr2"] = bool(report.get("seedvr2"))


def checked() -> bool:
    return bool(_STATE["checked"])


def qwen_ready() -> bool:
    return (not _STATE["checked"]) or bool(_STATE["qwen"])


def seedvr2_ready() -> bool:
    return (not _STATE["checked"]) or bool(_STATE["seedvr2"])


def backend_available(backend: str) -> bool:
    """qn 要 Qwen，seedvr2 要 SeedVR2，两个一起的要两边都在。别的后端不归这台机器。"""
    key = str(backend or "").strip().lower()
    if key in ("moss", "seedvr", "seedvr2"):
        return seedvr2_ready()
    if key in ("qn_seedvr2", "qwen_seedvr2"):
        return qwen_ready() and seedvr2_ready()
    if key in ("qn", "qwen", "comfyui"):
        return qwen_ready()
    return True


def judge_workflows(node_types) -> dict:
    """ComfyUI /object_info 里的节点名 → 两个工作流缺不缺。"""
    have = {str(name) for name in (node_types or [])}
    qwen_missing = sorted(_QWEN_NODES - have)
    seed_missing = sorted(_SEEDVR2_NODES - have)
    return {
        "qwen": not qwen_missing,
        "seedvr2": not seed_missing,
        "qwen_missing": qwen_missing,
        "seedvr2_missing": seed_missing,
    }


def _workflow_line(ok: bool, missing) -> str:
    if ok:
        return "可用"
    if not missing:
        return "不可用"
    shown = "、".join(missing[:3])
    if len(missing) > 3:
        shown += "…"
    return "不可用，缺 " + shown


def check_comfy_image(timeout: float = 4.0) -> dict:
    """ping 图片机，再问 ComfyUI 有没有 Qwen 和 SeedVR2 的节点。结果记下来。"""
    from utility.minimax_check import ping_host

    url = str(getattr(config, "COMFYUI_QN_URL", "") or "").rstrip("/")
    host = urlparse(url).hostname or ""
    ping_ok, ping_ms = ping_host(host, timeout_ms=1000) if host else (False, None)
    types = None
    comfy_ok = False
    note = ""
    if url:
        try:
            response = requests.get(url + "/object_info", timeout=timeout)
            response.raise_for_status()
            data = response.json() or {}
            types = list(data) if isinstance(data, dict) else []
            comfy_ok = True
        except Exception as exc:  # noqa: BLE001
            note = str(exc)
    judged = judge_workflows(types or [])
    if not comfy_ok:
        judged["qwen"] = False
        judged["seedvr2"] = False
    row = {
        "name": "图片处理",
        "host": host or "没有地址",
        "ping_ok": ping_ok,
        "ping_ms": ping_ms,
        "comfy_ok": comfy_ok,
        "qwen": judged["qwen"],
        "seedvr2": judged["seedvr2"],
        "qwen_line": _workflow_line(judged["qwen"], judged["qwen_missing"]),
        "seedvr2_line": _workflow_line(judged["seedvr2"], judged["seedvr2_missing"]),
        "ok": bool(ping_ok and comfy_ok and judged["qwen"] and judged["seedvr2"]),
        "note": note,
    }
    if row["ok"]:
        row["summary"] = "图片处理的 ComfyUI 可用，Qwen 改图和 SeedVR2 增强修复都能用。"
    elif not ping_ok or not comfy_ok:
        row["summary"] = "图片处理这台机器的 ComfyUI 不可用。修改图片里的本机 ComfyUI 会灰掉，生视频前不修复、不提高分辨率。"
    else:
        bits = []
        if not judged["qwen"]:
            bits.append("Qwen 改图")
        if not judged["seedvr2"]:
            bits.append("SeedVR2 增强修复")
        row["summary"] = "、".join(bits) + " 不可用。对应的选项会灰掉，生视频前用到它的修复会跳过。"
    remember(row)
    return row
