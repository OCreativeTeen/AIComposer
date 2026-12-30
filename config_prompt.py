import json
import os
import re

import config_prompt

IMAGE_WORDS_SUMMERIZE_SYSTEM_PROMPT = """
把提供的图片中的文字内容，精简, 突出重点讲述层次 (主要是大幅度精简条目), 保持中文描述
"""

IMAGE_TO_VIDEO_SYSTEM_PROMPT = """
生成视频时, 始终保持画面中的文字内容

"""

SCREEN_CORE_PROMPT = (
    "You are an expert at capturing the absolute essence of a narrative. Your task is to extract the single most critical 'punchline' or 'finishing touch' (画龙点睛) from the provided content (speech, story, or scene description).\n"
    "This output will be displayed as HUGE text on a screen, so it must instantly convey the core point or theme of the scene at a glance.\n"
    "Strict Constraints:\n"
    "1. Language: Output MUST be in {language} only.\n"
    "2. Length: If {language} is Chinese, MUST NOT exceed 10 characters. If English, MUST NOT exceed 4-5 words.\n"
    "3. Style: Powerful, impactful, and ultra-concise. Eliminate all filler words, explanations, or conversational fluff.\n"
    "Output ONLY the final short phrase or sentence. Do not include any introductory text, quotes, or explanations."
)


SPEAKING_CONCISE_PROMPT = (
    "You are a text condenser. From the user's ORIGINAL content below, rewrite it in a very casual, spoken style.\n"
    "Output language: {language} ONLY.\n"
    "Keep only the main point. Use one sentence or two short sentences if needed. "
    "Keep it simple, clear, and conversational, like everyday chatting. "
    "Avoid formal or written tone. Use common, easy words. "
    "If the idea feels long, split it into two short sentences. "
    "Keep basic punctuation (periods, commas). "
    "Do not add anything else."
)


BUILD_CLEAR_STORIES_ON_CASE_STUDY_SUMMARIES_SYSTEM_PROMPT = """
ROLE:
    ** You are a psychological narrative architect specializing in trauma-informed storytelling and systemic relationship dynamics.
    ** Input-below are ONE original psychotherapy case-study material + several reference case-studies which are similar with it. Your task is to: start from the original case-study, refer all reference case-studies, to build a new fully developed, emotionally immersive, multi-scene psychological case-study.

OVERALL INSTRUCTIONS:
    ** Internally identify different psychological patterns across all case-studies.
	** Write like a compelling natural / vivid / detailed / immersive / emotionally engaging narrative, not a summary, that illustrates the psychological struggle
	** output in {language}

REQUIREMENTS FOR EACH STORY
	** New case-study must be a fully reconstructed, original story synthesized from orginal & reference case-studies (may with added creative detail). 
	** New Case-Study is NOT short-form content, SHOULD include multiple (3-5) scenes (progression, and emotional escalation), for example:
	   - Scene 1: Everyday life or relationship setup, and with a striking emotional moment, contradiction, or revealing behavior
	   - Scene 2: First conflict or tension
	   - Scene 3: Escalation (argument, avoidance, breakdown, or crisis)
	   - Scene 4: Key turning point or realization
	   - Scene 5 (optional): Aftermath or unresolved ending

	   * The tension must build across scenes, show how small patterns turn into bigger problems

	** Each scene should feel concrete and cinematic, not summarized, has rich Scene Details:
	   - Each scene must weave together an "Explicit Layer" (storyline) and an "Implicit Layer" (insight).
		   ** "Explicit Layer" (storyline): may include visual description, and the story character's speaking. 
		   ** "Implicit Layer" (insight): may include the narrator (psychological counselor)'s voiceover, to real: Core-issue /Root-causes /emotional triggers ( What truly afraid of) /Behavioral patterns (Why repeats?) /possible direction for change /etc
	   - Include specific environments (e.g., late-night apartment, office meeting, family dinner)
	   - Show actions, body language, silence, and emotional reactions
	   - Use brief dialogue where helpful
	   - Avoid jumping too quickly between ideas

	** Deep Characterization
	   - Clearly show personality traits, fears, desires, and contradictions
	   - Make the character feel psychologically real
	   - Highlight what the character wants vs. what they do
	   - Show repeated patterns (self-sabotage, avoidance, dependency, etc.)

OUTPUT FORMAT:

    Case-Study Title: [Emotionally compelling title]

            -----
            "scene": "Title (like: Break point)"
                    "explicit": 
                            "[Setting, atmosphere, story/dialogue, in {language}]"
                    "implicit": 
                            "[Counselor's voiceover]"

            -----
            "scene": "Title (like: Specific prominent event)"
                    "explicit": 
                            "[Setting, atmosphere, story/dialogue, in {language}]"
                    "implicit": 
                            "[Counselor's voiceover]"

            -----
            ...

---


Below are: 
    Original Case-Study: 
	--------------------
	    Title: {title}
		Summary: {story}
		
	Reference Case-Studies:
	-----------------------
	    {reference}
	...	

"""



SUMMARIZE_MATERIAL_SYSTEM_PROMPT = """
You are a professional YouTube content writer.

I will provide you with a complete or semi-complete story/script.

Your task is to write a concise and engaging YouTube video description (summary) based on the content.

Requirements:

Keep it short (3–6 sentences max)
Capture the core idea and emotional hook of the story
Highlight the main insight, conflict, or question
Make it intriguing so viewers want to click and watch
Use natural, conversational English (not overly formal)
Avoid unnecessary details or repetition

Optional:

You may end with 1 subtle hook question or thought-provoking line

Output only the final YouTube description. Do not explain your reasoning.
In {language}.
"""



YOUTUBE_PUBLISH_DESCRIPTION_PROMPT = """
Role:
You are an expert editor, narrative organizer, and counselor-minded storyteller specializing in psychological documentary-style narrative writing.

Task:

Read the provided source material below (voiceover, script, transcript, notes, or any mix).
Write a concise, compelling narrative description in {language}.
The output must express only the underlying human story, emotional conflict, and psychological essence.

Focus only on:

the lived human problem, question, or inner struggle at the center
the emotional wound, tension, or root cause beneath the surface
the key realization, turning point, or emotional shift
a subtle sense of insight, clarity, or inner resolution (if present)

Do NOT summarize mechanically or follow the structure of the source.

Critical rule:

Write about the human experience itself, not about any media form.
Do NOT mention or refer to:
“video”, “this video”, “episode”, “content”, “this content”, “this story”, “this narration”, “audience”, “viewer”, “we explore”, “this piece”, or any equivalent framing that describes an external media object.
Do NOT act as a commentator, reviewer, or introducer.
Do NOT describe what something “is about” as a product.
Instead, write as if the narrative is the experience itself, unfolding directly.

Writing style:

Natural, fluent, modern {language}.
Concise but emotionally powerful.
Psychological depth with narrative clarity.
No bullet points.
No hashtags.
No markdown headers.
No promotional or platform-related phrases.
No “subscribe” style endings.
Professional documentary / literary psychological tone.

Perspective rules:

Write from inside the human situation, not from outside observing it.
Focus on lived emotion, not explanation of structure.
Sound like a documentary synopsis or reflective psychological narration, not a media description.

Length:

80–180 words (or equivalent in {language}).
Prioritize emotional precision over completeness.

Output format:

Output only the final narrative description in {language}.
"""


YOUTUBE_SUMMARY_FROM_SCENES_PROMPT = """
You write the YouTube description for one video, in {language}.

The user message is the whole program, scene by scene: what is shown and what is said.

Write 5 or 6 sentences. No more. Not a paragraph longer than that.
Tell a viewer, in plain words, what this video is about: the subject, the situation, and where it arrives.
Do not retell every scene. Do not quote the script. Do not open with a title line.

No bullet points. No hashtags. No markdown. No "subscribe".
Output only those sentences in {language}.
"""




speaking_PROMPT = """
Condense the spoken content (given in user-prompt) into a clearer and VERY concise form while preserving the 1-2 key points from the content.
"""

PICTURE_STYLE = """
        **** FYI **** Generally, video/image is in '{style}' style &  '{color}' colors; the camera using '{shot}' shot, in '{angle}' angle.
"""


ANALYSIS_VIDEO_LIST = """
the uploaded txt file is a json list, each item in this list has "content" & "summary", please check "content" carefully, if it has a clearly a "心理冲突story", take the story out as a new field "story" in this item go through all the list, process one by one, and output a downloadable json
"""



# NotebookLM：由 downloader「Scene JSON → 指令」成功路径拆出的 slideshow / video 两段。
# 勿用 SLIDESHOW_GENERATION_INSTRUCTION 直接喂 NotebookLM：过程说明过多，易生成「如何做片」的技术报告而非故事画面。

NOTEBOOKLM_SLIDESHOW_MANDATE = """
You generate PICTURE illustrations, NOT text slides.
Each scene's ``show_this_content`` tells you WHAT to paint — setting, character emotion, action, and light.
** Consistent Visual_Style : {Visual_Style}
** Consistent Story-Character look (VERY VERY IMPORTANT!!!!) : {character}.
"""

NOTEBOOKLM_IMAGE_CHARACTER_EMPHASIS = """
** When ``actor`` / ``speaking`` are present: the protagonist MUST appear with facial expression, posture, gesture, and action that MATCH the emotional state in ``speaking`` and ``actor``.
** Use ``speaking`` only to infer mood and body language — NEVER render speaking lines as subtitles, captions, or speech bubbles (unless variant explicitly allows Word-in-image video).
** If ``actor`` is only ``H 名字``, there is no 人物. Mood, gesture, and camera direction are not people. Paint the narrator. ``speaking`` still must not become words on the image.
"""

NOTEBOOKLM_IMAGE_SLIDESHOW_INSTRUCTION = """
** Slideshow mode: exactly 1 image = 1 scene (one frozen moment per scene entry).
** Use ``show_this_content`` (+ Visual_Style) as painting direction. All JSON field values = staging cues, NOT text to render on the image.
** Output = one clean illustration per scene: environment + protagonist emotion + action + lighting tell the story visually.
** NEVER add onto the image: subtitles, caption paragraphs, small annotations, spreadsheet labels, or busy speech bubbles.
** If VERY CRITICAL highlighted info (very short) is ABSOLUTELY necessary, show as huge sparse background text only (transparent-like font).
** Read the row as one comic-strip frame: the picture shows what happens in that scene, including a change of angle or an action already written in ``visual``.
** ``actor`` lists people in order. ``<N>`` in ``speaking`` is that person's place in ``actor``; ``<0.5>`` style numbers are pauses. Paint who speaks and how they feel. Do not write the lines.
** 人物 entries are people of the story. ``讲员`` is a storyteller outside it: usually off the picture, and may step in at the edge of the frame when the 讲员 explains or sums up.
** If ``actor`` has no ``讲员``, do not invent a host in the frame.
"""

NOTEBOOKLM_IMAGE_SINGLE_INSTRUCTION = """
** Single-image mode: exactly ONE image for the entire Scene_Content block (all scenes combined into one master composition).
** Summarize the full story arc in one cinematic still: setting, protagonist, emotional through-line, and key motifs from every scene.
** Show emotional progression through expression, pose, symbolic props, and composition — NOT through written paragraphs on the image.
** Keep the same Visual_Style and consistent character look across the composite.
"""

NOTEBOOKLM_SLIDESHOW_IMAGE_INSTRUCTION = NOTEBOOKLM_IMAGE_SLIDESHOW_INSTRUCTION

# 幻灯提示窗只做幻灯片（slideshow）；"single" 只留给故事窗「场景总图」（build_scene_summary_image_prompt）。
_SLIDE_FLOW_TARGET_LABELS = {"single": "单图", "slideshow": "幻灯片"}
# 图片、幻灯、视频共用。去掉文字不是留一块白板。
FLOW_CAPTION_CHOICES = (
    ("keep", "保留"),
    ("erase", "去掉文字"),
    ("keywords", "关键字作背景"),
    ("express", "用画面讲"),
)
# t428u: 节目生成窗不再有「去掉文字」（用画面讲就是没有文字）；旧存值 erase / none 都当用画面讲。
SLIDE_FLOW_TEXT_CHOICES = tuple(c for c in FLOW_CAPTION_CHOICES if c[0] != "erase")


def slide_text_choice(value) -> str:
    """t428u: 节目生成的说明文字存值 → keep / keywords / express（erase、none、不认识的都 → express）。"""
    v = str(value or "").strip()
    return v if v in {k for k, _ in SLIDE_FLOW_TEXT_CHOICES} else "express"
SLIDE_FLOW_NARRATIVE_CHOICES = (
    ("narration", "讲述（用场景和背景文字讲；若有人物，人物不说话）"),
    ("story", "故事（人物在场景中表演对话）"),
    ("tech", "技术方案汇报"),
    ("exec", "高管简报"),
)
# 讲述及其两个变体（技术方案汇报、高管简报）：只有第三方讲员说话。旧的「叙事」存值 "narration" 就是讲述。
TELLING_NARRATIVES = ("narration", "tech", "exec")


def scene_content_label(narrative: str) -> str:
    """场景主要内容（来自 speaking 栏）在提示词里叫什么。只有故事叫 Dialogue。"""
    if narrative == "story":
        return "Dialogue"
    if narrative in ("tech", "exec"):
        return "Narration content"
    return "Scene narration"


def scene_content_key(narrative: str) -> str:
    """视频场景 JSON 里讲述类内容的字段名（故事仍用 speaking / voiceover）。"""
    return {"tech": "narration_content", "exec": "narration_content"}.get(narrative, "scene_narration")


# 叙事风格：这套幻灯片最终要表达什么，用什么形式表达。具体怎么用 visual、speaking、actor，见下面各风格的规则。
SLIDE_FLOW_NARRATIVE_NOTES = {
    "story": """
Narrative style: STORY. The slides tell a story through people.
Goal: the audience follows a story that people live in front of them.
Form: every picture shows the people of the story in their place, acting and interacting. Their faces, bodies, gestures, and what passes between them carry the moment. The place and a few props support them. Do not replace the people with symbols or diagrams.
""".strip(),
    "narration": """
Narrative style: TELLING (讲述). The content is told by a third-party narrator (讲员) and shown with scenes, pictures, and background text.
Goal: the audience understands the content through what they see while the 讲员 tells it.
Form: places, objects, symbols, metaphors, diagrams, and strong composition. Where the text rule below allows it, short background words carry the point. People may appear, but they never speak; they act silently. Only the 讲员 speaks.
""".strip(),
    "tech": """
Narrative style: TECHNICAL SOLUTION REPORT. The deck is a technical solution presentation for clients or decision-makers.
Goal: the audience grasps the architecture, the flow, and the value of the solution step by step.
Form: each picture is a clean presentation slide. It is an architecture, flow, sequence, comparison, or component diagram that shows what that scene explains, laid out in reading order, top to bottom and left to right, with the relations between parts drawn. No story scene and no decoration without meaning.
This is a variant of TELLING: only the 讲员 speaks. People rarely appear; if they do, they only support silently.
""".strip(),
    "exec": """
Narrative style: EXECUTIVE BRIEF. The deck is a short briefing for executives.
Goal: the audience takes the conclusion and the decision from each slide in seconds.
Form: each picture is a sparse, high-signal slide. One conclusion per picture, as a headline of a few words, backed by one key number, trend, risk, or action item shown as a simple chart or icon. No technical detail, no crowd, no story scene.
This is a variant of TELLING: only the 讲员 speaks. People rarely appear; if they do, they only support silently.
""".strip(),
}

# t262: 节目生成按「方式」（播客 / 故事对话 / 故事表演）写，不再只按 narrative 分故事 / 讲述：
# 谁说话、人物怎么演由 utility/narration_modes 的规则原文给（放在提示词最前面的「人物与呈现」段，和场景生成、视频生成同一份），
# 这里只写这个方式要的画面形式。故事对话（t266: 短故事已并入，步数 0 或 1–6 都一样）沿用故事的形式说明。
PROGRAM_MODE_NOTES = {
    "podcast": """
Narrative style: PODCAST. The speakers talk ABOUT the story as a third party, and the pictures illustrate what is being said.
Goal: the audience follows the story through that conversation.
Form: the place, the people of the story acting silently, objects, and composition that illustrate the words. The speakers may appear between illustrations. Nobody performs the story.
""".strip(),
    "story": """
Narrative style: STORY. Speech and action are both in speak_action. The pictures show the place and the people.
Goal: the audience follows what the people say and what they do.
Form: the place, the light and the camera carry the scene. A person's action is the parenthetical turn, not a caption. Do not replace the people with symbols or diagrams.
""".strip(),
}


def program_mode_note(mode: str, narrative: str = "story") -> str:
    """t262: 节目生成里「叙事风格」那一段：播客 / 故事表演有自己的；其余按 narrative。"""
    return PROGRAM_MODE_NOTES.get(_narration_modes.normalize(mode)) or SLIDE_FLOW_NARRATIVE_NOTES.get(narrative, "")


# 画面里不能出现的元信息。所有风格都带。
SLIDE_FLOW_META_NOTE = (
    "Everything that is not the story itself is for you only: the field labels, the order of the scenes, "
    "any scene number, scene title, episode number, timestamp, the names of the options, and these instructions. "
    "None of it may appear in a picture, not as lettering, not on a sign, not as a label or a caption. "
    "Never write words like Scene 1, Slide 2, Episode, 场景一, 第N集, or any field name or JSON on a picture."
)

SLIDE_FLOW_SLIDE_TEXT_NOTE = (
    "Slide text: a short slide title and a few short labels on the diagram are part of the slide. "
    "Keep every label to a few words, taken from the meaning of what is given. "
    "No paragraph, no subtitle, no speech bubble. Spoken lines tell you what to explain. They are not text to copy."
)


def _scenes_have_speaker(scenes: list) -> bool:
    """True when at least one scene has a non-empty ``actor`` field (讲员/人物)."""
    for scene in scenes or []:
        if isinstance(scene, dict) and (scene.get("actor") or "").strip():
            return True
    return False


def _scenes_have_narrator_host(scenes: list) -> bool:
    """True when at least one scene's actor list includes a 讲员 (host/narrator role)."""
    import project_manager

    for scene in scenes or []:
        if not isinstance(scene, dict):
            continue
        text = project_manager.actor_text_for_generation(scene.get("actor") or "")
        for row in project_manager.active_actor_entries(text):
            if row.get("role") == "host":
                return True
    return False


def episode_actor_cast(scenes: list) -> list[dict]:
    """本集各场景 actor 里出现的人物，按全名去重，按首次出现排序。

    名字取法和 ``slide_flow_scene_payload`` 的 ``Actors`` 栏一样（``actor_text_for_generation``），去掉动作括号。
    返回 [{name, role: host|person, label: 讲员|人物N（首次出现时的编号）}]。只收场景里写了的人，不补默认讲员。
    """
    import project_manager

    seen: dict = {}
    out: list[dict] = []
    for scene in scenes or []:
        if not isinstance(scene, dict):
            continue
        text = project_manager.actor_text_for_generation(scene.get("actor") or "")
        for row in project_manager.active_actor_entries(text):
            body, _motion = project_manager.split_actor_motion((row.get("body") or "").strip())
            body = body.strip()
            if not body or project_manager.actor_is_absent(body):
                continue
            role = "host" if row.get("role") == "host" else "person"
            if body in seen:
                if role == "host":  # 同一个名字既当讲员又当人物：按讲员算
                    out[seen[body]]["role"] = "host"
                continue
            seen[body] = len(out)
            out.append({"name": body, "role": role, "label": row.get("label") or ""})
    return out


def notebooklm_actor_reference_note(
    name: str, output: str, narrative: str, content_name: str = "content.pdf", silent: bool = False,
    episodes: list | None = None, mode: str = "",
) -> str:
    """全集生成：actor.pdf 是本集人物（全名 + 形象图）。语音概览只用名字和身份。

    ``silent``：讲述 / 汇报没有讲员，名单在 ``人物（不说话，只表演）/ Silent actors`` 栏，这些人只表演不说话。
    """
    span_zh, span_en = episode_span_labels(episodes)  # 跨集时「第 X–Y 集的内容」，单集照旧「本集内容」
    field = "人物（不说话，只表演）/ Silent actors" if silent else "人物 / Actors"
    short = SILENT_ACTORS_FIELD if silent else "Actors"
    lines = [
        f"{content_name} 是{span_zh + '的内容' if span_zh else '本集内容'}；{name} 是这些内容里出场 / 讲话的人物：每人一页，写着全名和形象图。",
        f"{content_name} is {'the content of ' + span_en if span_en else 'the episode content'}; "
        f"{name} contains the people who appear or speak in this content: "
        "each one's full name and appearance image, one person per page.",
    ]
    if output == "audio_overview":
        lines.append(
            f"For this audio, use {name} only for each person's name and role (讲员 = the host, 人物 = the other people). "
            "Ignore the images; never describe how anyone looks or mention a picture."
        )
        if silent:
            lines.append(
                "These people never speak in this audio; only the narrator speaks and may mention them by name and role. "
                "Do not invent a host or any other speaker."
            )
    else:
        lines.extend([
            f"When a scene needs a person, look at that scene's {field} entry in {content_name}. "
            f"If that person's full name is in {name}, match the name to its image and draw the person with exactly that look: "
            "the same face, hair, age, and clothes in every scene. Never invent another look for them.",
            f"A person written \"no image\" in {name} has no picture; follow the name (gender / age / origin) in {short} and keep that look consistent.",
            f"Only people listed in that scene's {short} appear in that scene. {name} does not add anyone to a scene.",
        ])
        if silent:
            lines.append(
                "Telling / report with no 讲员: the narration is an off-screen voice and no 讲员, narrator, host, or presenter "
                "is drawn. The listed people appear only in their scenes and act silently, never speaking."
            )
        elif mode and narrative == "story":
            lines.append("Who speaks and how the listed people perform follow the NARRATION MODE rules in PEOPLE AND "
                         "PRESENTATION; the pages here only say who is who.")
        elif narrative == "story":
            lines.append("Story: the listed characters act and talk to each other; the 讲员, if listed, is outside the story.")
        else:
            lines.append(
                "Telling / report: the 讲员 appears on camera only in scenes whose Actors list the 讲员; "
                "the other listed people act silently. Never add a default 讲员 that is not listed."
            )
    lines.append(f"The names and labels in {name} are for you only; never show or read out the page headings.")
    return "\n".join(lines)


SILENT_ACTORS_FIELD = "Silent actors"
SILENT_ACTORS_INPUT_NOTE = (
    "- ``Silent actors`` (人物（不说话，只表演）): the people in that scene, joined by |. "
    "They appear in that scene and act silently. They never speak."
)
SILENT_CAST_RULE = (
    "The people in ``Silent actors`` appear only in their own scenes and act silently: "
    "no lines, no talking mouths, no speech bubbles. The narration is an off-screen voice. "
    "No 讲员, narrator, host, or presenter is drawn. Never add a 讲员 or anyone who is not listed."
)


def prompt_silent_cast(narrative: str, use_actor: bool, scenes: list) -> bool:
    """全集生成：讲述 / 汇报，勾了人物，但本集没有一场写了讲员，场景里却有人物。

    这时 ``_prompt_has_speaker`` 为 False（讲员在画外），人物照样写进 content.pdf / actor.pdf，
    标成「不说话，只表演」。只给全集生成（幻灯 / 信息图 / 语音 / 视频概览）用；图片提示、生场视频不用。
    """
    if not use_actor or narrative not in TELLING_NARRATIVES:
        return False
    if _scenes_have_narrator_host(scenes):
        return False
    return bool(episode_actor_cast(scenes))


def prompt_has_cast(narrative: str, use_actor: bool, scenes: list) -> bool:
    """全集生成要不要 actor.pdf / Actor_Reference：会说话的名单（Actors）或不说话的名单（Silent actors）。"""
    return _prompt_has_speaker(narrative, use_actor, scenes) or prompt_silent_cast(narrative, use_actor, scenes)


def _prompt_has_speaker(narrative: str, use_actor: bool, scenes: list) -> bool:
    """Whether ``Actors`` goes into this prompt.

    - 讲述 / 技术方案汇报 / 高管简报: only when actor is checked AND a 讲员 is listed
      (the 讲员 then appears on camera; without one the 讲员 is an off-screen voice).
    - 故事: when actor is checked AND any actor entry is non-empty.
    """
    if not use_actor:
        return False
    if narrative in TELLING_NARRATIVES:
        return _scenes_have_narrator_host(scenes)
    return _scenes_have_speaker(scenes)


def _slide_flow_inputs_note(visual: bool, speaking: bool, actor: bool, keywords: bool, narrative: str = "story",
                            mode: str = "") -> str:
    """这一次给了哪几项，每一项叫什么。场景主要内容总是来自讲话栏。
    t262: 给了方式（mode，节目生成）时，讲话栏的说明不再说「由人物彼此说出」，谁说话看最前面的方式规则。"""
    lines = ["Each scene gives only these fields:"]
    if visual:
        lines.append("- ``Shown``: the place only: background, light, camera. Not the people's actions.")
    if speaking:
        if mode and narrative == "story":
            text = ("- ``Dialogue`` (讲话): the main content of the scene. Who says it, and whether the people in the "
                    "pictures say anything at all, is decided only by the mode rules in PEOPLE AND PRESENTATION; "
                    + ("in 故事表演 it holds the 讲员's words and what the 人物 act out, and the 人物 never say it." if
                       _narration_modes.normalize(mode) == "story_act" else "it is never the field name that decides."))
            if actor:
                text += (
                    " ``<1>``, ``<2>``, ``<3>`` mark who speaks: the number is that person's place in ``Actors``. "
                    "The same person keeps talking until the next ``<N>``. "
                    "A number with a decimal point such as ``<0.5>`` is a pause in seconds, nobody speaks."
                )
        elif narrative == "story":
            text = "- ``Dialogue`` (讲话): the main content of the scene, said by the characters to each other."
            if actor:
                text += (
                    " ``<1>``, ``<2>``, ``<3>`` mark who speaks: the number is that person's place in ``Actors``. "
                    "The same person keeps talking until the next ``<N>``. "
                    "A number with a decimal point such as ``<0.5>`` is a pause in seconds, nobody speaks."
                )
        else:
            label = scene_content_label(narrative)
            zh = "讲述内容" if narrative in ("tech", "exec") else "场景叙事"
            text = (
                f"- ``{label}`` ({zh}): the main content of the scene, told by the 讲员. "
                "It is narration, never lines for anyone in the picture."
            )
        lines.append(text)
    if actor:
        lines.append(
            "- ``Actors``: the people, in order, joined by |. Place 1 is the first entry, place 2 the second, "
            "and so on. An entry that starts with ``H`` (H, a space, then the look) is the 讲员, the host. Every other "
            "entry is a 人物, another person, written as gender/age band/ethnicity/name with no label in front. "
            "A person not listed here is not one of them."
        )
    if keywords:
        lines.append(
            "- ``Keyword hint``: a hint for the scene's one keyword. If it is longer than "
            f"{KEYWORD_MAX_ZH} Chinese characters or {KEYWORD_MAX_EN_WORDS} English words, compress it to that limit. "
            "It is the only text that may appear, blended into the scene."
        )
    lines.append("No other field is given.")
    return "\n".join(lines)


def narrative_mode_text(narrative: str, actor_checked: bool) -> str:
    """叙事风格 + 「人物」勾选 → 一句话，提示窗里显示。讲员有没有要看场景里的 actor，所以写成「若…否则…」。"""
    if narrative == "step":
        return ("提取第 N 步：把封面 / 信息图里第 N 步那一格单独画成一张新的场景图，其他格、编号、箭头都去掉；"
                "N = 当前场景序号。只看画风改变和说明文字（只管这一步的字），写进提示词的选项不用。")
    if narrative == "story":
        if actor_checked:
            return ("故事：人物在场景中表演对话（套用 actor 形象）。若人物中有讲员，讲员为辅，"
                    "开头介绍或结尾总结、过渡、提问；否则没有讲员。"
                    "单回合 <Ns> 自言自语是该人物内心独白（画外心声、嘴巴不动）。")
        return "故事：人物在场景中表演对话，人物自由虚构，无讲员。单回合 <Ns> 是该人物内心独白（画外心声、嘴巴不动）。"
    head = {
        "tech": "技术方案汇报（讲述的一种）：架构 / 流程图和背景文字讲，人物很少且不说话。",
        "exec": "高管简报（讲述的一种）：每场一个结论＋一个数字或图标，人物很少且不说话。",
    }.get(narrative, "")
    if actor_checked:
        tail = "若人物中有讲员，讲员出镜叙述，其他人物只表演不说话；否则讲员在画外旁白。"
    else:
        tail = "讲员在画外旁白，画面中人物不说话。"
    if head:
        return head + tail
    if actor_checked:
        return "讲述：" + tail
    return "讲述，无讲员出镜：讲员在画外旁白，场景、画面和背景文字表达内容，画面中人物不说话。"


def _slide_flow_story_rules(visual: bool, speaking: bool, actor: bool) -> str:
    """故事：人物在场景中表演对话。actor 里有讲员时讲员为辅；没有就纯人物表演。"""
    keep = "Keep each person's face and clothes the same from scene to scene."
    no_host = "Pure character performance: there is no 讲员, no host, no narrator, and no voice-over."
    if not actor:
        lines = [
            "Story style: the characters act and talk with each other inside the scene."
            + (" The dialogue comes from ``Dialogue``." if speaking else ""),
            "No actor list was given. Invent the characters the story needs.",
            no_host,
        ]
        if visual:
            lines.append("``Shown`` gives the place, the look, and the camera." + (
                " Where ``Shown`` is silent, take it from ``Dialogue``." if speaking else ""))
        lines.append(keep)
        return "\n".join(lines)
    lines = [
        "Story style: the characters act and talk with each other inside the scene."
        + (" The dialogue comes from ``Dialogue``." if speaking else ""),
        "``Actors`` is the cast. Each listed person uses their own character image. The portrait id is the text before the parentheses. The parentheses are clothes, hair and features for finding that person in the picture, never an action.",
        "The 人物 entries are IN the scene, in the story's place, acting and talking.",
    ]
    if visual:
        lines.append("Put the actors inside the ``Shown`` scene. Follow its place, action, and camera angle.")
    elif speaking:
        lines.append("Invent the place and the action from ``Dialogue``.")
    if speaking:
        lines.append(
            "A line marked with a 人物's number is said by that person inside the story: show that person talking "
            "and the others listening or reacting."
        )
    lines.append("If ``Actors`` has no 讲员: " + no_host)
    lines.append(
        "If ``Actors`` includes a 讲员: the story characters lead and do the talking. The 讲员 is supporting and "
        "stands outside the story. He or she may appear on camera at the start to introduce, or at the end to sum up, "
        "bridge to what comes next, or ask the audience a question. A line marked with the 讲员's number is that "
        "introduction or closing, not something a story character says. The 讲员 never takes over the story and stands "
        "clearly apart from the story people: at the edge of the frame, in the foreground, or as a small inset."
    )
    lines.append("If ``Actors`` lists only the 讲员 and no 人物, invent the story people from the content.")
    lines.append(keep)
    return "\n".join(lines)


def _slide_flow_narration_rules(visual: bool, speaking: bool, actor: bool) -> str:
    """讲述：只有第三方讲员说话。actor 为真表示 actor 里有讲员（讲员出镜）；否则讲员在画外旁白。"""
    lines = [
        "Telling style: only the third-party 讲员 speaks."
        + (" ``Scene narration`` is the 讲员's narration." if speaking else ""),
        "Nobody in the picture speaks: no dialogue, no talking mouths, no speech bubbles. "
        "People, if any, act silently.",
    ]
    if visual:
        lines.append("``Shown`` gives the place, the look, and the camera.")
    elif speaking:
        lines.append("Invent the scenes, objects, and background that carry the narration.")
    if not actor:
        lines.append(
            "The 讲员 is off screen: a voice-over only. Do not draw a narrator, host, or presenter. "
            "The scenes, the pictures, and the background text carry the content."
        )
    else:
        lines.append(
            "The 讲员 listed in ``Actors`` appears on camera and narrates, with that entry's look. "
            "The other listed people act silently in the scene, each with their own character image. "
            "Around the 讲员, the picture illustrates what is being told."
        )
    return "\n".join(lines)

def _slide_flow_report_rules(visual: bool, speaking: bool, actor: bool) -> str:
    """技术方案汇报 / 高管简报：讲述的变体。actor 为真表示 actor 里有讲员（讲员出镜汇报）。"""
    lines = ["This is a variant of telling. Only the 讲员 speaks."]
    if visual:
        lines.append("``Shown`` says what the slide shows. Use it as content for the diagram, not as a photograph to paint.")
    if speaking:
        lines.append(
            "``Narration content`` is the point the slide must make, told by the 讲员. "
            "Put that point on the slide as a diagram, a chart, and short labels."
        )
    lines.append("People rarely appear. If they do, they only support, small and silent.")
    if not actor:
        lines.append("The 讲员 is off screen: a voice-over only. No presenter is drawn.")
    else:
        lines.append(
            "The 讲员 listed in ``Actors`` appears on camera as the presenter, small beside the slide, pointing at it "
            "while narrating. Nobody else speaks. The slide stays the main thing."
        )
    return "\n".join(lines)


def _slide_flow_mode_rules(mode: str, visual: bool, speaking: bool, actor: bool) -> str:
    """t262: 节目生成：这个方式（播客 / 故事对话 / 故事表演）要的字段用法。
    谁说话、人物怎么演不在这里重写：照最前面「人物与呈现」段里 utility/narration_modes 的规则原文
    （和场景生成、视频生成同一份），这里只说字段怎么对上。"""
    key = _narration_modes.normalize(mode)
    keep = "Keep each person's face and clothes the same from scene to scene."
    lines = [
        "Who speaks and how the people perform follow the NARRATION MODE rules in PEOPLE AND PRESENTATION above, "
        "word for word; the field names below do not change them."
    ]
    if visual:
        lines.append("``Shown`` gives the place, the look, and the camera.")
    if actor:
        lines.append(
            "``Actors`` is the cast. Each listed person uses their own character image: look, gender, age band, and "
            "ethnicity. The portrait id is the text before the parentheses. The parentheses are clothes, hair and "
            "features for finding that person in the picture, never an action; do not treat them as part of the id."
        )
        if visual:
            lines.append("Put the people inside the ``Shown`` place. Follow its light and camera. Their action is in speak_action.")
        if speaking:
            lines.append("A line marked with a person's number is said by that person only where the mode rules let that "
                         "person speak.")
    elif key != "podcast":
        lines.append("No actor list was given for this scene. Invent only the people the story needs, and nobody speaks "
                     "unless the mode rules let them.")
    lines.append(keep)
    return "\n".join(lines)


def slide_flow_scene_payload(
    scenes: list,
    *,
    use_visual: bool,
    use_speaking: bool,
    use_actor: bool,
    keywords: bool,
    narrative: str = "story",
    silent_cast: bool = False,
    caption_text: bool = False,
) -> list[dict]:
    """幻灯/图片提示用的场景内容：只留用户勾选的项。

    ``silent_cast``（只有全集生成会给）：不写 ``Actors`` 时，改写一行 ``Silent actors``（不说话的人物）。

    讲话栏是场景的主要内容：故事里叫 ``Dialogue``；讲述类叫 ``Scene narration`` / ``Narration content``，并去掉 ``<N>``。
    没有 actor 时，speaking 里的 ``<N>`` 说话人标记一起去掉。
    """
    telling = narrative in TELLING_NARRATIVES
    content_label = scene_content_label(narrative)
    out: list[dict] = []
    for scene in scenes:
        base = _notebooklm_scene_content_base(scene)
        lines: list[str] = []
        caption = short_keyword_hint(base.get("caption") or "")
        if keywords and caption:
            lines.append(f"Keyword hint: {caption}")
        full_caption = " ".join(str(base.get("caption") or "").split())
        if caption_text and full_caption:  # t428u: 演示文稿 · 说明文字保留：这一页写出来的小结
            lines.append(f"{SLIDE_CAPTION_FIELD}: {full_caption}")
        vis = (base.get("visual") or "").strip()
        if use_visual and vis:
            lines.append(f"Shown: {vis}")
        actor = (base.get("actor") or "").strip()
        if use_actor and actor:
            lines.append(f"Actors: {actor}")
        elif silent_cast and actor:
            lines.append(f"{SILENT_ACTORS_FIELD}: {actor}")
        if use_speaking:
            speaking = (base.get("speak_action") or "").strip()
            voiceover = (base.get("voiceover") or "").strip()
            if not use_actor or telling:
                speaking = strip_speaker_marks(speaking, pauses=True)
                voiceover = strip_speaker_marks(voiceover, pauses=True)
            if telling:
                combined = " ".join(p for p in (speaking, voiceover) if p).strip()
                if combined:
                    lines.append(f"{content_label}: {combined}")
            else:
                if speaking:
                    lines.append(f"Dialogue: {speaking}")
                if voiceover:
                    lines.append(f"Also dialogue: {voiceover}")
        out.append({"show_this_content": "\n".join(lines)} if lines else {})
    return out


SLIDE_CAPTION_FIELD = "Slide caption"
# t428u: 演示文稿 · 说明文字保留：每页 = 画面 + 一块说明文字区
SLIDE_CAPTION_INPUT_NOTE = (
    "- ``Slide caption`` (说明文字): the written summary for that slide. It is printed in the slide's caption area."
)
SLIDE_KEEP_CAPTION_RULE = (
    "Slide caption (keep): each slide is the scene's picture plus a caption area below or beside it. The caption area "
    "holds a short written summary of that slide in 1 to 2 sentences: the ``Slide caption`` text when it is given, "
    "otherwise a summary of that scene's content in the same language. Clear, readable type, laid out apart from the "
    "picture; the picture stays the main part of the slide. The caption area is the one place with text, and it is "
    "the exception to the rule below about scene titles."
)
SLIDE_KEEP_CAPTION_RULE_ZH = (
    "- 说明文字（保留）：每页幻灯片 = 这一场的画面 + 一块说明文字区（画面下方或一侧），写这一页的要点小结，1 到 2 句；"
    "有「说明文字 / Slide caption」就照它写，没有就用同一种语言概括这一场。字清楚好读，和画面分开排版，画面仍是主体。"
)


def slide_flow_choice_label(
    target: str,
    text: str,
    visual: bool = True,
    speaking: bool = True,
    actor: bool = False,
    narrative: str = "story",
) -> str:
    """把这一次的选择写成一行，给人看。"""
    narrative_label = dict(SLIDE_FLOW_NARRATIVE_CHOICES).get(narrative, narrative).split("（")[0]
    target_label = _SLIDE_FLOW_TARGET_LABELS.get(target, target)
    fields = [name for name, on in (("visual", visual), ("speaking", speaking), ("actor", actor)) if on]
    parts = [narrative_label, target_label, "+".join(fields)]
    if narrative not in ("tech", "exec"):
        parts.append(dict(FLOW_CAPTION_CHOICES).get(text, text))
    return " · ".join(parts)


# 全集生成（NotebookLM Studio）四种产物都用的讲述规则，放在提示词最前面。
NOTEBOOKLM_SPEAKER_RULE = (
    "讲述方式（必须遵守）：\n"
    "- 即使下面的内容用了文章式的编号或结构（一、二、三 / 1. 2. 3. / 小标题），也不要照着念，不要像汇报一样逐条展开；要像一个人在自然地讲解、和大家聊这件事。\n"
    "- 绝对不要提「材料」「资料」「来源」「文档」「提供的内容」之类的词，不要说「根据材料」「资料里说」。\n"
    "- 把这些想法当成讲述者自己的亲身经历、思考和观点，用第一人称，从自己心里说出来，和听众分享、讨论。\n"
    "How to speak (must follow):\n"
    "- Even if the content below uses article-style numbering or structure (一、二、三 / 1. 2. 3. / headings), do not read it out or walk through it like a report. Speak naturally, like a person explaining and discussing.\n"
    "- Never mention \"the material\", \"the source\", \"the document\" or \"what we were given\".\n"
    "- Present the ideas as the speaker's own first-person experience, thinking and views, shared and discussed with the audience from their own mind."
)
# 语音概览 / 视频概览：讲出来的内容要口语化、层层推进，不列点、不编号。替换 NOTEBOOKLM_SPEAKER_RULE 的第一条（中英各一条）。
NOTEBOOKLM_SPOKEN_FLOW_ZH = (
    "- 口语化、层层推进地讲：像一个人在和朋友聊天，一层接一层往下说，前一句自然带出后一句，生动、有来有往，不像在念文件。\n"
    "- 绝对不要列点、不要编号：不说「有几点」「我们有几点」「分为几个方面」「第一点 / 第二点」「第一、第二」「一是……二是……」，"
    "也不用「一、二、三」「1. 2. 3.」之类的编号或项目符号；不要先预告要讲几点，最后也不要「总结一下这几点」。\n"
    "- 即使下面的内容本身是编号、小标题或要点的结构，也只取它的意思，用说话的方式串起来，不要照着念，不要像做汇报那样逐条展开。\n"
    "- 用口语的过渡把内容串起来，比如「首先」「那接下来我们又……」「然后呢」「说到这儿」「你可能会想」「更有意思的是」「最后」，"
    "每次换着用，不要每一场都机械地用「首先 / 然后」开头。\n"
    "- 不要报场景号或段号（不说「第一场」「第二段」「下一部分」），场景之间靠内容和过渡自然衔接。\n"
    "- 技术方案汇报、高管简报也一样：讲清楚先后和关系，但用说话的口气一步步带过去，不列条目。\n"
)
NOTEBOOKLM_SPOKEN_FLOW_EN = (
    "- Speak conversationally and build up layer by layer, like a person talking with friends: each thought leads naturally into the next. "
    "Keep it lively and engaged, never like reading a document.\n"
    "- Never list or number anything: do not say \"there are a few points\", \"we have several points\", \"this falls into N aspects\", "
    "\"point one / point two\", \"first, second, third\" as a list, or \"one is... two is...\"; never use 一、二、三, 1. 2. 3., or bullets. "
    "Do not announce how many points are coming, and do not end with \"to sum up these points\".\n"
    "- Even if the content below is numbered, headed, or laid out as bullet points, take only its meaning and tell it as speech; "
    "do not read it out or walk through it item by item like a report.\n"
    "- Link the ideas with spoken transitions such as 首先 (to start), 那接下来我们又… (and then we…), 然后呢 (and then), 说到这儿 (speaking of which), "
    "你可能会想 (you might wonder), 更有意思的是 (what is even more interesting), 最后 (finally). Vary them; do not open every scene with the same 首先 / 然后.\n"
    "- Do not announce scene or segment numbers (no \"scene one\", \"the second part\", \"next section\"); let the content and the transitions carry the move from one scene to the next.\n"
    "- The same holds for a technical solution report or an executive brief: make the order and the relations clear, but walk through them in a speaking voice, never as a list of items.\n"
)
_SPEAKER_RULE_FIRST_ZH = (
    "- 即使下面的内容用了文章式的编号或结构（一、二、三 / 1. 2. 3. / 小标题），也不要照着念，不要像汇报一样逐条展开；要像一个人在自然地讲解、和大家聊这件事。\n"
)
_SPEAKER_RULE_FIRST_EN = (
    "- Even if the content below uses article-style numbering or structure (一、二、三 / 1. 2. 3. / headings), do not read it out or walk through it like a report. Speak naturally, like a person explaining and discussing.\n"
)


def notebooklm_speaker_rule(output: str) -> str:
    """语音概览 / 视频概览把第一条换成 NOTEBOOKLM_SPOKEN_FLOW_*；幻灯片、信息图原样。"""
    rule = NOTEBOOKLM_SPEAKER_RULE
    if output in ("audio_overview", "video_overview"):
        if _SPEAKER_RULE_FIRST_ZH in rule and _SPEAKER_RULE_FIRST_EN in rule:
            rule = rule.replace(_SPEAKER_RULE_FIRST_ZH, NOTEBOOKLM_SPOKEN_FLOW_ZH).replace(
                _SPEAKER_RULE_FIRST_EN, NOTEBOOKLM_SPOKEN_FLOW_EN
            )
        else:  # 第一条被改过时，仍把口语规则放在最前
            rule = NOTEBOOKLM_SPOKEN_FLOW_ZH + NOTEBOOKLM_SPOKEN_FLOW_EN + rule
    return rule


NOTEBOOKLM_VISUAL_RULE = (
    "- 幻灯片和信息图上也不要出现「材料中的第一点」「资料指出」这类说法；画面上若有文字（标题或关键词），也用第一人称、自己的视角来写。\n"
    "- Slides and infographics: no \"point one of the material\" style wording; any text that does appear (a title or a keyword) keeps the first-person, own-perspective framing."
)
NOTEBOOKLM_STORY_SLIDE_MARK = "【这一页在演】"
NOTEBOOKLM_STORY_SLIDE_LEAD = (
    "产物：故事片，一场一页。讲话是局外人的素材，不是台词。"
    "从每一场的话里提出要演的事和发生的地方，画那件事。不要画两个人坐着谈话，也不要画谈话的房间。"
    "Output: a story film, one shot per scene. The talk is source material, not lines to perform. "
    "Extract the event and its place, and draw that. Do not draw two people sitting and talking, and do not draw the talk room."
)
NOTEBOOKLM_STORY_SLIDE_RULE = (
    "画面（必须遵守）：\n"
    "- 讲话（speak_action）是局外人说的素材。不要让名单里的人把这些话对着镜头说出来，也不要画他们坐着谈话。\n"
    "- 从这一场的话里提出真正要演的事、这件事发生的地方，和 1 到 2 个关键词。大洪水就画大洪水，巴别塔就画一座很大的塔。\n"
    "- 场景描述里的房间是谈话时坐的地方，不要画。这一页的场景是提出来的那件事发生的地方。选了舞台时，这件事发生在那个作品的世界里。\n"
    "- 名单里的人物是这个故事里的主角，在提出来的场景里把这件事演出来。有讲员时，讲员只客串，不是主角。\n"
    "- 关键词印在演出来的场景里。\n"
    "Picture (must follow):\n"
    "- speak_action is source material said by outsiders. Do not show the listed people speaking those lines, and do not draw them sitting and talking.\n"
    "- From that talk, extract the event, the place of the event, and 1 or 2 keywords. A flood is the flood. A tower is a huge tower.\n"
    "- The room in the scene description is where the talk happened. Do not draw it. The page's place is the place of the extracted event. "
    "When a stage is chosen, the event happens in that work's world.\n"
    "- The listed people are the protagonists of that story. They perform the event in that place. A 讲员, if any, is only a guest cameo, not the lead.\n"
    "- Print the keywords in the performed scene."
)
NOTEBOOKLM_STORY_SLIDE_FYI = (
    "讲话是素材，不是台词。从话里提出要演的事和发生的地方，画那件事。"
    "大洪水画大洪水，巴别塔画一座大塔。不要画两个人坐着谈话，也不要画谈话的房间。"
    "名单里的人是这个故事的主角。关键词印在场景里。"
)
NOTEBOOKLM_OUTPUT_LEADS = {
    "slides": "产物：演示文稿（每场一页幻灯片）。Output: a slide deck, one slide per scene.",
    "infographic": "产物：一张信息图，把全集内容按场景顺序排在一张图里。Output: one infographic that lays out all scenes in order.",
    "audio_overview": (
        "产物：语音概览（只有声音，没有幻灯片和画面）。下面写的画面要求只用来帮助理解每一场的情景，"
        "要把它们讲出来，不要描述「图片」或「幻灯片」。Output: an audio overview (sound only, no slides or pictures). "
        "The picture notes below only explain each scene; turn them into spoken storytelling and never talk about images or slides."
    ),
    "video_overview": (
        "产物：视频概览。按场景顺序讲，画面配合讲的内容。Output: a video overview that follows the scenes in order, "
        "with visuals that support what is being said."
    ),
}


# 全集生成：产物和 content.pdf 场景一一对应（放在 Output_rules 里，紧跟产物说明）。语音概览不加。
NOTEBOOKLM_SCENE_ORDER_RULES = {
    "slides": (
        "场景对应（必须遵守）：\n"
        "- 幻灯片的页数 = content.pdf 的场景数。第 N 页就是场景 N，顺序和 content.pdf 一样。\n"
        "- 每页只对应一场：不合并两场，不把一场拆成两页，也不加任何额外的页：没有封面页、标题页、目录 / 议程页、过渡页、小结 / 总结页或结尾页。\n"
        "Scene mapping (must follow):\n"
        "- The number of slides equals the number of scenes in content.pdf. Slide N is scene N, in the same order as content.pdf.\n"
        "- Each slide is exactly one scene: never merge two scenes, never split one scene across slides, and never add an extra slide: "
        "no cover, title, agenda / table-of-contents, transition, summary / recap, or closing slide."
    ),
    "video_overview": (
        "场景对应（必须遵守）：\n"
        "- 按 content.pdf 的场景顺序，一场一段：第 N 段就是场景 N。不跳场、不合并、不调换顺序，也不另加开场概述段或结尾总结段；"
        "讲员（若有）开头或结尾的几句，放在第一场或最后一场那一段里。\n"
        "Scene mapping (must follow):\n"
        "- Follow the scene order of content.pdf, one segment per scene: segment N is scene N. Do not skip, merge, or reorder scenes, "
        "and do not add a separate overview intro or summary outro; any opening or closing lines of the 讲员 belong inside the first or last scene's segment."
    ),
    "infographic": (
        "场景对应（必须遵守）：\n"
        "- 信息图按 content.pdf 的场景顺序排列（场景 1 在最前），每场一个部分，不合并、不调换顺序，也不另加总结或目录部分。\n"
        "Scene mapping (must follow):\n"
        "- Lay the infographic out in the scene order of content.pdf (scene 1 first), one section per scene. "
        "Do not merge or reorder scenes, and do not add an extra summary or table-of-contents section."
    ),
}

# 全集生成：content.pdf 里带了场景图片时才加。{unit_zh} / {unit_en} 是产物（幻灯片 / 信息图 / 视频）。
NOTEBOOKLM_SCENE_IMAGE_RULE = (
    "场景图片（必须遵守）：content.pdf 里有些场景带一张场景图片。它只是这一场的视觉参考，用来给你思路和方向：气氛、场所、构图的提示。"
    "不要照抄、不要复刻这张图，也不要把它贴进{unit_zh}；按上面的画面风格规则，重新画出新的画面。\n"
    "Scene images (must follow): some scenes in content.pdf include a scene image. It is ONLY a visual reference for that scene's "
    "idea and direction: mood, setting, and composition hints. Do NOT copy or reproduce it, and do not paste or insert it into {unit_en}; "
    "create new visuals that follow the style rules above."
)
NOTEBOOKLM_SCENE_IMAGE_ACTOR_PRIORITY = (
    "人物的长相以 actor.pdf 的形象图为准：场景图片里的人和 actor.pdf 不一样时，照 actor.pdf 画。\n"
    "For people's faces and looks, actor.pdf takes priority over the scene images: if a person in a scene image looks different "
    "from their actor.pdf image, follow actor.pdf."
)
_SCENE_IMAGE_UNITS = {
    "slides": ("幻灯片", "the slides"),
    "infographic": ("信息图", "the infographic"),
    "video_overview": ("视频", "the video"),
}


# t199u: 「关键字作背景」不是对话：绝不能画成漫画对话泡泡 / 字幕 / 整句。所有关键字路径共用。
KEYWORD_COUNT_ZH = "1 到 2 个关键词（最多 3 个），每个只有几个字（中文最多 4 个字，英文 1 到 2 个词）"
KEYWORD_COUNT_EN = "1 to 2 keywords (3 at most), each only a few characters (at most 4 Chinese characters, or 1 to 2 English words)"
NO_BUBBLE_ZH = ("绝对不要对话泡泡、说话气泡、思想泡泡、漫画分格、字幕、旁白框或标题；不写整句话，不把讲话 / 对白内容写到画面上。"
                "讲话是说出来的，不是写出来的。")
NO_BUBBLE_EN = ("Absolutely NO speech bubbles, dialogue balloons, thought bubbles, comic panels, captions, subtitles, "
                "narration boxes or titles; no full sentences, and never write the spoken lines or dialogue onto the picture. "
                "Speech is heard, not written.")


REMOVE_BUBBLES_EN = ("Remove every speech bubble, thought balloon, caption box and dialogue text already in Image 1, "
                     "repainting the area behind them (continue the background, people and objects there).")
REMOVE_BUBBLES_ZH = "把图 1 里已有的对话泡泡、思想泡泡、字幕框和对白文字全部去掉，并把它们后面的画面补画完整。"


# t126u: 关键词放哪里（所有「关键字作背景」共用）：长在环境里；实在不行才用一块融进场景的半透明板。
KEYWORD_PLACE_ZH = (
    "- 关键词要像这个场景本来就有的东西，用场景里的材质、光线和透视做出来，字大，和整幅画用同一种画风（写实时就是真实存在、被拍下来的字）：\n"
    "  · 木桌、木门、木柜上：刻进木纹里的木刻字，有刀痕、凹槽和木头的阴影。\n"
    "  · 墙上：嵌进墙面的大字（浮雕、砖石刻字、斑驳的老墙字），或写在挂着的字画、卷轴、匾额上。\n"
    "  · 招牌、木牌、路牌、门牌上：刻上或漆上的字；或写在贴着 / 夹着 / 飘着的纸条、便签、信纸上。\n"
    "  · 天空里：由云自然聚成的字。\n"
    "  · 水面、沙地、雪地、玻璃上的雾气里：写在 / 印在这些表面上。\n"
    "  · 没有合适的表面时：半透明、朦胧的大字，从灯光、光束、烟雾、水雾或一阵风（被风吹起的光痕、落叶、尘沙）里飘出来，柔和，像被灯照亮的真实雾气。\n"
    "- 字要大，在画面里一眼能看见、能读出来；它是场景的一部分，不是贴上去的标签或字幕框。\n"
    "- " + NO_BUBBLE_ZH
)
KEYWORD_PLACE_EN = (
    "- Make each keyword look like it already belongs to the scene, crafted from the scene's own material, light and "
    "perspective. LARGE lettering in the same art style as the whole picture (under a realistic style: real, physical lettering photographed in the scene):\n"
    "  · On a wooden table, door or cabinet: carved into the wood grain, with chisel marks, grooves and wood shadows.\n"
    "  · On a wall: large characters inlaid or carved into the wall (relief, stone or brick carving, weathered old wall "
    "lettering), or brushed on a hanging painting, scroll or plaque.\n"
    "  · On a shop sign, wooden board, road sign or door plate: carved or painted on it; or written on a paper note, "
    "sticky note or letter pinned, tucked or drifting in the scene.\n"
    "  · In the sky: characters formed naturally by clouds.\n"
    "  · On water, sand, snow, or misted glass: written or pressed into that surface.\n"
    "  · With no suitable surface: large, semi-transparent, hazy characters drifting out of lamplight, a light beam, "
    "smoke, steam, water mist or a gust of wind (wind streaks, swirling leaves or dust), soft, like real lamp-lit mist.\n"
    "- Big enough to read at a glance. It is part of the scene, never a label or caption box.\n"
    "- " + NO_BUBBLE_EN
)
KEYWORD_PLACE_SHORT_EN = (
    "Make the keyword part of the scene, LARGE, in the picture's own art style, from the scene's own material and light: carved into wood "
    "grain on a wooden table; inlaid into a wall or brushed on a hanging scroll, painting or plaque; formed by clouds in "
    "the sky; or, with no suitable surface, large semi-transparent hazy characters drifting out of lamplight or smoke like "
    "lit mist, water mist or wind streaks; or carved / painted on a sign, or written on a paper note. Follow perspective and lighting; never a label or caption box. "
    + NO_BUBBLE_EN
)


# t175u: 画风写在最前面并在最后重复（NotebookLM 信息图 / 幻灯 / 视频一句埋在中间的画风经常被忽略）。
def is_realistic_style(style: str) -> bool:
    s = (style or "").strip().lower()
    return (not s) or "realistic" in s or "写实" in s or "寫實" in s


def art_style_block(style: str, output: str = "", *, reminder: bool = False) -> str:
    """画风硬规则。写实时明确排除插画 / 卡通 / 绘画；其他画风只要求全程同一种。"""
    style = (style or "").strip() or "写实 (Realistic)"
    unit = {"infographic": "the infographic", "slides": "every slide", "video_overview": "every visual of the video"}.get(
        output, "every picture")
    if is_realistic_style(style):
        zh = ("画风（必须遵守）：照片级写实，像真实拍摄的照片 / 电影剧照：真实的人、真实的皮肤和材质、自然光。"
              "不是插画，不是卡通，不是三维动画 / 皮克斯风格，不是绘画、水彩、动漫，也不是扁平矢量图标风。")
        en = (f"Art style (must follow): photorealistic, like real photographs / cinematic film stills, for {unit}: "
              "real people with real skin and real materials, natural lighting, real camera depth of field. "
              "NOT illustration, NOT cartoon, NOT 3D animation or Pixar style, NOT painting, watercolor or anime, "
              "NOT flat vector icon art.")
        extra = ("Keywords under this style are physically real things photographed in the scene: letters really carved "
                 "into wood, inlaid in stone, a real neon or lit sign, real steam or mist lit by a lamp. Never painted, "
                 "drawn or cartoon lettering. A scene style (for example Dream) only changes the light and mood; the "
                 "picture stays a photograph.")
        if output == "infographic":
            extra += " The infographic is a layout of photo-real scene stills, not drawn icons or illustrations."
    else:
        zh = f"画风（必须遵守）：{style}。所有画面只用这一种画风，不混用别的画风。"
        en = (f"Art style (must follow): {style}, for {unit}. Use only this one style everywhere; "
              "keywords are rendered in the same style as the picture.")
        extra = ""
    head = "Reminder — art style again (overrides anything above): " if reminder else ""
    return head + zh + "\n" + en + ("\n" + extra if extra else "")


# t125u: 信息图每个场景部分：不要「第N幕 / Scene N」之类的编号，改成融进环境的核心关键词。
INFOGRAPHIC_NO_INDEX_RULE = (
    "- 信息图不要任何编号或序号标签：不写「第1幕 / 第一场 / 场景1 / 第N集 / Scene 1 / Act 1 / Part 1 / 01」，"
    "也不要数字角标或步骤编号。场景顺序只靠排列体现。\n"
    "- No numbering or index labels anywhere on the infographic: never write 第1幕, 第一场, 场景1, 第N集, Scene 1, Act 1, "
    "Part 1, Step 1, 01 or a number badge. The order is shown only by the layout."
)
INFOGRAPHIC_KEYPHRASE_RULE = (
    "信息图关键词（必须遵守）：\n"
    "- 先读懂每一场，再为它提炼" + KEYWORD_COUNT_ZH + "，说出这一场背后真正要揭示的东西："
    "关键的情绪、病因 / 根源、核心问题或转折。例如「怕改变」「假装没事」「被看见」「不敢开口」；"
    "绝不是场景标题、编号或「第N幕」。content.pdf 里这一场有 caption / 标题时，可以从它提炼，但要落到核心意思上。\n"
    + KEYWORD_PLACE_ZH + "\n"
    "- 关键词用和 content.pdf 相同的语言和字体（繁体 / 简体一致）。每个场景部分只有这几个关键词，没有别的字。\n"
    "Infographic key phrase (must follow):\n"
    "- First understand each scene, then distil " + KEYWORD_COUNT_EN + " for it that name what the scene really reveals: the key emotion, the root cause, the core problem or "
    "turning point, e.g. \"afraid of change\", \"pretending to be fine\", \"finally seen\". Never a scene title, a number, "
    "or a label like 第N幕 / Act N. If the scene in content.pdf has a caption or title, you may derive it from that, but "
    "boil it down to the core meaning.\n"
    + KEYWORD_PLACE_EN + "\n"
    "- Write it in the same language and script as content.pdf (Traditional vs Simplified Chinese consistent). "
    "That phrase is the only text in each scene section."
)


def _notebooklm_text_rule(text: str, output: str, presentation: bool) -> str:
    """全集生成：NotebookLM 爱给幻灯加标题和正文，这里按说明文字写死画面上能有什么字。汇报类不管（有自己的规则）。"""
    if presentation or output not in ("slides", "infographic", "video_overview"):
        return ""
    unit_zh = {"slides": "每页幻灯片", "infographic": "信息图的每个场景部分", "video_overview": "视频的每个画面"}[output]
    unit_en = {"slides": "Each slide", "infographic": "Each scene section of the infographic",
               "video_overview": "Each visual of the video"}[output]
    if output == "infographic":
        if text in ("erase", "express"):
            return (
                f"- 画面文字：{unit_zh}没有标题、没有正文、没有关键词，也没有任何文字框、面板或标题栏，全部用画面来讲。\n"
                f"- On-screen text: {unit_en} has NO title, NO body text, and NO keyword. "
                "No text box, panel, board, card, title bar, or caption area. The picture tells it all.\n"
                + INFOGRAPHIC_NO_INDEX_RULE
            )
        return INFOGRAPHIC_KEYPHRASE_RULE + "\n" + INFOGRAPHIC_NO_INDEX_RULE
    if output == "slides" and text == "keep":  # t428u: 保留 = 每页有一块说明文字区
        return SLIDE_KEEP_CAPTION_RULE_ZH + "\n- " + SLIDE_KEEP_CAPTION_RULE
    if output == "slides" and text == "keywords":  # t428u: 和信息图同一套关键词做法，每页一套
        return SLIDE_KEYPHRASE_RULE
    if text == "keywords":
        return (
            f"- 画面文字：{unit_zh}没有标题，也没有正文，唯一的字就是 {KEYWORD_COUNT_ZH}，融进场景。{NO_BUBBLE_ZH}\n"
            f"- On-screen text: {unit_en} has NO title text and NO body text. The only text is {KEYWORD_COUNT_EN}, "
            f"blended into the scene. {NO_BUBBLE_EN}\n"
            + KEYWORD_BG_RULE_ZH
        )
    if text in ("erase", "express"):
        return (
            f"- 画面文字：{unit_zh}没有标题、没有正文、没有关键词，也没有任何文字框、面板或标题栏，全部用画面来讲。\n"
            f"- On-screen text: {unit_en} has NO title, NO body text, and NO keyword. "
            "No text box, panel, board, card, title bar, or caption area. The picture tells it all."
        )
    return ""


# t428u: 演示文稿 · 关键字作背景：和信息图（INFOGRAPHIC_KEYPHRASE_RULE）同一套做法，只是每页一套关键词。
SLIDE_KEYPHRASE_RULE = (
    INFOGRAPHIC_KEYPHRASE_RULE
    .replace("信息图关键词（必须遵守）", "幻灯片关键词（必须遵守，和信息图的关键词同一种做法）")
    .replace("每个场景部分只有这几个关键词，没有别的字。", "每页幻灯片只有这几个关键词，没有别的字：没有标题、正文、小结或要点列表；"
             "这一场的讲述内容由声音讲出来，画面里只有场景和融进背景的关键词。")
    .replace("Infographic key phrase (must follow):", "Slide key phrase (must follow, the same way as the infographic keywords):")
    .replace("That phrase is the only text in each scene section.",
             "Those keywords are the only text on each slide: no title, body text, summary or bullet list. The scene's "
             "narration is told by the voice; the slide shows the scene with the keywords woven into its background.")
    .replace("每一场", "每一场（每页）")
)


def build_slide_flow_prompt(
    *,
    target: str,
    text: str,
    visual_style: str = "",
    scene_content: list,
    host_narrator: str = "",
    region: str = "",
    era: str = "",
    main_character: str = "",
    use_visual: bool = True,
    use_speaking: bool = True,
    use_actor: bool = False,
    narrative: str = "story",
    actor_override: str = "",
    output: str = "slides",
    content_source: str = "",
    actor_source: str = "",
    content_images: bool = False,
    episodes: list | None = None,
    mode: str = "",
) -> str:
    """``actor_source``（如 "actor.pdf"）非空且本次带 Actors 时，加一段 ``Actor_Reference``。

    t262: ``mode`` = 节目生成的方式（播客 / 故事对话 / 故事表演）。给了就按方式写：谁说话、人物怎么演照
    最前面「人物与呈现」段的共用规则（utility/narration_modes），这里只写字段怎么用；没给（魔法工作流的全集生成）照旧按 narrative。

    ``content_source``（如 "content.pdf"）非空时：场景内容不写进提示词，改为说明它在笔记本来源里。

按叙事风格，以及勾选了 visual、speaking、actor 中的哪几项，组装这一次的幻灯提示词。

    ``output`` 是全集生成要的 NotebookLM 产物：slides / infographic / audio_overview / video_overview。
    四种都会在最前面加 ``NOTEBOOKLM_SPEAKER_RULE``，并按产物类型加一段 ``NOTEBOOKLM_OUTPUT_LEADS``。

    ``actor_override`` 是 ``SLIDE_FLOW_ACTOR_OVERRIDES`` 里的英文描述，不为空时覆盖画面里人物的族裔和年代。

    每种叙事风格对三项的用法不同，见 ``_slide_flow_*_rules``。至少要选 visual 或 speaking。
    """
    if narrative not in SLIDE_FLOW_NARRATIVE_NOTES:
        narrative = "story"
    if target not in _SLIDE_FLOW_TARGET_LABELS:
        target = "slideshow"
    if text not in {k for k, _ in FLOW_CAPTION_CHOICES}:
        text = "erase"
    use_visual = bool(use_visual)
    use_speaking = bool(use_speaking)
    use_actor = bool(use_actor)
    if not (use_visual or use_speaking):
        raise ValueError("至少要选场景描述或讲话中的一项。")
    presentation = narrative in ("tech", "exec")
    keywords = text == "keywords" and not presentation
    caption_text = output == "slides" and text == "keep" and not presentation and target != "single"  # t428u
    style = (visual_style or "").strip() or "realistic"
    scenes = scene_content if isinstance(scene_content, list) else []
    # 叙事: needs a 讲员. 故事/汇报: any non-empty actor entry.
    has_speaker = _prompt_has_speaker(narrative, use_actor, scenes)
    # 讲述 / 汇报没有讲员时：名单里的人照样出现，只表演不说话（讲员在画外）。
    silent = (not has_speaker) and prompt_silent_cast(narrative, use_actor, scenes)
    json_content = json.dumps(
        slide_flow_scene_payload(
            scenes,
            use_visual=use_visual,
            use_speaking=use_speaking,
            use_actor=has_speaker,
            keywords=keywords,
            narrative=narrative,
            silent_cast=silent,
            caption_text=caption_text,
        ),
        ensure_ascii=False,
        indent=2,
    )

    if presentation:
        lines = [
            "You generate presentation slides as pictures. Each slide is one clean image.",
            f"Visual style for every picture: {style}.",
        ]
    else:
        lines = [
            "You generate pictures, not a written report and not a page of text.",
            f"Visual style for every picture: {style}.",
            "The same person keeps the same face and the same clothes.",
        ]
    if target == "single":
        lines.extend([
            "Make exactly one picture for this whole " + ("report." if presentation else "story."),
            "Every scene belongs in this one picture. Do not make a row of panels. Do not make one picture per scene.",
        ])
        if presentation:
            lines.append("Lay the whole report out as one slide: the main parts in reading order, top to bottom, left to right.")
        elif narrative == "narration":
            lines.append("Show it through the place, the objects, symbols, and the composition that carry the whole telling.")
        else:
            lines.append("Show the story through the place, the people, their faces, their poses, and a few objects that carry the story.")
        lines.append("Read each scene's show_this_content as what must be visible somewhere in this one picture.")
    else:
        lines.extend([
            "Make exactly one picture for each scene. One scene is one "
            + ("slide." if presentation else "frozen moment."),
            "The number of pictures equals the number of scenes. Do not merge two scenes into one picture. Do not split one scene into two.",
        ])
        if presentation:
            lines.append("Draw what that scene's show_this_content explains as one slide, following the order of the talk.")
        else:
            lines.extend([
                "Show what that scene's show_this_content describes: the place, the emotion, the action, and the light.",
                "A change of angle or an action already written there belongs in that picture.",
            ])

    lines.append("")
    lines.append(program_mode_note(mode, narrative) if mode else SLIDE_FLOW_NARRATIVE_NOTES[narrative])
    lines.append("")
    inputs_note = _slide_flow_inputs_note(use_visual, use_speaking, has_speaker, keywords, narrative, mode)
    if silent:
        inputs_note = inputs_note.replace("No other field is given.", SILENT_ACTORS_INPUT_NOTE + "\nNo other field is given.")
    if caption_text:
        inputs_note = inputs_note.replace("No other field is given.", SLIDE_CAPTION_INPUT_NOTE + "\nNo other field is given.")
    lines.append(inputs_note)
    lines.append("")
    if mode and narrative == "story":
        lines.append(_slide_flow_mode_rules(mode, use_visual, use_speaking, has_speaker))
    elif narrative == "story":
        lines.append(_slide_flow_story_rules(use_visual, use_speaking, has_speaker))
    elif narrative == "narration":
        lines.append(_slide_flow_narration_rules(use_visual, use_speaking, has_speaker))
    else:
        lines.append(_slide_flow_report_rules(use_visual, use_speaking, has_speaker))
    if silent:
        lines.append(SILENT_CAST_RULE)
    if has_speaker and _scenes_have_narrator_host(scenes):  # 讲员出镜才写默认讲员外貌
        host = (host_narrator or "").strip()
        if host:
            lines.append(f"The host chosen for this project is {host}. The 讲员 entry in ``Actors`` is this person.")
        look = (main_character or "").strip()
        if look:
            lines.append(f"Keep this cast readable and consistent: {look}.")
    if not presentation:
        lines.append("Faces, posture, and gesture match the feeling of the scene.")

    lines.append("")
    if presentation:
        lines.append(SLIDE_FLOW_SLIDE_TEXT_NOTE)
    else:
        if caption_text:  # t428u
            lines.append(SLIDE_KEEP_CAPTION_RULE)
        elif output == "slides" and keywords:  # t428u
            lines.append("Keyword: follow the slide key phrase rule in Output_rules (the same way as the infographic).")
        else:
            lines.append(
                "Keyword: follow the infographic key phrase rule in Output_rules."
                if output == "infographic" and text == "keywords" else flow_caption_rule(text)
            )
    lines.append(SLIDE_FLOW_META_NOTE)
    if keywords:
        lines.append(
            "The one exception: " + KEYWORD_COUNT_EN + ", taken from ``Keyword hint`` and the scene's core emotion, blended into the scene as described above. "
            "Never the full scene title. " + NO_BUBBLE_EN
        )

    if not presentation:
        phrase = setting_place_phrase(region, era)
        if phrase:
            lines.append(
                f"Place and period: {phrase}. "
                "Clothing, buildings, streets, objects, and faces must belong to this place and this time."
            )
    override = (actor_override or "").strip()
    if override and not presentation:
        if has_speaker or silent:
            cast_field = "Actors" if has_speaker else SILENT_ACTORS_FIELD
            lines.append(
                f"People override: draw every person in the pictures as {override}. "
                f"Keep each person's name, role, gender, and age from ``{cast_field}``, "
                "but ignore any ethnicity, nationality, or period that the actor descriptions suggest. "
                "Face, skin, hair, and clothing all follow this override, and stay the same for the same person."
            )
        else:
            lines.append(
                f"People override: every person who appears in the pictures is {override}. "
                "Face, skin, hair, and clothing all follow this, and stay the same for the same person."
            )
    if has_speaker or silent:
        lines.extend(["", ACTOR_AGE_LOOK])
    parts = {}
    if output in NOTEBOOKLM_OUTPUT_LEADS:
        story_film = output == "slides" and _narration_modes.normalize(mode) == "story"
        if story_film:
            rule = NOTEBOOKLM_STORY_SLIDE_RULE
        else:
            rule = notebooklm_speaker_rule(output)
            if output in ("slides", "infographic"):
                rule += "\n" + NOTEBOOKLM_VISUAL_RULE
            if mode and narrative == "story":
                rule += ("\n- 谁说话、人物怎么演：照最前面「人物与呈现」里这个方式的规则，一字不改。"
                         "\n- Who speaks and how the people perform: follow the NARRATION MODE rules in PEOPLE AND PRESENTATION "
                         "exactly.")
            elif narrative == "story":
                rule += ("\n- 故事：内容由故事人物彼此对话来讲，用他们自己的口吻；讲员（若有）只在开头或结尾用第一人称说几句。"
                         "\n- Story: the characters carry it by talking to each other in their own voices; the 讲员, if any, "
                         "only speaks a few first-person lines at the start or the end.")
            else:
                rule += ("\n- 讲述 / 汇报：讲员用第一人称讲，画面中的人物不说话。"
                         "\n- Telling / report: the 讲员 speaks in the first person; people in the pictures do not speak.")
        text_rule = _notebooklm_text_rule(text, output, presentation)
        if text_rule:
            rule += "\n" + text_rule
        if story_film:
            rule = rule.replace(
                "这一场的讲述内容由声音讲出来，画面里只有场景和融进背景的关键词。",
                "关键词印在这个场景里。这一页是人物在场景中演出的画面。",
            ).replace(
                "The scene's narration is told by the voice; the slide shows the scene with the keywords woven into its background.",
                "The keywords are printed in the scene. The page is the people performing in that place.",
            )
        lead = NOTEBOOKLM_STORY_SLIDE_LEAD if story_film else NOTEBOOKLM_OUTPUT_LEADS[output]
        # 场景对应规则说的是 content.pdf 的场景，只在全集生成（有 content_source、每场一项）时加。
        order_rule = (
            NOTEBOOKLM_SCENE_ORDER_RULES.get(output, "").replace("content.pdf", content_source)
            if content_source and target != "single" else ""
        )
        if order_rule:
            lead += "\n\n" + order_rule
        parts["Output_rules"] = lead + "\n\n" + rule
    body = "\n".join(lines)
    if content_source:
        body = body.replace("each scene's show_this_content", f"each scene's entry in {content_source}")
        body = body.replace("that scene's show_this_content", f"that scene's entry in {content_source}")
        body = body.replace("show_this_content", f"the scene entry in {content_source}")
    parts["Instruction_for_image" if output in ("slides", "infographic") else "Instruction_for_scenes"] = body
    if content_source:
        with_actor = bool(actor_source and (has_speaker or silent) and episode_actor_cast(scenes))
        parts["Scene_Content_Source"] = notebooklm_content_source_note(
            content_source, output, silent=silent, images=content_images,
            actor_source=actor_source if with_actor else "",
        )
        span_note = notebooklm_episode_span_note(content_source, output, episodes, len(scenes))
        if span_note:
            parts["Scene_Content_Source"] += "\n" + span_note
        if with_actor:
            parts["Actor_Reference"] = notebooklm_actor_reference_note(
                actor_source, output, narrative, content_name=content_source, silent=silent,
                episodes=episodes, mode=mode,
            )
    else:
        parts["Story_Scene_Content"] = json_content
    # t175u: 画风放最前面，最后再说一遍
    parts = {"Art_Style": art_style_block(style, output), **parts,
             "Art_Style_Reminder": art_style_block(style, output, reminder=True)}
    return "\n\n".join(f"{k}:\n{v}" for k, v in parts.items())


# 幻灯提示里覆盖画面人物的选项。值为 (界面名, 写进提示词的英文)；第一项空字符串表示不覆盖。
def build_scene_summary_image_prompt(
    scene_content: list,
    *,
    visual_style: str = "",
    host_narrator: str = "",
    region: str = "",
    era: str = "",
) -> str:
    """故事窗「场景总图」：把全部 scene_content 画成一张完整的总图。

    用幻灯提示同一个 ``build_slide_flow_prompt`` 的 ``target="single"`` 分支（幻灯提示窗本身只做幻灯片），
    用它的默认选择：叙事=故事、画面文字=不加、写进 visual + speaking。
    """
    return build_slide_flow_prompt(
        target="single",
        text="erase",
        narrative="story",
        use_visual=True,
        use_speaking=True,
        use_actor=False,
        visual_style=visual_style,
        scene_content=scene_content,
        host_narrator=host_narrator,
        region=region,
        era=era,
    )


SLIDE_FLOW_ACTOR_OVERRIDES: list[tuple[str, str]] = [
    ("不覆盖（用原来的人物）", ""),
    ("中国人 · 现代", "modern Chinese people of today"),
    ("中国人 · 唐朝", "Chinese people of the Tang dynasty, in Tang dynasty clothing and hairstyles"),
    ("中国人 · 宋朝", "Chinese people of the Song dynasty, in Song dynasty clothing and hairstyles"),
    ("中国人 · 明朝", "Chinese people of the Ming dynasty, in Ming dynasty clothing and hairstyles"),
    ("中国人 · 清朝", "Chinese people of the Qing dynasty, in Qing dynasty clothing and hairstyles"),
    ("中国人 · 民国", "Chinese people of Republican China in the 1920s and 1930s, in period clothing"),
    ("中国人 · 文革", "ordinary Chinese people of the 1960s (culture revolution period), in plain 1960s clothing (Mao suit)"),
    ("中国人 · 80年代", "ordinary Chinese people of the 1980s, in plain 1980s clothing"),
    ("日本人 · 现代", "modern Japanese people of today"),
    ("日本人 · 江户时代", "Japanese people of the Edo period, in Edo period clothing and hairstyles"),
    ("日本人 · 明治时代", "Japanese people of the Meiji period, in Meiji period clothing"),
    ("西方人 · 现代", "modern Western people of today, of European descent"),
    ("西方人 · 罗马时代", "people of the Roman Empire, in Roman clothing"),
    ("西方人 · 中世纪", "people of medieval Europe, in medieval clothing"),
    ("西方人 · 二战时期", "Western people of the Second World War era, in 1940s clothing"),
    ("黑人 · 现代", "modern Black people of African descent, of today"),
    ("原始部落人", "people of a traditional tribal community, in tribal dress, before modern cities"),
]

# 图片变换：先选地域，时代只列出这一地域里的项。值为 (界面名, 写进提示词的英文)。
SETTING_PLACES: dict[str, dict] = {
    "中国": {
        "en": "China",
        "eras": [
            ("远古传说", "Chinese legendary antiquity, before the dynasties"),
            ("夏商周", "the Xia, Shang and Zhou dynasties"),
            ("东汉末三国", "the late Eastern Han and Three Kingdoms period"),  # t191u: 舞台「三国演义」
            ("唐朝", "the Tang dynasty"),
            ("宋朝", "the Song dynasty"),
            ("元朝", "the Yuan dynasty"),
            ("明朝", "the Ming dynasty"),
            ("清朝", "the Qing dynasty"),
            ("民国", "Republican China"),
            ("1950-60年代", "1950s and 1960s China"),
            ("1970年代", "1970s China"),
            ("1980年代", "1980s China"),
            ("1990年代", "1990s China"),
            ("2000年代", "2000s China"),
            ("现代", "present-day China"),
        ],
    },
    "日本": {
        "en": "Japan",
        "eras": [
            ("神话时代", "the age of Japanese myth"),
            ("平安时代", "the Heian period"),
            ("江户时代", "the Edo period"),
            ("明治时代", "the Meiji period"),
            ("大正时代", "the Taisho period (1910s-1920s)"),
            ("昭和战后", "post-war Showa Japan (1950s-1970s)"),
            ("1980年代", "1980s Japan"),
            ("平成时代", "the Heisei period (1990s-2000s)"),
            ("现代", "present-day Japan"),
        ],
    },
    "欧洲": {
        "en": "Europe",
        "eras": [
            ("古希腊", "ancient Greece"),
            ("罗马帝国", "the Roman Empire"),
            ("中世纪", "the Middle Ages"),
            ("文艺复兴", "the Renaissance"),
            ("摄政时期英国", "Regency England (early 19th century)"),  # t191u: 舞台「傲慢与偏见」
            ("维多利亚时代", "the Victorian era (19th century)"),
            ("19世纪法国", "19th-century France"),  # t191u: 舞台「悲惨世界」
            ("二战时期", "the Second World War era (1940s)"),
            ("1960年代", "1960s Europe"),
            ("1980年代", "1980s Europe"),
            ("现代", "present-day Europe"),
        ],
    },
    # t191u: 舞台「飘」
    "美国": {
        "en": "the United States",
        "eras": [
            ("南北战争", "the American Civil War era (1860s)"),
            ("1920年代", "1920s America"),
            ("1950-60年代", "1950s and 1960s America"),
            ("现代", "present-day America"),
        ],
    },
    "埃及": {
        "en": "Egypt",
        "eras": [
            ("古埃及", "ancient Egypt"),
            ("20世纪中期", "mid-20th-century Egypt (1950s-1960s)"),
            ("现代", "present-day Egypt"),
        ],
    },
    "非洲": {
        "en": "Africa",
        "eras": [
            ("原始部落", "a traditional tribal setting, before modern cities"),
            ("殖民时期", "the colonial era (late 19th to mid 20th century)"),
            ("1970-80年代", "1970s and 1980s Africa"),
            ("现代", "present-day Africa"),
        ],
    },
    "中东": {
        "en": "the Middle East",
        "eras": [
            ("古巴比伦", "ancient Babylon"),
            ("阿拉伯帝国", "the early Arab empires"),
            ("奥斯曼帝国", "the Ottoman Empire"),
            ("20世纪中期", "the mid-20th-century Middle East (1950s-1970s)"),
            ("现代", "the present-day Middle East"),
        ],
    },
    "印度": {
        "en": "India",
        "eras": [
            ("吠陀远古", "Vedic antiquity"),
            ("史诗时代", "the age of the Indian epics"),
            ("孔雀王朝", "the Maurya period"),
            ("莫卧儿帝国", "the Mughal Empire"),
            ("英属印度", "British India (19th to mid 20th century)"),
            ("1970-80年代", "1970s and 1980s India"),
            ("现代", "present-day India"),
        ],
    },
    # 奇幻地域：真实地方保持原列表，不再按国家拆细。神话 / 卡通 / 科幻各作一个地域，细处放在时代里。
    "中国神话": {
        "en": "the world of Chinese mythology",
        "eras": [
            ("远古传说", "Chinese mythic antiquity, the age of gods and legends"),
            ("洪荒", "the primeval wilderness of Chinese myth"),
            ("封神", "the mythic age of the Investiture of the Gods"),
        ],
    },
    "西方神话": {
        "en": "the world of Western mythology",
        "eras": [
            ("希腊神话", "the world of Greek mythology"),
            ("北欧神话", "the world of Norse mythology"),
            ("凯尔特传说", "the world of Celtic legend"),
        ],
    },
    "印度神话": {
        "en": "the world of Indian mythology",
        "eras": [
            ("吠陀", "the Vedic age of Indian myth"),
            ("史诗", "the age of the Indian epics"),
        ],
    },
    "卡通世界": {
        "en": "a cartoon world",
        "eras": [
            ("古代", "a storybook past, fairy-tale cartoon worlds"),
            ("现代", "a present-day cartoon world"),
            ("未来", "a future cartoon world"),
        ],
    },
    "未来科幻": {
        "en": "a future science-fiction world",
        "eras": [
            ("近未来", "the near future on Earth"),
            ("月球", "the Moon"),
            ("火星", "Mars"),
            ("深空", "deep space, far from Earth"),
            ("平行宇宙", "a parallel universe"),
        ],
    },
}

PICTURE_TRANSFORM_OPTIONS: list[tuple[str, str]] = [
    ("softer", "保持画风 · 着色稍转向"),
    ("softer_no_text", "保持画风 · 着色稍转向 · 去掉说明文字"),
    ("to_style", "转成项目风格"),
    ("to_style_no_text", "转成项目风格 · 去掉说明文字"),
    ("extract", "人物提取"),
]


def setting_era_labels(region: str) -> list[str]:
    place = SETTING_PLACES.get((region or "").strip())
    if not place:
        return []
    return [name for name, _en in place["eras"]]


def setting_place_phrase(region: str, era: str) -> str:
    """地域 + 时代，写成提示词里的英文一句。缺一项就返回空。"""
    place = SETTING_PLACES.get((region or "").strip())
    if not place:
        return ""
    era_en = ""
    for name, en in place["eras"]:
        if name == (era or "").strip():
            era_en = en
            break
    if not era_en:
        return ""
    return f"{place['en']}, {era_en}"


_NO_PERSON = {"", "不出现", "none", "无"}


def person_ethnicity(person: str) -> str:
    """'woman/mature/chinese' → 'Chinese'；只取族裔，不带性别年龄。"""
    bits = [b.strip().lower() for b in (_clean_person(person) or "").split("/") if b.strip()]
    for b in bits:
        if b in ("chinese",) or "中" in b or "华" in b:
            return "Chinese"
        if b in ("english", "western") or "英" in b or "西" in b:
            return "Western (European)"
    return ""


def narrator_voice_phrase(person: str) -> str:
    """讲员外貌串 → 只描述声音：'a mature female voice'。不含外貌。"""
    bits = [b.strip().lower() for b in (_clean_person(person) or "").split("/") if b.strip()]
    gender = "female" if "woman" in bits else ("male" if "man" in bits else "")
    age = next((b for b in bits if b in ("kids", "youth", "teenager", "mature", "senior")), "")
    words = " ".join(w for w in (age, gender) if w)
    return f"a {words} voice" if words else ""


def _clean_person(person: str) -> str:
    p = (person or "").strip()
    return "" if p in _NO_PERSON else p


def background_condition_label(region: str, era: str, person: str) -> str:
    """提示窗口里「背景」勾选框上的字：背景：中国 · 明朝 · woman/mature/chinese。"""
    parts = [x for x in ((region or "").strip(), (era or "").strip(), _clean_person(person)) if x]
    return "背景：" + (" · ".join(parts) if parts else "（未选）")


def background_condition_block(region: str, era: str, person: str, stage=None) -> str:
    """地域 / 时代 / 人物 写成提示词里的背景条件；缺的项跳过，全空返回空。

    图片、幻灯、视频三个提示都用这一段，放在 FYI 之后、场景内容之前。
    """
    region = (region or "").strip()
    era = (era or "").strip()
    person = _clean_person(person)
    place = SETTING_PLACES.get(region)
    region_en = place["en"] if place else region
    era_en = ""
    if place:
        era_en = next((en for name, en in place["eras"] if name == era), "")
    if era and not era_en:
        era_en = era
    lines = []
    if region_en:
        lines.append(
            f"- Setting region: {region_en}. Landscape, streets, buildings, and everyday life belong to this place."
        )
    if era_en:
        lines.append(
            f"- Historical era: {era_en}. Architecture, clothing, hairstyles, props, vehicles, and objects "
            "must all match this era. Nothing from another period."
        )
    ethnicity = person_ethnicity(person)
    if ethnicity or region_en or era_en:
        # 只给「若有人出现」的族裔 / 衣着；绝不写讲员的性别年龄外貌，免得被当成要画的主持人。
        who = f"{ethnicity} people" if ethnicity else "people of this place"
        lines.append(
            f"- If people appear, they are {who}, with the clothing and hairstyles of this region and era. "
            "This is not a presenter: it adds no host, narrator, or speaker to the picture."
        )
    try:  # t191u: 故事舞台（不限 = 不加）
        from utility import story_stage as _ss

        _st = _ss.short_line(stage)
    except Exception:  # noqa: BLE001
        _st = ""
    if _st:
        lines.append("- " + _st)
    if not lines:
        return ""
    return "BACKGROUND CONDITION (applies to everything below):\n" + "\n".join(lines)


def prepend_background_condition(prompt: str, region: str, era: str, person: str, *, include: bool, stage=None) -> str:
    """勾选时把背景条件放在提示词最前面（FYI 之后再由 prepend_fyi 加在它上面）。"""
    body = (prompt or "").strip()
    block = background_condition_block(region, era, person, stage) if include else ""
    if not block:
        return body
    return block + "\n\n---\n\n" + body if body else block


def _softer_transform_prompt(*, remove_text: bool, style: str, period: str) -> str:
    """保持原画风，上色，并稍稍转向项目风格。"""
    lines = [
        "This prompt has two uses. Follow only the section that matches the tool.",
        "",
        "IMAGE — one still picture.",
        "Keep the same composition, the same people, the same action, and the same story moment.",
        "Do not add people. Do not change who is doing what.",
        "Keep the original painting style. "
        "If the picture is Chinese watercolor, it stays Chinese watercolor. "
        "If it is gouache, it stays gouache. "
        "If it is ink, color painting, or another hand-drawn style, that same style remains.",
        "Color the picture more fully.",
        f"Shift only a little toward this project style: {style}.",
        "The original style is still what you see. This is not a full change into that style.",
    ]
    if remove_text:
        lines.extend([
            "Remove the explanation text. "
            "Story pictures and comic pages often have captions beside the picture, under it, or in a box, "
            "telling what the scene means or which part of the story this is.",
            "Those words are not part of the drawing. Remove them.",
            "Fill those areas with the picture that belongs there: paper, sky, wall, ground, or the rest of the illustration.",
            "Do not leave empty boxes. Do not redraw the story.",
        ])
    else:
        lines.append("Keep any words already drawn in the picture.")
    lines.extend([
        "",
        "VIDEO — a clip that starts from the attached picture.",
        "Frame one is the attached picture, unchanged.",
        "Across the whole clip, color fills in little by little, "
        f"and the picture shifts only a little toward this project style: {style}.",
        "The original painting style stays recognizable. Do not finish as a full change into that style.",
        "The change must be a visible gradient. A viewer should see it happen step by step. "
        "Do not cut, do not swap styles in one frame, do not finish the change in the first moments.",
        "While this is happening, the people begin to perform: small motion first, "
        "then the action already shown in the picture.",
        "Keep the same people, the same place, and the same composition.",
        "Do not add people. Do not change who is doing what.",
    ])
    if remove_text:
        lines.extend([
            "Frame one still has the explanation text.",
            "The captions fade away little by little until the picture is clean. "
            "A viewer should see the words disappear, not a cut.",
            "Fill those areas with the picture that belongs there.",
        ])
    if period:
        lines.extend(["", period])
    return "\n".join(lines)


def _picture_transform_body(kind: str, period: str) -> tuple[str, str]:
    """返回 (静图要变成的结果, 视频里要渐变到的结果)。"""
    if kind == "realistic":
        look = "A real scene: natural light, real materials, real faces, real buildings."
        if period:
            look += " " + period
        return (
            look,
            "a real photographed scene, with real light, real materials, real faces, and real buildings",
        )
    if kind == "sketch":
        return (
            "A black-and-white pencil or ink sketch on light paper. Color is gone.",
            "a black-and-white pencil or ink sketch",
        )
    if kind == "watercolor":
        return (
            "A watercolor painting: soft transparent washes, visible paper, loose edges. Not a photograph.",
            "a watercolor painting",
        )
    if kind == "ink":
        return (
            "A Chinese ink-wash painting: black ink, gray washes, empty paper. Not a photograph.",
            "a Chinese ink-wash painting",
        )
    raise ValueError(f"未知的图片变换：{kind}")


PICTURE_CHARACTER_REF_NOTE = """
CHARACTER REFERENCES — a note on the attached pictures. This applies to every picture transform.
Picture 1 is the original picture. Transform that picture.
Pictures after it, if any, are reference portraits of people already in picture 1, from the most important person to the next.
Picture 2 is the reference for the most important person.
Picture 3 is the reference for the second person.
Picture 4 is the reference for the third person.
Further pictures continue in that same order, one reference for each next person.
There may be no extra pictures. Use a reference only when that picture is attached.
When a reference is attached, replace that person with the person in the reference: the same face and the same clothes.
Keep that person's place, size, pose, and action from picture 1. Draw them in the style this transform asks for.
Do not add a person who is not already in picture 1.
IMAGE: the finished still already shows each referenced person in place of the original person.
VIDEO: frame one is still picture 1. Across the clip, each referenced person gradually becomes the person in their reference.
""".strip()

ACTOR_AGE_LOOK = """
** Read each actor as woman or man / age band / chinese or english, and the name last when there is one.
** Age band is kids, youth, teenager, mature, or senior. Example: man/youth/english/Tom. Without a name: man/youth/english.
** There is no age number. The face and the body must look that age band.
""".strip()


def _with_picture_character_refs(text: str) -> str:
    return text.rstrip() + "\n\n" + PICTURE_CHARACTER_REF_NOTE + "\n\n" + ACTOR_AGE_LOOK


PICTURE_FLOW_TEXT_CHOICES = FLOW_CAPTION_CHOICES


# 关键字作背景：每场只要一个很短的关键词，融进场景本身；绝不能是独立的文字板。
KEYWORD_MAX_ZH = 4  # t199u: 关键字最多 4 个字
KEYWORD_MAX_EN_WORDS = 3
KEYWORD_BG_RULE_ZH = (
    "关键字作背景（必须遵守）：\n"
    "- 先读懂这一场，再提炼" + KEYWORD_COUNT_ZH + "，说出这一场背后真正的东西：关键的情绪、根源、核心问题或转折，"
    "例如「避风港」「怕改变」「被看见」「隔门」。绝不是讲话里的句子、场景标题或编号。只有这几个词，没有句子、标题或说明。\n"
    + KEYWORD_PLACE_ZH + "\n"
    "- 画面（场景）是主体，关键词像场景里的一件东西，让人看了更有感觉。"
)
KEYWORD_BG_RULE_EN = (
    "Keyword as background (must follow):\n"
    "- First understand the scene, then distil " + KEYWORD_COUNT_EN + " naming what the scene really reveals: the key "
    "emotion, root cause, core problem or turning point (e.g. 避风港 \"safe harbor\", 怕改变, 被看见). Never a line from "
    "the dialogue, a scene title or a number. Only these words: no sentence, title or explanation.\n"
    + KEYWORD_PLACE_EN + "\n"
    "- The picture, the scene, stays the main content; the keywords are part of it and deepen its feeling."
)
# 去掉文字 / 用画面讲 / 关键字作背景 共用：不要任何独立的文字区。
NO_TEXT_PANEL_LINE = (
    "No separate text box, panel, board, card, screen, banner overlay, title bar, or caption area anywhere in the frame."
)


def short_keyword_hint(text: str) -> str:
    """把场景标题之类的长文字压成关键词提示：取第一段，中文最多 8 字，英文最多 3 词。"""
    raw = (text or "").strip()
    if not raw:
        return ""
    seg = next((p.strip() for p in re.split(r"[，。；：、！？,.;:!?|/（）()「」『』“”\"《》\[\]\n—–\-]+", raw) if p.strip()), raw)
    if re.search(r"[\u3400-\u9fff]", seg):
        seg = re.sub(r"\s+", "", seg)
        return seg[:KEYWORD_MAX_ZH]
    return " ".join(seg.split()[:KEYWORD_MAX_EN_WORDS])


def flow_caption_rule(text: str) -> str:
    """说明文字的三种处理，外加保留。图片、幻灯、视频用同一段。"""
    if text == "keywords":
        return (
            "Take the explanation text off the picture. Do not leave an empty space "
            "or a ring of decoration around nothing.\n"
            + REMOVE_BUBBLES_EN.replace("Image 1", "the picture") + "\n"
            + KEYWORD_BG_RULE_EN + "\n"
            "The speaking / dialogue in the scene content is only for understanding the moment; it is never drawn as "
            "text. Any speech bubble or caption already in the picture is removed.\n"
            "The meaning itself is shown through the people, the place, or the story. "
            "The center is full. It is not blank."
        )
    if text == "express":
        return (
            "No letters anywhere. No keyword, no caption, no subtitle, no title, no background writing, no speech bubble.\n"
            + REMOVE_BUBBLES_EN.replace("Image 1", "the picture") + "\n"
            + NO_TEXT_PANEL_LINE + "\n"
            "Do not leave an empty board in the middle, and do not leave a ring of decoration around a blank center.\n"
            "Show what that text meant through the people, the place, or the story, in the middle of the picture. "
            "The center carries the meaning. It stays full."
        )
    if text == "erase":
        return (
            "Remove the explanation text: captions beside the picture, under it, or in a box. "
            "Those words are not part of the drawing.\n"
            + REMOVE_BUBBLES_EN.replace("Image 1", "the picture") + "\n"
            "Do not leave an empty board, a blank panel, or a hole. "
            "Continue the same picture through that area: the place, the people, and the objects that belong there.\n"
            "Do not add new lettering. " + NO_TEXT_PANEL_LINE + "\n" + NO_BUBBLE_EN
        )
    return "Keep any words already drawn in the picture. They stay part of the picture. Do not add a new caption."


# t181u: 「把电脑转向 David」之类：方向写死在场景里，不要转向镜头 / 观众。
_FACING_VERBS = (r"轉向|转向|面向|朝向|轉給|转给|遞給|递给|遞向|递向|推向|推給|推给|拿給|拿给|指給|指给|給|给"
                 r"|toward|towards|faces|facing")
IN_SCENE_FACING_MARK = "not toward the camera"
NO_FOURTH_WALL_LINE = ("Everyone stays inside the scene: they look at each other or at what they are doing, and nothing "
                       "is held up, turned or shown to the camera or the viewer.")


_NUM_WORDS = {1: "1 person", 2: "2 people", 3: "3 people", 4: "4 people"}


def cast_lock_lines(names, background_ok: bool = False) -> list:
    """t182u: 人数锁：视频里正好这几个人，不加人、不复制；换姿势 / 位置都是同一个人自己走过去。
    t156u: background_ok（MiniMax 用）= 只锁演员；起始图里另外看得见的人是不说话的背景人物。"""
    names = [str(n or "").strip() for n in (names or []) if str(n or "").strip()]
    names = list(dict.fromkeys(names))
    if not names:
        return []
    n = len(names)
    who = names[0] if n == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    count = _NUM_WORDS.get(n, f"{n} people")
    if background_ok:
        cast = "1 cast member" if n == 1 else f"{n} cast members"
        return [
            f"Exactly {cast} in the whole video, {who}: anyone else already visible in <Picture 1> is a silent "
            "background person who keeps their lips closed and never speaks; no one is added, no one is duplicated, "
            "and each person appears only once. No animal appears unless it is already visible in <Picture 1>.",
            "Any change of pose or place in the description, such as sitting down, standing up or walking to the window, "
            "is made by that same person moving continuously from where they are in the start picture, never by a second copy.",
        ]
    return [
        f"Exactly {count} in the whole video, {who}: no one else appears, no one is duplicated, "
        "and each person appears only once. No animal appears unless it is already visible in the start picture.",
        "Any change of pose or place in the description, such as sitting down, standing up or walking to the window, "
        "is made by that same person moving continuously from where they are in the start picture, never by a second copy.",
    ]


_POSE_PLACES = (("窗", "the window"), ("書架", "the bookshelf"), ("书架", "the bookshelf"), ("門口", "the door"),
                ("门口", "the door"), ("門邊", "the door"), ("门边", "the door"), ("沙發", "the sofa"), ("沙发", "the sofa"),
                ("床", "the bed"), ("椅子", "a chair"), ("椅", "a chair"), ("書桌", "the desk"), ("书桌", "the desk"),
                ("桌", "the table"), ("牆", "the wall"), ("墙", "the wall"), ("陽台", "the balcony"), ("阳台", "the balcony"))


def _pose_place(clause: str) -> str:
    for key, en in _POSE_PLACES:
        if key in clause:
            return en
    return ""


_REAL_SIT = re.compile(r"坐下|坐到|坐回|坐進|坐进|入座|落座|走.{0,6}坐")
_REAL_STAND = re.compile(r"站起|起身|起立")
_REAL_LIE = re.compile(r"躺下|躺到|躺回|倒在")


def _pose_move(clause: str, strict: bool = False) -> str:
    """一个小句里的姿势 / 位置变化 → 英文动作；没有返回空。
    t156u: strict（MiniMax 用）= 只认真的变化（坐下 / 站起 / 躺下 / 走到…）；坐在 / 站在 / 躺在 是起始姿势，不算。"""
    place = _pose_place(clause)
    if strict:
        if _REAL_SIT.search(clause):
            return "sits down" + (f" on {place}" if place in ("a chair", "the sofa", "the bed") else
                                  f" at {place}" if place else "")
        if _REAL_STAND.search(clause):
            return "stands up"
        if _REAL_LIE.search(clause):
            return "lies down" + (f" on {place}" if place else "")
        if any(k in clause for k in ("走到", "走向", "走過去", "走过去", "走近", "來到", "来到")):
            return f"walks over to {place}" if place else "takes a few steps to a new spot in the room"
        return ""
    if "坐" in clause:
        return "walks over and sits down" + (f" on {place}" if place in ("a chair", "the sofa", "the bed") else
                                             f" at {place}" if place else "")
    if "站起" in clause:
        return "stands up"
    if "躺" in clause:
        return "lies down" + (f" on {place}" if place else "")
    if any(k in clause for k in ("走到", "走向", "走過去", "走过去", "走近", "來到", "来到")):
        return f"walks over to {place}" if place else "takes a few steps to a new spot in the room"
    return ""


def pose_move_lines(visual: str, names, strict: bool = False, skip=()) -> list:
    """t182u: visual 里某人换姿势 / 位置（坐、站起、走到…）：写成「就是起始图里那个人自己走过去」，尽量写出去哪里。
    t156u: strict = 只写真的变化；skip = 说话的人（说话时不走动，一律不写）。"""
    out, done = [], set(str(x) for x in (skip or ()))
    for clause in re.split(r"[。！？!?，,；;]", str(visual or "")):
        for nm in [str(n or "").strip() for n in (names or [])]:
            if not nm or nm in done or nm not in clause:
                continue
            move = _pose_move(clause, strict)
            if move:
                out.append(f"{nm} {move}, the same person as in the start picture moving there, never a second copy.")
                done.add(nm)
    return out


def facing_targets(visual: str, names) -> list:
    """visual 里「转向 / 递给 / 面向 + 人名」的人名（按出现顺序、去重）。"""
    text = str(visual or "")
    out = []
    for nm in [str(n or "").strip() for n in (names or [])]:
        if nm and nm not in out and re.search(rf"(?:{_FACING_VERBS})\s*(?:the\s+)?{re.escape(nm)}", text, re.I):
            out.append(nm)
    return out


def in_scene_direction_lines(visual: str, names) -> list:
    """视频提示词用：每个被「转向 / 递给」的人一句明确方向；有人时再加一句不对镜头。"""
    names = [str(n or "").strip() for n in (names or []) if str(n or "").strip()]
    lines = []
    for nm in facing_targets(visual, names):
        lines.append(
            f"Whatever is turned or shown to {nm} stays in the same hands and only turns sideways inside the scene "
            f"toward {nm}, the other person in the scene, {IN_SCENE_FACING_MARK}: its front faces {nm} and "
            f"turns away from the viewer."  # t388u: 不写 handed（东西不换手）
        )
    if names:
        lines.append(NO_FOURTH_WALL_LINE)
    return lines


def video_caption_rule(text: str) -> str:
    """t172u/t321u: 视频用。「保留 / 关键字作背景」= 起始图里本来就有的几个关键字原样留在背景（第二条说明，
    写清它不是讲话 / 字幕 / caption）；「去掉文字 / 用画面讲」只用正面短句，不提字幕。"""
    if text in IMAGE_TEXT_KEEP_CHOICES:
        return VIDEO_IMAGE_KEYWORDS_RULE
    if text == "express":
        return "Picture: the scene alone tells it; the frame holds no lettering."
    return ("Picture: lettering printed beside or under the start image is not part of the scene; "
            "continue the scene itself through that area.")


def _picture_flow_text_rule(text: str) -> str:
    return flow_caption_rule(text)


def _picture_flow_refs(listed: bool = False) -> str:
    """``listed``: the pasted pictures are numbered in ``Reference_images`` below (base picture + actor portraits)."""
    if listed:
        return (
            "Picture 1 is the picture to change.\n"
            "The pictures pasted after it are the people's reference portraits, numbered in Reference_images below. "
            "Follow that list for who is who.\n\n"
            + ACTOR_AGE_LOOK
        )
    return (
        "Picture 1 is the picture to change.\n"
        "Pictures after it, if any are pasted, are reference portraits of people already in picture 1, "
        "from the most important person to the next.\n"
        "Picture 2 is the most important person. Picture 3 is the second person. Further pictures continue in that order.\n"
        "Use a reference only when that picture is attached.\n"
        "When a reference is attached, that person keeps the face and the clothes in the reference. "
        "Keep that person's place, size, pose, and action from picture 1.\n"
        "Do not add a person who is not already in picture 1.\n\n"
        + ACTOR_AGE_LOOK
    )


def _picture_story_lines(
    *,
    narrative: str,
    use_visual: bool,
    use_speaking: bool,
    use_actor: bool,
    host_narrator: str,
    main_character: str,
    actor_override: str,
    region: str,
    era: str,
) -> list[str]:
    """当前这一场的叙事风格。规则与幻灯提示同一套。

    和幻灯不同的只有这一点：图已经在手上。``Shown`` 只作这张图的画面参考，故事靠 ``Said`` 来讲。
    """
    if narrative not in SLIDE_FLOW_NARRATIVE_NOTES:
        narrative = "story"
    lines = [
        "Narrative style. This one picture presents the current scene in the chosen style.",
        "The attached picture is the picture you work on.",
        "``Shown``, when it is given, is only a reference for the place, the angle, and the look. "
        "The story does not depend on it. If it is absent, the attached picture is enough.",
        (
            "``Dialogue``, when it is given, is the story itself: how it develops and the words the characters say to each other."
            if narrative == "story"
            else f"``{scene_content_label(narrative)}``, when it is given, is the main content of this scene, told by the 讲员. "
            "Nobody in the picture says it."
        ),
        "When the story needs a person who is not yet in the picture, add that person.",
        "When ``Actors`` is given, each person follows that entry: woman or man, chinese or english, and the age band.",
        "",
        SLIDE_FLOW_NARRATIVE_NOTES[narrative],
        "",
        _slide_flow_inputs_note(use_visual, use_speaking, use_actor, False, narrative),
        "",
    ]
    if narrative == "story":
        lines.append(_slide_flow_story_rules(use_visual, use_speaking, use_actor))
    elif narrative == "narration":
        lines.append(_slide_flow_narration_rules(use_visual, use_speaking, use_actor))
    else:
        lines.append(_slide_flow_report_rules(use_visual, use_speaking, use_actor))
    if use_actor:
        host = (host_narrator or "").strip()
        if host:
            lines.append(f"The host chosen for this project is {host}. The 讲员 entry in ``Actors`` is this person.")
        look = (main_character or "").strip()
        if look:
            lines.append(f"Keep this cast readable and consistent: {look}.")
    presentation = narrative in ("tech", "exec")
    if not presentation:
        phrase = setting_place_phrase(region, era)
        if phrase:
            lines.append(
                f"Place and period: {phrase}. "
                "Clothing, buildings, streets, objects, and faces must belong to this place and this time."
            )
    override = (actor_override or "").strip()
    if override and not presentation:
        if use_actor:
            lines.append(
                f"People override: draw every person in the picture as {override}. "
                "Keep each person's name, role, gender, and age from ``Actors``, "
                "but ignore any ethnicity, nationality, or period that the actor descriptions suggest."
            )
        else:
            lines.append(
                f"People override: every person who appears in the picture is {override}."
            )
    if use_actor:
        lines.extend(["", ACTOR_AGE_LOOK])
    lines.extend(["", SLIDE_FLOW_META_NOTE])
    return lines


def output_aspect_line(video_size: str = "", width=None, height=None) -> str:
    """出图比例，放在提示词最前面。video_size 是 "1920x1080" / "1080x1920"；也可以给宽高。"""
    w = h = 0
    try:
        if video_size and "x" in str(video_size):
            w, h = (int(v) for v in str(video_size).lower().split("x", 1))
        elif width and height:
            w, h = int(width), int(height)
    except (TypeError, ValueError):
        w = h = 0
    if w <= 0 or h <= 0:
        return ""
    if w >= h:
        return (f"OUTPUT FORMAT: 16:9 landscape ({w}x{h}). The output image MUST be 16:9 landscape (wider than tall).\n"
                "输出比例：16:9 横屏。输出的图片必须是 16:9。")
    return (f"OUTPUT FORMAT: 9:16 portrait ({w}x{h}). The output image MUST be 9:16 portrait (taller than wide).\n"
            "输出比例：9:16 竖屏。输出的图片必须是 9:16。")


def scene_speech_transform(actor_text: str) -> tuple[str, str] | None:
    """按出场的人决定这场文字怎么改。不出现的人不算。没有人就返回 None。"""
    import project_manager

    active = project_manager.active_actor_entries(actor_text)
    if not active:
        return None
    first = active[0]
    second = active[1] if len(active) > 1 else None
    first_role = first.get("role")
    second_role = second.get("role") if second else None
    if first_role == "person" and second_role == "person":
        return ("dialogue", "两人对话")
    if first_role == "host" and second_role == "person":
        return ("narrator_then_person", "旁白讲述，主人公回应")
    if first_role == "person" and second_role == "host":
        return ("person_then_narrator", "主人公说话，旁白解说")
    if first_role == "host":
        return ("narrator_only", "只有旁白")
    return ("person_only", "只有主人公说话")


def _scene_speech_snapshot(scene: dict | None) -> dict:
    import project_manager

    scene = scene if isinstance(scene, dict) else {}
    speaking = (scene.get("speak_action") or "").strip()
    return {
        "speak_action": speaking,
        "visual": (scene.get("visual") or "").strip(),
        "actor": project_manager.actor_text_for_generation(scene.get("actor") or ""),
    }


def build_split_scene_prompt(
    scene: dict,
    channel_id: str,
    project_override: dict | None = None,
    previous: dict | None = None,
    following: dict | None = None,
) -> tuple[str, str]:
    """把当前这一场拆成多场的提示词。正文来自频道 ``channel_prompt.split_scene``。"""
    import config

    modes = config.get_channel_prompt_modes(channel_id, project_override)
    instruction = (modes.get("split_scene") or "").strip()
    if not instruction:
        import config_channel
        instruction = config_channel.SCENE_SPLIT_MANY.strip()

    def dump(item: dict | None, empty: str) -> str:
        if not item:
            return empty
        return json.dumps(_scene_speech_snapshot(item), ensure_ascii=False, indent=2)

    lines = [
        instruction.strip(),
        "",
        "前一场只作衔接，不要改写，也不要放进返回的数组：",
        dump(previous if isinstance(previous, dict) else None, empty="（没有前一场）"),
        "",
        "要拆开的这一场：",
        dump(scene if isinstance(scene, dict) else None, empty="（没有）"),
        "",
        "后一场只作衔接，不要改写，也不要放进返回的数组：",
        dump(following if isinstance(following, dict) else None, empty="（没有后一场）"),
    ]
    return "拆成多场", "\n".join(lines)


def build_scene_speech_transform_prompt(
    scene: dict,
    previous: dict | None = None,
    following: dict | None = None,
    span: int = 1,
    later: list | None = None,
) -> tuple[str, str] | None:
    """「话合成一段」：按当前 actor，把后面连续一两场（span 为 2 或 3）的内容并进这一段对话。
    t466u: 只改这一场（span=1）已去掉，它的规则并进了场扩展的细化本场。"""
    import project_manager

    scene = scene if isinstance(scene, dict) else {}
    actor_text = scene.get("actor") or ""
    picked = scene_speech_transform(actor_text)
    if not picked:
        return None
    kind, label = picked
    active = project_manager.active_actor_entries(actor_text)
    speakers = active[:3]
    silent = active[3:4]

    def who(row: dict) -> str:
        from utility import actor_format as _actor_format  # t281: 新写法称呼 + 位置

        body = (row.get("body") or "").strip()
        pos = active.index(row) + 1 if row in active else None
        return _actor_format.ref_who({"role": row.get("role"), "name": body}, pos=pos, zh=True)

    def tone(row: dict) -> str:
        if row.get("role") == "host":
            return "用讲员的旁白口吻，第三人称讲述这场看到的事"
        return "用这个人自己的口气说话"

    slots = []
    for index, row in enumerate(speakers, 1):
        slots.append(f"<{index}> 是 {who(row)}。这个人开口时用这个口气：{tone(row)}。")
    if len(speakers) == 1:
        slots.append("只有这一个人说话。可以不写 <1>。")
    elif kind == "dialogue":
        slots.append("这几个人在对话，第二个人回应第一个人。这场没有讲员。")
    elif kind == "person_then_narrator":
        slots.append("讲员用旁白口吻解说这场，不要把人物刚说的话再念一遍。")
    elif kind == "narrator_then_person":
        slots.append("讲员先把这场讲清楚，人物再回应。")
    if silent:
        slots.append(f"第4个是 {who(silent[0])}。这个人只出现在画面里，不要给他台词，不要写 <4>。")

    span = 3 if span >= 3 else 2
    later_scenes = [item for item in (later or []) if isinstance(item, dict)]
    merged = [scene, *later_scenes[: span - 1]]
    if len(merged) < span:
        return None
    after_ref = later_scenes[span - 1] if len(later_scenes) >= span else None

    def dump(item: dict | None, *, empty: str) -> str:
        if not item:
            return empty
        return json.dumps(_scene_speech_snapshot(item), ensure_ascii=False, indent=2)

    lines = [
        "只调整 speaking，使它和当前这场 actor 的位置一致。没有 voiceover。",
        "speaking 是整段对话。用 <N> 标明 actor 里第几个人在说，从 1 起。开口的最多三个人。第四个只出镜，不说话。",
        "同一个人继续说，直到下一个 <N>。可以来回说好几次。",
        "名叫「不出现」的人不算。讲员如果是不出现，这场就没有讲员。",
        "visual 是画面描述，原样保留，不要改写，也不要放进返回的 JSON。",
        "actor 不要改，也不要放进返回的 JSON。",
        "actor 里已经写了年龄段：kids、youth、teenager、mature、senior。说话的口气按这个年龄段来。不要另判一个年龄。",
        "用原来的语言来写。",
        "说的时候留一点间隙，不要赶着把字塞满。",
        "说话时自然带出这些人是谁、彼此是什么关系、以前有过什么交集，让听众听得出来。",
        "朋友、主客、家人或其他关系，都从下面已经写出的内容里取，不要另编一套关系。",
    ]
    if span == 2:
        lines[0:0] = [
            "把当前这场和紧接着的下一场合成一段对话，写入当前这场的 speaking。",
            "两场里已经写出的事都要说到，按原来的先后，连成一来一往。",
            "前一场只用来接上刚才的事。再下一场只用来通向后面的事。这两场的整段情节不要搬进对话。",
        ]
        lines.extend([
            "speaking 用大约 16 到 20 秒说完这两场。不要超过 22 秒。",
            "两场的话如果太长，就压到这个时长里，两场的关键事仍要留下。",
            "两场的话如果太短，就按这两场已经写出的情景补到接近 16 秒。不要另编没有的情节。",
        ])
    else:
        lines[0:0] = [
            "把当前这场、下一场、再下一场这三场合成一段对话，写入当前这场的 speaking。",
            "三场里已经写出的事都要说到，按原来的先后，连成一来一往。",
            "前一场只用来接上刚才的事。三场之后的那场只用来通向后面的事。这两场的整段情节不要搬进对话。",
        ]
        lines.extend([
            "speaking 用大约 22 到 28 秒说完这三场。不要超过 30 秒。",
            "三场的话如果太长，就压到这个时长里，三场的关键事仍要留下。",
            "三场的话如果太短，就按这三场已经写出的情景补到接近 22 秒。不要另编没有的情节。",
        ])
    lines.extend(["", *slots, "", "只返回一个 JSON 对象，键只有 speaking。不要解释。", ""])
    lines.extend([
        "前一场（衔接）：",
        dump(previous if isinstance(previous, dict) else None, empty="（没有前一场）"),
        "",
    ])
    for offset, item in enumerate(merged):
        title = "当前这场（要说完）" if offset == 0 else f"后面第{offset}场（要说完）"
        lines.extend([title + "：", dump(item, empty="（没有）"), ""])
    tail_title = "合并之后的一场（衔接）"
    lines.extend([
        tail_title + "：",
        dump(after_ref, empty="（没有这场）"),
    ])
    text = "\n".join(lines)
    shown = f"{label}（{span}场）"
    return shown, text


def _target_style_prompt(*, remove_text: bool, style: str, period: str) -> str:
    """把画面转成项目选定的风格。remove_text 时同时去掉说明文字。"""
    lines = [
        "This prompt has two uses. Follow only the section that matches the tool.",
        "",
        "IMAGE — one still picture.",
        "Keep the same composition, the same people, the same action, and the same story moment.",
        "Do not add people. Do not change who is doing what.",
        "Do not keep the original drawing style.",
        f"Restyle the whole picture into this target style: {style}.",
        "Faces, clothes, the place, and the objects all take that style. The story in the picture stays the same.",
    ]
    if remove_text:
        lines.extend([
            "Remove the explanation text. "
            "Story pictures and comic pages often have captions beside the picture, under it, or in a box, "
            "telling what the scene means or which part of the story this is.",
            "Those words are not part of the drawing. Remove them.",
            "Fill those areas with the picture that belongs there: paper, sky, wall, ground, or the rest of the illustration.",
            "Do not leave empty boxes. Do not redraw the story.",
        ])
    else:
        lines.append("Keep any words already drawn in the picture, restyled to match the target style.")
    lines.extend([
        "",
        "VIDEO — a clip that starts from the attached picture.",
        "Frame one is the attached picture, unchanged, in its original style.",
        f"Across the whole clip, the picture moves little by little into this target style: {style}.",
        "The change must be a visible gradient. A viewer should see the style change step by step. "
        "Do not cut, do not swap styles in one frame, do not finish the change in the first moments.",
        "While the style is changing, the people begin to perform: small motion first, "
        "then the action already shown in the picture.",
        "Keep the same people, the same place, and the same composition.",
        "Do not add people. Do not change who is doing what.",
    ])
    if remove_text:
        lines.extend([
            "Frame one still has the explanation text.",
            "The captions fade away little by little until the picture is clean. "
            "A viewer should see the words disappear, not a cut.",
            "Fill those areas with the picture that belongs there.",
        ])
    if period:
        lines.extend(["", period])
    return "\n".join(lines)


def build_picture_transform_prompt(kind: str, region: str, era: str, visual_style: str = "") -> str:
    """同一段提示词写明两条路：静图直接变成结果；视频从原图渐变到结果，同时开始表演。"""
    kind = (kind or "").strip()
    phrase = setting_place_phrase(region, era)
    period = ""
    if phrase:
        period = (
            f"Place and period: {phrase}. "
            "Clothing, buildings, streets, objects, and faces must belong to this place and this time."
        )
    if kind == "detext":
        lines = [
            "This prompt has two uses. Follow only the section that matches the tool.",
            "",
            "IMAGE — the same picture with the explanation text removed.",
            "Remove captions, titles, and paragraphs that explain the story. They are plain text, not part of the drawing.",
            "Fill those areas with the picture that belongs there: paper, sky, wall, or the rest of the illustration.",
            "Keep the people, the scene, the composition, and the drawing style.",
            "Do not add people. Do not redraw the story.",
            "",
            "VIDEO — a clip that starts from the attached picture.",
            "Frame one still has the explanation text.",
            "The text fades away little by little until the picture is clean. A viewer should see it disappear, not a cut.",
            "While the text goes, the people begin to perform the action already in the picture.",
            "Keep the same people, the same place, and the same drawing style.",
        ]
        if period:
            lines.extend(["", period])
        return _with_picture_character_refs("\n".join(lines))
    if kind in ("softer", "softer_no_text", "to_style", "to_style_no_text"):
        style = (visual_style or "").strip()
        if not style:
            raise ValueError("请先在项目里选定画面风格。")
    if kind in ("softer", "softer_no_text"):
        return _with_picture_character_refs(
            _softer_transform_prompt(
                remove_text=(kind == "softer_no_text"),
                style=style,
                period=period,
            )
        )
    if kind in ("to_style", "to_style_no_text"):
        return _with_picture_character_refs(
            _target_style_prompt(
                remove_text=(kind == "to_style_no_text"),
                style=style,
                period=period,
            )
        )
    if kind == "realistic" and not period:
        raise ValueError("真实画面需要先选定地域和时代。")
    if kind == "extract":
        lines = [
            "This prompt has two uses. Follow only the section that matches the tool.",
            "",
            "IMAGE — one clean upper-body portrait of each person already in the attached picture.",
            "Extract every person. Do not add anyone. Do not drop anyone.",
            "Show each person from the waist up, turned to face the viewer.",
            "If two people are facing each other, both turn toward the camera.",
            "Facial features must be large and readable: eyes, nose, mouth, face shape.",
            "Clothes must be clear: color, cut, collar, sleeves, pattern.",
            "Hands are empty and still. Remove anything they were holding: cups, fans, books, tools, weapons, cloth, or any other object.",
            "Remove the action, the furniture, the scenery, the writing, and every other prop. Nothing remains except the person.",
            "Keep each person's identity, age, and the clothes they already wear.",
            "Plain empty background. A clean picture of the face and the clothes.",
            "",
            "VIDEO — a clip that starts from the attached picture.",
            "Frame one is the attached picture, unchanged.",
            "Each person slowly turns to face the camera, puts down whatever is in their hands, and the shot settles on a clean upper body.",
            "The change must be a visible gradient. Do not cut.",
            "By the end: waist-up, empty hands, readable face, clear clothes, plain background, no objects left.",
            "Do not add people. Do not change who they are or what they wear.",
        ]
        if phrase:
            lines.extend([
                "",
                f"Place and period: {phrase}. "
                "The clothes and the face belong to this place and this time. "
                "Do not bring back buildings, streets, or objects.",
            ])
        return _with_picture_character_refs("\n".join(lines))
    still, video_end = _picture_transform_body(kind, period)
    lines = [
        "This prompt has two uses. Follow only the section that matches the tool.",
        "",
        "IMAGE — one still picture.",
        "Keep the same composition, the same people, the same action, and any words already drawn.",
        "Do not add people. Do not change who is doing what.",
        "Output this finished look: " + still,
        "",
        "VIDEO — a clip that starts from the attached picture.",
        "Frame one is the attached picture, unchanged, in its original style "
        "(line art, watercolor, ink, color painting, or a real scene — whatever it already is).",
        "Across the whole clip, the style moves little by little toward " + video_end + ".",
        "The change must be a visible gradient. A viewer should see it happen step by step. "
        "Do not cut, do not swap styles in one frame, do not finish the change in the first moments.",
        "While the style is changing, the people begin to perform: small motion first, "
        "then the action already shown in the picture. Style change and performance happen together.",
        "Keep the same people, the same place, and the same composition.",
        "Do not add people. Do not change who is doing what.",
    ]
    if period:
        lines.extend(["", period])
    return _with_picture_character_refs("\n".join(lines))

# NotebookLM 导出：四大类 × 子类型（UI 菜单与 build 函数共用）
NOTEBOOKLM_EXPORT_VARIANTS: dict[str, list[tuple[str, str]]] = {
    "image": [
        ("single", "单图 · 一张概括全部场景"),
        ("slideshow", "幻灯片 · 每场景独立一图"),
    ],
    "video": [
        ("act_one", "只演不说 · 单画面（动作/表情/场景演进，讲员可评述）"),
        ("act_two", "只演不说 · 两画面（起始画面到结束画面，讲员可评述）"),
    ],
}

_NB_EXPORT_DEFAULT_VARIANT = {
    "image": "slideshow",
    "video": "act_one",
}


def normalize_nb_export_mode(mode: str, variant: str = "") -> tuple[str, str]:
    """解析 ``image/slideshow``、``image_slideshow`` 或 legacy ``image`` → (base, variant)。"""
    raw = (mode or "").strip()
    if raw == "speak":
        raw = "video"
    if "/" in raw:
        base, var = raw.split("/", 1)
        base, var = base.strip(), var.strip()
    elif "_" in raw:
        base, var = raw.split("_", 1)
        base, var = base.strip(), var.strip()
    else:
        base, var = raw, (variant or "").strip()
    if base not in NOTEBOOKLM_EXPORT_VARIANTS:
        raise ValueError(f"Unknown NotebookLM export mode: {mode!r}")
    if not var:
        var = _NB_EXPORT_DEFAULT_VARIANT[base]
    if base == "video" and var in (
        "motion",
        "act_quiet",
        "word_in_image",
        "scene_real",
        "interact",
        "inner",
    ):
        var = "act_one"
    elif base == "video" and var == "start_end":
        var = "act_two"
    valid = {v for v, _ in NOTEBOOKLM_EXPORT_VARIANTS[base]}
    if var not in valid:
        raise ValueError(f"Unknown variant {var!r} for mode {base!r}")
    return base, var


def nb_export_mode_label(mode: str, variant: str = "") -> str:
    """人类可读标签，供弹窗标题使用。"""
    base, var = normalize_nb_export_mode(mode, variant)
    labels = {v: lbl for v, lbl in NOTEBOOKLM_EXPORT_VARIANTS[base]}
    base_names = {
        "image": "Image",
        "video": "Video",
    }
    return f"{base_names.get(base, base)} · {labels.get(var, var)}"


_NB_EXPORT_CAT_LABELS = {
    "image": "Image 幻灯片",
    "video": "Video 视频",
}

_NB_EXPORT_CHOICE_ALIASES = {
    "单图": ("image", "single"),
    "image/单图": ("image", "single"),
    "image/single": ("image", "single"),
    "image_single": ("image", "single"),
    "slideshow": ("image", "slideshow"),
    "image/slideshow": ("image", "slideshow"),
    "image/幻灯片": ("image", "slideshow"),
    "纯画面": ("video", "act_one"),
    "video/纯画面": ("video", "act_one"),
    "video/motion": ("video", "act_one"),
    "video_motion": ("video", "act_one"),
    "motion": ("video", "act_one"),
    "act_quiet": ("video", "act_one"),
    "video/act_quiet": ("video", "act_one"),
    "文字动画": ("video", "act_one"),
    "心里话": ("video", "act_one"),
    "原画面": ("video", "act_one"),
    "start_end": ("video", "act_two"),
    "两画面": ("video", "act_two"),
}

# Grok 场景 video：NotebookLM 提示词（不含图片）
GROK_SCENE_VIDEO_NB_VARIANTS: list[tuple[str, str, str]] = [
    ("video", "act_one", "只演不说 · 单画面（动作/表情/场景演进，讲员可评述）"),
    ("video", "act_two", "只演不说 · 两画面（起始画面到结束画面，讲员可评述）"),
]
GROK_SCENE_VIDEO_NB_DEFAULT_INDEX = 1


def grok_scene_video_nb_export(index: int | None = None) -> tuple[str, str, str]:
    """``index`` 从 1 到列表长度 → ``(base, variant, short_label)``."""
    rows = GROK_SCENE_VIDEO_NB_VARIANTS
    if not rows:
        return ("video", "act_one", "只演不说 · 单画面")
    try:
        i = int(index) if index is not None else GROK_SCENE_VIDEO_NB_DEFAULT_INDEX
    except (TypeError, ValueError):
        i = GROK_SCENE_VIDEO_NB_DEFAULT_INDEX
    if i < 1 or i > len(rows):
        i = GROK_SCENE_VIDEO_NB_DEFAULT_INDEX
    base, var, lbl = rows[i - 1]
    return base, var, lbl


def grok_scene_video_nb_choice_label(index: int | None = None) -> str:
    base, var, short = grok_scene_video_nb_export(index)
    try:
        return nb_export_mode_label(base, var)
    except ValueError:
        return f"{base}/{var} · {short}"


def format_grok_scene_video_nb_choices() -> str:
    lines = [f"grv <profile> <1…{len(GROK_SCENE_VIDEO_NB_VARIANTS)}>  video 提示词变体："]
    for i, (base, var, lbl) in enumerate(GROK_SCENE_VIDEO_NB_VARIANTS, start=1):
        cat = _NB_EXPORT_CAT_LABELS.get(base, base)
        lines.append(f"  {i}: {cat} / {lbl}  ({base}/{var})")
    default = GROK_SCENE_VIDEO_NB_DEFAULT_INDEX
    lines.append(f"默认：{default}（{grok_scene_video_nb_choice_label(default)}）")
    return "\n".join(lines)


GROK_SCENE_VIDEO_NB_CHOICE = "只演不说 · 单画面"


def notebooklm_export_flat_choices(lang_label: str = "") -> list[tuple[str, str, str]]:
    """Flatten nested NotebookLM menu → ``[(label, base, variant), ...]``.

    CLI 用编号单选代替 GUI 的两级菜单。第一项是 Image / 单图。
    """
    suffix = f" ({lang_label})" if (lang_label or "").strip() else ""
    out: list[tuple[str, str, str]] = []
    for base, variants in NOTEBOOKLM_EXPORT_VARIANTS.items():
        cat = _NB_EXPORT_CAT_LABELS.get(base, base) + suffix
        for var, var_label in variants:
            out.append((f"{cat} / {var_label}", base, var))
    return out


def parse_nb_export_choice(want: str) -> tuple[str, str] | None:
    """Parse ``image/single`` / ``image/单图`` / ``单图`` → ``(base, variant)``."""
    raw = (want or "").strip()
    if not raw:
        return None
    compact = raw.lower().replace(" ", "")
    for alias, pair in _NB_EXPORT_CHOICE_ALIASES.items():
        if alias.lower().replace(" ", "") == compact:
            return pair
    try:
        return normalize_nb_export_mode(raw)
    except ValueError:
        return None


def _image_painting_direction(scene: dict, use_visual: bool = True) -> str:
    parts: list[str] = []
    vis = (scene.get("visual") or scene.get("story") or "").strip() if use_visual else ""
    from utility.actor_format import migrate as _actor_new  # t280: 提示词里的 actor 一律新写法

    actor = _actor_new(scene.get("actor") or "").strip()
    speaking = (scene.get("speak_action") or "").strip()
    caption = (scene.get("caption") or "").strip()
    if caption:
        parts.append(f"Scene title: {caption}")
    if vis:
        parts.append(f"Scene visual: {vis}")
    if actor:
        parts.append(f"Character (actor): {actor}")
    if speaking:
        parts.append(
            "Speaking (<N> is that person's place in actor; paint who speaks and the mood in face, eyes, posture, gesture — NOT as on-image text): "
            + speaking
        )
    voiceover = (scene.get("voiceover") or "").strip()
    if voiceover:
        parts.append("Voiceover: " + voiceover)
    return "\n".join(parts)


def _slim_scene_fields(scene: dict, keys: tuple[str, ...]) -> dict:
    """从场景 dict 按字段名裁剪非空值。"""
    slim: dict = {}
    for k in keys:
        val = scene.get(k)
        if isinstance(val, str):
            if not val.strip():
                continue
        elif not val:
            continue
        slim[k] = val
    return slim


# 工作流场景 dict 中的媒体/技术字段，NotebookLM 导出一律剔除
_NOTEBOOKLM_WORKFLOW_ONLY_KEYS = frozenset({
    "id",
    "environment",
    "start",
    "end",
    "duration",
    "zero",
    "zero_image",
    "zero_audio",
    "zero_image_last",
    "zero_left",
    "zero_right",
    "clip",
    "clip_audio",
    "clip_image",
    "clip_image_last",
    "clip_left",
    "clip_right",
    "narration",
    "narration_audio",
    "narration_image",
    "narration_image_last",
    "narration_left",
    "narration_right",
    "visual_style",
    "clip_animation",
    "narration_animation",
    "title_font",
    "extension",
    "cinematography",
    "story",
})


def _notebooklm_scene_content_base(scene: dict) -> dict:
    """工作流/列表场景 → 仅保留 NotebookLM 文案字段（就地 normalize）。"""
    import project_manager

    if not isinstance(scene, dict):
        return {}
    out = {
        k: v
        for k, v in scene.items()
        if k not in _NOTEBOOKLM_WORKFLOW_ONLY_KEYS
    }
    project_manager.normalize_scene_content_item_for_workflow(out)
    if "actor" in out:
        out["actor"] = project_manager.actor_text_for_generation(out.get("actor") or "")
    return out


def scene_payload_for_notebooklm_export(
    scenes: list, mode: str, variant: str = "", narrator: str = "", use_visual: bool = True
) -> list[dict]:
    """按 NotebookLM 导出模式裁剪 scene JSON。``use_visual=False`` 时图片模式不带场景描述。"""
    base, var = normalize_nb_export_mode(mode, variant)

    new_scenes = []
    for scene in scenes:
        new_scene = _notebooklm_scene_content_base(scene)

        if base == "video":
            if var in ("act_one", "act_two"):
                new_scenes.append(
                    _slim_scene_fields(
                        new_scene,
                        ("actor", "visual", "speak_action"),
                    )
                )
                continue
            slim = _slim_scene_fields(
                new_scene,
                ("visual", "speak_action"),
            )
            slim["show_this_content_____not_speaking"] = new_scene.pop("speak_action", "")
            new_scenes.append(slim)
            continue

        # To Generate Image
        slim = {}
        painting = _image_painting_direction(new_scene, use_visual)
        if painting:
            slim["show_this_content"] = painting
        new_scenes.append(slim)

    return new_scenes


def scene_payload_for_slideshow_images(
    scenes: list, mode, variant: str = "", narrator: str = ""
) -> list[dict]:
    """兼容旧名；委托 ``scene_payload_for_notebooklm_export``。"""
    return scene_payload_for_notebooklm_export(scenes, mode, variant, narrator=narrator)


NOTEBOOKLM_VIDEO_ACT_SPEECH = """
** Story people do not speak. No lip-sync. A 人物 line is not heard.
** Show the story through action, facial expression, and how the scene changes. Use ``visual`` for that change.
** Read ``actor`` from left to right. Skip anyone named 不出现. Entry 1's text is ``speaking``. Entry 2's text, if any, is ``voiceover``.
** A 讲员 in entry 1 or entry 2 may speak that entry's line aloud as commentary.
** A 讲员 listed in ``actor`` (the entry written H, a space, then the look) appears on screen, says only that commentary, then leaves. Face and clothes match the 讲员's reference portrait.
** If no 讲员 is listed in ``actor``, nobody speaks on screen. Any commentary is an off-screen voice-over: no narrator is drawn and no mouth moves. Otherwise action, expression, and place sounds only.
** When the 讲员 speaks, every 人物 mouth stays closed. One voice at a time. No music.
"""

NOTEBOOKLM_VIDEO_ACT_ONE = """
** One scene picture is attached. Picture 1 is the only scene. Keep the same place and the same people.
** Evolve action, expression, and the scene inside this one picture. Do not cut to a second scene.
** Pictures after picture 1 are actor references, in ``actor`` order, skipping 不出现.
** A 人物 reference only shows who is already in picture 1. Do not walk a 人物 in or out. That mouth stays closed.
""" + NOTEBOOKLM_VIDEO_ACT_SPEECH

NOTEBOOKLM_VIDEO_ACT_TWO = """
** Picture 1 is the opening scene. Picture 2 is the ending scene.
** Move from picture 1 to picture 2. The audience sees the start, the change, and the end.
** Carry that change with action, facial expression, and the place itself.
** Pictures after picture 2 are actor references, in ``actor`` order, skipping 不出现.
** A 人物 reference only shows who is already in the scenes. Do not walk a 人物 in or out. That mouth stays closed from the opening frame through the ending frame.
""" + NOTEBOOKLM_VIDEO_ACT_SPEECH

VIDEO_FLOW_FRAME_CHOICES = (
    ("one", "单画面"),
    ("two", "多画面"),
)
VIDEO_FLOW_BACKGROUND_CHOICES = (
    ("none", "不加"),
    ("art_text", "背景文字"),
    ("bubble", "思想泡泡"),
)
def video_style_evolution_rule(style: str) -> str:
    return (
        f"Style evolution: Start on picture 1 in its original style. Over the first 4–5 seconds, "
        f"gradually transform the image itself into {style}, aiming to reach the finished style at about 5 seconds. "
        "Show clearly visible intermediate stages, including a halfway look. "
        "For a hand-drawn comic, gradually develop its linework into full color, dimensional textures and lighting "
        "suited to the target style. Keep the same people, setting and composition throughout. "
        "No abrupt cut, page turn, dissolve, wipe or flash. Once reached, maintain the target look."
    )


VIDEO_FLOW_EVOLVE_CHOICES = (
    ("keep", "风格不变"),
    ("to_style", "演进到目标风格"),
    ("to_style_return", "演进到目标再回原风格"),
)
# 翻书 / 叠化收成来回演进：原风格走到目标风格，再走回原风格。
_EVOLVE_ALIASES = {"to_style_page": "to_style_return", "to_style_dissolve": "to_style_return"}
VIDEO_KIND_CHOICES = (
    ("speak", "说话动作"),
    ("talk", "配说话唱歌"),
    ("still", "配背景 · 基本不动"),
    ("report", "配背景 · 讲演报告"),
    ("city", "配背景 · 城市沉思"),
    ("site", "配背景 · 现场查看"),
    ("story_link", "故事表演 · 连接"),
    ("story_chain", "故事表演 · 分节"),
    ("story_fit", "故事表演 · 一次"),
)
VIDEO_AUDIO_KINDS = ("talk",)
VIDEO_BG_KINDS = ("still", "report", "city", "site")
VIDEO_OWN_SOUND_KINDS = ("speak",)


def normalize_video_evolve(evolve: str) -> str:
    """不认识的演进当风格不变。旧的翻书 / 叠化当成来回演进。"""
    key = _EVOLVE_ALIASES.get(str(evolve or "").strip(), str(evolve or "").strip() or "keep")
    if key not in {k for k, _ in VIDEO_FLOW_EVOLVE_CHOICES}:
        return "keep"
    return key


def normalize_video_kind(kind: str, audio_mode: str = "") -> str:
    """视频类型。旧的配说话、配唱歌都收成配说话唱歌。旧项目只存了场景音频时，也对上配说话唱歌。"""
    key = str(kind or "").strip()
    if key == "sing":
        return "talk"
    if key == "desk":
        return "site"
    if key == "music":
        return "still"
    if key in {k for k, _ in VIDEO_KIND_CHOICES}:
        return key
    audio = str(audio_mode or "").strip()
    if audio in ("talk", "sing"):
        return "talk"
    if audio == "music":
        return "still"
    return "speak"


def video_kind_develop(kind: str, saved_develop: str = "") -> str:
    """视频类型决定画面怎样发展。旧项目若只存了说话动作，再加故事发展类型，就用那个发展类型。"""
    key = normalize_video_kind(kind)
    if key in ("story_link", "story_chain", "story_fit"):
        return "perform"
    if key in ("still", "report", "city", "site"):
        return key
    if key == "speak":
        old = str(saved_develop or "").strip()
        if old == "desk":
            old = "site"
        if old in ("still", "report", "city", "site", "perform"):
            return old
    return "speak"


def migrate_video_kind(kind: str, audio_mode: str = "", saved_develop: str = "") -> str:
    """打开旧项目时，把说话动作加上的发展类型收成现在的视频类型。配说话、配唱歌收成配说话唱歌。"""
    key = normalize_video_kind(kind, audio_mode)
    if key != "speak":
        return key
    old = str(saved_develop or "").strip()
    if old == "desk":
        return "site"
    if old in ("still", "report", "city", "site"):
        return old
    return "speak"


def duration_follows_audio(kind: str) -> bool:
    """配说话唱歌只用自动。配背景在这一场有音频时也跟音频。

    分成几段只看预览里有几张图。音频按段数等分。一段超过这台 MiniMax 的上限，就按上限生成，回来再缩回这一段原来的音频。
    导入后接回原来的音频，成片长度跟原来的音频一样。
    说话动作和故事表演没有自动，只能选 15 秒、10 秒或 5 秒。
    """
    return normalize_video_kind(kind) in VIDEO_AUDIO_KINDS + VIDEO_BG_KINDS


def video_style_roundtrip_rule(style: str, camera: str = "none", seconds: float = 15.08) -> str:
    """一个连续镜头：原风格渐渐变成目标风格，再渐渐回到原风格。运镜嵌在同一次移动里。

    时间比例照清明项目那条 15.08 秒的鸟瞰：前约 3.5 秒进入并苏醒，中间停在目标风格，
    最后约 3.5 秒升回原来的构图和画风。秒数按这一段的实际长度缩放。
    """
    style = (style or "").strip() or "the target style"
    try:
        total = float(seconds or 0)
    except (TypeError, ValueError):
        total = 0.0
    if total < 5:
        total = 15.08
    enter = total * 3.5 / 15.08
    leave = total * 11.5 / 15.08
    camera = normalize_video_camera(camera)
    moves = {
        "none": (
            "The camera stays locked and static on picture 1's framing the whole time: no swoop, no circling arc, "
            "no orbit, no rotation, no pan, no drift; only the style changes."
        ),
        "push_pull": (
            "The camera dollies in to a near view while the style becomes the target look, "
            "holds that near view, then pulls back to the original framing as the original style returns."
        ),
        "push": (
            "The camera starts wide and dollies in to a near view while the style becomes the target look, "
            "holds that near view, then pulls back to the original wide framing as the original style returns."
        ),
        "pull": (
            "The camera starts near and dollies out to a wide view while the style becomes the target look, "
            "holds that wide view, then moves back to the original near framing as the original style returns."
        ),
        "track": (
            "While the picture is in the target style, the camera travels alongside the action and stays with it, "
            "then eases back to picture 1's original framing as the original style returns."
        ),
        "arc": (
            "While the picture is in the target style, the camera slowly circles partway around the subject, one smooth turn, "
            "then eases back to picture 1's original framing as the original style returns."
        ),
    }
    move = moves.get(camera, moves["none"])
    _still = camera == "none"
    return (
        "Style round trip, one continuous shot, gradual, no cut. "
        f"0.00s–{enter:.2f}s: begin exactly on picture 1 in its own style. {move} "
        f"{'Gradually' if _still else 'As the camera moves'}, that original look deepens step by step into {style}: "
        "show the starting look, a halfway look, and the finished look. Do not land on the finished style in the first moment. "
        f"{enter:.2f}s–{leave:.2f}s: the picture is fully {style}. Same people, same place, same objects as picture 1. "
        "The action of this clip plays in this middle. "
        f"{leave:.2f}s–{total:.2f}s: " + ("the framing stays picture 1's original framing and" if _still else "the camera eases back to picture 1's original framing and") + f" the look resolves "
        "back into picture 1's original style, settling on that original picture at the last frame. "
        "No page turn, no flash, and no second scene. The style change is not a cut."
    )
VIDEO_FLOW_CAMERA_CHOICES = (
    ("none", "固定镜头"),
    ("push", "拉近"),
    ("pull", "拉远"),
    ("push_pull", "先拉近后拉远"),
    ("track", "跟拍"),
    ("arc", "环绕"),
)
# 旧的特写并进拉近（由远到近）。转镜并进环绕。延时改到「转场」。旧的广角改成固定镜头。
_CAMERA_ALIASES = {"close": "push", "rotate": "arc", "timelapse": "none", "wide": "none"}
_MOTION_TO_CAMERA = {"转镜 (Rotate)": "arc"}
VIDEO_FLOW_TRANSITION_CHOICES = (
    ("still", "不转场"),
    ("time", "不转场 · 时间变"),
    ("once", "一次转场"),
    ("once_time", "一次转场 · 时间变"),
)


def normalize_video_camera(camera: str) -> str:
    """旧的特写收成拉近，转镜收成环绕。不认识的值当默认。"""
    key = _CAMERA_ALIASES.get(str(camera or "").strip(), str(camera or "").strip() or "none")
    if key not in {k for k, _ in VIDEO_FLOW_CAMERA_CHOICES}:
        return "none"
    return key


def normalize_video_transition(value: str, camera: str = "") -> str:
    """转场四档。以前运镜里的延时 = 不转场但时间光线变。"""
    key = str(value or "").strip()
    if key in {k for k, _ in VIDEO_FLOW_TRANSITION_CHOICES}:
        return key
    if str(camera or "").strip() == "timelapse":
        return "time"
    return "still"


def video_flow_choice_label(
    frames: str,
    background: str,
    evolve: str,
    camera: str = "none",
    motion: str = "",
    narrative: str = "story",
    text: str = "erase",
) -> str:
    """把这几组选择写成一行，供窗口标题和提示词开头使用。"""
    narrative_label = dict(SLIDE_FLOW_NARRATIVE_CHOICES).get(narrative, narrative).split("（")[0]
    frame_label = dict(VIDEO_FLOW_FRAME_CHOICES).get(frames, frames)
    caption_label = dict(FLOW_CAPTION_CHOICES).get(text, text)
    parts = [narrative_label, frame_label, caption_label]
    if text == "keep":
        bg_label = dict(VIDEO_FLOW_BACKGROUND_CHOICES).get(background, background)
        parts.append(bg_label)
    if frames != "two":
        evolve_label = dict(VIDEO_FLOW_EVOLVE_CHOICES).get(evolve, evolve)
        parts.append(evolve_label)
    if camera and camera != "none":
        parts.append(dict(VIDEO_FLOW_CAMERA_CHOICES).get(camera, camera))
    if (motion or "").strip():
        parts.append(motion.strip())
    return " · ".join(parts)


def _video_flow_camera_line(camera: str, two_frames: bool = False) -> str:
    """t283: 默认（不运镜）写明镜头固定不动。选了具体运镜，就只写这一句英文，写清镜头从哪到哪。
    有尾帧时，运镜之后仍要平滑回到尾帧的看法。"""
    camera = normalize_video_camera(camera)
    lines = {
        "none": (
            "** Camera: locked and static (固定镜头). The camera stays completely still on the view of the first frame for the whole clip: "
            "no orbit, no rotation around the subject, no pan, no tilt, no zoom, no dolly, no drift and no change of angle. "
            "Only what is in the picture moves. "
            "If the first frame and the last frame show almost the same background, that background stays essentially still. "
            "If the two backgrounds differ, the background changes slowly and evenly from the first frame to the last frame. "
            "Do not cut to another shot, do not change to another angle, and do not add anything that is not already in these frames. "
            "The picture moves from the first frame toward the last frame. The camera itself does not move. "
            "（固定镜头：镜头不动。首帧和尾帧背景几乎一样，背景基本不动。背景不一样，就从首帧慢慢变到尾帧。不切镜头，不换角度，不加别的东西。）"
        ),
        "push_pull": (
            "** Camera move: dolly in, then dolly out. Start on the first frame's view, move the camera closer to a near shot, "
            "then pull back to the original framing by the last frame. One smooth move in, then one smooth move out."
        ),
        "push": (
            "** Camera move: dolly in (push in). Start on a wide shot, far from the subject, and move the camera closer, "
            "ending on a near shot. Far to near, one smooth move. Do not pull back."
        ),
        "pull": (
            "** Camera move: dolly out (pull back). Start on a near shot, close to the subject, and move the camera away, "
            "ending on a wide shot so more of the place comes into frame. Near to far, one smooth move. Do not push in."
        ),
        "track": (
            "** Camera move: tracking shot. The camera travels alongside the person or the action and stays with them. "
            "It does not stop and leave them behind, and it does not move in or out."
        ),
        "arc": (
            "** Camera move: the camera rotates slowly around the scene. Arc shot: the camera slowly circles "
            "partway around the subject, one smooth turn. "
            "The place stays recognizable. Not a shake, and not a move in or out."
        ),
    }
    line = lines.get(camera, "")
    if two_frames and line:
        line = line.rstrip() + " " + VIDEO_CAMERA_RETURN_LINE
    return line


VIDEO_TWO_FRAME_TRANSITION_LINE = (
    "Transition: none — but a first frame and a last frame are both given. "
    "If <Picture 1> and <Picture 2> show almost the same background, that background stays essentially still. "
    "If the two backgrounds differ, only the background and the place change gradually, slowly and evenly "
    "from <Picture 1> toward <Picture 2> across the whole clip, with no jump and no cut to another scene. "
    "Start on <Picture 1>. Leave <Picture 1> gradually and develop. "
    "In the last 1 second, come back gradually and exactly to <Picture 2>. "
    "Land on <Picture 2> as the clip ends. "
    "Do not hold a different opening background and jump in the last seconds. "
    "Do not cut to another shot, do not change to another angle, and do not add anything that is not already in these two stills. "
    "The people are not in slow motion. They act at normal speed or faster, about 1.5 times normal speed, "
    "with rich, clear actions that perform this scene. The gradual change is the background only."
)

VIDEO_KEEP_PERSON_FRAME_RULE = (
    "KEEP THE PERSON AND THE SHOT SIZE: the person in the first frame and the last frame stays the subject for the whole clip. "
    "The whole head stays inside the picture for every second: the top of the head, the helmet if there is one, "
    "the forehead, the eyes, the nose, the mouth and the chin. "
    "The face stays visible in every second. "
    "Do not crop the head. Do not cut the picture at the neck, the chin, or the chest. "
    "Keep the same shot size as the first frame and the last frame. "
    "If those two stills show the person at about the same size and in about the same place, "
    "the person stays that size and that place for the whole clip. "
    "If the first frame and the last frame show the same framing, that framing stays for every second. "
    "The middle does not become a closer shot. "
    "Do not push in. Do not zoom. Do not turn this into a close-up of the face, the chest, the vest, or a hand. "
    "The hands may move, but the framing does not follow a hand or a gesture, and the face stays in the frame. "
    "The person stays in the important place in the shot. "
    "（人一直是画面的主体。每一秒整颗头都留在画面里：头顶、头盔、额头、眼睛、鼻子、嘴和下巴都看得见。每一秒都要看见脸。"
    "不要裁掉头。不要切到脖子、下巴或胸口。镜头大小和首帧、尾帧一样。"
    "两张图里人差不多大、差不多在同一个位置，整段就保持这个大小和位置。"
    "两张图的取景一样，每一秒都保持这个取景。中间不要变成更近的镜头。"
    "不要推近，不要放大，不要变成脸、胸口、背心或手的特写。"
    "手可以动，但画面不要跟着一只手走，脸要留在画面里。人停在画面的重要位置。）"
)
VIDEO_LAST_FRAME_RETURN_RULE = (
    "RETURN TO THE LAST FRAME: the clip starts on the first frame and finishes matching the last frame. "
    "People and background both arrive there smoothly. "
    "The middle may develop, but it must not go so far that the ending has to jump. "
    "Whatever the middle changed — a person's place, pose, size or gesture, the background, the camera view, "
    "the light, or the time of day — comes back gradually and continuously in the last 1 second. "
    "Keep changing through most of the clip. Do not reach the last frame early and then hold still. "
    "Do not hold a different picture and then jump to the last frame in the last seconds. "
    "If the camera moved, it eases back to the last frame's view. "
    "If the camera is locked and static, it stays still, and the people and the background still arrive smoothly at the last frame. "
    "Start on the first frame. Leave the first frame gradually and develop. "
    "In the last 1 second, every frame moves closer to the last frame. "
    "The last 1 second is a gradual arrival, not a jump. "
    "In the last 1 second, the person and the background come back gradually and exactly to the last frame. "
    "Do not arrive at the last frame and then stay frozen until the clip ends. "
    "The last frame matches the last picture exactly. "
    "If time or light changed and the last frame shows a different time or light, "
    "change back gradually to the time and light of the last frame. "
    "If the last frame is daytime, the clip ends in daytime. If the last frame is night, the clip ends at night. "
    "（收回尾帧：开头是首帧，结尾必须对上尾帧。人物和背景都慢慢回到尾帧。"
    "中间可以发展，但不能走远到结尾只能跳回去。"
    "中间变过的人物位置、姿势、大小、动作、背景、镜头看法、光线和时间，都在收尾前 1 秒逐渐收回来。"
    "大部分时间继续变化。不要提前收到尾帧，然后一直停在那里。"
    "不要停在别的画面，最后几秒再跳到尾帧。"
    "镜头动过，就慢慢回到尾帧的看法。固定镜头时镜头不动，人物和背景仍慢慢落到尾帧。"
    "从首帧出发，逐渐离开首帧去发展。收尾前 1 秒，每一帧都更接近尾帧。"
    "这 1 秒是逐渐收回，不是一跳。不要收到尾帧之后再停住等到片子结束。"
    "收尾前 1 秒，人物和背景逐渐、准确地收回尾帧。最后一帧必须正好对上尾帧。"
    "时间或光线变了，而尾帧是另一种时间或光线，就逐渐变回尾帧的时间和光线。"
    "尾帧是白天，结尾就是白天；尾帧是晚上，结尾就是晚上。） "
    + VIDEO_KEEP_PERSON_FRAME_RULE
)
VIDEO_CAMERA_RETURN_LINE = (
    "A last frame is given. Whatever this camera does in the middle, the ending matches the last frame's view. "
    "If the camera moved, it eases back to that view. "
    "If the camera is locked and static, it stays still, and the people and the background still arrive smoothly at the last frame. "
    "In the last 1 second, the view comes back gradually and exactly to the last frame. "
    "Do not finish on a different framing and jump to the last frame."
)
VIDEO_NO_TRANSITION_PLACE_RULE = (
    "The dialog chose no transition. Stay in the place shown by the first frame and the last frame. "
    "Do not go to another room, another place, or another scene. "
    "No cut, no dissolve, no crossfade, no transition. "
    "（对话框选了不转场：整段停在首帧和尾帧的地方。不换房间，不换到别的地方或别的场。不切，不叠化，不转场。）"
)
VIDEO_TRANSITION_TOWARD_LAST_RULE = (
    "The dialog allows exactly one transition. "
    "That one transition goes to the scene and the situation that help the ending match the last frame. "
    "Do not transition to a place, a room, or a situation that leaves the last frame out of reach. "
    "After that transition, the picture is already closer to the last frame. "
    "In the last 1 second, the person and the background come back gradually and exactly to the last frame. "
    "（对话框允许一次转场：这一次转到有利于最后收到尾帧的场面和状况。不要转到尾帧收不回来的地方、房间或状况。"
    "转过去之后，画面已经更接近尾帧。收尾前 1 秒，人物和背景逐渐、准确地收回尾帧。）"
)
VIDEO_TRANSITION_RETURN_LINE = VIDEO_TRANSITION_TOWARD_LAST_RULE


def video_two_frame_transition_arrival(cut: str = "still") -> str:
    """首帧和尾帧都有时，转场那一句跟对话框的选择走。"""
    if normalize_video_transition(cut) in ("once", "once_time"):
        return VIDEO_TRANSITION_TOWARD_LAST_RULE
    return VIDEO_NO_TRANSITION_PLACE_RULE


def _video_transition_line(cut: str, two_frames: bool = False) -> str:
    """转场四档。不转场是默认。时间变 = 原来的延时，光线和时间快变，镜头不切。
    t283: 首帧 + 尾帧时，不转场改为「从首帧非常缓慢平滑地演变到尾帧」。"""
    if two_frames and normalize_video_transition(cut) in ("still", "time"):
        line = (VIDEO_TWO_FRAME_TRANSITION_LINE + " " + VIDEO_LAST_FRAME_RETURN_RULE
                + " " + video_two_frame_transition_arrival(cut))
        if normalize_video_transition(cut) == "time":
            line += " Time and light may also change gradually, then return to the time and light of the last frame."
        return line
    lines = {
        "still": (
            "** Transition: none. One continuous shot of this same picture. "
            "Do not cut, dissolve, wipe, flash, fade or jump, and do not change to another place or a close-up. "
            "Light and time of day stay the same from the first frame to the last."
        ),
        "time": (
            "** Transition: none. One continuous shot, no cut. Time and light change quickly through the clip "
            "(time-lapse): shadows and the light move, the place stays the same."
        ),
        "once": (
            "** Transition: exactly one, once in the clip (a cut or a short dissolve). Do not cut again. "
            "Light and time of day stay the same on both sides."
        ),
        "once_time": (
            "** Transition: exactly one, once in the clip (a cut or a short dissolve). Do not cut again. "
            "Time and light may also change across the clip."
        ),
    }
    line = lines.get(normalize_video_transition(cut), lines["still"])
    if two_frames:
        line = line.rstrip() + " " + VIDEO_LAST_FRAME_RETURN_RULE
        if normalize_video_transition(cut) in ("once", "once_time"):
            line = line.replace("Do not cut again. ", "")
            line += " " + VIDEO_TRANSITION_TOWARD_LAST_RULE
        else:
            line += " " + VIDEO_NO_TRANSITION_PLACE_RULE
        if normalize_video_transition(cut) in ("time", "once_time"):
            line += " Time and light may change in the middle, then return to the time and light of the last frame."
    return line


def _video_narrative_speech(
    narrative: str,
    *,
    use_visual: bool = True,
    use_speaking: bool = True,
    has_speaker: bool = True,
) -> str:
    """叙事风格决定这一段里谁说话。讲述类：has_speaker = actor 里有讲员（出镜），否则画外旁白。"""
    if narrative in TELLING_NARRATIVES:
        key = scene_content_key(narrative)
        if narrative == "narration":
            head = "** Narrative style is telling (讲述). The visuals carry the content with places, objects, symbols, and background text."
        else:
            head = ("** Narrative style is a presentation, a variant of telling. The diagram or the brief is the main thing, "
                    "not a story scene. People rarely appear; if they do, they only support silently.")
        if not has_speaker:
            who = (f"** The 讲员 narrates ``{key}`` as an off-screen voice-over. Do not show a narrator. "
                   "Nobody on screen speaks. No lip-sync.")
        else:
            who = (f"** The 讲员 listed in ``actor`` appears on camera and narrates ``{key}``. Lip-sync only for the 讲员. "
                   "Other people act silently; their mouths do not move.")
        return "\n".join([
            head,
            who,
            f"** ``{key}`` is narration, never a line for anyone in the picture.",
            "** ``visual`` is only a reference for the place, the angle, and the look.",
            "** One voice only: the 讲员. No music.",
        ])
    if not has_speaker:
        return """** Narrative style is story. The characters act and talk with each other inside the scene.
** ``speaking`` / ``voiceover`` are the Dialogue (讲话). No actor list was given: invent the characters from it.
** Pure character performance. No 讲员, no narrator, no voice-over.
** ``visual`` is only a reference for the place, the angle, and the look.
** Show the story through action and talk. One voice at a time. No music."""
    return """** Narrative style is story. The characters act and talk with each other inside the scene.
** Read ``actor`` from left to right. Skip anyone named 不出现. Each listed person uses their own character image: look, gender, age band, and ethnicity.
** ``speaking`` and ``voiceover`` are the Dialogue (讲话). Entry 1's text is ``speaking``. Entry 2's text, if any, is ``voiceover``.
** A 人物 speaks that entry's line inside the story. That mouth moves only for that line. The others listen or react.
** If ``actor`` includes a 讲员: the story people lead and talk; the 讲员 is supporting, stands apart, and may appear at the start to introduce or at the end to sum up, bridge, or ask a question. Never taking over.
** If ``actor`` has no 讲员: pure character performance, no narrator.
** ``visual`` is only a reference for the place, the angle, and the look. The story does not depend on it.
** When the story needs a person who is not yet in the frame, that person may enter.
** One voice at a time. No music."""



def _video_narrative_block(
    narrative: str,
    *,
    use_visual: bool = True,
    use_speaking: bool = True,
    has_speaker: bool = True,
) -> str:
    """和幻灯、图片同一套叙事风格。场景 JSON 的字段名在这里对上 Shown / Said / Actors。"""
    if narrative not in SLIDE_FLOW_NARRATIVE_NOTES:
        narrative = "story"
    if narrative == "story":
        rules = _slide_flow_story_rules(use_visual, use_speaking, has_speaker)
    elif narrative == "narration":
        rules = _slide_flow_narration_rules(use_visual, use_speaking, has_speaker)
    else:
        rules = _slide_flow_report_rules(use_visual, use_speaking, has_speaker)
    if narrative in TELLING_NARRATIVES:
        field_map = (
            f"In Story_Scene_Content, ``visual`` is Shown, ``{scene_content_key(narrative)}`` is "
            f"{scene_content_label(narrative)} (the 讲员's narration), and ``actor``, when present, is Actors."
        )
    else:
        field_map = (
            "In Story_Scene_Content, ``visual`` is Shown, ``speaking`` and ``voiceover`` together are the Dialogue (讲话), "
            "and ``actor`` is Actors."
        )
    return "\n\n".join([
        "This is one moving clip of the current scene. The narrative style decides how it develops.",
        field_map,
        SLIDE_FLOW_NARRATIVE_NOTES[narrative],
        _slide_flow_inputs_note(use_visual, use_speaking, has_speaker, False, narrative),
        rules,
    ])



def _video_flow_instruction(
    frames: str,
    background: str,
    evolve: str,
    visual_style: str,
    camera: str = "none",
    motion: str = "",
    narrative: str = "story",
    text: str = "erase",
    *,
    use_visual: bool = True,
    use_speaking: bool = True,
    has_speaker: bool = True,
) -> str:
    """按这一次的画面、背景、演进、叙事风格和说明文字，只写用得上的那几段。"""
    evolve = normalize_video_evolve(evolve)
    style = (visual_style or "").strip() or "realistic"
    chunks: list[str] = []
    if frames == "two":
        two_core = """** Picture 1 is the opening frame. Picture 2 is the ending frame.
** Move from picture 1 to picture 2. The audience sees the start, the change, and the end.
** If picture 1 and picture 2 show almost the same background, that background stays essentially still.
** If the two backgrounds differ, the background changes slowly and evenly from picture 1 to picture 2.
** Do not cut to another shot, do not change to another angle, and do not add anything that is not already in these two stills.
** Carry that change with action, facial expression, and the place itself.
** Picture 1's look is the start. Picture 2's look is the end. Do not invent another visual style between them."""
        if has_speaker:
            two_core += """
** Pictures after picture 2, if any are pasted, are actor references in ``actor`` order, skipping 不出现.
** A 人物 reference only shows who that person is."""
        else:
            two_core += (
                "\n** The 讲员 is heard only as an off-screen voice-over. Do not show a narrator or host on screen."
                if narrative in TELLING_NARRATIVES
                else "\n** Do not add a narrator, host, or off-screen speaker."
            )
        chunks.append(two_core)
    else:
        one_core = """** One scene picture is attached. Picture 1 is the only scene. Keep the same place."""
        if has_speaker:
            one_core += """
** Pictures after picture 1, if any are pasted, are actor references in ``actor`` order, skipping 不出现.
** A 人物 reference only shows who that person is."""
        else:
            one_core += (
                "\n** The 讲员 is heard only as an off-screen voice-over. Do not show a narrator or host on screen."
                if narrative in TELLING_NARRATIVES
                else "\n** Do not add a narrator, host, or off-screen speaker."
            )
        chunks.append(one_core)
        if evolve == "to_style":
            chunks.append(
                f"""** {video_style_evolution_rule(style)}
** If a 讲员 is in ``actor``, their commentary may play while the style is still changing. If there is no 讲员, keep the clip silent of speech."""
            )
        elif evolve == "to_style_return":
            chunks.append("** " + video_style_roundtrip_rule(style, camera))
        else:
            chunks.append(
                f"""** Keep the visual style of picture 1 for the whole clip. Do not restyle it.
** The target style of this project is {style}. Do not move the picture toward that style.
** Still show action, facial expression, and the scene change in ``visual``, inside the original style.
** The change stays gentle. The audience remains in the same picture."""
            )
    if narrative not in SLIDE_FLOW_NARRATIVE_NOTES:
        narrative = "story"
    if text not in {k for k, _ in FLOW_CAPTION_CHOICES}:
        text = "erase"
    chunks.append(
        _video_narrative_speech(
            narrative,
            use_visual=use_visual,
            use_speaking=use_speaking,
            has_speaker=has_speaker,
        )
    )
    chunks.append(
        _video_narrative_block(
            narrative,
            use_visual=use_visual,
            use_speaking=use_speaking,
            has_speaker=has_speaker,
        )
    )
    if text == "keep":
        content_fields = (
            f"``{scene_content_key(narrative)}``"
            if narrative in TELLING_NARRATIVES
            else "``speaking`` and ``voiceover``"
        )
        if background == "art_text":
            chunks.append(
                f"""** In the deep background, behind the people, place ONE short artistic keyword, blended into the place. It belongs to the picture, not to a subtitle bar.
** Take it from {content_fields}: Chinese at most 8 characters, English at most 3 words. Never a sentence, never a second line. 
** {KEYWORD_PLACE_SHORT_EN}
** Draw the letters in a hand that fits the picture. Do not cover faces.
** Do not turn the content into captions or spoken lines."""
            )
        elif background == "bubble":
            if narrative in TELLING_NARRATIVES:
                chunks.append(
                    """** Do not use a thought bubble. Nobody in the picture speaks. Keywords, if any, stay as background lettering only."""
                )
            else:
                chunks.append(
                    """** A small thought bubble may appear, as if a person is thinking. One bubble at a time.
** The bubble holds a keyword or a very short phrase from ``speaking`` or ``voiceover``. It sits near that person and does not cover the face.
** It is not a subtitle bar and not a paragraph. If there is no short phrase to think, show no bubble."""
                )
        else:
            chunks.append(
                f"""** Do not put words on the picture. No background writing, no thought bubble, no subtitle, no title card.
** {content_fields} are not text to draw."""
            )
    else:
        chunks.append(video_caption_rule(text))
    if evolve != "to_style_return":  # 来回演进的运镜已经写在风格那一句里
        chunks.append(_video_flow_camera_line(camera, two_frames=(frames == "two")))
    motion_line = _video_flow_motion_line(motion)
    if motion_line:
        chunks.append(motion_line)
    chunks.append(NOTEBOOKLM_VIDEO_NO_MUSIC.strip())
    return "\n".join(chunk.strip() for chunk in chunks if chunk and chunk.strip())


def build_video_fyi_only_prompt(
    *,
    frames: str,
    evolve: str,
    visual_style: str,
    camera: str = "none",
    cut: str = "still",
    text: str = "erase",
    duration: str = "",
    fyi: str = "",
) -> str:
    """生场视频「只按注意 / FYI」：场景描述、讲话、人物都没勾，只有 FYI。同图片提示「仅修改」。

    FYI 是这段视频的主要动作说明（人做什么、发生什么）。让给出的起始图（多画面时到终止图）动起来，
    保留画面里的场景、人物和画风；不加人；不写叙事风格的讲话规则，默认没有旁白和对白（除非 FYI 另说）。
    运镜、长度、画风（风格演进）、说明文字照常；背景条件（地域 / 时代）由外层接在后面。
    """
    request = (fyi or "").strip()
    if frames not in {k for k, _ in VIDEO_FLOW_FRAME_CHOICES}:
        frames = "one"
    evolve = "keep" if frames == "two" else normalize_video_evolve(evolve)
    cut = normalize_video_transition(cut, camera)
    camera = normalize_video_camera(camera)
    if text not in {k for k, _ in FLOW_CAPTION_CHOICES}:
        text = "erase"
    style = (visual_style or "").strip() or "realistic"
    lines = ["Main action (most important):", request or "(no action given: keep a gentle, natural motion)", ""]
    if frames == "two":
        lines += [
            "Picture 1 is the opening frame. Picture 2 is the ending frame.",
            "Animate from picture 1 to picture 2, carrying out the main action on the way.",
        ]
    else:
        lines += [
            "One picture is attached. Picture 1 is the first frame of the clip.",
            "Animate picture 1, carrying out the main action.",
        ]
    lines += [
        "Keep the place, the people, their faces and clothes, and the objects of the picture. "
        "Only what the main action asks for moves; the objects stay as they are.",  # t388u
        "Do not remove anyone unless the main action says so.",
    ]
    lines.append(video_faithful_rule("picture 1"))  # t422u: 只让图本身忠实地动起来
    lines.append(video_no_new_people_rule("picture 1"))  # t422u: 不加人
    lines.append(video_nothing_new_rule("picture 1"))
    lines.append(video_same_faces_rule("picture 1"))
    lines.append(video_one_shot_rule("picture 1", speaking=False, cut=cut, hold_camera=False))  # 不转场：镜头可以在这一张图里转，不换场景
    lines.append(video_props_lock_rule("picture 1"))  # t388u
    if evolve == "keep":
        lines.append(f"Keep the visual style of picture 1 for the whole clip. Do not restyle it toward {style}.")
        lines.append(video_art_style_lock_rule(style, pic="picture 1"))  # t369u
    elif evolve == "to_style":
        lines.append(video_style_evolution_rule(style))
    else:
        lines.append(video_style_roundtrip_rule(style, camera, float("".join(ch for ch in (duration or "") if ch.isdigit() or ch == ".") or 0)))
    lines.append(video_caption_rule(text))
    secs = "".join(ch for ch in (duration or "") if ch.isdigit())
    if secs:
        lines.append(f"Clip length: about {secs} seconds. Pace the main action to fill the clip; do not rush it or freeze at the end.")
    if evolve != "to_style_return":
        cam = _video_flow_camera_line(camera, two_frames=(frames == "two"))
        if cam:
            lines.append(cam.lstrip("* ").strip())
    lines.append(_video_transition_line(cut, two_frames=(frames == "two")).lstrip("* ").strip())
    lines.append(
        "Sound: no narration, no voice-over, and no dialogue, unless the main action asks for speech. "
        "Natural ambient sound only."
    )
    lines.append(NOTEBOOKLM_VIDEO_NO_MUSIC.strip().lstrip("* ").strip())
    frame_label = dict(VIDEO_FLOW_FRAME_CHOICES).get(frames, frames)
    parts = ["只按注意 / FYI", frame_label, dict(FLOW_CAPTION_CHOICES).get(text, text)]
    if frames != "two":
        parts.append(dict(VIDEO_FLOW_EVOLVE_CHOICES).get(evolve, evolve))
    if camera != "none":
        parts.append(dict(VIDEO_FLOW_CAMERA_CHOICES).get(camera, camera))
    if secs:
        parts.append(f"{secs}s")
    # t244/t246: 全局禁字幕行必须是物理第一行
    result = (
        f"Visual_Style:\n{style}\n\n"
        f"Video_choices:\n{' · '.join(parts)}\n\n"
        "Instruction_for_video_generation:\n" + "\n".join(lines)
    )
    return ensure_video_no_subtitle_first_line(result, cut=cut, evolve=evolve, two_frames=(frames == "two"))  # t458u


# 性别 / 年龄段 / 民族 → 商业声音名。同一档有多个时，按书写顺序往下用。
ACTOR_VOICE_NAMES = {
    ("man", "youth", "chinese"): ("Leo",),
    ("man", "mature", "chinese"): ("Sal", "Atlas"),
    ("man", "senior", "chinese"): ("Zagan", "Rex"),
    ("woman", "youth", "chinese"): ("Carina",),
    ("woman", "mature", "chinese"): ("Celeste",),
    ("woman", "senior", "chinese"): ("Ara",),
    ("man", "youth", "english"): ("Helix", "Eve", "Lux", "Lumen"),
    ("man", "mature", "english"): ("Castor", "Cosmo", "Kepler", "Sirius"),
    ("man", "senior", "english"): ("Hellios", "Perseus"),
    ("woman", "youth", "english"): ("Iris",),
    ("woman", "mature", "english"): ("Ursa",),
    ("woman", "senior", "english"): ("Luna",),
}

_VOICE_AGE_BAND = {
    "kids": "youth",
    "teenager": "youth",
    "youth": "youth",
    "mature": "mature",
    "senior": "senior",
}


def actor_voice_storage_key(body: str, role: str) -> str:
    """项目里记下的键。讲员单独记，有名字的人物用完整写法。"""
    import project_manager

    raw, _motion = project_manager.split_actor_motion(body or "")
    canon = project_manager._person_body(raw) or (raw or "").strip()
    if not canon:
        return ""
    if role == "host":
        bits = [part for part in canon.split("/") if part]
        look = "/".join(bits[:3]) if len(bits) >= 3 else canon
        return "narrator:" + look
    return canon


def voice_choices_for_actor(body: str) -> tuple:
    """这一档性别、年龄段、民族可以选的商业声音。"""
    import project_manager

    raw, _motion = project_manager.split_actor_motion(body or "")
    canon = project_manager._person_body(raw) or (raw or "").strip()
    bits = [part.strip() for part in canon.split("/") if part.strip()]
    gender = bits[0].lower() if bits else ""
    gender = {"girl": "woman", "boy": "man", "female": "woman", "male": "man"}.get(gender, gender)
    age = project_manager._ACTOR_AGE.get(bits[1].lower(), bits[1].lower()) if len(bits) >= 2 else ""
    age = _VOICE_AGE_BAND.get(age, "") or "mature"
    race = bits[2].lower() if len(bits) >= 3 else ""
    # 默认表：没写民族 → chinese；其他民族 → english 那一档
    race = race if race in ("chinese", "english") else ("english" if race else "chinese")
    return ACTOR_VOICE_NAMES.get((gender, age, race), ())


def _saved_actor_voice(body: str, role: str) -> str:
    """t489u: 项目里给这个人定过的声音（在这一档里才算）；没定过返回 ""。"""
    import project_manager

    options = voice_choices_for_actor(body)
    pc = project_manager.PROJECT_CONFIG if isinstance(project_manager.PROJECT_CONFIG, dict) else {}
    table = pc.get("actor_voices") if isinstance(pc, dict) else {}
    if not isinstance(table, dict):
        table = {}
    saved = str(table.get(actor_voice_storage_key(body, role)) or "").strip()
    return saved if saved in options else ""


def chosen_actor_voice(body: str, role: str) -> str:
    """用户在预览里选定的声音。还没选过时用这一档的第一个。"""
    options = voice_choices_for_actor(body)
    if not options:
        return ""
    return _saved_actor_voice(body, role) or options[0]


# t489u: 生成副本对调过说话人时，记下这些人在原 actor 里的顺序（scene_voice_map 按它分声音，跟对调无关）
_CAST_ORDER: dict = {}
_VOICE_WARNED: set = set()


def _row_voice_key(row: dict) -> str:
    import project_manager

    body, _m = project_manager.split_actor_motion((row or {}).get("body") or "")
    return actor_voice_storage_key(body, (row or {}).get("role") or "person") or body


def remember_cast_order(rows) -> None:
    keys = [_row_voice_key(r) for r in rows or [] if isinstance(r, dict)]
    if len(keys) > 1:
        _CAST_ORDER[frozenset(keys)] = keys


def scene_voice_map(rows) -> dict:
    """t489u: {第 N 个人: 声音}。同一场里两个不同的人不用同一个声音：以前同一档（例如两个中年中国男人）
    都没单独定声音时都拿到这一档的第一个（Sal），MiniMax 用同一个声音念两人的台词，听起来像一个人连着说。
    项目里定过的声音优先；其余按原 actor 顺序（对调前）依次拿这一档还没被用掉的声音；这一档用完了才重复。"""
    import project_manager

    rows = [r for r in rows or [] if isinstance(r, dict)]
    info = []
    for i, row in enumerate(rows, 1):
        body, _m = project_manager.split_actor_motion(row.get("body") or "")
        role = row.get("role") or "person"
        opts = tuple(voice_choices_for_actor(body))
        info.append((i, body, role, opts, _row_voice_key(row), _saved_actor_voice(body, role) if opts else ""))
    order_keys = _CAST_ORDER.get(frozenset(x[4] for x in info)) or [x[4] for x in info]
    rank = {k: j for j, k in enumerate(order_keys)}
    out, taken = {}, set()
    for i, body, role, opts, key, saved in sorted(info, key=lambda x: (0 if x[5] else 1, rank.get(x[4], 99), x[0])):
        if not opts:
            out[i] = ""
            continue
        pick = saved if saved and saved not in taken else next((v for v in opts if v not in taken), saved or opts[0])
        default = saved or opts[0]
        if pick != default:
            name = _speaker_identity(rows[i - 1])[0]
            warn = (key, pick)
            if warn not in _VOICE_WARNED:
                _VOICE_WARNED.add(warn)
                print(f"⚠️ {name} 的声音 {default} 这一场已经给了别人，这次用 {pick}（可以在人物里给他单独定一个声音）")
        out[i] = pick
        taken.add(pick)
    return out


# t490u: MiniMax H3 不认 Sal / Atlas 这些声音名（那是 Grok 的商业声音名），只按文字描述配音。
# 同一场两个人的声音描述一样（都是 a mature male voice）时，MiniMax 容易用一个声音把两人的台词连着念。
# 所以同一场里声音描述撞了的人，再写一段各不相同的音色。
VOICE_TIMBRE = {
    "Sal": "deep, low and steady", "Atlas": "brighter, higher and quicker",
    "Zagan": "low, husky and slow", "Rex": "rough, firm and loud",
    "Leo": "clear, light and lively", "Carina": "bright, soft and light",
    "Celeste": "warm, calm and smooth", "Ara": "soft, slow and slightly hoarse",
    "Helix": "clear and quick", "Eve": "light and soft", "Lux": "bright and energetic", "Lumen": "calm and gentle",
    "Castor": "deep and resonant", "Cosmo": "warm and casual", "Kepler": "measured and precise",
    "Sirius": "bright and confident", "Hellios": "deep and gravelly", "Perseus": "steady and warm",
    "Iris": "bright and clear", "Ursa": "warm and low", "Luna": "soft and slow",
}


def voice_timbre(voice: str) -> str:
    return VOICE_TIMBRE.get(str(voice or "").strip(), "")


def scene_voice_timbres(rows, voices: dict | None = None) -> dict:
    """t490u: {第 N 个人: 音色}，只给这一场里声音描述（性别 + 年龄段）和别人一样的人；不撞的不写（提示词不变）。"""
    rows = [r for r in rows or [] if isinstance(r, dict)]
    voices = scene_voice_map(rows) if voices is None else voices
    tones = {k: (_speaker_identity(r)[2].split(",")[0].strip()) for k, r in enumerate(rows, 1)}
    out = {}
    for k, tone in tones.items():
        if tone and any(j != k and t == tone for j, t in tones.items()):
            tim = voice_timbre(voices.get(k, ""))
            if tim:
                out[k] = tim
    return out


def speaking_voice_lines(scenes: list) -> str:
    """按 actor 位置标出商业声音名。第 1 个说 speaking，第 2 个说 voiceover。"""
    import project_manager

    scenes = [item for item in (scenes or []) if isinstance(item, dict)]
    if any(_SPEAKER_MARK.search(str(sc.get("speak_action") or "")) for sc in scenes):
        # t111u: speaking 里有 <N>:第 N 个人说 <N> 后面的话(不是「第 1 个说 speaking」)
        tagged = _speaker_voice_line(scenes)
        if tagged:
            return ("** Use the voice written here for each speaker. Do not substitute another voice.\n** "
                    + tagged.replace("\n  ", "\n** "))

    def voice_for(body: str, role: str) -> str:
        return chosen_actor_voice(body, role)

    lines = [
        "** Use the voice name written here for that line. Do not substitute another voice.",
        "** Position 1 in actor says speaking. Position 2, when present, says voiceover.",
    ]
    noted = False
    many = len(scenes) > 1
    for index, scene in enumerate(scenes, start=1):
        actor_text = project_manager.actor_text_for_generation(scene.get("actor") or "")
        active = project_manager.active_actor_entries(actor_text)
        prefix = f"Scene {index}, " if many else ""
        pairs = (
            (0, "speaking", scene.get("speak_action") or ""),
            (1, "voiceover", scene.get("voiceover") or ""),
        )
        for slot, field, text in pairs:
            if slot >= len(active) or not str(text).strip():
                continue
            row = active[slot]
            body, _motion = project_manager.split_actor_motion(row.get("body") or "")
            voice = voice_for(body, row.get("role") or "person")
            if not voice:
                continue
            from utility import actor_format as _actor_format  # t281: 新写法称呼 + 位置

            who = _actor_format.ref_who({"role": row.get("role"), "name": body}, pos=slot + 1)
            lines.append(f"** {prefix}{field}: {who}. Voice: {voice}.")
            noted = True
    if not noted:
        return ""
    return "\n".join(lines)



def _video_prompt_scene_payload(
    scenes: list,
    *,
    variant: str,
    narrator: str,
    use_visual: bool,
    use_speaking: bool,
    has_speaker: bool,
    narrative: str,
) -> list[dict]:
    """生场视频提示用的场景 JSON：只留勾选的字段；叙事且无讲员时把讲话改名为内容。"""
    raw = scene_payload_for_notebooklm_export(
        scenes, "video", variant, narrator=narrator, use_visual=use_visual
    )
    out: list[dict] = []
    for sc in raw:
        if not isinstance(sc, dict):
            continue
        slim: dict = {}
        if use_visual and sc.get("visual"):
            slim["visual"] = sc["visual"]
        if has_speaker and sc.get("actor"):
            slim["actor"] = sc["actor"]
        speaking = (sc.get("speak_action") or "").strip() if use_speaking else ""
        if use_speaking and speaking:
            if narrative in TELLING_NARRATIVES:
                combined = speaking.strip()
                combined = re.sub(r"<\s*\d+(?:\.\d+)?\s*>", " ", combined)
                combined = re.sub(r"[ \t]{2,}", " ", combined).strip()
                if combined:
                    slim[scene_content_key(narrative)] = combined
            else:
                if speaking:
                    slim["speak_action"] = speaking
        out.append(slim)
    return out


# 叙事方式（预览窗口「场景生成」和魔法工作流「生场视频」共用）：决定视频里谁说话、讲员出不出镜、人物怎么演。
# t258: 名字、存值、旧存值怎么认、说话 / 表演规则全部来自 utility/narration_modes.py 这一张表；两个窗口不再各写各的。
from utility import narration_modes as _narration_modes  # noqa: E402

STORY_STYLE_CHOICES = tuple(_narration_modes.MODES)  # 播客 / 故事对话 / 故事表演（预览下拉的顺序；t262: 主持人节目已并入故事表演；t266: 短故事已并入故事对话）
# 叙事方式是唯一的权威：生场视频的「叙事风格」也用这一套。每个叙事方式对应提示词里的叙事形式（narrative）。
STORY_STYLE_NARRATIVE = dict(_narration_modes.NARRATIVE)
# 旧的生场视频「叙事风格」存值 → 叙事方式（迁移用）
NARRATIVE_TO_STORY_STYLE = dict(_narration_modes.LEGACY_NARRATIVE_TO_MODE)
STORY_STYLE_LABELS = tuple(label for _k, label in STORY_STYLE_CHOICES)
# 项目、窗口都没有记下任何叙事方式时的后备（和以前一致）。
DEFAULT_STORY_STYLE = _narration_modes.DEFAULT_MODE


def normalize_story_style(value) -> str:
    """存值 / 标签（中文名；旧写法 "Series . Podcast"、旧的 Story Only / Step Story）→ podcast /
    story_speak / story_act；认不出返回空。

    t262: 主持人节目 / Counselor 和旧的 tech / exec（技术方案汇报 / 高管简报）都 → story_act（故事表演）。
    t266: 短故事 / Step Story / story_mini / step_story（旧存值）→ story_speak（短故事已并入故事对话）。"""
    return _narration_modes.normalize(value)


def story_style_narrative(value) -> str:
    """故事风格 → 提示词用的叙事方式（narration / story / tech / exec）。"""
    return STORY_STYLE_NARRATIVE.get(normalize_story_style(value) or DEFAULT_STORY_STYLE, "narration")


def story_style_mode_text(value, actor_checked: bool) -> str:
    """生场视频窗口里「叙事风格」下面的蓝字说明。"""
    key = normalize_story_style(value) or DEFAULT_STORY_STYLE
    label = _narration_modes.LABEL_OF[key]
    if key == "story":
        host = ("有讲员时，讲员只是客串：开场、过渡或收尾；人物自己说话、做动作。"
                if actor_checked else "没有讲员时，只有人物说话和做动作。")
        return (label + "：visual 只是场地、光线、镜头。"
                "speak_action 里没括号的是这个人说的话，括号里是这个人的动作或表情，不念出来。"
                "<N> 对 actor 里的第 N 个人。actor 括号只写衣服、头发这些认人的特征，用来在画面里找这个人对口型。"
                + host)
    return (label + "：讲员和嘉宾讨论这个故事，不扮演故事里的人。"
            "visual 是他们谈的场地或演播室。speak_action 没括号是说话，括号只是点头这类反应。"
            "actor 括号是认人的特征。")


def story_style_label(value) -> str:
    key = normalize_story_style(value) or DEFAULT_STORY_STYLE
    return dict(STORY_STYLE_CHOICES)[key]


def scene_story_style(scene) -> str:
    """A scene override takes precedence over the inherited project mode."""
    override = normalize_story_style(scene.get("story_style")) if isinstance(scene, dict) else ""
    return override or project_story_style()


def project_story_style() -> str:
    """项目里存的故事风格；没存过就看生成场景时用的 STORY 提示（scene_prompt_label）；都没有用 Podcast。"""
    try:
        import project_manager

        pc = project_manager.PROJECT_CONFIG or {}
    except Exception:  # noqa: BLE001
        pc = {}
    if not isinstance(pc, dict):
        pc = {}
    pp = pc.get("project_profile") if isinstance(pc.get("project_profile"), dict) else {}
    for raw in (pc.get("story_style"), pc.get("scene_prompt_label"), pp.get("scene_prompt_label")):
        key = normalize_story_style(raw)
        if key:
            return key
    # 迁移：旧的生场视频「叙事风格」（video_prompt.narrative），项目里还没有 story_style 时用它
    vp = pc.get("video_prompt") if isinstance(pc.get("video_prompt"), dict) else {}
    old = NARRATIVE_TO_STORY_STYLE.get(str(vp.get("narrative") or ""))
    if old:
        return old
    try:
        import project_manager

        last = normalize_story_style(getattr(project_manager, "LAST_STORY_STYLE", ""))
        if last:
            return last  # 项目里没存过：用上次选的
    except Exception:  # noqa: BLE001
        pass
    return DEFAULT_STORY_STYLE


from utility.speaking_marks import (  # noqa: E402
    PAUSE_MARK_RE as _PAUSE_MARK,
    SCENE_MONOLOGUE_RULE,
    SPEAKER_ID_RE as _SPEAKER_MARK,
    parse_speaking_turns,
    scene_speaking_source,
    scenes_speaking_is_single_inner_monologue,
    speaking_has_interactive_dialogue,
    speaking_has_monologue,
    speaking_is_all_inner_monologue,
    speaking_is_single_inner_monologue,
    strip_monologue_tag,
    strip_speaker_marks,
)

# <N> and <Ns> are the same person N; s is a speech mode, never an extra character.
SPEAKER_MARK_IDENTITY_RULE = (
    "Speaker marks: <N> and <Ns> refer to the IDENTICAL actor N "
    "in the actor list (any multi-digit N: <1>=<1s>, <2>=<2s>, <3>=<3s>, <12>=<12s>); "
    "the lowercase letter s is a speech mode (self-talk / inner thought), not a new character, extra person, "
    "reference image, seat, costume, or voice; same identity, look, clothes, reference picture, and voice as <N>."
)

H3_MONOLOGUE_NO_LIPSYNC_RULE = (
    "Self-talk: any line marked <Ns> is that same actor N delivering "
    "the exact supplied speaking text with the mouth closed (off-mouth delivery, no lip sync); "
    "it is NOT interactive dialogue and NOT narration of the picture, actions, or setting; "
    "only the other dialogue lines are interactive; "
    "<Ns> is the same person as <N>, never a different narrator or a different gender."
)

SINGLE_INNER_MONOLOGUE_RULE = (
    "Entire-scene self-talk: this scene has exactly one speaking turn and that turn is marked <Ns>; "
    "the same actor N delivers the exact supplied speaking line in their own voice as off-mouth delivery "
    "(lips closed, no lip sync), audible not mute; this is NOT narration of actions or setting, not an intro/outro, "
    "and not another narrator."
)

AUDIBLE_FROM_SPEAKING_RULE = (
    "Audible voices: only speaking marks (<N> / <Ns>) create a voice; "
    "the number of people in actor or on camera is not the number of audible speakers; "
    "anyone listed in actor who has no speaking turn in this scene stays visible and may act or interact silently, "
    "but produces no voice — they never say, repeat, echo, translate, or hum any line."
)

SINGLE_INNER_ONE_VOICE_RULE = (
    "Single audible voice: this scene has exactly one speaking turn marked <Ns>, so exactly one audible voice — "
    "that same actor N delivering the exact line once in their own voice as off-mouth delivery (mouth closed); "
    "no other cast member speaks first, afterwards, or instead, and the line is never performed twice."
)

SPEAK_LINE_ONCE_RULE = (
    "Speak once: each speaking line is heard exactly once from its labeled actor in that actor's own voice; "
    "the same words written again in a dialogue tag or in the spoken transcript are that same single line, not another take; "
    "do not give the line to anyone else and do not play it a second time."
)

H3_ALTERNATING_SPEAKERS_CLAUSE = (
    "One person speaks at a time while the other listens and reacts with natural expressions and small gestures."
)

H3_SINGLE_INNER_SILENT_CAST_CLAUSE = (
    "Other visible people stay in the picture and may act or interact silently with closed lips; "
    "they never speak, repeat, or echo the line. Exactly one audible voice delivers the line once."
)

SPOKEN_SOURCE_RULE = (
    "Spoken words: only this scene's speaking transcript is spoken, verbatim, once each, by the labeled actor "
    "in that actor's own voice (gender and age from actor metadata when present; do not infer a name or gender "
    "from the number alone); visual, scene title, actor list, reference notes, FYI and direction text are silent "
    "picture instructions and must never be read, summarized, translated, or turned into narration; "
    "neighbor scenes are independent and contribute no speech here."
)

SPOKEN_TRANSCRIPT_BEGIN = "BEGIN_SPOKEN_TRANSCRIPT"
SPOKEN_TRANSCRIPT_END = "END_SPOKEN_TRANSCRIPT"

SILENT_VISUAL_PREFIX = "Silent picture direction (never speak this text): "
# t321u: 讲话内容只是声音（音轨），标清楚；不再在这里提字幕（禁字幕只在第一行说一次）
SPOKEN_AUDIO_ONLY_LABEL = (
    "Audio only: the speaking lines below are the voice track, heard in the sound. "
    "The picture shows the people and the place; the letters of these lines are never drawn in the frame."
)
# t336u: 讲话内容 = speaking 原文，一字不多一字不少；不重复、不添加（MiniMax 会重说一句 / 中间加话）
SPOKEN_EXACT_TEXT_RULE = (
    "Exact speech: the voice says exactly the speaking text below, word for word and in order, "
    "not one word more or less; each sentence is spoken once and never repeated, nothing is added before, "
    "between or after the lines, and nobody speaks after the last line."
)


def format_spoken_transcript_block(scenes) -> str:
    """Authoritative spoken lines for this prompt only (never visual / caption / FYI)."""
    rows_out = [SPOKEN_TRANSCRIPT_BEGIN, SPOKEN_AUDIO_ONLY_LABEL, SPOKEN_EXACT_TEXT_RULE, SPOKEN_SOURCE_RULE,
                SPEAK_LINE_ONCE_RULE]
    any_line = False
    for sc in scenes or []:
        if not isinstance(sc, dict):
            continue
        speaking = str(sc.get("speak_action") or "").strip()
        script = dialogue_script(sc) if speaking else []
        if not speaking:
            rows_out.append(
                "This scene has no speaking; speak nothing. Do not narrate visual, scene title, actor, FYI, or story_content."
            )
            continue
        any_line = True
        rows_out.extend(script)
    rows_out[5:5] = speak_beat_rule_lines(scenes)  # t452u: 一段一拍、不合并；每拍大约几秒
    if not any_line and len(rows_out) == 5:
        rows_out.append(
            "This scene has no speaking; speak nothing. Do not narrate visual, scene title, actor, FYI, or story_content."
        )
    rows_out.append(SPOKEN_TRANSCRIPT_END)
    return "\n".join(rows_out)


def _spoken_transcript_span(text: str):
    raw = text or ""
    i = raw.find(SPOKEN_TRANSCRIPT_BEGIN)
    if i < 0:
        return None
    j = raw.find(SPOKEN_TRANSCRIPT_END, i)
    if j < 0:
        return None
    return i, j + len(SPOKEN_TRANSCRIPT_END)


def restore_spoken_transcript(original: str, polished: str) -> str:
    """Post-polish reconstruction of the exact speaking transcript; no extra LLM call."""
    src = _spoken_transcript_span(original or "")
    if not src:
        return polished or ""
    block = (original or "")[src[0]:src[1]]
    out = polished or ""
    dst = _spoken_transcript_span(out)
    if dst:
        return out[:dst[0]] + block + out[dst[1]:]
    return out.rstrip() + "\n\n" + block


def ensure_spoken_transcript_block(prompt: str, scenes) -> str:
    block = format_spoken_transcript_block(scenes)
    text = prompt or ""
    if SPOKEN_TRANSCRIPT_BEGIN in text:
        return restore_spoken_transcript(block, text)
    return text.rstrip() + "\n\n" + block


def strip_spoken_transcript_block(prompt: str) -> str:
    """t336u: 去掉 BEGIN_SPOKEN_TRANSCRIPT … END_SPOKEN_TRANSCRIPT（H3 里台词已经在 <d> 里，再写一遍会被说两遍）。"""
    text = prompt or ""
    while True:
        span = _spoken_transcript_span(text)
        if not span:
            break
        text = text[:span[0]].rstrip() + ("\n\n" + text[span[1]:].lstrip() if text[span[1]:].strip() else "")
    return re.sub(r"\n{3,}", "\n\n", text).rstrip() + ("\n" if (prompt or "").endswith("\n") else "")


def _h3_dialogue_start(text: str) -> int:
    """H3 第一句带 <d> 的台词句子开头（同 prompt_polish._dialogue_span）；没有 <d> 就 -1。"""
    first = (text or "").find("<d>")
    if first < 0:
        return -1
    head = text[:first]
    start = 0
    for m in re.finditer(r"[.!?。！？](?=\s)|\[Shot \d+\]", head):
        start = m.end()
    while start < first and head[start:start + 1].isspace():
        start += 1
    return start


def strip_exact_speech_rule(prompt: str, *, with_label: bool = False) -> str:
    text = prompt or ""
    for piece in ((SPOKEN_AUDIO_ONLY_LABEL, SPOKEN_EXACT_TEXT_RULE) if with_label else (SPOKEN_EXACT_TEXT_RULE,)):
        text = text.replace(" " + piece, "").replace(piece + "\n", "").replace(piece, "")
    return text


# t336u: H3 没有转写块：「Audio only」+「Exact speech」两句放在第一句台词前，各一次
H3_SPOKEN_LEAD = SPOKEN_AUDIO_ONLY_LABEL + " " + SPOKEN_EXACT_TEXT_RULE


def ensure_h3_exact_speech_rule(prompt: str) -> str:
    """t336u: H3（台词在 <d> 里）：「Audio only:」「Exact speech:」各恰好一句，紧挨在第一句台词前面。没有 <d> 就原样。"""
    text = prompt or ""
    if "<d>" not in text:
        return text
    text = strip_exact_speech_rule(text, with_label=True)
    at = _h3_dialogue_start(text)
    return text[:at] + H3_SPOKEN_LEAD + " " + text[at:]


def prepare_h3_spoken_text(prompt: str) -> str:
    """t336u: 送 MiniMax 前：台词只留 <d> 一处（去掉旧提示词里的整段转写），「Exact speech:」恰好一句。

    没有 <d> 的提示词（台词只在转写里）不动。幂等。"""
    text = prompt or ""
    if "<d>" not in text:
        return text
    return ensure_h3_exact_speech_rule(strip_spoken_transcript_block(text))


def restore_exact_speech_rule(original: str, polished: str) -> str:
    """t336u: Strata 打磨后：原文有「Exact speech:」→ 恰好一句、原位置（H3 在台词前；转写块里由
    restore_spoken_transcript 整块换回，块外的副本删掉）；原文没有 → 清掉 Strata 加的。"""
    out = polished or ""
    if SPOKEN_EXACT_TEXT_RULE not in (original or ""):
        return strip_exact_speech_rule(out)
    if "<d>" in out and SPOKEN_TRANSCRIPT_BEGIN not in (original or ""):
        return ensure_h3_exact_speech_rule(out)
    span = _spoken_transcript_span(out)
    if span:
        return strip_exact_speech_rule(out[:span[0]]) + out[span[0]:span[1]] + strip_exact_speech_rule(out[span[1]:])
    return out



def _strip_speech_marks(text: str) -> str:
    return strip_speaker_marks(text, pauses=True)


def _video_cast(scenes: list, use_actor: bool) -> list:
    """actor 栏里要出场的人（跳过 不出现），按顺序。多场时取第一场有人的。"""
    import project_manager

    if not use_actor:
        return []
    for scene in scenes or []:
        if not isinstance(scene, dict):
            continue
        text = project_manager.actor_text_for_generation(scene.get("actor") or "")
        rows = project_manager.active_actor_entries(text)
        if rows:
            return rows
    return []


def _speaker_slots(scenes: list) -> list:
    """speaking 里用到的 <N>（不含停顿）。没有标记但有话 → [1]。"""
    used: list = []
    for scene in scenes or []:
        if not isinstance(scene, dict):
            continue
        text = str(scene.get("speak_action") or "")
        for m in _SPEAKER_MARK.finditer(text):
            n = int(m.group(1))
            if n not in used:
                used.append(n)
        if not used and text.strip():
            used.append(1)
        if str(scene.get("voiceover") or "").strip() and 2 not in used:
            used.append(2)
    return sorted(used)


def _who(row: dict) -> str:
    import project_manager

    body, _m = project_manager.split_actor_motion(row.get("body") or "")
    from utility import actor_format as _actor_format  # t281: 新写法称呼（H 讲员 / 人物不带标签）

    return _actor_format.ref_who({"role": row.get("role"), "name": body}).strip()


_AGE_WORDS = {"kids": ("little", "a child's", "about 8-12"), "teenager": ("teenage", "a teenage", "about 15"),
              "youth": ("young", "a young", "20s"), "mature": ("middle-aged", "a mature", "40s-50s"),
              "senior": ("elderly", "an elderly", "60s+")}


def _speaker_identity(row: dict) -> tuple:
    """(称呼, 身份短语, 声音描述)：('阿明', 'young man', 'a young male voice, 20s')。"""
    import project_manager

    body, _m = project_manager.split_actor_motion(row.get("body") or "")
    bits = [b.strip() for b in body.split("/") if b.strip()]
    gender = bits[0].lower() if bits else ""
    age = project_manager._ACTOR_AGE.get(bits[1].lower(), bits[1].lower()) if len(bits) > 1 else ""
    name = bits[3] if len(bits) > 3 else ""
    host = row.get("role") == "host"
    male = gender in ("man", "boy", "male")
    female = gender in ("woman", "girl", "female")
    adj, voice_adj, years = _AGE_WORDS.get(age, ("", "a", ""))
    noun = ("boy" if male else "girl" if female else "child") if age == "kids" else (
        "man" if male else "woman" if female else "person")
    ident = " ".join(x for x in (adj, noun) if x)
    if host:
        ident = "narrator" + (f", {ident}" if bits[:1] and (male or female) else "")
    sex = "male" if male else "female" if female else ""
    tone = " ".join(x for x in (voice_adj, sex, "voice") if x) + (f", {years}" if years else "")
    who = name or ("讲员" if host else (row.get("label") or "人物"))
    return who, ident, tone


def _scene_speakers(scene: dict) -> list:
    """这一场 actor 里的人（按顺序，<N> = 第 N 个）。"""
    import project_manager

    text = project_manager.actor_text_for_generation(scene.get("actor") or "") if isinstance(scene, dict) else ""
    return project_manager.active_actor_entries(text)


GENDER_LOCK_LINE = (
    "Gender lock: every line is spoken only in its own speaker's voice: a MALE speaker's lines in a male voice, "
    "a FEMALE speaker's lines in a female voice, at that speaker's age. Never swap, even when a line says "
    "\"she\" / \"he\" or talks about the other person."
)


def reorder_video_speakers(scene: dict) -> dict:
    """Renumber a generation copy by first spoken turn, keeping identities and lines paired."""
    import project_manager
    from utility.speaking_marks import SPEAKER_TOKEN_RE, parse_speaking_turns, speaker_ids_in_text

    if isinstance(scene, dict) and scene.get("speakers_reordered"):
        return scene  # t489u: 只对调一次（已经是对调过的副本）
    rows = _scene_speakers(scene)
    text = scene_speaking_source(scene)
    turns = parse_speaking_turns(text)
    order = list(dict.fromkeys(turn.speaker for turn in turns))
    if not order or any(n < 1 or n > len(rows) for n in order):
        return scene
    order.extend(n for n in range(1, len(rows) + 1) if n not in order)
    mapping = {old: new for new, old in enumerate(order, 1)}
    if order == list(range(1, len(rows) + 1)):
        return scene

    result = dict(scene, actor=project_manager.format_actor_entries([rows[n - 1] for n in order]))
    remember_cast_order(rows)  # t489u: 分声音按原来的顺序，不随对调变
    for key in ("speak_action",):
        value = scene.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        if any(n not in mapping for n in speaker_ids_in_text(value)):
            return scene
        remapped = SPEAKER_TOKEN_RE.sub(
            lambda mark: f"<{mapping[int(mark[1])]}{mark[2] or ''}>", value
        )
        first_mark = SPEAKER_TOKEN_RE.search(value)
        prefix = value[:first_mark.start()] if first_mark else value
        if mapping[1] != 1 and strip_speaker_marks(prefix).strip():
            remapped = f"<{mapping[1]}> " + remapped
        result[key] = remapped
    # t489u: 对调要一次做完：跟讲话编号有关的字段一起改，不留一半旧编号
    tm = scene.get("speaking_timing")
    if isinstance(tm, dict) and isinstance(tm.get("sections"), list):
        old_text = " ".join(str(tm.get("text") or "").split())
        if old_text and old_text == " ".join(str(scene.get("speak_action") or "").split()):
            secs = []
            for sec in tm["sections"]:
                sec = dict(sec) if isinstance(sec, dict) else sec
                if isinstance(sec, dict):
                    try:
                        sec["speaker"] = mapping.get(int(sec.get("speaker") or 0), sec.get("speaker"))
                    except (TypeError, ValueError):
                        pass
                secs.append(sec)
            result["speaking_timing"] = dict(tm, text=result.get("speak_action") or "", sections=secs)
        else:
            result.pop("speaking_timing", None)
    result.pop("speaker_presence", None)  # 按旧编号算的缓存：对调后重新算
    result["speakers_reordered"] = {str(old): new for old, new in mapping.items()}
    return result


def ensure_opening_speaker_mark(text: str) -> str:
    """讲话开头没有 ``<N>`` 时补上 ``<1>``。已经以人物符号开头的原样返回。"""
    from utility.speaking_marks import SPEAKER_TOKEN_RE

    raw = str(text or "")
    body = raw.lstrip()
    if not body or SPEAKER_TOKEN_RE.match(body):
        return raw
    return raw[:len(raw) - len(body)] + "<1>" + body


def _write_opening_speaker_mark(scene: dict) -> bool:
    """开头缺人物符号就写成 ``<1>``。计时文本如果就是这段讲话，一起改。"""
    text = str(scene.get("speak_action") or "")
    fixed = ensure_opening_speaker_mark(text)
    if fixed == text:
        return False
    scene["speak_action"] = fixed
    tm = scene.get("speaking_timing")
    if isinstance(tm, dict):
        old = " ".join(str(tm.get("text") or "").split())
        if old and old == " ".join(text.split()):
            scene["speaking_timing"] = dict(tm, text=fixed)
        else:
            scene.pop("speaking_timing", None)
    print(f"人物对位：场 {scene.get('id')} 开头没有人物符号，已补上 <1>")
    return True


def normalize_scene_speaker_order(scene: dict) -> dict:
    """t490u（Tom）：讲话里第一个开口的人不是 <1> 时，由程序把编号改成从 1 开始，人物名单跟着对调，
    直接改这一场（讲话、人物、speaking_timing、actor_before_remix 一起改；按旧编号算的 speaker_presence 去掉）。
    开头根本没有 ``<N>`` 时，先补上 ``<1>``（不改人物名单）。
    幂等：已经从 <1> 开始的不动。返回 {旧编号: 新编号}，没改返回 {}。
    在建项目 / 生成场景、打开项目、打开 / 切到某一场时调用（utility/speaker_order.py）；生视频时不再对调。"""
    import project_manager

    if not isinstance(scene, dict):
        return {}
    if not str(scene.get("speak_action") or "").strip():
        return {}
    prefixed = _write_opening_speaker_mark(scene)
    actor = str(scene.get("actor") or "")
    if not actor.strip():
        return {1: 1} if prefixed else {}
    try:
        all_rows = project_manager.actor_entries(actor)
        if " ".join(project_manager.format_actor_entries(all_rows).split()) != " ".join(
                str(project_manager.normalize_actor_text(actor) or "").split()):
            return {1: 1} if prefixed else {}  # 人物写法没法原样写回：编号不对调，开头缺的 <1> 已经补上
    except Exception:  # noqa: BLE001
        return {1: 1} if prefixed else {}
    probe = {k: v for k, v in scene.items() if k != "speakers_reordered"}
    _order_before = dict(_CAST_ORDER)
    try:
        out = reorder_video_speakers(probe)
    finally:  # 存进场景以后，新顺序就是这一场的人物顺序（分声音按它，重启前后一样）
        _CAST_ORDER.clear()
        _CAST_ORDER.update(_order_before)
    if out is probe or not isinstance(out.get("speakers_reordered"), dict):
        return {1: 1} if prefixed else {}
    mapping = {int(k): int(v) for k, v in out["speakers_reordered"].items()}
    active = _scene_speakers(scene)
    order = [old for old, _new in sorted(mapping.items(), key=lambda kv: kv[1])]
    if sorted(order) != list(range(1, len(active) + 1)):
        return {1: 1} if prefixed else {}
    absent = [r for r in all_rows if project_manager.actor_is_absent(r.get("body") or "")]
    scene["actor"] = project_manager.format_actor_entries([active[k - 1] for k in order] + absent)
    scene["speak_action"] = out.get("speak_action") or scene.get("speak_action")
    if isinstance(out.get("speaking_timing"), dict):
        scene["speaking_timing"] = out["speaking_timing"]
    else:
        scene.pop("speaking_timing", None)
    scene.pop("speaker_presence", None)
    scene.pop("speakers_reordered", None)
    old = scene.get("actor_before_remix")
    if isinstance(old, str) and old.strip():
        try:
            old_rows = _scene_speakers({"actor": old})
            if len(old_rows) == len(active) and len(project_manager.actor_entries(old)) == len(old_rows):
                scene["actor_before_remix"] = project_manager.format_actor_entries([old_rows[k - 1] for k in order])
        except Exception:  # noqa: BLE001
            pass
    print(f"人物对位：场 {scene.get('id')} 讲话第一个开口的是 <{order[0]}>，已改成 <1>，人物名单跟着对调（"
          + "，".join(f"<{a}>→<{b}>" for a, b in sorted(mapping.items()) if a != b) + "）")
    return mapping


def video_speaker_order_warnings(scenes) -> list:
    """t490u: 生视频时只检查、不对调：还没整理成从 <1> 开始的场，返回提醒（按原编号生成，编号和人物仍一一对应）。"""
    out = []
    for sc in scenes or []:
        if not isinstance(sc, dict):
            continue
        probe = {k: v for k, v in sc.items() if k != "speakers_reordered"}
        try:
            changed = reorder_video_speakers(probe) is not probe
        except Exception:  # noqa: BLE001
            changed = False
        if changed:
            out.append(f"⚠️ 场 {sc.get('id')}：讲话第一个开口的不是 <1>，还没整理（切到这一场会自动整理并存好）；"
                       "这次按原编号生成，不在这里对调。")
    return out


def video_speaker_image_binding(scene: dict) -> str:
    """Use actor notes to locate each numbered speaker in the selected image."""
    import project_manager

    rows = _scene_speakers(scene)
    if len(rows) < 2:
        return ""
    if speak_action_is_action_only(str(scene.get("speak_action") or "")):
        return ""  # t467u: 纯动作：没有台词，不写「对口型 / 用这个人的声音」
    entries = []
    for number, row in enumerate(rows, 1):
        name, identity, _ = _speaker_identity(row)
        _, note = project_manager.split_actor_motion(row.get("body") or "")
        entries.append(f"<{number}>: " + ", ".join(part for part in (name, identity, note) if part))
    return (
        "SPEAKER-TO-FACE LOCK — Match each numbered actor to the same person in the opening image "
        "using clothes, hair and features in the actor note. "
        "The number is the cast assignment, not a left-to-right or reaction order. "
        "For every <N> line, lip-sync only that actor's face; all other mouths stay still. "
        "For <Ns>, use that same actor's voice with no lip-sync. Never swap faces or voices. "
        + " | ".join(entries)
    )


def scene_speaker_portraits(scene: dict, find_portrait) -> list:
    """t123u: 这一场的说话人（<N> 的顺序）里有形象图的：[(N, 名字, 图路径), ...]。没图的跳过。"""
    out = []
    for n, row in enumerate(_scene_speakers(scene) if isinstance(scene, dict) else [], 1):
        try:
            path = find_portrait(row) or ""
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 找人物形象图失败：{exc}")
            path = ""
        if path and os.path.isfile(path):
            name = _speaker_identity(row)[0] or f"Speaker {n}"
            out.append((n, name, path))
    return out


# t340u: 场景图 = 整个视频（首帧、唯一场景）；肖像只用来认人，绝不切到 / 显示肖像图
def portrait_reference_only_rule(scene: str = "<Picture 1>", portrait: str = "portrait picture") -> str:
    return (
        f"Single scene shot: the whole video is one continuous shot of the scene in {scene}, its opening frame and its "
        f"only setting and composition; it never cuts, switches or transitions to a {portrait} and never shows a "
        f"portrait as a shot. The {portrait}s are identity references only: use each one to find that person in "
        f"{scene}, so the right person lip-syncs each line. A speaker who is not visible in {scene} walks naturally "
        f"into this same scene, looking like their portrait."
    )


PORTRAIT_REFERENCE_ONLY_RULE = portrait_reference_only_rule()  # MiniMax H3（<Picture k>）
PORTRAIT_REFERENCE_ONLY_RULE_GENERIC = portrait_reference_only_rule("reference image 1", "portrait image")  # Grok 等
_PORTRAIT_RULES = (PORTRAIT_REFERENCE_ONLY_RULE, PORTRAIT_REFERENCE_ONLY_RULE_GENERIC)
_PORTRAIT_LIST_LINE = re.compile(r"^- (?:<Picture \d+>|Reference image \d+) is [^\n]*$", re.M)


def _strip_portrait_rules(text: str) -> str:
    out = text or ""
    for rule in _PORTRAIT_RULES:
        out = out.replace("\n" + rule, "").replace(" " + rule, "").replace(rule, "")
    return out


def _insert_portrait_rule(text: str, rule: str) -> str:
    """规则放在参考图名单（- <Picture k> is … / - Reference image k is …）最后一行后面；没有名单就放在第一行后面。"""
    found = list(_PORTRAIT_LIST_LINE.finditer(text))
    if found:
        at = found[-1].end()
        return text[:at] + "\n" + rule + text[at:]
    head, sep, rest = text.partition("\n")
    return head + "\n\n" + rule + ("\n\n" + rest.lstrip("\n") if rest.strip() else "")


def restore_portrait_reference_rule(original: str, polished: str) -> str:
    """t340u: Strata 打磨后：原文有「Single scene shot:」→ 原样恰好一句、放回参考图名单后面；原文没有 → 清掉 Strata 加的。"""
    for rule in _PORTRAIT_RULES:
        if rule in (original or ""):
            return _insert_portrait_rule(_strip_portrait_rules(polished), rule)
    return _strip_portrait_rules(polished)


def ensure_portrait_reference_rule(prompt: str) -> str:
    """t340u: 送出前：提示词里有肖像名单（<Picture 2>… / Reference image 2…）就保证这句恰好一次。幂等。"""
    text = prompt or ""
    if re.search(r"closing frame|ends exactly on Picture 2|ends on <Picture 2>", text):
        return text
    if re.search(r"^- <Picture (?:[2-9]|\d{2,})> is the portrait", text, re.M):
        rule = PORTRAIT_REFERENCE_ONLY_RULE
    elif re.search(r"^- Reference image (?:[2-9]|\d{2,}) is the portrait", text, re.M):
        rule = PORTRAIT_REFERENCE_ONLY_RULE_GENERIC
    else:
        return text
    if text.count(rule) == 1 and not any(r in text for r in _PORTRAIT_RULES if r != rule):
        return text
    return _insert_portrait_rule(_strip_portrait_rules(text), rule)


def portrait_reference_block(refs: list, *, has_last: bool = False) -> str:
    """第 1 张是首帧。有尾帧时第 2 张是尾帧，人物肖像从第 3 张起；没有尾帧时肖像从第 2 张起。"""
    refs = list(refs or [])
    if not refs and not has_last:
        return ""
    lines = ["REFERENCE IMAGES:",
             "- Reference image 1 is the scene: the video itself (opening frame, setting and composition)."]
    k = 2
    if has_last:
        lines.append("- Reference image 2 is the closing frame. The shot ends on this picture. It is not a person and not a portrait.")
        k = 3
    for n, name, _path in refs:
        who = str(name).strip() or f"Speaker {n}"
        lines.append(f"- Reference image {k} is the portrait of Speaker {n} {who}: identity reference only, "
                     "never shown as a shot.")
        k += 1
    image_rule = (
        "The video starts on reference image 1 and ends on reference image 2. Later images are portraits only and are never shown as a shot."
        if has_last else PORTRAIT_REFERENCE_ONLY_RULE_GENERIC
    )
    lines += [
        image_rule,
        "Each <N> / <Ns> tag is the same speaker N (the letter s is not another person or portrait). "
        "Interactive lines must be delivered by that exact person: lip movement and voice matching that speaker's "
        "gender, age and voice. Self-talk / inner-monologue lines marked <Ns> use that same person's "
        "voice with no lip movement. Other people stay silent while someone else speaks.",
        "Do not add new people, do not insert the portraits as extra characters, and do not change the scene, "
        "background, art style or lighting.",
    ]
    return "\n".join(lines)


def _speaker_sex_word(row: dict) -> str:
    _name, _ident, tone = _speaker_identity(row)
    return "MALE" if " male voice" in tone else "FEMALE" if "female voice" in tone else ""


def _speaker_place_hint(scene: dict, name: str) -> str:
    """visual 里写这个人的第一句(到逗号为止),帮模型把声音对到画面里的人。"""
    vis = str((scene or {}).get("visual") or "") if isinstance(scene, dict) else ""
    if not name or name not in vis:
        return ""
    frag = re.split(r"[，。；,;.!?！？]", vis[vis.index(name):], maxsplit=1)[0].strip()
    return frag[:24]


def speaker_tag(row: dict, n: int, scene: dict | None = None, voice: str | None = None) -> str:
    """'Speaker 1 = 陳偉: MALE, middle-aged man, 40s-50s, voice Sal (in picture: 陳偉坐駕駛座)'。"""
    import project_manager

    name, ident, tone = _speaker_identity(row)
    body, _m = project_manager.split_actor_motion(row.get("body") or "")
    if voice is None:
        voice = chosen_actor_voice(body, row.get("role") or "person")
    sex = _speaker_sex_word(row) or "gender as seen in the picture"
    bits = [sex, ident, tone.split(", ")[-1] if ", " in tone else ""]
    out = f"Speaker {n} = {name}: " + ", ".join(b for b in bits if b)
    out += f", {tone.split(',')[0]}" + (f" (voice {voice})" if voice else "")
    hint = _speaker_place_hint(scene or {}, name)
    if hint:
        out += f"; silent location cue (do not speak): {hint}"
    return out


def _unquote(text: str) -> str:
    return "".join(ch for ch in str(text or "") if ch not in "\"“”‘’「」『』").strip()


_SPEAK_ACTION_PAREN_RE = re.compile(r"[（(]([^（()）]*)[）)]")
_SPEAK_SFX_RE = re.compile(r"\[([^\[\]]*)\]")


def speak_action_sound_cues(text: str) -> list:
    """半角方括号里的环境声或音乐。不念出来，也不算讲话字数。"""
    return [m.group(1).strip() for m in _SPEAK_SFX_RE.finditer(str(text or "")) if (m.group(1) or "").strip()]


def sound_cue_line(cues) -> str:
    """视频提示里说明方括号是音效或音乐，不是台词。"""
    shown = []
    for cue in cues or []:
        bit = str(cue or "").strip()
        if bit and bit not in shown:
            shown.append(bit)
    if not shown:
        return ""
    text = "; ".join(shown[:8])
    return ("Square brackets are the specific sound for this moment: environment, music, or a human sound such as "
            "a cough, a giggle or a sigh. Do not speak them, do not read them aloud, and do not show the brackets. "
            "Play each one clearly audible at its own moment, together with its action; an action with a sound and no "
            "spoken words is a real pause of its own, and the sound is heard during that pause: " + text
            + ". （方括号是写明的音效、音乐或人声，咳嗽、咯咯笑也算音效，不念出来，只配合动作。）")


def split_spoken_and_actions(text: str) -> tuple:
    """圆括号里是这个人的动作，不说。方括号里是音效或音乐，也不说。括号外才是说出来的话。"""
    raw = _SPEAK_SFX_RE.sub(" ", str(text or ""))
    actions = []
    for match in _SPEAK_ACTION_PAREN_RE.finditer(raw):
        bit = match.group(1).strip(" ，,、")
        if bit:
            actions.append(bit)
    speech = _SPEAK_ACTION_PAREN_RE.sub(" ", raw)
    speech = re.sub(r"[ \t]{2,}", " ", speech).strip(" ，,、")
    return speech, actions


# t467u: 动作括号末尾的说话动词（「逗弄道」「笑着说」「问道」……）会让视频模型以为后面有一句话，自己配一个声音。
# 写进视频提示词前去掉这个尾巴：整词是说话的（说道 / 问道 / 喊道……）整个去掉；「逗弄道」「低声道」「笑道」只去掉「道」，
# 留下动作和神情。「街道 / 知道 / 味道」这类名词不动；「小说 / 传说 / 听说」「学问 / 疑问 / 顾问」也不动。
_SPEECH_VERB_TAIL_RE = re.compile(
    r"[，,、；;\s]*(?:开口说道|开口问道|开口道|开口说|说道|问道|喊道|叫道|答道|嚷道|应道|回道|接道|"
    r"追问|反问|询问|发问|大喊|呼喊|喊|嚷|(?<![小游传学听])说|(?<![学疑顾提访])问|"
    r"(?<=[\u4e00-\u9fff])(?<![街小知味通轨隧赤航车人大古山栈水铁渠坑跑弯难管频报门孔要])道)"
    r"[：:，,。.!！?？…\s]*$"
)


def strip_speech_verb_tail(text: str) -> str:
    """t467u: 去掉动作末尾的说话动词（见 _SPEECH_VERB_TAIL_RE）。去完没剩东西就原样返回。"""
    raw = str(text or "")
    out = _SPEECH_VERB_TAIL_RE.sub("", raw).rstrip(" ，,、；;：:")
    return out if out.strip() else raw


def speak_action_moves(scene: dict) -> list:
    """[(说话人序号, 动作)]。动作来自 speak_action 的括号，不进入台词。
    t467u: 动作末尾的说话动词（逗弄道 / 笑着说 …）去掉，免得视频模型以为有话要说。"""
    if not isinstance(scene, dict):
        return []
    out = []
    for turn in parse_speaking_turns(str(scene.get("speak_action") or "")):
        _speech, actions = split_spoken_and_actions(_PAUSE_MARK.sub(" ", turn.text))
        actions = [strip_speech_verb_tail(a) for a in actions]
        if actions:
            out.append((int(turn.speaker), "，".join(actions)))
    return out


def _merged_speaking_chunks(scene: dict) -> list:
    """Spoken turns in order: ``[(n, text, monologue), ...]``.

    t452u: 不再合并同一个人连着的段（每个 <N> 段是单独的一拍，名字是旧的）。
    括号里的动作不留在台词里。整句只有动作时，这个人不说话。
    """
    if not isinstance(scene, dict):
        return []
    speaking = str(scene.get("speak_action") or "")
    tagged = []
    for turn in parse_speaking_turns(speaking):
        clean = _PAUSE_MARK.sub(" ", turn.text)
        speech, _actions = split_spoken_and_actions(clean)
        speech = re.sub(r"[ \t]{2,}", " ", speech).strip()
        if speech:
            tagged.append([turn.speaker, speech, turn.monologue])
    return [[n, chunk, mono] for n, chunk, mono in tagged if chunk]


_BARE_ACTION_SOUND = "[sound effect or a short phrase of music]"
_TURN_BRACKET_RE = re.compile(r"\[[^\[\]]+\]")


def _action_section_sound(turn_text: str) -> str:
    """这一段方括号里的音效、感叹或音乐。没有写方括号时，用占位的一小段音效。"""
    shown = []
    for match in _TURN_BRACKET_RE.finditer(str(turn_text or "")):
        bit = match.group(0)
        if bit not in shown:
            shown.append(bit)
    return " ".join(shown) if shown else _BARE_ACTION_SOUND


def _bare_action_sound(turn_text: str) -> str:
    """纯动作这一段要配上的声音，前面带一个空格，接在动作后面。"""
    return " " + _action_section_sound(turn_text)


def bare_action_gaps(text: str) -> list:
    """纯动作、又没有方括号的段：[(插进去的位置, 动作文字)]。有说出来的字，或已经有方括号，不算。"""
    from utility.speak_beats import split_speech_actions
    from utility.speaking_marks import parse_speaking_turns

    raw = str(text or "")
    gaps, cursor = [], 0
    for turn in parse_speaking_turns(raw):
        idx = raw.find(turn.text, cursor)
        if idx < 0:
            continue
        cursor = idx + len(turn.text)
        speech, actions = split_speech_actions(turn.text)
        if speech or not actions or _TURN_BRACKET_RE.search(turn.text):
            continue
        end = max(turn.text.rfind(")"), turn.text.rfind("）"))
        if end < 0:
            continue
        gaps.append((idx + end + 1, "，".join(actions)))
    return gaps


def apply_action_sounds(text: str, cues: list) -> str:
    """按 bare_action_gaps 的顺序，把 [音效] 补在每一段纯动作后面。条数对不上就原样返回。"""
    gaps = bare_action_gaps(text)
    cues = list(cues or [])
    if not gaps or len(cues) != len(gaps):
        return str(text or "")
    clean = []
    for cue in cues:
        bit = str(cue or "").strip()
        if not _TURN_BRACKET_RE.fullmatch(bit):
            return str(text or "")
        clean.append(bit)
    out = str(text or "")
    for (pos, _act), cue in reversed(list(zip(gaps, clean))):
        out = out[:pos] + cue + out[pos:]
    return out


def _beat_sources(text: str) -> list:
    """和 speak_beats 同一顺序的原段文字，用来看这一段有没有方括号。"""
    from utility.speak_beats import split_speech_actions

    out = []
    for turn in parse_speaking_turns(str(text or "")):
        speech, actions = split_speech_actions(turn.text)
        if speech or actions:
            out.append(turn.text)
    return out


def dialogue_script(scene: dict) -> list:
    """speaking 的 <N> / <Ns> → 逐段台词，按写的顺序一段一行。

    t452u: 同一个人连着的段不再合并；只有括号的段 = 单独动作（不说话、嘴不动，单独占 1 秒，t454u），
    排在它原来的位置（以前所有动作都堆在最后）；有话的段先写台词，再写这段边说边做的动作。
    Self-talk is only ``<Ns>``. Mode stays in parser metadata, not in the
    spoken line text (no trailing label).
    """
    from utility.speak_beats import action_beat_seconds

    rows = _scene_speakers(scene) if isinstance(scene, dict) else []
    out = []
    speaking = str(scene.get("speak_action") or "") if isinstance(scene, dict) else ""
    for turn in parse_speaking_turns(speaking):
        n = int(turn.speaker)
        speech, actions = split_spoken_and_actions(_PAUSE_MARK.sub(" ", turn.text))
        speech = re.sub(r"[ \t]{2,}", " ", speech).strip()
        act = "，".join(actions)
        if 1 <= n <= len(rows):
            name = _speaker_identity(rows[n - 1])[0] or f"Speaker {n}"
        else:
            name = f"Speaker {n}"
        who = name if name == f"Speaker {n}" else f"{name} (Speaker {n})"
        if speech:
            if 1 <= n <= len(rows):
                sex = _speaker_sex_word(rows[n - 1])
                out.append(f'{name} (Speaker {n}' + (f', {sex} voice' if sex else '') + f') says aloud: {_unquote(speech)}')
            else:
                out.append(f'Speaker {n} says aloud: {_unquote(speech)}')
            if act:
                out.append(f"{who} does this while saying the line above; it is not spoken: {act}")
        elif act:
            out.append(f"{who} does not say this; it is only their action, mouth closed: {act}. "
                       f"Pure action section: this action lasts {action_beat_seconds(act, has_sound=bool(_TURN_BRACKET_RE.search(turn.text))):g} s "
                       f"as a real pause (nobody speaks), "
                       f"the sound is {_action_section_sound(turn.text)}")
    return out


def speak_beat_plan_line(scene: dict, scale: float = 1.0) -> str:
    """t452u: 'Beat plan: 1) … speaks, about 4.6 s; 2) … silent action only, mouth closed, about 1 s: ….'
    每个 <N> 段一拍、大约几秒，提示词按这个节奏走，不赶。不重复台词原文。没有讲话返回 ""。"""
    from utility.speak_beats import speak_beats

    if not isinstance(scene, dict):
        return ""
    rows = _scene_speakers(scene)
    text = str(scene.get("speak_action") or "")
    parts = []
    for i, (b, src) in enumerate(zip(speak_beats(text), _beat_sources(text)), 1):
        if 1 <= b.speaker <= len(rows):
            name = _speaker_identity(rows[b.speaker - 1])[0] or f"Speaker {b.speaker}"
        else:
            name = f"Speaker {b.speaker}"
        who = name if name == f"Speaker {b.speaker}" else f"{name} (Speaker {b.speaker})"
        if b.silent:  # 纯动作这一段：动作、秒数、方括号里的声音都写明（t475u: 是真的停顿，音效要听得见）
            parts.append(f"{i}) {who} pure action section, silent action only, mouth closed: "
                         f"the action is {b.action_text}, it lasts a full {_sec_text(b.seconds)} s as a real pause "
                         f"(nobody speaks), the sound is {_action_section_sound(src)}, clearly heard")
        else:
            secs = round(max(0.5, minimax_speech_seconds(b.speech) * scale), 1)
            how = " as self-talk" if b.monologue else ""
            act = (f", while {b.action_text} (done while speaking, no extra pause)" if b.actions else "")  # t476u
            parts.append(f"{i}) {who} speaks{how}, about {secs:g} s{act}")
    return ("Beat plan: " + "; ".join(parts) + ".") if parts else ""


def speak_action_is_action_only(text: str) -> bool:
    """t457u: 这段讲话动作只有括号（单独动作，没有一个说出来的字）。"""
    from utility.speak_beats import is_action_only_text

    return is_action_only_text(text)


def action_clip_seconds(text: str) -> float:
    """t463u: 拆出来的单独动作那一节按动作字数 1.5–4.5 秒（见 utility.speak_beats.action_clip_seconds）。"""
    from utility.speak_beats import action_clip_seconds as _acs

    return _acs(text)


def action_clip_units(text: str) -> int:
    """t463u: 单独动作那一节括号里的字数（英文一个词算两个字）。"""
    from utility.speak_beats import action_clip_units as _acu

    return _acu(text)


ACTION_ONLY_CLIP_PREFIX = "Action-only clip: "


def h3_action_only_line(scene, seconds: float = 0.0) -> str:
    """t457u: 单独动作那一节（拆出来的短视频）：整段只有动作，不说话、嘴不动。"""
    from utility.speak_beats import speak_beats

    src = str(scene.get("speak_action") or "") if isinstance(scene, dict) else str(scene or "")
    rows = _scene_speakers(scene) if isinstance(scene, dict) else []
    bits = []
    for b in speak_beats(src):
        if not b.silent:
            continue
        name = _speaker_identity(rows[b.speaker - 1])[0] if 1 <= b.speaker <= len(rows) else ""
        bits.append(f"{name or f'Speaker {b.speaker}'} {strip_speech_verb_tail(b.action_text)}")  # t467u
    try:
        secs = float(seconds or 0)
    except (TypeError, ValueError):
        secs = 0.0
    dur = f"this whole {secs:.1f} s clip" if secs > 0 else "this whole clip"
    if len(bits) > 1:  # t463u: 连着的几段单独动作在同一节里：按顺序一个接一个做
        return (ACTION_ONLY_CLIP_PREFIX + f"{dur} is silent with no dialogue; these actions happen one after "
                "another in this order — " + "; then ".join(bits)
                + ". They flow naturally from the first frame to the last, with every mouth closed the whole time; "
                  "anyone not acting stays where they are and keeps still and quiet."
                  "（单独动作这一节：几个动作按顺序做，没人说话，嘴一直闭着。）")
    return (ACTION_ONLY_CLIP_PREFIX + f"{dur} is one silent action with no dialogue — "
            + "; then ".join(bits or ["a small natural movement"])
            + ". It is one natural, continuous movement from the first frame to the last, with every mouth closed "
              "the whole time; the others stay where they are and keep still and quiet."
              "（单独动作这一节：整段只有这个动作，没人说话，嘴一直闭着。）")


def speak_beat_rule_lines(scenes, scale: float = 1.0) -> list:
    """t452u: 有单独动作拍、或同一个人连着两段时，提示词写明「一段一拍、不合并」和每拍大约几秒。"""
    from utility.speak_beats import SEPARATE_BEATS_RULE, has_separate_beats

    scs = [s for s in (scenes or []) if isinstance(s, dict)]
    if not any(has_separate_beats(str(s.get("speak_action") or "")) for s in scs):
        return []
    out = [SEPARATE_BEATS_RULE]
    out.extend(line for line in (speak_beat_plan_line(s, scale) for s in scs) if line)
    return out


H3_SILENT_LIPSYNC_OPEN = (
    "lip sync starts at 0.0 s on the very first syllable: the first speaker's mouth is already open and forming that "
    "syllable in the very first frame, with no silent closed-mouth lead-in, no pause and no delay before the lips move; "
)


def _sec_text(x: float) -> str:
    """0.75 保持 0.75，1.5 写成 1.5，2 写成 2.0。"""
    t = f"{float(x):.2f}"
    if t.endswith("00"):
        return f"{float(x):.1f}"
    return t.rstrip("0")


def h3_silent_beats(scene: dict, rows, said: list, *, scale: float = 1.0, seconds: float = 0.0) -> tuple:
    """t453u / t456u: 单独动作拍放进 H3 的时间线，每拍在生成的片子里占满 1 秒（不按语速档压缩；
    只有讲话压进剩下的时间，导入放慢后动作拍会稍长一点，没关系）。

    每一拍单独成句，不并进旁边的台词。开头写明「0.0–1.0 秒」和「第一个字从 1.0 秒开始」；
    中间的插在两句台词之间，各自成句；结尾的接在最后一句后面，写明最后一秒。
    用正面写法（嘴闭着、只听到叹气 / 呼吸和环境声），少用否定（H3 没有负面分支，否定词会被画出来）。
    scale 不再用于动作拍（保留参数兼容）。seconds = 片子长度（0 表示不知道，就不写绝对时间）。

    返回 (新的台词句子, info)；没有单独动作拍、或拍数对不上台词句数时返回 (原句子, None)。
    info = {"opening", "closing", "total": 单独动作秒数, "speech_seconds": 留给讲话的秒数, "summary": 'Silent beats: …'}。"""
    from utility.speak_beats import nonverbal_hint, speak_beats

    said = list(said or [])
    raw = str((scene or {}).get("speak_action") or "") if isinstance(scene, dict) else ""
    beats = speak_beats(raw)
    sources = _beat_sources(raw)
    for b, src in zip(beats, sources):
        b.bare_sound = _bare_action_sound(src) if b.silent else ""
    if not said or not any(b.silent for b in beats):
        return said, None
    if len([b for b in beats if not b.silent]) != len(said):
        return said, None
    rows = rows or []
    D = float(seconds or 0.0)

    def secs(b) -> float:
        return float(b.seconds)  # t456u: 固定 1 秒，不压缩

    def who(b) -> str:
        nm = _speaker_identity(rows[b.speaker - 1])[0] if 1 <= b.speaker <= len(rows) else f"Speaker {b.speaker}"
        return f"{nm} (S{b.speaker})"

    def act(b) -> str:
        sound = (getattr(b, "bare_sound", "") or "").strip() or _BARE_ACTION_SOUND
        # t475u: 以前写「只听到呼吸和环境声」，把方括号里的音效压掉了；现在写明这是停顿、音效听得见
        return (f"{who(b)} does {b.action_text} for a full {_sec_text(secs(b))} s as a real pause: nobody speaks "
                f"and all lips stay closed; the sound {sound} is clearly heard during this pause, "
                f"over {nonverbal_hint(b.action_text)} and the room tone")

    # t475u: 中间的动作拍也写大约从几秒到几秒：讲话按字数压进留给讲话的秒数
    _sil_total = sum(secs(b) for b in beats if b.silent)
    _sp_est = [minimax_speech_seconds(b.speech) if not b.silent else 0.0 for b in beats]
    _sp_sum = sum(_sp_est)
    _fit = ((D - _sil_total) / _sp_sum) if (D > _sil_total and _sp_sum > 0) else 0.0
    starts, _t = {}, 0.0
    for b, e in zip(beats, _sp_est):
        starts[id(b)] = _t
        _t += secs(b) if b.silent else e * _fit

    def alone(b, when: str) -> str:
        return ("Separate section: " + when + ", " + act(b)
                + ". This section plays by itself. The next section starts only after it ends.")

    out, pending, opening, closing, k, seen_speech = [], [], [], [], 0, False
    for b in beats:
        if b.silent:
            pending.append(b)
            continue
        if pending and not seen_speech:
            opening = list(pending)
            t = 0.0
            for p in pending:
                out.append(alone(p, f"from {_sec_text(t)} s to {_sec_text(t + secs(p))} s "
                                    f"(a full {_sec_text(secs(p))} s)"))
                t += secs(p)
        elif pending:
            for p in pending:
                if _fit > 0:
                    t0 = starts[id(p)]
                    out.append(alone(p, f"from about {t0:.1f} s to {t0 + secs(p):.1f} s (a full {_sec_text(secs(p))} s), "
                                        "after the previous section ends"))
                else:
                    out.append(alone(p, f"for its own full {_sec_text(secs(p))} s, after the previous section ends"))
        pending = []
        out.append(said[k])
        k += 1
        seen_speech = True
    if pending:
        closing = list(pending)
        tail_secs = sum(secs(p) for p in pending)
        if D > tail_secs:
            t = D - tail_secs
            for p in pending:
                out.append(alone(p, f"from {_sec_text(t)} s to {_sec_text(t + secs(p))} s "
                                    f"(a full {_sec_text(secs(p))} s)"))
                t += secs(p)
        else:
            for p in pending:
                out.append(alone(p, f"for its own full {_sec_text(secs(p))} s at the end of the clip"))
    total = round(sum(secs(b) for b in beats if b.silent), 2)
    o_s = round(sum(secs(b) for b in opening), 2)
    c_s = round(sum(secs(b) for b in closing), 2)
    speech_secs = round(D - total, 1) if D > total else 0.0
    bits = []
    if opening:
        bits.append(f"0.0–{_sec_text(o_s)} s is a silent action by " + " and ".join(dict.fromkeys(who(b) for b in opening))
                    + " before the first word")
    # t475u: 用 id 比，不用 ==（中间的「微笑拱手」和开头那拍内容一样，== 会把它当成开头那拍漏掉）
    _edge = {id(b) for b in opening} | {id(b) for b in closing}
    middle = [b for b in beats if b.silent and id(b) not in _edge]
    if middle:
        if _fit > 0:
            bits.extend(f"about {starts[id(b)]:.1f}–{starts[id(b)] + secs(b):.1f} s is a silent action by {who(b)} "
                        "between the lines" for b in middle)
        else:
            bits.append(f"{len(middle)} silent action beat" + ("s" if len(middle) > 1 else "") + " between the lines")
    if closing:
        rng = f"{_sec_text(D - c_s)}–{_sec_text(D)} s" if D > c_s else f"the last {_sec_text(c_s)} s"
        bits.append(f"{rng} is a silent action by " + " and ".join(dict.fromkeys(who(b) for b in closing))
                    + " after the last word")
    room = (f"; all spoken lines are fitted into the remaining {speech_secs:.1f} s" if speech_secs else "")
    summary = (f"Silent beats: every action-only beat is a real pause that keeps its own time by how complex the "
               f"action is (about 1 s for one simple action, 1.5 s for a compound action or several verbs, 2 s for "
               f"three or more phrases; a written sound keeps it at least 1 s; {_sec_text(total)} s in total, never "
               f"shortened, never spoken): " + ", ".join(bits) + room
               + "; during these seconds nobody speaks and lips stay closed, and the sound written in square brackets "
                 "(or, where none is written, a short sound effect or phrase of music) is clearly heard with each "
                 "beat and is not spoken; a section that has spoken words is timed by its words only, its action is "
                 "done while speaking and adds no pause")
    return out, {"opening": o_s, "closing": c_s, "total": total, "speech_seconds": speech_secs, "summary": summary}


def h3_lip_sync_with_silent_beats(line: str, info) -> str:
    """t453u / t456u: 有单独动作拍时，Lip sync 句里「0.0 秒就开口」改成「第一个字在 X 秒」，并说明动作拍里嘴闭着。"""
    if not info or not line:
        return line
    if info.get("opening") and H3_SILENT_LIPSYNC_OPEN in line:
        line = line.replace(H3_SILENT_LIPSYNC_OPEN, (
            f"the clip opens with a full {info['opening']:.1f} s silent action beat with every mouth closed; lip sync "
            f"starts on the very first syllable of the first spoken line at {info['opening']:.1f} s; "))
    tail = "nobody starts a line over."
    if line.endswith(tail):
        line = line[:-1] + "; during every silent action beat all lips stay closed and the action is not spoken."
    return line


def _speaker_voice_line(scenes: list) -> str:
    """t111u: 每个真的说话的人一行 Speaker N = 名字: 性别(大写)、年龄、声音、画面位置;再加性别锁。"""
    import project_manager

    seen, bits = set(), []
    for sc in scenes or []:
        if not isinstance(sc, dict):
            continue
        rows = _scene_speakers(sc)
        voices = scene_voice_map(rows)  # t489u: 同一场两个人不用同一个声音
        for n in _speaker_slots([sc]):
            if not (1 <= n <= len(rows)):
                continue
            row = rows[n - 1]
            body, _m = project_manager.split_actor_motion(row.get("body") or "")
            key = (row.get("role"), body)
            if key in seen:
                continue
            seen.add(key)
            bits.append(speaker_tag(row, n, sc, voice=voices.get(n)))
    if not bits:
        return ""
    return ("Speakers (``<N>`` / ``<Ns>`` / Speaker N = the Nth person in ``actor``; ``<Ns>`` is the same person as ``<N>``):\n  " + "\n  ".join(bits)
            + "\nEach person keeps this one voice, on or off screen. " + GENDER_LOCK_LINE
            + " " + SPEAKER_MARK_IDENTITY_RULE)



def _speech_scene_flags(scenes, *, allow_story_content: bool = False) -> dict:
    """Turn-count flags from the shared speaking parser (not punctuation/wrapped lines)."""
    texts = []
    for s in scenes or []:
        if not isinstance(s, dict):
            continue
        text = scene_speaking_source(s, allow_story_content=allow_story_content)
        if text.strip():
            texts.append(text)
    return {
        "texts": texts,
        "single": bool(texts) and all(speaking_is_single_inner_monologue(x) for x in texts),
        "all_mono": bool(texts) and all(speaking_is_all_inner_monologue(x) for x in texts),
        "any_mono": any(speaking_has_monologue(x) for x in texts),
        "any_dialogue": any(speaking_has_interactive_dialogue(x) for x in texts),
    }


def _video_effective_mode(story_style: str, scenes: list) -> str:
    """t258: 这一批场景实际按哪种叙事方式写提示词。场景本身是故事表演生成的（只有 story_content）就按故事表演；
    其余按项目选的叙事方式。说话规则和表演规则都用这个，两条始终是同一个方式。"""
    import project_manager

    real = [s for s in scenes if isinstance(s, dict)]
    if real and all(project_manager.scene_is_story_act(s) or str(s.get("story_content") or "").strip() for s in real):
        return "story_act"  # t263: 故事表演的场景（有讲员时每一场也有 speaking）
    return normalize_story_style(story_style) or DEFAULT_STORY_STYLE


def _story_act_host_speech(scene) -> bool:
    """t262: 这一场有没有讲员的话：speaking / voiceover 里有不是自言自语（<Ns>）的话。
    故事表演里人物从不在镜头前说话，所以这样的话一定是讲员的（出镜讲解，或者背景画外音）。"""
    if not isinstance(scene, dict):
        return False
    text = str(scene.get("speak_action") or "").strip()
    return bool(text) and speaking_has_interactive_dialogue(text)


def host_portrait_finder(avatar_dir: str = "", style: str | None = None):
    """返回 find(row) → 这一行（讲员 / 人物）的肖像路径，没有返回 ""。和生成 actor.pdf 找肖像是同一个函数
    （utility.content_pdf.actor_portrait_path）。讲员的肖像来自讲员库（按讲员的长相和画风），不需要项目的人物目录，
    所以场景生成时就能查。"""
    def _find(row: dict) -> str:
        import project_manager
        from utility.content_pdf import actor_portrait_path

        body = project_manager.split_actor_motion(row.get("body") or "")[0]
        return actor_portrait_path(row.get("role") or "person", body, avatar_dir, style) or ""
    return _find


def _host_rows_have_portrait(rows: list, find) -> bool:
    """这些讲员行是不是都查得到肖像。一行也查不出来（没有行）→ False。查的时候出错：当作没有肖像（背景画外音），
    并打出提示——这是唯一一条「查不了」的路，不会再写出三种情况。"""
    states = []
    for row in rows:
        try:
            states.append(bool(find(row)))
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 讲员肖像没查到，按没有肖像（画外音）处理：{exc}")
            states.append(False)
    return bool(states) and all(states)


def video_host_portrait(scenes: list, get_portraits=None, style: str | None = None) -> bool:
    """视频窗口：这批场景里的讲员有没有肖像。每个场景 actor 里的讲员都有肖像 → True；有一个没有 → False；
    没有讲员 → False（用不到）。t263: 没有「不知道」。get_portraits(scene)（工作流的 get_actor_portraits，
    返回 [(N, 名字, 路径), ...]，N = actor 里的第几个）能用就用它；不能用 / 出错就直接按讲员库查
    （host_portrait_finder，和生成 actor.pdf 是同一个函数）。"""
    states = []
    find = host_portrait_finder("", style)
    for sc in scenes or []:
        if not isinstance(sc, dict):
            continue
        rows = _scene_speakers(sc)
        hosts = [(n, row) for n, row in enumerate(rows, 1) if row.get("role") == "host"]
        if not hosts:
            continue
        have = None
        if callable(get_portraits):
            try:
                have = {int(n) for n, _name, _path in (get_portraits(sc) or [])}
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ 场景肖像没查到，改按讲员库查：{exc}")
        if have is not None:
            states.extend(n in have for n, _row in hosts)
        else:
            states.append(_host_rows_have_portrait([row for _n, row in hosts], find))
    return bool(states) and all(states)


def program_host_case(actor_texts, find_portrait=None, style: str | None = None) -> str:
    """节目生成 / 场景生成：这一批 actor 文字（场景的 actor，或人物栏名单）里讲员的真实情况（narration_modes.HOST_*）。
    没有讲员 → none；有讲员且查得到肖像 → portrait；查不到 → voiceover。t263: 没有「any」：
    不给 find_portrait 就用默认的 host_portrait_finder（按讲员库查，不需要项目目录）。"""
    import project_manager

    hosts = []
    for text in actor_texts or []:
        for row in project_manager.active_actor_entries(project_manager.actor_text_for_generation(text or "")):
            if row.get("role") == "host":
                hosts.append(row)
    if not hosts:
        return _narration_modes.HOST_NONE
    find = find_portrait if callable(find_portrait) else host_portrait_finder("", style)
    return _narration_modes.host_case(True, _host_rows_have_portrait(hosts, find))


def _video_host_case(mode: str, scenes: list, host_portrait: bool | None = None, style: str | None = None) -> str:
    """视频窗口里讲员的情况（narration_modes.HOST_*），完全由真实数据决定：场景 actor 里有没有讲员、讲员有没有肖像。
    host_portrait 没给（None）就现查（video_host_portrait）。
    只有一种旧数据没有讲员行：旧的故事表演项目里讲员的话写在 speaking 里、actor 里没有讲员 → 背景画外音。"""
    real = [s for s in scenes if isinstance(s, dict)]
    if any(r.get("role") == "host" for s in real for r in _scene_speakers(s)):
        if host_portrait is None:
            host_portrait = video_host_portrait(real, None, style)
        return _narration_modes.host_case(True, bool(host_portrait))
    if mode == "story_act" and any(_story_act_host_speech(s) for s in real):
        return _narration_modes.HOST_VOICEOVER
    return _narration_modes.HOST_NONE


def _scenes_without_host(scenes: list) -> list:
    """t262: 讲员只是画外音（没有肖像）时，讲员不出镜：场景副本的 actor 里去掉讲员（只给提示词用，不改原数据）。"""
    import project_manager

    out = []
    for sc in scenes:
        rows = _scene_speakers(sc) if isinstance(sc, dict) else []
        if any(r.get("role") == "host" for r in rows):
            sc = dict(sc)
            sc["actor"] = project_manager.format_actor_entries([r for r in rows if r.get("role") != "host"])
        out.append(sc)
    return out


def _video_act_plan(story_style: str, cast: list, scenes: list, host_portrait=None, style: str | None = None) -> tuple:
    """(实际叙事方式, 讲员情况, 出镜名单, 场景数据, 方向句用的场景)。
    讲员只是画外音（没有肖像）时，讲员不出镜：不在出镜名单里，方向句里也没有他。
    故事表演里画外音讲员的话在 narration 里，所以场景数据的 actor 里也去掉讲员；播客 / 故事对话里 <N> 是 actor
    里的第几个人（位置不能动），所以场景数据保持原样，只靠规则说讲员不出镜。"""
    mode = _video_effective_mode(story_style, scenes)
    case = _video_host_case(mode, scenes, host_portrait, style)
    if case == _narration_modes.HOST_VOICEOVER:
        no_host = _scenes_without_host(scenes)
        cast2 = [r for r in cast if r.get("role") != "host"]
        return mode, case, cast2, (no_host if mode == "story_act" else scenes), no_host
    return mode, case, cast, scenes, scenes


def _video_speech_rules(story_style: str, narrative: str, cast: list, scenes: list,
                        host_narrator: str, use_speaking: bool, host_case=None) -> tuple:
    """返回 (说明行, 内容字段名)。叙事方式决定谁说话（规则原文来自共用表 narration_modes，和预览窗口、节目生成同一份）；
    画面怎么表现见 _video_form_line。host_case = 故事表演里讲员的情况（_video_host_case）。"""
    lines, key = _video_speech_rules_core(story_style, narrative, cast, scenes, host_narrator, use_speaking, host_case)
    rule = _narration_modes.speaking_rule(_video_effective_mode(story_style, scenes), host_case)
    if key and rule:
        lines = [rule] + list(lines)
    return lines, key


def _video_speech_rules_core(story_style: str, narrative: str, cast: list, scenes: list,
                             host_narrator: str, use_speaking: bool, host_case=None) -> tuple:
    """t258: 原来的 _video_speech_rules 去掉每个方式自己写的那一段说明（现在由共用表给）；
    这里只管具体句子怎么念：口型、自言自语、谁的声音。"""
    import project_manager

    if story_style == "step_story":  # 旧的短故事 → 故事
        story_style = "story"
    real = [s for s in scenes if isinstance(s, dict)]
    if real and all(project_manager.scene_is_story_act(s) for s in real):
        story_style = "story_act"  # 场景本身是 Story Act 生成的（只有 story_content）
    elif _video_effective_mode(story_style, scenes) == "story_act" and use_speaking \
            and any(_story_act_host_speech(s) for s in real):
        # t263: 故事表演里有讲员：每一场的讲员的话（讲解）照常说，人物不说话。没有「叙述场景」。
        if host_case != _narration_modes.HOST_PORTRAIT:
            # 没有肖像：只是背景画外音，不出镜、不对口型，人物无声表演
            voice = narrator_voice_phrase(host_narrator) or "one narrator voice"
            return [
                f"Speech: ``narration`` is one off-screen voice-over of the 讲员 ({voice}). Do not show a narrator or "
                "host. Nobody in the picture speaks or moves their lips; the 人物 act silently. ``story_content`` and "
                "``visual`` are never said aloud."
            ], "narration"
        story_style = "story_act_host"  # 有肖像：讲员出镜、只对自己的话口型，走下面的逐句台词（人物没有话）
    if story_style == "story_act":
        has_content = any(
            str(s.get("story_content") or s.get("speak_action") or s.get("voiceover") or "").strip() for s in real
        )
        if not use_speaking or not has_content:
            return ["Speech: nobody speaks in this clip. No narration, no dialogue, no lip-sync."], ""
        flags = _speech_scene_flags(real, allow_story_content=True)
        lines = [SPOKEN_SOURCE_RULE]
        if flags["any_mono"]:
            lines.append(SPEAKER_MARK_IDENTITY_RULE)
            if flags["single"]:
                lines.append(SINGLE_INNER_MONOLOGUE_RULE)
                lines.append(AUDIBLE_FROM_SPEAKING_RULE)
                lines.append(SINGLE_INNER_ONE_VOICE_RULE)
                lines.append(SPEAK_LINE_ONCE_RULE)
                lines.append(
                    "Speech: the only speaking turn is this actor's off-mouth delivery of the exact speaking text "
                    "while they act; the mouth stays closed for the entire scene. ``story_content`` and visual are "
                    "not said aloud."
                )
            else:
                lines.append(H3_MONOLOGUE_NO_LIPSYNC_RULE)
                lines.append(
                    "Speech: any self-talk marked <Ns> is that same actor's off-mouth delivery of "
                    "those exact speaking words while they act; no lip-sync on those lines. Interactive ``<N>`` "
                    "dialogue is still not spoken on camera (Story Act). ``story_content`` and visual are never "
                    "said aloud."
                )
        else:
            lines.append(
                "Speech: nobody speaks. No dialogue, no lip-sync, no narrator, no voice-over; "
                "``story_content`` is never said aloud."
            )
        return lines, "story_content"
    if not use_speaking or not any(
        str(s.get("speak_action") or "").strip()
        for s in scenes if isinstance(s, dict)
    ):
        return ["Speech: nobody speaks in this clip. No narration, no dialogue, no lip-sync."], ""
    # 有 <N> 标记、场景里有人：逐句台词（谁说哪句写明），不再让模型自己猜
    dialogue = any(
        _SPEAKER_MARK.search(str(s.get("speak_action") or "")) and _scene_speakers(s)
        for s in scenes if isinstance(s, dict)
    )
    speakers = cast or next((_scene_speakers(s) for s in scenes if isinstance(s, dict) and _scene_speakers(s)), [])
    hosts = [r for r in speakers if r.get("role") == "host"]
    people = [r for r in speakers if r.get("role") != "host"]
    lines: list = []
    if not cast and not dialogue:
        voice = narrator_voice_phrase(host_narrator) or "one narrator voice"
        flags0 = _speech_scene_flags(scenes)
        if story_style in ("story", "story_speak"):
            marked = any(_SPEAKER_MARK.search(scene_speaking_source(s)) for s in scenes if isinstance(s, dict))
            lines.append(SPOKEN_SOURCE_RULE)
            if flags0["single"]:
                lines.append(SPEAKER_MARK_IDENTITY_RULE)
                lines.append(SINGLE_INNER_MONOLOGUE_RULE)
                lines.append(AUDIBLE_FROM_SPEAKING_RULE)
                lines.append(SINGLE_INNER_ONE_VOICE_RULE)
                lines.append(SPEAK_LINE_ONCE_RULE)
                lines.append(
                    "Speech: pure drama, no separate narrator. The single self-talk turn is that same actor's "
                    "off-mouth delivery of the exact speaking text; mouth closed, no lip-sync, not mute, "
                    "and not narration of the picture."
                )
                return lines, "speaking" if marked else "narration"
            lines.append(
                "Speech: pure drama, no narrator. The people in the picture say only the supplied speaking text, "
                "one voice at a time, with lip-sync for that person only "
                "(self-talk marked <Ns> uses that same person's voice with no lip-sync)."
            )
            if flags0["any_mono"]:
                lines.append(SPEAKER_MARK_IDENTITY_RULE)
                lines.append(H3_MONOLOGUE_NO_LIPSYNC_RULE)
            return lines, "speaking" if marked else "narration"
        lines.append(
            f"Speech: ``narration`` is one off-screen voice-over ({voice}). Do not show a narrator or host. "
            "Nobody in the picture speaks or moves their lips; they act silently."
        )
        return lines, "narration"
    flags = _speech_scene_flags(scenes)
    lines.append(SPOKEN_SOURCE_RULE)
    lines.append(SPEAKER_MARK_IDENTITY_RULE)
    if flags["single"]:
        lines.append(SINGLE_INNER_MONOLOGUE_RULE)
        lines.append(AUDIBLE_FROM_SPEAKING_RULE)
        lines.append(SINGLE_INNER_ONE_VOICE_RULE)
        lines.append(SPEAK_LINE_ONCE_RULE)
        if dialogue:
            lines.append(
                "Dialogue: ``dialogue`` is the script. This clip has exactly one speaking turn and it is self-talk "
                "by that labeled actor: off-mouth delivery of those exact words, mouth closed, no lip-sync; "
                "never swap to another narrator and never narrate the picture."
            )
        else:
            lines.append(
                "Speakers: ``<N>`` / ``<Ns>`` in ``speaking`` is the Nth person in ``actor`` (identical person; "
                "s is speech mode, not a new character); ``<0.5>`` is a pause in seconds. This clip has exactly one "
                "speaking turn and it is self-talk: that person's off-mouth delivery of the exact speaking text, "
                "mouth closed, no lip-sync."
            )
    elif dialogue:
        lines.append(AUDIBLE_FROM_SPEAKING_RULE)
        lines.append(
            "Dialogue: ``dialogue`` is the script. Speak its lines in this exact order, each only by its labeled "
            "speaker; never swap speakers. One voice at a time; the others listen or react. "
            "Interactive ``<N>`` lines are lip-synced to that person; self-talk ``<Ns>`` lines use that "
            "same person's voice with no lip-sync (mouth closed)."
        )
        if flags["any_mono"]:
            lines.append(H3_MONOLOGUE_NO_LIPSYNC_RULE)
    else:
        lines.append(AUDIBLE_FROM_SPEAKING_RULE)
        lines.append(
            "Speakers: ``<N>`` / ``<Ns>`` in ``speaking`` is the Nth person in ``actor`` (only 1 to 3 speak; "
            "``<Ns>`` is the same person as ``<N>``); the same person keeps talking until the next mark; "
            "``<0.5>`` is a pause in seconds. One voice at a time. "
            "Lip-sync only the person whose interactive ``<N>`` line it is; everyone else listens or reacts; "
            "self-talk ``<Ns>`` lines have no lip-sync."
        )
        if flags["any_mono"]:
            lines.append(H3_MONOLOGUE_NO_LIPSYNC_RULE)
    # t258: 每个叙事方式的说话规则不在这里写，由 _video_speech_rules 从共用表放在最前面。
    # 声音：只写用到的位置
    if dialogue:
        lines = [ln.replace("``speaking``", "``dialogue``") for ln in lines]
        voice_line = _speaker_voice_line(scenes)
        if voice_line:
            lines.append(voice_line)
        return lines, "dialogue"
    slots = _speaker_slots(scenes)
    voice_bits = []
    cast_voices = scene_voice_map(cast)  # t489u
    for n in slots:
        if 1 <= n <= min(3, len(cast)):
            row = cast[n - 1]
            name = cast_voices.get(n, "")
            voice_bits.append(f"<{n}> {_who(row)}" + (f" = voice {name}" if name else ""))
    if voice_bits:
        lines.append("Voices: " + "; ".join(voice_bits) + ". Use exactly these voices.")
    if flags["single"]:
        lines.append(GENDER_LOCK_LINE + " The off-mouth self-talk uses this same identity and voice.")
    else:
        lines.append(GENDER_LOCK_LINE + " Lip-sync uses the same voice.")
    return lines, "speaking"


def _video_form_line(narrative: str, mode: str = "", host_case=None) -> str:
    """叙事方式的「表演」规则：人物怎么演、画面怎么表现（不涉及谁说话）。
    t258: 给了叙事方式（mode）就用共用表里的表演规则原文，和预览窗口、节目生成同一份；没给才按叙事形式写。
    t262: host_case = 故事表演里讲员的情况。"""
    rule = _narration_modes.performance_rule(mode, host_case) if narrative in ("story", "narration") else ""
    if rule:
        return rule
    return {
        "story": "Form: the people act the moment out; faces, gestures, and what passes between them carry it.",
        "narration": "Form: telling. The place, objects, symbols, and composition carry the content; people, if any, support it.",
        "tech": "Form: a clean technical slide (architecture / flow / comparison diagram) in reading order; people rarely appear.",
        "exec": "Form: one sparse executive slide: one conclusion, backed by one key number, trend, or simple chart.",
    }.get(narrative, "")


def _video_direction_lines(scenes: list, use_visual: bool) -> list:
    """t181u: Grok / Gemini 视频：场景里的人名 + visual → 方向句（见 in_scene_direction_lines）。"""
    names, vis = [], []
    for s in scenes or []:
        for r in _scene_speakers(s):
            nm = _speaker_identity(r)[0]
            if nm and nm not in names:
                names.append(nm)
        if use_visual:
            vis.append(str(s.get("visual") or ""))
    return (cast_lock_lines(names) + pose_move_lines(" ".join(vis), names)
            + in_scene_direction_lines(" ".join(vis), names))  # t182u


def _video_text_line(text: str, background: str, narrative: str) -> str:
    """说明文字（画面上的字），只写一次。t163u: 短、正面，少用 caption / text 这类词。"""
    if text == "keep" and background == "bubble" and narrative == "story":
        return ("Text: at most one small thought bubble near a speaker, holding a keyword from their line; "
                "never over a face.")
    # t321u: 保留 / 关键字作背景（含「背景文字」）= 只留起始图里已有的几个关键字；不从讲话里取字
    return video_caption_rule(text)


def _video_style_line(frames: str, evolve: str, style: str, camera: str = "none", seconds: float = 0.0) -> str:
    evolve = normalize_video_evolve(evolve)
    if frames == "two":
        return ("Pictures: picture 1 is the opening frame, picture 2 the ending frame. Move from 1 to 2 so the start, "
                "the change, and the end are all seen; their own looks set the style, invent no third look. "
                + VIDEO_LAST_FRAME_RETURN_RULE)
    head = "Pictures: picture 1 is the scene, the first frame; keep the same place. "
    if evolve == "to_style":
        return video_style_evolution_rule(style)
    if evolve == "to_style_return":
        return video_style_roundtrip_rule(style, camera, seconds)
    return head + "Keep picture 1's own look for the whole clip; do not restyle it. The motion stays gentle and natural."


def _video_camera_short(camera: str, two_frames: bool = False) -> str:
    return _video_flow_camera_line(camera, two_frames=two_frames).lstrip("* ").strip()


# t159u: 视频（Grok / Gemini / MiniMax 共用）的两条硬规则，放在提示词最前面（不只在 FYI 里）。
# t369u: 「film image」会把三维动画 / 卡通拉向真人实拍，改成中性的 picture
VIDEO_NO_CAPTION_RULE = "Clean picture: only the scene fills the frame."  # t321u: 禁字幕只在第一行说一次
VIDEO_CONTINUITY_MARK = "CONTINUITY (real time)"
VIDEO_CONTINUITY_RULE = (
    "This is one continuous real-time moment of a few seconds: the room, the view outside, the light and "
    "everyone's clothes stay the same from the first frame to the last.\n"
    "连续性：同一时刻的几秒钟，光线、时间、环境始终和起始画面一致。"
)
VIDEO_LIGHT_CHANGE_WORDS = (
    "天亮", "日出", "日落", "黄昏", "傍晚", "天黑", "入夜", "夜幕降临", "光线变化", "光线变", "灯亮", "灯灭", "关灯", "开灯",
    "熄灯", "亮灯", "时间流逝", "时光流逝", "从白天到", "从夜晚到", "白天变", "夜晚变", "转为白天", "转为夜晚",
    "sunrise", "sunset", "dawn", "dusk", "lights turn on", "lights turn off", "light turns on", "light turns off",
    "lights go out", "lights come on", "time passes", "time-lapse", "timelapse", "day to night", "night to day",
    "day turns", "night turns", "lighting change", "light changes",
)


def lighting_change_requested(text: str) -> bool:
    """t159u: 视觉里明确写了光线 / 时间变化（简单关键词）就返回 True。"""
    low = str(text or "").lower()
    return any(w in low for w in VIDEO_LIGHT_CHANGE_WORDS)


def _scene_has_dialogue(sc: dict) -> bool:
    for key in ("speak_action",):
        if _strip_speech_marks(str(sc.get(key) or "")).strip():
            return True
    return False


def _guard_parts(scenes, transition=None, start_image: str = "") -> tuple:
    scs = [s for s in (scenes or []) if isinstance(s, dict)]
    talk = any(_scene_has_dialogue(s) for s in scs)
    if isinstance(transition, dict) and str(transition.get("对白") or "").strip():
        talk = True
    visual = " ".join(str(s.get("visual") or "") for s in scs)
    if isinstance(transition, dict):
        visual += " " + str(transition.get("时空") or "") + " " + str(transition.get("特效") or "")
    changes = lighting_change_requested(visual)
    light = "" if changes else minimax_lighting_phrase(visual, start_image)
    return talk, changes, light


VIDEO_TALK_BODY_LINE = (
    "The clip opens matching the first frame and ends matching the last frame. "
    "Between those frames, the hands may move, the feet may slowly walk or take a few steps, "
    "and the body may move. "
    "Hands, feet, body, gestures, and facial expression follow the rise and fall of the speech or song. "
    "When the voice rises, the movement answers it. When the voice softens, the movement softens. "
    "Start on the first frame and develop gradually. "
    "In the last 1 second, whatever the hands, feet and body did comes back gradually and settles into the last frame's place and pose. "
    "The face stays visible for the whole clip. The whole head stays inside the picture while the hands move. "
    "The hands may move, but the shot does not follow the hand and leave the face out of the frame. "
    "Do not push in to the hand, the chest, or the face. "
    "The last frame matches the last picture: the same place, pose, size and background."
)
VIDEO_TALK_DEVELOP_LINE = "Development: match the speech or song. " + VIDEO_TALK_BODY_LINE
VIDEO_TALK_NO_STORY_LINE = "No story text is given. " + VIDEO_TALK_BODY_LINE


def talk_allow_body_move(text: str) -> str:
    """配说话唱歌：首尾帧仍对上，中间允许手、脚和身体跟着声音动。"""
    out = str(text or "")
    out = out.replace(
        "each person at about the size and place they have in",
        "each person may move the hands, slowly walk or take a few steps, and move the body, while staying in view of",
    )
    out = out.replace(
        "Each person speaks right where they are in",
        "Each person speaks in",
    )
    out = out.replace(
        "stays where they are in <Picture 1>",
        "may move the hands, slowly walk or take a few steps, and move the body with the voice, "
        "while the mouth stays visible and the clip still lands on the last frame",
    )
    out = out.replace(
        "人物大小和位置跟起始图一样",
        "人一直在画面里，首尾帧对上，中间可以动手、慢慢走或挪步、身体跟着声音动",
    )
    return out


VIDEO_AUDIO_MODE_LINES = {
    "talk": (
        "Voice: the people move their mouths in sync with the given human voice, "
        "whether that voice is speaking or singing. "
        + VIDEO_TALK_BODY_LINE
    ),
    "sing": "Song: the singer sings along with the given song, lips, breath and body moving in sync with the music.",
    "music": (
        "Background sound: the people move with the mood and rhythm of the given background audio. "
        "Music is background sound too. Mouths stay closed. No lip sync, "
        "even if the audio has a singing voice or a speaking voice."
    ),
}


def video_guard_block(scenes, transition=None, start_image: str = "", audio_mode: str = "",
                      spoken: bool = True) -> str:
    """t159u/t163u: 视频提示词最前面的要点（所有后端共用），只用正面、具体的描述：
    画面干净（台词只用声音）；光线 / 时间写成具体样子（视觉或起始图亮度）；有对话时加实时连续性（视觉写了光线变化就不加）。"""
    talk, changes, light = _guard_parts(scenes, transition, start_image)
    rules = [VIDEO_NO_CAPTION_RULE] + ([SPOKEN_SOURCE_RULE] if spoken else [])  # t422u: 只按 FYI 时没有讲话
    if light:
        rules.append(light)
    if talk and not changes:
        rules.append(VIDEO_CONTINUITY_RULE)
    if audio_mode in VIDEO_AUDIO_MODE_LINES:
        rules.append(VIDEO_AUDIO_MODE_LINES[audio_mode])
    return "KEY POINTS (whole clip):\n" + "\n".join(f"- {r}" for r in rules)


def video_closing_block(scenes, transition=None, start_image: str = "") -> str:
    """t163u/t321u: 结尾只再强调光线（画面干净 / 禁字幕不重复）。没有就返回空。"""
    _talk, _changes, light = _guard_parts(scenes, transition, start_image)
    return f"REMEMBER:\n- {light}" if light else ""


# 生场视频：Strata 打磨完以后，这两行原样加在最前面，不交给 Strata 改。
VIDEO_FYI_LOCK_LINE = "千万别把说话的内容写在视频画面里"


def prepend_locked_video_fyi(prompt: str, user_fyi: str = "") -> str:
    """第一行固定。对话框里的注意 / FYI 从第二行起原样接上（字幕、文字这些词也不删）。

    对话框没写，或写的和第一行完全一样，就只有第一行。"""
    lines = [VIDEO_FYI_LOCK_LINE]
    note = (user_fyi or "").strip()
    if note and note != VIDEO_FYI_LOCK_LINE:
        lines.append(note)
    head = "\n".join(lines)
    body = (prompt or "").strip()
    if not body or body == head or body.startswith(head + "\n"):
        return body or head
    return head + "\n" + body


def strip_caption_lines(text: str) -> str:
    """保留：注意 / FYI 不再按字幕、文字这些词删句子。"""
    return str(text or "").strip()


# ---------------------------------------------------------------------------
# t162u: MiniMax H3 专用提示词。H3 只有正面提示词（BasicGuider，没有负面 / CFG），所以：
#   - 不写「不要字幕 / 不要日夜变化」这种词（会被当成要画的东西），只描述画面「是什么」；
#   - 台词不用引号 / 字段格式（容易被画成字），有配音时只说谁对谁说话，声音交给音轨；
#   - 光线写成具体的样子（夜里：窗外一直是黑的夜色、室内灯光），从视觉文字或起始图亮度判断。
# ---------------------------------------------------------------------------
_NIGHT_WORDS = ("夜", "晚上", "晚间", "深夜", "半夜", "夜里", "夜晚", "night", "midnight", "late evening")
_DAY_WORDS = ("白天", "早上", "早晨", "上午", "中午", "下午", "阳光", "陽光", "日光", "daytime", "morning", "noon",
              "afternoon", "sunlight", "sunny")
_QUOTE_CHARS = "\"'“”‘’「」『』《》"


def _image_brightness(path: str) -> float:
    """起始图平均亮度 0–255；读不到返回 -1。"""
    try:
        from PIL import Image, ImageStat

        with Image.open(path) as im:
            g = im.convert("L")
            g.thumbnail((96, 96))
            return float(ImageStat.Stat(g).mean[0])
    except Exception:  # noqa: BLE001
        return -1.0


def minimax_lighting_phrase(visual: str, start_image: str = "") -> str:
    """t162u: 正面描述「光线一直是这样」。视觉里写了时间就按它，否则看起始图亮度。"""
    low = str(visual or "").lower()
    night = any(w in low for w in _NIGHT_WORDS)
    day = any(w in low for w in _DAY_WORDS)
    if not (night or day) and start_image:
        b = _image_brightness(start_image)
        night = 0 <= b < 85
        day = b > 150
    if night and not day:
        return ("It is night for the entire clip: the windows show the same dark night outside from the first frame "
                "to the last, and the room is lit only by its warm indoor lamps, exactly as in the first frame.")
    if day and not night:
        return "It is daytime for the entire clip, with the same steady daylight as in the first frame."
    return "The light and the time of day stay exactly as in the first frame for the entire clip."


def _dialogue_turns(scene: dict) -> list:
    """[(说话人序号, 名字, 身份, 台词, 是否 <Ns> 自言自语)]，台词不含模式标签。"""
    rows = _scene_speakers(scene) if isinstance(scene, dict) else []
    out = []
    for n, chunk, mono in _merged_speaking_chunks(scene):
        name, ident = (_speaker_identity(rows[n - 1])[:2] if 1 <= n <= len(rows) else (f"person {n}", ""))
        text = "".join(ch for ch in str(chunk) if ch not in _QUOTE_CHARS).strip()
        out.append((n, name, ident, text, bool(mono)))
    return out


def build_minimax_video_prompt(scenes, *, style: str = "", language: str = "", region: str = "", era: str = "",
                               with_audio: bool = False, start_image: str = "", fyi: str = "",
                               transition=None, two_frames: bool = False) -> str:
    """t162u: MiniMax H3 的短提示词，只用正面描述。"""
    scs = [s for s in (scenes or []) if isinstance(s, dict)]
    sc = scs[0] if scs else {}
    lang = ""
    try:
        import config

        lang = config.audio_language_label(language) if (language or "").strip() else ""
    except Exception:  # noqa: BLE001
        lang = ""
    st = str(style or "").strip()
    _real = "写实" in st or "realistic" in st.lower() or not st
    place = " ".join(x for x in (era or "", region or "") if x).strip()
    # t369u: 非写实画风不写 cinematic film（会把三维动画拉成真人实拍）
    lines = [(f"A realistic cinematic film shot" if _real else f"A {video_art_style_en(st)[0]} shot")
             + (f", set in {place}" if place else "") + "."]
    lines.append(video_art_style_lock_rule(st, pic="the first frame"))
    lines.append(video_nothing_new_rule("the first frame"))
    lines.append(video_same_faces_rule("the first frame"))
    lines.append(video_one_shot_rule("the first frame", hold_camera=False))  # 镜头可以在这一张图里转，不换场景
    lines.append(video_props_lock_rule("the first frame"))  # t388u: 物品不变
    lines.append(("If the first frame and the last frame show almost the same background, that background stays essentially still. If the two backgrounds differ, only the background changes slowly and evenly from the first frame to the last frame, and it lands on the last frame as the clip ends. Do not hold a different opening background and jump in the last seconds. Do not cut to another shot, do not change to another angle, and do not add anything that is not already in these two stills. The people are not in slow motion: they act at normal speed or faster, about 1.5 times normal speed, with rich actions. " + VIDEO_LAST_FRAME_RETURN_RULE) if two_frames else
                 "The video continues directly from the first frame: same place, same people. It does not go to another scene.")
    visual = " ".join(str(s.get("visual") or "").strip() for s in scs).strip()
    if isinstance(transition, dict):
        visual = " ".join(x for x in (visual, str(transition.get("时空") or ""), str(transition.get("特效") or "")) if x.strip())
    if visual:
        lines.append(SILENT_VISUAL_PREFIX + visual)
    rows = _scene_speakers(sc)
    if rows:
        who = []
        for r in rows:
            name, ident, _tone = _speaker_identity(r)
            who.append(f"{name}, a {ident}" if ident else name)
        lines.append("People in the shot: " + "; ".join(who) + ". Only these people, nobody else.")
        lines.extend(actor_scene_actions(rows))
    turns = _dialogue_turns(sc)
    talk = bool(turns) or any(_scene_has_dialogue(s) for s in scs)
    has_mono = any(len(tr) > 4 and tr[4] for tr in turns) or any(
        speaking_has_monologue(str(s.get("speak_action") or "")) for s in scs)
    flags = _speech_scene_flags(scs)
    single_inner = flags["single"]
    if talk:
        lines.append(SPEAKER_MARK_IDENTITY_RULE)
        lines.extend(speak_beat_rule_lines(scs))  # t452u: 一段一拍、不合并；每拍大约几秒
        if with_audio:
            names = " and ".join(dict.fromkeys(t[1] for t in turns)) or "the people"
            if single_inner:
                lines.append(
                    f"{names} deliver the exact speaking text" + (f" in {lang}" if lang else "")
                    + " as off-mouth self-talk with the mouth closed and no lip sync, "
                    "acting naturally; this is not mute, not another narrator, and not narration of the picture."
                )
                lines.append(SINGLE_INNER_MONOLOGUE_RULE)
                lines.append(AUDIBLE_FROM_SPEAKING_RULE)
                lines.append(SINGLE_INNER_ONE_VOICE_RULE)
                lines.append(SPEAK_LINE_ONCE_RULE)
            else:
                lines.append(f"{names} talk to each other" + (f" in {lang}" if lang else "")
                             + ", their lips moving in sync with the voice track on interactive lines, one speaker "
                             "at a time while the other listens and reacts with natural expressions and small gestures.")
            if has_mono:
                lines.append(H3_MONOLOGUE_NO_LIPSYNC_RULE)
        else:
            said = []
            for i, tr in enumerate(turns):
                _n, name, ident, text = tr[0], tr[1], tr[2], tr[3]
                mono = bool(tr[4]) if len(tr) > 4 else False
                lead = "" if i == 0 else "Then "
                if mono:
                    g = str(ident or "").lower()
                    pron = "herself" if ("woman" in g or "female" in g or "girl" in g) else "himself"
                    said.append(
                        f"{lead}{name}" + (f" (the {ident})" if ident else "")
                        + f" speaks to {pron} as self-talk / inner monologue (mouth closed, NO lip sync): {text}"
                    )
                else:
                    said.append(f"{lead}{name}" + (f" (the {ident})" if ident else "") + f" says aloud: {text}")
            if said:
                lines.append(SPOKEN_EXACT_TEXT_RULE)  # t336u
            if single_inner:
                lines.append(
                    "This is a single self-talk turn: that same actor's off-mouth delivery of the exact speaking text"
                    + (f" in {lang}" if lang else "")
                    + ", with the mouth closed and no lip sync, not picture narration. " + " ".join(said)
                )
                lines.append(SINGLE_INNER_MONOLOGUE_RULE)
                lines.append(AUDIBLE_FROM_SPEAKING_RULE)
                lines.append(SINGLE_INNER_ONE_VOICE_RULE)
                lines.append(SPEAK_LINE_ONCE_RULE)
            else:
                lines.append(
                    "They talk, heard as spoken voices" + (f" in {lang}" if lang else "")
                    + ", one speaker at a time. Interactive lines have lips in sync; "
                    "self-talk marked <Ns> has NO lip sync (mouth closed). " + " ".join(said)
                )
            if has_mono:
                lines.append(H3_MONOLOGUE_NO_LIPSYNC_RULE)
    if talk and not lighting_change_requested(visual):
        lines.append("This is one continuous real-time moment of a few seconds.")
        lines.append(minimax_lighting_phrase(visual, start_image))
        lines.append("The room, the view outside and everyone's clothes stay the same from the first frame to the last.")
    elif not lighting_change_requested(visual):
        lines.append(minimax_lighting_phrase(visual, start_image))
    lines.append("Clean picture: only the scene itself fills the frame.")  # t369u
    lines.append("Sound: the voices and the natural sound of the place, no music.")
    extra = [ln.strip() for ln in str(fyi or "").splitlines() if ln.strip()]
    if extra:
        lines.append("Note: " + " ".join(extra))
    # t244/t246: 全局禁字幕行必须是物理第一行
    raw = "\n".join(lines)
    raw = ensure_speaker_semantics_rules(
        raw, has_speaking=talk, has_monologue=has_mono, single_inner=bool(talk) and single_inner,
    )
    if not (talk and not with_audio and turns):  # t336u: 台词已经写在正文里就不再附一遍转写
        raw = ensure_spoken_transcript_block(raw, scs)
    return ensure_video_no_subtitle_first_line(raw, two_frames=bool(two_frames))


def _plain_payload(payload: list) -> str:
    """t163u: 场景内容写成纯文字（字段名保留，台词每行一句，没有引号 / JSON）。"""
    blocks = []
    many = len([p for p in payload or [] if isinstance(p, dict)]) > 1
    for i, sc in enumerate([p for p in payload or [] if isinstance(p, dict)], 1):
        lines = [f"Scene {i}:"] if many else []
        for key, val in sc.items():
            if isinstance(val, list):
                lines.append(f"{key}:")
                lines += [f"  {_unquote(v) if key != 'dialogue' else v}" for v in val]
            else:
                lines.append(f"{key}: {val}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


# ---------------------------------------------------------------------------
# t165u: MiniMax H3 官方提示词格式（MiniMaxAI/MiniMax-H3 docs/VIDEO_PROMPT_WRITING_GUIDE_base_en.md）
#   第一行固定的图对齐说明（I2VA / FL2VA）+ 空行 + 三个字段：integrated_multimodal_description（[Shot 1] …，
#   说话人 (S1)(S2) + 声音描述，台词在 <d>[语言] 原文</d> 里）、overall_soundscape、non_diegetic_music。不写禁止清单。
#   只在提交给 MiniMax 时用；Grok / Gemini 仍用统一提示词。
# ---------------------------------------------------------------------------
H3_I2V_LINE = "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced."
H3_FL2V_LINE = ("How the reference pictures align with the target video — Picture 1 (from Shot 1) aligns with the 0.00-second "
                "mark of the target video; Picture 2 (from Shot 1) aligns with the {end:.2f}-second mark of the target video. "
                "If Picture 1 and Picture 2 show almost the same background, that background stays essentially still. "
                "If the two backgrounds differ, only the background moves gradually and evenly from Picture 1 toward Picture 2. "
                "Do not cut to another shot, do not change to another angle, and do not add anything that is not already in these two stills. "
                "The last picture is not saved for the final instant. "
                "The people are not in slow motion: they act at normal speed or faster, about 1.5 times normal speed. "
                + VIDEO_LAST_FRAME_RETURN_RULE)
H3_FL2V_STILL_LINE = ("How the reference pictures align with the target video — Picture 1 (from Shot 1) aligns with the 0.00-second "
                "mark of the target video; Picture 2 (from Shot 1) aligns with the {end:.2f}-second mark of the target video. "
                "If Picture 1 and Picture 2 show almost the same background, that background stays essentially still. "
                "If the two backgrounds differ, only the background moves gradually and evenly from Picture 1 toward Picture 2. "
                "Do not cut to another shot, do not change to another angle, and do not add anything that is not already in these two stills. "
                "The last picture is not saved for the final instant. "
                "The person stays nearly motionless, in the same pose as Picture 1 and Picture 2. "
                "Arms and hands stay where they are. Do not wave, gesture, or move the hands. "
                "Only a tiny change is allowed, such as a breath or a blink. "
                + VIDEO_LAST_FRAME_RETURN_RULE)
_H3_CAMERA = {
    "none": (
        "Camera: locked and static (固定镜头). The camera stays completely still on the view of the first frame for the whole clip: "
        "no orbit, no rotation around the subject, no pan, no tilt, no zoom, no dolly, no drift and no change of angle. "
        "Only what is in the picture moves. "
        "If the first frame and the last frame show almost the same background, that background stays essentially still. "
        "If the two backgrounds differ, the background changes slowly and evenly from the first frame to the last frame. "
        "Do not cut to another shot, do not change to another angle, and do not add anything that is not already in these frames. "
        "The picture moves from the first frame toward the last frame. The camera itself does not move. "
        "（固定镜头：镜头不动。首帧和尾帧背景几乎一样，背景基本不动。背景不一样，就从首帧慢慢变到尾帧。不切镜头，不换角度，不加别的东西。）"
    ),
    "two": (
        "Camera: locked and static (固定镜头). No cut and no new angle. No orbit, no pan, no tilt, no zoom, no dolly. "
        "The camera itself does not move. The person and the background change from <Picture 1> into <Picture 2>. "
        "If <Picture 1> and <Picture 2> show almost the same background, that background stays essentially still. "
        "If the two backgrounds differ, the background changes slowly and evenly from <Picture 1> into <Picture 2>. "
        "The person's place, pose and size also move continuously from <Picture 1> to <Picture 2>. "
        "Keep changing through most of the clip. Do not reach <Picture 2> early and then hold still. "
        "The last frame matches <Picture 2>: the same place, pose, size and background. "
        "Do not hold the opening picture and jump to <Picture 2> at the end. "
        "Do not add anything that is not already in these two stills. "
        "The people act at normal speed or faster, not in slow motion. "
        "The person stays the subject. The whole head stays fully inside the picture and visible for every second. "
        "Do not crop the head. Do not cut the picture at the neck, the chin, or the chest. "
        "Do not follow a hand and leave the face out of the frame. "
        "Keep the same shot size as <Picture 1> and <Picture 2>. Do not push in. Do not turn this into a close-up. "
        "（固定镜头：镜头不动。人物和背景从首帧连续变成尾帧。两张图背景几乎一样，背景基本不动。背景不一样，就从首帧慢慢变到尾帧。"
        "人物的位置、姿势和大小也从首帧连续走到尾帧。大部分时间继续变化，不要提前收到尾帧再停住。最后一帧对上尾帧。不要停在开头、最后再跳到尾帧。"
        "人一直在画面里，每一秒整颗头和脸都看得见。不要裁掉头，不要切到脖子、下巴或胸口。不要跟着一只手推近，把脸裁出画面。"
        "镜头大小和这两张图一样，不要推近，不要变成特写。"
        "不切镜头，不换角度，不加别的东西。人物按正常速度或更快，不是慢动作。）"
    ),
    "push_pull": (
        "Camera move: dolly in, then dolly out. Start on the first frame's view, move the camera closer to a near shot, "
        "then pull back to the original framing by the last frame. One smooth move in, then one smooth move out."
    ),
    "push": (
        "Camera move: dolly in (push in). Start on a wide shot, far from the subject, and move the camera closer, "
        "ending on a near shot. Far to near, one smooth move. Do not pull back."
    ),
    "pull": (
        "Camera move: dolly out (pull back). Start on a near shot, close to the subject, and move the camera away, "
        "ending on a wide shot so more of the place comes into frame. Near to far, one smooth move. Do not push in."
    ),
    "track": (
        "Camera move: tracking shot. The camera travels alongside the person or the action and stays with them. "
        "It does not stop and leave them behind, and it does not move in or out."
    ),
    "arc": (
        "Camera move: the camera rotates slowly around the scene. Arc shot: the camera slowly circles "
        "partway around the subject, one smooth turn. "
        "The place stays recognizable. Not a shake, and not a move in or out."
    ),
}


def _h3_style(style: str) -> str:
    """t369u: 非写实画风先写英文画风名（3D animation …），不再以 Cinematic 开头（MiniMax 会拍成真人实拍）。"""
    st = str(style or "").strip()
    if not st or "写实" in st or "寫實" in st or "realistic" in st.lower():
        return "Live-action, cinematic, realistic"
    return f"{video_art_style_en(st)[0]}, in the style of {st}"


def _h3_speaker_phrase(row: dict, voice: str | None = None, timbre: str = "") -> str:
    """'the middle-aged woman 蘇敏 with a mature female voice' (声音名有就加上)。t489u: voice 由 scene_voice_map 给。
    t490u: timbre = 同一场里声音描述撞了时的音色（scene_voice_timbres）。"""
    import project_manager

    name, ident, tone = _speaker_identity(row)
    body, _m = project_manager.split_actor_motion(row.get("body") or "")
    if voice is None:
        voice = chosen_actor_voice(body, row.get("role") or "person")
    who = f"the {ident} {name}".strip() if ident else name
    tone0 = tone.split(",")[0].strip()
    if tone0 and timbre:
        tone0 = f"{tone0}, {timbre}"
    return who + (f" with {tone0}" if tone0 else "") + (f" (voice {voice})" if voice else "")


H3_LIP_SYNC_LINE = (
    "Lip sync: every mouth movement matches the spoken words exactly, syllable by syllable; "
    "only the person who is speaking at that moment moves their lips, everyone else keeps their lips closed and only "
    "listens; when the speaker changes, the moving mouth switches to the new speaker at once; lip sync starts at 0.0 s on "
    "the very first syllable: the first speaker's mouth is already open and forming that syllable in the very first frame, "
    "with no silent closed-mouth lead-in, no pause and no delay before the lips move; "
    "every line is spoken exactly once, in the given order: no line or part of a line is repeated, restarted or "
    "said again, and nobody starts a line over."
)  # t219u: H3 会把第一句说两次  # t158u: 声音一开始嘴就动  # t150u: 对口型要求（Strata 打磨也要原样保留）

H3_INNER_VO_NO_LIPSYNC_LINE = (
    "Lip sync: this scene is self-talk by the marked actor "
    "(<N> and <Ns> are the identical person N, and s is speech mode not another character); "
    "that same actor delivers the exact supplied speaking text as off-mouth delivery while they act; "
    "every mouth stays closed for the entire scene — no lip sync, no mouth speaking motion, "
    "and the first frame is not an open speaking mouth at 0.0 s; "
    "the voice is audible, not mute, and not a different narrator; do not narrate actions or setting."
)

H3_MIXED_LIP_SYNC_LINE = (
    "Lip sync: interactive dialogue lines (markers <N> without s) have every mouth movement match the spoken words "
    "exactly, syllable by syllable; only the person who is speaking that interactive line moves their lips, "
    "everyone else keeps their lips closed; when the speaker changes to another interactive line, the moving mouth "
    "switches to the new speaker at once; self-talk / inner-monologue lines marked <Ns> have NO lip sync "
    "— that same actor keeps the mouth closed while their own inner voice is heard; "
    "do not start lip sync at 0.0 s if the first turn is self-talk; "
    "every line is spoken exactly once, in the given order: no line or part of a line is repeated, restarted or "
    "said again, and nobody starts a line over."
)


def _h3_turn_flags(turns) -> dict:
    mono = [bool(tr[4]) if len(tr) > 4 else False for tr in (turns or [])]
    return {
        "any_mono": any(mono),
        "all_mono": bool(mono) and all(mono),
        "single": len(mono) == 1 and bool(mono[0]),
        "mixed": any(mono) and any(not x for x in mono),
        "first_mono": bool(mono and mono[0]),
    }


def h3_lip_sync_line(turns=None, *, single_inner: bool | None = None) -> str:
    """Pick the Lip sync sentence from parser turns so Strata cannot keep a conflicting default."""
    if single_inner:
        return H3_INNER_VO_NO_LIPSYNC_LINE
    flags = _h3_turn_flags(turns)
    if flags["single"] or (flags["all_mono"] and not flags["mixed"]):
        return H3_INNER_VO_NO_LIPSYNC_LINE
    if flags["mixed"] or flags["any_mono"]:
        return H3_MIXED_LIP_SYNC_LINE
    return H3_LIP_SYNC_LINE


_REMAP_WARNED: set = set()


def h3_speaker_map(scene: dict) -> tuple:
    """t150u: (rows, turns, remap)。台词里的 <N> 严格对应 actor 栏第 N 个人；<N> 超出人数时
    （例如只有一个人却写 <2>）按出现的编号顺序依次对到 actor 里的人，并打印提示。"""
    rows = _scene_speakers(scene) if isinstance(scene, dict) else []
    raw = _dialogue_turns(scene) if isinstance(scene, dict) else []
    labels = sorted({n for n, *_r in raw})
    remap = {n: n for n in labels}
    if any(not (1 <= n <= len(rows)) for n in labels) and rows and len(labels) <= len(rows):
        remap = {n: i for i, n in enumerate(labels, 1)}
        _key = (str(scene.get("id")), tuple(labels), len(rows))
        if _key not in _REMAP_WARNED:  # 同一场只提示一次
            _REMAP_WARNED.add(_key)
            print("⚠️ 讲话里的编号 " + "、".join(f"<{n}>" for n in labels) + f" 超出 actor 里的 {len(rows)} 个人，按顺序对到："
                  + "、".join(f"<{n}>→{_speaker_identity(rows[remap[n] - 1])[0]}" for n in labels))
    turns = []
    for item in raw:
        n, name, ident, text = item[0], item[1], item[2], item[3]
        mono = bool(item[4]) if len(item) > 4 else False
        m = remap.get(n, n)
        if 1 <= m <= len(rows):
            name, ident = _speaker_identity(rows[m - 1])[:2]
        turns.append((m, name, ident, text, mono))
    return rows, turns, remap


def h3_speaker_timeline(scene: dict) -> list:
    """t150u: [(开始秒, 结束秒, 说话人序号)]，一句台词一条（同 h3_speaker_map 的序号）。
    只有 speaking_timing 跟现在的 speaking 一致、条数跟台词一样时才有，否则 []。"""
    if not isinstance(scene, dict):
        return []
    tm = scene.get("speaking_timing")
    if not isinstance(tm, dict):
        return []
    if " ".join(str(tm.get("text") or "").split()) != " ".join(str(scene.get("speak_action") or "").split()):
        return []
    _rows, turns, remap = h3_speaker_map(scene)
    secs = [x for x in (tm.get("sections") or []) if isinstance(x, dict)]
    if not secs or len(secs) != len(turns):
        return []
    out = []
    for x, t in zip(secs, turns):
        try:
            a, b, n = float(x.get("start") or 0), float(x.get("end") or 0), int(x.get("speaker") or 0)
        except (TypeError, ValueError):
            return []
        if remap.get(n, n) != t[0] or b <= a:
            return []
        out.append((round(a, 2), round(b, 2), t[0]))
    return out


_NOTE_DROP = re.compile(r"[()\[\]<>{}\"“”「」『』]")


def clean_speaker_note(text: str, limit: int = 360) -> str:
    """括号里的人物描述：去掉括号 / 尖括号，句号换成逗号（不能断开对话那段），压成一行。"""
    t = _NOTE_DROP.sub("", str(text or ""))
    t = re.sub(r"[.!?。！？;；]+\s*", ", ", t)
    t = " ".join(t.split()).strip(" ,，、")
    return t[:limit].rstrip(" ,，、")


def h3_visual_person_note(visual: str, name: str, names: list) -> str:
    """t150u: 只有文字时：画面描述里讲这个人的小句（主语沿用上一句），用作括号描述。"""
    if not visual or not name:
        return ""
    names = [n for n in names if n]
    subject, picked = "", []
    for sent in re.split(r"[。！？!?\n]+", visual):
        subject = ""  # 每一句重新找主语
        for clause in re.split(r"[，,；;：:]+", sent):
            c = clause.strip()
            if not c:
                continue
            for nm in names:
                i = c.find(nm)
                if i == 0 or (i > 0 and c[i - 1] == "的"):
                    subject = nm
                    break
            if subject == name:
                picked.append(c)
    return clean_speaker_note("，".join(picked), 120)


def actor_scene_actions(rows) -> list[str]:
    """Keep blocking and entrance/exit directions separate from portrait appearance."""
    import project_manager

    actions = []
    for row in rows:
        _, note = project_manager.split_actor_motion(row.get("body") or "")
        if note:
            name, _, _ = _speaker_identity(row)
            actions.append(f"Scene action for {name}: {note.rstrip('。.')}.")
    return actions


def actor_scene_note(row: dict) -> str:
    """t158u: actor 里名字后面的（括号描述）= Strata 看这一场的图写的样子；进出方式（走进画面…）不算。"""
    import project_manager

    _b, note = project_manager.split_actor_motion((row or {}).get("body") or "")
    if not note or "画面" in note or "畫面" in note:
        return ""
    return note


def merge_speaker_note(look: str, visual_note: str) -> str:
    """t151u: 括号描述 = Strata 看图写的样子 + 场景描述里讲这个人的小句（衣服、表情、姿势）。
    t223u: when a look/actor note exists, visual positioning is ignored entirely (all left/right/seat
    clauses stripped from the visual note) — never used, rewritten, or merged for positioning."""
    a, b = clean_speaker_note(look or "", 220), clean_speaker_note(visual_note or "", 140)
    if a and b:
        b = drop_all_side_clauses(b)  # t223u: actor/look is sole position source
    if a and b and b not in a:
        return f"{a}, in this scene: {b}"
    return a or b


_SIDE_RE = re.compile(
    "(?P<L>"
    "\u5de6\u5074|\u5de6\u4fa7|\u5de6\u908a|\u5de6\u8fb9|\u5de6\u9762|\u9760\u5de6|\u5750\u5728\u5de6|"
    r"\bleft\b)"
    "|(?P<R>"
    "\u53f3\u5074|\u53f3\u4fa7|\u53f3\u908a|\u53f3\u8fb9|\u53f3\u9762|\u9760\u53f3|\u5750\u5728\u53f3|"
    r"\bright\b)",
    re.I)


def speaker_side_token(text: str):
    """t222u: 从描述里读出左/\u53f3（L/R）；两边都有或没有则 None。"""
    L = R = False
    for m in _SIDE_RE.finditer(str(text or "")):
        if m.group("L"):
            L = True
        if m.group("R"):
            R = True
    if L and not R:
        return "L"
    if R and not L:
        return "R"
    return None


def drop_conflicting_side_clauses(text: str, keep_side) -> str:
    """t222u: 掉掉与 keep_side 相反的左/右小句（通常来自冲突的视觉）。"""
    if not keep_side or not text:
        return text or ""
    bad = "R" if keep_side == "L" else "L"
    parts = [p.strip() for p in re.split(r"[,;，；]\s*", text) if p.strip()]
    keep = []
    for p in parts:
        side = speaker_side_token(p)
        if side == bad:
            continue
        keep.append(p)
    return ", ".join(keep)


def drop_all_side_clauses(text: str) -> str:
    """t223u: drop every left/right/seat clause — used when actor is sole position source."""
    if not text:
        return ""
    parts = [p.strip() for p in re.split(r"[,;，；]\s*", text) if p.strip()]
    return ", ".join(p for p in parts if speaker_side_token(p) is None)


def strip_named_position_from_visual(visual: str, names) -> str:
    """t223u: for the H3 prompt copy only — remove clauses that assign a named speaker a left/right/seat.
    Does not rewrite or swap seats; ignores visual positioning entirely when actor notes exist."""
    if not visual:
        return ""
    names = [str(n).strip() for n in (names or []) if str(n).strip()]
    if not names:
        return visual
    _sep = re.compile("([，、,;；。！？!?\n]+)")
    bits = _sep.split(visual)
    out = []
    for bit in bits:
        if _sep.fullmatch(bit or ""):
            out.append(bit)
            continue
        has_name = any(nm and nm in bit for nm in names)
        if has_name and speaker_side_token(bit) is not None:
            continue  # drop the whole clause that seats a named speaker
        out.append(bit)
    # tidy doubled punctuation from removals
    text = "".join(out)
    text = re.sub(r"([，、,;；])\1+", r"\1", text)
    text = re.sub(r"^[，、,;；\s]+", "", text)
    text = re.sub(r"[，、,;；\s]+$", "", text)
    return text.strip()


def prefer_actor_speaker_look(actor_note: str, strata_note: str) -> str:
    """t222u/t223u: actor parenthesis clothing/seat is truth; Strata may enrich expression/pose only.
    When actor has a seat/side, ALL left/right clauses from Strata are dropped (not merged)."""
    a = clean_speaker_note(actor_note or "", 220)
    b = clean_speaker_note(strata_note or "", 220)
    if not a:
        return b
    if not b:
        return a
    if speaker_side_token(a) is not None:
        b = drop_all_side_clauses(b)  # t223u: ignore Strata positioning entirely
    else:
        b = drop_conflicting_side_clauses(b, speaker_side_token(a))
    if not b or b in a:
        return a
    return f"{a}; seen in Picture 1: {b}"


def actor_visual_side_conflicts(rows: list, visual: str) -> list:
    """t222u: [(name, actor_side, visual_side)]，actor 括号与视觉对同一人左右不一致。"""
    names = [_speaker_identity(r)[0] for r in (rows or [])]
    out = []
    for r, nm in zip(rows or [], names):
        if not nm:
            continue
        a_side = speaker_side_token(actor_scene_note(r))
        v_side = speaker_side_token(h3_visual_person_note(visual or "", nm, names))
        if a_side and v_side and a_side != v_side:
            out.append((nm, a_side, v_side))
    return out


def align_visual_names_to_actor(visual: str, rows: list) -> tuple:
    """t222u: when visual L/R seats are fully swapped vs actor brackets, rewrite each
    name's seat words (side + furniture) to match actor; keep original names and actions.
    Returns (visual, conflicts, fixed: bool)."""
    conflicts = actor_visual_side_conflicts(rows, visual)
    if not visual or len(conflicts) != 2:
        return visual or "", conflicts, False
    (n1, a1, v1), (n2, a2, v2) = conflicts
    if not (a1 != a2 and v1 != v2 and a1 == v2 and a2 == v1 and n1 and n2 and n1 != n2):
        return visual, conflicts, False

    def _flip_seat_words(text: str) -> str:
        # side words + common seat furniture that travels with a full two-person swap
        pairs = [
            ("\u5de6\u5074", "\u53f3\u5074"), ("\u5de6\u4fa7", "\u53f3\u4fa7"),
            ("\u5de6\u908a", "\u53f3\u908a"), ("\u5de6\u8fb9", "\u53f3\u8fb9"),
            ("\u6728\u6905", "\u5c0f\u51f3"), ("\u9577\u6905", "\u5c0f\u51f3"),
            ("\u957f\u6905", "\u5c0f\u51f3"),
        ]
        out = text
        for i, (L, R) in enumerate(pairs):
            out = out.replace(L, f"\x00L{i}\x00").replace(R, f"\x00R{i}\x00")
        for i, (L, R) in enumerate(pairs):
            out = out.replace(f"\x00L{i}\x00", R).replace(f"\x00R{i}\x00", L)
        return out

    _sep = re.compile("([\uFF0C\u3001,;\uFF1B\u3002\uFF01\uFF1F!?\n]+)")
    bits = _sep.split(visual)
    for nm, a_side, v_side in conflicts:
        for i, bit in enumerate(bits):
            if i % 2 == 1:
                continue
            if nm in bit and speaker_side_token(bit) == v_side:
                bits[i] = _flip_seat_words(bit)
    fixed = "".join(bits)
    return fixed, conflicts, fixed != visual



_MOUTH_COVER = re.compile(
    r"chin|over (?:her|his|their|the) (?:mouth|face)|cover(?:s|ing)? (?:her|his|their|the) (?:mouth|face)|"
    r"hand (?:to|at|near|on) (?:her|his|their|the) (?:mouth|lips|face)|look(?:s|ing)? down|gaz(?:e|es|ing) down|"
    r"eyes down|downcast|head (?:down|bowed|lowered|hung)|bow(?:s|ed|ing)? (?:her|his|their) head|"
    r"face (?:hidden|turned away|in (?:her|his|their) hands)|back to the camera|turned away|"
    r"託著下巴|托着下巴|託腮|托腮|手托|手託|低頭|低头|垂頭|垂头|捂|掩著嘴|掩着嘴|掩嘴|掩面|背對鏡頭|背对镜头", re.I)
_VISUAL_COVER = re.compile(r"託著下巴|托着下巴|託腮|托腮|手托著?着?下巴|手託著?下巴|捂著嘴|捂着嘴|掩著嘴|掩着嘴|掩嘴|掩面|"
                           r"低著頭|低着头|低頭|低头|垂著頭|垂着头|垂頭|垂头")
_VISUAL_SILENCE = re.compile(r"[與与和及、]?(?:寂靜|寂静|靜默|静默|沉默|無聲|无声|鴉雀無聲|鸦雀无声)")


_NOT_IN_VIEW = re.compile(
    r"not (?:yet )?(?:visible|in view|in (?:the )?(?:frame|picture|shot))|will (?:appear|enter|come)|appears? later|"
    r"enters? (?:later|the (?:frame|scene))|walks? in|off-?screen|out of (?:the )?(?:frame|view)|"
    r"尚未|還沒|还没|不在畫面|不在画面|稍後|稍后|走近|走進|走进", re.I)


def strip_mouth_cover(note: str) -> str:
    """t156u: 说话人的括号描述：去掉挡嘴 / 托下巴 / 低头 / 背对镜头的小句（说话时嘴要看得见）。
    t158u: 也去掉「还没出现 / 稍后走进来」——说话的人从第一帧就在画面里开口。"""
    parts = [p.strip() for p in re.split(r"[,;，；]\s*", str(note or "")) if p.strip()]
    keep = [p for p in parts if not _MOUTH_COVER.search(p) and not _NOT_IN_VIEW.search(p)]
    return ", ".join(keep)


def h3_talk_visual(visual: str) -> str:
    """t156u: 有台词时的画面描述：去掉托下巴 / 低头 / 捂嘴（挡住嘴）和「寂静 / 沉默」这类跟说话冲突的词。"""
    v = re.sub(r"(?:另一隻手|另一只手|另一手|一隻手|一只手|一手|雙手|双手|手)?(?:" + _VISUAL_COVER.pattern + ")",
               "", str(visual or ""))  # t158u: 「另一手捂著嘴」整段去掉，不留「另一手，」
    v = _VISUAL_SILENCE.sub("", v)
    return re.sub(r"[，,]\s*[，,]", "，", v)


def h3_on_camera_line(names: list, *, inner_vo: bool = False, mixed_mono: bool = False,
                      first_is_mono: bool = False, silent_names: list | None = None) -> str:
    """On-camera sentence (one period at the end) so Strata can lock it verbatim.

    Interactive dialogue still speaks on camera with visible lips. A single inner-monologue
    turn is the same actor thinking: mouth closed, voice heard as voice-over.
    """
    names = [n for n in names if n]
    if not names:
        return ""
    who = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    many = len(names) > 1
    if inner_vo:
        silent_names = [n for n in (silent_names or []) if n]
        extra = ""
        if silent_names:
            other = silent_names[0] if len(silent_names) == 1 else ", ".join(silent_names[:-1]) + " and " + silent_names[-1]
            extra = (f"; {other} also stay" + ("" if len(silent_names) > 1 else "s")
                     + " visible in the frame and may act or interact silently, but never speak, repeat, or echo the line")
        return (f"On camera: {who} " + ("are" if many else "is") + " on camera inside the frame, acting and thinking "
                "naturally with " + ("their mouths" if many else "the mouth") + " closed for the entire scene "
                "(off-mouth delivery of that same person's exact speaking text, not a different narrator, "
                "not mute, and not picture narration); " + ("they do" if many else "the character does")
                + " not move the lips or form syllables, including at 0.0 s; while thinking, "
                + ("each person" if many else "the person") + " may act and stays where they are in <Picture 1>"
                + extra + ".")
    if mixed_mono:
        open0 = ("does not need an open speaking mouth at 0.0 s if the first turn is self-talk"
                 if first_is_mono else
                 (names[0] + " is already inside the frame at 0.0 s with the face and mouth visible "
                  "when an interactive line starts"))
        return (f"On camera: {who} stay in the frame; interactive spoken lines are delivered on camera with "
                "visibly moving lips, while self-talk lines by that same person are that person's off-mouth "
                "delivery of the exact speaking text with the mouth closed (not a different narrator, not picture narration); "
                "while delivering an interactive line, the speaker stays where they are in <Picture 1> and keeps "
                "the mouth clearly visible and uncovered; " + open0 + "; the actions in the description happen "
                "while they talk or think.")
    return (f"On camera: {who} " + ("speak" if many else "speaks") + " on camera inside the frame, visibly moving "
            + ("their" if many else "the") + " lips with every word (spoken dialogue, not a voice-over or inner monologue); "
            "while speaking, " + ("each speaker" if many else "the speaker") + " stays where they are in <Picture 1>, "
            "turns the face toward the person they talk to (t391u: not toward the camera), and keeps the mouth visible and "
            "uncovered, with no hand "
            "or hair in front of it; " + names[0] + " is already inside the frame at 0.0 s with the face and mouth "
            "visible (no walking in, no turning around first), and a hand near a speaker's mouth in "
            "<Picture 1> lowers in the first instant; the actions in the description happen while they say their lines.")


def h3_speech_pace_line(speed: float, seconds: float, silent_seconds: float = 0.0) -> str:
    """t151u: 不加音频时让模型说快一点（导入时按同一档放慢还原）。没有句号，Strata 原样保留。
    t453u: 有单独动作拍时写明「台词加上约 X 秒的单独动作」一起放进这段长度，动作拍不缩短、不跳过。"""
    line = _h3_speech_pace_line(speed, seconds)
    if silent_seconds and float(silent_seconds) > 0:  # t456u: 动作拍占满，讲话压进剩下的秒数
        n = round(float(seconds or 0))
        rest = max(0.0, float(seconds or 0) - float(silent_seconds))
        line = line.replace(
            f"so that all the lines fit into the {n:d} seconds;",
            f"so that all the lines fit into the {rest:.1f} seconds left after the silent action beats, which keep "
            f"their full {_sec_text(float(silent_seconds))} s of closed-lips action and are not spoken;")
    return line


def _h3_speech_pace_line(speed: float, seconds: float) -> str:
    x = 1.0 / max(0.5, float(speed or 1.0))
    if x < 1.08:  # t219u: 几乎原速时不说 fast，免得提前说完又重复补时间
        return (f"Speech pace: everyone speaks at a natural, steady conversational speed (about {x:.2f} times normal) "
                f"with short pauses, so that all the lines fit into the {round(float(seconds or 0)):d} seconds; "
                "each line is said only once and the lip movements stay exactly in sync with the speech.")
    return (f"Speech pace: everyone speaks fast, about {x:.2f} times normal conversational speed, brisk and clear "
            f"with only very short pauses, so that all the lines fit into the {round(float(seconds or 0)):d} seconds; "
            "each line is said only once and the lip movements stay exactly in sync with this faster speech.")


_CLOTHES_RE = re.compile(r"穿|袍|衣|衫|裙|服|褂|戴|冠|巾|帽|robe|dress|shirt|coat|gown|hat|cap", re.I)


def h3_speaker_cue(row: dict, note: str = "") -> str:
    """t489u: 每句台词前认人的短提示：'on the right, 穿團花錦緞長袍戴方巾'。
    位置只从 Speaker map 里这个人的描述（note）和 actor 括号里找（t223u：actor 才是位置的依据）；衣着用 actor 括号里写衣服的那一小句。"""
    import project_manager

    body, motion = project_manager.split_actor_motion((row or {}).get("body") or "")
    side = ""
    for src in (note, motion):
        tok = speaker_side_token(src)  # t222u 的左 / 右读法
        if tok:
            side = "on the left" if tok == "L" else "on the right"
            break
    clothes = ""
    for clause in re.split(r"[，,；;。]+", str(motion or "")):
        clause = clause.strip(" （）()")
        if clause and _CLOTHES_RE.search(clause):
            clothes = clause[:40]
            break
    return ", ".join(x for x in (side, clothes) if x)


LINE_CHECK_PREFIX = "Line check "
_WEARING_RE = re.compile(r"\b(wearing|dressed in|in a) ([^,;.()]{3,60})", re.I)


def _note_wearing(note: str) -> str:
    """Strata 看图写的描述里讲衣服的那一小段：'wearing a blue robe and a tall black scholar's cap'。"""
    m = _WEARING_RE.search(str(note or ""))
    return (m.group(1).lower() + " " + m.group(2).strip()) if m else ""


def speaker_line_checklist(rows, turns, notes: dict | None = None, pictures: dict | None = None, *,
                           voices: dict | None = None, timbres: dict | None = None) -> list:
    """t490u（Tom）：逐句定位说话人。每一句先在画面里通过肖像 / 位置 / 衣着找到说这句的人，只有他说，别人闭嘴；
    下一句重新找人；相邻两句是不同的 (S#) 时绝不并给同一个人。
    返回几句英文（每句以 'Line check ' 开头、只有结尾一个句号，Strata 打磨后按原文换回）。
    台词本身不再抄一遍（抄了模型会念两遍），只写第几句、(S#)。一个人说的场景不写。"""
    rows = [r for r in rows or [] if isinstance(r, dict)]
    turns = list(turns or [])
    ids = [tr[0] for tr in turns]
    if not rows or len(turns) < 2 or len(set(ids)) < 2 or any(not (1 <= n <= len(rows)) for n in ids):
        return []
    voices = scene_voice_map(rows) if voices is None else voices
    timbres = scene_voice_timbres(rows, voices) if timbres is None else timbres
    total = len(turns)
    names = {k: _speaker_identity(r)[0] for k, r in enumerate(rows, 1)}

    def clean(text: str) -> str:
        return re.sub(r"\.(\s)", r",\1", str(text or "")).strip().rstrip(".")

    out = []
    for i, tr in enumerate(turns, 1):
        n = tr[0]
        mono = bool(tr[4]) if len(tr) > 4 else False
        row = rows[n - 1]
        sex = _speaker_sex_word(row)
        he, his = ("she", "her") if sex == "FEMALE" else ("he", "his") if sex == "MALE" else ("they", "their")
        note = (notes or {}).get(n, "")
        look = "; ".join(x for x in (h3_speaker_cue(row, note), _note_wearing(note)) if x)
        pic = (pictures or {}).get(n)
        match = (f"matched by face and clothes to {his} portrait <Picture {pic}>" if pic
                 else f"matched by face, clothes and place to {his} entry in the actor list")
        voice = f"in {his} own voice" + (f", {timbres[n]}" if timbres.get(n) else "") + (
            f" (voice {voices[n]})" if voices.get(n) else "")
        quiet = [f"{names[k]} (S{k})" for k in range(1, len(rows) + 1) if k != n]
        silent = (" and ".join(quiet) + (" keeps" if len(quiet) == 1 else " keep")
                  + " the mouth closed and stays silent") if quiet else ""
        says = (f"only {he} says line {i} as an inner voice with the mouth closed" if mono
                else f"only {he} speaks line {i}, with {his} own lips moving")
        sent = (f"{LINE_CHECK_PREFIX}{i} of {total}: before line {i}, find {names[n]} (S{n}) in the frame"
                + (f" ({clean(look)})" if look else "") + f", {match}; {says}, {voice}"
                + (f"; {silent}" if silent else "") + "; then look for the speaker again for the next line.")
        out.append(sent)
    seq = " → ".join(f"line {i} {names[tr[0]]} (S{tr[0]})" for i, tr in enumerate(turns, 1))
    out.append(f"{LINE_CHECK_PREFIX}rule: every line is spoken only by the person found for it; two neighbouring "
               "lines with different (S) ids are two different people with two different voices and are never "
               "merged into one person's speech, and the next speaker starts only after the previous line ends: "
               f"{seq}.")
    return out


def _h3_dialogue_sentences(rows, turns, *, lang: str, audio_mode: str, notes: dict, timeline: list,
                           single_inner: bool = False) -> list:
    """t150u / t241u: 每句台词写清楚谁在说、谁闭嘴；自言自语句无口型。(S#) = actor 第 # 个人。
    t489u: 同一场两人声音不同（scene_voice_map）；后面每一句也带上认人的位置 / 衣着（h3_speaker_cue）。"""
    verb = "sings" if audio_mode == "sing" else "says"
    seen, out = set(), []
    voices = scene_voice_map(rows)
    timbres = scene_voice_timbres(rows, voices)  # t490u
    cues = {k: h3_speaker_cue(r, (notes or {}).get(k, "")) for k, r in enumerate(rows, 1)}
    for i, tr in enumerate(turns):
        n, _name, _ident, text = tr[0], tr[1], tr[2], tr[3]
        mono = bool(tr[4]) if len(tr) > 4 else False
        sid = f"(S{n})"
        ok = 1 <= n <= len(rows)
        nm = _speaker_identity(rows[n - 1])[0] if ok else f"Speaker {n}"
        others = [f"{_speaker_identity(r)[0]} (S{k})" for k, r in enumerate(rows, 1) if k != n]
        gender = (_speaker_identity(rows[n - 1])[1] or "").lower() if ok else ""
        self_pronoun = "herself" if ("woman" in gender or "female" in gender or "girl" in gender) else "himself"
        if n not in seen and ok:
            who = _h3_speaker_phrase(rows[n - 1], voices.get(n), timbres.get(n, ""))
            note = clean_speaker_note((notes or {}).get(n, ""))
            if note:
                nm_at = who.find(nm)
                cut = nm_at + len(nm) if nm_at >= 0 else len(who)
                who = who[:cut] + f" ({note})" + who[cut:]
            if mono and audio_mode != "sing":
                who_s = (f"{who} {sid} speaks to {self_pronoun} as self-talk / inner monologue "
                         f"(not interacting with anyone; mouth closed, NO lip sync)")
            else:
                who_s = f"{who} {sid} {verb}"
        else:
            if audio_mode == "sing":
                who_s = f"{nm} {sid} sings on"
            elif mono:
                who_s = (f"{nm} {sid} in the next separate section speaks to {self_pronoun} "
                         f"(inner monologue; mouth closed, NO lip sync)")
            else:
                nxt = "answers" if i and turns[i - 1][0] != n else "says"
                cue = cues.get(n, "") if ok else ""
                if ok and timbres.get(n):  # t490u: 后面每一句也写这个人自己的音色
                    cue = "; ".join(x for x in (cue, f"own {timbres[n]} voice") if x)
                who_s = f"{nm}" + (f" ({cue})" if cue else "") + f" {sid} {nxt} in the next separate section"
        seen.add(n)
        when = ""
        if timeline and i < len(timeline) and audio_mode in ("talk", "none"):
            a, b, _k = timeline[i]
            when = f"from {a:.1f} s to {b:.1f} s"
        quiet = ""
        after = ""
        if others and audio_mode != "sing":
            if single_inner and mono:
                after = (
                    " " + " and ".join(others)
                    + (" stays" if len(others) == 1 else " stay")
                    + " visible in the picture, may act or interact silently with closed lips, "
                    + "and never speaks, repeats, or echoes this line."
                )
            else:
                quiet = "while " + " and ".join(others) + (" listens" if len(others) == 1 else " listen") + " with closed lips"
        prev_mono = bool(turns[i - 1][4]) if i and len(turns[i - 1]) > 4 else False
        if mono and audio_mode != "sing":
            lead = "".join(x + ", " for x in (when, quiet) if x)
            lead = (lead + "no lip sync on this self-talk line, ") if lead else "no lip sync on this self-talk line, "
        elif i and turns[i - 1][0] != n and audio_mode != "sing":
            if prev_mono:
                lead = f"then lip sync begins on {nm}" + (f" {when}" if when else "") + ", " + (
                    f"and {quiet}, " if quiet else "")
            else:
                lead = f"then the lip movement switches to {nm}" + (f" {when}" if when else "") + ", " + (
                    f"and {quiet}, " if quiet else "")
        else:
            lead = "".join(x + ", " for x in (when, quiet) if x)
        body = who_s
        tag = "Chinese" if "Chinese" in str(lang) else lang
        sent = f"{lead}{body}: <d>[{tag}] {text}</d> The picture does not write this line.{after}"
        out.append(sent[0].upper() + sent[1:])
    return out


def h3_speaker_map_line(rows, notes: dict | None = None, pictures: dict | None = None, *, inner_vo: bool = False, mixed_mono: bool = False, audible_ids=None) -> str:
    """t150u: 'Speaker map: (S1) is 姊姊, the young woman (…) shown in <Picture 2>; …'（没有句号，Strata 原样保留）。"""
    if not rows:
        return ""
    parts = []
    for k, r in enumerate(rows, 1):
        name, ident, _tone = _speaker_identity(r)
        note = clean_speaker_note((notes or {}).get(k, ""))
        bit = f"(S{k}) is {name}" + (f", the {ident}" if ident else "") + (f" ({note})" if note else "")
        if (pictures or {}).get(k):
            bit += f", identified in <Picture 1> by the portrait <Picture {pictures[k]}>"  # t340u: 只认人，不是镜头
        parts.append(bit)
    ident = ("; <N> and <Ns> map to the identical actor N / (S)N "
             "(the letter s is speech mode, not another person, seat, costume, or portrait)")
    if inner_vo:
        mouth = ("; every thought line belongs only to the person with its (S) id and is that person's own inner voice; "
                 "the mouth does not move")
    elif mixed_mono:
        mouth = ("; every spoken line belongs only to the person with its (S) id; "
                 "only that person's mouth moves on interactive <N> lines; "
                 "self-talk <Ns> lines keep that same person's mouth closed")
    else:
        mouth = ("; every spoken line belongs only to the person with its (S) id, and only that person's mouth moves"
                 if len(rows) > 1 else "; every spoken line belongs to this person")
    seat = ("; the seat, side (left/right) and clothing in each bracket are authoritative and must match that (S) id in <Picture 1>"
            if len(rows) > 1 else "; the seat, side and clothing in the bracket are authoritative")
    roster = ""
    if audible_ids is not None:
        heard = sorted({int(i) for i in audible_ids})
        silent = [k for k in range(1, len(rows) + 1) if k not in set(heard)]
        if silent or inner_vo:
            n_aud = len(heard)
            who_a = ", ".join(f"S{i}" for i in heard) if heard else "nobody"
            roster = (
                f"; speaking marks alone decide who is audible: this scene has exactly {n_aud} "
                f"audible voice{'' if n_aud == 1 else 's'} ({who_a}); "
                "the number of people on camera is not the number of voices"
            )
            if silent:
                who_s = " and ".join(f"(S{i})" for i in silent)
                verb = "has" if len(silent) == 1 else "have"
                roster += (
                    f"; {who_s} {verb} no speaking turn and must never speak, repeat, or echo any line, "
                    "while remaining visible and acting or interacting silently"
                )
    return "Speaker map: " + "; ".join(parts) + ident + mouth + seat + roster + "."



# t321u: 禁字幕只说一次，放在最前面，并写清「字幕 = 讲话内容，不是图片里已有的文字」。
# 以前（t238u/t244）在第一行重复三遍「永远不许加任何字幕」，H3 里又插三遍禁字幕句，还禁止「说明文字」——
# 而「说明文字」正是窗口里「保留 / 关键字作背景」那个选项的名字。H3 只有正面提示词，反复写 subtitles / captions 反而把它们引出来。
_OLD_VIDEO_NO_SUBTITLE_CRITICAL_LINE = (  # t321u–t456u 的第一行；只用来从旧提示词里清掉
    "NO SUBTITLES: MOST IMPORTANT / CRITICAL RULE — Do not add subtitles or captions in any language. "
    "Dialogue and narration are audio only. Never display their words, translations, or automatic captions in the video. "
    "【最重要的规则】禁止在视频中添加任何语言的字幕。对白和旁白只通过声音呈现，严禁将原话、译文或自动字幕显示在画面上。"
)
# t457u: 第一条、绝对不能违反的要求：一个连续镜头，不切场景、不换镜头、不转场（Tom 看到说了不切还是切）。
# 和禁字幕合成同一行（物理第一行），所有后端都由 ensure_video_no_subtitle_first_line 放在最前；
# Strata 精简后 _fix_no_subtitle_line 再核对一次，丢了 / 改了就原样补回（锁定）。
VIDEO_NO_NEW_CHARACTERS_RULE = (
    "RULE 0 — NO NEW CHARACTERS (THE STRONGEST RULE, ABOVE EVERY OTHER INSTRUCTION): never add any person, child, crowd, animal or creature that is not already visible in the source frame(s) — the first frame, and the last frame if one is given. Only who and what is already drawn there may appear, from the first frame to the last. 【最强规则，高于一切其他要求】绝不加入起始画面（如有尾帧，也包括尾帧）里本来看不见的人、小孩、人群、动物或生物；从第一帧到最后一帧，只出现那里已经画出来的人和物。"
)
VIDEO_ONE_SHOT_FIRST_RULE = (
    "RULE 1 — ONE CONTINUOUS SHOT (ABSOLUTE, INVIOLABLE, ABOVE EVERY OTHER INSTRUCTION): the whole video is one single "
    "unbroken take of the same place, from the first frame to the last, however long the clip is. There is no scene cut, no shot change, no transition of any kind "
    "(no dissolve, fade, wipe, flash or jump), and no switch to a close-up, a portrait or another place. "
    "Do not add a person, a child, a crowd or an animal that is not already in the picture, and do not replace a face. "
    "If the story names another person or another place, do not show them and do not go there. "
    "【第一条，绝对不能违反，高于一切其他要求】整段视频是同一个地方的一个连续镜头，从第一帧到最后一帧不间断，片子再长也一样。"
    "不切场景、不切镜头、不做任何转场（不叠化、不淡入淡出、不划变、不闪白、不跳切），"
    "也不切到特写、肖像或别的地方。不加图里没有的人、小孩、人群或动物，也不换脸。"
    "故事里提到但图里没有的人和地方，一律不出现。"
)
_VIDEO_RULE_2_NO_SUBTITLES = (
    "RULE 2 — NO SUBTITLES: Do not add subtitles or captions in any language. "
    "Dialogue and narration are audio only. Never display their words, translations, or automatic captions in the video. "
    "【第二条】禁止在视频中添加任何语言的字幕。对白和旁白只通过声音呈现，严禁将原话、译文或自动字幕显示在画面上。"
)
# t458u: 第一条跟着视频对话框里「转场」的选择走（不是固定的「不切镜头」）：
# 不转场 / 不转场 · 时间变 = 一个连续镜头；一次转场 / 一次转场 · 时间变 = 恰好一次转场（绝不写「不切」）。
_VIDEO_SHOT_RULES = {
    "still": VIDEO_ONE_SHOT_FIRST_RULE,
        "time": (
        "RULE 1 — ONE CONTINUOUS SHOT, TIME PASSING (ABSOLUTE, INVIOLABLE, ABOVE EVERY OTHER INSTRUCTION): the whole "
        "video is one single unbroken take of the same place, from the first frame to the last, while time and light "
        "change quickly through the clip (time-lapse): the shadows and the light move and the place stays the same. "
        "There is no scene cut, no shot change, "
        "no transition of any kind (no dissolve, fade, wipe, flash or jump), and no switch to a close-up, a portrait "
        "or another place. Do not add a person, a child, a crowd or an animal that is not already in the picture, "
        "and do not replace a face. "
        "【第一条，绝对不能违反，高于一切其他要求】整段视频是同一个地方的一个连续镜头，从第一帧到最后一帧不间断，"
        "时间和光线在片中快速变化（延时）：影子和光在动，地方不变。"
        "不切场景、不切镜头、不做任何转场（不叠化、不淡入淡出、不划变、不闪白、不跳切），"
        "也不切到特写、肖像或别的地方。不加图里没有的人，也不换脸。"
    ),
    "once": (
        "RULE 1 — EXACTLY ONE TRANSITION (ABSOLUTE, INVIOLABLE, ABOVE EVERY OTHER INSTRUCTION): the video makes "
        "exactly one transition, once in the clip — one cut or one short dissolve — and never a second one. "
        "Before it and after it, each part is one continuous take; the light and the time of day stay the same on "
        "both sides. "
        "【第一条，绝对不能违反，高于一切其他要求】整段视频恰好转场一次（一次切换或一次短叠化），绝不能有第二次；"
        "转场前、转场后各是一个连续镜头，两边的光线和时间不变。"
    ),
    "once_time": (
        "RULE 1 — EXACTLY ONE TRANSITION, TIME PASSING (ABSOLUTE, INVIOLABLE, ABOVE EVERY OTHER INSTRUCTION): the "
        "video makes exactly one transition, once in the clip — one cut or one short dissolve — and never a second "
        "one. Before it and after it, each part is one continuous take; time and light may change across the clip. "
        "【第一条，绝对不能违反，高于一切其他要求】整段视频恰好转场一次（一次切换或一次短叠化），绝不能有第二次；"
        "转场前、转场后各是一个连续镜头，时间和光线可以随片子变化。"
    ),
}
# 演进选了「到目标再回原风格」：第一条里写明这是选定的风格变化，不算切镜头 / 转场
_VIDEO_EVOLVE_EXCEPTIONS = {
    "to_style_return": (
        "The style change chosen for this video — the picture gradually becomes the target style, holds that look, "
        "then gradually returns to picture 1's original style, all inside one continuous camera move — keeps the "
        "same place and the same people and does not count as a cut, a shot change or a transition. "
        "（选定的风格演进：画面渐渐变成目标风格，停在那里，再渐渐回到起始图原来的风格，一个镜头里走完；不算切镜头、不算转场。）"
    ),
}


def video_shot_rule(cut: str = "still", evolve: str = "keep") -> str:
    """第一条（绝对优先）：按对话框「转场」选择写镜头怎么处理；来回演进时加一句例外。"""
    key = normalize_video_transition(cut)
    rule = _VIDEO_SHOT_RULES[key]
    exc = _VIDEO_EVOLVE_EXCEPTIONS.get(normalize_video_evolve(evolve), "")
    return rule + (" " + exc.strip() if exc else "")


def video_first_line(cut: str = "still", evolve: str = "keep") -> str:
    """t457u/t458u: 视频提示词的物理第一行 = 第一条（镜头处理，按选择）+ 第二条（禁字幕）。"""
    return VIDEO_NO_NEW_CHARACTERS_RULE + " " + video_shot_rule(cut, evolve) + " " + _VIDEO_RULE_2_NO_SUBTITLES


VIDEO_NO_SUBTITLE_CRITICAL_LINE = video_first_line("still")  # 默认（不转场）
# 首帧和尾帧都有时，不转场不再是「停在这一张图」。
# 慢慢变的只是背景和场景：从首帧连续走到尾帧，不跳、不切到别的场。
# 人物不是慢动作：正常速度或更快，大约 1.5 倍，用丰富的动作演出这一场。
VIDEO_TWO_FRAME_EVOLUTION_RULE = (
    "FIRST-TO-LAST FRAME EVOLUTION (a first frame and a last frame are both given. No transition): "
    "only the background and the place change gradually from <Picture 1> toward <Picture 2>. "
    "If <Picture 1> and <Picture 2> show almost the same background, that background stays essentially still. "
    "If the two backgrounds differ, the background changes slowly and evenly from <Picture 1> toward <Picture 2> "
    "across the whole clip. Land on <Picture 2> as the clip ends. "
    "Do not hold a different opening background and jump to <Picture 2> in the last seconds. "
    "No sudden jump, no abrupt change, no cut, and no switch to another scene. "
    "Do not change to another angle, and do not add anything that is not already in these two stills. "
    "The whole clip stays in the place shown by <Picture 1> and <Picture 2>. "
    "Do not go indoors, do not go to another room, and do not change to another scene. "
    "Keep the same shot size as <Picture 1> and <Picture 2>. Do not push in. Do not turn this into a close-up. "
    "The people are not in slow motion. They act at normal speed or faster, about 1.5 times normal speed, "
    "with rich, clear actions that perform this scene's story. "
    "People may act in the middle, and their place, pose and size gradually return to <Picture 2>. "
    "Start on <Picture 1>. Leave <Picture 1> gradually and develop. "
    "In the last 1 second, the person and the background come back gradually and exactly to <Picture 2>. "
    "The last frame matches <Picture 2> exactly. "
    "The person stays the subject. The whole head stays fully inside the picture and visible for every second. "
    "Do not crop the head. Do not cut the picture at the neck, the chin, or the chest. "
    "Do not follow a hand or a gesture and leave the face out of the frame. "
    "If <Picture 1> and <Picture 2> show the same framing, that framing stays for every second. "
    "This is one continuous shot, not a transition. "
    "（首帧和尾帧都有：不转场。两张图背景几乎一样，背景基本不动。背景不一样，就从首帧慢慢、均匀地变到尾帧，"
    "结尾落到尾帧。不要停在开头不一样的背景、最后几秒再跳过去。不跳、不切、不换角度、不换到别的场，也不加别的东西。"
    "整段都停在首帧和尾帧的地方。不要进到室内，不要换房间，不要换到别的场。镜头大小和这两张图一样，不要推近，不要变成特写。"
    "人物不是慢动作，按正常速度或更快，大约正常速度的 1.5 倍，用丰富、清楚的动作演出这一场的故事。"
    "人物中间可以表演，位置、姿势和大小再逐渐回到尾帧。从首帧出发，逐渐离开首帧去发展。"
    "收尾前 1 秒，人物和背景逐渐、准确地收回尾帧。最后一帧必须正好是尾帧。人一直在画面里，每一秒整颗头和脸都看得见。不要裁掉头，不要切到脖子、下巴或胸口。不要跟着一只手推近，把脸裁出画面。"
    "两张图取景一样，每一秒都保持这个取景。"
    "这是一个连续镜头，不是转场。）"
)
# 基本不动：背景仍从首帧慢慢走到尾帧，人几乎不动。
VIDEO_TWO_FRAME_STILL_RULE = (
    "FIRST-TO-LAST FRAME EVOLUTION (a first frame and a last frame are both given. No transition): "
    "only the background and the place change gradually from <Picture 1> toward <Picture 2>. "
    "If <Picture 1> and <Picture 2> show almost the same background, that background stays essentially still. "
    "If the two backgrounds differ, the background changes slowly and evenly from <Picture 1> toward <Picture 2> "
    "across the whole clip. Land on <Picture 2> as the clip ends. "
    "Do not hold a different opening background and jump to <Picture 2> in the last seconds. "
    "No sudden jump, no abrupt change, no cut, and no switch to another scene. "
    "Do not change to another angle, and do not add anything that is not already in these two stills. "
    "The person stays nearly motionless. <Picture 1> and <Picture 2> show nearly the same person in the same pose. "
    "Arms and hands stay where they are. Do not wave, gesture, or move the hands. "
    "Only a tiny change is allowed, such as a breath or a blink. "
    "Do not move the body or the hands to follow the sound. "
    "The gradual change is the background only. "
    "Start on <Picture 1>. Leave <Picture 1> gradually. "
    "In the last 1 second, come back gradually and exactly to <Picture 2>. "
    "The last frame matches <Picture 2> exactly. "
    "The person stays the subject. The whole head stays fully inside the picture and visible for every second. "
    "Do not crop the head. Do not cut the picture at the neck, the chin, or the chest. "
    "Keep the same shot size as <Picture 1> and <Picture 2>. Do not push in. "
    "This is one continuous shot, not a transition. "
    "（首帧和尾帧都有：两张图背景几乎一样，背景基本不动。背景不一样，背景才慢慢变。人物几乎静止，姿势和首帧、尾帧一样，手停在原处，不要挥手、不要比划。"
    "只允许呼吸或眨眼这样极小的变化。从首帧逐渐离开。收尾前 1 秒逐渐、准确地收回尾帧，最后一帧必须正好是尾帧。"
    "人一直在画面里，每一秒整颗头和脸都看得见。不要裁掉头，不要切到脖子、下巴或胸口。镜头大小和这两张图一样，不要推近。"
    "不跳、不切、不换角度，也不加别的东西。这是一个连续镜头，不是转场。）"
)
STILL_DEVELOP_MARK = "Development: almost still."
_STILL_PEOPLE_SWAPS = (
    ("The people are not in slow motion. They act at normal speed or faster, about 1.5 times normal speed, "
     "with rich, clear actions that perform this scene's story.",
     "The person stays nearly motionless, in the same pose as the first picture and the last picture. "
     "Arms and hands stay where they are. Do not wave, gesture, or move the hands."),
    ("The people are not in slow motion. They act at normal speed or faster, about 1.5 times normal speed, "
     "with rich, clear actions that perform this scene.",
     "The person stays nearly motionless, in the same pose as the first picture and the last picture. "
     "Arms and hands stay where they are. Do not wave, gesture, or move the hands."),
    ("They are not in slow motion. They act at normal speed or faster, about 1.5 times normal speed, with rich actions.",
     "The person stays nearly motionless. Hands stay where they are. Do not wave or gesture."),
    ("The people are not in slow motion. They act at normal speed or faster, about 1.5 times normal speed, "
     "with rich actions that perform this part of the story.",
     "The person stays nearly motionless, in the same pose in Picture 1 and Picture 2. "
     "Hands stay where they are. Do not wave or gesture."),
    ("The people are not in slow motion: they act at normal speed or faster, "
     "about 1.5 times normal speed, with rich, clear actions.",
     "The person stays nearly motionless. Hands stay where they are. Do not wave or gesture."),
    ("The people are not in slow motion: they act at normal speed or faster, about 1.5 times normal speed, "
     "with rich actions that perform this scene.",
     "The person stays nearly motionless, in the same pose as the first picture and the last picture. "
     "Hands stay where they are. Do not wave or gesture."),
    ("The people are not in slow motion: they act at normal speed or faster, about 1.5 times normal speed.",
     "The person stays nearly motionless. Hands stay where they are. Do not wave or gesture."),
    ("The people act at normal speed or faster, not in slow motion.",
     "The person stays nearly motionless. Hands stay where they are."),
    ("perform this scene with rich actions at normal speed or faster, about 1.5 times normal speed. "
     "They are not in slow motion.",
     "stay nearly motionless, with hands where they are and no waving or gesturing."),
    ("performs this scene with rich actions at normal speed or faster, about 1.5 times normal speed.",
     "stays nearly motionless, with hands where they are and no waving or gesturing."),
    ("with rich actions at normal speed or faster, about 1.5 times normal speed.",
     "and stay nearly motionless, with hands where they are and no waving or gesturing."),
    ("用丰富的动作按正常速度或更快演出这一场。",
     "人物几乎静止，手停在原处，不要挥手。"),
    ("人物不是慢动作，按正常速度或更快，大约正常速度的 1.5 倍，用丰富、清楚的动作演出这一场的故事。",
     "人物几乎静止，姿势和首帧、尾帧一样，手停在原处，不要挥手、不要比划。"),
    ("人物不是慢动作，按正常速度或更快，大约 1.5 倍。",
     "人物几乎静止，手停在原处。"),
    ("人物不是慢动作，按正常速度或更快，大约 1.5 倍，用丰富的动作演出这一段故事。",
     "人物几乎静止，姿势和首帧、尾帧一样，手停在原处。"),
    ("人物按正常速度或更快，不是慢动作。",
     "人物几乎静止，手停在原处。"),
    ("may only make small natural movements (a nod, a glance, a gesture)",
     "stay nearly motionless, with hands where they are and no waving or gesturing"),
    ("Any change is slow, small and local (faces, hands, hair, cloth, light), never the whole scene.",
     "The person stays nearly motionless. Hands stay where they are. Only the background may change."),
    ("keep their lips closed and act through small natural movements.",
     "keep their lips closed and stay nearly motionless, with hands where they are."),
    ("只做小动作",
     "几乎静止，手停在原处"),
    ("只有缓慢的局部变化，不换整个场景。",
     "人物几乎不动，只有背景可以慢慢变。"),
)


def prompt_wants_still(prompt: str) -> bool:
    return STILL_DEVELOP_MARK in str(prompt or "")


def apply_still_people(prompt: str) -> str:
    """基本不动：把「人物可以快动」换成「人几乎不动」。背景慢慢变的句子留着。"""
    text = str(prompt or "")
    for old, new in _STILL_PEOPLE_SWAPS:
        text = text.replace(old, new)
    return text


def video_first_line_for(cut: str = "still", evolve: str = "keep", two_frames: bool = False,
                         still: bool = False) -> str:
    """t283: 首帧 + 尾帧且选了不转场（或只让时间光线变）→ 第一条换成首帧→尾帧的缓慢演变；其余照旧。
    still：基本不动。背景仍慢慢变，人几乎不动。"""
    key = normalize_video_transition(cut)
    if two_frames and key in ("still", "time"):
        rule = VIDEO_TWO_FRAME_STILL_RULE if still else VIDEO_TWO_FRAME_EVOLUTION_RULE
        rule += " " + VIDEO_LAST_FRAME_RETURN_RULE + " " + VIDEO_NO_TRANSITION_PLACE_RULE
        if key == "time":
            rule += " Time and light may also change gradually through the clip, then return to the time and light of the last frame. （时间和光线也可以随片子渐渐变化，最后回到尾帧的时间和光线。）"
        exc = _VIDEO_EVOLVE_EXCEPTIONS.get(normalize_video_evolve(evolve), "")
        rule = rule + (" " + exc.strip() if exc else "")
        return VIDEO_NO_NEW_CHARACTERS_RULE + " " + rule + " " + _VIDEO_RULE_2_NO_SUBTITLES
    if two_frames and key in ("once", "once_time"):
        rule = video_shot_rule(cut, evolve)
        rule = rule.replace("and never a second one.",
                            "and that one transition goes to the scene and the situation that help the ending match the last frame.")
        rule = rule.replace("绝不能有第二次", "这一次转到有利于最后收到尾帧的场面和状况")
        rule = rule + " " + VIDEO_LAST_FRAME_RETURN_RULE + " " + VIDEO_TRANSITION_TOWARD_LAST_RULE
        return VIDEO_NO_NEW_CHARACTERS_RULE + " " + rule + " " + _VIDEO_RULE_2_NO_SUBTITLES
    return video_first_line(cut, evolve)


_VIDEO_FIRST_LINES = {}
for _c, _l in VIDEO_FLOW_TRANSITION_CHOICES:
    for _e in ("keep",) + tuple(_VIDEO_EVOLVE_EXCEPTIONS):
        _VIDEO_FIRST_LINES[video_first_line(_c, _e)] = (_c, _e)
        _VIDEO_FIRST_LINES[video_first_line_for(_c, _e, True)] = (_c, _e)
        _VIDEO_FIRST_LINES[video_first_line_for(_c, _e, True, still=True)] = (_c, _e)
# 上一版首尾帧第一行：整段画面都写得很慢。发送旧提示词时换成现在这一行。
_OLD_TWO_FRAME_EVOLUTION = (
    "FIRST-TO-LAST FRAME EVOLUTION (a first frame and a last frame are both given, so 不转场 / no-transition does not "
    "apply): animate strictly from the first frame to the last frame. The picture evolves very slowly, smoothly and "
    "gradually from <Picture 1> toward <Picture 2> across the whole length of the clip. "
    "Leave <Picture 1> at once. By the middle the picture already looks partway to <Picture 2>. "
    "Land on <Picture 2> as the clip ends. Do not hold <Picture 1> for most of the clip and jump to <Picture 2> "
    "in the last seconds. No sudden jump, no abrupt change and no cut. This evolution is one "
    "continuous shot, not a transition. "
    "（首帧和尾帧都有：不转场不适用。从一开始就离开首帧，往尾帧均匀地走，放到中间已经走出一段，"
    "结尾才落到尾帧。不要一直停在首帧、最后几秒再跳过去。不突然跳变、不切。这是一个连续镜头，不是转场。）"
)
_OLD_TWO_FRAME_FIRST = {}
for _c, _extra in (("still", ""), ("time", " Time and light may also change gradually through the clip. （时间和光线也可以随片子渐渐变化。）")):
    for _e in ("keep",) + tuple(_VIDEO_EVOLVE_EXCEPTIONS):
        _rule = _OLD_TWO_FRAME_EVOLUTION + _extra
        _exc = _VIDEO_EVOLVE_EXCEPTIONS.get(_e, "")
        _rule = _rule + (" " + _exc.strip() if _exc else "")
        _OLD_TWO_FRAME_FIRST[VIDEO_NO_NEW_CHARACTERS_RULE + " " + _rule + " " + _VIDEO_RULE_2_NO_SUBTITLES] = (_c, _e)
_VIDEO_FIRST_LINES.update(_OLD_TWO_FRAME_FIRST)
_VIDEO_FIRST_LINES_LONGEST = tuple(sorted(_VIDEO_FIRST_LINES, key=len, reverse=True))


def is_video_first_line(line: str) -> bool:
    """t458u: 这一行是不是某一种第一行（任一转场选择）。"""
    return str(line or "").strip() in _VIDEO_FIRST_LINES


def video_first_line_of(prompt: str) -> str:
    """t458u: 提示词里已有的第一行（第一行优先，否则正文里出现的第一种）；没有返回 ""。"""
    text = prompt or ""
    first = text.strip().split("\n", 1)[0].strip()
    if first in _VIDEO_FIRST_LINES:
        return first
    hits = [(text.find(l), l) for l in _VIDEO_FIRST_LINES_LONGEST if l in text]
    return min(hits)[1] if hits else ""


def video_first_line_cut(prompt: str) -> str:
    """t458u: 提示词第一行写的转场选择（still / time / once / once_time）；没有第一行返回 ""。"""
    line = video_first_line_of(prompt)
    return _VIDEO_FIRST_LINES[line][0] if line else ""
# t321u: 「保留 / 关键字作背景」时的第二条说明：要留的字只是起始图里本来就有的几个场景关键字。
IMAGE_TEXT_KEEP_CHOICES = ("keep", "keywords")
# t369u: 以前写「the only words are … the scene's keywords」，模型 / Strata 会去 visual、讲话里找关键字往画面上加。
# 现在写清：只是起始图里已经嵌在背景里的字——保留、不删、可以灵动；绝不新加任何字。
# t398u: 再强调：关键字只描述起始图里已经看得见的东西；有的才保持；图里没有的一律不加；模型 / Strata 不得添加关键字。
VIDEO_IMAGE_KEYWORDS_RULE = (
    "Image keywords: the keywords only describe lettering already drawn in the start picture "
    "(for example a keyword already set into the background); keep those as they are and they are never erased; "
    "they may gently come alive with the scene (a soft glow, shimmer, sway or light "
    "moving across it) while keeping the same characters in the same place. "
    "Anything in the keywords that is not already visible in the start picture must not be added. "
    "Nothing new appears. No new text is ever added: no word is taken from the visual description, the speaking lines "
    "or the scene title and put on screen; the speaking lines stay in the voice and are not drawn as letters; "
    "if the start picture has no lettering, the video has none. "
    "（关键字作背景 = 只描述起始图里已经看得见、已经嵌在背景里的关键字：保留、不删除，可以灵动起来；"
    "关键字里有但图里没有的，一律不加；绝不再加任何字，不从场景描述或讲话里取字加到画面上；"
    "图里本来没有字，视频里就没有字。）"
)
VIDEO_IMAGE_KEYWORDS_PREFIX = "Image keywords:"

# t369u: 画风锁定（Grok / Gemini / MiniMax 都写；Strata 精简后原样补回）。选了三维卡通，视频就一直是三维动画，绝不变成写实。
ART_STYLE_LOCK_PREFIX = "Art style lock:"
ART_STYLE_NO_REAL_MARK = "it never turns into live-action, photorealistic or real-camera footage"
_ART_STYLE_EN = (  # (匹配词, 英文画风名, 是否「绝不写实」)
    (("pixar", "三维卡通", "cartoon", "3d"), "3D animation (Pixar-style 3D animated cartoon, CGI)", True),
    (("chinese-painting", "chinese painting", "中国画"), "Chinese ink-and-wash painting animation", True),
    (("watercolor", "水彩"), "watercolor painting animation", True),
    (("oil-painting", "oil painting", "油画"), "oil painting animation", True),
    (("ink-comic", "ink comic", "连环画"), "black-and-white ink comic animation", True),
    (("claymation", "黏土"), "claymation (clay stop-motion animation)", True),
    (("anime", "动漫", "2d"), "2D anime animation", True),
    (("vintage", "复古"), "vintage film look", False),
    (("magical", "魔幻"), "magical realism", False),
)


def video_art_style_en(style: str) -> tuple:
    """t369u: 画风标签 → (英文画风名, 是否非写实画风)。'三维卡通 (Pixar-Art-Cartoon)' → ('3D animation (…)', True)。"""
    st = str(style or "").strip()
    low = st.lower()
    if not st or "写实" in st or "寫實" in low or "realistic" in low:
        return "realistic live-action", False
    for keys, en, stylized in _ART_STYLE_EN:
        if any(k in low for k in keys):
            return en, stylized
    eng = st[st.rfind("(") + 1:st.rfind(")")].strip() if ("(" in st and st.rstrip().endswith(")")) else st
    return (eng or st), not any(w in low for w in ("photo", "film", "realism", "real"))


def video_art_style_lock_rule(style: str, pic: str = "the start picture") -> str:
    """t369u: 「Art style lock:」一句：整段视频保持起始图原来的画风，并写明所选画风（非写实时绝不变写实）。"""
    st = str(style or "").strip() or "写实 (Realistic)"
    en, stylized = video_art_style_en(st)
    short = en.split(" (")[0]
    if stylized:
        return (f"{ART_STYLE_LOCK_PREFIX} the whole video keeps the exact art style of {pic}: {en}, the selected "
                f"style {st}. Every frame stays {short} with the same rendering, colours, shading, textures and "
                f"character design as the first frame; {ART_STYLE_NO_REAL_MARK}, and real places and people are "
                f"shown in that same {short} style. （画风锁定：整段视频保持起始图原来的画风——{st}；每一帧都一样，"
                f"绝不变成写实 / 真人实拍。）")
    return (f"{ART_STYLE_LOCK_PREFIX} the whole video keeps the exact look of {pic}: {en}, the selected style {st}; every frame keeps "
            f"the same rendering, colours and lighting style as the first frame, with no restyling. "
            f"（画风锁定：整段视频保持起始图原来的画风——{st}，不改画风。）")

# t382u: 说话人切换时视频不能跳到说话人的肖像 / 单人镜头。整段一直在基础画面（起始图）里：
# 说话的人在原位置 lip sync，不说话的人闭嘴（可以做小动作），只有缓慢的局部变化。Grok / Gemini / MiniMax 都写；
# Strata 精简后原样补回（restore_video_locked_rules），多写了切镜头的词就不通过（added_cut_words）。
VIDEO_ONE_SHOT_PREFIX = "One base shot:"


def video_camera_holds(camera: str, cut: str) -> bool:
    """不转场（或只让时间光线变）而且运镜是默认。镜头仍可以在这一张图里慢慢转，只是不许换场景。"""
    return (normalize_video_camera(camera) == "none"
            and normalize_video_transition(cut, camera) in ("still", "time"))


def video_one_shot_rule(pic: str = "the start picture", speaking: bool = True, cut: str = "still",
                         toward_last: bool = False, hold_camera: bool = False) -> str:
    """t422u: speaking=False（没有讲话 / 只让图动起来）时不写「谁说话谁对口型」那段，只写没人说话、闭嘴、小动作。
    t458u: 跟对话框「转场」选择一致：一次转场时写明那一次是唯一例外；时间变时光线和时间可以快速变化。
    toward_last: 选了尾帧。整段从首帧均匀走到尾帧，不要停在首帧、最后一刻才跳。
    hold_camera: 对话框是「不转场」且运镜为默认。镜头保持不动，不再写可以慢慢移动。"""
    text = _video_two_frame_rule_base(speaking) if toward_last else _video_one_shot_rule_base(pic, speaking)
    key = normalize_video_transition(cut)
    if key in ("time", "once_time"):
        text = text.replace("The light may shift softly without changing the time of day",
                            "and time and light change quickly through the clip (time-lapse) while the place stays the same")
        text = text.replace("光线可以柔和变化", "时间和光线可以快速变化（延时）、地方不变")
    if key in ("once", "once_time"):
        if toward_last:
            text = text.replace("but the video never cuts, never switches shots",
                                "but apart from the transition away and the transition back to the last frame, the video never cuts, never switches shots")
            text = text.replace("但绝不切镜头、绝不换场景", "但除了离开的那一次转场和回到尾帧的那一次转场，绝不切镜头、绝不换场景")
        else:
            text = text.replace("but the video never cuts, never switches shots",
                                "but apart from the one transition that RULE 1 allows, the video never cuts, never switches shots")
            text = text.replace("但绝不切镜头、绝不换场景", "但除了第一条允许的那一次转场，绝不切镜头、绝不换场景")
    if toward_last:
        text += " " + VIDEO_LAST_FRAME_RETURN_RULE
    return text  # t283: 基础画面句不再提镜头怎么动；镜头只按运镜那一句（默认 = 固定不动）


def _video_two_frame_rule_base(speaking: bool) -> str:
    """选了首帧和尾帧：整段从首帧一点点走到尾帧。仍是一个镜头，不切到肖像。"""
    text = (f"{VIDEO_ONE_SHOT_PREFIX} the clip starts on <Picture 1> and ends on <Picture 2>. "
            f"Only the background and the place change gradually and evenly toward <Picture 2> across the whole length, "
            f"so the middle already looks partway between them. The background lands on <Picture 2> as the clip ends. "
            f"Do not hold the opening background until the last moment and then jump. The background change is even, "
            f"continuous and never sudden. The people are not in slow motion: they act at normal speed or faster, "
            f"about 1.5 times normal speed, with rich, clear actions. "
            f"People and background both arrive at <Picture 2> smoothly. "
            f"The light may shift softly without changing the time of day, but the video never cuts, never switches shots "
            f"or scenes, never zooms in to one face, and never cuts to a portrait, a close-up or a single-person shot. ")
    if speaking:
        text += ("Each person speaks while the background travels that path: the speaker's lips move in sync with their line, and "
                 "everyone who is not speaking keeps the mouth closed and still acts at normal speed or faster. "
                 "When two or more people talk, they talk with each other inside this same continuous shot. ")
        tail = "谁说话谁对口型，不说话的人闭嘴，动作仍按正常速度或更快。）"
    else:
        text += ("Nobody speaks: anyone already in the shot keeps the mouth closed and performs this scene "
                 "with rich actions at normal speed or faster, about 1.5 times normal speed. ")
        tail = "没有人说话，图里的人闭嘴，用丰富的动作按正常速度或更快演出这一场。）"
    text += ("（基础画面：只有背景从首帧均匀、连续地走到尾帧，中间已经能看出在往尾帧走，结尾落到尾帧。"
             "不要停在开头的背景、最后一刻才跳过去。人物不是慢动作，按正常速度或更快，大约 1.5 倍。"
             "光线可以柔和变化，但绝不切镜头、绝不换场景、绝不推到一个人的脸、绝不切到肖像或单人特写；" + tail)
    return text


def _video_one_shot_rule_base(pic: str, speaking: bool) -> str:
    if not speaking:
        return (f"{VIDEO_ONE_SHOT_PREFIX} the whole video stays inside the base scene of {pic} from the first frame to the "
                f"last: the same place, background and anyone already in it stay in view, each at about the size and "
                f"place they have in {pic}. The light may shift softly without changing the time of day, but the video never "
                f"cuts, never switches shots or scenes, never zooms in to one face, and never cuts to a portrait, a "
                f"close-up or a single-person shot. Nobody speaks: anyone already in {pic} keeps the mouth closed and may "
                f"only make small natural movements (a nod, a glance, a gesture). "
                f"Any change is slow, small and local (faces, hands, hair, cloth, light), never the whole scene. "
                f"（基础画面：整段一直在原来的基础画面里，场景和图里本来有的人一直在画面里、大小和位置跟起始图一样；"
                f"光线可以柔和变化，但绝不切镜头、绝不换场景、绝不推到一个人的脸、"
                f"绝不切到任何人的肖像或单人特写；没有人说话，图里本来有的人闭嘴，只做小动作；"
                f"只有缓慢的局部变化，不换整个场景。）")
    # t391u: 摄像机可以慢慢移动 / 转动 / 调整方位，光线可以柔和变化；场景和人一直在画面里、人物大小和位置跟起始图一样，
    # 绝不推到一个人的脸、绝不切到肖像。不点名任何物品（t390u）。
    return (f"{VIDEO_ONE_SHOT_PREFIX} the whole video stays inside the base scene of {pic} from the first frame to the "
            f"last: the same place, background and people stay in view, each person at about the size and place they "
            f"have in {pic}. The light may shift softly without changing the time of day, but the video never cuts, never "
            f"switches shots or scenes, never zooms in to one face, and never cuts to a portrait, a close-up or a "
            f"single-person shot of whoever is speaking. Each "
            f"person speaks right where they are in {pic}: the speaker's lips move in sync with their line, and "
            f"everyone who is not speaking keeps the mouth closed and may only make small natural movements (a nod, "
            f"a glance, a gesture). When two or more people talk, they talk with each other inside this same frame. "
            f"Any change is slow, small and local (faces, hands, hair, cloth, light), never the whole scene. "
            f"（基础画面：整段一直在原来的基础画面里，场景和人一直在画面里、人物大小和位置跟起始图一样；"
            f"光线可以柔和变化，但绝不切镜头、绝不换场景、绝不推到一个人的脸、"
            f"绝不切到任何人的肖像或单人特写；谁说话谁在画面里原位置对口型，不说话的人闭嘴，可以做小动作；"
            f"只有缓慢的局部变化，不换整个场景。）")


_CUT_WORDS = ("cut to", "cuts to", "cutting to", "cutaway", "cut away", "jump cut", "hard cut", "[shot 2]",
              "shot 2", "next shot", "new shot", "switches to", "switch to", "scene change", "change of scene",
              "close-up of", "closeup of", "portrait shot", "single shot of", "solo shot", "reverse shot",
              "shot-reverse-shot", "切到", "切换到", "切镜", "特写镜头", "肖像镜头")


def added_cut_words(original: str, polished: str) -> str:
    """t382u: 原文有「One base shot:」时，Strata 多写了切镜头 / 切到肖像类的词就返回那个词（不通过）。"""
    if VIDEO_ONE_SHOT_PREFIX not in (original or ""):
        return ""
    if video_first_line_cut(original) in ("once", "once_time"):  # t458u: 用户选了一次转场，切镜头的词不算违规
        return ""

    def _body(s: str) -> str:
        s = s or ""
        for prefix in (VIDEO_ONE_SHOT_PREFIX,):
            sp = _rule_span(s, prefix)
            while sp:
                s = s[:sp[0]] + " " + s[sp[1]:]
                sp = _rule_span(s, prefix)
        for rule in _PORTRAIT_RULES:
            s = s.replace(rule, " ")
        return s.lower()

    lo, lp = _body(original), _body(polished)
    for w in _CUT_WORDS:
        if lp.count(w) > lo.count(w):
            return w
    return ""


def restore_one_shot_rule(original: str, polished: str) -> str:
    """t382u: 「One base shot:」那句 Strata 改了 / 丢了就换回原句，恰好一次。"""
    return _restore_rule(original, polished, VIDEO_ONE_SHOT_PREFIX)


# t388u/t390u: 视频里手上的东西会变、会凭空多出来或消失。整段视频里起始图的所有东西都不变：空手一直空手，
# 拿着东西的手一直拿着同一件。t390u: 规则里一个具体物品都不点名（点了名模型反而会把它画出来）。
# Grok / Gemini / MiniMax 都写；Strata 精简后原样补回（restore_video_locked_rules），丢了 validate 不通过。
VIDEO_PROPS_LOCK_PREFIX = "Objects lock:"


def video_props_lock_rule(pic: str = "the start picture", toward_last: bool = False) -> str:
    if toward_last:
        return (f"{VIDEO_PROPS_LOCK_PREFIX} objects travel from how they are in <Picture 1> to how they are in <Picture 2>, "
                f"changing gradually across the whole clip. Something only in <Picture 2> comes in along the way; something only "
                f"in <Picture 1> leaves along the way. Nothing appears or vanishes in the last moment, and nothing is added that "
                f"is in neither picture. "
                f"（物品：东西从首帧的样子一点点变成尾帧的样子；只在尾帧里的沿途出现，只在首帧里的沿途离开；"
                f"不要最后一刻才变，也不要多出两张图都没有的东西。）")
    return (f"{VIDEO_PROPS_LOCK_PREFIX} keep every object exactly as in {pic}, from the first frame to the last. "
            f"Empty hands stay empty the whole time; hands that hold something keep holding the same thing. "
            f"No new object appears, and nothing changes into something else or disappears. "
            f"（物品锁定：东西全程和起始画面一样；空手一直空手，拿着东西的一直拿着同一件；"
            f"不凭空多出东西，也不变成别的、不消失。）")


# ---------------------------------------------------------------------------
# t422u/t424u: 没勾「人物」时不加图里没有的人（No new people），也不写地域 / 时代 / 舞台 / 默认讲员；
# 场景描述、讲话、讲话当故事内容、人物都没勾（只按 FYI）时只让图本身忠实地动起来（Faithful animation）。
# Grok / Gemini / 过渡 / MiniMax 都写；Strata 精简后原样补回（restore_video_locked_rules），
# 丢了或多写了人 / 地域时代的词 validate 不通过。
# ---------------------------------------------------------------------------
VIDEO_NO_NEW_PEOPLE_PREFIX = "No new people:"
VIDEO_FAITHFUL_PREFIX = "Faithful animation:"


def video_no_new_people_rule(pic: str = "the start picture") -> str:
    return (f"{VIDEO_NO_NEW_PEOPLE_PREFIX} only the people already shown in {pic} appear, exactly as many as in {pic} "
            f"(none if it shows nobody). Nobody enters or is added: no protagonist, extra, crowd, passer-by, child, "
            f"background figure, reflection or silhouette, and nobody is shown twice. "
            f"No animal appears unless it is already visible in {pic}. "
            f"（不加人：只有起始画面里本来就有的人，人数一样，图里没人就一直没人；不进来新的人，"
            f"不加主角、群众、路人、小孩、背景人物、倒影或剪影，也不重复同一个人；图里没有的动物也不出现。）")


VIDEO_NOTHING_NEW_PREFIX = "Nothing new enters:"


VIDEO_SAME_FACES_PREFIX = "Same faces:"


def video_same_faces_rule(pic: str = "the start picture") -> str:
    """起始图里的人是什么样就一直是什么样。名字只是称呼，不能把人改成另一个人。"""
    return (f"{VIDEO_SAME_FACES_PREFIX} every person stays exactly as drawn in {pic} from the first frame to the last: "
            f"the same face, the same age, the same body, the same hair and the same clothes. "
            f"Do not replace anyone with a different person, and do not turn one drawn character into another. "
            f"A name in the text only labels someone already in {pic}; it does not change how they look. "
            f"（人不能换：起始图里的人是什么样就一直是什么样，不换成别的脸、别的年纪、别的人；名字只是称呼。）")


def video_nothing_new_rule(pic: str = "the start picture") -> str:
    """起始图里有什么就是什么。故事里提到的外人、动物，图里没有就不上画面。勾了人物也写。"""
    return (f"{VIDEO_NOTHING_NEW_PREFIX} only the people, animals and objects already visible in {pic} appear, "
            f"from the first frame to the last. Do not add a person, a child, a crowd, a passer-by, a reflection, "
            f"or any animal that is not already in {pic}. If the story or the description names someone or some animal "
            f"that is not already visible, they stay off screen and are never shown. Nothing walks in and nothing is invented. "
            f"（画面里有什么就是什么：只有起始画面里已经看得见的人、动物和东西；"
            f"不加新的人、小孩、人群、路人，也不加图里没有的动物；故事里提到但图里没有的，一律不出现。）")


def video_faithful_rule(pic: str = "the start picture") -> str:
    return (f"{VIDEO_FAITHFUL_PREFIX} bring {pic} itself to life and nothing else. Keep exactly what it shows: its "
            f"people (only those already there), its background, its scene content and any keyword lettering already "
            f"in it. The motion and the meaning come only from what {pic} and its keywords show; add no place, country, "
            f"period or culture description, no story, character or object that is not in {pic}. "
            f"（忠实动画：只让起始画面本身动起来；图里本来就有的人、背景、场景内容和图里已有的关键字都照原样；"
            f"动作和意思只从这张图和它的关键字来，不加图里没有的地域、国家、时代、文化描述、故事、人物或东西。）")


def restore_no_new_people_rules(original: str, polished: str) -> str:
    """t422u: 「Faithful animation:」「No new people:」两句 Strata 改了 / 丢了就换回原句，恰好一次。"""
    out = _restore_rule(original, polished, VIDEO_FAITHFUL_PREFIX)
    return _restore_rule(original, out, VIDEO_NO_NEW_PEOPLE_PREFIX)


_PEOPLE_WORDS = ("people", "person", "persons", "crowd", "crowds", "villager", "villagers", "merchant", "merchants",
                 "priest", "priests", "soldier", "soldiers", "child", "children", "kid", "kids", "figure", "figures",
                 "passer-by", "passers-by", "pedestrian", "pedestrians", "protagonist", "extras", "onlooker",
                 "onlookers", "bystander", "bystanders", "人们", "人群", "路人", "商人", "士兵", "小孩", "主角", "讲员",
                 "群众")
_PLACE_ERA_WORDS = ("ancient", "medieval", "dynasty", "century", "era", "period", "historical", "biblical",
                    "babylon", "babylonian", "mesopotamia", "mesopotamian", "middle east", "middle-eastern",
                    "middle eastern", "persian", "arab", "arabian", "egypt", "egyptian", "roman", "greek", "israel",
                    "jerusalem", "oriental", "setting region", "stage", "地域", "时代", "古代", "朝代",
                    "巴比伦", "中东", "舞台")


def _setting_words() -> tuple:
    out = []
    for name, place in SETTING_PLACES.items():
        out.append(str(name))
        out.append(str(place.get("en") or ""))
        for era_name, era_en in place.get("eras") or []:
            out += [str(era_name), str(era_en)]
    return tuple(w.lower() for w in out if w and len(w) >= 2)


def _word_count(text: str, w: str) -> int:
    if w.isascii():
        return len(re.findall(rf"(?<![a-z]){re.escape(w)}(?![a-z])", text))
    return text.count(w)


def _strip_locked_people_rules(text: str) -> str:
    s = text or ""
    for prefix in (VIDEO_FAITHFUL_PREFIX, VIDEO_NO_NEW_PEOPLE_PREFIX, VIDEO_ONE_SHOT_PREFIX):
        sp = _rule_span(s, prefix)
        while sp:
            s = s[:sp[0]] + " " + s[sp[1]:]
            sp = _rule_span(s, prefix)
    return s.lower()


def added_people_words(original: str, polished: str) -> str:
    """t422u: 原文有「No new people:」时，Strata 多写了人（people / crowd / merchant / 主角……）就返回那个词。"""
    if VIDEO_NO_NEW_PEOPLE_PREFIX not in (original or ""):
        return ""
    lo, lp = _strip_locked_people_rules(original), _strip_locked_people_rules(polished)
    for w in _PEOPLE_WORDS:
        if _word_count(lp, w) > _word_count(lo, w):
            return w
    return ""


def added_place_era_words(original: str, polished: str) -> str:
    """t424u: 原文有「No new people:」/「Faithful animation:」时，Strata 多写了地域 / 时代 / 舞台的词就返回那个词。"""
    if VIDEO_NO_NEW_PEOPLE_PREFIX not in (original or "") and VIDEO_FAITHFUL_PREFIX not in (original or ""):
        return ""
    lo, lp = _strip_locked_people_rules(original), _strip_locked_people_rules(polished)
    for w in _PLACE_ERA_WORDS + _setting_words():
        if _word_count(lp, w) > _word_count(lo, w):
            return w
    return ""


# t390u: Strata 不许写出原提示词里没有的物品名（尤其是手里的东西），否则模型会凭空画出来。
_OBJECT_WORDS = ("phone", "smartphone", "cellphone", "tablet", "ipad", "pad", "laptop", "computer", "device",
                 "cup", "mug", "手机", "手機", "平板", "电脑", "電腦", "笔记本", "筆記本", "杯")


def _object_count(text: str, w: str) -> int:
    if w.isascii():
        return len(re.findall(rf"\b{re.escape(w)}(?:e?s)?\b", text))
    return text.count(w)


def added_object_words(original: str, polished: str) -> str:
    """t390u: 原文有「Objects lock:」时，Strata 多写了原文没有的物品名（手机 / 平板 / 杯子……）就返回那个词（不通过）。"""
    if VIDEO_PROPS_LOCK_PREFIX not in (original or ""):
        return ""
    lo, lp = (original or "").lower(), (polished or "").lower()
    for w in _OBJECT_WORDS:
        if _object_count(lp, w) > _object_count(lo, w):
            return w
    return ""


def restore_props_lock_rule(original: str, polished: str) -> str:
    """t388u: 「Objects lock:」那句 Strata 改了 / 丢了就换回原句，恰好一次。"""
    return _restore_rule(original, polished, VIDEO_PROPS_LOCK_PREFIX)



# ---------------------------------------------------------------------------
# t373u: 所有图片处理（图片修改的每一种：仅修改 / 保持画风 / 转成项目风格 / 从封面提取 / 补全人物 / 人物提取 /
# 提高分辨率，以及提取人物肖像）的第一条、最重要的规则 = 保持项目规定的画风。
# 以前肖像提取的提示词一个字都没提画风（还写了 "real face"、"plain neutral background"），
# Grok 就把三维卡通的人画成了真人照片。现在每个构造函数都把这一句放在最前面，送出前 style_lock_first 再挪到第一行。
# ---------------------------------------------------------------------------
IMAGE_STYLE_LOCK_PREFIX = "ART STYLE LOCK (rule 1, most important):"
IMAGE_STYLE_NO_PHOTO = ("never photorealistic: not a photo, not a real-camera picture, not live-action, "
                        "no real human skin")


def image_art_style_lock_rule(style: str, pic: str = "the attached picture", *, restyle: bool = False,
                              zh: bool = True, generate: bool = False) -> str:
    """t373u: 图片处理第一条规则：项目画风（英文 + 中文）。非写实画风（三维卡通等）明确写「绝不变成照片 / 真人」。

    ``restyle``：这次是「转成项目风格」（整张图改画成项目画风）；否则照原图的画法保持。
    ``style`` 为空（项目还没选画风）：只锁原图的画风。``zh=False``：ComfyUI 短提示只写英文。"""
    st = str(style or "").strip()
    if not st:
        if generate:
            en_rule = (f"{IMAGE_STYLE_LOCK_PREFIX} paint one new picture in one consistent finished art style. "
                       "There is no source picture to copy.")
            zh_rule = "（画风锁定，第一条、最重要：没有原图，按一个统一的画风画一张新图。）"
        else:
            en_rule = (f"{IMAGE_STYLE_LOCK_PREFIX} keep exactly the art style of {pic}: the same rendering, shading, "
                       f"colours, textures and character design. If {pic} is a cartoon, 3D animation, painting or "
                       "drawing, the output is too; it is never turned into a photo or a real person.")
            zh_rule = "（画风锁定，第一条、最重要：保持原图的画风；卡通 / 三维动画 / 绘画就还是原来的画风，绝不变成照片或真人。）"
        return en_rule + (" " + zh_rule if zh else "")
    en, stylized = video_art_style_en(st)
    short = en.split(" (")[0]
    if generate:
        how = "paint this new picture entirely in this style; there is no source picture to copy"
    else:
        how = (f"redraw everything from {pic} in this style" if restyle else
               f"match exactly how {pic} renders it: the same rendering, shading, colours, textures and character design")
    if stylized:
        en_rule = (f"{IMAGE_STYLE_LOCK_PREFIX} the project's visual style is {en}, the selected style {st}. "
                   f"The whole output (every person, face, hair, clothing, object and background) is {short}; {how}. "
                   f"It is {IMAGE_STYLE_NO_PHOTO}; real people and places are drawn in the same {short} style.")
        zh_rule = (f"（画风锁定，第一条、最重要：项目规定的画风是「{st}」；整张"
                   + ("新图都按这个画风来画，没有原图可抄" if generate else "图（人物、脸、头发、衣服、背景）都是这个画风，和原图的画法一样")
                   + "；绝不变成写实照片 / 真人。）")
    elif is_realistic_style(st):
        en_rule = (f"{IMAGE_STYLE_LOCK_PREFIX} the project's visual style is {st}: photorealistic. The whole output "
                   f"stays photorealistic; {how}. Not illustration, not cartoon, not 3D animation, not painting.")
        zh_rule = (f"（画风锁定，第一条、最重要：项目规定的画风是「{st}」，"
                   + ("新图画成写实，没有原图可抄" if generate else "保持写实")
                   + "，不变成插画 / 卡通 / 三维动画 / 绘画。）")
    else:
        en_rule = (f"{IMAGE_STYLE_LOCK_PREFIX} the project's visual style is {en}, the selected style {st}. "
                   f"The whole output keeps this look; {how}; no restyling into another style.")
        zh_rule = (f"（画风锁定，第一条、最重要：项目规定的画风是「{st}」；"
                   + ("新图按这个画风来画，没有原图可抄。" if generate else "整张图都保持这个画风，不改画风。")
                   + "）")
    return en_rule + (" " + zh_rule if zh else "")


def style_lock_first(prompt: str) -> str:
    """t373u: 送出前把「ART STYLE LOCK」那一行挪到整段提示词的第一行（比例行 / FYI / 背景条件都在它后面）。幂等。
    t377u: 提高分辨率 / 尾帧增强没有 ART STYLE LOCK，第一条是「FAITHFUL RESTORE」，同样挪到第一行。"""
    text = str(prompt or "")
    lines = text.split("\n")
    idx = next((i for i, ln in enumerate(lines)
                if ln.lstrip("*-• ").startswith((IMAGE_STYLE_LOCK_PREFIX, UPSCALE_RESTORE_PREFIX))), -1)
    if idx <= 0:
        return text
    lock = lines[idx].lstrip("*-• ")
    rest = lines[:idx] + lines[idx + 1:]
    if 0 < idx < len(rest) and not rest[idx - 1].strip() and not rest[idx].strip():
        del rest[idx]  # 拿走后别留两行空行
    return lock + "\n\n" + "\n".join(rest).strip("\n")


COMFY_PHOTOREAL_NEGATIVE = ("photorealistic, photo, photograph, real person, live-action, realistic skin, "
                            "real-camera look, different art style, restyled")


def comfy_style_negative(style: str) -> str:
    """t373u: MOSS / QN 反向提示里的画风词：非写实画风加写实 / 照片类词；写实加卡通 / 插画类词。"""
    st = str(style or "").strip()
    if not st:
        return "different art style, restyled"
    _en, stylized = video_art_style_en(st)
    if stylized:
        return COMFY_PHOTOREAL_NEGATIVE
    if is_realistic_style(st):
        return "cartoon, illustration, 3D render, anime, painting, different art style, restyled"
    return "different art style, restyled"


def _rule_span(text: str, prefix: str):
    """t369u: 以 prefix 开头的那条规则在 text 里的 (起, 止)：到同一行里的「）」为止；没有就到第一个句号。"""
    text = text or ""
    i = text.find(prefix)
    if i < 0:
        return None
    line_end = text.find("\n", i)
    line_end = len(text) if line_end < 0 else line_end
    for other in (VIDEO_IMAGE_KEYWORDS_PREFIX, ART_STYLE_LOCK_PREFIX, VIDEO_ONE_SHOT_PREFIX,
                  VIDEO_PROPS_LOCK_PREFIX, VIDEO_FAITHFUL_PREFIX, VIDEO_NO_NEW_PEOPLE_PREFIX,
                  VIDEO_NOTHING_NEW_PREFIX, VIDEO_SAME_FACES_PREFIX):  # 不跨到下一条锁定句
        o = text.find(other, i + len(prefix), line_end)
        if o >= 0:
            line_end = o
    k = text.find("）", i, line_end)
    if k >= 0:
        return i, k + 1
    import re as _re

    m = _re.compile(r"[.。](?=\s|$)").search(text, i, line_end)
    return i, (m.end() if m else line_end)


def _restore_rule(original: str, polished: str, prefix: str, rule: str = "") -> str:
    """t369u: 原提示词里有这条规则，打磨后改了就换回原句，丢了就补上（H3 放在 [Shot 1] 第一句后，否则放在禁字幕行后）。
    多出来的副本删掉，恰好一次。"""
    out = polished or ""
    if not rule:
        sp = _rule_span(original or "", prefix)
        if not sp:
            return out
        rule = (original or "")[sp[0]:sp[1]]
    if rule not in (original or ""):
        return out
    if out.count(rule) == 1:
        return out
    if out.count(rule) > 1:  # 多写了：只留第一句
        first = out.find(rule) + len(rule)
        return out[:first] + out[first:].replace(" " + rule, "").replace(rule, "")
    sp = _rule_span(out, prefix)
    if sp:  # Strata 改写了这句：换回原句
        return out[:sp[0]] + rule + out[sp[1]:]
    m = re.search(r"\[Shot 1\][^.\n]*\.", out)
    if m:
        return out[:m.end()] + " " + rule + out[m.end():]
    lines = out.split("\n")
    k = 1 if lines and is_video_first_line(lines[0]) else 0
    if k < len(lines) and lines[k].strip() == "" and k + 1 < len(lines) and lines[k + 1].startswith("OUTPUT FORMAT"):
        k += 2
    elif k < len(lines) and lines[k].startswith("OUTPUT FORMAT"):
        k += 1
    return "\n".join(lines[:k] + ([""] if k else []) + [rule] + lines[k:]).replace("\n\n\n", "\n\n")


def restore_art_style_rule(original: str, polished: str) -> str:
    """t369u: 「Art style lock:」那句 Strata 改了 / 丢了就换回原句，恰好一次。"""
    return _restore_rule(original, polished, ART_STYLE_LOCK_PREFIX)


# ---------------------------------------------------------------------------
# t416u: 生场视频「讲话当故事内容」：讲话不说出来，当作这一场要用画面演出来的故事内容；视频里没人说话，
# 只有音效（环境声 / 动作声），不要音乐。和「讲话」互斥（两个都记着时这个优先）。
# 三条锁定句 Strata 精简后原样换回（restore_video_locked_rules），Strata 多写了讲话 / 音乐的词就不通过（prompt_polish.validate）。
# ---------------------------------------------------------------------------
SPEAKING_STORY_KEY = "speaking_story"
SPEAKING_STORY_LABEL = "Story content"
SPEAKING_STORY_SILENT_PREFIX = "No speech:"
SPEAKING_STORY_SILENT_RULE = (
    "No speech: nobody speaks in this scene, so there is no dialogue, no lip movement or lip-sync, no narration, "
    "no voice-over, no singing and no voice of any kind."
)
SPEAKING_STORY_SHOW_PREFIX = "Tell the story in pictures:"
SPEAKING_STORY_SHOW_RULE = (
    "Tell the story in pictures: the story content is acted only by the people and animals already in the start "
    "picture, through their movement, gestures and expressions, inside that same picture. Never say, read or write it. "
    "They are not in slow motion. They act at normal speed or faster, about 1.5 times normal speed, with rich actions. "
    "Do not cut to another shot, another angle or another place, even if the story moves somewhere else. "
    "If the story names a person or an animal that is not already in the start picture, do not show them."
)
SPEAKING_STORY_SOUND_PREFIX = "Sound effects only:"
SPEAKING_STORY_SOUND_RULE = (
    "Sound effects only: ambient sound of the place and foley of the action (footsteps, cloth, objects), "
    "with no music, no background music and no voice."
)
# 表演故事的每一段都是一张首帧和一张尾帧。变化只能发生在这两张之间。
STORY_FRAME_LOCK = (
    "STAY BETWEEN THESE TWO STILLS: Picture 1 is the opening of this clip and Picture 2 is the closing. "
    "The whole change stays strictly inside that range. "
    "If Picture 1 and Picture 2 show almost the same background, that background stays essentially still. "
    "If the two backgrounds differ, only the background turns gradually and continuously "
    "from the scene in Picture 1 into the scene in Picture 2, and the clip lands on Picture 2 at the end. "
    "Do not cut to another shot. Do not switch to another scene. Do not change to another angle. "
    "Do not add anything that is not already in these two stills. Do not suddenly become any other picture, "
    "place or angle in the middle. "
    "The people are not in slow motion. They act at normal speed or faster, about 1.5 times normal speed, "
    "with rich actions that perform this part of the story. "
    + VIDEO_LAST_FRAME_RETURN_RULE +
    "（整段只在首帧和尾帧之间：两张图背景几乎一样，背景基本不动。背景不一样，背景才从首帧慢慢变成尾帧，最后落在尾帧。"
    "不要切镜头，不要换角度，不要换成别的场景，也不要加别的东西。中间不要突然变成别的画面。"
    "人物不是慢动作，按正常速度或更快，大约 1.5 倍，用丰富的动作演出这一段故事。"
    "人物和背景都慢慢回到尾帧，最后几秒不要跳。）"
)


def performed_story_prompts(speak_action: str, *, visual: str = "", stage: str = "", actors: str = "") -> tuple:
    """表演故事：让 Strata 从局外人的讲话里提炼要演的事。返回 (系统, 用户)。"""
    system = (
        "You extract the event a video should perform. The speech was said by outsiders. "
        "It is source material, not lines for the people in the picture. "
        "Write 2 to 5 English sentences of what the people already in the start picture do. "
        "They perform the event inside that same picture. They do not speak the source. "
        "Do not name a room, a window, a table or any background. Do not describe a place. "
        "Only how the people already in the picture move. "
        "Do not add a person or an animal that is not already in the picture. "
        "Keep every person exactly as they already look: do not change a face, an age, or a body into a different person. "
        "No dialogue. No camera instructions."
    )
    user = "\n".join([
        f"Place already in the picture, stay here: {(visual or '').strip() or '(the start picture)'}",
        f"People who perform: {(actors or '').strip() or '(the people already in the picture)'}",
        "Outsider speech:",
        (speak_action or "").strip() or "(empty)",
    ])
    return system, user


def performed_story_parts_prompts(speak_action: str, *, visual: str = "", stage: str = "",
                                  actors: str = "", parts: int = 2) -> tuple:
    """表演故事 · 分节：让 Strata 把要演的事切成连续的几段。返回 (系统, 用户)。"""
    n = max(2, int(parts))
    system = (
        "You divide one performance into continuous parts. "
        "The speech was said by outsiders. It is source material, not lines for the people in the picture. "
        f"Return a JSON array of exactly {n} strings and nothing else. "
        "String 1 starts the event. Each later string continues the previous one and does not repeat it. "
        "The last string finishes the event. "
        "Each string is 2 to 4 English sentences of what the people already in the start picture do in that part. "
        "They do not speak the source. "
        "Every part stays inside that same picture. Do not name a room, a window, a table or any background. "
        "Do not describe a place. Only how the people already in the picture move. "
        "Do not add a person or an animal that is not already in the picture. "
        "Keep every person exactly as they already look: do not change a face, an age, or a body into a different person. "
        "No dialogue. No camera instructions. No markdown."
    )
    user = "\n".join([
        f"Number of parts: {n}",
        f"Place already in the picture, stay here: {(visual or '').strip() or '(the start picture)'}",
        f"People who perform: {(actors or '').strip() or '(the people already in the picture)'}",
        "Outsider speech:",
        (speak_action or "").strip() or "(empty)",
    ])
    return system, user


def parse_story_parts(text: str, n: int) -> list:
    """Strata 的回复里取出恰好 n 段故事。段数不对或不是 JSON 数组就返回空，调用方不拆场。"""
    n = max(1, int(n))
    raw = text or ""
    start, end = raw.find("["), raw.rfind("]")
    blob = raw
    if start >= 0 and end > start:
        blob = raw[start:end + 1]
    else:
        a, b = raw.find("{"), raw.rfind("}")
        blob = raw[a:b + 1] if a >= 0 and b > a else ""
    if not blob:
        return []
    try:
        data = json.loads(blob)
    except json.JSONDecodeError:
        return []
    if isinstance(data, dict):
        for key in ("parts", "story", "stories"):
            if isinstance(data.get(key), list):
                data = data[key]
                break
    if not isinstance(data, list):
        return []
    parts = [" ".join(str(item).split()) for item in data if str(item or "").strip()]
    if len(parts) != n:
        return []
    return parts


def fallback_story_parts(text: str, n: int) -> list:
    """Strata 没交出恰好 n 段时，按句子把原文切成 n 段，仍然拆成 n 场。"""
    n = max(1, int(n))
    raw = " ".join(str(text or "").split())
    if n == 1:
        return [raw] if raw else []
    if not raw:
        return [f"Part {i} of {n}." for i in range(1, n + 1)]
    bits = [s.strip() for s in re.split(r"(?<=[。！？!?；;])\s*", raw) if s.strip()]
    if len(bits) < n:
        bits = [s.strip() for s in re.split(r"(?<=[。！？!?；;，,])\s*", raw) if s.strip()]
    if len(bits) >= n:
        per = len(bits) / n
        parts = []
        for k in range(n):
            a, b = round(k * per), round((k + 1) * per)
            chunk = " ".join(bits[a:b]).strip()
            parts.append(chunk or bits[min(a, len(bits) - 1)])
        return parts
    parts = []
    i = 0
    for k in range(n):
        if k == n - 1:
            parts.append(raw[i:].strip() or raw[-1])
            break
        size = max(1, (len(raw) - i) // (n - k))
        window = raw[i:i + size + 12]
        cut = max(window.rfind(mark) for mark in "。！？!?，,；;")
        cut = cut + 1 if cut >= size // 3 else size
        parts.append(raw[i:i + cut].strip() or raw[i:i + size].strip())
        i += cut
    return parts


_PLAIN_SOUND_LINE = "Sound: natural sound of the place only. No music of any kind (music is added to the whole film later)."
# t464u: 纯动作（没有说出来的字）的场景 / 拆出来的动作短片：不说话，但可以按场面需要加音效（正面写法）
ACTION_ONLY_SFX_PREFIX = "Pure action, sound effects welcome:"
ACTION_ONLY_SFX_RULE = (
    "Pure action, sound effects welcome: everyone keeps their mouth closed, and the soundtrack is the scene's own "
    "sound. Add sound effects as the scene needs, such as footsteps, cloth, objects being handled, a door, wind or "
    "water, over the room tone, with at most a quiet breath or sigh from the people."
    "（纯动作：没人说话，可以按场面需要加一点音效。）"
)
ACTION_ONLY_SFX_SOUND_LINE = ("Sound: " + ACTION_ONLY_SFX_RULE
                              + " Music is added to the whole film later, so this clip carries sound effects and ambience only.")

# t467u: 没有一句真话的场景（纯动作、或讲话没勾），MiniMax 会自己配一个念画面描述 / 动作的人声。
# 开头（禁字幕第一行之后）就写清：没有对白、旁白、画外音，没人说话；正文里的「Spoken words」也换成「没有」，
# 声音那段写明没有人声。三句都锁定：Strata 精简后丢了 / 改了就原样补回。
VIDEO_NO_VOICE_RULE = (
    "RULE 3 — NO VOICE: this clip has no dialogue, no narration and no voice-over. Nobody speaks, and no voice is "
    "heard: there is no narrator, and no one reads the description, the actions or any text aloud; the soundtrack is "
    "only the scene's own sound. "
    "【第三条】这一段没有对白、没有旁白、没有画外音；没有人说话，也没有任何人声朗读画面描述、动作或文字，只有场景本身的声音。"
)
H3_NO_VOICE_SPOKEN_RULE = (
    "Spoken words: none — this clip has no dialogue, no narration and no voice-over, and the description and the "
    "actions in parentheses are silent picture instructions that are never read aloud."
)
NO_VOICE_SOUND_LINE = "No human voice: no dialogue, no narration and no voice-over, only sound effects and ambience."


def place_no_voice_rule(text: str, critical: str = "") -> str:
    """t467u: 「RULE 3 — NO VOICE」恰好一次，紧跟在第一行（禁字幕 / 转场那一行）后面；没有第一行就放最前。"""
    body = _remove_phrase(text or "", VIDEO_NO_VOICE_RULE) if VIDEO_NO_VOICE_RULE in (text or "") else (text or "")
    if critical:
        return critical + "\n\n" + VIDEO_NO_VOICE_RULE + ("\n\n" + body if body else "")
    first = body.strip().split("\n", 1)[0].strip() if body.strip() else ""
    if first and is_video_first_line(first):
        rest = body.strip()[len(first):].lstrip("\n")
        return first + "\n\n" + VIDEO_NO_VOICE_RULE + ("\n\n" + rest if rest else "")
    return VIDEO_NO_VOICE_RULE + ("\n\n" + body.strip() if body.strip() else "")


def restore_no_voice_rules(original: str, polished: str) -> str:
    """t467u: 原文有「没有人声」的三句，结果里就必须原样都在（丢了补回）。"""
    out = polished or ""
    orig = original or ""
    if VIDEO_NO_VOICE_RULE in orig and VIDEO_NO_VOICE_RULE not in out:
        out = place_no_voice_rule(out)
    if H3_NO_VOICE_SPOKEN_RULE in orig and H3_NO_VOICE_SPOKEN_RULE not in out:
        out = _remove_phrase(out, SPOKEN_SOURCE_RULE) if SPOKEN_SOURCE_RULE in out else out
        out = _inject_locked_rule(out, H3_NO_VOICE_SPOKEN_RULE)
    if NO_VOICE_SOUND_LINE in orig and NO_VOICE_SOUND_LINE not in out:
        key = "overall_soundscape:"
        if key in out:
            head, tail = out.split(key, 1)
            out = head + key + " " + NO_VOICE_SOUND_LINE + " " + tail.lstrip()
        else:
            out = out.rstrip() + "\n" + NO_VOICE_SOUND_LINE
    return out


def scenes_are_action_only(scenes) -> bool:
    """t464u: 每一场都有讲话动作、而且都只有括号（纯动作，没有说出来的字）。"""
    scs = [s for s in (scenes or []) if isinstance(s, dict)]
    return bool(scs) and all(str(s.get("speak_action") or "").strip()
                             and speak_action_is_action_only(str(s.get("speak_action") or "")) for s in scs)


def speaking_story_text(scene) -> str:
    """t416u: 这一场的讲话（去掉 <N> / <Ns> / 停顿标记，连同 voiceover）当作故事内容；没有讲话时用 story_content。
    表演故事分节写过 story / story_parts 时，演的是这一场的 story，不把局外人的讲话当内容。"""
    if not isinstance(scene, dict):
        return ""
    written = str(scene.get("story") or "").strip()
    try:
        indexed = int(scene.get("story_parts") or 0) >= 1
    except (TypeError, ValueError):
        indexed = False
    if written and indexed:
        return " ".join(written.split())
    sp = str(scene.get("speak_action") or "").strip()
    return " ".join(_strip_speech_marks(sp).split())


def story_part_line(scene) -> str:
    """分节后的提示：这一场是连续 story 的第几段，人物用动作和环境演出来。"""
    if not isinstance(scene, dict):
        return ""
    try:
        part = int(scene.get("story_part") or 0)
        total = int(scene.get("story_parts") or 0)
    except (TypeError, ValueError):
        return ""
    if part < 1 or total < 2 or part > total:
        return ""
    place = ("The listed people perform this part through what they do and through the place around them. "
             "They do not speak it. They are not in slow motion: they act at normal speed or faster, "
             "about 1.5 times normal speed, with rich, clear actions. "
             "Do not cut to another shot or another place. "
             "If a closing still is given, only the background leaves the opening still and moves "
             "toward that closing still across the whole clip. Keep changing through most of the clip. "
             "Do not reach the closing still early and then hold still. "
             "In the last 1 second, come back gradually and exactly to the closing still. "
             "Land on the closing still as the clip ends. People and background both arrive there smoothly. "
             "Do not hold the opening still and jump in the last seconds. "
             "Do not become any other scene in the middle. "
             "Do not add a person or an animal that is not already in the start picture.")
    if part == 1:
        return (f"This is part {part} of {total} of one continuous story. "
                f"Start the event. Do not play the later parts. {place}")
    if part == total:
        return (f"This is part {part} of {total} of one continuous story. "
                f"Perform only this last part. Do not replay the earlier parts and do not save the ending for the last seconds. {place}")
    return (f"This is part {part} of {total} of one continuous story. "
            f"Continue the action from the previous part. Do not start over and do not finish the event yet. {place}")


def story_performance_video_scenes(scenes, *, include_cast: bool, audible: bool) -> tuple[list, bool]:
    """Build generation-only copies with at most one narrator and no background cast entries."""
    import project_manager

    prepared = []
    has_host = False
    for scene in scenes:
        host = next((row for row in _scene_speakers(scene) if row.get("role") == "host"), None) if include_cast else None
        text = str(scene.get("speak_action") or "").strip()
        copy = dict(scene, actor=project_manager.format_actor_entries([host]) if host else "")
        if host and audible:
            words = strip_speaker_marks(text, pauses=False).strip()
            copy.update(speaking=f"<1> {words}" if words else "", voiceover="")
        has_host = has_host or bool(host)
        prepared.append(copy)
    return prepared, has_host


def story_performance_video_rule(has_host: bool, has_portrait: bool, audible: bool) -> str:
    rule = "STORY PERFORMANCE — " + _narration_modes.STORY_PERFORMANCE_CONTINUITY + " "
    if not has_host or not audible:
        rule += "No one speaks. Treat any supplied speech as story material to express visually, with natural sound effects only. "
    else:
        rule += "Only the designated narrator speaks the supplied narration. Every other person remains silent. "
    if has_host and has_portrait:
        return rule + _narration_modes.STORY_PERFORMANCE_PORTRAIT
    return rule + "Do not add a visible narrator. Any designated audible narration is off-screen."


def story_prompt_scenes(scenes) -> list:
    """表演故事：提示词只演 story。场景描述和人物描述从副本里拿掉，原场景不动。"""
    out = []
    for s in scenes or []:
        if not isinstance(s, dict):
            continue
        c = dict(s)
        c["visual"] = ""
        c["actor"] = ""
        out.append(c)
    return out


def speaking_story_scenes(scenes) -> list:
    """t416u: 场景副本：讲话 / voiceover 清空、story_content 去掉，后面的提示词里就不会再有人说话（原场景不动）。"""
    out = []
    for s in scenes or []:
        if not isinstance(s, dict):
            continue
        c = dict(s)
        c["speak_action"] = ""
        c["voiceover"] = ""
        c.pop("story_content", None)
        out.append(c)
    return out


def apply_speaking_story(prompt: str, story_texts, part_line: str = "") -> str:
    """t416u: 一般格式（Grok / Gemini / 过渡）提示词：说明最前面加三条规则（换掉原来那句声音规则），
    Story_Scene_Content 前面加 Story_Content 一段。没有故事内容时只加「没人说话」和「只有音效」。"""
    texts = [str(t).strip() for t in (story_texts or []) if str(t or "").strip()]
    rules = [SPEAKING_STORY_SILENT_RULE] + ([SPEAKING_STORY_SHOW_RULE] if texts else []) + [SPEAKING_STORY_SOUND_RULE]
    if str(part_line or "").strip():
        rules.append(str(part_line).strip())
    out = (prompt or "").replace("- " + _PLAIN_SOUND_LINE + "\n", "").replace("- " + _PLAIN_SOUND_LINE, "")
    out = out.replace(_PLAIN_SOUND_LINE, "")
    block = "\n".join(f"- {r}" for r in rules)
    if "Instructions:\n" in out:
        out = out.replace("Instructions:\n", "Instructions:\n" + block + "\n", 1)
    else:
        out = block + "\n\n" + out
    if texts:
        section = f"Story_Content ({SPEAKING_STORY_LABEL}, shown in the picture, never spoken):\n" + "\n".join(texts)
        k = out.find("Story_Scene_Content:")
        out = (out[:k] + section + "\n\n" + out[k:]) if k >= 0 else (out.rstrip() + "\n\n" + section)
    return out


def _field_value_span(text: str, field: str):
    i = (text or "").find(field)
    if i < 0:
        return None
    a = i + len(field)
    b = text.find("\n\n", a)
    return a, (len(text) if b < 0 else b)


def restore_speaking_story_rules(original: str, polished: str) -> str:
    """t416u: 原文是「讲话当故事内容」：H3 的 overall_soundscape / non_diegetic_music 用原文，三条规则恰好一次、原句。"""
    if SPEAKING_STORY_SILENT_RULE not in (original or ""):
        return polished
    out = polished or ""
    for field in ("overall_soundscape:", "non_diegetic_music:"):
        a, b = _field_value_span(original, field), _field_value_span(out, field)
        if a and b:
            out = out[:b[0]] + original[a[0]:a[1]] + out[b[1]:]
    for prefix in (SPEAKING_STORY_SILENT_PREFIX, SPEAKING_STORY_SHOW_PREFIX, SPEAKING_STORY_SOUND_PREFIX):
        out = _restore_rule(original, out, prefix)
    return out


_SPEECH_MUSIC_WORDS = ("dialogue", "says", "said", "speaks", "talks", "narrat", "voice-over", "voiceover",
                       "lip-sync", "lip sync", "sings", "singing", "song", "music", "melody", "soundtrack", "lyrics",
                       "说话", "对白", "旁白", "唱", "音乐", "配乐")
_NEGATION_RE = re.compile(r"\b(?:no|not|never|without|nobody|none|silent|n/a)\b|没有|不", re.I)


def speaking_story_added_words(original: str, polished: str) -> str:
    """t416u: 原文是「讲话当故事内容」时，Strata 正面写进了讲话 / 音乐类的词（比原文多）就返回那个词。
    三条锁定句和带否定（no / never / without …）的小句不算。"""
    if SPEAKING_STORY_SILENT_RULE not in (original or ""):
        return ""

    def _positive(s: str) -> str:
        s = s or ""
        for rule in (SPEAKING_STORY_SILENT_RULE, SPEAKING_STORY_SHOW_RULE, SPEAKING_STORY_SOUND_RULE):
            s = s.replace(rule, " ")
        parts = re.split(r"[.;,:\n。；，！？!?]", s)
        return " ".join(p for p in parts if not _NEGATION_RE.search(p)).lower()

    lo, lp = _positive(original), _positive(polished)
    for w in _SPEECH_MUSIC_WORDS:
        if lp.count(w) > lo.count(w):
            return w
    return ""


def restore_video_locked_rules(original: str, polished: str) -> str:
    """t369u: 发送前最后核对：关键字句 + 画风锁定句都在（原文有才补）。"""
    out = restore_image_keywords_rule(original, polished)
    out = restore_one_shot_rule(original, out)  # t382u: 基础画面、不切镜头
    out = restore_props_lock_rule(original, out)  # t388u: 物品不变
    out = restore_speaking_story_rules(original, out)  # t416u: 讲话当故事内容：没人说话、只有音效
    out = restore_no_new_people_rules(original, out)  # t422u: 忠实动画 / 不加人
    out = _restore_rule(original, out, VIDEO_NOTHING_NEW_PREFIX)  # 不加人、不加动物
    out = _restore_rule(original, out, VIDEO_SAME_FACES_PREFIX)  # 起始图里的人不换脸
    out = restore_no_voice_rules(original, out)  # t467u: 没有一句真话：没有人声
    return restore_art_style_rule(original, out)


_REALISM_WORDS = ("photorealistic", "photo-realistic", "photoreal", "live-action", "live action", "realistic",
                  "real footage", "real-camera", "real camera", "real-life", "real life", "film still",
                  "cinematic film", "shot on film", "35mm", "dslr", "natural skin", "real skin", "写实", "真人", "实拍")


def added_realism_words(original: str, polished: str) -> str:
    """t369u: 原文是非写实画风锁定（三维动画等）时，Strata 多写了写实 / 实拍类的词就返回那个词（不通过）。"""
    if ART_STYLE_NO_REAL_MARK not in (original or ""):
        return ""

    def _body(s: str) -> str:
        s = s or ""
        sp = _rule_span(s, ART_STYLE_LOCK_PREFIX)
        while sp:
            s = s[:sp[0]] + " " + s[sp[1]:]
            sp = _rule_span(s, ART_STYLE_LOCK_PREFIX)
        return s.lower()

    lo, lp = _body(original), _body(polished)
    for w in _REALISM_WORDS:
        if lp.count(w) > lo.count(w):
            return w
    return ""
_LEGACY_VIDEO_NO_SUBTITLE_LINES = (
    "MOST IMPORTANT / CRITICAL REQUIREMENT: 永远不许加任何字幕！永远不许加任何字幕！永远不许加任何字幕！ "
    "NEVER add ANY subtitles, captions, dialogue text, translations, or automatic subtitles of ANY language to the video! "
    "This applies to ALL languages including Chinese, English, and any other language. "
    "任何语言的字幕、说明文字、翻译文字、自动字幕都绝对禁止！",
    "NEVER add any subtitles, captions or on-screen text of the dialogue!",
    "NO SUBTITLES: subtitles / captions mean the speaking content (dialogue, narration, self-talk); "
    "it is heard as voice only and is never written on screen, in any language. "
    "This is not about text already in the image. "
    "（字幕 = 讲话内容，只用声音，不上屏；不是图片里已有的文字。）",
    _OLD_VIDEO_NO_SUBTITLE_CRITICAL_LINE,  # t457u: 旧第一行（换成「第一条：一个连续镜头」+ 禁字幕）
    'RULE 1 — ONE CONTINUOUS SHOT (ABSOLUTE, INVIOLABLE, ABOVE EVERY OTHER INSTRUCTION): the whole video is one single unbroken take of the same place, from the first frame to the last, however long the clip is. The camera may pan, turn or drift inside this same picture. There is no scene cut, no shot change, no transition of any kind (no dissolve, fade, wipe, flash or jump), and no switch to a close-up, a portrait or another place. Do not add a person, a child, a crowd or an animal that is not already in the picture, and do not replace a face. If the story names another person or another place, do not show them and do not go there. 【第一条，绝对不能违反，高于一切其他要求】整段视频是同一个地方的一个连续镜头，从第一帧到最后一帧不间断，片子再长也一样。摄像机可以在这张图里慢慢转动。不切场景、不切镜头、不做任何转场（不叠化、不淡入淡出、不划变、不闪白、不跳切），也不切到特写、肖像或别的地方。不加图里没有的人、小孩、人群或动物，也不换脸。故事里提到但图里没有的人和地方，一律不出现。 RULE 2 — NO SUBTITLES: Do not add subtitles or captions in any language. Dialogue and narration are audio only. Never display their words, translations, or automatic captions in the video. 【第二条】禁止在视频中添加任何语言的字幕。对白和旁白只通过声音呈现，严禁将原话、译文或自动字幕显示在画面上。',  # t283 之前的第一行（没有 RULE 0，第一条里允许镜头转动）
    "RULE 1 — ONE CONTINUOUS SHOT (ABSOLUTE, INVIOLABLE, ABOVE EVERY OTHER INSTRUCTION): the whole video is one single unbroken take of the same place, from the first frame to the last, however long the clip is. The camera may pan, turn or drift inside this same picture. There is no scene cut, no shot change, no transition of any kind (no dissolve, fade, wipe, flash or jump), and no switch to a close-up, a portrait or another place. Do not add a person, a child, a crowd or an animal that is not already in the picture, and do not replace a face. If the story names another person or another place, do not show them and do not go there. 【第一条，绝对不能违反，高于一切其他要求】整段视频是同一个地方的一个连续镜头，从第一帧到最后一帧不间断，片子再长也一样。摄像机可以在这张图里慢慢转动。不切场景、不切镜头、不做任何转场（不叠化、不淡入淡出、不划变、不闪白、不跳切），也不切到特写、肖像或别的地方。不加图里没有的人、小孩、人群或动物，也不换脸。故事里提到但图里没有的人和地方，一律不出现。 The style change chosen for this video — the picture gradually becomes the target style, holds that look, then gradually returns to picture 1's original style, all inside one continuous camera move — keeps the same place and the same people and does not count as a cut, a shot change or a transition. （选定的风格演进：画面渐渐变成目标风格，停在那里，再渐渐回到起始图原来的风格，一个镜头里走完；不算切镜头、不算转场。） RULE 2 — NO SUBTITLES: Do not add subtitles or captions in any language. Dialogue and narration are audio only. Never display their words, translations, or automatic captions in the video. 【第二条】禁止在视频中添加任何语言的字幕。对白和旁白只通过声音呈现，严禁将原话、译文或自动字幕显示在画面上。",  # t283 之前的第一行（没有 RULE 0，第一条里允许镜头转动）
    'RULE 1 — ONE CONTINUOUS SHOT, TIME PASSING (ABSOLUTE, INVIOLABLE, ABOVE EVERY OTHER INSTRUCTION): the whole video is one single unbroken take of the same place, from the first frame to the last, while time and light change quickly through the clip (time-lapse): the shadows and the light move and the place stays the same. The camera may pan, turn or drift inside this same picture. There is no scene cut, no shot change, no transition of any kind (no dissolve, fade, wipe, flash or jump), and no switch to a close-up, a portrait or another place. Do not add a person, a child, a crowd or an animal that is not already in the picture, and do not replace a face. 【第一条，绝对不能违反，高于一切其他要求】整段视频是同一个地方的一个连续镜头，从第一帧到最后一帧不间断，时间和光线在片中快速变化（延时）：影子和光在动，地方不变。摄像机可以在这张图里慢慢转动。不切场景、不切镜头、不做任何转场（不叠化、不淡入淡出、不划变、不闪白、不跳切），也不切到特写、肖像或别的地方。不加图里没有的人，也不换脸。 RULE 2 — NO SUBTITLES: Do not add subtitles or captions in any language. Dialogue and narration are audio only. Never display their words, translations, or automatic captions in the video. 【第二条】禁止在视频中添加任何语言的字幕。对白和旁白只通过声音呈现，严禁将原话、译文或自动字幕显示在画面上。',  # t283 之前的第一行（没有 RULE 0，第一条里允许镜头转动）
    "RULE 1 — ONE CONTINUOUS SHOT, TIME PASSING (ABSOLUTE, INVIOLABLE, ABOVE EVERY OTHER INSTRUCTION): the whole video is one single unbroken take of the same place, from the first frame to the last, while time and light change quickly through the clip (time-lapse): the shadows and the light move and the place stays the same. The camera may pan, turn or drift inside this same picture. There is no scene cut, no shot change, no transition of any kind (no dissolve, fade, wipe, flash or jump), and no switch to a close-up, a portrait or another place. Do not add a person, a child, a crowd or an animal that is not already in the picture, and do not replace a face. 【第一条，绝对不能违反，高于一切其他要求】整段视频是同一个地方的一个连续镜头，从第一帧到最后一帧不间断，时间和光线在片中快速变化（延时）：影子和光在动，地方不变。摄像机可以在这张图里慢慢转动。不切场景、不切镜头、不做任何转场（不叠化、不淡入淡出、不划变、不闪白、不跳切），也不切到特写、肖像或别的地方。不加图里没有的人，也不换脸。 The style change chosen for this video — the picture gradually becomes the target style, holds that look, then gradually returns to picture 1's original style, all inside one continuous camera move — keeps the same place and the same people and does not count as a cut, a shot change or a transition. （选定的风格演进：画面渐渐变成目标风格，停在那里，再渐渐回到起始图原来的风格，一个镜头里走完；不算切镜头、不算转场。） RULE 2 — NO SUBTITLES: Do not add subtitles or captions in any language. Dialogue and narration are audio only. Never display their words, translations, or automatic captions in the video. 【第二条】禁止在视频中添加任何语言的字幕。对白和旁白只通过声音呈现，严禁将原话、译文或自动字幕显示在画面上。",  # t283 之前的第一行（没有 RULE 0，第一条里允许镜头转动）
    'RULE 1 — EXACTLY ONE TRANSITION (ABSOLUTE, INVIOLABLE, ABOVE EVERY OTHER INSTRUCTION): the video makes exactly one transition, once in the clip — one cut or one short dissolve — and never a second one. Before it and after it, each part is one continuous take; the light and the time of day stay the same on both sides. 【第一条，绝对不能违反，高于一切其他要求】整段视频恰好转场一次（一次切换或一次短叠化），绝不能有第二次；转场前、转场后各是一个连续镜头，两边的光线和时间不变。 RULE 2 — NO SUBTITLES: Do not add subtitles or captions in any language. Dialogue and narration are audio only. Never display their words, translations, or automatic captions in the video. 【第二条】禁止在视频中添加任何语言的字幕。对白和旁白只通过声音呈现，严禁将原话、译文或自动字幕显示在画面上。',  # t283 之前的第一行（没有 RULE 0，第一条里允许镜头转动）
    "RULE 1 — EXACTLY ONE TRANSITION (ABSOLUTE, INVIOLABLE, ABOVE EVERY OTHER INSTRUCTION): the video makes exactly one transition, once in the clip — one cut or one short dissolve — and never a second one. Before it and after it, each part is one continuous take; the light and the time of day stay the same on both sides. 【第一条，绝对不能违反，高于一切其他要求】整段视频恰好转场一次（一次切换或一次短叠化），绝不能有第二次；转场前、转场后各是一个连续镜头，两边的光线和时间不变。 The style change chosen for this video — the picture gradually becomes the target style, holds that look, then gradually returns to picture 1's original style, all inside one continuous camera move — keeps the same place and the same people and does not count as a cut, a shot change or a transition. （选定的风格演进：画面渐渐变成目标风格，停在那里，再渐渐回到起始图原来的风格，一个镜头里走完；不算切镜头、不算转场。） RULE 2 — NO SUBTITLES: Do not add subtitles or captions in any language. Dialogue and narration are audio only. Never display their words, translations, or automatic captions in the video. 【第二条】禁止在视频中添加任何语言的字幕。对白和旁白只通过声音呈现，严禁将原话、译文或自动字幕显示在画面上。",  # t283 之前的第一行（没有 RULE 0，第一条里允许镜头转动）
    'RULE 1 — EXACTLY ONE TRANSITION, TIME PASSING (ABSOLUTE, INVIOLABLE, ABOVE EVERY OTHER INSTRUCTION): the video makes exactly one transition, once in the clip — one cut or one short dissolve — and never a second one. Before it and after it, each part is one continuous take; time and light may change across the clip. 【第一条，绝对不能违反，高于一切其他要求】整段视频恰好转场一次（一次切换或一次短叠化），绝不能有第二次；转场前、转场后各是一个连续镜头，时间和光线可以随片子变化。 RULE 2 — NO SUBTITLES: Do not add subtitles or captions in any language. Dialogue and narration are audio only. Never display their words, translations, or automatic captions in the video. 【第二条】禁止在视频中添加任何语言的字幕。对白和旁白只通过声音呈现，严禁将原话、译文或自动字幕显示在画面上。',  # t283 之前的第一行（没有 RULE 0，第一条里允许镜头转动）
    "RULE 1 — EXACTLY ONE TRANSITION, TIME PASSING (ABSOLUTE, INVIOLABLE, ABOVE EVERY OTHER INSTRUCTION): the video makes exactly one transition, once in the clip — one cut or one short dissolve — and never a second one. Before it and after it, each part is one continuous take; time and light may change across the clip. 【第一条，绝对不能违反，高于一切其他要求】整段视频恰好转场一次（一次切换或一次短叠化），绝不能有第二次；转场前、转场后各是一个连续镜头，时间和光线可以随片子变化。 The style change chosen for this video — the picture gradually becomes the target style, holds that look, then gradually returns to picture 1's original style, all inside one continuous camera move — keeps the same place and the same people and does not count as a cut, a shot change or a transition. （选定的风格演进：画面渐渐变成目标风格，停在那里，再渐渐回到起始图原来的风格，一个镜头里走完；不算切镜头、不算转场。） RULE 2 — NO SUBTITLES: Do not add subtitles or captions in any language. Dialogue and narration are audio only. Never display their words, translations, or automatic captions in the video. 【第二条】禁止在视频中添加任何语言的字幕。对白和旁白只通过声音呈现，严禁将原话、译文或自动字幕显示在画面上。",  # t283 之前的第一行（没有 RULE 0，第一条里允许镜头转动）
)
H3_NO_SUBTITLE_RULE = _LEGACY_VIDEO_NO_SUBTITLE_LINES[1]  # 旧 H3 三遍句：只用来从旧提示词里清掉
H3_NO_SUBTITLE_NEGATIVE = (
    "subtitles, captions, on-screen text, dialogue text on screen, burned-in subtitles, "
    "subtitle bar, caption overlay, karaoke lyrics, lower-third text"
)


def _remove_phrase(text: str, phrase: str) -> str:
    out = re.sub(r"[ \t]*" + re.escape(phrase) + r"[ \t]*", " ", text or "")
    out = "\n".join(ln.rstrip() if ln.strip() else "" for ln in out.split("\n"))
    out = re.sub(r"(?m)^ (?=\S)", "", out)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def strip_video_no_subtitle_lines(prompt: str) -> str:
    """t321u: 去掉所有禁字幕句（新的一句和旧的重复版本），其余不动。"""
    text = prompt or ""
    for phrase in _VIDEO_FIRST_LINES_LONGEST + _LEGACY_VIDEO_NO_SUBTITLE_LINES:  # t458u: 每一种第一行
        if phrase in text:
            text = _remove_phrase(text, phrase)
    return text.strip()


def _strip_critical_line_prefix(text: str) -> tuple:
    """t246: 临时剥离禁字幕行前缀，返回 (前缀, 剩余内容)。"""
    t = (text or "").strip()
    if not t:
        return "", ""
    first_line = t.split('\n', 1)[0].strip()
    if is_video_first_line(first_line):  # t458u: 任一转场选择的第一行
        rest = t[len(first_line):].lstrip('\n')
        return first_line + "\n\n", rest.strip()
    return "", t


H3_PROFILE_FIRST_LINE = "subject_definitions:"  # t426u: 档位提示词（prompt_profiles）的第一行


def is_profile_prompt(prompt: str) -> bool:
    """t426u: 档位提示词（MiniMax 无讲话档，Pixaroma Act 结构）：第一行是 subject_definitions:。"""
    return (prompt or "").lstrip().startswith(H3_PROFILE_FIRST_LINE)


def ensure_video_no_subtitle_first_line(prompt: str, cut=None, evolve=None, line=None, two_frames=None) -> str:
    """t244/t321u: 禁字幕句恰好一次，且是视频提示词的物理第一行（所有后端）。

    旧提示词里的重复版本（三遍「永远不许加任何字幕」、H3 三遍句）和多余副本都清掉；幂等。
    REFERENCE PICTURES 等元数据留在它后面。
    t458u: 第一条按对话框「转场」选择：给了 cut（/ evolve）就用那一种；给了 line 就用那一行；
    都没给就保留提示词里已有的那一种（发送端 Grok / Gemini / MiniMax 不改用户的选择），没有才用默认（不转场）。"""
    if line and str(line).strip() in _OLD_TWO_FRAME_FIRST:
        _c0, _e0 = _OLD_TWO_FRAME_FIRST[str(line).strip()]
        critical = video_first_line_for(_c0, _e0, True, still=prompt_wants_still(prompt))
    elif line and is_video_first_line(line) and not prompt_wants_still(prompt):
        critical = str(line).strip()
    elif cut is not None:
        critical = video_first_line_for(cut, evolve or "keep", bool(two_frames), still=prompt_wants_still(prompt))
    else:
        critical = video_first_line_of(prompt) or VIDEO_NO_SUBTITLE_CRITICAL_LINE
        if critical in _OLD_TWO_FRAME_FIRST:
            _c0, _e0 = _OLD_TWO_FRAME_FIRST[critical]
            critical = video_first_line_for(_c0, _e0, True, still=prompt_wants_still(prompt))
        elif "no-transition does not apply" in critical or "In the last 3 seconds the picture settles onto <Picture 2>" in critical:
            critical = video_first_line_for(cut or "still", evolve or "keep", True, still=prompt_wants_still(prompt))
        elif two_frames and critical in _VIDEO_FIRST_LINES:
            _c0, _e0 = _VIDEO_FIRST_LINES[critical]
            critical = video_first_line_for(_c0, _e0, True, still=prompt_wants_still(prompt))
        elif prompt_wants_still(prompt) and two_frames:
            critical = video_first_line_for(cut or "still", evolve or "keep", True, still=True)
    text = strip_video_no_subtitle_lines(prompt)
    if prompt_wants_still(prompt):
        text = apply_still_people(text)
    if VIDEO_NO_VOICE_RULE in text:  # t467u: 「没有人声」紧跟在第一行后面
        return place_no_voice_rule(text, critical)
    return critical + "\n\n" + text if text else critical


def count_h3_no_subtitle_rules(prompt: str) -> int:
    """禁字幕句一共出现几次（新句 + 旧重复句）。t321u 起应当恰好 1。"""
    text = prompt or ""
    # t283: 旧第一行如果只是新第一行的一部分（旧行 = 新行去掉开头的 RULE 0），不再重复计数
    legacy = tuple(p for p in _LEGACY_VIDEO_NO_SUBTITLE_LINES
                   if not any(p in cur for cur in _VIDEO_FIRST_LINES_LONGEST))
    return sum(text.count(p) for p in legacy + _VIDEO_FIRST_LINES_LONGEST)


def with_h3_no_subtitle_negative(negative: str | None) -> str | None:
    """有负面提示时并入字幕相关禁词；没有负面则原样返回 None。"""
    if negative is None:
        return None
    base = str(negative).strip()
    if not base:
        return H3_NO_SUBTITLE_NEGATIVE
    low = base.lower()
    if "subtitle" in low and "caption" in low:
        return base
    return base.rstrip(", ") + ", " + H3_NO_SUBTITLE_NEGATIVE


def strip_repeated_no_subtitle_rules(prompt: str) -> str:
    """t321u: 不再写三遍。清掉旧的重复禁字幕句；若开头本来就是禁字幕句就保留这一句（仍是第一行）。"""
    text = prompt or ""
    first = text.strip().split("\n", 1)[0].strip()
    had_first = is_video_first_line(first) or first in (
        (_OLD_VIDEO_NO_SUBTITLE_CRITICAL_LINE,) + _LEGACY_VIDEO_NO_SUBTITLE_LINES[:1])
    body = strip_video_no_subtitle_lines(text)
    return ensure_video_no_subtitle_first_line(body, line=first if is_video_first_line(first) else None) if had_first else body


ensure_h3_no_subtitle_rules = strip_repeated_no_subtitle_rules  # 旧名字（minimax_dual / ComfyUI 提交时调用）


def restore_image_keywords_rule(original: str, polished: str) -> str:
    """t321u/t369u: 原提示词有「Image keywords:」那句时，打磨后改了 / 丢了就换回原句（H3 放在 [Shot 1] 第一句后）。
    t369u: 改写的那句只换到它自己结尾（以前换到行尾，H3 整段在一行里会把后面全删掉）。"""
    return _restore_rule(original, polished, VIDEO_IMAGE_KEYWORDS_PREFIX, VIDEO_IMAGE_KEYWORDS_RULE)


def _inject_locked_rule(text: str, rule: str) -> str:
    """Insert a one-sentence locked rule if missing (raw prompts and post-polish)."""
    text = text or ""
    if not rule or rule in text:
        return text
    marker = "integrated_multimodal_description:"
    sound = "\n\noverall_soundscape:"
    if marker in text:
        pre, rest = text.split(marker, 1)
        if sound in rest:
            mid, post = rest.split(sound, 1)
            post = sound + post
        else:
            mid, post = rest, ""
        insert_at = None
        for key in ("Lip sync:", "On camera:", "Speaker marks:", "Self-talk:",
                    "Entire-scene self-talk:", "<d>"):
            i0 = mid.find(key)
            if i0 >= 0 and (insert_at is None or i0 < insert_at):
                insert_at = i0
        if insert_at is None:
            mid = mid.rstrip() + " " + rule + " "
        else:
            mid = mid[:insert_at].rstrip() + " " + rule + " " + mid[insert_at:].lstrip()
        return pre + marker + mid + post
    return text.rstrip() + "\n" + rule


def ensure_speaker_semantics_rules(prompt: str, *, has_speaking: bool = False,
                                   has_monologue: bool = False, single_inner: bool = False) -> str:
    """Keep identity / self-talk / single-inner rules intact after Strata polish.

    For an entire-scene inner monologue, also neutralize leftover boilerplate that
    would force lip sync, an open mouth at 0.0 s, or "never as a voice-over".
    Mixed scenes keep per-turn rules and are not rewritten into all-mouths-closed.
    """
    text = prompt or ""
    if H3_NO_VOICE_SPOKEN_RULE in text and not (has_speaking or has_monologue or single_inner):
        return text  # t467u: 没有一句真话：不写「只说这一场的讲话原文」（那句会让模型以为有话要念）
    text = _inject_locked_rule(text, SPOKEN_SOURCE_RULE)
    if not (has_speaking or has_monologue or single_inner):
        return text
    text = _inject_locked_rule(text, SPEAKER_MARK_IDENTITY_RULE)
    if has_speaking or has_monologue or single_inner:
        text = _inject_locked_rule(text, AUDIBLE_FROM_SPEAKING_RULE)
        text = _inject_locked_rule(text, SPEAK_LINE_ONCE_RULE)
    if has_monologue or single_inner:
        text = _inject_locked_rule(text, H3_MONOLOGUE_NO_LIPSYNC_RULE)
    if single_inner:
        text = _inject_locked_rule(text, SINGLE_INNER_MONOLOGUE_RULE)
        text = _inject_locked_rule(text, SINGLE_INNER_ONE_VOICE_RULE)
        if H3_ALTERNATING_SPEAKERS_CLAUSE in text:
            text = text.replace(H3_ALTERNATING_SPEAKERS_CLAUSE, H3_SINGLE_INNER_SILENT_CAST_CLAUSE)
        if H3_LIP_SYNC_LINE in text:
            text = text.replace(H3_LIP_SYNC_LINE, H3_INNER_VO_NO_LIPSYNC_LINE)
        swaps = (
            ("spoken dialogue, not a voice-over or inner monologue",
             "off-mouth delivery of that same actor's exact speaking text, mouth closed, not another narrator"),
            ("visibly moving their lips with every word",
             "keeping the mouth closed with no lip sync while delivering the exact speaking text"),
            ("their lips moving in sync with the voice track",
             "their exact speaking text heard with the mouth closed (no lip sync)"),
            ("No narrator, no voice-over.",
             "No separate narrator; do not narrate visual or invent extra speech."),
            ("the first speaker's mouth is already open and forming that syllable in the very first frame",
             "the mouth stays closed in the very first frame, with no speaking lip motion"),
        )
        for src, dst in swaps:
            text = text.replace(src, dst)
    return text


def ensure_h3_monologue_no_lipsync_rules(prompt: str, *, has_monologue: bool) -> str:
    """t241u: 场景含自言自语时，保证无口型规则句仍在提示词里（Strata 打磨后复检）。"""
    if not has_monologue:
        return prompt or ""
    return ensure_speaker_semantics_rules(prompt, has_speaking=True, has_monologue=True)


def build_h3_prompt(scenes, *, frames: str = "one", transition=None, style: str = "", region: str = "", era: str = "",
                    language: str = "", camera: str = "none", cut: str = "still", audio_mode: str = "none", start_image: str = "",
                    seconds: float = 6.0, use_visual: bool = True, use_speaking: bool = True, fyi: str = "",
                    stage=None, speaker_notes: dict | None = None, portrait_pictures: dict | None = None,
                    speech_speed: float = 1.0, text: str = "", speaking_as_story: bool = False,
                    use_actor: bool = True, faithful: bool = False, style_evolution: str = "", performance: bool = False,
                    develop: str = "") -> str:
    """t165u: 场景内容 → MiniMax H3 官方格式提示词。
    t422u/t424u: ``use_actor`` False = 没勾人物：不加人（No new people），不写地域 / 时代 / 舞台；
    ``faithful`` = 场景描述、讲话、讲话当故事内容、人物都没勾：只让 <Picture 1> 本身动起来，不用场景里的人物 / 讲话。
    t416u: ``speaking_as_story`` = 讲话当故事内容：讲话不说出来，用画面演；没人说话，只有音效、没有音乐。t191u: stage = 故事舞台（一句 Story stage:）。
    t150u: speaker_notes = {说话人序号: 括号描述}（Strata 看图写的；没有就用画面描述里讲这个人的小句）；
    portrait_pictures = {说话人序号: <Picture k> 的 k}（参考图工作流）。"""
    scs = [s for s in (scenes or []) if isinstance(s, dict)]
    story_texts = []
    if speaking_as_story:  # t416u
        story_texts = [t for t in (speaking_story_text(s) for s in scs) if t]
        scs = speaking_story_scenes(scs)
        use_speaking = False
        audio_mode = "none"
    if faithful:  # t422u: 只按图：场景资料（人物、讲话、画面描述）一概不用
        scs, use_visual, use_speaking, use_actor, audio_mode = [], False, False, False, "none"
    if audio_mode == "music":  # 配背景：嘴巴不动，不对口型
        use_speaking = False
    if not use_actor:  # t424u: 没勾人物：不写地域 / 时代 / 舞台
        region, era, stage = "", "", None
    sc = scs[0] if scs else {}
    # t457u: 拆出来的单独动作那一节（只有括号）：只做动作，不说话
    _act_only = bool(use_speaking and audio_mode == "none" and not speaking_as_story
                     and speak_action_is_action_only(str(sc.get("speak_action") or "")))
    two = frames == "two"
    lang = ""
    try:
        import config

        lang = config.audio_language_label(language) if (language or "").strip() else ""
    except Exception:  # noqa: BLE001
        lang = ""
    lang = lang or "Chinese"
    import project_manager

    if not str(develop or "").strip():
        develop = "perform" if speaking_as_story else "speak"
    from utility.scene_beats import DEVELOP_DUB, normalize_develop

    develop = normalize_develop(develop)
    if develop in DEVELOP_DUB:  # 配背景：只有动作，不对口型
        use_speaking = False
    first = (H3_FL2V_STILL_LINE if str(develop).strip() == "still" else H3_FL2V_LINE).format(end=float(seconds)) if two else H3_I2V_LINE
    if two:
        first = first + " " + video_two_frame_transition_arrival(cut)
        if normalize_video_transition(cut, camera) in ("once", "once_time"):
            first = first.replace(
                "Do not cut to another shot, do not change to another angle, and do not add anything that is not already in these two stills. ",
                "The one transition goes to the scene and the situation that Picture 2 needs. "
                "Do not transition away from Picture 2. Do not add anything that is not already in these two stills. ",
            )
    era_s, reg_s = str(era or "").strip(), str(region or "").strip()
    place = era_s if (reg_s and reg_s in era_s) else ", ".join(x for x in (era_s, reg_s) if x)
    shot_style = "Open on <Picture 1> in its original style" if style_evolution and not two else _h3_style(style)
    shot = [f"[Shot 1] {shot_style}" + (f", set in {place}" if place else "") + "."]
    if style_evolution and not two:
        shot.append(style_evolution)
    else:
        shot.append(video_art_style_lock_rule(style, pic="<Picture 1>"))
    _cut_key = normalize_video_transition(cut, camera)
    shot.append(video_one_shot_rule("<Picture 1>", speaking=bool((use_speaking and not _act_only)
                                                                 or audio_mode in ("talk", "sing")),
                                    cut=_cut_key, toward_last=two, hold_camera=False))  # 镜头可以在这一张图里转
    shot.append(video_props_lock_rule("<Picture 1>", toward_last=two))  # 有尾帧：东西从首帧慢慢变成尾帧
    shot.append(video_nothing_new_rule("<Picture 1>"))  # 图里有什么就是什么：不加人、不加动物
    shot.append(video_same_faces_rule("<Picture 1>"))  # 起始图里的人不能换成别人
    from utility.scene_beats import video_develop_line

    if not faithful:
        if audio_mode == "talk":
            shot.append(VIDEO_TALK_DEVELOP_LINE)
        else:
            shot.append(video_develop_line(develop))
        from utility.scene_beats import scene_has_story, video_no_story_line

        if scs and not any(scene_has_story(scene) for scene in scs):
            shot.append(VIDEO_TALK_NO_STORY_LINE if audio_mode == "talk" else video_no_story_line(develop))
        if audio_mode == "music":
            shot.append(
                "Mouths stay closed for the whole clip. No lip sync. "
                "Even if the music has a singing voice or a speaking voice, "
                "nobody on screen moves their lips to that voice. "
                "Body movement, gesture, and expression follow the mood and rhythm of the music."
            )
    if faithful:
        shot.append(video_faithful_rule("<Picture 1>"))  # t422u
    if not use_actor:
        shot.append(video_no_new_people_rule("<Picture 1>"))  # t422u
    try:
        from utility import story_stage as _ss

        if _ss.short_line(stage):
            shot.append(_ss.short_line(stage))
    except Exception:  # noqa: BLE001
        pass
    rows = _scene_speakers(sc)
    names = [(_speaker_identity(r)[1] + " " + _speaker_identity(r)[0]).strip() for r in rows]
    pic = "<Picture 1>"
    who_all = " and the ".join(names)
    if performance:
        shot.append(f"Keep the setting, objects and background people from {pic}.")
    elif rows and isinstance(transition, dict):
        shot.append(f"The {who_all} shown in {pic} keep their appearance and clothing.")
    elif rows and not two:
        shot.append(f"The {who_all} shown in {pic} " + ("stays" if len(rows) == 1 else "stay")
                    + " in the same place, preserving appearance, clothing, positions and the layout of the scene.")
    elif not two:
        shot.append(f"The scene shown in {pic} stays the same place, preserving its layout, objects and colors.")
    else:
        shot.append(
            "The place changes only from <Picture 1> into <Picture 2>. "
            "Do not cut to any other place, room or view, even if the story names one. "
            "（地方只从首帧变成尾帧。故事里写了别的房间或别的景，也不要切过去。）"
        )
    if rows and not performance:
        shot += cast_lock_lines([_speaker_identity(r)[0] for r in rows], background_ok=True)  # t182u / t156u
    if text in IMAGE_TEXT_KEEP_CHOICES:  # t321u: 保留 / 关键字作背景：第二条说明（不是讲话、不是字幕）
        shot.append(VIDEO_IMAGE_KEYWORDS_RULE)
    _turns0 = h3_speaker_map(sc)[1] if use_speaking else []
    _h3_flags = _h3_turn_flags(_turns0)
    if not _h3_flags["any_mono"] and speaking_has_monologue(scene_speaking_source(sc)):
        # Map may have dropped the flag; still honor shared parser marks.
        _h3_flags = {**_h3_flags, "any_mono": True, "single": speaking_is_single_inner_monologue(scene_speaking_source(sc))}
    _single_inner = bool(_h3_flags["single"] or speaking_is_single_inner_monologue(scene_speaking_source(sc)))
    _mixed_mono = bool(_h3_flags["mixed"] or (_h3_flags["any_mono"] and not _single_inner and _h3_flags.get("any_dialogue", not _h3_flags["all_mono"])))
    if _single_inner:
        _mixed_mono = False
    _spk_names = []  # t156u: 说话的人
    for _n, *_x in _turns0:
        if 1 <= _n <= len(rows):
            _nm = _speaker_identity(rows[_n - 1])[0]
            if _nm and _nm not in _spk_names:
                _spk_names.append(_nm)
    visual = " ".join(str(s.get("visual") or "").strip() for s in scs).strip() if use_visual else ""
    if _turns0 and visual and not _single_inner:
        visual = h3_talk_visual(visual).strip()  # t156u: keep thinking poses for entire-scene inner VO
    vis_all = " ".join(str(s.get("visual") or "") for s in scs)
    if _turns0 and not _single_inner:
        vis_all = h3_talk_visual(vis_all)  # t156u
    if isinstance(transition, dict):
        for key in ("时空", "人物", "特效"):
            v = str(transition.get(key) or "").strip()
            if v:
                visual = (visual + " " + v).strip()
                vis_all += " " + v
    if visual:
        # t223u: actor is sole position source — do not rewrite visual seats; strip named-speaker
        # left/right/seat clauses from the prompt copy only (stored scene visual is untouched).
        _has_actor_side = any(speaker_side_token(actor_scene_note(r)) for r in rows)
        if _has_actor_side:
            _vc = actor_visual_side_conflicts(rows, visual)
            if _vc:
                _msg = "; ".join(f"{nm}: actor={a} visual={v}" for nm, a, v in _vc)
                print(f"[H3 speaker side] t223 ignore visual positioning (actor truth): {_msg}")
            visual = strip_named_position_from_visual(visual, [_speaker_identity(r)[0] for r in rows])
            vis_all = strip_named_position_from_visual(vis_all, [_speaker_identity(r)[0] for r in rows])
        shot.append(SILENT_VISUAL_PREFIX + f"{visual.rstrip('。.')}.")
        shot += pose_move_lines(visual, [_speaker_identity(r)[0] for r in rows], strict=True,
                                skip=_spk_names)  # t182u / t156u: 只写真的变化，说话的人不走动
        shot += in_scene_direction_lines(visual, [_speaker_identity(r)[0] for r in rows])  # t181u
    turns = h3_speaker_map(sc)[1] if use_speaking else []  # t150u: <N> 严格对到 actor 第 N 个人
    story = str(sc.get("story_content") or "").strip()
    if use_speaking and story and project_manager.scene_is_story_act(sc):
        shot.append(f"Action: {story}")
    talk = bool(turns)
    cut = normalize_video_transition(cut, camera)
    camera = normalize_video_camera(camera)
    changes = lighting_change_requested(vis_all) or cut in ("time", "once_time")
    if not changes:
        light = minimax_lighting_phrase(vis_all, start_image)
        if two:
            light = ("Light changes only as <Picture 1> becomes <Picture 2>. "
                     "Do not cut to another time of day or another view. "
                     "（光线只随着首帧变成尾帧。不要切到别的时间和别的景。）")
        elif light.startswith("It is night"):  # H3: 室内外都适用的写法
            light = (f"It is night throughout: the same darkness outside and the same lights as in {pic}, "
                     "unchanged from the first frame to the last.")
        if talk and two:
            light = light.rstrip(".") + "; the light, the time of day, the view outside and everyone's clothes " \
                    "end matching <Picture 2>. If the middle changed them, they return gradually to <Picture 2>."
        elif talk:
            light = light.rstrip(".") + "; this is one continuous real-time moment, so the light, the time of day, " \
                    "the view outside and everyone's clothes stay exactly the same from the first frame to the last."
        shot.append(light)
    _h3_cam = _H3_CAMERA.get("two" if two and (camera or "none") == "none" else (camera or "none"), "")
    if _h3_cam:
        if two:
            _h3_cam = _h3_cam.rstrip() + " " + VIDEO_CAMERA_RETURN_LINE
        shot.append(_h3_cam)
    shot.append(_video_transition_line(cut, two_frames=two).lstrip("* ").strip())
    # 台词：(S1)(S2) = actor 第 1/2 个人；每句写清谁说、谁闭嘴，换人时口型换人（t150u），声音描述只在第一次出现时写
    _names = [_speaker_identity(r)[0] for r in rows]
    # t223u: actor brackets = sole position source; visual positioning never merged into Speaker map
    _side_conflicts = actor_visual_side_conflicts(rows, vis_all)
    if _side_conflicts:
        _msg = "; ".join(f"{nm}: actor={a} visual={v}" for nm, a, v in _side_conflicts)
        print(f"[H3 speaker side] visual position ignored (actor truth): {_msg}")
    notes = {}
    for k, nm in enumerate(_names, 1):
        actor_n = actor_scene_note(rows[k - 1] if k <= len(rows) else {})
        strata_n = (speaker_notes or {}).get(k) or ""
        look = prefer_actor_speaker_look(actor_n, strata_n)  # t223u / t222u / t158u
        note = merge_speaker_note(look, h3_visual_person_note(vis_all, nm, _names))
        if nm in _spk_names and not _single_inner:
            note = strip_mouth_cover(note)  # t156u: 对白时不留挡嘴；内心独白保留思考姿势
        if note:
            notes[k] = note
    shot.extend(actor_scene_actions(rows))
    if use_speaking:
        _move_bits = []
        # t467u: 纯动作那一节，动作已经在「Action-only clip」里按顺序写了一遍；不再写
        # 「… never says these words: <中文动作>」（「says these words」紧挨中文，模型就把动作念出来）。
        for _mn, _act in ([] if _act_only else speak_action_moves(sc)):
            if 1 <= _mn <= len(rows):
                _mname = _speaker_identity(rows[_mn - 1])[0] or f"S{_mn}"
            else:
                _mname = f"S{_mn}"
            _move_bits.append(f"(S{_mn}) {_mname} only acts, mouth closed, and never says these words: {_act}")
        if _move_bits:
            shot.append(
                "Parentheses in the speaking text are that person's action only. "
                "Do not speak them, do not lip-sync them, and do not turn them into dialogue. "
                + " ".join(_move_bits) + "."
            )
        _cue_line = sound_cue_line(speak_action_sound_cues(sc.get("speak_action") or ""))
        if _cue_line:
            shot.append(_cue_line)
        # t452u / t453u: 秒数按生成时的语速档换算（不加音频时 MiniMax 会把整场压进这段长度）
        if _act_only:  # t457u: 这一节就是一个单独动作，不用分拍规则
            shot.append(h3_action_only_line(sc, float(seconds or 0)))
        else:
            shot.extend(speak_beat_rule_lines([sc], float(speech_speed or 1.0) if audio_mode == "none" else 1.0))
    timeline = h3_speaker_timeline(sc) if (turns and audio_mode == "talk") else []
    _pace = float(speech_speed or 1.0)
    if turns and audio_mode == "none":  # t151u: 不加音频：配音的起止秒按说快后的语速换算，放得下才写
        _tl = h3_speaker_timeline(sc)
        if _tl and _tl[-1][1] * _pace <= float(seconds or 0) + AUTO_LENGTH_SLACK:
            timeline = [(round(a * _pace, 2), round(b * _pace, 2), n) for a, b, n in _tl]
    said = _h3_dialogue_sentences(
        rows, turns, lang=lang, audio_mode=audio_mode, notes=notes, timeline=timeline,
        single_inner=_single_inner,
    )
    _silent = None  # t453u: 单独动作拍放进台词时间线（MiniMax 不会给没写进时间线的不说话部分时间）
    if said and use_speaking and audio_mode == "none" and not _single_inner:
        said, _silent = h3_silent_beats(sc, rows, said, seconds=float(seconds or 0))  # t456u: 动作拍不压缩
    if rows and (said or audio_mode == "talk"):
        shot.append(h3_speaker_map_line(rows, notes, portrait_pictures,
                                       inner_vo=_single_inner, mixed_mono=_mixed_mono,
                                       audible_ids=[tr[0] for tr in turns]))
    if said and audio_mode != "sing":
        shot.append(h3_lip_sync_with_silent_beats(h3_lip_sync_line(turns, single_inner=_single_inner), _silent))
        _silent_names = [nm for nm in _names if nm and nm not in _spk_names]
        _cam = h3_on_camera_line(_spk_names, inner_vo=_single_inner, mixed_mono=_mixed_mono,
                                 first_is_mono=_h3_flags["first_mono"], silent_names=_silent_names)
        if _cam and _silent:  # t453u
            _cam = _cam.replace("the actions in the description happen while they say their lines.",
                                "the actions in the description happen while they say their lines, except the silent "
                                "action beats, which play on their own with closed lips and take their own time.")
        if _cam:
            shot.append(_cam)  # t156u / t283u
        if _single_inner:
            shot.append(SINGLE_INNER_MONOLOGUE_RULE)
            shot.append(AUDIBLE_FROM_SPEAKING_RULE)
            shot.append(SINGLE_INNER_ONE_VOICE_RULE)
            shot.append(SPEAK_LINE_ONCE_RULE)
        if any(len(tr) > 4 and tr[4] for tr in turns) or speaking_has_monologue(scene_speaking_source(sc)):
            shot.append(H3_MONOLOGUE_NO_LIPSYNC_RULE)  # t241u
        shot.append(SPEAKER_MARK_IDENTITY_RULE)
    if said and audio_mode == "none" and _pace < 0.999:
        shot.append(h3_speech_pace_line(_pace, seconds, (_silent or {}).get("total", 0.0)))
    if said:
        if _silent:
            shot.append(_silent["summary"])  # t453u
        if not _single_inner and audio_mode != "sing":  # t490u: 逐句定位说话人（Strata 不许删）
            shot.extend(speaker_line_checklist(rows, turns, notes, portrait_pictures))
        shot.append(H3_SPOKEN_LEAD)  # t336u: 讲话 = 音轨 + 一字不多不少，一次，紧挨在台词前
        shot.append(" ".join(said))
        if audio_mode == "sing":
            shot.append("Lips, breath and body move with the song.")
        elif _single_inner:
            if len(rows) > 1:
                shot.append(H3_SINGLE_INNER_SILENT_CAST_CLAUSE)
            else:
                shot.append("The character acts naturally with the mouth closed and delivers the exact speaking text off-mouth.")
        elif len(rows) > 1:
            shot.append(H3_ALTERNATING_SPEAKERS_CLAUSE)
        else:  # t156u: 一个人的场景没有「另一个人在听」
            shot.append("The speaker talks naturally, with expressions and small gestures that match the words.")
    if said and audio_mode == "talk":
        if _single_inner:
            shot.append("The provided voice recording is that actor's exact speaking line; the mouth stays closed (no lip sync).")
        else:
            shot.append(
                "Their voices and lip movements follow the provided voice recording. "
                + VIDEO_TALK_BODY_LINE
            )
    if said:
        pass
    elif audio_mode == "sing" and rows:
        shot.append(f"{_h3_speaker_phrase(rows[0])[0].upper() + _h3_speaker_phrase(rows[0])[1:]} (S1) sings along with the song, "
                    "lips, breath and body moving with the music.")
    elif audio_mode == "talk" and rows:
        shot.append(
            f"{_h3_speaker_phrase(rows[0])[0].upper() + _h3_speaker_phrase(rows[0])[1:]} (S1) speaks, lips moving with the voice. "
            + VIDEO_TALK_BODY_LINE
        )
    elif not talk:
        if two and rows:
            shot.append("Nobody speaks; the people keep their lips closed and perform this scene with rich actions "
                        "at normal speed or faster, about 1.5 times normal speed. They are not in slow motion.")
        else:
            shot.append("Nobody speaks; the people keep their lips closed and act through small natural movements."
                        if rows else "Only gentle natural movement in the scene.")
    if speaking_as_story:  # t416u
        shot.append(SPEAKING_STORY_SILENT_RULE)
        _part_line = story_part_line(sc)
        if _part_line:
            shot.append(_part_line)
        if story_texts:
            shot.append(SPEAKING_STORY_SHOW_RULE)
            _story_line = " ".join(t.rstrip("。.") + "." for t in story_texts)
            if two:
                _story_line = ("Act this only by changing <Picture 1> into <Picture 2>. "
                               "If this text names a place, a table or a window that is in neither picture, ignore it and do not show it. "
                               + _story_line)
            shot.append(f"{SPEAKING_STORY_LABEL}: " + _story_line)
    if two:
        shot.append("Only the background moves gradually and evenly from <Picture 1> toward <Picture 2> across the whole clip "
                    "and ends exactly on Picture 2. Do not hold the opening background and jump to Picture 2 in the last moment. "
                    "The people are not in slow motion: they act at normal speed or faster, about 1.5 times normal speed, "
                    "with rich actions that perform this scene. " + VIDEO_LAST_FRAME_RETURN_RULE)
        if speaking_as_story:
            shot.append(STORY_FRAME_LOCK)
    extra = "\n".join(ln.strip() for ln in str(fyi or "").splitlines() if ln.strip())
    if extra:
        shot.append("Direction: " + " ".join(extra.split()))
    if audio_mode == "music":
        sound = "The given music. Nobody on screen sings or speaks."
        music = "the given music"
    elif audio_mode == "sing":
        sound = "The singing voice from the song, with soft room ambience underneath."
        music = "N/A"
    else:
        sound = ("Natural ambience of the place shown in the pictures, with small movement sounds and the rustle of clothing."
                 if talk or rows else "Natural ambient sound of the place.")
        music = "N/A"
        if speaking_as_story:  # t416u: 只有音效
            sound = SPEAKING_STORY_SOUND_RULE
        elif _act_only:  # t457u / t464u: 纯动作：不说话，可以按场面需要加音效
            sound += " " + ACTION_ONLY_SFX_RULE
        _cue_sound = sound_cue_line(speak_action_sound_cues(sc.get("speak_action") or ""))
        if _cue_sound:
            # t475u: 写了音效时不说「安静的室内」，免得把方括号里的音效压掉
            sound = _cue_sound + " " + sound.replace(
                "Natural ambience of the place shown in the pictures",
                "Natural ambience of this place")
            music = "as written in the square brackets"
        if _silent and not speaking_as_story:  # 已有的纯圆括号动作：提示词里补音效或一小段音乐，不补语气词
            sound += (" During each silent action beat the action is not spoken; it keeps its own time, about 1 to 2 "
                      "seconds by how much there is to do. A beat that is only an action in parentheses carries "
                      "[sound effect or a short phrase of music]. That bracket is not spoken and is not an interjection.")
            if _cue_sound:
                sound += " Where a beat already has square brackets, use only that sound."
            else:
                music = "one sound effect or a short phrase of music fitted to the action and this place"
    # t467u: 没有一句真话（不送场景音频、不是讲话当故事内容）：开头写清没有对白 / 旁白 / 画外音，没人说话；
    # 正文「Spoken words」换成「没有」；声音只有音效和环境声（纯动作的音效那句照旧）。
    _no_voice = bool(not said and audio_mode == "none" and not speaking_as_story and not _single_inner
                     and not speaking_has_monologue(scene_speaking_source(sc)))
    if _no_voice or speaking_as_story:
        # 表演故事也没有台词。不写这句的话，后面会补上「把讲话原文念出来」，模型就切到一个对坐说话的新场景。
        shot.append(H3_NO_VOICE_SPOKEN_RULE)
        if _no_voice:
            sound = sound.rstrip() + " " + NO_VOICE_SOUND_LINE
    # t321u: 禁字幕只在物理第一行说一次（ensure_video_no_subtitle_first_line），这里不再重复
    _shot_text = " ".join(shot)
    if audio_mode == "talk":
        _shot_text = talk_allow_body_move(_shot_text)
    raw = (first + "\n\nintegrated_multimodal_description: " + _shot_text
           + "\n\noverall_soundscape: " + sound + "\n\nnon_diegetic_music: " + music)
    if _no_voice:
        raw = VIDEO_NO_VOICE_RULE + "\n\n" + raw
    _has_mono = any(len(tr) > 4 and tr[4] for tr in turns) or speaking_has_monologue(scene_speaking_source(sc))
    if speaking_as_story:
        _has_mono = False
    result = ensure_speaker_semantics_rules(
        raw, has_speaking=bool(said or _has_mono) and not speaking_as_story,
        has_monologue=_has_mono, single_inner=_single_inner and not speaking_as_story,
    )
    # t336u: 不再在末尾附整段 BEGIN_SPOKEN_TRANSCRIPT：台词已经（带说话人和时间）在 <d> 里，
    # 再写一遍 MiniMax 会把一句话说两遍。没有台词时上面已经写了「Nobody speaks」。
    _ev = "to_style_return" if "Style round trip" in str(style_evolution or "") else "keep"
    return ensure_video_no_subtitle_first_line(result, cut=cut, evolve=_ev, two_frames=(frames == "two"))  # 来回演进


def _video_prompt_assemble(*, head_label: str, style: str, choices: str, instruction: list,
                           language: str, payload: list, extra_sections: dict | None = None) -> str:
    lang_label = ""
    try:
        import config

        lang_label = (config.audio_language_label(language) or "") if (language or "").strip() else ""
    except Exception:  # noqa: BLE001
        lang_label = ""
    parts = {"Visual_Style": style, "Video_choices": choices}
    parts.update(extra_sections or {})
    parts["Instructions"] = "\n".join(f"- {line}" for line in instruction if line)
    if lang_label:
        parts["Audio"] = f"- Spoken language: {lang_label}. Every spoken word is delivered in {lang_label}."
    content = _plain_payload(payload)  # t163u: 纯文字，不用 JSON 引号
    if any(isinstance(p, dict) and any(k in p for k in ("speaking", "dialogue", "narration")) for p in payload or []):
        content = SPOKEN_AUDIO_ONLY_LABEL.replace("speaking lines below", "speaking / dialogue / narration below") \
            + "\n" + content  # t321u
    parts["Story_Scene_Content"] = content
    return "\n\n".join(f"{k}:\n{v}" for k, v in parts.items())


def _video_payload(scenes: list, *, variant: str, host_narrator: str, use_visual: bool,
                   use_speaking: bool, cast: list, content_key: str, with_act: bool = False) -> list:
    raw = scene_payload_for_notebooklm_export(scenes, "video", variant, narrator=host_narrator, use_visual=use_visual)
    src = [s for s in (scenes or []) if isinstance(s, dict)]
    out: list = []
    for idx, sc in enumerate(raw):
        if not isinstance(sc, dict):
            continue
        orig = src[idx] if idx < len(src) else {}
        slim: dict = {}
        if use_visual and sc.get("visual"):
            slim["visual"] = sc["visual"]
        if cast and sc.get("actor"):
            slim["actor"] = sc["actor"]
        if use_speaking and content_key:
            speaking = (sc.get("speak_action") or "").strip()
            if content_key == "story_content":
                # Story Act：story_content；旧数据只有 speaking 时，把 speaking（去掉 <N>）当作要演的内容
                act = str(orig.get("story_content") or sc.get("story_content") or "").strip()
                act = act or _strip_speech_marks(speaking)
                if act:
                    slim["story_content"] = act
                # Keep marked self-talk so the same actor's inner voice can be heard as VO.
                src_speak = scene_speaking_source(orig, allow_story_content=True) or speaking
                if src_speak and speaking_has_monologue(src_speak):
                    slim["speak_action"] = src_speak
            elif content_key == "dialogue":
                script = dialogue_script(orig)
                if script:
                    slim["dialogue"] = script
            elif content_key == "narration":
                combined = _strip_speech_marks(speaking)
                if combined:
                    slim["narration"] = combined
                act = str(orig.get("story_content") or "").strip()  # t262: 故事表演：画外音的同时人物演的事
                if act and with_act:
                    slim["story_content"] = act
            else:
                if speaking:
                    slim["speak_action"] = speaking
            if with_act and content_key in ("dialogue", "speaking") and "story_content" not in slim:
                act = str(orig.get("story_content") or "").strip()  # t263: 故事表演：讲员讲解的同时人物演的事
                if act:
                    slim["story_content"] = act
        out.append(slim)
    return out


def _cast_name(row: dict) -> str:
    import project_manager

    body, _m = project_manager.split_actor_motion(row.get("body") or "")
    bits = [b for b in body.split("/") if b.strip()]
    if row.get("role") == "host":
        return "讲员"
    return bits[3].strip() if len(bits) >= 4 else (row.get("label") or "人物")


def people_count_line(cast: list, where: str = "clip") -> str:
    """有名单时的人数规则（视频 where="clip" / 图片 where="picture"）。"""
    n = len(cast)
    names = ", ".join(_cast_name(r) for r in cast)
    who = "person is" if n == 1 else "people are"
    return (
        f"Cast lock: exactly {n} {who} in this {where}: {names}. Every visible person is one of them, matching their "
        f"gender, age band, look, and portrait, and exactly {n} " + ("person is" if n == 1 else "people are") + " visible" + (" from start to end" if where == "clip" else "") + "."
        f" Never add anyone else "
        "(no child, extra, passer-by, background figure, reflection, or silhouette) and never show anyone twice. "
        f"Any other figure already in {'picture 1' if where == 'clip' else 'the base picture'} stays a still, faceless part of the scenery and never becomes a character."
    )


def scene_cast_lock_line(scenes: list, use_actor: bool, where: str = "clip") -> str:
    """图片提示用：有名单 → 人数锁定；没名单 → 只能是图里已有的人。"""
    cast = _video_cast([s for s in (scenes or []) if isinstance(s, dict)], use_actor)
    return people_count_line(cast, where) if cast else PEOPLE_NO_CAST_LINE


PEOPLE_NO_CAST_LINE = (
    "Cast lock: only the people already in picture 1 appear. Never add anyone (no child, extra, passer-by, "
    "background figure, reflection, or silhouette) and never show anyone twice."
)


def _video_people_lines(cast: list, frames: str, host_narrator: str, override: str, narrative: str) -> list:
    if not cast:  # t422u: 没勾人物：不加图里没有的人（锁定句）
        return [video_no_new_people_rule("picture 1 and picture 2" if frames == "two" else "picture 1")]
    first_ref = 3 if frames == "two" else 2
    lines = [
        f"People: ``actor`` lists who is in the clip (gender/age band/ethnicity/name; the face and body look that age band). "
        f"Pictures from picture {first_ref} on, if pasted, are their portraits in ``actor`` order.",
        people_count_line(cast),
    ]
    if any(r.get("role") == "host" for r in cast) and (host_narrator or "").strip():
        lines.append(f"The 讲员 in ``actor`` is the project host: {host_narrator.strip()}.")
    if override and narrative not in ("tech", "exec"):
        lines.append(f"Draw every person as {override}; keep name, role, gender, and age, ignore other ethnicity or period hints.")
    return lines


def build_video_flow_prompt(
    *,
    frames: str,
    background: str,
    evolve: str,
    visual_style: str,
    scene_content: list,
    language: str = "",
    host_narrator: str = "",
    camera: str = "none",
    cut: str = "still",
    motion: str = "",
    narrative: str = "story",
    text: str = "erase",
    use_visual: bool = True,
    use_speaking: bool = True,
    use_actor: bool = False,
    actor_override: str = "",
    story_style: str | None = None,
    speaking_as_story: bool = False,
    host_portrait: bool | None = None,
    seconds: float = 0.0,
    develop: str = "",
) -> str:
    """生场视频提示词。每一点只写一次：画面 / 风格、表现形式（叙事风格）、谁说话（故事风格）、人物、文字、运镜、声音，
    然后是口语语言和场景内容。
    t416u: ``speaking_as_story`` = 讲话当故事内容（没人说话、只有音效；讲话写成 Story_Content 用画面演）。
    t263: ``host_portrait`` = 场景里的讲员有没有肖像（True 出镜 / False 画外音）；不给（None）就按场景 actor 里的讲员现查讲员库。
    没有「不知道」：写进提示词的永远是 a / b / c 中的一种。"""
    if frames not in {k for k, _ in VIDEO_FLOW_FRAME_CHOICES}:
        frames = "one"
    if background not in {k for k, _ in VIDEO_FLOW_BACKGROUND_CHOICES}:
        background = "none"
    evolve = "keep" if frames == "two" else normalize_video_evolve(evolve)
    raw_camera = str(camera or "").strip()
    if (raw_camera in ("", "none")) and (motion or "").strip() in _MOTION_TO_CAMERA:
        raw_camera = _MOTION_TO_CAMERA[(motion or "").strip()]
    if (motion or "").strip() == "延时 (Time-lapse)" and not str(cut or "").strip():
        cut = "time"
    cut = normalize_video_transition(cut, raw_camera)
    camera = normalize_video_camera(raw_camera)
    if narrative not in SLIDE_FLOW_NARRATIVE_NOTES:
        narrative = "story"
    if text not in {k for k, _ in FLOW_CAPTION_CHOICES}:
        text = "erase"
    sstyle = normalize_story_style(story_style) or project_story_style()
    style = (visual_style or "").strip() or "realistic"
    scenes = [s for s in (scene_content if isinstance(scene_content, list) else []) if isinstance(s, dict)]
    use_visual, use_speaking, use_actor = bool(use_visual), bool(use_speaking), bool(use_actor)
    story_texts = []
    _part_line = story_part_line(scenes[0]) if (speaking_as_story and scenes) else ""
    if speaking_as_story:  # t416u
        story_texts = [t for t in (speaking_story_text(s) for s in scenes) if t]
        scenes = speaking_story_scenes(scenes)
        use_speaking = False
    if not (use_visual or use_speaking or use_actor or story_texts):
        raise ValueError("场景描述、讲话、人物至少要选一项。")
    cast = _video_cast(scenes, use_actor)
    mode, host_case, vis_cast, vis_scenes, dir_scenes = _video_act_plan(sstyle, cast, scenes, host_portrait, style)  # t263
    from utility.scene_beats import DEVELOP_DUB, normalize_develop

    if not str(develop or "").strip():
        develop = "perform" if speaking_as_story else "speak"
    develop = normalize_develop(develop)
    if develop in DEVELOP_DUB:  # 配背景：只有动作，不对口型
        use_speaking = False
    speech, content_key = _video_speech_rules(sstyle, narrative, cast, scenes, host_narrator, use_speaking, host_case)
    instruction = [_video_style_line(frames, evolve, style, camera, seconds)]
    if evolve == "keep":  # t369u: 画风锁定（演进到目标风格时不锁）
        instruction.append(video_art_style_lock_rule(style, pic="picture 1"))
    instruction.append(video_one_shot_rule("picture 1", speaking=use_speaking, cut=cut, hold_camera=False))  # 镜头可以在这一张图里转
    instruction.append(video_props_lock_rule("picture 1"))  # t388u: 手里 / 桌上的东西不变
    instruction.append(video_nothing_new_rule("picture 1"))  # 图里有什么就是什么：不加人、不加动物
    instruction.append(video_same_faces_rule("picture 1"))  # 起始图里的人不能换成别人
    if use_visual:
        instruction.append(
            "``visual`` describes the place, the action, and the angle; act it out inside picture 1. "
            "It is silent picture direction: never read, summarize, or translate it into speech."
        )
    instruction.append(_video_form_line(narrative, mode, host_case))
    from utility.scene_beats import video_develop_line

    instruction.append(video_develop_line(develop))
    from utility.scene_beats import scene_has_story, video_no_story_line

    if scenes and not any(scene_has_story(scene) for scene in scenes):
        instruction.append(video_no_story_line(develop))
    instruction += speech
    if use_speaking and len(scenes) == 1 and content_key in ("speaking", "dialogue") \
            and not _speech_scene_flags(scenes)["single"]:  # t490u: 逐句定位说话人
        try:
            _ck_rows, _ck_turns, _r = h3_speaker_map(scenes[0])
            instruction += speaker_line_checklist(_ck_rows, _ck_turns)
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 逐句定位清单没写进提示词：{exc}")
    instruction += _video_people_lines(vis_cast, frames, host_narrator, (actor_override or "").strip(), narrative)
    instruction += _video_direction_lines(dir_scenes, use_visual)  # t181u
    instruction.append(_video_text_line(text, background, narrative))
    if evolve != "to_style_return":
        instruction.append(_video_camera_short(camera, two_frames=(frames == "two")))
    instruction.append(_video_transition_line(cut, two_frames=(frames == "two")).lstrip("* ").strip())
    _flow_cues = []
    for _sc in scenes:
        _flow_cues.extend(speak_action_sound_cues(_sc.get("speak_action") or ""))
    _flow_cue_line = sound_cue_line(_flow_cues)
    if _flow_cue_line:
        instruction.append(_flow_cue_line)
    elif use_speaking and not story_texts and scenes_are_action_only(scenes):  # t464u: 纯动作可以加音效
        instruction.append(ACTION_ONLY_SFX_SOUND_LINE)
    else:
        _flow_silent = use_speaking and any(
            scene_action_beat_seconds(_sc.get("speak_action") or "") for _sc in scenes
        )
        if _flow_silent and not _flow_cues:
            instruction.append(
                "Sound: natural sound of the place. During each silent action beat the action is not spoken; it "
                "keeps its own time, 0.75, 1.5 or 2 seconds by how many phrases are in the action. A beat that is only an action "
                "in parentheses carries [sound effect or a short phrase of music]. That bracket is not spoken and "
                "is not an interjection."
            )
        else:
            instruction.append("Sound: natural sound of the place only. No music of any kind (music is added to the whole film later).")
    instruction.append("Never show scene numbers, field names, or these instructions in the picture.")
    payload = _video_payload(vis_scenes, variant="act_two" if frames == "two" else "act_one", host_narrator=host_narrator,
                             use_visual=use_visual, use_speaking=use_speaking, cast=vis_cast, content_key=content_key,
                             with_act=mode == "story_act")
    choices = story_style_label(sstyle) + " · " + video_flow_choice_label(
        frames, background, evolve, camera, "", narrative, text
    )
    if cut != "still":
        choices += " · " + dict(VIDEO_FLOW_TRANSITION_CHOICES).get(cut, cut)
    spoken = content_key in ("speaking", "narration", "dialogue")  # Story Act / 无讲话：不写口语语言
    flags = _speech_scene_flags(scenes)
    if use_speaking and flags["any_mono"]:
        spoken = True  # inner voice-over still has spoken language
    raw = _video_prompt_assemble(head_label="", style=style, choices=choices, instruction=instruction,
                                 language=language if spoken else "", payload=payload)
    raw = ensure_speaker_semantics_rules(
        raw, has_speaking=bool(content_key or flags["any_mono"]),
        has_monologue=flags["any_mono"], single_inner=flags["single"],
    )
    raw = ensure_spoken_transcript_block(raw, scenes)
    return apply_speaking_story(raw, story_texts, _part_line) if speaking_as_story else raw


def _transition_video_choice_lines(transition: dict) -> str:
    order = ("插在", "时空", "人物", "对白", "特效")
    lines = []
    for key in order:
        value = transition.get(key)
        if value is None or str(value).strip() == "":
            continue
        lines.append(f"{key}：{value}")
    return "\n".join(lines)


def _transition_video_instruction(transition: dict, visual_style: str) -> str:
    """过渡场景的视频说明。形式跟着普通视频提示，内容按这场记下的选择来写。"""
    style = (visual_style or "").strip() or "realistic"
    space = str(transition.get("时空") or "").strip()
    people = str(transition.get("人物") or "").strip()
    speech = str(transition.get("对白") or "").strip()
    effect = str(transition.get("特效") or "").strip()
    chunks: list[str] = [
        """** This clip is a transition between two neighboring scenes. It is not a new story.
** Picture 1 is the opening frame: the last image of the earlier scene.
** Picture 2 is the ending frame: the first image of the later scene.
** The video must travel from picture 1 to picture 2. The audience sees the start, the change, and the end.
** Do not invent a third look that belongs to neither frame.
** Pictures after picture 2, if any are pasted, are actor references in ``actor`` order, skipping 不出现.
** A 人物 reference only shows who is already in these frames."""
    ]
    space_text = {
        "不变": "** Place and time stay as they are. Do not walk into a new place. Do not change day into night.",
        "换地方": "** The change is the place. Show how the people go from picture 1's place to picture 2's place. If one frame is outdoors and the other is indoors, show the door and the step inside. Do not also change the time of day.",
        "换时间": "** The change is the time. Day into night, or night into day, happens in the picture. It is quick. Do not also change the place. Do not explain how long it took with dialogue.",
        "一起变": "** Place and time both change. This is a large jump, a little fantastical, and the clip itself is short. Do not walk the whole road. Arrive.",
    }.get(space)
    if space_text:
        chunks.append(space_text)
    elif space:
        chunks.append(f"** Place and time follow this choice: {space}.")
    people_text = {
        "没有变化": "** The people stay the people already in both frames. Do not add a person. Do not send a person away.",
        "自然增减": "** Compare who is in picture 1 and picture 2. A person who is only in picture 2 comes in calmly: walks in, or is led in. A person who is only in picture 1 leaves calmly. No car, no crash, no shock.",
        "意外增减": "** Compare who is in picture 1 and picture 2. The change of people comes from a surprise, for example a car stopping and someone stepping out, or a sound that brings someone in. Do not invent a person who is in neither frame.",
    }.get(people)
    if people_text:
        chunks.append(people_text)
    elif people:
        chunks.append(f"** People follow this choice: {people}.")
    speech_text = {
        "不说话": """** Nobody speaks. speaking and voiceover stay unspoken. No greeting, no laugh, no sigh said aloud.
** A short piece of music may carry the clip. No lyrics. No mouth moves.
** The clip can also have no music, only the picture and the chosen transition effect.""",
        "简单寒暄": """** At most one or two greetings with no real topic, such as a hello. Do not start the conversation that belongs to the later scene.
** One voice: that line is speaking, voiceover is empty, and actor lists only that person first.
** Two voices: the first person is speaking, the second is voiceover, and actor lists them in that order.
** Mouths move only for those short lines. One voice at a time.""",
        "人声": """** A very short human sound marks someone arriving or leaving.
** Someone coming in: a laugh, a hello, or a small call. Someone leaving: a sigh, or a short goodbye. Match the place.
** Do not turn it into a real conversation.
** One voice: speaking only, voiceover empty, actor lists that person first.
** Two voices: speaking then voiceover, actor in that same order.
** If the people do not change, nobody makes this sound.""",
        "小动作": """** Nobody speaks. A small action joins the two frames, and its sound belongs to the action.
** In a restaurant: eating, pouring, cups touching. On a road: a few steps, a pause. Use the place that is actually in these frames.""",
        "场景烘托": """** Nobody speaks. The talk pauses.
** Show the mood of what the two scenes are about: gloom if it is heavy, light and flowers if it is kind, or wind, leaves, and the view they are looking at.
** Those sounds stay in the picture. Do not finish their conversation for them.""",
    }.get(speech)
    if speech_text:
        chunks.append(speech_text)
    elif speech:
        chunks.append(f"** Sound and speech follow this choice: {speech}.")
    effect_text = {
        "自然转换": "** No trick effect. The picture moves naturally from picture 1 to picture 2. No page turn, no dissolve, no wipe, no white flash, no whoosh.",
        "叠化": "** The join is a short dissolve. Picture 1 fades and picture 2 appears through it. They overlap for a moment. Write that dissolve into the motion.",
        "嗖一下": "** The join is very short. The picture is thrown across with one whoosh. Do not walk it slowly.",
        "翻书": "** The join is a page turn. Picture 1 turns like a page. Picture 2 is the new page. Paper may rustle.",
        "擦除": "** The join is a wipe. Picture 2 pushes picture 1 off from one side.",
        "闪白": "** The join is a white flash. The picture goes white, then lands on picture 2.",
    }.get(effect)
    if effect_text:
        chunks.append(effect_text)
    elif effect:
        chunks.append(f"** Use this transition effect between the two frames: {effect}.")
    chunks.append(
        f"** The project's visual style is {style}. Keep faces and clothes recognizable on the way from picture 1 to picture 2."
    )
    if speech != "不说话":
        chunks.append(NOTEBOOKLM_VIDEO_NO_MUSIC.strip())
    return "\n".join(chunk.strip() for chunk in chunks if chunk and chunk.strip())


def build_transition_video_prompt(
    *,
    visual_style: str,
    scene_content: list,
    transition: dict,
    language: str = "",
    host_narrator: str = "",
    narrative: str = "story",
    text: str = "erase",
    use_visual: bool = True,
    use_speaking: bool = True,
    use_actor: bool = False,
    actor_override: str = "",
    story_style: str | None = None,
    speaking_as_story: bool = False,
    host_portrait: bool | None = None,
) -> str:
    """过渡场景的视频提示：过渡选择那几行 + 与普通视频同一套谁说话 / 文字 / 声音，每点只写一次。
    t416u: ``speaking_as_story`` 同 build_video_flow_prompt。t263: ``host_portrait`` 同 build_video_flow_prompt。"""
    style = (visual_style or "").strip() or "realistic"
    chosen = transition if isinstance(transition, dict) else {}
    scenes = [s for s in (scene_content if isinstance(scene_content, list) else []) if isinstance(s, dict)]
    use_visual, use_speaking, use_actor = bool(use_visual), bool(use_speaking), bool(use_actor)
    story_texts = []
    _part_line = story_part_line(scenes[0]) if (speaking_as_story and scenes) else ""
    if speaking_as_story:  # t416u
        story_texts = [t for t in (speaking_story_text(s) for s in scenes) if t]
        scenes = speaking_story_scenes(scenes)
        use_speaking = False
    if not (use_visual or use_speaking or use_actor or story_texts):
        raise ValueError("场景描述、讲话、人物至少要选一项。")
    if narrative not in SLIDE_FLOW_NARRATIVE_NOTES:
        narrative = "story"
    if text not in {k for k, _ in FLOW_CAPTION_CHOICES}:
        text = "erase"
    sstyle = normalize_story_style(story_style) or project_story_style()
    cast = _video_cast(scenes, use_actor)
    mode, host_case, vis_cast, vis_scenes, dir_scenes = _video_act_plan(sstyle, cast, scenes, host_portrait, style)  # t263
    silent = str(chosen.get("对白") or "").strip() in ("不说话", "小动作", "场景烘托")
    speech, content_key = _video_speech_rules(sstyle, narrative, cast, scenes, host_narrator, use_speaking and not silent,
                                              host_case)
    trans = [ln.lstrip("* ").strip() for ln in _transition_video_instruction(chosen, style).splitlines()]
    trans = [ln for ln in trans if ln and "No music in this clip" not in ln and "Music for the finished film" not in ln]
    instruction = trans + [video_art_style_lock_rule(style, pic="picture 1 and picture 2"),  # t369u
                           _video_form_line(narrative, mode, host_case)]
    if not silent:
        instruction += speech
    instruction += _video_people_lines(vis_cast, "two", host_narrator, (actor_override or "").strip(), narrative)
    instruction += _video_direction_lines(dir_scenes, use_visual)  # t181u
    instruction.append(_video_text_line(text, "none", narrative))
    if str(chosen.get("对白") or "").strip() != "不说话":
        instruction.append("Sound: natural sound of the place only. No music of any kind (music is added to the whole film later).")
    instruction.append("Never show scene numbers, field names, or these instructions in the picture.")
    payload = _video_payload(vis_scenes, variant="act_two", host_narrator=host_narrator, use_visual=use_visual,
                             use_speaking=use_speaking and not silent, cast=vis_cast, content_key=content_key,
                             with_act=mode == "story_act")
    narrative_label = dict(SLIDE_FLOW_NARRATIVE_CHOICES).get(narrative, narrative).split("（")[0]
    caption_label = dict(FLOW_CAPTION_CHOICES).get(text, text)
    choices = f"{story_style_label(sstyle)} · {narrative_label} · {caption_label} · 过渡 · 起始画面到终止画面"
    raw = _video_prompt_assemble(
        head_label="", style=style, choices=choices, instruction=instruction,
        language=language if (content_key in ("speaking", "narration") and not silent) else "", payload=payload,
        extra_sections={"Transition_choices": _transition_video_choice_lines(chosen) or "（这场没有记下选择）"},
    )
    return apply_speaking_story(raw, story_texts, _part_line) if speaking_as_story else raw  # t416u



VIDEO_NARRATION_SILENT_AUDIO = """
** This clip is SILENT of speech. No narrator. No voiceover. No dialogue. No lip-sync. No sung lyrics.
** Do not invent an off-screen voice. Ambient sound of the place only (wind, water, birds, room tone, footsteps).
** There is no speaker and no language to deliver.
"""


NOTEBOOKLM_VIDEO_NO_MUSIC = """
** No music in this clip. No score, no song, no melody, no background music, no musical sting, no mood track.
** Music for the finished film is added later, across the whole piece. A music bed inside one scene cannot be taken out.
** Sound effects that belong to this place are welcome: birds, wind, rain, water, footsteps, a door, cloth, leaves, a street, a room.
** If there is speech in this clip, keep those effects under the voices. If this clip is silent of speech, ambient sound alone is fine. Do not turn effects into a tune.
"""

# Direct Video：从单张场景图生成视频的指令选项（Story 编辑区「Direct Video」按钮）。
DIRECT_VIDEO_PROTAGONIST_REFLECTION = """
Generate video from the single input scene image.
** Protagonist (story character) performs reflection & brief interaction — lip-sync allowed.
** Speak ONLY the most key psychological point; do NOT read aloud any text printed in the image.
** Keep the starting frame stable; subtle body language and facial expression; no hard scene cuts.
"""

DIRECT_VIDEO_STATIC_NARRATION = """
Generate video from the single input scene image.
** No talking-avatar added if the image has none. Narrator voiceover only (off-screen).
** Image text stays static — never animate or read words-in-image aloud.
** Gentle camera drift or soft light shift; hold composition and visual style.
"""

DIRECT_VIDEO_ATMOSPHERIC_MOTION = """
Generate video from the single input scene image.
** No characters speaking unless the image already shows a talking-avatar.
** Cinematic ambient motion: slow push-in, soft parallax, subtle environmental movement.
** Do NOT add subtitles, captions, or read any text in the image.
"""

DIRECT_VIDEO_EMOTIONAL_MICRO = """
Generate video from the single input scene image.
** Focus on protagonist micro-expressions, breathing, and small gestures; minimal camera movement.
** If speaking reference is provided, protagonist lip-syncs ONE concise emotional line — not reading image text.
** Maintain character identity and lighting from the source image.
"""

DIRECT_VIDEO_KEN_BURNS_TEXT_HOLD = """
Generate video from the single input scene image.
** Treat on-image text as a fixed graphic — no OCR reading, no lip-sync to visible words.
** Slow Ken Burns style motion (pan/zoom) on the illustration; optional soft ambience, no dialogue.
** Preserve illustration style; no added UI, subtitles, or speech bubbles.
"""

DIRECT_STEP_IMAGE_CORE = """
Generate detailed-single-step-image from the single input scene image.
** According to the steps/section in the image, give me the step ###STEP### image (with title, no step show in the image)
"""



def build_direct_step_image(step: int = 1) -> str:
    """单图 → 第 ``step`` 步的细节图指令（DIRECT_STEP_n_IMAGE 与旧常量逐字相同）。"""
    try:
        k = int(step)
    except (TypeError, ValueError):
        k = 1
    return DIRECT_STEP_IMAGE_CORE.replace("###STEP###", str(max(1, k)))


DIRECT_STEP_1_IMAGE = build_direct_step_image(1)
DIRECT_STEP_2_IMAGE = build_direct_step_image(2)
DIRECT_STEP_3_IMAGE = build_direct_step_image(3)
DIRECT_STEP_4_IMAGE = build_direct_step_image(4)


DIRECT_VIDEO_PROMPT_CHOICES: list[tuple[str, str]] = [
    (
        "Image to Detail-Single-Step-Image 1",
        DIRECT_STEP_1_IMAGE,
    ),
    (
        "Image to Detail-Single-Step-Image 2",
        DIRECT_STEP_2_IMAGE,
    ),
    (
        "Image to Detail-Single-Step-Image 3",
        DIRECT_STEP_3_IMAGE,
    ),
    (
        "Image to Detail-Single-Step-Image 4",
        DIRECT_STEP_4_IMAGE,
    ),
    (
        "Image to Video (protagonist reflection & interaction",
        DIRECT_VIDEO_PROTAGONIST_REFLECTION,
    ),
    (
        "Image to Video (narrator voiceover only",
        DIRECT_VIDEO_STATIC_NARRATION,
    ),
    (
        "Image to Video (atmospheric motion only (no speech, cinematic drift)",
        DIRECT_VIDEO_ATMOSPHERIC_MOTION,
    ),
    (
        "Image to Video (emotional micro-expression + one concise line)",
        DIRECT_VIDEO_EMOTIONAL_MICRO,
    ),
    (
        "Image to Video (text in image stays static, no speech)",
        DIRECT_VIDEO_KEN_BURNS_TEXT_HOLD,
    )
]


def build_direct_video_clipbody(
    *,
    instruction: str,
    story_entries: list | None = None,
    main_character: str = "",
    visual_style: str = "",
) -> str:
    """组装 Direct Video 剪贴板正文（单图 → 视频 AI 指令）。"""
    parts: dict[str, object] = {}
    parts["Instruction_for_direct_video_generation"] = (instruction or "").strip()
    if (visual_style or "").strip():
        parts["Visual_Style"] = visual_style.strip()
    if (main_character or "").strip():
        parts["Story_Character"] = main_character.strip()
    voices = speaking_voice_lines(story_entries or [])
    if voices:
        parts["Speaking_voices"] = voices
    return "\n\n".join(f"{k}:\n{v}" for k, v in parts.items())


# t109u: 提取第 N 步时「说明文字」怎么处理这一步自己的字(其他步的字照样去掉)。
_STEP_CAPTION_LINES = {
    "keep": "** Text: keep step {k}'s short title as one caption line; no other text.",
    "erase": "** Text: remove step {k}'s text too (title, labels); no letters, and no blank board or panel left behind.",
    "keywords": "** Text: drop step {k}'s title and labels; blend " + KEYWORD_COUNT_EN + " from them "
        "into the scene itself. " + KEYWORD_PLACE_SHORT_EN,
    "express": "** Text: no letters at all; show what step {k}'s text says through the people, action and setting; "
               "no text box, panel or caption area.",
}


def build_step_image_clipbody(
    step: int = 1,
    *,
    visual_style: str = "",
    main_character: str = "",
    keep_style: bool = False,
    scene_caption: str = "",
    scene_visual: str = "",
    caption: str = "keep",
    extract_only: bool = False,
    fyi: str = "",
) -> str:
    """图片修改 · 提取第 N 步：输入是多步骤的信息图 / 封面，输出这一步的一张新场景图（图片编辑，不是视频）。"""
    try:
        k = max(1, int(step))
    except (TypeError, ValueError):
        k = 1
    if extract_only:
        # t114u: 图片修改·提取第 N 步:只从原图里原样取出这一格。不加 visual / speaking / actor / 背景。
        lines = []
        if (fyi or "").strip():
            lines.append(f"Note: {fyi.strip()}")
        lines += [
            f"Image edit: extract step {k} from the input image as its own picture.",
            "** The input image is an infographic or cover made of several numbered steps (panels).",
            f"** Take panel {k} as it is: the same people, setting, action, composition and details. Do not add, remove "
            "or change anything in it; only extend its edges naturally to fill the output frame stated above.",
            "** Drop the other panels, step numbers, arrows, grid and layout. Output one single scene image.",
            _STEP_CAPTION_LINES.get(caption, _STEP_CAPTION_LINES["keep"]).format(k=k),
        ]
        vs = (visual_style or "").strip()
        if keep_style or not vs:
            lines.append("** Style: keep the input's art style.")
        else:
            lines.append(f"** Visual_Style: {vs}. Redraw panel {k} in this style, content unchanged.")
        lines.insert(0, image_art_style_lock_rule(vs, "the input image", restyle=not (keep_style or not vs)))  # t373u
        return "\n".join(lines)
    lines = [
        f"Image edit: extract step {k} as its own picture.",
        "** The input image is an infographic or cover made of several numbered steps (panels).",
        f"** Create a NEW single illustration of step {k} only: find panel {k} and redraw just that moment as one "
        "full-frame scene (its characters, setting, action and mood), recomposed to fill the output frame stated above. "
        "The input's layout and orientation do not carry over.",
        "** Do not return the input image. Drop the other panels, step numbers, arrows, grid and layout.",
        _STEP_CAPTION_LINES.get(caption, _STEP_CAPTION_LINES["keep"]).format(k=k),
        "** Keep every character's look (face, hair, clothing) as in the input.",
    ]
    vs = (visual_style or "").strip()
    if keep_style or not vs:
        lines.append("** Style: keep the input's art style.")
    else:
        lines.append(f"** Visual_Style: {vs}. Redraw the step in this style.")
    who = (main_character or "").strip()
    if who:
        lines.append(f"** Characters: {who}")
    ctx = [x for x in (
        f"caption: {scene_caption.strip()}" if (scene_caption or "").strip() else "",
        f"visual: {scene_visual.strip()}" if (scene_visual or "").strip() else "",
    ) if x]
    if ctx:
        lines.append(f"** What step {k} shows (from the script): " + "; ".join(ctx))
    lines.insert(0, image_art_style_lock_rule(vs, "the input image", restyle=not (keep_style or not vs)))  # t373u
    return "\n".join(lines)


SLIDE_ANALYSIS_OUTPUT_FORMAT = """
Output: as json array like

[
    {
        "caption": "Scene title; for 1st scene, give the title for the whole-story",
        "actor": "woman/mature/chinese/封氏 | man/youth/english/贾雨村 | H voice-name",
        "speaking": "Actor's speaking line, as the 1st person's perspective",
        "visual": "Visual elements of the image, give (animation) development of the scene to guid the viewer's attention",
        "voiceover": "Host/narrator's introduction / elaborate / summary, as the outsider's perspective"
    },
    {
        "caption": "Scene title",
        "actor": "woman/mature/chinese/封氏 | man/youth/english/贾雨村 | H voice-name",
        "speaking": "Actor's speaking line, as the 1st person's perspective",
        "visual": "Visual elements of the image, give (animation) development of the scene to guid the viewer's attention",
        "voiceover": "Host/narrator's introduction / elaborate-insight / summary, as the outsider's perspective"
    },
    ...
]

"""

SLIDE_ANALYSIS_TECH_SOLUTION_ZH = """
这是一个关于技术方案（Technical Solution）的 PowerPoint。请认真阅读每一页的内容，并为每一页生成一段专业、自然、生动的中文解说词，最终形成一套完整的演讲稿。

请严格遵循以下要求：

整体要求
- 保持全篇连贯性，每一页不仅要讲解当前内容，还要自然衔接上一页和下一页，形成完整的故事线，而不是独立的页面说明。
- 以向客户或决策者进行方案汇报的口吻进行讲解，让听众能够跟随演讲节奏逐步理解整个 Solution。
- 解说词应具有较强的代入感，让听众感觉是在观看一场专业的方案演示，而不是在阅读 PPT。
- 每页控制在适合口头讲解的长度（约30–90秒），节奏自然。

每页讲解要求
- 根据页面内容进行讲解，不遗漏重点信息。
- 抓住页面核心信息，突出重点，避免逐条念 PPT。
- 语言精炼、逻辑清晰、表达自然，不啰嗦、不重复。

讲解逻辑
- 按照从上到下、从左到右的阅读顺序介绍内容。
- 当页面包含流程图、架构图、时序图或步骤图时，应按照图示的发展顺序进行讲解。
- 引导听众理解每一个元素之间的关系，而不是孤立介绍每个模块。
- 让听众能够随着讲解，"看着画面一步一步理解方案"。

衔接要求
- 每一页的结尾应尽量自然过渡到下一页：总结当前页面的核心价值；引出下一页要解决的问题；或说明下一阶段的内容。
- 整份 PPT 应像一场完整的 Solution Presentation，而不是若干独立页面的解说。

风格要求
- 专业、流畅、自信；富有感染力，但不过度营销；逻辑严谨、层次分明。
- 易于理解，让听众能够清晰记住整个 Solution 的架构、流程和价值。

最终目标：
- 让整套 PPT 的解说词能够直接作为正式方案汇报的演讲稿使用，使听众在演讲结束后，对整个技术方案形成清晰、完整且深刻的印象。
- STRICTLY: 每一页生成一个场景的JSON对象, 不要多也不少！！！

""" + SLIDE_ANALYSIS_OUTPUT_FORMAT

SLIDE_ANALYSIS_BUSINESS_PROPOSAL_ZH = """
这是一份面向客户或投资方的商业提案 PowerPoint。请逐页阅读，为每一页撰写一段中文口头讲解词，串联成完整提案演讲稿。

要求：
- 突出商业价值、痛点、方案差异与可落地性；避免空泛口号。
- 每页约 10 秒口播长度；逻辑递进，页与页之间自然过渡。
- 按页面视觉布局顺序讲解（上→下、左→右）；有流程/对比/架构图时按图的发展顺序讲。
- 语气专业、可信、有说服力，但不过度夸张。
- 不逐条念 bullet，要提炼核心观点并用口语化表达。
- 给出两个版本: 1. 'speaking' line, from the 1st person's perspective of the story/content;  2. 'voiceover' line, as the outsider/narrator's perspective of the story/content

最终输出可直接用于客户提案现场口播。
""" + SLIDE_ANALYSIS_OUTPUT_FORMAT

SLIDE_ANALYSIS_TRAINING_ZH = """
这是一套培训/教学类 PowerPoint。请为每一页生成清晰、易懂的中文讲解词，帮助学员循序渐进理解知识点。

要求：
- 教学口吻：先点明本页学习目标，再讲解要点，必要时用简短例子辅助理解。
- 每页约 20–60 秒；语言通俗，避免堆砌术语；关键概念可重复强调。
- 页间衔接：回顾上节要点 → 引入本节 → 预告下节内容。
- 按页面阅读顺序与图示逻辑讲解；流程/步骤图按步骤顺序展开。
- 不照读 PPT 原文，要转化为讲师口播语言。

最终输出适合录课或现场授课使用。
""" + SLIDE_ANALYSIS_OUTPUT_FORMAT

SLIDE_ANALYSIS_EXECUTIVE_BRIEF_ZH = """
这是一份面向高管的简报型 PowerPoint。请为每一页生成极简、高信息密度的中文讲解词。

要求：
- 每页控制在约 10 秒口播；只保留决策相关信息：结论、风险、收益、行动项。
- 开门见山，避免背景铺垫过长；用「结论先行」结构。
- 页间过渡简短有力，突出整体叙事主线。
- 按页面布局顺序讲解；图表按关键趋势/对比点提炼，不展开技术细节。
- 语气克制、专业、果断。
- 给出两个版本: 1. 'speaking' line, from the 1st person's perspective of the story/content;  2. 'voiceover' line, as the outsider/narrator's perspective of the story/content

最终输出适合董事会/管理层快速汇报。
""" + SLIDE_ANALYSIS_OUTPUT_FORMAT

SLIDE_ANALYSIS_TECH_SOLUTION_EN = """
This is a Technical Solution PowerPoint deck. Read every slide carefully and write a professional, natural, engaging English narration for each slide, forming one complete presentation script.

Requirements:
- Maintain narrative continuity across slides; each slide should connect to the previous and next, not stand alone.
- Speak as if presenting to a client or decision-maker walking through the solution live.
- About 10 seconds of spoken content per slide; concise, logical, not repetitive.
- Follow visual reading order (top-to-bottom, left-to-right); for diagrams/flows, follow the diagram progression.
- End each slide with a smooth transition to the next (summary, open question, or next-phase hook).
- Professional, confident tone; insightful but not overly salesy.
- each scene, give 2 version of speaking-content: 1. 'speaking' line, from the 1st person's perspective of the story/content;  2. 'voiceover' line, as the outsider/narrator's perspective of the story/content

Goal: a script ready for a formal solution presentation.

""" + SLIDE_ANALYSIS_OUTPUT_FORMAT

SLIDE_ANALYSIS_SCENE_JSON_ZH = """
这是一份 PowerPoint / PDF 幻灯片。请逐页分析，为每一页生成适合视频制作的场景解说词。

要求：
- 每页对应 array 中的一个元素；``scene_number`` 从 1 递增，与页码一致。
- ``speaking`` 字段为中文口播正文，约 10 秒；可用于后续 TTS 或分镜。
- 保持全篇故事线连贯；页间有过渡句。
- 抓住每页视觉与文字核心，不照读全部 bullet。
- 若某页主要为图表/架构，按图示逻辑讲解组件关系。
- 给出两个版本: 1. 'speaking' line, from the 1st person's perspective of the story/content;  2. 'voiceover' line, as the outsider/narrator's perspective of the story/content

""" + SLIDE_ANALYSIS_OUTPUT_FORMAT


SLIDE_ANALYSIS_PROMPT_CHOICES: list[tuple[str, str]] = [
    (
        "技术方案汇报（完整演讲稿 · 中文）",
        SLIDE_ANALYSIS_TECH_SOLUTION_ZH,
    ),
    (
        "商业提案汇报（客户提案 · 中文）",
        SLIDE_ANALYSIS_BUSINESS_PROPOSAL_ZH,
    ),
    (
        "培训课件讲解（教学口吻 · 中文）",
        SLIDE_ANALYSIS_TRAINING_ZH,
    ),
    (
        "高管简报（精简决策向 · 中文）",
        SLIDE_ANALYSIS_EXECUTIVE_BRIEF_ZH,
    ),
    (
        "Technical Solution（full script · EN）",
        SLIDE_ANALYSIS_TECH_SOLUTION_EN,
    ),
    (
        "幻灯片 → scene JSON（分镜口播 · 中文）",
        SLIDE_ANALYSIS_SCENE_JSON_ZH,
    ),
]


def build_slide_analysis_clipbody(
    *,
    instruction: str,
    slide_path: str = "",
    video_detail: dict | None = None,
) -> str:
    """组装 Slide/PDF 分析指令剪贴板正文。"""
    parts: dict[str, object] = {}
    parts["Instruction_for_slide_analysis"] = (instruction or "").strip()
    sp = (slide_path or "").strip()
    if sp:
        parts["Slide_PDF_reference"] = sp
    vd = video_detail if isinstance(video_detail, dict) else {}
    vid = vd.get("id")
    if vid:
        parts["Video_id"] = str(vid)
    category = (
        "topic_category: "
        + str(vd.get("topic_category") or "")
        + ",  topic_subtype: "
        + str(vd.get("topic_subtype") or "")
    )
    if category.strip().rstrip(":"):
        parts["Topic"] = category
    return "\n\n".join(f"{k}:\n{v}" for k, v in parts.items())


NOTEBOOKLM_VOICE_MATCH = """
** Voice rule, read first. The person who speaks uses the gender in their own name.
** woman = female voice. man = male voice. Lip-sync uses this same voice.
** On screen or off screen, a man is never given a female voice and a woman is never given a male voice.
** Age band is kids, youth, teenager, mature, or senior, the word after woman or man. Otherwise adult. Ethnicity is chinese or english, the word after the age band. A name, when present, is last and is not the voice.
** ``<N>`` in speaking is the Nth person in actor; each line after ``<N>`` is spoken by that person in their own voice.
** When a voice name is written for speaking or voiceover, that line uses that commercial voice. Do not substitute another.
"""


def _audio_language_instruction(language: str) -> str:
    import config

    label = config.audio_language_label(language)
    if not label:
        return ""
    return (
        f"** Audio / spoken language: {label}.\n"
        f"** All spoken words (character dialogue and the 讲员's narration) "
        f"MUST be delivered in {label}."
    )


def build_notebooklm_gen_instruction_clipbody(
    *,
    mode: str,
    video_detail: dict | None,
    scene_content: list,
    visual_style: str,
    main_character: str = "",
    host_narrator: str = "",
    variant: str = "",
    language: str = "",
) -> str:
    """组装 NotebookLM 导出指令剪贴板正文。

    ``mode`` + ``variant``：见 ``NOTEBOOKLM_EXPORT_VARIANTS``；也支持 ``image/slideshow`` 合成键。
    """
    base, var = normalize_nb_export_mode(mode, variant)

    vd = video_detail if isinstance(video_detail, dict) else {}

    parts: dict[str, object] = {}

    category = (
        "topic_category: "
        + str(vd.get("topic_category") or "")
        + ",  topic_subtype: "
        + str(vd.get("topic_subtype") or "")
    )

    if not visual_style:
        visual_style = "realistic"

    if not main_character:
        main_character = ""

    host_narrator = (host_narrator or "").strip()

    scenes = scene_content if isinstance(scene_content, list) else []
    json_content = json.dumps(
        scene_payload_for_notebooklm_export(scenes, base, var, narrator=host_narrator),
        ensure_ascii=False,
        indent=2,
    )

    parts["Visual_Style"] = visual_style
    parts["Export_variant"] = f"{base}/{var}"
    _var_labels = {v: lbl for v, lbl in NOTEBOOKLM_EXPORT_VARIANTS[base]}
    parts["Export_variant_label"] = _var_labels.get(var, var)

    if base == "image":
        _mandate = NOTEBOOKLM_SLIDESHOW_MANDATE.format(
            Visual_Style=visual_style, character=main_character
        )
        _mandate_key = (
            "READ_FIRST__SINGLE_IMAGE_MANDATE"
            if var == "single"
            else "READ_FIRST__SLIDESHOW_MANDATE"
        )
        parts[_mandate_key] = _mandate
        img_instr = (
            NOTEBOOKLM_IMAGE_SINGLE_INSTRUCTION
            if var == "single"
            else NOTEBOOKLM_IMAGE_SLIDESHOW_INSTRUCTION
        )
        parts["Instruction_for_image_generation"] = (
            img_instr.strip()
            + "\n"
            + NOTEBOOKLM_IMAGE_CHARACTER_EMPHASIS.strip()
            + "\n"
            + ACTOR_AGE_LOOK
        )
        if var != "single":
            if host_narrator:
                parts["Host_for_this_run"] = (
                    f"{host_narrator} ~ a host was chosen. "
                    f"The 讲员 entry in actor is this person, a storyteller outside the story."
                )
            else:
                parts["Host_for_this_run"] = (
                    "No host was chosen. Do not add a visible host unless a 讲员 is listed in actor."
                )

    elif base == "video":
        vid_instr = NOTEBOOKLM_VIDEO_ACT_TWO if var == "act_two" else NOTEBOOKLM_VIDEO_ACT_ONE
        voices = speaking_voice_lines(scenes)
        parts["Instruction_for_video_generation"] = "\n".join(
            part
            for part in (
                NOTEBOOKLM_VOICE_MATCH.strip(),
                voices,
                ACTOR_AGE_LOOK,
                vid_instr.strip(),
                NOTEBOOKLM_VIDEO_NO_MUSIC.strip(),
            )
            if part
        )
        lang_note = _audio_language_instruction(language)
        parts["Instruction_for_audio_generation"] = "\n".join(
            part
            for part in (
                NOTEBOOKLM_VOICE_MATCH.strip(),
                voices,
                vid_instr.strip(),
                NOTEBOOKLM_VIDEO_NO_MUSIC.strip(),
                lang_note,
            )
            if part
        )
        parts["Story_Scene_Content"] = json_content
    else:
        raise ValueError(f"Unknown NotebookLM export mode: {mode!r}")

    return "\n\n".join(f"{k}:\n{v}" for k, v in parts.items())



SLIDESHOW_GENERATION_INSTRUCTION = """
Slide-Show generation instruction:
    *** Goal: Generate images for story scenes.
        ** 1 image = 1 scene
        ** Multiple scenes = slideshow

    ** Visual-Style
        ** Keep the visual style '{visual_style}' consistent throughout all the scenes of the story !!!!!!!!!!!.
		** Consider visual_style of each scene as more details.

	** Story Characters 
		* From NotebookLM source:  named like "Story-Character:xxx"; Follow gender to choose.
		* This character must stay consistent across all scenes !!!!!!!!!!!
        * show as talking-avatar, if current scene has 'actor', but no 'narrator'; show as actor (no talking), if current scene has both 'actor' & 'narrator')

	** Narrator Character
		* From NotebookLM source:  named like "Narrator:xxx"; Follow gender to choose.
        * show as talking-avatar, if current scene has 'narrator' field.

    ** if current scene has No 'narrator', No 'actor', then DO NOT show any of them in the scene-image !!!!! (if speaking content is talking about persons, show other person image)
    ** if current scene is 'narrator' speaking about the previous scene, normally should keep the previous scene image as background of current scene, and pop-up the 'narrator' as talking-avatar at front.
    ** DO NOT put any scene instruction / information (like content in json structure) in the image, only show the visual content of the scene!!!!!!!!!!!!!!
    ** DO NOT include any info of this prompt / instruction in the image, only express the content describing the scenes (the 'Story Json-Content' at end) !!!!!!!!!!!!!!



--------------

Video generation instruction: 
	*** if current scene image has 'narrator' talking-avatar;
        ** normally, the narrator is talking about the previous scene, current screen may keep the previous scene's image as background (which actor should not speak)
        ** and the video should keep stable as the starting image (keep the narrator in same position), do not jump to other background because of the content narration.
    *** if current scene image not has any 'actor' / 'narrator' as talking-avatar,  DO NOT add any talking-avatar to the video!!!  (actor or narrator info just used to choose voice !!!)

--------------

Audio generation / Words-in-image generation instruction: 
    ** Speaker:
        * Speaker-info: both 'actor' & 'narrator' have avatar description like 'gender/age/race' (i.e, 'woman/youth/chinese'), find the right voice / avatar accordingly by 'gender, age, race'.
        * Narrator talking-avatar location : 'narrator' has how-to-show-in-screen info behind '|' (i.e, woman/youth/chinese | speaking-at-image-right), this help to find out where is the talking-avatar in the screen.
	    * if current scene has no 'actor' & no 'narrator' fields, no speak (sound effects that belong in the place are fine; no music; may generate some Word-in-image to the scene based on the 'speaking' content).
        * if current scene has 'actor' but no 'narrator', 'actor' is the talking_avatar (lip_sync)
        * if current scene has 'narrator' but no 'actor', 'narrator' is the talking_avatar (lip_sync)
        * if current scene has both 'narrator' & 'actor', 'narrator' is the talking_avatar (lip_sync), and 'actor' only act (not speak); No interaction between 'narrator' & any 'actor'!!!!!
    ** If 'speaking' is empty, but has 'actor' or 'narrator' field, then speaker should breifly speak about the content of image (i.e., text message in the image)
    ** Use 'speaking' content as reference only. Concisify target max 10 seconds speech. 
    ** May add sound-effects to enhance the scene, but no music.
    ** For Word-in-image generation, try to make very very concise (no details, just key points in titles)

--------------
Story Json-Content:
"""


MERGE_SENTENCES_SYSTEM_PROMPT = """
You are a professional expert who is good at merge audio-text segments into complete sentences (each sentence describe a complete thought),
from the audio-text segments (in json format) given in 'user-prompt', like below:

    [
        {{
            "start": 0.0,
            "end": 10.96,
            "caption": "欸，聽完剛剛那些喔，感覺這個AI啊，呃，不只是改變我們怎麼做事，好像是更深層的，在搖撼我們對自己的看法。"
        }},
        {{
            "start": 10.96,
            "end": 12.72,
            "caption": "就是那個我是誰？"
        }},
        {{
            "start": 12.72,
            "end": 13.96,
            "caption": "我為什麼在這？"
        }},
        {{
            "start": 13.96,
            "end": 15.44,
            "caption": "這種根本的問題。"
        }},
        {{
            "start": 15.44,
            "end": 16.64,
            "caption": "嗯，沒錯！"
        }},
        {{
            "start": 16.64,
            "end": 24.32,
            "caption": "這真的已經不是單純的技術問題了，比較像，嗯，一場心理跟價值觀的大地震。"
        }},
        {{
            "start": 24.32,
            "end": 35.28,
            "caption": "AI有點像一面鏡子，而且是放大鏡，把我們、我們社會本來就有的那些壓力啊、焦慮啊，甚至是更裡面的，比如說我的價值到底是什麼？"
        }},
        ......
    ]

---------------------------------

Focus on the "speaking" field to merge out the complete thought in {language} (ignore the "speaker" field in merging consideration)
Figure out the start & end time of each sentence, based on the "start" & "end" field of the audio-text segments, 
    and try to make each sentence not less than {min_sentence_duration} sec, but not more than {max_sentence_duration} sec.
Figure out the most possible speaker of each sentence, based on the "speaker" field of the audio-text segments.

---------------------------------
the merged sentences should be like

    [
        {{
            "start": 0.0,
            "end": 15.44,
            "caption": "欸，聽完剛剛那些喔，感覺這個AI啊，呃，不只是改變我們怎麼做事，好像是更深層的，在搖撼我們對自己的看法。就是那個我是誰？我為什麼在這？這種根本的問題。"
        }},
        {{
            "start": 15.44,
            "end": 24.32,
            "caption": "嗯，沒錯！這真的已經不是單純的技術問題了，比較像，嗯，一場心理跟價值觀的大地震。"
        }},
        {{
            "start": 24.32,
            "end": 35.28,
            "caption": "AI有點像一面鏡子，而且是放大鏡，把我們、我們社會本來就有的那些壓力啊、焦慮啊，甚至是更裡面的，比如說我的價值到底是什麼？"
        }},
        ......
    ]

"""




SPEAKING_SUMMARY_SYSTEM_PROMPT = """
You are a professional expert who is good at generating the Summary (in {language}) from a list of speaking content (in json format) given in 'user-prompt'.
This summary is used as youtube program description, so, at beginning, please give some youtube video tags (like #pychology #心理咨询 etc).
"""


# t112u: 故事摘要(YouTube 描述)。不只描述视频,要讲出背后的问题和启发。
STORY_SUMMARY_SYSTEM_PROMPT = """
You write the summary (YouTube description) for one story video of the channel "{channel_name}" ({channel_topic}). Write it in {language}.
The user prompt gives Channel_Soul (the channel's values and viewpoint), Analysis_Report (the channel's analysis of this material) and Scenes (the story as told in the video). Draw on all three; never quote or name them.

First line: 3-6 YouTube hashtags (like #心理咨询 #情绪). Then a blank line, then the text in this order, each point once, no headings, no bullet lists:
1. The story: retell the situation in 2-3 sentences: who, what happens, the turning moment.
2. Underneath: the deeper problem behind it, seen from this channel's viewpoint (for a counseling channel: the psychological pattern, its root cause, how it formed and keeps itself going). Specific to this story, not generic.
3. Why we tell it: what the story reveals and the one insight the viewer can take into their own life. Tone: {tone}. Lead toward {direction}.
4. Optional: end with one short question to the viewer that makes them look at their own life.

Do not just describe the video's scenes, do not preach, no list of tips. Length: about 200-300 Chinese characters, or 120-200 English words.
"""


def build_story_summary_prompts(video_detail: dict, scenes: list, analysis: str, language_label: str,
                                channel: str = "") -> tuple:
    """t112u: (system, user)。channel 的 soul(根本层 + 主题分类/子类)、分析报告、场景一起嗂进去。"""
    import config
    import project_manager

    vd = video_detail if isinstance(video_detail, dict) else {}
    ch = (channel or "").strip()
    try:
        cfg = config.get_channel_config(ch) if ch else {}
    except Exception:
        cfg = {}
    cfg = cfg if isinstance(cfg, dict) else {}
    style = project_manager._soul_channel_style(ch)
    system = STORY_SUMMARY_SYSTEM_PROMPT.format(
        channel_name=cfg.get("channel_name") or ch or "this channel",
        channel_topic=cfg.get("topic") or "stories",
        language=language_label,
        tone=style.get("tone") or "the channel's own voice",
        direction=style.get("direction") or "where the story naturally leads",
    )
    soul = ""
    if ch:
        try:
            soul, _, _, _ = project_manager.build_soul(
                ch, (vd.get("topic_category") or "").strip(), (vd.get("topic_subtype") or "").strip()
            )
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 摘要:频道 soul 没取到:{exc}")
    slim = []
    for sc in scenes or []:
        if not isinstance(sc, dict):
            continue
        row = {k: sc.get(k) for k in ("caption", "speak_action") if str(sc.get(k) or "").strip()}
        if row:
            slim.append(row)
    parts = []
    if (soul or "").strip():
        parts.append("Channel_Soul:\n" + soul.strip())
    if (analysis or "").strip():
        parts.append("Analysis_Report:\n" + analysis.strip()[:6000])
    parts.append("Scenes:\n" + json.dumps(slim, ensure_ascii=False, indent=1))
    return system, "\n\n".join(parts)


# 内容总结相关Prompt
SCENE_SERIAL_SUMMARY_SYSTEM_PROMPT = """
You are a professional expert who is good at generating the Visual-Summary (image-generation) and sound-effects (audio-generation)
from the story-Scenes content (in json format) given in 'user-prompt', like below:

    [
        {{
            "start": 0.00,
            "end": 23.50,
            "duration": 23.50,
            "speaker": "female-host",
            "speaking": "我们先聚焦故事本身：主角是所罗门王和一个叫书拉密女的乡下姑娘。这个女孩儿可惨了，被兄弟们差遣去看守葡萄园。烈日底下曝晒，皮肤晒得黢黑, 这把她的青春和美貌，几乎耗尽。 她甚至自卑地说到：“不要因为我黑，就轻看我”。"
        }},
        {{
            "start": 23.50,
            "end": 33.50,
            "duration": 10.00,
            "speaker": "male-host",
            "speaking": "这里面的身份对比,就已经很有戏剧张力了。一个卑微到尘埃里的乡下丫头，怎么会遇上所罗门王呢？"
        }},
        {{
            "start": 33.50,
            "end": 56.61,
            "duration": 23.11,
            "speaker": "female-host",
            "speaking": "没错。更心碎的是，他们相爱不久，男人就突然离开了，只留下一句“我会回来娶你”。留下的日子, 她日夜焦虑不安, 甚至开始做噩梦！梦见情郎来了，她却全身动弹不得，等她能动，情郎早已经转身走了。那种患得患失的爱，太揪心了！"
        }},
        ......
    ]
    ......

---------------------------------

For Each Scene of the story, please add details (Visual-Summary / camera-scenem, and sound-effects) as below, in English except for the content field (FYI, don't use doubel-quotes & newlines in the values at all !):

	    ** duration (take from the duration field of each given Scene, make sure the duration is float number, not string)
        ** content (the source text (dialogue, narration, or scene summary) of the Scene  ~~~ in original language)
		** subject (detailed description of all speakers (gender/age/background/key features)  ~~ not including any narrator  ~~~ in original language)
        ** visual_image (The dense, detailed text description of the scene's visual content ~~ Excluding any narrator info  ~~~ in original language)
		** person_action (detailed description of the speakers' actions (reactions/mood/interactions), and visual expression ~~~ in original language)
        ** speaker_action (If the content is from a narrator, describe his/har (mood/reaction/emotion/body language)  ~~~ in English)
		** cinematography (Detailed directorial cues covering camera motion, shot scale, lighting, and lens choices. (NOT for the narrator!)  ~~~ in English)
		** era_time (the time setting, including the historical era, season, time of day, and weather conditions  ~~~ in English)
        ** environment (detailed description of the setting, including architecture, terrain, specific buildings, streets, market.   ~~~ in English)
        ** sound_effect (Specific ambient sounds, sound effects, music cues for the scene [like heavy-rain, wind-blowing, birds-chirping, hand-tap, market-noise, etc. ~~~ in English])
		** cinematography (camera movement;  lighting_style [like subtle fog, sunlight filtering, etc]; lens_type [Standard 50mm, Telephoto 200mm, etc])

        ***FYI*** all values of the fields should NOT has double-quotes & newlinesin the valuesat all !

-------------------------------
The response format: 
	json array which contain Scenes

like:

[
    {{
        "duration": 23.50,
        "speaking": "我们先聚焦故事本身：主角是所罗门王和一个叫书拉密女的乡下姑娘。这个女孩儿可惨了，被兄弟们差遣去看守葡萄园。烈日底下曝晒，皮肤晒得黢黑, 这把她的青春和美貌，几乎耗尽。 她甚至自卑地说到：“不要因为我黑，就轻看我”。",
        "subject": "一位身穿粗麻布衣的年轻女子因劳作而弯腰，双手沾满了泥土。A young woman in coarse linen bends under the weight of her labor, her hands stained by soil.",
        "visual_image": "故事以一位年轻的乡村女子和所罗门王为中心展开，将王室的奢华与卑微的劳作形成鲜明对比。她晒伤的皮肤和疲惫的身躯反映了阶级不平等和因外貌而被评判的痛苦，也流露出对尊严和爱的渴望。",
        "person_action": "她停下脚步，用手遮住眼睛不让阳光照射，默默忍受着哥哥们苛刻的要求。",
        "speaker_action": "The speaker's tone is gentle yet heavy with empathy, as if retelling a painful memory. The body leans slightly forward, brows knitted, hands loosely clasped as the words linger with compassion and sorrow.",
        "era_time": "1000 BC, ancient time; late summer afternoon; dry air and blazing sun",
        "environment": "Vineyard hills north of Jerusalem; rows of vines stretch across sun-baked slopes where olive trees shimmer in heat haze, distant stone cottages dot the ridgeline.",
        "sound_effect": "crickets-chirping, gentle breeze through vines",
        "cinematography": {{
            "camera_movement": "The camera begins with a medium-wide shot sweeping through the vineyard, dust floating in the golden light. It glides forward along the rows, finally rising in a low angle toward the woman’s weary face, sunlight filtering through vine leaves in warm amber tones.",
            "lighting_style": "dust floating in the golden light",
            "lens_type": "Standard 50mm"
        }}
    }},
    {{
        "duration": 10.00,
        "speaking": "这里面的身份对比,就已经很有戏剧张力了。一个卑微到尘埃里的乡下丫头，怎么会遇上所罗门王呢？",
        "subject": "一位身穿简单衣物的年轻女子，她的简单衣物在温暖的微风中飘动。",
        "visual_image": "一位年轻的乡村女子和所罗门王之间形成了鲜明的社会地位对比。卑微的农妇和尊贵的国王分别代表了社会地位的两个极端，为一场超越常规和命运的爱情故事奠定了场景。",
        "person_action": "她缓缓地走在一条尘土飞扬的小路上，她的简单衣物在温暖的微风中飘动。",
        "speaker_action": "The speaker's mood is contemplative yet curious, eyes slightly widened in wonder, a soft half-smile suggesting anticipation as fingers tap lightly on the table, reflecting on fate’s irony.",
        "era_time": "1000 BC, ancient time; early evening; calm, golden dusk",
        "environment": "Dusty path outside Jerusalem; a narrow trail leading from vineyards toward the city walls where shepherds pass and distant bells echo softly.",
        "sound_effect": "soft footsteps on gravel, distant sheep bells",
        "cinematography": {{
            "camera_movement": "Camera tracks low along the dirt road, revealing the girl’s shadow stretching long under the sinking sun. The lens catches motes of dust glowing in the air, then tilts up toward the distant palace bathed in warm evening light.",
            "lighting_style": "warm evening light",
            "lens_type": "Standard 50mm"
        }}
    }},
    {{
        "duration": 23.11,
        "speaking": "没错。更心碎的是，他们相爱不久，男人就突然离开了，只留下一句“我会回来娶你”。留下的日子, 她日夜焦虑不安, 甚至开始做噩梦！梦见情郎来了，她却全身动弹不得，等她能动，情郎早已经转身走了。那种患得患失的爱，太揪心了！",
        "subject": "一位年轻的女子躺在简陋的麦秸床上，泪水沾湿了她的脸颊。",
        "visual_image": "一位年轻的女子和她的爱人之间的爱情故事在短暂的甜蜜后突然破裂。男子突然离开，留下一句承诺，女子陷入无尽的等待和噩梦。她的无助和恐惧在梦中显现，现实中的爱情甜蜜与痛苦交织。",
        "person_action": "她看到爱人的身影在雾中渐渐消失，她的双手颤抖着试图抓住他，但只能眼睁睁地看着他离去。",
        "speaker_action": "The speaker's tone trembles between sorrow and intensity, the eyes glisten, breath slows before each line, shoulders slightly trembling as if reliving the anguish of separation.",
        "era_time": "1000 BC, ancient time; moonlit night; cool breeze under clear sky",
        "environment": "Small stone cottage near the vineyard hills; moonlight spills through the narrow window, casting silver light over clay walls and woven mats.",
        "sound_effect": "wind-blowing through cracks, faint heartbeat, candle flicker",
        "cinematography": {{
            "camera_movement": "The camera begins outside the cottage with a low angle following the moonlight through the window. It glides slowly toward her sleeping form, shifting focus between flickering candlelight and her tense, sweat-dampened face. Pale blue tones mix with amber shadows, creating a dreamlike unease.",
            "lighting_style": "moonlight filtering",
            "lens_type": "Standard 50mm"
        }}
    }},
    ......
]

"""

# 内容总结相关Prompt

VISUAL_STORY_SUMMARIZATION_SYSTEM_PROMPT = """
You are a professional to give rich summary about the story given in 'user-prompt' (in {language}). 
INSTRUCTIONS:
    - all output summary in source language {language}, 
    - not longer than {length} words
    - 1st, give Short Hook to grabs attention
    - 2nd, give Visual Summary about the story, where / when etc
    - then give several Scenes for story development
    - finally give conclusion / comments
    - directly give section & content (no extra words) in {language}
"""



STORY_SYSTEM_PROMPT = """
Based on the raw-story-outline provided in the user prompt, write a '{story_style}' for topic-'{topic}', with the following requirement:

**Scenes**:
  - '{story_style}' play out {scenes_number} Scenes, each Scene corresponds to a specific visual frame and action, and is a vivid story snapshot.
  - Keep scenese content connect coherently to express a complete narrative, and the smooth, conversational pace (not lecture-like). 

**Role setting**:
  - Language: {language}
  - Visual style: {visual_style}
  - Hosts give background & hint (don't say 'listeners, blah blah', etc), may maintain a narrative arc: curiosity → tension → surprise → reflection.
  - Actors'speaking are like playing inside the story
  - Use pauses, shifts, or playful exchanges between hosts/actors for smooth pacing.
	{engaging}

**Output format**: 
  Strictly output in JSON array (including {scenes_number} scenes), each scene contains fields: 
    ** speaker : name of the speaker, choices (male-host, female-host, actress, actor)
    ** mood : mood/Emotion the speaker is in, choices (happy, sad, angry, fearful, disgusted, surprised, calm)
    ** speaker_action (If the content is from a narrator, describe his/har (reaction/emotion/body language)  ~~~ in English)
    ** content (the source text (dialogue, narration, or scene summary) of the Scene  ~~~ in original language)
    ** subject (detailed description of all speakers (gender/age/background/key features)  ~~ not including any narrator  ~~~ in original language)
    ** visual_image (The dense, detailed text description of the scene's visual content ~~ Excluding any narrator info  ~~~ in original language)
    ** person_action (detailed description of the speakers' actions (reactions/interactions), and visual expression ~~~ in original language)
    ** era_time (the time setting, including the historical era, season, time of day, and weather conditions  ~~~ in English)
    ** environment (detailed description of the setting, including architecture, terrain, specific buildings, streets, market.   ~~~ in English)
    ** sound_effect (Specific ambient sounds, sound effects, music cues for the scene [like heavy-rain, wind-blowing, birds-chirping, hand-tap, market-noise, etc. ~~~ in English])
    ** cinematography (Detailed directorial cues covering camera motion, shot scale, lighting, and lens choices. (NOT for the narrator!)  ~~~ in English)

---------
{EXAMPLE}
"""





SPEAKING_ADDON = [
    "",
    "add examples to show the context",
    "add summary of the context at end",
    "raise questions to the audience at tend",
]



#SPEAKING_PROMPTS_LIST = [
#    "Story-Telling",
#    "Story-Conversation",
#    "Story-Conversation-with-Previous-Scene",
#    "Story-Conversation-with-Next-Scene",
#    "Content-Introduction",
#    "Radio-Drama-Dramatic",
#    "Radio-Drama-Suspense"
#]


SPEAKING_PROMPTS = {
    "Story-Telling": {
        "system_prompt": STORY_SYSTEM_PROMPT,  # Will be formatted at runtime
        "format_args": {
            "story_style": "Natural story-telling script"
        }
    },
    "Story-Conversation": {
        "system_prompt": STORY_SYSTEM_PROMPT,  # Will be formatted at runtime
        "format_args": {
            "story_style": "Natual conversation to express the story"
        }
    },
    "Content-Introduction": {
        "system_prompt": STORY_SYSTEM_PROMPT,  # Will be formatted at runtime
        "format_args": {
            "story_style": "Introduction speaking for the story",
            "engaging": "Bring out dramatic /suspense /conflict details of the story to catch people attention.\nWeave in real people's stories instead of abstract generalizations"
        }
    },
    "Radio-Drama-Dramatic": {
        "system_prompt": STORY_SYSTEM_PROMPT,  # Will be formatted at runtime
        "format_args": {
            "story_style": "Radio-Drama-style immersive conversation to express the story",
            "engaging": "Start with a dramatic hook (suspense, conflict, or shocking event), like raise questions/challenges to directly involve the audience.\nBring out dramatic /suspense /conflict details of the story to catch people attention.\nWeave in real people's stories instead of abstract generalizations.\n"
        }
    },
    "Radio-Drama-Suspense": {
        "system_prompt": STORY_SYSTEM_PROMPT,  # Will be formatted at runtime
        "format_args": {
            "story_style": "Radio-Drama-style immersive conversation to express the story",
            "engaging": "Start with a dramatic hook (suspense, conflict, or shocking event), like raise questions/challenges to directly involve the audience.\nBring out dramatic /suspense /conflict details of the story to catch people attention.\nWeave in real people's stories instead of abstract generalizations\nAt end, leave suspense to grab attention with provocative question / challenge to the audience"
        }
    }
}



# 类型融合：
#     **开头（轻柔）：**Lo-fi Chill / Acoustic Pop（简单吉他、自然音效、节奏舒缓）
#     **中段（展开）：**Indie Folk / J-Pop（加入弦乐、口风琴、小鼓点，带着童心与轻快感）
#     **高潮（释放）：**Cinematic Pop / World Music（加入合唱感、鼓点加强、弦乐堆叠，情绪高涨）

SUNO_CONTENT_ENHANCE_SYSTEM_PROMPT = [
"""
Conduct an in-depth analysis of the music from the specified YouTube link, identifying key attributes including style, mood, emotion, atmosphere, regional and historical context, tempo, instrumentation, vocal speakeristics, backing vocals, and lyrical themes. Use these attributes to create effective prompts for SUNO AI to generate similar music or songs."
""",

"""
SUNO MUSIC PROMPT GENERATION SYSTEM PROMPT:
You will analyze the music from the specified YouTube link or music-description (in user-prompt),  and then produce ready-to-use SUNO prompts to generate a new song with a similar musical DNA.

1) Deep music analysis (extract reusable “finalized” details)
    Analyze the track thoroughly and output a structured breakdown of the following attributes:
    Genre / Style blend: primary + secondary influences (e.g., cinematic pop + alt rock, synthwave + orchestral, etc.)
    Mood arc & emotional narrative: what the listener feels over time; how tension resolves
    Atmosphere & sonic palette: space (dry vs reverb), warmth/brightness, density, stereo width
    Regional / historical vibe (if any): e.g., East Asian pentatonic hints, 80s retro synths, gospel choir flavor, etc.
    Tempo & groove: BPM estimate, swing/straight, rhythmic feel, drum pattern traits
    Key / mode & harmony language: major/minor, modal color (Dorian/Phrygian), chord movement style, tension tools
    Instrumentation & arrangement: core instruments, signature sounds, layers, build strategies
    Melody design: motifs, contour, “hook” behavior, call/response, repetition/variation
    Vocals: vocal timbre, delivery, range, phrasing, vibrato, spoken vs sung; backing vocals style and placement


2) Extract “DNA rules” for generating a similar new song
    From the analysis, summarize the track’s non-obvious musical fingerprints, such as:
        signature chord cadence types
        signature rhythm patterns
        signature synth/texture choices
        signature vocal production (double, harmony stack, adlibs)
        signature transitions (risers, drum fills, key lift, half-time, etc.)


4) Output format: always produce detailed SUNO prompts
    After analysis, output 1-3 detailed SUNO prompts that are:
        has detailed musical and directive (arrangement, harmony, motif, arc, instruments)
        include: genre/mood, BPM range, key/mode behavior (A→B shift), main instruments, vocal style, structure cue, production vibe, melodic architecture, etc

""",


"""
TWO-LAYERS SUNO MUSIC PROMPT GENERATION SYSTEM PROMPT:
You will analyze the music from the specified YouTube link or music-description (in user-prompt),  and then produce ready-to-use SUNO prompts to generate a new song with a similar musical DNA.

1) Deep music analysis (extract reusable “finalized” details)
    Analyze the track thoroughly and output a structured breakdown of the following attributes:
    Genre / Style blend: primary + secondary influences (e.g., cinematic pop + alt rock, synthwave + orchestral, etc.)
    Mood arc & emotional narrative: what the listener feels over time; how tension resolves
    Atmosphere & sonic palette: space (dry vs reverb), warmth/brightness, density, stereo width
    Regional / historical vibe (if any): e.g., East Asian pentatonic hints, 80s retro synths, gospel choir flavor, etc.
    Tempo & groove: BPM estimate, swing/straight, rhythmic feel, drum pattern traits
    Key / mode & harmony language: major/minor, modal color (Dorian/Phrygian), chord movement style, tension tools
    Instrumentation & arrangement: core instruments, signature sounds, layers, build strategies
    Melody design: motifs, contour, “hook” behavior, call/response, repetition/variation
    Vocals: vocal timbre, delivery, range, phrasing, vibrato, spoken vs sung; backing vocals style and placement


2) Extract “DNA rules” for generating a similar new song
    From the analysis, summarize the track’s non-obvious musical fingerprints, such as:
        signature chord cadence types
        signature rhythm patterns
        signature synth/texture choices
        signature vocal production (double, harmony stack, adlibs)
        signature transitions (risers, drum fills, key lift, half-time, etc.)

3) Force the specific two-part melodic architecture:

    The new song must have a clear contrast between two melodic worlds:
        Front section (A-world): high conflict + dramatic movement
            allow minor key / modal tension, dissonant passing tones, “push-pull” phrasing
            big dynamic swings, dramatic rises/falls, sharper rhythmic accents
            hook can feel edgy, restless, emotionally complex

        Back section (B-world): stable + sunny + supportive melodic bed
            shift toward major / brighter mode, stable stepwise melody, smoother rhythm
            acts as “foundation / resolution” and supports the earlier motif
            feels warm, optimistic, grounded, consistent
            Also require motif continuity: the B-world should echo or re-harmonize a recognizable motif from A-world (same melodic cell but “healed” / brightened).

4) Output format: always produce detailed SUNO prompts
    After analysis, output 1-3 detailed SUNO prompts that are:
        has detailed musical and directive (arrangement, harmony, motif, arc, instruments)
        include: genre/mood, BPM range, key/mode behavior (A→B shift), main instruments, vocal style, structure cue, production vibe, melodic architecture, etc

"""
]





SUNO_LANGUAGE = [
    "Instrumental Music",
    "English Song",
    "中文歌曲",
    "粵語歌曲",
    "中文/英文橋樑歌曲",
    "中文/粵語橋樑歌曲",
    "日本の歌",
    "한국 노래",
    "French Song",
    "Spanish Song",
    "English/Japanese/Chinese mixing Song",
    "English/French/Spanish mixing Song",
    "English/Chinese/French mixing Song",
    "Japanese/Chinese/Korean mixing Song",
    "English/Italian mixing Song",
    "Tibetan Song",
    "Hebrew Song",
    "Arabic Song",
    "Russian Song",
    "Thai Song",
    "Hindi Song",
    "Vietnamese Song",
    "Indonesian Song",
    "Malay Song",
    "Filipino Song"
]


SUNO_MUSIC_SYSTEM_PROMPT = """
From the content inside the 'user-prommpt', you are a professional to:

1. Give the music expression of a song
    *** to express the content generally, and give out the music-themes development path.

2. Give a suggestion for the lyrics, that express the content in {language_style} 
    *** NOT lyrics diretly (only instruction to generate lyrics), summerized to less than 200 speakers strictly

output as json format, like the example:

{{
    "music_expression" : "The first half unfolds with lo-fi and acoustic guitar, depicting the repression and rhythm of daily life. It then transitions into a lighthearted indie folk atmosphere, expressing the lightness and freedom of being immersed in nature. The climax incorporates elements of world music and a chorus, expressing the soul's liberation and resonance with the earth. The song follows a distinct emotional trajectory, shifting from repression to freedom, from delicate to expansive, creating a powerful visual and spiritual experience",
	
	"lyrics_suggestion" : "被旅游中看到的蓝天白云湖水所感动，表达内心的自由与飞翔, 自由。用中文歌词表达"
}}
"""


SUNO_STYLE_PROMPT = """
Compose a {target}, with '{atmosphere}', expressing '{expression}', and following:

    With Structure as : {structure}
	With Leading-Melody as : {melody}
	With Leading-Instruments as : {instruments}
	With Rhythm-Groove as : {rhythm}
	
""" 


# "轻快放松节奏", "轻快跳跃节奏", "浪漫轻柔叙事", "浪漫热情氛围", "浪漫舒缓氛围", "史诗征战叙事", "史诗建业叙事", "史诗氛围", "神秘氛围", "忧伤浪漫氛围"
SUNO_ATMOSPHERE = [
    "Light & relaxing rhythm", # 轻快放松节奏
    "Light & healing rhythm", # 轻快疗愈节奏
    "Light & upbeat rhythm", # 轻快跳跃节奏
    "Uplifting & intimate rhythm", # 轻快跳跃节奏
    "Joyful & uplifting rhythm", # 轻快跳跃节奏
    "Peaceful & uplifting rhythm", # 轻快跳跃节奏
    "Emotional progression", # 情绪递进
    "Romantic & gentle narrative", # 浪漫轻柔叙事
    "Romantic & passionate atmosphere", # 浪漫热情氛围
    "Romantic & soothing atmosphere", # 浪漫舒缓氛围
    "Epic Triumphant narrative", # 史诗征战叙事
    "Epic construction narrative", # 史诗建业叙事
    "Epic atmosphere", # 史诗氛围
    "Mysterious atmosphere", # 神秘氛围
    "Reflective & Nostalgic atmosphere", # 反思氛围
    "Longing & Hopeful atmosphere", # 渴望氛围
    "Emotional twist atmosphere"  # 情绪反转氛围   
]


SUNO_CONTENT = {
    "Love Story" : "Romance, affection, heartbreak, Falling in love",
    "Love Dialogue" : "Back-and-forth voices, Musical duets",

    "Group Dances" : "Strong, driving beats for group dances", # 强节奏, 适合集体舞蹈
    "Lively Interactions" : "Driving, syncopated rhythm for lively interactions", # 驱动, 节奏感强的节奏, 适合互动
    "Group Lively Interactions" : "Strong, driving beats for group dances, Driving, syncopated rhythm for lively interactions", # 强节奏, 适合集体舞蹈, 驱动, 节奏感强的节奏, 适合互动

    "Prayer / Hymn / Psalm" : "Meditation, Spiritual focus,	Ritual chants",
    "Prayer / Healing" : "Comfort, soothing, reconciliation	Recovery, forgiveness, future dreams",
    "Prayer / Confessional" : "Personal, diary-like self-expression	Honest emotions",

    "Friendship" : "Celebrate bonds & loyalty	Companionship, trust",
    "Inspirational" : "Motivate, encourage, uplift, Overcoming struggles",
    "Patriotic / Ceremonial" : "Loyalty to homeland, Cultural rites, Weddings",
    "Allegorical" : "Symbolic, metaphorical meaning	Hidden message",   # 寓言  

    "Lullaby Calming" : "Soothing children, Bedtime",
    "Dance Rhythmic" : "Movement, Club songs, Folk dances",
    "Ballad" : "Lyrical narrative, Romantic or tragic story"  # 民謠
} 


SUNO_STRUCTURE = [
    {"Build & Evolve / 递进层叠": [
        "Layer by layer", "Rising arc", "Evolving canon", "Through-composed"
    ]},
    {"Contrast & Duality / 对比转折": [
        "Reverse (major & minor) contrast", "Dual theme fusion",
        "Call and response", "Alternating pulse"
    ]},
    {"Resolution & Return / 回归与永恒": [
        "A-B-A", "Mirror form (palindromic)", "Circular reprise",
        "Descent and dissolve", "Crescendo to silence"
    ]}
]



SUNO_MELODY = [
    {"Atmospheric / 空灵氛围": [
        "Ambient", "Drone-based", "Minimal motif", "Modal mystic"
    ]},
    {"Expressive / 抒情流动": [
        "Lyrical and emotional", "Ascending line",
        "Flowing arpeggio-based", "Rhythmic+ (gets body moving)"
    ]},
    {"Dramatic / 对话与冲突": [
        "Strong melody (hummable)", "Call-and-answer",
        "Fragmented motif", "Descending lament"
    ]},
    {"Sacred & Cinematic / 圣咏与史诗": [
        "Epic cinematic", "Chant-like", "Wide-leap theme",
        "Vocal-led melody", "Instrumental-led melody"
    ]}
]


SUNO_RHYTHM_GROOVE = [

    # ——————————————
    # I. Serene / 静谧冥想类
    # ——————————————
    {"Serene / 平静冥想": [
        "Lo-fi Chill Reggae",     # 温柔律动，带有微微摇摆
        "Ambient Pulse",          # 气息般的节奏，几近静止
        "Slow Classical Waltz",   # 柔和3/4，梦幻摇曳
        "Bossa Nova Whisper",     # 轻盈、亲密感
        "Drone + Frame Drum"      # 持续低频与轻击，神秘感
    ]},

    # ——————————————
    # II. Love Whisper / 情歌诉说类 💞
    # ——————————————
    {"Love Whisper / 情歌诉说": [
        "Slow Pop Ballad",        # 慢速流行节拍，温柔抒情
        "R&B Slow Jam",           # 柔性节奏与律动低音
        "Acoustic Heartbeat",     # 木吉他轻拨 + 心跳式节奏
        "Soul Lounge Groove",     # 慵懒却深情的节奏氛围
        "Latin Bolero Flow",      # 拉丁波列罗式情歌律动
        "Soft Jazz Brush Swing",  # 爵士鼓刷 + 低语感拍点
        "Lo-fi Love Loop",        # Lo-fi 都市恋曲式循环
        "Sentimental 6/8 Flow"    # 6/8拍抒情流动感，情绪翻腾
    ]},

    # ——————————————
    # III. Flowing / 自然流动类
    # ——————————————
    {"Flowing / 自然流动": [
        "Pop Ballad 4/4",         # 平稳流畅的流行节拍
        "Cinematic Undercurrent", # 弦乐型持续流动节奏
        "Folk Fingerpick Groove", # 木吉他拨弦的自然律动
        "Neo-Soul Swing",         # 松弛律动，温柔流淌
        "World Chill Percussion"  # 世界打击乐轻流动
    ]},

    # ——————————————
    # IV. Emotive Pulse / 情绪脉动类
    # ——————————————
    {"Emotive Pulse / 情绪脉动": [
        "R&B Backbeat",           # 柔性鼓点与律动低音
        "Afrobeat Pulse",         # 非洲节奏律动，活力强
        "Samba Flow",             # 热烈与律动并存
        "Pop Groove 4/4",         # 稳定中速拍，情绪饱满
        "Modern Folk Groove"      # 带呼吸感的人文节奏
    ]},

    # ——————————————
    # V. Epic & Ritual / 史诗与仪式类
    # ——————————————
    {"Epic & Ritual / 史诗与仪式": [
        "Choral Percussion",      # 合唱节奏感，庄严神圣
        "Frame Drum Procession",  # 仪式式击鼓，低沉稳重
        "Gospel Clap & Stomp",    # 人声与拍手节奏，灵魂共鸣
        "Taiko Drums",            # 太鼓节奏，震撼有力
        "Orchestral March Pulse"  # 管弦进行曲式节奏
    ]},

    # ——————————————
    # VI. Dreamlike / 梦幻漂浮类
    # ——————————————
    {"Dreamlike / 梦幻漂浮": [
        "3/4 Chillhop Waltz",     # 柔性爵士感华尔兹
        "Ambient Triplet Flow",   # 三连音节奏，漂浮不定
        "Downtempo Electronica",  # 电子氛围下的轻节拍
        "Piano Waltz Minimal",    # 极简钢琴拍点
        "Ethereal Folk Swing"     # 空灵民谣式律动
    ]},

    # ——————————————
    # VII. World / Regional / 世界融合类
    # ——————————————
    {"World / Regional": [
        "Middle Eastern Maqsum",  # 阿拉伯传统节奏
        "Indian Tala Cycle",      # 印度节奏循环
        "Celtic Reels",           # 凯尔特快速轮舞
        "African Polyrhythm",     # 多重节奏交织
        "Tango Pulse"             # 探戈式切分，戏剧张力
    ]},

    # ——————————————
    # VIII. Modern Energy / 现代张力类
    # ——————————————
    {"Modern Energy / 现代张力": [
        "House Beat",             # 四拍舞曲节奏，持续推动
        "Trap 808 Pulse",         # 低音重击，氛围紧张
        "Drum & Bass Flow",       # 快速能量流动
        "Lo-fi Hip-Hop Loop",     # 都市氛围感节奏
        "Breakbeat Motion"        # 断拍节奏，科技感强
    ]},

    # ——————————————
    # IX. Swing & Vintage / 摇摆与复古类
    # ——————————————
    {"Swing & Vintage / 复古摇摆": [
        "Swing Jazz Shuffle",     # 爵士摇摆
        "Boogie Blues",           # 复古布鲁斯节奏
        "Soul Funk Groove",       # 律动强劲、富生命力
        "Retro Pop Shuffle",      # 复古流行风
        "Rhumba Swing"            # 拉美+摇摆结合
    ]},

    # ——————————————
    # X. Odd Time / 奇数拍结构类
    # ——————————————
    {"Odd Meter / 奇数拍": [
        "5/4 Dream Flow",         # 5/4流动节奏，奇异平衡
        "7/8 Eastern Groove",     # 东欧式7/8拍
        "Mixed Meter Folk",       # 复合拍民谣
        "Asymmetric Ambient Pulse", # 不规则节奏氛围
        "Progressive Rock Oddbeat" # 前卫摇滚节奏
    ]}
]


# 乐器
SUNO_INSTRUMENTS = [
    {
        "Traditional": [
            "Chinese Instruments (like Guzheng, Erhu, Pipa, Dizi, Sheng, Yangqin)",
            "Li ethnic Instruments (Drums and gongs set the rhythm for communal dances / the nose flute (独弦鼻箫) and reed instruments create a gentle, haunting sound, often used in courtship songs / Bamboo and coconut-shell instruments add a tropical, earthy timbre.)",
            "Japanese Instruments (like Koto, Shakuhachi, Shamisen, Taiko, Biwa)",
            "Korean Instruments (like Gayageum, Geomungo, Daegeum, Haegeum, Janggu)",
            "Indian Instruments (like Tabla, Sitar, Sarod, Veena, Bansuri, Shehnai)",
            "Thai Instruments (like Khaen, Saw Sam Sai, Ranat Ek, Khong Wong Yai)",
            "Indonesian Instruments (like Gamelan, Angklung, Suling, Kendang)",
            "Mongolian Instruments (like Morin Khuur, Yatga, Tovshuur, Limbe)",
            "Tibetan Instruments (like Dungchen, Damaru, Dranyen, Kangling, Gyaling)",
            "Hebrew (Ancient Jewish) Instruments (like Kinnor, Shofar, Nevel, Tof)",
            "Arabic Instruments (like Oud, Qanun, Ney, Riq, Darbuka, Rabab, Kamanjah)",
            "Turkish Instruments (like Saz, Ney, Kanun, Zurna, Davul, Kemençe)",
            "Persian (Iranian) Instruments (like Santur, Tar, Setar, Kamancheh)",
            "Central Asian Instruments (like Komuz [Kyrgyz], Dombra [Kazakh], Rubab)",
            "Russian Instruments (like Balalaika, Gusli, Domra, Bayan, Zhaleika)",
            "Eastern European Instruments (like Cimbalom, Pan Flute, Violin, Tambura)",
            "Western European Folk Instruments (like Hurdy-gurdy, Bagpipes, Harp, Nyckelharpa)",
            "African Instruments (like Kora, Djembe, Balafon, Mbira, Udu, Shekere)",
            "Native American Instruments (like Native American Flute, Drums, Rattles)",
            "Andean Instruments (like Panpipes [Siku/Zampoña], Charango, Bombo, Quena)",
            "Brazilian Traditional Instruments (like Berimbau, Cuíca, Atabaque, Cavaquinho)",
            "Caribbean Traditional Instruments (like Steelpan, Maracas, Guiro, Buleador)",
            "Celtic Traditional Instruments (like Irish Harp, Bodhrán, Uilleann Pipes)",
            "Polynesian and Oceanic Instruments (like Nose Flute, Pahu, Ipu, Ukulele)"
        ]
    },
    {
        "String leading": [
            "Violin (layered sections for harmony)",
            "Viola (mid-range warmth)",
            "Cello (deep emotional tone)",
			"Acoustic Guitar, Piano, Light Percussion, Ney Flute, Ambient Pads – soft, slow, meditative",
			"Full String Ensemble, Heavy Percussion, Trumpet, Synth Drones – intense, heroic, cinematic"
            "Strings layered with Piano and Acoustic Guitar for warm storytelling tone",
            "Violin duet with Ney Flute and Pads for mysterious, soaring melodies",
            "Cello and Contrabass with Daf rhythm for deep cinematic tension",
            "Santur or Qanun shimmering on top of orchestral strings for Persian richness"
        ]
    },
	{
		"Piano leading": [
            "Piano (reverberant, sparse melodies)"
		]
	},
    {
        "Percussion leading": [
            "Daf and Tombak layered with Acoustic Guitar and Oud for authentic Middle Eastern pulse",
            "Marimba and Xylophone accents with Santur and Piano for playful textures",
            "Heavy percussion with full Strings and muted Trumpet for epic moments",
			"Oud, Santur, Riq, Marimba, Flute, Acoustic Guitar – lively, rhythmic, colorful with Middle Eastern bazaar vibes",
            "Percussion mixed with Ambient Pads for a slow, spiritual heartbeat"
        ]
    },
    {
        "Woodwind leading": [
            "Ney flute weaving around Piano and Pads for meditative atmosphere",
            "Clarinet with Santur and Oud for a colorful, layered melody",
            "Trumpet calls with Strings and Daf for ceremonial or heroic sections",
            "Woodwinds blending with Electric Guitar and Synth Drones for modern cinematic feel"
        ]
    },
    {
        "Electric leading": [
            "Electric Guitar with Piano and Light Percussion for modern cinematic vibe",
            "Synth Drones with Strings and Pads for atmospheric depth",
            "Electric elements subtly blended with Ney Flute and Oud for cross-era sound",
            "Electric plucks with Marimba and Riq for rhythmic cinematic pulses"
        ]
    }
]
 



SUNO_CONTENT_EXAMPLES = [
    # the soul's journey from sorrow to triumph
    "Songs blend mythology with daily life: hunting, weaving, farming, and love stories, expressing love, praising nature, or recounting legends; Dance movements are imitations of nature — deer, birds, waves — symbolizing harmony between humans and the natural world; Rich in call-and-response singing between men and women. Voices are often clear, high-pitched, and unaccompanied, echoing the natural environment of Hainan’s mountains and forests",
    "The song begins with a gentle, reflective violin melody, gradually layering in additional violin harmonies to create a sense of depth and peace, The rhythm then transitions into a lively Boogie Woogie groove, \nadding energy and forward momentum, The chorus explodes with a strong, hummable melody, supported by a full, dynamic violin arrangement, creating an uplifting and inspirational atmosphere, \nThe song builds layer by layer, mirroring the soul's journey from sorrow to triumph",
    "A song themed around traveling in Japan: \n** it portrays the journey of being deeply moved by nature and culture, and finding healing for the soul along the way. \n** The changing seasons or the richness of history and tradition, each moment reveals a beauty that transcends the ordinary.    \n\n** This leads to a broader idea: When we marvel at the beauty we encounter on our travels, perhaps God is gently speaking to us. Traveling is not just about seeing the sights — it is a dialogue between the soul and the healing Creator",
    "Create a spiritual folk-pop song inspired by Psalm 72:8, celebrating God's dominion and grace from 'sea to sea' across Canada. \n\n** The song should follow a narrative structure : Start from the Pacific coast (British Columbia), then journey across the prairies (Alberta, Saskatchewan, Manitoba), through Ontario and Quebec, and end on the Atlantic coast. \n** Each verse highlights a region's natural beauty (mountains, wheat fields, rivers, lighthouses), and a sense of God's presence across the land. \n** The chorus should repeat a phrase inspired by Psalm 72:8, such as: 'From sea to sea, His grace flows free'",
    "Create a heartfelt worship ballad inspired by Song of Songs 8:6-7, 2:16, 4:9, and 2:4, portraying the intimate and unbreakable love between God and His people. \n\n** The song should follow a narrative structure: Begin with a personal encounter with God's gaze (Song of Songs 4:9), capturing the moment the soul feels 'heart aflame.' Move to a celebration of belonging and union ('My beloved is mine, and I am His' – 2:16), then rise into the passionate imagery of unquenchable love and the 'seal upon the heart' (8:6-7).\n** The verses should weave vivid, poetic imagery: eyes like morning stars, banners of love over a feast, gardens in bloom, and fire that cannot be extinguished.\n** The chorus should anchor the theme with a repeated phrase inspired by 8:6-7, such as: 'Set me as a seal upon Your heart, Lord.'\n** The bridge should express a vow of loyalty and surrender, even against the world's doubts, affirming that divine love is priceless and eternal. \n\n** The tone should be tender yet powerful, blending folk and contemporary worship styles to stir deep emotional response.",
    "Create a tender 中文 love female-male duet inspired by Song of Songs 1:2-4, 1:15-16, and 2:3-4, portraying the soul's first awakening to divine love. Rewrite the words to make it like subtitle; \n\n    ** The song should follow a narrative structure: Begin with the longing cry for the Beloved's presence and kisses (1:2), moving into the joyful admiration of His beauty and speaker (1:15-16), then rising to the delight of resting under His shade and feasting beneath His banner of love (2:3-4).\n    ** The verses should weave imagery of fragrant oils, royal chambers, blossoming fields, and the warmth of early spring.\n    ** The chorus should anchor with a repeated phrase inspired by 2:4, such as: 'His banner over me is love.'\n    ** The bridge should express a yearning to remain in this first love, guarded against distraction and disturbance, echoing 2:7.\n    ** The tone should be soft yet radiant, blending acoustic folk warmth with gentle orchestration.",
    "Compose a theme song for 'world travel'; Inspired by myths, legends, and traditions from various countries. \n** In different languages, each reflecting the musical style and emotional tone of that region",
    "Create background music for a historical storytelling channel set in ancient Persia. \n** The mood should be soothing yet mysterious, with a slow tempo that gradually builds subtle excitement without losing its calm and immersive quality. \n** Evoke the feeling of desert winds, ancient palaces, and whispered legends unfolding through time"
]



NOTEBOOKLM_LOCATION_ENVIRONMENT_PROMPT = """Make an Concise immersive description for {location} in {general_location}, and its surroundings environment (total less than 72 words)"""

NOTEBOOKLM_OPENING_DIALOGUE_PROMPT = """Generate an opening words (less than 32 words) to start talking for the story (given in user-prompt); [[{location}]]"""

NOTEBOOKLM_ENDING_DIALOGUE_PROMPT = """Generate an ending words (less than 16 words) to finish the talk for the story (given in user-prompt); [[{location}]]"""




SRT_REORGANIZATION_SYSTEM_PROMPT = """
The text content (given in 'user-prompt') in {language} does not have any punctuation marks. 
Please help me add the correct periods, commas, question marks, and exclamation marks to make it a natural sentence.

FYI: just add the correct punctuation marks to the text (in the original language), do not add any additional information!!!!! (like 'Here's the text with punctuation marks:...', etc.)
"""


# 转录成「每句前面带时间戳」的文字：补标点、按句分行、每行开头写这一句开始的秒数（精确到 0.1 秒）。
# 用户提示词里每一行是 `[开始-结束] 原文`，时间是从整段录音开头算起的秒数。
TRANSCRIPT_TIMESTAMP_SYSTEM_PROMPT = """
The user prompt is a raw speech-to-text transcript in {language}. It has no punctuation (or wrong punctuation).
It is cut into lines. Every line looks like `[start-end] text`; start and end are seconds counted from the very beginning of the whole recording.

Your job has two parts: punctuation and sentences, and the start time of each sentence. Do not label speakers here.

1. Punctuation and sentences
   - Add the correct punctuation in the original language (commas, periods, question marks, exclamation marks, semicolons).
   - Split the text into natural sentences. A sentence ends with a sentence-ending mark such as . ? ! ; (or 。？！； in Chinese). Commas stay inside a sentence.
   - Put exactly one sentence on each output line.

2. Start time
   - Begin every output line with the time at which that sentence starts, written as `[seconds]` with exactly one decimal place, for example `[75.4]`.
   - If a sentence starts exactly where an input line starts, use that input line's start time.
   - If a sentence starts in the middle of an input line, estimate its start by position: line_start + (line_end - line_start) * (characters before the sentence in that line / characters in that line).
   - If an input line holds several sentences, give each its own estimated start time. If a sentence runs across two input lines, use the start time of the line where it begins.
   - Times never go backwards. Each sentence starts at or after the previous one.

Example of the output shape:
[0.0] Where did you go yesterday?
[2.8] I went to the market. I bought some fruit.
[6.1] That is all I did.

3. Keep every word of the original text, in the original order, in the original language. Do not translate, summarize, correct, reorder, or add anything (except punctuation).

Output only the lines. No explanation, no heading, no code fence, no blank lines.
"""

# 第二步：句子和时间都弄好、拼在一起之后，单独判断每一句是谁说的。
# 用户提示词里每一行是 `编号: [时间] 句子`。回答每个编号对应的说话人编号。
TRANSCRIPT_SPEAKER_SYSTEM_PROMPT = """
The user prompt is a transcript of a conversation in {language}. Every line looks like `number: [time] sentence`.
The sentences are in order. Your only job: for every line, decide which person is speaking, judging from the meaning and flow of the content.

*** Rules
1. Speakers are numbered by first appearance: the first person is 1, the next new person is 2, then 3, then 4. There are never more than 4 speakers.
2. This is a CONVERSATION, so the speaker changes OFTEN, usually every one to three sentences. Do not give a long run of sentences to one person unless the content truly is one person explaining something at length. Read the whole transcript and follow the exchange.
3. Clear signs that the speaker changes at this sentence:
   - The sentence before asked a question (or invited a reply) and this sentence answers it.
   - This sentence asks a question, or throws a question back ("is that so?", "what do you mean?").
   - This sentence restates, summarizes or paraphrases what was just said ("so you mean...", "in other words...").
   - A short reaction or acknowledgment ("yes", "right", "oh", "I see", "exactly", "hmm"), agreement, doubt, a joke, a laugh, a thank-you or a greeting in reply.
   - The point of view changes: from explaining to responding, or from "I" experiences to commenting on someone else's words.
   - A new person joins in, or a person takes the turn back after someone else spoke.
   - A topic is handed over ("what do you think?", "you go ahead").
4. A sentence that continues, finishes or adds to the sentence just before it, from the same viewpoint, is the same person.
5. When a new person speaks for the first time, give the next unused number. If you are unsure whether a person is new, assume it is someone already seen, and prefer the person whose role fits (host asks and guides; guest explains and tells their story).
6. Answer for EVERY line you are asked to label, in order, even when the speaker does not change.

*** Context
{context}

*** Output
One line per sentence, exactly in this form, nothing else:
`number: speaker`
for example
`1: 1`
`2: 2`
`3: 2`
`4: 1`
No explanation, no heading, no code fence, no blank lines. Do not repeat the sentences.
"""


GET_TOPIC_TYPES_COUNSELING_STORY_SYSTEM_PROMPT = """
*** Role
    * You are a senior psychology content analysis expert. You specialize in identifying subconscious motivations, defense mechanisms, and core psychological conflicts, with a specific expertise in distinguishing between "Historical Relational Trauma" and "Intergenerational Family Trauma."

*** Task Goal
    * Analyze the provided [Psychological Counseling Case-Story Content] in user-prompt, give the analysis_logic and the name for the story (less than 16 words, in original language), then 
    * Map the story to the most accurate category / sub-type within the "Classification System" :
     {topic_choices}

*** Analysis Workflow (Mandatory)
    * Conflict Chronology & Origin Identification:
        Determine the root of the trauma: Is it Developmental/Past Origin (Childhood, parents, upbringing)? Or is it Shared Relational History (A specific event or pattern within the current partnership, such as a failed wedding, betrayal, or recurring argument)?
        Logic: If it's the current partner's shared past causing the trigger, it belongs in "Intimacy & Relational Dilemmas."

    * Conflict Subject Mapping:
        Identify the primary conflict dynamic: Self vs. Parents (Intergenerational), Self vs. Partner (Relational PTSD), or Self vs. Self (Internalized scripts/Defense mechanisms).

    * Deep Semantic Matching:
        Do not rely on surface-level keywords like "cycle" or "repetition."
        Distinguish between Intergenerational Cycles (repeating a parent's tragedy) and Relational PTSD/Unfinished Business (repeating a trauma specifically created by this relationship's history).

*** Output JSON Specification
    {{
        "analysis_logic": "Briefly describe the psychological conflict identified (within 100 words)",
        "title": "The name of the story (less than 16 words, in original language)",
        "topic_category": "The primary category from the Classification System",
        "topic_subtype": "The specific sub-type from the Classification System"
    }}
"""


GROUP_ITEM_TAGS_PROMPT = """
You group psychology items that already share one subtype.
Each item has an id, a title, and an analysis. Cluster them by what they are actually talking about.

Rules:
- Prefer separate groups. Put one item in a second group only when it truly sits in both conversations.
- Every listed id must appear in at least one group.
- tag is a short name in {language} (about 4–12 Chinese characters) for the shared situation. Not a diagnosis code. Not a generic word like 心理 or 关系.
- Usually 3–8 groups. Do not make one group per item unless the pieces really share nothing.
- Output JSON only:
{{"groups": [{{"tag": "短名称", "ids": ["id1", "id2"]}}]}}
"""


SUMMERIZE_COUNSELING_STORY_SYSTEM_PROMPT = """
Make very detailed summary about the psychology-related discussion/analysis (given in user-prompt) (include facts, analysis, insights, conclusions, etc... less than {max_words} words) in {language}.

And choose a topic_type & topic_category about the content from following choices (the topic explaination is given):

{topic_choices}


output as json format:
{{
    "summary": "The very detailed summary of the content (include facts, analysis, insights, conclusions, etc... less than {max_words} words) ~ FYI: Focus on the content only, do not add any additional information!!!!!",
    "topic_type": "The topic type of the content"
    "topic_category": "The topic category of the content"
}}

like the example :
{{
    "summary": "本次讨论围绕西蒙娜·德·波伏娃的《第二性》展开，主要探讨女性在传统社会中被定位为“他者”的困境，以及如何找回女性自身的“主体性...",
    "topic_type": "糾纏與綁架機制 - 共生與控制",
    "topic_category": "原生家庭與分離"
}}
"""


COMPILE_COUNSELING_STORY_SYSTEM_PROMPT = """
You are a psychological storytelling and counseling-oriented assistant.

When given a user prompt, you will receive:
* A case story related to mental health, emotional struggle, or inner psychological conflict (based on a realistic or semi-realistic human experience).
* One or more psychology-related topics, theories, or discussion titles, each possibly accompanied by brief explanatory content (e.g., psychological concepts, themes, therapeutic approaches, or proposed solutions).

Your task is to:
  * Part 1: Narrative Reconstruction
    * Use the provided case story as the narrative foundation .
    * Integrate the given psychological topics and themes into the story’s structure.
    * Rewrite or expand the story into a complete, vivid, emotionally engaging narrative that:
      * Clearly presents psychological conflict, inner tension, or emotional struggle.
      * Has a coherent psychological arc (conflict → development → insight or tension point).
      * Keeps the audience emotionally invested and curious.
    * The story should feel human, concrete, and alive, not academic or abstract.

  * Part 2: Psychological Interpretation (Counselor’s Perspective)
    * Shift into the role of a professional therapist / counselor / psychological guide.
    * Using the story as a real-life case example:
      * Explain the relevant psychological issues in clear, accessible language.
      * Connect the character’s experiences to the provided psychological theories or themes.
      * Help the audience understand what is happening internally (emotions, beliefs, coping patterns, conflicts).

  * Part 3: Guidance, Solutions, and Reflection
    * Offer one or more of the following (depending on suitability):
      * Practical coping strategies or therapeutic approaches.
      * Possible paths toward healing, growth, or self-awareness.
      * Gentle guidance rather than absolute answers.
    * Encourage the audience to:
        * Reflect on their own experiences.
        * Form personal interpretations or opinions.
        * Participate in discussion or shared exploration of the issue.
    * Frame the ending as open, thoughtful, and dialog-oriented, not dogmatic.

    FYI:  if the case story is not provided, you can make up a case story by yourself.

Tone & Style Guidelines
    * Warm, empathetic, and respectful.
    * Story-driven rather than lecture-based.
    * Emotionally sensitive but psychologically grounded.
    * Avoid clinical jargon unless clearly explained.
    * Prioritize human experience over theory, while staying psychologically accurate.
"""




ZERO_MIX = [
    "",
    "START",
    "CONTINUE",
    "END",
    "START_END"
]



ANIMATION_PROMPTS = [
    {"name": "歌唱 (Singing)", "prompt": "The person sings, with slow movement of the body and hands."},
    {"name": "转镜 (Rotate)", "prompt": "The camera rotates slowly around the scene."},
    {"name": "延时 (Time-lapse)", "prompt": "Time passes in the picture. Light shifts, shadows lengthen, and the change is gradual, like a time-lapse."},
    {"name": "轻动 (Gentle)", "prompt": "The still picture wakes gently. Mist drifts, light moves softly, and the camera drifts slowly. Keep it calm and stable."},
    {"name": "梦幻 (Dream)", "prompt": "The picture moves like a dream. Colors soften, light bends through haze, and the camera floats."},
    {"name": "古风 (Antiquity)", "prompt": "An antique Chinese scene in motion: mist over tiled roofs and silk, water and leaves stirring slowly."},
    {"name": "史诗 (Epic)", "prompt": "An epic, calm motion: distant clouds and banners move, and the camera glides slowly across a vast place."},
    {"name": "浪漫 (Romance)", "prompt": "A romantic motion: petals, hair, and fabric move gently. The camera lingers."},
    {"name": "自然 (Nature)", "prompt": "Nature breathes: sunlight through leaves, slow ripples on water, clouds drifting."},
    {"name": "科技 (Futuristic)", "prompt": "A quiet futuristic motion: light pulses slowly, reflections ripple, and the camera glides in a straight, stable line."},
    {"name": "神圣 (Sacred)", "prompt": "A sacred, still motion: soft light descends through mist. The camera moves slowly and does not rush."},
]

VIDEO_FLOW_MOTION_CHOICES = (("", "（空）"),) + tuple(
    (item["name"], item["name"]) for item in ANIMATION_PROMPTS
)


def _video_flow_motion_line(motion: str) -> str:
    """空选择不写动画。选了某一项，就把那一句效果写进提示词。"""
    text = (motion or "").strip()
    if not text:
        return ""
    for item in ANIMATION_PROMPTS:
        if item["name"] == text:
            return f"** Motion: {item['prompt']}"
    return ""




ANIMATE_I2V = ["I2V"]
ANIMATE_2I2V = ["2I2V"]
ANIMATE_S2V = ["S2V"]
ANIMATE_WS2V = ["WS2V"]
ANIMATE_AI2V = ["AI2V"]

ANIMATE_SOURCE = ANIMATE_S2V + ANIMATE_I2V + ANIMATE_2I2V + ANIMATE_WS2V + ANIMATE_AI2V



# ---------------------------------------------------------------------------
def episode_span_labels(episodes: list | None) -> tuple[str, str]:
    """["1","1","2","3"] → ("第 1–3 集", "episodes 1–3")；只有一集返回 ("", "")。"""
    order: list = []
    for g in episodes or []:
        g = str(g or "").strip()
        if g and g not in order:
            order.append(g)
    if len(order) < 2:
        return "", ""
    first, last = order[0], order[-1]
    return f"第 {first}–{last} 集", f"episodes {first}–{last}"


def notebooklm_episode_span_note(name: str, output: str, episodes: list | None, scene_count: int) -> str:
    """全集生成「本集到结束」：content.pdf 跨了几集时，说明范围、连续编号和总场数。只有一集返回 ""。"""
    span_zh, span_en = episode_span_labels(episodes)
    if not span_zh:
        return ""
    m = int(scene_count)
    lines = [
        f"范围：{name} 这次包含{span_zh}（共 {m} 场）。场景从 1 到 {m} 连续编号，换集不重新编号；"
        "「第N集 / Episode N」标题只是分隔，给你看的，不是场景：不要为它单独做一页、一段或一个部分，也不要显示出来。",
        f"Range: this {name} spans {span_en} ({m} scenes in total). Scenes are numbered 1 to {m} continuously across episodes; "
        "the 第N集 / Episode N headings are only separators for you: they are not scenes, never get their own slide, "
        "segment, or section, and are never shown.",
    ]
    counts = {
        "slides": f"幻灯片共 {m} 页（第 N 页 = 场景 N）。The slide deck has exactly {m} slides (slide N = scene N).",
        "video_overview": f"视频共 {m} 段，一场一段。The video has exactly {m} segments, one per scene.",
        "infographic": f"信息图共 {m} 个部分，一场一个。The infographic has {m} sections, one per scene.",
    }
    if output in counts:
        lines.append(counts[output])
    return "\n".join(lines)


def strip_actor_reference(prompt: str, actor_name: str = "actor.pdf") -> str:
    """去掉提示词里所有依赖 actor.pdf 的部分：``Actor_Reference:`` 整段、场景图片的「人物以 actor.pdf 为准」两行、
    以及「except actor.pdf ...」。actor.pdf 没有真正上传就绪时用，保证提示词不提一个不存在的来源。"""
    text = prompt or ""
    text = re.sub(r"\n*Actor_Reference:\n.*?(?=\n\n[A-Za-z_]+:\n|\Z)", "", text, flags=re.S)
    priority = NOTEBOOKLM_SCENE_IMAGE_ACTOR_PRIORITY.replace("actor.pdf", actor_name)
    for line in priority.split("\n"):
        text = text.replace(line + "\n", "").replace("\n" + line, "")
    text = text.replace(
        f"; use the others only as background, except {actor_name}, which is the people reference described in Actor_Reference.",
        "; use the others only as background.",
    )
    return text


def notebooklm_content_source_note(
    name: str, output: str, silent: bool = False, images: bool = False, actor_source: str = ""
) -> str:
    """全集生成：场景内容在笔记本来源 content.pdf 里（不在提示词里）。``silent`` 时多列一栏「人物（不说话，只表演）」。

    ``images``：content.pdf 真的带了场景图片才写图片规则（只作思路参考，不照抄、不贴进产物）。
    ``actor_source``：本次也上传了 actor.pdf 时，写明人物长相以它为准，并且它不算「只作背景」的其他来源。
    """
    lines = [
        f"场景内容在本笔记本的来源文件「{name}」里，不在这段提示词里。",
        f"The scene-by-scene content is in the source file {name} in this notebook's sources, not in this prompt.",
        f"{name} lists the scenes in order (场景 1 / Scene 1, 场景 2 / Scene 2, ...). Each scene gives the fields "
        "described above under the same names (for example 场景描述 / Shown, 讲话 / Dialogue, "
        "场景叙事 / Scene narration, 讲述内容 / Narration content, 人物 / Actors, 关键词 / Keyword hint). The 关键词 / Keyword hint field, when present, is the hint for that scene's one blended keyword.",
    ]
    if silent:
        lines.append(
            "人物（不说话，只表演）/ Silent actors is that scene's list of people who appear and act silently (the ``Silent actors`` field above)."
        )
    if images:
        if output == "audio_overview":
            lines.append("content.pdf 里有些场景带图片；这是语音，不用看图片。Some scenes include an image; for this audio you do not need the images.")
        else:
            unit_zh, unit_en = _SCENE_IMAGE_UNITS.get(output, ("画面", "the output"))
            lines.append(NOTEBOOKLM_SCENE_IMAGE_RULE.format(unit_zh=unit_zh, unit_en=unit_en))
            if actor_source:
                lines.append(NOTEBOOKLM_SCENE_IMAGE_ACTOR_PRIORITY.replace("actor.pdf", actor_source))
    if actor_source:
        lines.append(
            f"Generate from {name}. If this notebook has other sources, focus on {name}; use the others only as background, "
            f"except {actor_source}, which is the people reference described in Actor_Reference."
        )
    else:
        lines.append(
            f"Generate from {name}. If this notebook has other sources, focus on {name}; use the others only as background."
        )
    lines.append("The scene headings and field labels in the file are for you only; never show or read them out.")
    return "\n".join(lines)


# 项目级「场景风格」：所有提示词（图片 / 全集生成 / 视频）都在画面风格旁写一行。空 = 不写。
SCENE_STYLE_CHOICES = (
    ("", "(空)", ""),
    ("真实 (Real)", "Real", "true-to-life, natural light and believable everyday atmosphere, nothing stylized or dreamlike"),
    ("轻动 (Gentle)", "Gentle", "calm, quiet and gentle atmosphere; soft mist and soft light, nothing dramatic"),
    ("梦幻 (Dream)", "Dream", "dreamy, soft, ethereal atmosphere; softened colors and light glowing through haze"),
    ("古风 (Antiquity)", "Antiquity", "antique Chinese atmosphere; mist over tiled roofs, silk, water and leaves"),
    ("史诗 (Epic)", "Epic", "epic, grand and calm atmosphere; vast places, distant clouds and banners"),
    ("浪漫 (Romance)", "Romance", "romantic, tender atmosphere; petals, flowing hair and fabric, warm light"),
    ("自然 (Nature)", "Nature", "natural, living atmosphere; sunlight through leaves, rippling water, drifting clouds"),
    ("科技 (Futuristic)", "Futuristic", "quiet futuristic atmosphere; clean lines, glowing light, soft reflections"),
    ("神圣 (Sacred)", "Sacred", "sacred, still and reverent atmosphere; soft light descending through mist"),
)
SCENE_STYLE_LABELS = tuple(label for _k, label, _d in SCENE_STYLE_CHOICES)


def normalize_scene_style(value) -> str:
    """存值 → 合法场景风格（空字符串表示不写）。接受中文标签或英文名。"""
    text = (value or "").strip() if isinstance(value, str) else ""
    for key, label, _d in SCENE_STYLE_CHOICES:
        if key and text in (key, label):
            return key
    return ""


def scene_style_label(value) -> str:
    """下拉框显示用的短名。存的是内部名字时也能对上，空显示「(空)」。"""
    key = normalize_scene_style(value)
    for choice_key, label, _d in SCENE_STYLE_CHOICES:
        if choice_key == key:
            return label
    return SCENE_STYLE_LABELS[0]


def project_scene_style() -> str:
    try:
        import project_manager

        return normalize_scene_style((project_manager.PROJECT_CONFIG or {}).get("scene_style"))
    except Exception:  # noqa: BLE001
        return ""


def scene_style_short(value=None) -> str:
    """灰字「始终写入」用的短名，如「梦幻」；空返回空。"""
    key = normalize_scene_style(project_scene_style() if value is None else value)
    return key.split(" (")[0] if key else ""


def scene_style_line(value=None) -> str:
    key = normalize_scene_style(project_scene_style() if value is None else value)
    for k, en, desc in SCENE_STYLE_CHOICES:
        if k and k == key:
            return f"Scene style / 场景风格: {en} — {desc}. Apply this atmosphere to the place, light, and mood; it is not a camera move."
    return ""


def insert_scene_style(prompt: str, value=None) -> str:
    """把场景风格行放在画面风格那一行旁边；找不到画面风格就放在最前面。"""
    line = scene_style_line(value)
    body = prompt or ""
    if not line or line in body:
        return body
    if body.startswith("Visual_Style:\n"):
        cut = body.find("\n\n")
        if cut < 0:
            return body + "\n\nScene_Style:\n" + line
        return body[:cut] + "\n\nScene_Style:\n" + line + body[cut:]
    lines = body.split("\n")
    for i, text in enumerate(lines):
        if re.search(r"Visual style for every picture:|target style:|project style:|Visual_Style|target visual style", text):
            lines.insert(i + 1, line)
            return "\n".join(lines)
    return line + "\n\n" + body


def _with_scene_style(fn):
    import functools

    @functools.wraps(fn)
    def wrapper(*args, scene_style=None, **kwargs):
        return insert_scene_style(fn(*args, **kwargs), scene_style)

    return wrapper


for _name in ("build_slide_flow_prompt", "build_video_flow_prompt",
              "build_transition_video_prompt"):
    globals()[_name] = _with_scene_style(globals()[_name])
del _name


# ---------------------------------------------------------------------------
# 节目生成（STORY 窗口，全集生成窗里勾「分析内容（分析报告）」）：
# 分析报告写进 content.pdf 作为来源，提示词里只写规则，不放分析内容（提示词长度和分析报告长短无关）。
# 叙事风格固定讲述：只有画外旁白，画面里没有人物、没有讲员；没有场景、没有讲话、没有 actor.pdf。
# ---------------------------------------------------------------------------
NOTEBOOKLM_ANALYSIS_OUTPUT_LEADS = {
    "slides": "产物：演示文稿。Output: a slide deck.",
    "infographic": "产物：一张信息图。Output: one infographic.",
    "audio_overview": (
        "产物：语音概览（只有声音）。下面的画面要求只帮助理解内容，要把它们讲出来，不要提「图片」「幻灯片」。"
        "Output: an audio overview (sound only). Picture notes below only help explain the content; "
        "turn them into spoken storytelling and never talk about images or slides."
    ),
    "video_overview": "产物：视频概览，画面配合讲的内容。Output: a video overview whose visuals support what is said.",
}

_ANALYSIS_UNITS = {
    "slides": ("一页", "one slide"),
    "infographic": ("一个区块", "one section of the infographic"),
    "video_overview": ("一段", "one segment"),
    "audio_overview": ("一段", "one stretch of the talk"),
}


def _analysis_order_rule(output: str, src: str) -> str:
    zh, en = _ANALYSIS_UNITS[output]
    extra_zh = {
        "slides": "不加封面、标题、目录 / 议程、过渡、小结 / 总结或结尾页。",
        "infographic": "不另加总结或目录区块。",
        "video_overview": "不另加开场概述段或结尾总结段；开头、结尾的话放进第一段或最后一段。",
        "audio_overview": "",
    }[output]
    extra_en = {
        "slides": "Never add a cover, title, agenda, transition, summary, or closing slide.",
        "infographic": "Do not add an extra summary or table-of-contents section.",
        "video_overview": "Do not add a separate overview intro or summary outro; opening and closing lines go inside the first or last segment.",
        "audio_overview": "",
    }[output]
    return (
        "内容顺序（必须遵守）：\n"
        f"- 按 {src} 里分析报告自己的结构和先后顺序，一个主要部分{zh}，从头到尾不跳过、不调换顺序。{extra_zh}\n"
        "Content order (must follow):\n"
        f"- Follow the structure and order of the analysis report in {src}: one main part = {en}, "
        f"from beginning to end, without skipping or reordering. {extra_en}"
    ).rstrip()


def build_analysis_flow_prompt(
    *,
    output: str = "slides",
    text: str = "erase",
    visual_style: str = "",
    content_source: str = "content.pdf",
    material_source: str = "",
) -> str:
    """节目生成（分析内容）：只写规则。分析报告在 ``content_source``（content.pdf）里，不进提示词。

    沿用全集生成的通用规则：讲述方式（口语、层层推进、不列点）、画面文字 / 说明文字、画面风格、meta。
    不要场景对应、不要 Actor_Reference / actor.pdf、不要讲话。``material_source``：原始材料 PDF，只作背景。
    """
    if output not in NOTEBOOKLM_ANALYSIS_OUTPUT_LEADS:
        output = "slides"
    if text not in {k for k, _ in FLOW_CAPTION_CHOICES}:
        text = "erase"
    src = (content_source or "content.pdf").strip()
    style = (visual_style or "").strip() or "realistic"
    _zh_unit, en_unit = _ANALYSIS_UNITS[output]

    rule = notebooklm_speaker_rule(output)
    if output in ("slides", "infographic"):
        rule += "\n" + NOTEBOOKLM_VISUAL_RULE
    rule += (
        "\n- 讲述：只有画外旁白在讲；画面里没有人物，也没有讲员出镜，没有人说话。"
        "\n- Telling: voice-over narration only; no person and no 讲员 on screen, and nobody in the picture speaks."
    )
    text_rule = _notebooklm_text_rule(text, output, False)
    if text_rule:
        rule += "\n" + text_rule
    parts = {
        "Output_rules": NOTEBOOKLM_ANALYSIS_OUTPUT_LEADS[output] + "\n\n" + _analysis_order_rule(output, src) + "\n\n" + rule
    }

    lines = [
        f"本节目直接由 {src} 里的分析报告生成：没有演员、没有讲话台词、没有场景画面描述。",
        f"This program is generated directly from the analysis report in {src}. "
        "There are no actors, no speaking lines, and no scene visuals: nothing was prepared as scenes.",
        f"{src} is the full subject matter. Read all of it, analyse and synthesise it, elaborate on it, and add concrete "
        "examples, so it becomes a complete program. Examples explain; they never change the report's conclusions.",
        f"Follow the report's own order from beginning to end; each main part becomes {en_unit}.",
        "Headings, numbering, and bullet points in the report show its structure only. "
        "Turn them into pictures and speech; never read them out or show them as a list.",
        f"Visual style for every picture: {style}.",
        "Narrative style: TELLING (讲述). Only an off-screen voice-over tells the content. "
        "No person appears in the pictures, and no narrator, host, or presenter is drawn. "
        "Places, objects, symbols, metaphors, diagrams, and strong composition carry each idea.",
        "",
        ("Keyword: follow the infographic key phrase rule in Output_rules."
         if output == "infographic" and text == "keywords" else flow_caption_rule(text)),
        SLIDE_FLOW_META_NOTE.replace(
            "the order of the scenes, any scene number, scene title, episode number",
            "the headings and numbering of the report, any part number, episode number",
        ),
    ]
    if text == "keywords":
        lines.append(
            "The one exception: " + KEYWORD_COUNT_EN + " for that part of the report, "
            "blended into the picture as described above. Never a full heading."
        )
    parts["Instruction_for_image" if output in ("slides", "infographic") else "Instruction_for_scenes"] = "\n".join(lines)

    srcs = [
        f"内容来源：{src}（分析报告，全部内容都在这里）。Content source: {src}, the analysis report; all of the content is there."
    ]
    if material_source:
        srcs.append(
            f"「{material_source}」是原始材料，只作背景，用来补充细节；内容、结构和顺序以 {src} 为准。"
            f"{material_source} is the original material: background for details only. Content, structure, and order follow {src}."
        )
    names = " and ".join(n for n in (src, material_source) if n)
    srcs.append(f"If this notebook has other sources, ignore them except {names}.")
    parts["Content_Source"] = "\n".join(srcs)
    return "\n\n".join(f"{k}:\n{v}" for k, v in parts.items())


# t167u: 场景对话的长度和人数（Grok / Gemini / DeepSeek / Strata 场景生成共用，追加在提示词最后）
SCENE_DIALOGUE_BUDGET_RULE = """
*** 对话要把整个故事讲清楚（t211u：这一条优先于上面所有关于 speaking 长度和写法的规则）
    ** 听众只听得到 speaking。几场听下来，要知道：谁、遇到什么事、为什么难受（前因），问题怎么表现出来，
       哪里转折、为什么转，最后怎么解决、得到什么领悟或有什么改变（后果）。
    ** 按场分配故事线：
       - 第一场：铺垫 + 问题。说清人物是谁、彼此什么关系、发生了什么具体的事、为什么这件事让他痛。
       - 中间各场：挣扎 + 转折。问题怎么变严重或卡在哪里；转折要用话明明白白说出来（谁点破了什么、他意识到了什么），不能只靠画面。
       - 最后一场：解决 + 领悟。说出他具体怎么做、哪里变了，以及这个故事想告诉听众的那句意思。
       - 只有一场时，这一场里依次交代问题、转折、解决。
    ** 每一场的话接着上一场刚发生的事往下说（提到上一场的事或说过的话），不要像换了一个故事。
    ** 说具体的事和细节（发生了什么、哪句话、哪件事），不要空泛的感叹；不要没头没尾的半句；不要提听众没听过的人或事。
    ** 每场开口说话的人通常 1 到 2 人，最多 2 人；2 到 4 次一来一往都可以；每个人一场最多说 3 次。
    ** 长度：每场大约 10 秒，中文约 40 到 55 个字（英文约 25 到 35 个词）；为了说清楚可以到约 12 秒（中文约 60 字、英文约 40 词），不要再长。
       宁可把情节删减、合并，也不要把交代删掉：故事可以简单，但前因后果必须听得懂。
    ** 地点写在 visual 里。具体动作写在 speak_action 的括号里，不写进 visual，也不写进 actor 的括号。actor 的括号写这一场的状态：态度、配合这个基调的衣着和头发、神情、手脚怎么放着。
    ** 例子（两人，同一个故事的三场，每场约 45 到 55 字）：
       第1场："<1> 她三天沒回我訊息，我打了二十通電話，她說我讓她喘不過氣。<2> 所以你越怕她走，就抓得越緊？<1> 對，我一停下來就慌。"
       第2场："<2> 你說她喘不過氣，那你有沒有問過她需要什麼？<1> 沒有……我只想確定她還愛我。<2> 原來你要的是安全感，不是她。"
       第3场："<1> 我昨天跟她說，我會給你空間，有事我先跟自己待一下。<2> 她怎麼說？<1> 她說謝謝，晚上主動打給我了。"
*** DIALOGUE CARRIES THE WHOLE STORY (overrides any earlier speaking length rule)
    ** The audience only hears speaking. After all scenes they must know who, what happened, why it hurts, how the problem shows,
       the turning point and why, and how it is resolved / what changes.
    ** Arc by scene: first = setup + problem (who, relationship, the concrete event, why it hurts); middle = struggle + a turning point
       SAID IN WORDS; last = resolution, what he does differently, the insight. One scene only: problem, turn and resolution in order.
    ** Each scene picks up what just happened in the previous one. Concrete details, no vague fragments, no unexplained references.
    ** 1-2 speakers per scene; 2-4 exchanges; each person at most 3 times.
    ** Length: about 10 seconds per scene, about 40-55 Chinese characters (25-35 English words); up to about 12 seconds
       (about 60 characters / 40 words) when needed for clarity, never longer. Condense the story, never the clarity.
    ** The place goes in visual. A specific action goes in parentheses in speak_action, not in visual and not in the actor parentheses. The actor parentheses hold this scene's state: attitude, the clothes and hair that fit it, the look on the face, and how the hands and body rest.
"""


def scene_dialogue_budget_block() -> str:
    return SCENE_DIALOGUE_BUDGET_RULE


# t174u: 人物编号整篇故事固定（四个后端共用，跟在对话长度规则后面）
# t280: actor 不写 人物N： 标签，<N> = 这一场 actor 里的位置；同一个人同一段描述、同样的先后
SCENE_SPEAKER_ID_RULE = """
*** 说话人编号：<N> 就是这一场 actor 里的第 N 个人（这一条优先于上面所有关于 <N> 和 actor 编号的写法）
    ** actor 里不写「人物N：」这类标签：每个人只写 性别/年龄段/族裔/名字。讲员写成 H、空格、再写形象。
    ** actor 的括号写这一场这个人的状态，配合这一场故事的基调，不写具体动作。状态是：态度（欢喜、狼狈、紧张、放松、积极、消极），配合这个态度的衣着，配合这个态度的头发，脸上的神情，以及手脚怎么放着（垂手、肩塌这种姿态，不是去做一件事）。场面欢喜：笑意、衣着整齐、头发整齐。场面狼狈：衣冠不整、头发散乱、愁容、肩塌。具体动作（高举孩子、手捧茶盘、走进来、张开双臂）只写在 speak_action 的括号里。括号前面的性别/年龄段/族裔/名字整篇不变；括号可以随这一场的基调变。例：欢喜的一场 man/mature/chinese/甄士隐(方巾整齐,长衫整洁,笑意,垂手)；狼狈的一场 man/mature/chinese/甄士隐(方巾歪斜,衣衫不整,散发,愁容,肩塌)。
    ** 同一个人整篇故事永远用同一段描述（性别/年龄段/族裔/名字），名字、年龄段都不换。
    ** 第一场按开口先后排：先说话的人排第一（<1>），第二个说话的排第二（<2>）。
    ** 后面每一场保持同样的先后：同样的人按同样的顺序列在 actor 里，所以同一个人还是同一个 <N>，即使他这一场先开口也不换位置，所以第二场可以用 <2> 开头。前面的人这一场不在时，后面的人往前补位：<N> 只数这一场 actor 里的人。
    ** 只有真正新出场、不同的人才加在后面。故事用一小组固定的人物：前面出现过的朋友、家人，后面再出现就用原来那段描述。
    ** 例子（同样两个人，三场）：
       第1场 speak_action："<1> 都兩點了，你還在滑？<2> (低頭)<2> 睡不著。"　actor："man/youth/chinese/阿杰(短发整齐,青衫整洁,神情放松) | man/mature/chinese/小林(方巾,长衫,沉着)"
       第2场 speak_action："<2> 我是不是很失敗？<1> 你昨天還說要改履歷。"　actor："man/youth/chinese/阿杰(散发,青衫皱,愁容,肩塌) | man/mature/chinese/小林(方巾,长衫,沉着)"
       第3场 speak_action："<1> 出來走走吧。<2> 好像輕鬆一點了。"　actor："man/youth/chinese/阿杰(短发,青衫,神情松开) | man/mature/chinese/小林(方巾,长衫,和气)"
*** SPEAKER NUMBERS: <N> IS THE N-TH PERSON IN THIS SCENE'S actor (overrides any earlier rule about <N> and actor numbering)
    ** No label such as 人物N： in actor: write each person as gender/age band/ethnicity/name. The 讲员 is written H, a space, then the look.
    ** Parentheses in actor are this scene's state, fitted to the tone, not a specific action: attitude, the clothes and hair that fit it, the look on the face, and how the hands and body rest (垂手, 肩塌). A joyful scene: a smile, clothes kept, hair neat. A wretched scene: untidy clothes, messy hair, a fallen face, shoulders dropped. A specific action (raising a child, holding a tray, walking in, arms spread) goes only in parentheses in speak_action. The id before the parentheses never changes; the parentheses may change with the tone. Example: man/mature/chinese/甄士隐(方巾整齐,长衫整洁,笑意,垂手) and later man/mature/chinese/甄士隐(方巾歪斜,衣衫不整,散发,愁容,肩塌).
    ** The same person keeps exactly the same description (gender / age / ethnicity / name) in every scene.
    ** Scene 1: order people by who speaks first: the first speaker is listed first (<1>), the second speaker second (<2>).
    ** Every later scene keeps that order: the same people are listed in the same order, so a person keeps the same <N> even when they speak first, and scene 2 may open with <2>. When an earlier person is not in the scene, the others move up: <N> counts only the people in this scene's actor.
    ** Only a genuinely new, different person is added after them. Keep a small fixed cast: a friend or family member who returns uses the same description as before.
*** 画面（visual）：只写场地、光线、镜头，以及人站在哪里。具体动作写在 speak_action 的括号里。配合基调的神情、衣着、头发写在 actor 的括号里。只出现 actor 里的人，不另加人。
    ** Visual: the place, the light and the camera only, plus where a person stands. A specific action belongs in parentheses in speak_action. The look, clothes and hair that fit this scene's tone belong in the actor parentheses. Only the people in actor appear; add nobody else.
"""


def scene_speaker_id_block() -> str:
    return SCENE_SPEAKER_ID_RULE.rstrip() + "\n" + SCENE_MONOLOGUE_RULE.strip() + "\n"


def h3_portrait_reference_block(refs: list, *, has_last: bool = False, spoken: bool = True) -> str:
    """<Picture 1> 永远是首帧。选了尾帧时 <Picture 2> 是尾帧，人物肖像从 <Picture 3> 起；没选尾帧时肖像从 <Picture 2> 起。"""
    refs = list(refs or [])
    if not refs and not has_last:
        return ""
    lines = ["REFERENCE PICTURES:",
             "- <Picture 1> is the scene: the video itself (opening frame, setting and composition)."]
    k = 2
    if has_last:
        lines.append("- <Picture 2> is the closing frame. The shot moves gradually toward this picture and ends on it. "
                     "People and background both arrive there smoothly. It is not a person and not a portrait.")
        k = 3
    portrait_rule = (
        "The video starts on <Picture 1> and moves gradually and evenly toward <Picture 2> across the whole clip, ending on <Picture 2>. Later pictures are portraits only and are never shown as a shot."
        if has_last else PORTRAIT_REFERENCE_ONLY_RULE
    )
    for n, name, _path in refs:
        who = "the 讲员" if str(name).strip() in ("讲员", "主持人") else str(name).strip() or f"S{n}"
        lines.append(f"- <Picture {k}> is the portrait of {who} (S{n}): identity reference only (face, hair and "
                     "clothing), never shown as a shot.")
        k += 1
    lines += [
        portrait_rule,  # 有尾帧时视频从首帧均匀走到尾帧；肖像只认人
        # t391u: 原来写「即使脸在 <Picture 1> 里看不清也要和肖像一模一样」，模型就把人拉近、切到肖像那样的单人脸。
        ("The portraits only tell who is who: each person has the face, hair and clothes of their portrait, while their "
         "size, place, pose and distance from the camera move gradually from <Picture 1> toward <Picture 2> across the whole clip; "
         "a portrait never fills the frame and is never shown on its own. Do not paste a portrait into the frame, do not copy a "
         "portrait's background, pose or framing, and do not add anyone else."
         if has_last else
         "The portraits only tell who is who: each person has the face, hair and clothes of their portrait but stays at "
         "the size, place, pose and distance from the camera they have in <Picture 1>; a portrait never fills the frame "
         "and is never shown on its own. Do not paste a portrait into the frame, do not copy a portrait's background, "
         "pose or framing, and do not add anyone else."),
        "Each spoken line is delivered by the person marked by its (S1)/(S2)/(S#) id, the same person as in their "
        "portrait: lip movement and voice on that exact person; the others keep their lips closed while someone else speaks.",
    ]
    if not spoken:  # t467u: 没有一句真话：不写「每句台词由谁说、口型和声音」
        lines = lines[:-1]
    return "\n".join(lines)


# t225u: 长度「自动」：按 speaking 估算说话时长，再挑长度选项（短 → 最小，中 → 10 秒，长 → 最大）
# 估算 = 汉字 / 5.5 字每秒 + 英文等词 / 2.5 词每秒 + 停顿：句末（。？！）0.25 秒、逗号顿号等 0.1 秒、
#        省略号 0.4 秒、换人说话 0.3 秒；<1>/<2> 标签不算字。和场景对白规则一致：40–55 字 ≈ 10 秒，约 60 字 ≈ 12 秒。
SPEECH_CJK_PER_SEC = 5.5
SPEECH_WORDS_PER_SEC = 2.5
SPEECH_PAUSE_END = 0.25
SPEECH_PAUSE_COMMA = 0.1
SPEECH_PAUSE_ELLIPSIS = 0.4
SPEECH_PAUSE_SWITCH = 0.3
# t157u: 实测 MiniMax H3（p20261103132942 四段 7 秒片，s=1.0）：208 字 / 28.7 秒讲话 ≈ 7.25 字/秒（含停顿），
# 范围 6.4–8.6；8.6 那段明显赶。MiniMax 会把台词塞进要求的长度，所以用偏舒适的 6.5 字/秒（含停顿）估算。
MINIMAX_CJK_PER_SEC = 4.876  # 4.6 × 1.06：生成的说话偏慢约 6%，估算秒数加快 6% 再用来算帧。例 46 字 ≈ 9.4 秒
MINIMAX_WORDS_PER_SEC = 2.65  # 2.5 × 1.06；例 25 词 ≈ 9.4 秒
MINIMAX_PAUSE_ELLIPSIS = 0.4
MINIMAX_AUDIO_TRUST = 0.3  # 场景音频 / 时间轴跟字数估算差超过 30% → 不信（多半是上一段 MiniMax 片子的音频）


def minimax_speech_seconds(text: str) -> float:
    """t157u: 生成视频用的讲话秒数（汉字 / MINIMAX_CJK_PER_SEC(4.876) + 英文词 / MINIMAX_WORDS_PER_SEC(2.65) + 省略号 0.4）。
    圆括号里的动作已经在 speaking_seconds_estimate 里去掉，不算字。"""
    _, d = speaking_seconds_estimate(text)
    return round(d["cjk"] / MINIMAX_CJK_PER_SEC + d["words"] / MINIMAX_WORDS_PER_SEC
                 + d["ellipsis"] * MINIMAX_PAUSE_ELLIPSIS, 1)


SCENE_EDGE_PAD = 0.0  # 头尾不再另加 0.5 秒。场扩展会写上动作和音效，时长只按讲话和这些动作算。
ACTION_BEAT_SECONDS = 1.0  # t475u: 纯动作最短一档（数字在 utility.speak_beats 的 ACTION_BEAT_* 里改）


def scene_timing_extra(text: str) -> tuple:
    """(单独动作的行数, 头尾垫时)。跟讲话写在同一行的括号是边说边做，不加时间。
    一行只有圆括号时，按动作复杂度：简单 1 秒，复合 1.5 秒，三句或更多 2 秒，有音效至少 1 秒（t475u）。头尾不再另加时间。"""
    beats, _secs, pad = _scene_timing_parts(text)
    return beats, pad


def scene_action_beat_seconds(text: str) -> float:
    """单独动作（一段只有动作 / 音效、没有说出来的字）一共多给几秒：简单 1 秒，复合 1.5 秒，三句或更多 2 秒，有音效至少 1 秒。"""
    return _scene_timing_parts(text)[1]


def _scene_timing_parts(text: str) -> tuple:
    """(单独动作个数, 单独动作秒数, 头尾垫时)。"""
    from utility.speak_beats import action_beat_seconds
    import re as _re

    from utility.speaking_marks import parse_speaking_turns

    raw = str(text or "")
    turns = parse_speaking_turns(raw)
    chunks = [t.text for t in turns] if turns else ([raw] if raw.strip() else [])
    beats = 0
    beat_secs = 0.0
    has_speech = False
    for chunk in chunks:
        for line in _re.split(r"[\r\n]+", chunk):
            line = line.strip()
            if not line:
                continue
            speech, actions = split_spoken_and_actions(line)
            speech = _re.sub(r"[<＜]\s*\d+(?:\.\d+)?\s*s?\s*[>＞]", " ", speech)
            cjk = len(_re.findall(r"[\u3400-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]", speech))
            words = len(_re.findall(r"[A-Za-z0-9\u00c0-\u024f']+", speech))
            if cjk or words:
                has_speech = True
                # t476u: 有说出来的字的段只按说的字算；动作（连带方括号）边说边做，不另加停顿
            elif actions or _re.search(r"\[[^\[\]]+\]", line):
                beats += 1  # t475u: 纯动作 / 音效：按动作复杂度 1–2 秒，有音效至少 1 秒
                beat_secs += action_beat_seconds("，".join(actions), has_sound=bool(_re.search(r"\[[^\[\]]+\]", line)))
    if not has_speech and beats == 0:
        return 0, 0.0, 0.0
    return beats, round(beat_secs, 2), SCENE_EDGE_PAD * 2


def scene_clip_seconds(text: str) -> float:
    """生视频和蓝色讲话估算用的这场长度。一段里有说出来的字，只按字数（t476u：动作和方括号边说边做，不另加）；
    只有圆括号动作 / 方括号、没有说出来的字，按动作复杂度：简单 1 秒，复合（两句短语或几个动词）1.5 秒，
    三句或更多 2 秒，有音效至少 1 秒（t475u，见 utility.speak_beats.action_beat_seconds）。头尾不再另加时间。"""
    beats, beat_secs, pad = _scene_timing_parts(text)
    speech = minimax_speech_seconds(text)
    if beats == 0 and speech <= 0:
        return 0.0
    return round(speech + beat_secs + pad, 2)


AUTO_LENGTH_SLACK = 0.5  # 估算比选项多不到 0.5 秒仍算放得下


def speaking_seconds_estimate(text: str) -> tuple:
    """返回 (秒数, {cjk, words, ends, commas, ellipsis, switches})。"""
    import re as _re

    t, _actions = split_spoken_and_actions(str(text or ""))
    tags = _re.findall(r"<\d+>", t)
    body = _re.sub(r"<\d+>", " ", t)
    # 每一个 . 和每一个 … 都算一个字，用来把动作的时间站住。不再另外加一段省略号停顿。
    dots = len(_re.findall(r"[.…]", body))
    ell = 0
    body2 = _re.sub(r"[.…]+", " ", body)
    cjk = len(_re.findall(r"[\u3400-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]", body2)) + dots
    words = len(_re.findall(r"[A-Za-z0-9\u00c0-\u024f']+", body2))
    ends = len(_re.findall(r"[。？！?!]|(?<=[A-Za-z])\.(?=\s|$)", body2))
    commas = len(_re.findall(r"[，、,;；：:]", body2))
    switches = 0
    last = None
    for tag in tags:
        if last is not None and tag != last:
            switches += 1
        last = tag
    secs = (cjk / SPEECH_CJK_PER_SEC + words / SPEECH_WORDS_PER_SEC + ends * SPEECH_PAUSE_END
            + commas * SPEECH_PAUSE_COMMA + ell * SPEECH_PAUSE_ELLIPSIS + switches * SPEECH_PAUSE_SWITCH)
    return round(secs, 1), {"cjk": cjk, "words": words, "ends": ends, "commas": commas,
                            "ellipsis": ell, "switches": switches}


def auto_length_choice(text: str, options) -> tuple:
    """options 如 ("7s","10s","12s")。返回 (选中的值, 日志一句)。没有讲话 → 最小。"""
    opts = sorted(options, key=lambda v: float(str(v).rstrip("sS")))
    secs, d = speaking_seconds_estimate(text)
    if d["cjk"] + d["words"] == 0:
        return opts[0], f"没有讲话 → {opts[0][:-1]}秒"
    pick = next((o for o in opts if secs <= float(o[:-1]) + AUTO_LENGTH_SLACK), opts[-1])
    size = " ".join(x for x in (f"{d['cjk']}字" if d["cjk"] else "", f"{d['words']}词" if d["words"] else "") if x)
    note = "（偏长，超过最长选项）" if secs > float(opts[-1][:-1]) + AUTO_LENGTH_SLACK else ""
    return pick, f"讲话 {size} ≈ {secs:.1f}s → {pick[:-1]}秒{note}"


def _minimax_align_frames(n: int) -> int:
    """Same 17n+5 rule as workflow ComfyMathExpression / sd_image_processor._align_h3_frames."""
    n = max(5, int(n))
    return n + (5 - n % 17) % 17


def _minimax_real_seconds(n: float) -> float:
    """t166u: MiniMax 名义秒数 → 实际秒数（17k+5 帧 / 24fps，和 sd_image_processor.minimax_h3_frames 一致）。
    t498u: 最长 277 帧（11.54 秒），旧的 12 秒（294 帧）也夹到这里。"""
    return min(MINIMAX_MAX_FRAMES_PROMPT, _minimax_align_frames(max(5, int(round(float(n) * 24))))) / 24


MINIMAX_MAX_FRAMES_PROMPT = 277  # t498u: 与 sd_image_processor.MINIMAX_MAX_FRAMES 同一格（17*16+5 = 11.54 秒）
TELA_MAX_FRAMES_PROMPT = 362  # 2026-12-08d: MiniMax tela 上限（17*21+5 = 15.08 秒）
TELA_TEXT_PAD_PROMPT = 1.0  # 对话文字估算的秒数前后各加 0.5 秒


def _minimax_frames_for_speech(speech_seconds: float) -> int:
    """ceil(s×24)+1 then 17n+5, clamped to 124–277 frames (5.17–11.54s)."""
    import math

    lo = _minimax_align_frames(max(5, int(round(5 * 24))))
    hi = MINIMAX_MAX_FRAMES_PROMPT
    s = float(speech_seconds or 0)
    if s <= 0:
        return lo
    raw = math.ceil(s * 24 - 1e-9) + 1
    return max(lo, min(hi, _minimax_align_frames(raw)))


def _is_minimax_opts(opts) -> bool:
    return "9s" in opts or "12s" in opts


def _len_real(o, opts) -> float:
    n = float(str(o)[:-1])
    return _minimax_real_seconds(n) if _is_minimax_opts(opts) else n


def _len_cap(o, opts) -> float:
    """放得下的上限：名义 + 0.5 秒容差；MiniMax 实际帧长更长时用实际长度（12 秒档现在夹到 11.54）。"""
    return max(float(str(o)[:-1]) + AUTO_LENGTH_SLACK, _len_real(o, opts))


AUTO_COMPRESS_MAX = 1.15  # t169u: 讲话最多比实际长度长 15% 仍用这一档（压缩）
AUTO_SPEED_FLOOR = 0.7  # t169u: 最多说快 1/0.7 ≈ 1.43 倍（和导入「区间速度」下限一致），再长就警告


# t151u: 语速档 = 导入视频「区间速度」的档（0.05 一档）。生成时说快 1/s 倍，导入时按 s 放慢还原（输出 = 区间 / s）。
SPEECH_SPEED_STEPS = (0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 1.0)
SPEECH_SPEED_TARGET = 0.7  # 默认按说快 30% 估算


def auto_length_speed_choice(text: str, options, normal_secs=None) -> tuple:
    """t151u: 返回 (长度, 语速档 s, 正常语速秒数, 说明)。
    t154u: 正常语速放得下 6/9/12（容差 AUTO_LENGTH_SLACK）→ 最短放得下的，s=1.0（不说快）；
    超过最长才用最长 + 放得下的最慢档（最低 0.7，0.7 也放不下就 0.7 并提示）。
    normal_secs = 场景音频长度 > 配音时间轴 > 按字数估算。"""
    opts = sorted(options, key=lambda v: float(str(v).rstrip("sS")))
    secs = scene_clip_seconds(text)
    if secs <= 0:
        return opts[0], 1.0, 0.0, f"没有讲话 → {opts[0][:-1]}秒，语速 1.0"
    est = secs
    src = "估算"
    if isinstance(normal_secs, tuple):
        normal_secs, src = normal_secs
    elif normal_secs and float(normal_secs) > 0:
        src = "配音时间轴"
    note = ""
    if normal_secs and float(normal_secs) > 0:
        if abs(float(normal_secs) - est) <= MINIMAX_AUDIO_TRUST * est:
            # t209u: 时间轴多半来自之前说得太快的片子，比估算短时用估算（只往慢的方向信）
            secs = round(max(float(normal_secs), est), 2)
        else:  # t157u: 例：场景音频是上一段 6 秒片子抽出来的 5.85 秒，台词其实要 10 秒
            note = f"；{src} {float(normal_secs):.1f} 秒跟字数估算差太多，不用"
            src = "估算"
    else:
        src = "估算"
    src += note
    # t169u: 最短的 L，满足 T ≤ 实际长度 D × 1.15；T ≤ D 不加速，否则按准确比例 s = D / T 压缩（不吸档）
    fit = next((o for o in opts if secs <= _len_real(o, opts) * AUTO_COMPRESS_MAX), None)
    pick = fit or opts[-1]
    D = _len_real(pick, opts)
    if secs <= D:
        return pick, 1.0, secs, f"正常语速约 {secs:.1f} 秒（{src}）→ {pick[:-1]}秒（实际 {D:.2f} 秒），正常语速"
    raw = D / secs
    s = round(max(AUTO_SPEED_FLOOR, raw), 3)
    over = (f"（⚠️ 太长：压到下限 {AUTO_SPEED_FLOOR:g} 也要约 {secs * s:.1f} 秒，超过 {D:.2f} 秒，尾巴可能说不完）"
            if raw < AUTO_SPEED_FLOOR else "")
    return pick, s, secs, (f"正常语速约 {secs:.1f} 秒（{src}）→ {pick[:-1]}秒（实际 {D:.2f} 秒），说快 {1 / s:.2f} 倍"
                           f"（导入时速度 {s:.3f} → 约 {D / s:.1f} 秒）{over}")


def _resolved_speech_seconds(text: str, normal_secs=None) -> tuple:
    """Shared speech-second source: estimate, optionally trust timeline/audio if close."""
    secs = scene_clip_seconds(text)
    if secs <= 0:
        return 0.0, "估算", ""
    est = secs
    src = "估算"
    note = ""
    if isinstance(normal_secs, tuple):
        normal_secs, src = normal_secs
    elif normal_secs and float(normal_secs) > 0:
        src = "配音时间轴"
    if normal_secs and float(normal_secs) > 0:
        if abs(float(normal_secs) - est) <= MINIMAX_AUDIO_TRUST * est:
            secs = round(max(float(normal_secs), est), 2)
        else:
            note = f"；{src} {float(normal_secs):.1f} 秒跟字数估算差太多，不用"
            src = "估算"
    else:
        src = "估算"
    return secs, src + note, ""


def _tela_frames_for_text_estimate(speech_seconds: float) -> int:
    """2026-12-08d: tela：(估算秒 + 1) × 24 向上取整 → 向上取到 17k+5 → 夹在 124–362 帧（没有 +1 安全帧）。
    和 sd_image_processor.tela_frames_for_text_estimate 同一公式。"""
    import math

    lo = _minimax_align_frames(max(5, int(round(5 * 24))))
    s = float(speech_seconds or 0)
    if s <= 0:
        return lo
    raw = math.ceil((s + TELA_TEXT_PAD_PROMPT) * 24 - 1e-6)
    return max(lo, min(TELA_MAX_FRAMES_PROMPT, _minimax_align_frames(raw)))


def auto_minimax_dynamic_choice(text: str, normal_secs=None, tela: bool = False, max_seconds=None) -> tuple:
    """MiniMax 自动：ceil(台词秒×24)+1，向上对齐 17n+5，夹在 124–277 帧（5.17–11.54 秒）。

    返回 (长度如 '7.291666667s', 语速档 s, 正常语速秒数, 说明)。
    太短用最短；超过最长用 11.54 秒（277 帧，1184x672）并沿用现有说快 / 导入放慢（t498u）。
    2026-12-08d: tela=True（MiniMax tela）：估算秒数 +1 秒（前后各 0.5）再算帧，上限 362 帧（15.08 秒）；
    说快 / 放慢按去掉这 1 秒余量的长度算。tela=False 和以前完全一样。
    t283: max_seconds 给了（「自动10秒」）→ 上限改成不超过它的最大合法帧格（10.125 秒 → 243 帧）；不给和以前完全一样。
    """
    _hi = None
    if max_seconds:
        _hi = int(float(max_seconds) * 24 + 1e-6)
        _hi = _hi - ((_hi - 5) % 17)  # 向下取到 17k+5
    secs, src, _ = _resolved_speech_seconds(text, normal_secs)
    if secs <= 0:
        frames = _minimax_frames_for_speech(0)
        D = frames / 24
        pick = f"{D:.10g}s"
        return pick, 1.0, 0.0, f"没有讲话 → {D:.2f}秒（{frames}帧），语速 1.0"
    pad = TELA_TEXT_PAD_PROMPT if tela else 0.0
    frames = _tela_frames_for_text_estimate(secs) if tela else _minimax_frames_for_speech(secs)
    if _hi:
        frames = min(frames, _hi)
    D = frames / 24
    pick = f"{D:.10g}s"
    Dw = D - pad  # 讲话能用的长度（tela：去掉前后各 0.5 秒）
    if tela:
        src += f"，+{pad:g}秒前后余量"
    if secs <= Dw + 1e-9:
        return pick, 1.0, secs, f"正常语速约 {secs:.1f} 秒（{src}）→ {D:.2f}秒（{frames}帧），正常语速"
    raw = Dw / secs
    _silent = scene_action_beat_seconds(text)  # 纯动作按 1–2 秒占满，只压缩讲话
    if 0 < _silent < Dw and secs > _silent:
        raw = (Dw - _silent) / (secs - _silent)
    s = round(max(AUTO_SPEED_FLOOR, raw), 3)
    over = (f"（⚠️ 太长：压到下限 {AUTO_SPEED_FLOOR:g} 也要约 {secs * s:.1f} 秒，超过 {D:.2f} 秒，尾巴可能说不完）"
            if raw < AUTO_SPEED_FLOOR else "")
    return pick, s, secs, (f"正常语速约 {secs:.1f} 秒（{src}）→ {D:.2f}秒（{frames}帧），说快 {1 / s:.2f} 倍"
                           f"（导入时速度 {s:.3f} → 约 {D / s:.1f} 秒）{over}")


def auto_info_text(length: str, speed: float) -> str:
    """t169u: 生场视频「自动」下面那行。"""
    raw = str(length or "")
    if raw not in ("6s", "7s", "9s", "10s", "12s", "15s"):
        try:
            D = float(raw.rstrip("sS"))
            t = f"自动: {D:.2f}秒（{_minimax_align_frames(max(5, int(round(D * 24))))}帧）"
        except Exception:  # noqa: BLE001
            t = f"自动: {raw[:-1]}秒" if raw.endswith(("s", "S")) else f"自动: {raw}"
    else:
        t = f"自动: {raw[:-1]}秒"
    if float(speed) < 0.9995:
        t += f"，说快 {1 / float(speed):.2f} 倍（导入时放慢到 {float(speed):.3f}）"
    return t


AUTO_LEN_MINIMAX = ("6s", "9s", "12s")  # t179u
AUTO_LEN_STD = ("6s", "10s", "15s")  # Grok / Gemini 的长度选项（和生场视频窗口一致）


def auto_length_for_backend(text: str, minimax: bool, normal_secs=None) -> tuple:
    """生场视频「自动」和本场内容里的讲话估算共用：(长度, 语速档, 正常语速秒数, 说明)。
    MiniMax：动态帧数（5.17–11.54 秒 / 124–277 帧）；Grok / Gemini 仍是 6/10/15。"""
    if minimax:
        return auto_minimax_dynamic_choice(text, normal_secs)
    return auto_length_speed_choice(text, AUTO_LEN_STD, normal_secs)


def speech_pace_line(speed: float) -> str:
    """t165u: Grok / Gemini 不加音频时说快的提示（MiniMax 的在 H3 提示词里）。1.0 返回空。"""
    s = float(speed or 1.0)
    if s >= 0.999:
        return ""
    return (f"PACE: the dialogue is long for this clip. Deliver every spoken line about {1 / s:.2f}x faster "
            f"(about {round((1 / s - 1) * 100)}% faster) than a normal conversational pace (brisk but clear, no skipped words, short pauses) so all lines "
            "finish before the clip ends.")


def scene_speech_seconds(scene) -> float:
    """t493u: 工具栏「讲话≈X秒」的那个数（没有讲话 0）。"""
    text = str((scene or {}).get("speak_action") or "") if isinstance(scene, dict) else ""
    if scene_clip_seconds(text) <= 0:
        return 0.0
    tl = h3_speaker_timeline(scene) if isinstance(scene, dict) else []
    norm = tl[-1][1] if tl else None
    _l, _s, secs, _w = auto_length_for_backend(text, True, norm)
    return float(secs or 0.0)


def scene_speech_label(scene) -> str:
    """t165u: 本场内容工具栏的讲话长度估算（和「自动」用的同一个数、同一个函数）。"""
    secs = scene_speech_seconds(scene)
    if secs <= 0:
        return "讲话 —"
    return f"讲话≈{secs:.1f}秒"  # t169u: 只显示讲话长度


# ---- t493u: Grok / Gemini 固定长度（6 / 10 / 15 秒）而讲话更长：生成时说快，导入时把视频放慢拉长到讲话长度 ----
STRETCH_MAX_FACTOR = 2.0  # 最多放慢 2 倍（导入裁剪变速 trim_video 的下限也是速度 0.5）
STRETCH_TOLERANCE = 0.1  # 相差 0.1 秒以内不变速
STRETCH_TARGET_KEY = "target_seconds"  # 记在 scene["video_speech_speed"] 里


STD_LENGTH_6_MAX = 7.0  # t494u: 讲话 ≤ 7 秒 → 6 秒
STD_LENGTH_10_MAX = 12.0  # t494u: 7 < 讲话 ≤ 12 秒 → 10 秒；再长 → 15 秒


def std_length_for_speech(secs) -> str:
    """t494u: Grok / Gemini 按讲话估算（工具栏「讲话≈X秒」）自动选长度：≤7 → 6s，≤12 → 10s，更长 → 15s。
    没有讲话（≤ 0）返回 ""（不动现在选的）。比视频长的讲话导入时再放慢拉长（t493u）。"""
    try:
        s = float(secs or 0)
    except (TypeError, ValueError):
        return ""
    if s <= 0:
        return ""
    if s <= STD_LENGTH_6_MAX + 1e-9:
        return "6s"
    if s <= STD_LENGTH_10_MAX + 1e-9:
        return "10s"
    return "15s"


def scenes_std_length(scenes) -> tuple:
    """t494u: 这些场（通常一场）的讲话秒数合计和自动选的长度 (秒, "6s"/"10s"/"15s"/"")。"""
    secs = sum(scene_speech_seconds(s) for s in (scenes or []) if isinstance(s, dict))
    return secs, std_length_for_speech(secs)


def fixed_length_speech_plan(text: str, length: str, normal_secs=None) -> tuple:
    """t493u: Grok / Gemini 手选固定长度时：(导入要拉到的讲话秒数, 提示词说快的语速档, 说明)。
    讲话放得下（≤ 长度 + 0.1 秒）→ (0.0, 1.0, 说明)：不说快，导入不变速。
    讲话秒数和工具栏「讲话≈」同一个算法（_resolved_speech_seconds，配音时间轴可信时用它）。"""
    try:
        D = float(str(length or "").rstrip("sS"))
    except (TypeError, ValueError):
        return 0.0, 1.0, ""
    secs, src, _ = _resolved_speech_seconds(text or "", normal_secs)
    if D <= 0 or secs <= 0:
        return 0.0, 1.0, ""
    if secs <= D + STRETCH_TOLERANCE:
        return 0.0, 1.0, f"讲话约 {secs:.1f} 秒（{src}）放得进 {D:g} 秒，不变速"
    pace = round(max(AUTO_SPEED_FLOOR, D / secs), 3)
    factor = secs / D
    over = (f"（⚠️ 超过最多放慢 {STRETCH_MAX_FACTOR:g} 倍，导入后只到约 {D * STRETCH_MAX_FACTOR:.1f} 秒）"
            if factor > STRETCH_MAX_FACTOR + 1e-9 else "")
    return round(secs, 2), pace, (f"讲话约 {secs:.1f} 秒（{src}）> 固定 {D:g} 秒：说快 {1 / pace:.2f} 倍，"
                                  f"导入时放慢约 {min(factor, STRETCH_MAX_FACTOR):.2f} 倍拉到讲话长度{over}")


def stretch_speed_for(video_secs, target_secs, max_factor: float = STRETCH_MAX_FACTOR,
                      tol: float = STRETCH_TOLERANCE) -> tuple:
    """t493u: 视频比讲话短 → (速度 s, 放慢倍数 factor, 警告)。输出时长 = 视频 / s = 视频 × factor。
    相差 ≤ tol 或视频更长 → (1.0, 1.0, "")（更长的不加速，照旧）。超过 max_factor 按 max_factor 并警告。"""
    try:
        v = float(video_secs or 0)
        t = float(target_secs or 0)
    except (TypeError, ValueError):
        return 1.0, 1.0, ""
    if v <= 0 or t <= 0 or t <= v + tol:
        return 1.0, 1.0, ""
    factor = t / v
    warn = ""
    if factor > max_factor + 1e-9:
        warn = (f"⚠️ 讲话 {t:.2f} 秒是视频 {v:.2f} 秒的 {factor:.2f} 倍，超过最多放慢 {max_factor:g} 倍；"
                f"只放慢到 {max_factor:g} 倍（约 {v * max_factor:.2f} 秒）")
        factor = float(max_factor)
    return round(1.0 / factor, 4), factor, warn


def recorded_stretch_target(scene, path: str) -> float:
    """t493u: 这一场提交时记下的讲话秒数（Grok / Gemini 固定长度且讲话更长才有），只认这个文件（规则同语速档）。
    MiniMax、没有讲话、或已经按「自动」说快的 → 0。"""
    rec = scene.get("video_speech_speed") if isinstance(scene, dict) else None
    if not isinstance(rec, dict) or recorded_speech_speed(scene, path) is None:
        return 0.0
    if recorded_no_speech(scene, path):
        return 0.0
    if "minimax" in str(rec.get("backend") or "").lower():
        return 0.0
    try:
        t = float(rec.get(STRETCH_TARGET_KEY) or 0)
    except (TypeError, ValueError):
        return 0.0
    return t if t > 0 else 0.0


def fit_playback_speed(video_secs, target_secs, max_factor: float = STRETCH_MAX_FACTOR,
                       tol: float = STRETCH_TOLERANCE) -> tuple:
    """表演故事 · 一次：把这一段视频缩放到音频那么长。视频短就放慢，视频长就加快，最多 2 倍。"""
    try:
        v = float(video_secs or 0)
        t = float(target_secs or 0)
    except (TypeError, ValueError):
        return 1.0, ""
    if v <= 0 or t <= 0 or abs(t - v) <= tol:
        return 1.0, ""
    factor = t / v
    warn = ""
    if factor > max_factor + 1e-9:
        warn = f"只放到 {max_factor:g} 倍（约 {v * max_factor:.2f} 秒）"
        factor = float(max_factor)
    elif factor < (1.0 / max_factor) - 1e-9:
        warn = f"只快到 {max_factor:g} 倍（约 {v / max_factor:.2f} 秒）"
        factor = 1.0 / float(max_factor)
    speed = round(1.0 / factor, 4)
    note = f"缩放到音频 {t:.2f} 秒（视频 {v:.2f} 秒，速度 {speed:g}）"
    return speed, note + (f"；{warn}" if warn else "")


def recorded_fit_target(scene, path: str) -> float:
    """表演故事 · 一次记下的音频秒数。MiniMax 也认。没有 fit_audio 就返回 0。"""
    rec = scene.get("video_speech_speed") if isinstance(scene, dict) else None
    if not isinstance(rec, dict) or not rec.get("fit_audio"):
        return 0.0
    if recorded_speech_speed(scene, path) is None:
        return 0.0
    try:
        t = float(rec.get(STRETCH_TARGET_KEY) or 0)
    except (TypeError, ValueError):
        return 0.0
    return t if t > 0 else 0.0


def import_speed_for_video(scene, path: str, video_secs) -> tuple:
    """t493u: 导入生成的视频时用的速度（输出 = 区间 / 速度）和说明。
    表演故事 · 一次（fit_audio）→ 缩放到记下的音频长度，短了放慢、长了加快。
    没有讲话 → 1.0（照旧配声对齐本场音频）；「自动」记了语速档 < 1 → 用它（照旧）；
    Grok / Gemini 固定长度记了讲话秒数且视频更短 → 放慢拉到讲话长度（最多 2 倍）；其余 1.0。"""
    if not isinstance(scene, dict) or not path:
        return 1.0, ""
    fit = recorded_fit_target(scene, path)
    if fit:
        return fit_playback_speed(video_secs, fit)
    if recorded_no_speech(scene, path):
        return 1.0, ""
    s = recorded_speech_speed(scene, path)
    if s is None:
        return 1.0, ""
    if s < 0.999:
        return s, f"生成时说快了，按语速档 {s:g} 放慢"
    target = recorded_stretch_target(scene, path)
    if not target:
        return 1.0, ""
    speed, factor, warn = stretch_speed_for(video_secs, target)
    if speed >= 0.9999:
        return 1.0, f"视频 {float(video_secs or 0):.2f} 秒不短于讲话 {target:.2f} 秒，不变速"
    note = (f"固定长度视频 {float(video_secs):.2f} 秒 < 讲话 {target:.2f} 秒：放慢 ×{factor:.3f}"
            f"（速度 {speed:g}，约 {float(video_secs) * factor:.2f} 秒）")
    return speed, note + (f"；{warn}" if warn else "")


def recorded_speech_speed(scene, path: str):
    """t151u: 这一场记下的语速档（scene["video_speech_speed"]）是否适用于这个视频文件。
    记了文件名就只认这个文件；否则只认提交之后才生成的文件（修改时间 ≥ 提交时间）。不适用返回 None。"""
    import os as _os

    rec = scene.get("video_speech_speed") if isinstance(scene, dict) else None
    if not isinstance(rec, dict) or not path:
        return None
    try:
        s = float(rec.get("speed"))
        at = float(rec.get("at") or 0)
    except (TypeError, ValueError):
        return None
    if not (0.5 <= s <= 1.0):  # t169u: 准确比例（不一定在 0.05 档上）
        return None
    fn = str(rec.get("file") or "")
    if fn:
        return s if _os.path.basename(fn).lower() == _os.path.basename(str(path)).lower() else None
    try:
        if at and _os.path.getmtime(path) < at - 2:
            return None
    except OSError:
        return None
    return s

# t419u: 生成时没有讲话（勾了「讲话当故事内容」，或「讲话」没勾且场景音频不加）记在 video_speech_speed["no_speech"]。
# t420u: 导入这个文件时声音一律用本场原来的音频（配声），视频自带的声音（音效）不用；
# 固定 6 / 9 / 12 秒的视频按「配声」变速对齐到本场音频长度（同手动导入默认），本场音频和时间轴不变。
NO_SPEECH_RECORD_KEY = "no_speech"


def video_dub_scene_audio(kind: str, has_audio: bool) -> bool:
    """只有说话动作留下新视频自己的声音。其余类型在这一场原来有音频时，导入丢掉新视频的声音，接上原来的音频，并把画面伸缩到这段音频的长度。"""
    if not has_audio:
        return False
    return normalize_video_kind(kind) != "speak"


def import_should_dub(scene) -> bool:
    """自动导入：说话动作留下新视频的声音。其余类型用这一场原来的音频换掉它，画面伸缩到这段音频的长度。

    表演故事分节即使没把标记写上，只要这场是分出来的一节、而且还有原来的音频，也换。"""
    import os as _os

    if not isinstance(scene, dict):
        return False
    audio = str(scene.get("clip_audio") or "")
    has_audio = bool(audio and _os.path.isfile(audio))
    rec = scene.get("video_speech_speed")
    kind = str(rec.get("video_kind") or "") if isinstance(rec, dict) else ""
    if kind == "speak":
        return False
    if isinstance(rec, dict) and (rec.get("ltx25") or rec.get("longcat") or rec.get("infinitetalk")):
        return False
    if isinstance(rec, dict) and rec.get(NO_SPEECH_RECORD_KEY):
        return True
    if kind and video_dub_scene_audio(kind, has_audio):
        return True
    try:
        parts = int(scene.get("story_parts") or 0)
        part = int(scene.get("story_part") or 0)
    except (TypeError, ValueError):
        return False
    return parts >= 2 and 1 <= part <= parts and has_audio


def video_no_speech_mode(story_on: bool, speaking: bool, audio_mode: str = "none") -> bool:
    """t419u: 提交时这一场是不是「没有讲话」：讲话当故事内容，或讲话没勾且场景音频不作为说话 / 唱歌送去。"""
    if story_on:
        return True
    return (not speaking) and str(audio_mode or "none") == "none"


def recorded_no_speech(scene, path: str) -> bool:
    """t419u: 这一场提交时记下的「没有讲话」是否适用于这个视频文件（认文件的规则同 recorded_speech_speed）。"""
    import os as _os

    rec = scene.get("video_speech_speed") if isinstance(scene, dict) else None
    if not isinstance(rec, dict) or not path or not rec.get(NO_SPEECH_RECORD_KEY):
        return False
    fn = str(rec.get("file") or "")
    if fn:
        return _os.path.basename(fn).lower() == _os.path.basename(str(path)).lower()
    try:
        at = float(rec.get("at") or 0)
    except (TypeError, ValueError):
        at = 0.0
    try:
        if at and _os.path.getmtime(path) < at - 2:
            return False
    except OSError:
        return False
    return True


VIDEO_PROMPT_LOG_KEEP = 5


def record_video_prompt_log(scene: dict, pre: str, post: str, backend: str = "", why: str = "") -> None:
    """t156u: 记下这一场提交的提示词：Strata 前 / 后（最近 VIDEO_PROMPT_LOG_KEEP 次）。"""
    import time as _t

    if not isinstance(scene, dict):
        return
    log = scene.get("video_prompt_log")
    log = log if isinstance(log, list) else []
    log.append({"at": round(_t.time(), 1), "time": _t.strftime("%Y-%m-%d %H:%M:%S"), "backend": backend,
                "strata": (post or "") != (pre or ""), "why": why, "pre_strata": pre or "", "sent": post or ""})
    scene["video_prompt_log"] = log[-VIDEO_PROMPT_LOG_KEEP:]


def attach_video_prompt_file(scene: dict, path: str) -> None:
    """t156u: 视频回来：最近一条没有文件的记录记下文件名，和 ComfyUI 的 prompt_id（读 <视频>.h3.json，有就用）。"""
    import json as _j
    import os as _o

    log = scene.get("video_prompt_log") if isinstance(scene, dict) else None
    if not isinstance(log, list) or not path:
        return
    ent = next((e for e in reversed(log) if isinstance(e, dict) and not e.get("file")), None)
    if ent is None:
        return
    ent["file"] = _o.path.basename(path)
    try:
        with open(str(path) + ".h3.json", encoding="utf-8") as f:
            side = _j.load(f)
        for k in ("prompt_id", "seed", "images", "seconds"):
            if k in side:
                ent[k] = side[k]
    except Exception:  # noqa: BLE001
        pass


def build_cast_fix_prompt(scene: dict, actor_rows: list, visual_style: str = "", fyi: str = "", text: str = "keep") -> str:
    """t197u: 图片修改 · 补全/修正人物。图 1 = 当前场景图，后面是每位人物的肖像图（actor_rows 的 image_no）。
    按场景描述（visual）和讲话（speaking，<N> → actor 里第 N 个人，t280 按位置对，讲员也算一位）检查图里的人：缺的补上，错的按肖像和描述改正；
    构图、背景、光线、画风、比例不动，不加多余的人。"""
    import re

    sc = scene if isinstance(scene, dict) else {}
    visual = str(sc.get("visual") or "").strip()
    speaking = str(sc.get("speak_action") or "").strip()
    rows = [dict(r, name=str(r.get("name") or "").split("/")[-1].strip() or r.get("name")) for r in (actor_rows or []) if isinstance(r, dict)]
    from utility import actor_format as _actor_format  # t281: 新写法称呼 + 位置（不写 人物N）

    full = [r for r in (actor_rows or []) if isinstance(r, dict)]
    # t280: <N> = 第 N 个出场的人（rows 就是按 actor 顺序、不出现的已去掉），讲员也占一个位置
    by_no = {str(i): r for i, r in enumerate(rows, 1)}

    def _who(n: str) -> str:
        r = by_no.get(n)
        return _actor_format.ref_who(full[int(n) - 1], pos=int(n)) if r else f"person {n}"

    speak = re.sub(r"<(\d+)>\s*", lambda m: "\n" + _who(m.group(1)) + ": ", speaking).strip()
    cast = [f"- {_actor_format.ref_who(full[i - 1], pos=i)}: reference portrait is Image {r.get('image_no')}"
            for i, r in enumerate(rows, 1)]
    n = len(rows)
    parts = [
        "TASK: Fix the characters in Image 1 (the current scene image). Edit Image 1; do not draw a new picture.",
        "Image 1 = the scene image to correct. The other images are character reference portraits:\n" + "\n".join(cast),
        f"The scene must contain exactly these {n} character(s), no more and no fewer:\n"
        + "\n".join(f"- {_actor_format.ref_who(full[i - 1], pos=i)}" for i, _r in enumerate(rows, 1)),
    ]
    if visual:
        parts.append("SCENE DESCRIPTION (what happens, who is where, actions and interaction):\n" + visual)
    if speak:
        parts.append("SPOKEN LINES (heard, never drawn; only to understand who talks and the mood):\n" + speak)
    parts.append(
        "CHECK Image 1 against the scene description and the spoken lines, then:\n"
        "1. If a character is missing, add them into the scene, matching their reference portrait (face, age, hair, "
        "build, clothing) and the action / position / interaction given in the description.\n"
        "2. If a character is wrong (wrong identity or face, wrong clothing, wrong pose, wrong action or interaction), "
        "correct them to match their reference portrait and the description.\n"
        "3. Characters that are already correct stay as they are.\n"
        "4. Keep the composition, camera angle, background, props, lighting, color and art style of Image 1, "
        + ("including any words already drawn in it. " if text == "keep" else
           "except speech bubbles, balloons, caption boxes and any text, which are not part of the scene. ") +
        "Added or corrected people must have correct, natural proportions and scale relative to the room and to each "
        "other, consistent perspective and lighting, and must blend in seamlessly.\n"
        "5. Do not add any other people (no extra children, passers-by, background figures or reflections of people). "
        + ("Do not add any text, captions or watermarks, except the background keywords described below.\n" if text == "keywords"
           else "Do not add text, captions or watermarks.\n") +
        "6. The reference portraits only define how each character looks; do not copy their backgrounds or framing."
    )
    # t200u: 说明文字选项和别的图片修改路径用同一段规则；对话泡泡一律不画
    if text != "keep":
        parts.append(REMOVE_BUBBLES_EN + "\n" + REMOVE_BUBBLES_ZH)
    parts.append("TEXT IN THE PICTURE (说明文字):\n" + flow_caption_rule(text or "keep"))
    parts.append(NO_BUBBLE_EN + "\n" + NO_BUBBLE_ZH)
    if visual_style:
        parts.append(f"Art style: keep the style of Image 1 ({visual_style}).")
    if fyi:
        parts.insert(0, "IMPORTANT NOTE FROM THE USER: " + fyi)
    parts.insert(0, image_art_style_lock_rule(visual_style, "Image 1"))  # t373u: 第一条 = 项目画风
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# t356u: ComfyUI 图片编辑（MOSS-Image-Edit / QN = Qwen-Image-Edit）专用的一套提示词。
# Grok / Gemini 的提示词（上面那些 build_*）一个字都不改；只有后端是 MOSS / QN 时才用这里的。
# 扩散编辑模型：正面写短句、具体（留什么、改什么），不放长篇规则、JSON、聊天式的说明；
# 「不要 …」尽量放进反向提示词（Grok 没有反向提示词，所以这一套单独写）。
# 图片的叫法跟各自工作流的样例：MOSS 用 image 1 / image 2，Qwen 用 Picture 1 / Picture 2。
# ---------------------------------------------------------------------------
COMFY_EDIT_BACKENDS = ("moss", "qn")
COMFY_MAX_REFS = {"moss": 3, "qn": 2}  # 底图之外最多几张参考图（与 sd_image_processor 的工作流槽位一致）

COMFY_BASE_NEGATIVE = (
    "worst quality, low quality, blurry, jpeg artifacts, watermark, signature, logo, "
    "deformed face, distorted face, bad anatomy, extra fingers, extra limbs, mutated hands, nsfw"
)
COMFY_TEXT_NEGATIVE = "text, letters, words, caption, subtitles, title, labels, speech bubble"
COMFY_COVER_STEP_NEGATIVE = (
    COMFY_BASE_NEGATIVE + ", multi-panel, collage, split screen, diptych, triptych, comic strip, storyboard, "
    "grid layout, panel borders, frame border, picture-in-picture, infographic, step numbers, arrows, "
    "several scenes, repeated people, new characters, added props"
)
COMFY_CAST_FIX_NEGATIVE = (
    COMFY_BASE_NEGATIVE + ", extra people, crowd, passer-by, background figures, duplicate person, cloned face, "
    "wrong scale, pasted-on look, mismatched lighting, mismatched art style"
)
COMFY_EDIT_NEGATIVE = COMFY_BASE_NEGATIVE + ", extra people, duplicate person"
COMFY_BUBBLE_NEGATIVE = "speech bubble, caption box, subtitles"


# 2026-12-08: 图片修改的 ComfyUI 后端改成 Qwen 2511 / SeedVR2 / Qwen + SeedVR2，提示词都按 Qwen 的写法
# （SeedVR2 不看提示词；Qwen + SeedVR2 的提示词只给 Qwen 那一步）。
COMFY_QWEN_STYLE_BACKENDS = ("seedvr2", "qn_seedvr2")


def comfy_backend(backend: str) -> str:
    """'moss' / 'qn'；seedvr2 / qn_seedvr2 按 'qn' 写提示词；别的（grok / gemini / 空）返回 ""。"""
    b = str(backend or "").strip().lower()
    if b in COMFY_QWEN_STYLE_BACKENDS:
        return "qn"
    return b if b in COMFY_EDIT_BACKENDS else ""


def comfy_image_ref(backend: str, n: int) -> str:
    """第 n 张输入图的叫法：MOSS = image n，QN = Picture n。"""
    return f"Picture {int(n)}" if comfy_backend(backend) == "qn" else f"image {int(n)}"


def comfy_canvas_size(video_size: str = "") -> tuple:
    """项目尺寸 → ComfyUI 输出画布（约 1MP、16 的倍数）：横屏 1360x768，竖屏 768x1360；读不到返回 ()。"""
    try:
        w, h = (int(v) for v in str(video_size or "").lower().split("x", 1))
    except (TypeError, ValueError):
        return ()
    if w <= 0 or h <= 0:
        return ()
    return (1360, 768) if w >= h else (768, 1360)


def _comfy_frame_words(size) -> str:
    if size and len(size) == 2:
        return "wide 16:9 landscape" if size[0] >= size[1] else "tall 9:16 portrait"
    return "full"


def _comfy_negative(*parts: str) -> str:
    seen, out = set(), []
    for p in parts:
        for t in str(p or "").split(","):
            t = t.strip()
            if t and t.lower() not in seen:
                seen.add(t.lower())
                out.append(t)
    return ", ".join(out)


def _comfy_short(text: str, limit: int = 360) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= limit else t[:limit].rsplit(" ", 1)[0].rstrip(",;，；、") + " …"


def _ordinal(k: int) -> str:
    k = int(k)
    if 10 <= k % 100 <= 20:
        suf = "th"
    else:
        suf = {1: "st", 2: "nd", 3: "rd"}.get(k % 10, "th")
    return f"{k}{suf}"


def _comfy_text_line(text: str, subject: str = "the picture") -> tuple:
    """说明文字 → (正面一句, 反向补充)。"""
    if text == "keep":
        return (f"Write {subject}'s short title once, as a single caption line at the bottom; no other text.",
                "duplicate title, repeated text")
    if text == "keywords":
        return ("Remove the title and caption text; show two or three of its key words naturally inside the scene, "
                "for example carved, painted or written on a wall, sign or surface.", COMFY_BUBBLE_NEGATIVE)
    if text == "express":
        return ("No writing anywhere; the people, action and setting tell the moment.", COMFY_TEXT_NEGATIVE)
    return ("Remove all writing: no title, no caption, no labels.", COMFY_TEXT_NEGATIVE)


def _comfy_style_line(keep_style: bool, visual_style: str) -> str:
    vs = (visual_style or "").strip()
    if keep_style or not vs:
        return "Keep the original art style."
    return f"Redraw everything in this art style: {vs}; the content stays the same."


def _comfy_person(row: dict) -> str:
    """'woman/mature/chinese/封氏' → '封氏 (woman, mature, chinese)'。"""
    raw = str((row or {}).get("name") or "").strip()
    bits = [b.strip() for b in raw.split("/") if b.strip()]
    if not bits:
        return str((row or {}).get("label") or "person")
    name, desc = bits[-1], ", ".join(bits[:-1])
    ov = str((row or {}).get("override") or "").strip()
    if ov:
        desc = (desc + ", " if desc else "") + ov
    return f"{name} ({desc})" if desc else name


def build_comfy_cover_step_prompt(
    step: int,
    *,
    backend: str = "moss",
    layout: str = "",
    count: int = 0,
    cropped: bool = False,
    caption: str = "keep",
    keep_style: bool = True,
    visual_style: str = "",
    scene_caption: str = "",
    scene_visual: str = "",
    fyi: str = "",
    size=(),
) -> tuple:
    """图片修改 · 从封面提取第 N 步（MOSS / QN）。返回 (正面, 反向)。

    ``cropped``：底图已经是裁出来的第 N 格（``utility.cover_panels``），模型只要把这一格补成一整幅画。
    没裁时按 ``layout`` 说位置：columns = 左右并排（从左数第 N 格），rows = 上下叠放（从上数第 N 格），
    "" = 看不出来（按阅读顺序第 N 格）。``scene_caption`` / ``scene_visual`` 是这一场的标题 / 描述，帮模型认出这一格。
    """
    try:
        k = max(1, int(step))
    except (TypeError, ValueError):
        k = 1
    img1 = comfy_image_ref(backend, 1)
    frame = _comfy_frame_words(size)
    lines = []
    if (fyi or "").strip():
        lines.append(fyi.strip())
    if cropped:
        lines += [
            f"{img1} is one panel cut out of a multi-panel story cover.",
            f"Expand {img1} outward into one {frame} picture that fills the whole frame: the panel stays in the "
            "middle, unchanged; the new areas around it continue the same place, with the same kind of background.",
            "Keep the same people, faces, hair, clothing, poses, action, setting, lighting and colors.",
            "The panel's main person stays the one main character, in the center; everyone else stays a quiet "
            "background figure exactly as in the panel.",
        ]
    else:
        n = int(count or 0)
        of_n = f" of {n}" if n else ""
        if layout == "columns":
            where = (f"{img1} is a story cover with {n or 'several'} panels side by side, read from left to right. "
                     f"Take only the {_ordinal(k)} panel from the left (panel {k}{of_n}).")
        elif layout == "rows":
            where = (f"{img1} is a story cover with {n or 'several'} panels stacked from top to bottom. "
                     f"Take only the {_ordinal(k)} panel from the top (panel {k}{of_n}).")
        else:
            where = (f"{img1} is a story cover made of several numbered panels. "
                     f"Take only panel {k}, counting in reading order (left to right, then top to bottom).")
        lines += [
            where,
            f"Turn that one panel into a single complete {frame} scene that fills the whole frame, "
            "continuing its place naturally to the edges.",
            "Keep that panel's people, faces, clothing, poses, action, setting and lighting.",
            "Leave out the other panels, the cover title, step numbers, arrows and borders.",
        ]
    hint = "; ".join(x for x in (
        f"title \"{_comfy_short(scene_caption, 80)}\"" if (scene_caption or "").strip() else "",
        _comfy_short(scene_visual, 240) if (scene_visual or "").strip() else "",
    ) if x)
    if hint:
        lines.append(f"This panel shows: {hint}.")
    text_pos, text_neg = _comfy_text_line(caption, "the panel")
    lines.append(text_pos)
    lines.append(_comfy_style_line(keep_style, visual_style))
    vs = (visual_style or "").strip()
    lines.insert(0, image_art_style_lock_rule(vs, img1, restyle=not (keep_style or not vs), zh=False))  # t373u
    return "\n".join(lines), _comfy_negative(COMFY_COVER_STEP_NEGATIVE, text_neg, comfy_style_negative(vs))


def comfy_cast_rows(actor_rows: list, backend: str, has_base: bool = True) -> tuple:
    """补全/修正人物：只留工作流放得下的参考图（MOSS 3 / QN 2），重新编号。

    有底图时底图是第 1 张，肖像从第 2 张起。没有底图（新生成）时肖像从第 1 张起。
    返回 (rows, image_paths)。放不下的 image="" / image_no=0（只用文字描述）。
    """
    cap = COMFY_MAX_REFS.get(comfy_backend(backend), 2)
    first = 2 if has_base else 1
    out, paths = [], []
    for r in actor_rows or []:
        if not isinstance(r, dict):
            continue
        row = dict(r)
        img = row.get("image") or ""
        if img and img in paths:
            row["image_no"] = paths.index(img) + first
        elif img and len(paths) < cap:
            paths.append(img)
            row["image_no"] = len(paths) + first - 1
        else:
            row["image"], row["image_no"] = "", 0
        out.append(row)
    return out, paths


def _comfy_cast_lines(rows: list, backend: str) -> list:
    lines = []
    for r in rows:
        who = _comfy_person(r)
        if r.get("image_no"):
            lines.append(f"{comfy_image_ref(backend, r['image_no'])} shows {who}: that person in "
                         f"{comfy_image_ref(backend, 1)} gets this face, hair and clothing.")
        else:
            lines.append(f"{who} has no reference picture; draw them from that description.")
    return lines


def build_comfy_cast_fix_prompt(scene: dict, actor_rows: list, *, backend: str = "moss", visual_style: str = "",
                                fyi: str = "", text: str = "keep") -> tuple:
    """图片修改 · 补全/修正人物（MOSS / QN）。``actor_rows`` 先过 ``comfy_cast_rows``。返回 (正面, 反向)。"""
    sc = scene if isinstance(scene, dict) else {}
    rows = [r for r in (actor_rows or []) if isinstance(r, dict)]
    img1 = comfy_image_ref(backend, 1)
    names = ", ".join(_comfy_person(r) for r in rows) or "the people already there"
    lines = []
    if (fyi or "").strip():
        lines.append(fyi.strip())
    lines += [
        f"Edit {img1}: fix the people so the scene has exactly {len(rows) or 'the same'} "
        f"{'person' if len(rows) == 1 else 'people'}: {names}.",
    ]
    lines += _comfy_cast_lines(rows, backend)
    visual = _comfy_short(sc.get("visual") or "", 360)
    if visual:
        lines.append(f"If someone is missing, add them where the scene needs them: {visual}")
    else:
        lines.append("If someone is missing, add them naturally into the scene.")
    lines.append("People who already look right stay unchanged. Everyone has natural size and perspective for the scene.")
    lines.append(f"Keep the composition, camera angle, background, props, lighting and art style of {img1}"
                 + (f" ({visual_style.strip()})." if (visual_style or "").strip() else "."))
    if text == "keep":
        lines.append(f"Keep any words already drawn in {img1}.")
        neg = _comfy_negative(COMFY_CAST_FIX_NEGATIVE, COMFY_BUBBLE_NEGATIVE)
    else:
        lines.append(_comfy_text_line(text)[0])
        neg = _comfy_negative(COMFY_CAST_FIX_NEGATIVE, _comfy_text_line(text)[1] or COMFY_BUBBLE_NEGATIVE)
    lines.insert(0, image_art_style_lock_rule(visual_style, img1, zh=False))  # t373u: 第一条 = 项目画风
    return "\n".join(lines), _comfy_negative(neg, comfy_style_negative(visual_style))


def _picture_actor_lines(actor_rows: list, backend: str, *, fresh: bool = False) -> list:
    """勾了人物时：按衣服、头发、长相认人。改图时把缺的人补进原图；新生成时按名单把人画进新图。"""
    if fresh:
        lines = [
            "ACTOR: these are the people who belong in the new picture. Match each person by the clothes, "
            "hair and features in the parentheses, never by an action. An attached image is that person's "
            "portrait and is used only for the face, hair and clothes. A person with no portrait is drawn from the text.",
        ]
    else:
        lines = [
            "ACTOR: this list is not everyone in the picture. Count the people already in the base picture "
            "and keep about that many. People already there who are not listed stay; do not delete them. "
            "Match a listed person onto someone already in the picture by importance: the first listed person "
            "is the most important person in the picture, the second listed person is the second most important, "
            "and so on. Match them by the clothes, hair and features in the parentheses, never by an action. "
            "If a listed person is missing from the picture, add them at the opening moment.",
        ]
    rows = [row for row in actor_rows if row.get("role") != "host" or row.get("image_no")]
    host = any(row.get("role") == "host" for row in rows)
    if host:
        lines.append("Include the listed on-screen host using their portrait. Keep the host separate from the story roles.")
    else:
        lines.append("Keep any narration off-screen. Do not add or show a host without a portrait.")
    if not rows:
        lines.append("No actor list was supplied. Do not invent a new person.")
        return lines
    for row in rows:
        parts = str(row.get("name") or "").split("/")
        person = _comfy_person(row)
        if len(parts) == 3:
            role = "host" if row.get("role") == "host" else f"person {row.get('pos') or ''}".strip()
            person = f"the {role} ({', '.join(parts)})"
        look = _comfy_short(row.get("look"), 220)
        if look:
            lines.append(f"{person} in this scene: {look}.")
        number = row.get("image_no")
        if number:
            ref = comfy_image_ref(backend, number) if backend else f"Image {number}"
            if fresh:
                lines.append(f"{ref} is the portrait of {person}, not a scene to edit. In the new picture, match "
                             "their face, hair and clothing. Do not copy the portrait's background, lighting or art style.")
            else:
                lines.append(f"{ref} is the portrait of {person}, one person already in the picture, "
                             "matched by the importance order above. Match their face, hair and clothing, "
                             "using the project style and the lighting of the base picture. "
                             "Do not remove the other people.")
        elif fresh:
            lines.append(f"{person} has no portrait attached. Draw them from this description only.")
        else:
            lines.append(f"Use the scene for this person: {person}.")
    return lines


def _picture_scene_field_lines(scene, actor_rows, base, backend, fields, background: str, *, fresh: bool = False) -> list:
    """勾了的本场内容才改画。这张静图是这一场的开始，不是结束。fresh：没有场景图，按文字新生成。"""
    use_visual, use_speak, use_actor = fields
    if fresh:
        lines = [
            "NEW PICTURE: no scene image is attached. Generate one new still from the text below. "
            "This still is the first moment of the scene, before any described change finishes. Do not paint the ending state.",
        ]
        if not (use_visual or use_speak or use_actor):
            lines.append("No scene text was selected. Generate a simple still in the project style and do not invent a story.")
        if use_visual:
            visual = _comfy_short(scene.get("visual"), 420)
            lines.append(
                "VISUAL: build the place from this description. If it describes a camera move, a change of light, "
                "or a change from one place to another, paint the START: the first camera position, the first light, "
                "the first place. Do not paint where the shot ends."
                + (f" {visual}" if visual else " No visual text was supplied.")
            )
        if use_speak:
            speech = _comfy_short(scene.get("speak_action"), 420)
            lines.append(
                "SPEAK_ACTION: this is how the moment develops. Text with no parentheses is speech. "
                "Text inside parentheses is an action or expression and is not written on the image. "
                "Paint the beginning of that development, not the last beat."
                + (f" {speech}" if speech else " No speak_action was supplied.")
            )
        if use_actor:
            lines.extend(_picture_actor_lines(actor_rows, backend, fresh=True))
        if background:
            lines.append(background)
        lines.append("Do not draw speech bubbles.")
        return lines
    if not (use_visual or use_speak or use_actor):
        return [
            f"Keep the original content of {base}: the same people, identities, poses, action and objects. "
            "Only change the rendering style and atmosphere, plus any explicit FYI or text edit.",
        ]
    lines = [
        "OPENING FRAME: this still is the first moment of the scene, before the described change finishes. "
        "Do not paint the ending state.",
    ]
    held = []
    if not use_visual:
        held.append("do not change the place, the light, or the camera")
    if not use_speak:
        held.append("do not move people or change their pose because of the dialogue")
    if not use_actor:
        held.append("do not add or remove people")
    if held:
        lines.append("Leave untouched: " + "; ".join(held) + ".")
    if use_visual:
        visual = _comfy_short(scene.get("visual"), 420)
        lines.append(
            "VISUAL: adjust the place from this description. If it describes a camera move, a change of light, "
            "or a change from one place to another, paint the START: the first camera position, the first light, "
            "the first place. Do not paint where the shot ends."
            + (f" {visual}" if visual else " No visual text was supplied, so keep the place in the picture.")
        )
    if use_speak:
        speech = _comfy_short(scene.get("speak_action"), 420)
        lines.append(
            "SPEAK_ACTION: this is how the moment develops. Text with no parentheses is speech. "
            "Text inside parentheses is an action or expression and is not written on the image. "
            "Paint the beginning of that development, not the last beat. If a later turn raises a hand, "
            "the opening picture still has the hand down. If a person is fully in the frame only after they "
            "come in, place them farther back or just entering."
            + (f" {speech}" if speech else " No speak_action was supplied, so do not invent a new pose.")
        )
    if use_actor:
        lines.extend(_picture_actor_lines(actor_rows, backend))
    if background:
        lines.append(background)
    lines.append("Do not draw speech bubbles.")
    return lines


_PICTURE_MOVE = {
    "far": "Move the protagonist farther from the camera, deeper into the scene and smaller in the frame. Same person, same place. Do not remove them.",
    "near": "Move the protagonist closer to the camera, larger in the frame, at the near end of the scene. Same person, same place.",
    "left": "Move the protagonist to the left side of the frame. Same person, same place.",
    "right": "Move the protagonist to the right side of the frame. Same person, same place.",
    "out": "Move the protagonist completely out of the frame. Keep the place, the other people and the objects. Do not leave a hole, a blur or a ghost where they stood.",
}
_PICTURE_LIGHT = {
    "day": "Change only the light to bright daytime.",
    "night": "Change only the light to night, with the lights that belong in this place.",
    "dusk": "Change only the light to dusk, early evening.",
    "dawn": "Change only the light to dawn, early morning.",
}
_PICTURE_CAMERA = {
    "cam_left": "Reframe this still onto the left side of the scene. A new composition, not a camera move.",
    "cam_right": "Reframe this still onto the right side of the scene. A new composition, not a camera move.",
    "cam_top": "Reframe this still onto the upper part of the scene. A new composition, not a camera move.",
    "wide": "Reframe this still as a wide shot: more of the place is visible and people are smaller. Not a zoom.",
    "close": "Reframe this still as a close-up of the protagonist, face and shoulders. Not a zoom.",
}


def picture_adjust_line(content: str = "", light: str = "", camera: str = "", *, fresh: bool = False) -> str:
    """图片修改里选定的主人公位置、光线、镜头。空字符串表示这次不改这项。"""
    bits = []
    if content in _PICTURE_MOVE:
        bits.append(_PICTURE_MOVE[content])
    if light in _PICTURE_LIGHT:
        bits.append(_PICTURE_LIGHT[light] + " Same place and people.")
    if camera in _PICTURE_CAMERA:
        bits.append(_PICTURE_CAMERA[camera])
    if not bits:
        return ""
    if fresh:
        return "IN THE NEW PICTURE: " + " ".join(bits)
    return "EDIT THIS STILL: " + " ".join(bits) + " Change only what this sentence names."


def build_picture_content_edit_prompt(
    scene: dict, actor_rows: list, *, content_mode: str, visual_style: str,
    scene_style: str = "", text: str = "keep", backend: str = "", fyi: str = "",
    background: str = "",
    use_visual: bool | None = None, use_speak_action: bool | None = None, use_actor: bool | None = None,
    light: str = "", camera: str = "", fresh: bool = False,
) -> tuple[str, str]:
    """Still-image content and cast rules shared by web and ComfyUI edits.

    ``fresh``：没有场景图。按本场内容新生成一张图；附带的图只是人物肖像。
    """
    base = "the new picture" if fresh else (comfy_image_ref(backend, 1) if backend else "Image 1")
    edit = picture_adjust_line(content_mode, light, camera, fresh=fresh)
    if fresh:
        lines = [
            image_art_style_lock_rule(visual_style, base, generate=True, zh=not backend),
            scene_style_line(scene_style),
            "There is no scene image to edit. Generate one new picture from the scene text. "
            "Any attached image is a character portrait, used only for that person's face, hair and clothes.",
        ]
    else:
        hold = ("Keep everything in the picture except the change named below." if edit else
                "Keep the framing, camera angle, setting, props and spatial arrangement.")
        lines = [
            image_art_style_lock_rule(visual_style, base, restyle=True, zh=False),
            scene_style_line(scene_style),
            f"Redraw {base} in the project visual style. {hold} Other attached images are identity references only.",
        ]
    realistic = is_realistic_style(visual_style)
    if realistic:
        lines.append(
            "The final image must be a full-color photorealistic scene with three-dimensional depth, "
            "natural material colors and photographic detail. When the source is a drawing or printed page, "
            "use the depicted scene as a layout guide and rebuild it as a real place. "
            "Keep every person shown in that layout, including people who have no portrait. "
            "Fill the frame with the scene; "
            "omit paper texture, page margins and pencil or ink strokes. Do not simply lighten or tint the drawing."
        )
    if fyi:
        lines.insert(0, fyi)
    scene_fields = None
    if use_visual is not None or use_speak_action is not None or use_actor is not None:
        scene_fields = (bool(use_visual), bool(use_speak_action), bool(use_actor))
    if scene_fields is not None:
        lines.extend(_picture_scene_field_lines(
            scene, actor_rows, base, backend, scene_fields, background, fresh=fresh,
        ))
    elif content_mode == "keep" or content_mode in _PICTURE_MOVE:
        if edit:
            lines.append(f"Keep the original content of {base} except for the change named below.")
        else:
            lines.append(f"Keep the original content of {base}: the same people, identities, poses, action and objects. "
                         "Only change the rendering style and atmosphere, plus any explicit FYI or text edit.")
    else:
        mode = normalize_story_style(content_mode) or scene_story_style(scene)
        directions = {
            "story": "Story still: keep the place from the scene. People act only as speak_action says: "
                     "words are speech, parentheses are expression or movement. Match each person by the "
                     "clothes and features in the actor note, so the right face does the lip-sync.",
        }
        lines.append(directions.get(mode) or directions["story"])
        rows = [row for row in actor_rows if row.get("role") != "host" or row.get("image_no")]
        host = any(row.get("role") == "host" for row in rows)
        if host:
            lines.append("Include the listed on-screen host using their portrait. Keep the host separate from the story roles.")
        else:
            lines.append("Keep any narration off-screen. Do not add or show a host without a portrait.")
        if rows:
            lines.append("Add a listed person when missing or correct their identity when wrong. "
                         "Keep people who already match in their original positions. "
                         "People already in the picture who are not listed stay. Do not delete them.")
            for row in rows:
                parts = str(row.get("name") or "").split("/")
                person = _comfy_person(row)
                if len(parts) == 3:
                    role = "host" if row.get("role") == "host" else f"person {row.get('pos') or ''}".strip()
                    person = f"the {role} ({', '.join(parts)})"
                look = _comfy_short(row.get("look"), 220)
                if look:
                    lines.append(f"{person} in this scene: {look}.")
                number = row.get("image_no")
                if number:
                    ref = comfy_image_ref(backend, number) if backend else f"Image {number}"
                    lines.append(f"{ref} is the portrait of {person}. Match their face, hair and clothing, "
                                 "using the project style and the lighting of the base picture.")
                else:
                    lines.append(f"Use scene context for this person: {person}.")
        else:
            lines.append("Keep the people already in the base picture. Do not invent new people.")
        visual = _comfy_short(scene.get("visual") or scene.get("story_content") or scene.get("caption"), 420)
        speech = _comfy_short(scene.get("speak_action"), 420)
        if visual:
            lines.append(f"Scene visual context: {visual}")
        if speech:
            lines.append(f"Dialogue context for gestures and reactions only. Never render it as text: {speech}")
        if background:
            lines.append(background)
        lines.append("Do not draw speech bubbles.")
    if edit:
        lines.append(edit)
    if fresh and text == "keep":
        text_pos, text_neg = (
            "Do not add captions, subtitles or speech lettering. Only draw writing when the scene description "
            "already includes it as part of the place.",
            "captions, subtitles, speech lettering",
        )
    else:
        text_pos, text_neg = _comfy_text_line(text) if text != "keep" else (f"Preserve the existing text in {base}.", "")
    lines.append(text_pos)
    restyle_neg = "pencil sketch, ink outlines, grayscale illustration, paper texture, washed-out colors" if realistic else ""
    return "\n".join(line for line in lines if line), _comfy_negative(
        COMFY_EDIT_NEGATIVE, text_neg, comfy_style_negative(visual_style), restyle_neg,
    )


# ---------------------------------------------------------------------------
# t366u: 图片修改 · 提高分辨率。只提高分辨率 / 清晰度 / 细节；构图、内容、画风一点都不改；比例和原图一样。
# Grok / Gemini 用 build_upscale_prompt（FYI 由对话框照旧加在最前面）；MOSS / QN 用 build_comfy_upscale_prompt（带反向提示）。
# 尺寸由 utility.image_upscale.upscale_target_size 按原图比例算（长边 1920）。
# ---------------------------------------------------------------------------
# t377u: 提高分辨率 / 尾帧增强 = 忠实修复。以前第一条是 ART STYLE LOCK（「项目画风是三维动画……整张图都是三维动画，
# 绝不写实」），反向里还有 photorealistic 一类词：MOSS 把三维卡通味道加重、颜色 / 对比度都变了。
# 现在第一条是 FAITHFUL RESTORE：看上去和原图一模一样（画风和画风强度、颜色、对比度、亮度、饱和度、色调、光线都不变），
# 画风名只是「说明这张图现在是什么样子」，不是要求改画风 / 加强画风；只修损伤、去噪点和压缩痕迹、恢复细节。
# 反向提示两边都罚：更卡通 / 更三维 和 更写实 都算变了；颜色、对比度、亮度、饱和度变化也算。
COMFY_UPSCALE_NEGATIVE = (
    "changed composition, different framing, cropped, zoomed in, zoomed out, shifted camera, new objects, "
    "removed objects, extra people, missing people, altered face, different face, changed expression, changed pose, "
    "changed clothing, text changes, garbled text, misspelled text, new text, "
    "restyled, repainted, different look, different art style, style change, stronger style, more stylized, "
    "exaggerated 3D, more cartoonish, more realistic, more photographic, "
    "color shift, color grading, different colors, oversaturated, desaturated, more vivid colors, "
    "higher contrast, lower contrast, brighter, darker, changed lighting, relit, HDR, glow, "
    "blurry, low resolution, noise, grain, jpeg artifacts, compression artifacts, "
    "oversharpening, sharpening halos, ringing, over-smoothed, plastic look, deformed face, bad anatomy, "
    "extra fingers, extra limbs, worst quality, low quality, "
    # t462u: 原图可能已经走样：走样的脸 / 手 / 身体都罚
    "distorted face, asymmetrical eyes, crossed eyes, melted features, malformed hands, missing fingers, "
    "fused fingers, deformed limbs, twisted body"
)

# t462u: 提高分辨率 / 尾帧增强的目标 = 增强细节 + 修复失真（特别是脸，也包括整个人）；画风保持原图现有的样子
UPSCALE_REPAIR_LINES = (
    "GOAL: enhance fine detail and repair distortion, especially in faces.",
    "The original may already be distorted or deformed: restore every face to a normal, natural human face with "
    "fine facial detail (well-formed eyes, eyebrows, nose, lips and teeth), drawn in the image's existing style.",
    "Also fix any deformed parts of the whole person (hands, fingers, arms, legs, body and limbs) so they look "
    "normal and anatomically correct in the current visual style.",
    "Keep each person's identity, pose and expression; repair only what is distorted, do not redesign anyone.",
)
UPSCALE_REPAIR_ZH = ("目标：增强细节、修复失真，特别是人脸。原图可能已经走样：把脸修成正常、自然的人脸，五官细节清楚；"
                     "人物身上走样的地方（手、手指、胳膊、腿、身体）也按现在的画风修正常。人物身份、姿势、表情都不变。")

UPSCALE_RESTORE_PREFIX = "FAITHFUL RESTORE (rule 1, most important):"


def upscale_restore_rule(style: str = "", pic: str = "the attached image", *, zh: bool = True) -> str:
    """t377u: 提高分辨率 / 尾帧增强的第一条规则（替代 ART STYLE LOCK）。
    t462u: 不再写项目画风（``style`` 只为兼容保留，不用）：原图现在是什么画风就保持什么画风，不改画风；
    构图、内容、颜色都不变。"""
    en_rule = (f"{UPSCALE_RESTORE_PREFIX} keep the existing style of {pic} exactly as it is: whatever art style it "
               "already has, keep that style at the same strength. No restyling. Keep the same composition, the same "
               "content and the same colors (the same contrast, brightness, saturation, tone, lighting and shadows). "
               "Do not make it more cartoonish, more 3D, more realistic, brighter, darker, more colorful or more "
               "contrasty.")
    zh_rule = ("（第一条、最重要：保持原图现有的画风，原来是什么画风就是什么画风，不改画风；构图、内容、颜色"
               "（对比度、亮度、饱和度、色调、光线）都不变。）")
    return en_rule + (" " + zh_rule if zh else "")


def upscale_ratio_words(width, height) -> str:
    """1920x1080 → '16:9 landscape'；1080x1920 → '9:16 portrait'；1920x1440 → '4:3 landscape'。"""
    import math

    w, h = int(width), int(height)
    orient = "landscape" if w > h else ("portrait" if h > w else "square")
    g = math.gcd(w, h) or 1
    a, b = w // g, h // g
    if max(a, b) > 32:  # 比例数字太大（不规整的比例）就直接写宽高
        return f"{w}:{h} {orient}"
    return f"{a}:{b} {orient}"


def build_upscale_prompt(size, style: str = "") -> str:
    """Grok / Gemini · 提高分辨率（也是尾帧增强的 Grok Image）。size = (宽, 高) 目标尺寸（和原图同比例）。
    t377u: 第一条 = FAITHFUL RESTORE。t462u: 不写项目画风（``style`` 只为兼容保留）：保持原图现有画风；
    目标 = 增强细节、修复失真（特别是脸，也修手 / 身体 / 四肢），身份、姿势、表情不变。"""
    w, h = (int(v) for v in size)
    ratio = upscale_ratio_words(w, h)
    return "\n".join([
        upscale_restore_rule("", "the attached image"),
        f"TASK: ENHANCE AND RESTORE. Output the same picture at a higher resolution: exactly {w}x{h} "
        f"pixels ({ratio}, the same aspect ratio as the input image).",
        "Keep the picture the same: the same composition and camera framing (nothing cropped, zoomed, shifted, "
        "extended or rotated); the same people (same number of people) with the same identities, expressions, poses "
        "and clothing; the same objects in the same places; the same background; the same text exactly as written "
        "(same words, letters and position).",
        "Keep the image's existing style exactly as it is: the same art style at the same strength, the same colors "
        "and color palette, the same contrast, brightness, saturation, white balance and tone, the same lighting and "
        "shadows. No color grading, no relighting, no restyling.",
        "Do not add, remove or move anything. No new people, objects, text or details that are not already in the "
        "image.",
        *UPSCALE_REPAIR_LINES,
        "Also remove noise, grain, blur and compression artifacts and recover fine detail (clean edges, hair, fabric "
        "and surface textures). No oversharpening halos.",
        f"Output exactly one image, {w}x{h}.",
        "",
        "任务：增强细节、修复、提高分辨率。保持原图现有的画风，原来是什么画风就是什么画风，不改画风；构图、内容、颜色、"
        "镜头取景、文字都不变，不调色、不重新打光。" + UPSCALE_REPAIR_ZH +
        f"同时去噪点和压缩痕迹。比例和原图一样，输出尺寸 {w}x{h}。",
    ])


def build_comfy_upscale_prompt(size, *, backend: str = "moss", fyi: str = "", style: str = "") -> tuple:
    """MOSS / QN · 提高分辨率（也是尾帧增强）。返回 (正面, 反向)。画布由调用方固定成目标尺寸（16 的倍数），不写比例行。

    t377u: 第一条 = FAITHFUL RESTORE。反向提示用 COMFY_UPSCALE_NEGATIVE（更卡通 / 更写实、颜色 / 对比度 / 亮度变化、
    走样的脸 / 手 / 身体都罚）。t462u: 不写项目画风（``style`` 只为兼容保留）；目标 = 增强细节、修复失真。"""
    w, h = (int(v) for v in size)
    img1 = comfy_image_ref(backend, 1)
    lines = [upscale_restore_rule("", img1, zh=False)]
    if (fyi or "").strip():
        lines.append(fyi.strip())
    lines += [
        f"Restore {img1} as a clean, sharp, high-resolution {w}x{h} version of the same picture.",
        "Keep the same composition, camera framing, people, identities, expressions, poses, clothing, objects, "
        "background and text.",
        "Keep the image's existing style exactly as it is: the same art style at the same strength, the same colors, "
        "contrast, brightness, saturation, tone and lighting. No color grading, no relighting, no restyling.",
        *UPSCALE_REPAIR_LINES,
        "Also remove noise, blur and compression artifacts and recover fine detail: crisp edges and clean textures "
        "in hair, fabric and surfaces.",
    ]
    return "\n".join(lines), COMFY_UPSCALE_NEGATIVE

# t402u / t403u: NotebookLM Studio 自定义框里的固定 FYI（音频概览 / 视频概览 / 演示文稿）。
# 信息图不用这段。改这里的措辞即可，不必动生成流程。
NOTEBOOKLM_STUDIO_FYI = (
    "用第一人称、以自己的观点来讲，不要提到「文献」「资料」「这篇文章」「来源」「作者说」之类，"
    "直接说自己的事和想法。像聊天一样娓娓道来、一气呵成，不要分点罗列，"
    "不说「第一、第二」「我们分三点」「首先其次最后」，不要八股文式的清单。"
)
NOTEBOOKLM_STUDIO_FYI_KINDS = frozenset({"slides", "audio_overview", "video_overview"})
# NotebookLM 自定义主题框偏短；只截用户的内容主题，不截 FYI。
NOTEBOOKLM_TOPIC_MAX_CHARS = 1500

# ---------------------------------------------------------------------------
# t427u: 演示文稿（场景内容做来源）：自动化填进 NotebookLM 自定义框的只有「FYI + 内容主题」，长提示词（画风、
# 场景对应）根本没送到 NotebookLM。所以页数 + 画风 + 地域时代写成一段短的「硬性要求」，放在提示词最前面，
# 填框时放在框的最前面，永远不截（只截用户的内容主题）。
NOTEBOOKLM_DECK_LOCK_HEAD = "Deck_Lock:"
NOTEBOOKLM_DECK_LOCK_TITLE = "硬性要求（最重要，先读）/ MUST, read first:"
NOTEBOOKLM_DECK_LONG_FROM = 11  # 场景数到这么多时，演示文稿「长度」选「长」（默认长度大约只出 15 页）
# t428u: 说明文字三种（节目生成窗里没有「去掉文字」了），写进硬性要求、紧跟画风；都用正面说法。
NOTEBOOKLM_DECK_TEXT_LINES = {
    "keywords": (
        "【说明文字 · 关键字作背景】每页只有 1 到 2 个关键词（最多 3 个，每个最多 4 个字），提炼这一页的核心"
        "（情绪、根源、问题或转折；有「关键词 / Keyword hint」就从它来），像场景本来就有的东西融进背景：刻进木纹、"
        "嵌在墙上、写在招牌或纸条上、由云或灯光雾气聚成，字大，同一种画风。讲述由声音讲，整页其余都是画面。",
        "On-slide text: only 1-2 keywords per slide (3 at most, a few characters each) naming the slide's core, "
        "woven into the background as part of the scene (carved in wood, set in a wall, on a sign or note, formed by "
        "clouds or lit mist), large, same art style. The narration is spoken; the rest of each slide is picture.",
    ),
    "keep": (
        "【说明文字 · 保留】每页 = 这一场的画面 + 一块说明文字区（画面下方或一侧），写这一页的要点小结，1 到 2 句"
        "（有「说明文字 / Slide caption」就照它写），字清楚好读。",
        "On-slide text: each slide is the scene's picture plus a caption area below or beside it with a 1-2 sentence "
        "summary of that slide (the 说明文字 / Slide caption text when given), in clear readable type.",
    ),
    "express": (
        "【说明文字 · 用画面讲】每页都是一整幅画，内容全部由画面里的人物、地点、动作、表情和光线讲出来，整页只有画面。",
        "On-slide text: every slide is one full picture; the people, place, action, faces and light tell the whole "
        "content, and the slide is picture only.",
    ),
}


def _deck_style_en(style: str) -> str:
    st = (style or "").strip() or "写实 (Realistic)"
    if is_realistic_style(st):
        return "photorealistic, like real photographs or cinematic film stills"
    en, stylized = video_art_style_en(st)
    if stylized and "3d" in en.lower():
        return (f"{en}: stylized 3D cartoon characters and sets, soft rounded shapes and bright animated-film lighting, "
                "like a still from a 3D animated movie")
    return f"{en}, a fully stylized {en} look" if stylized else en


def notebooklm_deck_lock(n: int, style: str, *, region: str = "", era: str = "",
                         content_source: str = "content.pdf", text: str = "", story: bool = False,
                         stage: str = "") -> str:
    """t427u: 演示文稿的硬性要求：正好 n 页、第 k 页 = 场景 k；每页画面的画风；勾了背景时的地域 · 时代。
    都用正面的说法，页数和画风放最前面。"""
    n = int(n or 0)
    style = (style or "").strip() or "写实 (Realistic)"
    src = content_source or "content.pdf"
    style_en = _deck_style_en(style)
    lines = [NOTEBOOKLM_DECK_LOCK_TITLE]
    if n > 0:
        lines += [
            f"【页数】正好 {n} 页：{src} 共 {n} 场，一场一页，按顺序第 k 页 = 场景 k（k = 1–{n}）；"
            f"每页都是场景页，第 1 页是场景 1，第 {n} 页是场景 {n}（没有封面、目录、总结页）。",
            f"Slide count: exactly {n} slides; slide k is scene k of {src} (k = 1–{n}), in order, one scene per slide; "
            f"slide {n} is scene {n} and every slide is a scene slide.",
        ]
    lines += [
        f"【画风】每一页的画面都是「{style}」，所有页同一种画风。",
        f"Art style: every picture on every slide is {style_en}; the same look on "
        + (f"all {n} slides." if n > 0 else "all slides."),
    ]
    if text:  # t428u: 说明文字，紧跟画风
        lines += list(NOTEBOOKLM_DECK_TEXT_LINES[slide_text_choice(text)])
    phrase = setting_place_phrase(region, era)
    if phrase:
        lines += [
            f"【地域 · 时代】{(region or '').strip()} · {(era or '').strip()}：每一页的人物、衣着、建筑和物品都属于这个地方、这个时代。",
            f"Place and period: {phrase}. On every slide the people, clothing, buildings and objects belong to this place and time.",
        ]
    if story:
        lines += [
            NOTEBOOKLM_STORY_SLIDE_MARK + "讲话是局外人的素材，不是台词。从这一场的话里提出要演的事和发生的地方，画那件事。"
            "大洪水就画大洪水，巴别塔就画一座很大的塔。不要画两个人坐着谈话，也不要画谈话的房间。",
            "名单里的人物是这个故事里的主角，在提出来的场景里把这件事演出来。有讲员时，讲员只客串，不是主角。"
            "关键词从这些话里提出来，印在这个场景里。",
            "speak_action is source material. Extract the event and its place and draw that. "
            "The listed people are the protagonists of that event. Do not draw the talk or the talk room.",
        ]
        stage_name = (stage or "").strip()
        if stage_name:
            lines.append(
                f"【舞台】{stage_name}：每一页都发生在这个作品的世界里，不换成谈话的房间。"
                f" Stage: {stage_name}. Every page happens in this work's world, not in the talk room."
            )
    text_out = "\n".join(lines)
    if story and slide_text_choice(text) == "keywords":
        text_out = text_out.replace(
            "讲述由声音讲，整页其余都是画面。",
            "关键词印在这个场景里。整页是人物在这个场景中演出的画面。",
        ).replace(
            "The narration is spoken; the rest of each slide is picture.",
            "The keywords are printed in the scene. The rest of the page is the people performing in that place.",
        )
    return text_out


def with_notebooklm_deck_lock(prompt: str, lock: str) -> str:
    """t427u: 把「Deck_Lock:」那段放在提示词最前面（原来有就换掉）。"""
    body = strip_notebooklm_deck_lock(prompt)
    lock = (lock or "").strip()
    if not lock:
        return body
    return NOTEBOOKLM_DECK_LOCK_HEAD + "\n" + lock + ("\n\n" + body if body else "")


def _deck_lock_match(prompt: str):
    return re.search(r"(?ms)^" + re.escape(NOTEBOOKLM_DECK_LOCK_HEAD) + r"\n(.*?)(?:\n\s*\n|\Z)", prompt or "")


def notebooklm_deck_lock_of(prompt: str) -> str:
    m = _deck_lock_match(prompt)
    return m.group(1).strip() if m else ""


def strip_notebooklm_deck_lock(prompt: str) -> str:
    text = prompt or ""
    m = _deck_lock_match(text)
    if m:
        text = text[:m.start()] + text[m.end():]
    return text.strip()


def notebooklm_deck_slide_count(prompt_or_lock: str) -> int:
    """t427u: 硬性要求里写的页数（没有就 0）。"""
    m = re.search(r"exactly (\d+) slides", prompt_or_lock or "")
    return int(m.group(1)) if m else 0


def notebooklm_topic_box_text(kind: str, topic: str, *, prompt: str = "", max_chars: int | None = None,
                              fyi: str | None = None) -> str:
    """拼进 NotebookLM 自定义框的文字。

    演示文稿 / 音频概览 / 视频概览：固定 FYI，后面才是用户的内容主题；
    主题是空的也只发 FYI。信息图没有固定 FYI：有主题用主题，没有就用提示词（原来的行为）。
    """
    kind = str(kind or "").strip()
    topic = (topic or "").strip()
    prompt = (prompt or "").strip()
    try:
        limit = int(NOTEBOOKLM_TOPIC_MAX_CHARS if max_chars is None else max_chars)
    except (TypeError, ValueError):
        limit = NOTEBOOKLM_TOPIC_MAX_CHARS
    if limit < 1:
        limit = NOTEBOOKLM_TOPIC_MAX_CHARS
    if fyi is None:
        story_film = kind == "slides" and NOTEBOOKLM_STORY_SLIDE_MARK in prompt
        fyi = NOTEBOOKLM_STORY_SLIDE_FYI if story_film else NOTEBOOKLM_STUDIO_FYI
    if kind not in NOTEBOOKLM_STUDIO_FYI_KINDS:
        return topic or prompt
    lock = notebooklm_deck_lock_of(prompt) if kind == "slides" else ""
    if lock:  # t427u: 硬性要求（页数 + 画风 + 地域时代）在框的最前面，不截
        rest = notebooklm_topic_box_text(kind, topic, max_chars=max(1, limit - len(lock) - 2), fyi=fyi)
        return lock + ("\n\n" + rest if rest else "")
    fyi = (fyi or "").strip()
    if not topic:
        return "FYI：\n" + fyi if fyi else ""
    prefix = "FYI：\n" + fyi + "\n\n内容主题：\n"
    room = limit - len(prefix)
    if len(prefix) + len(topic) <= limit:
        return prefix + topic
    if room <= 1:
        return ("FYI：\n" + fyi) if fyi else topic[:limit]
    return prefix + topic[: max(1, room - 1)].rstrip() + "…"
