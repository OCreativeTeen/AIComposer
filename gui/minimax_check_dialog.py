"""启动时弹出 MiniMax 自检报告。选继续才进入程序。"""
import threading
import tkinter as tk
from tkinter import ttk

from utility.minimax_check import check_minimax_machines


def ask_minimax_continue(parent) -> bool:
    """查 ping 和 tela，给报告。继续返回 True，关掉或先去检查机器返回 False。"""
    dlg = tk.Toplevel(parent)
    dlg.title("启动自检")
    dlg.resizable(False, False)
    try:
        dlg.attributes("-topmost", True)
    except tk.TclError:
        pass
    box = ttk.Frame(dlg, padding=16)
    box.pack(fill=tk.BOTH, expand=True)
    status = ttk.Label(box, text="正在检查 MiniMax 机器，以及图片处理的 ComfyUI……", wraplength=460)
    status.pack(anchor=tk.W)
    body = ttk.Frame(box)
    body.pack(anchor=tk.W, fill=tk.X, pady=(10, 8))
    summary = ttk.Label(box, text="", wraplength=460, justify=tk.LEFT)
    summary.pack(anchor=tk.W, pady=(0, 12))
    buttons = ttk.Frame(box)
    buttons.pack(anchor=tk.E)
    choice = {"go": False}

    def place() -> None:
        dlg.update_idletasks()
        width = max(dlg.winfo_width(), 520)
        height = max(dlg.winfo_height(), 220)
        x = max(0, (dlg.winfo_screenwidth() - width) // 2)
        y = max(0, (dlg.winfo_screenheight() - height) // 2)
        dlg.geometry(f"+{x}+{y}")
        try:
            dlg.lift()
            dlg.focus_force()
        except tk.TclError:
            pass

    def stop(go: bool) -> None:
        choice["go"] = go
        try:
            dlg.grab_release()
        except tk.TclError:
            pass
        dlg.destroy()

    def show(report) -> None:
        try:
            if not dlg.winfo_exists():
                return
        except tk.TclError:
            return
        status.config(text="机器的情况：")
        for child in body.winfo_children():
            child.destroy()
        for row in report.get("machines") or []:
            color = "#0a5" if row.get("ok") else "#a30"
            ping = "通" if row.get("ping_ok") else "不通"
            if row.get("ping_ok") and row.get("ping_ms") is not None:
                ping += f"，{row['ping_ms']} 毫秒"
            if row.get("role") == "ltx25":
                text = (
                    f"{row.get('name')}（LTX-2.5 配说话唱歌）    {row.get('host')}\n"
                    f"ping：{ping}\n"
                    f"ComfyUI（LTX-2.5）：{row.get('comfy')}"
                )
            else:
                text = (
                    f"{row.get('name')}    {row.get('host')}\n"
                    f"ping：{ping}\n"
                    f"tela：{row.get('tela')}\n"
                    f"ComfyUI：{row.get('comfy')}"
                )
            ttk.Label(body, text=text, foreground=color, justify=tk.LEFT).pack(anchor=tk.W, pady=(0, 8))
            print("🔍 " + text.replace("\n", " | "))
        image = report.get("image") if isinstance(report.get("image"), dict) else None
        if image:
            color = "#0a5" if image.get("ok") else "#a30"
            ping = "通" if image.get("ping_ok") else "不通"
            if image.get("ping_ok") and image.get("ping_ms") is not None:
                ping += f"，{image['ping_ms']} 毫秒"
            text = (
                f"{image.get('name')}    {image.get('host')}\n"
                f"ping：{ping}\n"
                f"ComfyUI：{'通' if image.get('comfy_ok') else '连不上'}\n"
                f"Qwen 改图：{image.get('qwen_line')}\n"
                f"SeedVR2 增强修复：{image.get('seedvr2_line')}"
            )
            ttk.Label(body, text=text, foreground=color, justify=tk.LEFT).pack(anchor=tk.W, pady=(0, 8))
            print("🔍 " + text.replace("\n", " | "))
        bits = [str(report.get("summary") or "").strip(), str((image or {}).get("summary") or "").strip()]
        summary.config(text="\n".join(bit for bit in bits if bit))
        print("🔍 " + " | ".join(bit for bit in bits if bit))
        ttk.Button(buttons, text="先去检查机器", command=lambda: stop(False)).pack(side=tk.RIGHT)
        ttk.Button(buttons, text="继续运行", command=lambda: stop(True)).pack(side=tk.RIGHT, padx=(0, 8))
        place()

    holder = {}

    def work() -> None:
        # 两样都查完才把报告交出去。先交出 MiniMax，窗口会在图片机还没查完时就弹出来。
        try:
            report = check_minimax_machines()
        except Exception as exc:  # noqa: BLE001
            report = {
                "machines": [],
                "ready": False,
                "summary": f"MiniMax 自检没有做完：{exc}。可以继续进程序，也可以先去看机器。",
            }
        try:
            from utility.comfy_image_health import check_comfy_image

            report["image"] = check_comfy_image()
        except Exception as exc:  # noqa: BLE001
            from utility.comfy_image_health import remember

            image = {
                "name": "图片处理", "host": "", "ping_ok": False, "ping_ms": None,
                "comfy_ok": False, "qwen": False, "seedvr2": False,
                "qwen_line": "不可用", "seedvr2_line": "不可用", "ok": False,
                "summary": f"图片处理没有查完：{exc}。修改图片里的本机 ComfyUI 会灰掉，生视频前不修复。",
            }
            remember(image)
            report["image"] = image
        holder["report"] = report

    def poll() -> None:
        try:
            if not dlg.winfo_exists():
                return
        except tk.TclError:
            return
        report = holder.get("report")
        if report is None:
            dlg.after(100, poll)
            return
        show(report)

    dlg.protocol("WM_DELETE_WINDOW", lambda: stop(False))
    try:
        dlg.grab_set()
    except tk.TclError:
        pass
    place()
    threading.Thread(target=work, daemon=True).start()
    dlg.after(100, poll)
    dlg.wait_window()
    return bool(choice["go"])
