"""
Reusable Project Configuration Manager Module

This module provides classes for managing project configurations and 
providing a GUI for project selection. Can be used across multiple applications.
"""

import tkinter as tk
import tkinter.ttk as ttk
import tkinter.messagebox as messagebox
import tkinter.scrolledtext as scrolledtext
import os
import re
import json
import glob
import copy
import base64
from datetime import datetime
import config
from utility.story_list_store import find_story_row
import config_prompt
import utility.llm_api as llm_api
from utility.llm_api import LLMApi
from utility.file_util import safe_copy_overwrite, safe_remove, safe_clipboard_json_copy
from utility.tags_text import parse_tags_list

def _story_value_nonempty(sv) -> bool:
    if sv is None:
        return False
    if isinstance(sv, str):
        return bool(sv.strip())
    if isinstance(sv, list):
        return len(sv) > 0
    if isinstance(sv, dict):
        return len(sv) > 0
    return True


def _normalize_scene_dict_entry(item) -> dict | None:
    """单条 scene JSON：保留 LLM 返回的全部字段。"""
    if not isinstance(item, dict):
        return None
    out: dict = {}
    for k, v in item.items():
        if isinstance(v, str):
            sv = v.strip()
            if sv:
                out[k] = sv
        elif v is not None:
            out[k] = v
    if not out:
        return None
    project_manager.normalize_scene_content_item_for_workflow(out)
    heading = caption_from_scene_content_item(out)
    body = (out.get("visual") or out.get("content") or "").strip()
    speak_action = (out.get("speak_action") or "").strip()
    actor = (out.get("actor") or "").strip()
    if not heading and not body and not speak_action and not actor:
        return None
    return out


def publish_scene_source_text(scene_content) -> str:
    """发布描述素材：全部 scene 条目的 ``voiceover`` + ``speaking``。"""
    if not isinstance(scene_content, list):
        return ""
    parts: list[str] = []
    for e in scene_content:
        if not isinstance(e, dict):
            continue
        lines: list[str] = []
        for key in ("speak_action",):
            v = (e.get(key) or "").strip()
            if v:
                lines.append(v)
        if lines:
            parts.append("\n".join(lines))
    return "\n\n".join(parts)


def video_detail_narrative_heading(video_detail: dict) -> str:
    """首条叙事标题：``scene_content`` 首场景 ``caption``。"""
    if not isinstance(video_detail, dict):
        return ""
    sc = video_detail.get("scene_content")
    if isinstance(sc, list) and sc and isinstance(sc[0], dict):
        return caption_from_scene_content_item(sc[0])
    return ""


def publish_description_source_text(video_detail: dict) -> str:
    """发布描述默认素材：``scene_content``。"""
    if not isinstance(video_detail, dict):
        return ""
    sc = video_detail.get("scene_content")
    if isinstance(sc, list) and sc:
        return publish_scene_source_text(sc)
    return ""


def narrative_text_from_config(cfg: dict) -> str:
    """从 ``PROJECT_CONFIG`` 或绑定的频道列表行读取 remix / YouTube 用文本。"""
    if not isinstance(cfg, dict):
        return ""
    sc = cfg.get("scene_content")
    if isinstance(sc, list) and sc:
        text = publish_scene_source_text(sc)
        if text:
            return text

    row = load_video_detail_row_for_config(cfg)
    if isinstance(row, dict):
        sc_row = row.get("scene_content")
        if isinstance(sc_row, list) and sc_row:
            text = publish_scene_source_text(sc_row)
            if text:
                return text
        summary = (row.get("summary") or "").strip()
        if summary:
            return summary
    return ""


def project_topic_list_json_path(cfg: dict) -> str:
    """由 ``project_profile`` 的 ``channel`` + ``topic_category`` 解析目标主题分表 list JSON 路径。"""
    if not isinstance(cfg, dict):
        return ""
    ch = (cfg.get("channel") or "").strip()
    tc = (cfg.get("topic_category") or "").strip()
    if not ch or not tc:
        return ""
    return topic_category_list_json_path(ch, tc)


def find_list_row_index_by_pid(list_path: str, wanted_pid: str) -> int:
    """在指定 list JSON 中按 ``list_json_row_workflow_pid`` 查找行下标。"""
    wanted_pid = (wanted_pid or "").strip()
    if not wanted_pid or not list_path or not os.path.isfile(list_path):
        return -1
    try:
        with open(list_path, "r", encoding="utf-8") as f:
            arr = json.load(f)
    except (OSError, json.JSONDecodeError):
        return -1
    if not isinstance(arr, list):
        return -1
    from utility.story_projects import row_owns_pid

    for idx, item in enumerate(arr):
        if not isinstance(item, dict):
            continue
        if row_owns_pid(item, wanted_pid):
            return idx
    return -1


def load_video_detail_row_for_config(cfg: dict) -> dict | None:
    """在目标主题分表（``channel`` + ``topic_category``）中按 ``list_json_row_workflow_pid`` 定位 video detail。"""
    if not isinstance(cfg, dict):
        return None
    lp = project_topic_list_json_path(cfg)
    file_pid = (cfg.get("pid") or "").strip()
    if not lp or not file_pid or not os.path.isfile(lp):
        return None
    try:
        with open(lp, "r", encoding="utf-8") as f:
            arr = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(arr, list):
        return None
    for item in arr:
        if not isinstance(item, dict):
            continue
        if list_json_row_workflow_pid(item) == file_pid:
            return item
    return None


def find_project_topic_list_row(cfg: dict) -> tuple[str, int, dict | None]:
    """返回 ``(list_path, index, row)``；未找到时 ``index`` 为 ``-1``、``row`` 为 ``None``。"""
    if not isinstance(cfg, dict):
        return "", -1, None
    lp = project_topic_list_json_path(cfg)
    file_pid = (cfg.get("pid") or "").strip()
    if not lp or not file_pid:
        return lp, -1, None
    try:
        with open(lp, "r", encoding="utf-8") as file:
            rows = json.load(file)
        row = find_story_row(rows, pid=file_pid) if isinstance(rows, list) else None
        if row is not None:
            return lp, next(i for i, value in enumerate(rows) if value is row), row
    except (OSError, ValueError):
        pass
    return lp, -1, None


def _edit_project_list_row(cfg, edit):
    path = project_topic_list_json_path(cfg)
    pid = str((cfg or {}).get("pid") or "").strip()

    def update(rows):
        row = find_story_row(rows, pid=pid)
        if row is None:
            raise ValueError("No unique project row found")
        edit(row)

    try:
        config.edit_channel_list_json(path, update)
    except (OSError, ValueError) as exc:
        return False, path, str(exc)
    return True, path, ""


def save_list_row_summary_for_config(cfg: dict, summary: str) -> tuple[bool, str, str]:
    text = (summary or "").strip()
    if isinstance(cfg, dict):
        cfg["summary"] = text
    return save_list_row_fields_for_config(cfg, {"summary": text})


# 下一次「新建项目」要用的名称。不改故事的 title，也不改已经有的项目。
# 创建成功后由新建流程用掉并删掉。
PENDING_PROJECT_TITLE_KEY = "project_title"


def save_list_row_fields_for_config(cfg: dict, updates: dict) -> tuple[bool, str, str]:
    return _edit_project_list_row(cfg, lambda row: row.update(updates or {}))


def apply_project_name_to_row(row: dict, name: str, pid: str = "") -> None:
    """只改项目名，不改故事名（外层 ``title``）。

    这一行已经有项目时，改 ``project_profile.video_title``（魔法工作流里手工改名）。
    还没有项目时，记在 ``project_title``，等新建项目再用。
    """
    name = (name or "").strip()
    if not isinstance(row, dict) or not name:
        return
    row.pop("video_title", None)
    pid = str(pid or "").strip()
    if pid:
        changed = False
        prof = row.get(PROJECT_PROFILE_KEY)
        if isinstance(prof, dict) and str(prof.get("pid") or "") == pid:
            prof["video_title"] = name
            changed = True
        for item in row.get("projects") or []:
            if isinstance(item, dict) and str(item.get("pid") or "") == pid:
                item["video_title"] = name
                changed = True
        if changed:
            row.pop(PENDING_PROJECT_TITLE_KEY, None)
        return
    prof = row.get(PROJECT_PROFILE_KEY)
    if isinstance(prof, dict) and prof:
        prof["video_title"] = name
        row.pop(PENDING_PROJECT_TITLE_KEY, None)
    else:
        row[PENDING_PROJECT_TITLE_KEY] = name


def save_list_row_project_name_for_config(cfg: dict, name: str) -> tuple[bool, str, str]:
    """把项目名称写回本项目在主题分表里那一行（``project_profile.video_title``）并保存。不改故事的 ``title``。

    同时把 ``cfg["video_title"]``（通常是 ``PROJECT_CONFIG``）改成新名称，以后 ``save_project_config``
    同步 ``project_profile`` 时不会改回旧名。返回 ``(ok, list_path, error)``。
    """
    name = (name or "").strip()
    if not name:
        return False, "", "名称是空的"
    if isinstance(cfg, dict):
        cfg["video_title"] = name
    file_pid = str((cfg or {}).get("pid") or "").strip()
    return _edit_project_list_row(cfg, lambda row: apply_project_name_to_row(row, name, file_pid))


def _jsonish_preview_fragment(val, max_len: int = 200) -> str:
    """将字符串 / dict / list 压成单行预览（截断）。"""
    if val is None:
        return ""
    if isinstance(val, str):
        s = val.strip()
    elif isinstance(val, (dict, list)):
        try:
            s = json.dumps(val, ensure_ascii=False)
        except TypeError:
            s = str(val)
    else:
        s = str(val)
    return s[:max_len] + ("…" if len(s) > max_len else "")


def _raw_story_preview_text(story_result) -> str:
    """RAW 区预览：优先 analyzed_content，其次 scene_content，再次 content。"""
    if isinstance(story_result, dict):
        if _story_value_nonempty(story_result.get("analyzed_content")):
            return _jsonish_preview_fragment(story_result.get("analyzed_content"))
        if _story_value_nonempty(story_result.get("scene_content")):
            return _jsonish_preview_fragment(story_result.get("scene_content"))
    return ""


def caption_from_scene_content_item(item: dict) -> str:
    """场景 dict 标题行：``caption``。"""
    if not isinstance(item, dict):
        return ""
    cap = item.get("caption")
    if cap is not None and str(cap).strip():
        return str(cap).strip()
    return ""


def normalize_scene_content_item_for_workflow(item: dict) -> None:
    if not isinstance(item, dict):
        return
    cap = item.get("caption")
    if cap is None or not str(cap).strip():
        cap = (
            item.pop("title", None)
            or item.pop("Title", None)
        )
    else:
        item.pop("title", None)
        item.pop("Title", None)
    if cap is not None and str(cap).strip():
        item["caption"] = str(cap).strip()

    story = item.pop("story", None)
    if not story:
        story = item.get("visual", None)
    if story:
        item["visual"] = story

    item.pop("narrator", None)



# Series · Story Act：场景内容在 ``story_content``（只演不说），speaking 留空，所以不会做 TTS。
# 本场内容的「讲话」框显示 / 编辑的就是这一栏。
def scene_is_story_act(scene) -> bool:
    return (
        isinstance(scene, dict)
        and bool(str(scene.get("story_content") or "").strip())
        and not str(scene.get("speak_action") or "").strip()
    )


def speaking_box_text(scene) -> str:
    """讲话动作框：只读 speak_action。"""
    if not isinstance(scene, dict):
        return ""
    return str(scene.get("speak_action") or "")


def store_speaking_box_text(scene, text: str) -> None:
    """讲话动作框写回 speak_action。"""
    if not isinstance(scene, dict):
        return
    scene["speak_action"] = (text or "").strip()
    scene.pop("speaking", None)


def title_from_scene_content(scene_content) -> str:
    """从 ``scene_content`` list 取首场景 ``caption``。"""
    if not isinstance(scene_content, list) or not scene_content:
        return ""
    first = scene_content[0]
    if isinstance(first, dict):
        return caption_from_scene_content_item(first)
    return ""


def _raw_content_valid_for_create(ac) -> bool:
    """``analyzed_content`` 为非空纯文本。"""
    return bool(ac.strip())


# ---------------------------------------------------------------------------
# Channel soul（三层：根本层 soul_core.md/soul.md + category + subtype）
# 只生成「精简摘要」，作为幕后视角注入场景提示词；不整份倾倒 md 文件。
# ---------------------------------------------------------------------------
SOUL_ROOT_FILES = ("soul_core.md", "soul.md")
SOUL_ROOT_MAX_CHARS = 700
SOUL_CATEGORY_SECTIONS = ("核心观念", "分析方法", "避免")
SOUL_CATEGORY_MAX_CHARS = 700
SOUL_SUBTYPE_SECTIONS = ("核心观念", "分析方法", "独到技能")
SOUL_SUBTYPE_MAX_CHARS = 500
SOUL_DIGEST_MAX_CHARS = 2000  # 三层合计上限（字符）


def _soul_md_sections(md_text: str) -> dict:
    """按 ``## 标题`` 切分 soul md，返回 {标题: 正文}。"""
    out, cur, buf = {}, None, []
    for line in (md_text or "").splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            if cur is not None:
                out[cur] = "\n".join(buf).strip()
            cur, buf = m.group(1).strip(), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out[cur] = "\n".join(buf).strip()
    return out


def _soul_plain(text: str) -> str:
    """去掉 markdown 装饰与引用行，压成紧凑的要点文本。"""
    lines = []
    for line in (text or "").splitlines():
        s = line.strip()
        if not s or s.startswith(">") or s.startswith("#") or s == "---":
            continue
        s = re.sub(r"\*\*|__|`", "", s)
        s = re.sub(r"^[-*●]\s*", "- ", s)
        lines.append(s)
    return "\n".join(lines)


def _soul_clip(text: str, limit: int) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    nl = cut.rfind("\n")
    cut = (cut[:nl] if nl > limit * 0.5 else cut).rstrip()
    lines = cut.split("\n")
    while lines and re.match(r"^\[.+\]$", lines[-1].strip()):
        lines.pop()  # 不留下没有正文的小节标题
    return "\n".join(lines).rstrip() + " …"


def _soul_pick(md_text: str, wanted: tuple, limit: int) -> str:
    secs = _soul_md_sections(md_text)
    parts = []
    for key in wanted:
        body = next((v for k, v in secs.items() if k.startswith(key)), "")
        body = _soul_plain(body)
        if body:
            parts.append(f"[{key}]\n{body}")
    return _soul_clip("\n".join(parts), limit)


def _soul_root_digest(channel_path: str) -> str:
    soul_dir = config.channel_soul_dir_abs(channel_path)
    for name in SOUL_ROOT_FILES:
        p = os.path.join(soul_dir, name)
        if os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    return _soul_clip(_soul_plain(f.read()), SOUL_ROOT_MAX_CHARS)
            except Exception:
                return ""
    return ""


