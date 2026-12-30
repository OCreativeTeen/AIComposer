"""LTX-2.5 1080p audio-driven video generation via ComfyUI on asus-ai (192.168.1.185).

Used exclusively for 「配说话唱歌」(video_kind == "talk") when MiniMax generation is selected:
- Max 30s per ComfyUI generation; audio > 30s is automatically split into equal halves
  (or ceil(dur / 30) equal parts if > 60s).
- Between segments, inspects the last 2–3 frames of the previous segment's target span,
  picks the sharpest frame (Laplacian variance) as the next segment's first frame,
  and slices the next segment's audio from that exact frame timestamp so lip sync stays aligned
  with zero duplicate or dropped frames.
- Serializes jobs on the single LTX-2.5 machine via a module-level lock.
"""
import copy
import json
import math
import os
import random
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid

import numpy as np
import requests
from PIL import Image

import config

LTX25_MAX_SECONDS = float(getattr(config, "LTX25_MAX_SECONDS", 30.0))
LTX25_FPS = int(getattr(config, "LTX25_FPS", 24))
LTX25_LOOKBACK_MIN = 2
LTX25_LOOKBACK_MAX = 3
LTX25_DEFAULT_NEGATIVE = "blurry, distorted, jittery, low quality, artifacts, deformed face, subtitles, text, watermark"
# t508u: Distilled LTX-2.5 runs at CFG=1 (negative prompt has no effect; negative phrasing in positive prompt
# primes unwanted elements like extra people). Lock to a pure positive English LTX-2.5 template.
LTX25_LOCKED_PROMPT = (
    "A continuous single-take cinematic shot of the exact same person from the first frame, "
    "remaining alone in the same setting and clothing throughout the entire video. "
    "From the very first moment through the final frame, the person actively speaks and sings aloud "
    "in exact, clear lip-sync with the audio, with expressive mouth opening, natural jaw and facial movement, "
    "gentle head nods, breathing, and lifelike eye contact. "
    "Steady locked-off camera, consistent natural lighting, smooth continuous motion, crisp 1080p details."
)
LTX25_LOCKED_PROMPT_SPEAK = LTX25_LOCKED_PROMPT.replace("speaks and sings aloud", "speaks aloud")
LTX25_LOCKED_PROMPT_SING = LTX25_LOCKED_PROMPT.replace("speaks and sings aloud", "sings aloud")
LTX25_STAGE1_STRENGTH = 0.65
LTX25_BG_KINDS = ("bg", "still", "report", "city", "site")
LTX25_LOCKED_PROMPT_BG = (
    "A continuous single-take cinematic shot of the exact same scene and person from the first frame, "
    "remaining calm and natural with relaxed closed lips, gentle breathing and subtle ambient environmental movement. "
    "Steady locked-off camera, consistent natural lighting, smooth continuous motion, crisp 1080p details."
)
LTX25_LOCKED_PROMPT_ACT = (
    "A continuous single-take cinematic shot of the exact same person and setting from the first frame, "
    "performing natural expressive motion synchronized with the audio. "
    "Steady locked-off camera, consistent natural lighting, smooth continuous motion, crisp 1080p details."
)

_LTX25_LOCK = threading.Lock()
_ASUS_AI_GPU_LOCK = _LTX25_LOCK  # t509u: shared with utility.longcat_video on 192.168.1.185


