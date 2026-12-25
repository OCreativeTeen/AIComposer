"""图片修改：项目画风、图片内容、说明文字和 FYI。"""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import messagebox, ttk

import config_prompt
import project_manager
from gui.video_prompt_dialog import _place_popup_near
from gui.prompt_fyi import clean_fyi_history, pack_fyi_note, prepend_fyi
from utility.scene_batch import is_marked


def _batch_scene_label(scene: dict, jobs: list, skipped: list, k_no: int) -> str:
    no = k_no + len(jobs) + len(skipped)
    return f"第{no}场" if k_no else str(scene.get("id") or no)


def _marked_for_batch(scene: dict, jobs: list, skipped: list, k_no: int) -> str:
    """没勾选批处理的场记进 skipped，返回空。勾着的返回场标签。"""
    label = _batch_scene_label(scene, jobs, skipped, k_no)
    if not is_marked(scene):
        skipped.append(f"{label}：没有勾选，跳过")
        return ""
    return label


PICTURE_CONTENT_CHOICES = (
    ("keep", "保持原图内容（只改画风）"),
    ("far", "主人公移到远端"),
    ("near", "主人公移到近端"),
    ("left", "主人公移到左边"),
    ("right", "主人公移到右边"),
    ("out", "主人公移出画面"),
)
PICTURE_LIGHT_CHOICES = (
    ("none", "不改"),
    ("day", "画面移到白天"),
    ("night", "画面移到晚上"),
    ("dusk", "画面移到傍晚"),
    ("dawn", "画面移到清晨"),
)
PICTURE_CAMERA_CHOICES = (
    ("none", "不改"),
    ("cam_left", "镜头在左边"),
    ("cam_right", "镜头在右边"),
    ("cam_top", "镜头在上面"),
    ("wide", "广角"),
    ("close", "特写"),
)
_DEFAULT_CHOICE = {
    "content_mode": "keep", "light": "none", "camera": "none", "text": "keep", "backend": "qn",
    "background_proc": "none",
}
PICTURE_BACKGROUND_CHOICES = (
    ("none", "不做"),
    ("clip_last", "用 Clip Last 的背景"),
    ("zero_first", "用 Zero 首帧的背景"),
    ("zero_last", "用 Zero 尾帧的背景"),
)


# t415u: 图片修改窗口里直接选生图后端。ComfyUI 后端都在 ASUS2060（config.COMFYUI_QN_URL / COMFYUI_SEEDVR2_URL，
# 和「提高分辨率」「尾帧增强」同一台），用 config_prompt.build_comfy_* 的短英文提示 + 反向提示；Grok / Gemini 走网页，要选 Chrome 账户。
# 2026-12-08: 原来的 QN（2509）/ MOSS 换成三个：Qwen 2511 改图 / SeedVR2 增强修复 / 先 Qwen 改图再 SeedVR2。
# 记过 "moss" 的项目读出来是 SeedVR2。
PICTURE_EDIT_BACKENDS = (
    ("qn", "Qwen（Qwen 2511 按提示改图）"),
    ("seedvr2", "SeedVR2（增强修复）"),
    ("qn_seedvr2", "Qwen + SeedVR2（先改图再增强修复）"),
    ("grok", "Grok"),
    ("gemini", "Gemini"),
)
DEFAULT_PICTURE_EDIT_BACKEND = "qn"
COMFY_PICTURE_BACKENDS = ("qn", "seedvr2", "qn_seedvr2")


def picture_edit_backend(value) -> str:
    """t415u: 记下的后端 → 合法值；认不出用默认 QN。2026-12-08: 旧的 moss → seedvr2。"""
    aliases = {"moss": "seedvr2", "seedvr": "seedvr2", "qwen": "qn",
               "qn+seedvr2": "qn_seedvr2", "qwen+seedvr2": "qn_seedvr2", "qwen_seedvr2": "qn_seedvr2"}
    b = str(value or "").strip().lower().replace(" ", "")
    b = aliases.get(b, b)
    return b if b in {k for k, _t in PICTURE_EDIT_BACKENDS} else DEFAULT_PICTURE_EDIT_BACKEND


def _clean_choice(saved) -> dict:
    choice = dict(_DEFAULT_CHOICE)
    if not isinstance(saved, dict):
        return choice
    if saved.get("text") in {k for k, _ in config_prompt.PICTURE_FLOW_TEXT_CHOICES}:
        choice["text"] = saved["text"]
    elif saved.get("text") == "remove":
        choice["text"] = "express"
    mode = saved.get("content_mode")
    if mode in {k for k, _ in PICTURE_CONTENT_CHOICES}:
        choice["content_mode"] = mode
    light = saved.get("light")
    if light in {k for k, _ in PICTURE_LIGHT_CHOICES}:
        choice["light"] = light
    camera = saved.get("camera")
    if camera in {k for k, _ in PICTURE_CAMERA_CHOICES}:
        choice["camera"] = camera
    from utility.scene_image_slots import IMAGE_CHOICE_KEYS

    if saved.get("image") in IMAGE_CHOICE_KEYS or saved.get("image") == "none":
        choice["image"] = saved["image"]
    choice["fyi_history"] = clean_fyi_history(saved)
    choice["backend"] = picture_edit_backend(saved.get("backend"))
    choice["background"] = bool(saved.get("background", True))
    from utility.background_replace import normalize_background_mode

    choice["background_proc"] = normalize_background_mode(saved.get("background_proc"))
    for key in ("use_visual", "use_speak_action", "use_actor"):
        choice[key] = bool(saved.get(key))
    return choice


def _project_video_size() -> str:
    """项目的画面比例："1920x1080" 或 "1080x1920"（项目宽高 → story_video_size → 上次选择）。"""
    cfg = project_manager.PROJECT_CONFIG if isinstance(project_manager.PROJECT_CONFIG, dict) else {}
    try:
        w, h = int(cfg.get("video_width")), int(cfg.get("video_height"))
        if w > 0 and h > 0:
            return "1920x1080" if w >= h else "1080x1920"
    except (TypeError, ValueError):
        pass
    if cfg.get("story_video_size") in ("1920x1080", "1080x1920"):
        return cfg["story_video_size"]
    return project_manager.video_size_key()


PICTURE_SUBMIT_PREF = "picture_submit_choice"


def ask_llm_and_account(parent, pref_key: str = PICTURE_SUBMIT_PREF, title: str = "提交", extra_backends=(),
                        fixed_backend=None):
    """t129u: 小窗口选 LLM（Grok / Gemini）和 Chrome 账户。返回 (backend, account) 或 None（取消 / Esc）。
    t133u: 图片 / 视频共用；``pref_key`` 分开记上次的选择。
    t152u: ``extra_backends``（如视频的 ("minimax", "MiniMax（ComfyUI）")）不用浏览器：选中时账户灰掉，返回 (backend, "")。
    t161u: ``fixed_backend``（"grok" / "gemini"）：后端已在外面选好，只选账户（不显示 LLM 一行）。"""
    import config
    from utility import chrome_account

    try:
        last = dict(config.load_yt_tools_prefs().get(pref_key) or {})
    except Exception:  # noqa: BLE001
        last = {}
    box = tk.Toplevel(parent)
    box.title(title)
    box.transient(parent)
    box.resizable(False, False)
    no_account = {v for v, _t in extra_backends}
    valid = ("grok", "gemini") + tuple(no_account)
    llm_var = tk.StringVar(master=box, value=last.get("llm") if last.get("llm") in valid else "grok")
    if fixed_backend:
        llm_var.set(fixed_backend)
    acct_var = tk.StringVar(master=box, value=chrome_account.normalize(last.get("account") or ""))
    frm = ttk.Frame(box, padding=14)
    frm.pack(fill=tk.BOTH, expand=True)
    if not fixed_backend:
        row1 = ttk.LabelFrame(frm, text="LLM", padding=(8, 4))
        row1.pack(fill=tk.X)
        for v, t in (("grok", "Grok"), ("gemini", "Gemini")) + tuple(extra_backends):
            ttk.Radiobutton(row1, text=t, value=v, variable=llm_var).pack(side=tk.LEFT, padx=(0, 12))
    row2 = ttk.LabelFrame(frm, text="账户（Chrome 用户）", padding=(8, 4))
    row2.pack(fill=tk.X, pady=(0 if fixed_backend else 8, 0))
    acct_radios = []
    for v, t in chrome_account.ACCOUNTS:
        ok = bool(chrome_account.profile_dir(v))
        rb = ttk.Radiobutton(row2, text=t + ("" if ok else "（还没建）"), value=v, variable=acct_var)
        rb.pack(anchor=tk.W)
        acct_radios.append(rb)
    res = {"v": None}

    def _sync_account(*_a):
        flag = ["disabled"] if llm_var.get() in no_account else ["!disabled"]
        for rb in acct_radios:
            rb.state(flag)

    llm_var.trace_add("write", _sync_account)
    _sync_account()

    def go(_e=None):
        if llm_var.get() in no_account:
            res["v"] = (llm_var.get(), "")
            try:
                config.save_yt_tools_prefs({pref_key: {"llm": llm_var.get(), "account": acct_var.get()}})
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ 提交选择没有记下：{exc}")
            box.destroy()
            return
        acct = acct_var.get()
        if not chrome_account.profile_dir(acct):
            messagebox.showwarning("提交", chrome_account.missing_profile_message(acct), parent=box)
            return
        res["v"] = (llm_var.get(), acct)
        try:
            config.save_yt_tools_prefs({pref_key: {"llm": llm_var.get(), "account": acct}})
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 提交选择没有记下：{exc}")
        box.destroy()

    btns = ttk.Frame(frm)
    btns.pack(fill=tk.X, pady=(12, 0))
    ok_btn = ttk.Button(btns, text="提交", command=go, default="active")
    ok_btn.pack(side=tk.RIGHT)
    ttk.Button(btns, text="取消", command=box.destroy).pack(side=tk.RIGHT, padx=(0, 8))
    box.bind("<Return>", go)
    box.bind("<Escape>", lambda _e: box.destroy())
    box.update_idletasks()
    try:
        x = parent.winfo_rootx() + (parent.winfo_width() - box.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - box.winfo_height()) // 2
        box.geometry(f"+{max(0, x)}+{max(0, y)}")
    except tk.TclError:
        pass
    ok_btn.focus_set()
    box.grab_set()
    parent.wait_window(box)
    return res["v"]


