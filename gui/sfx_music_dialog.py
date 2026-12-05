# -*- coding: utf-8 -*-
"""t470u: 本场内容「音效」窗口。

选覆盖几场（1 默认 / 2 / 3，从当前场起）→ 显示总长度 →「Strata 分析」（地域 / 时代 / 舞台 + 每一场的视觉和讲话动作）
→ 配置表出乐器和风格 → 可改的 Suno 提示。
t471u:「生成 (Suno)」在后台线程里打开 llm_api 手动窗口（cli_kind="suno"，CLI自动 驱动 9222 Chrome 里的 suno.com），
生成的 2 个 mp3 移进项目 media，第一个是默认 sfx_music_audio。
t472u: Suno 下到 Windows「下载」的 mp3 拷进项目 media，改名 soundeffect_<场景id>_<序号>.mp3，直接挂到本场（「编辑片段」的音频来源「音效」里可选）；去掉「导入音频…」；加「下载最新 2 个」（不生成，只把 Suno 最上面 2 个下载挂上）。
t474u: 覆盖 2 / 3 场时最后那一场的秒数可调（− / + 按钮、下拉，或在窗口里按键盘 − / +；焦点在两个文字框里时不拦），
说明文字写清每一场用了多少；秒数一改就重拼提示（提示是你改过的就只换秒数）。去掉「拷贝提示词」「打开 Suno」：
「生成 (Suno)」每次在 ocreativeteen 的 Chrome 里新开一个 suno.com/create 标签。
t477u: 提示里的总秒数、end cleanly at N seconds、Mood development 时间段始终对到当前覆盖总长：读提示里实际写的秒数
（不再假定是上一次的总长），打开时（存档提示 + 存档秒数）、切 1/2/3、调 ±、保存、生成 (Suno) 发送前都校正。
t478u:「生成 (Suno)」时提示空就自动一条龙（后台线程）：分析 JSON 也空 → 按当前 1/2/3 和最后一场秒数把各场内容交给 Strata
（失败用关键字粗估）→ 填 JSON → 拼提示（秒数校正）→ 调 Suno → 下载挂到本场；JSON 有、提示空 → 按分析拼再生成；
提示有 → 校正秒数直接生成。两个手动按钮保留；跑的时候 Strata / 生成 / 下载按钮都锁住，不会并发。
t482u: 第 1 行覆盖改成下拉框（1 本场 / 本场 + 下一场前 N 秒（默认）/ 本场、下一场 + 第三场前 N 秒 / 全集），
「第 N 场用 − [秒] +」挪到第 1 行右边（1 本场、全集时不显示），去掉灰色说明；去掉 Suno 方式下拉框（固定 Songs · Simple）；
类型改成三选一下拉框，放在「地域 · 时代 · 舞台」那一行右边；去掉「Strata 分析并出提示」「按分析重拼」：打开时的流程和
改覆盖（自动重新分析）触发 Strata，JSON 框改完点别处就按它重拼；加气氛 / 副气氛 / 速度 / 强度 / 歌词语言下拉框；
带人声歌曲时显示歌词框和「生成歌词」。
t483u: 再省两行：蓝色覆盖说明挪到第 1 行（覆盖下拉框后面）；地域 · 时代 · 舞台和配乐表写进窗口标题；类型下拉框是选项区的
第一个（类型、气氛、副气氛、速度 / 强度、内容、氛围、歌词语言 / 结构… / 乐器…）；歌词框一直显示在 Suno 提示下面
（没有歌词就空着），只有带人声歌曲时才写进提示，「生成歌词」只在带人声歌曲时能点。
t485u: 选项合并精简、统一顺序和标签：类型、内容、气氛 / 旋律、律动、速度 / 结构、乐器、语言（三行三列，标签一律两个字
加全角冒号，对齐）；气氛 = 原来的气氛 + 副气氛 + 氛围，旋律 / 律动 / 结构 / 乐器各合成一个下拉框，去掉强度，
「歌词语言」改叫「语言」。上方区域（第 1 行和选项区）的字都大一号。
t481u: 并入旧「SUNO音乐提示词生成工具」的选项：「类型」勾选（环境音效 / 动物音效 / 纯器乐 / 带人声歌曲，可多选）
+ 10 个下拉框（内容、氛围、结构 / 结构-、旋律 / 旋律-、乐器 / 乐器-、律动 / 律动-，选项表同旧工具）。Strata 推荐，
改了就写回分析 JSON、按分析重拼提示（不问 LLM）。每次打开：先问覆盖几场 → 没有分析或分析是给别的场做的就自动
Strata 分析并出提示；同样的场已有分析就问「已有分析，要重新分析吗？」（重新分析 / 沿用）。之后改了覆盖的场也会问。
"""
import json
import os
import threading
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk

from utility import sfx_music as sm
from utility import sfx_music_config as cfg
from utility import sfx_music_options as so


def _bigger_font():
    """t485u: 比默认字大一号的字体（上方区域的标签和下拉框用）；拿不到就 None（照旧用默认字）。"""
    try:
        from tkinter import font as tkfont

        f = tkfont.nametofont("TkDefaultFont").copy()
        size = int(f.cget("size"))
        f.configure(size=size + 1 if size > 0 else size - 1)  # 负数 = 像素
        return f
    except Exception:  # noqa: BLE001
        return None


def _place_en(region: str, era: str) -> tuple:
    try:
        import config_prompt

        place = config_prompt.SETTING_PLACES.get((region or "").strip()) or {}
        era_en = next((en for name, en in place.get("eras", []) if name == (era or "").strip()), "")
        return place.get("en", ""), era_en
    except Exception:  # noqa: BLE001
        return "", ""


