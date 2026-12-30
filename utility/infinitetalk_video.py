"""InfiniteTalk (ComfyUI native WanInfiniteTalkToVideo + LightX2V) + NVIDIA RTX VSR 1080p on asus-ai (192.168.1.185).

t511u: based on the tested run on asus-ai (history e9cdc556, 832x480, 6 steps, Euler/normal, CFG 1.0,
LightX2V LoRA 1.0, PathchSageAttentionKJ auto, 25 fps) and the saved GUI workflow
InfiniteTalk_Native_LightX2V_RTX_VSR_1080p (easy cleanGpuUsed -> RTX VSR ULTRA -> 1080p).

Long audio: the graph chains InfiniteTalk extension windows itself. Window = 81 frames (3.24 s);
each extension reuses the last 9 motion frames and adds 72 new frames (2.88 s). The number of
extension windows is computed from the audio duration, the result is trimmed to the audio length,
and the original audio is muxed into the final 1080p MP4.

Shares _ASUS_AI_GPU_LOCK with LTX-2.5 and LongCat so the three never run concurrently on 192.168.1.185.
"""
import json
import math
import os
import random
import shutil
import subprocess
import tempfile
import time
import uuid

import requests

import config
from utility import ltx25_video as _ltx

INFINITETALK_FPS = int(getattr(config, "INFINITETALK_FPS", 25))
INFINITETALK_WINDOW = 81
INFINITETALK_MOTION = 9
INFINITETALK_STEPS = 6
INFINITETALK_BG_KINDS = ("still", "report", "city", "site")  # same as config_prompt.VIDEO_BG_KINDS
INFINITETALK_SPEAK_KINDS = ("speak", "story_link", "story_chain", "story_fit")
INFINITETALK_VSR_CHUNK_FRAMES = 250
# asus-ai ComfyUI ImageFromBatch limits: batch_index -16384..16384, length 1..4096.
INFINITETALK_BATCH_INDEX_MAX = 16384

# The prompt used by the tested run on asus-ai.
INFINITETALK_TESTED_PROMPT = (
    "A person speaking naturally to the camera with clear facial expressions, accurate lip sync, and steady lighting. "
    "The mouth opens with the voice and then closes gradually and smoothly, without snapping shut."
)
INFINITETALK_MOUTH_RELEASE_SEC = 0.12  # 收声后约 3 帧（25fps）让驱动音频慢慢落下，闭嘴不那么突然
INFINITETALK_MOUTH_GRAIN_SEC = 0.024
INFINITETALK_AUDIO_SCALE = 1.0  # 保持 1.0：再降低会连张嘴也变弱，口型会跟不上
INFINITETALK_PROMPT_TALK = INFINITETALK_TESTED_PROMPT
INFINITETALK_PROMPT_BG = (
    "A continuous single-take shot of the exact same scene and person from the image, remaining calm and natural "
    "with relaxed closed lips, gentle breathing and subtle ambient movement, steady camera and steady lighting."
)
INFINITETALK_PROMPT_ACT = (
    "A continuous single-take shot of the exact same person and setting from the image, performing natural "
    "expressive motion and facial expressions synchronized with the audio, steady camera and steady lighting. "
    "The mouth opens with the voice and then closes gradually and smoothly, without snapping shut."
)

INFINITETALK_PROMPT_SPEAK = (
    "A continuous single-take shot of the exact same person and setting from the image, speaking naturally "
    "with accurate lip sync to the audio from the very first moment through the end, with natural expressive "
    "mouth movement and facial expressions, steady camera and steady lighting. "
    "The mouth opens with the voice and then closes gradually and smoothly, without snapping shut."
)

# asus-ai trial: 5.94 s audio (149 frames, 2 windows), 832x480, 6 steps + SageAttention: generation 219.1 s
# + RTX VSR 5.65 s. ~37 s per second of audio. Timeout: at least 2400 s, or 900 s + 120 s per audio second.
INFINITETALK_TIMEOUT_MIN = float(getattr(config, "INFINITETALK_TIMEOUT_MIN", 2400.0))
INFINITETALK_TIMEOUT_BASE = float(getattr(config, "INFINITETALK_TIMEOUT_BASE", 900.0))
INFINITETALK_TIMEOUT_PER_AUDIO_SEC = float(getattr(config, "INFINITETALK_TIMEOUT_PER_AUDIO_SEC", 120.0))


