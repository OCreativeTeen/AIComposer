# -*- coding: utf-8 -*-
"""音效窗口：双击大类才下载；双击小类才让 Strata 把这一夹再分细。"""
from __future__ import annotations

import os
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from utility.freesound_library import (
    CATEGORIES,
    DOWNLOAD_GAP_S,
    MAX_KEEP_S,
    FreesoundError,
    assign_small,
    cache_preview,
    category_by_label,
    deleted_ids,
    keep,
    known_ids,
    purge_small_folder,
    purge_sounds,
    remember_skip,
    sound_seconds,
    load_catalog,
    local_sounds,
    manual_ids,
    fits_big,
    read_token,
    refine_assignments,
    relocate_sound,
    remember,
    save_catalog,
    search,
    small_names,
    sources_for,
    sound_blurb,
    write_token,
)


def sounds_root() -> str:
    import config

    return os.path.normpath(os.path.join(config.AI_MEDIA_ROOT, "sounds"))


def _seconds(value) -> str:
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return ""
    if seconds >= 60:
        return f"{int(seconds // 60)}:{int(seconds % 60):02d}"
    return f"{seconds:.1f} 秒"


def ask_small_category(sound: dict, existing: list[str]) -> str:
    """让 Strata 在已有小类里选一个。放不下、而且还没到上限，才给一个新的短名字。"""
    have = "、".join(existing) if existing else "（还没有）"
    system = (
        "你给一条音效选一个小类文件夹。只输出2到6个汉字，不要解释，不要引号。\n"
        "优先用已经有的小类，名字必须和已有的完全一样。\n"
        "不要分得太细：同一种声音并在一起，不要按地点、录音器材或文件编号再拆开。\n"
        "只有现有小类都放不下，而且单独成类说得通时，才起一个新的短名字。"
    )
    user = f"已有小类：{have}\n\n{sound_blurb(sound)}"
    reply = ""
    try:
        from utility import llm_api

        api = llm_api.LLMApi(llm_api.STRATA)
        api.manual_fallback = False
        reply = api.generate_text(system, user) or ""
    except Exception as exc:
        print(f"[音效分类] Strata 没有分成小类（{exc}），放进「其他」")
        reply = ""
    return assign_small(str(reply), existing)


def ask_strata_refine(big: str, small: str, sounds: list[dict], existing: list[str]) -> str:
    """让 Strata 把这一夹里的声音再分成更细的小类。失败就返回空字符串。"""
    have = "、".join(name for name in existing if name) or "（还没有）"
    lines = []
    for sound in sounds:
        number = int(sound.get("id") or 0)
        if not number:
            continue
        lines.append(f"{number} {sound.get('name') or ''}")
    system = (
        "你在把同一个小类里的音效再分细。每个编号给一个2到6个汉字的小类。\n"
        "同一种声音必须用同一个名字。能放进已有小类，就用已有名字，必须完全一样。\n"
        "不要按地点、录音器材或文件编号来拆。\n"
        "不要把能认出的声音都放回「其他」。\n"
        "只输出若干行，每行是：编号 小类。不要解释，不要引号。"
    )
    user = f"大类：{big}\n当前小类：{small}\n已有小类：{have}\n\n" + "\n".join(lines)
    try:
        from utility import llm_api

        api = llm_api.LLMApi(llm_api.STRATA)
        api.manual_fallback = False
        return api.generate_text(system, user) or ""
    except Exception as exc:
        print(f"[音效分类] Strata 没有把这一夹分细（{exc}）", flush=True)
        return ""


