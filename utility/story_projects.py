"""Find and remove projects attached to a stable story identity.

One story row keeps every project. ``project_profile`` is the newest one.
Older ones stay in ``projects`` (a list of the same profile dicts).
A copied list row (its own id, story_id pointing at the story) is only
kept so projects made before this list still open.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import shutil
import uuid

PROJECTS_KEY = "projects"

# 每个项目自己的材料范围。收成一条故事之后，这些不能跟故事行上的那一份混掉。
CARRY_KEYS = (
    "scene_source",
    "scene_source_path",
    "scene_source_range",
    "pdf_page_ranges",
    "scene_pdf_mode",
)


def _canonical(row):
    rid = str((row or {}).get("id") or "").strip()
    sid = str((row or {}).get("story_id") or "").strip()
    return bool(rid) and rid == sid


def is_extra_project_row(row):
    """Copied list row that only keeps an older project. The story list does not show it.

    Only ids made by ``preserved_project_row`` (``story_...``) count. A story copied from a
    template keeps the template's ``story_id`` and its own ``s...`` id; it has its own scenes
    and must stay its own row. Folding it into the template drops those scenes.
    """
    if not isinstance(row, dict) or _canonical(row):
        return False
    if not str(row.get("id") or "").startswith("story_"):
        return False
    sid = str(row.get("story_id") or "").strip()
    return bool(sid) and bool((row.get("project_profile") or {}).get("pid"))


def row_project_profiles(row):
    """Older projects first, then the current ``project_profile``."""
    out = []
    seen = set()
    if not isinstance(row, dict):
        return out
    for item in row.get(PROJECTS_KEY) or []:
        if isinstance(item, dict) and item.get("pid") and item["pid"] not in seen:
            seen.add(item["pid"])
            out.append(item)
    current = row.get("project_profile")
    if isinstance(current, dict) and current.get("pid") and current["pid"] not in seen:
        out.append(current)
    return out


def profile_for_pid(row, pid):
    pid = str(pid or "").strip()
    if not pid:
        return None
    for item in row_project_profiles(row):
        if str(item.get("pid") or "") == pid:
            return item
    return None


def row_owns_pid(row, pid):
    """This list row is the story (or the old copied row) for ``pid``."""
    expected = str(pid or "").strip()
    if not expected or not isinstance(row, dict):
        return False
    if profile_for_pid(row, expected):
        return True
    profile = row.get("project_profile")
    if isinstance(profile, dict) and profile:
        return str(profile.get("pid") or row.get("id") or "").strip() == expected
    return str(row.get("id") or "").strip() == expected


def config_row_for_pid(row, pid):
    """List row whose ``project_profile`` is the requested project, for opening that project."""
    pid = str(pid or "").strip()
    if not pid or not isinstance(row, dict):
        return row
    current = row.get("project_profile")
    if isinstance(current, dict) and str(current.get("pid") or "") == pid:
        return row
    profile = profile_for_pid(row, pid)
    if not profile:
        return row
    copied = copy.deepcopy(row)
    copied["project_profile"] = copy.deepcopy(profile)
    for key in CARRY_KEYS:
        if key in profile:
            copied[key] = copy.deepcopy(profile[key])
    return copied


def pack_project_profile(row):
    """Profile plus this row's own material range, so another project of the story does not inherit it."""
    if not isinstance(row, dict):
        return {}
    profile = copy.deepcopy(row.get("project_profile") or {})
    if not isinstance(profile, dict) or not profile.get("pid"):
        return {}
    for key in CARRY_KEYS:
        if key in row and key not in profile:
            profile[key] = copy.deepcopy(row[key])
    from project_manager import attach_project_path

    return attach_project_path(profile)


def remember_previous_project(story):
    """Keep the current project on this story before a new one replaces it. No new list row."""
    if not isinstance(story, dict):
        return
    profile = pack_project_profile(story)
    if not profile.get("pid"):
        return
    projects = story.get(PROJECTS_KEY)
    if not isinstance(projects, list):
        projects = []
        story[PROJECTS_KEY] = projects
    if any(isinstance(item, dict) and item.get("pid") == profile["pid"] for item in projects):
        return
    projects.append(profile)


