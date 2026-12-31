import os
import re
import uuid
import random
import glob
import json
import copy
import unicodedata
import zhconv

try:
    from pathlib import Path

    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent / ".env")
except ImportError:
    pass

from utility.file_util import safe_clipboard_json_copy
import config_channel



LANGUAGES = {
    "zh": "chinese",
    "tw": "chinese",
    "zh-cn": "chinese",
    "zh-tw": "chinese",
    "zh-hk": "chinese",
    "zh-mo": "chinese",
    "zh-sg": "chinese",
    "zh-my": "chinese",
    "zh-ph": "chinese",
    "zh-th": "chinese",
    "zh-vn": "chinese",
    "en": "english",
    "ja": "japanese",
    "ko": "korean",
    "fr": "french",
    "de": "german",
    "es": "spanish",
}


# scnge / Gemini ``{language}``、Grok audio、NotebookLM 封面共用
SCENE_GENERATION_LANGUAGE_LABELS = {
    "tw": "Traditional Chinese",
    "zh": "Simplified Chinese",
    "en": "English",
}


def normalize_yt_language(ui_language_key: str) -> str:
    """队列 ``yt_language`` / ``language`` → ``tw`` | ``zh`` | ``en``。"""
    k = str(ui_language_key or "tw").strip().lower().replace("_", "-")
    if not k:
        return "tw"
    if k == "english" or k.startswith("en"):
        return "en"
    if k in ("zh", "zh-cn", "cn", "sc", "simp", "simplified"):
        return "zh"
    if k in ("tw", "zh-tw", "tc", "trad", "traditional"):
        return "tw"
    if k in LANGUAGES:
        val = LANGUAGES[k]
        if val == "english":
            return "en"
        if k == "zh":
            return "zh"
        if val == "chinese":
            if "tw" in k:
                return "tw"
            if k in ("zh", "zh-cn"):
                return "zh"
            return "tw"
    return "tw"


def llm_language_label(ui_language_key: str) -> str:
    """UI 语种码 → scnge/Gemini ``{language}`` 等提示词语言名。

    ``tw`` → Traditional Chinese；``zh`` → Simplified Chinese；``en`` → English。
    """
    k = normalize_yt_language(ui_language_key)
    return SCENE_GENERATION_LANGUAGE_LABELS.get(k, "Traditional Chinese")


def audio_language_label(ui_language_key: str) -> str:
    """Grok / NotebookLM 口播与旁白的目标语言（与 ``llm_language_label`` 一致）。"""
    return llm_language_label(ui_language_key)


def notebooklm_infographic_language_click_names(ui_language_key: str) -> list[str]:
    """NotebookLM Customize Infographic 语言下拉可点击项（按优先级）。"""
    k = normalize_yt_language(ui_language_key)
    if k == "zh":
        return [
            "中文 (简体)",
            "中文（简体）",
            "Simplified Chinese",
            "简体中文",
            "Chinese (Simplified)",
        ]
    if k == "en":
        return ["English", "英语", "英文"]
    return [
        "中文 (繁體)",
        "中文（繁體）",
        "Traditional Chinese",
        "繁體中文",
        "Chinese (Traditional)",
    ]


def chinese_convert(text, language):
    if language == "zh":
        return zhconv.convert(text, 'zh-cn')
    elif language == "tw":
        return zhconv.convert(text, 'zh-tw')
    else:
        return text


# =============================================================================
# Speaker/Host 角色与风格定义 - 供 GUI、downloader 等模块共享
# 格式: gender/age/race | style（如 man/mature/chinese | realistic）
# 旁白/人物下拉：从 AI_MEDIA/avatar/voices.json 各条目的 name 动态加载（与 Voicebox 同源），
# 仅当文件缺失或解析失败时使用下方回退列表。
# =============================================================================
VISUAL_STYLE_OPTIONS = [
    "写实 (Realistic)",
    "三维卡通 (Pixar-Art-Cartoon)",
    "中国画 (Chinese-Painting)",
    "水彩 (Watercolor)",
    "油画 (Oil-Painting)",
    "黑白连环画 (Ink-Comic)",
    "黏土动画 (Claymation)",
    "复古胶片 (Vintage-Film)",
    "魔幻现实主义 (Magical-Realism)"
]

# 旧下拉名并进上面的「中文 (English)」，已保存的项目仍能对上。
_VISUAL_STYLE_ALIASES = {
    "写实": "写实 (Realistic)",
    "realistic": "写实 (Realistic)",
    "三维卡通": "三维卡通 (Pixar-Art Cartoon)",
    "pixar-art cartoon": "三维卡通 (Pixar-Art Cartoon)",
    "pixar-art cartoon + realistic": "三维卡通 (Pixar-Art Cartoon)",
    "cartoon": "三维卡通 (Pixar-Art Cartoon)",
    "3D Cartoon Style": "三维卡通 (Pixar-Art Cartoon)",
    "中国画": "中国画 (Chinese Painting)",
    "中国画(水墨/花鸟/山水)": "中国画 (Chinese Painting)",
    "pixar-art cartoon + 中国画(水墨/花鸟/山水)": "中国画 (Chinese Painting)",
    "realistic + 中国画(水墨/花鸟/山水)": "中国画 (Chinese Painting)",
    "水彩": "水彩 (Watercolor)",
    "Watercolor Painting Style": "水彩 (Watercolor)",
    "油画": "油画 (Oil Painting)",
    "西洋画(油画/水彩)": "油画 (Oil Painting)",
    "Oil Painting Style": "油画 (Oil Painting)",
    "铅笔素描": "黑白连环画 (Ink Comic)",
    "Pencil Drawing Style": "黑白连环画 (Ink Comic)",
    "黑白连环画": "黑白连环画 (Ink Comic)",
    "黏土动画": "黏土动画 (Claymation)",
    "Claymation Style": "黏土动画 (Claymation)",
    "复古胶片": "复古胶片 (Vintage-Film)",
    "复古(胶片/旧照片)": "复古胶片 (Vintage-Film)",
    "魔幻现实主义": "魔幻现实主义 (Magical-Realism)",
    "Magical Realism": "魔幻现实主义 (Magical-Realism)",
}


def match_visual_style(value: str) -> str:
    """当前列表里的名字原样返回，旧名字换成「中文 (English)」。对不上就返回空。"""
    raw = (value or "").strip()
    if raw in VISUAL_STYLE_OPTIONS:
        return raw
    return _VISUAL_STYLE_ALIASES.get(raw, "")


# 形象图按画面风格分目录：AVATAR_PATH/<风格词>/<stem>.png，例 avatar/Pixar-Art-Cartoon/woman_民国_chinese.png。
# 找不到再找 AVATAR_PATH/Realistic/，最后 AVATAR_PATH 根目录。_blank.png、voices*.json、voice/ 仍在根目录。
AVATAR_FALLBACK_STYLE = "Realistic"


def visual_style_token(style: str) -> str:
    """'三维卡通 (Pixar-Art Cartoon)' → 'Pixar-Art-Cartoon'；'魔幻现实主义 (Magical Realism)' → 'Magical-Realism'。

    旧名字先按 match_visual_style 对上；取括号里的英文，空格换成 '-'。认不出返回 ""。
    """
    raw = (style or "").strip()
    if not raw:
        return ""
    matched = match_visual_style(raw) or raw
    english = ""
    if "(" in matched and matched.rstrip().endswith(")"):
        english = matched[matched.rfind("(") + 1 : matched.rstrip().rfind(")")].strip()
    elif matched and all(ord(c) < 128 for c in matched):
        english = matched
    english = "-".join(english.replace("_", " ").split())
    for ch in '<>:"/\\|?*':
        english = english.replace(ch, "-")
    return english.strip(" .-")


def channel_avatar_library(channel=""):
    from utility.story_resources import library_root
    return library_root(channel)


def avatar_style_dirs(style: str = "") -> list:
    """形象图查找顺序：avatar/<当前风格>/ → avatar/Realistic/ → avatar/。"""
    out = []
    token = visual_style_token(style)
    for one in (token, AVATAR_FALLBACK_STYLE):
        if one:
            path = os.path.join(channel_avatar_library(), one)
            if path not in out:
                out.append(path)
    out.append(channel_avatar_library())
    return out


def avatar_style_dest_dir(style: str = "") -> str:
    """讲员 / 通用形象图贴图保存的目录：avatar/<当前风格>/（认不出风格时用 Realistic）。"""
    return os.path.join(channel_avatar_library(), visual_style_token(style) or AVATAR_FALLBACK_STYLE)


# 形象图可用的格式，按优先顺序：同一层同一个 stem 有多种时用 .png。
AVATAR_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
AVATAR_IMAGE_EXTS_LABEL = "(png|jpg|jpeg|webp)"


def avatar_image_stem(name: str) -> str:
    """去掉已带的图片扩展名（大小写不限），返回 stem。"""
    raw = (name or "").strip()
    low = raw.lower()
    for ext in AVATAR_IMAGE_EXTS:
        if low.endswith(ext):
            return raw[: -len(ext)]
    return raw


def find_image_by_stem(folder: str, stem: str) -> str:
    """``folder`` 里 ``stem`` 的形象图：按 AVATAR_IMAGE_EXTS 顺序（.png 优先），扩展名大小写不限。找不到返回 ""。"""
    stem = avatar_image_stem(stem)
    if not folder or not stem or not os.path.isdir(folder):
        return ""
    for ext in AVATAR_IMAGE_EXTS:
        path = os.path.join(folder, stem + ext)
        if os.path.isfile(path):
            return path
    # 大小写敏感的文件系统上再按名字比一次（Windows 上上面已经命中）。
    try:
        names = os.listdir(folder)
    except OSError:
        return ""
    want = stem.lower()
    found = {}
    for fn in names:
        base, ext = os.path.splitext(fn)
        if base.lower() == want and ext.lower() in AVATAR_IMAGE_EXTS:
            found.setdefault(ext.lower(), os.path.join(folder, fn))
    for ext in AVATAR_IMAGE_EXTS:
        if ext in found and os.path.isfile(found[ext]):
            return found[ext]
    return ""


def find_avatar_image(stems, style: str = "") -> str:
    """按 avatar_style_dirs 的顺序，每一层依次试 ``stems``（例：全名 stem、前三段 stem），
    每个 stem 接受 .png / .jpg / .jpeg / .webp（.png 优先）。找不到返回 ""。"""
    if isinstance(stems, str):
        stems = [stems]
    stems = [s for s in (stems or []) if s]
    for folder in avatar_style_dirs(style):
        for stem in stems:
            path = find_image_by_stem(folder, stem)
            if path:
                return path
    return ""


find_avatar_png = find_avatar_image  # 旧名字，调用处不用改

# SCENE 窗「对话方式」。顺序即下拉顺序。生成场景 JSON 时整段说明追加到所选 LM 提示词末尾。
DIALOGUE_MODE_OPTIONS = [
    "解说带一人表演",
    "双人对话为主",
    "只有解说员",
    "只有人物表演",
]

_DIALOGUE_MODE_PROMPTS = {
    "解说带一人表演": """
*** DIALOGUE MODE: narrator with one performer
    ** This block overrides every host, actor, and speaking rule written above.
    ** There is no voiceover field.
    ** speaking is the whole conversation. <N> is the Nth person in actor, from 1, in the written order. Only one 讲员. actor holds at most four people, and 讲员 counts as one of them. At most three people speak. The fourth only appears and has no line. Never write <4>.
    ** The same person keeps speaking until the next <N>. About 10 seconds per scene (up to about 12 when needed so the story stays clear), 2-4 exchanges.
    ** Example: "<1> xxx, xxx。<2> xxx, xxx, xxx。<1> xxx。"
    ** Most scenes hold one story person and the third-party narrator (讲员) together. List them in the order they should be numbered.
    ** A few scenes may be two story people talking, with no 讲员 in that scene.
    ** Use only the host look already named in this prompt for 讲员. Do not invent another storyteller, and do not list the storyteller as 人物.
""",
    "双人对话为主": """
*** DIALOGUE MODE: two-person dialogue
    ** This block overrides every host, actor, and speaking rule written above.
    ** There is no voiceover field.
    ** speaking is the whole conversation. <N> is the Nth person in actor, from 1, in the written order. Only one 讲员. actor holds at most four people, and 讲员 counts as one of them. At most three people speak. The fourth only appears and has no line. Never write <4>.
    ** The same person keeps speaking until the next <N>. Usually two people; 2-4 exchanges, about 10 seconds per scene (up to about 12 when needed so the story stays clear).
    ** Example: "<1> xxx。<2> xxx, xxx。<1> xxx。" The same person keeps the same number in every scene.
    ** Most scenes are two story people talking. Those scenes have no 讲员.
    ** A minority of scenes may be carried by the third-party narrator. Narrator alone: actor is exactly 讲员 plus the host look already named in this prompt, and speaking uses <1>.
    ** One story person plus the narrator: list both, in the order their <N> numbers should follow.
    ** Keep those narrator scenes few. The body of the episode is people talking.
    ** Use only the host look already named in this prompt. Do not invent another storyteller.
""",
    "只有解说员": """
*** DIALOGUE MODE: narrator only
    ** This block overrides every host, actor, and speaking rule written above.
    ** There is no voiceover field.
    ** Every scene is the third-party narrator alone.
    ** actor is exactly H, a space, then the host look already named in this prompt (H = 讲员). No 人物.
    ** speaking is the narrator's line. Mark it <1>, or leave the marker off when only one person speaks.
    ** There is no second speaker.
""",
    "只有人物表演": """
*** DIALOGUE MODE: performers only
    ** This block overrides every host, actor, and speaking rule written above.
    ** There is no voiceover field. Do not write 讲员.
    ** speaking is the whole conversation. <N> is the Nth 人物 in actor, from 1. actor holds at most four 人物. At most three of them speak. The fourth only appears and has no line. Never write <4>.
    ** The same person keeps speaking until the next <N>. About 10 seconds per scene (up to about 12 when needed so the story stays clear), 2-4 exchanges.
    ** Example: "<1> xxx。<2> xxx, xxx。<1> xxx。"
    ** One story person: that person says the whole speaking, as <1> or with no marker.
""",
}


def normalize_dialogue_mode(mode: str) -> str:
    """合法的对话方式。空值或不认识的值用列表第一项。"""
    key = (mode or "").strip()
    if key in DIALOGUE_MODE_OPTIONS:
        return key
    return DIALOGUE_MODE_OPTIONS[0] if DIALOGUE_MODE_OPTIONS else ""


def dialogue_mode_instruction(mode: str = "") -> str:
    """对话方式已从界面移除。返回中性说明，忽略旧存值。"""
    return (
        "speaking 写场景的主要内容。多人说话时用 <1>、<2> 标出说话人；"
        "不必强加讲员，也不必强行写成对话，由内容决定。"
    )

_CHARACTER_PERSON_OPTIONS_FALLBACK = [
    "",
    "woman/mature/chinese",
    "man/mature/chinese",
    "woman/youth/chinese",
    "man/youth/chinese",
    "woman/mature/english",
    "man/mature/english",
    "woman/youth/english",
    "man/youth/english",
    "woman/grok/chinese",
    "man/grok/chinese",
    "woman/grok/english",
    "man/grok/english",
    "man/teen/chinese",
    "man/narrator/chinese",
    "woman/qin/chinese",
    "woman/qin-fast/chinese",
    "man/wj/chinese",
    "man/elon/english",
    "man/trump/english",
]


