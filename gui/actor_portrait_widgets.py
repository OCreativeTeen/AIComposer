# -*- coding: utf-8 -*-
"""t443u: 人物窗共用的部件（魔法工作流「人物」窗 wf_actors._open_portrait_dialog 和 STORY 预览的人物窗都用这一份）。

- PersonEditBlock：性别 / 年龄 / 民族 / 名字 一行，下一行「括号描述」（可写）。
- PortraitBrowser：最上面的大图；Alt+左／右翻候选肖像（第 0 张 = 这一位现在的肖像），不换人。
"""
from __future__ import annotations

import os
import tkinter as tk
import tkinter.ttk as ttk

from utility.actor_edit_fields import (
    ACTOR_AGES,
    ACTOR_GENDERS,
    ACTOR_RACES,
    actor_edit_combo_values,
    format_actor_edit_fields,
    parse_actor_edit_fields,
)


class PersonEditBlock(ttk.Frame):
    """性别 / 年龄 / 民族 / 名字，下一行括号描述。和工作流人物窗同一套拆分 / 拼回（utility.actor_edit_fields）。"""

    def __init__(self, master, *, show_note=True, **kw):
        super().__init__(master, **kw)
        self.g, self.a, self.r = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.n, self.note = tk.StringVar(), tk.StringVar()
        self.guard = False
        self.boxes = {}
        row = ttk.Frame(self)
        row.pack()
        for lab, var, vals, w, key in (
            ("性别", self.g, ACTOR_GENDERS, 8, "g"),
            ("年龄", self.a, ACTOR_AGES, 12, "a"),
            ("民族", self.r, ACTOR_RACES, 10, "r"),
        ):
            ttk.Label(row, text=lab).pack(side=tk.LEFT, padx=(0, 4))
            box = ttk.Combobox(row, textvariable=var, values=vals, state="normal", width=w)
            box.pack(side=tk.LEFT, padx=(0, 10))
            self.boxes[key] = box
        ttk.Label(row, text="名字").pack(side=tk.LEFT, padx=(0, 4))
        name_entry = ttk.Entry(row, textvariable=self.n, width=14)
        name_entry.pack(side=tk.LEFT)
        self.identity_inputs = (*self.boxes.values(), name_entry)
        if show_note:
            note_row = ttk.Frame(self)
            note_row.pack(pady=(4, 0), fill=tk.X)
            ttk.Label(note_row, text="括号描述").pack(side=tk.LEFT, padx=(0, 4))
            ttk.Entry(note_row, textvariable=self.note, width=52).pack(side=tk.LEFT, fill=tk.X, expand=True)

    @property
    def vars(self) -> tuple:
        return self.g, self.a, self.r, self.n, self.note

    def fill(self, body: str) -> dict:
        fields = parse_actor_edit_fields(body)
        self.guard = True
        try:
            self.g.set(fields["gender"])
            self.a.set(fields["age"])
            self.r.set(fields["race"])
            self.n.set(fields["name"])
            self.note.set(fields["note"])
            self.boxes["g"].configure(values=actor_edit_combo_values(ACTOR_GENDERS, fields["gender"]))
            self.boxes["a"].configure(values=actor_edit_combo_values(ACTOR_AGES, fields["age"]))
            self.boxes["r"].configure(values=actor_edit_combo_values(ACTOR_RACES, fields["race"]))
        finally:
            self.guard = False
        return fields

    def body(self) -> str:
        return format_actor_edit_fields(self.g.get(), self.a.get(), self.r.get(), self.n.get(), self.note.get())

    def ident(self) -> str:
        """不含括号描述（身份：性别/年龄/民族/名字）。"""
        return format_actor_edit_fields(self.g.get(), self.a.get(), self.r.get(), self.n.get(), "")

    def on_change(self, callback) -> None:
        def _cb(*_a):
            if not self.guard:
                callback()

        for v in self.vars:
            v.trace_add("write", _cb)


def choose_portrait_backend(parent) -> tuple[str, str] | None:
    """Return the selected backend and its label."""
    from gui.choice_dialog import askchoice

    had_grab = parent.grab_current() == parent
    try:
        picked = askchoice(
            "选择肖像生成方式",
            [("gemini", "Gemini"), ("comfyui", "ComfyUI（Qwen）")],
            parent=parent,
        )
    finally:
        if had_grab and parent.winfo_exists():
            parent.grab_set()
    if picked is None:
        return None
    label, backend = picked
    return backend, label


