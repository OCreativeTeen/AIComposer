"""启动时自检两台 MiniMax：ping，再看 tela 是否在跑。"""
import re
import subprocess
import sys
import threading
from urllib.parse import urlparse

import requests

import config
from utility.minimax_dual import comfy_queue_load


def minimax_machines() -> list:
    """按 IP 合成视频生成机器：MiniMax（tela/ComfyUI）+ asus-ai LTX-2.5 ComfyUI。"""
    by_host = {}
    for spec in config.TELA_VARIANTS.values():
        host = urlparse(spec["url"]).hostname or ""
        row = by_host.setdefault(host, {"host": host, "name": "", "role": "minimax", "tela_url": "", "comfy_url": ""})
        row["tela_url"] = spec["url"]
        row["name"] = _machine_name(spec.get("label") or "") or row["name"]
    for spec in config.MINIMAX_VARIANTS.values():
        host = urlparse(spec["url"]).hostname or ""
        row = by_host.setdefault(host, {"host": host, "name": "", "role": "minimax", "tela_url": "", "comfy_url": ""})
        row["comfy_url"] = spec["url"]
        if not row["name"]:
            row["name"] = _machine_name(spec.get("label") or "")
    ltx_url = str(getattr(config, "LTX25_COMFY_URL", "") or "").strip()
    if ltx_url:
        ltx_host = urlparse(ltx_url).hostname or ""
        if ltx_host:
            by_host[ltx_host] = {
                "host": ltx_host,
                "name": str(getattr(config, "LTX25_MACHINE_NAME", "asus-ai") or "asus-ai"),
                "role": "ltx25",
                "tela_url": "",
                "comfy_url": ltx_url,
            }
    rows = [row for row in by_host.values() if row["host"]]
    rows.sort(key=lambda item: _ip_key(item["host"]))
    for row in rows:
        row["name"] = row["name"] or row["host"]
    return rows


def _ip_key(host: str):
    parts = str(host or "").split(".")
    try:
        return tuple(int(part) for part in parts)
    except ValueError:
        return (9999, host)


def _machine_name(label: str) -> str:
    text = str(label or "").strip()
    for prefix in ("MiniMax tela ", "MiniMax ComfyUI "):
        if text.startswith(prefix):
            return text[len(prefix):].strip()
    return text


def parse_ping(returncode, text: str):
    """ping 的退出码和输出 → (通不通, 毫秒或 None)。"""
    if int(returncode or 0) != 0:
        return False, None
    found = re.search(r"(?:时间|time)\s*[=<]\s*(\d+)\s*ms", str(text or ""), re.I)
    return True, (int(found.group(1)) if found else None)


def ping_host(host: str, timeout_ms: int = 1000):
    """ping 一次。通就带上毫秒，不通是 (False, None)。"""
    host = str(host or "").strip()
    if not host:
        return False, None
    cmd = ["ping", "-n", "1", "-w", str(int(timeout_ms)), host]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=max(2.0, timeout_ms / 1000 + 1.5),
            creationflags=flags,
        )
    except Exception:  # noqa: BLE001
        return False, None
    return parse_ping(proc.returncode, (proc.stdout or "") + (proc.stderr or ""))


def tela_health(url: str, timeout: float = 3.0):
    """GET /health。连不上返回 None。忙着也算 tela 在运行。"""
    try:
        response = requests.get(str(url).rstrip("/") + "/health", timeout=timeout)
        response.raise_for_status()
        data = response.json() or {}
    except Exception:  # noqa: BLE001
        return None
    busy = data.get("busy")
    gpu = data.get("gpu_free_mb")
    try:
        queued = int(data.get("queued") or 0)
    except (TypeError, ValueError):
        queued = 0
    return {
        "ok": bool(data.get("ok", True)),
        "busy": str(busy).strip() if busy else "",
        "queued": queued,
        "gpu_free_mb": gpu,
    }


def _tela_line(health) -> str:
    if not health:
        return "连不上"
    if not health.get("ok"):
        return "有回应，但状态不正常"
    bits = []
    if health.get("busy"):
        bits.append(f"正在生成 {health['busy']}")
    else:
        bits.append("空闲")
    bits.append(f"排队 {health.get('queued') or 0}")
    gpu = health.get("gpu_free_mb")
    if gpu is not None and str(gpu) != "":
        bits.append(f"空闲显存 {gpu} MB")
    return "，".join(bits)


def _comfy_line(load) -> str:
    if load is None:
        return "连不上"
    try:
        n = int(load)
    except (TypeError, ValueError):
        return "有回应"
    if n <= 0:
        return "空闲"
    return f"排队 {n}"


def check_minimax_machines(timeout: float = 3.0) -> dict:
    """两台一起查。一台没 ping 通，或 tela 没在跑，就算没准备好。"""
    machines = minimax_machines()
    out = []
    lock = threading.Lock()

    def one(spec) -> None:
        box = {}

        def do_ping() -> None:
            box["ping"] = ping_host(spec["host"], timeout_ms=1000)

        role = str(spec.get("role") or "minimax")

        def do_tela() -> None:
            if role == "ltx25":
                box["tela"] = None
                return
            box["tela"] = tela_health(spec["tela_url"], timeout) if spec.get("tela_url") else None

        def do_comfy() -> None:
            box["comfy"] = comfy_queue_load(spec["comfy_url"], timeout) if spec.get("comfy_url") else None

        probes = [threading.Thread(target=fn, daemon=True) for fn in (do_ping, do_tela, do_comfy)]
        for probe in probes:
            probe.start()
        for probe in probes:
            probe.join(timeout + 2)
        ping_ok, ping_ms = box.get("ping") or (False, None)
        health = box.get("tela")
        comfy = box.get("comfy")
        tela_ok = bool(health and health.get("ok"))
        comfy_ok = comfy is not None
        row = {
            "name": spec["name"],
            "host": spec["host"],
            "role": role,
            "ping_ok": ping_ok,
            "ping_ms": ping_ms,
            "tela": "不用于 tela（专跑 LTX-2.5）" if role == "ltx25" else (_tela_line(health) if spec.get("tela_url") else "没有配置"),
            "tela_ok": tela_ok,
            "comfy": _comfy_line(comfy) if spec.get("comfy_url") else "没有配置",
            "comfy_ok": comfy_ok,
            "ok": (ping_ok and comfy_ok) if role == "ltx25" else (ping_ok and tela_ok),
        }
        with lock:
            out.append(row)

    threads = [threading.Thread(target=one, args=(spec,), daemon=True) for spec in machines]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout + 3)
    order = {spec["host"]: i for i, spec in enumerate(machines)}
    out.sort(key=lambda row: order.get(row["host"], 99))
    bad = [row["name"] for row in out if not row["ok"]]
    if not out:
        summary = "没有配置 MiniMax 机器。"
        ready = False
    elif not bad:
        _cnt = {2: "两台", 3: "三台"}.get(len(out), f"{len(out)} 台")
        _has_ltx = any(row.get("role") == "ltx25" for row in out)
        summary = (
            f"{_cnt}都能 ping 通，MiniMax tela 与 LTX-2.5 ComfyUI 都在运行。可以继续。"
            if _has_ltx else f"{_cnt}都能 ping 通，tela 都在运行。可以继续。"
        )
        ready = True
    else:
        summary = "、".join(bad) + " 没有准备好。可以继续进程序，生视频时没准备好的那台不会领任务。要先去看机器，就先不要进。"
        ready = False
    return {"machines": out, "ready": ready, "summary": summary}
