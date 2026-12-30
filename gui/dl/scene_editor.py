"""SceneEditorImpl: methods moved verbatim from gui/downloader.py:MediaGUIManager."""
import os
import json
import config
import config_channel
import config_prompt
from utility.file_util import safe_copy_overwrite, safe_clipboard_json_copy, show_auto_close_popup
import project_manager
from utility import pdf_range  # t267: PDF 页范围（开始页 / 结束页）
from gui.dl import pdf_scene_mode as pdf_mode_mod  # t275: PDF 生成场景前问：一页一个场景 / 把 PDF 当文字内容
from gui.dl import material_hint as material_hint_mod  # t277: 材料行下面那一行提示（跟着选中的东西变，一行放得下）
from gui.dl import gen_row as gen_row_mod  # t268: 材料行里叙事方式 / 步数 / 共 N 集 / 按钮的固定顺序和大小
try:
    from tkinterdnd2 import DND_FILES
    import tkinterdnd2 as _tkinterdnd2

    _TKINTER_DND_TK = _tkinterdnd2.Tk
    _TK_DND_AVAILABLE = True
except ImportError:
    DND_FILES = None
    _tkinterdnd2 = None  # type: ignore
    _TKINTER_DND_TK = None
    _TK_DND_AVAILABLE = False
import tkinter as tk
import tkinter.ttk as ttk
import tkinter.messagebox as messagebox
import tkinter.scrolledtext as scrolledtext
from tkinter import filedialog
from utility.file_util import _is_plain_text_file_path, _media_kind_for_path, _read_plain_text_file
from utility.tags_text import _strip_markdown_embedded_images
from utility.scene_json import _parse_scene_json_list
from gui.raise_window import _raise_own_window
from gui.clipboard_util import _copy_file_to_clipboard_hdrop, _copy_text_to_clipboard, _dnd_normalize_file_paths
from gui.dl.youtube_dl import _youtube_row_display_title, _youtube_row_source_title
from gui.dl.list_store import GEN_VIDEO_SLIDE_KEY, _find_gen_video_slide_for_row
from gui.dl.gen_video_files import STORY_MEDIA_KEY, STORY_TRANSCRIPT_KEY, _find_gen_video_webp_for_row, _find_item_media_file, _find_item_transcript_file, _gen_video_slide_pdf_dest_filename, _item_transcript_text
from gui.dl.prompts_notebooklm import analyzed_content_text
from gui.downloader import _apply_scene_lm_combo, _episode_choice_label, _episode_ids_in_scenes, _filter_scenes_by_episode, _fit_story_summary_window, _image_material_override, _media_material_override, _open_cover_image_for_row, _pdf_pages_as_scene_source, _pdf_scene_generation_instruction, _project_look_from_row, _prompt_choice_entries, _prompt_text_for_material, apply_scene_content_from_editor_text, ask_download_slide_pdf, save_cover_image_as_gen_video_webp, save_pil_image_to_cover_array


# 节目生成用的模块函数：SceneEditorImpl 的方法由 MediaGUIManager 以未绑定方式调用（self 是 MediaGUIManager），
# 所以不能写成 SceneEditorImpl 的新方法再用 self._xxx 调；这里写成模块函数，直接调用。
def _story_analysis_text(video_detail: dict, scene_ui: dict) -> str:
    """STORY 窗当前的分析内容：分析报告编辑区（含没保存的草稿），没有就用 video_detail['analyzed_content']。"""
    text = None
    reader = scene_ui.get("read_analyzed_draft") if isinstance(scene_ui, dict) else None
    if callable(reader):
        try:
            text = reader()
        except Exception:  # noqa: BLE001
            text = None
    if text is None:
        lang = video_detail.get("language") if isinstance(video_detail, dict) else ""
        raw = video_detail.get("analyzed_content") if isinstance(video_detail, dict) else ""
        text = analyzed_content_text(raw, lang or "")
    return (text or "").strip()


def _commit_analyzed_draft(video_detail: dict, scene_ui: dict) -> str:
    """场景生成前把分析报告草稿写回这一条。窗口里已经有字时，不能再只看磁盘上的 analyzed_content。"""
    text = _story_analysis_text(video_detail, scene_ui)
    if text and isinstance(video_detail, dict):
        video_detail["analyzed_content"] = text
    return text


def _story_scene_list(video_detail: dict, scene_ui: dict) -> list:
    """STORY 窗的场景：先取 scene_content JSON 编辑框（含没保存的改动），解析不出再用这一条保存的 scene_content。"""
    tx = scene_ui.get("tx") if isinstance(scene_ui, dict) else None
    if tx is not None:
        try:
            parsed = _parse_scene_json_list(tx.get("1.0", tk.END) or "")
        except Exception:  # noqa: BLE001
            parsed = None
        if parsed:
            return [s for s in parsed if isinstance(s, dict)]
    sc = video_detail.get("scene_content") if isinstance(video_detail, dict) else None
    return [s for s in sc if isinstance(s, dict)] if isinstance(sc, list) else []


def _story_avatar_dir(video_detail: dict) -> str:
    """Use the linked project's portrait folder when one exists."""
    identity = video_detail.get("story_id")
    if identity:
        from utility.story_resources import story_folder
        return story_folder(video_detail.get("_resource_channel") or video_detail.get("channel") or "", identity)
    pid = project_manager.list_json_row_workflow_pid(video_detail)
    if not pid:
        return ""
    try:
        return config.get_project_avatar_path(pid)
    except OSError:
        return ""


def _story_setting_place(video_detail: dict) -> tuple[str, str]:
    """(地域, 时代)。这一条有项目就用项目的，否则用上次选择（和魔法工作流同一组）。"""
    import config_prompt

    region, era = "", ""
    pp = video_detail.get(project_manager.PROJECT_PROFILE_KEY) if isinstance(video_detail, dict) else None
    for src in (pp, video_detail):
        if not isinstance(src, dict):
            continue
        r = (src.get("setting_region") or "").strip()
        if r in config_prompt.SETTING_PLACES:
            region = r
            era = (src.get("setting_era") or "").strip()
            break
    if region not in config_prompt.SETTING_PLACES:
        region = project_manager.LAST_SETTING_REGION if project_manager.LAST_SETTING_REGION in config_prompt.SETTING_PLACES else ""
    eras = config_prompt.setting_era_labels(region)
    if era not in eras:
        era = project_manager.LAST_SETTING_ERA if project_manager.LAST_SETTING_ERA in eras else (eras[0] if eras else "")
    return region, era


def _story_video_size(video_detail: dict) -> tuple[str, str]:
    """(要显示的画面比例, 项目的画面比例)。

    显示值跟新建项目窗口一样：上次选择（YT_tools_prefs 的 video_size），没有就 1080x1920。
    这一条已有项目时，第二项是项目的宽高，只用来提示「和项目不一致」，不覆盖当前选择。
    """
    project_size = ""
    pp = video_detail.get(project_manager.PROJECT_PROFILE_KEY) if isinstance(video_detail, dict) else None
    if isinstance(pp, dict) and pp:
        for src in (pp, video_detail):
            try:
                w, h = int(src.get("video_width")), int(src.get("video_height"))
            except (TypeError, ValueError):
                continue
            if w > 0 and h > 0:
                project_size = "1920x1080" if w >= h else "1080x1920"
                break
    last = ""
    if isinstance(video_detail, dict):
        for src in (video_detail, pp):
            if isinstance(src, dict) and src.get("story_video_size") in ("1920x1080", "1080x1920"):
                last = src.get("story_video_size")
                break
    if not last:
        last = project_manager.LAST_VIDEO_SIZE
    if last not in ("1920x1080", "1080x1920"):
        last = project_manager.video_size_key()
    return last, project_size


def _story_video_size_choice(scene_ui: dict, video_detail: dict) -> str:
    """STORY 窗口第 1 行当前选的画面比例。"""
    var = scene_ui.get("video_size_var") if isinstance(scene_ui, dict) else None
    try:
        v = (var.get() if var is not None else "") or ""
    except tk.TclError:
        v = ""
    return v if v in ("1920x1080", "1080x1920") else _story_video_size(video_detail)[0]


def _pnb_story_setting(video_detail):
    from gui.dl.prompts_notebooklm import story_setting_region_era
    from utility import story_stage as _story_stage

    _story_stage.hint(video_detail)  # t191u: 提示窗口用这一条的故事舞台
    return story_setting_region_era(video_detail)


def _pnb_program_host_case(video_detail, source, scenes, avatar_dir, style):
    """节目生成：讲员的情况，由真实数据决定（t263：没有「不知道」）。以场景为准 → 看各场景 actor 里有没有讲员；
    以人物面板为准 → 看人物栏名单（没设过名单 = 没有讲员）。有讲员再查肖像（和 actor.pdf 同一个查法）。"""
    from gui.dl.prompts_notebooklm import _story_cast_text

    if source == "scenes":
        texts = [str((s or {}).get("actor") or "") for s in (scenes or []) if isinstance(s, dict)]
    else:
        panel = _story_cast_text(video_detail)
        texts = [panel] if panel else []
    return config_prompt.program_host_case(texts, config_prompt.host_portrait_finder(avatar_dir, style))


def _pnb_program_cast(video_detail, scene_ui, output, cast_source="panel", host_case=None):
    from gui.dl.prompts_notebooklm import build_program_cast_block
    label = ""
    var = scene_ui.get("prompt_combo_var") if isinstance(scene_ui, dict) else None
    try:
        label = (var.get() if var is not None else "") or ""
    except tk.TclError:
        label = ""
    if not label and isinstance(video_detail, dict):
        label = (video_detail.get("scene_prompt_label") or "").strip()
    return build_program_cast_block(video_detail, label, output, cast_source=cast_source, host_case=host_case)


def _open_story_program_dialog(gui, dlg, anchor, video_detail: dict, scene_ui: dict) -> None:
    """节目生成：打开和魔法工作流同一个「全集生成」窗，CLI自动 → NotebookLM Studio。

    「写进 content.pdf 的内容」两节互斥：分析内容（分析报告 → content.pdf，原始材料 PDF 作背景另传），
    或场景内容（这一条的 scene_content，规则同全集生成，可带 actor.pdf）。
    产物下载到 D:\\AI_MEDIA\\working，用系统程序打开；不建项目、不改这一条的场景。
    """
    from gui.slide_prompt_dialog import open_slide_prompt_dialog

    working = config.WORKING_DIR
    material_pdf = (_find_gen_video_slide_for_row(video_detail) or "").strip()
    if material_pdf and not material_pdf.lower().endswith(".pdf"):
        material_pdf = ""
    if material_pdf:
        # t267: 材料 PDF 会整份上传 NotebookLM / 拷成 content.pdf：选了页范围就换成只含这几页的 PDF（截不出来就不带，不退回整份）
        try:
            material_pdf = pdf_range.effective_pdf(video_detail, material_pdf)
        except pdf_range.PdfRangeError as exc:
            messagebox.showwarning("节目生成", f"材料 PDF 的页范围用不了，这次不带材料 PDF：\n{exc}", parent=dlg)
            material_pdf = ""

    def copy_text(text: str) -> None:
        _copy_text_to_clipboard(dlg, text)

    def get_style() -> str:
        var = scene_ui.get("visual_style_var")
        vs = ""
        try:
            vs = (var.get() if var is not None else "") or ""
        except tk.TclError:
            vs = ""
        return (
            config.match_visual_style(vs) or vs.strip()
            or (video_detail.get("visual_style") or "").strip()
            or (project_manager.LAST_VISUAL_STYLE or "").strip()
            or config.VISUAL_STYLE_OPTIONS[0]
        )

    narrator = ""
    nvar = scene_ui.get("narrator_var")
    try:
        narrator = ((nvar.get() if nvar is not None else "") or "").strip()
    except tk.TclError:
        narrator = ""
    if not narrator:
        narrator = (video_detail.get("narrator") or project_manager.LAST_NARRATOR or "").strip()

    def get_analysis() -> str:
        return _story_analysis_text(video_detail, scene_ui)

    def save_choice(choice: dict) -> None:
        try:
            prefs = config.load_yt_tools_prefs() or {}
            if prefs.get("program_prompt") != choice:
                config.save_yt_tools_prefs({"program_prompt": choice})
        except Exception as exc:  # noqa: BLE001
            print(f"节目生成：选择没有记下：{exc}")

    try:
        saved = (config.load_yt_tools_prefs() or {}).get("program_prompt")
    except Exception:  # noqa: BLE001
        saved = None

    def save_source(source: str) -> None:
        """记住「写进 content.pdf 的内容」选哪一种（analysis / scenes / material），存进这一条的 JSON。"""
        if not source or video_detail.get("program_content_source") == source:
            return
        video_detail["program_content_source"] = source
        try:
            gui._persist_video_detail_story(video_detail, parent=dlg)
        except Exception as exc:  # noqa: BLE001
            print(f"节目生成：内容来源没有记下：{exc}")

    def _ingest_infographic_file(path: str) -> str:
        """信息图文件：加水印 → gen_video webp（名字带时间，不覆盖上一张）。返回封面路径，不弹窗。"""
        import shutil
        from datetime import datetime

        from gui.dl.cover_title import save_cover_image_as_gen_video_webp
        from utility.program_media import unique_dest_path

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        src = unique_dest_path(
            os.path.dirname(path) or ".",
            f"Infographic_{stamp}{os.path.splitext(path)[1]}",
        )
        try:
            shutil.copy2(path, src)
        except OSError:
            src = path
        ok, dest, err = save_cover_image_as_gen_video_webp(
            src, video_detail, channel=gui._channel_config_key(), cleanup_source=(src != path)
        )
        if ok:
            return os.path.abspath(dest)
        gen_dir = getattr(config, "INPUT_MEDIA_GEN_VIDEO_PATH", "") or ""
        if not gen_dir:
            raise OSError(err or "没有 gen_video 目录")
        os.makedirs(gen_dir, exist_ok=True)
        dest = unique_dest_path(gen_dir, os.path.basename(src))
        shutil.copy2(src, dest)
        if src != path:
            try:
                os.remove(src)
            except OSError:
                pass
        return os.path.abspath(dest)

    def _commit_infographic_covers(dests, selected: str = "") -> str:
        """把已入库的信息图封面追加进 cover_image；selected 作为当前（最新）。返回当前封面。"""
        from utility.program_media import order_after_selection

        ordered = order_after_selection(list(dests or []), selected)
        # append 会把每一项插到最前，所以从旧到新写入，最后一项（当前）在最前。
        for dest in reversed(ordered):
            project_manager.append_cover_image(video_detail, dest)
        current = ordered[0] if ordered else ""
        prev = str(video_detail.get("scene_source") or "").strip().lower()
        if current and prev in ("", project_manager.SCENE_SOURCE_TEXT):
            # 文字场景之后又生成了信息图：创建项目时按这张封面配图，不再看场数。
            video_detail["scene_source"] = project_manager.SCENE_SOURCE_INFOGRAPHIC
            video_detail["scene_source_path"] = os.path.abspath(current)
            video_detail.pop("scene_source_range", None)
        gui._persist_video_detail_story(video_detail, parent=dlg)
        refresh_source = getattr(dlg, "_refresh_scene_source_label", None)
        if callable(refresh_source):
            try:
                refresh_source()
            except Exception:  # noqa: BLE001
                pass
        ctx = getattr(dlg, "_summary_drop_ctx", None)
        refresh = ctx.get("refresh_feature_media_row") if isinstance(ctx, dict) else None
        if callable(refresh):
            try:
                refresh()
            except Exception:  # noqa: BLE001
                pass
        n = len(project_manager.get_cover_images(video_detail))
        if current:
            print(f"节目生成：信息图已加为封面（共 {n} 张，当前 {os.path.basename(current)}）")
            note = ""
            if (
                current
                and prev in ("", project_manager.SCENE_SOURCE_TEXT)
                and video_detail.get("scene_source") == project_manager.SCENE_SOURCE_INFOGRAPHIC
            ):
                note = "\n场景来源已改为信息图。创建项目时按这张封面给每一场配图。"
            show_auto_close_popup(
                dlg, "信息图",
                f"信息图已加为这一条的封面（共 {n} 张）：\n{os.path.basename(current)}{note}",
            )
        return current

    def _add_infographic_cover(path: str) -> None:
        """信息图回来：追加成这一条的封面（cover_image 列表，不覆盖已有的）。"""
        try:
            dest = _ingest_infographic_file(path)
            _commit_infographic_covers([dest], dest)
        except Exception as exc:  # noqa: BLE001
            messagebox.showwarning("信息图", f"信息图没能加为封面：{exc}\n{path}", parent=dlg)

    def _ask_pick_infographic(paths, video_size: str) -> str:
        """2–3 张信息图候选：16:9 上下排，9:16 左右排。返回用户选的路径；关窗则第一张。"""
        from utility.program_media import (
            infographic_candidates_side_by_side,
            infographic_pick_thumb_size,
        )

        items = [p for p in (paths or []) if p and os.path.isfile(p)]
        if not items:
            return (paths or [""])[0] if paths else ""
        if len(items) == 1:
            return items[0]
        chosen = [items[0]]
        win = tk.Toplevel(dlg)
        win.title("选择信息图")
        win.transient(dlg)
        ttk.Label(
            win,
            text=f"生成了 {len(items)} 张信息图，请选一张作为当前封面（都会保留）。",
        ).pack(anchor=tk.W, padx=12, pady=(10, 6))
        side = infographic_candidates_side_by_side(video_size)
        thumb_box = infographic_pick_thumb_size(video_size, len(items))
        body = ttk.Frame(win)
        body.pack(fill=tk.BOTH, expand=True, padx=12, pady=6)
        photos = []
        highlight = {"path": items[0]}

        def _thumb(path):
            try:
                from PIL import Image, ImageTk
                im = Image.open(path)
                im = im.convert("RGB") if im.mode not in ("RGB", "RGBA") else im
                im.thumbnail(thumb_box)
                photo = ImageTk.PhotoImage(im)
                photos.append(photo)
                return photo
            except Exception:  # noqa: BLE001
                return None

        frames = []

        def _paint():
            for fr, path in frames:
                on = highlight["path"] == path
                try:
                    fr.configure(highlightbackground="#1f5fbf" if on else "#cccccc", highlightthickness=4 if on else 1)
                except tk.TclError:
                    pass

        def _pick(path):
            highlight["path"] = path
            chosen[0] = path
            _paint()

        for path in items:
            fr = tk.Frame(body, bd=0, highlightthickness=1, highlightbackground="#cccccc")
            if side:
                fr.pack(side=tk.LEFT, padx=8, pady=4, fill=tk.BOTH, expand=True)
            else:
                fr.pack(side=tk.TOP, padx=4, pady=8, fill=tk.BOTH, expand=True)
            frames.append((fr, path))
            photo = _thumb(path)
            if photo is not None:
                btn = tk.Button(fr, image=photo, command=lambda p=path: _pick(p), relief=tk.FLAT)
            else:
                btn = tk.Button(fr, text=os.path.basename(path), command=lambda p=path: _pick(p), width=36, height=8)
            btn.pack(padx=4, pady=4)
            ttk.Label(fr, text=os.path.basename(path)).pack(pady=(0, 6))
        _paint()

        def _ok():
            chosen[0] = highlight["path"]
            win.destroy()

        ttk.Button(win, text="选用这个", command=_ok).pack(pady=(4, 12))
        win.protocol("WM_DELETE_WINDOW", win.destroy)
        try:
            win.grab_set()
        except tk.TclError:
            pass
        dlg.wait_window(win)
        return chosen[0] if chosen[0] else items[0]

    def _persist_overview_media(kind: str, paths) -> None:
        from utility.program_media import append_program_media, field_for_kind

        if not field_for_kind(kind):
            return
        for path in paths or []:
            if path:
                append_program_media(video_detail, kind, path)
        try:
            gui._persist_video_detail_story(video_detail, parent=dlg)
        except Exception as exc:  # noqa: BLE001
            print(f"节目生成：保存 {kind} 失败：{exc}")
        ctx = getattr(dlg, "_summary_drop_ctx", None)
        refresh = ctx.get("refresh_feature_media_row") if isinstance(ctx, dict) else None
        if callable(refresh):
            try:
                refresh()
            except Exception:  # noqa: BLE001
                pass

    def open_manual(prompt: str, kind: str = "slides", notebook_url: str = "", source_pdf: str = "",
                    actor_pdf: str = "", _cross: bool = False, extra_sources=None, times: int = 1,
                    content_topic: str = "", audio_format: str = "") -> None:
        from utility.program_media import settle_generated_file

        from utility.program_media import clamp_studio_times

        times = clamp_studio_times(times)

        def _open_file(path: str, all_paths=None) -> None:
            batch = [p for p in (all_paths or [path]) if p]
            moved = []
            for item in batch:
                try:
                    moved.append(settle_generated_file(item, working))
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ 节目生成：移动到 working 失败，用原位置：{exc}")
                    moved.append(item)
            if not moved:
                return
            print("节目生成：已保存 " + "、".join(moved))
            selected = moved[-1]
            if kind == "infographic":
                image_paths = [p for p in moved if str(p).lower().endswith((".png", ".jpg", ".jpeg", ".webp"))]
                if image_paths and not cover_state["added"]:
                    pick_from = image_paths
                    if len(pick_from) >= 2:
                        selected = _ask_pick_infographic(pick_from, extra.get("video_size") or "")
                    else:
                        selected = pick_from[0]
                    dests = []
                    dest_of = {}
                    try:
                        for src in pick_from:
                            dest = _ingest_infographic_file(src)
                            dests.append(dest)
                            dest_of[src] = dest
                        selected_dest = dest_of.get(selected) or dests[0]
                        cover_state["added"] = True
                        _commit_infographic_covers(dests, selected_dest)
                        selected = selected_dest
                    except Exception as exc:  # noqa: BLE001
                        messagebox.showwarning("信息图", f"信息图没能加为封面：{exc}", parent=dlg)
            else:
                _persist_overview_media(kind, moved)
                selected = moved[-1]
            try:
                os.startfile(selected)
            except OSError as exc:
                messagebox.showwarning("打开失败", f"打不开：{exc}\n{selected}", parent=dlg)

        cover_state = {"added": False}  # 这一次手动窗口：文件和粘贴的图只加一次封面

        def _on_pasted_image(img) -> str | None:
            """返回的图里手动粘贴的信息图：存成 png 再按 _add_infographic_cover 加为封面。"""
            if cover_state["added"]:
                print("节目生成：这次的信息图已加为封面，粘贴的图不再重复添加")
                return None
            from datetime import datetime

            try:
                os.makedirs(working, exist_ok=True)
                path = os.path.join(working, f"Infographic_pasted_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png")
                im = img
                if getattr(im, "mode", "RGB") not in ("RGB", "RGBA"):
                    im = im.convert("RGBA")
                im.save(path, "PNG")
            except Exception as exc:  # noqa: BLE001
                messagebox.showwarning("信息图", f"粘贴的信息图存不下来：{exc}", parent=dlg)
                return None
            cover_state["added"] = True
            _add_infographic_cover(path)
            return path

        extra = {"output": kind}
        # 画面比例：STORY 窗口第 1 行的选择 → NotebookLM 视频概览 / 信息图的比例（演示文稿写进提示词）。
        extra["video_size"] = _story_video_size_choice(scene_ui, video_detail)
        extra["studio_times"] = times
        if notebook_url:
            extra["notebook_url"] = notebook_url
        if source_pdf:
            extra["source_pdf"] = source_pdf
        if actor_pdf:
            extra["actor_pdf"] = actor_pdf  # 场景内容带人物：content.pdf 之后上传
        if extra_sources:
            extra["extra_sources"] = list(extra_sources)  # 分析内容：原始材料 PDF，只作背景
        extra["content_topic"] = (content_topic or "").strip()  # 内容主题：进 NotebookLM 自定义框，不勾也送
        extra["audio_format"] = (audio_format or "").strip()  # 语音概览格式：深入探究 / 摘要 / 评论 / 辩论 / 谈话节目
        gui.llm_api.show_manual_window(
            prompt, "", auto_cli=True, cli_kind=kind or "slides",
            file_dest_dir=working, on_file_response=_open_file, extra=extra,
            on_image_response=_on_pasted_image if kind == "infographic" else None,
        )

    # 节目生成的方式跟着预览里选的方式走（播客 / 故事对话 / 故事表演；t262: 谁说话、人物怎么演用共用规则）
    _series_label = ""
    try:
        _var = scene_ui.get("prompt_combo_var") if isinstance(scene_ui, dict) else None
        _series_label = ((_var.get() if _var is not None else "") or "").strip()
    except tk.TclError:
        _series_label = ""
    _series_label = _series_label or (video_detail.get("scene_prompt_label") or "").strip()
    # t448u: 节目生成没有自己的风格选项，跟主窗口选的方式走（播客 / 故事对话 / 故事表演）。
    # 主窗口不是这四种时用这一条存的故事风格；旧的主持人节目 / 技术方案汇报 / 高管简报默默归到故事表演（不预填 FYI）。
    _old_narr = str((saved or {}).get("narrative") or "") if isinstance(saved, dict) else ""
    _fallback_style = (
        config_prompt.normalize_story_style(video_detail.get("story_style"))
        or config_prompt.NARRATIVE_TO_STORY_STYLE.get(_old_narr, "")
        or config_prompt.DEFAULT_STORY_STYLE
    )
    from utility.cast_preset import program_mode_narrative

    _mode_shown, _mode_key, _mode_narr = program_mode_narrative(_series_label, _fallback_style)
    if _mode_key == "story_act":
        from gui.dl.prompts_notebooklm import _story_cast_text
        from utility.cast_preset import validate_cast_for_mode

        ok, reason = validate_cast_for_mode(_mode_key, _story_cast_text(video_detail))
        if not ok:
            messagebox.showwarning("生成节目", reason, parent=dlg)
            return
    saved = dict(saved) if isinstance(saved, dict) else {}
    saved["narrative"] = _mode_narr

    open_slide_prompt_dialog(
        dlg,
        anchor,
        title="节目生成",
        get_scenes=lambda: _story_scene_list(video_detail, scene_ui),
        get_style=get_style,
        copy_text=copy_text,
        host_narrator=narrator,
        get_place=lambda: _pnb_story_setting(video_detail),
        get_cast_block=lambda output, source="panel", host_case=None: _pnb_program_cast(
            video_detail, scene_ui, output, source, host_case),
        get_host_case=lambda source, scenes: _pnb_program_host_case(
            video_detail, source, scenes, _story_avatar_dir(video_detail), (get_style() or "").strip() or None),
        initial_source=(video_detail.get("program_content_source") or "").strip(),
        on_source_change=save_source,
        saved_choice=saved,
        save_choice=save_choice,
        open_manual=open_manual,
        get_analysis=get_analysis,
        material_pdf=material_pdf,
        actor_avatar_dir=_story_avatar_dir(video_detail),
        program_mode=_series_label,
        story_style=_fallback_style,
        get_fyi=(scene_ui.get("fyi_get") if isinstance(scene_ui, dict) else None),
    )