class PortraitBrowser:
    """最上面的大图 + 一行说明。Alt+左／右翻：第 0 张 = 这一位现在的肖像，后面是候选图。不换人。"""

    def __init__(self, image_label, caption_var, size=(480, 560)):
        self.label = image_label
        self.caption = caption_var
        self.size = size
        self.photo = None
        self.current = ""
        self.items: list = []
        self.source = ""
        self.pos = -1
        self.empty_text = "没有头像"
        self.shortcut = "Alt+←／→"
        self.pick_hint = "「用这张」或确认 = 设为这一位的肖像"  # t461u: 人物窗没有「用这张」了，改成只写确认

    def reset(self, current: str, candidates=(), source: str = "", empty_text: str = "没有头像") -> None:
        self.shortcut = "Alt+←／→"
        self.current = current or ""
        self.items = [p for p in (candidates or []) if p]
        self.source = source or ""
        self.pos = -1
        self.empty_text = empty_text
        self.show()

    def step(self, delta: int) -> bool:
        """翻一张；没有候选就什么都不做，返回 False。"""
        if not self.items:
            return False
        n = len(self.items) + 1
        self.pos = (self.pos + 1 + delta) % n - 1
        self.show()
        return True

    def step_from(self, delta: int, candidates, source: str, *, library: bool = False) -> bool:
        items = [path for path in candidates if path]
        if self.source != source or self.items != items:
            self.items, self.source, self.pos = items, source, -1
        self.shortcut = "Ctrl+Alt+←／→" if library else "Alt+←／→"
        if not self.step(delta):
            self.show()
            return False
        return True

    def picked(self) -> str:
        """正在看的候选图（不是现在的肖像）；没有返回 ""。"""
        return self.items[self.pos] if 0 <= self.pos < len(self.items) else ""

    def show(self) -> None:
        path = self.picked() or (self.current if self.pos < 0 else "")
        n = len(self.items)
        more = f"    {self.shortcut} 翻 {n} 张候选（{self.source}）" if n else "    （没有候选图）"
        if self.pos < 0:
            text = ("现在的肖像：" + os.path.basename(self.current)) if self.current else self.empty_text
            self.caption.set(text + more)
        else:
            self.caption.set(f"候选 {self.pos + 1}/{n}（{self.source}）：{os.path.basename(path)}"
                             "    " + self.pick_hint)
        if not path or not os.path.isfile(path):
            self.photo = None
            self.label.configure(image="", text=self.empty_text if self.pos < 0 else os.path.basename(path or ""))
            return
        try:
            from PIL import Image, ImageTk

            with Image.open(path) as im:
                img = im.copy()
            img.thumbnail(self.size, Image.Resampling.LANCZOS)
            self.photo = ImageTk.PhotoImage(img)
            self.label.configure(image=self.photo, text="")
        except Exception:  # noqa: BLE001
            self.photo = None
            self.label.configure(image="", text=os.path.basename(path))


def choose_portrait_action(parent, *, has_image, can_process):
    """Collect an explicit action, backend and optional portrait instructions."""
    from tkinter import messagebox

    dialog = tk.Toplevel(parent)
    dialog.title("肖像处理")
    dialog.transient(parent)
    panel = ttk.Frame(dialog, padding=12)
    panel.pack(fill="both", expand=True)
    action = tk.StringVar(dialog, "edit" if can_process and has_image else
                          "generate" if can_process else "delete")
    backend = tk.StringVar(dialog, "gemini")
    # 2026-12-08b: 原来的 MOSS 选项换成 SeedVR2（ASUS2060）。SeedVR2 只能增强修复已有的肖像，不能凭空生成：
    # 「修改肖像」= 增强修复当前肖像（不用 FYI）；「生成肖像」选它会提示换 Gemini / Qwen。
    labels = {"gemini": "Gemini", "seedvr2": "ComfyUI SeedVR2（只增强修复已有肖像）",
              "comfyui": "ComfyUI Qwen Image Editor"}
    result = None
    options = ttk.Frame(panel)
    options.pack(anchor="w")
    for value, label, enabled in (
        ("generate", "生成肖像", can_process),
        ("edit", "修改肖像", can_process and has_image),
        ("delete", "删除肖像", True),
    ):
        button = ttk.Radiobutton(options, text=label, value=value, variable=action)
        button.pack(side="left", padx=(0, 12))
        if not enabled:
            button.state(["disabled"])
    providers = ttk.LabelFrame(panel, text="生图后端", padding=6)
    providers.pack(fill="x", pady=8)
    from utility.comfy_image_health import backend_available

    blocked = set()
    if not backend_available("seedvr2"):
        blocked.add("seedvr2")
    if not backend_available("comfyui"):
        blocked.add("comfyui")
    if backend.get() in blocked:
        backend.set("gemini")
    radios = []
    for value, label in labels.items():
        radio = ttk.Radiobutton(providers, text=label, value=value, variable=backend)
        radio.pack(side="left", padx=4)
        radios.append((value, radio))
    ttk.Label(panel, text="FYI（例如：把现代衣服换成明代官服）").pack(anchor="w")
    instructions = tk.Text(panel, width=56, height=3, wrap="word")
    instructions.pack(fill="x")

    def refresh(*_):
        disabled = action.get() == "delete"
        for value, radio in radios:
            radio.state(["disabled"] if disabled or value in blocked else ["!disabled"])
        instructions.configure(state="disabled" if disabled else "normal")

    def confirm():
        nonlocal result
        task = action.get()
        fyi = instructions.get("1.0", "end-1c").strip()
        if backend.get() == "seedvr2" and task == "generate":
            messagebox.showwarning(
                "肖像处理",
                "SeedVR2 只能增强修复已有的肖像，不能凭空生成。\n请改选 Gemini / ComfyUI Qwen 来生成，"
                "或选「修改肖像」让 SeedVR2 增强修复当前这张。", parent=dialog)
            return
        if task == "edit" and not fyi and backend.get() != "seedvr2":
            messagebox.showwarning("肖像处理", "请在 FYI 写明要修改的内容。", parent=dialog)
            instructions.focus_set()
            return
        if task == "delete" and not messagebox.askyesno("肖像处理", "删除当前人物的已存肖像？", parent=dialog):
            return
        result = (task, backend.get(), labels[backend.get()], fyi)
        dialog.destroy()

    buttons = ttk.Frame(panel)
    buttons.pack(anchor="e", pady=(8, 0))
    ttk.Button(buttons, text="确定", command=confirm).pack(side="left", padx=4)
    ttk.Button(buttons, text="取消", command=dialog.destroy).pack(side="left")
    action.trace_add("write", refresh)
    refresh()
    dialog.bind("<Escape>", lambda _: dialog.destroy())
    dialog.grab_set()
    dialog.focus_set()
    try:
        parent.wait_window(dialog)
    finally:
        if parent.winfo_exists():
            parent.grab_set()
    return result
