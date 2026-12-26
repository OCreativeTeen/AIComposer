import os
import sys
import subprocess
import json
import re
import threading
import glob
import copy

import config
import config_channel
import config_prompt
from datetime import datetime


from utility import llm_api
from utility.file_util import safe_copy_overwrite, safe_remove, safe_clipboard_json_copy, show_auto_close_popup
from gui.choice_dialog import askchoice
import project_manager

try:
    from tkcalendar import Calendar as TkCalendar
except ImportError:
    TkCalendar = None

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

# 导入所需模块
import tkinter as tk
import tkinter.ttk as ttk
import tkinter.messagebox as messagebox
import tkinter.simpledialog as simpledialog
from tkinter import filedialog
from utility.file_util import _AUDIO_DROP_SUFFIXES, _TEXT_DROP_SUFFIXES, _VIDEO_DROP_SUFFIXES, _collect_unique_file_paths, _drop_suffix, _is_existing_file, _is_plain_text_file_path, _is_windows_file_in_use, _media_kind_for_path, _move_file_to_dest_with_fallback, _read_plain_text_file, _sanitize_list_row_id_stem, _win_long_path  # re-export
from utility.media_probe import _ffprobe_video_height, _media_duration_seconds  # re-export
from utility.pdf_util import _images_to_temp_pdf, _pdf_page_count  # re-export
from utility.tags_text import _plain_item_tags, _strip_markdown_embedded_images  # re-export
from utility.time_util import _format_publish_display_date, _should_update_upload_date  # re-export
from utility.scene_json import _parse_scene_json_list, _scene_content_nonempty_value  # re-export
from gui.raise_window import _drop_topmost, _force_tk_repaint, _hwnds_for_tk, _map_tk_window_noactivate, _raise_own_window  # re-export
from gui.clipboard_util import _copy_file_to_clipboard_hdrop, _copy_text_to_clipboard, _dnd_normalize_file_paths, _dnd_paths_splitlist, _read_host_clipboard_text  # re-export
from gui.dl.youtube_dl import MediaDownloader, YOUTUBE_AUDIO_FORMAT_FALLBACKS, YOUTUBE_VIDEO_FORMAT_FALLBACKS, YOUTUBE_VIDEO_MIN_HEIGHT_TO_SKIP_REDOWNLOAD, _GENERIC_PROJECT_VIDEO_TITLES, _YT_DOWNLOAD_PREFS_JSON, _channel_list_dir_for_media_downloader, _downloader_aux_dir, _infer_channel_list_item_media_dir, _iter_node_executable_candidates, _log_yt_downloaded_format_info, _normalize_channel_list_item_for_storage, _normalize_channel_videos_for_storage, _normalize_youtube_watch_url, _sync_project_video_title_on_list_row, _verify_node_executable, _video_youtube_id, _write_channel_list_json_file, _youtube_best_video_ydl_opts, _youtube_format_error_message, _youtube_row_display_title, _youtube_row_project_title, _youtube_row_source_title  # re-export
from gui.dl.list_store import GEN_VIDEO_SLIDE_KEY, _STORY_COPY_PROJECT_KEYS, _apply_project_config_to_list_row, _channel_list_row_complete_score, _channel_list_row_dedupe_key, _channel_list_row_tree_key, _copy_story_list_row, _drop_cloned_duplicates_of_row, _find_cloned_project_pids_for_source, _find_gen_video_slide_for_row, _fresh_story_row_id, _gen_video_id_stem_candidates_for_row, _is_viewing_topic_category_program_list, _list_json_item_matches_pid, _list_row_index_for_pid, _persist_channel_videos, _remove_pid_from_topic_category_lists, _topic_category_program_list_path, _upsert_topic_category_program_list_row, _video_detail_project_pid, _video_detail_source_keys, _youtube_row_list_display_title, _youtube_row_list_suffix_title, _youtube_row_scene_meta_title, dedupe_channel_video_list  # re-export
from gui.dl.gen_video_files import STORY_MEDIA_KEY, STORY_TRANSCRIPT_KEY, _find_gen_video_mp4_for_row, _find_gen_video_webp_for_row, _find_item_media_file, _find_item_transcript_file, _gen_video_cover_webp_dest_filename, _gen_video_slide_pdf_dest_filename, _gen_video_storage_dir, _item_transcript_text, _title_from_cover_image_path  # re-export
from gui.dl.program_clipboard import ChannelClipboardManagerWindow, LEGACY_CHANNEL_CLIPBOARD_JSON_NAME, PROGRAM_CLIPBOARD_JSON_NAME, _dedupe_program_clipboard_items_by_preview, _load_program_clipboard_data, _merge_legacy_clipboard_file_into_items, _migrate_legacy_channel_clipboards, _program_clipboard_file, _program_clipboard_make_id, _program_clipboard_manager_window, _program_clipboard_preview_key, _program_clipboard_source_label, _save_program_clipboard_data, channel_clipboard_append_item, program_clipboard_append_item  # re-export
from gui.dl.publish_schedule import _INPUT_PUBLISH_TXT_RE, _apply_publish_create_date, _find_category_subfolder, _folder_english_prefix, _gen_video_publish_mp4_if_ready, _is_already_in_category_folder, _move_published_input_media_files, _parse_input_media_category_short_code, _publish_cell_display, _resolve_review_publish_mp4_path, _scan_input_media_publish_map, ask_publish_schedule_dialog  # re-export
from gui.dl.workflow_launch import _begin_workflow_launch, _focus_open_workflow, _launch_gui_wf_from_list_json, _launch_gui_wf_open_pid, _release_workflow_launch, _watch_workflow_launch, _workflow_launch_guard, _workflow_launch_guard_lock  # re-export
import gui.dl.prompts_notebooklm as _pnb
from gui.dl.prompts_notebooklm import _MEDIA_SCENE_LENGTH_NOTE, _MEDIA_SCENE_TIMING_NOTE, _build_notebooklm_prompt_for_row, _format_nb_prompt_template, _image_material_override, _media_length_line, _media_material_override, _media_source_blurb, _notebooklm_prompt_context_from_video_detail, _notebooklm_row_tags_text, _notebooklm_row_topic_fields, _pdf_scene_generation_instruction, _prompt_choice_entries, _prompt_text_for_material, _resolve_combined_prompt_template, _scene_entry_heading, _scene_prompt_narrator, _transcript_source_blurb  # re-export
from gui.dl.slides_pdf import _SUMMARY_IMAGE_SUFFIXES, _download_slide_files, _pdf_pages_as_scene_source, _slide_thumb_image, ask_download_slide_pdf  # re-export
from gui.dl.summary_window import _fit_story_summary_window, _refresh_summary_window_title  # re-export
from gui.dl.cover_title import _apply_project_video_title, _apply_video_title_before_cover_save, _ask_video_title_before_cover_save_dialog, _cover_save_story_title, _cover_title_preset_options, _scene_captions_for_cover_title, accept_summary_cover_image, save_cover_image_as_gen_video_webp, save_pil_image_to_cover_array  # re-export

















































def _bind_text_editor_replace_from_clipboard_on_double_click(tx, clipboard_host) -> None:
    """双击编辑区：若系统剪贴板有非空内容，则用其替换全文。"""
    def _on_double(_event=None):
        clip = (_read_host_clipboard_text(clipboard_host) or "").strip()
        if not clip:
            return "break"
        tx.delete("1.0", tk.END)
        tx.insert("1.0", clip)
        return "break"

    tx.bind("<Double-Button-1>", _on_double, add="+")
































































def _project_look_from_row(vd, cfg=None) -> tuple[str, str, str]:
    """一条故事上的风格、对话方式、解说员。项目配置优先，没有再用这条上的值。"""
    sources = []
    if isinstance(cfg, dict):
        sources.append(cfg)
    if isinstance(vd, dict):
        pp = vd.get(project_manager.PROJECT_PROFILE_KEY)
        if isinstance(pp, dict):
            sources.append(pp)
        sources.append(vd)
    visual_style = ""
    dialogue_mode = ""
    narrator = ""
    for src in sources:
        if not visual_style:
            vs = config.match_visual_style(src.get("visual_style") or "")
            if vs:
                visual_style = vs
        if not dialogue_mode:
            talk = (src.get("dialogue_mode") or "").strip()
            if talk in config.DIALOGUE_MODE_OPTIONS:
                dialogue_mode = talk
        if not narrator:
            nar = (src.get("narrator") or "").strip()
            if nar:
                narrator = nar
    if not visual_style:
        visual_style = config.match_visual_style(project_manager.LAST_VISUAL_STYLE)
        if not visual_style and config.VISUAL_STYLE_OPTIONS:
            visual_style = config.VISUAL_STYLE_OPTIONS[0]
    return (
        visual_style,
        dialogue_mode or config.normalize_dialogue_mode(""),
        narrator or (project_manager.LAST_NARRATOR or ""),
    )



























































def _start_scene_auto_ref_images(app, parent, video_detail, scenes, src_kind, set_scene_json, get_scene_json, persist,
                                 pdf_per_page: bool = True) -> None:
    """t409u: 生成场景成功、保存以后自动配图。t275: PDF「一页一个场景」→ 第 k 页直接对第 k 场（不用 Strata 判断）；
    PDF「当文字内容」→ 不自动配图（要配图用户在 PDF 资源上右键 → 图片对场景）；来源是视频 → 每场按起止取中段一帧。
    后台跑、不挡界面，结果追加到每一场的 ref_images，再写回编辑框并保存。文字 / 音频 / 信息图来源不动。"""
    if str(src_kind or "").strip().lower() == "pdf" and not pdf_per_page:
        print("[场景配图] PDF 当文字内容生成的场景：不自动配图（要配图：在 PDF 资源上右键 → 图片对场景）")
        return
    try:
        from utility.material_image_matcher import start_auto_attach
        from utility.scene_json import _parse_scene_json_list
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ 场景配图没有启动：{exc}")
        return
    path = str(video_detail.get("scene_source_path") or "").strip()

    def _current():
        if callable(get_scene_json):
            try:
                parsed = _parse_scene_json_list(get_scene_json() or "")
            except Exception:  # noqa: BLE001  窗口关了 / 编辑框里不是 JSON
                parsed = None
            if parsed:
                return [s for s in parsed if isinstance(s, dict)]
        sc = video_detail.get("scene_content")
        return [s for s in sc if isinstance(s, dict)] if isinstance(sc, list) else []

    def _commit(current, _added):
        video_detail["scene_content"] = current
        try:
            set_scene_json(json.dumps(current, ensure_ascii=False, indent=2))
        except Exception:  # noqa: BLE001
            pass
        try:
            alive = parent is not None and bool(parent.winfo_exists())
        except Exception:  # noqa: BLE001
            alive = False
        persist(video_detail, parent=parent if alive else None)

    root = getattr(app, "root", None) or parent
    extra = {}
    if str(src_kind or "").strip().lower() == "pdf" and path:
        try:  # t267: PDF 选了页范围 → 只对选中的页抽图配图（页码仍是原文档的页码）
            from utility import pdf_range

            pages = pdf_range.source_pages_arg(video_detail, path)  # t271: 用场景生成时记下的范围
            if pages:
                extra["pages"] = pages
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ PDF 页范围没读到，按整份配图：{exc}")
        extra["direct"] = True  # t275: 一页一个场景，页和场景一一对应
    try:
        start_auto_attach(root.after, src_kind, path, scenes, get_current=_current, commit=_commit, **extra)
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ 场景配图没有启动：{exc}")


