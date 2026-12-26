"""STORY 预览窗的人物栏：和魔法工作流右侧「本场内容」的人物栏同一种用法。

- 每个讲员 / 人物是一枚小卡片（chip），按住左右拖可以换顺序。
- 双击卡片：预览 / 修改（讲员从音色表里选；人物填 性别/年龄段/民族/名字），可贴图作为形象。
- 双击空白处，或在预览窗按「增加人物」：加一个讲员或人物。新人物加在名单最后，并写进每一场 actor 的最后。
- 卡片获得焦点后按 Ctrl+V：把剪贴板里的图存成这一位的形象图。Delete：删掉这一位（点一下卡片选中，再按 Delete；编辑窗里没有删除按钮）。
- t280: 单击 = 只选这一枚；Ctrl+单击 = 加选 / 取消选（选中的卡片蓝底）。Delete 删掉所有选中的（先问一次）；讲员也可以删。
  「人物合并」（在「动态生成人物」下面）：选了 2 个以上人物才能按；讲员不参加合并。
- t280: 人物预览窗里「生成肖像」：Strata 按所有场景里这一位的描述 + 地域 / 时代 / 舞台写提示词，可选 Gemini 或 ComfyUI 文生图（utility/portrait_gen）。

名单用和场景 ``actor`` 字段相同的文字格式（t280 新写法：``H xxx | woman/mature/chinese/封氏``；旧的 讲员： / 人物N： 照样认），
解析 / 拼写都走 project_manager 里现成的函数，所以和工作流里的名单完全一样。
"""
from __future__ import annotations

import os
import re
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, messagebox

import config
import project_manager
from utility.actor_edit_fields import clean_actor_note, format_actor_edit_fields, parse_actor_edit_fields

def portrait_stem(name: str) -> str:
    """同 ``wf_actors._portrait_stem``：/ 换成 _，去掉文件名不允许的字符。"""
    stem = (name or "").strip().replace("\\", "/").replace("/", "_")
    for ch in '<>:"|?*':
        stem = stem.replace(ch, "_")
    return stem.strip(" .")


# t279: 人物栏 = 整个故事的名单：最多 10 个人物 + 1 个讲员（每一场的 actor 还是最多 4 个人）。
# 两行，每行 5 个人物；讲员（H）在最左边单独一格、占两行。卡片上的编号只是显示：人物N → N，讲员 → H。
CHIPS_PER_ROW = 5
CHIP_ROWS = 2
REF_WIDTH = 1000  # 量字宽时按人物栏 1000px 宽算（还没摆出来 / 测试里）
CHIP_EXTRA_PX = 28  # 一枚卡片除了字以外占的宽：字两边 6+6、标签自己的边 3+3、卡片边框 1+1、焦点框 2+2、卡片之间 2+2
ROW_MARGIN_PX = 8  # 人物栏框子自己的边，留一点
HOST_TEXT_MAX_PX = 120  # 讲员那一格的字最多这么宽


def _cast_identity_fields(body: str) -> dict:
    fields = parse_actor_edit_fields(body)
    name = fields["name"]
    # Older dialogs could paste the clipboard's text path into a name Entry.
    # Include drive paths whose slashes were removed by actor formatting.
    if re.match(r"^(?:[a-z]:|[\\/])", name, re.IGNORECASE):
        fields["name"] = ""
    return fields


def chip_text(row: dict) -> str:
    """Show the story-wide identity on the chip and its hover text."""
    body = project_manager.split_actor_motion(row.get("body") or "")[0]
    sid = project_manager.actor_display_id(row)
    if row.get("role") == "host":
        return f"H {body}" if body else "H"
    fields = _cast_identity_fields(body)
    return " ".join(part for part in (sid, *(fields[key] for key in ("gender", "age", "race", "name"))) if part)


def fit_text(text: str, font, max_px: int) -> str:
    """量字宽：放不下就从后面截掉，末尾写 ``..``。"""
    text = text or ""
    if max_px <= 0 or font.measure(text) <= max_px:
        return text
    while text and font.measure(text + "..") > max_px:
        text = text[:-1]
    return text + ".."


def person_text_px(total_px: int, host_px: int = 0) -> int:
    """一行 5 个人物时，每枚人物卡片里的字最多多宽（总宽减去讲员那一格，平分成 5 份，再减掉卡片自己的边）。"""
    return max(30, int((max(total_px, 200) - host_px - ROW_MARGIN_PX) / CHIPS_PER_ROW) - CHIP_EXTRA_PX)


def _scene_person_key(row: dict) -> tuple:
    if (row or {}).get("role") == "host":
        return ("host", "")
    base = project_manager.split_actor_motion(((row or {}).get("body") or "").strip())[0]
    return ("person", base.strip().lower())


def reorder_scene_actor(actor_text: str, cast_rows: list) -> tuple[str, dict]:
    """按人物栏顺序重排这一场的 actor。返回新文字，以及旧位置到新位置的说话人对照。"""
    import re

    tail_re = re.compile(r"\s*[（(][^（()）]*[）)]\s*$")
    segs = []
    for seg in [part.strip() for part in str(actor_text or "").split("|") if part.strip()]:
        parsed = project_manager.actor_entries(
            seg, project_manager.CAST_MAX_PRESENT, project_manager.CAST_MAX_PEOPLE
        )
        if not parsed:
            continue
        match = tail_re.search(seg)
        segs.append({"text": seg, "row": parsed[0], "tail": match.group(0) if match else ""})
    if not segs:
        return actor_text or "", {}
    rank = {_scene_person_key(row): index for index, row in enumerate(cast_rows or [])}
    order = sorted(range(len(segs)), key=lambda n: (rank.get(_scene_person_key(segs[n]["row"]), 100), n))
    mapping = {old + 1: new + 1 for new, old in enumerate(order)}
    if order == list(range(len(segs))):
        return " | ".join(item["text"] for item in segs), mapping
    moved = []
    for index in order:
        item = segs[index]
        row = item["row"]
        body = project_manager.split_actor_motion(row.get("body") or "")[0]
        moved.append(("H " if row.get("role") == "host" else "") + body + item["tail"])
    return " | ".join(moved), mapping


def apply_cast_order_to_scenes(scenes: list, cast_text: str) -> int:
    """每一场的 actor 都改成人物栏的顺序。说话人编号跟着原来那个人走。返回改了几场。"""
    cast = cast_rows(cast_text)
    if not cast or not isinstance(scenes, list):
        return 0
    changed = 0
    for scene in scenes:
        if not isinstance(scene, dict):
            continue
        before = str(scene.get("actor") or "")
        after, mapping = reorder_scene_actor(before, cast)
        speaking = str(scene.get("speak_action") or "")
        new_speaking = speaking
        if speaking.strip() and mapping and after != before:
            new_speaking = project_manager.remap_speaker_marks(speaking, mapping)
        if after == before and new_speaking == speaking:
            continue
        scene["actor"] = after
        if new_speaking != speaking:
            scene["speak_action"] = new_speaking
            scene.pop("speaking_timing", None)
        changed += 1
    return changed


