"""SceneStructureMixin: methods moved verbatim from GUI_wf.py:WorkflowGUI."""
from utility import audio_transcriber
import tkinter as tk
import tkinter.ttk as ttk
import tkinter.messagebox as messagebox
import os
import re
import threading
import config_prompt
from project_manager import refresh_scene_media
import project_manager
from utility.file_util import get_file_path, show_auto_close_popup
from utility.speaking_marks import parse_speaking_turns
from utility.speak_beats import (  # t452u
    coerce_llm_text, ensure_scene_edge_actions, separate_leading_actions, strip_list_junk,
)
import utility.llm_api as llm_api
import copy

# 「另加一场，本场前面铺垫 / 本场后面延展」：同一场的人、同一个地方。没有说话，只有动作和音效。
def merge_neighbor_actors(earlier_text: str, later_text: str) -> str:
    """两场人物合成一份。人多的那场打底，另一场里还没有的人按空位补上。一场最多 4 个（含讲员）。"""
    earlier = project_manager.active_actor_entries(earlier_text or "")
    later = project_manager.active_actor_entries(later_text or "")
    base, extra = (earlier, later) if len(earlier) >= len(later) else (later, earlier)

    def key(row: dict) -> tuple:
        base_body, _motion = project_manager.split_actor_motion(row.get("body") or "")
        return (row.get("role"), base_body.strip())

    seen = {key(row) for row in base}
    rows = list(base)
    for row in extra:
        ident = key(row)
        if ident in seen or len(rows) >= project_manager.ACTOR_MAX_PRESENT:
            continue
        if row.get("role") == "host" and any(item.get("role") == "host" for item in rows):
            continue
        seen.add(ident)
        rows.append(row)
    return project_manager.format_actor_entries(rows)


def between_scene_system(narrator: bool) -> str:
    """另加一场、插在两场中间：独立的新场。看前后两张图，重写画面和讲话。"""
    head = (
        "在两场中间另加一场独立的新场景。这一场自己要比较完整，同时把前面那场和后面那场接上。"
        "文字用两场原来的语言。\n"
        "给你的图按顺序：第一张是前面那场的结束画面，第二张是后面那场的开始画面。"
        "先看两张图之间时间、地点和事情变成了什么样，再设计夹在中间、前后都说得通的新场面。\n"
        "visual 按这个新场面重写，承前启后。不要照抄任一场原来的画面描述，也不要写成两张静图的说明书。\n"
        "speak_action 也承前启后：从前面那场刚发生的事接着往下说，写出这一场自己的内容，再把话头交到后面那场。"
        "不要把两场已经说过的原话再讲一遍，也不要把后面那场的对白提前说完。\n"
        + _SPEAK_FORMAT_RULE + "\n" + _SECTION_RULE + "\n"
    )
    if narrator:
        return head + (
            "这一场由讲员说：speak_action 只写人物的单独动作（每段一个 <N>，只有圆括号，不说话），"
            "<N> 的 N 是下面人物名单里的第 N 位，从 1 数，不要写讲员。"
            "line 是讲员的旁白，承前启后，可以有几句。不要返回 actor。\n"
            "只输出一个 JSON 对象，字段是 caption、visual、speak_action、line。不要解释。"
        )
    return head + (
        "<N> 的 N 是下面人物名单里的第 N 位，从 1 数。名单里以 H 开头的讲员如果在第一位，就是 <1>。\n"
        "人只用这份名单，顺序不要改，不要新造名单里没有的人。不要返回 actor。\n"
        "只输出一个 JSON 对象，字段是 caption、visual、speak_action。不要解释。"
    )


def bridge_scene_system(toward_prev: bool = True) -> str:
    """另加一场：本场自己的铺垫或延展。没有说话，只有动作和音效。"""
    if toward_prev:
        focus = (
            "在当前这场前面另加一场，是这一场自己的铺垫，不是去接上一场。\n"
            "地点、时间和人物都跟当前这场一样。只是在这一场正式开始之前，同样的人在同一个地方做几个动作，"
            "用声音把这一场引出来。\n"
            "visual 写这个铺垫：同一场面再往前一点，让人感觉这一场就要开始。不要写成另一件事，也不要换地方、换人。\n"
        )
    else:
        focus = (
            "在当前这场后面另加一场，是这一场自己的延展，不是去接下一场。\n"
            "地点、时间和人物都跟当前这场一样。这一场的事情刚停住，同样的人还在同一个地方，"
            "用动作和声音把气氛再延续一下。\n"
            "visual 写这个延展：同一场面再往后一点。不要写成下一场的事，也不要换地方、换人。\n"
        )
    return (
        "这一场没有任何说话。不写对白，不写旁白，不写讲员的话。文字用当前这场原来的语言。\n"
        + focus
        + "speak_action 只写动作和声音。每个人做几个动作，每个动作后面紧跟一对方括号音效。\n"
        "音效可以是环境声、人物发出的声音（衣料、脚步、呼吸、器物），或一小段背景音乐。这些都不念出来。\n"
        "例如 <1>(整理衣冠)[衣料声]<2>(侧耳)[远处更鼓]<1>(望向门外)[一小段丝竹]。\n"
        "不要写括号外面的句子。不要把当前这场已经说过的话再写一遍。\n"
        "从 <N> 到下一个 <N> 是一段。一段里只有圆括号动作和方括号声音，没有说出来的字。"
        "同一个人连着的两段也各写各的 <N>，不要合并。\n"
        "一句短语大约 0.75 秒，两句 1.5 秒，三句或更多 2 秒。方括号里的声音不另占时间。\n"
        "圆括号用（）或()。方括号只用半角 []。不要用【】〔〕、引号。\n"
        "有人就用 <N>，N 是当前这场人物名单里的第 N 位，从 1 数。人只用这份名单，顺序不要改，不要新造人。"
        "没有人就只写圆括号动作和方括号里的环境声或音乐。不要返回 actor。\n"
        "只输出一个 JSON 对象，字段是 caption、visual、speak_action。不要解释。"
    )


# 括号里是动作，括号外是说出来的话。过渡场里人物只留动作时，用这个把话说掉。
_ACTION_PAREN_RE = re.compile(r"[（(][^（()）]*[）)]")
_SPEAK_MARK_RE = re.compile(r"[<＜]\s*\d+(?:\.\d+)?\s*s?\s*[>＞]")
_SQUARE_RE = re.compile(r"[【〔［]([^】〕］]*)[】〕］]")
_ASCII_SQUARE_RE = re.compile(r"\[([^\[\]]*)\]")
# 加过渡写回前只留：说出来的话、圆括号里的动作、半角方括号里的音效、<N> / <Ns> / <0.5>。
_SPEAK_FORMAT_RULE = (
    "每一行只许有三类：说出来的话，一对圆括号里的动作或表情，和一对方括号里的声音。"
    "圆括号用（）或()。方括号只用半角 []。不要用【】〔〕、引号“”「」''、星号。\n"
    "从 <N> 到下一个 <N> 是一段。这一段的长度只看下面三条里对得上的那一条：\n"
    "只有说出来的话，没有圆括号，也没有方括号：按说话的字数。\n"
    "有圆括号里的动作，又有方括号，没有说出来的句子：按动作里有几句短语。一句短语 0.75 秒，两句 1.5 秒，三句或更多 2 秒。方括号里的音效、感叹、咳嗽、笑声、叹气或音乐只是配合，不另占时间。\n"
    "有圆括号，这一段里还有说出来的字：按这些字。动作是配合说话，不另加时间。\n"
    "不要写只有圆括号、后面什么都没有的一段。动作后面要么是说出来的话，要么是方括号。"
    "方括号里写音效、感叹或音乐，例如 [衣料声] [嗯] [轻叹] [一声笑] [一小段丝竹]。这些不念出来。真正说出来的句子写在括号外面。\n"
    "第一段必须是纯粹的动作，而且只能有一句短语，后面紧挨方括号，这一段没有说出来的字，大约 0.75 秒。第一段绝不能接着说话。\n"
    "最后一段也必须是纯粹的动作加方括号，这一段没有说出来的字。结尾的动作可以比开头长。中间要停一下，也用纯动作加方括号。\n"
    "例如 <1>(微微一顿)[衣料声]<1>(皱着眉)先生来了。<1>(望着窗外远山轻叹)[衣料声]。\n"
    "最前面、最后面，或者原来两句讲话的中间，都要有这种纯动作，让衔接从容一点。"
    "不要改、不要删原来已经说出来的字。"
)
# t452u: 每个 <N> 段是单独的一拍。新加的单独动作自己成一段，后面同一个人再说话时把 <N> 再写一遍；不要合并。
_SECTION_RULE = (
    "从 <N> 到下一个 <N> 是一段，同一个人连着的两段也各写各的 <N>，不要合并成一段。"
    "不要写只有圆括号的一段。动作后面是方括号、没有说出来的句子，自己成一段。一句短语 0.75 秒，两句 1.5 秒，三句或更多 2 秒。"
    "第一段只能是一句短语加方括号，例如 <1>(微微一顿)[衣料声]，不能写成动作加说话。结尾是纯动作加方括号，可以稍长，例如 <1>(望着窗外远山轻叹)[衣料声]。"
    "动作后面是说出来的话，就留在同一段，按话的字数，例如 <1>(点头)方才……。"
    "不写 <N> 的讲员：动作和方括号写一行，说的话另起一行。"
    "speak_action、added、front、back 都只写成一个字符串，不要写成列表或数组。"
)


def action_only_text(text: str) -> str:
    """只留下括号里的动作。说出来的话丢掉。"""
    return "".join(m.group(0) for m in _ACTION_PAREN_RE.finditer(text or ""))


_ACTION_SOUND_TOKEN_RE = re.compile(
    r"[<＜]\s*\d+(?:\.\d+)?\s*s?\s*[>＞]|[（(][^（()）]*[）)]|\[[^\[\]]*\]"
)


def keep_action_and_sound(text: str) -> str:
    """铺垫 / 延展：只留下 <N>、圆括号动作、方括号音效。说出来的字丢掉。"""
    raw = clean_speak_action(text)
    return "".join(m.group(0) for m in _ACTION_SOUND_TOKEN_RE.finditer(raw)).strip()


