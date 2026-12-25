"""分段视频的结尾如果突然跳到尾帧，改成慢慢落到这张尾帧。"""

from __future__ import annotations

import os
import subprocess
import tempfile

EASE_SECONDS = 1.8
SCAN_SECONDS = 5.0
SCAN_STEP = 0.25
SNAP_DIFF = 28.0


def _run(cmd) -> None:
    subprocess.run(cmd, check=True, capture_output=True)


def _duration(path: str) -> float:
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, text=True, timeout=20,
    )
    return float((probe.stdout or "0").strip() or 0)


def _frame(video: str, when: float, out: str) -> str:
    tries = [max(0.0, when), max(0.0, when - 0.12), max(0.0, when - 0.30)]
    last_err = ""
    for stamp in tries:
        done = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-ss", f"{stamp:.3f}", "-i", video,
             "-frames:v", "1", "-update", "1", out],
            capture_output=True, text=True,
        )
        if done.returncode == 0 and os.path.isfile(out) and os.path.getsize(out) > 0:
            return out
        last_err = (done.stderr or "").strip()
    raise RuntimeError(last_err or ("没有取出这一帧：" + out))


def _diff(path_a: str, path_b: str) -> float:
    from PIL import Image
    import numpy as np

    a = np.asarray(Image.open(path_a).convert("RGB").resize((160, 90)), dtype=np.float32)
    b = np.asarray(Image.open(path_b).convert("RGB").resize((160, 90)), dtype=np.float32)
    return float(np.mean(np.abs(a - b)))


def _still_png(still: str, out: str, size) -> str:
    from PIL import Image

    Image.open(still).convert("RGB").resize(size).save(out)
    return out


HOLD_SECONDS = 0.5


def hold_hop_end(video: str) -> str:
    """这一段结尾把最后一帧停住 0.5 秒。下一段从同一张尾帧接着走。"""
    if not video or not os.path.isfile(video):
        return video
    out = os.path.splitext(video)[0] + "_hold.mp4"
    try:
        _run([
            "ffmpeg", "-y", "-v", "error", "-i", video,
            "-vf", f"tpad=stop_mode=clone:stop_duration={HOLD_SECONDS:.2f}",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", out,
        ])
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ 这一段尾帧没能停住 0.5 秒：{exc}")
        return video
    if os.path.isfile(out) and os.path.getsize(out) > 4096:
        print("🎬 这一段尾帧停住 0.5 秒")
        return out
    return video


def ease_hop_end(video: str, still: str) -> str:
    """结尾从近景突然跳到尾帧时，用最后 1.8 秒慢慢落到尾帧。没有这种跳就原样返回。"""
    if not video or not os.path.isfile(video) or not still or not os.path.isfile(still):
        return video
    try:
        dur = _duration(video)
    except Exception:  # noqa: BLE001
        return video
    if dur < EASE_SECONDS + 0.8:
        return video
    folder = tempfile.mkdtemp(prefix="hop_arrive_")
    try:
        from PIL import Image

        still_png = os.path.join(folder, "still.png")
        probe = _frame(video, max(0.0, dur - 0.20), os.path.join(folder, "probe.png"))
        size = Image.open(probe).size
        _still_png(still, still_png, size)
        scan_from = max(0.0, dur - SCAN_SECONDS)
        stamps = []
        t = scan_from
        while t < dur - 0.05:
            stamps.append(t)
            t += SCAN_STEP
        stamps.append(max(0.0, dur - 0.04))
        frames = []
        for i, stamp in enumerate(stamps):
            frames.append(_frame(video, stamp, os.path.join(folder, f"s{i:02d}.png")))
        best_i = 0
        best_jump = 0.0
        for i in range(1, len(frames)):
            jump = _diff(frames[i - 1], frames[i])
            if jump > best_jump:
                best_jump = jump
                best_i = i
        if best_jump < SNAP_DIFF:
            return video
        before = frames[best_i - 1]
        after = frames[best_i]
        if _diff(after, still_png) + 12 >= _diff(before, still_png):
            return video
        start_at = min(stamps[best_i - 1], dur - EASE_SECONDS)
        start = _frame(video, start_at, os.path.join(folder, "start.png"))
        frames_dir = os.path.join(folder, "ease")
        os.makedirs(frames_dir, exist_ok=True)
        start_im = Image.open(start).convert("RGB")
        still_im = Image.open(still_png).convert("RGB")
        fps = 24
        ease_seconds = max(EASE_SECONDS, dur - start_at)
        count = max(2, int(round(ease_seconds * fps)))
        for i in range(count):
            alpha = i / (count - 1)
            Image.blend(start_im, still_im, alpha).save(os.path.join(frames_dir, f"f{i:04d}.png"))
        ease = os.path.join(folder, "ease.mp4")
        _run([
            "ffmpeg", "-y", "-v", "error", "-framerate", str(fps),
            "-i", os.path.join(frames_dir, "f%04d.png"),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", ease,
        ])
        head = os.path.join(folder, "head.mp4")
        _run([
            "ffmpeg", "-y", "-v", "error", "-i", video, "-t", f"{start_at:.3f}",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", head,
        ])
        listing = os.path.join(folder, "list.txt")
        with open(listing, "w", encoding="utf-8") as fh:
            fh.write("file '" + head.replace("\\", "/") + "'\n")
            fh.write("file '" + ease.replace("\\", "/") + "'\n")
        out = os.path.splitext(video)[0] + "_arrive.mp4"
        _run([
            "ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", listing,
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", out,
        ])
        if os.path.isfile(out) and os.path.getsize(out) > 4096:
            print("🎬 这一段结尾原先跳到尾帧，已改成慢慢落到尾帧")
            return out
        return video
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ 这一段结尾没能慢慢落到尾帧：{exc}")
        return video
    finally:
        import shutil

        shutil.rmtree(folder, ignore_errors=True)
