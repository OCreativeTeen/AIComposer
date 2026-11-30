"""t452u: 讲话动作（speak_action）里每个 <N> 段都是单独的一拍（beat），按写的顺序一拍一拍来，不合并。

  * 只有圆括号（和方括号音效）、没有说出来的话的一段 = 单独动作：这个人只做动作，不说话，嘴不动，单独占时间，
    是一个真的停顿。t475u：简单动作 1 秒；复合动作（两句短语，或一句里有几个动作 / 动词，≥5 个字）1.5 秒；
    三句短语或更多（或 ≥16 个字）2 秒；有方括号音效至少 1 秒。数字在下面的常量里改。
  * 有说出来的话的一段 = 说话：这一段的长度只按说的字算，括号里的动作是边说边做的，不另加停顿（t476u）。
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

# t475u: 纯动作（没有说出来的字）这一拍空多少秒。要调就改这几个数。
ACTION_BEAT_SIMPLE_SECONDS = 1.0  # 简单动作：一句短语、≤4 个字（例「微笑拱手」）
ACTION_BEAT_COMPOUND_SECONDS = 1.5  # 复合动作：两句短语，或一句里 ≥5 个字（几个动词，例「抬頭望向皇榜」）
ACTION_BEAT_COMPLEX_SECONDS = 2.0  # 三句短语或更多，或 ≥16 个字
ACTION_COMPOUND_UNITS = 5  # 一句里多少个字起算复合动作（英文一个词算两个字）
ACTION_COMPLEX_UNITS = 16  # 多少个字起算 2 秒那一档
ACTION_SFX_MIN_SECONDS = 1.0  # 有方括号音效（或只有音效）的停顿至少这么长
ACTION_BEAT_MIN_SECONDS = ACTION_BEAT_SIMPLE_SECONDS  # 旧名字
ACTION_BEAT_MID_SECONDS = ACTION_BEAT_COMPOUND_SECONDS
ACTION_BEAT_MAX_SECONDS = ACTION_BEAT_COMPLEX_SECONDS
ACTION_BEAT_SECONDS = ACTION_BEAT_MIN_SECONDS  # 旧名字：最短那一档
_PHRASE_SPLIT_RE = re.compile(r"[，,、；;。！？!?]+")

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
    "A section that is an action plus a sound in square brackets plays alone, and the same person's next spoken "
    "section starts only after that action and that sound have finished. "
    "A spoken section is that person speaking with lips in sync, doing its own action (if any) while speaking. "
    "Timing: a section that has spoken words is timed only by its words; its action is done while speaking and "
    "adds no pause. Only a section with no spoken words (an action, with or without a sound in square brackets) is a "
    "real pause of its own, timed by how complex the action is: about 1 s for one simple action, 1.5 s for a compound "
    "action or several verbs, 2 s for three or more phrases; a written sound keeps the pause at least 1 s, "
    "and that sound is clearly heard during the pause."
)


@dataclass
class Beat:
    speaker: int
    monologue: bool
    speech: str
    actions: list = field(default_factory=list)
    sounds: list = field(default_factory=list)  # t475u: 这一段方括号里的音效（含方括号）

    @property
    def silent(self) -> bool:
        return not self.speech and bool(self.actions)

    @property
    def action_text(self) -> str:
        return "，".join(self.actions)

    @property
    def seconds(self) -> float:
        """单独动作这一拍要多给的秒数（说话的拍按字数另算，这里是 0）。"""
        return action_beat_seconds(self.action_text, has_sound=bool(self.sounds)) if self.silent else 0.0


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


def _phrase_count(action: str) -> int:
    """一句短语算一段。逗号、顿号、分号、句号分开。方括号里的音效不算。"""
    body = _SFX_RE.sub(" ", str(action or ""))
    body = _PAREN_RE.sub(lambda m: " " + (m.group(1) or "") + " ", body)
    n = 0
    for part in _PHRASE_SPLIT_RE.split(body):
        if _CJK_RE.search(part) or _WORD_RE.search(part):
            n += 1
    return n


def _action_units(action: str) -> int:
    body = _SFX_RE.sub(" ", str(action or ""))
    body = _PAREN_RE.sub(lambda m: " " + (m.group(1) or "") + " ", body)
    return _units(body)


def action_beat_seconds(action: str, has_sound=None) -> float:
    """t475u: 一段纯动作（没有说出来的字）空几秒，按动作的复杂程度：
    简单（一句短语、≤4 个字）1 秒；复合（两句短语，或一句 ≥5 个字 = 几个动词）1.5 秒；
    三句短语或更多（或 ≥16 个字）2 秒。有方括号音效时至少 ACTION_SFX_MIN_SECONDS（1 秒）。
    has_sound=None 时看 action 文字里有没有方括号。方括号里的字不算进动作。"""
    if has_sound is None:
        has_sound = bool(_SFX_RE.search(str(action or "")))
    n = _phrase_count(action)
    if n <= 0:
        return float(ACTION_SFX_MIN_SECONDS) if has_sound else 0.0
    u = _action_units(action)
    if n >= 3 or u >= ACTION_COMPLEX_UNITS:
        secs = ACTION_BEAT_COMPLEX_SECONDS
    elif n == 2 or u >= ACTION_COMPOUND_UNITS:
        secs = ACTION_BEAT_COMPOUND_SECONDS
    else:
        secs = ACTION_BEAT_SIMPLE_SECONDS
    if has_sound:
        secs = max(secs, ACTION_SFX_MIN_SECONDS)
    return float(secs)


def pause_seconds_for_tts(text: str) -> float:
    """t475u: 一段讲话动作送 TTS 时要空几秒：有说出来的字 = 0（按说话算，动作边说边做，t476u）；
    只有动作（可带方括号音效）= action_beat_seconds；只有方括号音效 = ACTION_SFX_MIN_SECONDS。"""
    raw = str(text or "")
    speech, actions = split_speech_actions(raw)
    if speech:
        return 0.0
    has_sound = bool(_SFX_RE.search(raw))
    if actions:
        return action_beat_seconds("，".join(actions), has_sound=has_sound)
    return float(ACTION_SFX_MIN_SECONDS) if has_sound else 0.0


def tts_pause_mark(seconds) -> str:
    """Voicebox 的静音标记（必须带小数点）：1.5 → "<1.50>"。0 → ""。"""
    try:
        s = float(seconds or 0)
    except (TypeError, ValueError):
        return ""
    return f"<{s:.2f}>" if s > 0 else ""


def tts_texts_with_pauses(texts) -> list:
    """t475u: 一段一段的讲话动作 → [(段序号, 送 TTS 的字)]。只有动作 / 音效的段不念，但不再丢掉：
    换成静音标记放在下一段说话的前面（后面没有说话就接在最后一段说话后面）。没有一段说话返回 []。"""
    out, pending = [], 0.0
    for i, text in enumerate(texts or []):
        spoken = strip_actions_for_tts(text)
        if not spoken.strip():
            pending += pause_seconds_for_tts(text)
            continue
        if pending > 0:
            spoken = tts_pause_mark(pending) + spoken
            pending = 0.0
        out.append((i, spoken))
    if pending > 0 and out:
        i, last = out[-1]
        out[-1] = (i, last + tts_pause_mark(pending))
    return out


def tts_turn_texts(text: str) -> list:
    """t475u: speak_action → [(说话人, 送 TTS 的字)]（动作段 = 静音标记，见 tts_texts_with_pauses）。"""
    turns = [t for t in parse_speaking_turns(str(text or "")) if t.text]
    return [(turns[i].speaker, s) for i, s in tts_texts_with_pauses([t.text for t in turns])]


_BRACKET_ACTION_RE = re.compile(r"[（(]([^（()）]*)[）)]\s*(?:\[[^\[\]]*\]\s*)+")


def bracket_paired_action_seconds(text: str) -> float:
    """同一段里有说出来的字，又有圆括号动作紧挨着方括号，而且这串后面没有再说出来的字：
    按这个动作的短语：一句 0.75 秒，两句 1.5 秒，三句或更多 2 秒。方括号里的音效、感叹、音乐不另加。
    动作后面紧跟着说出来的字，仍是边说边做，不加。整段没有说出来的字时返回 0，单独动作那一拍另算。"""
    raw = str(text or "")
    speech, _actions = split_speech_actions(raw)
    if not speech:
        return 0.0
    total = 0.0
    for match in _BRACKET_ACTION_RE.finditer(raw):
        after = _SFX_RE.sub(" ", raw[match.end():])
        nxt = _PAREN_RE.search(after)
        head = after[:nxt.start()] if nxt else after
        if _has_spoken(head):
            continue
        act = (match.group(1) or "").strip(" ，,、")
        if act:
            total += action_beat_seconds(act)
    return round(total, 2)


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
        out.append(Beat(int(turn.speaker), bool(turn.monologue), speech, actions, _SFX_RE.findall(turn.text)))
    return out


_SIGH_WORDS = ("叹", "嘆", "唉", "sigh")


def nonverbal_hint(action: str) -> str:
    """t453u: 单独动作拍里只能有的非语言声音（写进 H3 的 overall_soundscape / 动作句，不是台词）。"""
    t = str(action or "").lower()
    return "a quiet sigh" if any(w in t for w in _SIGH_WORDS) else "soft breathing"


def silent_beat_seconds(text: str) -> float:
    """所有单独动作拍要多给的秒数之和。"""
    return round(sum(b.seconds for b in speak_beats(text)), 2)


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


def _edge_phrases(text: str) -> list:
    body = _SFX_RE.sub(" ", str(text or ""))
    body = _PAREN_RE.sub(lambda m: " " + (m.group(1) or "") + " ", body)
    out = []
    for part in _PHRASE_SPLIT_RE.split(body):
        part = part.strip()
        if _CJK_RE.search(part) or _WORD_RE.search(part):
            out.append(part)
    return out


def _edge_spoken_bounds(body: str):
    """说出来的字在这一段里的起止。没有说出来的字就返回 None。停顿标记不算说话。"""
    masked = PAUSE_MARK_RE.sub(lambda m: " " * len(m.group(0)), str(body or ""))
    masked = _SFX_RE.sub(lambda m: " " * len(m.group(0)), masked)
    masked = _PAREN_RE.sub(lambda m: " " * len(m.group(0)), masked)
    starts, ends = [], []
    for match in list(_CJK_RE.finditer(masked)) + list(_WORD_RE.finditer(masked)):
        starts.append(match.start())
        ends.append(match.end())
    if not starts:
        return None
    return min(starts), max(ends)


def _edge_sound(action: str, brackets: list) -> str:
    if brackets:
        return brackets[0]
    text = str(action or "")
    if any(word in text for word in ("叹", "嘆", "唉")):
        return "[轻叹]"
    if "笑" in text:
        return "[一声笑]"
    if "咳" in text:
        return "[轻咳]"
    return "[衣料声]"


def _with_edge_sound(body: str) -> str:
    """纯动作这一段已经有方括号就不动。没有就补在最后一个圆括号后面。"""
    raw = str(body or "")
    if _SFX_RE.search(raw):
        return raw
    phrases = _edge_phrases(raw)
    sound = _edge_sound("".join(phrases), [])
    end = max(raw.rfind(")"), raw.rfind("）"))
    if end < 0:
        return f"({phrases[0] if phrases else '微微一顿'}){sound}"
    return raw[:end + 1] + sound + raw[end + 1:]


def ensure_scene_edge_actions(text: str) -> str:
    """第一段改成一句短语的纯动作加方括号。最后一段改成纯动作加方括号，结尾的动作不缩短。

    第一段原来是动作加说话：只把第一句短语拆到前面，其余短语仍跟着后面的话。
    最后一段原来是说话：句尾已有的动作拆成自己的一段；没有就补一句很短的。"""
    from utility.speaking_marks import SpeechTurn, format_speaking_turns

    turns = parse_speaking_turns(text)
    if not turns:
        return str(text or "")
    items = [(t.speaker, bool(t.monologue), bool(t.cut_before), t.text) for t in turns]
    items = _edge_open(items)
    items = _edge_close(items)
    rebuilt = [SpeechTurn(speaker, body, mono, cut) for speaker, mono, cut, body in items if str(body or "").strip()]
    return format_speaking_turns(rebuilt) or str(text or "")


def _edge_open(items: list) -> list:
    speaker, mono, cut, body = items[0]
    bounds = _edge_spoken_bounds(body)
    if bounds is None:
        phrases = _edge_phrases(body)
        if phrases:
            sound = _edge_sound(phrases[0], _SFX_RE.findall(body))
            items[0] = (speaker, False, cut, f"({phrases[0]}){sound}")
        return items
    start, _end = bounds
    lead, rest = body[:start], body[start:]
    phrases = _edge_phrases(lead)
    phrase = phrases[0] if phrases else "微微一顿"
    extra = f"({'，'.join(phrases[1:])})" if len(phrases) > 1 else ""
    sound = _edge_sound(phrase, _SFX_RE.findall(lead))
    opened = [(speaker, False, cut, f"({phrase}){sound}")]
    kept = (extra + rest).strip()
    if kept:
        opened.append((speaker, mono, False, kept))
    return opened + items[1:]


def _edge_close(items: list) -> list:
    speaker, mono, cut, body = items[-1]
    bounds = _edge_spoken_bounds(body)
    if bounds is None:
        if _edge_phrases(body):
            items[-1] = (speaker, mono, cut, _with_edge_sound(body))
        return items
    _start, end = bounds
    tail = body[end:]
    phrases = _edge_phrases(tail)
    brackets = _SFX_RE.findall(tail)
    if phrases or brackets:
        action = "，".join(phrases) if phrases else "微微一顿"
        sound = _edge_sound(action, brackets)
        items[-1] = (speaker, mono, cut, body[:end].rstrip())
        items.append((speaker, False, False, f"({action}){sound}"))
        return items
    items.append((speaker, False, False, "(微微一顿)[衣料声]"))
    return items