def build_soul(channel, topic_category, topic_subtype, max_chars: int | None = None,
               short_story: bool = False):
    """返回 (soul_digest, topic_choices, topic_categories, tag_features_map)。

    soul_digest = 根本层精简 + category(核心观念/分析方法/避免) + subtype(核心观念/分析方法/独到技能)，
    合计不超过 ``max_chars``（默认 ``SOUL_DIGEST_MAX_CHARS``）；超额时优先保留 subtype，其次 category，最后根本层。subtype 缺失时为 根本层 + category；
    频道没有 soul 目录时为空串。
    """
    channel_path = config.get_channel_path(config.get_channel_id(channel)) if channel else None
    topic_choices, topic_categories, tag_features_map = config.load_topics(channel)
    if not channel_path or not os.path.isdir(config.channel_soul_dir_abs(channel_path)):
        return '', topic_choices, topic_categories, tag_features_map

    topic_category = (topic_category or '').strip()
    topic_subtype = (topic_subtype or '').strip()

    category_soul = subtype_soul = ''
    for topic in topic_choices:
        if not isinstance(topic, dict):
            continue
        cat = topic.get('topic_category') or topic.get('category') or ''
        if cat.strip() != topic_category:
            continue
        cat_spec = topic.get('soul') or ''
        if cat_spec:
            category_soul = _soul_pick(_load_soul_content(channel_path, cat_spec),
                                       SOUL_CATEGORY_SECTIONS, SOUL_CATEGORY_MAX_CHARS)
        if topic_subtype:
            for st in topic.get('topic_subtypes') or []:
                if isinstance(st, dict) and (st.get('topic_subtype') or '').strip() == topic_subtype:
                    sub_spec = st.get('soul') or ''
                    if sub_spec:
                        subtype_soul = _soul_pick(_load_soul_content(channel_path, sub_spec),
                                                  SOUL_SUBTYPE_SECTIONS, SOUL_SUBTYPE_MAX_CHARS)
                    break
        break

    if not (category_soul or subtype_soul):
        # 没有匹配到分类：不注入（避免只有根本层的“空洞说教”）
        return '', topic_choices, topic_categories, tag_features_map

    budget = max_chars if max_chars else SOUL_DIGEST_MAX_CHARS
    if short_story:
        # 短故事：只保留最具体的一层（有 subtype 用 subtype，否则只用 category），不带根本层
        if subtype_soul:
            digest = f"<subtype lens: {topic_subtype}>\n" + _soul_clip(subtype_soul, budget)
        else:
            digest = f"<category lens: {topic_category}>\n" + _soul_clip(category_soul, budget)
        return digest, topic_choices, topic_categories, tag_features_map
    blocks = {}
    # 预算分配顺序：最具体的 subtype → category → 根本层
    for key, head, body in (
        ("sub", f"<subtype lens: {topic_subtype}>\n", subtype_soul),
        ("cat", f"<category lens: {topic_category}>\n", category_soul),
        ("root", "<base stance>\n", _soul_root_digest(channel_path)),
    ):
        room = budget - len(head) - 2
        if body and room >= 80:
            text = head + _soul_clip(body, room)
            blocks[key] = text
            budget -= len(text) + 2
    digest = "\n\n".join(blocks[k] for k in ("root", "cat", "sub") if k in blocks)
    return digest, topic_choices, topic_categories, tag_features_map


SOUL_BLOCK_RULES = """*** CORE-INSIGHT (background lens, NOT content) ***
The notes below are this channel's private lens. They are NOT source material and NOT a script.
    ** {primary}
    ** Use the lens only silently, to choose what to notice, how to interpret it, what to emphasize, the tone ({tone}) and where it heads ({direction}).
    ** Never quote, name or paraphrase the lens: no terms, metaphors, labels, headings, or slogans from it may appear in the output. A viewer must not be able to tell these notes exist.
    ** Do not add sermons, value statements or lessons that the source itself does not support. If the lens does not fit this source, ignore it; the source always wins.
    ** Let this source's own specifics drive the structure, scenes, examples and ending, so every program is different. Do not reuse a fixed arc or stock phrases.
    ** The lens never changes the template's format, JSON schema, scene count or roles. Output language stays {language}.{faith_rule}
--- lens (do not output) ---
{digest}
--- end lens ---"""

SOUL_BLOCK_RULES_SHORT = """*** CORE-INSIGHT (background lens, NOT content) ***
    ** {primary_short} The lens below only silently shapes interpretation, emphasis, tone ({tone}) and direction; ignore it if it does not fit.
    ** Never quote or name its terms, metaphors or labels. No sermons or lessons the source does not support. Let this source's specifics shape the structure.
    ** Keep the template's format, JSON schema and roles. Output language: {language}.{faith_rule}
--- lens (do not output) ---
{digest}
--- end lens ---"""

# 各频道在 CORE-INSIGHT 规则里的措辞（按 channel_id）；未列出的频道用 _default。
SOUL_CHANNEL_STYLE = {
    "_default": dict(
        primary="The story/reference above is the primary content. Tell THAT story explicitly, concretely and naturally: its people, events, words and turns.",
        primary_short="The story above is the content; tell it concretely.",
        tone="the channel's own voice",
        direction="where the story naturally leads",
        faith=False,
    ),
    "counseling": dict(
        tone="warm, non-judgmental, clear",
        direction="a small, real next step",
        faith=True,
    ),
    "comic": dict(
        tone="a vivid storyteller: suspense, rhythm, living characters",
        direction="a satisfying turn and a lingering ending",
    ),
    "flylink": dict(
        primary="The document/reference above is the primary content. Present ITS facts, figures, cases and claims accurately and concretely; never add facts, numbers or customers it does not contain.",
        primary_short="The document above is the content; present its facts accurately and add none.",
        tone="clear, credible, evidence-based, never hype",
        direction="a clear, concrete next step for the audience",
    ),
    "music_story": dict(
        primary="The story/reference above is the primary content and the song's source. Keep its specific emotions, images and turns recognizable, expressed through imagery and mood rather than retold line by line.",
        primary_short="The story above is the song's source; keep its specific emotions and images recognizable, through imagery rather than retelling.",
        tone="imagistic, emotional, restrained, never preachy",
        direction="the song's emotional arc",
    ),
}

_SOUL_FAITH_RULE_ON_SHORT = "Faith story: faith language only as its people use it; no preaching."
_SOUL_FAITH_RULE_OFF_SHORT = "Not a Faith story: no religious language."

_SOUL_FAITH_RULE_ON = "This story is in the Faith category: faith language may be used, but only as the story's own people use it; do not preach or add doctrine."
_SOUL_FAITH_RULE_OFF = "This story is NOT in the Faith category: use no religious or faith language at all; express any underlying values only as ordinary human dignity, limits, growth and response."


def _soul_channel_style(channel) -> dict:
    try:
        cid = config.get_channel_id(channel) if channel else ""
    except Exception:
        cid = channel or ""
    style = dict(SOUL_CHANNEL_STYLE["_default"])
    style.update(SOUL_CHANNEL_STYLE.get(cid) or SOUL_CHANNEL_STYLE.get(channel or "") or {})
    return style


SOUL_MIN_CHARS = 600  # 故事很短时 soul 摘要的下限
SOUL_SHORT_STORY_CHARS = 800  # 故事短于此：只注入最具体一层 + 精简规则


def build_soul_prompt_block(channel, topic_category, topic_subtype, language: str = "",
                            story_chars: int | None = None) -> str:
    """场景生成提示词末尾追加的幕后 soul 块；无 soul 时返回空串。

    ``story_chars``：故事正文长度。摘要不超过故事长度（夹在 SOUL_MIN_CHARS..SOUL_DIGEST_MAX_CHARS），
    避免短故事被 soul 淹没。规则措辞按频道取 ``SOUL_CHANNEL_STYLE``；信仰规则只用于设置了 faith 的频道。
    """
    cap = SOUL_DIGEST_MAX_CHARS
    if story_chars is not None:
        cap = max(SOUL_MIN_CHARS, min(SOUL_DIGEST_MAX_CHARS, int(story_chars)))
    try:
        short = story_chars is not None and int(story_chars) < SOUL_SHORT_STORY_CHARS
        digest, _, _, _ = build_soul(channel, topic_category, topic_subtype, max_chars=cap,
                                     short_story=short)
    except Exception as e:
        print(f"⚠️ build_soul 失败，跳过 soul 注入: {e}")
        return ""
    if not digest:
        return ""
    st = _soul_channel_style(channel)
    faith_rule = ""
    if st.get("faith"):
        is_faith = (topic_category or "").strip().lower().startswith("faith")
        if short:
            faith_rule = " " + (_SOUL_FAITH_RULE_ON_SHORT if is_faith else _SOUL_FAITH_RULE_OFF_SHORT)
        else:
            faith_rule = "\n    ** " + (_SOUL_FAITH_RULE_ON if is_faith else _SOUL_FAITH_RULE_OFF)
    tpl = SOUL_BLOCK_RULES_SHORT if short else SOUL_BLOCK_RULES
    return tpl.format(
        primary=st["primary"],
        primary_short=st["primary_short"],
        tone=st["tone"],
        direction=st["direction"],
        language=(language or "the requested language"),
        faith_rule=faith_rule,
        digest=digest,
    )


PROJECT_CONFIG = None

# 欢迎屏选择的旁白 narrator，供 YT → RAW 启动新项目 等路径复用（与 config_prompt.NARRATOR 一致）
def project_narrator() -> str:
    """整部片子的讲员，只记在项目上，不跟某一场走。"""
    pc = PROJECT_CONFIG if isinstance(PROJECT_CONFIG, dict) else {}
    return (pc.get("narrator") or LAST_NARRATOR or "").strip()


_ACTOR_AGE = {
    "kids": "kids",
    "kid": "kids",
    "child": "kids",
    "children": "kids",
    "teenager": "teenager",
    "teen": "teenager",
    "youth": "youth",
    "young": "youth",
    "mature": "mature",
    "middle": "mature",
    "middle-aged": "mature",
    "adult": "mature",
    "senior": "senior",
    "elder": "senior",
    "old": "senior",
}


def _actor_voice_names() -> set:
    try:
        return {x.strip() for x in config.narrator_person_options() if (x or "").strip()}
    except Exception:
        return set()


def _actor_segments(text: str) -> list:
    raw = _normalize_host_alias(text).replace("；", "|").replace(";", "|")
    return [p.strip() for p in raw.split("|") if p.strip() and p.strip() != "没主持人"]


# 讲员的别名（繁体 / 旧称），判断与显示前统一成「讲员」。
HOST_ALIASES = ("讲员", "講員", "主持人")


def _normalize_host_alias(text: str) -> str:
    return (text or "").replace("講員", "讲员")


def _strip_actor_label(part: str) -> str:
    """去掉前缀标签；「人物2：讲员：…」这类叠加的标签也一并去掉。t280: 新写法讲员前面的「H 」也去掉。"""
    text = _normalize_host_alias(part).strip()
    while True:
        new = re.sub(r"^(?:(?:人物\s*\d*|讲员)\s*[：:]|H(?=\s))\s*", "", text).strip()
        if new == text:
            return new
        text = new


def split_actor_motion(body: str) -> tuple[str, str]:
    """Separate identity and scene notes, including consecutive notes."""
    from utility.actor_edit_fields import split_actor_edit_body

    return split_actor_edit_body(body)


ACTOR_ABSENT = "不出现"


def actor_is_absent(body: str) -> bool:
    """没有名字、背景、不出现：这个人不进画面，也不说话。"""
    base, _motion = split_actor_motion(body or "")
    return base.strip() in ("", ACTOR_ABSENT, "背景")


def actor_body_with_default_age(body: str) -> str:
    """收成 性别/年龄段/民族，有名字就放在最后。不再写具体岁数。"""
    raw, motion = split_actor_motion(body or "")
    if actor_is_absent(raw):
        return _with_actor_motion(raw, motion)
    return _with_actor_motion(_person_body(raw) or raw, motion)


def _with_actor_motion(body: str, motion: str) -> str:
    body = (body or "").strip()
    motion = (motion or "").strip()
    if motion and body:
        return f"{body}（{motion}）"
    return body


def _host_voice_in(part: str, voices: set) -> str:
    body, _motion = split_actor_motion(_strip_actor_label(part))
    found = re.search(r"主持人\s*[（(]\s*([^，,）)]+)", body)
    if found:
        body = found.group(1).strip()
    if body in voices:
        return body
    return ""


def _is_host_segment(part: str, voices: set) -> bool:
    """t280: 新写法 ``H …`` 是讲员；旧写法看标签里有没有 讲员 / 主持人（只看括号说明以外的部分）。"""
    part = (part or "").strip()
    if re.match(r"^H\s", part):
        return True
    base = split_actor_motion(part)[0]
    return any(alias in base for alias in HOST_ALIASES)


def _race_token(token: str) -> str:
    t = (token or "").strip().lower()
    if t in ("english", "western") or "英" in token or "西" in token:
        return "english"
    return "chinese"


def _strip_host_age_number(body: str) -> str:
    """讲员已有年龄段时，去掉末尾的具体岁数。"""
    bits = [b.strip() for b in (body or "").split("/") if b.strip()]
    if len(bits) >= 4 and bits[-1].isdigit() and bits[1].lower() in _ACTOR_AGE:
        return "/".join(bits[:3])
    return (body or "").strip()


def _person_body(part: str) -> str:
    """写成 woman|man / 年龄段 / chinese|english，有名字放在最后。认不出就保留原文。"""
    body, _motion = split_actor_motion(_strip_actor_label(part))
    bits = [b.strip() for b in body.split("/") if b.strip()]
    gender = ""
    if bits:
        head = bits[0].lower()
        if head in ("woman", "female", "girl") or bits[0] in ("女", "女性"):
            gender = "woman"
        elif head in ("man", "male", "boy") or bits[0] in ("男", "男性"):
            gender = "man"
    if not gender or len(bits) < 2:
        return body
    age = ""
    race = ""
    name = ""
    number_age = ""
    for token in bits[1:]:
        low = token.lower()
        if low in _ACTOR_AGE and not age:
            age = _ACTOR_AGE[low]
            continue
        if not race and low in ("chinese", "english", "western"):
            race = _race_token(token)
            continue
        if token.isdigit() and not number_age:
            number_age = _age_number_bucket(token)
            continue
        if not name:
            name = token
    if not age:
        age = number_age or "mature"
    if not race:
        race = "chinese"
    out = f"{gender}/{age}/{race}"
    return f"{out}/{name}" if name else out


_ACTOR_AGE_STEPS = [1] + list(range(5, 81, 5))


def _snap_actor_age(token: str) -> str:
    """年纪收成 1，或 5 到 80 的整五岁。"""
    digits = re.sub(r"\D", "", token or "")
    if not digits:
        return ""
    n = max(1, min(80, int(digits)))
    best = min(_ACTOR_AGE_STEPS, key=lambda step: (abs(step - n), step))
    return str(best)


def _age_number_bucket(token: str) -> str:
    """1–12 小孩，13–19 少年，20–29 青年，30–59 成年，60–80 年长。"""
    digits = re.sub(r"\D", "", token or "")
    if not digits:
        return ""
    n = int(digits)
    if n <= 12:
        return "kids"
    if n <= 19:
        return "teenager"
    if n <= 29:
        return "youth"
    if n <= 59:
        return "mature"
    return "senior"


def resolve_actor_voice(body: str) -> str:
    """把人物描述对到 voices.json 里一定存在的声音。先对前三段，对不上再用年纪。"""
    voices = _actor_voice_names()
    ordered = []
    for name in config.narrator_person_options():
        name = (name or "").strip()
        if name and name not in ordered:
            ordered.append(name)
    if not voices:
        return ""
    base, _motion = split_actor_motion(body or "")
    bits = [b.strip() for b in base.split("/") if b.strip()]
    if base in voices:
        return base
    gender = ""
    if bits:
        head = bits[0].lower()
        if head in ("woman", "female", "girl") or bits[0] in ("女", "女性"):
            gender = "woman"
        elif head in ("man", "male", "boy") or bits[0] in ("男", "男性"):
            gender = "man"
    race = _race_token(bits[2]) if len(bits) >= 3 else "chinese"
    if gender and len(bits) >= 2:
        three = f"{gender}/{bits[1]}/{race}"
        if three in voices:
            return three
    bucket = ""
    if len(bits) >= 2:
        word = bits[1].lower()
        word = _ACTOR_AGE.get(word, word)
        if word in ("kids", "teenager", "youth", "mature", "senior"):
            bucket = word
    if not bucket and len(bits) >= 4 and bits[-1].isdigit():
        bucket = _age_number_bucket(bits[-1])
    if not bucket and len(bits) >= 2 and bits[1].isdigit():
        bucket = _age_number_bucket(bits[1])
    if not bucket:
        bucket = "mature"
    if gender:
        aliases = {
            "kids": ("kids", "teenager", "youth", "mature"),
            "teenager": ("teenager", "youth", "kids", "mature"),
            "youth": ("youth", "teenager", "mature"),
            "mature": ("mature", "youth"),
            "senior": ("senior", "mature"),
        }.get(bucket, ("mature",))
        for age_name in aliases:
            candidate = f"{gender}/{age_name}/{race}"
            if candidate in voices:
                return candidate
        for name in ordered:
            parts = name.split("/")
            if len(parts) >= 3 and parts[0] == gender and parts[-1] == race:
                return name
        for name in ordered:
            if name.startswith(gender + "/"):
                return name
    return ordered[0]