def build_sound_library(win: tk.Misc, root_dir: str | None = None) -> None:
    root_dir = root_dir or sounds_root()
    os.makedirs(root_dir, exist_ok=True)
    win.title("音效")
    win.geometry("980x560")

    token = {"value": read_token(root_dir)}
    page = {"n": 1, "count": 0}
    rows: dict[str, dict] = {}
    busy = {"on": False}
    stop = threading.Event()

    top = ttk.Frame(win, padding=(10, 8, 10, 0))
    top.pack(fill=tk.X)
    ttk.Label(top, text="Freesound 钥匙").pack(side=tk.LEFT)
    token_var = tk.StringVar()
    ttk.Entry(top, textvariable=token_var, width=28, show="*").pack(side=tk.LEFT, padx=(6, 4))
    key_state = ttk.Label(top, text="已有钥匙" if token["value"] else "还没有钥匙")
    key_state.pack(side=tk.LEFT, padx=(4, 12))

    status = tk.StringVar(value="单击大类，看这一类里已经留下的。双击大类，确认后才下载。")
    progress = tk.StringVar(value="还没开始下载。")

    def save_token() -> None:
        text = token_var.get().strip()
        if not text:
            status.set("钥匙是空的。免费申请：https://freesound.org/apiv2/apply")
            return
        write_token(root_dir, text)
        os.environ["FREESOUND_API_KEY"] = text
        token["value"] = text
        token_var.set("")
        key_state.config(text="已有钥匙")
        status.set("钥匙已记下。双击左边的大类，确认后才下载这一类。")

    ttk.Button(top, text="保存钥匙", command=save_token).pack(side=tk.LEFT)
    ttk.Label(win, textvariable=progress, padding=(10, 6, 10, 0), wraplength=940, justify=tk.LEFT).pack(anchor=tk.W)

    body = ttk.Frame(win, padding=10)
    body.pack(fill=tk.BOTH, expand=True)
    left = ttk.Frame(body)
    left.pack(side=tk.LEFT, fill=tk.Y)
    ttk.Label(left, text="分类").pack(anchor=tk.W)
    tree = ttk.Treeview(left, show="tree", selectmode="browse")
    tree.pack(fill=tk.Y, expand=True)

    right = ttk.Frame(body)
    right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(10, 0))
    find_row = ttk.Frame(right)
    find_row.pack(fill=tk.X)
    ttk.Label(find_row, text="词").pack(side=tk.LEFT)
    query_var = tk.StringVar()
    query_entry = ttk.Entry(find_row, textvariable=query_var)
    query_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)

    columns = ("name", "sec", "user", "license")
    table = ttk.Treeview(right, columns=columns, show="headings", selectmode="extended")
    table.heading("name", text="名称")
    table.heading("sec", text="长度")
    table.heading("user", text="作者")
    table.heading("license", text="许可")
    table.column("name", width=420, anchor=tk.W)
    table.column("sec", width=70, anchor=tk.W)
    table.column("user", width=140, anchor=tk.W)
    table.column("license", width=180, anchor=tk.W)
    table.pack(fill=tk.BOTH, expand=True, pady=(8, 0))

    def selected_node() -> tuple[str, str]:
        picked = tree.selection()
        if not picked:
            return CATEGORIES[0][0], ""
        key = picked[0]
        if key.startswith("small:"):
            _mark, big, small = key.split(":", 2)
            return big, small
        if key.startswith("big:"):
            return key.split(":", 1)[1], ""
        return CATEGORIES[0][0], ""

    show_deleted = tk.BooleanVar(value=False)
    view = {"kind": "local", "found": [], "count": 0}

    def listed_sounds(big: str, small: str) -> tuple[list[dict], set[int]]:
        catalog = load_catalog(root_dir)
        gone = deleted_ids(catalog)
        hand = manual_ids(catalog)
        sounds = local_sounds(root_dir, big, small)
        if not show_deleted.get():
            sounds = [sound for sound in sounds if int(sound.get("id") or 0) not in gone]
        for sound in sounds:
            if int(sound.get("id") or 0) in hand:
                sound["manual"] = True
        return sounds, gone

    def refresh_tree() -> None:
        opened = {item for item in tree.get_children("") if tree.item(item, "open")}
        selected = tree.selection()
        tree.delete(*tree.get_children(""))
        for label, category, _sub in CATEGORIES:
            if not category:
                continue
            parent = tree.insert("", "end", iid=f"big:{label}", text=label, open=f"big:{label}" in opened)
            for small in small_names(root_dir, label):
                count = len(listed_sounds(label, small)[0])
                tree.insert(parent, "end", iid=f"small:{label}:{small}", text=f"{small}  {count}")
        if selected and tree.exists(selected[0]):
            tree.unbind("<<TreeviewSelect>>")
            tree.selection_set(selected[0])
            tree.bind("<<TreeviewSelect>>", show_local)

    def show_local(_event=None) -> None:
        view["kind"] = "local"
        big, small = selected_node()
        table.delete(*table.get_children())
        rows.clear()
        sounds, gone = listed_sounds(big, small)
        for sound in sounds:
            key = sound["path"]
            rows[key] = sound
            flagged = int(sound.get("id") or 0) in gone
            if flagged:
                mark = "已标掉"
            elif sound.get("manual"):
                mark = "手工"
            else:
                mark = "本地"
            table.insert("", tk.END, iid=key, values=(sound.get("name") or "", "", "", mark))
        if table.get_children():
            table.selection_set(table.get_children()[0])

    refresh_tree()

    def selected_sound() -> dict | None:
        picked = table.selection()
        if not picked:
            return None
        return rows.get(picked[0])

    def show_page(found: list, count: int) -> None:
        view["kind"] = "web"
        view["found"] = list(found)
        view["count"] = count
        gone = deleted_ids(load_catalog(root_dir))
        table.delete(*table.get_children())
        rows.clear()
        for sound in found:
            number = int(sound.get("id") or 0)
            flagged = number in gone
            if flagged and not show_deleted.get():
                continue
            key = f"web:{sound.get('id')}"
            rows[key] = sound
            table.insert("", tk.END, iid=key, values=(
                sound.get("name") or "",
                _seconds(sound.get("duration")),
                sound.get("username") or "",
                "已标掉" if flagged else (sound.get("license") or ""),
            ))
        page["count"] = count
        if found:
            table.selection_set(table.get_children()[0])
            status.set(f"第 {page['n']} 页，共 {count} 条。")
        busy["on"] = False

    def fail(exc: Exception) -> None:
        busy["on"] = False
        status.set(str(exc))

    def run_search(new_page: int) -> None:
        if busy["on"]:
            return
        if not token["value"]:
            status.set("先保存钥匙。免费申请：https://freesound.org/apiv2/apply")
            return
        big, _small = selected_node()
        _label, category, subcategory = category_by_label(big)
        text = query_var.get().strip()
        page["n"] = max(1, new_page)
        busy["on"] = True
        status.set("正在找…")

        def work() -> None:
            try:
                found, count = search(token["value"], text, category, subcategory, page["n"])
            except Exception as exc:
                win.after(0, lambda exc=exc: fail(exc))
                return
            win.after(0, lambda found=found, count=count: show_page(found, count))

        threading.Thread(target=work, daemon=True).start()

    def _start(path: str, sound: dict) -> None:
        busy["on"] = False
        try:
            import pygame

            if not pygame.mixer.get_init():
                pygame.mixer.init()
            pygame.mixer.music.stop()
            pygame.mixer.music.load(path)
            pygame.mixer.music.set_volume(1.0)
            pygame.mixer.music.play()
            pygame.mixer.music.unpause()
            if not pygame.mixer.music.get_busy():
                status.set("文件打开了，但是没有播出来。再点一次试听。")
                return
        except Exception as exc:
            status.set(f"播不出来：{exc}")
            return
        status.set(f"正在听：{sound.get('name') or ''}")

    def play(_event=None) -> None:
        sound = selected_sound()
        if sound is None or busy["on"]:
            return
        path = sound.get("path") or ""
        if path and os.path.isfile(path):
            _start(path, sound)
            return
        busy["on"] = True
        status.set("正在取试听…")

        def work() -> None:
            try:
                saved = cache_preview(root_dir, sound)
            except Exception as exc:
                win.after(0, lambda exc=exc: fail(exc))
                return
            win.after(0, lambda saved=saved: _start(saved, sound))

        threading.Thread(target=work, daemon=True).start()

    def stop_play() -> None:
        try:
            import pygame

            if pygame.mixer.get_init():
                pygame.mixer.music.stop()
        except Exception:
            pass
        status.set("已停。")

    def open_folder() -> None:
        big, small = selected_node()
        folder = os.path.join(root_dir, big)
        if small:
            folder = os.path.join(folder, small)
        os.makedirs(folder, exist_ok=True)
        os.startfile(folder)

    def saved_one(big: str, small: str, name: str) -> None:
        parent = f"big:{big}"
        if tree.exists(parent):
            tree.item(parent, open=True)
        refresh_tree()
        if tree.exists(parent):
            tree.item(parent, open=True)
            tree.selection_set(f"small:{big}:{small}" if tree.exists(f"small:{big}:{small}") else parent)
        show_local()
        status.set(f"已留下 {big} / {small}：{name}。等 {DOWNLOAD_GAP_S} 秒再下一条。")

    def report(text: str) -> None:
        print(f"[音效] {text}", flush=True)
        def apply() -> None:
            progress.set(text)
            status.set(text)
        try:
            win.after(0, apply)
        except tk.TclError:
            pass

    job = {"gen": 0, "wake": threading.Event()}

    def still_going(gen: int) -> bool:
        return gen == job["gen"] and not stop.is_set()

    def paused(gen: int, seconds: float, wake: threading.Event) -> bool:
        """等到这一小段结束。换了分类或关了窗口就返回 True，这一类停下。"""
        wake.wait(seconds)
        return not still_going(gen)

    def download_category(label: str, gen: int, wake: threading.Event) -> None:
        catalog = load_catalog(root_dir)
        have = known_ids(root_dir, catalog)
        report(f"只下载「{label}」。本地已经有 {len(have)} 条，已有的跳过。手工改过的仍按原来的大类对网页。")
        cursor = catalog.setdefault("page", {})
        sources = sources_for(label)
        for source_i, (category, subcategory) in enumerate(sources):
            page_key = label if len(sources) == 1 else f"{label}|{subcategory}"
            page_n = int(cursor.get(page_key) or 1)
            while still_going(gen):
                report(f"正在向网站要「{label}」第 {page_n} 页，用来和本地对照。")
                try:
                    found, count = search(token["value"], "", category, subcategory, page_n)
                except FreesoundError as exc:
                    report(str(exc))
                    if paused(gen, 30, wake):
                        return
                    continue
                except Exception as exc:
                    report(f"查找中断：{exc}")
                    return
                if not found:
                    cursor[page_key] = 1
                    save_catalog(root_dir, catalog)
                    report(f"「{label}」网上这一页没有更多了。")
                    break
                belonging = [sound for sound in found if fits_big(label, sound)]
                missing = []
                for sound in belonging:
                    number = int(sound.get("id") or 0)
                    if number and number not in have:
                        missing.append(sound)
                report(
                    f"「{label}」第 {page_n} 页，网上约 {count} 条。"
                    f"这一页 {len(found)} 条里，不属于这一类 {len(found) - len(belonging)} 条，"
                    f"本地已有 {len(belonging) - len(missing)} 条，还要下 {len(missing)} 条。"
                )
                for sound in missing:
                    if not still_going(gen):
                        return
                    number = int(sound.get("id") or 0)
                    name = sound.get("name") or str(number)
                    seconds = sound_seconds(sound)
                    if seconds > MAX_KEEP_S:
                        minutes = max(1, int(round(seconds / 60)))
                        remember_skip(root_dir, catalog, sound, "太长")
                        have.add(number)
                        report(f"「{name}」有 {minutes} 分钟，太长，跳过。继续下一条。")
                        continue
                    existing = small_names(root_dir, label)
                    report(f"本地没有「{name}」。正在分析该放进「{label}」的哪个小类。")
                    small = ask_small_category(sound, existing)
                    if not still_going(gen):
                        return
                    report(f"「{name}」放进「{label} / {small}」。正在留下。")
                    last = {"n": 0}

                    def on_progress(got: int, name=name) -> None:
                        if got - last["n"] < 256 * 1024:
                            return
                        last["n"] = got
                        report(f"正在留下「{name}」，已下 {got / (1024 * 1024):.1f} MB。")

                    try:
                        dest = keep(root_dir, sound, label, small, on_progress=on_progress)
                    except Exception as exc:
                        remember_skip(root_dir, catalog, sound, str(exc))
                        have.add(number)
                        report(f"「{name}」没留下（{exc}）。跳过，继续下一条。")
                        if paused(gen, 2, wake):
                            return
                        continue
                    remember(root_dir, catalog, sound, label, small, dest)
                    have.add(number)
                    win.after(0, lambda label=label, small=small, name=name: saved_one(label, small, name))
                    report(f"已留下「{label} / {small}」：{name}。等 {DOWNLOAD_GAP_S} 秒再对下一条。")
                    if paused(gen, DOWNLOAD_GAP_S, wake):
                        return
                page_n += 1
                finished = (page_n - 1) * 20 >= count
                cursor[page_key] = 1 if finished else page_n
                save_catalog(root_dir, catalog)
                if finished:
                    break
                if not missing and paused(gen, 1, wake):
                    return
            if not still_going(gen):
                return
        if still_going(gen):
            report(f"「{label}」这一类下完了。已经留下的不会再下。")

    def start_category(label: str) -> None:
        if stop.is_set():
            return
        if not token["value"]:
            status.set("先保存钥匙。免费申请：https://freesound.org/apiv2/apply")
            return
        if not sources_for(label):
            return
        job["wake"].set()
        job["gen"] += 1
        wake = threading.Event()
        job["wake"] = wake
        gen = job["gen"]
        progress.set(f"开始下载「{label}」。")
        status.set(f"开始下载「{label}」。只下这一类。")
        threading.Thread(
            target=download_category,
            args=(label, gen, wake),
            daemon=True,
        ).start()

    def refine_folder(big: str, small: str, gen: int, wake: threading.Event) -> None:
        sounds = [sound for sound in local_sounds(root_dir, big, small) if int(sound.get("id") or 0)]
        if not sounds:
            report(f"「{big} / {small}」里没有可以再分的声音。")
            return
        catalog = load_catalog(root_dir)
        existing = small_names(root_dir, big)
        report(f"正在分析「{big} / {small}」里的 {len(sounds)} 条，准备分成更细的小类。")
        moved = 0
        step = 30
        for offset in range(0, len(sounds), step):
            if not still_going(gen):
                return
            batch = sounds[offset:offset + step]
            report(f"Strata 正在看「{big} / {small}」的第 {offset + 1}–{offset + len(batch)} 条。")
            reply = ask_strata_refine(big, small, batch, existing)
            if not still_going(gen):
                return
            numbers = [int(sound.get("id") or 0) for sound in batch]
            plan = refine_assignments(reply, numbers, existing, small)
            if not plan:
                report(f"这一批没有分出新的小类。")
                continue
            names = {int(sound.get("id") or 0): sound.get("name") or "" for sound in batch}
            for number, new_small in plan.items():
                if not still_going(gen):
                    return
                dest = relocate_sound(root_dir, catalog, number, big, new_small)
                if not dest:
                    report(f"「{names.get(number) or number}」没有挪成「{new_small}」。")
                    continue
                moved += 1
                report(f"「{names.get(number) or number}」分到「{big} / {new_small}」。")
            save_catalog(root_dir, catalog)
            win.after(0, refresh_tree)
        if still_going(gen):
            report(f"「{big} / {small}」分完了，挪了 {moved} 条。")
            win.after(0, refresh_tree)

    def start_refine(big: str, small: str) -> None:
        if stop.is_set():
            return
        job["wake"].set()
        job["gen"] += 1
        wake = threading.Event()
        job["wake"] = wake
        gen = job["gen"]
        progress.set(f"开始把「{big} / {small}」再分细。")
        status.set(f"开始把「{big} / {small}」再分细。")
        threading.Thread(target=refine_folder, args=(big, small, gen, wake), daemon=True).start()

    def ask_download(event) -> None:
        item = tree.identify_row(event.y)
        if not item:
            return
        if item.startswith("small:"):
            _mark, big, small = item.split(":", 2)
            count = len(local_sounds(root_dir, big, small))
            if not count:
                status.set(f"「{big} / {small}」里还没有声音。")
                return
            yes = messagebox.askyesno(
                "再分细一点",
                f"要把「{big} / {small}」里的 {count} 条再分成更细的小类吗？\n用 Strata 按名字来分，文件会挪到新的小类里。",
                parent=win,
            )
            if yes:
                start_refine(big, small)
            return
        if not item.startswith("big:"):
            return
        label = item.split(":", 1)[1]
        yes = messagebox.askyesno(
            "下载这一类",
            f"要把「{label}」下面还没有的声音下载下来吗？\n只下载这一类。",
            parent=win,
        )
        if yes:
            start_category(label)

    def close() -> None:
        stop.set()
        job["wake"].set()
        try:
            win.destroy()
        except tk.TclError:
            pass

    ttk.Button(find_row, text="找", command=lambda: run_search(1)).pack(side=tk.RIGHT)
    bar = ttk.Frame(right)
    bar.pack(fill=tk.X, pady=(8, 0))
    def repaint() -> None:
        refresh_tree()
        if view["kind"] == "web":
            show_page(view["found"], view["count"])
        else:
            show_local()

    def chosen_files() -> list[str]:
        paths = []
        for key in table.selection():
            sound = rows.get(key) or {}
            path = sound.get("path") or ""
            if path and os.path.isfile(path):
                paths.append(path)
        return paths

    def delete_rows(_event=None):
        paths = chosen_files()
        if not paths:
            status.set("先在右边选中已经留下的声音。按住 Shift 可以连选。")
            return "break"
        if len(paths) == 1:
            question = "要把这一条从磁盘删掉吗？\n文件会真正删掉，扫描时不会再下载。"
        else:
            question = f"要把选中的 {len(paths)} 条从磁盘删掉吗？\n文件会真正删掉，扫描时不会再下载。"
        if not messagebox.askyesno("删除声音", question, parent=win):
            return "break"
        stop_play()
        catalog = load_catalog(root_dir)
        removed = purge_sounds(root_dir, catalog, paths)
        save_catalog(root_dir, catalog)
        status.set(f"已从磁盘删掉 {removed} 条。")
        progress.set(status.get())
        repaint()
        return "break"

    def delete_small(_event=None):
        picked = tree.selection()
        if not picked or not str(picked[0]).startswith("small:"):
            status.set("请选左边第二层的小类，再按 Delete。大类不能整类删。")
            return "break"
        _mark, big, small = str(picked[0]).split(":", 2)
        count = len(local_sounds(root_dir, big, small))
        if not messagebox.askyesno(
            "删除小类",
            f"要把「{big} / {small}」整夹删掉吗？\n里面 {count} 条都会从磁盘删掉，扫描时不会再下载。",
            parent=win,
        ):
            return "break"
        stop_play()
        catalog = load_catalog(root_dir)
        removed = purge_small_folder(root_dir, catalog, big, small)
        save_catalog(root_dir, catalog)
        status.set(f"已删掉「{big} / {small}」，共 {removed} 条。")
        progress.set(status.get())
        refresh_tree()
        parent = f"big:{big}"
        if tree.exists(parent):
            tree.item(parent, open=True)
            tree.selection_set(parent)
            tree.see(parent)
        show_local()
        return "break"

    ttk.Button(bar, text="试听", command=play).pack(side=tk.LEFT)
    ttk.Button(bar, text="停止", command=stop_play).pack(side=tk.LEFT, padx=(6, 0))
    ttk.Checkbutton(bar, text="显示已标掉的", variable=show_deleted, command=repaint).pack(side=tk.LEFT, padx=(12, 0))
    ttk.Button(bar, text="打开文件夹", command=open_folder).pack(side=tk.RIGHT)
    ttk.Label(right, textvariable=status, wraplength=760, justify=tk.LEFT).pack(anchor=tk.W, pady=(8, 0))
    ttk.Label(
        win,
        text="选中左边的小类按 Delete，确认后整夹从磁盘删掉。右边按住 Shift 连选，Delete 确认后从磁盘删掉。",
        padding=(10, 0, 10, 8),
    ).pack(anchor=tk.W)

    tree.bind("<<TreeviewSelect>>", show_local)
    tree.bind("<Double-1>", ask_download)
    tree.bind("<Delete>", delete_small)
    table.bind("<Double-1>", play)
    table.bind("<Delete>", delete_rows)

    drag = {"row": "", "x": 0, "y": 0, "on": False}

    def drop_target(x_root: int, y_root: int) -> tuple[str, str] | None:
        widget = win.winfo_containing(x_root, y_root)
        current = widget
        while current is not None and current is not tree:
            current = getattr(current, "master", None)
        if current is not tree:
            return None
        item = tree.identify_row(y_root - tree.winfo_rooty())
        if not item or not item.startswith("small:"):
            return None
        _mark, big, small = item.split(":", 2)
        return big, small

    def drag_press(event) -> None:
        drag["row"] = table.identify_row(event.y)
        drag["x"] = event.x_root
        drag["y"] = event.y_root
        drag["on"] = False

    def drag_motion(event) -> None:
        if not drag["row"]:
            return
        if abs(event.x_root - drag["x"]) + abs(event.y_root - drag["y"]) < 8:
            return
        drag["on"] = True
        table.configure(cursor="hand2")
        target = drop_target(event.x_root, event.y_root)
        if target:
            status.set(f"放开后分到「{target[0]} / {target[1]}」。")
        else:
            status.set("拖到左边第二层的小类上再放开。")

    def drag_release(event) -> None:
        table.configure(cursor="")
        row = drag["row"]
        armed = drag["on"]
        drag["row"] = ""
        drag["on"] = False
        if not row or not armed:
            return
        sound = rows.get(row)
        if not sound or not sound.get("path"):
            status.set("这一条还没留下，不能拖去分类。")
            return
        target = drop_target(event.x_root, event.y_root)
        if target is None:
            status.set("要拖到左边第二层的小类上。大类上不能放。")
            return
        big, small = target
        try:
            number = int(sound.get("id") or 0)
        except (TypeError, ValueError):
            number = 0
        if not number:
            status.set("这一条没有编号，分不了。")
            return
        dest_dir = os.path.join(root_dir, big, small)
        if os.path.normcase(os.path.dirname(sound["path"])) == os.path.normcase(dest_dir):
            status.set(f"已经在「{big} / {small}」。")
            return
        catalog = load_catalog(root_dir)
        dest = relocate_sound(root_dir, catalog, number, big, small, manual=True)
        if not dest:
            status.set("没有挪过去。")
            return
        save_catalog(root_dir, catalog)
        name = sound.get("name") or str(number)
        status.set(f"已分到「{big} / {small}」：{name}。列表按这个手工分类。原来的分类还记着。")
        progress.set(status.get())
        parent = f"big:{big}"
        iid = f"small:{big}:{small}"
        refresh_tree()
        if tree.exists(parent):
            tree.item(parent, open=True)
        if tree.exists(iid):
            tree.selection_set(iid)
            tree.see(iid)
        show_local()

    table.bind("<ButtonPress-1>", drag_press)
    table.bind("<B1-Motion>", drag_motion)
    table.bind("<ButtonRelease-1>", drag_release)
    query_entry.bind("<Return>", lambda _e: run_search(1))
    win.protocol("WM_DELETE_WINDOW", close)


def open_sound_library(parent: tk.Misc) -> tk.Toplevel:
    win = tk.Toplevel(parent)
    win.transient(parent)
    build_sound_library(win)
    return win
