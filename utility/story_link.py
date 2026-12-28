"""表演故事 · 连接：按已有的首帧、Frame、尾帧把这一场分成相邻的几段。

有几张图就少一段。音频等分。一段超过这一档最长，就按最长生成。
拼的时候丢掉生成的声音。导入时再按这一场原来的音频把画面伸缩对齐，并灌回原来的声音。
"""

from __future__ import annotations

import os

# 首帧、Frame 1、Frame 2、尾帧。到 Frame 2 为止。Frame 3 有图也不参加生视频。
# 最多 4 张图，所以一段场景最多分成 3 段。
LINK_SLOTS = (
    ("clip_image", "首帧"),
    ("narration_image", "Frame 1"),
    ("narration_image_last", "Frame 2"),
    ("clip_image_last", "尾帧"),
)
MAX_LINK_HOPS = 3
# 一张图代表故事走到第几节之后。首帧是还没开始，尾帧是三节都结束。
_SLOT_RANK = {
    "clip_image": 0,
    "narration_image": 1,
    "narration_image_last": 2,
    "clip_image_last": 3,
}


_NEED_SLOTS = {
    1: ("clip_image", "clip_image_last"),
    2: ("clip_image", "narration_image", "clip_image_last"),
    3: ("clip_image", "narration_image", "narration_image_last", "clip_image_last"),
}


def story_frames_error(scene) -> str:
    """生视频按已有的图分节：首帧和尾帧是一节，有 Frame 1 是两节，再有 Frame 2 是三节。

    有 Frame 2、没有 Frame 1 时，Frame 2 当作 Frame 1。缺了首帧就返回原因，调用方不生成。没有尾帧时，尾帧用首帧。
    """
    if not isinstance(scene, dict):
        return "没有这一场，没法生视频。"
    labels = dict(LINK_SLOTS)
    have = []
    for slot, _label in LINK_SLOTS:
        path = str(scene.get(slot) or "")
        if path and os.path.isfile(path):
            have.append(slot)
    if "clip_image" not in have:
        return "缺了首帧。没有首帧，不生成。"
    return ""


def picture_frames_error(scene) -> str:
    """生视频自己看预览里的图。首帧要有。有 Frame 2 却没有 Frame 1 时，Frame 2 当作 Frame 1。

    只有首帧、没有尾帧，也可以生成。没有尾帧时，尾帧就用首帧。
    """
    if not isinstance(scene, dict):
        return "没有这一场，没法生视频。"
    have = []
    for slot, _label in LINK_SLOTS:
        path = str(scene.get(slot) or "")
        if path and os.path.isfile(path):
            have.append(slot)
    if "clip_image" not in have:
        return "缺了首帧。不生成。"
    return ""


def existing_link_images(scene) -> list:
    """这一场真有文件的图，按首帧、Frame 1、Frame 2、尾帧。空的跳过。

    有 Frame 2、没有 Frame 1 时，Frame 2 当作 Frame 1。
    Frame 3（zero_image）即使有文件也不算。看到 Frame 2 就停。最多 4 张，也就是最多 3 段。
    """
    out = []
    if not isinstance(scene, dict):
        return out
    frame1 = str(scene.get("narration_image") or "")
    frame2 = str(scene.get("narration_image_last") or "")
    frame1_ok = bool(frame1 and os.path.isfile(frame1))
    frame2_ok = bool(frame2 and os.path.isfile(frame2))
    for slot, label in LINK_SLOTS:
        path = str(scene.get(slot) or "")
        if slot == "narration_image" and not frame1_ok and frame2_ok:
            out.append({"slot": "narration_image_last", "label": "Frame 1", "path": frame2})
            continue
        if slot == "narration_image_last" and not frame1_ok:
            continue
        if slot == "clip_image_last" and not (path and os.path.isfile(path)):
            first = str(scene.get("clip_image") or "")
            if first and os.path.isfile(first):
                out.append({"slot": "clip_image_last", "label": "尾帧", "path": first})
            if len(out) >= MAX_LINK_HOPS + 1:
                break
            continue
        if path and os.path.isfile(path):
            out.append({"slot": slot, "label": label, "path": path})
        if len(out) >= MAX_LINK_HOPS + 1:
            break
    frame3 = str(scene.get("zero_image") or "")
    if frame3 and os.path.isfile(frame3):
        print("生视频：Frame 3 有图也不用，看到 Frame 2 为止，这一场最多分成三段。")
    return out


def _full_points(bits) -> str:
    return " ".join(f"{i}. {bit}" for i, bit in enumerate(bits[:3], 1) if bit)


def hop_stories(parts, images) -> list:
    """节数和段数一样时，一段演一节。

    对不上的情况生视频会先报错，不会走到这里。下面只是段数和节数不同时的旧对法。
    """
    bits = [" ".join(str(p or "").split()) for p in list(parts or [])[:3]]
    while len(bits) < 3:
        bits.append("")
    ranks = []
    for item in images or []:
        slot = item.get("slot") if isinstance(item, dict) else ""
        if slot in _SLOT_RANK:
            ranks.append(_SLOT_RANK[slot])
    hops = max(0, len(ranks) - 1)
    full = _full_points(bits)
    real = [bit for bit in bits if bit]
    if hops == len(real) and real:
        return real
    # 分几段只看有几张图。故事节数对不上时，每一段都用整段故事。
    if hops >= 1 and full:
        return [full] * hops
    if hops >= 3:
        return real[:3]
    if hops == 2:
        return [real[0] if real else "", full]
    if hops == 1:
        if ranks and ranks[-1] >= 3:
            return [full]
        chosen = [bits[i] for i in range(ranks[0], ranks[-1]) if ranks and i < 3 and bits[i]]
        return [" ".join(chosen)] if chosen else [full]
    return []


