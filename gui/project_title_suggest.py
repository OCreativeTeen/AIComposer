"""名称建议：本机 Strata 出 3 个名字，再在一个小窗里选。

生成场景之后，这是下一次新建项目用的名字，不改故事名，也不改已有项目。
故事还没有名称时，另一次只读分析报告，写进故事名称。
魔法工作流里双击标题，仍是手工改当前项目的名字。
"""
from __future__ import annotations

import json
import queue
import re
import threading
import tkinter as tk
import tkinter.ttk as ttk
from typing import Callable

SCENE_TEXT_FIELDS = (
    "caption", "visual", "speak_action", "speaking", "voiceover", "scene_narration",
    "narration_content", "narration", "content",
)
SCENE_TEXT_MAX_CHARS = 6000
TITLE_MAX_CHARS = 60
_CJK = re.compile(r"[\u3400-\u9fff]")


def scenes_text_for_titles(scenes, max_chars: int = SCENE_TEXT_MAX_CHARS) -> str:
    """所有场景的文字内容（讲话、旁白、叙事、标题、描述），去掉 <N> 标记，截到 max_chars。"""
    parts: list[str] = []
    for scene in scenes or []:
        if not isinstance(scene, dict):
            continue
        for key in SCENE_TEXT_FIELDS:
            val = scene.get(key)
            if isinstance(val, (list, dict)):
                val = json.dumps(val, ensure_ascii=False)
            text = re.sub(r"<\s*\d+(?:\.\d+)?\s*>", " ", str(val or ""))
            text = re.sub(r"\s+", " ", text).strip()
            if text:
                parts.append(text)
    out = "\n".join(parts)
    return out[:max_chars].rstrip()


def content_is_chinese(text: str) -> bool:
    letters = [c for c in (text or "") if c.isalpha()]
    if not letters:
        return False
    return sum(1 for c in letters if _CJK.match(c)) / len(letters) >= 0.2


def _clean_title(raw: str) -> str:
    t = str(raw or "").strip()
    t = re.sub(r"^\s*(?:[-*•·]+|\(?\d+[.)、:：]|（\d+）|第[一二三1-3]个?[:：、]?)\s*", "", t)
    t = re.sub(r"^(?:标题|名称|项目名称?|title|name)\s*\d*\s*[:：]\s*", "", t, flags=re.I)
    t = t.strip().strip("\"'“”‘’「」『』《》【】*`").strip()
    t = re.sub(r"\s+", " ", t)
    return t


def parse_title_suggestions(text: str, n: int = 3, exclude: str = "") -> list[str]:
    """从 LLM 回答里取出项目名：JSON 数组 / {"titles": [...]} / 每行一个都行。去重、去掉和当前名称一样的。"""
    raw = str(text or "")
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S | re.I)
    raw = re.sub(r"```(?:json)?", "", raw, flags=re.I).strip()
    items: list = []
    m = re.search(r"\[.*\]", raw, flags=re.S)
    candidates = [m.group(0)] if m else []
    m2 = re.search(r"\{.*\}", raw, flags=re.S)
    if m2:
        candidates.append(m2.group(0))
    for cand in candidates:
        try:
            data = json.loads(cand)
        except ValueError:
            continue
        if isinstance(data, dict):
            data = next((v for v in data.values() if isinstance(v, list)), [])
        if isinstance(data, list):
            for x in data:
                if isinstance(x, dict):
                    x = x.get("title") or x.get("name") or next((v for v in x.values() if isinstance(v, str)), "")
                if isinstance(x, str):
                    items.append(x)
        if items:
            break
    if not items:
        for line in raw.splitlines():
            line = line.strip()
            if not line or line.endswith((":", "：")):
                continue
            items.extend(p for p in re.split(r"\s*[|｜/]\s*(?=\S)", line) if p) if line.count("|") >= 2 else items.append(line)
    out: list[str] = []
    seen = {(exclude or "").strip().casefold()} if exclude else set()
    for x in items:
        t = _clean_title(x)
        if not t or len(t) > TITLE_MAX_CHARS or t.casefold() in seen:
            continue
        seen.add(t.casefold())
        out.append(t)
        if len(out) >= n:
            break
    return out


