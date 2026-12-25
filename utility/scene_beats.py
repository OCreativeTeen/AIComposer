"""找帧：把讲话重述成一到三节，再按节数画尾帧和 Frame。没有 Frame 3。"""

from __future__ import annotations

import re

STORY_SECTION_MIN = 1
STORY_SECTION_MAX = 3
_MARK_SETS = (
    ("1.", "2.", "3."),
    ("1、", "2、", "3、"),
    ("1．", "2．", "3．"),
    ("【第一节】", "【第二节】", "【第三节】"),
    ("1.", "2."),
    ("1、", "2、"),
    ("1．", "2．"),
    ("【第一节】", "【第二节】"),
    ("1.",),
    ("1、",),
    ("1．",),
    ("【第一节】",),
)
BEAT_SLOTS = (
    ("landing", "clip_image_last"),
    ("turn1", "narration_image"),
    ("turn2", "narration_image_last"),
)
DEVELOP_SPEAK = "speak"
DEVELOP_PERFORM = "perform"
DEVELOP_STILL = "still"
DEVELOP_REPORT = "report"
DEVELOP_CITY = "city"
DEVELOP_SITE = "site"
DEVELOP_DESK = "desk"
DEVELOP_MUSIC = "music"
DEVELOP_CHOICES = (
    (DEVELOP_SPEAK, "说话动作"),
    (DEVELOP_PERFORM, "故事表演"),
    (DEVELOP_STILL, "配背景 · 基本不动"),
    (DEVELOP_REPORT, "配背景 · 讲演报告"),
    (DEVELOP_CITY, "配背景 · 城市沉思"),
    (DEVELOP_SITE, "配背景 · 现场查看"),
)
DEVELOP_DUB = (DEVELOP_STILL, DEVELOP_REPORT, DEVELOP_CITY, DEVELOP_SITE)
START_CLIP = "clip"
START_LAST = "last"
START_FRAME1 = "frame1"
START_CHOICES = (
    (START_CLIP, "从首帧（尾帧、Frame 1、Frame 2）"),
    (START_LAST, "从尾帧（Frame 1、Frame 2）"),
    (START_FRAME1, "从 Frame 1（只做 Frame 2）"),
)


def follows_story_frames(develop: str) -> bool:
    """只有故事表演按故事节数决定画几张帧。其他类型按所选类型自然变化。"""
    return normalize_develop(develop) == DEVELOP_PERFORM


def frame_section_count(develop: str, story_count: int) -> int:
    """找帧按几步来画。

    故事表演而且故事分成了两节或三节：两节画到 Frame 1，三节画到 Frame 2。
    故事表演只有一节，或不是故事表演：故事分不开，按类型自然变化，尾帧、Frame 1、Frame 2 都画。
    """
    n = int(story_count or 0)
    if follows_story_frames(develop) and n in (2, 3):
        return n
    return 3


def start_choices(section_count: int) -> tuple:
    """从哪里开始，按这一次要画的步数。只有故事表演的两节才停在 Frame 1。"""
    n = int(section_count or 0)
    if n <= 1:
        return ((START_CLIP, "只找尾帧"),)
    if n == 2:
        return (
            (START_CLIP, "从首帧（尾帧、Frame 1）"),
            (START_LAST, "从尾帧（只做 Frame 1）"),
        )
    return START_CHOICES
_BEAT_STEPS = (
    ("landing", "clip_image_last", "Clip Last"),
    ("turn1", "narration_image", "Frame 1"),
    ("turn2", "narration_image_last", "Frame 2"),
)
_KEPT_BEFORE = {
    START_LAST: (("landing", "clip_image_last", "Clip Last"),),
    START_FRAME1: (
        ("landing", "clip_image_last", "Clip Last"),
        ("frame1", "narration_image", "Frame 1"),
    ),
}

_REF_LINE = {
    "start": "Image {n} is the start of this scene.",
    "frame1": "Image {n} is the first step, the moment closest to the start.",
    "frame2": "Image {n} is the middle step, after the first step and before the landing.",
    "landing": "Image {n} is where this scene lands.",
}
_DRAW_LINE = {
    "landing": "Draw where this scene finally lands.",
    "turn1": "Draw the earliest step, the moment closest to the start, still before the landing.",
    "turn2": "Draw the middle step. It comes after the first step and before the landing.",
}


