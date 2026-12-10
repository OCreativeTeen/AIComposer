"""图片修改：只有勾了「人物 (actor)」才把本场人物的肖像一起发出去，并在提示词里写清楚「图N 是谁的肖像」。
没勾「人物」时一张肖像都不发，只发这一场的图。

图1 = 这一场现在的图；勾了人物之后，每位「这一场 actor 里出现、而且有肖像文件」的人一张肖像（肖像文件名 = 人物名字，
查法同人物栏：utility.content_pdf.actor_portrait_path）。讲员只有出现在这一场的 actor 里才算；没有肖像的人只靠文字。

各后端一次最多能带几张图（含图1）：
  * Grok   5 张（utility.grok_cdp.IMAGINE_MAX_INPUT_IMAGES）
  * Gemini 5 张（utility.gemini_cdp.MAX_IMAGES）
  * QN     3 张（底图 + image2 / image3 两个参考槽，config_prompt.COMFY_MAX_REFS["qn"]）
  * MOSS   4 张（底图 + 3 个参考槽，config_prompt.COMFY_MAX_REFS["moss"]）
放不下的人退回「只用图1 + 文字描述」：不附肖像，提示词里写这个人的文字描述，让图1里这个人保持原样。

这个模块不依赖界面（tk），方便测试。
"""
from __future__ import annotations

# 后端 → 一次最多几张输入图（含图1）。0 / 1 = 只能发图1（这时全部人物都退回文字描述）。
BACKEND_MAX_IMAGES = {"grok": 5, "gemini": 5, "qn": 3, "moss": 4,
                      "qn_seedvr2": 3, "seedvr2": 1}  # 2026-12-08: Qwen + SeedVR2 同 Qwen；SeedVR2 只用底图
_NOTE_MAX = 10  # 括号说明不长于这个才放进称呼里（妻子 / 丈夫 / 嘉宾·心理咨询师）


def max_images(backend: str) -> int:
    return BACKEND_MAX_IMAGES.get(str(backend or "").strip().lower(), 5)


def _bits(row: dict) -> list:
    return [b.strip() for b in str((row or {}).get("name") or "").split("/") if b.strip()]


def _short_note(row: dict) -> str:
    note = str((row or {}).get("look") or (row or {}).get("note") or "").strip().strip("（）() ")
    if not note or len(note) > _NOTE_MAX or any(ch in note for ch in "，,。.；;"):
        return ""
    if "画面" in note or "畫面" in note:
        return ""
    return note


def person_label(row: dict) -> str:
    """称呼：'林芳（妻子）'；讲员 = '讲员'；没有名字 = '第2位人物'。"""
    row = row if isinstance(row, dict) else {}
    bits = _bits(row)
    host = row.get("role") == "host"
    if len(bits) >= 4:
        name = bits[-1]
    elif host:
        name = "讲员"
    else:
        pos = row.get("pos")
        name = f"第{pos}位人物" if pos else str(row.get("label") or "人物")
    note = _short_note(row)
    return f"{name}（{note}）" if note and note not in name else name


def person_desc(row: dict) -> str:
    """'woman/mature/chinese/林芳' → 'woman, mature, chinese'；再加上较长的本场说明。"""
    bits = _bits(row)
    desc = ", ".join(bits[:3]) if bits else ""
    look = str((row or {}).get("look") or "").strip()
    if look and not _short_note(row) and "画面" not in look:
        desc = f"{desc}; {look[:160]}" if desc else look[:160]
    return desc


def scene_portrait_rows(rows: list, *, use_actor: bool) -> list:
    """本场人物行（来自 content_pdf.scene_actor_reference_images）→ 这次要用的行。

    没勾「人物 (actor)」时返回空列表：不附肖像，提示词里也不提这些人。
    勾了时全部保留（没肖像的人靠文字），每行记下 ``portrait`` = 找到的肖像文件（找不到就是 ""）。
    讲员没有肖像就不留。"""
    if not use_actor:
        return []
    out = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        row = dict(r)
        row["portrait"] = row.get("image") or ""
        if row.get("role") == "host" and not row["portrait"]:
            continue
        out.append(row)
    return out