def audio_chunks(audio_seconds: float, cap_seconds: float) -> list:
    """把音频按最长一段切开。最后一段可以短于最长。"""
    cap = float(cap_seconds or 0) or 15.08
    audio = max(0.0, float(audio_seconds or 0))
    chunks = []
    start = 0.0
    while audio > 0.05 and start < audio - 0.02:
        end = min(audio, start + cap)
        if end <= start + 0.02:
            break
        chunks.append((start, end))
        start = end
        if len(chunks) > 40:
            break
    return chunks


def plan_talk(audio_seconds: float, image_count: int, cap_seconds: float) -> dict:
    """配说话唱歌：图能盖住音频时按图等分。盖不住时先按最长切段，再用增强尾帧续生。"""
    hops = int(image_count) - 1
    if hops < 1:
        raise ValueError("配说话唱歌至少要有首帧。")
    cap = float(cap_seconds or 0) or 15.08
    audio = max(0.0, float(audio_seconds or 0))
    if audio <= 0.05 or audio <= hops * cap + 0.05:
        plan = plan_link(audio, image_count, cap)
        plan["talk_continue"] = False
        plan["hop_spans"] = []
        plan["continue_spans"] = []
        return plan
    chunks = audio_chunks(audio, cap)
    hop_spans = chunks[:hops]
    continue_spans = chunks[hops:]
    return {
        "hops": hops,
        "share_seconds": cap,
        "gen_seconds": cap,
        "audio_seconds": audio,
        "capped": True,
        "talk_continue": bool(continue_spans),
        "hop_spans": hop_spans,
        "continue_spans": continue_spans,
    }


def plan_link(audio_seconds: float, image_count: int, cap_seconds: float) -> dict:
    """几张图 → 少一段。音频等分。一段超过最长就按最长生成，拼完再伸缩。

    没有音频时每段按最长生成，不伸缩。
    """
    hops = int(image_count) - 1
    if hops < 1:
        raise ValueError("表演故事 · 连接至少要两张图：首帧，再加上 Frame 或尾帧。")
    if hops > MAX_LINK_HOPS:
        hops = MAX_LINK_HOPS
    cap = float(cap_seconds or 0)
    if cap <= 0:
        cap = 15.08
    audio = max(0.0, float(audio_seconds or 0))
    if audio <= 0.05:
        share = cap
        gen = cap
        capped = False
    else:
        share = audio / hops
        gen = min(share, cap)
        capped = share > cap + 0.05
    gen = max(0.5, float(gen))
    return {
        "hops": hops,
        "share_seconds": float(share),
        "gen_seconds": gen,
        "audio_seconds": audio,
        "capped": capped,
    }


def _story_body(base: str, story: str, full: str) -> str:
    """提示词里的整段故事换成这一小段。换不掉就原样留下，调用方另写这一小段。"""
    story = " ".join(str(story or "").split())
    body = base or ""
    if not story:
        return body
    full = " ".join(str(full or "").split())
    if full and full in body:
        return body.replace(full, story, 1)
    mark = "Story content:"
    at = body.find(mark)
    if at < 0:
        return body
    line_end = body.find("\n", at)
    if line_end < 0:
        line_end = len(body)
    written = story if story.endswith((".", "。")) else story + "."
    return body[:at] + mark + " " + written + body[line_end:]


HOP_ARRIVAL = (
    "ARRIVE AT PICTURE 2: the first frame of this segment matches Picture 1. "
    "The last frame of this segment matches Picture 2: the same person, the same place in the frame, "
    "the same pose, the same size, and the same background as Picture 2. "
    "Across the whole shot, the person and the background move continuously from Picture 1 toward Picture 2. "
    "Keep changing through most of the shot. Do not reach Picture 2 early and then hold still. "
    "Do not keep developing away from Picture 2 and then jump to it. "
    "Do not end on a picture that is still the opening still. "
    "The camera stays locked and static. It does not move. "
    "Keep the same shot size as Picture 1 and Picture 2 for the whole segment. "
    "If Picture 1 and Picture 2 show the same framing, that framing stays for every second. "
    "The middle does not become a closer shot. "
    "Do not push in. Do not zoom. Do not turn this into a close-up of the face, the chest, the vest, or a hand. "
    "The person stays the same size in the frame as in those two stills. "
    "KEEP THE PERSON IN FRAME: the person in Picture 1 and Picture 2 stays the subject for the whole segment. "
    "The whole head stays inside the picture for every second: the top of the head, the helmet if there is one, "
    "the forehead, the eyes, the nose, the mouth and the chin. "
    "The face stays visible in every second. "
    "Do not crop the head. Do not cut the picture at the neck, the chin, or the chest. "
    "Do not follow a hand or a gesture and leave the face out of the frame. "
    "The person stays in the important place in the shot. "
    "The person and the background themselves change from Picture 1 into Picture 2. "
    "Start on Picture 1. Leave Picture 1 gradually and develop. "
    "In the last 1 second, every frame moves closer to Picture 2. "
    "In the last 1 second, come back gradually and exactly to Picture 2. "
    "The picture settles gradually and naturally into Picture 2 only in that last second. "
    "Do not arrive at Picture 2 and then stay frozen until the shot ends. "
    "The last frame matches Picture 2 exactly."
)
HOP_NO_TRANSITION = (
    " The dialog chose no transition. Stay in the place shown by Picture 1 and Picture 2. "
    "Do not go indoors, do not go to another room, and do not change to another scene. "
    "No dissolve, no crossfade, no cut, no new angle, no transition."
)
HOP_ONE_TRANSITION = (
    " The dialog allows exactly one transition. "
    "That one transition goes to the scene and the situation that Picture 2 needs. "
    "Do not transition to a place, a room, or a situation that leaves the ending unable to match Picture 2. "
    "After the transition, the picture is already closer to Picture 2. "
    "In the last 1 second, come back gradually and exactly to Picture 2."
)


