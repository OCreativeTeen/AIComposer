"""FinalizePublishMixin: methods moved verbatim from GUI_wf.py:WorkflowGUI."""
import tkinter as tk
import tkinter.ttk as ttk
import tkinter.messagebox as messagebox
import os
import sys
import subprocess
import json
import threading
from datetime import datetime
import uuid
import config
import config_prompt
from project_manager import refresh_scene_media, save_project_config
import project_manager
from utility.file_util import get_file_path, make_safe_file_name
from gui.wan_prompt_editor_dialog import show_wan_prompt_editor
from utility.ffmpeg_processor import resolve_watermark_for_project, resolve_headmark_for_project
from gui.downloader import ask_publish_schedule_dialog

TELEGRAM_MISSING_NOTE = "Telegram 未配置:需要在 D:\\AIComposer\\.env 填 TELEGRAM_BOT_TOKEN 和 TELEGRAM_CHAT_IDS（逗号分隔）,重启后可用。"
from gui.publish_metadata_dialog import ask_publish_metadata_then_schedule, scene_content_list_for_publish


class FinalizePublishMixin:
    def log_to_output(self, output_widget, message):
        """向输出控件写入日志信息"""
        if output_widget and hasattr(output_widget, 'insert'):
            timestamp = datetime.now().strftime("%H:%M:%S")
            output_widget.insert(tk.END, f"[{timestamp}] {message}\n")
            output_widget.see(tk.END)
            output_widget.update_idletasks()

    def start_status_update_timer(self):
        """启动状态更新定时器"""
        # 如果已有定时器，先取消
        if self.status_update_timer_id is not None:
            self.root.after_cancel(self.status_update_timer_id)
        
        self.update_status_and_check_completion()
        # 每5秒更新一次状态，并保存定时器ID
        self.status_update_timer_id = self.root.after(5000, self.start_status_update_timer)

    def update_status_and_check_completion(self):
        """更新状态并检查任务完成情况"""
        # 检查是否有新完成的任务
        newly_completed = []
        for task_id, task_info in list(self.tasks.items()):
            if task_info["status"] in ["完成", "失败"] and task_id not in self.last_notified_tasks:
                newly_completed.append((task_id, task_info))
                self.last_notified_tasks.add(task_id)
                
                # 将完成的任务移到完成列表
                self.completed_tasks.append({
                    "id": task_id,
                    "info": task_info.copy(),
                    "completion_time": datetime.now()
                })
        
        # 通知新完成的任务
        for task_id, task_info in newly_completed:
            """通知任务完成"""
            task_type = task_info.get("type", "未知任务")
            task_status = task_info.get("status", "未知状态")
            pid = task_info.get("pid", "")
            
            if task_status == "完成":
                title = "✅ 任务完成"
                message = f"任务类型: {task_type}\n项目ID: {pid}\n状态: 成功完成"
                if "result" in task_info:
                    message += f"\n结果: {task_info['result']}"
            else:
                title = "❌ 任务失败"
                message = f"任务类型: {task_type}\n项目ID: {pid}\n状态: 执行失败"
                if "error" in task_info:
                    message += f"\n错误: {task_info['error']}"
            
            # 显示通知对话框（video_finalize 成功时多一个「播放视频」）
            if task_status == "完成" and task_type == "video_finalize":
                self._show_finalize_done_dialog(title, message, pid)
            else:
                messagebox.showinfo(title, message)



        
        # 检查生成的视频（后台持续检查）
        self.check_generated_videos_background()

    def start_video_check_thread(self):
        if not hasattr(self, 'workflow') or self.workflow is None:
            return  # 未选择项目时（如 YT 管理）工作流为空是正常的，静默跳过

        if self.video_check_running:
            print("⚠️ 后台检查线程已在运行")
            return
        
        self.video_check_running = True
        self.video_check_stop_event.clear()
        
        def video_check_loop():
            """单例后台线程的主循环"""
            print("🚀 启动后台视频检查线程")
            
            while not self.video_check_stop_event.is_set():
                try:
                    self._perform_video_check()
                except Exception as e:
                    print(f"❌ 后台检查线程出错: {str(e)}")
                # 出错后等待5秒再继续
                self.video_check_stop_event.wait(5)
            
            print("🛑 后台视频检查线程已停止")
            self.video_check_running = False
        
        # 创建并启动daemon线程
        self.video_check_thread = threading.Thread(target=video_check_loop, daemon=True)
        self.video_check_thread.start()

    def stop_video_check_thread(self):
        """停止后台视频检查线程"""
        if self.video_check_running:
            print("🛑 正在停止后台视频检查线程...")
            self.video_check_stop_event.set()
            if self.video_check_thread:
                self.video_check_thread.join(timeout=2)

    def _perform_video_check(self):
        """执行视频检查任务（由单例线程调用）"""
        #animate_gen_list = []
        #for scene_index, scene in enumerate(self.workflow.scenes):
        #    #clip_animation = scene.get("clip_animation", "")
        #    #if clip_animation in config_prompt.ANIMATE_SOURCE and clip_animation != "":
        #    scene_name = build_scene_media_prefix(self.workflow.pid, str(scene["id"]), "clip", "", False)
        #    animate_gen_list.append((scene_name, "clip", scene))
        #    #narration_animation = scene.get("narration_animation", "")
        #    #if narration_animation in config_prompt.ANIMATE_SOURCE and narration_animation != "":
        #    scene_name = build_scene_media_prefix(self.workflow.pid, str(scene["id"]), "narration", "", False)
        #    animate_gen_list.append((scene_name, "narration", scene))

        #if animate_gen_list == []:
        #    return
        
        try:
            # 1. 检查 X:\output 中新生成的原始视频（监控逻辑）
            # 输出目录见 config.WAN_OUTPUT_DIRS（.env 可改，默认 X:\\output;W:\\wan_video\\output_mp4）
            # clip_p202512231259_10005_S2V__00003-audio.mp4 / clip_p20251208_10708_ENH_13231028_0_.mp4 ~~~ enhance
            for _out_dir in config.WAN_OUTPUT_DIRS:
                self.media_scanner.scanning(_out_dir)
            #self.media_scanner.scanning("Z:\\wan_video\\output_mp4")                     # clip_p202512231259_10005_INT_25115141_30__00001.mp4  ~~~ interpolate

            self.workflow.save_scenes_to_json()

        except Exception as e:
            # 忽略单个场景的错误，继续检查其他场景
            print(f"❌ 后台检查线程出错: {str(e)}")
            pass

    def check_generated_videos_background(self):
        """定时器调用此方法，但不再创建新线程（单例线程已在运行）"""
        if not hasattr(self, 'workflow') or self.workflow is None:
            return  # 未选择项目时（如 YT 管理）静默跳过
        # 检查单例线程是否还在运行，如果没有则重启
        if not self.video_check_running or not self.video_check_thread or not self.video_check_thread.is_alive():
            print("⚠️ 检测到后台线程未运行，正在重启...")
            self.start_video_check_thread()

    def enhance_clip(self, track:str):
        """已停用。界面上的「增主轨」已去掉。sd_processor.enhance_clip 还留着。"""
        scene = self.workflow.get_scene_by_index(self.current_scene_index)
        self.workflow.sd_processor.enhance_clip(self.get_pid(), scene, track, "30")
        self.refresh_gui_scenes()


    def _published_youtube_id(self) -> str:
        """当前项目已发布的 YouTube video id（配置或列表行）。"""
        pc = project_manager.PROJECT_CONFIG or {}
        vid = str(pc.get("published_youtube_video_id") or "").strip()
        if vid:
            return vid
        try:
            row = project_manager.load_video_detail_row_for_config(pc) or {}
        except Exception:  # noqa: BLE001
            row = {}
        from utility.telegram_youtube_relay import ID_KEY, URL_KEY
        from gui.dl.youtube_dl import youtube_video_id_from_url

        vid = str(row.get(ID_KEY) or "").strip()
        if vid:
            return vid
        return youtube_video_id_from_url(str(row.get(URL_KEY) or ""))

    def _youtube_client_for_channel(self):
        from gui.dl.youtube_dl import youtube_from_saved_token

        ch = getattr(getattr(self, "workflow", None), "channel", None) or (
            (project_manager.PROJECT_CONFIG or {}).get("channel") or ""
        )
        yt = youtube_from_saved_token(str(ch or ""))
        if yt is None:
            raise RuntimeError(
                f"没有频道「{ch}」的 YouTube 登录 token（token_{ch}.json）。\n"
                "请先成功「发布 YouTube」一次以完成授权。"
            )
        return yt, str(ch or "")

    def _clear_published_youtube_fields(self, *, video_id: str = "") -> None:
        """删掉旧视频后清掉配置 / 列表里的 published_youtube_*。"""
        from utility.telegram_youtube_relay import AT_KEY, DESC_KEY, ID_KEY, TITLE_KEY, URL_KEY

        pc = project_manager.PROJECT_CONFIG
        if isinstance(pc, dict):
            for k in (
                "published_youtube_video_id",
                "youtube_scheduled_publish_at",
                URL_KEY, ID_KEY, TITLE_KEY, DESC_KEY, AT_KEY,
            ):
                pc.pop(k, None)
            try:
                save_project_config()
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ 清 published_youtube 配置失败：{exc}")
            blanks = {URL_KEY: "", ID_KEY: "", TITLE_KEY: "", DESC_KEY: "", AT_KEY: ""}
            try:
                project_manager.save_list_row_fields_for_config(pc, blanks)
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ 清列表 published_youtube 失败：{exc}")
        if video_id:
            print(f"已清除旧视频记录：{video_id}")

    def _adjust_youtube_publish(self, video_id: str) -> None:
        """t236u: 已发布过 → 只改 unlisted ↔ 定时公开，不重新上传。"""
        from gui.dl.youtube_dl import get_video_status, set_video_privacy

        try:
            yt, _ch = self._youtube_client_for_channel()
            snap = get_video_status(yt, video_id)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("调整发布状态", str(exc), parent=self.root)
            return
        cur = snap.get("privacyStatus") or "?"
        when = snap.get("publishAt") or ""
        hint = f"当前：{cur}" + (f" · 定时 {when}" if when else "")
        choice = ask_publish_schedule_dialog(
            self.root,
            mp4_path_hint=f"已有视频 {video_id}\n{hint}",
            dialog_title="调整 YouTube 发布状态",
        )
        if choice is None:
            return
        mode, publish_at = choice
        try:
            if mode == "scheduled" and publish_at is not None:
                set_video_privacy(yt, video_id, "private", publish_at=publish_at)
                pc = project_manager.PROJECT_CONFIG
                if isinstance(pc, dict):
                    try:
                        pc["youtube_scheduled_publish_at"] = publish_at.isoformat()
                    except Exception:
                        pc["youtube_scheduled_publish_at"] = str(publish_at)
                    save_project_config()
                messagebox.showinfo(
                    "调整发布状态",
                    f"已改为定时公开。\n到点后由 YouTube 自动公开。\n\nhttps://www.youtube.com/watch?v={video_id}",
                    parent=self.root,
                )
            else:
                set_video_privacy(yt, video_id, "unlisted")
                pc = project_manager.PROJECT_CONFIG
                if isinstance(pc, dict):
                    pc.pop("youtube_scheduled_publish_at", None)
                    save_project_config()
                messagebox.showinfo(
                    "调整发布状态",
                    f"已改为不公开列出（unlisted）。\n\nhttps://www.youtube.com/watch?v={video_id}",
                    parent=self.root,
                )
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("调整发布状态", str(exc), parent=self.root)

    def _remember_previous_youtube(self, old_id: str, *, new_id: str = "") -> list:
        """t492u: 「重新发布（保留旧视频）」上传成功后，把旧 id 追加到 previous_youtube_ids（不丢）。

        配置里另记 previous_youtube_videos 明细（id / url / title / at / scheduled / replaced_at /
        replaced_by）；列表行也写一份 previous_youtube_ids。返回新的 id 列表。"""
        from utility.telegram_youtube_relay import AT_KEY, ID_KEY, TITLE_KEY, URL_KEY

        old = str(old_id or "").strip()
        new = str(new_id or "").strip()
        pc = project_manager.PROJECT_CONFIG
        if not old or not isinstance(pc, dict):
            return []
        hist = pc.get("previous_youtube_ids")
        hist = [str(x).strip() for x in hist if str(x).strip()] if isinstance(hist, list) else []
        if old == new:
            return hist
        try:
            row = project_manager.load_video_detail_row_for_config(pc) or {}
        except Exception:  # noqa: BLE001
            row = {}
        if isinstance(row.get("previous_youtube_ids"), list):
            for x in row["previous_youtube_ids"]:
                x = str(x).strip()
                if x and x not in hist:
                    hist.append(x)
        if old not in hist:
            hist.append(old)
        pc["previous_youtube_ids"] = hist
        details = pc.get("previous_youtube_videos")
        details = [d for d in details if isinstance(d, dict)] if isinstance(details, list) else []
        if not any(str(d.get("id") or "") == old for d in details):
            same = str(row.get(ID_KEY) or "").strip() == old
            details.append({
                "id": old,
                "url": (str(row.get(URL_KEY) or "") if same else "")
                or f"https://www.youtube.com/watch?v={old}",
                "title": str(row.get(TITLE_KEY) or "") if same else "",
                "at": str(row.get(AT_KEY) or "") if same else "",
                "scheduled_publish_at": str(pc.get("youtube_scheduled_publish_at") or ""),
                "replaced_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "replaced_by": new,
            })
        pc["previous_youtube_videos"] = details
        try:
            save_project_config()
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ previous_youtube_ids 没有存进项目配置：{exc}")
        try:
            project_manager.save_list_row_fields_for_config(pc, {"previous_youtube_ids": list(hist)})
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ previous_youtube_ids 没有写回列表：{exc}")
        print(f"已保留旧视频记录：{old} → previous_youtube_ids（新视频 {new or '?'}）")
        return hist

    def _delete_published_youtube(self, video_id: str) -> bool:
        """t236u: 删除旧 YouTube 视频并清记录。成功 True。"""
        from gui.dl.youtube_dl import delete_youtube_video

        try:
            yt, _ch = self._youtube_client_for_channel()
            delete_youtube_video(yt, video_id)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("重新发布", f"删除旧视频失败：\n{exc}", parent=self.root)
            return False
        self._clear_published_youtube_fields(video_id=video_id)
        return True

    def publish_video(self, send_telegram: bool = False):
        """t99u: 只发 YouTube,上传后立即 unlisted(不排期);send_telegram 已废弃,Telegram 请用 publish_telegram。
        t236u: 若已发布过，可选「调整排期/隐私」或「删旧后重新上传」。
        t492u: 也可「重新发布（保留旧视频）」：不删旧视频，传成新视频，旧 id 记进 previous_youtube_ids。"""
        if getattr(self, "_publish_upload_running", False):
            win = getattr(self, "_publish_progress_win", None)
            try:
                if win is not None and win.winfo_exists():
                    win.lift()
            except tk.TclError:
                pass
            messagebox.showinfo("视频发布", "上一次上传还没结束，请等它完成或先取消。", parent=self.root)
            return
        # t236u: 已有 YouTube 成片 → 调整排期/隐私，或删掉重传
        _existing = self._published_youtube_id()
        _keep_old_id = ""  # t492u: 保留旧视频重新发布时的旧 id
        if _existing:
            from gui.choice_dialog import askchoice

            picked = askchoice(
                "已发布过 YouTube",
                [
                    ("adjust", "调整排期 / 切换「不公开列出」与「定时公开」"),
                    ("republish", "重新发布（删除旧视频后重新上传）"),
                    ("republish_keep", "重新发布（保留旧视频）"),
                ],
                parent=self.root,
            )
            if not picked:
                return
            _action = picked[1]
            if _action == "adjust":
                self._adjust_youtube_publish(_existing)
                return
            elif _action == "republish_keep":
                if not messagebox.askyesno(
                    "重新发布（保留旧视频）",
                    f"YouTube 上的旧视频会保留，不删除：\n{_existing}\n\n"
                    "成片将作为一个新视频再上传一次（多用一次上传配额）。\n"
                    "新视频会成为本项目当前的 YouTube 记录，旧 id 记进 previous_youtube_ids。确定吗？",
                    parent=self.root,
                    default=messagebox.NO,
                ):
                    return
                _keep_old_id = _existing
            elif _action == "republish":
                if not messagebox.askyesno(
                    "重新发布",
                    f"将删除 YouTube 上的旧视频：\n{_existing}\n\n然后重新上传成片。确定吗？",
                    parent=self.root,
                    default=messagebox.NO,
                ):
                    return
                if not self._delete_published_youtube(_existing):
                    return
            else:
                return
        lang = getattr(self.workflow, "language", None) or "zh"
        pc = project_manager.PROJECT_CONFIG or {}
        scenes = getattr(self.workflow, "scenes", None) or []

        gui_title = ""
        if hasattr(self, "video_title"):
            gui_title = (self.video_title.get() or "").strip()
        wf_title = (getattr(self.workflow, "title", None) or "").strip()
        ch_name = config.get_channel_config(self.workflow.channel)["channel_name"]
        default_title = ch_name + "：" + (gui_title or wf_title)

        # t110u: 发布标题默认 = 项目名;同时让 LLM 出 3 个建议,有一次机会选/改。
        # 选了新名只记为 publish_title(不改项目名 / PID);取消或不改就用项目名。
        project_name = (pc.get("video_title") or gui_title or wf_title or "").strip()
        chosen_title = [project_name]
        try:
            from gui.project_title_suggest import ask_project_title

            _tdlg = ask_project_title(
                self.root,
                current=project_name,
                scenes=[x for x in scenes if isinstance(x, dict)],
                on_chosen=lambda name: chosen_title.__setitem__(0, name),
                title="发布标题建议",
            )
            try:
                _tdlg.grab_set()
            except tk.TclError:
                pass
            self.root.wait_window(_tdlg)
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 发布标题建议没有打开：{exc}")
        publish_title = (chosen_title[0] or project_name).strip()
        if publish_title != (pc.get("publish_title") or project_name).strip():
            pc["publish_title"] = publish_title
            try:
                ok_pt, _lp, err_pt = project_manager.save_list_row_fields_for_config(
                    pc, {"publish_title": publish_title}
                )
                if not ok_pt:
                    print(f"⚠️ 发布标题没有写回列表：{err_pt}")
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ 发布标题没有写回列表：{exc}")

        list_row = project_manager.load_video_detail_row_for_config(pc) or {}
        item_summary = (list_row.get("summary") or pc.get("summary") or "")
        analyzed = pc.get("analyzed_content") or list_row.get("analyzed_content") or ""
        review_script = config.read_transcript_text_from_video_detail(list_row)

        def _save_regenerated_summary(text: str) -> None:
            """重新生成的 summary 写回主题分表里本项目那一行（外层 summary），内存里的配置和行一起改。"""
            ok, list_path, err = project_manager.save_list_row_summary_for_config(pc, text)
            if isinstance(list_row, dict):
                list_row["summary"] = text
            if ok:
                print(f"✅ summary 已写回列表：{list_path}")
            else:
                raise RuntimeError(f"{err}（{list_path or '没有主题分表'}）")

        flow = ask_publish_metadata_then_schedule(
            self.root,
            language=lang,
            default_title=default_title,
            scene_content_list=scene_content_list_for_publish(
                language=lang,
                project_config=pc,
                workflow_scenes=scenes,
            ),
            analyzed_content=analyzed if isinstance(analyzed, str) else str(analyzed or ""),
            review_script_text=review_script,
            summary_text=item_summary if isinstance(item_summary, str) else str(item_summary or ""),
            poem_text=(
                (pc.get("poem") or "").strip()
                or (
                    (project_manager.load_video_detail_row_for_config(pc) or {}).get(
                        "poem"
                    )
                    or ""
                ).strip()
            ),
            video_detail=list_row or None,
            on_summary_regenerated=_save_regenerated_summary,
            generate_text_fn=self.llm_api_local.generate_text,
            # t99u: 不再排期,上传后立即 unlisted;排期到 YouTube Studio 自己调
            schedule_dialog_fn=lambda *_a, **_k: ("unlisted", None),
            caption_scenes=scenes,
            metadata_dialog_title="上传视频 — 标题与描述",
            preferred_title=publish_title,
        )
        if flow is None:
            return
        conv = config.chinese_convert(flow["title"].replace("\n", " "), lang)
        title_slug = make_safe_file_name(conv.replace("\n", " "), title_length=180)
        mode = flow["mode"]
        publish_at = flow["publish_at"]
        workflow = self.workflow
        pid = getattr(workflow, "pid", "")

        def _work(progress_cb, cancel_event):
            return workflow.upload_video_file(
                title_slug,
                publish_at=publish_at,
                description=flow["description"],
                progress_cb=progress_cb,
                cancel_event=cancel_event,
            )

        def _done(up):
            if getattr(self, "workflow", None) is not workflow:
                messagebox.showwarning(
                    "视频发布",
                    f"上传已完成（YouTube id: {up.get('video_id')}），但现在打开的已不是项目 {pid}，"
                    "这个 id 没有写进项目配置，也没有发 Telegram。",
                    parent=self.root,
                )
                return
            if _keep_old_id:
                self._remember_previous_youtube(_keep_old_id, new_id=str(up.get("video_id") or ""))
            tg_lines = workflow.finish_video_upload(
                up, publish_at=None, telegram_title=conv, send_telegram=False
            )
            self._show_publish_result(mode, tg_lines)

        self._run_upload_with_progress(_work, _done, title=conv)

    def publish_telegram(self):
        """t99u: 只发 Telegram:从列表里记录的 YouTube 链接下载小 mp4,再发视频 + 说明。"""
        from utility.telegram_notify import telegram_publish_enabled
        from utility.telegram_youtube_relay import published_youtube_url, send_published_youtube_to_telegram

        if getattr(self, "_publish_tg_running", False):
            messagebox.showinfo("发布 Telegram", "正在发送,请稍候。", parent=self.root)
            return
        if not telegram_publish_enabled():
            messagebox.showerror("发布 Telegram", TELEGRAM_MISSING_NOTE, parent=self.root)
            return
        row = project_manager.load_video_detail_row_for_config(project_manager.PROJECT_CONFIG or {}) or {}
        url = published_youtube_url(row)
        if not url:
            messagebox.showerror("发布 Telegram", "这一项还没有 YouTube 链接,请先「发布 YouTube」。", parent=self.root)
            return
        win = tk.Toplevel(self.root)
        win.title("发布 Telegram")
        win.transient(self.root)
        var = tk.StringVar(value=f"从 YouTube 下载:{url}")
        ttk.Label(win, textvariable=var, wraplength=480, justify=tk.LEFT, padding=12).pack(fill=tk.BOTH)
        self._publish_tg_running = True

        def ui(fn):
            try:
                self.root.after(0, fn)
            except Exception:  # noqa: BLE001
                pass

        def _done(lines, err):
            self._publish_tg_running = False
            try:
                win.destroy()
            except tk.TclError:
                pass
            if err:
                messagebox.showerror("发布 Telegram", err, parent=self.root)
            else:
                messagebox.showinfo("发布 Telegram", url + "\n\n" + "\n".join(lines or ["(无结果)"]), parent=self.root)

        def _run():
            try:
                _ch = getattr(getattr(self, "workflow", None), "channel", None) or (
                    (project_manager.PROJECT_CONFIG or {}).get("channel") or ""
                )
                lines = send_published_youtube_to_telegram(
                    row, status=lambda m: ui(lambda: var.set(m)), channel_id=str(_ch or ""),
                )
                ui(lambda: _done(lines, ""))
            except Exception as exc:  # noqa: BLE001
                msg = str(exc)
                ui(lambda: _done(None, msg))

        threading.Thread(target=_run, daemon=True, name="telegram-publish").start()

    def _show_publish_result(self, mode, tg_lines) -> None:
        tg_block = ""
        if tg_lines:
            tg_block = "\n\n--- Telegram ---\n" + "\n".join(tg_lines)
        if mode == "scheduled":
            messagebox.showinfo(
                "提示",
                "视频已以「私有 + 定时公开」上传。\n"
                "到点后将按 YouTube 规则自动公开。\n\n"
                "若需「首映 Premiere」或改为不公开列出，请在 YouTube Studio 中调整。"
                + tg_block,
                parent=self.root,
            )
        else:
            msg = "已上传为 unlisted(排期请到 YouTube Studio 自己调)。\n" + "视频发布成功！"
            if vid := (project_manager.PROJECT_CONFIG or {}).get("published_youtube_video_id"):
                msg += f"\nhttps://www.youtube.com/watch?v={vid}"
            messagebox.showinfo("提示", msg + tg_block, parent=self.root)

    def _run_upload_with_progress(self, work, on_done, *, title: str = "") -> None:
        """后台线程跑 work(progress_cb, cancel_event)，小窗口显示进度（可取消）；
        结果 / 错误由主线程的 after() 轮询取回：成功调 on_done(result)，失败和以前一样弹「上传失败」。"""
        from gui.dl.youtube_dl import UploadCancelled

        self._publish_upload_running = True
        cancel_event = threading.Event()
        state = {"sent": 0, "total": 0, "dirty": False, "finished": False}
        lock = threading.Lock()

        win = tk.Toplevel(self.root)
        self._publish_progress_win = win
        win.title("视频发布 — 上传中")
        win.transient(self.root)
        win.resizable(False, False)
        frm = ttk.Frame(win, padding=14)
        frm.pack(fill=tk.BOTH, expand=True)
        if title:
            ttk.Label(frm, text=title[:60], justify=tk.LEFT).pack(anchor="w", pady=(0, 6))
        bar = ttk.Progressbar(frm, orient=tk.HORIZONTAL, length=360, mode="determinate", maximum=100)
        bar.pack(fill=tk.X)
        info = ttk.Label(frm, text="准备上传……")
        info.pack(anchor="w", pady=(6, 8))

        def _cancel():
            if not cancel_event.is_set():
                cancel_event.set()
                info.config(text="正在取消（等这一块传完）……")
                cancel_btn.state(["disabled"])

        cancel_btn = ttk.Button(frm, text="取消", command=_cancel)
        cancel_btn.pack(anchor="e")
        win.protocol("WM_DELETE_WINDOW", _cancel)
        try:
            win.geometry(f"+{self.root.winfo_rootx() + 120}+{self.root.winfo_rooty() + 120}")
        except tk.TclError:
            pass

        def progress_cb(sent, total):  # 工作线程里调
            with lock:
                state["sent"], state["total"], state["dirty"] = sent, total, True

        def _tick():
            # 只在主线程里碰 Tk：工作线程只写 state，这里每 200ms 读一次进度和结果。
            if state["finished"]:
                return
            with lock:
                sent, total, dirty = state["sent"], state["total"], state["dirty"]
                state["dirty"] = False
                outcome = state.get("outcome")
            if outcome is not None:
                kind, value = outcome
                if kind == "ok":
                    _ok(value)
                else:
                    _fail(value)
                return
            if dirty and not cancel_event.is_set():
                try:
                    pct = (sent * 100.0 / total) if total else 0.0
                    bar.config(value=pct)
                    info.config(
                        text=f"{pct:.0f}%   {sent / 1048576:.1f} / {total / 1048576:.1f} MB"
                    )
                except tk.TclError:
                    pass
            self.root.after(200, _tick)

        def _close():
            state["finished"] = True
            self._publish_upload_running = False
            self._publish_progress_win = None
            try:
                win.destroy()
            except tk.TclError:
                pass

        def _ok(result):
            _close()
            on_done(result)

        def _fail(exc):
            _close()
            if isinstance(exc, UploadCancelled):
                messagebox.showinfo("视频发布", "已取消", parent=self.root)
            else:
                messagebox.showerror("上传失败", str(exc), parent=self.root)

        def _run():
            try:
                result = work(progress_cb, cancel_event)
                outcome = ("ok", result)
            except BaseException as e:  # noqa: BLE001
                outcome = ("err", e)
            with lock:
                state["outcome"] = outcome

        self.root.after(200, _tick)
        threading.Thread(target=_run, daemon=True, name="youtube-upload").start()

    def _show_finalize_done_dialog(self, title, message, pid=None):
        """任务完成通知：OK + 播放视频（复用 play_finalize_video）+ 视频发布（复用 publish_video）。"""
        dlg = tk.Toplevel(self.root)
        dlg.title(title)
        dlg.transient(self.root)
        dlg.resizable(False, False)
        frame = ttk.Frame(dlg, padding=16)
        frame.pack(fill=tk.BOTH, expand=True)
        ttk.Label(frame, text=message, justify=tk.LEFT).pack(anchor="w", pady=(0, 12))
        btns = ttk.Frame(frame)
        btns.pack(anchor="e")

        def _play():
            dlg.destroy()
            self.play_finalize_video(pid=pid)

        def _publish(send_telegram: bool = False):  # True = 发布 Telegram(t99u)
            dlg.destroy()
            # 和顶部「成片 → 视频发布」同一个入口；它按当前打开的项目发布。
            cur = ""
            try:
                cur = self.get_pid() or ""
            except Exception:
                cur = getattr(getattr(self, "workflow", None), "pid", "") or ""
            if pid and cur and pid != cur:
                messagebox.showwarning(
                    "视频发布",
                    f"现在打开的是项目 {cur}，不是刚生成视频的 {pid}。\n请先切回 {pid} 再用「视频发布」。",
                    parent=self.root,
                )
                return
            if send_telegram:
                self.publish_telegram()
            else:
                self.publish_video()

        ttk.Button(btns, text="播放视频", command=_play).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(btns, text="发布 YouTube", command=lambda: _publish(False)).pack(side=tk.LEFT, padx=(0, 8))
        from utility.telegram_notify import telegram_publish_enabled

        from utility.telegram_youtube_relay import published_youtube_url

        tg_btn = ttk.Button(btns, text="发布 Telegram", command=lambda: _publish(True))
        tg_btn.pack(side=tk.LEFT, padx=(0, 8))
        _row_now = project_manager.load_video_detail_row_for_config(project_manager.PROJECT_CONFIG or {}) or {}
        if telegram_publish_enabled() and not published_youtube_url(_row_now):
            tg_btn.state(["disabled"])
            ttk.Label(frame, text="发布 Telegram 需要先「发布 YouTube」(用列表里记录的 YouTube 链接下载后再发)。", foreground="#a33", wraplength=460, justify=tk.LEFT).pack(anchor="w", pady=(8, 0))
        if not telegram_publish_enabled():
            tg_btn.state(["disabled"])
            ttk.Label(frame, text="Telegram 未配置：需要在 D:\\AIComposer\\.env 填 TELEGRAM_BOT_TOKEN 和 TELEGRAM_CHAT_IDS（逗号分隔），重启后可用。", foreground="#a33", wraplength=460, justify=tk.LEFT).pack(anchor="w", pady=(8, 0))
        ok = ttk.Button(btns, text="OK", command=dlg.destroy)
        ok.pack(side=tk.LEFT)
        dlg.bind("<Return>", lambda e: dlg.destroy())
        dlg.bind("<Escape>", lambda e: dlg.destroy())
        dlg.update_idletasks()
        try:
            x = self.root.winfo_rootx() + (self.root.winfo_width() - dlg.winfo_width()) // 2
            y = self.root.winfo_rooty() + (self.root.winfo_height() - dlg.winfo_height()) // 2
            dlg.geometry(f"+{max(0, x)}+{max(0, y)}")
        except Exception:
            pass
        ok.focus_set()
        dlg.grab_set()
        self.root.wait_window(dlg)

    def play_finalize_video(self, pid=None):
        """与 magic_workflow.finalize_video 相同的路径规则；用系统默认播放器打开（独立窗口、含声音）。"""
        final_path = config.publish_final_video_path(pid or self.workflow.pid)
        if not os.path.isfile(final_path):
            messagebox.showwarning(
                "Video播放",
                f"未找到最终成片：\n{final_path}\n请先使用「Video生成」导出。",
                parent=self.root,
            )
            return
        try:
            if os.name == "nt":
                os.startfile(os.path.normpath(final_path))
            elif sys.platform == "darwin":
                subprocess.Popen(["open", final_path], start_new_session=True)
            else:
                subprocess.Popen(["xdg-open", final_path], start_new_session=True)
        except Exception as e:
            messagebox.showerror("Video播放", f"无法打开播放器：{e}", parent=self.root)

    def _ask_final_video_options(self):
        """最终视频生成方式，上面带范围（t436u：标记范围 / 本集 / 全部）和速度。
        返回 (mode, speed, scope)，取消返回 None。"""
        from utility.final_range import FINAL_SCOPES, normalize_scope, final_range_bounds
        pc = project_manager.PROJECT_CONFIG if isinstance(project_manager.PROJECT_CONFIG, dict) else {}
        try:
            saved = float(pc.get("final_video_speed") or 1.0)
        except (TypeError, ValueError):
            saved = 1.0
        saved = max(0.7, min(1.3, saved))

        dlg = tk.Toplevel(self.root)
        dlg.title("最终视频生成方式")
        dlg.transient(self.root)
        dlg.resizable(False, False)
        dlg.grab_set()
        result = {"value": None}

        frame = ttk.Frame(dlg, padding=14)
        frame.pack(fill=tk.BOTH, expand=True)
        ttk.Label(frame, text="最终视频生成方式", font=("Arial", 12, "bold")).pack(pady=(4, 10))

        scope_row = ttk.Frame(frame)
        scope_row.pack(pady=(0, 8))
        ttk.Label(scope_row, text="范围").pack(side=tk.LEFT, padx=(0, 6))
        scope_var = tk.StringVar(value=normalize_scope(pc.get("final_video_scope")))
        count = len(self.workflow.scenes or [])
        marker = self._marker_scene_bounds()
        episode = self.workflow.episode_run_bounds(getattr(self, "current_scene_index", -1))
        for key, label in FINAL_SCOPES:
            a, b = final_range_bounds(key, count, marker, episode)
            ttk.Radiobutton(scope_row, text=f"{label}（第 {a + 1}–{b + 1} 场）", value=key,
                            variable=scope_var).pack(side=tk.LEFT, padx=(0, 8))

        speed_row = ttk.Frame(frame)
        speed_row.pack(pady=(0, 10))
        ttk.Label(speed_row, text="速度").pack(side=tk.LEFT, padx=(0, 6))
        speed_var = tk.StringVar(value=f"{saved:.2f}")
        ttk.Combobox(
            speed_row,
            textvariable=speed_var,
            values=list(self._FINAL_SPEED_CHOICES),
            width=6,
        ).pack(side=tk.LEFT)
        ttk.Label(speed_row, text="倍。每一场先变速，再按本场「延长」和下一场衔接。").pack(
            side=tk.LEFT, padx=(6, 0)
        )

        def pick(mode: str) -> None:
            try:
                speed = float((speed_var.get() or "1").strip())
            except ValueError:
                messagebox.showwarning("速度", "速度要写成数字，例如 0.9 或 1.1。", parent=dlg)
                return
            if speed < 0.5 or speed > 2.0:
                messagebox.showwarning("速度", "速度请写在 0.5 到 2.0 之间。", parent=dlg)
                return
            result["value"] = (mode, speed, normalize_scope(scope_var.get()))
            dlg.destroy()

        for mode, label in (
            ("scene", "用每一场的视频和音频"),
            ("zero", "用每一场的视频，音频换成 ZERO"),
        ):
            ttk.Button(frame, text=label, width=44, command=lambda m=mode: pick(m)).pack(pady=3)
        ttk.Button(frame, text="取消", width=20, command=dlg.destroy).pack(pady=(12, 2))

        dlg.bind("<Escape>", lambda _e: dlg.destroy())
        dlg.update_idletasks()
        x = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - dlg.winfo_reqwidth()) // 2)
        y = self.root.winfo_rooty() + max(0, (self.root.winfo_height() - dlg.winfo_reqheight()) // 2)
        dlg.geometry(f"+{x}+{y}")
        dlg.wait_window()
        picked = result["value"]
        if picked and isinstance(project_manager.PROJECT_CONFIG, dict):
            project_manager.PROJECT_CONFIG["final_video_speed"] = round(picked[1], 3)
            project_manager.PROJECT_CONFIG["final_video_scope"] = picked[2]
            save_project_config(parent=self.root)
        return picked

    def _final_range_bounds(self, scope) -> tuple:
        """t436u: 范围 → 场景下标（含首尾）。"""
        from utility.final_range import final_range_bounds

        return final_range_bounds(
            scope,
            len(self.workflow.scenes or []),
            self._marker_scene_bounds(),
            self.workflow.episode_run_bounds(getattr(self, "current_scene_index", -1)),
        )

    def run_finalize_video(self):
        """t102u / t436u: 先弹「最终视频生成方式」（范围 + 速度 + 方式），再问「右下角加 Logo」
        （要就给这个范围要用的 clip 加上，后台），然后生成。"""
        if not getattr(self, "workflow", None) or not self.workflow.scenes:
            messagebox.showwarning("最终视频", "还没有场景。", parent=self.root)
            return
        picked = self._ask_final_video_options()
        if picked is None:
            return
        pc = project_manager.PROJECT_CONFIG if isinstance(project_manager.PROJECT_CONFIG, dict) else {}
        last = bool(pc.get("final_logo"))
        wm_path, wm_opts = self._resolve_watermark_config()
        if not wm_path:
            if not messagebox.askokcancel(
                "右下角 Logo",
                "需要在右下角加 Logo 吗?\n\n未找到 Logo PNG(频道 JSON 的 watermark.path,或 program/<频道>/watermark.png),"
                "只能不加。\n\n确定 = 不加 Logo 继续;取消 = 不生成。",
                parent=self.root,
            ):
                return
            self._run_finalize_after_logo(picked)
            return
        ans = messagebox.askyesnocancel(
            "右下角 Logo",
            "需要在右下角加 Logo 吗?\n\n是 = 先给这次合成用到的所有场景 clip 加上(已加过的跳过)\n否 = 不加\n取消 = 不生成",
            default=(messagebox.YES if last else messagebox.NO),
            parent=self.root,
        )
        if ans is None:
            return
        if bool(ans) != last and isinstance(project_manager.PROJECT_CONFIG, dict):
            project_manager.PROJECT_CONFIG["final_logo"] = bool(ans)
            try:
                save_project_config(parent=self.root)
            except Exception:  # noqa: BLE001
                pass
        if not ans:
            self._run_finalize_after_logo(picked)
            return
        start, end = self._final_range_bounds(picked[2])
        scenes = [sc for sc in (self.workflow.scenes or [])[start:end + 1] if isinstance(sc, dict)]
        todo, already, no_clip = [], 0, []
        for sc in scenes:
            clip = sc.get("clip")
            if not (isinstance(clip, str) and clip and os.path.isfile(clip)):
                no_clip.append(str(sc.get("id", "?")))
                continue
            marks = sc.get("logo_applied") if isinstance(sc.get("logo_applied"), dict) else {}
            if marks.get("clip") == clip:
                already += 1
                continue
            todo.append(sc)
        note = f"右下角 Logo:要加 {len(todo)} 场,已加过跳过 {already} 场"
        if no_clip:
            note += f",没有 clip 的场景 {len(no_clip)} 个(id: {', '.join(no_clip[:12])})"
        self.log_to_output(self.video_output, note)
        if not todo:
            self._run_finalize_after_logo(picked)
            return

        def _ok(scene, old_clip, new_clip):
            marks = scene.get("logo_applied") if isinstance(scene.get("logo_applied"), dict) else {}
            marks["clip"] = new_clip
            scene["logo_applied"] = marks
            scene["clip_nologo"] = old_clip

        def _done(failed):
            self.log_to_output(self.video_output, f"右下角 Logo 完成:{len(todo) - len(failed)}/{len(todo)} 场")
            self._run_finalize_after_logo(picked)

        self._clip_overlay_ffmpeg_batch_async(
            todo, wm_path, wm_opts, "右下角 Logo", "加 Logo 失败",
            lambda fp, sr, dt, op, ot: fp.watermark_clip_with_preprocess(sr, dt, op, ot),
            on_scene_ok=_ok, on_done=_done,
        )

    def _run_finalize_after_logo(self, picked=None):
        if picked is None:
            picked = self._ask_final_video_options()
        if picked is None:
            return
        mode, final_speed = picked[0], picked[1]
        scope = picked[2] if len(picked) > 2 else "marker"
        start, end = self._final_range_bounds(scope)
        replace_final_audio_with_zero = mode in ("zero", "plain_zero", "transitions_zero")

        pid = self.get_pid()
        task_id = str(uuid.uuid4())
        self.tasks[task_id] = {
            "type": "video_finalize",
            "status": "运行中",
            "start_time": datetime.now(),
            "pid": pid
        }

        def run_task():
            try:
                from utility.final_range import scope_label

                self.log_to_output(
                    self.video_output,
                    f"视频生成（{scope_label(scope)}）：第 {start + 1}–{end + 1} 场，速度 {final_speed:.2f} 倍",
                )
                self.workflow.finalize_video(
                    replace_final_audio_with_zero=replace_final_audio_with_zero,
                    scene_start=start,
                    scene_end=end,
                    speed=final_speed,
                )
                self.log_to_output(self.video_output, "✅ 最终视频生成完成！")
                self.tasks[task_id]["status"] = "完成"
            except Exception as e:
                self.log_to_output(self.video_output, f"❌ 最终视频生成失败: {str(e)}")
                self.tasks[task_id]["status"] = "失败"
                self.tasks[task_id]["error"] = str(e)

        threading.Thread(target=run_task, daemon=True).start()

    def _open_finalize_menu(self) -> None:
        picked = self._ask_near_choices(
            self.btn_finalize,
            "成片",
            [
                ("generate", "视频生成"),
                ("publish", "发布 YouTube"),
                ("publish_tg", "发布 Telegram"),
                ("play", "视频播放"),
                ("demo", "演示"),
            ],
        )
        if picked == "generate":
            self.run_finalize_video()
        elif picked == "publish":
            self.publish_video(send_telegram=False)
        elif picked == "publish_tg":
            self.publish_telegram()
        elif picked == "play":
            self.play_finalize_video()
        elif picked == "demo":
            self.start_demo_playthrough()

    def _open_clean_menu(self) -> None:
        picked = self._ask_near_choices(
            self.btn_clean,
            "清理",
            [("media", "清媒体"), ("wan", "清WAN")],
        )
        if picked == "media":
            self.clean_media()
        elif picked == "wan":
            self.clean_wan()

    def clean_wan(self):
        self.workflow.clean_folder("/wan_video/interpolated")
        self.workflow.clean_folder("/wan_video/enhanced")
        self.workflow.clean_folder("/wan_video/original")

    def clean_media(self):
        """媒体清理"""
        self.workflow.clean_media()
        self.workflow.save_scenes_to_json()
        messagebox.showinfo("成功", "媒体清理成功！")

    def reverse_video(self):
        """翻转视频"""
        current_scene = self.workflow.get_scene_by_index(self.current_scene_index)
        self._backup_clip_to_scene_back(current_scene)
        oldv, newv = refresh_scene_media(current_scene, "clip", ".mp4")
        os.replace(self.workflow.ffmpeg_processor.reverse_video(oldv), newv)
        self.workflow.save_scenes_to_json()
        self.refresh_gui_scenes()

    def mirror_video(self):
        """镜像视频"""
        current_scene = self.workflow.get_scene_by_index(self.current_scene_index)
        self._backup_clip_to_scene_back(current_scene)
        oldv, newv = refresh_scene_media(current_scene, "clip", ".mp4")
        os.replace(self.workflow.ffmpeg_processor.mirror_video(oldv), newv)
        self.workflow.save_scenes_to_json()
        self.refresh_gui_scenes()

    def _resolve_watermark_config(self):
        """解析水印 PNG 路径与选项（与 NotebookLM add_watermark_cli 的 config.watermark 一致）。"""
        return resolve_watermark_for_project(project_manager.PROJECT_CONFIG or {})

    def _resolve_headmark_config(self):
        """解析左上角角标：优先 PROJECT_CONFIG.headmark，缺字段时并入当前频道 headmark。"""
        return resolve_headmark_for_project(project_manager.PROJECT_CONFIG or {})

    def _apply_watermark_to_flat_image_webp(self, webp_path: str) -> str:
        """在静态图右下角叠加当前频道水印，写入新 WEBP；无水印配置则返回原路径。"""
        wm_path, wm_opts = self._resolve_watermark_config()
        if not wm_path or not os.path.isfile(webp_path):
            return webp_path
        return self.workflow.ffmpeg_processor.apply_watermark_to_flat_image(
            webp_path, wm_path, wm_opts
        )

    def add_headmark(self):
        """为当前场景或本故事全部场景的主轨 clip 左上角叠加角标 PNG（headmark 配置，默认 program/<channel_id>/headmark.png）。"""
        if not getattr(self, "workflow", None) or not self.workflow.scenes:
            messagebox.showwarning("提示", "没有当前工作流", parent=self.root)
            return
        current_scene = self.workflow.get_scene_by_index(self.current_scene_index)
        if not current_scene:
            messagebox.showwarning("提示", "没有当前场景", parent=self.root)
            return
        hm_path, hm_opts = self._resolve_headmark_config()
        if not hm_path:
            messagebox.showerror(
                "顶标",
                "未找到左上角角标图片。\n"
                "请在项目 JSON 中配置 headmark.path，或将 PNG 放在 program/<频道>/ 下（如 headmark.png）。",
                parent=self.root,
            )
            return

        scope = messagebox.askyesnocancel(
            "顶标范围",
            "请选择叠加左上角角标范围：\n\n"
            "「是」仅当前场景\n"
            "「否」本故事全部场景\n"
            "「取消」不处理",
            parent=self.root,
        )
        if scope is None:
            return

        target_scenes = [current_scene] if scope else self.workflow.scenes_in_story(current_scene)

        self._clip_overlay_ffmpeg_batch_async(
            target_scenes,
            hm_path,
            hm_opts,
            "顶标",
            "加顶标失败",
            lambda fp, sr, dt, op, ot: fp.headmark_clip_with_preprocess(sr, dt, op, ot),
        )

    def add_watermark(self):
        """为当前场景或本故事全部场景的主轨 clip 加水印（PNG 见频道 program/<channel_id>/ 或项目 watermark 配置）。"""
        if not getattr(self, "workflow", None) or not self.workflow.scenes:
            messagebox.showwarning("提示", "没有当前工作流", parent=self.root)
            return
        current_scene = self.workflow.get_scene_by_index(self.current_scene_index)
        if not current_scene:
            messagebox.showwarning("提示", "没有当前场景", parent=self.root)
            return
        wm_path, wm_opts = self._resolve_watermark_config()
        if not wm_path:
            messagebox.showerror(
                "水印",
                "未找到水印图片。\n"
                "请在项目 JSON 中配置 watermark.path，或将 PNG 放在 program/<频道>/ 下（如 watermark.png）。",
                parent=self.root,
            )
            return

        scope = messagebox.askyesnocancel(
            "水印范围",
            "请选择加水印范围：\n\n"
            "「是」仅当前场景\n"
            "「否」本故事全部场景\n"
            "「取消」不处理",
            parent=self.root,
        )
        if scope is None:
            return

        target_scenes = [current_scene] if scope else self.workflow.scenes_in_story(current_scene)

        self._clip_overlay_ffmpeg_batch_async(
            target_scenes,
            wm_path,
            wm_opts,
            "水印",
            "加水印失败",
            lambda fp, sr, dt, op, ot: fp.watermark_clip_with_preprocess(sr, dt, op, ot),
        )

    def print_title(self):
        """将 caption 烧录为视频标题字幕（字体用本集内容里的字体）。"""
        current_scene = self.update_current_scene()
        content = current_scene['caption']
        if not content or content.strip() == "":
            messagebox.showinfo("加标题", "标题为空")
            return
        clip_video = get_file_path(current_scene, "clip")
        if not clip_video:
            messagebox.showinfo("加标题", "视频为空")
            return
       
        content = config.chinese_convert(content, self.workflow.language)
        if not content.lower().startswith("fl_"):
            content = "FL_" + content  # large footer title

        title_font_key = self.scene_language.get()
        if title_font_key in config.FONT_LIST:
            font = config.FONT_LIST[title_font_key]
        else:
            font = self.workflow.font_title

        self._backup_clip_to_scene_back(current_scene)
        v = self.workflow.ffmpeg_processor.add_script_to_video(clip_video, content, font)
        refresh_scene_media(current_scene, "clip", ".mp4", v)

        self.workflow.save_scenes_to_json()
        self.refresh_gui_scenes()

    def _load_project_look_into_controls(self, pc):
        """字体和风格记在项目上，不跟某一场走。"""
        font_key = (pc.get("title_font") or pc.get("language") or "").strip()
        if font_key not in config.FONT_LIST:
            font_key = "zh" if "zh" in config.FONT_LIST else next(iter(config.FONT_LIST))
        self.scene_language.set(font_key)
        style = config.match_visual_style(
            (pc.get("visual_style") or project_manager.LAST_VISUAL_STYLE or "")
        )
        if not style and config.VISUAL_STYLE_OPTIONS:
            style = config.VISUAL_STYLE_OPTIONS[0]
        if style:
            self.scene_visual_style.set(style)
        talk = config.normalize_dialogue_mode(pc.get("dialogue_mode") or "")
        if talk:
            self.scene_dialogue_mode.set(talk)
        self.scene_style.set(config_prompt.scene_style_label(pc.get("scene_style")))
        if hasattr(self, "story_style"):
            # 工作流实例要等控件都建好才创建。这里直接读 self.workflow 会抛 AttributeError，
            # 后面的地域 / 时代就设不上，下拉框一直是空的。
            workflow = getattr(self, "workflow", None)
            scene = workflow.get_scene_by_index(self.current_scene_index) if workflow else None
            self.story_style.set(config_prompt.story_style_label(config_prompt.scene_story_style(scene)))
        region = (pc.get("setting_region") or "").strip()
        if region not in config_prompt.SETTING_PLACES:
            region = ""
        self.setting_region.set(region)
        eras = config_prompt.setting_era_labels(region)
        self.setting_era["values"] = eras
        era = (pc.get("setting_era") or "").strip()
        if era not in eras:
            era = eras[0] if eras else ""
        self.setting_era.set(era)
        if callable(getattr(self, "_story_stage_sync", None)):
            self._story_stage_sync()  # t191u

    def _set_place_from_stage(self, region, era):
        """t191u: 选了已知的故事舞台 → 地域 / 时代跟着设（还可以再改）。"""
        self.setting_region.set(region)
        eras = config_prompt.setting_era_labels(region)
        self.setting_era["values"] = eras
        self.setting_era.set(era if era in eras else (eras[0] if eras else ""))
        refresh = getattr(getattr(self, "story_stage", None), "refresh_for_place", None)
        if callable(refresh):
            refresh()
        self._save_project_look()

    def _save_story_stage(self):
        if isinstance(project_manager.PROJECT_CONFIG, dict):
            save_project_config(parent=self.root)

    def _story_stage_topic(self):
        """t191u: 提炼舞台用的主题：视频标题 + 各场的标题 / 讲话（前 3000 字）。"""
        pc = project_manager.PROJECT_CONFIG or {}
        topic = str(pc.get("video_title") or pc.get("title") or "").strip()
        parts = []
        for sc in (getattr(getattr(self, "workflow", None), "scenes", None) or []):
            if isinstance(sc, dict):
                parts.append(" ".join(str(sc.get(k) or "").strip() for k in ("caption", "speaking") if sc.get(k)))
        return topic, "\n".join(p for p in parts if p)[:3000], ""

    def _on_setting_region_selected(self, event=None):
        """换地域后，时代只保留这一地域里的项，并选中第一项。"""
        region = (self.setting_region.get() or "").strip()
        eras = config_prompt.setting_era_labels(region)
        self.setting_era["values"] = eras
        if self.setting_era.get() not in eras:
            self.setting_era.set(eras[0] if eras else "")
        refresh = getattr(getattr(self, "story_stage", None), "refresh_for_place", None)
        if callable(refresh):
            refresh()
        self._save_project_look()

    def _save_project_look(self, event=None):
        """把字体、风格写回项目配置。"""
        if getattr(self, "_loading_config", False):
            return
        pc = project_manager.PROJECT_CONFIG
        if not isinstance(pc, dict):
            return
        font_key = (self.scene_language.get() or "").strip()
        style = (self.scene_visual_style.get() or "").strip()
        changed = False
        if font_key in config.FONT_LIST and pc.get("title_font") != font_key:
            pc["title_font"] = font_key
            changed = True
        if style and pc.get("visual_style") != style:
            pc["visual_style"] = style
            project_manager.LAST_VISUAL_STYLE = style
            changed = True
        talk = config.normalize_dialogue_mode(self.scene_dialogue_mode.get() or "")
        if talk and pc.get("dialogue_mode") != talk:
            pc["dialogue_mode"] = talk
            changed = True
        scene_style = config_prompt.normalize_scene_style(self.scene_style.get())
        if (pc.get("scene_style") or "") != scene_style:
            pc["scene_style"] = scene_style
            changed = True
        region = (self.setting_region.get() or "").strip()
        era = (self.setting_era.get() or "").strip()
        if pc.get("setting_region") != region:
            pc["setting_region"] = region
            changed = True
        if pc.get("setting_era") != era:
            pc["setting_era"] = era
            changed = True
        lang = (self.shared_language.get() or "").strip()
        if lang and pc.get("language") != lang:
            pc["language"] = lang
            if getattr(self, "workflow", None):
                self.workflow.language = lang
            changed = True
        if changed:
            save_project_config(parent=self.root)

    def generate_video(self, scene, previous_scene, next_scene, track):
        image_path = get_file_path(scene, track+"_image")
        image_last_path = get_file_path(scene, track+"_image_last")
        next_sound_path = get_file_path(next_scene, track+"_audio")
        sound_path = get_file_path(scene, track+"_audio")
        if not sound_path:
            return

        animate_mode = scene.get(track+"_animation", "S2V")
        if animate_mode not in config_prompt.ANIMATE_SOURCE or animate_mode.strip() == "":
            return

        wan_prompt = scene.get(track+"_prompt", "")
        
        # 如果 wan_prompt 是字符串（JSON格式），尝试解析为字典
        if isinstance(wan_prompt, str) and wan_prompt.strip():
            try:
                wan_prompt = json.loads(wan_prompt)
            except:
                print("none json wan_prompt")
        
        # 检查 prompt 是否为空（支持字符串和字典两种格式）
        if not wan_prompt or (isinstance(wan_prompt, str) and wan_prompt.strip() == "") or (isinstance(wan_prompt, dict) and len(wan_prompt) == 0):
            #wan_prompt = self.workflow.build_prompt(scene, "", track, animate_mode, False)
            wan_prompt = "..."
            scene[track+"_prompt"] = wan_prompt

        action_path = get_file_path(scene, self.selected_secondary_track)

        self.workflow.rebuild_scene_video(scene, track, animate_mode, image_path, image_last_path, sound_path, next_sound_path, action_path, wan_prompt)
        self.workflow.save_scenes_to_json()

    def regenerate_video(self, track, prompt_only):
        """打开 WAN 提示词编辑对话框并生成主轨道视频"""
        current_scene = self.workflow.get_scene_by_index(self.current_scene_index)
        
        # 定义生成视频的回调函数
        def generate_callback(scene, wan_prompt):
            scene[track+"_prompt"] = wan_prompt
            # 使用编辑后的 prompt 生成视频
            if not prompt_only:
                if track == "clip":
                    new_scenes = self.workflow.split_smart_scene(scene)
                    if new_scenes is None:
                        return
                    if len(new_scenes) > 1:
                        for s in new_scenes:
                            generate_callback(s, wan_prompt)
                    else:
                        previous_scene = self.workflow.get_previous_scene(self.current_scene_index)
                        next_scene = self.workflow.get_next_scene(self.current_scene_index)
                        self.generate_video(scene, previous_scene, next_scene, track)
                else:
                    previous_scene = self.workflow.get_previous_scene(self.current_scene_index)
                    next_scene = self.workflow.get_next_scene(self.current_scene_index)
                    self.generate_video(scene, previous_scene, next_scene, track)

            self.workflow.save_scenes_to_json()

            self.refresh_gui_scenes()
        
        # 显示编辑对话框
        show_wan_prompt_editor(self, self.workflow, generate_callback, current_scene, track)
