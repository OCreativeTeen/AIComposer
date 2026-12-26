"""
选择对话框模块

提供通用的选择对话框功能
"""

import os
import subprocess
import tempfile
import threading
import tkinter as tk
import tkinter.ttk as ttk
import tkinter.scrolledtext as scrolledtext
import tkinter.messagebox as messagebox
from typing import Callable, Optional, Tuple, Union

try:
    import pygame

    PYGAME_AVAILABLE = True
except ImportError:
    pygame = None
    PYGAME_AVAILABLE = False

from utility.ffmpeg_audio_processor import ffmpeg_path, ffprobe_path


def _askchoice_normalize_pairs(choices):
    """将 choices 规范为 [(return_value, button_label), ...]。
    支持 str（返回值与按钮文案相同）或 (value, label) 二元组。
    """
    pairs = []
    for c in choices:
        if isinstance(c, (tuple, list)) and len(c) >= 2:
            pairs.append((c[0], str(c[1])))
        else:
            s = str(c)
            pairs.append((s, s))
    return pairs


def askchoice(title, choices, parent=None, *, on_delete=None, click_opens=True, hint=""):
    """每个选项一个按钮，点击即选并关闭；点「取消」返回 None。

    choices:
      - list[str]：按钮文案与返回值均为该字符串
      - list[tuple]：每项 (return_value, button_label)，按钮显示 label，返回时 value 为 return_value

    ``click_opens`` 为假时，单击只选中这一项，双击或回车才打开。
    ``on_delete(value, label, dialog)`` 在选中项上按 Delete 时调用；返回新的 choices 就刷新列表，返回 None 则不动。

    返回:
      - None：用户取消
      - (label, value)：label 为按钮上显示的文案；value 为对应返回值（纯 str 选项时二者相同）
    """
    if not choices:
        return None

    if parent is None:
        try:
            parent = tk._default_root
        except Exception:
            parent = None

    pairs = _askchoice_normalize_pairs(choices)
    max_label_len = max(len(lbl) for _, lbl in pairs)

    dialog = tk.Toplevel(parent)
    dialog.title(title[:80] + ("…" if len(title) > 80 else ""))

    button_height = 36
    title_height = 72
    cancel_height = 52
    padding = 24
    hint_height = 28 if hint else 0

    dialog.update_idletasks()
    if parent:
        screen_width = parent.winfo_screenwidth()
        screen_height = parent.winfo_screenheight()
    else:
        screen_width = dialog.winfo_screenwidth()
        screen_height = dialog.winfo_screenheight()

    max_height = int(screen_height * 0.85)
    # 长英文标签时加宽窗口；按钮 width 为字符数
    dialog_width = min(920, max(360, 48 + int(min(max_label_len, 100) * 7.0)))

    dialog.resizable(False, False)

    if parent:
        dialog.transient(parent)
    dialog.grab_set()

    result = None
    focused = {"value": None, "label": None}
    choice_buttons = []

    def place_dialog(num_choices):
        calculated_height = (
            title_height + hint_height + (num_choices * button_height) + cancel_height + padding
        )
        dialog_height = max(220, min(calculated_height, max_height))
        x = (screen_width // 2) - (dialog_width // 2)
        y = (screen_height // 2) - (dialog_height // 2)
        dialog.geometry(f"{dialog_width}x{dialog_height}+{x}+{y}")

    def on_choice(val, lbl: str):
        nonlocal result
        result = (lbl, val)
        dialog.destroy()

    def remember(val, lbl, button):
        focused["value"] = val
        focused["label"] = lbl
        try:
            button.focus_set()
        except tk.TclError:
            pass

    main = ttk.Frame(dialog, padding=10)
    main.pack(fill=tk.BOTH, expand=True)

    label = ttk.Label(
        main,
        text=title,
        font=("Arial", 12, "bold"),
        wraplength=dialog_width - 40,
        justify=tk.CENTER,
    )
    label.pack(pady=(8, 12))
    if hint:
        ttk.Label(main, text=hint, justify=tk.CENTER).pack(pady=(0, 8))

    choices_frame = ttk.Frame(main)
    choices_frame.pack(fill=tk.X)
    btn_char_w = min(100, max(25, min(max_label_len + 2, 95)))

    def build_choices(next_pairs, focus_value=None):
        for child in choices_frame.winfo_children():
            child.destroy()
        choice_buttons.clear()
        focused["value"] = None
        focused["label"] = None
        target = None
        for val, lbl in next_pairs:
            button = ttk.Button(choices_frame, text=lbl, width=btn_char_w)
            if click_opens:
                button.configure(command=lambda v=val, lb=lbl: on_choice(v, lb))
            else:
                button.configure(command=lambda v=val, lb=lbl, b=button: remember(v, lb, b))
                button.bind(
                    "<Double-Button-1>",
                    lambda _e, v=val, lb=lbl: on_choice(v, lb),
                )
            button.bind("<FocusIn>", lambda _e, v=val, lb=lbl: focused.update(value=v, label=lb))
            if on_delete is not None:
                button.bind("<Delete>", delete_focused)
            button.pack(pady=4, fill=tk.X)
            choice_buttons.append(button)
            if focus_value is not None and val == focus_value:
                target = (val, lbl, button)
        place_dialog(len(next_pairs))
        if target is None and choice_buttons:
            first_val, first_lbl = next_pairs[0]
            target = (first_val, first_lbl, choice_buttons[0])
        if target is not None:
            remember(*target)

    def choice_has_focus():
        try:
            widget = dialog.focus_get()
        except tk.TclError:
            return False
        return widget in choice_buttons

    def open_focused(_event=None):
        if not choice_has_focus() or focused["value"] is None:
            return
        on_choice(focused["value"], focused["label"])
        return "break"

    def delete_focused(_event=None):
        if on_delete is None or not choice_has_focus() or focused["value"] is None:
            return "break"
        kept = focused["value"]
        refreshed = on_delete(focused["value"], focused["label"], dialog)
        if refreshed is not None:
            # 当前项还在就留在它上面；已经删掉就落到第一项。
            build_choices(_askchoice_normalize_pairs(refreshed), focus_value=kept)
        return "break"

    def move_focus(step):
        if not choice_buttons:
            return "break"
        current = 0
        for index, button in enumerate(choice_buttons):
            if str(button) == str(dialog.focus_get()):
                current = index
                break
        nxt = max(0, min(len(choice_buttons) - 1, current + step))
        choice_buttons[nxt].focus_set()
        return "break"

    build_choices(pairs)
    ttk.Button(main, text="取消", width=min(btn_char_w, 28), command=dialog.destroy).pack(pady=(14, 6))

    if not click_opens:
        dialog.bind("<Return>", open_focused)
        dialog.bind("<Up>", lambda _e: move_focus(-1))
        dialog.bind("<Down>", lambda _e: move_focus(1))
    if on_delete is not None:
        dialog.bind("<Delete>", delete_focused)

    dialog.wait_window()
    return result


def pack_text_buttons(parent, rows, cancel=None, width=48):
    """自上而下排列 ttk 按钮；用于「一点即执行」的自定义对话框（如讲话拷贝）。

    rows: [(label, command), ...]
    cancel: None 或 (label, command)，置于最下方并加大上边距。
    返回所有按钮控件列表（含取消），便于统一 disable 等。
    """
    buttons = []
    for label, cmd in rows:
        b = ttk.Button(parent, text=label, width=width, command=cmd)
        b.pack(fill=tk.X, pady=2)
        buttons.append(b)
    if cancel is not None:
        cl, cc = cancel
        b = ttk.Button(parent, text=cl, width=width, command=cc)
        b.pack(fill=tk.X, pady=(8, 0))
        buttons.append(b)
    return buttons


def ask_speaking_concise_review_dialog(
    parent,
    original_content: str,
    remix_fn: Callable[[str], str],
    *,
    title: str = "审阅文案",
    initial_edit: Optional[str] = None,
    extra_label: Optional[str] = None,
    extra_initial: str = "",
    speaking_initial: Optional[str] = None,
    remix_label: str = "Remix",
    extra_remix_actions=(),
    include_remix_history: bool = False,
    remix_all_fn: Optional[Callable] = None,
):
    """弹窗：只读「原文」+ 可编辑定稿区；「Remix」对原文调用 ``remix_fn``；「确定」返回定稿。

    ``initial_edit`` 非空时定稿区初始值与之相同（原文仍为 ``original_content``，如字幕审阅用 speaking 作原文）。
    """
    result: list[Optional[str]] = [None]

    dlg = tk.Toplevel(parent)
    dlg.title(title)
    dlg.transient(parent)
    dlg.grab_set()
    dlg.resizable(True, True)

    main = ttk.Frame(dlg, padding=10)
    main.pack(fill=tk.BOTH, expand=True)

    ttk.Label(
        main,
        text="原文（只读参考）",
        font=("Arial", 10, "bold"),
    ).pack(anchor=tk.W)
    orig_w = scrolledtext.ScrolledText(
        main,
        wrap=tk.WORD,
        height=7,
        width=72,
        font=("Arial", 10),
        state=tk.DISABLED,
        background="#f5f5f5",
    )
    orig_w.pack(fill=tk.BOTH, expand=False, pady=(2, 8))
    orig_w.config(state=tk.NORMAL)
    orig_w.insert("1.0", original_content or "")
    orig_w.config(state=tk.DISABLED)

    ttk.Label(
        main,
        text="定稿（可手工修改）",
        font=("Arial", 10, "bold"),
    ).pack(anchor=tk.W)
    edit_w = scrolledtext.ScrolledText(
        main,
        wrap=tk.WORD,
        height=10,
        width=72,
        font=("Arial", 10),
    )
    edit_w.pack(fill=tk.BOTH, expand=True, pady=(2, 8))
    edit_seed = initial_edit if initial_edit is not None else (original_content or "")
    edit_w.insert("1.0", edit_seed)

    # t161u: 第二个可编辑区（视觉 Remix 时 = 人物），remix_fn 返回 (定稿, 人物)；确定时一起返回
    extra_w = None
    if extra_label:
        ttk.Label(main, text=extra_label, font=("Arial", 10, "bold")).pack(anchor=tk.W)
        extra_w = scrolledtext.ScrolledText(main, wrap=tk.WORD, height=4, width=72, font=("Arial", 10))
        extra_w.pack(fill=tk.BOTH, expand=False, pady=(2, 8))
        extra_w.insert("1.0", extra_initial or "")

    speaking_w = None
    if speaking_initial is not None:
        ttk.Label(main, text="讲话（可编辑；静默场景留空）", font=("Arial", 10, "bold")).pack(anchor=tk.W)
        speaking_w = scrolledtext.ScrolledText(main, wrap=tk.WORD, height=4, width=72, font=("Arial", 10))
        speaking_w.pack(fill=tk.BOTH, expand=False, pady=(2, 8))
        speaking_w.insert("1.0", speaking_initial)

    btn_bar = ttk.Frame(main)
    btn_bar.pack(fill=tk.X, pady=(4, 0))

    remix_history = []

    def reset_from_original() -> None:
        if remix_state["busy"]:
            return
        remix_history.clear()
        edit_w.delete("1.0", tk.END)
        edit_w.insert("1.0", edit_seed)
        if extra_w is not None:
            extra_w.delete("1.0", tk.END)
            extra_w.insert("1.0", extra_initial or "")
        if speaking_w is not None:
            speaking_w.delete("1.0", tk.END)
            speaking_w.insert("1.0", speaking_initial)

    remix_state = {"busy": False}

    def do_remix(action, button, label) -> None:
        # t161u: Remix 在后台线程跑（工人线程不碰 Tk），按钮显示忙；结果用 after 轮询拿回来
        import queue

        if remix_state["busy"]:
            return
        raw = edit_w.get("1.0", tk.END).strip() if speaking_w is not None else original_content
        fields = (raw, extra_w.get("1.0", tk.END).strip(), speaking_w.get("1.0", tk.END).strip()) if speaking_w is not None else (raw,)
        q: "queue.Queue" = queue.Queue()
        remix_state["busy"] = True
        for rem, _ in remix_buttons:
            rem.config(state=tk.DISABLED)
        button.config(text=f"{label} 中…")

        def work() -> None:
            try:
                q.put(("ok", action(*fields)))
            except Exception as e:  # noqa: BLE001
                q.put(("err", e))

        def poll() -> None:
            try:
                kind, val = q.get_nowait()
            except queue.Empty:
                try:
                    dlg.after(150, poll)
                except tk.TclError:
                    pass
                return
            remix_state["busy"] = False
            try:
                if not dlg.winfo_exists():
                    return
                for rem, _ in remix_buttons:
                    rem.config(state=tk.NORMAL)
                button.config(text=label)
            except tk.TclError:
                return
            if kind == "err":
                messagebox.showerror("Remix 失败", f"{val}\n定稿保持不变。", parent=dlg)
                return
            remix_history.append(label)
            extra = speaking = None
            if isinstance(val, tuple):
                val, extra, speaking = (val + (None, None))[:3]
            edit_w.delete("1.0", tk.END)
            edit_w.insert("1.0", (val or "").strip())
            if extra_w is not None and extra is not None:
                extra_w.delete("1.0", tk.END)
                extra_w.insert("1.0", str(extra).strip())
            if speaking_w is not None and speaking is not None:
                speaking_w.delete("1.0", tk.END)
                speaking_w.insert("1.0", str(speaking).strip())

        threading.Thread(target=work, daemon=True).start()
        dlg.after(150, poll)

    def on_ok() -> None:
        if remix_state["busy"]:
            return
        text = edit_w.get("1.0", tk.END).strip()
        if not text:
            messagebox.showwarning("审阅", "定稿正文不能为空。", parent=dlg)
            return
        if speaking_w is not None:
            fields = (text, extra_w.get("1.0", tk.END).strip(), speaking_w.get("1.0", tk.END).strip())
            result[0] = (*fields, tuple(remix_history)) if include_remix_history else fields
        else:
            result[0] = (text, extra_w.get("1.0", tk.END).strip()) if extra_w is not None else text
        dlg.destroy()

    def on_cancel() -> None:
        dlg.destroy()

    ttk.Button(btn_bar, text="还原原文", command=reset_from_original).pack(side=tk.LEFT, padx=(0, 6))
    remix_buttons = []
    remix_pairs = []
    if remix_fn is not None:
        remix_pairs.append((remix_label, remix_fn))
    remix_pairs.extend(extra_remix_actions or ())
    for label, action in remix_pairs:
        button = ttk.Button(btn_bar, text=label)
        button.configure(command=lambda fn=action, btn=button, text=label: do_remix(fn, btn, text))
        button.pack(side=tk.LEFT, padx=(0, 6))
        remix_buttons.append((button, label))
    if remix_all_fn is not None:  # t207u: 从这一场到本集最后一场；开始后关掉本窗（不写回本窗定稿）
        def do_remix_all() -> None:
            if remix_state["busy"]:
                return
            if remix_all_fn(dlg):
                dlg.destroy()

        ttk.Button(btn_bar, text=f"{remix_label} (全集)", command=do_remix_all).pack(side=tk.LEFT, padx=(0, 6))

    btn_row2 = ttk.Frame(main)
    btn_row2.pack(fill=tk.X, pady=(10, 0))
    ttk.Button(btn_row2, text="取消", command=on_cancel).pack(side=tk.RIGHT, padx=(6, 0))
    ttk.Button(btn_row2, text="确定", command=on_ok).pack(side=tk.RIGHT)

    dlg.protocol("WM_DELETE_WINDOW", on_cancel)
    dlg.update_idletasks()
    w_m, h_m = 720, min(760 if extra_w is not None else 640, dlg.winfo_reqheight() + 20)
    sw = dlg.winfo_screenwidth()
    sh = dlg.winfo_screenheight()
    dlg.geometry(f"{w_m}x{h_m}+{(sw - w_m) // 2}+{(sh - h_m) // 2}")
    dlg.wait_window()
    return result[0]


def post_nested_clipboard_menu(
    root,
    choices_dict,
    speaker_field,
    speaker,
    content,
    event,
    max_label_len=72,
    *,
    menu_x=None,
    menu_y=None,
):
    if not choices_dict:
        return "break"

    def _menu_label(s: str) -> str:
        t = (s or "").strip()
        if len(t) <= max_label_len:
            return t
        return t[: max_label_len - 1] + "…"

    def _copy(text: str) -> None:
        try:
            root.clipboard_clear()
            if content:
                if "$$$" in text:
                    text = text.replace("$$$", content)
            if speaker:
                text = text.replace("###", speaker)
            else:
                text = text.replace("###", "")

            text = speaker_field + text    
            root.clipboard_append(text)
            root.update_idletasks()
        except tk.TclError:
            pass

    m = tk.Menu(root, tearoff=0)
    for cn_key, items in choices_dict.items():
        sub = tk.Menu(m, tearoff=0)
        for text in items:
            sub.add_command(
                label=_menu_label(text),
                command=lambda t=text: _copy(t),
            )
        m.add_cascade(label=cn_key, menu=sub)

    if menu_x is None or menu_y is None:
        if event is not None:
            try:
                menu_x = int(event.x_root)
                menu_y = int(event.y_root)
            except (AttributeError, tk.TclError, TypeError, ValueError):
                menu_x = menu_y = None
    if menu_x is None or menu_y is None:
        root.update_idletasks()
        menu_x = root.winfo_rootx() + 40
        menu_y = root.winfo_rooty() + 40

    def _show_menu() -> None:
        try:
            root.update_idletasks()
            m.tk_popup(menu_x, menu_y)
        except tk.TclError:
            try:
                m.post(menu_x, menu_y)
            except tk.TclError:
                pass
        finally:
            try:
                m.grab_release()
            except tk.TclError:
                pass

    # 审阅对话框关闭后 grab 可能尚未完全释放；延后到 idle 再弹出菜单
    root.after_idle(_show_menu)
    return "break"


def _get_media_duration_sec(file_path):
    """返回视频时长（秒），无法读取或非视频则返回 None。"""
    try:
        import cv2
        lower = file_path.lower()
        if not lower.endswith((".mp4", ".avi", ".mov", ".webm", ".mkv")):
            return None
        cap = cv2.VideoCapture(file_path)
        if not cap.isOpened():
            return None
        fps = cap.get(cv2.CAP_PROP_FPS) or 0
        n = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
        cap.release()
        if fps and fps > 0 and n and n > 0:
            return float(n / fps)
    except Exception:
        pass
    return None


def _format_duration(sec):
    if sec is None:
        return "—"
    if sec < 0:
        return "—"
    if sec < 60:
        return f"{sec:.1f}s"
    m = int(sec // 60)
    s = sec - m * 60
    return f"{m}:{s:04.1f}"


def _load_preview_image(file_path, max_w=320, max_h=240):
    """从视频或图片文件加载预览图，返回可显示的 PhotoImage 或 None"""
    try:
        import cv2
        from PIL import Image, ImageTk
        lower = file_path.lower()
        frame = None
        if lower.endswith(('.mp4', '.avi', '.mov', '.webm', '.mkv')):
            cap = cv2.VideoCapture(file_path)
            if cap.isOpened():
                ret, frame = cap.read()
                cap.release()
            if frame is None:
                return None
        elif lower.endswith(('.jpg', '.jpeg', '.png', '.webp', '.bmp', '.gif')):
            frame = cv2.imread(file_path)
            if frame is None:
                return None
        else:
            return None
        h, w = frame.shape[:2]
        if w > max_w or h > max_h:
            scale = min(max_w / w, max_h / h)
            nw, nh = int(w * scale), int(h * scale)
            frame = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_AREA)
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        pil_img = Image.fromarray(rgb)
        return ImageTk.PhotoImage(pil_img)
    except Exception:
        return None


def _snap_mp4_preview_volume(raw: float) -> float:
    v = round(float(raw) * 2.0) / 2.0
    return max(0.5, min(2.0, v))


def _ffprobe_video_has_audio(file_path: str) -> bool:
    try:
        r = subprocess.run(
            [
                ffprobe_path,
                "-v",
                "error",
                "-select_streams",
                "a",
                "-show_entries",
                "stream=codec_type",
                "-of",
                "csv=p=0",
                file_path,
            ],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
        )
        return bool(r.stdout.strip())
    except Exception:
        return False


def _ffmpeg_extract_volume_wav_to(video_path: str, volume: float, out_wav: str) -> bool:
    try:
        r = subprocess.run(
            [
                ffmpeg_path,
                "-y",
                "-i",
                video_path,
                "-vn",
                "-af",
                f"volume={volume}",
                "-ac",
                "2",
                "-ar",
                "44100",
                "-c:a",
                "pcm_s16le",
                out_wav,
            ],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
        )
        return r.returncode == 0 and os.path.isfile(out_wav)
    except Exception:
        try:
            if os.path.isfile(out_wav):
                os.remove(out_wav)
        except Exception:
            pass
        return False


def _askchoice_media_preview_mp4_video(
    title: str,
    choices: list,
    folder_path: str,
    parent=None,
    build_volume_adjusted_pair: Optional[Callable[..., Tuple[str, str]]] = None,
    confirm_actions: Optional[list] = None,
    radios: Optional[tuple] = None,
    sources: Optional[list] = None,
    audio_sources: Optional[list] = None,
    dest_options: Optional[list] = None,
    lock_video_source: bool = False,
    audio_edit: bool = False,
    later_scene_lengths: Optional[list] = None,
    initial_source: Optional[str] = None,
    target_clip_length: Optional[float] = None,
    preselect_file: Optional[str] = None,
    speed_for_file=None,
    show_fades: bool = True,
    volume_range: Optional[Tuple[float, float, float]] = None,
    on_file_deleted=None,
    scene_audio_seconds=None,
) -> Union[dict, Tuple[str, str, str], Tuple[str, str, str, str], None]:
    """MP4 专用：列表 + 裁剪起止/变速/音量预览；确定时调用 build_volume_adjusted_pair。"""
    from gui.mp4_pick_preview_dialog import ask_mp4_pick_with_trim_preview

    return ask_mp4_pick_with_trim_preview(
        title,
        choices,
        folder_path,
        parent,
        build_adjusted_pair=build_volume_adjusted_pair,
        confirm_actions=confirm_actions,
        radios=radios,
        sources=sources,
        audio_sources=audio_sources,
        dest_options=dest_options,
        lock_video_source=lock_video_source,
        audio_edit=audio_edit,
        later_scene_lengths=later_scene_lengths,
        initial_source=initial_source,
        target_clip_length=target_clip_length,
        preselect_file=preselect_file,
        speed_for_file=speed_for_file,
        show_fades=show_fades,
        volume_range=volume_range,
        on_file_deleted=on_file_deleted,
        scene_audio_seconds=scene_audio_seconds,
    )


def askchoice_media_preview(
    title,
    choices,
    folder_path,
    parent=None,
    *,
    use_mp4_video_preview=False,
    build_volume_adjusted_pair=None,
    confirm_actions=None,
    radios=None,
    sources=None,
    audio_sources=None,
    dest_options=None,
    lock_video_source=False,
    audio_edit=False,
    later_scene_lengths=None,
    initial_source=None,
    target_clip_length=None,
    preselect_file=None,
    speed_for_file=None,
    show_fades=True,
    volume_range=None,
    on_file_deleted=None,
    scene_audio_seconds=None,
) -> Union[str, dict, Tuple[str, str, str], Tuple[str, str, str, str], None]:
    """
    带预览的媒体选择对话框（支持 mp4 与图片）。
    左侧为文件列表，右侧为选中文件的预览图；若 use_mp4_video_preview=True 则右侧改为视频播放 + 音量 + 产出临时 mp4/wav。

    choices: 文件名列表；folder_path: 文件所在目录。
    use_mp4_video_preview: 必须为 True 时提供 build_volume_adjusted_pair(src, volume, start=, end=, speed=) -> (tmp_mp4, tmp_wav)。

    返回:
      - 普通模式：选中的文件名字符串，取消为 None。
      - MP4 视频模式：(文件名, tmp_mp4, tmp_wav)，取消为 None。
    """
    if use_mp4_video_preview:
        return _askchoice_media_preview_mp4_video(
            title,
            choices,
            folder_path,
            parent,
            build_volume_adjusted_pair=build_volume_adjusted_pair,
            confirm_actions=confirm_actions,
            radios=radios,
            sources=sources,
            audio_sources=audio_sources,
            dest_options=dest_options,
            lock_video_source=lock_video_source,
            audio_edit=audio_edit,
            later_scene_lengths=later_scene_lengths,
            initial_source=initial_source,
            target_clip_length=target_clip_length,
            preselect_file=preselect_file,
            speed_for_file=speed_for_file,
            show_fades=show_fades,
            volume_range=volume_range,
            on_file_deleted=on_file_deleted,
            scene_audio_seconds=scene_audio_seconds,
        )

    if parent is None:
        try:
            parent = tk._default_root
        except Exception:
            parent = None

    if not choices:
        return None

    dialog = tk.Toplevel(parent)
    dialog.title(title)

    # 窗口尺寸：左侧列表 + 右侧预览
    dialog_width = 560
    dialog_height = 450
    dialog.geometry(f"{dialog_width}x{dialog_height}")
    dialog.resizable(True, True)

    if parent:
        dialog.transient(parent)
    dialog.grab_set()

    # 居中
    dialog.update_idletasks()
    if parent:
        x = (parent.winfo_screenwidth() - dialog_width) // 2
        y = (parent.winfo_screenheight() - dialog_height) // 2
    else:
        x = (dialog.winfo_screenwidth() - dialog_width) // 2
        y = (dialog.winfo_screenheight() - dialog_height) // 2
    dialog.geometry(f"+{x}+{y}")

    result = [None]  # 用 list 以便在闭包中修改

    main = ttk.Frame(dialog, padding=10)
    main.pack(fill=tk.BOTH, expand=True)

    ttk.Label(main, text=title, font=("Arial", 11, "bold")).pack(anchor="w", pady=(0, 8))

    content = ttk.Frame(main)
    content.pack(fill=tk.BOTH, expand=True)

    # 左侧：文件列表
    left = ttk.Frame(content)
    left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    list_frame = ttk.LabelFrame(left, text="文件列表", padding=5)
    list_frame.pack(fill=tk.BOTH, expand=True)
    scroll = ttk.Scrollbar(list_frame)
    scroll.pack(side=tk.RIGHT, fill=tk.Y)
    listbox = tk.Listbox(list_frame, height=12, yscrollcommand=scroll.set, font=("Consolas", 9))
    listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    scroll.config(command=listbox.yview)
    for c in choices:
        listbox.insert(tk.END, c)

    # 右侧：预览
    right = ttk.Frame(content)
    right.pack(side=tk.RIGHT, padx=(10, 0), fill=tk.Y)
    preview_frame = ttk.LabelFrame(right, text="预览", padding=5)
    preview_frame.pack()
    preview_label = tk.Label(preview_frame, text="选择文件以查看预览", bg="gray90")
    preview_label.pack()
    duration_label = ttk.Label(
        preview_frame,
        text="时长 —",
        font=("Consolas", 9),
        foreground="gray25",
    )
    duration_label.pack(pady=(4, 0))
    preview_photo = [None]  # 保持引用避免被 GC

    def _update_duration_for_path(full):
        sec = _get_media_duration_sec(full)
        if sec is not None:
            duration_label.config(text=f"时长 {_format_duration(sec)}")
        else:
            lower = full.lower()
            if lower.endswith((".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif")):
                duration_label.config(text="时长 —（图片）")
            else:
                duration_label.config(text="时长 —")

    def on_select(e):
        sel = listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        fn = choices[idx]
        full = os.path.join(folder_path, fn)
        img = _load_preview_image(full)
        if img:
            preview_photo[0] = img
            preview_label.config(image=img, text="")
        else:
            preview_photo[0] = None
            preview_label.config(image="", text="(无预览)")
        _update_duration_for_path(full)

    def on_confirm():
        sel = listbox.curselection()
        if sel:
            result[0] = choices[sel[0]]
        dialog.destroy()

    listbox.bind("<<ListboxSelect>>", on_select)
    listbox.bind("<Double-1>", lambda e: on_confirm())

    # 默认选中第一项并显示预览
    if choices:
        listbox.selection_set(0)
        listbox.see(0)
        full = os.path.join(folder_path, choices[0])
        img = _load_preview_image(full)
        if img:
            preview_photo[0] = img
            preview_label.config(image=img, text="")
        else:
            preview_label.config(image="", text="(无预览)")
        _update_duration_for_path(full)

    btn_frame = ttk.Frame(main)
    btn_frame.pack(fill=tk.X, pady=(10, 0))
    ttk.Button(btn_frame, text="确定", command=on_confirm).pack(side=tk.LEFT, padx=5)
    ttk.Button(btn_frame, text="取消", command=dialog.destroy).pack(side=tk.LEFT)

    dialog.wait_window()
    return result[0]
