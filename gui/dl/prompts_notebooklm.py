"""NotebookLM / scene prompt text builders (moved verbatim from gui/downloader.py)."""
import os
import json
import string
import config
import config_channel
from utility import narration_modes as _narration_modes
from utility.tags_text import parse_tags_list
import project_manager
from utility.file_util import _media_kind_for_path
from utility.media_probe import _media_duration_seconds
from gui.dl.youtube_dl import _youtube_row_display_title
from gui.dl.gen_video_files import _find_gen_video_webp_for_row, _item_transcript_text


def analyzed_content_text(value, language: str = "") -> str:
    """analyzed_content 可能是字符串，也可能是 {"english": "...", "chinese": "..."}。取出要给提示词用的正文。"""
    if isinstance(value, str):
        return value.strip()
    if not isinstance(value, dict):
        return str(value or "").strip()
    lang = (language or "").strip().lower()
    if lang in ("en", "english"):
        order = ("english", "en", "chinese", "zh", "tw")
    else:
        order = ("chinese", "zh", "tw", "english", "en")
    for key in order:
        text = value.get(key)
        if isinstance(text, str) and text.strip():
            return text.strip()
    parts = [v.strip() for v in value.values() if isinstance(v, str) and v.strip()]
    return "\n\n".join(parts)


def _format_nb_prompt_template(template: str, **kwargs) -> str:
    """对模板中 ``{name}`` 占位符填入 kwargs（``content`` / ``story`` / ``instruction`` 等）。"""
    names = set()
    for _, field_name, _, _ in string.Formatter().parse(template):
        if not field_name:
            continue
        names.add(field_name.split("!")[0].split(":")[0].strip())
    safe = {k: kwargs.get(k, "") for k in names}
    return template.format(**safe)


def _prompt_choice_entries(channel_key: str) -> list[tuple[str, str]]:
    cfg = config.get_channel_config(channel_key) or {}
    entries: list[tuple[str, str]] = []
    for item in cfg.get("scenes_prompt_choices") or []:
        if not item or len(item) < 2:
            continue
        lbl, tpl = item[0], item[1]
        if (tpl or "").strip():
            entries.append(((lbl or "").strip(), tpl))
    return entries


def _resolve_combined_prompt_template(
    channel_key: str,
    *,
    label: str | None = None,
    index: int = 0,
) -> tuple[str, str, int]:
    """在 ``scenes_prompt_choices`` 合并列表中解析 (label, template, index)。"""
    choices = _prompt_choice_entries(channel_key)
    if not choices:
        return ("", "", 0)
    if label:
        want = label.strip()
        for i, (lbl, tpl) in enumerate(choices):
            if (lbl or "").strip() == want:
                return (lbl, tpl, i)
        # t447u: 旧名（Step Story、短故事、Series · Podcast …）→ 现在的中文名再找一次（t266: 短故事 → 故事对话）
        want = config_channel.canonical_prompt_label(want)
        for i, (lbl, tpl) in enumerate(choices):
            if (lbl or "").strip() == want:
                return (lbl, tpl, i)
    idx = max(0, min(index, len(choices) - 1))
    lbl, tpl = choices[idx]
    return lbl, tpl, idx


def _scene_entry_heading(entry: dict) -> str:
    """Scene 条目标题：``caption``。"""
    return project_manager.caption_from_scene_content_item(entry)


def _notebooklm_row_topic_fields(video_detail: dict) -> tuple[str, str, str]:
    """从列表行 / ``project_profile`` 取主题分类、子类型与 ``topic`` 字符串。"""
    vd = video_detail if isinstance(video_detail, dict) else {}
    cat = (vd.get("topic_category") or "").strip()
    sub = (vd.get("topic_subtype") or "").strip()
    prof = vd.get(project_manager.PROJECT_PROFILE_KEY)
    if isinstance(prof, dict):
        if not cat:
            cat = (prof.get("topic_category") or "").strip()
        if not sub:
            sub = (prof.get("topic_subtype") or "").strip()
    topic = f"{cat}-{sub}" if cat or sub else ""
    return cat, sub, topic


def _notebooklm_row_tags_text(video_detail: dict) -> str:
    vd = video_detail if isinstance(video_detail, dict) else {}
    from utility.tags_text import normalize_tags

    return ", ".join(normalize_tags(vd.get("tags")))  # t447u


def _story_cast_text(video_detail: dict):
    """STORY 窗人物栏的名单（场景 actor 同一格式）。从来没设过返回 None（走旧的讲员逻辑）。"""
    vd = video_detail if isinstance(video_detail, dict) else {}
    cast = vd.get("story_actors")
    if not isinstance(cast, str):
        prof = vd.get(project_manager.PROJECT_PROFILE_KEY)
        cast = prof.get("story_actors") if isinstance(prof, dict) else None
    return cast if isinstance(cast, str) else None


def cast_max_present(video_detail) -> int:
    """人物栏名单最多留几个人。t279: 动态 / 不动态都是 10 个人物 + 1 个讲员（每一场的 actor 还是最多 4 个人）。"""
    return project_manager.CAST_MAX_PRESENT


def _dynamic_cast_text(video_detail, mode: str = "") -> str:
    """t272: 勾了「动态生成人物」时，提示词里加的那一段（可以按出场加新人物，t279: 最多 10 个，id 前后一致）；没勾 = 空串。"""
    from utility import cast_preset

    if mode == "story_act" or not cast_preset.dynamic_cast_enabled(video_detail):
        return ""
    return cast_preset.dynamic_cast_block(_story_cast_text(video_detail) or "", mode,
                                          fresh=cast_preset.is_fresh_view(video_detail))  # t276