def infinitetalk_timeout_seconds(audio_seconds: float) -> float:
    dur = max(0.0, float(audio_seconds or 0.0))
    return max(INFINITETALK_TIMEOUT_MIN, INFINITETALK_TIMEOUT_BASE + INFINITETALK_TIMEOUT_PER_AUDIO_SEC * dur)


def infinitetalk_dimensions(orientation: str = "landscape") -> tuple:
    """Return (native_w, native_h, out_w, out_h): 832x480 -> RTX VSR 1920x1080 (portrait swapped)."""
    if str(orientation or "").strip().lower() == "portrait":
        return 480, 832, 1080, 1920
    return 832, 480, 1920, 1080


def plan_infinitetalk_windows(audio_seconds: float, fps: int = INFINITETALK_FPS,
                              window: int = INFINITETALK_WINDOW, motion: int = INFINITETALK_MOTION) -> dict:
    """Window plan: target frames = round(audio * fps); windows = 1 if target <= 81 else 1 + ceil((target-81)/72)."""
    dur = float(audio_seconds or 0.0)
    if dur <= 0:
        raise ValueError("InfiniteTalk 需要有效的场景音频")
    target = max(1, int(round(dur * fps)))
    step = window - motion
    windows = 1 if target <= window else 1 + int(math.ceil((target - window) / step))
    capacity = window + (windows - 1) * step
    return {"audio_seconds": dur, "fps": fps, "target_frames": target, "windows": windows,
            "extend_windows": windows - 1, "capacity_frames": capacity}


def build_infinitetalk_prompt_text(prompt: str = "", *, video_kind: str = "talk") -> str:
    """Fixed English templates only (never append the MiniMax prompt)."""
    k = str(video_kind or "talk").strip().lower()
    if k == "talk":
        return INFINITETALK_PROMPT_TALK
    if k in INFINITETALK_BG_KINDS:
        return INFINITETALK_PROMPT_BG
    if k in INFINITETALK_SPEAK_KINDS or k.startswith("story_"):
        return INFINITETALK_PROMPT_SPEAK
    return INFINITETALK_PROMPT_ACT


