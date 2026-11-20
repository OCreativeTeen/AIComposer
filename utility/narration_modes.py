"""叙事方式只有两种：播客、故事。场景生成、节目生成、生场视频共用这一张表。

故事对话和故事表演已并成「故事」：说话和动作都写在 speak_action 里。
旧存值（故事对话 / 故事表演 / story_speak / story_act / 短故事 / 主持人节目）都读作故事。
文字里不能出现花括号（预览的提示词会被 format）。本文件不 import 任何别的本项目模块。
"""

from __future__ import annotations

import re

# 顺序 = 预览窗口下拉的顺序。
MODES = (
    ("podcast", "播客"),
    ("story", "故事"),
)
MODE_KEYS = tuple(k for k, _l in MODES)
MODE_LABELS = tuple(l for _k, l in MODES)
LABEL_OF = dict(MODES)

# 没存过 / 认不出时用哪一个（和以前一致，不改已有项目的行为）。
DEFAULT_MODE = "podcast"

# 叙事方式对应提示词里的叙事形式（narrative）。
NARRATIVE = {
    "podcast": "narration",
    "story": "story",
    "tech": "tech",
    "exec": "exec",
}

# 旧的「生场视频」叙事风格存值 → 方式。tech / exec、故事对话、故事表演都读作故事。
LEGACY_NARRATIVE_TO_MODE = {"narration": "podcast", "story": "story", "tech": "story", "exec": "story"}

# 旧文字 → key（旧 Series · X 标签、Story Only / Story Speak / Story Act、Step Story / Short Story / N Step Story
# → 故事对话；主持人节目 / Counselor / 技术方案汇报 / 高管简报 → 故事表演）
_LEGACY_TEXT_TO_MODE = {
    "tech": "story", "exec": "story", "技术方案汇报": "story", "高管简报": "story",
    "主持人节目": "story", "主持人節目": "story", "counselor": "story",
    "故事对话": "story", "故事對話": "story", "故事表演": "story",
    "story_speak": "story", "story_act": "story",
    "短故事": "story", "step story": "story", "short story": "story",
    "step_story": "story", "story_mini": "story",
}

# 讲员的情况（由真实数据决定，没有「不知道」）：
HOST_PORTRAIT = "portrait"      # 有讲员，而且有肖像
HOST_VOICEOVER = "voiceover"    # 有讲员，没有肖像 → 只是画外音，不出镜、不对口型
HOST_NONE = "none"              # 没有讲员
HOST_CASES = (HOST_PORTRAIT, HOST_VOICEOVER, HOST_NONE)

SELF_TALK_RULE = (
    "自言自语 (self-talk) marked <Ns> is that same 人物 talking to themselves (s is only a flag, never a new speaker "
    "and never a narrator): their own voice with the mouth closed and no lip-sync, only at the start or the end of a "
    "scene; the tag itself is never read aloud."
)

# ---- 故事：说话和具体动作都在 speak_action。没括号是说话，括号是动作。actor 括号是这一场的状态。----
_STORY_SPEAKING = (
    "故事 · SPEAK_ACTION: ``speak_action`` is this scene's speech and action, turn by turn. ``<N>`` is that person's "
    "place in ``actor``, from 1. Text with no parentheses is spoken aloud by that person. Text inside parentheses is "
    "that person's action or expression and is not spoken, for example ``<2> (eyes wide, steps back)``. The same person "
    "may speak, then act, then speak again: ``<1> ... <2> (shocked) <2> ...``. Lip-sync only a turn that is speech. "
    "A parenthetical turn moves or changes the face and does not move the mouth as speech. " + SELF_TALK_RULE
)
_STORY_PERFORMANCE = (
    "故事 · SCENE: ``visual`` is only the place: background, light, a change of light, camera movement, and a scene "
    "change when this scene's content is rich enough to need one. Do not make the change violent. You may say where a "
    "person stands. Do not write their action, face, or gesture in ``visual``; a specific action belongs in "
    "``speak_action``. ``actor`` parentheses are this scene's state, fitted to the tone: attitude, the clothes and "
    "hair that fit it, the look on the face, and how the hands and body rest. Not a specific action."
)
_STORY_HOST = {
    HOST_PORTRAIT: (
        "Cast here: the 讲员 has a portrait and is a guest, not the story. The 人物 speak and act. The 讲员 may open, "
        "bridge, or close, on screen, and does not take the 人物's lines.",
        "The 讲员 stands apart from the story people when on screen.",
    ),
    HOST_VOICEOVER: (
        "Cast here: the 讲员 has no portrait. The 讲员 is a short voice-over guest (opening, bridge, closing): never "
        "shown, no lip-sync. The 人物 speak and act.",
        "The 讲员 is never shown.",
    ),
    HOST_NONE: (
        "Cast here: there is no 讲员. Only the 人物 speak and act. No narrator, no host, no voice-over.",
        "Nobody is shown as a narrator or host.",
    ),
}