def align_ltx_frames(n_frames: int) -> int:
    """LTX-2.5 requires frame count of form 8k + 1 (minimum 9)."""
    n = max(9, int(n_frames))
    return ((n - 1 + 7) // 8) * 8 + 1


def ltx25_dimensions(orientation: str = "landscape") -> tuple:
    """Return (stage1_w, stage1_h, out_w, out_h) for ~0.52MP native Stage-1 -> 2x upscale -> exact 1080p crop."""
    if str(orientation or "").strip().lower() == "portrait":
        return 544, 960, 1080, 1920
    return 960, 544, 1920, 1080


def plan_ltx25_segments(audio_seconds: float, max_seconds: float = LTX25_MAX_SECONDS, fps: int = LTX25_FPS) -> dict:
    """Plan LTX-2.5 segment count and frame targets for an audio clip."""
    dur = float(audio_seconds or 0.0)
    if dur <= 0:
        raise ValueError("配说话唱歌（LTX-2.5）需要有效的场景音频")
    cap = max(1.0, float(max_seconds or LTX25_MAX_SECONDS))
    fps_i = max(1, int(fps or LTX25_FPS))
    total_frames = max(1, int(round(dur * fps_i)))
    parts = 1 if dur <= cap + 1e-6 else int(math.ceil(dur / cap))
    return {
        "audio_seconds": dur,
        "max_seconds": cap,
        "fps": fps_i,
        "total_frames": total_frames,
        "parts": parts,
        "approx_part_seconds": dur / parts,
    }


def _ffmpeg_exe() -> str:
    return shutil.which("ffmpeg") or "ffmpeg"


def probe_audio_duration(audio_path: str) -> float:
    """Return audio duration in seconds via sd_image_processor or ffmpeg -i."""
    try:
        from utility.sd_image_processor import h3_audio_seconds

        d = float(h3_audio_seconds(audio_path) or 0.0)
        if d > 0:
            return d
    except Exception:  # noqa: BLE001
        pass
    proc = subprocess.run([_ffmpeg_exe(), "-i", str(audio_path)], capture_output=True, text=True)
    for line in (proc.stderr or "").splitlines():
        if "Duration:" in line:
            part = line.split("Duration:", 1)[1].split(",", 1)[0].strip()
            h, m, s = part.split(":")
            return int(h) * 3600 + int(m) * 60 + float(s)
    raise RuntimeError(f"无法读取音频时长：{audio_path}")


def slice_audio_ffmpeg(src: str, dst: str, start_sec: float, duration_sec: float = None) -> str:
    """Slice audio to PCM WAV starting at start_sec; pads trailing silence if needed to match duration_sec."""
    cmd = [_ffmpeg_exe(), "-y", "-v", "error", "-ss", f"{max(0.0, float(start_sec)):.6f}", "-i", str(src)]
    if duration_sec is not None and float(duration_sec) > 0:
        cmd += ["-af", "apad", "-t", f"{float(duration_sec):.6f}"]
    cmd += ["-acodec", "pcm_s16le", "-ar", "44100", "-ac", "2", str(dst)]
    subprocess.run(cmd, check=True, capture_output=True)
    return dst


def laplacian_variance(rgb_uint8: np.ndarray) -> float:
    """Sharpness score via variance of discrete 2D Laplacian on grayscale image."""
    gray = (
        0.299 * rgb_uint8[..., 0]
        + 0.587 * rgb_uint8[..., 1]
        + 0.114 * rgb_uint8[..., 2]
    ).astype(np.float32) / 255.0
    if gray.shape[0] < 3 or gray.shape[1] < 3:
        return 0.0
    lap = (
        -4.0 * gray[1:-1, 1:-1]
        + gray[:-2, 1:-1]
        + gray[2:, 1:-1]
        + gray[1:-1, :-2]
        + gray[1:-1, 2:]
    )
    return float(lap.var())


def extract_frames_ffmpeg(video_path: str, out_dir: str) -> list:
    """Extract all frames of video_path as PNG files in sorted order."""
    os.makedirs(out_dir, exist_ok=True)
    pattern = os.path.join(out_dir, "frame_%06d.png")
    subprocess.run(
        [_ffmpeg_exe(), "-y", "-v", "error", "-i", str(video_path), "-vsync", "0", pattern],
        check=True,
        capture_output=True,
    )
    files = sorted(
        os.path.join(out_dir, name)
        for name in os.listdir(out_dir)
        if name.startswith("frame_") and name.endswith(".png")
    )
    if not files:
        raise RuntimeError(f"视频未抽出任何帧：{video_path}")
    return files


def pick_sharpest_frame(
    frame_paths: list,
    lookback_min: int = LTX25_LOOKBACK_MIN,
    lookback_max: int = LTX25_LOOKBACK_MAX,
    min_index: int = 0,
) -> tuple:
    """Inspect frames [n-1-lookback_max .. n-1-lookback_min] and return (best_idx, [(idx, score), ...])."""
    n = len(frame_paths)
    if n <= 0:
        raise ValueError("frame_paths 为空")
    start_idx = max(int(min_index), n - 1 - int(lookback_max))
    end_idx = max(start_idx, n - 1 - int(lookback_min))
    end_idx = min(end_idx, n - 1)
    scores = []
    best_idx = end_idx
    best_score = -1.0
    for idx in range(start_idx, end_idx + 1):
        with Image.open(frame_paths[idx]) as im:
            arr = np.array(im.convert("RGB"))
        sc = laplacian_variance(arr)
        scores.append((idx, sc))
        if sc > best_score:
            best_score = sc
            best_idx = idx
    return best_idx, scores


def encode_and_mux(
    frame_paths: list,
    audio_path: str,
    output_path: str,
    fps: int = LTX25_FPS,
    out_w: int = 1920,
    out_h: int = 1080,
) -> str:
    """Encode joined PNG frames to exact 1080p H.264 MP4 and mux the original full audio."""
    if not frame_paths:
        raise ValueError("没有可编码的视频帧")
    with Image.open(frame_paths[0]) as first_frame:
        frame_size = first_frame.size
    target_size = (int(out_w), int(out_h))
    if (frame_size, target_size) in (((1920, 1088), (1920, 1080)), ((1088, 1920), (1080, 1920))):
        # Remove the 8 alignment pixels symmetrically, without stretching the image.
        video_filter = f"crop={target_size[0]}:{target_size[1]}:(iw-ow)/2:(ih-oh)/2,setsar=1"
    elif frame_size == target_size:
        video_filter = f"scale={target_size[0]}:{target_size[1]}:flags=lanczos"
    else:
        # Preserve aspect ratio for legacy or other input sizes, then center-crop.
        video_filter = (
            f"scale={target_size[0]}:{target_size[1]}:force_original_aspect_ratio=increase:"
            f"force_divisible_by=2:flags=lanczos,"
            f"crop={target_size[0]}:{target_size[1]},setsar=1"
        )
    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ltx25_mux_") as td:
        for i, fp in enumerate(frame_paths):
            dst = os.path.join(td, f"f_{i:06d}.png")
            try:
                os.link(fp, dst)
            except OSError:
                shutil.copy2(fp, dst)
        cmd = [
            _ffmpeg_exe(), "-y", "-v", "error",
            "-framerate", str(int(fps)),
            "-i", os.path.join(td, "f_%06d.png"),
            "-i", str(audio_path),
            "-vf", video_filter,
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16",
            "-c:a", "aac", "-b:a", "192k",
            "-shortest",
            str(output_path),
        ]
        subprocess.run(cmd, check=True, capture_output=True)
    return output_path


def default_workflow_path() -> str:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    fname = str(getattr(config, "LTX25_WORKFLOW_FILE", "LTX25_16GB_1080p_Audio2Video_Split30s_LowVRAM_Locked_API.json"))
    return os.path.join(root, "workflow", fname)


def load_ltx25_workflow(workflow_path: str = "") -> dict:
    path = workflow_path or default_workflow_path()
    if not os.path.isfile(path):
        raise FileNotFoundError(f"LTX-2.5 工作流文件不存在：{path}")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _find_node_id(wf: dict, preferred_id: str, class_type: str) -> str:
    node = wf.get(preferred_id)
    if isinstance(node, dict) and node.get("class_type") == class_type:
        return preferred_id
    for nid, item in wf.items():
        if isinstance(item, dict) and item.get("class_type") == class_type:
            return str(nid)
    return preferred_id if preferred_id in wf else ""


_RE_PICTURE_TAG = re.compile(r"<\s*Picture\s*\d+\s*>", re.I)
_RE_D_TAG = re.compile(r"</?\s*d\s*>", re.I)
_RE_MINIMAX_LINE = re.compile(
    r"(?:^|\s)(?:"
    r"Exact speech:|Self-talk:|Entire-scene self-talk:|"
    r"Use\s+<\s*Picture|do not cut to (?:the )?portrait|portrait reference|"
    r"Start from the first frame and end on the last frame|"
    r"(?:End|Last) frame:|肖像只认人"
    r")",
    re.I,
)


def clean_ltx25_prompt(prompt: str) -> str:
    """Strip MiniMax H3-specific markup (<Picture N>, <d>, Exact speech, portrait/last-frame lock lines)."""
    lines = []
    for raw_line in str(prompt or "").splitlines():
        if _RE_MINIMAX_LINE.search(raw_line):
            continue
        cleaned = _RE_PICTURE_TAG.sub("", raw_line)
        cleaned = _RE_D_TAG.sub("", cleaned)
        cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines).strip()


