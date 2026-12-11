"""全集生成：把本集各场景写成 NotebookLM 来源文件 content.pdf（场景图 + 勾选的栏目）。

用 PyMuPDF (fitz) 的 Story 排版（同旧「拷贝PDF」用的 fitz），字体用系统微软雅黑，中文可显示。
栏目文字与提示词完全一致：直接取 ``config_prompt.slide_flow_scene_payload`` 的结果，
所以 <N> 去除、讲话 / 场景叙事 / 讲述内容 的名称都和提示词同一套规则。
"""
from __future__ import annotations

import html
import os
import tempfile



def _working_dir() -> str:
    """config.WORKING_DIR；config 还导入不了时按 .env AI_MEDIA_ROOT 算（同样的默认值）。"""
    try:
        import config

        return config.WORKING_DIR
    except Exception:
        root = os.getenv("AI_MEDIA_ROOT") or ("D:/AI_MEDIA" if os.name == "nt" else "/AI_MEDIA")
        return os.path.normpath(os.path.join(root, "working"))


CONTENT_PDF_PATH = os.path.join(_working_dir(), "content.pdf")
CONTENT_PDF_NAME = "content.pdf"

# 提示词里的英文栏名 → PDF 里的「中文 / English」栏名
FIELD_LABELS = {
    "Keyword hint": "关键词 / Keyword hint",
    "Shown": "场景描述 / Shown",
    "Actors": "人物 / Actors",
    "Silent actors": "人物（不说话，只表演）/ Silent actors",
    "Dialogue": "讲话 / Dialogue",
    "Also dialogue": "讲话（续）/ Also dialogue",
    "Scene narration": "场景叙事 / Scene narration",
    "Narration content": "讲述内容 / Narration content",
    "Slide caption": "说明文字（写在这一页上）/ Slide caption",
}

# 生成节目 · 故事：讲话是素材，场景描述里的房间不要画
STORY_PDF_NOTE = (
    "讲话是局外人的素材，不是台词。从每一场的素材里提出要演的事和发生的地方。"
    "大洪水就画大洪水，巴别塔就画一座很大的塔。名单里的人物是这个故事的主角，在这个场景里把这件事演出来，不坐着谈话。"
    "场景描述里的房间不要画。选了舞台时，这件事发生在那个作品的世界里。"
    " The talk is source material. Extract the event and its place. The listed people are the protagonists of that event. "
    "Do not draw them sitting and talking, and do not draw the talk room."
)


def story_pdf_field(label: str, text: str) -> tuple[str, str]:
    """故事幻灯片：场景描述是谈话房间，讲话是待提取的素材。"""
    if label == "场景描述 / Shown":
        return (
            "谈话房间（不要画）/ Talk room (do not draw)",
            "不要把这个房间画出来。这一页的场景从下面的素材里提出来。\n" + text,
        )
    if label == "讲话 / Dialogue":
        return (
            "素材（从这里提取要演的故事）/ Source (extract the story to perform)",
            "这是局外人说的话，不是台词。提出这一场的事、发生的地方，和 1 到 2 个关键词。"
            "名单里的人物是这个故事的主角，在那个场景里演出来。\n" + text,
        )
    if label.startswith("人物"):
        return label, "这些人是抽出来的故事里的主角，不是坐着谈话的人。\n" + text
    return label, text


DECK_TEXT_NOTES = {
    "keywords": ("这一页的文字 / On-slide text",
                 "只有 1 到 2 个关键词，融进背景画面；下面的内容只用来理解这一场，由声音讲出来。"
                 "Only 1-2 keywords woven into the background; the content below is for understanding and is spoken."),
    "keep": ("这一页的文字 / On-slide text",
             "画面 + 一块说明文字区，写这一页的要点小结（有「说明文字 / Slide caption」就照它写）。"
             "Picture plus a caption area with a short summary (the Slide caption text when given)."),
    "express": ("这一页的文字 / On-slide text",
                "没有文字，全部用画面讲。Picture only; the picture tells the content."),
}

_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
)


def _font_file() -> str:
    for path in _FONT_CANDIDATES:
        if os.path.isfile(path):
            return path
    return ""


