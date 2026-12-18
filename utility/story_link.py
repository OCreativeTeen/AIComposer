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
    """故事节数和首帧、Frame、尾帧必须对上。对不上就返回原因，调用方不生成。"""
    from utility.scene_beats import parse_marked_story

    if not isinstance(scene, dict):
        return "没有这一场，没法生视频。"
    parts = parse_marked_story(str(scene.get("story") or ""))
    n = len(parts)
    if n not in (1, 2, 3):
        return "这一场的故事还没有分成一节、两节或三节，没法生视频。"
    need = _NEED_SLOTS[n]
    labels = dict(LINK_SLOTS)
    have = []
    for slot, _label in LINK_SLOTS:
        path = str(scene.get(slot) or "")
        if path and os.path.isfile(path):
            have.append(slot)
    if tuple(have) == need:
        return ""
    missing = [labels[slot] for slot in need if slot not in have]
    extra = [labels[slot] for slot in have if slot not in need]
    bits = []
    if missing:
        bits.append("缺了" + "、".join(missing))
    if extra:
        bits.append("多了" + "、".join(extra))
    want = "、".join(labels[slot] for slot in need)
    return f"故事有 {n} 节，画面要是 {want}。{'，'.join(bits)}。对不上，不生成。"


def existing_link_images(scene) -> list:
    """这一场真有文件的图，按首帧、Frame 1、Frame 2、尾帧。空的跳过。

    Frame 3（zero_image）即使有文件也不算。看到 Frame 2 就停。最多 4 张，也就是最多 3 段。
    """
    out = []
    if not isinstance(scene, dict):
        return out
    for slot, label in LINK_SLOTS:
        path = str(scene.get(slot) or "")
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
    if hops >= 3:
        return real[:3]
    if hops == 2:
        return [real[0] if real else "", full]
    if hops == 1:
        if ranks[-1] >= 3:
            return [full]
        chosen = [bits[i] for i in range(ranks[0], ranks[-1]) if i < 3 and bits[i]]
        return [" ".join(chosen)] if chosen else [full]
    return []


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


def segment_prompt(base: str, index: int, hops: int, start_label: str, end_label: str, seconds: float,
                   story: str = "", full_story: str = "") -> str:
    """每一段从自己的开头图走到结尾图，并且只演这一小段故事。"""
    head = (
        f"Segment {int(index)} of {int(hops)}. "
        f"Picture 1 is this segment's opening still ({start_label}). "
        f"Picture 2 is this segment's closing still ({end_label}). "
        f"This shot is about {float(seconds):.2f} seconds. "
        "The picture changes only between these two stills. "
        "Leave Picture 1 at once and move evenly toward Picture 2 across the whole shot. "
        "By the middle the picture is already partway to Picture 2. "
        "Land on Picture 2 as the shot ends. "
        "Do not hold Picture 1 and jump to Picture 2 in the last seconds. "
        "Do not cut to another shot. Do not switch to another scene. "
        "Do not suddenly become any other picture in the middle. "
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
    if len(stories) not in (0, hops):
        print(f"⚠️ 表演故事 · 连接：故事分成了 {len(stories)} 段，视频是 {hops} 段，对不上的段用整段故事")
    parts = []
    for i in range(hops):
        piece = stories[i] if i < len(stories) and len(stories) == hops else ""
        parts.append({
            "index": i + 1,
            "hops": hops,
            "label": f"{labels[i]} → {labels[i + 1]}",
            "prompt": segment_prompt(
                prompt, i + 1, hops, labels[i], labels[i + 1], gen_seconds, piece, full_story),
            "images": [chain[i], chain[i + 1], *portraits],
            "extra": {
                "duration": f"{gen_seconds:.10g}s",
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
            },
        })
    return parts


def run_story_link(prompt, images, extra, generate, status=None) -> str:
    """一台机器按顺序做完每一段，再无声拼起来。"""
    extra = extra if isinstance(extra, dict) else {}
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
        made.append(str(path))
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
