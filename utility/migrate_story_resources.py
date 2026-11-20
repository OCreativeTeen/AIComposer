"""Audit topic-list IDs and migrate one channel's portraits with backups."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import uuid
from datetime import datetime


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(root, channel, apply=False):
    root = Path(root).resolve()
    channel_dir = (root / channel).resolve()
    if channel_dir.parent != root:
        raise ValueError("Channel must be a direct child of the program directory")
    files = sorted(root.glob("*/list_by_topic/*.json"))
    data = {file: json.loads(file.read_text(encoding="utf-8-sig")) for file in files}
    occupied = set()
    duplicate_ids = []
    changed = set()
    for file, rows in data.items():
        for row in rows:
            identity = str(row.get("id") or "").strip()
            if not identity or identity in occupied:
                duplicate_ids.append({"file": str(file), "old_id": identity})
                if file.parent.parent != channel_dir:
                    raise ValueError(f"Identity repair outside selected channel required: {file}")
                row.setdefault("source_item_id", identity)
                row["id"] = "story_" + uuid.uuid4().hex
                changed.add(file)
            occupied.add(row["id"])
            if file.parent.parent == channel_dir:
                row.setdefault("story_id", row["id"])
                profile = row.get("project_profile")
                if isinstance(profile, dict):
                    profile["story_id"] = row["story_id"]
                changed.add(file)

    projects = {}
    for file, rows in data.items():
        if file.parent.parent == channel_dir:
            for row in rows:
                profile = row.get("project_profile") or {}
                if profile.get("pid"):
                    projects[profile["pid"]] = row["story_id"]

    moves, conflicts, unmatched = [], [], []
    rewrites = {}
    for project in sorted((channel_dir / "project").iterdir()):
        if not project.is_dir():
            continue
        sources = [project / "media" / "avatar", project / "avatar"]
        if not any(source.is_dir() for source in sources):
            continue
        story_id = projects.get(project.name)
        if not story_id:
            unmatched.append(str(project))
            continue
        if story_id in (".", "..") or any(char in story_id for char in '<>:"/\\|?*'):
            raise ValueError(f"Unsafe story ID {story_id}")
        target = channel_dir / "avatar" / story_id
        for source in sources:
            if not source.is_dir():
                continue
            if source.resolve().is_relative_to(channel_dir / "project") is False:
                raise ValueError(f"Portrait source escapes channel project directory: {source}")
            for src in sorted(source.rglob("*")):
                if not src.is_file():
                    continue
                dest = target / src.relative_to(source)
                if dest.exists() and digest(src) != digest(dest):
                    dest = target / "_variants" / project.name / source.parent.name / src.relative_to(source)
                    conflicts.append(str(src))
                moves.append((src, dest))
                rewrites[str(src)] = str(dest)
                rewrites[str(src).replace("\\", "/")] = str(dest).replace("\\", "/")

    report = dict(duplicate_ids=duplicate_ids, projects=projects, files=len(moves),
                  conflicts=conflicts, unmatched=unmatched, apply=apply)
    if not apply:
        return report

    backup = channel_dir / "_story_resource_migration" / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup.mkdir(parents=True)
    # Snapshot all source portraits before changing their locations.
    for src, _ in moves:
        dest = backup / src.relative_to(channel_dir)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
    # Publish every file and verify before removing any original.
    for src, dest in moves:
        dest.parent.mkdir(parents=True, exist_ok=True)
        (channel_dir / "avatar" / projects[src.relative_to(channel_dir).parts[1]] / ".story-resource").touch()
        if not dest.exists():
            with src.open("rb") as incoming, dest.open("xb") as outgoing:
                shutil.copyfileobj(incoming, outgoing)
        if digest(src) != digest(dest):
            raise ValueError(f"Conflicting destination {dest}")
    def rewrite(value):
        if isinstance(value, dict):
            return {key: rewrite(item) for key, item in value.items()}
        if isinstance(value, list):
            return [rewrite(item) for item in value]
        return rewrites.get(value, value) if isinstance(value, str) else value

    # Rewrite exact portrait paths in active lists and project JSON documents.
    json_files = set(file for file in data if file.parent.parent == channel_dir)
    json_files.update((channel_dir / "project").glob("*/**/*.json"))
    for file in sorted(json_files):
        old = json.loads(file.read_text(encoding="utf-8-sig"))
        updated = rewrite(data.get(file, old))
        if updated == old:
            continue
        snapshot = backup / file.relative_to(channel_dir)
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(file, snapshot)
        temp = file.with_name(file.name + ".migration.tmp")
        temp.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, file)
    for src, dest in moves:
        if digest(src) != digest(dest):
            raise ValueError(f"Verification failed before removal {src}")
        src.unlink()
    report["backup"] = str(backup)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--channel", default="comic")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    print(json.dumps(run(args.root, args.channel, args.apply), ensure_ascii=False, indent=2))
