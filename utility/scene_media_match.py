"""新建项目时，用故事里的音频/视频对上场景时间。"""
from __future__ import annotations

import os

from utility.file_util import _media_kind_for_path
from utility.media_probe import _media_duration_seconds

MATCH_TOLERANCE = 0.5


def media_kind(path: str) -> str:
    return _media_kind_for_path(path)


def probe_duration(path: str) -> float:
    return float(_media_duration_seconds(path) or 0.0)


def story_media_files(row: dict | None) -> list[dict]:
    """故事上现有的音频和视频。同一路径只留一份。"""
    if not isinstance(row, dict):
        return []
    paths = []
    media = str(row.get("media") or "").strip()
    if media:
        paths.append(media)
    source_path = str(row.get("scene_source_path") or "").strip()
    if source_path:
        paths.append(source_path)
    try:
        from utility.program_media import list_existing_program_media

        paths.extend(list_existing_program_media(row, "audio_overview"))
        paths.extend(list_existing_program_media(row, "video_overview"))
    except Exception:
        pass
    out = []
    seen = set()
    for path in paths:
        if not path or not os.path.isfile(path):
            continue
        kind = media_kind(path)
        if not kind:
            continue
        key = os.path.normcase(os.path.abspath(path))
        if key in seen:
            continue
        seen.add(key)
        duration = probe_duration(path)
        out.append({
            "path": os.path.abspath(path),
            "kind": kind,
            "name": os.path.basename(path),
            "duration": duration,
        })
    return out


def scene_time(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def scenes_have_complete_times(scenes) -> bool:
    rows = [s for s in (scenes or []) if isinstance(s, dict)]
    if not rows:
        return False
    for scene in rows:
        start = scene_time(scene.get("start"))
        end = scene_time(scene.get("end"))
        if start is None or end is None or end <= start:
            return False
    return True


def last_scene_end(scenes):
    rows = [s for s in (scenes or []) if isinstance(s, dict)]
    if not rows:
        return None
    return scene_time(rows[-1].get("end"))


def matching_media(files: list[dict], end_time) -> list[dict]:
    if end_time is None:
        return []
    hits = []
    for item in files or []:
        duration = float(item.get("duration") or 0.0)
        if duration > 0.05 and abs(duration - float(end_time)) <= MATCH_TOLERANCE:
            hits.append(item)
    return hits


def choose_media_for_scenes(scenes, files: list[dict]) -> dict | None:
    """时间齐全且最后一场的结束只对上一个文件时，返回那个文件。否则返回 None，交给用户选。"""
    if not files or not scenes_have_complete_times(scenes):
        return None
    hits = matching_media(files, last_scene_end(scenes))
    if len(hits) == 1:
        return hits[0]
    return None


def equal_split_scenes(scenes, duration: float) -> bool:
    rows = [s for s in (scenes or []) if isinstance(s, dict)]
    if not rows or duration <= 0.05:
        return False
    count = len(rows)
    last_end = round(float(duration), 2)
    for index, scene in enumerate(rows):
        start = round(index * float(duration) / count, 2)
        end = last_end if index == count - 1 else round((index + 1) * float(duration) / count, 2)
        if end <= start:
            end = round(min(float(duration), start + 0.01), 2)
        scene["start"] = start
        scene["end"] = end
    return True