ACTOR_MAX_PRESENT = 4  # 一场的 actor 最多 4 个人（讲员算一个）——每一场的上限，t279 不变
# t279: 人物栏（整个故事的名单，STORY 预览窗）：最多 10 个人物 + 1 个讲员（讲员不算进 10 个）。
# 动态 / 不动态都一样；每一场的 actor 还是最多 4 个人（ACTOR_MAX_PRESENT）。
CAST_MAX_PEOPLE = 10
CAST_MAX_PRESENT = CAST_MAX_PEOPLE + 1
CAST_MAX_PRESENT_DYNAMIC = CAST_MAX_PRESENT  # t272 的旧名字（现在和不动态的人物栏一样大）


def normalize_actor_text(text: str, max_present: int = ACTOR_MAX_PRESENT, max_people: int | None = None) -> str:
    """保留各段原来的先后。人物按出现次序编号，讲员留在原来的位置。max_present：最多留几个人（默认 4 = 一场）；
    max_people：人物最多几个（讲员不算；t279: 人物栏用 normalize_cast_text = 10 个人物 + 1 个讲员）。"""
    voices = _actor_voice_names()
    present = []
    absent = []
    person_n = 0
    seen_host = False
    for part in _actor_segments(text):
        if _is_host_segment(part, voices):
            if seen_host or len(present) >= max_present:
                continue
            seen_host = True
            _base, motion = split_actor_motion(_strip_actor_label(part))
            host = _host_voice_in(part, voices) or _strip_host_age_number(_base)
            if not host or actor_is_absent(host):
                continue
            present.append(f"H {_with_actor_motion(host, motion)}")  # t280: 新写法 H + 空格
            continue
        body = _person_body(part)
        if not body:
            continue
        if actor_is_absent(body):
            absent.append(ACTOR_ABSENT)
            continue
        if len(present) >= max_present or (max_people is not None and person_n >= max_people):
            continue
        person_n += 1
        _pb, note = split_actor_motion(_strip_actor_label(part))  # t158u: 保留（这一场的样子）
        present.append(_with_actor_motion(body, note))  # t280: 人物不写「人物N：」，位置就是第几个人
    return " | ".join(present + absent)


def actor_host_name(text: str) -> str:
    voices = _actor_voice_names()
    for part in _actor_segments(text):
        if _is_host_segment(part, voices):
            raw = _host_voice_in(part, voices) or _strip_actor_label(part)
            return split_actor_motion(raw)[0]
    return ""


def actor_entries(text: str, max_present: int = ACTOR_MAX_PRESENT, max_people: int | None = None) -> list:
    """``[{role, label, body}, ...]``，role 为 person 或 host。"""
    voices = _actor_voice_names()
    rows = []
    person_n = 0
    normalized = normalize_actor_text(text, max_present, max_people)
    for part in _actor_segments(normalized):
        if _is_host_segment(part, voices):
            base, note = split_actor_motion(_strip_actor_label(part))
            rows.append({
                "role": "host",
                "label": "讲员",
                "body": _with_actor_motion(_host_voice_in(part, voices) or base, note),
            })
            continue
        person_n += 1
        rows.append({
            "role": "person",
            "label": f"人物{person_n}",
            "body": _with_actor_motion(_person_body(part), split_actor_motion(_strip_actor_label(part))[1]),  # t158u
        })
    return rows


def normalize_cast_text(text: str) -> str:
    """t279: 人物栏（整个故事的名单）：最多 10 个人物 + 1 个讲员。"""
    return normalize_actor_text(text, CAST_MAX_PRESENT, CAST_MAX_PEOPLE)


def cast_entries(text: str) -> list:
    """t279: 人物栏名单 → ``[{role, label, body}]``（最多 10 个人物 + 1 个讲员）。"""
    return actor_entries(text, CAST_MAX_PRESENT, CAST_MAX_PEOPLE)


def migrate_actor_text(text: str) -> str:
    """t280: 旧写法（人物N： / 人物： / 讲员：）→ 新写法（人物只写 body，讲员 ``H body``）。只改标签，顺序和内容不动。"""
    from utility import actor_format

    return actor_format.migrate(_normalize_host_alias(text or "")) if (text or "").strip() else (text or "")


def migrate_scene_actors(scenes) -> int:
    """t280: 存场景之前把每一场的 actor 改成新写法。返回改了几场（原地改）。"""
    n = 0
    for sc in scenes or []:
        if isinstance(sc, dict) and isinstance(sc.get("actor"), str) and sc["actor"].strip():
            new = migrate_actor_text(sc["actor"])
            if new != sc["actor"]:
                sc["actor"] = new
                n += 1
    return n


def actor_display_id(row) -> str:
    """t279: 给人看的短编号：讲员 = ``H``，人物N = ``N``。只用在界面上；t280: 存的文字是新写法（讲员 ``H …``，人物不带标签），<N> 按位置。"""
    row = row if isinstance(row, dict) else {}
    if row.get("role") == "host":
        return "H"
    m = re.match(r"\s*人物\s*(\d+)", str(row.get("label") or ""))
    return m.group(1) if m else ""


def format_actor_entries(rows: list) -> str:
    """按给定顺序写成 actor 文字（t280 新写法：人物只写 body，讲员写 ``H body``），讲员留在被放到的位置。"""
    out = []
    person_n = 0
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if row.get("role") == "host":
            body = (row.get("body") or "").strip()
            if body and not actor_is_absent(body):
                out.append(f"H {body}")
            continue
        body = (row.get("body") or "").strip()
        if not body:
            continue
        person_n += 1
        out.append(body)
    return " | ".join(out)


def actor_with_host(text: str, voice_name: str) -> str:
    """换讲员时留在原来的位置。原来没有讲员才加到最后。没有名字就从名单里拿掉。"""
    voice_name = (voice_name or "").strip()
    if actor_is_absent(voice_name):
        voice_name = ""
    rows = []
    placed = False
    for row in actor_entries(text):
        if row["role"] == "host":
            if voice_name:
                rows.append({"role": "host", "body": voice_name})
                placed = True
            continue
        rows.append(row)
    if voice_name and not placed:
        rows.append({"role": "host", "body": voice_name})
    return format_actor_entries(rows)


def set_actor_scene_notes(text: str, notes: dict) -> str:
    """t158u: 把 {人物序号: 这一场的样子} 写进 actor 每个人名字后面的括号（替换旧括号）；讲员不动。"""
    rows = actor_entries(text)
    n = 0
    for row in rows:
        if row.get("role") != "person" or actor_is_absent(row.get("body") or ""):
            continue
        n += 1
        note = re.sub(r"[|/（）()\n]+", " ", str((notes or {}).get(n) or "")).strip(" ，,。")
        if note:
            base, _old = split_actor_motion(row.get("body") or "")
            row["body"] = f"{base}（{note[:60]}）"
    return format_actor_entries(rows)


def add_missing_actors(text: str, missing, added: dict, notes: dict = None) -> str:
    """t161u: 讲话里有 <N> 但 actor 里没有第 N 个人 → 按默认格式补上 gender/age/ethnicity/名字（这一场的样子）。
    Strata 没给的就用 woman/youth/chinese/人物N 这类默认值。"""
    rows = actor_entries(text)
    have = len([r for r in rows if r.get("role") == "person" and not actor_is_absent(r.get("body") or "")])
    for n in sorted(int(x) for x in (missing or ())):
        if n <= have:
            continue
        info = (added or {}).get(n) or {}
        clean = lambda s: re.sub(r"[|/（）()\n]+", " ", str(s or "")).strip(" ，,。")
        gender = clean(info.get("gender")).lower()
        gender = gender if gender in ("man", "woman") else ("woman" if gender in ("female", "girl") else "man" if gender in ("male", "boy") else "woman")
        age = _ACTOR_AGE.get(clean(info.get("age")).lower(), "youth")
        eth = clean(info.get("ethnicity")).lower() or "chinese"
        name = clean(info.get("name")) or f"人物{n}"
        look = clean(info.get("look") or (notes or {}).get(n))[:60]
        rows.append({"role": "person", "label": "", "body": f"{gender}/{age}/{eth}/{name}" + (f"（{look}）" if look else "")})
        have += 1
    return format_actor_entries(rows)


def actor_text_for_generation(text: str) -> str:
    """生成时去掉不出现的人。他们不进画面，也不占讲话和旁白。"""
    rows = [row for row in actor_entries(text) if not actor_is_absent(row.get("body") or "")]
    return format_actor_entries(rows)


def active_actor_entries(text: str) -> list:
    return [row for row in actor_entries(text) if not actor_is_absent(row.get("body") or "")]


LAST_NARRATOR = (
    config.narrator_person_options()[0]
    if config.narrator_person_options()
    else ""
)

# 欢迎屏选择的画面风格（与 config.VISUAL_STYLE_OPTIONS 一致）
LAST_VISUAL_STYLE = config.VISUAL_STYLE_OPTIONS[0]


def current_visual_style() -> str:
    """当前画面风格：项目的 visual_style，没有就用上次选的（全局）。用于找按风格分目录的形象图。"""
    pc = PROJECT_CONFIG if isinstance(globals().get("PROJECT_CONFIG"), dict) else {}
    return (
        config.match_visual_style((pc.get("visual_style") or "").strip())
        or (pc.get("visual_style") or "").strip()
        or LAST_VISUAL_STYLE
        or ""
    )

LAST_YT_LANGUAGE = "tw"

# 创建项目时的画面比例。没有上次选择时用竖屏。
LAST_VIDEO_SIZE = "1080x1920"
_VIDEO_SIZE_CHOICES = ("1920x1080", "1080x1920")

# 创建项目时的地域 / 时代，和魔法工作流「全场内容」同一组。没有上次选择时留空。
LAST_SETTING_REGION = ""
LAST_SETTING_ERA = ""
LAST_SCENE_STYLE = ""  # 场景风格，和魔法工作流「Real / Gentle / …」同一组。空 = 不写。


def video_size_pair(width=None, height=None) -> tuple[int, int]:
    """项目里已经写了宽高就用项目的。没有则用上次选择，再没有就是 1080x1920。"""
    try:
        w = int(width)
        h = int(height)
        if w > 0 and h > 0:
            return w, h
    except (TypeError, ValueError):
        pass
    if LAST_VIDEO_SIZE == "1920x1080":
        return 1920, 1080
    return 1080, 1920


def video_size_key(width=None, height=None) -> str:
    """宽高 → "1920x1080"（横屏）或 "1080x1920"（竖屏）。没写宽高就用上次选择。"""
    w, h = video_size_pair(width, height)
    return "1920x1080" if w >= h else "1080x1920"


def remember_video_size(size: str) -> bool:
    """记下画面比例（新建项目窗口和 STORY 窗口共用 YT_tools_prefs 的 video_size）。"""
    global LAST_VIDEO_SIZE
    size = (size or "").strip()
    if size not in _VIDEO_SIZE_CHOICES:
        return False
    LAST_VIDEO_SIZE = size
    try:
        if (config.load_yt_tools_prefs() or {}).get("video_size") != size:
            config.save_yt_tools_prefs({"video_size": size})
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ 画面比例没有记下：{exc}")
    return True


def remember_setting_place(region: str, era: str) -> None:
    """记下地域和时代（STORY 窗口和新建项目共用 YT_tools_prefs）。"""
    global LAST_SETTING_REGION, LAST_SETTING_ERA
    region = (region or "").strip()
    era = (era or "").strip()
    if region not in config_prompt.SETTING_PLACES:
        region = ""
        era = ""
    eras = config_prompt.setting_era_labels(region)
    if era not in eras:
        era = eras[0] if eras else ""
    LAST_SETTING_REGION = region
    LAST_SETTING_ERA = era
    try:
        prefs = config.load_yt_tools_prefs() or {}
        if prefs.get("setting_region") != region or prefs.get("setting_era") != era:
            config.save_yt_tools_prefs({"setting_region": region, "setting_era": era})
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ 地域和时代没有记下：{exc}")


def remember_scene_style(value: str) -> str:
    """记下场景风格（STORY 窗口和新建项目共用）。返回存盘用的值。"""
    global LAST_SCENE_STYLE
    key = config_prompt.normalize_scene_style(value)
    LAST_SCENE_STYLE = key
    try:
        if (config.load_yt_tools_prefs() or {}).get("scene_style") != key:
            config.save_yt_tools_prefs({"scene_style": key})
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ 场景风格没有记下：{exc}")
    return key


LAST_STORY_STYLE = ""


def remember_story_style(value: str) -> str:
    """记下故事风格（全场内容第 4 个选择），新项目默认用它。返回存盘用的值。"""
    global LAST_STORY_STYLE
    key = config_prompt.normalize_story_style(value)
    if not key:
        return ""
    LAST_STORY_STYLE = key
    try:
        if (config.load_yt_tools_prefs() or {}).get("story_style") != key:
            config.save_yt_tools_prefs({"story_style": key})
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ 故事风格没有记下：{exc}")
    return key


def _apply_yt_tools_prefs_to_globals(prefs: dict | None = None) -> dict:
    """用 ``YT_tools_prefs.json`` 覆盖内存中的 LAST_*（若值合法）。"""
    global LAST_NARRATOR, LAST_VISUAL_STYLE, LAST_YT_LANGUAGE, LAST_VIDEO_SIZE
    global LAST_SETTING_REGION, LAST_SETTING_ERA, LAST_SCENE_STYLE, LAST_STORY_STYLE
    prefs = prefs if prefs is not None else config.load_yt_tools_prefs()
    if not prefs:
        return {}

    lang = (prefs.get("language") or "").strip()
    if lang in config.LANGUAGES:
        LAST_YT_LANGUAGE = lang

    vs = config.match_visual_style(prefs.get("visual_style") or "")
    if vs:
        LAST_VISUAL_STYLE = vs

    nar = (prefs.get("narrator") or "").strip()
    narr_opts = config.narrator_person_options()
    if nar and nar in narr_opts:
        LAST_NARRATOR = nar

    size = (prefs.get("video_size") or "").strip()
    if size in _VIDEO_SIZE_CHOICES:
        LAST_VIDEO_SIZE = size

    region = (prefs.get("setting_region") or "").strip()
    if region in config_prompt.SETTING_PLACES:
        eras = config_prompt.setting_era_labels(region)
        era = (prefs.get("setting_era") or "").strip()
        LAST_SETTING_REGION = region
        LAST_SETTING_ERA = era if era in eras else (eras[0] if eras else "")

    LAST_SCENE_STYLE = config_prompt.normalize_scene_style(prefs.get("scene_style"))
    LAST_STORY_STYLE = config_prompt.normalize_story_style(prefs.get("story_style"))

    return prefs


# 启动时恢复上次 YT 工具欢迎屏选择
_apply_yt_tools_prefs_to_globals()

# 频道「热门/视频列表」JSON 里每项的完整工作流配置（替代或并存 *.config）
PROJECT_PROFILE_KEY = "project_profile"

# 落盘写入 project_profile 的键（不含 RAW / 分类 / tags / soul 等）
PROJECT_PROFILE_STORAGE_KEYS = frozenset({
    "channel",
    "channel_prompt",
    "language",
    "narrator",
    "visual_style",
    "dialogue_mode",
    "title_font",
    "story_id",
    "setting_region",
    "setting_era",
    "story_stage",  # t191u: 故事舞台 + 提炼好的概要
    "story_stage_brief",
    "story_stage_visual",
    "story_stage_key",
    "story_stage_source",
    "scene_style",
    "story_style",
    "pid",
    "video_width",
    "video_height",
    "scene_min_length",
    "watermark",
    "headmark",
    "video_title",
    "topic_category",
    "topic_subtype",
    "marker_start",
    "marker_end",
    "actor_voices",
    "final_video_speed",
    "source_media",
    "source_transcript",
    "scene_media_path",
    "scene_media_equal_split",
    "slide_prompt",
    "picture_prompt",
    "video_prompt",
    "project_path",
})

# 列表行外层字段（不落进 project_profile，由 sync_channel_list_item_from_full_config 写入/同步）。
# scene_content 是故事窗的原稿：项目创建时读一次，写成该项目的 scenes.json。
# 之后魔法工作流只改 scenes.json，保存项目配置时不再把场景写回故事。
LIST_ITEM_TOP_PROJECT_KEYS = (
    "analyzed_content",
    "scene_content",
    "scene_source",
    "scene_source_path",
    "scene_source_range",  # t271: PDF 场景生成时用的页范围
    "topic_category",
    "topic_subtype",
    "tags",
    "summary",
    "story_fyi",  # t447u: STORY 窗的内容主题 / FYI，建项目时一起带过去
)

