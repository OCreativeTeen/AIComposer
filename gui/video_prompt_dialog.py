"""视频提示：先选叙事风格、画面、背景、演进、运镜、动画，再打开手动窗口。"""

from __future__ import annotations

import config as _cfg_mm  # t188u: is_minimax（t194u: MiniMax 5070Ti / 5060）
import tkinter as tk
from tkinter import messagebox, ttk

import config
import config_prompt
import project_manager
from gui.prompt_fyi import clean_fyi_history, pack_background_check, pack_fyi_note


def _place_popup_near(dlg: tk.Toplevel, anchor, *, below: bool) -> None:
    dlg.withdraw()
    dlg.update_idletasks()
    try:
        anchor.update_idletasks()
        ax = int(anchor.winfo_rootx())
        ay = int(anchor.winfo_rooty())
        aw = max(int(anchor.winfo_width()), 1)
        ah = max(int(anchor.winfo_height()), 1)
    except (tk.TclError, TypeError, ValueError):
        ax = int(dlg.winfo_rootx()) + 40
        ay = int(dlg.winfo_rooty()) + 80
        aw, ah = 80, 28
    w = max(int(dlg.winfo_reqwidth()), 200)
    h = max(int(dlg.winfo_reqheight()), 80)
    sw = int(dlg.winfo_screenwidth())
    sh = int(dlg.winfo_screenheight())
    gap = 8
    if below:
        x = ax
        y = ay + ah + gap
        if y + h > sh - 8:
            y = max(8, ay - h - gap)
    else:
        x = ax + aw - w
        y = ay - h - gap
        if y < 8:
            y = min(max(8, sh - h - 8), ay + ah + gap)
    x = max(8, min(x, max(8, sw - w - 8)))
    y = max(8, min(y, max(8, sh - h - 8)))
    # 不锁死宽高：内容变长（提示文字换行、FYI 历史等）时窗口会自己长高，按钮不会被裁掉。
    margin = 60
    if h > sh - margin:
        h = sh - margin
        dlg.geometry(f"{w}x{h}+{x}+{y}")
    else:
        dlg.geometry(f"+{x}+{y}")
    dlg.minsize(w, h)
    dlg.deiconify()
    if not getattr(dlg, "_fit_bound", False):
        dlg._fit_bound = True
        dlg.bind("<Configure>", lambda e, d=dlg: _keep_on_screen(d) if e.widget is d else None, add="+")
    try:
        dlg.lift()
    except tk.TclError:
        pass


def _keep_on_screen(dlg: tk.Toplevel) -> None:
    """内容长高后若底部出屏，就把窗口往上挪；同时更新 minsize。"""
    try:
        w = max(int(dlg.winfo_reqwidth()), 200)
        h = int(dlg.winfo_reqheight())
        sh = int(dlg.winfo_screenheight())
        y = int(dlg.winfo_y())
        x = int(dlg.winfo_x())
    except tk.TclError:
        return
    h = min(h, sh - 60)
    dlg.minsize(w, h)
    if y + h > sh - 48:
        ny = max(8, sh - h - 48)
        if ny != y:
            dlg.geometry(f"+{x}+{ny}")



