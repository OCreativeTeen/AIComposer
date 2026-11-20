"""Find and remove projects attached to a stable story identity."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import shutil
import uuid


def projects_for_story(channel_path, story):
    identity = str(story.get("story_id") or story.get("id") or "")
    found = {}
    for path in sorted((Path(channel_path) / "list_by_topic").glob("*.json")):
        with path.open(encoding="utf-8-sig") as file:
            rows = json.load(file)
        for index, row in enumerate(rows):
            profile = row.get("project_profile") or {}
            if str(row.get("story_id") or row.get("id") or "") != identity or not profile.get("pid"):
                continue
            pid = profile["pid"]
            found[pid] = {"pid": pid, "title": str(profile.get("video_title") or row.get("title") or "未命名项目"),
                          "path": str(path), "index": index, "row": row}
    return list(found.values())


def preserved_project_row(story):
    """Retain an older project as an independent list entry before replacing the active binding."""
    row = copy.deepcopy(story)
    row["story_id"] = story.get("story_id") or story["id"]
    row["id"] = "story_" + uuid.uuid4().hex
    return row


def delete_story_project(channel_path, story_id, pid):
    """Remove the project binding and move its files into the channel's project trash."""
    import config

    channel = Path(channel_path).resolve()
    project = (channel / "project" / pid).resolve()
    if project.parent != channel / "project" or not pid:
        raise ValueError("Invalid project directory")
    trash = channel / "_deleted_projects" / (pid + "_" + uuid.uuid4().hex)
    matches = []
    for path in (channel / "list_by_topic").glob("*.json"):
        with path.open(encoding="utf-8-sig") as file:
            rows = json.load(file)
        if any((row.get("project_profile") or {}).get("pid") == pid
               and (row.get("story_id") or row.get("id")) == story_id for row in rows):
            matches.append(path)
    if not matches:
        raise ValueError("找不到对应故事的项目")
    moved = False
    if project.exists():
        trash.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(project), str(trash))
        moved = True
    completed = []
    try:
        for path in matches:
            before = []
            def clear(rows):
                before.extend(copy.deepcopy(rows))
                for row in rows:
                    if (row.get("project_profile") or {}).get("pid") == pid:
                        for key in ("project_profile", "project_id", "project_pid", "pid"):
                            row.pop(key, None)
            config.edit_channel_list_json(str(path), clear)
            completed.append((path, before))
    except Exception:
        for path, rows in reversed(completed):
            config.edit_channel_list_json(str(path), lambda current, saved=rows: current.__setitem__(slice(None), saved))
        if moved:
            shutil.move(str(trash), str(project))
        raise
    return str(trash) if moved else ""