def hop_arrival(cut: str = "still") -> str:
    """这一段的收尾句。不转场和一次转场，跟对话框的选择走。"""
    import config_prompt

    key = config_prompt.normalize_video_transition(cut)
    tail = HOP_ONE_TRANSITION if key in ("once", "once_time") else HOP_NO_TRANSITION
    return HOP_ARRIVAL + tail


def finish_hop_video(path, images=None, again=None) -> str:
    """生成出来的这一条直接留下。画面再差也不重做。尾帧不再另外停住。"""
    return str(path or "")


def picture_segment_prompt(base: str, index: int, hops: int, start_label: str, end_label: str,
                           seconds: float, lip_sync: bool, cut: str = "still") -> str:
    """配说话唱歌、配背景的一段：只在这两张图之间走完。"""
    arrival = hop_arrival(cut)
    head = (
        f"Segment {int(index)} of {int(hops)}. "
        f"Picture 1 is this segment's opening still ({start_label}). "
        f"Picture 2 is this segment's closing still ({end_label}). "
        f"This shot is about {float(seconds):.2f} seconds. "
        "The picture changes only between these two stills. "
        "If Picture 1 and Picture 2 show almost the same background, that background stays essentially still. "
        "If the two backgrounds differ, the background changes slowly and evenly from Picture 1 to Picture 2. "
        + arrival + " "
        "Do not add anything that is not already in these two stills."
    )
    if lip_sync:
        head += (
            " Mouths follow the given voice for the whole segment. "
            "This segment opens matching Picture 1 and ends matching Picture 2. "
            "Between those stills, the hands may move, the feet may slowly walk or take a few steps, "
            "and the body may move, following the rise and fall of the speech or song. "
            "The face stays visible while the hands move. "
            "The whole head stays inside the picture. "
            "Do not push in to the hand, the chest, or the face. "
            "That movement stays on the way from Picture 1 to Picture 2. "
            "In the last 1 second, the hands, feet, body and pose come back gradually and settle into Picture 2."
        )
    else:
        head += " Mouths stay closed. No lip sync. Action only."
    return head + "\n\n" + (base or "").strip() + "\n\n" + arrival


def hop_timeline(timeline, start: float, end: float, speed: float) -> list:
    """这一段音频里的台词时间，挪到这一段自己的 0 秒，说快了再按倍数缩短。"""
    speed = float(speed or 1) or 1.0
    out = []
    for row in timeline or []:
        try:
            a, b, who = float(row[0]), float(row[1]), row[2]
        except (TypeError, ValueError, IndexError):
            continue
        if b <= start or a >= end:
            continue
        out.append((max(0.0, a - start) / speed, (min(end, b) - start) / speed, who))
    return out


def fit_hop_audio(src: str, start: float, end: float, gen_seconds: float, speed_up: bool, folder: str, tag: str):
    """切出这一段的音频。这一段比生成长度长时：配说话唱歌加快，配背景只取前面一段。

    返回 (音频路径, 加快倍数)。
    """
    from utility.minimax_segments import cut_audio, speed_audio

    os.makedirs(folder, exist_ok=True)
    cut = os.path.join(folder, f"{tag}_cut.wav")
    cut_audio(src, start, end, cut)
    span = max(0.0, float(end) - float(start))
    gen = max(0.5, float(gen_seconds or 0))
    if span <= gen + 0.05:
        return cut, 1.0
    fitted = os.path.join(folder, f"{tag}_fit.wav")
    if speed_up:
        speed_audio(cut, span / gen, fitted)
        return fitted, span / gen
    cut_audio(cut, 0.0, gen, fitted)
    return fitted, 1.0


def segment_prompt(base: str, index: int, hops: int, start_label: str, end_label: str, seconds: float,
                   story: str = "", full_story: str = "", cut: str = "still") -> str:
    """每一段从自己的开头图走到结尾图，并且只演这一小段故事。"""
    arrival = hop_arrival(cut)
    head = (
        f"Segment {int(index)} of {int(hops)}. "
        f"Picture 1 is this segment's opening still ({start_label}). "
        f"Picture 2 is this segment's closing still ({end_label}). "
        f"This shot is about {float(seconds):.2f} seconds. "
        "The picture changes only between these two stills. "
        "If Picture 1 and Picture 2 show almost the same background, that background stays essentially still. "
        "If the two backgrounds differ, only the background changes slowly and evenly from Picture 1 toward Picture 2 across the whole shot. "
        "Land on Picture 2 as the shot ends. "
        + arrival + " "
        "Do not hold a different opening background and jump to Picture 2 in the last seconds. "
        "Do not add anything that is not already in these two stills. "
        "The people are not in slow motion. They act at normal speed or faster, about 1.5 times normal speed, "
        "with rich actions that perform this segment's story. "
        + ("" if cut in ("once", "once_time") else "Do not cut to another shot. Do not switch to another scene. ")
        + "Do not suddenly become any other picture in the middle. "
        "Portraits after Picture 2 name the same people. Do not copy their background."
    )
    text = " ".join(str(story or "").split())
    body = _story_body(base, text, full_story)
    if text and int(hops) > 1:
        import config_prompt

        line = config_prompt.story_part_line({"story_part": int(index), "story_parts": int(hops)})
        if line:
            head += " " + line
        swapped = text in body and (not full_story or " ".join(str(full_story).split()) not in body)
        if not swapped:
            written = text if text.endswith((".", "。")) else text + "."
            head += " Perform only this section of the story, and no other section: " + written
    return head + "\n\n" + (body or "").strip() + "\n\n" + arrival


