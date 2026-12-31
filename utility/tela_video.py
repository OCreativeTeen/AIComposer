"""2026-12-08: 「MiniMax tela」：同样的 MiniMax H3 参考图生成，改由 tela 跑（2026-12-08g：asus-ai 192.168.1.185 和
I12700 192.168.1.36 两台都有 bridge，server= 指定哪一台；不给就用 config.TELA_BRIDGE_URL = asus-ai）。

2026-12-31: 增加 PI-H3 1.5（4步 DWD，engine="pih3"）自动分流：
  - 无说话 / 无需对口型的场景：走 PI-H3 1.5（首帧 + 可选尾帧，不送人物参考图、不送外部音频），速度更快；
  - 有语音 / 需要对口型的场景：保持原来的 FastH3 OmniRef 8步（首帧 + 尾帧 + 人物肖像 + scene_audio 对口型）。
"""
import base64
import json
import os
import random
import re
import subprocess
import tempfile
import time
import uuid
from datetime import datetime

import requests

import config

TELA_KEY = "minimax_tela"
ENGINE_FASTH3 = "fasth3"
ENGINE_PIH3 = "pih3"

_DIALOGUE_TAG_RE = re.compile(r"<d>\s*\S.*?</d>", re.S | re.I)
_DIALOGUE_ANY_RE = re.compile(r"<d>.*?</d>", re.S | re.I)
_PORTRAIT_LIST_LINE_RE = re.compile(
    r"^\s*-\s*(?:<Picture\s+(?:[2-9]|\d{2,})>|Reference\s+image\s+(?:[2-9]|\d{2,}))\s+is\s+the\s+portrait\b.*$",
    re.I,
)


def tela_url() -> str:
    return str(getattr(config, "TELA_BRIDGE_URL", "") or "http://192.168.1.185:8766").rstrip("/")


def tela_health_at(url: str, timeout: float = 5.0):
    """GET {url}/health；连不上返回 None。"""
    try:
        r = requests.get(str(url).rstrip("/") + "/health", timeout=timeout)
        r.raise_for_status()
        return r.json()
    except Exception:  # noqa: BLE001
        return None


def tela_health(timeout: float = 5.0):
    """GET /health；连不上返回 None。"""
    return tela_health_at(tela_url(), timeout=timeout)


def tela_bridge_engines(health) -> set:
    """从 /health JSON 解析该 bridge 支持的引擎集合（老版本无 engines 字段默认仅支持 fasth3）。"""
    if not isinstance(health, dict) or not health.get("ok", True):
        return set()
    engines = health.get("engines")
    if isinstance(engines, (list, tuple, set)):
        return {str(e).strip().lower() for e in engines if str(e or "").strip()}
    return {ENGINE_FASTH3}


def scene_needs_lipsync(*, prompt: str = "", audio_path: str = "", extra=None) -> bool:
    """判断场景是否需要语音对口型（True → FastH3 OmniRef；False → 可走 PI-H3 1.5 首尾帧）。

    满足任一即认为需要 FastH3 对口型：
      1. 传了外部音频 audio_path 或 extra['scene_audio']；
      2. extra['audio_mode'] 为 talk / sing；
      3. extra['video_kind'] 为 talk；
      4. 提示词里含有非空 <d>...</d> 对白标签。
    """
    ex = extra if isinstance(extra, dict) else {}
    if str(audio_path or "").strip() or str(ex.get("scene_audio") or "").strip():
        return True
    amode = str(ex.get("audio_mode") or "").strip().lower()
    if amode in ("talk", "sing"):
        return True
    vkind = str(ex.get("video_kind") or "").strip().lower()
    if vkind == "talk":
        return True
    if _DIALOGUE_TAG_RE.search(str(prompt or "")):
        return True
    return False


