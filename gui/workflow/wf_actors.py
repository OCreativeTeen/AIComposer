"""ActorsMixin: methods moved verbatim from GUI_wf.py:WorkflowGUI."""
import tkinter as tk
import tkinter.ttk as ttk
import tkinter.messagebox as messagebox
import tkinter.font as tkfont
import os
import threading
import pygame
import config
import config_prompt
from PIL import Image, ImageTk
from project_manager import save_project_config
import project_manager
from utility.file_util import safe_copy_overwrite, show_auto_close_popup
from utility.voicebox_speech_service import VoiceboxService, _VB_SPEAKER_MARK_RE
from gui.choice_dialog import askchoice
from utility.actor_edit_fields import (
    ACTOR_AGES as _ACTOR_AGES,
    ACTOR_GENDERS as _ACTOR_GENDERS,
    ACTOR_RACES as _ACTOR_RACES,
    actor_edit_combo_values,
    clean_actor_note,
    format_actor_edit_fields,
    parse_actor_edit_fields,
)

ACTOR_ROWS = 4  # t164u: 本场内容 人物 固定 4 行，一个人一行


class ActorsMixin:
    def _narrator_button_text(self, name: str = "") -> str:
        """按钮上只写讲员本人，例如 woman/qin/chinese。"""
        name = (name or project_manager.project_narrator() or "").strip()
        if not name or project_manager.actor_is_absent(name):
            return "不出现"
        return name

    def _refresh_narrator_button(self, name: str = "") -> None:
        btn = getattr(self, "_narrator_avatar_btn", None)
        if btn is not None:
            text = self._narrator_button_text(name)
            width = sum(2 if ord(ch) > 127 else 1 for ch in text) + 2
            btn.config(text=text, width=max(width, 8))

    def _actor_button_text(self, label: str, body: str, *, full: bool = False) -> str:
        body = (body or "").strip()
        if full and body:
            return f"{label} {body}"
        parts = [p for p in body.split("/") if p]
        if len(parts) >= 4 and not parts[-1].isdigit():
            short = parts[-1]
        else:
            short = parts[1] if len(parts) >= 2 else body
        short = short.strip()
        if len(short) > 8:
            short = short[:8]
        if not short:
            return label
        return f"{label} {short}"

    @staticmethod
    def _motion_chip_text(motion: str) -> str:
        motion = (motion or "").strip()
        if not motion or "已经在画面" in motion:
            return ""
        short = {
            "从容自然地 - 走进画面，讲完走出": "走进走出",
            "淡入画面，讲完淡出": "淡入淡出",
            "边品茶, 边讲述 - 淡入画面，讲完淡出": "茶叙式",
            "跳进画面，讲完跳出": "跳进跳出",
            "自然地 - 骑马走进画面，讲完骑马走出": "骑马进出",
        }
        shown = short.get(motion, motion)
        if len(shown) > 18:
            return shown[:18] + "…"
        return shown

    def _render_actor_buttons(self) -> None:
        row = getattr(self, "scene_actor_row", None)
        if row is None:
            return
        for child in row.winfo_children():
            child.destroy()
        entries = project_manager.actor_entries(self._actor_text)
        self._actor_buttons = []
        self._actor_drag_index = None
        self._actor_drag_moved = False
        for entry in entries:
            if project_manager.actor_is_absent(entry.get("body") or ""):
                continue
            self._pack_actor_button(row, entry)
        # t164u: 固定 4 行（一场最多 4 个说话人），一个人一行
        if not self._actor_buttons:
            empty = ttk.Label(row, text="（没有人物 · 双击添加）", cursor="hand2")
            empty.pack(side=tk.TOP, anchor=tk.W)
            empty.bind("<Double-Button-1>", self._add_actor_to_empty_scene)
        shown = max(1, len(self._actor_buttons))
        self._actor_fillers = []
        for _ in range(max(0, ACTOR_ROWS - shown)):
            filler = tk.Frame(row, height=self._actor_row_height())
            filler.pack(side=tk.TOP, fill=tk.X, pady=(0, 2))
            self._actor_fillers.append(filler)
        if not getattr(row, "_actor_fit_bound", False):
            row._actor_fit_bound = True
            row.bind("<Configure>", lambda _e: self._fit_actor_labels(), add="+")
        self._fit_actor_labels()

    def _add_actor_to_empty_scene(self, _event=None) -> str:
        scene = self.workflow.get_scene_by_index(self.current_scene_index)
        if not isinstance(scene, dict):
            return "break"
        picked = askchoice("增加人物", [("person", "增加人物"), ("host", "增加讲员")], self.root)
        if picked and picked[1] == "host":
            self._review_actor_host()
        elif picked:
            body = self._ask_manual_person(self.root)
            if body:
                self._replace_opened_actor(None, "person", body)
        return "break"

    def _actor_row_height(self) -> int:
        try:
            return tkfont.nametofont("TkDefaultFont").metrics("linespace") + 10
        except tk.TclError:
            return 24

    def _fit_actor_labels(self) -> None:
        """t164u: 每行显示完整原文（t280: 性别/年龄/族裔/名字（…），讲员 H …），放不下就在最后省略。"""
        row = getattr(self, "scene_actor_row", None)
        if row is None:
            return
        width = row.winfo_width()
        if width <= 1:
            return
        avail = max(40, width - 24)
        for chip in getattr(self, "_actor_buttons", None) or []:
            label = getattr(chip, "_actor_text_label", None)
            full = getattr(chip, "_actor_label", "")
            if label is None:
                continue
            try:
                font = tkfont.Font(font=label.cget("font"))
                text = full
                if font.measure(text) > avail:
                    while text and font.measure(text + "…") > avail:
                        text = text[:-1]
                    text += "…"
                if label.cget("text") != text:
                    label.configure(text=text)
            except tk.TclError:
                pass

    def _actor_tip(self, widget, chip, show: bool) -> None:
        tip = getattr(self, "_actor_tip_win", None)
        if tip is not None:
            try:
                tip.destroy()
            except tk.TclError:
                pass
            self._actor_tip_win = None
        if not show:
            return
        try:
            label = chip._actor_text_label
            if label.cget("text") == chip._actor_label:
                return
            tip = tk.Toplevel(widget)
            tip.wm_overrideredirect(True)
            tk.Label(tip, text=chip._actor_label, bg="#ffffe0", relief="solid", bd=1,
                     wraplength=520, justify=tk.LEFT).pack()
            tip.wm_geometry(f"+{chip.winfo_rootx()}+{chip.winfo_rooty() + chip.winfo_height() + 2}")
            self._actor_tip_win = tip
        except tk.TclError:
            pass

    def _pack_actor_button(self, row, entry: dict) -> None:
        body = (entry.get("body") or "").strip()
        base, _motion = project_manager.split_actor_motion(body)
        # t279: 编号只显示短的：人物N → N，讲员 → H（存的 actor 文字、<N> 都不变）
        sid = project_manager.actor_display_id(entry)
        if entry.get("role") == "host":
            text = f"H：{base}" if base else "H"
        else:
            text = f"{sid}：{base}" if sid else base
        # 可以 Tab / 点一下获得焦点（蓝框 + 浅蓝底），再按 Delete / BackSpace 删除。
        chip = tk.Frame(
            row, bg="white", relief="sunken", bd=1, cursor="fleur", takefocus=1,
            highlightthickness=2, highlightbackground="white", highlightcolor="#1a73e8",
        )
        label = tk.Label(chip, text=text, bg="white", cursor="fleur", anchor="w")
        label.pack(fill=tk.BOTH, expand=True, padx=6, pady=1)
        chip._actor_entry = dict(entry)
        chip._actor_label = text
        chip._actor_text_label = label
        chip.configure(height=self._actor_row_height())
        chip.pack_propagate(False)
        chip.pack(side=tk.TOP, fill=tk.X, pady=(0, 2))
        for w in (chip, label):
            w.bind("<Enter>", lambda _e, c=chip, ww=w: self._actor_tip(ww, c, True), add="+")
            w.bind("<Leave>", lambda _e, c=chip, ww=w: self._actor_tip(ww, c, False), add="+")
        for widget in (chip, label):
            widget.bind("<ButtonPress-1>", self._actor_press)
            widget.bind("<B1-Motion>", self._actor_motion)
            widget.bind("<ButtonRelease-1>", self._actor_release)
            widget.bind("<Double-Button-1>", self._actor_double)
        chip.bind("<FocusIn>", lambda _e, c=chip, l=label: self._actor_chip_focus(c, l, True))
        chip.bind("<FocusOut>", lambda _e, c=chip, l=label: self._actor_chip_focus(c, l, False))
        chip.bind("<Delete>", self._actor_delete_key)
        chip.bind("<BackSpace>", self._actor_delete_key)
        self._actor_buttons.append(chip)

    def _actor_chip(self, widget):
        buttons = getattr(self, "_actor_buttons", None) or []
        while widget is not None and widget not in buttons:
            widget = getattr(widget, "master", None)
        return widget

    @staticmethod
    def _actor_chip_focus(chip, label, on: bool) -> None:
        bg = "#9fc5ff" if on else "white"
        try:
            chip.configure(bg=bg, highlightbackground="#1a73e8" if on else "white")
            label.configure(bg=bg)
        except tk.TclError:
            pass

    def _actor_delete_key(self, event) -> str:
        chip = self._actor_chip(event.widget)
        entry = getattr(chip, "_actor_entry", None)
        if isinstance(entry, dict):
            self._delete_actor_from_chip(entry)
        return "break"

    def _delete_actor_from_chip(self, entry: dict, *, ask=None) -> str:
        """人物栏按 Delete：t327u 是 = 只这一场；否 = 本集所有场景里同名的都删；取消 = 不动。

        ``ask`` 只给测试用（返回 True / False / None）。返回 "episode" / "scene" / "cancel" / "none"。
        """
        body, _motion = project_manager.split_actor_motion((entry.get("body") or "").strip())
        name = body.strip()
        if not name or project_manager.actor_is_absent(name):
            return "none"
        parent = self.root
        if ask is None:
            answer = messagebox.askyesnocancel(
                "删除", f"删除「{name}」：\n是 = 只删这一场\n否 = 本集所有场景里同名的都删\n取消 = 不删", parent=parent
            )
        else:
            answer = ask(name)
        if answer is None:
            return "cancel"
        if answer:  # t327u: 是 = 只删这一场
            rows = self._scene_actor_rows()
            if len(rows) <= 1:
                messagebox.showinfo("删除", "这一场至少要留下一个讲员或人物。", parent=parent)
                return "none"
            _kept, removed = self._drop_scene_actor(entry)
            if not removed:
                messagebox.showinfo("删除", "这一场的名单里没有这一位。", parent=parent)
                return "none"
            if not self._apply_current_scene_actor_delete(entry):
                return "none"
            self._after_actor_delete()
            return "scene"
        workflow = getattr(self, "workflow", None)
        cur = workflow.get_scene_by_index(self.current_scene_index) if workflow else None
        if not isinstance(cur, dict):
            return "none"
        changed = 0
        kept_last = 0
        self._sync_speaking_widget_to_scene(cur)
        for scene in workflow.scenes_in_story(cur):
            if not isinstance(scene, dict):
                continue
            text = self._actor_text if scene is cur else (scene.get("actor") or "")
            index = project_manager.actor_index_by_name(text, name)
            if not index:
                continue
            if not project_manager.apply_actor_delete(scene, text, index):
                kept_last += 1  # 只剩这一位：整场不动
                continue
            if scene is cur:
                self._actor_text = scene.get("actor") or ""
            changed += 1
        if changed:
            self._show_scene_speaking(cur)
            workflow.save_scenes_to_json()
        self._render_actor_buttons()
        self._after_actor_delete()
        note = f"本集 {changed} 场删掉了「{name}」。"
        if kept_last:
            note += f"\n{kept_last} 场里只有这一位，按「至少留一个讲员或人物」没有删。"
        show_auto_close_popup(self.root, "删除", note, duration_ms=2500)
        return "episode"

    def _after_actor_delete(self) -> None:
        """删除后把焦点放回人物栏第一格，方便继续删。"""
        buttons = getattr(self, "_actor_buttons", None) or []
        if buttons:
            try:
                buttons[0].focus_set()
            except tk.TclError:
                pass

    def _actor_press(self, event) -> None:
        btn = self._actor_chip(event.widget)
        if btn is not None:
            try:
                btn.focus_set()
            except tk.TclError:
                pass
        try:
            self._actor_drag_index = self._actor_buttons.index(btn)
        except ValueError:
            self._actor_drag_index = None
        self._actor_drag_moved = False
        self._actor_drag_x = event.x_root
        self._actor_drag_y = event.y_root

    def _actor_motion(self, event) -> None:
        src = self._actor_drag_index
        buttons = getattr(self, "_actor_buttons", None) or []
        if src is None or not buttons or src >= len(buttons):
            return
        if not self._actor_drag_moved and abs(event.y_root - getattr(self, "_actor_drag_y", event.y_root)) < 6:
            return
        target = None
        best = None
        for i, btn in enumerate(buttons):  # t164u: 一行一个人，上下拖
            center = btn.winfo_rooty() + max(btn.winfo_height(), 1) / 2
            dist = abs(event.y_root - center)
            if best is None or dist < best:
                best = dist
                target = i
        if target is None or target == src:
            return
        self._actor_drag_moved = True
        moved = buttons.pop(src)
        buttons.insert(target, moved)
        self._actor_drag_index = target
        fillers = getattr(self, "_actor_fillers", None) or []
        for w in list(buttons) + list(fillers):
            w.pack_forget()
        for w in list(buttons) + list(fillers):
            w.pack(side=tk.TOP, fill=tk.X, pady=(0, 2))

    def _actor_release(self, event) -> None:
        buttons = getattr(self, "_actor_buttons", None) or []
        index = self._actor_drag_index
        moved = self._actor_drag_moved
        self._actor_drag_index = None
        self._actor_drag_moved = False
        if index is None or index >= len(buttons):
            return
        if getattr(self, "_actor_skip_release", False):
            self._actor_skip_release = False
            return
        if not moved:
            chip = buttons[index]
            pending = getattr(self, "_actor_click_after", None)
            if pending:
                try:
                    self.root.after_cancel(pending)
                except tk.TclError:
                    pass
            self._actor_click_after = self.root.after(280, lambda c=chip: self._actor_single_click(c))
            return
        rows = []
        for btn in buttons:
            row = getattr(btn, "_actor_entry", None)
            if not isinstance(row, dict):
                continue
            row = dict(row)
            body = (row.get("body") or "").strip()
            if row.get("role") == "host" and (not body or project_manager.actor_is_absent(body)):
                continue
            if body:
                rows.append(row)
        self._set_actor_text(project_manager.format_actor_entries(rows), save_scene=True)

    def _actor_double(self, event) -> None:
        self._actor_skip_release = True
        pending = getattr(self, "_actor_click_after", None)
        if pending:
            try:
                self.root.after_cancel(pending)
            except tk.TclError:
                pass
            self._actor_click_after = None
        chip = self._actor_chip(event.widget)
        entry = getattr(chip, "_actor_entry", None) or {}
        self._open_actor_preview(entry)

    def _actor_single_click(self, chip) -> None:
        self._actor_click_after = None
        entry = getattr(chip, "_actor_entry", None) or {}
        path = self._actor_entry_portrait(entry)
        who = getattr(chip, "_actor_label", "") or "这个人"
        body, _motion = project_manager.split_actor_motion((entry.get("body") or "").strip())
        if path:
            self.copy_image_to_clipboard(path, silent=True)
            show_auto_close_popup(self.root, "剪贴板", f"{who} 的参考形象已拷贝", duration_ms=1000)
            return
        if entry.get("role") == "person" and body and not project_manager.actor_is_absent(body):
            show_auto_close_popup(self.root, "剪贴板", f"{who} 没有参考图，没有拷贝", duration_ms=1000)
            return
        self._open_actor_preview(entry)

    def _open_actor_preview(self, entry: dict) -> None:
        if entry.get("role") == "host":
            self._review_actor_host()
            return
        self._review_actor_person((entry.get("body") or "").strip())

    def _actor_entry_portrait(self, entry: dict, scene=None) -> str:
        body, _motion = project_manager.split_actor_motion((entry.get("body") or "").strip())
        if project_manager.actor_is_absent(body):
            return ""
        from utility.actor_version import version_for
        from utility.content_pdf import actor_portrait_path

        version = version_for(scene, body) if isinstance(scene, dict) else self._actor_version(body)
        role = "host" if entry.get("role") == "host" else "person"
        return actor_portrait_path(role, body, self._project_avatar_dir(), self._portrait_style(), version)

    def _portrait_style(self) -> str:
        """找形象图用的画面风格：界面上的场景画面风格 → 项目 visual_style → 上次选的。"""
        var = getattr(self, "scene_visual_style", None)
        try:
            value = (var.get() or "").strip() if var is not None else ""
        except Exception:
            value = ""
        return config.match_visual_style(value) or value or project_manager.current_visual_style()

    # t281: 当前场景上有这些设置就用场景的，没有再用项目的
    PORTRAIT_SCENE_KEYS = ("setting_region", "setting_era", "story_stage", "story_stage_brief", "story_stage_visual",
                           "story_stage_key", "video_width", "video_height")

    def _portrait_gen_context(self) -> dict:
        """t280/t281: 生成肖像（utility/portrait_gen）：本集所有场景 + 当前场景的设置（画面比例、地域 / 时代 / 舞台），
        场景上没有的用项目设置补上；地域 / 时代还没有就用上次选的（LAST_SETTING_*），再没有就让 Strata 按描述推断；
        比例没有就用上次选的画面比例（默认 1080x1920）。风格 = 当前画面风格。"""
        wf = getattr(self, "workflow", None)
        scenes = list(getattr(wf, "scenes", None) or getattr(self, "scenes", None) or [])
        cur = None
        try:
            cur = wf.get_scene_by_index(self.current_scene_index) if wf is not None else None
        except Exception:  # noqa: BLE001
            cur = None
        pc = project_manager.PROJECT_CONFIG if isinstance(project_manager.PROJECT_CONFIG, dict) else {}
        merged = dict(pc)
        if isinstance(cur, dict):
            for k in self.PORTRAIT_SCENE_KEYS:
                if str(cur.get(k) or "").strip():
                    merged[k] = cur[k]
        setting = ""
        try:
            from gui.dl import prompts_notebooklm as _pnb

            # 地域和时代是一对：场景上的和项目的拼起来对不上（例如场景只写了 日本，项目是 明朝），就整对用项目的
            if not _pnb.story_setting_phrase(merged) and _pnb.story_setting_phrase(pc):
                merged["setting_region"], merged["setting_era"] = pc.get("setting_region"), pc.get("setting_era")
            setting = _pnb.story_setting_context(merged)
        except Exception as exc:  # noqa: BLE001
            print(f"生成肖像：读地域 / 时代 / 舞台失败 {exc}")
        ratio = project_manager.video_size_key(merged.get("video_width"), merged.get("video_height"))
        return {"scenes": scenes, "setting": setting, "style": self._portrait_style(), "ratio": ratio}

    def _set_actor_text(self, text: str, *, save_scene: bool = False) -> None:
        self._actor_text = project_manager.normalize_actor_text(text)
        self._render_actor_buttons()
        if not save_scene:
            return
        scene = self.workflow.get_scene_by_index(self.current_scene_index) if getattr(self, "workflow", None) else None
        if not scene:
            return
        old = (scene.get("actor") or "").strip()
        if old == self._actor_text:
            return
        scene["actor"] = self._actor_text
        self.workflow.save_scenes_to_json()

    def _review_actor_host(self) -> None:
        current = project_manager.actor_host_name(self._actor_text)

        def chosen(name: str) -> None:
            self._set_actor_text(project_manager.actor_with_host(self._actor_text, name), save_scene=True)

        host = next(
            (row for row in project_manager.actor_entries(self._actor_text) if row.get("role") == "host"),
            {"role": "host", "label": "讲员", "body": current or "不出现"},
        )
        self.review_project_narrator(current=current, on_confirm=chosen, actor_entry=host)

    @staticmethod
    def _portrait_stem(name: str) -> str:
        stem = (name or "").strip().replace("\\", "/").replace("/", "_")
        for ch in '<>:"|?*':
            stem = stem.replace(ch, "_")
        return stem.strip(" .")

    def _ensure_actor_voice_sample(self, name: str, role: str, picked: str = "") -> str:
        """按预览里选中的声音名生成一句试听，存到 avatar/voice，文件名就是这个声音名。"""
        voice_name = project_manager.resolve_actor_voice(name) or (name or "").strip()
        bits = [part.strip() for part in voice_name.split("/") if part.strip()]
        lang = bits[2].lower() if len(bits) >= 3 else "chinese"
        if lang not in ("chinese", "english"):
            lang = "chinese"
        look = "/".join(bits[:3]) if len(bits) >= 3 else voice_name
        chosen = (picked or "").strip() or config_prompt.chosen_actor_voice(name, role)
        stem = self._portrait_stem(chosen)
        if not stem:
            raise RuntimeError("这一位没有可选的声音")
        folder = os.path.join(config.channel_avatar_library(), "voice")
        os.makedirs(folder, exist_ok=True)
        dest = os.path.join(folder, stem + ".wav")
        if os.path.isfile(dest) and os.path.getsize(dest) > 100:
            return dest
        line = "你好, 请问我能帮你做些什么?" if lang == "chinese" else "Hi how are you doing?"
        service = getattr(self, "speech_service", None)
        if service is None:
            pid = getattr(getattr(self, "workflow", None), "pid", None) or "avatar"
            service = VoiceboxService(pid)
            self.speech_service = service
        from utility.voicebox_speech_service import VOICES, _ensure_voices_for_project

        _ensure_voices_for_project(getattr(service, "pid", "") or "avatar")
        speaker = chosen if any(
            str(row.get("name") or "").strip().lower() == chosen.lower() for row in VOICES
        ) else look
        wav = service.synthesize_speaker_text_to_wav(speaker, line, "en" if lang == "english" else "zh")
        if not wav or not os.path.isfile(wav):
            raise RuntimeError("声音没有生成")
        safe_copy_overwrite(wav, dest)
        return dest

    def _narrator_portrait_path(self, name: str) -> str:
        from utility.content_pdf import actor_portrait_path

        return actor_portrait_path(
            "host", name, self._project_avatar_dir(), self._portrait_style(), self._actor_version(name),
        )

    def _narrator_portrait_dest(self, name: str) -> str:
        return self._person_portrait_dest(name)

    def _project_avatar_dir(self) -> str:
        pid = self.get_pid()
        path = config.get_project_avatar_path(pid)
        os.makedirs(path, exist_ok=True)
        with open(os.path.join(path, ".story-resource"), "a"):
            pass
        return path

    def _narrator_browse_names(self) -> list:
        return [""] + [x for x in config.narrator_person_options() if (x or "").strip()]

    def _project_person_names(self) -> list:
        """这个项目 avatar 目录里的人物，再加上这一场里还没有图片的人物。"""
        found = []
        folder = ""
        try:
            folder = self._project_avatar_dir()
        except Exception:
            folder = ""
        token = config.visual_style_token(self._portrait_style())
        folders = [folder] + ([os.path.join(folder, token)] if folder and token else [])
        for folder in folders:
            if not folder or not os.path.isdir(folder):
                continue
            for fn in sorted(os.listdir(folder)):
                low = fn.lower()
                if not low.endswith(config.AVATAR_IMAGE_EXTS) or ".bak" in low:
                    continue
                stem = os.path.splitext(fn)[0]  # 同一 stem 的 png / jpg / webp 只列一次
                if not stem or stem.startswith("_"):
                    continue
                from utility.actor_version import is_version_stem

                if is_version_stem(stem):
                    continue
                raw = stem.replace("_", "/")
                if raw not in found:
                    found.append(raw)
        try:
            rows = self._scene_actor_rows()
        except Exception:
            rows = []
        for scene in getattr(getattr(self, "workflow", None), "scenes", None) or []:
            if isinstance(scene, dict):
                rows = [*rows, *project_manager.actor_entries(scene.get("actor") or "")]
        for row in rows:
            if row.get("role") != "person":
                continue
            body, _motion = project_manager.split_actor_motion(row.get("body") or "")
            if not body or project_manager.actor_is_absent(body) or body in found:
                continue
            found.append(body)
        return found

    def _current_scene(self):
        workflow = getattr(self, "workflow", None)
        if workflow is None:
            return None
        try:
            return workflow.get_scene_by_index(self.current_scene_index)
        except Exception:
            return None

    def _actor_version(self, name: str) -> int:
        """这一场这个人的肖像版本。故事栏没有场，是 0（基础图）。"""
        from utility.actor_version import version_for

        scene = self._current_scene()
        if not isinstance(scene, dict):
            return 0
        workflow = getattr(self, "workflow", None)
        scenes = getattr(workflow, "scenes", None) if workflow is not None else None
        if scenes:
            from utility.actor_version import assign_scene_versions

            if assign_scene_versions(scenes):
                try:
                    workflow.save_scenes_to_json()
                except Exception:
                    pass
        return version_for(scene, name)

    def _person_portrait_dest(self, name: str) -> str:
        from utility.actor_version import version_stem

        body, _motion = project_manager.split_actor_motion((name or "").strip())
        version = self._actor_version(name)
        stem = version_stem(body, version) if version else self._portrait_stem(body)
        if not stem:
            return ""
        return os.path.join(self._project_avatar_dir(), stem + ".png")

    def _person_portrait_path(self, name: str) -> str:
        from utility.content_pdf import actor_portrait_path

        return actor_portrait_path(
            "person", name, self._project_avatar_dir(), self._portrait_style(), self._actor_version(name),
        )

    @staticmethod
    def _backup_portrait(path: str) -> None:
        if not path or not os.path.isfile(path):
            return
        folder, base = os.path.split(path)
        stem, ext = os.path.splitext(base)
        n = 1
        while True:
            bak = os.path.join(folder, f"{stem}.bak{n}{ext}")
            if not os.path.exists(bak):
                os.replace(path, bak)
                return
            n += 1

    def _remove_portrait_files(self, name: str, path_for, limit: int = 8) -> list:
        """t329u: 删掉 name 关联的肖像：path_for 找到的那张改名 .bakN 备份，一层层删到再也找不到。"""
        removed = []
        for _ in range(limit):
            path = path_for(name) if name else ""
            if not path or not os.path.isfile(path) or path in removed:
                break
            self._backup_portrait(path)
            removed.append(path)
        return removed

    def _project_portrait_candidates(self, name: str, own_path: str = "") -> tuple:
        """Alt+左右只浏览同一故事里的候选肖像。"""
        from utility.portrait_candidates import project_candidates

        try:
            folder = self._project_avatar_dir()
        except Exception:  # noqa: BLE001
            return [], ""
        token = config.visual_style_token(self._portrait_style())
        return project_candidates(folder, token, exclude=[own_path], body=name), "本故事肖像"

    def _review_actor_portrait(self, body: str, kind: str = "new", parent=None) -> str:
        """t329u: 自动提取肖像时给人看这一位（双击人物的同一个窗口），不改这一场的人物栏。

        返回 "ok"（确认 / 关窗）、"deleted"（删除肖像 / Delete 键）、"stop"（停止提取 / Esc）。
        t343u ``kind="replace"``（手动「提取人物肖像」重新提取）：多一个「忽略」，返回 "ignored"；
        Esc / 关窗 = 忽略（原来的肖像保持）。"""
        body, _motion = project_manager.split_actor_motion((body or "").strip())
        if not body:
            return "ok"
        if kind == "replace":
            hint = (
                "Grok 刚从这一场重新提取的肖像：确认（Enter）= 换成这张，原来的改名 .bak 备份；"
                "忽略（Esc / 关窗）= 不要这张，原来的肖像保持不变（原来没有就不留）；"
                "删除肖像（Delete 键）= 新的旧的都不要（都留 .bak 备份）；停止提取 = 忽略这张并停下后面的人。"
            )
            return self._open_portrait_dialog(
                title="人物 · 审核重新提取的肖像",
                names=[body],
                current=body,
                dest_for=self._person_portrait_dest,
                path_for=self._person_portrait_path,
                hint=hint,
                allow_empty=False,
                ask_motion=False,
                actor_entry=None,
                parent=parent,
                review=True,
                ignore=True,
            ) or "ignored"
        what = "已有肖像" if kind == "existing" else "Grok 刚从这一场提取的肖像"
        hint = (
            f"{what}：是这个人吗？确认（或关窗）= 用这张，后面的场景不再问；"
            "删除肖像（Delete 键）= 不要这张"
            + ("，用这一场的图重新提取一次" if kind == "existing" else "，这一场跳过这位")
            + "；停止提取（Esc）= 停止这次自动提取肖像。"
        )
        return self._open_portrait_dialog(
            title="人物 · 审核肖像",
            names=[body],
            current=body,
            dest_for=self._person_portrait_dest,
            path_for=self._person_portrait_path,
            hint=hint,
            allow_empty=False,
            ask_motion=False,
            actor_entry=None,
            parent=parent,
            review=True,
        ) or "ok"

    def _paste_portrait_file(self, dest: str, parent) -> bool:
        """把剪贴板里的图存成 dest。原来有文件就先改名备份。"""
        from PIL import ImageGrab

        if not dest:
            messagebox.showwarning("头像", "先选定一个名字。", parent=parent)
            return False
        clip = ImageGrab.grabclipboard()
        if clip is None:
            messagebox.showwarning("头像", "剪贴板里没有图片。", parent=parent)
            return False
        try:
            if isinstance(clip, list):
                src = next((p for p in clip if p and os.path.isfile(p)), "")
                if not src:
                    messagebox.showwarning("头像", "剪贴板里没有图片。", parent=parent)
                    return False
                img = Image.open(src)
            else:
                img = clip
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGBA")
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            self._backup_portrait(dest)
            img.save(dest, "PNG")
        except Exception as e:
            messagebox.showerror("头像", f"保存失败：{e}", parent=parent)
            return False
        return True

    @staticmethod
    def _speaking_as_host_only(text: str) -> str:
        """讲稿只在开头标一次〈1〉，后面的换人标记去掉，整段都由讲员说。"""
        raw = (text or "").strip()
        if not raw:
            return ""
        from utility.speaking_marks import strip_speaker_marks

        body = strip_speaker_marks(raw, pauses=True)
        lines = []
        for line in body.splitlines():
            piece = " ".join(line.split())
            if piece:
                lines.append(piece)
        body = "\n".join(lines).strip()
        if not body:
            return ""
        return "<1> " + body

    def _force_speaking_to_host(self, scope: str, narrator: str = "") -> None:
        if not getattr(self, "workflow", None):
            return
        narrator = (narrator or "").strip()
        if project_manager.actor_is_absent(narrator):
            narrator = (project_manager.project_narrator() or "").strip()
        if project_manager.actor_is_absent(narrator):
            messagebox.showinfo("全改讲员", "先选定一个讲员。", parent=self.root)
            return
        current = self.workflow.get_scene_by_index(self.current_scene_index)
        if not isinstance(current, dict):
            return
        if hasattr(self, "scene_speaking"):
            project_manager.store_speaking_box_text(current, self.scene_speaking.get("1.0", tk.END))
        if scope == "episode":
            targets = self.workflow.scenes_in_story(current) or [current]
        elif scope == "all":
            targets = [s for s in (self.workflow.scenes or []) if isinstance(s, dict)]
        else:
            targets = [current]
        changed = 0
        actor_changed = 0
        for scene in targets:
            old = (scene.get("speak_action") or "").strip()
            new = self._speaking_as_host_only(old)
            if new != old:
                scene["speak_action"] = new
                changed += 1
            old_actor = (scene.get("actor") or "").strip()
            new_actor = project_manager.normalize_actor_text(
                project_manager.actor_with_host(old_actor, narrator)
            )
            if new_actor != project_manager.normalize_actor_text(old_actor):
                scene["actor"] = new_actor
                actor_changed += 1
        if hasattr(self, "scene_speaking"):
            loading = getattr(self, "_scene_widgets_loading", False)
            self._scene_widgets_loading = True
            try:
                self.scene_speaking.delete("1.0", tk.END)
                self.scene_speaking.insert("1.0", project_manager.speaking_box_text(current))
            finally:
                self._scene_widgets_loading = loading
        self._set_actor_text(current.get("actor") or "")
        self.workflow.save_scenes_to_json()
        if scope == "episode":
            where = "这一集"
        elif scope == "all":
            where = "全部场景"
        else:
            where = "这一场"
        show_auto_close_popup(
            self.root,
            "全改讲员",
            f"已把{where}的讲员换成 {narrator}。讲员改了 {actor_changed} 场，讲稿改了 {changed} 场。",
        )

    def _review_actor_person(self, body: str) -> None:
        raw = (body or "").strip()
        body, _motion = project_manager.split_actor_motion(raw)
        if not body:
            return
        names = self._project_person_names()
        if body not in names:
            names.append(body)
        result = self._open_portrait_dialog(
            title="人物",
            names=names,
            current=body,
            dest_for=self._person_portrait_dest,
            path_for=self._person_portrait_path,
            hint="Ctrl+V 把剪贴板图片存成这个人物。没有就显示没有。人物已经在画面里，拷贝图案直接拷这张图。",
            allow_empty=False,
            ask_motion=False,
            actor_entry={"role": "person", "label": "人物", "body": raw},
        )
        if result == "deleted" and callable(getattr(self, "_forget_portrait_confirmed", None)):
            self._forget_portrait_confirmed(body)  # t329u: 删了肖像就不再算已确认

    def _open_portrait_dialog(
        self,
        *,
        title: str,
        names: list,
        current: str,
        dest_for,
        path_for,
        hint: str,
        allow_empty: bool,
        on_confirm=None,
        ask_motion: bool = False,
        actor_entry: dict | None = None,
        parent=None,
        host_only: bool = False,
        review: bool = False,
        ignore: bool = False,
    ) -> str:
        """头像预览。Ctrl+左／右换人；Alt+左／右换肖像；Ctrl+V 粘贴图片，旧图先备份。拷贝图案。

        t329u：「删除肖像」按钮 / Delete 键删掉当前这一位关联的那张（就是显示的、粘贴写的那张），
        改名成 .bakN 备份。返回 "ok"（确认 / 拷贝图案 / 关窗）、"deleted"（删过肖像）、
        "cancel"（取消 / Esc）；``review=True``（自动提取肖像时的审核）：只看这一位，
        删除后直接关窗返回 "deleted"，取消 / Esc 返回 "stop"（停止这次自动提取）。"""
        if not names:
            return ""
        win = parent or self.root
        current = (current or "").strip()
        try:
            index = names.index(current)
        except ValueError:
            index = 0

        dlg = tk.Toplevel(win)
        dlg.title(title)
        dlg.transient(win)
        dlg.grab_set()
        dlg.resizable(False, False)

        from gui.actor_portrait_widgets import PersonEditBlock, PortraitBrowser

        # t443u: 图放在最上面；Alt+左／右翻候选肖像（人物），不换人
        image_label = ttk.Label(dlg, anchor="center")
        image_label.pack(padx=16, pady=(12, 2), fill=tk.X)
        caption_var = tk.StringVar()
        ttk.Label(dlg, textvariable=caption_var, foreground="#555", wraplength=640).pack(pady=(0, 4))
        browser = PortraitBrowser(image_label, caption_var, size=(480, 560))
        browser.pick_hint = "确认 = 设为这一位的肖像"  # t461u: 没有「用这张」按钮了
        name_var = tk.StringVar()
        ttk.Label(dlg, textvariable=name_var, font=("TkDefaultFont", 12, "bold")).pack(pady=(4, 4))
        opened_motion = ""
        if actor_entry:
            _opened_body, opened_motion = project_manager.split_actor_motion((actor_entry.get("body") or "").strip())
        voice_row = ttk.Frame(dlg)
        voice_row.pack(pady=(0, 8))
        ttk.Label(voice_row, text="声音").pack(side=tk.LEFT, padx=(0, 8))
        voice_var = tk.StringVar()
        voice_box = ttk.Combobox(voice_row, textvariable=voice_var, state="readonly", width=18)
        voice_box.pack(side=tk.LEFT)
        hear_btn = ttk.Button(voice_row, text="听声音")
        hear_btn.pack(side=tk.LEFT, padx=(8, 0))
        # 人物身份与本场表现分开编辑。
        edit_block = PersonEditBlock(dlg, show_note=False)
        edit_block.pack(pady=(0, 8), before=voice_row)
        edit_g, edit_a, edit_r, edit_n, _ = edit_block.vars
        edit_note = tk.StringVar(dlg, value=opened_motion)
        if actor_entry and not review:
            note_row = ttk.Frame(dlg)
            note_row.pack(fill=tk.X, padx=12, pady=(0, 6))
            ttk.Label(note_row, text="本场表现").pack(side=tk.LEFT, padx=(0, 6))
            ttk.Entry(note_row, textvariable=edit_note).pack(side=tk.LEFT, fill=tk.X, expand=True)
            presets = {
                "走进／走出": "开场时不在画面中，走进场景说话，讲完后走出画面",
                "左侧淡入／淡出": "在画面左侧淡入，讲完后在左侧淡出",
                "右侧淡入／淡出": "在画面右侧淡入，讲完后在右侧淡出",
                "中央淡入／淡出": "在画面中央淡入，讲完后在中央淡出",
                "左下圆形小窗": "在画面左下角的圆形小窗中淡入，讲完后淡出",
            }
            preset = ttk.Combobox(note_row, values=tuple(presets), state="readonly", width=17)
            preset.set("进出场预设")
            preset.pack(side=tk.LEFT, padx=(6, 0))

            def insert_preset(_event=None):
                text = edit_note.get().strip()
                for phrase in presets.values():
                    text = text.replace(phrase + "。", "").replace(phrase, "").strip()
                edit_note.set("。".join(part for part in (text.rstrip("。"), presets[preset.get()]) if part))
                preset.set("进出场预设")

            preset.bind("<<ComboboxSelected>>", insert_preset)

        def scene_note():
            return clean_actor_note(edit_note.get().translate(str.maketrans("|;；", "，，，")))

        hint_var = tk.StringVar(value=hint)
        ttk.Label(dlg, textvariable=hint_var, wraplength=640).pack(pady=(0, 8))
        holder = {
            "photo": None,
            "index": index,
            "names": list(names),
            "path_for": path_for,
            "dest_for": dest_for,
            "mode": "host" if ask_motion else "person",
            "override_name": "",
            "voice_ready": False,
            "voice_ident": "",
            "result": "ok",  # t329u: 关窗 = 留下
            "deleted": False,
        }
        person_hint = "Alt+←／→ 本故事 · Ctrl+Alt+←／→ 频道同画风图库\nCtrl+←／→ 换人物 · Ctrl+V 贴图 · 确认保存"
        host_hint = person_hint.replace("换人物", "换讲员")

        def _fill_edit(name: str) -> None:
            edit_block.fill(name)
            name_var.set(edit_block.ident())

        def _person_body_from_fields() -> str:
            return project_manager._with_actor_motion(edit_block.ident(), scene_note())

        def _on_edit_change(*_a) -> None:
            if edit_block.guard or holder.get("mode") != "person" or not holder["names"]:
                return
            ident = format_actor_edit_fields(
                edit_g.get(), edit_a.get(), edit_r.get(), edit_n.get(), ""
            )
            body = _person_body_from_fields()
            original = holder["names"][holder["index"]]
            if actor_entry and actor_entry.get("role") == "person":
                opened, _p = project_manager.split_actor_motion(
                    (actor_entry.get("body") or "").strip()
                )
                if opened == original:
                    original = (actor_entry.get("body") or "").strip() or original
            holder["override_name"] = "" if body == original else body
            if body:
                name_var.set(ident)
            # 只有身份变了才换默认声音；改括号描述不重置已选的声音
            if ident == holder.get("voice_ident"):
                return
            holder["voice_ident"] = ident
            options = list(config_prompt.voice_choices_for_actor(ident or body))
            voice_box.configure(values=options)
            if options:
                voice_box.state(["!disabled"])
                voice_var.set(options[0])
                holder["voice_ready"] = True
            else:
                voice_var.set("")
                voice_box.state(["disabled"])

        edit_block.on_change(_on_edit_change)

        def remember_voice(name: str, voice: str) -> None:
            pc = project_manager.PROJECT_CONFIG
            if not isinstance(pc, dict) or not name or not voice:
                return
            role = "host" if holder.get("mode") == "host" else "person"
            key = config_prompt.actor_voice_storage_key(name, role)
            if not key:
                return
            table = pc.get("actor_voices")
            if not isinstance(table, dict):
                table = {}
                pc["actor_voices"] = table
            if table.get(key) == voice:
                return
            table[key] = voice
            save_project_config(parent=dlg)

        def show_voice(name: str) -> None:
            holder["voice_ready"] = False
            if not name or project_manager.actor_is_absent(name):
                voice_box.configure(values=())
                voice_var.set("")
                voice_box.state(["disabled"])
                return
            role = "host" if holder.get("mode") == "host" else "person"
            options = list(config_prompt.voice_choices_for_actor(name))
            voice_box.configure(values=options)
            if not options:
                voice_var.set("")
                voice_box.state(["disabled"])
                return
            voice_box.state(["!disabled"])
            saved = config_prompt.chosen_actor_voice(name, role)
            voice_var.set(saved if saved in options else options[0])
            holder["voice_ready"] = True
            if len(options) == 1:
                remember_voice(name, options[0])

        def on_voice_picked(_event=None) -> None:
            if not holder.get("voice_ready"):
                return
            names_now = holder["names"]
            if not names_now:
                return
            if holder.get("override_name") and holder.get("mode") == "person":
                return  # t116u: 改了属性的新人物，确认时再记声音
            name = names_now[holder["index"]]
            remember_voice(name, voice_var.get().strip())

        def preview_voice() -> None:
            names_now = holder["names"]
            if not names_now:
                return
            name = holder.get("override_name") or names_now[holder["index"]]
            if not name or project_manager.actor_is_absent(name):
                messagebox.showinfo("听声音", "这一位没有声音。", parent=dlg)
                return
            hear_btn.state(["disabled"])
            role = "host" if holder.get("mode") == "host" else "person"
            picked = voice_var.get().strip()

            def work() -> None:
                try:
                    path = self._ensure_actor_voice_sample(name, role, picked)
                except Exception as exc:
                    err = str(exc)

                    def failed(msg=err) -> None:
                        hear_btn.state(["!disabled"])
                        messagebox.showerror("听声音", msg, parent=dlg)

                    dlg.after(0, failed)
                    return

                def play(sample=path) -> None:
                    hear_btn.state(["!disabled"])
                    try:
                        if not pygame.mixer.get_init():
                            pygame.mixer.init()
                        old = holder.get("preview_channel")
                        if old is not None:
                            old.stop()
                        sound = pygame.mixer.Sound(sample)
                        holder["preview_sound"] = sound
                        holder["preview_channel"] = sound.play()
                    except Exception as exc:
                        messagebox.showerror("听声音", str(exc), parent=dlg)

                dlg.after(0, play)

            threading.Thread(target=work, daemon=True).start()

        hear_btn.configure(command=preview_voice)

        def show_at(i: int) -> None:
            holder["override_name"] = ""
            names_now = holder["names"]
            if not names_now:
                holder["index"] = 0
                name_var.set("还没有人物")
                browser.reset("", (), "", empty_text="还没有人物")
                show_voice("")
                return
            holder["index"] = max(0, min(i, len(names_now) - 1))
            name = names_now[holder["index"]]
            if not name:
                name_var.set("不出现")
                show_voice("")
                browser.reset("", (), "", empty_text="不出现")
                return
            name_var.set(name)
            show_voice(name)
            if holder.get("mode") == "person":
                _fill_edit(name)
                holder["voice_ident"] = format_actor_edit_fields(
                    edit_g.get(), edit_a.get(), edit_r.get(), edit_n.get(), ""
                )
            reset_browser(name)

        def reset_browser(name: str) -> None:
            """t443u: 大图显示这一位现在的肖像；人物（不是审核）可以Alt+左／右翻项目里别的头像图。"""
            path = holder["path_for"](name) if name else ""
            if not review and name:
                cands, source = self._project_portrait_candidates(name, path)
            else:
                cands, source = [], ""
            browser.reset(path or "", cands, source)

        def shift(step: int, library: bool = False) -> str:
            if review:
                return "break"
            names_now = holder["names"]
            name = names_now[holder["index"]] if names_now else ""
            if not name:
                return "break"
            if library:
                from utility.portrait_candidates import channel_style_candidates

                token = config.visual_style_token(self._portrait_style())
                candidates, source = channel_style_candidates(
                    config.channel_avatar_library(), token, name, exclude=[browser.current]
                )
            else:
                candidates, source = self._project_portrait_candidates(name, browser.current)
            browser.step_from(step, candidates, source, library=library)
            return "break"

        def shift_person(step: int) -> str:
            names_now = holder["names"]
            if not review and len(names_now) > 1:
                show_at((holder["index"] + step) % len(names_now))
            return "break"

        def apply_picked(name: str) -> bool:
            """t443u: 正在看的候选图复制成 name 的肖像（原来的改名 .bak 备份；那张图本身不动）。"""
            src = browser.picked()
            if not src or not name or project_manager.actor_is_absent(name):
                return False
            from utility.portrait_candidates import apply_portrait_choice

            dest = holder["dest_for"](name)
            try:
                apply_portrait_choice(src, dest)
            except OSError as exc:
                messagebox.showerror(title, f"设为肖像失败：{exc}", parent=dlg)
                return False
            return True

        def extract_portrait() -> None:
            """t461u: 「提取肖像」：只给这一位人物从当前这一场的 clip_image 重新提取头部肖像（Grok Image，一次）；
            同原来「图片修改 → 提取人物肖像」：已有肖像也重新提取，确认 = 换上（原来的改名 .bak），忽略 = 原来的保持。
            讲员不提取（按钮在讲员时不能按）。Grok 在后台线程跑，审核窗排到主线程。"""
            if holder.get("mode") != "person" or not holder["names"]:
                return
            name = _person_body_from_fields() or holder["names"][holder["index"]]
            body = project_manager.split_actor_motion((name or "").strip())[0]
            if not body or project_manager.actor_is_absent(body) or len([p for p in body.split("/") if p.strip()]) < 4:
                messagebox.showwarning(title, "请先填好人物资料（性别 / 年龄 / 民族 / 名字）。", parent=dlg)
                return
            from utility.file_util import get_file_path

            scene = self.workflow.get_scene_by_index(self.current_scene_index) if self.workflow else None
            image = get_file_path(scene, "clip_image") if isinstance(scene, dict) else ""
            if not image or not os.path.isfile(image):
                messagebox.showinfo(title, "这一场还没有场景图（clip_image），没法提取肖像。", parent=dlg)
                return
            from gui.picture_prompt_dialog import ask_llm_and_account

            dlg.grab_release()
            try:
                picked = ask_llm_and_account(dlg, title="提取肖像（Grok）", fixed_backend="grok")
            finally:
                if dlg.winfo_exists():
                    dlg.grab_set()
            if not picked:
                return
            account = picked[1]
            from utility.actor_portrait_extract import (
                extract_single_actor_portrait,
                format_actor_result_line,
                generate_portrait_with_grok,
            )

            avatar_dir = self._project_avatar_dir()
            style = self._portrait_style()
            extract_btn.state(["disabled"])
            hint_var.set(f"提取肖像 · Grok：{body}…")

            def generate(image_path, actor, prompt):
                return generate_portrait_with_grok(image_path, actor, prompt, account=account)

            def review(actor, _path, kind):
                return self._portrait_review_from_worker(actor, kind, parent=dlg)

            def done(out, error=""):
                if not dlg.winfo_exists():
                    return
                try:
                    dlg.grab_set()
                except tk.TclError:
                    pass
                extract_btn.state(["!disabled"])
                hint_var.set(person_hint)
                if error:
                    messagebox.showwarning(title, f"提取肖像失败：{error}", parent=dlg)
                    return
                if out.get("reason") == "no_scene_clip_image":
                    messagebox.showinfo(title, "这一场的场景图（clip_image）已不可用，没法提取肖像。", parent=dlg)
                    return
                rows = out.get("results") or []
                line = format_actor_result_line(rows[0]) if rows else "没有提取。"
                print(f"提取肖像（{os.path.basename(out.get('source') or image)}）：{line}")
                if holder.get("mode") == "person" and holder["names"]:
                    current = _person_body_from_fields() or holder["names"][holder["index"]]
                    if project_manager.split_actor_motion((current or "").strip())[0] == body:
                        reset_browser(current)  # 确认了就显示新肖像；忽略就还是原来的
                hint_var.set(line)

            def work():
                try:
                    out = extract_single_actor_portrait(
                        scene, body, avatar_dir, style=style, generate=generate, review=review, account=account,
                    )
                except Exception as exc:  # noqa: BLE001
                    self.root.after(0, lambda e=str(exc): done({}, e))
                    return
                self.root.after(0, lambda: done(out))

            threading.Thread(target=work, daemon=True).start()

        def paste(_event=None) -> str:
            names_now = holder["names"]
            if not names_now:
                return "break"
            name = names_now[holder["index"]]
            if not name:
                messagebox.showinfo(title, "不出现的人不用粘贴图片。", parent=dlg)
                return "break"
            if self._paste_portrait_file(holder["dest_for"](name), dlg):
                show_at(holder["index"])
            return "break"

        def process_portrait() -> None:
            from gui.actor_portrait_widgets import choose_portrait_action
            from utility import portrait_gen

            source = browser.picked() or browser.current
            picked = choose_portrait_action(
                dlg, has_image=bool(source and os.path.isfile(source)), can_process=not review
            )
            if picked is None:
                return
            action, backend, backend_label, fyi = picked
            if action == "delete":
                delete_portrait()
                return
            name = holder["names"][holder["index"]] if holder["names"] else ""
            is_host = holder["mode"] == "host"
            body = name if is_host else project_manager.split_actor_motion(
                (_person_body_from_fields() or name or "").strip()
            )[0]
            dest = holder["dest_for"](body) if body else ""
            if not dest or (not is_host and len([part for part in body.split("/") if part.strip()]) < 4):
                messagebox.showwarning(title, "请先选定讲员或填好人物资料。", parent=dlg)
                return
            ctx = self._portrait_gen_context()
            label = "修改肖像" if action == "edit" else "生成肖像"
            portrait_btn.state(["disabled"])
            hint_var.set(f"{label} · {backend_label}…")

            def job():
                if action == "edit":
                    return portrait_gen.edit_portrait(source, dest, fyi=fyi, backend=backend)
                return portrait_gen.generate_portrait(
                    body, ctx.get("scenes") or [], dest,
                    setting=ctx.get("setting") or "", style=ctx.get("style") or "",
                    ratio=ctx.get("ratio") or "", backend=backend, fyi=fyi,
                )

            def done(res):
                portrait_btn.state(["!disabled"])
                if res.get("ok"):
                    current = holder["names"][holder["index"]] if holder["names"] else ""
                    if current == name and (holder["mode"] == "host") == is_host:
                        reset_browser(body)
                    hint_var.set(f"{label}完成：{res.get('path')}")
                else:
                    hint_var.set(person_hint)
                    messagebox.showwarning(title, res.get("error") or f"{label}未完成。", parent=dlg)

            portrait_gen.run_in_background(dlg, job, done)

        def apply_choice(name: str, motion: str) -> None:
            """把打开时的那一格换成现在选定的人。收成性别、年龄段、民族，名字放最后。"""
            role = "host" if holder.get("mode") == "host" else "person"
            bare = (name or "").strip()
            if project_manager.actor_is_absent(bare):
                if role == "host" and actor_entry:
                    self._clear_scene_host(dlg)
                elif on_confirm is not None and role == "host":
                    on_confirm("")
                return
            if role == "person":
                body = bare
                base, existing = project_manager.split_actor_motion(body)
                if motion and not existing:
                    body = project_manager._with_actor_motion(base, motion)
            else:
                body = project_manager.actor_body_with_default_age(bare)
                if motion:
                    base, _old = project_manager.split_actor_motion(body)
                    body = project_manager._with_actor_motion(base, motion)
            opened_id = ""
            if actor_entry and actor_entry.get("role") == "person":
                opened_id, _m = project_manager.split_actor_motion(
                    (actor_entry.get("body") or "").strip()
                )
            new_id, _m = project_manager.split_actor_motion(body)
            if role == "person" and new_id != opened_id and self._scene_has_person(body):
                return
            if actor_entry:
                self._replace_opened_actor(actor_entry, role, body)
                if role == "person" and not review and opened_id and new_id and new_id != opened_id:
                    self._spread_person_identity(opened_id, new_id)
                return
            if on_confirm is not None and role == "host":
                on_confirm(bare)

        def finish() -> None:
            if holder.get("mode") == "person":
                name = _person_body_from_fields()
                if not name:
                    messagebox.showinfo("人物", "先选定一个人物。", parent=dlg)
                    return
                old = holder["names"][holder["index"]] if holder["names"] else ""
                new_id = project_manager.split_actor_motion(name)[0]
                if new_id != old:
                    holder["override_name"] = name
                    _commit_edited_person(name)
                apply_picked(name)
                portrait = holder["path_for"](name) or ""
                if portrait:
                    self.copy_image_to_clipboard(portrait, silent=True)
                elif name and not project_manager.actor_is_absent(name):
                    show_auto_close_popup(self.root, "剪贴板", f"{name} 没有参考图，没有拷贝", duration_ms=1000)
                apply_choice(name, "")
                holder["result"] = "ok"
                dlg.destroy()
                return
            if holder.get("override_name"):
                name = holder["override_name"]
            else:
                names_now = holder["names"]
                name = (names_now[holder["index"]] if names_now else "") or ""
            if not name or project_manager.actor_is_absent(name):
                portrait = ""
            elif holder.get("override_name") and holder.get("mode") == "host":
                portrait = self._narrator_portrait_path(name) or ""
            else:
                portrait = holder["path_for"](name) or ""
            if portrait:
                self.copy_image_to_clipboard(portrait, silent=True)
            elif name and not project_manager.actor_is_absent(name):
                show_auto_close_popup(self.root, "剪贴板", f"{name} 没有参考图，没有拷贝", duration_ms=1000)
            apply_choice(name, scene_note())
            holder["result"] = "ok"
            dlg.destroy()

        def delete_portrait(_event=None):
            """t329u: 删掉当前这一位关联的肖像（改名 .bakN 备份），之后显示「没有头像」。"""
            if _event is not None:
                try:
                    focus = dlg.focus_get()
                except (KeyError, tk.TclError):
                    focus = None
                if isinstance(focus, (tk.Entry, ttk.Entry, ttk.Combobox, tk.Text)):
                    return None  # 在名字框里按 Delete 是删字
            if portrait_btn.instate(["disabled"]):
                return "break"
            names_now = holder["names"]
            name = (names_now[holder["index"]] if names_now else "") or ""
            if not name or project_manager.actor_is_absent(name):
                return "break"
            from utility.content_pdf import project_avatar_folders

            local_dirs = {os.path.normcase(os.path.realpath(folder))
                          for folder in project_avatar_folders(self._project_avatar_dir())}

            def local_portrait(actor_name):
                path = holder["path_for"](actor_name)
                if not path:
                    return ""
                from utility.actor_version import portrait_file_version

                file_ver = portrait_file_version(path)
                scene_ver = self._actor_version(actor_name)
                # 这一场自己没有图、显示的是别的版本时，不能把那一张删掉。
                if file_ver and scene_ver and file_ver != scene_ver:
                    return ""
                folder = os.path.normcase(os.path.dirname(os.path.realpath(path)))
                return path if folder in local_dirs or os.path.dirname(folder) in local_dirs else ""

            removed = self._remove_portrait_files(name, local_portrait)
            if not removed and not review:
                show_auto_close_popup(self.root, title, f"{name} 没有肖像可删", duration_ms=1000)
                return "break"
            holder["deleted"] = True
            if review:
                holder["result"] = "deleted"
                dlg.destroy()
                return "break"
            show_at(holder["index"])
            return "break"

        def cancel() -> None:
            holder["result"] = "stop" if review else ("deleted" if holder["deleted"] else "cancel")
            dlg.destroy()

        def ignore_new() -> None:
            """t343u: 忽略刚重新提取的这张；原来的肖像由调用方改回原名，这里什么文件都不动。"""
            holder["result"] = "ignored"
            dlg.destroy()

        def close_window() -> None:
            if ignore:
                ignore_new()
                return
            holder["result"] = "deleted" if (holder["deleted"] and not review) else "ok"
            dlg.destroy()

        def confirm() -> None:
            """确认：照现在选的这一位写进这一场（声音换了就已经存过），不拷贝图，然后关掉。
            t443u: 正在看候选图时，先把它设为这一位的肖像。"""
            if holder.get("mode") == "person":
                name = _person_body_from_fields()
                if not name:
                    messagebox.showinfo("人物", "先选定一个人物。", parent=dlg)
                    return
                old = holder["names"][holder["index"]] if holder["names"] else ""
                new_id = project_manager.split_actor_motion(name)[0]
                if new_id != old:
                    holder["override_name"] = name
                    _commit_edited_person(name)
                apply_picked(name)
                apply_choice(name, "")
                holder["result"] = "ok"
                dlg.destroy()
                return
            if holder.get("override_name"):
                name = holder["override_name"]
            else:
                names_now = holder["names"]
                name = (names_now[holder["index"]] if names_now else "") or ""
            if browser.picked() and not apply_picked(name):
                return
            apply_choice(name, scene_note())
            holder["result"] = "ok"
            dlg.destroy()

        def _commit_edited_person(new_body: str) -> None:
            """t116u: 改过属性的人物：记下声音；原来的头像拷一份给新名字（新名字还没有头像时）。"""
            remember_voice(new_body, voice_var.get().strip())
            old = holder["names"][holder["index"]] if holder["names"] else ""
            try:
                src = holder["path_for"](old) if old else ""
                if src and not holder["path_for"](new_body):
                    dest = holder["dest_for"](new_body)
                    if dest:
                        import shutil

                        dest = os.path.splitext(dest)[0] + os.path.splitext(src)[1]
                        os.makedirs(os.path.dirname(dest), exist_ok=True)
                        shutil.copy2(src, dest)
            except OSError as exc:
                print(f"⚠️ 人物头像没有拷到新名字：{exc}")

        def add_person() -> None:
            dlg.grab_release()
            try:
                added_body = self._add_manual_scene_person(dlg, actor_entry)
            finally:
                if dlg.winfo_exists():
                    dlg.grab_set()
            if added_body:
                holder["result"] = "ok"
                dlg.destroy()

        def ask_force_host_speaking() -> None:
            if holder.get("mode") != "host":
                return
            dlg.grab_release()
            try:
                picked = askchoice(
                    "讲稿改成讲员",
                    [
                        ("scene", "当前这场"),
                        ("episode", "这一集"),
                        ("all", "全部场景"),
                    ],
                    dlg,
                )
            finally:
                try:
                    dlg.grab_set()
                except tk.TclError:
                    pass
            if not picked:
                return
            if holder.get("override_name"):
                narrator = holder["override_name"]
            else:
                names_now = holder["names"]
                narrator = (names_now[holder["index"]] if names_now else "") or ""
            self._force_speaking_to_host(picked[1], narrator)

        def apply_domain_chrome() -> None:
            if holder["mode"] == "host":
                edit_block.pack_forget()
            elif not edit_block.winfo_ismapped():
                edit_block.pack(pady=(0, 8), before=voice_row)
            if holder["mode"] == "host":
                dlg.title("讲员")
                hint_var.set(host_hint)
                switch_btn.config(text="切换成人物")
                if not force_btn.winfo_ismapped():
                    force_btn.pack(side=tk.LEFT, padx=6, before=confirm_btn)
            else:
                dlg.title("人物")
                hint_var.set(person_hint)
                switch_btn.config(text="切换成讲员")
                force_btn.pack_forget()
            try:  # t461u: 讲员不提取肖像
                extract_btn.state(["disabled"] if holder["mode"] == "host" else ["!disabled"])
            except (NameError, tk.TclError):
                pass
            if not add_btn.winfo_ismapped():
                add_btn.pack(side=tk.LEFT, padx=6, before=confirm_btn)

        def toggle_domain() -> None:
            if holder["mode"] == "host":
                holder["mode"] = "person"
                holder["names"] = self._project_person_names()
                holder["path_for"] = self._person_portrait_path
                holder["dest_for"] = self._person_portrait_dest
                start = 0
                body = ""
                if actor_entry and actor_entry.get("role") == "person":
                    body, _motion = project_manager.split_actor_motion(actor_entry.get("body") or "")
                if body and body in holder["names"]:
                    start = holder["names"].index(body)
            else:
                holder["mode"] = "host"
                holder["names"] = self._narrator_browse_names()
                holder["path_for"] = self._narrator_portrait_path
                holder["dest_for"] = self._narrator_portrait_dest
                current_host = project_manager.project_narrator()
                start = holder["names"].index(current_host) if current_host in holder["names"] else 0
            holder["override_name"] = ""
            apply_domain_chrome()
            show_at(start)

        btns = ttk.Frame(dlg)
        btns.pack(pady=(0, 12))
        ttk.Button(btns, text="拷贝图案", command=finish).pack(side=tk.LEFT, padx=6)
        switch_btn = ttk.Button(btns, text="切换成人物", command=toggle_domain)
        if not host_only and not review:
            switch_btn.pack(side=tk.LEFT, padx=6)
        force_btn = ttk.Button(btns, text="全改讲员", command=ask_force_host_speaking)
        add_btn = ttk.Button(btns, text="增加人物", command=add_person)
        # t461u: 「用这张」去掉（确认也会先把正在看的候选图设为肖像）；同一位置放「提取肖像」（只提取这一位）
        extract_btn = ttk.Button(btns, text="提取肖像", command=extract_portrait)
        if not review:
            extract_btn.pack(side=tk.LEFT, padx=6)
        portrait_btn = ttk.Button(btns, text="肖像处理", command=process_portrait)
        portrait_btn.pack(side=tk.LEFT, padx=6)
        confirm_btn = ttk.Button(btns, text="确认", command=confirm)
        confirm_btn.pack(side=tk.LEFT, padx=6)
        if ignore:
            ttk.Button(btns, text="忽略", command=ignore_new).pack(side=tk.LEFT, padx=6)
        cancel_btn = ttk.Button(btns, text="停止提取" if review else "取消", command=cancel)
        cancel_btn.pack(side=tk.LEFT, padx=6)
        apply_domain_chrome()
        if review:
            add_btn.pack_forget()
            force_btn.pack_forget()
            hint_var.set(hint)

        voice_box.bind("<<ComboboxSelected>>", on_voice_picked)
        image_label.bind("<Button-1>", lambda _e: shift(1))
        image_label.bind("<Button-3>", lambda _e: shift(-1))
        dlg.bind("<Control-Alt-Left>", lambda _e: shift(-1, library=True))
        dlg.bind("<Control-Alt-Right>", lambda _e: shift(1, library=True))
        dlg.bind("<Alt-Left>", lambda _e: shift(-1))
        dlg.bind("<Alt-Right>", lambda _e: shift(1))
        dlg.bind("<Control-Left>", lambda _e: shift_person(-1))
        dlg.bind("<Control-Right>", lambda _e: shift_person(1))
        dlg.bind("<Control-v>", paste)
        # t343u: Enter = 确认（原来调 finish 时多传了一个参数，按 Enter 会报错）；Esc = 忽略（重新提取时）/ 停止 / 取消。
        dlg.bind("<Return>", lambda _e: confirm())
        dlg.bind("<Escape>", lambda _e: ignore_new() if ignore else cancel())
        dlg.bind("<Delete>", delete_portrait)
        dlg.protocol("WM_DELETE_WINDOW", close_window)
        show_at(index)
        dlg.update_idletasks()
        x = win.winfo_rootx() + max(0, (win.winfo_width() - dlg.winfo_reqwidth()) // 2)
        y = win.winfo_rooty() + max(0, (win.winfo_height() - dlg.winfo_reqheight()) // 2)
        dlg.geometry(f"+{x}+{y}")
        dlg.focus_set()
        dlg.wait_window()
        return holder["result"]

    def _scene_actor_rows(self) -> list:
        return project_manager.actor_entries(self._actor_text)

    def _drop_scene_actor(self, entry: dict) -> tuple[list, bool]:
        target_role = (entry or {}).get("role")
        target_body, _motion = project_manager.split_actor_motion((entry or {}).get("body") or "")
        kept = []
        removed = False
        for row in self._scene_actor_rows():
            body, _motion = project_manager.split_actor_motion(row.get("body") or "")
            same = row.get("role") == target_role and (target_role == "host" or body == target_body)
            if same and not removed:
                removed = True
                continue
            kept.append(row)
        return kept, removed

    def _delete_scene_actor(self, entry: dict | None, parent) -> bool:
        if not entry:
            return False
        rows = self._scene_actor_rows()
        if len(rows) <= 1:
            messagebox.showinfo("删除", "这一场至少要留下一个讲员或人物。", parent=parent)
            return False
        kept, removed = self._drop_scene_actor(entry)
        if not removed:
            messagebox.showinfo("删除", "这一场的名单里没有这一位。", parent=parent)
            return False
        if not messagebox.askyesno("删除", "删除这一位？这一场的人物里就没有他了。", parent=parent):
            return False
        return self._apply_current_scene_actor_delete(entry)

    def _scene_actor_delete_index(self, entry: dict) -> int:
        """``_drop_scene_actor`` 删的那一行在 <N> 名单里的位置（从 1 起）。讲员按角色找，人物按全名找。"""
        target_role = (entry or {}).get("role")
        target_body, _motion = project_manager.split_actor_motion((entry or {}).get("body") or "")
        for i, row in enumerate(project_manager.actor_speaker_rows(self._actor_text), start=1):
            body, _motion = project_manager.split_actor_motion(row.get("body") or "")
            if row.get("role") == target_role and (target_role == "host" or body == target_body):
                return i
        return 0

    def _sync_speaking_widget_to_scene(self, scene) -> None:
        if isinstance(scene, dict) and hasattr(self, "scene_speaking"):
            try:
                project_manager.store_speaking_box_text(scene, self.scene_speaking.get("1.0", tk.END))
            except tk.TclError:
                pass

    def _show_scene_speaking(self, scene) -> None:
        if not (isinstance(scene, dict) and hasattr(self, "scene_speaking")):
            return
        loading = getattr(self, "_scene_widgets_loading", False)
        self._scene_widgets_loading = True
        try:
            shown = project_manager.speaking_box_text(scene)
            if self.scene_speaking.get("1.0", tk.END).strip() != shown.strip():
                self.scene_speaking.delete("1.0", tk.END)
                self.scene_speaking.insert("1.0", shown)
        except tk.TclError:
            pass
        finally:
            self._scene_widgets_loading = loading

    def _apply_current_scene_actor_delete(self, entry: dict) -> bool:
        """当前场景删掉 ``entry``：改名单，并按新编号改 speaking 的 <N>（见 ``project_manager.apply_actor_delete``）。"""
        scene = self.workflow.get_scene_by_index(self.current_scene_index) if getattr(self, "workflow", None) else None
        index = self._scene_actor_delete_index(entry)
        if not isinstance(scene, dict) or not index:
            kept, _removed = self._drop_scene_actor(entry)
            self._set_actor_text(project_manager.format_actor_entries(kept), save_scene=True)
            return True
        self._sync_speaking_widget_to_scene(scene)
        if not project_manager.apply_actor_delete(scene, self._actor_text, index):
            return False
        self._set_actor_text(scene.get("actor") or "")
        scene["actor"] = self._actor_text
        self._show_scene_speaking(scene)
        self.workflow.save_scenes_to_json()
        return True

    def _clear_scene_host(self, parent) -> bool:
        """这场没有讲员。从名单里拿掉，不写「不出现」。"""
        people = [
            row for row in self._scene_actor_rows()
            if row.get("role") != "host" and not project_manager.actor_is_absent(row.get("body") or "")
        ]
        if not people:
            messagebox.showinfo("讲员", "这一场至少要留下一个讲员或人物。", parent=parent)
            return False
        self._set_actor_text(project_manager.format_actor_entries(people), save_scene=True)
        return True

    def _spread_person_identity(self, old_body: str, new_body: str) -> int:
        """确认后：本集其他场景里的同一个人，也改成新的性别 / 年龄 / 民族 / 名字。本场表现不动。"""
        workflow = getattr(self, "workflow", None)
        cur = self._current_scene()
        if workflow is None or not isinstance(cur, dict):
            return 0
        scenes = workflow.scenes_in_story(cur) or [
            scene for scene in (getattr(workflow, "scenes", None) or []) if isinstance(scene, dict)
        ]
        changed = 0
        project_manager.apply_person_identity(cur, old_body, new_body)
        for scene in scenes:
            if scene is cur or not isinstance(scene, dict):
                continue
            if project_manager.apply_person_identity(scene, old_body, new_body):
                changed += 1
        if changed:
            workflow.save_scenes_to_json()
            print(f"人物：同一人的身份已同步到本集另外 {changed} 场。")
        return changed

    def _replace_opened_actor(self, entry: dict | None, role: str, body: str) -> None:
        """把打开预览时的那一格换成现在这个人，位置不动。换成讲员时，原来的讲员让开。"""
        role = "host" if role == "host" else "person"
        body = (body or "").strip() or "不出现"
        target_role = (entry or {}).get("role")
        target_body, _motion = project_manager.split_actor_motion((entry or {}).get("body") or "")
        rows = []
        replaced = False
        for row in self._scene_actor_rows():
            row_body, _motion = project_manager.split_actor_motion(row.get("body") or "")
            same = row.get("role") == target_role and (target_role == "host" or row_body == target_body)
            if same and not replaced:
                rows.append({"role": role, "label": "讲员" if role == "host" else "人物", "body": body})
                replaced = True
                continue
            if role == "host" and row.get("role") == "host":
                continue
            rows.append(row)
        if not replaced:
            if role == "person" and self._scene_has_person(body):
                return
            rows.append({"role": role, "label": "讲员" if role == "host" else "人物", "body": body})
        self._set_actor_text(project_manager.format_actor_entries(rows), save_scene=True)

    def _scene_has_person(self, body: str) -> bool:
        want, _motion = project_manager.split_actor_motion(project_manager.actor_body_with_default_age(body))
        if not want or project_manager.actor_is_absent(want):
            return False
        for row in self._scene_actor_rows():
            if row.get("role") != "person":
                continue
            got, _motion = project_manager.split_actor_motion(row.get("body") or "")
            if got == want:
                return True
        return False

    def _ask_manual_person(self, parent) -> str:
        """手工加一位人物。名字可空，有名字就写在最后。"""
        box = tk.Toplevel(parent)
        box.title("增加人物")
        box.transient(parent)
        box.resizable(False, False)
        result = {"body": ""}
        gender = tk.StringVar(value="woman")
        bucket = tk.StringVar(value="mature")
        race = tk.StringVar(value="chinese")
        person_name = tk.StringVar()

        frm = ttk.Frame(box, padding=12)
        frm.pack()
        ttk.Label(frm, text="男女").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Combobox(frm, textvariable=gender, values=("woman", "man"), state="readonly", width=18).grid(
            row=0, column=1, sticky="w"
        )
        ttk.Label(frm, text="年龄段").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Combobox(
            frm,
            textvariable=bucket,
            values=("kids", "youth", "teenager", "mature", "senior"),
            state="readonly",
            width=18,
        ).grid(row=1, column=1, sticky="w")
        ttk.Label(frm, text="中英").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Combobox(frm, textvariable=race, values=("chinese", "english"), state="readonly", width=18).grid(
            row=2, column=1, sticky="w"
        )
        ttk.Label(frm, text="名字").grid(row=3, column=0, sticky="w", pady=4)
        ttk.Entry(frm, textvariable=person_name, width=20).grid(row=3, column=1, sticky="w")
        ttk.Label(frm, text="可以不填。有名字就写在最后。").grid(row=3, column=2, sticky="w", padx=8)
        ttk.Label(
            frm,
            text="加上之后可以拖到第几位。没有图片时不带参考图。双击这位，Ctrl+V 可以贴上形象。",
            wraplength=360,
        ).grid(row=4, column=0, columnspan=3, sticky="w", pady=(8, 0))

        available = tuple(name for name in self._project_person_names() if not self._scene_has_person(name))
        existing = tk.StringVar(box)
        if available:
            ttk.Label(frm, text="现有人物").grid(row=6, column=0, sticky="w", pady=(10, 4))
            picker = ttk.Combobox(frm, textvariable=existing, values=available, state="readonly", width=32)
            picker.grid(row=6, column=1, columnspan=2, sticky="w", pady=(10, 4))

            def select_existing(_event=None):
                fields = parse_actor_edit_fields(existing.get())
                gender.set(fields["gender"])
                bucket.set(fields["age"])
                race.set(fields["race"])
                person_name.set(fields["name"])

            def step_existing(delta):
                index = picker.current()
                picker.current((index + delta if index >= 0 else 0) % len(available))
                select_existing()
                return "break"

            picker.bind("<<ComboboxSelected>>", select_existing)
            box.bind("<Control-Left>", lambda _e: step_existing(-1))
            box.bind("<Control-Right>", lambda _e: step_existing(1))
            picker.current(0)
            select_existing()

        def ok() -> None:
            body = (
                f"{gender.get().strip() or 'woman'}/"
                f"{bucket.get().strip() or 'mature'}/"
                f"{race.get().strip() or 'chinese'}"
            )
            who = person_name.get().strip()
            if who:
                body = f"{body}/{who}"
            result["body"] = body
            box.destroy()

        btns = ttk.Frame(frm)
        btns.grid(row=5, column=0, columnspan=3, pady=(12, 0))
        ttk.Button(btns, text="加上", command=ok).pack(side=tk.LEFT, padx=6)
        ttk.Button(btns, text="取消", command=box.destroy).pack(side=tk.LEFT, padx=6)
        box.bind("<Return>", lambda _e: ok())
        box.bind("<Escape>", lambda _e: box.destroy())
        box.protocol("WM_DELETE_WINDOW", box.destroy)
        box.wait_visibility()
        box.grab_set()
        box.focus_set()
        box.wait_window()
        return result["body"]

    def _present_actor_rows(self) -> list:
        return [
            row for row in self._scene_actor_rows()
            if not project_manager.actor_is_absent(row.get("body") or "")
        ]

    def _actor_slot_index(self, entry: dict | None) -> int:
        rows = self._scene_actor_rows()
        if not rows:
            return -1
        if not entry:
            return len(rows) - 1
        target_role = entry.get("role")
        target_body, _motion = project_manager.split_actor_motion(entry.get("body") or "")
        for index, row in enumerate(rows):
            body, _motion = project_manager.split_actor_motion(row.get("body") or "")
            same = row.get("role") == target_role and (target_role == "host" or body == target_body)
            if same:
                return index
        return len(rows) - 1

    def _add_manual_scene_person(self, parent, after_entry: dict | None = None) -> str | None:
        scene = self.workflow.get_scene_by_index(self.current_scene_index) if getattr(self, "workflow", None) else None
        if not scene:
            messagebox.showinfo("增加人物", "先打开一场。", parent=parent)
            return
        body = self._ask_manual_person(parent)
        if not body:
            return
        rows = list(self._scene_actor_rows())
        present = self._present_actor_rows()
        new_row = {"role": "person", "label": "人物", "body": body}
        current_index = self._actor_slot_index(after_entry)
        present_index_of_current = None
        seen = 0
        for index, row in enumerate(rows):
            if project_manager.actor_is_absent(row.get("body") or ""):
                continue
            if index == current_index:
                present_index_of_current = seen
            seen += 1
        choices = []
        for index, row in enumerate(present):
            who, _motion = project_manager.split_actor_motion(row.get("body") or "")
            mark = "（当前）" if index == present_index_of_current else ""
            choices.append((f"slot{index}", f"替换第{index + 1}位{mark}：{who}"))
        if len(present) >= 4:
            choices.append(("append", "放在最后，换掉第四个"))
        else:
            choices.append(("append", "放在最后"))
        picked = askchoice("新的人放在哪里", choices, parent)
        if not picked:
            return
        place = picked[1]
        if place == "append":
            if len(present) >= 4:
                seen = 0
                for index, row in enumerate(rows):
                    if project_manager.actor_is_absent(row.get("body") or ""):
                        continue
                    seen += 1
                    if seen == 4:
                        rows[index] = new_row
                        break
            else:
                rows.append(new_row)
        elif place.startswith("slot"):
            try:
                slot = int(place[4:])
            except ValueError:
                return
            seen = 0
            for index, row in enumerate(rows):
                if project_manager.actor_is_absent(row.get("body") or ""):
                    continue
                if seen == slot:
                    rows[index] = new_row
                    break
                seen += 1
        self._set_actor_text(project_manager.format_actor_entries(rows), save_scene=True)
        return body

    def _ask_apply_narrator_to_all_scenes(self, name: str, parent=None) -> None:
        """上面的讲员换了以后，问要不要把每一场已有的讲员换成这一位。"""
        workflow = getattr(self, "workflow", None)
        scenes = [s for s in (getattr(workflow, "scenes", None) or []) if isinstance(s, dict)]
        if not scenes:
            return
        target = (name or "").strip()
        if project_manager.actor_is_absent(target):
            target = ""
        pending = []
        for scene in scenes:
            old = (scene.get("actor") or "").strip()
            if not project_manager.actor_host_name(old):
                continue
            new = project_manager.actor_with_host(old, target)
            if new == old:
                continue
            pending.append((scene, new))
        if not pending:
            return
        who = target or "不出现"
        ok = messagebox.askyesno(
            "讲员",
            f"上面的讲员已换成 {who}。\n要把每一场里的讲员都换成这一位吗？\n有 {len(pending)} 场会改。人物不动。",
            parent=parent or self.root,
        )
        if not ok:
            return
        for scene, new in pending:
            scene["actor"] = new
        workflow.save_scenes_to_json()
        current = None
        try:
            current = workflow.get_scene_by_index(self.current_scene_index)
        except Exception:
            current = None
        if isinstance(current, dict):
            self._set_actor_text(current.get("actor") or "")

    def review_project_narrator(self, current: str | None = None, on_confirm=None, actor_entry=None, parent=None) -> None:
        """Alt+左／右翻讲员头像。默认写回项目 narrator；传入 on_confirm 则交给调用方。"""
        win = parent or self.root
        pc = project_manager.PROJECT_CONFIG
        if parent is None and not isinstance(pc, dict):
            messagebox.showwarning("讲员", "请先加载或创建项目。", parent=win)
            return
        names = [""] + [x for x in config.narrator_person_options() if (x or "").strip()]
        if len(names) == 1:
            messagebox.showwarning("讲员", "voices.json 里没有可选讲员。", parent=win)
            return
        if current is None:
            current = project_manager.project_narrator()

        def chosen(name: str) -> None:
            if on_confirm is not None:
                on_confirm(name)
                return
            if isinstance(pc, dict):
                pc["narrator"] = name
            project_manager.LAST_NARRATOR = name
            save_project_config(parent=win)
            self._refresh_narrator_button(name)
            self.root.after(10, lambda n=name: self._ask_apply_narrator_to_all_scenes(n))

        self._open_portrait_dialog(
            title="讲员",
            names=names,
            current=(current or "").strip(),
            dest_for=self._narrator_portrait_dest,
            path_for=self._narrator_portrait_path,
            hint="Ctrl+←／→ 换讲员 · 确认保存",
            allow_empty=True,
            on_confirm=chosen,
            ask_motion=True,
            actor_entry=actor_entry,
            parent=win,
            host_only=parent is not None,
        )

    def _scene_actor_defined(self, scene: dict) -> bool:
        for row in project_manager.actor_entries(scene.get("actor") or ""):
            body = (row.get("body") or "").strip()
            if body and not project_manager.actor_is_absent(body):
                return True
        return False

    def _ensure_default_actor(self, scene: dict) -> None:
        """人物名单是空的时候，放上第一个讲员，后面的文字都归 <1>。"""
        if self._scene_actor_defined(scene):
            return
        names = self._span_voice_names()
        voice = names[0] if names else "woman/mature/chinese"
        scene["actor"] = f"H {voice}"  # t280: 讲员写 H


# verbatim references to WorkflowGUI.<attr> in the methods above resolve to this mixin
WorkflowGUI = ActorsMixin
