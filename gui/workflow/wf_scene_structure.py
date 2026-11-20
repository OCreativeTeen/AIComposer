"""SceneStructureMixin: methods moved verbatim from GUI_wf.py:WorkflowGUI."""
from utility import audio_transcriber
import tkinter as tk
import tkinter.ttk as ttk
import tkinter.messagebox as messagebox
import os
import re
import threading
import config_prompt
from project_manager import refresh_scene_media
import project_manager
from utility.file_util import get_file_path, show_auto_close_popup
from utility.speaking_marks import parse_speaking_turns
import utility.llm_api as llm_api
import copy

# 括号里是动作，括号外是说出来的话。过渡场里人物只留动作时，用这个把话说掉。
_ACTION_PAREN_RE = re.compile(r"[（(][^（()）]*[）)]")


def action_only_text(text: str) -> str:
    """只留下括号里的动作。说出来的话丢掉。"""
    return "".join(m.group(0) for m in _ACTION_PAREN_RE.finditer(text or ""))


def build_narrator_transition(actor_text: str, speak_action: str, line: str, where: str, narrator: str):
    """讲员放到第一位。其他人只留括号里的动作，解说由讲员来说。

    场上没有讲员、也没有给出可用的讲员时，返回 None。
    否则返回 (actor, speak_action)。
    """
    rows = [row for row in project_manager.actor_entries(actor_text or "")
            if not project_manager.actor_is_absent(row.get("body") or "")]
    host_i = next((i for i, row in enumerate(rows) if row.get("role") == "host"), None)
    narrator = (narrator or "").strip()
    if narrator.startswith("H "):
        narrator = narrator[2:].strip()
    if host_i is None:
        if project_manager.actor_is_absent(narrator):
            return None
        mapping = {i: i + 1 for i in range(1, len(rows) + 1)}
        rows.insert(0, {"role": "host", "label": "讲员", "body": narrator})
        old_host = None
    elif host_i != 0:
        old_host = host_i + 1
        mapping = {old_host: 1}
        for old in range(1, old_host):
            mapping[old] = old + 1
        for old in range(old_host + 1, len(rows) + 1):
            mapping[old] = old
        rows.insert(0, rows.pop(host_i))
    else:
        mapping = {}
        old_host = 1
    actions = []
    for turn in parse_speaking_turns(speak_action or ""):
        old = int(turn.speaker)
        if old_host is not None and old == old_host:
            continue
        kept = action_only_text(turn.text)
        if not kept:
            continue
        actions.append((mapping.get(old, old) if mapping else old, kept))
    narrator_line = re.sub(r"[<＜]\s*\d+\s*s?\s*[>＞]", "", line or "").strip(" \"'“”")
    parts = []
    if where != "after":
        if narrator_line:
            parts.append(f"<1> {narrator_line}")
        parts.extend(f"<{n}> {text}" for n, text in actions)
    else:
        parts.extend(f"<{n}> {text}" for n, text in actions)
        if narrator_line:
            parts.append(f"<1> {narrator_line}")
    return project_manager.format_actor_entries(rows), "\n".join(parts).strip()


_SPEAKER_MARK_RE = re.compile(r"[<＜]\s*(\d+)\s*(s)?\s*[>＞]")


def _remap_marks_keep_text(text: str, mapping: dict) -> str:
    """只改 <N> / <Ns> 的号码。原来的换行和句子留下。停顿 <0.5> 不动。"""
    if not text or not mapping:
        return text or ""

    def repl(match):
        number = int(match.group(1))
        new = mapping.get(number, number)
        return f"<{new}{'s' if match.group(2) else ''}>"

    return _SPEAKER_MARK_RE.sub(repl, text)


def keep_narrator_first(actor_text: str, speak_action: str, narrator: str):
    """讲员放到第一位。原来的话整句留下，只改 <N>。没有讲员时返回 None。"""
    rows = [row for row in project_manager.actor_entries(actor_text or "")
            if not project_manager.actor_is_absent(row.get("body") or "")]
    host_i = next((i for i, row in enumerate(rows) if row.get("role") == "host"), None)
    narrator = (narrator or "").strip()
    if narrator.startswith("H "):
        narrator = narrator[2:].strip()
    if host_i is None:
        if project_manager.actor_is_absent(narrator):
            return None
        mapping = {i: i + 1 for i in range(1, len(rows) + 1)}
        rows.insert(0, {"role": "host", "label": "讲员", "body": narrator})
    elif host_i != 0:
        old_host = host_i + 1
        mapping = {old_host: 1}
        for old in range(1, old_host):
            mapping[old] = old + 1
        for old in range(old_host + 1, len(rows) + 1):
            mapping[old] = old
        rows.insert(0, rows.pop(host_i))
    else:
        mapping = {}
    speech = _remap_marks_keep_text(speak_action or "", mapping)
    return project_manager.format_actor_entries(rows), speech.strip()