_TRAD_ONLY = set("這們說個來時對會為麼經過還與兒後點裡學問題開關將讓從當應該實現發見機語萬試臉頭聽")
_SIMP_ONLY = set("这们说个来时对会为么经过还与儿后点里学问题开关将让从当应该实现发见机语万试脸头听")


def content_is_traditional(text: str) -> bool:
    t = sum(1 for c in (text or "") if c in _TRAD_ONLY)
    s = sum(1 for c in (text or "") if c in _SIMP_ONLY)
    return t > s


def _title_prompt(chinese: bool, traditional: bool = False, *, from_scenes: bool = True) -> str:
    # t168u: 整个故事的总名字，不是某一场的标题；文字跟内容同一种字体（繁/简）
    if chinese:
        lang = "Traditional Chinese (繁體中文)" if traditional else "Simplified Chinese (简体中文)"
    else:
        lang = "the same language as the content"
    limit = "at most 16 Chinese characters" if chinese else "at most 8 words"
    if from_scenes:
        source = (
            "Below is the story's scene content, scene by scene (caption, what is shown, what is said). "
            "Name the whole story from these scenes only. Do not use a theme that these scenes do not contain."
        )
    else:
        source = (
            "There is no scene content yet. Below is the story summary or the analysis report. "
            "Name the whole story from this text."
        )
    return (
        "You name a whole story. " + source + " "
        "Read all of it and propose exactly 3 overall titles for the WHOLE story: its theme, its central relationship "
        "or its turning point. A title names the story as a whole; it is never just the caption of one scene. "
        f"Write them in {lang}. Each title is {limit}. "
        "Make the 3 titles clearly different from each other. No numbering, no quotes, no explanation. "
        'Return only a JSON array of 3 strings, for example ["…", "…", "…"].'
    )


def story_text_for_titles(scenes, summary: str = "", max_chars: int = SCENE_TEXT_MAX_CHARS) -> str:
    """每场一行（场景号、caption、speak_action / speaking、visual）。

    ``summary`` 只在调用方明确要带摘要时才写在前面。有场景内容时起名不传摘要。
    """
    head = f"摘要 / Summary: {summary.strip()}\n\n" if (summary or "").strip() else ""
    rows: list[str] = []
    for i, scene in enumerate(scenes or [], 1):
        if not isinstance(scene, dict):
            continue
        bits = []
        for key in ("caption", "speak_action", "speaking", "visual"):
            val = re.sub(r"<\s*\d+(?:\.\d+)?\s*>", " ", str(scene.get(key) or ""))
            val = re.sub(r"\s+", " ", val).strip()
            if val:
                bits.append(f"{key}: {val[:240]}")
        if bits:
            rows.append(f"[{i}] " + " | ".join(bits))
    return (head + "\n".join(rows))[:max_chars].rstrip()


def title_material(scenes, summary: str = "", source_text: str = "") -> tuple[str, str]:
    """起名用哪一段文字。

    已经有场景 JSON（caption / 画面 / 讲话）就只用场景，不用摘要，也不用分析报告。
    没有场景内容时，才用摘要和分析报告。
    返回 (文字, "scenes" 或 "fallback")。都没有则文字为空。
    """
    scene_text = (story_text_for_titles(scenes) or scenes_text_for_titles(scenes) or "").strip()
    if scene_text:
        return scene_text[:SCENE_TEXT_MAX_CHARS].rstrip(), "scenes"
    parts = []
    if (summary or "").strip():
        parts.append("摘要 / Summary:\n" + summary.strip())
    if (source_text or "").strip():
        parts.append("分析报告:\n" + source_text.strip())
    text = "\n\n".join(parts).strip()
    if not text:
        return "", ""
    return text[:SCENE_TEXT_MAX_CHARS].rstrip(), "fallback"