def open_sfx_music_dialog(parent, scenes, start_index: int, *, duration_of, get_place, get_stage=None,
                          on_saved=None, refresh_media=None, audio_seconds=None, ask=None,
                          suno_generate=None, media_dir=None):
    """scenes = 项目的场景列表；start_index = 当前场。get_place() -> (地域, 时代)；get_stage() -> 舞台 dict。
    on_saved() 存场景 JSON；refresh_media = project_manager.refresh_scene_media；audio_seconds(path) -> 秒。
    t471u: suno_generate(prompt, mode, status, download_only=False) -> [「下载」里的 mp3 路径]（阻塞，在工作线程里调）；
    t472u: media_dir = 项目 media 文件夹（字符串或返回它的函数），mp3 拷进去改名 soundeffect_<场景id>_<序号>.mp3。"""
    scenes = list(scenes or [])
    if not (0 <= start_index < len(scenes)):
        messagebox.showwarning("音效", "没有当前场景", parent=parent)
        return None
    start_scene = scenes[start_index]
    region, era = ("", "")
    try:
        region, era = get_place() if get_place else ("", "")
    except Exception:  # noqa: BLE001
        pass
    stage = {}
    try:
        stage = (get_stage() if get_stage else {}) or {}
    except Exception:  # noqa: BLE001
        stage = {}
    stage_region = stage.get("region") or ""
    region_en, era_en = _place_en(region, era)
    if not region_en and stage_region:
        region_en, era_en = _place_en(stage_region, stage.get("era") or "")

    stage_txt = stage.get("stage") or "不限"
    spec0 = cfg.music_spec(region, cfg.DEFAULT_MOOD, era, stage_region)
    kind = {"ancient": "古代", "modern": "近现代"}.get(spec0["era_kind"], "时代未选")
    dlg = tk.Toplevel(parent)
    try:
        dlg.withdraw()  # 先问做法；选了 Suno 才露出这个窗口
    except (tk.TclError, AttributeError):
        pass
    # t483u: 地域 · 时代 · 舞台和配乐表写在标题里（省一行）
    dlg.title(f"音效：第 {start_index + 1} 场起（{region or '地域未选'}·{era or '时代未选'}·{stage_txt}"
              f"｜配乐表：{cfg.REGION_LABELS.get(spec0['region'], spec0['region'])}·{kind}）")
    dlg.transient(parent)
    dlg.geometry("1060x900")  # t485u: 三列合并后的下拉框（标签较长）
    big = _bigger_font()  # t485u: 上方区域的字大一号
    fk = {"font": big} if big is not None else {}
    if big is not None:
        try:
            dlg.option_add("*TCombobox*Listbox.font", big)  # 下拉列表里的字也大一号
        except (tk.TclError, AttributeError):
            pass
    body = ttk.Frame(dlg, padding=10)
    body.pack(fill=tk.BOTH, expand=True)

    state = {"plan": None, "analysis": None, "why": "", "source": "", "busy": False, "suno_busy": False,
             "auto_prompt": "", "partial": {}, "analysis_cov": [], "lyrics": "", "ana_text": "", "cover_labels": [],
             "fade_in": 1.0, "fade_out": 1.0, "cover_locked": False}
    prev = start_scene.get(sm.SFX_META_KEY) if isinstance(start_scene.get(sm.SFX_META_KEY), dict) else {}

    _dur_cache = {}

    def _duration(sc):  # 每一场的长度只读一次（选项文字要算三种覆盖）
        key = id(sc)
        if key not in _dur_cache:
            _dur_cache[key] = duration_of(sc)
        return _dur_cache[key]

    row = ttk.Frame(body)  # t482u: 第 1 行：覆盖（下拉框）+ 右边「第 N 场用 − [秒] +」
    row.pack(fill=tk.X)
    ttk.Label(row, text="覆盖：", **fk).pack(side=tk.LEFT)
    avail = max(1, min(sm.MAX_SCENES, len(scenes) - start_index))
    cover_keys = list(range(1, avail + 1)) + ([sm.ALL_SCENES] if len(scenes) > 1 else [])  # t482u: 多一项「全集」
    want = 2  # t482u: 默认「本场 + 下一场前 N 秒」
    if prev and str(prev.get("requested", "")).strip() not in ("", "None"):
        try:
            want = int(prev.get("requested"))
        except (TypeError, ValueError):
            want = 2
    if want not in cover_keys:
        want = min(max(1, want), avail)
    count_var = tk.IntVar(value=want)
    if prev.get("partial_seconds") and int(prev.get("requested") or 1) in (2, 3):
        state["partial"][int(prev.get("requested"))] = float(prev["partial_seconds"])
    cover_var = tk.StringVar(value="")
    cover_box = ttk.Combobox(row, textvariable=cover_var, state="readonly", width=30, **fk)
    cover_box.pack(side=tk.LEFT)
    cover_box.bind("<<ComboboxSelected>>", lambda _e: _on_count())
    # t483u: 蓝色覆盖说明紧跟在覆盖下拉框后面（原来的第 2 行去掉）
    cover_lbl = ttk.Label(row, text="", foreground="#1a5fb4", wraplength=400, justify=tk.LEFT, **fk)
    cover_lbl.pack(side=tk.LEFT, padx=(8, 0))
    cov_note = ttk.Label(row, text="", foreground="#b5651d", wraplength=160, justify=tk.LEFT, **fk)
    cov_note.pack(side=tk.LEFT, padx=(6, 0))
    part_row = ttk.Frame(row)  # t474u: 最后那一场用几秒；t482u: 在第 1 行右边，只在 2 / 3 场时显示
    part_name = ttk.Label(part_row, text="", **fk)
    part_name.pack(side=tk.LEFT)
    minus_btn = ttk.Button(part_row, text="−", width=3, command=lambda: _step(-1))
    minus_btn.pack(side=tk.LEFT)
    part_var = tk.StringVar(value="")
    part_box = ttk.Combobox(part_row, textvariable=part_var, state="readonly", width=12, **fk)
    part_box.pack(side=tk.LEFT, padx=2)
    plus_btn = ttk.Button(part_row, text="+", width=3, command=lambda: _step(1))
    plus_btn.pack(side=tk.LEFT)


    mode_name = dict(sm.SUNO_MODES)[sm.SUNO_MODE_SONGS]

    def _mode():  # t482u: 去掉了 Suno 方式下拉框（长短由秒数决定），固定用默认的 Songs · Simple
        return sm.SUNO_MODE_SONGS

    # t481u: 旧 SUNO 工具的风格选项；t482u: 加上 Strata 分析里本来就有的气氛 / 副气氛 / 速度 / 强度 / 歌词语言。
    # Strata 推荐；改了写回分析 JSON 并按模板重拼提示（不问 LLM）
    opts = so.options()
    choice_box = ttk.Frame(body)
    choice_box.pack(fill=tk.X, pady=(4, 0))
    _labels = dict(so.FIELDS)  # t485u: 标签一律两个字
    # t485u: 按 Strata 推理的顺序排：类型 → 内容 → 气氛 → 旋律 → 律动 → 速度 → 结构 → 乐器 → 语言（三行三列）
    _grid = tuple(so.FIELD_KEYS[i:i + 3] for i in range(0, len(so.FIELD_KEYS), 3))
    field_keys = [k for _ks in _grid for k in _ks]
    music_keys = so.MUSIC_KEYS  # 环境音效用不到：变灰
    choice_vars, choice_cbs = {}, {}
    for _r, _ks in enumerate(_grid):
        for _c, _ck in enumerate(_ks):
            ttk.Label(choice_box, text=_labels[_ck] + "：", **fk).grid(
                row=_r, column=_c * 2, sticky=tk.E, padx=(10 if _c else 0, 2), pady=2)
            choice_vars[_ck] = tk.StringVar(value="")
            cb = ttk.Combobox(choice_box, textvariable=choice_vars[_ck], state="readonly", width=30,
                              values=so.display_values(_ck, None, opts), **fk)
            cb.grid(row=_r, column=_c * 2 + 1, sticky=tk.W, pady=2)
            cb.bind("<<ComboboxSelected>>", lambda _e, k=_ck: _on_choice(k))
            choice_cbs[_ck] = cb
    type_var, type_box = choice_vars["type"], choice_cbs["type"]

    status = ttk.Label(body, text="", foreground="#666")
    ttk.Label(body, text="Strata 分析（JSON；改完点别处就按它重拼提示）：").pack(anchor=tk.W, pady=(6, 0))
    ana_box = scrolledtext.ScrolledText(body, height=8, wrap=tk.WORD)
    ana_box.pack(fill=tk.BOTH, expand=False)
    ttk.Label(body, text="Suno 提示（可以改）：").pack(anchor=tk.W, pady=(6, 0))
    prompt_box = scrolledtext.ScrolledText(body, height=10, wrap=tk.WORD, undo=True)
    prompt_box.pack(fill=tk.BOTH, expand=True)
    lyr_frame = ttk.Frame(body)  # t483u: 歌词框一直显示（没有歌词就空着）；只有带人声歌曲时写进提示
    lyr_frame.pack(fill=tk.BOTH, expand=False, pady=(6, 0))
    ttk.Label(lyr_frame, text="歌词（可以改；带人声歌曲时点别处就写进提示）：").pack(anchor=tk.W)
    lyr_box = scrolledtext.ScrolledText(lyr_frame, height=6, wrap=tk.WORD, undo=True)
    lyr_box.pack(fill=tk.BOTH, expand=True)
    status.pack(fill=tk.X, pady=(4, 0))
    bottom = ttk.Frame(body)
    bottom.pack(fill=tk.X, pady=(6, 0))

    def _set_text(box, text):
        box.delete("1.0", tk.END)
        box.insert("1.0", text or "")

    def _set_ana(analysis):  # t482u: 记下框里显示的 JSON，失去焦点时比较有没有手改
        _set_text(ana_box, json.dumps(analysis or {}, ensure_ascii=False, indent=1))
        state["ana_text"] = ana_box.get("1.0", tk.END).strip()

    def _plan_for(n):
        return sm.plan_coverage(scenes, start_index, n, _duration, partial_seconds=state["partial"].get(n))

    def _cover_text(n):
        """t482u: 覆盖下拉框里的字：1 本场 / 本场 + 下一场前 N 秒 / 本场、下一场 + 第三场前 N 秒 / 全集。"""
        if n == sm.ALL_SCENES:
            return f"全集（{len(scenes)} 场）"
        if n == 1:
            return "1 本场"
        p = _plan_for(n)
        last = p["segments"][-1] if p["segments"] else None
        if not last or not last.get("adjustable"):
            return "本场 + 下一场" if n == 2 else "本场、下一场 + 第三场"
        tail = (f"全部 {last['seconds']:.1f} 秒" if last["full"] else f"前 {sm._fmt(last['seconds'])} 秒")
        return "本场 + 下一场" + tail if n == 2 else "本场、下一场 + 第三场" + tail

    def _replan():
        n = count_var.get()
        state["plan"] = _plan_for(n)
        cover_lbl.config(text=sm.describe_coverage(state["plan"]))  # t483u: 紧跟在「覆盖：」下拉框后面
        labels = [_cover_text(k) for k in cover_keys]
        state["cover_labels"] = labels
        cover_box.config(values=labels)
        cover_var.set(labels[cover_keys.index(n)] if n in cover_keys else labels[0])
        segs = state["plan"]["segments"]
        last = segs[-1] if segs and segs[-1].get("adjustable") else None
        if last:
            state["partial"][n] = last["seconds"]
            part_name.config(text=f"第 {last['index'] + 1} 场用：")
            part_box.config(values=[sm.partial_label(last["scene_seconds"], c) for c in last["choices"]])
            part_var.set(sm.partial_label(last["scene_seconds"], last["seconds"]))
            if not part_row.winfo_manager():
                part_row.pack(side=tk.RIGHT, before=cover_lbl)  # t482u: 1 本场 / 全集 时不显示；t483u: 先占右边
        else:
            part_row.pack_forget()

    def _last_seg():
        segs = (state["plan"] or {}).get("segments") or []
        return segs[-1] if segs and segs[-1].get("adjustable") else None

    def _set_partial(value):
        last = _last_seg()
        if not last:
            return
        value = sm.clamp_partial(last["scene_seconds"], value)
        if abs(value - last["seconds"]) < 0.001:
            return
        old_total = float(state["plan"].get("total") or 0.0)
        state["partial"][count_var.get()] = value
        _replan()
        _refit_prompt(old_total)

    def _step(delta):
        last = _last_seg()
        if last:
            _set_partial(sm.step_partial(last["scene_seconds"], last["seconds"], delta))

    def _on_pick(_e=None):
        last = _last_seg()
        if not last:
            return
        labels = [sm.partial_label(last["scene_seconds"], c) for c in last["choices"]]
        if part_var.get() in labels:
            _set_partial(last["choices"][labels.index(part_var.get())])

    part_box.bind("<<ComboboxSelected>>", _on_pick)

    def _on_count():
        labels = state.get("cover_labels") or []
        if cover_var.get() in labels:
            count_var.set(cover_keys[labels.index(cover_var.get())])
        old_total = float((state["plan"] or {}).get("total") or 0.0)
        _replan()
        _refit_prompt(old_total)
        # t482u: 覆盖的场变了 → 分析过期：自动重新分析（只改最后一场秒数不算）
        if state["analysis"] and sm.analysis_is_stale(state["analysis_cov"], state["plan"]):
            if state["busy"]:
                status.config(text="覆盖的场变了：这次分析完会按新的场再分析一次")
            else:
                _generate()
                status.config(text=f"覆盖的场变了（{sm.describe_coverage(state['plan'])}）：正在自动重新分析……")
                return
        _show_cov()

    def _key(delta):
        def handler(event):
            w = dlg.focus_get()
            if isinstance(w, (tk.Text, tk.Entry, ttk.Entry)) and not isinstance(w, ttk.Combobox):
                return None  # 在 Suno 提示 / JSON 框里打字：不拦
            if state.get("cover_locked"):
                return "break"
            _step(delta)
            return "break"
        return handler

    for seq in ("<minus>", "<KP_Subtract>"):
        dlg.bind(seq, _key(-1))
    for seq in ("<plus>", "<KP_Add>", "<equal>"):
        dlg.bind(seq, _key(1))

    def _refit_prompt(old_total):
        """覆盖秒数变了：提示是自动拼的就按分析重拼；用户改过就只校正秒数，不覆盖他的修改。
        t477u: 不假定提示里写的是 old_total —— 读提示里实际写的总秒数，把总秒数、end cleanly at、
        Mood development 时间段（按比例）对到现在的总长。打开时、切 1/2/3、调 ±、保存、生成 (Suno) 前都走这里。返回状态文字。"""
        if state["plan"] is None:
            _replan()
        new_total = float(state["plan"].get("total") or 0.0)
        old_total = float(old_total or 0.0)
        cur = _prompt()
        if not cur or new_total <= 0:
            return ""
        if state["analysis"] and cur == state["auto_prompt"] and abs(new_total - old_total) >= 0.001:
            state["analysis"] = sm.refit_analysis(state["analysis"], state["plan"])
            _set_ana(state["analysis"])
            _set_auto_prompt(_prompt_from(state["analysis"]))
            msg = f"共 {new_total:.1f} 秒：已按分析重拼提示"
            status.config(text=msg)
            return msg
        new, n = sm.sync_prompt_seconds(cur, new_total)
        if n:
            was_auto = cur == state["auto_prompt"]
            _set_text(prompt_box, new)
            if was_auto:
                state["auto_prompt"] = _prompt()
            msg = (f"提示里的秒数对到共 {sm._fmt(new_total)} 秒（{n} 处）" if was_auto else
                   f"提示是你改过的：把总秒数和 Mood development 时间段对到共 {sm._fmt(new_total)} 秒（{n} 处，其余没动）")
        elif sm.prompt_total_seconds(cur) is None:
            msg = f"共 {new_total:.1f} 秒；提示里没写总秒数（a N-second / end cleanly at N seconds），请自己写一下"
        else:
            return ""
        status.config(text=msg)
        return msg

    def _set_auto_prompt(text):
        _set_text(prompt_box, text)
        state["auto_prompt"] = _prompt()

    def _prompt_from(analysis):
        return sm.build_suno_prompt(analysis, state["plan"], region, era, region_en=region_en, era_en=era_en,
                                    stage_region=stage_region, mode=_mode(), lyrics=_lyrics())

    def _buttons(on):  # t482u: 生成 / 下载 / 生成歌词 一起锁、一起放（生成歌词只在带人声歌曲时能点）
        for b in (suno_btn, fetch_btn):
            b.state(["!disabled"] if on else ["disabled"])
        song = so.type_of(state["analysis"] or {}) == so.TYPE_SONG
        lyr_btn.state(["!disabled"] if on and song else ["disabled"])

    def _done(analysis, why, ok, cov=None):
        state.update(analysis=analysis, why=why, source="strata" if ok else "guess", busy=False)
        if cov is not None:
            state["analysis_cov"] = list(cov)  # t481u: 这份分析是给哪几场做的
        _set_ana(analysis)
        _set_auto_prompt(_prompt_from(analysis))
        _sync_choices()
        status.config(text=why + f" → 已出提示（{len(_prompt())} 字）")
        _buttons(True)
        if cov is not None and state["plan"] is not None and sm.analysis_is_stale(cov, state["plan"]):
            status.config(text=why + "；分析时覆盖的场变了 → 按新的场再分析一次")
            dlg.after(50, _generate)

    def _generate():
        if state["busy"] or state["suno_busy"]:  # t478u: 自动一条龙在跑时不并发
            return
        _replan()
        if not state["plan"]["segments"]:
            messagebox.showwarning("音效", "没有场景可覆盖", parent=dlg)
            return
        state["busy"] = True
        _buttons(False)  # t481u: Strata 在跑时生成 / 下载也锁住
        status.config(text="Strata 正在分析……")
        plan = state["plan"]
        cov = sm.coverage_key(plan)

        def work():
            res = sm.analyze(plan, region, era, stage, region_en=region_en, era_en=era_en, ask=ask)
            try:
                dlg.after(0, lambda: _done(*res, cov))
            except tk.TclError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _on_json_edit(_e=None):
        """t482u: 去掉了「按分析重拼」按钮：JSON 框改完（点别处 = 失去焦点）且是有效 JSON → 按它重拼提示，
        下拉框跟着 JSON 变；不是有效 JSON 就不采用（提示不动）。"""
        raw = ana_box.get("1.0", tk.END).strip()
        if raw == state["ana_text"] or state["busy"]:
            return
        data = sm.parse_json_reply(raw)
        if not data:
            status.config(text="分析 JSON 不是有效的 JSON：没有采用，提示没变（改对了再点别处）")
            return
        _replan()
        state["analysis"] = sm.normalize_analysis(data, state["plan"], region, stage_region)
        state["analysis_cov"] = sm.coverage_key(state["plan"])  # 用户认了这份分析就是给现在这几场的
        _set_ana(state["analysis"])
        _set_auto_prompt(_prompt_from(state["analysis"]))
        _sync_choices()
        status.config(text="已按改过的分析 JSON 重拼提示（下拉框已跟着 JSON 更新，没有问 Strata）")

    ana_box.bind("<FocusOut>", _on_json_edit)

    def _show_cov():
        stale = bool(state["analysis"]) and state["plan"] is not None and sm.analysis_is_stale(
            state["analysis_cov"], state["plan"])
        cov_note.config(text="分析是给别的场做的：会按现在的场重新分析" if stale else "")

    def _type_ui(kind_):
        """t482u: 环境音效时音乐类的下拉框变灰；语言、「生成歌词」只在带人声歌曲时可用（t483u: 歌词框一直显示）。"""
        music = kind_ != so.TYPE_AMBIENT
        for key in music_keys:
            choice_cbs[key].state(["!disabled"] if music else ["disabled"])
        song = kind_ == so.TYPE_SONG
        choice_cbs["vocal_language"].state(["!disabled"] if song else ["disabled"])
        idle = not (state["busy"] or state["suno_busy"])
        lyr_btn.state(["!disabled"] if song and idle else ["disabled"])

    def _sync_choices():
        """t481u: 下拉框 / 类型 ← 分析 JSON。"""
        a = state["analysis"] or {}
        kind_ = so.type_of(a)
        for key in field_keys:
            choice_cbs[key].config(values=so.display_values(key, a, opts))
            choice_vars[key].set(so.display(key, a.get(key)) if key in a else "")
        type_var.set(so.TYPE_NAMES[kind_])  # 类型总有值（旧分析的 types 也迁移过来）
        _type_ui(kind_)
        _show_cov()

    def _apply_choice(key, value, what):
        """t481u: 改了一个选项 → 写回分析 JSON → 按分析重拼提示（确定性的模板，不问 LLM）。"""
        if not state["analysis"]:
            state["analysis"] = sm.normalize_analysis({}, state["plan"], region, stage_region)
            state["analysis_cov"] = sm.coverage_key(state["plan"])
        a = so.set_choice(state["analysis"], key, value, opts)
        state["analysis"] = sm.normalize_analysis(a, state["plan"], region, stage_region)
        _set_ana(state["analysis"])
        _sync_choices()
        _set_auto_prompt(_prompt_from(state["analysis"]))
        status.config(text=f"{what} 改了：已写回分析 JSON 并重拼提示（{len(_prompt())} 字，没有问 Strata）")

    def _on_choice(key):  # t483u: 类型也走这里（选项区第一个下拉框）
        _apply_choice(key, so.from_display(key, choice_vars[key].get()), _labels.get(key, key))

    def _lyrics():
        return lyr_box.get("1.0", tk.END).strip()

    def _on_lyrics_edit(_e=None):
        """t482u: 歌词框改完（点别处）→ 写进提示（带人声歌曲时）。"""
        txt = _lyrics()
        if txt == state["lyrics"]:
            return
        state["lyrics"] = txt
        if state["analysis"] and so.type_of(state["analysis"]) == so.TYPE_SONG:
            _set_auto_prompt(_prompt_from(state["analysis"]))
            status.config(text=f"歌词改了：已写进提示（{len(_prompt())} 字）")

    lyr_box.bind("<FocusOut>", _on_lyrics_edit)

    def _gen_lyrics():
        """t482u:「生成歌词」：后台让 Strata 按地域语言、音乐结构和总秒数写完整歌词 → 歌词框 → 写进提示 → 存档。"""
        if state["busy"] or state["suno_busy"]:
            return
        if not state["analysis"] or so.type_of(state["analysis"]) != so.TYPE_SONG:
            messagebox.showinfo("音效", "类型是「带人声歌曲」时才生成歌词", parent=dlg)
            return
        _replan()
        state["busy"] = True
        _buttons(False)
        status.config(text="Strata 正在写歌词……")
        analysis, plan = dict(state["analysis"]), state["plan"]

        def work():
            res = sm.write_lyrics(analysis, plan, region, era, stage, region_en=region_en, era_en=era_en, ask=ask)
            try:
                dlg.after(0, lambda: _lyrics_done(*res))
            except (tk.TclError, RuntimeError):
                pass

        threading.Thread(target=work, daemon=True).start()

    def _lyrics_done(text, why, ok):
        state["busy"] = False
        _buttons(True)
        if not ok:
            status.config(text=why + "（歌词框没动）")
            return
        _set_text(lyr_box, text)
        state["lyrics"] = _lyrics()
        _set_auto_prompt(_prompt_from(state["analysis"]))
        _save(quiet=True)
        status.config(text=f"{why}：已写进提示并存到第 {start_index + 1} 场（提示 {len(_prompt())} 字）")

    def _ask_buttons(title, text, buttons, default=None, master=None):
        """t481u: 小的模态问话框，返回点的按钮文字（关掉窗口 = None）。"""
        owner = master or dlg
        win = tk.Toplevel(owner)
        win.title(title)
        try:
            win.transient(owner)  # 挂在看得见的主窗口上；挂在已藏起的 Suno 窗口上时，小窗口不出来，鼠标却被占住
        except (tk.TclError, AttributeError):
            pass
        try:
            win.resizable(False, False)
        except (tk.TclError, AttributeError):
            pass
        ttk.Label(win, text=text, padding=12, wraplength=420, justify=tk.LEFT).pack(anchor=tk.W)
        res = {"v": None}
        row_b = ttk.Frame(win, padding=(12, 0, 12, 12))
        row_b.pack()

        def pick(b):
            res["v"] = b
            win.destroy()
        for b in buttons:
            btn = ttk.Button(row_b, text=b, command=lambda b=b: pick(b))
            if len(buttons) > 3:  # t482u: 覆盖有 4 项：竖着排
                btn.pack(fill=tk.X, pady=2)
            else:
                btn.pack(side=tk.LEFT, padx=4)
            if b == default:
                btn.focus_set()
                win.bind("<Return>", lambda _e, b=b: pick(b))
        win.bind("<Escape>", lambda _e: win.destroy())
        for name in ("update_idletasks", "deiconify", "lift", "focus_force"):
            fn = getattr(win, name, None)
            if not fn:
                continue
            try:
                fn()
            except (tk.TclError, AttributeError):
                pass
        mark = getattr(win, "attributes", None)
        if mark:
            try:
                mark("-topmost", True)
            except (tk.TclError, AttributeError):
                pass
        try:
            win.grab_set()
        except (tk.TclError, AttributeError):
            pass
        dlg.wait_window(win)
        return res["v"]

    def _ask_way(text, labels, default=None):
        """上面只定覆盖和淡入淡出。点一下来源按钮是选定，双击才真正去做。"""
        res = {"v": None, "library": False}
        win = tk.Toplevel(parent)
        win.title("音效")
        try:
            win.transient(parent)
        except (tk.TclError, AttributeError):
            pass
        try:
            win.resizable(False, False)
        except (tk.TclError, AttributeError):
            pass
        try:
            win.geometry("720x720")
        except (tk.TclError, AttributeError):
            pass
        way = tk.StringVar(value="suno")
        row_b = ttk.Frame(win, padding=(12, 12, 12, 4))
        row_b.pack(fill=tk.X)
        lib = {}
        cover_btns = []
        chosen = {"n": cover_keys[labels.index(default)] if default in labels else cover_keys[0]}
        local_partial = dict(state.get("partial") or {})
        fade_in_on = tk.BooleanVar(value=True)
        fade_out_on = tk.BooleanVar(value=True)
        fade_in_sec = {"v": 1.0}
        fade_out_sec = {"v": 1.0}
        len_name = tk.StringVar(value="")
        len_val = tk.StringVar(value="")
        fade_in_lbl = tk.StringVar(value="1 秒")
        fade_out_lbl = tk.StringVar(value="1 秒")

        def _fade_pair():
            return (
                float(fade_in_sec["v"] if fade_in_on.get() else 0.0),
                float(fade_out_sec["v"] if fade_out_on.get() else 0.0),
            )

        def _stamp():
            res["count"] = chosen["n"]
            res["partial"] = dict(local_partial)
            res["fade_in"], res["fade_out"] = _fade_pair()
            res["library"] = way.get() == "lib"
            if chosen["n"] in cover_keys:
                res["v"] = labels[cover_keys.index(chosen["n"])]

        def pick(b):
            n = cover_keys[labels.index(b)] if b in labels else chosen["n"]
            chosen["n"] = n
            res["v"] = b
            _stamp()
            refresh_len()

        def confirm_suno():
            if way.get() == "lib":
                heard.set("现在选定的是从库里面选。双击那个按钮，才把这条用到上面的场和秒数。")
                return
            _stamp()
            res["library"] = False
            if lib.get("ctl"):
                lib["ctl"].disable()
            win.destroy()

        for b in labels:
            btn = ttk.Button(row_b, text=b, command=lambda b=b: pick(b))
            btn.pack(fill=tk.X, pady=2)
            cover_btns.append(btn)
            if b == default:
                btn.focus_set()
                win.bind("<Return>", lambda _e: confirm_suno())

        gap_len = ttk.Frame(win, height=48)
        gap_len.pack(fill=tk.X)
        if getattr(gap_len, "pack_propagate", None):
            gap_len.pack_propagate(False)
        len_row = ttk.Frame(win, padding=(12, 0, 12, 0))
        len_row.pack(fill=tk.X)
        ttk.Label(len_row, text="长度").pack(side=tk.LEFT)
        ttk.Label(len_row, textvariable=len_name).pack(side=tk.LEFT, padx=(8, 4))
        len_minus = ttk.Button(len_row, text="−", width=3, command=lambda: step_len(-1))
        len_minus.pack(side=tk.LEFT)
        ttk.Label(len_row, textvariable=len_val).pack(side=tk.LEFT, padx=4)
        len_plus = ttk.Button(len_row, text="+", width=3, command=lambda: step_len(1))
        len_plus.pack(side=tk.LEFT)

        fade_row = ttk.Frame(win, padding=(12, 6, 12, 0))
        fade_row.pack(fill=tk.X)
        ttk.Checkbutton(fade_row, text="淡入", variable=fade_in_on, command=lambda: on_fade()).pack(side=tk.LEFT)
        fade_in_minus = ttk.Button(fade_row, text="−", width=3, command=lambda: step_fade("in", -1))
        fade_in_minus.pack(side=tk.LEFT, padx=(4, 0))
        ttk.Label(fade_row, textvariable=fade_in_lbl, width=6).pack(side=tk.LEFT, padx=2)
        fade_in_plus = ttk.Button(fade_row, text="+", width=3, command=lambda: step_fade("in", 1))
        fade_in_plus.pack(side=tk.LEFT)
        ttk.Checkbutton(fade_row, text="淡出", variable=fade_out_on, command=lambda: on_fade()).pack(side=tk.LEFT, padx=(16, 0))
        fade_out_minus = ttk.Button(fade_row, text="−", width=3, command=lambda: step_fade("out", -1))
        fade_out_minus.pack(side=tk.LEFT, padx=(4, 0))
        ttk.Label(fade_row, textvariable=fade_out_lbl, width=6).pack(side=tk.LEFT, padx=2)
        fade_out_plus = ttk.Button(fade_row, text="+", width=3, command=lambda: step_fade("out", 1))
        fade_out_plus.pack(side=tk.LEFT)

        gap_cat = ttk.Frame(win, height=48)
        gap_cat.pack(fill=tk.X)
        if getattr(gap_cat, "pack_propagate", None):
            gap_cat.pack_propagate(False)
        cat = ttk.Frame(win, padding=(12, 0, 12, 0))
        cat.pack(fill=tk.X)
        ttk.Label(cat, text="大类").pack(side=tk.LEFT)
        big_var = tk.StringVar()
        small_var = tk.StringVar()
        big_box = ttk.Combobox(cat, textvariable=big_var, state="disabled", width=16)
        big_box.pack(side=tk.LEFT, padx=(4, 12))
        ttk.Label(cat, text="小类").pack(side=tk.LEFT)
        small_box = ttk.Combobox(cat, textvariable=small_var, state="disabled", width=16)
        small_box.pack(side=tk.LEFT, padx=(4, 0))
        now = tk.StringVar(value="大类和小类先灰着。点一下「从库里面选」才亮。")
        heard = tk.StringVar(value="点一下选定来源。双击「Suno 生成」打开生成窗口；双击「从库里面选」把这条用到上面的场和秒数。")
        ttk.Label(win, textvariable=now, padding=(12, 8, 12, 0), wraplength=640).pack(anchor=tk.W)
        ttk.Label(
            win, text="左右键换一条，并马上播放。Delete 删掉正在听的这一条，会先问一声，确认后从磁盘删掉。",
            padding=(12, 4, 12, 0), wraplength=640,
        ).pack(anchor=tk.W)
        ttk.Label(win, textvariable=heard, padding=(12, 6, 12, 0), wraplength=640).pack(anchor=tk.W)

        def _on(btn, on):
            try:
                btn.state(["!disabled"] if on else ["disabled"])
            except (tk.TclError, AttributeError):
                pass

        def _plan_n(n):
            return sm.plan_coverage(scenes, start_index, n, _duration, partial_seconds=local_partial.get(n))

        def _tail(n):
            if n == 1 or n == sm.ALL_SCENES:
                return None
            plan = _plan_n(n)
            segs = plan.get("segments") or []
            last = segs[-1] if segs else None
            if last and last.get("adjustable"):
                return plan, last
            return None

        def refresh_len():
            n = chosen["n"]
            hit = _tail(n)
            if not hit:
                plan = _plan_n(n)
                if n == 1:
                    len_name.set("本场")
                    len_val.set(f"全场 {float(plan.get('total') or 0):.1f} 秒")
                else:
                    len_name.set("覆盖")
                    len_val.set(sm.describe_coverage(plan))
                _on(len_minus, False)
                _on(len_plus, False)
                return
            _plan, last = hit
            local_partial[n] = last["seconds"]
            len_name.set(f"第 {last['index'] + 1} 场")
            len_val.set("全场" if last.get("full") else f"前 {sm._fmt(last['seconds'])} 秒")
            _on(len_minus, True)
            _on(len_plus, True)
            if n in cover_keys:
                tail = (f"全部 {last['seconds']:.1f} 秒" if last.get("full") else f"前 {sm._fmt(last['seconds'])} 秒")
                head = "本场 + 下一场" if n == 2 else "本场、下一场 + 第三场"
                cover_btns[cover_keys.index(n)].config(text=head + tail)

        def step_len(delta):
            hit = _tail(chosen["n"])
            if not hit:
                return
            _plan, last = hit
            local_partial[chosen["n"]] = sm.step_partial(last["scene_seconds"], last["seconds"], delta)
            refresh_len()

        def _fade_text(value, on):
            if not on:
                return "关"
            value = float(value)
            return f"{int(value)} 秒" if abs(value - round(value)) < 0.01 else f"{value:.1f} 秒"

        def on_fade():
            _on(fade_in_minus, bool(fade_in_on.get()))
            _on(fade_in_plus, bool(fade_in_on.get()))
            _on(fade_out_minus, bool(fade_out_on.get()))
            _on(fade_out_plus, bool(fade_out_on.get()))
            fade_in_lbl.set(_fade_text(fade_in_sec["v"], fade_in_on.get()))
            fade_out_lbl.set(_fade_text(fade_out_sec["v"], fade_out_on.get()))

        def step_fade(which, delta):
            hold = fade_in_sec if which == "in" else fade_out_sec
            flag = fade_in_on if which == "in" else fade_out_on
            if not flag.get():
                return
            hold["v"] = round(min(8.0, max(0.5, float(hold["v"]) + (0.5 if delta > 0 else -0.5))), 1)
            on_fade()

        def apply_library():
            ctl = lib.get("ctl")
            if not ctl:
                heard.set("先点一下「从库里面选」，大类和小类亮了再双击。")
                return
            plan = _plan_n(chosen["n"])
            fade_in, fade_out = _fade_pair()
            ctl.use_current(plan=plan, fade_in=fade_in, fade_out=fade_out)

        def paint_mode():
            suno_btn.config(text=("● " if way.get() == "suno" else "") + "Suno 生成")
            lib_mode_btn.config(text=("● " if way.get() == "lib" else "") + "从库里面选")

        def set_mode(mode):
            try:
                if not win.winfo_exists():
                    return
            except (tk.TclError, AttributeError):
                pass
            way.set(mode)
            res["library"] = mode == "lib"
            use_lib = mode == "lib"
            _on(stop_btn, use_lib)
            paint_mode()
            if use_lib:
                if "ctl" not in lib:
                    from gui.scene_sound_pick import LibraryBoard
                    lib["ctl"] = LibraryBoard(
                        win, start_scene, big_box, small_box, big_var, small_var, now, heard,
                        media_dir=media_dir, on_saved=on_saved, audio_seconds=audio_seconds,
                    )
                lib["ctl"].enable()
                heard.set("已选定从库里面选。大类和小类可以用。再双击这个按钮，就把这条用到上面的场和秒数。")
            else:
                if lib.get("ctl"):
                    lib["ctl"].disable()
                heard.set("已选定 Suno 生成。大类和小类先不用。再双击这个按钮，就按上面的长度打开生成窗口。")
                now.set("大类和小类先灰着。")

        def on_key(delta):
            ctl = lib.get("ctl")
            if ctl:
                return ctl.step(delta)
            return "break"

        def on_del(_event=None):
            ctl = lib.get("ctl")
            if ctl:
                return ctl.delete_current()
            return "break"

        def hook(widget):
            widget.bind("<Left>", lambda _e: on_key(-1))
            widget.bind("<Right>", lambda _e: on_key(1))
            widget.bind("<Delete>", on_del)
            kids = getattr(widget, "winfo_children", None)
            if not kids:
                return
            try:
                children = kids()
            except (tk.TclError, AttributeError):
                return
            for child in children:
                hook(child)

        def close():
            _stamp()
            if lib.get("ctl"):
                lib["ctl"].disable()
            win.destroy()

        gap_bar = ttk.Frame(win, height=24)
        gap_bar.pack(fill=tk.X)
        if getattr(gap_bar, "pack_propagate", None):
            gap_bar.pack_propagate(False)
        bar = ttk.Frame(win, padding=(12, 0, 12, 12))
        bar.pack(fill=tk.X)
        stop_btn = ttk.Button(bar, text="停止", command=lambda: lib["ctl"].stop_play() if lib.get("ctl") else None)
        stop_btn.pack(side=tk.LEFT)
        suno_btn = ttk.Button(bar, text="Suno 生成", command=lambda: set_mode("suno"))
        suno_btn.pack(side=tk.LEFT, padx=(8, 0))
        suno_btn.bind("<Double-Button-1>", lambda _e: confirm_suno())
        lib_mode_btn = ttk.Button(bar, text="从库里面选", command=lambda: set_mode("lib"))
        lib_mode_btn.pack(side=tk.LEFT, padx=(8, 0))
        lib_mode_btn.bind("<Double-Button-1>", lambda _e: (set_mode("lib"), apply_library()))
        ttk.Button(bar, text="关闭", command=close).pack(side=tk.RIGHT)
        _on(stop_btn, False)
        paint_mode()
        refresh_len()
        on_fade()
        hook(win)
        win.bind("<Escape>", lambda _e: close())
        for name in ("update_idletasks", "deiconify", "lift", "focus_force"):
            fn = getattr(win, name, None)
            if not fn:
                continue
            try:
                fn()
            except (tk.TclError, AttributeError):
                pass
        mark = getattr(win, "attributes", None)
        if mark:
            try:
                mark("-topmost", True)
            except (tk.TclError, AttributeError):
                pass
        try:
            win.grab_set()
        except (tk.TclError, AttributeError):
            pass
        dlg.wait_window(win)
        return res

    def _opening():
        """t481u: 每次打开：先问覆盖几场（默认上次的）→ 没有分析 / 分析是给别的场做的 → 自动 Strata 分析并出提示；
        同样的场已有分析 → 问要不要重新分析（沿用时确保提示不空、下拉框跟着 JSON）。"""
        try:
            if not state.get("source_chosen"):
                labels = [_cover_text(n) for n in cover_keys]
                cur = count_var.get() if count_var.get() in cover_keys else cover_keys[0]
                got = _ask_way(
                    "覆盖和秒数在这个窗口定。本场默认全场；往后一场默认前几秒，用 − / + 改。\n"
                    "淡入淡出默认开着，各 1 秒。这里定好以后，生成窗口里不能再改这段长度。\n"
                    "从音效库挑的时候，覆盖按钮仍然可用，用在本场就按这里的长度跨场。\n\n"
                    f"这次覆盖几场？（现在是「{labels[cover_keys.index(cur)]}」）",
                    labels,
                    default=labels[cover_keys.index(cur)],
                )
                if got.get("library"):
                    try:
                        dlg.destroy()
                    except (tk.TclError, AttributeError):
                        pass
                    return
                if got.get("partial"):
                    state["partial"].update(got["partial"])
                state["fade_in"] = float(got.get("fade_in") if got.get("fade_in") is not None else 1.0)
                state["fade_out"] = float(got.get("fade_out") if got.get("fade_out") is not None else 1.0)
                picked = got.get("count")
                if picked in cover_keys and picked != count_var.get():
                    old_total = float((state["plan"] or {}).get("total") or 0.0)
                    count_var.set(picked)
                    _replan()
                    _refit_prompt(old_total)
                elif got.get("partial"):
                    _replan()
                got = got.get("v")
                if got in labels and cover_keys[labels.index(got)] != count_var.get():
                    old_total = float((state["plan"] or {}).get("total") or 0.0)
                    count_var.set(cover_keys[labels.index(got)])
                    _replan()
                    _refit_prompt(old_total)
                state["source_chosen"] = True
            try:
                cover_box.config(state="disabled")
            except (tk.TclError, AttributeError):
                pass
            for _w in (minus_btn, plus_btn):
                try:
                    _w.state(["disabled"])
                except (tk.TclError, AttributeError):
                    pass
            try:
                part_box.config(state="disabled")
            except (tk.TclError, AttributeError):
                pass
            state["cover_locked"] = True
            try:
                dlg.deiconify()
            except (tk.TclError, AttributeError):
                pass
            if not state["analysis"] or sm.analysis_is_stale(state["analysis_cov"], state["plan"]):
                why = "还没有分析" if not state["analysis"] else "已有的分析是给别的场做的"
                _generate()
                status.config(text=f"{why}：正在用 Strata 分析并出提示……")
                return
            ans = _ask_buttons("音效", "已有分析，要重新分析吗？", ["重新分析", "沿用"], default="沿用")
            if ans == "重新分析":
                _generate()
                return
            _sync_choices()
            if not _prompt():
                _set_auto_prompt(_prompt_from(state["analysis"]))
                status.config(text=f"沿用已有分析：提示是空的，已按分析拼好（{len(_prompt())} 字）")
            else:
                status.config(text="沿用已有分析和提示" + (
                    "（旧分析没有类型 / 风格选项，已按默认值补上；改任一选项会按选项重拼提示）"
                    if state.get("old_analysis") else ""))
        except tk.TclError:
            pass

    def _prompt():
        return prompt_box.get("1.0", tk.END).strip()

    def _record():
        if state["plan"] is None:
            _replan()
        rec = sm.make_record(state["plan"], state["analysis"] or {}, _prompt(), region=region, era=era,
                             stage=stage.get("stage") or "", source=state["source"] or "manual",
                             analysis_coverage=state["analysis_cov"] if state["analysis"] else None,
                             lyrics=_lyrics())
        rec["fade_in"] = float(state.get("fade_in") if state.get("fade_in") is not None else 1.0)
        rec["fade_out"] = float(state.get("fade_out") if state.get("fade_out") is not None else 1.0)
        return rec

    def _save(quiet=False):
        if state["plan"] is not None:
            _refit_prompt(state["plan"].get("total") or 0.0)  # t477u: 存之前秒数对齐
        if not _prompt():
            messagebox.showwarning("音效", "提示是空的", parent=dlg)
            return False
        sm.save_record(start_scene, _record())
        if on_saved:
            on_saved()
        if not quiet:
            status.config(text=f"已存到第 {start_index + 1} 场（sfx_music）")
        return True

    def _media_dir():
        try:
            return media_dir() if callable(media_dir) else (media_dir or "")
        except Exception:  # noqa: BLE001
            return ""

    def _lock(on):  # t478u: 生成 / 下载 / Strata 分析 一起锁、一起放；t482u: 加「生成歌词」
        state["suno_busy"] = bool(on)
        _buttons(not on)

    def _suno_done(paths, err):
        _lock(False)
        if err is not None:
            status.config(text=f"Suno 没有完成：{err}（Suno 里已经生成好的话，点「下载最新 2 个」）")
            return
        paths = [p for p in (paths or []) if p]
        if not paths:
            status.config(text="Suno 窗口关了 / 没有返回音频（Suno 里已经生成好的话，点「下载最新 2 个」）")
            return
        dest = _media_dir()
        if not dest:
            status.config(text="没有项目 media 文件夹，音频留在：" + "；".join(paths))
            return
        try:
            news = sm.attach_audios(start_scene, paths, _record(), dest, seconds_of=audio_seconds, mode=_mode())
        except Exception as exc:  # noqa: BLE001
            status.config(text=f"存进项目失败：{exc}；音频在：" + "；".join(paths))
            return
        if on_saved:
            on_saved()
        names = "、".join(os.path.basename(p) for p in news)
        status.config(text=f"已挂到第 {start_index + 1} 场：{names}（默认 {os.path.basename(news[0])}）；"
                           f"在「编辑片段」的音频来源「音效」里可直接用")

    def _auto_filled(info):
        """t478u: 一条龙拼出提示后（主线程）：分析 JSON / 提示填进框并存档。"""
        if info["step"] != "manual":
            state["analysis"] = info["analysis"]
            state["analysis_cov"] = sm.coverage_key(state["plan"])  # t481u
            if info.get("source"):
                state["source"] = info["source"]
            state["why"] = info.get("why") or ""
            _set_ana(info["analysis"] or {})
            _set_auto_prompt(info["prompt"])
            _sync_choices()  # t481u
            _save(quiet=True)

    def _suno_auto():
        """t478u: 提示空 → 后台：Strata 分析（或按现有 JSON）→ 拼提示 → Suno 生成 → 下载挂场景。"""
        _replan()
        if not state["plan"]["segments"]:
            messagebox.showwarning("音效", "没有场景可覆盖", parent=dlg)
            return
        raw = ana_box.get("1.0", tk.END).strip()
        analysis = sm.parse_json_reply(raw) if raw else None
        plan, mode = state["plan"], _mode()
        lyr = _lyrics()  # t482u: 歌词在主线程里先读好
        _lock(True)
        status.config(text="提示是空的：正在用 Strata 分析…" if not analysis else "提示是空的：按分析 JSON 拼提示…")

        def _status(msg):
            try:
                dlg.after(0, lambda m=msg: status.config(text=str(m)))
            except (tk.TclError, RuntimeError):
                pass

        def _on_prompt(info):
            done = threading.Event()

            def ui():
                try:
                    _auto_filled(info)
                finally:
                    done.set()
            try:
                dlg.after(0, ui)
                done.wait(10)  # 先把提示填好存好，再去调 Suno
            except (tk.TclError, RuntimeError):
                pass

        def work():
            paths, err = [], None
            try:
                info = sm.run_suno_pipeline(
                    plan, "", analysis, mode=mode,
                    analyze=lambda pl: sm.analyze(pl, region, era, stage, region_en=region_en, era_en=era_en, ask=ask),
                    build=lambda a: sm.build_suno_prompt(a, plan, region, era, region_en=region_en, era_en=era_en,
                                                         stage_region=stage_region, mode=mode, lyrics=lyr),
                    generate=suno_generate, status=_status, on_prompt=_on_prompt)
                paths = info["paths"]
            except Exception as exc:  # noqa: BLE001
                err = exc
            try:
                dlg.after(0, lambda: _suno_done(paths, err))
            except (tk.TclError, RuntimeError):
                pass

        threading.Thread(target=work, daemon=True).start()

    def _suno(download_only=False):
        if suno_generate is None:
            messagebox.showinfo("音效", "这里没有接 Suno 自动生成", parent=dlg)
            return
        if state["suno_busy"] or state["busy"]:  # t478u: 防重复点 / 和手动 Strata 并发
            return
        if not download_only and not _prompt():  # t478u: 没有提示 → 自动一条龙
            _suno_auto()
            return
        fixed = ""
        if not download_only and state["plan"] is not None:  # t477u: 发送前再校验一次总秒数 / 时间段
            fixed = _refit_prompt(state["plan"].get("total") or 0.0)
        p = _prompt()
        if not p and not download_only:
            messagebox.showwarning("音效", "提示是空的", parent=dlg)
            return
        limit = sm.SUNO_LIMITS[_mode()]
        if len(p) > limit and not download_only:
            messagebox.showwarning("音效", f"提示 {len(p)} 字，超过 Suno {mode_name} 的上限 {limit} 字", parent=dlg)
            return
        if p:
            _save(quiet=True)
        _lock(True)
        mode = _mode()
        status.config(text="从 Suno 下载最上面 2 个 …" if download_only
                      else f"Suno 生成中（{mode_name}，共 {float(state['plan'].get('total') or 0):.1f} 秒）："
                           "在 Chrome（ocreativeteen）里新开一个 suno.com/create 标签 …" + (f"（{fixed}）" if fixed else ""))

        def _status(msg):
            try:
                dlg.after(0, lambda m=msg: status.config(text=str(m)))
            except (tk.TclError, RuntimeError):
                pass

        def work():
            paths, err = [], None
            try:
                paths = (suno_generate(p, mode, _status, download_only=True) if download_only
                         else suno_generate(p, mode, _status)) or []
            except Exception as exc:  # noqa: BLE001
                err = exc
            try:
                dlg.after(0, lambda: _suno_done(paths, err))
            except (tk.TclError, RuntimeError):
                pass

        threading.Thread(target=work, daemon=True).start()

    suno_btn = ttk.Button(bottom, text="生成 (Suno)", command=_suno)  # t471u
    suno_btn.pack(side=tk.LEFT, padx=(0, 6))
    fetch_btn = ttk.Button(bottom, text="下载最新 2 个", command=lambda: _suno(download_only=True))  # t472u
    fetch_btn.pack(side=tk.LEFT, padx=(6, 0))
    ttk.Button(bottom, text="保存", command=_save).pack(side=tk.LEFT, padx=(6, 0))
    lyr_btn = ttk.Button(bottom, text="生成歌词", command=_gen_lyrics)  # t482u: 只在带人声歌曲时能点
    lyr_btn.pack(side=tk.LEFT, padx=(6, 0))
    lyr_btn.state(["disabled"])
    ttk.Button(bottom, text="关闭", command=dlg.destroy).pack(side=tk.RIGHT)

    _replan()
    _set_text(lyr_box, prev.get("lyrics") or "")  # t482u: 存档的歌词
    state["lyrics"] = _lyrics()
    if prev.get("prompt") or prev.get("analysis"):  # 上次存过就先显示上次的
        raw_a = prev.get("analysis") or None
        state["old_analysis"] = bool(raw_a) and "types" not in raw_a and "type" not in raw_a  # t481u 以前的分析
        state["analysis"] = sm.normalize_analysis(raw_a, state["plan"], region, stage_region) if raw_a else None
        state["analysis_cov"] = sm.analysis_coverage_of(prev)
        state["source"] = prev.get("analysis_source") or ""
        _set_ana(state["analysis"] or {})
        _set_text(prompt_box, prev.get("prompt") or "")
        _sync_choices()
        total_now = float(state["plan"].get("total") or 0.0)
        stated = sm.prompt_total_seconds(_prompt())  # t477u: 存档提示里写的总秒数（可能是旧的）
        if state["analysis"]:  # 和按分析拼出来的一样才算「自动的」，改秒数时可以整段重拼
            for t in dict.fromkeys(x for x in (total_now, stated) if x):
                try:
                    pl = dict(state["plan"], total=t)
                    auto = sm.build_suno_prompt(sm.normalize_analysis(state["analysis"], pl), pl, region, era,
                                                region_en=region_en, era_en=era_en, stage_region=stage_region,
                                                mode=_mode(), lyrics=_lyrics())
                except Exception:  # noqa: BLE001
                    auto = ""
                if auto and auto == _prompt():
                    state["auto_prompt"] = auto
                    break
        status.config(text=f"上次存的提示（{prev.get('at', '')}）" + (f"；已有音频 {prev['audio']}" if prev.get("audio") else ""))
        fixed = _refit_prompt(stated if stated else total_now)  # t477u: 存档提示的秒数对到存档秒数算出的总长
        if fixed:
            status.config(text=f"上次存的提示（{prev.get('at', '')}）；{fixed}")
    dlg.after(150, _opening)  # t481u: 打开后先问覆盖几场，再决定分析 / 沿用
    return dlg