def _scene_image(scene: dict) -> str:
    for key in ("clip_image", "clip_image_last"):
        path = scene.get(key) if isinstance(scene, dict) else ""
        if isinstance(path, str) and path and os.path.isfile(path):
            return path
    return ""


def scenes_have_images(scenes: list) -> bool:
    """勾了「场景图片」时，content.pdf 里是否真的会有图（至少一场有 clip_image / clip_image_last 文件）。"""
    return any(_scene_image(s) for s in (scenes or []) if isinstance(s, dict))


def _split_fields(text: str) -> list[tuple[str, str]]:
    """``show_this_content`` 的多行 "Label: text" → [(label, text)]；续行并入上一栏。"""
    out: list[tuple[str, str]] = []
    for line in (text or "").split("\n"):
        hit = next((k for k in FIELD_LABELS if line.startswith(k + ": ")), None)
        if hit:
            out.append((FIELD_LABELS[hit], line[len(hit) + 2:].strip()))
        elif out:
            out[-1] = (out[-1][0], out[-1][1] + "\n" + line)
        elif line.strip():
            out.append(("", line.strip()))
    return out


def build_content_pdf(
    scenes: list,
    *,
    narrative: str = "story",
    use_visual: bool = True,
    use_speaking: bool = True,
    use_actor: bool = False,
    use_image: bool = False,
    keywords: bool = False,
    actor_override: str = "",
    dest: str = CONTENT_PDF_PATH,
    episodes: list | None = None,
    output: str = "",
    style: str = "",
    place: str = "",
    text: str = "",
    story: bool = False,
) -> str:
    """生成 content.pdf（覆盖），返回路径。

    t427u: ``output == "slides"`` 时开头写「共 N 场 = 正好 N 页」（+ 画风、地域时代），每场标题写「第 k 页（共 N 页）」，
    结尾写「场景到此结束」，让 NotebookLM 一场对一页。别的产物不变。

    ``episodes``（和 scenes 等长，每场所属的集名）跨了不止一集时，每集开头加「第N集 / Episode N」分隔标题；
    场景编号始终是 1..M 连续，不按集重新编号。
    """
    import fitz
    from PIL import Image

    import config_prompt

    scenes = [s for s in (scenes or []) if isinstance(s, dict)]
    if not scenes:
        raise ValueError("本集没有场景")
    has_speaker = config_prompt._prompt_has_speaker(narrative, use_actor, scenes)
    silent = (not has_speaker) and config_prompt.prompt_silent_cast(narrative, use_actor, scenes)
    deck_text = config_prompt.slide_text_choice(text) if (output == "slides" and text) else ""  # t428u
    payload = config_prompt.slide_flow_scene_payload(
        scenes,
        use_visual=use_visual,
        use_speaking=use_speaking,
        use_actor=has_speaker,
        keywords=keywords,
        narrative=narrative,
        silent_cast=silent,
        caption_text=deck_text == "keep" and narrative not in ("tech", "exec"),
    )
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="aicomposer_content_")
    font = _font_file()
    css = (
        (f"@font-face {{font-family: cjk; src: url({os.path.basename(font)});}}\n" if font else "")
        + "* {font-family: cjk, sans-serif;}\n"
        "body {font-size: 11pt; line-height: 1.45;}\n"
        "h1 {font-size: 18pt; margin: 18pt 0 4pt 0; color: #444444;}\n"
        "h2 {font-size: 15pt; margin: 14pt 0 6pt 0;}\n"
        "p.label {font-weight: bold; margin: 6pt 0 1pt 0;}\n"
        "p.text {margin: 0 0 4pt 0;}\n"
        "img {width: 100%;}\n"
    )
    parts = ["<body>"]
    override = (actor_override or "").strip()
    groups = [str(g or "").strip() for g in (episodes or [])]
    multi = len(groups) == len(scenes) and len(set(groups)) > 1
    last_group = None
    total = len(payload)
    deck = output == "slides"
    if deck:  # t427u
        parts.append(f"<h1>共 {total} 场 = 一场一页，一共 {total} 页 / {total} scenes = exactly {total} pictures, one scene each</h1>")
        parts.append(f'<p class="text">一场一页，按顺序：第 k 页 = 场景 k（k = 1–{total}）。'
                     f"每一页是这一场在场景里演出来的画面。"
                     f"Page k is scene k (k = 1–{total}), in this order, one scene per page.</p>")
        if (style or "").strip():
            parts.append(f'<p class="text">画风 / Art style（每一页 / every slide）：{html.escape(style.strip())}</p>')
        if (place or "").strip():
            parts.append(f'<p class="text">地域 · 时代 / Place and period（每一页 / every slide）：{html.escape(place.strip())}</p>')
        if deck_text:  # t428u
            note = DECK_TEXT_NOTES[deck_text][1]
            if story and deck_text == "keywords":
                note = ("从素材里提出 1 到 2 个关键词，印在演出来的场景里。不要把素材念出来，也不要画成两个人在谈话。"
                        " Print 1-2 keywords from the source into the performed scene. Do not draw the talk.")
            parts.append(f'<p class="text">说明文字 / On-slide text（每一页 / every slide）：'
                         f'{html.escape(note)}</p>')
        if story:
            parts.append(f'<p class="text">{html.escape(STORY_PDF_NOTE)}</p>')
    for n, (scene, item) in enumerate(zip(scenes, payload), start=1):
        if multi and groups[n - 1] != last_group:
            last_group = groups[n - 1]
            parts.append(f"<h1>第{html.escape(last_group)}集 / Episode {html.escape(last_group)}</h1>")
        if deck:
            parts.append(f"<h2>场景 {n} / Scene {n} · 第 {n} 页（共 {total} 页）/ Slide {n} of {total}</h2>")
        else:
            parts.append(f"<h2>场景 {n} / Scene {n}</h2>")
        if use_image:
            src = _scene_image(scene)
            if src:
                name = f"scene_{n}.jpg"
                with Image.open(src) as im:
                    rgb = im.convert("RGB")
                    rgb.thumbnail((1600, 1600))
                    rgb.save(os.path.join(tmp, name), "JPEG", quality=85)
                parts.append(f'<p><img src="{name}"/></p>')
        fields = _split_fields(item.get("show_this_content", ""))
        if deck and deck_text:  # t428u: 先写这一页上能有什么字
            note = DECK_TEXT_NOTES[deck_text]
            if story and deck_text == "keywords":
                note = ("这一页的文字 / On-slide text",
                        "从素材里提出 1 到 2 个关键词，印在演出来的场景里。素材不是台词。"
                        " Print 1-2 keywords from the source into the performed scene. The source is not spoken lines.")
            fields.insert(0, note)
        if override and (has_speaker or silent):
            fields.append(("换成 / People override", f"draw every person as {override}"))
        for label, text in fields:
            if story:
                label, text = story_pdf_field(label, text)
            if label:
                parts.append(f'<p class="label">{html.escape(label)}:</p>')
            body = html.escape(text).replace("\n", "<br/>")
            parts.append(f'<p class="text">{body}</p>')
    if deck:
        parts.append(f"<h2>场景到此结束：共 {total} 场 = {total} 页 / End of scenes: {total} scenes = {total} pictures</h2>")
    parts.append("</body>")
    archive = fitz.Archive(tmp)
    if font:
        archive.add(fitz.Archive(os.path.dirname(font)))
    story = fitz.Story(html="".join(parts), user_css=css, archive=archive)
    mediabox = fitz.paper_rect("a4")
    where = mediabox + (50, 50, -50, -50)
    import io

    buf = io.BytesIO()
    writer = fitz.DocumentWriter(buf)
    more = True
    while more:
        dev = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()
    # ??????????????? 19 MB?
    doc = fitz.open("pdf", buf.getvalue())
    try:
        doc.subset_fonts()
        data = doc.tobytes(garbage=4, deflate=True)
    finally:
        doc.close()
    part = dest + ".part"
    with open(part, "wb") as f:
        f.write(data)
    os.replace(part, dest)
    try:
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)
    except Exception:
        pass
    return dest