# ---- 播客：讲员（主持）+ 嘉宾（人物）讨论这个故事。不演故事，也不是故事对话。----
_PODCAST_SPEAKING = (
    "播客 · SPEAK_ACTION: a discussion between the 讲员 (the host) and the 嘉宾 (the 人物). They talk ABOUT the story "
    "as a third party. In ``speak_action``, text with no parentheses is spoken; text inside parentheses is only a "
    "listening reaction (a nod, a look) and is not spoken. They never play the story's people. At most three people "
    "have turns in one scene."
)
_PODCAST_PERFORMANCE = (
    "播客 · SCENE: ``visual`` is the place being discussed, or the studio: background, light, camera. Do not write "
    "the speakers' actions there. ``actor`` parentheses are how to recognize each speaker in the picture, never an action. "
    "Nobody re-enacts the story."
)
_PODCAST_CASES = {
    HOST_PORTRAIT: (
        "Cast here: the 讲员 has a portrait (肖像). The host and the guest are both on screen, each talking on camera, "
        "lip-synced only on their own lines.",
        "The 讲员 and the 嘉宾 are both in the picture.",
    ),
    HOST_VOICEOVER: (
        "Cast here: the 讲员 has no portrait (肖像). The host is a voice only: heard as voice-over, never shown on "
        "screen, no lip-sync. The guest is on screen, talking on camera, lip-synced only on their own lines.",
        "Only the 嘉宾 is in the picture; the 讲员 is not shown.",
    ),
    HOST_NONE: (
        "Cast here: there is no 讲员. The first 人物 is the host and the other 人物 are the guests, all on screen, "
        "lip-synced only on their own lines.",
        "The 人物 are in the picture: the first is the host, the others are guests.",
    ),
}

# ---- 故事表演：人物只演不说。有讲员 → 每一场都由讲员讲解；没有讲员 → 整个节目没人说话。----
_ACT_SPEAKING_COMMON = (
    "故事表演 · SPEAKING: the 人物 (the story's main characters, one or several) do not speak on camera: no dialogue, "
    "no lines, no mouth speaking motion, no lip-sync. Sound effects only, never music."
)
# (情况说明, 说话, 表演)
_ACT_CASES = {
    HOST_PORTRAIT: (
        "the 讲员 has a portrait (肖像)",
        "the 讲员 explains every scene: in each scene the 讲员 is shown on screen and speaks to the audience, "
        "explaining what the scene shows and what it means in the story, lip-synced on the 讲员's own lines only. "
        "The 讲员 never takes the 人物's place in the story, and the 人物 never answer.",
        "the 讲员 stands in every scene and explains it while the 人物 keep performing; the 讲员 does not act the "
        "story out and does not join the story.",
    ),
    HOST_VOICEOVER: (
        "the 讲员 has no portrait (肖像)",
        "the 讲员 explains every scene as a background voice-over: the same explanation heard from behind the "
        "picture, never shown on screen, no lip-sync. Nobody on screen speaks.",
        "no 讲员 is on screen; the picture shows only the 人物 performing, silently.",
    ),
    HOST_NONE: (
        "there is no 讲员",
        "nobody speaks at all, in any scene: no narrator, no host, no voice-over. The 人物's performance and the "
        "sound effects carry the story.",
        "only the 人物 perform; there is no 讲员 anywhere.",
    ),
}
_ACT_PERFORMANCE_COMMON = (
    "故事表演 · PERFORMANCE: told like a silent film. The 人物 (the story's main characters, one or several) act the "
    "story out through action, behavior, facial expression, and gesture, exactly as ``story_content`` gives it (or as "
    "``visual`` and the actor's parentheses give it when a scene has no ``story_content``), so the picture itself "
    "tells it. They are actors, never guests, and never sit in a studio discussion. Sound effects only, never music."
)


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _act_speaking(host) -> str:
    case = _ACT_CASES[host]
    return _ACT_SPEAKING_COMMON + " Cast here: " + case[0] + ". " + _cap(case[1])


