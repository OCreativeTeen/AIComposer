"""2026-12-08: 「MiniMax tela」：同样的 MiniMax H3 参考图生成，改由 tela 跑（2026-12-08g：asus-ai 192.168.1.185 和
I12700 192.168.1.36 两台都有 bridge，server= 指定哪一台；不给就用 config.TELA_BRIDGE_URL = asus-ai）。

tela = FastH3 Omni int8（D:\\tela），和 ComfyUI 的「参考图·8步快速（FastH3）」同一个模型族：8 步、shift 12/3。
asus-ai 上的 tela bridge（D:\\tela\\bridge\\tela_bridge.py，端口 8766，只给局域网）收图片 / 提示词 / 音频，
调用 tela render，生成完把 mp4 交回来。这里和 sd_image_processor.generate_video_comfy 的输入输出一样：
  - 场景图（首帧）= <Picture 1>，有尾帧时尾帧 = <Picture 2>，后面依次是人物肖像（最多共 9 张）；
  - 场景图钉在第 0 帧，尾帧钉在最后一帧（tela --pins，和 ComfyUI 的 MiniMaxH3AddGuide 一样）；
  - 场景音频截好转 wav 送去对口型（tela --audio <wav>），下载后再把原声换进 mp4；
  - 帧数和 ComfyUI 一样（17n+5），seed 不给就随机；返回下载到本地的 mp4 路径，旁边写 .h3.json。
"""
import base64
import json
import os
import random
import subprocess
import tempfile
import time
import uuid
from datetime import datetime

import requests

import config

TELA_KEY = "minimax_tela"


def tela_url() -> str:
    return str(getattr(config, "TELA_BRIDGE_URL", "") or "http://192.168.1.185:8766").rstrip("/")


def tela_health(timeout: float = 5.0):
    """GET /health；连不上返回 None。"""
    try:
        r = requests.get(tela_url() + "/health", timeout=timeout)
        r.raise_for_status()
        return r.json()
    except Exception:  # noqa: BLE001
        return None


def media_stamp() -> str:
    """临时图和音频的文件名。只写到秒时，三台同一秒开工就会互相覆盖，tela 读到坏 PNG。"""
    return datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:8]


def _item(path: str, name: str = "") -> dict:
    with open(path, "rb") as f:
        return {"name": name or os.path.basename(path), "b64": base64.b64encode(f.read()).decode("ascii")}


def build_tela_request(*, prompt, frames, width, height, seed, first_path, last_path=None, ref_paths=None,
                       audio_wav=None, max_refs: int = 9) -> dict:
    """纯函数（离线可测）：图片顺序 = Picture 1..N（场景、[尾帧]、肖像…），pins 只钉场景 / 尾帧。"""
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


def generate_video_tela(image_path: str, prompt: str, seconds: float, width: int, height: int,
                        negative=None, seed=None, fps=None, output_path=None, server=None,
                        timeout_s: float = 3600.0, status=None, crop: bool = True,
                        audio_path=None, last_image_path=None, ref_image_paths=None) -> str:
    """参数和 generate_video_comfy 一样（negative / fps 不用：FastH3 是 cfg 1.0、24 fps）。返回本地 mp4。"""
    from utility import sd_image_processor as _sdp

    try:  # 和 ComfyUI 路径一样的提示词最后核对
        from config_prompt import ensure_video_no_subtitle_first_line, prepare_h3_spoken_text, ensure_portrait_reference_rule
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
    refs = [p for p in (ref_image_paths or []) if p and os.path.isfile(p)][: _sdp.R2V_MAX_REFS - 1 - (1 if last else 0)]
    frames = _sdp.minimax_h3_frames(seconds)
    body = build_tela_request(prompt=prompt, frames=frames, width=width, height=height, seed=seed,
                              first_path=first, last_path=last, ref_paths=refs, audio_wav=audio_local,
                              max_refs=_sdp.R2V_MAX_REFS)
    say(f"tela {base}：送 {len(body['refs'])} 张图（场景{'、尾帧' if last else ''}、{len(refs)} 张肖像）"
        + ("、场景音频（对口型）" if audio_local else "") + f"，{width}x{height}，{frames} 帧，seed={seed}")
    r = requests.post(base + "/v1/render", json=body, timeout=300)
    if r.status_code != 202:
        raise RuntimeError(f"tela bridge HTTP {r.status_code}: {r.text[:800]}")
    jid = r.json()["id"]
    say(f"已提交 tela 任务 {jid}")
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
            json.dump({"backend": "tela", "job": jid, "seed": seed, "seconds": seconds, "frames": frames,
                       "size": f"{width}x{height}", "images": [x["name"] for x in body["refs"]],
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
