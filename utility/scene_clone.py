"""t459u: 场景分合「克隆本场」：深拷贝这一场，插在它后面；媒体文件另存新文件，两场互不影响。"""
from __future__ import annotations

import copy
import os


# t464u: 「场扩展（t464u 时叫场加工） → 另加一场，承接上一场 / 下一场」插进来的承接场：起始图 = 起点那场的结束图，
# 结束图 = 终点那场的起始图。生视频时首帧 = clip_image，尾帧 = clip_image_last。
BRIDGE_KEY = "transition_bridge"  # "prev"（承接上一场，插在前面）/ "next"（承接下一场，插在后面）
# 承接场是新内容：不带当前这场的视频 / 音频 / 时间轴，生成时再做。
BRIDGE_SKIP_MEDIA_KEYS = ("clip", "clip_audio", "narration", "narration_audio", "zero", "zero_audio")
BRIDGE_DROP_KEYS = ("speaking", "voiceover", "speaking_timing", "video_prompt_log", "video_speech_speed",
                    "video_segment_of", "video_action_clip")


def is_bridge_scene(scene) -> bool:
    """t464u: 这一场是承接场（从起点那场的结束图走到终点那场的起始图）。"""
    return isinstance(scene, dict) and str(scene.get(BRIDGE_KEY) or "") in ("prev", "next")


def bridge_media_source(current: dict) -> dict:
    """t464u: 给 copy_inserted_scene_media 的「当前这场」：去掉视频 / 音频槽位，承接场不拷这些（图片照常另存新文件）。"""
    return {k: v for k, v in (current or {}).items() if k not in BRIDGE_SKIP_MEDIA_KEYS}


def _scene_ids(scenes) -> set:
    ids = set()
    for s in scenes or []:
        if isinstance(s, dict):
            try:
                ids.add(int(s.get("id") or 0))
            except (TypeError, ValueError):
                pass
    return ids


def fresh_scene_id(scenes, first=None) -> int:
    """从 ``first``（通常是本故事最大 id + 1）起找一个整集里没人用的 id。"""
    used = _scene_ids(scenes)
    try:
        nid = int(first) if first is not None else (max(used or {0}) + 1)
    except (TypeError, ValueError):
        nid = max(used or {0}) + 1
    nid = max(1, nid)
    while nid in used:
        nid += 1
    return nid


def is_scene_media_file(scene: dict, key: str, path) -> bool:
    """项目的媒体命名：<槽位>_<场景id>_<时间戳>.<扩展名>（project_manager.allocate_scene_media_path）。"""
    if not (isinstance(path, str) and path and os.path.isfile(path)):
        return False
    return os.path.basename(path).startswith(f"{key}_{scene.get('id')}_")


def copy_other_scene_media(source: dict, dup: dict, refresh=None) -> list:
    """常用槽位之外（如 clip_left / clip_right）还指着源场景自己的媒体文件的字段，也另存一份给 ``dup``。
    返回另存了哪些字段。"""
    if refresh is None:
        from project_manager import refresh_scene_media as refresh
    done = []
    for key, path in list(source.items()):
        if dup.get(key) != path or not is_scene_media_file(source, key, path):
            continue
        refresh(dup, key, os.path.splitext(path)[1] or ".mp4", path, True)
        done.append(key)
    return done


def clone_scene_at(scenes: list, index: int, *, first_id=None, copy_media=None, retarget=None):
    """把 ``scenes[index]`` 深拷贝一份（所有字段），给新 id，插在它后面。返回新场景；不能克隆返回 None。

    - ``copy_media(dup, source)``：给新场景另存媒体文件（不和原场景共用文件）；出错就不插入，并删掉已另存的新文件。
    - ``retarget(dup, source)``：人物版本号往后加（同「复制一场」）。
    """
    if not isinstance(scenes, list) or not (0 <= int(index) < len(scenes)):
        return None
    source = scenes[index]
    if not isinstance(source, dict):
        return None
    dup = copy.deepcopy(source)
    dup["id"] = fresh_scene_id(scenes, first_id)
    try:
        if callable(retarget):
            retarget(dup, source)
        if callable(copy_media):
            copy_media(dup, source)
    except Exception:
        for key, path in dup.items():  # 新另存的文件删掉，原场景的文件不碰
            if (isinstance(path, str) and path != source.get(key) and path not in source.values()
                    and is_scene_media_file(dup, key, path)):
                try:
                    os.remove(path)
                except OSError:
                    pass
        raise
    scenes.insert(index + 1, dup)
    return dup
