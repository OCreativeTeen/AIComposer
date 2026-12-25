"""背景处理：找出背景来源图，并写给 Grok / Gemini 的固定说明。"""
from __future__ import annotations

import os

BACKGROUND_NONE = "none"
BACKGROUND_CLIP_LAST = "clip_last"
BACKGROUND_ZERO_FIRST = "zero_first"
BACKGROUND_ZERO_LAST = "zero_last"
BACKGROUND_MODES = (
    BACKGROUND_NONE,
    BACKGROUND_CLIP_LAST,
    BACKGROUND_ZERO_FIRST,
    BACKGROUND_ZERO_LAST,
)
BACKGROUND_BACKENDS = ("grok", "gemini")


def normalize_background_mode(value) -> str:
    key = str(value or "").strip().lower()
    return key if key in BACKGROUND_MODES else BACKGROUND_NONE


def _existing_file(scene, field: str) -> str:
    if not isinstance(scene, dict):
        return ""
    path = str(scene.get(field) or "").strip()
    return os.path.abspath(path) if path and os.path.isfile(path) else ""


def background_source_path(scene, mode: str, *, extract_frame=None, cache: dict | None = None) -> str:
    """背景来源图。clip_last 用这一场的结束图；zero 首帧 / 尾帧从这一场的 zero 视频取。"""
    mode = normalize_background_mode(mode)
    if mode == BACKGROUND_NONE:
        raise ValueError("没有选背景处理")
    if mode == BACKGROUND_CLIP_LAST:
        path = _existing_file(scene, "clip_image_last")
        if not path:
            raise ValueError("没有 Clip Last")
        return path
    video = _existing_file(scene, "zero")
    if not video:
        raise ValueError("没有 Zero 视频")
    if not callable(extract_frame):
        raise ValueError("不能从 Zero 视频取帧")
    first = mode == BACKGROUND_ZERO_FIRST
    key = (video, first)
    store = cache if isinstance(cache, dict) else {}
    cached = store.get(key)
    if cached and os.path.isfile(cached):
        return cached
    frame = extract_frame(video, first)
    if not frame or not os.path.isfile(frame):
        raise ValueError("Zero 视频取不出这一帧")
    store[key] = os.path.abspath(frame)
    return store[key]


def clip_image_path(scene) -> str:
    path = _existing_file(scene, "clip_image")
    if not path:
        raise ValueError("没有 Clip 图")
    return path


def background_edit_prompt(aspect: str = "") -> str:
    """固定说明。用户不用再写提示词。"""
    body = (
        "Picture 1 is the current scene image. Picture 2 is the background reference.\n"
        "Keep every person, object, pose, clothing, and the framing from Picture 1.\n"
        "Replace only the background of Picture 1 with the background of Picture 2.\n"
        "If Picture 2 contains a person, do not copy that person. Use only the background.\n"
        "Do not redraw, warp, stretch, or rearrange flags, stripes, stars, signs, or printed text.\n"
        "Keep the original pattern of any flag exactly as it appears in Picture 2.\n"
        "Do not change the art style. Do not add captions or new text."
    )
    aspect = str(aspect or "").strip()
    return (aspect + "\n\n" + body) if aspect else body


def background_edit_images(scene, mode: str, *, extract_frame=None, cache: dict | None = None) -> list[str]:
    return [
        clip_image_path(scene),
        background_source_path(scene, mode, extract_frame=extract_frame, cache=cache),
    ]