def ask_video_submit_confirm(
    parent,
    *,
    title: str = "提交前确认",
    initial: dict | None = None,
    note: str = "",
):
    """t235u: 提交 / 全集提交前再确认一次全场背景选项（可改）。

    initial 键：visual_style / scene_style / story_style / narrator / region / era / background。
    确定 → 返回改后的 dict；取消 / Esc → None。
    """
    import tkinter as tk
    from tkinter import ttk

    import config
    import config_prompt

    init = dict(initial or {})
    box = tk.Toplevel(parent)
    box.title(title)
    box.transient(parent)
    box.resizable(False, False)
    try:
        box.grab_set()
    except tk.TclError:
        pass

    frm = ttk.Frame(box, padding=14)
    frm.pack(fill=tk.BOTH, expand=True)
    ttk.Label(
        frm,
        text="请再核对一次下面的选项（生成时间较长，确认后再提交）：",
        wraplength=520,
        justify=tk.LEFT,
    ).pack(anchor=tk.W, pady=(0, 10))

    grid = ttk.Frame(frm)
    grid.pack(fill=tk.X)
    grid.columnconfigure(1, weight=1)

    def _row(r: int, label: str, widget):
        ttk.Label(grid, text=label).grid(row=r, column=0, sticky=tk.W, pady=3, padx=(0, 8))
        widget.grid(row=r, column=1, sticky=tk.EW, pady=3)

    vs_opts = list(config.VISUAL_STYLE_OPTIONS or [])
    vs0 = config.match_visual_style(init.get("visual_style") or "") or (vs_opts[0] if vs_opts else "")
    vs_var = tk.StringVar(master=box, value=vs0)
    _row(0, "画面风格", ttk.Combobox(grid, textvariable=vs_var, values=vs_opts, state="readonly", width=42))

    # SCENE_STYLE_LABELS[i] ↔ SCENE_STYLE_CHOICES[i][0]
    ss_labels = list(config_prompt.SCENE_STYLE_LABELS or [])
    ss_key_to_lab = {}
    ss_lab_to_key = {}
    for i, (key, _en, _desc) in enumerate(config_prompt.SCENE_STYLE_CHOICES):
        lab = ss_labels[i] if i < len(ss_labels) else (key.split(" (")[0] if key else "(空)")
        ss_key_to_lab[key] = lab
        ss_lab_to_key[lab] = key
    ss_key = config_prompt.normalize_scene_style(init.get("scene_style"))
    ss_var = tk.StringVar(master=box, value=ss_key_to_lab.get(ss_key, ss_labels[0] if ss_labels else "(空)"))
    _row(1, "场景风格", ttk.Combobox(grid, textvariable=ss_var, values=ss_labels, state="readonly", width=42))

    narr_opts = [""] + [x for x in config.narrator_person_options() if (x or "").strip()]
    nar0 = (init.get("narrator") or "").strip()
    if nar0 and nar0 not in narr_opts:
        narr_opts = narr_opts + [nar0]
    nar_var = tk.StringVar(master=box, value=nar0)
    _row(2, "默认讲员", ttk.Combobox(grid, textvariable=nar_var, values=narr_opts, width=42))

    regions = [""] + list(config_prompt.SETTING_PLACES.keys())
    reg0 = (init.get("region") or "").strip()
    if reg0 and reg0 not in regions:
        regions = regions + [reg0]
    reg_var = tk.StringVar(master=box, value=reg0 if reg0 in regions else "")
    _row(3, "地域", ttk.Combobox(grid, textvariable=reg_var, values=regions, state="readonly", width=42))

    era_var = tk.StringVar(master=box, value=(init.get("era") or "").strip())
    era_cb = ttk.Combobox(grid, textvariable=era_var, values=(), state="readonly", width=42)
    _row(4, "时代", era_cb)

    def _sync_eras(*_a):
        region = (reg_var.get() or "").strip()
        eras = list(config_prompt.setting_era_labels(region) or [])
        era_cb.configure(values=eras)
        if (era_var.get() or "").strip() not in eras:
            era_var.set(eras[0] if eras else "")

    reg_var.trace_add("write", _sync_eras)
    _sync_eras()

    bg_var = tk.BooleanVar(master=box, value=bool(init.get("background", True)))
    ttk.Checkbutton(frm, text="背景（地域 · 时代 · 讲员）写入提示词", variable=bg_var).pack(
        anchor=tk.W, pady=(10, 0)
    )

    if (note or "").strip():
        ttk.Label(frm, text=note.strip(), foreground="#333", wraplength=520, justify=tk.LEFT).pack(
            anchor=tk.W, pady=(10, 0)
        )

    res = {"v": None}
    btns = ttk.Frame(frm)
    btns.pack(fill=tk.X, pady=(14, 0))

    def _cancel(_e=None):
        res["v"] = None
        try:
            box.destroy()
        except tk.TclError:
            pass

    def _ok(_e=None):
        ss_lab = (ss_var.get() or "").strip()
        res["v"] = {
            "visual_style": config.match_visual_style(vs_var.get() or "") or (vs_var.get() or "").strip(),
            "scene_style": ss_lab_to_key.get(ss_lab, ""),
            "narrator": (nar_var.get() or "").strip(),
            "region": (reg_var.get() or "").strip(),
            "era": (era_var.get() or "").strip(),
            "background": bool(bg_var.get()),
        }
        try:
            box.destroy()
        except tk.TclError:
            pass

    ttk.Button(btns, text="确定提交", command=_ok).pack(side=tk.RIGHT, padx=(8, 0))
    ttk.Button(btns, text="取消", command=_cancel).pack(side=tk.RIGHT)
    box.bind("<Escape>", _cancel)
    box.bind("<Return>", _ok)
    box.update_idletasks()
    try:
        px = parent.winfo_rootx() + max(0, (parent.winfo_width() - box.winfo_width()) // 2)
        py = parent.winfo_rooty() + max(0, (parent.winfo_height() - box.winfo_height()) // 3)
        box.geometry(f"+{px}+{py}")
    except tk.TclError:
        pass
    box.focus_set()
    box.wait_window()
    return res["v"]


# t418u: MiniMax 没有讲话（勾了「讲话当故事内容」，或「讲话」没勾）时长度不能自动，要从 6 / 9 / 12 秒里选。
# 帧数沿用 sd_image_processor.minimax_submit_seconds（24fps、17n+5 帧）：6秒=158帧，9秒=226帧，
# t498u: 「12s」夹到最长 277 帧 = 11.54 秒（存的值仍是 12s，按钮写 11.5秒）。
MINIMAX_FIXED_LENGTHS = (("6s", "6秒"), ("9s", "9秒"), ("12s", "11.5秒"))
DEFAULT_MINIMAX_FIXED_LENGTH = "6s"
MINIMAX_FIXED_LENGTH_KEY = "minimax_fixed_duration"


def minimax_fixed_length(value) -> str:
    """t418u: 记下的值 → 6s / 9s / 12s；认不出用默认 6 秒。"""
    v = str(value or "").strip().lower()
    return v if v in {k for k, _l in MINIMAX_FIXED_LENGTHS} else DEFAULT_MINIMAX_FIXED_LENGTH


def minimax_fixed_length_mode(is_minimax: bool, speaking: bool, story: bool, audio_mode: str = "none",
                              has_audio: bool = False) -> bool:
    """t418u: MiniMax 且没有讲话（讲话当故事内容，或讲话没勾）→ 长度要选 6/9/12 秒。
    讲话勾着 → 照旧自动；讲话没勾但选了场景音频（作为说话 / 唱歌）且这一场有音频 → 长度跟音频（照旧）。"""
    if not is_minimax:
        return False
    if speaking and not story:
        return False
    if not story and audio_mode in ("talk", "sing", "music") and has_audio:
        return False
    return True


AUTO10_MAX_SECONDS = 243 / 24  # t283/t504u: 最长10秒 的上限：243 帧 = 10.125 秒（合法 17*14+5 帧格）
MINIMAX_CAP_CHOICES = (("15s", "最长15秒"), ("10s", "最长10秒"))


def normalize_minimax_cap_choice(value, *, is_talk: bool = False) -> str:
    """t504u: 配说话唱歌固定 'auto'（LTX-2.5 30秒上限）；其余类型收成 '15s'（最长15秒）或 '10s'（最长10秒）。
    旧存档：auto / auto15 / 15s / 12s / 13s → 15s；auto10 / 10s / 9s / 5s / 6s / 7s → 10s。"""
    if is_talk:
        return "auto"
    raw = str(value or "").strip().lower()
    if raw in ("10s", "10", "auto10", "自动10秒", "最长10秒", "9s", "5s", "5", "6s", "7s"):
        return "10s"
    return "15s"


def minimax_cap_seconds(choice, *, tela: bool = False) -> float:
    """t504u: '15s' → tela 15.0833s (362帧) / ComfyUI 11.5417s (277帧)；'10s' → 10.125s (243帧)。"""
    from utility import sd_image_processor as _sdp

    backend_max = _sdp.TELA_MAX_SECONDS if tela else _sdp.MINIMAX_MAX_SECONDS
    if normalize_minimax_cap_choice(choice, is_talk=False) == "10s":
        return min(backend_max, AUTO10_MAX_SECONDS)
    return backend_max


def open_video_prompt_dialog(
    parent,
    anchor,
    *,
    get_scenes,
    get_style,
    copy_text,
    language: str = "",
    host_narrator: str = "",
    get_place=None,
    get_image=None,
    get_neighbor_image=None,
    get_frame_scene=None,
    copy_image=None,
    open_manual=None,
    simple_actions=None,
    saved_choice=None,
    save_choice=None,
    on_story_style=None,
    get_actor_portraits=None,
    episode=None,
    on_scene_record=None,
    apply_look=None,
) -> None:
    """生场视频：上面是简单做法（静态画面 + 声音），下面是高级做法（先选叙事风格、画面、背景、演进、运镜、动画，
    再打开手动窗口，里面放提示词和画面）。

    simple_actions: [(按钮文字, 回调), ...]，点了就关掉本窗口再调用回调。
    ``saved_choice`` 记下上次的叙事风格；关窗或提交时 ``save_choice(dict)`` 记回去。
    """
    dlg = tk.Toplevel(parent)
    dlg.title("生场视频")
    dlg.transient(parent)
    dlg.resizable(False, False)
    dlg.withdraw()

    main = ttk.Frame(dlg, padding=10)
    main.pack(fill=tk.BOTH, expand=True)

    if simple_actions:
        simple_box = ttk.LabelFrame(main, text="简单：静态画面 + 声音", padding=(8, 6))
        simple_box.pack(fill=tk.X, pady=(0, 10))

        def _run_simple(callback) -> None:
            dlg.destroy()
            callback()

        for text, callback in simple_actions:
            ttk.Button(
                simple_box, text=text, command=lambda cb=callback: _run_simple(cb)
            ).pack(side=tk.LEFT, padx=(0, 6))

    advanced = ttk.LabelFrame(main, text="高级：生成视频提示（交给 LLM）", padding=(8, 6))
    advanced.pack(fill=tk.BOTH, expand=True)
    hint = ttk.Label(advanced, wraplength=560, justify=tk.LEFT)
    hint.pack(anchor=tk.W)
    body = ttk.Frame(advanced)
    body.pack(fill=tk.BOTH, expand=True, pady=(8, 8))
    actions = ttk.Frame(advanced)
    actions.pack(fill=tk.X)

    saved_text = "keywords"  # t203u: 默认「关键字作背景」
    saved_fyi = clean_fyi_history(saved_choice)
    if isinstance(saved_choice, dict):
        picked_text = saved_choice.get("text")
        if picked_text in {k for k, _ in config_prompt.FLOW_CAPTION_CHOICES}:
            saved_text = picked_text
    initial_scene = next(iter(get_scenes() or ()), None)
    initial_mode = initial_scene.get("story_style") if isinstance(initial_scene, dict) else ""
    style_var = tk.StringVar(value=config_prompt.normalize_story_style(initial_mode) or "story_speak")
    narrative_var = tk.StringVar(value=config_prompt.story_style_narrative(style_var.get()))
    text_var = tk.StringVar(value=saved_text)
    # 视频长度：不进提示词，作为 extra 参数交给 CLI自动（Grok Imagine 视频时长）。记在 video_prompt["duration"]。
    saved_duration = saved_choice.get("duration") if isinstance(saved_choice, dict) else None
    if saved_duration == "13s":  # 旧项目存的 13s 当 12s（MiniMax 6/9/12）
        saved_duration = "12s"
    # t178u: MiniMax 存过的 10s（旧档）在换到 MiniMax 时由 _sync_backend 换成 9s（10↔9）
    if saved_duration in ("自动", "auto15", "自动15.1秒"):  # t283: 旧的「自动」= 自动15.1秒
        saved_duration = "auto"
    elif saved_duration in ("自动10秒",):
        saved_duration = "auto10"
    duration_var = tk.StringVar(value=saved_duration if saved_duration in ("6s", "10s", "15s", "7s", "9s", "12s", "auto", "auto10") else "auto")  # t227u: 默认「自动」（存过的长度照旧恢复）
    saved_visual = True
    saved_speaking = True
    saved_actor = True  # t174u: 三项默认全勾；项目 video_prompt 里存过就按存的
    saved_override = config_prompt.SLIDE_FLOW_ACTOR_OVERRIDES[0][0]
    if isinstance(saved_choice, dict):
        if "visual" in saved_choice:
            saved_visual = bool(saved_choice["visual"])
        if "speak_action" in saved_choice or "speaking" in saved_choice:
            saved_speaking = bool(saved_choice.get("speak_action", saved_choice.get("speaking")))
        if "actor" in saved_choice:
            saved_actor = bool(saved_choice["actor"])
    saved_story = False  # 讲话和动作都在 speak_action，不再单独「讲话当故事内容」
    _sv_len = saved_choice if isinstance(saved_choice, dict) else {}
    if saved_story:
        saved_speaking = False
        if saved_choice.get("actor_override") in {
            label for label, _en in config_prompt.SLIDE_FLOW_ACTOR_OVERRIDES
        }:
            saved_override = saved_choice["actor_override"]
    visual_var = tk.BooleanVar(value=saved_visual)
    speaking_var = tk.BooleanVar(value=saved_speaking)
    story_var = tk.BooleanVar(value=saved_story)  # t416u
    actor_var = tk.BooleanVar(value=saved_actor)

    def _exclusive(on_var, off_var):
        def _f(*_a):
            try:
                if on_var.get() and off_var.get():
                    off_var.set(False)
            except tk.TclError:
                pass
        return _f

    mm_fixed_var = tk.StringVar(value=minimax_fixed_length(_sv_len.get(MINIMAX_FIXED_LENGTH_KEY)))  # t418u
    speaking_var.trace_add("write", _exclusive(speaking_var, story_var))
    story_var.trace_add("write", _exclusive(story_var, speaking_var))
    override_var = tk.StringVar(value=saved_override)
    # t163u: 画面 / 背景 / 演进 / 运镜 也记在项目 video_prompt 里；对这一场不能用时退回默认，但不覆盖记下的值
    _sv = saved_choice if isinstance(saved_choice, dict) else {}

    def _pick(key, choices, default):
        val = _sv.get(key)
        return val if val in {k for k, _ in choices} else default

    saved_frame = _pick("frame", config_prompt.VIDEO_FLOW_FRAME_CHOICES, "one")
    frame_fallback = (saved_frame == "two"
                      and not (get_image is not None and get_image("clip_image_last")))
    frame_var = tk.StringVar(value="one" if frame_fallback else saved_frame)
    bg_var = tk.StringVar(value=_pick("bg", config_prompt.VIDEO_FLOW_BACKGROUND_CHOICES, "none"))
    evolve_var = tk.StringVar(value=config_prompt.normalize_video_evolve(_sv.get("evolve") or "keep"))
    _saved_kind = config_prompt.migrate_video_kind(
        _sv.get("video_kind"), _sv.get("audio_mode"), _sv.get("develop"))
    video_kind_var = tk.StringVar(value=_saved_kind)
    _saved_camera = str(_sv.get("camera") or "")
    camera_var = tk.StringVar(value=config_prompt.normalize_video_camera(_saved_camera))
    cut_var = tk.StringVar(value=config_prompt.normalize_video_transition(_sv.get("cut") or "", _saved_camera))
    motion_var = tk.StringVar(value="")

    from gui.slide_prompt_dialog import pack_narrative_choices, pack_scene_field_choices

    narrative_row = ttk.Frame(body)
    narrative_row.pack(anchor=tk.W, fill=tk.X, pady=(0, 8))
    # 叙事风格在生成场景时已经写进人物和讲话，这里不再改。
    kind_box = ttk.LabelFrame(narrative_row, text="视频类型", padding=(8, 4))
    kind_box.pack(side=tk.LEFT, anchor=tk.N, padx=(0, 8))
    kind_buttons = {}
    kind_cols = (ttk.Frame(kind_box), ttk.Frame(kind_box))
    kind_cols[0].pack(side=tk.LEFT, anchor=tk.N)
    kind_cols[1].pack(side=tk.LEFT, anchor=tk.N, padx=(10, 0))
    _kind_left = ("speak", "talk", "still", "report", "city", "site")
    for value, label in config_prompt.VIDEO_KIND_CHOICES:
        btn = ttk.Radiobutton(kind_cols[0 if value in _kind_left else 1], text=label, value=value, variable=video_kind_var)
        btn.pack(anchor=tk.W)
        kind_buttons[value] = btn
    from utility.scene_beats import normalize_develop

    develop_var = tk.StringVar(value=config_prompt.video_kind_develop(_saved_kind, _sv.get("develop")))
    text_box = ttk.LabelFrame(narrative_row, text="说明文字", padding=(8, 4))
    text_box.pack(side=tk.LEFT, anchor=tk.N, padx=(8, 0))
    for value, label in config_prompt.FLOW_CAPTION_CHOICES:
        ttk.Radiobutton(text_box, text=label, value=value, variable=text_var).pack(anchor=tk.W)
    from utility.actor_pick import actor_choice_rows, portrait_positions_from

    _open_scene = initial_scene if isinstance(initial_scene, dict) else {}
    _open_portraits = None
    if callable(get_actor_portraits) and _open_scene:
        try:
            _open_portraits = list(get_actor_portraits(_open_scene) or [])
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 人物肖像没列出来：{exc}")
            _open_portraits = None
    if _open_portraits is None:
        actor_picks = actor_choice_rows(_open_scene, style=(get_style() or "") if callable(get_style) else "")
    else:
        actor_picks = actor_choice_rows(_open_scene, portrait_positions=portrait_positions_from(_open_portraits))
    _scene_fields, _scene_buttons = pack_scene_field_choices(
        narrative_row, visual_var, speaking_var, actor_var, override_var, anchor=tk.N,
        speaking_label="讲话动作 (speak_action)", actor_rows=actor_picks,
    )
    actor_known = list(getattr(_scene_fields, "actor_known", []))
    actor_chosen = getattr(_scene_fields, "actor_chosen", lambda: [])

    # t322u: 画面 / 背景 / 演进 / 运镜 放在同一行，接在「写进提示词的内容」右边（不再单占一行，省出高度给下面）
    groups = ttk.Frame(narrative_row)
    groups.pack(side=tk.LEFT, anchor=tk.N, padx=(8, 0))

    background_box = ttk.LabelFrame(groups, text="背景", padding=(8, 4))
    background_box.pack(side=tk.LEFT, anchor=tk.N, padx=(0, 8))
    bg_buttons = []
    for value, label in config_prompt.VIDEO_FLOW_BACKGROUND_CHOICES:
        btn = ttk.Radiobutton(background_box, text=label, value=value, variable=bg_var)
        btn.pack(anchor=tk.W)
        bg_buttons.append(btn)

    evolve_box = ttk.LabelFrame(groups, text="演进", padding=(8, 4))
    evolve_box.pack(side=tk.LEFT, anchor=tk.N, padx=(0, 8))
    evolve_buttons = []
    for value, label in config_prompt.VIDEO_FLOW_EVOLVE_CHOICES:
        btn = ttk.Radiobutton(evolve_box, text=label, value=value, variable=evolve_var)
        btn.pack(anchor=tk.W)
        evolve_buttons.append(btn)

    camera_box = ttk.LabelFrame(groups, text="运镜", padding=(8, 4))
    camera_box.pack(side=tk.LEFT, anchor=tk.N, padx=(0, 8))
    for value, label in config_prompt.VIDEO_FLOW_CAMERA_CHOICES:
        ttk.Radiobutton(camera_box, text=label, value=value, variable=camera_var).pack(anchor=tk.W)
    cut_box = ttk.LabelFrame(groups, text="转场", padding=(8, 4))
    cut_box.pack(side=tk.LEFT, anchor=tk.N)
    for value, label in config_prompt.VIDEO_FLOW_TRANSITION_CHOICES:
        ttk.Radiobutton(cut_box, text=label, value=value, variable=cut_var).pack(anchor=tk.W)


    def current_choice() -> dict:
        return {
            "duration": duration_var.get(),
            MINIMAX_FIXED_LENGTH_KEY: minimax_fixed_length(mm_fixed_var.get()),  # t418u
            "text": text_var.get(),
            "visual": bool(visual_var.get()),
            "speaking": bool(speaking_var.get()) and not bool(story_var.get()),
            config_prompt.SPEAKING_STORY_KEY: bool(story_var.get()),  # t416u
            "actor": bool(actor_var.get()),
            "actor_override": override_var.get(),
            "image": image_to_save(),
            "first_frame": first_to_save(),
            "last_frame": last_to_save(),
            "fyi_history": get_fyi_history(),
            "background": bool(bg_include_var.get()),
            # t163u: 新加的记忆项（过渡场景 / 没有结束图时退回的画面不写回）
            "frame": saved_frame if (frame_fallback and frame_var.get() == "one") else frame_var.get(),
            "bg": bg_var.get(),
            "evolve": evolve_var.get(),
            "camera": camera_var.get(),
            "cut": cut_var.get(),
            "fyi_include": bool(fyi_include_var.get()),
            "backend": backend_var.get(),
            "video_kind": video_kind_var.get(),
            "develop": normalize_develop(develop_var.get()),
            "audio_mode": (
                "talk" if video_kind_var.get() == "talk"
                else "music" if video_kind_var.get() in config_prompt.VIDEO_BG_KINDS
                else "none"
            ),
            "strata_polish": bool(polish_var.get()),  # t166u
            "h3_workflow": "r2v_fast8",  # t509u: MiniMax 固定 FastH3
            "video_model": video_model_var.get(),  # t509u: minimax / ltx / longcat
            "video_model_by_kind": dict(_model_by_kind),  # t509u: 按视频类型记住模型选择
            "last_frame_enhance": enhance_var.get(),  # t376u: 分节尾帧增强 none / seedvr2 / grok（2026-12-08：旧 moss / qn = seedvr2）
        }

    def remember() -> None:
        if save_choice is None:
            return
        try:
            save_choice(current_choice())
        except Exception as exc:  # noqa: BLE001
            print(f"视频提示：选择没有记下：{exc}")

    def refresh_choices(*_args) -> None:
        two = last_choice() not in ("", "none")  # 尾帧有文件就用，不再手选
        for btn in evolve_buttons:
            btn.configure(state=("disabled" if two else "normal"))
        keep_words = text_var.get() == "keep"
        for btn in bg_buttons:
            btn.configure(state=("normal" if keep_words else "disabled"))
        go.config(text="提交")
        story_kind = config_prompt.normalize_video_kind(video_kind_var.get()) in (
            "story_link", "story_chain", "story_fit")
        for btn in getattr(_scene_fields, "content_buttons", []):
            btn.state(["disabled"] if story_kind else ["!disabled"])
        for btn in getattr(_scene_fields, "actor_live_buttons", []):
            btn.state(["disabled"] if story_kind else ["!disabled"])
        _combo = getattr(_scene_fields, "override_combo", None)
        if _combo is not None:
            if story_kind:
                _combo.configure(state="disabled")
            else:
                _combo.configure(state=("readonly" if actor_var.get() else "disabled"))
        if config_prompt.normalize_video_kind(video_kind_var.get()) == "story_link":
            base = (
                "故事表演 · 连接：分成几段只看有几张图，跟音频多长无关。"
                "首帧和尾帧是一段。有 Frame 1 就是两段。再有 Frame 2 就是三段。有 Frame 2 却没有 Frame 1，就把 Frame 2 当作 Frame 1。"
                "这一场的音频按节数等分，灌进每一段；画面再缩放到分到的那一段音频。"
                "长度只选 15 秒、10 秒或 5 秒，没有自动。"
                "相邻两张图各交给 MiniMax 生成一段（带人物肖像）。一台机器一次只提交一段。"
                "两台都已经在做的时候不再提交下一段，等有一台做完再交。"
                "先做完的先记在表上。每一段演对应的那一节。场景不拆开。拼成一条。"
                "拼的时候丢掉生成的声音。平分超过所选秒数就按所选秒数生成，拼完仍要伸缩。"
                "场景描述、讲话动作、人物这几项灰掉。只用于 MiniMax。"
            )
        elif config_prompt.normalize_video_kind(video_kind_var.get()) == "story_chain":
            base = (
                "故事表演 · 分节：分成几场只看有几张图，跟音频多长无关。"
                "首帧和尾帧是一场。有 Frame 1 就是两场。再有 Frame 2 就是三场。有 Frame 2 却没有 Frame 1，就把 Frame 2 当作 Frame 1。"
                "每一场演对应的那一节，首帧和尾帧就是这一节的两张图。"
                "长度只选 15 秒、10 秒或 5 秒，没有自动。音频按节数等分写进每一场，画面再缩放。"
                "MiniMax 生成时，画面只在这两张之间慢慢变，最后落在尾帧，不切到别的镜头，也不换成别的场景。"
                "拆开的每一场写进一张表。连得上的机器一起做，一台做完就领下一场。"
                "谁先做完谁先导入，不等其他场。场景描述、讲话动作、人物这几项灰掉。"
            )
        elif story_kind:
            base = (
                "故事表演只把这一场的 story 写进提示词。"
                "场景描述、讲话动作、人物这几项灰掉，勾了也不写。"
                "视频用起始图里已有的场景和人物来演这一段 story，不另加人物或场景的描述。"
                + ("尾帧选了，视频从首帧走到尾帧。" if two else "没选尾帧就只有首帧。")
                + "视频类型决定画面怎样往下走。配背景 · 基本不动时，人物几乎静止，手停在原处；有首帧和尾帧且背景不同，只让背景慢慢变过去。其他类型的人可以按正常速度动。"
                + "选 Grok / Gemini / MiniMax 后点提交。选择记在项目里。"
            )
        else:
            base = (
                "勾选的场景描述、讲话动作、人物会写进提示词。人物按人勾，有肖像的默认都勾上；灰色的是没有肖像，不送。"
                "圆括号里是这个人的动作，不念出来；括号外才是说出来的话。"
                "半角方括号里是环境声或音乐，也不念出来。"
                + ("尾帧选了，视频从首帧走到尾帧。" if two else "没选尾帧就只有首帧。")
                + "视频类型决定画面怎样往下走。配说话唱歌时嘴巴跟着人声动。配背景时嘴巴不动，没有对口型。配背景 · 基本不动时，人物几乎静止，姿势不变，手停在原处，不要挥手；有首帧和尾帧且背景不同，只让背景慢慢变过去。"
                + "选 Grok / Gemini / MiniMax 后点提交。选择记在项目里。"
            )
        hint.config(text=base)

    def close() -> None:
        remember()
        dlg.destroy()

    _episode_state = {"started": False}  # t172u: 全集提交：这一场的提示词做出来了（已交给打磨 / 发送）
    _seg_start = {"path": ""}  # 分节：这一节的起始图（上一节的原末帧；深视频用到且还没增强过才修）
    _hold_server = {"key": ""}  # 双机：这一场（含拆开的几段 / 几节）固定用这一台

    batch_settings = None

    def selected(var):
        return batch_settings[str(var)] if batch_settings is not None else var.get()

    def _seg_count(sc) -> int:
        """t370u: 这一场讲话按 <Ns> / <s> 分成几节（1 = 不分）。
        t418u: MiniMax 没有讲话（讲话当故事内容 / 讲话没勾）不分节：选的长度最多 12 秒，一段就够。"""
        try:
            mode = (sc or {}).get("story_style") if isinstance(sc, dict) else ""
            if config_prompt.normalize_story_style(mode) == "story_act":
                return 1
            _vk_seg = config_prompt.normalize_video_kind(selected(video_kind_var))
            if _cfg_mm.is_minimax(selected(backend_var)) and _cfg_mm.normalize_video_model(selected(video_model_var), video_kind=_vk_seg) in ("ltx", "longcat", "infinitetalk", "infinitetalk_4"):
                return 1  # LTX / LongCat 不走 MiniMax 分节
            if _vk_seg != "speak":
                return 1  # 配说话 / 配唱歌 / 表演故事按长度分节，不按 <s> 再拆一场
            if _cfg_mm.is_minimax(selected(backend_var)) and (selected(story_var) or not selected(speaking_var)):
                return 1
        except (NameError, tk.TclError):
            pass
        fn = episode.get("segments") if isinstance(episode, dict) else None
        if not callable(fn) or not isinstance(sc, dict):
            return 1
        try:
            return max(1, int(_seg_hook(fn, sc) or 1))
        except Exception:  # noqa: BLE001
            return 1

    def _seg_hook(fn, sc):
        """纯动作和说话留在同一场，不再把只有括号的几段拆成单独一场。只有手工 <s> 才分成多节。"""
        return fn(sc)

    def _segmented_single() -> bool:
        if not (isinstance(episode, dict) and callable(open_manual)
                                 and callable(episode.get("split")) and callable(episode.get("import"))):
            return False
        scs = [s for s in (get_scenes() or []) if isinstance(s, dict)]
        return len(scs) == 1 and _seg_count(scs[0]) > 1

    def _story_link_video(prompt, images, extra, key, status):
        """一段一段生成，无声拼成一条。伸缩和灌回原来的声音在导入时做。"""
        from utility.story_link import run_story_link

        gen = episode.get("generate") if isinstance(episode, dict) else None
        if not callable(gen):
            raise RuntimeError("表演故事 · 连接没有 MiniMax 生成。")

        def generate(p, imgs, ex, st):
            return gen(p, imgs, ex, key or "", st)

        return run_story_link(prompt, images, extra, generate, status)

    def _post_link(fn) -> None:
        try:
            if dlg.winfo_exists():
                dlg.after(0, fn)
                return
        except tk.TclError:
            pass
        try:
            parent.after(0, fn)
        except tk.TclError:
            fn()

    def _start_link_one(prompt, images, extra, scene) -> None:
        """单场提交：按图一段一段生成，拼好后自动导入。导入成功就关掉这个窗口。"""
        import threading

        hint.config(text="表演故事 · 连接：按图一段一段生成…", foreground="#1f5fbf")
        try:
            go.state(["disabled"])
        except tk.TclError:
            pass

        def work() -> None:
            def st(msg) -> None:
                print("🎬 " + str(msg))

                def ui() -> None:
                    try:
                        hint.config(text=str(msg)[:180], foreground="#1f5fbf")
                    except tk.TclError:
                        pass

                _post_link(ui)

            try:
                # 单场的每一段进一张表。连得上的机器一起领，谁先做完谁领下一段。
                # 段都齐了才按表的顺序拼，再导入。tela 只查 tela，不再误查 ComfyUI。
                from utility import minimax_dual as _mmd_link
                from utility.story_link import LinkTable, link_parts, run_story_link, start_link_workers

                _bk = str(extra.get("video_backend") or "")
                _keys = _mmd_link.dual_servers(_bk)
                _loads = _mmd_link.probe_servers(_keys)
                _up = [k for k in _keys if _loads.get(k) is not None]
                if not _up:
                    _kind = "tela" if __import__("config").is_tela(_bk) else "ComfyUI"
                    raise RuntimeError(f"表演故事 · 连接：两台 {_kind} 都连不上")
                st("表演故事 · 连接：用 " + "、".join(_mmd_link.server_label(k) for k in _up))
                _table = LinkTable()
                _box = {}
                _ev = __import__("threading").Event()

                def _on_scene(_scene, path, error) -> None:
                    _box["path"] = path
                    _box["error"] = error
                    _ev.set()

                def _gen(p, imgs, ex, server, status) -> str:
                    return episode["generate"](p, imgs, ex, server, status)

                if extra.get("talk_continue"):
                    def _gen_one(p, imgs, ex, status) -> str:
                        return episode["generate"](p, imgs, ex, _up[0], status)

                    path = run_story_link(prompt, images, extra, _gen_one, st)
                    _box["path"] = path
                    _box["error"] = ""
                    _ev.set()
                else:
                    _crew = start_link_workers(_table, _up, _gen, _on_scene, st)
                    _table.add_scene(0, "这一场", scene, link_parts(prompt, images, extra))
                    st(_table.text())
                    _table.close()
                    _crew.join()
                if not _ev.wait(5):
                    raise RuntimeError("这一场没有交回结果")
                if _box.get("error") or not _box.get("path"):
                    raise RuntimeError(_box.get("error") or "没有拼上")
                path = _box["path"]
            except Exception as exc:  # noqa: BLE001
                def _err(exc=exc) -> None:
                    try:
                        go.state(["!disabled"])
                    except tk.TclError:
                        pass
                    messagebox.showerror("表演故事 · 连接", str(exc), parent=dlg if _dlg_ok() else parent)
                _post_link(_err)
                return

            def go_imp() -> None:
                importer = episode.get("import") if isinstance(episode, dict) else None
                if not callable(importer) or not isinstance(scene, dict):
                    messagebox.showinfo("表演故事 · 连接", f"视频已生成：\n{path}", parent=parent)
                    return
                try:
                    hint.config(text="拼好了，正在导入。画面会伸缩到这一场的音频，再灌回原来的声音。")
                except tk.TclError:
                    pass

                def done(ok, why="") -> None:
                    if ok:
                        print("🎬 表演故事 · 连接已导入")
                        messagebox.showinfo(
                            "表演故事 · 连接",
                            "这一场已导入。画面已对齐原来的音频，声音是原来的。",
                            parent=parent,
                        )
                        try:
                            dlg.destroy()
                        except tk.TclError:
                            pass
                        return
                    try:
                        go.state(["!disabled"])
                    except tk.TclError:
                        pass
                    messagebox.showerror(
                        "表演故事 · 连接", f"视频生成了，导入失败：{why}\n{path}",
                        parent=dlg if _dlg_ok() else parent)

                try:
                    importer(scene, path, lambda ok, why="": _post_link(lambda: done(ok, why)))
                except Exception as exc:  # noqa: BLE001
                    messagebox.showerror("表演故事 · 连接", str(exc), parent=parent)

            _post_link(go_imp)

        threading.Thread(target=work, daemon=True).start()

    def _dlg_ok() -> bool:
        try:
            return bool(dlg.winfo_exists())
        except tk.TclError:
            return False

    def on_go(backend: str = "grok", account: str = "", deliver=None, quiet: bool = False) -> None:
        fyi_text = batch_settings["fyi"] if batch_settings is not None else get_fyi_text()
        fyi_now = (fyi_text or "").strip() if selected(fyi_include_var) else ""
        _kind = config_prompt.normalize_video_kind(selected(video_kind_var), selected(audio_mode_var))
        story_on = _kind in ("story_link", "story_chain", "story_fit")  # 讲话是局外人的素材，画面里的人表演这件事
        use_sp = bool(selected(speaking_var)) and not story_on
        # 什么都没勾、但写了注意 / FYI：只按 FYI 让图动起来（同图片提示「仅修改」）。
        from utility.actor_pick import actor_choice_rows as _actor_rows_for
        from utility.actor_pick import block_all_actors, keys_to_keep, portrait_positions_from, scene_keeping_actors

        if batch_settings is not None and "actor_known" in batch_settings:
            _known = batch_settings.get("actor_known") or []
            _chosen_keys = batch_settings.get("actor_chosen") or []
            _block_actors = bool(batch_settings.get("actor_block"))
        else:
            _chosen_keys = list(actor_chosen())
            _known = list(actor_known)
            _block_actors = block_all_actors(actor_picks, _chosen_keys)
        scenes = [s for s in (get_scenes() or []) if isinstance(s, dict)]
        if not scenes:
            messagebox.showwarning("视频提示", "没有可用场景", parent=dlg)
            return
        live_scene = scenes[0]
        try:  # t467u: 承接场的首尾图还在后台增强：等它好了再用这两张图
            from utility import bridge_enhance as _bridge_enh

            _pending_bridge = len(scenes) == 1 and _bridge_enh.is_pending(scenes[0])
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 承接场增强状态没查到：{exc}")
            _pending_bridge = False
        if _pending_bridge:
            if quiet:  # 全集 / 本集：过几秒再做这一场（批量等 deliver 回来）
                print("⏳ 承接场首尾图还在增强，等它好了再做提示词…")
                _episode_state["started"] = True
                dlg.after(3000, lambda: on_go(backend, account, deliver=deliver, quiet=quiet))
            else:
                messagebox.showinfo("视频提示", "这一场是承接场，首尾两张图还在后台增强（通常一两分钟）。"
                                    "好了会自动换上，请稍后再提交。", parent=dlg)
            return

        def _rows_for(sc):
            portraits = None
            if callable(get_actor_portraits):
                try:
                    portraits = list(get_actor_portraits(sc) or [])
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ 人物肖像没列出来：{exc}")
                    portraits = None
            if portraits is None:
                return _actor_rows_for(sc, style=(get_style() or "") if callable(get_style) else "")
            return _actor_rows_for(sc, portrait_positions=portrait_positions_from(portraits))

        _narrowed = []
        _cast_on = False
        for _sc in scenes:
            _rows = _rows_for(_sc)
            _keep = [] if _block_actors else keys_to_keep(_rows, _known, _chosen_keys)
            _cast_on = _cast_on or bool(_keep)
            _narrowed.append(scene_keeping_actors(_sc, _rows, _keep))
        scenes = _narrowed
        fyi_only = not (selected(visual_var) or use_sp or story_on or _cast_on)
        if fyi_only and not fyi_now:
            messagebox.showwarning("视频提示", "场景描述、讲话、人物或注意/FYI 至少要有一项。", parent=dlg)
            return
        scene_mode = config_prompt.normalize_story_style(
            (scenes[0].get("story_style") if scenes else "") or style_var.get()
        ) or "story_speak"
        performance = scene_mode == "story_act"
        performance_host = False
        if performance:
            scenes, performance_host = config_prompt.story_performance_video_scenes(
                scenes, include_cast=_cast_on, audible=not story_on,
            )
            story_on = story_on or not performance_host
            use_sp = not story_on
            fyi_only = False
        # t490u: 对位（第一个开口的人 = <1>，人物名单跟着对调）不在生视频时做了：建项目 / 打开项目 /
        # 切到这一场时程序已经存进场景（utility/speaker_order.py）。这里只检查，不改编号。
        record_scenes = scenes
        if not performance:
            for _warn in config_prompt.video_speaker_order_warnings(scenes):
                print(_warn)
        speaker_bindings = []
        if use_sp and not performance and config_prompt.normalize_story_style(scene_mode) in ("story_speak", "podcast"):
            speaker_bindings = list(dict.fromkeys(
                binding for scene in scenes if (binding := config_prompt.video_speaker_image_binding(scene))
            ))
        # t225u: 长度「自动」：每一场按自己的 speaking 估算（全集 / 本集从这一场起也是一场一场算）
        _dur = selected(duration_var)
        _auto10 = _dur == "auto10"  # t283: 自动10秒：和自动一样算，但一段最长 10 秒（243 帧 = 10.125 秒）
        if _auto10:
            _dur = "auto"
        _is_tela = _cfg_mm.is_tela(backend)  # 2026-12-08d: tela 上限 15.08 秒 / 文字估算 +1 秒
        _clip_audio_seconds = 0.0
        try:
            _apath = (get_image("clip_audio") or "") if get_image is not None else ""
            if _apath:
                from utility import sd_image_processor as _sdp_a

                _clip_audio_seconds = float(_sdp_a.h3_audio_seconds(_apath) or 0)
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 场景音频长度没读出来：{exc}")
        _mm_cap_choice = ""
        _mm_cap_seconds = 0.0
        if _cfg_mm.is_minimax(backend):
            if _kind == "talk":
                _dur = "auto"
                _auto10 = False
            else:
                _mm_cap_choice = normalize_minimax_cap_choice("auto10" if _auto10 else _dur, is_talk=False)
                _mm_cap_seconds = minimax_cap_seconds(_mm_cap_choice, tela=_is_tela)
                _auto10 = (_mm_cap_choice == "10s")
                _dur = "auto"
        _link_chain = []
        _link_plan = None
        _link_stories = []
        _link_full_story = ""
        _picture_hops = False
        _hop_audio = ""
        _no_audio_split = False
        _hop_speed_up = False
        _selected_model = _cfg_mm.normalize_video_model(selected(video_model_var), video_kind=_kind)
        _use_ltx25 = bool(_cfg_mm.is_minimax(backend) and _selected_model == "ltx")
        _use_longcat = bool(_cfg_mm.is_minimax(backend) and _selected_model == "longcat")
        _use_infinitetalk = bool(_cfg_mm.is_minimax(backend) and _selected_model in ("infinitetalk", "infinitetalk_4"))
        _it_steps = 4 if _selected_model == "infinitetalk_4" else 6
        _use_asus_model = _use_ltx25 or _use_longcat or _use_infinitetalk
        if story_on and _dur == "auto" and not _cfg_mm.is_minimax(backend):
            _dur = "15s"
            _auto10 = False
        if _use_asus_model:
            _m_label = "LTX-2.5" if _use_ltx25 else f"InfiniteTalk {_it_steps}步" if _use_infinitetalk else "LongCat"
            if _clip_audio_seconds <= 0:
                _msg_no_aud = f"{_m_label} 需要场景音频，这一场没有音频，无法用 {_m_label} 生成。请改选 MiniMax 或先添加场景音频。"
                if quiet:
                    raise RuntimeError(_msg_no_aud)
                messagebox.showwarning("生场视频", _msg_no_aud, parent=dlg)
                return
            _no_audio_split = True
            # t509u: 整段音频都用，不截断。上限只决定 LTX 每段最长（talk 固定 30 秒）。
            _eff_sec = _clip_audio_seconds
            _dur = f"{_eff_sec:.10g}s"
            if _use_ltx25:
                from utility.ltx25_video import LTX25_MAX_SECONDS, plan_ltx25_segments

                _ltx_seg_max = float(LTX25_MAX_SECONDS)
                if _kind != "talk" and _mm_cap_seconds > 0:
                    _ltx_seg_max = min(_ltx_seg_max, _mm_cap_seconds)
                _ltx_plan = plan_ltx25_segments(_eff_sec, max_seconds=_ltx_seg_max)
                print(
                    f"LTX-2.5 @ 192.168.1.185（{_kind}）：音频 {_eff_sec:.2f} 秒（原长，不截断），"
                    + (f"单段 1080p 生成（每段 ≤ {_ltx_seg_max:.2f} 秒）" if _ltx_plan["parts"] == 1
                       else f"每段最长 {_ltx_seg_max:.2f} 秒，等分为 {_ltx_plan['parts']} 段衔接并混回原音频")
                )
            elif _use_infinitetalk:
                from utility.infinitetalk_video import plan_infinitetalk_windows

                _it_plan = plan_infinitetalk_windows(_eff_sec)
                print(
                    f"InfiniteTalk @ 192.168.1.185（{_kind}）：音频 {_eff_sec:.2f} 秒（原长，不截断），"
                    f"{_it_plan['windows']} 个窗口（首窗 81 帧 + 续接 {_it_plan['extend_windows']} 窗），"
                    f"832×480 {_it_steps} 步 + SageAttention，RTX VSR 1080p 生成。"
                )
            else:
                print(f"LongCat @ 192.168.1.185（{_kind}）：音频 {_eff_sec:.2f} 秒（原长，不截断），"
                      "流式分段 25fps + RTX VSR 1080p 生成。")
        elif _kind == "story_link":
            if not _cfg_mm.is_minimax(backend):
                _msg = "表演故事 · 连接只用于 MiniMax。"
                if quiet:
                    raise RuntimeError(_msg)
                messagebox.showwarning("生场视频", _msg, parent=dlg)
                return
            from utility.story_link import existing_link_images, plan_link, story_frames_error

            from utility import image_hd as _hd_link
            from utility import sd_image_processor as _sdp_link

            _sc0 = scenes[0] if scenes else {}
            _bad_frames = story_frames_error(_sc0)
            if _bad_frames:
                print(f"表演故事 · 连接：{_bad_frames}")
                if quiet:
                    raise RuntimeError(_bad_frames)
                messagebox.showwarning("生场视频", _bad_frames, parent=dlg)
                return
            _link_chain = existing_link_images(_sc0)
            if _cfg_mm.is_minimax(backend):
                import os as _os_link

                for _item in _link_chain:
                    if _item["slot"] not in _hd_link.HD_SLOTS:
                        continue
                    _new = _hd_link.ensure_slot_hd(_sc0, _item["slot"])
                    if _new and _os_link.path.isfile(_new):
                        _item["path"] = _new
                _saved_last = str(_sc0.get("clip_image_last") or "")
                if _link_chain and not (_saved_last and _os_link.path.isfile(_saved_last)):
                    _link_chain[-1]["path"] = _link_chain[0]["path"]
            _cap_link = _mm_cap_seconds or (_sdp_link.TELA_MAX_SECONDS if _is_tela else _sdp_link.MINIMAX_MAX_SECONDS)
            try:
                _link_plan = plan_link(_clip_audio_seconds, len(_link_chain), _cap_link)
            except ValueError as exc:
                if quiet:
                    raise RuntimeError(str(exc)) from exc
                messagebox.showwarning("生场视频", str(exc), parent=dlg)
                return
            _dur = f"{_link_plan['gen_seconds']:.10g}s"
            _names = "、".join(item["label"] for item in _link_chain)
            print(
                f"表演故事 · 连接：{_names}，共 {len(_link_chain)} 张图，{_link_plan['hops']} 段，"
                f"音频 {_link_plan['audio_seconds']:.2f} 秒，每段生成 {_link_plan['gen_seconds']:.2f} 秒"
                + (
                    f"（等分 {_link_plan['share_seconds']:.2f} 秒超过最长 {_cap_link:.2f}，按最长生成，拼完再伸缩）"
                    if _link_plan["capped"] else ""
                )
            )
        elif (_kind == "talk" or _kind in config_prompt.VIDEO_BG_KINDS) and _cfg_mm.is_minimax(backend) and _clip_audio_seconds > 0:
            from utility.story_link import existing_link_images, picture_frames_error, plan_link, plan_talk
            from utility import image_hd as _hd_pic
            from utility import sd_image_processor as _sdp_pic

            _sc_pic = scenes[0] if scenes else {}
            _bad_pic = picture_frames_error(_sc_pic)
            if _bad_pic:
                print(f"生场视频：{_bad_pic}")
                if quiet:
                    raise RuntimeError(_bad_pic)
                messagebox.showwarning("生场视频", _bad_pic, parent=dlg)
                return
            _pic_chain = existing_link_images(_sc_pic)
            import os as _os_pic

            for _item in _pic_chain:
                if _item["slot"] not in _hd_pic.HD_SLOTS:
                    continue
                _new = _hd_pic.ensure_slot_hd(_sc_pic, _item["slot"])
                if _new and _os_pic.path.isfile(_new):
                    _item["path"] = _new
            _saved_last_pic = str(_sc_pic.get("clip_image_last") or "")
            if _pic_chain and not (_saved_last_pic and _os_pic.path.isfile(_saved_last_pic)):
                _pic_chain[-1]["path"] = _pic_chain[0]["path"]
            _cap_pic = _mm_cap_seconds or (_sdp_pic.TELA_MAX_SECONDS if _is_tela else _sdp_pic.MINIMAX_MAX_SECONDS)
            _names_pic = "、".join(item["label"] for item in _pic_chain) or "首帧"
            if len(_pic_chain) >= 2:
                if _kind == "talk":
                    _link_plan = plan_talk(_clip_audio_seconds, len(_pic_chain), _cap_pic)
                else:
                    _link_plan = plan_link(_clip_audio_seconds, len(_pic_chain), _cap_pic)
                _dur = f"{_link_plan['gen_seconds']:.10g}s"
                _hop_speed_up = False
                _no_audio_split = True
                if int(_link_plan["hops"]) >= 2 or _link_plan.get("talk_continue"):
                    _picture_hops = True
                    _link_chain = _pic_chain
                if _link_plan.get("talk_continue"):
                    print(
                        f"配说话唱歌：{_names_pic}，共 {len(_pic_chain)} 张图，"
                        f"音频 {_link_plan['audio_seconds']:.2f} 秒，按最长 {_cap_pic:.2f} 秒切段。"
                        f"先按图生成 {_link_plan['hops']} 段，再续生 {len(_link_plan.get('continue_spans') or [])} 段。"
                    )
                else:
                    print(
                        f"{'配说话唱歌' if _kind == 'talk' else '配背景'}：{_names_pic}，"
                        f"共 {len(_pic_chain)} 张图，{_link_plan['hops']} 段，"
                        f"音频等分 {_link_plan['share_seconds']:.2f} 秒，每段生成 {_link_plan['gen_seconds']:.2f} 秒"
                        + (
                            "。这一段超过最长，按最长生成，回来再缩回这一段的音频。"
                            if _link_plan["capped"] else ""
                        )
                    )
            elif _clip_audio_seconds > _cap_pic + 0.05:
                _dur = f"{_cap_pic:.10g}s"
                _no_audio_split = True
                _hop_speed_up = _kind == "talk"
                print(
                    f"{'配说话唱歌' if _kind == 'talk' else '配背景'}：只有{_names_pic}，不按音频拆开。"
                    f"音频 {_clip_audio_seconds:.2f} 秒超过 {_cap_pic:.2f} 秒，按最长生成，回来再缩回原音频。"
                )
            else:
                print(f"{'配说话唱歌' if _kind == 'talk' else '配背景'}：{_names_pic}，一段生成，长度跟音频。")
        _segment_cap = 0.0
        _chain_seconds = 0.0
        _fit_audio = False
        _speech_speed, _speech_normal = 1.0, 0.0  # t151u: 语速档（MiniMax 不加音频的「自动」才会 < 1）
        # t494u: Grok / Gemini 长度没手动改过 → 按这一场的讲话估算选 6 / 10 / 15 秒（全集提交一场一场选）
        _len_manual_now = (batch_settings.get("len_manual", _len_manual[0])
                           if batch_settings is not None else _len_manual[0])
        if (_dur in _LEN_STD and not _cfg_mm.is_minimax(backend) and use_sp and not story_on
                and not performance and not _len_manual_now):
            _sp_secs, _auto_len = config_prompt.scenes_std_length(scenes)
            if _auto_len:
                if _auto_len != _dur:
                    print(f"⏱ 讲话≈{_sp_secs:.1f}秒 → 长度自动选 {_auto_len[:-1]} 秒（原来 {_dur[:-1]} 秒）")
                _dur = _auto_len
        _fixed_len = _dur if (_dur in _LEN_STD and not _cfg_mm.is_minimax(backend)) else ""  # t493u: 手选 6 / 10 / 15 秒
        _story_len_done = False
        if _dur == "auto" and _cfg_mm.is_minimax(backend) and _kind in ("story_chain", "story_fit"):
            from utility import sd_image_processor as _sdp_k

            _cap = _sdp_k.TELA_MAX_SECONDS if _is_tela else _sdp_k.MINIMAX_MAX_SECONDS
            if _auto10:
                _cap = min(_cap, AUTO10_MAX_SECONDS)
            if _kind == "story_chain":
                _dur = f"{_cap:.10g}s"
                print(f"⏱ 表演故事分节：自动用最长的一节 {_cap:.2f} 秒")
            else:
                _one = min(_clip_audio_seconds, _cap) if _clip_audio_seconds > 0 else _cap
                _dur = f"{_one:.10g}s"
                print(f"⏱ 表演故事一次：生成 {_one:.2f} 秒，导入时缩放到音频")
            _speech_speed = 1.0
            _story_len_done = True
        if _dur == "auto" and not _story_len_done:
            _opts = _LEN_STD
            _sp = " ".join(str(s.get("speak_action") or "") for s in scenes)
            _will_audio = (_cfg_mm.is_minimax(backend) and (_kind == "talk" or _kind in config_prompt.VIDEO_BG_KINDS)
                           and _clip_audio_seconds > 0 and not performance)
            if _cfg_mm.is_minimax(backend):
                _norm = None
                if not _will_audio:
                    try:
                        _ap = (get_image("clip_audio") or "") if (get_image is not None and len(scenes) == 1 and not performance) else ""
                        if _ap:
                            from utility import sd_image_processor as _sdp0

                            _a = float(_sdp0.h3_audio_seconds(_ap) or 0)
                            if _a > 0:
                                _norm = (_a, "场景音频")
                    except Exception as exc:  # noqa: BLE001
                        print(f"⚠️ 场景音频长度没读出来：{exc}")
                    if _norm is None:
                        _tl0 = config_prompt.h3_speaker_timeline(scenes[0]) if len(scenes) == 1 else []
                        _norm = _tl0[-1][1] if _tl0 else None
                    _dur, _speech_speed, _speech_normal, _why = config_prompt.auto_minimax_dynamic_choice(
                        _sp, _norm, tela=_is_tela,  # 2026-12-08d: 对话文字估算 → tela 加 1 秒（前后各 0.5）
                        max_seconds=AUTO10_MAX_SECONDS if _auto10 else None)
                else:
                    _dur, _s0, _n0, _why = config_prompt.auto_minimax_dynamic_choice(
                        _sp, None, max_seconds=AUTO10_MAX_SECONDS if _auto10 else None)
                    _speech_speed = 1.0
                    _why = _why.split("→")[0] + "→ 跟场景音频（不说快）"
            elif not _will_audio:
                _norm = None
                if _norm is None:
                    _tl0 = config_prompt.h3_speaker_timeline(scenes[0]) if len(scenes) == 1 else []
                    _norm = _tl0[-1][1] if _tl0 else None
                _dur, _speech_speed, _speech_normal, _why = config_prompt.auto_length_speed_choice(_sp, _opts, _norm)
            if story_on:  # t416u: 没人说话，不说快
                _speech_speed = 1.0
            _cap = str(scenes[0].get("caption") or scenes[0].get("title") or "").strip()
            if _kind == "speak" and _cfg_mm.is_minimax(backend):
                print(f"⏱ 说话动作只生成一节，不拆开：{_cap[:20] or '这一场'} {_why}")
            else:
                print(f"⏱ 自动长度：{_cap[:20] or '这一场'} {_why}")
        if _cfg_mm.is_minimax(backend) and _mm_cap_seconds > 0:
            _segment_cap = _mm_cap_seconds
        elif _cfg_mm.is_minimax(backend) and (_kind == "talk" or _kind in config_prompt.VIDEO_BG_KINDS or _kind == "story_chain"):
            from utility import sd_image_processor as _sdp_c

            _backend_max = _sdp_c.TELA_MAX_SECONDS if _is_tela else _sdp_c.MINIMAX_MAX_SECONDS
            if _auto10:
                _backend_max = min(_backend_max, AUTO10_MAX_SECONDS)
            _segment_cap = min(_segment_cap, _backend_max) if _segment_cap > 0 else _backend_max
        if not _use_asus_model and _kind == "story_chain" and _clip_audio_seconds > _segment_cap + 0.05:
            _chain_seconds = _clip_audio_seconds
            if _segment_cap > 0:
                _dur = f"{_segment_cap:.10g}s"
        elif _kind == "story_chain" and 0 < _clip_audio_seconds <= _segment_cap + 0.05:
            _dur = f"{_clip_audio_seconds:.10g}s"
        if not _use_asus_model and _kind == "story_fit" and _clip_audio_seconds > 0:
            _fit_audio = True
        if story_on and isinstance(live_scene, dict) and _use_asus_model:
            # t509u: LTX / LongCat 用一张起始图 + 整段音频一次生成，不走 MiniMax 的按图分段 / 拆场 / 图数检查
            print(f"{'LTX-2.5' if _use_ltx25 else f'InfiniteTalk {_it_steps}步' if _use_infinitetalk else 'LongCat'}：{_kind} 不按图分段、不拆场，用起始图和整段音频生成")
        elif story_on and isinstance(live_scene, dict):
            if isinstance(episode, dict) and callable(episode.get("sync")):
                try:
                    episode["sync"]()
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ 场景内容没写回：{exc}")

            def _story_piece(sc) -> bool:
                try:
                    part = int(sc.get("story_part") or 0)
                    total = int(sc.get("story_parts") or 0)
                except (TypeError, ValueError):
                    return False
                return total >= 2 and 1 <= part <= total and bool(str(sc.get("story") or "").strip())

            def _mirror_story() -> None:
                if not scenes or scenes[0] is live_scene:
                    return
                for key in ("story", "story_part", "story_parts"):
                    if key in live_scene:
                        scenes[0][key] = live_scene[key]

            def _strata(system, user) -> str:
                try:
                    from utility.llm_api import LLMApi

                    api = LLMApi()
                    api.manual_fallback = False
                    return str(api.generate_text(system, user) or "").strip()
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ 故事没提炼出来：{exc}")
                    return ""

            def _write_one(text: str) -> None:
                live_scene["story"] = text
                live_scene["story_part"] = 1
                live_scene["story_parts"] = 1
                _mirror_story()
                if callable(on_scene_record):
                    try:
                        on_scene_record()
                    except Exception as exc:  # noqa: BLE001
                        print(f"⚠️ story 没保存：{exc}")

            def _three_sections() -> list:
                """故事栏里按原意重述的一到三节。带说话标记的原文分组不算。没有合格的，就从讲话重述。"""
                from utility.scene_beats import (
                    DEVELOP_PERFORM, format_marked_story, parse_marked_story, sections_from_speech,
                )

                marked = parse_marked_story(str(live_scene.get("story") or ""))
                if len(marked) in (1, 2, 3):
                    print(f"表演故事：故事栏里已有按原意重述的 {len(marked)} 节，按这 {len(marked)} 节演")
                    return marked
                _src = str(live_scene.get("speak_action") or "").strip()
                if not _src:
                    print("表演故事：故事栏不是按原意重述的一到三节，也没有讲话可以重述")
                    return []
                _parts = sections_from_speech(_src, DEVELOP_PERFORM, _strata)
                if len(_parts) not in (1, 2, 3):
                    print("表演故事：没有按原意重述成一到三节，也切不成三节")
                    return []
                _write_one(format_marked_story(_parts))
                print(f"表演故事：已按原意把讲话重述成 {len(_parts)} 节")
                return list(_parts)

            if _story_piece(live_scene):
                _part_no = int(live_scene.get("story_part") or 0)
                _part_n = int(live_scene.get("story_parts") or 0)
                print(f"这一场已是 story 的第 {_part_no}/{_part_n} 节，不再拆")
                _mirror_story()
                if _kind == "story_chain":
                    _chain_seconds = 0.0
                    if _segment_cap > 0 and _clip_audio_seconds > _segment_cap + 0.05:
                        _dur = f"{_segment_cap:.10g}s"
            elif _kind == "story_link":
                from utility.scene_beats import format_marked_story
                from utility.story_link import hop_stories, story_frames_error

                _parts = _three_sections()
                _bad_frames = story_frames_error(live_scene)
                if _bad_frames:
                    print(f"表演故事 · 连接：{_bad_frames}")
                    if quiet:
                        raise RuntimeError(_bad_frames)
                    messagebox.showwarning("生场视频", _bad_frames, parent=dlg)
                    return
                _link_stories = hop_stories(_parts, _link_chain)
                _link_full_story = " ".join(format_marked_story(_parts).split())
                _write_one(format_marked_story(_parts))
                print(
                    f"表演故事 · 连接：{len(_parts)} 节对上 "
                    f"{_link_plan['hops'] if _link_plan else 0} 段，不拆场景"
                )
                for _i, _bit in enumerate(_link_stories, 1):
                    print(f"表演故事 · 连接：第 {_i} 段：{_bit}")
            else:
                _bounds = []
                _n = 1
                _hop_paths = []
                _chain_gen = 0.0
                if _kind == "story_chain":
                    from utility.story_link import existing_link_images, plan_link, story_frames_error

                    _bad_frames = story_frames_error(live_scene)
                    if _bad_frames:
                        print(f"表演故事 · 分节：{_bad_frames}")
                        if quiet:
                            raise RuntimeError(_bad_frames)
                        messagebox.showwarning("生场视频", _bad_frames, parent=dlg)
                        return
                    _imgs = existing_link_images(live_scene)
                    if len(_imgs) >= 2:
                        _hop_paths = [item["path"] for item in _imgs]
                        _n = len(_imgs) - 1
                        _cap_chain = _segment_cap if _segment_cap > 0 else 15.08
                        _plink = plan_link(_clip_audio_seconds, len(_imgs), _cap_chain)
                        _chain_gen = float(_plink["gen_seconds"])
                        if _clip_audio_seconds > 0.05:
                            _share = float(_plink["share_seconds"])
                            _cursor = 0.0
                            for _i in range(_n):
                                _end_at = _clip_audio_seconds if _i == _n - 1 else _cursor + _share
                                _bounds.append((_cursor, _end_at))
                                _cursor = _end_at
                        _names = "、".join(item["label"] for item in _imgs)
                        print(
                            f"表演故事分节：{_names}，共 {len(_imgs)} 张图，拆成 {_n} 场。"
                            "每一场的故事是这一段，首帧和尾帧是这一段的两张图。"
                        )
                    else:
                        print("表演故事分节：首帧和尾帧不齐。")
                _parts = _three_sections()
                if _kind == "story_chain":
                    from utility.story_link import story_frames_error

                    _bad_frames = story_frames_error(live_scene)
                    if _bad_frames:
                        print(f"表演故事 · 分节：{_bad_frames}")
                        if quiet:
                            raise RuntimeError(_bad_frames)
                        messagebox.showwarning("生场视频", _bad_frames, parent=dlg)
                        return
                if _kind == "story_chain" and _n > 1 and len(_parts) in (1, 2, 3):
                    from utility.story_link import hop_stories

                    _hop_text = hop_stories(_parts, _imgs)
                    if len(_hop_text) == _n and all(_hop_text):
                        for _i, _bit in enumerate(_hop_text, 1):
                            print(f"表演故事分节：第 {_i}/{_n} 场的故事：{_bit}")
                        _fn = episode.get("split_story") if isinstance(episode, dict) else None
                        _made = _fn(live_scene, _hop_text, _bounds, hop_images=_hop_paths or None) if callable(_fn) else []
                        if _made and len(_made) > 1:
                            _chain_seconds = 0.0
                            if _chain_gen > 0:
                                _dur = f"{_chain_gen:.10g}s"
                            _mirror_story()
                        elif _made:
                            print("表演故事：没拆成多场，三节仍写在这一场上")
                            _mirror_story()
                        else:
                            print("表演故事：没拆成多场，三节仍写在这一场上")
                    else:
                        _bad_frames = "故事的节数和这些图对不上，不生成。"
                        print(f"表演故事：{_bad_frames}")
                        if quiet:
                            raise RuntimeError(_bad_frames)
                        messagebox.showwarning("生场视频", _bad_frames, parent=dlg)
                        return
                elif _parts and _kind == "story_chain":
                    print(f"表演故事：{len(_parts)} 节对上这一场，不拆场")
                elif _parts:
                    print(f"表演故事：{len(_parts)} 节写在这一场上，不拆场")
                elif _kind == "story_chain":
                    print("表演故事：故事和画面没有对上，这一场不生成")
                else:
                    print("表演故事：没提炼出来，用原来的讲话当要演的内容")
            scenes = config_prompt.story_prompt_scenes(scenes)
            print("表演故事：提示词只写这一场的 story。场景描述、讲话动作、人物描述都不写。")
        # t493u: Grok / Gemini 手选固定长度而讲话更长：提示词说快，记下讲话秒数，导入时把视频放慢拉到讲话长度
        _stretch_target, _pace_speed = 0.0, _speech_speed
        if _fit_audio:
            _stretch_target = _clip_audio_seconds
            _pace_speed = 1.0
        elif _fixed_len and use_sp and not story_on and not performance:
            _tl1 = config_prompt.h3_speaker_timeline(scenes[0]) if len(scenes) == 1 else []
            _stretch_target, _pace_speed, _why1 = config_prompt.fixed_length_speech_plan(
                " ".join(str(s.get("speak_action") or "") for s in scenes), _fixed_len, _tl1[-1][1] if _tl1 else None)
            if _why1:
                print(f"⏱ 固定长度：{_why1}")
        elif _kind == "speak" and _speech_speed < 0.999 and _speech_normal > 0:
            _stretch_target = _speech_normal
            _pace_speed = _speech_speed
        # 每一场都走上面的自动长度：最短约 5.17 秒（124 帧），最长约 11.54 秒（277 帧，t498u）。
        # 不再把单独动作压成 4.5 秒短片。
        style = (_look.get("visual_style") or get_style() or "").strip()  # t235u
        if not style:
            style = (project_manager.LAST_VISUAL_STYLE or "").strip() or config.VISUAL_STYLE_OPTIONS[0]
        _host = (_look.get("narrator") or host_narrator or "").strip()
        _reg = (_look.get("region") or "").strip()
        _era = (_look.get("era") or "").strip()
        _use_actor = False if story_on else _cast_on
        _prompt_visual = False if story_on else bool(selected(visual_var))
        _bg_on = bool(selected(bg_include_var)) and _use_actor  # t424u: 地域 / 时代 / 舞台 / 讲员只在勾了人物时写
        if story_on:
            _host = ""
        elif not _use_actor:
            if selected(bg_include_var) and (_reg or _era or _host):
                print("ℹ️ 没勾人物：地域 · 时代 · 舞台 · 讲员不写进提示词，也不加图里没有的人")
            _host = ""
        # 尾帧不手选。预览里有本场 Clip Last 就用它。
        _last_token = "current:clip_image_last" if _frame_path("current:clip_image_last") else "none"
        _last_path = _frame_path(_last_token)
        if not _last_path and _frame_path("current:clip_image"):
            _last_token = "current:clip_image"
            _last_path = _frame_path(_last_token)
            print("生场视频：没有尾帧，尾帧用首帧，首帧和尾帧相同。")
        frames = "two" if _last_path else ("one" if performance else "one")
        if (_kind == "story_link" or _picture_hops) and len(_link_chain) >= 2:
            frames = "two"  # 每一段都是从这一张走到下一张
        elif _kind == "story_chain" and _frame_path("current:clip_image"):
            frames = "two"  # 分节后每一场自己的首帧和尾帧；没有尾帧就用首帧
        target_style = ", ".join(filter(None, (style, config_prompt.scene_style_short(_look.get("scene_style")))))
        _ev = config_prompt.normalize_video_evolve(selected(evolve_var))
        try:
            _style_secs = float(str(_dur).rstrip("sS"))
        except (TypeError, ValueError):
            _style_secs = 0.0
        if frames == "two" or _ev == "keep":
            timing = ""
        elif _ev == "to_style_return":
            timing = config_prompt.video_style_roundtrip_rule(target_style, selected(camera_var), _style_secs)
        elif _ev == "to_style":
            timing = config_prompt.video_style_evolution_rule(target_style)
        else:
            timing = ""
        field_kw = dict(
            use_visual=_prompt_visual,
            use_speaking=use_sp,
            speaking_as_story=story_on,  # t416u
            use_actor=False if story_on else (_cast_on and (not performance or performance_host)),
            actor_override=dict(config_prompt.SLIDE_FLOW_ACTOR_OVERRIDES).get(
                selected(override_var) if not performance else "", ""
            ),
            # t263: 场景里的讲员有没有肖像（有 → 出镜；没有 → 画外音）。按场景 actor 里的真实讲员查，
            # 不看有没有勾「人物」，也没有「不知道」：规则里永远是 a / b / c 中的一种。
            host_portrait=config_prompt.video_host_portrait(scenes, get_actor_portraits, style),
        )
        try:
            if fyi_only:
                prompt = config_prompt.build_video_fyi_only_prompt(
                    frames=frames,
                    evolve=selected(evolve_var),
                    visual_style=style,
                    camera=selected(camera_var),
                    cut=selected(cut_var),
                    text=selected(text_var),
                    duration=_dur,
                    fyi="",  # 对话框 FYI 在 Strata 之后再加，不放进要打磨的正文
                )
            else:
                prompt = config_prompt.build_video_flow_prompt(
                    frames=frames,
                    background=selected(bg_var),
                    evolve=selected(evolve_var),
                    visual_style=style,
                    scene_content=scenes,
                    language=language or "",
                    host_narrator=_host,
                    camera=selected(camera_var),
                    cut=selected(cut_var),
                    motion=selected(motion_var),
                    narrative=config_prompt.story_style_narrative(scene_mode),
                    story_style=scene_mode,
                    text=selected(text_var),
                    seconds=_style_secs,
                    develop=normalize_develop(selected(develop_var)),
                    **field_kw,
                )
        except ValueError as exc:
            messagebox.showerror("视频提示", str(exc), parent=dlg)
            return
        if fyi_only:
            pass  # t422u: 只按 FYI：只让图本身动起来，背景条件（地域 / 时代 / 讲员）不写
        else:
            prompt = config_prompt.prepend_background_condition(
                prompt, _reg, _era, _host, include=_bg_on, stage=bg_stage,
            )
            if not _cfg_mm.is_minimax(backend) and config_prompt.speech_pace_line(_pace_speed):
                prompt = prompt + "\n\n" + config_prompt.speech_pace_line(_pace_speed)  # t165u / t493u: Grok / Gemini 说快
        # 出图比例：16:9 / 9:16（项目画面大小），提示词里没有才加在最前面。
        from gui.picture_prompt_dialog import _project_video_size

        _size = _project_video_size()
        if "OUTPUT FORMAT" not in prompt:
            _aspect = config_prompt.output_aspect_line(_size).replace("output image", "output video").replace("输出的图片", "输出的视频")
            if _aspect:
                prompt = _aspect + "\n\n" + prompt
        images = []
        missing = []
        if get_image is not None:
            _first_token = "current:clip_image"
            start = _frame_path(_first_token)
            end = _last_path
            if (_kind == "story_link" or _picture_hops) and len(_link_chain) >= 2:
                start = _link_chain[0]["path"]
                end = _link_chain[1]["path"]
            elif _kind == "story_chain":
                _hop_a = _frame_path("current:clip_image")
                _hop_b = _frame_path("current:clip_image_last") or _hop_a
                if _hop_a and _hop_b:
                    start, end = _hop_a, _hop_b
                    frames = "two"

            def _remember(new, path):
                if new and new != path and callable(on_scene_record):
                    try:
                        on_scene_record()
                    except Exception as exc:  # noqa: BLE001
                        print(f"⚠️ 分辨率修复写回后没有存盘：{exc}")
                return new or path

            def _hd_frame(token, path):
                """深视频用到的这一格还没增强过，就先修，写回，再发给 workflow。"""
                if not path or not token or ":" not in str(token) or not callable(get_frame_scene):
                    return path
                which, slot = str(token).split(":", 1)
                try:
                    scene = get_frame_scene(which)
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ 没找到这一格的场（{exc}），先用现在的图")
                    return path
                if not isinstance(scene, dict):
                    return path
                from utility import image_hd

                return _remember(image_hd.ensure_slot_hd(scene, slot), path)

            def _hd_used_file(path):
                """分节接过来的末帧不在选项格子上：对上哪一格就修哪一格，对不上就只修这一次用的文件。"""
                import os as _os_hd

                from utility import image_hd

                want = image_hd._abs(path)
                for sc in scenes:
                    for slot in image_hd.HD_SLOTS:
                        if image_hd._abs(sc.get(slot)) != want:
                            continue
                        return _remember(image_hd.ensure_slot_hd(sc, slot), path)
                out, enhanced, note = image_hd.prepare_video_frame(path)
                if not enhanced and note:
                    print(f"⚠️ 这一张还没做分辨率修复（{note}），先用现在的图")
                return out if enhanced and out and _os_hd.path.isfile(str(out)) else path

            _repair = _cfg_mm.is_minimax(backend)
            if _repair and not _seg_start.get("path"):
                start = _hd_frame(_first_token or "current:clip_image", start)
            if _repair and end:
                end = _hd_frame(_last_token, end)
                _last_path = end
            if _seg_start.get("path"):  # 分节：上一节的原末帧。深视频用到它、又还没增强过，这时才修。
                import os as _os_seg

                if _os_seg.path.isfile(_seg_start["path"]):
                    start = _hd_used_file(_seg_start["path"]) if _repair else _seg_start["path"]
            if start:
                images.append(start)
                if frames == "two" and end:
                    images.append(end)
            else:
                missing.append("首帧")
        if performance and not images:
            if quiet:
                print("视频提示：故事表演需要一张场景起始图。")
            else:
                messagebox.showwarning("视频提示", "故事表演需要一张场景起始图。", parent=dlg)
            return
        actor_actions = list(dict.fromkeys(
            action for scene in scenes if isinstance(scene, dict)
            for action in config_prompt.actor_scene_actions(config_prompt._scene_speakers(scene))
        )) if _use_actor else []
        # t426u: MiniMax 无讲话档（M0 忠实动画 / M1 无讲话场景）用自己的提示词模板（prompt_profiles），别的组合照旧
        _pp_profile = ""
        _pp_ctx = None
        try:
            from prompt_profiles import select_h3_profile as _pp_select

            _scene_audio0 = bool(get_image("clip_audio")) if get_image is not None else False
            _amode0 = (
                "talk" if _kind == "talk" else "music" if _kind in config_prompt.VIDEO_BG_KINDS else "none"
            ) if (_cfg_mm.is_minimax(backend) and _scene_audio0 and not story_on and (_kind == "talk" or _kind in config_prompt.VIDEO_BG_KINDS)) else "none"
            _pp_profile = _pp_select(is_minimax=_cfg_mm.is_minimax(backend) and not timing and not actor_actions and not performance,
                                     fyi_only=fyi_only, story_on=story_on,
                                     use_speaking=use_sp, audio_mode=_amode0, frames=frames,
                                     transition=False)
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 提示词档位没选出来（{exc}），用原来的提示词")
            _pp_profile = ""
        # t123u: Grok 单画面：场景图后面按说话人顺序附上有形象图的人，提示词里说明每张图是谁。
        portrait_refs = []
        # t216u: MiniMax 选了「参考图工作流」时也附肖像（最多 8 张；场景图 + 8 = R2V 的 9 张上限）
        # t395u: MiniMax 只剩两个参考图工作流（8 步快速 / Pika 6 步），都附肖像（t392u：只给场景图里没有的人）
        _mm_r2v = _cfg_mm.is_minimax(backend) and not _use_asus_model
        _head = 2 if frames == "two" else 1  # 有尾帧时人物从第 3 张起，没有时从第 2 张起
        _link_portraits = _kind in ("story_link", "story_chain") or _picture_hops  # 每一段都带人物肖像，只用来认人
        if (backend == "grok" or _mm_r2v or (performance and backend == "gemini")) and images and callable(get_actor_portraits) \
                and (_use_actor or _link_portraits) and (not _pp_profile or _link_portraits):  # t424u: 没勾人物不附肖像；t426u: 无讲话档不附肖像
            try:
                _cap = (7 if frames == "two" else 8) if _mm_r2v else 4  # 首帧（和尾帧）占掉参考图名额
                portrait_refs = list(get_actor_portraits(scenes[0]) or [])[:_cap]
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ 人物形象图没取到：{exc}")
                portrait_refs = []
        if portrait_refs and _mm_r2v:
            images = images[:_head] + [p for _n, _name, p in portrait_refs]  # 提示词段落在 build_h3_prompt 之后加
        elif portrait_refs:
            images = images[:_head] + [p for _n, _name, p in portrait_refs]
            block = config_prompt.portrait_reference_block(portrait_refs, has_last=(frames == "two"))
            if "OUTPUT FORMAT" in prompt:
                head, sep, rest = prompt.partition("\n\n")
                prompt = head + "\n\n" + block + ("\n\n" + rest if sep else "")
            else:
                prompt = block + "\n\n" + prompt
        _h3_build = None  # t150u: MiniMax：带人物描述重做提示词
        _pres = None  # t392u: {"pics", "refs"}：后台看过场景图后只留不在图里的人的肖像
        _presence_people = []  # t392u: [(序号, 名字, 外貌/位置, 肖像)] 给 Strata 判断谁在场景图里
        _h3_people = None
        _h3_visual = ""
        _timeline = []
        # t163u: 三个后端同一份提示词。要点放最前（OUTPUT FORMAT 之后），结尾再强调一次画面干净和光线。
        _scene_audio = bool(get_image("clip_audio")) if get_image is not None else False  # t172u: 每一场自己判断
        _bg_kind = _kind in config_prompt.VIDEO_BG_KINDS
        _amode = (
            "talk" if _kind == "talk" else "music" if _bg_kind else "none"
        ) if ((_kind == "talk" or _bg_kind) and _cfg_mm.is_minimax(backend) and _scene_audio) else "none"
        if (_kind == "talk" or _bg_kind) and _amode == "none":
            print("ℹ️ 配说话唱歌 / 配背景只有 MiniMax、而且这一场有音频时才配合这段音频")
        if performance:  # 故事表演不送场景音频
            _amode = "none"
        _tr = None
        _start = images[0] if images else ""
        _guard_scenes = config_prompt.speaking_story_scenes(scenes) if story_on else scenes  # t416u
        if fyi_only:
            _guard_scenes = []  # t422u: 只按图：不看场景里的讲话 / 画面描述
        guard = config_prompt.video_guard_block(_guard_scenes, _tr, _start, audio_mode=_amode, spoken=not fyi_only)
        if prompt.startswith("OUTPUT FORMAT"):
            head, sep, rest = prompt.partition("\n\n")
            prompt = head + "\n\n" + guard + ("\n\n" + rest if sep else "")
        else:
            prompt = guard + "\n\n" + prompt
        if _kind == "talk":
            from utility.scene_beats import video_develop_line, video_no_story_line

            prompt = prompt.replace(video_develop_line("speak"), config_prompt.VIDEO_TALK_DEVELOP_LINE)
            prompt = prompt.replace(video_no_story_line("speak"), config_prompt.VIDEO_TALK_NO_STORY_LINE)
            prompt = config_prompt.talk_allow_body_move(prompt)
            if config_prompt.VIDEO_TALK_BODY_LINE not in prompt:
                prompt = prompt + "\n\n" + config_prompt.VIDEO_TALK_BODY_LINE
        if _amode == "sing":
            prompt = prompt.replace(
                "Sound: natural sound of the place only. No music of any kind (music is added to the whole film later).",
                "Sound: the given song.")
        elif _amode == "music":
            prompt = prompt.replace(
                "Sound: natural sound of the place only. No music of any kind (music is added to the whole film later).",
                "Sound: the given music. Mouths stay closed. No lip sync.")
        _closing = config_prompt.video_closing_block(_guard_scenes, _tr, _start)
        if _closing:  # t321u: 结尾只有光线；禁字幕 / 画面干净不重复
            prompt = prompt + "\n\n" + _closing
        if _cfg_mm.is_minimax(backend):
            # t165u: 提交给 MiniMax 时把同样的场景内容换成 H3 官方格式（窗口里显示的就是实际发送的）
            _secs = 10.0
            try:
                from utility import sd_image_processor as _sdp

                _mf = _sdp.TELA_MAX_FRAMES if _cfg_mm.is_tela(backend) else None
                _secs = float(_sdp.minimax_submit_seconds(_dur))
                if _mf:  # tela: 数字写法的长度最多 362 帧（旧的 6s / 9s / 12s 档仍夹 277）
                    _secs = float(_sdp.minimax_submit_seconds(_dur, max_frames=_mf))
                if _picture_hops or _no_audio_split:
                    _secs = float((_link_plan or {}).get("gen_seconds") or str(_dur).rstrip("sS") or _secs)
                elif _amode in ("talk", "sing", "music"):  # 真实音频长度：不加前后 0.5 秒
                    _secs = _sdp.minimax_audio_video_seconds(_sdp.h3_audio_seconds(get_image("clip_audio") or ""),
                                                             max_frames=_mf)
                    if _segment_cap > 0 and _clip_audio_seconds > _segment_cap + 0.05:
                        _secs = _segment_cap  # 每一节用选定的长度，整段音频再切开
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ MiniMax 时长没算出来：{exc}")
            # t150u: <Picture k> = 第 n 个说话人的肖像（参考图工作流才有）；notes = Strata 看图写的人物括号描述
            _pic0 = 3 if frames == "two" else 2
            _pics = {n: k for k, (n, _nm, _p) in enumerate(portrait_refs, _pic0)} if (portrait_refs and _mm_r2v) else None
            _h3_args = dict(
                frames=frames, transition=_tr, style=style, style_evolution=timing,
                region=bg_region if _bg_on else "", era=bg_era if _bg_on else "",
                language=language or "", camera=selected(camera_var), cut=selected(cut_var),
                audio_mode=_amode, start_image=_start,
                seconds=_secs, use_visual=_prompt_visual, use_speaking=use_sp,
                speaking_as_story=story_on,  # t416u
                fyi="",  # 对话框 FYI 在 Strata 之后再加，不放进要打磨的正文
                stage=bg_stage if _bg_on else None,
                use_actor=_use_actor, faithful=fyi_only,  # t422u / t424u
                speech_speed=_speech_speed if _amode == "none" else 1.0,
                performance=performance,
                text=selected(text_var),  # t321u: 保留 / 关键字作背景 → H3 里写「Image keywords:」那句
                develop=normalize_develop(selected(develop_var)),
            )
            _h3_refs = list(portrait_refs) if (portrait_refs and _mm_r2v) else []

            _pres = {"pics": _pics, "refs": _h3_refs}

            def _h3_build(notes=None, _scenes=scenes, _args=_h3_args, _pres=_pres):
                p = config_prompt.build_h3_prompt(_scenes, speaker_notes=notes, portrait_pictures=_pres["pics"], **_args)
                if _pres["refs"] or _args.get("frames") == "two":
                    p = config_prompt.h3_portrait_reference_block(
                        _pres["refs"], has_last=(_args.get("frames") == "two"),
                        spoken=not (
                            config_prompt.VIDEO_NO_VOICE_RULE in p
                            or config_prompt.SPEAKING_STORY_SILENT_RULE in p
                        ),  # 没人说话 / 表演故事：不写「每句台词由谁说」
                    ) + "\n\n" + p
                return p

            if _h3_refs:  # t392u: 准备「谁在场景图里」的说话人名单（判断在后台线程里做）
                try:
                    _pmap = {n: p for n, _nm, p in portrait_refs}
                    for _k, _row in enumerate(config_prompt.h3_speaker_map(scenes[0])[0] if scenes else [], 1):
                        _nm, _ident, _tone = config_prompt._speaker_identity(_row)
                        _presence_people.append((_k, _nm, ", ".join(
                            x for x in (_ident, config_prompt.actor_scene_note(_row)) if x), _pmap.get(_k, "")))
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ 人物在场名单没准备好（{exc}），只用有肖像的人")
                    _presence_people = [(n, nm, "", p) for n, nm, p in portrait_refs]

            prompt = _h3_build(None)
            if _amode == "talk":  # t150u: 每句台词的起止秒（分段时每段只留这段里的台词和说话人）
                _timeline = config_prompt.h3_speaker_timeline(scenes[0]) if scenes else []
            if selected(polish_var) and scenes and not fyi_only and not story_on:  # t422u: 只按图、表演故事都不让 Strata 写人物
                # t150u: Strata 精简前先看场景图 + 每个有肖像的人（原工作流也找肖像，只给 Strata 看，不送 ComfyUI）
                try:
                    _rows = config_prompt.h3_speaker_map(scenes[0])[0]
                    _all = {}
                    if callable(get_actor_portraits):
                        _all = {n: p for n, _nm, p in (get_actor_portraits(scenes[0]) or [])}
                    _h3_people = []
                    for _k, _row in enumerate(_rows, 1):
                        _nm, _ident, _tone = config_prompt._speaker_identity(_row)
                        # t222u: 5th item = actor parenthesis (clothing/seat); Strata must follow it
                        _h3_people.append((_k, _nm, ", ".join(x for x in (_ident, _tone) if x),
                                           _all.get(_k, ""), config_prompt.actor_scene_note(_row)))
                    _h3_visual = " ".join(str(s.get("visual") or "") for s in scenes if isinstance(s, dict)).strip() \
                        if _prompt_visual else ""
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ Strata 人物描述准备失败：{exc}")
                    _h3_people = None
        if _pp_profile:  # t426u: 档位提示词（没有讲话 / 字幕 / 旁白的字眼，声音只有环境声）
            try:
                from prompt_profiles import PROFILE_LABELS as _pp_labels
                from prompt_profiles.context import make_h3_context
                from prompt_profiles.h3 import build_h3_prompt as _pp_build

                _pp_ctx = make_h3_context(
                    _pp_profile, scenes, style=style, camera=selected(camera_var), cut=selected(cut_var),
                    text=selected(text_var), start_image=_start,
                    use_visual=_prompt_visual, story_on=story_on,
                    fyi="", use_actor=_use_actor,  # 对话框 FYI 在 Strata 之后再加
                    region=bg_region if _bg_on else "", era=bg_era if _bg_on else "",
                    stage=bg_stage if _bg_on else None,
                    develop=normalize_develop(selected(develop_var)))
                prompt = _pp_build(_pp_ctx)
                _h3_build = None
                _h3_people = None
                _pres = None
                print(f"视频提示：用档位「{_pp_labels.get(_pp_profile, _pp_profile)}」")
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ 档位提示词没做成（{exc}），用原来的提示词")
                _pp_ctx = None
        if missing and quiet:
            print("视频提示：这一场没有" + "、".join(missing) + "，只发已有的图。")
        elif missing:
            messagebox.showinfo(
                "视频提示",
                "这一场没有" + "、".join(missing) + "。提示窗口里只放已有的图。",
                parent=dlg,
            )
        remember()
        extra = {
            "duration": _dur,
            "resolution": "720p",
            "video_backend": backend,
            "minimax_server": (
                _cfg_mm.LTX25_SERVER_KEY if _use_ltx25
                else (_cfg_mm.INFINITETALK_4_SERVER_KEY if _it_steps == 4 else _cfg_mm.INFINITETALK_SERVER_KEY) if _use_infinitetalk
                else _cfg_mm.LONGCAT_SERVER_KEY if _use_longcat
                else _hold_server["key"]
            ),  # 空 = 这一场还没钉住机器
            "chrome_account": account or "",  # t133u: LLM 窗口的 CLI自动 / 重试 都用这个账户
            "portrait_refs": len(portrait_refs),
            "h3_workflow": "r2v_fast8" if _cfg_mm.is_minimax(backend) else "i2v",  # t509u: MiniMax 固定 FastH3
            "video_model": _selected_model if _cfg_mm.is_minimax(backend) else "",  # t509u: minimax / ltx / longcat
            "orientation": "portrait" if _size == "1080x1920" else "landscape",
            "video_size": _size,  # t491u: Grok Imagine 的宽高比按它选
            "frames": frames,  # t155u: MiniMax 用：two 时第二张图是结束图
            "cut": selected(cut_var),  # 分段提示词跟对话框的转场选择走
        }
        extra["video_kind"] = str(_kind)
        if _use_ltx25:
            extra["use_ltx25"] = True
        if _use_longcat:
            extra["use_longcat"] = True
        if _use_infinitetalk:
            extra["use_infinitetalk"] = True
            extra["infinitetalk_steps"] = _it_steps
        if _use_asus_model and _kind != "talk" and _mm_cap_seconds > 0:
            extra["video_cap_seconds"] = _mm_cap_seconds
        if _cfg_mm.is_minimax(backend):
            try:
                from utility import sd_image_processor as _sdp_ex

                extra["duration"] = f"{float(_secs):.10g}s"
                extra["h3_frames"] = int(_sdp_ex.minimax_h3_frames(_secs))
                _dur = extra["duration"]
                if _segment_cap > 0:
                    extra["segment_max_seconds"] = _segment_cap
                if _chain_seconds > 0:
                    extra["chain_seconds"] = _chain_seconds
                    extra["chain_audio"] = (get_image("clip_audio") or "") if get_image is not None else ""
                    extra["last_frame_enhance"] = selected(enhance_var)
                    extra["visual_style"] = style
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ MiniMax 帧数没写入 extra：{exc}")
        if _link_plan and (_kind == "story_link" or _picture_hops):
            extra["story_link_chain"] = [item["path"] for item in _link_chain]
            extra["story_link_labels"] = [item["label"] for item in _link_chain]
            extra["story_link_audio_seconds"] = _link_plan["audio_seconds"]
            extra["story_link_gen_seconds"] = _link_plan["gen_seconds"]
            extra["frames"] = "two"
            if _picture_hops:
                extra["picture_hops"] = True
                extra["hop_speed_up"] = bool(_hop_speed_up)
                extra["no_audio_split"] = True
            if _link_plan and _link_plan.get("talk_continue"):
                extra["talk_continue"] = True
                extra["talk_hop_spans"] = list(_link_plan.get("hop_spans") or [])
                extra["talk_continue_spans"] = list(_link_plan.get("continue_spans") or [])
                extra["talk_total_hops"] = int(_link_plan.get("hops") or 0) + len(extra["talk_continue_spans"])
                extra["last_frame_enhance"] = selected(enhance_var)
                extra["visual_style"] = style
                extra["picture_hops"] = True
                extra["no_audio_split"] = True
            if _link_stories and len(_link_stories) == int(_link_plan["hops"]):
                extra["story_link_stories"] = list(_link_stories)
                extra["story_link_story"] = _link_full_story or " ".join(_link_stories)
        if _no_audio_split:
            extra["no_audio_split"] = True
        # t151u: 记下这一场的语速档，导入视频时自动按它放慢（1.0 = 不变速，也记，盖掉旧的）
        _eff_speed = _speech_speed if _amode == "none" else 1.0  # t165u: Grok / Gemini 说快了也记，导入时放慢
        extra["speech_speed"] = _eff_speed
        try:
            import time as _time

            _rec = {
                "speed": _eff_speed, "length": _dur, "normal_seconds": _speech_normal,
                "backend": backend, "at": round(_time.time(), 1),
                "video_kind": _kind,
                "ltx25": bool(_use_ltx25),
                "longcat": bool(_use_longcat), "infinitetalk": bool(_use_infinitetalk),
                # 说话动作与 LTX-2.5 / LongCat（已混入原音频）留下新视频自己的声音，导入不再二次变速。
                config_prompt.NO_SPEECH_RECORD_KEY: (
                    False if _kind in config_prompt.VIDEO_OWN_SOUND_KINDS
                    else False if _use_asus_model
                    else config_prompt.video_dub_scene_audio(_kind, _clip_audio_seconds > 0)
                    or config_prompt.video_no_speech_mode(False, use_sp, _amode)),
                config_prompt.STRETCH_TARGET_KEY: _stretch_target,  # t493u: 固定长度导入时拉到这么长（0 = 不拉）
                "fit_audio": False if config_prompt.video_dub_scene_audio(_kind, _clip_audio_seconds > 0) else _fit_audio,
            }
            if _use_infinitetalk:
                _rec["infinitetalk_steps"] = _it_steps
            record_scenes[0]["video_speech_speed"] = _rec
            if isinstance(live_scene, dict) and live_scene is not record_scenes[0]:
                live_scene["video_speech_speed"] = dict(_rec)
            if _rec.get(config_prompt.NO_SPEECH_RECORD_KEY):
                print("🎚️ 导入时用这一场原来的音频，替换掉新视频的声音")
            elif _kind in config_prompt.VIDEO_OWN_SOUND_KINDS:
                print("🎚️ 这一类留下新视频自己的声音")
            if callable(on_scene_record):
                on_scene_record()
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 语速档没记下：{exc}")
        if _no_audio_split and not _picture_hops and not _use_asus_model and get_image is not None:
            try:
                _gen_one = float(str(extra.get("duration") or _dur).rstrip("sS") or 0)
            except (TypeError, ValueError):
                _gen_one = 0.0
            _src_audio = get_image("clip_audio") or ""
            if _src_audio and _gen_one > 0 and _clip_audio_seconds > _gen_one + 0.05:
                import os as _os_hop
                from utility.story_link import fit_hop_audio, hop_timeline

                _hop_dir = _os_hop.path.dirname(config.get_temp_file("picture_hop", "wav"))
                _hop_audio, _hop_spd = fit_hop_audio(
                    _src_audio, 0.0, _clip_audio_seconds, _gen_one, _hop_speed_up, _hop_dir, "one")
                if _timeline and _hop_spd > 1.001:
                    _timeline = hop_timeline(_timeline, 0.0, _clip_audio_seconds, _hop_spd)
        if _cfg_mm.is_minimax(backend) and get_image is not None and (_use_asus_model or _amode in ("talk", "sing", "music")):
            # 配说话唱歌把场景音频送去对口型。配背景也送这段音频，提示词写明嘴巴不动。
            extra["scene_audio"] = _hop_audio or get_image("clip_audio") or ""
            extra["audio_mode"] = _amode
            if _timeline:
                extra["speaker_timeline"] = [list(x) for x in _timeline]  # t150u

        prompt = config_prompt.strip_video_no_subtitle_lines(prompt)
        if timing and timing not in prompt:
            base_timing = config_prompt.video_style_evolution_rule(style)
            prompt = prompt.replace(base_timing, timing)
            if timing not in prompt and "Style round trip" not in prompt:
                prompt += "\n\n" + timing

        performance_rule = config_prompt.story_performance_video_rule(
            performance_host, bool(portrait_refs), use_sp
        ) if performance else ""

        def _with_actor_actions(body: str) -> str:
            if performance_rule:
                body = performance_rule + "\n\n" + body.replace(performance_rule, "").strip()
            missing_actions = [action for action in (*speaker_bindings, *actor_actions) if action not in body]
            return body + "\n\n" + "\n".join(missing_actions) if missing_actions else body

        prompt = _with_actor_actions(prompt)

        def _deliver(final_prompt: str) -> None:
            if callable(deliver):  # t172u: 全集提交：交回给批量，不关窗口
                deliver(final_prompt, images, extra)
                return
            if extra.get("story_link_chain"):
                _start_link_one(final_prompt, list(images), extra, scenes[0] if scenes else None)
                return
            try:
                dlg.destroy()
            except tk.TclError:
                pass
            if callable(open_manual):
                try:
                    open_manual(final_prompt, images, extra=extra)
                except TypeError:
                    open_manual(final_prompt, images)  # old callers without extra

        def _log_prompt(pre: str, post: str, why: str = "") -> None:
            try:  # t156u: 记下 Strata 前 / 后的提示词（单场）
                if len(scenes) == 1:
                    config_prompt.record_video_prompt_log(record_scenes[0], pre, post, backend, why)
                    if callable(on_scene_record):
                        on_scene_record()
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ 提示词记录没写成：{exc}")

        # t458u: 第一条（绝对优先）按对话框「转场」选择写；MiniMax 没有翻书 / 叠化演进，不写那句例外
        _shot_kw = dict(cut=selected(cut_var),
                        evolve=selected(evolve_var) if (frames != "two" and not _cfg_mm.is_minimax(backend)) else "keep",
                        two_frames=(frames == "two"))  # t283: 首帧 + 尾帧 → 不转场改为首帧→尾帧缓慢演变

        def _seal(text: str) -> str:
            """Strata 打磨完（或没用 Strata）以后再加：第一行固定，第二行是对话框里的 FYI。"""
            return config_prompt.prepend_locked_video_fyi(text, fyi_now)

        prompt = config_prompt.ensure_video_no_subtitle_first_line(prompt, **_shot_kw)
        _episode_state["started"] = True
        _need_presence = bool(not performance and _pres is not None and _pres["refs"])  # t392u: 参考图工作流有肖像 → 先看谁在场景图里
        _polish_on = bool(selected(polish_var))
        _need_sounds = False
        if _h3_build is not None and not performance and use_sp and _cfg_mm.is_minimax(backend):
            try:
                _need_sounds = any(
                    config_prompt.bare_action_gaps(str(s.get("speak_action") or "")) for s in scenes
                )
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ 纯动作缺音效没查到：{exc}")
        if _use_ltx25:
            from utility.ltx25_video import build_locked_ltx25_prompt

            final = build_locked_ltx25_prompt(prompt, video_kind=_kind)
            _log_prompt(prompt, final, f"LTX-2.5 锁定模板（{_kind}，跳过 Strata）")
            _deliver(final)
            return
        if _use_longcat:
            from utility.longcat_video import build_longcat_prompt_text

            final = build_longcat_prompt_text(prompt, video_kind=_kind)
            _log_prompt(prompt, final, f"LongCat 模板（{_kind}，跳过 Strata）")
            _deliver(final)
            return
        if _use_infinitetalk:
            from utility.infinitetalk_video import build_infinitetalk_prompt_text

            final = build_infinitetalk_prompt_text(prompt, video_kind=_kind)
            _log_prompt(prompt, final, f"InfiniteTalk {_it_steps} 步模板（{_kind}，跳过 Strata）")
            _deliver(final)
            return
        if not _polish_on and not _need_presence and not _need_sounds:
            final = _seal(config_prompt.ensure_video_no_subtitle_first_line(prompt, **_shot_kw))
            _log_prompt(prompt, final, "没用 Strata")
            _deliver(final)
            return
        # t166u: 本机 Strata 先把提示词打磨精简（后台线程）；失败 / 超时就用原提示词。重试用窗口里已打磨的提示词，不再打磨。
        import threading

        from utility.prompt_polish import polish_h3_with_people, polish_video_prompt

        hint.config(text=("Strata 精简提示词…（几秒钟，失败会自动用原提示词）" if _polish_on
                          else "Strata 给没有方括号的纯动作补一段音效…" if _need_sounds
                          else "Strata 看场景图里有哪些说话人…"), foreground="#1f5fbf")
        try:
            go.state(["disabled"])
        except tk.TclError:
            pass
        box = {}

        def _presence() -> str:
            """t392u: 场景图里已经有的说话人不发肖像（肖像会被切成镜头）；全都在就一张也不发、提示词里也没有肖像段。
            改 images / extra 本身（_deliver 用的就是它们），返回按新肖像名单重做的提示词。"""
            from utility import speaker_presence as _spres

            try:
                kept = _spres.portraits_for_missing(scenes[0] if scenes else None, _start, list(_pres["refs"]),
                                                    _presence_people)
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ [人物在场] 判断出错（{exc}），这一场不发肖像")
                kept = []
            _pres["refs"] = list(kept)
            _pic0 = 3 if frames == "two" else 2
            _pres["pics"] = {n: k for k, (n, _nm, _p) in enumerate(kept, _pic0)} or None
            images[_pic0 - 1:] = [p for _n, _nm, p in kept]
            extra["portrait_refs"] = len(kept)
            return config_prompt.strip_video_no_subtitle_lines(_h3_build(None))

        _orig_images, _orig_nrefs = list(images), extra.get("portrait_refs")

        def _work() -> None:
            rebuilt = None
            if _need_sounds and _h3_build is not None:
                try:
                    from utility.prompt_polish import fill_scene_action_sounds

                    changed = False
                    for i, sc in enumerate(list(scenes)):
                        filled = fill_scene_action_sounds(sc)
                        if filled is not sc:
                            scenes[i] = filled
                            changed = True
                    if changed:
                        rebuilt = config_prompt.ensure_video_no_subtitle_first_line(_h3_build(None), **_shot_kw)
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ 纯动作补音效没做成（{exc}），仍用原来的动作")
                    rebuilt = None
            try:
                base = _presence() if _need_presence else (rebuilt or prompt)
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ [人物在场] 提示词没重做（{exc}），用原提示词和原来的图")
                images[:] = _orig_images
                extra["portrait_refs"] = _orig_nrefs
                base = rebuilt or prompt
            box["pre"] = base
            if not _polish_on:
                box["v"] = (base, "没用 Strata 精简")
                return
            if _pp_ctx is not None:  # t426u: 档位：Strata 只把中文资料译成英文画面方向，不通过就用没精简的档位提示词
                from prompt_profiles.strata import refine_h3

                box["v"] = refine_h3(_pp_ctx)
                return
            if _h3_build is not None and _h3_people:  # t150u: 先看图写人物描述，再打磨
                def _rb(notes):
                    box["pre"] = config_prompt.strip_video_no_subtitle_lines(_h3_build(notes))  # t156u: 打磨前的那版（带人物描述）
                    return box["pre"]

                box["v"] = polish_h3_with_people(_rb, _h3_people, _start, _h3_visual, backend)
            else:
                box["v"] = polish_video_prompt(base, backend)

        threading.Thread(target=_work, daemon=True).start()

        def _poll() -> None:
            if "v" not in box:
                dlg.after(250, _poll)
                return
            final, why = box["v"]
            try:  # t369u: 发送前最后核对：关键字作背景 / 画风锁定两句（原文有就必须在）
                final = config_prompt.restore_video_locked_rules(box.get("pre") or prompt, final)
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ 关键字 / 画风句核对跳过：{exc}")
            if timing and timing not in final:
                final = box.get("pre") or prompt
                why = "Strata 改动了画风演进时序，使用原提示词"
            final = _seal(config_prompt.ensure_video_no_subtitle_first_line(_with_actor_actions(final), **_shot_kw))
            print(f"视频提示：{why}")
            _log_prompt(box.get("pre") or prompt, final, why)
            _deliver(final)

        dlg.after(250, _poll)

    # FYI / 注意: text persisted in video_prompt; checkbox always ON on open.
    _fyi_box, get_fyi_text, fyi_include_var, get_fyi_history = pack_fyi_note(
        advanced, history=saved_fyi, pady=(0, 8)
    )
    _fyi_box.pack_forget()
    _fyi_box.pack(fill=tk.X, pady=(0, 8), before=actions)
    if isinstance(saved_choice, dict) and "fyi_include" in saved_choice:  # t163u
        fyi_include_var.set(bool(saved_choice["fyi_include"]))

    # 背景：地域 · 时代 · 人物（全场内容），默认勾上；放在 FYI 下面。
    bg_region, bg_era = ("", "")
    if get_place is not None:
        try:
            bg_region, bg_era = get_place()
        except (TypeError, ValueError):
            bg_region, bg_era = ("", "")
    from utility import story_stage as _story_stage

    bg_stage = _story_stage.capture()  # t191u: 故事舞台（get_place 来自哪里就用哪里的）
    from gui.prompt_fyi import pack_background_block

    _bg_box, bg_include_var = pack_background_block(
        advanced, bg_region, bg_era, host_narrator,
        style=(get_style() or "").strip(), actor_var=actor_var,
        initial=bool(saved_choice.get("background", True)) if isinstance(saved_choice, dict) else True,
        pady=(0, 8), compact=True,  # t376u: 窄版，括号说明 / 场景风格折到下一行
    )
    # t235u: 提交前可改的背景 / 风格快照（on_go 读这里，避免只改主窗口却用到开窗时的旧值）
    _look = {
        "visual_style": (get_style() or "").strip(),
        "scene_style": config_prompt.project_scene_style(),
        "story_style": style_var.get(),
        "narrator": (host_narrator or "").strip(),
        "region": (bg_region or "").strip(),
        "era": (bg_era or "").strip(),
        "background": bool(bg_include_var.get()),
    }

    def _confirm_before_submit(*, episode_note: str = "") -> bool:
        """t235u: 弹出可编辑确认；写入 _look / 勾选框 / 叙事风格，并回写主窗口全场内容。"""
        _look["visual_style"] = (get_style() or "").strip() or _look.get("visual_style") or ""
        _look["scene_style"] = config_prompt.project_scene_style()
        _look["story_style"] = style_var.get()
        _look["background"] = bool(bg_include_var.get())
        edited = ask_video_submit_confirm(
            dlg,
            title=("全集提交前确认" if episode_note else "提交前确认"),
            initial=_look,
            note=episode_note,
        )
        if not edited:
            return False
        _look.update(edited)
        bg_include_var.set(bool(edited.get("background", True)))
        if callable(apply_look):
            try:
                apply_look(dict(_look))
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ 全场内容没有写回主窗口：{exc}")
        return True

    # 下方一行：背景（左）+ 交给 LLM 的图 / 长度 / 提交（右，顶端对齐），同全集生成。
    lower = ttk.Frame(advanced)
    lower.pack(fill=tk.X, pady=(0, 8), before=actions)
    _bg_box.pack_forget()
    _bg_box.pack(in_=lower, side=tk.LEFT, anchor=tk.N)
    _bg_box.lift(lower)  # 先建的控件在 lower 之下，需抬到上面才看得见
    actions.pack_forget()
    actions.pack(in_=lower, side=tk.LEFT, anchor=tk.N, padx=(12, 0))
    actions.lift(lower)  # 先建的控件在 lower 之下，需抬到上面才看得见

    def _frame_path(token: str) -> str:
        import os
        token = str(token or "").strip()
        if not token or token == "none" or ":" not in token:
            return ""
        which, key = token.split(":", 1)
        try:
            if which == "current":
                path = get_image(key) if get_image is not None else ""
            elif callable(get_neighbor_image):
                path = get_neighbor_image("prev" if which == "prev" else "next", key)
            else:
                path = ""
        except Exception:
            path = ""
        return path if isinstance(path, str) and path and os.path.isfile(path) else ""

    def first_choice() -> str:
        return "current:clip_image"

    def last_choice() -> str:
        return "current:clip_image_last" if _frame_path("current:clip_image_last") else "none"

    def first_to_save() -> str:
        return first_choice()

    def last_to_save() -> str:
        return last_choice()

    _seen = []
    for _slot, _label in (
        ("clip_image", "Clip"),
        ("narration_image", "Frame 1"),
        ("narration_image_last", "Frame 2"),
        ("clip_image_last", "Clip Last"),
    ):
        _seen.append(_label + ("有" if _frame_path("current:" + _slot) else "无"))
    preview_col = ttk.Frame(actions)
    preview_col.pack(side=tk.LEFT, anchor=tk.N, padx=(0, 8))
    ttk.Label(
        preview_col, text="预览里的图\n" + " · ".join(_seen) + "\n有 Clip Last 就用它当尾帧。没有尾帧时，尾帧用首帧。",
        justify=tk.LEFT,
    ).pack(anchor=tk.W)

    def image_to_save() -> str:
        return "clip_image"

    def chosen_image() -> str:
        return first_choice()
    length_box = ttk.LabelFrame(preview_col, text="长度", padding=(8, 4))
    length_box.pack(side=tk.TOP, anchor=tk.W, fill=tk.X, pady=(6, 0))
    length_radios = []
    # t200u/t178u: Grok / Gemini 6/10/15 秒；MiniMax 6/9/12 秒（换后端时就地改字和值，6↔6、10↔9；旧 7→6、15↔12）
    _LEN_STD = ("6s", "10s", "15s")
    _LEN_MM = ("6s", "9s", "12s")
    for value, label in (("6s", "6秒"), ("10s", "10秒"), ("15s", "15秒")):
        _rb = ttk.Radiobutton(length_box, text=label, value=value, variable=duration_var)
        _rb.pack(anchor=tk.W)
        length_radios.append(_rb)
    # t225u: 自动 = 每一场按讲话长度挑（不加音频时）；加了音频整组灰掉
    # 配说话 / 配唱歌只用「自动」。自动10秒留着，旧项目存过的值还能读回来。
    _rb = ttk.Radiobutton(length_box, text="自动", value="auto", variable=duration_var)
    _rb.pack(anchor=tk.W)
    length_radios.append(_rb)
    _rb = ttk.Radiobutton(length_box, text="自动10秒", value="auto10", variable=duration_var)
    _rb.pack(anchor=tk.W)
    length_radios.append(_rb)  # length_radios[4]
    auto_info_lbl = ttk.Label(length_box, text="", foreground="#0a5", wraplength=170, justify=tk.LEFT)  # t169u
    auto_info_lbl.pack(anchor=tk.W)
    # t418u: MiniMax 没有讲话时只显示这三个（不自动）；平时不显示
    mm_fixed_radios = [ttk.Radiobutton(length_box, text=label, value=value, variable=mm_fixed_var)
                       for value, label in MINIMAX_FIXED_LENGTHS]

    # t161u/t163u: 后端选在对话框里（Grok / Gemini / MiniMax）；场景音频：不加 / 作为说话 / 作为唱歌（只有 MiniMax）
    import config as _cfg_prefs

    try:
        _last_submit = dict(_cfg_prefs.load_yt_tools_prefs().get("video_submit_choice") or {})
    except Exception:  # noqa: BLE001
        _last_submit = {}
    # MiniMax H3 只走 tela。旧的 ComfyUI MiniMax 选择打开窗口时也改成 tela。
    _backends = ("grok", "gemini", _cfg_prefs.MINIMAX_TELA_KEY)

    def _norm_backend(b):
        """Grok / Gemini 原样。MiniMax 的旧选择一律收到 tela。"""
        b = str(b or "").strip().lower()
        if b in ("grok", "gemini"):
            return b
        if _cfg_prefs.is_minimax(b) or _cfg_prefs.is_tela(b):
            return _cfg_prefs.MINIMAX_TELA_KEY
        return b

    _saved_backend = _norm_backend(_sv.get("backend"))
    if _saved_backend not in _backends:
        _saved_backend = _norm_backend(_last_submit.get("llm"))
    backend_var = tk.StringVar(master=dlg, value=_saved_backend if _saved_backend in _backends else "grok")
    _has_audio = bool(get_image("clip_audio")) if get_image is not None else False
    audio_mode_var = tk.StringVar(master=dlg, value=_sv.get("audio_mode") if _sv.get("audio_mode") in ("none", "talk", "sing", "music") else "none")  # t202u: 默认不加；选了记在项目 video_prompt
    # 视频模型一列：Grok / Gemini / MiniMax H3 / InfiniteTalk / LTX / LongCat。按视频类型记住本地模型。
    _init_kind0 = config_prompt.normalize_video_kind(video_kind_var.get())
    _saved_mbk = _sv.get("video_model_by_kind") if isinstance(_sv.get("video_model_by_kind"), dict) else {}
    _model_by_kind = {
        str(k): _cfg_prefs.normalize_video_model(v, video_kind=str(k))
        for k, v in _saved_mbk.items()
    }
    _init_model = _model_by_kind.get(_init_kind0) or _cfg_prefs.default_video_model(_init_kind0)
    video_model_var = tk.StringVar(master=dlg, value=_init_model)
    _choice0 = backend_var.get() if backend_var.get() in ("grok", "gemini") else _init_model
    model_choice_var = tk.StringVar(master=dlg, value=_choice0)
    _last_model_kind = [_init_kind0]
    _model_quiet = [False]
    _choice_quiet = [False]
    mm_col = ttk.Frame(actions)
    mm_col.pack(side=tk.LEFT, anchor=tk.N, padx=(8, 0))
    video_model_box = ttk.LabelFrame(mm_col, text="视频模型", padding=(8, 4))
    video_model_box.pack(side=tk.TOP, anchor=tk.W, fill=tk.X)
    video_model_radios = []
    for value, label in (("grok", "Grok"), ("gemini", "Gemini")) + tuple(_cfg_prefs.VIDEO_MODEL_OPTIONS):
        _rb = ttk.Radiobutton(video_model_box, text=label, value=value, variable=model_choice_var)
        _rb.pack(anchor=tk.W)
        video_model_radios.append(_rb)
    # t166u: 提交前用本机 Strata 精简提示词（默认开，记在项目里）
    polish_var = tk.BooleanVar(master=dlg, value=bool(_sv.get("strata_polish", True)))
    # t376u: 尾帧增强改成勾选。没记过的默认不增强；勾上仍用原来的 SeedVR2。
    from utility import video_segments as _vs_enh

    _saved_enhance = _sv.get("last_frame_enhance")
    if _saved_enhance in (None, ""):
        _enh_mode = "none"
    else:
        _enh_mode = _vs_enh.normalize_last_frame_enhance(_saved_enhance)
    enhance_var = tk.StringVar(master=dlg, value=_enh_mode)
    enhance_on_var = tk.BooleanVar(master=dlg, value=_enh_mode == "seedvr2")
    mm_under = ttk.Frame(mm_col)
    mm_under.pack(side=tk.TOP, anchor=tk.W, fill=tk.X, pady=(6, 0))
    enhance_box = ttk.LabelFrame(mm_under, text="尾帧增强", padding=(8, 4))
    enhance_box.pack(side=tk.LEFT, anchor=tk.N)
    from utility.comfy_image_health import seedvr2_ready as _seedvr2_ready

    enhance_check = ttk.Checkbutton(enhance_box, text="增强", variable=enhance_on_var)
    enhance_check.pack(anchor=tk.W)
    # 精简提示和尾帧增强排在同一行，视频模型这一列少占一行高度。
    ttk.Checkbutton(mm_under, text="精简提示", variable=polish_var).pack(side=tk.LEFT, anchor=tk.N, padx=(10, 0), pady=(8, 0))
    if not _seedvr2_ready():
        enhance_check.state(["disabled"])
        enhance_on_var.set(False)
        enhance_var.set("none")
        ttk.Label(enhance_box, text="自检时 SeedVR2 不可用，生视频前不修复。",
                  foreground="#a30", wraplength=180).pack(anchor=tk.W)

    def _sync_enhance_choice(*_a) -> None:
        enhance_var.set("seedvr2" if enhance_on_var.get() else "none")

    enhance_on_var.trace_add("write", _sync_enhance_choice)

    def _apply_model_choice(*_a) -> None:
        if _choice_quiet[0]:
            return
        choice = model_choice_var.get()
        if choice in ("grok", "gemini"):
            if backend_var.get() != choice:
                backend_var.set(choice)
            return
        if backend_var.get() != _cfg_prefs.MINIMAX_TELA_KEY:
            backend_var.set(_cfg_prefs.MINIMAX_TELA_KEY)
        want = _cfg_prefs.normalize_video_model(choice, video_kind=video_kind_var.get())
        if video_model_var.get() != want:
            video_model_var.set(want)

    def _sync_model_choice_radio() -> None:
        if backend_var.get() in ("grok", "gemini"):
            want = backend_var.get()
        else:
            want = _cfg_prefs.normalize_video_model(video_model_var.get(), video_kind=video_kind_var.get())
        if model_choice_var.get() != want:
            _choice_quiet[0] = True
            try:
                model_choice_var.set(want)
            finally:
                _choice_quiet[0] = False

    model_choice_var.trace_add("write", _apply_model_choice)
    # 场景音频的「不加 / 作为说话 / 作为唱歌」收进上面的视频类型。这里不再单列。

    # t494u: Grok / Gemini 按讲话估算自动选 6 / 10 / 15 秒；手动点了长度就不再自动改，
    # 直到换生成后端或换场景。程序自己改长度时不算手动。
    _len_manual = [False]
    _len_quiet = [False]
    _len_backend = [backend_var.get()]
    _len_scene_key = [None]

    def _set_len_quiet(value) -> None:
        if duration_var.get() == value:
            return
        _len_quiet[0] = True
        try:
            duration_var.set(value)
        finally:
            _len_quiet[0] = False

    def _on_len_write(*_a) -> None:
        if not _len_quiet[0]:
            _len_manual[0] = True
            if _cfg_prefs.is_minimax(backend_var.get()):
                _k = config_prompt.normalize_video_kind(video_kind_var.get())
                _refresh_auto_info(True, _has_audio and (_k == "talk" or _k in config_prompt.VIDEO_BG_KINDS))

    def _len_scene_now() -> tuple:
        scs = [s for s in (get_scenes() or []) if isinstance(s, dict)]
        return scs, tuple((id(s), str(s.get("speak_action") or "")) for s in scs)

    def _auto_pick_std_length(reset: bool = False) -> None:
        """t494u: 讲话 ≤7 秒 → 6 秒，≤12 秒 → 10 秒，更长 → 15 秒；没有讲话不动。"""
        if reset:
            _len_manual[0] = False
        if _cfg_prefs.is_minimax(backend_var.get()):
            return
        try:
            scs, _key = _len_scene_now()
            secs, pick = config_prompt.scenes_std_length(scs)
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 按讲话自动选长度失败：{exc}")
            return
        no_sp = bool(story_var.get()) or not bool(speaking_var.get())
        if not pick or no_sp:
            auto_info_lbl.config(text="")
            return
        if not _len_manual[0]:
            _set_len_quiet(pick)
            auto_info_lbl.config(text=f"讲话≈{secs:.1f}秒 → 自动 {pick[:-1]}秒")
        else:
            auto_info_lbl.config(text=f"讲话≈{secs:.1f}秒（建议 {pick[:-1]}秒）")

    def _watch_len_scene() -> None:
        """t494u: 窗口开着时换了场景（或改了讲话）→ 重新按讲话自动选（手动选的作废）。"""
        try:
            if not dlg.winfo_exists():
                return
            _scs, key = _len_scene_now()
            if _len_scene_key[0] is None:
                _len_scene_key[0] = key
            elif key != _len_scene_key[0]:
                _len_scene_key[0] = key
                _auto_pick_std_length(reset=True)
            dlg.after(800, _watch_len_scene)
        except tk.TclError:
            pass
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 长度自动选（换场景）失败：{exc}")

    def _sync_backend(*_a) -> None:
        mm = _cfg_prefs.is_minimax(backend_var.get())
        for rb in mm_fixed_radios:
            rb.pack_forget()
        if mm:
            _kind_sync = config_prompt.normalize_video_kind(video_kind_var.get())
            if _kind_sync != _last_model_kind[0]:
                _last_model_kind[0] = _kind_sync
                _want_m = _model_by_kind.get(_kind_sync, _cfg_prefs.default_video_model(_kind_sync))
                if video_model_var.get() != _want_m:
                    _model_quiet[0] = True
                    try:
                        video_model_var.set(_want_m)
                    finally:
                        _model_quiet[0] = False
            _vm_sync = _cfg_prefs.normalize_video_model(video_model_var.get(), video_kind=_kind_sync)
            length_radios[3].configure(text="自动")
            for rb, (v, t) in zip(length_radios[:2], MINIMAX_CAP_CHOICES):
                rb.configure(value=v, text=t)
            for rb in length_radios:
                rb.pack_forget()
            if _kind_sync == "talk" and _vm_sync in ("ltx", "longcat", "infinitetalk", "infinitetalk_4"):
                length_radios[3].pack(anchor=tk.W)
                _set_len_quiet("auto")
            else:
                for rb in length_radios[:2]:
                    rb.pack(anchor=tk.W)
                _set_len_quiet(normalize_minimax_cap_choice(duration_var.get(), is_talk=False))
            auto_info_lbl.pack_forget()
            auto_info_lbl.pack(anchor=tk.W)
        else:
            length_radios[3].pack_forget()
            length_radios[4].pack_forget()
            for rb, v in zip(length_radios[:3], _LEN_STD):
                rb.configure(value=v, text=v[:-1] + "秒")
                if not rb.winfo_ismapped():
                    rb.pack(anchor=tk.W, before=auto_info_lbl)
            _cur = {"7s": "6s", "13s": "12s", "9s": "10s", "12s": "15s", "auto": "10s", "auto10": "10s"}.get(
                duration_var.get(), duration_var.get())
            if _cur not in _LEN_STD:
                _cur = "10s"
            _set_len_quiet(_cur)
        _sync_model_choice_radio()
        _kind_now = config_prompt.normalize_video_kind(video_kind_var.get())
        develop_var.set(config_prompt.video_kind_develop(_kind_now))
        audio_mode_var.set(
            "talk" if _kind_now == "talk"
            else "music" if _kind_now in config_prompt.VIDEO_BG_KINDS
            else "none"
        )
        for key, btn in kind_buttons.items():
            allow = key != "talk" or (mm and _has_audio)
            btn.state(["!disabled"] if allow else ["disabled"])
        with_audio = mm and _has_audio and (
            _kind_now == "talk" or _kind_now in config_prompt.VIDEO_BG_KINDS
        )
        for rb in length_radios:
            rb.state(["!disabled"])
        if not mm:
            _changed = backend_var.get() != _len_backend[0]  # t494u: 换到 Grok / Gemini → 重新自动选
            _len_backend[0] = backend_var.get()
            _auto_pick_std_length(reset=_changed)
            return
        _len_backend[0] = backend_var.get()
        _refresh_auto_info(mm, with_audio)

    def _refresh_auto_info(mm, with_audio) -> None:
        """t504u: 配说话唱歌只用 LTX-2.5 自动（30秒上限）；其余类型只选「最长15秒」/「最长10秒」上限，实际时长仍自动算。"""
        try:
            _kind_len = config_prompt.normalize_video_kind(video_kind_var.get())
            _is_tela_now = _cfg_prefs.is_tela(backend_var.get())
            _vm_len = _cfg_prefs.normalize_video_model(video_model_var.get(), video_kind=_kind_len)
            if _kind_len == "talk" and _vm_len in ("ltx", "longcat", "infinitetalk", "infinitetalk_4"):
                for rb in length_radios:
                    rb.state(["disabled"])
                length_radios[3].state(["!disabled"])
                if duration_var.get() != "auto":
                    _set_len_quiet("auto")
                if _vm_len == "ltx":
                    auto_info_lbl.config(
                        text="跟场景音频（LTX-2.5 @ 192.168.1.185）\n一段最长 30 秒\n超过 30 秒自动等分两半衔接（1080p）"
                    )
                elif _vm_len in ("infinitetalk", "infinitetalk_4"):
                    auto_info_lbl.config(
                        text="跟场景音频（InfiniteTalk @ 192.168.1.185）\n首窗 3.24 秒，之后每窗自动续接 2.88 秒\n按音频原长生成，RTX VSR 放大至 1080p"
                    )
                else:
                    auto_info_lbl.config(
                        text="跟场景音频（LongCat 1.6 @ 192.168.1.185）\n流式分段 25fps，按音频原长生成\nNVIDIA RTX VSR 放大至 1080p"
                    )
                return
            if _vm_len in ("ltx", "longcat", "infinitetalk", "infinitetalk_4"):
                # t509u: 非配说话唱歌类型：上限是 LTX 每段最长；LongCat 按音频原长生成
                _cap_ch2 = normalize_minimax_cap_choice(duration_var.get(), is_talk=False)
                _cap_s2 = minimax_cap_seconds(_cap_ch2, tela=_is_tela_now)
                if _vm_len == "ltx":
                    auto_info_lbl.config(
                        text=f"跟场景音频（LTX-2.5 @ 192.168.1.185）\n每段最长 {_cap_s2:.2f} 秒，超过就等分衔接\n音频原长保留，不截断（1080p）"
                    )
                elif _vm_len in ("infinitetalk", "infinitetalk_4"):
                    auto_info_lbl.config(
                        text="跟场景音频（InfiniteTalk @ 192.168.1.185）\n按音频原长生成，不按上限截断\n自动续接窗口，RTX VSR 放大至 1080p"
                    )
                else:
                    auto_info_lbl.config(
                        text="跟场景音频（LongCat 1.6 @ 192.168.1.185）\n按音频原长生成，不按上限截断\n流式分段 25fps，RTX VSR 放大至 1080p"
                    )
                return
            for rb in length_radios[2:]:
                rb.state(["disabled"])
            for rb in length_radios[:2]:
                rb.state(["!disabled"])
            _cap_ch = normalize_minimax_cap_choice(duration_var.get(), is_talk=False)
            if duration_var.get() != _cap_ch:
                _set_len_quiet(_cap_ch)
            _cap_s = minimax_cap_seconds(_cap_ch, tela=_is_tela_now)
            if _kind_len == "speak":
                scs = [s for s in (get_scenes() or []) if isinstance(s, dict)]
                sp = " ".join(str(s.get("speak_action") or "") for s in scs)
                tl = config_prompt.h3_speaker_timeline(scs[0]) if len(scs) == 1 else []
                L, s, _n, _w = config_prompt.auto_minimax_dynamic_choice(
                    sp, tl[-1][1] if tl else None,
                    tela=_is_tela_now, max_seconds=_cap_s)
                pace = f"超上限说快 {1 / float(s):.2f} 倍" if float(s) < 0.9995 else "原速"
                auto_info_lbl.config(
                    text=f"上限 {_cap_s:.2f} 秒 → {config_prompt.auto_info_text(L, 1.0).replace('自动: ', '')}\n{pace}"
                )
            elif _kind_len in config_prompt.VIDEO_BG_KINDS:
                if with_audio:
                    auto_info_lbl.config(
                        text=f"跟场景音频，每段上限 {_cap_s:.2f} 秒\n按图分段，超上限按上限生成再缩回原音频"
                    )
                else:
                    auto_info_lbl.config(text=f"自动算长，上限 {_cap_s:.2f} 秒\n没有场景音频")
            else:
                auto_info_lbl.config(text=f"按图分段，每段上限 {_cap_s:.2f} 秒\n不足上限按实际长度生成")
        except Exception as exc:  # noqa: BLE001
            auto_info_lbl.config(text="")
            print(f"⚠️ 自动长度预览失败：{exc}")

    backend_var.trace_add("write", _sync_backend)
    def _on_video_model_change(*_a) -> None:
        if not _model_quiet[0]:
            _k_cur = config_prompt.normalize_video_kind(video_kind_var.get())
            _model_by_kind[_k_cur] = _cfg_prefs.normalize_video_model(video_model_var.get(), video_kind=_k_cur)
        _sync_backend()
        _sync_model_choice_radio()

    video_model_var.trace_add("write", _on_video_model_change)
    video_kind_var.trace_add("write", _sync_backend)
    video_kind_var.trace_add("write", refresh_choices)
    story_var.trace_add("write", _sync_backend)  # t416u
    speaking_var.trace_add("write", _sync_backend)  # t418u: 讲话勾 / 不勾 → 长度自动 / 要选
    _sync_backend()
    duration_var.trace_add("write", _on_len_write)  # t494u: 之后点长度 = 手动
    _watch_len_scene()
    from gui.slide_prompt_dialog import big_submit_button

    def on_submit() -> None:
        """t161u: 后端在对话框里选好；Grok / Gemini 只再问 Chrome 账户，MiniMax 直接提交。
        t235u: 提交前先确认画面风格 / 场景风格 / 讲员 / 地域 · 时代。"""
        from gui.picture_prompt_dialog import ask_llm_and_account

        _kind_now = config_prompt.normalize_video_kind(selected(video_kind_var), selected(audio_mode_var))
        _vm_now = _cfg_prefs.normalize_video_model(selected(video_model_var), video_kind=_kind_now)
        if (_cfg_prefs.is_minimax(selected(backend_var)) and _vm_now not in ("ltx", "longcat", "infinitetalk", "infinitetalk_4")
                and _kind_now != "story_link" and (_segmented_single() or _kind_now == "story_chain")):
            # 讲话 <s> 分节，或表演故事分节：一节做完自动导入，末帧接下一节，不再弹出导入窗口。
            on_episode_submit(single=True)
            return
        if not _confirm_before_submit():
            return
        backend = backend_var.get()
        _hold_server["key"] = ""
        if _cfg_prefs.is_minimax(backend):
            try:
                _cfg_prefs.save_yt_tools_prefs({"video_submit_choice": {"llm": backend,
                                                                        "account": _last_submit.get("account") or ""}})
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ 提交选择没有记下：{exc}")
            on_go(backend, "")
            return
        picked = ask_llm_and_account(
            dlg, pref_key="video_submit_choice", title=("Grok" if backend == "grok" else "Gemini") + " 提交",
            fixed_backend=backend,
        )
        if picked:
            on_go(picked[0], picked[1])

    submit_col = ttk.Frame(actions)
    submit_col.pack(side=tk.LEFT, anchor=tk.S, padx=(12, 0))
    go = big_submit_button(dlg, submit_col, on_submit, text="提交")
    go.pack(side=tk.TOP, fill=tk.X)

    def on_episode_submit(single: bool = False) -> None:
        """t172u: 全集提交：用现在的选项，从当前场到本集结束一场一场生成视频（一场做完再提交下一场；t361u 起不限场数）。
        t370u: ``single`` = 单场提交但讲话要分节（<Ns> / <s>）：同样一节一节生成、自动导入、接末帧。"""
        nonlocal batch_settings
        import os

        from gui.picture_prompt_dialog import ask_llm_and_account

        _title = "生场视频 · 分节" if single else "全集提交"
        _story_single = bool(single and config_prompt.normalize_video_kind(
            selected(video_kind_var), selected(audio_mode_var)) == "story_chain")
        try:
            if single:
                todo, k_no, m_no = [s for s in (get_scenes() or []) if isinstance(s, dict)][:1], 0, 0
            else:
                todo, k_no, m_no = episode["scenes"]()
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(_title, f"没有取到本集的场景：{exc}", parent=dlg)
            return
        todo = [s for s in (todo or []) if isinstance(s, dict)]
        if not todo:
            messagebox.showwarning(_title, "本集没有可处理的场景。", parent=dlg)
            return
        from utility.video_segments import original_scene_rows

        _raw_n = len(todo)
        todo = original_scene_rows(todo)  # 拆开的后面几节不单独进队，跟在原来那一场后面
        if not todo:
            messagebox.showwarning(_title, "本集没有可处理的场景。", parent=dlg)
            return
        from utility.actor_pick import block_all_actors
        from utility.scene_batch import is_marked

        skipped_mark = 0 if single else sum(1 for s in todo if not is_marked(s))
        if not single and skipped_mark == len(todo):
            messagebox.showwarning(_title, "这些场都没有勾选批处理，没有要生成的。", parent=dlg)
            return
        n = len(todo)  # t361u: 不限场数，本集有多少场就生成多少场
        backend = backend_var.get()
        account = ""
        _segs = [_seg_count(s) for s in todo]
        _seg_scenes = sum(1 for s, c in zip(todo, _segs) if c > 1 and (single or is_marked(s)))
        # 分节要一节接一节（后一节用前一节末帧）。2026-12-08g: MiniMax（ComfyUI / tela）全集都双机：
        # 两台各做一场，谁先做完谁拿下一场；同一场的几节都在拿到这一场的那台。
        _dual = (_cfg_prefs.is_minimax(backend) and callable(episode.get("generate"))
                 and not single)
        if _story_single:
            _ep_note = ("表演故事分节：分成几场只看有几张图。"
                        "首帧和尾帧是一场。有 Frame 1 就是两场。再有 Frame 2 就是三场。有 Frame 2 却没有 Frame 1，就把 Frame 2 当作 Frame 1。"
                        "音频按节数等分。拆开的场列在一张表上。MiniMax 连得上的机器一起做，一台做完就领下一场。"
                        "谁先做完谁先导入这一场，不等其他场。没做成的场不导入。")
        elif single:
            _ep_note = (f"这一场的讲话按 <Ns> / <s> 分成 {_segs[0]} 节，一节一节生成：每节做完插成前面一场，"
                        "末帧原样作为下一节的起始图。生成下一节深视频之前，这张图还没增强过才提高分辨率。")
        else:
            _do_n = n - skipped_mark
            _kind_note = config_prompt.normalize_video_kind(selected(video_kind_var), selected(audio_mode_var))
            _folded = _raw_n - len(todo)
            _ep_note = (
                f"将用以上选项生成勾选了批处理的原场，共 {_do_n} 场"
                + (f"（{skipped_mark} 场没勾选，跳过）。" if skipped_mark else "。")
                + (f" 已拆开的 {_folded} 节跟在原来那一场后面，不单独排队。" if _folded else "")
                + ((" 表演故事 · 连接：一段提交给一台机器。两台都启动了就停，等有一台做完再提交下一段，"
                     "也不提前去准备后面的场。先做完的段先记在表上。"
                     "这一场的段都齐了才按表的顺序接上并导入，不等别的场。"
                     "没做完的场不导入，已经导入的留着。") if _kind_note == "story_link" and _dual
                   else (" MiniMax 双机（" + ("tela" if _cfg_prefs.is_tela(backend) else "ComfyUI")
                         + "，I12700 + asus-ai）：按原场轮流，一台做这一场，另一台同时做下一场。") if _dual
                   else " 一场做完、下载好再提交下一场。")
                + ((" 表演故事分节：按图拆开的每一场列在一张表上。一台机器领一场，做完就领下一场。"
                    "两台都在做就停，等有一台做完再准备下一场。谁先做完谁先导入，不等其他场。"
                    "没做成的场不导入，已经导入的留着。") if _kind_note == "story_chain" and _dual else "")
                + ((" 配说话 / 配唱歌：这一原场的各段也留在拿到它的那一台，不拆给另一台。")
                   if (_kind_note == "talk" or _kind_note in config_prompt.VIDEO_BG_KINDS) and _dual else "")
                + (f" 其中 {_seg_scenes} 场的讲话要分节（<Ns> / <s>），一节一节生成，这几节留在拿到这一场的那一台。"
                   "末帧原样接下一节；生成下一节深视频之前，这张图还没增强过才提高分辨率。"
                   if _seg_scenes else "")
            )
        if not _confirm_before_submit(episode_note=_ep_note):
            return
        if not _cfg_prefs.is_minimax(backend):
            picked = ask_llm_and_account(
                dlg, pref_key="video_submit_choice",
                title=("Grok" if backend == "grok" else "Gemini") + " " + _title, fixed_backend=backend,
            )
            if not picked:
                return
            account = picked[1]
        remember()
        controls = (
            style_var, visual_var, speaking_var, story_var, actor_var, duration_var, mm_fixed_var, video_kind_var,
            audio_mode_var, backend_var, bg_include_var, frame_var, evolve_var, override_var,
            camera_var, cut_var, text_var, bg_var, motion_var, video_model_var, polish_var, fyi_include_var, enhance_var,
            develop_var,
        )
        batch_settings = {str(var): var.get() for var in controls}
        _chosen_now = list(actor_chosen())
        batch_settings.update(
            len_manual=_len_manual[0],  # t494u: 提交时长度是不是手动选的（全集提交中途换场景也不变）
            fyi=get_fyi_text(), image=chosen_image(), first_frame=first_choice(), last_frame=last_choice(),
            actor_known=list(actor_known), actor_chosen=_chosen_now,
            actor_block=block_all_actors(actor_picks, _chosen_now),
        )
        _segs = [_seg_count(scene) for scene in todo]
        state = {"stop": False, "ok": 0, "files": [], "done": False, "parts": 0, "seg": {}}
        prog = tk.Toplevel(parent)
        prog.title(f"{_title} · {_segs[0]} 节" if single else f"全集提交 · {n} 场")
        prog.transient(parent)
        pvar = tk.StringVar(master=prog, value="准备 …")
        ttk.Label(prog, textvariable=pvar, wraplength=460, justify=tk.LEFT, padding=12).pack(fill=tk.BOTH)
        ttk.Button(prog, text="停止（做完这一场后）", command=lambda: state.update(stop=True)).pack(pady=(0, 10))
        prog.protocol("WM_DELETE_WINDOW", lambda: state.update(stop=True))
        for _w in (go, ep_btn):
            try:
                _w.state(["disabled"])
            except tk.TclError:
                pass
        if callable(episode.get("begin")):
            episode["begin"]()

        def finish(msg: str, ok: bool) -> None:
            if state["done"]:
                return
            state["done"] = True
            _hold_server["key"] = ""
            try:
                prog.destroy()
            except tk.TclError:
                pass
            if callable(episode.get("end")):
                try:
                    episode["end"](list(state["files"]))
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ 全集提交收尾失败：{exc}")
            (messagebox.showinfo if ok else messagebox.showerror)(_title, msg, parent=parent)
            try:
                dlg.destroy()
            except tk.TclError:
                pass

        def _label(i: int) -> str:
            base = f"本集第{k_no + i}场" if k_no else "这一场"
            sg = state.get("seg") or {}
            if sg.get("story") and sg.get("group"):
                base += f" · 第{int(sg.get('part') or 0) + 1}/{len(sg['group'])}节"
            elif sg.get("multi"):  # t370u: 分节
                base += f" · 第{sg.get('part', 0) + 1}/{sg.get('total', 1)}节"
            return base

        def _undo_seg() -> None:
            """t370u: 这一节没做成：去掉刚插的克隆，原场景讲话 / 音频 / 时间轴退回拆节前。"""
            sg = state.get("seg") or {}
            tok = sg.get("token")
            sg["token"] = None
            if tok and callable(episode.get("unsplit")):
                try:
                    episode["unsplit"](tok)
                    print("↩️ 分节：这一节没做成，已退回拆节前（去掉克隆，原场景讲话 / 音频还原）")
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ 分节退回失败：{exc}")

        def _fail(msg: str) -> None:
            _undo_seg()
            finish(msg, False)

        def run(i: int) -> None:
            if state["stop"]:
                _hold_server["key"] = ""
                finish(f"已停止：{state['ok']}/{n} 场已生成并导入。", True)
                return
            if i >= n:
                _hold_server["key"] = ""
                extra_note = f"（其中分节多生成了 {state['parts']} 节，各插成前面一场）" if state["parts"] else ""
                finish(f"{_title}完成：{state['ok']} 场的视频都生成并自动导入了（原声 · Clip · 替换）{extra_note}。", True)
                return
            if not single and not is_marked(todo[i]):
                print(f"生场视频：第{k_no + i}场没有勾选，跳过")
                dlg.after(0, lambda i=i: run(i + 1))
                return
            cnt = _seg_count(todo[i])
            state["seg"] = {"part": 0, "total": cnt, "multi": cnt > 1, "start": "", "token": None}
            if _cfg_prefs.is_minimax(backend):
                try:  # 2026-12-08g: 单场只用一台；t503u: 配说话唱歌专走 192.168.1.185 LTX-2.5
                    from utility import minimax_dual as _mmd

                    _kind_s = config_prompt.normalize_video_kind(selected(video_kind_var), selected(audio_mode_var))
                    _vm_s = _cfg_prefs.normalize_video_model(selected(video_model_var), video_kind=_kind_s)
                    if _vm_s == "ltx":
                        state["server"] = _cfg_prefs.LTX25_SERVER_KEY
                    elif _vm_s == "longcat":
                        state["server"] = _cfg_prefs.LONGCAT_SERVER_KEY
                    elif _vm_s in ("infinitetalk", "infinitetalk_4"):
                        state["server"] = (_cfg_prefs.INFINITETALK_4_SERVER_KEY if _vm_s == "infinitetalk_4"
                                           else _cfg_prefs.INFINITETALK_SERVER_KEY)
                    elif not state.get("server"):
                        _want_pih3 = (
                            _cfg_prefs.is_tela(backend)
                            and getattr(_cfg_prefs, "MINIMAX_TELA_PIH3_ENABLED", True)
                            and _kind_s != "talk"
                            and selected(audio_mode_var) not in ("talk", "sing")
                            and not (get_image is not None and bool(get_image("clip_audio")))
                        )
                        if _want_pih3:
                            try:
                                state["server"] = _mmd.pick_single_server(backend, engine="pih3")
                            except Exception:
                                state["server"] = _mmd.pick_single_server(backend)
                        else:
                            state["server"] = _mmd.pick_single_server(backend)
                    _hold_server["key"] = state["server"]
                except Exception as exc:  # noqa: BLE001
                    _hold_server["key"] = ""
                    finish(f"MiniMax：{exc}", False)
                    return
            else:
                _hold_server["key"] = ""
            step(i)

        def step(i: int) -> None:
            """t370u: 一节一节来：还能分就先把第 1 节克隆成前面一场（只留这一节的讲话），在克隆上生成；
            最后一节直接生成原场景。后面的节用上一节的原末帧做起始图，生成前还没增强过才提高分辨率。"""
            sg = state["seg"]
            target = todo[i]
            work = target
            if sg.get("story") and sg.get("group"):
                _part = int(sg.get("part") or 0)
                _grp = sg["group"]
                if 0 <= _part < len(_grp):
                    work = _grp[_part]
                    target = work
            sg["token"] = None
            label = _label(i)
            pvar.set(f"第 {i + 1}/{n} 场（{label}）：准备提示词…")
            _kind_step = config_prompt.normalize_video_kind(selected(video_kind_var), selected(audio_mode_var))
            if (_kind_step != "story_link" and not sg.get("story") and _seg_count(target) > 1
                    and callable(episode.get("split")) and callable(episode.get("import"))):
                try:
                    tok = _seg_hook(episode["split"], target)  # t457u
                except Exception as exc:  # noqa: BLE001
                    finish(f"{label}：分节失败（{exc}），已停止。前面完成 {state['ok']} 场。", False)
                    return
                if tok:
                    sg["token"] = tok
                    work = tok["clone"]
            try:
                episode["select"](work)
            except Exception as exc:  # noqa: BLE001
                _fail(f"{label}：切换场景失败（{exc}），已停止。前面完成 {state['ok']} 场。")
                return
            _episode_state["started"] = False

            def _one(final_prompt, images, extra) -> None:
                if _story_single and not sg.get("group"):
                    fn = episode.get("story_forward")
                    found = []
                    if callable(fn):
                        try:
                            found = [s for s in (fn(work) or []) if isinstance(s, dict)]
                        except Exception as exc:  # noqa: BLE001
                            print(f"⚠️ 表演故事后面几节没对上：{exc}")
                    if len(found) > 1:
                        sg["group"] = found
                        sg["part"] = 0
                        sg["story"] = True
                        sg["multi"] = True
                        sg["total"] = len(found)
                        print(f"表演故事分节：从这一场起还有 {len(found)} 节，做完自动导入并接着做")
                dlg.after(0, lambda: submit(i, label, final_prompt, images, extra, work))

            _seg_start["path"] = sg.get("start") or ""
            try:
                on_go(backend, account, deliver=_one, quiet=True)
            except Exception as exc:  # noqa: BLE001
                _seg_start["path"] = ""
                _fail(f"{label}：提示词出错（{exc}），已停止。前面完成 {state['ok']} 场。")
                return
            _seg_start["path"] = ""
            if not _episode_state["started"]:
                _fail(f"{label}：提示词没有做出来（见提示），已停止。前面完成 {state['ok']} 场。")

        def submit(i: int, label: str, final_prompt: str, images, extra, work=None) -> None:
            work = work if isinstance(work, dict) else todo[i]

            def _accept(path: str) -> None:
                from utility.video_segments import video_file_usable

                _why_v = video_file_usable(path)
                if _why_v:
                    _fail(f"{label}：{_why_v}，没有导入。已停止。前面完成 {state['ok']} 场。")
                    return
                state["files"].append(path)
                importer = episode.get("import")
                if not callable(importer):
                    state["ok"] += 1
                    dlg.after(300, lambda: run(i + 1))
                    return
                # t173u: 自动导入这一场（原声、Clip、替换），导入好了再做下一场
                pvar.set(f"第 {i + 1}/{n} 场（{label}）：视频已下载，自动导入（原声 · Clip · 替换）…")

                def _imported(ok: bool, why: str) -> None:
                    if not ok:
                        _fail(f"{label}：视频生成了，但自动导入失败（{why}），已停止。前面完成 {state['ok']} 场。\n"
                              f"视频文件：{path}")
                        return
                    after_part(i, label)

                try:
                    importer(work, path, lambda ok, why="": dlg.after(0, lambda: _imported(ok, why)))
                except Exception as exc:  # noqa: BLE001
                    _fail(f"{label}：自动导入出错（{exc}），已停止。前面完成 {state['ok']} 场。")

            if (extra or {}).get("story_link_chain"):
                import threading

                pvar.set(f"第 {i + 1}/{n} 场（{label}）：按图一段一段生成…")

                def work_link() -> None:
                    try:
                        path = _story_link_video(
                            final_prompt, images, extra, _hold_server.get("key") or "",
                            lambda m: print("🎬 " + str(m)),
                        )
                    except Exception as exc:  # noqa: BLE001
                        dlg.after(0, lambda exc=exc: _fail(
                            f"{label}：生成失败（{exc}），已停止。前面完成 {state['ok']} 场。"))
                        return
                    dlg.after(0, lambda path=path: _accept(path))

                threading.Thread(target=work_link, daemon=True).start()
                return
            pvar.set(f"第 {i + 1}/{n} 场（{label}）：生成视频中…")
            try:
                res = open_manual(final_prompt, images, extra=extra)
            except Exception as exc:  # noqa: BLE001
                _fail(f"{label}：生成失败（{exc}），已停止。前面完成 {state['ok']} 场。")
                return
            _accept("" if res is None or hasattr(res, "save") else str(res))

        def after_part(i: int, label: str) -> None:
            """一节导入好了。克隆的那一节：原末帧接到原场景 zero_image_last，接着做下一节。
            表演故事分节：这一组后面还有场，就接末帧，自动做下一场。"""
            sg = state["seg"]
            if sg.get("story") and sg.get("group"):
                group = [s for s in (sg.get("group") or []) if isinstance(s, dict)]
                nxt = int(sg.get("part") or 0) + 1
                if nxt >= len(group):
                    state["ok"] += 1
                    keep = episode.get("keep_story")
                    if callable(keep):
                        try:
                            keep(group[0])
                        except Exception as exc:  # noqa: BLE001
                            print(f"⚠️ 分节完成标记没记下：{exc}")
                    done = episode.get("mark_done") if isinstance(episode, dict) else None
                    if callable(done):
                        for sc in group:
                            try:
                                done(sc)
                            except Exception as exc:  # noqa: BLE001
                                print(f"⚠️ 批处理勾选没有取消：{exc}")
                    dlg.after(300, lambda: run(i + 1))
                    return
                if state["stop"]:
                    finish(f"已停止：这一场做到第 {nxt} 节，后面的还在。", True)
                    return
                next_scene = group[nxt]
                finished = group[nxt - 1]
                if next_scene.get("story_frames"):
                    sg["part"] = nxt
                    sg["start"] = ""
                    print(f"表演故事分节：第 {nxt + 1} 节用自己的首帧和尾帧，不接上一段的末帧")
                    dlg.after(300, lambda: step(i))
                    return
                _enh = _vs_enh.normalize_last_frame_enhance(selected(enhance_var))
                style_now = (_look.get("visual_style") or get_style() or "").strip()
                _enh_account = (account or _last_submit.get("account") or "") if _enh == "grok" else ""
                pvar.set(f"第 {i + 1}/{n} 场：第 {nxt}/{len(group)} 节已导入，接着做第 {nxt + 1} 节…")

                def _story_chained(frame, enhanced, note) -> None:
                    if note and not frame:
                        print(f"⚠️ 分节：第 {nxt} 节末帧没接上（{note}）")
                    sg["part"] = nxt
                    sg["start"] = frame or ""
                    dlg.after(300, lambda: step(i))

                chain = episode.get("chain")
                if not callable(chain):
                    _story_chained("", False, "没有接末帧的功能")
                    return
                try:
                    chain({"clone": finished, "scene": next_scene}, style_now,
                          lambda m: print(f"🎞️ 分节末帧提高分辨率：{m}"),
                          lambda p, e, nt: dlg.after(0, lambda: _story_chained(p, e, nt)),
                          enhance=_enh, account=_enh_account)
                except Exception as exc:  # noqa: BLE001
                    _story_chained("", False, str(exc))
                return
            tok = sg.get("token")
            if not tok:
                state["ok"] += 1
                done = episode.get("mark_done") if isinstance(episode, dict) else None
                if callable(done):
                    try:
                        done(todo[i])
                    except Exception as exc:  # noqa: BLE001
                        print(f"⚠️ 批处理勾选没有取消：{exc}")
                dlg.after(300, lambda: run(i + 1))
                return
            sg["token"] = None  # 这一节做成了，克隆留下
            state["parts"] += 1
            _enh = _vs_enh.normalize_last_frame_enhance(selected(enhance_var))
            pvar.set(f"第 {i + 1}/{n} 场（{label}）：这一节做好了；末帧先接上，生成下一节前再看要不要提高分辨率…")
            style_now = (_look.get("visual_style") or get_style() or "").strip()
            # Grok Image 增强用这次提交选的 Chrome 账户；MiniMax 提交没选过就用上次记下的
            _enh_account = (account or _last_submit.get("account") or "") if _enh == "grok" else ""

            def _status(msg) -> None:
                print(f"🎞️ 分节末帧提高分辨率：{msg}")

            def _chained(path, enhanced, note) -> None:
                if note and not path:
                    print(f"⚠️ 分节：{label} 末帧没接上（{note}）")
                sg["part"] += 1
                sg["start"] = path or ""
                if state["stop"]:
                    finish(f"已停止：{state['ok']}/{n} 场全部做完；{label} 这一节做好了，剩下的讲话还在原场景"
                           "（起始图已接好），下次从它继续。", True)
                    return
                dlg.after(300, lambda: step(i))

            chain = episode.get("chain")
            if not callable(chain):
                _chained("", False, "没有接末帧的功能")
                return
            try:
                chain(tok, style_now, _status, lambda p, e, nt: dlg.after(0, lambda: _chained(p, e, nt)),
                      enhance=_enh, account=_enh_account)
            except Exception as exc:  # noqa: BLE001
                _chained("", False, str(exc))

        def run_dual() -> None:
            """MiniMax 双机全集（2026-12-08g：ComfyUI 和 tela 都走这里）：I12700 + asus-ai 各一个工人，
            每台同时做一场，场按顺序排队，哪台先空出来就拿下一场。一场里拆开的几节算这一场，
            留在拿到它的那一台按顺序接末帧。一台连不上 / 失败，另一台接着做（失败的场换另一台再试一次）。"""
            _hold_server["key"] = ""
            import queue as _queue
            import threading as _th

            from utility import minimax_dual as _mmd

            _batch_vkind = config_prompt.normalize_video_kind(selected(video_kind_var), selected(audio_mode_var))
            _batch_vmodel = _cfg_prefs.normalize_video_model(selected(video_model_var), video_kind=_batch_vkind)
            if _batch_vmodel == "ltx":
                _servers = [_cfg_prefs.LTX25_SERVER_KEY]
                _kind = "LTX-2.5 ComfyUI"
            elif _batch_vmodel == "longcat":
                _servers = [_cfg_prefs.LONGCAT_SERVER_KEY]
                _kind = "LongCat ComfyUI"
            elif _batch_vmodel in ("infinitetalk", "infinitetalk_4"):
                _servers = [_cfg_prefs.INFINITETALK_4_SERVER_KEY if _batch_vmodel == "infinitetalk_4"
                            else _cfg_prefs.INFINITETALK_SERVER_KEY]
                _kind = f"InfiniteTalk {4 if _batch_vmodel == 'infinitetalk_4' else 6}步 ComfyUI"
            else:
                _use_tela_pih3 = _cfg_prefs.is_tela(backend) and getattr(_cfg_prefs, "MINIMAX_TELA_PIH3_ENABLED", True)
                _servers = _mmd.dual_servers(backend, engine="all") if _use_tela_pih3 else _mmd.dual_servers(backend)
                _kind = "tela" if _cfg_prefs.is_tela(backend) else "ComfyUI"
            box = _queue.Queue()
            post = box.put
            lines = []

            def log(msg: str) -> None:
                print("🎬 双机全集：" + str(msg))
                lines.append(str(msg))
                del lines[:-10]
                try:
                    pvar.set("\n".join(lines))
                except tk.TclError:
                    pass

            def pump() -> None:
                while True:
                    try:
                        fn = box.get_nowait()
                    except _queue.Empty:
                        break
                    try:
                        fn()
                    except Exception as exc:  # noqa: BLE001
                        print(f"⚠️ 双机全集：{exc}")
                if not state["done"]:
                    dlg.after(150, pump)

            holder = {"runner": None, "up": None, "last": None}

            def _release_next(job) -> None:
                """这一场已经交给它的机器之后，主线程接着准备下一场（另一台可以马上开工）。"""
                if job.get("next_started"):
                    return
                job["next_started"] = True
                runner = holder.get("runner")
                if runner is None:
                    return
                dlg.after(0, lambda j=job, r=runner: prep(j["i"] + 1, r, holder["up"], holder["last"]))

            def _undo_job(job) -> None:
                sg = job.get("sg") or {}
                tok = sg.get("token")
                if tok:
                    sg["token"] = None
                    undo = episode.get("unsplit")
                    if callable(undo):
                        try:
                            undo(tok)
                        except Exception as exc:  # noqa: BLE001
                            print(f"⚠️ 分节退回失败：{exc}")
                if job.get("story_group"):
                    back = episode.get("unsplit_story")
                    if callable(back):
                        try:
                            back(job.get("scene"))
                        except Exception as exc:  # noqa: BLE001
                            print(f"⚠️ 表演故事退回失败：{exc}")

            def _arm_split(job, slot, ev) -> None:
                """主线程：这一场的下一节拆出来并做好提示词。提示词一开始做，就去准备下一场原场。"""
                sg = job["sg"]
                target = job["scene"]
                work = target
                sg["token"] = None
                if job.get("story_group"):
                    group = sg.get("group") or [target]
                    part = int(sg.get("part") or 0)
                    if 0 <= part < len(group):
                        work = group[part]
                    if len(group) > 1:
                        job["label"] = f"第{k_no + job['i']}场 · 第{part + 1}/{len(group)}节"
                elif sg["total"] > 1:
                    job["label"] = f"第{k_no + job['i']}场 · 第{sg['part'] + 1}/{sg['total']}节"
                _hold_server["key"] = job["server"]
                armed = {"set": False}

                def _wake(err: str = "") -> None:
                    if armed["set"]:
                        return
                    if err:
                        slot["err"] = err
                    armed["set"] = True
                    ev.set()

                try:
                    episode["select"](work if job.get("story_group") else target)
                    if (not job.get("story_group") and sg["total"] > 1 and callable(episode.get("split"))):
                        tok = _seg_hook(episode["split"], target)  # t457u
                        if tok:
                            sg["token"] = tok
                            work = tok["clone"]
                            episode["select"](work)
                except Exception as exc:  # noqa: BLE001
                    _undo_job(job)
                    _wake(f"{job['label']}：分节失败（{exc}）")
                    _release_next(job)
                    return
                _episode_state["started"] = False

                def _one(final_prompt, images, extra) -> None:
                    slot.update(prompt=final_prompt, images=list(images or []),
                                extra=dict(extra or {}), work=work)
                    if job.get("story_group") and int(sg.get("part") or 0) == 0:
                        found = []
                        fn = episode.get("story_group")
                        if callable(fn):
                            try:
                                found = [s for s in (fn(target) or []) if isinstance(s, dict)]
                            except Exception as exc:  # noqa: BLE001
                                print(f"⚠️ 原场的分节没对上：{exc}")
                        if len(found) > 1:
                            sg["group"] = found
                            sg["total"] = len(found)
                            job["label"] = f"第{k_no + job['i']}场 · 第1/{len(found)}节"
                            log(f"{job['label']}：这一原场拆成 {len(found)} 节，都留在 "
                                f"{_mmd.server_label(job['server'])}，末帧增强后当下一节首帧")
                    _wake()

                _seg_start["path"] = sg.get("start") or ""
                try:
                    on_go(backend, "", deliver=_one, quiet=True)
                except Exception as exc:  # noqa: BLE001
                    _seg_start["path"] = ""
                    _undo_job(job)
                    _wake(f"{job['label']}：提示词出错（{exc}）")
                    _release_next(job)
                    return
                _seg_start["path"] = ""
                if not _episode_state["started"]:
                    _undo_job(job)
                    _wake(f"{job['label']}：提示词没有做出来")
                    _release_next(job)
                    return
                _release_next(job)

            def _after_split_part(job, path, work, slot, ev) -> None:
                """主线程：这一节导入。还有下一节就接末帧，再做下一节的提示词。"""
                sg = job["sg"]

                def _fail(msg: str) -> None:
                    _undo_job(job)
                    slot["err"] = msg
                    ev.set()

                def _imported(ok: bool, why: str = "") -> None:
                    if not ok:
                        _fail(f"{job['label']}：导入失败（{why}）")
                        return
                    if job.get("story_group"):
                        group = sg.get("group") or [job.get("scene")]
                        nxt_i = int(sg.get("part") or 0) + 1
                        if nxt_i >= len(group):
                            state["ok"] += 1
                            slot["done"] = True
                            keep = episode.get("keep_story")
                            if callable(keep):
                                try:
                                    keep(job.get("scene"))
                                except Exception as exc:  # noqa: BLE001
                                    print(f"⚠️ 分节完成标记没记下：{exc}")
                            job["result_msg"] = ("已导入" if len(group) <= 1
                                                 else f"已导入（原场 {len(group)} 节，都在这台）")
                            done = episode.get("mark_done") if isinstance(episode, dict) else None
                            if callable(done):
                                for sc in group:
                                    try:
                                        done(sc)
                                    except Exception as exc:  # noqa: BLE001
                                        print(f"⚠️ 批处理勾选没有取消：{exc}")
                            ev.set()
                            return
                        if state["stop"]:
                            slot["done"] = True
                            job["result_msg"] = f"已停止：原场做到第 {nxt_i} 节，剩下的还在后面"
                            ev.set()
                            return
                        next_scene = group[nxt_i]
                        if next_scene.get("story_frames"):
                            sg["part"] = nxt_i
                            sg["start"] = ""
                            job["label"] = f"第{k_no + job['i']}场 · 第{nxt_i + 1}/{len(group)}节"
                            log(f"{job['label']}：用自己的首帧和尾帧，不接上一段的末帧，仍在 {_mmd.server_label(job['server'])}")
                            _arm_split(job, slot, ev)
                            return
                        _enh = _vs_enh.normalize_last_frame_enhance(selected(enhance_var))
                        style_now = (_look.get("visual_style") or get_style() or "").strip()
                        _enh_account = (account or _last_submit.get("account") or "") if _enh == "grok" else ""

                        def _story_chained(frame, enhanced, note) -> None:
                            if note and not frame:
                                print(f"⚠️ 分节：{job['label']} 末帧没接上（{note}）")
                            sg["part"] = nxt_i
                            sg["start"] = frame or ""
                            job["label"] = f"第{k_no + job['i']}场 · 第{nxt_i + 1}/{len(group)}节"
                            log(f"{job['label']}：上一节末帧已接上，仍在 {_mmd.server_label(job['server'])} 做这一节")
                            _arm_split(job, slot, ev)

                        chain = episode.get("chain")
                        if not callable(chain):
                            _story_chained("", False, "没有接末帧的功能")
                            return
                        try:
                            chain({"clone": work, "scene": next_scene}, style_now,
                                  lambda m: print(f"🎞️ 分节末帧提高分辨率：{m}"),
                                  lambda p, e, nt: dlg.after(0, lambda: _story_chained(p, e, nt)),
                                  enhance=_enh, account=_enh_account)
                        except Exception as exc:  # noqa: BLE001
                            _story_chained("", False, str(exc))
                        return
                    tok = sg.get("token")
                    if not tok:
                        state["ok"] += 1
                        slot["done"] = True
                        job["result_msg"] = "已导入" if sg["total"] <= 1 else f"已导入（{sg['total']} 节，都在这台）"
                        done = episode.get("mark_done") if isinstance(episode, dict) else None
                        if callable(done):
                            try:
                                done(job.get("scene"))
                            except Exception as exc:  # noqa: BLE001
                                print(f"⚠️ 批处理勾选没有取消：{exc}")
                        ev.set()
                        return
                    sg["token"] = None
                    state["parts"] += 1
                    if state["stop"]:
                        slot["done"] = True
                        job["result_msg"] = f"已停止：做到第 {sg['part'] + 1} 节，剩下的还在原场景"
                        ev.set()
                        return
                    _enh = _vs_enh.normalize_last_frame_enhance(selected(enhance_var))
                    style_now = (_look.get("visual_style") or get_style() or "").strip()
                    _enh_account = (account or _last_submit.get("account") or "") if _enh == "grok" else ""

                    def _chained(frame, enhanced, note) -> None:
                        if note and not frame:
                            print(f"⚠️ 分节：{job['label']} 末帧没接上（{note}）")
                        sg["part"] += 1
                        sg["start"] = frame or ""
                        log(f"{job['label']}：这一节好了，接着在 {_mmd.server_label(job['server'])} 做下一节")
                        _arm_split(job, slot, ev)

                    chain = episode.get("chain")
                    if not callable(chain):
                        _chained("", False, "没有接末帧的功能")
                        return
                    try:
                        chain(tok, style_now, lambda m: print(f"🎞️ 分节末帧提高分辨率：{m}"),
                              lambda p, e, nt: dlg.after(0, lambda: _chained(p, e, nt)),
                              enhance=_enh, account=_enh_account)
                    except Exception as exc:  # noqa: BLE001
                        _chained("", False, str(exc))

                try:
                    holder["runner"]._import({"label": job["label"], "scene": work}, path, _imported)
                except Exception as exc:  # noqa: BLE001
                    _fail(f"{job['label']}：自动导入出错（{exc}）")

            def _gen_split(job, key, status):
                """这一场的每一节都在 key 这台按顺序做完。工人占着这台，不接下一场。"""
                ev = _th.Event()
                slot = {}
                post(lambda j=job, s=slot, e=ev: _arm_split(j, s, e))
                if not ev.wait(1800):
                    if not job.get("next_started"):
                        post(lambda: _release_next(job))
                    raise TimeoutError(f"{job['label']}：分节提示词超时")
                while True:
                    if slot.get("err"):
                        raise RuntimeError(slot["err"])
                    work = slot.get("work")
                    try:
                        _slot_extra = slot.get("extra") or {}
                        if _slot_extra.get("story_link_chain"):
                            path = _story_link_video(
                                slot["prompt"], slot.get("images") or [], _slot_extra, key, status)
                        else:
                            path = episode["generate"](slot["prompt"], slot["images"], _slot_extra, key, status)
                    except Exception:
                        post(lambda j=job: _undo_job(j))
                        raise
                    from utility.video_segments import video_file_usable

                    _why_v = video_file_usable(path)
                    if _why_v:
                        post(lambda j=job: _undo_job(j))
                        raise RuntimeError(f"{job['label']}：{_why_v}，没有导入")
                    ev = _th.Event()
                    slot = {}
                    post(lambda p=path, w=work, s=slot, e=ev: _after_split_part(job, p, w, s, e))
                    if not ev.wait(1800):
                        raise TimeoutError(f"{job['label']}：分节导入超时")
                    if slot.get("err"):
                        raise RuntimeError(slot["err"])
                    if slot.get("done"):
                        job["imported"] = True
                        return path

            def gen(job, key, status):
                if job.get("split"):
                    return _gen_split(job, key, status)
                _job_extra = job.get("extra") or {}
                if _job_extra.get("story_link_chain"):
                    path = _story_link_video(job["prompt"], job.get("images") or [], _job_extra, key, status)
                else:
                    path = episode["generate"](job["prompt"], job["images"], _job_extra, key, status)
                from utility.video_segments import video_file_usable

                _why_v = video_file_usable(path)
                if _why_v:
                    raise RuntimeError(f"{job.get('label') or '这一场'}：{_why_v}，没有导入")
                return path

            def imp(scene, path, cb):
                state["files"].append(path)
                episode["import"](scene, path, cb)

            def done(results) -> None:
                if state["done"]:
                    return
                state["done"] = True
                _hold_server["key"] = ""
                ok_n = sum(1 for r in results if r.get("ok"))
                rows = [f"{r['label']} · {r.get('server') or '—'} · " + ("✅ " if r.get("ok") else "❌ ") + str(r.get("msg") or "")
                        for r in results]
                msg = f"MiniMax {_kind} 双机全集：{ok_n}/{n} 场生成并导入。\n" + "\n".join(rows)
                print("🎬 " + msg)
                try:
                    prog.destroy()
                except tk.TclError:
                    pass
                if callable(episode.get("end")):
                    try:
                        episode["end"](list(state["files"]))
                    except Exception as exc:  # noqa: BLE001
                        print(f"⚠️ 全集提交收尾失败：{exc}")
                try:
                    from utility.file_util import show_auto_close_popup

                    show_auto_close_popup(parent, "全集提交", msg, kind="info" if ok_n == n else "warning",
                                          duration_ms=12000)
                except Exception as exc:  # noqa: BLE001
                    print(f"⚠️ 汇总没有显示：{exc}")
                try:
                    dlg.destroy()
                except tk.TclError:
                    pass

            def start(loads, srv_engines=None) -> None:
                up = [k for k, v in loads.items() if v is not None and (not srv_engines or k in srv_engines)]
                down = [k for k, v in loads.items() if v is None]
                if not up:
                    finish(f"MiniMax 双机：{_kind} 都连不上（" + "、".join(_mmd.server_label(k) for k in loads) + "），没有提交。", False)
                    return
                if down:
                    log("⚠️ " + "、".join(_mmd.server_label(k) for k in down) + " 连不上，只用 "
                        + "、".join(_mmd.server_label(k) for k in up) + " 跑")
                else:
                    log("在线机器：" + "，".join(f"{_mmd.server_label(k)} {v} 个任务" for k, v in loads.items()))
                if srv_engines:
                    log("引擎分工：" + "；".join(
                        f"{_mmd.server_label(k)}[{'/'.join(sorted(srv_engines[k]))}]" for k in up if k in srv_engines
                    ))
                last = ""
                log("原场记录（拆开之前的对位，按表动态分配）：")
                for _oi, _osc in enumerate(todo):
                    _mark = "勾选" if is_marked(_osc) else "跳过"
                    _cap = str(_osc.get("caption") or _osc.get("title") or "").strip()
                    log(f"  原场 {_oi + 1} id={_osc.get('id')} {_mark}" + (f" {_cap[:24]}" if _cap else ""))
                log("动态分配：一台占住一个原场（拆开的几节都在这台按顺序做），另一台同时做记录表里的下一场")
                runner = _mmd.DualRunner(up, gen, post, imp, log, done, should_stop=lambda: state["stop"],
                                         server_engines=srv_engines)
                holder["runner"] = runner
                holder["up"] = up
                holder["srv_engines"] = srv_engines or {}
                holder["last"] = last
                runner.start()
                prep(0, runner, up, last)

            def prep(i: int, runner, up, last) -> None:
                if i >= n or state["stop"]:
                    runner.close()
                    return
                if not is_marked(todo[i]):
                    log(f"第{k_no + i}场：没有勾选，跳过")
                    dlg.after(0, lambda i=i: prep(i + 1, runner, up, last))
                    return
                label = f"第{k_no + i}场"
                key = ""  # 2026-12-08g: 不预先分机器，工人拿到时才定
                _kind_i = config_prompt.normalize_video_kind(selected(video_kind_var), selected(audio_mode_var))
                if _kind_i == "story_chain":
                    # 表演故事分节：一个原场占一台。拆出来的几节在这台按顺序做，末帧增强后当下一节首帧。
                    # 下一场原场等这台开始之后再交给另一台（_release_next）。
                    job = {
                        "i": i, "label": label, "scene": todo[i], "server": key,
                        "split": True, "story_group": True, "no_retry": True,
                        "sg": {"part": 0, "total": 1, "token": None, "start": "", "group": [todo[i]]},
                    }
                    job["on_skip"] = lambda j=job: _release_next(j)
                    log(f"{label}：原场排队。若拆成几节，都留在拿到它的那一台")
                    runner.add(job)
                    return
                cnt = _seg_count(todo[i])
                if (_kind_i != "story_link" and cnt > 1 and callable(episode.get("split"))
                        and callable(episode.get("import"))):
                    # 一场拆开的几节是一个任务：工人占着这台按顺序做完，下一场已经分给另一台。
                    job = {
                        "i": i, "label": label, "scene": todo[i], "server": key,
                        "split": True, "no_retry": True,
                        "sg": {"part": 0, "total": cnt, "token": None, "start": ""},
                    }
                    job["on_skip"] = lambda j=job: _release_next(j)
                    log(f"{label}：讲话要分 {cnt} 节，排队等空出来的那台，几节都在那台一节接一节")
                    runner.add(job)
                    return
                job = {"i": i, "label": label, "scene": todo[i], "server": key}
                if _kind_i == "talk" or _kind_i in config_prompt.VIDEO_BG_KINDS:
                    log(f"{label}：{'配说话唱歌' if _kind_i == 'talk' else '配背景'}，这一原场的各段都留在拿到它的那一台")
                log(f"{label}：准备提示词…")

                def nxt():
                    dlg.after(50, lambda: prep(i + 1, runner, up, last))

                try:
                    episode["select"](todo[i])
                except Exception as exc:  # noqa: BLE001
                    runner.fail(job, f"切换场景失败：{exc}")
                    nxt()
                    return
                _episode_state["started"] = False

                def _one(final_prompt, images, extra) -> None:
                    def _q():
                        ex_d = dict(extra or {})
                        job.update(prompt=final_prompt, images=list(images or []), extra=ex_d)
                        job["server"] = key
                        _se = holder.get("srv_engines") or {}
                        if _se:
                            from utility.tela_video import choose_tela_engine
                            _eng = choose_tela_engine(prompt=final_prompt, audio_path=ex_d.get("scene_audio") or "", extra=ex_d)
                            if _eng == "pih3" and any("pih3" in s for s in _se.values()):
                                job["engine"] = "pih3"
                            elif any("fasth3" in s for s in _se.values()):
                                job["engine"] = "fasth3"
                                ex_d["tela_engine"] = "fasth3"
                        runner.add(job)
                        _etag = f"（{job['engine']}）" if job.get("engine") else ""
                        log(f"{label}：提示词好了{_etag}，排队等空出来的那台")
                        nxt()
                    post(_q)

                try:
                    on_go(backend, "", deliver=_one, quiet=True)
                except Exception as exc:  # noqa: BLE001
                    runner.fail(job, f"提示词出错：{exc}")
                    nxt()
                    return
                if not _episode_state["started"]:
                    runner.fail(job, "提示词没有做出来")
                    nxt()

            pvar.set(f"MiniMax 双机：检查两台 {_kind} …")
            def _probe_and_start() -> None:
                if _cfg_prefs.is_tela(backend) and getattr(_cfg_prefs, "MINIMAX_TELA_PIH3_ENABLED", True):
                    _info = _mmd.probe_tela_engines(_servers)
                    _loads = {k: (v["load"] if v else None) for k, v in _info.items()}
                    _se = _mmd.allowed_engines_for_servers(_info)
                    post(lambda l=_loads, se=_se: start(l, se))
                else:
                    _loads = _mmd.probe_servers(_servers)
                    post(lambda l=_loads: start(l))

            _th.Thread(target=_probe_and_start, daemon=True).start()
            pump()

        def _run_story_link_episode() -> None:
            """全集的连接：一张表。一台机器一次只领一段。两台都在做就停，等有一台做完再提交下一段。

            后面的场也不提前做提示词。一场的段都齐了就导入这一场，不等其余场。
            """
            import threading
            import time as _time_wait

            from utility import minimax_dual as _mmd_link
            from utility.story_link import LinkTable, link_parts, start_link_workers

            def st(msg) -> None:
                print("🎬 " + str(msg))

                def ui() -> None:
                    try:
                        pvar.set(str(msg)[:800])
                    except tk.TclError:
                        pass

                try:
                    dlg.after(0, ui)
                except tk.TclError:
                    pass

            def prep() -> None:
                try:
                    keys = _mmd_link.dual_servers(backend)
                    loads = _mmd_link.probe_servers(keys)
                except Exception as exc:  # noqa: BLE001
                    dlg.after(0, lambda: finish(f"表演故事 · 连接：{exc}", False))
                    return
                up = [k for k in keys if loads.get(k) is not None]
                if not up:
                    kind = "tela" if _cfg_prefs.is_tela(backend) else "ComfyUI"
                    dlg.after(0, lambda: finish(f"表演故事 · 连接：{kind} 的机器都连不上，没有提交。", False))
                    return
                st("表演故事 · 连接：用 " + "、".join(_mmd_link.server_label(k) for k in up))
                table = LinkTable()
                labels = {}
                gate = {"n": 0, "closed": False}
                lock = threading.Lock()
                imp_q = []
                imp_busy = {"v": False}
                notes = []

                def maybe_finish() -> None:
                    with lock:
                        if gate["n"] or not gate["closed"]:
                            return
                    ok_n = state["ok"]
                    body = "\n".join(notes)
                    finish(
                        f"表演故事 · 连接：{ok_n} 场已导入。"
                        + ("没做完的场没有导入，已经导入的留着。" if ok_n != len(notes) or not notes else "")
                        + (("\n" + body) if body else ""),
                        bool(notes) and ok_n == len(notes),
                    )

                def pump() -> None:
                    if imp_busy["v"] or not imp_q:
                        return
                    imp_busy["v"] = True
                    scene, path, label = imp_q.pop(0)
                    try:
                        pvar.set(f"{label}：段都齐了，正在导入并配上原来的音频…")
                    except tk.TclError:
                        pass

                    def imported(ok, why="") -> None:
                        if ok:
                            state["ok"] += 1
                            state["files"].append(path)
                            notes.append(f"{label}：已导入")
                            done = episode.get("mark_done") if isinstance(episode, dict) else None
                            if callable(done):
                                try:
                                    done(scene)
                                except Exception as exc:  # noqa: BLE001
                                    print(f"⚠️ 批处理勾选没有取消：{exc}")
                        else:
                            notes.append(f"{label}：导入失败（{why}）")
                            print(f"⚠️ {label}：视频拼好了，导入失败：{why}")
                        imp_busy["v"] = False
                        with lock:
                            gate["n"] -= 1
                        pump()
                        maybe_finish()

                    try:
                        episode["import"](scene, path, lambda ok, why="": dlg.after(0, lambda: imported(ok, why)))
                    except Exception as exc:  # noqa: BLE001
                        imported(False, str(exc))

                def on_scene(scene, path, error) -> None:
                    with lock:
                        gate["n"] += 1

                    def ui() -> None:
                        label = labels.get(id(scene), "这一场")
                        if error or not path:
                            notes.append(f"{label}：没有导入（{error or '没有拼上'}）")
                            st(f"{label}：没有导入。{error or '没有拼上'}")
                            with lock:
                                gate["n"] -= 1
                            maybe_finish()
                            return
                        imp_q.append((scene, path, label))
                        pump()

                    try:
                        dlg.after(0, ui)
                    except tk.TclError:
                        with lock:
                            gate["n"] -= 1

                def generate(p, imgs, ex, server, status):
                    return episode["generate"](p, imgs, ex, server, status)

                crew = start_link_workers(table, up, generate, on_scene, st)
                pending = []
                owner = None
                cursor = 0
                machine_n = len(up)

                def _stop() -> bool:
                    return bool(state["stop"])

                def _hold(msg: str) -> bool:
                    if table.inflight() >= machine_n:
                        st(msg)
                    return table.wait_free(machine_n, _stop)

                while True:
                    if _stop():
                        st("已停止：还没提交的段不再交。已经在做的段会做完。")
                        break
                    if owner is not None and owner.get("failed"):
                        pending.clear()
                        owner = None
                        continue
                    if not pending:
                        if owner is not None:
                            table.seal_scene(owner)
                            owner = None
                        while cursor < len(todo) and not is_marked(todo[cursor]):
                            st(f"第{k_no + cursor}场：没有勾选，跳过")
                            cursor += 1
                        if cursor >= len(todo):
                            break
                        if not _hold("两台都在生成，等一台做完再准备下一场、提交下一段。"):
                            st("已停止：还没提交的段不再交。已经在做的段会做完。")
                            break
                        i = cursor
                        sc = todo[i]
                        cursor += 1
                        label = f"第{k_no + i}场"
                        try:
                            episode["select"](sc)
                        except Exception as exc:  # noqa: BLE001
                            st(f"{label}：切换场景失败（{exc}），这一场跳过")
                            continue
                        # Strata 精简是后台做的，on_go 先返回。必须等这一场的 deliver 写进自己的盒子。
                        # 盒子要绑在参数上：迟到的结果如果去写循环里的同一个名字，会写进下一场，隔一场就丢一场。
                        caught = {}

                        def deliver(final_prompt, images, extra, _box=caught, _sc=sc, _label=label, _i=i) -> None:
                            try:
                                _box["parts"] = link_parts(final_prompt, images, extra)
                            except Exception as exc:  # noqa: BLE001
                                _box["err"] = str(exc)
                                return
                            labels[id(_sc)] = _label
                            _box["label"] = _label
                            _box["scene"] = _sc
                            _box["i"] = _i
                            _box["ok"] = True

                        _episode_state["started"] = False
                        try:
                            on_go(backend, "", deliver=deliver, quiet=True)
                        except Exception as exc:  # noqa: BLE001
                            st(f"{label}：提示词出错（{exc}），这一场跳过")
                            continue
                        if _episode_state.get("started") and not caught.get("ok") and not caught.get("err"):
                            st(f"{label}：等 Strata 把这一场的提示词做完，再提交。")
                            _deadline = _time_wait.time() + 300
                            while not caught.get("ok") and not caught.get("err"):
                                if _stop() or _time_wait.time() > _deadline:
                                    break
                                _time_wait.sleep(0.05)
                        parts = caught.get("parts") or []
                        if not caught.get("ok") or not parts:
                            st(f"{label}：{caught.get('err') or '提示词没有做出来'}，这一场跳过")
                            continue
                        owner = table.open_scene(caught["i"], caught["label"], caught["scene"])
                        pending = list(parts)
                        st(f"{caught['label']}：共 {len(pending)} 段。一次只交给空着的机器，两台都在做就等。")
                    if owner is not None and owner.get("failed"):
                        pending.clear()
                        owner = None
                        continue
                    if not _hold("两台都在生成，等一台做完再提交下一段。"):
                        st("已停止：还没提交的段不再交。已经在做的段会做完。")
                        break
                    if owner is None or owner.get("failed"):
                        pending.clear()
                        owner = None
                        continue
                    part = pending.pop(0)
                    if table.push_hop(owner, part):
                        st(f"{owner['label']} 第{part['index']}段已提交。两台都占着时不再交下一段。")
                        st(table.text())
                if owner is not None and not pending and not owner.get("failed"):
                    table.seal_scene(owner)
                table.close()
                crew.join()

                def closed() -> None:
                    with lock:
                        gate["closed"] = True
                    maybe_finish()

                try:
                    dlg.after(0, closed)
                except tk.TclError:
                    closed()

            threading.Thread(target=prep, daemon=True).start()

        def _run_story_chain_parallel() -> None:
            """分节：拆开的每一场是表上的一行。一台机器领一场，做完就领下一场，谁先做完谁先导入。"""
            import threading
            import time as _time_wait

            from utility import minimax_dual as _mmd_chain
            from utility.story_link import ChainTable, start_chain_workers

            def st(msg) -> None:
                print("🎬 " + str(msg))

                def ui() -> None:
                    try:
                        pvar.set(str(msg)[:800])
                    except tk.TclError:
                        pass

                try:
                    dlg.after(0, ui)
                except tk.TclError:
                    pass

            def prep() -> None:
                try:
                    keys = _mmd_chain.dual_servers(backend)
                    loads = _mmd_chain.probe_servers(keys)
                except Exception as exc:  # noqa: BLE001
                    dlg.after(0, lambda: finish(f"表演故事 · 分节：{exc}", False))
                    return
                up = [k for k in keys if loads.get(k) is not None]
                if not up:
                    kind = "tela" if _cfg_prefs.is_tela(backend) else "ComfyUI"
                    dlg.after(0, lambda: finish(f"表演故事 · 分节：{kind} 的机器都连不上，没有提交。", False))
                    return
                st("表演故事 · 分节：用 " + "、".join(_mmd_chain.server_label(k) for k in up))
                table = ChainTable()
                gate = {"n": 0, "closed": False}
                lock = threading.Lock()
                imp_q = []
                imp_busy = {"v": False}
                notes = []
                machine_n = len(up)

                def maybe_finish() -> None:
                    with lock:
                        if gate["n"] or not gate["closed"]:
                            return
                    ok_n = state["ok"]
                    body = "\n".join(notes)
                    finish(
                        f"表演故事 · 分节：{ok_n} 场已导入。"
                        + ("没做成的场没有导入，已经导入的留着。" if ok_n != len(notes) or not notes else "")
                        + (("\n" + body) if body else ""),
                        bool(notes) and ok_n == len(notes),
                    )

                def pump() -> None:
                    if imp_busy["v"] or not imp_q:
                        return
                    imp_busy["v"] = True
                    scene, path, label, origin = imp_q.pop(0)
                    try:
                        pvar.set(f"{label}：视频好了，正在导入…")
                    except tk.TclError:
                        pass

                    def imported(ok, why="") -> None:
                        if ok:
                            state["ok"] += 1
                            state["files"].append(path)
                            notes.append(f"{label}：已导入")
                            keep = episode.get("keep_story")
                            if callable(keep) and origin is not None:
                                try:
                                    keep(origin)
                                except Exception as exc:  # noqa: BLE001
                                    print(f"⚠️ 分节完成标记没记下：{exc}")
                            done = episode.get("mark_done") if isinstance(episode, dict) else None
                            if callable(done):
                                try:
                                    done(scene)
                                except Exception as exc:  # noqa: BLE001
                                    print(f"⚠️ 批处理勾选没有取消：{exc}")
                        else:
                            notes.append(f"{label}：导入失败（{why}）")
                            print(f"⚠️ {label}：视频做好了，导入失败：{why}")
                        imp_busy["v"] = False
                        with lock:
                            gate["n"] -= 1
                        pump()
                        maybe_finish()

                    try:
                        episode["import"](scene, path, lambda ok, why="": dlg.after(0, lambda: imported(ok, why)))
                    except Exception as exc:  # noqa: BLE001
                        imported(False, str(exc))

                def on_row(row, path, error) -> None:
                    with lock:
                        gate["n"] += 1

                    def ui() -> None:
                        label = row.get("label") or "这一场"
                        if error or not path:
                            notes.append(f"{label}：没有导入（{error or '没有视频'}）")
                            st(f"{label}：没有导入。{error or '没有视频'}")
                            with lock:
                                gate["n"] -= 1
                            maybe_finish()
                            return
                        imp_q.append((row.get("scene"), path, label, row.get("origin")))
                        pump()

                    try:
                        dlg.after(0, ui)
                    except tk.TclError:
                        with lock:
                            gate["n"] -= 1

                def generate(p, imgs, ex, server, status):
                    return episode["generate"](p, imgs, ex, server, status)

                crew = start_chain_workers(table, up, generate, on_row, st)

                def _stop() -> bool:
                    return bool(state["stop"])

                def _hold(msg: str) -> bool:
                    if table.inflight() >= machine_n:
                        st(msg)
                    return table.wait_free(machine_n, _stop)

                def _section_label(origin_label, sc) -> str:
                    try:
                        part = int(sc.get("story_part") or 1)
                        total = int(sc.get("story_parts") or 1)
                    except (TypeError, ValueError):
                        part, total = 1, 1
                    if total >= 2:
                        return f"{origin_label} 第{part}/{total}节"
                    return origin_label

                def _prompt_for(sc, label):
                    caught = {}

                    def deliver(final_prompt, images, extra, _box=caught) -> None:
                        _box["prompt"] = final_prompt
                        _box["images"] = list(images or [])
                        _box["extra"] = dict(extra or {})
                        _box["ok"] = True

                    _episode_state["started"] = False
                    try:
                        on_go(backend, "", deliver=deliver, quiet=True)
                    except Exception as exc:  # noqa: BLE001
                        return str(exc)
                    if _episode_state.get("started") and not caught.get("ok"):
                        st(f"{label}：等 Strata 把这一场的提示词做完，再提交。")
                        deadline = _time_wait.time() + 300
                        while not caught.get("ok") and not caught.get("err"):
                            if _stop() or _time_wait.time() > deadline:
                                break
                            _time_wait.sleep(0.05)
                    if not caught.get("ok"):
                        return caught.get("err") or "提示词没有做出来"
                    return caught

                cursor = 0
                while cursor < len(todo):
                    if _stop():
                        st("已停止：还没提交的场不再交。已经在做的场会做完。")
                        break
                    if not single and not is_marked(todo[cursor]):
                        st(f"第{k_no + cursor}场：没有勾选，跳过")
                        cursor += 1
                        continue
                    if not _hold("两台都在生成，等一台做完再准备下一场。"):
                        st("已停止：还没提交的场不再交。已经在做的场会做完。")
                        break
                    i = cursor
                    origin = todo[i]
                    cursor += 1
                    origin_label = f"第{k_no + i}场" if not single else "这一场"
                    try:
                        episode["select"](origin)
                    except Exception as exc:  # noqa: BLE001
                        st(f"{origin_label}：切换场景失败（{exc}），这一场跳过")
                        continue
                    built = _prompt_for(origin, origin_label)
                    if isinstance(built, str):
                        st(f"{origin_label}：{built}，这一场跳过")
                        continue
                    group_fn = episode.get("story_group")
                    group = []
                    if callable(group_fn):
                        try:
                            group = [s for s in (group_fn(origin) or []) if isinstance(s, dict)]
                        except Exception as exc:  # noqa: BLE001
                            print(f"⚠️ 分节没对上：{exc}")
                    if origin not in group:
                        group = [origin, *[s for s in group if s is not origin]]
                    st(f"{origin_label}：拆成 {len(group)} 场，写进表里。一台领一场。")
                    pending = list(group)
                    first = pending.pop(0)
                    table.push({
                        "label": _section_label(origin_label, first),
                        "scene": first,
                        "origin": origin,
                        "prompt": built["prompt"],
                        "images": built["images"],
                        "extra": built["extra"],
                    })
                    st(table.text())
                    while pending:
                        if _stop():
                            st("已停止：还没提交的场不再交。已经在做的场会做完。")
                            pending.clear()
                            break
                        if not _hold("两台都在生成，等一台做完再提交下一场。"):
                            st("已停止：还没提交的场不再交。已经在做的场会做完。")
                            pending.clear()
                            break
                        nxt = pending.pop(0)
                        nxt_label = _section_label(origin_label, nxt)
                        try:
                            episode["select"](nxt)
                        except Exception as exc:  # noqa: BLE001
                            st(f"{nxt_label}：切换场景失败（{exc}），这一场跳过")
                            continue
                        built_n = _prompt_for(nxt, nxt_label)
                        if isinstance(built_n, str):
                            st(f"{nxt_label}：{built_n}，这一场跳过")
                            continue
                        table.push({
                            "label": nxt_label,
                            "scene": nxt,
                            "origin": origin,
                            "prompt": built_n["prompt"],
                            "images": built_n["images"],
                            "extra": built_n["extra"],
                        })
                        st(f"{nxt_label}已提交。两台都占着时不再交下一场。")
                        st(table.text())
                table.close()
                crew.join()

                def closed() -> None:
                    with lock:
                        gate["closed"] = True
                    maybe_finish()

                try:
                    dlg.after(0, closed)
                except tk.TclError:
                    closed()

            threading.Thread(target=prep, daemon=True).start()

        _ep_kind = config_prompt.normalize_video_kind(selected(video_kind_var), selected(audio_mode_var))
        _ep_asus = bool(
            _cfg_prefs.is_minimax(backend)
            and _cfg_prefs.normalize_video_model(selected(video_model_var), video_kind=_ep_kind) in ("ltx", "longcat", "infinitetalk", "infinitetalk_4")
        )  # t509u: LTX / LongCat 一场一次生成，不走 MiniMax 的连接 / 分节并行
        _link_episode = _dual and _ep_kind == "story_link" and not _ep_asus
        _chain_parallel = (
            _cfg_prefs.is_minimax(backend)
            and _ep_kind == "story_chain"
            and callable(episode.get("generate"))
            and not _ep_asus
        )
        if _link_episode:
            _run_story_link_episode()
            return
        if _chain_parallel:
            _run_story_chain_parallel()
            return
        if _dual:
            run_dual()
            return
        run(0)

    if isinstance(episode, dict) and callable(open_manual):
        ep_btn = big_submit_button(dlg, submit_col, on_episode_submit, text="全集提交")
        ep_btn.pack(side=tk.TOP, fill=tk.X, pady=(6, 0))
    audio_note = ttk.Label(
        advanced,
        text="只有说话动作导入时留下新视频自己的声音。其余类型都不要生成视频里的声音，用这一场原来的音频换掉，并把画面伸缩到这段音频的长度。"
        "说话动作永远只生成一节，不拆开。讲话比所选秒数长，就说快一点，回来再放慢。"
        "说话动作、故事表演选死 15 秒、10 秒或 5 秒，没有自动。"
        "配说话唱歌只用自动（LTX-2.5 最长 30 秒，超 30 秒等分两半）。其余类型统一选「最长15秒」或「最长10秒」作为上限，实际时长仍自动计算（不够上限按实际长度生成）。"
        "配说话唱歌时嘴巴跟着说话或唱歌的人声。配背景时嘴巴不动，没有对口型，只有动作。音乐也是背景声音。"
        "图不手选。程序看预览：Clip 一定有，再看 Frame 1、Frame 2、Clip Last。有 Clip Last 就用它。没有尾帧时，尾帧用首帧，首帧和尾帧相同。"
        "配背景、故事表演分成几段只看有几张图，音频按段数等分，不往后续生。首帧和尾帧是一段。有 Frame 1 就是两段。再有 Frame 2 就是三段。有 Frame 2 却没有 Frame 1，就把 Frame 2 当作 Frame 1。"
        "配说话唱歌走 asus-ai（192.168.1.185）ComfyUI LTX-2.5 生成 1080p。一段最长 30 秒，超过 30 秒自动等分为两半（超 60 秒按 30 秒上限等分多段），上一段尾帧往前退 2–3 帧挑最清晰的图作下一段首帧，按精确时间点接起并混回原音频。"
        "配背景一段最长 tela 15.08 秒、ComfyUI 11.54 秒。等分后仍超过最长，就按最长生成，回来再把每一段缩回这一段原来的音频。几段接起来，长度跟原来的音频一样。"
        "故事表演每一段演对应的那一节。生成时画面只在这一段的两张图之间慢慢变，最后落在尾帧，不切到别的镜头。"
        "有一节没生成成功就不导入，拆开的几场退回原来那一场，原来的视频和音频都还原。"
        "一次不拆场。连接也不拆场，拼好后丢掉生成的声音，再灌回原来的声音。"
        "死秒数里的 5 秒是 5.17 秒（124 帧）。Grok / Gemini 仍是 6 / 10 / 15 秒。"
        + ("" if _has_audio else "这一场没有音频，配说话唱歌不可用。"),
        foreground="#b05a00", wraplength=900, justify=tk.LEFT,
    )
    # t334u: 场景音频说明占满整行（跟着对话框宽度折行），两三行就完，不再窄窄一条很高
    audio_note.pack(anchor=tk.W, fill=tk.X, pady=(0, 6), before=lower)
    audio_note.bind(
        "<Configure>",
        lambda e: audio_note.configure(wraplength=max(300, e.width - 4)) if abs(int(audio_note.cget("wraplength")) - (e.width - 4)) > 2 else None,
    )
    dlg.protocol("WM_DELETE_WINDOW", close)
    frame_var.trace_add("write", refresh_choices)
    text_var.trace_add("write", refresh_choices)
    narrative_var.trace_add("write", refresh_choices)
    actor_var.trace_add("write", refresh_choices)
    refresh_choices()
    # t163u: 每个单选 / 勾选一改就记到项目 video_prompt（下次、换场景打开都保持）
    for _v in (duration_var, mm_fixed_var, text_var, visual_var, speaking_var, story_var, actor_var, override_var, frame_var, bg_var,
               evolve_var, camera_var, cut_var, fyi_include_var, bg_include_var, backend_var, audio_mode_var, polish_var,
               develop_var, model_choice_var, enhance_on_var):
        _v.trace_add("write", lambda *_a: remember())
    # t203u: 注意 / FYI 文字一改就记（原来只在关窗 / 提交时记）。首帧、尾帧不再手选。
    dlg.bind("<KeyRelease>", lambda _e: dlg.after_idle(remember), add="+")
    near = anchor if anchor is not None else parent
    _place_popup_near(dlg, near, below=True)
