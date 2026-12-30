"""LongCat-Video-Avatar 1.6 (INT8) + NVIDIA RTX VSR 1080p generation via ComfyUI on asus-ai (192.168.1.185).

Shares the same single-GPU serialization lock as utility.ltx25_video so LTX and LongCat never run
concurrently on 192.168.1.185. Streams 93-frame (3.72s @ 25fps) overlapping segments natively inside
LongCatAvatarVideo (max_segments=0 covers full audio length), then upscales to exact 1080p via RTX VSR.
"""
import copy
import json
import os
import random
import tempfile
import time
import uuid

import requests

import config
from utility import ltx25_video as _ltx

LONGCAT_FPS = int(getattr(config, "LONGCAT_FPS", 25))
LONGCAT_BG_KINDS = ("bg", "still", "report", "city", "site")

LONGCAT_PROMPT_TALK = (
    "A continuous single-take shot of the exact same person from the image, remaining alone in the same setting "
    "and clothing. From the very first moment through the end, the person speaks and sings naturally and "
    "expressively in clear lip-sync with the audio, with natural mouth and jaw movement, gentle head motion, "
    "breathing, and lifelike eye contact. Steady camera, consistent natural lighting, crisp details."
)
LONGCAT_PROMPT_BG = (
    "A continuous single-take shot of the exact same scene and person from the image, remaining calm and natural "
    "with relaxed closed lips, gentle breathing and subtle ambient environmental movement. Steady camera, "
    "consistent natural lighting, crisp details."
)
LONGCAT_PROMPT_ACT = (
    "A continuous single-take shot of the exact same person and setting from the image, performing natural "
    "expressive motion and facial expressions synchronized with the audio. Steady camera, consistent natural "
    "lighting, crisp details."
)


# t509u: asus-ai 试验：3.72 秒（1 段）143 秒，5.96 秒（2 段）170–190 秒，约 25–39 秒运行 / 每秒音频。
# 超时按音频长度放大：至少 2400 秒，或 900 秒 + 每秒音频 120 秒（约为实测最慢速度的 3 倍）。
LONGCAT_TIMEOUT_MIN = float(getattr(config, "LONGCAT_TIMEOUT_MIN", 2400.0))
LONGCAT_TIMEOUT_BASE = float(getattr(config, "LONGCAT_TIMEOUT_BASE", 900.0))
LONGCAT_TIMEOUT_PER_AUDIO_SEC = float(getattr(config, "LONGCAT_TIMEOUT_PER_AUDIO_SEC", 120.0))


def longcat_timeout_seconds(audio_seconds: float) -> float:
    """Generous ComfyUI wait limit that grows with the audio length."""
    dur = max(0.0, float(audio_seconds or 0.0))
    return max(LONGCAT_TIMEOUT_MIN, LONGCAT_TIMEOUT_BASE + LONGCAT_TIMEOUT_PER_AUDIO_SEC * dur)


def longcat_dimensions(orientation: str = "landscape") -> tuple:
    """Return (native_w, native_h, out_w, out_h) for 480p native LongCat -> RTX VSR 1080p."""
    if str(orientation or "").strip().lower() == "portrait":
        return 480, 832, 1080, 1920
    return 832, 480, 1920, 1080


def default_longcat_workflow_path() -> str:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    fname = str(getattr(config, "LONGCAT_WORKFLOW_FILE", "LongCat16_Avatar_INT8_RTX_VSR_1080p_API.json"))
    return os.path.join(root, "workflow", fname)


def load_longcat_workflow(workflow_path: str = "") -> dict:
    path = workflow_path or default_longcat_workflow_path()
    if not os.path.isfile(path):
        raise FileNotFoundError(f"LongCat 工作流文件不存在：{path}")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def build_longcat_prompt_text(prompt: str = "", *, video_kind: str = "talk") -> str:
    """Build a clean, MiniMax-free English prompt suitable for LongCat UMT5 encoder."""
    k = str(video_kind or "talk").strip().lower()
    if k == "talk":
        return LONGCAT_PROMPT_TALK
    if k in LONGCAT_BG_KINDS:
        return LONGCAT_PROMPT_BG
    # t509u: 只用固定模板，不再拼接 clean_ltx25_prompt 的结果（会漏进 MiniMax 模板文字）
    return LONGCAT_PROMPT_ACT