def number_portrait_only_rows(rows: list, backend: str = "grok") -> tuple:
    """没有场景底图：附带的图全是肖像，从第 1 张起编号。没有肖像文件的人 image_no 为 0。"""
    cap = max(0, max_images(backend))
    refs, out = [], []
    for r in rows or []:
        row = dict(r)
        ref = row.get("image") or ""
        if ref and ref not in refs and len(refs) < cap:
            refs.append(ref)
        if ref in refs:
            row["image_no"] = refs.index(ref) + 1
        else:
            row["image"], row["image_no"] = "", 0
        out.append(row)
    return out, refs


def number_web_rows(rows: list, base: str, backend: str = "grok") -> tuple:
    """Grok / Gemini：肖像从图2 起编号（同一个文件共用一个号），超过后端上限的人退回文字描述。
    返回 (rows, refs)。"""
    cap = max(0, max_images(backend) - 1)
    refs, out = [], []
    for r in rows or []:
        row = dict(r)
        ref = row.get("image") or ""
        if ref and ref != base and ref not in refs and len(refs) < cap:
            refs.append(ref)
        if ref in refs:
            row["image_no"] = refs.index(ref) + 2
        else:
            row["image"], row["image_no"] = "", 0
        out.append(row)
    return out, refs


def _ref_name(n: int, backend: str, zh: bool) -> str:
    if zh:
        return f"图{int(n)}"
    if str(backend or "").lower() in ("qn", "qn_seedvr2", "seedvr2"):
        return f"Picture {int(n)}"
    if str(backend or "").lower() == "moss":
        return f"image {int(n)}"
    return f"Image {int(n)}"


