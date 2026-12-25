"""音视频生成场景：按声音里比较长的停顿分场，不调用语言模型。

一场是两段长停顿之间的声音。短于最短秒数的并进旁边；长于最长秒数的强制再拆。
每一场的讲话用文字稿里落在这段时间里的原句。人物按文字稿里的说话人个数，用默认形象。
"""
from __future__ import annotations

import os
import re
import subprocess

SILENCE_NOISE = "-30dB"
SILENCE_MIN_SECONDS = 0.8  # 比换气长，才算一场和下一场之间的停顿

_DEFAULT_LOOKS = (
    "woman/youth/{eth}/人物{n}",
    "man/youth/{eth}/人物{n}",
)
_REGION_ETHNICITY = {
    "中国": "chinese",
    "日本": "chinese",
    "印度": "chinese",
    "美国": "english",
    "欧洲": "english",
}


def ethnicity_for_region(region: str) -> str:
    """人物长相跟地域走。说话语言不改人物的族裔。"""
    return _REGION_ETHNICITY.get((region or "").strip(), "chinese")


def default_actor_text(speaker_count: int, region: str = "") -> str:
    """文字稿里有几个人说话，就写几个默认人物。没有标记时算一个人。"""
    count = max(1, int(speaker_count or 1))
    eth = ethnicity_for_region(region)
    parts = []
    for n in range(1, count + 1):
        look = _DEFAULT_LOOKS[(n - 1) % len(_DEFAULT_LOOKS)].format(eth=eth, n=n)
        parts.append(look)
    return " | ".join(parts)


def speaker_count_from_transcript(transcript_text: str) -> int:
    from utility.media_transcript import parse_timed_transcript

    rows = parse_timed_transcript(transcript_text)
    if not rows:
        return 1
    return max(1, max(int(row.get("speaker") or 1) for row in rows))