class SceneEditorImpl:
    def _show_scene_content_editor(
        self,
        parent,
        video_detail: dict,
        *,
        on_saved=None,
        on_title_updated=None,
        main_character: str = "",
        channel_path: str = "",
        persist_fn=None,
        embed_in=None,
        on_open_project=None,
        on_new_project=None,
        on_regen_project=None,
        on_save_story=None,
        on_resummarize=None,
    ) -> list | None:
        """编辑 ``video_detail['scene_content']``（JSON array）；确认后写回频道列表。"""
        persist = persist_fn or (
            lambda vd, parent=None: self._persist_video_detail_story(vd, parent=parent)
        )
        result_holder: list[list | None] = [None]
        embedded = embed_in is not None
        if not embedded:
            existing = getattr(self, "_scene_content_dialog", None)
            if existing is not None:
                try:
                    if existing.winfo_exists():
                        from gui.cli_bridge import is_screen_bound

                        if is_screen_bound(config.SCREEN_STORY_SCENE):
                            _raise_own_window(existing)
                            return None
                        try:
                            existing.destroy()
                        except tk.TclError:
                            pass
                        self._scene_content_dialog = None
                except tk.TclError:
                    self._scene_content_dialog = None
            dlg = tk.Toplevel(parent)
            self._scene_content_dialog = dlg
            dlg.title("SCENE")
            dlg.geometry("980x930")
            dlg.minsize(980, 930)
            # 非模态：允许切回摘要窗 / 列表等其它窗口（勿 grab_set / transient）
            dlg.update_idletasks()
            sw = dlg.winfo_screenwidth()
            sh = dlg.winfo_screenheight()
            dlg.geometry(f"980x930+{(sw - 980) // 2}+{(sh - 930) // 2}")
            frm = tk.Frame(dlg, padx=12, pady=12, bg="#f0f0f0")
            frm.pack(fill=tk.BOTH, expand=True)
        else:
            dlg = parent
            self._scene_content_dialog = dlg
            frm = tk.Frame(embed_in, padx=4, pady=2, bg="#f0f0f0")
            # Only the materials panel expands inside frm; it gets the spare height.
            frm.pack(fill=tk.BOTH, expand=True)

        def _dismiss_scene_window() -> None:
            if embedded:
                return
            try:
                dlg.destroy()
            except tk.TclError:
                pass
        title = _youtube_row_display_title(video_detail) or "YouTube 视频"
        short = title[:48].rstrip() + ("…" if len(title) > 48 else "")
        if not embedded:
            dlg.title(f"SCENE | {short}")

        def _raise_scene_dialog() -> None:
            _raise_own_window(dlg)

        loading_lbl = tk.Label(
            frm,
            text="正在加载 SCENE 编辑器…",
            bg="#f0f0f0",
            fg="#222222",
            font=("Arial", 12),
            anchor=tk.W,
        )
        loading_lbl.pack(anchor=tk.W, pady=(0, 8))
        _raise_scene_dialog()

        from gui.cli_bridge import bind_screen as _bind_scene_early, unbind_screen as _unbind_scene_early

        def _stub_cancel():
            _unbind_scene_early(config.SCREEN_STORY_SCENE)
            if getattr(self, "_scene_content_dialog", None) is dlg:
                self._scene_content_dialog = None
            _dismiss_scene_window()

        # ready=False: the bridge reports "still building" instead of timing out
        # while the (large) editor body is created on the next Tk tick.
        _bind_scene_early(
            config.SCREEN_STORY_SCENE,
            dlg,
            {"cancel": {"click": _stub_cancel}},
            ready=False,
        )

        scene_ui: dict = {}

        def _build_editor_ui():
            config._RESOURCE_CHANNEL = channel_path or self.channel_path or ""
            channel_key = self._channel_config_key()
            nb_prompt_choices = _prompt_choice_entries(channel_key)
            prompt_row = ttk.Frame(frm)
            prompt_row.pack(fill=tk.X, pady=(0, 6))
            scene_ui["prompt_row"] = prompt_row
            # 场景生成按钮 + 模板下拉（+ 步数 / 集数）放在第 2 行「材料」行里：gen_host 是 frm 的子控件，
            # 下面用 pack(in_=material_row) 放进材料行（Tk 不能换父控件，所以父控件取共同的 frm）。
            gen_host = ttk.Frame(frm)
            scene_ui["gen_host"] = gen_host
            # t266: 没存过 → 故事对话（旧短故事的接班人）；列表里没有它（别的频道）就用列表第一个
            default_prompt_label = config_channel.default_scene_prompt_label([opt[0] for opt in nb_prompt_choices])
            _saved_prompt_label = ""
            _saved_prompt_raw = ""
            for _src in (video_detail, video_detail.get(project_manager.PROJECT_PROFILE_KEY)):
                if isinstance(_src, dict) and (_src.get("scene_prompt_label") or "").strip():
                    _saved_prompt_label = (_src.get("scene_prompt_label") or "").strip()
                    _saved_prompt_raw = _saved_prompt_label  # t266: 旧的短故事 / Step Story 存值要靠它迁成故事对话 + 原来的步数
                    if not any((opt[0] or "").strip() == _saved_prompt_label for opt in nb_prompt_choices):
                        # t447u: 旧名（Step Story、Series . Podcast、Series · Story Only …）→ 现在的中文名；t266: 短故事 → 故事对话
                        _saved_prompt_label = config_channel.canonical_prompt_label(_saved_prompt_label)
                    break
            if config_channel.is_series_direct_label(_saved_prompt_label):
                # 直接生成系列节目已去掉：按这一条的叙事风格回到对应的 Series 选项（没有就 Series · Podcast）
                _want = config_prompt.normalize_story_style(
                    video_detail.get("story_style") or project_manager.LAST_STORY_STYLE or "podcast"
                ) or "podcast"
                _saved_prompt_label = next(
                    (opt[0] for opt in nb_prompt_choices
                     if config_prompt.normalize_story_style(opt[0]) == _want),
                    _saved_prompt_label,
                )
            # t205u: 这一条没存过 → 用默认（t266: 故事对话），不再用频道上次的选择
            if _saved_prompt_label in [opt[0] for opt in nb_prompt_choices]:
                default_prompt_label = _saved_prompt_label
            prompt_combo_var = tk.StringVar(value=default_prompt_label)
            prompt_combo = ttk.Combobox(
                gen_host,
                textvariable=prompt_combo_var,
                values=[opt[0] for opt in nb_prompt_choices],
                state="readonly" if nb_prompt_choices else "disabled",
                # t266: 叙事方式下拉缩到原来的一半（28 → 14），给后面的控件让地方；别的频道标签长（英文名），按需要放宽到不截断
                width=config_channel.prompt_combo_width([opt[0] for opt in nb_prompt_choices]),
            )
            prompt_combo.pack(side=tk.LEFT, padx=(0, 8))
            gen_row = gen_row_mod.GenRow(gen_host)  # t268: 这一行的顺序登记处
            scene_ui["gen_row"] = gen_row
            gen_row.add(prompt_combo, "combo", padx=(0, 8))
            # 故事对话（t266: 已并入短故事）：步数 0 = 按故事需要规划场景，1–6 = 固定场景数；共 N 集（每次生成都是全部集）。
            step_count_var = tk.StringVar(value=str(config_channel.STORY_STEPS_DEFAULT))
            step_frm = ttk.Frame(gen_host)
            step_lbl = ttk.Label(step_frm, text="步数")
            step_lbl.pack(side=tk.LEFT, padx=(0, 2))
            step_count_combo = ttk.Combobox(
                step_frm,
                textvariable=step_count_var,
                values=[str(i) for i in config_channel.STORY_STEPS_CHOICES],
                state="readonly",
                width=3,
            )
            step_count_combo.pack(side=tk.LEFT)
            # t273: PDF 一页一个场景时，步数（1–6 固定场景数）不用：下拉灰掉。
            # t277: 步数和「共 N 集」之间不放任何说明；「步数不用」写在材料行下面那一行提示里。
            _material_is_pdf = [False]
            gen_row.add(step_frm, "step", padx=(0, 8))
            series_total_var = tk.StringVar(value="1")  # t436u: 共 1 集 = 不分集；共 N 集 = 一次生成全部 N 集
            series_frm = ttk.Frame(gen_host)
            ttk.Label(series_frm, text="共").pack(side=tk.LEFT, padx=(0, 2))
            series_total_combo = ttk.Combobox(
                series_frm,
                textvariable=series_total_var,
                values=[str(i) for i in range(1, config_channel.SERIES_DIRECT_MAX_EPISODES + 1)],
                state="readonly",
                width=3,
            )
            series_total_combo.pack(side=tk.LEFT)
            ttk.Label(series_frm, text="集").pack(side=tk.LEFT, padx=(2, 0))
            gen_row.add(series_frm, "series", padx=(0, 8))
            # t266: 不再有分集重新生成（复选框 + 第 k 集下拉已删）：每次生成都是全部集。

            def _int_of(var, default: int) -> int:
                try:
                    return int((var.get() or "").strip())
                except (TypeError, ValueError):
                    return default

            _step_kind_of = gen_row_mod.step_kind  # t268: 搬到 gui/dl/gen_row.py（测试要用）

            # 步数下拉三用：故事对话 = 几场（默认 0 = 自由规划）、FlyLink 固定步数故事 = 几场（默认 4）、图片分解 = 取第几步（默认 1）；各自记住自己的值。
            # t266: 故事对话的步数存在 scene_steps_dialogue；旧的 scene_steps 只给旧的短故事 / Step Story 存值迁移（原来是几步还是几步）
            # 和 FlyLink 的固定步数故事用。旧的故事对话项目里残留的 scene_steps（那时步数框不显示）不会变成固定场景数。
            _saved_steps = ""
            _saved_steps_dialogue = ""
            for _src in (video_detail, video_detail.get(project_manager.PROJECT_PROFILE_KEY)):
                if not isinstance(_src, dict):
                    continue
                if not _saved_steps and str(_src.get("scene_steps") or "").strip().isdigit():
                    _saved_steps = str(_src.get("scene_steps")).strip()
                if not _saved_steps_dialogue and str(_src.get("scene_steps_dialogue") if _src.get("scene_steps_dialogue") is not None else "").strip().isdigit():
                    _saved_steps_dialogue = str(_src.get("scene_steps_dialogue")).strip()
            _dlg_steps = _saved_steps_dialogue
            if not _dlg_steps and config_channel.legacy_story_steps(_saved_prompt_raw):
                _dlg_steps = _saved_steps or str(config_channel.legacy_story_steps(_saved_prompt_raw))
            _step_memory = {
                "dialogue": _dlg_steps or str(config_channel.STORY_STEPS_DEFAULT),
                "fixed": _saved_steps or str(config_channel.STEP_STORY_DEFAULT),
                "image": "1",
            }
            _step_values = {
                "dialogue": [str(i) for i in config_channel.STORY_STEPS_CHOICES],
                "fixed": [str(i) for i in range(config_channel.STEP_STORY_MIN, config_channel.STEP_STORY_MAX + 1)],
                "image": [str(i) for i in range(config_channel.STEP_STORY_MIN, config_channel.STEP_STORY_MAX + 1)],
            }
            step_count_var.set(_step_memory["dialogue"])
            _step_kind = [None]

            def _pdf_mode_now() -> str:
                """t275: 这一条的 PDF 用法（上一次问用户选的；没选过 = 一页一个场景）：page / text。"""
                return pdf_mode_mod.remembered_mode(video_detail)

            def _steps_ignored_now() -> bool:
                """t273 / t275: 材料选 PDF 且用法是「一页一个场景」时，故事对话的步数不用（场数 = 选中的页数）。
                「把 PDF 当文字内容」和别的材料照旧用步数。"""
                return (
                    bool(_material_is_pdf[0]) and _pdf_mode_now() == pdf_mode_mod.MODE_PAGE
                    and _step_kind_of((prompt_combo_var.get() or "").strip()) == "dialogue"
                )

            def _sync_steps_for_pdf(*_a):
                off = _steps_ignored_now()
                step_count_combo.configure(state="disabled" if off else "readonly")
                _hint_sync = scene_ui.get("sync_material_hint")  # t277: 提示行跟着叙事方式 / PDF 用法变
                if callable(_hint_sync):
                    _hint_sync()

            def _sync_episode_enable(*_a):
                # t266: 故事对话固定 N 场（步数 1–6）= 一个故事，不分集：共 N 集不可选（生成按 1 集）；步数 0 = 共 N 集照常有效
                sel = (prompt_combo_var.get() or "").strip()
                fixed = bool(config_channel.fixed_story_steps(
                    sel, {"steps": 0 if _steps_ignored_now() else _int_of(step_count_var, 0)}))
                series_total_combo.configure(state="disabled" if fixed else "readonly")

            def _sync_dynamic_prompt_widgets(*_a):
                sel = (prompt_combo_var.get() or "").strip()
                kind = _step_kind_of(sel)
                if kind != _step_kind[0]:
                    if _step_kind[0] is not None:
                        _step_memory[_step_kind[0]] = step_count_var.get() or _step_memory[_step_kind[0]]
                    if kind is not None:
                        step_count_combo.configure(values=_step_values[kind])
                        step_count_var.set(_step_memory[kind])
                    _step_kind[0] = kind
                if kind is not None:
                    # 故事对话 / 固定步数故事：几场；图片分解：取图里的第几步
                    step_lbl.configure(text="第几步" if kind == "image" else "步数")
                # t268: 这一行的顺序只由 GenRow 定（下拉 → 步数 → 共 N 集 → 分隔线 → 按钮），切叙事方式不会再让「共 N 集」跳位置
                # t436u: 共 N 集对所有场景提示词都有效（以前只给 Series）
                for _k, _on in gen_row_mod.visible_parts(sel).items():
                    gen_row.show(_k, _on)
                from utility import cast_preset as _cast_dyn  # t272: 「动态生成人物」只给播客 / 故事对话 / 故事表演
                _dyn_sync = scene_ui.get("sync_dynamic_chk")  # t274: 勾选框现在在第 3 行（人物栏右边），不在这一行
                if callable(_dyn_sync):
                    _dyn_sync(bool(_cast_dyn.mode_for_label(sel)))
                gen_row.relayout()
                _sync_steps_for_pdf()
                _sync_episode_enable()

            prompt_combo_var.trace_add("write", _sync_dynamic_prompt_widgets)
            step_count_var.trace_add("write", _sync_episode_enable)
            _sync_dynamic_prompt_widgets()

            def _commit_prompt_label(_e=None):
                lbl = (prompt_combo_var.get() or "").strip()
                if lbl:
                    project_manager.channel_pref_set(channel_key, scene_prompt_label=lbl)  # t224u
                if not lbl or video_detail.get("scene_prompt_label") == lbl:
                    return
                video_detail["scene_prompt_label"] = lbl
                pp = video_detail.get(project_manager.PROJECT_PROFILE_KEY)
                if isinstance(pp, dict):
                    pp["scene_prompt_label"] = lbl
                try:
                    persist(video_detail, parent=dlg)
                except Exception:
                    pass

            prompt_combo.bind("<<ComboboxSelected>>", _commit_prompt_label, add="+")

            def _commit_steps(_e=None):
                # t205u: 只记故事对话 / 固定步数故事的步数（图片分解的“第几步”不存）
                # t266: 故事对话存 scene_steps_dialogue（0 也存）；固定步数故事仍存 scene_steps
                kind = _step_kind_of((prompt_combo_var.get() or "").strip())
                if kind not in ("dialogue", "fixed"):
                    return
                key = "scene_steps_dialogue" if kind == "dialogue" else "scene_steps"
                v = (step_count_var.get() or "").strip()
                _cur = video_detail.get(key)
                if not v.isdigit() or (_cur is not None and str(_cur) == v):
                    return
                video_detail[key] = int(v)
                pp = video_detail.get(project_manager.PROJECT_PROFILE_KEY)
                if isinstance(pp, dict):
                    pp[key] = int(v)
                try:
                    persist(video_detail, parent=dlg)
                except Exception:
                    pass

            step_count_combo.bind("<<ComboboxSelected>>", _commit_steps, add="+")
            action_bar = ttk.Frame(prompt_row)
            action_bar.pack(side=tk.LEFT, fill=tk.X, expand=not embedded, padx=(12, 0))
            scene_ui["action_bar"] = action_bar

            material_var = tk.StringVar(value="analyzed")
            pdf_layout_var = tk.StringVar(value="ai")
            pdf_source_cache = {"path": "", "text": "", "pages": 0, "has_text": False, "range": None, "error": ""}
            material_row = ttk.Frame(frm)
            material_row.pack(fill=tk.X, pady=(0, 6))
            # t277: 材料行下面一行小字提示：跟着选中的东西变（PDF / 分析报告 / 图片 / 音视频 / 文字稿 / 没选），量字宽放进一行
            material_hint_var = tk.StringVar(value="")
            material_hint_lbl = ttk.Label(
                frm, textvariable=material_hint_var, font=("TkDefaultFont", 8), foreground="gray30", anchor="w"
            )
            material_hint_lbl.pack(fill=tk.X, pady=(0, 2))
            scene_ui["material_hint_lbl"] = material_hint_lbl
            btn_analyzed = tk.Button(
                material_row,
                text="分析报告",
                width=8,
                relief=tk.SUNKEN,
                bd=1,
            )
            btn_analyzed.pack(side=tk.LEFT, padx=(0, 4))
            # PDF / 图片 / 媒体 三个按钮合并成一个「材料」区（下面的列表），拖进来的文件按类型分流。
            btn_materials = tk.Button(
                material_row,
                text="材料",
                relief=tk.RAISED,
                bd=1,
            )
            btn_materials.pack(side=tk.LEFT, padx=(0, 8))
            slide_info_var = None
            drop_ctx = getattr(dlg, "_summary_drop_ctx", None)
            if isinstance(drop_ctx, dict):
                slide_info_var = drop_ctx.get("feature_media_var")
            scene_count_var = slide_info_var if slide_info_var is not None else tk.StringVar(value="")
            scene_count_lbl = ttk.Label(material_row, textvariable=scene_count_var)
            scene_count_lbl.pack(side=tk.LEFT, padx=(4, 4))
            ttk.Separator(material_row, orient="vertical").pack(side=tk.LEFT, fill=tk.Y, padx=8)
            gen_host.pack(in_=material_row, side=tk.LEFT, padx=(4, 0))
            gen_host.lift(material_row)  # 子控件叠在材料行上面才看得见
            smart_slot = ttk.Frame(material_row)
            smart_slot.pack(side=tk.LEFT, padx=(4, 0))
            scene_ui["smart_slot"] = smart_slot
            # t268: 这一行放不下（窗口窄）时，让状态文字（PDF · 图片 0 · 无媒体）自己换行变窄，不把按钮挤出窗口
            _fit_job = {"id": None}

            def _fit_status(_e=None):
                def _go():
                    _fit_job["id"] = None
                    gen_row_mod.fit_status_label(material_row, scene_count_lbl)

                if _fit_job["id"] is None:
                    try:
                        _fit_job["id"] = material_row.after_idle(_go)
                    except tk.TclError:
                        pass

            material_row.bind("<Configure>", _fit_status, add="+")
            gen_host.bind("<Configure>", _fit_status, add="+")
            pdf_layout_combo = ttk.Combobox(
                material_row,
                state="readonly",
                width=28,
                values=["由 AI 判断场数", "每一页一个场景"],
            )
            pdf_layout_combo.set("每一页一个场景")

            material_preview = scrolledtext.ScrolledText(
                frm, wrap=tk.WORD, width=100, height=10, font=("Arial", 10)
            )
            material_preview.pack(fill=tk.X, expand=False, pady=(0, 8))

            def _copy_slide_pdf():
                slide = (_find_gen_video_slide_for_row(video_detail) or "").strip()
                if slide:
                    try:  # t267: 选了页范围就拷只含这几页的 PDF
                        slide = pdf_range.effective_pdf(video_detail, slide)
                    except pdf_range.PdfRangeError as exc:
                        messagebox.showwarning("PDF", f"页范围用不了，没有复制：\n{exc}", parent=dlg)
                        return
                if _copy_file_to_clipboard_hdrop(dlg, slide):
                    show_auto_close_popup(
                        dlg,
                        "已复制",
                        f"PDF 已复制到剪贴板，可以粘贴到 AI 工具：\n{os.path.basename(slide)}",
                    )

            _analyzed_edit = {"text": None, "reload": False}

            def _analyzed_widget_text() -> str:
                raw = (material_preview.get("1.0", "end-1c") or "").strip()
                if raw == "（这一条没有分析报告）":
                    return ""
                hint = "双击这里，把分析报告拷到剪贴板。"
                if raw.endswith(hint):
                    raw = raw[: -len(hint)].strip()
                return raw

            def _read_analyzed_draft():
                """分析报告正在显示时返回编辑区文字；正在看 PDF 或媒体时返回切走前记下的草稿。"""
                if material_var.get() != "analyzed":
                    return _analyzed_edit["text"]
                return _analyzed_widget_text()

            if embedded and isinstance(drop_ctx, dict):
                drop_ctx["read_analyzed_draft"] = _read_analyzed_draft

                def _reload_analyzed_draft():
                    _analyzed_edit["text"] = None
                    _analyzed_edit["reload"] = True

                drop_ctx["reload_analyzed_draft"] = _reload_analyzed_draft

            def _copy_analyzed_text():
                text = _analyzed_widget_text()
                if not text and material_var.get() != "analyzed":
                    text = analyzed_content_text(
                        video_detail.get("analyzed_content"),
                        video_detail.get("language") or "",
                    )
                if not text.strip():
                    show_auto_close_popup(dlg, "分析报告", "这一条没有分析报告。")
                    return
                _copy_text_to_clipboard(dlg, text)
                show_auto_close_popup(dlg, "已复制", "分析报告已拷到剪贴板。")

            def _on_material_preview_double(_event=None):
                if material_var.get() == "image":
                    if (_find_gen_video_webp_for_row(video_detail) or "").strip():
                        _open_cover_image_for_row(dlg, video_detail)
                    else:
                        _pick_cover_image()
                    return "break"
                if material_var.get() == "pdf":
                    _copy_slide_pdf()
                elif material_var.get() == "media":
                    media_path = _find_item_media_file(video_detail)
                    if not media_path:
                        show_auto_close_popup(dlg, "媒体", "这一条还没有音频或视频。")
                    else:
                        target = media_path
                        transcript_path = _find_item_transcript_file(video_detail)
                        if transcript_path:
                            from utility import media_transcript

                            choice = media_transcript.ask_copy_choice(
                                dlg, os.path.basename(media_path), os.path.basename(transcript_path)
                            )
                            if not choice:
                                return "break"
                            if choice == "transcript":
                                target = transcript_path
                        if _copy_file_to_clipboard_hdrop(dlg, target):
                            show_auto_close_popup(
                                dlg,
                                "已复制",
                                f"文件已拷到剪贴板，可以粘贴到别处：\n{os.path.basename(target)}",
                            )
                else:
                    _copy_analyzed_text()
                return "break"

            material_preview.bind("<Double-Button-1>", _on_material_preview_double)

            def _on_material_preview_key(_event=None):
                if material_var.get() in ("pdf", "media", "image"):
                    return "break"

            material_preview.bind("<Key>", _on_material_preview_key)

            def _pdf_layout_mode() -> str:
                shown = (pdf_layout_combo.get() or "").strip()
                return "page" if shown.startswith("每一页") else "ai"

            def _remember_pdf_source(path: str | None = None) -> dict:
                """场景生成用的 PDF 说明（文件名 + 页数）。t267: 选了页范围时说的是「只含选中页」的那一份：页数 = 选中的页数。
                截不出来时 text 为空、error 写原因（场景生成会提示，不退回整份）。"""
                slide = (path if path is not None else _find_gen_video_slide_for_row(video_detail) or "").strip()
                start, end, total = pdf_range.get_range(video_detail, slide) if slide else (1, 0, 0)
                if slide and slide == pdf_source_cache["path"] and pdf_source_cache.get("range") == (start, end):
                    return pdf_source_cache
                text, pages, has_text, error = "", 0, False, ""
                if slide:
                    try:
                        text, pages, has_text = _pdf_pages_as_scene_source(pdf_range.effective_pdf(video_detail, slide))
                        if text and pdf_range.is_partial(start, end, total):
                            text += (
                                f"\nThis file holds only pages {start}-{end} of the original {total}-page PDF; "
                                "treat these pages as the whole material."
                            )
                    except pdf_range.PdfRangeError as exc:
                        error = str(exc)
                pdf_source_cache["path"] = slide
                pdf_source_cache["text"] = text
                pdf_source_cache["pages"] = pages
                pdf_source_cache["has_text"] = has_text
                pdf_source_cache["range"] = (start, end)
                pdf_source_cache["error"] = error
                return pdf_source_cache

            def _fill_material_preview():
                slide = (_find_gen_video_slide_for_row(video_detail) or "").strip()
                on_pdf = material_var.get() == "pdf"
                if not _analyzed_edit["reload"]:
                    current = (material_preview.get("1.0", "end-1c") or "").strip()
                    pdfish = (
                        "双击这里，把这份 PDF" in current
                        or current.startswith("还没有图文 PDF")
                        or current.startswith("音频：")
                        or current.startswith("视频：")
                        or current.startswith("还没有媒体")
                        or current.startswith("封面图片：")
                        or current.startswith("还没有封面图片")
                    )
                    if current and not pdfish:
                        kept = current
                        if kept == "（这一条没有分析报告）":
                            kept = ""
                        hint = "双击这里，把分析报告拷到剪贴板。"
                        if kept.endswith(hint):
                            kept = kept[: -len(hint)].strip()
                        _analyzed_edit["text"] = kept
                _analyzed_edit["reload"] = False
                material_preview.configure(state=tk.NORMAL)
                material_preview.delete("1.0", tk.END)
                if material_var.get() in ("pdf", "image", "media"):
                    _show_materials(True)
                    materials_panel.refresh(material_var.get())
                    return
                _show_materials(False)
                if on_pdf and slide:
                    cached = _remember_pdf_source(slide)
                    pages = int(cached.get("pages") or 0)
                    material_preview.insert(
                        "1.0",
                        f"{os.path.basename(slide)}\n"
                        f"{pdf_range.label(*pdf_range.get_range(video_detail, slide)) or f'共 {pages} 页'}\n\n"
                        "双击这里，把这份 PDF 拷到剪贴板。\n"
                        "双击上面的 PDF 按钮，可以从下载文件夹换一份 PDF，或按顺序把图片合成 PDF。",
                    )
                elif on_pdf:
                    material_preview.insert(
                        "1.0",
                        "还没有图文 PDF。\n\n"
                        "双击上面的 PDF 按钮，从下载文件夹选择一份 PDF，"
                        "或按点击顺序选择图片，合成一份 PDF。",
                    )
                elif material_var.get() == "image":
                    img = (_find_gen_video_webp_for_row(video_detail) or "").strip()
                    if img:
                        material_preview.insert(
                            "1.0",
                            f"封面图片：{os.path.basename(img)}\n{img}\n\n"
                            "双击这里，打开这张图片。\n"
                            "双击上面的图片按钮，可以换一张图片。",
                        )
                    else:
                        material_preview.insert(
                            "1.0",
                            "还没有封面图片。\n\n双击上面的「（没有图片）」按钮，选一张图片挂到这一条。",
                        )
                elif material_var.get() == "media":
                    media_path = _find_item_media_file(video_detail)
                    kind = _media_kind_for_path(media_path)
                    transcript_path = _find_item_transcript_file(video_detail)
                    transcript_line = (
                        f"文字稿：{os.path.basename(transcript_path)}\n" if transcript_path else ""
                    )
                    if media_path and kind == "audio":
                        material_preview.insert(
                            "1.0",
                            f"音频：{os.path.basename(media_path)}\n{transcript_line}\n"
                            "双击这里，把这个音频文件拷到剪贴板。\n"
                            "再拖一个音频或 mp4 进来，会换掉这一个。",
                        )
                    elif media_path and kind == "video":
                        material_preview.insert(
                            "1.0",
                            f"视频：{os.path.basename(media_path)}\n{transcript_line}\n"
                            "双击这里，把这个视频文件拷到剪贴板。\n"
                            "再拖一个音频或 mp4 进来，会换掉这一个。",
                        )
                    else:
                        material_preview.insert(
                            "1.0",
                            "还没有媒体。\n\n"
                            "把音频（mp3、wav、m4a 等）或 mp4 拖到这里。"
                            "一条只保留一个媒体文件，新的会换掉原来的。",
                        )
                else:
                    if _analyzed_edit["text"] is not None:
                        text = _analyzed_edit["text"]
                    else:
                        text = analyzed_content_text(
                            video_detail.get("analyzed_content"),
                            video_detail.get("language") or "",
                        )
                    body, removed = _strip_markdown_embedded_images(text)
                    if removed and _analyzed_edit["text"] is None:
                        video_detail["analyzed_content"] = body
                        _analyzed_edit["text"] = body
                        try:
                            persist(video_detail, parent=dlg)
                        except Exception:
                            pass
                    if body:
                        material_preview.insert("1.0", body)

            def _pdf_button_caption() -> str:
                slide = (_find_gen_video_slide_for_row(video_detail) or "").strip()
                if not slide:
                    return "（没有 PDF）"
                return os.path.basename(slide)

            def _image_button_caption() -> str:
                img = (_find_gen_video_webp_for_row(video_detail) or "").strip()
                if not img:
                    return "（没有图片）"
                name = os.path.basename(img)
                return name if len(name) <= 22 else name[:21] + "…"

            def _media_button_caption() -> str:
                media_path = _find_item_media_file(video_detail)
                if not media_path:
                    return "媒体"
                name = os.path.basename(media_path)
                if len(name) > 22:
                    name = name[:21] + "…"
                return name

            def _paint_material_buttons():
                mode = material_var.get()
                btn_analyzed.configure(
                    relief=tk.SUNKEN if mode == "analyzed" else tk.RAISED,
                    bg="#d7e6f8" if mode == "analyzed" else "#f3f3f3",
                )
                in_materials = mode in ("pdf", "image", "media")
                if in_materials:
                    _last_material[0] = mode
                btn_materials.configure(
                    text=_materials_button_caption(),
                    state=tk.NORMAL,
                    relief=tk.SUNKEN if in_materials else tk.RAISED,
                    bg="#d7e6f8" if in_materials else "#f3f3f3",
                )

            def _import_slide_pdf(pdf_path: str) -> None:
                temp_made = os.path.basename(pdf_path).startswith("aicomposer_slide_")
                try:
                    _text, page_count, _has_text = _pdf_pages_as_scene_source(pdf_path)
                    if page_count <= 0:
                        messagebox.showwarning("PDF", "这份 PDF 没有页面。", parent=dlg)
                        return
                    try:
                        gen_dir = getattr(config, "INPUT_MEDIA_GEN_VIDEO_PATH", "") or ""
                        if not gen_dir:
                            raise OSError("没有 gen_video 目录")
                        os.makedirs(gen_dir, exist_ok=True)
                        from utility.program_media import append_program_media, unique_dest_path

                        dest = unique_dest_path(
                            gen_dir, _gen_video_slide_pdf_dest_filename(video_detail)
                        )
                        safe_copy_overwrite(pdf_path, dest)
                        append_program_media(video_detail, "slides", os.path.abspath(dest))
                        pdf_range.forget(video_detail, os.path.abspath(dest))  # t267: 新 PDF 一律从第 1 页到最后一页
                    except Exception as exc:
                        messagebox.showerror("PDF", f"无法保存这份 PDF：\n{exc}", parent=dlg)
                        return
                    pdf_source_cache["path"] = ""
                    material_var.set("pdf")
                    _sync_material_widgets()
                    drop_ctx = getattr(dlg, "_summary_drop_ctx", None)
                    refresh_media = (
                        drop_ctx.get("refresh_feature_media_row")
                        if isinstance(drop_ctx, dict)
                        else None
                    )
                    if callable(refresh_media):
                        refresh_media()
                    persist(video_detail, parent=dlg)
                    note = f"这份 PDF 已挂到这一条（{page_count} 页，默认用整份；PDF 行右边可以选开始页 / 结束页）。"
                    if config_channel.is_series_label(prompt_combo_var.get() or ""):
                        note += "\n\n系列提示词可以在材料旁边选择：每一页一个场景，或由 AI 判断场数。"
                    show_auto_close_popup(dlg, "PDF", note)
                finally:
                    if temp_made and pdf_path and os.path.isfile(pdf_path):
                        try:
                            os.remove(pdf_path)
                        except OSError:
                            pass

            scene_ui["import_slide_pdf"] = _import_slide_pdf

            def _import_analyzed_text_file(text_path: str) -> None:
                try:
                    text = (_read_plain_text_file(text_path) or "").strip()
                except OSError as exc:
                    messagebox.showerror("文本", f"读不了这个文件：\n{exc}", parent=dlg)
                    return
                if not text:
                    messagebox.showwarning("文本", "这个文件是空的。", parent=dlg)
                    return
                ext = os.path.splitext(text_path)[1].lower()
                removed = 0
                if ext in (".md", ".markdown"):
                    text, removed = _strip_markdown_embedded_images(text)
                    if not text:
                        messagebox.showwarning("文本", "去掉嵌入图片之后，这个文件没有正文了。", parent=dlg)
                        return
                video_detail["analyzed_content"] = text
                _analyzed_edit["text"] = text
                _analyzed_edit["reload"] = True
                material_var.set("analyzed")
                _sync_material_widgets()
                persist(video_detail, parent=dlg)
                note = f"已用这个文件替换分析报告：\n{os.path.basename(text_path)}"
                if removed:
                    note += f"\n\n嵌入图片已去掉（{removed} 处），没有写进分析报告。"
                show_auto_close_popup(dlg, "分析报告", note)

            def _import_item_media(src_path: str) -> None:
                kind = _media_kind_for_path(src_path)
                if not kind:
                    return
                channel_dir = (self.channel_path or "").strip()
                if not channel_dir:
                    messagebox.showerror("媒体", "没有频道目录，不能保存这个文件。", parent=dlg)
                    return
                dest_dir = os.path.join(channel_dir, "Download", "media")
                try:
                    os.makedirs(dest_dir, exist_ok=True)
                    stem, ext = os.path.splitext(os.path.basename(src_path))
                    from utility.file_util import make_safe_file_name

                    row_id = (video_detail.get("id") or "item").strip() or "item"
                    safe_stem = make_safe_file_name(stem, title_length=48)
                    dest = os.path.join(dest_dir, f"{row_id}_{safe_stem}{ext.lower()}")
                    if not safe_copy_overwrite(src_path, dest):
                        raise OSError("复制失败")
                    dest = os.path.abspath(dest)
                    old = (video_detail.get(STORY_MEDIA_KEY) or "").strip()
                    video_detail[STORY_MEDIA_KEY] = dest
                    # 换了媒体，原来的文字稿就对不上了：同一个文件夹里的删掉，记录清掉。
                    old_transcript = (video_detail.pop(STORY_TRANSCRIPT_KEY, "") or "").strip()
                    stale = [p for p in (old_transcript, os.path.splitext(old)[0] + ".txt" if old else "") if p]
                    new_transcript = os.path.splitext(dest)[0] + ".txt"
                    for cand in stale:
                        t_abs = os.path.abspath(cand)
                        if os.path.normcase(t_abs) == os.path.normcase(new_transcript):
                            continue  # 同名媒体重新拖进来，文字稿留着
                        if not os.path.isfile(t_abs):
                            continue
                        if os.path.normcase(os.path.dirname(t_abs)) == os.path.normcase(os.path.abspath(dest_dir)):
                            try:
                                os.remove(t_abs)
                            except OSError:
                                pass
                    if os.path.isfile(new_transcript):
                        video_detail[STORY_TRANSCRIPT_KEY] = os.path.abspath(new_transcript)
                    if old:
                        old_abs = os.path.abspath(old)
                        same_dir = os.path.normcase(os.path.dirname(old_abs)) == os.path.normcase(
                            os.path.abspath(dest_dir)
                        )
                        if same_dir and os.path.normcase(old_abs) != os.path.normcase(dest) and os.path.isfile(old_abs):
                            try:
                                os.remove(old_abs)
                            except OSError:
                                pass
                except Exception as exc:
                    messagebox.showerror("媒体", f"无法保存这个文件：\n{exc}", parent=dlg)
                    return
                material_var.set("media")
                _sync_material_widgets()
                persist(video_detail, parent=dlg)
                kind_name = "音频" if kind == "audio" else "视频"
                show_auto_close_popup(
                    dlg,
                    "媒体",
                    f"这条的{kind_name}已换成：\n{os.path.basename(dest)}",
                )
                if not _find_item_transcript_file(video_detail):
                    _offer_item_transcript(dest, dest_dir)

            def _offer_item_transcript(media_path: str, dest_dir: str) -> None:
                """问用户要不要把这段声音转成带时间戳、带说话人的文字稿；要的话转好存在媒体旁边，记进这一行。"""
                if not messagebox.askyesno(
                    "转录",
                    "要不要把这段声音转成文字稿？\n\n"
                    "文字稿每一句前面有时间戳，并标出是谁在说话。\n"
                    "转好的文字稿存在媒体文件旁边，建项目时会跟媒体一起拷进项目。",
                    parent=dlg,
                ):
                    return
                _run_item_transcript(media_path, dest_dir)

            def _run_item_transcript(media_path: str, dest_dir: str) -> bool:
                """转录并记进这一行。成功返回 True；取消或失败返回 False。"""
                from utility import media_transcript

                downloader = getattr(self, "downloader", None)
                pid = str(getattr(downloader, "pid", "") or getattr(self, "pid", "") or "")
                language = str(
                    video_detail.get("speech_language")
                    or getattr(downloader, "language", "")
                    or getattr(self, "language", "")
                    or "zh"
                )
                path, error = media_transcript.transcribe_with_progress_dialog(
                    dlg, media_path, pid=pid, language=language, out_dir=dest_dir
                )
                if error == "cancelled":
                    show_auto_close_popup(dlg, "转录", "已取消，这一条没有文字稿。")
                    return False
                if error:
                    messagebox.showerror("转录", error, parent=dlg)
                    return False
                video_detail[STORY_TRANSCRIPT_KEY] = os.path.abspath(path)
                _sync_material_widgets()
                persist(video_detail, parent=dlg)
                show_auto_close_popup(
                    dlg,
                    "转录",
                    f"文字稿已存好，和媒体在同一个文件夹：\n{os.path.abspath(path)}",
                )
                return True

            def _transcript_beside(media_path: str) -> tuple[str, str]:
                """这一份媒体自己的文字稿。拖进来的用这条记下的稿；语音/视频概览用它旁边的同名 .txt。"""
                if not media_path or not os.path.isfile(media_path):
                    return "", ""
                story = _find_item_media_file(video_detail)
                if story and os.path.normcase(os.path.abspath(story)) == os.path.normcase(os.path.abspath(media_path)):
                    return _item_transcript_text(video_detail)
                guess = os.path.splitext(os.path.abspath(media_path))[0] + ".txt"
                if os.path.isfile(guess):
                    try:
                        text = (_read_plain_text_file(guess) or "").strip()
                    except OSError:
                        text = ""
                    if text:
                        return os.path.abspath(guess), text
                return "", ""

            def _require_media_transcript(media_path: str) -> bool:
                """场景生成前：没有文字稿就提醒用户必须先转录；已有文字稿就确认是用它还是重新转录。

                返回 True 表示可以接着生成；取消、转录取消或失败返回 False。
                """
                existing, existing_text = _transcript_beside(media_path)
                if existing_text:
                    from utility import media_transcript

                    choice = media_transcript.ask_choice(
                        dlg,
                        "文字稿",
                        "这条媒体已经有文字稿了：\n"
                        f"{os.path.basename(existing)}\n\n"
                        "用现有的文字稿生成场景，还是重新转录一遍？\n"
                        "（重新转录会覆盖现有的文字稿。）",
                        [("use", "用现有文字稿"), ("redo", "重新转录")],
                    )
                    if choice == "use":
                        video_detail[STORY_TRANSCRIPT_KEY] = existing
                        return True
                    if choice == "redo":
                        return _run_item_transcript(
                            media_path, os.path.dirname(os.path.abspath(media_path))
                        )
                    return False
                if not messagebox.askyesno(
                    "需要文字稿",
                    "这条媒体还没有文字稿。\n\n"
                    "媒体的场景一律根据文字稿生成：文字稿里有每一句的精确时间和说话的人，"
                    "场景的起止时间和人物转换才准。\n\n"
                    "现在就去转录吗？转好以后会接着生成场景。",
                    parent=dlg,
                ):
                    return False
                return _run_item_transcript(media_path, os.path.dirname(os.path.abspath(media_path)))

            scene_ui["import_analyzed_text_file"] = _import_analyzed_text_file
            scene_ui["import_item_media"] = _import_item_media
            scene_ui["require_media_transcript"] = _require_media_transcript

            # ---- 合并后的「材料」区：PDF、全部图片、音频/视频、文字稿一个列表（gui/dl/materials_panel.py）----
            from gui.dl.materials_panel import MaterialsPanel, ROW_H

            _last_material = [None]

            def _open_path(path: str) -> None:
                from gui.dl.materials_panel import open_with_default_app

                why = open_with_default_app(path)  # t206u: 文件不在 / 打不开时一句话提示
                if why:
                    messagebox.showerror("打开", why, parent=dlg)

            def _material_images() -> list:
                project_manager.ensure_cover_newest_first(video_detail)  # t128u: 旧数据一次性改成最新在前
                imgs = project_manager.get_cover_images(video_detail)
                if not imgs:
                    one = (_find_gen_video_webp_for_row(video_detail) or "").strip()
                    if one and os.path.isfile(one):
                        imgs = [one]
                return imgs

            def _default_material_mode() -> str:
                if _find_item_media_file(video_detail):
                    return "media"
                if (_find_gen_video_slide_for_row(video_detail) or "").strip():
                    return "pdf"
                if _material_images():
                    return "image"
                return "media"

            def _material_entries() -> list:
                out = []
                from utility.program_media import list_existing_program_media

                slides = list_existing_program_media(video_detail, "slides")
                if not slides:
                    one = (_find_gen_video_slide_for_row(video_detail) or "").strip()
                    if one and os.path.isfile(one):
                        slides = [one]
                if slides:
                    for i, slide in enumerate(slides, 1):
                        # t267: 每份 PDF 一个页范围（开始页 / 结束页），默认整份；行文字写「共 N 页 · 第 a–b 页」
                        pstart, pend, pages = pdf_range.get_range(video_detail, slide)
                        label = f"PDF {i}/{len(slides)}" if len(slides) > 1 else "PDF"
                        suffix = " · 当前（最新）" if len(slides) > 1 and i == 1 else ""
                        detail = (pdf_range.label(pstart, pend, pages) or "（打不开这份 PDF）") + suffix
                        out.append({"kind": "pdf", "path": slide, "select": "pdf", "analyze": True,
                                    "title": f"{label}：{os.path.basename(slide)}", "detail": detail,
                                    "pages": pages, "page_start": pstart, "page_end": pend, "suffix": suffix})
                else:
                    out.append({"kind": "pdf", "path": "", "select": "", "placeholder": True,
                                "tile": "无 PDF", "title": "（没有 PDF）",
                                "detail": "双击：从下载文件夹选一份 PDF，或按点击顺序把图片合成 PDF"})
                imgs = _material_images()
                for i, path in enumerate(imgs, 1):
                    out.append({"kind": "image", "path": path, "select": "image",
                                "title": f"图片 {i}/{len(imgs)}：{os.path.basename(path)}",
                                "detail": "封面（第一张）" if i == 1 else ""})
                if not imgs:
                    out.append({"kind": "image", "path": "", "select": "", "placeholder": True,
                                "tile": "无图片", "title": "（没有图片）", "detail": "双击：选一张图片挂到这一条"})
                media_path = _find_item_media_file(video_detail)
                mkind = _media_kind_for_path(media_path) if media_path else ""
                have = (mkind or "video") if media_path else ""
                for slot, label in (("audio", "音频"), ("video", "视频")):
                    if have == slot:
                        out.append({"kind": slot, "path": media_path, "select": "media",
                                    "title": f"{label}：{os.path.basename(media_path)}",
                                    "detail": "▶ 播放。再拖一个音频或 mp4 进来，会换掉这一个。"})
                    else:
                        out.append({"kind": slot, "path": "", "select": "", "placeholder": True,
                                    "tile": f"无{label}", "title": f"（没有{label}）",
                                    "detail": "双击：选一个音频或 mp4"})
                transcript_path = _find_item_transcript_file(video_detail)
                if transcript_path:
                    _tp, ttext = _item_transcript_text(video_detail)
                    n_lines = len([x for x in (ttext or "").splitlines() if x.strip()])
                    out.append({"kind": "transcript", "path": transcript_path, "select": "media", "analyze": True,
                                "title": f"文字稿：{os.path.basename(transcript_path)}",
                                "detail": f"{n_lines} 行。双击打开文字稿（右键可拷到剪贴板）"})
                else:
                    out.append({"kind": "transcript", "path": "", "select": "", "placeholder": True,
                                "tile": "无文字稿", "title": "（没有文字稿）",
                                "detail": "双击：现在转录" if media_path else "先加音频或 mp4，才能转录"})
                from utility import story_suno as _story_suno_mod

                suno_audios = _story_suno_mod.suno_audio_files_of(video_detail)
                extra_suno = [
                    sp for sp in suno_audios
                    if not (media_path and os.path.normcase(os.path.abspath(sp)) == os.path.normcase(os.path.abspath(media_path)))
                ]
                for i, spath in enumerate(extra_suno, 1):
                    slabel = f"SUNO 音频 {i}/{len(extra_suno)}" if len(extra_suno) > 1 else "SUNO 音频"
                    out.append({
                        "kind": "audio",
                        "path": spath,
                        "select": "media",
                        "suno_audio": True,
                        "title": f"{slabel}：{os.path.basename(spath)}",
                        "detail": "▶ 播放 · SUNO 生成的音频原材料。双击打开",
                    })
                for overview_kind, overview_label, overview_slot in (
                    ("audio_overview", "语音概览", "audio"),
                    ("video_overview", "视频概览", "video"),
                ):
                    overviews = list_existing_program_media(video_detail, overview_kind)
                    for i, opath in enumerate(overviews, 1):
                        label = f"{overview_label} {i}/{len(overviews)}" if len(overviews) > 1 else overview_label
                        detail = "当前（最新）。双击打开" if i == 1 and len(overviews) > 1 else "双击打开"
                        out.append({
                            "kind": overview_slot,
                            "path": opath,
                            "select": "media",
                            "program_kind": overview_kind,
                            "title": f"{label}：{os.path.basename(opath)}",
                            "detail": detail,
                        })
                return out

            def _offer_rename_now(path: str) -> None:
                """问一次：把故事名称改成文件名吗？任何文件类型都问；同名或自动起的文件名不问。

                只改故事的 title。已有项目的 video_title 不动。
                """
                from gui.dl.materials_panel import rename_offer_stem

                field = scene_ui.get("name_field")  # (StringVar, save_fn) 或 None
                if field:
                    current = (field[0].get() or "").strip()
                else:
                    current = _youtube_row_source_title(video_detail)
                stem = rename_offer_stem(path, current)
                if not stem:
                    return
                if not messagebox.askyesno(
                    "故事名称",
                    f"要把故事名称改成「{stem}」吗？\n\n现在的名称：{current or '（空）'}\n已有项目的名称不会改。",
                    parent=dlg,
                ):
                    return
                video_detail["title"] = stem
                video_detail.pop("video_title", None)
                if field:
                    field[0].set(stem)
                    field[1]()
                else:
                    persist(video_detail, parent=dlg)
                    drop_ctx_t = getattr(dlg, "_summary_drop_ctx", None)
                    refresh_t = drop_ctx_t.get("refresh_title_fields") if isinstance(drop_ctx_t, dict) else None
                    if callable(refresh_t):
                        refresh_t()
                    elif not embedded:
                        try:
                            dlg.title(f"SCENE | {stem[:48]}")
                        except tk.TclError:
                            pass
                if callable(on_title_updated):
                    try:
                        on_title_updated()
                    except Exception:
                        pass

            def _offer_rename(path: str) -> None:
                try:
                    _offer_rename_now(path)
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ 改项目名称失败：{exc}")

            scene_ui["offer_rename"] = _offer_rename

            def _pick_item_media() -> None:
                picked = filedialog.askopenfilename(
                    parent=dlg,
                    title="选择音频或 mp4",
                    filetypes=[
                        ("音频 / 视频", "*.mp3 *.wav *.m4a *.aac *.flac *.ogg *.mp4 *.mov *.mkv *.webm"),
                        ("所有文件", "*.*"),
                    ],
                )
                if picked:
                    _import_item_media(picked)
                    _offer_rename(picked)

            def _material_pick(entry: dict) -> None:
                kind = entry.get("kind") or ""
                if kind == "pdf":
                    picked = ask_download_slide_pdf(dlg)
                    if picked:
                        name_src = picked
                        _import_slide_pdf(picked)
                        _offer_rename(name_src)
                elif kind == "image":
                    _pick_cover_image()
                elif kind in ("audio", "video", "media"):
                    _pick_item_media()
                elif kind == "transcript":
                    media_path = _find_item_media_file(video_detail)
                    if media_path:
                        _run_item_transcript(media_path, os.path.dirname(os.path.abspath(media_path)))

            def _material_copy(entry: dict) -> None:
                if entry.get("placeholder"):
                    _material_pick(entry)
                    return
                kind = entry.get("kind") or ""
                path = entry.get("path") or ""
                if kind == "transcript":
                    path = path if path and os.path.isfile(path) else (_find_item_transcript_file(video_detail) or "")
                    if not path or not os.path.isfile(path):
                        show_auto_close_popup(dlg, "没有文字稿", "这一条还没有文字稿文件。")
                        return
                if kind == "pdf" and path:
                    try:  # t267: 选了页范围就拷只含这几页的 PDF（文件名带 _p起-止）
                        path = pdf_range.effective_pdf(video_detail, path)
                    except pdf_range.PdfRangeError as exc:
                        messagebox.showwarning("PDF", f"页范围用不了，没有复制：\n{exc}", parent=dlg)
                        return
                if path and _copy_file_to_clipboard_hdrop(dlg, path):
                    show_auto_close_popup(
                        dlg, "已复制", f"文件已拷到剪贴板，可以粘贴到别处：\n{os.path.basename(path)}"
                    )

            def _material_double(entry: dict) -> None:
                """t206u: 双击：有文件的行用默认程序打开；没有文件的行照旧（选文件 / 转录）。拷到剪贴板在右键菜单。"""
                if entry.get("placeholder") or not (entry.get("path") or ""):
                    _material_pick(entry)
                    return
                path = entry.get("path") or ""
                if (entry.get("kind") or "") == "transcript" and not os.path.isfile(path):
                    path = _find_item_transcript_file(video_detail) or path
                _open_path(path)

            def _material_select(entry: dict) -> None:
                sel = entry.get("select") or ""
                if sel:
                    _last_material[0] = sel
                    material_var.set(sel)

            def _set_cover_list(paths: list) -> None:
                project_manager.set_cover_images(video_detail, paths)
                video_detail[project_manager.COVER_ORDER_KEY] = True  # 手动顺序，不再自动排
                drop_ctx3 = getattr(dlg, "_summary_drop_ctx", None)
                refresh_media = drop_ctx3.get("refresh_feature_media_row") if isinstance(drop_ctx3, dict) else None
                if callable(refresh_media):
                    try:
                        refresh_media()
                    except Exception:
                        pass
                persist(video_detail, parent=dlg)
                _sync_material_widgets()

            def _material_delete(entry: dict) -> None:
                """素材里删一项：图片 = 从封面列表移除；PDF / 音频 / 视频 = 清掉这一条的字段。文件都保留。"""
                kind = entry.get("kind") or ""
                path = entry.get("path") or ""
                if entry.get("placeholder") or not path or kind not in ("image", "pdf", "audio", "video"):
                    return
                what = {"image": "这张封面图", "pdf": "这份 PDF", "audio": "这个音频", "video": "这个视频"}[kind]
                if not messagebox.askyesno(
                    "删除素材",
                    f"从这一条里删除{what}？\n{os.path.basename(path)}\n\n只从列表里去掉，文件留在磁盘上。",
                    parent=dlg,
                ):
                    return
                if kind == "image":
                    key = os.path.normcase(os.path.abspath(path))
                    _set_cover_list([p for p in _material_images() if os.path.normcase(os.path.abspath(p)) != key])
                    return
                if entry.get("suno_audio"):
                    from utility import story_suno as _story_suno_mod

                    _story_suno_mod.remove_suno_audio_file(video_detail, path)
                    persist(video_detail, parent=dlg)
                    _sync_material_widgets()
                    return
                program_kind = entry.get("program_kind") or ""
                if program_kind:
                    from utility.program_media import remove_program_media

                    remove_program_media(video_detail, program_kind, path)
                    persist(video_detail, parent=dlg)
                    _sync_material_widgets()
                    return
                if kind == "pdf":
                    from utility.program_media import get_program_media_list, remove_program_media

                    pdf_range.forget(video_detail, path)  # t267: PDF 去掉了，页范围一起去掉
                    if len(get_program_media_list(video_detail, "slides")) > 1:
                        remove_program_media(video_detail, "slides", path)
                        persist(video_detail, parent=dlg)
                        _sync_material_widgets()
                        return
                    video_detail.pop(GEN_VIDEO_SLIDE_KEY, None)
                    # gen_video/<id>.pdf 会按名字被自动找回：改名让它不再算这一条的 PDF（文件还在）
                    gen_dir = os.path.abspath(getattr(config, "INPUT_MEDIA_GEN_VIDEO_PATH", "") or "")
                    still = (_find_gen_video_slide_for_row(video_detail) or "").strip()
                    if still and gen_dir and os.path.normcase(os.path.dirname(os.path.abspath(still))) == os.path.normcase(gen_dir):
                        from datetime import datetime

                        stem = os.path.splitext(still)[0]
                        try:
                            os.replace(still, f"{stem}.removed_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf")
                        except OSError as exc:
                            messagebox.showwarning("删除素材", f"PDF 改名失败，下次还会被找到：{exc}", parent=dlg)
                    pdf_source_cache.update({"path": "", "text": "", "pages": 0, "has_text": False})
                    if material_var.get() == "pdf":
                        material_var.set("analyzed")
                else:
                    video_detail.pop(STORY_MEDIA_KEY, None)
                    video_detail.pop(STORY_TRANSCRIPT_KEY, None)
                    materials_panel.player.stop()
                    if material_var.get() == "media":
                        material_var.set("analyzed")
                drop_ctx4 = getattr(dlg, "_summary_drop_ctx", None)
                refresh_media = drop_ctx4.get("refresh_feature_media_row") if isinstance(drop_ctx4, dict) else None
                if callable(refresh_media):
                    try:
                        refresh_media()
                    except Exception:
                        pass
                persist(video_detail, parent=dlg)
                _sync_material_widgets()

            _image_match_busy = {"on": False}

            def _material_image_match(entry: dict, source: str) -> None:
                """t406u: PDF 抽图 / 视频概览抽幻灯片 → Strata 看图 → 按顺序对到场景，记在每场的 ref_images 里。"""
                import copy
                import threading

                from utility import material_image_matcher as mim

                path = entry.get("path") or ""
                if not path or not os.path.isfile(path):
                    messagebox.showwarning("图片对场景", "找不到这个文件。", parent=dlg)
                    return
                if _image_match_busy["on"]:
                    messagebox.showinfo("图片对场景", "上一次还在跑，等它跑完再来。", parent=dlg)
                    return
                scenes = _story_scene_list(video_detail, scene_ui)
                if not scenes:
                    messagebox.showwarning("图片对场景", "这一条还没有场景（scene_content 为空），先生成场景。", parent=dlg)
                    return
                pages_sel = pdf_range.pages_arg(video_detail, path) if source == "pdf" else None  # t267: 只抽选中的页
                what = (
                    ("PDF 第 %d–%d 页里每页的图" % pages_sel) if pages_sel
                    else "PDF 里每页的图" if source == "pdf" else "视频里每一张幻灯片"
                )
                out_dir = mim.working_dir_for(path)
                if not messagebox.askyesno(
                    "图片对场景",
                    f"把{what}抽出来，用 Strata 一张张看，再按顺序对到 {len(scenes)} 个场景上？\n\n"
                    f"{os.path.basename(path)}\n图片存到：{out_dir}\n\n"
                    f"对上的图记在场景的「{mim.REF_FIELD}」里（追加，不会删掉已有的）。在后台跑，进度看控制台。",
                    parent=dlg,
                ):
                    return
                snapshot = copy.deepcopy(scenes)
                holder = {"done": False, "result": None, "error": "", "status": ""}
                _image_match_busy["on"] = True

                def _progress(msg: str) -> None:
                    holder["status"] = msg

                def _work() -> None:
                    try:
                        holder["result"] = mim.run_match(
                            path, source, snapshot, out_dir=out_dir, progress=_progress,
                            **({"pages": pages_sel} if pages_sel else {}),
                        )
                    except Exception as exc:  # noqa: BLE001
                        holder["error"] = f"{type(exc).__name__}: {exc}"
                    holder["done"] = True

                def _finish() -> None:
                    _image_match_busy["on"] = False
                    if holder["error"]:
                        print(f"[图片对场景] 失败：{holder['error']}")
                        messagebox.showerror("图片对场景", f"没做完：{holder['error']}", parent=dlg)
                        return
                    result = holder["result"] or {}
                    current = _story_scene_list(video_detail, scene_ui)
                    added, lost = mim.apply_matches(current, snapshot, result.get("matches") or {})
                    if added:
                        video_detail["scene_content"] = current
                        try:
                            tx_box = scene_ui.get("tx")
                            if tx_box is not None:
                                tx_box.delete("1.0", tk.END)
                                tx_box.insert("1.0", json.dumps(current, ensure_ascii=False, indent=2))
                        except tk.TclError:
                            pass
                        persist(video_detail, parent=dlg)
                    text = mim.summary_text(result, added, lost)
                    print("[图片对场景] " + text.replace("\n", "\n[图片对场景] "))
                    messagebox.showinfo("图片对场景", text, parent=dlg)

                last_status = {"v": ""}

                def _poll() -> None:
                    try:
                        if not dlg.winfo_exists():
                            _image_match_busy["on"] = False
                            return
                    except tk.TclError:
                        _image_match_busy["on"] = False
                        return
                    if holder["status"] != last_status["v"]:
                        last_status["v"] = holder["status"]
                        print(f"[图片对场景] {last_status['v']}")
                    if holder["done"]:
                        _finish()
                        return
                    dlg.after(500, _poll)

                print(f"[图片对场景] 开始：{os.path.basename(path)}（{len(scenes)} 场）")
                threading.Thread(target=_work, daemon=True, name="image-scene-match").start()
                dlg.after(500, _poll)
                show_auto_close_popup(dlg, "图片对场景", "已在后台开始，进度看控制台，跑完会弹出结果。")

            def _material_menu(menu, entry: dict) -> None:
                kind = entry.get("kind") or ""
                path = entry.get("path") or ""
                real = bool(path) and not entry.get("placeholder")
                if real:
                    if entry.get("select"):
                        # t406u: 跟单击那一行完全一样（记下点中的是哪一个语音 / 视频概览），不只是切到「媒体」
                        menu.add_command(label="选作生成材料", command=lambda: materials_panel.select_entry(entry))
                    menu.add_command(label="拷到剪贴板", command=lambda: _material_copy(entry))
                    if kind in ("audio", "video"):
                        menu.add_command(
                            label="播放 / 停止", command=lambda: materials_panel.player.toggle(path, kind)
                        )
                    menu.add_command(label="打开", command=lambda: _open_path(path))
                    if kind in ("image", "pdf", "audio", "video"):
                        menu.add_command(label="删除…", command=lambda: _material_delete(entry))
                    menu.add_separator()
                if real and entry.get("analyze"):
                    menu.add_command(label="分析（只用这一项）…", command=lambda: _material_analyze(entry))
                    menu.add_separator()
                if real and kind == "pdf":
                    menu.add_command(label="抽图对场景…", command=lambda: _material_image_match(entry, "pdf"))
                    if pdf_range.is_partial(
                        int(entry.get("page_start") or 1), int(entry.get("page_end") or 0), int(entry.get("pages") or 0)
                    ):
                        menu.add_command(
                            label=f"页范围恢复成整份（第 1–{int(entry.get('pages') or 0)} 页）",
                            command=lambda: _pdf_range_changed(entry, "start", 1, int(entry.get("pages") or 1), refresh=True),
                        )
                    menu.add_separator()
                elif real and kind == "video":
                    menu.add_command(label="抽幻灯片对场景…", command=lambda: _material_image_match(entry, "video"))
                    menu.add_separator()
                if kind in ("pdf", ""):
                    menu.add_command(label="选择 / 换一份 PDF …", command=lambda: _material_pick({"kind": "pdf"}))
                if kind in ("image", ""):
                    menu.add_command(label="添加图片 …", command=_pick_cover_image)
                if kind == "image" and real:
                    imgs = _material_images()
                    key = os.path.normcase(os.path.abspath(path))
                    rest = [p for p in imgs if os.path.normcase(os.path.abspath(p)) != key]
                    menu.add_command(label="设为封面（移到第一）", command=lambda: _set_cover_list([path] + rest))
                    menu.add_command(label="从列表移除（不删文件）", command=lambda: _set_cover_list(rest))
                if kind in ("audio", "video", "media", ""):
                    menu.add_command(label="选择 / 换一个音频或 mp4 …", command=_pick_item_media)
                media_path = _find_item_media_file(video_detail)
                if media_path and kind in ("audio", "video", "transcript"):
                    menu.add_command(
                        label="重新转录" if _find_item_transcript_file(video_detail) else "转录成文字稿",
                        command=lambda: _run_item_transcript(
                            media_path, os.path.dirname(os.path.abspath(media_path))
                        ),
                    )

            # ---- 分析报告：先选分析方式（频道 analyze_prompt 选项）和结果放法，再生成 ----
            def _analyze_options() -> list:
                try:
                    return config.get_channel_analyze_options(self._channel_config_key())
                except Exception:
                    return config.get_channel_analyze_options("")

            def _analyze_choice_saved():
                cfg = project_manager.PROJECT_CONFIG
                if isinstance(cfg, dict) and (cfg.get("pid") or "") and (
                    cfg.get("pid") == project_manager.list_json_row_workflow_pid(video_detail)
                ) and isinstance(cfg.get("analyze_choice"), dict):
                    return cfg["analyze_choice"]
                pp = video_detail.get(project_manager.PROJECT_PROFILE_KEY)
                if isinstance(pp, dict) and isinstance(pp.get("analyze_choice"), dict):
                    return pp["analyze_choice"]
                return video_detail.get("analyze_choice")

            def _analyze_choice_remember(choice: dict) -> None:
                """记在这一条的项目配置里（project_profile；同一项目开着时也写进 PROJECT_CONFIG）。"""
                keep = {"key": choice.get("key") or "", "mode": choice.get("mode") or "replace"}
                pp = video_detail.get(project_manager.PROJECT_PROFILE_KEY)
                if isinstance(pp, dict) and pp:
                    pp["analyze_choice"] = keep
                else:
                    video_detail["analyze_choice"] = keep
                cfg = project_manager.PROJECT_CONFIG
                if isinstance(cfg, dict) and (cfg.get("pid") or "") and (
                    cfg.get("pid") == project_manager.list_json_row_workflow_pid(video_detail)
                ):
                    cfg["analyze_choice"] = keep

            def _run_analyze(source_text=None, source_label: str = "") -> None:
                """``source_text`` 为 None：原来的「重新生成分析报告」（文字稿，没有就用现有分析报告）。"""
                if not callable(on_resummarize):
                    messagebox.showinfo("分析", "这里不能生成分析报告。", parent=dlg)
                    return
                from gui.dl.analyze_picker import ask_analyze_choice

                # 只有 STORY 窗双击「分析报告」（source_text 为 None）才有「生成节目（NotebookLM）」区；
                # 材料列表里 PDF / 文字稿的「分析」是对那一项重新分析，跟现在的分析报告无关，不显示。
                program_kw = {}
                if source_text is None:
                    def _program_from_analysis() -> None:
                        if not (_story_analysis_text(video_detail, scene_ui) or _story_scene_list(video_detail, scene_ui)):
                            messagebox.showwarning("节目生成", "还没有分析内容。", parent=dlg)
                            return
                        _open_story_program_dialog(self, dlg, btn_analyzed, video_detail, scene_ui)

                    program_kw = {
                        "on_program": _program_from_analysis,
                        "program_enabled": bool(
                            _story_analysis_text(video_detail, scene_ui) or _story_scene_list(video_detail, scene_ui)
                        ),
                    }
                program_kw = {}  # 生成节目已移到场景生成左边的按钮
                choice = ask_analyze_choice(
                    dlg,
                    _analyze_options(),
                    saved=_analyze_choice_saved(),
                    title="重新生成分析报告" if source_text is None else "分析这一项",
                    source_label=source_label,
                    **program_kw,
                )
                if not choice:
                    return
                _analyze_choice_remember(choice)
                kw = {"analyze_key": choice["key"], "append": choice["mode"] == "append"}
                if source_text is not None:
                    kw["source_text"] = source_text
                try:
                    analyzed_ok = on_resummarize(**kw)
                except TypeError:
                    if source_text is not None:
                        messagebox.showwarning("分析", "这个窗口还不支持只用这一项生成。", parent=dlg)
                        return
                    analyzed_ok = on_resummarize()
                _analyzed_edit["text"] = None
                _analyzed_edit["reload"] = True
                if material_var.get() != "analyzed":
                    material_var.set("analyzed")
                _fill_material_preview()
                if analyzed_ok:
                    offer = scene_ui.get("offer_story_name")
                    if callable(offer):
                        offer()

            def _material_analyze(entry: dict) -> None:
                kind = entry.get("kind") or ""
                path = entry.get("path") or ""
                text = ""
                if kind == "pdf" and path and os.path.isfile(path):
                    # 读 PDF 里的真文字。_remember_pdf_source 是给场景生成的（只有文件名 + 页数，has_text 永远 False）。
                    from utility.pdf_util import pdf_text_content

                    pages_sel = pdf_range.pages_arg(video_detail, path)  # t267: 只读选中的页
                    src = pdf_text_content(path, pages=pages_sel) if pages_sel else pdf_text_content(path)
                    text = (src.get("text") or "").strip()
                    if not text:
                        if src.get("error"):
                            why = f"（读取失败：{src['error']}）"
                        elif src.get("scanned"):
                            why = (f"：看起来是扫描件（{src['image_pages']}/{src['pages']} 页只有图片），"
                                   "需要先做文字识别（OCR）")
                        elif not src.get("pages"):
                            why = "（没有页面）"
                        else:
                            why = "（是空白的）"
                        where = f"的第 {pages_sel[0]}–{pages_sel[1]} 页" if pages_sel else ""
                        messagebox.showwarning("分析", f"这份 PDF{where}没有可以提取的文字{why}。", parent=dlg)
                        return
                elif kind == "transcript":
                    _tp, ttext = _item_transcript_text(video_detail)
                    text = (ttext or "").strip()
                    if not text:
                        messagebox.showwarning("分析", "这一条的文字稿是空的。", parent=dlg)
                        return
                else:
                    return
                span = f"第 {pages_sel[0]}–{pages_sel[1]} 页，" if (kind == "pdf" and pages_sel) else ""
                label = f"{'PDF' if kind == 'pdf' else '文字稿'}：{os.path.basename(path)}（{span}{len(text)} 字）"
                _run_analyze(text, label)

            _range_job = {"id": None}

            def _persist_range_now() -> None:
                _range_job["id"] = None
                try:
                    persist(video_detail, parent=dlg)
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ PDF 页范围没有存下：{exc}")

            def _pdf_range_changed(entry: dict, which: str, start, end, refresh: bool = False) -> tuple:
                """t267: PDF 行的开始页 / 结束页改了：夹进 1..总页数、开始 ≤ 结束（刚改的那格算数，另一格跟着挪），
                记进这一条（pdf_page_ranges），稍等一下保存（点箭头连点不会每下都写一次列表）。返回（开始, 结束, 行说明文字）。"""
                path = entry.get("path") or ""
                s, e, total = pdf_range.set_range(video_detail, path, start, end, edited=which)
                if total <= 0:
                    return int(start or 1), int(end or 1), None
                detail = pdf_range.label(s, e, total) + (entry.get("suffix") or "")
                if _range_job["id"] is not None:
                    try:
                        dlg.after_cancel(_range_job["id"])
                    except tk.TclError:
                        pass
                try:
                    _range_job["id"] = dlg.after(600, _persist_range_now)
                except tk.TclError:
                    _range_job["id"] = None
                    _persist_range_now()
                if refresh:
                    _sync_material_widgets()
                return s, e, detail

            scene_ui["pdf_range_changed"] = _pdf_range_changed

            def _walk_materials_drop(widget) -> None:
                walker = scene_ui.get("walk_drop")
                if callable(walker):
                    walker(widget)

            def _on_materials_rebuilt(widget) -> None:
                _walk_materials_drop(widget)
                _hint_sync = scene_ui.get("sync_material_hint")  # t277: 材料变了（拖进来 / 删掉）提示也跟着变
                if callable(_hint_sync):
                    _hint_sync()

            materials_panel = MaterialsPanel(
                frm,
                get_entries=_material_entries,
                # 5 rows x ROW_H plus a little margin, so nothing scrolls.
                height=5 * ROW_H + 12,
                on_select=_material_select,
                on_copy=_material_double,  # t206u: 双击 = 打开
                build_menu=_material_menu,
                on_rebuilt=_on_materials_rebuilt,
                on_analyze=_material_analyze,
                on_delete=_material_delete,
                on_reorder_images=lambda paths: _set_cover_list(list(paths)),  # t214u: 拖动排序，第一张 = 封面
                on_pdf_range=_pdf_range_changed,  # t267: PDF 行的开始页 / 结束页
                hint=False,  # t277: 提示行在材料行下面（分析报告页也看得见），由这里按选中的东西改
                on_focus=lambda _e: _sync_material_hint(),
            )
            scene_ui["materials_panel"] = materials_panel

            def _material_hint_state() -> str:
                return material_hint_mod.state_for(
                    material_var.get(),
                    getattr(materials_panel, "focused_entry", None),
                    pdf_mode=_pdf_mode_now(),
                    dialogue=_step_kind_of((prompt_combo_var.get() or "").strip()) == "dialogue",
                )

            def _sync_material_hint(*_a) -> None:
                """t277: 按选中的东西换提示文字；按窗口宽度量字宽，放不下就缩短（总是一行）。"""
                try:
                    import tkinter.font as _tkfont

                    full = material_hint_mod.text_for(_material_hint_state())
                    width = int(frm.winfo_width() or 0)
                    if width <= 1:
                        width = 1000
                    fnt = _tkfont.Font(root=frm, font=material_hint_lbl.cget("font"))
                    material_hint_var.set(material_hint_mod.fit_text(full, fnt.measure, width - 16))
                except (tk.TclError, ValueError):
                    pass

            scene_ui["sync_material_hint"] = _sync_material_hint
            scene_ui["material_hint_state"] = _material_hint_state
            frm.bind("<Configure>", _sync_material_hint, add="+")

            def _chosen_media_path() -> str:
                """点中的语音概览 / 视频概览优先；没点中就用拖进材料区的音频或 mp4。"""
                focused = getattr(materials_panel, "focused_entry", None) or {}
                path = str(focused.get("path") or "").strip()
                if (
                    path
                    and not focused.get("placeholder")
                    and (focused.get("kind") or "") in ("audio", "video")
                    and os.path.isfile(path)
                ):
                    return os.path.abspath(path)
                return _find_item_media_file(video_detail) or ""

            def _show_materials(on: bool) -> None:
                if on:
                    material_preview.pack_forget()
                    materials_panel.pack(fill=tk.BOTH, expand=True, pady=(0, 8), after=material_hint_lbl)
                else:
                    materials_panel.pack_forget()
                    material_preview.pack(fill=tk.X, expand=False, pady=(0, 8), after=material_hint_lbl)

            def _materials_button_caption() -> str:
                parts = ["PDF" if (_find_gen_video_slide_for_row(video_detail) or "").strip() else "无 PDF"]
                parts.append(f"图片 {len(_material_images())}")
                media_path = _find_item_media_file(video_detail)
                kind = _media_kind_for_path(media_path) if media_path else ""
                parts.append("音频" if kind == "audio" else "视频" if media_path else "无媒体")
                if _find_item_transcript_file(video_detail):
                    parts.append("文字稿")
                return " · ".join(parts)

            def _on_materials_press(_event=None):
                material_var.set(_last_material[0] or _default_material_mode())
                return "break"

            def _sync_scene_json_height(*_args):
                """分析报告页：scene_content JSON 框 25 行；PDF / 图片 / 媒体页：原来的 5 行。"""
                box = scene_ui.get("tx")
                if box is None:
                    return
                want = 25 if material_var.get() == "analyzed" else 5
                try:
                    # t105u: 分析报告的 JSON 框字体大约 1/3(仍 25 行,所以更高);素材模式维持原字号 5 行
                    fonts = scene_ui.get("scene_json_fonts")
                    if fonts is None:
                        import tkinter.font as tkfont

                        small = tkfont.Font(box, family="Consolas", size=10)
                        fonts = (small, tkfont.Font(box, family="Consolas", size=round(10 * 4 / 3)))
                        scene_ui["scene_json_fonts"] = fonts
                    box.configure(font=fonts[1] if want == 25 else fonts[0])
                    if int(box.cget("height")) == want:
                        return
                    box.configure(height=want)
                    if want > 5 and not embedded:
                        # 独立窗口：放不下就把窗口拉高（不超过屏幕），JSON 框自己有滚动条
                        dlg.update_idletasks()
                        need = frm.winfo_reqheight() + 8
                        cur = dlg.winfo_height()
                        cap = dlg.winfo_screenheight() - 60
                        if need > cur and cur < cap:
                            h = min(need, cap)
                            y = max(0, min(dlg.winfo_y(), dlg.winfo_screenheight() - h - 50))
                            dlg.geometry(f"{dlg.winfo_width()}x{h}+{dlg.winfo_x()}+{y}")
                except (tk.TclError, ValueError):
                    pass

            scene_ui["sync_scene_json_height"] = _sync_scene_json_height

            def _sync_material_widgets(*_args):
                _material_is_pdf[0] = material_var.get() == "pdf"  # t273
                _sync_steps_for_pdf()
                _sync_episode_enable()
                _sync_scene_json_height()
                # PDF 一律一页一个场景，不再让人选。
                pdf_layout_combo.pack_forget()
                _paint_material_buttons()
                _fill_material_preview()

            def _on_material_selected(*_args):
                _sync_material_widgets()

            _analyzed_press = {"was_on": False, "when": 0}

            def _on_analyzed_press(event=None):
                now = int(getattr(event, "time", 0) or 0)
                if now - _analyzed_press["when"] > 450:
                    _analyzed_press["was_on"] = material_var.get() == "analyzed"
                _analyzed_press["when"] = now
                material_var.set("analyzed")

            def _on_analyzed_double(_event=None):
                if _analyzed_press["was_on"] and callable(on_resummarize):
                    # 原来的确认框换成选择窗：分析方式 + 替换 / 追加；材料照旧（文字稿，没有就用现有分析报告）。
                    _run_analyze(None, "原始材料（文字稿；没有文字稿时用现有的分析报告）")
                return "break"

            _pdf_press = {"was_on": False, "when": 0}

            def _on_pdf_press(event=None):
                now = int(getattr(event, "time", 0) or 0)
                if now - _pdf_press["when"] > 450:
                    _pdf_press["was_on"] = material_var.get() == "pdf"
                _pdf_press["when"] = now
                material_var.set("pdf")
                return "break"

            def _on_pdf_double(_event=None):
                if _pdf_press["was_on"]:
                    picked = ask_download_slide_pdf(dlg)
                    if picked:
                        name_src = picked
                        _import_slide_pdf(picked)
                        _offer_rename(name_src)
                return "break"

            _image_press = {"was_on": False, "when": 0}

            def _import_cover_image(image_path: str) -> None:
                """挂一张图片到这一条：与摘要窗封面同一流程（加水印 → gen_video/*.webp → cover_image）；
                没有水印配置时退回原图复制到 gen_video。"""
                ok, dest, err = save_cover_image_as_gen_video_webp(
                    image_path,
                    video_detail,
                    channel=self._channel_config_key(),
                )
                if not ok:
                    try:
                        gen_dir = getattr(config, "INPUT_MEDIA_GEN_VIDEO_PATH", "") or ""
                        if not gen_dir:
                            raise OSError(err or "没有 gen_video 目录")
                        os.makedirs(gen_dir, exist_ok=True)
                        dest = os.path.join(gen_dir, os.path.basename(image_path))
                        if os.path.abspath(dest) != os.path.abspath(image_path):
                            safe_copy_overwrite(image_path, dest)
                        project_manager.append_cover_image(video_detail, os.path.abspath(dest))
                    except Exception as exc:
                        messagebox.showerror("图片", f"无法保存这张图片：\n{exc}", parent=dlg)
                        return
                material_var.set("image")
                _sync_material_widgets()
                drop_ctx2 = getattr(dlg, "_summary_drop_ctx", None)
                refresh_media = (
                    drop_ctx2.get("refresh_feature_media_row") if isinstance(drop_ctx2, dict) else None
                )
                if callable(refresh_media):
                    try:
                        refresh_media()
                    except Exception:
                        pass
                persist(video_detail, parent=dlg)
                primary_cover = project_manager.get_primary_cover_image(video_detail)
                show_auto_close_popup(
                    dlg, "图片", f"封面图片已挂到这一条：\n{os.path.basename(primary_cover) if primary_cover else ''}"
                )

            def _pick_cover_image() -> None:
                picked = filedialog.askopenfilename(
                    parent=dlg,
                    title="选择封面图片",
                    filetypes=[
                        ("图片", "*.png *.jpg *.jpeg *.webp *.bmp *.gif"),
                        ("所有文件", "*.*"),
                    ],
                )
                if picked:
                    _import_cover_image(picked)
                    _offer_rename(picked)

            scene_ui["import_cover_image"] = _import_cover_image

            def _on_image_press(event=None):
                now = int(getattr(event, "time", 0) or 0)
                if now - _image_press["when"] > 450:
                    _image_press["was_on"] = material_var.get() == "image"
                _image_press["when"] = now
                material_var.set("image")
                return "break"

            def _on_image_double(_event=None):
                if _image_press["was_on"] or not (_find_gen_video_webp_for_row(video_detail) or "").strip():
                    _pick_cover_image()
                return "break"

            btn_analyzed.bind("<ButtonPress-1>", _on_analyzed_press)
            btn_analyzed.bind("<Double-Button-1>", _on_analyzed_double)
            btn_materials.bind("<ButtonPress-1>", _on_materials_press)

            def _on_media_press(_event=None):
                material_var.set("media")
                return "break"


            material_var.trace_add("write", _on_material_selected)
            _sync_material_widgets()
            _sync_material_hint()

            _vs_opts = list(config.VISUAL_STYLE_OPTIONS)
            _vs_cur, _talk_cur, _ = _project_look_from_row(video_detail)
            _ch_key = self._channel_config_key()  # t224u: 频道偏好（这一条自己没存过时用）
            if not _row_has_pref(video_detail, "visual_style"):
                _vs_cur = config.match_visual_style(str(project_manager.channel_pref_get(_ch_key, "visual_style") or "")) or _vs_cur
            visual_style_var = tk.StringVar(value=_vs_cur)
            visual_style_combo_opts = list(_vs_opts)
            dialogue_mode_var = tk.StringVar(value=_talk_cur)
            dialogue_mode_opts = list(config.DIALOGUE_MODE_OPTIONS)

            # 画面比例：和新建项目窗口同一组选项、同一个默认（上次选择）。
            # 单独放在最上面。STORY 窗只有 1100 宽，挤在标题那一行里会被裁掉，所以之前看不见。
            # 在这里改会记住，并用于节目生成（视频概览 / 信息图）和从这里新建 / 重新生成项目；不改已经建好的项目。
            _vsize_cur, _vsize_project = _story_video_size(video_detail)
            if not _row_has_pref(video_detail, "story_video_size"):
                _vsize_cur = (lambda v: v if v in ("1920x1080", "1080x1920") else _vsize_cur)(
                    project_manager.channel_pref_get(_ch_key, "video_size"))
            video_size_var = tk.StringVar(value=_vsize_cur)
            scene_ui["video_size_var"] = video_size_var
            # t204u: 分类 / 子类 / 标签 + 「确认分类」，在画面那一行上面。只有按按钮才生效（没改动时按钮是灰的）。
            from gui.workflow import topic_reassign as _tr
            _tp_ch = self._channel_config_key()
            _tp_path = (self.channel_path or "").strip() or config.get_channel_path(_tp_ch)
            try:
                _tp_topics = _tr._read_json(os.path.join(_tp_path, _tr.TOPICS_FILE))
            except Exception:  # noqa: BLE001
                _tp_topics = []
            _tp_cats = [str(t.get("topic_category") or "").strip() for t in _tp_topics
                        if isinstance(t, dict) and str(t.get("topic_category") or "").strip()]

            def _tp_split(text) -> list:
                return _tr.tags_as_list(text)

            _tp_conf = [(
                str(video_detail.get("topic_category") or "").strip(),
                str(video_detail.get("topic_subtype") or "").strip(),
                _tr.tags_as_list(video_detail.get("tags")),
            )]
            topic_frm = ttk.Frame(frm)
            ttk.Label(topic_frm, text="分类:").pack(side=tk.LEFT, padx=(0, 2))
            tp_cat_var = tk.StringVar(value=_tp_conf[0][0])
            tp_cat_cb = ttk.Combobox(topic_frm, textvariable=tp_cat_var, state="readonly", width=36,
                                     values=_tp_cats + ([_tp_conf[0][0]] if _tp_conf[0][0] and _tp_conf[0][0] not in _tp_cats else []))
            tp_cat_cb.pack(side=tk.LEFT, padx=(0, 6))
            ttk.Label(topic_frm, text="子类:").pack(side=tk.LEFT, padx=(0, 2))
            tp_sub_var = tk.StringVar(value=_tp_conf[0][1])
            tp_sub_cb = ttk.Combobox(topic_frm, textvariable=tp_sub_var, state="readonly", width=36,
                                     values=_tr.subtypes_of(_tp_topics, _tp_conf[0][0]))
            tp_sub_cb.pack(side=tk.LEFT, padx=(0, 6))
            ttk.Label(topic_frm, text="标签:").pack(side=tk.LEFT, padx=(0, 2))
            tp_tags_var = tk.StringVar(value=" | ".join(_tp_conf[0][2]))
            tp_tags_ent = ttk.Entry(topic_frm, textvariable=tp_tags_var, width=36)
            tp_tags_ent.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
            tp_btn = ttk.Button(topic_frm, text="确认分类", width=8, state="disabled")
            tp_btn.pack(side=tk.LEFT)

            def _tp_now() -> tuple:
                return (tp_cat_var.get().strip(), tp_sub_var.get().strip(), _tp_split(tp_tags_var.get()))

            def _tp_dirty(*_a) -> None:
                try:
                    tp_btn.configure(state=("normal" if _tp_now() != _tp_conf[0] else "disabled"))
                except tk.TclError:
                    pass

            def _tp_on_cat(_e=None) -> None:
                subs = _tr.subtypes_of(_tp_topics, tp_cat_var.get().strip())
                tp_sub_cb["values"] = subs
                if tp_sub_var.get() not in subs:
                    tp_sub_var.set(subs[0] if subs else "")
                _tp_dirty()

            def _tp_apply(_e=None) -> None:
                old, new = _tp_conf[0], _tp_now()
                if new == old:
                    return
                if new[0] != old[0] and not messagebox.askyesno(
                    "确认分类",
                    f"把这一条从「{old[0]}」移到「{new[0]}」？\n子类和标签会让 Strata 按分析报告重新选。\n\n"
                    "完成后会关掉这个预览窗口和列表窗口，需要重新打开。", parent=dlg):
                    return
                key = _tr.row_key(video_detail)
                backup_dir = os.path.join(config.channel_list_by_topic_dir_abs(_tp_path), "_backup")
                try:
                    tp_btn.configure(state="disabled")
                    dlg.config(cursor="watch"); dlg.update_idletasks()
                    res = _tr.apply_change(
                        _tp_path, lambda c: project_manager.topic_category_list_json_path(_tp_ch, c),
                        key, old, new, _story_analysis_text(video_detail, scene_ui), backup_dir=backup_dir)
                except Exception as e:  # noqa: BLE001
                    messagebox.showerror("确认分类", f"改列表失败：{e}", parent=dlg)
                    _tp_dirty()
                    return
                finally:
                    try:
                        dlg.config(cursor="")
                    except tk.TclError:
                        pass
                if res["strata_error"]:
                    print(f"⚠️ Strata 生成标签失败，保留原标签: {res['strata_error']}")
                _tr._set_topic_fields(video_detail, res["category"], res["subtype"], res["tags"])
                _tp_conf[0] = (res["category"], res["subtype"], list(res["tags"]))
                tp_sub_var.set(res["subtype"])
                tp_tags_var.set(" | ".join(res["tags"]))
                _tp_dirty()
                added = res["added"]
                print("✅ 确认分类：" + res["msg"] + (f"；新标签 {added}" if added else ""))
                if not res["moved"]:
                    if res["regen"]:
                        show_auto_close_popup(dlg, "确认分类", "子类已改，标签已重新生成：\n" + " | ".join(res["tags"]))
                    return
                # t213u: 列表窗口内存里还有这一行，先删掉，免得之后保存时写回旧分类表
                try:
                    _old_lp = os.path.normcase(os.path.abspath(project_manager.topic_category_list_json_path(_tp_ch, old[0])))
                    _dl = getattr(self, "downloader", None)
                    if _dl is not None and os.path.normcase(os.path.abspath(str(getattr(_dl, "channel_list_json", "") or ""))) == _old_lp:
                        _dl.channel_videos = [v for v in (_dl.channel_videos or []) if not (isinstance(v, dict) and _tr.row_key(v) == key)]
                except Exception as e:  # noqa: BLE001
                    print(f"⚠️ 列表内存没清掉: {e}")
                messagebox.showinfo(
                    "确认分类",
                    f"{res['msg']}\n子类：{res['subtype']}\n标签：{' | '.join(res['tags'])}"
                    + (f"\n新加进 topics.json 的标签：{' | '.join(added)}" if added else "")
                    + "\n\n程序现在重新启动，回到开始选择主题列表。", parent=dlg)
                try:
                    _unbind_scene_early(config.SCREEN_STORY_SCENE)
                except Exception:  # noqa: BLE001
                    pass
                if getattr(self, "_scene_content_dialog", None) is dlg:
                    self._scene_content_dialog = None
                try:
                    dlg.winfo_toplevel().destroy()  # 直接 destroy，不走关闭时的保存（行已经搬走了）
                except tk.TclError:
                    pass
                # t214u: 不只关列表（关完没窗口整个程序就退出了），而是重启回到开始选择主题列表
                from gui.app_restart import restart_app
                restart_app(self.root)

            tp_btn.configure(command=_tp_apply)
            tp_cat_cb.bind("<<ComboboxSelected>>", _tp_on_cat)
            tp_sub_cb.bind("<<ComboboxSelected>>", _tp_dirty)
            tp_tags_ent.bind("<KeyRelease>", _tp_dirty)
            tp_tags_ent.bind("<Return>", _tp_apply)
            scene_ui["topic_frm"] = topic_frm

            size_frm = ttk.Frame(frm)
            ttk.Label(size_frm, text="画面:").pack(side=tk.LEFT, padx=(0, 4))
            # 提示放在画面那一行下面单独一行：那一行还有地域 / 时代 / 风格 / 讲员，长提示挤进去会把它们推出窗口。
            size_note_row = ttk.Frame(frm)
            size_note = ttk.Label(size_note_row, text="", foreground="#a05000")

            def _sync_video_size_note():
                cur = video_size_var.get()
                if _vsize_project and cur != _vsize_project:
                    size_note.config(
                        text="（这一条已有项目是" + ("横屏" if _vsize_project == "1920x1080" else "竖屏") + "，换成这个比例要用「重新生成项目」）"
                    )
                    size_note.pack(side=tk.LEFT, padx=(4, 0))
                else:
                    size_note.pack_forget()

            def _commit_video_size():
                project_manager.remember_video_size(video_size_var.get())
                project_manager.channel_pref_set(_ch_key, video_size=video_size_var.get())  # t224u
                _sync_video_size_note()
                video_detail["story_video_size"] = video_size_var.get()
                pp = video_detail.get(project_manager.PROJECT_PROFILE_KEY)
                if isinstance(pp, dict):
                    pp["story_video_size"] = video_size_var.get()
                try:
                    persist(video_detail, parent=dlg)
                except Exception:
                    pass

            # 下拉框只显示短写：1920x = 横屏，1080x = 竖屏。
            _vsize_short = {"1920x1080": "1920x", "1080x1920": "1080x"}
            video_size_short_var = tk.StringVar(value=_vsize_short.get(video_size_var.get(), "1080x"))
            video_size_combo = ttk.Combobox(
                size_frm, textvariable=video_size_short_var, values=list(_vsize_short.values()),
                state="readonly", width=6,
            )
            video_size_combo.pack(side=tk.LEFT, padx=(0, 4))

            def _on_video_size_pick(_e=None):
                full = {v: k for k, v in _vsize_short.items()}.get(video_size_short_var.get())
                if full:
                    video_size_var.set(full)
                    _commit_video_size()

            video_size_combo.bind("<<ComboboxSelected>>", _on_video_size_pick)
            _sync_video_size_note()

            # 地域 / 时代：和魔法工作流「全场内容」同一组。跟在画面比例后面。
            # 这一条有项目就用项目的；没有就用上次选择。创建 / 重新生成项目时传进去。
            _set_region, _set_era = _story_setting_place(video_detail)
            if not _row_has_pref(video_detail, "setting_region"):
                _cr = str(project_manager.channel_pref_get(_ch_key, "setting_region") or "")
                if _cr in config_prompt.SETTING_PLACES:
                    _ce = str(project_manager.channel_pref_get(_ch_key, "setting_era") or "")
                    _eras = config_prompt.setting_era_labels(_cr)
                    _set_region, _set_era = _cr, (_ce if _ce in _eras else (_eras[0] if _eras else ""))
            setting_region_var = tk.StringVar(value=_set_region)
            setting_era_var = tk.StringVar(value=_set_era)
            ttk.Label(size_frm, text="地域").pack(side=tk.LEFT, padx=(12, 4))
            setting_region_combo = ttk.Combobox(
                size_frm,
                textvariable=setting_region_var,
                values=list(config_prompt.SETTING_PLACES.keys()),
                state="readonly",
                width=10,
            )
            setting_region_combo.pack(side=tk.LEFT, padx=(0, 6))
            ttk.Label(size_frm, text="时代").pack(side=tk.LEFT, padx=(0, 4))
            setting_era_combo = ttk.Combobox(
                size_frm, textvariable=setting_era_var, state="readonly", width=12
            )
            setting_era_combo.pack(side=tk.LEFT)

            # 说话语言单独选，不跟地域走。转录和文字稿用这一项。
            _speech_labels = {
                "zh": "中文", "tw": "繁体", "en": "English", "ja": "日本語",
                "ko": "한국어", "fr": "Français", "de": "Deutsch", "es": "Español",
            }
            _speech_saved = str(
                video_detail.get("speech_language")
                or video_detail.get("language")
                or getattr(self, "language", "")
                or "zh"
            ).strip().lower()
            if _speech_saved not in _speech_labels:
                _speech_saved = "zh"
            speech_language_var = tk.StringVar(value=_speech_labels[_speech_saved])
            ttk.Label(size_frm, text="语言").pack(side=tk.LEFT, padx=(12, 4))
            speech_language_combo = ttk.Combobox(
                size_frm,
                textvariable=speech_language_var,
                values=list(_speech_labels.values()),
                state="readonly",
                width=8,
            )
            speech_language_combo.pack(side=tk.LEFT, padx=(0, 6))

            def _speech_code() -> str:
                label = (speech_language_var.get() or "").strip()
                for code, name in _speech_labels.items():
                    if name == label:
                        return code
                return "zh"

            def _commit_speech_language(_e=None):
                code = _speech_code()
                video_detail["speech_language"] = code
                pp = video_detail.get(project_manager.PROJECT_PROFILE_KEY)
                if isinstance(pp, dict):
                    pp["speech_language"] = code
                try:
                    persist(video_detail, parent=dlg)
                except Exception:
                    pass

            speech_language_combo.bind("<<ComboboxSelected>>", _commit_speech_language)
            video_detail["speech_language"] = _speech_code()

            def _sync_setting_eras(*_a):
                eras = config_prompt.setting_era_labels(setting_region_var.get())
                setting_era_combo["values"] = eras
                if setting_era_var.get() not in eras:
                    setting_era_var.set(eras[0] if eras else "")

            _stage_refresh = {"fn": None}

            def _commit_setting_place(_e=None):
                _sync_setting_eras()
                fn = _stage_refresh.get("fn")
                if callable(fn):
                    fn()
                project_manager.remember_setting_place(setting_region_var.get(), setting_era_var.get())
                project_manager.channel_pref_set(  # t224u
                    _ch_key, setting_region=setting_region_var.get(), setting_era=setting_era_var.get())
                video_detail["setting_region"] = (setting_region_var.get() or "").strip()
                video_detail["setting_era"] = (setting_era_var.get() or "").strip()
                pp = video_detail.get(project_manager.PROJECT_PROFILE_KEY)
                if isinstance(pp, dict):
                    pp["setting_region"] = video_detail["setting_region"]
                    pp["setting_era"] = video_detail["setting_era"]
                try:
                    persist(video_detail, parent=dlg)
                except Exception:
                    pass

            _sync_setting_eras()
            setting_region_combo.bind("<<ComboboxSelected>>", _commit_setting_place)
            setting_era_combo.bind("<<ComboboxSelected>>", _commit_setting_place)

            # t191u: 故事舞台（不限 / 红楼梦 / 水浒传 …，可以自己打字）；选了已知作品自动设地域 / 时代
            from utility import story_stage as _story_stage

            def _stage_set_place(region, era):
                setting_region_var.set(region)
                _sync_setting_eras()
                setting_era_var.set(era)
                _commit_setting_place()

            def _stage_topic():
                try:
                    from gui.dl import prompts_notebooklm as _P

                    topic = (_P._notebooklm_row_topic_fields(video_detail)[2]
                             or _P._youtube_row_display_title(video_detail) or "")
                except Exception:  # noqa: BLE001
                    topic = str(video_detail.get("title") or "")
                return topic, analyzed_content_text(
                    video_detail.get("analyzed_content"), video_detail.get("language") or ""
                ), ""

            def _stage_persist():
                try:
                    persist(video_detail, parent=dlg)
                except Exception:  # noqa: BLE001
                    pass

            _stage_box, _stage_sync = _story_stage.build_controls(
                size_frm, get_owner=lambda: video_detail, get_topic=_stage_topic, persist=_stage_persist,
                set_place=_stage_set_place, get_place=lambda: (setting_region_var.get(), setting_era_var.get()),
            )
            _stage_refresh["fn"] = getattr(_stage_box, "refresh_for_place", None)

            ttk.Label(size_frm, text="风格").pack(side=tk.LEFT, padx=(12, 2))
            visual_style_combo = ttk.Combobox(
                size_frm,
                textvariable=visual_style_var,
                values=visual_style_combo_opts,
                state="readonly" if visual_style_combo_opts else "disabled",
                width=16,
            )
            visual_style_combo.pack(side=tk.LEFT, padx=(0, 6))

            def _scene_style_label(value) -> str:
                key = config_prompt.normalize_scene_style(value)
                for k, label, _d in config_prompt.SCENE_STYLE_CHOICES:
                    if k == key:
                        return label
                return config_prompt.SCENE_STYLE_LABELS[0]

            _ss_raw = None
            _ss_pp = video_detail.get(project_manager.PROJECT_PROFILE_KEY)
            for _ss_src in (_ss_pp, video_detail):
                if isinstance(_ss_src, dict) and "scene_style" in _ss_src:
                    _ss_raw = _ss_src.get("scene_style")
                    break
            if _ss_raw is None:  # t224u: 频道偏好 → 上次选择
                _ss_raw = project_manager.channel_pref_get(_ch_key, "scene_style", None)
            if _ss_raw is None:
                _ss_raw = project_manager.LAST_SCENE_STYLE
            scene_style_var = tk.StringVar(value=_scene_style_label(_ss_raw))
            scene_style_combo = ttk.Combobox(
                size_frm,
                textvariable=scene_style_var,
                values=list(config_prompt.SCENE_STYLE_LABELS),
                state="readonly",
                width=10,
            )
            scene_style_combo.pack(side=tk.LEFT, padx=(0, 4))

            def _commit_scene_style(_e=None):
                key = project_manager.remember_scene_style(scene_style_var.get())
                project_manager.channel_pref_set(_ch_key, scene_style=key or "none")  # t224u
                video_detail["scene_style"] = key
                pp = video_detail.get(project_manager.PROJECT_PROFILE_KEY)
                if isinstance(pp, dict):
                    pp["scene_style"] = key
                cfg = project_manager.PROJECT_CONFIG
                if isinstance(cfg, dict) and (cfg.get("pid") or "") and (
                    cfg.get("pid") == project_manager.list_json_row_workflow_pid(video_detail)
                ):
                    cfg["scene_style"] = key
                try:
                    persist(video_detail, parent=dlg)
                except Exception:
                    pass

            scene_style_combo.bind("<<ComboboxSelected>>", _commit_scene_style)

            scene_ui["size_frm"] = size_frm
            size_frm.pack(fill=tk.X, pady=(0, 6), before=prompt_row)
            topic_frm.pack(fill=tk.X, pady=(0, 6), before=size_frm)
            size_note_row.pack(fill=tk.X, after=size_frm)
            _size_ctx = getattr(dlg, "_summary_drop_ctx", None)
            if isinstance(_size_ctx, dict):
                _size_ctx["story_video_size"] = video_size_var.get  # 打开项目 / 重新生成项目：新建窗口的初始比例
                _size_ctx["story_setting"] = lambda: (setting_region_var.get(), setting_era_var.get())
                _size_ctx["story_scene_style"] = scene_style_var.get

                def _story_look() -> dict:
                    """t198u: 预览窗口里当前看到的选择（没点过下拉也算），新建项目时整套带进去。"""
                    look = {
                        "visual_style": config.match_visual_style(visual_style_var.get() or "") or "",
                        "dialogue_mode": (dialogue_mode_var.get() or "").strip(),
                        "scene_style": config_prompt.normalize_scene_style(scene_style_var.get()),
                        "setting_region": (setting_region_var.get() or "").strip(),
                        "setting_era": (setting_era_var.get() or "").strip(),
                    }
                    nv = scene_ui.get("narrator_var")
                    if nv is not None:
                        look["narrator"] = (nv.get() or "").strip()
                    pv = scene_ui.get("prompt_combo_var")
                    label = ((pv.get() if pv is not None else "") or "").strip()
                    if label:
                        look["scene_prompt_label"] = label
                        # t258: 预览里选的叙事方式原样带进新项目（t266: 短故事已并入故事对话，旧存值读作故事对话）
                        from utility import narration_modes as _nm

                        st = _nm.new_project_default(label)
                        if not st and config_channel.is_step_story_label(label):
                            st = "story_speak"  # FlyLink 的固定步数故事（原来的短故事）按故事对话算
                        if st:
                            look["story_style"] = st
                    return look

                _size_ctx["story_look"] = _story_look

            def _commit_visual_style(_e=None):
                vs = config.match_visual_style(visual_style_var.get() or "")
                if not vs:
                    return
                video_detail["visual_style"] = vs
                pp = video_detail.get(project_manager.PROJECT_PROFILE_KEY)
                if isinstance(pp, dict):
                    pp["visual_style"] = vs
                project_manager.LAST_VISUAL_STYLE = vs
                project_manager.channel_pref_set(_ch_key, visual_style=vs)  # t224u
                try:
                    persist(video_detail, parent=dlg)
                except Exception:
                    pass

            visual_style_combo.bind("<<ComboboxSelected>>", _commit_visual_style)

            def _scene_prompt_params() -> dict:
                # t266: steps = 步数下拉的值（故事对话：0 = 按故事需要规划场景，1–6 = 固定场景数；图片分解：第几步）；
                # 不再带第几集 / 只重新生成某一集的参数（每次生成都是全部集）。故事对话固定 N 场 = 一个故事，episodes 一律 1。
                _sel = (prompt_combo_var.get() or "").strip()
                _steps = _int_of(step_count_var, config_channel.STORY_STEPS_DEFAULT)
                if _steps_ignored_now():  # t273: PDF 来源：步数不用，场数 = 选中的页数
                    _steps = 0
                _fixed = config_channel.fixed_story_steps(_sel, {"steps": _steps})
                return {
                    "steps": _steps,
                    "episodes": 1 if _fixed else _int_of(series_total_var, 1),
                    "visual_style": (visual_style_var.get() or "").strip(),
                }

            def _pdf_instruction_for(label: str, pages: int) -> str:
                p = _scene_prompt_params()
                if config_channel.is_series_direct_label(label):
                    return (
                        f"The PDF has {int(pages)} pages and describes the whole series. "
                        "Read it all. One scene per page does not apply."
                    )
                # t273: PDF 一律一页一个场景：故事对话的步数（p["steps"] 已在 _scene_prompt_params 里按 PDF 归 0）不管用；
                # 只有 FlyLink 自己的「固定步数故事」（模板本身就是固定 N 场）仍由它的步数定。
                _fixed = config_channel.fixed_story_steps(label, p) if config_channel.is_step_story_label(label) else 0
                if _fixed:
                    return (
                        f"The PDF has {int(pages)} pages. Read it all for the content. The story has exactly {_fixed} "
                        "scenes (the steps rule of this prompt), so one scene per page does not apply: tell what the PDF "
                        f"holds across those {_fixed} scenes."
                    )
                line = _pdf_scene_generation_instruction(
                    label,
                    int(pages),
                    _pdf_layout_mode() if config_channel.is_series_label(label) else "ai",
                )
                if int(p.get("episodes") or 1) > 1:  # t436u: 共 N 集：页还是一页一场，再按 EPISODES 规则分成 N 集
                    line += (
                        f" Then group these page scenes into exactly {p['episodes']} episodes, "
                        "as the EPISODES block says."
                    )
                return line

            # t447u: 「内容主题 / FYI」取代原来的「导向说明」：场景生成（模板 {instruction}）和节目生成都用这一份，
            # 存在这一条的 story_fyi / story_fyi_history / story_fyi_include（建项目时 story_fyi 复制进项目）。
            from gui.prompt_fyi import pack_fyi_note
            from utility import story_fyi as _story_fyi

            _fyi_hist, _fyi_inc = _story_fyi.load_story_fyi(video_detail)
            _fyi_job = {"id": None}
            _fyi_parts: dict = {}

            def _fyi_persist_now() -> None:
                _fyi_job["id"] = None
                try:
                    persist(video_detail, parent=dlg)
                except Exception as exc:  # noqa: BLE001
                    print(f"FYI 没有存下：{exc}")

            def _fyi_changed() -> None:
                if not _fyi_parts:
                    return
                if not _story_fyi.store_story_fyi(
                    video_detail, _fyi_parts["get_text"](), _fyi_parts["get_history"](),
                    bool(_fyi_parts["include_var"].get()),
                ):
                    return
                if _fyi_job["id"] is not None:
                    try:
                        dlg.after_cancel(_fyi_job["id"])
                    except tk.TclError:
                        pass
                try:
                    _fyi_job["id"] = dlg.after(1500, _fyi_persist_now)
                except tk.TclError:
                    _fyi_job["id"] = None

            _fyi_box, _fyi_get_text, _fyi_include_var, _fyi_get_history = pack_fyi_note(
                frm, history=_fyi_hist, pady=(0, 8), include=_fyi_inc,
                title="内容主题 / FYI（场景生成和节目生成都用）", on_change=_fyi_changed,
            )
            _fyi_parts.update(get_text=_fyi_get_text, get_history=_fyi_get_history, include_var=_fyi_include_var)
            # 原来用导向说明 Text 的地方（场景生成、CLI instruction）照旧用 get / delete / insert
            instruction_tx = _story_fyi.FyiTextAdapter(_fyi_get_text, _fyi_box.set_text, _fyi_include_var)
            scene_ui["fyi_get"] = lambda: (_fyi_get_text(), bool(_fyi_include_var.get()))
            scene_ui["fyi_set"] = _fyi_box.set_text

            def _selected_material_kind() -> str:
                mode = material_var.get()
                if mode == "pdf":
                    return "pdf"
                if mode == "image":
                    return "image"
                if mode == "media":
                    if _item_transcript_text(video_detail)[1]:
                        return "transcript"
                    return _media_kind_for_path(_chosen_media_path()) or "audio"
                return "analyzed"

            def _pdf_text_content_now() -> tuple:
                """t275: 「把 PDF 当文字内容」：选中页（页范围已截好）的文字。返回 (全文, 页数, 有文字的页数, 错误说明)。"""
                slide = (_find_gen_video_slide_for_row(video_detail) or "").strip()
                if not slide:
                    return "", 0, 0, "这条没有可用的 PDF。"
                try:
                    eff = pdf_range.effective_pdf(video_detail, slide)
                    from utility import pdf_scene_pages as _psp

                    text, n_pages, n_text = _psp.pdf_text_content(eff)
                except Exception as exc:  # noqa: BLE001
                    return "", 0, 0, str(exc)
                return text, n_pages, n_text, ""

            def _scene_prompt_text_now() -> str:
                sel = (prompt_combo_var.get() or "").strip()
                if not sel or not nb_prompt_choices:
                    return ""
                instr = (instruction_tx.get("1.0", tk.END) or "").strip()
                kind = _selected_material_kind()
                override = None
                _commit_analyzed_draft(video_detail, scene_ui)
                if config_channel.is_step_image_label(sel) or config_channel.is_scene_summary_image_label(sel):
                    _, prompt = self._combined_prompt_text_for_label(
                        video_detail, sel, prompt_params=_scene_prompt_params()
                    )
                    return prompt or ""
                if kind == "image":
                    override = _image_material_override(video_detail)
                elif kind == "pdf" and _pdf_mode_now() == pdf_mode_mod.MODE_TEXT:
                    # t275: 当文字内容：和分析内容同一条提示词路，{content} = 选中页的文字
                    override = _pdf_text_content_now()[0]
                    if not override:
                        return ""
                    kind = "analyzed"
                elif kind == "pdf":
                    cached = _remember_pdf_source()
                    override = cached.get("text") or ""
                    extra = _pdf_instruction_for(sel, int(cached.get("pages") or 0))
                    instr = (instr + "\n\n" + extra).strip() if instr else extra
                elif material_var.get() == "media":
                    media_path = _chosen_media_path()
                    if media_path and not _transcript_beside(media_path)[1]:
                        return ""  # 媒体一律按文字稿处理；没有文字稿就还不能出提示词
                    override = _media_material_override(video_detail, media_path) if media_path else ""
                try:
                    _, prompt = self._combined_prompt_text_for_label(
                        video_detail,
                        sel,
                        instruction=instr,
                        content_override=override,
                        dialogue_mode=(dialogue_mode_var.get() or "").strip(),
                        prompt_params=_scene_prompt_params(),
                    )
                    span = None
                    if kind in ("audio", "video", "transcript"):
                        try:
                            from gui.dl.prompts_notebooklm import clamp_scene_span

                            _prefs = config.load_yt_tools_prefs()
                            span = clamp_scene_span(
                                _prefs.get("scene_gen_span_min"), _prefs.get("scene_gen_span_max")
                            )
                        except Exception:
                            span = None
                    return _prompt_text_for_material(prompt, kind, span) or ""
                except Exception:
                    return ""

            def _copy_selected_scene_prompt(_event=None):
                # t263: 没有人物就没有这份提示词（人物决定谁说话、怎么演）：先按「人物设置」
                from gui.dl.prompts_notebooklm import scene_cast_check as _scene_cast_check

                _cast_ok, _cast_why = _scene_cast_check(video_detail, (prompt_combo_var.get() or "").strip())
                if not _cast_ok:
                    show_auto_close_popup(dlg, "场景生成", _cast_why, kind="error", duration_ms=6000)
                    return
                text = (_scene_prompt_text_now() or "").strip()
                if (
                    not text
                    and material_var.get() == "media"
                    and _find_item_media_file(video_detail)
                    and not _item_transcript_text(video_detail)[1]
                ):
                    show_auto_close_popup(
                        dlg, "生成场景", "这条媒体还没有文字稿。点「场景生成」时会先帮你转录。"
                    )
                    return
                if not text:
                    show_auto_close_popup(dlg, "生成场景", "这一项没有可拷贝的提示词。")
                    return
                _copy_text_to_clipboard(dlg, text)
                show_auto_close_popup(dlg, "生成场景", "场景提示词已拷到剪贴板。")

            if nb_prompt_choices:
                prompt_combo.bind("<<ComboboxSelected>>", _copy_selected_scene_prompt)
                for _w in (step_count_combo, series_total_combo, visual_style_combo):
                    _w.bind("<<ComboboxSelected>>", _copy_selected_scene_prompt, add="+")

            _sync_material_widgets()

            from gui.cli_bridge import bind_screen, match_choice, unbind_screen

            def _unbind_scene_cli(_event=None):
                if _event is not None and getattr(_event, "widget", None) is not dlg:
                    return
                unbind_screen(config.SCREEN_STORY_SCENE)

            def _close_scene_editor():
                if getattr(self, "_scene_content_dialog", None) is dlg:
                    self._scene_content_dialog = None
                _unbind_scene_cli()
                _dismiss_scene_window()

            def _set_lm_early(value: str):
                labels = [opt[0] for opt in nb_prompt_choices]
                matched = match_choice(value, labels)
                if not matched:
                    return False, "unknown LM prompt: " + value + "\nchoices: " + " | ".join(labels)
                _apply_scene_lm_combo(
                    prompt_combo, prompt_combo_var, labels, matched, host=dlg
                )
                return True, f"{matched} — 选LM提示下拉已切换。"

            def _set_style_early(value: str):
                matched = match_choice(value, visual_style_combo_opts)
                if not matched:
                    return False, "unknown style: " + value + "\nchoices: " + " | ".join(visual_style_combo_opts)
                visual_style_var.set(matched)
                return True, matched

            def _set_instruction_early(value: str):
                instruction_tx.delete("1.0", tk.END)
                instruction_tx.insert("1.0", value)
                return True, "instruction set"

            def _get_content_bridge() -> str:
                txw = scene_ui.get("tx")
                if txw is None:
                    return ""
                return (txw.get("1.0", tk.END) or "").strip()

            def _set_content_bridge(value: str):
                txw = scene_ui.get("tx")
                if txw is None:
                    return False, "scene_content 编辑区仍在加载，请几秒后重试"
                try:
                    txw.delete("1.0", tk.END)
                    if value:
                        txw.insert("1.0", value)
                except tk.TclError as exc:
                    return False, f"scene_content set failed: {exc}"
                if value:
                    ok, _msg, parsed = apply_scene_content_from_editor_text(
                        video_detail, value
                    )
                    if ok and parsed is not None:
                        result_holder[0] = parsed
                return True, "scene_content set"

            def _persist_content_bridge():
                txw = scene_ui.get("tx")
                if txw is None:
                    return False, "scene_content 编辑区仍在加载，请几秒后重试"
                raw = (txw.get("1.0", tk.END) or "").strip()
                ok, msg, parsed = apply_scene_content_from_editor_text(
                    video_detail, raw
                )
                if not ok:
                    return False, msg
                result_holder[0] = parsed
                if not persist(video_detail, parent=dlg):
                    return False, "写入频道列表失败"
                if callable(on_saved):
                    try:
                        on_saved()
                    except Exception:
                        pass
                return True, (
                    f"saved {len(parsed or [])} scene(s) to channel list "
                    "(window kept open)"
                )

            _scene_copy_index = [-1]
            scene_ui["_scene_copy_index"] = _scene_copy_index
            _episode_choice = [""]
            scene_ui["_episode_choice"] = _episode_choice

            def _scene_index_button_label_bridge(idx: int) -> str:
                return "All" if idx < 0 else str(idx + 1)

            def _scene_list_for_bridge() -> list | None:
                txw = scene_ui.get("tx")
                if txw is not None:
                    raw = (txw.get("1.0", tk.END) or "").strip()
                    if raw:
                        try:
                            parsed = json.loads(safe_clipboard_json_copy(raw))
                        except (json.JSONDecodeError, TypeError):
                            parsed = None
                        if isinstance(parsed, list) and parsed:
                            return parsed
                scenes = video_detail.get("scene_content") or []
                if isinstance(scenes, list) and scenes:
                    return scenes
                return None

            def _scenes_in_episode_bridge() -> list:
                return _filter_scenes_by_episode(
                    _scene_list_for_bridge() or [], _episode_choice[0]
                )

            def _scene_count_for_bridge() -> int:
                return len(_scenes_in_episode_bridge())

            def _episode_choice_labels_bridge():
                ids = _episode_ids_in_scenes(_scene_list_for_bridge())
                return ["全部"] + ids

            def _sync_episode_button_bridge():
                btn = scene_ui.get("episode_btn")
                if btn is None:
                    return
                try:
                    btn.config(text=_episode_choice_label(_episode_choice[0]))
                except tk.TclError:
                    pass

            def _set_episode_choice_early(value: str):
                raw = (value or "").strip().translate(
                    str.maketrans("０１２３４５６７８９", "0123456789")
                )
                if not raw:
                    return False, "empty episode_choice"
                ids = _episode_ids_in_scenes(_scene_list_for_bridge())
                low = raw.lower().replace(" ", "")
                if low in ("all", "全部", "0", "-1"):
                    _episode_choice[0] = ""
                elif not ids:
                    return False, "当前场景没有 episode，只能选全部"
                elif raw in ids:
                    _episode_choice[0] = raw
                else:
                    return False, (
                        "unknown episode_choice: " + value
                        + "\nchoices: " + " | ".join(_episode_choice_labels_bridge())
                    )
                _scene_copy_index[0] = -1
                _sync_episode_button_bridge()
                btn = scene_ui.get("scene_index_btn")
                if btn is not None:
                    try:
                        btn.config(text=_scene_index_button_label_bridge(-1))
                    except tk.TclError:
                        pass
                return True, f"episode_choice={_episode_choice_label(_episode_choice[0])}"

            def _scene_choice_labels_bridge():
                n = _scene_count_for_bridge()
                return ["All"] + [str(i) for i in range(1, n + 1)]

            def _set_scene_choice_early(value: str):
                raw = (value or "").strip().translate(
                    str.maketrans("０１２３４５６７８９", "0123456789")
                )
                if not raw:
                    return False, "empty scene_choice"
                n = _scene_count_for_bridge()
                low = raw.lower().replace(" ", "")
                if low in ("all", "全部", "0", "-1"):
                    _scene_copy_index[0] = -1
                elif raw.isdigit():
                    i = int(raw)
                    if i < 1:
                        return False, "scene_choice 用 all 或 1/2/3/…"
                    if n > 0 and i > n:
                        return False, f"scene {i} out of range (1..{n})"
                    _scene_copy_index[0] = i - 1
                else:
                    return False, (
                        "unknown scene_choice: " + value
                        + "（用 all / 1 / 2 / …）\nchoices: "
                        + " | ".join(_scene_choice_labels_bridge())
                    )
                btn = scene_ui.get("scene_index_btn")
                if btn is not None:
                    try:
                        btn.config(
                            text=_scene_index_button_label_bridge(_scene_copy_index[0])
                        )
                    except tk.TclError:
                        pass
                scene_msg = (
                    f"scene_choice={_scene_index_button_label_bridge(_scene_copy_index[0])}"
                )
                if _scene_copy_index[0] >= 0:
                    from utility.telegram_session import load_grok_scene_video_nb_index

                    nb_idx = load_grok_scene_video_nb_index()
                    base, var, _ = config_prompt.grok_scene_video_nb_export(nb_idx)
                    copied = self._copy_notebooklm_scene_instruction(
                        parent=dlg,
                        video_detail=video_detail,
                        scenes=_scene_list_for_bridge() or [],
                        nb_mode=base,
                        nb_variant=var,
                        main_character=main_character,
                        channel_path=channel_path or self.channel_path or "",
                        scene_index=_scene_copy_index[0],
                        visual_style=(visual_style_var.get() or "").strip(),
                        episode=_episode_choice[0],
                    )
                    if not copied:
                        return False, (
                            f"{scene_msg}; failed to copy NotebookLM video 提示词 — "
                            "scene_content 需要有效 JSON 数组"
                        )
                    try:
                        nb_label = config_prompt.grok_scene_video_nb_choice_label(nb_idx)
                    except ValueError:
                        nb_label = config_prompt.nb_export_mode_label(base, var)
                    return True, (
                        f"{scene_msg}; copied [{nb_idx}] {nb_label} to clipboard"
                    )
                return True, scene_msg

            def _nb_choice_rows_bridge():
                lang = config.llm_language_label(getattr(self, "language", "") or "")
                return config_prompt.notebooklm_export_flat_choices(lang)

            def _nb_labels_bridge():
                return [row[0] for row in _nb_choice_rows_bridge()]

            def _set_notebooklm_early(value: str):
                rows = _nb_choice_rows_bridge()
                labels = [row[0] for row in rows]
                matched = match_choice(value, labels)
                base = var = ""
                if matched:
                    for label, b, v in rows:
                        if label == matched:
                            base, var = b, v
                            break
                else:
                    parsed = config_prompt.parse_nb_export_choice(value)
                    if parsed:
                        base, var = parsed
                        try:
                            matched = next(
                                label for label, b, v in rows if b == base and v == var
                            )
                        except StopIteration:
                            matched = config_prompt.nb_export_mode_label(base, var)
                if not base:
                    return False, (
                        "unknown NotebookLM export: " + value
                        + "\nchoices: " + " | ".join(labels)
                    )
                scenes = _scene_list_for_bridge()
                if not scenes:
                    return False, (
                        "failed to copy NotebookLM prompt — "
                        "scene_content 需要有效 JSON 数组"
                    )
                copied = self._copy_notebooklm_scene_instruction(
                    parent=dlg,
                    video_detail=video_detail,
                    scenes=scenes,
                    nb_mode=base,
                    nb_variant=var,
                    main_character=main_character,
                    channel_path=channel_path or self.channel_path or "",
                    scene_index=_scene_copy_index[0],
                    visual_style=(visual_style_var.get() or "").strip(),
                    episode=_episode_choice[0],
                )
                if not copied:
                    return False, (
                        "failed to copy NotebookLM prompt — "
                        "scene_content 需要有效 JSON 数组"
                    )
                return True, f"copied {matched} ({base}/{var}) to clipboard"

            # ready=True as soon as the top half exists — scn / scnlm / scnvs must not wait
            # for the large JSON editor + button row to finish building.
            _raise_scene_dialog()
            bind_screen(
                config.SCREEN_STORY_SCENE,
                dlg,
                {
                    "lm": {
                        "get": lambda: (prompt_combo_var.get() or "").strip(),
                        "set": _set_lm_early,
                        "choices": lambda: [opt[0] for opt in nb_prompt_choices],
                    },
                    "style": {
                        "get": lambda: (visual_style_var.get() or "").strip(),
                        "set": _set_style_early,
                        "choices": lambda: list(visual_style_combo_opts),
                    },
                    "instruction": {
                        "get": lambda: (instruction_tx.get("1.0", tk.END) or "").strip(),
                        "set": _set_instruction_early,
                    },
                    "prompt": {
                        "get": _scene_prompt_text_now,
                    },
                    "content": {
                        "get": _get_content_bridge,
                        "set": _set_content_bridge,
                        "persist": _persist_content_bridge,
                    },
                    "scene_choice": {
                        "get": lambda: _scene_index_button_label_bridge(
                            _scene_copy_index[0]
                        ),
                        "set": _set_scene_choice_early,
                        "choices": _scene_choice_labels_bridge,
                    },
                    "episode_choice": {
                        "get": lambda: _episode_choice_label(_episode_choice[0]),
                        "set": _set_episode_choice_early,
                        "choices": _episode_choice_labels_bridge,
                    },
                    "notebooklm": {
                        "get": lambda: "",
                        "set": _set_notebooklm_early,
                        "choices": _nb_labels_bridge,
                    },
                    "cancel": {"click": _close_scene_editor},
                },
            )
            _raise_scene_dialog()
            try:
                loading_lbl.destroy()
            except tk.TclError:
                pass
            scene_ui.update(
                {
                    "prompt_combo_var": prompt_combo_var,
                    "material_var": material_var,
                    "pdf_layout_var": pdf_layout_var,
                    "sync_material_widgets": _sync_material_widgets,
                    "remember_pdf_source": _remember_pdf_source,
                    "prompt_combo": prompt_combo,
                    "nb_prompt_choices": nb_prompt_choices,
                    "commit_prompt_label": _commit_prompt_label,
                    "instruction_tx": instruction_tx,
                    "visual_style_var": visual_style_var,
                    "visual_style_combo_opts": visual_style_combo_opts,
                    "dialogue_mode_var": dialogue_mode_var,
                    "dialogue_mode_opts": dialogue_mode_opts,
                    "pdf_layout_mode": _pdf_layout_mode,
                    "scene_prompt_text_now": _scene_prompt_text_now,
                    "selected_material_kind": _selected_material_kind,
                    "scene_prompt_params": _scene_prompt_params,
                    "pdf_instruction_for": _pdf_instruction_for,
                    "pdf_mode_now": _pdf_mode_now,  # t275: 生成前问 PDF 用法（一页一个场景 / 当文字内容）要用的
                    "pdf_text_content_now": _pdf_text_content_now,
                    "sync_pdf_steps": lambda: (_sync_steps_for_pdf(), _sync_episode_enable()),
                    "pick_cover_image": _pick_cover_image,
                    "chosen_media_path": _chosen_media_path,
                    "read_analyzed_draft": _read_analyzed_draft,
                }
            )
            dlg.after(50, _build_editor_ui_rest)

        def _build_editor_ui_rest():
            prompt_combo_var = scene_ui["prompt_combo_var"]
            prompt_combo = scene_ui["prompt_combo"]
            nb_prompt_choices = scene_ui["nb_prompt_choices"]
            instruction_tx = scene_ui["instruction_tx"]
            visual_style_var = scene_ui["visual_style_var"]
            visual_style_combo_opts = scene_ui["visual_style_combo_opts"]
            material_var = scene_ui["material_var"]
            dialogue_mode_var = scene_ui["dialogue_mode_var"]
            dialogue_mode_opts = scene_ui["dialogue_mode_opts"]
            _remember_pdf_source = scene_ui["remember_pdf_source"]
            _scene_prompt_params = scene_ui["scene_prompt_params"]
            _pdf_instruction_for = scene_ui["pdf_instruction_for"]
            _pdf_mode_now = scene_ui["pdf_mode_now"]
            _pdf_text_content_now = scene_ui["pdf_text_content_now"]
            _sync_pdf_steps = scene_ui["sync_pdf_steps"]
            _pick_cover_image = scene_ui["pick_cover_image"]
            _chosen_media_path = scene_ui["chosen_media_path"]
            _scene_prompt_text_now = scene_ui["scene_prompt_text_now"]
            _selected_material_kind = scene_ui["selected_material_kind"]
            _require_media_transcript = scene_ui["require_media_transcript"]
            scene_source_var = tk.StringVar()
            scene_pos_var = tk.StringVar(value="共 0 条")

            def _refresh_scene_source_label() -> None:
                kind = video_detail.get("scene_source") if isinstance(video_detail, dict) else ""
                try:
                    scene_source_var.set(
                        f"来源：{project_manager.scene_source_label(kind)}"
                    )
                except tk.TclError:
                    pass

            dlg._refresh_scene_source_label = _refresh_scene_source_label
            _refresh_scene_source_label()
            scene_head = ttk.Frame(frm)
            scene_head.pack(anchor=tk.W, fill=tk.X, pady=(0, 2))
            ttk.Label(scene_head, text="scene_content（JSON 数组）").pack(side=tk.LEFT)
            ttk.Label(scene_head, textvariable=scene_pos_var, foreground="#0b57d0").pack(
                side=tk.LEFT, padx=(12, 0)
            )
            ttk.Label(scene_head, textvariable=scene_source_var).pack(side=tk.LEFT, padx=(16, 0))
            tx = scrolledtext.ScrolledText(
                frm, wrap=tk.WORD, width=100, height=5, font=("Consolas", 10)
            )
            tx.pack(fill=tk.X, expand=False, pady=(0, 8))

            _pos_busy = {"on": False}

            def _scene_cursor_offset() -> int:
                n = tx.count("1.0", "insert", "chars")
                if not n:
                    return 0
                return int(n[0] if isinstance(n, tuple) else n)

            def _refresh_scene_pos(_event=None) -> None:
                from utility.scene_json import scene_array_place_label

                try:
                    raw = tx.get("1.0", "end-1c")
                    scene_pos_var.set(scene_array_place_label(raw, _scene_cursor_offset()))
                except tk.TclError:
                    pass

            def _on_scene_text_modified(_event=None) -> None:
                if _pos_busy["on"]:
                    return
                try:
                    if not tx.edit_modified():
                        return
                    _pos_busy["on"] = True
                    tx.edit_modified(False)
                except tk.TclError:
                    return
                finally:
                    _pos_busy["on"] = False
                _refresh_scene_pos()

            tx.bind("<<Modified>>", _on_scene_text_modified, add="+")
            tx.bind("<KeyRelease>", _refresh_scene_pos, add="+")
            tx.bind("<ButtonRelease-1>", _refresh_scene_pos, add="+")
            scene_ui["refresh_scene_pos"] = _refresh_scene_pos
            # t439u: 去掉「双击用剪贴板替换全文」；普通双击 = Tk 默认选词，Ctrl+双击 = 看参考图（见下）
            scene_ui["tx"] = tx

            # t113u: 摘要框(列表行 summary),可编辑;自动摘要完成后刷新
            sum_label = ttk.Label(frm, text="摘要（summary）：")
            sum_label.pack(anchor=tk.W, pady=(0, 2))
            sum_tx = scrolledtext.ScrolledText(frm, wrap=tk.WORD, width=100, height=7, font=("Consolas", 11))
            sum_tx.pack(fill=tk.BOTH, expand=True, pady=(0, 8))
            _sum_state = {"edited": False, "dirty": False}

            def _sum_text() -> str:
                try:
                    return sum_tx.get("1.0", tk.END).strip()
                except tk.TclError:
                    return ""

            def _sum_show(text: str) -> None:
                try:
                    sum_tx.delete("1.0", tk.END)
                    sum_tx.insert("1.0", text or "")
                    sum_tx.edit_modified(False)
                except tk.TclError:
                    pass

            def _sum_status(extra: str = "", color: str = "") -> None:
                try:
                    sum_label.config(text="摘要（summary）：" + extra, foreground=color)
                except tk.TclError:
                    pass

            _s0 = video_detail.get("summary") if isinstance(video_detail, dict) else ""
            _sum_show(_s0 if isinstance(_s0, str) else str(_s0 or ""))

            def _sum_on_key(_e=None):
                _sum_state["edited"] = True
                _sum_state["dirty"] = True
                video_detail["summary"] = _sum_text()  # 「保存」写列表时带上

            def _sum_on_focus_out(_e=None):
                if not _sum_state["dirty"]:
                    return
                _sum_state["dirty"] = False
                video_detail["summary"] = _sum_text()
                try:
                    if self._persist_video_detail_story(video_detail, parent=dlg):
                        print("✅ 摘要已保存")
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ 摘要没有保存:{exc}")

            sum_tx.bind("<KeyRelease>", _sum_on_key, add="+")
            sum_tx.bind("<<Paste>>", lambda e: dlg.after(10, _sum_on_key), add="+")
            sum_tx.bind("<FocusOut>", _sum_on_focus_out, add="+")

            def _sum_view_start():
                _sum_state["edited"] = False
                _sum_status("生成中…", "#1a4fa0")
                if not _sum_text():
                    _sum_show("生成中…")

            def _sum_view_done(text: str):
                if _sum_state["edited"]:
                    _sum_status("新摘要已生成，但你正在编辑，没有覆盖。", "#b06000")
                    return False
                _sum_show(text)
                _sum_status("已自动生成并保存。", "#0a6b0a")
                return True

            def _sum_view_fail(msg: str):
                if _sum_text() == "生成中…":
                    _sum_show("")
                _sum_status(f"生成失败：{msg}"[:120], "#b00020")

            scene_ui["summary_view"] = {"start": _sum_view_start, "done": _sum_view_done, "fail": _sum_view_fail}

            def _sum_set_from_review(text: str) -> None:
                """t168u: 生成查看里选了某个摘要：写进摘要框和 summary，并保存。"""
                _sum_state["edited"] = False
                _sum_state["dirty"] = False
                _sum_show(text)
                video_detail["summary"] = text
                _sum_status("已从生成查看选定并保存。", "#0a6b0a")
                try:
                    self._persist_video_detail_story(video_detail, parent=dlg)
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ 摘要没有保存:{exc}")

            scene_ui["summary_set"] = _sum_set_from_review
            if callable(scene_ui.get("sync_scene_json_height")):
                scene_ui["sync_scene_json_height"]()  # 打开时就在分析报告页：直接 25 行

            def _fill_scene_editor_rest():
                _SCENE_JSON_CHUNK = 1024

                def _insert_scene_json_chunked(scene_json: str, pos: int = 0) -> None:
                    """Small slices so Tk can pump the CLI bridge between inserts."""
                    if not scene_json:
                        return
                    end = min(pos + _SCENE_JSON_CHUNK, len(scene_json))
                    try:
                        if pos == 0:
                            tx.insert("1.0", scene_json[pos:end])
                        else:
                            tx.insert(tk.END, scene_json[pos:end])
                    except tk.TclError:
                        return
                    if end < len(scene_json):
                        dlg.after(
                            5,
                            lambda e=end, s=scene_json: _insert_scene_json_chunked(s, e),
                        )

                def _sync_tx_from_video_detail() -> None:
                    """Show video_detail.scene_content in editor (no validation)."""
                    try:
                        if (tx.get("1.0", tk.END) or "").strip():
                            return
                    except tk.TclError:
                        return
                    scenes = video_detail.get("scene_content") or []
                    if not isinstance(scenes, list) or not scenes:
                        return

                    def _worker() -> None:
                        try:
                            scene_json = json.dumps(scenes, ensure_ascii=False, indent=2)
                        except Exception:
                            scene_json = ""
                        if not scene_json:
                            return
                        try:
                            dlg.after(
                                0,
                                lambda s=scene_json: _insert_scene_json_chunked(s, 0),
                            )
                        except tk.TclError:
                            pass

                    import threading

                    threading.Thread(
                        target=_worker, daemon=True, name="scene-json-dump"
                    ).start()

                scene_ui["_sync_tx_from_video_detail"] = _sync_tx_from_video_detail
                dlg.after_idle(_sync_tx_from_video_detail)

                def _fill_scene_editor_rest_body():
                    def _scene_list_from_editor() -> list | None:
                        raw = (tx.get("1.0", tk.END) or "").strip()
                        if not raw:
                            return None
                        try:
                            parsed = json.loads(safe_clipboard_json_copy(raw))
                        except (json.JSONDecodeError, TypeError):
                            return None
                        if not isinstance(parsed, list):
                            return None
                        return parsed if parsed else None

                    btn_row = ttk.Frame(scene_ui["action_bar"])
                    btn_row.pack(side=tk.LEFT)

                    _scene_copy_index = scene_ui["_scene_copy_index"]
                    _episode_choice = scene_ui["_episode_choice"]

                    def _scene_index_button_label(idx: int) -> str:
                        return "All" if idx < 0 else str(idx + 1)

                    def _scenes_in_episode() -> list:
                        return _filter_scenes_by_episode(
                            _scene_list_from_editor() or [], _episode_choice[0]
                        )

                    def _scene_count() -> int:
                        return len(_scenes_in_episode())

                    def _scene_choice_labels():
                        n = _scene_count()
                        return ["All"] + [str(i) for i in range(1, n + 1)]

                    def _episode_choice_labels():
                        return ["全部"] + _episode_ids_in_scenes(_scene_list_from_editor())

                    def _sync_choice_buttons():
                        try:
                            episode_btn.config(text=_episode_choice_label(_episode_choice[0]))
                        except (NameError, tk.TclError):
                            pass
                        try:
                            scene_index_btn.config(
                                text=_scene_index_button_label(_scene_copy_index[0])
                            )
                        except (NameError, tk.TclError):
                            pass





                    def _busy(btn):
                        try:
                            btn.config(state=tk.DISABLED)
                            dlg.config(cursor="watch")
                            dlg.update_idletasks()
                        except tk.TclError:
                            pass

                    def _idle(btn):
                        try:
                            btn.config(state=tk.NORMAL)
                            dlg.config(cursor="")
                        except tk.TclError:
                            pass

                    def _on_smart_saved():
                        """场景生成成功并保存之后：照旧 on_saved，再自动打开项目名称建议。"""
                        try:  # t168u: 这一次的场景追加进生成历史
                            from gui.dl import gen_history
                            _sc = video_detail.get("scene_content")
                            gen_history.record(
                                video_detail, "scene_sets",
                                gen_history.display_backend(scene_ui.get("last_text_backend") or "?"),
                                _sc if isinstance(_sc, list) else [],
                            )
                        except Exception as exc:  # noqa: BLE001
                            print(f"⚠️ 场景没有记进历史:{exc}")
                        if callable(on_saved):
                            on_saved()
                        refresh_source = getattr(dlg, "_refresh_scene_source_label", None)
                        if callable(refresh_source):
                            try:
                                refresh_source()
                            except Exception:  # noqa: BLE001
                                pass
                        try:  # t276: 动态生成人物：人物栏已整个换成内容里的人 → 演员栏先照这份显示（不留原来的人）
                            from utility import cast_preset as _cast_dyn_saved

                            _panel_now = scene_ui.get("actor_panel")
                            if _panel_now is not None and _cast_dyn_saved.dynamic_cast_enabled(video_detail):
                                from utility.cast_consolidate import clean_cast_text as _clean_cast_text

                                _new_cast = _clean_cast_text(str(video_detail.get("story_actors") or ""))  # t278: 人物栏不带括号
                                if _new_cast != _panel_now.get_text():
                                    _panel_now.set_text(_new_cast, notify=False)
                        except Exception as exc:  # noqa: BLE001
                            print(f"演员栏：没有换成新的人物 {exc}")
                        sync_cast = scene_ui.get("sync_cast_from_scenes")
                        if callable(sync_cast):
                            dlg.after(100, sync_cast)  # 场景生成后：演员栏 = 场景里出现的人
                        offer = scene_ui.get("offer_title_suggest")
                        if callable(offer):
                            dlg.after(300, offer)
                        # t112u: 同时在后台另调一次 LLM 生成摘要,写进 summary(不挡名称建议窗)
                        try:
                            self._auto_summarize_story(
                                dlg, video_detail, _story_scene_list(video_detail, scene_ui),
                                _story_analysis_text(video_detail, scene_ui),
                                view=scene_ui.get("summary_view"),
                            )
                        except Exception as exc:  # noqa: BLE001
                            print(f"⚠️ 自动摘要没有启动:{exc}")

                    def _ask_scene_text_backend(parent, text_only_blocked: bool = False, pdf_source: bool = False, ask_span: bool = False, current_index: int = 0, current_caption: str = ""):
                        """t119u/t121u: 场景生成前选 Grok / Gemini / DeepSeek / Strata / FFmpeg（记住上次；DeepSeek 直接调 API）。取消 / Esc 返回空串。
                        音视频（含文字稿）只许 Grok / Gemini / FFmpeg。FFmpeg 按声音里的长停顿分场，不调语言模型。
                        PDF 时 Strata 可以一页一看，DeepSeek 不行。
                        音视频再选一场的最短、最长秒数。光标在某一条上时，可以只把这一条再拆细。
                        返回 (后端, (最短, 最长) 或 None, 要拆的第几条或 0)。"""
                        from gui.dl.prompts_notebooklm import SCENE_SPAN_DEFAULT, SCENE_SPAN_MAXS, SCENE_SPAN_MINS, clamp_scene_span

                        pref_key = "scene_gen_text_backend"
                        try:
                            prefs = config.load_yt_tools_prefs()
                            last = str(prefs.get(pref_key) or "grok").lower()
                        except Exception:
                            prefs = {}
                            last = "grok"
                        if last not in ("grok", "gemini", "deepseek", "strata", "ffmpeg"):
                            last = "grok"
                        text_only = ("deepseek",) if pdf_source else ("deepseek", "strata")  # 不能带 PDF / 音视频附件（Strata 的 PDF 按页看图）
                        if text_only_blocked and last in text_only:
                            last = "grok"
                        box = tk.Toplevel(parent)
                        box.title("场景生成")
                        box.transient(parent)
                        box.resizable(False, False)
                        res = {"v": ""}
                        span_pick = {"v": None}
                        split_pick = {"v": 0}
                        mode = tk.StringVar(value="all")
                        show_span = ask_span or current_index >= 1
                        ttk.Label(box, text="用哪个生成场景文字？", font=("Microsoft YaHei UI", 11)).pack(padx=20, pady=(14, 8))
                        if current_index >= 1:
                            cap = (current_caption or "").strip()
                            if len(cap) > 18:
                                cap = cap[:18] + "…"
                            which = f"当前第 {current_index} 条" + (f" · {cap}" if cap else "")
                            mode_box = ttk.Frame(box)
                            mode_box.pack(padx=20, pady=(0, 8), anchor=tk.W)
                            ttk.Radiobutton(mode_box, text="全部重新生成", variable=mode, value="all").pack(anchor=tk.W)
                            ttk.Radiobutton(
                                mode_box, text=f"只把{which}再拆细", variable=mode, value="one",
                            ).pack(anchor=tk.W)
                        row = ttk.Frame(box)
                        row.pack(padx=20, pady=(0, 8 if show_span else 14))
                        span_boxes = {}

                        def pick(v):
                            if v == "ffmpeg" and not ask_span:
                                return
                            if text_only_blocked and v in text_only and mode.get() != "one":
                                return
                            res["v"] = v
                            remembered = {pref_key: v}
                            if show_span and span_boxes:
                                lo_s, hi_s = clamp_scene_span(
                                    str(span_boxes["lo"].get()).replace("秒", ""),
                                    str(span_boxes["hi"].get()).replace("秒", ""),
                                )
                                span_pick["v"] = (lo_s, hi_s)
                                remembered["scene_gen_span_min"] = lo_s
                                remembered["scene_gen_span_max"] = hi_s
                            if mode.get() == "one" and current_index >= 1:
                                split_pick["v"] = current_index
                            try:
                                config.save_yt_tools_prefs(remembered)
                            except Exception as exc:
                                print(f"⚠️ 场景生成选择没有记下：{exc}")
                            box.destroy()

                        btns = {}
                        media_source = bool(ask_span)
                        backend_choices = [("grok", "Grok"), ("gemini", "Gemini"), ("deepseek", "DeepSeek"), ("strata", "Strata")]
                        if media_source:
                            backend_choices.append(("ffmpeg", "FFmpeg"))
                        for v, txt in backend_choices:
                            btns[v] = ttk.Button(row, text=txt, width=10, command=lambda v=v: pick(v))
                            btns[v].pack(side=tk.LEFT, padx=6)
                            if text_only_blocked and v in text_only:
                                btns[v].state(["disabled"])
                        if last == "ffmpeg" and not media_source:
                            last = "grok"
                        if text_only_blocked:
                            ttk.Label(
                                box,
                                text=("素材是 PDF：DeepSeek 不支持；Strata 一页一页看图，一页一个场景" if pdf_source
                                      else "音视频生成场景用 Grok、Gemini 或 FFmpeg。FFmpeg 按声音里的长停顿分场，不看文字意思。只拆当前这一条时，语言模型都可以，因为只把这一场的文字送进去。"),
                                foreground="gray40",
                            ).pack(padx=20, pady=(0, 6 if show_span else 12))
                        if show_span:
                            lo0, hi0 = clamp_scene_span(
                                prefs.get("scene_gen_span_min", SCENE_SPAN_DEFAULT[0]),
                                prefs.get("scene_gen_span_max", SCENE_SPAN_DEFAULT[1]),
                            )
                            span_row = ttk.Frame(box)
                            span_row.pack(padx=20, pady=(0, 4))
                            ttk.Label(span_row, text="一场最短").pack(side=tk.LEFT)
                            min_box = ttk.Combobox(span_row, width=9, state="readonly")
                            min_box.pack(side=tk.LEFT, padx=(6, 14))
                            ttk.Label(span_row, text="一场最长").pack(side=tk.LEFT)
                            max_box = ttk.Combobox(span_row, width=9, state="readonly")
                            max_box.pack(side=tk.LEFT, padx=(6, 0))
                            span_boxes["lo"] = min_box
                            span_boxes["hi"] = max_box
                            guard = {"on": False}

                            def _sec(text) -> float:
                                return float(str(text).replace("秒", "").strip())

                            def _show_min(hi_n: int) -> None:
                                allowed = [m for m in SCENE_SPAN_MINS if m * 2 <= hi_n + 0.02]
                                min_box["values"] = [f"{m:.2f} 秒" for m in allowed]
                                cur = _sec(min_box.get()) if min_box.get() else lo0
                                if not any(abs(cur - m) < 0.02 for m in allowed):
                                    cur = allowed[-1]
                                else:
                                    cur = min(allowed, key=lambda m: abs(m - cur))
                                min_box.set(f"{cur:.2f} 秒")

                            def _show_max(lo_n: float) -> None:
                                allowed = [m for m in SCENE_SPAN_MAXS if lo_n * 2 <= m + 0.02]
                                max_box["values"] = [f"{m:.2f} 秒" for m in allowed]
                                cur = _sec(max_box.get()) if max_box.get() else hi0
                                if not any(abs(cur - m) < 0.02 for m in allowed):
                                    cur = allowed[0]
                                else:
                                    cur = min(allowed, key=lambda m: abs(m - cur))
                                max_box.set(f"{cur:.2f} 秒")

                            def _on_max(_e=None):
                                if guard["on"]:
                                    return
                                guard["on"] = True
                                try:
                                    _show_min(_sec(max_box.get()))
                                finally:
                                    guard["on"] = False

                            def _on_min(_e=None):
                                if guard["on"]:
                                    return
                                guard["on"] = True
                                try:
                                    _show_max(_sec(min_box.get()))
                                finally:
                                    guard["on"] = False

                            max_box.set(f"{hi0:.2f} 秒")
                            _show_max(lo0)
                            min_box.set(f"{lo0:.2f} 秒")
                            _show_min(hi0)
                            min_box.bind("<<ComboboxSelected>>", _on_min)
                            max_box.bind("<<ComboboxSelected>>", _on_max)
                            ttk.Label(
                                box,
                                text="秒数对上 MiniMax 的帧长。最长可选 30.17、40.58、45.25 秒。最短不超过最长的一半。默认最长 45.25 秒。",
                                foreground="gray40",
                            ).pack(padx=20, pady=(0, 12))

                        def _sync_backend_buttons(*_a):
                            splitting = mode.get() == "one"
                            for name, button in btns.items():
                                blocked = text_only_blocked and name in text_only and not splitting
                                if name == "ffmpeg" and not ask_span:
                                    blocked = True
                                button.state(["disabled"] if blocked else ["!disabled"])

                        if current_index >= 1:
                            mode.trace_add("write", _sync_backend_buttons)
                        ttk.Button(row, text="取消", width=8, command=box.destroy).pack(side=tk.LEFT, padx=6)
                        box.bind("<Escape>", lambda _e: box.destroy())
                        box.bind("<Return>", lambda _e: pick(last))
                        btns[last].focus_set()
                        try:
                            btns[last].configure(default="active")
                        except tk.TclError:
                            pass
                        box.update_idletasks()
                        try:
                            x = parent.winfo_rootx() + (parent.winfo_width() - box.winfo_width()) // 2
                            y = parent.winfo_rooty() + (parent.winfo_height() - box.winfo_height()) // 3
                            box.geometry(f"+{max(0, x)}+{max(0, y)}")
                        except tk.TclError:
                            pass
                        box.grab_set()
                        parent.wait_window(box)
                        return res["v"], span_pick["v"], split_pick["v"]

                    def on_smart_generate():
                        _commit_analyzed_draft(video_detail, scene_ui)
                        try:
                            persist(video_detail, parent=dlg)
                        except Exception:
                            pass
                        label = (prompt_combo_var.get() or "").strip()
                        user_instr = (instruction_tx.get("1.0", tk.END) or "").strip()
                        _pdf_raw_instr = user_instr  # t272: 用户自己写的说明（还没加 PDF 页数 / 材料说明）
                        # t447u / t263: 生成前检查人物：没有人物就不生成，请先按「人物设置」；
                        # 故事表演必须有讲员，动态生成人物也不能跳过检查。
                        from utility import cast_preset as _cast_preset

                        _cast_mode = _cast_preset.mode_for_label(label)
                        _cast_block = ""
                        if _cast_mode and (_cast_mode == "story_act" or not _cast_preset.dynamic_cast_enabled(video_detail)):  # t272: 勾了「动态生成人物」不拦
                            _panel = scene_ui.get("actor_panel")
                            _cast_now = (_panel.get_text() if _panel is not None
                                         else str(video_detail.get("story_actors") or ""))
                            _ok, _why = _cast_preset.validate_cast_for_mode(_cast_mode, _cast_now)
                            if not _ok:
                                _cast_block = _why
                        kind = _selected_material_kind()
                        override = None
                        pdf_text_mode = False  # t275: 「把 PDF 当文字内容」
                        if config_channel.is_scene_summary_image_label(label):
                            # 场景总图不调 LLM / 图片 API：按编辑区（或已存）的 scene_content 出提示词。
                            scenes = _parse_scene_json_list(tx.get("1.0", tk.END) or "") or []
                            params = dict(_scene_prompt_params())
                            if scenes:
                                params["scenes"] = scenes
                            _, img_prompt = self._combined_prompt_text_for_label(
                                video_detail, label, prompt_params=params
                            )
                            if not (img_prompt or "").strip():
                                messagebox.showwarning(
                                    "场景总图",
                                    "这一条还没有场景（scene_content 为空）。\n先用其他模板生成场景，再选「场景总图」。",
                                    parent=dlg,
                                )
                                return
                            def _on_scene_summary_image(pil_img):
                                ok, dest, _err = save_pil_image_to_cover_array(
                                    pil_img,
                                    video_detail,
                                    channel=self._channel_config_key(),
                                    filename_hint="scene_summary",
                                )
                                if ok and dest:
                                    persist(video_detail, parent=dlg)
                                    drop_ctx2 = getattr(dlg, "_summary_drop_ctx", None)
                                    refresh_media = (
                                        drop_ctx2.get("refresh_feature_media_row")
                                        if isinstance(drop_ctx2, dict)
                                        else None
                                    )
                                    if callable(refresh_media):
                                        try:
                                            refresh_media()
                                        except Exception:
                                            pass
                                    show_auto_close_popup(
                                        dlg,
                                        "场景总图",
                                        f"返回的图片已保存到封面列表：\n{os.path.basename(dest)}",
                                    )

                            # 不调图片 API：打开 LLM 手动窗口（提示词在左），人把提示词拿去处理。
                            # 返回的图片会通过 on_image_response 回调保存到 cover_image 数组。
                            self.llm_api.show_manual_window(
                                img_prompt, "", on_image_response=_on_scene_summary_image
                            )
                            return
                        if config_channel.is_step_image_label(label):
                            # 图片分解不调 LLM / 图片 API：给出提示词 + 封面图片，用户自己带到 AI 图片工具。
                            img = (_find_gen_video_webp_for_row(video_detail) or "").strip()
                            if not img:
                                if messagebox.askyesno(
                                    "图片分解",
                                    "这一条还没有封面图片。现在选一张吗？",
                                    parent=dlg,
                                ):
                                    _pick_cover_image()
                                img = (_find_gen_video_webp_for_row(video_detail) or "").strip()
                                if not img:
                                    return
                            step_params = _scene_prompt_params()
                            _, img_prompt = self._combined_prompt_text_for_label(
                                video_detail, label, prompt_params=step_params
                            )
                            try:
                                step_no = max(1, int(step_params.get("steps") or 1))
                            except (TypeError, ValueError):
                                step_no = 1
                            scene_list = _parse_scene_json_list(tx.get("1.0", tk.END) or "") or []
                            style_now = str(
                                step_params.get("visual_style")
                                or project_manager.LAST_VISUAL_STYLE
                                or ""
                            )

                            # 第 2 步的提示词：沿用「生场视频」的提示词构建函数，选项用默认
                            # （单画面、不加背景文字、风格不变、不指定运镜和动画），按第 k 场的内容拼。
                            video_scene = (
                                [scene_list[step_no - 1]] if step_no <= len(scene_list) else []
                            )
                            saved_video = (project_manager.PROJECT_CONFIG or {}).get("video_prompt")
                            video_narrative = "story"
                            video_text = "erase"
                            if isinstance(saved_video, dict):
                                picked = saved_video.get("narrative")
                                if picked in {k for k, _ in config_prompt.SLIDE_FLOW_NARRATIVE_CHOICES}:
                                    video_narrative = picked
                                picked_text = saved_video.get("text")
                                if picked_text in {k for k, _ in config_prompt.FLOW_CAPTION_CHOICES}:
                                    video_text = picked_text
                            video_prompt = config_prompt.build_video_flow_prompt(
                                frames="one",
                                background="none",
                                evolve="keep",
                                visual_style=style_now,
                                scene_content=video_scene,
                                language=getattr(self, "language", "") or "",
                                host_narrator=_project_look_from_row(video_detail)[2],
                                narrative=video_narrative,
                                text=video_text,
                                use_actor=bool(saved_video.get("actor")) if isinstance(saved_video, dict) else False,
                                develop=config_prompt.video_kind_develop(
                                    saved_video.get("video_kind") if isinstance(saved_video, dict) else "speak",
                                    saved_video.get("develop") if isinstance(saved_video, dict) else "",
                                ),
                            )

                            def _on_workflow_image(step_idx, step_title, pil_img):
                                ok, dest, _err = save_pil_image_to_cover_array(
                                    pil_img,
                                    video_detail,
                                    channel=self._channel_config_key(),
                                    filename_hint=f"step_{step_no}_{step_idx + 1}",
                                )
                                if ok and dest:
                                    persist(video_detail, parent=dlg)
                                    drop_ctx2 = getattr(dlg, "_summary_drop_ctx", None)
                                    refresh_media = (
                                        drop_ctx2.get("refresh_feature_media_row")
                                        if isinstance(drop_ctx2, dict)
                                        else None
                                    )
                                    if callable(refresh_media):
                                        try:
                                            refresh_media()
                                        except Exception:
                                            pass
                                    return dest
                                return None

                            # 两步手动流程（LLM 手动窗口，不调任何图片 / 视频 API）：
                            # 第 1 步：提示词在左，封面图片在右，做第 k 步细节图；
                            # 第 2 步：用第 1 步的图做视频，只放提示词（那张图已经在 AI 工具里）。
                            # 返回的图片会通过 on_image_response 回调保存到 cover_image 数组。
                            results = self.llm_api.show_manual_workflow(
                                [
                                    {
                                        "title": f"封面图 → 第 {step_no} 步细节图",
                                        "system": img_prompt,
                                        "images": [img],
                                    },
                                    {
                                        "title": f"第 {step_no} 步的图 → 视频",
                                        "system": video_prompt,
                                    },
                                ],
                                title="图片分解",
                                on_image_response=_on_workflow_image,
                            )
                            saved_any = any(
                                r.get("saved_path") for r in results if isinstance(r, dict)
                            )
                            if saved_any:
                                show_auto_close_popup(
                                    dlg,
                                    "图片分解",
                                    "返回的图片已保存到封面列表。",
                                )
                            return
                        if kind == "image":
                            override = _image_material_override(video_detail)
                        elif kind == "pdf":
                            cached = _remember_pdf_source()
                            if not (cached.get("text") or "").strip():
                                messagebox.showwarning(
                                    "PDF",
                                    "这条没有可用的 PDF。" + (f"\n\n{cached['error']}" if cached.get("error") else ""),
                                    parent=dlg,
                                )
                                return
                            # t275: 先问：一页一个场景（每页当图），还是把 PDF 当文字内容（提取文字、整个故事来理解）。
                            # 上一次的选择只当默认选中，每次都问；取消 = 不生成。
                            _slide_now = (_find_gen_video_slide_for_row(video_detail) or "").strip()
                            _s0, _e0, _t0 = pdf_range.get_range(video_detail, _slide_now)
                            _ptext, _pn, _pnt, _perr = _pdf_text_content_now()
                            _mode = pdf_mode_mod.ask_pdf_scene_mode(
                                dlg,
                                pdf_name=os.path.basename(_slide_now),
                                range_text=(f"第 {_s0}–{_e0} 页" if _e0 else "全部页"),
                                pages=int(cached.get("pages") or _pn or 0),
                                text_chars=len(_ptext or ""),
                                last=_pdf_mode_now(),
                            )
                            if not _mode:
                                return  # 取消 / Esc
                            pdf_mode_mod.remember_mode(video_detail, _mode)
                            try:
                                persist(video_detail, parent=dlg)
                            except Exception as exc:  # noqa: BLE001
                                print(f"⚠️ PDF 生成方式没有记下：{exc}")
                            _sync_pdf_steps()  # 步数「不用」的提示只在一页一个场景时显示（同时刷新共 N 集能不能选）
                            if _mode == pdf_mode_mod.MODE_TEXT:
                                pdf_text_mode = True
                                override = _ptext  # 和分析内容同一条提示词路：{content} = 选中页的文字
                                kind = "analyzed"
                            else:
                                override = cached["text"]
                                extra = _pdf_instruction_for(label, int(cached.get("pages") or 0))
                                user_instr = (user_instr + "\n\n" + extra).strip() if user_instr else extra
                        elif material_var.get() == "media":
                            media_path = _chosen_media_path()
                            if not media_path:
                                messagebox.showwarning(
                                    "媒体",
                                    "还没有可用的音频或视频。\n\n"
                                    "点一下材料列表里的「语音概览」，或把音频 / mp4 文件拖进材料区。",
                                    parent=dlg,
                                )
                                return
                            if not _require_media_transcript(media_path):
                                return
                            kind = _selected_material_kind()
                            override = _media_material_override(video_detail, media_path)
                        attachment = ""
                        pdf_original = ""
                        pdf_source_range = None  # t271: 场景生成用的页范围，和场景一起存（scene_source_range）
                        if kind == "pdf" or pdf_text_mode:
                            # t267: 附件只带选中的页（选了范围 = 截出来的新 PDF）；场景来源仍记原文件，页范围按它找
                            # t275: 当文字内容时不带附件（文字已经在 {content} 里），来源和页范围照记（手动「图片对场景」要用）
                            pdf_original = _find_gen_video_slide_for_row(video_detail) or ""
                            try:
                                _eff_pdf = pdf_range.effective_pdf(video_detail, pdf_original)
                                if not pdf_text_mode:
                                    attachment = _eff_pdf
                            except pdf_range.PdfRangeError as exc:
                                messagebox.showwarning("PDF", f"页范围用不了，没有生成场景：\n{exc}", parent=dlg)
                                return
                            pdf_source_range = pdf_range.source_range_record(video_detail, pdf_original)
                        elif kind == "image":
                            attachment = _find_gen_video_webp_for_row(video_detail)
                        elif material_var.get() == "media" and kind != "transcript":
                            # 有文字稿就直接用文字稿，不再附媒体；没有再附媒体本身。
                            attachment = _find_item_media_file(video_detail)
                        source_kind = project_manager.SCENE_SOURCE_TEXT
                        source_path = ""
                        if kind == "pdf" or pdf_text_mode:
                            source_kind = project_manager.SCENE_SOURCE_PDF
                            source_path = pdf_original or attachment or ""
                        elif kind == "image":
                            source_kind = project_manager.SCENE_SOURCE_INFOGRAPHIC
                            source_path = attachment or ""
                        elif material_var.get() == "media":
                            source_path = _chosen_media_path() or ""
                            source_kind = (
                                project_manager.SCENE_SOURCE_VIDEO
                                if _media_kind_for_path(source_path) == "video"
                                else project_manager.SCENE_SOURCE_AUDIO
                            )
                        from utility.scene_json import scene_array_index

                        _raw_now = tx.get("1.0", "end-1c")
                        _split_index = scene_array_index(_raw_now, _scene_cursor_offset())
                        _split_scenes = _parse_scene_json_list(_raw_now) or []
                        _split_caption = ""
                        if (
                            not (1 <= _split_index <= len(_split_scenes))
                            or not isinstance(_split_scenes[_split_index - 1], dict)
                        ):
                            _split_index = 0
                        else:
                            _split_caption = str(_split_scenes[_split_index - 1].get("caption") or "")
                        backend, span, split_at = _ask_scene_text_backend(
                            dlg,
                            text_only_blocked=material_var.get() == "media"
                            or self.llm_api.__class__._attachment_kind(attachment or "")
                            in ("pdf", "audio", "video"),
                            pdf_source=self.llm_api.__class__._attachment_kind(attachment or "") == "pdf",
                            ask_span=source_kind in (
                                project_manager.SCENE_SOURCE_AUDIO,
                                project_manager.SCENE_SOURCE_VIDEO,
                            ),
                            current_index=_split_index,
                            current_caption=_split_caption,
                        )
                        if not backend:
                            return  # 取消 / Esc
                        if backend != "ffmpeg" and _cast_block:
                            show_auto_close_popup(dlg, "场景生成", _cast_block, kind="error", duration_ms=6000)
                            return
                        if span:
                            video_detail["scene_span_min"] = float(span[0])
                            video_detail["scene_span_max"] = float(span[1])
                            _span_pp = video_detail.get(project_manager.PROJECT_PROFILE_KEY)
                            if isinstance(_span_pp, dict):
                                _span_pp["scene_span_min"] = float(span[0])
                                _span_pp["scene_span_max"] = float(span[1])
                        if split_at:
                            self._split_current_scene_async(
                                dlg,
                                video_detail,
                                _split_scenes,
                                split_at,
                                text_backend=backend,
                                span=span,
                                set_scene_json=lambda merged: (tx.delete("1.0", tk.END), tx.insert("1.0", merged)),
                                on_busy=lambda: _busy(smart_btn),
                                on_idle=lambda: _idle(smart_btn),
                                persist_fn=persist,
                                on_saved=_on_smart_saved,
                                scene_source=source_kind,
                                scene_source_path=source_path,
                            )
                            return
                        source_note = _prompt_text_for_material(" ", kind, span).strip()
                        if source_note:
                            user_instr = (user_instr + "\n\n" + source_note).strip() if user_instr else source_note
                            _pdf_raw_instr = (_pdf_raw_instr + "\n\n" + source_note).strip() if _pdf_raw_instr else source_note
                        scene_ui["last_text_backend"] = backend
                        self._run_scene_smart_generate_async(
                            dlg,
                            video_detail,
                            label,
                            lambda merged: (tx.delete("1.0", tk.END), tx.insert("1.0", merged)),
                            get_scene_json=lambda: tx.get("1.0", tk.END),
                            get_instruction=lambda instr=user_instr: instr,
                            on_busy=lambda: _busy(smart_btn),
                            on_idle=lambda: _idle(smart_btn),
                            persist_fn=persist,
                            on_saved=_on_smart_saved,
                            on_title_updated=on_title_updated,
                            content_override=override,
                            dialogue_mode=(dialogue_mode_var.get() or "").strip(),
                            attachment=attachment,
                            prompt_params=_scene_prompt_params(),
                            text_backend=backend,
                            scene_source=source_kind,
                            scene_source_path=source_path,
                            scene_source_range=pdf_source_range if source_kind == project_manager.SCENE_SOURCE_PDF else None,
                            pdf_user_instruction=_pdf_raw_instr,  # t272: Strata 一页一页时用（没有「共 n 页 n 场」那句）
                        )

                    def on_persist_keep_open():
                        raw = (tx.get("1.0", tk.END) or "").strip()
                        ok, msg, parsed = apply_scene_content_from_editor_text(
                            video_detail, raw
                        )
                        if not ok:
                            return False, msg
                        from utility.scene_shot import missing_shots

                        if missing_shots(_parse_scene_json_list(raw)):  # t440u: 补了 shot → 编辑框也显示出来
                            try:
                                _view = tx.yview()
                                tx.delete("1.0", tk.END)
                                tx.insert("1.0", json.dumps(parsed, ensure_ascii=False, indent=2))
                                tx.yview_moveto(_view[0])
                            except tk.TclError:
                                pass
                        result_holder[0] = parsed
                        if not persist(video_detail, parent=dlg):
                            return False, "写入频道列表失败"
                            if callable(on_saved):
                                try:
                                    on_saved()
                                except Exception:
                                    pass
                        sync_cast = scene_ui.get("sync_cast_from_scenes")
                        if callable(sync_cast):
                            sync_cast()  # 手改 JSON 保存后：演员栏按场景重排
                        return True, (
                            f"saved {len(parsed or [])} scene(s) to channel list "
                            "(window kept open)"
                        )

                    def on_confirm():
                        raw = (tx.get("1.0", tk.END) or "").strip()
                        if not raw:
                            if not messagebox.askyesno(
                                "清空场景",
                                "内容为空，将删除本条 scene_content。继续？",
                                parent=dlg,
                            ):
                                return
                            video_detail.pop("scene_content", None)
                            result_holder[0] = []
                        else:
                            ok, msg, parsed = apply_scene_content_from_editor_text(
                                video_detail, raw
                            )
                            if not ok:
                                show_auto_close_popup(
                                    dlg,
                                    "JSON 无效",
                                    msg,
                                    kind="error",
                                )
                                return
                            result_holder[0] = parsed
                        if not persist(video_detail, parent=dlg):
                            return
                        _dismiss_scene_window()
                        if callable(on_saved):
                            on_saved()

                    # t268: 五个动作按钮比原来大约 30%（字号 10、padding (10, 8)、不再定死 width=6 —— 汉字比 "0" 宽，原来被截），
                    # 大小在 gui/dl/gen_row.py 定
                    smart_style = gen_row_mod.configure_button_style()
                    ttk.Style().configure(
                        "StoryMidAction.TButton",
                        font=("Microsoft YaHei UI", 9, "bold"),
                        padding=(4, 3),
                    )
                    smart_btn = ttk.Button(
                        scene_ui["prompt_combo"].master,
                        text="场景生成",
                        command=on_smart_generate,
                        style=smart_style,
                    )
                    # 方案下拉在前,中间一道和前面同宽的分隔,场景生成按钮在后
                    _smart_sep = ttk.Separator(scene_ui["prompt_combo"].master, orient="vertical")
                    scene_ui["gen_row"].add(_smart_sep, "sep", fill=tk.Y, padx=gen_row_mod.SEPARATOR_PADX)
                    def _on_program_btn() -> None:
                        # t213: 先按「保存」写回 STORY 所有字段(含手改的场景 JSON);JSON 无效就报错中止
                        if not _presave_story_before_action(on_save_story, on_persist_keep_open, dlg):
                            return
                        material_pdf = (_find_gen_video_slide_for_row(video_detail) or "").strip()
                        has_pdf = bool(material_pdf) and material_pdf.lower().endswith(".pdf") and os.path.isfile(material_pdf)
                        if not (
                            _story_analysis_text(video_detail, scene_ui)
                            or _story_scene_list(video_detail, scene_ui)
                            or has_pdf
                        ):
                            messagebox.showwarning("生成节目", "还没有分析报告，也没有 PDF 材料。", parent=dlg)
                            return
                        _open_story_program_dialog(self, dlg, program_btn, video_detail, scene_ui)

                    program_btn = ttk.Button(
                        scene_ui["prompt_combo"].master,
                        text="生成节目",
                        command=_on_program_btn,
                        style=smart_style,
                    )

                    def _on_cast_preset() -> None:
                        """t447u: 人物设置：按场景生成方式 + 分析报告让 Strata 预设人物（关系）；再按一次换一组不同的关系。"""
                        import threading

                        from utility import cast_preset as _cp

                        mode = _cp.mode_for_label((prompt_combo_var.get() or "").strip())
                        if not mode:
                            show_auto_close_popup(
                                dlg, "人物设置",
                                "这个场景生成方式不用设置人物（播客 / 故事对话 / 故事表演 才用）。",
                                kind="error", duration_ms=4500,
                            )
                            return
                        analysis = _story_analysis_text(video_detail, scene_ui)
                        if not (analysis or "").strip():
                            show_auto_close_popup(dlg, "人物设置", "还没有分析报告。", kind="error", duration_ms=3500)
                            return
                        panel = scene_ui.get("actor_panel")
                        current = panel.get_text() if panel is not None else str(video_detail.get("story_actors") or "")
                        narrator = ""
                        try:
                            nv = scene_ui.get("narrator_var")
                            narrator = ((panel.host_name() if panel is not None else "")
                                        or (nv.get() if nv is not None else "") or "").strip()
                        except tk.TclError:
                            narrator = ""
                        narrator = (narrator or str(video_detail.get("narrator") or "")
                                    or (project_manager.LAST_NARRATOR or "")).strip()
                        history = _cp.cast_history(video_detail)
                        result: dict = {}

                        def _work() -> None:
                            try:
                                result["v"] = _cp.preset_cast(
                                    mode, analysis, narrator=narrator, history=history, current=current
                                )
                            except Exception as exc:  # noqa: BLE001
                                result["e"] = exc

                        _busy(cast_btn)
                        th = threading.Thread(target=_work, daemon=True)
                        th.start()

                        def _poll() -> None:
                            if th.is_alive():
                                dlg.after(250, _poll)
                                return
                            _idle(cast_btn)
                            if "e" in result:
                                show_auto_close_popup(dlg, "人物设置", f"没有设置好：{result['e']}",
                                                      kind="error", duration_ms=6000)
                                return
                            text, people = result["v"]
                            _cp.remember_cast(video_detail, people)
                            if panel is not None:
                                panel.set_text(panel.cast_with_portrait_fyi(text))  # 人物栏 on_change 会存进这一条（连 cast_history）
                            else:
                                video_detail["story_actors"] = text
                                try:
                                    persist(video_detail, parent=dlg)
                                except Exception:  # noqa: BLE001
                                    pass
                            show_auto_close_popup(
                                dlg, "人物设置",
                                f"{_cp.MODE_NAMES.get(mode, mode)}：\n" + text.replace(" | ", "\n")
                                + "\n\n再按一次「人物设置」换一组关系。",
                                duration_ms=4000,
                            )

                        dlg.after(250, _poll)

                    cast_btn = ttk.Button(
                        scene_ui["prompt_combo"].master,
                        text="人物设置",
                        command=_on_cast_preset,
                        style=smart_style,
                    )
                    scene_ui["cast_preset"] = _on_cast_preset

                    # t272: 「动态生成人物」：不勾 = 固定人物栏（人物不够就拦住、请先按「人物设置」）；
                    # 勾了 = 场景生成时按出场自动加新人物进人物栏（t279: 最多 10 个人物，讲员不算），不再拦人物不够。每一条各存各的。
                    from utility import cast_preset as _cast_dynmod

                    dynamic_cast_var = tk.BooleanVar(value=_cast_dynmod.dynamic_cast_enabled(video_detail))
                    scene_ui["dynamic_cast_var"] = dynamic_cast_var

                    def _on_dynamic_cast_toggle() -> None:
                        on = bool(dynamic_cast_var.get())
                        video_detail[_cast_dynmod.DYNAMIC_CAST_KEY] = on
                        pp = video_detail.get(project_manager.PROJECT_PROFILE_KEY)
                        if isinstance(pp, dict):
                            pp[_cast_dynmod.DYNAMIC_CAST_KEY] = on
                        panel = scene_ui.get("actor_panel")
                        if panel is not None:  # t279: 勾不勾人物栏都是最多 10 个人物 + 1 个讲员，切换时不用截
                            panel.max_present = project_manager.CAST_MAX_PRESENT
                        try:
                            persist(video_detail, parent=dlg)
                        except Exception as exc:  # noqa: BLE001
                            print(f"⚠️ 动态生成人物没有存下：{exc}")

                    from gui.dl import story_actor_panel as story_actor_panel_mod

                    # t274: 「动态生成人物」勾选框搬到第 3 行（人物栏右边，原来「打开项目」的位置）；
                    # 还是只在 播客 / 故事对话 / 故事表演 三种叙事方式下显示，勾选 / 保存规则不变
                    # t280: 勾选框和「人物合并」按钮放在同一个小框里（cast_side）：勾选框在上，按钮紧挨着在下面。
                    cast_side = ttk.Frame(scene_ui["prompt_row"])
                    cast_side.pack(side=tk.RIGHT, padx=(8, 0))
                    scene_ui["cast_side"] = cast_side
                    dynamic_cast_chk = ttk.Checkbutton(
                        cast_side,
                        text=_cast_dynmod.DYNAMIC_CAST_LABEL,
                        variable=dynamic_cast_var,
                        command=_on_dynamic_cast_toggle,
                    )
                    scene_ui["dynamic_cast_chk"] = dynamic_cast_chk

                    def _on_cast_merge_btn() -> None:
                        panel = scene_ui.get("actor_panel")
                        if panel is not None:
                            panel.merge_selected()

                    cast_merge_btn = ttk.Button(cast_side, text="人物合并", command=_on_cast_merge_btn)
                    cast_merge_btn.pack(side=tk.BOTTOM, anchor="w")
                    cast_merge_btn.state(["disabled"])  # 人物栏里选了 2 个以上人物才能按
                    scene_ui["cast_merge_btn"] = cast_merge_btn

                    def _sync_dynamic_chk(show: bool) -> None:
                        if show:
                            if not dynamic_cast_chk.winfo_ismapped():
                                dynamic_cast_chk.pack(side=tk.TOP, anchor="w", before=cast_merge_btn)
                        else:
                            dynamic_cast_chk.pack_forget()

                    if callable(on_save_story):
                        def _on_suno_audio_attached() -> None:
                            sync_m = scene_ui.get("sync_material_widgets")
                            if callable(sync_m):
                                try:
                                    sync_m()
                                except Exception:
                                    pass
                            drop_ctx_s = getattr(dlg, "_summary_drop_ctx", None)
                            refresh_s = drop_ctx_s.get("refresh_feature_media_row") if isinstance(drop_ctx_s, dict) else None
                            if callable(refresh_s):
                                try:
                                    refresh_s()
                                except Exception:
                                    pass

                        def _open_story_suno():
                            from gui.story_suno_dialog import open_story_suno_dialog

                            try:
                                _ch_path = (self.channel_path or "").strip()
                            except NameError:
                                _ch_path = ""
                            open_story_suno_dialog(
                                dlg,
                                video_detail,
                                persist_fn=lambda vd: persist(vd, parent=dlg),
                                analysis_draft=_story_analysis_text(video_detail, scene_ui),
                                channel_path=_ch_path,
                                on_audio_attached=_on_suno_audio_attached,
                            )

                        scene_ui["suno_story_btn"] = ttk.Button(
                            scene_ui["prompt_combo"].master,
                            text="SUNO",
                            command=_open_story_suno,
                            style=smart_style,
                        )

                    scene_ui["sync_dynamic_chk"] = _sync_dynamic_chk
                    from utility import cast_preset as _cast_dyn0
                    _sync_dynamic_chk(bool(_cast_dyn0.mode_for_label((prompt_combo_var.get() or "").strip())))
                    # t268: 按钮一律登记进 GenRow（下拉 → 步数 → 共 N 集 → 分隔线 → 按钮），不再各自 pack(after=…)
                    scene_ui["gen_row"].add(program_btn, "program", padx=gen_row_mod.BUTTON_PADX)
                    if "suno_story_btn" in scene_ui:
                        scene_ui["gen_row"].add(scene_ui["suno_story_btn"], "suno", padx=gen_row_mod.BUTTON_PADX)
                    for _b, _k in ((cast_btn, "cast"), (smart_btn, "smart")):
                        scene_ui["gen_row"].add(_b, _k, padx=gen_row_mod.BUTTON_PADX)
                    scene_ui["gen_row"].relayout()

                    def _on_gen_review() -> None:
                        """t168u: 生成查看：三步看历史的 名字 / 摘要 / 场景，各选一个。"""
                        from gui.dl.gen_review import open_gen_review

                        def _scenes_pick(scenes: list) -> None:
                            try:
                                tx.delete("1.0", tk.END)
                                tx.insert("1.0", json.dumps(scenes, ensure_ascii=False, indent=2))
                            except tk.TclError as exc:
                                return False, str(exc)
                            ok, msg = on_persist_keep_open()  # 与手改 JSON 后保存同一路径
                            print(("✅ " if ok else "⚠️ ") + f"生成查看选定场景：{msg}")
                            return ok, msg

                        tv = scene_ui.get("title_var")
                        sc_now = _parse_scene_json_list(tx.get("1.0", tk.END) or "") or []
                        open_gen_review(
                            dlg, video_detail,
                            current_title=((tv.get() if tv is not None else "") or "").strip(),
                            current_summary=str(video_detail.get("summary") or ""),
                            current_scenes=sc_now,
                            on_title=scene_ui.get("title_apply"),
                            on_summary=scene_ui.get("summary_set"),
                            on_scenes=_scenes_pick,
                        )

                    review_btn = ttk.Button(
                        scene_ui["prompt_combo"].master,
                        text="生成查看",
                        command=_on_gen_review,
                        style=smart_style,
                    )
                    scene_ui["gen_row"].add(review_btn, "review", padx=gen_row_mod.BUTTON_PADX)
                    scene_ui["gen_row"].relayout()

                    def _on_scene_prep() -> None:
                        """t436u: 整理场景（和建项目时自动做的一样）：Strata 改写视觉、拆长讲话、分镜视觉连贯、写 shot。"""
                        scenes_now = _parse_scene_json_list(tx.get("1.0", tk.END) or "") or []
                        if not scenes_now:
                            messagebox.showwarning("整理场景", "还没有场景（场景 JSON 为空或无效）。", parent=dlg)
                            return
                        from gui.dl.scene_prep_runner import run_scene_prep_modal

                        out, msg = run_scene_prep_modal(
                            dlg, scenes_now, video_detail, getattr(self, "language", "") or "tw", title="整理场景"
                        )
                        print(f"整理场景：{msg}")
                        if out:
                            try:
                                tx.delete("1.0", tk.END)
                                tx.insert("1.0", json.dumps(out, ensure_ascii=False, indent=2))
                            except tk.TclError:
                                return
                            ok, pmsg = on_persist_keep_open()
                            if not ok:
                                msg += f"；保存失败：{pmsg}"
                        show_auto_close_popup(dlg, "整理场景", msg, duration_ms=2600)

                    prep_btn = ttk.Button(
                        scene_ui["prompt_combo"].master,
                        text="整理场景",
                        command=_on_scene_prep,
                        style=smart_style,
                    )
                    scene_ui["gen_row"].add(prep_btn, "prep", padx=gen_row_mod.BUTTON_PADX)
                    scene_ui["gen_row"].relayout()

                    def _on_tx_ctrl_double(event=None):
                        """t436u: Ctrl+双击场景 JSON → 看这一场的参考图、选一张（移到第一张）。普通双击照旧。"""
                        from gui.dl.ref_image_review import open_ref_image_review, scene_index_at

                        text = tx.get("1.0", "end-1c")
                        try:
                            offset = len(tx.get("1.0", f"@{event.x},{event.y}"))
                            scenes_now = json.loads(text)
                        except (tk.TclError, ValueError, AttributeError):
                            return "break"
                        idx = scene_index_at(text, offset)
                        if not isinstance(scenes_now, list) or not (0 <= idx < len(scenes_now)) \
                                or not isinstance(scenes_now[idx], dict):
                            return "break"

                        def _picked(scene) -> None:
                            scenes_now[idx] = scene
                            view = tx.yview()
                            try:
                                tx.delete("1.0", tk.END)
                                tx.insert("1.0", json.dumps(scenes_now, ensure_ascii=False, indent=2))
                                tx.yview_moveto(view[0])
                            except tk.TclError:
                                return
                            ok, pmsg = on_persist_keep_open()
                            print(("✅ " if ok else "⚠️ ") + f"场景 {idx + 1} 换参考图：{pmsg}")

                        if not open_ref_image_review(dlg, scenes_now[idx], _picked, title=f"场景 {idx + 1} 的参考图"):
                            show_auto_close_popup(dlg, "参考图", f"场景 {idx + 1} 没有参考图（或图片文件不在了）。")
                        return "break"

                    tx.bind("<Control-Double-Button-1>", _on_tx_ctrl_double)

                    # t112u: 「生成摘要」按钮去掉,场景生成后自动生成(见 _on_smart_saved)。
                    if callable(on_save_story):
                        title_host = scene_ui["prompt_row"]
                        title_var = None
                        host_ctx = getattr(dlg, "_summary_drop_ctx", None)
                        if isinstance(host_ctx, dict):
                            title_var = host_ctx.get("story_title_var")
                        if title_var is None:
                            title_var = tk.StringVar(value=_youtube_row_source_title(video_detail))
                        # 人物栏放在名称栏前面（第 2 行开头），名称栏改短。
                        scene_ui["actor_host"] = title_host
                        title_entry = ttk.Entry(scene_ui.get("size_frm") or title_host, textvariable=title_var, width=36)
                        title_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 6))
                        scene_ui["title_entry"] = title_entry

                        # 拖进文件改名时用这个名称栏和「保存」按钮的保存
                        scene_ui["name_field"] = (title_var, on_save_story)

                        def _remember_project_title(name: str) -> None:
                            """生成场景时 Strata 起的名字：只留给下一次新建项目。不改故事名，不改已有项目。"""
                            name = (name or "").strip()
                            if not name:
                                return
                            video_detail[project_manager.PENDING_PROJECT_TITLE_KEY] = name
                            on_save_story()
                            print(f"新项目的名称记为「{name}」。故事名称和已有项目都不改。创建新项目时用这个名字。")

                        def _apply_story_name(name: str) -> None:
                            """只改故事名称栏。已有项目的名字不动。"""
                            name = (name or "").strip()
                            if not name:
                                return
                            video_detail["title"] = name
                            video_detail.pop("video_title", None)
                            title_var.set(name)
                            on_save_story()

                        def _offer_title_suggestions(_var=title_var, source_text: str = "") -> None:
                            """生成场景之后：按场景 JSON 起一个新项目的名字。不改故事名称栏。"""
                            from gui.project_title_suggest import ask_project_title

                            sc = video_detail.get("scene_content")
                            scenes_now = [x for x in sc if isinstance(x, dict)] if isinstance(sc, list) else []
                            if not scenes_now:
                                return

                            def _record_titles(names: list) -> None:
                                from gui.dl import gen_history
                                gen_history.record(video_detail, "titles", "Strata", names)

                            pending = str(video_detail.get(project_manager.PENDING_PROJECT_TITLE_KEY) or "").strip()
                            ask_project_title(
                                dlg, current=pending, scenes=scenes_now,
                                on_chosen=_remember_project_title,
                                title="新项目名称",
                                heading="这是新建项目时用的名称。不会改上面的故事名称，也不会改已经有的项目。",
                                on_titles=_record_titles,
                            )

                        def _offer_story_name() -> None:
                            """故事还没有名称时，按分析报告起一次。已有名称就不再自动改。"""
                            if (title_var.get() or "").strip():
                                return
                            report = str(video_detail.get("analyzed_content") or "").strip()
                            if not report:
                                return
                            sid = str(video_detail.get("story_id") or video_detail.get("id") or "")
                            seen = getattr(dlg, "_story_name_offered", None)
                            if not isinstance(seen, set):
                                seen = set()
                                dlg._story_name_offered = seen
                            if sid in seen:
                                return
                            seen.add(sid)
                            from gui.project_title_suggest import ask_project_title

                            ask_project_title(
                                dlg, current="", scenes=[],
                                on_chosen=_apply_story_name,
                                title="故事名称",
                                source_text=report,
                                heading="故事还没有名称。按分析报告起一个。有了名称以后，只能在上面的名称栏里手工改。",
                            )

                        scene_ui["offer_title_suggest"] = _offer_title_suggestions
                        scene_ui["offer_story_name"] = _offer_story_name
                        scene_ui["title_apply"] = _remember_project_title
                        scene_ui["title_var"] = title_var
                        dlg.after(400, _offer_story_name)
                    # 第 3 行：生成摘要 → 空一段 → 重新生成项目 → 保存（保存放最后）。
                    if callable(on_save_story):
                        ttk.Frame(scene_ui["smart_slot"], width=28).pack(side=tk.LEFT)
                    if callable(on_save_story):
                        # 第 2 行最右边：名称、保存、打开项目。新建和打开已有项目都在「打开项目」那个窗口里。
                        _row2 = scene_ui.get("size_frm") or scene_ui["smart_slot"]
                        if callable(on_open_project):
                            _open_style = "StoryOpenProject.TButton"
                            ttk.Style().configure(_open_style, font=("Microsoft YaHei UI", 9, "bold"), padding=(4, 5))
                            scene_ui["open_project_btn"] = ttk.Button(
                                _row2, text="打开项目", style=_open_style, width=8, command=on_open_project,
                            )
                            scene_ui["open_project_btn"].pack(side=tk.RIGHT, padx=(0, 2))

                        def refresh_project_button(_event=None):
                            button = scene_ui.get("open_project_btn")
                            if button is None:
                                return
                            try:
                                if not dlg.winfo_exists() or not button.winfo_exists():
                                    return
                                button.state(["!disabled"])
                            except tk.TclError:
                                return

                        scene_ui["refresh_project_button"] = refresh_project_button
                        _size_ctx = getattr(dlg, "_summary_drop_ctx", None)
                        if isinstance(_size_ctx, dict):
                            _size_ctx["refresh_project_button"] = refresh_project_button
                        refresh_project_button()
                        dlg.bind(
                            "<FocusIn>",
                            lambda event: refresh_project_button()
                            if event.widget is dlg else None,
                            add="+",
                        )
                        scene_ui["save_story_btn"] = ttk.Button(_row2, text="保存", width=5, command=on_save_story)
                        scene_ui["save_story_btn"].pack(side=tk.RIGHT, padx=(6, 4))
                        _te = scene_ui.get("title_entry")
                        if _te is not None and _te.master is scene_ui.get("size_frm"):
                            _te.pack_forget()
                            _te.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 6))

                    def _offer_pdf_scene_generate(pdf_path: str) -> None:
                        importer = scene_ui.get("import_slide_pdf")
                        if callable(importer):
                            importer(pdf_path)

                    def _on_scene_pdf_drop(event):
                        master = getattr(event, "widget", None) or dlg
                        paths = _dnd_normalize_file_paths(master, getattr(event, "data", None))
                        if not paths:
                            return
                        text_file = next((p for p in paths if _is_plain_text_file_path(p)), "")
                        pdf_file = next((p for p in paths if p.lower().endswith(".pdf")), "")
                        media_file = next((p for p in paths if _media_kind_for_path(p)), "")
                        image_files = [
                            p for p in paths
                            if os.path.splitext(p)[1].lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
                        ]
                        offer = scene_ui.get("offer_rename")
                        if text_file:
                            importer = scene_ui.get("import_analyzed_text_file")
                            if callable(importer):
                                importer(text_file)
                            if callable(offer):
                                offer(paths[0])  # 这一批第一个文件（任何类型）问一次
                            return
                        # 材料区：音频/视频换掉原来的，PDF 换掉原来的，图片加进列表；同时拖几种也都收下。
                        if media_file:
                            importer = scene_ui.get("import_item_media")
                            if callable(importer):
                                importer(media_file)
                        if pdf_file:
                            _offer_pdf_scene_generate(pdf_file)
                        if image_files:
                            importer = scene_ui.get("import_cover_image")
                            if callable(importer):
                                for img_path in image_files:
                                    importer(img_path)
                        # 这一批第一个文件（任何类型）：问一次要不要改项目名称
                        if callable(offer):
                            offer(paths[0])

                    if DND_FILES and callable(getattr(dlg, "drop_target_register", None)):
                        def _bind_pdf_drop(widget):
                            try:
                                widget.drop_target_register(DND_FILES)
                                widget.dnd_bind("<<Drop>>", _on_scene_pdf_drop)
                            except (tk.TclError, AttributeError, Exception):
                                pass

                        def _walk_pdf_drop(widget):
                            _bind_pdf_drop(widget)
                            try:
                                for child in widget.winfo_children():
                                    _walk_pdf_drop(child)
                            except tk.TclError:
                                pass

                        _walk_pdf_drop(frm)
                        scene_ui["walk_drop"] = _walk_pdf_drop
                    if not nb_prompt_choices:
                        smart_btn.config(state=tk.DISABLED)
                    _narr_opts = [
                        x for x in config.narrator_person_options() if (x or "").strip()
                    ]
                    _narr_named = ""
                    _pp = video_detail.get(project_manager.PROJECT_PROFILE_KEY)
                    if isinstance(_pp, dict):
                        _narr_named = (_pp.get("narrator") or "").strip()
                    if not _narr_named:
                        _narr_named = (video_detail.get("narrator") or "").strip()
                    if not _narr_named:
                        _narr_named = (project_manager.LAST_NARRATOR or "").strip()
                    if _narr_named and _narr_named not in _narr_opts:
                        _narr_opts = [_narr_named] + _narr_opts
                    if not _narr_named and _narr_opts:
                        _narr_named = _narr_opts[0]
                    narrator_var = tk.StringVar(value=_narr_named)
                    scene_ui["narrator_var"] = narrator_var

                    def _commit_story_narrator(persist=False):
                        nar = (narrator_var.get() or "").strip()
                        if not nar:
                            return
                        video_detail["narrator"] = nar
                        pp = video_detail.get(project_manager.PROJECT_PROFILE_KEY)
                        if isinstance(pp, dict):
                            pp["narrator"] = nar
                        project_manager.LAST_NARRATOR = nar
                        if not persist:
                            return
                        try:
                            config.save_yt_tools_prefs({"narrator": nar})
                        except Exception:
                            pass
                        self._persist_video_detail_story(video_detail, parent=dlg)

                    _commit_story_narrator(False)

                    # 人物栏（替代原来的「讲员」下拉）：讲员 + 其他人物，和魔法工作流「本场内容」同一种卡片。
                    # 名单存在这一条的 story_actors（场景 actor 同一格式），场景生成时写进提示词的 CAST。
                    from gui.dl.story_actor_panel import StoryActorPanel

                    _saved_cast = video_detail.get("story_actors")
                    if not isinstance(_saved_cast, str):
                        _saved_cast = f"H {_narr_named}" if _narr_named else ""  # t280: 讲员写 H

                    def _cast_base(body) -> str:
                        """人物栏里的 id：去掉括号里的表现。t278: 勾了「动态生成人物」= 末尾的括号全去掉（人物栏一个括号都不带）。"""
                        base = project_manager.split_actor_motion((body or "").strip())[0]
                        if __import__("utility.cast_preset", fromlist=["x"]).dynamic_cast_enabled(video_detail):
                            from utility.cast_consolidate import clean_body as _clean_cast_body

                            base = _clean_cast_body(base)
                        return base.strip()

                    def _cast_key(row: dict) -> tuple:
                        """同一个人：讲员按角色（每场最多一个）；人物按 性别/年龄段/族裔/名字（括号前）。"""
                        if row.get("role") == "host":
                            return ("host", "")
                        base = _cast_base(row.get("body"))
                        return ("person", base.strip().lower())

                    def _cast_from_scenes() -> str:
                        """所有场景 actor 里出现过的人（去掉括号里的表现），讲员在前；t279: 最多 10 个人物 + 1 个讲员。"""
                        host, people, seen = None, [], set()
                        for sc in _story_scene_list(video_detail, scene_ui):
                            for row in project_manager.actor_entries(
                                str(sc.get("actor") or ""),
                                project_manager.CAST_MAX_PRESENT,
                                project_manager.CAST_MAX_PEOPLE,
                            ):
                                base = _cast_base(row.get("body"))  # t278: 动态人物 = 括号全去掉
                                if not base or project_manager.actor_is_absent(base):
                                    continue
                                key = _cast_key(row)
                                if key in seen:
                                    continue
                                seen.add(key)
                                clean = dict(row, body=base)
                                if row.get("role") == "host":
                                    host = clean
                                else:
                                    people.append(clean)
                        cap = project_manager.CAST_MAX_PEOPLE  # t279: 人物栏最多 10 个人物，讲员不算（动态 / 不动态一样）
                        if len(people) > cap:
                            print(f"演员栏：场景里有 {len(people)} 个不同的人物，只放前 {cap} 个（讲员不算）")
                        return project_manager.format_actor_entries(([host] if host else []) + people[:cap])

                    def _prune_silent_cast() -> None:
                        """讲话里没有的人（讲员或人物）自动从所有场景删掉，<N> 往前挪。
                        Story Act（无声）或所有场景都没有 <N> 时不动。"""
                        label = ""
                        try:
                            label = (scene_ui["prompt_combo_var"].get() or "").strip()
                        except (tk.TclError, KeyError):
                            pass
                        style = config_channel.series_style_key(label)
                        if style == "story_act" or (not style and "story act" in label.lower()):
                            return
                        scenes = _story_scene_list(video_detail, scene_ui)
                        if not scenes:
                            return
                        from utility.speaking_marks import parse_speaking_turns, speaker_ids_in_text

                        any_mark = False
                        present, spoken = {}, set()
                        for sc in scenes:
                            rows = project_manager.actor_entries(
                                str(sc.get("actor") or ""),
                                project_manager.CAST_MAX_PRESENT,
                                project_manager.CAST_MAX_PEOPLE,
                            )
                            for r in rows:
                                present.setdefault(_cast_key(r), r)
                            speaking = str(sc.get("speak_action") or "")
                            turns = parse_speaking_turns(speaking)
                            nums = {t.speaker for t in turns}
                            if nums or speaker_ids_in_text(speaking):
                                any_mark = True
                            for n in nums:
                                if 1 <= n <= len(rows):
                                    spoken.add(_cast_key(rows[n - 1]))
                        if not any_mark:
                            return
                        for key, row in present.items():
                            if key not in spoken:
                                # 刚加进每一场的人还没说话，先留着。
                                if sum(
                                    1 for sc in scenes
                                    if any(_cast_key(r) == key for r in project_manager.actor_entries(
                                        str(sc.get("actor") or ""),
                                        project_manager.CAST_MAX_PRESENT,
                                        project_manager.CAST_MAX_PEOPLE,
                                    ))
                                ) == len(scenes):
                                    continue
                                print(f"演员栏：{row.get('label')} {row.get('body')} 在所有场景里都没说话，自动删掉")
                                _cast_rewrite_scenes("delete", row, None)

                    def _sync_cast_from_scenes() -> None:
                        try:
                            _prune_silent_cast()
                        except Exception as exc:  # noqa: BLE001
                            print(f"演员栏：自动删不说话的人失败 {exc}")
                        try:
                            text = _cast_from_scenes()
                        except Exception as exc:  # noqa: BLE001
                            print(f"演员栏：读场景演员失败 {exc}")
                            return
                        panel = scene_ui.get("actor_panel")
                        if text and panel is not None:
                            text = panel.cast_with_portrait_fyi(text)
                            if text != panel.get_text():
                                panel.set_text(text)

                    def _drop_speaker(speaking: str, pos: int) -> str:
                        """删掉 <pos> 说的话；后面的 <N> / <Ns> 往前挪一位。"""
                        from utility.speaking_marks import SpeechTurn, format_speaking_turns, parse_speaking_turns

                        kept = []
                        for turn in parse_speaking_turns(speaking):
                            if turn.speaker == pos:
                                continue
                            n = turn.speaker - 1 if turn.speaker > pos else turn.speaker
                            kept.append(SpeechTurn(n, turn.text, turn.monologue))
                        return format_speaking_turns(kept)

                    def _cast_rewrite_scenes(what: str, old_row: dict, new_row) -> None:
                        """演员栏改 / 删一个人：同步改每一场的 actor（括号里的表现不动）和 speaking，再保存。"""
                        scenes = _story_scene_list(video_detail, scene_ui)
                        if not scenes:
                            print("演员栏：没有读到场景，顺序没有写进场景")
                            return
                        key = _cast_key(old_row) if old_row else None
                        rank = {}
                        if what == "order":
                            from gui.dl.story_actor_panel import apply_cast_order_to_scenes, format_cast_rows

                            changed = apply_cast_order_to_scenes(scenes, format_cast_rows(new_row or []))
                            if changed:
                                video_detail["scene_content"] = scenes
                                try:
                                    tx_box = scene_ui.get("tx")
                                    if tx_box is not None:
                                        tx_box.delete("1.0", tk.END)
                                        tx_box.insert("1.0", json.dumps(scenes, ensure_ascii=False, indent=2))
                                except tk.TclError:
                                    pass
                                self._persist_video_detail_story(video_detail, parent=dlg)
                            print(f"演员栏：重排，同步了 {changed} 场")
                            return
                        old_base = project_manager.split_actor_motion((old_row.get("body") or "").strip())[0]
                        if what == "add":
                            new_base = project_manager.split_actor_motion((old_row.get("body") or "").strip())[0]
                        new_base = (
                            project_manager.split_actor_motion((new_row.get("body") or "").strip())[0]
                            if isinstance(new_row, dict) else ""
                        )
                        import re as _re

                        tail_re = _re.compile(r"\s*[（(][^（()）]*[）)]\s*$")
                        changed = 0
                        for sc in scenes:
                            # 按原文逐段处理，括号里的表现原样保留
                            segs = []
                            for seg in [x.strip() for x in str(sc.get("actor") or "").split("|") if x.strip()]:
                                parsed = project_manager.actor_entries(
                                    seg,
                                    project_manager.CAST_MAX_PRESENT,
                                    project_manager.CAST_MAX_PEOPLE,
                                )
                                if not parsed:
                                    continue
                                m = tail_re.search(seg)
                                segs.append({"row": parsed[0], "tail": m.group(0) if m else ""})
                            if what == "order":
                                # 按演员栏顺序排本场的人（不在栏里的保持原相对顺序排在后面），<N> 跟着人走
                                order = sorted(
                                    range(len(segs)),
                                    key=lambda n: (rank.get(_cast_key(segs[n]["row"]), 100), n),
                                )
                                if order == list(range(len(segs))):
                                    continue
                                mapping = {old + 1: new + 1 for new, old in enumerate(order)}
                                segs = [segs[n] for n in order]
                                speaking = str(sc.get("speak_action") or "")
                                if speaking.strip():
                                    new_sp = project_manager.remap_speaker_marks(speaking, mapping)
                                    if new_sp != speaking:
                                        sc["speak_action"] = new_sp
                                        sc.pop("speaking_timing", None)
                                hit = -1
                            else:
                                hit = next(
                                    (
                                        n for n, g in enumerate(segs)
                                        if (
                                            g["row"].get("role") == "host"
                                            if (old_row or {}).get("role") == "host"
                                            else g["row"].get("role") != "host"
                                            and project_manager.same_actor_person(
                                                old_base, g["row"].get("body") or ""
                                            )
                                        )
                                    ),
                                    None,
                                )
                            if what == "add":
                                from gui.dl.story_actor_panel import append_actor_to_scene

                                before = str(sc.get("actor") or "")
                                after = append_actor_to_scene(
                                    before, new_base, host=old_row.get("role") == "host"
                                )
                                if after == before or after == " | ".join(
                                    part.strip() for part in before.split("|") if part.strip()
                                ):
                                    continue
                                sc["actor"] = after
                                changed += 1
                                continue
                            elif hit is None:
                                continue
                            if what in ("order", "add"):
                                pass
                            elif what == "edit":
                                segs[hit]["row"] = dict(segs[hit]["row"], role=new_row.get("role") or "person", body=new_base)
                            else:
                                pos = hit + 1  # <N> = actor 里的第 N 个人
                                segs.pop(hit)
                                speaking = str(sc.get("speak_action") or "")
                                if speaking.strip():
                                    new_sp = _drop_speaker(speaking, pos)
                                    if new_sp != speaking:
                                        sc["speak_action"] = new_sp
                                        sc.pop("speaking_timing", None)  # 时间轴对不上了，重新算
                            out = []  # t280: 新写法（讲员 = H …，人物不带标签）
                            for g in segs:
                                r = g["row"]
                                out.append(("H " if r.get("role") == "host" else "") + f"{r.get('body')}{g['tail']}")
                            sc["actor"] = " | ".join(out)
                            changed += 1
                        if not changed:
                            return
                        video_detail["scene_content"] = scenes
                        try:
                            tx_box = scene_ui.get("tx")
                            if tx_box is not None:
                                tx_box.delete("1.0", tk.END)
                                tx_box.insert("1.0", json.dumps(scenes, ensure_ascii=False, indent=2))
                        except tk.TclError:
                            pass
                        self._persist_video_detail_story(video_detail, parent=dlg)
                        verb = {"edit": "改", "delete": "删除", "order": "重排", "add": "增加"}.get(what, what)
                        print(f"演员栏：{verb} {old_base or '讲员'}，同步了 {changed} 场")

                    def _cast_add_to_scenes(new_row: dict) -> None:
                        """新人物加在每一场 actor 的最后。讲员若还没有，放在该场最前。已经有的场不重复加。"""
                        _cast_rewrite_scenes("add", new_row, new_row)

                    def _cast_merge_scenes(rows: list, body: str) -> None:
                        """t280: 人物合并：每一场里这些人并成 body（第一个出现的位置留下、括号说明保留；
                        同一场里有两个就只留一个，<N> 重排），再保存。"""
                        from utility import cast_merge as _cast_merge

                        scenes = _story_scene_list(video_detail, scene_ui)
                        if not scenes:
                            return
                        keys = {_cast_key(r) for r in rows if r.get("role") != "host"}
                        changed = _cast_merge.merge_people_in_scenes(scenes, keys, body, key=_cast_key)
                        if not changed:
                            return
                        video_detail["scene_content"] = scenes
                        try:
                            tx_box = scene_ui.get("tx")
                            if tx_box is not None:
                                tx_box.delete("1.0", tk.END)
                                tx_box.insert("1.0", json.dumps(scenes, ensure_ascii=False, indent=2))
                        except tk.TclError:
                            pass
                        self._persist_video_detail_story(video_detail, parent=dlg)
                        print(f"演员栏：合并 {len(rows)} 人 → {body}，同步了 {changed} 场")

                    def _cast_portrait_context() -> dict:
                        """t280: 生成肖像：所有场景 + 地域 / 时代 / 舞台 + 画面风格。"""
                        from gui.dl import prompts_notebooklm as _pnb_ctx

                        _vs = scene_ui.get("video_size_var")
                        try:
                            ratio = (_vs.get() if _vs is not None else "") or ""
                        except tk.TclError:
                            ratio = ""
                        return {
                            "scenes": _story_scene_list(video_detail, scene_ui) or [],
                            "setting": _pnb_ctx.story_setting_context(video_detail),
                            "style": (visual_style_var.get() or ""),
                            # t281: 画面比例（STORY 窗选的；没有就用这一条存的 / 上次选的）
                            "ratio": ratio or video_detail.get("story_video_size") or project_manager.video_size_key(),
                        }

                    video_detail["_resource_channel"] = channel_path or self.channel_path or ""
                    config._RESOURCE_CHANNEL = video_detail["_resource_channel"]
                    from utility.story_resources import bind_story
                    bind_story(video_detail)

                    def _story_person_dir() -> str:
                        from utility.story_resources import bind_story, story_folder
                        channel = channel_path or self.channel_path or config.get_channel_path(self._channel_config_key())
                        folder = story_folder(channel, bind_story(video_detail, channel))
                        os.makedirs(folder, exist_ok=True)
                        with open(os.path.join(folder, ".story-resource"), "a"):
                            pass
                        return folder

                    def _story_channel_path() -> str:
                        """t444u：program/<频道>（翻候选肖像先用它的 avatar/<风格>/）。"""
                        try:
                            return ((channel_path or self.channel_path or "").strip()
                                    or config.get_channel_path(self._channel_config_key()))
                        except Exception:  # noqa: BLE001
                            return ""

                    def _on_cast_change(text: str) -> None:
                        video_detail["story_actors"] = text
                        pp = video_detail.get(project_manager.PROJECT_PROFILE_KEY)
                        if isinstance(pp, dict):
                            pp["story_actors"] = text
                        host = actor_panel.host_name()
                        narrator_var.set(host)
                        if host:
                            _commit_story_narrator(True)
                        else:
                            video_detail["narrator"] = ""
                            if isinstance(pp, dict):
                                pp["narrator"] = ""
                            self._persist_video_detail_story(video_detail, parent=dlg)

                    _actor_host_row = scene_ui.get("actor_host") or btn_row
                    actor_panel = StoryActorPanel(
                        _actor_host_row,
                        text=_saved_cast,
                        on_change=_on_cast_change,
                        person_dir=_story_person_dir,
                        channel_path=_story_channel_path,
                        style=lambda: (visual_style_var.get() or ""),
                        on_row_edit=lambda old, new: _cast_rewrite_scenes("edit", old, new),
                        on_row_delete=lambda old: _cast_rewrite_scenes("delete", old, None),
                        on_row_add=_cast_add_to_scenes,
                        on_reorder=lambda rows: _cast_rewrite_scenes("order", {}, rows),
                        max_present=project_manager.CAST_MAX_PRESENT,  # t279: 10 个人物 + 1 个讲员
                        on_merge=_cast_merge_scenes,  # t280: 人物合并
                        portrait_context=_cast_portrait_context,  # t280: 生成肖像
                    )
                    if scene_ui.get("cast_merge_btn") is not None:
                        actor_panel.attach_merge_button(scene_ui["cast_merge_btn"])
                    _title_entry = scene_ui.get("title_entry")
                    if _title_entry is not None and _title_entry.master is actor_panel.master:
                        actor_panel.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(16, 0), before=_title_entry)
                    else:
                        actor_panel.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
                    video_detail["story_actors"] = actor_panel.get_text()
                    scene_ui["actor_panel"] = actor_panel
                    scene_ui["sync_cast_from_scenes"] = _sync_cast_from_scenes
                    def _sync_cast_when_ready(tries: int = 0) -> None:
                        """打开时：等 JSON 框分块填完（能解析）再同步，免得和分块写入打架。"""
                        box = scene_ui.get("tx")
                        raw = ""
                        try:
                            raw = (box.get("1.0", tk.END) or "").strip() if box is not None else ""
                        except tk.TclError:
                            return
                        has_saved = bool(video_detail.get("scene_content"))
                        ready = (not has_saved) or (raw and _parse_scene_json_list(raw))
                        if not ready and tries < 40:
                            dlg.after(250, lambda: _sync_cast_when_ready(tries + 1))
                            return
                        from gui.dl.story_actor_panel import apply_cast_order_to_scenes

                        panel_now = scene_ui.get("actor_panel")
                        cast_now = panel_now.get_text() if panel_now is not None else str(video_detail.get("story_actors") or "")
                        scenes_now = _story_scene_list(video_detail, scene_ui)
                        ordered = apply_cast_order_to_scenes(scenes_now, cast_now)
                        if ordered:
                            video_detail["scene_content"] = scenes_now
                            try:
                                box_now = scene_ui.get("tx")
                                if box_now is not None:
                                    box_now.delete("1.0", tk.END)
                                    box_now.insert("1.0", json.dumps(scenes_now, ensure_ascii=False, indent=2))
                            except tk.TclError:
                                pass
                            self._persist_video_detail_story(video_detail, parent=dlg)
                            print(f"演员栏：打开时按人物栏顺序重排了 {ordered} 场")
                        _sync_cast_from_scenes()

                    dlg.after(300, _sync_cast_when_ready)  # 打开时：按场景里的人重排演员栏
                    save_btn = ttk.Button(btn_row, text="保存", command=on_confirm)
                    if not embedded:
                        save_btn.pack(side=tk.LEFT, padx=(0, 8))
                    drop_ctx = getattr(dlg, "_summary_drop_ctx", None)
                    if isinstance(drop_ctx, dict):
                        drop_ctx["save_scene_content"] = on_persist_keep_open
                    cancel_btn = ttk.Button(btn_row, text="取消", command=_dismiss_scene_window)
                    if not embedded:
                        cancel_btn.pack(side=tk.LEFT)

                    from gui.cli_bridge import bind_screen, match_choice, unbind_screen

                    def _unbind_scene_cli(_event=None):
                        if _event is not None and getattr(_event, "widget", None) is not dlg:
                            return
                        unbind_screen(config.SCREEN_STORY_SCENE)

                    def _close_scene_editor():
                        if getattr(self, "_scene_content_dialog", None) is dlg:
                            self._scene_content_dialog = None
                        _unbind_scene_cli()
                        _dismiss_scene_window()

                    def on_confirm_cli():
                        on_confirm()
                        try:
                            if not dlg.winfo_exists():
                                _unbind_scene_cli()
                        except tk.TclError:
                            _unbind_scene_cli()

                    def _set_lm(value: str):
                        labels = [opt[0] for opt in nb_prompt_choices]
                        matched = match_choice(value, labels)
                        if not matched:
                            return False, "unknown LM prompt: " + value + "\nchoices: " + " | ".join(labels)
                        _apply_scene_lm_combo(
                            prompt_combo, prompt_combo_var, labels, matched, host=dlg
                        )
                        return True, f"{matched} — 选LM提示下拉已切换。"

                    def _set_style(value: str):
                        matched = match_choice(value, visual_style_combo_opts)
                        if not matched:
                            return False, "unknown style: " + value + "\nchoices: " + " | ".join(visual_style_combo_opts)
                        visual_style_var.set(matched)
                        return True, matched

                    def _set_dialogue(value: str):
                        matched = match_choice(value, dialogue_mode_opts)
                        if not matched:
                            return False, "unknown dialogue: " + value + "\nchoices: " + " | ".join(dialogue_mode_opts)
                        dialogue_mode_var.set(matched)
                        return True, matched

                    def _set_instruction(value: str):
                        instruction_tx.delete("1.0", tk.END)
                        instruction_tx.insert("1.0", value)
                        return True, "instruction set"

                    def _set_content(value: str):
                        tx.delete("1.0", tk.END)
                        tx.insert("1.0", value)
                        return True, "scene_content set"

                    def _set_episode_choice(value: str):
                        raw = (value or "").strip().translate(
                            str.maketrans("０１２３４５６７８９", "0123456789")
                        )
                        if not raw:
                            return False, "empty episode_choice"
                        ids = _episode_ids_in_scenes(_scene_list_from_editor())
                        low = raw.lower().replace(" ", "")
                        if low in ("all", "全部", "0", "-1"):
                            _episode_choice[0] = ""
                        elif not ids:
                            return False, "当前场景没有 episode，只能选全部"
                        elif raw in ids:
                            _episode_choice[0] = raw
                        else:
                            return False, (
                                "unknown episode_choice: " + value
                                + "\nchoices: " + " | ".join(_episode_choice_labels())
                            )
                        _scene_copy_index[0] = -1
                        _sync_choice_buttons()
                        return True, (
                            f"episode_choice={_episode_choice_label(_episode_choice[0])}"
                        )

                    def _set_scene_choice(value: str):
                        raw = (value or "").strip().translate(
                            str.maketrans("０１２３４５６７８９", "0123456789")
                        )
                        if not raw:
                            return False, "empty scene_choice"
                        n = _scene_count()
                        low = raw.lower().replace(" ", "")
                        if low in ("all", "全部", "0", "-1"):
                            _scene_copy_index[0] = -1
                        elif raw.isdigit():
                            i = int(raw)
                            if i < 1:
                                return False, "scene_choice 用 all 或 1/2/3/…"
                            if n > 0 and i > n:
                                return False, f"scene {i} out of range (1..{n})"
                            _scene_copy_index[0] = i - 1
                        else:
                            return False, (
                                "unknown scene_choice: " + value
                                + "（用 all / 1 / 2 / …）\nchoices: "
                                + " | ".join(_scene_choice_labels())
                            )
                        try:
                            scene_index_btn.config(
                                text=_scene_index_button_label(_scene_copy_index[0])
                            )
                        except (NameError, tk.TclError):
                            pass
                        scene_msg = (
                            f"scene_choice={_scene_index_button_label(_scene_copy_index[0])}"
                        )
                        if _scene_copy_index[0] >= 0:
                            from utility.telegram_session import load_grok_scene_video_nb_index

                            nb_idx = load_grok_scene_video_nb_index()
                            base, var, _ = config_prompt.grok_scene_video_nb_export(nb_idx)
                            copied = self._copy_notebooklm_scene_instruction(
                                parent=dlg,
                                video_detail=video_detail,
                                scenes=_scene_list_from_editor() or [],
                                nb_mode=base,
                                nb_variant=var,
                                main_character=main_character,
                                channel_path=channel_path or self.channel_path or "",
                                scene_index=_scene_copy_index[0],
                                visual_style=(visual_style_var.get() or "").strip(),
                                episode=_episode_choice[0],
                            )
                            if not copied:
                                return False, (
                                    f"{scene_msg}; failed to copy NotebookLM video 提示词 — "
                                    "scene_content 需要有效 JSON 数组"
                                )
                            try:
                                nb_label = config_prompt.grok_scene_video_nb_choice_label(nb_idx)
                            except ValueError:
                                nb_label = config_prompt.nb_export_mode_label(base, var)
                            return True, (
                                f"{scene_msg}; copied [{nb_idx}] {nb_label} to clipboard"
                            )
                        return True, scene_msg

                    def _nb_choice_rows():
                        lang = config.llm_language_label(getattr(self, "language", "") or "")
                        return config_prompt.notebooklm_export_flat_choices(lang)

                    def _nb_labels():
                        return [row[0] for row in _nb_choice_rows()]

                    def _set_notebooklm(value: str):
                        rows = _nb_choice_rows()
                        labels = [row[0] for row in rows]
                        matched = match_choice(value, labels)
                        base = var = ""
                        if matched:
                            for label, b, v in rows:
                                if label == matched:
                                    base, var = b, v
                                    break
                        else:
                            parsed = config_prompt.parse_nb_export_choice(value)
                            if parsed:
                                base, var = parsed
                                try:
                                    matched = next(
                                        label for label, b, v in rows if b == base and v == var
                                    )
                                except StopIteration:
                                    matched = config_prompt.nb_export_mode_label(base, var)
                        if not base:
                            return False, (
                                "unknown NotebookLM export: " + value
                                + "\nchoices: " + " | ".join(labels)
                            )
                        copied = self._copy_notebooklm_scene_instruction(
                            parent=dlg,
                            video_detail=video_detail,
                            scenes=_scene_list_from_editor() or [],
                            nb_mode=base,
                            nb_variant=var,
                            main_character=main_character,
                            channel_path=channel_path or self.channel_path or "",
                            scene_index=_scene_copy_index[0],
                            visual_style=(visual_style_var.get() or "").strip(),
                            episode=_episode_choice[0],
                        )
                        if not copied:
                            return False, (
                                "failed to copy NotebookLM prompt — "
                                "scene_content 需要有效 JSON 数组"
                            )
                        return True, f"copied {matched} ({base}/{var}) to clipboard"

                    save_btn.config(command=on_confirm_cli)
                    cancel_btn.config(command=_close_scene_editor)
                    bind_screen(
                        config.SCREEN_STORY_SCENE,
                        dlg,
                        {
                            "lm": {
                                "get": lambda: (prompt_combo_var.get() or "").strip(),
                                "set": _set_lm,
                                "choices": lambda: [opt[0] for opt in nb_prompt_choices],
                            },
                            "style": {
                                "get": lambda: (visual_style_var.get() or "").strip(),
                                "set": _set_style,
                                "choices": lambda: list(visual_style_combo_opts),
                            },
                            "dialogue": {
                                "get": lambda: (dialogue_mode_var.get() or "").strip(),
                                "set": _set_dialogue,
                                "choices": lambda: list(dialogue_mode_opts),
                            },
                            "instruction": {
                                "get": lambda: (instruction_tx.get("1.0", tk.END) or "").strip(),
                                "set": _set_instruction,
                            },
                            "content": {
                                "get": lambda: (tx.get("1.0", tk.END) or "").strip(),
                                "set": _set_content,
                                "persist": on_persist_keep_open,
                            },
                            "scene_choice": {
                                "get": lambda: _scene_index_button_label(_scene_copy_index[0]),
                                "set": _set_scene_choice,
                                "choices": _scene_choice_labels,
                            },
                            "episode_choice": {
                                "get": lambda: _episode_choice_label(_episode_choice[0]),
                                "set": _set_episode_choice,
                                "choices": _episode_choice_labels,
                            },
                            "prompt": {
                                "get": _scene_prompt_text_now,
                            },
                            "notebooklm": {
                                "get": lambda: "",
                                "set": _set_notebooklm,
                                "choices": _nb_labels,
                            },
                            "save": {"click": on_confirm_cli},
                            "cancel": {"click": _close_scene_editor},
                            "generate": {"click": on_smart_generate},
                        },
                    )
                    dlg.bind("<Destroy>", _unbind_scene_cli)
                    if not embedded:
                        dlg.protocol("WM_DELETE_WINDOW", _close_scene_editor)
                    _raise_scene_dialog()

                # 这一排和窗口一起出现。场景 JSON 仍按小段写入，避免一次插进大段文字卡住界面。
                _fill_scene_editor_rest_body()
                if embedded:
                    dlg.after_idle(lambda: _fit_story_summary_window(dlg))
                    dlg.after(250, lambda: _fit_story_summary_window(dlg))

            dlg.after_idle(_fill_scene_editor_rest)


        def _build_editor_ui_guarded():
            try:
                _build_editor_ui()
            except Exception as exc:
                # Without this the stub bind stays ready=False forever and every
                # SCENE command would answer "仍在加载".
                try:
                    loading_lbl.config(text=f"SCENE 编辑器加载失败：{exc}")
                except tk.TclError:
                    pass
                _unbind_scene_early(config.SCREEN_STORY_SCENE)
                if getattr(self, "_scene_content_dialog", None) is dlg:
                    self._scene_content_dialog = None
                raise

        parent.after(1, _build_editor_ui_guarded)
        return result_holder[0]