# 生成场景时记下材料。创建 / 重建项目只看这个，不再按「有没有封面、PDF、场数」猜测。
SCENE_SOURCE_TEXT = "text"
SCENE_SOURCE_PDF = "pdf"
SCENE_SOURCE_AUDIO = "audio"
SCENE_SOURCE_VIDEO = "video"
SCENE_SOURCE_INFOGRAPHIC = "infographic"
SCENE_SOURCES = (
    SCENE_SOURCE_TEXT,
    SCENE_SOURCE_PDF,
    SCENE_SOURCE_AUDIO,
    SCENE_SOURCE_VIDEO,
    SCENE_SOURCE_INFOGRAPHIC,
)
SCENE_SOURCE_LABELS = {
    SCENE_SOURCE_TEXT: "文字",
    SCENE_SOURCE_PDF: "PDF",
    SCENE_SOURCE_AUDIO: "音频",
    SCENE_SOURCE_VIDEO: "视频",
    SCENE_SOURCE_INFOGRAPHIC: "信息图",
}


def normalize_scene_source(kind) -> str:
    """不认识的来源按文字：创建项目时用默认图片和 clip，不弹选择窗。"""
    k = str(kind or "").strip().lower()
    return k if k in SCENE_SOURCES else SCENE_SOURCE_TEXT


def scene_source_label(kind) -> str:
    """空字符串表示这条还没记过来源。"""
    raw = str(kind or "").strip()
    if not raw:
        return "未记录（按文字）"
    return SCENE_SOURCE_LABELS.get(normalize_scene_source(raw), "文字")

_LIST_REF_PREFIX = "chanlist:"


def iter_channel_list_json_files():
    """打开/保存项目时只扫描各频道 ``list_by_topic/*.json``。``list/`` 仅保留原始下载。"""
    seen: set[str] = set()
    for cid in list(config.CHANNEL_CONFIG.keys()):
        ch_path = config.get_channel_path(cid)
        list_dir = config.channel_list_by_topic_dir_abs(ch_path)
        if not os.path.isdir(list_dir):
            continue
        for fp in sorted(glob.glob(os.path.join(list_dir, "*.json"))):
            key = os.path.normcase(os.path.normpath(fp))
            if key in seen:
                continue
            seen.add(key)
            yield fp


def encode_list_item_ref(list_path: str, index: int, *, pid: str = "") -> str:
    """Treeview tag：指向列表文件中某一行的项目配置。"""
    raw = json.dumps([os.path.normpath(list_path), pid or int(index)], ensure_ascii=False)
    return _LIST_REF_PREFIX + base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii")


def decode_list_item_ref(tag: str):
    """返回 (list_path, pid 或旧行号) 或 (None, None)。"""
    if not isinstance(tag, str) or not tag.startswith(_LIST_REF_PREFIX):
        return None, None
    try:
        raw = base64.urlsafe_b64decode(tag[len(_LIST_REF_PREFIX) :].encode("ascii")).decode("utf-8")
        path, key = json.loads(raw)
        return os.path.normpath(path), key if isinstance(key, str) else int(key)
    except Exception:
        return None, None


def export_profile_for_storage(cfg: dict) -> dict:
    """写入 list / 文件前去掉仅内存用的 ``_`` 元数据，并保证可 JSON 序列化。"""
    out = {}
    for k, v in (cfg or {}).items():
        if str(k).startswith("_"):
            continue
        try:
            json.dumps(v, ensure_ascii=False)
        except (TypeError, ValueError):
            continue
        out[k] = v
    return out


def migrate_legacy_project_channel_prompt(cfg: dict) -> dict:
    """将旧 ``prompts`` + ``channel_template`` 合并为 ``channel_prompt``。"""
    if not isinstance(cfg, dict):
        return {}
    cp = dict(cfg.get("channel_prompt") or {})
    leg_p = cfg.get("prompts")
    if isinstance(leg_p, dict):
        cp.update(leg_p)
    leg_t = cfg.get("channel_template")
    if isinstance(leg_t, dict):
        cp.update(leg_t)
    if cp:
        cfg["channel_prompt"] = cp
    cfg.pop("prompts", None)
    cfg.pop("channel_template", None)
    cfg.pop("content", None)
    return cp


def attach_project_path(profile: dict) -> dict:
    """在项目资料上记下目录。不创建目录。没有 pid 就不写。"""
    if not isinstance(profile, dict):
        return profile
    pid_text = str(profile.get("pid") or "").strip()
    if not pid_text:
        profile.pop("project_path", None)
        return profile
    channel = str(profile.get("channel") or "").strip() or None
    profile["project_path"] = config.resolve_project_dir(pid_text, channel, create=False)
    return profile


def attach_story_project_paths(row: dict) -> None:
    """当前项目和以前的项目都记下目录。"""
    if not isinstance(row, dict):
        return
    prof = row.get(PROJECT_PROFILE_KEY)
    if isinstance(prof, dict):
        attach_project_path(prof)
    for item in row.get("projects") or []:
        if isinstance(item, dict):
            attach_project_path(item)


def profile_for_list_storage(cfg: dict) -> dict:
    """列表项内 ``project_profile`` 仅存白名单字段（含 topic_category / topic_subtype；不含 RAW / soul）。"""
    base = export_profile_for_storage(cfg or {})
    migrate_legacy_project_channel_prompt(base)
    out = {}
    for k in PROJECT_PROFILE_STORAGE_KEYS:
        if k not in base:
            continue
        v = base[k]
        try:
            json.dumps(v, ensure_ascii=False)
        except (TypeError, ValueError):
            continue
        out[k] = copy.deepcopy(v)
    return attach_project_path(out)


def resolve_soul_for_config(cfg: dict) -> str:
    """不读缓存的 soul：由 channel + topic 动态 ``build_soul``。"""
    if not isinstance(cfg, dict):
        return ""
    ch = (cfg.get("channel") or "").strip()
    tc = (cfg.get("topic_category") or "").strip()
    ts = (cfg.get("topic_subtype") or "").strip()
    if not (ch and tc):
        return ""
    soul, _, _, _ = build_soul(ch, tc, ts)
    return soul if isinstance(soul, str) else ""


def hydrate_config_soul_runtime(cfg: dict) -> None:
    """运行时在 cfg 填入 soul，兼容仍读 cfg['soul'] 的路径；不写回列表 JSON。"""
    if not isinstance(cfg, dict):
        return
    s = resolve_soul_for_config(cfg)
    if s:
        cfg["soul"] = s
    else:
        cfg.pop("soul", None)


def sync_channel_list_item_from_full_config(item: dict, full_cfg_clean: dict) -> None:
    """将 ``export_profile_for_storage`` 后的完整配置写入一行列表：不改变外层 ``title``（保留原视频列表标题）；同步 RAW/分类/tags + 窄 ``project_profile``（含 ``video_title``）。"""
    if not isinstance(item, dict):
        return
    item[PROJECT_PROFILE_KEY] = profile_for_list_storage(full_cfg_clean)
    mirror_story_look(item, full_cfg_clean)
    item.pop("project_id", None)
    item.pop("project_pid", None)
    item.pop("pid", None)
    item.pop("video_title", None)
    fc = full_cfg_clean or {}
    for k in LIST_ITEM_TOP_PROJECT_KEYS:
        # 故事原稿只由故事窗写入。项目配置里的 scene_content 是建项目时的那一份，不能盖掉后来的原稿。
        if k == "scene_content":
            continue
        if k in fc:
            item[k] = copy.deepcopy(fc[k])
    attach_story_project_paths(item)
    file_pid = str((full_cfg_clean or {}).get("pid") or "").strip()
    if file_pid and not list_json_row_id(item):
        item["id"] = file_pid
    sync_list_item_id_and_profile_pid(item)


def list_json_row_id(item: dict) -> str:
    """列表行外层 ``id``：源 YouTube 视频 id，或独立项目行 id（工作流 pid 见 ``project_profile.pid``）。"""
    if not isinstance(item, dict):
        return ""
    return str(item.get("id") or "").strip()


def youtube_watch_id_from_url(url: str) -> str:
    """从 YouTube watch / youtu.be 链接解析 11 位视频 id。"""
    url = (url or "").strip()
    if not url:
        return ""
    m = re.search(r"[?&]v=([a-zA-Z0-9_-]{11})", url)
    if m:
        return m.group(1)
    m = re.search(r"youtu\.be/([a-zA-Z0-9_-]{11})", url)
    if m:
        return m.group(1)
    return ""


def list_row_outer_id_in_watch_url(item: dict) -> bool:
    """外层 ``id`` 是否为 ``url`` 中的 YouTube 视频 id（``?v=`` / ``youtu.be/``）。"""
    if not isinstance(item, dict):
        return False
    vid = list_json_row_id(item)
    if not vid:
        return False
    yid = youtube_watch_id_from_url((item.get("url") or "").strip())
    return bool(yid) and vid == yid


def list_json_row_has_project_profile(item: dict) -> bool:
    if not isinstance(item, dict):
        return False
    pr = item.get(PROJECT_PROFILE_KEY)
    return isinstance(pr, dict) and bool(pr)


def sync_list_item_id_and_profile_pid(item: dict) -> None:
    """规范化 ``gen_video_stem`` / ``localproj:`` url；有项目时 ``project_profile.pid`` 为工作流 pid，源 YouTube 行外层 ``id`` 可不同于 pid。"""
    if not isinstance(item, dict):
        return
    legacy_stem = (item.pop("gen_video_stem", None) or "").strip()
    url = (item.get("url") or "").strip()
    if url.lower().startswith("localproj:"):
        m = re.match(r"localproj:([^:]+):", url, flags=re.IGNORECASE)
        if m and not list_json_row_id(item):
            item["id"] = m.group(1).strip()
        restore = (item.get("cloned_from_url") or "").strip()
        if restore:
            item["url"] = restore
        else:
            item.pop("url", None)
    prof = item.get(PROJECT_PROFILE_KEY)
    if isinstance(prof, dict) and prof:
        pid = str(prof.get("pid") or "").strip()
        outer = list_json_row_id(item)
        if legacy_stem and not outer:
            item["id"] = legacy_stem
            outer = legacy_stem
        if pid and not outer:
            item["id"] = pid
        elif outer and not pid:
            if list_row_outer_id_in_watch_url(item):
                pass
            else:
                prof["pid"] = outer
    elif legacy_stem and not list_json_row_id(item):
        item["id"] = legacy_stem


def list_json_row_workflow_pid(item: dict) -> str:
    """工作流 pid：有 ``project_profile`` 时读 ``project_profile.pid``（外层 ``id`` 可为源 YouTube id）。"""
    if not isinstance(item, dict):
        return ""
    pr = item.get(PROJECT_PROFILE_KEY)
    if isinstance(pr, dict) and pr:
        pid = str(pr.get("pid") or "").strip()
        if pid:
            return pid
        return list_json_row_id(item)
    return ""


# ---------------------------------------------------------------------------
# cover_image 数组支持
# ---------------------------------------------------------------------------

def get_cover_images(item: dict) -> list[str]:
    """读取 cover_image 字段，兼容旧的单值字符串和新的数组格式。

    返回存在的图片路径列表（绝对路径）。空列表表示无封面。
    """
    if not isinstance(item, dict):
        return []
    raw = item.get("cover_image")
    if raw is None:
        return []
    paths: list[str] = []
    if isinstance(raw, str):
        p = raw.strip()
        if p and os.path.isfile(p):
            paths.append(os.path.abspath(p))
    elif isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, str):
                p = entry.strip()
                if p and os.path.isfile(p):
                    paths.append(os.path.abspath(p))
    return paths


def get_primary_cover_image(item: dict) -> str:
    """获取主封面图路径（列表第一张），兼容旧格式。不存在时返回空字符串。"""
    covers = get_cover_images(item)
    return covers[0] if covers else ""


def set_cover_images(item: dict, paths: list[str]) -> None:
    """设置 cover_image 为路径数组。自动去重并保留顺序。"""
    if not isinstance(item, dict):
        return
    seen: set[str] = set()
    cleaned: list[str] = []
    for p in paths or []:
        if not isinstance(p, str):
            continue
        p = p.strip()
        if not p:
            continue
        key = os.path.normcase(os.path.normpath(p))
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(p)
    if cleaned:
        item["cover_image"] = cleaned
    else:
        item.pop("cover_image", None)


# t128u: cover_image 数组「最新在前」（第一张 = 封面）。旧数据按文件修改时间一次性排成最新在前，
# 之后打上这个标记，不再自动排序（保留「设为第一张（封面）」之类的手动顺序）。
COVER_ORDER_KEY = "cover_image_newest_first"


def ensure_cover_newest_first(item: dict) -> bool:
    """旧的 cover_image（按添加先后、最新在后）一次性改成最新在前。返回是否改动了 item。"""
    if not isinstance(item, dict) or item.get(COVER_ORDER_KEY):
        return False
    raw = item.get("cover_image")
    if not isinstance(raw, list) or not raw:
        return False
    paths = [p.strip() for p in raw if isinstance(p, str) and p.strip()]

    def _mtime(p: str) -> float:
        try:
            return os.path.getmtime(p)
        except OSError:
            return 0.0

    # 稳定排序：时间相同（或文件不在）的保持原来先后的反序 = 后加的在前
    ordered = sorted(reversed(paths), key=_mtime, reverse=True)
    item["cover_image"] = ordered
    item[COVER_ORDER_KEY] = True
    return True


def append_cover_image(item: dict, path: str) -> bool:
    """t128u: 新封面放到 cover_image 数组最前面（成为第一张 / 封面）。返回是否成功添加（已存在则跳过）。"""
    if not isinstance(item, dict):
        return False
    p = (path or "").strip()
    if not p:
        return False
    existing = get_cover_images(item)
    key = os.path.normcase(os.path.normpath(p))
    for e in existing:
        if os.path.normcase(os.path.normpath(e)) == key:
            return False
    ensure_cover_newest_first(item)
    existing = get_cover_images(item)
    existing.insert(0, p)
    set_cover_images(item, existing)
    item[COVER_ORDER_KEY] = True
    return True


def migrate_cover_image_to_array(item: dict) -> bool:
    """将旧的单值 cover_image 迁移为数组格式。返回是否进行了迁移。"""
    if not isinstance(item, dict):
        return False
    raw = item.get("cover_image")
    if raw is None:
        return False
    if isinstance(raw, list):
        return False
    if isinstance(raw, str):
        p = raw.strip()
        if p:
            item["cover_image"] = [p]
            return True
        else:
            item.pop("cover_image", None)
            return True
    return False


def resolve_video_detail_cover_media(video_detail: dict) -> dict:
    """从 video detail / 列表行解析封面图、幻灯片 PDF、成片 MP4 绝对路径。

    返回仅含存在文件的键：``cover_image`` / ``slide`` / ``cover_video``。
    """
    out: dict = {}
    if not isinstance(video_detail, dict):
        return out
    try:
        from gui import downloader as _dl

        cover = (_dl._find_gen_video_webp_for_row(video_detail) or "").strip()
        slide = (_dl._find_gen_video_slide_for_row(video_detail) or "").strip()
        video = (_dl._find_gen_video_mp4_for_row(video_detail) or "").strip()
    except Exception as e:
        print(f"⚠️ resolve_video_detail_cover_media: {e}")
        cover = slide = video = ""
        stored_cover = get_primary_cover_image(video_detail)
        from utility.program_media import get_primary_program_media

        stored_slide = get_primary_program_media(video_detail, "slides")
        stored_video = (video_detail.get("video") or "").strip()
        if stored_cover:
            cover = stored_cover
        if stored_slide and os.path.isfile(stored_slide):
            slide = os.path.abspath(stored_slide)
        if stored_video and os.path.isfile(stored_video):
            video = os.path.abspath(stored_video)
    if cover and os.path.isfile(cover):
        out["cover_image"] = os.path.abspath(cover)
    if slide and os.path.isfile(slide):
        out["slide"] = os.path.abspath(slide)
    if video and os.path.isfile(video):
        out["cover_video"] = os.path.abspath(video)
    return out