def build_longcat_workflow(
    workflow: dict,
    *,
    image_name: str,
    audio_name: str,
    prompt: str = "",
    width: int = 832,
    height: int = 480,
    out_w: int = 1920,
    out_h: int = 1080,
    seed: int = 42,
    max_segments: int = 0,
    filename_prefix: str = "longcat16_run/longcat16_seg",
    video_kind: str = "talk",
) -> dict:
    """Populate a copy of the LongCat-Avatar 1.6 + RTX VSR 1080p API workflow JSON."""
    wf = copy.deepcopy(workflow)
    nid_img = _ltx._find_node_id(wf, "6", "LoadImage")
    nid_aud = _ltx._find_node_id(wf, "7", "LoadAudio")
    nid_txt = _ltx._find_node_id(wf, "4", "CLIPTextEncode")
    nid_lc = _ltx._find_node_id(wf, "10", "LongCatAvatarVideo")
    nid_vsr = _ltx._find_node_id(wf, "14", "RTXVideoSuperResolution")
    nid_sv = _ltx._find_node_id(wf, "11", "SaveVideo")

    if nid_img:
        wf[nid_img]["inputs"]["image"] = image_name
    if nid_aud:
        wf[nid_aud]["inputs"]["audio"] = audio_name
    if nid_txt:
        wf[nid_txt]["inputs"]["text"] = build_longcat_prompt_text(prompt, video_kind=video_kind)
    if nid_lc:
        wf[nid_lc]["inputs"]["width"] = int(width)
        wf[nid_lc]["inputs"]["height"] = int(height)
        wf[nid_lc]["inputs"]["seed"] = int(seed)
        wf[nid_lc]["inputs"]["max_segments"] = int(max_segments)
    if nid_vsr:
        wf[nid_vsr]["inputs"]["resize_type.width"] = int(out_w)
        wf[nid_vsr]["inputs"]["resize_type.height"] = int(out_h)
    if nid_sv:
        wf[nid_sv]["inputs"]["filename_prefix"] = str(filename_prefix)
    return wf


def run_comfy_longcat_job(
    *,
    comfy_url: str,
    workflow: dict,
    image_path: str,
    audio_path: str,
    prompt: str = "",
    width: int = 832,
    height: int = 480,
    out_w: int = 1920,
    out_h: int = 1080,
    seed: int = 42,
    max_segments: int = 0,
    prefix: str = "longcat16_seg",
    output_path: str = "",
    video_kind: str = "talk",
    timeout_s: float = 2400.0,
    status=None,
) -> str:
    """Upload image + audio to ComfyUI on 192.168.1.185, submit LongCat workflow, poll, and download 1080p MP4."""
    from utility.sd_image_processor import _download_comfy_view

    say = status if callable(status) else (lambda m: print("🎬 [LongCat] " + str(m)))
    base = str(comfy_url or getattr(config, "LONGCAT_COMFY_URL", "http://192.168.1.185:8188")).rstrip("/")
    stamp = f"{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"

    def _upload(path: str, name: str) -> str:
        with open(path, "rb") as f:
            resp = requests.post(
                f"{base}/upload/image",
                files={"image": (name, f)},
                data={"type": "input", "overwrite": "true"},
                timeout=300,
            )
        resp.raise_for_status()
        up = resp.json()
        sub = up.get("subfolder") or ""
        return (sub + "/" if sub else "") + up["name"]

    img_name = _upload(image_path, f"longcat_{stamp}_{os.path.basename(image_path)}")
    aud_name = _upload(audio_path, f"longcat_{stamp}_{os.path.basename(audio_path)}")
    wf = build_longcat_workflow(
        workflow,
        image_name=img_name,
        audio_name=aud_name,
        prompt=prompt,
        width=width,
        height=height,
        out_w=out_w,
        out_h=out_h,
        seed=seed,
        max_segments=max_segments,
        filename_prefix=f"longcat16_run/{prefix}_{stamp}",
        video_kind=video_kind,
    )

    client_id = str(uuid.uuid4())
    resp = requests.post(f"{base}/prompt", json={"prompt": wf, "client_id": client_id}, timeout=60)
    if resp.status_code != 200:
        raise RuntimeError(f"LongCat ComfyUI /prompt HTTP {resp.status_code}: {resp.text[:800]}")
    prompt_id = resp.json()["prompt_id"]
    say(f"已提交 LongCat prompt_id={prompt_id}（{width}×{height} → {out_w}×{out_h}，seed={seed}）")

    started = time.monotonic()
    last_say = 0.0
    entry = None
    net_fails = 0
    while time.monotonic() - started < timeout_s:
        try:
            h = requests.get(f"{base}/history/{prompt_id}", timeout=30).json()
            net_fails = 0
        except requests.RequestException as exc:
            h = {}
            if isinstance(exc, (requests.ConnectionError, requests.Timeout)):
                net_fails += 1
                if net_fails >= 10:
                    raise requests.ConnectionError(
                        f"LongCat ComfyUI {base} 连续 {net_fails} 次连不上（任务 {prompt_id}）"
                    ) from exc
        entry = h.get(prompt_id)
        if entry and (entry.get("status") or {}).get("completed") is not None:
            st = entry.get("status") or {}
            if st.get("status_str") == "error":
                err = next((m[1] for m in st.get("messages", []) if m and m[0] == "execution_error"), {})
                raise RuntimeError(
                    f"LongCat ComfyUI 运行出错（{err.get('node_type')}）：{str(err.get('exception_message'))[:500]}"
                )
            if entry.get("outputs"):
                break
        elapsed = time.monotonic() - started
        if elapsed - last_say >= 30:
            say(f"LongCat 生成中 … {int(elapsed)} 秒")
            last_say = elapsed
        time.sleep(3.0)
    else:
        raise RuntimeError(f"等了 {int(timeout_s)} 秒，LongCat ComfyUI 还没生成完（prompt_id={prompt_id}）")

    files = []
    for out in (entry.get("outputs") or {}).values():
        for key in ("images", "videos", "gifs"):
            files += [
                x for x in (out.get(key) or [])
                if str(x.get("filename", "")).lower().endswith((".mp4", ".webm", ".mov", ".mkv"))
            ]
    if not files:
        raise RuntimeError(
            f"LongCat ComfyUI 完成了但没有视频输出：{json.dumps(entry.get('outputs'), ensure_ascii=False)[:300]}"
        )
    v = files[0]
    if not output_path:
        output_path = os.path.join(tempfile.gettempdir(), f"longcat_{stamp}_{v['filename']}")
    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
    say(f"下载 {v['filename']} → {output_path}")
    _download_comfy_view(base, v, say=say, dest=output_path)
    return output_path