def build_locked_ltx25_prompt(prompt: str = "", mode: str = "", *, video_kind: str = "talk") -> str:
    """t508u/t509u: Return a clean positive English LTX-2.5 prompt tailored to video_kind.
    - talk: locked speech/singing lip-sync template.
    - bg/still/report/city/site: calm background template with relaxed closed lips (no forced lip sync).
    - speak/story*: clean action template (optionally keeping safe English description stripped of MiniMax markup)."""
    k = str(video_kind or "talk").strip().lower()
    if k in LTX25_BG_KINDS:
        return LTX25_LOCKED_PROMPT_BG
    if k != "talk":
        # t509u: 只用固定模板，不再拼接 clean_ltx25_prompt 的结果（会漏进 MiniMax 模板文字，导致乱加人物）
        return LTX25_LOCKED_PROMPT_ACT
    m = str(mode or "").strip().lower()
    if m == "sing":
        return LTX25_LOCKED_PROMPT_SING
    if m == "speak":
        return LTX25_LOCKED_PROMPT_SPEAK
    return LTX25_LOCKED_PROMPT


def build_ltx25_prompt(
    workflow: dict,
    *,
    image_name: str,
    audio_name: str,
    prompt: str,
    length: int,
    width: int,
    height: int,
    fps: int = LTX25_FPS,
    seed: int = 42,
    negative: str = "",
    filename_prefix: str = "ltx25_seg",
    strength_stage1: float = LTX25_STAGE1_STRENGTH,
    video_kind: str = "talk",
) -> dict:
    """Populate a copy of the LTX-2.5 API workflow JSON for one ComfyUI segment."""
    wf = copy.deepcopy(workflow)
    neg = str(negative or "").strip() or LTX25_DEFAULT_NEGATIVE

    nid_img = _find_node_id(wf, "6", "LoadImage")
    nid_aud = _find_node_id(wf, "7", "LoadAudio")
    nid_cond = _find_node_id(wf, "10", "LTXVConditioning")
    nid_lat = _find_node_id(wf, "12", "EmptyLTXVLatentVideo")
    nid_i2v = _find_node_id(wf, "13", "LTXVImgToVideoInplace")
    nid_cv = _find_node_id(wf, "31", "CreateVideo")
    nid_sv = _find_node_id(wf, "32", "SaveVideo")

    if nid_img:
        wf[nid_img]["inputs"]["image"] = image_name
    if nid_aud:
        wf[nid_aud]["inputs"]["audio"] = audio_name
    if "8" in wf and wf["8"].get("class_type") == "CLIPTextEncode":
        wf["8"]["inputs"]["text"] = build_locked_ltx25_prompt(prompt, video_kind=video_kind)
    if "9" in wf and wf["9"].get("class_type") == "CLIPTextEncode":
        wf["9"]["inputs"]["text"] = neg
    if nid_cond:
        wf[nid_cond]["inputs"]["frame_rate"] = float(fps)
    if nid_lat:
        wf[nid_lat]["inputs"]["width"] = int(width)
        wf[nid_lat]["inputs"]["height"] = int(height)
        wf[nid_lat]["inputs"]["length"] = int(length)
    if nid_i2v:
        wf[nid_i2v]["inputs"]["strength"] = float(strength_stage1)

    for nid, item in wf.items():
        if isinstance(item, dict) and item.get("class_type") == "RandomNoise":
            item["inputs"]["noise_seed"] = int(seed)

    if nid_cv:
        wf[nid_cv]["inputs"]["fps"] = float(fps)
    if nid_sv:
        wf[nid_sv]["inputs"]["filename_prefix"] = str(filename_prefix)
    return wf


