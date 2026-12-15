"""找帧：从这一场的讲话里找出落脚点和三个发展点，再写成四张图的提示词。"""

from __future__ import annotations

import json
import re

BEAT_KEYS = ("landing", "turn1", "turn2", "turn3")
BEAT_SLOTS = (
    ("landing", "clip_image_last"),
    ("turn1", "narration_image"),
    ("turn2", "narration_image_last"),
    ("turn3", "zero_image"),
)
DEVELOP_SPEAK = "speak"
DEVELOP_PERFORM = "perform"
START_CLIP = "clip"
START_LAST = "last"
START_FRAME1 = "frame1"
START_FRAME2 = "frame2"
START_CHOICES = (
    (START_CLIP, "从首帧（Clip Last、Frame 1、Frame 2、Frame 3）"),
    (START_LAST, "从尾帧（Frame 1、Frame 2、Frame 3）"),
    (START_FRAME1, "从 Frame 1（Frame 2、Frame 3）"),
    (START_FRAME2, "从 Frame 2（只做 Frame 3）"),
)
_BEAT_STEPS = (
    ("landing", "clip_image_last", "Clip Last"),
    ("turn1", "narration_image", "Frame 1"),
    ("turn2", "narration_image_last", "Frame 2"),
    ("turn3", "zero_image", "Frame 3"),
)
_KEPT_BEFORE = {
    START_LAST: (("landing", "clip_image_last", "Clip Last"),),
    START_FRAME1: (
        ("landing", "clip_image_last", "Clip Last"),
        ("frame1", "narration_image", "Frame 1"),
    ),
    START_FRAME2: (
        ("landing", "clip_image_last", "Clip Last"),
        ("frame1", "narration_image", "Frame 1"),
        ("frame2", "narration_image_last", "Frame 2"),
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
    "turn3": "Draw the latest step, the moment closest to the landing, after the earlier steps.",
}


def normalize_develop(value) -> str:
    return value if value in (DEVELOP_SPEAK, DEVELOP_PERFORM) else DEVELOP_SPEAK


def normalize_start(value) -> str:
    """从哪一张已有的图接着做。认不出就从首帧，四张都生成。"""
    return value if value in {key for key, _label in START_CHOICES} else START_CLIP


def episode_start(value) -> str:
    """整集只允许从首帧，或从已经有的尾帧。Frame 1 / Frame 2 会改成从尾帧。"""
    start = normalize_start(value)
    return start if start in (START_CLIP, START_LAST) else START_LAST


def beat_steps_from(start) -> tuple:
    """这一次要生成的步骤。前面的图保留，不重新生成。"""
    skip = {START_CLIP: 0, START_LAST: 1, START_FRAME1: 2, START_FRAME2: 3}[normalize_start(start)]
    return _BEAT_STEPS[skip:]


def beat_kept_slots(start) -> tuple:
    """接着做之前，这场必须已经有的图。(角色, 场景字段, 显示名)。"""
    return _KEPT_BEFORE.get(normalize_start(start), ())


def beat_system(develop: str) -> str:
    """Strata 用的说明。说话动作不换地方；故事表演每个点都可以换一个镜头。"""
    develop = normalize_develop(develop)
    shared = (
        "You read one scene's spoken lines and name four still pictures. "
        "Reply with one JSON object only, no markdown. Keys: landing, turn1, turn2, turn3. "
        "Each value is one English sentence describing what that still picture shows. "
        "Do not add a person, a child, a crowd, or an animal who is not already in the start picture. "
        "Keep the same faces. "
        "landing: the moment the whole scene finally lands on. "
        "turn1, turn2, turn3: three moments of the development, in time order, all before the landing. "
        "Time order is turn1, then turn2, then turn3, then landing."
    )
    if develop == DEVELOP_PERFORM:
        return shared + (
            " The people are actors. They cross into the story and play its protagonists. "
            "They perform what the lines tell, inside that story. They do not sit and retell it. "
            "Each sentence names the story's own place and what the actors do there. "
            "Take the place from the lines: outdoors stays outdoors, an office stays an office, the wild stays the wild. "
            "Do not write them sitting in a room, on chairs, talking about the story. "
            "Each moment may be a new shot and a new story place, one scene change from the picture before it."
        )
    return shared + (
        " The people stay in the start picture and talk, like an interview or a host. "
        "They tell what the lines say. They do not act it out in another place. "
        "No scene change. Every moment is the same place."
    )


def beat_user(speak_action: str) -> str:
    text = " ".join(str(speak_action or "").split())
    return "Spoken lines:\n" + text


def parse_scene_beats(raw: str) -> dict:
    """Strata 的回复 → {landing, turn1, turn2, turn3}。缺一句就抛 ValueError。"""
    text = str(raw or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("没有找到落脚点和三个发展点")
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError("落脚点和发展点不是完整的 JSON") from exc
    if not isinstance(data, dict):
        raise ValueError("落脚点和发展点不是完整的 JSON")
    out = {}
    for key in BEAT_KEYS:
        val = " ".join(str(data.get(key) or "").split())
        if not val:
            raise ValueError(f"缺少 {key}")
        out[key] = val
    return out


def beat_camera_line(camera: str) -> str:
    from config_prompt import normalize_video_camera

    lines = {
        "wide": "Camera: a wide view, the people and the place together, not closer and not farther.",
        "push": "Camera: closer than Image 1, from far to near.",
        "pull": "Camera: farther than Image 1, so more of the place is in frame.",
        "track": "Camera: travel alongside the people and stay with them.",
        "arc": "Camera: turn partway around the people, one smooth move.",
    }
    return lines.get(normalize_video_camera(camera), "")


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
    Frame 3 带首帧、Frame 1、Frame 2 和尾帧。
    """
    if kind == "turn1":
        return ["start", "landing"]
    if kind == "turn2":
        return ["start", "frame1", "landing"]
    if kind == "turn3":
        return ["start", "frame1", "frame2", "landing"]
    return ["start"]


def beat_image_prompt(kind: str, sentence: str, *, two_frames: bool = False, develop: str = DEVELOP_SPEAK,
                      camera: str = "none", portraits=None, refs=None, aspect: str = "") -> str:
    """给生图用的英文提示。refs 是已经排好的场景图角色。portraits 是更后面的主角肖像。
    aspect 是项目画面比例，放在最前面。"""
    moment = " ".join(str(sentence or "").split())
    develop = normalize_develop(develop)
    if develop == DEVELOP_PERFORM:
        place = (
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
    else:
        place = (
            "Keep the same people, the same faces, the same clothes, and the same place. "
            "They are talking, like an interview. Do not cut to another place. "
            "Do not add a person, a child, a crowd, or an animal. "
            "Do not replace a protagonist with another person. "
            "Do not change their face, appearance, or clothes. "
        )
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