def choose_tela_engine(*, prompt: str = "", audio_path: str = "", extra=None) -> str:
    """为 MiniMax Tela 场景选择引擎（'pih3' 或 'fasth3'）。"""
    ex = extra if isinstance(extra, dict) else {}
    forced = str(ex.get("tela_engine") or "").strip().lower()
    if forced in (ENGINE_FASTH3, ENGINE_PIH3):
        return forced
    if not getattr(config, "MINIMAX_TELA_PIH3_ENABLED", True):
        return ENGINE_FASTH3
    if scene_needs_lipsync(prompt=prompt, audio_path=audio_path, extra=ex):
        return ENGINE_FASTH3
    return ENGINE_PIH3


def prepare_pih3_prompt(prompt: str) -> str:
    """PI-H3 无对白场景提示词清理：
    - 去掉任何 <d>...</d> 对白标签（防止模型自己编造人声），保留 soundscape / music 与画面动作；
    - 去掉肖像参考图名单与肖像约束句（PI-H3 不送人物参考图）。
    """
    text = str(prompt or "")
    if not text:
        return ""
    text = _DIALOGUE_ANY_RE.sub("", text)
    try:
        from config_prompt import _strip_portrait_rules
        text = _strip_portrait_rules(text)
    except Exception:  # noqa: BLE001
        pass
    out_lines = []
    for line in text.splitlines():
        if _PORTRAIT_LIST_LINE_RE.match(line):
            continue
        out_lines.append(line)
    cleaned = '\n'.join(out_lines)
    cleaned = re.sub(r"\n{3,}", '\n\n', cleaned)
    return cleaned.strip()


def media_stamp() -> str:
    """临时图和音频的文件名。只写到秒时，三台同一秒开工就会互相覆盖，tela 读到坏 PNG。"""
    return datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:8]


def _item(path: str, name: str = "") -> dict:
    with open(path, "rb") as f:
        return {"name": name or os.path.basename(path), "b64": base64.b64encode(f.read()).decode("ascii")}


def build_tela_request(*, prompt, frames, width, height, seed, first_path, last_path=None, ref_paths=None,
                       audio_wav=None, max_refs: int = 9) -> dict:
    """纯函数（离线可测）：FastH3 请求体。图片顺序 = Picture 1..N（场景、[尾帧]、肖像…），pins 只钉场景 / 尾帧。"""
    imgs = [first_path] + ([last_path] if last_path else []) + [p for p in (ref_paths or []) if p]
    imgs = imgs[:max_refs]
    last_idx = int(frames) - 1
    pins = [0] + ([last_idx] if last_path else [])
    pins += [None] * (len(imgs) - len(pins))
    names = ["p1_scene.png"] + (["p2_last.png"] if last_path else [])
    names += [f"p{k}_portrait{os.path.splitext(p)[1] or '.png'}" for k, p in enumerate(imgs[len(names):], len(names) + 1)]
    return {
        "prompt": prompt, "size": f"{int(width)}x{int(height)}", "frames": int(frames), "seed": int(seed),
        "steps": 8, "shift": "12/3", "ref_size": str(getattr(config, "TELA_REF_SIZE", "0.5mp") or "0.5mp"),
        "refs": [_item(p, n) for p, n in zip(imgs, names)], "pins": pins,
        "audio": _item(audio_wav, "scene_audio.wav") if audio_wav else None,
    }


def build_tela_pih3_request(*, prompt, frames, width, height, seed, first_path, last_path=None,
                            steps=None, shift=None, audio_mode=None) -> dict:
    """纯函数（离线可测）：PI-H3 1.5 (4步 DWD) 请求体。只送首帧 + 可选尾帧，不送人物参考图与外部音频。"""
    return {
        "engine": ENGINE_PIH3,
        "prompt": prompt,
        "first_frame": _item(first_path, "p1_scene.png"),
        "last_frame": _item(last_path, "p2_last.png") if last_path else None,
        "size": f"{int(width)}x{int(height)}",
        "frames": int(frames),
        "seed": int(seed),
        "steps": int(steps if steps is not None else getattr(config, "MINIMAX_TELA_PIH3_STEPS", 4)),
        "shift": str(shift or getattr(config, "MINIMAX_TELA_PIH3_SHIFT", "12/3")),
        "audio_mode": str(audio_mode or getattr(config, "MINIMAX_TELA_PIH3_AUDIO_MODE", "generate")),
    }


