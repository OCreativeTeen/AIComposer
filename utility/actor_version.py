"""人物肖像的版本号。不写进 actor 文字，界面上仍然只显示到名字。

故事窗口里的人物是基础版，version 0：肖像文件名就是性别_年龄_族裔_名字，没有版本后缀。

视频窗口里，同一个人每在一场里出场一次，就有一个往后加的版本号（第一场是 1，下一场是 2）。
已经编过号的不改。后面新加、复制、分离出来的场，这个人再用到，就在现有最大号后面加一号。

版本号用来找肖像。没有单独存过的版本，用基础图。基础图也没有时，沿用同一人已经
存过的最近一版（只是拿来显示，不另拷一份）。在这一场的人物预览里改过肖像之后，
这一版才算启用，文件是「基础文件名_v号码」。分离或复制时，来源这一版已经启用的，
把那张图拷到新号码上；没启用的不拷，新场仍用基础图。
"""
from __future__ import annotations

import os
import shutil

VERSION_FIELD = "actor_versions"


def person_key(body: str) -> str:
    """括号前面的身份：性别/年龄段/族裔/名字。空的、不出现的，返回 ""。"""
    import project_manager

    base, _motion = project_manager.split_actor_motion(body or "")
    base = (base or "").strip()
    if not base or project_manager.actor_is_absent(base):
        return ""
    return base


def scene_versions(scene) -> dict:
    raw = scene.get(VERSION_FIELD) if isinstance(scene, dict) else None
    out = {}
    if not isinstance(raw, dict):
        return out
    for key, value in raw.items():
        name = person_key(str(key))
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if name and number > 0:
            out[name] = number
    return out


def version_for(scene, body: str) -> int:
    """这一场这个人的版本。没有编过号就是 0（基础图）。"""
    return scene_versions(scene).get(person_key(body), 0)


def _max_version(scenes, key: str, extra: dict | None = None) -> int:
    highest = int((extra or {}).get(key) or 0)
    for scene in scenes or []:
        highest = max(highest, scene_versions(scene).get(key, 0))
    return highest


def assign_scene_versions(scenes) -> bool:
    """缺号的按出场顺序补上，从 1 起，已有的号码不动。返回有没有改过。"""
    import project_manager

    changed = False
    highs: dict[str, int] = {}
    for scene in scenes or []:
        for key, number in scene_versions(scene).items():
            highs[key] = max(highs.get(key, 0), number)
    for scene in scenes or []:
        if not isinstance(scene, dict):
            continue
        current = scene_versions(scene)
        updated = dict(current)
        for row in project_manager.active_actor_entries(scene.get("actor") or ""):
            key = person_key(row.get("body") or "")
            if not key or updated.get(key):
                continue
            nxt = highs.get(key, 0) + 1
            updated[key] = nxt
            highs[key] = nxt
            changed = True
        if updated != current:
            scene[VERSION_FIELD] = updated
            changed = True
    return changed


def retarget_scene_versions(scenes, scene, *, copy_from=None, avatar_dir: str = "", style=None) -> None:
    """新的一场（复制或分离出来的）每人用一个新号码，加在现有最大号后面。

    来源这场的这个号码如果已经有单独的肖像，拷一份到新号码。没有就不拷。
    """
    import project_manager

    if not isinstance(scene, dict):
        return
    source = scene_versions(copy_from)
    pool = [item for item in (scenes or []) if item is not scene]
    fresh: dict[str, int] = {}
    pending = []
    for row in project_manager.active_actor_entries(scene.get("actor") or ""):
        key = person_key(row.get("body") or "")
        if not key or key in fresh:
            continue
        nxt = _max_version(pool, key, fresh) + 1
        fresh[key] = nxt
        src_ver = source.get(key, 0)
        if src_ver and src_ver != nxt:
            pending.append((key, src_ver, nxt))
    scene[VERSION_FIELD] = fresh
    for key, src_ver, dst_ver in pending:
        copy_activated_portrait(key, src_ver, dst_ver, avatar_dir, style)


