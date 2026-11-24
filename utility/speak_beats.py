"""t452u: 讲话动作（speak_action）里每个 <N> 段都是单独的一拍（beat），按写的顺序一拍一拍来，不合并。

  * 只有圆括号、没有说出来的话的一段 = 单独动作：这个人只做动作，不说话，嘴不动，单独占时间
    （t454u: 固定 1 秒，不管括号里几个字）。
  * 有说出来的话的一段 = 说话（括号里的动作是边说边做的）。
  * 同一个人连着两段（``<1>(动作)<1>说话``）也是两拍，不能合成一段。

还有加工（Strata 写回）用的清理：把模型返回的列表 / Python 列表写法（``['...']``）变回纯文字，
新加在说话前面的单独动作拆成自己的一段并重复标签。

这个模块只依赖 utility.speaking_marks，不依赖界面，方便测试。
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

from utility.speaking_marks import PAUSE_MARK_RE, parse_speaking_turns

ACTION_BEAT_MIN_SECONDS = 1.0  # 一段纯动作最短 1 秒
ACTION_BEAT_MAX_SECONDS = 2.0  # 最长 2 秒
ACTION_BEAT_SECONDS = ACTION_BEAT_MIN_SECONDS  # 旧名字：最短那一档

_PAREN_RE = re.compile(r"[（(]([^（()）]*)[）)]")
_SFX_RE = re.compile(r"\[[^\[\]]*\]")
_CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]")
_WORD_RE = re.compile(r"[A-Za-z0-9\u00c0-\u024f']+")

# 生视频提示词（原始和 Strata 精简后都要有）里的规则句。
SEPARATE_BEATS_RULE = (
    "Separate beats: every <N> section of the speaking text is its own beat, played one after another in the "
    "written order, and is never merged with the next section, even when the same person has two sections in a row. "
    "An action-only section (only parentheses, no words) is a silent beat: that person only does the action, "
    "mouth closed, no speech and no lip movement, for about the seconds given, and nobody talks over it. "
    "A spoken section is that person speaking with lips in sync, doing its own action (if any) while speaking."
)


@dataclass
class Beat:
    speaker: int
    monologue: bool
    speech: str
    actions: list = field(default_factory=list)

    @property
    def silent(self) -> bool:
        return not self.speech and bool(self.actions)

    @property
    def action_text(self) -> str:
        return "，".join(self.actions)

    @property
    def seconds(self) -> float:
        """单独动作这一拍要多给的秒数（说话的拍按字数另算，这里是 0）。"""
        return action_beat_seconds(self.action_text) if self.silent else 0.0


def _units(text: str) -> int:
    t = str(text or "")
    return len(_CJK_RE.findall(t)) + 2 * len(_WORD_RE.findall(t))


def _has_spoken(text: str) -> bool:
    t = PAUSE_MARK_RE.sub(" ", str(text or ""))
    return bool(_CJK_RE.search(t) or _WORD_RE.search(t))


def strip_actions_for_tts(text: str) -> str:
    """t454u: 给 TTS / 讲话长度用的文字：去掉圆括号里的动作（括号里的字从来不说、不算讲话长度）。
    静音标记（<0.5> 这种）留着；去掉后没有说出来的字就返回 ""（单独动作段不送 TTS）。"""
    t = _PAREN_RE.sub(" ", str(text or ""))
    t = _SFX_RE.sub(" ", t)
    t = re.sub(r"[ \t]{2,}", " ", t).strip(" ，,、\t")
    return t if _has_spoken(t) else ""


def reattach_actions(original: str, spoken: str) -> str:
    """t455u: 转录把一段的话换成听到的字时，原来括号里的动作原样留着（括号永远不删）。
    话前面的括号放回前面，其余的放在后面；只有动作的一段原样返回。"""
    orig = str(original or "").strip()
    new = str(spoken or "").strip()
    if not new:
        return orig
    if not _PAREN_RE.search(orig) or _PAREN_RE.search(new):
        return new
    masked = _SFX_RE.sub(lambda m: " " * len(m.group(0)), orig)
    masked = _PAREN_RE.sub(lambda m: " " * len(m.group(0)), masked)
    hits = [m.start() for m in (_CJK_RE.search(masked), _WORD_RE.search(masked)) if m]
    if not hits:
        return orig  # 只有动作，没有话
    first = min(hits)
    lead = "".join(m.group(0) for m in _PAREN_RE.finditer(orig) if m.start() < first)
    tail = "".join(m.group(0) for m in _PAREN_RE.finditer(orig) if m.start() >= first)
    return lead + new + tail


ACTION_CLIP_MIN_SECONDS = 1.5  # t463u: 拆出来的单独动作那一节最短 1.5 秒（t457u 是 1 秒）
ACTION_CLIP_MAX_SECONDS = 4.5  # 最长 4.5 秒（t457u 是 3 秒）
ACTION_CLIP_BASE_UNITS = 6  # t463u: ≤ 6 个字 = 最短；之后每多 10 个字多 1 秒，≥ 36 个字 = 最长
ACTION_CLIP_SECONDS_PER_UNIT = 0.1


def is_action_only_text(text: str) -> bool:
    """t457u: 这段讲话动作只有括号（单独动作），一个字也不说。"""
    beats = speak_beats(text)
    return bool(beats) and all(b.silent for b in beats)


def action_clip_units(text: str) -> int:
    """t463u: 这一节所有单独动作（连着的几段一起）括号里的字数；英文一个词算两个字，标点不算。"""
    acts = [b.action_text for b in speak_beats(text) if b.silent] or [str(text or "")]
    return _units("，".join(acts))


def action_clip_seconds(text: str) -> float:
    """t463u: 拆出来的单独动作那一节的目标长度（单调）：1.5 + 0.1 ×（字数 − 6）秒，夹在 1.5–4.5 秒
    （≤ 6 个字 1.5 秒，16 个字 2.5 秒，26 个字 3.5 秒，≥ 36 个字 4.5 秒）。
    生成时再对到 MiniMax 的帧格（17n+5，24 fps）里 1.5–4.5 秒之间最近的一档（见 minimax_action_clip_seconds）。"""
    n = action_clip_units(text)
    secs = ACTION_CLIP_MIN_SECONDS + ACTION_CLIP_SECONDS_PER_UNIT * max(0, n - ACTION_CLIP_BASE_UNITS)
    return round(max(ACTION_CLIP_MIN_SECONDS, min(ACTION_CLIP_MAX_SECONDS, secs)), 3)


def action_beat_seconds(action: str) -> float:
    """一段纯动作按动作有多复杂占 1 到 2 秒。6 个字及以内 1 秒，每多 5 个字加 0.5 秒，16 个字起 2 秒。
    括号里的字不算讲话长度。配合的音效、音乐、咳嗽、笑声不另加秒数。"""
    n = _units(action)
    secs = ACTION_BEAT_MIN_SECONDS + 0.1 * max(0, n - 6)
    return round(min(ACTION_BEAT_MAX_SECONDS, max(ACTION_BEAT_MIN_SECONDS, secs)), 1)


def sfx_cue_seconds(text: str) -> float:
    """一个方括号音效 / 音乐：按里面的字数从 1.5 秒到 3 秒。4 个字及以内是 1.5 秒，每多 4 个字加 0.375 秒。"""
    n = _units(text)
    if n <= 0:
        return 0.0
    secs = 1.5 + 0.375 * ((n - 1) // 4)
    return round(min(3.0, max(1.5, secs)), 3)


def scene_sfx_seconds(text: str) -> float:
    """这一场所有方括号音效加起来的秒数。不算讲话，也不把这一场当成纯动作。"""
    total = 0.0
    for match in _SFX_RE.finditer(str(text or "")):
        inner = match.group(0)[1:-1].strip()
        total += sfx_cue_seconds(inner)
    return round(total, 1)


def split_speech_actions(text: str) -> tuple:
    """(说出来的话, [括号里的动作])。"""
    raw = PAUSE_MARK_RE.sub(" ", str(text or ""))
    raw = _SFX_RE.sub(" ", raw)
    actions = [m.group(1).strip(" ，,、") for m in _PAREN_RE.finditer(raw)]
    speech = _PAREN_RE.sub(" ", raw)
    speech = re.sub(r"\s+", " ", speech).strip(" ，,、")
    if not _has_spoken(speech):
        speech = ""
    return speech, [a for a in actions if a]


def speak_beats(text: str) -> list:
    """speak_action → [Beat]，一个 <N> 段一拍，顺序不变，同一个人连着的段也不合并。"""
    out = []
    for turn in parse_speaking_turns(str(text or "")):
        speech, actions = split_speech_actions(turn.text)
        if not speech and not actions:
            continue
        out.append(Beat(int(turn.speaker), bool(turn.monologue), speech, actions))
    return out


_SIGH_WORDS = ("叹", "嘆", "唉", "sigh")


def nonverbal_hint(action: str) -> str:
    """t453u: 单独动作拍里只能有的非语言声音（写进 H3 的 overall_soundscape / 动作句，不是台词）。"""
    t = str(action or "").lower()
    return "a quiet sigh" if any(w in t for w in _SIGH_WORDS) else "soft breathing"


def silent_beat_seconds(text: str) -> float:
    """所有单独动作拍要多给的秒数之和。"""
    return round(sum(b.seconds for b in speak_beats(text)), 1)


def has_separate_beats(text: str) -> bool:
    """这一场有单独动作拍，或同一个人连着两段：提示词要写明「一段一拍、不合并」。"""
    beats = speak_beats(text)
    if any(b.silent for b in beats):
        return True
    return any(a.speaker == b.speaker and a.monologue == b.monologue for a, b in zip(beats, beats[1:]))


# ---------------------------------------------------------------------------
# 加工写回前的清理
# ---------------------------------------------------------------------------
_TEXT_KEYS = ("speak_action", "text", "line", "content", "speech", "speaking", "added")


def coerce_llm_text(value) -> str:
    """模型返回的字段 → 纯文字。列表 / 元组按行接起来；字典取 text 一类的字段；
    字符串如果整个是 Python / JSON 列表写法（``['...', '...']``）也拆开。绝不用 str(list)。"""
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return "\n".join(t for t in (coerce_llm_text(v) for v in value) if t.strip())
    if isinstance(value, dict):
        for key in _TEXT_KEYS:
            if key in value:
                return coerce_llm_text(value[key])
        return "\n".join(t for t in (coerce_llm_text(v) for v in value.values()) if t.strip())
    text = str(value)
    s = text.strip()
    if len(s) >= 2 and s[0] == "[" and s[-1] == "]" and s[1:].lstrip()[:1] in ("'", '"'):
        try:
            got = ast.literal_eval(s)
        except (ValueError, SyntaxError):
            got = None
        if isinstance(got, (list, tuple)):
            return coerce_llm_text(got)
    return text


_MARK = r"[<＜]\s*\d+(?:\.\d+)?\s*s?\s*[>＞]"
_OPEN_JUNK_RE = re.compile(r"(^|\n|" + _MARK + r")([ \t]*)\[\s*['\"]")
_CLOSE_JUNK_RE = re.compile(r"['\"]\s*\]([ \t]*)(?=$|\n|" + _MARK + r")")
_SEP_JUNK_RE = re.compile(r"['\"]\s*,\s*['\"](?=\s*" + _MARK + r")")
_QUOTE_EDGE_RE = re.compile(r"(^|\n|" + _MARK + r")([ \t]*)'(?=[（(\u3400-\u9fff])")


def strip_list_junk(text: str) -> str:
    """去掉列表写法留下的 ``['`` / ``']`` / ``', '``（在行首、行尾或 <N> 前后），别的不动。"""
    t = str(text or "")
    t = _SEP_JUNK_RE.sub("\n", t)
    t = _OPEN_JUNK_RE.sub(lambda m: m.group(1) + m.group(2), t)
    t = _CLOSE_JUNK_RE.sub(lambda m: m.group(1), t)
    t = _QUOTE_EDGE_RE.sub(lambda m: m.group(1) + m.group(2), t)
    return t


def separate_leading_actions(text: str, original: str = "") -> str:
    """边说边做留在同一段：圆括号后面还有说出来的字，就按这些字算这一段，不再把段首动作拆出去。

    ``original`` 留着是为了加工写回的调用不变。只有动作、或动作加方括号、后面没有说出来的字，本来就是一段。"""
    return str(text or "")