def build_infinitetalk_workflow(
    *,
    image_name: str,
    audio_name: str,
    target_frames: int,
    prompt: str = "",
    video_kind: str = "talk",
    width: int = 832,
    height: int = 480,
    out_w: int = 1920,
    out_h: int = 1080,
    seed: int = 42,
    steps: int = INFINITETALK_STEPS,
    window: int = INFINITETALK_WINDOW,
    motion: int = INFINITETALK_MOTION,
    filename_prefix: str = "infinitetalk_run/infinitetalk",
    upscale: bool = True,
) -> dict:
    """Build the API graph: base window + as many extension windows as needed for target_frames."""
    g = {}
    nid = [0]

    def add(class_type, inputs):
        nid[0] += 1
        g[str(nid[0])] = {"class_type": class_type, "inputs": inputs}
        return str(nid[0])

    unet = add("UNETLoader", {"unet_name": "Wan2_1-I2V-14B-480p_fp8_e4m3fn_scaled_KJ.safetensors", "weight_dtype": "default"})
    lora = add("LoraLoaderModelOnly", {
        "model": [unet, 0],
        "lora_name": "lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors",
        "strength_model": 1.0,
    })
    model = add("PathchSageAttentionKJ", {"model": [lora, 0], "sage_attention": "auto", "allow_compile": False})
    clip = add("CLIPLoader", {"clip_name": "umt5_xxl_int8_convrot.safetensors", "type": "wan", "device": "default"})
    pos = add("CLIPTextEncode", {"text": build_infinitetalk_prompt_text(prompt, video_kind=video_kind), "clip": [clip, 0]})
    neg = add("ConditioningZeroOut", {"conditioning": [pos, 0]})
    vae = add("VAELoader", {"vae_name": "wan_2.1_vae.safetensors"})
    mpatch = add("ModelPatchLoader", {"name": "wan2.1_infiniteTalk_single_fp16.safetensors"})
    aenc = add("AudioEncoderLoader", {"audio_encoder_name": "wav2vec2-chinese-base_fp16.safetensors"})
    img = add("LoadImage", {"image": image_name})
    aud = add("LoadAudio", {"audio": audio_name})
    aud_emb = add("AudioEncoderEncode", {"audio_encoder": [aenc, 0], "audio": [aud, 0]})
    sampler = add("KSamplerSelect", {"sampler_name": "euler"})

    step = window - motion
    target_frames = max(1, int(target_frames))
    windows = 1 if target_frames <= window else 1 + int(math.ceil((target_frames - window) / step))

    acc = None
    for i in range(windows):
        it_inputs = {
            "mode": "single_speaker",
            "model": [model, 0],
            "model_patch": [mpatch, 0],
            "positive": [pos, 0],
            "negative": [neg, 0],
            "vae": [vae, 0],
            "width": int(width),
            "height": int(height),
            "length": int(window),
            "start_image": [img, 0],
            "audio_encoder_output_1": [aud_emb, 0],
            "motion_frame_count": int(motion),
            "audio_scale": float(INFINITETALK_AUDIO_SCALE),
        }
        if acc is not None:
            it_inputs["previous_frames"] = [acc, 0]
        it = add("WanInfiniteTalkToVideo", it_inputs)
        guider = add("CFGGuider", {"model": [it, 0], "positive": [it, 1], "negative": [it, 2], "cfg": 1.0})
        sigmas = add("BasicScheduler", {"model": [it, 0], "scheduler": "normal", "steps": int(steps), "denoise": 1.0})
        noise = add("RandomNoise", {"noise_seed": int(seed) + i})
        samp = add("SamplerCustomAdvanced", {
            "noise": [noise, 0], "guider": [guider, 0], "sampler": [sampler, 0],
            "sigmas": [sigmas, 0], "latent_image": [it, 3],
        })
        dec = add("VAEDecode", {"samples": [samp, 0], "vae": [vae, 0]})
        if acc is None:
            acc = dec
        else:
            # Extension output starts with the motion frames; drop them (trim_image = motion) and keep the new frames.
            trimmed = add("ImageFromBatch", {"image": [dec, 0], "batch_index": [it, 4], "length": int(step)})
            acc = add("ImageBatch", {"image1": [acc, 0], "image2": [trimmed, 0]})

    final = add("ImageFromBatch", {"image": [acc, 0], "batch_index": 0, "length": int(target_frames)})
    frames = final
    if upscale:
        clean = add("easy cleanGpuUsed", {"anything": [final, 0]})
        frames = add("RTXVideoSuperResolution", {
            "images": [clean, 0],
            "resize_type": "target dimensions",
            "resize_type.width": int(out_w),
            "resize_type.height": int(out_h),
            "quality": "ULTRA",
            "strength": 1.0,
            "image_encoding": "8-bit RGB",
        })
    vid = add("CreateVideo", {"images": [frames, 0], "fps": float(INFINITETALK_FPS), "audio": [aud, 0]})
    add("SaveVideo", {"video": [vid, 0], "filename_prefix": str(filename_prefix), "format": "auto", "format.codec": "auto"})
    return g


