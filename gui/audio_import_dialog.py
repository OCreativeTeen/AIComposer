"""导入音频：单独窗口。按停顿分成一节一节，点一节就播放，勾选的几节存进项目。

不替换当前这场的画面或声音。速度保持原速。
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, messagebox

try:
    import pygame
except ImportError:
    pygame = None

from utility.ffmpeg_audio_processor import ffmpeg_path, ffprobe_path


def regions_in_window(start: float, end: float, silences, *, min_piece: float = 0.35) -> list[tuple[float, float]]:
    """只在 [start, end] 里按静音切开，时间仍是相对整段音频的秒数。"""
    start = float(start)
    end = float(end)
    length = end - start
    if length < 0.05:
        return []
    local = []
    for raw_start, raw_end in silences or []:
        left = float(raw_start) - start
        right = float(raw_end) - start
        if right <= 0 or left >= length:
            continue
        local.append((max(0.0, left), min(length, right)))
    return [
        (round(start + left, 3), round(start + right, 3))
        for left, right in regions_from_silences(length, local, min_piece=min_piece)
    ]


def regions_from_lyrics(start: float, end: float, lines, *, min_gap: float = 10.0) -> list[tuple[float, float, str]]:
    """每一句歌词一段。句与句之间的伴奏只有长过 min_gap 秒（默认 10 秒）才单独成过门。"""
    start = float(start)
    end = float(end)
    if end - start < 0.05:
        return []
    sung: list[list[float]] = []
    for line in lines or []:
        try:
            left = max(start, min(end, float(line["start"])))
            right = max(start, min(end, float(line["end"])))
        except (TypeError, ValueError, KeyError):
            continue
        if right - left < 0.05 or not str(line.get("text") or "").strip():
            continue
        if sung and left < sung[-1][1] - 0.001:
            left = sung[-1][1]
            if right - left < 0.05:
                sung[-1][1] = max(sung[-1][1], right)
                continue
        sung.append([left, right])
    if not sung:
        return [(round(start, 3), round(end, 3), "")]
    pieces: list[tuple[float, float, str]] = []
    cursor = start
    for left, right in sung:
        if left - cursor > min_gap:
            pieces.append((round(cursor, 3), round(left, 3), "过门"))
        elif left > cursor:
            left = cursor
        pieces.append((round(left, 3), round(right, 3), "歌词"))
        cursor = right
    if end - cursor > min_gap:
        pieces.append((round(cursor, 3), round(end, 3), "过门"))
    elif pieces and end > cursor + 0.001:
        last = pieces[-1]
        pieces[-1] = (last[0], round(end, 3), last[2])
    return pieces


def regions_from_silences(duration: float, silences, *, min_piece: float = 0.35) -> list[tuple[float, float]]:
    """静音区间之外的有声段。没有停顿时整段算一节。"""
    duration = max(0.0, float(duration))
    if duration < 0.05:
        return []
    cursor = 0.0
    regions: list[tuple[float, float]] = []
    for start, end in silences or []:
        start = min(max(0.0, float(start)), duration)
        end = min(max(start, float(end)), duration)
        if start - cursor >= min_piece:
            regions.append((round(cursor, 3), round(start, 3)))
        cursor = max(cursor, end)
    if duration - cursor >= min_piece:
        regions.append((round(cursor, 3), round(duration, 3)))
    if not regions:
        regions.append((0.0, round(duration, 3)))
    return regions


def probe_seconds(path: str) -> float:
    try:
        out = subprocess.run(
            [ffprobe_path, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", path],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
        )
        return max(0.0, float((out.stdout or "").strip() or 0))
    except (OSError, subprocess.SubprocessError, ValueError):
        return 0.0


def export_audio_piece(src: str, start: float, end: float, volume: float,
                       fade_in: float, fade_out: float, dest: str) -> bool:
    """裁出 [start, end)，套上音量和淡入淡出，写成 dest。速度不变。"""
    length = max(0.05, float(end) - float(start))
    fade_in = min(max(0.0, float(fade_in)), length / 2.0)
    fade_out = min(max(0.0, float(fade_out)), length / 2.0)
    filters = []
    if abs(float(volume) - 1.0) > 0.001:
        filters.append(f"volume={float(volume):.4f}")
    if fade_in > 0.01:
        filters.append(f"afade=t=in:st=0:d={fade_in:.3f}")
    if fade_out > 0.01:
        filters.append(f"afade=t=out:st={max(0.0, length - fade_out):.3f}:d={fade_out:.3f}")
    af = ",".join(filters) if filters else "anull"
    try:
        proc = subprocess.run(
            [ffmpeg_path, "-y", "-ss", f"{max(0.0, float(start)):.3f}", "-i", src,
             "-t", f"{length:.3f}", "-vn", "-af", af,
             "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", dest],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0 and os.path.isfile(dest) and os.path.getsize(dest) > 0


_SENTENCE_PUNCT = set("。！？!?…")
_SOFT_PUNCT = set("，,；;：:")


def lyric_grain(depth: int) -> dict:
    """越往下选一节再切，停顿门槛和每节最长越短。"""
    level = max(0, int(depth or 0))
    if level <= 0:
        return {"pause": 0.45, "max_len": 8.0, "min_len": 1.2, "soft": False}
    if level == 1:
        return {"pause": 0.25, "max_len": 4.0, "min_len": 0.6, "soft": True}
    return {"pause": 0.12, "max_len": 2.0, "min_len": 0.35, "soft": True}


def phrases_from_words(words, *, pause: float, max_len: float, min_len: float, soft: bool = False) -> list[dict]:
    """按词间停顿、句末标点和最长时长，把对齐后的词收成一句一句。"""
    cleaned: list[dict] = []
    for word in words or []:
        if not isinstance(word, dict):
            continue
        text = str(word.get("word") or word.get("text") or "").strip()
        if not text:
            continue
        try:
            start = float(word["start"])
        except (KeyError, TypeError, ValueError):
            continue
        try:
            end = float(word["end"]) if word.get("end") is not None else start
        except (TypeError, ValueError):
            end = start
        if end < start:
            end = start
        cleaned.append({"start": start, "end": end, "word": text})
    if not cleaned:
        return []

    groups: list[list[dict]] = [[cleaned[0]]]
    for word in cleaned[1:]:
        buf = groups[-1]
        prev = buf[-1]
        gap = word["start"] - prev["end"]
        current = prev["end"] - buf[0]["start"]
        last = prev["word"][-1:]
        punct = last in _SENTENCE_PUNCT or (soft and last in _SOFT_PUNCT)
        if gap > pause or current >= max_len or (punct and current >= min_len):
            groups.append([word])
        else:
            buf.append(word)

    phrases: list[dict] = []
    for buf in groups:
        text = "".join(item["word"] for item in buf).strip()
        if not text:
            continue
        phrases.append({"start": buf[0]["start"], "end": buf[-1]["end"], "text": text})

    merged: list[dict] = []
    for phrase in phrases:
        if merged and phrase["end"] - phrase["start"] < min_len:
            prev = merged[-1]
            if phrase["end"] - prev["start"] <= max_len * 1.25:
                prev["end"] = phrase["end"]
                prev["text"] = (prev["text"] + phrase["text"]).strip()
                continue
        merged.append(phrase)
    if len(merged) >= 2 and merged[0]["end"] - merged[0]["start"] < min_len:
        nxt = merged[1]
        if nxt["end"] - merged[0]["start"] <= max_len * 1.25:
            nxt["start"] = merged[0]["start"]
            nxt["text"] = (merged[0]["text"] + nxt["text"]).strip()
            merged = merged[1:]
    return merged


def split_record_path(folder: str, src: str) -> str:
    """工作目录里，用音频原名加 _yrecord。例如 这一场大梦_yrecord.json。"""
    stem = os.path.splitext(os.path.basename(src or ""))[0] or "audio"
    safe = "".join("_" if ch in '<>:"/\\|?*' else ch for ch in stem).strip().rstrip(".")
    return os.path.join(folder, f"{safe or 'audio'}_yrecord.json")


def save_split_record(folder: str, src: str, duration: float, pieces: list[dict]) -> None:
    """把这一版分段写进工作目录。同一个音频下次再选中时直接套用。"""
    if not folder or not src or not pieces:
        return
    try:
        size = os.path.getsize(src)
    except OSError:
        return
    kept = [
        {
            "start": round(float(piece["start"]), 3),
            "end": round(float(piece["end"]), 3),
            "label": str(piece.get("label") or ""),
            "depth": int(piece.get("depth") or 0),
            "on": bool(piece.get("on")),
        }
        for piece in pieces
        if float(piece.get("end") or 0) - float(piece.get("start") or 0) >= 0.05
    ]
    if not kept:
        return
    os.makedirs(folder, exist_ok=True)
    dest = split_record_path(folder, src)
    payload = {
        "path": os.path.abspath(src),
        "size": int(size),
        "duration": round(float(duration), 3),
        "pieces": kept,
    }
    temporary = dest + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    os.replace(temporary, dest)


def load_split_record(folder: str, src: str, duration: float) -> list[dict] | None:
    """读回这个音频上次的分段。文件变了，或时间对不上，就当没有记录。"""
    if not folder or not src:
        return None
    dest = split_record_path(folder, src)
    if not os.path.isfile(dest):
        return None
    try:
        size = os.path.getsize(src)
        with open(dest, "r", encoding="utf-8") as handle:
            row = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(row, dict):
        return None
    recorded = os.path.normcase(os.path.abspath(str(row.get("path") or "")))
    if recorded != os.path.normcase(os.path.abspath(src)):
        return None
    try:
        if int(row.get("size") or -1) != int(size):
            return None
        if abs(float(row.get("duration") or 0.0) - float(duration)) > 1.0:
            return None
    except (TypeError, ValueError):
        return None
    pieces: list[dict] = []
    span = float(duration)
    for item in row.get("pieces") or []:
        if not isinstance(item, dict):
            continue
        try:
            start = min(max(0.0, float(item.get("start") or 0.0)), span)
            end = min(max(start, float(item.get("end") or 0.0)), span)
        except (TypeError, ValueError):
            continue
        if end - start < 0.05:
            continue
        try:
            depth = int(item.get("depth") or 0)
        except (TypeError, ValueError):
            depth = 0
        pieces.append({
            "start": round(start, 3),
            "end": round(end, 3),
            "label": str(item.get("label") or ""),
            "depth": depth,
            "on": bool(item.get("on")),
        })
    return pieces or None


def _fmt(sec: float) -> str:
    sec = max(0.0, float(sec))
    m = int(sec // 60)
    s = sec - m * 60
    return f"{m:d}:{s:05.2f}"


def ask_audio_import(parent, sources: list, language: str = "", scene_min: float = 9.0,
                     pid: str = "audio_import", record_dir: str = "") -> list[dict] | None:
    """打开导入音频窗口。返回要保存的几节，取消返回 None。

    每一节是 ``{path, start, end, volume, fade_in, fade_out}``。
    """
    if parent is None:
        parent = tk._default_root
    dlg = tk.Toplevel(parent)
    dlg.title("导入音频")
    dlg.geometry("1720x960")
    dlg.minsize(1520, 840)
    if parent:
        dlg.transient(parent)
    dlg.grab_set()

    result: list = [None]
    pieces: list[dict] = []
    duration = [0.0]
    path_box = [""]
    load_token = [0]
    split_token = [0]
    play_token = [0]
    drag = [None]
    click_after = [None]
    preview_wav = [""]
    selected = [None]
    pointer = [None]
    engine_box = [None]

    root = ttk.Frame(dlg, padding=10)
    root.pack(fill=tk.BOTH, expand=True)
    ttk.Label(
        root,
        text="这些音频只存进项目的音频目录，不放进当前这场。先拖进度条两端选定起止，单击播放。双击一节才算选中，没选中时按歌词和按静音不可用，中间的分界也不能左右拖。选中后只能拖这一节两边的分界，按删除键会把这一节并进旁边的一节。鼠标放在选中的这一节上按 S，就从那个位置手工切开。点了也只切选中的那一节。再双击其中一小段，可以切得更细。每次分完都会记住，下次再选中同一段音频会直接套用。超过 10 秒的伴奏单独成过门。速度不变。",
        wraplength=1680,
    ).pack(anchor=tk.W, pady=(0, 8))

    body = ttk.Frame(root)
    body.pack(fill=tk.BOTH, expand=True)
    left = ttk.LabelFrame(body, text="文件列表", padding=6)
    left.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 8))

    source_var = tk.StringVar(value="")
    usable = [item for item in sources if item.get("folder") or item.get("choices") is not None]
    if not usable:
        usable = list(sources)
    picked = next((item for item in usable if item.get("choices")), usable[0] if usable else None)
    if picked:
        source_var.set(picked["key"])

    src_row = ttk.Frame(left)
    src_row.pack(fill=tk.X, pady=(0, 6))
    ttk.Label(src_row, text="来源").pack(side=tk.LEFT, padx=(0, 6))
    for item in sources:
        ttk.Radiobutton(
            src_row, text=item["label"], value=item["key"], variable=source_var,
        ).pack(side=tk.LEFT, padx=(0, 8))

    where = ttk.Label(left, text="", foreground="#555", wraplength=280, justify=tk.LEFT)
    where.pack(fill=tk.X, pady=(0, 4))
    listbox = tk.Listbox(left, width=36, height=16, exportselection=False, font=("Consolas", 9))
    listbox.pack(fill=tk.BOTH, expand=True)

    right = ttk.Frame(body)
    right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    status = ttk.Label(right, text="先在左边选一个音频。")
    status.pack(anchor=tk.W)

    vol_var = tk.DoubleVar(value=1.0)
    vol_row = ttk.Frame(right)
    vol_row.pack(fill=tk.X, pady=(8, 4))
    ttk.Label(vol_row, text="音量增益").pack(side=tk.LEFT)
    vol_lbl = ttk.Label(vol_row, text="1.0×", width=6)
    vol_lbl.pack(side=tk.LEFT, padx=(8, 0))

    def _on_volume(_v=None) -> None:
        try:
            v = round(float(vol_var.get()) * 10.0) / 10.0
        except (tk.TclError, ValueError):
            v = 1.0
        v = max(0.1, min(2.0, v))
        vol_var.set(v)
        vol_lbl.config(text=f"{v:.1f}×")

    tk.Scale(
        vol_row, from_=0.1, to=2.0, resolution=0.1, orient=tk.HORIZONTAL,
        variable=vol_var, command=_on_volume, showvalue=0, length=180,
    ).pack(side=tk.LEFT, padx=(8, 0))
    lyric_btn = ttk.Button(vol_row, text="按歌词", command=lambda: _split("lyric"), state=tk.DISABLED)
    silence_btn = ttk.Button(vol_row, text="按静音", command=lambda: _split("silence"), state=tk.DISABLED)
    lyric_btn.pack(side=tk.RIGHT)
    silence_btn.pack(side=tk.RIGHT, padx=(12, 6))
    busy = [False]

    fade_in_on = tk.BooleanVar(value=True)
    fade_out_on = tk.BooleanVar(value=True)
    fade_in_sec = tk.DoubleVar(value=1.0)
    fade_out_sec = tk.DoubleVar(value=1.0)
    fade_row = ttk.Frame(right)
    fade_row.pack(fill=tk.X, pady=(0, 6))
    ttk.Checkbutton(fade_row, text="淡入", variable=fade_in_on).pack(side=tk.LEFT)
    ttk.Spinbox(fade_row, from_=0.0, to=3.0, increment=0.5, width=5, textvariable=fade_in_sec).pack(side=tk.LEFT, padx=(6, 2))
    ttk.Label(fade_row, text="秒").pack(side=tk.LEFT, padx=(0, 16))
    ttk.Checkbutton(fade_row, text="淡出", variable=fade_out_on).pack(side=tk.LEFT)
    ttk.Spinbox(fade_row, from_=0.0, to=3.0, increment=0.5, width=5, textvariable=fade_out_sec).pack(side=tk.LEFT, padx=(6, 2))
    ttk.Label(fade_row, text="秒，最长 3 秒").pack(side=tk.LEFT)

    bar = tk.Canvas(right, height=64, bg="#e8e8e8", highlightthickness=1, highlightbackground="#bbbbbb", takefocus=True)
    bar.pack(fill=tk.X, pady=(4, 6))

    checks_wrap = ttk.LabelFrame(right, text="要保存的几节", padding=4)
    checks_wrap.pack(fill=tk.BOTH, expand=True)
    checks_canvas = tk.Canvas(checks_wrap, height=160, highlightthickness=0)
    checks_scroll = ttk.Scrollbar(checks_wrap, orient=tk.VERTICAL, command=checks_canvas.yview)
    checks_inner = ttk.Frame(checks_canvas)
    checks_canvas.create_window((0, 0), window=checks_inner, anchor="nw")
    checks_canvas.configure(yscrollcommand=checks_scroll.set)
    checks_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    checks_scroll.pack(side=tk.RIGHT, fill=tk.Y)
    checks_inner.bind("<Configure>", lambda _e: checks_canvas.configure(scrollregion=checks_canvas.bbox("all")))

    foot = ttk.Frame(root)
    foot.pack(fill=tk.X, pady=(10, 0))

    def _current_source() -> dict | None:
        key = source_var.get()
        return next((item for item in sources if item["key"] == key), None)

    def _fill_list() -> None:
        spec = _current_source()
        listbox.delete(0, tk.END)
        names = list((spec or {}).get("choices") or [])
        folder = (spec or {}).get("folder") or ""
        for name in names:
            listbox.insert(tk.END, name)
        where.config(text=f"{folder}（{len(names)} 个）" if folder else "这个来源现在没有文件")
        if names:
            listbox.selection_set(0)
            _load_selected()
        else:
            _clear_pieces()

    def _clear_pieces() -> None:
        pieces.clear()
        duration[0] = 0.0
        path_box[0] = ""
        selected[0] = None
        _rebuild_checks()
        _draw()
        _sync_split_buttons()
        status.config(text="先在左边选一个音频。")

    check_buttons: list = []

    def _check_text(index: int, piece: dict) -> str:
        label = str(piece.get("label") or "").strip()
        tag = f"  {label}" if label else ""
        return f"{index + 1}{tag}    {_fmt(piece['start'])} – {_fmt(piece['end'])}"

    def _rebuild_checks() -> None:
        for child in checks_inner.winfo_children():
            child.destroy()
        check_buttons.clear()
        for index, piece in enumerate(pieces):
            var = tk.BooleanVar(value=bool(piece.get("on")))

            def _toggle(i=index, v=var) -> None:
                if i < len(pieces):
                    pieces[i]["on"] = bool(v.get())
                _draw()
                _remember()

            piece["var"] = var
            button = ttk.Checkbutton(
                checks_inner, variable=var, command=_toggle, text=_check_text(index, piece),
            )
            button.pack(anchor=tk.W)
            check_buttons.append(button)

    def _refresh_check_text() -> None:
        for index, piece in enumerate(pieces):
            if index < len(check_buttons):
                check_buttons[index].configure(text=_check_text(index, piece))

    def _x_of(t: float) -> float:
        width = max(bar.winfo_width(), 200) - 16
        span = duration[0] or 1.0
        return 8 + max(0.0, min(1.0, t / span)) * width

    def _t_of(x: float) -> float:
        width = max(bar.winfo_width(), 200) - 16
        span = duration[0] or 1.0
        return max(0.0, min(span, (x - 8) / width * span))

    def _draw() -> None:
        bar.delete("all")
        if not pieces or duration[0] <= 0:
            bar.create_text(12, 32, anchor=tk.W, text="还没有载入音频", fill="#666")
            return
        height = 64
        width = max(bar.winfo_width(), 200)
        bar.create_rectangle(8, 14, width - 8, height - 14, fill="#d5d5d5", outline="")
        for index, piece in enumerate(pieces):
            x0 = _x_of(piece["start"])
            x1 = _x_of(piece["end"])
            if piece.get("label") == "过门":
                color = "#c8c0a8" if not piece.get("on") else "#e2b657"
            else:
                color = "#e2b657" if piece.get("on") else ("#8eb8d8" if index % 2 == 0 else "#b7d3ea")
            bar.create_rectangle(x0, 8, max(x1, x0 + 2), height - 8, fill=color, outline="")
            if index == selected[0]:
                bar.create_rectangle(x0, 6, max(x1, x0 + 2), height - 6, outline="#b00020", width=3)
            if x1 - x0 > 36:
                bar.create_text((x0 + x1) / 2, height / 2, text=str(index + 1), fill="#1a1a1a")
        for index in range(len(pieces) - 1):
            x = _x_of(pieces[index]["end"])
            bar.create_rectangle(x - 3, 4, x + 3, height - 4, fill="#333333", outline="")

        def _handle(at: float) -> None:
            x = _x_of(at)
            bar.create_rectangle(x - 4, 2, x + 4, height - 2, fill="#222222", outline="")

        _handle(pieces[0]["start"])
        _handle(pieces[-1]["end"])

    def _stop_audio() -> None:
        play_token[0] += 1
        if pygame:
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass
        wav = preview_wav[0]
        preview_wav[0] = ""
        if wav and os.path.isfile(wav):
            try:
                os.remove(wav)
            except OSError:
                pass

    def _play(start: float, end: float) -> None:
        src = path_box[0]
        if not src or end - start < 0.05:
            return
        if pygame is None:
            status.config(text="这台电脑没有 pygame，不能试听。")
            return
        _stop_audio()
        token = play_token[0]
        status.config(text=f"正在准备 {_fmt(start)} – {_fmt(end)}")

        def work() -> None:
            import tempfile
            fd, wav = tempfile.mkstemp(suffix=".wav", dir=None)
            os.close(fd)
            ok = export_audio_piece(src, start, end, float(vol_var.get() or 1.0), 0.0, 0.0, wav)
            def begin() -> None:
                if token != play_token[0] or not dlg.winfo_exists():
                    try:
                        os.remove(wav)
                    except OSError:
                        pass
                    return
                if not ok:
                    status.config(text="这一节没有播出来。")
                    return
                try:
                    if not pygame.mixer.get_init():
                        pygame.mixer.init(frequency=44100, buffer=512)
                    pygame.mixer.music.load(wav)
                    pygame.mixer.music.play()
                    preview_wav[0] = wav
                    status.config(text=f"正在播放 {_fmt(start)} – {_fmt(end)}")
                except Exception as exc:
                    status.config(text=f"播放失败：{exc}")
            try:
                dlg.after(0, begin)
            except tk.TclError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _piece_at(x: float) -> int:
        t = _t_of(x)
        for index, piece in enumerate(pieces):
            if piece["start"] <= t < piece["end"] or (index == len(pieces) - 1 and t <= piece["end"]):
                return index
        return -1

    def _divider_moves_selection(divider: int) -> bool:
        chosen = selected[0]
        if chosen is None or not (0 <= chosen < len(pieces)):
            return False
        return divider == chosen - 1 or divider == chosen

    def _divider_at(x: float) -> int:
        for index in range(len(pieces) - 1):
            if abs(x - _x_of(pieces[index]["end"])) <= 6:
                return index
        return -1

    def _edge_at(x: float) -> str:
        if not pieces:
            return ""
        start_x = _x_of(pieces[0]["start"])
        end_x = _x_of(pieces[-1]["end"])
        start_hit = abs(x - start_x) <= 10
        end_hit = abs(x - end_x) <= 10
        if start_hit and end_hit:
            return "start" if abs(x - start_x) <= abs(x - end_x) else "end"
        if start_hit:
            return "start"
        if end_hit:
            return "end"
        return ""

    def _on_press(event) -> None:
        try:
            bar.focus_set()
        except tk.TclError:
            pass
        if click_after[0] is not None:
            try:
                bar.after_cancel(click_after[0])
            except tk.TclError:
                pass
            click_after[0] = None
        divider = _divider_at(event.x)
        if divider >= 0:
            if not _divider_moves_selection(divider):
                status.config(text="先双击选中一节，才能拖它两边的分界。")
                return
            drag[0] = ("div", divider)
            return
        edge = _edge_at(event.x)
        if edge:
            drag[0] = (edge,)
            return
        pointer[0] = event.x
        index = _piece_at(event.x)

        def play_later(i=index) -> None:
            click_after[0] = None
            if 0 <= i < len(pieces):
                piece = pieces[i]
                _play(piece["start"], piece["end"])

        click_after[0] = bar.after(220, play_later)

    def _on_double(event) -> None:
        if click_after[0] is not None:
            try:
                bar.after_cancel(click_after[0])
            except tk.TclError:
                pass
            click_after[0] = None
        if busy[0] or _divider_at(event.x) >= 0 or _edge_at(event.x):
            return
        index = _piece_at(event.x)
        if index < 0:
            return
        selected[0] = index
        try:
            bar.focus_set()
        except tk.TclError:
            pass
        _draw()
        _sync_split_buttons()
        piece = pieces[index]
        status.config(text=(
            f"已选中第 {index + 1} 节 {_fmt(piece['start'])} – {_fmt(piece['end'])}。"
            "按歌词或按静音只切这一节。鼠标放在这一节上按 S 可手工切开。按删除键会把它并进旁边的一节。"
        ))

    def _on_drag(event) -> None:
        kind = drag[0]
        if not kind or not pieces:
            return
        if kind[0] == "div":
            index = kind[1]
            if not _divider_moves_selection(index):
                drag[0] = None
                return
            if not (0 <= index < len(pieces) - 1):
                return
            left = pieces[index]
            right = pieces[index + 1]
            t = min(max(_t_of(event.x), left["start"] + 0.3), right["end"] - 0.3)
            left["end"] = round(t, 3)
            right["start"] = left["end"]
        elif kind[0] == "start":
            piece = pieces[0]
            t = min(max(_t_of(event.x), 0.0), piece["end"] - 0.3)
            piece["start"] = round(t, 3)
        elif kind[0] == "end":
            piece = pieces[-1]
            t = min(max(_t_of(event.x), piece["start"] + 0.3), duration[0])
            piece["end"] = round(t, 3)
        else:
            return
        _draw()
        _refresh_check_text()

    def _on_release(_event) -> None:
        moved = drag[0] is not None
        drag[0] = None
        if moved:
            _remember()

    def _on_motion(event) -> None:
        pointer[0] = event.x

    bar.bind("<Button-1>", _on_press)
    bar.bind("<Double-Button-1>", _on_double)
    bar.bind("<B1-Motion>", _on_drag)
    bar.bind("<Motion>", _on_motion)
    bar.bind("<ButtonRelease-1>", _on_release)
    bar.bind("<Configure>", lambda _e: _draw())

    def _remember() -> None:
        if not record_dir or not path_box[0] or duration[0] <= 0 or not pieces:
            return
        try:
            save_split_record(record_dir, path_box[0], duration[0], pieces)
        except OSError:
            pass

    def _show_pieces(token: int, src: str, seconds: float, rows: list, message: str) -> None:
        if token != load_token[0] or not dlg.winfo_exists():
            return
        path_box[0] = src
        duration[0] = seconds
        pieces.clear()
        selected[0] = None
        for row in rows:
            pieces.append({
                "start": float(row["start"]),
                "end": float(row["end"]),
                "on": bool(row.get("on")),
                "label": str(row.get("label") or ""),
                "depth": int(row.get("depth") or 0),
            })
        _rebuild_checks()
        _draw()
        _sync_split_buttons()
        status.config(text=message)

    def _apply_regions(token: int, src: str, seconds: float, regions) -> None:
        rows = [
            {"start": start, "end": end, "on": False, "label": "", "depth": 0}
            for start, end in regions
        ]
        _show_pieces(
            token, src, seconds, rows,
            f"整段 {_fmt(seconds)}。双击这一节以后，按歌词或按静音才可用。",
        )

    def _replace_pieces(regions, message: str) -> None:
        pieces.clear()
        for item in regions:
            if len(item) == 3:
                left, right, label = item
            else:
                left, right = item
                label = ""
            pieces.append({"start": float(left), "end": float(right), "on": False, "label": label})
        _rebuild_checks()
        _draw()
        status.config(text=message)

    def _sync_split_buttons() -> None:
        chosen = selected[0]
        ready = (not busy[0]) and chosen is not None and 0 <= chosen < len(pieces)
        state = tk.NORMAL if ready else tk.DISABLED
        for button in (silence_btn, lyric_btn):
            try:
                button.configure(state=state)
            except tk.TclError:
                pass

    def _set_busy(on: bool) -> None:
        busy[0] = on
        _sync_split_buttons()

    def _replace_span(index: int, regions, message: str, depth: int) -> None:
        if not (0 <= index < len(pieces)):
            status.config(text="选中的那一节不在了。")
            return
        made = []
        for item in regions:
            if len(item) == 3:
                left, right, label = item
            else:
                left, right = item
                label = ""
            if float(right) - float(left) < 0.05:
                continue
            made.append({
                "start": float(left),
                "end": float(right),
                "on": False,
                "label": label,
                "depth": int(depth) + 1,
            })
        if len(made) <= 1:
            status.config(text=message or "这一节没有再切开。")
            return
        pieces[index:index + 1] = made
        selected[0] = None
        _rebuild_checks()
        _draw()
        _sync_split_buttons()
        status.config(text=message)
        _remember()

    def _split(mode: str) -> None:
        if busy[0]:
            return
        if not path_box[0] or not pieces:
            status.config(text="先在左边选一个音频。")
            return
        index = selected[0]
        if index is None or not (0 <= index < len(pieces)):
            status.config(text="先双击进度条里的一节。没选中就不分割。")
            _sync_split_buttons()
            return
        piece = pieces[index]
        window = (float(piece["start"]), float(piece["end"]))
        depth = int(piece.get("depth") or 0)
        src = path_box[0]
        split_token[0] += 1
        token = split_token[0]
        _set_busy(True)
        status.config(text="正在按停顿分段…" if mode == "silence" else "正在把选中的这一节按句切开…")

        def work() -> None:
            regions = None
            message = ""
            try:
                if mode == "silence":
                    regions, message = _silence_split(src, window)
                else:
                    regions, message = _lyric_split(src, window, language, token, depth)
            except Exception as exc:
                message = f"分段失败：{exc}"
            def done() -> None:
                if not dlg.winfo_exists() or token != split_token[0]:
                    return
                _set_busy(False)
                if not regions or len(regions) <= 1:
                    status.config(text=message or "这一节没有再切开。")
                    return
                _replace_span(index, regions, message, depth)
            try:
                dlg.after(0, done)
            except tk.TclError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _silence_split(src: str, window: tuple[float, float]):
        from utility.minimax_segments import detect_silences

        silences = detect_silences(src, noise_db=-35, min_len=0.35)
        regions = regions_in_window(window[0], window[1], silences)
        if len(regions) <= 1:
            return regions, "这段里没有找到停顿，还是一节。"
        return regions, f"按静音分成 {len(regions)} 节。再双击其中一节，可以继续切。"

    def _lyric_split(src: str, window: tuple[float, float], lang: str, token: int, depth: int):
        import tempfile

        from utility.audio_transcriber import AudioTranscriber

        start, end = window
        grain = lyric_grain(depth)
        fd, wav = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        cache = wav[:-4] + ".srt.json"
        try:
            if not export_audio_piece(src, start, end, 1.0, 0.0, 0.0, wav):
                return None, "这段音频切不出来。"
            if token != split_token[0]:
                return None, ""
            try:
                dlg.after(0, lambda: status.config(
                    text="正在按词对齐，并按停顿切成一句一句…"
                ) if token == split_token[0] else None)
            except tk.TclError:
                return None, ""
            if engine_box[0] is None:
                engine_box[0] = AudioTranscriber(pid or "audio_import", model_size="small", device="cuda")
            transcriber = engine_box[0]
            packed = transcriber.aligned_words(wav, lang or "zh")
            phrases = phrases_from_words(
                packed.get("words") or [],
                pause=grain["pause"],
                max_len=grain["max_len"],
                min_len=grain["min_len"],
                soft=grain["soft"],
            )
            if not phrases:
                phrases = []
                for seg in packed.get("segments") or []:
                    text = str(seg.get("caption") or "").strip()
                    if not text:
                        continue
                    try:
                        phrases.append({
                            "start": float(seg.get("start") or 0.0),
                            "end": float(seg.get("end") or seg.get("start") or 0.0),
                            "text": text,
                        })
                    except (TypeError, ValueError):
                        continue
            if phrases:
                payload = [
                    {
                        "start": phrase["start"],
                        "end": phrase["end"],
                        "duration": phrase["end"] - phrase["start"],
                        "caption": phrase["text"],
                    }
                    for phrase in phrases
                ]
                punctuated = transcriber.punctuate_segments(payload, lang or "zh")
                for phrase, row in zip(phrases, punctuated or []):
                    caption = str((row or {}).get("caption") or "").strip()
                    if caption:
                        phrase["text"] = caption
        except Exception as exc:
            return None, f"按语句分段失败：{exc}"
        finally:
            for leftover in (wav, cache):
                try:
                    os.remove(leftover)
                except OSError:
                    pass
        if token != split_token[0]:
            return None, ""
        sung = []
        for phrase in phrases:
            try:
                seg_start = start + float(phrase["start"])
                seg_end = start + float(phrase["end"])
            except (KeyError, TypeError, ValueError):
                continue
            text = str(phrase.get("text") or "").strip()
            if not text:
                continue
            sung.append({"start": seg_start, "end": max(seg_end, seg_start), "text": text})
        if not sung:
            detail = ""
            if engine_box[0] is not None:
                detail = str(getattr(engine_box[0], "last_error", "") or "").strip()
            return None, "没有转出语句。" + (f" {detail[:160]}" if detail else "")
        regions = regions_from_lyrics(start, end, sung, min_gap=10.0)
        lyric_count = sum(1 for item in regions if item[2] == "歌词")
        bridge_count = sum(1 for item in regions if item[2] == "过门")
        if lyric_count + bridge_count <= 1:
            return regions, "这一节没有再切开。"
        finer = "再细一档，" if depth >= 1 else ""
        return regions, (
            f"{finer}分成 {lyric_count} 句。"
            f"超过 10 秒的过门 {bridge_count} 段。"
            "双击其中一节，可以再切得更细。"
        )

    def _load_path(src: str) -> None:
        _stop_audio()
        split_token[0] += 1
        _set_busy(False)
        load_token[0] += 1
        token = load_token[0]
        seconds = probe_seconds(src)
        if seconds < 0.05:
            path_box[0] = ""
            pieces.clear()
            duration[0] = 0.0
            selected[0] = None
            _rebuild_checks()
            _draw()
            _sync_split_buttons()
            status.config(text="读不出这段音频有多长。")
            return
        saved = load_split_record(record_dir, src, seconds)
        if saved:
            _show_pieces(
                token, src, seconds, saved,
                f"已套用上次的分段，共 {len(saved)} 节。",
            )
            return
        _apply_regions(token, src, seconds, [(0.0, round(seconds, 3))])

    def _load_selected(_event=None) -> None:
        spec = _current_source()
        if not spec or not listbox.curselection():
            return
        name = listbox.get(listbox.curselection()[0])
        src = os.path.join(spec.get("folder") or "", name)
        if not os.path.isfile(src):
            status.config(text="这个文件不在了。")
            return
        _load_path(src)

    listbox.bind("<<ListboxSelect>>", _load_selected)

    def _fade_seconds(flag, var) -> float:
        if not flag.get():
            return 0.0
        try:
            return max(0.0, min(3.0, float(var.get())))
        except (tk.TclError, ValueError, TypeError):
            return 0.0

    def _save() -> None:
        chosen = [piece for piece in pieces if piece.get("on")]
        if not path_box[0]:
            messagebox.showinfo("导入音频", "先选一个音频。", parent=dlg)
            return
        if not chosen:
            messagebox.showinfo("导入音频", "先勾选要留下的几节。单击一节可以先听一下。", parent=dlg)
            return
        volume = float(vol_var.get() or 1.0)
        fade_in = _fade_seconds(fade_in_on, fade_in_sec)
        fade_out = _fade_seconds(fade_out_on, fade_out_sec)
        result[0] = [
            {
                "path": path_box[0],
                "start": float(piece["start"]),
                "end": float(piece["end"]),
                "volume": volume,
                "fade_in": fade_in,
                "fade_out": fade_out,
            }
            for piece in chosen
        ]
        _close()

    def _close() -> None:
        _stop_audio()
        try:
            dlg.grab_release()
        except tk.TclError:
            pass
        dlg.destroy()

    ttk.Button(foot, text="保存选中的几节", command=_save).pack(side=tk.RIGHT, padx=(8, 0))
    ttk.Button(foot, text="取消", command=_close).pack(side=tk.RIGHT)
    def _delete_selected(_event=None):
        focus = dlg.focus_get()
        if focus is not None and focus.winfo_class() in ("TEntry", "Entry", "TSpinbox", "Spinbox", "Text", "Listbox"):
            return
        if busy[0]:
            return "break"
        index = selected[0]
        if index is None or not (0 <= index < len(pieces)):
            status.config(text="先双击选中一节，再按删除键。")
            return "break"
        if len(pieces) < 2:
            status.config(text="只剩一节，不能再并。")
            return "break"
        gone = pieces[index]
        if index > 0:
            kept = pieces[index - 1]
            kept["end"] = gone["end"]
            del pieces[index]
            selected[0] = index - 1
        else:
            kept = pieces[1]
            kept["start"] = gone["start"]
            del pieces[0]
            selected[0] = 0
        _stop_audio()
        _rebuild_checks()
        _draw()
        _sync_split_buttons()
        status.config(text=(
            f"已并成第 {selected[0] + 1} 节 {_fmt(kept['start'])} – {_fmt(kept['end'])}。"
            "少了一节。"
        ))
        _remember()
        return "break"

    def _split_at_pointer(event=None) -> str | None:
        if event is not None and str(getattr(event, "keysym", "") or "").lower() != "s":
            return None
        focus = dlg.focus_get()
        if focus is not None and focus.winfo_class() in ("TEntry", "Entry", "TSpinbox", "Spinbox", "Text", "Listbox"):
            return None
        if busy[0]:
            return "break"
        index = selected[0]
        if index is None or not (0 <= index < len(pieces)):
            status.config(text="先双击选中一节，再把鼠标放在这一节上按 S。")
            return "break"
        if pointer[0] is None:
            status.config(text="先把鼠标放在选中的这一节上，再按 S。")
            return "break"
        piece = pieces[index]
        t = round(_t_of(pointer[0]), 3)
        if not (piece["start"] + 0.3 < t < piece["end"] - 0.3):
            status.config(text="鼠标要放在选中这一节的中间，离两端远一点，再按 S。")
            return "break"
        right = {
            "start": t,
            "end": piece["end"],
            "on": bool(piece.get("on")),
            "label": str(piece.get("label") or ""),
            "depth": int(piece.get("depth") or 0),
        }
        piece["end"] = t
        pieces.insert(index + 1, right)
        _rebuild_checks()
        _draw()
        _sync_split_buttons()
        status.config(text=f"已在 {_fmt(t)} 手工切开。")
        _remember()
        return "break"

    dlg.protocol("WM_DELETE_WINDOW", _close)
    dlg.bind("<Delete>", _delete_selected)
    bar.bind("<Delete>", _delete_selected)
    dlg.bind("<KeyPress>", _split_at_pointer)
    bar.bind("<KeyPress>", _split_at_pointer)

    def _on_source_change(*_a) -> None:
        _fill_list()

    source_var.trace_add("write", _on_source_change)
    _fill_list()
    dlg.wait_window()
    return result[0]
