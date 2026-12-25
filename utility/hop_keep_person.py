"""首帧和尾帧都看得到脸时，可以量这一段有没有把脸拍出画面。量完也不重新生成。"""

from __future__ import annotations

import os
import subprocess
import tempfile

LOST_SECONDS = 2.0
STEP = 0.5


def _duration(path: str) -> float:
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, text=True, timeout=20,
    )
    return float((probe.stdout or "0").strip() or 0)


def _read_bgr(path: str):
    import cv2
    from PIL import Image
    import numpy as np

    img = cv2.imread(path)
    if img is not None:
        return img
    try:
        rgb = np.asarray(Image.open(path).convert("RGB"))
    except Exception:  # noqa: BLE001
        return None
    return rgb[:, :, ::-1].copy()


def _faces(path: str):
    """返回脸框。读不出图时返回 None。坦克和衣服上的误检用更严的邻居数去掉。"""
    import cv2

    img = _read_bgr(path)
    if img is None:
        return None
    gray = cv2.equalizeHist(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
    cascade = cv2.CascadeClassifier(
        os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_alt2.xml"))
    if cascade.empty():
        return None
    found = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=6, minSize=(36, 36))
    height, width = img.shape[:2]
    return width, height, [tuple(int(v) for v in box) for box in found]


def _face_anchor(path: str):
    """静帧里最大的那张脸：中心高度比例、脸高比例。没有脸就返回 None。"""
    got = _faces(path)
    if not got:
        return None
    _width, height, boxes = got
    if not boxes or height <= 0:
        return None
    _x, y, _w, h = max(boxes, key=lambda box: box[2] * box[3])
    return (y + h / 2.0) / height, h / float(height)


def _has_person_face(path: str) -> int:
    """1 看得见脸，0 看不见，-1 这一帧没法看。推近以后脸会变大、往下移，所以不按静帧里的位置卡。"""
    got = _faces(path)
    if not got:
        return -1
    _width, height, boxes = got
    if height <= 0:
        return -1
    return 1 if boxes else 0


def _frame(video: str, when: float, out: str) -> bool:
    done = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-ss", f"{max(0.0, when):.3f}", "-i", video,
         "-frames:v", "1", "-update", "1", out],
        capture_output=True, text=True,
    )
    return done.returncode == 0 and os.path.isfile(out) and os.path.getsize(out) > 0


def face_missing_span(video: str, first: str, last: str) -> float:
    """两边静帧都看得到脸时，返回视频中间连续看不见脸的最长秒数。没法判断就返回 0。"""
    if not video or not os.path.isfile(video):
        return 0.0
    if not first or not os.path.isfile(first) or not last or not os.path.isfile(last):
        return 0.0
    try:
        first_face = _face_anchor(first)
        last_face = _face_anchor(last)
        if not first_face or not last_face:
            return 0.0
        dur = _duration(video)
    except Exception:  # noqa: BLE001
        return 0.0
    if dur < LOST_SECONDS + 1.0:
        return 0.0
    folder = tempfile.mkdtemp(prefix="hop_face_")
    longest = 0.0
    run = 0.0
    try:
        stamp = 0.4
        index = 0
        while stamp <= dur - 0.4:
            path = os.path.join(folder, f"f{index:03d}.png")
            index += 1
            if not _frame(video, stamp, path):
                stamp += STEP
                continue
            count = _has_person_face(path)
            if count < 0:
                stamp += STEP
                continue
            if count == 0:
                run += STEP
                if run > longest:
                    longest = run
            else:
                run = 0.0
            stamp += STEP
        return longest
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ 这一段有没有把脸拍出画面，没能检查：{exc}")
        return 0.0
    finally:
        import shutil

        shutil.rmtree(folder, ignore_errors=True)


def redo_if_person_lost(path: str, images, again) -> str:
    """生成出来的这一条直接留下。脸看不见也不重做。"""
    return str(path or "")
