"""t370u: 生场视频时动态分节（不再在建项目 / 出图后按 <Ns> 拆场）。

一场的 speaking 按手工 ``<s>``（Ctrl+S，加在某个 ``<n>`` 前面）分成几节。``<Ns>`` 是自言自语，不拆节。
生成时一节一节来：

1. 第 1 节：把这一场克隆一份插在它前面，克隆只留第 1 节的讲话（场景音频 / 时间轴也只留这一段），
   用这一场现在的起始图生成、导入到克隆上。原场景去掉这一节的讲话。
2. 克隆视频的最后一帧临时取出来，按「尾帧增强」选项（t376u：不增强 / MOSS / Qwen / Grok Image，t395u 默认 Qwen；2026-12-08 改成 不增强 / SeedVR2 / Grok Image，默认 SeedVR2）
   「提高分辨率」（保持原画风 + 项目画风）增强，写进原场景的 zero_image_last，作为下一节的起始图。
   增强失败（ComfyUI 不通、Grok 出错等）就用原末帧（打印警告）。
3. 原场景剩下的讲话如果还能分，就重复 1–2；最后一节不再克隆，直接用新的 zero_image_last 生成原场景的视频。

这里只放纯逻辑（可离线测）；读写媒体、ffmpeg、ComfyUI 由调用方注入。
"""
from __future__ import annotations

import copy
import os

from utility.speaking_marks import (
    format_segment_turns,
    speaking_segment_turns,
)

SEGMENT_OF_KEY = "video_segment_of"  # 克隆出来的那一节记下原场景 id
ACTION_CLIP_KEY = "video_action_clip"  # t463u: 这一节是从有讲话的场景里拆出来的单独动作（1.5–4.5 秒短片）
# 拆节时原场景上要能退回的字段
_SNAPSHOT_KEYS = ("speak_action", "speaking", "speaking_timing", "clip_audio", "clip", ACTION_CLIP_KEY)


def is_split_action_clip(scene) -> bool:
    """t463u: 拆出来的单独动作那一节（只有括号）才按 1.5–4.5 秒的动作短片生成。
    整场都是动作、没有拆的场景不算：照常按这一场的长度生成（MiniMax 自动长度）。"""
    if not isinstance(scene, dict):
        return False
    from utility.speak_beats import is_action_only_text

    if not is_action_only_text(str(scene.get("speak_action") or "")):
        return False
    return bool(scene.get(ACTION_CLIP_KEY)) or scene.get(SEGMENT_OF_KEY) is not None
_MISSING = object()


def _weight(text: str) -> int:
    """t457u: 只按说出来的字分时间（括号里的动作不念，不占音频）；只有动作的一段 = 0。"""
    from utility.speak_beats import strip_actions_for_tts

    spoken = strip_actions_for_tts(text)
    if not spoken:
        return 0
    return max(1, len("".join(spoken.split()))) + 1


def _norm(text: str) -> str:
    return " ".join(str(text or "").split())


def _spoken(text: str) -> str:
    """t380u: 只比讲话内容：加 <s> / 句中补一个同样的说话人标记不算改了文字。"""
    from utility.speaking_marks import SEGMENT_MARK_RE, strip_speaker_marks
    return "".join(strip_speaker_marks(SEGMENT_MARK_RE.sub(" ", str(text or ""))).split())


def _clamp_speaker(n) -> int:
    try:
        return min(3, max(1, int(n)))
    except (TypeError, ValueError):
        return 1


