"""Channel-scoped story identities and shared portrait resources."""
from __future__ import annotations

import json
import os
import re
import sys
import uuid


def safe_id(value):
    value = str(value or "").strip()
    if not value or value in (".", "..") or re.search(r'[<>:"/\\|?*]', value):
        raise ValueError(f"Invalid story resource ID {value!r}")
    return value


def channel_root(channel=""):
    if channel and (os.path.isabs(channel) or os.path.isdir(channel)):
        return os.path.abspath(channel)
    if not channel:
        channel = getattr(sys.modules.get("config"), "_RESOURCE_CHANNEL", "")
    if not channel:
        pm = sys.modules.get("project_manager")
        channel = (getattr(pm, "PROJECT_CONFIG", None) or {}).get("channel", "")
    if channel:
        import config
        return config.get_channel_path(channel)
    return ""


def library_root(channel=""):
    root = channel_root(channel)
    if root:
        return os.path.join(root, "avatar")
    import config
    return config.AVATAR_PATH


def story_folder(channel, story_id):
    folder = os.path.join(library_root(channel), safe_id(story_id))
    return folder


def bind_story(row, channel=""):
    """Persist a story identity independently of the currently attached project."""
    profile = row.get("project_profile")
    identity = row.get("story_id") or (profile or {}).get("story_id") or row.get("id")
    if not identity:
        identity = "story_" + uuid.uuid4().hex
        row["id"] = identity
    row["story_id"] = safe_id(identity)
    if isinstance(profile, dict):
        profile["story_id"] = row["story_id"]
    return row["story_id"]


def project_folder(pid, channel=""):
    pm = sys.modules.get("project_manager")
    pc = getattr(pm, "PROJECT_CONFIG", None) or {}
    if pc.get("pid") == pid and pc.get("story_id"):
        return story_folder(channel or pc.get("channel"), pc["story_id"])
    if not channel:
        import config
        channel = config.project_channel_of(pid)
    root = channel_root(channel)
    lists = os.path.join(root, "list_by_topic")
    if os.path.isdir(lists):
        for filename in sorted(os.listdir(lists)):
            if not filename.endswith(".json"):
                continue
            with open(os.path.join(lists, filename), encoding="utf-8-sig") as file:
                rows = json.load(file)
            for row in rows:
                from utility.story_projects import profile_for_pid

                if profile_for_pid(row, pid):
                    return story_folder(root, row.get("story_id") or row.get("id"))
    return story_folder(root, pid)


def ensure_unique_ids(program_root, target_path, rows):
    """Enforce global IDs for active list_by_topic story rows under the identity lock."""
    occupied = set()
    import glob

    for path in glob.glob(os.path.join(program_root, "*", "list_by_topic", "*.json")):
        if os.path.normcase(os.path.realpath(path)) == os.path.normcase(os.path.realpath(target_path)):
            continue
        with open(path, encoding="utf-8-sig") as file:
            for row in json.load(file):
                if isinstance(row, dict) and row.get("id"):
                    occupied.add(str(row["id"]).casefold())
    for row in rows:
        if not isinstance(row, dict):
            continue
        identity = str(row.get("id") or "").strip()
        if not identity or identity.casefold() in occupied:
            if identity:
                row.setdefault("source_item_id", identity)
            identity = "story_" + uuid.uuid4().hex
            while identity.casefold() in occupied:
                identity = "story_" + uuid.uuid4().hex
            row["id"] = identity
        occupied.add(identity.casefold())
        bind_story(row)