def suggest_project_titles(scenes, current: str = "", n: int = 3, source_text: str = "", summary: str = "",
                           avoid=()) -> list[str]:
    """本机 Strata（llm_api.MODEL_SIMPLE）出 n 个项目名。失败或没内容就抛 RuntimeError。不开手动窗口。

    有场景内容就从场景 JSON 起名。没有场景才用摘要或分析报告（``source_text``）。
    """
    text, kind = title_material(scenes, summary, source_text)
    if not text:
        raise RuntimeError("没有场景内容，也没有摘要或分析报告，不能生成项目名称。")
    import utility.llm_api as llm_api

    api = llm_api.LLMApi(llm_api.MODEL_SIMPLE)
    api.manual_fallback = False
    prompt = _title_prompt(content_is_chinese(text), content_is_traditional(text), from_scenes=(kind == "scenes"))
    avoid = [a for a in (avoid or []) if str(a or "").strip()]
    if avoid:  # t208u: 重新生成：不要重复已经被否掉的名字
        prompt += ("\nThe user rejected these titles; do NOT repeat them or close variants of them, "
                   "give 3 clearly different ones: " + json.dumps(avoid, ensure_ascii=False))
    answer = api.generate_text(prompt, text)
    titles = parse_title_suggestions(answer or "", n=n, exclude=current)
    if avoid:
        _bad = {str(a).strip().casefold() for a in avoid}
        titles = [x for x in titles if x.casefold() not in _bad]
    if not titles:
        raise RuntimeError("Strata 没有返回可用的项目名称。")
    return titles


