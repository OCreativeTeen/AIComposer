"""成片发布：原画质拷到发布目录后，临时成片可以删掉。日常用的是压小后的 _final。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess

SIZE_DIVISOR = 5
AUDIO_KBPS = 160
MIN_VIDEO_KBPS = 1500


def _probe(path: str) -> dict:
    done = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration,size,bit_rate",
         "-show_entries", "stream=codec_type,bit_rate", "-of", "json", path],
        capture_output=True, text=True, timeout=30,
    )
    if done.returncode != 0:
        raise RuntimeError((done.stderr or "ffprobe 读不了这支成片").strip())
    return json.loads(done.stdout or "{}")


def publish_video_kbps(size_bytes: int, duration_s: float, audio_kbps: int = AUDIO_KBPS) -> int:
    """日常成片的视频码率。目标大约是原文件的五分之一，1080p 不低于 1500 kbps。"""
    size_bytes = int(size_bytes or 0)
    duration_s = float(duration_s or 0)
    if size_bytes <= 0 or duration_s <= 0:
        return MIN_VIDEO_KBPS
    target_kbps = (size_bytes * 8 / SIZE_DIVISOR) / duration_s / 1000.0
    video = int(round(target_kbps - float(audio_kbps or 0)))
    return max(MIN_VIDEO_KBPS, video)


def _install_part(part: str, dest: str) -> None:
    try:
        os.replace(part, dest)
    except OSError as exc:
        raise RuntimeError(
            f"没法写入 {dest}。请先关掉正在打开这份成片的窗口。{exc}"
        ) from exc


def copy_final_original(src: str, dest: str) -> str:
    """把临时原画质成片拷到发布目录。"""
    if not src or not os.path.isfile(src):
        raise RuntimeError("临时成片不在，没法拷到发布目录")
    folder = os.path.dirname(dest)
    if folder:
        os.makedirs(folder, exist_ok=True)
    part = dest + ".part.mp4"
    shutil.copy2(src, part)
    _install_part(part, dest)
    return dest


def _encoder_args(nvenc: bool, video_kbps: int) -> list:
    rate = f"{int(video_kbps)}k"
    maxrate = f"{int(round(video_kbps * 1.15))}k"
    bufsize = f"{int(round(video_kbps * 2))}k"
    if nvenc:
        return [
            "-c:v", "h264_nvenc", "-preset", "fast", "-rc", "vbr",
            "-b:v", rate, "-maxrate", maxrate, "-bufsize", bufsize,
        ]
    return [
        "-c:v", "libx264", "-preset", "medium",
        "-b:v", rate, "-maxrate", maxrate, "-bufsize", bufsize,
    ]


def encode_small_final(src: str, dest: str, nvenc: bool = False) -> str:
    """从原画质成片压出日常用的小文件。分辨率和时长保持不变。"""
    if not src or not os.path.isfile(src):
        raise RuntimeError("原画质成片不在，没法压出日常成片")
    info = _probe(src)
    fmt = info.get("format") or {}
    duration = float(fmt.get("duration") or 0)
    size = int(fmt.get("size") or os.path.getsize(src))
    video_kbps = publish_video_kbps(size, duration)
    folder = os.path.dirname(dest)
    if folder:
        os.makedirs(folder, exist_ok=True)
    part = dest + ".part.mp4"
    cmd = [
        "ffmpeg", "-y", "-v", "error", "-i", src,
        *_encoder_args(nvenc, video_kbps),
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", f"{AUDIO_KBPS}k",
        "-movflags", "+faststart",
        part,
    ]
    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode != 0 or not os.path.isfile(part) or os.path.getsize(part) < 4096:
        tail = (done.stderr or done.stdout or "压缩失败").strip().splitlines()
        raise RuntimeError("日常成片没有压出来\n" + "\n".join(tail[-8:]))
    _install_part(part, dest)
    return dest


def publish_original_and_small(src: str, pid: str, nvenc: bool = False) -> tuple:
    """先拷出 _final_original，再从这份原画质压出日常用的 _final。两份都写好后删掉临时成片。"""
    import config

    original = copy_final_original(src, config.publish_final_original_path(pid))
    small = encode_small_final(original, config.publish_final_video_path(pid), nvenc=nvenc)
    if src and os.path.isfile(src) and os.path.normcase(os.path.abspath(src)) != os.path.normcase(os.path.abspath(original)):
        try:
            os.remove(src)
        except OSError as exc:
            print(f"⚠️ 临时成片没有删掉：{exc}")
    return original, small