def clean_speak_action(text: str) -> str:
    """加过渡写回：【】改成圆括号；半角 [] 是音效或音乐，原样留下。引号和星号去掉。<N>、<Ns>、<0.5> 留着。
    t452u: 模型返回列表 / 字典时先变成纯文字（以前 str(列表) 把 ``['`` 写进了讲话），列表写法的残渣也去掉。"""
    raw = strip_list_junk(coerce_llm_text(text))
    holes = []
    squares = []

    def hold(match):
        holes.append(match.group(0))
        return f"\x00{len(holes) - 1}\x00"

    def hold_square(match):
        inner = (match.group(1) or "").strip()
        if not inner:
            return ""
        squares.append(f"[{inner}]")
        return f"\x01{len(squares) - 1}\x01"

    raw = _SPEAK_MARK_RE.sub(hold, raw)
    raw = _ASCII_SQUARE_RE.sub(hold_square, raw)

    def to_paren(match):
        inner = (match.group(1) or "").strip()
        if not inner:
            return ""
        if _ACTION_PAREN_RE.search(inner):
            return inner
        return f"({inner})"

    raw = _SQUARE_RE.sub(to_paren, raw)
    raw = raw.translate(str.maketrans("", "", "\"“”‘’「」『』*＊"))
    raw = re.sub(r"\x01(\d+)\x01", lambda m: squares[int(m.group(1))], raw)
    raw = re.sub(r"\x00(\d+)\x00", lambda m: holes[int(m.group(1))], raw)
    raw = re.sub(r"[（(]\s*[）)]", "", raw)
    lines = [re.sub(r"^\s*[-–—•]+\s*", "", line).strip() for line in raw.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def spoken_flat(text: str) -> str:
    """说出来的字，去掉括号、说话人标记和空白。用来核对原来的话还在不在。"""
    speech, _actions = config_prompt.split_spoken_and_actions(text or "")
    speech = _SPEAK_MARK_RE.sub("", speech)
    return re.sub(r"\s+", "", speech)


def scene_has_spoken_words(scene) -> bool:
    """铺垫和延展的前提：这一场有说出来的话。只有动作和音效，或者没有讲话，都算没有。"""
    if not isinstance(scene, dict):
        return False
    flat = spoken_flat(scene.get("speak_action") or "")
    return bool(re.search(r"[0-9A-Za-z\u4e00-\u9fff]", flat))


# t466u: 场扩展「细化本场」（不看图 / 只看首帧 / 看首尾帧）共用的讲话规则。
# 以前的规则写着「不要改、不要删原来已经说出来的字」，模型就把原话照抄，只加单独动作。
_KEEP_WORDS = "不要改、不要删原来已经说出来的字。"
_REFINE_FORMAT_RULE = _SPEAK_FORMAT_RULE.replace(
    _KEEP_WORDS, "原来的话要改写得更细腻，意思和事情的先后不变，不要原样照抄。"
)
REFINE_SPEECH_RULE = (
    "第一段必须先写好：只能是一句短语的纯动作，后面紧挨方括号，这一段没有说出来的字，大约 0.75 秒。"
    "第一段绝不能是动作加说话，也不能一上来就说话。最后一段也是纯动作加方括号，没有说出来的字，结尾的动作可以比开头长。\n"
    "例如 <1>(微微一顿)[衣料声]<1>(皱着眉)这事不能再拖了。<1>(望着窗外远山轻叹)[衣料声]。\n"
    "讲话要重写得更细腻，不要照抄原来的句子：每个人的每一句话都换成更贴切、更有分寸的说法，"
    "语气和用词贴合这个人的身份、年龄段和这一刻的心情；原来的意思和事情的先后留着。\n"
    "从第二段起，每一句说出来的话，都在同一段里配一对圆括号，写这个人说这句话时的表情、神情或姿态。"
    "例如 <1>(皱着眉)这事不能再拖了。这一段有说出来的字，动作配合这句话，长度按这些字。第一段和最后一段不配说出来的字。\n"
    "不要写只有圆括号的一段。动作后面是方括号、没有说出来的句子时，这一段按短语：一句 0.75 秒，两句 1.5 秒，三句或更多 2 秒。第一段只用一句短语，例如 <1>(微微一顿)[衣料声]。结尾可以稍长。中间要停，也用纯动作加方括号。"
    "动作后面是说出来的话时，例如 <1>(皱着眉)这事不能再拖了，这一段按这些字。两样都要。\n"
    "人物名单里在场、却还没有话的人（只出镜的第四位除外），给他加几句自己的话，和别人一来一往："
    "回应、追问、插话或反应都可以，让人物之间有互动。\n"
    "说话时自然带出这些人是谁、彼此是什么关系；关系只从下面已经写出的内容里取，不要另编一套关系。\n"
    "说的时候留一点间隙，不要赶着把字塞满。整场的长短大体照原来，补上新的话以后可以稍长一点，不要拉长一倍。\n"
    "一段、或者连续几段只有动作、没有说出来的话，可以有，比如两个人打手势、拱手、客气，但不要多。"
    "不要写只有圆括号的一段。动作后面是方括号、没有说出来的句子时，和说话留在同一场，按短语 0.75、1.5 或 2 秒，不念出来。"
    "第一段只放一句短语的纯动作加方括号。最后一段放纯动作加方括号，可以稍长。\n"
    "方括号里是音效、语气词或音乐，不另占时间。例如 <1>(慢慢站起身，走到窗前)[衣料声]。不要用方括号写动作。\n"
    "用原来的语言来写。\n"
)
# 看图细化：图上的字先读出来。情节正文重写讲话；只有标题则影响很小。画面跟着动，但比讲话轻。
IMAGE_TEXT_RULE = (
    "先读这张图里面的字。这些字是画在图里的，不是旁边的说明，也不是现在这场已经写好的话。\n"
    "读的时候分清两种：\n"
    "正文：写了情节、人物、对话或事情经过。这种字对 speak_action 影响很大。"
    "按图里写的谁、做了什么、说了什么来重写说出来的话，可以整段重做，不要只在原来的句子上添几个词。"
    "图里的正文和原来的话冲突时，以图里的字为准。\n"
    "只有标题、回目、题名，没有情节：影响不大。不要拿标题改成另一场戏，现有的话只略作贴合。\n"
    "图上没有字，就只按看到的人和动作来改。\n"
    "visual 也看这些字，但比讲话轻：正文里点到的地方、人和物件可以写进画面，不要把图上的句子抄进 visual。标题几乎不改画面。\n"
    "说出来的仍是人物的话。不要把「图上写着」这类话念出来。\n"
)


def refine_cast_rules(actor_text: str, speak_action: str) -> str:
    """t466u: 按这一场现在的人物名单，写清 <N> 是谁、有没有讲员、谁只出镜、谁还没有话。

    借自原来的「场景变换」（按现在的人物重写本场讲话）：<N> 按在场的人编号（不出现的不算），
    开口最多三个人，第四位只出镜；有讲员 / 没讲员分开说。"""
    active = project_manager.active_actor_entries(actor_text or "")
    if not active:
        return "这一场的人物名单是空的。不要新造人，只把现有的话写细。\n"
    from utility import actor_format as _actor_format

    def who(row: dict) -> str:
        body = (row.get("body") or "").strip()
        return _actor_format.ref_who({"role": row.get("role"), "name": body}, pos=active.index(row) + 1, zh=True)

    speakers = active[:3]
    silent = active[3:4]
    lines = [
        "<N> 是下面这张名单里的第 N 位，从 1 数。名叫「不出现」的人不算，不占号。开口的最多三个人。",
    ]
    for index, row in enumerate(speakers, 1):
        if row.get("role") == "host":
            tone = "讲员，用旁白口吻、第三人称讲述这场看到的事，不和人物对话"
        else:
            tone = "用这个人自己的口气说话"
        lines.append(f"<{index}> 是 {who(row)}：{tone}。")
    hosts = [row for row in speakers if row.get("role") == "host"]
    kind = (config_prompt.scene_speech_transform(actor_text or "") or ("", ""))[0]
    if not hosts:
        lines.append("这场没有讲员：只由人物自己说话，不要加讲员或旁白。")
    if kind == "narrator_then_person":
        lines.append("讲员先用旁白口吻把这场讲清楚，人物再回应。")
    elif kind == "person_then_narrator":
        lines.append("人物先说，讲员用旁白口吻解说这场，不要把人物刚说的话再念一遍。")
    elif kind == "narrator_only":
        lines.append("只有讲员开口，用旁白口吻讲述这场；人物只做动作，不说话。")
    elif kind == "dialogue":
        lines.append("这几个人在对话，后一个人回应前一个人，有来有往。")
    if silent:
        lines.append(f"第4位是 {who(silent[0])}：只出现在画面里，不要给他台词，不要写 <4>。")
    said = set()
    for turn in parse_speaking_turns(speak_action or ""):
        try:
            number = int(turn.speaker)
        except (TypeError, ValueError):
            continue
        if spoken_flat(turn.text):
            said.add(number)
    if kind != "narrator_only":
        missing = [
            f"<{i}> {who(row)}"
            for i, row in enumerate(speakers, 1)
            if row.get("role") != "host" and i not in said
        ]
        if missing and len(speakers) > 1:
            lines.append("、".join(missing) + " 在场，但现在没有话：给他们各加几句自己的话，和别人有来有往。")
    lines.append("现有讲话里号码不在这张名单里、或者指向只出镜的第四位的话，改给名单里合适的人说。")
    return "\n".join(lines) + "\n"


def build_narrator_transition(actor_text: str, speak_action: str, line: str, where: str, narrator: str):
    """讲员放到第一位。其他人只留括号里的动作，解说由讲员来说。

    场上没有讲员、也没有给出可用的讲员时，返回 None。
    否则返回 (actor, speak_action)。
    """
    rows = [row for row in project_manager.actor_entries(actor_text or "")
            if not project_manager.actor_is_absent(row.get("body") or "")]
    host_i = next((i for i, row in enumerate(rows) if row.get("role") == "host"), None)
    narrator = (narrator or "").strip()
    if narrator.startswith("H "):
        narrator = narrator[2:].strip()
    if host_i is None:
        if project_manager.actor_is_absent(narrator):
            return None
        mapping = {i: i + 1 for i in range(1, len(rows) + 1)}
        rows.insert(0, {"role": "host", "label": "讲员", "body": narrator})
        old_host = None
    elif host_i != 0:
        old_host = host_i + 1
        mapping = {old_host: 1}
        for old in range(1, old_host):
            mapping[old] = old + 1
        for old in range(old_host + 1, len(rows) + 1):
            mapping[old] = old
        rows.insert(0, rows.pop(host_i))
    else:
        mapping = {}
        old_host = 1
    actions = []
    for turn in parse_speaking_turns(speak_action or ""):
        old = int(turn.speaker)
        if old_host is not None and old == old_host:
            continue
        kept = action_only_text(turn.text)
        if not kept:
            continue
        actions.append((mapping.get(old, old) if mapping else old, kept))
    narrator_line = re.sub(r"[<＜]\s*\d+\s*s?\s*[>＞]", "", line or "").strip(" \"'“”")
    parts = []
    if where != "after":
        if narrator_line:
            parts.append(f"<1> {narrator_line}")
        parts.extend(f"<{n}> {text}" for n, text in actions)
    else:
        parts.extend(f"<{n}> {text}" for n, text in actions)
        if narrator_line:
            parts.append(f"<1> {narrator_line}")
    return project_manager.format_actor_entries(rows), "\n".join(parts).strip()


_SPEAKER_MARK_RE = re.compile(r"[<＜]\s*(\d+)\s*(s)?\s*[>＞]")


def _remap_marks_keep_text(text: str, mapping: dict) -> str:
    """只改 <N> / <Ns> 的号码。原来的换行和句子留下。停顿 <0.5> 不动。"""
    if not text or not mapping:
        return text or ""

    def repl(match):
        number = int(match.group(1))
        new = mapping.get(number, number)
        return f"<{new}{'s' if match.group(2) else ''}>"

    return _SPEAKER_MARK_RE.sub(repl, text)


def keep_narrator_first(actor_text: str, speak_action: str, narrator: str):
    """讲员放到第一位。原来的话整句留下，只改 <N>。没有讲员时返回 None。"""
    rows = [row for row in project_manager.actor_entries(actor_text or "")
            if not project_manager.actor_is_absent(row.get("body") or "")]
    host_i = next((i for i, row in enumerate(rows) if row.get("role") == "host"), None)
    narrator = (narrator or "").strip()
    if narrator.startswith("H "):
        narrator = narrator[2:].strip()
    if host_i is None:
        if project_manager.actor_is_absent(narrator):
            return None
        mapping = {i: i + 1 for i in range(1, len(rows) + 1)}
        rows.insert(0, {"role": "host", "label": "讲员", "body": narrator})
    elif host_i != 0:
        old_host = host_i + 1
        mapping = {old_host: 1}
        for old in range(1, old_host):
            mapping[old] = old + 1
        for old in range(old_host + 1, len(rows) + 1):
            mapping[old] = old
        rows.insert(0, rows.pop(host_i))
    else:
        mapping = {}
    speech = _remap_marks_keep_text(speak_action or "", mapping)
    return project_manager.format_actor_entries(rows), speech.strip()


class SceneStructureMixin:
    def _adjacent_story_scenes(self, scene):
        story = self.workflow.scenes_in_story(scene) or []
        if scene in story:
            index = story.index(scene)
            prev_scene = story[index - 1] if index > 0 else None
            next_scene = story[index + 1] if index + 1 < len(story) else None
            return prev_scene, next_scene
        prev_scene = self.workflow.get_previous_scene(self.current_scene_index)
        next_scene = self.workflow.get_next_scene(self.current_scene_index)
        return prev_scene, next_scene

    def _scene_clip_files(self, scene) -> tuple[str, str]:
        video = get_file_path(scene, "clip") if scene else ""
        if not video or not os.path.isfile(video):
            video = ""
        audio = get_file_path(scene, "clip_audio") if scene else ""
        if (not audio or not os.path.isfile(audio)) and video:
            audio = self.workflow.ffmpeg_audio_processor.extract_audio_from_video(video) or ""
        if not video:
            return "", (audio if audio and os.path.isfile(audio) else "")
        if not audio or not os.path.isfile(audio):
            return video, ""
        return video, audio

    def _fit_clip_video(self, path: str) -> str:
        fp = self.workflow.ffmpeg_processor
        try:
            width, height = fp.get_resolution(path)
        except Exception:
            return path
        if width and height and (width != fp.width or height != fp.height):
            fitted = fp.resize_video(path, width=fp.width, height=fp.height)
            if fitted and os.path.isfile(fitted):
                return fitted
        return path

    def _join_clip_files(self, video_a: str, audio_a: str, video_b: str, audio_b: str):
        fp = self.workflow.ffmpeg_processor
        ap = self.workflow.ffmpeg_audio_processor
        video_a = self._fit_clip_video(video_a)
        video_b = self._fit_clip_video(video_b)
        merged_audio = ap.concat_audios([audio_a, audio_b])
        merged_video = fp.concat_videos([video_a, video_b], False)
        if not merged_audio or not merged_video:
            return "", ""
        muxed = fp.add_audio_to_video(merged_video, merged_audio)
        if not muxed or not os.path.isfile(muxed):
            return "", ""
        return muxed, merged_audio

    def _join_neighbor_media(
        self, still_image: str, video_n: str, audio_n: str, video_m: str, audio_m: str, *, front: bool
    ):
        """把挪过来的这一段接到旁边那场。front=True 时挪来的段放在旁边那场前面，否则放后面。

        有 ``still_image`` 时：只把两段声音接长，用旁边那场自己的 clip 图加上接长后的声音重新生成视频，
        不拼接画面（画面拼起来没有意义，原来的画面反正要作废）。没有图时才退回拼接画面。
        返回 ``(视频, 声音)``，失败返回 ``("", "")``。
        """
        if still_image and os.path.isfile(still_image):
            ap = self.workflow.ffmpeg_audio_processor
            pair = [audio_m, audio_n] if front else [audio_n, audio_m]
            joined_a = ap.concat_audios(pair)
            if not joined_a or not os.path.isfile(joined_a):
                return "", ""
            video = self.workflow.ffmpeg_processor.image_audio_to_video(still_image, joined_a, 1)
            if not video or not os.path.isfile(video):
                return "", ""
            return video, joined_a
        if front:
            return self._join_clip_files(video_m, audio_m, video_n, audio_n)
        return self._join_clip_files(video_n, audio_n, video_m, audio_m)

    def _scene_id_of(self, scene) -> int | None:
        try:
            return int(scene.get("id"))
        except (AttributeError, TypeError, ValueError):
            return None

    def _link_back_group(self, *scenes) -> None:
        """一次动作改了几场，就让这几场的备份互相记住，按 ⏱ 时一起恢复。"""
        ids = [self._scene_id_of(s) for s in scenes]
        for scene, own in zip(scenes, ids):
            if not isinstance(scene, dict):
                continue
            others = [i for i in ids if i is not None and i != own]
            if others:
                scene["back_with"] = others
            else:
                scene.pop("back_with", None)

    def _install_clip_files(self, scene, video: str, audio: str, *, keep_images: bool = False) -> None:
        self._backup_clip_to_scene_back(scene)
        refresh_scene_media(scene, "clip", ".mp4", video, True)
        if audio and os.path.isfile(audio):
            refresh_scene_media(scene, "clip_audio", ".wav", audio, True)
        if keep_images:
            # 视频是用这一场自己的 clip 图重新生成的，起始图和结束图都不用换。
            return
        # t342u: 换上视频后起始图 clip_image 一律不动（保留原来的高清图，首帧不用）；只把尾帧写成结束图。
        fp = self.workflow.ffmpeg_processor
        saved = get_file_path(scene, "clip")
        last = fp.extract_frame(saved, False) if saved else None
        if last and os.path.isfile(last):
            refresh_scene_media(scene, "clip_image_last", ".webp", last, True)

    def _shift_clip_to_neighbor(self, where: str, *, media_only: bool = False) -> None:
        scene = self.workflow.get_scene_by_index(self.current_scene_index) if getattr(self, "workflow", None) else None
        plan = self._progress_action_plan()
        if not scene or not plan:
            return
        prev_scene, next_scene = self._adjacent_story_scenes(scene)
        if media_only:
            # 只搬画面和声音，不动讲稿：旁边那场是下一集或上一集的也可以。
            prev_scene = self.workflow.get_previous_scene(self.current_scene_index)
            next_scene = self.workflow.get_next_scene(self.current_scene_index)
        neighbor = prev_scene if where == "head" else next_scene
        if media_only:
            allowed = plan.get("media_prev") if where == "head" else plan.get("media_next")
            cut = float(plan["play"])
        else:
            move = plan["head"] if where == "head" else plan["tail"]
            allowed = bool(move)
            cut = float(move["cut"]) if move else 0.0
        if not allowed or neighbor is None:
            return
        video, audio = self._scene_clip_files(scene)
        other_video, other_audio = self._scene_clip_files(neighbor)
        if not video or not audio:
            messagebox.showinfo("挪动", "这一场没有画面或声音。", parent=self.root)
            return
        # 旁边那场的画面不拼接，只把声音接长，再用它自己的 clip 图加上新声音重新生成视频。
        # 所以旁边那场只要有声音和一张 clip 图就够；没有 clip 图时才退回拼接画面。
        neighbor_image = get_file_path(neighbor, "clip_image")
        use_still = bool(neighbor_image and os.path.isfile(neighbor_image))
        if not other_audio:
            messagebox.showinfo("挪动", "旁边那场没有声音。", parent=self.root)
            return
        if not use_still and not other_video:
            messagebox.showinfo("挪动", "旁边那场没有 clip 图，也没有画面。", parent=self.root)
            return
        sections = plan["sections"]
        self._release_preview_lock()
        try:
            self.root.config(cursor="watch")
            self.root.update_idletasks()
        except tk.TclError:
            pass

        def work() -> None:
            error = ""
            payload = None
            try:
                head_v = self.workflow.ffmpeg_processor.trim_video(video, start_time=0, end_time=cut)
                tail_v = self.workflow.ffmpeg_processor.trim_video(video, start_time=cut)
                head_a, tail_a = self.workflow.ffmpeg_audio_processor.split_audio(audio, cut)
                if not all([head_v, tail_v, head_a, tail_a]) or not all(
                    os.path.isfile(path) for path in (head_v, tail_v, head_a, tail_a)
                ):
                    error = "画面或声音没有切开。"
                elif where == "head":
                    joined_v, joined_a = self._join_neighbor_media(
                        neighbor_image if use_still else "", other_video, other_audio, head_v, head_a, front=False
                    )
                    if not joined_v:
                        error = "没有接到前一场。"
                    else:
                        payload = {"neighbor_v": joined_v, "neighbor_a": joined_a, "keep_v": tail_v, "keep_a": tail_a,
                                   "still": use_still}
                else:
                    joined_v, joined_a = self._join_neighbor_media(
                        neighbor_image if use_still else "", other_video, other_audio, tail_v, tail_a, front=True
                    )
                    if not joined_v:
                        error = "没有接到后一场。"
                    else:
                        payload = {"neighbor_v": joined_v, "neighbor_a": joined_a, "keep_v": head_v, "keep_a": head_a,
                                   "still": use_still}
            except Exception as exc:
                error = str(exc)

            def done() -> None:
                try:
                    self.root.config(cursor="")
                except tk.TclError:
                    pass
                if error or not payload:
                    messagebox.showerror("挪动", error or "没有挪过去。", parent=self.root)
                    return
                self._apply_shifted_media(scene, neighbor, where, cut, sections, payload) if media_only else self._apply_shifted_clip(scene, neighbor, where, cut, sections, payload)

            try:
                self.root.after(0, done)
            except tk.TclError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _apply_shifted_clip(self, scene, neighbor, where: str, cut: float, sections, payload) -> None:
        old_neighbor_len = float(self._clip_duration(neighbor) or 0.0)
        try:
            self._install_clip_files(
                neighbor, payload["neighbor_v"], payload["neighbor_a"], keep_images=bool(payload.get("still"))
            )
            self._install_clip_files(scene, payload["keep_v"], payload["keep_a"])
            self._link_back_group(scene, neighbor)
        except Exception as exc:
            messagebox.showerror("挪动", str(exc), parent=self.root)
            return
        source_len = float(self._speech_span_duration or 0.0)
        moved_len = cut if where == "head" else max(0.0, source_len - cut)
        moved = []
        kept = []
        for section in sections:
            try:
                start = float(section.get("start"))
                end = float(section.get("end"))
            except (TypeError, ValueError):
                continue
            row = dict(section)
            if where == "head":
                if end <= cut + 0.02:
                    moved.append(row)
                else:
                    row["start"] = round(max(0.0, start - cut), 2)
                    row["end"] = round(end - cut, 2)
                    kept.append(row)
            elif start >= cut - 0.02:
                row["start"] = round(max(0.0, start - cut), 2)
                row["end"] = round(max(0.0, end - cut), 2)
                moved.append(row)
            else:
                row["end"] = round(min(end, cut), 2)
                kept.append(row)
        self._write_speaking_sections(scene, kept)
        self._attach_sections_to_neighbor(neighbor, moved, where, old_neighbor_len, moved_len)
        self._preview_playhead = 0.0
        self.video_pause_time = 0.0
        self._speech_sections = kept
        self._speech_span_duration = max(0.0, float(self._speech_span_duration or 0.0) - cut) if where == "head" else cut
        self.workflow.save_scenes_to_json()
        self._put_speaking_text(project_manager.speaking_box_text(scene))
        self.refresh_gui_scenes()
        show_auto_close_popup(
            self.root,
            "挪动",
            "已移到前一场。" if where == "head" else "已移到后一场。",
        )

    def _apply_shifted_media(self, scene, neighbor, where: str, cut: float, sections, payload) -> None:
        """只搬画面和声音。讲稿不动。长短变了以后，这一场和接到的那场都按字数重新标时间。"""
        try:
            self._install_clip_files(
                neighbor, payload["neighbor_v"], payload["neighbor_a"], keep_images=bool(payload.get("still"))
            )
            self._install_clip_files(scene, payload["keep_v"], payload["keep_a"])
            self._link_back_group(scene, neighbor)
        except Exception as exc:
            messagebox.showerror("挪动", str(exc), parent=self.root)
            return
        try:
            self.root.config(cursor="watch")
            self.root.update_idletasks()
        except tk.TclError:
            pass
        self._retimed_speaking_sections(neighbor)
        fresh = self._retimed_speaking_sections(scene)
        try:
            self.root.config(cursor="")
        except tk.TclError:
            pass
        self._preview_playhead = 0.0
        self.video_pause_time = 0.0
        if fresh is not None:
            self._speech_sections = fresh
        self._speech_span_duration = float(self._clip_duration(scene) or 0.0)
        self.workflow.save_scenes_to_json()
        self.refresh_gui_scenes()
        show_auto_close_popup(
            self.root,
            "挪动",
            "前面的画面和声音已接到上一场，时间已重新标好。" if where == "head" else "后面的画面和声音已接到下一场，时间已重新标好。",
        )

    def first_scene(self):
        """第一个场景"""
        if hasattr(self, '_save_timer') and self._save_timer:
            self.root.after_cancel(self._save_timer)
            self._save_timer = None
        self.update_current_scene()
        self.current_scene_index = 0
        self.refresh_gui_scenes()

    def last_scene(self):
        """最后一个场景"""
        if hasattr(self, '_save_timer') and self._save_timer:
            self.root.after_cancel(self._save_timer)
            self._save_timer = None
        self.update_current_scene()
        self.current_scene_index = len(self.workflow.scenes) - 1
        self.refresh_gui_scenes()

    def _episode_spans(self) -> list[tuple[str, int, int]]:
        """按场景顺序排出每一集的起止下标。"""
        spans: list[tuple[str, int, int]] = []
        for i, scene in enumerate(self.workflow.scenes or []):
            if not isinstance(scene, dict):
                continue
            name = self.workflow.scene_group(scene)
            if not spans or spans[-1][0] != name:
                spans.append((name, i, i))
            else:
                start = spans[-1][1]
                spans[-1] = (name, start, i)
        return spans

    def _jump_episode(self, delta: int) -> None:
        spans = self._episode_spans()
        if not spans:
            return
        if hasattr(self, "_save_timer") and self._save_timer:
            self.root.after_cancel(self._save_timer)
            self._save_timer = None
        self.update_current_scene()
        here = 0
        for k, (_name, start, end) in enumerate(spans):
            if start <= self.current_scene_index <= end:
                here = k
                break
        target = here + delta
        if target < 0 or target >= len(spans):
            return
        self.current_scene_index = spans[target][1]
        self.refresh_gui_scenes()

    def _jump_episode_edge(self, which: str) -> None:
        """跳到本集第一场（which="first"）或最后一场（"last"）；已经在那一场就不动。"""
        spans = self._episode_spans()
        if not spans:
            return
        idx = self.current_scene_index
        for _name, start, end in spans:
            if start <= idx <= end:
                target = start if which == "first" else end
                break
        else:
            return
        if target == idx:
            return
        if hasattr(self, "_save_timer") and self._save_timer:
            self.root.after_cancel(self._save_timer)
            self._save_timer = None
        self.update_current_scene()
        self.current_scene_index = target
        self.refresh_gui_scenes()

    def _bind_single_double(self, widget, on_single, on_double, delay_ms: int = 250) -> None:
        """同一个按钮：单击延迟 delay_ms 执行，期间来了双击就取消单击、只做双击。"""
        state = {"after": None, "double": False}

        def cancel():
            if state["after"]:
                try:
                    self.root.after_cancel(state["after"])
                except tk.TclError:
                    pass
                state["after"] = None

        def fire_single():
            state["after"] = None
            on_single()

        def release(event):
            if state["double"]:
                state["double"] = False
                return
            w = event.widget
            # 松开时鼠标不在按钮上就不算点击（同 ttk 按钮的习惯）。
            if not (0 <= event.x < w.winfo_width() and 0 <= event.y < w.winfo_height()):
                return
            cancel()
            state["after"] = self.root.after(delay_ms, fire_single)

        def double(_event):
            cancel()
            state["double"] = True  # 双击后的那次松开不再排单击
            on_double()

        widget.bind("<ButtonRelease-1>", release, add="+")
        widget.bind("<Double-Button-1>", double, add="+")

    def _attach_hover_hint(self, widget, text: str) -> None:
        """鼠标停在控件上时显示一个小提示框。"""
        tip = {"win": None}

        def show(_e=None):
            if tip["win"] is not None:
                return
            win = tk.Toplevel(widget)
            win.wm_overrideredirect(True)
            win.wm_geometry(f"+{widget.winfo_rootx() + 10}+{widget.winfo_rooty() + widget.winfo_height() + 4}")
            tk.Label(win, text=text, justify=tk.LEFT, bg="#ffffe0", relief="solid", bd=1, padx=6, pady=3).pack()
            tip["win"] = win

        def hide(_e=None):
            if tip["win"] is not None:
                try:
                    tip["win"].destroy()
                except tk.TclError:
                    pass
                tip["win"] = None

        widget.bind("<Enter>", show, add="+")
        widget.bind("<Leave>", hide, add="+")
        widget.bind("<ButtonPress-1>", hide, add="+")

    def prev_episode(self):
        """跳到上一集的第一场。"""
        self._jump_episode(-1)

    def next_episode(self):
        """跳到下一集的第一场。"""
        self._jump_episode(1)

    def prev_scene(self):
        """上一个场景"""
        if hasattr(self, '_save_timer') and self._save_timer:
            self.root.after_cancel(self._save_timer)
            self._save_timer = None
        self.update_current_scene()
        self.current_scene_index -= 1
        if self.current_scene_index < 0:
            self.current_scene_index = len(self.workflow.scenes) - 1
        self.refresh_gui_scenes()

    def next_scene(self):
        """下一个场景"""
        if hasattr(self, '_save_timer') and self._save_timer:
            self.root.after_cancel(self._save_timer)
            self._save_timer = None
        self.update_current_scene()
        self.current_scene_index += 1
        if self.current_scene_index >= len(self.workflow.scenes):
            self.current_scene_index = 0
        self.refresh_gui_scenes()

    def _story_neighbor_index(self, delta: int) -> int | None:
        """同一故事里紧挨着的上一场或下一场。跨到别的故事就没有。"""
        scenes = self.workflow.scenes if self.workflow else None
        if not scenes:
            return None
        idx = self.current_scene_index
        other = idx + delta
        if other < 0 or other >= len(scenes):
            return None
        story = self.workflow.scenes_in_story(scenes[idx]) or []
        if scenes[other] not in story:
            return None
        return other

    def _run_scene_structure(self, picked: str | None) -> None:
        """t465u: 原「场景分合」的几项（删除 / 克隆 / 整场合并 / 交换），现在从「场变换」窗口进来。确认照旧。"""
        if picked == "clone":  # t459u: 不删不改原场景，不用再确认
            self._clone_current_scene()
            return
        confirm = {
            "delete": "删除这一场？删掉以后回不来。",
            "merge_next": "把这一场和下一场合成一场？\n合并之后可以按 ⏱ 恢复成两场（只记最近一次合并）。",
            "merge_prev": "把上一场和这一场合成一场？\n合并之后可以按 ⏱ 恢复成两场（只记最近一次合并）。",
            "swap_next": "把这一场和下一场对调？",
            "swap_prev": "把这一场和上一场对调？",
        }.get(picked or "")
        if not confirm:
            return
        if not messagebox.askyesno("场变换", confirm, parent=self.root):
            return
        if picked == "delete":
            self._delete_current_scene()
        elif picked == "merge_next":
            self._merge_with_neighbor(1)
        elif picked == "merge_prev":
            self._merge_with_neighbor(-1)
        elif picked == "swap_next":
            self._swap_with_neighbor(1)
        elif picked == "swap_prev":
            self._swap_with_neighbor(-1)

    def _delete_current_scene(self) -> None:
        if not self.workflow or not self.workflow.scenes:
            messagebox.showinfo("场景", "没有场景。", parent=self.root)
            return
        self.update_current_scene()
        self._cancel_scene_debounce_timer()
        self.workflow.replace_scene(self.current_scene_index)
        if self.current_scene_index >= len(self.workflow.scenes):
            self.current_scene_index = max(0, len(self.workflow.scenes) - 1)
        self.workflow.save_scenes_to_json()
        self._cancel_scene_debounce_timer()
        self._refresh_gui_scenes_impl()
        show_auto_close_popup(self.root, "场景", "本场已删除。")

    def _clone_current_scene(self) -> None:
        """t459u: 克隆本场：深拷贝这一场插在它后面（媒体文件另存），然后选中新场景。"""
        if not self.workflow or not self.workflow.scenes:
            messagebox.showinfo("场景", "没有场景。", parent=self.root)
            return
        self.update_current_scene()
        self._cancel_scene_debounce_timer()
        index = self.current_scene_index
        try:
            dup = self.workflow.clone_scene(index)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("场景", f"克隆失败：{exc}", parent=self.root)
            return
        if not dup:
            messagebox.showinfo("场景", "这一场没有克隆。", parent=self.root)
            return
        self.current_scene_index = index + 1
        self.workflow.save_scenes_to_json()
        self._cancel_scene_debounce_timer()
        self._refresh_gui_scenes_impl()
        show_auto_close_popup(self.root, "场景", "已克隆本场，新的一场在后面，已选中。")

    def _merge_with_neighbor(self, delta: int) -> None:
        if not self.workflow or not self.workflow.scenes:
            messagebox.showinfo("场景", "没有场景。", parent=self.root)
            return
        self.update_current_scene()
        other = self._story_neighbor_index(delta)
        if other is None:
            messagebox.showinfo(
                "场景",
                "没有上一场。" if delta < 0 else "没有下一场。",
                parent=self.root,
            )
            return
        self._cancel_scene_debounce_timer()
        current = self.current_scene_index
        if delta < 0:
            merged = self.workflow.merge_scene(other, current)
            if merged:
                self.current_scene_index = other
        else:
            merged = self.workflow.merge_scene(current, other)
        if not merged:
            messagebox.showinfo("场景", "这两场没有合并。", parent=self.root)
            return
        try:
            self.root.config(cursor="watch")
            self.root.update_idletasks()
            self._retime_scene_after_structure(self.workflow.get_scene_by_index(self.current_scene_index))
        finally:
            try:
                self.root.config(cursor="")
            except tk.TclError:
                pass
        self.workflow.save_scenes_to_json()
        self._cancel_scene_debounce_timer()
        self._refresh_gui_scenes_impl()
        show_auto_close_popup(
            self.root,
            "场景",
            "已与上一场合并。" if delta < 0 else "已与下一场合并。",
        )

    def split_scene(self):
        """按预览播放线把当前场景切成前后两场。"""
        self.update_current_scene()
        scene = self.workflow.get_scene_by_index(self.current_scene_index) if self.workflow else None
        if not scene:
            messagebox.showinfo("场景", "没有当前场景。", parent=self.root)
            return
        position = float(getattr(self, "_preview_playhead", 0) or 0)
        if not self.workflow.split_scene_at_position(self.current_scene_index, position):
            messagebox.showinfo("场景", "播放线还在开头或结尾，这一场分不开。", parent=self.root)
            return
        try:
            self.root.config(cursor="watch")
            self.root.update_idletasks()
            for offset in (0, 1):
                self._retime_scene_after_structure(
                    self.workflow.get_scene_by_index(self.current_scene_index + offset)
                )
        finally:
            try:
                self.root.config(cursor="")
            except tk.TclError:
                pass
        self._preview_playhead = 0.0
        self.workflow.save_scenes_to_json()
        self.refresh_gui_scenes()

    def update_add_scene_insert_buttons_state(self):
        """当前有场景时可以打开加过渡。"""
        if not getattr(self, "btn_add_scene", None):
            return
        scene = self.workflow.get_scene_by_index(self.current_scene_index) if self.workflow else None
        self.btn_add_scene.config(state=tk.NORMAL if scene else tk.DISABLED)

    def _scene_index_of(self, scene) -> int | None:
        """按对象找这场现在的位置。插入会把后面的场往后挤，不能靠一开始记下的序号。"""
        for i, item in enumerate(self.workflow.scenes or []):
            if item is scene:
                return i
        return None

    def _insert_image_sides(self, before: bool, *, index: int | None = None) -> tuple:
        """前插时前一场是上一场、后一场是当前这场。后插相反。缺一边就不做首尾衔接。"""
        if index is None:
            index = self.current_scene_index
        scene = self.workflow.get_scene_by_index(index)
        other_index = index - 1 if before else index + 1
        other = None
        if scene and 0 <= other_index < len(self.workflow.scenes or []):
            other = self.workflow.scenes[other_index]
        if before:
            return other, scene, other is not None
        return scene, other, other is not None

    def _insert_scene_copy(self, before: bool) -> None:
        """把当前场景复制一份，插在它前面或后面，仍在这一集。"""
        self.update_current_scene()
        scene = self.workflow.get_scene_by_index(self.current_scene_index)
        if not scene:
            return
        dup = copy.deepcopy(scene)
        dup["id"] = self.workflow.max_id(scene) + 1
        self.workflow._retarget_actor_versions(dup, scene)
        index = self.current_scene_index if before else self.current_scene_index + 1
        earlier, later, bridge = self._insert_image_sides(before)
        self.workflow.scenes.insert(index, dup)
        self.workflow.copy_inserted_scene_media(dup, scene, earlier=earlier, later=later, bridge=bridge)
        self.workflow.save_scenes_to_json()
        if before:
            self.current_scene_index += 1
        self.refresh_gui_scenes()

    def add_scene_insert(self):
        """在当前这场前面或后面单独加一场过渡。解说不写进当前这场。"""
        self._open_ai_insert_dialog()

    def _open_ai_insert_dialog(self) -> None:
        """加在前面或后面，由讲员说，或由这一场的人物说。"""
        self.update_current_scene()
        scene = self.workflow.get_scene_by_index(self.current_scene_index) if self.workflow else None
        if not isinstance(scene, dict):
            return
        total = len(self.workflow.scenes or [])
        has_prev = self.current_scene_index > 0
        has_next = self.current_scene_index + 1 < total
        if has_next:
            default_place = "after"
        elif has_prev:
            default_place = "before"
        else:
            default_place = "refine"
        place_var = tk.StringVar(value=default_place)
        who_var = tk.StringVar(value="narrator")

        dlg = tk.Toplevel(self.root)
        dlg.title("场扩展")
        dlg.transient(self.root)
        dlg.resizable(False, False)
        dlg.withdraw()
        dlg.grab_set()

        main = ttk.Frame(dlg, padding=12)
        main.pack(fill=tk.BOTH, expand=True)
        actions = ttk.Frame(main)
        actions.pack(side=tk.BOTTOM, fill=tk.X, pady=(10, 0))
        ttk.Label(main, text="场扩展", font=("Arial", 13, "bold")).pack(anchor=tk.W)
        ttk.Label(
            main,
            text="头两项是在两场中间另加一场独立的新内容，第一场不能插到前面，最后一场不能插到后面。"
                 "接着两项是本场自己的延伸：前面是铺垫，后面是延展。没有说话，只有这一场的人做动作，"
                 "每个动作配音效，也可以加环境声、人物的声音或一小段音乐。不看上一场、下一场。"
                 "前提是这一场里有说出来的话。只有动作和音效、没有说话时，这两项灰掉。"
                 "加工本集逐场看：没有说话的场不加铺垫，也不加延展。"
                 "加在这一场不增加场次，只改讲话。"
                 "新场的首尾图：独立新场用前面那场的结束图和后面那场的起始图；铺垫和延展用这一场自己的图。"
                 "文字由本机模型写；独立新场会看那两张图。"
                 "加工本场只改这一场。加工本集从这一场做到本集最后一场，只处理当时已有的场；新加出来的场不再往下加。",
            wraplength=520,
            justify=tk.LEFT,
        ).pack(anchor=tk.W, pady=(4, 8))

        first_path, last_path = self._scene_still_paths(scene)
        ttk.Label(main, text="插在").pack(anchor=tk.W)
        ttk.Radiobutton(main, text="另加一场，插在这一场前面", value="before", variable=place_var,
                        state=tk.NORMAL if has_prev else tk.DISABLED).pack(anchor=tk.W)
        ttk.Radiobutton(main, text="另加一场，插在这一场后面", value="after", variable=place_var,
                        state=tk.NORMAL if has_next else tk.DISABLED).pack(anchor=tk.W)
        # 本场延伸：前面铺垫、后面延展。这一场要有说出来的话；只有动作和音效就灰掉。
        can_bridge = scene_has_spoken_words(scene)
        bridge_state = tk.NORMAL if can_bridge else tk.DISABLED
        ttk.Radiobutton(main, text="另加一场，本场前面铺垫", value="bridge_prev", variable=place_var,
                        state=bridge_state).pack(anchor=tk.W)
        ttk.Radiobutton(main, text="另加一场，本场后面延展", value="bridge_next", variable=place_var,
                        state=bridge_state).pack(anchor=tk.W)
        ttk.Radiobutton(main, text="加在这一场，承接上一场", value="here_prev", variable=place_var).pack(anchor=tk.W)
        ttk.Radiobutton(main, text="加在这一场，承接下一场", value="here_next", variable=place_var).pack(anchor=tk.W)
        ttk.Radiobutton(main, text="加在这一场，承接上一场和下一场", value="here_both", variable=place_var).pack(anchor=tk.W)
        ttk.Radiobutton(main, text="细化本场，不看图", value="refine", variable=place_var).pack(anchor=tk.W)
        ttk.Radiobutton(main, text="细化本场，只看首帧", value="refine_first", variable=place_var).pack(anchor=tk.W)
        ttk.Radiobutton(main, text="细化本场，看首尾帧", value="refine_ends", variable=place_var).pack(anchor=tk.W, pady=(0, 8))
        ttk.Label(main, text="谁来说").pack(anchor=tk.W)
        narrator_btn = ttk.Radiobutton(
            main,
            text="讲员：只有讲员说话。原来的人留着，只留动作",
            value="narrator",
            variable=who_var,
        )
        narrator_btn.pack(anchor=tk.W)
        people_btn = ttk.Radiobutton(
            main,
            text="人物：用这一场的人，写短的过渡画面、讲话和动作",
            value="people",
            variable=who_var,
        )
        people_btn.pack(anchor=tk.W, pady=(0, 8))
        hint = ttk.Label(main, wraplength=520, foreground="#555555", justify=tk.LEFT)
        hint.pack(anchor=tk.W, pady=(0, 8))

        def _sync(*_args) -> None:
            place = place_var.get()
            here = place in ("here_prev", "here_next", "here_both")
            between = place in ("before", "after")
            bridge = place in ("bridge_prev", "bridge_next")
            refine = place in ("refine", "refine_first", "refine_ends")
            who_state = tk.DISABLED if refine else tk.NORMAL
            narrator_btn.config(state=who_state)
            people_btn.config(state=who_state)
            if here:
                narrator_btn.config(text="讲员：人不变，只改讲话。加上的是讲员的话")
                people_btn.config(text="人物：人不变，只改讲话动作")
            elif between:
                narrator_btn.config(text="讲员：只有讲员说话。人用前后两场合在一起的，原来的人只留动作")
                people_btn.config(text="人物：用前后两场合在一起的人，写一场独立的新内容")
            elif bridge:
                narrator_btn.config(state=tk.DISABLED)
                people_btn.config(state=tk.DISABLED)
                narrator_btn.config(text="讲员：这一项没有说话")
                people_btn.config(text="人物：用这一场的人，只写动作和音效")
            else:
                narrator_btn.config(text="讲员：只有讲员说话。原来的人留着，只留动作")
                people_btn.config(text="人物：用这一场的人，写短的过渡画面、讲话和动作")
            if place == "before" and not has_prev:
                side = "这是第一场，没有上一场，不能插在前面。新的一场要夹在两场中间。"
            elif place == "after" and not has_next:
                side = "这是最后一场，没有下一场，不能插在后面。新的一场要夹在两场中间。"
            elif place == "before":
                side = ("另加一场，插在上一场和这一场中间。独立的新内容：人物把两场合在一起，"
                        "看上一场的结束图和这一场的起始图，重写画面和讲话，承前启后。")
            elif place == "after":
                side = ("另加一场，插在这一场和下一场中间。独立的新内容：人物把两场合在一起，"
                        "看这一场的结束图和下一场的起始图，重写画面和讲话，承前启后。")
            elif place == "bridge_prev":
                side = ("另加一场，插在这一场前面。是这一场的铺垫：同样的人、同样的地方，"
                        "在这一场开始之前做动作。没有说话。每个动作带音效，也可以加环境声、人物的声音或一小段音乐。")
            elif place == "bridge_next":
                side = ("另加一场，插在这一场后面。是这一场的延展：同样的人、同样的地方，"
                        "这一场停住之后用动作和音效把环境再延续一下。没有说话。")
            elif place == "here_prev" and not has_prev:
                side = "不另加一场。这是第一场，没有上一场。画面和人物不动，只按这一场把讲话往前加一点。"
            elif place == "here_next" and not has_next:
                side = "不另加一场。这是最后一场，没有下一场。画面和人物不动，只按这一场把讲话收一收。"
            elif place == "here_prev":
                side = "不另加一场。画面和人物不动。讲话以上一场为主，把上一场接着写下来，再承接到这一场。"
            elif place == "here_next":
                side = "不另加一场。画面和人物不动。讲话以这一场为核心展开，再转到下一场。"
            elif place == "here_both":
                side = "不另加一场。画面和人物不动。讲话开头要把上一场的转接写完整，结尾要把转到下一场写完整。"
            elif place == "refine":
                side = "不另加一场，不看图。主要把说话和动作写细、说得更顺。人物括号里的神情和画面跟着略改。上一场、下一场若有，会一起看。"
            elif place == "refine_first":
                side = ("不另加一场。看首帧。图里有情节文字就按那些字重写讲话；只是标题就少改。画面跟着略改。上一场、下一场若有，会一起看。"
                        if first_path else "这一场没有首帧（起始图或 Zero），不能看图细化。")
            else:
                if first_path and last_path:
                    side = "不另加一场。看首帧和尾帧。图里有情节文字就按那些字重写讲话；只是标题就少改。缺的前半段补在前面，画面跟着略改。上一场、下一场若有，会一起看。"
                else:
                    side = "看首尾帧需要这一场的首帧和尾帧都在。缺的那张补上再选。"
            if refine:
                who = "按这一场已有的人写，不另换人。"
            elif who_var.get() == "narrator":
                who = "讲员放在第一位。"
            elif between:
                who = "人物取两场里人多的那场，再把另一场没有的人补上。"
            elif bridge:
                who = "没有说话。人用这一场的。"
            elif here:
                who = "人物保持这一场，不换人。"
            else:
                who = "人沿用这一场。"
            hint.config(text=side + who)

        place_var.trace_add("write", _sync)
        who_var.trace_add("write", _sync)
        _sync()

        def _fit(*_args) -> None:
            try:
                dlg.update_idletasks()
                if int(dlg.winfo_width()) < 50:
                    return
                sw = int(dlg.winfo_screenwidth())
                sh = int(dlg.winfo_screenheight())
                need_w = min(max(int(main.winfo_reqwidth()) + 16, 540), sw - 16)
                need_h = min(int(main.winfo_reqheight()) + 28, sh - 16)
                cur_w = max(int(dlg.winfo_width()), 1)
                cur_h = max(int(dlg.winfo_height()), 1)
                w, h = max(cur_w, need_w), max(cur_h, need_h)
                x, y = int(dlg.winfo_rootx()), int(dlg.winfo_rooty())
                if y + h > sh - 8:
                    y = max(8, sh - h - 8)
                if x + w > sw - 8:
                    x = max(8, sw - w - 8)
                if w != cur_w or h != cur_h or y != int(dlg.winfo_rooty()):
                    dlg.geometry(f"{w}x{h}+{x}+{y}")
            except tk.TclError:
                pass

        def go(scope: str) -> None:
            place = place_var.get()
            who = who_var.get()
            if scope == "one" and place == "before" and not has_prev:
                messagebox.showinfo("场扩展", "这是第一场，没有上一场，不能插在前面。", parent=dlg)
                return
            if scope == "one" and place == "after" and not has_next:
                messagebox.showinfo("场扩展", "这是最后一场，没有下一场，不能插在后面。", parent=dlg)
                return
            if scope == "one" and place == "refine_first" and not first_path:
                messagebox.showinfo("场扩展", "这一场没有首帧（起始图或 Zero），不能看图细化。", parent=dlg)
                return
            if scope == "one" and place == "refine_ends" and not (first_path and last_path):
                messagebox.showinfo("场扩展", "看首尾帧需要这一场的首帧和尾帧都在。缺的那张补上再试。", parent=dlg)
                return
            if scope == "one" and place in ("bridge_prev", "bridge_next") and not can_bridge:
                messagebox.showinfo("场扩展", "这一场只有动作和音效，没有说出来的话，不能加铺垫或延展。", parent=dlg)
                return
            dlg.destroy()
            if scope == "story":
                self._process_story_from_here(place, who)
                return
            if place in ("here_prev", "here_next", "here_both"):
                self._enrich_current_scene(place, who)
            elif place in ("refine", "refine_first", "refine_ends"):
                self._refine_current_scene(place, first_path, last_path)
            elif place in ("bridge_prev", "bridge_next"):
                self._insert_bridge_scene(place == "bridge_prev", who)
            else:
                self._insert_transition_scene(place == "before", who)

        ttk.Button(actions, text="加工本场", command=lambda: go("one")).pack(side=tk.LEFT)
        ttk.Button(actions, text="加工本集", command=lambda: go("story")).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(actions, text="取消", command=dlg.destroy).pack(side=tk.RIGHT)
        self._place_popup_near(dlg, self.btn_add_scene, below=False)
        place_var.trace_add("write", _fit)
        who_var.trace_add("write", _fit)
        _fit()
        dlg.wait_window()

    def _scene_side_block(self, scene, title: str) -> str:
        if not isinstance(scene, dict):
            return f"{title}\n（没有这场）"
        lines = [title]
        visual = str(scene.get("visual") or "").strip()
        speech = str(scene.get("speak_action") or "").strip()
        actor = str(scene.get("actor") or "").strip()
        if visual:
            lines.append(f"画面 visual：\n{visual}")
        if speech:
            lines.append(f"讲话动作 speak_action：\n{speech}")
        if actor:
            lines.append(f"人物 actor：\n{actor}")
        if len(lines) == 1:
            lines.append("（这场没有文字）")
        return "\n".join(lines)

    def _ask_strata_json(self, system: str, user: str) -> dict:
        """纯文字走本机 Strata。失败不打开手动窗口。"""
        api = llm_api.LLMApi(llm_api.STRATA)
        api.manual_fallback = False
        try:
            self.root.config(cursor="watch")
            self.root.update_idletasks()
            parsed = api.generate_json(system, user, expect_list=False)
        except Exception as exc:
            messagebox.showerror("场扩展", f"本机模型没有返回：{exc}", parent=self.root)
            return {}
        finally:
            try:
                self.root.config(cursor="")
            except tk.TclError:
                pass
        if isinstance(parsed, list):
            parsed = parsed[0] if parsed and isinstance(parsed[0], dict) else {}
        if not isinstance(parsed, dict) or not parsed:
            detail = (getattr(api, "last_error", "") or "").strip()
            messagebox.showinfo(
                "场扩展",
                "本机模型这次没有返回可用的文字，没有插入。" + (f"\n{detail}" if detail else ""),
                parent=self.root,
            )
            return {}
        return parsed

    def _boundary_stills(self, earlier, later) -> tuple:
        """前面那场的结束图，后面那场的起始图。文件不在就空着。"""
        _first, last = self._scene_still_paths(earlier)
        if not last:
            last = _first
        first, _last = self._scene_still_paths(later)
        return last, first

    def _ask_scene_json(self, system: str, user: str, images) -> dict:
        paths = [p for p in (images or []) if p]
        if paths:
            return self._ask_strata_vision_json(system, user, paths)
        return self._ask_strata_json(system, user)

    def _insert_transition_scene(self, before: bool, who: str, *, index: int | None = None) -> None:
        """在两场中间另加一场独立的新场景。首尾图用前面那场的结束图和后面那场的起始图。"""
        if index is None:
            self.update_current_scene()
            index = self.current_scene_index
        scene = self.workflow.get_scene_by_index(index)
        if not isinstance(scene, dict):
            return
        earlier, later, _has_other = self._insert_image_sides(before, index=index)
        if not isinstance(earlier, dict) or not isinstance(later, dict):
            messagebox.showinfo(
                "场扩展",
                "这是第一场，没有上一场，不能插在前面。" if before
                else "这是最后一场，没有下一场，不能插在后面。",
                parent=self.root,
            )
            return
        merged = merge_neighbor_actors(str(earlier.get("actor") or ""), str(later.get("actor") or ""))
        work = dict(scene)
        work["actor"] = merged or str(scene.get("actor") or "")
        images = self._boundary_stills(earlier, later)
        if who == "narrator":
            fields = self._narrator_transition_fields(work, earlier, later, before, images)
        else:
            fields = self._people_transition_fields(work, earlier, later, before, images)
        if not fields:
            return
        dup = copy.deepcopy(scene)
        dup["id"] = self.workflow.max_id(scene) + 1
        dup.pop("speaking", None)
        dup.pop("voiceover", None)
        for key, value in fields.items():
            dup[key] = value
        dup["transition"] = {
            "插在": "前面" if before else "后面",
            "谁": "讲员" if who == "narrator" else "人物",
            "独立": "两场中间",
        }
        self.workflow._retarget_actor_versions(dup, scene)
        index = index if before else index + 1
        self.workflow.scenes.insert(index, dup)
        self.workflow.copy_inserted_scene_media(dup, scene, earlier=earlier, later=later, bridge=True)
        self.workflow.save_scenes_to_json()
        self.current_scene_index = index
        self.refresh_gui_scenes()
        show_auto_close_popup(self.root, "场扩展", "已在两场中间加上一场。")

    def _insert_bridge_scene(self, toward_prev: bool, who: str, *, index: int | None = None) -> None:
        """本场延伸：前面是铺垫，后面是延展。人、地方都是这一场的。没有说话，只有动作和音效。
        图片用这一场自己的首尾图（另存新文件）；视频 / 音频不拷。不看上一场、下一场。"""
        from utility.scene_clone import BRIDGE_DROP_KEYS, BRIDGE_KEY, bridge_media_source

        if index is None:
            self.update_current_scene()
            index = self.current_scene_index
        idx = index
        scene = self.workflow.get_scene_by_index(idx)
        if not isinstance(scene, dict):
            return
        if not scene_has_spoken_words(scene):
            messagebox.showinfo(
                "场扩展",
                "这一场只有动作和音效，没有说出来的话，不能加铺垫或延展。",
                parent=self.root,
            )
            return
        fields = self._bridge_scene_fields(scene, toward_prev)
        if not fields:
            return
        dup = copy.deepcopy(scene)
        dup["id"] = self.workflow.max_id(scene) + 1
        for key in BRIDGE_DROP_KEYS:
            dup.pop(key, None)
        for key, value in fields.items():
            dup[key] = value
        dup["transition"] = {
            "插在": "前面" if toward_prev else "后面",
            "延伸": "铺垫" if toward_prev else "延展",
        }
        dup[BRIDGE_KEY] = "prev" if toward_prev else "next"
        self.workflow._retarget_actor_versions(dup, scene)
        index = idx if toward_prev else idx + 1
        self.workflow.scenes.insert(index, dup)
        self.workflow.copy_inserted_scene_media(
            dup, bridge_media_source(scene), earlier=None, later=None, bridge=True,
        )
        self.workflow.save_scenes_to_json()
        self.current_scene_index = index
        self.refresh_gui_scenes()
        self._enhance_bridge_images(dup)
        show_auto_close_popup(
            self.root,
            "场扩展",
            "已在这一场前面加上铺垫，只有动作和音效。" if toward_prev else "已在这一场后面加上延展，只有动作和音效。",
        )

    def _enhance_bridge_images(self, dup: dict) -> None:
        """t467u: 承接场的首尾两张图（从邻场复制来的）后台按「提高分辨率 / 尾帧增强」增强，好了换上并保存。
        失败就留着复制来的原图（见 utility.bridge_enhance）。"""
        from utility import bridge_enhance
        from utility.last_frame_chain import saved_visual_style

        def still_valid() -> bool:
            return any(s is dup for s in (getattr(self.workflow, "scenes", None) or []))

        def on_done(done) -> None:
            if not done:
                return
            try:
                self.workflow.save_scenes_to_json()
                self.refresh_gui_scenes()
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ 承接场增强后保存 / 刷新失败：{exc}")

        try:
            bridge_enhance.start_bridge_enhance(
                dup, style=saved_visual_style(), dispatch=lambda fn: self.root.after(0, fn),
                still_valid=still_valid, on_done=on_done,
            )
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 承接场首尾图增强没有启动，用复制来的原图：{exc}")

    def _bridge_scene_fields(self, scene: dict, toward_prev: bool):
        """本场延伸。人物是这一场的人。没有说话，只有动作和音效。"""
        actor = str(scene.get("actor") or "").strip()
        if toward_prev:
            place = "插在当前这场前面，做这一场的铺垫"
            title = "当前这场（往前铺垫。不要把里面说过的话写进新场）"
        else:
            place = "插在当前这场后面，做这一场的延展"
            title = "当前这场（往后延展。不要把里面说过的话写进新场）"
        user = (
            f"位置：{place}。只根据当前这场来写，不要去接上一场或下一场。\n\n"
            f"当前这场的人物（这一场用这些人，<N> 按这个顺序）：\n{actor or '（没有人物）'}\n\n"
            f"{self._scene_side_block(scene, title)}"
        )
        parsed = self._ask_strata_json(bridge_scene_system(toward_prev), user)
        if not parsed:
            return None
        speech = keep_action_and_sound(parsed.get("speak_action") or parsed.get("speaking") or "")
        visual = str(parsed.get("visual") or "").strip()
        caption = str(parsed.get("caption") or "").strip()
        has_action = "（" in speech or "(" in speech
        has_sound = "[" in speech and "]" in speech
        if not has_action or not has_sound:
            messagebox.showinfo("场扩展", "这次没有得到动作和音效，没有插入。", parent=self.root)
            return None
        fields = {
            "caption": caption or ("铺垫" if toward_prev else "延展"),
            "actor": actor,
            "speak_action": ensure_scene_edge_actions(speech),
        }
        if visual:
            fields["visual"] = visual
        return fields

    def _narrator_transition_fields(self, scene: dict, earlier, later, before: bool, images=()):
        """两场中间的独立新场。讲员说，人物用两场合在一起的名单，只留动作。"""
        narrator = (project_manager.project_narrator() or "").strip()
        actor = str(scene.get("actor") or "")
        if build_narrator_transition(actor, "", " ", "before", narrator) is None:
            messagebox.showinfo("场扩展", "这个项目还没有讲员。请先在上面选定讲员。", parent=self.root)
            return None
        place = "插在上一场和当前这场中间" if before else "插在当前这场和下一场中间"
        user = (
            f"位置：{place}。这是独立的新一场，承前启后。\n"
            "第一张图是前面那场的结束画面，第二张图是后面那场的开始画面。"
            "根据两张图之间的时间变化，设计中间这场。\n\n"
            f"人物名单（两场合在一起，<N> 按这个顺序）：\n{actor or '（没有人物）'}\n\n"
            f"{self._scene_side_block(earlier, '前面那场')}\n\n"
            f"{self._scene_side_block(later, '后面那场')}"
        )
        parsed = self._ask_scene_json(between_scene_system(True), user, images)
        if not parsed:
            return None
        line = clean_speak_action(parsed.get("line") or parsed.get("speaking") or parsed.get("text") or "")
        speech = clean_speak_action(parsed.get("speak_action") or "")
        built = build_narrator_transition(actor, speech, line, "before", narrator)
        if not built or not built[1].strip():
            messagebox.showinfo("场扩展", "这次没有得到新场的旁白，没有插入。", parent=self.root)
            return None
        fields = {"caption": str(parsed.get("caption") or "").strip() or "新场·讲员",
                  "actor": built[0], "speak_action": ensure_scene_edge_actions(built[1])}
        visual = str(parsed.get("visual") or "").strip()
        if visual:
            fields["visual"] = visual
        return fields

    def _people_transition_fields(self, scene: dict, earlier, later, before: bool, images=()):
        """两场中间的独立新场。人物是两场合在一起的名单，画面和讲话都重写。"""
        place = "插在上一场和当前这场中间" if before else "插在当前这场和下一场中间"
        actor = str(scene.get("actor") or "").strip()
        user = (
            f"位置：{place}。这是独立的新一场，承前启后。\n"
            "第一张图是前面那场的结束画面，第二张图是后面那场的开始画面。"
            "根据两张图之间的时间变化，设计中间这场。\n\n"
            f"人物名单（两场合在一起，<N> 按这个顺序）：\n{actor or '（没有人物）'}\n\n"
            f"{self._scene_side_block(earlier, '前面那场')}\n\n"
            f"{self._scene_side_block(later, '后面那场')}"
        )
        parsed = self._ask_scene_json(between_scene_system(False), user, images)
        if not parsed:
            return None
        speech = clean_speak_action(parsed.get("speak_action") or parsed.get("speaking") or "")
        if not speech:
            messagebox.showinfo("场扩展", "这次没有得到新场的讲话，没有插入。", parent=self.root)
            return None
        visual = str(parsed.get("visual") or "").strip()
        caption = str(parsed.get("caption") or "").strip() or "新场·人物"
        fields = {"caption": caption, "actor": actor, "speak_action": ensure_scene_edge_actions(speech)}
        if visual:
            fields["visual"] = visual
        return fields

    def _scene_still_paths(self, scene) -> tuple:
        """这一场的首帧、尾帧。只看文件在不在，不改场景里的路径。"""
        def one(*keys) -> str:
            if not isinstance(scene, dict):
                return ""
            for key in keys:
                path = scene.get(key)
                if isinstance(path, str) and path and os.path.isfile(path):
                    return path
            return ""

        return one("clip_image", "zero_image"), one("clip_image_last", "zero_image_last")

    def _enrich_current_scene(self, place: str, who: str, *, index: int | None = None) -> None:
        """不另加一场。画面和人物不动，只改讲话：承接上一场以上一场为主，承接下一场以本场为核心。"""
        both = place == "here_both"
        toward_prev = place != "here_next"
        if index is None:
            self.update_current_scene()
            index = self.current_scene_index
        scenes_all = self.workflow.scenes or []
        scene = scenes_all[index] if 0 <= index < len(scenes_all) else None
        if not isinstance(scene, dict):
            return
        if not str(scene.get("visual") or "").strip() and not str(scene.get("speak_action") or "").strip():
            messagebox.showinfo("场扩展", "这一场没有画面描述，也没有讲话，加不厚。", parent=self.root)
            return
        prev_scene = scenes_all[index - 1] if index > 0 else None
        next_scene = scenes_all[index + 1] if index + 1 < len(scenes_all) else None
        other = prev_scene if toward_prev else next_scene
        actor_text = str(scene.get("actor") or "")
        speech_now = str(scene.get("speak_action") or "")
        if who == "narrator":
            kept = keep_narrator_first(actor_text, speech_now, project_manager.project_narrator() or "")
            if kept is None:
                messagebox.showinfo("场扩展", "这个项目还没有讲员。请先在上面选定讲员。", parent=self.root)
                return
            actor_text, speech_now = kept
            if both:
                fields = self._narrator_enrich_both_fields(
                    prev_scene, next_scene, actor_text, speech_now, scene.get("visual") or "")
            else:
                fields = self._narrator_enrich_fields(other, toward_prev, actor_text, speech_now, scene.get("visual") or "")
        elif both:
            fields = self._people_enrich_both_fields(
                prev_scene, next_scene, actor_text, speech_now, scene.get("visual") or "")
        else:
            fields = self._people_enrich_fields(other, toward_prev, actor_text, speech_now, scene.get("visual") or "")
        if not fields:
            return
        if who == "narrator":
            scene["actor"] = actor_text
        # t452u: 新加在说话前面的单独动作自己成一段（<1>(动作)<1>说话），原来的段不动
        scene["speak_action"] = ensure_scene_edge_actions(
            separate_leading_actions(fields["speak_action"], speech_now))
        scene.pop("speaking", None)
        self.workflow.save_scenes_to_json()
        self.refresh_gui_scenes()
        if both:
            note = "已在这一场讲话前后加上承接。"
        elif toward_prev:
            note = "已在这一场讲话前面加上承接上一场的话。"
        else:
            note = "已在这一场讲话后面加上过渡到下一场的话。"
        show_auto_close_popup(self.root, "场扩展", note)

    def _visual_touch_rule(self, toward_prev: bool) -> str:
        if toward_prev:
            where = "开头要留着刚从上一场过来的痕迹，用上一场画面里的地点、光线或刚做完的动作接上，再落到这一场。"
        else:
            where = "结尾的姿态和视线要朝向下一场画面里的地点和事情，让人能顺着走过去。"
        return (
            "visual 是这一场的画面。只在原来的画面上略改，地点、人物、时间不要换，不要重写整场。"
            "镜头构图、道具和光线保持这一场原来的，不要把旁边那场的布景搬过来。"
            + where
            + "改动要小，但必须能看出和旁边那场是接上的。返回完整的 visual，不是只写改了的那一句。"
        )

    def _bridge_rule(self, toward_prev: bool) -> str:
        if toward_prev:
            return (
                "新加的话必须是过渡，不能换个话题突然起头。"
                "先用上一场画面里或上一场刚说过的事里的一个具体细节把观众接住"
                "（地点、刚发生的动作、刚说完的那件事，点到即可，不要把上一场整段重讲），"
                "再落到当前这场的画面和即将发生的事。"
                "上一场和这一场的地点、时间或人物若变了，要用这句话把变化说顺，不能跳过去。"
                "不要复述当前这场已有的对白，也不要把那些话抢先说完，更不要把这一场的结局说破。"
            )
        return (
            "新加的话必须是过渡，不能把这一场说完就突然停住。"
            "先收住当前这场刚说完的事，再用下一场画面里或下一场将要发生的事里的一个具体细节留下由头"
            "（地点、将要做的动作、将要遇见的人，点到即可）。"
            "不要把下一场的对白提前说完，也不要把下一场的结局说破，不要复述当前这场已经说过的原话。"
        )

    def _narrator_enrich_fields(self, other, toward_prev: bool, actor_text: str, speech_now: str, visual: str):
        """在现有讲话前面或后面加讲员的话。原来的话留下。"""
        place = "加在这一场讲话的最前面，承接上一场" if toward_prev else "加在这一场讲话的最后面，过渡到下一场"
        system = (
            "你是讲员。不另加一场，画面和人物都不要改，只新写要加进这一场的旁白。"
            "原来的话一句都不要改、不要删。用给出的文字同一种语言。\n"
            "承接上一场：以上一场为主，把上一场的事情接着讲完整，再落到这一场。不是只加一行动作。\n"
            "承接下一场：以这一场为核心，先把这一场说开，再写清楚怎样转到下一场。\n"
            "不要写 <N>，不要写人物标签，不要解释，不要返回 visual。\n"
            + _SPEAK_FORMAT_RULE + "\n" + _SECTION_RULE + "\n"
            + self._bridge_rule(toward_prev) + "\n"
            "没有旁边那场时，只按这一场写很短的引入或收束。\n"
            "只返回 JSON：{\"line\": \"旁白原文\"}。"
        )
        current = {"visual": visual, "speak_action": speech_now, "actor": actor_text}
        if toward_prev:
            sides = (
                "下面是上一场的全部画面和讲话。新加的旁白必须用到这里面的具体内容来过渡，不能当没看见。\n"
                f"{self._scene_side_block(other, '上一场')}\n\n"
                "下面是当前这场。新加的旁白放在它的讲话前面，不要改写这些已有的话。\n"
                f"{self._scene_side_block(current, '当前这场')}"
            )
        else:
            sides = (
                "下面是当前这场。新加的旁白放在它的讲话后面，不要改写这些已有的话。\n"
                f"{self._scene_side_block(current, '当前这场')}\n\n"
                "下面是下一场的全部画面和讲话。新加的旁白必须用到这里面的具体内容留一个由头，不能当没看见。\n"
                f"{self._scene_side_block(other, '下一场')}"
            )
        parsed = self._ask_strata_json(system, f"位置：{place}。\n\n{sides}")
        if not parsed:
            return None
        line = clean_speak_action(parsed.get("line") or parsed.get("text") or "")
        line = _SPEAK_MARK_RE.sub("", line).strip()
        if not line:
            messagebox.showinfo("场扩展", "这次没有得到要加的旁白，这一场没有改。", parent=self.root)
            return None
        block = f"<1> {line}"
        speak = (block + "\n" + speech_now).strip() if toward_prev and speech_now else (
            (speech_now + "\n" + block).strip() if speech_now else block
        )
        return {"speak_action": speak}

    def _people_enrich_fields(self, other, toward_prev: bool, actor_text: str, speech_now: str, visual: str):
        """用这一场已有的人改讲话。画面和人物不动。承接上一场以上一场为主，承接下一场以本场为核心。"""
        place = "加在这一场讲话的最前面，以上一场为主" if toward_prev else "以这一场为核心，再转到下一场"
        lead = (
            "以上一场为主：新写的话要把上一场的事情和关系接着讲完整，放在这一场原来的话前面，再承接到这一场。"
            "不是只加一行圆括号。"
            if toward_prev else
            "以这一场为核心：原来的话留着，可以顺着写开，然后再写清楚怎样转到下一场。下一场是去向，不是主体。"
        )
        system = (
            "不另加一场。画面 visual 不改，人物不换，只改 speak_action。原来的话一句都不要删、不要改写。"
            "文字用原来的语言。\n"
            + lead + "\n"
            + self._bridge_rule(toward_prev) + "\n"
            "没有旁边那场时，只按这一场写很短的引入或收束。\n"
            + _SPEAK_FORMAT_RULE + "\n" + _SECTION_RULE + "\n"
            "新的几行放在 added，不要把原来的讲话抄进 added。"
            "要在原来两句中间插入动作时，返回完整的 speak_action，原来的讲话文字必须原样留在里面。\n"
            "<N> 的 N 是下面人物名单的第 N 位，从 1 数。名单里以 H 开头的讲员如果在第一位，就是 <1>。\n"
            "不要新造名单里没有的人。不要返回 actor，不要返回 visual。\n"
            "只输出一个 JSON 对象，字段是 added、speak_action。不要解释。"
        )
        current = {"visual": visual, "speak_action": speech_now, "actor": actor_text}
        if toward_prev:
            sides = (
                "下面是上一场的全部画面和讲话。新加的话必须用到这里面的具体内容来过渡，不能当没看见。\n"
                f"{self._scene_side_block(other, '上一场')}\n\n"
                "下面是当前这场。新加的话放在它的讲话前面，不要改写这些已有的话。\n"
                f"{self._scene_side_block(current, '当前这场')}"
            )
        else:
            sides = (
                "下面是当前这场。新加的话放在它的讲话后面，不要改写这些已有的话。\n"
                f"{self._scene_side_block(current, '当前这场')}\n\n"
                "下面是下一场的全部画面和讲话。新加的话必须用到这里面的具体内容留一个由头，不能当没看见。\n"
                f"{self._scene_side_block(other, '下一场')}"
            )
        user = (
            f"位置：{place}。\n\n"
            f"当前这场的人物（<N> 按这个顺序，不要改）：\n{actor_text or '（没有人物）'}\n\n"
            f"{sides}"
        )
        parsed = self._ask_strata_json(system, user)
        if not parsed:
            return None
        added = clean_speak_action(parsed.get("added") or "")
        whole = clean_speak_action(parsed.get("speak_action") or "")
        kept = spoken_flat(speech_now)
        if whole and (not kept or kept in spoken_flat(whole)):
            speak = whole
        elif added:
            speak = (added + "\n" + speech_now).strip() if toward_prev and speech_now else (
                (speech_now + "\n" + added).strip() if speech_now else added
            )
        else:
            messagebox.showinfo("场扩展", "这次没有得到要加的讲话，这一场没有改。", parent=self.root)
            return None
        return {"speak_action": speak}

    def _host_line(self, line: str) -> str:
        line = clean_speak_action(line)
        line = _SPEAK_MARK_RE.sub("", line).strip()
        return f"<1> {line}" if line else ""

    def _join_ends(self, speech_now: str, front: str, back: str) -> str:
        return "\n".join(part for part in ((front or "").strip(), (speech_now or "").strip(), (back or "").strip()) if part)

    def _narrator_enrich_both_fields(self, prev_scene, next_scene, actor_text: str, speech_now: str, visual: str):
        """讲话最前面承接上一场，最后面过渡到下一场。每一边都可以只是一行圆括号动作。"""
        system = (
            "你是讲员。不另加一场，画面和人物都不要改。原来的话一句都不要改、不要删。"
            "只新写两段旁白，而且两边都要写完整，不是只加一行圆括号。"
            "front 放在最前面，把从上一场接过来的内容讲完整；back 放在最后面，把转到下一场的转机讲完整。"
            "用给出的文字同一种语言。不要写 <N>，不要写人物标签，不要解释，不要返回 visual。\n"
            + _SPEAK_FORMAT_RULE + "\n" + _SECTION_RULE + "\n"
            + self._bridge_rule(True) + "\n"
            + self._bridge_rule(False) + "\n"
            "没有上一场时，front 只按这一场写很短的引入。没有下一场时，back 只按这一场写很短的收束。\n"
            "只返回 JSON：{\"front\": \"前面的旁白\", \"back\": \"后面的旁白\"}。"
        )
        current = {"visual": visual, "speak_action": speech_now, "actor": actor_text}
        user = (
            "位置：这一场讲话的最前面和最后面都要加。原来的话留在中间。\n\n"
            "下面是上一场。front 必须用到这里面的具体内容，没有这场就只写引入。\n"
            f"{self._scene_side_block(prev_scene, '上一场')}\n\n"
            "下面是当前这场。不要改写这些已有的话。\n"
            f"{self._scene_side_block(current, '当前这场')}\n\n"
            "下面是下一场。back 必须用到这里面的具体内容留一个由头，没有这场就只写收束。\n"
            f"{self._scene_side_block(next_scene, '下一场')}"
        )
        parsed = self._ask_strata_json(system, user)
        if not parsed:
            return None
        front = self._host_line(parsed.get("front") or parsed.get("line_front") or "")
        back = self._host_line(parsed.get("back") or parsed.get("line_back") or "")
        if not front and not back:
            messagebox.showinfo("场扩展", "这次没有得到前后要加的旁白，这一场没有改。", parent=self.root)
            return None
        return {"speak_action": self._join_ends(speech_now, front, back)}

    def _people_enrich_both_fields(self, prev_scene, next_scene, actor_text: str, speech_now: str, visual: str):
        """不另加一场。画面和人物不动。讲话两头都要写完整：开头接上一场，结尾转下一场。"""
        system = (
            "不另加一场。画面 visual 不改，人物不换，只改 speak_action。原来的话一句都不要删、不要改写。"
            "文字用原来的语言。这一次两边都要写完整，不是只在两头加一行圆括号。\n"
            "front 放在最前面，把从上一场接过来的内容写完整。back 放在最后面，把转到下一场的转机写完整。\n"
            + self._bridge_rule(True) + "\n"
            + self._bridge_rule(False) + "\n"
            "没有上一场时，前面只按这一场写很短的引入。没有下一场时，后面只按这一场写很短的收束。\n"
            + _SPEAK_FORMAT_RULE + "\n" + _SECTION_RULE + "\n"
            "前面的新行放在 front，后面的新行放在 back，不要把原来的讲话抄进去。"
            "要在原来两句中间也插入动作时，再返回完整的 speak_action，原来的讲话文字必须原样留在里面。\n"
            "<N> 的 N 是下面人物名单的第 N 位，从 1 数。名单里以 H 开头的讲员如果在第一位，就是 <1>。\n"
            "不要新造名单里没有的人。不要返回 actor，不要返回 visual。\n"
            "只输出一个 JSON 对象，字段是 front、back、speak_action。不要解释。"
        )
        current = {"visual": visual, "speak_action": speech_now, "actor": actor_text}
        user = (
            "位置：这一场讲话的最前面和最后面都要加。\n\n"
            f"当前这场的人物（<N> 按这个顺序，不要改）：\n{actor_text or '（没有人物）'}\n\n"
            f"{self._scene_side_block(prev_scene, '上一场')}\n\n"
            f"{self._scene_side_block(current, '当前这场')}\n\n"
            f"{self._scene_side_block(next_scene, '下一场')}"
        )
        parsed = self._ask_strata_json(system, user)
        if not parsed:
            return None
        front = clean_speak_action(parsed.get("front") or parsed.get("added_front") or "")
        back = clean_speak_action(parsed.get("back") or parsed.get("added_back") or "")
        whole = clean_speak_action(parsed.get("speak_action") or "")
        kept = spoken_flat(speech_now)
        if whole and (not kept or kept in spoken_flat(whole)):
            speak = whole
        elif front or back:
            speak = self._join_ends(speech_now, front, back)
        else:
            messagebox.showinfo("场扩展", "这次没有得到前后要加的讲话，这一场没有改。", parent=self.root)
            return None
        return {"speak_action": speak}

    def _ask_strata_vision_json(self, system: str, user: str, image_paths: list) -> dict:
        """本机 Strata 看一张或两张图，返回 JSON。失败不打开手动窗口。"""
        from utility.material_image_matcher import _json_obj
        from utility.prompt_polish import _clean, _image_data_url, _strata_client

        paths = [p for p in image_paths if isinstance(p, str) and p and os.path.isfile(p)]
        if not paths:
            messagebox.showinfo("场扩展", "没有可看的图，这一场没有改。", parent=self.root)
            return {}
        api = llm_api.LLMApi(llm_api.STRATA)
        api.manual_fallback = False
        content = [{"type": "text", "text": user}]
        for path in paths[:2]:
            content.append({"type": "image_url", "image_url": {"url": _image_data_url(path, 1280)}})
        try:
            self.root.config(cursor="watch")
            self.root.update_idletasks()
            req = api._strata_request(llm_api.STRATA, [
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ])
            resp = _strata_client(llm_api.STRATA_SCENE_TIMEOUT_S).chat.completions.create(**req)
            raw = _clean(resp.choices[0].message.content if resp and resp.choices else "")
            parsed = _json_obj(raw)
        except Exception as exc:
            messagebox.showerror("场扩展", f"本机模型看图没有返回：{exc}", parent=self.root)
            return {}
        finally:
            try:
                self.root.config(cursor="")
            except tk.TclError:
                pass
        return parsed if isinstance(parsed, dict) else {}

    def _actor_identity_unchanged(self, old: str, new: str) -> bool:
        """人物括号可以改。名字、身份和顺序必须还是原来那些人。"""
        def bases(text: str):
            found = []
            for row in project_manager.actor_entries(text or ""):
                body = row.get("body") or ""
                if project_manager.actor_is_absent(body):
                    continue
                base, _motion = project_manager.split_actor_motion(body)
                found.append((row.get("role"), base.strip()))
            return found

        old_bases = bases(old)
        return bool(old_bases) and old_bases == bases(new)

    def _process_story_from_here(self, place: str, who: str) -> None:
        """从这一场到本集最后一场，按同一个选项加工。

        另加一场只针对点下去时已经在的那些场。新插进去的场不在这份名单里，不会再被拿去加一场。
        """
        global show_auto_close_popup
        self.update_current_scene()
        scene = self.workflow.get_scene_by_index(self.current_scene_index)
        if not isinstance(scene, dict):
            return
        story = [s for s in (self.workflow.scenes_in_story(scene) or []) if isinstance(s, dict)]
        start = next((i for i, item in enumerate(story) if item is scene), None)
        originals = story[start:] if start is not None else [scene]
        if not originals:
            return
        adding = place in ("before", "after", "bridge_prev", "bridge_next")
        note = f"从这一场到本集最后一场，共 {len(originals)} 场，按刚才的选项加工，直接写回。"
        if adding:
            note += "只给这些原有的场各加一场，新加出来的场不再加。"
        note += "继续？"
        if not messagebox.askyesno("加工本集", note, parent=self.root):
            return
        win = tk.Toplevel(self.root)
        win.title(f"加工本集 · {len(originals)} 场")
        win.transient(self.root)
        var = tk.StringVar(value="准备 …")
        ttk.Label(win, textvariable=var, wraplength=420, padding=12).pack(fill=tk.BOTH)
        stop = {"flag": False}
        ttk.Button(win, text="停止（做完这一场后）", command=lambda: stop.update(flag=True)).pack(pady=(0, 10))
        state = {"i": 0, "ok": 0, "fail": []}

        def step() -> None:
            if stop["flag"] or state["i"] >= len(originals):
                try:
                    win.destroy()
                except tk.TclError:
                    pass
                note = f"加工本集完成：{state['ok']}/{len(originals)} 场已写回。"
                if stop["flag"] and state["i"] < len(originals):
                    note += f"\n其余 {len(originals) - state['i']} 场已停止。"
                if state["fail"]:
                    note += "\n\n没处理：\n" + "\n".join(state["fail"][:20])
                messagebox.showinfo("加工本集", note, parent=self.root)
                self.refresh_gui_scenes()
                return
            scene_obj = originals[state["i"]]
            index = self._scene_index_of(scene_obj)
            k = state["i"] + 1
            var.set(f"加工第 {k}/{len(originals)} 场 …")
            win.update_idletasks()
            saved_info, saved_err, saved_popup = messagebox.showinfo, messagebox.showerror, show_auto_close_popup
            notes = []
            done = {"ok": False}

            def _quiet(*args, **_kwargs):
                if len(args) >= 2:
                    notes.append(str(args[1]))

            def _popup(*_args, **_kwargs):
                done["ok"] = True

            messagebox.showinfo = _quiet
            messagebox.showerror = _quiet
            globals()["show_auto_close_popup"] = _popup
            try:
                if index is None:
                    notes.append("这场已经不在名单里")
                elif place in ("before", "after"):
                    self._insert_transition_scene(place == "before", who, index=index)
                elif place in ("bridge_prev", "bridge_next"):
                    self._insert_bridge_scene(place == "bridge_prev", who, index=index)
                elif place in ("here_prev", "here_next", "here_both"):
                    self._enrich_current_scene(place, who, index=index)
                else:
                    first, last = self._scene_still_paths(scene_obj)
                    self._refine_current_scene(place, first, last, index=index)
                if done["ok"]:
                    state["ok"] += 1
                else:
                    state["fail"].append(f"第 {k} 场：" + (notes[-1] if notes else "没有改"))
            except Exception as exc:
                state["fail"].append(f"第 {k} 场：{exc}")
            finally:
                messagebox.showinfo = saved_info
                messagebox.showerror = saved_err
                globals()["show_auto_close_popup"] = saved_popup
            state["i"] += 1
            self.root.after(50, step)

        self.root.after(50, step)

    def _refine_current_scene(self, place: str, first_path: str, last_path: str, *, index: int | None = None) -> None:
        """把讲话和动作写细，并相应调整人物括号和画面。可按首帧或首尾帧。"""
        if index is None:
            self.update_current_scene()
            index = self.current_scene_index
        scenes = self.workflow.scenes or []
        scene = scenes[index] if 0 <= index < len(scenes) else None
        if not isinstance(scene, dict):
            return
        visual = str(scene.get("visual") or "").strip()
        speech_now = str(scene.get("speak_action") or "").strip()
        actor_text = str(scene.get("actor") or "").strip()
        if not visual and not speech_now:
            messagebox.showinfo("场扩展", "这一场没有画面描述，也没有讲话，写不细。", parent=self.root)
            return
        if place == "refine_first" and not first_path:
            messagebox.showinfo("场扩展", "这一场没有首帧，不能看图细化。", parent=self.root)
            return
        if place == "refine_ends" and not (first_path and last_path):
            messagebox.showinfo("场扩展", "这一场缺首帧或尾帧，不能按首尾帧细化。", parent=self.root)
            return
        if place == "refine_ends":
            images = [first_path, last_path]
            task = (
                "你先看两张图。第一张是首帧，第二张是尾帧。\n"
                "先分清两张图差在哪：首帧里人还在做什么、东西还立着没有；尾帧里人已经变成什么样、东西已经倒了没有。\n"
                "现有讲话常常一上来就是尾帧的结果。首帧若还没到那个结果，缺的那段必须补在现有讲话的前面。"
                "补在最前面的第一段仍只能是一句短语的纯动作加方括号，不能一上来就说话。"
                "补上的是首帧里正在做的事，和做事时的正常对话，不是一来就跌倒、东西一来就翻。"
                "例如首帧人还站着干活、锅还没倒，尾帧人已经跌倒、锅已经翻了，现有文字却一上来就是跌倒和锅翻了，"
                "就要在前面补上站着干活时的动作和当时的对话，然后再接到原来的事，一步步发展到尾帧。\n"
                "原来的事情留着，句子可以改得更顺。人物括号里的表情、姿态、神情，以及画面里的背景和状态，都要跟着这两张图改："
                "不要只写成尾帧已经跌倒的样子。\n"
                "只补两张图之间真正缺的过程，不要另编图里没有的情节，也不要换人。\n"
            )
        elif place == "refine_first":
            images = [first_path]
            task = (
                "这张图是首帧。说话、动作、人物括号里的表情姿态神情、画面，都要和这张图贴切。\n"
                "第一段只能是一句短语的纯动作加方括号，写图里此刻这个人正在做的一个很短的动作，这一段不说话。"
                "图里还没发生的结果不要写在第一段。说出来的话从第二段才开始。事情的先后留着，句子可以改得更顺。"
                "不要写成图里没有的场面。\n"
            )
        else:
            images = []
            task = (
                "不看图。主要把说话和动作写得更丰富、更细、更顺。\n"
                "事情的先后留着。人物括号里的表情、姿态、神情，以及画面，跟着做相应的调整，不必写得很细。\n"
            )
        system = (
            "先定两头。speak_action 的第一段只能是一句短语的纯动作加方括号，没有说出来的字。"
            "最后一段是纯动作加方括号，可以比开头长。说出来的话放在这两段中间。\n"
            + task
            + "三处一起改，主要是 speak_action。\n"
            + REFINE_SPEECH_RULE  # t466u: 改写得更细腻、每句配表情、在场没话的人加话
            + (IMAGE_TEXT_RULE if images else "")
            + "句子改得更口语、更顺、更好上口。可以补上缺的对话和动作。\n"
            "每个人物名字后面的括号是这一场的状态：表情、姿态、神情。跟着这一场改，不要换人，不要改名字和身份。"
            "返回完整 actor，顺序不变。\n"
            "visual 跟着动作和场面改：背景、光线、人和东西的状态要和讲话动作一致。返回完整 visual。\n"
            + ("有图时以图为准。图里的正文优先改 speak_action，visual 只跟着略改。\n" if images else "没有图，人物状态和画面只做相应的调整，不要写成只有看图才能确定的细节。\n")
            + _REFINE_FORMAT_RULE + "\n" + _SECTION_RULE + "\n"  # t466u
            + "<N> 仍是人物名单里的第 N 位，从 1 数。不要新造名单里没有的人。\n"
            "只返回 JSON：{\"speak_action\": \"更顺、更细的讲话和动作\", \"actor\": \"括号已改的完整人物\", \"visual\": \"已调整的完整画面\"}。"
        )
        current = {"visual": visual, "speak_action": speech_now, "actor": actor_text}
        prev_scene = scenes[index - 1] if index > 0 else None
        next_scene = scenes[index + 1] if index + 1 < len(scenes) else None
        lead = ""
        if place == "refine_ends":
            lead = "两张图在这段文字后面。先读图里面的字，分清是情节正文还是只有标题，再看首帧和尾帧差在哪。缺的前半段补在现有讲话前面。\n\n"
        elif place == "refine_first":
            lead = "图在这段文字后面，是这一场的首帧。先读图里面的字：是情节就按那些字重写讲话，只是标题就少改。开头的动作和人物神情要和这张图一致。\n\n"
        neighbor = ""
        if isinstance(prev_scene, dict):
            neighbor += "下面是上一场，帮助这一场往前接。不要把上一场整段重讲。\n" + self._scene_side_block(prev_scene, "上一场") + "\n\n"
        if isinstance(next_scene, dict):
            neighbor += "下面是下一场，帮助这一场往后接。不要把下一场的结局说破。\n" + self._scene_side_block(next_scene, "下一场") + "\n\n"
        user = (
            lead
            + neighbor
            + f"当前这场的人物（括号是这一场的状态，可改；名字和顺序不要改）：\n{actor_text or '（没有人物）'}\n\n"
            + "谁来说（按这一场的人物名单）：\n" + refine_cast_rules(actor_text, speech_now) + "\n"  # t466u
            + self._scene_side_block(current, "当前这场")
        )
        if images:
            parsed = self._ask_strata_vision_json(system, user, images)
        else:
            parsed = self._ask_strata_json(system, user)
        if not parsed:
            return
        new_visual = str(parsed.get("visual") or "").strip()
        new_speech = clean_speak_action(parsed.get("speak_action") or "")
        new_actor = str(parsed.get("actor") or "").strip()
        changed = False
        if new_speech and new_speech != clean_speak_action(speech_now):
            scene["speak_action"] = ensure_scene_edge_actions(
                separate_leading_actions(new_speech, speech_now))  # t452u
            scene.pop("speaking", None)
            scene.pop("speaking_timing", None)
            changed = True
        if new_visual and new_visual != visual:
            scene["visual"] = new_visual
            changed = True
        if new_actor and new_actor != actor_text and self._actor_identity_unchanged(actor_text, new_actor):
            scene["actor"] = new_actor
            scene.pop("speaking_timing", None)
            changed = True
        if not changed:
            messagebox.showinfo("场扩展", "这次没有把讲话、人物或画面写细，这一场没有改。", parent=self.root)
            return
        self.workflow.save_scenes_to_json()
        self.refresh_gui_scenes()
        note = {
            "refine_first": "已按首帧加工这一场。",
            "refine_ends": "已按首尾帧加工这一场。",
        }.get(place, "已加工这一场。")
        show_auto_close_popup(self.root, "场扩展", note)

    def _on_scene_insert_silence_marker(self, event=None):
        """讲话/旁白框按 Insert：弹出静音时长菜单，在光标处插入 <0.5> 等标记。"""
        w = getattr(event, "widget", None)
        if w is None:
            return "break"

        silence_choices = (
            ("<0.5>", "0.5 秒"),
            ("<0.75>", "0.75 秒"),
            ("<1.0>", "1.0 秒"),
            ("<1.25>", "1.25 秒"),
            ("<1.5>", "1.5 秒"),
        )

        def _insert(marker: str):
            w.insert(tk.INSERT, marker)
            w.focus_set()

        menu = tk.Menu(w, tearoff=0)
        for marker, label in silence_choices:
            menu.add_command(label=label, command=lambda m=marker: _insert(m))

        try:
            bbox = w.bbox(tk.INSERT)
            if bbox:
                x, y, _, h = bbox
                menu.tk_popup(int(w.winfo_rootx() + x), int(w.winfo_rooty() + y + h))
            else:
                menu.tk_popup(int(w.winfo_rootx() + 8), int(w.winfo_rooty() + 8))
        finally:
            try:
                menu.grab_release()
            except tk.TclError:
                pass
        return "break"

    def _swap_with_neighbor(self, delta: int) -> None:
        """和上一场或下一场对调位置。两边的内容整场换过去。"""
        if not self.workflow or not self.workflow.scenes:
            messagebox.showinfo("场变换", "没有场景。", parent=self.root)
            return
        self.update_current_scene()
        other = self.current_scene_index + delta
        if other < 0 or other >= len(self.workflow.scenes):
            messagebox.showinfo(
                "场变换",
                "没有上一场。" if delta < 0 else "没有下一场。",
                parent=self.root,
            )
            return
        if not self.workflow.swap_scene(self.current_scene_index, other):
            messagebox.showinfo("场变换", "这两场没有交换。", parent=self.root)
            return
        self.refresh_gui_scenes()
        show_auto_close_popup(
            self.root,
            "场变换",
            "已与上一场交换。" if delta < 0 else "已与下一场交换。",
        )

    def _apply_scene_import_item(self, scene: dict, raw_item: dict) -> int:
        """将单个 import 元素合并到场景：同名字段覆盖；``speaker`` 映射为 ``actor``。"""
        if not isinstance(scene, dict) or not isinstance(raw_item, dict):
            return 0
        item = copy.deepcopy(raw_item)
        project_manager.normalize_scene_content_item_for_workflow(item)

        applied = 0
        if "speaker" in item:
            sp = item.pop("speaker")
            if sp is not None and (sp != "" or "actor" in scene):
                scene["actor"] = sp
                applied += 1

        for key, val in item.items():
            if key in self._SCENE_IMPORT_SKIP_KEYS:
                continue
            if key in scene or key in self._SCENE_IMPORT_ALWAYS_KEYS:
                scene[key] = val
                applied += 1
        return applied

    # t465u: 「场变换」窗口的分组。左栏：变换、合并；右栏：增删、排序、拆分（拆分比较特别，放最后）。
    # t466u: 「场景变换」（按现在的人物重写本场讲话）已去掉，它的规则并进了场扩展的「细化本场」。
    # 左栏：合并、增删；右栏：排序、拆分。
    SCENE_OPS_LEFT = [
        (
            "场景合并",
            "「话合成一段」让模型把几场的话改写成一段对话，只写回这一场；后面那几场原样留着，画面和声音都不动。"
            "「整场合并」直接把两场的文字、画面和声音接成一场，不经模型，可按 ⏱ 恢复。",
            [
                ("t2", "话合成一段：本场 + 下一场"),
                ("t3", "话合成一段：本场 + 后两场"),
                ("merge_next", "整场合并：与下一场"),
                ("merge_prev", "整场合并：与上一场"),
            ],
        ),
        (
            "场景增删",
            "克隆本场：整场复制一份插在后面，媒体另存。删除前会再问一次。",
            [
                ("clone", "克隆本场"),
                ("delete", "删除本场"),
            ],
        ),
    ]
    SCENE_OPS_RIGHT = [
        (
            "场景排序",
            "和相邻的一场整场对调位置。",
            [
                ("swap_next", "与下一场交换"),
                ("swap_prev", "与上一场交换"),
            ],
        ),
        (
            "场景拆分",
            "文字拆分只改说法，每场复制原来的整段。音频转录先对齐、补标点，再按生成场景时最短和最长的 60% 收成一场一场，并切开画面和声音。",
            [
                ("s_content", "按文字内容拆分，媒体照原样复制"),
                ("s_audio", "音频转录拆分，按语句切开画面和声音"),
            ],
        ),
    ]

    def _ask_scene_transform_or_split(self) -> None:
        """t466u: 场变换窗口，两栏。左栏：场景合并、场景增删；右栏：场景排序、场景拆分。点一项就执行。"""
        dlg = tk.Toplevel(self.root)
        dlg.title("场变换")  # t465u（原「场变换 / 拆分」，并入了场景分合）
        dlg.transient(self.root)
        dlg.resizable(False, False)
        dlg.withdraw()
        holder = {"value": None}
        frame = ttk.Frame(dlg, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)

        def pick(value: str) -> None:
            holder["value"] = value
            dlg.destroy()

        def text_width(text: str) -> int:
            return sum(2 if ord(ch) > 127 else 1 for ch in text) + 2

        columns = [self.SCENE_OPS_LEFT, self.SCENE_OPS_RIGHT]
        width = max(
            [text_width(label) for col in columns for _t, _h, items in col for _v, label in items]
            + [text_width("取消"), 12]
        )
        for c, col in enumerate(columns):
            box = ttk.Frame(frame)
            box.grid(row=0, column=c, sticky=tk.NW, padx=(0, 16) if c == 0 else (0, 0))
            for i, (head, hint, items) in enumerate(col):
                if i:
                    ttk.Frame(box, height=12).pack(fill=tk.X)
                ttk.Label(box, text=head, font=("Arial", 10, "bold")).pack(anchor=tk.W, pady=(0, 2))
                ttk.Label(box, text=hint, wraplength=300, justify=tk.LEFT).pack(anchor=tk.W, pady=(0, 4))
                for value, label in items:
                    ttk.Button(box, text=label, width=width, command=lambda v=value: pick(v)).pack(
                        fill=tk.X, pady=2
                    )
        ttk.Button(frame, text="取消", width=width, command=dlg.destroy).grid(
            row=1, column=0, columnspan=2, pady=(12, 0)
        )
        self._place_popup_near(dlg, self._scene_speech_btn, below=False)
        dlg.grab_set()
        dlg.wait_window()
        picked = holder["value"]
        if picked in ("delete", "clone", "merge_next", "merge_prev", "swap_next", "swap_prev"):
            self._run_scene_structure(picked)
        elif picked in ("t2", "t3"):
            self.apply_scene_speech_transform(int(picked[1]))
        elif picked == "s_content":
            self.split_scene_content_by_llm()
        elif picked == "s_audio":
            self.split_scene_by_transcription()

    def apply_scene_speech_transform(self, span: int = 2) -> None:
        """「话合成一段」：把后面连续一两场（span 为 2 或 3）的话并进这一场。
        t466u: 只改这一场的 span=1 已去掉（并进了场扩展的细化本场）。"""
        span = 3 if span >= 3 else 2
        title = f"话合成一段（{span}场）"
        if not self.workflow.get_scene_by_index(self.current_scene_index):
            messagebox.showwarning(title, "没有当前场景", parent=self.root)
            return
        scene = self.update_current_scene()
        index = self.current_scene_index
        later = [self.workflow.get_scene_by_index(index + step) for step in range(1, span + 1)]
        if not later[0]:
            messagebox.showwarning(title, "后面没有下一场。", parent=self.root)
            return
        if span >= 3 and not later[1]:
            messagebox.showwarning(title, "后面不够两场。", parent=self.root)
            return
        built = config_prompt.build_scene_speech_transform_prompt(
            scene,
            self.workflow.get_previous_scene(index),
            later[0] if later else None,
            span=span,
            later=later,
        )
        if not built:
            messagebox.showwarning(
                title,
                "这一场没有可说话的人。不出现的人不算。",
                parent=self.root,
            )
            return
        _label, text = built
        try:
            parsed = self.llm_api_manual.generate_json(text, "按要求重写，只返回 JSON 对象。", expect_list=False)
        except Exception as exc:
            messagebox.showerror(title, f"变换失败: {exc}", parent=self.root)
            return
        if isinstance(parsed, list):
            parsed = parsed[0] if parsed and isinstance(parsed[0], dict) else None
        if not isinstance(parsed, dict):
            messagebox.showinfo(title, "没有拿到可写回的内容，这一场保持原样。", parent=self.root)
            return
        fields = {
            key: parsed[key]
            for key in ("speaking", "voiceover")
            if key in parsed and parsed[key] is not None
        }
        scene = self.workflow.get_scene_by_index(index)
        if not scene or not fields:
            messagebox.showinfo(title, "没有拿到可写回的内容，这一场保持原样。", parent=self.root)
            return
        n = self._apply_scene_import_item(scene, fields)
        if not n:
            messagebox.showinfo(title, "没有拿到可写回的内容，这一场保持原样。", parent=self.root)
            return
        self.workflow.save_scenes_to_json()
        self.refresh_gui_scenes()
        show_auto_close_popup(self.root, title, "已写回这一场的讲话和旁白")

    def split_scene_content_by_llm(self) -> None:
        title = "场景拆分"
        if not self.workflow.get_scene_by_index(self.current_scene_index):
            messagebox.showwarning(title, "没有当前场景", parent=self.root)
            return
        scene = self.update_current_scene()
        index = self.current_scene_index
        cfg = project_manager.PROJECT_CONFIG or {}
        override = cfg.get("channel_prompt") if isinstance(cfg.get("channel_prompt"), dict) else None
        _label, text = config_prompt.build_split_scene_prompt(
            scene,
            self.workflow.channel,
            override,
            self.workflow.get_previous_scene(index),
            self.workflow.get_next_scene(index),
        )
        try:
            raw = llm_api.LLMApi(llm_api.MODEL_MANUAL).generate_json(text, "按要求拆开，只返回 JSON 数组。", expect_list=True)
        except Exception as exc:
            messagebox.showerror(title, f"拆分失败: {exc}", parent=self.root)
            return
        items = [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []
        if len(items) < 2:
            messagebox.showinfo(title, "没有拆成多场，这一场保持原样。", parent=self.root)
            return
        self._replace_scene_with_cloned_splits(items)

    def _replace_scene_with_cloned_splits(self, items: list) -> None:
        """用多场文字替换当前这一场。每场复制原来的整段画面和声音，不按时间切开。"""
        title = "场景拆分"
        scene = self.workflow.get_scene_by_index(self.current_scene_index)
        if not scene or len(items) < 2:
            return
        index = self.current_scene_index
        sources = {
            "clip": get_file_path(scene, "clip"),
            "clip_audio": get_file_path(scene, "clip_audio"),
            "clip_image": get_file_path(scene, "clip_image"),
            "clip_image_last": get_file_path(scene, "clip_image_last"),
        }
        used_ids = {int(s.get("id") or 0) for s in (self.workflow.scenes or []) if isinstance(s, dict)}
        next_id = max(used_ids or {0})
        base_id = int(scene.get("id") or 0)
        new_scenes = []
        for i, item in enumerate(items):
            project_manager.normalize_scene_content_item_for_workflow(item)
            piece = copy.deepcopy(scene)
            if i == 0:
                piece["id"] = base_id
            else:
                next_id += 1
                while next_id in used_ids:
                    next_id += 1
                used_ids.add(next_id)
                piece["id"] = next_id
                for field, src in sources.items():
                    if not src:
                        continue
                    postfix = os.path.splitext(src)[1] or ".mp4"
                    refresh_scene_media(piece, field, postfix, src, True)
            for key in ("speaking", "voiceover", "visual", "actor", "caption"):
                if key in item and item.get(key) is not None:
                    piece[key] = item.get(key)
            for key in ("speaking_start", "speaking_end", "voiceover_start", "voiceover_end", "speaking_timing"):
                piece.pop(key, None)
            piece["clip_status"] = "ORIG"
            new_scenes.append(piece)
        pool = list(self.workflow.scenes or [])
        for piece_i, piece in enumerate(new_scenes):
            if piece_i == 0:
                continue
            from utility.actor_version import retarget_scene_versions
            import config as _cfg

            try:
                avatar_dir = _cfg.get_project_avatar_path(self.workflow.pid)
            except Exception:
                avatar_dir = ""
            retarget_scene_versions(
                pool, piece, copy_from=scene, avatar_dir=avatar_dir,
                style=project_manager.current_visual_style(),
            )
            pool.append(piece)
        self.workflow.replace_scene_with_others(index, new_scenes)
        self.current_scene_index = index
        self.refresh_gui_scenes()
        show_auto_close_popup(self.root, title, f"已拆成 {len(new_scenes)} 场")

    def split_scene_by_transcription(self) -> None:
        """按音频转录的语句起止，把当前这场切开。画面和声音按每句的时间裁开。"""
        title = "音频转录拆分"
        scene = self.workflow.get_scene_by_index(self.current_scene_index)
        if not scene:
            messagebox.showwarning(title, "没有当前场景", parent=self.root)
            return
        self.update_current_scene()
        index = self.current_scene_index
        video = get_file_path(scene, "clip")
        audio = get_file_path(scene, "clip_audio")
        if not video:
            messagebox.showwarning(title, "这一场没有画面，无法按声音切开。", parent=self.root)
            return
        if not audio:
            audio = self.workflow.ffmpeg_audio_processor.extract_audio_from_video(video)
        if not audio or not os.path.isfile(audio):
            messagebox.showwarning(title, "这一场没有声音，无法转录。", parent=self.root)
            return
        from gui.dl.prompts_notebooklm import story_scene_span
        from utility.transcript_split import detail_limits, pack_pieces, sentences_from_words

        span_lo, span_hi = story_scene_span(project_manager.PROJECT_CONFIG or {})
        min_sec, max_sec, min_units, max_units = detail_limits(span_lo, span_hi)
        try:
            self.root.config(cursor="watch")
            self.root.update_idletasks()
            transcriber = audio_transcriber.AudioTranscriber(self.workflow.pid, model_size="small", device="cuda")
            aligned = transcriber.aligned_words(audio, self.workflow.language)
            words = aligned.get("words") or []
            if not words:
                raise RuntimeError(transcriber.last_error or "没有对齐出词")
            raw_text = "".join(str(word.get("word") or "") for word in words)
            marked = transcriber.punctuate_segments(
                [{"start": words[0].get("start"), "end": words[-1].get("end"), "caption": raw_text}],
                self.workflow.language,
            )
            punctuated = (marked[0].get("caption") if marked else "") or raw_text
            sentences = sentences_from_words(words, punctuated)
            packed = pack_pieces(sentences, min_sec, max_sec, min_units, max_units)
        except Exception as exc:
            messagebox.showerror(title, f"转录失败: {exc}", parent=self.root)
            return
        finally:
            try:
                self.root.config(cursor="")
            except tk.TclError:
                pass
        full = float(self.workflow.ffmpeg_audio_processor.get_duration(audio) or 0.0)
        if full > 0 and packed:
            packed[-1]["end"] = max(float(packed[-1]["end"]), full)
        if len(packed) < 2:
            messagebox.showinfo(
                title,
                f"按 {min_sec:.0f}–{max_sec:.0f} 秒没有拆成多场，这一场保持原样。",
                parent=self.root,
            )
            return
        replace = messagebox.askyesno(
            title,
            f"已按语句分成 {len(packed)} 场。\n"
            f"这场参考长度是 {min_sec:.0f}–{max_sec:.0f} 秒"
            f"（生成场景时 {span_lo}–{span_hi} 秒的 60%，大约 {min_units}–{max_units} 个字）。\n\n"
            "用转录文字替换每一场的讲话吗？\n"
            "选「是」：每一场写成这一段转录的文字。\n"
            "选「否」：只切开画面和声音，讲话仍用原来的文字，你可以再改。",
            parent=self.root,
        )
        segments = [{"start": piece["start"], "end": piece["end"], "caption": piece["text"]} for piece in packed]
        pieces = self._scenes_from_transcript(scene, segments)
        original_speech = scene.get("speak_action") or scene.get("speaking") or ""
        original_caption = scene.get("caption") or ""
        for piece, seg in zip(pieces, segments):
            piece["caption"] = original_caption
            if replace:
                piece["speak_action"] = seg["caption"]
                if "speaking" in piece:
                    piece["speaking"] = seg["caption"]
            else:
                piece["speak_action"] = original_speech
                if "speaking" in scene:
                    piece["speaking"] = scene.get("speaking") or ""
        if len(pieces) < 2:
            messagebox.showinfo(title, "没有拆成多场，这一场保持原样。", parent=self.root)
            return
        # 转录的起止是相对这一场声音的。场景上的 start/end 只记原始媒体的位置：
        # 这一场本来有，就加上它的起点；本来没有（不是从原始媒体来的），就不写。
        base_start = self.workflow._scene_time_seconds(scene.get("start"))
        try:
            self._cut_transcript_scenes(pieces, video, audio)
        except Exception as exc:
            messagebox.showerror(title, f"切开失败: {exc}", parent=self.root)
            return
        for piece in pieces:
            local_start = self.workflow._scene_time_seconds(piece.get("start"))
            local_end = self.workflow._scene_time_seconds(piece.get("end"))
            if base_start is None or local_start is None or local_end is None:
                piece.pop("start", None)
                piece.pop("end", None)
            else:
                piece["start"] = round(base_start + local_start, 2)
                piece["end"] = round(base_start + local_end, 2)
            piece.pop("duration", None)
        pool = list(self.workflow.scenes or [])
        for piece in pieces[1:]:
            from utility.actor_version import retarget_scene_versions
            import config as _cfg

            try:
                avatar_dir = _cfg.get_project_avatar_path(self.workflow.pid)
            except Exception:
                avatar_dir = ""
            retarget_scene_versions(
                pool, piece, copy_from=scene, avatar_dir=avatar_dir,
                style=project_manager.current_visual_style(),
            )
            pool.append(piece)
        self._rewrite_split_visuals(scene, pieces, [piece["text"] for piece in packed])
        self.workflow.replace_scene_with_others(index, pieces)
        for piece in pieces:
            piece["clip_status"] = "ORIG"
        self.workflow.save_scenes_to_json()
        self.current_scene_index = index
        self.refresh_gui_scenes()
        show_auto_close_popup(self.root, title, f"已按语句拆成 {len(pieces)} 场")

    def _rewrite_split_visuals(self, scene: dict, pieces: list, texts: list) -> None:
        """同一场切开的几段，按各段讲话重写视觉，让画面顺着往下走。失败就留原来的视觉。"""
        parent = str(scene.get("visual") or "").strip()
        if not parent or len(pieces) < 2 or len(texts) != len(pieces):
            return
        try:
            import config
            from utility import scene_prep
            from utility.visual_remix import remix_split_group

            visuals = remix_split_group(
                parent,
                texts,
                names=scene_prep.scene_names(scene.get("actor") or ""),
                language_label=config.llm_language_label(getattr(self.workflow, "language", "") or "tw"),
                image_path=scene_prep._first_image(scene),
            )
            if len(visuals) != len(pieces) or not all(scene_prep._split_visual_ok(parent, item) for item in visuals):
                print("音频转录拆分：分镜视觉不合用，几段都保留原来的画面文字")
                return
            for piece, visual in zip(pieces, visuals):
                piece.setdefault("visual_before_remix", parent)
                piece["visual"] = visual
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 音频转录拆分：画面没有改写：{exc}")

    def _scenes_from_transcript(self, scene: dict, segments: list) -> list:
        """按转录段生成场景。有起止的段不继承原来的画面和声音，留给后面按时间切开。"""
        raw_id = int((int(scene.get("id") or 0) / 100) * 100)
        pieces = []
        for item in segments:
            if not isinstance(item, dict):
                continue
            raw_id += 100
            piece = copy.deepcopy(scene)
            piece["name"] = scene.get("name", "story")
            piece["id"] = raw_id
            caption = item.get("caption", "")
            piece["caption"] = caption
            piece["speak_action"] = caption
            piece["voiceover"] = ""
            if "visual" in item and item.get("visual") is not None:
                piece["visual"] = item.get("visual")
            if item.get("speaker") is not None:
                piece["narrator"] = item.get("speaker")
            for key in ("start", "end"):
                if key in item and item.get(key) is not None:
                    piece[key] = item.get(key)
            piece.pop("duration", None)
            if "start" in item and "end" in item:
                piece.pop("narrator_audio", None)
                piece.pop("clip_audio", None)
                piece.pop("clip", None)
            for key in ("speaking_start", "speaking_end", "voiceover_start", "voiceover_end", "speaking_timing"):
                piece.pop(key, None)
            pieces.append(piece)
        return pieces

    def _cut_transcript_scenes(self, pieces: list, video: str, audio: str) -> None:
        """按每场的 start、end 切开源画面和声音，并抽出这一段的首尾图。"""
        fp = self.workflow.ffmpeg_processor
        fa = self.workflow.ffmpeg_audio_processor
        for i, item in enumerate(pieces):
            try:
                start = float(item.get("start") or 0.0)
                end = float(item.get("end") or 0.0)
                duration = end - start
            except (TypeError, ValueError):
                duration = 0.0
                start = 0.0
                end = 0.0
            if duration <= 0:
                print(f"skip scene {i + 1}: duration={duration}")
                continue
            clip_wav = fa.audio_cut_fade(audio, start, duration)
            if clip_wav:
                _old, new_audio = refresh_scene_media(item, "clip_audio", ".wav", clip_wav)
                item["speaker_audio"] = new_audio
            trimmed = fp.trim_video(video, start, end)
            if not trimmed:
                continue
            refresh_scene_media(item, "clip", ".mp4", trimmed)
            # 首帧不替换 clip_image。故事窗、变换、拷贝来的图保持原样。
            last_image = self._frame_or_fallback(trimmed, False)
            if last_image:
                refresh_scene_media(item, "clip_image_last", ".webp", last_image, True)
