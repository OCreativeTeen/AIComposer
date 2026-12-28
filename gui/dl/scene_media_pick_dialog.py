"""新建项目前：场景时间和音频/视频对不上时，让用户选一份媒体。"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk


def ask_scene_media(parent, files: list[dict], reason: str) -> dict | None:
    """列出音频和视频。返回选中的那一项；取消返回 None。"""
    if not files:
        return None
    choice = {"item": None}
    dlg = tk.Toplevel(parent)
    dlg.title("选择音频或视频")
    dlg.transient(parent)
    dlg.resizable(False, False)
    body = ttk.Frame(dlg, padding=14)
    body.pack(fill=tk.BOTH, expand=True)
    ttk.Label(
        body,
        text=reason or "场景时间和现有音频、视频的长度对不上。请选一份，按场景数目等分。",
        wraplength=520,
        justify=tk.LEFT,
    ).pack(anchor="w", pady=(0, 10))

    def pick(item):
        choice["item"] = item
        dlg.destroy()

    for item in files:
        kind = "音频" if item.get("kind") == "audio" else "视频"
        duration = float(item.get("duration") or 0.0)
        label = f"{kind}  {item.get('name') or ''}    {duration:.2f} 秒"
        ttk.Button(body, text=label, command=lambda it=item: pick(it)).pack(fill=tk.X, pady=3)

    ttk.Button(body, text="取消", command=dlg.destroy).pack(anchor="e", pady=(10, 0))
    dlg.protocol("WM_DELETE_WINDOW", dlg.destroy)
    dlg.grab_set()
    parent.wait_window(dlg)
    return choice["item"]