PICTURE_EDIT_MODES = (
    ("modify", "修改图片",
     "套用项目画风，可保持原图内容，或按场景人物和肖像调整。"),
    ("beats", "找帧",
     "先把讲话收成三节故事，写进故事栏。再生成落脚点（Clip Last）、Frame 1、Frame 2。"),
    ("cover", "从封面提取",
     "把现在的图当封面，从里面取出这一场的画面。不加字，不改画风。"),
    ("upscale", "提高分辨率",
     "按原图比例提高到 1920 级（长边 1920，16:9 = 1920x1080），只加清晰度和细节；构图、内容、文字、画风都不改。"),
)

BEAT_FRAME_BACKENDS = (
    ("grok", "Grok"),
    ("qn", "本机 ComfyUI（Qwen 改图）"),
    ("gemini", "Gemini"),
)
BEAT_FRAMES_PREF = "beat_frames_backend"


def ask_picture_edit_mode(parent, anchor=None, *, initial: str = "modify", step_no: int = 0):
    """图片修改第一步：选类型。返回 "modify" / "beats" / "cover" / "upscale"，取消返回 None。
    「提取人物肖像」在双击人物窗的「提取肖像」（只提取这一位）。"""
    box = tk.Toplevel(parent)
    box.title("图片修改 · 选类型")
    box.transient(parent)
    box.resizable(False, False)
    frm = ttk.Frame(box, padding=14)
    frm.pack(fill=tk.BOTH, expand=True)
    valid = {k for k, _t, _d in PICTURE_EDIT_MODES}
    if initial not in valid or (initial == "cover" and step_no <= 0):
        initial = "modify"
    var = tk.StringVar(master=box, value=initial)
    for key, title, desc in PICTURE_EDIT_MODES:
        if key == "cover" and step_no > 0:
            title = f"{title}（第 {step_no} 步）"
        rb = ttk.Radiobutton(frm, text=title, value=key, variable=var)
        rb.pack(anchor=tk.W, pady=(6, 0))
        note = desc if not (key == "cover" and step_no <= 0) else "这一场没有步骤号（第 N 步），用不了。"
        if key == "upscale":
            from utility.comfy_image_health import seedvr2_ready

            if not seedvr2_ready():
                note = "启动自检时 SeedVR2 不可用，提高分辨率先不做。"
                rb.state(["disabled"])
                if var.get() == "upscale":
                    var.set("modify")
        ttk.Label(frm, text=note, foreground="#666", wraplength=520, justify=tk.LEFT).pack(anchor=tk.W, padx=(22, 0))
        if key == "cover" and step_no <= 0:
            rb.state(["disabled"])
    res = {"v": None}

    def go(_e=None):
        res["v"] = var.get()
        box.destroy()

    btns = ttk.Frame(frm)
    btns.pack(fill=tk.X, pady=(12, 0))
    ok_btn = ttk.Button(btns, text="下一步", command=go, default="active")
    ok_btn.pack(side=tk.RIGHT)
    ttk.Button(btns, text="取消", command=box.destroy).pack(side=tk.RIGHT, padx=(0, 8))
    box.bind("<Return>", go)
    box.bind("<Escape>", lambda _e: box.destroy())
    try:
        _place_popup_near(box, anchor if anchor is not None else parent, below=True)
    except Exception:  # noqa: BLE001
        pass
    ok_btn.focus_set()
    box.grab_set()
    parent.wait_window(box)
    return res["v"]