def normalize_develop(value) -> str:
    key = str(value or "").strip()
    if key == DEVELOP_DESK:
        return DEVELOP_SITE
    keys = {item for item, _label in DEVELOP_CHOICES} | {DEVELOP_MUSIC}
    return key if key in keys else DEVELOP_SPEAK


def develop_label(value) -> str:
    key = normalize_develop(value)
    return dict(DEVELOP_CHOICES).get(key, "说话动作")


def develop_place_clause(develop: str) -> str:
    """找帧画图时，这一类发展怎样留在原地、怎样自然变化。"""
    develop = normalize_develop(develop)
    if develop == DEVELOP_PERFORM:
        return (
            "Image 1 only shows who the actors are. Keep their faces and their clothes. "
            "Do not copy Image 1's room, chairs, desk, or the act of sitting and talking. "
            "These actors have crossed into the story and are its protagonists. "
            "Perform the event in the story's own place, another place from Image 1. "
            "If the story is outdoors, draw the outdoors. If it is an office, draw the office. "
            "If it is the wild, draw the wild. "
            "Do not leave them in the original room retelling the story. "
            "A scene change of the background is required when the story has left that room. "
            "Do not add a person who was not in Image 1. "
            "Do not replace a protagonist with another person. Do not change their clothes. "
        )
    if develop == DEVELOP_STILL:
        return (
            "Keep the same people, the same faces, the same clothes, "
            "and the same pose as Image 1. The person stays nearly motionless. "
            "Arms and hands stay where they are. Do not wave, gesture, or move the hands. "
            "Only a tiny change is allowed, such as a breath or a blink. "
            "Do not walk away. Do not start a new action. "
            "If a later picture shows a different background, keep the person nearly unchanged "
            "and let the background be what differs. "
            "Do not add another person. Do not replace a protagonist. "
            "Mouths stay closed. No lip sync. "
        )
    if develop == DEVELOP_REPORT:
        return (
            "Keep the same person, the same face, the same clothes, and the same stage. "
            "This is a dubbed stage moment. Show one natural action: "
            "a hand gesture, a look toward the audience, or a small step forward or back. "
            "Mouths stay closed. No lip sync. Do not cut to another place. "
            "Do not add another person. Do not replace the speaker. "
        )
    if develop == DEVELOP_CITY:
        return (
            "Keep the same person, the same face, the same clothes, and the same city place. "
            "The person is alone, thinking or walking. Show one natural change: "
            "pacing, arms folded, or looking up. "
            "Do not add another person. Do not cut to another city. "
            "Mouths stay closed. No lip sync. "
        )
    if develop == DEVELOP_SITE:
        return (
            "Keep the same person, the same face, the same clothes, and the same site. "
            "The person is checking this place. Show one natural change: "
            "looking closely, pointing, or walking a few steps. "
            "Do not add another person. Do not cut away from this site. "
            "Mouths stay closed. No lip sync. "
        )
    if develop == DEVELOP_DESK:
        return (
            "Keep the same person, the same face, the same clothes, and the same desk. "
            "The person is working there. Show one natural change: "
            "reading, writing, or pausing to think. "
            "Do not add another person. Do not leave this desk. "
        )
    if develop == DEVELOP_MUSIC:
        return (
            "Keep the same people, the same faces, the same clothes, and the same place. "
            "They move with the mood of the music. Mouths stay closed. "
            "Do not draw a singing mouth or a speaking mouth. "
            "Do not add another person. Do not replace a protagonist. "
        )
    return (
        "Keep the same people, the same faces, the same clothes, and the same place. "
        "They are talking, like an interview. Do not cut to another place. "
        "Do not add a person, a child, a crowd, or an animal. "
        "Do not replace a protagonist with another person. "
        "Do not change their face, appearance, or clothes. "
    )


def scene_has_story(scene) -> bool:
    """这一场有没有可依据的故事：故事栏里已分好的节，或讲话动作。"""
    if not isinstance(scene, dict):
        return False
    if parse_marked_story(str(scene.get("story") or "")):
        return True
    return bool(" ".join(str(scene.get("speak_action") or "").split()))


