"""场图有没有做过分辨率提升和修复。

记在每一场的 ``image_hd`` 里：格子名 → 当时那张图的路径。路径还对得上，才算这张图已经修好。
换了一张图、路径变了，标记就自动失效。

这些来源直接算已经修好，不再做一遍：从故事窗或 PDF 建项目带进来的图、拖进来的图、粘贴进来的图、图片变换写回的图。
导入视频不增强：首帧不替换 clip，尾帧原样放进结束图。生成深视频、发给 workflow 之前，用到哪一张还没标记的图，才修那一张。
"""
from __future__ import annotations

import os

IMAGE_HD_KEY = "image_hd"
HD_SLOTS = ("clip_image", "clip_image_last", "zero_image", "zero_image_last")


def _abs(path) -> str:
    text = str(path or "").strip()
    if not text:
        return ""
    try:
        return os.path.normcase(os.path.abspath(text))
    except (OSError, ValueError):
        return os.path.normcase(text)


def _record(scene) -> dict:
    if not isinstance(scene, dict):
        return {}
    raw = scene.get(IMAGE_HD_KEY)
    return raw if isinstance(raw, dict) else {}


def image_is_hd(scene, slot: str) -> bool:
    """这一格现在的文件是不是已经记过「分辨率已修复」。"""
    slot = str(slot or "")
    if slot not in HD_SLOTS or not isinstance(scene, dict):
        return False
    current = _abs(scene.get(slot))
    saved = _abs(_record(scene).get(slot))
    return bool(current and saved and current == saved and os.path.isfile(str(scene.get(slot))))


def mark_image_hd(scene, slot: str, path: str = "") -> None:
    """把这一格现在的文件记成已经做过分辨率修复。"""
    slot = str(slot or "")
    if slot not in HD_SLOTS or not isinstance(scene, dict):
        return
    target = path or scene.get(slot) or ""
    if not target or not os.path.isfile(str(target)):
        return
    book = scene.get(IMAGE_HD_KEY)
    if not isinstance(book, dict):
        book = {}
        scene[IMAGE_HD_KEY] = book
    book[slot] = os.path.abspath(str(target))


def mark_slots_hd(scene, slots) -> None:
    for slot in slots or ():
        mark_image_hd(scene, slot)


def move_hd_marks_with_paths(scene, old_paths: dict, new_paths: dict) -> None:
    """格子里的文件换了位置以后，修好的标记跟着文件走。被清掉的格子不再记。"""
    if not isinstance(scene, dict):
        return
    book = scene.get(IMAGE_HD_KEY)
    if not isinstance(book, dict):
        return

    def _key(path) -> str:
        text = str(path or "").strip()
        if not text:
            return ""
        try:
            return os.path.normcase(os.path.abspath(text))
        except (OSError, ValueError):
            return os.path.normcase(text)

    mark_for = {}
    for slot, path in (old_paths or {}).items():
        mark = book.get(slot)
        if mark and path and _key(mark) == _key(path):
            mark_for[_key(path)] = mark
    for slot in list(old_paths or {}):
        book.pop(slot, None)
    for slot, path in (new_paths or {}).items():
        mark = mark_for.get(_key(path))
        if mark:
            book[slot] = mark


def swap_hd_marks(scene, slot_a: str, slot_b: str) -> None:
    """两格对调之后，修好的标记跟着文件走。非记录格子先替它保管，换回来仍然算修好。"""
    if not isinstance(scene, dict) or slot_a == slot_b:
        return
    book = scene.get(IMAGE_HD_KEY)
    if not isinstance(book, dict):
        return
    a_mark = book.pop(slot_a, None)
    b_mark = book.pop(slot_b, None)
    if a_mark:
        book[slot_b] = a_mark
    if b_mark:
        book[slot_a] = b_mark


def carry_hd_copy(source, source_slot: str, dest, dest_slot: str) -> None:
    """源格子的图已经修好，而且已经拷进目标格子：目标格子也记成修好。"""
    if image_is_hd(source, source_slot):
        mark_image_hd(dest, dest_slot)