def open_picture_prompt_dialog(
    parent,
    anchor,
    *,
    get_scene,
    get_style,
    get_scene_style=None,
    get_place=None,
    open_manual=None,
    saved_choice=None,
    save_choice=None,
    actor_avatar_dir: str = "",
    batch_scenes=None,
    run_batch=None,
    get_step_no=None,
    get_project_cover=None,
    get_project_covers=None,
    mode=None,
    run_beats=None,
    get_selected_slot=None,
    save_story=None,
    run_background=None,
) -> None:
    """选内容模式并套用项目画风。全集提交使用每场自己的图片和演员。"""
    step_no = 0
    if callable(get_step_no):
        try:
            step_no = int(get_step_no() or 0)
        except (TypeError, ValueError):
            step_no = 0
    if mode is None:  # t216u: 第一步选类型，第二步才是这个窗口
        prev = (saved_choice or {}).get("mode") if isinstance(saved_choice, dict) else None
        mode = ask_picture_edit_mode(parent, anchor, initial=prev or "modify", step_no=step_no)
        if mode is None:
            return
    if mode in ("cast", "portrait") or (mode == "cover" and step_no <= 0):  # t461u: 旧的 portrait 选择改回修改图片
        mode = "modify"
    if mode == "beats":
        open_beat_frames_dialog(
            parent, anchor, get_scene=get_scene, batch_scenes=batch_scenes, run_beats=run_beats,
            get_style=get_style, actor_avatar_dir=actor_avatar_dir, save_story=save_story,
        )
        return
    dlg = tk.Toplevel(parent)
    dlg.title("图片修改 · " + dict((k, t) for k, t, _d in PICTURE_EDIT_MODES).get(mode, ""))
    dlg.transient(parent)
    dlg.resizable(False, False)
    dlg.withdraw()

    last = _clean_choice(saved_choice)

    main = ttk.Frame(dlg, padding=10)
    main.pack(fill=tk.BOTH, expand=True)
    hint = ttk.Label(main, wraplength=760, justify=tk.LEFT)
    hint.pack(anchor=tk.W)
    groups = ttk.Frame(main)
    groups.pack(anchor=tk.W, pady=(8, 8))
    background_proc_var = tk.StringVar(value=last.get("background_proc") or "none")
    background_proc_box = ttk.LabelFrame(groups, text="背景处理", padding=(8, 4))
    if mode == "modify":
        background_proc_box.pack(side=tk.LEFT, anchor=tk.N, padx=(0, 8))
        for value, label in PICTURE_BACKGROUND_CHOICES:
            ttk.Radiobutton(
                background_proc_box, text=label, value=value, variable=background_proc_var,
            ).pack(anchor=tk.W)
    bottom = ttk.Frame(main)
    bottom.pack(fill=tk.X)

    text_var = tk.StringVar(value=last["text"])
    content_var = tk.StringVar(value=last["content_mode"])
    light_var = tk.StringVar(value=last.get("light") or "none")
    camera_var = tk.StringVar(value=last.get("camera") or "none")
    backend_var = tk.StringVar(value=picture_edit_backend(last.get("backend")))

    content_box = ttk.LabelFrame(groups, text="图片内容", padding=(8, 4))
    content_box.pack(side=tk.LEFT, anchor=tk.N, padx=(0, 8))
    for value, label in PICTURE_CONTENT_CHOICES:
        ttk.Radiobutton(content_box, text=label, value=value, variable=content_var).pack(anchor=tk.W)
    light_box = ttk.LabelFrame(groups, text="光线", padding=(8, 4))
    light_box.pack(side=tk.LEFT, anchor=tk.N, padx=(0, 8))
    for value, label in PICTURE_LIGHT_CHOICES:
        ttk.Radiobutton(light_box, text=label, value=value, variable=light_var).pack(anchor=tk.W)
    camera_box = ttk.LabelFrame(groups, text="镜头", padding=(8, 4))
    camera_box.pack(side=tk.LEFT, anchor=tk.N, padx=(0, 8))
    for value, label in PICTURE_CAMERA_CHOICES:
        ttk.Radiobutton(camera_box, text=label, value=value, variable=camera_var).pack(anchor=tk.W)

    text_box = ttk.LabelFrame(groups, text="说明文字", padding=(8, 4))
    text_box.pack(side=tk.LEFT, anchor=tk.N)
    for value, label in config_prompt.PICTURE_FLOW_TEXT_CHOICES:
        ttk.Radiobutton(text_box, text=label, value=value, variable=text_var).pack(anchor=tk.W)

    scene_box = ttk.LabelFrame(groups, text="本场内容", padding=(8, 4))
    scene_box.pack(side=tk.LEFT, anchor=tk.N, padx=(8, 0))
    visual_var = tk.BooleanVar(value=bool(last.get("use_visual")))
    speak_var = tk.BooleanVar(value=bool(last.get("use_speak_action")))
    actor_field_var = tk.BooleanVar(value=True)
    for label, var in (
        ("场景 (visual)", visual_var),
        ("讲话动作 (speak_action)", speak_var),
    ):
        ttk.Checkbutton(scene_box, text=label, variable=var).pack(anchor=tk.W)
    ttk.Label(scene_box, text="人物").pack(anchor=tk.W, pady=(4, 0))
    from utility.actor_pick import actor_choice_rows

    _scene0 = get_scene() if callable(get_scene) else None
    _style0 = (get_style() or "").strip() if callable(get_style) else ""
    _actor_picks = actor_choice_rows(
        _scene0 if isinstance(_scene0, dict) else {}, style=_style0, avatar_dir=actor_avatar_dir,
    )
    from gui.actor_choice_box import pack_actor_checks

    def _sync_actor(*_a) -> None:
        actor_field_var.set(bool(_actor_chosen()))
        try:
            refresh()
        except NameError:
            pass

    _actor_known, _actor_chosen = pack_actor_checks(scene_box, _actor_picks, on_change=_sync_actor)
    actor_field_var.set(bool(_actor_chosen()))

    _img_box = None
    _cover_box = None
    _cover_path = ""

    def chosen_image() -> str:
        return last.get("image", "clip_image")

    def image_to_save() -> str:
        # Cover mode has no picker; keep the last saved slot key as-is.
        return last.get("image", "clip_image")

    if mode == "cover":
        from gui.clip_image_choice import pack_project_cover_preview
        from utility.scene_image_slots import list_project_cover_images, resolve_project_cover_image

        _cover_paths = []
        if callable(get_project_covers):
            try:
                _cover_paths = list(get_project_covers() or [])
            except Exception:
                _cover_paths = []
        if callable(get_project_cover):
            try:
                _cover_path = str(get_project_cover() or "").strip()
            except Exception:
                _cover_path = ""
        if not (_cover_path and os.path.isfile(_cover_path)):
            try:
                _cover_path = resolve_project_cover_image(
                    project_config=project_manager.PROJECT_CONFIG,
                )
            except Exception:
                _cover_path = _cover_path if _cover_path and os.path.isfile(_cover_path) else ""
        if _cover_path and os.path.isfile(_cover_path):
            _cover_path = os.path.abspath(_cover_path)
        else:
            _cover_path = ""
        if not _cover_paths:
            try:
                _cover_paths = list_project_cover_images(
                    project_config=project_manager.PROJECT_CONFIG,
                )
            except Exception:
                _cover_paths = []
        if _cover_path and _cover_path not in _cover_paths:
            _cover_paths = [_cover_path] + list(_cover_paths)
        _cover_box = pack_project_cover_preview(bottom, _cover_path, paths=_cover_paths)
    elif mode == "modify":
        from utility.scene_image_slots import IMAGE_CHOICE_KEYS, PREVIEW_SLOT_LABELS

        _modify_slot = ""
        if callable(get_selected_slot):
            try:
                _modify_slot = str(get_selected_slot() or "").strip()
            except Exception:
                _modify_slot = ""
        if _modify_slot not in dict(PREVIEW_SLOT_LABELS):
            _modify_slot = ""
        _modify_name = dict(PREVIEW_SLOT_LABELS).get(_modify_slot, "")
        note = ttk.LabelFrame(bottom, text="要修改的图", padding=(8, 4))
        note.pack(side=tk.LEFT, anchor=tk.S, padx=(8, 0))
        if _modify_name:
            ttk.Label(note, text=f"选中的 {_modify_name}。改完放回这一格。").pack(anchor=tk.W)
        else:
            ttk.Label(
                note, text="还没有选中。先在左边预览里单击一张图。", foreground="#b00020",
            ).pack(anchor=tk.W)

        def chosen_image() -> str:
            return _modify_slot

        def image_to_save() -> str:
            if _modify_slot in IMAGE_CHOICE_KEYS:
                return _modify_slot
            return last.get("image", "clip_image")
    else:
        from gui.clip_image_choice import pack_clip_image_choice

        def _scene_image(key: str) -> str:
            sc = get_scene() if get_scene is not None else None
            return (sc.get(key) or "") if isinstance(sc, dict) else ""

        # 提高分辨率仍在这里选图。修改图片用左边预览里已经选中的那一格。
        _img_box, chosen_image, image_to_save = pack_clip_image_choice(
            bottom, _scene_image, initial=last.get("image", "clip_image"), fallback_to_start=False,
        )

    from utility.scene_image_slots import IMAGE_CHOICE_LABELS, PREVIEW_SLOT_LABELS

    def selected_scene_image(scene) -> str:
        slot = chosen_image()
        if slot == "none":
            return ""
        path = scene.get(slot) if isinstance(scene, dict) else ""
        names = dict(PREVIEW_SLOT_LABELS)
        names.update(dict(IMAGE_CHOICE_LABELS))
        if not isinstance(path, str) or not os.path.isfile(path):
            raise ValueError(f"没有可用的{names.get(slot, '所选场景图')}")
        return os.path.abspath(path)

    # FYI / 注意: text persisted in picture_prompt; checkbox always ON on open.
    _fyi_box, get_fyi_text, fyi_include_var, get_fyi_history = pack_fyi_note(
        main, history=last.get("fyi_history", []), pady=(8, 0)
    )
    # Keep FYI above the bottom row (fields / image / submit).
    _fyi_box.pack_forget()
    _fyi_box.pack(fill=tk.X, pady=(8, 0), before=bottom)

    # 背景：地域 · 时代 · 人物（全场内容），默认勾上；放在 FYI 下面。
    region, era = ("", "")
    if get_place is not None:
        try:
            region, era = get_place()
        except (TypeError, ValueError):
            region, era = ("", "")
    from utility import story_stage as _story_stage

    stage_info = _story_stage.capture()  # t191u: 故事舞台
    from gui.prompt_fyi import pack_background_block

    _bg_box, bg_include_var = pack_background_block(
        main, region, era, "",
        style=(get_style() or "").strip(), scene_style=get_scene_style() if get_scene_style else None,
        initial=last.get("background", True),
    )
    # 下方一行：背景（左）+ 交给 LLM 的图和提交按钮（右）。
    lower = ttk.Frame(main)
    lower.pack(fill=tk.X, pady=(6, 0), before=bottom)
    _bg_box.pack_forget()
    _bg_box.pack(in_=lower, side=tk.LEFT, anchor=tk.N)
    _bg_box.lift(lower)  # 先建的控件在 lower 之下，需抬到上面才看得见
    bottom.pack_forget()
    bottom.pack(in_=lower, side=tk.LEFT, anchor=tk.N, padx=(16, 0))
    bottom.lift(lower)  # 先建的控件在 lower 之下，需抬到上面才看得见

    def current_choice() -> dict:
        return {
            "text": text_var.get(),
            "content_mode": content_var.get(),
            "light": light_var.get(),
            "camera": camera_var.get(),
            "image": image_to_save(),
            "fyi_history": get_fyi_history(),
            "background": bool(bg_include_var.get()),
            "backend": picture_edit_backend(backend_var.get()),
            "background_proc": background_proc_var.get() if mode == "modify" else "none",
            "mode": mode,
            "use_visual": bool(visual_var.get()),
            "use_speak_action": bool(speak_var.get()),
            "use_actor": bool(actor_field_var.get()),
        }

    def remember() -> None:
        if save_choice is None:
            return
        try:
            save_choice(current_choice())
        except Exception as exc:  # noqa: BLE001
            print(f"图片修改：选择没有记下：{exc}")

    def _selected_cover() -> str:
        if _cover_box is not None:
            picked = str(getattr(_cover_box, "_cover_path", "") or "").strip()
            if picked and os.path.isfile(picked):
                return os.path.abspath(picked)
        if _cover_path and os.path.isfile(_cover_path):
            return os.path.abspath(_cover_path)
        return ""

    def refresh(*_args) -> None:
        if mode == "cover":
            if _selected_cover():
                hint.config(
                    foreground="",
                    text=f"从封面提取：用项目封面取出第 {step_no} 步这一场的画面。画风不变，不加字。可以写「注意 / FYI」。",
                )
            else:
                hint.config(
                    foreground="#b00020",
                    text="从封面提取：没有可用的项目封面，无法提交。不会改用场景里选中的图或链式末帧。",
                )
            return
        if mode == "upscale":
            hint.config(
                foreground="",
                text="提高分辨率：用下面选中的场景图，按它自己的比例提高到 1920 级（长边 1920；16:9 = 1920x1080，"
                     "9:16 = 1080x1920）。只加清晰度和细节，构图、人物、文字、颜色、画风一点都不改。"
                     "可以写「注意 / FYI」（会放在提示词最前面）。回来的图再用 Lanczos 对齐到这个尺寸，写回方式同其他图片修改。",
            )
            return
        if mode == "modify" and background_proc_var.get() != "none":
            label = dict(PICTURE_BACKGROUND_CHOICES).get(background_proc_var.get(), "")
            hint.config(
                foreground="",
                text=f"背景处理：{label}。用下面选的 Grok 或 Gemini 换背景。留下当前 Clip 图里的人物和物体。不用自己写提示词，也不用本场内容和注意。",
            )
            return
        picked = []
        if visual_var.get():
            picked.append("场景")
        if speak_var.get():
            picked.append("讲话动作")
        picked_people = [row["label"] for row in _actor_picks if row.get("key") in set(_actor_chosen())]
        if picked_people:
            picked.append("人物 " + "、".join(picked_people))
        edits = []
        if content_var.get() != "keep":
            edits.append(dict(PICTURE_CONTENT_CHOICES).get(content_var.get(), ""))
        if light_var.get() != "none":
            edits.append(dict(PICTURE_LIGHT_CHOICES).get(light_var.get(), ""))
        if camera_var.get() != "none":
            edits.append(dict(PICTURE_CAMERA_CHOICES).get(camera_var.get(), ""))
        edit_note = ("这次改：" + "、".join(e for e in edits if e) + "。其余保持原图。") if edits else ""
        fresh = chosen_image() == "none"
        slot_note = ""
        if mode == "modify":
            slot_note = (
                f"改选中的 {_modify_name}，改完放回这一格。"
                if _modify_name else "先在左边预览里单击选中一张图。"
            )
        if fresh:
            hint.config(text=edit_note + "不选场景图：不修改现有的图，按勾上的本场内容生成一张新图。"
                        "人物按人勾，有肖像的默认都勾上。灰掉的是没有肖像，不送。")
        elif not picked:
            head = (slot_note + " ") if slot_note else ""
            if content_var.get() == "keep" and not edits:
                hint.config(text=head + "套用项目的画面风格和场景风格，保留原图内容。本场内容都没勾，不按 visual、讲话动作或人物改画面。")
            else:
                hint.config(text=head + edit_note + "本场内容都没勾，不按 visual、讲话动作或人物改画面。")
        else:
            place = slot_note or (
                "这张图是这一场的开始。场景里的镜头或换景用最开始的位置；"
                "讲话动作里的发展用开始时的姿势和站位，不用结束时的样子。"
            )
            hint.config(text=edit_note + "勾上的会写进提示词：" + "、".join(picked) + "。"
                        + place
                        + "勾上的人物按名单顺序对上原图里最主要的人，只改这个人的样子。"
                        "原图里其他人留下，人数尽量不变。没勾的、没有肖像的不送。没勾的部分保持原图。")

    def close() -> None:
        remember()
        dlg.destroy()

    def on_go(backend: str = "grok", account: str = "") -> None:
        # 图像编辑共用内容规则；ComfyUI 额外接收反向提示和画布尺寸。
        comfy = config_prompt.comfy_backend(backend)
        comfy_size = config_prompt.comfy_canvas_size(_project_video_size()) if comfy else ()

        def _comfy_step_job(step: int, base: str, sc=None) -> tuple:
            """从封面（或当前多格图）提取第 step 步：看分格布局，能裁就把这一格裁出来当底图。"""
            from utility.cover_panels import prepare_cover_step_input

            style = (get_style() or "").strip() or (project_manager.LAST_VISUAL_STYLE or "").strip()
            prep = prepare_cover_step_input(base, step)
            sc = sc if isinstance(sc, dict) else {}
            pos, neg = config_prompt.build_comfy_cover_step_prompt(
                step, backend=comfy, layout=prep["layout"], count=prep["count"], cropped=prep["cropped"],
                caption="keep", keep_style=True, visual_style=style,
                scene_caption=str(sc.get("caption") or ""), scene_visual=str(sc.get("visual") or ""),
                fyi=(get_fyi_text() or "").strip() if fyi_include_var.get() else "", size=comfy_size,
            )
            print(f"图片修改 · {str(backend or comfy).upper()} 提取第 {step} 步：布局={prep['layout'] or '看不出'}"
                  f"（{prep['count'] or '?'} 格）" + ("，已裁出这一格当底图" if prep["cropped"] else "，用整张图"))
            return pos, [prep["image"]], {"aspect": "", "actors": [], "base": prep["image"], "comfy": True,
                                          "negative": neg, "size": comfy_size}

        if mode == "upscale":
            if comfy:  # 2026-12-08: 提高分辨率（增强 / 修复）选了任何一个 ComfyUI 后端都用 SeedVR2
                if backend != "seedvr2":
                    print(f"图片修改 · 提高分辨率：增强修复一律用 SeedVR2（选的是 {backend}）")
                backend = "seedvr2"
            _go_upscale(backend, account, comfy)
            return
        if mode == "cover":
            from utility.scene_image_slots import manual_cover_extract_images
            from utility.speaking_marks import scene_cover_step

            images = manual_cover_extract_images(_selected_cover())
            if not images:
                messagebox.showwarning("图片修改", "没有可用的项目封面，无法从封面提取。", parent=dlg)
                return

            def _cover_step_prompt(step: int) -> str:
                style = (get_style() or "").strip() or (project_manager.LAST_VISUAL_STYLE or "").strip()
                prompt = config_prompt.build_step_image_clipbody(
                    step,
                    visual_style=style,
                    keep_style=True,
                    caption="keep",
                    extract_only=True,
                    fyi=(get_fyi_text() or "").strip() if fyi_include_var.get() else "",
                )
                aspect = config_prompt.output_aspect_line(_project_video_size())
                if aspect:
                    prompt = aspect + "\n\n" + prompt
                return prompt

            # t413u: 「提交」= 只做当前这一场；「全集提交」= 从当前场景到本集结束，每一场同样处理
            got_scope = _resolve_scope("每一场都用同一张项目封面提取各自的步骤")
            if got_scope is None:
                return
            scope, batch_list, k_no, m_no = got_scope
            if scope == "episode":
                jobs, skipped = [], []
                scene = get_scene() if get_scene is not None else None
                for sc in batch_list:
                    if not isinstance(sc, dict):
                        continue
                    label = _marked_for_batch(sc, jobs, skipped, k_no)
                    if not label:
                        continue
                    k = int(scene_cover_step(sc) or 0)
                    if k <= 0 and sc is scene:
                        k = step_no
                    if k <= 0:
                        skipped.append(f"{label}：没有步骤号")
                        continue
                    if comfy:
                        cp_, ci_, cm_ = _comfy_step_job(k, images[0], sc)
                        jobs.append((sc, cp_, ci_, cm_))
                        continue
                    prompt = _cover_step_prompt(k)
                    aspect = config_prompt.output_aspect_line(_project_video_size())
                    jobs.append((
                        sc, prompt, list(images),
                        {"aspect": aspect, "actors": [], "base": images[0]},
                    ))
                remember()
                dlg.destroy()
                try:
                    run_batch(jobs, backend, skipped, account)
                except TypeError:
                    run_batch(jobs, backend, skipped)
                return
            if step_no <= 0:
                messagebox.showwarning("图片修改", "当前场景没有步骤号，无法从封面提取。", parent=dlg)
                return
            if comfy:
                cp_, ci_, cm_ = _comfy_step_job(step_no, images[0], get_scene() if get_scene is not None else None)
                remember()
                dlg.destroy()
                if callable(open_manual):
                    _call_open_manual(cp_, ci_, backend, account, comfy=cm_)
                return
            prompt = _cover_step_prompt(step_no)
            remember()
            dlg.destroy()
            if callable(open_manual):
                _call_open_manual(prompt, list(images), backend, account)
            return
        if mode == "modify" and not chosen_image():
            messagebox.showwarning("图片修改", "先在左边图片预览里单击选中要改的那一张。", parent=dlg)
            return
        style = (get_style() or "").strip() or (project_manager.LAST_VISUAL_STYLE or "").strip()
        if not style:
            messagebox.showwarning("图片修改", "请先在全场内容里选定画面风格。", parent=dlg)
            return
        scene_style = get_scene_style() if get_scene_style else config_prompt.project_scene_style()
        scene = get_scene() if get_scene is not None else None
        if not isinstance(scene, dict):
            messagebox.showwarning("图片修改", "没有当前场景", parent=dlg)
            return
        content_mode = content_var.get()
        fyi = (get_fyi_text() or "").strip() if fyi_include_var.get() else ""
        background = config_prompt.background_condition_block(region, era, "", stage_info) if bg_include_var.get() else ""

        def build_request(scene: dict, quiet: bool = False):
            from utility.content_pdf import scene_actor_reference_images
            from utility.portrait_refs import (
                number_portrait_only_rows, number_web_rows, portrait_reference_lines, scene_portrait_rows,
            )

            fresh = chosen_image() == "none"
            if fresh and backend == "seedvr2":  # 2026-12-08: SeedVR2 只增强 / 修复已有的图，不能凭空生成
                msg = "SeedVR2 只能增强修复已有的场景图，请选一张图（或换 Qwen / Qwen + SeedVR2）"
                if quiet:
                    raise ValueError(msg)
                messagebox.showwarning("图片修改", f"{msg}。", parent=dlg)
                return None
            if fresh:
                base = ""
            else:
                try:
                    base = selected_scene_image(scene)
                except ValueError as exc:
                    if quiet:
                        raise
                    messagebox.showwarning("图片修改", f"{exc}。", parent=dlg)
                    return None

            rows, refs = [], []
            use_visual = bool(visual_var.get())
            use_speak = bool(speak_var.get())
            from utility.actor_pick import actor_choice_rows as _pick_rows
            from utility.actor_pick import block_all_actors, keys_to_keep

            # 按人勾选：只送勾上且有肖像的人。没勾、或没有肖像，不送这个人。
            # 全集里别的场：这一场见过又取消的人不送；没见过的人，有肖像就送。
            _picks_now = _pick_rows(scene, style=style, avatar_dir=actor_avatar_dir)
            _chosen_now = _actor_chosen()
            _block = block_all_actors(_actor_picks, _chosen_now)
            _keep = set(keys_to_keep(_picks_now, _actor_known, _chosen_now, block_all=_block))
            _keep_pos = {row["pos"] for row in _picks_now if row.get("key") in _keep}
            use_actor = bool(_keep_pos)
            # 有场景图时图1是本场图，肖像从第2张起。不选场景图时没有底图，肖像从第1张起。
            if use_actor:
                rows = scene_actor_reference_images(scene, avatar_dir=actor_avatar_dir, base_image=base, style=style)
                rows = [row for row in rows if row.get("pos") in _keep_pos]
                notes = {i: config_prompt.actor_scene_note(actor) for i, actor in
                         enumerate(config_prompt._scene_speakers(scene), 1)}
                rows = scene_portrait_rows([dict(row, look=notes.get(row["pos"], "")) for row in rows],
                                           use_actor=True)
                if comfy:
                    rows.sort(key=lambda row: row["role"] != "host")
                    if base:
                        rows = [dict(row, image="") if row.get("image") == base else row for row in rows]
                    rows, refs = config_prompt.comfy_cast_rows(rows, comfy, has_base=not fresh)
                elif fresh:
                    rows, refs = number_portrait_only_rows(rows, backend)
                else:
                    rows, refs = number_web_rows(rows, base, backend)
            prompt, negative = config_prompt.build_picture_content_edit_prompt(
                scene, rows, content_mode=content_mode, visual_style=style, scene_style=scene_style,
                text=text_var.get(), backend=comfy, fyi=fyi, background=background,
                use_visual=use_visual, use_speak_action=use_speak, use_actor=use_actor,
                light=light_var.get(), camera=camera_var.get(), fresh=fresh,
            )
            portrait_lines = portrait_reference_lines(
                rows, backend=comfy or backend, comfy=bool(comfy), use_actor=use_actor, generate=fresh,
            ) if use_actor else []
            if portrait_lines:  # 勾了人物才写「图N 是谁的肖像」
                prompt += "\n\n" + "\n".join(portrait_lines)
            aspect = "" if comfy else config_prompt.output_aspect_line(_project_video_size())
            if aspect:
                prompt += "\n\n" + aspect
            meta = {"aspect": aspect, "actors": rows, "base": base, "picture_content_edit": True,
                    "fresh": fresh, "target_slot": chosen_image() if mode == "modify" else ""}
            if comfy:
                meta.update(comfy=True, negative=negative, size=comfy_size,
                            qn_quality_restyle=config_prompt.is_realistic_style(style))
            images = list(refs) if fresh else [base, *refs]
            return prompt, images, meta

        # t413u: 所有类型（含「修改图片」）都可以全集提交（以前 t249「修改图片」只能做当前场景）
        got_scope = _resolve_scope("每一场用自己的图和内容分别发出")
        if got_scope is None:
            return
        scope, batch_list, k_no, m_no = got_scope
        if scope == "episode":
            jobs, skipped = [], []
            for sc in batch_list:
                if not isinstance(sc, dict):
                    continue
                label = _marked_for_batch(sc, jobs, skipped, k_no)
                if not label:
                    continue
                try:
                    req = build_request(sc, quiet=True)
                except ValueError as exc:
                    skipped.append(f"{label}：{exc}")
                    continue
                if req:
                    jobs.append((sc, req[0], req[1], req[2]))
            remember()
            dlg.destroy()
            try:
                run_batch(jobs, backend, skipped, account)
            except TypeError:
                run_batch(jobs, backend, skipped)
            return
        req = build_request(scene)
        if req is None:
            return
        prompt, images = req[0], req[1]
        remember()
        dlg.destroy()
        if callable(open_manual):
            target_slot = req[2].get("target_slot") if isinstance(req[2], dict) else ""
            if comfy and isinstance(req[2], dict) and req[2].get("comfy"):
                _call_open_manual(prompt, images, backend, account, comfy=req[2], target_slot=target_slot)
            else:
                _call_open_manual(prompt, images, backend, account, target_slot=target_slot)

    def _go_upscale(backend: str, account: str, comfy: str) -> None:
        """t366u: 提高分辨率：每一场用自己选中的图，按原图比例出 1920 级（utility.image_upscale）；
        Grok / Gemini 用 build_upscale_prompt，MOSS / QN 用 build_comfy_upscale_prompt + 反向提示 + 固定画布。
        meta["upscale_size"] = 目标尺寸：结果回来后对齐（Lanczos，比例变了就居中裁）再写回。"""
        from utility.image_upscale import comfy_upscale_canvas, upscale_init_denoise, upscale_target_for_image

        fyi_up = (get_fyi_text() or "").strip() if fyi_include_var.get() else ""
        # t462u: 不再把项目画风写进提高分辨率的提示词：保持原图现有画风；增强细节、修复失真（特别是脸）

        def _upscale_job(sc) -> tuple:
            path = selected_scene_image(sc)
            try:
                target = upscale_target_for_image(path)
            except Exception as exc:  # noqa: BLE001
                raise ValueError(f"读不出图的尺寸（{exc}）") from exc
            if not target:
                raise ValueError("读不出图的尺寸")
            if comfy:
                # SeedVR2 直接出目标尺寸（不用 16 倍数画布，也不用提示词；提示词只为日志 / 手动窗口留着）
                canvas = tuple(target) if backend == "seedvr2" else comfy_upscale_canvas(target)
                pos, neg = config_prompt.build_comfy_upscale_prompt(target, backend=comfy, fyi=fyi_up)
                return pos, [path], {"aspect": "", "actors": [], "base": path, "comfy": True, "negative": neg,
                                     "size": canvas, "upscale_size": target,
                                     "init_denoise": upscale_init_denoise(comfy)}  # t377u
            prompt = prepend_fyi(config_prompt.build_upscale_prompt(target), fyi_up, include=bool(fyi_up))
            return prompt, [path], {"aspect": "", "actors": [], "base": path, "upscale_size": target}

        # t413u: 「提交」= 只做当前这一场；「全集提交」= 从当前场景到本集结束，每一场同样处理
        got_scope = _resolve_scope("每一场用自己的图分别提高分辨率")
        if got_scope is None:
            return
        scope, batch_list, k_no, m_no = got_scope
        if scope == "episode":
            jobs, skipped = [], []
            for sc in batch_list:
                if not isinstance(sc, dict):
                    continue
                label = _marked_for_batch(sc, jobs, skipped, k_no)
                if not label:
                    continue
                try:
                    p_, i_, m_ = _upscale_job(sc)
                except ValueError as exc:
                    skipped.append(f"{label}：{exc}")
                    continue
                jobs.append((sc, p_, i_, m_))
            remember()
            dlg.destroy()
            try:
                run_batch(jobs, backend, skipped, account)
            except TypeError:
                run_batch(jobs, backend, skipped)
            return
        scene = get_scene() if get_scene is not None else None
        try:
            p_, i_, m_ = _upscale_job(scene)
        except ValueError as exc:
            messagebox.showwarning("图片修改", f"提高分辨率用不了：这一场{exc}。", parent=dlg)
            return
        tw, th = m_["upscale_size"]
        print(f"图片修改 · 提高分辨率（{(backend or comfy or 'grok').upper()}）：{os.path.basename(i_[0])} → {tw}x{th}"
              + (f"（ComfyUI 画布 {m_['size'][0]}x{m_['size'][1]}）" if comfy else ""))
        remember()
        dlg.destroy()
        if callable(open_manual):
            _call_open_manual(p_, i_, backend, account, comfy=m_ if comfy else None, upscale=m_["upscale_size"])

    def _call_open_manual(prompt, images, backend, account, comfy=None, upscale=None, target_slot=None) -> None:
        slot = str(target_slot or "")
        if upscale:  # t366u: 带目标尺寸，结果回来对齐后再写回
            try:
                if comfy:
                    open_manual(prompt, images, backend, account, comfy=comfy, upscale=tuple(upscale))
                else:
                    open_manual(prompt, images, backend, account, upscale=tuple(upscale))
                return
            except TypeError:
                pass
        if comfy:  # t356u: ComfyUI 专用提示：带反向提示词 / 画布给手动窗口
            try:
                open_manual(prompt, images, backend, account, comfy=comfy, target_slot=slot)
                return
            except TypeError:
                try:
                    open_manual(prompt, images, backend, account, comfy=comfy)
                    return
                except TypeError:
                    pass
        try:
            open_manual(prompt, images, backend, account, target_slot=slot)
        except TypeError:
            try:
                open_manual(prompt, images, backend, account)
            except TypeError:
                try:
                    open_manual(prompt, images, backend)
                except TypeError:
                    open_manual(prompt, images)

    _submit_scope = {"v": "scene"}  # t413u: 按的是「提交」(scene) 还是「全集提交」(episode)

    def _resolve_scope(note: str):
        """t413u: 按按钮定范围。返回 (scope, 场景列表, 当前是本集第 k 场, 本集共 m 场)；不做了返回 None。"""
        if _submit_scope.get("v") != "episode":
            return "scene", [], 0, 0
        if not (callable(batch_scenes) and callable(run_batch)):
            messagebox.showwarning("图片修改", "这里不能全集提交。", parent=dlg)
            return None
        got = batch_scenes()
        if isinstance(got, tuple):
            batch_list, k_no, m_no = got
        else:
            batch_list, k_no, m_no = list(got or []), 0, 0
        n_batch = len(batch_list)
        if not n_batch:
            messagebox.showinfo("图片修改", "本集从当前场景起没有场景。", parent=dlg)
            return None
        span = f"第{k_no}–{m_no}场，共{n_batch}场；前面的场不动" if k_no else f"共{n_batch}场"
        if not messagebox.askokcancel(
            "图片修改 · 全集提交",
            f"从当前场景到本集结束（{span}），{note}。\n"
            "每一场原来的起始图先拷到结束图（Clip Last）做备份，改好的图当起始图。\n"
            "某一场失败就跳过，最后一起报告。",
            parent=dlg,
        ):
            return None
        print(f"图片修改 · 全集提交：{span}")
        return "episode", list(batch_list), k_no, m_no

    def _submit_background() -> None:
        """背景处理：用 Grok 或 Gemini 换当前 Clip 图的背景。"""
        from utility.background_replace import BACKGROUND_BACKENDS

        if not callable(run_background):
            messagebox.showwarning("图片修改", "这里不能做背景处理。", parent=dlg)
            return
        backend = picture_edit_backend(backend_var.get())
        if backend not in BACKGROUND_BACKENDS:
            messagebox.showwarning("图片修改", "背景处理请选 Grok 或 Gemini。", parent=dlg)
            return
        picked = ask_llm_and_account(
            dlg, title=f"背景处理（{dict(PICTURE_EDIT_BACKENDS)[backend]}）", fixed_backend=backend,
        )
        if not picked:
            return
        mode_key = background_proc_var.get()
        got_scope = _resolve_scope("每一场用自己的 Clip 图换背景")
        if got_scope is None:
            return
        scope, batch_list, k_no, _m_no = got_scope
        jobs, skipped = [], []
        if scope == "episode":
            for sc in batch_list:
                if not isinstance(sc, dict):
                    continue
                label = _marked_for_batch(sc, jobs, skipped, k_no)
                if label:
                    jobs.append((sc, mode_key))
        else:
            scene = get_scene() if get_scene is not None else None
            if not isinstance(scene, dict):
                messagebox.showwarning("图片修改", "没有当前场景", parent=dlg)
                return
            jobs.append((scene, mode_key))
        remember()
        dlg.destroy()
        run_background(jobs, skipped, backend, picked[1])

    def on_submit(scope: str = "scene") -> None:
        """t129u / t229u: 「提交」先问后端（Grok / Gemini / Qwen / SeedVR2 / Qwen + SeedVR2）和 Chrome 账户；ComfyUI 后端不用账户。
        t413u: ``scope`` = "scene"（提交）/ "episode"（全集提交）。"""
        _submit_scope["v"] = "episode" if scope == "episode" else "scene"
        if mode == "modify" and background_proc_var.get() != "none":
            _submit_background()
            return
        # t415u: 后端在窗口里已经选好（默认 QN）。Qwen / SeedVR2 / Qwen + SeedVR2 = ComfyUI，直接发；Grok / Gemini 只再问 Chrome 账户。
        backend = picture_edit_backend(backend_var.get())
        if backend in COMFY_PICTURE_BACKENDS and not backend_available(backend):
            messagebox.showwarning("图片修改", "启动自检时这台 ComfyUI 不可用，这个后端已经灰掉。", parent=dlg)
            return
        if backend in COMFY_PICTURE_BACKENDS:
            print(f"图片修改：生图后端 {backend.upper()}（ComfyUI）")
            on_go(backend, "")
            return
        picked = ask_llm_and_account(dlg, title=f"提交（{dict(PICTURE_EDIT_BACKENDS)[backend]}）", fixed_backend=backend)
        if picked:
            on_go(backend, picked[1])

    if mode != "modify":
        content_box.pack_forget()
        text_box.pack_forget()
        _bg_box.pack_forget()

    from gui.slide_prompt_dialog import big_submit_button

    # t415u: 生图后端（t461u: 提取人物肖像已移到人物窗）
    backend_box = ttk.LabelFrame(bottom, text="生图后端", padding=(6, 2))
    backend_box.pack(side=tk.LEFT, anchor=tk.N, padx=(12, 0))
    from utility.comfy_image_health import (
        backend_available, check_comfy_image, checked, qwen_ready, seedvr2_ready,
    )

    # 启动时已经查过。若当时还以为 Qwen / SeedVR2 能用，打开窗口时再查一次。
    if (not checked()) or qwen_ready() or seedvr2_ready():
        try:
            check_comfy_image(timeout=2.0)
        except Exception as exc:  # noqa: BLE001
            print(f"图片修改：再查图片机失败：{exc}")
    if not backend_available(backend_var.get()):
        backend_var.set("grok")
    _backend_buttons = []
    for _v, _t in PICTURE_EDIT_BACKENDS:
        _rb = ttk.Radiobutton(backend_box, text=_t, value=_v, variable=backend_var)
        _rb.pack(anchor=tk.W)
        _backend_buttons.append((_v, _rb))
        if _v in COMFY_PICTURE_BACKENDS and not backend_available(_v):
            _rb.state(["disabled"])
    if not qwen_ready() or not seedvr2_ready():
        ttk.Label(
            backend_box, text="启动自检时不可用的已灰掉。", foreground="#666", wraplength=180,
        ).pack(anchor=tk.W, pady=(4, 0))

    submit_btn = big_submit_button(dlg, bottom, lambda: on_submit("scene"), text="提交")
    submit_btn.pack(side=tk.LEFT, anchor=tk.S, padx=(12, 0))
    _buttons = [submit_btn]
    if callable(batch_scenes) and callable(run_batch):
        # t413u: 从当前场景到本集结束，每一场同样处理
        episode_btn = big_submit_button(dlg, bottom, lambda: on_submit("episode"), text="全集提交")
        episode_btn.pack(side=tk.LEFT, anchor=tk.S, padx=(8, 0))
        _buttons.append(episode_btn)
    if mode == "cover" and not (_cover_path and os.path.isfile(_cover_path)):
        for _b in _buttons:
            try:
                _b.state(["disabled"])
            except Exception:
                try:
                    _b.configure(state="disabled")
                except Exception:
                    pass
    dlg.protocol("WM_DELETE_WINDOW", close)
    content_var.trace_add("write", refresh)
    light_var.trace_add("write", refresh)
    camera_var.trace_add("write", refresh)
    visual_var.trace_add("write", refresh)
    speak_var.trace_add("write", refresh)
    actor_field_var.trace_add("write", refresh)
    if _img_box is not None and getattr(_img_box, "_choice_var", None) is not None:
        _img_box._choice_var.trace_add("write", refresh)

    _bg_locked = {"on": False, "states": []}

    def _walk(widget):
        found = []
        for child in widget.winfo_children():
            found.append(child)
            found.extend(_walk(child))
        return found

    def _sync_background_mode(*_a) -> None:
        if mode != "modify":
            return
        on = background_proc_var.get() != "none"
        boxes = [content_box, light_box, camera_box, text_box, scene_box, _fyi_box, _bg_box]
        if on and not _bg_locked["on"]:
            saved = []
            for box in boxes:
                for widget in _walk(box):
                    try:
                        saved.append((widget, str(widget.cget("state"))))
                    except tk.TclError:
                        continue
                    try:
                        widget.state(["disabled"])
                    except Exception:
                        try:
                            widget.configure(state="disabled")
                        except Exception:
                            pass
            _bg_locked["states"] = saved
            _bg_locked["on"] = True
        elif (not on) and _bg_locked["on"]:
            for widget, state in _bg_locked["states"]:
                try:
                    if state == "disabled":
                        widget.state(["disabled"])
                    else:
                        widget.state(["!disabled"])
                except Exception:
                    try:
                        widget.configure(state=state or "normal")
                    except Exception:
                        pass
            for key, button in _backend_buttons:
                if key in COMFY_PICTURE_BACKENDS and not backend_available(key):
                    button.state(["disabled"])
            _bg_locked["on"] = False
            _bg_locked["states"] = []
        refresh()

    background_proc_var.trace_add("write", _sync_background_mode)
    _sync_background_mode()
    refresh()
    near = anchor if anchor is not None else parent
    _place_popup_near(dlg, near, below=True)