def load_character_person_options():
    """
    从 ``AVATAR_PATH/voices.json``（``D:\\AI_MEDIA\\avatar\\voices.json``）读取每条 ``name``
    （兼容 ``voice``），去重保序；首项固定为 ``""`` 供下拉留空。
    失败则返回 ``_CHARACTER_PERSON_OPTIONS_FALLBACK``。
    """
    path = os.path.join(channel_avatar_library(), "voices.json")
    if not os.path.isfile(path):
        return list(_CHARACTER_PERSON_OPTIONS_FALLBACK)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, UnicodeError, json.JSONDecodeError):
        return list(_CHARACTER_PERSON_OPTIONS_FALLBACK)
    if not isinstance(data, list):
        return list(_CHARACTER_PERSON_OPTIONS_FALLBACK)
    names = []
    for item in data:
        if not isinstance(item, dict):
            continue
        n = (item.get("name") or item.get("voice") or "").strip()
        if n:
            names.append(n)
    seen = set()
    uniq = []
    for n in names:
        if n not in seen:
            seen.add(n)
            uniq.append(n)
    if not uniq:
        return list(_CHARACTER_PERSON_OPTIONS_FALLBACK)
    return [""] + uniq


def reload_character_person_options():
    """重新从 ``voices.json`` 加载并写回 ``CHARACTER_PERSON_OPTIONS``（例如 JSON 更新后调用）。"""
    global CHARACTER_PERSON_OPTIONS
    CHARACTER_PERSON_OPTIONS = load_character_person_options()
    return CHARACTER_PERSON_OPTIONS


def narrator_person_options():
    """旁白下拉选项（不含空项；欢迎屏须始终选定一项）。"""
    opts = [x for x in load_character_person_options() if (x or "").strip()]
    if opts:
        return opts
    return [x for x in _CHARACTER_PERSON_OPTIONS_FALLBACK if (x or "").strip()]


def _is_transcript_segment_list(data) -> bool:
    """是否为 Whisper/字幕 JSON 片段列表（含 ``caption`` 字段）。"""
    if not isinstance(data, list) or not data:
        return False
    for item in data[:5]:
        if not isinstance(item, dict):
            return False
        if not (item.get("caption") or "").strip():
            return False
    return True


def segments_captions_to_plain_text(segments) -> str:
    """将 JSON 转录片段合并为纯文本，句间用 ``. `` 连接。"""
    parts = []
    for seg in segments or []:
        if not isinstance(seg, dict):
            continue
        cap = (seg.get("caption") or "").strip()
        if cap:
            parts.append(cap)
    return ". ".join(parts).strip()


def _parse_transcript_file_raw(raw: str) -> str:
    """从文件原始内容解析为纯文本（JSON 片段 / SRT / 纯文本）。"""
    raw = raw or ""
    stripped = raw.strip()
    if not stripped:
        return ""
    if stripped.startswith("[") or stripped.startswith("{"):
        try:
            data = json.loads(stripped)
            if _is_transcript_segment_list(data):
                return segments_captions_to_plain_text(data)
            if isinstance(data, dict) and (data.get("caption") or "").strip():
                return str(data["caption"]).strip()
        except (json.JSONDecodeError, TypeError):
            pass
    srt_text = extract_text_from_srt_content(raw)
    if srt_text:
        return srt_text.strip()
    return stripped


def fetch_text_from_json(script_path, output_path=None):
    try:
        with open(script_path, "r", encoding="utf-8") as f:
            raw = f.read()
    except OSError:
        return ""

    text_content = _parse_transcript_file_raw(raw)

    # 如果提供了输出路径，保存到文件
    if output_path:
        try:
            with open(output_path, "w", encoding="utf-8") as f:
                f.write(text_content)
            print(f"✅ 文本已保存: {output_path}")
        except Exception as e:
            print(f"⚠️ 保存文本文件失败: {str(e)}")

    return text_content