def upsert_project_profile(story, profile):
    """Write one project's profile onto the story. A different current project stays current."""
    if not isinstance(story, dict) or not isinstance(profile, dict) or not profile.get("pid"):
        return
    from project_manager import attach_project_path

    profile = attach_project_path(copy.deepcopy(profile))
    current = story.get("project_profile")
    if not isinstance(current, dict) or not current.get("pid") or current.get("pid") == profile["pid"]:
        story["project_profile"] = copy.deepcopy(profile)
        return
    projects = story.get(PROJECTS_KEY)
    if not isinstance(projects, list):
        projects = []
        story[PROJECTS_KEY] = projects
    for index, item in enumerate(projects):
        if isinstance(item, dict) and item.get("pid") == profile["pid"]:
            merged = copy.deepcopy(item)
            merged.update(copy.deepcopy(profile))
            projects[index] = merged
            return
    projects.append(copy.deepcopy(profile))


def projects_for_story(channel_path, story):
    identity = str(story.get("story_id") or story.get("id") or "")
    ordered = []
    seen = set()

    def add(profile, path, index, row):
        if not isinstance(profile, dict) or not profile.get("pid") or profile["pid"] in seen:
            return
        seen.add(profile["pid"])
        ordered.append({
            "pid": profile["pid"],
            "title": str(profile.get("video_title") or "未命名项目"),
            "path": str(path),
            "index": index,
            "row": row,
        })

    files = []
    for path in sorted((Path(channel_path) / "list_by_topic").glob("*.json")):
        with path.open(encoding="utf-8-sig") as file:
            rows = json.load(file)
        files.append((path, rows))
    for path, rows in files:
        for index, row in enumerate(rows):
            if not _canonical(row):
                continue
            if str(row.get("story_id") or row.get("id") or "") != identity:
                continue
            for profile in row.get(PROJECTS_KEY) or []:
                add(profile, path, index, row)
            add(row.get("project_profile") or {}, path, index, row)
    for path, rows in files:
        for index, row in enumerate(rows):
            if _canonical(row):
                continue
            if str(row.get("story_id") or row.get("id") or "") != identity:
                continue
            add(row.get("project_profile") or {}, path, index, row)
    return ordered


def fold_extra_project_rows(rows):
    """Pull copied project rows back onto one story row.

    A story that was split into several list rows (same story_id, new ids) becomes
    one row again. The newest copy keeps its title as the story name and stays the
    current project. The others stay on ``projects``, in pid order. Their material
    ranges stay on each profile.
    """
    if not isinstance(rows, list):
        return False
    groups = {}
    for row in rows:
        if is_extra_project_row(row):
            groups.setdefault(str(row.get("story_id") or ""), []).append(row)
    if not groups:
        return False
    remove = set()
    for story_id, extras in groups.items():
        if not story_id:
            continue
        hosts = [
            row for row in rows
            if isinstance(row, dict) and _canonical(row)
            and str(row.get("story_id") or row.get("id") or "") == story_id
        ]
        if hosts:
            host = hosts[0]
        else:
            host = max(extras, key=lambda row: str((row.get("project_profile") or {}).get("pid") or ""))
            host["id"] = story_id
            host["story_id"] = story_id
        projects = host.get(PROJECTS_KEY)
        if not isinstance(projects, list):
            projects = []
            host[PROJECTS_KEY] = projects
        have = {item.get("pid") for item in projects if isinstance(item, dict)}
        current = str((host.get("project_profile") or {}).get("pid") or "")
        for row in extras:
            if row is host:
                continue
            packed = pack_project_profile(row)
            pid = str(packed.get("pid") or "")
            if pid and pid != current and pid not in have:
                projects.append(packed)
                have.add(pid)
            remove.add(id(row))
        projects.sort(key=lambda item: str((item or {}).get("pid") or ""))
    if not remove:
        return False
    rows[:] = [row for row in rows if id(row) not in remove]
    return True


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
        if any((row.get("story_id") or row.get("id")) == story_id and (
                (row.get("project_profile") or {}).get("pid") == pid
                or any(isinstance(item, dict) and item.get("pid") == pid
                       for item in (row.get(PROJECTS_KEY) or [])))
               for row in rows):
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
                    projects = row.get(PROJECTS_KEY)
                    if isinstance(projects, list):
                        row[PROJECTS_KEY] = [
                            item for item in projects
                            if not (isinstance(item, dict) and item.get("pid") == pid)
                        ]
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
