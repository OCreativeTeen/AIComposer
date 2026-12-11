# -*- coding: utf-8 -*-
"""音频转录拆分：Whisper 对齐出词时间以后，按句子收成一场一场。

一场的长短用故事生成场景时选的最短、最长的 60%。字数按已有的语速折算：
115 个字大约 25 秒。原则上不要短于这个最短，也不要长过这个最长。
一句没到最短就和下一句接上；再接会超过最长就停。单独一句已经超过最长，
就在逗号、顿号、分号处切开。一句里没有这些标点、又比最长还长，就整句留在一场。
"""
from __future__ import annotations

import re

from utility.scene_prep import speaking_units

UNITS_PER_SECOND = 115 / 25.0
SPAN_FRACTION = 0.6
_SENTENCE_END = set("。！？!?…")
_CLAUSE_RE = re.compile(r"[^，,、；;：:]+[，,、；;：:]*")


def detail_limits(lo: int, hi: int) -> tuple[float, float, int, int]:
    """(最短秒, 最长秒, 最少字, 最多字)。秒数是生成场景那一对的 60%，字数按 115 字 / 25 秒。"""
    lo_s = float(lo) * SPAN_FRACTION
    hi_s = float(hi) * SPAN_FRACTION
    if hi_s < lo_s:
        lo_s, hi_s = hi_s, lo_s
    if hi_s <= lo_s:
        hi_s = lo_s + 1.0
    lo_u = max(1, int(round(lo_s * UNITS_PER_SECOND)))
    hi_u = max(lo_u, int(round(hi_s * UNITS_PER_SECOND)))
    return lo_s, hi_s, lo_u, hi_u


def sentences_from_words(words: list, punctuated: str) -> list[dict]:
    """把补过标点的全文对回每个词的起止，按句号、问号、叹号收成句子。

    对不回某个词时，这个词仍留在当前句里，不丢掉。
    """
    items = []
    for word in words or []:
        if not isinstance(word, dict):
            continue
        text = str(word.get("word") or "").strip()
        if not text:
            continue
        try:
            start = float(word.get("start") if word.get("start") is not None else word.get("end"))
            end = float(word.get("end") if word.get("end") is not None else start)
        except (TypeError, ValueError):
            continue
        items.append({"word": text, "start": start, "end": end})
    if not items:
        return []
    text = punctuated or ""
    pos = 0
    sentences: list[dict] = []
    current: list[dict] = []

    def flush() -> None:
        if not current:
            return
        body = "".join(item["word"] for item in current).strip()
        if body:
            sentences.append({
                "text": body,
                "start": current[0]["start"],
                "end": current[-1]["end"],
                "units": speaking_units(body),
            })
        current.clear()

    for index, item in enumerate(items):
        found = text.find(item["word"], pos) if text else -1
        if found < 0:
            current.append(item)
            continue
        pos = found + len(item["word"])
        current.append(item)
        if any(ch in _SENTENCE_END for ch in item["word"]):
            flush()
            continue
        next_at = len(text)
        if index + 1 < len(items):
            nxt = text.find(items[index + 1]["word"], pos)
            if nxt >= 0:
                next_at = nxt
        if any(ch in _SENTENCE_END for ch in text[pos:next_at]):
            flush()
            pos = next_at
    flush()
    return sentences


def _duration(piece: dict) -> float:
    return max(0.0, float(piece["end"]) - float(piece["start"]))


def _merge(parts: list) -> dict:
    text = "".join(part["text"] for part in parts).strip()
    return {
        "text": text,
        "start": parts[0]["start"],
        "end": parts[-1]["end"],
        "units": speaking_units(text),
    }


def _clause_slices(sentence: dict) -> list[dict]:
    bits = [bit.strip() for bit in _CLAUSE_RE.findall(sentence["text"]) if bit.strip()]
    if len(bits) < 2:
        return [sentence]
    total = sum(speaking_units(bit) for bit in bits) or 1
    span = _duration(sentence)
    done = 0
    cursor = float(sentence["start"])
    slices = []
    for index, bit in enumerate(bits):
        done += speaking_units(bit)
        end = float(sentence["end"]) if index == len(bits) - 1 else float(sentence["start"]) + span * done / total
        slices.append({"text": bit, "start": cursor, "end": end, "units": speaking_units(bit)})
        cursor = end
    return slices


def pack_pieces(pieces: list, min_sec: float, max_sec: float, min_units: int, max_units: int) -> list[dict]:
    """把句子收成一场一场。返回 [{text, start, end, units}]。"""
    flat: list[dict] = []
    for piece in pieces or []:
        if _duration(piece) > max_sec or int(piece.get("units") or 0) > max_units:
            flat.extend(_clause_slices(piece))
        else:
            flat.append(piece)
    groups: list[dict] = []
    bucket: list[dict] = []

    def close() -> None:
        if bucket:
            groups.append(_merge(bucket))
            bucket.clear()

    for piece in flat:
        if bucket:
            joined = "".join(part["text"] for part in bucket) + piece["text"]
            new_units = speaking_units(joined)
            new_dur = float(piece["end"]) - float(bucket[0]["start"])
            if new_dur > max_sec or new_units > max_units:
                close()
        bucket.append(piece)
    close()
    return groups