def _fresh_cast_empty(video_detail) -> bool:
    """t276: 动态生成人物、原来的人物栏不用、而且还没找到任何人（整份一次生成 / 第一页）。"""
    from utility import cast_preset

    return cast_preset.is_fresh_view(video_detail) and not (_story_cast_text(video_detail) or "").strip()


FRESH_CAST_LIST_LINE = ("Cast list: none fixed in advance. Every person (and a 讲员 only where the mode needs one) "
                        "comes from this material; see DYNAMIC CAST.")


def build_cast_block(actor_text, max_present: int = project_manager.CAST_MAX_PRESENT) -> str:
    """把人物栏名单写成提示词里的 CAST 段：讲员有没有、几个人物、各自的样子，按人物栏顺序。"""
    if actor_text is None:
        return "(No cast was chosen in the Story window. Use the host rules written above.)"
    rows = []
    for row in project_manager.actor_entries(actor_text or "", max_present, project_manager.CAST_MAX_PEOPLE):
        body = (row.get("body") or "").strip()
        if not body or project_manager.actor_is_absent(body):
            continue
        rows.append(row)
    host = next((r for r in rows if r.get("role") == "host"), None)
    persons = [r for r in rows if r.get("role") != "host"]
    lines = [
        f"Narrator (讲员) present: {'YES' if host else 'NO'}",
        f"Number of characters (人物): {len(persons)}",
    ]
    if not rows:
        lines.append("Cast list: EMPTY. Nobody is chosen.")
    else:
        lines.append("Cast list, in the order the user arranged it (gender/age band/ethnicity/name):")
        for r in rows:  # t280: 新写法：讲员 = H …，人物不带 人物N：
            body = project_manager.split_actor_motion(r.get("body") or "")[0]
            lines.append(("  - H " if r.get("role") == "host" else "  - ") + body)
    lines.append(
        "Use exactly these people with exactly these looks in ``actor``. Do not invent another 讲员. "
        "Do not change anyone's gender, age band, or ethnicity. Extra minor people from the story may appear "
        "only when the material requires them, and they never replace a listed person."
    )
    if len(rows) > project_manager.ACTOR_MAX_PRESENT:  # t279: 人物栏可以到 10 个人物，一场还是最多 4 个
        lines.append(
            "This list is the cast of the whole story. One scene's ``actor`` still holds at most four people: "
            "in each scene write only the listed people who are in that scene."
        )
    return "\n    ".join(lines)


def _scene_prompt_narrator(video_detail: dict) -> str:
    """本轮已选的主持人。没选则空字符串，提示词里主持人只出声、不进画面。

    STORY 窗人物栏设过名单时只看名单：名单里没有讲员 = 空（不再退回上次的讲员）。
    """
    vd = video_detail if isinstance(video_detail, dict) else {}
    cast = _story_cast_text(vd)
    if cast is not None:
        return (project_manager.actor_host_name(cast) or "").strip()
    named = (vd.get("narrator") or "").strip()
    if named:
        return named
    return (getattr(project_manager, "LAST_NARRATOR", None) or "").strip()


def _notebooklm_prompt_context_from_video_detail(
    mgr,
    video_detail: dict,
    *,
    instruction: str = "",
) -> dict:
    """场景智能生成等共用的 NotebookLM 占位符数据源。"""
    vd = video_detail if isinstance(video_detail, dict) else {}
    cat, sub, topic = _notebooklm_row_topic_fields(vd)
    content = analyzed_content_text(
        vd.get("analyzed_content"),
        vd.get("language") or getattr(mgr, "language", "") or "",
    )
    return {
        "topic": topic,
        "tags": _notebooklm_row_tags_text(vd),
        "story_title": _youtube_row_display_title(vd),
        "content": content,
        "link": (vd.get("url") or "").strip(),
        "instruction": (instruction or "").strip(),
        "language": config.llm_language_label(getattr(mgr, "language", "")),
        "category": cat,
        "subtype": sub,
        "narrator": _scene_prompt_narrator(vd),
        "cast": _join_blocks(
            FRESH_CAST_LIST_LINE if _fresh_cast_empty(vd) else build_cast_block(_story_cast_text(vd), cast_max_present(vd)),
            _dynamic_cast_text(vd)),
    }


def story_setting_region_era(video_detail) -> tuple:
    """Story 窗里选的 (地域, 时代);没有时退回上次的选择。"""
    vd = video_detail if isinstance(video_detail, dict) else {}
    for src in (vd, vd.get(project_manager.PROJECT_PROFILE_KEY)):
        if isinstance(src, dict) and (src.get("setting_region") or "").strip():
            return (src.get("setting_region") or "").strip(), (src.get("setting_era") or "").strip()
    return (
        (getattr(project_manager, "LAST_SETTING_REGION", "") or "").strip(),
        (getattr(project_manager, "LAST_SETTING_ERA", "") or "").strip(),
    )


def story_setting_context(video_detail) -> str:
    """t280: Story 窗的 地域 / 时代 + 故事舞台，写成一两句英文（Strata 每页、人物归拢、肖像提示词用）。都没有返回 ""。"""
    vd = video_detail if isinstance(video_detail, dict) else {}
    bits = []
    phrase = story_setting_phrase(vd)
    if phrase:
        bits.append(f"The story takes place in {phrase}.")
    try:
        from utility import story_stage as _ss

        line = _ss.short_line(_ss.info_from(vd))
    except Exception:  # noqa: BLE001
        line = ""
    if line:
        bits.append(line)
    return " ".join(bits)