def build_infinitetalk_vsr_workflow(
    *,
    video_name: str,
    audio_name: str,
    out_w: int = 1920,
    out_h: int = 1080,
    filename_prefix: str = "infinitetalk_run/infinitetalk_vsr",
    start_frame: int = None,
    length: int = None,
) -> dict:
    """Second job: RTX VSR ULTRA of the native 832x480 clip to 1080p, muxing the original scene audio.

    Kept separate from generation (like run_infinitetalk.py, which calls /free before the streaming VSR)
    so the accumulated frame batches of a long clip are released before the 1080p float batch is allocated.
    """
    g = {
        "1": {"class_type": "LoadVideo", "inputs": {"file": video_name}},
        "2": {"class_type": "GetVideoComponents", "inputs": {"video": ["1", 0]}},
        "3": {"class_type": "easy cleanGpuUsed", "inputs": {"anything": ["2", 0]}},
        "4": {"class_type": "RTXVideoSuperResolution", "inputs": {
            "images": ["3", 0],
            "resize_type": "target dimensions",
            "resize_type.width": int(out_w),
            "resize_type.height": int(out_h),
            "quality": "ULTRA",
            "strength": 1.0,
            "image_encoding": "8-bit RGB",
        }},
        "5": {"class_type": "LoadAudio", "inputs": {"audio": audio_name}},
        "6": {"class_type": "CreateVideo", "inputs": {"images": ["4", 0], "fps": float(INFINITETALK_FPS), "audio": ["5", 0]}},
        "7": {"class_type": "SaveVideo", "inputs": {
            "video": ["6", 0], "filename_prefix": str(filename_prefix), "format": "auto", "format.codec": "auto",
        }},
    }
    if start_frame is not None:
        g["8"] = {"class_type": "ImageFromBatch", "inputs": {
            "image": ["2", 0], "batch_index": int(start_frame), "length": int(length),
        }}
        g["3"]["inputs"]["anything"] = ["8", 0]
        # Chunks are video-only; the original audio is muxed once after concatenation.
        del g["5"]
        del g["6"]["inputs"]["audio"]
    elif length is not None:
        del g["5"]
        del g["6"]["inputs"]["audio"]
    return g


def plan_infinitetalk_vsr_chunks(total_frames: int, chunk_frames: int = INFINITETALK_VSR_CHUNK_FRAMES) -> list:
    """Contiguous (start_frame, length) ranges covering every frame exactly once."""
    total = int(total_frames)
    size = int(chunk_frames)
    if total <= 0 or size <= 0:
        raise ValueError("InfiniteTalk 超分帧数无效")
    return [(s, min(size, total - s)) for s in range(0, total, size)]


def _run_ffmpeg(args: list) -> subprocess.CompletedProcess:
    proc = subprocess.run([_ltx._ffmpeg_exe(), "-y", "-v", "error", *args], capture_output=True)
    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", errors="replace")[-600:]
        raise RuntimeError(f"InfiniteTalk ffmpeg 失败：{err}")
    return proc


def count_infinitetalk_frames(path: str) -> int:
    proc = _run_ffmpeg(["-i", str(path), "-map", "0:v:0", "-f", "framecrc", "-"])
    return sum(
        1 for line in (proc.stdout or b"").splitlines()
        if line.strip() and not line.lstrip().startswith(b"#")
    )


def _check_frames(path: str, expected: int) -> None:
    got = count_infinitetalk_frames(path)
    if got != int(expected):
        raise RuntimeError(f"InfiniteTalk 视频帧数不符：{path}，应为 {expected} 帧，实际 {got} 帧")


def split_infinitetalk_native(native_path: str, dst: str, start_frame: int, length: int) -> str:
    """Frame-exact local split, only needed beyond ImageFromBatch's batch_index limit."""
    _run_ffmpeg([
        "-i", str(native_path), "-map", "0:v:0",
        "-vf", f"trim=start_frame={int(start_frame)}:end_frame={int(start_frame) + int(length)},setpts=PTS-STARTPTS",
        "-r", str(INFINITETALK_FPS), "-an",
        "-c:v", "libx264", "-qp", "0", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(dst),
    ])
    _check_frames(dst, length)
    return dst


def concat_infinitetalk_vsr(parts: list, counts: list, audio_path: str, output_path: str) -> str:
    """Losslessly join upscaled chunks (video stream copy) and mux the original audio once."""
    if not parts or len(parts) != len(counts):
        raise ValueError("InfiniteTalk 没有可拼接的超分片段")
    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="infinitetalk_concat_") as td:
        listing = os.path.join(td, "list.txt")
        with open(listing, "w", encoding="utf-8", newline="\n") as f:
            for part, n in zip(parts, counts):
                name = os.path.abspath(part).replace("\\", "/").replace("'", "'\\''")
                f.write(f"file '{name}'\n")
                f.write(f"duration {int(n) / float(INFINITETALK_FPS):.6f}\n")
        joined = os.path.join(td, "joined.mp4")
        _run_ffmpeg([
            "-f", "concat", "-safe", "0", "-i", listing, "-i", str(audio_path),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", joined,
        ])
        _check_frames(joined, sum(int(n) for n in counts))
        shutil.move(joined, output_path)
    return output_path