def join_silent(paths: list) -> str:
    """拼成一条，丢掉每一段自己生成的声音。伸缩和灌回原来的声音交给导入。"""
    import config
    from utility.ffmpeg_processor import FfmpegProcessor, ffmpeg_path

    paths = [p for p in (paths or []) if p and os.path.isfile(str(p))]
    if not paths:
        raise RuntimeError("没有生成出来的视频")
    ff = FfmpegProcessor("story_link", "zh")
    if len(paths) >= 2:
        out = ff.concat_videos(list(paths), False)
        if not out or not os.path.isfile(out):
            raise RuntimeError("几段视频没有拼上")
        return out
    out = config.get_temp_file("story_link", "mp4")
    ff.run_ffmpeg_command([
        ffmpeg_path, "-y", "-i", paths[0],
        "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-pix_fmt", "yuv420p", out,
    ])
    if not os.path.isfile(out) or os.path.getsize(out) <= 0:
        raise RuntimeError("这一段的声音没有去掉")
    return out


def link_parts(prompt, images, extra) -> list:
    """按图把这一场拆成一段一段的提交内容。顺序就是以后拼接的顺序。"""
    extra = extra if isinstance(extra, dict) else {}
    chain = [str(p) for p in (extra.get("story_link_chain") or []) if str(p or "")]
    labels = [str(x) for x in (extra.get("story_link_labels") or [])]
    while len(labels) < len(chain):
        labels.append("")
    if len(chain) < 2:
        raise RuntimeError("表演故事 · 连接至少要两张图。")
    if len(chain) > MAX_LINK_HOPS + 1:
        chain = chain[:MAX_LINK_HOPS + 1]
        labels = labels[:MAX_LINK_HOPS + 1]
    hops = len(chain) - 1
    gen_seconds = float(extra.get("story_link_gen_seconds") or 0)
    portraits = []
    for raw in list(images or [])[2:]:
        path = str(raw or "")
        if path and os.path.isfile(path):
            portraits.append(path)
    portraits = portraits[:7]  # 两张场景图 + 肖像 ≤ 9
    stories = [" ".join(str(s or "").split()) for s in (extra.get("story_link_stories") or [])]
    stories = [s for s in stories if s]
    full_story = " ".join(str(extra.get("story_link_story") or "").split())
    picture = bool(extra.get("picture_hops"))
    cut = str(extra.get("cut") or "still")
    lip_sync = str(extra.get("audio_mode") or "") == "talk"
    audio_src = str(extra.get("scene_audio") or "")
    audio_seconds = float(extra.get("story_link_audio_seconds") or 0)
    share = (audio_seconds / hops) if hops and audio_seconds > 0.05 else 0.0
    hop_spans = list(extra.get("talk_hop_spans") or [])
    speed_up = bool(extra.get("hop_speed_up"))
    hop_dir = str(extra.get("hop_audio_dir") or "")
    if picture and audio_src and os.path.isfile(audio_src) and not hop_dir:
        import config

        hop_dir = os.path.dirname(config.get_temp_file("picture_hop", "wav"))
    if len(stories) not in (0, hops) and not picture:
        print(f"⚠️ 表演故事 · 连接：故事分成了 {len(stories)} 段，视频是 {hops} 段，对不上的段用整段故事")
    parts = []
    for i in range(hops):
        piece = stories[i] if i < len(stories) and len(stories) == hops else ""
        hop_gen = gen_seconds
        if hop_spans and i < len(hop_spans):
            hop_gen = max(0.5, float(hop_spans[i][1]) - float(hop_spans[i][0]))
        hop_extra = {
            "duration": f"{hop_gen:.10g}s",
            "frames": "two",
            "portrait_refs": len(portraits),
            "h3_workflow": extra.get("h3_workflow") or "r2v_fast8",
            "orientation": extra.get("orientation") or "landscape",
            "video_size": extra.get("video_size") or "",
            "video_backend": extra.get("video_backend") or "",
            "speech_speed": 1.0,
            "minimax_server": "",
            "resolution": extra.get("resolution") or "720p",
            "chrome_account": extra.get("chrome_account") or "",
            "no_audio_split": True,
        }
        if picture:
            hop_prompt = picture_segment_prompt(
                prompt, i + 1, hops, labels[i], labels[i + 1], hop_gen, lip_sync, cut)
            if audio_src and os.path.isfile(audio_src) and (share > 0 or hop_spans):
                if hop_spans and i < len(hop_spans):
                    start_at, end_at = float(hop_spans[i][0]), float(hop_spans[i][1])
                else:
                    start_at = share * i
                    end_at = audio_seconds if i == hops - 1 else share * (i + 1)
                hop_audio, hop_speed = fit_hop_audio(
                    audio_src, start_at, end_at, hop_gen, speed_up, hop_dir, f"hop{i + 1}")
                hop_extra["scene_audio"] = hop_audio
                hop_extra["audio_mode"] = extra.get("audio_mode") or ("talk" if lip_sync else "music")
                if extra.get("speaker_timeline"):
                    hop_extra["speaker_timeline"] = hop_timeline(
                        extra.get("speaker_timeline"), start_at, end_at, hop_speed)
        else:
            hop_prompt = segment_prompt(
                prompt, i + 1, hops, labels[i], labels[i + 1], gen_seconds, piece, full_story, cut)
        parts.append({
            "index": i + 1,
            "hops": hops,
            "label": f"{labels[i]} → {labels[i + 1]}",
            "prompt": hop_prompt,
            "images": [chain[i], chain[i + 1], *portraits],
            "extra": hop_extra,
        })
    return parts