def story_setting_phrase(video_detail) -> str:
    region, era = story_setting_region_era(video_detail)
    try:
        import config_prompt
        return config_prompt.setting_place_phrase(region, era) or ""
    except Exception:
        return ""


def story_cast_summary(video_detail) -> str:
    """人物名单的一行摘要(给图片类提示词用);没设名单时返回空串。"""
    cast = _story_cast_text(video_detail)
    if not (cast or "").strip():
        return ""
    return " | ".join(p.strip() for p in cast.replace("\n", "|").split("|") if p.strip())


def _join_blocks(first: str, extra: str) -> str:
    return first if not extra else first + "\n    " + extra.replace("\n", "\n    ")


def _story_cast_rules_block(video_detail) -> str:
    """模板里没有 {cast} 时追加的统一人物段:名单、关系、谁说话、怎么出镜。"""
    cast = _story_cast_text(video_detail)
    if cast is None:
        return ""
    if _fresh_cast_empty(video_detail):  # t276: 动态生成人物：原来的人物栏不发给模型
        head = (
            "*** CAST (no cast is fixed: the people come from this material)\n"
            f"    {FRESH_CAST_LIST_LINE}\n"
            "    ** Write people in ``actor`` as ``H <look>`` or ``gender/age band/ethnicity/name`` "
            "(full look id, the person's story name).\n"
        )
    else:
        head = (
            "*** CAST CHOSEN BY THE USER (overrides any other wording about the host or the people below)\n"
            f"    {build_cast_block(cast, cast_max_present(video_detail))}\n"
            + "    ** Use exactly these people with exactly these looks in ``actor``: ``H <look>`` or "
            "``gender/age band/ethnicity/name``. Do not invent another host or change a look. "
            "Story people that the material needs and the list lacks may be added with a full look id.\n"
        )
    return (
        head
        + "    ** RELATIONSHIPS. From gender, age band, ethnicity and name decide who they are to each other before "
        "writing (girl + adult man: daughter and father; boy + adult woman: son and mother; two adults of similar "
        "age and opposite gender: usually a couple; senior + child: grandparent and grandchild; a shared family name "
        "strengthens a family tie). Build every scene, line and action on that relationship and keep it the same.\n"
        "    ** If the list has no 讲员, do not invent one: there is no narrator, host or voice-over, and nobody "
        "speaks except as the mode rules say. A 讲员 in the list is the only narrator.\n"
        "    ** ``speak_action`` marks every turn with <N>, N being that person's place in ``actor`` from 1. "
        "No parentheses means spoken. Parentheses mean an action or expression and are not spoken. "
        "At most four people in ``actor``, at most three have turns. Never write <4>.\n"
        "    ** After each id in ``actor`` add parentheses for this scene's state, fitted to the tone: attitude, "
        "the clothes and hair that fit it, the look on the face, and how the hands and body rest, e.g. "
        "``woman/mature/chinese/名字(衣衫不整,散发,愁容,肩塌)``. Not a specific action; those go in ``speak_action``.\n"
        "    ** ``visual`` is the place: background, light, camera. You may say where a person stands. "
        "Do not write their action there."
        + (("\n    " + _dynamic_cast_text(video_detail).replace("\n", "\n    ")) if _dynamic_cast_text(video_detail) else "")
    )


_PROGRAM_OUTPUT_NAMES = {
    "slides": "slide deck",
    "infographic": "infographic",
    "audio_overview": "audio overview",
    "video_overview": "video overview",
}


def program_mode_key(mode_label: str) -> str:
    """t262: 节目生成的方式 key：podcast / story_speak / story_act（t266: 短故事已并入故事对话，旧的短故事 / Step Story 读作 story_speak；
    旧的主持人节目 / Counselor 读作 story_act）；认不出返回 ""。名字和规则都来自 utility/narration_modes。"""
    key = _narration_modes.normalize(config_channel.canonical_prompt_label(mode_label))
    if key:
        return key
    return _narration_modes.normalize(mode_label)


def scene_host_case(video_detail, style: str | None = None) -> str:
    """场景生成 / 节目生成：人物栏里讲员的真实情况（narration_modes.HOST_*）。
    人物栏没有讲员 → none；有讲员且讲员库里有他的肖像 → portrait；没有肖像 → voiceover。
    讲员的肖像来自讲员库（按讲员的长相和画风，utility.content_pdf.actor_portrait_path），不需要项目的人物目录，
    所以场景还没生成就能知道：这里和视频生成、生成 actor.pdf 用同一个查法。"""
    import config_prompt

    cast = _story_cast_text(video_detail)
    return config_prompt.program_host_case([cast] if cast else [], style=style)


def scene_cast_check(video_detail, prompt_label: str, honor_dynamic: bool = True) -> tuple:
    """场景生成前的人物检查（播客 / 故事对话 / 故事表演；故事对话不管步数是 0 还是 1–6 都一样）：返回 (ok, 说明)。
    人物栏是空的 → 说明里指向「人物设置」。其它场景生成方式不看人物栏，永远 ok。
    t272: 这一条勾了「动态生成人物」（honor_dynamic）→ 人物可以边生成边加，不检查人数，永远 ok。"""
    from utility import cast_preset

    mode = cast_preset.mode_for_label((prompt_label or "").strip())
    if not mode:
        return True, ""
    if mode != "story_act" and honor_dynamic and cast_preset.dynamic_cast_enabled(video_detail):
        return True, ""
    return cast_preset.validate_cast_for_mode(mode, _story_cast_text(video_detail) or "")


