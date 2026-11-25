"""本集前后对照：只根据返回结果改 speak_action。visual 和 actor 一律不动。"""
from __future__ import annotations

import re

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def episode_continuity_prompts(scenes: list) -> tuple[str, str]:
    """给模型的说明，以及这一集各场的 visual / speak_action / actor。"""
    system = (
        "你是剧本连续性编辑。只检查同一集里，前后场的 speak_action 放在一起听是否明显矛盾。\n"
        "visual 和 actor 只用来看懂这一场在做什么、是谁。不许改写画面，不许改人物，也不许在回答里重写这两项。\n"
        "人物编号 <1> <2> 保持原样，不能增删人物，不能把谁换成谁。\n"
        "只改有明显前后矛盾的说法。例如上一场已经送行、人已经离开，下一场又写成回去找这个人、像从来没离开过。"
        "把后面这场的说法改得能接上前面，语气放软，不要另起一个新情节，也不要大段重写没有问题的句子。\n"
        "没有明显矛盾的场，speak_action 一个字都不要改，原样抄回。\n"
        "圆括号是动作，不说出来。方括号是音效、感叹或音乐。说出来的话在括号外面。这些格式保留。\n"
        "只返回一个 JSON 数组，不要解释。每一项只有 id 和 speak_action。id 用给你的数字。每一场都要返回。"
    )
    blocks = []
    for index, scene in enumerate(scenes, 1):
        if not isinstance(scene, dict):
            continue
        blocks.append(
            f"【第{index}场】id={scene.get('id')}\n"
            f"visual:\n{str(scene.get('visual') or '').strip()}\n"
            f"speak_action:\n{str(scene.get('speak_action') or '').strip()}\n"
            f"actor:\n{str(scene.get('actor') or '').strip()}"
        )
    user = "下面是同一集的场景，按播放顺序排列。\n\n" + "\n\n".join(blocks)
    return system, user


def parse_continuity_reply(text: str):
    """从模型回答里取出 JSON。失败返回 None。"""
    import config

    raw = (text or "").strip()
    if not raw:
        return None
    raw = _FENCE_RE.sub("", raw).strip()
    parsed = config.parse_json_from_text(raw)
    if parsed is None:
        start = raw.find("[")
        end = raw.rfind("]")
        if start >= 0 and end > start:
            parsed = config.parse_json_from_text(raw[start:end + 1])
    if isinstance(parsed, dict):
        parsed = [parsed]
    if not isinstance(parsed, list):
        return None
    return parsed


def apply_speak_action_fixes(scenes: list, parsed) -> list[int]:
    """只把返回里不同的 speak_action 写回对应 id。返回改过的 id。

    回答里如果带了 visual 或 actor，忽略。空的 speak_action 不写，避免把一场讲话清掉。
    """
    by_id: dict[int, dict] = {}
    for scene in scenes or []:
        if not isinstance(scene, dict):
            continue
        try:
            sid = int(scene.get("id"))
        except (TypeError, ValueError):
            continue
        by_id[sid] = scene
    if isinstance(parsed, dict):
        parsed = [parsed]
    if not isinstance(parsed, list):
        return []
    changed: list[int] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        try:
            sid = int(item.get("id"))
        except (TypeError, ValueError):
            continue
        scene = by_id.get(sid)
        if scene is None:
            continue
        text = item.get("speak_action")
        if not isinstance(text, str) or not text.strip():
            continue
        text = text.strip()
        if text == str(scene.get("speak_action") or "").strip():
            continue
        scene["speak_action"] = text
        changed.append(sid)
    return changed