def free_infinitetalk_models(comfy_url: str, status=None) -> bool:
    """Ask ComfyUI to unload models and free memory between generation and VSR (same as the tested CLI)."""
    try:
        resp = requests.post(
            str(comfy_url).rstrip("/") + "/free",
            json={"unload_models": True, "free_memory": True},
            timeout=60,
        )
        return resp.status_code == 200
    except requests.RequestException as exc:
        if callable(status):
            status(f"InfiniteTalk /free 失败（继续超分）：{exc}")
        return False


def default_infinitetalk_workflow_path() -> str:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    fname = str(getattr(config, "INFINITETALK_WORKFLOW_FILE", "InfiniteTalk_832x480_6step_Sage_RTX_VSR_1080p_API.json"))
    return os.path.join(root, "workflow", fname)


def run_comfy_infinitetalk_job(
    *,
    comfy_url: str,
    workflow: dict,
    output_path: str = "",
    timeout_s: float = 2400.0,
    status=None,
) -> str:
    """Submit a prepared InfiniteTalk graph, poll, and download the MP4."""
    from utility.sd_image_processor import _download_comfy_view

    say = status if callable(status) else (lambda m: print("🎬 [InfiniteTalk] " + str(m)))
    base = str(comfy_url or getattr(config, "INFINITETALK_COMFY_URL", "http://192.168.1.185:8188")).rstrip("/")
    save_ids = [str(k) for k, v in workflow.items() if v.get("class_type") == "SaveVideo"]
    if len(save_ids) != 1:
        raise ValueError("InfiniteTalk workflow 必须只有一个 SaveVideo 节点")
    save_id = save_ids[0]
    client_id = str(uuid.uuid4())
    resp = requests.post(f"{base}/prompt", json={"prompt": workflow, "client_id": client_id}, timeout=60)
    if resp.status_code != 200:
        raise RuntimeError(f"InfiniteTalk ComfyUI /prompt HTTP {resp.status_code}: {resp.text[:800]}")
    prompt_id = resp.json()["prompt_id"]
    say(f"已提交 InfiniteTalk prompt_id={prompt_id}")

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
                        f"InfiniteTalk ComfyUI {base} 连续 {net_fails} 次连不上（任务 {prompt_id}）"
                    ) from exc
        entry = h.get(prompt_id)
        if entry:
            st = entry.get("status") or {}
            msgs = [m for m in (st.get("messages") or []) if m]
            interrupted = next((m for m in msgs if m[0] == "execution_interrupted"), None)
            if interrupted is not None:
                raise RuntimeError(f"InfiniteTalk ComfyUI 运行被中断（prompt_id={prompt_id}）")
            if st.get("status_str") == "error" or any(m[0] == "execution_error" for m in msgs):
                err = next((m[1] for m in msgs if m[0] == "execution_error" and len(m) > 1 and isinstance(m[1], dict)), {})
                raise RuntimeError(
                    f"InfiniteTalk ComfyUI 运行出错（{err.get('node_type')}）：{str(err.get('exception_message'))[:500]}"
                )
            if st.get("completed") is not None:
                if (entry.get("outputs") or {}).get(save_id):
                    break
                if st.get("completed") is True:
                    break
        elapsed = time.monotonic() - started
        if elapsed - last_say >= 30:
            say(f"InfiniteTalk 生成中 … {int(elapsed)} 秒")
            last_say = elapsed
        time.sleep(3.0)
    else:
        raise RuntimeError(f"等了 {int(timeout_s)} 秒，InfiniteTalk ComfyUI 还没生成完（prompt_id={prompt_id}）")

    # LoadVideo also records a preview of its input video in history; use only the SaveVideo node.
    files = []
    out = (entry.get("outputs") or {}).get(save_id) or {}
    for key in ("images", "videos", "gifs"):
        files += [
            x for x in (out.get(key) or [])
            if str(x.get("filename", "")).lower().endswith((".mp4", ".webm", ".mov", ".mkv"))
            and x.get("type", "output") == "output"
        ]
    if not files:
        raise RuntimeError(
            f"InfiniteTalk ComfyUI 完成了但没有视频输出：{json.dumps(entry.get('outputs'), ensure_ascii=False)[:300]}"
        )
    v = files[0]
    if not output_path:
        output_path = os.path.join(tempfile.gettempdir(), f"infinitetalk_{uuid.uuid4().hex[:6]}_{v['filename']}")
    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
    say(f"下载 {v['filename']} → {output_path}")
    _download_comfy_view(base, v, say=say, dest=output_path)
    return output_path