def talk_continue_prompt(base: str, index: int, hops: int, seconds: float) -> str:
    """续生的一段：只有首帧，嘴巴跟着这一段的声音。"""
    head = (
        f"Segment {int(index)} of {int(hops)}. "
        f"This shot is about {float(seconds):.2f} seconds. "
        "Picture 1 is the opening still, taken from the last frame of the previous segment. "
        "There is no closing still. Continue from Picture 1. "
        "Mouths follow the given voice for the whole segment. "
        "The face stays visible. The whole head stays inside the picture. "
        "The camera stays locked and static. Do not push in. Do not zoom. "
        "Do not cut to another shot. Do not switch to another scene."
    )
    return head + "\n\n" + (base or "").strip()


def _continue_talk(made, images, extra, generate, status) -> list:
    """配说话唱歌：图盖不住音频时，用上一段增强后的尾帧当首帧，接着生成。"""
    extra = extra if isinstance(extra, dict) else {}
    spans = list(extra.get("talk_continue_spans") or [])
    if not spans or not made:
        return made
    from utility.minimax_segments import last_frame
    from utility.video_segments import enhance_segment_last_frame, video_file_usable

    portraits = []
    for raw in list(images or [])[2:]:
        path = str(raw or "")
        if path and os.path.isfile(path):
            portraits.append(path)
    portraits = portraits[:8]
    audio_src = str(extra.get("scene_audio") or "")
    hop_dir = str(extra.get("hop_audio_dir") or "")
    if audio_src and os.path.isfile(audio_src) and not hop_dir:
        import config

        hop_dir = os.path.dirname(config.get_temp_file("picture_hop", "wav"))
    mode = extra.get("last_frame_enhance") or "seedvr2"
    style = str(extra.get("visual_style") or "")
    total = int(extra.get("talk_total_hops") or (len(made) + len(spans)))
    base_prompt = str(extra.get("talk_base_prompt") or "")
    out = list(made)
    for offset, span in enumerate(spans):
        index = len(made) + offset + 1
        start_at, end_at = float(span[0]), float(span[1])
        seconds = max(0.5, end_at - start_at)
        msg = f"配说话唱歌续生 {index}/{total}：上一段尾帧增强后当首帧"
        print("🎬 " + msg)
        if callable(status):
            try:
                status(msg)
            except Exception:
                pass
        frame_out = os.path.join(hop_dir or os.path.dirname(out[-1]), f"talk_cont_{index}_last.png")
        os.makedirs(os.path.dirname(frame_out) or ".", exist_ok=True)
        raw_frame = last_frame(out[-1], frame_out)
        enhanced, _ok, note = enhance_segment_last_frame(raw_frame, mode=mode, style=style, status=status)
        if not enhanced or not os.path.isfile(str(enhanced)):
            enhanced = raw_frame
        if note:
            print(f"🎬 续生首帧：{note}")
        hop_extra = {
            "duration": f"{seconds:.10g}s",
            "frames": "one",
            "portrait_refs": len(portraits),
            "h3_workflow": extra.get("h3_workflow") or "r2v_fast8",
            "orientation": extra.get("orientation") or "landscape",
            "video_size": extra.get("video_size") or "",
            "video_backend": extra.get("video_backend") or "",
            "speech_speed": 1.0,
            "minimax_server": extra.get("minimax_server") or "",
            "resolution": extra.get("resolution") or "720p",
            "chrome_account": extra.get("chrome_account") or "",
            "no_audio_split": True,
            "audio_mode": "talk",
        }
        if audio_src and os.path.isfile(audio_src):
            hop_audio, hop_speed = fit_hop_audio(
                audio_src, start_at, end_at, seconds, False, hop_dir, f"talk{index}")
            hop_extra["scene_audio"] = hop_audio
            if extra.get("speaker_timeline"):
                hop_extra["speaker_timeline"] = hop_timeline(
                    extra.get("speaker_timeline"), start_at, end_at, hop_speed)
        prompt = talk_continue_prompt(base_prompt, index, total, seconds)
        path = generate(prompt, [enhanced, *portraits], hop_extra, status)
        why = video_file_usable(str(path or ""))
        if why:
            raise RuntimeError(f"第 {index} 段{why}")
        out.append(str(path))
    return out