# ---------------------------------------------------------------------------
# actor.pdf：本集出场人物（全名 + 形象图），给 NotebookLM 对照人物外貌。
# ---------------------------------------------------------------------------
ACTOR_PDF_PATH = os.path.join(_working_dir(), "actor.pdf")
ACTOR_PDF_NAME = "actor.pdf"


def portrait_stem(name: str) -> str:
    """同 ``wf_actors._portrait_stem``：/ 换成 _，去掉文件名不允许的字符。"""
    stem = (name or "").strip().replace("\\", "/").replace("/", "_")
    for ch in '<>:"|?*':
        stem = stem.replace(ch, "_")
    return stem.strip(" .")


def _style_or_current(style) -> str:
    if style is not None:
        return style
    try:
        import project_manager

        return project_manager.current_visual_style()
    except Exception:
        return ""


def _portrait_stem_variants(stem: str) -> tuple[str, ...]:
    import config

    return tuple(dict.fromkeys((stem, config.chinese_convert(stem, "zh"), config.chinese_convert(stem, "tw"))))


def actor_portrait_has_backup(folder: str, stem: str) -> bool:
    if not os.path.isdir(folder):
        return False
    prefixes = tuple(f"{variant}.bak".lower() for variant in _portrait_stem_variants(stem))
    return any(name.lower().startswith(prefixes) for name in os.listdir(folder))