def build_program_cast_block(video_detail, mode_label: str = "", output: str = "slides",
                             cast_source: str = "panel", host_case: str | None = None) -> str:
    """NotebookLM 生成节目(幻灯片/信息图/音频概述/视频概述)用:人物名单 + 场景生成方案对应的人物规则。
    t262: 谁说话、人物怎么演的规则是 utility/narration_modes 的原文（播客 / 故事对话 / 故事表演），
    和场景生成、视频生成同一份，一字不差。

    ``cast_source``:"scenes" = content.pdf 是场景内容且场景里写了 actor,以场景里的人物为准(预览窗名单只补空);
    "panel"(默认) = 分析内容 / 材料 PDF / 场景里没有人物,以预览窗人物面板为准。
    ``host_case``: 讲员的情况（narration_modes.HOST_*，调用方按真实 actor / 肖像查出来）；
    t263: 没有「不知道」。没给时按人物面板里真实的讲员和他的肖像算（名单没设过 = 没有讲员）。"""
    cast = _story_cast_text(video_detail)
    mode = program_mode_key(mode_label)
    from_scenes = cast_source == "scenes"
    if cast is None and not mode and not from_scenes:
        return ""
    out = _PROGRAM_OUTPUT_NAMES.get(output, "program")
    audio = output == "audio_overview"
    lines = [f"*** PEOPLE AND PRESENTATION (chosen by the user; follow it in this {out})"]
    if mode == "story_act" and not from_scenes:
        host = project_manager.actor_host_name(cast or "")
        if host:
            lines.append(f"    ** Use this designated narrator only: {host}.")
        if host_case is None:
            host_case = scene_host_case(video_detail)
        lines.append("    ** " + _narration_modes.STORY_PERFORMANCE_GENERATION_RULE)
        lines.append("    ** " + _narration_modes.speaking_rule(mode, host_case))
        return "\n".join(lines)
    if from_scenes:
        lines.append(
            "    ** WHO APPEARS: the scenes in content.pdf name their people in each scene's actor field "
            "(looks in actor.pdf when it is provided). Those scene people are authoritative: use exactly them, "
            "with their looks, roles and lines, scene by scene."
        )
        if cast is not None:
            lines.append(
                "    ** The list below is the user's default cast. Use it only for a scene that names nobody, "
                "and never let it replace or change a person a scene already names."
            )
    else:
        lines.append(
            "    ** WHO APPEARS: the source document does not define the on-screen people. Use the people listed "
            "here. This overrides any wording elsewhere saying there are no actors or no person on screen."
            if cast is not None else
            "    ** WHO APPEARS: no people were chosen; follow the style rules below for a program without listed people."
        )
    if cast is not None:
        lines.append("    " + build_cast_block(cast).replace("\n", "\n    "))
        lines.append(
            "    ** Show exactly these people with exactly these looks (gender, age band, ethnicity, name). "
            "Keep each person's look the same everywhere. Do not invent another host."
        )
        lines.append(
            "    ** RELATIONSHIPS. From gender, age band, ethnicity and name decide who they are to each other "
            "(woman/kids or man/kids with an adult man: daughter or son and father; with an adult woman: daughter "
            "or son and mother; two adults of similar age and opposite gender: usually a couple; a senior with a "
            "child: grandparent and grandchild; a shared family name strengthens a family tie). Every picture, "
            "action and line is built on that relationship."
        )
    if mode:
        if host_case is None:
            host_case = scene_host_case(video_detail)
        if mode == "story" and not audio and output == "slides":
            lines.append(
                "    ** STORY FILM: speak_action is source material said by outsiders. Do not show the listed people speaking it, "
                "and do not draw them sitting in the talk room. Extract the event and its place: a flood is the flood, a tower is a huge tower. "
                "The listed people are the protagonists of that extracted story. They perform the event in that place, inside the chosen stage world. "
                "A 讲员, if any, is only a guest cameo, not the lead. Print the keywords in the performed scene."
            )
        else:
            lines.append("    ** NARRATION MODE RULES (the same rules the scene window and the video window use for this mode):")
            lines.append("    ** " + _narration_modes.speaking_rule(mode, host_case))
            lines.append("    ** " + _narration_modes.performance_rule(mode, host_case))
    if audio:
        lines.append(
            "    ** This is audio only: make the voices match these people and roles. Speakers name or address "
            "each other so the listener can tell who is who and how they are related."
        )
    else:
        if mode == "story" and output == "slides":
            lines.append(
                "    ** The picture shows the extracted event in its own place. It does not show the conversation."
            )
        else:
            lines.append(
                "    ** In every visual, show where each person is and what they are doing, with emotion and action "
                "that fit the words at that moment and the setting."
            )
    return "\n".join(lines)


def _story_setting_block(video_detail) -> str:
    """地域 + 时代  场景生成用的 SETTING 段;没选或无法识别时返回空串。"""
    vd = video_detail if isinstance(video_detail, dict) else {}
    phrase = story_setting_phrase(vd)
    if not phrase:
        return ""
    return (
        "*** SETTING (chosen by the user; it applies to every scene)\n"
        f"    ** The whole story takes place in {phrase}.\n"
        "    ** Everything shown and said fits that place and that time: clothing, hairstyles, buildings, interiors, "
        "furniture, objects, tools, transport, food, customs, social roles, forms of address, and the way people speak.\n"
        "    ** No anachronisms. Nothing from a later period appears (no phones, screens, modern cars, modern offices, "
        "modern slang) unless the setting is present-day.\n"
        "    ** ``visual`` names concrete period details for each place, and the parentheses in ``actor`` describe "
        "actions and manners true to that time. The speakers may talk in today's language when they explain, "
        "but the story people live and act inside that period.\n"
        "    ** If the source material is set elsewhere or in another time, retell it inside this setting."
    )