def run_story_link(prompt, images, extra, generate, status=None) -> str:
    """一台机器按顺序做完每一段，再无声拼起来。"""
    extra = extra if isinstance(extra, dict) else {}
    extra.setdefault("talk_base_prompt", prompt)
    audio_seconds = float(extra.get("story_link_audio_seconds") or 0)
    parts = link_parts(prompt, images, extra)
    made = []
    for part in parts:
        msg = f"表演故事 · 连接 {part['index']}/{part['hops']}：{part['label']}"
        print("🎬 " + msg)
        if callable(status):
            try:
                status(msg)
            except Exception:
                pass
        path = generate(part["prompt"], part["images"], part["extra"], status)
        from utility.video_segments import video_file_usable

        why = video_file_usable(str(path or ""))
        if why:
            raise RuntimeError(f"第 {part['index']} 段{why}")
        path = finish_hop_video(
            path, part.get("images") or [],
            lambda part=part: generate(part["prompt"], part["images"], part["extra"], status),
        )
        made.append(str(path))
    made = _continue_talk(made, images, extra, generate, status)
    joined = join_silent(made)
    if audio_seconds > 0.05:
        print(
            f"🎬 表演故事 · 连接：{len(made)} 段已拼上（没有生成的声音）。"
            f"导入时按这一场音频 {audio_seconds:.2f} 秒伸缩，并灌回原来的声音。"
        )
    else:
        print("🎬 表演故事 · 连接：已拼上。这一场没有音频，不伸缩。")
    return joined


def _brief_error(error) -> str:
    """表上和进度里只留短原因。tela 把整段 GPU 日志塞进异常时，留下 ffmpeg 那一句。"""
    text = " ".join(str(error or "").split())
    mark = "ffmpeg failed"
    if mark in text:
        tail = text[text.rfind(mark):]
        if len(tail) > 80:
            tail = tail[:80] + "…"
        return "tela 运行出错：" + tail
    if len(text) > 120:
        return text[:120] + "…"
    return text or "生成失败"


def _hop_tail(hop) -> str:
    state = hop.get("state")
    if state == "running":
        return str(hop.get("label") or "")
    if state == "done":
        return str(hop.get("path") or hop.get("label") or "")
    if hop.get("error"):
        return _brief_error(hop.get("error"))
    return str(hop.get("label") or "")


class LinkTable:
    """段号表。完成的先后不保证，表上的位置保证最后按 1、2、3 接上。

    一台机器做完就来领下一行还在等的段。一场的每一行都有了视频，才把这一场交出去拼接。
    机器数量不写死：给几台就开几个工人，以后多一台就多一个工人。
    """

    def __init__(self):
        import threading

        self._cv = threading.Condition()
        self.scenes = []
        self._closed = False

    def add_scene(self, key, label, scene, parts) -> None:
        hops = []
        for part in parts or []:
            hops.append({
                "index": int(part["index"]),
                "label": str(part.get("label") or ""),
                "prompt": part.get("prompt") or "",
                "images": list(part.get("images") or []),
                "extra": dict(part.get("extra") or {}),
                "state": "wait",
                "path": "",
                "server": "",
                "error": "",
                "tries": 0,
            })
        if not hops:
            raise RuntimeError(f"{label}：没有可生成的段")
        with self._cv:
            self.scenes.append({
                "key": key, "label": str(label or ""), "scene": scene,
                "hops": hops, "failed": "", "reported": False, "sealed": True,
            })
            self._cv.notify_all()

    def open_scene(self, key, label, scene):
        """先占一行场。段要等有机器空了再一条一条交进来，不能一次把后面的段都排上。"""
        with self._cv:
            owner = {
                "key": key, "label": str(label or ""), "scene": scene,
                "hops": [], "failed": "", "reported": False, "sealed": False,
            }
            self.scenes.append(owner)
            return owner

    def push_hop(self, owner, part) -> bool:
        """交一段。这一场已经失败，或段已经封上，就不再交。"""
        if not isinstance(part, dict):
            return False
        hop = {
            "index": int(part["index"]),
            "label": str(part.get("label") or ""),
            "prompt": part.get("prompt") or "",
            "images": list(part.get("images") or []),
            "extra": dict(part.get("extra") or {}),
            "state": "wait",
            "path": "",
            "server": "",
            "error": "",
            "tries": 0,
        }
        with self._cv:
            if owner.get("failed") or owner.get("sealed"):
                return False
            owner["hops"].append(hop)
            self._cv.notify_all()
            return True

    def seal_scene(self, owner):
        """这一场要交的段都交过了。都做完才通知拼接；还在做的，最后一段完成时再通知。"""
        with self._cv:
            owner["sealed"] = True
            ready = self._ready_locked(owner)
            self._cv.notify_all()
        self._fire(ready)

    def inflight(self) -> int:
        """正在生成和已经交出去还没人领的段。一台机器最多占一段，所以这个数不能超过机器数。"""
        with self._cv:
            return self._inflight_locked()

    def wait_free(self, limit: int, stop=None, timeout=None) -> bool:
        """等到空位：正在做的加上还在等的，少于机器数。两台都占着就停在这里。

        停下来或超时返回 False，调用方不要再提交下一段。
        """
        import time

        limit = max(1, int(limit or 1))
        deadline = None if timeout is None else time.time() + float(timeout)
        with self._cv:
            while self._inflight_locked() >= limit:
                if callable(stop) and stop():
                    return False
                remaining = None if deadline is None else deadline - time.time()
                if remaining is not None and remaining <= 0:
                    return False
                self._cv.wait(0.2 if remaining is None else min(0.2, remaining))
            if callable(stop) and stop():
                return False
            return True

    def close(self) -> None:
        with self._cv:
            self._closed = True
            self._cv.notify_all()

    def text(self) -> str:
        """给窗口和日志看的表：每一段现在在等、在做，还是已经有了视频。"""
        with self._cv:
            lines = ["连接表（按这个顺序拼接，不管哪一段先做完）"]
            for sc in self.scenes:
                for hop in sc["hops"]:
                    where = hop["server"] or "—"
                    if hop["state"] == "done":
                        mark = "完成"
                    elif hop["state"] == "running":
                        mark = "生成中"
                    elif hop["state"] == "failed":
                        mark = "失败"
                    elif hop["state"] == "skipped":
                        mark = "跳过"
                    else:
                        mark = "等待"
                    lines.append(f"{sc['label']} 第{hop['index']}段  {mark}  {where}  {_hop_tail(hop)}")
            return "\n".join(lines)

    def claim(self, server: str):
        """领这一台还没人做的下一段。表已经封上、又没有等待的段，就返回空，工人退出。"""
        with self._cv:
            while True:
                row, owner = self._next_waiting()
                if row is not None:
                    row["state"] = "running"
                    row["server"] = server
                    row["error"] = ""
                    row["extra"]["minimax_server"] = server
                    return row, owner
                if self._closed:
                    return None, None
                self._cv.wait(0.3)

    def finish(self, row, owner, path: str):
        """记上这一段的视频。这一场已经封上、每一段都齐了，才去拼接。"""
        with self._cv:
            row["state"] = "done"
            row["path"] = str(path or "")
            row["error"] = ""
            ready = self._ready_locked(owner)
            self._cv.notify_all()
        self._fire(ready)

    def set_on_ready(self, callback) -> None:
        self._on_ready = callback

    def _fire(self, owner) -> None:
        callback = getattr(self, "_on_ready", None)
        if owner is None or not callable(callback):
            return
        try:
            callback(owner)
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 表演故事 · 连接：这一场交不出去：{exc}")

    def _inflight_locked(self) -> int:
        count = 0
        for owner in self.scenes:
            for hop in owner["hops"]:
                if hop["state"] in ("wait", "running"):
                    count += 1
        return count

    def _ready_locked(self, owner):
        if owner.get("failed") or owner.get("reported") or not owner.get("sealed"):
            return None
        hops = owner.get("hops") or []
        if hops and all(hop["state"] == "done" and hop["path"] for hop in hops):
            owner["reported"] = True
            return owner
        return None

    def fail(self, row, owner, error: str):
        """失败再领一次。再失败就把这一场标成失败，还在等的段不再做。已经导入的别的场不动。"""
        with self._cv:
            if row["tries"] < 1 and not owner["failed"]:
                row["tries"] += 1
                row["state"] = "wait"
                row["server"] = ""
                row["error"] = str(error or "")
                self._cv.notify_all()
                return None
            row["state"] = "failed"
            row["error"] = str(error or "")
            owner["failed"] = row["error"] or "生成失败"
            for hop in owner["hops"]:
                if hop["state"] == "wait":
                    hop["state"] = "skipped"
            self._cv.notify_all()
            if owner["reported"]:
                return None
            owner["reported"] = True
            return owner

    def _next_waiting(self):
        for owner in self.scenes:
            if owner["failed"]:
                continue
            for hop in owner["hops"]:
                if hop["state"] == "wait":
                    return hop, owner
        return None, None