def turn_spans_from_timing(scene: dict, turns: list):
    """speaking_timing → 每句 (开始, 结束) 秒。对不上（文字改过 / 条数不同）返回 None。

    sections 可能一句一条，也可能把挨着的同一个人合成一条（wf_speaking 的做法）；
    合成的那条按字数分给里面的每一句。
    """
    tm = scene.get("speaking_timing") if isinstance(scene, dict) else None
    if not isinstance(tm, dict) or not turns:
        return None
    if _spoken(tm.get("text")) != _spoken(scene.get("speak_action")):
        return None
    secs = []
    for x in tm.get("sections") or []:
        if not isinstance(x, dict):
            return None
        try:
            a, b = float(x.get("start")), float(x.get("end"))
        except (TypeError, ValueError):
            return None
        secs.append((a, b))
    if not secs:
        return None
    if len(secs) == len(turns):
        return [(a, max(a, b)) for a, b in secs]
    groups: list = []
    for i, t in enumerate(turns):
        sp = _clamp_speaker(t.speaker)
        if groups and groups[-1][0] == sp:
            groups[-1][1].append(i)
        else:
            groups.append((sp, [i]))
    if len(groups) != len(secs):
        return None
    spans = [None] * len(turns)
    for (_sp, idxs), (a, b) in zip(groups, secs):
        total = sum(_weight(turns[i].text) for i in idxs) or 1
        cur = a
        for k, i in enumerate(idxs):
            end = b if k == len(idxs) - 1 else cur + (b - a) * _weight(turns[i].text) / total
            spans[i] = (cur, max(cur, end))
            cur = end
    return spans


def estimated_turn_spans(turns: list, seconds: float):
    """没有可用时间轴：按字数把整段音频分给每一句。"""
    try:
        seconds = float(seconds or 0)
    except (TypeError, ValueError):
        seconds = 0.0
    if seconds <= 0 or not turns:
        return None
    total = sum(_weight(t.text) for t in turns) or 1
    cur, out = 0.0, []
    for k, t in enumerate(turns):
        end = seconds if k == len(turns) - 1 else cur + seconds * _weight(t.text) / total
        out.append((cur, end))
        cur = end
    return out


def plan_first_segment(scene: dict, split_actions: bool = False):
    """这一场能分节就返回计划：第 1 节、剩下的讲话、句数等。只有一节返回 None。
    t457u: split_actions=True（MiniMax）时只有括号的段也单独一节。"""
    if not isinstance(scene, dict):
        return None
    groups = speaking_segment_turns(scene.get("speak_action") or "", split_actions)
    if len(groups) < 2:
        return None
    turns = [t for g in groups for t in g]
    n_first = len(groups[0])
    return {
        "first": format_segment_turns(groups[0]),
        "rest": format_segment_turns(turns[n_first:]),
        "n_first": n_first,
        "turns": turns,
        "count": len(groups),
    }


def segment_cut_seconds(scene: dict, plan: dict, audio_seconds=None) -> tuple:
    """第 1 节和后面的分界（秒）。返回 (秒, 来源 'timing' / 'estimate', 每句时间)；算不出返回 (None, '', None)。"""
    turns, n = plan["turns"], plan["n_first"]
    spans = turn_spans_from_timing(scene, turns)
    source = "timing"
    if spans is None:
        spans = estimated_turn_spans(turns, audio_seconds)
        source = "estimate"
    if not spans:
        return None, "", None
    a, b = spans[n - 1][1], spans[n][0]
    cut = (a + b) / 2.0 if b >= a else b
    return round(cut, 3), source, spans


def _timing_for(turns: list, spans: list, offset: float, text: str, duration=None, per_turn: bool = True) -> dict:
    sections = []
    for t, (a, b) in zip(turns, spans):
        a, b = max(0.0, a - offset), max(0.0, b - offset)
        sp = _clamp_speaker(t.speaker)
        if not per_turn and sections and sections[-1]["speaker"] == sp:
            sections[-1]["end"] = round(b, 2)
            sections[-1]["text"] = (sections[-1]["text"] + t.text).strip()
            continue
        sections.append({"speaker": sp, "start": round(a, 2), "end": round(b, 2), "text": t.text})
    rec = {"text": (text or "").strip(), "sections": sections}
    if duration and duration > 0:
        rec["duration"] = round(float(duration), 3)
    return rec