def generate_longcat_video(
    image_path: str,
    audio_path: str,
    prompt: str = "",
    *,
    output_path: str = "",
    orientation: str = "landscape",
    comfy_url: str = "",
    workflow_path: str = "",
    seed: int = None,
    video_kind: str = "talk",
    cap_seconds: float = None,
    status=None,
    job_runner=None,
) -> str:
    """Generate a 1080p audio-driven video with LongCat-Avatar 1.6 on 192.168.1.185.

    - Serializes with LTX-2.5 via _ltx._ASUS_AI_GPU_LOCK (shared GPU on asus-ai).
    - Requires scene audio; raises ValueError with a clear message when missing.
    - Streams arbitrary audio length natively (max_segments=0 = whole speech). The full audio is always
      used; cap_seconds is accepted for call compatibility but never truncates the audio.
    """
    say = status if callable(status) else (lambda m: print("🎬 [LongCat] " + str(m)))
    if not image_path or not os.path.isfile(image_path):
        raise FileNotFoundError(f"LongCat 起始图不存在：{image_path}")
    if not audio_path or not os.path.isfile(audio_path):
        raise ValueError("LongCat 需要场景音频，当前场景没有音频，无法用 LongCat 生成。请改选 MiniMax 或先添加场景音频。")

    dur = _ltx.probe_audio_duration(audio_path)
    native_w, native_h, out_w, out_h = longcat_dimensions(orientation)
    base_seed = int(seed) if seed is not None else random.randint(1, 2**31 - 1)
    url = str(comfy_url or getattr(config, "LONGCAT_COMFY_URL", "http://192.168.1.185:8188")).rstrip("/")

    if not output_path:
        dest_dir = getattr(config, "WORKING_DIR", tempfile.gettempdir())
        os.makedirs(dest_dir, exist_ok=True)
        output_path = os.path.join(dest_dir, time.strftime("longcat_%Y%m%d_%H%M%S") + "_asus_ai.mp4")

    wf_template = None if job_runner is not None else load_longcat_workflow(workflow_path)
    runner = job_runner or (
        lambda **kw: run_comfy_longcat_job(
            comfy_url=url,
            workflow=wf_template,
            status=say,
            **kw,
        )
    )

    timeout_s = longcat_timeout_seconds(dur)
    say(
        f"LongCat 生成：音频 {dur:.2f} 秒（原长，不截断），流式分段 25fps，"
        f"{native_w}×{native_h} → RTX VSR {out_w}×{out_h}，最多等 {int(timeout_s)} 秒"
    )

    with _ltx._ASUS_AI_GPU_LOCK:
        with tempfile.TemporaryDirectory(prefix="longcat_work_") as work_dir:
            got = runner(
                image_path=image_path,
                audio_path=audio_path,
                timeout_s=timeout_s,
                prompt=prompt,
                width=native_w,
                height=native_h,
                out_w=out_w,
                out_h=out_h,
                seed=base_seed,
                max_segments=0,
                prefix="longcat16_seg",
                output_path=output_path,
                video_kind=video_kind,
            )
    return got