def append_actor_to_scene(actor_text: str, body: str, *, host: bool = False) -> str:
    """把一位新人物加在这一场 actor 的最后。讲员放在最前。已经有这一位就原样返回。"""
    body = project_manager.split_actor_motion((body or "").strip())[0]
    if not body:
        return actor_text or ""
    segs = [part.strip() for part in str(actor_text or "").split("|") if part.strip()]
    want_role = "host" if host else "person"
    for seg in segs:
        parsed = project_manager.actor_entries(
            seg, project_manager.CAST_MAX_PRESENT, project_manager.CAST_MAX_PEOPLE
        )
        if not parsed:
            continue
        got = project_manager.split_actor_motion(parsed[0].get("body") or "")[0]
        if parsed[0].get("role") == want_role and (host or got == body):
            return " | ".join(segs)
    piece = ("H " if host else "") + body
    if host:
        segs.insert(0, piece)
    else:
        segs.append(piece)
    return " | ".join(segs)


def format_cast_rows(rows: list) -> str:
    return project_manager.format_actor_entries(rows or [])


def cast_rows(actor_text: str, max_present: int = project_manager.CAST_MAX_PRESENT) -> list:
    """名单文字 → ``[{role, label, body}]``，去掉「不出现」的讲员。t279: 最多 10 个人物 + 1 个讲员。"""
    rows = []
    for row in project_manager.actor_entries(actor_text or "", max_present, project_manager.CAST_MAX_PEOPLE):
        body = (row.get("body") or "").strip()
        if not body or project_manager.actor_is_absent(body):
            continue
        rows.append(row)
    return rows