def _without_host_cast(video_detail):
    """人物栏名单去掉讲员(只给提示词用,不改原数据)。"""
    vd = video_detail if isinstance(video_detail, dict) else {}
    cast = _story_cast_text(vd)
    if cast is None:
        return vd
    rows = [r for r in project_manager.cast_entries(cast) if r.get("role") != "host"]  # t279
    out = dict(vd)
    out["story_actors"] = project_manager.format_actor_entries(rows)
    out.pop("narrator", None)
    return out


def _build_notebooklm_prompt_for_row(
    mgr,
    video_detail: dict,
    template: str,
    *,
    instruction: str = "",
    sections: int = 1,
    topic: str = "",
    tags: str = "",
    topic_category: str = "",
    topic_subtype: str = "",
    content_override: str | None = None,
    dialogue_mode: str = "",
    visual_style: str = "",
) -> str:
    """按频道模板 + 列表行数据拼 NotebookLM / LLM 提示词（``{content}`` = analyzed_content）。

    ``visual_style``：故事窗所选画面风格（config.VISUAL_STYLE_OPTIONS），非空时写进提示词。
    """
    no_host = config_channel.STEP_STORY_NO_HOST_MARK in (template or "")
    if no_host:
        # t103u: 固定步数的「没有讲员」写法（人物栏里本来就没有讲员的故事对话 N 步；FlyLink 固定步数故事）:只有人物对话:从人物栏名单里去掉讲员。
        # t266: 人物栏里有讲员的故事对话 N 步用的是讲员写法（模板里没有这句标记），讲员留在名单里。
        video_detail = _without_host_cast(video_detail)
    ctx = _notebooklm_prompt_context_from_video_detail(
        mgr, video_detail, instruction=instruction
    )
    if no_host:
        ctx["narrator"] = ""
    if content_override is not None:
        ctx["content"] = (content_override or "").strip()
    if topic:
        ctx["topic"] = topic
    if tags:
        ctx["tags"] = tags
    cat = (topic_category or ctx.get("category") or "").strip()
    sub = (topic_subtype or ctx.get("subtype") or "").strip()
    prompt = _format_nb_prompt_template(
        template,
        topic=ctx.get("topic", ""),
        tags=ctx.get("tags", ""),
        language=ctx.get("language", ""),
        story_title=ctx.get("story_title", ""),
        content=ctx.get("content", ""),
        link=ctx.get("link", ""),
        instruction=ctx.get("instruction", ""),
        sections=sections,
        narrator=ctx.get("narrator", ""),
        cast=ctx.get("cast", ""),
    )
    talk = config.dialogue_mode_instruction(dialogue_mode) if dialogue_mode else ""
    if talk:
        prompt = (prompt or "").rstrip() + "\n\n" + talk + "\n"
    if "{cast}" not in (template or ""):
        cast_block = _story_cast_rules_block(video_detail)
        if cast_block:
            prompt = (prompt or "").rstrip() + "\n\n" + cast_block + "\n"
    setting_block = _story_setting_block(video_detail)
    if setting_block:
        prompt = (prompt or "").rstrip() + "\n\n" + setting_block + "\n"
    # t191u: 故事舞台（红楼梦、水浒传……）：概要 + 用书里的人物和情节来讲；不限 = 不加
    from utility import story_stage as _story_stage

    stage_block = _story_stage.full_block(_story_stage.info_from(video_detail))
    if stage_block:
        prompt = (prompt or "").rstrip() + "\n\n" + stage_block + "\n"
    style_block = config_channel.visual_style_prompt_block(visual_style)
    if style_block and (visual_style or "").strip().lower() not in (prompt or "").lower():
        prompt = (prompt or "").rstrip() + "\n\n" + style_block + "\n"
    # 频道 soul：放在故事内容与模板规则之后，作为幕后视角（无 soul 目录的频道为空）
    soul_block = project_manager.build_soul_prompt_block(
        getattr(mgr, "channel", None) or mgr._channel_config_key(),
        cat,
        sub,
        language=ctx.get("language", ""),
        story_chars=len((ctx.get("content") or "").strip()),
    )
    if soul_block:
        prompt = (prompt or "").rstrip() + "\n\n\n" + soul_block + "\n"
    return prompt


def _media_length_line(path: str) -> str:
    seconds = _media_duration_seconds(path)
    if seconds <= 0:
        return ""
    n = f"{seconds:.2f}"
    return (
        f"Recording length: {n} seconds. N = {n}. "
        f"This audio or video ends at {n}. "
        f"Every start and every end must be from 0.00 to {n}, two decimal places. "
        f"The largest number in the whole array is {n}, and it is only the last scene's end. "
        f"Any start or end above {n} is wrong. Every scene needs start < end. "
        f"One scene's end is the next scene's start."
    )