def read_transcript_text_from_transcribed_file(transcribed_file: str) -> str:
    """从 ``transcribed_file`` 读取纯文本。

    支持：``.srt.json`` / ``.json``（带时间戳片段）、``.srt``、``.txt`` 及任意纯文本文件。
    JSON 片段会合并为一句一段、以 ``. `` 连接的文稿。
    """
    path = (transcribed_file or "").strip()
    if not path or not os.path.isfile(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = f.read()
    except OSError:
        return ""
    return _parse_transcript_file_raw(raw)


def load_transcript_segments_from_transcribed_file(transcribed_file: str) -> list | None:
    """若 ``transcribed_file`` 为带时间戳的 JSON 片段列表则返回；否则 ``None``。

    纯文本 / SRT 不在此合成单段 JSON——当前代码库无依赖时间轴的读取方。
    """
    path = (transcribed_file or "").strip()
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = f.read()
    except OSError:
        return None
    stripped = (raw or "").strip()
    if not stripped.startswith("["):
        return None
    try:
        data = json.loads(stripped)
    except (json.JSONDecodeError, TypeError):
        return None
    if not _is_transcript_segment_list(data):
        return None
    return data


def read_transcript_text_from_video_detail(video_detail: dict) -> str:
    """频道列表 ``video_detail``：仅从 ``transcribed_file`` 读原文（不用冗余 ``content`` 字段）。"""
    if not isinstance(video_detail, dict):
        return ""
    return read_transcript_text_from_transcribed_file(
        (video_detail.get("transcribed_file") or "").strip()
    )


def transcribed_file_is_usable(transcribed_file: str) -> bool:
    """``transcribed_file`` 存在且能读出非空文本。"""
    return bool(read_transcript_text_from_transcribed_file(transcribed_file))


def migrate_content_to_transcribed_file(item: dict, *, media_dir: str = "") -> None:
    """``content`` 退场前：若 ``transcribed_file`` 无效且有条目内 ``content``，则写入文件再 ``pop content``。"""
    if not isinstance(item, dict):
        return
    tfp = (item.get("transcribed_file") or "").strip()
    if transcribed_file_is_usable(tfp):
        item.pop("content", None)
        return
    legacy = (item.get("content") or "").strip()
    if not legacy:
        item.pop("content", None)
        return
    out_path = tfp
    if not out_path:
        md = (media_dir or "").strip()
        if not md:
            return
        os.makedirs(md, exist_ok=True)
        stem = (item.get("id") or item.get("upload_date") or "legacy").strip()
        stem = re.sub(r'[<>:"/\\|?*]', "_", stem)[:80] or "legacy"
        out_path = os.path.join(md, f"{stem}_legacy.txt")
        n = 0
        while os.path.isfile(out_path) and not transcribed_file_is_usable(out_path):
            n += 1
            out_path = os.path.join(md, f"{stem}_legacy_{n}.txt")
            if n > 99:
                return
    else:
        parent = os.path.dirname(os.path.abspath(out_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
    try:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(legacy)
        item["transcribed_file"] = os.path.abspath(out_path)
        item.pop("content", None)
    except OSError:
        pass



def extract_text_from_srt_content(content):
    """
    从 SRT 字幕内容中提取纯文本（去掉序号、时间戳等）。
    可被 downloader、project_manager 等模块复用。

    Args:
        content: SRT 文件内容字符串

    Returns:
        提取的文本行用换行符拼接；若非 SRT 格式则原样返回输入；空输入返回 None。
    """
    if not content or not content.strip():
        return None

    # 使用正则表达式匹配 SRT 格式：序号\n时间戳\n文本内容\n\n
    pattern = r'^\d+\s*\n\s*\d{2}:\d{2}:\d{2}[,\d]+\s*-->\s*\d{2}:\d{2}:\d{2}[,\d]+\s*\n(.*?)(?=\n\d+\s*\n|\Z)'
    matches = re.findall(pattern, content, re.MULTILINE | re.DOTALL)

    text_lines = []
    for match in matches:
        text_block = match.strip()
        if text_block:
            lines = [line.strip() for line in text_block.split('\n') if line.strip()]
            text_lines.extend(lines)

    # 如果没有匹配到，使用备用方法：逐行解析
    if not text_lines:
        lines = content.split('\n')
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            if not line:
                i += 1
                continue
            if line.isdigit():
                i += 1
                if i < len(lines) and '-->' in lines[i]:
                    i += 1
                while i < len(lines):
                    text_line = lines[i].strip()
                    if not text_line:
                        break
                    if text_line.isdigit():
                        break
                    text_lines.append(text_line)
                    i += 1
            else:
                i += 1

    # 若未识别为 SRT 格式（如纯文本、转录稿），原样返回输入
    return '\n'.join(text_lines) if text_lines else content


def parse_json_from_text(text):
    """从文本中解析 JSON，处理可能的引号包裹问题"""
    if not text:
        return None

    text = safe_clipboard_json_copy(text)
    if not text.strip():
        return None

    text = text.strip()

    # 尝试直接解析
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    
    # 处理被引号包裹的情况：去除外层引号（可能是单引号或双引号）
    # 处理类似 "'[ ..." 或 '"[...' 的情况
    cleaned_text = text
    
    # 去除外层单引号
    if cleaned_text.startswith("'") and cleaned_text.endswith("'"):
        cleaned_text = cleaned_text[1:-1].strip()
        try:
            return json.loads(cleaned_text)
        except json.JSONDecodeError:
            pass
    
    # 去除外层双引号
    if cleaned_text.startswith('"') and cleaned_text.endswith('"'):
        cleaned_text = cleaned_text[1:-1].strip()
        try:
            return json.loads(cleaned_text)
        except json.JSONDecodeError:
            pass
    
    # 处理双重引号包裹的情况（如 "'[...'" 或 '"\'[...\'"')
    # 先去除外层单引号，再去除内层双引号
    if text.startswith("'\"") and text.endswith("\"'"):
        cleaned_text = text[2:-2].strip()
        try:
            return json.loads(cleaned_text)
        except json.JSONDecodeError:
            pass
    
    # 处理转义字符的情况
    # 尝试使用 ast.literal_eval 作为备选方案（仅当字符串看起来像 Python 字面量时）
    try:
        import ast
        # 如果字符串看起来像 Python 字符串字面量，尝试解析
        if (text.startswith('"') or text.startswith("'")) and (text.endswith('"') or text.endswith("'")):
            evaluated = ast.literal_eval(text)
            if isinstance(evaluated, str):
                return json.loads(evaluated)
            elif isinstance(evaluated, (list, dict)):
                return evaluated
    except (ValueError, SyntaxError):
        pass
    
    return None



def load_topics(channel: str) -> tuple[list, list, dict]:
    channel_path = get_channel_path(get_channel_id(channel)) if channel else None

    topics_file = os.path.join(channel_path, 'topics.json')
    tags_file = os.path.join(channel_path, 'tags.json')
    topic_choices = []
    topic_categories = []
    tag_features_map: dict = {}
    if os.path.exists(topics_file):
        try:
            with open(topics_file, 'r', encoding='utf-8') as f:
                loaded = json.load(f)
            if isinstance(loaded, list):
                topic_choices = loaded
            elif isinstance(loaded, dict):
                topic_choices = [loaded]
            for item in topic_choices:
                if isinstance(item, dict):
                    category = item.get('topic_category') or item.get('category')
                    if category and category not in topic_categories:
                        topic_categories.append(category)
        except (json.JSONDecodeError, OSError):
            pass
    if os.path.exists(tags_file):
        try:
            with open(tags_file, 'r', encoding='utf-8') as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                for k, v in loaded.items():
                    if not isinstance(k, str) or not k.strip():
                        continue
                    if isinstance(v, list):
                        tag_features_map[k.strip()] = [
                            str(x).strip() for x in v if x is not None and str(x).strip()
                        ]
        except (json.JSONDecodeError, OSError):
            pass
    return topic_choices, topic_categories, tag_features_map


# self.channel is like israle_zh,  need to get the 'isreale' part out
def fetch_resource_prefix(prefix, kernel):
    if kernel and len(kernel) > 0:
        if prefix != "":
            prefix = kernel[0] + "/" + prefix
        else:
            prefix = kernel[0]

        if len(kernel) > 1:
            kernel = kernel[1:]
        else:
            kernel = []
    return prefix, kernel



def find_matched_files(folder, prefix, post, kernel=None):
    if kernel is None:
        kernel = []
    
    # 查找所有匹配模式的文件
    pattern = f"{folder}/{prefix}*.{post}"
    matched_files = glob.glob(pattern)
    
    if not matched_files:
        if "/" in prefix:
            pattern = f"{folder}/*/*.{post}"
            matched_files = glob.glob(pattern)
            if not matched_files:
                prefix = prefix.split("/")[0]
                matched_files = glob.glob(pattern)
        else:
            pattern = f"{folder}/*.{post}"
            matched_files = glob.glob(pattern)

    if not matched_files:
        return None
    
    if not kernel:
        return matched_files
    
    # 计算每个文件的匹配度
    best_matches = []
    max_match_count = 0
    
    for file_path in matched_files:
        # 从文件名中提取关键词部分
        filename = os.path.basename(file_path)
        # 移除扩展名和前缀
        name_without_ext = filename.replace(f'.{post}', '')
        parts = name_without_ext.split('_')[1:]  # 跳过前缀部分
        
        # 移除最后的数字部分（如果存在）
        if parts and parts[-1].isdigit():
            parts = parts[:-1]
        
        # 计算匹配的关键词数量
        match_count = 0
        for keyword in kernel:
            if keyword.lower() in [part.lower() for part in parts]:
                match_count += 1
        
        print(f"📋 文件 {filename} 匹配到 {match_count} 个关键词: {parts}")
        
        # 更新最佳匹配
        if match_count > max_match_count:
            max_match_count = match_count
            best_matches = [file_path]
        elif match_count == max_match_count:
            best_matches.append(file_path)

    print(f"🎯 最佳匹配 ({max_match_count} 个关键词): {best_matches}")
    return best_matches



def find_matched_file(folder, prefix, post, kernel=None, used_files=None):
    best_matches = find_matched_files(folder, prefix, post, kernel) 
    if not best_matches or len(best_matches) == 0:
        return None
    
    if not used_files:
        return random.choice(best_matches)
    
    for i in range(len(best_matches)):
        choice = random.choice(best_matches)
        if not choice in used_files:
            return choice
        
    return choice







# =============================================================================
# 转录行为
# =============================================================================
# 字幕下载失败时，是否 fallback 到下载音频并用 Whisper 转录（默认关闭）
TRANSCRIBE_FALLBACK_TO_AUDIO = True

# 工作流里「音频转录」和「这一段转成文字」用哪一种把声音转成文字：
#   "whisper"  = 本机 Whisper
#   "voicebox" = 调 Voicebox 的 /transcribe 接口
# 想换的话直接改这一行，不用重启其它东西，重新打开工作流窗口就生效。
TRANSCRIBE_ENGINE = "voicebox"
# Voicebox 转录用哪个 Whisper 模型（/transcribe 的 model 字段）：base / small / medium / large / turbo；空 = 服务端默认
VOICEBOX_STT_MODEL = "medium"  # t142u: 实测 192.168.1.227 v0.5.0 只认 base/small/medium/large/turbo；whisper_medium → 400

# 长音频/视频转录成「带时间戳的文字」时，每一小段多少秒；一段一段转，再合起来。
TRANSCRIBE_CHUNK_SECONDS = 600
# 语音识别仍按上面的 600 秒一段来切。补标点不把这 10 分钟一次交给 Strata：
# 一次太长，模型答不完或格式不对时，整段会退回没有标点的原文。
# 真正交给 Strata 的长度在 utility/media_transcript.py 里按两分钟再切开。
TRANSCRIBE_LLM_BATCH_CHUNKS = 1
# 最后一步「判断每一句是谁说的」是单独的一次 LLM 调用，整段文字一起给它（上下文更全）。
# 文字太长时，按这个字数（含时间等）分成几个窗口，后一个窗口会带上前面已判断的几句。
TRANSCRIBE_SPEAKER_MAX_CHARS = 40000
# 补标点、判断说话人这两步自动调用 LLM(Strata)时，失败了自动重试几次。1 = 不重试。
# 失败（模型忙返回 503、没返回等）一次，就转到手动模式：打开 LLM 手动窗口，让人处理后把结果贴回来；
# 下一次 LLM 调用仍然先试自动。想先自动多试几次再转手动，把这个数改大
# （每次重试前多等 6 秒：6、12、18 秒…）。
TRANSCRIBE_LLM_RETRIES = 1


# =============================================================================
# 基础路径配置
# =============================================================================
# 媒体根目录：.env 里 AI_MEDIA_ROOT（Windows 默认 D:/AI_MEDIA）。
# 根目录就是本盘的 /AI_MEDIA 时，BASE_MEDIA_PATH 仍写成旧的 "/AI_MEDIA"，
# 这样已经存进项目 JSON 的旧路径和新算出来的路径字面一致；换了别的根目录才用新写法。
_LEGACY_MEDIA_ROOT = "/AI_MEDIA"
AI_MEDIA_ROOT = (
    os.environ.get("AI_MEDIA_ROOT") or ("D:/AI_MEDIA" if os.name == "nt" else _LEGACY_MEDIA_ROOT)
).strip().replace("\\", "/").rstrip("/")


def _same_dir(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


BASE_MEDIA_PATH = _LEGACY_MEDIA_ROOT if _same_dir(AI_MEDIA_ROOT, _LEGACY_MEDIA_ROOT) else AI_MEDIA_ROOT


def resolve_media_path(path: str) -> str:
    """旧 JSON 里的 ``/AI_MEDIA/...``、``D:/AI_MEDIA/...``、``D:\\AI_MEDIA\\...`` 换到当前媒体根目录。
    根目录没换时原样返回。"""
    if not path or BASE_MEDIA_PATH == _LEGACY_MEDIA_ROOT:
        return path
    norm = str(path).replace("\\", "/")
    m = re.match(r"^(?:[A-Za-z]:)?/AI_MEDIA(?=/|$)", norm)
    if not m:
        return path
    return BASE_MEDIA_PATH + norm[m.end():]


WORKING_MEDIA_PATH = f"{BASE_MEDIA_PATH}/working"
# 同一个 working 目录的本机绝对路径（D:\\AI_MEDIA\\working），给 Explorer / 下载 / 临时文件用
WORKING_DIR = os.path.normpath(os.path.abspath(WORKING_MEDIA_PATH))
INPUT_MEDIA_PATH = f"{BASE_MEDIA_PATH}/input"
DEFAULT_MEDIA_PATH = f"{BASE_MEDIA_PATH}/default"
BASE_PROGRAM_PATH = f"{BASE_MEDIA_PATH}/program"
# CLI / Hermes 运行时状态（队列、bridge、剪贴板、Chrome profile 记录等）
BASE_AIAGENT_PATH = f"{BASE_MEDIA_PATH}/aiagent"
AVATAR_PATH = f"{BASE_MEDIA_PATH}/avatar"
# 音色表与头像放在一起；人物/旁白下拉和 Voicebox 都读这一份
CHARACTER_PERSON_OPTIONS = load_character_person_options()
# 旧位置。新项目改在 program/<channel_id>/project/<pid>。
LEGACY_PROJECT_DATA_PATH = f"{BASE_MEDIA_PATH}/project"
PROJECT_DATA_PATH = LEGACY_PROJECT_DATA_PATH
PUBLISH_PATH = f"{BASE_MEDIA_PATH}/publish"


# =============================================================================
# 服务地址（service endpoints）：都可在 .env 里改，下面是当前默认值
# =============================================================================
def _env(name: str, default: str) -> str:
    return (os.environ.get(name) or default).strip()


def _env_list(name: str, default: str, sep: str = ",") -> list:
    """逗号（或 sep）分隔，去空、去重，保持顺序。"""
    out = []
    for part in _env(name, default).split(sep):
        part = part.strip()
        if part and part not in out:
            out.append(part)
    return out


# 本机 Strata（OpenAI 兼容）
STRATA_BASE_URL = _env("STRATA_BASE_URL", "http://192.168.1.140:8080/v1")
# /v1/models 的 id。当前是 Qwen4-35B-A3B UD-Q5_K_XL（上下文 128K，支持看图）。
STRATA_MODEL = _env("STRATA_MODEL", "qwen4-35b-a3b-ud-q5_k_xl")
#STRATA_BASE_URL = _env("STRATA_BASE_URL", "http://192.168.1.30:8080/v1")
#STRATA_BASE_URL = _env("STRATA_BASE_URL", "http://192.168.1.186:8080/v1")
# Voicebox TTS / ASR（旧变量名 VOICEBOX_BASE_URL 不变）
VOICEBOX_BASE_URL = _env("VOICEBOX_BASE_URL", "http://127.0.0.1:17493")  # t195u: Voicebox 装在本机
# 以下是 sd_image_processor 里已停用（DEPRECATED）的服务；10.0.0.x 是占位、不可达，照原样保留
COMFYUI_URL = _env("COMFYUI_URL", "http://192.168.1.36:8188")  # dead placeholder
# t229u / t230u: MOSS 图片编辑 ComfyUI 在 192.168.1.227:8188（t364u），不是本机 127.0.0.1
COMFYUI_MOSS_URL = _env("COMFYUI_MOSS_URL", "http://192.168.1.227:8188")
# Qwen(QN) 图片编辑在 192.168.1.30:8188，和 MOSS 不是同一台
COMFYUI_QN_URL = _env("COMFYUI_QN_URL", "http://192.168.1.30:8188")
# 2026-12-08: SeedVR2 增强 / 修复（原来的 MOSS 选项、尾帧增强、提高分辨率）和 Qwen 2511 在同一台 ASUS2060
COMFYUI_SEEDVR2_URL = _env("COMFYUI_SEEDVR2_URL", COMFYUI_QN_URL)
SD_WEBUI_URL = _env("SD_WEBUI_URL", "http://10.0.0.x:7860")  # dead placeholder
# t148u / t239u: MiniMax H3 图生视频的 ComfyUI（192.168.1.36 5070Ti 桌面，启动要加 --listen 0.0.0.0）
COMFYUI_VIDEO_URL = _env("COMFYUI_VIDEO_URL", "http://192.168.1.36:8188")
# 两台 ComfyUI 跑 MiniMax H3：I12700 在 192.168.1.36，asus-ai 在 192.168.1.185（两台都是 5070 Ti）。
# key 还是原来的 minimax_5070ti / minimax_5060（旧设置照样认），2026-12-08g 只把显示名改成机器名。
# 地址可用 COMFYUI_VIDEO_URL_5070TI / COMFYUI_VIDEO_URL_5060 覆盖。
# 两台都用 MiniMax_H3_api_5070.json（Blackwell，nvfp4、exact_low_vram）。
# t503u: 192.168.1.185 (asus-ai) 不再跑 MiniMax H3 / tela，改专跑 ComfyUI LTX-2.5（配说话唱歌）。
# MiniMax H3 ComfyUI 仅保留 I12700 (192.168.1.36)；tela 仅保留 I12700 (192.168.1.36) 与 AMD-5600 (192.168.1.102)。
MINIMAX_VARIANTS = {
    "minimax_5070ti": {"label": "MiniMax ComfyUI I12700", "url": _env("COMFYUI_VIDEO_URL_5070TI", "http://192.168.1.36:8188"),
                       "workflow": "MiniMax_H3_api_5070.json"},
}
# 「MiniMax 双机」（旧 key）：2026-12-08g 起 ComfyUI / tela 两个选项在全集提交时都多机一起做，谁先空出来谁接下一场。
MINIMAX_DUAL_KEY = "minimax_dual"
MINIMAX_DUAL_LABEL = "MiniMax 双机"
MINIMAX_TELA_KEY = "minimax_tela"
MINIMAX_TELA_LABEL = "MiniMax tela"
TELA_REF_SIZE = _env("TELA_REF_SIZE", "0.5mp")  # 每张参考图的像素预算（tela --ref path:0.5mp）
TELA_BRIDGE_URL_I12700 = _env("TELA_BRIDGE_URL_I12700", "http://192.168.1.36:8766")
TELA_BRIDGE_URL_AMD5600 = _env("TELA_BRIDGE_URL_AMD5600", "http://192.168.1.102:8766")
TELA_DEFAULT_VARIANT = "minimax_tela_i12700"
TELA_VARIANTS = {
    "minimax_tela_i12700": {"label": "MiniMax tela I12700", "url": TELA_BRIDGE_URL_I12700},
    "minimax_tela_amd5600": {"label": "MiniMax tela AMD-5600", "url": TELA_BRIDGE_URL_AMD5600},
}
# 2026-12-31: PI-H3 1.5 (4步 DWD) on Tela — 无说话/无需对口型的场景自动走 pih3（首尾帧，不送人物参考图），
# 有语音/需要对口型的场景继续走原来的 FastH3 OmniRef。可用 MINIMAX_TELA_PIH3_ENABLED=0 关闭。
MINIMAX_TELA_PIH3_ENABLED = _env("MINIMAX_TELA_PIH3_ENABLED", "1").lower() in ("1", "true", "yes", "on")
MINIMAX_TELA_PIH3_STEPS = int(_env("MINIMAX_TELA_PIH3_STEPS", "4") or 4)
MINIMAX_TELA_PIH3_SHIFT = _env("MINIMAX_TELA_PIH3_SHIFT", "12/3")
MINIMAX_TELA_PIH3_AUDIO_MODE = _env("MINIMAX_TELA_PIH3_AUDIO_MODE", "generate")
TELA_BRIDGE_URL_AI_ACER = _env("TELA_BRIDGE_URL_AI_ACER", "http://192.168.1.232:8766")
TELA_PIH3_VARIANTS = {
    "minimax_tela_i12700": {"label": "MiniMax tela I12700", "url": TELA_BRIDGE_URL_I12700},
    "minimax_tela_ai_acer": {"label": "MiniMax tela AI-ACER", "url": TELA_BRIDGE_URL_AI_ACER},
}
# 可选：用环境变量 MINIMAX_TELA_PIH3_BRIDGES 指定逗号分隔的 PI-H3 bridge URL 列表（覆盖默认 I12700 + AI-ACER）
MINIMAX_TELA_PIH3_BRIDGES = _env_list("MINIMAX_TELA_PIH3_BRIDGES", "")
if MINIMAX_TELA_PIH3_BRIDGES:
    TELA_PIH3_VARIANTS = {
        f"minimax_tela_pih3_{i + 1}": {"label": f"MiniMax tela PI-H3 #{i + 1}", "url": u.rstrip("/")}
        for i, u in enumerate(MINIMAX_TELA_PIH3_BRIDGES)
    }
# t503u: asus-ai (192.168.1.185) 专用 ComfyUI LTX-2.5（仅用于「配说话唱歌」）
LTX25_COMFY_URL = _env("LTX25_COMFY_URL", "http://192.168.1.185:8188")
LTX25_MACHINE_NAME = "asus-ai"
LTX25_SERVER_KEY = "ltx25_asus_ai"
LTX25_SERVER_LABEL = "LTX-2.5 ComfyUI asus-ai"
LTX25_WORKFLOW_FILE = _env("LTX25_WORKFLOW_FILE", "LTX25_16GB_1080p_Audio2Video_Split30s_LowVRAM_Locked_API.json")
LTX25_MAX_SECONDS = 30.0
LTX25_FPS = 24
# t509u: 「视频模型」三选一（MiniMax 固定 FastH3 / LTX / LongCat），用户可对所有视频类型手动选择
VIDEO_MODEL_OPTIONS = (("minimax", "MiniMax H3"), ("infinitetalk", "InfiniteTalk"), ("ltx", "LTX"), ("longcat", "LongCat"))
# t511u: InfiniteTalk（asus-ai 192.168.1.185 ComfyUI，832×480，6 步 + SageAttention，RTX VSR 1080p）
INFINITETALK_COMFY_URL = _env("INFINITETALK_COMFY_URL", LTX25_COMFY_URL)
INFINITETALK_SERVER_KEY = "infinitetalk_asus_ai"
INFINITETALK_SERVER_LABEL = "InfiniteTalk ComfyUI asus-ai"
INFINITETALK_WORKFLOW_FILE = _env("INFINITETALK_WORKFLOW_FILE", "InfiniteTalk_832x480_6step_Sage_RTX_VSR_1080p_API.json")
INFINITETALK_FPS = 25
# t516u: 同一个 asus-ai ComfyUI；旧 key "infinitetalk" 保持 6 步，"infinitetalk_4" 为 4 步
INFINITETALK_4_SERVER_KEY = "infinitetalk_4_asus_ai"
INFINITETALK_4_SERVER_LABEL = "InfiniteTalk 4步 ComfyUI asus-ai"
INFINITETALK_4_WORKFLOW_FILE = "InfiniteTalk_832x480_4step_Sage_RTX_VSR_1080p_API.json"
LONGCAT_COMFY_URL = _env("LONGCAT_COMFY_URL", LTX25_COMFY_URL)
LONGCAT_SERVER_KEY = "longcat_asus_ai"
LONGCAT_SERVER_LABEL = "LongCat ComfyUI asus-ai"
LONGCAT_WORKFLOW_FILE = _env("LONGCAT_WORKFLOW_FILE", "LongCat16_Avatar_INT8_RTX_VSR_1080p_API.json")
LONGCAT_FPS = 25


def default_video_model(video_kind: str = "") -> str:
    """t509u: 默认保持原有行为——配说话唱歌默认 LTX，其余视频类型默认 MiniMax。"""
    return "ltx" if str(video_kind or "").strip().lower() == "talk" else "minimax"


def normalize_video_model(value, *, video_kind: str = "") -> str:
    """t509u: 规范化视频模型选择 -> minimax / ltx / longcat；旧值 r2v_fast8 / r2v_pika6 映射为 minimax。"""
    raw = str(value or "").strip().lower()
    if raw in ("minimax", "ltx", "longcat", "infinitetalk"):
        return raw
    if raw in ("infinite_talk", "infinite-talk", "infinitetalk_asus_ai", "infinitetalk_4", "infinitetalk_4_asus_ai"):
        return "infinitetalk"
    if raw in ("ltx25", "ltx-2.5", "ltx_25"):
        return "ltx"
    if raw in ("r2v_fast8", "r2v_pika6", "fasth3", "pika", "i2v", "r2v"):
        return "minimax"
    return default_video_model(video_kind)
# 生场视频窗口里的两个 MiniMax 选项（单选的值还是 minimax_5070ti / minimax_tela，旧设置照样认）
MINIMAX_COMFY_DUAL_LABEL = "MiniMax H3 ComfyUI 双机"
MINIMAX_TELA_DUAL_LABEL = "MiniMax H3 tela 双机"


def minimax_backend_options() -> tuple:
    """单场生成的单选：ComfyUI I12700 / ComfyUI asus-ai / tela asus-ai / tela I12700（指定一台机器）。"""
    return (tuple((k, v["label"]) for k, v in MINIMAX_VARIANTS.items())
            + tuple((k, v["label"]) for k, v in TELA_VARIANTS.items()))


MINIMAX_DEFAULT_VARIANT = "minimax_5070ti"  # 不认识的 minimax_* → 5070Ti（192.168.1.36）


def is_minimax(backend) -> bool:
    return str(backend or "").strip().lower().startswith("minimax")


def _all_tela_variants() -> dict:
    merged = dict(TELA_VARIANTS)
    for k, v in TELA_PIH3_VARIANTS.items():
        if k not in merged:
            merged[k] = v
    return merged


def minimax_variant_key(backend) -> str:
    """tela、ComfyUI 的 key 原样返回；minimax_tela 保留为 tela 双机总开关；旧 minimax_5060 / minimax_dual → I12700。
    不是 MiniMax 返回 ''。"""
    b = str(backend or "").strip().lower()
    if not b.startswith("minimax"):
        return ""
    if b == MINIMAX_TELA_KEY or b in TELA_VARIANTS or b in TELA_PIH3_VARIANTS or b in MINIMAX_VARIANTS:
        return b
    return MINIMAX_DEFAULT_VARIANT


def is_tela(backend) -> bool:
    """t503u: minimax_tela（双机选项）或 TELA_VARIANTS / TELA_PIH3_VARIANTS 里的具体机器 → True。"""
    b = str(backend or "").strip().lower()
    return b == MINIMAX_TELA_KEY or b in TELA_VARIANTS or b in TELA_PIH3_VARIANTS


def tela_variant(backend) -> dict:
    """{'key', 'label', 'url', 'workflow': '', 'tela': True}；不是具体机器 key 时用第一台在线配置的 tela（I12700）。"""
    key = str(backend or "").strip().lower()
    all_v = _all_tela_variants()
    if key not in all_v:
        key = TELA_DEFAULT_VARIANT if TELA_DEFAULT_VARIANT in all_v else next(iter(all_v))
    return dict(all_v[key], key=key, workflow="", tela=True)


def minimax_variant(backend) -> dict:
    """{'key', 'label', 'url', 'workflow'(绝对路径)}。"""
    key = minimax_variant_key(backend) or MINIMAX_DEFAULT_VARIANT
    if key not in MINIMAX_VARIANTS:  # t190u: 双机要先挑好一台（utility.minimax_dual.pick_dual_server）
        key = MINIMAX_DEFAULT_VARIANT
    v = dict(MINIMAX_VARIANTS[key])
    v["key"] = key
    v["workflow"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "workflow", v["workflow"])
    return v
# t200u: 已不用（MiniMax 固定 1024x576 / 576x1024）。t156u: MiniMax H3 分辨率分档（长边x短边，都要是 32 的倍数；方向按 16:9 / 9:16 自动换）。
#   有场景音频，或时长 > 10 秒（15 秒）→ SMALL；≤ 6 秒且没有音频 → XLARGE（t157u）；其余（10 秒）→ LARGE。
# t162u: 单画面时把起始图也接到 last_frame，锁住光线 / 环境（动作会更少）。设 1 打开。
MINIMAX_LOCK_LAST_FRAME = _env("MINIMAX_LOCK_LAST_FRAME", "0").lower() in ("1", "true", "yes", "on")

# 20261209: 导入视频 AI 补帧（RIFE 4.9，CUDA，tools/rife/）。源帧率 < VIDEO_IMPORT_RIFE_MAX_SRC_FPS（40）时
# 补帧到 STANDARD_FPS（48）：按 48fps 的时间戳插中间帧（30->48、25->48 也一步到位），不再用 ffmpeg fps= 硬复制帧。
# >= 40（50/59.94/60…）照旧用 ffmpeg 丢帧到 48。补帧不可用或失败时自动退回 ffmpeg（日志里会写）。关掉：.env 里 VIDEO_IMPORT_RIFE_ENABLED=0
VIDEO_IMPORT_RIFE_ENABLED = _env("VIDEO_IMPORT_RIFE_ENABLED", "1").lower() in ("1", "true", "yes", "on")
VIDEO_IMPORT_RIFE_MAX_SRC_FPS = float(_env("VIDEO_IMPORT_RIFE_MAX_SRC_FPS", "40"))
RIFE_TOOL_DIR = _env("RIFE_TOOL_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools", "rife"))
RIFE_CKPT = _env("RIFE_CKPT", "rife49.pth")
RIFE_PYTHON = _env("RIFE_PYTHON", "")  # 空 = 用 AIComposer 自己的 venv python（torch cu128，支持 RTX 50 系）
RIFE_BATCH = int(_env("RIFE_BATCH", "4"))
RIFE_TIMEOUT_SEC = int(_env("RIFE_TIMEOUT_SEC", "1800"))
# t498u: MiniMax 分辨率三档（按实际帧数，见 sd_image_processor.minimax_size_for）；.env 里写了同名变量会盖过这里的默认值
MINIMAX_SIZE_6S = _env("MINIMAX_SIZE_6S", "1344x768")  # ≤ 192 帧（≤ 8.00 秒）用，竖屏 768x1344（32 的倍数）
MINIMAX_SIZE_XLARGE = _env("MINIMAX_SIZE_XLARGE", "1312x736")  # 193–209 帧（8.71 秒）用，竖屏 736x1312
MINIMAX_SIZE_LARGE = _env("MINIMAX_SIZE_LARGE", "1184x672")  # 210–277 帧（9.42–11.54 秒，最长）用，竖屏 672x1184（原 1120x640 / 311 帧档已去掉）
MINIMAX_SIZE_SMALL = _env("MINIMAX_SIZE_SMALL", "832x480")
COMFYUI_WORKFLOW_DIR = _env("COMFYUI_WORKFLOW_DIR", r"\\10.0.0.179\wan22\ComfyUI\user\default\workflows")
WAN_I2V_URL = _env("WAN_I2V_URL", "http://10.0.0.231:9001")
WAN_S2V_URL = _env("WAN_S2V_URL", "http://10.0.0.222:9001")
INTERP_URL = _env("INTERP_URL", "http://10.0.0.235:9001")
# 视频增强服务，逗号分隔，去重后轮流用
ENHANCE_SERVERS = _env_list("ENHANCE_SERVERS", "http://10.0.0.235:5000")
# 收尾时扫描新生成视频的输出目录，分号分隔
WAN_OUTPUT_DIRS = _env_list("WAN_OUTPUT_DIRS", r"X:\output;W:\wan_video\output_mp4", sep=";")
# 频道列表拖放加水印成片 / 封面 webp（Youtube 摘要窗等）
INPUT_MEDIA_GEN_VIDEO_PATH = f"{PUBLISH_PATH}/gen_video"
TEMP_PATH_BASE = PROJECT_DATA_PATH  # 旧注释；临时文件在 program/<channel>/project/<pid>/temp


def publish_final_video_path(pid: str) -> str:
    """日常成片路径：``{PUBLISH_PATH}/{pid}_final.mp4``。这是压小后的版本，播放和发布用它。"""
    pid = (pid or "").strip()
    return os.path.join(PUBLISH_PATH, f"{pid}_final.mp4")


def publish_final_original_path(pid: str) -> str:
    """原画质成片路径：``{PUBLISH_PATH}/{pid}_final_original.mp4``。从临时成片拷过来，不再压缩。"""
    pid = (pid or "").strip()
    return os.path.join(PUBLISH_PATH, f"{pid}_final_original.mp4")


YT_TEXT_DOWNLOAD_JSON = os.path.join(BASE_PROGRAM_PATH, "YT_text_download.json")
YT_TOOLS_PREFS_JSON = os.path.join(BASE_AIAGENT_PATH, "YT_tools_prefs.json")
VIDEO_CHOICE_QUEUE_JSON = os.path.join(BASE_AIAGENT_PATH, "video_choice_queue.json")

# GUI 当前活动屏（跨进程：GUI 写入，CLI / Telegram 读取）
SCREEN_NONE = "none"
SCREEN_STORY_ROOT = "story_root"
SCREEN_STORY_SCENE = "story_scene"
SCREEN_VIDEO_LIST = "video_list"
SCREEN_YT_TOOLS = "yt_tools"
ACTIVE_SCREEN = SCREEN_NONE
ACTIVE_SCREEN_JSON = os.path.join(BASE_AIAGENT_PATH, "active_screen.json")

# GUI 窗口层级路径（跨进程）：如 list → list.story_root → list.story_root.scene
GUI_WINDOW_LEVEL_LIST = "list"
GUI_WINDOW_LEVEL_STORY = "story_root"
GUI_WINDOW_LEVEL_SCENE = "scene"
GUI_WINDOW_PATH_JSON = os.path.join(BASE_AIAGENT_PATH, "gui_window_path.json")
_gui_window_path: list[str] = []
GUI_LAUNCH_SOURCE_JSON = os.path.join(BASE_AIAGENT_PATH, "gui_launch_source.json")
GUI_LAUNCH_MANUAL = "manual"
GUI_LAUNCH_QUEUE = "queue"
CLI_BRIDGE_REQUEST_JSON = os.path.join(BASE_AIAGENT_PATH, "cli_bridge_request.json")
CLI_BRIDGE_REPLY_JSON = os.path.join(BASE_AIAGENT_PATH, "cli_bridge_reply.json")
# GUI 写心跳，CLI 读：区分「GUI 没跑」与「GUI 主线程卡住」
CLI_BRIDGE_HEARTBEAT_JSON = os.path.join(BASE_AIAGENT_PATH, "cli_bridge_heartbeat.json")
WHOLE_STORY_IMAGES_JSON = os.path.join(BASE_AIAGENT_PATH, "whole_story_images.json")
COVER_GENERATION_CHOICE_JSON = os.path.join(
    BASE_AIAGENT_PATH, "cover_generation_choice.json"
)
SCENE_GENERATION_CHOICE_JSON = os.path.join(
    BASE_AIAGENT_PATH, "scene_generation_choice.json"
)
SCENE_CHOICE_PICK_JSON = os.path.join(BASE_AIAGENT_PATH, "scene_choice_pick.json")
GEMINI_SCENES_PICK_JSON = os.path.join(BASE_AIAGENT_PATH, "gemini_scenes_pick.json")
GEMINI_SCENES_VARIANT_COUNT = 3
GROK_SCENE_VIDEOS_JSON = os.path.join(BASE_AIAGENT_PATH, "grok_scene_videos.json")
# grv / nbv 用的 Grok video 提示词变体序号（见 GROK_SCENE_VIDEO_NB_VARIANTS），与场景数无关
GROK_SCENE_VIDEO_NB_JSON = os.path.join(BASE_AIAGENT_PATH, "grok_scene_video_nb.json")
CHROME_PROFILES_USED_JSON = os.path.join(BASE_AIAGENT_PATH, "chrome_profiles_used.json")
# nbi 上次成功 launch 的 Chrome profile；下次 Hermes client 自动切到下一个
NOTEBOOKLM_LAST_PROFILE_JSON = os.path.join(
    BASE_AIAGENT_PATH, "notebooklm_last_profile.json"
)
# HermesChromeCDP 当前占着 9222 的 profile（nbi/grv/scnge 换号依据）
HERMES_CDP_ACTIVE_PROFILE_JSON = os.path.join(
    BASE_AIAGENT_PATH, "hermes_cdp_active_profile.json"
)
PROGRAM_CLIPBOARD_JSON = os.path.join(BASE_AIAGENT_PATH, "program_clipboard.json")
CLI_PICK_NEXT_LOG = os.path.join(BASE_AIAGENT_PATH, "cli_pick_next.log")
CLI_STORY_PICKUP_LOG = os.path.join(BASE_AIAGENT_PATH, "cli_story_pickup.log")
_AIAGENT_RUNTIME_MIGRATION_FLAG = os.path.join(
    BASE_AIAGENT_PATH, ".migrated_runtime_from_program_v1"
)
_AIAGENT_RUNTIME_FILES_FROM_PROGRAM = (
    "YT_tools_prefs.json",
    "video_choice_queue.json",
    "active_screen.json",
    "gui_window_path.json",
    "gui_launch_source.json",
    "cli_bridge_request.json",
    "cli_bridge_reply.json",
    "cli_bridge_heartbeat.json",
    "whole_story_images.json",
    "scene_choice_pick.json",
    "gemini_scenes_pick.json",
    "grok_scene_videos.json",
    "grok_scene_video_nb.json",
    "chrome_profiles_used.json",
    "notebooklm_last_profile.json",
    "hermes_cdp_active_profile.json",
    "program_clipboard.json",
    "cli_pick_next.log",
    "cli_story_pickup.log",
)


def ensure_aiagent_path() -> str:
    """确保 ``BASE_AIAGENT_PATH`` 存在。"""
    try:
        os.makedirs(BASE_AIAGENT_PATH, exist_ok=True)
    except OSError:
        pass
    return BASE_AIAGENT_PATH


def gemini_scenes_json_path(index: int) -> str:
    """``Gemini_Scenes_1.json`` … 保存在 ``aiagent/``。"""
    ensure_aiagent_path()
    i = max(1, int(index))
    return os.path.join(BASE_AIAGENT_PATH, f"Gemini_Scenes_{i}.json")


INFOGRAPHIC_COVER_COUNT = 3


def sanitize_cover_filename_stem(title: str) -> str:
    """NotebookLM artifact 标题 → 安全文件名 stem（无扩展名）。"""
    t = unicodedata.normalize("NFKC", (title or "").strip())
    if not t:
        return ""
    bad = '\\/:*?"<>|\r\n\t'
    s = "".join(c if c not in bad else "_" for c in t)
    s = re.sub(r"_+", "_", s).strip("._ ")
    if len(s) > 180:
        s = s[:180].rstrip("._ ")
    return s


def infographic_cover_path(index: int) -> str:
    """``itc`` 封面固定槽位：``aiagent/Infographic_1.png`` …"""
    ensure_aiagent_path()
    i = max(1, int(index))
    return os.path.join(BASE_AIAGENT_PATH, f"Infographic_{i}.png")


def infographic_cover_paths(count: int | None = None) -> list[str]:
    n = max(1, int(count or INFOGRAPHIC_COVER_COUNT))
    return [infographic_cover_path(i) for i in range(1, n + 1)]


def resolve_infographic_cover_path(index: int) -> str:
    """选封面时从磁盘读槽位文件（支持手动覆盖 ``Infographic_N.*``）。"""
    canonical = infographic_cover_path(index)
    if os.path.isfile(canonical):
        return os.path.normpath(os.path.abspath(canonical))
    parent = os.path.dirname(canonical)
    stem = f"Infographic_{max(1, int(index))}"
    for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"):
        cand = os.path.join(parent, stem + ext)
        if os.path.isfile(cand):
            return os.path.normpath(os.path.abspath(cand))
    return os.path.normpath(os.path.abspath(canonical))


def existing_infographic_cover_paths(count: int | None = None) -> list[str]:
    """``itcs``：磁盘上已存在的封面槽位（按序号 1…N）。"""
    n = max(1, int(count or INFOGRAPHIC_COVER_COUNT))
    out: list[str] = []
    for i in range(1, n + 1):
        p = resolve_infographic_cover_path(i)
        if os.path.isfile(p):
            out.append(os.path.normpath(os.path.abspath(p)))
    return out


def infographic_covers_complete(count: int | None = None) -> bool:
    n = max(1, int(count or INFOGRAPHIC_COVER_COUNT))
    return len(existing_infographic_cover_paths(n)) >= n


def infographic_slot_files_for_pick(count: int | None = None) -> list[str]:
    """``itc`` / ``itcs`` Telegram 选图：优先 session 记录，再 ``Infographic_1…N``。"""
    n = max(1, int(count or INFOGRAPHIC_COVER_COUNT))
    try:
        from utility.telegram_session import load_whole_story_images

        session = [
            os.path.normpath(os.path.abspath(p))
            for p in (load_whole_story_images() or [])
            if p and os.path.isfile(p)
        ]
        if len(session) >= n:
            return session[:n]
    except Exception:
        pass
    out: list[str] = []
    for i in range(1, n + 1):
        p = resolve_infographic_cover_path(i)
        if os.path.isfile(p):
            out.append(os.path.normpath(os.path.abspath(p)))
    return out


def migrate_aiagent_runtime_files_from_program() -> None:
    """一次性把旧 ``program/`` 下的 CLI 运行时文件迁到 ``aiagent/``。"""
    import shutil

    if os.path.isfile(_AIAGENT_RUNTIME_MIGRATION_FLAG):
        return
    ensure_aiagent_path()
    moved = False
    for name in _AIAGENT_RUNTIME_FILES_FROM_PROGRAM:
        old = os.path.join(BASE_PROGRAM_PATH, name)
        new = os.path.join(BASE_AIAGENT_PATH, name)
        if not os.path.isfile(old):
            continue
        try:
            if os.path.isfile(new):
                os.remove(old)
            else:
                shutil.move(old, new)
            moved = True
        except OSError:
            pass
    try:
        with open(_AIAGENT_RUNTIME_MIGRATION_FLAG, "w", encoding="utf-8") as f:
            f.write("ok\n")
    except OSError:
        if moved:
            pass
        else:
            return
    if moved:
        print(f"✓ CLI 运行时文件已迁到 {BASE_AIAGENT_PATH}")


migrate_aiagent_runtime_files_from_program()


def set_active_screen(name: str) -> str:
    """记住当前 GUI 屏（内存 + ``active_screen.json``）。"""
    global ACTIVE_SCREEN
    allowed = {SCREEN_NONE, SCREEN_STORY_ROOT, SCREEN_STORY_SCENE}
    value = (name or SCREEN_NONE).strip() or SCREEN_NONE
    if value not in allowed:
        value = SCREEN_NONE
    ACTIVE_SCREEN = value
    try:
        ensure_aiagent_path()
        with open(ACTIVE_SCREEN_JSON, "w", encoding="utf-8") as f:
            json.dump({"screen": ACTIVE_SCREEN}, f, ensure_ascii=False)
    except OSError:
        pass
    return ACTIVE_SCREEN


def get_active_screen() -> str:
    """读取当前活动屏；CLI 进程以文件为准。"""
    global ACTIVE_SCREEN
    path = ACTIVE_SCREEN_JSON
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                name = (data.get("screen") or "").strip()
                if name:
                    ACTIVE_SCREEN = name
                    return ACTIVE_SCREEN
        except (OSError, json.JSONDecodeError):
            pass
    return ACTIVE_SCREEN or SCREEN_NONE


def _normalize_gui_window_path(parts: list[str] | tuple[str, ...] | None) -> list[str]:
    allowed = {
        GUI_WINDOW_LEVEL_LIST,
        GUI_WINDOW_LEVEL_STORY,
        GUI_WINDOW_LEVEL_SCENE,
    }
    out: list[str] = []
    for raw in parts or []:
        level = (raw or "").strip()
        if not level or level not in allowed:
            continue
        if out and out[-1] == level:
            continue
        out.append(level)
    return out


def load_gui_window_path() -> list[str]:
    """从 ``gui_window_path.json`` 读窗口层级路径。"""
    global _gui_window_path
    path = GUI_WINDOW_PATH_JSON
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                parts = data.get("path")
                if isinstance(parts, list):
                    _gui_window_path = _normalize_gui_window_path(parts)
                    return list(_gui_window_path)
        except (OSError, json.JSONDecodeError):
            pass
    return list(_gui_window_path)


def save_gui_window_path(parts: list[str] | tuple[str, ...] | None) -> str:
    """写窗口层级路径到 JSON，返回点分字符串如 ``list.story_root``。"""
    global _gui_window_path
    _gui_window_path = _normalize_gui_window_path(parts)
    try:
        ensure_aiagent_path()
        with open(GUI_WINDOW_PATH_JSON, "w", encoding="utf-8") as f:
            json.dump({"path": _gui_window_path}, f, ensure_ascii=False)
    except OSError:
        pass
    return get_gui_window_path_str()


def get_gui_window_path() -> list[str]:
    """当前窗口层级（内存优先，否则读盘）。"""
    if _gui_window_path:
        return list(_gui_window_path)
    return load_gui_window_path()


def get_gui_window_path_str() -> str:
    return ".".join(get_gui_window_path())


def set_gui_window_path(parts: list[str] | tuple[str, ...] | None) -> str:
    return save_gui_window_path(parts)


def push_gui_window_level(level: str) -> str:
    parts = get_gui_window_path()
    level = (level or "").strip()
    if not level:
        return get_gui_window_path_str()
    if parts and parts[-1] == level:
        return get_gui_window_path_str()
    parts.append(level)
    return save_gui_window_path(parts)


def pop_gui_window_level(*, to_level: str = "") -> str:
    parts = get_gui_window_path()
    target = (to_level or "").strip()
    if target:
        while parts and parts[-1] != target:
            parts.pop()
        if parts and parts[-1] == target:
            parts = parts[: parts.index(target) + 1]
        else:
            parts = [target] if target in {
                GUI_WINDOW_LEVEL_LIST,
                GUI_WINDOW_LEVEL_STORY,
                GUI_WINDOW_LEVEL_SCENE,
            } else []
    elif parts:
        parts.pop()
    return save_gui_window_path(parts)


def reset_gui_window_path() -> str:
    return save_gui_window_path([])


# Chrome / Gemini（CLI ``gemini``）。Playwright 经 CDP 连接，不需要管理员权限。
CHROME_EXE = (os.environ.get("CHROME_EXE") or r"C:\Program Files\Google\Chrome\Application\chrome.exe").strip()
CHROME_REMOTE_DEBUGGING_PORT = int(os.environ.get("CHROME_REMOTE_DEBUGGING_PORT") or "9222")
CHROME_USER_DATA_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA") or "",
    "Google",
    "Chrome",
    "User Data",
)
# Hermes CLI（scnge / nbi / grv / itc）专用 Chrome 数据目录；与日常 Chrome 隔离。
# 默认：%LOCALAPPDATA%\\HermesChromeCDP\\Profile 1…4
CHROME_CDP_USER_DATA_DIR = (
    os.environ.get("CHROME_CDP_USER_DATA_DIR")
    or os.path.join(os.environ.get("LOCALAPPDATA") or "", "HermesChromeCDP")
).strip()
# Telegram 询问 owner 时按此列表编号（回复 1/2/3/4/5/6）
# CLI 编号 1–6 → 邮箱；directory 为 HermesChromeCDP 内文件夹名（与日常 Chrome 无关）。
# 若 directory 与 Local State 不一致，browser_tasks 会按已登录邮箱自动纠正。
# 账号列表放在本机 .env 的 CHROME_PROFILES_JSON 里（不进代码库），例：
# CHROME_PROFILES_JSON='[{"label": "you@example.com", "directory": "Default"}]'
def _load_chrome_profiles() -> list:
    import json as _json

    raw = (os.environ.get("CHROME_PROFILES_JSON") or "").strip()
    if raw:
        try:
            rows = _json.loads(raw)
            rows = [r for r in rows if isinstance(r, dict) and r.get("label")]
            if rows:
                return [{"label": str(r["label"]), "directory": str(r.get("directory") or "Default")} for r in rows]
        except ValueError as exc:
            print(f"⚠️ CHROME_PROFILES_JSON 解析失败：{exc}")
    return [{"label": "profile-1", "directory": "Default"}]


GEMINI_CHROME_PROFILES = _load_chrome_profiles()
# Grok Imagine（``grv``）轮换账号：GEMINI_CHROME_PROFILES 的 1-based 编号（非 Chrome 文件夹名）；.env 的 GROK_IMAGINE_PROFILE_INDICES，如 1,6
GROK_IMAGINE_PROFILE_INDICES = [
    int(x) for x in re.split(r"[,\s]+", os.environ.get("GROK_IMAGINE_PROFILE_INDICES") or "1") if x.strip().isdigit()
] or [1]
# 当前选中的账号（交互选号后会改这个值）
GEMINI_CHROME_PROFILE = GEMINI_CHROME_PROFILES[0]["label"]
GEMINI_CHROME_PROFILE_DIRECTORY = (
    os.environ.get("GEMINI_CHROME_PROFILE_DIRECTORY") or ""
).strip()
GEMINI_URL = "https://gemini.google.com/"
NOTEBOOKLM_URL = "https://notebooklm.google.com/"
# 手工 LLM 窗口 CLI自动：演示文稿 / 信息图 / 音频概览 / 视频概览 用这个笔记本（项目配置 notebooklm_studio_url 可覆盖）
NOTEBOOKLM_STUDIO_URL = (os.environ.get("NOTEBOOKLM_STUDIO_URL") or "").strip()
# NotebookLM / itc: use HermesChromeCDP on GROK_CDP_PORT (9222), same as Hermes nb_cover_dl.
NOTEBOOKLM_CDP_PORT = int(os.environ.get("NOTEBOOKLM_CDP_PORT") or "9222")
# Grok ``grv``: HermesChromeCDP + profile（与 D:\Hermes\run_grok_imagine.bat 相同模型）。
GROK_CDP_PORT = int(
    os.environ.get("GROK_CDP_PORT")
    or os.environ.get("CHROME_REMOTE_DEBUGGING_PORT")
    or "9222"
)
GROK_IMAGINE_URL = "https://grok.com/imagine"


def list_gemini_chrome_profiles() -> list[dict]:
    out = []
    for item in GEMINI_CHROME_PROFILES:
        if not isinstance(item, dict):
            continue
        label = (item.get("label") or "").strip()
        if not label:
            continue
        out.append(
            {
                "label": label,
                "directory": (item.get("directory") or "").strip(),
            }
        )
    return out


def list_grok_imagine_profile_indices() -> list[int]:
    """``grv`` 轮换用的 profile 编号（``GEMINI_CHROME_PROFILES`` 下标 1-based）。"""
    raw = GROK_IMAGINE_PROFILE_INDICES or [1]
    out: list[int] = []
    n = len(list_gemini_chrome_profiles())
    for item in raw:
        try:
            i = int(item)
        except (TypeError, ValueError):
            continue
        if 1 <= i <= max(n, 1) and i not in out:
            out.append(i)
    return out or [1]


def grok_profile_label(profile_index: int) -> str:
    """Human label for a ``GEMINI_CHROME_PROFILES`` 1-based index."""
    profiles = list_gemini_chrome_profiles()
    i = int(profile_index or 0)
    if 1 <= i <= len(profiles):
        return str(profiles[i - 1].get("label") or "").strip()
    return ""


def list_grv_pick_profile_indices() -> list[int]:
    """``run_client`` 启动时可选的全部 grv 账户（``GEMINI_CHROME_PROFILES`` 1-based）。"""
    n = len(list_gemini_chrome_profiles())
    return list(range(1, n + 1)) if n else [1]


def format_grok_profile_pick_menu() -> tuple[str, list[int]]:
    """Telegram menu: reply 1/2… to pick grv account for this run_client session."""
    ring = list_grv_pick_profile_indices()
    profiles = list_gemini_chrome_profiles()
    lines = [
        "本次 grv 用哪个 Grok 账户？（整批故事共用，不自动轮换）",
        "请回复序号：",
    ]
    for menu_i, idx in enumerate(ring, 1):
        label = grok_profile_label(idx) or f"profile {idx}"
        short = label.split("@")[0] if "@" in label else label
        directory = ""
        if 1 <= idx <= len(profiles):
            directory = (profiles[idx - 1].get("directory") or "").strip()
        extra = f" · {directory}" if directory else ""
        lines.append(f"{menu_i} = #{idx} {short}{extra}")
    return "\n".join(lines), ring


def set_gemini_chrome_profile(label_or_index) -> dict:
    """Set current Gemini Chrome profile; returns the selected ``{label, directory}``."""
    global GEMINI_CHROME_PROFILE, GEMINI_CHROME_PROFILE_DIRECTORY
    profiles = list_gemini_chrome_profiles()
    if not profiles:
        raise ValueError("GEMINI_CHROME_PROFILES is empty")
    selected = None
    if isinstance(label_or_index, int):
        if 1 <= label_or_index <= len(profiles):
            selected = profiles[label_or_index - 1]
        elif 0 <= label_or_index < len(profiles):
            selected = profiles[label_or_index]
    else:
        want = str(label_or_index or "").strip()
        if want.isdigit():
            return set_gemini_chrome_profile(int(want))
        want = want.lower()
        for item in profiles:
            if item["label"].lower() == want:
                selected = item
                break
    if selected is None:
        raise ValueError(f"unknown Gemini Chrome profile: {label_or_index}")
    GEMINI_CHROME_PROFILE = selected["label"]
    GEMINI_CHROME_PROFILE_DIRECTORY = (selected.get("directory") or "").strip() or "Default"
    return selected


def load_yt_tools_prefs() -> dict:
    """读取 YT 工具欢迎屏上次选择（``aiagent/YT_tools_prefs.json``）。"""
    if not os.path.isfile(YT_TOOLS_PREFS_JSON):
        return {}
    try:
        with open(YT_TOOLS_PREFS_JSON, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_yt_tools_prefs(prefs: dict) -> None:
    """保存 YT 工具欢迎屏选择到 ``aiagent/YT_tools_prefs.json``。只更新传入的键，其余习惯保留。"""
    if not isinstance(prefs, dict):
        return
    try:
        ensure_aiagent_path()
        stored = load_yt_tools_prefs()
        stored.update(prefs)
        with open(YT_TOOLS_PREFS_JSON, "w", encoding="utf-8") as f:
            json.dump(stored, f, ensure_ascii=False, indent=2)
    except OSError as e:
        print(f"⚠️ 无法写入 YT 工具偏好: {YT_TOOLS_PREFS_JSON}: {e}")


def _builtin_yt_text_download_config() -> dict:
    return {
        "default_channel": "counseling",
        "channels": {
            "counseling": {
                "label": "counseling",
                "list_json_basename": "counseling.json",
            },
            "music_story": {
                "label": "心泉旋律",
                "list_json_basename": "music_story.json",
            },
            "comic": {
                "label": "连环画",
                "list_json_basename": "comic.json",
            },
        },
    }


def _read_yt_text_download_json_file(path: str) -> dict | None:
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _merge_yt_text_download_configs(*configs: dict) -> dict:
    """后者覆盖前者；合并各 ``channels`` 条目（同 id 时字段并集，后者优先）。"""
    out = _builtin_yt_text_download_config()
    for cfg in configs:
        if not isinstance(cfg, dict):
            continue
        dc = (cfg.get("default_channel") or "").strip()
        if dc:
            out["default_channel"] = dc
        merged_ch = dict(out.get("channels") or {})
        for cid, ent in (cfg.get("channels") or {}).items():
            cid = str(cid).strip()
            if not cid:
                continue
            if not isinstance(ent, dict):
                ent = {"label": cid, "list_json_basename": f"{cid}.json"}
            prev = merged_ch.get(cid) if isinstance(merged_ch.get(cid), dict) else {}
            merged_ch[cid] = {**prev, **ent}
        out["channels"] = merged_ch
    ch = out.get("channels") or {}
    if not ch:
        out = _builtin_yt_text_download_config()
    elif out.get("default_channel") not in ch:
        out["default_channel"] = next(iter(ch.keys()))
    return out


def load_yt_text_download_config() -> dict:
    """合并：内置默认 → 仓库 ``YT_text_download.json`` → ``program/YT_text_download.json``。

    若 program 文件缺少仓库/内置中的频道项，会自动补全并写回 program 路径。
    """
    repo_tpl = os.path.join(os.path.dirname(os.path.abspath(__file__)), "YT_text_download.json")
    repo_cfg = _read_yt_text_download_json_file(repo_tpl)
    program_cfg = _read_yt_text_download_json_file(YT_TEXT_DOWNLOAD_JSON)
    merged = _merge_yt_text_download_configs(_builtin_yt_text_download_config(), repo_cfg or {}, program_cfg or {})

    if program_cfg is not None:
        before_keys = set((program_cfg.get("channels") or {}).keys())
        after_keys = set((merged.get("channels") or {}).keys())
        if after_keys - before_keys or merged != program_cfg:
            try:
                os.makedirs(os.path.dirname(YT_TEXT_DOWNLOAD_JSON), exist_ok=True)
                with open(YT_TEXT_DOWNLOAD_JSON, "w", encoding="utf-8") as f:
                    json.dump(merged, f, ensure_ascii=False, indent=2)
            except OSError:
                pass
    return merged


def load_yt_text_download_channel_options() -> dict:
    """欢迎屏频道下拉：``display_options``、``display_to_id``、``default_channel``、``default_display``。"""
    cfg = load_yt_text_download_config()
    channels = cfg.get("channels") or {}
    if not isinstance(channels, dict):
        channels = {}
    channel_ids = [str(k).strip() for k in channels.keys() if str(k).strip()]
    if not channel_ids:
        channel_ids = ["counseling"]
        channels = {"counseling": {"label": "counseling", "list_json_basename": "counseling.json"}}
    default_id = (cfg.get("default_channel") or "").strip()
    if default_id not in channel_ids:
        default_id = channel_ids[0]
    display_options: list[str] = []
    display_to_id: dict[str, str] = {}
    for cid in channel_ids:
        ent = channels.get(cid) if isinstance(channels.get(cid), dict) else {}
        label = (ent.get("label") or cid).strip()
        disp = f"{label} ({cid})"
        display_options.append(disp)
        display_to_id[disp] = cid
    default_display = f"{(channels.get(default_id) or {}).get('label', default_id) if isinstance(channels.get(default_id), dict) else default_id} ({default_id})"
    if default_display not in display_to_id:
        default_display = display_options[0]
    return {
        "channel_ids": channel_ids,
        "default_channel": default_id,
        "display_options": display_options,
        "display_to_id": display_to_id,
        "default_display": default_display,
        "channels": channels,
    }


def yt_text_download_list_json_path(channel_id: str) -> str:
    """``program/<channel_id>/list/<list_json_basename>``（见 ``YT_text_download.json``）。"""
    channel_id = (channel_id or "").strip() or "counseling"
    cfg = load_yt_text_download_config()
    ent = (cfg.get("channels") or {}).get(channel_id)
    if not isinstance(ent, dict):
        ent = {}
    basename = (ent.get("list_json_basename") or f"{channel_id}.json").strip()
    ch_path = get_channel_path(channel_id)
    return os.path.join(ensure_channel_list_json_dir(ch_path), basename)


def create_project_path(pid: str, channel: str | None = None):
    os.makedirs(PUBLISH_PATH, exist_ok=True)
    get_project_path(pid, channel)


def _channel_id_from_program_path(channel: str) -> str:
    """若误传入 ``program/<id>`` 或 ``/AI_MEDIA/program/<id>`` 等路径，只取频道 id，避免路径重复拼接。"""
    ch = (channel or "default").strip()
    if not ch:
        return "default"
    norm = ch.replace("\\", "/").rstrip("/")
    for suffix in ("/Download", "/list"):
        if norm.endswith(suffix):
            norm = norm[: -len(suffix)]
    prog = BASE_PROGRAM_PATH.replace("\\", "/").rstrip("/")
    media_prog = f"{BASE_MEDIA_PATH}/program".replace("\\", "/").rstrip("/")
    for prefix in (prog + "/", media_prog + "/"):
        if norm.startswith(prefix):
            slug = norm[len(prefix) :].split("/")[0]
            return slug or "default"
    if norm in (prog, media_prog):
        return "default"
    marker = "/program/"
    idx = norm.lower().find(marker)
    if idx != -1:
        slug = norm[idx + len(marker) :].split("/")[0]
        return slug or "default"
    return ch


def configured_program_channel_ids() -> set[str]:
    """``CHANNEL_CONFIG`` 里真正的 ``channel_id``（多个 config key 可共用同一个）。"""
    out: set[str] = set()
    for cfg in CHANNEL_CONFIG.values():
        if not isinstance(cfg, dict):
            continue
        cid = (cfg.get("channel_id") or "").strip()
        if cid:
            out.add(cid)
    return out


def get_channel_path(channel: str) -> str:
    """``program/<channel_id>``。config key 会先映射到 ``channel_id``。

    只为 ``CHANNEL_CONFIG`` 里已声明的 ``channel_id`` 创建目录。
    未知名字（YouTube 频道名、config key 本身）只返回路径，不 ``mkdir``。
    """
    raw = _channel_id_from_program_path(channel)
    slug = get_channel_id(raw) or raw
    path = f"{BASE_PROGRAM_PATH}/{slug}"
    if slug in configured_program_channel_ids():
        os.makedirs(path, exist_ok=True)
    return path


def normalize_channel_overlay_rel_path(rel_path: str) -> str:
    """角标/水印相对路径：位于 ``program/<channel_id>/`` 下。"""
    rel = (rel_path or "").strip().replace("\\", "/")
    if rel.lower().startswith("media/"):
        rel = rel[6:]
    return rel.lstrip("/")


def get_channel_overlay_path(channel: str, rel_path: str) -> str:
    """频道 watermark/headmark PNG 绝对路径：``program/<channel_id>/<file>``。"""
    rel = normalize_channel_overlay_rel_path(rel_path)
    return os.path.join(get_channel_path(channel), rel) if rel else get_channel_path(channel)


def channel_soul_dir_abs(channel_path: str) -> str:
    """频道 soul 手册目录：``program/<channel_id>/soul``。"""
    return os.path.join(channel_path, "soul")


def ensure_channel_soul_dir(channel_path: str) -> str:
    d = channel_soul_dir_abs(channel_path)
    os.makedirs(d, exist_ok=True)
    return d


def normalize_channel_soul_rel_path(rel_path: str) -> str:
    """soul 文件相对路径：位于 ``program/<channel_id>/soul/`` 下。"""
    rel = (rel_path or "").strip().replace("\\", "/")
    if rel.lower().startswith("soul/"):
        rel = rel[5:]
    return rel.lstrip("/")


def resolve_channel_soul_file_path(channel_path: str, soul_spec: str) -> str | None:
    """将 topics.json 中的 soul 规格解析为 ``program/<channel_id>/soul/<file>.md`` 绝对路径。"""
    soul = (soul_spec or "").strip()
    if not soul or not channel_path:
        return None
    if os.path.isabs(soul):
        return soul if os.path.isfile(soul) else None
    if not (soul.endswith(".md") or ("." in soul and "\n" not in soul and len(soul) < 200)):
        return None
    rel = normalize_channel_soul_rel_path(soul)
    if not rel:
        return None
    file_path = os.path.join(channel_soul_dir_abs(channel_path), os.path.basename(rel))
    return file_path if os.path.isfile(file_path) else None


def get_channel_soul_path(channel: str, rel_path: str) -> str:
    """频道 soul 手册绝对路径：``program/<channel_id>/soul/<file>``。"""
    rel = normalize_channel_soul_rel_path(rel_path)
    ch_path = get_channel_path(channel)
    return os.path.join(ch_path, "soul", rel) if rel else channel_soul_dir_abs(ch_path)


def channel_track_media_dir(channel: str, track: str) -> str:
    """频道素材库目录（手动选片 / 预览用）。

    ``zero``、``clip_image`` / ``clip_image_last`` 与 ``clip`` 共用 ``program/<channel_id>/clip``。
    其余轨道为 ``program/<channel_id>/<track>``（优先 ``<track>/scene``）。
    """
    track = (track or "").strip()
    if track in ("zero", "clip_image", "clip_image_last"):
        folder_track = "clip"
    else:
        folder_track = track
    ch_path = get_channel_path(channel)
    return os.path.join(ch_path, folder_track)


def channel_list_json_dir_abs(channel_path: str) -> str:
    """原始下载列表：``program/<channel_id>/list``（按来源频道，不按主题拆分）。"""
    return os.path.join(channel_path, "list")


def channel_list_by_topic_dir_abs(channel_path: str) -> str:
    """按 ``topic_category`` 汇总的列表：``program/<channel_id>/list_by_topic``。"""
    return os.path.join(channel_path, "list_by_topic")


def ensure_channel_list_json_dir(channel_path: str) -> str:
    d = channel_list_json_dir_abs(channel_path)
    os.makedirs(d, exist_ok=True)
    return d


def ensure_channel_list_by_topic_dir(channel_path: str) -> str:
    d = channel_list_by_topic_dir_abs(channel_path)
    os.makedirs(d, exist_ok=True)
    return d


CHANNEL_LIST_BACKUP_SUBDIR = "_backup"
CHANNEL_LIST_MAX_BACKUPS_PER_FILE = 60


def is_channel_list_json_path(path: str) -> bool:
    """是否为 ``program/<channel>/list/*.json`` 数据文件（排除 ``_backup``、``_*.json`` 配置）。"""
    norm = os.path.normcase(os.path.normpath(path or ""))
    if not norm.endswith(".json"):
        return False
    if f"{os.sep}_backup{os.sep}" in norm:
        return False
    base = os.path.basename(norm)
    if base.startswith("_"):
        return False
    program_seg = f"{os.sep}program{os.sep}"
    list_seg = f"{os.sep}list{os.sep}"
    topic_seg = f"{os.sep}list_by_topic{os.sep}"
    return program_seg in norm and (list_seg in norm or topic_seg in norm)


def channel_list_json_backup_dir(list_json_path: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(list_json_path)), CHANNEL_LIST_BACKUP_SUBDIR)


def backup_channel_list_json_before_write(list_json_path: str) -> str | None:
    """写入前备份当前 list JSON 到同目录 ``_backup/<stem>_YYYYMMDD_HHMMSS.json``。"""
    import shutil
    from datetime import datetime

    list_json_path = os.path.abspath(list_json_path or "")
    if not list_json_path or not os.path.isfile(list_json_path):
        return None
    if not is_channel_list_json_path(list_json_path):
        return None
    backup_dir = channel_list_json_backup_dir(list_json_path)
    os.makedirs(backup_dir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(list_json_path))[0]
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = os.path.join(backup_dir, f"{stem}_{ts}.json")
    try:
        shutil.copy2(list_json_path, backup_path)
    except OSError as e:
        print(f"⚠️ channel list 备份失败: {list_json_path}: {e}")
        return None
    _prune_channel_list_json_backups(backup_dir, stem, CHANNEL_LIST_MAX_BACKUPS_PER_FILE)
    return backup_path


def _prune_channel_list_json_backups(backup_dir: str, stem: str, max_keep: int) -> None:
    if max_keep <= 0:
        return
    prefix = f"{stem}_"
    try:
        names = [
            n
            for n in os.listdir(backup_dir)
            if n.startswith(prefix) and n.lower().endswith(".json")
        ]
    except OSError:
        return
    if len(names) <= max_keep:
        return
    paths = [os.path.join(backup_dir, n) for n in names]
    paths.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    for old in paths[max_keep:]:
        try:
            os.remove(old)
        except OSError:
            pass


def write_channel_list_json(list_json_path: str, data) -> None:
    """Replace a list atomically, retaining the existing backups."""
    from utility.story_list_store import lock_list

    if not list_json_path:
        raise ValueError("list_json_path is empty")
    path = os.path.realpath(list_json_path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with lock_list(path):
        _write_channel_list_json_locked(path, data)


def edit_channel_list_json(list_json_path: str, edit, *, create=False):
    """Read and edit under a process lock. A False result skips saving."""
    from utility.story_list_store import lock_list

    if not list_json_path:
        raise ValueError("list_json_path is empty")
    path = os.path.realpath(list_json_path)
    if create:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    with lock_list(path):
        try:
            with open(path, encoding="utf-8") as file:
                rows = json.load(file)
        except FileNotFoundError:
            if not create:
                raise
            rows = []
        if not isinstance(rows, list):
            raise ValueError("Expected a channel list array")
        result = edit(rows)
        if result is not False:
            _write_channel_list_json_locked(path, rows)
        return result


def _write_channel_list_json_locked(list_json_path, data):
    from utility.story_list_store import lock_list
    from utility.story_resources import ensure_unique_ids

    if os.path.basename(os.path.dirname(list_json_path)) != "list_by_topic":
        return _write_channel_list_json_data(list_json_path, data)
    with lock_list(os.path.join(BASE_PROGRAM_PATH, "_story_identity")):
        ensure_unique_ids(BASE_PROGRAM_PATH, list_json_path, data)
        return _write_channel_list_json_data(list_json_path, data)


def _write_channel_list_json_data(list_json_path, data):
    import tempfile

    if os.path.isfile(list_json_path) and is_channel_list_json_path(list_json_path):
        backup_channel_list_json_before_write(list_json_path)
        # t402u: 别的保存若漏掉语音概览 / 视频概览字段，从磁盘上的旧条目补回。
        try:
            with open(list_json_path, encoding="utf-8") as _old:
                old_data = json.load(_old)
            from utility.program_media import merge_program_media_into_list

            data = merge_program_media_into_list(data, old_data)
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 合并节目产物字段失败，按原样写入：{exc}")
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=os.path.dirname(list_json_path),
            suffix=".tmp", delete=False,
        ) as file:
            temporary_path = file.name
            json.dump(data, file, ensure_ascii=False, indent=2)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary_path, list_json_path)
    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.unlink(temporary_path)


def normalize_topic_category_list_key(topic_category):
    """规范主题分类字符串，使同一逻辑栏目只对应一个 list 文件（strip、压缩空白、Unicode NFC）。"""
    s = (topic_category or "").strip()
    if not s:
        return "_uncategorized"
    s = unicodedata.normalize("NFC", s)
    s = " ".join(s.split())
    return s


def topic_category_list_file_basename(topic_category) -> str:
    """``list/<可读安全名>.json``（相对频道目录），无哈希后缀。

    分类唯一性由用户在确定 ``topic_category`` 时保证；非法路径字符与长度由 ``make_safe_file_name`` 处理。
    """
    from utility.file_util import make_safe_file_name

    key = normalize_topic_category_list_key(topic_category)
    safe = make_safe_file_name(key, title_length=200)
    return f"{safe}.json"


def topic_category_list_json_abspath(channel_field: str, topic_category: str) -> str:
    """``program/<channel>/list_by_topic/<basename>``，与 ``gui.downloader`` 主题列表一致。"""
    ch_key = (channel_field or "").strip()
    ch_id = get_channel_id(ch_key) if ch_key else None
    if not ch_id:
        keys = list(CHANNEL_CONFIG.keys())
        ch_id = ch_key or (keys[0] if keys else "default")
    base = get_channel_path(ch_id)
    d = ensure_channel_list_by_topic_dir(base)
    return os.path.join(d, topic_category_list_file_basename(topic_category))


# pid -> channel_id。创建或打开项目时写入，避免每次再扫列表。
_PID_CHANNEL: dict[str, str] = {}


def remember_project_channel(pid: str, channel: str | None) -> None:
    """记下这个 pid 属于哪个频道，项目目录据此落到 program/<channel>/project。"""
    pid = (pid or "").strip()
    channel = (channel or "").strip()
    if not pid or not channel:
        return
    slug = get_channel_id(channel) or _channel_id_from_program_path(channel)
    if slug:
        _PID_CHANNEL[pid] = slug


def channel_project_root(channel: str) -> str:
    """``program/<channel_id>/project``。"""
    slug = get_channel_id(channel) or _channel_id_from_program_path(channel)
    path = os.path.join(get_channel_path(slug), "project")
    os.makedirs(path, exist_ok=True)
    return path


def _channel_from_open_project(pid: str) -> str:
    try:
        import project_manager as _pm
    except Exception:
        return ""
    pc = getattr(_pm, "PROJECT_CONFIG", None)
    if not isinstance(pc, dict):
        return ""
    if (pc.get("pid") or "").strip() != pid:
        return ""
    ch = (pc.get("channel") or "").strip()
    return (get_channel_id(ch) or _channel_id_from_program_path(ch)) if ch else ""


def _channel_from_topic_lists(pid: str) -> str:
    """在各频道 list_by_topic 里找这个 pid，用来决定项目目录。"""
    for cid in sorted(configured_program_channel_ids()):
        topic_dir = os.path.join(BASE_PROGRAM_PATH, cid, "list_by_topic")
        if not os.path.isdir(topic_dir):
            continue
        try:
            names = os.listdir(topic_dir)
        except OSError:
            continue
        for fn in names:
            if not fn.endswith(".json"):
                continue
            path = os.path.join(topic_dir, fn)
            if not os.path.isfile(path):
                continue
            try:
                with open(path, "r", encoding="utf-8") as f:
                    text = f.read()
            except OSError:
                continue
            if pid in text:
                return cid
    return ""


def project_channel_of(pid: str) -> str:
    """这个 pid 的 channel_id。没有则返回空字符串。"""
    pid = (pid or "").strip()
    if not pid:
        return ""
    cached = _PID_CHANNEL.get(pid)
    if cached:
        return cached
    ch = _channel_from_open_project(pid)
    if ch:
        _PID_CHANNEL[pid] = ch
        return ch
    for cid in sorted(configured_program_channel_ids()):
        if os.path.isdir(os.path.join(BASE_PROGRAM_PATH, cid, "project", pid)):
            _PID_CHANNEL[pid] = cid
            return cid
    ch = _channel_from_topic_lists(pid)
    if ch:
        _PID_CHANNEL[pid] = ch
        return ch
    return ""


def project_dir_exists(pid: str) -> bool:
    pid = (pid or "").strip()
    if not pid:
        return False
    if os.path.isdir(os.path.join(LEGACY_PROJECT_DATA_PATH, pid)):
        return True
    for cid in configured_program_channel_ids():
        if os.path.isdir(os.path.join(BASE_PROGRAM_PATH, cid, "project", pid)):
            return True
    return False


def resolve_project_dir(pid: str, channel: str | None = None, *, create: bool = True) -> str:
    """项目目录：``program/<channel_id>/project/<pid>``。

    不知道频道、但旧目录 ``/AI_MEDIA/project/<pid>`` 还在时，仍返回旧目录。
    """
    pid = (pid or "").strip()
    if channel:
        remember_project_channel(pid, channel)
    slug = project_channel_of(pid)
    if slug:
        root = os.path.join(BASE_PROGRAM_PATH, slug, "project")
        path = os.path.join(root, pid)
        if create:
            os.makedirs(path, exist_ok=True)
        return path
    legacy = os.path.join(LEGACY_PROJECT_DATA_PATH, pid)
    if create and not os.path.isdir(legacy):
        os.makedirs(legacy, exist_ok=True)
    return legacy


def get_project_path(pid: str, channel: str | None = None) -> str:
    return resolve_project_dir(pid, channel, create=True)

def get_temp_path(pid: str, channel: str | None = None) -> str:
    path = os.path.join(resolve_project_dir(pid, channel, create=True), "temp")
    os.makedirs(path, exist_ok=True)
    return path


tmp_file_list = []
def get_temp_file(pid: str, ext: str, filename: str = None, channel: str | None = None) -> str:
    """获取临时文件路径"""
    if not filename:
        filename = f"{uuid.uuid4()}.{ext}"
    else:
        filename = filename + "." + ext
    temp_dir = get_temp_path(pid, channel)
    temp_file = os.path.join(temp_dir, filename)
    tmp_file_list.append(temp_file)
    return temp_file


def clear_temp_files():
    for file in tmp_file_list:
        if os.path.exists(file):
            os.remove(file)
    tmp_file_list.clear()


def get_media_path(pid: str, channel: str | None = None) -> str:
    """获取视频文件路径"""
    path = os.path.join(resolve_project_dir(pid, channel, create=True), "media")
    os.makedirs(path, exist_ok=True)
    return path

def get_project_avatar_path(pid: str, channel: str | None = None) -> str:
    """All projects attached to the same story share its channel portraits."""
    from utility.story_resources import project_folder
    return project_folder(pid, channel or "")


def get_effect_path() -> str:
    """获取视频文件路径"""
    path = f"{BASE_MEDIA_PATH}/effect"
    os.makedirs(path, exist_ok=True)
    return path

def parse_speaker_host_for_voice(s):
    """从 speaker/host 字符串解析出 gender/age/race 部分（用于语音匹配）。支持新旧格式：
    新格式: woman/middle-aged/chinese | realistic  -> woman/middle-aged/chinese
    旧格式: realistic-style | woman/middle-aged/chinese -> woman/middle-aged/chinese"""
    if not s or not isinstance(s, str):
        return ""
    s = s.strip()
    if " | " not in s:
        return s
    before, after = s.split(" | ", 1)
    before, after = before.strip(), after.strip()
    if before.endswith("-style"):
        return after
    return before


def get_fallback_background_image(channel, width, height):
    """当 extract_frame 失败时，从当前 channel 的 background_image 目录取一张图作为备用。
    参考 make_backgroud_medias 的选图逻辑，按横竖屏选 169_ 或 916_。"""
    if not channel:
        return None
    prefix, kernel = fetch_resource_prefix("", [])
    image_dir = get_channel_path(channel) + "/image"
    if not os.path.isdir(image_dir):
        return None
    if width > height:
        img = find_matched_file(image_dir, prefix + "/169_", "png", kernel)
    else:
        img = find_matched_file(image_dir, prefix + "/916_", "png", kernel)
    return img


_CHANNEL_STILL_EXTENSIONS = ("png", "webp", "jpg", "jpeg")


def _channel_clip_media_dirs(channel: str) -> list[str]:
    """频道 clip 素材搜索顺序：``clip/scene``（若有）→ ``clip/`` 根目录。"""
    ch = get_channel_path(channel)
    root = os.path.join(ch, "clip")
    scene = os.path.join(root, "scene")
    dirs: list[str] = []
    if os.path.isdir(scene):
        dirs.append(scene)
    if os.path.isdir(root) and root not in dirs:
        dirs.append(root)
    return dirs or [root]


def channel_media_matches_project_layout(filename: str, *, landscape: bool) -> bool:
    """文件名宽高标记与项目横竖屏是否匹配。

    - ``169_*`` → 横屏 (1920×1080)
    - ``916_*`` → 竖屏 (1080×1920)
    - 无上述前缀（``starting_`` / ``ending_`` / ``running_`` / 其它）→ 视为 169 横屏
    """
    lower = (filename or "").lower()
    if lower.startswith("916_"):
        return not landscape
    if lower.startswith("169_"):
        return landscape
    return landscape


def find_matched_file_in_channel_dirs(dirs, prefix, post, kernel=None, used_files=None):
    for folder in dirs:
        hit = find_matched_file(folder, prefix, post, kernel, used_files)
        if hit:
            return hit
    return None


def find_matched_channel_still(folder, prefix, kernel=None):
    """在单个目录按前缀匹配静帧（png / webp / jpg）。"""
    for ext in _CHANNEL_STILL_EXTENSIONS:
        hit = find_matched_file(folder, prefix, ext, kernel)
        if hit:
            return hit
    return None


def find_matched_channel_still_in_dirs(dirs, prefix, kernel=None):
    for folder in dirs:
        hit = find_matched_channel_still(folder, prefix, kernel)
        if hit:
            return hit
    return None


def find_landscape_unmarked_channel_media(dirs, *, video: bool = False):
    """横屏 169 回退：不含 ``916_`` 前缀的静帧或 MP4（含 ``starting_`` / ``ending_`` / ``running_`` 等）。"""
    exts = ("mp4",) if video else _CHANNEL_STILL_EXTENSIONS
    candidates: list[str] = []
    for folder in dirs:
        if not os.path.isdir(folder):
            continue
        for ext in exts:
            for path in glob.glob(os.path.join(folder, f"*.{ext}")):
                if not os.path.isfile(path):
                    continue
                if os.path.basename(path).lower().startswith("916_"):
                    continue
                candidates.append(path)
    if not candidates:
        return None
    return random.choice(candidates)


def make_backgroud_medias(pid, channel, ffmpeg_processor, ffmpeg_audio_processor):
    prefix, kernel = fetch_resource_prefix("", [])
    media_dirs = _channel_clip_media_dirs(channel)
    landscape = ffmpeg_processor.width > ffmpeg_processor.height

    if landscape:
        ratio_prefix = prefix + "/169_"
        background_image = find_matched_channel_still_in_dirs(media_dirs, ratio_prefix, kernel)
        if not background_image:
            background_image = find_landscape_unmarked_channel_media(media_dirs, video=False)
        background_video = find_matched_file_in_channel_dirs(media_dirs, ratio_prefix, "mp4", kernel)
        if not background_video:
            background_video = find_landscape_unmarked_channel_media(media_dirs, video=True)
    else:
        ratio_prefix = prefix + "/916_"
        background_image = find_matched_channel_still_in_dirs(media_dirs, ratio_prefix, kernel)
        background_video = find_matched_file_in_channel_dirs(media_dirs, ratio_prefix, "mp4", kernel)

    background_music = background_video
    return background_image, background_video, background_music
    
    
def get_scenes_path(pid: str) -> str:
    """获取场景文件路径"""
    return f"{get_project_path(pid)}/scenes.json"


def scenes_json_path(pid: str) -> str:
    """``scenes.json`` 的路径。只拼路径，不创建项目文件夹。"""
    return os.path.join(resolve_project_dir(pid, create=False), "scenes.json")




# =============================================================================
# 视频配置
# =============================================================================
# VIDEO_WIDTH and VIDEO_HEIGHT are now stored in project config files
# Default values: 1920x1080 (can be changed to 1080x1920 when creating project)

VIDEO_DURATION_DEFAULT = 59.0


# =============================================================================
# 字体配置
# =============================================================================
FONT_0 = { "id":"FONT_0", "name": "简体太极", "path": BASE_MEDIA_PATH+"/font/0_zh.ttf" }
FONT_1 = { "id":"FONT_1", "name": "简体行楷", "path": BASE_MEDIA_PATH+"/font/1_zh.ttf" }
FONT_3 = { "id":"FONT_3", "name": "简体钢笔", "path": BASE_MEDIA_PATH+"/font/3_zh.ttf" }
FONT_4 = { "id":"FONT_4", "name": "简体黑体", "path": BASE_MEDIA_PATH+"/font/4_zh.ttf" }

FONT_7 = { "id":"FONT_7", "name": "繁体行书", "path": BASE_MEDIA_PATH+"/font/7_tw.ttf" }
FONT_8 = { "id":"FONT_8", "name": "繁体鏤空", "path": BASE_MEDIA_PATH+"/font/8_tw.ttf" }

FONT_11 = { "id":"FONT_11", "name": "JAPANESE_0", "path": BASE_MEDIA_PATH+"/font/japanese_1.ttf" }
FONT_12 = { "id":"FONT_12", "name": "JAPANESE_2", "path": BASE_MEDIA_PATH+"/font/japanese_2.ttf" }

FONT_13 = { "id":"FONT_13", "name": "ARABIC_0", "path": BASE_MEDIA_PATH+"/font/NotoSansArabic.ttf" } 

FONT_14 = { "id":"FONT_14", "name": "THAI_1", "path": BASE_MEDIA_PATH+"/font/NotoSansThai.ttf" }

FONT_15 = { "id":"FONT_15", "name": "ENGLISH_0", "path": BASE_MEDIA_PATH+"/font/general_0.ttf" }

FONT_15_1 = { "id":"FONT_15_1", "name": "ENGLISH_1", "path": BASE_MEDIA_PATH+"/font/general_1.ttf" }

FONT_16 = { "id":"FONT_16", "name": "TIBETAN_0", "path": BASE_MEDIA_PATH+"/font/NotoSerifTibetan.ttf" }

FONT_17 = { "id":"FONT_17", "name": "MONGOLIAN_0", "path": BASE_MEDIA_PATH+"/font/NotoSansMongolian.ttf" }

FONT_20 = { "id":"FONT_20", "name": "KOREAN_0", "path": BASE_MEDIA_PATH+"/font/NotoSansKR.ttf" }

FONT_LIST = {
    "zh": FONT_0,
    "zh2": FONT_1,
    "tw": FONT_7,
    "tw2": FONT_8,
    "general": FONT_15,
    "jp": FONT_11,
    "kr": FONT_20,
    "ar": FONT_13,
    "th": FONT_14,
    "tib": FONT_16,
    "mn": FONT_17
}



# =============================================================================
# API密钥配置
# =============================================================================
# Azure 语音服务配置
azure_subscription_key = ""
azure_region = "eastus"

TRANSITION_EFFECTS = ["fade", "circleopen", "radial", "dissolve", "diagtl", "circleclose"]


# =============================================================================
# Telegram：两套独立 Bot，禁止混用 token
#
# 1) 发布 Bot（成片推送，只出不进）
#    .env: TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID / TELEGRAM_CHAT_IDS
#    代码: config.TELEGRAM_PUBLISH → utility.telegram_notify
#
# 2) CLI Bot（GUI 命令，只服务 TELEGRAM_CLI_CHAT_ID）
#    .env: TELEGRAM_CLI_BOT_NAME / TELEGRAM_CLI_BOT_TOKEN / TELEGRAM_CLI_CHAT_ID
#    代码: config.TELEGRAM_CLI → utility.telegram_cli
#
# 共用 HTTP 在 utility.telegram，按 ROLE_PUBLISH / ROLE_CLI 选 token。
# =============================================================================
#
# 【一次性设置概要】
# 1) Telegram 搜索 @BotFather → /newbot → 按提示起名 → 拿到 ``bot_token``（形如 ``123456:AAH...``）。
# 2) 目标为「自己与 Bot 的对话」：先对 Bot 点 Start；浏览器打开（把 <TOKEN> 换成 token）：
#    ``https://api.telegram.org/bot<TOKEN>/getUpdates``
#    在结果里找 ``message.chat.id`` 即为 ``chat_id``（可写成字符串）。
# 3) 群组：把 Bot 拉进群后发一条消息，再刷 ``getUpdates``，使用该群的 ``chat.id``。
# 4) 频道：把 Bot 加为频道管理员（需发消息权限）；``chat_id`` 可用 ``@频道公开名`` 或数字 ID（常为 -100…）。
# 5) 在仓库根目录 ``.env`` 中设置（勿提交 Git；``.gitignore`` 已忽略 ``.env``）：
#
#      TELEGRAM_BOT_TOKEN=你的_bot_token
#
#    单个接收方::
#
#      TELEGRAM_CHAT_ID=单个_chat_id
#
#    或多个接收方（**同一 Bot 会向列表中每个会话各发一遍相同内容**），逗号 / 分号 / 竖线分隔均可::
#
#      TELEGRAM_CHAT_IDS=111111111,222222222,-100xxxxxxxxxx,@your_channel
#
#    若同时设置了 ``TELEGRAM_CHAT_IDS``（非空），则 **忽略** ``TELEGRAM_CHAT_ID``。
#
#    ``config.py`` 中的 ``enabled`` 等开关仍可在此文件填写。
# 6) Bot 单文件上限约 50MB；超过 ``max_video_mb`` 时跳过视频文件，仍会发送标题/链接及 YouTube 描述文案（与上传时 ``summary`` 一致）。
#

def _telegram_publish_chat_ids_from_env():
    """从环境变量解析 Telegram 接收方列表（去重保序）。"""
    raw = (os.environ.get("TELEGRAM_CHAT_IDS") or "").strip()
    out = []
    if raw:
        for segment in re.split(r"[,|;]+", raw):
            for tok in segment.split():
                t = tok.strip()
                if t:
                    out.append(t)
    else:
        one = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
        if one:
            out.append(one)
    seen = set()
    dedup = []
    for x in out:
        if x not in seen:
            seen.add(x)
            dedup.append(x)
    return dedup


TELEGRAM_PUBLISH = {
    "enabled": True,
    "bot_token": (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip(),
    "chat_ids": _telegram_publish_chat_ids_from_env(),
    "max_video_mb": 48,
}

# CLI Bot — 与 TELEGRAM_PUBLISH 无关，勿填同一 token
TELEGRAM_CLI = {
    "bot_name": (os.environ.get("TELEGRAM_CLI_BOT_NAME") or "").strip(),
    "bot_token": (os.environ.get("TELEGRAM_CLI_BOT_TOKEN") or "").strip(),
    "chat_id": (os.environ.get("TELEGRAM_CLI_CHAT_ID") or "").strip(),
}

# =============================================================================
# 频道配置（CHANNEL_CONFIG）与查询辅助函数
# =============================================================================


def get_channel_config(channel_id_or_key):
    """
    根据 channel_id 或 config key 获取频道配置。
    支持 project config 中 channel 字段存 channel_id（多个 config key 可对应同一 channel_id）。
    先按 config key 查找，否则按 channel_id 查找（优先返回 key==channel_id 的主配置）。
    """
    if not channel_id_or_key:
        return {}
    if channel_id_or_key in CHANNEL_CONFIG:
        return CHANNEL_CONFIG[channel_id_or_key]
    for key, cfg in CHANNEL_CONFIG.items():
        if cfg.get("channel_id") == channel_id_or_key:
            return cfg
    return {}


def get_channel_id(channel_id_or_key):
    """返回用于路径、project config 的 channel_id。支持 config key 或 channel_id 输入。"""
    cfg = get_channel_config(channel_id_or_key)
    return cfg.get("channel_id", channel_id_or_key) if cfg else channel_id_or_key


def normalize_analyze_options(raw) -> list:
    """``analyze_prompt`` 可以是一段提示（旧写法），也可以是 [{key, label, prompt}, ...]。统一成列表。"""
    out = []
    if isinstance(raw, str):
        if raw.strip():
            out.append({"key": "detail", "label": config_channel.ANALYZE_DETAIL_LABEL, "prompt": raw})
    elif isinstance(raw, (list, tuple)):
        for i, item in enumerate(raw):
            if isinstance(item, dict):
                prompt = str(item.get("prompt") or "")
                label = str(item.get("label") or "").strip()
                key = str(item.get("key") or "").strip()
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                label, prompt, key = str(item[0] or "").strip(), str(item[1] or ""), ""
            else:
                continue
            if not prompt.strip():
                continue
            key = key or f"option_{i + 1}"
            if any(o["key"] == key for o in out):
                key = f"{key}_{i + 1}"
            out.append({"key": key, "label": label or key, "prompt": prompt})
    return out


def get_channel_analyze_options(channel_id_or_key) -> list:
    """这个频道的分析方式列表 [{key, label, prompt}]；第一项是默认（原来的分析提示）。没有配置时用心理咨询的详细分析。"""
    cfg = get_channel_config(channel_id_or_key)
    opts = normalize_analyze_options((cfg.get("channel_prompt") or {}).get("analyze_prompt"))
    if not opts:
        opts = normalize_analyze_options(config_channel.COUNSELING_ANALYZE)
    return opts


def get_channel_analyze_prompt(channel_id_or_key, *, language: str = "", key: str = "") -> str:
    """分析提示文字。``key`` 为空或找不到时用第一项（旧调用处不传 key，行为不变）。"""
    opts = get_channel_analyze_options(channel_id_or_key)
    chosen = next((o for o in opts if key and o["key"] == key), opts[0])
    prompt = (chosen.get("prompt") or "").strip()
    if not prompt:
        prompt = config_channel.COUNSELING_ANALYZE.strip()
    if language:
        try:
            prompt = prompt.format(language=llm_language_label(language))
        except KeyError:
            pass
    return prompt


CHANNEL_PROMPT_META_KEYS = frozenset({
    "analyze_prompt",
    "content_guide",
})

CHANNEL_PROMPT_MODE_ORDER = (
    "split_scene",
    "init_single",
    "raw_single",
    "init_multiple",
    "debut_multiple",
)


def get_channel_prompt_snapshot(channel_id_or_key) -> dict:
    """项目 ``channel_prompt`` 字段：频道配置的完整快照（meta + remix modes）。"""
    cp = dict((get_channel_config(channel_id_or_key) or {}).get("channel_prompt") or {})
    return dict(cp)


def get_channel_prompt_modes(
    channel_id_or_key, channel_prompt_override: dict | None = None
) -> dict[str, str]:
    """``channel_prompt`` 中的 remix prompt：``{mode_key: prompt_text}``。"""
    cp = dict((get_channel_config(channel_id_or_key) or {}).get("channel_prompt") or {})
    if isinstance(channel_prompt_override, dict):
        cp.update(channel_prompt_override)
    modes: dict[str, str] = {}
    for k, v in cp.items():
        if k in CHANNEL_PROMPT_META_KEYS:
            continue
        if isinstance(v, str) and v.strip():
            modes[k] = v.strip()
    return modes


def get_channel_template_prompt_choices(
    channel_id_or_key, channel_prompt_override: dict | None = None
) -> list[tuple[str, dict]]:
    """``[(mode_key, {mode, prompt}), ...]``，供 media review 等手工选择 remix prompt。"""
    if isinstance(channel_prompt_override, dict) and channel_prompt_override:
        modes = get_channel_prompt_modes(
            channel_id_or_key, channel_prompt_override=channel_prompt_override
        )
    else:
        modes = get_channel_prompt_modes(channel_id_or_key)

    ordered_keys = [k for k in CHANNEL_PROMPT_MODE_ORDER if k in modes]
    ordered_keys += sorted(k for k in modes if k not in ordered_keys)
    return [
        (k, {"mode": k, "prompt": modes[k]})
        for k in ordered_keys
    ]


INSTRUCTION_SNIPPET_CHOICES = [
    (
        "Emotional duet",
        "Create an emotional male/female duet with natural vocal chemistry, featuring alternating lines, call-and-response exchanges, expressive harmonies, and conversational interactions that feel like a genuine dialogue.",
    ),
    (
        "Spoken → sung arc",
        "Spoken intro → gradual transition into singing → emotional half-spoken, half-sung storytelling → fade back into speech near the ending → finish with one short fully sung line. Intimate, vulnerable, tearful, and deeply expressive.",
    ),
    (
        "Unplugged → band climax",
        "Live unplugged acoustic setup, starting with raw and hesitant solo vocals accompanied by a single guitar. Gradual tempo increase and vocal volume swell. Voice cracks slightly with raw emotion during the bridge. Explosive, high-energy emotional climax with a full band dropping in, followed by a sudden dead silence. Ends with an exhausted, breathy sigh.",
    ),
    (
        "Theatrical rapid duet",
        "Fast-paced theatrical duet featuring rapid-fire overlapping vocals and interruptions. Tempo speeds up as tension builds, voices competing in discordant harmonies. Sudden tempo drop into a slow, heartbreaking unison harmony where both voices finally align. High dramatic tension, conversational pacing, resolving into a gentle, melancholic outro.",
    ),
    (
        "A cappella → choir swell",
        "Cinematic and ethereal vocal opening, starting with a fragile, isolated a cappella melody. Slowly layering intricate vocal harmonies, adding one voice at a time. Transitions into a massive, echoing choir-like crescendo with sweeping orchestrations. Ends abruptly, leaving only a single, distant falsetto echo fading into the void.",
    ),
    (
        "Intimate R&B falsetto",
        "Extremely close-mic, intimate vocal delivery with audible breathing and subtle rhythmic whispers driving the beat. Transitions into a smooth, buttery R&B falsetto. Minimal instruments, relying purely on vocal percussion and deep, layered humming. Warm, seductive, and hypnotic.",
    ),
    (
        "Lo-fi ↔ studio crossfade",
        "Muffled, lo-fi vintage radio vocal intro, sounding like a distant memory. Suddenly crossfades into crystal-clear, modern studio-quality singing. The track alternates between the distant, echoing past (lo-fi vocals) and the painful present (crisp, dry vocals). Bittersweet, nostalgic, with a crying instrument matching the vocal melody.",
    ),
    (
        "Erratic → soaring collapse",
        "Unstable and erratic vocal performance, shifting unexpectedly between sweet melodic singing and manic, frantic half-spoken words. Dissonant background harmonies sliding slightly off-pitch. High psychological tension, chaotic structure, transitioning into a desperate, soaring high note before collapsing into a soft, trembling whisper.",
    ),
]


def get_instruction_snippet_choices(channel_id_or_key) -> list[tuple[str, str]]:
    """导向说明可插入片段；频道可设 ``instruction_snippet_choices`` 覆盖默认列表。"""
    cfg = get_channel_config(channel_id_or_key) or {}
    raw = cfg.get("instruction_snippet_choices")
    if raw is None:
        raw = INSTRUCTION_SNIPPET_CHOICES
    return [
        (lbl, text)
        for lbl, text in (raw or [])
        if (text or "").strip()
    ]



CHANNEL_CONFIG = {

    "counseling": {
        "topic": "Story & Case Analysis of Psychological Counseling, Life Reflections",

        "channel_name": "心源谈天",
        "channel_id": "counseling",
        "channel_category_id": "22",
        "channel_tags": ["心理咨询", "心理治疗", "心理健康", "Psychology", "Psychological Counseling", "Psychological Therapy", "Psychological Health"],
        "channel_key": os.environ.get("YT_CLIENT_SECRET_CREATIVE4TEEN") or "config/client_secret_main.json",

        "scene_min_length": 20,
        "watermark": {
            "path": "counseling_watermark.png",
            "margin_x": 10,
            "margin_y": 10,
        },
        "headmark": {
            "path": "counseling_headmark.png",
            "margin_x": 25,
            "margin_y": 25,
        },

        "scenes_prompt_choices": [
            # 方式只有两个：播客、故事。故事对话和故事表演已并成这一个「故事」。
            (config_channel.SERIES_STYLE_LABELS["podcast"], config_channel.COUNSELING_TALK_SCENES),
            (config_channel.SERIES_STYLE_LABELS["story"], config_channel.COUNSELING_SERIES_STORY_SPEAK),
        ],

        "channel_prompt": {
            "analyze_prompt": config_channel.COUNSELING_ANALYZE_OPTIONS,
            "split_scene": config_channel.SCENE_SPLIT_MANY,
        },
    },


    "industry_aviation": {
        "topic": "Low-Altitude Aviation Economy, UAV Manufacturing, Aircraft Communication, and Industry Scenario Analysis",

        "channel_name": "航迅 FlyLink",
        "channel_id": "flylink",
        "channel_category_id": "28",
        "channel_tags": [
            "低空经济", "无人机", "航空通信", "UAV", "eVTOL", "UTM",
            "Low Altitude Economy", "Drone", "Aviation Communication", "Urban Air Mobility"
        ],
        "channel_key": os.environ.get("YT_CLIENT_SECRET_CREATIVE4TEEN") or "config/client_secret_main.json",

        "scene_min_length": 20,
        "watermark": {
            "path": "flylink_watermark.png",
            "margin_x": 10,
            "margin_y": 10,
        },
        "headmark": {
            "path": "headmark.png",
            "margin_x": 25,
            "margin_y": 25,
        },

        "scenes_prompt_choices": [
            (config_channel.STEP_STORY_LABEL, config_channel.FLYLINK_STORY_STEP),
            ("Mini Story", config_channel.FLYLINK_STORY_MINI),
            ("Long Story", config_channel.FLYLINK_STORY_LONG),
            ("Content to Scenes", config_channel.FLYLINK_CONTENT_SCENES)
        ],

        "channel_prompt": {
            "analyze_prompt": config_channel.FLYLINK_ANALYZE_OPTIONS,
            "split_scene": config_channel.SCENE_SPLIT_MANY,
        },
    },


    "comic": {
        "topic": "Picture-story comics told as connected scenes",

        "channel_name": "连环画",
        "channel_id": "comic",
        "channel_category_id": "1",
        "channel_tags": ["连环画", "漫画故事", "Comic", "Picture Story"],
        "channel_key": os.environ.get("YT_CLIENT_SECRET_CREATIVE4TEEN") or "config/client_secret_main.json",

        "scene_min_length": 20,
        "watermark": {
            "path": "comic_watermark.png",
            "margin_x": 10,
            "margin_y": 10,
        },
        "headmark": {
            "path": "comic_headmark.png",
            "margin_x": 25,
            "margin_y": 25,
        },

        "scenes_prompt_choices": [
            # 和 counseling 一样，只有播客、故事。PDF 一页一场是「PDF 来源」的做法，不是叙事方式。
            (config_channel.SERIES_STYLE_LABELS["podcast"], config_channel.COUNSELING_TALK_SCENES),
            (config_channel.SERIES_STYLE_LABELS["story"], config_channel.COUNSELING_SERIES_STORY_SPEAK),
        ],

        "channel_prompt": {
            "analyze_prompt": config_channel.COMIC_ANALYZE_OPTIONS,
            "split_scene": config_channel.SCENE_SPLIT_MANY,
        },
    },


    "music_story": {
        "topic": "Musical myths and legends",
        "channel_name": "心泉旋律",
        "channel_id": "music_story",
        "channel_category_id": "10",
        "channel_tags": ["音乐故事", "Music Story", "Music", "Story", "Musical", "Musical Story", "Musical Myth", "Musical Legend"],
        "channel_key": os.environ.get("YT_CLIENT_SECRET_OCREATIVETEEN") or "config/client_secret_main.json",

        "scene_min_length": 20,
        "watermark": {
            "path": "mv_watermark.png",
            "margin_x": 10,
            "margin_y": 10,
        },
        "headmark": {
            "path": "mv_headmark.png",
            "margin_x": 25,
            "margin_y": 25,
        },
        "scenes_prompt_choices": [
            ("Lyrics to Story", config_channel.NOTEBOOKLM__MV_STORY_FROM_LYRICS),
            ("2 Layers Story", config_channel.NOTEBOOKLM__MV_STORY_2LAYER),
            ("SUNO Prompt", config_channel.NOTEBOOKLM__SUNO_FRANK),
            ("SUNO Poetry", config_channel.NOTEBOOKLM__SUNO_POETRY),
            ("SUNO 2 Layers", config_channel.NOTEBOOKLM__SUNO_2LAYER_FRANK),
            ("SUNO 2 Layers Poetry", config_channel.NOTEBOOKLM__SUNO_2LAYER_POETRY),
        ],

        "channel_prompt": {
            "analyze_prompt": config_channel.MV_ANALYZE_OPTIONS,
            "content_guide": config_channel.MV_CONTENT_GUIDE,
            "split_scene": config_channel.SCENE_SPLIT_MANY,
        },
    },


    "broadway": {
        "topic": "Musical myths and legends",
        "channel_name": "圣经百老汇",
        "channel_id": "broadway",
        "scenes_prompt_choices": [
            ("Lyrics to Story", config_channel.NOTEBOOKLM__MV_STORY_FROM_LYRICS),
            ("2 Layers Story", config_channel.NOTEBOOKLM__MV_STORY_2LAYER),
        ],
        "channel_key": "config/client_secret_main.json",
        "channel_prompt": {
            "split_scene": config_channel.SCENE_SPLIT_MANY,
        },
    }

}