def natural_parts(develop: str) -> list:
    """没有故事时，按类型给出从首帧到尾帧的三步自然变化。"""
    develop = normalize_develop(develop)
    steps = {
        DEVELOP_SPEAK: (
            "The earliest small reaction, still close to the start.",
            "A middle reaction, after the first change and before the landing.",
            "The natural landing of this conversation, still in the same place.",
        ),
        DEVELOP_PERFORM: (
            "The earliest natural change from the start picture.",
            "The middle of that natural change, before the landing.",
            "The natural landing of the change already visible between the start and the end.",
        ),
        DEVELOP_STILL: (
            "Almost the start. The person stays nearly motionless, hands where they are.",
            "The middle. The people stay nearly the same. If the background differs, only the background has moved partway.",
            "The landing. The people stay nearly the same as the start. If the background differs, the background has arrived.",
        ),
        DEVELOP_REPORT: (
            "An early moment on the same stage: a first gesture or a look toward the audience.",
            "A middle moment on the same stage: another gesture, or a small step.",
            "The landing on the same stage: the speech settles, with a natural final gesture or stance.",
        ),
        DEVELOP_CITY: (
            "An early moment alone in the same city place: the person begins to pace or look away.",
            "A middle moment: pacing, arms folded, or a pause.",
            "The landing: the person looks up or settles, still alone in the same city place.",
        ),
        DEVELOP_SITE: (
            "An early moment at the same site: the person starts to look closely.",
            "A middle moment: pointing, or walking a few steps.",
            "The landing: the person finishes checking this same site.",
        ),
        DEVELOP_DESK: (
            "An early moment at the same desk: the person starts to read or write.",
            "A middle moment: writing, or pausing to think.",
            "The landing: the person settles at the same desk after that work.",
        ),
        DEVELOP_MUSIC: (
            "An early change that follows the mood of the music, mouths closed.",
            "A middle change that follows the mood of the music, mouths still closed.",
            "The landing of that musical change, mouths closed.",
        ),
    }
    return list(steps[develop])


def video_no_story_line(develop: str) -> str:
    """没有故事内容时，视频只按类型从首帧自然走到尾帧。"""
    develop = normalize_develop(develop)
    lines = {
        DEVELOP_SPEAK: (
            "No story text is given. Stay in the place of the first picture and let the conversation "
            "change naturally through small reactions, from the first picture toward the last picture."
        ),
        DEVELOP_PERFORM: (
            "No story text is given. Develop naturally from the first picture toward the last picture, "
            "using only the change already visible in those pictures."
        ),
        DEVELOP_STILL: (
            "No story text is given. The person stays nearly motionless from the first picture "
            "to the last picture, in the same pose, with hands where they are. "
            "Do not wave or gesture. Only a tiny change is allowed, such as a breath or a blink. "
            "If the backgrounds differ, only the background changes gradually. "
            "Mouths stay closed. No lip sync."
        ),
        DEVELOP_REPORT: (
            "No story text is given. Stay on the stage of the first picture. "
            "Gestures, gaze, and small steps change naturally from the first picture toward the last picture. "
            "Mouths stay closed. No lip sync."
        ),
        DEVELOP_CITY: (
            "No story text is given. The person stays alone in the city place of the first picture. "
            "Pacing, folded arms, and looking up change naturally from the first picture toward the last picture. "
            "Mouths stay closed. No lip sync."
        ),
        DEVELOP_SITE: (
            "No story text is given. The person stays at the site of the first picture. "
            "Looking closely, pointing, and walking a few steps change naturally toward the last picture. "
            "Mouths stay closed. No lip sync."
        ),
        DEVELOP_DESK: (
            "No story text is given. The person stays at the desk of the first picture. "
            "Reading, writing, and pausing to think change naturally toward the last picture."
        ),
        DEVELOP_MUSIC: (
            "No story text is given. The people move with the mood of the music "
            "from the first picture toward the last picture. Mouths stay closed. No lip sync."
        ),
    }
    return lines[develop]