def apply_scene_content_from_editor_text(
    video_detail: dict,
    raw: str,
    *,
    allow_clear: bool = False,
) -> tuple[bool, str, list | None]:
    """Parse scene_content JSON from the editor and assign to ``video_detail`` (no disk I/O)."""
    if not isinstance(video_detail, dict):
        return False, "invalid video_detail", None
    text = (raw or "").strip()
    if not text:
        if not allow_clear:
            return False, "scene_content 为空", None
        video_detail.pop("scene_content", None)
        return True, "cleared scene_content", []
    try:
        parsed = json.loads(safe_clipboard_json_copy(text))
    except (json.JSONDecodeError, TypeError) as e:
        return False, f"无法解析 scene_content：{e}", None
    if not isinstance(parsed, list):
        return False, "scene_content 必须是 JSON 数组（以 [ 开头的 list）。", None
    if not parsed:
        return False, "解析后无有效场景条目，请检查 JSON 结构。", None
    from utility.scene_shot import ensure_scene_shots

    ensure_scene_shots(parsed)  # t440u: 保存时没有 shot 的场补 "1-1"
    video_detail["scene_content"] = parsed
    return True, f"parsed {len(parsed)} scene(s)", parsed


def empty_scene_save_is_ok(video_detail, message: str) -> bool:
    """这一条本来就没有场景时，空的 scene_content 不算保存失败。生成节目可以只用 PDF 材料。"""
    if (message or "").strip() != "scene_content 为空":
        return False
    scenes = video_detail.get("scene_content") if isinstance(video_detail, dict) else None
    return not scenes


def _normalize_scene_dict_entry(item: dict) -> dict | None:
    """单条 scene JSON：保留 LLM 返回的全部字段。"""
    if not isinstance(item, dict):
        return None
    out: dict = {}
    for k, v in item.items():
        if isinstance(v, str):
            sv = v.strip()
            if sv:
                out[k] = sv
        elif v is not None:
            out[k] = v
    if not out:
        return None
    episode = out.get("episode")
    if isinstance(episode, bool):
        out.pop("episode", None)
    elif isinstance(episode, (int, float)):
        out["episode"] = str(int(episode))
    elif isinstance(episode, str):
        episode = episode.strip()
        if episode:
            out["episode"] = episode
        else:
            out.pop("episode", None)
    project_manager.normalize_scene_content_item_for_workflow(out)
    heading = _scene_entry_heading(out)
    body = (out.get("visual") or out.get("content") or "").strip()
    speak_action = (out.get("speak_action") or "").strip()
    actor = (out.get("actor") or "").strip()
    if not heading and not body and not speak_action and not actor:
        return None
    return out


def _episode_choice_is_all(episode: str) -> bool:
    ep = (episode or "").strip().lower()
    return ep in ("", "all", "全部")


def _episode_choice_label(episode: str) -> str:
    if _episode_choice_is_all(episode):
        return "全部"
    return (episode or "").strip()


def _episode_ids_in_scenes(scenes: list | None) -> list[str]:
    """JSON 里实际出现的 episode，按数字排序。没有任何 episode 时为空。"""
    seen: list[str] = []
    for item in scenes or []:
        if not isinstance(item, dict):
            continue
        ep = item.get("episode")
        if ep is None:
            continue
        text = str(ep).strip()
        if text and text not in seen:
            seen.append(text)
    if seen and all(text.isdigit() for text in seen):
        seen.sort(key=int)
    return seen


def _filter_scenes_by_episode(scenes: list | None, episode: str) -> list:
    entries = [item for item in (scenes or []) if isinstance(item, dict)]
    if _episode_choice_is_all(episode):
        return entries
    want = (episode or "").strip()
    return [item for item in entries if str(item.get("episode") or "").strip() == want]










































def _treeview_item_tags_safe(tree, item):
    """读取 Treeview 行的 tags。populate_tree 会删行重建，旧 iid 失效，必须先 exists。"""
    try:
        if tree.exists(item):
            return tree.item(item, "tags")
    except tk.TclError:
        pass
    return ()


def _configure_channel_list_treeview(tree: ttk.Treeview) -> None:
    """频道视频列表：固定列不拉伸（默认 stretch=True 会在宽窗口撑出列间空白）。"""
    present = set(tree["columns"])
    for col, width, anchor in (
        ("#0", 46, "center"),
        ("views", 66, "e"),
        ("heat", 72, "e"),
        ("duration", 50, "center"),
        ("upload_date", 86, "center"),
        ("status", 150, "center"),
        ("analyzed", 100, "center"),
        ("topic_category", 200, "w"),
        ("topic_subtype", 200, "w"),
        ("tags", 200, "w"),
    ):
        if col != "#0" and col not in present:
            continue
        tree.column(col, width=width, minwidth=width, stretch=False, anchor=anchor)
    tree.column("title", width=350, minwidth=200, stretch=True, anchor="w")


def _configure_video_pick_treeview(tree: ttk.Treeview) -> None:
    """新视频选择弹窗：仅标题列拉伸。"""
    for col, width, anchor in (
        ("views", 72, "e"),
        ("duration", 56, "center"),
        ("upload_date", 88, "center"),
    ):
        tree.column(col, width=width, minwidth=width, stretch=False, anchor=anchor)
    tree.column("title", width=450, minwidth=200, stretch=True, anchor="w")








# --- 全频道共享 persistent 剪贴板：``{BASE_AIAGENT_PATH}/program_clipboard.json`` ---

























































def _apply_scene_lm_combo(
    combo,
    combo_var,
    labels: list[str],
    matched: str,
    *,
    host=None,
) -> None:
    """Switch a readonly ttk.Combobox and force the label to repaint on screen."""
    combo_var.set(matched)
    idx = None
    try:
        idx = labels.index(matched)
    except ValueError:
        pass
    state = "readonly"
    try:
        state = str(combo.cget("state"))
    except tk.TclError:
        pass
    try:
        if state == "readonly":
            combo.configure(state="normal")
        if idx is not None:
            combo.current(idx)
        combo.set(matched)
    except tk.TclError:
        try:
            combo.set(matched)
        except Exception:
            pass
    finally:
        try:
            if state == "readonly":
                combo.configure(state="readonly")
        except tk.TclError:
            pass
    if host is not None:
        try:
            combo.update_idletasks()
            host.update_idletasks()
        except tk.TclError:
            pass






_CHANNEL_LIST_TREE_TITLE_MAX_SRC_CHARS = 40




def _apply_video_detail_titles_from_ui(
    video_detail: dict,
    *,
    source_title: str,
    project_title: str = "",
    channel_path: str = "",
) -> None:
    """将摘要窗「视频名称」写回列表行：无项目时改 ``title``；有项目时改 ``title`` + ``project_profile.video_title``。"""
    if not isinstance(video_detail, dict):
        return
    src = (source_title or "").strip()
    proj = (project_title or "").strip()
    prof = video_detail.get(project_manager.PROJECT_PROFILE_KEY)
    if isinstance(prof, dict) and prof:
        if src:
            video_detail["title"] = src
        if proj:
            merged = copy.deepcopy(prof)
            merged["video_title"] = proj
            video_detail[project_manager.PROJECT_PROFILE_KEY] = (
                project_manager.profile_for_list_storage(merged)
            )
    elif src:
        video_detail["title"] = src
    _normalize_channel_list_item_for_storage(video_detail, channel_path or "")


















































































def _open_feature_media_in_explorer(*preferred_files: str) -> None:
    """打开 ``publish/gen_video``；若已有成片/封面则选中对应文件。"""
    gen_dir = _gen_video_storage_dir()
    target = ""
    for fp in preferred_files:
        p = (fp or "").strip()
        if p and os.path.isfile(p):
            target = os.path.normpath(p)
            break
    if target:
        if sys.platform == "win32":
            subprocess.run(["explorer", "/select,", target], check=False)
        else:
            folder = os.path.dirname(target)
            if folder and os.path.isdir(folder):
                if sys.platform == "darwin":
                    subprocess.run(["open", "-R", target], check=False)
                else:
                    subprocess.run(["xdg-open", folder], check=False)
        return
    if gen_dir and os.path.isdir(gen_dir):
        if sys.platform == "win32":
            os.startfile(gen_dir)
        elif sys.platform == "darwin":
            subprocess.run(["open", gen_dir], check=False)
        else:
            subprocess.run(["xdg-open", gen_dir], check=False)










def _open_cover_image_for_row(parent, video_detail: dict) -> bool:
    """用 Windows 默认看图程序（如「照片」）打开 gen_video 封面。"""
    cover_path = _find_gen_video_webp_for_row(video_detail)
    if not cover_path or not os.path.isfile(cover_path):
        messagebox.showwarning(
            "提示",
            "尚无封面图。\n请拖入图片到本窗口生成封面（.webp）。",
            parent=parent,
        )
        return False
    try:
        os.startfile(cover_path)
    except OSError as exc:
        messagebox.showerror(
            "打开失败",
            f"无法打开封面：\n{cover_path}\n\n{exc}",
            parent=parent,
        )
        return False
    return True




def _video_detail_has_scene_content(vd: dict) -> bool:
    if not isinstance(vd, dict):
        return False
    return _scene_content_nonempty_value(vd.get("scene_content"))


def _video_detail_can_create_project(vd: dict) -> bool:
    """``scene_content`` 必须是有效的场景 JSON（t271：不再只看非空）才能新建项目；``analyzed_content`` 可选。"""
    from utility import story_scenes

    return isinstance(vd, dict) and not story_scenes.create_problem(vd.get("scene_content"))





















# INPUT_MEDIA_PATH 下 __数字__简码__标题_.txt，JSON 含 id → 同目录同 stem 的 .mp4 可发布；发布后同 stem 的 mp4/png/txt 可归档到简码/topic_category 对应的子文件夹（如 Identity__...）
