def _presave_story_before_action(on_save_story, persist_scene, parent) -> bool:
    """t213: 生成节目等动作前先保存。返回 False 表示已弹窗报错、应中止。"""
    import inspect

    try:
        if callable(on_save_story):
            try:
                takes_quiet = "quiet" in inspect.signature(on_save_story).parameters
            except (TypeError, ValueError):
                takes_quiet = False
            if takes_quiet:
                return bool(on_save_story(quiet=True))
        if callable(persist_scene):
            ok, msg = persist_scene()
            if not ok:
                messagebox.showerror(
                    "场景内容无效",
                    (msg or "没有写回场景内容。") + "\n\n请改正 JSON 后再试。",
                    parent=parent,
                )
                return False
            if callable(on_save_story):
                on_save_story()
        return True
    except Exception as e:
        messagebox.showerror("保存失败", f"保存失败，已取消：{e}", parent=parent)
        return False


def _row_has_pref(video_detail, key: str) -> bool:
    """t224u: 这一条（或它的项目）自己存过这个选项吗？存过就用它，没存过才用频道偏好。"""
    if not isinstance(video_detail, dict):
        return False
    pp = video_detail.get(project_manager.PROJECT_PROFILE_KEY)
    return any(isinstance(src, dict) and str(src.get(key) or "").strip() for src in (video_detail, pp))

