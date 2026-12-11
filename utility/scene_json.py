"""scene JSON helpers (moved verbatim from gui/downloader.py)."""
import json
from utility.file_util import safe_clipboard_json_copy


def _parse_scene_json_list(raw) -> list[dict]:
    """解析 scene_content JSON 文本或 list。"""
    if isinstance(raw, list):
        return [e for e in raw if isinstance(e, dict)]
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return []
        try:
            parsed = json.loads(safe_clipboard_json_copy(s))
        except (json.JSONDecodeError, TypeError):
            return []
        if isinstance(parsed, list):
            return [e for e in parsed if isinstance(e, dict)]
        if isinstance(parsed, dict):
            return [parsed]
    return []


def top_level_array_spans(text: str) -> list[tuple[int, int]]:
    """JSON 数组里每一条的字符范围 ``[start, end)``。

    只认最外层 ``[ ]`` 里的值。字符串里的括号不算。最后一条还没写完也算一条，
    这样编辑到一半也能知道光标在第几条。
    """
    n = len(text)
    i = 0
    while i < n and text[i] in " \t\r\n":
        i += 1
    if i >= n or text[i] != "[":
        return []
    i += 1
    spans: list[tuple[int, int]] = []
    depth = 1
    in_str = False
    esc = False
    start: int | None = None
    while i < n:
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
                if depth == 1 and start is not None:
                    spans.append((start, i + 1))
                    start = None
            i += 1
            continue
        if c == '"':
            if depth == 1 and start is None:
                start = i
            in_str = True
            i += 1
            continue
        if c in "{[":
            if depth == 1 and start is None:
                start = i
            depth += 1
            i += 1
            continue
        if c in "}]":
            depth -= 1
            if depth < 1:
                if start is not None:
                    spans.append((start, i))
                return spans
            if depth == 1 and start is not None:
                spans.append((start, i + 1))
                start = None
            i += 1
            continue
        if depth == 1 and start is None and c in "-0123456789tfn":
            j = i + 1
            while j < n and text[j] not in ",]} \t\r\n":
                j += 1
            spans.append((i, j))
            i = j
            continue
        i += 1
    if start is not None:
        spans.append((start, n))
    return spans


def scene_array_place_label(text: str, offset: int) -> str:
    """编辑框标题用的一句：一共多少条，光标在第几条。"""
    if not (text or "").strip():
        return "共 0 条"
    spans = top_level_array_spans(text)
    if not spans:
        if text.lstrip().startswith("["):
            return "共 0 条"
        return "还不是 JSON 数组"
    total = len(spans)
    head = f"共 {total} 条"
    if offset < 0:
        offset = 0
    for i, (start, end) in enumerate(spans, 1):
        if start <= offset < end:
            return f"{head} · 当前第 {i} 条"
    if offset < spans[0][0]:
        return head
    for i in range(len(spans) - 1):
        if spans[i][1] <= offset < spans[i + 1][0]:
            return f"{head} · 第 {i + 1} 条和第 {i + 2} 条之间"
    return f"{head} · 在最后一条之后"


def scene_array_index(text: str, offset: int) -> int:
    """光标落在某一条里面时返回第几条（从 1 计）。落在两条之间、或还不是数组，返回 0。"""
    if offset < 0:
        offset = 0
    for i, (start, end) in enumerate(top_level_array_spans(text or ""), 1):
        if start <= offset < end:
            return i
    return 0


def _scene_content_nonempty_value(scene_content) -> bool:
    """``scene_content`` 是否为非空 list 或可解析的非空 JSON。"""
    if not scene_content:
        return False
    if isinstance(scene_content, list):
        return bool(scene_content)
    if isinstance(scene_content, str):
        t = scene_content.strip()
        if not t:
            return False
        try:
            parsed = json.loads(t)
            return bool(parsed) if isinstance(parsed, list) else bool(parsed)
        except json.JSONDecodeError:
            return bool(t)
    return False
