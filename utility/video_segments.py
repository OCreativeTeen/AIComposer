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


def is_story_child(scene) -> bool:
    """已经拆开的后面几节（story 第 2 节起）。全集提交不把它们当成新的原场。"""
    if not isinstance(scene, dict):
        return False
    try:
        part = int(scene.get("story_part") or 0)
        total = int(scene.get("story_parts") or 0)
    except (TypeError, ValueError):
        return False
    return total >= 2 and part > 1


def original_scene_rows(scenes) -> list:
    """拆场之前的原场顺序。后面几节跟着第 1 节，不单独占一台机器。"""
    return [s for s in (scenes or []) if isinstance(s, dict) and not is_story_child(s)]


def story_group_of(scenes, scene) -> list:
    """从第 1 节往后，把紧挨着的同一组分节收成一组。还没拆、或对不上，就只返回这一场。"""
    if not isinstance(scenes, list) or not isinstance(scene, dict):
        return []
    try:
        idx = next(i for i, s in enumerate(scenes) if s is scene)
    except StopIteration:
        return []
    try:
        total = int(scene.get("story_parts") or 0)
        part = int(scene.get("story_part") or 0)
    except (TypeError, ValueError):
        return [scene]
    if total < 2 or part != 1:
        return [scene]
    origin = str(scene.get("id") or "")
    group = [scene]
    for nxt in scenes[idx + 1:]:
        if not isinstance(nxt, dict):
            break
        try:
            sp = int(nxt.get("story_part") or 0)
            st = int(nxt.get("story_parts") or 0)
        except (TypeError, ValueError):
            break
        if st != total or sp != len(group) + 1:
            break
        if str(nxt.get("story_of") or "") != origin:
            break
        group.append(nxt)
        if len(group) >= total:
            break
    return group


def story_forward_of(scenes, scene) -> list:
    """从这一场起，把后面紧挨着的同一组分节收进来（含自己）。
    点在第 1 节就整组；点在后面一节就从这一节做到最后，不回头重做前面。"""
    if not isinstance(scenes, list) or not isinstance(scene, dict):
        return []
    try:
        idx = next(i for i, s in enumerate(scenes) if s is scene)
    except StopIteration:
        return []
    try:
        total = int(scene.get("story_parts") or 0)
        part = int(scene.get("story_part") or 0)
    except (TypeError, ValueError):
        return [scene]
    if total < 2 or part < 1:
        return [scene]
    origin = str(scene.get("id") if part == 1 else (scene.get("story_of") or ""))
    if not origin:
        return [scene]
    group = [scene]
    expect = part
    for nxt in scenes[idx + 1:]:
        if not isinstance(nxt, dict):
            break
        try:
            sp = int(nxt.get("story_part") or 0)
            st = int(nxt.get("story_parts") or 0)
        except (TypeError, ValueError):
            break
        if st != total or sp != expect + 1 or str(nxt.get("story_of") or "") != origin:
            break
        group.append(nxt)
        expect = sp
        if expect >= total:
            break
    return group


_STORY_UNDO = {}
_STORY_UNDO_KEYS = ("clip", "clip_audio", "video_speech_speed", "video_prompt_log",
                    "story", "story_part", "story_parts", "story_of", "extension",
                    "clip_image", "clip_image_last", "narration_image", "narration_image_last",
                    "zero_image", "zero_image_last", "story_frames")


def _story_snapshot(scene: dict) -> dict:
    return {k: (copy.deepcopy(scene[k]) if k in scene else _MISSING) for k in _STORY_UNDO_KEYS}


def pop_story_undo(scene) -> dict | None:
    if not isinstance(scene, dict):
        return None
    return _STORY_UNDO.pop(id(scene), None)


def undo_story_split(scenes: list, token: dict) -> bool:
    """拆场后有一节没做成：去掉插进去的场，原场的视频、音频和拆之前的字段都放回去。"""
    if not isinstance(scenes, list) or not isinstance(token, dict) or token.get("done"):
        return False
    scene = token.get("scene")
    if scene not in scenes:
        want = token.get("id")
        scene = next((s for s in scenes if isinstance(s, dict) and s.get("id") == want), None)
    if not isinstance(scene, dict):
        return False
    drop = {i for i in (token.get("clone_ids") or [])}
    kept = []
    for s in scenes:
        if isinstance(s, dict) and s is not scene and s.get("id") in drop:
            continue
        kept.append(s)
    scenes[:] = kept
    for key, value in (token.get("snapshot") or {}).items():
        if value is _MISSING:
            scene.pop(key, None)
        else:
            scene[key] = copy.deepcopy(value)
    token["done"] = True
    return True