def portrait_reference_lines(rows: list, *, backend: str = "", comfy: bool = False, use_actor: bool = False,
                             generate: bool = False) -> list:
    """写给生图后端的「图N 是谁的肖像」说明 + 调整要求。没有任何肖像也没有退回文字的人时返回 []。

    ``comfy``=True（QN / MOSS）只写英文（名字照写中文）；Grok / Gemini 中文为主再加一句英文。"""
    with_img = [r for r in rows or [] if isinstance(r, dict) and r.get("image_no")]
    dropped = [r for r in rows or [] if isinstance(r, dict) and r.get("portrait") and not r.get("image_no")]
    if not with_img and not dropped:
        return []
    lines = []
    base_zh, base_en = _ref_name(1, backend, True), _ref_name(1, backend, False)
    if generate:
        if not comfy:
            lines.append("这些附带的图都是人物肖像，不是要修改的场景。请根据场景内容和讲话内容生成一张新图。")
        lines.append("PORTRAIT REFERENCES: every attached image is a character portrait, not a scene to edit. "
                     "Generate one new picture from the scene content and the spoken action.")
        seen = set()
        for r in with_img:
            n = int(r["image_no"])
            who, desc = person_label(r), person_desc(r)
            if (n, who) in seen:
                continue
            seen.add((n, who))
            ref_zh, ref_en = _ref_name(n, backend, True), _ref_name(n, backend, False)
            if not comfy:
                lines.append(f"{ref_zh} 是{who}的肖像" + (f"（{desc}）" if desc else "")
                             + "。新图里这个人的脸、发型和衣服照这张肖像，不要把肖像的背景、光线或画风带进新图。")
            extra = f" ({desc})" if desc else ""
            lines.append(
                f"{ref_en} is the portrait of {who}{extra}. In the new picture, match their face, hair and clothing. "
                "Do not copy the portrait's background, lighting or art style."
            )
        for r in dropped:
            who, desc = person_label(r), person_desc(r)
            if not comfy:
                lines.append(f"{who}没有附肖像，按文字来画" + (f"：{desc}" if desc else "") + "。")
            lines.append(f"{who} has no portrait attached" + (f" ({desc})" if desc else "") + ". Draw them from the text.")
        return lines
    if not comfy:
        lines.append(f"人物肖像参考：{base_zh} 是这一场现在的画面，只修改{base_zh}；其余的图都是人物肖像，只用来认人。")
        lines.append(
            f"先数{base_zh}里有几个人，改完以后人数尽量一样。"
            f"下面这些肖像只是其中一部分人，不是画面里的全部人。"
            f"没有肖像的人仍然留在{base_zh}里，不要删掉。"
            f"肖像按重要程度对上{base_zh}里已经有的人：第一张肖像是最主要的人，第二张是第二主要的人，依此类推。"
            f"只改对上的那个人的脸、发型和衣服。"
        )
    lines.append(
        f"Count the people already in {base_en} and keep about that many after the edit. "
        f"The portraits are only some of those people, not the whole cast. "
        f"People in {base_en} who have no portrait stay; do not delete them. "
        f"Match each portrait to a person already in {base_en} by importance: "
        f"the first portrait is the most important person, the second portrait is the second most important, and so on. "
        f"Change only that matched person's face, hair and clothing."
    )
    lines.append(f"PORTRAIT REFERENCES: {base_en} is the scene to edit. The other images are portraits used only for identity.")
    _rank_zh = {1: "最主要的那个人", 2: "第二主要的那个人", 3: "第三主要的那个人", 4: "第四主要的那个人"}
    seen = set()
    rank_i = 0
    for r in with_img:
        n = int(r["image_no"])
        who, desc = person_label(r), person_desc(r)
        if (n, who) in seen:
            continue
        seen.add((n, who))
        rank_i += 1
        rank_zh = _rank_zh.get(rank_i, f"第{rank_i}主要的那个人")
        rank_en = ("the most important person already in the picture" if rank_i == 1
                   else f"the {rank_i}th most important person already in the picture")
        ref_zh, ref_en = _ref_name(n, backend, True), _ref_name(n, backend, False)
        if not comfy:
            lines.append(
                f"{ref_zh} 是{who}的肖像" + (f"（{desc}）" if desc else "") + "。"
                f"这张肖像对应{base_zh}里{rank_zh}，不是{base_zh}里唯一的人。"
                f"把{base_zh}里的{who}调整成这张肖像里的人：脸（最重要，五官、脸型要像肖像），然后发型和衣服，都要和肖像一致；"
                f"{base_zh}的构图、镜头、这个人的姿势、动作和位置、场景、光线和其它内容都保持不变。"
                f"{base_zh}里其余的人留下。"
            )
        lines.append(
            f"{ref_en} is the portrait of {who}" + (f" ({desc})" if desc else "") + ". "
            f"It matches {rank_en}, not the only person in {base_en}. "
            f"Adjust {who} in {base_en} to match this portrait: the face first (most important), then hairstyle "
            f"and clothing. Keep the composition, camera, {who}'s pose, action and position, the setting, lighting "
            f"and everything else in {base_en}. Leave the other people in {base_en}."
        )
    for r in dropped:
        who, desc = person_label(r), person_desc(r)
        if not comfy:
            lines.append(f"{who}这次没有附肖像（后端张数不够），按文字描述认人" + (f"：{desc}" if desc else "")
                         + f"；{base_zh}里这个人保持原样。")
        lines.append(f"{who} has no portrait attached this time" + (f" ({desc})" if desc else "")
                     + f"; keep this person in {base_en} as they are.")
    # 勾了「人物 (actor)」时，缺的人照 ACTOR 规则补进去；没勾时人数不变
    if not comfy:
        if use_actor:
            lines.append(
                "不要把肖像的背景、光线或画风带进画面。"
                "名单里缺的人可以补上。"
                f"图里原来就有、这次没有肖像的人不要删，人数尽量和{base_zh}一样。"
            )
        else:
            lines.append("不要把肖像的背景、光线或画风带进画面；不要增加或去掉人物。")
    if use_actor:
        lines.append(
            "Never copy a portrait's background, lighting or art style. "
            "A listed person who is missing may be added. "
            f"Do not delete people already in {base_en} who have no portrait. "
            f"Keep about the same number of people as {base_en}."
        )
    else:
        lines.append("Never copy a portrait's background, lighting or art style. Do not add or remove people.")
    return lines