def hydrate_config_cover_media(cfg: dict, video_detail: dict | None = None) -> None:
    """把 video detail 的封面图 / PDF / 成片路径写入 ``PROJECT_CONFIG``（运行时字段，不进 profile 白名单）。"""
    if not isinstance(cfg, dict):
        return
    row = video_detail if isinstance(video_detail, dict) else None
    if row is None:
        row = load_video_detail_row_for_config(cfg)
    row_known = row is not None  # t271: 找到了列表行（它才是页范围的准信）
    if row is None:
        row = cfg
    media = resolve_video_detail_cover_media(row)
    from utility.program_media import LISTISH_FIELDS, get_primary_program_media
    from utility.scene_image_slots import list_project_cover_images

    # 故事行上的 cover_image 列表（最新在前）原样带进项目配置，不要只留下主封面标量
    covers = list_project_cover_images(project_config=cfg, item=row)
    if not covers and media.get("cover_image"):
        one = str(media.get("cover_image") or "").strip()
        if one and os.path.isfile(one):
            covers = [os.path.abspath(one)]
    if covers:
        set_cover_images(cfg, covers)
    if isinstance(row, dict):
        src = str(row.get("scene_source") or "").strip()
        if src and not str(cfg.get("scene_source") or "").strip():
            cfg["scene_source"] = normalize_scene_source(src)
        src_path = str(row.get("scene_source_path") or "").strip()
        if src_path and not str(cfg.get("scene_source_path") or "").strip():
            cfg["scene_source_path"] = src_path
        if row.get("scene_span_min") is not None and row.get("scene_span_max") is not None:
            cfg["scene_span_min"] = row.get("scene_span_min")
            cfg["scene_span_max"] = row.get("scene_span_max")

    for k, v in media.items():
        if not v:
            continue
        # 不要把 cover_image / slide / 概览 的列表压成单个路径
        if k == "cover_image":
            continue
        if k in LISTISH_FIELDS and isinstance(cfg.get(k), list):
            continue
        cfg[k] = v
    # t267: PDF 的页范围（开始页 / 结束页）跟着带进项目配置（运行时字段）：建项目按 PDF 拆页时只拆选中的页
    if isinstance(row, dict) and isinstance(row.get("pdf_page_ranges"), dict) and row.get("pdf_page_ranges"):
        cfg["pdf_page_ranges"] = copy.deepcopy(row["pdf_page_ranges"])
    elif row_known and isinstance(row, dict) and row is not cfg:
        # t271: 列表行上已经没有页范围（用户把范围改回整份 / 删掉了）→ 清掉配置里残留的旧范围，不然会按旧范围拆
        cfg.pop("pdf_page_ranges", None)
    # 列表行已写 slide 但 gen_video 查找未命中时仍保留已有合法路径
    if not get_primary_program_media(cfg, "slides"):
        stored = get_primary_program_media(row if isinstance(row, dict) else None, "slides") or get_primary_program_media(cfg, "slides")
        if stored and os.path.isfile(stored) and not isinstance(cfg.get("slide"), list):
            cfg["slide"] = os.path.abspath(stored)


# 故事级外观：语言、讲员、画面风格、场景风格、叙事方式、地域/时代、舞台。
# 记在 list_by_topic 那一条故事上。项目打开时从故事读进来；故事还没有的，用项目里已经有的补上。
STORY_LOOK_KEYS = (
    "language",
    "narrator",
    "visual_style",
    "scene_style",
    "story_style",
    "setting_region",
    "setting_era",
    "title_font",
    "story_stage",
    "story_stage_brief",
    "story_stage_visual",
    "story_stage_key",
    "story_stage_source",
)


def _look_text(value) -> str:
    return str(value or "").strip()


def _canon_look(key: str, value) -> str:
    """存进项目时用程序认的写法，避免下拉框对不上、打开后显示成空的。"""
    text = _look_text(value)
    if not text:
        return ""
    if key == "visual_style":
        return config.match_visual_style(text) or text
    if key == "scene_style":
        return config_prompt.normalize_scene_style(text) or text
    if key == "story_style":
        return config_prompt.normalize_story_style(text) or text
    return text


def _look_from_item(item: dict) -> dict:
    """一条故事上的外观。行上的值优先，没有再用它的 project_profile。"""
    if not isinstance(item, dict):
        return {}
    sources = [item]
    profile = item.get(PROJECT_PROFILE_KEY)
    if isinstance(profile, dict):
        sources.append(profile)
    found = {}
    for key in STORY_LOOK_KEYS:
        for src in sources:
            text = _look_text(src.get(key))
            if text:
                found[key] = text
                break
    region = ""
    era = ""
    for src in sources:
        picked = _look_text(src.get("setting_region"))
        if picked:
            region = picked
            era = _look_text(src.get("setting_era"))
            break
    if region:
        found["setting_region"] = region
        found["setting_era"] = era
    return found


def apply_story_row_look(item: dict, cfg: dict) -> bool:
    """故事上已有的外观填进项目。项目里已经有的不覆盖。返回项目有没有因此多出内容。"""
    if not isinstance(cfg, dict):
        return False
    look = _look_from_item(item)
    changed = False
    region = look.get("setting_region") or ""
    if region and not _look_text(cfg.get("setting_region")):
        cfg["setting_region"] = region
        cfg["setting_era"] = look.get("setting_era") or ""
        changed = True
    elif (
        region
        and _look_text(cfg.get("setting_region")) == region
        and not _look_text(cfg.get("setting_era"))
        and look.get("setting_era")
    ):
        cfg["setting_era"] = look["setting_era"]
        changed = True
    for key in ("language", "narrator", "visual_style", "scene_style", "story_style", "title_font"):
        value = _canon_look(key, look.get(key))
        if value and not _look_text(cfg.get(key)):
            cfg[key] = value
            changed = True
    from utility.story_stage import carry

    if not _look_text(cfg.get("story_stage")) and carry(item, cfg):
        changed = True
    return changed


def story_look_needs_mirror(item: dict, cfg: dict) -> bool:
    """项目里有、故事行上还没有的外观，要写回故事。"""
    if not isinstance(item, dict) or not isinstance(cfg, dict):
        return False
    for key in STORY_LOOK_KEYS:
        if _look_text(cfg.get(key)) and not _look_text(item.get(key)):
            return True
    return False


def mirror_story_look(item: dict, cfg: dict) -> None:
    """把项目里非空的外观写到故事行上，下次打开故事和别的项目都能读到。"""
    if not isinstance(item, dict) or not isinstance(cfg, dict):
        return
    for key in STORY_LOOK_KEYS:
        text = _look_text(cfg.get(key))
        if text:
            item[key] = text


def apply_look_defaults(cfg: dict) -> bool:
    """故事和项目都还空着的，用这个频道上次的选择，再没有就用上次在程序里选的。"""
    if not isinstance(cfg, dict):
        return False
    changed = False
    channel = _look_text(cfg.get("channel"))

    def pref(key: str) -> str:
        if not channel:
            return ""
        return _look_text(channel_pref_get(channel, key, ""))

    if not _look_text(cfg.get("visual_style")):
        style = config.match_visual_style(pref("visual_style") or LAST_VISUAL_STYLE)
        if not style and config.VISUAL_STYLE_OPTIONS:
            style = config.VISUAL_STYLE_OPTIONS[0]
        if style:
            cfg["visual_style"] = style
            changed = True
    if not _look_text(cfg.get("narrator")):
        narrator = pref("narrator") or _look_text(LAST_NARRATOR)
        if narrator:
            cfg["narrator"] = narrator
            changed = True
    if not _look_text(cfg.get("story_style")):
        story_style = config_prompt.normalize_story_style(pref("story_style") or LAST_STORY_STYLE)
        if not story_style:
            story_style = config_prompt.DEFAULT_STORY_STYLE
        if story_style:
            cfg["story_style"] = story_style
            changed = True
    if not _look_text(cfg.get("setting_region")):
        region = pref("setting_region") or _look_text(LAST_SETTING_REGION)
        if region in config_prompt.SETTING_PLACES:
            eras = config_prompt.setting_era_labels(region)
            era = pref("setting_era") or _look_text(LAST_SETTING_ERA)
            if era not in eras:
                era = eras[0] if eras else ""
            cfg["setting_region"] = region
            cfg["setting_era"] = era
            changed = True
    return changed


def _rows_for_story(identity: str, skip_pid: str = "") -> list:
    """同一个故事的其他列表行。故事本行（id 就是 story_id）排在前面。"""
    identity = _look_text(identity)
    if not identity:
        return []
    live, rest = [], []
    for list_path in iter_channel_list_json_files():
        try:
            with open(list_path, "r", encoding="utf-8") as file:
                rows = json.load(file)
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(rows, list):
            continue
        for item in rows:
            if not isinstance(item, dict):
                continue
            if list_json_row_workflow_pid(item) == skip_pid and skip_pid:
                continue
            row_id = _look_text(item.get("id"))
            story_id = _look_text(item.get("story_id"))
            if identity not in (row_id, story_id):
                continue
            if row_id == identity:
                live.append(item)
            else:
                rest.append(item)
    return live + rest


def complete_project_look(cfg: dict) -> bool:
    """项目自己没有的外观，从同一条故事的其他行补，还没有就用上次的选择。"""
    if not isinstance(cfg, dict):
        return False
    changed = False
    blanks = ("narrator", "visual_style", "story_style", "setting_region", "story_stage", "language")
    if any(not _look_text(cfg.get(key)) for key in blanks):
        for item in _rows_for_story(cfg.get("story_id") or "", _look_text(cfg.get("pid"))):
            if apply_story_row_look(item, cfg):
                changed = True
    if apply_look_defaults(cfg):
        changed = True
    return changed


def scene_content_from_story(cfg: dict):
    """故事行上的场景原稿。主题分表里的项目行不存 ``scene_content``。

    按 ``story_id`` 或项目 pid 在各 ``list_by_topic`` 里找带有效场景的那一行。
    找不到返回 None。"""
    if not isinstance(cfg, dict):
        return None
    from utility import story_scenes
    from utility.story_projects import row_owns_pid

    story_id = str(cfg.get("story_id") or "").strip()
    pid = str(cfg.get("pid") or cfg.get("id") or "").strip()
    if not story_id and not pid:
        return None
    best = None
    best_rank = -1
    for list_path in iter_channel_list_json_files():
        try:
            with open(list_path, "r", encoding="utf-8") as f:
                rows = json.load(f)
        except Exception:
            continue
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            scenes = row.get("scene_content")
            if story_scenes.scene_content_problem(scenes):
                continue
            rid = str(row.get("id") or "").strip()
            sid = str(row.get("story_id") or "").strip()
            owns = bool(story_id and story_id in (rid, sid))
            if not owns and pid:
                owns = row_owns_pid(row, pid)
            if not owns:
                continue
            rank = 1
            if story_id and rid == story_id:
                rank += 2
            if story_id and sid == story_id and rid and rid != pid:
                rank += 1
            if rank > best_rank:
                best_rank = rank
                best = scenes
    return copy.deepcopy(best) if best is not None else None


def fill_scene_content_from_story(cfg: dict) -> bool:
    """项目还没有 ``scenes.json``、配置里也没有场景时，从故事行补上原稿。

    已有 ``scenes.json`` 的项目不补，避免用故事后来的原稿盖掉项目场景。
    补上返回 True。"""
    if not isinstance(cfg, dict):
        return False
    from utility import story_scenes

    value = cfg.get("scene_content")
    if value not in (None, "", []):
        return False
    pid = str(cfg.get("pid") or "").strip()
    if pid:
        try:
            if os.path.isfile(config.scenes_json_path(pid)):
                return False
        except Exception:
            pass
    scenes = scene_content_from_story(cfg)
    if scenes is None or story_scenes.scene_content_problem(scenes):
        return False
    cfg["scene_content"] = scenes
    return True


def prepare_loaded_project(cfg: dict):
    """打开项目时把故事外观读进来，缺的补上，并写回故事和项目。"""
    global PROJECT_CONFIG
    if not isinstance(cfg, dict):
        return cfg
    dirty = bool(cfg.pop("_story_look_dirty", False))
    if complete_project_look(cfg):
        dirty = True
    fill_scene_content_from_story(cfg)
    PROJECT_CONFIG = cfg
    hydrate_config_cover_media(PROJECT_CONFIG)
    if dirty:
        save_project_config()
    return PROJECT_CONFIG


def project_config_from_list_item(item: dict, list_path: str = "", index: int = -1) -> dict:
    """从视频列表的一行构造与原先 ``*.config`` 等价的 PROJECT_CONFIG 字典。"""
    if not isinstance(item, dict):
        return {}
    prof = item.get(PROJECT_PROFILE_KEY)
    cfg = {}
    if isinstance(prof, dict) and prof:
        cfg = profile_for_list_storage(copy.deepcopy(prof))
    cfg["story_id"] = item.get("story_id") or cfg.get("story_id") or item.get("id") or ""
    pid = list_json_row_workflow_pid(item)
    if pid:
        cfg["pid"] = pid
    for k in LIST_ITEM_TOP_PROJECT_KEYS:
        if k in item:
            cfg[k] = copy.deepcopy(item[k])
    vt = (cfg.get("video_title") or "").strip()
    if vt:
        cfg["video_title"] = vt
    for k in (
        "language",
        "channel",
        "video_width",
        "video_height",
        "visual_style",
        "dialogue_mode",
        "narrator",
        "watermark",
        "headmark",
        "scene_min_length",
    ):
        if k not in cfg and item.get(k) is not None:
            cfg[k] = copy.deepcopy(item[k])
    # 故事行上的语言 / 讲员 / 画风 / 叙事 / 地域时代 / 舞台填进项目。项目里已有的留下。
    if apply_story_row_look(item, cfg) or story_look_needs_mirror(item, cfg):
        cfg["_story_look_dirty"] = True
    if list_path:
        pass  # 列表路径由 topic_category 动态解析，不落盘
    cfg.pop("channel_list_json", None)
    cfg.pop("_channel_list_json", None)
    cfg.pop("_channel_list_index", None)
    hydrate_config_soul_runtime(cfg)
    hydrate_config_cover_media(cfg, item)
    return cfg


def load_project_config_by_pid(wanted_pid: str):
    """按 pid 在各频道 ``list_by_topic/*.json`` 中查找；优先匹配对应 ``topic_category`` 分表行。"""
    wanted_pid = (wanted_pid or "").strip()
    if not wanted_pid:
        return None
    best = None
    best_rank = -1
    for list_path in iter_channel_list_json_files():
        try:
            with open(list_path, "r", encoding="utf-8") as f:
                arr = json.load(f)
        except Exception:
            continue
        if not isinstance(arr, list):
            continue
        from utility.story_projects import _canonical, config_row_for_pid, row_owns_pid

        for idx, item in enumerate(arr):
            if not isinstance(item, dict) or not row_owns_pid(item, wanted_pid):
                continue
            item_for_cfg = config_row_for_pid(item, wanted_pid)
            tc = (item.get("topic_category") or "").strip()
            prof = item_for_cfg.get(PROJECT_PROFILE_KEY)
            if not tc and isinstance(prof, dict):
                tc = (prof.get("topic_category") or "").strip()
            rank = 2 if tc and os.path.basename(list_path) == config.topic_category_list_file_basename(tc) else 0
            if _canonical(item):
                rank += 1
            if rank > best_rank:
                best_rank = rank
                best = project_config_from_list_item(item_for_cfg, list_path, idx)
    return best


def topic_category_list_json_path(channel_field: str, topic_category: str) -> str:
    """与 ``config.topic_category_list_json_abspath`` / ``gui.downloader`` 主题列表路径完全一致。"""
    return config.topic_category_list_json_abspath(channel_field, topic_category)


def _prompt_topic_category_if_needed(parent) -> str:
    if parent is None:
        return ""
    try:
        import tkinter.simpledialog as simpledialog

        s = simpledialog.askstring(
            "主题分类 (topic_category)",
            "保存项目需要主题分类。\n请输入与当前频道 topics.json 中一致的 topic_category：",
            parent=parent,
        )
        return (s or "").strip()
    except Exception:
        return ""


def _upsert_profile_in_topic_list_file(list_path: str, file_pid: str, full_exported_cfg: dict) -> bool:
    def update(rows):
        from utility.story_projects import _canonical, upsert_project_profile

        matches = [row for row in rows if list_json_row_workflow_pid(row) == file_pid]
        if len(matches) > 1:
            raise ValueError(f"Duplicate project PID: {file_pid}")
        if matches:
            sync_channel_list_item_from_full_config(matches[0], full_exported_cfg)
            return
        story_id = str((full_exported_cfg or {}).get("story_id") or "").strip()
        hosts = [
            row for row in rows
            if story_id and _canonical(row) and str(row.get("story_id") or row.get("id") or "") == story_id
        ]
        if len(hosts) == 1:
            # 同一个故事的另一个项目：写进这条故事的项目列表，不另开一行。
            upsert_project_profile(hosts[0], profile_for_list_storage(full_exported_cfg))
            return
        row = {}
        sync_channel_list_item_from_full_config(row, full_exported_cfg)
        rows.append(row)

    try:
        config.edit_channel_list_json(list_path, update, create=True)
        return True
    except (OSError, ValueError):
        return False