# YouTube GUI管理类
class MediaGUIManager:
    """YouTube GUI管理器 - 处理所有YouTube相关的GUI对话框"""
    
    def __init__(
        self,
        root,
        channel,
        pid,
        tasks,
        log_to_output_func,
        download_output,
        language,
        workflow_gui=None,
        *,
        content_mode: bool = False,
    ):
        self.root = root
        self.workflow_gui = workflow_gui
        self.content_mode = bool(content_mode)

        self.channel = channel
        channel_path = config.get_channel_path(config.get_channel_id(channel))
        self.channel_path = channel_path
        self.youtube_dir = f"{channel_path}/Download"

        os.makedirs(self.youtube_dir, exist_ok=True)
        os.makedirs(f"{self.youtube_dir}/media", exist_ok=True)

        self.pid = pid
        self.tasks = tasks
        self.log_to_output = log_to_output_func
        self.download_output = download_output
        self._input_language = (language or 'zh').strip().lower()
        if self._input_language not in config.LANGUAGES:
            self._input_language = 'zh'
        self.language = self._input_language  # 与 config.LANGUAGES 键一致（欢迎屏已选）
        _dl_lang = 'en' if self._input_language == 'en' else 'zh'  # yt-dlp 字幕常用 en/zh
        
        self.llm_api_local = llm_api.LLMApi(llm_api.TEXT_MODEL)
        self.llm_api = llm_api.LLMApi()
        self.llm_api_manual = llm_api.LLMApi(llm_api.MODEL_MANUAL)  # 最难：直接手动窗口

        # 创建YoutubeDownloader实例
        self.downloader = MediaDownloader(pid, self.youtube_dir, _dl_lang)
        if self.content_mode:
            self.downloader.channel_list_dir = config.ensure_channel_list_by_topic_dir(
                self.channel_path
            )
        
        # 跟踪活跃的摘要生成线程，确保对话框关闭时不会丢失数据
        self.active_summary_threads = []
        self.active_threads_lock = threading.Lock()

        self.topic_choices, self.topic_categories, self.tag_features_map = config.load_topics(channel)
        
        # 初始化主主题分类变量
        self.main_topic_category = None

    def _channel_config_key(self) -> str:
        ch = (self.channel or "").strip()
        if ch:
            return ch
        return os.path.basename(self.channel_path or "")


    def _do_create_new_channel_from_url(self):
        """创建新频道：弹窗输入频道/视频链接，解析出频道名，创建列表（可选获取视频）"""
        url = simpledialog.askstring("创建新频道", "输入 YouTube 频道链接或视频链接：", parent=self.root)
        if not url or not url.strip():
            return None
        url = url.strip()
        try:
            channel_name, channel_url = self.downloader.fetch_channel_info_from_url(url)
        except Exception as e:
            self.root.after(0, lambda e=e: show_auto_close_popup(self.root, "错误", f"解析链接失败: {e}", kind="error"))
            return None
        if not channel_name:
            self.root.after(0, lambda: show_auto_close_popup(self.root, "错误", "无法解析频道名称", kind="error"))
            return None
        new_name = simpledialog.askstring("创建新频道", "频道名称（可修改）:", initialvalue=channel_name, parent=self.root)
        if not new_name or not new_name.strip():
            return None
        channel_name = new_name.strip()
        self.downloader.channel_list_json = os.path.join(self.downloader.channel_list_dir, f"{channel_name}.json")
        self.downloader.channel_videos = []
        os.makedirs(os.path.dirname(self.downloader.channel_list_json), exist_ok=True)
        if channel_url and messagebox.askyesno("获取视频", f"是否从该频道获取热门视频列表？\n\n频道: {channel_name}", parent=self.root):
            cn = self.downloader.list_hot_videos(channel_url, max_videos=5000, min_view_count=0)
            if not cn:
                self.root.after(0, lambda: messagebox.showwarning("提示", "获取视频列表失败或为空", parent=self.root))
                return None
        else:
            _write_channel_list_json_file(self.downloader.channel_list_json, [])
        self.downloader.channel_name = channel_name
        for v in self.downloader.channel_videos:
            self.check_video_status(v)
        return True

    def _load_channel_list_json_into_downloader(self, list_json_path: str) -> bool:
        """读取 ``list/*.json`` 到 ``downloader.channel_videos``（与「频道列表项目管理」选列表后相同）。"""
        list_json_path = (list_json_path or "").strip()
        if not list_json_path or not os.path.isfile(list_json_path):
            messagebox.showwarning("提示", f"列表文件不存在：{list_json_path}", parent=self.root)
            return False

        self.downloader.channel_list_json = list_json_path
        basename = os.path.basename(list_json_path)
        self.downloader.channel_name = os.path.splitext(basename)[0]

        with open(list_json_path, "r", encoding="utf-8") as f:
            channel_videos = json.load(f)

        _normalize_channel_videos_for_storage(channel_videos, self.channel_path or "")

        for video in channel_videos:
            scene_content = video.get("scene_content")
            if isinstance(scene_content, str):
                try:
                    scene_content = json.loads(scene_content)
                except Exception:
                    video.pop("scene_content", None)
                    continue
            if isinstance(scene_content, list) and scene_content:
                from utility.scene_shot import ensure_scene_shots

                ensure_scene_shots(scene_content)  # t440u: 读进来时没有 shot 的场补 "1-1"
                video["scene_content"] = scene_content
            else:
                video.pop("scene_content", None)

        cleaned = dedupe_channel_video_list(channel_videos)

        for video_detail in cleaned:
            video_detail.pop("description", "")
            video_detail.pop("thumbnail", "")
            video_detail.pop("uploader", "")

        _normalize_channel_videos_for_storage(cleaned, self.channel_path or "")
        _write_channel_list_json_file(self.downloader.channel_list_json, cleaned)

        self.downloader.channel_videos = cleaned
        self.downloader.latest_date = max(
            (
                datetime.strptime(v["upload_date"], "%Y%m%d")
                for v in self.downloader.channel_videos
                if v.get("upload_date")
            ),
            default=None,
        )
        if not self.downloader.channel_videos:
            messagebox.showwarning("提示", "视频列表为空", parent=self.root)
            return False

        for video in self.downloader.channel_videos:
            self.check_video_status(video)
        return True

    def open_hot_videos_from_list_json(
        self,
        list_json_path: str,
        *,
        auto_open_summary_row_keys: list[str] | None = None,
    ) -> None:
        """跳过「选择频道列表」弹窗，直接打开热门视频管理；可选自动打开摘要编辑。"""
        self.downloader.language = "en" if self.language == "en" else "zh"
        if not self._load_channel_list_json_into_downloader(list_json_path):
            return
        keys = [str(k).strip() for k in (auto_open_summary_row_keys or []) if str(k).strip()]
        self._show_channel_videos_dialog(auto_open_summary_row_keys=keys)

    def manage_hot_videos(self):
        # 语言已在 YT 欢迎屏（project_manager.show_initial_choice_dialog）选择
        self.downloader.language = 'en' if self.language == 'en' else 'zh'

        # 查找所有热门视频JSON文件
        pattern = os.path.join(self.downloader.channel_list_dir, "*.json")
        json_files = glob.glob(pattern)
        
        # 无已有文件时，直接进入创建新频道流程
        if not json_files:
            if self._do_create_new_channel_from_url():
                self._show_channel_videos_dialog()
            return
        
        # 提取频道名称
        channel_data = []
        for json_file in json_files:
            filename = os.path.basename(json_file)
            # 从文件名中提取频道名：频道名.json -> 频道名
            match = re.match(r'(.+?)\.json', filename)
            if match:
                channel_name = match.group(1)
                # 读取文件获取视频数量
                video_count = 0
                encodings = ['utf-8', 'gbk', 'gb2312', 'latin-1']
                for encoding in encodings:
                    try:
                        with open(json_file, 'r', encoding=encoding) as f:
                            videos = json.load(f)
                            video_count = len(videos) if isinstance(videos, list) else 0
                        break  # 成功读取后退出循环
                    except (UnicodeDecodeError, json.JSONDecodeError) as e:
                        if encoding == encodings[-1]:  # 最后一个编码也失败
                            print(f"❌ 读取频道视频列表失败 (尝试了所有编码): {e}")
                        continue
                    except Exception as e:
                        print(f"❌ 读取频道视频列表失败: {e}")
                        break
                
                channel_data.append({
                    'name': channel_name,
                    'file': json_file,
                    'video_count': video_count
                })
        
        if not channel_data:
            messagebox.showwarning("提示", "未找到有效的频道视频列表")
            return
        
        # 准备选项列表和映射，加入【创建新频道】
        channel_choices = []
        choice_to_channel = {}
        for channel in channel_data:
            choice_text = f"{channel['name']} ({channel['video_count']} 个视频)"
            channel_choices.append(choice_text)
            choice_to_channel[choice_text] = channel
        CREATE_NEW = "【创建新频道】"
        channel_choices.append(CREATE_NEW)
        
        # 使用 askchoice 显示选择对话框
        picked = askchoice("选择频道", channel_choices, parent=self.root)
        if not picked:
            return  # 用户取消
        _, selected_choice = picked
        if selected_choice == CREATE_NEW:
            # 创建新频道（输入频道/视频链接，解析频道名）
            if self._do_create_new_channel_from_url():
                for v in self.downloader.channel_videos:
                    self.check_video_status(v)
                self._show_channel_videos_dialog()
            return
        
        if selected_choice not in choice_to_channel:
            return
        # 获取选中的频道
        channel = choice_to_channel[selected_choice]
        if not self._load_channel_list_json_into_downloader(channel["file"]):
            return
        self._show_channel_videos_dialog()




    def _topic_subtype_filter_names(self) -> list:
        """当前这份 topic 列表里可选的子类型，前面加「全部」。"""
        cat = (self.downloader.channel_name or "").strip()
        names = []
        for item in self.topic_choices or []:
            if not isinstance(item, dict):
                continue
            item_cat = (item.get("topic_category") or item.get("category") or "").strip()
            if item_cat != cat:
                continue
            for sub in item.get("topic_subtypes") or []:
                if isinstance(sub, dict):
                    name = (sub.get("topic_subtype") or "").strip()
                else:
                    name = str(sub or "").strip()
                if name and name not in names:
                    names.append(name)
        for video in self.downloader.channel_videos or []:
            name = (video.get("topic_subtype") or "").strip()
            if name and name not in names:
                names.append(name)
        return ["全部"] + names


    def open_topic_list_file(self, json_path: str):
        """直接打开 ``list_by_topic`` 里指定的一份列表。"""
        self.downloader.language = "en" if self.language == "en" else "zh"
        path = (json_path or "").strip()
        if not path or not os.path.isfile(path):
            messagebox.showwarning("提示", "主题列表不存在", parent=self.root)
            return
        if not self._load_channel_list_json_into_downloader(path):
            return
        self._show_channel_videos_dialog()


    def fetch_text_content(self, video_detail):
        text = config.read_transcript_text_from_video_detail(video_detail)
        return text if text else None

    def _analyze_content_source_text(
        self, video_detail: dict, *, override: str | None = None
    ) -> str:
        """内容概括 / 生成 analyzed_content 的 LLM 用户输入：优先 override → 转录 → 已有 analyzed_content。"""
        if override is not None:
            ov = str(override).strip()
            if ov:
                return ov
        t = (self.fetch_text_content(video_detail) or "").strip()
        if t:
            return t
        return _pnb.analyzed_content_text(
            video_detail.get("analyzed_content"),
            video_detail.get("language") or getattr(self, "language", "") or "",
        )





    def _combined_prompt_text_for_label(
        self,
        video_detail: dict,
        prompt_label: str,
        *,
        instruction: str = "",
        content_override: str | None = None,
        dialogue_mode: str = "",
        prompt_params: dict | None = None,
    ) -> tuple[str, str]:
        """按频道 LM 提示 label 生成完整 prompt 文本（``{content}`` = analyzed_content）。

        ``prompt_params``（可选）：``steps``（故事对话的步数：0 / 不给 = 按故事需要规划场景；1–6 = 固定场景数）、
        ``episodes``（共 N 集；每次生成都是全部集）、``visual_style``（画面风格）。不传 = 旧行为。
        """
        channel_key = self._channel_config_key()
        params = dict(prompt_params or {})
        legacy = config_channel.legacy_step_label(prompt_label or "")
        if legacy and not any(
            (l or "").strip() == (prompt_label or "").strip()
            for l, _ in _prompt_choice_entries(channel_key)
        ):
            # t266: 旧的 "N Step Story" / "Short Story" → 故事对话 + 步数 N（FlyLink 没有故事对话，仍是它自己的固定步数故事）
            _labels = [(l or "").strip() for l, _ in _prompt_choice_entries(channel_key)]
            prompt_label = (config_channel.STEP_STORY_LABEL if config_channel.STEP_STORY_LABEL in _labels
                            else config_channel.SERIES_STYLE_LABELS["story_speak"])
            params.setdefault("steps", legacy)
        from utility import cast_preset as _cast_fresh

        if (_cast_fresh.dynamic_cast_enabled(video_detail) and _cast_fresh.mode_for_label(prompt_label) in ("podcast", "story_speak")
                and not _cast_fresh.is_fresh_view(video_detail)):
            # t276: 动态生成人物 → 任何场景提示词（生成 / 手动复制）都不带原来的人物栏（含讲员）
            video_detail = _cast_fresh.fresh_cast_view(video_detail)
        lbl, template, idx = _resolve_combined_prompt_template(
            channel_key, label=prompt_label
        )
        if not template:
            return "", ""
        if config_channel.is_step_image_label(lbl):
            # 图片分解：只出图片指令（无 {content} / soul），图片由用户带到 AI 图片工具。
            return lbl, config_prompt.build_step_image_clipbody(
                params.get("steps") or 1,
                visual_style=str(params.get("visual_style") or project_manager.LAST_VISUAL_STYLE or ""),
                main_character="\n".join(x for x in (
                    _pnb.story_cast_summary(video_detail),
                    ("Setting: " + _pnb.story_setting_phrase(video_detail)) if _pnb.story_setting_phrase(video_detail) else "",
                    __import__("utility.story_stage", fromlist=["short_line"]).short_line(  # t191u
                        __import__("utility.story_stage", fromlist=["info_from"]).info_from(video_detail)),
                ) if x),
            )
        if config_channel.is_scene_summary_image_label(lbl):
            # 场景总图：全部 scene_content → 一张总图（幻灯提示「单图」同一构建函数）；没有场景时为空。
            scenes = params.get("scenes")
            if not isinstance(scenes, list):
                scenes = video_detail.get("scene_content") if isinstance(video_detail, dict) else None
            scenes = [s for s in (scenes or []) if isinstance(s, dict)] if isinstance(scenes, list) else []
            if not scenes:
                return lbl, ""
            from utility import story_stage as _story_stage  # t191u: 场景总图也加一句舞台

            _stage_line = _story_stage.short_line(_story_stage.info_from(video_detail))
            return lbl, (_stage_line + "\n\n" if _stage_line else "") + config_prompt.build_scene_summary_image_prompt(
                scenes,
                visual_style=str(params.get("visual_style") or project_manager.LAST_VISUAL_STYLE or ""),
                host_narrator=_project_look_from_row(video_detail)[2],
                region=_pnb.story_setting_region_era(video_detail)[0],
                era=_pnb.story_setting_region_era(video_detail)[1],
            )
        # t263: 讲员的真实情况（有没有讲员、有没有肖像）决定说话 / 表演规则；每次现算，不写死在模板里
        if config_channel.series_style_key(lbl) == "story_act":
            video_detail = dict(video_detail, dynamic_cast=False)
        params.setdefault("host_case", _pnb.scene_host_case(video_detail, str(params.get("visual_style") or "") or None))
        template = config_channel.resolve_dynamic_scene_template(lbl, template, params)
        cat, sub, topic = _notebooklm_row_topic_fields(video_detail)
        prompt = _build_notebooklm_prompt_for_row(
            self,
            video_detail,
            template,
            instruction=instruction,
            sections=idx + 1,
            topic=topic,
            tags=_notebooklm_row_tags_text(video_detail),
            topic_category=cat,
            topic_subtype=sub,
            content_override=content_override,
            dialogue_mode=dialogue_mode,
            visual_style=str(params.get("visual_style") or ""),
        )
        return lbl, prompt


    def _generate_scene_content_from_notebooklm_prompt(
        self,
        video_detail: dict,
        prompt_label: str,
        *,
        instruction: str = "",
        content_override: str | None = None,
        dialogue_mode: str = "",
        attachment: str = "",
        prompt_params: dict | None = None,
        text_backend: str = "",
        from_transcript: bool = False,
        pdf_user_instruction: str | None = None,
        pdf_first_page: int = 1,
        strata_ask=None,
    ) -> list | None:
        """用所选 LM 提示生成 scene_content array。默认 {content} 为 analyzed_content。

        t272: Strata + PDF 附件 → 一页一页看图（_generate_pdf_scenes_per_page_strata），一页一场；
        ``pdf_user_instruction`` = 用户自己写的说明（不含「共 n 页 n 场」那句，那句只给整份 PDF 的 Grok / Gemini 用）；
        ``pdf_first_page`` = 选中范围的开始页（原文件的页号）；``strata_ask`` = 测试用的假 Strata。"""
        has_override = content_override is not None and str(content_override).strip()
        if not has_override and not _pnb.analyzed_content_text(video_detail.get("analyzed_content")):
            return None
        # t263: 场景生成必须先有人物（所有入口都走这里）：没有人物就不生成，告诉用户先按「人物设置」
        _cast_ok, _cast_why = _pnb.scene_cast_check(video_detail, prompt_label)
        if not _cast_ok:
            raise ValueError(_cast_why)
        # t276: 勾了「动态生成人物」（播客 / 故事对话 / 故事表演）→ 原来的人物栏（含讲员）这次完全不用、不发给模型；
        # 人物全部从内容里找，生成完人物栏整个换成找出来的人（_merge_dynamic_cast / Strata 一页一页时 run_pages 的累计名单）。
        from utility import cast_preset as _cast_fresh

        fresh_cast = _cast_fresh.dynamic_cast_enabled(video_detail) and _cast_fresh.mode_for_label(prompt_label) in ("podcast", "story")
        gen_vd = _cast_fresh.fresh_cast_view(video_detail) if fresh_cast else video_detail
        if fresh_cast:
            print("动态生成人物：这次不用原来的人物栏（含讲员），人物全部从内容里找，生成完人物栏整个换掉")
        if llm_api.LLMApi._attachment_kind((attachment or "").strip()) == "pdf" and (
            config_channel.series_style_key(prompt_label) == "story"
        ):
            # t273: PDF 来源一律一页一个场景（所有后端）：故事对话的步数（1–6 固定场景数）不用。界面已经归 0，这里再保一道。
            prompt_params = dict(prompt_params or {}, steps=0)
        if (text_backend or "").strip().lower() == "strata" and llm_api.LLMApi._attachment_kind(
            (attachment or "").strip()
        ) == "pdf":
            return self._generate_pdf_scenes_per_page_strata(
                video_detail,
                prompt_label,
                instruction=instruction if pdf_user_instruction is None else pdf_user_instruction,
                attachment=(attachment or "").strip(),
                prompt_params=prompt_params,
                dialogue_mode=dialogue_mode,
                first_page=pdf_first_page,
                ask=strata_ask,
            )
        _, prompt = self._combined_prompt_text_for_label(
            gen_vd,  # t276: 动态生成人物 = 不带原来的人物栏
            prompt_label,
            instruction=instruction,
            content_override=content_override,
            dialogue_mode=dialogue_mode,
            prompt_params=prompt_params,
        )
        if not (prompt or "").strip():
            return None
        # t167u: 四个后端共用：每场少人、少交换、约 10 秒说完。
        # 音频 / 视频的讲话必须是文字稿原句，这条「压缩对白」会把原话改写掉，所以不附上。
        import config_prompt as _cp
        if not from_transcript:
            prompt = prompt.rstrip() + "\n\n" + _cp.scene_dialogue_budget_block().strip() + "\n"
        prompt = prompt.rstrip() + "\n\n" + _cp.scene_speaker_id_block().strip() + "\n"  # t174u
        backend = (text_backend or "").strip().lower()
        if backend in ("deepseek", "strata"):
            # t121u/t122u: DeepSeek API / 本机 Strata 直接调用，不开手动窗口；失败直接报错（不转手动）。只收文字。
            who = "DeepSeek" if backend == "deepseek" else "Strata"
            kind = llm_api.LLMApi._attachment_kind((attachment or "").strip())
            if kind in ("pdf", "audio", "video"):
                raise RuntimeError(f"素材是 PDF/音视频，{who} 不支持（只收文字），请选 Grok 或 Gemini。")
            if backend == "deepseek" and not os.getenv("DEEPSEEK_API_KEY"):
                raise RuntimeError("没有找到 DeepSeek 密钥：请在 .env 里加一行 DEEPSEEK_API_KEY=你的密钥。")
            ds = llm_api.LLMApi(llm_api.DEEPSEEK if backend == "deepseek" else llm_api.STRATA)
            ds.manual_fallback = False
            if backend == "strata":
                ds.strata_client = ds.strata_client.with_options(timeout=llm_api.STRATA_SCENE_TIMEOUT_S)
            parsed = ds.generate_json(prompt, "", expect_list=True)
            if not parsed and ds.last_error:
                raise RuntimeError(f"{who} 调用失败：{ds.last_error}")
        else:
            parsed = self.llm_api_manual.generate_json(
                prompt, "", expect_list=True, attachment=(attachment or "").strip() or None,
                extra=({"text_backend": backend} if backend in ("grok", "gemini") else None),
            )
        if isinstance(parsed, dict):
            one = _normalize_scene_dict_entry(parsed)
            out = [one] if one else None
        elif isinstance(parsed, list):
            out = []
            for it in parsed:
                n = _normalize_scene_dict_entry(it) if isinstance(it, dict) else None
                if n:
                    out.append(n)
            out = out if out else None
        else:
            out = None
        if out:
            self._merge_dynamic_cast(video_detail, out, prompt_label, fresh=fresh_cast)  # t272 / t276: 人物栏换成找出来的人
        return out

    @staticmethod
    def _store_story_actors(video_detail: dict, cast_text: str) -> None:
        """名单写回这一条（和 project_profile 里的那一份）。"""
        video_detail["story_actors"] = cast_text
        prof = video_detail.get(project_manager.PROJECT_PROFILE_KEY)
        if isinstance(prof, dict):
            prof["story_actors"] = cast_text

    @staticmethod
    def _log_cast_replaced(old: str, new: str) -> None:
        """t276: 人物栏被整个换掉时记一行（原来的肖像 / 声音文件不删，只是不再在人物栏里）。"""
        old, new = (old or "").strip(), (new or "").strip()
        if old == new:
            return
        print(f"动态生成人物：人物栏已整个换成内容里的人物：{new or '（没找到人物）'}")
        if old:
            print(f"动态生成人物：原来的人物栏不要了：{old}（他们的肖像 / 声音文件还在，只是不在人物栏里了）")

    def _merge_dynamic_cast(self, video_detail: dict, scenes: list, prompt_label: str, fresh: bool = False) -> None:
        """t272: 「动态生成人物」整份一次生成（Grok / Gemini / DeepSeek）之后：按场景顺序把 actor 里的新人物并进名单，
        人物栏最多 10 个人物（t279，讲员不算；每一场还是最多 4 个人）；名单里已有的人，actor 里写成名单里的 id（前后一致）。没勾 = 什么都不做。
        t276: ``fresh`` = 原来的人物栏（含讲员）不算：名单从空开始，生成完人物栏整个换成场景里找出来的人。"""
        from utility import cast_preset

        if cast_preset.mode_for_label(prompt_label) == "story_act" or not cast_preset.dynamic_cast_enabled(video_detail):
            return
        if fresh:  # t278: 每场自己找的人，全部生成完一次归拢（Strata），不再按场景顺序累加
            self._consolidate_dynamic_cast(video_detail, scenes, prompt_label)
            return
        mode = cast_preset.mode_for_label(prompt_label)
        old = str(_pnb._story_cast_text(video_detail) or "")
        cast = "" if fresh else old
        for i, sc in enumerate(scenes, 1):
            cast, actor, notes = cast_preset.merge_scene_people(
                cast, str(sc.get("actor") or ""), mode=mode, allow_host=(mode == "podcast"))
            if actor or "actor" in sc:
                sc["actor"] = actor
            for note in notes:
                print(f"动态人物：第 {i} 场 {note}")
        self._store_story_actors(video_detail, cast)
        if fresh:
            self._log_cast_replaced(old, cast)

    def _consolidate_dynamic_cast(self, video_detail: dict, scenes: list, prompt_label: str) -> dict:
        """t278: 「动态生成人物」全部场景生成完以后：每场自己找的人 → 一次 Strata 归拢（同一个人并成一个、改正
        性别 / 年龄段 / 民族、最多 10 个人物（t279），讲员只在播客要）→ 改写每场 actor 和 <N>；人物栏整个换成最终名单（不带括号）。
        Strata 失败重试 1 次，再不行本地按名字合并（日志写清楚）。``self._cast_consolidate_ask`` 可换成假的（测试）。"""
        from utility import cast_consolidate
        from utility import cast_preset

        mode = cast_preset.mode_for_label(prompt_label)
        old = str(_pnb._story_cast_text(video_detail) or "")
        print(f"[场景生成] 动态生成人物：{len(scenes)} 场都生成完了，归拢人物（Strata）…")
        res = cast_consolidate.consolidate(
            scenes, mode=mode, ask=getattr(self, "_cast_consolidate_ask", None),
            cap=cast_preset.DYNAMIC_CAST_MAX_PEOPLE,
            setting=_pnb.story_setting_context(video_detail),  # t280: 地域 / 时代 / 舞台
        )
        self._store_story_actors(video_detail, res["cast"])
        self._log_cast_replaced(old, res["cast"])
        return res

    def _generate_pdf_scenes_per_page_strata(
        self,
        video_detail: dict,
        prompt_label: str,
        *,
        instruction: str = "",
        attachment: str = "",
        prompt_params: dict | None = None,
        dialogue_mode: str = "",
        first_page: int = 1,
        ask=None,
    ) -> list | None:
        """t272: PDF 来源 + Strata：选中的每一页渲染成图，按页序一页一页发给 Strata，一页一场（n 页 = n 场）。

        每页的提示词 = 叙事方式（播客 / 故事对话 / 故事表演）的场景提示词 + 这一页的说明；
        t278: 勾了「动态生成人物」时每页自己找人（不带前面页的人物），全部页跑完一次归拢（_consolidate_dynamic_cast）；
        Strata 看图用 utility.material_image_matcher.strata_scene_vision（和 _strata_vision 同一套调用）。"""
        import shutil
        import tempfile

        import config_prompt as _cp
        from utility import cast_preset
        from utility import pdf_scene_pages as _psp

        if not (attachment and os.path.isfile(attachment)):
            raise RuntimeError(f"PDF 文件不存在：{attachment}")
        mode = cast_preset.mode_for_label(prompt_label)
        dynamic = mode != "story_act" and cast_preset.dynamic_cast_enabled(video_detail)
        # t276: 动态生成人物 → 累计名单从空开始，原来的人物栏（含讲员）不发给 Strata
        fresh = bool(dynamic and mode)
        src_vd = cast_preset.fresh_cast_view(video_detail) if fresh else video_detail
        old_cast = str(_pnb._story_cast_text(video_detail) or "")
        base_params = dict(prompt_params or {})
        base_params["steps"] = 0  # 一页一场：不用「固定 N 场」
        base_params["episodes"] = 1
        if ask is None:
            from utility import material_image_matcher as _mim

            ask = _mim.strata_scene_vision
        pdf_name = os.path.basename(attachment)
        tmp = tempfile.mkdtemp(prefix="t272_pages_")
        try:
            images = _psp.render_pages(attachment, tmp)
            if not images:
                raise RuntimeError("PDF 里没有页")
            texts = _psp.page_texts(attachment)
            first = max(1, int(first_page or 1))
            cast0 = _pnb._story_cast_text(src_vd)
            setting = _pnb.story_setting_context(video_detail)  # t280: 每页的用户文字也提醒 地域 / 时代 / 舞台

            def build(k, n, cast, scenes):
                vd = dict(src_vd)
                if cast0 is not None or dynamic:
                    vd["story_actors"] = cast
                note = (
                    f"PDF page {k} of {n} (page {first + k - 1} of the original file {pdf_name}). "
                    "The picture of this page is attached. Judge each person's age band from the face and body: "
                    "kids, youth, teenager, mature, or senior. Source rule: one scene per page, in page order."
                )
                _lbl, system = self._combined_prompt_text_for_label(
                    vd, prompt_label, instruction=instruction, content_override=note,
                    dialogue_mode=dialogue_mode, prompt_params=base_params,
                )
                if not (system or "").strip():
                    raise RuntimeError("这个叙事方式没有场景提示词")
                system = system.rstrip() + "\n\n" + _cp.scene_dialogue_budget_block().strip() + "\n"
                system = system.rstrip() + "\n\n" + _cp.scene_speaker_id_block().strip() + "\n"
                user = _psp.page_user_text(
                    k, n, original_page=first + k - 1, page_text=(texts[k - 1] if k - 1 < len(texts) else ""),
                    cast_text=str(cast or ""), scenes=scenes, independent=fresh, setting=setting,
                )
                return system, user

            res = _psp.run_pages(
                images, ask, build, texts=texts, first_page=first, cast_text=str(cast0 or ""), mode=mode,
                dynamic=dynamic, cap=cast_preset.DYNAMIC_CAST_MAX_PEOPLE, allow_host=(mode == "podcast"),
                on_progress=lambda k, n: print(f"[场景生成] Strata 第 {k}/{n} 页 …"),
                independent=fresh,  # t278: 每页自己找人，前面页的人物不带过来
            )
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        out = []
        for it in res["scenes"]:
            n = _normalize_scene_dict_entry(it) if isinstance(it, dict) else None
            if n:
                out.append(n)
        if len(out) != len(res["scenes"]):
            raise RuntimeError("Strata 回的有场景缺必要的字段，没有生成")
        for note in res.get("notes") or []:
            print(f"动态人物：{note}")
        if fresh and out:
            self._consolidate_dynamic_cast(video_detail, out, prompt_label)  # t278: 全部页跑完一次归拢
        elif dynamic:
            self._store_story_actors(video_detail, res["cast"])
            if fresh:
                self._log_cast_replaced(old_cast, res["cast"])
        return out or None

    def _run_scene_smart_generate_async(
        self,
        parent,
        video_detail: dict,
        prompt_label: str,
        set_scene_json,
        *,
        get_instruction=None,
        on_busy=None,
        on_idle=None,
        persist_fn=None,
        on_saved=None,
        on_title_updated=None,
        content_override: str | None = None,
        dialogue_mode: str = "",
        attachment: str = "",
        prompt_params: dict | None = None,
        text_backend: str = "",
        scene_source: str = "",
        scene_source_path: str = "",
        get_scene_json=None,
        scene_source_range: dict | None = None,
        pdf_user_instruction: str | None = None,
    ) -> bool:
        """智能生成 scene_content：替换现有内容并自动保存。text_backend: "grok" / "gemini"（CLI自动 用哪个网页）。"""
        channel_key = self._channel_config_key()
        if not prompt_label:
            prompt_label = config_channel.default_scene_prompt_label(
                [l for l, _t in _prompt_choice_entries(channel_key)])
        has_override = content_override is not None and str(content_override).strip()
        if (
            str(text_backend or "").strip().lower() != "ffmpeg"
            and not has_override
            and not _pnb.analyzed_content_text(video_detail.get("analyzed_content"))
        ):
            messagebox.showwarning(
                "提示",
                "智能生成需要 analyzed_content 作为 {content} 原始材料。\n请先在「分析」中填写或生成内容。",
                parent=parent,
            )
            return False
        if str(text_backend or "").strip().lower() != "ffmpeg" and not prompt_label and not _prompt_choice_entries(channel_key):
            messagebox.showwarning(
                "提示",
                "当前频道未配置可用的 LM 提示词，无法智能生成。",
                parent=parent,
            )
            return False
        if on_busy:
            on_busy()

        def work():
            err_msg = ""
            scenes: list | None = None
            instr = (get_instruction() or "").strip() if callable(get_instruction) else ""
            try:
                if str(text_backend or "").strip().lower() == "ffmpeg":
                    from gui.dl.prompts_notebooklm import SCENE_SPAN_DEFAULT, clamp_scene_span
                    from utility.media_transcript import read_timed_transcript_text
                    from utility.silence_scenes import build_silence_scenes

                    lo, hi = clamp_scene_span(
                        video_detail.get("scene_span_min", SCENE_SPAN_DEFAULT[0]),
                        video_detail.get("scene_span_max", SCENE_SPAN_DEFAULT[1]),
                    )
                    transcript_text = read_timed_transcript_text(scene_source_path, video_detail)
                    scenes, actors = build_silence_scenes(
                        scene_source_path, transcript_text, lo, hi,
                        region=str(video_detail.get("setting_region") or ""),
                    )
                    video_detail["story_actors"] = actors
                    print(f"FFMPEG: 按长停顿分成 {len(scenes)} 场，人物 {actors}")
                else:
                    scenes = self._generate_scene_content_from_notebooklm_prompt(
                        video_detail,
                        prompt_label,
                        instruction=instr,
                        content_override=content_override,
                        dialogue_mode=dialogue_mode,
                        attachment=attachment,
                        prompt_params=prompt_params,
                        text_backend=text_backend,
                        from_transcript=project_manager.normalize_scene_source(scene_source) in (
                            project_manager.SCENE_SOURCE_AUDIO,
                            project_manager.SCENE_SOURCE_VIDEO,
                        ),
                        pdf_user_instruction=pdf_user_instruction,  # t272: Strata 一页一页时用（不含「共 n 页 n 场」那句）
                        pdf_first_page=int((scene_source_range or {}).get("start") or 1),
                    )
            except Exception as ex:
                err_msg = str(ex)
            if (
                scenes
                and str(text_backend or "").strip().lower() != "ffmpeg"
                and project_manager.normalize_scene_source(scene_source) in (
                    project_manager.SCENE_SOURCE_AUDIO,
                    project_manager.SCENE_SOURCE_VIDEO,
                )
            ):
                try:
                    from utility.media_transcript import apply_verbatim_speaking, read_timed_transcript_text

                    transcript_text = read_timed_transcript_text(scene_source_path, video_detail)
                    if not transcript_text:
                        print("SPEAKING: 找不到带时间的文字稿，讲话仍用模型写的")
                    else:
                        copied, missed = apply_verbatim_speaking(scenes, transcript_text)
                        if copied:
                            print(f"SPEAKING: 已按文字稿原句写回 {copied} 场的讲话")
                            if missed:
                                print(f"SPEAKING: 有 {missed} 句没有落在任何一场的起止时间里")
                            # t436u: 生成场景时不再按 115 字拆；建项目时由 utility/scene_prep 整理、拆分
                        else:
                            print("SPEAKING: 场景起止对不上文字稿的时间，讲话仍用模型写的")
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ 文字稿原句没有写回：{exc}")
            if scenes:
                try:  # t436u: 集号由手工选的「共 N 集」决定；每次生成都是全部集（t266: 没有「只重新生成第 k 集」了）
                    _ep = dict(prompt_params or {})
                    _n = _ep.get("episodes") or 1
                    if config_channel.fixed_story_steps(prompt_label, _ep):
                        _n = 1  # 故事对话固定 N 场 = 一个故事，不分集
                    for _n_note in config_channel.normalize_scene_episodes(scenes, _n):
                        print(f"⚠️ 分集：{_n_note}")
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ 分集没有处理：{exc}")
                try:  # t174u: 人物编号对齐（只重排 / 补位，不删内容），有问题只提醒
                    from utility.speaker_ids import align_story_speakers

                    scenes, _id_notes = align_story_speakers(scenes)
                    for _n in _id_notes:
                        print(f"⚠️ 人物编号：{_n}")
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ 人物编号检查没做：{exc}")
                try:  # t280: 编号对齐之后再把 actor 写成新写法（讲员 H …，人物不带 人物N：）
                    project_manager.migrate_scene_actors(scenes)
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ actor 新写法没改：{exc}")
                try:  # t490u: 生成场景时就把讲话第一个开口的人改成 <1>，人物名单跟着对调
                    from utility.speaker_order import normalize_scenes

                    normalize_scenes(scenes)
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ 人物对位没做：{exc}")
                # t440u: 每一场都要有 shot（没拆过 = "1-1"，已有的不改）
                from utility.scene_shot import ensure_scene_shots

                ensure_scene_shots(scenes)

            def apply():
                if on_idle:
                    on_idle()
                if err_msg:
                    show_auto_close_popup(parent, "生成失败", err_msg, kind="error")
                    return
                if not scenes:
                    messagebox.showwarning(
                        "提示",
                        "LLM 未返回有效 scene_content（须为 JSON array）。",
                        parent=parent,
                    )
                    return
                scene_json = json.dumps(scenes, ensure_ascii=False, indent=2)
                _old_sc = video_detail.get("scene_content")
                video_detail["scene_content"] = scenes
                src_kind = project_manager.normalize_scene_source(scene_source) if str(scene_source or "").strip() else ""
                if src_kind:
                    video_detail["scene_source"] = src_kind
                    src_path = str(scene_source_path or "").strip()
                    if src_kind != project_manager.SCENE_SOURCE_TEXT and src_path and os.path.isfile(src_path):
                        video_detail["scene_source_path"] = os.path.abspath(src_path)
                    else:
                        video_detail.pop("scene_source_path", None)
                    # t271: PDF 来源 → 记下这次场景生成用的页范围（scene_source_range）；其他来源 / 没有范围 → 去掉旧的
                    if (
                        src_kind == project_manager.SCENE_SOURCE_PDF
                        and isinstance(scene_source_range, dict)
                        and video_detail.get("scene_source_path")
                    ):
                        video_detail["scene_source_range"] = dict(scene_source_range)
                    else:
                        video_detail.pop("scene_source_range", None)
                new_title = project_manager.caption_from_scene_content_item(scenes[0])
                if new_title and _scene_caption_may_replace_title(video_detail, _old_sc):
                    _apply_project_video_title(video_detail, new_title)
                    ch_path = self.channel_path or ""
                    _normalize_channel_list_item_for_storage(video_detail, ch_path)
                set_scene_json(scene_json)
                if callable(on_title_updated):
                    try:
                        on_title_updated()
                    except Exception:
                        pass
                persist = persist_fn or (
                    lambda vd, parent=None: self._persist_video_detail_story(
                        vd, parent=parent
                    )
                )
                if not persist(video_detail, parent=parent):
                    return
                # t409u: PDF / 视频来源 → 后台自动给每场配图（ref_images）
                _start_scene_auto_ref_images(
                    self, parent, video_detail, scenes, src_kind, set_scene_json, get_scene_json, persist,
                    pdf_per_page=llm_api.LLMApi._attachment_kind((attachment or "").strip()) == "pdf",  # t275: 附 PDF = 一页一个场景
                )
                try:
                    _copy_text_to_clipboard(parent, scene_json)
                except Exception:
                    pass
                if callable(on_saved):
                    try:
                        on_saved()
                    except Exception:
                        pass
                show_auto_close_popup(
                    parent,
                    "已生成场景",
                    f"已用「{prompt_label}」生成 {len(scenes)} 个场景，并已保存到频道列表。\n"
                    f"场景来源：{project_manager.scene_source_label(video_detail.get('scene_source'))}。"
                    + (
                        f"\n项目成片名已更新为：{new_title}"
                        if new_title
                        and project_manager.list_json_row_has_project_profile(
                            video_detail
                        )
                        else ""
                    ),
                )

            self.root.after(0, apply)

        threading.Thread(target=work, daemon=True).start()
        return True

    def _split_current_scene_async(
        self,
        parent,
        video_detail: dict,
        scenes: list,
        index: int,
        *,
        text_backend: str,
        span: tuple | None,
        set_scene_json,
        on_busy=None,
        on_idle=None,
        persist_fn=None,
        on_saved=None,
        scene_source: str = "",
        scene_source_path: str = "",
    ) -> bool:
        """只把数组里的第 index 条（从 1 计）再拆细，换掉这一条，其它场不动。"""
        from gui.dl.prompts_notebooklm import SCENE_SPAN_DEFAULT, split_current_scene_prompt

        if not (1 <= index <= len(scenes)) or not isinstance(scenes[index - 1], dict):
            messagebox.showwarning("场景生成", "当前这一条不在数组里，没有拆。", parent=parent)
            return False
        original = scenes[index - 1]
        lo, hi = span if span else SCENE_SPAN_DEFAULT
        prompt = split_current_scene_prompt(original, lo, hi)
        if on_busy:
            on_busy()

        def work():
            err_msg = ""
            pieces = None
            try:
                if str(text_backend or "").strip().lower() == "ffmpeg":
                    from utility.media_transcript import read_timed_transcript_text
                    from utility.silence_scenes import split_one_scene_by_silence

                    transcript_text = read_timed_transcript_text(scene_source_path, video_detail)
                    pieces = split_one_scene_by_silence(original, scene_source_path, transcript_text, lo, hi)
                else:
                    pieces = self._generate_json_list(prompt, text_backend)
            except Exception as exc:  # noqa: BLE001
                err_msg = str(exc)

            def apply():
                if on_idle:
                    on_idle()
                if err_msg:
                    show_auto_close_popup(parent, "生成失败", err_msg, kind="error")
                    return
                if not pieces or len(pieces) < 2:
                    messagebox.showinfo(
                        "场景生成",
                        f"第 {index} 条没有拆成多场，原来的这一条还在。",
                        parent=parent,
                    )
                    return
                kept = []
                for piece in pieces:
                    if not isinstance(piece, dict):
                        continue
                    piece["episode"] = original.get("episode") or piece.get("episode") or ""
                    if not str(piece.get("actor") or "").strip():
                        piece["actor"] = original.get("actor") or ""
                    kept.append(piece)
                if len(kept) < 2:
                    messagebox.showinfo(
                        "场景生成",
                        f"第 {index} 条没有拆成多场，原来的这一条还在。",
                        parent=parent,
                    )
                    return
                for j, piece in enumerate(kept, 1):
                    piece["shot"] = f"{j}-{len(kept)}"
                src_kind = project_manager.normalize_scene_source(scene_source) if str(scene_source or "").strip() else ""
                if (
                    str(text_backend or "").strip().lower() != "ffmpeg"
                    and src_kind in (project_manager.SCENE_SOURCE_AUDIO, project_manager.SCENE_SOURCE_VIDEO)
                ):
                    try:
                        from utility.media_transcript import apply_verbatim_speaking, read_timed_transcript_text

                        transcript_text = read_timed_transcript_text(scene_source_path, video_detail)
                        if transcript_text:
                            copied, _missed = apply_verbatim_speaking(kept, transcript_text)
                            print(f"SPEAKING: 拆开的第 {index} 条，按文字稿写回 {copied} 场")
                    except Exception as exc:  # noqa: BLE001
                        print(f"⚠️ 文字稿原句没有写回：{exc}")
                try:
                    from utility.speaker_ids import align_story_speakers

                    kept, notes = align_story_speakers(kept)
                    for note in notes:
                        print(f"⚠️ 人物编号：{note}")
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ 人物编号检查没做：{exc}")
                try:
                    from utility.speaker_order import normalize_scenes

                    normalize_scenes(kept)
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ 人物对位没做：{exc}")
                merged = list(scenes[: index - 1]) + list(kept) + list(scenes[index:])
                video_detail["scene_content"] = merged
                set_scene_json(json.dumps(merged, ensure_ascii=False, indent=2))
                persist = persist_fn or (lambda vd, parent=None: self._persist_video_detail_story(vd, parent=parent))
                if not persist(video_detail, parent=parent):
                    return
                if callable(on_saved):
                    try:
                        on_saved()
                    except Exception:
                        pass
                show_auto_close_popup(
                    parent,
                    "已拆细这一场",
                    f"第 {index} 条拆成 {len(kept)} 场。现在一共 {len(merged)} 场。",
                )

            self.root.after(0, apply)

        threading.Thread(target=work, daemon=True).start()
        return True

    def _generate_json_list(self, prompt: str, text_backend: str) -> list | None:
        """场景文字：按所选后端要一份 JSON 数组。只发文字，不带音视频附件。"""
        backend = (text_backend or "").strip().lower()
        if backend in ("deepseek", "strata"):
            who = "DeepSeek" if backend == "deepseek" else "Strata"
            if backend == "deepseek" and not os.getenv("DEEPSEEK_API_KEY"):
                raise RuntimeError("没有找到 DeepSeek 密钥：请在 .env 里加一行 DEEPSEEK_API_KEY=你的密钥。")
            ds = llm_api.LLMApi(llm_api.DEEPSEEK if backend == "deepseek" else llm_api.STRATA)
            ds.manual_fallback = False
            if backend == "strata":
                ds.strata_client = ds.strata_client.with_options(timeout=llm_api.STRATA_SCENE_TIMEOUT_S)
            parsed = ds.generate_json(prompt, "", expect_list=True)
            if not parsed and ds.last_error:
                raise RuntimeError(f"{who} 调用失败：{ds.last_error}")
        else:
            parsed = self.llm_api_manual.generate_json(
                prompt, "", expect_list=True,
                extra=({"text_backend": backend} if backend in ("grok", "gemini") else None),
            )
        if isinstance(parsed, dict):
            one = _normalize_scene_dict_entry(parsed)
            return [one] if one else None
        if isinstance(parsed, list):
            out = []
            for item in parsed:
                one = _normalize_scene_dict_entry(item) if isinstance(item, dict) else None
                if one:
                    out.append(one)
            return out or None
        return None

    def _story_profile(self, video_detail: dict) -> dict:
        prof = video_detail.get(project_manager.PROJECT_PROFILE_KEY) if isinstance(video_detail, dict) else None
        return prof if isinstance(prof, dict) else {}

    def _story_summary_prompts(self, *args, **kwargs):
        from gui.dl.story_summary import StorySummaryImpl as _impl
        return _impl._story_summary_prompts(self, *args, **kwargs)

    def _auto_summarize_story(self, *args, **kwargs):
        from gui.dl.story_summary import StorySummaryImpl as _impl
        return _impl._auto_summarize_story(self, *args, **kwargs)

    def _summarize_scene_list(self, *args, **kwargs):
        from gui.dl.story_summary import StorySummaryImpl as _impl
        return _impl._summarize_scene_list(self, *args, **kwargs)


    def _show_story_summary_editor(self, *args, **kwargs):
        from gui.dl.story_summary import StorySummaryImpl as _impl
        return _impl._show_story_summary_editor(self, *args, **kwargs)


    def _persist_video_detail_story(self, *args, **kwargs):
        from gui.dl.story_summary import StorySummaryImpl as _impl
        return _impl._persist_video_detail_story(self, *args, **kwargs)



    def _show_analyzed_content_editor(self, *args, **kwargs):
        from gui.dl.content_editors import ContentEditorsImpl as _impl
        return _impl._show_analyzed_content_editor(self, *args, **kwargs)


    def _show_poem_editor(self, *args, **kwargs):
        from gui.dl.content_editors import ContentEditorsImpl as _impl
        return _impl._show_poem_editor(self, *args, **kwargs)


    def _copy_notebooklm_scene_instruction(self, *args, **kwargs):
        from gui.dl.content_editors import ContentEditorsImpl as _impl
        return _impl._copy_notebooklm_scene_instruction(self, *args, **kwargs)







    def _show_scene_content_editor(self, *args, **kwargs):
        from gui.dl.scene_editor import SceneEditorImpl as _impl
        return _impl._show_scene_content_editor(self, *args, **kwargs)


    def open_content_field_editor(self, *args, **kwargs):
        from gui.dl.content_editors import ContentEditorsImpl as _impl
        return _impl.open_content_field_editor(self, *args, **kwargs)




    def check_video_status(self,video_detail):
        """检查单个视频的下载、转录和摘要状态"""
        status_parts = []
        video_file = None
        audio_file = None
        
        # 使用可重用的方法生成文件名前缀（用于匹配，使用50字符）
        filename_prefix = self.downloader.generate_video_prefix( video_detail )
        
        # 检查是否已下载 - 只扫描 .mp4 文件
        for filename in os.listdir(f"{self.youtube_dir}/media"):
            # 只检查 .mp4 文件
            if not filename_prefix in filename:
                continue
            if filename.lower().endswith('.mp4'):
                video_file = os.path.join(f"{self.youtube_dir}/media", filename)
                video_detail['video_path'] = video_file
            elif filename.lower().endswith('.mp3'):
                audio_file = os.path.join(f"{self.youtube_dir}/media", filename)
                video_detail['audio_path'] = audio_file
            elif filename.lower().endswith('.wav'):
                audio_file = os.path.join(f"{self.youtube_dir}/media", filename)
                a = self.downloader.ffmpeg_audio_processor.to_mp3(audio_file)
                safe_remove(audio_file)
                audio_file = f"{self.youtube_dir}/media/{filename_prefix}.mp3"
                safe_copy_overwrite(a, audio_file)
                video_detail['audio_path'] = audio_file
        
        if video_file and not audio_file:
            a = self.downloader.ffmpeg_audio_processor.extract_audio_from_video(video_file, "mp3")
            audio_file = f"{self.youtube_dir}/media/{filename_prefix}.mp3"
            safe_copy_overwrite(a, audio_file)
            video_detail['audio_path'] = audio_file

        if video_file or audio_file:
            status_parts.append("✅ 已下载")
        else:
            status_parts.append("⬜ 未下载")
        
        # 检查是否已转录 - 检查 .srt 文件（转录生成的字幕文件）
        has_transcript = bool((video_detail.get("transcribed_file") or "").strip())
        if not has_transcript:
            for filename in os.listdir(f"{self.youtube_dir}/media"):
                if filename_prefix in filename and (
                    filename.endswith(".srt")
                    or filename.endswith(".json")
                    or filename.endswith(".txt")
                ):
                    video_detail['transcribed_file'] = os.path.join(f"{self.youtube_dir}/media", filename)
                    has_transcript = True
                    break
        if has_transcript:
            status_parts.append("✅ 已转录")
        else:
            status_parts.append("⬜ 未转录")
        
        
        return " ".join(status_parts), video_file, audio_file


    def get_video_detail(self, row_key):
        """按树 tag（``id`` 或 ``url``）或 ``project_profile.pid`` 查找列表行。"""
        key = (row_key or "").strip()
        if not key:
            return None
        for video in self.downloader.channel_videos:
            if (video.get("url") or "").strip() == key or (video.get("id") or "").strip() == key:
                return video
        for video in self.downloader.channel_videos:
            if _video_detail_project_pid(video) == key:
                return video
        return None


    def match_media_file(self, video_detail, field, postfixs):
        prefix = self.downloader.generate_video_prefix(video_detail)
        for file in os.listdir(f"{self.youtube_dir}/media"):
            if not prefix in file:
                continue
            for postfix in postfixs:
                if file.endswith(postfix):
                    file = os.path.join(f"{self.youtube_dir}/media", file)
                    video_detail[field] = file
                    return video_detail
        return None


    def update_text_content(self, video_detail, transcribed_file=None):
        """确保 ``transcribed_file`` 已绑定；``content`` 仅在迁移到文件后移除。"""
        if not video_detail:
            return None
        if transcribed_file:
            video_detail["transcribed_file"] = transcribed_file
        config.migrate_content_to_transcribed_file(
            video_detail,
            media_dir=_infer_channel_list_item_media_dir(
                video_detail, getattr(self, "channel_path", "") or ""
            ),
        )
        return video_detail

    def _format_analyze_prompt(self, video_detail=None, analyze_key: str = "") -> str:
        """``analyze_key``：频道分析方式（config.get_channel_analyze_options 的 key）；空 = 第一项（原来的分析提示）。"""
        raw = config.get_channel_analyze_prompt(
            self._channel_config_key(),
            language=self.language,
            key=analyze_key or "",
        )

        url = ""
        if isinstance(video_detail, dict):
            url = (video_detail.get("url") or "").strip()
        lang_label = config.llm_language_label(self.language)
        try:
            return raw.format(url=url, language=lang_label)
        except KeyError:
            return raw

    def generate_analyzed_content_for_video(
        self,
        video_detail,
        *,
        force_rewrite: bool = False,
        analyze_key: str = "",
        source_text: str | None = None,
        append: bool = False,
    ) -> bool:
        """用 LLM 从转录/字幕文本生成 ``analyzed_content``（纯文本，当前频道语言）。

        ``analyze_key``：用哪一种分析方式（空 = 第一项）。``source_text``：只用这段文字作原始材料
        （STORY 窗材料列表的「分析」：PDF 文字或文字稿）。``append``：追加到原分析报告末尾，而不是替换。
        """
        if not isinstance(video_detail, dict):
            return False
        if not force_rewrite and video_detail.get("analyzed_content"):
            return True
        if source_text is not None:
            text_content = (source_text or "").strip()
            url = ""
            if not text_content:
                return False
        else:
            text_content = self._analyze_content_source_text(video_detail)
            url = (video_detail.get("url") or "").strip()
        if not text_content and not url:
            return False
        if text_content and len(text_content) < 100 and not url and source_text is None:
            return False
        prompt = self._format_analyze_prompt(video_detail, analyze_key=analyze_key)
        lang_label = config.llm_language_label(self.language)
        user_prompt = text_content if text_content else (f"YouTube URL: {url}" if url else " ")
        rewritten = self.llm_api_manual.generate_text(
            prompt.format(url=url, language=lang_label),
            user_prompt,
        )
        rewritten = (rewritten or "").strip()
        if not rewritten:
            return False
        old = _pnb.analyzed_content_text(
            video_detail.get("analyzed_content"),
            video_detail.get("language") or getattr(self, "language", "") or "",
        ).rstrip() if append else ""
        video_detail["analyzed_content"] = (old + "\n\n" + rewritten) if old else rewritten
        return True

    def _generate_analyzed_content_summary_text(
        self,
        video_detail: dict,
        *,
        parent=None,
        source_text: str | None = None,
    ) -> str | None:
        """LLM 内容概括 → ``analyzed_content`` 纯文本（与摘要窗原「内容概括」相同逻辑）。"""
        text_content = self._analyze_content_source_text(
            video_detail, override=source_text
        )
        url = (video_detail.get("url") or "").strip()
        if not text_content and not url:
            messagebox.showwarning(
                "内容概括",
                "无转录原文且无 YouTube 链接，也无法从编辑区取得内容。",
                parent=parent,
            )
            return None
        prompt = self._format_analyze_prompt(video_detail)
        lang_label = config.llm_language_label(self.language)
        user_prompt = text_content if text_content else f"YouTube URL: {url}"
        rewritten = self.llm_api_manual.generate_text(
            prompt.format(language=lang_label, url=url),
            user_prompt,
        )
        rewritten = (rewritten or "").strip()
        if not rewritten:
            messagebox.showwarning(
                "内容概括",
                "LLM 未返回内容。",
                parent=parent,
            )
            return None
        return rewritten


    def show_analyzed_content_popup(self, *args, **kwargs):
        from gui.dl.content_editors import ContentEditorsImpl as _impl
        return _impl.show_analyzed_content_popup(self, *args, **kwargs)


    def _bind_yt_text_download_channel_list(self) -> None:
        """按 ``YT_text_download.json`` 绑定当前欢迎屏频道的 list JSON（不再弹窗选频道文件）。"""
        ch_id = config.get_channel_id(self.channel)
        list_path = config.yt_text_download_list_json_path(ch_id)
        os.makedirs(os.path.dirname(list_path), exist_ok=True)
        self.downloader.channel_list_json = list_path
        self.downloader.channel_videos = []
        self.downloader.latest_date = datetime.now()
        if os.path.isfile(list_path):
            try:
                with open(list_path, "r", encoding="utf-8") as f:
                    self.downloader.channel_videos = json.load(f)
                if not isinstance(self.downloader.channel_videos, list):
                    self.downloader.channel_videos = []
                else:
                    _normalize_channel_videos_for_storage(
                        self.downloader.channel_videos, self.channel_path or ""
                    )
                    dates = [
                        datetime.strptime(v["upload_date"], "%Y%m%d")
                        for v in self.downloader.channel_videos
                        if isinstance(v, dict) and v.get("upload_date")
                    ]
                    if dates:
                        self.downloader.latest_date = max(dates)
            except Exception as e:
                print(f"❌ 读取视频列表失败: {e}")
                self.downloader.channel_videos = []
        print(f"✅ YT 文字下载列表: {list_path}")


    def prepare_category_for_content(self, video_detail, topic_choices):
        valid_content = video_detail.get("analyzed_content")
        if not valid_content:
            valid_content = config.read_transcript_text_from_video_detail(video_detail)

        # LLM API 调用在信号量保护下（已在上层 with 语句中）
        result = self.llm_api_manual.generate_json(
            config_prompt.GET_TOPIC_TYPES_COUNSELING_STORY_SYSTEM_PROMPT.format(language='Chinese', topic_choices=topic_choices), 
            valid_content,
            expect_list=False
        )
        if result:
            if result.get('topic_subtype', '') and result.get('topic_subtype', '').strip():
                video_detail['topic_subtype'] = result.get('topic_subtype', '')
                video_detail.pop('topic_type', None)
            if result.get('topic_category', '') and result.get('topic_category', '').strip():
                video_detail['topic_category'] = result.get('topic_category', '')
            # 保存到文件（在锁内，确保数据一致性）
            try:
                _write_channel_list_json_file(
                    self.downloader.channel_list_json, self.downloader.channel_videos
                )
                dn = _youtube_row_display_title(video_detail)
                print(f"✅ 摘要生成完成并已保存: {dn[:50] or 'Unknown'}")
            except Exception as e:
                print(f"❌ 保存 channel_list_json 失败: {e}")


    def _show_channel_videos_dialog(self, *args, **kwargs):
        from gui.dl.channel_videos_dialog import ChannelVideosDialogImpl as _impl
        return _impl._show_channel_videos_dialog(self, *args, **kwargs)



    def transcribe_media(self, transcribe):
        """选择本地 MP4/MP3：预览播放 → 转写，同目录保存 TXT 并复制到剪贴板。"""
        _ = transcribe
        from gui.transcribe_media_dialog import open_transcribe_media_dialog

        path = filedialog.askopenfilename(
            parent=self.root,
            title="选择 MP4 或 MP3",
            filetypes=[
                ("音视频", "*.mp4 *.mp3"),
                ("MP4", "*.mp4"),
                ("MP3", "*.mp3"),
                ("所有文件", "*.*"),
            ],
        )
        if not path:
            return
        path = os.path.abspath(path)
        ext = os.path.splitext(path)[1].lower()
        if ext not in (".mp4", ".mp3"):
            messagebox.showwarning("提示", "请选择 .mp4 或 .mp3 文件", parent=self.root)
            return
        open_transcribe_media_dialog(self.root, self, path)

    def download_youtube(self, transcribe, analyze):
        """下载YouTube视频并转录"""
        # 弹出对话框让用户输入URL
        dialog = tk.Toplevel(self.root)
        dialog.title("YouTube下载")
        dialog.minsize(480, 160)
        dialog.transient(self.root)
        dialog.grab_set()
        w, h = 600, 200
        dialog.update_idletasks()
        sw = dialog.winfo_screenwidth()
        sh = dialog.winfo_screenheight()
        dialog.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        
        # YouTube URL输入
        url_frame = ttk.Frame(dialog)
        url_frame.pack(fill=tk.X, padx=20, pady=10)
        ttk.Label(url_frame, text="YouTube链接:").pack(side=tk.LEFT)
        url_var = tk.StringVar()
        url_entry = ttk.Entry(url_frame, textvariable=url_var, width=50)
        url_entry.pack(side=tk.LEFT, padx=5, fill=tk.X, expand=True)
        
        result_var = tk.StringVar(value="cancel")
        
        def on_confirm():
            url = url_var.get().strip()
            if not url:
                show_auto_close_popup(dialog, "错误", "请输入YouTube链接", kind="error")
                return
            result_var.set("confirm")
            dialog.destroy()
        
        def on_cancel():
            result_var.set("cancel")
            dialog.destroy()
        
        # 按钮
        button_frame = ttk.Frame(dialog)
        button_frame.pack(fill=tk.X, padx=20, pady=20)
        ttk.Button(button_frame, text="确认", command=on_confirm).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="取消", command=on_cancel).pack(side=tk.LEFT, padx=5)
        
        # 等待对话框关闭
        self.root.wait_window(dialog)
        if result_var.get() == "cancel":
            return
        
        # 在对话框关闭后，通过 StringVar 获取值（它们仍然存在）
        video_url = url_var.get().strip()
        video_url = _normalize_youtube_watch_url(video_url)
        
        print(f"📥 开始下载YouTube视频并转录...")
        print(f"URL: {video_url}")

        self.downloader._check_and_update_cookies()
        try:
            video_data = self.downloader.get_video_detail(video_url, channel_name='')
        except Exception as e:
            err = str(e)
            print(f"❌ {err}")
            self.root.after(
                0,
                lambda m=err: show_auto_close_popup(self.root, "YouTube 下载失败", m, kind="error"),
            )
            return
        if not video_data:
            self.root.after(0, lambda: show_auto_close_popup(self.root, "错误", "获取视频详情失败", kind="error"))
            return

        if not transcribe:
            path = self.downloader.download_video_highest_resolution(video_data)
            if path and os.path.isfile(path):
                h = _ffprobe_video_height(path)
                msg = f"已保存:\n{path}"
                if h:
                    msg = f"已保存 ({h}p):\n{path}"
                self.root.after(
                    0,
                    lambda m=msg: show_auto_close_popup(self.root, "下载完成", m),
                )
            else:
                self.root.after(
                    0,
                    lambda: show_auto_close_popup(
                        self.root,
                        "下载失败",
                        "未能下载最高画质视频。\n\n"
                        "请确认：\n"
                        "1) 已安装 ffmpeg 并在 PATH 中\n"
                        "2) program/<频道>/Download 下有有效的 YouTube cookies\n"
                        "3) yt-dlp 为最新版: pip install -U yt-dlp",
                        kind="error",
                    ),
                )
            return

        self._bind_yt_text_download_channel_list()

        is_new_video = self.downloader.is_video_new(video_data)
        if not is_new_video:
            print(f"✅ 视频已存在，跳过下载...")
            return

        # 1. 优先尝试下载 caption（不 fetch 基本信息、不弹窗），按 zh/zh-Hans/.../en 硬试
        transcribed_file = self.downloader.try_download_caption_with_priority(video_data)
        if transcribed_file:
            print(f"✅ 已从字幕获取文本")

        # 2. 若无 caption，按 config 决定是否下载音频并用 Whisper 转录
        if not transcribed_file and config.TRANSCRIBE_FALLBACK_TO_AUDIO:
            file_path = self.downloader.download_audio_only(video_data)
            if file_path and os.path.exists(file_path):
                file_size = os.path.getsize(file_path) / (1024 * 1024)
                video_data["audio_path"] = file_path
                video_data["file_size_mb"] = file_size
                video_data["audio_download_status"] = "success"
            else:
                self.root.after(0, lambda: show_auto_close_popup(self.root, "错误", "视频下载失败", kind="error"))
                return
            transcribed_file = self.downloader.download_captions(
                video_data, self.language, allow_audio_fallback=True
            )
        if not transcribed_file:
            print(f"❌ YouTube视频转录失败")
            self.root.after(0, lambda: show_auto_close_popup(self.root, "错误", "YouTube视频转录失败：未生成字幕文件", kind="error"))
            return

        video_data['transcribed_file'] = transcribed_file
        print(f"✅ YouTube视频转录完成！")
        self.downloader.channel_videos.append(video_data)
        this_video_date = datetime.strptime(video_data["upload_date"], "%Y%m%d")
        if this_video_date > self.downloader.latest_date:
            self.downloader.latest_date = this_video_date
        self.update_text_content(video_data)
        analyzed_ok = False
        if analyze:
            analyzed_ok = self.generate_analyzed_content_for_video(
                video_data, force_rewrite=True
            )
            if analyzed_ok:
                print("✅ analyzed_content 已生成")
            else:
                print("⚠️ analyzed_content 未生成（文本不足或 LLM 失败）")
        _normalize_channel_videos_for_storage(self.downloader.channel_videos, self.channel_path or "")

        _write_channel_list_json_file(
            self.downloader.channel_list_json, self.downloader.channel_videos
        )
        print(f"✅ 已保存更新后的视频列表到: {self.downloader.channel_list_json}")

        def _finish_download_ui():
            if analyze:
                if analyzed_ok:
                    self.show_analyzed_content_popup(video_data, parent=self.root)
                else:
                    messagebox.showwarning(
                        "分析未完成",
                        "转录已完成，但 analyzed_content 未生成（文本不足或 LLM 失败）。",
                        parent=self.root,
                    )
            else:
                show_auto_close_popup(
                    self.root,
                    "转录完成",
                    "YouTube 视频转录完成！",
                )

        try:
            self.root.update_idletasks()
            _finish_download_ui()
            self.root.update()
        except Exception:
            self.root.after(0, _finish_download_ui)


def _scene_caption_may_replace_title(video_detail: dict, old_scene_content) -> bool:
    """t210u: 场景生成后能不能用新首场 caption 当成片名：只有成片名是空的 / 占位，或者本来就是旧首场 caption
    （上次自动填的）才换；用户选定 / 改过的名称（项目名称建议、手改）不覆盖。"""
    prof = video_detail.get(project_manager.PROJECT_PROFILE_KEY) if isinstance(video_detail, dict) else None
    vt = (prof.get("video_title") or "").strip() if isinstance(prof, dict) else ""
    if not vt or vt in {"新项目", "未命名", "default_title", "默认标题", "默认视频标题"}:
        return True
    old_cap = ""
    if isinstance(old_scene_content, list) and old_scene_content and isinstance(old_scene_content[0], dict):
        old_cap = (project_manager.caption_from_scene_content_item(old_scene_content[0]) or "").strip()
    return bool(old_cap) and vt == old_cap