def restore_mode(project_config=None) -> str:
    """视频抽帧一定要修。项目里选了不增强，或没记过，都用默认（2026-12-08: SeedVR2）。"""
    from utility.video_segments import LAST_FRAME_ENHANCE_DEFAULT, normalize_last_frame_enhance

    if project_config is None:
        try:
            import project_manager

            project_config = project_manager.PROJECT_CONFIG
        except Exception:  # noqa: BLE001
            project_config = None
    pc = project_config if isinstance(project_config, dict) else {}
    vp = pc.get("video_prompt") if isinstance(pc.get("video_prompt"), dict) else {}
    mode = normalize_last_frame_enhance(vp.get("last_frame_enhance"))
    return LAST_FRAME_ENHANCE_DEFAULT if mode == "none" else mode


def prepare_video_frame(frame_path: str, *, enhancer=None, mode=None, style: str = "") -> tuple:
    """视频抽出的一帧：先做分辨率增强和修复。返回 (路径, 是否增强了, 说明)。

    没增强成就还是原来那一帧。调用方可以先放进去，但不要把它记成已修复。
    """
    path = str(frame_path or "")
    if not path or not os.path.isfile(path):
        return path, False, "没有这一帧"
    if enhancer is None:
        enhancer = _default_enhancer(mode=mode, style=style)
    try:
        out, enhanced, note = enhancer(path)
    except Exception as exc:  # noqa: BLE001
        return path, False, str(exc)
    if enhanced and out and os.path.isfile(str(out)):
        return str(out), True, str(note or "")
    return path, False, str(note or "没有增强")


def _default_enhancer(*, mode=None, style: str = ""):
    from utility import video_segments as vs

    chosen = mode or restore_mode()
    label = vs.last_frame_enhance_label(chosen)

    def _status(msg) -> None:
        print(f"🎞️ 分辨率修复（{label}）：{msg}")

    def enhancer(path):
        return vs.enhance_segment_last_frame(path, mode=chosen, style=style, status=_status)

    return enhancer


def ensure_slot_hd(scene, slot: str, *, writer=None, enhancer=None) -> str:
    """生场视频之前：这一格还没记成已修复，就先修，写回这一格，再打标记。

    已经修好、或这一格是冻住的封面原图：不改文件。修失败：留着原图，标记仍是没有。
    返回这一格现在该用的路径。
    """
    slot = str(slot or "")
    if slot not in HD_SLOTS or not isinstance(scene, dict):
        return ""
    current = str(scene.get(slot) or "")
    if not current or not os.path.isfile(current):
        return ""
    from utility.comfy_image_health import seedvr2_ready

    if not seedvr2_ready():
        print(f"分辨率修复：启动自检时 SeedVR2 不可用，{slot} 不修复")
        return current
    if image_is_hd(scene, slot):
        return current
    from utility.scene_image_slots import (
        ZERO_LAST_CHAIN_CLIP,
        ZERO_LAST_CHAIN_KEY,
        is_frozen_zero_last_write,
    )

    # 封面原图冻住，不修、不换。从上一场视频尾帧接过来的那张不是封面，用到时要修。
    chained_tail = scene.get(ZERO_LAST_CHAIN_KEY) == ZERO_LAST_CHAIN_CLIP
    if is_frozen_zero_last_write(scene, slot) and not chained_tail:
        return current
    out, enhanced, note = prepare_video_frame(current, enhancer=enhancer)
    if not enhanced:
        print(f"⚠️ {slot} 还没做分辨率修复（{note}），生场视频先用现在这张")
        return current
    if writer is None:
        writer = _write_slot
    try:
        written = writer(scene, slot, out)
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ {slot} 修复好了但没写回（{exc}），先用原来的图")
        return current
    new = str(written or scene.get(slot) or "")
    if new and os.path.isfile(new):
        mark_image_hd(scene, slot, new)
        print(f"✨ {slot} 已做分辨率修复")
        return new
    return current


def _write_slot(scene, slot: str, path: str) -> str:
    from utility.scene_image_slots import (
        ZERO_LAST_CHAIN_CLIP,
        ZERO_LAST_CHAIN_KEY,
        is_frozen_zero_last_write,
        write_chained_next_zero_image_last,
    )

    if is_frozen_zero_last_write(scene, slot) and scene.get(ZERO_LAST_CHAIN_KEY) == ZERO_LAST_CHAIN_CLIP:
        return write_chained_next_zero_image_last(scene, path) or ""
    from project_manager import refresh_scene_media

    ext = os.path.splitext(path)[1].lower() or ".webp"
    if ext not in (".webp", ".png", ".jpg", ".jpeg"):
        ext = ".webp"
    _old, new = refresh_scene_media(scene, slot, ext, path, True)
    return str(new or scene.get(slot) or "")
