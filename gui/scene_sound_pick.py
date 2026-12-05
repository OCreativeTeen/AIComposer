# -*- coding: utf-8 -*-
"""为本场从音效库挑一条：按视觉描述和对话选分类，左右键换，Delete 从磁盘删掉。"""
from __future__ import annotations

import os
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from utility.freesound_library import (
    CATEGORIES,
    load_catalog,
    local_sounds,
    match_library_folder,
    purge_sounds,
    save_catalog,
    small_names,
)


def _sounds_root() -> str:
    import config

    return os.path.normpath(os.path.join(config.AI_MEDIA_ROOT, "sounds"))


def _menu(root: str) -> dict:
    menu = {}
    for label, category, _sub in CATEGORIES:
        if category:
            menu[label] = small_names(root, label)
    return menu


def _suggest(menu: dict, visual: str, speak: str) -> str:
    lines = [f"{big}：" + ("、".join(smalls) if smalls else "（空）") for big, smalls in menu.items()]
    system = (
        "你给这一场挑背景音效文件夹。只根据视觉描述和对话，不要说看图。\n"
        "大类和小类都必须用音效库里已有的名字。\n"
        "有鸟就选鸟类里靠近鸟叫的小类；有马就选其他动物里的马；"
        "街道、房子、人群选街道或室内；风、雨、水选风声雨声水声。\n"
        "只输出一行：大类 / 小类"
    )
    user = (
        f"视觉描述：\n{(visual or '（没有）')[:1200]}\n\n"
        f"对话和动作：\n{(speak or '（没有）')[:1200]}\n\n"
        "音效库：\n" + "\n".join(lines)
    )
    try:
        from utility import llm_api

        api = llm_api.LLMApi(llm_api.STRATA)
        api.manual_fallback = False
        return api.generate_text(system, user) or ""
    except Exception as exc:
        print(f"[音效] 没有按场景挑出分类（{exc}）", flush=True)
        return ""


def _play(path: str) -> str:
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
            return "文件打开了，但是没有播出来。"
    except Exception as exc:
        return f"播不出来：{exc}"
    return ""


def _stop() -> None:
    """停下并放开文件。Windows 上只 stop 的话，文件还被占着，删不掉。"""
    try:
        import pygame

        if not pygame.mixer.get_init():
            return
        pygame.mixer.music.stop()
        unload = getattr(pygame.mixer.music, "unload", None)
        if unload:
            unload()
    except Exception:
        pass


