# -*- coding: utf-8 -*-
"""把预览窗口里的场景接到一个已有项目的 scenes.json 结尾。

和新建项目同一套收尾：调用方先做「整理场景」（Strata）。这里负责接上。
PDF 且是「一页一个场景」：第 k 页对第 k 场，写进 ref_images，再做成这几场的 clip 图。
页数对不上，或不是这种 PDF：不配页图，clip 用项目里已有的默认图（没有就用频道模板图）。
"""
from __future__ import annotations

import copy
import json
import os

import config
import project_manager


_TEMPLATE_MEDIA = (
    ("zero", ".mp4"),
    ("zero_image", ".webp"),
    ("zero_audio", ".wav"),
    ("zero_image_last", ".webp"),
    ("clip", ".mp4"),
    ("clip_audio", ".wav"),
    ("clip_image", ".webp"),
    ("clip_image_last", ".webp"),
)


def _file_of(scene: dict, key: str) -> str:
    path = scene.get(key) if isinstance(scene, dict) else ""
    return path if isinstance(path, str) and os.path.isfile(path) else ""


def _brief(scenes: list) -> list:
    out = []
    for scene in scenes:
        if not isinstance(scene, dict):
            continue
        out.append((
            str(scene.get("caption") or ""),
            str(scene.get("visual") or ""),
            str(scene.get("speak_action") or scene.get("speaking") or ""),
        ))
    return out


def load_scene_file(pid: str) -> list | None:
    """项目里的 scenes.json。没有这个文件返回 None；有但不是数组则抛错。"""
    path = config.get_scenes_path(pid)
    if not os.path.isfile(path):
        return None
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, list):
        raise RuntimeError("这个项目的 scenes.json 不是场景数组，没有接到结尾。")
    return [scene for scene in data if isinstance(scene, dict)]