media_count = 0
pid = None

def allocate_scene_media_path(scene, media_type, media_postfix) -> str:
    """Return a new unused path under the project media dir; does not touch the scene dict."""
    global media_count, pid, PROJECT_CONFIG
    scene_id = scene.get("id", int(datetime.now().timestamp() * 1000) + media_count)
    new_media_stem = media_type + "_" + str(scene_id) + "_" + str(int(datetime.now().timestamp()*100 + media_count%100))
    media_count = (media_count + 1) % 100
    if pid is None and PROJECT_CONFIG:
        pid = PROJECT_CONFIG.get('pid')
    if not pid:
        raise ValueError("无法获取项目ID，请先选择项目")
    return config.get_media_path(pid) + "/" + new_media_stem + media_postfix


def refresh_scene_media(scene, media_type, media_postfix, replacement=None, make_replacement_copy=False):
    """Copy replacement into a new per-slot file and point scene[media_type] at it.

    Frozen cover original (zero_image_last on cover-origin scenes) is left unchanged.
    """
    from utility.scene_image_slots import is_frozen_zero_last_write

    if is_frozen_zero_last_write(scene, media_type):
        old_media_path = scene.get(media_type, None)
        print("🧊 zero_image_last 已冻结（创建时的封面原图），跳过写入")
        return old_media_path, old_media_path

    old_media_path = scene.get(media_type, None)
    scene[media_type] = allocate_scene_media_path(scene, media_type, media_postfix)

    if replacement:
        safe_copy_overwrite(replacement, scene[media_type])
        if not make_replacement_copy:
            safe_remove(replacement)
    return old_media_path, scene[media_type]


def _load_soul_content(channel_path, soul_spec):
    """将 soul 规格（``soul/<file>.md`` 或内联文本）转为实际内容。"""
    if not soul_spec or not isinstance(soul_spec, str):
        return ''
    file_path = config.resolve_channel_soul_file_path(channel_path, soul_spec)
    if file_path:
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                return f.read().strip()
        except Exception:
            pass
    return ""


class ProjectConfigManager:
    """管理每个项目的配置文件 - 可重用的项目配置管理器"""
    
    def __init__(self, pid=None):
        self.pid = pid

        self.load_config(pid)


    def list_projects(self):
        """列出项目：只扫描各频道 ``list_by_topic/*.json``；行内 pid 优先 ``project_profile.pid``。"""
        seen_pid = set()
        projects = []

        for list_path in iter_channel_list_json_files():
            try:
                mtime = os.path.getmtime(list_path)
                last_modified = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
            except OSError:
                last_modified = ""
            try:
                with open(list_path, "r", encoding="utf-8") as f:
                    arr = json.load(f)
            except Exception as e:
                print(f"⚠️ 无法读取列表 {list_path}: {e}")
                continue
            if not isinstance(arr, list):
                continue
            for idx, item in enumerate(arr):
                if not isinstance(item, dict):
                    continue
                cfg = project_config_from_list_item(item, list_path, idx)
                tpid = (cfg.get("pid") or "").strip()
                if not tpid:
                    continue
                if tpid in seen_pid:
                    continue
                seen_pid.add(tpid)
                title = (cfg.get("video_title") or "").strip() or tpid
                language = cfg.get("language", "zh")
                channel = cfg.get("channel", "")
                vw, vh = video_size_pair(cfg.get("video_width"), cfg.get("video_height"))
                video_size = f"{vw}x{vh}"
                ref = encode_list_item_ref(list_path, idx, pid=tpid)
                projects.append(
                    {
                        "pid": tpid,
                        "title": title,
                        "language": language,
                        "channel": channel,
                        "video_size": video_size,
                        "last_modified": last_modified,
                        "config_file": ref,
                        "config_data": cfg,
                    }
                )

        projects.sort(key=lambda x: x["last_modified"], reverse=True)
        return projects
    

    def load_config(self, pid):
        global PROJECT_CONFIG
        if not pid:
            return PROJECT_CONFIG

        self.pid = pid
        merged = load_project_config_by_pid(pid)
        if merged is not None:
            prepare_loaded_project(merged)
            config.remember_project_channel(
                PROJECT_CONFIG.get("pid") or "",
                PROJECT_CONFIG.get("channel") or "",
            )
            print(f"🔍 load_config: 已从频道 list/ 加载，PID: {PROJECT_CONFIG.get('pid') if PROJECT_CONFIG else 'None'}")
        else:
            print(f"🔍 load_config: 未在任何 list/*.json 中找到 pid={pid}")
        return PROJECT_CONFIG
    
    @staticmethod
    def set_global_config(config_data):
        """设置全局 PROJECT_CONFIG"""
        global PROJECT_CONFIG
        PROJECT_CONFIG = config_data.copy() if config_data else None
        if PROJECT_CONFIG is not None:
            PROJECT_CONFIG.pop('debut_content', None)
            hydrate_config_soul_runtime(PROJECT_CONFIG)
            hydrate_config_cover_media(PROJECT_CONFIG)
            config.remember_project_channel(
                PROJECT_CONFIG.get("pid") or "",
                PROJECT_CONFIG.get("channel") or "",
            )

    def load_project_config(self, config_file):
        path, key = decode_list_item_ref(config_file)
        if path is None or key is None:
            return None
        try:
            with open(path, encoding="utf-8") as file:
                rows = json.load(file)
            row = _row_for_project_ref(rows, key)
            if isinstance(row, dict):
                index = next(i for i, value in enumerate(rows) if value is row)
                return prepare_loaded_project(project_config_from_list_item(row, path, index))
        except (OSError, ValueError) as exc:
            print(f"Cannot load project: {exc}")
        return None

    def delete_project_config(self, config_file):
        path, key = decode_list_item_ref(config_file)
        if path is None or key is None:
            return False

        def update(rows):
            row = _row_for_project_ref(rows, key)
            if not isinstance(row, dict):
                raise ValueError("Project row missing or ambiguous")
            for field in (PROJECT_PROFILE_KEY, "project_id", "project_pid", "pid"):
                row.pop(field, None)

        try:
            config.edit_channel_list_json(path, update)
        except (OSError, ValueError) as exc:
            print(f"Cannot delete project: {exc}")
            return False
        return True


def _row_for_project_ref(rows, key):
    if not isinstance(rows, list):
        return None
    if isinstance(key, str):
        return find_story_row(rows, pid=key)
    return rows[key] if 0 <= key < len(rows) else None


def save_project_config(parent=None):
    """写回 ``project_profile`` 到 ``list_by_topic/<topic_category>.json``（由 profile 内 channel + topic_category 定位）。

    不再使用 ``PROJECT_DATA_PATH/config/{pid}.config``。若无 ``topic_category``，在有 ``parent`` 时弹窗请求。
    """
    global PROJECT_CONFIG, pid
    if not PROJECT_CONFIG:
        print("❌ 项目配置未加载，无法保存项目配置")
        return False
    file_pid = PROJECT_CONFIG.get("pid") or pid
    if not file_pid:
        print("❌ 项目ID未设置，无法保存项目配置")
        return False
    to_store = export_profile_for_storage(copy.deepcopy(PROJECT_CONFIG))

    ch = (PROJECT_CONFIG.get("channel") or "").strip()
    if not ch:
        print("❌ 缺少 channel，无法定位 list/ 下的主题列表文件")
        return False

    tc = (PROJECT_CONFIG.get("topic_category") or "").strip()
    if not tc:
        tc = _prompt_topic_category_if_needed(parent)
        if not tc:
            print("❌ 缺少 topic_category，已取消保存（请在工作流中设置主题或在弹窗中输入）")
            return False
        PROJECT_CONFIG["topic_category"] = tc
        to_store = export_profile_for_storage(copy.deepcopy(PROJECT_CONFIG))

    tpath = topic_category_list_json_path(ch, tc)
    if _upsert_profile_in_topic_list_file(tpath, file_pid, to_store):
        pid = file_pid
        print(f"✅ 项目配置已写入主题列表: {tpath}")
        return True
    print(f"❌ 无法写入主题列表文件: {tpath}")
    return False


class ProjectSelectionDialog:
    """项目选择对话框 - 可重用的项目选择界面"""
    
    def __init__(self, parent, config_manager, youtube_gui, create_only,
                 initial_channel=None, initial_language=None, initial_narrator=None, initial_visual_style=None,
                 initial_dialogue_mode=None,
                 initial_analyzed_content=None, initial_scene_content=None, initial_category=None, initial_subtype=None, initial_tags=None,
                 initial_video_size=None, initial_setting_region=None, initial_setting_era=None,
                 initial_scene_style=None, initial_title=None, initial_story_style=None):

        self.parent = parent
        self.initial_title = (initial_title or "").strip()
        self.config_manager = config_manager
        self.youtube_gui = youtube_gui
        self.selected_config = None
        self.llm_api_local = LLMApi(llm_api.TEXT_MODEL)
        # 与频道 topics.json / tags.json 对应；create_new_project 内「添加标签」等闭包依赖
        self.topics_data = []
        self.tag_features_map = {}

        available_channels = list(config.CHANNEL_CONFIG.keys())
        default_channel = initial_channel or (available_channels[0] if available_channels else 'default')
        default_lang = initial_language or 'tw'

        _nar = initial_narrator or LAST_NARRATOR
        _vs = initial_visual_style or LAST_VISUAL_STYLE
        _dm = config.normalize_dialogue_mode(initial_dialogue_mode)
        # 从 STORY 窗口新建：带上那里选的画面比例；没带就用上次选择（LAST_VIDEO_SIZE）。
        _ivs = (initial_video_size or "").strip()
        self.initial_video_size = _ivs if _ivs in _VIDEO_SIZE_CHOICES else ""
        _region = (initial_setting_region or "").strip()
        if _region not in config_prompt.SETTING_PLACES:
            _region = LAST_SETTING_REGION if LAST_SETTING_REGION in config_prompt.SETTING_PLACES else ""
        _eras = config_prompt.setting_era_labels(_region)
        _era = (initial_setting_era or "").strip()
        if _era not in _eras:
            _era = LAST_SETTING_ERA if LAST_SETTING_ERA in _eras else (_eras[0] if _eras else "")
        self.initial_setting_region = _region
        self.initial_setting_era = _era
        _ss = config_prompt.normalize_scene_style(initial_scene_style)
        if initial_scene_style is None:
            _ss = LAST_SCENE_STYLE
        self.initial_scene_style = _ss
        
        self.default_project_config = {
            'languages': ['tw', 'zh', 'en'],
            'default_language': default_lang,
            'channels': available_channels,
            'default_channel': default_channel,
            'default_title': '',
            'default_video_width': '1080',
            'default_video_height': '1920'
        }

        icat = (initial_category or '').strip() or None
        isub = (initial_subtype or '').strip() or None
        if initial_tags is not None:
            from utility.tags_text import normalize_tags

            itags = normalize_tags(initial_tags) or None  # t447u
            if itags == []:
                itags = None
        else:
            itags = None

        # 首次「选择项目」等入口不传 analyzed/scene：须避免对 None 调 .get
        ac_src = ""
        if isinstance(initial_analyzed_content, str):
            ac_src = initial_analyzed_content.strip()
        sc_src = []
        if initial_scene_content is not None:
            if isinstance(initial_scene_content, list):
                sc_src = initial_scene_content
            elif isinstance(initial_scene_content, dict):
                sc_src = []
            elif isinstance(initial_scene_content, str) and initial_scene_content.strip():
                try:
                    parsed_sc = json.loads(
                        safe_clipboard_json_copy(initial_scene_content.strip())
                    )
                    sc_src = parsed_sc if isinstance(parsed_sc, list) else []
                except json.JSONDecodeError:
                    sc_src = []
        self.story_result = {
            'channel': default_channel,
            'language': default_lang,
            'narrator': _nar,
            'visual_style': _vs,
            'dialogue_mode': _dm,
            'setting_region': self.initial_setting_region,
            'setting_era': self.initial_setting_era,
            'scene_style': self.initial_scene_style,
            'story_style': config_prompt.normalize_story_style(initial_story_style) or LAST_STORY_STYLE or None,
            'channel_prompt': None,
            'topic_category': icat,
            'topic_subtype': isub,
            'tags': itags,
            'soul': None,
            'analyzed_content': ac_src,
            'scene_content': sc_src,
            'action': None,
        }

        #self.story_result['analyzed_content'] = initial_analyzed_content
        #self.story_result['scene_content'] = initial_scene_content

        if (
            initial_channel
            and self.story_result.get('topic_category')
            and self.story_result.get('topic_subtype')
        ):
            self.story_result['soul'], _, _, _ = build_soul(
                initial_channel,
                self.story_result['topic_category'],
                self.story_result['topic_subtype'],
            )

        if create_only:
            # 创建隐藏的父窗口（用于后续销毁），创建表单必须挂在可见的 parent 下否则会白屏
            self.dialog = tk.Toplevel(parent)
            self.dialog.withdraw()
            self._form_parent = parent  # 创建新项目窗口的父窗口须为可见
            self.create_new_project()
            if self.story_result.get('action') != 'new' and self.dialog.winfo_exists():
                self.dialog.destroy()
        else:
            self.create_dialog()



    def create_dialog(self):
        """项目列表：打开 / 删除 / 刷新；不提供「新建项目」（新建走 downloader 等单独入口）。"""
        self.dialog = tk.Toplevel(self.parent)
        self.dialog.title("选择项目")
        self.dialog.geometry("1000x600")
        self.dialog.transient(self.parent)
        self.dialog.grab_set()

        self.dialog.update_idletasks()
        x = (self.dialog.winfo_screenwidth() // 2) - (1000 // 2)
        y = (self.dialog.winfo_screenheight() // 2) - (600 // 2)
        self.dialog.geometry(f"1000x600+{x}+{y}")

        main_frame = ttk.Frame(self.dialog)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=20, pady=20)

        title_label = ttk.Label(main_frame, text="选择要打开的项目", font=('TkDefaultFont', 14, 'bold'))
        title_label.pack(pady=(0, 20))

        list_frame = ttk.LabelFrame(main_frame, text="现有项目", padding=10)
        list_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 20))

        columns = ('PID', '标题', '类型', '语言', '频道', '尺寸', '最后修改')
        self.project_tree = ttk.Treeview(list_frame, columns=columns, show='headings', height=12)
        self.project_tree.heading('PID', text='项目ID')
        self.project_tree.heading('标题', text='标题')
        self.project_tree.heading('类型', text='项目类型')
        self.project_tree.heading('语言', text='语言')
        self.project_tree.heading('频道', text='频道')
        self.project_tree.heading('尺寸', text='尺寸')
        self.project_tree.heading('最后修改', text='最后修改时间')
        self.project_tree.column('PID', width=120)
        self.project_tree.column('标题', width=150)
        self.project_tree.column('类型', width=80)
        self.project_tree.column('语言', width=60)
        self.project_tree.column('频道', width=100)
        self.project_tree.column('尺寸', width=80)
        self.project_tree.column('最后修改', width=130)

        scrollbar = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.project_tree.yview)
        self.project_tree.configure(yscrollcommand=scrollbar.set)
        self.project_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.project_tree.bind('<Double-1>', self.on_double_click)

        button_frame = ttk.Frame(main_frame)
        button_frame.pack(fill=tk.X)
        left_buttons = ttk.Frame(button_frame)
        left_buttons.pack(side=tk.LEFT)
        ttk.Button(left_buttons, text="刷新列表", command=self.refresh_projects).pack(side=tk.LEFT, padx=(0, 10))
        ttk.Button(left_buttons, text="删除项目", command=self.delete_project).pack(side=tk.LEFT, padx=(0, 10))
        right_buttons = ttk.Frame(button_frame)
        right_buttons.pack(side=tk.RIGHT)
        ttk.Button(right_buttons, text="打开选中", command=self.open_selected).pack(side=tk.LEFT, padx=(0, 10))
        ttk.Button(right_buttons, text="取消", command=self.cancel).pack(side=tk.LEFT)

        self.refresh_projects()
        if self.project_tree.get_children():
            self.project_tree.selection_set(self.project_tree.get_children()[0])

    def refresh_projects(self):
        """刷新项目列表"""
        for item in self.project_tree.get_children():
            self.project_tree.delete(item)
        projects = self.config_manager.list_projects()
        for project in projects:
            self.project_tree.insert('', tk.END, values=(
                project['pid'],
                project['title'],
                project['language'],
                project['channel'],
                project['video_size'],
                project['last_modified']
            ), tags=(project['config_file'],))

    def on_double_click(self, event):
        """双击打开项目"""
        self.open_selected()

    def delete_project(self):
        """删除选中的项目"""
        selection = self.project_tree.selection()
        if not selection:
            messagebox.showwarning("警告", "请选择要删除的项目")
            return
        item = selection[0]
        config_file = self.project_tree.item(item)['tags'][0]
        pid = self.project_tree.item(item)['values'][0]
        title = self.project_tree.item(item)['values'][1]
        if messagebox.askyesno("确认删除", f"确定要删除项目 '{pid} - {title}' 吗？\n\n这将删除项目配置文件，但不会删除项目数据。"):
            if self.config_manager.delete_project_config(config_file):
                self.refresh_projects()
                messagebox.showinfo("成功", "项目配置已删除")

    def create_new_project(self):
        """t107u: 不再弹「创建新项目」审核窗,直接用 STORY 编辑器传来的值创建。
        成功时 story_result['action'] = 'new',self.selected_config = story_result。"""
        global LAST_VIDEO_SIZE, LAST_NARRATOR, LAST_VISUAL_STYLE
        form_parent = getattr(self, '_form_parent', None) or self.parent
        sr = self.story_result

        stamp = datetime.now().strftime("%Y%m%d%H%M%S")
        pid = f"p{stamp}"
        n = 0
        while config.project_dir_exists(pid):
            n += 1
            pid = f"p{stamp}_{n}"

        sc = sr.get('scene_content')
        from utility import story_scenes

        _sc_problem = story_scenes.create_problem(sc)
        if _sc_problem:  # t271: 没有有效的场景 JSON 不能创建项目
            messagebox.showerror(
                story_scenes.BLOCK_CREATE_TITLE, story_scenes.create_message(_sc_problem), parent=form_parent
            )
            return
        # t373u: scenes are never split by <Ns> (here or after the image); <Ns> / <s>
        # segments are generated one by one at video time (utility/video_segments.py).
        if not sr.get('analyzed_content'):
            sr['analyzed_content'] = ""
        title = getattr(self, "initial_title", "") or title_from_scene_content(sc)
        if not (title or "").strip():
            messagebox.showerror("错误", "scene_content 首场景须含 caption（用作标题）。", parent=form_parent)
            return

        resolution = getattr(self, "initial_video_size", "") or LAST_VIDEO_SIZE
        if resolution == "1920x1080":
            video_width, video_height = "1920", "1080"
        elif resolution == "1080x1920":
            video_width, video_height = "1080", "1920"
        else:
            dw, dh = video_size_pair()
            video_width, video_height = str(dw), str(dh)
        if resolution in _VIDEO_SIZE_CHOICES:
            LAST_VIDEO_SIZE = resolution
            config.save_yt_tools_prefs({"video_size": resolution})

        _vs = config.match_visual_style(sr.get("visual_style") or "") or (
            config.VISUAL_STYLE_OPTIONS[0] if config.VISUAL_STYLE_OPTIONS else ""
        )
        _nar_opts = list(config.CHARACTER_PERSON_OPTIONS)
        _nar = (sr.get('narrator') or "").strip()
        if _nar not in _nar_opts:
            _fb = (LAST_NARRATOR or "").strip()
            if _fb in _nar_opts:
                _nar = _fb
            else:
                _named = [x for x in _nar_opts if (x or "").strip()]
                _nar = _named[0] if _named else ""

        if sr.get('topic_category') and sr.get('topic_subtype') and not sr.get('soul'):
            try:
                sr['soul'], _, _, _ = build_soul(sr['channel'], sr['topic_category'], sr['topic_subtype'])
            except Exception:
                sr['soul'] = None

        sr['pid'] = pid
        sr['video_title'] = title
        sr['video_width'] = video_width
        sr['video_height'] = video_height
        sr['visual_style'] = _vs
        sr['narrator'] = _nar
        sr['dialogue_mode'] = config.normalize_dialogue_mode(sr.get('dialogue_mode'))

        LAST_VISUAL_STYLE = _vs
        LAST_NARRATOR = _nar

        ch_id = config.get_channel_id(sr['channel'])
        sr['channel'] = ch_id
        _ch_cfg = config.get_channel_config(ch_id)
        sr['channel_prompt'] = config.get_channel_prompt_snapshot(ch_id)
        sr.pop('prompts', None)
        sr.pop('channel_template', None)
        sr['scene_min_length'] = _ch_cfg.get('scene_min_length', 9)
        sr['watermark'] = dict(_ch_cfg.get('watermark') or {})
        sr['headmark'] = dict(_ch_cfg.get('headmark') or {})
        sr['action'] = 'new'
        self.selected_config = sr

    def open_selected(self):
        """打开选中的项目"""
        selection = self.project_tree.selection()
        if not selection:
            messagebox.showwarning("警告", "请选择要打开的项目")
            return
        
        item = selection[0]
        config_file = self.project_tree.item(item)['tags'][0]
        self.selected_config = self.config_manager.load_project_config(config_file)

        if self.selected_config:
            from utility import story_scenes

            _open_problem = story_scenes.project_open_problem(self.selected_config)
            if _open_problem:  # t271: 没有有效的场景 JSON 不能打开项目（留在列表里，可以选别的）
                messagebox.showerror(
                    story_scenes.BLOCK_OPEN_TITLE, story_scenes.open_message(_open_problem), parent=self.dialog
                )
                self.selected_config = None
                return
            # 更新全局 PROJECT_CONFIG（selected_config 已由 load_project_config 读取，无需重复 load_config）
            ProjectConfigManager.set_global_config(self.selected_config)
            self.config_manager.pid = self.selected_config.get('pid')
            self.story_result['action'] = 'open'
            self.dialog.destroy()
        else:
            messagebox.showerror("错误", "无法加载项目配置")
    
    def cancel(self):
        """取消"""
        self.story_result['action'] = 'cancel'
        self.dialog.destroy()
    
    def show(self):
        """显示对话框并等待结果"""
        self.dialog.wait_window()
        return self.story_result.get('action', 'cancel'), self.selected_config


