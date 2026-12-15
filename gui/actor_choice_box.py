"""本场人物逐条勾选。有肖像的默认勾上；没有肖像的列出来，但是不能勾。"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk


def pack_actor_checks(parent, rows, *, on_change=None):
    """在 parent 里按顺序放勾选框。返回 (known_keys, chosen_keys)。

    chosen_keys 是当时勾上的 key。没有肖像的不在里面。
    """
    chosen_vars = {}
    parent.actor_live_buttons = []
    parent.actor_locked_buttons = []
    for row in rows or []:
        has = bool(row.get("has_portrait"))
        var = tk.BooleanVar(value=has)
        btn = ttk.Checkbutton(parent, text=str(row.get("label") or ""), variable=var)
        if not has:
            btn.state(["disabled"])
            var.set(False)
            parent.actor_locked_buttons.append(btn)
        else:
            parent.actor_live_buttons.append(btn)
        btn.pack(anchor=tk.W, padx=(12, 0))
        if has:
            chosen_vars[row["key"]] = var
            if on_change is not None:
                var.trace_add("write", on_change)
    if not rows:
        ttk.Label(parent, text="这一场没有人物", foreground="gray").pack(anchor=tk.W, padx=(12, 0))
    known = [row["key"] for row in rows or [] if row.get("key")]

    def chosen():
        return [key for key, var in chosen_vars.items() if var.get()]

    return known, chosen