def version_stem(name: str, version: int) -> str:
    from utility.content_pdf import portrait_stem

    stem = portrait_stem(person_key(name) or name)
    number = int(version or 0)
    if not stem or number <= 0:
        return stem
    return f"{stem}_v{number}"


def is_version_stem(stem: str) -> bool:
    stem = (stem or "").strip()
    mark = stem.rfind("_v")
    return mark > 0 and stem[mark + 2:].isdigit()


def portrait_file_version(path: str) -> int:
    """文件名里的版本号。基础图、没有 _v号码 的，返回 0。"""
    stem = os.path.splitext(os.path.basename(path or ""))[0]
    mark = stem.rfind("_v")
    if mark > 0 and stem[mark + 2:].isdigit():
        return int(stem[mark + 2:])
    return 0


def borrowed_portrait_path(name: str, version: int, avatar_dir: str = "", style=None) -> str:
    """这一版没有单独的图、基础图也没有时，用同一人已经存过的最近一版。

    优先比这一版小、最接近的号码；没有更小的，再用比这一版大、最接近的。
    """
    from utility.content_pdf import (
        _portrait_stem_variants,
        _style_or_current,
        portrait_stem,
        project_avatar_folders,
    )

    number = int(version or 0)
    stem = portrait_stem(person_key(name) or name)
    if number <= 0 or not stem:
        return ""
    import config
    from utility.portrait_candidates import match_style_folder

    heads = {item.lower() for item in _portrait_stem_variants(stem)}
    style = _style_or_current(style)
    found: dict[int, str] = {}
    for root in project_avatar_folders(avatar_dir):
        folder_name = match_style_folder(root, config.visual_style_token(style))
        styled = os.path.join(root, folder_name) if folder_name else ""
        for directory in (root, styled):
            if not directory or not os.path.isdir(directory):
                continue
            for fn in os.listdir(directory):
                low = fn.lower()
                if ".bak" in low:
                    continue
                base, ext = os.path.splitext(fn)
                if ext.lower() not in config.AVATAR_IMAGE_EXTS:
                    continue
                mark = base.rfind("_v")
                if mark <= 0 or not base[mark + 2:].isdigit():
                    continue
                if base[:mark].lower() not in heads:
                    continue
                ver = int(base[mark + 2:])
                found.setdefault(ver, os.path.join(directory, fn))
    lower = [ver for ver in found if ver < number]
    if lower:
        return found[max(lower)]
    higher = [ver for ver in found if ver > number]
    if higher:
        return found[min(higher)]
    return ""


def activated_portrait_path(name: str, version: int, avatar_dir: str = "", style=None) -> str:
    """这一版单独存过的肖像。没存过返回 ""，调用方再用基础图。"""
    from utility.content_pdf import _style_or_current, find_actor_portrait_in, project_avatar_folders

    number = int(version or 0)
    stem = version_stem(name, number)
    if number <= 0 or not stem:
        return ""
    style = _style_or_current(style)
    for folder in project_avatar_folders(avatar_dir):
        path = find_actor_portrait_in(folder, stem, style, local_first=True)
        if path:
            return path
    return ""


def copy_activated_portrait(name: str, src_version: int, dst_version: int, avatar_dir: str = "", style=None) -> str:
    """来源版本有单独肖像时，拷到新版本的文件名。没有就什么都不做。返回新文件路径或 ""。"""
    src = activated_portrait_path(name, src_version, avatar_dir, style)
    dst_stem = version_stem(name, dst_version)
    if not src or not dst_stem or int(src_version or 0) == int(dst_version or 0):
        return ""
    folder = os.path.dirname(src)
    ext = os.path.splitext(src)[1] or ".png"
    dest = os.path.join(folder, dst_stem + ext)
    if os.path.abspath(dest) == os.path.abspath(src):
        return dest
    if not os.path.isfile(dest):
        os.makedirs(folder, exist_ok=True)
        shutil.copy2(src, dest)
    return dest
