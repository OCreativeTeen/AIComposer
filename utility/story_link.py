"""表演故事 · 连接：按已有的首帧、Frame、尾帧把这一场分成相邻的几段。

有几张图就少一段。音频等分。一段超过这一档最长，就按最长生成。
拼的时候丢掉生成的声音。导入时再按这一场原来的音频把画面伸缩对齐，并灌回原来的声音。
"""

from __future__ import annotations

import os

# 首帧、中间的 Frame（缺的跳过）、尾帧。顺序就是连接顺序。
LINK_SLOTS = (
    ("clip_image", "首帧"),
    ("narration_image", "Frame 1"),
    ("narration_image_last", "Frame 2"),
    ("zero_image", "Frame 3"),
    ("clip_image_last", "尾帧"),
)


def existing_link_images(scene) -> list:
    """这一场真有文件的图，按首帧、Frame 1、Frame 2、Frame 3、尾帧。空的跳过。"""
    out = []
    if not isinstance(scene, dict):
        return out
    for slot, label in LINK_SLOTS:
        path = str(scene.get(slot) or "")
        if path and os.path.isfile(path):
            out.append({"slot": slot, "label": label, "path": path})
    return out


def plan_link(audio_seconds: float, image_count: int, cap_seconds: float) -> dict:
    """几张图 → 少一段。音频等分。一段超过最长就按最长生成，拼完再伸缩。

    没有音频时每段按最长生成，不伸缩。
    """
    hops = int(image_count) - 1
    if hops < 1:
        raise ValueError("表演故事 · 连接至少要两张图：首帧，再加上 Frame 或尾帧。")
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


def segment_prompt(base: str, index: int, hops: int, start_label: str, end_label: str, seconds: float,
                   story: str = "", full_story: str = "") -> str:
    """每一段从自己的开头图走到结尾图，并且只演这一小段故事。"""
    head = (
        f"Segment {int(index)} of {int(hops)}. "
        f"Picture 1 is this segment's opening still ({start_label}). "
        f"Picture 2 is this segment's closing still ({end_label}). "
        f"This shot is about {float(seconds):.2f} seconds. "
        "Move continuously from Picture 1 to Picture 2. Do not cut. "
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
    return head + "\n\n" + (body or "").strip()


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


def run_story_link(prompt, images, extra, generate, status=None) -> str:
    """一段一段交给 MiniMax（首尾两张图加肖像），再无声拼起来。"""
    extra = extra if isinstance(extra, dict) else {}
    chain = [str(p) for p in (extra.get("story_link_chain") or []) if str(p or "")]
    labels = [str(x) for x in (extra.get("story_link_labels") or [])]
    while len(labels) < len(chain):
        labels.append("")
    if len(chain) < 2:
        raise RuntimeError("表演故事 · 连接至少要两张图。")
    hops = len(chain) - 1
    gen_seconds = float(extra.get("story_link_gen_seconds") or 0)
    audio_seconds = float(extra.get("story_link_audio_seconds") or 0)
    portraits = []
    for raw in list(images or [])[2:]:
        path = str(raw or "")
        if path and os.path.isfile(path):
            portraits.append(path)
    portraits = portraits[:7]  # 两张场景图 + 肖像 ≤ 9
    stories = [" ".join(str(s or "").split()) for s in (extra.get("story_link_stories") or [])]
    stories = [s for s in stories if s]
    full_story = " ".join(str(extra.get("story_link_story") or "").split())
    if len(stories) not in (0, hops):
        print(f"⚠️ 表演故事 · 连接：故事分成了 {len(stories)} 段，视频是 {hops} 段，对不上的段用整段故事")
    made = []
    for i in range(hops):
        msg = f"表演故事 · 连接 {i + 1}/{hops}：{labels[i]} → {labels[i + 1]}"
        print("🎬 " + msg)
        if callable(status):
            try:
                status(msg)
            except Exception:
                pass
        _piece = stories[i] if i < len(stories) and len(stories) == hops else ""
        seg_prompt = segment_prompt(
            prompt, i + 1, hops, labels[i], labels[i + 1], gen_seconds, _piece, full_story)
        seg_extra = {
            "duration": f"{gen_seconds:.10g}s",
            "frames": "two",
            "portrait_refs": len(portraits),
            "h3_workflow": extra.get("h3_workflow") or "r2v_fast8",
            "orientation": extra.get("orientation") or "landscape",
            "video_size": extra.get("video_size") or "",
            "video_backend": extra.get("video_backend") or "",
            "speech_speed": 1.0,
            "minimax_server": extra.get("minimax_server") or "",
            "resolution": extra.get("resolution") or "720p",
            "chrome_account": extra.get("chrome_account") or "",
        }
        path = generate(seg_prompt, [chain[i], chain[i + 1], *portraits], seg_extra, status)
        from utility.video_segments import video_file_usable

        why = video_file_usable(str(path or ""))
        if why:
            raise RuntimeError(f"第 {i + 1} 段{why}")
        made.append(str(path))
    joined = join_silent(made)
    if audio_seconds > 0.05:
        print(
            f"🎬 表演故事 · 连接：{hops} 段已拼上（没有生成的声音）。"
            f"导入时按这一场音频 {audio_seconds:.2f} 秒伸缩，并灌回原来的声音。"
        )
    else:
        print("🎬 表演故事 · 连接：已拼上。这一场没有音频，不伸缩。")
    return joined