def find_actor_portrait_in(root: str, stem: str, style: str, *, local_first=False) -> str:
    if not root or not stem:
        return ""
    import config
    from utility.portrait_candidates import match_style_folder

    folder = match_style_folder(root, config.visual_style_token(style))
    styled = os.path.join(root, folder) if folder else ""
    roots = (root, styled) if local_first else (styled, root)
    stems = _portrait_stem_variants(stem)
    return next((path for directory in roots if directory for variant in stems
                 if (path := config.find_image_by_stem(directory, variant))), "")


def project_avatar_folders(avatar_dir: str) -> list[str]:
    if not avatar_dir:
        return []
    parent = os.path.dirname(os.path.normpath(avatar_dir))
    if os.path.basename(parent).lower() == "media":
        return [avatar_dir, os.path.join(os.path.dirname(parent), "avatar")]
    return [avatar_dir]


def actor_portrait_path(role: str, name: str, avatar_dir: str = "", style: str | None = None, version: int = 0) -> str:
    """Look up the project override before legacy and shared portraits.

    version > 0：先找这一版单独存过的肖像（文件名带 _v号码）。没存过就用基础图（version 0）。
    基础图也没有、而且基础图不是被人删掉留下的备份时，沿用同一人已经存过的最近一版。
    """
    import config
    from utility.actor_edit_fields import split_actor_edit_body

    name, _ = split_actor_edit_body(name)
    stem = portrait_stem(name)
    if not stem:
        return ""
    style = _style_or_current(style)
    try:
        number = int(version or 0)
    except (TypeError, ValueError):
        number = 0
    if number > 0:
        from utility.actor_version import activated_portrait_path

        found = activated_portrait_path(name, number, avatar_dir, style)
        if found:
            return found
    base_removed = False
    for folder in project_avatar_folders(avatar_dir):
        path = find_actor_portrait_in(folder, stem, style, local_first=True)
        if path:
            return path
        if actor_portrait_has_backup(folder, stem):
            base_removed = True
            break
    if not base_removed and number > 0:
        from utility.actor_version import borrowed_portrait_path

        borrowed = borrowed_portrait_path(name, number, avatar_dir, style)
        if borrowed:
            return borrowed
    if base_removed:
        return ""
    if role == "host":
        names = [name]
        bits = [bit for bit in name.split("/") if bit]
        if len(bits) >= 3:
            names.append("/".join(bits[:3]))
        return config.find_avatar_png([portrait_stem(value) for value in names], style)
    return find_actor_portrait_in(config.channel_avatar_library(), stem, style)