def open_beat_frames_dialog(parent, anchor, *, get_scene, batch_scenes=None, run_beats=None,
                            get_style=None, actor_avatar_dir: str = "", save_story=None) -> None:
    """找帧：故事发展类型、运镜、生图后端、有肖像的人物。做当前场，或从当前场做到本集结束。"""
    import config
    import config_prompt

    from utility.scene_beats import (
        DEVELOP_CHOICES, START_CLIP, START_FRAME1, START_LAST,
        develop_label, follows_story_frames, frame_section_count, normalize_develop, normalize_start,
        parse_marked_story, parse_scene_story, start_choices,
    )

    if not callable(run_beats):
        messagebox.showwarning("找帧", "这里不能找帧。", parent=parent)
        return
    try:
        saved = dict(config.load_yt_tools_prefs().get(BEAT_FRAMES_PREF) or {})
    except Exception:  # noqa: BLE001
        saved = {}
    valid = {k for k, _t in BEAT_FRAME_BACKENDS}
    dlg = tk.Toplevel(parent)
    dlg.title("图片修改 · 找帧")
    dlg.transient(parent)
    dlg.resizable(False, False)
    frm = ttk.Frame(dlg, padding=14)
    frm.pack(fill=tk.BOTH, expand=True)
    ttk.Label(
        frm,
        wraplength=640,
        justify=tk.LEFT,
        text="用这一场的起始图（Clip）。只有故事表演才按故事分节：先把讲话直接重述。能分开就分成两节；两节说不清才分成三节；实在分不开才是一节。写成 1. 2. 3. 放进故事栏。不写「说话者指出」，不编新故事，不另加画面，也不留说话标记。"
             "故事表演有两节，生成 Clip Last 和 Frame 1。有三节，再生成 Frame 2。没有 Frame 3。"
             "故事表演只有一节，故事分不开，就按故事表演从首帧自然做到尾帧，尾帧、Frame 1、Frame 2 都画。"
             "说话动作和配背景不按故事内容分节。按所选类型从首帧自然变化到尾帧，尾帧、Frame 1、Frame 2 都画。已经有尾帧，就按首帧和尾帧来推中间的变化。"
             "说话动作：人留在这张图里讲述，不转场。"
             "故事表演：人把故事演出来，画面可以进到故事自己的地方。起始图本身不改。"
             "配背景只有动作，嘴巴不动，没有对口型。音乐也是背景声音，导入时再配上这一场原来的音频。"
             "配背景 · 基本不动：人物几乎静止，姿势和首帧一样，手停在原处，不要挥手。只允许呼吸或眨眼这样极小的变化。背景如果不同，尾帧和中间帧只让背景跟着变。"
             "配背景 · 讲演报告：人在台上，手势、眼神、向前向后走，嘴巴不动。"
             "配背景 · 城市沉思：一个人在城里独自思考或散步，踱步、抱臂、望天，嘴巴不动。"
             "配背景 · 现场查看：人在现场看、指、走几步，嘴巴不动。"
             "运镜按右边选的那一项写进每一张帧：固定镜头保持起始图的看法，拉近、拉远、先拉近后拉远、跟拍、环绕都照选的做。"
             "勾上有肖像的人物后，这些肖像跟每一张帧一起送去：对得上就确认，对不上就把主角换回这张肖像。"
             "主角不换成别人，形象和衣服都不换。",
    ).pack(anchor=tk.W)

    options = ttk.Frame(frm)
    options.pack(fill=tk.X, pady=(10, 0))
    develop_var = tk.StringVar(master=dlg, value=normalize_develop(saved.get("develop")))
    kind_box = ttk.LabelFrame(options, text="故事发展类型", padding=(8, 4))
    kind_box.pack(side=tk.LEFT, anchor=tk.N, padx=(0, 8))
    develop_cols = (ttk.Frame(kind_box), ttk.Frame(kind_box))
    develop_cols[0].pack(side=tk.LEFT, anchor=tk.N)
    develop_cols[1].pack(side=tk.LEFT, anchor=tk.N, padx=(10, 0))
    for value, label in DEVELOP_CHOICES:
        col = 0 if value in ("speak", "perform") else 1
        ttk.Radiobutton(develop_cols[col], text=label, value=value, variable=develop_var).pack(anchor=tk.W)
    camera_var = tk.StringVar(master=dlg, value=config_prompt.normalize_video_camera(saved.get("camera")))
    camera_box = ttk.LabelFrame(options, text="运镜", padding=(8, 4))
    camera_box.pack(side=tk.LEFT, anchor=tk.N, padx=(0, 8))
    for value, label in config_prompt.VIDEO_FLOW_CAMERA_CHOICES:
        ttk.Radiobutton(camera_box, text=label, value=value, variable=camera_var).pack(anchor=tk.W)
    backend_var = tk.StringVar(master=dlg, value=saved.get("backend") if saved.get("backend") in valid else "grok")
    box = ttk.LabelFrame(options, text="生图", padding=(8, 4))
    box.pack(side=tk.LEFT, anchor=tk.N)
    from utility.comfy_image_health import backend_available as _beat_backend_ok

    if not _beat_backend_ok(backend_var.get()):
        backend_var.set("grok")
    for value, label in BEAT_FRAME_BACKENDS:
        _rb = ttk.Radiobutton(box, text=label, value=value, variable=backend_var)
        _rb.pack(anchor=tk.W)
        if value == "qn" and not _beat_backend_ok("qn"):
            _rb.state(["disabled"])
    from utility.actor_pick import actor_choice_rows, block_all_actors
    from gui.actor_choice_box import pack_actor_checks

    people_box = ttk.LabelFrame(options, text="人物", padding=(8, 4))
    people_box.pack(side=tk.LEFT, anchor=tk.N, padx=(8, 0))
    _scene0 = get_scene() if callable(get_scene) else None
    try:
        _style0 = (get_style() or "").strip() if callable(get_style) else ""
    except Exception:  # noqa: BLE001
        _style0 = ""
    _actor_picks = actor_choice_rows(
        _scene0 if isinstance(_scene0, dict) else {}, style=_style0, avatar_dir=actor_avatar_dir,
    )
    _actor_known, _actor_chosen = pack_actor_checks(people_box, _actor_picks)
    start_var = tk.StringVar(master=dlg, value=START_CLIP)
    start_box = ttk.LabelFrame(options, text="从哪里开始", padding=(8, 4))
    start_box.pack(side=tk.LEFT, anchor=tk.N, padx=(8, 0))
    start_status = tk.StringVar(master=dlg, value="先把这一场的故事分好，再选从哪里开始。")
    ttk.Label(start_box, textvariable=start_status, wraplength=220, justify=tk.LEFT).pack(anchor=tk.W)
    start_radios = []
    sections_ready = {"n": 0}

    def show_starts(n: int) -> None:
        for rb in start_radios:
            rb.destroy()
        start_radios.clear()
        choices = start_choices(n)
        if start_var.get() not in {key for key, _label in choices}:
            start_var.set(choices[0][0])
        if sections_ready.get("natural"):
            start_status.set("不按故事分节。按所选类型从首帧自然做到尾帧，可以找尾帧、Frame 1 和 Frame 2。")
        elif n == 2:
            start_status.set("故事表演，这一场有两节。可以找尾帧和 Frame 1。")
        else:
            start_status.set("故事表演，这一场有三节。可以找尾帧、Frame 1，也可以只从 Frame 1 找 Frame 2。")
        for value, label in choices:
            rb = ttk.Radiobutton(start_box, text=label, value=value, variable=start_var)
            rb.pack(anchor=tk.W)
            start_radios.append(rb)
        sections_ready["n"] = n
        for btn in go_buttons:
            btn.state(["!disabled"])

    def remember() -> tuple:
        backend = backend_var.get() if backend_var.get() in valid else "grok"
        develop = normalize_develop(develop_var.get())
        camera = config_prompt.normalize_video_camera(camera_var.get())
        try:
            config.save_yt_tools_prefs({BEAT_FRAMES_PREF: {
                "backend": backend, "develop": develop, "camera": camera,
            }})
        except Exception as exc:  # noqa: BLE001
            print(f"找帧：选择没有记下：{exc}")
        return backend, develop, camera

    def scenes_from_here():
        if not callable(batch_scenes):
            return None
        got = batch_scenes()
        if isinstance(got, tuple):
            return list(got[0] or [])
        return list(got or [])

    def go(scope: str) -> None:
        backend, develop, camera = remember()
        account = ""
        if backend in ("grok", "gemini"):
            picked = ask_llm_and_account(
                dlg, pref_key=PICTURE_SUBMIT_PREF, title=f"找帧（{dict(BEAT_FRAME_BACKENDS)[backend]}）",
                fixed_backend=backend,
            )
            if not picked:
                return
            account = picked[1]
        kind_name = develop_label(develop)
        start_at = normalize_start(start_var.get())
        if scope == "episode":
            rows = scenes_from_here()
            if not rows:
                messagebox.showinfo("找帧", "本集从当前场景起没有场景。", parent=dlg)
                return
            if start_at == START_LAST:
                make = "尽量从尾帧接着做。故事表演两节只找 Frame 1，三节找 Frame 1 和 Frame 2。其他情况找 Frame 1 和 Frame 2。"
            elif start_at == START_FRAME1:
                make = "尽量从 Frame 1 接着做，找 Frame 2。故事表演只有两节的场退回从尾帧，只找 Frame 1。"
            else:
                make = "故事表演两节找尾帧和 Frame 1，三节再找 Frame 2。故事只有一节，或不是故事表演，尾帧、Frame 1、Frame 2 都找。"
            if not messagebox.askokcancel(
                "找帧",
                f"从当前场景到本集结束，共 {len(rows)} 场（{kind_name}）。后面不再弹窗。"
                f"{make}没有起始图的场跳过。接着做时，前面那张图必须已经有。起始图不改。",
                parent=dlg,
            ):
                return
            scenes = rows
        else:
            scene = get_scene() if callable(get_scene) else None
            if not isinstance(scene, dict):
                messagebox.showwarning("找帧", "没有当前场景。", parent=dlg)
                return
            if sections_ready["n"] not in (2, 3):
                messagebox.showinfo("找帧", "先把这一场的故事分好。", parent=dlg)
                return
            scenes = [scene]
        dlg.destroy()
        chosen = list(_actor_chosen())
        run_beats(scenes, backend, account, develop, camera, {
            "known": list(_actor_known),
            "chosen": chosen,
            "dialog_rows": list(_actor_picks),
            "avatar_dir": actor_avatar_dir or "",
            "style": _style0,
            "block_all": block_all_actors(_actor_picks, chosen),
        }, start_at)

    btns = ttk.Frame(frm)
    btns.pack(fill=tk.X, pady=(12, 0))
    go_buttons = []
    scene_btn = ttk.Button(btns, text="本场", command=lambda: go("scene"))
    scene_btn.pack(side=tk.RIGHT)
    scene_btn.state(["disabled"])
    go_buttons.append(scene_btn)
    if callable(batch_scenes):
        ep_btn = ttk.Button(btns, text="从当前场到本集结束", command=lambda: go("episode"))
        ep_btn.pack(side=tk.RIGHT, padx=(0, 8))
        ep_btn.state(["disabled"])
        go_buttons.append(ep_btn)
    ttk.Button(btns, text="取消", command=dlg.destroy).pack(side=tk.RIGHT, padx=(0, 8))

    def split_current() -> None:
        scene = get_scene() if callable(get_scene) else None
        if not isinstance(scene, dict):
            start_status.set("没有当前场景。")
            return
        speech = " ".join(str(scene.get("speak_action") or "").split())
        marked_n = len(parse_marked_story(str(scene.get("story") or "")))
        develop = normalize_develop(develop_var.get())
        if not follows_story_frames(develop):
            sections_ready["natural"] = True
            show_starts(3)
            return
        if not speech and marked_n not in (1, 2, 3):
            sections_ready["natural"] = True
            show_starts(3)
            return
        sections_ready["natural"] = False
        if marked_n in (1, 2, 3) and not speech:
            frames = frame_section_count(develop, marked_n)
            sections_ready["natural"] = frames == 3 and marked_n == 1
            show_starts(frames)
            return
        start_status.set("正在把讲话分成节…")
        for btn in go_buttons:
            btn.state(["disabled"])

        def work(text=speech, kind=develop, target=scene):
            from utility.scene_beats import sections_from_speech
            from utility.sfx_music import ask_strata

            def ask(system, user):
                return ask_strata(system, user, timeout_s=90, max_tokens=1200)

            parts = sections_from_speech(text, kind, ask)
            err = "" if len(parts) in (1, 2, 3) else "没有分成一到三节"

            def apply(got=parts, why=err):
                if not dlg.winfo_exists():
                    return
                if why or len(got) not in (1, 2, 3):
                    start_status.set(why or "没有分成一到三节")
                    return
                from utility.scene_beats import format_marked_story

                marked = format_marked_story(got)
                if callable(save_story):
                    try:
                        save_story(marked)
                    except Exception as exc:  # noqa: BLE001
                        print(f"找帧：故事没有写进故事栏：{exc}")
                target["story"] = marked
                target["story_part"] = 1
                target["story_parts"] = 1
                for i, bit in enumerate(got, 1):
                    print(f"找帧：第{i}节 {bit}")
                frames = frame_section_count(develop_var.get(), len(got))
                sections_ready["natural"] = frames == 3 and len(got) == 1
                show_starts(frames)

            dlg.after(0, apply)

        import threading
        threading.Thread(target=work, daemon=True).start()

    ttk.Button(start_box, text="重新分节", command=split_current).pack(anchor=tk.W, pady=(6, 0))
    def refresh_for_develop(*_args) -> None:
        split_current()

    develop_var.trace_add("write", refresh_for_develop)
    _opened = get_scene() if callable(get_scene) else None
    _opened_n = len(parse_marked_story(str((_opened or {}).get("story") or ""))) if isinstance(_opened, dict) else 0
    if not follows_story_frames(develop_var.get()):
        sections_ready["natural"] = True
        show_starts(3)
    elif _opened_n in (2, 3):
        show_starts(_opened_n)
    elif _opened_n == 1:
        sections_ready["natural"] = True
        show_starts(3)
    elif isinstance(_opened, dict) and not " ".join(str(_opened.get("speak_action") or "").split()):
        sections_ready["natural"] = True
        show_starts(3)
    else:
        dlg.after(200, split_current)
    dlg.bind("<Escape>", lambda _e: dlg.destroy())
    try:
        _place_popup_near(dlg, anchor if anchor is not None else parent, below=True)
    except Exception:  # noqa: BLE001
        pass
    dlg.grab_set()