def video_develop_line(develop: str) -> str:
    """生视频提示词里的发展类型。"""
    develop = normalize_develop(develop)
    lines = {
        DEVELOP_SPEAK: (
            "Development: conversation in place. The people stay in the place of picture 1. "
            "The place does not change. Only small reactions change."
        ),
        DEVELOP_PERFORM: (
            "Development: perform the story. The people act the story out through movement, "
            "gesture, and expression, following the story in order."
        ),
        DEVELOP_STILL: (
            "Development: almost still. The person keeps the same pose as the first picture and the last picture. "
            "Arms and hands stay where they are. Do not wave, gesture, or move the hands. "
            "The person is nearly motionless. Only a tiny change is allowed, such as a breath or a blink. "
            "Do not move the body or the hands to follow the sound. "
            "If the first picture and the last picture have different backgrounds, "
            "only the background changes, gradually and evenly, from the first picture to the last. "
            "The camera follows the camera instruction of this prompt. "
            "Mouths stay closed. No lip sync."
        ),
        DEVELOP_REPORT: (
            "Development: on stage. The person stays on the stage of picture 1. "
            "Gestures, gaze, and small steps forward or back change naturally over time. "
            "Do not cut to another place. Mouths stay closed. No lip sync. Only the action follows the dubbed sound."
        ),
        DEVELOP_CITY: (
            "Development: alone in the city. The person stays in the city place of picture 1, "
            "thinking or walking. Pacing, folded arms, and looking up change naturally over time. "
            "Do not add another person. Mouths stay closed. No lip sync. Only the action follows the dubbed sound."
        ),
        DEVELOP_SITE: (
            "Development: checking the site. The person stays at the site of picture 1. "
            "Looking closely, pointing, and walking a few steps change naturally over time. "
            "Do not cut away from this site. Mouths stay closed. No lip sync. Only the action follows the dubbed sound."
        ),
        DEVELOP_DESK: (
            "Development: working at the desk. The person stays at the desk of picture 1. "
            "Reading, writing, and pausing to think change naturally over time. "
            "Do not leave this desk."
        ),
        DEVELOP_MUSIC: (
            "Development: match the music. The people move with the mood and rhythm of the music. "
            "Mouths stay closed for the whole clip. No lip sync, "
            "even if the music has a singing voice or a speaking voice."
        ),
    }
    return lines[develop]


def normalize_start(value) -> str:
    """从哪一张已有的图接着做。认不出就从首帧。"""
    return value if value in {key for key, _label in START_CHOICES} else START_CLIP


def episode_start(value) -> str:
    """全集沿用对话框里选的起点。某一场节数不够时，由 best_start 往首帧退。"""
    return normalize_start(value)


def best_start(value, section_count: int) -> str:
    """这一场按自己的节数，把起点退到还能做的那一档。

    从首帧永远能做。从尾帧遇到只有一节，退回从首帧。从 Frame 1 遇到只有两节，退回从尾帧；只有一节，再退回从首帧。
    """
    chosen = normalize_start(value)
    allowed = [key for key, _label in start_choices(section_count)]
    if chosen in allowed:
        return chosen
    order = (START_FRAME1, START_LAST, START_CLIP)
    begin = order.index(chosen) if chosen in order else 0
    for key in order[begin:]:
        if key in allowed:
            return key
    return START_CLIP


def beat_steps_from(start) -> tuple:
    """这一次要生成的步骤。前面的图保留，不重新生成。三节故事才会有 Frame 2。"""
    skip = {START_CLIP: 0, START_LAST: 1, START_FRAME1: 2}[normalize_start(start)]
    return _BEAT_STEPS[skip:]


def beat_steps_for(start, section_count: int) -> tuple:
    """一节只找尾帧。两节再找 Frame 1。三节才再找 Frame 2。"""
    steps = beat_steps_from(start)
    n = int(section_count or 0)
    if n <= 1:
        steps = tuple(step for step in steps if step[0] == "landing")
    elif n == 2:
        steps = tuple(step for step in steps if step[0] != "turn2")
    return steps


def beat_kept_slots(start) -> tuple:
    """接着做之前，这场必须已经有的图。(角色, 场景字段, 显示名)。"""
    return _KEPT_BEFORE.get(normalize_start(start), ())