def _upload(base: str, path: str, name: str) -> str:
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


def _probe_audio_layout(audio_path: str) -> tuple[int, int]:
    proc = subprocess.run(
        [
            "ffprobe",
            "-v", "error", "-select_streams", "a:0",
            "-show_entries", "stream=sample_rate,channels",
            "-of", "csv=p=0", str(audio_path),
        ],
        capture_output=True, text=True,
    )
    parts = (proc.stdout or "").strip().split(",")
    if proc.returncode != 0 or len(parts) < 2:
        raise RuntimeError(f"读不出音频格式：{audio_path}")
    return int(parts[0]), int(parts[1])


def smooth_infinitetalk_drive_audio(src: str, dst: str) -> str:
    """给 InfiniteTalk 用的驱动音频：开口立刻跟上，收声后拖一小段再落下。

    成片仍合入原来的场景音频。这里只改送给口型的那一份，避免闭嘴在一两帧里突然合上。
    """
    import numpy as np

    sample_rate, channels = _probe_audio_layout(src)
    proc = subprocess.run(
        [_ltx._ffmpeg_exe(), "-v", "error", "-i", str(src), "-f", "f32le", "-acodec", "pcm_f32le", "-"],
        capture_output=True,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError(f"驱动音频解码失败：{src}")
    samples = np.frombuffer(proc.stdout, dtype=np.float32)
    if channels > 1:
        samples = samples.reshape(-1, channels)
    else:
        samples = samples.reshape(-1, 1)
    mono = np.max(np.abs(samples), axis=1)
    peak = float(mono.max()) if mono.size else 0.0
    thresh = max(peak * 0.06, 1e-4)
    # 过零点大约几毫秒，用短保持把一句话里的波形接住；真正停声后再开始收尾巴。
    hold_n = max(1, int(0.008 * sample_rate))
    release_n = max(1, int(INFINITETALK_MOUTH_RELEASE_SEC * sample_rate))
    grain = max(1, int(INFINITETALK_MOUTH_GRAIN_SEC * sample_rate))
    hist = np.zeros((grain, samples.shape[1]), dtype=np.float32)
    out = np.zeros_like(samples)
    pos = 0
    hold = 0
    tail = 0
    for i in range(samples.shape[0]):
        if mono[i] >= thresh:
            hold = hold_n
            tail = release_n
            out[i] = samples[i]
            hist[pos] = samples[i]
            pos = (pos + 1) % grain
        elif hold > 0:
            hold -= 1
            out[i] = samples[i]
        elif tail > 0:
            gain = tail / float(release_n)
            out[i] = hist[pos] * gain
            pos = (pos + 1) % grain
            tail -= 1
        else:
            out[i] = 0.0
    raw = np.clip(out, -1.0, 1.0).astype(np.float32).tobytes()
    enc = subprocess.run(
        [
            _ltx._ffmpeg_exe(), "-y", "-v", "error",
            "-f", "f32le", "-ar", str(sample_rate), "-ac", str(channels), "-i", "-",
            "-c:a", "pcm_s16le", str(dst),
        ],
        input=raw, capture_output=True,
    )
    if enc.returncode != 0 or not os.path.isfile(dst):
        raise RuntimeError(f"驱动音频没有写成：{dst}")
    return dst


def generate_infinitetalk_video(
    image_path: str,
    audio_path: str,
    prompt: str = "",
    *,
    output_path: str = "",
    orientation: str = "landscape",
    comfy_url: str = "",
    seed: int = None,
    video_kind: str = "talk",
    status=None,
    job_runner=None,
    steps: int = INFINITETALK_STEPS,
) -> str:
    """Generate an audio-driven 1080p video with InfiniteTalk on 192.168.1.185, any audio length.

    The full scene audio is used (never truncated); extension windows are chained automatically.
    """
    say = status if callable(status) else (lambda m: print("🎬 [InfiniteTalk] " + str(m)))
    if not image_path or not os.path.isfile(image_path):
        raise FileNotFoundError(f"InfiniteTalk 起始图不存在：{image_path}")
    if not audio_path or not os.path.isfile(audio_path):
        raise ValueError("InfiniteTalk 需要场景音频，当前场景没有音频，无法用 InfiniteTalk 生成。请改选 MiniMax 或先添加场景音频。")

    steps = int(steps)
    if steps not in (4, 6):
        raise ValueError(f"InfiniteTalk 只支持 4 步或 6 步：{steps}")
    dur = _ltx.probe_audio_duration(audio_path)
    plan = plan_infinitetalk_windows(dur)
    w, h, ow, oh = infinitetalk_dimensions(orientation)
    base_seed = int(seed) if seed is not None else random.randint(1, 2**31 - 1)
    base = str(comfy_url or getattr(config, "INFINITETALK_COMFY_URL",
                                    getattr(config, "LTX25_COMFY_URL", "http://192.168.1.185:8188"))).rstrip("/")
    if not output_path:
        dest_dir = getattr(config, "WORKING_DIR", tempfile.gettempdir())
        os.makedirs(dest_dir, exist_ok=True)
        output_path = os.path.join(dest_dir, time.strftime("infinitetalk_%Y%m%d_%H%M%S") + "_asus_ai.mp4")
    timeout_s = infinitetalk_timeout_seconds(dur)
    say(
        f"InfiniteTalk 生成：音频 {dur:.2f} 秒（{plan['target_frames']} 帧 @ {INFINITETALK_FPS}fps，原长，不截断），"
        f"{plan['windows']} 个窗口（首窗 81 帧 + 续接 {plan['extend_windows']} 窗，每窗新增 72 帧），"
        f"{w}×{h} {steps} 步 + SageAttention → RTX VSR {ow}×{oh}，最多等 {int(timeout_s)} 秒"
    )

    with _ltx._ASUS_AI_GPU_LOCK:
        stamp = f"{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        drive_path = audio_path
        drive_tmp = ""
        try:
            drive_tmp = os.path.join(tempfile.gettempdir(), f"infinitetalk_drive_{stamp}.wav")
            smooth_infinitetalk_drive_audio(audio_path, drive_tmp)
            drive_path = drive_tmp
        except Exception as exc:
            drive_tmp = ""
            drive_path = audio_path
            say(f"口型驱动音频没有做成平滑收声，仍用原音频：{exc}")
        if job_runner is None:
            img_name = _upload(base, image_path, f"infinitetalk_{stamp}_{os.path.basename(image_path)}")
            drive_name = _upload(base, drive_path, f"infinitetalk_{stamp}_drive.wav")
            aud_name = _upload(base, audio_path, f"infinitetalk_{stamp}_{os.path.basename(audio_path)}")
        else:
            img_name, drive_name, aud_name = image_path, drive_path, audio_path
        wf = build_infinitetalk_workflow(
            image_name=img_name,
            audio_name=drive_name,
            target_frames=plan["target_frames"],
            prompt=prompt,
            video_kind=video_kind,
            width=w, height=h, out_w=ow, out_h=oh,
            seed=base_seed,
            steps=steps,
            filename_prefix=f"infinitetalk_run/infinitetalk_{stamp}",
            upscale=False,
        )
        chunks = plan_infinitetalk_vsr_chunks(plan["target_frames"])
        chunked = len(chunks) > 1

        def chunk_workflow(i, video_name=""):
            start, length = chunks[i]
            prefix = f"infinitetalk_run/infinitetalk_vsr_{stamp}_{i + 1:03d}"
            if start <= INFINITETALK_BATCH_INDEX_MAX:
                return build_infinitetalk_vsr_workflow(
                    video_name=video_name, audio_name=aud_name, out_w=ow, out_h=oh,
                    filename_prefix=prefix, start_frame=start, length=length,
                )
            return build_infinitetalk_vsr_workflow(
                video_name=video_name, audio_name=aud_name, out_w=ow, out_h=oh,
                filename_prefix=prefix, length=length,
            )

        vsr_workflows = [chunk_workflow(i) for i in range(len(chunks))] if chunked else [
            build_infinitetalk_vsr_workflow(
                video_name="",
                audio_name=aud_name,
                out_w=ow, out_h=oh,
                filename_prefix=f"infinitetalk_run/infinitetalk_vsr_{stamp}",
            )
        ]
        if job_runner is not None:
            got = job_runner(
                workflow=wf, vsr_workflow=vsr_workflows[0], vsr_workflows=vsr_workflows,
                output_path=output_path, timeout_s=timeout_s, plan=plan,
            )
        else:
            native_path = os.path.join(
                os.path.dirname(os.path.abspath(output_path)) or ".",
                f"infinitetalk_{stamp}_native_{w}x{h}.mp4",
            )
            generated = False
            success = False
            work_dir = ""
            try:
                run_comfy_infinitetalk_job(
                    comfy_url=base, workflow=wf, output_path=native_path, timeout_s=timeout_s, status=say,
                )
                generated = True
                try:
                    say(f"InfiniteTalk 原生 {w}×{h} 生成完成，卸载模型后单独做 RTX VSR → {ow}×{oh}"
                        + (f"，分 {len(chunks)} 段（每段最多 {INFINITETALK_VSR_CHUNK_FRAMES} 帧）" if chunked else ""))
                    free_infinitetalk_models(base, status=say)
                    if not chunked:
                        vid_name = _upload(base, native_path, f"infinitetalk_{stamp}_native.mp4")
                        vsr_workflows[0]["1"]["inputs"]["file"] = vid_name
                        got = run_comfy_infinitetalk_job(
                            comfy_url=base, workflow=vsr_workflows[0], output_path=output_path,
                            timeout_s=timeout_s, status=say,
                        )
                    else:
                        work_dir = tempfile.mkdtemp(prefix=f"infinitetalk_{stamp}_vsr_")
                        need_full = any(start <= INFINITETALK_BATCH_INDEX_MAX for start, _ in chunks)
                        vid_name = _upload(base, native_path, f"infinitetalk_{stamp}_native.mp4") if need_full else ""
                        parts = []
                        for i, (start, length) in enumerate(chunks):
                            if i > 0:
                                free_infinitetalk_models(base, status=say)
                            say(f"InfiniteTalk RTX VSR 第 {i + 1}/{len(chunks)} 段：帧 {start}–{start + length - 1}")
                            name = vid_name
                            local_part = ""
                            if start > INFINITETALK_BATCH_INDEX_MAX:
                                local_part = os.path.join(work_dir, f"native_{i + 1:03d}.mp4")
                                split_infinitetalk_native(native_path, local_part, start, length)
                                name = _upload(base, local_part, f"infinitetalk_{stamp}_native_{i + 1:03d}.mp4")
                            chunk_wf = chunk_workflow(i, name)
                            part = os.path.join(work_dir, f"vsr_{i + 1:03d}.mp4")
                            run_comfy_infinitetalk_job(
                                comfy_url=base, workflow=chunk_wf, output_path=part, timeout_s=timeout_s, status=say,
                            )
                            _check_frames(part, length)
                            parts.append(part)
                            if local_part and os.path.isfile(local_part):
                                os.remove(local_part)
                        free_infinitetalk_models(base, status=say)
                        say(f"InfiniteTalk 无损拼接 {len(parts)} 段超分视频，并合入场景原音频")
                        got = concat_infinitetalk_vsr(parts, [n for _, n in chunks], audio_path, output_path)
                except Exception as exc:
                    raise RuntimeError(f"InfiniteTalk 超分或拼接失败：{exc}；原生视频已保留：{native_path}") from exc
                success = True
            finally:
                if work_dir:
                    shutil.rmtree(work_dir, ignore_errors=True)
                # Keep the native video if upscaling failed or was interrupted after a long generation.
                if success or not generated:
                    try:
                        if os.path.isfile(native_path):
                            os.remove(native_path)
                    except OSError:
                        pass
        if drive_tmp and os.path.isfile(drive_tmp):
            try:
                os.remove(drive_tmp)
            except OSError:
                pass
    return got