def actor_portrait_dest(role: str, name: str, avatar_dir: str = "", style: str | None = None, version: int = 0) -> str:
    """Choose a project-local destination when the caller supplies one.

    version > 0 时写到项目肖像目录的「基础名_v号码」，这一写就算这个版本启用了。version 0 仍是基础图。
    """
    import config

    from utility.actor_edit_fields import split_actor_edit_body

    name, _ = split_actor_edit_body(name)
    if not name:
        return ""
    try:
        number = int(version or 0)
    except (TypeError, ValueError):
        number = 0
    if number > 0:
        from utility.actor_version import version_stem

        stem = version_stem(name, number)
    else:
        stem = portrait_stem(name)
    if not stem:
        return ""
    if number > 0 and avatar_dir:
        os.makedirs(avatar_dir, exist_ok=True)
        return os.path.join(os.path.abspath(avatar_dir), stem + ".png")
    if role == "host" and len(project_avatar_folders(avatar_dir)) < 2:
        folder = config.avatar_style_dest_dir(_style_or_current(style))
        os.makedirs(folder, exist_ok=True)
        return os.path.join(folder, stem + ".png")
    if not avatar_dir:
        return ""
    os.makedirs(avatar_dir, exist_ok=True)
    return os.path.join(os.path.abspath(avatar_dir), stem + ".png")


# 「换成」覆盖 → D:\AI_MEDIA\avatar\<gender>_<era>_<ethnicity>.png（例：中国人 · 民国 + woman → woman_民国_chinese.png）。
# 族裔沿用头像库已有的词：chinese / english（西方人）；新加 japanese / black / tribal。
OVERRIDE_ETHNICITY = {"中国人": "chinese", "日本人": "japanese", "西方人": "english", "黑人": "black", "原始部落人": "tribal"}


def override_label_short(label: str) -> str:
    """'中国人 · 民国' → '中国人·民国'（提示词里用）。"""
    return "".join((label or "").split())


def override_portrait_tokens(label: str) -> tuple[str, str]:
    """「换成」选项 → (era, ethnicity) 文件名片段；不覆盖 / 不认识返回 ("", "")。"""
    short = override_label_short(label)
    if not short:
        return "", ""
    if "·" in short:
        people, era = short.split("·", 1)
    else:
        people, era = short, ""
    eth = OVERRIDE_ETHNICITY.get(people, "")
    if not eth:
        return "", ""
    if not era:
        era = people[:-1] if people.endswith("人") else people  # 原始部落人 → 原始部落
    return era, eth


def override_portrait_path(name: str, override_label: str, style: str | None = None) -> tuple[str, str]:
    """覆盖时这个人的形象图：返回 (找到的路径或 "", 期望的文件名)。性别取名字第一段 man / woman。

    「现代」先找 ``<gender>_现代_<eth>.png``，没有再找按名字年龄段的 ``<gender>_<age>_<eth>.png``（头像库原有的现代人像）。
    """
    import config

    era, eth = override_portrait_tokens(override_label)
    bits = [b.strip().lower() for b in (name or "").split("/") if b.strip()]
    gender = bits[0] if bits and bits[0] in ("man", "woman") else ""
    if not era or not gender:
        return "", ""
    exts = config.AVATAR_IMAGE_EXTS_LABEL
    tries = [f"{gender}_{era}_{eth}"]
    if era == "现代" and len(bits) >= 2:
        tries.append(f"{gender}_{bits[1]}_{eth}")
    expected = f"{tries[0]}.{exts}"
    # 每一层（avatar/<风格>/ → Realistic/ → 根目录）先试时代图，再试「现代」的年龄段图；每个 stem 接受四种格式。
    path = config.find_avatar_image(tries, _style_or_current(style))
    if path:
        return os.path.abspath(path), expected
    return "", " 或 ".join(f"{t}.{exts}" for t in tries)


def actor_image_for(role: str, name: str, avatar_dir: str = "", override_label: str = "", style: str | None = None,
                    version: int = 0) -> str:
    """人物形象图：有「换成」覆盖时按覆盖查头像库（找不到就没有图，并记下期望的文件名），否则同人物栏。"""
    import config

    if override_portrait_tokens(override_label)[0]:
        path, expected = override_portrait_path(name, override_label, style)
        if not path:
            where = " → ".join(config.avatar_style_dirs(_style_or_current(style)))
            print(f"[portrait] 换成 {override_label_short(override_label)}：{name} 没有形象图，期望 "
                  f"{expected or '(名字里没有 man / woman，无法确定性别)'}（找过 {where}）")
        return path
    return actor_portrait_path(role, name, avatar_dir, style, version)


MAX_INPUT_IMAGES = 5  # Grok Imagine 编辑最多 5 张输入图（xAI 文档：image edit up to 5 source images）


