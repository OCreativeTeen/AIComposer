"""从文件夹挑选 MP4：预览、裁剪起止、变速、音量；确认后产出临时 mp4/wav。"""
from __future__ import annotations

import math
import os
import subprocess
import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox
from typing import Callable, Optional, Tuple, Union

try:
    import cv2
except ImportError:
    cv2 = None

try:
    import pygame
except ImportError:
    pygame = None

try:
    import sounddevice as sd
    import soundfile as sf
    import numpy as np
    _RECORDING_OK = True
except ImportError:
    sd = None
    sf = None
    np = None
    _RECORDING_OK = False

from PIL import Image, ImageTk

from utility.ffmpeg_audio_processor import ffmpeg_path, ffprobe_path

_PREVIEW_SPEED_MIN = 0.7
_PREVIEW_SPEED_MAX = 1.2
_PREVIEW_SPEED_STEP = 0.05  # t151u: 0.7 / 0.75 / 0.8 … 和语速档一致
_PREVIEW_MIN_CLIP_SEC = 0.1
_PREVIEW_HANDLE_PX = 10
_THUMB_W = 300
_THUMB_H = 168
_THUMB_CACHE: dict[str, Image.Image] = {}


def _grab_video_thumb(path: str) -> Image.Image | None:
    """取视频中间附近的一帧，缩成固定大小的预览图。"""
    key = os.path.normcase(os.path.abspath(path))
    cached = _THUMB_CACHE.get(key)
    if cached is not None:
        return cached
    if cv2 is None or not os.path.isfile(path):
        return None
    cap = cv2.VideoCapture(path)
    try:
        if not cap.isOpened():
            return None
        total = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0) or 24.0
        msec = 400.0
        if total > fps:
            msec = min(1500.0, (total / fps) * 350.0)
        cap.set(cv2.CAP_PROP_POS_MSEC, msec)
        ok, frame = cap.read()
        if not ok:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = cap.read()
        if not ok or frame is None:
            return None
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        im = Image.fromarray(rgb)
        im.thumbnail((_THUMB_W, _THUMB_H), Image.Resampling.LANCZOS)
        plate = Image.new("RGB", (_THUMB_W, _THUMB_H), (24, 24, 24))
        plate.paste(im, ((_THUMB_W - im.width) // 2, (_THUMB_H - im.height) // 2))
        _THUMB_CACHE[key] = plate
        return plate
    finally:
        cap.release()


class _ThumbList(ttk.Frame):
    """片段列表：每条一张大图加文件名。用法对齐 Listbox 里实际调用到的那几个方法。"""

    def __init__(self, parent, folder_getter):
        super().__init__(parent)
        self._folder_getter = folder_getter
        self._names: list[str] = []
        self._sel: int | None = None
        self._photos: dict[str, ImageTk.PhotoImage] = {}
        self._rows: list[int] = []
        self._gen = 0
        self._row_h = _THUMB_H + 36
        self.canvas = tk.Canvas(
            self, width=_THUMB_W + 16, highlightthickness=0, bg="#f4f4f4",
        )
        scroll = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.canvas.bind("<Button-1>", self._on_click)
        self.canvas.bind("<Enter>", lambda _e: self.canvas.bind_all("<MouseWheel>", self._on_wheel))
        self.canvas.bind("<Leave>", lambda _e: self.canvas.unbind_all("<MouseWheel>"))

    def insert(self, index, name):
        if index == tk.END:
            self._names.append(name)
        else:
            self._names.insert(int(index), name)
        self._schedule_rebuild()

    def delete(self, start, end=None):
        if start == 0 and end in (tk.END, "end"):
            self._names.clear()
            self._sel = None
        self._schedule_rebuild()

    def curselection(self):
        if self._sel is None or self._sel >= len(self._names):
            return ()
        return (self._sel,)

    def selection_clear(self, _start, _end=None):
        self._sel = None
        self._paint()

    def selection_set(self, index):
        index = int(index)
        self._sel = index if 0 <= index < len(self._names) else None
        self._paint()

    def see(self, index):
        self.update_idletasks()
        total = max(1, len(self._names) * self._row_h)
        self.canvas.yview_moveto(max(0.0, min(1.0, (int(index) * self._row_h) / total)))

    def _schedule_rebuild(self):
        if getattr(self, "_rebuild_job", None):
            return
        self._rebuild_job = self.after_idle(self._rebuild)

    def _rebuild(self):
        self._rebuild_job = None
        self._paint()
        self._kick_thumbs()

    def _paint(self):
        self.canvas.delete("all")
        self._rows.clear()
        y = 6
        for i, name in enumerate(self._names):
            selected = i == self._sel
            outline = "#1a73e8" if selected else "#d0d0d0"
            width = 3 if selected else 1
            self.canvas.create_rectangle(
                6, y, 6 + _THUMB_W + 4, y + _THUMB_H + 4,
                outline=outline, width=width, fill="#1a1a1a",
            )
            path = os.path.normcase(os.path.abspath(os.path.join(self._folder_getter() or "", name)))
            photo = self._photos.get(path)
            img_id = self.canvas.create_image(
                8 + _THUMB_W // 2, y + 2 + _THUMB_H // 2, image=photo, anchor=tk.CENTER,
            ) if photo is not None else None
            self._rows.append(img_id or 0)
            self.canvas.create_text(
                8, y + _THUMB_H + 8, text=name, anchor=tk.NW,
                font=("Microsoft YaHei UI", 8), width=_THUMB_W, fill="#222",
            )
            y += self._row_h
        self.canvas.configure(scrollregion=(0, 0, _THUMB_W + 16, max(y, 1)))

    def _kick_thumbs(self):
        self._gen += 1
        gen = self._gen
        folder = self._folder_getter() or ""
        names = list(self._names)

        def work():
            for name in names:
                if gen != self._gen:
                    return
                path = os.path.normcase(os.path.abspath(os.path.join(folder, name)))
                if path in self._photos:
                    continue
                image = _grab_video_thumb(os.path.join(folder, name))
                if image is None or gen != self._gen:
                    continue
                def apply(p=path, im=image, g=gen):
                    if g != self._gen:
                        return
                    try:
                        if not self.winfo_exists():
                            return
                    except tk.TclError:
                        return
                    self._photos[p] = ImageTk.PhotoImage(im)
                    self._paint()
                try:
                    self.after(0, apply)
                except tk.TclError:
                    return

        threading.Thread(target=work, daemon=True).start()

    def cancel_thumbs(self):
        """停掉还在读文件的缩略图线程，方便接着删掉这个 mp4。"""
        self._gen += 1

    def _on_click(self, event):
        y = self.canvas.canvasy(event.y)
        idx = int((y - 6) // self._row_h)
        if 0 <= idx < len(self._names):
            self.selection_set(idx)
            self.event_generate("<<ListboxSelect>>")

    def _on_wheel(self, event):
        self.canvas.yview_scroll(int(-event.delta / 120), "units")


def first_index_for_scene(names, scene_id) -> int:
    """文件名是 ``种类_场号_时间``。返回这一场第一段在列表里的位置；没有就 0。"""
    token = str(scene_id or "").strip()
    if not token:
        return 0
    for i, name in enumerate(names or []):
        parts = os.path.splitext(os.path.basename(str(name)))[0].split("_")
        if len(parts) >= 2 and parts[1] == token:
            return i
    return 0


def _fmt_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    m = int(sec // 60)
    s = sec - m * 60
    return f"{m:d}:{s:05.2f}"


def _snap_mp4_preview_volume(raw: float) -> float:
    v = round(float(raw) * 2.0) / 2.0
    return max(0.5, min(2.0, v))


def _is_audio_path(path: str) -> bool:
    return os.path.splitext(path or "")[1].lower() in (
        ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus",
    )


def _probe_audio_duration(path: str) -> float:
    try:
        r = subprocess.run(
            [
                ffprobe_path, "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", path,
            ],
            check=False, capture_output=True, text=True, encoding="utf-8", errors="ignore",
        )
        return max(0.01, float((r.stdout or "").strip() or 0.01))
    except Exception:
        return 0.01


def _probe_mp4_meta(path: str) -> tuple[float, float, int]:
    abs_path = os.path.abspath(path)
    dur = 0.01
    fps = 30.0
    fc = 1
    if cv2 is not None:
        cap = cv2.VideoCapture(abs_path)
        if cap.isOpened():
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
            if fps < 1 or fps > 240:
                fps = 30.0
            fc = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            dur = fc / fps if fc > 0 and fps > 0 else 0.01
            cap.release()
    return max(0.01, dur), max(1.0, fps), max(1, fc)


def _ffprobe_video_has_audio(file_path: str) -> bool:
    try:
        r = subprocess.run(
            [
                ffprobe_path, "-v", "error", "-select_streams", "a",
                "-show_entries", "stream=codec_type", "-of", "csv=p=0", file_path,
            ],
            check=True, capture_output=True, text=True, encoding="utf-8", errors="ignore",
        )
        return bool(r.stdout.strip())
    except Exception:
        return False


def _ffmpeg_atempo_filter(speed: float) -> str:
    """``atempo`` 单次仅支持 0.5–2.0，必要时链式拼接。"""
    s = float(speed or 1.0)
    if abs(s - 1.0) < 0.001:
        return ""
    parts: list[str] = []
    while s < 0.5 - 1e-9:
        parts.append("atempo=0.5")
        s /= 0.5
    while s > 2.0 + 1e-9:
        parts.append("atempo=2.0")
        s /= 2.0
    if abs(s - 1.0) > 0.001:
        parts.append(f"atempo={s:.6f}")
    return ",".join(parts)


def _ffmpeg_extract_segment_raw_wav(
    video_path: str, start: float, length: float, volume: float, out_wav: str,
) -> bool:
    if length <= 0:
        return False
    vol = float(volume or 1.0)
    af = f"volume={vol}" if abs(vol - 1.0) > 0.001 else "anull"
    try:
        r = subprocess.run(
            [
                ffmpeg_path, "-y",
                "-ss", f"{max(0.0, float(start)):.6f}",
                "-i", video_path,
                "-t", f"{length:.6f}",
                "-vn", "-af", af,
                "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le",
                out_wav,
            ],
            check=False, capture_output=True, text=True, encoding="utf-8", errors="ignore",
        )
        return r.returncode == 0 and os.path.isfile(out_wav)
    except Exception:
        return False


def _ffmpeg_apply_atempo_wav(in_wav: str, speed: float, out_wav: str) -> bool:
    chain = _ffmpeg_atempo_filter(speed)
    if not chain:
        try:
            import shutil
            shutil.copy2(in_wav, out_wav)
            return os.path.isfile(out_wav)
        except Exception:
            return False
    try:
        r = subprocess.run(
            [
                ffmpeg_path, "-y", "-i", in_wav,
                "-af", chain,
                "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le",
                out_wav,
            ],
            check=False, capture_output=True, text=True, encoding="utf-8", errors="ignore",
        )
        return r.returncode == 0 and os.path.isfile(out_wav)
    except Exception:
        return False


def _build_preview_segment_wav(
    video_path: str, start: float, stop: float, speed: float, volume: float,
) -> str:
    """裁剪区间 wav，再按 speed 做 atempo（慢放时输出时长 = 区间/speed）。"""
    length = max(0.05, float(stop) - float(start))
    fd, tmp = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    if not _ffmpeg_extract_segment_raw_wav(video_path, start, length, volume, tmp):
        try:
            os.remove(tmp)
        except OSError:
            pass
        return ""
    spd = float(speed or 1.0)
    if abs(spd - 1.0) < 0.001:
        return tmp
    fd2, tmp2 = tempfile.mkstemp(suffix=".wav")
    os.close(fd2)
    if _ffmpeg_apply_atempo_wav(tmp, spd, tmp2):
        try:
            os.remove(tmp)
        except OSError:
            pass
        return tmp2
    return tmp


class _ClipTrim:
    __slots__ = ("path", "duration", "fps", "frame_count", "start", "end", "speed", "is_audio")

    def __init__(self, path: str):
        self.path = os.path.normpath(path)
        self.is_audio = _is_audio_path(path)
        if self.is_audio:
            dur = _probe_audio_duration(path)
            fps, fc = 100.0, max(1, int(round(dur * 100.0)))
        else:
            dur, fps, fc = _probe_mp4_meta(path)
        self.duration = dur
        self.fps = fps
        self.frame_count = fc
        self.start = 0.0
        self.end = dur
        self.speed = 1.0


def snap_to_frame(t: float, c) -> float:
    """时间吸到帧：最多到最后一帧的起点 (frame_count-1)/fps（对话框的 _snap_time 也用它）。"""
    t = max(0.0, min(float(t), c.duration))
    frame = int(round(t * c.fps))
    frame = max(0, min(frame, c.frame_count - 1))
    return frame / c.fps


def default_video_range(path: str) -> tuple:
    """t179u: 刚打开导入视频、选中这个文件、不动起止时，「确定」交出去的区间 (start, end)。
    和 _on_confirm → _save_trim 一样：终点吸到最后一帧的起点（例如 158 帧 24fps：6.583 → 6.542，显示 6.5）。"""
    c = _ClipTrim(path)
    s = snap_to_frame(c.start, c)
    e = snap_to_frame(c.end, c)
    if e < s + _PREVIEW_MIN_CLIP_SEC:
        e = snap_to_frame(s + _PREVIEW_MIN_CLIP_SEC, c)
    start = max(0.0, min(s, c.duration - _PREVIEW_MIN_CLIP_SEC))
    end = max(start + _PREVIEW_MIN_CLIP_SEC, min(e, c.duration))
    return start, end


def ask_mp4_pick_with_trim_preview(
    title: str,
    choices: list,
    folder_path: str,
    parent=None,
    *,
    build_adjusted_pair: Optional[
        Callable[..., Tuple[str, str]]
    ] = None,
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
    speed_for_file: Optional[Callable[[str], Optional[float]]] = None,
    show_fades: bool = True,
    volume_range: Optional[Tuple[float, float, float]] = None,
    on_file_deleted: Optional[Callable[[str], None]] = None,
    scene_audio_seconds: Optional[Callable[[], float]] = None,
) -> Union[dict, Tuple[str, str, str], Tuple[str, str, str, str], None]:
    """
  左侧文件列表 + 右侧裁剪/变速预览。
  ``build_adjusted_pair(full_path, volume, start=, end=, speed=) -> (tmp_mp4, tmp_wav)``
  ``initial_source`` 选中哪个来源（如 "download"）；``preselect_file`` 按文件名（不分大小写）在片段列表里预选这一个。
  来源上的 ``locate_scene_id``：没有预选文件时，列表停在这一场第一段（``种类_场号_时间``），不从整个目录的第一个文件开始。
    """
    if parent is None:
        try:
            parent = tk._default_root
        except Exception:
            parent = None
    if sources and not lock_video_source:
        if build_adjusted_pair is None or cv2 is None:
            if cv2 is None and parent:
                messagebox.showwarning("预览", "需要安装 opencv-python 才能预览视频。", parent=parent)
            return None
        current = next((item for item in sources if item.get("key") == initial_source), None)
        if current is None:
            current = next((item for item in sources if item.get("key") == "project"), sources[0])
        folder_path = current["folder"]
        choices = list(current.get("choices") or [])
        radios = current.get("radios")
        confirm_actions = current.get("confirm_actions")
    elif sources and lock_video_source:
        if build_adjusted_pair is None or cv2 is None or not choices:
            if cv2 is None and parent:
                messagebox.showwarning("预览", "需要安装 opencv-python 才能预览视频。", parent=parent)
            return None
        current = sources[0]
        radios = None
        confirm_actions = current.get("confirm_actions")
    elif not choices or build_adjusted_pair is None or cv2 is None:
        if cv2 is None and parent:
            messagebox.showwarning("预览", "需要安装 opencv-python 才能预览视频。", parent=parent)
        return None

    dlg = tk.Toplevel(parent)
    dlg.title(title)
    # Heights leave room for fade/lock/fit rows + pinned bottom button bar.
    dlg.geometry("1180x900" if audio_edit else ("1180x880" if audio_sources else "1180x760"))
    dlg.minsize(1080, 820 if audio_edit else (800 if audio_sources else 700))
    if parent:
        dlg.transient(parent)
    dlg.grab_set()

    def snap_volume(raw: float) -> float:
        if not volume_range:
            return _snap_mp4_preview_volume(raw)
        lo, hi, step = volume_range
        step = float(step) or 0.1
        snapped = round(round(float(raw) / step) * step, 4)
        return max(float(lo), min(float(hi), snapped))

    result: list = [None]
    folder_box = [folder_path]
    radio_holder = [radios]
    confirm_holder = [confirm_actions]
    if choices:
        clip = [_ClipTrim(os.path.join(folder_box[0], choices[0]))]
        sel_fn = [choices[0]]
    else:
        clip = [None]
        sel_fn = [""]

    playing = [False]
    play_range_only = [False]
    play_wall_start = [0.0]
    play_media_start = [0.0]
    play_media_stop = [0.0]
    play_speed = [1.0]
    current_t = [0.0]
    after_id = [None]
    click_after_id = [None]
    video_cap = [None]
    preview_wav = [None]
    preview_audio_job = [0]
    photo = [None]
    tl_drag = [None]
    syncing_ui = [False]
    pygame_ok = [False]

    root = ttk.Frame(dlg, padding=10)
    root.pack(fill=tk.BOTH, expand=True)
    ttk.Label(
        root,
        text="拖动时间轴设定起止；单击预览播放/暂停；双击按选中区间播放（含速度）。Delete 删除正在预览的视频，会先确认。",
        wraplength=920,
    ).pack(anchor=tk.W, pady=(0, 8))

    # Reserve bottom button bar first so it never clips when content grows.
    foot = ttk.Frame(root)
    foot.pack(side=tk.BOTTOM, fill=tk.X, pady=(10, 0))

    body = ttk.Frame(root)
    body.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

    left = ttk.LabelFrame(body, text="文件列表", padding=6)
    left.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 8))
    choice_style = ttk.Style(dlg)
    choice_style.configure("PickChoice.TLabel", font=("Microsoft YaHei UI", 14))
    choice_style.configure("PickChoice.TRadiobutton", font=("Microsoft YaHei UI", 14))
    choice_box = ttk.Frame(left)
    if sources or radios:
        choice_box.pack(fill=tk.X, anchor=tk.W, pady=(0, 8))
    video_box = ttk.LabelFrame(left, text="片段列表", padding=4)
    video_box.pack(fill=tk.X if audio_edit else tk.BOTH, expand=not audio_edit)
    listbox = _ThumbList(video_box, lambda: folder_box[0])
    listbox.pack(fill=tk.BOTH, expand=True)
    for c in choices:
        listbox.insert(tk.END, c)
    audio_box = None
    audio_listbox = None
    audio_source_var = tk.StringVar(value="")
    audio_choices: list = []
    audio_folder_box = [""]
    audio_state = {"clip": None, "fn": "", "armed": False}
    audio_use_var = tk.StringVar(value="replace")
    mix_ratio_var = tk.DoubleVar(value=0.5)
    fade_in_on = tk.BooleanVar(value=True)
    fade_out_on = tk.BooleanVar(value=True)
    fade_in_sec = tk.DoubleVar(value=1.0)
    fade_out_sec = tk.DoubleVar(value=1.0)
    audio_edit_widgets: list = []
    span_widgets: list = []
    mix_span_var = tk.StringVar(value="1")
    later_lengths = [float(x) for x in (later_scene_lengths or []) if float(x) > 0.05]
    rec = {
        "on": False,
        "chunks": [],
        "thread": None,
        "dialog": None,
        "folder": "",
        "started": 0.0,
        "rate": 44100,
        "channels": 1,
        "time_label": None,
    }
    focus = ["video"]
    video_at = [0.0]
    if audio_sources:
        usable_audio = [item for item in audio_sources if item.get("folder")]
        if usable_audio:
            # 项目目录常常是空的。先打开第一个真有文件的来源，下载文件夹里的音频才能直接选。
            chosen_audio = next((item for item in usable_audio if item.get("choices")), usable_audio[0])
            audio_source_var.set(chosen_audio["key"])
            audio_folder_box[0] = chosen_audio["folder"]
            audio_choices.extend(chosen_audio.get("choices") or [])
        audio_box = ttk.LabelFrame(left, text="音频", padding=4)
        audio_box.pack(fill=tk.BOTH, expand=True, pady=(6, 0))
        audio_where = ttk.Label(audio_box, text="", foreground="#555", wraplength=320, justify=tk.LEFT)
        audio_where.pack(fill=tk.X, anchor=tk.W, pady=(0, 4))
        if len(usable_audio) > 1:
            audio_src_row = ttk.Frame(audio_box)
            audio_src_row.pack(fill=tk.X, anchor=tk.W, pady=(0, 4))
            ttk.Label(audio_src_row, text="来源").pack(side=tk.LEFT, padx=(0, 6))
            for item in usable_audio:
                ttk.Radiobutton(
                    audio_src_row, text=item["label"], value=item["key"], variable=audio_source_var,
                ).pack(side=tk.LEFT, padx=(0, 8))
        audio_listbox = tk.Listbox(
            audio_box, width=42, height=8, exportselection=False, font=("Consolas", 9),
        )
        audio_listbox.pack(fill=tk.BOTH, expand=True)
        for name in audio_choices:
            audio_listbox.insert(tk.END, name)
        audio_where.config(
            text=f"{audio_folder_box[0]}（{len(audio_choices)} 个）" if audio_folder_box[0] else "没有音频目录"
        )
        if audio_edit:
            use_row = ttk.Frame(audio_box)
            use_row.pack(fill=tk.X, pady=(6, 0))
            replace_rb = ttk.Radiobutton(use_row, text="替换声音", value="replace", variable=audio_use_var)
            replace_rb.pack(side=tk.LEFT, padx=(0, 12))
            mix_rb = ttk.Radiobutton(use_row, text="混音", value="mix", variable=audio_use_var)
            mix_rb.pack(side=tk.LEFT)
            audio_edit_widgets.extend([replace_rb, mix_rb])
            mix_box = ttk.Frame(audio_box)
            mix_box.pack(fill=tk.X, pady=(4, 0))
            ratio_row = ttk.Frame(mix_box)
            ratio_row.pack(fill=tk.X)
            ratio_name = ttk.Label(ratio_row, text="混音比例")
            ratio_name.pack(side=tk.LEFT, padx=(0, 6))
            ratio_lbl = ttk.Label(ratio_row, text="50%", width=5)
            ratio_lbl.pack(side=tk.LEFT)

            def _on_mix_ratio(_v=None) -> None:
                ratio_lbl.config(text=f"{float(mix_ratio_var.get()) * 100:.0f}%")

            ratio_scale = tk.Scale(
                ratio_row, from_=0.0, to=1.0, resolution=0.1, orient=tk.HORIZONTAL,
                variable=mix_ratio_var, command=_on_mix_ratio, showvalue=0, length=160,
            )
            ratio_scale.pack(side=tk.LEFT, padx=(6, 0))
            fade_in_row = ttk.Frame(mix_box)
            fade_in_row.pack(fill=tk.X, pady=(4, 0))
            fade_in_chk = ttk.Checkbutton(fade_in_row, text="渐强", variable=fade_in_on, command=lambda: _sync_audio_edit())
            fade_in_chk.pack(side=tk.LEFT)
            fade_in_spin = ttk.Spinbox(
                fade_in_row, from_=0.5, to=30.0, increment=0.5, width=6, textvariable=fade_in_sec,
            )
            fade_in_spin.pack(side=tk.LEFT, padx=(8, 4))
            fade_in_unit = ttk.Label(fade_in_row, text="秒")
            fade_in_unit.pack(side=tk.LEFT)
            fade_out_row = ttk.Frame(mix_box)
            fade_out_row.pack(fill=tk.X, pady=(4, 0))
            fade_out_chk = ttk.Checkbutton(fade_out_row, text="渐弱", variable=fade_out_on, command=lambda: _sync_audio_edit())
            fade_out_chk.pack(side=tk.LEFT)
            fade_out_spin = ttk.Spinbox(
                fade_out_row, from_=0.5, to=30.0, increment=0.5, width=6, textvariable=fade_out_sec,
            )
            fade_out_spin.pack(side=tk.LEFT, padx=(8, 4))
            fade_out_unit = ttk.Label(fade_out_row, text="秒")
            fade_out_unit.pack(side=tk.LEFT)
            span_row = ttk.Frame(mix_box)
            span_row.pack(fill=tk.X, pady=(4, 0))
            span_name = ttk.Label(span_row, text="跨场景")
            span_name.pack(side=tk.LEFT, padx=(0, 6))
            span_combo = ttk.Combobox(
                span_row, textvariable=mix_span_var, width=4, state="readonly", values=("1",),
            )
            span_combo.pack(side=tk.LEFT)
            span_hint = ttk.Label(span_row, text="从播放停住的位置算，这段音频只够这一场")
            span_hint.pack(side=tk.LEFT, padx=(8, 0))
            span_widgets.extend([span_name, span_combo, span_hint])
            audio_edit_widgets.extend([
                ratio_name, ratio_lbl, ratio_scale, fade_in_chk, fade_in_spin, fade_in_unit,
                fade_out_chk, fade_out_spin, fade_out_unit,
            ])
        else:
            record_row = ttk.Frame(audio_box)
            record_row.pack(fill=tk.X, pady=(4, 0))
            ttk.Button(record_row, text="录音", command=lambda: _start_record()).pack(side=tk.LEFT)

    right = ttk.Frame(body)
    right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    split_av = bool(audio_sources)
    if split_av:
        right.rowconfigure(0, weight=2)
        right.rowconfigure(1, weight=1)
        right.columnconfigure(0, weight=1)
        video_pane = ttk.Frame(right)
        video_pane.grid(row=0, column=0, sticky="nsew")
        video_pane.rowconfigure(0, weight=1)
        video_pane.columnconfigure(0, weight=1)
        audio_pane = ttk.LabelFrame(right, text="音频", padding=6)
        audio_pane.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
    else:
        video_pane = right
        audio_pane = None

    preview_canvas = tk.Canvas(video_pane, bg="black", height=280, highlightthickness=1, highlightbackground="#444")
    time_lbl = ttk.Label(video_pane, text="")
    trim_box = ttk.LabelFrame(video_pane, text="视频" if split_av else "选中区间", padding=8)
    if split_av:
        preview_canvas.grid(row=0, column=0, sticky="nsew", pady=(0, 6))
        time_lbl.grid(row=1, column=0, sticky="w")
        trim_box.grid(row=2, column=0, sticky="ew", pady=(4, 0))
    else:
        preview_canvas.pack(fill=tk.BOTH, expand=True, pady=(0, 6))
        time_lbl.pack(anchor=tk.W)
        trim_box.pack(fill=tk.X, pady=(4, 0))

    speed_row = ttk.Frame(trim_box)
    speed_row.pack(fill=tk.X, pady=(0, 6))
    ttk.Label(speed_row, text="区间速度", width=8).pack(side=tk.LEFT)
    ttk.Button(speed_row, text="◀", width=3, command=lambda: _speed_down()).pack(side=tk.LEFT)
    speed_lbl = ttk.Label(speed_row, text="1.0×", width=8, anchor=tk.CENTER)
    speed_lbl.pack(side=tk.LEFT, padx=4)
    ttk.Button(speed_row, text="▶", width=3, command=lambda: _speed_up()).pack(side=tk.LEFT)
    ttk.Label(speed_row, text="（0.7–1.2，每档 0.05）", foreground="#555").pack(side=tk.LEFT, padx=(8, 0))

    vol_row = ttk.Frame(trim_box)
    vol_row.pack(fill=tk.X, pady=(0, 6))
    _vol_lo, _vol_hi, _vol_step = volume_range if volume_range else (0.5, 2.0, 0.5)
    volume_var = tk.DoubleVar(value=snap_volume(1.0))
    ttk.Label(vol_row, text="音量增益").pack(side=tk.LEFT, padx=(0, 8))
    vol_lbl = ttk.Label(vol_row, text=f"{volume_var.get():.1f}×", width=8)
    vol_lbl.pack(side=tk.LEFT)
    vol_slider = tk.Scale(
        vol_row, from_=float(_vol_lo), to=float(_vol_hi), resolution=float(_vol_step),
        orient=tk.HORIZONTAL,
        variable=volume_var, command=lambda _: _on_volume_change(), showvalue=0, length=220,
    )
    vol_slider.pack(side=tk.LEFT, padx=(8, 0))

    video_fade_in_on = tk.BooleanVar(value=False)
    video_fade_out_on = tk.BooleanVar(value=False)
    video_fade_in_sec = tk.DoubleVar(value=1.0)
    video_fade_out_sec = tk.DoubleVar(value=1.0)
    # 成片画面淡入/淡出（默认关=0 秒）。另有“同时淡变声音”：原声/混音可用，配声禁用。
    audio_fade_var = tk.BooleanVar(value=True)
    audio_fade_chk_holder: list = [None]

    def _pack_video_fade(parent, label: str, flag, seconds) -> None:
        row = ttk.Frame(parent)
        row.pack(fill=tk.X, pady=(0, 4))
        ttk.Checkbutton(row, text=label, variable=flag).pack(side=tk.LEFT)
        ttk.Spinbox(
            row, from_=0.0, to=3.0, increment=0.5, width=6, textvariable=seconds,
        ).pack(side=tk.LEFT, padx=(8, 4))
        ttk.Label(row, text="秒，最长 3 秒").pack(side=tk.LEFT)

    if show_fades:
        _pack_video_fade(trim_box, "淡入", video_fade_in_on, video_fade_in_sec)
        _pack_video_fade(trim_box, "淡出", video_fade_out_on, video_fade_out_sec)
        audio_fade_row = ttk.Frame(trim_box)
        audio_fade_row.pack(fill=tk.X, pady=(0, 4))
        audio_fade_chk = ttk.Checkbutton(
            audio_fade_row,
            text="同时淡变声音（原声/混音；配声不可用）",
            variable=audio_fade_var,
        )
        audio_fade_chk.pack(side=tk.LEFT)
        audio_fade_chk_holder[0] = audio_fade_chk

    # 锁定本场长度：target 是这一场现有 clip 的时长（主窗口“共 …”）。
    # 锁定后，输出时长 (end-start)/speed 最多等于 target：
    #   - 往后拖终点超过上限时，起点跟着往后走，窗口保持 target 长；
    #   - 往前拖起点超过上限时，终点跟着往前收；
    #   - 选得比 target 短没关系，不限制。
    target_len = float(target_clip_length or 0.0)
    lock_len_var = tk.BooleanVar(value=False)
    lock_row = ttk.Frame(trim_box)
    lock_row.pack(fill=tk.X, pady=(0, 4))
    lock_chk = ttk.Checkbutton(
        lock_row,
        text=(f"锁定为本场长度 {_fmt_time(target_len)}" if target_len > 0.05 else "锁定为本场长度（本场还没有视频）"),
        variable=lock_len_var, command=lambda: _on_lock_toggle(),
    )
    lock_chk.pack(side=tk.LEFT)
    fit_btn = ttk.Button(lock_row, text="调速度配满本场", command=lambda: _fit_speed_to_target())
    fit_btn.pack(side=tk.LEFT, padx=(12, 0))

    sel_dur_lbl = ttk.Label(trim_box, text="选中时长: —", foreground="#0a5a9e")
    sel_dur_lbl.pack(anchor=tk.W, pady=(0, 4))

    timeline = tk.Canvas(trim_box, height=52, bg="#e8e8e8", highlightthickness=0, cursor="hand2")
    timeline.pack(fill=tk.X, pady=(4, 0))
    audio_time_lbl = None
    audio_timeline = None
    audio_at = [0.0]
    audio_drag = [None]
    if audio_pane is not None:
        audio_time_lbl = ttk.Label(audio_pane, text="还没有选择音频")
        audio_time_lbl.pack(anchor=tk.W)
        audio_timeline = tk.Canvas(
            audio_pane, height=44, bg="#e8e8e8", highlightthickness=0, cursor="hand2",
        )
        audio_timeline.pack(fill=tk.X, pady=(6, 0))

    radio_var = tk.StringVar(value="")
    mix_level_var = tk.IntVar(value=50)
    dest_var = tk.StringVar(value=(dest_options[0][0] if dest_options else ""))
    dest_var.trace_add("write", lambda *_a: _apply_ui())

    def _audio_fade_allowed() -> bool:
        # 配声 = 整条换成旁白/场景声，不给导入声做淡变；原声/混音才允许。
        if audio_edit:
            return audio_use_var.get() != "replace"
        if radio_holder[0]:
            return radio_var.get() != "replace_speed"
        return True

    _audio_fade_was_allowed = [True]

    def _sync_audio_fade_gate(*_a) -> None:
        allowed = _audio_fade_allowed()
        chk = audio_fade_chk_holder[0]
        if chk is not None:
            try:
                chk.state(["!disabled"] if allowed else ["disabled"])
            except tk.TclError:
                pass
        if not allowed:
            audio_fade_var.set(False)
        elif not _audio_fade_was_allowed[0]:
            # 刚从配声切回原声/混音：恢复默认勾选
            audio_fade_var.set(True)
        _audio_fade_was_allowed[0] = allowed

    source_var = tk.StringVar(value=(current["key"] if sources else ""))
    if sources:
        source_row = ttk.Frame(choice_box)
        source_row.pack(anchor=tk.W, fill=tk.X, pady=(0, 4))
        ttk.Label(source_row, text="来源", style="PickChoice.TLabel").pack(side=tk.LEFT, padx=(0, 8))
        source_radios = []
        for item in sources:
            rb = ttk.Radiobutton(
                source_row,
                text=item["label"],
                value=item["key"],
                variable=source_var,
                style="PickChoice.TRadiobutton",
            )
            rb.pack(side=tk.LEFT, padx=(0, 12))
            source_radios.append(rb)
        if lock_video_source:
            for rb in source_radios:
                rb.state(["disabled"])
    extra_host = ttk.Frame(choice_box)
    extra_host.pack(anchor=tk.W, fill=tk.X)
    if dest_options:
        dest_row = ttk.Frame(choice_box)
        dest_row.pack(anchor=tk.W, fill=tk.X, pady=(4, 0))
        ttk.Label(dest_row, text="放到", style="PickChoice.TLabel").pack(side=tk.LEFT, padx=(0, 8))
        for value, label in dest_options:
            ttk.Radiobutton(
                dest_row, text=label, value=value, variable=dest_var, style="PickChoice.TRadiobutton",
            ).pack(side=tk.LEFT, padx=(0, 10))
    # foot was packed early (side=BOTTOM) so the button row stays visible.
    mix_btn = None
    if audio_sources and not audio_edit:
        mix_btn = ttk.Button(foot, text="套用这段音频", state=tk.DISABLED)
        mix_btn.pack(side=tk.LEFT)
    btn_host = ttk.Frame(foot)
    btn_host.pack(side=tk.RIGHT)
    confirm_anchor = [None]

    def _c() -> _ClipTrim:
        if focus[0] == "audio" and audio_state.get("clip") is not None:
            return audio_state["clip"]
        return clip[0]

    def _ui_clip():
        if split_av:
            return clip[0]
        return _c()

    def _snap_time(t: float, c=None) -> float:
        c = _ui_clip() if c is None else c
        if c is None:
            return max(0.0, float(t))
        return snap_to_frame(t, c)

    def _save_trim() -> None:
        c = _ui_clip()
        if c is None:
            return
        s = _snap_time(c.start, c)
        e = _snap_time(c.end, c)
        if e < s + _PREVIEW_MIN_CLIP_SEC:
            e = _snap_time(s + _PREVIEW_MIN_CLIP_SEC, c)
        c.start = max(0.0, min(s, c.duration - _PREVIEW_MIN_CLIP_SEC))
        c.end = max(c.start + _PREVIEW_MIN_CLIP_SEC, min(e, c.duration))

    def _apply_ui() -> None:
        syncing_ui[0] = True
        try:
            c = _ui_clip()
            if c is not None:
                speed_lbl.config(text=(f"{c.speed:.1f}×" if abs(c.speed * 10 - round(c.speed * 10)) < 1e-6
                               else f"{c.speed:.2f}×" if abs(c.speed * 100 - round(c.speed * 100)) < 1e-6 else f"{c.speed:.3f}×"))  # t169u
                ok = _target_ok()
                lock_chk.state(["!disabled"] if ok else ["disabled"])
                fit_btn.state(["!disabled"] if ok else ["disabled"])
                seg = max(0.0, c.end - c.start)
                out_dur = seg / max(0.01, c.speed)
                spd_note = f"  → 输出 {_fmt_time(out_dur)}（×{c.speed:g}）" if abs(c.speed - 1.0) > 0.001 else ""
                head = video_at[0] if split_av and focus[0] == "audio" else current_t[0]
                time_lbl.config(
                    text=f"{os.path.basename(c.path)}  ·  {_fmt_time(head)} / {_fmt_time(c.duration)}  ({c.fps:.2f} fps)"
                )
                sel_dur_lbl.config(
                    text=f"选中时长: {_fmt_time(seg)} / 全长 {_fmt_time(c.duration)}{spd_note}"
                )
            _draw_timeline()
            _draw_audio_bar()
            _refresh_mix_span()
        finally:
            syncing_ui[0] = False

    def _target_ok() -> bool:
        return target_len > 0.05 and (not dest_options or dest_var.get() == "clip")

    def _lock_on() -> bool:
        return _target_ok() and bool(lock_len_var.get())

    def _lock_cap(c) -> float:
        # 输出时长 = 源区间 / 速度，所以源区间上限 = target * speed。
        return target_len * max(0.01, c.speed)

    def _apply_lock(c, keep: str = "start") -> None:
        if c is None or getattr(c, "is_audio", False) or not _lock_on():
            return
        cap = _lock_cap(c)
        if c.end - c.start <= cap + 1e-6:
            return
        if keep == "end":
            c.start = _snap_time(max(0.0, c.end - cap), c)
        else:
            c.end = _snap_time(min(c.duration, c.start + cap), c)

    def _on_lock_toggle() -> None:
        c = _ui_clip()
        if c is None or not _lock_on():
            _apply_ui()
            return
        cap = _lock_cap(c)
        st = c.start
        if st + cap > c.duration:
            st = max(0.0, c.duration - cap)
        c.start = _snap_time(st, c)
        c.end = _snap_time(min(c.duration, c.start + cap), c)
        if c.end < c.start + _PREVIEW_MIN_CLIP_SEC:
            c.end = _snap_time(min(c.duration, c.start + _PREVIEW_MIN_CLIP_SEC), c)
        _apply_ui()

    def _set_speed(c, new_speed: float) -> None:
        """t106u: 区间(源视频上的起止)是用户定的,变速只改输出时长(= 区间 / 速度)。
        只有「锁定为本场长度」勾上时,才按 本场长度 x 速度 重算终点。
        速度离开 1.0 且声音是「配声」时,自动改成「原声」。"""
        if abs(new_speed - 1.0) > 0.001 and radio_holder[0] and radio_var.get() == "replace_speed":
            radio_var.set("keep")
        c.speed = new_speed
        if _lock_on():
            end = c.start + target_len * max(0.01, new_speed)
            c.end = _snap_time(min(c.duration, max(c.start + _PREVIEW_MIN_CLIP_SEC, end)), c)
        _apply_ui()

    def _fit_speed_to_target() -> None:
        c = _ui_clip()
        if c is None or not _target_ok():
            return
        seg = max(_PREVIEW_MIN_CLIP_SEC, c.end - c.start)
        spd = seg / target_len
        lo, hi = 0.5, 2.0
        if spd < lo or spd > hi:
            messagebox.showinfo(
                "调速度",
                f"要把 {_fmt_time(seg)} 配成 {_fmt_time(target_len)} 需要 {spd:.2f}x，超出 {lo}–{hi}x，已按边界设置。",
                parent=dlg,
            )
        c.speed = round(max(lo, min(hi, spd)), 3)
        _apply_ui()

    def _speed_up() -> None:
        c = _ui_clip()
        if c is None:
            return
        # t151u: 吸到 0.05 一档（「调速度配满本场」算出的 0.736 之类先吸回档上）
        _set_speed(c, round(min(_PREVIEW_SPEED_MAX, math.floor(c.speed / _PREVIEW_SPEED_STEP + 1e-6) * _PREVIEW_SPEED_STEP
                                + _PREVIEW_SPEED_STEP), 2))

    def _speed_down() -> None:
        c = _ui_clip()
        if c is None:
            return
        _set_speed(c, round(max(_PREVIEW_SPEED_MIN, math.ceil(c.speed / _PREVIEW_SPEED_STEP - 1e-6) * _PREVIEW_SPEED_STEP
                                - _PREVIEW_SPEED_STEP), 2))

    def _auto_speed(c) -> None:
        """t151u: 生成时按语速档 s 说快了的视频：选中时自动把区间速度设成 s，放慢回正常语速（输出 = 区间 / s）。"""
        if c is None or not callable(speed_for_file):
            return
        try:
            s = speed_for_file(c.path)
        except Exception:  # noqa: BLE001
            s = None
        if s and abs(float(s) - 1.0) > 0.001 and abs(float(s) - c.speed) > 0.001:
            print(f"🎚️ 导入视频：{os.path.basename(c.path)} 生成时说快了（语速档 {float(s):g}），区间速度自动设为 {float(s):g}")
            _set_speed(c, float(s))

    def _time_to_x(t: float, c=None, canvas=None) -> float:
        c = _ui_clip() if c is None else c
        canvas = timeline if canvas is None else canvas
        w = max(canvas.winfo_width(), 200)
        if c is None or c.duration <= 0:
            return 2.0
        return 2 + (t / c.duration) * (w - 4)

    def _x_to_time(x: float, c=None, canvas=None) -> float:
        c = _ui_clip() if c is None else c
        canvas = timeline if canvas is None else canvas
        w = max(canvas.winfo_width(), 200)
        frac = max(0.0, min(1.0, (x - 2) / max(1, w - 4)))
        if c is None:
            return 0.0
        return _snap_time(frac * c.duration, c)

    def _draw_timeline() -> None:
        c = _ui_clip()
        timeline.delete("all")
        w = max(timeline.winfo_width(), 200)
        timeline.create_rectangle(2, 18, w - 2, 34, fill="#c8c8c8", outline="#999")
        if c is None or c.duration <= 0:
            return
        x0, x1 = _time_to_x(c.start, c, timeline), _time_to_x(c.end, c, timeline)
        timeline.create_rectangle(x0, 14, x1, 38, fill="#4a9fd8", outline="#2a6fa0", width=2)
        for x, tag in ((x0, "起点"), (x1, "终点")):
            timeline.create_rectangle(
                x - _PREVIEW_HANDLE_PX, 10, x + _PREVIEW_HANDLE_PX, 42, fill="#2a6fa0", outline="#1a4f70",
            )
            timeline.create_text(x, 48, text=tag, fill="#333", font=("Arial", 8))
        head = video_at[0] if split_av and focus[0] == "audio" else current_t[0]
        if head > 0 or (playing[0] and focus[0] != "audio"):
            xp = _time_to_x(head, c, timeline)
            timeline.create_line(xp, 8, xp, 44, fill="#e03030", width=2)
        _draw_audio_bar()

    def _draw_audio_bar() -> None:
        if audio_timeline is None:
            return
        ac = audio_state.get("clip")
        audio_timeline.delete("all")
        w = max(audio_timeline.winfo_width(), 200)
        audio_timeline.create_rectangle(2, 12, w - 2, 28, fill="#c8c8c8", outline="#999")
        if ac is None or ac.duration <= 0:
            if audio_time_lbl is not None:
                audio_time_lbl.config(text="还没有选择音频")
            return
        x0, x1 = _time_to_x(ac.start, ac, audio_timeline), _time_to_x(ac.end, ac, audio_timeline)
        audio_timeline.create_rectangle(x0, 8, x1, 32, fill="#4a9fd8", outline="#2a6fa0", width=2)
        for x in (x0, x1):
            audio_timeline.create_rectangle(
                x - _PREVIEW_HANDLE_PX, 6, x + _PREVIEW_HANDLE_PX, 34, fill="#2a6fa0", outline="#1a4f70",
            )
        head = current_t[0] if focus[0] == "audio" else audio_at[0]
        if head > 0 or (playing[0] and focus[0] == "audio"):
            xp = _time_to_x(head, ac, audio_timeline)
            audio_timeline.create_line(xp, 4, xp, 36, fill="#e03030", width=2)
        if audio_time_lbl is not None:
            seg = max(0.0, ac.end - ac.start)
            audio_time_lbl.config(
                text=f"{os.path.basename(ac.path)}  ·  {_fmt_time(head)} / {_fmt_time(ac.duration)}  ·  选中 {_fmt_time(seg)}"
            )

    def _show_frame(t: float) -> None:
        c = _c()
        if c is None:
            return
        t = _snap_time(t, c)
        current_t[0] = t
        if getattr(c, "is_audio", False):
            audio_at[0] = t
            _draw_audio_bar()
            return
        if split_av:
            video_at[0] = t
        cap = cv2.VideoCapture(c.path)
        if not cap.isOpened():
            return
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(t * c.fps)))
        ret, frame = cap.read()
        cap.release()
        if not ret:
            return
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        pil = Image.fromarray(rgb)
        cw = max(preview_canvas.winfo_width(), 360)
        ch = max(preview_canvas.winfo_height(), 200)
        pil.thumbnail((cw - 8, ch - 8), Image.Resampling.LANCZOS)
        photo[0] = ImageTk.PhotoImage(pil)
        preview_canvas.delete("all")
        preview_canvas.create_image(cw // 2, ch // 2, anchor=tk.CENTER, image=photo[0])
        _apply_ui()

    def _init_pygame() -> None:
        if not pygame or pygame_ok[0]:
            return
        try:
            pygame.mixer.init(frequency=44100, buffer=512)
            pygame_ok[0] = True
        except Exception:
            pygame_ok[0] = False

    def _stop_preview_audio() -> None:
        preview_audio_job[0] += 1
        if pygame_ok[0] and pygame:
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass
        wav = preview_wav[0]
        if wav and os.path.isfile(wav):
            try:
                os.remove(wav)
            except OSError:
                pass
        preview_wav[0] = None

    def _start_preview_audio(
        start_t: float, stop_t: float, speed: float, volume: float, *, on_ready=None,
    ) -> None:
        """后台生成试听 wav；完成后加载播放，并可选回调（用于同步启动视频时钟）。"""
        _stop_preview_audio()
        if not pygame or not _ffprobe_video_has_audio(_c().path):
            if callable(on_ready):
                try:
                    on_ready()
                except Exception:
                    pass
            return
        job = preview_audio_job[0]
        c = _c()
        spd = max(0.01, float(speed or 1.0))
        vol = float(volume or 1.0)

        def worker():
            wav = _build_preview_segment_wav(c.path, start_t, stop_t, spd, vol)

            def apply():
                if job != preview_audio_job[0] or not dlg.winfo_exists():
                    if wav and os.path.isfile(wav):
                        try:
                            os.remove(wav)
                        except OSError:
                            pass
                    return
                if not wav:
                    if callable(on_ready):
                        try:
                            on_ready()
                        except Exception:
                            pass
                    return
                preview_wav[0] = wav
                _init_pygame()
                if pygame_ok[0] and pygame:
                    try:
                        pygame.mixer.music.load(wav)
                        pygame.mixer.music.play()
                    except Exception:
                        pass
                if callable(on_ready):
                    try:
                        on_ready()
                    except Exception:
                        pass

            try:
                dlg.after(0, apply)
            except tk.TclError:
                if wav and os.path.isfile(wav):
                    try:
                        os.remove(wav)
                    except OSError:
                        pass

        threading.Thread(target=worker, daemon=True).start()

    def _stop_play(release_cap: bool = True) -> None:
        if focus[0] == "video":
            video_at[0] = current_t[0]
        elif focus[0] == "audio":
            audio_at[0] = current_t[0]
        playing[0] = False
        play_range_only[0] = False
        if after_id[0]:
            try:
                dlg.after_cancel(after_id[0])
            except tk.TclError:
                pass
            after_id[0] = None
        _stop_preview_audio()
        if release_cap and video_cap[0]:
            try:
                video_cap[0].release()
            except Exception:
                pass
            video_cap[0] = None
        _draw_timeline()

    def _open_cap() -> bool:
        if video_cap[0]:
            try:
                video_cap[0].release()
            except Exception:
                pass
        video_cap[0] = cv2.VideoCapture(_c().path)
        return bool(video_cap[0] and video_cap[0].isOpened())

    def _start_play(*, range_only: bool) -> None:
        _save_trim()
        c = _c()
        if c is None:
            messagebox.showwarning("预览", "请先在列表里选一个文件。", parent=dlg)
            return
        if range_only:
            start_t, stop_t, spd = c.start, c.end, max(0.01, float(c.speed))
        else:
            start_t = max(c.start, min(current_t[0], c.end - (1.0 / c.fps)))
            stop_t, spd = c.end, 1.0
        start_t, stop_t = _snap_time(start_t, c), _snap_time(stop_t, c)
        if start_t >= stop_t - (1.0 / c.fps):
            messagebox.showwarning("预览", "选中区间过短。", parent=dlg)
            return
        _stop_play()
        if not getattr(c, "is_audio", False):
            if not _open_cap():
                return
        play_range_only[0] = range_only
        play_media_start[0] = start_t
        play_media_stop[0] = stop_t
        play_speed[0] = spd
        play_wall_start[0] = time.perf_counter()
        ret = False
        if video_cap[0]:
            video_cap[0].set(cv2.CAP_PROP_POS_FRAMES, int(round(start_t * c.fps)))
            ret, frame = video_cap[0].read()
        else:
            _show_frame(start_t)
        if ret:
            current_t[0] = start_t
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            pil = Image.fromarray(rgb)
            cw = max(preview_canvas.winfo_width(), 360)
            ch = max(preview_canvas.winfo_height(), 200)
            pil.thumbnail((cw - 8, ch - 8), Image.Resampling.LANCZOS)
            photo[0] = ImageTk.PhotoImage(pil)
            preview_canvas.delete("all")
            preview_canvas.create_image(cw // 2, ch // 2, anchor=tk.CENTER, image=photo[0])
        vol = snap_volume(volume_var.get())
        playing[0] = True

        def _begin_playback_clock():
            play_wall_start[0] = time.perf_counter()
            if video_cap[0] and video_cap[0].isOpened():
                video_cap[0].set(cv2.CAP_PROP_POS_FRAMES, int(round(start_t * c.fps)))
            _play_tick()

        _start_preview_audio(
            start_t, stop_t, spd if range_only else 1.0, vol, on_ready=_begin_playback_clock,
        )

    def _play_tick() -> None:
        if not playing[0] or not dlg.winfo_exists():
            return
        c = _c()
        spd = max(0.01, play_speed[0])
        elapsed = time.perf_counter() - play_wall_start[0]
        seg_wall = (play_media_stop[0] - play_media_start[0]) / spd
        target_t = play_media_start[0] + elapsed * spd
        stop_t = play_media_stop[0]

        if elapsed >= seg_wall - (0.5 / c.fps):
            current_t[0] = stop_t
            _draw_timeline()
            if play_range_only[0]:
                _stop_play()
                return
            play_wall_start[0] = time.perf_counter()
            play_media_start[0] = c.start
            target_t = c.start
            if video_cap[0]:
                video_cap[0].set(cv2.CAP_PROP_POS_FRAMES, int(round(c.start * c.fps)))
            vol = snap_volume(volume_var.get())
            _start_preview_audio(c.start, c.end, 1.0, vol)

        current_t[0] = min(target_t, stop_t) if play_range_only[0] else target_t
        _draw_timeline()

        if (
            play_range_only[0]
            and preview_wav[0]
            and pygame_ok[0]
            and pygame
            and _ffprobe_video_has_audio(c.path)
        ):
            try:
                if not pygame.mixer.music.get_busy() and elapsed > 0.15:
                    current_t[0] = stop_t
                    _draw_timeline()
                    _stop_play()
                    return
            except Exception:
                pass

        if video_cap[0] and video_cap[0].isOpened():
            target_frame = int(round(current_t[0] * c.fps))
            cur_frame = int(video_cap[0].get(cv2.CAP_PROP_POS_FRAMES))
            if target_frame > cur_frame:
                if target_frame - cur_frame > 2:
                    video_cap[0].set(cv2.CAP_PROP_POS_FRAMES, target_frame)
                ret, frame = video_cap[0].read()
                if ret:
                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    pil = Image.fromarray(rgb)
                    cw = max(preview_canvas.winfo_width(), 360)
                    ch = max(preview_canvas.winfo_height(), 200)
                    pil.thumbnail((cw - 8, ch - 8), Image.Resampling.LANCZOS)
                    photo[0] = ImageTk.PhotoImage(pil)
                    preview_canvas.delete("all")
                    preview_canvas.create_image(cw // 2, ch // 2, anchor=tk.CENTER, image=photo[0])

        after_id[0] = dlg.after(15, _play_tick)

    def _on_volume_change() -> None:
        v = snap_volume(volume_var.get())
        volume_var.set(v)
        vol_lbl.config(text=f"{v:.1f}×")
        if playing[0]:
            c = _c()
            _start_preview_audio(play_media_start[0], play_media_stop[0], play_speed[0], v)

    def _on_tl_press(event) -> None:
        _save_trim()
        if split_av:
            focus[0] = "video"
            _stop_play()
        c = _ui_clip()
        if c is None:
            return
        x0, x1 = _time_to_x(c.start, c, timeline), _time_to_x(c.end, c, timeline)
        x = event.x
        if abs(x - x0) <= _PREVIEW_HANDLE_PX:
            tl_drag[0] = "start"
        elif abs(x - x1) <= _PREVIEW_HANDLE_PX:
            tl_drag[0] = "end"
        else:
            tl_drag[0] = "scrub"
        _on_tl_drag(event)

    def _on_tl_drag(event) -> None:
        c = _ui_clip()
        if c is None:
            return
        t = _x_to_time(event.x, c, timeline)
        if tl_drag[0] == "start":
            c.start = _snap_time(min(t, c.end - _PREVIEW_MIN_CLIP_SEC), c)
            _apply_lock(c, keep="start")
        elif tl_drag[0] == "end":
            c.end = _snap_time(max(t, c.start + _PREVIEW_MIN_CLIP_SEC), c)
            _apply_lock(c, keep="end")
        elif tl_drag[0] == "scrub":
            current_t[0] = t
            video_at[0] = t
            focus[0] = "video"
            _show_frame(t)
            _refresh_mix_span()
            return
        _apply_ui()

    def _on_tl_release(_e) -> None:
        tl_drag[0] = None

    timeline.bind("<Configure>", lambda _e: _draw_timeline())
    timeline.bind("<ButtonPress-1>", _on_tl_press)
    timeline.bind("<B1-Motion>", _on_tl_drag)
    timeline.bind("<ButtonRelease-1>", _on_tl_release)

    def _on_audio_press(event) -> None:
        ac = audio_state.get("clip")
        if ac is None or audio_timeline is None:
            return
        _stop_play()
        focus[0] = "audio"
        x0 = _time_to_x(ac.start, ac, audio_timeline)
        x1 = _time_to_x(ac.end, ac, audio_timeline)
        if abs(event.x - x0) <= _PREVIEW_HANDLE_PX:
            audio_drag[0] = "start"
        elif abs(event.x - x1) <= _PREVIEW_HANDLE_PX:
            audio_drag[0] = "end"
        else:
            audio_drag[0] = "scrub"
        _on_audio_drag(event)

    def _on_audio_drag(event) -> None:
        ac = audio_state.get("clip")
        if ac is None or audio_timeline is None:
            return
        t = _x_to_time(event.x, ac, audio_timeline)
        if audio_drag[0] == "start":
            ac.start = _snap_time(min(t, ac.end - _PREVIEW_MIN_CLIP_SEC), ac)
        elif audio_drag[0] == "end":
            ac.end = _snap_time(max(t, ac.start + _PREVIEW_MIN_CLIP_SEC), ac)
        elif audio_drag[0] == "scrub":
            audio_at[0] = t
            current_t[0] = t
            focus[0] = "audio"
            _draw_audio_bar()
            _refresh_mix_span()
            return
        _draw_audio_bar()
        _refresh_mix_span()

    def _on_audio_release(_e) -> None:
        audio_drag[0] = None

    if audio_timeline is not None:
        audio_timeline.bind("<Configure>", lambda _e: _draw_audio_bar())
        audio_timeline.bind("<ButtonPress-1>", _on_audio_press)
        audio_timeline.bind("<B1-Motion>", _on_audio_drag)
        audio_timeline.bind("<ButtonRelease-1>", _on_audio_release)

        def _on_audio_double(_e) -> None:
            ac = audio_state.get("clip")
            if ac is None:
                return
            _stop_play()
            focus[0] = "audio"
            current_t[0] = ac.start
            audio_at[0] = ac.start
            _start_play(range_only=True)

        audio_timeline.bind("<Double-Button-1>", _on_audio_double)

    def _on_preview_click(_e) -> None:
        if click_after_id[0]:
            try:
                dlg.after_cancel(click_after_id[0])
            except tk.TclError:
                pass
        click_after_id[0] = dlg.after(280, _toggle_play)

    def _toggle_play() -> None:
        click_after_id[0] = None
        if split_av and focus[0] != "video":
            focus[0] = "video"
            current_t[0] = video_at[0]
        if playing[0]:
            _stop_play()
        else:
            _start_play(range_only=False)

    def _on_preview_double(_e) -> None:
        if click_after_id[0]:
            try:
                dlg.after_cancel(click_after_id[0])
            except tk.TclError:
                pass
            click_after_id[0] = None
        _stop_play()
        _start_play(range_only=True)

    preview_canvas.bind("<Button-1>", _on_preview_click)
    preview_canvas.bind("<Double-Button-1>", _on_preview_double)

    def _sync_mix_btn() -> None:
        if mix_btn is None:
            return
        if audio_state.get("clip") is None:
            mix_btn.config(state=tk.DISABLED, text="套用这段音频")
        elif audio_state.get("armed"):
            mix_btn.config(state=tk.NORMAL, text="已套用这段音频")
        else:
            mix_btn.config(state=tk.NORMAL, text="套用这段音频")

    def _set_enabled(widget, enabled: bool) -> None:
        try:
            widget.state(["!disabled"] if enabled else ["disabled"])
        except (tk.TclError, AttributeError):
            widget.config(state=tk.NORMAL if enabled else tk.DISABLED)

    def _sync_audio_edit() -> None:
        _sync_audio_fade_gate()
        if not audio_edit or len(audio_edit_widgets) < 11:
            return
        has = audio_state.get("clip") is not None
        mixing = has and audio_use_var.get() == "mix"
        replacing = audio_use_var.get() == "replace"
        ratio_name.config(text="音量" if replacing else "混音比例")
        if replacing:
            ratio_scale.configure(from_=0.1, to=1.0)
            if float(mix_ratio_var.get()) < 0.1:
                mix_ratio_var.set(0.1)
        else:
            ratio_scale.configure(from_=0.0, to=1.0)
        _on_mix_ratio()
        for index, widget in enumerate(audio_edit_widgets):
            if index < 2:
                _set_enabled(widget, has)
            elif index == 6:
                _set_enabled(widget, has and bool(fade_in_on.get()))
            elif index == 9:
                _set_enabled(widget, has and bool(fade_out_on.get()))
            else:
                _set_enabled(widget, has)
        for widget in span_widgets:
            if widget is span_widgets[1]:
                widget.config(state="readonly" if mixing else "disabled")
            else:
                _set_enabled(widget, mixing)

    def _mix_start_in_output(video) -> float:
        spd = max(float(video.speed or 1.0), 0.1)
        span = max(0.0, float(video.end) - float(video.start))
        t = min(max(float(video_at[0]), float(video.start)), float(video.end))
        return max(0.0, min((t - float(video.start)) / spd, span / spd))

    def _mix_reach_count() -> int:
        video = clip[0]
        ac = audio_state.get("clip")
        if video is None or ac is None:
            return 1
        spd = max(float(video.speed or 1.0), 0.1)
        video_len = max(0.05, (video.end - video.start) / spd)
        room = max(0.0, video_len - _mix_start_in_output(video))
        audio_len = max(0.0, (ac.end - ac.start) / max(float(ac.speed or 1.0), 0.1))
        remaining = audio_len if room <= 0.05 else audio_len - room
        if remaining <= 0.05:
            return 1
        count = 1
        for dur in later_lengths:
            if remaining <= 0.05:
                break
            count += 1
            remaining -= dur
        return count

    def _refresh_mix_span() -> None:
        if not audio_edit or not span_widgets:
            return
        count = _mix_reach_count()
        combo = span_widgets[1]
        combo["values"] = tuple(str(i) for i in range(1, count + 1))
        try:
            current = int(mix_span_var.get() or "1")
        except ValueError:
            current = 1
        if current < 1 or current > count:
            mix_span_var.set(str(min(max(current, 1), count)))
        hint = span_widgets[2]
        if count <= 1:
            hint.config(text="从播放停住的位置算，这段音频只够这一场")
        else:
            hint.config(text=f"从播放停住的位置算，最多跨 {count} 场")

    def _arm_audio_mix() -> None:
        if audio_state.get("clip") is None:
            return
        _save_trim()
        audio_state["armed"] = True
        _sync_mix_btn()

    if mix_btn is not None:
        mix_btn.config(command=_arm_audio_mix)

    def _load_file(fn: str) -> None:
        _save_trim()
        _stop_play()
        focus[0] = "video"
        full = os.path.normpath(os.path.join(folder_box[0], fn))
        sel_fn[0] = fn
        if clip[0] is None or os.path.normpath(clip[0].path) != full:
            clip[0] = _ClipTrim(full)
            if _lock_on():
                _on_lock_toggle()
            video_at[0] = clip[0].start
            _auto_speed(clip[0])  # t151u
        current_t[0] = video_at[0]
        _apply_ui()
        _show_frame(current_t[0])

    def _load_audio(fn: str) -> None:
        _save_trim()
        _stop_play()
        focus[0] = "audio"
        full = os.path.normpath(os.path.join(audio_folder_box[0], fn))
        prev = audio_state.get("clip")
        if prev is None or os.path.normpath(prev.path) != full:
            audio_state["clip"] = _ClipTrim(full)
        audio_state["armed"] = True
        audio_state["fn"] = fn
        audio_at[0] = audio_state["clip"].start
        if not split_av:
            current_t[0] = audio_state["clip"].start
        _sync_mix_btn()
        _sync_audio_edit()
        _apply_ui()
        if not split_av:
            _show_frame(audio_state["clip"].start)

    def _on_list_select(_e=None) -> None:
        sel = listbox.curselection()
        if not sel:
            return
        fn = choices[sel[0]]
        if fn != sel_fn[0] or focus[0] != "video":
            _load_file(fn)

    listbox.bind("<<ListboxSelect>>", _on_list_select)

    def _apply_audio_source() -> None:
        if not audio_sources or audio_listbox is None:
            return
        spec = next(item for item in audio_sources if item["key"] == audio_source_var.get())
        _stop_play()
        audio_folder_box[0] = spec["folder"]
        audio_choices.clear()
        audio_choices.extend(spec.get("choices") or [])
        audio_listbox.delete(0, tk.END)
        for name in audio_choices:
            audio_listbox.insert(tk.END, name)
        audio_where.config(
            text=f"{audio_folder_box[0]}（{len(audio_choices)} 个）" if audio_folder_box[0] else "没有音频目录"
        )
        audio_state["clip"] = None
        audio_state["fn"] = ""
        audio_state["armed"] = False
        _sync_mix_btn()
        _sync_audio_edit()
        if focus[0] == "audio":
            focus[0] = "video"
            if clip[0] is not None:
                _show_frame(clip[0].start)

    def _on_audio_select(_e=None) -> None:
        if audio_listbox is None:
            return
        sel = audio_listbox.curselection()
        if not sel:
            return
        fn = audio_choices[sel[0]]
        if fn != audio_state.get("fn") or focus[0] != "audio":
            _load_audio(fn)

    if audio_listbox is not None:
        audio_listbox.bind("<<ListboxSelect>>", _on_audio_select)
        if len([item for item in (audio_sources or []) if item.get("folder")]) > 1:
            audio_source_var.trace_add("write", lambda *_a: _apply_audio_source())

    def _clear_audio() -> None:
        audio_state["clip"] = None
        audio_state["fn"] = ""
        audio_state["armed"] = False
        if audio_listbox is not None:
            audio_listbox.selection_clear(0, tk.END)
        _sync_mix_btn()
        _sync_audio_edit()
        if focus[0] == "audio" and clip[0] is not None:
            focus[0] = "video"
            _show_frame(clip[0].start)

    if audio_edit:
        audio_use_var.trace_add("write", lambda *_a: _sync_audio_edit())
        _sync_audio_edit()

    def _clear_video() -> None:
        clip[0] = None
        sel_fn[0] = ""
        listbox.selection_clear(0, tk.END)
        ac = audio_state.get("clip")
        if ac is not None:
            focus[0] = "audio"
            _show_frame(ac.start)

    def _audio_changed(ac, vol: float) -> bool:
        trimmed = ac.start > 0.05 or ac.end < ac.duration - 0.05
        sped = abs(float(ac.speed) - 1.0) >= 0.05
        return trimmed or sped or abs(vol - 1.0) >= 0.001

    def _ask_plan(text: str, *, has_video: bool, has_audio: bool) -> str | None:
        choice = {"value": None}
        top = tk.Toplevel(dlg)
        top.title("确认")
        top.transient(dlg)
        top.resizable(False, False)
        top.withdraw()
        ttk.Label(top, text=text, justify=tk.LEFT, wraplength=420).pack(
            anchor=tk.W, padx=16, pady=(14, 10),
        )
        row = ttk.Frame(top)
        row.pack(fill=tk.X, padx=12, pady=(0, 12))

        def _pick(value: str | None) -> None:
            choice["value"] = value
            top.destroy()

        ttk.Button(row, text="就这样", command=lambda: _pick("go")).pack(side=tk.LEFT, padx=4)
        if has_audio:
            ttk.Button(row, text="去掉音频", command=lambda: _pick("drop_audio")).pack(side=tk.LEFT, padx=4)
        if has_video and has_audio:
            ttk.Button(row, text="去掉视频", command=lambda: _pick("drop_video")).pack(side=tk.LEFT, padx=4)
        ttk.Button(row, text="返回", command=lambda: _pick(None)).pack(side=tk.LEFT, padx=4)
        top.protocol("WM_DELETE_WINDOW", lambda: _pick(None))
        top.update_idletasks()
        tw = max(top.winfo_reqwidth(), top.winfo_width())
        th = max(top.winfo_reqheight(), top.winfo_height())
        anchor = confirm_anchor[0]
        if anchor is not None:
            try:
                anchor.update_idletasks()
                ax = anchor.winfo_rootx()
                ay = anchor.winfo_rooty()
                aw = anchor.winfo_width()
            except tk.TclError:
                ax = ay = aw = 0
                anchor = None
        if anchor is None:
            ax = dlg.winfo_rootx() + dlg.winfo_width() - 80
            ay = dlg.winfo_rooty() + dlg.winfo_height() - 36
            aw = 72
        x = ax + aw - tw
        y = ay - th - 6
        sw = top.winfo_screenwidth()
        sh = top.winfo_screenheight()
        x = max(0, min(x, sw - tw))
        y = max(0, min(y, sh - th))
        top.geometry(f"+{int(x)}+{int(y)}")
        top.deiconify()
        top.grab_set()
        dlg.wait_window(top)
        return choice["value"]

    def _stretch_scene_audio() -> None:
        """留下选中的这段画面，把这一场原来的音频整段配上去，画面撑到和音频一样长。"""
        c = clip[0]
        if c is None:
            messagebox.showwarning("撑长配原声", "先选一段视频。", parent=dlg)
            return
        secs = 0.0
        if callable(scene_audio_seconds):
            try:
                secs = float(scene_audio_seconds() or 0.0)
            except Exception:  # noqa: BLE001
                secs = 0.0
        if secs <= 0.05:
            messagebox.showwarning(
                "撑长配原声", "这一场还没有原来的音频，没法把画面撑到它上面。", parent=dlg,
            )
            return
        c.speed = 1.0
        if radio_holder[0]:
            radio_var.set("replace_speed")
        _apply_ui()
        action = None
        for value, _label in (confirm_holder[0] or []):
            if value == "replace":
                action = "replace"
                break
        _on_confirm(action, stretch_scene_audio=True)

    def _on_confirm(action: str | None = None, stretch_scene_audio: bool = False) -> None:
        _save_trim()
        vol = snap_volume(volume_var.get())
        c = clip[0]
        ac = audio_state.get("clip") if audio_state.get("armed") else None
        if c is None and ac is None:
            messagebox.showwarning("导入", "先选一段视频或音频。", parent=dlg)
            return
        if ac is not None and ac.end <= ac.start + 0.05:
            messagebox.showerror("区间无效", "音频的结束时间必须大于开始时间。", parent=dlg)
            return
        if c is not None and (ac is None or audio_edit) and c.end <= c.start + (1.0 / c.fps):
            messagebox.showerror("区间无效", "结束时间必须大于开始时间。", parent=dlg)
            return
        audio_secs = 0.0
        if stretch_scene_audio and c is not None:
            ac = None
            c.speed = 1.0
            if callable(scene_audio_seconds):
                try:
                    audio_secs = float(scene_audio_seconds() or 0.0)
                except Exception:  # noqa: BLE001
                    audio_secs = 0.0
        vol_line = "音量是 1 倍，不改大小。" if abs(vol - 1.0) < 0.001 else f"音量调到 {vol:.1f} 倍。"
        dest_name = {
            "clip": "Clip",
            "narration": "旁白",
            "zero": "Zero 整集",
            "zero_episode": "Zero 整集",
            "zero_scene": "Zero 本场",
        }.get(
            dest_var.get() if dest_options else "", "当前片段",
        )

        def _fade_seconds(flag, var) -> float:
            if not flag.get():
                return 0.0
            try:
                return max(0.0, float(var.get()))
            except (tk.TclError, ValueError, TypeError):
                return 0.0

        def _video_fade_amounts() -> tuple[float, float]:
            fi = min(3.0, _fade_seconds(video_fade_in_on, video_fade_in_sec))
            fo = min(3.0, _fade_seconds(video_fade_out_on, video_fade_out_sec))
            # 不超过选中输出时长的一半，避免淡入淡出重叠过头
            if c is not None:
                out_len = max(0.0, (c.end - c.start) / max(float(c.speed or 1.0), 0.1))
                if out_len > 0.05:
                    half = out_len / 2.0
                    fi = min(fi, half)
                    fo = min(fo, half)
            return fi, fo

        if audio_edit and c is not None and ac is not None and audio_use_var.get() == "mix":
            fade_in = _fade_seconds(fade_in_on, fade_in_sec)
            fade_out = _fade_seconds(fade_out_on, fade_out_sec)
            fade_in_line = f"开头渐强 {fade_in:.1f} 秒" if fade_in > 0 else "开头不渐强"
            fade_out_line = f"结尾渐弱 {fade_out:.1f} 秒" if fade_out > 0 else "结尾不渐弱"
            video_len = max(0.0, (c.end - c.start) / max(float(c.speed or 1.0), 0.1))
            mix_at = _mix_start_in_output(c)
            room = max(0.0, video_len - mix_at)
            audio_len = max(0.0, (ac.end - ac.start) / max(float(ac.speed or 1.0), 0.1))
            if audio_len > room + 0.05:
                cut_line = "这段音频比这一场剩下的时间长，会在这一场结束前裁断，再做渐强渐弱。"
            else:
                cut_line = "渐强在混入的开头，渐弱在这段音频自己的结尾。"
            try:
                span_n = max(1, int(mix_span_var.get() or "1"))
            except ValueError:
                span_n = 1
            if span_n > 1:
                cut_line = (
                    f"从播放停住的位置起，一共混进 {span_n} 场。"
                    "超出最后一场的部分会在那场结束前裁断。"
                    "渐强在混入的开头，渐弱在裁完或音频结束的地方。"
                    "每一场都可以用时钟退回。"
                )
            plan = (
                f"你在编辑这段视频，并选了音频。只混进 Clip。\n"
                f"视频先按 {c.start:.1f}–{c.end:.1f} 秒、速度 {c.speed:g} 裁好。\n"
                f"从播放停住的 {mix_at:.1f} 秒开始混。\n"
                f"音频：{audio_state.get('fn') or ''}，{ac.start:.1f}–{ac.end:.1f} 秒，速度 {ac.speed:g}。\n"
                f"做法：把这段音频混进 Clip 现有的声音，混音比例 {float(mix_ratio_var.get()) * 100:.0f}%。\n"
                f"{fade_in_line}，{fade_out_line}。{cut_line}"
            )
        elif audio_edit and c is not None and ac is not None:
            audio_len = max(0.0, (ac.end - ac.start) / max(float(ac.speed or 1.0), 0.1))
            level = max(0.1, min(1.0, float(mix_ratio_var.get())))
            fade_in = _fade_seconds(fade_in_on, fade_in_sec)
            fade_out = _fade_seconds(fade_out_on, fade_out_sec)
            fade_in_line = f"开头渐强 {fade_in:.1f} 秒" if fade_in > 0 else "开头不渐强"
            fade_out_line = f"结尾渐弱 {fade_out:.1f} 秒" if fade_out > 0 else "结尾不渐弱"
            plan = (
                f"你在编辑这段视频，并选了音频。\n"
                f"画面还是这一段：{sel_fn[0]}，{c.start:.1f}–{c.end:.1f} 秒，不换别的视频。\n"
                f"音频：{audio_state.get('fn') or ''}，{ac.start:.1f}–{ac.end:.1f} 秒，速度 {ac.speed:g}，"
                f"处理后大约 {audio_len:.1f} 秒。音量 {level * 100:.0f}%。\n"
                f"{fade_in_line}，{fade_out_line}。\n"
                f"做法：先按音量和渐强渐弱处理好这段音频，再换掉原来的声音。"
                f"视频加快或放慢，让画面长度和这段音频一样。"
            )
        elif c is not None and ac is not None:
            plan = (
                f"你选了视频，也选了音频。\n"
                f"视频：{sel_fn[0]}\n"
                f"音频：{audio_state.get('fn') or ''}\n"
                f"做法：用这段音频换掉视频里的声音，视频长度改成和音频处理后一样，"
                f"再替换到 {dest_name}。\n"
                f"音频 {ac.start:.1f}–{ac.end:.1f} 秒，速度 {ac.speed:g}。{vol_line}"
            )
        elif ac is not None:
            if _audio_changed(ac, vol):
                plan = (
                    f"你只选了音频，没有视频。\n"
                    f"音频：{audio_state.get('fn') or ''}\n"
                    f"做法：只把这段音频处理好后拷进项目，文件名是原来的名字加上 -1、-2。不替换画面。\n"
                    f"区间 {ac.start:.1f}–{ac.end:.1f} 秒，速度 {ac.speed:g}。{vol_line}"
                )
            else:
                plan = (
                    f"你只选了音频，没有视频。\n"
                    f"音频：{audio_state.get('fn') or ''}\n"
                    f"做法：只把这段音频原样拷进项目，文件名是原来的名字加上 -1、-2。不裁剪，不改音量，不替换画面。"
                )
        else:
            sound_mode = "replace_speed" if stretch_scene_audio else (radio_var.get() if radio_holder[0] else "")
            if stretch_scene_audio:
                heard = f"（大约 {_fmt_time(audio_secs)}）" if audio_secs > 0.05 else ""
                how = (
                    f"做法：留下你选的这段画面，把这一场原来的音频整段配上去{heard}。"
                    "画面按这段音频撑长或缩短，声音用原来的，不留视频里的声音。"
                )
            elif sound_mode == "overlay":
                how = (
                    f"做法：把这段视频的声音按 {int(mix_level_var.get())}% 混进 {dest_name} 现有的声音（现有的保持 100%）。"
                    f"画面换成这段视频，从头按原速播放；比现有的长就裁掉多出来的，"
                    f"比现有的短就用最后一帧定格到结束。"
                )
            elif sound_mode == "replace_speed":
                how = (
                    f"做法：用这段视频替换 {dest_name} 的画面，但声音保留现有的，"
                    f"视频会伸缩到和现有声音一样长。"
                )
            elif sound_mode == "keep":
                how = f"做法：用这段视频的画面和它自带的声音，替换 {dest_name} 上现有的画面和声音。"
            else:
                how = f"做法：用这段视频替换 {dest_name} 上现有的画面和声音。"
            plan = (
                f"你只选了视频，没有另外的音频。\n"
                f"视频：{sel_fn[0]}\n"
                f"{how}\n"
                f"区间 {c.start:.1f}–{c.end:.1f} 秒，速度 {c.speed:g}。{vol_line}"
            )
        decided = _ask_plan(
            plan,
            has_video=c is not None and not audio_edit,
            has_audio=ac is not None,
        )
        if decided == "drop_audio":
            _clear_audio()
            return
        if decided == "drop_video":
            _clear_video()
            return
        if decided != "go":
            return
        if ac is not None and c is None:
            result[0] = {
                "audio_only": True,
                "filename": "",
                "mp4": "",
                "wav": "",
                "action": action,
                "radio": "",
                "source": "",
                "dest": "",
                "audio": {
                    "path": ac.path,
                    "source": audio_source_var.get() if audio_sources else "",
                    "start": ac.start,
                    "end": ac.end,
                    "speed": round(ac.speed, 1),
                    "volume": vol,
                    "duration": ac.duration,
                    "as_is": not _audio_changed(ac, vol),
                },
            }
            _close()
            return
        try:
            if audio_edit and ac is not None and audio_use_var.get() == "replace":
                # 替换：画面区间保持原速裁出来，长度交给后面按这段音频去加快或放慢。
                mp4_adj, wav_adj = build_adjusted_pair(
                    c.path, 1.0, start=c.start, end=c.end, speed=1.0,
                )
            elif audio_edit and ac is not None:
                mp4_adj, wav_adj = build_adjusted_pair(
                    c.path, vol, start=c.start, end=c.end, speed=round(c.speed, 3),
                )
            elif ac is not None:
                mp4_adj, wav_adj = build_adjusted_pair(
                    c.path, 1.0, start=0.0, end=c.duration, speed=1.0,
                )
            else:
                mp4_adj, wav_adj = build_adjusted_pair(
                    c.path, vol, start=c.start, end=c.end, speed=round(c.speed, 3),
                )
            if not mp4_adj:
                raise RuntimeError("生成本地临时音视频失败")
            picked = (sel_fn[0], mp4_adj, wav_adj)
        except TypeError:
            mp4_adj, wav_adj = build_adjusted_pair(c.path, vol)
            picked = (sel_fn[0], mp4_adj, wav_adj)
        except Exception as ex:
            messagebox.showerror("错误", str(ex), parent=dlg)
            return
        if action:
            picked = picked + (action,)
        if radio_holder[0]:
            picked = picked + (radio_var.get(),)
        if sources:
            picked = picked + (source_var.get(),)
        if audio_sources or dest_options:
            audio_payload = None
            if ac is not None:
                audio_payload = {
                    "path": ac.path,
                    "source": audio_source_var.get() if audio_sources else "",
                    "start": ac.start,
                    "end": ac.end,
                    "speed": round(ac.speed, 1),
                    "volume": vol,
                    "duration": ac.duration,
                }
                if audio_edit:
                    audio_payload["use"] = audio_use_var.get()
                    level = float(mix_ratio_var.get())
                    if audio_use_var.get() == "replace":
                        level = max(0.1, min(1.0, level))
                        audio_payload["volume"] = level
                    audio_payload["mix_ratio"] = level
                    audio_payload["fade_in"] = _fade_seconds(fade_in_on, fade_in_sec)
                    audio_payload["fade_out"] = _fade_seconds(fade_out_on, fade_out_sec)
                    try:
                        audio_payload["mix_scenes"] = max(1, int(mix_span_var.get() or "1"))
                    except ValueError:
                        audio_payload["mix_scenes"] = 1
                    audio_payload["mix_at"] = _mix_start_in_output(c) if c is not None else 0.0
            _vf_in, _vf_out = _video_fade_amounts()
            result[0] = {
                "filename": picked[0],
                "mp4": picked[1],
                "wav": picked[2],
                "action": action,
                "radio": "replace_speed" if stretch_scene_audio else (radio_var.get() if radio_holder[0] else ""),
                "mix_volume": max(10, min(100, int(mix_level_var.get()))) / 100.0,
                "source": source_var.get() if sources else "",
                "dest": dest_var.get() if dest_options else "",
                "audio": audio_payload,
                "video_fade_in": _vf_in,
                "video_fade_out": _vf_out,
                "audio_fade": (
                    bool(audio_fade_var.get())
                    and _audio_fade_allowed()
                    and (_vf_in > 0.01 or _vf_out > 0.01)
                ),
            }
        else:
            result[0] = picked
        _close()

    def _save_recording(notify: bool) -> None:
        chunks = rec["chunks"]
        rec["chunks"] = []
        rec_dlg = rec.get("dialog")
        rec["dialog"] = None
        if rec_dlg is not None:
            try:
                if rec_dlg.winfo_exists():
                    rec_dlg.destroy()
            except tk.TclError:
                pass
        if not chunks or np is None or sf is None:
            if notify:
                messagebox.showwarning("录音", "没有录到声音。", parent=dlg)
            return
        folder = rec.get("folder") or ""
        if not folder:
            if notify:
                messagebox.showwarning("录音", "当前没有音频文件夹。", parent=dlg)
            return
        os.makedirs(folder, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        name = f"rec_{stamp}.wav"
        path = os.path.join(folder, name)
        n = 2
        while os.path.exists(path):
            name = f"rec_{stamp}_{n}.wav"
            path = os.path.join(folder, name)
            n += 1
        try:
            audio_data = np.concatenate(chunks, axis=0)
            sf.write(path, audio_data, rec["rate"])
        except Exception as exc:
            if notify:
                messagebox.showerror("录音", f"保存失败: {exc}", parent=dlg)
            return
        norm_folder = os.path.normpath(folder)
        matched = None
        for item in audio_sources or []:
            if os.path.normpath(item.get("folder") or "") == norm_folder:
                names = item.setdefault("choices", [])
                if name not in names:
                    names.append(name)
                    names.sort()
                matched = item
        if (
            audio_listbox is not None
            and matched is not None
            and os.path.normpath(audio_folder_box[0] or "") == norm_folder
        ):
            audio_choices.clear()
            audio_choices.extend(matched.get("choices") or [])
            audio_listbox.delete(0, tk.END)
            for item_name in audio_choices:
                audio_listbox.insert(tk.END, item_name)
            if name in audio_choices:
                idx = audio_choices.index(name)
                audio_listbox.selection_clear(0, tk.END)
                audio_listbox.selection_set(idx)
                audio_listbox.see(idx)
                _load_audio(name)
        if notify:
            messagebox.showinfo("录音", f"已保存到当前文件夹:\n{name}", parent=dlg)

    def _recording_worker() -> None:
        def _on_audio(indata, _frames, _time_info, status):
            if status:
                print(f"录音状态: {status}")
            if rec["on"]:
                rec["chunks"].append(indata.copy())

        try:
            with sd.InputStream(
                samplerate=rec["rate"],
                channels=rec["channels"],
                callback=_on_audio,
                dtype="float32",
            ):
                while rec["on"]:
                    time.sleep(0.1)
        except Exception as exc:
            rec["on"] = False
            print(f"录音线程错误: {exc}")
            _err = str(exc)  # t170u: exc 在 except 结束后会被删掉，先存下来给延后的 lambda 用
            dlg.after(0, lambda m=_err: messagebox.showerror("录音", f"录音失败: {m}", parent=dlg))

    def _tick_recording() -> None:
        rec_dlg = rec.get("dialog")
        label = rec.get("time_label")
        if not rec["on"] or rec_dlg is None or label is None:
            return
        try:
            if not rec_dlg.winfo_exists():
                return
        except tk.TclError:
            return
        elapsed = time.time() - rec["started"]
        label.config(text=f"{int(elapsed // 60):02d}:{int(elapsed % 60):02d}")
        rec_dlg.after(100, _tick_recording)

    def _stop_record(notify: bool = True) -> None:
        if not rec["on"]:
            return
        rec["on"] = False
        thread = rec.get("thread")
        if thread is not None:
            thread.join(timeout=1.5)
        rec["thread"] = None
        _save_recording(notify)

    def _start_record() -> None:
        if audio_listbox is None:
            return
        if not _RECORDING_OK:
            messagebox.showerror("录音", "录音不可用。请安装 sounddevice 和 soundfile。", parent=dlg)
            return
        folder = audio_folder_box[0] or ""
        if not folder:
            messagebox.showwarning("录音", "当前没有音频文件夹。", parent=dlg)
            return
        if rec["on"]:
            _stop_record(True)
            return
        _stop_play()
        rec["chunks"] = []
        rec["folder"] = folder
        rec["on"] = True
        rec["started"] = time.time()
        rec_dlg = tk.Toplevel(dlg)
        rec_dlg.title("录音中...")
        rec_dlg.geometry("360x180")
        rec_dlg.resizable(False, False)
        rec_dlg.transient(dlg)
        rec_dlg.grab_set()
        box = ttk.Frame(rec_dlg, padding=20)
        box.pack(fill=tk.BOTH, expand=True)
        ttk.Label(box, text="正在录音...", font=("Arial", 14), foreground="red").pack(pady=10)
        time_label = ttk.Label(box, text="00:00", font=("Arial", 12))
        time_label.pack(pady=5)
        rec["dialog"] = rec_dlg
        rec["time_label"] = time_label
        ttk.Button(box, text="停止录音", command=lambda: _stop_record(True)).pack(pady=16)
        rec_dlg.protocol("WM_DELETE_WINDOW", lambda: _stop_record(True))
        rec["thread"] = threading.Thread(target=_recording_worker, daemon=True)
        rec["thread"].start()
        _tick_recording()

    def _forget_name(folder: str, name: str) -> None:
        if sources:
            folder_key = os.path.normcase(os.path.abspath(folder or ""))
            for item in sources:
                item_folder = os.path.normcase(os.path.abspath(item.get("folder") or "")) if item.get("folder") else ""
                listed = item.get("choices")
                if item_folder == folder_key and isinstance(listed, list):
                    item["choices"] = [n for n in listed if n != name]

    def _on_delete_key(event=None):
        if rec["on"]:
            return
        widget = getattr(event, "widget", None)
        owner = widget
        inside = False
        while owner is not None:
            if owner == dlg:
                inside = True
                break
            owner = getattr(owner, "master", None)
        if not inside:
            return
        if widget is not None:
            try:
                if widget.winfo_class() in ("Entry", "TEntry", "Text", "TCombobox"):
                    return
            except tk.TclError:
                return
        fn = sel_fn[0]
        folder = folder_box[0]
        if not fn or not folder:
            return "break"
        full = os.path.normpath(os.path.join(folder, fn))
        if os.path.splitext(full)[1].lower() != ".mp4":
            return "break"
        if not messagebox.askyesno("删除", f"删除这个视频？\n{fn}", parent=dlg):
            return "break"
        _stop_play()
        clip[0] = None
        listbox.cancel_thumbs()
        try:
            if os.path.isfile(full):
                os.remove(full)
        except OSError as exc:
            messagebox.showerror("删除", f"没有删掉：{exc}", parent=dlg)
            if fn in choices:
                _show_at(choices.index(fn))
            return "break"
        try:
            idx = choices.index(fn)
        except ValueError:
            idx = 0
        _forget_name(folder, fn)
        if fn in choices:
            choices.remove(fn)
        listbox.delete(0, tk.END)
        for name in choices:
            listbox.insert(tk.END, name)
        if callable(on_file_deleted):
            try:
                on_file_deleted(full)
            except Exception as exc:
                print(f"⚠️ 删掉视频后没有写回场：{exc}")
        _show_at(idx)
        return "break"

    dlg.bind_all("<Delete>", _on_delete_key)

    def _close() -> None:
        if rec["on"]:
            _stop_record(False)
        _stop_play()
        try:
            dlg.unbind_all("<Delete>")
        except tk.TclError:
            pass
        try:
            dlg.destroy()
        except tk.TclError:
            pass

    def _fill_actions() -> None:
        for widget in extra_host.winfo_children():
            widget.destroy()
        for widget in btn_host.winfo_children():
            widget.destroy()
        spec = radio_holder[0]
        if spec:
            radio_title, radio_options = spec[0], spec[1]
            default_radio = spec[2] if len(spec) > 2 else radio_options[0][0]
            radio_var.set(default_radio)
            ttk.Label(extra_host, text=radio_title, style="PickChoice.TLabel").pack(
                side=tk.LEFT, padx=(0, 8)
            )
            for value, label in radio_options:
                ttk.Radiobutton(
                    extra_host,
                    text=label,
                    value=value,
                    variable=radio_var,
                    style="PickChoice.TRadiobutton",
                ).pack(side=tk.LEFT, padx=(0, 12))
            if any(value == "overlay" for value, _label in radio_options):
                # 混音时：导入视频的声音占多大（10%–100%，默认 50%）。只在选了“混音”时显示。
                mix_box = ttk.Frame(extra_host)
                ttk.Label(mix_box, text="导入声音", style="PickChoice.TLabel").pack(
                    side=tk.LEFT, padx=(0, 6)
                )
                mix_pct_text = tk.StringVar()

                def _on_mix_level(_v=None) -> None:
                    pct = int(round(float(mix_level_var.get()) / 5.0)) * 5
                    pct = max(10, min(100, pct))
                    mix_level_var.set(pct)
                    mix_pct_text.set(f"{pct}%")

                ttk.Scale(
                    mix_box, from_=10, to=100, orient=tk.HORIZONTAL, length=140,
                    variable=mix_level_var, command=_on_mix_level,
                ).pack(side=tk.LEFT)
                ttk.Label(mix_box, textvariable=mix_pct_text, width=5,
                          style="PickChoice.TLabel").pack(side=tk.LEFT, padx=(6, 0))
                _on_mix_level()

                def _show_mix_level(*_a) -> None:
                    try:
                        if radio_var.get() == "overlay":
                            if not mix_box.winfo_ismapped():
                                mix_box.pack(side=tk.LEFT, padx=(6, 0))
                        else:
                            mix_box.pack_forget()
                    except tk.TclError:
                        pass

                radio_var.trace_add("write", _show_mix_level)
                _show_mix_level()
            radio_var.trace_add("write", _sync_audio_fade_gate)
        _sync_audio_fade_gate()
        ttk.Button(btn_host, text="取消", command=_close).pack(side=tk.RIGHT, padx=(6, 0))
        actions = confirm_holder[0]
        confirm_anchor[0] = None
        if actions:
            for value, label in reversed(actions):
                btn = ttk.Button(
                    btn_host, text=label, command=lambda v=value: _on_confirm(v)
                )
                btn.pack(side=tk.RIGHT, padx=(0, 6))
                confirm_anchor[0] = btn
        else:
            btn = ttk.Button(btn_host, text="确定", command=lambda: _on_confirm())
            btn.pack(side=tk.RIGHT)
            confirm_anchor[0] = btn
        if scene_audio_seconds is not None:
            ttk.Button(btn_host, text="撑长配原声", command=_stretch_scene_audio).pack(
                side=tk.RIGHT, padx=(0, 6)
            )

    def _list_index(names, spec, preselect=None) -> int:
        if preselect:
            want = os.path.basename(str(preselect)).lower()
            for i, name in enumerate(names):
                if os.path.basename(str(name)).lower() == want:
                    return i
        if spec and spec.get("locate_scene_id"):
            return first_index_for_scene(names, spec.get("locate_scene_id"))
        return 0

    def _show_at(index: int) -> None:
        if not choices:
            clip[0] = None
            sel_fn[0] = ""
            preview_canvas.delete("all")
            return
        index = max(0, min(int(index), len(choices) - 1))
        listbox.selection_set(index)
        listbox.see(index)
        _load_file(choices[index])

    def _apply_source() -> None:
        if not sources:
            return
        spec = next(item for item in sources if item["key"] == source_var.get())
        _stop_play()
        folder_box[0] = spec["folder"]
        choices.clear()
        choices.extend(spec["choices"])
        listbox.delete(0, tk.END)
        for name in choices:
            listbox.insert(tk.END, name)
        radio_holder[0] = spec.get("radios")
        confirm_holder[0] = spec.get("confirm_actions")
        _fill_actions()
        _show_at(_list_index(choices, spec))

    dlg.protocol("WM_DELETE_WINDOW", _close)
    _fill_actions()
    if sources:
        source_var.trace_add("write", lambda *_args: _apply_source())
    if choices:
        opened = current if sources else None
        _show_at(_list_index(choices, opened, preselect_file))
        _auto_speed(clip[0])  # t151u: 第一个文件已经是 clip[0] 时 _load_file 不重建

    sw, sh = dlg.winfo_screenwidth(), dlg.winfo_screenheight()
    dlg.update_idletasks()
    req_h = max(dlg.winfo_reqheight(), 700)
    _dw, _dh = (1180, 900) if audio_edit else ((1180, 880) if audio_sources else (1180, 760))
    _dh = max(_dh, min(req_h + 20, max(sh - 80, _dh)))
    dlg.minsize(900, min(_dh, 820 if audio_edit else (800 if audio_sources else 700)))
    dlg.geometry(f"{_dw}x{_dh}+{(sw - _dw) // 2}+{(sh - _dh) // 2}")
    dlg.wait_window()
    return result[0]