def ask_project_title(
    parent,
    *,
    current: str,
    scenes,
    on_chosen: Callable[[str], None],
    title: str = "项目名称建议",
    source_text: str = "",
    summary: str = "",
    on_titles: Callable[[list], None] | None = None,
    heading: str = "",
) -> tk.Toplevel:
    """选名称的小窗：当前名称在最前（默认选中），后面是 3 个建议；可以直接改写。

    建议在后台线程生成，界面不卡；失败时只留当前名称并显示原因。选了和当前不同的名称才调用 ``on_chosen(name)``。
    """
    current = (current or "").strip()
    dlg = tk.Toplevel(parent)
    dlg.title(title)
    dlg.transient(parent)
    dlg.resizable(True, False)
    main = ttk.Frame(dlg, padding=12)
    main.pack(fill=tk.BOTH, expand=True)
    ttk.Label(main, text=heading or "选一个项目名称，或者直接改写：", wraplength=460, justify=tk.LEFT).pack(anchor=tk.W)
    # t105u: 列表和输入框字体放大约 1/3(从默认字体派生,跟随 DPI)
    import tkinter.font as tkfont

    _base = tkfont.nametofont("TkDefaultFont").actual()
    _size = int(_base.get("size") or 9)
    _big = tkfont.Font(dlg, family=_base.get("family"), size=(round(abs(_size) * 4 / 3) * (1 if _size > 0 else -1)))
    listbox = tk.Listbox(main, height=5, width=56, activestyle="dotbox", exportselection=False, font=_big)
    listbox.pack(fill=tk.X, pady=(6, 6))
    choices = [current or "（当前没有名称）"]
    listbox.insert(tk.END, f"{choices[0]}  （当前）")
    listbox.selection_set(0)
    name_var = tk.StringVar(value=current)
    entry = ttk.Entry(main, textvariable=name_var, width=58, font=_big)
    entry.pack(fill=tk.X)
    _, _kind = title_material(scenes, summary, source_text)
    _loading_text = (
        "正在根据场景内容生成建议…" if _kind == "scenes"
        else "还没有场景内容，正在根据摘要或分析报告生成建议…"
    )
    _done_note = "按场景内容" if _kind == "scenes" else "还没有场景，按摘要或分析报告"
    status = tk.Label(main, text=_loading_text, fg="#1a4fa0", anchor="w", justify=tk.LEFT)
    status.pack(fill=tk.X, pady=(6, 0))
    bar = ttk.Frame(main)
    bar.pack(fill=tk.X, pady=(10, 0))
    done = [False]
    # t208u: 重新生成：gen 是请求号（旧请求的结果丢掉）；rejected 是本窗口里被替换掉的建议（只拿来提示 Strata，
    # 不记历史）；auto 是程序放进输入框的值（用户没改过时，换建议会把输入框退回当前名称）
    st = {"gen": 0, "busy": False, "rejected": [], "auto": current, "recorded": False}

    def _shown() -> list:
        return list(choices[1:])

    def _record_final():
        # t208u: 只在关窗时记一次「最后显示的那 3 个」；被重新生成替换掉的不记
        if st["recorded"]:
            return
        st["recorded"] = True
        got = _shown()
        if got and callable(on_titles):
            try:
                on_titles(got)
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ 名字没有记进历史：{exc}")

    def _pick(_e=None):
        sel = listbox.curselection()
        if not sel:
            return
        i = sel[0]
        val = current if i == 0 else choices[i]
        st["auto"] = val
        name_var.set(val)

    def _close():
        done[0] = True
        st["gen"] += 1  # 还在跑的请求回来也不用了
        _record_final()
        try:
            dlg.destroy()
        except tk.TclError:
            pass

    def _ok(_e=None):
        name = (name_var.get() or "").strip()
        _close()
        if name and name != current:
            on_chosen(name)

    def _cancel(_e=None):
        _close()

    listbox.bind("<<ListboxSelect>>", _pick)
    listbox.bind("<Double-Button-1>", lambda e: (_pick(), _ok()))
    ttk.Button(bar, text="确定", command=_ok).pack(side=tk.RIGHT)
    ttk.Button(bar, text="取消", command=_cancel).pack(side=tk.RIGHT, padx=(0, 6))
    regen_btn = ttk.Button(bar, text="重新生成", command=lambda: _start(regen=True))
    regen_btn.pack(side=tk.RIGHT, padx=(0, 6))
    dlg.bind("<Return>", _ok)
    dlg.bind("<Escape>", _cancel)
    dlg.protocol("WM_DELETE_WINDOW", _cancel)

    results: queue.Queue = queue.Queue()

    def _work(gen: int, avoid: list):
        try:
            got = suggest_project_titles(scenes, current, source_text=source_text, summary=summary, avoid=avoid)
            results.put((gen, "ok", got))
        except Exception as exc:  # noqa: BLE001
            results.put((gen, "err", str(exc)))

    def _apply(kind, payload, regen):
        dlg.config(cursor="")
        if kind != "ok":
            status.config(text=f"建议没有生成：{payload}\n可以保留当前名称、直接改写，或再点「重新生成」。", fg="#b00020")
            return
        old = _shown()
        if regen:
            st["rejected"].extend(x for x in old if x not in st["rejected"])
        listbox.delete(1, tk.END)
        del choices[1:]
        for x in payload:
            choices.append(x)
            listbox.insert(tk.END, x)
        if (name_var.get() or "").strip() == (st["auto"] or "").strip() and st["auto"] in old:
            name_var.set(current)  # 没改过、原来选的是被替换掉的建议 → 退回当前名称
            st["auto"] = current
        listbox.selection_clear(0, tk.END)
        _now = (name_var.get() or "").strip()
        listbox.selection_set(choices.index(_now) if _now in choices[1:] else 0)
        status.config(
            text=f"已{'重新' if regen else ''}生成 {len(payload)} 个建议（本机 Strata，{_done_note}）。",
            fg="#0a6b0a",
        )

    def _poll(gen: int, regen: bool):
        if done[0] or gen != st["gen"]:
            return
        try:
            rgen, kind, payload = results.get_nowait()
        except queue.Empty:
            dlg.after(150, lambda: _poll(gen, regen))
            return
        if rgen != st["gen"]:  # 过时的结果
            dlg.after(150, lambda: _poll(gen, regen))
            return
        st["busy"] = False
        try:
            regen_btn.state(["!disabled"])
            _apply(kind, payload, regen)
        except tk.TclError:
            pass

    def _start(regen: bool = False):
        if done[0] or st["busy"]:
            return
        st["gen"] += 1
        st["busy"] = True
        gen = st["gen"]
        avoid = list(st["rejected"]) + (_shown() if regen else [])
        try:
            regen_btn.state(["disabled"])
            dlg.config(cursor="watch")
            status.config(text=("正在重新生成建议…" if regen else _loading_text), fg="#1a4fa0")
        except tk.TclError:
            pass
        threading.Thread(target=_work, args=(gen, avoid), daemon=True, name="title-suggest").start()
        dlg.after(150, lambda: _poll(gen, regen))

    _start()
    try:
        dlg.update_idletasks()
        x = parent.winfo_rootx() + 120
        y = parent.winfo_rooty() + 120
        dlg.geometry(f"+{x}+{y}")
    except tk.TclError:
        pass
    entry.focus_set()
    dlg._title_suggest = {"choices": choices, "name_var": name_var, "listbox": listbox, "pick": _pick, "ok": _ok,
                          "cancel": _cancel, "status": status, "regen": lambda: _start(regen=True),
                          "regen_btn": regen_btn, "state": st}
    return dlg