class LibraryBoard:
    """挂在已经开好的窗口上。enable 之后才亮大类、小类，并按这一场去找。"""

    def __init__(self, win, scene, big_box, small_box, big_var, small_var, now, status, *,
                 media_dir=None, on_saved=None, audio_seconds=None):
        self.win = win
        self.scene = scene if isinstance(scene, dict) else {}
        self.big_box = big_box
        self.small_box = small_box
        self.big_var = big_var
        self.small_var = small_var
        self.now = now
        self.status = status
        self.media_dir = media_dir
        self.on_saved = on_saved
        self.audio_seconds = audio_seconds
        self.root = _sounds_root()
        self.menu = {}
        self.enabled = False
        self.started = False
        self.ready = False
        self.hold = {"files": [], "i": 0, "lock": False}
        big_box.bind("<<ComboboxSelected>>", self.on_big)
        small_box.bind("<<ComboboxSelected>>", self.on_small)

    def _set_boxes(self, state: str) -> None:
        for box in (self.big_box, self.small_box):
            try:
                box.config(state=state)
            except (tk.TclError, AttributeError):
                pass

    def enable(self) -> None:
        self.enabled = True
        self._set_boxes("readonly")
        if self.ready:
            if self.hold["files"]:
                self.play_current()
            return
        if self.started:
            self.status.set("正在按这一场的视觉描述和对话挑分类。")
            return
        self.started = True
        self.status.set("正在按这一场的视觉描述和对话挑分类。")
        threading.Thread(target=self._work, daemon=True).start()

    def stop_play(self) -> None:
        _stop()

    def disable(self) -> None:
        self.enabled = False
        _stop()
        self._set_boxes("disabled")

    def _work(self) -> None:
        menu = _menu(self.root)
        reply = _suggest(menu, self.scene.get("visual") or "", self.scene.get("speak_action") or "")
        try:
            self.win.after(0, lambda: self.apply_reply(menu, reply))
        except (tk.TclError, AttributeError, RuntimeError):
            pass

    def files_of(self, big: str, small: str) -> list:
        if not big:
            return []
        return local_sounds(self.root, big, small)

    def show_current(self) -> None:
        files = self.hold["files"]
        if not files:
            self.now.set("这个小类里没有声音。")
            return
        sound = files[self.hold["i"] % len(files)]
        self.now.set(f"正在听 {self.hold['i'] % len(files) + 1}/{len(files)}：{sound.get('name') or ''}")

    def play_current(self) -> None:
        if not self.enabled:
            return
        files = self.hold["files"]
        if not files:
            self.show_current()
            return
        sound = files[self.hold["i"] % len(files)]
        self.show_current()
        err = _play(sound.get("path") or "")
        if err:
            self.status.set(err)

    def load_files(self, play: bool) -> None:
        self.hold["files"] = self.files_of(self.big_var.get(), self.small_var.get())
        self.hold["i"] = 0
        if play and self.enabled:
            self.play_current()
        else:
            self.show_current()

    def fill_small(self, big: str, small: str, play: bool) -> None:
        self.hold["lock"] = True
        smalls = list(self.menu.get(big) or [])
        try:
            self.small_box.config(values=smalls)
        except (tk.TclError, AttributeError):
            pass
        if small not in smalls:
            small = next((name for name in smalls if self.files_of(big, name)), smalls[0] if smalls else "")
        self.big_var.set(big)
        self.small_var.set(small)
        self.hold["lock"] = False
        self.load_files(play)

    def on_big(self, _event=None):
        if self.hold["lock"] or not self.enabled:
            return
        self.fill_small(self.big_var.get(), "", True)

    def on_small(self, _event=None):
        if self.hold["lock"] or not self.enabled:
            return
        self.load_files(True)

    def step(self, delta: int):
        if not self.enabled or not self.hold["files"]:
            return "break"
        self.hold["i"] = (self.hold["i"] + delta) % len(self.hold["files"])
        self.play_current()
        return "break"

    def delete_current(self, _event=None):
        if not self.enabled:
            return "break"
        files = self.hold["files"]
        if not files:
            return "break"
        sound = files[self.hold["i"] % len(files)]
        name = sound.get("name") or "这一条"
        if not messagebox.askyesno("删除声音", f"要把正在听的「{name}」从磁盘删掉吗？", parent=self.win):
            return "break"
        old_i = self.hold["i"] % len(files)
        _stop()
        catalog = load_catalog(self.root)
        path = sound.get("path") or ""
        removed = purge_sounds(self.root, catalog, [path])
        if removed < 1 and path and os.path.isfile(path):
            import time
            _stop()
            time.sleep(0.15)
            removed = purge_sounds(self.root, catalog, [path])
        if removed < 1:
            self.status.set(f"没删掉「{name}」。文件还被占着。")
            return "break"
        save_catalog(self.root, catalog)
        self.hold["files"] = self.files_of(self.big_var.get(), self.small_var.get())
        if self.hold["files"]:
            self.hold["i"] = old_i if old_i < len(self.hold["files"]) else 0
            self.play_current()
            self.status.set(f"已删掉「{name}」。正在听下一条。")
        else:
            self.now.set("这个小类里没有声音了。")
            self.status.set(f"已删掉「{name}」。")
        return "break"

    def use_current(self, plan=None, fade_in=0.0, fade_out=0.0) -> None:
        if not self.enabled:
            self.status.set("先把做法改成从音效库挑。")
            return
        files = self.hold["files"]
        if not files:
            self.status.set("没有可以挂到本场的声音。")
            return
        sound = files[self.hold["i"] % len(files)]
        path = sound.get("path") or ""
        folder = self.media_dir() if callable(self.media_dir) else (self.media_dir or "")
        if not folder:
            self.status.set("没有项目文件夹，这一条只在这里听。")
            return
        try:
            from utility import sfx_music as sm

            record = {"source": "library", "prompt": sound.get("name") or ""}
            if plan:
                record = sm.make_record(plan, None, sound.get("name") or "", source="library")
                record["source"] = "library"
                record["fade_in"] = float(fade_in or 0.0)
                record["fade_out"] = float(fade_out or 0.0)
            news = sm.attach_audios(
                self.scene, [path], record, folder, seconds_of=self.audio_seconds,
            )
        except Exception as exc:
            self.status.set(f"没有挂上：{exc}")
            return
        if self.on_saved:
            self.on_saved()
        span = ""
        if plan:
            from utility import sfx_music as sm
            span = sm.describe_coverage(plan)
        self.status.set(f"已挂上：{os.path.basename(news[0])}。" + (span or "本场"))

    def apply_reply(self, menu: dict, reply: str) -> None:
        self.menu = menu or {}
        try:
            self.big_box.config(values=list(self.menu))
        except (tk.TclError, AttributeError):
            pass
        big, small = match_library_folder(reply, self.menu)
        if not big or not self.files_of(big, small):
            for name, smalls in self.menu.items():
                hit = next((item for item in smalls if self.files_of(name, item)), "")
                if hit:
                    big, small = name, hit
                    break
        self.ready = True
        if not big:
            self.status.set("音效库里还没有声音。")
            if not self.enabled:
                self._set_boxes("disabled")
            return
        self.fill_small(big, small, self.enabled)
        if not self.enabled:
            self._set_boxes("disabled")
            _stop()
            return
        self.status.set(f"按视觉描述和对话，挑了「{self.big_var.get()} / {self.small_var.get()}」。左右键换一条。")