def video_file_usable(path) -> str:
    """生成结果不能导入时返回原因。空文件、时长为 0 的文件都算失败。"""
    if not path or not os.path.isfile(str(path)):
        return "没有视频文件"
    try:
        size = os.path.getsize(path)
    except OSError:
        return "视频文件读不到"
    if size < 4096:
        return "视频文件是空的"
    try:
        import subprocess

        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True, text=True, timeout=20,
        )
        text = (probe.stdout or "").strip()
        if text:
            if float(text) < 0.15:
                return "视频时长是 0"
    except Exception:  # noqa: BLE001
        pass
    return ""


def _apply_hop_frames(targets, hop_images) -> None:
    """每一场只留这一段的两张：起始图是这一段的首帧，结束图是这一段的尾帧。中间的 Frame 清掉。"""
    paths = [str(p) for p in (hop_images or []) if str(p or "") and os.path.isfile(str(p))]
    if len(paths) != len(targets) + 1:
        print(f"⚠️ 表演故事分节：图有 {len(paths)} 张，场有 {len(targets)} 场，对不上，画面不改")
        return
    for i, sc in enumerate(targets):
        sc["clip_image"] = paths[i]
        sc["clip_image_last"] = paths[i + 1]
        sc["story_frames"] = True
        for slot in ("narration_image", "narration_image_last", "zero_image", "zero_image_last"):
            sc.pop(slot, None)


