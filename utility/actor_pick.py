"""本场人物逐个勾选：有肖像的才能送，没有肖像的只显示。

文件名不进界面。图片修改和生视频共用这份名单，避免两处各写一套。
"""
from __future__ import annotations

import os


def portrait_positions_from(pairs) -> set:
    """``(序号, 名字, 路径)`` 里真有文件的序号。"""
    found = set()
    for item in pairs or []:
        if not item or len(item) < 3:
            continue
        path = item[2]
        if path and os.path.isfile(str(path)):
            try:
                found.add(int(item[0]))
            except (TypeError, ValueError):
                continue
    return found


def _identity(base: str) -> str:
    base = (base or "").strip()
    return (base.split("/")[-1].strip() if "/" in base else base) or "人物"


def _label(pos: int, role: str, base: str, has_portrait: bool) -> str:
    name = _identity(base)
    if role == "host" and name != "讲员":
        name = f"讲员 {name}"
    text = f"{pos} {name}"
    if not has_portrait:
        text += "（无肖像）"
    return text


def actor_choice_rows(scene, *, style=None, avatar_dir: str = "", portrait_positions=None) -> list:
    """这一场在场的人，按 actor 里的顺序。

    每行：key、pos、role、label、has_portrait、entry。
    ``portrait_positions`` 给了就用这组序号判断有没有肖像；没给才自己去肖像库找。
    """
    import project_manager

    if not isinstance(scene, dict):
        return []
    text = project_manager.actor_text_for_generation(scene.get("actor") or "")
    entries = project_manager.active_actor_entries(text)
    lookup = portrait_positions is None
    positions = set(portrait_positions or [])
    rows = []
    seen = set()
    for pos, entry in enumerate(entries, 1):
        body = (entry.get("body") or "").strip()
        base, _note = project_manager.split_actor_motion(body)
        role = "host" if entry.get("role") == "host" else "person"
        if lookup:
            has = _file_portrait(scene, role, body, avatar_dir, style)
        else:
            has = pos in positions
        key = f"{role}:{_identity(base)}"
        if key in seen:
            key = f"{key}#{pos}"
        seen.add(key)
        rows.append({
            "key": key,
            "pos": pos,
            "role": role,
            "label": _label(pos, role, base, has),
            "has_portrait": has,
            "entry": entry,
        })
    return rows


def _file_portrait(scene, role: str, body: str, avatar_dir: str, style) -> bool:
    try:
        from utility.actor_version import version_for
        from utility.content_pdf import actor_image_for

        path = actor_image_for(role, body, avatar_dir, "", style, version_for(scene, body)) or ""
    except Exception:
        return False
    return bool(path and os.path.isfile(str(path)))


def block_all_actors(rows, chosen) -> bool:
    """打开对话框的这一场有能勾的人，却一个都没勾：后面的场也不送人物。"""
    return (not list(chosen or [])) and any(row.get("has_portrait") for row in rows or [])


def keys_to_keep(rows, known, chosen, *, block_all: bool = False) -> list:
    """这一场要送的人。

    对话框里见过、又被取消的，不送。对话框里没见过的（另一场的人），有肖像就送。
    没有肖像的一律不送。
    """
    if block_all:
        return []
    known_set = set(known or [])
    chosen_set = set(chosen or [])
    kept = []
    for row in rows or []:
        if not row.get("has_portrait"):
            continue
        key = row.get("key")
        if key in known_set and key not in chosen_set:
            continue
        kept.append(key)
    return kept


def remap_speaker_marks(text: str, mapping: dict, old_positions: set) -> str:
    """留下的人按新序号重标。去掉的人只拿掉 <N>，话还留着。"""
    from utility.speaking_marks import SPEAKER_TOKEN_RE

    def repl(mark):
        try:
            number = int(mark.group(1))
        except (TypeError, ValueError):
            return mark.group(0)
        if number not in old_positions:
            return mark.group(0)
        if number not in mapping:
            return ""
        return f"<{mapping[number]}{mark.group(2) or ''}>"

    return SPEAKER_TOKEN_RE.sub(repl, text or "")


def scene_keeping_actors(scene: dict, rows: list, keep_keys) -> dict:
    """生成用的副本：actor 里只留勾上且有肖像的人，讲话序号跟着改。原场不动。

    每个人都留着时，原样返回，避免把 actor 文字重写一遍。
    """
    if not isinstance(scene, dict):
        return scene
    rows = [row for row in (rows or []) if isinstance(row, dict)]
    keep = set(keep_keys or [])
    if rows and all(row.get("has_portrait") and row.get("key") in keep for row in rows):
        return scene
    import project_manager

    kept = []
    mapping = {}
    old_positions = set()
    for row in rows:
        try:
            pos = int(row.get("pos") or 0)
        except (TypeError, ValueError):
            continue
        old_positions.add(pos)
        if row.get("key") not in keep:
            continue
        mapping[pos] = len(kept) + 1
        if isinstance(row.get("entry"), dict):
            kept.append(row["entry"])
    out = dict(scene)
    out["actor"] = project_manager.format_actor_entries(kept)
    speech = scene.get("speak_action")
    if isinstance(speech, str) and speech.strip():
        out["speak_action"] = remap_speaker_marks(speech, mapping, old_positions)
    return out