def launch_yt_media_tool(
    parent,
    *,
    channel: str,
    language: str,
    narrator: str,
    visual_style: str,
    yt_method: str,
    yt_method_args: tuple = (),
    content_mode: bool = False,
):
    """独立 YT 入口：不再创建额外的「YT 管理」占位窗。

    日志控件仅创建、不 pack。勿对 ``parent`` 使用 ``withdraw()``：在 Windows 下会导致后续
    ``Toplevel(parent)``（选频道等）无法显示。改为将根窗移到屏外极小几何以保持 mapped。

    当 ``parent`` 下没有任何 ``Toplevel`` 子窗口时，轮询 ``quit()`` 结束 ``mainloop``。
    """
    global LAST_NARRATOR, LAST_VISUAL_STYLE
    LAST_NARRATOR = narrator
    LAST_VISUAL_STYLE = visual_style

    ch = (channel or "").strip()
    lang = (language or "tw").strip()
    if not ch:
        messagebox.showwarning("提示", "请先选择频道", parent=parent)
        return

    try:
        parent.geometry("1x1+-3000+-3000")
        parent.update_idletasks()
    except tk.TclError:
        pass

    # 仅占位供回调签名使用，不布局 → 不出现在屏幕上
    _yt_log = tk.Text(parent)
    _yt_log.configure(height=1, width=1)

    def _yt_log_fn(w, m):
        try:
            w.insert(tk.END, m + "\n")
        except Exception:
            pass

    from gui.downloader import MediaGUIManager

    yt_gui = MediaGUIManager(
        parent, ch, "temp", {}, _yt_log_fn, _yt_log, language=lang, content_mode=content_mode
    )

    def _poll_standalone_exit():
        try:
            if not parent.winfo_exists():
                return
            has_dialog = any(isinstance(w, tk.Toplevel) for w in parent.winfo_children())
            if not has_dialog:
                parent.quit()
                return
        except tk.TclError:
            return
        parent.after(350, _poll_standalone_exit)

    def _run_yt_job():
        try:
            getattr(yt_gui, yt_method)(*yt_method_args)
        finally:
            parent.after(350, _poll_standalone_exit)

    # 须在 GUI_pm mainloop 启动后执行；勿在欢迎屏回调里同步跑长任务（否则 after(0) 弹窗不显示）
    parent.after(0, _run_yt_job)


def _topic_list_entries(channel_id: str) -> list:
    """``list_by_topic/*.json``：name、file、video_count。"""
    ch_path = config.get_channel_path(channel_id)
    topic_dir = config.channel_list_by_topic_dir_abs(ch_path)
    entries = []
    if not os.path.isdir(topic_dir):
        return entries
    for json_file in sorted(glob.glob(os.path.join(topic_dir, "*.json"))):
        name = os.path.splitext(os.path.basename(json_file))[0]
        video_count = 0
        for encoding in ("utf-8", "gbk", "gb2312", "latin-1"):
            try:
                with open(json_file, "r", encoding=encoding) as f:
                    videos = json.load(f)
                video_count = len(videos) if isinstance(videos, list) else 0
                break
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            except Exception:
                break
        entries.append({"name": name, "file": json_file, "video_count": video_count})
    return entries