def split_story_scenes(scenes: list, scene: dict, parts, *, bounds=None, cut_audio=None,
                       cut_video=None, audio_seconds=None, store_media=None, clone_images=None,
                       hop_images=None) -> list:
    """表演故事 · 分节：按连续的 story 把一场拆成几场。

    每一场的 speak_action、visual 保持原样。``story`` 是这一段要演的内容：
    第一段起头，中间接着演，最后一段收束。只给一段时不插新场，只把 story 写在原场上。
    ``bounds`` 是 [(开始秒, 结束秒), ...]，和 parts 一样长时，按同样的起止把原来的
    场景音频和场景视频切开，分别写进每一场，整段文件留在磁盘上（拆失败可以退回）。
    然后再生成。拆成多场时，前面几场的延长改成 0（直接接上下一节），最后一场保持原来的延长
    （没写过就是 2w，用来接下一个原场）。
    返回按顺序的场景（含原场）。场景不在列表里、或没有内容时返回空。
    """
    texts = [" ".join(str(p).split()) for p in (parts or []) if str(p or "").strip()]
    if not isinstance(scenes, list) or not isinstance(scene, dict) or not texts:
        return []
    try:
        idx = next(i for i, s in enumerate(scenes) if s is scene)
    except StopIteration:
        return []
    n = len(texts)
    _undo_snap = _story_snapshot(scene)
    scene["story"] = texts[0]
    scene["story_part"] = 1
    scene["story_parts"] = n
    if n == 1:
        return [scene]
    if hop_images and clone_images is None:
        # 每一场的两张图下面按段再指定。这里不另拷一整套。
        clone_images = lambda _src, _dst: {}
    elif clone_images is None:
        from utility.scene_image_slots import clone_image_slots as clone_images

    base = new_scene_id(scenes)
    clones = []
    for i, text in enumerate(texts[1:], start=2):
        clone = copy.deepcopy(scene)
        clone["id"] = base + (i - 2) * 100
        for key in ("clip", "clip_audio", "video_speech_speed", "video_prompt_log"):
            clone.pop(key, None)
        try:
            clone_images(scene, clone)
        except Exception as exc:  # noqa: BLE001
            from utility.scene_image_slots import COVER_SEED_SLOTS

            has_still = any(isinstance(scene.get(slot), str) and scene.get(slot)
                            and os.path.isfile(scene.get(slot)) for slot in COVER_SEED_SLOTS)
            if has_still:
                print(f"⚠️ 表演故事没拆成多场：{exc}")
                scene["story"] = " ".join(texts)
                scene["story_part"] = 1
                scene["story_parts"] = 1
                scene.pop("story_of", None)
                return [scene]
            print(f"⚠️ 表演故事：这一场没有画面文件，新场不另拷图：{exc}")
        clone["story"] = text
        clone["story_part"] = i
        clone["story_parts"] = n
        clone["story_of"] = scene.get("id")
        clones.append(clone)

    audio = scene.get("clip_audio") or ""
    has_audio = bool(isinstance(audio, str) and audio and os.path.isfile(audio))
    pieces = [None] * n
    cut_ok = False
    if (has_audio and isinstance(bounds, list) and len(bounds) == n
            and callable(cut_audio) and callable(store_media)):
        try:
            for i, span in enumerate(bounds):
                start, end = float(span[0]), float(span[1])
                length = end - start
                if length <= 0.05:
                    raise RuntimeError("这一节太短")
                piece = cut_audio(audio, start, length)
                if not piece or not os.path.isfile(piece):
                    raise RuntimeError("切出来的音频不在")
                pieces[i] = piece
            cut_ok = True
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 表演故事：场景音频没按节切开，后面几场不带音频：{exc}")
            pieces = [None] * n
    if cut_ok:
        try:
            store_media(scene, "clip_audio", ".wav", pieces[0])
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 表演故事：第 1 节的音频没写回：{exc}")
        for clone, piece in zip(clones, pieces[1:]):
            if not piece:
                continue
            try:
                store_media(clone, "clip_audio", ".wav", piece)
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ 表演故事：后面一节的音频没写上：{exc}")
                clone.pop("clip_audio", None)
    else:
        for clone in clones:
            clone.pop("clip_audio", None)
    video = scene.get("clip") or ""
    has_video = bool(isinstance(video, str) and video and os.path.isfile(video))
    video_pieces = [None] * n
    if (has_video and isinstance(bounds, list) and len(bounds) == n
            and callable(cut_video) and callable(store_media)):
        for i, span in enumerate(bounds):
            try:
                start, end = float(span[0]), float(span[1])
            except (TypeError, ValueError, IndexError):
                continue
            length = end - start
            if length <= 0.05:
                continue
            try:
                piece = cut_video(video, start, length)
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ 表演故事：第 {i + 1} 节的原视频没切开：{exc}")
                piece = None
            if piece and os.path.isfile(piece):
                video_pieces[i] = piece
            else:
                print(f"⚠️ 表演故事：第 {i + 1} 节的原视频没切开")
    targets = [scene, *clones]
    stored_video = [False] * n
    if any(video_pieces):
        for i, (target, piece) in enumerate(zip(targets, video_pieces)):
            if not piece:
                continue
            try:
                store_media(target, "clip", ".mp4", piece)
                stored_video[i] = True
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ 表演故事：第 {i + 1} 节的视频没写上：{exc}")
                target.pop("clip", None)
    if isinstance(bounds, list) and len(bounds) == n:
        try:
            origin = float(scene.get("start") or 0)
        except (TypeError, ValueError):
            origin = 0.0
        for part, span in zip([scene, *clones], bounds):
            try:
                a, b = float(span[0]), float(span[1])
            except (TypeError, ValueError, IndexError):
                continue
            if b > a:
                part["start"] = round(origin + a, 3)
                part["end"] = round(origin + b, 3)
    for key in ("video_speech_speed", "video_prompt_log"):
        scene.pop(key, None)
    if not stored_video[0]:
        scene.pop("clip", None)
    from utility.scene_join import extension_value

    kept_extension = extension_value(scene)
    for part in [scene] + clones[:-1]:
        part["extension"] = 0
    clones[-1]["extension"] = kept_extension
    targets = [scene, *clones]
    if hop_images:
        _apply_hop_frames(targets, hop_images)
    at = idx + 1
    for clone in clones:
        scenes.insert(at, clone)
        at += 1
    video_n = sum(1 for ok in stored_video if ok)
    audio_note = "原来的音频按同样的时间切开，写进每一场。" if cut_ok else "场景音频没有切开。"
    video_note = (f"原来的视频也切成 {video_n} 段，写进对应的场。" if video_n
                  else "这一场没有可切开的原视频。")
    print(f"表演故事分节：拆成 {n} 场。第 1 场起头，后面接着演，最后一场收束。"
          f"{audio_note}{video_note}然后再生成。")
    _STORY_UNDO[id(scene)] = {
        "scene": scene, "id": scene.get("id"),
        "clone_ids": [c.get("id") for c in clones], "snapshot": _undo_snap,
    }
    return [scene] + clones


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
    from utility.comfy_image_health import seedvr2_ready

    if m == "seedvr2" and not seedvr2_ready():
        print("尾帧增强：启动自检时 SeedVR2 不可用，不修复")
        return frame_path, False, "SeedVR2 不可用，跳过"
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