def _act_performance(host) -> str:
    case = _ACT_CASES[host]
    return _ACT_PERFORMANCE_COMMON + " Cast here: " + case[0] + ". " + _cap(case[2])


def _story_speaking(host) -> str:
    return _STORY_SPEAKING + " " + _STORY_HOST[host][0]


def _story_performance(host) -> str:
    return _STORY_PERFORMANCE + " " + _STORY_HOST[host][1]


def _podcast_speaking(host) -> str:
    return _PODCAST_SPEAKING + " " + _PODCAST_CASES[host][0]


def _podcast_performance(host) -> str:
    return _PODCAST_PERFORMANCE + " " + _PODCAST_CASES[host][1]


STORY_PERFORMANCE_CONTINUITY = (
    "STRICT CAST LIMIT — In every frame, the only people allowed are the exact individuals already visible "
    "in the opening reference, plus at most one designated narrator with a supplied portrait. "
    "No new people anywhere: no additional actors, background figures, passersby, crowds, distant silhouettes, "
    "reflections of new people, or duplicate copies of any person. Never fill empty space with people, even "
    "when the camera moves or reveals more of the location. If the reference has no people, keep the background "
    "empty of people for the entire scene. Only the authorized narrator may enter or exit as directed. "
    "Within each scene, stay in one continuous shot in the original setting. Natural camera movement within "
    "that setting is allowed. No cuts, jumps, scene changes, or replacement backgrounds. Develop the story "
    "through subtle natural movement of the existing environment and the exact people already visible. "
    "Those people remain silent and never interact with the narrator: no conversation, reactions, or exchanged looks."
)

STORY_PERFORMANCE_PORTRAIT = (
    "The designated narrator with a portrait is the only allowed additional on-screen person. "
    "Follow any supplied scene-specific appearance, position, entrance and exit directions. "
    "If none are supplied, keep the narrator's presence natural and unobtrusive; no entrance or exit is required. "
    "The original background continues uninterrupted before, during and after any narrator movement."
)

STORY_PERFORMANCE_GENERATION_RULE = (
    "STORY PERFORMANCE — Use exactly one narrator from the user-selected cast throughout the story. "
    "The narrator is the only voice and explains what unfolds, why it matters, and how it advances the story. "
    "Let the background actions carry what the audience can already see. "
    + STORY_PERFORMANCE_CONTINUITY + " "
    + "If the narrator has a portrait, apply this on-screen rule: " + STORY_PERFORMANCE_PORTRAIT + " "
    + "Without a portrait the narrator speaks in voice-over and never appears in the image."
)


# 每个方式一行说明（给界面蓝字 / 备注用）。
_NOTES = {
    "podcast": "播客：讲员和嘉宾讨论这个故事，不演故事。没括号的是说话，括号里是倾听时的反应。",
    "story": "故事：人物又说话又做动作，都写在 speak_action。没括号是说话，括号是具体动作。actor 括号写这一场的状态：态度、配合基调的衣着和头发、神情、手脚怎么放着，不写具体动作。有讲员时讲员客串开场、过渡或收尾；只有人物时没有讲员。",
}


def normalize(value) -> str:
    """存值 / 标签（中文名；旧写法 "Series . Podcast"、Story Only、Step Story / 短故事（→ 故事对话）、tech / exec、Counselor、主持人节目 …）→ key；认不出返回空。

    旧的 tech / exec（技术方案汇报 / 高管简报）和 Counselor / 主持人节目 一律 → story_act（故事表演）。"""
    text = re.sub(r"\s+", " ", str(value or "")).strip().lower().replace("·", ".")
    if not text:
        return ""
    for key, label in MODES:
        if text in (key, label.lower()):
            return key
    if text in _LEGACY_TEXT_TO_MODE:
        return _LEGACY_TEXT_TO_MODE[text]
    if re.fullmatch(r"[1-9] ?step story", text):
        return "story"
    if "podcast" in text:
        return "podcast"
    if "counselor" in text or "主持人节目" in text or "主持人節目" in text:
        return "story"
    if text in ("故事", "故事对话", "故事表演"):
        return "story"
    if "story act" in text or "story_act" in text or "story only" in text or "story_only" in text \
            or "story speak" in text or "story_speak" in text:
        return "story"
    return ""