class StoryActorPanel(ttk.Frame):
    """人物栏。``get_text()`` / ``set_text()`` 读写名单；名单变了调用 ``on_change(text)``。

    ``person_dir``：可调用，返回人物形象图目录（有项目时用项目 avatar，没有时用 AVATAR_PATH/story）。
    ``style``：可调用，返回当前画面风格（找讲员形象图用）。
    ``channel_path``：可调用，返回频道目录 program/<频道>（t444u：翻候选肖像先用它的 avatar/<风格>/）。
    """

    # t279: 名单最多留几个人：10 个人物 + 1 个讲员（动态 / 不动态一样）。
    max_present = project_manager.CAST_MAX_PRESENT

    def __init__(self, master, *, text: str = "", on_change=None, person_dir=None, style=None,
                 on_row_edit=None, on_row_delete=None, on_row_add=None, on_reorder=None, channel_path=None, max_present=None,
                 on_merge=None, portrait_context=None):
        super().__init__(master)
        # t280: 人物合并：on_merge(选中的行（第一个选中的在前）, 新的 性别/年龄/族裔/名字) 改所有场景；
        # portrait_context() -> {"scenes": [...], "setting": "...", "style": "..."}（生成肖像用）
        self._on_merge = on_merge
        self._portrait_context = portrait_context
        self._selected: list = []  # 选中的卡片，按选的先后
        self._merge_btn = None
        if max_present:
            self.max_present = int(max_present)
        # 改 / 删一个演员时通知外面（STORY 预览：同步改所有场景的 actor / speaking）
        self._on_row_edit = on_row_edit
        self._on_row_delete = on_row_delete
        self._on_row_add = on_row_add
        self._on_reorder = on_reorder
        self._text = self._normalize(text)
        self._on_change = on_change
        self._person_dir = person_dir
        self._style = style
        self._channel_path = channel_path
        self._chips: list = []
        self._drag_index = None
        self._drag_moved = False
        self._drag_x = 0
        self._skip_release = False
        self._tip_win = None
        self._fit_width = 0
        self.row = tk.Frame(self, bg="#f4f4f4", relief="groove", bd=1)
        self.row.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.row.bind("<Double-Button-1>", lambda _e: self._add_actor())
        self.row.bind("<Configure>", self._on_row_resize, add="+")
        # t279: 两行（每行 5 个人物），框子一直是两行高；讲员在第 0 列，人物在第 1–5 列平分
        line_h = self._chip_height()
        for r in range(CHIP_ROWS):
            self.row.grid_rowconfigure(r, minsize=line_h)
        for c in range(1, CHIPS_PER_ROW + 1):
            self.row.grid_columnconfigure(c, weight=1, uniform="cast_chip")
        self._render()

    # ---------- 名单 ----------
    def get_text(self) -> str:
        return self._text

    def _normalize(self, text: str) -> str:
        return project_manager.normalize_actor_text(text or "", self.max_present, project_manager.CAST_MAX_PEOPLE)

    def cast_with_portrait_fyi(self, text: str) -> str:
        from utility.cast_merge import default_key

        notes = {default_key(row): project_manager.split_actor_motion(row["body"])[1]
                 for row in cast_rows(self._text) if row["role"] == "person"}
        rows = cast_rows(text)
        for row in rows:
            note = notes.get(default_key(row))
            if note:
                base, _ = project_manager.split_actor_motion(row["body"])
                row["body"] = project_manager._with_actor_motion(base, note)
        return project_manager.format_actor_entries(rows)

    def set_text(self, text: str, *, notify: bool = True) -> None:
        self._text = self._normalize(text)
        self._render()
        if notify and callable(self._on_change):
            try:
                self._on_change(self._text)
            except Exception as exc:  # noqa: BLE001
                print(f"人物栏：保存名单失败 {exc}")

    def host_name(self) -> str:
        for row in cast_rows(self._text, self.max_present):
            if row.get("role") == "host":
                return project_manager.split_actor_motion(row.get("body") or "")[0]
        return ""

    def _rows_from_chips(self) -> list:
        return [dict(getattr(c, "_actor_entry", {}) or {}) for c in self._chips]

    # ---------- 卡片 ----------
    def _render(self) -> None:
        self._tip(None, False)
        for child in self.row.winfo_children():
            child.destroy()
        self._chips = []
        self._selected = []
        self._update_merge_btn()
        rows = cast_rows(self._text, self.max_present)
        if not rows:
            hint = tk.Label(self.row, text="（没有人物：双击这里添加讲员 / 人物）", bg="#f4f4f4", fg="#777")
            hint.grid(row=0, column=0, columnspan=CHIPS_PER_ROW + 1, sticky="w", padx=6, pady=2)
            hint.bind("<Double-Button-1>", lambda _e: self._add_actor())
            return
        for row in rows:
            self._pack_chip(row)
        self._layout_chips()

    @staticmethod
    def _chip_text(row: dict) -> str:
        return chip_text(row)

    def _chip_height(self) -> int:
        try:
            return tkfont.nametofont("TkDefaultFont").metrics("linespace") + 12
        except tk.TclError:
            return 26

    def _avail_width(self) -> int:
        try:
            width = int(self.row.winfo_width())
        except tk.TclError:
            width = 0
        return width if width > 200 else REF_WIDTH

    def _layout_chips(self) -> None:
        """t279: 讲员在第 0 列占两行；人物按顺序排成两行，每行 5 个（第 1–5 列）；字放不下就截成 ``..``。"""
        for chip in self._chips:
            chip.grid_forget()
        persons = [c for c in self._chips if c._actor_entry.get("role") != "host"]
        host = next((c for c in self._chips if c._actor_entry.get("role") == "host"), None)
        if host is not None:
            host.grid(row=0, column=0, rowspan=CHIP_ROWS, sticky="nsw", padx=(2, 2), pady=2)
        for j, chip in enumerate(persons):
            chip.grid(row=j // CHIPS_PER_ROW, column=1 + j % CHIPS_PER_ROW, sticky="w", padx=(2, 2), pady=2)
        self._fit_labels()

    def _fit_labels(self) -> None:
        width = self._avail_width()
        self._fit_width = width
        host = next((c for c in self._chips if c._actor_entry.get("role") == "host"), None)
        host_px = 0
        try:
            if host is not None:
                font = tkfont.Font(font=host._actor_text_label.cget("font"))
                host_px = min(font.measure(host._actor_full), HOST_TEXT_MAX_PX) + CHIP_EXTRA_PX
            for chip in self._chips:
                label = chip._actor_text_label
                font = tkfont.Font(font=label.cget("font"))
                limit = HOST_TEXT_MAX_PX if chip is host else person_text_px(width, host_px)
                text = fit_text(chip._actor_full, font, limit)
                if label.cget("text") != text:
                    label.configure(text=text)
        except tk.TclError:
            pass

    def _on_row_resize(self, _event=None) -> None:
        width = self._avail_width()
        if abs(width - self._fit_width) > 8:
            self._fit_labels()

    def _tip(self, chip, show: bool) -> None:
        """t279: 卡片上的字被截了时，鼠标放上去显示完整文字。"""
        win = getattr(self, "_tip_win", None)
        if win is not None:
            try:
                win.destroy()
            except tk.TclError:
                pass
            self._tip_win = None
        if not show or chip is None:
            return
        try:
            if chip._actor_text_label.cget("text") == chip._actor_full:
                return
            win = tk.Toplevel(chip)
            win.wm_overrideredirect(True)
            tk.Label(win, text=chip._actor_full, bg="#ffffe0", relief="solid", bd=1,
                     wraplength=520, justify=tk.LEFT).pack()
            win.wm_geometry(f"+{chip.winfo_rootx()}+{chip.winfo_rooty() + chip.winfo_height() + 2}")
            self._tip_win = win
        except tk.TclError:
            pass

    def _pack_chip(self, row: dict) -> None:
        text = self._chip_text(row)
        chip = tk.Frame(
            self.row, bg="white", relief="sunken", bd=1, cursor="fleur", takefocus=1,
            highlightthickness=2, highlightbackground="white", highlightcolor="#1a73e8",
        )
        fg = "#0b5394" if row.get("role") == "host" else "black"
        label = tk.Label(chip, text=text, bg="white", fg=fg, cursor="fleur", anchor="w")
        label.pack(fill=tk.BOTH, expand=True, padx=6, pady=1)
        chip._actor_entry = dict(row)
        chip._actor_full = text
        chip._actor_text_label = label
        for widget in (chip, label):
            widget.bind("<Enter>", lambda _e, c=chip: self._tip(c, True), add="+")
            widget.bind("<Leave>", lambda _e, c=chip: self._tip(c, False), add="+")
        for widget in (chip, label):
            widget.bind("<ButtonPress-1>", self._press)
            widget.bind("<Control-Button-1>", self._ctrl_press)  # t280: Ctrl+单击 加选 / 取消选
            widget.bind("<B1-Motion>", self._motion)
            widget.bind("<ButtonRelease-1>", self._release)
            widget.bind("<Double-Button-1>", self._double)
        chip.bind("<FocusIn>", lambda _e, c=chip, l=label: self._focus(c, l, True))
        chip.bind("<FocusOut>", lambda _e, c=chip, l=label: self._focus(c, l, False))
        chip.bind("<Delete>", lambda _e, c=chip: self._delete_selected(c))
        chip.bind("<BackSpace>", lambda _e, c=chip: self._delete_selected(c))
        chip.bind("<Control-v>", lambda _e, c=chip: self._paste_to_chip(c))
        chip.bind("<Control-V>", lambda _e, c=chip: self._paste_to_chip(c))
        self._chips.append(chip)

    @staticmethod
    def _focus(chip, label, on: bool) -> None:
        """t280: 焦点只画边框；蓝底表示「选中」（_paint）。"""
        try:
            chip.configure(highlightbackground="#1a73e8" if on else "white")
        except tk.TclError:
            pass

    # ---------- t280: 选中（单击 / Ctrl+单击） ----------
    SELECT_BG = "#9fc5ff"

    def _paint(self) -> None:
        for chip in self._chips:
            bg = self.SELECT_BG if chip in self._selected else "white"
            try:
                chip.configure(bg=bg)
                chip._actor_text_label.configure(bg=bg)
            except tk.TclError:
                pass

    def _select(self, chips) -> None:
        self._selected = [c for c in chips if c in self._chips]
        self._paint()
        self._update_merge_btn()

    def selected_indexes(self) -> list:
        """选中的卡片在名单里的位置（按选的先后）。"""
        return [self._chips.index(c) for c in self._selected if c in self._chips]

    def _ctrl_press(self, event) -> str:
        chip = self._chip_of(event.widget)
        if chip is None or chip not in self._chips:
            return "break"
        sel = list(self._selected)
        if chip in sel:
            sel.remove(chip)
        else:
            sel.append(chip)
        self._select(sel)
        try:
            chip.focus_set()
        except tk.TclError:
            pass
        self._drag_index = None
        self._drag_moved = False
        return "break"

    def _merge_indexes(self) -> list:
        rows = self._rows_from_chips()
        return [i for i in self.selected_indexes() if i < len(rows) and rows[i].get("role") != "host"]

    def can_merge(self) -> bool:
        return len(self._merge_indexes()) >= 2

    def attach_merge_button(self, btn) -> None:
        """「人物合并」按钮：选了 2 个以上人物才能按。"""
        self._merge_btn = btn
        self._update_merge_btn()

    def _update_merge_btn(self) -> None:
        btn = getattr(self, "_merge_btn", None)
        if btn is None:
            return
        try:
            btn.state(["!disabled"] if self.can_merge() else ["disabled"])
        except (tk.TclError, AttributeError):
            pass

    def merge_selected(self):
        """打开合并窗（按「人物合并」）。返回窗口（测试用）；不能合并返回 None。"""
        idx = self._merge_indexes()
        if len(idx) < 2:
            messagebox.showinfo("人物合并", "先选 2 个以上人物（单击选一个，Ctrl+单击加选）。讲员不参加合并。", parent=self)
            return None
        rows = self._rows_from_chips()
        selected = [self._chips[i] for i in idx]

        def confirm(body, portrait):
            if any(chip not in self._chips for chip in selected):
                messagebox.showwarning("人物合并", "演员表已更新，请重新选择要合并的人物。", parent=self)
                return False
            indexes = [self._chips.index(chip) for chip in selected]
            return self._apply_merge(indexes, body, portrait=portrait)

        return CastMergeDialog(self, [rows[i] for i in idx], on_done=confirm)

    def _apply_merge(self, indexes: list, body: str, *, portrait: str = "") -> bool:
        from utility import cast_merge

        rows = self._rows_from_chips()
        body = project_manager.normalize_cast_text(body or "")
        if not body or len(indexes) < 2:
            return False
        new_key = cast_merge.default_key({"role": "person", "body": body})
        if any(i not in indexes and cast_merge.default_key(row) == new_key for i, row in enumerate(rows)):
            messagebox.showwarning("人物合并", "该身份已在演员表中。请改名，或把这一位也选进合并。", parent=self)
            return False
        picked = [dict(rows[i]) for i in indexes]
        try:
            self._merge_assets(picked, body, portrait=portrait)
        except OSError as exc:
            messagebox.showerror("人物合并", f"保存肖像失败：{exc}", parent=self)
            return False
        if callable(self._on_merge):
            self._on_merge(picked, body)
        _, fyi = project_manager.split_actor_motion(picked[0]["body"])
        cast_body = project_manager._with_actor_motion(body, fyi)
        self.set_text(project_manager.format_actor_entries(cast_merge.merge_cast_rows(rows, indexes, cast_body)))
        return True

    def _chip_of(self, widget):
        while widget is not None and widget not in self._chips:
            widget = getattr(widget, "master", None)
        return widget

    def _press(self, event) -> None:
        chip = self._chip_of(event.widget)
        if chip is not None:
            try:
                chip.focus_set()
            except tk.TclError:
                pass
            if chip in self._chips:
                self._select([chip])  # t280: 单击 = 只选这一枚
        self._drag_index = self._chips.index(chip) if chip in self._chips else None
        if chip is not None and chip in self._chips and chip._actor_entry.get("role") == "host":
            self._drag_index = None  # t279: 讲员固定在最左那一格，不拖
        self._drag_moved = False
        self._drag_x = event.x_root
        self._drag_y = event.y_root

    def _motion(self, event) -> None:
        src = self._drag_index
        if src is None or src >= len(self._chips):
            return
        if not self._drag_moved and max(abs(event.x_root - self._drag_x),
                                        abs(event.y_root - getattr(self, "_drag_y", event.y_root))) < 6:
            return
        best, target = None, None
        for i, chip in enumerate(self._chips):  # t279: 两行，按到卡片中心的距离（横竖都算）找最近的人物
            if chip._actor_entry.get("role") == "host":
                continue
            cx = chip.winfo_rootx() + max(chip.winfo_width(), 1) / 2
            cy = chip.winfo_rooty() + max(chip.winfo_height(), 1) / 2
            dist = (event.x_root - cx) ** 2 + (event.y_root - cy) ** 2
            if best is None or dist < best:
                best, target = dist, i
        if target is None or target == src:
            return
        self._drag_moved = True
        self._chips.insert(target, self._chips.pop(src))
        self._drag_index = target
        self._layout_chips()

    def _release(self, _event) -> None:
        moved = self._drag_moved
        self._drag_index = None
        self._drag_moved = False
        if self._skip_release:
            self._skip_release = False
            return
        if moved:
            if callable(self._on_reorder):
                try:
                    self._on_reorder([dict(r) for r in self._rows_from_chips()])
                except Exception as exc:  # noqa: BLE001
                    print(f"演员栏：同步场景顺序失败 {exc}")
            # 人物在新顺序里重新编号，讲员留在被放到的位置。
            self.set_text(project_manager.format_actor_entries(self._rows_from_chips()))

    def _double(self, event) -> str:
        self._skip_release = True
        chip = self._chip_of(event.widget)
        if chip is not None:
            self._edit_actor(self._chips.index(chip))
        return "break"

    def _merge_assets(self, picked: list, body: str, *, portrait: str = "") -> dict:
        """Save the first selected portrait or an explicitly chosen replacement."""
        from utility import cast_merge

        out = {"portrait": cast_merge.merge_portrait_files(
            [self.portrait_path(row) for row in picked],
            self.portrait_dest({"role": "person", "body": body}),
            preferred=portrait, fallback=False,
        )}
        try:
            out["voice"] = cast_merge.merge_voice_settings(
                project_manager.PROJECT_CONFIG, [r.get("body") for r in picked], body)
            if out["voice"].get("changed"):
                project_manager.save_project_config(parent=self.winfo_toplevel())
        except Exception as exc:  # noqa: BLE001
            print(f"人物合并：声音没有并好 {exc}")
        return out

    def _delete_chip(self, chip) -> str:
        """删一枚（旧入口）：等于只选它再删。"""
        if chip not in self._chips:
            return "break"
        self._select([chip])
        return self._delete_selected(chip)

    def _delete_selected(self, chip=None) -> str:
        """t280: Delete：删掉所有选中的卡片（讲员也可以删），先问一次。"""
        sel = [c for c in self._selected if c in self._chips]
        if chip is not None and chip in self._chips and chip not in sel:
            sel = [chip]
        if not sel:
            return "break"
        rows = self._rows_from_chips()
        idx = sorted(self._chips.index(c) for c in sel)
        who = "、".join(f"「{self._chip_text(rows[i])}」" for i in idx)
        if messagebox.askyesno("人物", f"从名单里删掉{who}吗？（所有场景里的这些人和他们的台词也会去掉）", parent=self):
            for i in idx:
                self._notify_row("delete", rows[i])
            from utility.cast_merge import remove_cast_rows

            self.set_text(project_manager.format_actor_entries(remove_cast_rows(rows, idx)))
        return "break"

    def _notify_row(self, what: str, old_row: dict, new_row: dict | None = None) -> None:
        if what == "add":
            cb = self._on_row_add
            if not callable(cb):
                return
            try:
                cb(dict(old_row))
            except Exception as exc:  # noqa: BLE001
                print(f"演员栏：同步场景失败 {exc}")
            return
        cb = self._on_row_edit if what == "edit" else self._on_row_delete
        if not callable(cb):
            return
        try:
            cb(dict(old_row), dict(new_row)) if what == "edit" else cb(dict(old_row))
        except Exception as exc:  # noqa: BLE001
            print(f"演员栏：同步场景失败 {exc}")

    # ---------- 形象图 ----------
    def portrait_context(self) -> dict:
        """t280: 生成肖像用：{"scenes", "setting", "style"}（外面没给就只有风格）。"""
        ctx = {}
        if callable(self._portrait_context):
            try:
                ctx = dict(self._portrait_context() or {})
            except Exception as exc:  # noqa: BLE001
                print(f"人物栏：读场景失败 {exc}")
                ctx = {}
        ctx.setdefault("scenes", [])
        ctx.setdefault("setting", "")
        if not ctx.get("style"):
            ctx["style"] = self._style_now()
        return ctx

    def _style_now(self) -> str:
        try:
            return (self._style() if callable(self._style) else "") or ""
        except Exception:  # noqa: BLE001
            return ""

    def channel_avatar_dir(self) -> str:
        """频道自己的 avatar 目录（program/<频道>/avatar）；不知道频道返回 ""。"""
        from utility.portrait_candidates import channel_avatar_dir

        try:
            path = self._channel_path() if callable(self._channel_path) else (self._channel_path or "")
        except Exception:  # noqa: BLE001
            path = ""
        return channel_avatar_dir(path or "")

    def _person_folder(self) -> str:
        folder = ""
        if callable(self._person_dir):
            try:
                folder = self._person_dir() or ""
            except Exception:  # noqa: BLE001
                folder = ""
        return folder or os.path.join(self.channel_avatar_dir() or config.channel_avatar_library(), "story")

    def portrait_path(self, row: dict) -> str:
        body = project_manager.split_actor_motion((row.get("body") or "").strip())[0]
        if not body or project_manager.actor_is_absent(body):
            return ""
        from utility.content_pdf import find_actor_portrait_in

        local = find_actor_portrait_in(self._person_folder(), portrait_stem(body), self._style_now(), local_first=True)
        if local:
            return local
        if row.get("role") == "host":
            names = [body]
            bits = [p for p in body.split("/") if p]
            if len(bits) >= 3:
                names.append("/".join(bits[:3]))
            try:
                return config.find_avatar_png([portrait_stem(n) for n in names], self._style_now()) or ""
            except Exception:  # noqa: BLE001
                return ""
        from utility.content_pdf import find_actor_portrait_in, project_avatar_folders

        stem = portrait_stem(body)
        for folder in project_avatar_folders(self._person_folder()):
            path = find_actor_portrait_in(folder, stem, self._style_now(), local_first=True)
            if path:
                return path
        return ""

    def portrait_choices(self, row: dict, own: str) -> tuple:
        from utility.portrait_candidates import project_candidates

        paths = project_candidates(self._person_folder(), config.visual_style_token(self._style_now()),
                                   exclude=[own], body=row.get("body") or "")
        return paths, "本故事肖像"

    def library_portrait_choices(self, row: dict, own: str) -> tuple:
        from utility.portrait_candidates import channel_style_candidates

        return channel_style_candidates(self.channel_avatar_dir() or config.channel_avatar_library(),
                                        config.visual_style_token(self._style_now()),
                                        row.get("body") or "", exclude=[own])

    def library_dest(self, row: dict) -> str:
        """t281: 「生成肖像」存的地方 = 频道的肖像库 program/<频道>/avatar/<画面风格>/<性别_年龄_族裔_名字>.png
        （Alt+左／右翻的候选就从这里读；风格文件夹名按已有的对上，不分大小写，没有就新建）。
        不知道频道时存进通用库 D:\\AI_MEDIA\\avatar\\<画面风格>\\。"""
        from utility.portrait_candidates import match_style_folder

        body = project_manager.split_actor_motion((row.get("body") or "").strip())[0]
        stem = portrait_stem(body)
        if not stem:
            return ""
        token = config.visual_style_token(self._style_now()) or ""
        root = self.channel_avatar_dir() or config.channel_avatar_library()
        folder = (match_style_folder(root, token) or token) if token else ""
        return os.path.join(root, folder, stem + ".png") if folder else os.path.join(root, stem + ".png")

    def portrait_dest(self, row: dict) -> str:
        body = project_manager.split_actor_motion((row.get("body") or "").strip())[0]
        stem = portrait_stem(body)
        if not stem:
            return ""
        return os.path.join(self._person_folder(), stem + ".png")

    def paste_portrait(self, row: dict, parent=None) -> bool:
        """剪贴板里的图存成这一位的形象图。原来有图先改名备份（同 wf_actors）。"""
        from PIL import Image, ImageGrab

        parent = parent or self
        dest = self.portrait_dest(row)
        if not dest:
            messagebox.showwarning("形象图", "先填好这一位的名字 / 样子。", parent=parent)
            return False
        clip = ImageGrab.grabclipboard()
        if isinstance(clip, list):
            src = next((p for p in clip if p and os.path.isfile(p)), "")
            clip = Image.open(src) if src else None
        if clip is None:
            messagebox.showwarning("形象图", "剪贴板里没有图片。", parent=parent)
            return False
        try:
            img = clip if clip.mode in ("RGB", "RGBA") else clip.convert("RGBA")
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if os.path.isfile(dest):
                stem, ext = os.path.splitext(dest)
                n = 1
                while os.path.exists(f"{stem}.bak{n}{ext}"):
                    n += 1
                os.replace(dest, f"{stem}.bak{n}{ext}")
            img.save(dest, "PNG")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("形象图", f"保存失败：{exc}", parent=parent)
            return False
        return True

    def _paste_to_chip(self, chip) -> str:
        if chip in self._chips:
            row = self._rows_from_chips()[self._chips.index(chip)]
            if self.paste_portrait(row):
                messagebox.showinfo("形象图", f"已保存：{self._chip_text(row)}", parent=self)
        return "break"

    # ---------- 新增 / 修改 ----------
    def _add_actor(self) -> None:
        self._edit_actor(None)

    def _edit_actor(self, index) -> None:
        rows = self._rows_from_chips()
        row = dict(rows[index]) if index is not None and index < len(rows) else None
        has_host = any(r.get("role") == "host" for i, r in enumerate(rows) if i != index)
        ActorEditDialog(self, row, allow_host=not has_host, on_done=lambda new, i=index: self._apply_edit(i, new))

    def _apply_edit(self, index, new_row) -> None:
        rows = self._rows_from_chips()
        if new_row is None:  # 删除
            if index is not None and index < len(rows):
                self._notify_row("delete", rows[index])
                rows.pop(index)
        elif index is None:
            new_base, _ = project_manager.split_actor_motion(new_row.get("body") or "")
            for old in rows:
                old_base, _ = project_manager.split_actor_motion(old.get("body") or "")
                same_role = old.get("role") == new_row.get("role")
                if same_role and (new_row.get("role") == "host" or old_base == new_base):
                    messagebox.showinfo("人物", "这一位已经在名单里。", parent=self)
                    return
            if new_row.get("role") == "host":
                rows.insert(0, new_row)  # 讲员默认放在第 1 位（主持 / 讲述人）
            else:
                rows.append(new_row)  # 新人物加在名单最后
        else:
            old_row = rows[index]
            old_base, _ = project_manager.split_actor_motion(old_row["body"])
            new_base, _ = project_manager.split_actor_motion(new_row["body"])
            if old_row["role"] != new_row["role"] or old_base != new_base:
                self._notify_row("edit", old_row, new_row)
            rows[index] = new_row
        cap = project_manager.CAST_MAX_PEOPLE  # t279: 人物栏最多 10 个人物（讲员另算，只有 1 个）
        kept, n_person = [], 0
        for r in rows:
            if r.get("role") != "host":
                n_person += 1
                if n_person > cap:
                    continue
            kept.append(r)
        if len(kept) != len(rows):
            rows = kept
            messagebox.showinfo(
                "人物", f"人物栏最多 {cap} 个人物（讲员另算），多出来的没有加。一场的画面里还是最多 4 个人。", parent=self)
        if index is None and new_row is not None and any(
            project_manager.split_actor_motion(r.get("body") or "")[0]
            == project_manager.split_actor_motion(new_row.get("body") or "")[0]
            and r.get("role") == new_row.get("role")
            for r in rows
        ):
            self._notify_row("add", new_row)
        self.set_text(project_manager.format_actor_entries(rows))


class CastMergeDialog(tk.Toplevel):
    """Edit the first selected actor's identity and preview their portrait."""

    def __init__(self, panel, rows: list, *, on_done):
        from gui.actor_portrait_widgets import PersonEditBlock, PortraitBrowser

        super().__init__(panel.winfo_toplevel())
        self.on_done = on_done
        self.title("人物合并")
        self.transient(panel.winfo_toplevel())
        self.resizable(False, False)

        first, *others = rows
        frm = ttk.Frame(self, padding=12)
        frm.pack(fill=tk.BOTH, expand=True)
        ttk.Label(frm, text=f"保留：{chip_text(first)}").pack(anchor="w")
        ttk.Label(frm, text="替换：" + "、".join(chip_text(row) for row in others),
                  wraplength=520).pack(anchor="w", pady=(0, 8))

        image = ttk.Label(frm, anchor="center")
        image.pack(fill=tk.X)
        caption = tk.StringVar()
        ttk.Label(frm, textvariable=caption, wraplength=520).pack()
        self.browser = PortraitBrowser(image, caption, size=(320, 320))
        current = panel.portrait_path(first)
        candidates, source = panel.portrait_choices(first, current)
        self.browser.reset(current, candidates, source)

        self.fields = PersonEditBlock(frm, show_note=False)
        self.fields.pack(pady=(8, 0))
        identity = _cast_identity_fields(first.get("body") or "")
        self.fields.fill(format_actor_edit_fields(
            identity["gender"], identity["age"], identity["race"], identity["name"]
        ))
        ttk.Label(frm, text="合并后的身份会替换所有选中的人物。每场的表演备注会保留。").pack(pady=(8, 0))
        btns = ttk.Frame(frm)
        btns.pack(pady=(10, 0))
        ttk.Button(btns, text="确定", command=self._ok).pack(side=tk.LEFT, padx=6)
        ttk.Button(btns, text="取消", command=self.destroy).pack(side=tk.LEFT, padx=6)
        self.bind("<Alt-Left>", lambda _e: self._step(-1))
        self.bind("<Alt-Right>", lambda _e: self._step(1))
        self.bind("<Return>", lambda _e: self._ok())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.grab_set()
        self.fields.identity_inputs[-1].focus_set()

    def _step(self, delta: int) -> str:
        self.browser.step(delta)
        return "break"

    def _ok(self) -> None:
        body = self.fields.ident().replace("|", "")
        if not self.fields.n.get().replace("|", "").strip():
            messagebox.showwarning("人物合并", "先填名字。", parent=self)
            return
        if self.on_done(body, self.browser.picked()):
            self.destroy()


class ActorEditDialog(tk.Toplevel):
    """一位讲员 / 人物的预览与修改。t443u: 和魔法工作流的「人物」窗同一套部件（gui/actor_portrait_widgets）：
    最上面是大图；性别 / 年龄 / 民族 / 名字；声音。
    Alt+左／右不换人：人物翻 D:\\AI_MEDIA\\avatar\\<画面风格>\\ 里的图，「用这张」或确认 = 设为这一位的形象图。"""

    def __init__(self, panel: StoryActorPanel, row, *, allow_host: bool, on_done):
        from gui.actor_portrait_widgets import PersonEditBlock, PortraitBrowser

        super().__init__(panel.winfo_toplevel())
        self.panel = panel
        self.on_done = on_done
        self.is_new = row is None
        row = row or {"role": "person", "body": "woman/mature/chinese"}
        self._opened = dict(row)
        self._person_portrait = panel.portrait_path(row) if row.get("role") != "host" else ""
        self.title("新增人物" if self.is_new else "人物")
        self.transient(panel.winfo_toplevel())
        self.resizable(True, True)
        self.minsize(660, 820)

        full = (row.get("body") or "").strip()
        body = project_manager.split_actor_motion(full)[0]
        self.role_var = tk.StringVar(value=row.get("role") or "person")
        self.host_var = tk.StringVar(value=body if row.get("role") == "host" else "")

        frm = ttk.Frame(self, padding=10)
        frm.pack(fill=tk.BOTH, expand=True)
        # 图在最上面，占满宽度
        self.img_lbl = tk.Label(frm, text="（没有形象图）\nCtrl+V 贴图", bg="#eee", relief="sunken")
        self.img_lbl.pack(fill=tk.X, pady=(0, 2))
        self.caption_var = tk.StringVar()
        ttk.Label(frm, textvariable=self.caption_var, foreground="#555", wraplength=620).pack(pady=(0, 4))
        self.browser = PortraitBrowser(self.img_lbl, self.caption_var, size=(560, 600))
        self.title_var = tk.StringVar()
        ttk.Label(frm, textvariable=self.title_var, font=("TkDefaultFont", 12, "bold")).pack(pady=(2, 6))

        role_row = ttk.Frame(frm)
        role_row.pack(pady=(0, 6))
        rb_host = ttk.Radiobutton(role_row, text="讲员", value="host", variable=self.role_var, command=self._sync)
        rb_host.pack(side=tk.LEFT)
        ttk.Radiobutton(role_row, text="人物", value="person", variable=self.role_var, command=self._sync).pack(side=tk.LEFT, padx=(8, 0))
        if not allow_host and self.role_var.get() != "host":
            rb_host.state(["disabled"])

        self.host_frm = ttk.Frame(frm)
        ttk.Label(self.host_frm, text="讲员（音色表）").pack(side=tk.LEFT, padx=(0, 6))
        opts = [x for x in config.narrator_person_options() if (x or "").strip()]
        if self.host_var.get() and self.host_var.get() not in opts:
            opts = [self.host_var.get()] + opts
        if not self.host_var.get() and opts:
            self.host_var.set(opts[0])
        host_combo = ttk.Combobox(self.host_frm, textvariable=self.host_var, values=opts, width=30)
        host_combo.pack(side=tk.LEFT)
        host_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_fields())

        self.person_frm = PersonEditBlock(frm, show_note=False)
        identity = _cast_identity_fields(full if row.get("role") != "host" else "woman/mature/chinese")
        self.person_frm.fill(format_actor_edit_fields(
            identity["gender"], identity["age"], identity["race"], identity["name"]
        ))
        self.person_frm.on_change(self._on_fields)

        self.voice_var = tk.StringVar()
        self.voice_frm = ttk.Frame(frm)
        ttk.Label(self.voice_frm, text="声音").pack(side=tk.LEFT, padx=(0, 8))
        self.voice_box = ttk.Combobox(self.voice_frm, textvariable=self.voice_var, values=(), width=18, state="readonly")
        self.voice_box.pack(side=tk.LEFT)

        _, saved_fyi = project_manager.split_actor_motion(full)
        self.portrait_fyi = tk.StringVar(value=saved_fyi if row.get("role") != "host" else "")
        self.fyi_frm = ttk.Frame(frm)
        ttk.Label(self.fyi_frm, text="肖像 FYI").pack(side=tk.LEFT, padx=(0, 8))
        self.fyi_entry = ttk.Entry(self.fyi_frm, textvariable=self.portrait_fyi)
        self.fyi_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.hint_var = tk.StringVar()
        self.hint_lbl = ttk.Label(frm, textvariable=self.hint_var, wraplength=620, foreground="#555")

        self.btns = ttk.Frame(frm)
        ttk.Button(self.btns, text="贴图 (Ctrl+V)", command=self._paste).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(self.btns, text="用这张", command=self._use_picked).pack(side=tk.LEFT, padx=(0, 6))
        self.gen_btn = ttk.Button(self.btns, text="生成肖像", command=self._gen_portrait)  # t280
        self.gen_btn.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(self.btns, text="增加人物", command=self._add_person).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(self.btns, text="确认", command=self._ok).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(self.btns, text="取消", command=self.destroy).pack(side=tk.LEFT)

        self.img_lbl.bind("<Button-1>", lambda _e: self._step(1))
        self.img_lbl.bind("<Button-3>", lambda _e: self._step(-1))
        self.bind("<Control-Alt-Left>", lambda _e: self._step(-1, library=True))
        self.bind("<Control-Alt-Right>", lambda _e: self._step(1, library=True))
        self.bind("<Alt-Left>", lambda _e: self._step(-1))
        self.bind("<Alt-Right>", lambda _e: self._step(1))
        self.bind("<Control-Left>", lambda _e: self._step_person(-1))
        self.bind("<Control-Right>", lambda _e: self._step_person(1))
        for sequence in ("<Control-v>", "<Control-V>", "<<Paste>>"):
            self.bind(sequence, self._paste_event)
            # A widget binding runs before Entry/Combobox's default text paste.
            host_combo.bind(sequence, self._paste_event)
            for field in self.person_frm.identity_inputs:
                field.bind(sequence, self._paste_event)
        self.bind("<Return>", lambda _e: self._ok())
        self.bind("<Escape>", lambda _e: self.destroy())
        self._ident = None
        self._sync()
        self.grab_set()
        self.focus_set()

    def _add_person(self) -> None:
        """预览这一位时也可以再加一个新人物。新人物进名单最后，并写进每一场 actor 的最后。"""
        try:
            self.grab_release()
        except tk.TclError:
            pass
        try:
            self.panel._add_actor()
        finally:
            if self.winfo_exists():
                try:
                    self.grab_set()
                except tk.TclError:
                    pass

    def _step(self, delta: int, library: bool = False) -> str:
        choices = self.panel.library_portrait_choices if library else self.panel.portrait_choices
        candidates, source = choices(self._row(), self.browser.current)
        self.browser.step_from(delta, candidates, source, library=library)
        return "break"

    def _step_person(self, delta: int) -> str:
        role = self.role_var.get()
        choices = [row for row in self.panel._rows_from_chips() if row.get("role") == role]
        if role == "host":
            names = config.narrator_person_options()
            choices = [{"role": "host", "body": name} for name in names if name]
        if not choices:
            return "break"

        def identity(row):
            return project_manager.split_actor_motion(row.get("body") or "")[0]

        current = identity(self._row())
        index = next((i for i, row in enumerate(choices) if identity(row) == current), None)
        picked = choices[(index + delta) % len(choices)] if index is not None else choices[0 if delta > 0 else -1]
        if role == "host":
            self.host_var.set(identity(picked))
        else:
            _, note = project_manager.split_actor_motion(picked.get("body") or "")
            self.portrait_fyi.set(note)
            self._person_portrait = self.panel.portrait_path(picked)
            self.person_frm.fill(identity(picked))
        self._ident = None
        self.voice_var.set("")
        self._on_fields()
        return "break"

    def _row(self) -> dict:
        if self.role_var.get() == "host":
            return {"role": "host", "label": "讲员", "body": (self.host_var.get() or "").strip()}
        return {
            "role": "person",
            "label": self._opened.get("label") or "人物",
            "body": project_manager._with_actor_motion(
                self.person_frm.ident().replace("|", ""), self._portrait_fyi_text()
            ),
        }

    def _portrait_fyi_text(self) -> str:
        # These separators delimit actors in the serialized cast.
        return clean_actor_note(self.portrait_fyi.get().translate(str.maketrans("|;；", "，，，")))

    def _sync(self) -> None:
        for w in (self.host_frm, self.person_frm, self.voice_frm, self.fyi_frm, self.hint_lbl, self.btns):
            w.pack_forget()
        if self.role_var.get() == "host":
            self.host_frm.pack(pady=(0, 6))
            self.hint_var.set("Alt+←／→ 本故事 · Ctrl+Alt+←／→ 频道同画风图库\nCtrl+←／→ 换讲员 · Ctrl+V 贴图 · 确认保存")
        else:
            self.person_frm.pack(pady=(0, 6))
            self.hint_var.set("Alt+←／→ 本故事 · Ctrl+Alt+←／→ 频道同画风图库\nCtrl+←／→ 换人物 · Ctrl+V 贴图 · 确认保存")
        self.voice_frm.pack(pady=(4, 6))
        if self.role_var.get() == "person":
            self.fyi_frm.pack(fill=tk.X, padx=18, pady=(0, 6))
        self.hint_lbl.pack(pady=(0, 6))
        self.btns.pack(pady=(4, 0))
        self._ident = None
        self._on_fields()

    def _on_fields(self) -> None:
        row = self._row()
        self.title_var.set(chip_text(row))
        ident = (row["role"], project_manager.split_actor_motion(row.get("body") or "")[0])
        if ident == self._ident:
            return
        self._ident = ident
        self._refresh_voice()
        self._show_portrait()

    def _show_portrait(self) -> None:
        row = self._row()
        current = self.panel.portrait_path(row) if row["role"] == "host" else self._person_portrait
        cands, label = self.panel.portrait_choices(row, current)
        self.browser.reset(current, cands, label,
                           empty_text="（没有形象图）  Alt+←／→ 翻图库 / Ctrl+V 贴图")

    def _use_picked(self) -> bool:
        src = self.browser.picked()
        row = self._row()
        if not src:
            return False
        dest = self.panel.portrait_dest(row)
        if not dest:
            messagebox.showwarning("形象图", "先填好这一位的名字 / 样子。", parent=self)
            return False
        from utility.portrait_candidates import apply_portrait_choice

        try:
            self._person_portrait = apply_portrait_choice(src, dest)
        except OSError as exc:
            messagebox.showerror("形象图", f"设为形象图失败：{exc}", parent=self)
            return False
        self._ident = None
        self._show_portrait()
        return True

    def _refresh_voice(self) -> None:
        """t95u: \u58f0\u97f3\u4e0b\u62c9:\u7528\u6237\u9009\u5b9a\u4f18\u5148,\u5426\u5219\u6309\u6027\u522b/\u5e74\u9f84/\u65cf\u88d4\u9ed8\u8ba4\u3002"""
        import config_prompt

        row = self._row()
        opts = tuple(config_prompt.voice_choices_for_actor(row.get("body") or ""))
        self.voice_box.configure(values=opts)
        cur = self.voice_var.get()
        if cur not in opts:
            self.voice_var.set(config_prompt.chosen_actor_voice(row.get("body") or "", row["role"]) if opts else "")

    def _save_voice(self, row: dict) -> None:
        import config_prompt

        voice = (self.voice_var.get() or "").strip()
        pc = project_manager.PROJECT_CONFIG
        if not voice or not isinstance(pc, dict):
            return
        key = config_prompt.actor_voice_storage_key(row.get("body") or "", row["role"])
        if not key:
            return
        table = pc.get("actor_voices")
        if not isinstance(table, dict):
            table = {}
            pc["actor_voices"] = table
        if table.get(key) == voice:
            return
        table[key] = voice
        try:
            project_manager.save_project_config(parent=self.panel.winfo_toplevel())
        except Exception:  # noqa: BLE001
            pass

    def show_candidate(self, path: str) -> None:
        """t281: 大图翻到 path 这张候选（刚生成的肖像）；候选里没有就放在最前面。"""
        if not path or not os.path.isfile(path):
            return
        key = os.path.normcase(os.path.abspath(path))
        items = list(self.browser.items)
        k = next((i for i, p in enumerate(items) if os.path.normcase(os.path.abspath(p)) == key), -1)
        if k < 0:
            items.insert(0, path)
            k = 0
        self.browser.items = items
        self.browser.pos = k
        self.browser.show()

    def _paste_event(self, event) -> str | None:
        if event.widget is self.fyi_entry:
            return None
        return self._paste()

    def _paste(self) -> str:
        row = self._row()
        if self.panel.paste_portrait(row, parent=self):
            if row["role"] == "person":
                self._person_portrait = self.panel.portrait_dest(row)
            self._show_portrait()
        return "break"

    def _gen_portrait(self, *, runner=None) -> None:
        """t280: 生成肖像：Strata 写提示词（所有场景里这一位的描述 + 地域 / 时代 / 舞台 + 风格）→ Gemini 或 ComfyUI 文生图
        → 存成这一位的形象图（原来的 .bak 备份）→ 显示。讲员不用（讲员形象按音色表）。"""
        row = self._row()
        if row.get("role") == "host":
            messagebox.showinfo("生成肖像", "讲员的形象按音色表固定，不生成。", parent=self)
            return
        body = project_manager.split_actor_motion((row.get("body") or "").strip())[0]
        dest = self.panel.library_dest(row)  # t281: 存进频道肖像库（当前画面风格），Alt+左／右能翻到
        if not body or len([b for b in body.split("/") if b.strip()]) < 4 or not dest:
            messagebox.showwarning("生成肖像", "先填好 性别 / 年龄 / 族裔 / 名字。", parent=self)
            return
        from utility import portrait_gen
        from gui.actor_portrait_widgets import choose_portrait_backend

        picked = choose_portrait_backend(self)
        if picked is None:
            return
        backend, backend_label = picked
        fyi = self._portrait_fyi_text()
        ctx = self.panel.portrait_context()
        try:
            self.gen_btn.state(["disabled"])
        except tk.TclError:
            pass
        self.hint_var.set(f"生成肖像：Strata 写提示词 → {backend_label} 出图…")

        def job():
            return portrait_gen.generate_portrait(body, ctx.get("scenes") or [], dest,
                                                  setting=ctx.get("setting") or "", style=ctx.get("style") or "",
                                                  ratio=ctx.get("ratio") or "", backend=backend, fyi=fyi)

        def done(res):
            try:
                if not self.winfo_exists():
                    return
                self.gen_btn.state(["!disabled"])
            except tk.TclError:
                return
            if res.get("ok"):
                self._ident = None
                self._show_portrait()
                self.show_candidate(res.get("path") or "")
                self.hint_var.set(f"已生成肖像，存进频道肖像库：{res.get('path')}。"
                                  "「用这张」或确认 = 设为这一位的肖像。")
            else:
                self.hint_var.set("")
                messagebox.showwarning("生成肖像", res.get("error") or "没有生成。", parent=self)

        (runner or portrait_gen.run_in_background)(self, job, done)

    def _ok(self) -> None:
        row = self._row()
        if not (row.get("body") or "").strip():
            messagebox.showwarning("人物", "先选 / 填好这一位。", parent=self)
            return
        if self.browser.picked():
            if not self._use_picked():
                return
        elif row["role"] == "person" and self._person_portrait:
            from utility.portrait_candidates import apply_portrait_choice

            try:
                apply_portrait_choice(self._person_portrait, self.panel.portrait_dest(row))
            except OSError as exc:
                messagebox.showerror("形象图", f"保存肖像失败：{exc}", parent=self)
                return
        self._save_voice(row)
        self.destroy()
        self.on_done(row)