def new_scene_id(scenes) -> int:
    ids = []
    for s in scenes or []:
        if isinstance(s, dict):
            try:
                ids.append(int(s.get("id") or 0))
            except (TypeError, ValueError):
                pass
    nid = ((max(ids) if ids else 0) // 100 + 1) * 100
    return max(nid, 10000)


def split_first_segment(scenes: list, scene: dict, *, next_id=None, clone_images=None,
                        cut_audio=None, audio_seconds=None, store_media=None, split_actions: bool = False):
    """把第 1 节拆成一场新场景，插在 ``scene`` 前面。返回 token（给 undo / 接末帧用）；不能分返回 None。

    - ``clone_images(src, dst)``：给克隆独立拷贝图槽（默认 scene_image_slots.clone_image_slots）。
    - ``cut_audio(path, start, length) -> 新文件``、``audio_seconds(path)``、``store_media(scene, key, ext, path)``：
      有场景音频（clip_audio）时按分界切成两段，各写回自己的场景。
    原场景还是同一个 dict（批量里拿着它的引用不变），只是讲话少了第 1 节。
    """
    if not isinstance(scenes, list) or not isinstance(scene, dict):
        return None
    try:
        idx = next(i for i, s in enumerate(scenes) if s is scene)
    except StopIteration:
        return None
    plan = plan_first_segment(scene, split_actions)
    if not plan:
        return None
    if clone_images is None:
        from utility.scene_image_slots import clone_image_slots as clone_images

    snapshot = {k: (copy.deepcopy(scene[k]) if k in scene else _MISSING) for k in _SNAPSHOT_KEYS}

    audio = scene.get("clip_audio") or ""
    has_audio = bool(isinstance(audio, str) and audio and os.path.isfile(audio))
    total = None
    if has_audio and callable(audio_seconds):
        try:
            total = float(audio_seconds(audio) or 0) or None
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 分节：场景音频长度没读出来：{exc}")
            total = None
    cut, source, spans = segment_cut_seconds(scene, plan, total)
    per_turn = False
    tm = scene.get("speaking_timing")
    if isinstance(tm, dict) and len(tm.get("sections") or []) == len(plan["turns"]):
        per_turn = True

    clone = copy.deepcopy(scene)
    clone["id"] = int(next_id) if next_id is not None else new_scene_id(scenes)
    for key in ("clip", "clip_audio", "speaking_timing", "video_speech_speed", "video_prompt_log"):
        clone.pop(key, None)
    try:
        clone_images(scene, clone)
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ 分节：没有独立拷贝场景图，这一场不分节：{exc}")
        return None

    n = plan["n_first"]
    head_turns, rest_turns = plan["turns"][:n], plan["turns"][n:]
    from utility.speaking_marks import turn_is_action_only

    # t457u: 单独动作那一节不带场景音频（配音里本来就没有它）；说话那一节保留整段音频，不按估算硬切
    head_action = bool(split_actions) and all(turn_is_action_only(t) for t in head_turns)
    rest_action = bool(split_actions) and bool(rest_turns) and all(turn_is_action_only(t) for t in rest_turns)
    audio_cut = False
    keep_audio = False
    if has_audio and head_action:
        keep_audio = True
        print("ℹ️ 分节：这一节只有动作，不带场景音频；原场景的音频不动")
    elif has_audio and rest_action and callable(store_media):
        try:
            store_media(clone, "clip_audio", ".wav", audio)  # 说话那一节拿整段音频；剩下只有动作，不要音频
            audio_cut = True
            cut = total or cut
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 分节：场景音频没给到说话那一节：{exc}")
            clone.pop("clip_audio", None)
    elif has_audio and cut and total and 0 < cut < total and callable(cut_audio) and callable(store_media):
        try:
            head = cut_audio(audio, 0.0, cut)
            tail = cut_audio(audio, cut, total - cut)
            if not (head and os.path.isfile(head) and tail and os.path.isfile(tail)):
                raise RuntimeError("切出来的音频不在")
            store_media(clone, "clip_audio", ".wav", head)
            store_media(scene, "clip_audio", ".wav", tail)
            audio_cut = True
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 分节：场景音频没切成，两边都不带场景音频：{exc}")
            clone.pop("clip_audio", None)
    elif has_audio:
        print("⚠️ 分节：场景音频没法按节切开，克隆这一节不带场景音频")

    clone["speak_action"] = plan["first"]
    if head_action:  # 标出拆出来的单独动作那一节（生成时按正常长度，最短约 5.17 秒）
        clone[ACTION_CLIP_KEY] = True
    else:
        clone.pop(ACTION_CLIP_KEY, None)
    if spans and not head_action:  # t457u: 只有动作的那一节没有讲话时间轴
        clone["speaking_timing"] = _timing_for(head_turns, spans[:n], 0.0, plan["first"],
                                               cut if audio_cut else None, per_turn)
    clone[SEGMENT_OF_KEY] = scene.get("id")

    scene["speak_action"] = plan["rest"]
    if rest_action:
        scene[ACTION_CLIP_KEY] = True
    else:
        scene.pop(ACTION_CLIP_KEY, None)
    if spans and keep_audio:  # t457u: 音频没切，时间也不挪
        scene["speaking_timing"] = _timing_for(rest_turns, spans[n:], 0.0, plan["rest"], None, per_turn)
    elif spans and not rest_action:
        scene["speaking_timing"] = _timing_for(rest_turns, spans[n:], cut or 0.0, plan["rest"],
                                               (total - cut) if audio_cut else None, per_turn)
    else:
        scene.pop("speaking_timing", None)
    if has_audio and (rest_action or not (audio_cut or keep_audio)):
        scene.pop("clip_audio", None)  # 整场音频对不上剩下的讲话；拆节失败退回时从 snapshot 还原
    scene.pop("clip", None)  # 整场的旧预览片不对了；调用方重做静态预览
    scenes.insert(idx, clone)
    return {
        "clone": clone, "scene": scene, "snapshot": snapshot, "cut": cut, "cut_source": source,
        "audio_cut": audio_cut, "segments": plan["count"],
    }


def undo_first_segment(scenes: list, token: dict) -> bool:
    """生成 / 导入失败：去掉克隆，原场景的讲话、音频、时间轴、预览片退回拆节前。"""
    if not isinstance(token, dict):
        return False
    clone, scene = token.get("clone"), token.get("scene")
    if isinstance(scenes, list):
        for i, s in enumerate(scenes):
            if s is clone:
                del scenes[i]
                break
    if isinstance(scene, dict):
        for key, val in (token.get("snapshot") or {}).items():
            if val is _MISSING:
                scene.pop(key, None)
            else:
                scene[key] = val
    return True


def enhance_last_frame(frame_path: str, *, style: str = "", upscale=None, sharpen=None) -> tuple:
    """末帧 → 下一节的起始图。``upscale(path, target, style) -> PIL`` （MOSS 提高分辨率）。
    t397u: ``sharpen`` = upscale_sharpen(后端)，颜色对齐后再轻度 USM（QN）。

    返回 (图路径, 是否增强了, 说明)。增强失败（ComfyUI 不通等）返回原末帧和原因，调用方照常往下做。
    """
    if not frame_path or not os.path.isfile(frame_path):
        raise FileNotFoundError(f"末帧不在：{frame_path}")
    if not callable(upscale):
        return frame_path, False, "没有提高分辨率的后端"
    try:
        import tempfile

        from utility.image_upscale import finish_upscale, upscale_target_for_image

        target = upscale_target_for_image(frame_path)
        if not target:
            raise ValueError("读不出末帧尺寸")
        img = upscale(frame_path, target, style)
        if img is None or not hasattr(img, "save"):
            raise RuntimeError("提高分辨率没有返回图")
        img = finish_upscale(img, target, frame_path, sharpen=sharpen)  # t377u 对齐尺寸 + 颜色；t397u 锐化
        fd, out = tempfile.mkstemp(suffix=".png", prefix="seg_lastframe_up_")
        os.close(fd)
        img.convert("RGB").save(out)
        return out, True, f"{target[0]}x{target[1]}"
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ 分节：末帧提高分辨率失败，用原末帧接下一节：{exc}")
        return frame_path, False, str(exc)


# ---- t376u: 尾帧增强选项 ----
# 2026-12-08: 增强 / 修复一律用 SeedVR2（ASUS2060）。原来的 MOSS / Qwen 两个选项去掉，记过 moss / qn 的项目读出来是 SeedVR2；
# Qwen 只用来按提示改图。Grok Image 留着（只有手动选它才用）。
# 2026-12-08b: Grok Image 也去掉（Tom：全部 SeedVR2）；记过 grok 的项目读出来是 SeedVR2。grok_upscale 函数留着不用。
LAST_FRAME_ENHANCE_OPTIONS = (("none", "不增强"), ("seedvr2", "SeedVR2"))
LAST_FRAME_ENHANCE_DEFAULT = "seedvr2"
_ENHANCE_ALIASES = {"": LAST_FRAME_ENHANCE_DEFAULT, "off": "none", "raw": "none", "no": "none",
                    "moss": "seedvr2", "qn": "seedvr2", "qwen": "seedvr2", "seedvr": "seedvr2",
                    "grok": "seedvr2", "grok_image": "seedvr2", "grokimage": "seedvr2"}


def normalize_last_frame_enhance(value) -> str:
    """记下的选项 → none / seedvr2；旧的 moss / qn / grok = seedvr2；不认得的（含没记过）= 默认 SeedVR2。"""
    v = str(value or "").strip().lower().replace(" ", "")
    v = _ENHANCE_ALIASES.get(v, v)
    return v if v in dict(LAST_FRAME_ENHANCE_OPTIONS) else LAST_FRAME_ENHANCE_DEFAULT


def last_frame_enhance_label(value) -> str:
    return dict(LAST_FRAME_ENHANCE_OPTIONS)[normalize_last_frame_enhance(value)]


def _last_frame_redraw_prompt(target, style, backend):
    """t462u: 不再写项目画风（``style`` 只为兼容保留，不用）：保持尾帧现有的画风，构图、内容、颜色都不变；
    目标 = 增强细节、修复失真（特别是脸；手 / 身体 / 四肢走样的也按现有画风修正常），身份、姿势、表情不变。"""
    import config_prompt

    reference = ("the attached frame" if backend == "grok"
                 else config_prompt.comfy_image_ref(backend, 1))
    width, height = target
    prompt = (
        f"CONTINUITY FRAME REDRAW. Use {reference} as the composition and identity reference. "
        f"Generate one {width}x{height} image of the same instant and viewpoint. "
        f"Keep the existing style of {reference} exactly as it is: whatever art style it already has, at the same "
        "strength. No restyling; the same composition, content and colors. "
        "Preserve camera framing, subject placement and scale, identity, hairstyle, expression, gaze, mouth "
        "position, body pose, costume design, background, existing text, lighting direction and color palette. "
        "Locally redraw blurred or compressed details, especially eyes, eyebrows, lips, facial features, visible "
        "hands and garment folds. Blend the regenerated details into the surrounding image and shadows. "
        + " ".join(config_prompt.UPSCALE_REPAIR_LINES) +
        " Keep distant faces and background detail appropriate to the shot scale."
    )
    negative = (
        "changed identity, changed expression, changed gaze, changed pose, changed costume, shifted framing, "
        "color shift, relighting, restyled, different art style, artificial outlines, sharpening halos, waxy skin, "
        "plastic skin, distorted eyes, distorted face, malformed hands, deformed limbs, exaggerated teeth, "
        "invented accessories, altered text"
    )
    return prompt, negative


def last_frame_upscaler(mode, *, status=None, account: str = ""):
    """选项 → ``upscale(path, target, style) -> PIL``（给 enhance_last_frame）；「不增强」返回 None。"""
    m = normalize_last_frame_enhance(mode)
    if m == "none":
        return None
    return lambda p, t, s: seedvr2_upscale(p, t, s, status=status)


def seedvr2_upscale(frame_path: str, target, style: str = "", *, server=None, timeout_s: float = 600.0, status=None):
    """2026-12-08: SeedVR2 7B 增强修复尾帧 / 抽帧（不用提示词；输出按原图比例、长边 1920，再由 finish_upscale 对齐到 target）。"""
    from utility.sd_image_processor import generate_image_seedvr2_enhance

    long_side = max(int(v) for v in target) if target else 1920
    return generate_image_seedvr2_enhance("", [frame_path], server=server, timeout_s=timeout_s, status=status,
                                          long_side=long_side)


def enhance_segment_last_frame(frame_path: str, *, mode=LAST_FRAME_ENHANCE_DEFAULT, style: str = "",
                               status=None, account: str = "") -> tuple:
    """t376u: 按选项增强末帧。返回 (图路径, 是否增强了, 说明)；不增强 / 失败都返回原末帧。"""
    m = normalize_last_frame_enhance(mode)
    if m == "none":
        if not frame_path or not os.path.isfile(frame_path):
            raise FileNotFoundError(f"末帧不在：{frame_path}")
        return frame_path, False, "选了不增强"
    return enhance_last_frame(frame_path, style=style,
                              upscale=last_frame_upscaler(m, status=status, account=account))


def qn_upscale(frame_path: str, target, style: str = "", *, server=None, timeout_s: float = 600.0, status=None):
    """用 Qwen 以尾帧为采样起点重绘细节（t462u: 保持尾帧现有画风，修复失真）。
    2026-12-08: 不再使用（增强修复一律 seedvr2_upscale），留着不删。"""
    from utility.image_upscale import comfy_upscale_canvas, upscale_init_denoise, upscale_supersample
    from utility.sd_image_processor import generate_image_qwen_edit

    pos, neg = _last_frame_redraw_prompt(target, style, "qn")
    canvas = comfy_upscale_canvas(target, upscale_supersample("qn"))  # t397u: 1.5 倍画布超采样，再缩回目标尺寸
    return generate_image_qwen_edit(pos, [frame_path], server=server, negative=neg, adapt=False,
                                    width=canvas[0], height=canvas[1], timeout_s=timeout_s,
                                    status=status, init_denoise=upscale_init_denoise("qn"))  # t377u


def grok_upscale(frame_path: str, target, style: str = "", *, account: str = "", status=None):
    """用 Grok Image 参考尾帧重绘细节。2026-12-08b: 不再使用（尾帧增强一律 SeedVR2），留着不删。"""
    from utility import chrome_account, grok_cdp

    prompt, negative = _last_frame_redraw_prompt(target, style, "grok")
    with chrome_account.use(account or ""):
        return grok_cdp.make_image(f"{prompt}\nAvoid: {negative}.", [frame_path], status)


def moss_upscale(frame_path: str, target, style: str = "", *, server=None, timeout_s: float = 600.0, status=None):
    """用 MOSS 以尾帧为采样起点重绘细节（t462u: 保持尾帧现有画风，修复失真）。
    2026-12-08: 不再使用（MOSS 选项已改成 SeedVR2），留着不删。"""
    from utility.image_upscale import comfy_upscale_canvas, upscale_init_denoise
    from utility.sd_image_processor import generate_image_moss_edit

    pos, neg = _last_frame_redraw_prompt(target, style, "moss")
    canvas = comfy_upscale_canvas(target)
    return generate_image_moss_edit(pos, [frame_path], server=server, negative=neg, adapt=False,
                                    width=canvas[0], height=canvas[1], timeout_s=timeout_s,
                                    status=status, init_denoise=upscale_init_denoise("moss"))  # t377u