def show_initial_choice_dialog(parent, *, content_only: bool = False):
    """``GUI_pm.py`` 独立入口：频道/语言、风格/预留、旁白；四个 YT 功能按钮。

    视频/字幕语言在欢迎屏选择（``config.LANGUAGES``），不再在「项目管理」内二次弹窗。

    魔法工作流 ``GUI_wf.py`` 启动时不再经此函数，直接进入「选择项目」列表。
    """
    result = {
        'choice': 'cancel',
        'channel': '',
        'language': '',
        'narrator': LAST_NARRATOR,
        'visual_style': LAST_VISUAL_STYLE,
    }

    dialog = tk.Toplevel(parent)
    dialog.title("YT 工具")
    dialog.transient(parent)
    dialog.grab_set()
    dialog.resizable(False, False)

    main_frame = ttk.Frame(dialog, padding=30)
    main_frame.pack(fill=tk.BOTH, expand=True)

    # 主题内容：只选频道和语言。风格、对话方式、解说员在打开某一条故事后再选。
    _yt_ch = config.load_yt_text_download_channel_options()
    _yt_display_to_id = _yt_ch["display_to_id"]
    _prefs = _apply_yt_tools_prefs_to_globals()

    _ch_id = (_prefs.get("channel") or "").strip()
    if _ch_id not in _yt_ch.get("channel_ids", []):
        _ch_id = _yt_ch["default_channel"]
    _channel_default_display = _yt_ch["default_display"]
    for _disp, _cid in _yt_display_to_id.items():
        if _cid == _ch_id:
            _channel_default_display = _disp
            break

    default_lang_key = LAST_YT_LANGUAGE if LAST_YT_LANGUAGE in config.LANGUAGES else 'tw'
    _lang_display_to_key = {
        f"{label} ({key})": key for key, label in config.LANGUAGES.items()
    }
    _lang_options = list(_lang_display_to_key.keys())
    _lang_default_display = f"{config.LANGUAGES[default_lang_key]} ({default_lang_key})"

    _styles = list(config.VISUAL_STYLE_OPTIONS)
    _style_default = config.match_visual_style(LAST_VISUAL_STYLE) or (_styles[0] if _styles else "")

    opts_grid = ttk.Frame(main_frame)
    opts_grid.pack(fill=tk.X, pady=(0, 15))
    _combo_w = 28
    _row_gap = (10, 0)

    channel_var = tk.StringVar(value=_channel_default_display)
    channel_combo = ttk.Combobox(
        opts_grid,
        textvariable=channel_var,
        values=_yt_ch["display_options"],
        state="readonly",
        width=_combo_w,
    )
    language_var = tk.StringVar(value=_lang_default_display)
    language_combo = ttk.Combobox(
        opts_grid,
        textvariable=language_var,
        values=_lang_options,
        state="readonly",
        width=_combo_w,
    )
    language_combo.set(_lang_default_display)
    visual_style_var = tk.StringVar(value=_style_default)
    visual_style_combo = None
    narrator_var = tk.StringVar(value="")
    narrator_combo = None
    reserved_var = tk.StringVar(value="")
    if not content_only:
        visual_style_combo = ttk.Combobox(
            opts_grid,
            textvariable=visual_style_var,
            values=_styles,
            state="readonly",
            width=_combo_w,
        )
        _narr_opts = config.narrator_person_options()
        _narr_cur = (LAST_NARRATOR or "").strip()
        _narr_default = _narr_cur if _narr_cur in _narr_opts else (_narr_opts[0] if _narr_opts else "")
        narrator_var.set(_narr_default)
        narrator_combo = ttk.Combobox(
            opts_grid,
            textvariable=narrator_var,
            values=_narr_opts,
            state="readonly",
            width=_combo_w,
        )
        reserved_combo = ttk.Combobox(
            opts_grid,
            textvariable=reserved_var,
            values=(),
            state="disabled",
            width=_combo_w,
        )

    # 每行 2 组 label+combo；两列 combo 等宽
    ttk.Label(opts_grid, text="频道").grid(row=0, column=0, sticky="w", padx=(0, 6))
    channel_combo.grid(row=0, column=1, sticky="ew", padx=(0, 16))
    ttk.Label(opts_grid, text="语言").grid(row=0, column=2, sticky="w", padx=(0, 6))
    language_combo.grid(row=0, column=3, sticky="ew")

    if not content_only:
        ttk.Label(opts_grid, text="风格").grid(row=1, column=0, sticky="w", padx=(0, 6), pady=_row_gap)
        visual_style_combo.grid(row=1, column=1, sticky="ew", padx=(0, 16), pady=_row_gap)
        ttk.Label(opts_grid, text="预留").grid(row=1, column=2, sticky="w", padx=(0, 6), pady=_row_gap)
        reserved_combo.grid(row=1, column=3, sticky="ew", pady=_row_gap)
        ttk.Label(opts_grid, text="旁白").grid(row=2, column=0, sticky="w", padx=(0, 6), pady=_row_gap)
        narrator_combo.grid(row=2, column=1, sticky="ew", padx=(0, 16), pady=_row_gap)

    for col in (1, 3):
        opts_grid.columnconfigure(col, weight=1, uniform="yt_welcome_combo")

    def _sync_result_narrator():
        global LAST_NARRATOR
        if content_only:
            result['narrator'] = LAST_NARRATOR
            return
        result['narrator'] = narrator_var.get()
        LAST_NARRATOR = result['narrator']

    def _sync_result_visual_style():
        global LAST_VISUAL_STYLE
        if content_only:
            result['visual_style'] = LAST_VISUAL_STYLE
            return
        result['visual_style'] = visual_style_var.get()
        LAST_VISUAL_STYLE = result['visual_style']

    def _resolve_language_key():
        display = (language_var.get() or "").strip()
        return _lang_display_to_key.get(display, default_lang_key)

    def _sync_result_language():
        global LAST_YT_LANGUAGE
        key = _resolve_language_key()
        result['language'] = key
        LAST_YT_LANGUAGE = key

    def _sync_welcome_choices():
        _sync_result_narrator()
        _sync_result_visual_style()
        _sync_result_language()

    def _persist_yt_welcome_prefs():
        """写入 aiagent/YT_tools_prefs.json，下次启动自动恢复。"""
        global LAST_NARRATOR, LAST_VISUAL_STYLE, LAST_YT_LANGUAGE
        _sync_welcome_choices()
        ch = _resolve_welcome_channel_id()
        prefs = {
            "channel": ch,
            "language": LAST_YT_LANGUAGE,
            "narrator": LAST_NARRATOR,
            "visual_style": LAST_VISUAL_STYLE,
        }
        if not content_only:
            prefs["reserved"] = (reserved_var.get() or "").strip()
        config.save_yt_tools_prefs(prefs)

    def on_cancel():
        result['choice'] = 'cancel'
        dialog.destroy()

    def _resolve_welcome_channel_id():
        disp = (channel_var.get() or "").strip()
        return _yt_display_to_id.get(disp, _yt_ch["default_channel"])

    def _run_yt_tool(yt_method: str, *method_args):
        ch = _resolve_welcome_channel_id()
        if not ch:
            messagebox.showwarning("提示", "请先选择频道", parent=dialog)
            return
        if not content_only and not (narrator_var.get() or "").strip():
            messagebox.showwarning("提示", "请选择旁白（Narrator）", parent=dialog)
            return
        _sync_welcome_choices()
        result["channel"] = ch
        result["choice"] = "yt"
        _persist_yt_welcome_prefs()
        dialog.destroy()
        launch_yt_media_tool(
            parent,
            channel=ch,
            language=_resolve_language_key(),
            narrator=LAST_NARRATOR if content_only else narrator_var.get(),
            visual_style=LAST_VISUAL_STYLE if content_only else visual_style_var.get(),
            yt_method=yt_method,
            yt_method_args=method_args,
            content_mode=content_only,
        )

    _btn_row_gap = (0, 10)
    if content_only:
        dialog.title("主题内容")
        topic_frame = ttk.Frame(main_frame)
        topic_frame.pack(fill=tk.X, pady=(6, 0))

        def _place_content_dialog():
            dialog.update_idletasks()
            sw = dialog.winfo_screenwidth()
            sh = dialog.winfo_screenheight()
            w = min(max(dialog.winfo_reqwidth(), 560), int(sw * 0.9))
            h = min(dialog.winfo_reqheight() + 12, int(sh * 0.9))
            x = max(0, (sw - w) // 2)
            y = max(0, (sh - h) // 2)
            dialog.geometry(f"{w}x{h}+{x}+{y}")

        def _refresh_topics(*_args):
            for child in topic_frame.winfo_children():
                child.destroy()
            entries = _topic_list_entries(_resolve_welcome_channel_id())
            if not entries:
                ttk.Label(topic_frame, text="这个频道还没有主题列表").pack(anchor="w", pady=8)
            else:
                for ent in entries:
                    label = f"{ent['name']} ({ent['video_count']} 个视频)"
                    ttk.Button(
                        topic_frame,
                        text=label,
                        command=lambda p=ent["file"]: _run_yt_tool("open_topic_list_file", p),
                    ).pack(fill=tk.X, pady=3)
            _place_content_dialog()
    else:
        tk.Button(
            opts_grid,
            text="频道列表项目管理",
            font=('TkDefaultFont', 14, 'bold'),
            command=lambda: _run_yt_tool("manage_hot_videos"),
        ).grid(row=3, column=0, columnspan=4, sticky="ew", pady=(15, 10))

        ttk.Button(
            opts_grid,
            text="媒体文字转译",
            command=lambda: _run_yt_tool("transcribe_media", True),
        ).grid(row=4, column=1, sticky="ew", padx=(0, 16), pady=_btn_row_gap)
        ttk.Button(
            opts_grid,
            text="Download YT文字",
            command=lambda: _run_yt_tool("download_youtube", True, True),
        ).grid(row=4, column=3, sticky="ew", pady=_btn_row_gap)

        ttk.Button(
            opts_grid,
            text="Download YT視頻",
            command=lambda: _run_yt_tool("download_youtube", False, False),
        ).grid(row=5, column=1, sticky="ew", padx=(0, 16))
        ttk.Button(
            opts_grid,
            text="取消",
            command=on_cancel,
        ).grid(row=5, column=3, sticky="ew")

    _welcome_combos = [channel_combo, language_combo]
    if visual_style_combo is not None:
        _welcome_combos.append(visual_style_combo)
    if narrator_combo is not None:
        _welcome_combos.append(narrator_combo)
    for _combo in _welcome_combos:
        _combo.bind("<<ComboboxSelected>>", lambda _e: _persist_yt_welcome_prefs())
    if content_only:
        channel_combo.bind("<<ComboboxSelected>>", _refresh_topics, add="+")
        _refresh_topics()

    if not content_only:
        dialog.update_idletasks()
        w, h = 520, 520
        x = (dialog.winfo_screenwidth() - w) // 2
        y = (dialog.winfo_screenheight() - h) // 2
        dialog.geometry(f"{w}x{h}+{x}+{y}")

    dialog.protocol("WM_DELETE_WINDOW", on_cancel)
    dialog.wait_window()
    return (
        result['choice'],
        result['channel'] or _yt_ch["default_channel"],
        result['language'] or default_lang_key,
        result.get('narrator') or LAST_NARRATOR or (config.narrator_person_options()[0] if config.narrator_person_options() else ""),
        result.get('visual_style') or LAST_VISUAL_STYLE,
    )


def create_project_dialog(parent, youtube_gui=None):
    """``GUI_wf.py``：直接进入「选择项目」列表（无欢迎屏新建入口）。"""
    global PROJECT_CONFIG
    config_manager = ProjectConfigManager()
    available_channels = list(config.CHANNEL_CONFIG.keys())
    default_channel = available_channels[0] if available_channels else "default"

    dialog = ProjectSelectionDialog(
        parent=parent,
        config_manager=config_manager,
        youtube_gui=youtube_gui,
        create_only=False,
        initial_channel=default_channel,
        initial_language="tw",
        initial_narrator=LAST_NARRATOR,
        initial_visual_style=LAST_VISUAL_STYLE,
    )
    result, selected_config = dialog.show()

    if PROJECT_CONFIG is None and selected_config is not None:
        PROJECT_CONFIG = selected_config.copy()
    return result, selected_config


def create_project_with_initial_raw(parent, channel, language, narrator, visual_style,
                                    analyzed_content, scene_content, topic_category, topic_subtype, topic_tags,
                                    dialogue_mode=None, video_size=None,
                                    setting_region=None, setting_era=None, scene_style=None, title=None,
                                    story_style=None):
    """用现有 RAW 材料直接启动创建新项目。``scene_content`` 必填；``analyzed_content`` 可选。
    ``video_size``："1920x1080" / "1080x1920"，新建窗口里画面比例的初始值（STORY 窗口的选择）。
    ``setting_region`` / ``setting_era``：STORY 窗口选的地域和时代，写进新项目。
    ``scene_style``：STORY 窗口选的场景风格（Real / Gentle / …），写进新项目。"""
    global PROJECT_CONFIG
    from utility import story_scenes

    _sc_problem = story_scenes.create_problem(scene_content)
    if _sc_problem:  # t271: 没有有效的场景 JSON 不能创建项目（以前这里是悄悄取消）
        messagebox.showerror(
            story_scenes.BLOCK_CREATE_TITLE, story_scenes.create_message(_sc_problem), parent=parent
        )
        return 'cancel', None

    config_manager = ProjectConfigManager()
    _nar = narrator if narrator is not None else LAST_NARRATOR
    _vs = visual_style if visual_style is not None else LAST_VISUAL_STYLE

    dialog = ProjectSelectionDialog(
        parent=parent,
        config_manager=config_manager,
        youtube_gui=None,
        create_only=True,

        initial_channel=channel, 
        initial_language=language,
        
        initial_narrator=_nar,
        initial_visual_style=_vs,
        initial_dialogue_mode=dialogue_mode,

        initial_analyzed_content=analyzed_content,
        initial_scene_content=scene_content,
        initial_category = topic_category,
        initial_subtype = topic_subtype,
        initial_tags = topic_tags,
        initial_video_size=video_size,
        initial_setting_region=setting_region,
        initial_setting_era=setting_era,
        initial_scene_style=scene_style,
        initial_title=title,
        initial_story_style=story_style,
    )

    result = dialog.story_result.get('action', 'cancel')
    selected_config = dialog.selected_config
    if dialog.dialog.winfo_exists():
        dialog.dialog.destroy()
    if PROJECT_CONFIG is None and selected_config is not None:
        PROJECT_CONFIG = selected_config.copy()

    # 不写盘：Downloader 等对「先有列表行再给 video_detail.project_profile」的路径必须在本函数返回后，
    # 先更新内存中的该行再保存 JSON；若此处 save_project_config，磁盘上尚无 pid，
    # 会落到 upsert「仅 profile」空行追加，与同 pid 的原视频重复一行。

    return result, selected_config


# speaking 里的说话人标记 ``<N>`` / ``＜N＞``（整数）。``<0.5>`` 这种带小数点的是停顿，不匹配。
# N 是 actor 里按书写顺序的第 N 个人（讲员在哪个位置就算第几个），见 voicebox ``split_speaking_turns``
# 和 ``_speaking_voice_turns``：第一个标记前面的字算第 1 个人。
_SPEAKER_MARK_SPLIT_RE = re.compile(r"([<＜])(\d+)([>＞])")


def actor_speaker_rows(text: str) -> list:
    """配音用的那份名单：``actor_entries`` 里 body 不为空的各行，顺序就是 <N> 的 N。"""
    return [r for r in actor_entries(text or "") if (r.get("body") or "").strip()]


def actor_index_by_name(text: str, name: str) -> int:
    """全名为 ``name`` 的那一位在 ``actor_speaker_rows`` 里的位置（从 1 起）；没有返回 0。"""
    target = (name or "").strip()
    if not target:
        return 0
    for i, row in enumerate(actor_speaker_rows(text), start=1):
        body, _motion = split_actor_motion((row.get("body") or "").strip())
        if body.strip() == target:
            return i
    return 0


def speaker_mark_map(rows: list, deleted_index: int) -> dict:
    """删掉第 ``deleted_index`` 位后，旧 N → 新 N。

    被删的人的话归讲员（剩下的人里有讲员）；没有讲员就归剩下的第一位。后面的人往前挪一位。
    """
    n = len(rows or [])
    if not (1 <= deleted_index <= n):
        return {}
    kept = [r for i, r in enumerate(rows, start=1) if i != deleted_index]
    if not kept:
        return {}
    target = next((i for i, r in enumerate(kept, start=1) if r.get("role") == "host"), 1)
    out = {}
    for i in range(1, n + 1):
        if i == deleted_index:
            out[i] = target
        else:
            out[i] = i if i < deleted_index else i - 1
    return out


def remap_speaker_marks(text: str, mapping: dict) -> str:
    """按 ``mapping`` 改 <N> / <Ns>。t452u: 连着的同一个人不再合成一段（每段是单独的一拍）。

    停顿 ``<0.5>`` 留在台词里。``<Ns>`` 仍是同一个人 N（字母 s 不是角色）。
    不在 ``mapping`` 里的 N 原样保留。写出时用规范的 ``<N>`` / ``<Ns>``。
    """
    if not text or not mapping:
        return text or ""
    from utility.speaking_marks import SpeechTurn, format_speaking_turns, parse_speaking_turns

    turns = parse_speaking_turns(text)
    if not turns:
        return text
    merged = []
    for turn in turns:
        turn.speaker = mapping.get(turn.speaker, turn.speaker)
        merged.append(SpeechTurn(turn.speaker, turn.text, turn.monologue, turn.cut_before))
    return format_speaking_turns(merged)


def same_actor_person(old_body: str, candidate_body: str) -> bool:
    """同一个人：有名字就按名字认；没有名字就按原来的性别/年龄/民族认。括号里的本场表现不算。"""
    from utility.actor_edit_fields import parse_actor_edit_fields

    old_base, _old_note = split_actor_motion(old_body or "")
    got_base, _got_note = split_actor_motion(candidate_body or "")
    if not old_base or not got_base or actor_is_absent(old_base) or actor_is_absent(got_base):
        return False
    old_name = (parse_actor_edit_fields(old_base).get("name") or "").strip()
    got_name = (parse_actor_edit_fields(got_base).get("name") or "").strip()
    if old_name:
        return got_name == old_name
    return old_base == got_base


def apply_person_identity(scene: dict, old_body: str, new_identity: str) -> bool:
    """把这一场里的同一个人改成新的性别/年龄/民族/名字。本场表现留着。改过返回 True。"""
    if not isinstance(scene, dict):
        return False
    new_base, _new_note = split_actor_motion(new_identity or "")
    new_base = (_person_body(new_base) or new_base).strip()
    if not new_base or actor_is_absent(new_base):
        return False
    text = str(scene.get("actor") or "")
    rows = actor_entries(text)
    hit = []
    already = []
    for i, row in enumerate(rows):
        if row.get("role") != "person":
            continue
        body = row.get("body") or ""
        base, _note = split_actor_motion(body)
        if same_actor_person(old_body, body) or same_actor_person(new_base, body):
            hit.append(i)
        if base == new_base:
            already.append(i)
    if not hit:
        return _rewrite_actor_refs(scene, old_body, new_base)
    if already and set(already) != set(hit):
        return False
    changed = False
    for i in hit:
        _old, note = split_actor_motion(rows[i].get("body") or "")
        body = _with_actor_motion(new_base, note)
        if body != (rows[i].get("body") or ""):
            rows[i]["body"] = body
            changed = True
    if changed:
        scene["actor"] = normalize_actor_text(format_actor_entries(rows))
    if _rewrite_actor_refs(scene, old_body, new_base):
        changed = True
    return changed


def _rewrite_actor_refs(scene: dict, old_body: str, new_base: str) -> bool:
    refs = scene.get("actor_refs")
    if not isinstance(refs, list):
        return False
    changed = False
    for ref in refs:
        if not isinstance(ref, dict) or ref.get("role") == "host":
            continue
        body = ref.get("body") or ""
        if not (same_actor_person(old_body, body) or same_actor_person(new_base, body)):
            continue
        _old, note = split_actor_motion(ref.get("body") or "")
        body = _with_actor_motion(new_base, note)
        if body != (ref.get("body") or ""):
            ref["body"] = body
            changed = True
    return changed


def apply_actor_delete(scene: dict, actor_text: str, deleted_index: int) -> bool:
    """从 ``scene`` 的名单（``actor_text``）里删掉第 ``deleted_index`` 位，并改 speaking 的 <N>。

    speaking_timing 记录还对得上原 speaking 时，里面每段的 speaker 用同一张表改，并改记新的 speaking，
    这样已有的分段时间不会因为 speaking 变了而作废。只剩这一位时不删，返回 False。
    """
    rows = actor_speaker_rows(actor_text)
    if len(rows) <= 1 or not (1 <= deleted_index <= len(rows)):
        return False
    mapping = speaker_mark_map(rows, deleted_index)
    kept = [r for i, r in enumerate(rows, start=1) if i != deleted_index]
    scene["actor"] = normalize_actor_text(format_actor_entries(kept))
    old_speaking = scene.get("speak_action") or ""
    new_speaking = remap_speaker_marks(old_speaking, mapping)
    if new_speaking != old_speaking:
        scene["speak_action"] = new_speaking
    record = scene.get("speaking_timing")
    if isinstance(record, dict) and (record.get("text") or "").strip() == old_speaking.strip():
        for sec in record.get("sections") or []:
            if not isinstance(sec, dict):
                continue
            try:
                sp = int(sec.get("speaker") or 1)
            except (TypeError, ValueError):
                continue
            sec["speaker"] = mapping.get(sp, sp)
        record["text"] = new_speaking.strip()
    return True


# t224u: 频道（节目）级的 STORY 选项偏好：YT_tools_prefs.json 里 channel_prefs[<频道 key>] = {...}
CHANNEL_PREFS_KEY = "channel_prefs"


def channel_pref_get(channel: str, key: str, default=None):
    ch = (channel or "").strip()
    if not ch:
        return default
    try:
        allp = (config.load_yt_tools_prefs() or {}).get(CHANNEL_PREFS_KEY) or {}
        val = (allp.get(ch) or {}).get(key)
    except Exception:  # noqa: BLE001
        return default
    return default if val in (None, "") else val


def channel_pref_set(channel: str, **values) -> bool:
    """改一个就立刻存（不用点保存）。只更新传入的键。"""
    ch = (channel or "").strip()
    if not ch or not values:
        return False
    try:
        allp = dict((config.load_yt_tools_prefs() or {}).get(CHANNEL_PREFS_KEY) or {})
        cur = dict(allp.get(ch) or {})
        new = dict(cur)
        new.update({k: v for k, v in values.items() if v not in (None, "")})
        if new == cur:
            return False
        allp[ch] = new
        config.save_yt_tools_prefs({CHANNEL_PREFS_KEY: allp})
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ 频道偏好没有记下：{exc}")
        return False