def frame_story_prompts(speak_action: str, develop: str) -> tuple:
    """找帧第一步：把讲话直接重述成一节、两节或三节。返回 (系统, 用户)。

    能分开就分开。两节够清楚就两节，两节说不清才三节。实在分不开才一节。
    """
    normalize_develop(develop)
    system = (
        "You restate one speech as one, two, or three points. Never more than three. "
        "Split it whenever the meaning can be split. Prefer two points when two points are enough to say it clearly. "
        "Use three points when two points would leave a real point out. "
        "Use one point only when the speech cannot be split at all. "
        "Keep the speech's own order. "
        "State each point directly. Do not mention a speaker. "
        "Do not write \"the speaker says\", \"someone points out\", \"he said\", \"they say\", "
        "说话者指出, 有人说, or 他说. "
        "Do not attribute the words to anyone. Start with the point itself. "
        "Each line states only the core of what that part of the speech already says. "
        "Stay faithful to the original content. Do not invent a story. "
        "Do not add a place, a room, an object, a person, a gesture, or a picture "
        "that the speech did not already name. "
        "Do not embellish. Do not describe a new scene. "
        "Do not write dialogue. Do not keep speaker marks such as <1> or <2>. "
        "Do not paste the original sentences. "
        "Write in the same language as the speech. "
        "Return only these lines and nothing else. "
        "Omit line 2 and line 3 when there is only one point. Omit line 3 when there are two points:\n"
        "1. ...\n"
        "2. ...\n"
        "3. ...\n"
        "No camera instructions. No markdown."
    )
    text = " ".join(str(speak_action or "").split())
    return system, "Speech to restate, do not add anything:\n" + (text or "(empty)")


def frame_story_three_prompts(speak_action: str, develop: str) -> tuple:
    """第一次没分成一到三节时再用。一个完整意思就一节；太复杂就恰好三节。"""
    normalize_develop(develop)
    system = (
        "You restate one speech as one point or exactly three points. Never more than three. "
        "If the speech is one complete meaning and cannot be split, return one point only. "
        "If it is too long or too tangled to say as one point or two points, return exactly three points. "
        "Group a long speech in order into an early point, a middle point, and a last point. "
        "Keep the speech's own order. "
        "State each point directly. Do not mention a speaker. "
        "Do not write \"the speaker says\", \"someone points out\", \"he said\", \"they say\", "
        "说话者指出, 有人说, or 他说. "
        "Do not attribute the words to anyone. Start with the point itself. "
        "Each line states only the core of what that part of the speech already says. "
        "Stay faithful to the original content. Do not invent a story. "
        "Do not add a place, a room, an object, a person, a gesture, or a picture "
        "that the speech did not already name. "
        "Do not embellish. Do not describe a new scene. "
        "Do not write dialogue. Do not keep speaker marks such as <1> or <2>. "
        "Do not paste the original sentences unchanged. "
        "Write in the same language as the speech. "
        "Return only the lines and nothing else. Omit line 2 and line 3 when there is only one point:\n"
        "1. ...\n"
        "2. ...\n"
        "3. ...\n"
        "No camera instructions. No markdown."
    )
    text = " ".join(str(speak_action or "").split())
    return system, "Speech to restate. One complete meaning stays one point. Too complex becomes exactly three:\n" + (text or "(empty)")


def _speech_sentences(text: str) -> list:
    raw = re.sub(r"<\s*\d+\s*>", " ", str(text or ""))
    raw = " ".join(raw.split())
    return [bit.strip() for bit in re.split(r"(?<=[。！？!?；;])\s*", raw) if bit.strip()]


def split_speech_into_three(text: str) -> list:
    """重述还是没交出来时，去掉说话标记，按句子把原文切成三节。"""
    import config_prompt

    raw = re.sub(r"<\s*\d+\s*>", " ", str(text or ""))
    raw = " ".join(raw.split())
    parts = config_prompt.fallback_story_parts(raw, 3)
    cleaned = [_strip_section(bit, i) for i, bit in enumerate(parts)]
    if len(cleaned) == 3 and all(cleaned):
        return cleaned
    return []


