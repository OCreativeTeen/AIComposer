# -*- coding: utf-8 -*-
"""t518u: Story-level SUNO music style & lyrics dialog (opened from STORY | ... preview)."""
from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk
from typing import Any, Callable, Dict, Optional

from utility import story_suno as ss


def _copy_to_clipboard(widget: tk.Misc, text: str) -> None:
    try:
        widget.clipboard_clear()
        widget.clipboard_append(text)
        widget.update_idletasks()
    except tk.TclError:
        pass


def _fit_laptop_window(win: tk.Toplevel) -> None:
    try:
        sw = max(int(win.winfo_screenwidth()), 800)
        sh = max(int(win.winfo_screenheight()), 600)
    except tk.TclError:
        sw, sh = 1366, 768
    w = min(980, max(760, sw - 80))
    h = min(740, max(580, sh - 90))
    x = max(16, (sw - w) // 2)
    y = max(16, (sh - h) // 2)
    win.geometry(f"{w}x{h}+{x}+{y}")
    win.minsize(min(740, w), min(520, h))


def open_story_suno_dialog(
    parent: tk.Misc,
    video_detail: Dict[str, Any],
    *,
    persist_fn: Optional[Callable[[Dict[str, Any]], bool]] = None,
    analysis_draft: str = "",
    caller: Optional[Callable[[str, str, str], str]] = None,
    channel_path: str = "",
    on_audio_attached: Optional[Callable[[], None]] = None,
    song_maker: Optional[Callable[..., Dict[str, Any]]] = None,
) -> tk.Toplevel:
    """Open the redesigned SUNO dialog bound to ``video_detail`` (one set per story)."""
    bound_story_id = ss.story_id_of(video_detail)
    existing = getattr(parent, "_active_story_suno_dialog", None)
    if existing is not None:
        try:
            if existing.winfo_exists():
                ctl = getattr(existing, "_suno_ctl", None)
                if isinstance(ctl, dict) and ctl.get("story_id") == bound_story_id:
                    existing.deiconify()
                    existing.lift()
                    existing.focus_force()
                    return existing
                if isinstance(ctl, dict) and callable(ctl.get("save_and_close")):
                    ctl["save_and_close"](quiet=True)
                else:
                    existing.destroy()
        except tk.TclError:
            pass

    init_data = ss.load_story_suno(video_detail, analysis_draft=analysis_draft)
    story_title = ss.story_title_of(video_detail) or "未命名故事"
    short_title = (story_title[:36] + "…") if len(story_title) > 36 else story_title

    win = tk.Toplevel(parent)
    win.title(f"SUNO 音乐与歌词 · {short_title}")
    win.transient(parent)
    _fit_laptop_window(win)
    parent._active_story_suno_dialog = win

    state: Dict[str, Any] = {
        "story_id": bound_story_id,
        "closed": False,
        "busy": False,
        "manual_fields": set(init_data.get("manual_fields") or []),
        "syncing_arr": False,
        "syncing_inst": False,
        "fine_open": False,
    }
    ui_queue: "queue.Queue[Callable[[], None]]" = queue.Queue()

    def _poll_ui_queue() -> None:
        if state["closed"]:
            return
        try:
            while True:
                fn = ui_queue.get_nowait()
                try:
                    fn()
                except Exception:
                    pass
        except queue.Empty:
            pass
        try:
            if win.winfo_exists() and not state["closed"]:
                win.after(40, _poll_ui_queue)
        except tk.TclError:
            pass

    win.after(40, _poll_ui_queue)

    main = ttk.Frame(win, padding=8)
    main.pack(fill=tk.BOTH, expand=True)

    # ---- Row 0: Story title + LLM choice + Recommend button ----
    top_bar = ttk.Frame(main)
    top_bar.pack(fill=tk.X, pady=(0, 6))
    ttk.Label(top_bar, text=f"故事：{short_title}", font=("Microsoft YaHei UI", 10, "bold")).pack(
        side=tk.LEFT, padx=(0, 12)
    )

    btn_recommend = ttk.Button(top_bar, text="帮我推荐")
    btn_recommend.pack(side=tk.RIGHT)

    ss.migrate_preferred_llm()
    llm_labels = [lbl for _, lbl in ss.LLM_OPTIONS]
    llm_var = tk.StringVar(master=win, value=ss.LLM_KEY_TO_LABEL[ss.load_story_llm(video_detail)])
    llm_combo = ttk.Combobox(top_bar, textvariable=llm_var, values=llm_labels, state="readonly", width=15)
    llm_combo.pack(side=tk.RIGHT, padx=(4, 8))
    ttk.Label(top_bar, text="模型:").pack(side=tk.RIGHT)

    saved_music = video_detail.get(ss.SUNO_STORAGE_KEY)
    llm_memory = {"remember": bool(isinstance(saved_music, dict) and saved_music.get("llm"))}

    def _remember_llm(value: Any) -> str:
        key = ss.save_preferred_llm(value)
        llm_memory["remember"] = True
        return key

    def _on_llm_change(_event=None) -> None:
        key = _remember_llm(llm_var.get())
        current = video_detail.get(ss.SUNO_STORAGE_KEY)
        if isinstance(current, dict):
            current["llm"] = key
            current["llm_migration"] = ss.SUNO_LLM_MIGRATION_VERSION
            if callable(persist_fn):
                try:
                    persist_fn(video_detail)
                except Exception:
                    pass

    llm_combo.bind("<<ComboboxSelected>>", _on_llm_change)

    # ---- Row 1: Editable content box ----
    content_frame = ttk.LabelFrame(main, text="想表达的内容（默认带入故事摘要，可修改或补充一句话）", padding=5)
    content_frame.pack(fill=tk.X, pady=(0, 6))
    content_txt = scrolledtext.ScrolledText(content_frame, height=4, wrap=tk.WORD, font=("Microsoft YaHei UI", 9))
    content_txt.pack(fill=tk.X, expand=True)
    content_txt.insert("1.0", init_data.get("content", ""))

    reason_var = tk.StringVar(master=win, value=init_data.get("recommend_reason", ""))
    reason_lbl = ttk.Label(content_frame, textvariable=reason_var, foreground="#2a6", wraplength=900, justify=tk.LEFT)
    reason_lbl.pack(fill=tk.X, anchor=tk.W, pady=(3, 0))

    # ---- Row 2: Core 3 selectors + language & vocal ----
    sel_frame = ttk.LabelFrame(main, text="音乐方向（只需选这几项，其余自动匹配）", padding=6)
    sel_frame.pack(fill=tk.X, pady=(0, 6))

    row_a = ttk.Frame(sel_frame)
    row_a.pack(fill=tk.X, pady=(0, 4))

    region_var = tk.StringVar(master=win, value=ss.normalize_area(init_data["region"]))
    style_var = tk.StringVar(master=win, value=init_data["music_style"])
    classic_var = tk.StringVar(master=win, value=ss.normalize_classic(init_data.get("classic"), init_data["music_style"]))
    emotion_var = tk.StringVar(master=win, value=init_data["emotion"])
    rhythm_var = tk.StringVar(master=win, value=init_data["rhythm"])
    layering_var = tk.StringVar(master=win, value=ss.layering_display(init_data["layering"]))

    def _display_layering_write(*_args) -> None:
        current = layering_var.get()
        shown = ss.layering_display(current)
        if current != shown:
            layering_var.set(shown)

    layering_var.trace_add("write", _display_layering_write)
    layering_hint_var = tk.StringVar(master=win, value=ss.layering_info(init_data["layering"])["desc_zh"])
    main_inst_var = tk.StringVar(master=win, value=init_data["main_instruments"])
    aux_var = tk.StringVar(master=win, value=init_data["aux"])
    lang_var = tk.StringVar(master=win, value=init_data["language"])
    vocal_var = tk.StringVar(master=win, value=init_data["vocal"])

    ttk.Label(row_a, text="地域:").pack(side=tk.LEFT)
    region_cb = ttk.Combobox(
        row_a, textvariable=region_var, values=list(ss.AREA_OPTIONS),
        state="readonly", width=10, height=len(ss.AREA_OPTIONS),
    )
    region_cb.pack(side=tk.LEFT, padx=(4, 10))

    ttk.Label(row_a, text="风格:").pack(side=tk.LEFT)
    style_cb = ttk.Combobox(
        row_a, textvariable=style_var, values=list(ss.styles_of_area(region_var.get())),
        state="readonly", width=22, height=14,
    )
    style_cb.pack(side=tk.LEFT, padx=(4, 10))

    ttk.Label(row_a, text="经典:").pack(side=tk.LEFT)
    classic_cb = ttk.Combobox(
        row_a, textvariable=classic_var, values=ss.classics_for_style(style_var.get()),
        state="readonly", width=30, height=10,
    )
    classic_cb.pack(side=tk.LEFT, padx=(4, 0))

    row_a2 = ttk.Frame(sel_frame)
    row_a2.pack(fill=tk.X, pady=(0, 4))

    ttk.Label(row_a2, text="情绪:").pack(side=tk.LEFT)
    emotion_cb = ttk.Combobox(
        row_a2, textvariable=emotion_var, values=ss.EMOTION_OPTIONS_V2,
        state="readonly", width=14, height=len(ss.EMOTION_OPTIONS_V2),
    )
    emotion_cb.pack(side=tk.LEFT, padx=(4, 10))

    ttk.Label(row_a2, text="节奏:").pack(side=tk.LEFT)
    rhythm_cb = ttk.Combobox(
        row_a2, textvariable=rhythm_var, values=ss.rhythm_choices_for_style(style_var.get()),
        state="readonly", width=14, height=24,
    )
    rhythm_cb.pack(side=tk.LEFT, padx=(4, 10))

    ttk.Label(row_a2, text="层次:").pack(side=tk.LEFT)
    layering_cb = ttk.Combobox(
        row_a2, textvariable=layering_var, values=[ss.layering_display(x) for x in ss.layering_choices_for_style(style_var.get())],
        state="readonly", width=22, height=len(ss.LAYERING_OPTIONS),
    )
    layering_cb.pack(side=tk.LEFT, padx=(4, 8))

    layering_hint_lbl = ttk.Label(
        row_a2, textvariable=layering_hint_var, foreground="#555",
        font=("Microsoft YaHei UI", 8),
    )
    layering_hint_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)

    row_b = ttk.Frame(sel_frame)
    row_b.pack(fill=tk.X)

    ttk.Label(row_b, text="主要乐器:").pack(side=tk.LEFT)
    main_inst_btn = ttk.Button(row_b, textvariable=main_inst_var, width=28)
    main_inst_btn.pack(side=tk.LEFT, padx=(4, 10))

    ttk.Label(row_b, text="烘托乐器:").pack(side=tk.LEFT)
    aux_btn = ttk.Button(row_b, textvariable=aux_var, width=22)
    aux_btn.pack(side=tk.LEFT, padx=(4, 10))

    ttk.Label(row_b, text="歌词语言:").pack(side=tk.LEFT)
    lang_cb = ttk.Combobox(row_b, textvariable=lang_var, values=ss.LANGUAGE_OPTIONS, state="normal", width=9)
    lang_cb.pack(side=tk.LEFT, padx=(4, 10))

    ttk.Label(row_b, text="演唱:").pack(side=tk.LEFT)
    vocal_cb = ttk.Combobox(row_b, textvariable=vocal_var, values=ss.VOCAL_OPTIONS, state="readonly", width=9)
    vocal_cb.pack(side=tk.LEFT, padx=(4, 0))

    # ---- Row 3: Auto-mapping summary + collapsible fine-tune ----
    arr_frame = ttk.LabelFrame(main, text="自动编排（前段 / 后段）", padding=5)
    arr_frame.pack(fill=tk.X, pady=(0, 6))

    arr_head = ttk.Frame(arr_frame)
    arr_head.pack(fill=tk.X)
    arr_summary_var = tk.StringVar(master=win, value="")
    arr_summary_lbl = ttk.Label(arr_head, textvariable=arr_summary_var, justify=tk.LEFT, foreground="#333")
    arr_summary_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)

    arr_btns = ttk.Frame(arr_head)
    arr_btns.pack(side=tk.RIGHT, anchor=tk.N)
    btn_toggle_fine = ttk.Button(arr_btns, text="展开微调", width=9)
    btn_toggle_fine.pack(side=tk.LEFT, padx=(4, 4))
    btn_reset_auto = ttk.Button(arr_btns, text="恢复自动", width=9)
    btn_reset_auto.pack(side=tk.LEFT)

    fine_frame = ttk.Frame(arr_frame, padding=(0, 6, 0, 0))
    detail_cbs: Dict[str, ttk.Combobox] = {}
    arr_vars: Dict[str, tk.StringVar] = {}
    for k in ss.ALL_ARRANGEMENT_FIELDS:
        arr_vars[k] = tk.StringVar(master=win, value=init_data["arrangement"].get(k, ""))

    grid_specs = (
        ("前段", "front_melody", "front_bpm", "front_rhythm", "front_instruments", "front_aux"),
        ("后段", "back_melody", "back_bpm", "back_rhythm", "back_instruments", "back_aux"),
    )
    for col in range(7):
        fine_frame.grid_columnconfigure(col, weight=0)
    fine_frame.grid_columnconfigure(2, weight=3)
    fine_frame.grid_columnconfigure(6, weight=1)
    segment_inst_btns: Dict[str, ttk.Button] = {}
    segment_display_vars: Dict[str, tk.StringVar] = {}
    for seg_idx, (sec_lbl, k_mel, k_bpm, k_rhy, k_inst, k_aux) in enumerate(grid_specs):
        r_idx = seg_idx * 2
        ttk.Label(fine_frame, text=sec_lbl, font=("Microsoft YaHei UI", 9, "bold")).grid(
            row=r_idx, column=0, sticky="w", padx=(0, 6), pady=2
        )
        ttk.Label(fine_frame, text="旋律:").grid(row=r_idx, column=1, sticky="e", padx=(0, 2))
        ttk.Entry(fine_frame, textvariable=arr_vars[k_mel], width=18).grid(
            row=r_idx, column=2, sticky="ew", padx=(0, 8), pady=2
        )
        ttk.Label(fine_frame, text="BPM:").grid(row=r_idx, column=3, sticky="e", padx=(0, 2))
        ttk.Entry(fine_frame, textvariable=arr_vars[k_bpm], width=8).grid(
            row=r_idx, column=4, sticky="w", padx=(0, 8), pady=2
        )
        ttk.Label(fine_frame, text="细致节奏:").grid(row=r_idx, column=5, sticky="e", padx=(0, 2))
        detail_cb = ttk.Combobox(
            fine_frame, textvariable=arr_vars[k_rhy],
            values=ss.detail_rhythm_choices(arr_vars[k_rhy].get()),
            state="readonly", width=16, height=len(ss.DETAIL_RHYTHM_OPTIONS) + 1,
        )
        detail_cb.grid(row=r_idx, column=6, sticky="ew", pady=2)
        detail_cbs[k_rhy] = detail_cb

        inst_row = ttk.Frame(fine_frame)
        inst_row.grid(row=r_idx + 1, column=1, columnspan=6, sticky="ew", pady=(0, 4))
        inst_row.grid_columnconfigure(1, weight=1, uniform="segment_inst")
        inst_row.grid_columnconfigure(3, weight=1, uniform="segment_inst")
        for col, (label, key) in enumerate((("主要乐器:", k_inst), ("烘托乐器:", k_aux))):
            display = tk.StringVar(master=win, value="")
            segment_display_vars[key] = display

            def _show_instruments(*_a, k=key) -> None:
                value = ss.instrument_display_zh(arr_vars[k].get()) or "无"
                segment_display_vars[k].set(value if len(value) <= 22 else value[:21] + "…")

            arr_vars[key].trace_add("write", _show_instruments)
            _show_instruments()
            ttk.Label(inst_row, text=label).grid(row=0, column=col * 2, sticky="e", padx=(0 if col == 0 else 8, 2))
            button = ttk.Button(inst_row, textvariable=display, width=22)
            button.grid(row=0, column=col * 2 + 1, sticky="ew")
            segment_inst_btns[key] = button

    def _open_instrument_picker(role: str, segment_key: str = "") -> None:
        var = main_inst_var if role == "primary" else aux_var
        key = "main_instruments" if role == "primary" else "aux"
        lo, hi = (2, 4) if role == "primary" else (0, 3)
        if segment_key:
            var = arr_vars[segment_key]
            key = segment_key
            chosen = ss.segment_instrument_list(var.get())
            # Keep migrated selections editable without discarding saved items.
            hi = max(hi, len(chosen))
            if role == "primary":
                lo = min(lo, len(chosen))
        else:
            chosen = ss.normalize_instrument_list(var.get(), limit=hi)
        pop = tk.Toplevel(win)
        title = f"主要乐器（选 {lo}–{hi} 个）" if role == "primary" else f"烘托乐器（选 {lo}–{hi} 个）"
        if segment_key:
            title = ("前段 · " if segment_key.startswith("front") else "后段 · ") + title
        pop.title(title)
        pop.transient(win)
        pop.geometry("760x520")
        body = ttk.Frame(pop, padding=8)
        body.pack(fill=tk.BOTH, expand=True)
        canvas = tk.Canvas(body, highlightthickness=0)
        scroll = ttk.Scrollbar(body, orient=tk.VERTICAL, command=canvas.yview)
        inner = ttk.Frame(canvas)
        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        checks: Dict[str, tk.BooleanVar] = {}
        groups = ss.instrument_choices(style_var.get(), role)
        known = {name for _g, names in groups for name in names}
        custom = [n for n in chosen if n not in known]
        if custom:
            groups = list(groups) + [("自定义（旧内容保留）", custom)]
        col_count = 4
        row = 0
        for title, names in groups:
            ttk.Label(inner, text=title, font=("Microsoft YaHei UI", 9, "bold")).grid(
                row=row, column=0, columnspan=col_count, sticky="w", pady=(8, 2)
            )
            row += 1
            for i, name in enumerate(names):
                bv = tk.BooleanVar(master=pop, value=name in chosen)
                checks[name] = bv
                ttk.Checkbutton(inner, text=name, variable=bv).grid(
                    row=row + i // col_count, column=i % col_count, sticky="w", padx=4, pady=1
                )
            row += (len(names) + col_count - 1) // col_count
        hint = tk.StringVar(master=pop, value="")
        ttk.Label(pop, textvariable=hint, foreground="#a40").pack(anchor="w", padx=10)

        def _ok() -> None:
            picked = [name for name, bv in checks.items() if bv.get()]
            if not (lo <= len(picked) <= hi):
                hint.set(f"请选择 {lo}–{hi} 个，当前 {len(picked)} 个。")
                return
            state["syncing_inst"] = True
            try:
                var.set(ss.join_instruments(picked))
            finally:
                state["syncing_inst"] = False
            state["manual_fields"].add(key)
            _recompute_arrangement()
            pop.destroy()

        btns = ttk.Frame(pop, padding=8)
        btns.pack(fill=tk.X)
        ttk.Button(btns, text="确定", command=_ok).pack(side=tk.RIGHT)
        ttk.Button(btns, text="取消", command=pop.destroy).pack(side=tk.RIGHT, padx=(0, 6))

    main_inst_btn.configure(command=lambda: _open_instrument_picker("primary"))
    aux_btn.configure(command=lambda: _open_instrument_picker("secondary"))
    for _k, _button in segment_inst_btns.items():
        _button.configure(
            command=lambda k=_k: _open_instrument_picker(
                "secondary" if k in ss.SEGMENT_AUX_FIELDS else "primary", segment_key=k
            )
        )

    def _fit_summary(_event=None) -> None:
        available = arr_frame.winfo_width() - arr_btns.winfo_reqwidth() - 28
        if available > 100:
            arr_summary_lbl.configure(wraplength=available)

    arr_frame.bind("<Configure>", _fit_summary, add="+")

    def _current_arrangement_dict() -> Dict[str, str]:
        return {k: arr_vars[k].get().strip() for k in ss.ALL_ARRANGEMENT_FIELDS}

    def _refresh_summary() -> None:
        arr_summary_var.set(
            ss.format_arrangement_summary(
                _current_arrangement_dict(),
                region_var.get(),
                emotion_var.get(),
                rhythm_var.get(),
                vocal_var.get(),
            )
        )

    def _on_arr_var_write(field_key: str) -> None:
        if state["syncing_arr"]:
            return
        state["manual_fields"].add(field_key)
        _refresh_summary()

    for _fk in ss.ALL_ARRANGEMENT_FIELDS:
        arr_vars[_fk].trace_add("write", lambda *_a, fk=_fk: _on_arr_var_write(fk))

    def _recompute_arrangement() -> None:
        basis = (rhythm_var.get(), layering_var.get(), style_var.get())
        keep_detail = state.get("detail_basis") == basis
        state["detail_basis"] = basis
        auto_arr = ss.compute_auto_arrangement_v2(
            style_var.get(), emotion_var.get(), rhythm_var.get(), layering_var.get(),
            main_inst_var.get(), aux_var.get(), vocal_var.get(),
            front_detail=arr_vars["front_rhythm"].get() if keep_detail or "front_rhythm" in state["manual_fields"] else "",
            back_detail=arr_vars["back_rhythm"].get() if keep_detail or "back_rhythm" in state["manual_fields"] else "",
        )
        merged = ss.merge_manual_overrides(auto_arr, _current_arrangement_dict(), state["manual_fields"])
        state["syncing_arr"] = True
        try:
            for k in ss.ALL_ARRANGEMENT_FIELDS:
                arr_vars[k].set(merged.get(k, ""))
        finally:
            state["syncing_arr"] = False
        _refresh_summary()

    def _restore_auto() -> None:
        state["manual_fields"].clear()
        main, aux = ss.style_instruments(style_var.get())
        state["syncing_inst"] = True
        try:
            main_inst_var.set(main)
            aux_var.set(aux)
        finally:
            state["syncing_inst"] = False
        rhythm_var.set(ss.auto_rhythm_for(style_var.get(), emotion_var.get()))
        layering_var.set(ss.auto_layering_for(emotion_var.get()))
        state["detail_basis"] = None
        for key in ("front_rhythm", "back_rhythm"):
            if key in detail_cbs:
                detail_cbs[key].configure(values=ss.detail_rhythm_choices(arr_vars[key].get()))
        _recompute_arrangement()

    def _toggle_fine() -> None:
        state["fine_open"] = not state["fine_open"]
        if state["fine_open"]:
            fine_frame.pack(fill=tk.X, expand=False)
            btn_toggle_fine.configure(text="收起微调")
        else:
            fine_frame.pack_forget()
            btn_toggle_fine.configure(text="展开微调")

    btn_toggle_fine.configure(command=_toggle_fine)
    btn_reset_auto.configure(command=_restore_auto)

    # ---- Row 4: Action bar (Generate / Rewrite lyrics only) ----
    act_bar = ttk.Frame(main)
    act_bar.pack(fill=tk.X, pady=(0, 6))

    btn_generate = ttk.Button(act_bar, text="生成提示词和歌词")
    btn_generate.pack(side=tk.LEFT, padx=(0, 8))

    btn_make_song = ttk.Button(act_bar, text="生成歌曲")
    btn_make_song.pack(side=tk.LEFT, padx=(0, 8))

    btn_rewrite_lyrics = ttk.Button(act_bar, text="仅重写歌词")
    btn_rewrite_lyrics.pack(side=tk.LEFT, padx=(0, 8))

    ttk.Label(act_bar, text="重写要求:").pack(side=tk.LEFT)
    rewrite_note_var = tk.StringVar(master=win, value="")
    ttk.Entry(act_bar, textvariable=rewrite_note_var, width=38).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 0))

    # ---- Row 5: Title + Two copyable output boxes ----
    title_row = ttk.Frame(main)
    title_row.pack(fill=tk.X, pady=(0, 4))
    ttk.Label(title_row, text="歌名:").pack(side=tk.LEFT)
    title_var = tk.StringVar(master=win, value=init_data.get("title", ""))
    ttk.Entry(title_row, textvariable=title_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 6))
    btn_copy_title = ttk.Button(title_row, text="复制歌名", width=9)
    btn_copy_title.pack(side=tk.RIGHT)

    out_frame = ttk.Frame(main)
    out_frame.pack(fill=tk.BOTH, expand=True)
    out_frame.grid_columnconfigure(0, weight=42)
    out_frame.grid_columnconfigure(1, weight=58)
    out_frame.grid_rowconfigure(0, weight=1)

    # Left: Style prompt
    style_box = ttk.LabelFrame(out_frame, text="Suno 风格描述 (英文)", padding=5)
    style_box.grid(row=0, column=0, sticky="nsew", padx=(0, 4))
    style_top = ttk.Frame(style_box)
    style_top.pack(fill=tk.X, pady=(0, 3))
    style_count_var = tk.StringVar(master=win, value="0 / 1000")
    style_count_lbl = ttk.Label(style_top, textvariable=style_count_var)
    style_count_lbl.pack(side=tk.LEFT)
    btn_copy_style = ttk.Button(style_top, text="复制风格", width=9)
    btn_copy_style.pack(side=tk.RIGHT)
    style_txt = scrolledtext.ScrolledText(style_box, height=11, wrap=tk.WORD, font=("Consolas", 9))
    style_txt.pack(fill=tk.BOTH, expand=True)
    style_txt.insert("1.0", init_data.get("style", ""))

    # Right: Lyrics / Instrumental cues
    lyrics_box = ttk.LabelFrame(out_frame, text="歌词", padding=5)
    lyrics_box.grid(row=0, column=1, sticky="nsew", padx=(4, 0))
    lyrics_top = ttk.Frame(lyrics_box)
    lyrics_top.pack(fill=tk.X, pady=(0, 3))
    lyrics_count_var = tk.StringVar(master=win, value="0 / 5000")
    lyrics_count_lbl = ttk.Label(lyrics_top, textvariable=lyrics_count_var)
    lyrics_count_lbl.pack(side=tk.LEFT)
    btn_copy_lyrics = ttk.Button(lyrics_top, text="复制歌词", width=9)
    btn_copy_lyrics.pack(side=tk.RIGHT)
    lyrics_txt = scrolledtext.ScrolledText(lyrics_box, height=11, wrap=tk.WORD, font=("Microsoft YaHei UI", 9))
    lyrics_txt.pack(fill=tk.BOTH, expand=True)
    lyrics_txt.insert("1.0", init_data.get("lyrics", ""))

    # ---- Row 6: Bottom status & Save/Close ----
    bot_bar = ttk.Frame(main)
    bot_bar.pack(fill=tk.X, pady=(6, 0))
    status_var = tk.StringVar(master=win, value="就绪（点击「帮我推荐」或直接「生成提示词和歌词」）")
    ttk.Label(bot_bar, textvariable=status_var, foreground="#444").pack(side=tk.LEFT, fill=tk.X, expand=True)
    btn_close = ttk.Button(bot_bar, text="关闭", width=8)
    btn_close.pack(side=tk.RIGHT)
    btn_save = ttk.Button(bot_bar, text="保存", width=8)
    btn_save.pack(side=tk.RIGHT, padx=(0, 6))

    # ---- Helpers ----
    def _update_counts(_event=None) -> None:
        st_len = len(style_txt.get("1.0", "end-1c").strip())
        ly_len = len(lyrics_txt.get("1.0", "end-1c").strip())
        style_count_var.set(f"{st_len} / {ss.STYLE_HARD_MAX}（建议 {ss.STYLE_TARGET_MIN}-{ss.STYLE_TARGET_MAX}）")
        if st_len > ss.STYLE_HARD_MAX:
            style_count_lbl.configure(foreground="#c00")
        elif ss.STYLE_TARGET_MIN <= st_len <= ss.STYLE_TARGET_MAX:
            style_count_lbl.configure(foreground="#187a38")
        else:
            style_count_lbl.configure(foreground="#666")
        lyrics_count_var.set(f"{ly_len} / {ss.LYRICS_HARD_MAX}")
        lyrics_count_lbl.configure(foreground="#c00" if ly_len > ss.LYRICS_HARD_MAX else "#666")

    def _sync_instrumental_label(*_a) -> None:
        if ss.is_instrumental(vocal_var.get(), lang_var.get()):
            lyrics_box.configure(text="器乐段落标签（纯音乐，无歌词）")
            btn_copy_lyrics.configure(text="复制标签")
        else:
            lyrics_box.configure(text="歌词")
            btn_copy_lyrics.configure(text="复制歌词")

    def _on_selector_change(_event=None) -> None:
        _recompute_arrangement()
        _sync_instrumental_label()

    def _update_layering_hint() -> None:
        layering_hint_var.set(ss.layering_info(layering_var.get())["desc_zh"])

    def _refresh_cascade_lists() -> None:
        style_cb.configure(values=list(ss.styles_of_area(region_var.get())))
        classic_cb.configure(values=ss.classics_for_style(style_var.get()))
        rhythm_cb.configure(values=ss.rhythm_choices_for_style(style_var.get()))
        layering_cb.configure(values=[ss.layering_display(x) for x in ss.layering_choices_for_style(style_var.get())])

    def _apply_style_defaults() -> None:
        """Style changed by the user: reset instruments, rhythm and layering to the new style."""
        main, aux = ss.style_instruments(style_var.get())
        state["syncing_inst"] = True
        try:
            main_inst_var.set(main)
            aux_var.set(aux)
        finally:
            state["syncing_inst"] = False
        rhythm_var.set(ss.auto_rhythm_for(style_var.get(), emotion_var.get()))
        layering_var.set(ss.auto_layering_for(emotion_var.get()))
        _update_layering_hint()
        state["manual_fields"].difference_update({"main_instruments", "aux", "front_rhythm", "back_rhythm"})
        state["detail_basis"] = None

    def _on_area_selected(_event=None) -> None:
        area = ss.normalize_area(region_var.get())
        region_var.set(area)
        style_var.set(ss.styles_of_area(area)[0])
        classic_var.set(ss.CLASSIC_NONE)
        state["manual_fields"].add("region")
        state["manual_fields"].difference_update({"music_style", "classic"})
        _apply_style_defaults()
        _refresh_cascade_lists()
        _on_selector_change()

    def _on_style_selected(_event=None) -> None:
        style = ss.normalize_style(style_var.get(), region_var.get())
        style_var.set(style)
        region_var.set(ss.STYLE_AREA[style])
        classic_var.set(ss.CLASSIC_NONE)
        state["manual_fields"].update({"region", "music_style"})
        state["manual_fields"].discard("classic")
        _apply_style_defaults()
        _refresh_cascade_lists()
        _on_selector_change()

    def _on_classic_selected(_event=None) -> None:
        # Classic adds vocal & era descriptors only; instruments do NOT change.
        cls = ss.normalize_classic(classic_var.get(), style_var.get())
        classic_var.set(cls)
        if cls != ss.CLASSIC_NONE:
            state["manual_fields"].update({"region", "music_style", "classic"})
            ci = ss.classic_info(cls)
            if ci:
                status_var.set(f"已选经典参考：{cls}（仅融入声线与年代质感，乐器保持不变）")
        else:
            state["manual_fields"].discard("classic")
        _refresh_summary()

    def _on_emotion_selected(_event=None) -> None:
        if "rhythm" not in state["manual_fields"]:
            rhythm_var.set(ss.auto_rhythm_for(style_var.get(), emotion_var.get()))
        if "layering" not in state["manual_fields"]:
            layering_var.set(ss.auto_layering_for(emotion_var.get()))
            _update_layering_hint()
        _on_selector_change()

    def _on_rhythm_selected(_event=None) -> None:
        state["manual_fields"].add("rhythm")
        _on_selector_change()

    def _on_layering_selected(_event=None) -> None:
        state["manual_fields"].add("layering")
        _update_layering_hint()
        auto_voc = ss.layering_auto_vocal(layering_var.get())
        if auto_voc and "vocal" not in state["manual_fields"]:
            vocal_var.set(auto_voc)
        _on_selector_change()

    def _on_vocal_selected(_event=None) -> None:
        state["manual_fields"].add("vocal")
        _on_selector_change()

    def _on_inst_write(key: str) -> None:
        if state.get("syncing_inst"):
            return
        state["manual_fields"].add(key)
        _recompute_arrangement()

    region_cb.bind("<<ComboboxSelected>>", _on_area_selected)
    style_cb.bind("<<ComboboxSelected>>", _on_style_selected)
    classic_cb.bind("<<ComboboxSelected>>", _on_classic_selected)
    emotion_cb.bind("<<ComboboxSelected>>", _on_emotion_selected)
    rhythm_cb.bind("<<ComboboxSelected>>", _on_rhythm_selected)
    layering_cb.bind("<<ComboboxSelected>>", _on_layering_selected)
    vocal_cb.bind("<<ComboboxSelected>>", _on_vocal_selected)
    def _on_detail_selected(key: str) -> None:
        state["manual_fields"].add(key)
        _refresh_summary()

    for _dk in ("front_rhythm", "back_rhythm"):
        detail_cbs[_dk].bind("<<ComboboxSelected>>", lambda _e=None, k=_dk: _on_detail_selected(k))
    main_inst_var.trace_add("write", lambda *_a: _on_inst_write("main_instruments"))
    aux_var.trace_add("write", lambda *_a: _on_inst_write("aux"))
    lang_cb.bind("<<ComboboxSelected>>", lambda _e=None: _sync_instrumental_label())
    lang_cb.bind("<FocusOut>", lambda _e=None: _sync_instrumental_label())
    style_txt.bind("<KeyRelease>", _update_counts)
    lyrics_txt.bind("<KeyRelease>", _update_counts)

    def _collect_state() -> Dict[str, Any]:
        data = {
            "content": content_txt.get("1.0", "end-1c").strip(),
            "region": region_var.get(),
            "music_style": style_var.get(),
            "classic": classic_var.get(),
            "emotion": emotion_var.get(),
            "rhythm": rhythm_var.get(),
            "layering": layering_var.get(),
            "main_instruments": main_inst_var.get().strip(),
            "aux": aux_var.get().strip(),
            "legacy_region": init_data.get("legacy_region", ""),
            "language": lang_var.get().strip() or "中文",
            "vocal": vocal_var.get(),
            "arrangement": _current_arrangement_dict(),
            "manual_fields": sorted(state["manual_fields"]),
            "recommend_reason": reason_var.get().strip(),
            "title": title_var.get().strip(),
            "style": style_txt.get("1.0", "end-1c").strip(),
            "lyrics": lyrics_txt.get("1.0", "end-1c").strip(),
        }
        if llm_memory["remember"]:
            data["llm"] = ss.normalize_llm_key(llm_var.get())
        return data

    def _save(quiet: bool = False) -> bool:
        if state["closed"]:
            return False
        try:
            if not win.winfo_exists():
                return False
            data = _collect_state()
        except tk.TclError:
            return False
        ss.save_story_suno(video_detail, data)
        ok = True
        if callable(persist_fn):
            try:
                ok = bool(persist_fn(video_detail))
            except Exception as exc:
                ok = False
                if not quiet:
                    messagebox.showerror("保存失败", f"写入故事列表失败：{exc}", parent=win)
        if ok and not quiet:
            status_var.set("已保存到当前故事")
        return ok

    def _set_busy(flag: bool, msg: str = "") -> None:
        state["busy"] = flag
        st = "disabled" if flag else "normal"
        for b in (btn_recommend, btn_generate, btn_make_song, btn_rewrite_lyrics):
            try:
                b.configure(state=st)
            except tk.TclError:
                pass
        if msg:
            status_var.set(msg)

    def _still_valid() -> bool:
        if state["closed"]:
            return False
        try:
            return bool(win.winfo_exists()) and state["story_id"] == bound_story_id
        except tk.TclError:
            return False

    def _caller_for(provider: str) -> Optional[Callable[[str, str, str], str]]:
        """Open the existing manual window on the Tk thread; the worker only waits."""
        if caller is not None or provider != "manual":
            return caller

        def _manual_caller(prov: str, system_prompt: str, user_prompt: str) -> str:
            if state["closed"]:
                raise ss.ManualCancelled("SUNO 窗口已关闭。")
            if threading.current_thread() is threading.main_thread():
                return ss.call_suno_llm(prov, system_prompt, user_prompt)

            finished = threading.Event()
            result: Dict[str, Any] = {}

            def _show() -> None:
                try:
                    if not _still_valid():
                        raise ss.ManualCancelled("SUNO 窗口已关闭。")
                    result["text"] = ss.call_suno_llm(prov, system_prompt, user_prompt)
                except Exception as exc:
                    result["error"] = exc
                finally:
                    finished.set()

            ui_queue.put(_show)
            while not finished.wait(0.1):
                if state["closed"]:
                    raise ss.ManualCancelled("SUNO 窗口已关闭。")
            if "error" in result:
                raise result["error"]
            return result["text"]

        return _manual_caller

    def _on_destroy(event: Any) -> None:
        if getattr(event, "widget", None) is win:
            state["closed"] = True

    win.bind("<Destroy>", _on_destroy, add="+")

    def _on_recommend() -> None:
        if state["busy"]:
            return
        content = content_txt.get("1.0", "end-1c").strip()
        if not content:
            messagebox.showwarning("提示", "请先在「想表达的内容」里写一点内容。", parent=win)
            return
        provider = ss.normalize_llm_key(llm_var.get())
        _remember_llm(provider)
        _set_busy(True, f"正在用 {ss.LLM_KEY_TO_LABEL[provider]} 推荐音乐方向…")
        meta = {
            "title": story_title,
            "topic_category": video_detail.get("topic_category", ""),
            "setting_region": video_detail.get("setting_region", ""),
            "setting_era": video_detail.get("setting_era", ""),
        }

        anchors: Dict[str, str] = {}
        kept_anchors: set = set()
        if "region" in state["manual_fields"]:
            anchors["region"] = region_var.get()
            kept_anchors.add("region")
        if "music_style" in state["manual_fields"]:
            anchors["style"] = style_var.get()
            kept_anchors.update({"region", "music_style"})
        if "classic" in state["manual_fields"] and classic_var.get() != ss.CLASSIC_NONE:
            anchors["classic"] = classic_var.get()
            kept_anchors.update({"region", "music_style", "classic"})

        use_caller = _caller_for(provider)

        def work() -> None:
            try:
                rec = ss.recommend_suno_options(
                    provider, content, story_meta=meta, caller=use_caller,
                    scene_context=ss.condense_scene_json(video_detail),
                    anchors=anchors or None,
                )
                err = None
            except Exception as exc:
                rec = None
                err = exc

            def done() -> None:
                if not _still_valid():
                    return
                _set_busy(False)
                if err is not None:
                    if isinstance(err, ss.ManualCancelled):
                        status_var.set(str(err))
                        return
                    status_var.set(f"推荐失败：{err}")
                    messagebox.showerror("推荐失败", str(err), parent=win)
                    return
                # 帮我推荐：保留用户手动锚定的地域/风格/经典，其余全部重新选
                state["manual_fields"].clear()
                state["manual_fields"].update(kept_anchors)
                state["syncing_inst"] = True
                try:
                    region_var.set(rec["region"])
                    style_var.set(rec["music_style"])
                    classic_var.set(rec.get("classic", ss.CLASSIC_NONE))
                    emotion_var.set(rec["emotion"])
                    rhythm_var.set(rec["rhythm"])
                    layering_var.set(rec["layering"])
                    vocal_var.set(rec["vocal"])
                    main_inst_var.set(rec["main_instruments"])
                    aux_var.set(rec["aux"])
                finally:
                    state["syncing_inst"] = False
                state["manual_fields"].clear()
                state["manual_fields"].update(kept_anchors)
                _refresh_cascade_lists()
                _update_layering_hint()
                reason_var.set(f"推荐理由：{rec['reason']}" if rec.get("reason") else "")
                _recompute_arrangement()
                state["syncing_arr"] = True
                try:
                    if rec.get("front_detail"):
                        arr_vars["front_rhythm"].set(rec["front_detail"])
                    if rec.get("back_detail"):
                        arr_vars["back_rhythm"].set(rec["back_detail"])
                finally:
                    state["syncing_arr"] = False
                _refresh_summary()
                _sync_instrumental_label()
                _save(quiet=True)
                status_var.set("已填入推荐选项，可微调后生成")

            ui_queue.put(done)

        threading.Thread(target=work, name="story-suno-recommend", daemon=True).start()

    def _on_generate() -> None:
        if state["busy"]:
            return
        content = content_txt.get("1.0", "end-1c").strip()
        if not content:
            messagebox.showwarning("提示", "请先填写「想表达的内容」。", parent=win)
            return
        provider = ss.normalize_llm_key(llm_var.get())
        _remember_llm(provider)
        reg = region_var.get()
        emo = emotion_var.get()
        rhy = rhythm_var.get()
        lang = lang_var.get().strip() or "中文"
        voc = vocal_var.get()
        arr = _current_arrangement_dict()
        extra = rewrite_note_var.get().strip()
        mstyle = style_var.get()
        cls_val = classic_var.get()
        lay = layering_var.get()
        main_i = main_inst_var.get().strip()
        aux_i = aux_var.get().strip()
        _set_busy(True, f"正在用 {ss.LLM_KEY_TO_LABEL[provider]} 生成风格描述和歌词…")

        use_caller = _caller_for(provider)

        def work() -> None:
            try:
                res = ss.generate_suno_pair(
                    provider, content, reg, emo, rhy, lang, voc, arr, extra_note=extra, caller=use_caller,
                    music_style=mstyle, classic=cls_val, layering=lay, main_instruments=main_i, aux=aux_i,
                )
                err = None
            except Exception as exc:
                res = None
                err = exc

            def done() -> None:
                if not _still_valid():
                    return
                _set_busy(False)
                if err is not None:
                    if isinstance(err, ss.ManualCancelled):
                        status_var.set(str(err))
                        return
                    status_var.set(f"生成失败：{err}")
                    messagebox.showerror("生成失败", str(err), parent=win)
                    return
                if res.get("title"):
                    title_var.set(res["title"])
                style_txt.delete("1.0", tk.END)
                style_txt.insert("1.0", res["style"])
                lyrics_txt.delete("1.0", tk.END)
                lyrics_txt.insert("1.0", res["lyrics"])
                _update_counts()
                _save(quiet=True)
                note = "（超长已自动精简）" if res.get("style_rewritten") else ""
                status_var.set(f"生成完成并已保存{note}")

            ui_queue.put(done)

        threading.Thread(target=work, name="story-suno-generate", daemon=True).start()

    def _on_make_song() -> None:
        if state["busy"]:
            return
        style = style_txt.get("1.0", "end-1c").strip()
        lyrics = lyrics_txt.get("1.0", "end-1c").strip()
        title = title_var.get().strip() or story_title
        instrumental = ss.is_instrumental(vocal_var.get(), lang_var.get())
        if not style:
            messagebox.showwarning("提示", "请先点「生成提示词和歌词」或填写 Suno 风格描述。", parent=win)
            return
        if not instrumental and not lyrics:
            messagebox.showwarning("提示", "当前不是纯音乐模式且歌词为空，请先生成或填写歌词，或将演唱改为「纯音乐」。", parent=win)
            return
        _set_busy(True, "正在连接 Chrome（ocreativeteen）准备在 Suno 生成歌曲…")

        def _status(msg: str) -> None:
            ui_queue.put(lambda m=str(msg): _still_valid() and status_var.set(m))

        def work() -> None:
            try:
                if callable(song_maker):
                    res = song_maker(
                        style=style, lyrics=lyrics, title=title,
                        instrumental=instrumental, status=_status, timeout_s=360.0,
                    )
                else:
                    from utility import story_suno_cdp as suno_cdp

                    res = suno_cdp.make_song(
                        style=style, lyrics=lyrics, title=title,
                        instrumental=instrumental, status=_status, timeout_s=360.0,
                    )
                clips = list((res or {}).get("clips") or [])
                if (res or {}).get("dry_run"):
                    attached = []
                else:
                    if not clips:
                        raise RuntimeError("Suno 没有返回可下载的歌曲片段。")
                    attached = ss.attach_suno_clips_to_story(
                        video_detail, clips, title=title, channel_path=channel_path,
                    )
                err = None
            except Exception as exc:
                res = None
                attached = []
                err = exc

            def done() -> None:
                if not _still_valid():
                    return
                _set_busy(False)
                if err is not None:
                    status_var.set(f"生成歌曲失败：{err}")
                    messagebox.showerror("生成歌曲失败", str(err), parent=win)
                    return
                if (res or {}).get("dry_run"):
                    status_var.set("Suno 填表检查完成（试跑模式，未点 Create）")
                    return
                _save(quiet=True)
                if callable(on_audio_attached):
                    try:
                        on_audio_attached()
                    except Exception:
                        pass
                names = "、".join(os.path.basename(c["path"]) for c in attached)
                status_var.set(f"已下载并挂到本故事音频原材料（{len(attached)} 首）：{names}")

            ui_queue.put(done)

        threading.Thread(target=work, name="story-suno-make-song", daemon=True).start()

    def _on_rewrite_lyrics() -> None:
        if state["busy"]:
            return
        content = content_txt.get("1.0", "end-1c").strip()
        style = style_txt.get("1.0", "end-1c").strip()
        cur_lyrics = lyrics_txt.get("1.0", "end-1c").strip()
        if not style and not content:
            messagebox.showwarning("提示", "请先有风格描述或想表达的内容。", parent=win)
            return
        provider = ss.normalize_llm_key(llm_var.get())
        _remember_llm(provider)
        lang = lang_var.get().strip() or "中文"
        voc = vocal_var.get()
        note = rewrite_note_var.get().strip()
        lay = layering_var.get()
        cls_val = classic_var.get()
        rewrite_style_name = style_var.get()
        _set_busy(True, f"正在用 {ss.LLM_KEY_TO_LABEL[provider]} 重写歌词…")

        use_caller = _caller_for(provider)

        def work() -> None:
            try:
                new_lyrics = ss.rewrite_suno_lyrics(
                    provider, content, style, cur_lyrics, lang, voc, instruction=note, caller=use_caller,
                    layering=lay, classic=cls_val, music_style=rewrite_style_name,
                )
                err = None
            except Exception as exc:
                new_lyrics = None
                err = exc

            def done() -> None:
                if not _still_valid():
                    return
                _set_busy(False)
                if err is not None:
                    if isinstance(err, ss.ManualCancelled):
                        status_var.set(str(err))
                        return
                    status_var.set(f"重写失败：{err}")
                    messagebox.showerror("重写歌词失败", str(err), parent=win)
                    return
                lyrics_txt.delete("1.0", tk.END)
                lyrics_txt.insert("1.0", new_lyrics)
                _update_counts()
                _save(quiet=True)
                status_var.set("歌词已重写并保存")

            ui_queue.put(done)

        threading.Thread(target=work, name="story-suno-rewrite", daemon=True).start()

    def _save_and_close(quiet: bool = True) -> None:
        if state["closed"]:
            return
        _save(quiet=quiet)
        state["closed"] = True
        if getattr(parent, "_active_story_suno_dialog", None) is win:
            parent._active_story_suno_dialog = None
        ctx = getattr(parent, "_summary_drop_ctx", None)
        if isinstance(ctx, dict) and ctx.get("before_story_switch_suno") is _before_switch:
            ctx.pop("before_story_switch_suno", None)
        try:
            if win.winfo_exists():
                win.destroy()
        except tk.TclError:
            pass

    def _before_switch() -> None:
        _save_and_close(quiet=True)

    ctx = getattr(parent, "_summary_drop_ctx", None)
    if isinstance(ctx, dict):
        ctx["before_story_switch_suno"] = _before_switch

    btn_recommend.configure(command=_on_recommend)
    btn_generate.configure(command=_on_generate)
    btn_make_song.configure(command=_on_make_song)
    btn_rewrite_lyrics.configure(command=_on_rewrite_lyrics)
    btn_copy_title.configure(command=lambda: (_copy_to_clipboard(win, title_var.get().strip()), status_var.set("已复制歌名")))
    btn_copy_style.configure(command=lambda: (_copy_to_clipboard(win, style_txt.get("1.0", "end-1c").strip()), status_var.set("已复制风格描述")))
    btn_copy_lyrics.configure(command=lambda: (_copy_to_clipboard(win, lyrics_txt.get("1.0", "end-1c").strip()), status_var.set("已复制歌词")))
    btn_save.configure(command=lambda: _save(quiet=False))
    btn_close.configure(command=lambda: _save_and_close(quiet=True))
    win.protocol("WM_DELETE_WINDOW", lambda: _save_and_close(quiet=True))

    _refresh_summary()
    _sync_instrumental_label()
    _update_counts()

    win._suno_ctl = {
        "story_id": bound_story_id,
        "save": _save,
        "save_and_close": _save_and_close,
        "restore_auto": _restore_auto,
        "toggle_fine": _toggle_fine,
        "recompute": _recompute_arrangement,
        "vars": {
            "llm": llm_var,
            "region": region_var,
            "music_style": style_var,
            "classic": classic_var,
            "emotion": emotion_var,
            "rhythm": rhythm_var,
            "layering": layering_var,
            "layering_hint": layering_hint_var,
            "main_instruments": main_inst_var,
            "aux": aux_var,
            "language": lang_var,
            "vocal": vocal_var,
            "title": title_var,
            "reason": reason_var,
            "status": status_var,
            "summary": arr_summary_var,
            "arr": arr_vars,
            "rewrite_note": rewrite_note_var,
        },
        "widgets": {
            "content": content_txt,
            "region_cb": region_cb,
            "llm_cb": llm_combo,
            "style_cb": style_cb,
            "classic_cb": classic_cb,
            "rhythm_cb": rhythm_cb,
            "layering_cb": layering_cb,
            "style": style_txt,
            "lyrics": lyrics_txt,
            "lyrics_box": lyrics_box,
            "fine_frame": fine_frame,
            "segment_inst_btns": segment_inst_btns,
            "btn_recommend": btn_recommend,
            "btn_generate": btn_generate,
            "btn_make_song": btn_make_song,
            "btn_rewrite_lyrics": btn_rewrite_lyrics,
        },
        "state": state,
    }
    return win
