"""图片修改：项目画风、图片内容、说明文字和 FYI。"""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import messagebox, ttk

import config_prompt
import project_manager
from gui.video_prompt_dialog import _place_popup_near
from gui.prompt_fyi import clean_fyi_history, pack_fyi_note, prepend_fyi


PICTURE_CONTENT_CHOICES = (("keep", "保持原图内容（只改画风）"), ("story", "故事"))
_DEFAULT_CHOICE = {"content_mode": "keep", "text": "keep", "backend": "qn"}


# t415u: 图片修改窗口里直接选生图后端。MOSS / QN 走本机 ComfyUI（config.COMFYUI_QN_URL / COMFYUI_MOSS_URL，
# 和「提高分辨率」「尾帧增强」同一台），用 config_prompt.build_comfy_* 的短英文提示 + 反向提示；Grok / Gemini 走网页，要选 Chrome 账户。
PICTURE_EDIT_BACKENDS = (
    ("qn", "QN（Qwen 图片编辑）"),
    ("moss", "MOSS"),
    ("grok", "Grok"),
    ("gemini", "Gemini"),
)
DEFAULT_PICTURE_EDIT_BACKEND = "qn"
COMFY_PICTURE_BACKENDS = ("qn", "moss")


def picture_edit_backend(value) -> str:
    """t415u: 记下的后端 → 合法值；认不出用默认 QN。"""
    b = str(value or "").strip().lower()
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
    if mode in ("story", "story_speak", "story_act", "podcast"):
        choice["content_mode"] = "story"
    elif mode == "keep":
        choice["content_mode"] = "keep"
    from utility.scene_image_slots import IMAGE_CHOICE_KEYS

    if saved.get("image") in IMAGE_CHOICE_KEYS:
        choice["image"] = saved["image"]
    choice["fyi_history"] = clean_fyi_history(saved)
    choice["backend"] = picture_edit_backend(saved.get("backend"))
    choice["background"] = bool(saved.get("background", True))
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
    ("cover", "从封面提取",
     "把现在的图当封面，从里面取出这一场的画面。不加字，不改画风。"),
    ("portrait", "提取人物肖像",
     "从「交给 LLM 的图」中选定的图里重新提取每个人物的头部肖像，已有肖像也重新提取；满意就确定替换，不满意就忽略，保留原来的肖像。"),
    ("upscale", "提高分辨率",
     "按原图比例提高到 1920 级（长边 1920，16:9 = 1920x1080），只加清晰度和细节；构图、内容、文字、画风都不改。"),
)