def generate_video_tela(image_path: str, prompt: str, seconds: float, width: int, height: int,
                        negative=None, seed=None, fps=None, output_path=None, server=None,
                        timeout_s: float = 3600.0, status=None, crop: bool = True,
                        audio_path=None, last_image_path=None, ref_image_paths=None,
                        engine: str = "", extra=None) -> str:
    """参数和 generate_video_comfy 一样（negative / fps 不用：24 fps）。返回本地 mp4。
    engine 为空时按 scene_needs_lipsync 自动选 pih3（无对白/无音频）或 fasth3（有音频/对白）。"""
    from utility import sd_image_processor as _sdp

    eng = str(engine or "").strip().lower()
    if eng not in (ENGINE_FASTH3, ENGINE_PIH3):
        eng = choose_tela_engine(prompt=prompt, audio_path=audio_path or "", extra=extra)
    use_pih3 = eng == ENGINE_PIH3

    try:  # 和 ComfyUI 路径一样的提示词最后核对
        from config_prompt import ensure_video_no_subtitle_first_line, prepare_h3_spoken_text, ensure_portrait_reference_rule
        if use_pih3:
            prompt = prepare_pih3_prompt(ensure_video_no_subtitle_first_line(prompt))
        else:
            prompt = ensure_portrait_reference_rule(prepare_h3_spoken_text(ensure_video_no_subtitle_first_line(prompt)))
    except Exception as _e:  # noqa: BLE001
        print(f"[tela] 禁字幕句核对跳过：{_e}")
    prompt = _sdp._to_simplified(prompt)

    def say(msg):
        print(f"[tela] {msg}")
        if callable(status):
            try:
                status(msg)
            except Exception:  # noqa: BLE001
                pass

    base = (server or tela_url()).rstrip("/")
    if not (image_path and os.path.isfile(image_path)):
        raise FileNotFoundError(f"起始图不存在：{image_path}")
    seed = int(seed) if seed is not None else random.randint(1, 2**31 - 1)
    stamp = media_stamp()
    tmp = tempfile.gettempdir()
    first = _sdp.crop_to_aspect(image_path, width, height, os.path.join(tmp, f"tela_{stamp}_first.png")) if crop else image_path

    audio_local = None
    if not use_pih3:
        if audio_path and os.path.isfile(audio_path):
            dur = _sdp.h3_audio_seconds(audio_path)
            seconds = _sdp.minimax_audio_video_seconds(dur, max_frames=_sdp.TELA_MAX_FRAMES)  # 真实音频长度，不加前后 0.5 秒
            if dur > _sdp.TELA_MAX_SECONDS:
                say(f"场景音频 {dur:.1f} 秒，超过 {_sdp.TELA_MAX_SECONDS:.2f} 秒，只用前 {_sdp.TELA_MAX_SECONDS:.2f} 秒")
            audio_local = os.path.join(tmp, f"tela_{stamp}_audio.wav")
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", audio_path, "-af", "apad", "-t", f"{float(seconds):.3f}",
                            "-ac", "2", "-ar", "48000", audio_local], check=True)
        elif audio_path:
            say(f"场景音频不存在，按无声处理：{audio_path}")

    if not last_image_path and getattr(config, "MINIMAX_LOCK_LAST_FRAME", False):
        last_image_path = image_path
    last = None
    if last_image_path and os.path.isfile(last_image_path):
        last = _sdp.crop_to_aspect(last_image_path, width, height, os.path.join(tmp, f"tela_{stamp}_last.png")) if crop else last_image_path
    frames = _sdp.minimax_h3_frames(seconds)

    if use_pih3:
        refs = []
        body = build_tela_pih3_request(prompt=prompt, frames=frames, width=width, height=height, seed=seed,
                                       first_path=first, last_path=last)
        img_names = ["p1_scene.png"] + (["p2_last.png"] if last else [])
        say(f"tela {base} [PI-H3 1.5 · {body['steps']}步]：首帧{'+尾帧' if last else ''}（不送人物参考图、无外部音频），"
            f"{width}x{height}，{frames} 帧，seed={seed}")
    else:
        refs = [p for p in (ref_image_paths or []) if p and os.path.isfile(p)][: _sdp.R2V_MAX_REFS - 1 - (1 if last else 0)]
        body = build_tela_request(prompt=prompt, frames=frames, width=width, height=height, seed=seed,
                                  first_path=first, last_path=last, ref_paths=refs, audio_wav=audio_local,
                                  max_refs=_sdp.R2V_MAX_REFS)
        img_names = [x["name"] for x in body["refs"]]
        say(f"tela {base} [FastH3 · 8步]：送 {len(body['refs'])} 张图（场景{'、尾帧' if last else ''}、{len(refs)} 张肖像）"
            + ("、场景音频（对口型）" if audio_local else "") + f"，{width}x{height}，{frames} 帧，seed={seed}")

    r = requests.post(base + "/v1/render", json=body, timeout=300)
    if r.status_code != 202:
        raise RuntimeError(f"tela bridge HTTP {r.status_code}: {r.text[:800]}")
    jid = r.json()["id"]
    say(f"已提交 tela 任务 {jid}（engine={eng}）")
    started = time.monotonic()
    last_say = 0.0
    st = {}
    net_fails = 0  # 2026-12-08g: 连续连不上 10 次（机器掉线）就报连不上，双机调度换另一台
    while time.monotonic() - started < timeout_s:
        try:
            st = requests.get(f"{base}/v1/jobs/{jid}", timeout=30).json()
            net_fails = 0
        except requests.RequestException as e:
            print(f"[tela] 查询任务失败：{e}")
            st = {}
            if isinstance(e, (requests.ConnectionError, requests.Timeout)):
                net_fails += 1
                if net_fails >= 10:
                    raise requests.ConnectionError(f"tela {base} 连续 {net_fails} 次连不上（任务 {jid}）") from e
        if st.get("status") == "error":
            raise RuntimeError(f"tela 运行出错：{str(st.get('error'))[:800]}")
        if st.get("status") == "done":
            break
        el = time.monotonic() - started
        if el - last_say >= 30:
            pos = st.get("queue_pos") or 0
            say(f"tela 生成中 … {int(el)} 秒" + (f"（排队第 {pos} 个）" if pos else ""))
            last_say = el
        time.sleep(3.0)
    else:
        raise RuntimeError(f"等了 {int(timeout_s)} 秒，tela 还没生成完（任务 {jid}）")

    if not output_path:
        output_path = os.path.join(os.path.dirname(os.path.abspath(image_path)), f"H3_tela_{stamp}.mp4")
    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
    say(f"下载 {jid} → {output_path}")
    part = output_path + ".part"
    with requests.get(f"{base}/v1/jobs/{jid}/content", stream=True, timeout=300) as resp:
        resp.raise_for_status()
        with open(part, "wb") as f:
            for chunk in resp.iter_content(1 << 20):
                f.write(chunk)
    os.replace(part, output_path)
    try:
        requests.delete(f"{base}/v1/jobs/{jid}", timeout=30)
    except Exception:  # noqa: BLE001
        pass
    try:
        with open(output_path + ".h3.json", "w", encoding="utf-8") as f:
            json.dump({"backend": "tela", "engine": eng, "job": jid, "seed": seed, "seconds": seconds, "frames": frames,
                       "size": f"{width}x{height}", "images": img_names,
                       "sources": [image_path] + ([last_image_path] if last else []) + refs,
                       "prompt": prompt, "elapsed_s": st.get("elapsed_s")}, f, ensure_ascii=False, indent=1)
    except Exception as e:  # noqa: BLE001
        print(f"[tela] 记录没写成：{e}")
    if audio_local:
        muxed = output_path + ".mux.mp4"
        try:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", output_path, "-i", audio_local, "-map", "0:v:0",
                            "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", muxed],
                           check=True)
            os.replace(muxed, output_path)
        except Exception as e:  # noqa: BLE001
            print(f"[tela] 换原始音轨失败，保留 tela 的音轨：{e}")
    return output_path