def run_comfy_ltx25_segment(
    *,
    comfy_url: str,
    workflow: dict,
    image_path: str,
    audio_path: str,
    length: int,
    prompt: str,
    width: int,
    height: int,
    fps: int = LTX25_FPS,
    seed: int = 42,
    negative: str = "",
    prefix: str = "ltx25_seg",
    output_path: str = "",
    video_kind: str = "talk",
    timeout_s: float = 1800.0,
    status=None,
) -> str:
    """Upload image + audio to ComfyUI on 192.168.1.185, submit LTX-2.5 workflow, poll, and download MP4."""
    from utility.sd_image_processor import _download_comfy_view

    say = status if callable(status) else (lambda m: print("🎬 [LTX-2.5] " + str(m)))
    base = str(comfy_url or getattr(config, "LTX25_COMFY_URL", "http://192.168.1.185:8188")).rstrip("/")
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

    img_name = _upload(image_path, f"ltx25_{stamp}_{os.path.basename(image_path)}")
    aud_name = _upload(audio_path, f"ltx25_{stamp}_{os.path.basename(audio_path)}")
    wf = build_ltx25_prompt(
        workflow,
        image_name=img_name,
        audio_name=aud_name,
        prompt=prompt,
        length=length,
        width=width,
        height=height,
        fps=fps,
        seed=seed,
        negative=negative,
        filename_prefix=f"video/{prefix}_{stamp}",
        video_kind=video_kind,
    )

    client_id = str(uuid.uuid4())
    resp = requests.post(f"{base}/prompt", json={"prompt": wf, "client_id": client_id}, timeout=60)
    if resp.status_code != 200:
        raise RuntimeError(f"LTX-2.5 ComfyUI /prompt HTTP {resp.status_code}: {resp.text[:800]}")
    prompt_id = resp.json()["prompt_id"]
    say(f"已提交 LTX-2.5 prompt_id={prompt_id}（{length} 帧，Stage1 {width}×{height}，seed={seed}）")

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
                        f"LTX-2.5 ComfyUI {base} 连续 {net_fails} 次连不上（任务 {prompt_id}）"
                    ) from exc
        entry = h.get(prompt_id)
        if entry and (entry.get("status") or {}).get("completed") is not None:
            st = entry.get("status") or {}
            if st.get("status_str") == "error":
                err = next((m[1] for m in st.get("messages", []) if m and m[0] == "execution_error"), {})
                raise RuntimeError(
                    f"LTX-2.5 ComfyUI 运行出错（{err.get('node_type')}）：{str(err.get('exception_message'))[:500]}"
                )
            if entry.get("outputs"):
                break
        elapsed = time.monotonic() - started
        if elapsed - last_say >= 30:
            say(f"LTX-2.5 生成中 … {int(elapsed)} 秒")
            last_say = elapsed
        time.sleep(3.0)
    else:
        raise RuntimeError(f"等了 {int(timeout_s)} 秒，LTX-2.5 ComfyUI 还没生成完（prompt_id={prompt_id}）")

    files = []
    for out in (entry.get("outputs") or {}).values():
        for key in ("images", "videos", "gifs"):
            files += [
                x for x in (out.get(key) or [])
                if str(x.get("filename", "")).lower().endswith((".mp4", ".webm", ".mov", ".mkv"))
            ]
    if not files:
        raise RuntimeError(
            f"LTX-2.5 ComfyUI 完成了但没有视频输出：{json.dumps(entry.get('outputs'), ensure_ascii=False)[:300]}"
        )
    v = files[0]
    if not output_path:
        output_path = os.path.join(tempfile.gettempdir(), f"ltx25_{stamp}_{v['filename']}")
    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
    say(f"下载 {v['filename']} → {output_path}")
    _download_comfy_view(base, v, say=say, dest=output_path)
    return output_path