def sections_from_speech(speech: str, develop: str, ask) -> list:
    """先按一到三节重述。没分成：一个完整意思收成一节，太复杂收成三节。还是没有，短的留一节，长的按原文切成三节。"""
    speech = " ".join(str(speech or "").split())
    if not speech or not callable(ask):
        return []

    def _ask(system, user) -> str:
        try:
            return str(ask(system, user) or "")
        except Exception as exc:  # noqa: BLE001
            print(f"找帧：分节没有问成（{exc}）")
            return ""

    parts = parse_scene_story(_ask(*frame_story_prompts(speech, develop)))
    if len(parts) in (1, 2, 3):
        return parts
    print("找帧：没有分成一到三节。一个完整的意思就收成一节，太复杂就收成三节")
    parts = parse_scene_story(_ask(*frame_story_three_prompts(speech, develop)))
    if len(parts) in (1, 2, 3):
        print(f"找帧：重述成 {len(parts)} 节")
        return parts
    if len(_speech_sentences(speech)) <= 1:
        one = _strip_section(re.sub(r"<\s*\d+\s*>", " ", speech), 0)
        if one:
            print("找帧：这是一个完整的意思，没法分开，分成一节")
            return [one]
    parts = split_speech_into_three(speech)
    if len(parts) == 3:
        print("找帧：重述还是没有分成节，这段太复杂，按原文直接切成三节")
        return parts
    return []


def _strip_section(text: str, index: int) -> str:
    """去掉编号和说话标记。里面还留着 <1> 这种说话标记，就不当成场景。"""
    bit = " ".join(str(text or "").split())
    bit = re.sub(rf"^(?:【第[一二三123]节】|{index + 1}[\.、．])\s*", "", bit)
    if re.search(r"<\d+", bit):
        return ""
    return bit.strip()


def format_marked_story(parts) -> str:
    """一到三节写进故事栏，用 1. 2. 3. 标出来。直接写内容，不加说话标记。"""
    lines = []
    for i, bit in enumerate(list(parts or [])[:STORY_SECTION_MAX]):
        text = _strip_section(bit, i)
        if text:
            lines.append(f"{i + 1}. {text}")
    return "\n".join(lines)


def _parts_at(raw: str, marks: tuple) -> list:
    hits = []
    cursor = 0
    for mark in marks:
        at = raw.find(mark, cursor)
        if at < 0:
            return []
        hits.append(at)
        cursor = at + len(mark)
    parts = []
    for i, at in enumerate(hits):
        start = at + len(marks[i])
        end = hits[i + 1] if i + 1 < len(hits) else len(raw)
        bit = _strip_section(raw[start:end], i)
        if not bit:
            return []
        parts.append(bit)
    return parts


def parse_marked_story(text: str) -> list:
    """取出一节、两节或三节。带说话标记的原文分组不算。"""
    raw = str(text or "").strip()
    if not raw:
        return []
    for marks in _MARK_SETS:
        parts = _parts_at(raw, marks)
        if STORY_SECTION_MIN <= len(parts) <= STORY_SECTION_MAX and len(parts) == len(marks):
            return parts
    return []


def parse_scene_story(raw: str) -> list:
    """Strata 的回复：一句到三句的 JSON，或 1. / 1. 2. / 1. 2. 3.。抄了原话、带 <1> 的，丢掉。"""
    import config_prompt

    text = str(raw or "")
    if "[" in text:
        for n in (STORY_SECTION_MAX, 2, STORY_SECTION_MIN):
            data = config_prompt.parse_story_parts(text, n)
            cleaned = [_strip_section(bit, i) for i, bit in enumerate(data)]
            if len(cleaned) == n and all(cleaned):
                return cleaned
    return parse_marked_story(text)


def frame_moments(parts) -> dict:
    """故事的节 → 要画的图。尾帧是最后一节。Frame 1 只看第一节。有第三节才画 Frame 2。"""
    bits = [" ".join(str(p or "").split()) for p in (parts or []) if str(p or "").strip()]
    if not bits:
        bits = [""]
    first, last = bits[0], bits[-1]
    out = {
        "landing": "Where the whole story finally lands. " + last,
        "turn1": "Only the first section, the earliest change, still before the landing. " + first,
    }
    if len(bits) >= 3:
        out["turn2"] = (
            "After the first section and the second section, still before the landing. "
            "First section: " + bits[0] + " Second section: " + bits[1]
        )
    return out