def _media_source_blurb(path: str) -> str:
    kind = _media_kind_for_path(path)
    name = os.path.basename(path)
    length = _media_length_line(path)
    tail = f"\n{length}" if length else ""
    if kind == "audio":
        return (
            f"Audio file: {name}\n"
            "The content of this item is the speech in this audio file. "
            "Use what is spoken. Do not treat this as a written article or a PDF."
            + tail
        )
    if kind == "video":
        return (
            f"Video file: {name}\n"
            "The content of this item is the spoken words in this video. "
            "Use the speech. Do not use the pictures as the script."
            + tail
        )
    return ""


def _transcript_source_blurb(media_path: str, transcript_text: str) -> str:
    """有文字稿时，{content} 直接放文字稿，不再附上媒体。"""
    kind = _media_kind_for_path(media_path)
    word = "video" if kind == "video" else "audio"
    length = _media_length_line(media_path)
    tail = f"\n{length}" if length else ""
    return (
        f"{word.capitalize()} file: {os.path.basename(media_path)}\n"
        f"Below is the written transcript of the speech in this {word}. "
        "The recording itself is not attached; work from this transcript."
        + tail
        + "\n\n"
        + transcript_text
    )


def _media_material_override(video: dict, media_path: str) -> str:
    """选了媒体：有文字稿就用文字稿，没有再用媒体本身。"""
    _tpath, text = _item_transcript_text(video)
    if text:
        return _transcript_source_blurb(media_path, text)
    return _media_source_blurb(media_path)


# 音视频一场的秒数，对上 MiniMax 的帧长。
# 最短：10 秒 243 帧 = 10.12 秒，15 秒 362 帧 = 15.08 秒，20 秒 481 帧 = 20.04 秒。
# 最长：30.17 秒（15.08 的 2 倍）、40.58 秒（40 秒对上 974 帧）、45.25 秒（15.08 的 3 倍）。默认最长 45.25 秒。
# 最短不能超过最长的一半。
def _minimax_span_seconds(nominal: float) -> float:
    from utility.sd_image_processor import minimax_h3_frames, minimax_seconds_from_frames

    return round(minimax_seconds_from_frames(minimax_h3_frames(nominal)), 2)


def _tela_span_seconds(parts: int) -> float:
    from utility.sd_image_processor import TELA_MAX_SECONDS

    return round(float(TELA_MAX_SECONDS) * int(parts), 2)


SCENE_SPAN_MINS = (_minimax_span_seconds(10), _minimax_span_seconds(15), _minimax_span_seconds(20))
SCENE_SPAN_MAXS = (_tela_span_seconds(2), _minimax_span_seconds(40), _tela_span_seconds(3))
SCENE_SPAN_DEFAULT = (SCENE_SPAN_MINS[1], SCENE_SPAN_MAXS[2])  # 15.08 秒到 45.25 秒


def _nearest_span(value: float, choices: tuple) -> float:
    return min(choices, key=lambda item: (abs(item - value), item))


def clamp_scene_span(lo, hi) -> tuple[float, float]:
    """落回允许的一对。不合法就用 15.08 和 45.25。最短不超过最长的一半。"""
    try:
        lo_n, hi_n = float(lo), float(hi)
    except (TypeError, ValueError):
        return SCENE_SPAN_DEFAULT
    hi_n = _nearest_span(hi_n, SCENE_SPAN_MAXS)
    allowed = [m for m in SCENE_SPAN_MINS if m * 2 <= hi_n + 0.02]
    if not allowed:
        return SCENE_SPAN_DEFAULT
    if not any(abs(lo_n - m) < 0.02 for m in allowed):
        lo_n = _nearest_span(lo_n, tuple(allowed))
    else:
        lo_n = min(allowed, key=lambda item: abs(item - lo_n))
    return lo_n, hi_n


def story_scene_span(owner) -> tuple[float, float]:
    """这条故事生成场景时选的最短、最长秒数。

    先看传进来的配置，再看它对应的故事行。都没有就用上次在对话框里选的，再没有就是 15.08 和 45.25。
    """
    srcs = []
    if isinstance(owner, dict):
        srcs.append(owner)
        try:
            pp = owner.get(project_manager.PROJECT_PROFILE_KEY)
        except Exception:  # noqa: BLE001
            pp = None
        if isinstance(pp, dict):
            srcs.append(pp)
        try:
            _path, _index, row = project_manager.find_project_topic_list_row(owner)
        except Exception:  # noqa: BLE001
            row = None
        if isinstance(row, dict) and row not in srcs:
            srcs.append(row)
    for src in srcs:
        if src.get("scene_span_min") is not None and src.get("scene_span_max") is not None:
            return clamp_scene_span(src.get("scene_span_min"), src.get("scene_span_max"))
    try:
        prefs = config.load_yt_tools_prefs()
    except Exception:  # noqa: BLE001
        prefs = {}
    return clamp_scene_span(
        prefs.get("scene_gen_span_min", SCENE_SPAN_DEFAULT[0]),
        prefs.get("scene_gen_span_max", SCENE_SPAN_DEFAULT[1]),
    )