def scene_actor_reference_images(
    scene: dict, avatar_dir: str = "", base_image: str = "", max_actors: int = 4, override_label: str = "",
    style: str | None = None,
) -> list:
    """图片提示：当前场景 Actors（按顺序，最多 4 位）各自的形象图，查法同 actor.pdf / 人物栏。

    返回 [{label, role, name, image, image_no}]。``image_no`` 是这张图在发出去的图里的序号（从 1 起）：
    有基础图时基础图是第 1 张，人物从第 2 张起；没有形象图的人 image 为 ""、image_no 为 0（不占序号）。
    两个人用的是同一个文件时共用一个序号。总数不超过 ``MAX_INPUT_IMAGES``，超出的人当作没有图。
    ``override_label``（「换成」选项，如 '中国人 · 民国'）不为空时，形象图按覆盖从头像库查，每行带 ``override``。
    """
    short = override_label_short(override_label) if override_portrait_tokens(override_label)[0] else ""
    import project_manager

    if not isinstance(scene, dict):
        return []
    text = project_manager.actor_text_for_generation(scene.get("actor") or "")
    from utility.actor_version import version_for
    rows = []
    for pos, row in enumerate(project_manager.active_actor_entries(text), 1):
        body, _motion = project_manager.split_actor_motion((row.get("body") or "").strip())
        body = body.strip()
        if not body or project_manager.actor_is_absent(body):
            continue
        role = "host" if row.get("role") == "host" else "person"
        # t281: pos = 这一场 actor 里的第几个人（讲员也算），提示词里用新写法 + 位置称呼（actor_format.ref_who）
        rows.append({"label": "讲员" if role == "host" else (row.get("label") or "人物"), "role": role, "name": body,
                     "override": short, "pos": pos})
        if len(rows) >= max_actors:
            break
    sent = [os.path.abspath(base_image)] if base_image and os.path.isfile(base_image) else []
    for row in rows:
        path = actor_image_for(row["role"], row["name"], avatar_dir, override_label, style,
                               version_for(scene, row["name"]))
        row["image"] = ""
        row["image_no"] = 0
        if not path:
            continue
        path = os.path.abspath(path)
        if path in sent:
            row["image"], row["image_no"] = path, sent.index(path) + 1
            continue
        if len(sent) >= MAX_INPUT_IMAGES:
            continue
        sent.append(path)
        row["image"], row["image_no"] = path, len(sent)
    return rows


def _write_pdf(stories_html: list, css: str, archive) -> bytes:
    """每段 html 从新的一页开始（一人一页，名字和图不分开）。"""
    import io

    import fitz

    mediabox = fitz.paper_rect("a4")
    where = mediabox + (50, 50, -50, -50)
    buf = io.BytesIO()
    writer = fitz.DocumentWriter(buf)
    for body in stories_html:
        story = fitz.Story(html=body, user_css=css, archive=archive)
        more = True
        while more:
            dev = writer.begin_page(mediabox)
            more, _ = story.place(where)
            story.draw(dev)
            writer.end_page()
    writer.close()
    doc = fitz.open("pdf", buf.getvalue())
    try:
        doc.subset_fonts()
        return doc.tobytes(garbage=4, deflate=True)
    finally:
        doc.close()