def _next_ids(existing: list, count: int) -> list:
    highest = 0
    for scene in existing:
        try:
            highest = max(highest, int(scene.get("id") or 0))
        except (TypeError, ValueError):
            continue
    nxt = (highest // 100 + 1) * 100
    if nxt < 10000:
        nxt = 10000
    return [nxt + 100 * i for i in range(count)]


def _place_episodes(existing: list, incoming: list) -> str:
    """只有一个集号的预览，接到项目最后一集的结尾。预览自己有好几集，就排在项目最后一集后面。"""
    last = str((existing[-1].get("episode") if existing else "") or "1").strip() or "1"
    seen: list[str] = []
    for scene in incoming:
        episode = str(scene.get("episode") or "").strip() or "1"
        if episode not in seen:
            seen.append(episode)
    if len(seen) <= 1:
        for scene in incoming:
            scene["episode"] = last
        return last
    try:
        base = int(last)
    except ValueError:
        base = 0
    mapping = {}
    for offset, episode in enumerate(seen, start=1):
        mapping[episode] = str(base + offset)
    for scene in incoming:
        episode = str(scene.get("episode") or "").strip() or "1"
        scene["episode"] = mapping[episode]
    return mapping[seen[0]]


def _span(pair) -> int:
    return int(pair[1]) - int(pair[0]) + 1


def _choose_pdf_pages(video_detail: dict, path: str, count: int):
    """和这几场数量一样的页。现在材料里选的页优先；对不上再用上次生成记下的页。

    两边数量都不一样就报错，不去拿一个更长的范围硬对，也不改成拷贝上一场的图。
    返回 (开始, 结束)；整份文档且页数正好等于场数时返回 None。"""
    from utility import pdf_range

    total = pdf_range.page_count(path)
    current = pdf_range.pages_arg(video_detail, path)
    current_span = _span(current) if current else total
    recorded = None
    rec = video_detail.get(pdf_range.SOURCE_RANGE_KEY) if isinstance(video_detail, dict) else None
    if isinstance(rec, dict):
        try:
            recorded = (int(rec["start"]), int(rec["end"]))
        except (KeyError, TypeError, ValueError):
            recorded = None
    if current_span == count:
        if current:
            print(f"[场景配图] 用现在选的{pdf_range.range_text(*current)}，和这 {count} 场一一对应")
        return current
    if recorded and _span(recorded) == count:
        print(f"[场景配图] 用上次生成记下的{pdf_range.range_text(*recorded)}，和这 {count} 场一一对应")
        return recorded
    cur_txt = pdf_range.range_text(*current) if current else f"整份 {total} 页"
    rec_txt = pdf_range.range_text(*recorded) if recorded else "没有"
    raise RuntimeError(
        f"这 {count} 场对不上 PDF 的页，没有接到项目里，也没有去拷贝上一场的图。"
        f"现在选的是{cur_txt}，上次生成记下的是{rec_txt}。"
        "把页范围改成和这几场一样多，再勾选接到结尾。"
    )


def _pdf_pages(video_detail: dict, count: int) -> tuple[str, object]:
    """一页一个场景的 PDF → (路径, 页范围或 None)。当文字内容、或其他来源 → ("", None)。"""
    if not isinstance(video_detail, dict):
        return "", None
    raw = str(video_detail.get("scene_source") or "").strip()
    kind = project_manager.normalize_scene_source(raw) if raw else ""
    path = str(video_detail.get("scene_source_path") or "").strip()
    if kind != project_manager.SCENE_SOURCE_PDF or not path or not os.path.isfile(path):
        return "", None
    from gui.dl.pdf_scene_mode import MODE_TEXT, remembered_mode

    if remembered_mode(video_detail) == MODE_TEXT:
        return "", None
    return path, _choose_pdf_pages(video_detail, path, count)


def _copy_slot(scene: dict, key: str, src: str, default_ext: str) -> None:
    ext = os.path.splitext(src)[1].lower() or default_ext
    project_manager.refresh_scene_media(scene, key, ext, src, True)


def _fill_default_media(scene: dict, template: dict, fallback: dict) -> None:
    for key, ext in _TEMPLATE_MEDIA:
        src = _file_of(template, key) or fallback.get(key) or ""
        if src:
            _copy_slot(scene, key, src, ext)


def _channel_fallback(pid: str, channel: str, row: dict | None) -> dict:
    profile = (row or {}).get(project_manager.PROJECT_PROFILE_KEY) if isinstance(row, dict) else {}
    if not isinstance(profile, dict):
        profile = {}
    width = profile.get("video_width") or (row or {}).get("video_width")
    height = profile.get("video_height") or (row or {}).get("video_height")
    width, height = project_manager.video_size_pair(width, height)

    class _Size:
        pass

    size = _Size()
    size.width = width
    size.height = height
    try:
        image, video, _music = config.make_backgroud_medias(pid, channel, size, None)
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ 接到项目：没有取到频道默认图：{exc}")
        return {}
    out = {}
    if image and os.path.isfile(image):
        out["zero_image"] = image
        out["clip_image"] = image
        out["zero_image_last"] = image
        out["clip_image_last"] = image
    if video and os.path.isfile(video):
        out["zero"] = video
        out["clip"] = video
    return out


def _attach_pdf_pages(scenes: list, pdf_path: str, pages, out_dir: str) -> tuple[int, str]:
    from utility.material_image_matcher import apply_matches, direct_page_matches, first_ref_image

    missing = [scene for scene in scenes if not first_ref_image(scene)]
    if not missing:
        return len(scenes), ""
    try:
        matches = direct_page_matches(pdf_path, scenes, pages=pages, out_dir=out_dir) or {}
    except Exception as exc:  # noqa: BLE001
        return 0, f"PDF 页图没有做成（{exc}），这几场用默认图。"
    if not matches:
        return 0, "PDF 页数和这几场对不上，没有按页配图，这几场用默认图。"
    apply_matches(scenes, scenes, matches)
    got = sum(1 for scene in scenes if first_ref_image(scene))
    return got, ""


def _apply_page_clips(scenes: list, existing: list, pid: str) -> int:
    from utility import project_ref_images as pri
    from utility.material_image_matcher import first_ref_image

    media_root = config.get_media_path(pid)
    counts: dict[str, int] = {}
    for scene in existing:
        episode = str(scene.get("episode") or "1")
        counts[episode] = counts.get(episode, 0) + 1
    done: dict = {}
    written = 0
    for scene in scenes:
        episode = str(scene.get("episode") or "1")
        counts[episode] = counts.get(episode, 0) + 1
        folder = os.path.join(media_root, episode)
        try:
            pri.import_scene_ref_images(scene, folder, counts[episode], media_root=media_root, done=done)
        except OSError as exc:
            print(f"⚠️ 第 {counts[episode]} 场的 PDF 页图没有复制进项目：{exc}")
        image = first_ref_image(scene)
        if not image:
            continue
        _copy_slot(scene, "clip_image", image, ".png")
        _copy_slot(scene, "clip_image_last", image, ".png")
        page = 0
        for entry in scene.get(pri.REF_FIELD) or []:
            if isinstance(entry, dict) and entry.get("page"):
                try:
                    page = int(entry["page"])
                except (TypeError, ValueError):
                    page = 0
                break
        if page:
            scene["episode_page"] = page
        written += 1
    return written


def append_preview_scenes(pid: str, incoming: list, *, video_detail: dict | None = None,
                          project_row: dict | None = None, channel: str = "") -> dict:
    """把 ``incoming`` 接到 pid 的场景结尾并写回 scenes.json。返回给界面看的说明。"""
    pid = (pid or "").strip()
    if not pid:
        raise RuntimeError("没有项目号，不能把场景接到结尾。")
    fresh = [copy.deepcopy(scene) for scene in incoming if isinstance(scene, dict)]
    if not fresh:
        raise RuntimeError("预览里没有场景，不能接到项目结尾。")

    existing = load_scene_file(pid)
    if existing is None:
        row_scenes = []
        if isinstance(project_row, dict):
            from gui.dl.scene_prep_runner import scene_list_of

            row_scenes = scene_list_of(project_row.get("scene_content"))
        if row_scenes and _brief(row_scenes) == _brief(fresh):
            raise RuntimeError(
                "这个项目还没有单独的场景文件，预览里的场景就是它现在的内容。"
                "先不要勾选，直接打开；或者用上面的新建项目。"
            )
        existing = row_scenes
    if not existing:
        raise RuntimeError("这个项目里还没有场景，不能接到结尾。请直接打开一次，或用上面的新建项目。")

    _place_episodes(existing, fresh)
    for scene, scene_id in zip(fresh, _next_ids(existing, len(fresh))):
        project_manager.normalize_scene_content_item_for_workflow(scene)
        scene["id"] = scene_id
        scene.pop("group", None)

    pdf_path, pages = _pdf_pages(video_detail or {}, len(fresh))
    pdf_note = ""
    matched = 0
    if pdf_path:
        out_dir = os.path.join(config.get_media_path(pid), "_pdf_pages")
        matched, pdf_note = _attach_pdf_pages(fresh, pdf_path, pages, out_dir)
    else:
        for scene in fresh:
            scene.pop("ref_images", None)

    old_pid = project_manager.pid
    page_clips = 0
    try:
        project_manager.pid = pid
        fallback = _channel_fallback(pid, channel, project_row)
        template = existing[-1]
        for scene in fresh:
            _fill_default_media(scene, template, fallback)
        if pdf_path:
            page_clips = _apply_page_clips(fresh, existing, pid)
            if page_clips != len(fresh):
                raise RuntimeError(pdf_note or "PDF 的页没有写进这几场的画面，没有保存，也没有拷贝上一场的图。")
    finally:
        project_manager.pid = old_pid

    merged = list(existing) + fresh
    from magic_workflow import save_scenes_text

    save_scenes_text(
        config.get_scenes_path(pid),
        json.dumps(merged, ensure_ascii=False, indent=2),
    )
    if pdf_path and page_clips:
        how = f"PDF 页图已写进这 {page_clips} 场的画面。"
    elif pdf_path:
        how = pdf_note or "PDF 页图没有写上，这几场用默认图。"
    else:
        how = "不是 PDF 一页一场，这几场用默认图。"
    message = f"已把 {len(fresh)} 场接到项目结尾（现在共 {len(merged)} 场）。{how}"
    print(message)
    return {
        "added": len(fresh),
        "total": len(merged),
        "pdf_images": page_clips if pdf_path else 0,
        "matched": matched,
        "message": message,
    }