def label(value) -> str:
    key = normalize(value) or DEFAULT_MODE
    return LABEL_OF[key]


def host_case(has_host, has_portrait=False) -> str:
    """人物栏 / 场景 actor 里有没有讲员、讲员有没有肖像 → 三种情况之一。没有「不知道」：
    没有讲员 = none；有讲员有肖像 = portrait；有讲员没有肖像 = voiceover（画外音）。"""
    if not has_host:
        return HOST_NONE
    return HOST_PORTRAIT if has_portrait else HOST_VOICEOVER


def _host(value) -> str:
    return value if value in HOST_CASES else HOST_NONE


def speaking_rule(value, host=HOST_NONE) -> str:
    """这个方式「谁说话」的规则原文（场景生成、节目生成、视频生成三处都用这一份）。
    host = 讲员的情况（HOST_*）；没给 = 没有讲员。"""
    key = normalize(value)
    if not key:
        return ""
    host = _host(host)
    if key == "story":
        return _story_speaking(host)
    if key == "podcast":
        return _podcast_speaking(host)
    return ""


def performance_rule(value, host=HOST_NONE) -> str:
    """这个方式「人物怎么演、画面怎么表现」的规则原文（三处都用这一份）。"""
    key = normalize(value)
    if not key:
        return ""
    host = _host(host)
    if key == "story":
        return _story_performance(host)
    if key == "podcast":
        return _podcast_performance(host)
    return ""


def note(value) -> str:
    key = normalize(value) or DEFAULT_MODE
    return _NOTES[key]


def scene_data_rule(value, host=HOST_NONE) -> str:
    """只在场景生成里用：讲员写进场景数据（actor / speaking / visual）的方式。没有讲员就没有这一条。"""
    key = normalize(value)
    host = _host(host)
    if not key or host == HOST_NONE:
        return ""
    shown = ("The 讲员 has a 肖像, so the 讲员 may be placed in ``visual`` but the action stays in ``speak_action``."
             if host == HOST_PORTRAIT else
             "The 讲员 has no 肖像, so ``visual`` never shows the 讲员, and those lines are a voice-over.")
    return ("Scene data: when the 讲员 has a turn, list the 讲员 in ``actor`` and mark those turns in ``speak_action``. "
            "Parentheses in ``actor`` are appearance only. " + shown)


def rules_block(value, host=HOST_NONE) -> str:
    """放进提示词的整段规则（标题 + 说话 + 表演 + 场景数据）。说话 / 表演两条全部来自 speaking_rule / performance_rule。"""
    key = normalize(value)
    if not key:
        return ""
    data = scene_data_rule(key, host)
    return (
        "*** NARRATION MODE RULES (the same rules the video window and the program window use for this mode)\n"
        "    ** " + speaking_rule(key, host) + "\n"
        "    ** " + performance_rule(key, host) + "\n"
        + ("    ** " + data + "\n" if data else "")
    )


RULES_BLOCK_HEAD = "*** NARRATION MODE RULES"


def with_rules_block(prompt: str, value, host=HOST_NONE) -> str:
    """把 rules_block 放进一份场景模板：放在「场景跟着来源」（SCENES FOLLOW THE SOURCE）之前；
    没有这一段就放在 EPISODES 之前；再没有就放在 INPUT 之前。已经有规则段就原样返回。
    放在 EPISODES 和 INPUT 之前，所以「共 N 集」的替换不会碰到它。"""
    block = rules_block(value, host)
    if not block or RULES_BLOCK_HEAD in prompt:
        return prompt
    for marker in ("\n*** SCENES FOLLOW THE SOURCE NAMED FOR THIS RUN", "\n*** EPISODES:",
                   "\n--------------------------------------------------\nINPUT\n"):
        if marker in prompt:
            return prompt.replace(marker, "\n" + block.rstrip("\n") + "\n" + marker, 1)
    return prompt


def new_project_default(selected_label, fallback: str = "") -> str:
    """预览窗口选的场景生成方式（下拉的名字）→ 新项目默认的叙事方式 key。认不出时用 fallback。"""
    return normalize(selected_label) or normalize(fallback)