def ask_picture_edit_mode(parent, anchor=None, *, initial: str = "modify", step_no: int = 0):
    """t216u / t315u / t366u: 图片修改第一步：选类型。返回 "modify" / "cover" / "portrait" / "upscale"，取消返回 None。"""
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
    review_portrait=None,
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
    if mode == "cast" or (mode == "cover" and step_no <= 0):
        mode = "modify"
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
    bottom = ttk.Frame(main)
    bottom.pack(fill=tk.X)

    text_var = tk.StringVar(value=last["text"])
    content_var = tk.StringVar(value=last["content_mode"])
    backend_var = tk.StringVar(value=picture_edit_backend(last.get("backend")))

    content_box = ttk.LabelFrame(groups, text="图片内容", padding=(8, 4))
    content_box.pack(side=tk.LEFT, anchor=tk.N, padx=(0, 8))
    for value, label in PICTURE_CONTENT_CHOICES:
        ttk.Radiobutton(content_box, text=label, value=value, variable=content_var).pack(anchor=tk.W)

    text_box = ttk.LabelFrame(groups, text="说明文字", padding=(8, 4))
    text_box.pack(side=tk.LEFT, anchor=tk.N)
    for value, label in config_prompt.PICTURE_FLOW_TEXT_CHOICES:
        ttk.Radiobutton(text_box, text=label, value=value, variable=text_var).pack(anchor=tk.W)

    scene_box = ttk.LabelFrame(groups, text="本场内容", padding=(8, 4))
    scene_box.pack(side=tk.LEFT, anchor=tk.N, padx=(8, 0))
    visual_var = tk.BooleanVar(value=bool(last.get("use_visual")))
    speak_var = tk.BooleanVar(value=bool(last.get("use_speak_action")))
    actor_field_var = tk.BooleanVar(value=bool(last.get("use_actor")))
    for label, var in (
        ("场景 (visual)", visual_var),
        ("讲话动作 (speak_action)", speak_var),
        ("人物 (actor)", actor_field_var),
    ):
        ttk.Checkbutton(scene_box, text=label, variable=var).pack(anchor=tk.W)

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
    else:
        from gui.clip_image_choice import pack_clip_image_choice

        def _scene_image(key: str) -> str:
            sc = get_scene() if get_scene is not None else None
            return (sc.get(key) or "") if isinstance(sc, dict) else ""

        # Which image goes to the LLM; remembered with the other choices (key "image").
        _img_box, chosen_image, image_to_save = pack_clip_image_choice(
            bottom, _scene_image, initial=last.get("image", "clip_image"), fallback_to_start=False
        )

    from utility.scene_image_slots import IMAGE_CHOICE_LABELS

    def selected_scene_image(scene) -> str:
        slot = chosen_image()
        path = scene.get(slot) if isinstance(scene, dict) else ""
        if not isinstance(path, str) or not os.path.isfile(path):
            raise ValueError(f"没有可用的{dict(IMAGE_CHOICE_LABELS).get(slot, '所选场景图')}")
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
            "image": image_to_save(),
            "fyi_history": get_fyi_history(),
            "background": bool(bg_include_var.get()),
            "backend": picture_edit_backend(backend_var.get()),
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
        if mode == "portrait":
            hint.config(
                foreground="",
                text="提取人物肖像：用 Grok Image 从「交给 LLM 的图」中选定的图为每个人物重新提取头部/肩部，"
                     "已有肖像的也重新提取。提示词带上性别、年龄、国别和括号里的形象描述；图里不明显存在就不要编造。"
                     "每一张都给你看：确认 = 换上新的（原来的改名 .bak 备份），忽略 = 原来的肖像保持。不改场景图。",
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
        picked = []
        if visual_var.get():
            picked.append("场景")
        if speak_var.get():
            picked.append("讲话动作")
        if actor_field_var.get():
            picked.append("人物")
        if not picked:
            if content_var.get() == "keep":
                hint.config(text="套用项目的画面风格和场景风格，保留原图内容。本场内容都没勾，不按 visual、讲话动作或人物改画面。")
            else:
                hint.config(text="选了故事，但本场内容都没勾，画面内容保持原图。要按这一场改，勾上场景、讲话动作或人物。")
        else:
            hint.config(text="勾上的会写进提示词：" + "、".join(picked) + "。"
                        "这张图是这一场的开始。场景里的镜头或换景用最开始的位置；"
                        "讲话动作里的发展用开始时的姿势和站位，不用结束时的样子。"
                        "勾了人物，图里没有的人会补进去。没勾的部分保持原图。")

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
            print(f"图片修改 · {comfy.upper()} 提取第 {step} 步：布局={prep['layout'] or '看不出'}"
                  f"（{prep['count'] or '?'} 格）" + ("，已裁出这一格当底图" if prep["cropped"] else "，用整张图"))
            return pos, [prep["image"]], {"aspect": "", "actors": [], "base": prep["image"], "comfy": True,
                                          "negative": neg, "size": comfy_size}

        if mode == "portrait":
            _run_portrait_extract(account)
            return
        if mode == "upscale":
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
                    no = k_no + len(jobs) + len(skipped)
                    label = f"第{no}场" if k_no else str(sc.get("id") or no)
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

            try:
                base = selected_scene_image(scene)
            except ValueError as exc:
                if quiet:
                    raise
                messagebox.showwarning("图片修改", f"{exc}。", parent=dlg)
                return None
            from utility.portrait_refs import number_web_rows, portrait_reference_lines, scene_portrait_rows

            rows, refs = [], []
            use_visual = bool(visual_var.get())
            use_speak = bool(speak_var.get())
            use_actor = bool(actor_field_var.get())
            # 没勾「人物 (actor)」：只发这一场的图，不查、不附任何人物肖像。
            # 勾了才发：图1 = 本场图，图2.. = 本场 actor 里有肖像文件的人；没肖像的人只靠文字。
            if use_actor:
                rows = scene_actor_reference_images(scene, avatar_dir=actor_avatar_dir, base_image=base, style=style)
                notes = {i: config_prompt.actor_scene_note(actor) for i, actor in
                         enumerate(config_prompt._scene_speakers(scene), 1)}
                rows = scene_portrait_rows([dict(row, look=notes.get(row["pos"], "")) for row in rows],
                                           use_actor=True)
                if comfy:
                    rows.sort(key=lambda row: row["role"] != "host")
                    rows = [dict(row, image="") if row.get("image") == base else row for row in rows]
                    rows, refs = config_prompt.comfy_cast_rows(rows, comfy)
                else:
                    rows, refs = number_web_rows(rows, base, backend)
            prompt, negative = config_prompt.build_picture_content_edit_prompt(
                scene, rows, content_mode=content_mode, visual_style=style, scene_style=scene_style,
                text=text_var.get(), backend=comfy, fyi=fyi, background=background,
                use_visual=use_visual, use_speak_action=use_speak, use_actor=use_actor,
            )
            portrait_lines = portrait_reference_lines(rows, backend=comfy or backend, comfy=bool(comfy),
                                                      use_actor=use_actor) if use_actor else []
            if portrait_lines:  # 勾了人物才写「图N 是谁的肖像」
                prompt += "\n\n" + "\n".join(portrait_lines)
            aspect = "" if comfy else config_prompt.output_aspect_line(_project_video_size())
            if aspect:
                prompt += "\n\n" + aspect
            meta = {"aspect": aspect, "actors": rows, "base": base, "picture_content_edit": True}
            if comfy:
                meta.update(comfy=True, negative=negative, size=comfy_size,
                            qn_quality_restyle=config_prompt.is_realistic_style(style))
            return prompt, [base, *refs], meta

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
                no = k_no + len(jobs) + len(skipped)
                label = f"第{no}场" if k_no else str(sc.get("id") or no)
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
            if comfy and isinstance(req[2], dict) and req[2].get("comfy"):
                _call_open_manual(prompt, images, backend, account, comfy=req[2])
            else:
                _call_open_manual(prompt, images, backend, account)

    def _go_upscale(backend: str, account: str, comfy: str) -> None:
        """t366u: 提高分辨率：每一场用自己选中的图，按原图比例出 1920 级（utility.image_upscale）；
        Grok / Gemini 用 build_upscale_prompt，MOSS / QN 用 build_comfy_upscale_prompt + 反向提示 + 固定画布。
        meta["upscale_size"] = 目标尺寸：结果回来后对齐（Lanczos，比例变了就居中裁）再写回。"""
        from utility.image_upscale import comfy_upscale_canvas, upscale_init_denoise, upscale_target_for_image

        fyi_up = (get_fyi_text() or "").strip() if fyi_include_var.get() else ""
        # t377u: 项目画风只当画风说明写进第一条（FAITHFUL RESTORE：看上去一模一样，不改 / 不加强画风）
        style_up = (get_style() or "").strip() or (project_manager.LAST_VISUAL_STYLE or "").strip()

        def _upscale_job(sc) -> tuple:
            path = selected_scene_image(sc)
            try:
                target = upscale_target_for_image(path)
            except Exception as exc:  # noqa: BLE001
                raise ValueError(f"读不出图的尺寸（{exc}）") from exc
            if not target:
                raise ValueError("读不出图的尺寸")
            if comfy:
                canvas = comfy_upscale_canvas(target)
                pos, neg = config_prompt.build_comfy_upscale_prompt(target, backend=comfy, fyi=fyi_up, style=style_up)
                return pos, [path], {"aspect": "", "actors": [], "base": path, "comfy": True, "negative": neg,
                                     "size": canvas, "upscale_size": target,
                                     "init_denoise": upscale_init_denoise(comfy)}  # t377u
            prompt = prepend_fyi(config_prompt.build_upscale_prompt(target, style_up), fyi_up, include=bool(fyi_up))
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
                no = k_no + len(jobs) + len(skipped)
                label = f"第{no}场" if k_no else str(sc.get("id") or no)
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
        print(f"图片修改 · 提高分辨率（{(comfy or backend or 'grok').upper()}）：{os.path.basename(i_[0])} → {tw}x{th}"
              + (f"（ComfyUI 画布 {m_['size'][0]}x{m_['size'][1]}）" if comfy else ""))
        remember()
        dlg.destroy()
        if callable(open_manual):
            _call_open_manual(p_, i_, backend, account, comfy=m_ if comfy else None, upscale=m_["upscale_size"])

    def _call_open_manual(prompt, images, backend, account, comfy=None, upscale=None) -> None:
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
                open_manual(prompt, images, backend, account, comfy=comfy)
                return
            except TypeError:
                pass
        try:
            open_manual(prompt, images, backend, account)
        except TypeError:
            try:
                open_manual(prompt, images, backend)
            except TypeError:
                open_manual(prompt, images)

    def _run_portrait_extract(account: str = "") -> None:
        """t319u / t329u / t343u: 使用明确选定的场景图，为每一位人物（已有肖像也一样）各调一次 Grok；
        每拿到一张就在人物窗里给人看（确认 = 换上，忽略 = 原来的保持，删除肖像 = 都不要）。不用 Strata。
        在后台线程跑，界面不卡；审核窗由 ``review_portrait(actor, kind)`` 排到主线程。"""
        import threading

        from utility.actor_portrait_extract import (
            REVIEW_OK,
            actors_from_scene,
            format_actor_result_line,
            generate_portrait_with_grok,
            review_portraits_for_scene,
        )

        scene = get_scene() if get_scene is not None else None
        if not isinstance(scene, dict):
            messagebox.showwarning("图片修改", "没有当前场景", parent=dlg)
            return
        try:
            image = selected_scene_image(scene)
        except ValueError as exc:
            messagebox.showwarning("提取人物肖像", f"{exc}，请选择一张可用的图。", parent=dlg)
            return
        actors = actors_from_scene(scene)
        if not actors:
            messagebox.showinfo("图片修改", "这一场没有人物，不用提取肖像。", parent=dlg)
            return
        style = (get_style() or "").strip() if callable(get_style) else ""
        try:  # 同双击人物看肖像（wf_actors._portrait_style）的风格目录
            import config as _cfg

            style = _cfg.match_visual_style(style) or style or project_manager.current_visual_style()
        except Exception:  # noqa: BLE001
            pass

        def generate(image_path, actor, prompt):
            return generate_portrait_with_grok(image_path, actor, prompt, account=account)

        def review(actor, _path, kind):
            if not callable(review_portrait):
                return REVIEW_OK
            return review_portrait(actor, kind)

        remember()
        dlg.destroy()
        avatar_dir = actor_avatar_dir or ""

        def show_summary(lines, error=""):
            if error:
                messagebox.showwarning("提取人物肖像", f"提取人物肖像失败：{error}", parent=parent)
                return
            print("提取人物肖像（" + os.path.basename(image) + "）：\n" + "\n".join(lines))
            messagebox.showinfo("提取人物肖像", "\n".join(lines) if lines else "没有可处理的人物。", parent=parent)

        def work():
            try:
                out = review_portraits_for_scene(
                    scene, avatar_dir, source_image=image, style=style, generate=generate, review=review,
                    confirmed=set(), existing="replace", stop_on_failure=False, account=account,
                )
            except Exception as exc:  # noqa: BLE001
                parent.after(0, lambda e=str(exc): show_summary([], e))
                return
            if out.get("reason") == "no_scene_clip_image":
                parent.after(0, lambda: show_summary([], "所选场景图已不可用，请重新选择。"))
                return
            rows = out.get("results") or []
            lines = [format_actor_result_line(row) for row in rows]
            parent.after(0, lambda: show_summary(lines))

        threading.Thread(target=work, daemon=True).start()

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

    def on_submit(scope: str = "scene") -> None:
        """t129u / t229u: 「提交」先问后端（Grok / Gemini / MOSS / QN）和 Chrome 账户；MOSS/QN 本机 ComfyUI，不用账户。
        t413u: ``scope`` = "scene"（提交）/ "episode"（全集提交）。"""
        _submit_scope["v"] = "episode" if scope == "episode" and mode != "portrait" else "scene"
        if mode == "portrait":
            picked = ask_llm_and_account(dlg, title="提取人物肖像（Grok）", fixed_backend="grok")
            if picked:
                _run_portrait_extract(picked[1])
            return
        # t415u: 后端在窗口里已经选好（默认 QN）。MOSS / QN = 本机 ComfyUI，直接发；Grok / Gemini 只再问 Chrome 账户。
        backend = picture_edit_backend(backend_var.get())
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

    if mode != "portrait":  # t415u: 生图后端（提取人物肖像固定 Grok，不显示）
        backend_box = ttk.LabelFrame(bottom, text="生图后端", padding=(6, 2))
        backend_box.pack(side=tk.LEFT, anchor=tk.N, padx=(12, 0))
        for _v, _t in PICTURE_EDIT_BACKENDS:
            ttk.Radiobutton(backend_box, text=_t, value=_v, variable=backend_var).pack(anchor=tk.W)

    submit_btn = big_submit_button(dlg, bottom, lambda: on_submit("scene"), text="提交")
    submit_btn.pack(side=tk.LEFT, anchor=tk.S, padx=(12, 0))
    _buttons = [submit_btn]
    if mode != "portrait" and callable(batch_scenes) and callable(run_batch):
        # t413u: 从当前场景到本集结束，每一场同样处理（提取人物肖像按人物、要逐位确认，只做当前场景）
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
    visual_var.trace_add("write", refresh)
    speak_var.trace_add("write", refresh)
    actor_field_var.trace_add("write", refresh)
    refresh()
    near = anchor if anchor is not None else parent
    _place_popup_near(dlg, near, below=True)