def start_link_workers(table: LinkTable, servers, generate, on_scene, status=None):
    """一台工人守一台机器。做完当前段就立刻领表上下一段。

    on_scene(scene, joined_path, error) 在工人线程里调用。一场的段还没齐就不会叫。
    返回的对象可以 join()，等所有工人退出（表要先 close）。
    """
    import threading

    from utility.video_segments import video_file_usable

    servers = [str(s) for s in (servers or []) if str(s or "")]
    if not servers:
        raise RuntimeError("表演故事 · 连接：没有能用的 MiniMax 机器")

    def _say(msg: str) -> None:
        print("🎬 " + msg)
        if callable(status):
            try:
                status(msg)
            except Exception:
                pass

    def _emit(owner, path: str, error: str) -> None:
        _say(table.text())
        try:
            on_scene(owner["scene"], path, error)
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 表演故事 · 连接：这一场交不出去：{exc}")

    def work(server: str) -> None:
        while True:
            row, owner = table.claim(server)
            if row is None:
                return
            _say(f"{owner['label']} 第{row['index']}段 → {server}（{row['label']}）")
            _say(table.text())
            try:
                path = generate(row["prompt"], row["images"], row["extra"], server, status)
                why = video_file_usable(str(path or ""))
                if why:
                    raise RuntimeError(f"第 {row['index']} 段{why}")
                path = finish_hop_video(
                    path, row.get("images") or [],
                    lambda row=row, server=server: generate(
                        row["prompt"], row["images"], row["extra"], server, status),
                )
                table.finish(row, owner, str(path))
            except Exception as exc:  # noqa: BLE001
                failed = table.fail(row, owner, str(exc))
                _say(f"{owner['label']} 第{row['index']}段失败：{_brief_error(exc)}")
                if failed is not None:
                    _emit(failed, "", failed["failed"] or str(exc))
                else:
                    _say(table.text())
                continue
            _say(table.text())

    def _on_ready(owner) -> None:
        try:
            ordered = [hop["path"] for hop in owner["hops"]]
            joined = join_silent(ordered)
        except Exception as exc:  # noqa: BLE001
            _emit(owner, "", f"拼接失败：{exc}")
            return
        _emit(owner, joined, "")

    table.set_on_ready(_on_ready)

    threads = [threading.Thread(target=work, args=(server,), daemon=True, name=f"story-link-{server}")
               for server in servers]
    for thread in threads:
        thread.start()

    class _Crew:
        def join(self, timeout=None) -> None:
            for thread in threads:
                thread.join(timeout)

    return _Crew()


