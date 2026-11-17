"""Story window title and layout helpers."""
import tkinter as tk

from gui.dl.youtube_dl import _youtube_row_display_title


def _refresh_summary_window_title(
    summary_window: tk.Toplevel,
    video_detail: dict,
) -> None:
    """刷新摘要窗标题栏。"""
    try:
        if not summary_window.winfo_exists():
            return
    except tk.TclError:
        return
    ctx = getattr(summary_window, "_summary_drop_ctx", None) or {}
    idx = ctx.get("summary_title_index", "")
    suf = ctx.get("summary_dnd_title_suffix", "")
    title_part = _youtube_row_display_title(video_detail) or "—"
    # 前缀 STORY | 给听筒识别；长 YouTube 标题只留一段，避免截掉前缀。
    if len(title_part) > 72:
        title_part = title_part[:72].rstrip() + "…"
    idx_part = f"{idx} - " if str(idx).strip() else ""
    summary_window.title(f"STORY | {idx_part}{title_part}{suf}")


def _fit_story_summary_window(summary_window) -> None:
    """STORY 窗占满屏幕可用高度（顶到任务栏上方），多出的高度给材料列表。"""
    try:
        if not summary_window.winfo_exists():
            return
    except tk.TclError:
        return
    try:
        summary_window.update_idletasks()
        sw = summary_window.winfo_screenwidth()
        sh = summary_window.winfo_screenheight()
        try:
            chrome = summary_window.winfo_rooty() - summary_window.winfo_y()
        except tk.TclError:
            chrome = 0
        if chrome < 8:
            chrome = 32
        width = 1100
        # Full usable height: top of the screen down to just above the taskbar.
        # geometry() sets the client height, so subtract the title bar too.
        taskbar = 44
        height = max(240, sh - taskbar - chrome)
        x = max(0, (sw - width) // 2)
        y = 0
        summary_window.geometry(f"{width}x{height}+{x}+{y}")
    except tk.TclError:
        pass