def beat_camera_line(camera: str) -> str:
    from config_prompt import normalize_video_camera

    lines = {
        "none": (
            "Camera: fixed. keep the view of Image 1. Do not move closer, farther, or around. "
            "If the later picture has the same background, the background stays essentially still. "
            "If the background differs, it changes slowly toward the later picture."
        ),
        "push": "Camera: closer than Image 1, from far to near.",
        "pull": "Camera: farther than Image 1, so more of the place is in frame.",
        "push_pull": "Camera: move closer than Image 1, then pull back to the view of Image 1.",
        "track": "Camera: travel alongside the people and stay with them.",
        "arc": "Camera: turn partway around the people, one smooth move.",
    }
    return lines.get(normalize_video_camera(camera), lines["none"])


def beat_portrait_clause(portraits) -> str:
    """勾选的主角肖像。对得上起始图就确认，对不上就把这一帧里的主角换回这张肖像。"""
    rows = []
    for item in portraits or []:
        if not isinstance(item, dict):
            continue
        try:
            number = int(item.get("image_no") or 0)
        except (TypeError, ValueError):
            continue
        who = " ".join(str(item.get("label") or "").split())
        if number > 0 and who:
            rows.append((number, who))
    if not rows:
        return ""
    bits = [
        "The later images are portraits of the protagonists, not extra scenes and not new people. "
        "Use each portrait to confirm that protagonist, or to replace their face in the new still when it does not match. "
        "Do not turn a protagonist into someone else. Do not change their appearance. Do not change their clothes."
    ]
    for number, who in rows:
        bits.append(
            f"Image {number} is the portrait of {who}. "
            f"If this person in Image 1 already matches Image {number}, confirm that face, that appearance, and those clothes. "
            f"If they do not match, replace that protagonist in the new still with Image {number}: "
            f"the same face, the same appearance, and the same clothes. "
            f"Do not copy the portrait's background."
        )
    return " ".join(" ".join(bits).split())


def beat_ref_roles(kind: str) -> list[str]:
    """这一步要带的场景图，按这个顺序。肖像排在这些图后面。

    Clip Last 只带首帧。Frame 1 带首帧和尾帧。Frame 2 再带上 Frame 1。
    """
    if kind == "turn1":
        return ["start", "landing"]
    if kind == "turn2":
        return ["start", "frame1", "landing"]
    return ["start"]


def beat_image_prompt(kind: str, sentence: str, *, two_frames: bool = False, develop: str = DEVELOP_SPEAK,
                      camera: str = "none", portraits=None, refs=None, aspect: str = "") -> str:
    """给生图用的英文提示。refs 是已经排好的场景图角色。portraits 是更后面的主角肖像。
    aspect 是项目画面比例，放在最前面。"""
    moment = " ".join(str(sentence or "").split())
    develop = normalize_develop(develop)
    place = develop_place_clause(develop)
    if refs is None:
        refs = ["start", "landing"] if two_frames else ["start"]
    named = []
    for role in refs:
        line = _REF_LINE.get(role)
        if line:
            named.append(line.format(n=len(named) + 1))
    if not named:
        named.append(_REF_LINE["start"].format(n=1))
    draw = _DRAW_LINE.get(kind, "Draw this moment of the scene.")
    if develop == DEVELOP_PERFORM:
        draw += " Show that moment inside the story's place, not in the room of Image 1."
    if develop == DEVELOP_STILL and "landing" in refs:
        draw += (
            " The start and the landing show nearly the same person in the same pose. "
            "Hands stay where they are. Do not wave or gesture. "
            "If their backgrounds differ, keep the person nearly motionless and let only the background differ."
        )
    head = " ".join(named) + " " + draw + " "
    cam = beat_camera_line(camera)
    faces = beat_portrait_clause(portraits)
    text = head + place + (cam + " " if cam else "") + f"The moment: {moment} "
    if faces:
        text += faces + " "
    text += "No text and no subtitles. One still picture."
    text = " ".join(text.split())
    lock = " ".join(str(aspect or "").split())
    if lock:
        text = lock + " " + text
    return text