class ChainTable:
    """分节表。每一行是拆出来的一个新场景。

    完成的先后不保证。谁先做完，谁先把这一场的视频交出去导入。
    一台机器做完就领下一行。某一场失败只停这一行，旁边的场照样做。
    """

    def __init__(self):
        import threading

        self._cv = threading.Condition()
        self.rows = []
        self._closed = False
        self._on_done = None

    def push(self, row) -> bool:
        if not isinstance(row, dict) or row.get("scene") is None:
            return False
        item = {
            "index": 0,
            "label": str(row.get("label") or ""),
            "scene": row.get("scene"),
            "prompt": row.get("prompt") or "",
            "images": list(row.get("images") or []),
            "extra": dict(row.get("extra") or {}),
            "state": "wait",
            "path": "",
            "server": "",
            "error": "",
            "tries": 0,
            "origin": row.get("origin"),
        }
        with self._cv:
            item["index"] = len(self.rows) + 1
            self.rows.append(item)
            self._cv.notify_all()
            return True

    def inflight(self) -> int:
        with self._cv:
            return self._inflight_locked()

    def wait_free(self, limit: int, stop=None, timeout=None) -> bool:
        import time

        limit = max(1, int(limit or 1))
        deadline = None if timeout is None else time.time() + float(timeout)
        with self._cv:
            while self._inflight_locked() >= limit:
                if callable(stop) and stop():
                    return False
                remaining = None if deadline is None else deadline - time.time()
                if remaining is not None and remaining <= 0:
                    return False
                self._cv.wait(0.2 if remaining is None else min(0.2, remaining))
            if callable(stop) and stop():
                return False
            return True

    def close(self) -> None:
        with self._cv:
            self._closed = True
            self._cv.notify_all()

    def text(self) -> str:
        with self._cv:
            lines = ["分节表（每一行是一个新场景，谁先做完谁先导入）"]
            for row in self.rows:
                where = row["server"] or "—"
                state = row["state"]
                mark = {"done": "完成", "running": "生成中", "failed": "失败", "wait": "等待"}.get(state, "等待")
                tail = row["path"] if state == "done" else (_brief_error(row["error"]) if row["error"] and state != "running" else row["label"])
                lines.append(f"第{row['index']}行  {row['label']}  {mark}  {where}  {tail}")
            return "\n".join(lines)

    def claim(self, server: str):
        with self._cv:
            while True:
                row = self._next_waiting()
                if row is not None:
                    row["state"] = "running"
                    row["server"] = server
                    row["error"] = ""
                    row["extra"]["minimax_server"] = server
                    return row
                if self._closed:
                    return None
                self._cv.wait(0.3)

    def finish(self, row, path: str) -> None:
        with self._cv:
            row["state"] = "done"
            row["path"] = str(path or "")
            row["error"] = ""
            self._cv.notify_all()
        self._fire(row, row["path"], "")

    def fail(self, row, error: str) -> bool:
        """失败再领一次。再失败就只标这一行，不挡住别的场。永久失败返回 True。"""
        with self._cv:
            if row["tries"] < 1:
                row["tries"] += 1
                row["state"] = "wait"
                row["server"] = ""
                row["error"] = str(error or "")
                self._cv.notify_all()
                return False
            row["state"] = "failed"
            row["error"] = str(error or "")
            self._cv.notify_all()
        self._fire(row, "", row["error"] or "生成失败")
        return True

    def set_on_done(self, callback) -> None:
        self._on_done = callback

    def _fire(self, row, path: str, error: str) -> None:
        callback = self._on_done
        if not callable(callback):
            return
        try:
            callback(row, path, error)
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 表演故事 · 分节：这一场交不出去：{exc}")

    def _inflight_locked(self) -> int:
        return sum(1 for row in self.rows if row["state"] in ("wait", "running"))

    def _next_waiting(self):
        for row in self.rows:
            if row["state"] == "wait":
                return row
        return None


def start_chain_workers(table: ChainTable, servers, generate, on_row, status=None):
    """一台工人守一台机器。做完当前这场就立刻领表上的下一场。

    on_row(row, path, error) 在工人线程里调用。一场做完就叫，不等其他场。
    """
    import threading

    from utility.video_segments import video_file_usable

    servers = [str(s) for s in (servers or []) if str(s or "")]
    if not servers:
        raise RuntimeError("表演故事 · 分节：没有能用的 MiniMax 机器")

    def _say(msg: str) -> None:
        print("🎬 " + msg)
        if callable(status):
            try:
                status(msg)
            except Exception:
                pass

    def work(server: str) -> None:
        while True:
            row = table.claim(server)
            if row is None:
                return
            _say(f"{row['label']} → {server}")
            _say(table.text())
            try:
                path = generate(row["prompt"], row["images"], row["extra"], server, status)
                why = video_file_usable(str(path or ""))
                if why:
                    raise RuntimeError(why)
                table.finish(row, str(path))
            except Exception as exc:  # noqa: BLE001
                permanent = table.fail(row, str(exc))
                _say(f"{row['label']}失败：{_brief_error(exc)}")
                if not permanent:
                    _say(table.text())
            else:
                _say(table.text())

    table.set_on_done(on_row)
    threads = [threading.Thread(target=work, args=(server,), daemon=True, name=f"story-chain-{server}")
               for server in servers]
    for thread in threads:
        thread.start()

    class _Crew:
        def join(self, timeout=None) -> None:
            for thread in threads:
                thread.join(timeout)

    return _Crew()