def build_actor_pdf(
    scenes: list, *, avatar_dir: str = "", dest: str = ACTOR_PDF_PATH, override_label: str = "",
    style: str | None = None,
) -> tuple[str, list]:
    """本集所有场景里出现的人物写成 actor.pdf（覆盖）：一人一页，全名标题 + 形象图（没有图就注明 no image）。

    ``override_label``（「换成」选项）不为空时，形象图按覆盖从头像库查（同图片提示），每页注明换成什么。
    人物按全名去重（名字和 content.pdf「人物 / Actors」栏里的一样）。没有人物就不生成，返回 ("", [])，
    并删掉旧的 actor.pdf，免得上传过期文件。返回 (路径, [{name, role, label, image}])。
    """
    import fitz
    from PIL import Image

    import config_prompt

    cast = config_prompt.episode_actor_cast(scenes)
    if not cast:
        try:
            if os.path.isfile(dest):
                os.remove(dest)
        except OSError:
            pass
        return "", []
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="aicomposer_actor_")
    font = _font_file()
    css = (
        (f"@font-face {{font-family: cjk; src: url({os.path.basename(font)});}}\n" if font else "")
        + "* {font-family: cjk, sans-serif;}\n"
        "body {font-size: 12pt; line-height: 1.45;}\n"
        "h1 {font-size: 20pt; margin: 0 0 4pt 0;}\n"
        "p.role {color: #555555; margin: 0 0 10pt 0;}\n"
        "p.note {color: #aa0000; margin: 10pt 0 0 0;}\n"
        "img {width: 70%;}\n"
    )
    pages = []
    out = []
    for n, row in enumerate(cast, start=1):
        image = actor_image_for(row["role"], row["name"], avatar_dir, override_label, style)
        role_line = "讲员 / Host (narrator)" if row["role"] == "host" else "人物 / Person"
        if override_portrait_tokens(override_label)[0]:
            role_line += f"　（换成{override_label_short(override_label)} / overridden to {override_label_short(override_label)}）"
        parts = [
            "<body>",
            f"<h1>{html.escape(row['name'])}</h1>",
            f'<p class="role">{html.escape(role_line)}</p>',
        ]
        if image:
            fname = f"actor_{n}.jpg"
            with Image.open(image) as im:
                rgb = im.convert("RGB")
                rgb.thumbnail((1200, 1200))
                rgb.save(os.path.join(tmp, fname), "JPEG", quality=88)
            parts.append(f'<p><img src="{fname}"/></p>')
        else:
            parts.append('<p class="note">no image（没有形象图）</p>')
        # 一人一页（每段 html 另起一页），名字和图在同一页，不再补空行。
        parts.append("</body>")
        pages.append("".join(parts))
        out.append({**row, "image": image})
    archive = fitz.Archive(tmp)
    if font:
        archive.add(fitz.Archive(os.path.dirname(font)))
    data = _write_pdf(pages, css, archive)
    part = dest + ".part"
    with open(part, "wb") as f:
        f.write(data)
    os.replace(part, dest)
    try:
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)
    except Exception:
        pass
    return dest, out


# ---------------------------------------------------------------------------
# 节目生成（STORY 窗口）：把分析内容写成 NotebookLM 来源 content.pdf（纯文字）。
# ---------------------------------------------------------------------------
def build_text_pdf(text: str, *, title: str = "", dest: str = CONTENT_PDF_PATH) -> str:
    """分析内容 → PDF（覆盖），返回路径。Markdown 的 # 标题行变成小标题，其余按段落排，空行分段。"""
    import re

    import fitz

    body = (text or "").strip()
    if not body:
        raise ValueError("还没有分析内容。")
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    font = _font_file()
    css = (
        (f"@font-face {{font-family: cjk; src: url({os.path.basename(font)});}}\n" if font else "")
        + "* {font-family: cjk, sans-serif;}\n"
        "body {font-size: 11pt; line-height: 1.5;}\n"
        "h1 {font-size: 17pt; margin: 0 0 10pt 0;}\n"
        "h2 {font-size: 14pt; margin: 12pt 0 4pt 0;}\n"
        "p {margin: 0 0 6pt 0;}\n"
    )
    parts = ["<body>"]
    if (title or "").strip():
        parts.append(f"<h1>{html.escape(title.strip())}</h1>")
    para: list[str] = []

    def flush() -> None:
        if para:
            parts.append("<p>" + "<br/>".join(html.escape(x) for x in para) + "</p>")
            para.clear()

    for line in body.splitlines():
        s = line.rstrip()
        m = re.match(r"^\s{0,3}#{1,6}\s+(.*)$", s)
        if m:
            flush()
            parts.append(f"<h2>{html.escape(m.group(1).strip())}</h2>")
        elif not s.strip():
            flush()
        else:
            para.append(s)
    flush()
    parts.append("</body>")
    archive = fitz.Archive(os.path.dirname(font)) if font else fitz.Archive()
    data = _write_pdf(["".join(parts)], css, archive)
    part = dest + ".part"
    with open(part, "wb") as f:
        f.write(data)
    os.replace(part, dest)
    return dest