def split_current_scene_prompt(scene: dict, lo: int, hi: int) -> str:
    """把已经生成的一场再拆细。输入只有这一场。意思转到下一件事情就换一场，再按最短、最长收长度。"""
    lo, hi = clamp_scene_span(lo, hi)
    try:
        start_n, end_n = float(scene.get("start")), float(scene.get("end"))
        timed = end_n > start_n
    except (TypeError, ValueError):
        start_n = end_n = 0.0
        timed = False
    lines = [
        "You are splitting ONE existing scene into finer scenes. Do not write any other part of the program.",
        "The scene below is already one scene, and it is too long. Replace it with several finer scenes.",
        "Split by meaning first. A new scene starts when the matter turns: a new point, a new exchange, or a new moment.",
        f"Then fit the length. Each finer scene is {lo} to {hi} seconds.",
        f"A piece shorter than {lo} seconds stays with the neighboring piece.",
        f"A piece longer than {hi} seconds is split again at a sentence end.",
        "Do not cut in the middle of a sentence.",
        "Do not rewrite the spoken words. Divide the existing speak_action, in order, across the finer scenes.",
        "Keep each <N> mark, and the parentheses, with the words they belong to.",
        "Keep the same episode. Keep the same actor, and drop a person only when that finer piece never shows them.",
        "caption names that finer piece. visual is only the place for that finer piece: background, light, camera.",
        "Do not put a person's action in visual.",
        "Return only a JSON array of the finer scenes. At least 2 objects. No explanation.",
    ]
    if timed:
        lines.append(
            f"This scene runs from {start_n:.2f} to {end_n:.2f} seconds. "
            f"The first finer scene starts at {start_n:.2f}. The last finer scene ends at {end_n:.2f}. "
            "The next scene's start equals this scene's end. "
            "Every start and every end stays inside that stretch. "
            "Each scene object includes start and end, in seconds, two decimal places. "
            "Do not repeat round ends such as 30.00 or 60.00."
        )
    else:
        lines.append("This scene has no start or end. Do not invent start or end.")
    lines.append("")
    lines.append("The one scene to split:")
    lines.append(json.dumps(scene, ensure_ascii=False, indent=2))
    try:
        import config_prompt

        lines.append("")
        lines.append(config_prompt.scene_speaker_id_block().strip())
    except Exception:  # noqa: BLE001
        pass
    return "\n".join(lines)


def media_scene_length_note(lo: float = 15.08, hi: float = 45.25) -> str:
    """录音分场的时长。数字是这一次用户选的最短和最长。"""
    lo, hi = clamp_scene_span(lo, hi)
    return (
        "Scenes for a recording: one scene is one relatively independent, complete story fragment of the speech "
        "(a story moment, one exchange, or one point being made). "
        f"Each scene is {lo} to {hi} seconds. "
        f"These two numbers are the minimum and the maximum for this run. "
        f"A piece shorter than {lo} seconds stays with the neighboring piece. "
        f"A piece longer than {hi} seconds is split at a sentence end. "
        f"If the speaker turns to another matter and this piece is already longer than {lo} seconds, start a new scene. "
        "Do not cut in the middle of a sentence. "
        "A scene starts at the start time of its first sentence. Its end is the start time of the first sentence "
        "of the next scene, and the last scene ends at N. "
        "Scenes need not be equal and the ends follow the sentence times, so do not repeat round numbers "
        "such as 30.00 or 60.00 as ends. "
        "Do not mix two matters in one scene, and keep the order of the speech, "
        "so the story or the levels stay clear from one scene to the next. "
        f"A recording shorter than {lo} seconds is one scene."
    )


_MEDIA_SCENE_TIMING_TAIL = (
    "When this run splits the recording into more than one scene, every scene object "
    "must include \"start\" and \"end\": seconds on that file, two decimal places. "
    "0.00 is the first moment of the file. N is the Recording length of this file. "
    "Write the scenes from 0.00 up to N. Every scene needs start < end. "
    "The next scene's start equals this scene's end. The last scene's end is exactly N. "
    "Before you return the JSON, read every start and every end. "
    "If any number is greater than N, that timeline is wrong. Write it again so every "
    "number sits inside 0.00 to N. Do not put N only on the last end while earlier "
    "scenes run past N. A start of 709.00 with an end of 485.48 is wrong."
)


def media_scene_timing_note(lo: float = 15.08, hi: float = 45.25) -> str:
    return media_scene_length_note(lo, hi) + " " + _MEDIA_SCENE_TIMING_TAIL


_MEDIA_SCENE_LENGTH_NOTE = media_scene_length_note()
_MEDIA_SCENE_TIMING_NOTE = media_scene_timing_note()