class SceneStructureMixin:
    def _adjacent_story_scenes(self, scene):
        story = self.workflow.scenes_in_story(scene) or []
        if scene in story:
            index = story.index(scene)
            prev_scene = story[index - 1] if index > 0 else None
            next_scene = story[index + 1] if index + 1 < len(story) else None
            return prev_scene, next_scene
        prev_scene = self.workflow.get_previous_scene(self.current_scene_index)
        next_scene = self.workflow.get_next_scene(self.current_scene_index)
        return prev_scene, next_scene

    def _scene_clip_files(self, scene) -> tuple[str, str]:
        video = get_file_path(scene, "clip") if scene else ""
        if not video or not os.path.isfile(video):
            video = ""
        audio = get_file_path(scene, "clip_audio") if scene else ""
        if (not audio or not os.path.isfile(audio)) and video:
            audio = self.workflow.ffmpeg_audio_processor.extract_audio_from_video(video) or ""
        if not video:
            return "", (audio if audio and os.path.isfile(audio) else "")
        if not audio or not os.path.isfile(audio):
            return video, ""
        return video, audio

    def _fit_clip_video(self, path: str) -> str:
        fp = self.workflow.ffmpeg_processor
        try:
            width, height = fp.get_resolution(path)
        except Exception:
            return path
        if width and height and (width != fp.width or height != fp.height):
            fitted = fp.resize_video(path, width=fp.width, height=fp.height)
            if fitted and os.path.isfile(fitted):
                return fitted
        return path

    def _join_clip_files(self, video_a: str, audio_a: str, video_b: str, audio_b: str):
        fp = self.workflow.ffmpeg_processor
        ap = self.workflow.ffmpeg_audio_processor
        video_a = self._fit_clip_video(video_a)
        video_b = self._fit_clip_video(video_b)
        merged_audio = ap.concat_audios([audio_a, audio_b])
        merged_video = fp.concat_videos([video_a, video_b], False)
        if not merged_audio or not merged_video:
            return "", ""
        muxed = fp.add_audio_to_video(merged_video, merged_audio)
        if not muxed or not os.path.isfile(muxed):
            return "", ""
        return muxed, merged_audio

    def _join_neighbor_media(
        self, still_image: str, video_n: str, audio_n: str, video_m: str, audio_m: str, *, front: bool
    ):
        """把挪过来的这一段接到旁边那场。front=True 时挪来的段放在旁边那场前面，否则放后面。

        有 ``still_image`` 时：只把两段声音接长，用旁边那场自己的 clip 图加上接长后的声音重新生成视频，
        不拼接画面（画面拼起来没有意义，原来的画面反正要作废）。没有图时才退回拼接画面。
        返回 ``(视频, 声音)``，失败返回 ``("", "")``。
        """
        if still_image and os.path.isfile(still_image):
            ap = self.workflow.ffmpeg_audio_processor
            pair = [audio_m, audio_n] if front else [audio_n, audio_m]
            joined_a = ap.concat_audios(pair)
            if not joined_a or not os.path.isfile(joined_a):
                return "", ""
            video = self.workflow.ffmpeg_processor.image_audio_to_video(still_image, joined_a, 1)
            if not video or not os.path.isfile(video):
                return "", ""
            return video, joined_a
        if front:
            return self._join_clip_files(video_m, audio_m, video_n, audio_n)
        return self._join_clip_files(video_n, audio_n, video_m, audio_m)

    def _scene_id_of(self, scene) -> int | None:
        try:
            return int(scene.get("id"))
        except (AttributeError, TypeError, ValueError):
            return None

    def _link_back_group(self, *scenes) -> None:
        """一次动作改了几场，就让这几场的备份互相记住，按 ⏱ 时一起恢复。"""
        ids = [self._scene_id_of(s) for s in scenes]
        for scene, own in zip(scenes, ids):
            if not isinstance(scene, dict):
                continue
            others = [i for i in ids if i is not None and i != own]
            if others:
                scene["back_with"] = others
            else:
                scene.pop("back_with", None)

    def _install_clip_files(self, scene, video: str, audio: str, *, keep_images: bool = False) -> None:
        self._backup_clip_to_scene_back(scene)
        refresh_scene_media(scene, "clip", ".mp4", video, True)
        if audio and os.path.isfile(audio):
            refresh_scene_media(scene, "clip_audio", ".wav", audio, True)
        if keep_images:
            # 视频是用这一场自己的 clip 图重新生成的，起始图和结束图都不用换。
            return
        # t342u: 换上视频后起始图 clip_image 一律不动（保留原来的高清图，首帧不用）；只把尾帧写成结束图。
        fp = self.workflow.ffmpeg_processor
        saved = get_file_path(scene, "clip")
        last = fp.extract_frame(saved, False) if saved else None
        if last and os.path.isfile(last):
            refresh_scene_media(scene, "clip_image_last", ".webp", last, True)

    def _shift_clip_to_neighbor(self, where: str, *, media_only: bool = False) -> None:
        scene = self.workflow.get_scene_by_index(self.current_scene_index) if getattr(self, "workflow", None) else None
        plan = self._progress_action_plan()
        if not scene or not plan:
            return
        prev_scene, next_scene = self._adjacent_story_scenes(scene)
        if media_only:
            # 只搬画面和声音，不动讲稿：旁边那场是下一集或上一集的也可以。
            prev_scene = self.workflow.get_previous_scene(self.current_scene_index)
            next_scene = self.workflow.get_next_scene(self.current_scene_index)
        neighbor = prev_scene if where == "head" else next_scene
        if media_only:
            allowed = plan.get("media_prev") if where == "head" else plan.get("media_next")
            cut = float(plan["play"])
        else:
            move = plan["head"] if where == "head" else plan["tail"]
            allowed = bool(move)
            cut = float(move["cut"]) if move else 0.0
        if not allowed or neighbor is None:
            return
        video, audio = self._scene_clip_files(scene)
        other_video, other_audio = self._scene_clip_files(neighbor)
        if not video or not audio:
            messagebox.showinfo("挪动", "这一场没有画面或声音。", parent=self.root)
            return
        # 旁边那场的画面不拼接，只把声音接长，再用它自己的 clip 图加上新声音重新生成视频。
        # 所以旁边那场只要有声音和一张 clip 图就够；没有 clip 图时才退回拼接画面。
        neighbor_image = get_file_path(neighbor, "clip_image")
        use_still = bool(neighbor_image and os.path.isfile(neighbor_image))
        if not other_audio:
            messagebox.showinfo("挪动", "旁边那场没有声音。", parent=self.root)
            return
        if not use_still and not other_video:
            messagebox.showinfo("挪动", "旁边那场没有 clip 图，也没有画面。", parent=self.root)
            return
        sections = plan["sections"]
        self._release_preview_lock()
        try:
            self.root.config(cursor="watch")
            self.root.update_idletasks()
        except tk.TclError:
            pass

        def work() -> None:
            error = ""
            payload = None
            try:
                head_v = self.workflow.ffmpeg_processor.trim_video(video, start_time=0, end_time=cut)
                tail_v = self.workflow.ffmpeg_processor.trim_video(video, start_time=cut)
                head_a, tail_a = self.workflow.ffmpeg_audio_processor.split_audio(audio, cut)
                if not all([head_v, tail_v, head_a, tail_a]) or not all(
                    os.path.isfile(path) for path in (head_v, tail_v, head_a, tail_a)
                ):
                    error = "画面或声音没有切开。"
                elif where == "head":
                    joined_v, joined_a = self._join_neighbor_media(
                        neighbor_image if use_still else "", other_video, other_audio, head_v, head_a, front=False
                    )
                    if not joined_v:
                        error = "没有接到前一场。"
                    else:
                        payload = {"neighbor_v": joined_v, "neighbor_a": joined_a, "keep_v": tail_v, "keep_a": tail_a,
                                   "still": use_still}
                else:
                    joined_v, joined_a = self._join_neighbor_media(
                        neighbor_image if use_still else "", other_video, other_audio, tail_v, tail_a, front=True
                    )
                    if not joined_v:
                        error = "没有接到后一场。"
                    else:
                        payload = {"neighbor_v": joined_v, "neighbor_a": joined_a, "keep_v": head_v, "keep_a": head_a,
                                   "still": use_still}
            except Exception as exc:
                error = str(exc)

            def done() -> None:
                try:
                    self.root.config(cursor="")
                except tk.TclError:
                    pass
                if error or not payload:
                    messagebox.showerror("挪动", error or "没有挪过去。", parent=self.root)
                    return
                self._apply_shifted_media(scene, neighbor, where, cut, sections, payload) if media_only else self._apply_shifted_clip(scene, neighbor, where, cut, sections, payload)

            try:
                self.root.after(0, done)
            except tk.TclError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _apply_shifted_clip(self, scene, neighbor, where: str, cut: float, sections, payload) -> None:
        old_neighbor_len = float(self._clip_duration(neighbor) or 0.0)
        try:
            self._install_clip_files(
                neighbor, payload["neighbor_v"], payload["neighbor_a"], keep_images=bool(payload.get("still"))
            )
            self._install_clip_files(scene, payload["keep_v"], payload["keep_a"])
            self._link_back_group(scene, neighbor)
        except Exception as exc:
            messagebox.showerror("挪动", str(exc), parent=self.root)
            return
        source_len = float(self._speech_span_duration or 0.0)
        moved_len = cut if where == "head" else max(0.0, source_len - cut)
        moved = []
        kept = []
        for section in sections:
            try:
                start = float(section.get("start"))
                end = float(section.get("end"))
            except (TypeError, ValueError):
                continue
            row = dict(section)
            if where == "head":
                if end <= cut + 0.02:
                    moved.append(row)
                else:
                    row["start"] = round(max(0.0, start - cut), 2)
                    row["end"] = round(end - cut, 2)
                    kept.append(row)
            elif start >= cut - 0.02:
                row["start"] = round(max(0.0, start - cut), 2)
                row["end"] = round(max(0.0, end - cut), 2)
                moved.append(row)
            else:
                row["end"] = round(min(end, cut), 2)
                kept.append(row)
        self._write_speaking_sections(scene, kept)
        self._attach_sections_to_neighbor(neighbor, moved, where, old_neighbor_len, moved_len)
        self._preview_playhead = 0.0
        self.video_pause_time = 0.0
        self._speech_sections = kept
        self._speech_span_duration = max(0.0, float(self._speech_span_duration or 0.0) - cut) if where == "head" else cut
        self.workflow.save_scenes_to_json()
        self._put_speaking_text(project_manager.speaking_box_text(scene))
        self.refresh_gui_scenes()
        show_auto_close_popup(
            self.root,
            "挪动",
            "已移到前一场。" if where == "head" else "已移到后一场。",
        )

    def _apply_shifted_media(self, scene, neighbor, where: str, cut: float, sections, payload) -> None:
        """只搬画面和声音。讲稿不动。长短变了以后，这一场和接到的那场都按字数重新标时间。"""
        try:
            self._install_clip_files(
                neighbor, payload["neighbor_v"], payload["neighbor_a"], keep_images=bool(payload.get("still"))
            )
            self._install_clip_files(scene, payload["keep_v"], payload["keep_a"])
            self._link_back_group(scene, neighbor)
        except Exception as exc:
            messagebox.showerror("挪动", str(exc), parent=self.root)
            return
        try:
            self.root.config(cursor="watch")
            self.root.update_idletasks()
        except tk.TclError:
            pass
        self._retimed_speaking_sections(neighbor)
        fresh = self._retimed_speaking_sections(scene)
        try:
            self.root.config(cursor="")
        except tk.TclError:
            pass
        self._preview_playhead = 0.0
        self.video_pause_time = 0.0
        if fresh is not None:
            self._speech_sections = fresh
        self._speech_span_duration = float(self._clip_duration(scene) or 0.0)
        self.workflow.save_scenes_to_json()
        self.refresh_gui_scenes()
        show_auto_close_popup(
            self.root,
            "挪动",
            "前面的画面和声音已接到上一场，时间已重新标好。" if where == "head" else "后面的画面和声音已接到下一场，时间已重新标好。",
        )

    def first_scene(self):
        """第一个场景"""
        if hasattr(self, '_save_timer') and self._save_timer:
            self.root.after_cancel(self._save_timer)
            self._save_timer = None
        self.update_current_scene()
        self.current_scene_index = 0
        self.refresh_gui_scenes()

    def last_scene(self):
        """最后一个场景"""
        if hasattr(self, '_save_timer') and self._save_timer:
            self.root.after_cancel(self._save_timer)
            self._save_timer = None
        self.update_current_scene()
        self.current_scene_index = len(self.workflow.scenes) - 1
        self.refresh_gui_scenes()

    def _episode_spans(self) -> list[tuple[str, int, int]]:
        """按场景顺序排出每一集的起止下标。"""
        spans: list[tuple[str, int, int]] = []
        for i, scene in enumerate(self.workflow.scenes or []):
            if not isinstance(scene, dict):
                continue
            name = self.workflow.scene_group(scene)
            if not spans or spans[-1][0] != name:
                spans.append((name, i, i))
            else:
                start = spans[-1][1]
                spans[-1] = (name, start, i)
        return spans

    def _jump_episode(self, delta: int) -> None:
        spans = self._episode_spans()
        if not spans:
            return
        if hasattr(self, "_save_timer") and self._save_timer:
            self.root.after_cancel(self._save_timer)
            self._save_timer = None
        self.update_current_scene()
        here = 0
        for k, (_name, start, end) in enumerate(spans):
            if start <= self.current_scene_index <= end:
                here = k
                break
        target = here + delta
        if target < 0 or target >= len(spans):
            return
        self.current_scene_index = spans[target][1]
        self.refresh_gui_scenes()

    def _jump_episode_edge(self, which: str) -> None:
        """跳到本集第一场（which="first"）或最后一场（"last"）；已经在那一场就不动。"""
        spans = self._episode_spans()
        if not spans:
            return
        idx = self.current_scene_index
        for _name, start, end in spans:
            if start <= idx <= end:
                target = start if which == "first" else end
                break
        else:
            return
        if target == idx:
            return
        if hasattr(self, "_save_timer") and self._save_timer:
            self.root.after_cancel(self._save_timer)
            self._save_timer = None
        self.update_current_scene()
        self.current_scene_index = target
        self.refresh_gui_scenes()

    def _bind_single_double(self, widget, on_single, on_double, delay_ms: int = 250) -> None:
        """同一个按钮：单击延迟 delay_ms 执行，期间来了双击就取消单击、只做双击。"""
        state = {"after": None, "double": False}

        def cancel():
            if state["after"]:
                try:
                    self.root.after_cancel(state["after"])
                except tk.TclError:
                    pass
                state["after"] = None

        def fire_single():
            state["after"] = None
            on_single()

        def release(event):
            if state["double"]:
                state["double"] = False
                return
            w = event.widget
            # 松开时鼠标不在按钮上就不算点击（同 ttk 按钮的习惯）。
            if not (0 <= event.x < w.winfo_width() and 0 <= event.y < w.winfo_height()):
                return
            cancel()
            state["after"] = self.root.after(delay_ms, fire_single)

        def double(_event):
            cancel()
            state["double"] = True  # 双击后的那次松开不再排单击
            on_double()

        widget.bind("<ButtonRelease-1>", release, add="+")
        widget.bind("<Double-Button-1>", double, add="+")

    def _attach_hover_hint(self, widget, text: str) -> None:
        """鼠标停在控件上时显示一个小提示框。"""
        tip = {"win": None}

        def show(_e=None):
            if tip["win"] is not None:
                return
            win = tk.Toplevel(widget)
            win.wm_overrideredirect(True)
            win.wm_geometry(f"+{widget.winfo_rootx() + 10}+{widget.winfo_rooty() + widget.winfo_height() + 4}")
            tk.Label(win, text=text, justify=tk.LEFT, bg="#ffffe0", relief="solid", bd=1, padx=6, pady=3).pack()
            tip["win"] = win

        def hide(_e=None):
            if tip["win"] is not None:
                try:
                    tip["win"].destroy()
                except tk.TclError:
                    pass
                tip["win"] = None

        widget.bind("<Enter>", show, add="+")
        widget.bind("<Leave>", hide, add="+")
        widget.bind("<ButtonPress-1>", hide, add="+")

    def prev_episode(self):
        """跳到上一集的第一场。"""
        self._jump_episode(-1)

    def next_episode(self):
        """跳到下一集的第一场。"""
        self._jump_episode(1)

    def prev_scene(self):
        """上一个场景"""
        if hasattr(self, '_save_timer') and self._save_timer:
            self.root.after_cancel(self._save_timer)
            self._save_timer = None
        self.update_current_scene()
        self.current_scene_index -= 1
        if self.current_scene_index < 0:
            self.current_scene_index = len(self.workflow.scenes) - 1
        self.refresh_gui_scenes()

    def next_scene(self):
        """下一个场景"""
        if hasattr(self, '_save_timer') and self._save_timer:
            self.root.after_cancel(self._save_timer)
            self._save_timer = None
        self.update_current_scene()
        self.current_scene_index += 1
        if self.current_scene_index >= len(self.workflow.scenes):
            self.current_scene_index = 0
        self.refresh_gui_scenes()

    def _story_neighbor_index(self, delta: int) -> int | None:
        """同一故事里紧挨着的上一场或下一场。跨到别的故事就没有。"""
        scenes = self.workflow.scenes if self.workflow else None
        if not scenes:
            return None
        idx = self.current_scene_index
        other = idx + delta
        if other < 0 or other >= len(scenes):
            return None
        story = self.workflow.scenes_in_story(scenes[idx]) or []
        if scenes[other] not in story:
            return None
        return other

    def _ask_scene_structure(self) -> None:
        picked = self._ask_near_choices(
            self.btn_scene_edit,
            "场景分合",
            [
                ("delete", "删除本场"),
                ("merge_next", "与下一场合并"),
                ("merge_prev", "与上一场合并"),
                ("swap_next", "与下一场交换"),
                ("swap_prev", "与上一场交换"),
            ],
        )
        confirm = {
            "delete": "删除这一场？删掉以后回不来。",
            "merge_next": "把这一场和下一场合成一场？\n合并之后可以按 ⏱ 恢复成两场（只记最近一次合并）。",
            "merge_prev": "把上一场和这一场合成一场？\n合并之后可以按 ⏱ 恢复成两场（只记最近一次合并）。",
            "swap_next": "把这一场和下一场对调？",
            "swap_prev": "把这一场和上一场对调？",
        }.get(picked or "")
        if not confirm:
            return
        if not messagebox.askyesno("场景分合", confirm, parent=self.root):
            return
        if picked == "delete":
            self._delete_current_scene()
        elif picked == "merge_next":
            self._merge_with_neighbor(1)
        elif picked == "merge_prev":
            self._merge_with_neighbor(-1)
        elif picked == "swap_next":
            self._swap_with_neighbor(1)
        elif picked == "swap_prev":
            self._swap_with_neighbor(-1)

    def _delete_current_scene(self) -> None:
        if not self.workflow or not self.workflow.scenes:
            messagebox.showinfo("场景", "没有场景。", parent=self.root)
            return
        self.update_current_scene()
        self._cancel_scene_debounce_timer()
        self.workflow.replace_scene(self.current_scene_index)
        if self.current_scene_index >= len(self.workflow.scenes):
            self.current_scene_index = max(0, len(self.workflow.scenes) - 1)
        self.workflow.save_scenes_to_json()
        self._cancel_scene_debounce_timer()
        self._refresh_gui_scenes_impl()
        show_auto_close_popup(self.root, "场景", "本场已删除。")

    def _merge_with_neighbor(self, delta: int) -> None:
        if not self.workflow or not self.workflow.scenes:
            messagebox.showinfo("场景", "没有场景。", parent=self.root)
            return
        self.update_current_scene()
        other = self._story_neighbor_index(delta)
        if other is None:
            messagebox.showinfo(
                "场景",
                "没有上一场。" if delta < 0 else "没有下一场。",
                parent=self.root,
            )
            return
        self._cancel_scene_debounce_timer()
        current = self.current_scene_index
        if delta < 0:
            merged = self.workflow.merge_scene(other, current)
            if merged:
                self.current_scene_index = other
        else:
            merged = self.workflow.merge_scene(current, other)
        if not merged:
            messagebox.showinfo("场景", "这两场没有合并。", parent=self.root)
            return
        try:
            self.root.config(cursor="watch")
            self.root.update_idletasks()
            self._retime_scene_after_structure(self.workflow.get_scene_by_index(self.current_scene_index))
        finally:
            try:
                self.root.config(cursor="")
            except tk.TclError:
                pass
        self.workflow.save_scenes_to_json()
        self._cancel_scene_debounce_timer()
        self._refresh_gui_scenes_impl()
        show_auto_close_popup(
            self.root,
            "场景",
            "已与上一场合并。" if delta < 0 else "已与下一场合并。",
        )

    def split_scene(self):
        """按预览播放线把当前场景切成前后两场。"""
        self.update_current_scene()
        scene = self.workflow.get_scene_by_index(self.current_scene_index) if self.workflow else None
        if not scene:
            messagebox.showinfo("场景", "没有当前场景。", parent=self.root)
            return
        position = float(getattr(self, "_preview_playhead", 0) or 0)
        if not self.workflow.split_scene_at_position(self.current_scene_index, position):
            messagebox.showinfo("场景", "播放线还在开头或结尾，这一场分不开。", parent=self.root)
            return
        try:
            self.root.config(cursor="watch")
            self.root.update_idletasks()
            for offset in (0, 1):
                self._retime_scene_after_structure(
                    self.workflow.get_scene_by_index(self.current_scene_index + offset)
                )
        finally:
            try:
                self.root.config(cursor="")
            except tk.TclError:
                pass
        self._preview_playhead = 0.0
        self.workflow.save_scenes_to_json()
        self.refresh_gui_scenes()

    def update_add_scene_insert_buttons_state(self):
        """当前有场景时可以打开加过渡。"""
        if not getattr(self, "btn_add_scene", None):
            return
        scene = self.workflow.get_scene_by_index(self.current_scene_index) if self.workflow else None
        self.btn_add_scene.config(state=tk.NORMAL if scene else tk.DISABLED)

    def _insert_image_sides(self, before: bool) -> tuple:
        """前插时前一场是上一场、后一场是当前这场。后插相反。缺一边就不做首尾衔接。"""
        scene = self.workflow.get_scene_by_index(self.current_scene_index)
        other_index = self.current_scene_index - 1 if before else self.current_scene_index + 1
        other = None
        if scene and 0 <= other_index < len(self.workflow.scenes or []):
            other = self.workflow.scenes[other_index]
        if before:
            return other, scene, other is not None
        return scene, other, other is not None

    def _insert_scene_copy(self, before: bool) -> None:
        """把当前场景复制一份，插在它前面或后面，仍在这一集。"""
        self.update_current_scene()
        scene = self.workflow.get_scene_by_index(self.current_scene_index)
        if not scene:
            return
        dup = copy.deepcopy(scene)
        dup["id"] = self.workflow.max_id(scene) + 1
        self.workflow._retarget_actor_versions(dup, scene)
        index = self.current_scene_index if before else self.current_scene_index + 1
        earlier, later, bridge = self._insert_image_sides(before)
        self.workflow.scenes.insert(index, dup)
        self.workflow.copy_inserted_scene_media(dup, scene, earlier=earlier, later=later, bridge=bridge)
        self.workflow.save_scenes_to_json()
        if before:
            self.current_scene_index += 1
        self.refresh_gui_scenes()

    def add_scene_insert(self):
        """在当前这场前面或后面单独加一场过渡。解说不写进当前这场。"""
        self._open_ai_insert_dialog()

    def _open_ai_insert_dialog(self) -> None:
        """加在前面或后面，由讲员说，或由这一场的人物说。"""
        self.update_current_scene()
        scene = self.workflow.get_scene_by_index(self.current_scene_index) if self.workflow else None
        if not isinstance(scene, dict):
            return
        total = len(self.workflow.scenes or [])
        has_prev = self.current_scene_index > 0
        has_next = self.current_scene_index + 1 < total
        place_var = tk.StringVar(value="before" if has_prev or not has_next else "after")
        who_var = tk.StringVar(value="narrator")

        dlg = tk.Toplevel(self.root)
        dlg.title("加过渡")
        dlg.transient(self.root)
        dlg.resizable(False, False)
        dlg.withdraw()
        dlg.grab_set()

        main = ttk.Frame(dlg, padding=12)
        main.pack(fill=tk.BOTH, expand=True)
        actions = ttk.Frame(main)
        actions.pack(side=tk.BOTTOM, fill=tk.X, pady=(10, 0))
        ttk.Label(main, text="加过渡", font=("Arial", 13, "bold")).pack(anchor=tk.W)
        ttk.Label(
            main,
            text="可以另加一场，也可以只把这一场的讲话加厚。另加一场时，画面和片段从当前这场拷贝。文字用本机模型写。",
            wraplength=480,
            justify=tk.LEFT,
        ).pack(anchor=tk.W, pady=(4, 8))

        ttk.Label(main, text="插在").pack(anchor=tk.W)
        ttk.Radiobutton(main, text="另加一场，插在这一场前面", value="before", variable=place_var).pack(anchor=tk.W)
        ttk.Radiobutton(main, text="另加一场，插在这一场后面", value="after", variable=place_var).pack(anchor=tk.W)
        ttk.Radiobutton(main, text="加在这一场，承接上一场", value="here_prev", variable=place_var).pack(anchor=tk.W)
        ttk.Radiobutton(main, text="加在这一场，承接下一场", value="here_next", variable=place_var).pack(anchor=tk.W, pady=(0, 8))
        ttk.Label(main, text="谁来说").pack(anchor=tk.W)
        narrator_btn = ttk.Radiobutton(
            main,
            text="讲员：只有讲员说话。原来的人留着，只留动作",
            value="narrator",
            variable=who_var,
        )
        narrator_btn.pack(anchor=tk.W)
        people_btn = ttk.Radiobutton(
            main,
            text="人物：用这一场的人，写短的过渡画面、讲话和动作",
            value="people",
            variable=who_var,
        )
        people_btn.pack(anchor=tk.W, pady=(0, 8))
        hint = ttk.Label(main, wraplength=480, foreground="#555555", justify=tk.LEFT)
        hint.pack(anchor=tk.W, pady=(0, 8))

        def _sync(*_args) -> None:
            place = place_var.get()
            here = place in ("here_prev", "here_next")
            if here:
                narrator_btn.config(text="讲员：在现有讲话上加讲员的话，原来的话留着")
                people_btn.config(text="人物：用这一场的人再加几句，原来的话留着")
            else:
                narrator_btn.config(text="讲员：只有讲员说话。原来的人留着，只留动作")
                people_btn.config(text="人物：用这一场的人，写短的过渡画面、讲话和动作")
            if place == "before" and not has_prev:
                side = "这是第一场，没有上一场。另加一场，就按这一场写一段引入。"
            elif place == "after" and not has_next:
                side = "这是最后一场，没有下一场。另加一场，就按这一场写一段收束。"
            elif place == "before":
                side = "另加一场，用上一场和这一场来写，插在这一场前面。"
            elif place == "after":
                side = "另加一场，用这一场和下一场来写，插在这一场后面。"
            elif place == "here_prev" and not has_prev:
                side = "不另加一场。这是第一场，没有上一场。在这一场讲话前面加几句引入，画面只略改。"
            elif place == "here_next" and not has_next:
                side = "不另加一场。这是最后一场，没有下一场。在这一场讲话后面加几句收束，画面只略改。"
            elif place == "here_prev":
                side = "不另加一场。用上一场的画面和讲话，在这一场讲话前面加几句，把上一场接过来。画面只略改。"
            else:
                side = "不另加一场。用下一场的画面和讲话，在这一场讲话后面加几句，好过渡到下一场。画面只略改。"
            if who_var.get() == "narrator":
                who = "讲员放在第一位。" if not here else "加上的是讲员的话。"
            else:
                who = "人沿用这一场。" if not here else "加上的话用这一场已有的人。"
            hint.config(text=side + who)

        place_var.trace_add("write", _sync)
        who_var.trace_add("write", _sync)
        _sync()

        def go() -> None:
            place = place_var.get()
            who = who_var.get()
            dlg.destroy()
            if place in ("here_prev", "here_next"):
                self._enrich_current_scene(place == "here_prev", who)
            else:
                self._insert_transition_scene(place == "before", who)

        ttk.Button(actions, text="加过渡", command=go).pack(side=tk.LEFT)
        ttk.Button(actions, text="取消", command=dlg.destroy).pack(side=tk.RIGHT)
        self._place_popup_near(dlg, self.btn_add_scene, below=False)
        dlg.wait_window()

    def _scene_side_block(self, scene, title: str) -> str:
        if not isinstance(scene, dict):
            return f"{title}\n（没有这场）"
        lines = [title]
        visual = str(scene.get("visual") or "").strip()
        speech = str(scene.get("speak_action") or "").strip()
        actor = str(scene.get("actor") or "").strip()
        if visual:
            lines.append(f"画面 visual：\n{visual}")
        if speech:
            lines.append(f"讲话动作 speak_action：\n{speech}")
        if actor:
            lines.append(f"人物 actor：\n{actor}")
        if len(lines) == 1:
            lines.append("（这场没有文字）")
        return "\n".join(lines)

    def _ask_strata_json(self, system: str, user: str) -> dict:
        """纯文字走本机 Strata。失败不打开手动窗口。"""
        api = llm_api.LLMApi(llm_api.STRATA)
        api.manual_fallback = False
        try:
            self.root.config(cursor="watch")
            self.root.update_idletasks()
            parsed = api.generate_json(system, user, expect_list=False)
        except Exception as exc:
            messagebox.showerror("加过渡", f"本机模型没有返回：{exc}", parent=self.root)
            return {}
        finally:
            try:
                self.root.config(cursor="")
            except tk.TclError:
                pass
        if isinstance(parsed, list):
            parsed = parsed[0] if parsed and isinstance(parsed[0], dict) else {}
        if not isinstance(parsed, dict) or not parsed:
            detail = (getattr(api, "last_error", "") or "").strip()
            messagebox.showinfo(
                "加过渡",
                "本机模型这次没有返回可用的文字，没有插入。" + (f"\n{detail}" if detail else ""),
                parent=self.root,
            )
            return {}
        return parsed

    def _insert_transition_scene(self, before: bool, who: str) -> None:
        """在当前这场前面或后面插入一场。画面从当前这场拷贝，文字另写。"""
        self.update_current_scene()
        scene = self.workflow.get_scene_by_index(self.current_scene_index)
        if not isinstance(scene, dict):
            return
        visual = str(scene.get("visual") or "").strip()
        speech = str(scene.get("speak_action") or "").strip()
        if not visual and not speech:
            messagebox.showinfo("加过渡", "这一场没有画面描述，也没有讲话，写不出过渡。", parent=self.root)
            return
        earlier, later, _has_other = self._insert_image_sides(before)
        if who == "narrator":
            fields = self._narrator_transition_fields(scene, earlier, later, before)
        else:
            fields = self._people_transition_fields(scene, earlier, later, before)
        if not fields:
            return
        dup = copy.deepcopy(scene)
        dup["id"] = self.workflow.max_id(scene) + 1
        dup.pop("speaking", None)
        dup.pop("voiceover", None)
        for key, value in fields.items():
            dup[key] = value
        dup["transition"] = {
            "插在": "前面" if before else "后面",
            "谁": "讲员" if who == "narrator" else "人物",
        }
        self.workflow._retarget_actor_versions(dup, scene)
        index = self.current_scene_index if before else self.current_scene_index + 1
        self.workflow.scenes.insert(index, dup)
        self.workflow.copy_inserted_scene_media(dup, scene, earlier=earlier, later=later, bridge=False)
        self.workflow.save_scenes_to_json()
        self.current_scene_index = index
        self.refresh_gui_scenes()
        show_auto_close_popup(
            self.root,
            "加过渡",
            "已在这一场前面加上过渡。" if before else "已在这一场后面加上过渡。",
        )

    def _narrator_transition_fields(self, scene: dict, earlier, later, before: bool):
        """讲员解说。画面不动。人物留着，只留动作。"""
        narrator = (project_manager.project_narrator() or "").strip()
        built = build_narrator_transition(
            scene.get("actor") or "",
            scene.get("speak_action") or "",
            " ",
            "before" if before else "after",
            narrator,
        )
        if built is None:
            messagebox.showinfo("加过渡", "这个项目还没有讲员。请先在上面选定讲员。", parent=self.root)
            return None
        place = "加在前面：从前一场进入这一场" if before else "加在后面：从这一场进入后一场"
        if before:
            left, right = earlier, later
            left_title, right_title = "前一场", "当前这场"
        else:
            left, right = earlier, later
            left_title, right_title = "当前这场", "下一场"
        system = (
            "你是讲员，只写说给观众听的旁白。一句到两句口语，用给出的文字同一种语言。"
            "不要写 <N>，不要写人物标签，不要引号，不要解释。"
            "只返回 JSON：{\"line\": \"解说原文\"}。\n"
            "加在前面：前一场已经结束，现在进入这一场。先交代时节、地点、人们来做什么，把两边接上。"
            "不要把这一场对白里的话抢先说完。没有前一场时，只按这一场做背景介绍。\n"
            "加在后面：这一场的对白已经说完，要过渡到下一场。不要复述刚才的原话，收住这一场，给下一场留一个由头。"
            "没有下一场时，只收住这一场。"
        )
        user = (
            f"位置：{place}。\n\n"
            f"{self._scene_side_block(left, left_title)}\n\n"
            f"{self._scene_side_block(right, right_title)}"
        )
        parsed = self._ask_strata_json(system, user)
        if not parsed:
            return None
        line = str(parsed.get("line") or parsed.get("speaking") or parsed.get("text") or "").strip()
        built = build_narrator_transition(
            scene.get("actor") or "",
            scene.get("speak_action") or "",
            line,
            "before" if before else "after",
            narrator,
        )
        if not built or not built[1].strip():
            messagebox.showinfo("加过渡", "这次没有得到解说原文，没有插入。", parent=self.root)
            return None
        actor, speak = built
        return {"caption": "过渡·讲员", "actor": actor, "speak_action": speak}

    def _people_transition_fields(self, scene: dict, earlier, later, before: bool):
        """人物过渡：短的画面、讲话和动作。人沿用这一场。"""
        place = "加在前面：从前一场进入这一场" if before else "加在后面：从这一场进入后一场"
        actor = str(scene.get("actor") or "").strip()
        system = (
            "写一场很短的人物过渡，插在给出的两场之间。文字用两边原来的语言。\n"
            "起始画面就是「当前这场」的图。visual 写成从这个画面出发的短过程，把两边接上，"
            "不要写成已经走到结尾的样子，也不要写成两张各不相干的静图说明。\n"
            "speak_action 又有讲话又有动作。括号里是动作，括号外才是说出来的话。"
            "<N> 的 N 是「当前这场的人物」里的第 N 位，从 1 数。名单里以 H 开头的讲员如果在第一位，就是 <1>。\n"
            "人只沿用这一场的人，顺序不要改，不要新造两边都没有的人。不要返回 actor。\n"
            "话要短，几句就停。不要把两边已经说过的话再讲一遍，也不要把后面那场的对话提前说完。\n"
            "没有前一场时，只按这一场写一段很短的引入。没有后一场时，只按这一场写一段很短的收束。\n"
            "只输出一个 JSON 对象，字段是 caption、visual、speak_action。不要解释。"
        )
        if before:
            left, right = earlier, scene
            left_title, right_title = "前一场", "当前这场"
        else:
            left, right = scene, later
            left_title, right_title = "当前这场", "下一场"
        user = (
            f"位置：{place}。画面从「当前这场」开始。\n\n"
            f"当前这场的人物（<N> 按这个顺序，不要改）：\n{actor or '（没有人物）'}\n\n"
            f"{self._scene_side_block(left, left_title)}\n\n"
            f"{self._scene_side_block(right, right_title)}"
        )
        parsed = self._ask_strata_json(system, user)
        if not parsed:
            return None
        speech = str(parsed.get("speak_action") or parsed.get("speaking") or "").strip()
        if not speech:
            messagebox.showinfo("加过渡", "这次没有得到过渡讲话，没有插入。", parent=self.root)
            return None
        visual = str(parsed.get("visual") or "").strip()
        caption = str(parsed.get("caption") or "").strip() or "过渡·人物"
        fields = {"caption": caption, "speak_action": speech}
        if visual:
            fields["visual"] = visual
        return fields

    def _enrich_current_scene(self, toward_prev: bool, who: str) -> None:
        """不另加一场。在这一场讲话前面或后面加几句，画面只略改。"""
        self.update_current_scene()
        scene = self.workflow.get_scene_by_index(self.current_scene_index)
        if not isinstance(scene, dict):
            return
        if not str(scene.get("visual") or "").strip() and not str(scene.get("speak_action") or "").strip():
            messagebox.showinfo("加过渡", "这一场没有画面描述，也没有讲话，加不厚。", parent=self.root)
            return
        scenes = self.workflow.scenes or []
        idx = self.current_scene_index
        if toward_prev and idx > 0:
            other = scenes[idx - 1]
        elif (not toward_prev) and idx + 1 < len(scenes):
            other = scenes[idx + 1]
        else:
            other = None
        actor_text = str(scene.get("actor") or "")
        speech_now = str(scene.get("speak_action") or "")
        if who == "narrator":
            kept = keep_narrator_first(actor_text, speech_now, project_manager.project_narrator() or "")
            if kept is None:
                messagebox.showinfo("加过渡", "这个项目还没有讲员。请先在上面选定讲员。", parent=self.root)
                return
            actor_text, speech_now = kept
            fields = self._narrator_enrich_fields(other, toward_prev, actor_text, speech_now, scene.get("visual") or "")
        else:
            fields = self._people_enrich_fields(other, toward_prev, actor_text, speech_now, scene.get("visual") or "")
        if not fields:
            return
        if who == "narrator":
            scene["actor"] = actor_text
        scene["speak_action"] = fields["speak_action"]
        scene.pop("speaking", None)
        if fields.get("visual"):
            scene["visual"] = fields["visual"]
        self.workflow.save_scenes_to_json()
        self.refresh_gui_scenes()
        if toward_prev:
            note = "已在这一场讲话前面加上承接上一场的话。"
        else:
            note = "已在这一场讲话后面加上过渡到下一场的话。"
        show_auto_close_popup(self.root, "加过渡", note)

    def _visual_touch_rule(self, toward_prev: bool) -> str:
        where = "承接上一场：开头更像刚从上一场过来。" if toward_prev else "承接下一场：结尾的姿态和视线更朝向下一场，方便过渡过去。"
        return (
            "visual 是这一场的画面。只在原来的画面上略改，地点、人物、时间不要换，不要重写整场。"
            + where
            + "改动要小。返回完整的 visual，不是只写改了的那一句。原来的画面已经够用时，几乎保持原句也可以。"
        )

    def _narrator_enrich_fields(self, other, toward_prev: bool, actor_text: str, speech_now: str, visual: str):
        """在现有讲话前面或后面加讲员的话。原来的话留下。"""
        place = "加在这一场讲话的最前面，承接上一场" if toward_prev else "加在这一场讲话的最后面，过渡到下一场"
        system = (
            "你是讲员。这一场已经有讲话，那些话一句都不要改、不要删，只新写要加进去的旁白。"
            "一句到两句口语，用给出的文字同一种语言。"
            "不要写 <N>，不要写人物标签，不要引号，不要解释。\n"
            "加在前面：把观众从上一场带进这一场。不要把这一场已经要说的话抢先说完。没有上一场时，只按这一场做一段很短的引入。\n"
            "加在后面：收住这一场，给下一场留一个由头。不要复述刚才的原话，也不要把下一场的对白提前说完。没有下一场时，只收住这一场。\n"
            + self._visual_touch_rule(toward_prev) + "\n"
            "只返回 JSON：{\"line\": \"旁白原文\", \"visual\": \"略改后的完整画面\"}。"
        )
        current = {"visual": visual, "speak_action": speech_now, "actor": actor_text}
        if toward_prev:
            sides = f"{self._scene_side_block(other, '上一场')}\n\n{self._scene_side_block(current, '当前这场')}"
        else:
            sides = f"{self._scene_side_block(current, '当前这场')}\n\n{self._scene_side_block(other, '下一场')}"
        parsed = self._ask_strata_json(system, f"位置：{place}。\n\n{sides}")
        if not parsed:
            return None
        line = str(parsed.get("line") or parsed.get("text") or "").strip()
        line = re.sub(r"[<＜]\s*\d+\s*s?\s*[>＞]", "", line).strip(" \"'“”")
        if not line:
            messagebox.showinfo("加过渡", "这次没有得到要加的旁白，这一场没有改。", parent=self.root)
            return None
        block = f"<1> {line}"
        speak = (block + "\n" + speech_now).strip() if toward_prev and speech_now else (
            (speech_now + "\n" + block).strip() if speech_now else block
        )
        fields = {"speak_action": speak}
        touched = str(parsed.get("visual") or "").strip()
        if touched:
            fields["visual"] = touched
        return fields

    def _people_enrich_fields(self, other, toward_prev: bool, actor_text: str, speech_now: str, visual: str):
        """用这一场已有的人，在现有讲话前面或后面再加几句。"""
        place = "加在这一场讲话的最前面，承接上一场" if toward_prev else "加在这一场讲话的最后面，过渡到下一场"
        system = (
            "这一场的讲话动作太短，要加厚，好承接旁边那场。原来的话一句都不要删、不要改写。"
            "只写要新加的几句，不要把原来的讲话再抄进 added。文字用原来的语言。\n"
            "加在前面：这几句放在这一场讲话的最前面，把上一场接过来。没有上一场时，只按这一场写很短的引入。\n"
            "加在后面：这几句放在这一场讲话的最后面，过渡到下一场。没有下一场时，只收住这一场。\n"
            "括号里是动作，括号外才是说出来的话。"
            "<N> 的 N 是下面人物名单的第 N 位，从 1 数。名单里以 H 开头的讲员如果在第一位，就是 <1>。\n"
            "不要新造名单里没有的人。不要返回 actor。不要把旁边那场已经说过的话再讲一遍，也不要把旁边那场还没说的对白提前说完。\n"
            + self._visual_touch_rule(toward_prev) + "\n"
            "只输出一个 JSON 对象，字段是 added、visual。不要解释。"
        )
        current = {"visual": visual, "speak_action": speech_now, "actor": actor_text}
        if toward_prev:
            sides = f"{self._scene_side_block(other, '上一场')}\n\n{self._scene_side_block(current, '当前这场')}"
        else:
            sides = f"{self._scene_side_block(current, '当前这场')}\n\n{self._scene_side_block(other, '下一场')}"
        user = (
            f"位置：{place}。\n\n"
            f"当前这场的人物（<N> 按这个顺序，不要改）：\n{actor_text or '（没有人物）'}\n\n"
            f"{sides}"
        )
        parsed = self._ask_strata_json(system, user)
        if not parsed:
            return None
        added = str(parsed.get("added") or "").strip()
        whole = str(parsed.get("speak_action") or "").strip()
        if not added and whole and speech_now and speech_now in whole:
            speak = whole
        else:
            added = added or whole
            if not added:
                messagebox.showinfo("加过渡", "这次没有得到要加的讲话，这一场没有改。", parent=self.root)
                return None
            speak = (added + "\n" + speech_now).strip() if toward_prev and speech_now else (
                (speech_now + "\n" + added).strip() if speech_now else added
            )
        fields = {"speak_action": speak}
        touched = str(parsed.get("visual") or "").strip()
        if touched:
            fields["visual"] = touched
        return fields

    def _on_scene_insert_silence_marker(self, event=None):
        """讲话/旁白框按 Insert：弹出静音时长菜单，在光标处插入 <0.5> 等标记。"""
        w = getattr(event, "widget", None)
        if w is None:
            return "break"

        silence_choices = (
            ("<0.5>", "0.5 秒"),
            ("<0.75>", "0.75 秒"),
            ("<1.0>", "1.0 秒"),
            ("<1.25>", "1.25 秒"),
            ("<1.5>", "1.5 秒"),
        )

        def _insert(marker: str):
            w.insert(tk.INSERT, marker)
            w.focus_set()

        menu = tk.Menu(w, tearoff=0)
        for marker, label in silence_choices:
            menu.add_command(label=label, command=lambda m=marker: _insert(m))

        try:
            bbox = w.bbox(tk.INSERT)
            if bbox:
                x, y, _, h = bbox
                menu.tk_popup(int(w.winfo_rootx() + x), int(w.winfo_rooty() + y + h))
            else:
                menu.tk_popup(int(w.winfo_rootx() + 8), int(w.winfo_rooty() + 8))
        finally:
            try:
                menu.grab_release()
            except tk.TclError:
                pass
        return "break"

    def _swap_with_neighbor(self, delta: int) -> None:
        """和上一场或下一场对调位置。两边的内容整场换过去。"""
        if not self.workflow or not self.workflow.scenes:
            messagebox.showinfo("场景分合", "没有场景。", parent=self.root)
            return
        self.update_current_scene()
        other = self.current_scene_index + delta
        if other < 0 or other >= len(self.workflow.scenes):
            messagebox.showinfo(
                "场景分合",
                "没有上一场。" if delta < 0 else "没有下一场。",
                parent=self.root,
            )
            return
        if not self.workflow.swap_scene(self.current_scene_index, other):
            messagebox.showinfo("场景分合", "这两场没有交换。", parent=self.root)
            return
        self.refresh_gui_scenes()
        show_auto_close_popup(
            self.root,
            "场景分合",
            "已与上一场交换。" if delta < 0 else "已与下一场交换。",
        )

    def _apply_scene_import_item(self, scene: dict, raw_item: dict) -> int:
        """将单个 import 元素合并到场景：同名字段覆盖；``speaker`` 映射为 ``actor``。"""
        if not isinstance(scene, dict) or not isinstance(raw_item, dict):
            return 0
        item = copy.deepcopy(raw_item)
        project_manager.normalize_scene_content_item_for_workflow(item)

        applied = 0
        if "speaker" in item:
            sp = item.pop("speaker")
            if sp is not None and (sp != "" or "actor" in scene):
                scene["actor"] = sp
                applied += 1

        for key, val in item.items():
            if key in self._SCENE_IMPORT_SKIP_KEYS:
                continue
            if key in scene or key in self._SCENE_IMPORT_ALWAYS_KEYS:
                scene[key] = val
                applied += 1
        return applied

    def _ask_scene_transform_or_split(self) -> None:
        """一个窗口两部分：上面是场景变换，空一行，下面是场景拆分。点一项就执行。"""
        dlg = tk.Toplevel(self.root)
        dlg.title("变换 / 拆分")
        dlg.transient(self.root)
        dlg.resizable(False, False)
        dlg.withdraw()
        holder = {"value": None}
        frame = ttk.Frame(dlg, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)

        def pick(value: str) -> None:
            holder["value"] = value
            dlg.destroy()

        def text_width(text: str) -> int:
            return sum(2 if ord(ch) > 127 else 1 for ch in text) + 2

        sections = [
            (
                "场景变换",
                "按现在的人物重写说法。结果直接写回这一场的讲话和旁白。",
                [
                    ("t1", "只改这一场的讲话和旁白"),
                    ("t2", "这一场和下一场合成一段"),
                    ("t3", "这一场连后面两场合成一段"),
                ],
            ),
            (
                "场景拆分",
                "文字拆分只改说法，每场复制原来的整段。音频转录按每句的起止，把画面和声音切开。",
                [
                    ("s_content", "按文字内容拆分，媒体照原样复制"),
                    ("s_audio", "音频转录拆分，按语句切开画面和声音"),
                ],
            ),
        ]
        width = max(
            [text_width(label) for _t, _h, items in sections for _v, label in items]
            + [text_width("取消"), 12]
        )
        for i, (head, hint, items) in enumerate(sections):
            if i:
                ttk.Frame(frame, height=14).pack(fill=tk.X)
            ttk.Label(frame, text=head).pack(anchor=tk.W, pady=(0, 4))
            ttk.Label(frame, text=hint, wraplength=360, justify=tk.LEFT).pack(anchor=tk.W, pady=(0, 6))
            for value, label in items:
                ttk.Button(frame, text=label, width=width, command=lambda v=value: pick(v)).pack(
                    fill=tk.X, pady=2
                )
        ttk.Button(frame, text="取消", width=width, command=dlg.destroy).pack(fill=tk.X, pady=(12, 0))
        self._place_popup_near(dlg, self._scene_speech_btn, below=False)
        dlg.grab_set()
        dlg.wait_window()
        picked = holder["value"]
        if picked in ("t1", "t2", "t3"):
            self.apply_scene_speech_transform(int(picked[1]))
        elif picked == "s_content":
            self.split_scene_content_by_llm()
        elif picked == "s_audio":
            self.split_scene_by_transcription()

    def apply_scene_speech_transform(self, span: int = 1) -> None:
        """按当前 actor 重写说法。span 为 2 或 3 时把后面连续几场并进这一场的讲话和旁白。"""
        title = "场景变换" if span <= 1 else f"场景变换{span}"
        if not self.workflow.get_scene_by_index(self.current_scene_index):
            messagebox.showwarning(title, "没有当前场景", parent=self.root)
            return
        scene = self.update_current_scene()
        index = self.current_scene_index
        fetch = 1 if span <= 1 else span
        later = [self.workflow.get_scene_by_index(index + step) for step in range(1, fetch + 1)]
        if span >= 2 and not later[0]:
            messagebox.showwarning(title, "后面没有下一场。", parent=self.root)
            return
        if span >= 3 and not later[1]:
            messagebox.showwarning(title, "后面不够两场。", parent=self.root)
            return
        built = config_prompt.build_scene_speech_transform_prompt(
            scene,
            self.workflow.get_previous_scene(index),
            later[0] if later else None,
            span=1 if span <= 1 else span,
            later=later,
        )
        if not built:
            messagebox.showwarning(
                title,
                "这一场没有可说话的人。不出现的人不算。",
                parent=self.root,
            )
            return
        _label, text = built
        try:
            parsed = self.llm_api_manual.generate_json(text, "按要求重写，只返回 JSON 对象。", expect_list=False)
        except Exception as exc:
            messagebox.showerror(title, f"变换失败: {exc}", parent=self.root)
            return
        if isinstance(parsed, list):
            parsed = parsed[0] if parsed and isinstance(parsed[0], dict) else None
        if not isinstance(parsed, dict):
            messagebox.showinfo(title, "没有拿到可写回的内容，这一场保持原样。", parent=self.root)
            return
        fields = {
            key: parsed[key]
            for key in ("speaking", "voiceover")
            if key in parsed and parsed[key] is not None
        }
        scene = self.workflow.get_scene_by_index(index)
        if not scene or not fields:
            messagebox.showinfo(title, "没有拿到可写回的内容，这一场保持原样。", parent=self.root)
            return
        n = self._apply_scene_import_item(scene, fields)
        if not n:
            messagebox.showinfo(title, "没有拿到可写回的内容，这一场保持原样。", parent=self.root)
            return
        self.workflow.save_scenes_to_json()
        self.refresh_gui_scenes()
        show_auto_close_popup(self.root, title, "已写回这一场的讲话和旁白")

    def split_scene_content_by_llm(self) -> None:
        title = "场景拆分"
        if not self.workflow.get_scene_by_index(self.current_scene_index):
            messagebox.showwarning(title, "没有当前场景", parent=self.root)
            return
        scene = self.update_current_scene()
        index = self.current_scene_index
        cfg = project_manager.PROJECT_CONFIG or {}
        override = cfg.get("channel_prompt") if isinstance(cfg.get("channel_prompt"), dict) else None
        _label, text = config_prompt.build_split_scene_prompt(
            scene,
            self.workflow.channel,
            override,
            self.workflow.get_previous_scene(index),
            self.workflow.get_next_scene(index),
        )
        try:
            raw = llm_api.LLMApi(llm_api.MODEL_MANUAL).generate_json(text, "按要求拆开，只返回 JSON 数组。", expect_list=True)
        except Exception as exc:
            messagebox.showerror(title, f"拆分失败: {exc}", parent=self.root)
            return
        items = [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []
        if len(items) < 2:
            messagebox.showinfo(title, "没有拆成多场，这一场保持原样。", parent=self.root)
            return
        self._replace_scene_with_cloned_splits(items)

    def _replace_scene_with_cloned_splits(self, items: list) -> None:
        """用多场文字替换当前这一场。每场复制原来的整段画面和声音，不按时间切开。"""
        title = "场景拆分"
        scene = self.workflow.get_scene_by_index(self.current_scene_index)
        if not scene or len(items) < 2:
            return
        index = self.current_scene_index
        sources = {
            "clip": get_file_path(scene, "clip"),
            "clip_audio": get_file_path(scene, "clip_audio"),
            "clip_image": get_file_path(scene, "clip_image"),
            "clip_image_last": get_file_path(scene, "clip_image_last"),
        }
        used_ids = {int(s.get("id") or 0) for s in (self.workflow.scenes or []) if isinstance(s, dict)}
        next_id = max(used_ids or {0})
        base_id = int(scene.get("id") or 0)
        new_scenes = []
        for i, item in enumerate(items):
            project_manager.normalize_scene_content_item_for_workflow(item)
            piece = copy.deepcopy(scene)
            if i == 0:
                piece["id"] = base_id
            else:
                next_id += 1
                while next_id in used_ids:
                    next_id += 1
                used_ids.add(next_id)
                piece["id"] = next_id
                for field, src in sources.items():
                    if not src:
                        continue
                    postfix = os.path.splitext(src)[1] or ".mp4"
                    refresh_scene_media(piece, field, postfix, src, True)
            for key in ("speaking", "voiceover", "visual", "actor", "caption"):
                if key in item and item.get(key) is not None:
                    piece[key] = item.get(key)
            for key in ("speaking_start", "speaking_end", "voiceover_start", "voiceover_end", "speaking_timing"):
                piece.pop(key, None)
            piece["clip_status"] = "ORIG"
            new_scenes.append(piece)
        pool = list(self.workflow.scenes or [])
        for piece_i, piece in enumerate(new_scenes):
            if piece_i == 0:
                continue
            from utility.actor_version import retarget_scene_versions
            import config as _cfg

            try:
                avatar_dir = _cfg.get_project_avatar_path(self.workflow.pid)
            except Exception:
                avatar_dir = ""
            retarget_scene_versions(
                pool, piece, copy_from=scene, avatar_dir=avatar_dir,
                style=project_manager.current_visual_style(),
            )
            pool.append(piece)
        self.workflow.replace_scene_with_others(index, new_scenes)
        self.current_scene_index = index
        self.refresh_gui_scenes()
        show_auto_close_popup(self.root, title, f"已拆成 {len(new_scenes)} 场")

    def split_scene_by_transcription(self) -> None:
        """按音频转录的语句起止，把当前这场切开。画面和声音按每句的时间裁开。"""
        title = "音频转录拆分"
        scene = self.workflow.get_scene_by_index(self.current_scene_index)
        if not scene:
            messagebox.showwarning(title, "没有当前场景", parent=self.root)
            return
        self.update_current_scene()
        index = self.current_scene_index
        video = get_file_path(scene, "clip")
        audio = get_file_path(scene, "clip_audio")
        if not video:
            messagebox.showwarning(title, "这一场没有画面，无法按声音切开。", parent=self.root)
            return
        if not audio:
            audio = self.workflow.ffmpeg_audio_processor.extract_audio_from_video(video)
        if not audio or not os.path.isfile(audio):
            messagebox.showwarning(title, "这一场没有声音，无法转录。", parent=self.root)
            return
        scene_min = project_manager.PROJECT_CONFIG.get("scene_min_length", 9) if project_manager.PROJECT_CONFIG else 9
        try:
            scene_min = float(scene_min)
        except (TypeError, ValueError):
            scene_min = 9
        try:
            self.root.config(cursor="watch")
            self.root.update_idletasks()
            transcriber = audio_transcriber.AudioTranscriber(self.workflow.pid, model_size="small", device="cuda")
            segments = transcriber.transcribe_with_whisper(
                audio,
                self.workflow.language,
                False,
                True,
                False,
                scene_min,
                int(scene_min * 1.5),
            )
        except Exception as exc:
            messagebox.showerror(title, f"转录失败: {exc}", parent=self.root)
            return
        finally:
            try:
                self.root.config(cursor="")
            except tk.TclError:
                pass
        if not segments:
            messagebox.showinfo(title, "没有转录出语句，这一场保持原样。", parent=self.root)
            return
        full = float(self.workflow.ffmpeg_audio_processor.get_duration(audio) or 0.0)
        if full > 0:
            segments[-1]["end"] = full
        if len(segments) < 2:
            messagebox.showinfo(title, "没有拆成多场，这一场保持原样。", parent=self.root)
            return
        pieces = self._scenes_from_transcript(scene, segments)
        if len(pieces) < 2:
            messagebox.showinfo(title, "没有拆成多场，这一场保持原样。", parent=self.root)
            return
        # 转录的起止是相对这一场声音的。场景上的 start/end 只记原始媒体的位置：
        # 这一场本来有，就加上它的起点；本来没有（不是从原始媒体来的），就不写。
        base_start = self.workflow._scene_time_seconds(scene.get("start"))
        try:
            self._cut_transcript_scenes(pieces, video, audio)
        except Exception as exc:
            messagebox.showerror(title, f"切开失败: {exc}", parent=self.root)
            return
        for piece in pieces:
            local_start = self.workflow._scene_time_seconds(piece.get("start"))
            local_end = self.workflow._scene_time_seconds(piece.get("end"))
            if base_start is None or local_start is None or local_end is None:
                piece.pop("start", None)
                piece.pop("end", None)
            else:
                piece["start"] = round(base_start + local_start, 2)
                piece["end"] = round(base_start + local_end, 2)
            piece.pop("duration", None)
        pool = list(self.workflow.scenes or [])
        for piece in pieces[1:]:
            from utility.actor_version import retarget_scene_versions
            import config as _cfg

            try:
                avatar_dir = _cfg.get_project_avatar_path(self.workflow.pid)
            except Exception:
                avatar_dir = ""
            retarget_scene_versions(
                pool, piece, copy_from=scene, avatar_dir=avatar_dir,
                style=project_manager.current_visual_style(),
            )
            pool.append(piece)
        self.workflow.replace_scene_with_others(index, pieces)
        for piece in pieces:
            piece["clip_status"] = "ORIG"
        self.workflow.save_scenes_to_json()
        self.current_scene_index = index
        self.refresh_gui_scenes()
        show_auto_close_popup(self.root, title, f"已按语句拆成 {len(pieces)} 场")

    def _scenes_from_transcript(self, scene: dict, segments: list) -> list:
        """按转录段生成场景。有起止的段不继承原来的画面和声音，留给后面按时间切开。"""
        raw_id = int((int(scene.get("id") or 0) / 100) * 100)
        pieces = []
        for item in segments:
            if not isinstance(item, dict):
                continue
            raw_id += 100
            piece = copy.deepcopy(scene)
            piece["name"] = scene.get("name", "story")
            piece["id"] = raw_id
            caption = item.get("caption", "")
            piece["caption"] = caption
            piece["speak_action"] = caption
            piece["voiceover"] = ""
            if "visual" in item and item.get("visual") is not None:
                piece["visual"] = item.get("visual")
            if item.get("speaker") is not None:
                piece["narrator"] = item.get("speaker")
            for key in ("start", "end"):
                if key in item and item.get(key) is not None:
                    piece[key] = item.get(key)
            piece.pop("duration", None)
            if "start" in item and "end" in item:
                piece.pop("narrator_audio", None)
                piece.pop("clip_audio", None)
                piece.pop("clip", None)
            for key in ("speaking_start", "speaking_end", "voiceover_start", "voiceover_end", "speaking_timing"):
                piece.pop(key, None)
            pieces.append(piece)
        return pieces

    def _cut_transcript_scenes(self, pieces: list, video: str, audio: str) -> None:
        """按每场的 start、end 切开源画面和声音，并抽出这一段的首尾图。"""
        fp = self.workflow.ffmpeg_processor
        fa = self.workflow.ffmpeg_audio_processor
        for i, item in enumerate(pieces):
            try:
                start = float(item.get("start") or 0.0)
                end = float(item.get("end") or 0.0)
                duration = end - start
            except (TypeError, ValueError):
                duration = 0.0
                start = 0.0
                end = 0.0
            if duration <= 0:
                print(f"skip scene {i + 1}: duration={duration}")
                continue
            clip_wav = fa.audio_cut_fade(audio, start, duration)
            if clip_wav:
                _old, new_audio = refresh_scene_media(item, "clip_audio", ".wav", clip_wav)
                item["speaker_audio"] = new_audio
            trimmed = fp.trim_video(video, start, end)
            if not trimmed:
                continue
            refresh_scene_media(item, "clip", ".mp4", trimmed)
            first_image = item.get("clip_image")
            if not first_image or not os.path.exists(first_image):
                first_image = self._frame_or_fallback(trimmed, True)
                if first_image:
                    refresh_scene_media(item, "clip_image", ".webp", first_image)
            last_image = self._frame_or_fallback(trimmed, False)
            if last_image:
                refresh_scene_media(item, "clip_image_last", ".webp", last_image, True)