def generate_ltx25_video(
    image_path: str,
    audio_path: str,
    prompt: str,
    *,
    output_path: str = "",
    orientation: str = "landscape",
    comfy_url: str = "",
    workflow_path: str = "",
    seed: int = None,
    negative: str = "",
    status=None,
    fps: int = LTX25_FPS,
    max_seconds: float = LTX25_MAX_SECONDS,
    lookback_min: int = LTX25_LOOKBACK_MIN,
    lookback_max: int = LTX25_LOOKBACK_MAX,
    video_kind: str = "talk",
    cap_seconds: float = None,
    segment_runner=None,
) -> str:
    """Generate a lip-synced 1080p speech/singing video with LTX-2.5 on 192.168.1.185.

    - Serializes concurrent callers via _LTX25_LOCK.
    - Splits audio > max_seconds (30s) into equal parts (2 halves for 30–60s; ceil(dur/30) if >60s).
    - Chains segments by picking the sharpest frame 2–3 frames before the end of the previous segment's
      target span and slicing the next segment's audio from that exact frame timestamp.
    - Muxes the original full audio onto the final joined 1080p MP4.
    """
    say = status if callable(status) else (lambda m: print("🎬 [LTX-2.5] " + str(m)))
    if not image_path or not os.path.isfile(image_path):
        raise FileNotFoundError(f"LTX-2.5 起始图不存在：{image_path}")
    if not audio_path or not os.path.isfile(audio_path):
        raise ValueError("LTX-2.5 需要场景音频，当前场景没有音频，无法用 LTX 生成。请改选 MiniMax 或先添加场景音频。")

    dur = probe_audio_duration(audio_path)
    # t509u: cap_seconds（非配说话唱歌类型选的「最长15秒 / 最长10秒」）是每一段的最长，不是截断音频。
    # 整段音频保留，超过上限就等分成每段 ≤ 上限的几段依次衔接。
    _cap = float(cap_seconds) if cap_seconds and float(cap_seconds) > 0 else 0.0
    if _cap > 0:
        max_seconds = min(float(max_seconds or LTX25_MAX_SECONDS), _cap)
    plan = plan_ltx25_segments(dur, max_seconds=max_seconds, fps=fps)
    fps_i = plan["fps"]
    total_target_frames = plan["total_frames"]
    n_parts = plan["parts"]
    s1_w, s1_h, out_w, out_h = ltx25_dimensions(orientation)
    base_seed = int(seed) if seed is not None else random.randint(1, 2**31 - 1)
    url = str(comfy_url or getattr(config, "LTX25_COMFY_URL", "http://192.168.1.185:8188")).rstrip("/")

    if not output_path:
        dest_dir = getattr(config, "WORKING_DIR", tempfile.gettempdir())
        os.makedirs(dest_dir, exist_ok=True)
        output_path = os.path.join(dest_dir, time.strftime("ltx25_%Y%m%d_%H%M%S") + ".mp4")

    wf_template = None if segment_runner is not None else load_ltx25_workflow(workflow_path)
    runner = segment_runner or (
        lambda **kw: run_comfy_ltx25_segment(
            comfy_url=url,
            workflow=wf_template,
            video_kind=video_kind,
            status=say,
            **kw,
        )
    )

    say(
        f"LTX-2.5（{video_kind or 'talk'}）：{dur:.2f} 秒（{total_target_frames} 帧 @ {fps_i}fps），"
        + (f"单段生成（≤ {max_seconds:g} 秒）" if n_parts == 1 else f"超过 {max_seconds:g} 秒，等分为 {n_parts} 段依次衔接")
        + f"，Stage1 {s1_w}×{s1_h} → 成品 {out_w}×{out_h}"
    )

    with _LTX25_LOCK:
        with tempfile.TemporaryDirectory(prefix="ltx25_work_") as work_dir:
            if n_parts == 1:
                gen_frames = align_ltx_frames(total_target_frames)
                seg_audio = os.path.join(work_dir, "seg0.wav")
                slice_audio_ffmpeg(audio_path, seg_audio, 0.0, gen_frames / fps_i)
                seg_mp4 = os.path.join(work_dir, "seg0.mp4")
                got = runner(
                    image_path=image_path,
                    audio_path=seg_audio,
                    length=gen_frames,
                    prompt=prompt,
                    width=s1_w,
                    height=s1_h,
                    fps=fps_i,
                    seed=base_seed,
                    negative=negative,
                    prefix="ltx25_s1",
                    output_path=seg_mp4,
                )
                frames = extract_frames_ffmpeg(got, os.path.join(work_dir, "f0"))
                kept = frames[:total_target_frames]
            else:
                kept = []
                handoff_img = image_path
                for part_idx in range(n_parts):
                    rem_parts = n_parts - part_idx
                    if part_idx == 0:
                        start_sec = 0.0
                        seg_target = max(lookback_max + 2, total_target_frames // n_parts)
                        gen_frames = align_ltx_frames(seg_target)
                        seg_audio = os.path.join(work_dir, f"seg{part_idx}.wav")
                        slice_audio_ffmpeg(audio_path, seg_audio, start_sec, gen_frames / fps_i)
                        say(f"第 1/{n_parts} 段：0.00s 起，目标 {seg_target} 帧，生成 {gen_frames} 帧（8k+1）")
                        got = runner(
                            image_path=handoff_img,
                            audio_path=seg_audio,
                            length=gen_frames,
                            prompt=prompt,
                            width=s1_w,
                            height=s1_h,
                            fps=fps_i,
                            seed=base_seed,
                            negative=negative,
                            prefix=f"ltx25_s{part_idx + 1}",
                            output_path=os.path.join(work_dir, f"seg{part_idx}.mp4"),
                        )
                        frames_p = extract_frames_ffmpeg(got, os.path.join(work_dir, f"f{part_idx}"))
                        usable = frames_p[: min(len(frames_p), seg_target)]
                        chosen_idx, scores = pick_sharpest_frame(usable, lookback_min, lookback_max, min_index=0)
                        kept = list(usable[: chosen_idx + 1])
                        handoff_img = usable[chosen_idx]
                        say(
                            f"第 1 段衔接帧：回看 {lookback_min}–{lookback_max} 帧，"
                            f"选中帧 #{chosen_idx}（t={chosen_idx / fps_i:.3f}s，清晰度={dict(scores)[chosen_idx]:.6f}）"
                        )
                    else:
                        handoff_global_idx = len(kept) - 1
                        start_sec = handoff_global_idx / fps_i
                        remaining = max(0, total_target_frames - len(kept))
                        if remaining <= 0:
                            break
                        if rem_parts == 1:
                            need_new = remaining
                        else:
                            need_new = max(lookback_max + 2, remaining // rem_parts)
                        seg_target = need_new + 1
                        gen_frames = align_ltx_frames(seg_target)
                        seg_audio = os.path.join(work_dir, f"seg{part_idx}.wav")
                        slice_audio_ffmpeg(audio_path, seg_audio, start_sec, gen_frames / fps_i)
                        say(
                            f"第 {part_idx + 1}/{n_parts} 段：{start_sec:.3f}s 起，"
                            f"需新帧 {need_new}，生成 {gen_frames} 帧（8k+1）"
                        )
                        got = runner(
                            image_path=handoff_img,
                            audio_path=seg_audio,
                            length=gen_frames,
                            prompt=prompt,
                            width=s1_w,
                            height=s1_h,
                            fps=fps_i,
                            seed=base_seed + part_idx,
                            negative=negative,
                            prefix=f"ltx25_s{part_idx + 1}",
                            output_path=os.path.join(work_dir, f"seg{part_idx}.mp4"),
                        )
                        frames_p = extract_frames_ffmpeg(got, os.path.join(work_dir, f"f{part_idx}"))
                        if rem_parts == 1:
                            kept.extend(frames_p[1 : 1 + remaining])
                        else:
                            usable = frames_p[: min(len(frames_p), seg_target)]
                            chosen_idx, scores = pick_sharpest_frame(
                                usable, lookback_min, lookback_max, min_index=1
                            )
                            kept.extend(usable[1 : chosen_idx + 1])
                            handoff_img = usable[chosen_idx]
                            say(
                                f"第 {part_idx + 1} 段衔接帧：选中段内帧 #{chosen_idx}（全局 t={(len(kept) - 1) / fps_i:.3f}s）"
                            )
                kept = kept[:total_target_frames]

            say(f"拼接完成（共 {len(kept)} 帧），编码 {out_w}×{out_h} 并混入原音频 → {output_path}")
            encode_and_mux(kept, audio_path, output_path, fps=fps_i, out_w=out_w, out_h=out_h)
    return output_path