def detect_silences(media_path: str, duration: float) -> list[tuple[float, float]]:
    """ffmpeg silencedetect。返回 [(开始, 结束), ...]，秒。"""
    from utility.ffmpeg_processor import ffmpeg_path

    path = (media_path or "").strip()
    if not path or not os.path.isfile(path):
        raise FileNotFoundError("找不到要分场的音频或视频。")
    result = subprocess.run(
        [
            ffmpeg_path, "-i", path,
            "-af", f"silencedetect=noise={SILENCE_NOISE}:d={SILENCE_MIN_SECONDS}",
            "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
    )
    silences: list[tuple[float, float]] = []
    pending = None
    for line in (result.stderr or "").splitlines():
        start_hit = re.search(r"silence_start:\s*([0-9.]+)", line)
        end_hit = re.search(r"silence_end:\s*([0-9.]+)", line)
        if start_hit:
            pending = float(start_hit.group(1))
        elif end_hit and pending is not None:
            silences.append((pending, float(end_hit.group(1))))
            pending = None
    if pending is not None and duration > pending:
        silences.append((pending, float(duration)))
    return silences


def _silence_cuts(duration: float, silences: list[tuple[float, float]]) -> list[float]:
    """长停顿的中点当作场与场的分界。开头和结尾的停顿不单独成场。"""
    cuts = []
    for start, end in silences:
        if end - start < SILENCE_MIN_SECONDS - 1e-6:
            continue
        if start <= 0.05 or end >= duration - 0.05:
            continue
        mid = (start + end) / 2.0
        if 0.05 < mid < duration - 0.05:
            cuts.append(mid)
    cuts.sort()
    cleaned = []
    for cut in cuts:
        if not cleaned or cut - cleaned[-1] >= 0.2:
            cleaned.append(cut)
    return cleaned


def _spans_from_cuts(duration: float, cuts: list[float]) -> list[list[float]]:
    points = [0.0] + list(cuts) + [float(duration)]
    spans = []
    for start, end in zip(points, points[1:]):
        if end - start > 0.05:
            spans.append([start, end])
    return spans or [[0.0, float(duration)]]


def _merge_short(spans: list[list[float]], lo: float, hi: float) -> list[list[float]]:
    """短于最短的一段并进旁边。并完会超过最长时，先留着，后面再拆。"""
    if len(spans) <= 1:
        return spans
    changed = True
    while changed and len(spans) > 1:
        changed = False
        for i, (start, end) in enumerate(spans):
            if end - start + 1e-6 >= lo:
                continue
            prev_len = (spans[i - 1][1] - spans[i - 1][0]) if i else None
            next_len = (spans[i + 1][1] - spans[i + 1][0]) if i + 1 < len(spans) else None
            choices = []
            if prev_len is not None:
                choices.append((prev_len, i - 1, i))
            if next_len is not None:
                choices.append((next_len, i, i + 1))
            if not choices:
                continue
            fit = [c for c in choices if (spans[c[2]][1] - spans[c[1]][0]) <= hi + 1e-6]
            _len, a, b = min(fit or choices, key=lambda c: c[0])
            spans[a] = [spans[a][0], spans[b][1]]
            del spans[b]
            changed = True
            break
    return spans


def _cut_inside(start: float, end: float, lo: float, hi: float, marks: list[float]) -> float:
    """在这一段里选一个拆点：尽量不超过最长，并且两边都还能留下最短。"""
    latest = end - lo
    target = start + hi
    inside = [m for m in marks if start + lo - 1e-6 <= m <= min(latest, target) + 1e-6]
    if inside:
        return max(inside)
    if latest > start + 0.05:
        return min(target, latest)
    return (start + end) / 2.0


def _force_split(spans: list[list[float]], lo: float, hi: float, marks: list[float]) -> list[list[float]]:
    out: list[list[float]] = []
    for start, end in spans:
        pieces = [[start, end]]
        guard = 0
        while pieces and guard < 400:
            guard += 1
            cur_s, cur_e = pieces[0]
            if cur_e - cur_s <= hi + 0.05:
                out.append(pieces.pop(0))
                continue
            cut = _cut_inside(cur_s, cur_e, lo, hi, marks)
            if cut <= cur_s + 0.05 or cut >= cur_e - 0.05:
                out.append(pieces.pop(0))
                continue
            pieces[0] = [cut, cur_e]
            pieces.insert(0, [cur_s, cut])
        out.extend(pieces)
    return out


def scene_time_spans(
    duration: float,
    silences: list[tuple[float, float]],
    lo: float,
    hi: float,
    sentence_starts: list[float] | None = None,
) -> list[tuple[float, float]]:
    """从停顿得到连续的场起止。第一场从 0 开始，最后一场到 duration。"""
    duration = float(duration or 0)
    if duration <= 0:
        return []
    lo = float(lo)
    hi = float(hi)
    if hi < lo:
        lo, hi = hi, lo
    cuts = _silence_cuts(duration, silences or [])
    spans = _spans_from_cuts(duration, cuts)
    spans = _merge_short(spans, lo, hi)
    marks = list(cuts)
    for stamp in sentence_starts or []:
        try:
            marks.append(float(stamp))
        except (TypeError, ValueError):
            continue
    spans = _force_split(spans, lo, hi, marks)
    spans = _merge_short(spans, lo, hi)
    spans = _force_split(spans, lo, hi, marks)
    rounded = []
    for i, (start, end) in enumerate(spans):
        start_n = 0.0 if i == 0 else round(start, 2)
        end_n = round(duration, 2) if i == len(spans) - 1 else round(end, 2)
        if rounded:
            start_n = rounded[-1][1]
        if end_n > start_n:
            rounded.append((start_n, end_n))
    if rounded:
        rounded[-1] = (rounded[-1][0], round(duration, 2))
    return rounded


def assign_overlapping_speech(scenes: list, transcript_text: str, duration: float) -> None:
    """把和这一场时间有交叉的整句都放进这场。

    一句从上一场说到这一场时，两场都留下这整句。只加文字，不改这一场的起止。
    下一场的开始仍等于上一场的结束。
    """
    from utility.media_transcript import _as_sentence, parse_timed_transcript

    rows = parse_timed_transcript(transcript_text)
    if not rows or not scenes:
        return
    spans = []
    for i, row in enumerate(rows):
        start = float(row["start"])
        end = float(rows[i + 1]["start"]) if i + 1 < len(rows) else float(duration or start + 1.0)
        if end <= start:
            end = start + 0.2
        spans.append((start, end, row))
    for scene in scenes:
        if not isinstance(scene, dict):
            continue
        try:
            scene_start = float(scene.get("start"))
            scene_end = float(scene.get("end"))
        except (TypeError, ValueError):
            continue
        picked = [
            (start, end, row)
            for start, end, row in spans
            if start < scene_end - 0.02 and end > scene_start + 0.02
        ]
        if not picked:
            continue
        parts = []
        previous = None
        for _start, _end, row in picked:
            speaker = int(row.get("speaker") or 1)
            sentence = _as_sentence(row.get("text") or "")
            if speaker != previous:
                parts.append(f"<{speaker}> {sentence}")
                previous = speaker
            else:
                parts.append(sentence)
        scene["speak_action"] = " ".join(parts).strip()
        scene.pop("speaking_timing", None)


def _caption(text: str) -> str:
    body = re.sub(r"[<＜]\d+[>＞]\s*", "", text or "").strip()
    body = re.sub(r"\s+", " ", body)
    return body[:18] or "这一场"


def build_silence_scenes(
    media_path: str,
    transcript_text: str,
    lo: float,
    hi: float,
    *,
    silences: list[tuple[float, float]] | None = None,
    duration: float | None = None,
    region: str = "",
) -> tuple[list[dict], str]:
    """按停顿生成场景。返回 (场景列表, 默认人物文字)。"""
    from utility.media_probe import _media_duration_seconds
    from utility.media_transcript import parse_timed_transcript

    text = (transcript_text or "").strip()
    if not text:
        raise ValueError("没有文字稿，不能把讲话写进场景。")
    rows = parse_timed_transcript(text)
    if not rows:
        raise ValueError("文字稿里没有带时间的句子。")
    length = float(duration) if duration else _media_duration_seconds(media_path)
    if length <= 0:
        length = max(float(row["start"]) for row in rows) + 1.0
    found = silences if silences is not None else detect_silences(media_path, length)
    spans = scene_time_spans(length, found, lo, hi, [float(row["start"]) for row in rows])
    if not spans:
        raise ValueError("没有分出场景。")
    speakers = speaker_count_from_transcript(text)
    actors = default_actor_text(speakers, region)
    scenes = []
    for index, (start, end) in enumerate(spans, 1):
        scenes.append({
            "episode": 1,
            "caption": f"第 {index} 场",
            "visual": "这一段声音所在的现场。",
            "actor": actors,
            "speak_action": "",
            "start": start,
            "end": end,
        })
    assign_overlapping_speech(scenes, text, length)
    for scene in scenes:
        scene["caption"] = _caption(str(scene.get("speak_action") or ""))
        if not str(scene.get("speak_action") or "").strip():
            scene["speak_action"] = ""
    return scenes, actors


def split_one_scene_by_silence(
    scene: dict,
    media_path: str,
    transcript_text: str,
    lo: float,
    hi: float,
) -> list[dict]:
    """只把已有的一场，按它这段时间里的停顿再拆开。拆不开就返回原来的一场。"""
    import copy

    try:
        start = float(scene.get("start"))
        end = float(scene.get("end"))
    except (TypeError, ValueError):
        return [scene]
    if end - start <= float(hi) + 0.05:
        return [scene]
    from utility.media_probe import _media_duration_seconds

    duration = _media_duration_seconds(media_path) or end
    silences = detect_silences(media_path, duration)
    local = []
    for a, b in silences:
        if b <= start or a >= end:
            continue
        local.append((max(a, start) - start, min(b, end) - start))
    from utility.media_transcript import parse_timed_transcript

    stamps = [
        float(row["start"]) - start
        for row in parse_timed_transcript(transcript_text)
        if start - 0.05 <= float(row["start"]) <= end + 0.05
    ]
    spans = scene_time_spans(end - start, local, lo, hi, stamps)
    if len(spans) < 2:
        return [scene]
    pieces = []
    for a, b in spans:
        piece = copy.deepcopy(scene)
        piece["start"] = round(start + a, 2)
        piece["end"] = round(start + b, 2)
        pieces.append(piece)
    pieces[0]["start"] = round(start, 2)
    pieces[-1]["end"] = round(end, 2)
    assign_overlapping_speech(pieces, transcript_text, end)
    for piece in pieces:
        piece["caption"] = _caption(str(piece.get("speak_action") or piece.get("caption") or ""))
    return pieces