def _prompt_text_for_material(prompt: str, material: str, span=None) -> str:
    """按这次选中的材料，说明内容来自文字、PDF、音频里的话，还是视频里的话。"""
    if not prompt:
        return prompt
    lo, hi = clamp_scene_span(*(span if span else SCENE_SPAN_DEFAULT))
    timing = media_scene_timing_note(lo, hi)
    kind = (material or "analyzed").strip().lower()
    notes = {
        "analyzed": (
            "Content source for this run: analyzed_content, the written text in Reference Content. "
            "An item may instead supply a PDF, an audio file, or a video file. "
            "If the source is audio, the content is the speech in that recording. "
            "If the source is video, the content is the spoken words in that video, not the pictures. "
            "This run uses the written analysis."
        ),
        "pdf": (
            "Content source for this run: a PDF file. Read the PDF for the pictures and any text. "
            "An item may instead supply written analyzed_content, an audio file, or a video file. "
            "If the source is audio, use the speech in the recording. "
            "If the source is video, use the spoken words, not the pictures. "
            "This run uses the PDF."
        ),
        "audio": (
            "Content source for this run: an audio file. The material is the speech in that recording. "
            "Use what is spoken. Do not treat it as a written article or a PDF. "
            "An item may instead supply written analyzed_content, a PDF, or a video whose content is its spoken words. "
            "This run uses the audio.\n"
            + timing
        ),
        "video": (
            "Content source for this run: a video file. The material is the speech in that video. "
            "Use the spoken words. Do not use the pictures as the script. "
            "An item may instead supply written analyzed_content, a PDF, or an audio recording. "
            "This run uses the video.\n"
            + timing
        ),
        "transcript": (
            "Content source for this run: the written transcript of an audio or video recording, "
            "given in Reference Content. The recording itself is not attached. "
            "Every media item is worked from its transcript.\n"
            "How to read the transcript:\n"
            "- Every line is one sentence. It starts with its start time [hh:mm:ss.s] "
            "(hours:minutes:seconds.tenths) on the recording.\n"
            "- A speaker mark such as <1> or <2> comes right after the time, only on the sentence where "
            "the speaker changes. A sentence without a mark is spoken by the same person as the sentence before it. "
            "The first line is always <1>. There are at most 4 speakers.\n"
            "Scenes from the transcript:\n"
            "- Group whole sentences into scenes. A scene never cuts a sentence. One scene is one relatively "
            f"independent, complete story fragment (a story moment, one exchange, or one point being made). "
            f"Each scene is {lo} to {hi} seconds. "
            f"A piece shorter than {lo} seconds stays with the neighboring piece. "
            f"A piece longer than {hi} seconds is split at a sentence end. "
            f"If the matter turns and the piece is already longer than {lo} seconds, start a new scene.\n"
            "- Walk down the transcript and start a new scene where a story fragment or a point is finished, where a "
            "question has been answered, or where the matter turns. That sentence start is the next scene's start.\n"
            "- A scene's \"start\" is the start time of its first sentence. Its \"end\" is the start time of the "
            "first sentence of the next scene, so each scene's end equals the next scene's start. "
            "The first scene starts at 0.00. The last scene ends at N, the Recording length.\n"
            "- Write start and end in seconds with two decimal places: convert [hh:mm:ss.s] to seconds "
            "(for example [00:01:15.4] is 75.40). Take these numbers from the transcript times. Do not guess them.\n"
            "Speakers in the scenes:\n"
            "- Do not write, rewrite, shorten, or paraphrase the spoken words. Leave \"speaking\" as an empty string. "
            "After you return, the program copies the transcript sentences between this scene's start and end, "
            "word for word, with the transcript's own <N> marks. Any speaking text you write is discarded.\n"
            "- Your only job for the speech is the cut: start and end must be sentence start times from the transcript, "
            "so the copied sentences are exactly the ones that belong in the scene.\n"
            "- The 10-second dialogue budget does not apply to this run. Do not condense the speech. "
            f"The scene length for this run is {lo} to {hi} seconds.\n"
            "- The actor list of each scene follows the transcript speaker numbers of the sentences in that scene. "
            "Place N in the actor list is the person marked <N>: <1> is the first entry, <2> the second, "
            "<3> the third, and so on. Look at the highest transcript speaker number among the sentences in this scene; "
            "the actor list must have that many entries, in order, so every <N> that appears points to the right person. "
            "If a scene uses only <2>, the actor list still has place 1 (the person who is <1> in the transcript) "
            "and place 2. Name each person by this prompt's own actor rules (for example the host and the guests), "
            "and a person keeps the same place in every scene.\n"
            "The episode rules of this prompt are not changed by any of this. "
            "This run uses the transcript.\n"
            + timing
        ),
    }
    names = {
        "transcript": "the transcript",
        "pdf": "the PDF",
        "audio": "the audio recording",
        "video": "the video",
    }
    notes["image"] = (
        "Content source for this run: one attached image (the item's cover image). "
        "Read the picture for the people, the place, any text and the steps or sections it shows. "
        "This run uses the image."
    )
    note = notes.get(kind) or notes["analyzed"]
    if kind in names:
        prompt = prompt.replace("analyzed_content", names[kind])
    return prompt.rstrip() + "\n\n" + note + "\n"


def _image_material_override(video_detail: dict) -> str:
    """材料选「封面图片」时 ``{content}`` 的说明（图片本身作为附件发给 LLM）。"""
    img = _find_gen_video_webp_for_row(video_detail) if isinstance(video_detail, dict) else ""
    name = os.path.basename(img) if img else "(none)"
    return (
        f"The content is the attached image ({name}). Read the picture itself: its people, place, "
        "any text and the steps or sections it shows. Build the scenes from what the image shows."
    )


def _pdf_scene_generation_instruction(prompt_label: str, page_count: int, mode: str) -> str:
    """选 PDF 时加在每一条场景提示词上，只说页数和场数，不逐页罗列。"""
    label = (prompt_label or "").strip()
    n = max(0, int(page_count))
    line = (
        f"The PDF has {n} pages. It may contain pictures and a little text. "
        "Read the PDF for the content. Use this prompt's scene JSON fields. "
        "When you write actor, take the name from the picture or the words, "
        "and take the age band from how the person looks: kids, youth, teenager, mature, or senior. "
        "Do not write an age number. The same person keeps one age band."
    )
    line += (
        f" One scene per page, in page order: exactly {n} scenes. "
        "Do not merge two pages, do not split one page, do not add a scene, do not drop one. "
        "The scene count equals the page count. Scene k is page k of this PDF, so the array order is the page order. "
        "A page with nobody in it still gets its scene (an empty actor is allowed). Every scene's speaking, visual and "
        "actor follow the narration mode rules of this prompt."
    )
    if config_channel.is_series_label(label):
        line += (
            " The program frame (the host's opening and closing, the remedy) "
            "is carried inside the scenes of the pages it belongs to. It does not get extra scenes."
        )
    return line
