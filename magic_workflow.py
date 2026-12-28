from urllib.parse import urlparse, parse_qs

from utility.audio_transcriber import AudioTranscriber
from gui.downloader import MediaDownloader
from utility import sd_image_processor
from utility.sd_image_processor import SDProcessor
from utility.ffmpeg_processor import FfmpegProcessor
from utility.ffmpeg_audio_processor import FfmpegAudioProcessor
import os
import copy
import json
import shutil
import re
import threading
import time
import tempfile

# 连环画页面图和再合成的 PDF 都用这份 JPEG。质量压低一些，避免 PNG 把文件撑得太大。
_PAGE_JPEG_QUALITY = 60
_PAGE_WEBP_QUALITY = 80
from datetime import datetime
from pathlib import Path
import config
import tkinter.messagebox as messagebox
import config_prompt
from io import BytesIO
from utility.file_util import get_file_path, safe_remove, build_scene_media_prefix, write_json, ending_punctuation, safe_copy_overwrite
from utility.llm_api import LLMApi
import project_manager
from project_manager import refresh_scene_media, save_project_config
from magic_workflow_episodes import EpisodeOpsMixin
import tkinter as tk

# 场景 JSON 备份只留这 10 个：scenes.json.1.bak … scenes.json.10.bak。写满后覆盖最旧的一号，再从 1 循环。
SCENE_JSON_BACKUP_SLOTS = 10
_scenes_save_lock = threading.Lock()


def scenes_json_text(scenes) -> str:
    return json.dumps(scenes, ensure_ascii=False, indent=2)


def next_scene_backup_slot(scenes_path: str, slots: int = SCENE_JSON_BACKUP_SLOTS) -> int:
    """下一个备份号。还有空位就用最小的空号；10 个都在就覆盖最旧的那个。"""
    scenes_path = os.path.normpath(scenes_path)
    oldest = None
    for slot in range(1, slots + 1):
        path = f"{scenes_path}.{slot}.bak"
        if not os.path.isfile(path):
            return slot
        mtime = os.path.getmtime(path)
        if oldest is None or (mtime, slot) < oldest[0]:
            oldest = ((mtime, slot), slot)
    return oldest[1]


def write_text_replace(path: str, text: str) -> None:
    """先写到旁边的临时文件，再换上，避免写到一半把原文件截断。"""
    path = os.path.normpath(path)
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    tmp = path + ".writing"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def save_scenes_text(scenes_path: str, text: str) -> bool:
    """内容与磁盘一致就不动文件。有变化时，先把旧内容放进 10 个循环备份之一，再写入。"""
    scenes_path = os.path.normpath(scenes_path)
    with _scenes_save_lock:
        previous = None
        if os.path.isfile(scenes_path):
            with open(scenes_path, "r", encoding="utf-8") as f:
                previous = f.read()
            if previous.replace("\r\n", "\n").rstrip("\n") == text.replace("\r\n", "\n").rstrip("\n"):
                return True
        if previous is not None:
            slot = next_scene_backup_slot(scenes_path)
            try:
                write_text_replace(f"{scenes_path}.{slot}.bak", previous)
            except OSError as exc:
                print(f"⚠️ scenes.json 备份失败（仍会保存）: {exc}")
        write_text_replace(scenes_path, text)
        return True




PDF_STAGING_ROOT = os.path.join(config.WORKING_DIR, "pdf_pages")
PDF_IMPORT_HISTORY_NAME = "pdf_imports.json"  # 每集一份：media/<集>/pdf_imports.json
PDF_IMPORT_HISTORY_CAP = 20


def _safe_stem(path: str) -> str:
    stem = os.path.splitext(os.path.basename(path or "pdf"))[0].strip() or "pdf"
    return re.sub(r'[\\/:*?"<>|]+', "_", stem)[:80]


class MagicWorkflow(EpisodeOpsMixin):

    def __init__(self, pid, language, channel, video_width=None, video_height=None):
        self.pid = pid
        self.language = language
        self.channel = channel
        config.remember_project_channel(pid, channel)
        
        # 全局线程管理
        self.background_threads = []

        # Get video dimensions from parameters or load from project config
        if video_width is None or video_height is None:
            try:
                if project_manager.PROJECT_CONFIG:
                    video_width = project_manager.PROJECT_CONFIG.get('video_width')
                    video_height = project_manager.PROJECT_CONFIG.get('video_height')
            except Exception as e:
                print(f"⚠️  Could not load video dimensions from project config: {e}")
        video_width, video_height = project_manager.video_size_pair(video_width, video_height)

        self.ffmpeg_processor = FfmpegProcessor(pid, language, video_width, video_height)
        self.ffmpeg_audio_processor = FfmpegAudioProcessor(pid)
        self.sd_processor = SDProcessor(self)
        self.downloader = MediaDownloader(self.pid, config.get_project_path(self.pid, channel), language)
        self.llm_api = LLMApi()
        self.transcriber = AudioTranscriber(self.pid, model_size="small", device="cuda")

        config.create_project_path(pid, channel)

        # Create project paths
        self.publish_path = config.PUBLISH_PATH + "/"
        self.project_path = config.get_project_path(pid, channel)
        self.channel_path = config.get_channel_path(config.get_channel_id(channel))
        self.effect_path = config.get_effect_path()

        self.font_size = 14
        self.language = language
        if language == "tw":
            self.font_video = config.FONT_7
            self.font_title = config.FONT_8
        elif language == 'jp':
            self.font_video = config.FONT_11
            self.font_title = config.FONT_12
        elif language == 'kr':
            self.font_video = config.FONT_20
            self.font_title = config.FONT_20
        elif language == 'ar':
            self.font_video = config.FONT_13
            self.font_title = config.FONT_13
        elif language == 'th':
            self.font_video = config.FONT_14
            self.font_title = config.FONT_14
        elif language == 'ti':
            self.font_video = config.FONT_16
            self.font_title = config.FONT_16
        elif language == 'mo':
            self.font_video = config.FONT_17
            self.font_title = config.FONT_17
        else:
            self.font_video = config.FONT_4
            self.font_title = config.FONT_0

        self.title = ""

        self.background_image = None
        self.background_video = None

        # load_scenes() 之前若有代码路径调用 save_scenes_to_json，需有默认列表（GUI 启动顺序已保证先 load）
        self.scenes: list = []

    def post_init(self, title):
        if title:
            self.title = config.chinese_convert(title, self.language)


    def project_169_mode(self):
        return self.ffmpeg_processor.width > self.ffmpeg_processor.height


    def clean_folder(self, folder_name):
        folder = Path(folder_name)
        # Check if original folder exists
        if not folder.exists():
            return
        subdirs = [d for d in folder.iterdir() if d.is_dir()]
        if not subdirs:
            return

        for subdir in subdirs:
            shutil.rmtree(subdir)


    def clean_media(self):
        """媒体清理"""
        valid_media_files = []
        for scene in self.scenes:
            zero = get_file_path(scene, "zero")
            if zero:
                valid_media_files.append(zero)
            zero_audio = get_file_path(scene, "zero_audio")
            if zero_audio:
                valid_media_files.append(zero_audio)

            clip_audio = get_file_path(scene, "clip_audio")
            if clip_audio:
                valid_media_files.append(clip_audio)
            clip_video = get_file_path(scene, "clip")
            if clip_video:
                valid_media_files.append(clip_video)

            narration = get_file_path(scene, "narration")
            if narration:
                valid_media_files.append(narration)
            narration_audio = get_file_path(scene, "narration_audio")
            if narration_audio:
                valid_media_files.append(narration_audio)


            zero_left = get_file_path(scene, "zero_left")
            if zero_left:
                valid_media_files.append(zero_left)
            zero_right = get_file_path(scene, "zero_right")
            if zero_right:
                valid_media_files.append(zero_right)

            clip_left = get_file_path(scene, "clip_left")
            if clip_left:
                valid_media_files.append(clip_left)
            clip_right = get_file_path(scene, "clip_right")
            if clip_right:
                valid_media_files.append(clip_right)

            narration_left = get_file_path(scene, "narration_left")
            if narration_left:
                valid_media_files.append(narration_left)
            narration_right = get_file_path(scene, "narration_right")
            if narration_right:
                valid_media_files.append(narration_right)


            back_raw = scene.get("back") or ""
            if isinstance(back_raw, str):
                for back in back_raw.split(","):
                    back = back.strip()
                    if back and os.path.exists(back):
                        valid_media_files.append(back)
            back_audio = scene.get("back_audio") or ""
            if isinstance(back_audio, str) and back_audio.strip() and os.path.exists(back_audio.strip()):
                valid_media_files.append(back_audio.strip())

            back_image_last = scene.get("back_image_last") or ""
            if isinstance(back_image_last, str) and back_image_last.strip() and os.path.exists(back_image_last.strip()):
                valid_media_files.append(back_image_last.strip())

            fwd_raw = scene.get("fwd") or ""
            if isinstance(fwd_raw, str) and fwd_raw.strip() and os.path.exists(fwd_raw.strip()):
                valid_media_files.append(fwd_raw.strip())
            fwd_audio = scene.get("fwd_audio") or ""
            if isinstance(fwd_audio, str) and fwd_audio.strip() and os.path.exists(fwd_audio.strip()):
                valid_media_files.append(fwd_audio.strip())
            fwd_image_last = scene.get("fwd_image_last") or ""
            if isinstance(fwd_image_last, str) and fwd_image_last.strip() and os.path.exists(fwd_image_last.strip()):
                valid_media_files.append(fwd_image_last.strip())

            speaker_audio = get_file_path(scene, "speaker_audio")
            if speaker_audio:
                valid_media_files.append(speaker_audio)
            actor_audio = get_file_path(scene, "actor_audio")
            if actor_audio:
                valid_media_files.append(actor_audio)
            narrator_audio = get_file_path(scene, "narrator_audio")
            if narrator_audio:
                valid_media_files.append(narrator_audio)


            zero_image = get_file_path(scene, "zero_image")
            if zero_image:
                valid_media_files.append(zero_image)
            zero_image_last = get_file_path(scene, "zero_image_last")
            if zero_image_last:
                valid_media_files.append(zero_image_last)

            clip_image = get_file_path(scene, "clip_image")
            if clip_image:
                valid_media_files.append(clip_image)
            clip_image_last = get_file_path(scene, "clip_image_last")
            if clip_image_last:
                valid_media_files.append(clip_image_last)

            narration_image = get_file_path(scene, "narration_image")
            if narration_image:
                valid_media_files.append(narration_image)
            narration_image_last = get_file_path(scene, "narration_image_last")
            if narration_image_last:
                valid_media_files.append(narration_image_last)


        # 项目保存的原始音频/视频不属于任何一场，但永远要留着。
        source_media = os.path.basename(str(project_manager.PROJECT_CONFIG.get("source_media") or "").strip()) \
            if isinstance(project_manager.PROJECT_CONFIG, dict) else ""
        if source_media:
            valid_media_files.append(config.get_media_path(self.pid) + "/" + source_media)
        # 原始音频/视频的文字稿（带时间戳、说话人）也一样，永远留着。
        source_transcript = os.path.basename(str(project_manager.PROJECT_CONFIG.get("source_transcript") or "").strip()) \
            if isinstance(project_manager.PROJECT_CONFIG, dict) else ""
        if source_transcript:
            valid_media_files.append(config.get_media_path(self.pid) + "/" + source_transcript)

        # list all files inside the project_path/media folder
        all_media_files = []
        for file in os.listdir(config.get_media_path(self.pid)):
            all_media_files.append(config.get_media_path(self.pid) + "/" + file)

        # list all temp files inside the project_path/temp folder
        for file in os.listdir(config.get_temp_path(self.pid)):
            all_media_files.append(config.get_temp_path(self.pid) + "/" + file)
            #safe_remove(config.get_temp_path(self.pid) + "/" + file)

        # try to remove all files in all_media_files that are not in valid_media_files
        for file in all_media_files:
            if file not in valid_media_files:
                safe_remove(file)



    def build_prompt(self, scene_data, extra, track, av_type):
        prompt_dict = {}
        # 提取当前场景的关键信息
        actor = scene_data.get("actor", "")
        speaking = scene_data.get("speak_action", "")
        visual = scene_data.get("visual", "")

        narrator = project_manager.project_narrator()
        voiceover = scene_data.get("voiceover", "")

        if "narration" in track:
            if voiceover:
                if narrator:
                    prompt_dict["NARRATION"] = voiceover
                    if narrator.endswith("left"):
                        prompt_dict["NARRATOR"] = f"the left-side person ({narrator}), {actions}."
                        if av_type == "WS2V":
                            prompt_dict["NARRATOR"] = prompt_dict["NARRATOR"] + "... while the right-side person is listening."
                    elif narrator.endswith("right"):
                        prompt_dict["NARRATOR"] = f"the right-side person ({narrator}), {actions}."
                        if av_type == "WS2V":
                            prompt_dict["NARRATOR"] = prompt_dict["NARRATOR"] + "... while the left-side person is listening."
                    else:
                        prompt_dict["NARRATOR"] = f"the person ({narrator}), {actions}."
                elif speaking:
                    prompt_dict["SPEAKER"] = f"the person ({actor}), {actions}."
                    prompt_dict["SPEAKING"] = speaking

        if "clip" in track or "zero" in track:
            person_lower = actor
            if person_lower:
                has_negative_pattern = (
                    re.search(r'\bno\b.*\bpersons?\b', person_lower) or  # matches "no person", "no persons", "no specific person"
                    re.search(r'\bno\b.*\bspeakers?\b', person_lower) or  # matches "no speaker", "no speakers", "no other speaker"
                    re.search(r'\bno\b.*\bcharacters?\b', person_lower) or  # matches "no character", "no characters", "no other character"                    
                    re.search(r'\bn/a\b', person_lower) or  # matches "n/a"
                    re.search(r'\bnone\b', person_lower)  # matches "none"
                )
                if not has_negative_pattern:
                    prompt_dict["SPEAKER"] = f"the speaker ({actor}), {actions}."
                    prompt_dict["SPEAKING"] = speaking

        prompt_dict["visual"] = visual

        #if "cinematography" in scene_data:
        #    prompt_dict["CINEMATOGRAPHY"] = scene_data['cinematography']
        if extra:
            prompt_dict["CINEMATOGRAPHY"] = extra

        return prompt_dict


    def create_story_audio(self, story_json_path, audio_path, video_duration):
        """创建沉浸式故事音频"""
        try:
            print(f"🎭 开始创建沉浸式故事音频...")
            with open(story_json_path, 'r', encoding='utf-8') as f:
                immersive_story_json = json.load(f)
            
            if not immersive_story_json:
                print(f"❌ 沉浸故事内容为空")
                return None
            
            print(f"📝 沉浸故事包含 {len(immersive_story_json)} 个对话片段")
            
            speed_percentage = self.calculate_speed_percentage(7.0, video_duration)

            # 为每个对话片段设置速度和音调
            for item in immersive_story_json:
                item["speed"] = speed_percentage  # 正常速度
                item["pitch"] = speed_percentage  # 正常音调
            
            # 生成SSML并转换为语音
            # ssml = self.tts_service.make_ssml("250ms", immersive_story_json)
            #print(f"🎵 沉浸故事SSML:\n {ssml}")
            
            # 生成音频文件
            temp_audio_path = self.tts_service.generate_audio(immersive_story_json, audio_path)
            if temp_audio_path and os.path.exists(temp_audio_path):
                os.replace(temp_audio_path, audio_path)
                print(f"🎵 沉浸故事音频文件已生成: {audio_path}")
            else:
                print(f"❌ 沉浸故事音频生成失败")
            
        except Exception as e:
            print(f"❌ 创建沉浸式故事音频时发生错误: {str(e)}")
            import traceback
            traceback.print_exc()

        return audio_path


    def find_clip_duration(self, current_scene):
        clip_audio = get_file_path(current_scene, "clip_audio")
        duration = None
        if clip_audio:
            duration = self.ffmpeg_audio_processor.get_duration(clip_audio)

        if not duration:
            clip_video = get_file_path(current_scene, "clip")
            duration = self.ffmpeg_processor.get_duration(clip_video)

        return duration


    def get_scene_detail(self, scene):
        indx = -1
        for i in range(len(self.scenes)):
            if self.scenes[i] is scene:
                indx = i
                break

        if indx < 0:
            return 0.0, 0.0, 0.0, -1, 0, False # not found

        clip_duration = self.find_clip_duration(scene)

        ss = self.scenes_in_story(scene)
        story_duration = 0.0
        for s in ss:
            story_duration += self.find_clip_duration(s)
        start_time_in_story = 0.0
        for s in ss:
            if s == scene:
                break
            start_time_in_story += self.find_clip_duration(s)

        return start_time_in_story, clip_duration, story_duration, indx, len(ss), s == ss[-1]


    # 合并前备份：只放在项目目录下的 merge_backup（不在 media 和 temp 里，清理媒体不会动它）。
    # 只留最近一次合并，下一次合并会把它盖掉。
    _MERGE_BACKUP_FIELDS = ("clip", "clip_audio")

    def _merge_backup_dir(self) -> str:
        return os.path.join(config.get_project_path(self.pid), "merge_backup")

    def save_merge_backup(self, from_scene, to_scene, from_first: bool, first_index: int) -> None:
        """记下合并前的两场。画面和声音拷一份放进备份目录，其余内容存在 merge.json。"""
        folder = self._merge_backup_dir()
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder, exist_ok=True)
        ordered = [from_scene, to_scene] if from_first else [to_scene, from_scene]
        snapshots = []
        for tag, scene in zip(("first", "second"), ordered):
            snap = copy.deepcopy(scene)
            for field in self._MERGE_BACKUP_FIELDS:
                src = get_file_path(scene, field)
                if src and os.path.isfile(src):
                    dst = os.path.join(folder, f"{tag}_{field}{os.path.splitext(src)[1] or '.bin'}")
                    shutil.copy2(src, dst)
                    snap[field] = dst
                else:
                    snap.pop(field, None)
            snapshots.append(snap)
        record = {
            "kept_id": from_scene.get("id"),
            "removed_id": to_scene.get("id"),
            "first_index": int(first_index),
            "scenes": snapshots,
        }
        with open(os.path.join(folder, "merge.json"), "w", encoding="utf-8") as f:
            json.dump(record, f, ensure_ascii=False, indent=2)

    def merge_backup_info(self) -> dict | None:
        """最近一次合并的备份记录；没有或读不了返回 None。"""
        path = os.path.join(self._merge_backup_dir(), "merge.json")
        if not os.path.isfile(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                record = json.load(f)
        except (OSError, ValueError):
            return None
        if not isinstance(record, dict) or len(record.get("scenes") or []) != 2:
            return None
        return record

    def clear_merge_backup(self) -> None:
        shutil.rmtree(self._merge_backup_dir(), ignore_errors=True)

    def _merge_redo_dir(self) -> str:
        return os.path.join(config.get_project_path(self.pid), "merge_redo")

    def clear_merge_redo(self) -> None:
        shutil.rmtree(self._merge_redo_dir(), ignore_errors=True)

    def save_merge_redo(self, kept_scene) -> None:
        """拆开合并之前，记下合并后的这一场，之后可以重做回这一场。"""
        record = self.merge_backup_info()
        if not record or kept_scene.get("id") != record.get("kept_id"):
            return
        folder = self._merge_redo_dir()
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder, exist_ok=True)
        snap = copy.deepcopy(kept_scene)
        for field in ("clip", "clip_audio", "clip_image_last"):
            src = get_file_path(kept_scene, field)
            if src and os.path.isfile(src):
                dst = os.path.join(folder, f"merged_{field}{os.path.splitext(src)[1] or '.bin'}")
                shutil.copy2(src, dst)
                snap[field] = dst
            else:
                snap.pop(field, None)
        payload = {
            "kept_id": record.get("kept_id"),
            "removed_id": record.get("removed_id"),
            "first_index": record.get("first_index"),
            "scene": snap,
        }
        with open(os.path.join(folder, "merge_redo.json"), "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

    def merge_redo_info(self) -> dict | None:
        path = os.path.join(self._merge_redo_dir(), "merge_redo.json")
        if not os.path.isfile(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                record = json.load(f)
        except (OSError, ValueError):
            return None
        if not isinstance(record, dict) or not isinstance(record.get("scene"), dict):
            return None
        return record

    def restore_merge_redo(self) -> int | None:
        """把刚才拆开的两场换回合并后的那一场。成功返回这一场的位置。"""
        record = self.merge_redo_info()
        if not record:
            return None
        kept_id = record.get("kept_id")
        removed_id = record.get("removed_id")
        kept = removed = None
        kept_index = removed_index = None
        for i, scene in enumerate(self.scenes or []):
            if not isinstance(scene, dict):
                continue
            if scene.get("id") == kept_id:
                kept, kept_index = scene, i
            elif scene.get("id") == removed_id:
                removed, removed_index = scene, i
        if kept is None or removed is None or abs(kept_index - removed_index) != 1:
            return None
        first_index = min(kept_index, removed_index)
        first = self.scenes[first_index]
        second = self.scenes[first_index + 1]
        try:
            self.save_merge_backup(kept, removed, kept_index < removed_index, first_index)
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 重做合并前的备份没有做成，这次重做之后不能再拆开：{exc}")
        snap = copy.deepcopy(record["scene"])
        merged = copy.deepcopy(snap)
        for field in ("clip", "clip_audio", "clip_image_last"):
            src = snap.get(field)
            merged.pop(field, None)
            if src and os.path.isfile(src):
                refresh_scene_media(merged, field, os.path.splitext(src)[1] or ".mp4", src, True)
        self.scenes = self.scenes[:first_index] + [merged] + self.scenes[first_index + 2:]
        self.clear_merge_redo()
        self.save_scenes_to_json()
        return first_index

    def restore_merge_backup(self, kept_scene) -> int | None:
        """把合并后的这一场换回合并前的两场。成功返回前一场的位置，否则返回 None。"""
        record = self.merge_backup_info()
        if not record or kept_scene not in self.scenes:
            return None
        if kept_scene.get("id") != record.get("kept_id"):
            return None
        if any(s.get("id") == record.get("removed_id") for s in self.scenes if isinstance(s, dict)):
            return None
        restored = []
        for snap in record["scenes"]:
            scene = copy.deepcopy(snap)
            for field in self._MERGE_BACKUP_FIELDS:
                src = snap.get(field)
                scene.pop(field, None)
                if src and os.path.isfile(src):
                    refresh_scene_media(scene, field, os.path.splitext(src)[1] or ".mp4", src, True)
            restored.append(scene)
        index = self.scenes.index(kept_scene)
        self.replace_scene_with_others(index, restored)
        self.clear_merge_backup()
        return index

    def merge_scene(self, from_index, to_index):
        if not (from_index-to_index==1 or from_index-to_index==-1):
            return False
        if from_index > len(self.scenes) - 1 or from_index < 0:
            return False
        if to_index > len(self.scenes) - 1 or to_index < 0:
            return False

        from_scene = self.scenes[from_index]
        same_main_scenes = self.scenes_in_story(from_scene)
        if len(same_main_scenes) <= 1:
            return False

        to_scene = self.scenes[to_index]

        # 合并会删掉一场，先把两场整份记下来，之后按 ⏱ 可以恢复成合并前的两场。
        try:
            self.save_merge_backup(from_scene, to_scene, from_index < to_index, min(from_index, to_index))
        except Exception as exc:  # noqa: BLE001 备份失败不挡住合并，只是以后恢复不了
            print(f"⚠️ 合并前的备份没有做成，这次合并之后不能恢复：{exc}")
        # 合并以后，保留下来这一场之前的单场备份作废，⏱ 只认合并前的备份。
        for key in ("back", "back_audio", "back_image_last", "back_with",
                    "fwd", "fwd_audio", "fwd_image_last", "fwd_with"):
            from_scene.pop(key, None)
        self.clear_merge_redo()

        speaking = from_scene.get("speak_action", "")
        caption = from_scene.get("caption", "")
        from_scene["speak_action"] = speaking + "  " + to_scene.get("speak_action", "") if ending_punctuation(speaking) else speaking + "... " + to_scene.get("speak_action", "")
        from_scene["caption"] = caption + "  " + to_scene.get("caption", "") if ending_punctuation(caption) else caption + "... " + to_scene.get("caption", "")
        from_scene.pop("voiceover", None)
        # merged_duration = self.find_duration(from_scene) + self.find_duration(to_scene)
        if from_index > to_index:
            audio_list = [get_file_path(to_scene, "clip_audio"), get_file_path(from_scene, "clip_audio")]
            video_list = [get_file_path(to_scene, "clip"), get_file_path(from_scene, "clip")]
        else:
            audio_list = [get_file_path(from_scene, "clip_audio"), get_file_path(to_scene, "clip_audio")]
            video_list = [get_file_path(from_scene, "clip"), get_file_path(to_scene, "clip")]

        same_main_scenes = self.scenes_in_story(from_scene)
        # 保留下来的是 from_scene（与上一场合并时是上一场，与下一场合并时是当前这一场）。
        # 先只合并声音，再用保留下来这一场自己的 clip 图加上合并后的声音重新生成视频，
        # 不去拼接两段旧画面；没有 clip 图时才退回拼接画面。
        merged_audio = self.ffmpeg_audio_processor.concat_audios(audio_list)
        keep_image = get_file_path(from_scene, "clip_image")
        merged_video = None
        if merged_audio and os.path.isfile(merged_audio) and keep_image and os.path.isfile(keep_image):
            try:
                merged_video = self.ffmpeg_processor.image_audio_to_video(keep_image, merged_audio, 1)
            except Exception as exc:  # noqa: BLE001
                print(f"合并后用 clip 图重新生成视频失败，改用拼接：{exc}")
                merged_video = None
            if merged_video and not os.path.isfile(merged_video):
                merged_video = None
        if not merged_video:
            merged_video = self.ffmpeg_processor.concat_videos(video_list, True)
        refresh_scene_media(from_scene, "clip_audio", ".wav", merged_audio)
        refresh_scene_media(from_scene, "clip", ".mp4", merged_video)

        self.release_scene_page_png(to_scene)
        del self.scenes[to_index]
        self.compact_episode_pages(self.scene_group(from_scene))
        return True


    def clone_scene(self, current_index, is_append=False):
        if current_index < 0 or current_index >= len(self.scenes):
            return False

        source = self.scenes[current_index]
        dup = copy.deepcopy(source)
        self._retarget_actor_versions(dup, source)
        if is_append:
            new_scenes = [source, dup]
            self.replace_scene_with_others(current_index+1, new_scenes)
        else:
            new_scenes = [dup, source]
            self.replace_scene_with_others(current_index, new_scenes)
        self.touch_episode_media(self.scene_group(self.scenes[current_index]))


    def replace_scene(self, current_index, new_scene=None):
        if current_index >= len(self.scenes):
            return None

        old_scene = self.scenes[current_index]
        ss = self.scenes_in_story(old_scene)

        if new_scene:
            self.scenes[current_index] = new_scene
        else:
            episode = self.scene_group(old_scene)
            self.release_scene_page_png(old_scene)
            del self.scenes[current_index]
            self.compact_episode_pages(episode)

        if len(ss) == 1:
            return None

        # delete old_scene from ss
        ss.remove(old_scene)
        return ss


    def replace_scene_with_others(self, current_index, new_scenes):
        if current_index < 0 or current_index >= len(self.scenes):
            return False  # invalid index

        # Replace the single item with the list of new scenes
        self.scenes = (
            self.scenes[:current_index] +
            new_scenes +
            self.scenes[current_index + 1:]
        )
        self.save_scenes_to_json()
        return True


    def split_smart_scene(self, current_scene) -> list:
        """将场景按照指定时长分割成多个部分"""
        current_index = None
        for i, scene in enumerate(self.scenes):
            if scene is current_scene:
                current_index = i
                break

        original_audio_clip = get_file_path(current_scene, "clip_audio")
        original_video_clip = get_file_path(current_scene, "clip")
        original_duration = self.find_clip_duration(current_scene)
        if original_duration <= 0 or not original_audio_clip or not original_video_clip:
            return None

        s2v_config = None
        for config in [sd_image_processor.GEN_CONFIG["HS2V"], sd_image_processor.GEN_CONFIG["S2V"], sd_image_processor.GEN_CONFIG["FS2V"]]:
            s2v_config = config.copy()
            s2v_config["section_duration"] = (s2v_config["max_frames"]-4) * 1.0 / s2v_config["frame_rate"]
            if original_duration - s2v_config["section_duration"] <= 0.0:
                current_scene["clip_animation"] = "S2V"
                return [current_scene]

        ss = int(original_duration / s2v_config["section_duration"])
        remain = original_duration - ss * s2v_config["section_duration"]
        if remain > 0.05:
            ss += 1
        
        section_def = []
        for i in range(ss):
            section_def.append(s2v_config.copy())

        if remain > 0.05:
            section_def[-1]["section_duration"] = remain
        else:
            if remain > 0.0:
                section_def[-1]["section_duration"] = section_def[-1]["section_duration"] + remain

        # 获取当前场景的section ID，用于生成新的场景ID
        max_section_id = current_scene["id"]
        current_section = current_scene["id"] // 100
        for s in self.scenes:
            if s["id"] // 100 == current_section and s["id"] > max_section_id:
                max_section_id = s["id"]
        
        # 创建所有新场景的列表
        new_scenes = []
        start_time = 0.0
        for i, sdef in enumerate(section_def):
            if i == 0:
                new_scene = current_scene
            else:
                new_scene = copy.deepcopy(current_scene)

            new_scene["id"] = max_section_id + i + 1
            new_scenes.append(new_scene)

            trimmed_audio = self.ffmpeg_audio_processor.audio_cut_fade(
                original_audio_clip, start_time, sdef["section_duration"], 0, 0, 1.0
            )
            refresh_scene_media(new_scene, "clip_audio", ".wav", trimmed_audio)
            
            trimmed_video = self.ffmpeg_processor.trim_video(
                original_video_clip, start_time=start_time, end_time=start_time + sdef["section_duration"]
            )
            refresh_scene_media(new_scene, "clip", ".mp4", trimmed_video)
            if new_scene is not current_scene:
                self._copy_zero_slots(current_scene, new_scene)
            
            start_time += sdef["section_duration"]
        
        # 使用 replace_scene_with_others 一次性替换原场景
        self.replace_scene_with_others(current_index, new_scenes)
        return new_scenes



    def split_scene_at_position(self, n, position):
        """分离当前场景"""
        if n<0  or n >= len(self.scenes):
            return False

        current_scene = self.scenes[n]

        original_duration = self.find_clip_duration(current_scene)
        if position<=0 or position >= original_duration:
            return False

        original_content = current_scene.get("speak_action", "")
        original_audio_clip = get_file_path(current_scene, "clip_audio")
        original_video_clip = get_file_path(current_scene, "clip")

        # 须用深拷贝：浅拷贝会使两半场景共享嵌套 dict/list，后续任一侧原地修改会污染另一侧，
        # 表现为「别的镜」或后半段 speaking / 其它字段错乱。
        next_scene = copy.deepcopy(current_scene)
        self._retarget_actor_versions(next_scene, current_scene)

        self.replace_scene_with_others(n, [current_scene, next_scene])

        f1st, s2nd = self.ffmpeg_audio_processor.split_audio(original_audio_clip, position)
        refresh_scene_media(current_scene, "clip_audio", ".wav", f1st)
        refresh_scene_media(next_scene, "clip_audio", ".wav", s2nd)

        f1st, s2nd = self.ffmpeg_processor.split_video(original_video_clip, position)
        refresh_scene_media(current_scene, "clip", ".mp4", f1st)
        refresh_scene_media(next_scene, "clip", ".mp4", s2nd)

        # max section id -->  raw_id = int((raw_scene["id"]/100)*100)
        # every 100 is a section of id, so we need to find the max section id out of same section
        max_section_id = current_scene["id"]
        current_section = current_scene["id"] // 100
        for s in self.scenes:
            # 检查是否在同一section
            if s["id"] // 100 != current_section:
                continue
            # 在同一section内，找最大的id
            if s["id"] > max_section_id:
                max_section_id = s["id"]

        current_scene["speak_action"] = original_content  #original_content[:int(len(original_content)*current_ratio)]
        current_scene["id"] = max_section_id + 1
        next_scene["speak_action"] = original_content     #original_content[int(len(original_content)*(1.0-current_ratio)):]
        next_scene["id"] = max_section_id + 2
        self._copy_zero_slots(current_scene, next_scene)

        self.save_scenes_to_json()
        return True

    def _retarget_actor_versions(self, scene: dict, source: dict) -> None:
        """复制或分离出来的新场：每个人物版本号往后加，已启用的肖像拷到新号码。"""
        import config
        import project_manager
        from utility.actor_version import retarget_scene_versions

        try:
            avatar_dir = config.get_project_avatar_path(self.pid)
        except Exception:
            avatar_dir = ""
        retarget_scene_versions(
            self.scenes, scene, copy_from=source, avatar_dir=avatar_dir,
            style=project_manager.current_visual_style(),
        )

    def _copy_zero_slots(self, source: dict, dest: dict) -> None:
        """新场景另存一份和来源相同的 ZERO，不把 ZERO 按时间切开。"""
        if not isinstance(source, dict) or not isinstance(dest, dict) or source is dest:
            return
        for key, ext in (
            ("zero", ".mp4"),
            ("zero_audio", ".wav"),
            ("zero_image", ".webp"),
            ("zero_image_last", ".webp"),
        ):
            path = get_file_path(source, key)
            if path and os.path.isfile(path):
                refresh_scene_media(dest, key, os.path.splitext(path)[1] or ext, path, True)

    def trim_scene_at_position(self, n, position, trim_audio):
        """只留播放位置前面的一段。选音频就切声音、画面不动；不选就切画面，声音再贴回去。"""
        if n < 0 or n >= len(self.scenes):
            return False

        current_scene = self.scenes[n]

        original_duration = self.find_clip_duration(current_scene)
        if position <= 0 or position >= original_duration:
            return False

        original_audio_clip = get_file_path(current_scene, "clip_audio")
        original_video_clip = get_file_path(current_scene, "clip")

        if trim_audio:
            f1st, s2nd = self.ffmpeg_audio_processor.split_audio(original_audio_clip, position)
            olda, original_audio_clip = refresh_scene_media(current_scene, "clip_audio", ".wav", f1st)
            refresh_scene_media(current_scene, "clip", ".mp4", self.ffmpeg_processor.add_audio_to_video(original_video_clip, original_audio_clip))
        else:
            f1st, s2nd = self.ffmpeg_processor.split_video(original_video_clip, position)
            refresh_scene_media(current_scene, "clip", ".mp4", self.ffmpeg_processor.add_audio_to_video(f1st, original_audio_clip, True, "trim"))

        self.save_scenes_to_json()
        return True

    def shift_scene(self, n, m, position, only_audio):
        """分离为n张图片"""
        if n<0  or n > len(self.scenes) or m<0  or m > len(self.scenes):
            return False

        if abs(n-m) != 1:
            return False
        
        current_scene = self.scenes[n]
        next_scene = self.scenes[m]

        original_audio_clip = get_file_path(current_scene, "clip_audio")
        original_video_clip = get_file_path(current_scene, "clip")     
        original_duration = self.ffmpeg_audio_processor.get_duration(original_audio_clip)
        if position<=0 or position >= original_duration:
            return False

        f1sta, s2nda = self.ffmpeg_audio_processor.split_audio(original_audio_clip, position)

        if not only_audio:
            f1st, s2nd = self.ffmpeg_processor.split_video(original_video_clip, position)

        if n < m: 
            refresh_scene_media(current_scene, "clip_audio", ".wav", f1sta)
            mergeda = self.ffmpeg_audio_processor.concat_audios([s2nda, get_file_path(next_scene, "clip_audio")])
            refresh_scene_media(next_scene, "clip_audio", ".wav", mergeda)
            # video
            if not only_audio:
                refresh_scene_media(current_scene, "clip", ".mp4", f1st)
                mergedv = self.ffmpeg_processor.concat_videos([s2nd, get_file_path(next_scene, "clip")], True)
                refresh_scene_media(next_scene, "clip", ".mp4", mergedv)
            else:
                current_video = self.ffmpeg_processor.add_audio_to_video(original_video_clip, current_scene["clip_audio"])
                refresh_scene_media(current_scene, "clip", ".mp4", current_video)

                next_video = self.ffmpeg_processor.add_audio_to_video(get_file_path(next_scene, "clip"), next_scene["clip_audio"])  
                refresh_scene_media(next_scene, "clip", ".mp4", next_video)
        else:
            refresh_scene_media(current_scene, "clip_audio", ".wav", s2nda)
            mergeda = self.ffmpeg_audio_processor.concat_audios([get_file_path(next_scene, "clip_audio"), f1sta])
            refresh_scene_media(next_scene, "clip_audio", ".wav", mergeda)
            # video
            if not only_audio:
                refresh_scene_media(current_scene, "clip", ".mp4", s2nd)
                mergedv = self.ffmpeg_processor.concat_videos([get_file_path(next_scene, "clip"), f1st], True)
                refresh_scene_media(next_scene, "clip", ".mp4", mergedv)
            else:
                current_video = self.ffmpeg_processor.add_audio_to_video(original_video_clip, current_scene["clip_audio"])
                refresh_scene_media(current_scene, "clip", ".mp4", current_video)

                next_video = self.ffmpeg_processor.add_audio_to_video(get_file_path(next_scene, "clip"), next_scene["clip_audio"])  
                refresh_scene_media(next_scene, "clip", ".mp4", next_video)

        self.save_scenes_to_json()

        return True


    def _create_image(self, sd_config, new_image_path, figures, positive, negative, seed):
        if self.ffmpeg_processor.width >= self.ffmpeg_processor.height:
            sd_width, sd_height = 1920, 1080
        else:
            sd_width, sd_height = 1080, 1920

        if sd_config["model"] == "sd":
            image = self.sd_processor.text2Image_sd(
                positive,
                negative, 
                sd_config["url"], 
                sd_config["cfg"], 
                seed or sd_config["seed"], 
                sd_config["steps"], 
                sd_width, 
                sd_height
            )
        elif sd_config["model"] == "banana":
            image = self.sd_processor.text2Image_banana(
                url = sd_config["url"], 
                workflow = sd_config["workflow"],
                positive = positive,
                negative = negative,
                image_list = [figures] if figures else [],
                width = sd_width,
                height = sd_height,
                cfg = sd_config["cfg"],
                seed = seed or sd_config["seed"],
                steps = sd_config["steps"],
            )
            
        # 检查图像生成是否成功
        if image is None:
            print("❌ 图像生成失败，返回 None")
            return
            
        print(f"🔄 缩放图像从 {sd_width}x{sd_height} 到HD尺寸 {self.ffmpeg_processor.width}x{self.ffmpeg_processor.height}")
        hd_image = self.sd_processor.resize_image(image, self.ffmpeg_processor.width, self.ffmpeg_processor.height)
        # Convert back to binary format
        buffer = BytesIO()
        hd_image.save(buffer, format="PNG")
        hd_image_data = buffer.getvalue()

        self.sd_processor.save_image(hd_image_data, new_image_path)


    def _defaults_from_project_config(self):
        """欢迎屏 / 新建项目写入 PROJECT_CONFIG 的 narrator、visual_style，用于场景缺省补全。"""
        narr = config.CHARACTER_PERSON_OPTIONS[0]
        visual_style = config.VISUAL_STYLE_OPTIONS[0]
        try:
            pc = project_manager.PROJECT_CONFIG
            if pc:
                n = pc.get("narrator")
                if n:
                    narr = n
                v = pc.get("visual_style")
                if v:
                    visual_style = v
        except Exception:
            pass
        return narr, visual_style


    def load_scenes(self):
        scenes_file = config.get_scenes_path(self.pid)
        if os.path.exists(scenes_file):
            # 先读取文件到局部变量再赋值，避免先清空 self.scenes 导致在 make_backgroud_medias 期间若触发 save 会覆盖成空列表
            loaded_scenes = []
            try:
                with open(scenes_file, "r", encoding="utf-8") as f:
                    loaded_scenes = json.load(f)
            except json.JSONDecodeError as e:
                bad_copy = scenes_file + f".broken.{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
                try:
                    shutil.copy2(scenes_file, bad_copy)
                    print(
                        f"❌ scenes.json 不是合法 JSON（line {e.lineno} col {e.colno}）：{e.msg}\n"
                        f"   已备份损坏文件到: {bad_copy}\n"
                        f"   请用编辑器打开原文件对照行号修复，或从备份恢复后再启动。"
                    )
                except OSError as copy_err:
                    print(f"❌ scenes.json JSON 解析失败且无法备份: {copy_err}\n   原错误: {e}")
                loaded_scenes = []
            if not isinstance(loaded_scenes, list):
                loaded_scenes = []
            self.scenes = loaded_scenes

            changed = False
            for story_scene in self.scenes:
                if not isinstance(story_scene, dict):
                    continue
                if story_scene.pop("visual_style", None) is not None:
                    changed = True
                if story_scene.pop("title_font", None) is not None:
                    changed = True
                if story_scene.pop("narrator", None) is not None:
                    changed = True
                # 旧项目留下的没用字段：environment 没人读，duration 总能从媒体量出来。
                if story_scene.pop("environment", None) is not None:
                    changed = True
                if story_scene.pop("duration", None) is not None:
                    changed = True
                if not story_scene.get("caption"):
                    story_scene["caption"] = config.get_channel_config(self.channel)["channel_name"]
                    changed = True
            try:
                from utility.speaking_marks import ensure_cover_steps

                if ensure_cover_steps(self.scenes):
                    changed = True
            except Exception as exc:
                print(f"⚠️ 恢复封面步序号失败: {exc}")
            from utility.scene_shot import ensure_scene_shots

            if ensure_scene_shots(self.scenes):  # t440u: 旧项目没有 shot 的场补 "1-1"
                changed = True
            from utility.actor_version import assign_scene_versions

            if assign_scene_versions(self.scenes):
                changed = True
            try:  # t490u: 讲话第一个开口的人改成 <1>、人物名单跟着对调，存进场景（先备份 scenes.json）
                from utility.speaker_order import backup_scenes_file, normalize_scenes

                if normalize_scenes(self.scenes):
                    _bak = backup_scenes_file(scenes_file)
                    if _bak:
                        print(f"人物对位：原 scenes.json 备份在 {_bak}")
                    changed = True
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ 人物对位没做：{exc}")
            if changed:
                self.save_scenes_to_json()
            return

        self.scenes = []

        # t271: 没有有效的场景 JSON 就不建项目（正常入口在打开前已经拦住；这里是最后一道）。
        from utility import story_scenes

        _problem = story_scenes.scene_content_problem(project_manager.PROJECT_CONFIG.get('scene_content'))
        if _problem:
            raise story_scenes.NoValidScenesError(story_scenes.open_message(_problem))

        channel = project_manager.PROJECT_CONFIG.get('channel', 'default')

        self.title = config.get_channel_config(self.channel)["channel_name"]

        scene_content = project_manager.PROJECT_CONFIG.get('scene_content') or []
        scene_list = story_scenes.parse_scene_value(scene_content) or []
        if scene_list:
            if isinstance(scene_list[0], dict):
                self.title = project_manager.caption_from_scene_content_item(scene_list[0])
            for scene_index, scene_item in enumerate(scene_list):
                if isinstance(scene_item, dict):
                    project_manager.normalize_scene_content_item_for_workflow(scene_item)
                self.add_story_scene(scene_index, scene_item, False, is_append=False)
        #else:
        #    stories_template = project_manager.PROJECT_CONFIG.get('channel_template', [])
        #     for story_index, element in enumerate(stories_template):
        #          element["caption"] = config.get_channel_config(channel)["channel_name"]
        #          self.add_story_scene(story_index, element, True, is_append=False)
        for story_scene in self.scenes:
            if not isinstance(story_scene, dict):
                continue
            story_scene.pop("visual_style", None)
            story_scene.pop("title_font", None)
            story_scene.pop("narrator", None)
            if not story_scene.get("caption"):
                story_scene["caption"] = config.get_channel_config(self.channel)["channel_name"]
        try:
            from utility.speaking_marks import ensure_cover_steps

            ensure_cover_steps(self.scenes)
        except Exception as exc:
            print(f"⚠️ 写入封面步序号失败: {exc}")

        # 配图只看生成场景时记下的来源，不按手头材料猜测，也不弹选择窗。
        kind, path = self._story_scene_source()
        self._scene_source_kind = kind
        self._scene_source_path = path
        where = f" ({os.path.basename(path)})" if path else ""
        print(f"SOURCE: scene source = {kind}{where}")
        self._apply_cover_media_to_scenes(scene_list)
        # 故事材料里最上面那份 PDF：第 k 页放进第 k 场。页比场多就丢掉多余的页；场比页多，后面的场不动。
        self._apply_top_pdf_pages_to_scenes()
        # t409u: 场景上记了 ref_images（PDF / 视频配的图）→ 第一张作这一场的图；音频来源接着用它合成 clip
        self._apply_ref_images_to_scenes(kind)
        scenes_now = [s for s in self.scenes if isinstance(s, dict)]
        chosen = self._project_scene_media_path()
        if chosen:
            from utility.scene_media_match import media_kind, scenes_have_complete_times

            chosen_kind = media_kind(chosen)
            if chosen_kind:
                self._scene_source_kind = chosen_kind
                self._scene_source_path = chosen
            cfg = project_manager.PROJECT_CONFIG if isinstance(project_manager.PROJECT_CONFIG, dict) else {}
            need_split = bool(cfg.get("scene_media_equal_split")) or not scenes_have_complete_times(scenes_now)
            if scenes_now and need_split:
                self._assign_equal_scene_times_from_media(scenes_now)
            self._apply_item_media_as_shared_zero()
            self._apply_item_media_as_scene_clips()
        elif kind in (project_manager.SCENE_SOURCE_AUDIO, project_manager.SCENE_SOURCE_VIDEO):
            self._apply_item_media_as_shared_zero()
            self._apply_item_media_as_scene_clips()
        self._copy_item_transcript_to_project()

        self.save_scenes_to_json()

    _SOURCE_AUDIO_EXT = frozenset({
        ".mp3", ".wav", ".wave", ".m4a", ".aac", ".flac", ".ogg", ".oga",
        ".wma", ".opus", ".aiff", ".aif", ".mp2",
    })
    _SOURCE_VIDEO_EXT = frozenset({".mp4", ".m4v", ".mov"})

    def project_source_media_path(self) -> str:
        """项目里保存的原始音频/视频（``source_media`` 记的是 media 下的文件名）。没有就返回空字符串。"""
        cfg = project_manager.PROJECT_CONFIG
        if not isinstance(cfg, dict):
            return ""
        name = os.path.basename(str(cfg.get("source_media") or "").strip())
        if not name:
            return ""
        path = os.path.join(config.get_media_path(self.pid), name)
        return os.path.abspath(path) if os.path.isfile(path) else ""

    def _story_scene_source(self) -> tuple[str, str]:
        """故事行上记下的场景来源和材料路径。没记过的按文字。"""
        cfg = project_manager.PROJECT_CONFIG if isinstance(project_manager.PROJECT_CONFIG, dict) else {}
        kind = str(cfg.get("scene_source") or "").strip()
        path = str(cfg.get("scene_source_path") or "").strip()
        if not kind or not path:
            _list_path, _index, row = project_manager.find_project_topic_list_row(cfg)
            if isinstance(row, dict):
                if not kind:
                    kind = str(row.get("scene_source") or "").strip()
                if not path:
                    path = str(row.get("scene_source_path") or "").strip()
        kind = project_manager.normalize_scene_source(kind) if kind else project_manager.SCENE_SOURCE_TEXT
        if path and not os.path.isfile(path):
            path = ""
        return kind, path

    def _project_scene_media_path(self) -> str:
        """新建项目时对上或用户选中的那份音频/视频。没有就返回空字符串。"""
        cfg = project_manager.PROJECT_CONFIG
        if not isinstance(cfg, dict):
            return ""
        path = str(cfg.get("scene_media_path") or "").strip()
        if path and os.path.isfile(path):
            return os.path.abspath(path)
        return ""

    def _row_media_path(self) -> str:
        """这条列表行上写着的媒体文件。没有文件时返回空字符串。

        新建项目记下了要用的音频或视频时，用那一份。
        场景来源是音频或视频时，用生成场景时记下的那份文件。
        """
        chosen = self._project_scene_media_path()
        if chosen:
            return chosen
        kind = getattr(self, "_scene_source_kind", "")
        path = getattr(self, "_scene_source_path", "") or ""
        if kind in (project_manager.SCENE_SOURCE_AUDIO, project_manager.SCENE_SOURCE_VIDEO) and path and os.path.isfile(path):
            return os.path.abspath(path)
        cfg = project_manager.PROJECT_CONFIG
        if not isinstance(cfg, dict):
            return ""
        _path, _ix, row = project_manager.find_project_topic_list_row(cfg)
        if not isinstance(row, dict):
            return ""
        media = (row.get("media") or "").strip()
        if media and os.path.isfile(media):
            return os.path.abspath(media)
        return ""

    def project_source_transcript_path(self) -> str:
        """项目里保存的文字稿（``source_transcript`` 记的是 media 下的文件名）。没有就返回空字符串。"""
        cfg = project_manager.PROJECT_CONFIG
        if not isinstance(cfg, dict):
            return ""
        name = os.path.basename(str(cfg.get("source_transcript") or "").strip())
        if not name:
            return ""
        path = os.path.join(config.get_media_path(self.pid), name)
        return os.path.abspath(path) if os.path.isfile(path) else ""

    def _copy_item_transcript_to_project(self) -> str:
        """列表行上的文字稿（``transcript``）拷进项目 media 下，并在项目配置 ``source_transcript`` 记下文件名。

        和原始音频/视频一样，项目自己留一份，列表里的原文件以后怎么挪都不影响。
        列表行没有文字稿就什么都不做。返回项目里的文字稿路径，没有就返回空字符串。
        """
        cfg = project_manager.PROJECT_CONFIG
        if not isinstance(cfg, dict):
            return ""
        _path, _ix, row = project_manager.find_project_topic_list_row(cfg)
        listed = ""
        if isinstance(row, dict):
            listed = str(row.get("transcript") or "").strip()
        if not listed or not os.path.isfile(listed):
            # 记录里没有，就看列表媒体旁边有没有同名的 .txt。
            media = self._row_media_path()
            guess = os.path.splitext(media)[0] + ".txt" if media else ""
            listed = guess if guess and os.path.isfile(guess) else ""
        if not listed:
            return self.project_source_transcript_path()
        listed = os.path.abspath(listed)
        # 项目里的文字稿和项目里的原始媒体同名，只是扩展名是 .txt。
        saved_media = os.path.basename(str(cfg.get("source_media") or "").strip())
        if saved_media:
            name = os.path.splitext(saved_media)[0] + ".txt"
        else:
            stem = re.sub(r'[\\/:*?"<>|\s]+', "_", os.path.splitext(os.path.basename(listed))[0]).strip("_") or "transcript"
            name = f"source_{stem}.txt"
        folder = config.get_media_path(self.pid)
        dest = os.path.join(folder, name)
        try:
            os.makedirs(folder, exist_ok=True)
            if os.path.normcase(os.path.abspath(dest)) != os.path.normcase(listed):
                safe_copy_overwrite(listed, dest)
        except OSError as exc:
            print(f"SOURCE: copy transcript failed ({exc})")
            return ""
        old = os.path.basename(str(cfg.get("source_transcript") or "").strip())
        if old and old != name:
            old_path = os.path.join(folder, old)
            if os.path.isfile(old_path):
                safe_remove(old_path)
        if cfg.get("source_transcript") != name:
            cfg["source_transcript"] = name
            try:
                save_project_config()
            except Exception as exc:  # noqa: BLE001
                print(f"SOURCE: save project config failed: {exc}")
        print(f"SOURCE: transcript kept in project: {name}")
        return os.path.abspath(dest)

    def _original_media_path(self) -> str:
        """这个项目的原始音频或视频。

        项目里已经存了一份就用项目里的。还没存，就把列表行上的音频或视频拷进项目
        media 下，并在项目配置 ``source_media`` 里记下文件名。场景上的 start/end
        指的就是这份文件上的位置，列表里的原文件以后怎么挪都不影响。
        纯文字或 PDF 没有原始媒体，返回空字符串。
        """
        saved = self.project_source_media_path()
        if saved:
            return saved
        media = self._row_media_path()
        if not media:
            return ""
        ext = os.path.splitext(media)[1].lower()
        if ext not in self._SOURCE_AUDIO_EXT and ext not in self._SOURCE_VIDEO_EXT:
            return media
        folder = config.get_media_path(self.pid)
        stem = re.sub(r'[\\/:*?"<>|\s]+', "_", os.path.splitext(os.path.basename(media))[0]).strip("_") or "media"
        name = f"source_{stem}{ext}"
        dest = os.path.join(folder, name)
        try:
            os.makedirs(folder, exist_ok=True)
            if os.path.abspath(dest) != media:
                safe_copy_overwrite(media, dest)
        except OSError as exc:
            print(f"SOURCE: copy original media failed ({exc}), use list file")
            return media
        cfg = project_manager.PROJECT_CONFIG
        if isinstance(cfg, dict):
            cfg["source_media"] = name
            try:
                save_project_config()
            except Exception as exc:  # noqa: BLE001
                print(f"SOURCE: save project config failed: {exc}")
        print(f"SOURCE: original media kept in project: {name}")
        self._copy_item_transcript_to_project()
        return os.path.abspath(dest)

    def _apply_item_media_as_shared_zero(self) -> None:
        """新建场景之后：列表上的音频或视频写成所有场景共用的 zero / zero_audio。

        音频先转成内部用的 wav，再用第一条场景的 zero 图和这段音频合成 zero 视频。
        视频直接作为 zero，并从里面抽出 wav 作为 zero_audio，首帧、尾帧作为
        zero_image、zero_image_last。原始媒体先存进项目（见 ``_original_media_path``）。
        """
        media = self._original_media_path()
        if not media or not self.scenes:
            return
        ext = os.path.splitext(media)[1].lower()
        audio_ext = {
            ".mp3", ".wav", ".wave", ".m4a", ".aac", ".flac", ".ogg", ".oga",
            ".wma", ".opus", ".aiff", ".aif", ".mp2",
        }
        video_ext = {".mp4", ".m4v", ".mov"}
        scenes = [s for s in self.scenes if isinstance(s, dict)]
        if not scenes:
            return

        if ext in video_ext:
            wav = self.ffmpeg_audio_processor.extract_audio_from_video(media, "wav")
            if not wav or not os.path.isfile(wav):
                print("ZERO: video has no audio track, skip shared zero")
                return
            self._share_one_media(scenes, "zero_audio", ".wav", wav)
            self._share_one_media(scenes, "zero", ".mp4", media)
            print(f"ZERO: shared video+audio on {len(scenes)} scenes (Frame pictures left alone)")
            return

        if ext not in audio_ext:
            return
        if ext in (".wav", ".wave"):
            wav = media
        else:
            wav = self.ffmpeg_audio_processor.to_wav(media)
        if not wav or not os.path.isfile(wav):
            print("ZERO: audio convert failed, skip shared zero")
            return
        image = self._seed_cover_path(project_manager.PROJECT_CONFIG if isinstance(project_manager.PROJECT_CONFIG, dict) else {})
        if not image:
            image = self.background_image if self.background_image and os.path.isfile(self.background_image) else ""
        if not image or not os.path.isfile(image):
            print("ZERO: no default image, skip shared zero")
            return
        video = self.ffmpeg_processor.image_audio_to_video(image, wav)
        if not video or not os.path.isfile(video):
            print("ZERO: image+audio video failed, skip shared zero")
            return
        self._share_one_media(scenes, "zero_audio", ".wav", wav)
        self._share_one_media(scenes, "zero", ".mp4", video)
        print(f"ZERO: shared default image+audio on {len(scenes)} scenes")

    @staticmethod
    def _share_one_media(scenes, slot, ext, source) -> str:
        """整集共用的背景只存一份。第一场放进项目，其余场景直接指向同一个文件，不再各拷一份。

        Cover-origin scenes keep their own zero_image / zero_image_last (independent
        cover copies); those slots are not shared onto them.
        """
        from utility.scene_image_slots import should_skip_shared_zero_image

        writable = [s for s in scenes if isinstance(s, dict) and not should_skip_shared_zero_image(s, slot)]
        owner = writable[0] if writable else None
        if owner is None:
            return ""
        refresh_scene_media(owner, slot, ext, source, True)
        path = owner.get(slot) or ""
        for scene in writable:
            if scene is not owner:
                scene[slot] = path
        return path

    @staticmethod
    def _scene_time_seconds(value):
        if value is None or isinstance(value, bool):
            return None
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return None
        try:
            return round(float(value), 2)
        except (TypeError, ValueError):
            return None

    def _scenes_have_no_media_times(self, scenes) -> bool:
        """每一场都没有 start、也没有 end。"""
        for scene in scenes or []:
            if not isinstance(scene, dict):
                continue
            if self._scene_time_seconds(scene.get("start")) is not None:
                return False
            if self._scene_time_seconds(scene.get("end")) is not None:
                return False
        return True

    def _assign_equal_scene_times_from_media(self, scenes) -> bool:
        """场景没有时间时，按媒体时长和场数等分，写入 start / end。"""
        media = self._original_media_path()
        if not media or not scenes:
            return False
        duration = float(
            self.ffmpeg_processor.get_duration(media)
            or self.ffmpeg_audio_processor.get_duration(media)
            or 0.0
        )
        if duration <= 0.05:
            print("CLIP: media has no duration, skip equal scene times")
            return False
        count = len(scenes)
        last_end = round(duration, 2)
        for index, scene in enumerate(scenes):
            start = round(index * duration / count, 2)
            end = last_end if index == count - 1 else round((index + 1) * duration / count, 2)
            if end <= start:
                end = round(min(duration, start + 0.01), 2)
            scene["start"] = start
            scene["end"] = end
        print(f"CLIP: equal split {count} scenes across {last_end:.2f}s")
        return True

    def _apply_item_media_as_scene_clips(self) -> None:
        """场景上有 start 时，按原媒体的起止把每一场切成自己的 clip。

        视频：切出的一段就是 clip，抽出的声音是 clip_audio。首帧不写入 clip_image
        （故事窗、变换、拷贝来的图本来就是高分辨率）。尾帧写入 clip_image_last，导入时不增强。
        音频：按同样的起止切出 clip_audio，再用这一场
        已有的 clip_image 和这段声音合成 clip。最后一场从它的 start 接到媒体结尾。
        start/end 是项目里保存的那份原始媒体上的位置。
        """
        media = self._original_media_path()
        scenes = [s for s in (self.scenes or []) if isinstance(s, dict)]
        if not media or not scenes:
            return
        if not any(self._scene_time_seconds(s.get("start")) is not None for s in scenes):
            return
        ext = os.path.splitext(media)[1].lower()
        video_ext = {".mp4", ".m4v", ".mov"}
        audio_ext = {
            ".mp3", ".wav", ".wave", ".m4a", ".aac", ".flac", ".ogg", ".oga",
            ".wma", ".opus", ".aiff", ".aif", ".mp2",
        }
        is_video = ext in video_ext
        is_audio = ext in audio_ext
        if not is_video and not is_audio:
            return
        fp = self.ffmpeg_processor
        fa = self.ffmpeg_audio_processor
        duration = float(fp.get_duration(media) or fa.get_duration(media) or 0.0)
        if duration <= 0.05:
            print("CLIP: media has no duration, skip scene cuts")
            return
        full_wav = media
        if is_audio and ext not in (".wav", ".wave"):
            full_wav = fa.to_wav(media) or ""
            if not full_wav or not os.path.isfile(full_wav):
                print("CLIP: audio convert failed, skip scene cuts")
                return
        last = len(scenes) - 1
        written = 0
        reused = 0
        # 相同起止只编码一次。后面落到同一段的场景直接拷这份结果。
        span_ready = {}
        for index, scene in enumerate(scenes):
            start = self._scene_time_seconds(scene.get("start"))
            if start is None:
                continue
            print(f"CLIP: scene {index + 1}/{len(scenes)} (start {start:.2f})", flush=True)
            if index == last:
                end = round(duration, 2)
            else:
                end = self._scene_time_seconds(scene.get("end"))
                if end is None:
                    nxt = self._scene_time_seconds(scenes[index + 1].get("start"))
                    end = nxt
            if end is None:
                continue
            start = max(0.0, min(start, duration))
            end = max(start, min(end, duration))
            if end - start <= 0.01:
                continue
            key = (round(start, 2), round(end, 2))
            ready = span_ready.get(key)
            if ready:
                for slot, ext, src in ready:
                    if src and os.path.isfile(src):
                        refresh_scene_media(scene, slot, ext, src, True)
                reused += 1
                written += 1
                continue
            if is_video:
                trimmed = fp.trim_video(media, start, end)
                if not trimmed or not os.path.isfile(trimmed):
                    print(f"CLIP: video cut failed at {start:.2f}")
                    continue
                refresh_scene_media(scene, "clip", ".mp4", trimmed, True)
                made = [("clip", ".mp4", trimmed)]
                wav = fa.extract_audio_from_video(trimmed, "wav")
                if wav and os.path.isfile(wav):
                    refresh_scene_media(scene, "clip_audio", ".wav", wav, True)
                    made.append(("clip_audio", ".wav", wav))
                last_frame = fp.extract_frame(trimmed, False)
                if last_frame and os.path.isfile(last_frame):
                    refresh_scene_media(scene, "clip_image_last", ".webp", last_frame, True)
                    made.append(("clip_image_last", ".webp", last_frame))
                span_ready[key] = made
                written += 1
                continue
            piece = fa.audio_cut_fade(full_wav, start, end - start)
            if not piece or not os.path.isfile(piece):
                print(f"CLIP: audio cut failed at {start:.2f}")
                continue
            refresh_scene_media(scene, "clip_audio", ".wav", piece, True)
            made = [("clip_audio", ".wav", piece)]
            image = get_file_path(scene, "clip_image") or ""
            if not image or not os.path.isfile(image):
                image = self.background_image if self.background_image and os.path.isfile(self.background_image) else ""
            if image and os.path.isfile(image):
                video = fp.image_audio_to_video(image, piece)
                if video and os.path.isfile(video):
                    refresh_scene_media(scene, "clip", ".mp4", video, True)
                    made.append(("clip", ".mp4", video))
            else:
                print(f"CLIP: no clip image for scene {index + 1}")
            span_ready[key] = made
            written += 1
        if written:
            print(f"CLIP: cut {len(span_ready)} spans for {written} scenes, reused {reused}")


    def _pdf_pages_to_images(self, pdf_path: str, out_dir: str | None = None, start_number: int = 1) -> list[str]:
        """用 PyMuPDF 将 PDF 每页渲成 WebP，返回按页序的绝对路径列表。"""
        import fitz  # PyMuPDF
        import tempfile
        from PIL import Image

        pdf_path = (pdf_path or "").strip()
        if not pdf_path or not os.path.isfile(pdf_path):
            return []
        media_dir = config.get_media_path(self.pid)
        os.makedirs(media_dir, exist_ok=True)
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
            dest_dir = out_dir
        else:
            dest_dir = tempfile.mkdtemp(prefix="slide_pdf_", dir=media_dir)
        paths: list[str] = []
        try:
            doc = fitz.open(pdf_path)
        except Exception as e:
            print(f"❌ 打开 PDF 失败: {pdf_path} — {e}")
            return []
        try:
            zoom = fitz.Matrix(2, 2)
            for i in range(len(doc)):
                page = doc.load_page(i)
                pix = page.get_pixmap(matrix=zoom, alpha=False)
                out_path = os.path.join(dest_dir, f"{int(start_number) + i}.webp")
                mode = "RGB" if pix.n >= 3 else "L"
                Image.frombytes(mode, (pix.width, pix.height), pix.samples).save(
                    out_path, "WEBP", quality=_PAGE_WEBP_QUALITY, method=4
                )
                paths.append(os.path.abspath(out_path))
        finally:
            doc.close()
        return paths

    def _episode_number(self, name: str) -> int | None:
        name = (name or "").strip()
        if name.isdigit():
            return int(name)
        match = re.fullmatch(r"group(\d+)", name, re.I)
        if match:
            return int(match.group(1))
        return None

    def scene_group(self, scene) -> str:
        """场景所属 episode。没写 episode 的场景算第 1 集。"""
        if not isinstance(scene, dict):
            return ""
        name = str(scene.get("episode") or "").strip()
        if name:
            num = self._episode_number(name)
            return str(num) if num is not None else name
        legacy = str(scene.get("group") or "").strip()
        num = self._episode_number(legacy)
        if num is not None:
            return str(num)
        return "1"

    def _used_group_numbers(self) -> set[int]:
        used: set[int] = set()
        bare = False
        for scene in self.scenes or []:
            if not isinstance(scene, dict):
                continue
            episode = str(scene.get("episode") or "").strip()
            legacy = str(scene.get("group") or "").strip()
            if not episode and not legacy:
                bare = True
                continue
            num = self._episode_number(episode or legacy)
            if num is not None:
                used.add(num)
        if bare:
            used.add(1)
        media_dir = config.get_media_path(self.pid)
        if os.path.isdir(media_dir):
            for name in os.listdir(media_dir):
                if not os.path.isdir(os.path.join(media_dir, name)):
                    continue
                num = self._episode_number(name)
                if num is not None:
                    used.add(num)
        return used

    def next_group_name(self) -> str:
        """新集号 = 所有用过的集号（场景 + media/ 下的数字文件夹）最大值 + 1。不补空号，集号一旦用过就不再变。"""
        used = self._used_group_numbers()
        n = (max(used) if used else 0) + 1
        media_dir = config.get_media_path(self.pid)
        while os.path.exists(os.path.join(media_dir, str(n))):
            n += 1
        return str(n)

    # ---- 显示用：集在 scenes.json 里的先后位置（集号只是身份 / 文件夹名，不一定连续）----
    def episode_order(self) -> list[str]:
        """各集按 scenes.json 里第一次出现的顺序。"""
        order: list[str] = []
        for sc in self.scenes or []:
            if isinstance(sc, dict):
                g = self.scene_group(sc)
                if g and g not in order:
                    order.append(g)
        return order

    def episode_position(self, episode: str) -> int:
        """这一集在 scenes.json 顺序里是第几集（从 1 起）；找不到返回 0。"""
        order = self.episode_order()
        ep = str(episode or "").strip()
        return order.index(ep) + 1 if ep in order else 0

    def episode_label(self, episode: str, *, short: bool = False, always_id: bool = False) -> str:
        """界面上的集名：位置和集号一样时「第N集」，不一样时「第N集（#集号）」。short=True 不带「第…集」。
        always_id=True 时总带集号（「本集内容」旁的标签用）。"""
        ep = str(episode or "").strip()
        pos = self.episode_position(ep)
        if not pos:
            return f"#{ep or '-'}" if short else f"第 #{ep or '-'} 集"
        if str(pos) == ep and not always_id:
            return str(pos) if short else f"第{pos}集"
        return f"{pos}（#{ep}）" if short else f"第{pos}集（#{ep}）"

    def episode_groups_from(self, scene) -> list[str]:
        """从 ``scene`` 所在的集起，到项目最后一集，按 scenes.json 里各集第一次出现的顺序。"""
        start = self.scene_group(scene) if isinstance(scene, dict) else ""
        order: list[str] = []
        for s in self.scenes or []:
            if isinstance(s, dict):
                g = self.scene_group(s)
                if g and g not in order:
                    order.append(g)
        if start not in order:
            return [start] if start else []
        return order[order.index(start):]

    def scenes_from_episode_to_end(self, scene) -> tuple[list, list]:
        """本集到结束：本集和后面各集的全部场景（按集，再按场景顺序），以及每一场所属的集名。"""
        scenes: list = []
        groups: list = []
        for g in self.episode_groups_from(scene):
            for i in self.group_scene_indices(g):
                scenes.append(self.scenes[i])
                groups.append(g)
        return scenes, groups

    def group_scene_indices(self, group_name: str) -> list[int]:
        group_name = (group_name or "").strip() or "1"
        return [
            i
            for i, scene in enumerate(self.scenes or [])
            if isinstance(scene, dict) and self.scene_group(scene) == group_name
        ]

    def next_scene_id(self) -> int:
        highest = 0
        for scene in self.scenes or []:
            if not isinstance(scene, dict):
                continue
            try:
                highest = max(highest, int(scene.get("id") or 0))
            except (TypeError, ValueError):
                continue
        return highest + 1

    def split_pdf_to_staging(self, pdf_path: str, folder: str = "") -> tuple[str, list[str]]:
        """PDF 拆成页图放进临时目录 D:\\AI_MEDIA\\working\\pdf_pages\\<PDF 名>\\（每次先清空）。

        这里只供预览；分配给场景时才复制进项目 media/<集>/（见 stage_page_into_episode）。
        同名 PDF 再导入就重用（覆盖）同一个文件夹，导入记录随之更新。``folder`` 给了就拆到那里（重新拆旧记录用）。
        """
        folder = folder or os.path.join(PDF_STAGING_ROOT, _safe_stem(pdf_path))
        if os.path.isdir(folder):
            shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder, exist_ok=True)
        pages = self._pdf_pages_to_images(pdf_path, out_dir=folder, start_number=1)
        return folder, pages

    def episode_next_page_base(self, group_name: str) -> int:
        """media/<集>/ 里已有页图的最大编号（新页从它 +1 开始，同旧的拆页编号）。"""
        folder = os.path.join(config.get_media_path(self.pid), (group_name or "").strip() or "1")
        highest = 0
        if os.path.isdir(folder):
            for name in os.listdir(folder):
                stem, ext = os.path.splitext(name)
                if stem.isdigit() and ext.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                    highest = max(highest, int(stem))
        return highest

    def stage_page_into_episode(self, staged_path: str, group_name: str, page_no: int) -> str:
        """把临时目录里的一页复制成 media/<集>/<page_no>.<ext>（覆盖），返回新路径。"""
        group_name = (group_name or "").strip() or "1"
        folder = os.path.join(config.get_media_path(self.pid), group_name)
        os.makedirs(folder, exist_ok=True)
        ext = os.path.splitext(staged_path)[1].lower() or ".webp"
        dest = os.path.join(folder, f"{int(page_no)}{ext}")
        if os.path.abspath(dest) != os.path.abspath(staged_path):
            shutil.copy2(staged_path, dest)
        return os.path.abspath(dest)

    # ---- 每集 PDF 导入记录 -------------------------------------------------------------
    def pdf_import_history_path(self, episode: str) -> str:
        return os.path.join(self.episode_media_dir(episode), PDF_IMPORT_HISTORY_NAME)

    def pdf_import_history(self, episode: str) -> list[dict]:
        """这一集导入过的 PDF，新的在前。读不到就是空列表。"""
        path = self.pdf_import_history_path(episode)
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return []
        items = data.get("imports") if isinstance(data, dict) else data
        return [e for e in (items or []) if isinstance(e, dict) and e.get("split_dir")]

    def _save_pdf_import_history(self, episode: str, items: list[dict]) -> None:
        path = self.pdf_import_history_path(episode)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        part = path + ".part"
        with open(part, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "imports": items[:PDF_IMPORT_HISTORY_CAP]}, f, ensure_ascii=False, indent=2)
        os.replace(part, path)

    @staticmethod
    def _same_dir(a: str, b: str) -> bool:
        return os.path.normcase(os.path.abspath(a or "")) == os.path.normcase(os.path.abspath(b or ""))

    def record_pdf_import(self, episode: str, pdf_path: str, split_dir: str, page_count: int, origin: str) -> dict:
        """记一次拆页导入：同一个拆页文件夹只留一条（更新并移到最前），最多 PDF_IMPORT_HISTORY_CAP 条。"""
        entry = {
            "pdf_name": os.path.basename(pdf_path or ""),
            "pdf_stem": os.path.splitext(os.path.basename(pdf_path or ""))[0],
            "source_path": os.path.abspath(pdf_path) if pdf_path else "",
            "split_dir": os.path.abspath(split_dir),
            "page_count": int(page_count or 0),
            "imported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "origin": origin or "drop",
        }
        items = [e for e in self.pdf_import_history(episode) if not self._same_dir(e.get("split_dir"), split_dir)]
        items.insert(0, entry)
        self._save_pdf_import_history(episode, items)
        return entry

    @staticmethod
    def staged_page_paths(folder: str) -> list[str]:
        """拆页文件夹里按页码排好的图（文件名是数字）。"""
        if not folder or not os.path.isdir(folder):
            return []
        names = [
            n for n in os.listdir(folder)
            if os.path.splitext(n)[0].isdigit() and os.path.splitext(n)[1].lower() in (".webp", ".png", ".jpg", ".jpeg")
        ]
        return [os.path.join(folder, n) for n in sorted(names, key=lambda n: int(os.path.splitext(n)[0]))]

    def ensure_pdf_import_pages(self, episode: str, entry: dict) -> tuple[list[str], str]:
        """打开一条导入记录：文件夹在就用；不在（或空）而原 PDF 还在就重新拆；都不在返回 ([], "missing")。

        第二个值："ok" / "resplit" / "missing"。重新拆后更新记录里的页数（不改导入时间和顺序）。
        """
        folder = entry.get("split_dir") or ""
        pages = self.staged_page_paths(folder)
        if pages:
            return pages, "ok"
        src = entry.get("source_path") or ""
        if not src or not os.path.isfile(src):
            return [], "missing"
        folder, pages = self.split_pdf_to_staging(src, folder=folder)
        items = self.pdf_import_history(episode)
        for e in items:
            if self._same_dir(e.get("split_dir"), folder):
                e["page_count"] = len(pages)
        self._save_pdf_import_history(episode, items)
        entry["page_count"] = len(pages)
        return list(pages), "resplit"

    def export_pdf_pages_to_group(self, pdf_path: str, group_name: str) -> tuple[str, list[str]]:
        """把 PDF 每一页渲成 webp，接在这一集图片库已有的最大编号后面。

        图片库只增不减：不删、不覆盖已有的图。返回的是这次新拆出来的页。
        """
        group_name = (group_name or "").strip() or "1"
        folder = os.path.join(config.get_media_path(self.pid), group_name)
        os.makedirs(folder, exist_ok=True)
        highest = 0
        for name in os.listdir(folder):
            stem, ext = os.path.splitext(name)
            if stem.isdigit() and ext.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                highest = max(highest, int(stem))
        pages = self._pdf_pages_to_images(pdf_path, out_dir=folder, start_number=highest + 1)
        return folder, pages

    def fit_group_to_page_count(self, group_name: str, page_count: int, mode: str) -> tuple[int, int]:
        """按选定页数调整这个 group 的场景数。extend 复制最后一场；trim 删掉多出来的场。"""
        added = 0
        removed = 0
        page_count = max(0, int(page_count))
        if mode in ("extend", "match"):
            while len(self.group_scene_indices(group_name)) < page_count:
                indices = self.group_scene_indices(group_name)
                if not indices:
                    break
                last_i = indices[-1]
                dup = copy.deepcopy(self.scenes[last_i])
                dup["id"] = self.next_scene_id()
                dup.pop("episode_page", None)
                dup.pop("group_page", None)
                self.scenes.insert(last_i + 1, dup)
                added += 1
        if mode in ("trim", "match") and page_count >= 1:
            while len(self.group_scene_indices(group_name)) > page_count:
                indices = self.group_scene_indices(group_name)
                del self.scenes[indices[-1]]
                removed += 1
        return added, removed

    def _episode_png_paths(self, episode: str) -> list[str]:
        """这一集里按页码排好的页面图。同一页有 webp 时用 webp，否则用 jpg。"""
        folder = os.path.join(config.get_media_path(self.pid), episode)
        if not os.path.isdir(folder):
            return []
        rank = {".webp": 0, ".jpg": 1, ".jpeg": 1, ".png": 2}
        best: dict[int, tuple[int, str]] = {}
        for name in os.listdir(folder):
            stem, ext = os.path.splitext(name)
            ext = ext.lower()
            if ext not in rank or not stem.isdigit():
                continue
            n = int(stem)
            path = os.path.join(folder, name)
            prev = best.get(n)
            if prev is None or rank[ext] < prev[0]:
                best[n] = (rank[ext], path)
        return [best[n][1] for n in sorted(best)]

    def episode_media_dir(self, episode: str) -> str:
        return os.path.join(config.get_media_path(self.pid), (episode or "").strip() or "1")

    def touch_episode_media(self, episode: str) -> None:
        """改这一集页面文件夹的修改时间。拷集用它和 PDF 的时间判断要不要重做。"""
        folder = self.episode_media_dir(episode)
        if not os.path.isdir(folder):
            return
        now = time.time()
        os.utime(folder, (now, now))

    def write_scene_page_png(
        self,
        scene: dict,
        image_path: str,
        *,
        force_new_page: bool = False,
        tag_scene: bool = True,
    ) -> None:
        """把这张图加进这一集的图片库（接在最大编号后面，不覆盖已有的图）。

        tag_scene 为 False 时只把图放进库里，不改这一场记的页码（例如结束图）。
        """
        from PIL import Image

        if not isinstance(scene, dict) or not image_path or not os.path.isfile(image_path):
            return
        episode = self.scene_group(scene)
        folder = self.episode_media_dir(episode)
        os.makedirs(folder, exist_ok=True)
        page = None
        if not tag_scene:
            force_new_page = True
        if not force_new_page:
            try:
                page = int(scene.get("episode_page") or 0)
            except (TypeError, ValueError):
                page = None
            if page is not None and page <= 0:
                page = None
        if page is not None:
            # 图片库里已有这个编号的图就不覆盖，改成接在最大编号后面存成新的一页。
            for ext in (".webp", ".jpg", ".jpeg", ".png"):
                if os.path.isfile(os.path.join(folder, f"{page}{ext}")):
                    page = None
                    break
        if page is None:
            used: set[int] = set()
            for path in self._episode_png_paths(episode):
                used.add(int(os.path.splitext(os.path.basename(path))[0]))
            for other in self.scenes:
                if not isinstance(other, dict) or self.scene_group(other) != episode:
                    continue
                try:
                    n = int(other.get("episode_page") or 0)
                except (TypeError, ValueError):
                    n = 0
                if n > 0:
                    used.add(n)
            page = (max(used) if used else 0) + 1
            if tag_scene:
                scene["episode_page"] = page
        dest = os.path.join(folder, f"{page}.webp")
        if os.path.splitext(image_path)[1].lower() == ".webp":
            if os.path.abspath(image_path) != os.path.abspath(dest):
                shutil.copy2(image_path, dest)
        else:
            with Image.open(image_path) as im:
                rgb = im.convert("RGB")
                rgb.save(dest, "WEBP", quality=_PAGE_WEBP_QUALITY, method=4)
        for old_ext in (".png", ".jpg", ".jpeg"):
            old = os.path.join(folder, f"{page}{old_ext}")
            if os.path.isfile(old) and os.path.abspath(old) != os.path.abspath(dest):
                try:
                    os.remove(old)
                except OSError:
                    pass
        if tag_scene:
            scene["episode"] = episode
            scene["episode_pdf"] = f"{episode}.pdf"
        self.touch_episode_media(episode)

    def release_scene_page_png(self, scene: dict) -> None:
        """删场景时不再删图：这一集的图片是个库，图一直留着，可以再分给别的场景。"""
        if not isinstance(scene, dict):
            return
        self.touch_episode_media(self.scene_group(scene))
        return
        episode = self.scene_group(scene)
        try:
            page = int(scene.get("episode_page") or 0)
        except (TypeError, ValueError):
            page = 0
        if page > 0:
            still_used = False
            for other in self.scenes:
                if other is scene or not isinstance(other, dict):
                    continue
                if self.scene_group(other) != episode:
                    continue
                try:
                    other_page = int(other.get("episode_page") or 0)
                except (TypeError, ValueError):
                    other_page = 0
                if other_page == page:
                    still_used = True
                    break
            if not still_used:
                for ext in (".jpg", ".jpeg", ".png", ".webp"):
                    path = os.path.join(self.episode_media_dir(episode), f"{page}{ext}")
                    if os.path.isfile(path):
                        try:
                            os.remove(path)
                        except OSError:
                            pass
        self.touch_episode_media(episode)

    def compact_episode_pages(self, episode: str) -> None:
        """页码和场数没有关系：这一集的图片是个库，页码有空洞没关系，不再改名也不删图。"""
        return
        episode = (episode or "").strip() or "1"
        scenes = [
            s for s in self.scenes or []
            if isinstance(s, dict) and self.scene_group(s) == episode
        ]
        order: list[int] = []
        for scene in scenes:
            try:
                page = int(scene.get("episode_page") or 0)
            except (TypeError, ValueError):
                page = 0
            if page > 0 and page not in order:
                order.append(page)
        if not order:
            return
        folder = self.episode_media_dir(episode)
        file_nums: list[int] = []
        if os.path.isdir(folder):
            for name in os.listdir(folder):
                stem, ext = os.path.splitext(name)
                if ext.lower() in (".webp", ".jpg", ".jpeg", ".png") and stem.isdigit():
                    file_nums.append(int(stem))
        file_nums = sorted(set(file_nums))
        # PDF 的页数可以比场景多。有页面图没被任何场景用到时不整理，免得改名时把它们盖掉。
        if any(n not in order for n in file_nums):
            return
        dense = file_nums == list(range(1, len(file_nums) + 1))
        if dense and all(old == new for new, old in enumerate(order, start=1)):
            return
        mapping = {old: new for new, old in enumerate(order, start=1)}
        if all(old == new for old, new in mapping.items()):
            return
        pending: list[tuple[str, str]] = []
        for old, new in mapping.items():
            if old == new:
                continue
            for ext in (".webp", ".jpg", ".jpeg", ".png"):
                src = os.path.join(folder, f"{old}{ext}")
                if not os.path.isfile(src):
                    continue
                tmp = os.path.join(folder, f".renum_{old}{ext}")
                os.replace(src, tmp)
                pending.append((tmp, os.path.join(folder, f"{new}{ext}")))
        for tmp, dest in pending:
            if os.path.isfile(dest):
                try:
                    os.remove(dest)
                except OSError:
                    pass
            os.replace(tmp, dest)
        changed = False
        for scene in scenes:
            try:
                page = int(scene.get("episode_page") or 0)
            except (TypeError, ValueError):
                continue
            new = mapping.get(page)
            if new and new != page:
                scene["episode_page"] = new
                changed = True
        if changed:
            self.save_scenes_to_json()
        self.touch_episode_media(episode)

    _SCENE_PICTURE_KEYS = (
        "clip_image",
        "clip_image_last",
        "narration_image",
        "narration_image_last",
        "zero_image",
        "zero_image_last",
    )

    def copy_scene_pictures(self, source: dict, dup: dict) -> None:
        """新场景另存本场各槽位的图，并在本集文件夹里另占一页 webp。别的场景页码不动。"""
        if not isinstance(source, dict) or not isinstance(dup, dict):
            return
        from utility.scene_image_slots import COVER_ORIGIN_KEY, mark_cover_origin, scene_has_frozen_zero_last

        restore_cover_origin = scene_has_frozen_zero_last(source) or scene_has_frozen_zero_last(dup)
        dup.pop(COVER_ORIGIN_KEY, None)
        for key in self._SCENE_PICTURE_KEYS:
            path = source.get(key)
            if not isinstance(path, str) or not path or not os.path.isfile(path):
                continue
            ext = os.path.splitext(path)[1] or ".webp"
            refresh_scene_media(dup, key, ext, path, True)
        if restore_cover_origin:
            mark_cover_origin(dup)
        self._attach_new_episode_page(source, dup)

    _INSERTED_MEDIA_KEYS = (
        ("clip", ".mp4"),
        ("clip_audio", ".wav"),
        ("narration", ".mp4"),
        ("narration_audio", ".wav"),
        ("zero", ".mp4"),
        ("zero_audio", ".wav"),
    )

    @staticmethod
    def _existing_media_path(scene: dict, key: str) -> str:
        if not isinstance(scene, dict):
            return ""
        path = scene.get(key)
        if isinstance(path, str) and path and os.path.isfile(path):
            return path
        return ""

    def _copy_media_slot(self, dup: dict, key: str, src: str, default_ext: str) -> None:
        if not src:
            dup.pop(key, None)
            return
        ext = os.path.splitext(src)[1] or default_ext
        refresh_scene_media(dup, key, ext, src, True)

    def clone_scene(self, index: int):
        """t459u: 场景分合「克隆本场」：深拷贝这一场插在它后面，新 id；画面 / 声音 / 图片都另存新文件，
        两场以后各改各的。成功返回新场景（还没存盘，调用方 save_scenes_to_json）。"""
        from utility.scene_clone import clone_scene_at, copy_other_scene_media

        if not (0 <= int(index) < len(self.scenes or [])):
            return None
        source = self.scenes[index]

        def _media(dup, src):
            self.copy_inserted_scene_media(dup, src, bridge=False)  # 视频 / 音频 / 各槽位图 + 本集另占一页
            copy_other_scene_media(src, dup)  # 其余还指着原场景文件的槽位（如 clip_left / clip_right）

        return clone_scene_at(
            self.scenes, index, first_id=self.max_id(source) + 1,
            copy_media=_media, retarget=self._retarget_actor_versions,
        )

    def copy_inserted_scene_media(
        self,
        dup: dict,
        current: dict,
        *,
        earlier: dict | None = None,
        later: dict | None = None,
        bridge: bool = False,
    ) -> None:
        """声音和视频只从当前这场另存一份。

        两边都有场景时，起始图用前一场的尾图，尾图用后一场的起始图。
        缺一边时，图片也整份从当前这场拷贝。页图按新场景的起始图另占一页。
        """
        if not isinstance(dup, dict) or not isinstance(current, dict):
            return
        from utility.scene_image_slots import COVER_ORIGIN_KEY, mark_cover_origin, scene_has_frozen_zero_last

        # Bridge last frames come from a neighbor, not the frozen original cover.
        restore_cover_origin = (not bridge) and (
            scene_has_frozen_zero_last(current) or scene_has_frozen_zero_last(dup)
        )
        dup.pop(COVER_ORIGIN_KEY, None)
        for key, ext in self._INSERTED_MEDIA_KEYS:
            self._copy_media_slot(dup, key, self._existing_media_path(current, key), ext)
        tracks = ("clip", "narration", "zero")
        if not bridge:
            for key in self._SCENE_PICTURE_KEYS:
                self._copy_media_slot(dup, key, self._existing_media_path(current, key), ".webp")
            self._attach_new_episode_page(current, dup)
            if restore_cover_origin:
                mark_cover_origin(dup)
            return
        for track in tracks:
            start_key = f"{track}_image"
            last_key = f"{track}_image_last"
            start_src = ""
            if earlier is not None:
                start_src = self._existing_media_path(earlier, last_key) or self._existing_media_path(earlier, start_key)
            start_src = start_src or self._existing_media_path(current, start_key)
            last_src = ""
            if later is not None:
                last_src = self._existing_media_path(later, start_key) or self._existing_media_path(later, last_key)
            last_src = last_src or self._existing_media_path(current, last_key)
            self._copy_media_slot(dup, start_key, start_src, ".webp")
            self._copy_media_slot(dup, last_key, last_src, ".webp")
        dup.pop("episode_page", None)
        page_src = self._existing_media_path(dup, "clip_image")
        if page_src:
            self.write_scene_page_png(dup, page_src, force_new_page=True)
        else:
            self._attach_new_episode_page(current, dup)

    def _attach_new_episode_page(self, source: dict, dup: dict) -> None:
        """按场景上记的页码找到这一页，拷成新页，只写到新场景。不改别的场景，也不按文件名重排。"""
        episode = self.scene_group(source)
        dup["episode"] = episode
        dup["episode_pdf"] = source.get("episode_pdf") or f"{episode}.pdf"
        dup.pop("group", None)
        dup.pop("group_page", None)
        dup.pop("group_pdf", None)
        try:
            page = int(source.get("episode_page") or 0)
        except (TypeError, ValueError):
            page = 0
        folder = self.episode_media_dir(episode)
        os.makedirs(folder, exist_ok=True)
        used: set[int] = set()
        for other in self.scenes or []:
            if other is dup or not isinstance(other, dict):
                continue
            if self.scene_group(other) != episode:
                continue
            try:
                n = int(other.get("episode_page") or 0)
            except (TypeError, ValueError):
                n = 0
            if n > 0:
                used.add(n)
        if os.path.isdir(folder):
            for name in os.listdir(folder):
                stem, ext = os.path.splitext(name)
                if ext.lower() in (".webp", ".jpg", ".jpeg", ".png") and stem.isdigit():
                    used.add(int(stem))
        new_page = (max(used) if used else 0) + 1
        src = None
        if page > 0:
            for ext in (".webp", ".png", ".jpg", ".jpeg"):
                candidate = os.path.join(folder, f"{page}{ext}")
                if os.path.isfile(candidate):
                    src = candidate
                    break
        if src is None:
            for key in ("clip_image", "narration_image", "zero_image"):
                path = source.get(key)
                if isinstance(path, str) and path and os.path.isfile(path):
                    src = path
                    break
        if not src:
            dup.pop("episode_page", None)
            return
        dup["episode_page"] = new_page
        self.write_scene_page_png(dup, src)

    def insert_copied_episode_page(self, source: dict, dup: dict) -> None:
        """拷贝场景后，副本占用下一页，后面的页码和页面文件都顺延，并复制这一页的图。"""
        if not isinstance(source, dict) or not isinstance(dup, dict):
            return
        episode = self.scene_group(source)
        try:
            page = int(source.get("episode_page") or 0)
        except (TypeError, ValueError):
            page = 0
        if page <= 0:
            dup.pop("episode_page", None)
            return
        new_page = page + 1
        folder = self.episode_media_dir(episode)
        highest = page
        for scene in self.scenes or []:
            if scene is dup or not isinstance(scene, dict) or self.scene_group(scene) != episode:
                continue
            try:
                n = int(scene.get("episode_page") or 0)
            except (TypeError, ValueError):
                n = 0
            if n > highest:
                highest = n
        if os.path.isdir(folder):
            for name in os.listdir(folder):
                stem, ext = os.path.splitext(name)
                if ext.lower() in (".webp", ".jpg", ".jpeg", ".png") and stem.isdigit():
                    highest = max(highest, int(stem))
        for scene in self.scenes or []:
            if scene is dup or not isinstance(scene, dict) or self.scene_group(scene) != episode:
                continue
            try:
                n = int(scene.get("episode_page") or 0)
            except (TypeError, ValueError):
                continue
            if n >= new_page:
                scene["episode_page"] = n + 1
        dup["episode"] = episode
        dup["episode_page"] = new_page
        dup["episode_pdf"] = source.get("episode_pdf") or f"{episode}.pdf"
        for n in range(highest, new_page - 1, -1):
            for ext in (".webp", ".jpg", ".jpeg", ".png"):
                src = os.path.join(folder, f"{n}{ext}")
                if os.path.isfile(src):
                    os.replace(src, os.path.join(folder, f"{n + 1}{ext}"))
        for ext in (".webp", ".jpg", ".jpeg", ".png"):
            src = os.path.join(folder, f"{page}{ext}")
            if os.path.isfile(src):
                shutil.copy2(src, os.path.join(folder, f"{new_page}{ext}"))
        self.touch_episode_media(episode)

    def episode_pdf_path(self, episode: str) -> str:
        episode = (episode or "").strip() or "1"
        return os.path.join(self.episode_media_dir(episode), f"{episode}.pdf")

    def _episode_pdf_codec_path(self, episode: str) -> str:
        episode = (episode or "").strip() or "1"
        return os.path.join(self.episode_media_dir(episode), f".{episode}.codec")

    def episode_pdf_is_current(self, episode: str) -> bool:
        """这一集的 PDF 和页面文件夹修改时间一致，而且是按当前 JPEG 质量生成的。"""
        folder = self.episode_media_dir(episode)
        pdf_path = self.episode_pdf_path(episode)
        codec_path = self._episode_pdf_codec_path(episode)
        if not os.path.isdir(folder) or not os.path.isfile(pdf_path) or not os.path.isfile(codec_path):
            return False
        try:
            with open(codec_path, "r", encoding="utf-8") as f:
                codec = f.read().strip()
        except OSError:
            return False
        if codec != f"jpeg{_PAGE_JPEG_QUALITY}":
            return False
        return abs(os.path.getmtime(folder) - os.path.getmtime(pdf_path)) < 1.0

    def build_episode_pdf(self, episode: str) -> str:
        """按页码顺序把现有页面图合成 PDF。页图是 WebP 时先解开，PDF 里仍写入 JPEG。"""
        pngs = self._episode_png_paths(episode)
        if not pngs:
            return ""
        pdf_path = self._assemble_episode_pdf(episode, pngs)
        if not pdf_path:
            return ""
        codec_path = self._episode_pdf_codec_path(episode)
        with open(codec_path, "w", encoding="utf-8") as f:
            f.write(f"jpeg{_PAGE_JPEG_QUALITY}")
        stamp = time.time()
        os.utime(pdf_path, (stamp, stamp))
        os.utime(self.episode_media_dir(episode), (stamp, stamp))
        return pdf_path

    def _assemble_episode_pdf(self, episode: str, pngs: list[str]) -> str:
        """把这一集的页面图合成 media/<episode>/<episode>.pdf。WebP 由 PIL 解开后再写入 JPEG。"""
        import fitz
        from io import BytesIO
        from PIL import Image

        if not pngs:
            return ""
        folder = os.path.join(config.get_media_path(self.pid), episode)
        os.makedirs(folder, exist_ok=True)
        pdf_path = os.path.join(folder, f"{episode}.pdf")
        doc = fitz.open()
        try:
            for src in pngs:
                with Image.open(src) as im:
                    rgb = im.convert("RGB")
                    width, height = rgb.size
                    buf = BytesIO()
                    rgb.save(buf, "JPEG", quality=_PAGE_JPEG_QUALITY, optimize=True)
                page = doc.new_page(width=width, height=height)
                page.insert_image(page.rect, stream=buf.getvalue())
            doc.save(pdf_path, deflate=True, garbage=4)
        finally:
            doc.close()
        return os.path.abspath(pdf_path)

    def episode_run_bounds(self, index: int) -> tuple[int, int]:
        """当前场景所在这一集的起止下标（连续的同一集）。没有返回 (-1, -1)。"""
        scenes = self.scenes or []
        if index < 0 or index >= len(scenes):
            return -1, -1
        name = self.scene_group(scenes[index])
        start = index
        while start > 0 and self.scene_group(scenes[start - 1]) == name:
            start -= 1
        end = index
        while end + 1 < len(scenes) and self.scene_group(scenes[end + 1]) == name:
            end += 1
        return start, end

    # move_to_adjacent_episode / merge_adjacent_episode 在 magic_workflow_episodes.EpisodeOpsMixin 里。

    def _source_warning(self, title: str, text: str) -> None:
        """t409u: 建项目时不弹窗（来源在生成场景时已经选好），只在控制台说明。"""
        print(f"⚠️ {title}: " + " ".join(str(text or "").split()))

    def _top_story_pdf(self) -> tuple[str, dict]:
        """材料列表最上面那份还在的 PDF，以及记下页范围的那一条。没有就 ("", {})。"""
        from utility.program_media import get_primary_program_media

        cfg = project_manager.PROJECT_CONFIG if isinstance(project_manager.PROJECT_CONFIG, dict) else {}
        row = None
        try:
            _path, _index, row = project_manager.find_project_topic_list_row(cfg)
        except Exception:  # noqa: BLE001
            row = None
        for item in (row, cfg):
            if not isinstance(item, dict):
                continue
            path = get_primary_program_media(item, "slides")
            if path and os.path.isfile(path):
                return os.path.abspath(path), item
        return "", {}

    def _apply_top_pdf_pages_to_scenes(self) -> int:
        """最上面那份 PDF 按页序放进场景。写到场用完或页用完为止，多出来的页不要。"""
        from utility import pdf_range
        from utility.material_image_matcher import ref_entry, render_page_images

        pdf_path, owner = self._top_story_pdf()
        scenes = [s for s in (self.scenes or []) if isinstance(s, dict)]
        if not pdf_path or not scenes:
            return 0
        cfg = project_manager.PROJECT_CONFIG if isinstance(project_manager.PROJECT_CONFIG, dict) else {}
        pages = pdf_range.pages_arg(owner, pdf_path, cfg) if owner is not cfg else pdf_range.pages_arg(cfg, pdf_path)
        try:
            media = config.get_media_path(self.pid)
        except Exception:  # noqa: BLE001
            media = ""
        out_dir = os.path.join(media or os.path.dirname(pdf_path), "_pdf_pages")
        try:
            images = render_page_images(pdf_path, pages, out_dir)
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 最上面的 PDF 没有拆成页图：{exc}")
            return 0
        n = min(len(images), len(scenes))
        if n <= 0:
            return 0
        for i in range(n):
            img = dict(images[i])
            img["material"] = pdf_path
            scenes[i]["ref_images"] = [ref_entry(img)]
        extra = len(images) - n
        tail = f"，多出的 {extra} 页不用" if extra else ""
        print(f"PDF: 最上面的 {os.path.basename(pdf_path)} 前 {n} 页放进前 {n} 场{tail}")
        return n

    def _apply_ref_images_to_scenes(self, kind: str) -> int:
        """t409u: 不是信息图来源时，每场 ref_images 里第一张还在的图 → 这一场的 clip_image（默认图放的那一格）。
        没有 ref_images 的场保持默认。音频来源随后用这张图 + 这一场的声音合成 clip；
        视频来源之后照旧按原视频切 clip（clip_image 会换成切出来那段的首帧）。
        t410u: 先把 ref_images 复制进 media/<集>/，改名 <本集第几场>_<序号>（见 sync_project_ref_images）。"""
        if kind == project_manager.SCENE_SOURCE_INFOGRAPHIC:
            return 0
        from utility.material_image_matcher import first_ref_image

        self.sync_project_ref_images(legacy_first=False)
        written = 0
        for index, scene in enumerate([s for s in (self.scenes or []) if isinstance(s, dict)]):
            image = first_ref_image(scene)
            if not image:
                continue
            try:
                sized = self.ffmpeg_processor.resize_image_smart(image) or image
                refresh_scene_media(scene, "clip_image", ".webp", sized, True)
                from utility.image_hd import mark_image_hd

                mark_image_hd(scene, "clip_image")  # 故事窗配的图算已经是高分辨率
                written += 1
            except Exception as e:  # noqa: BLE001
                print(f"⚠️ 场景 {index + 1} 用 ref_images 设 clip_image 失败: {e}")
        if written:
            print(f"REF: {written} 场用 ref_images 第一张作 clip_image")
        return written

    def sync_project_ref_images(self, *, legacy_first: bool) -> int:
        """t410u: 各场 ref_images 里还在项目外面的图复制进 media/<集>/，改名 <本集第几场>_<序号><扩展名>，路径改成新文件。

        已经在项目 media 里的图不动、不改名（名字第一次进来时就定了）。旧记录 episode_page 指着的页图也并进
        ref_images：建项目时（legacy_first=False）接在最后，选图时（True）放最前面（那就是这一场现在的图）。
        返回改动了几场。"""
        from utility import project_ref_images as pri

        media_root = config.get_media_path(self.pid)
        counters: dict = {}
        done: dict = {}  # t442u: 同一个原文件整个项目只复制一次（拆开的几段共用）
        changed = 0
        copied = 0
        for scene in self.scenes or []:
            if not isinstance(scene, dict):
                continue
            episode = self.scene_group(scene)
            counters[episode] = counters.get(episode, 0) + 1
            folder = self.episode_media_dir(episode)
            before = json.dumps(scene.get(pri.REF_FIELD), ensure_ascii=False, sort_keys=True, default=str)
            try:
                copied += pri.import_scene_ref_images(scene, folder, counters[episode], media_root=media_root,
                                                      done=done)
            except OSError as e:
                print(f"⚠️ 本集第 {counters[episode]} 场参考图复制进项目失败: {e}")
            pri.merge_legacy_page(scene, folder, first=legacy_first)
            if json.dumps(scene.get(pri.REF_FIELD), ensure_ascii=False, sort_keys=True, default=str) != before:
                changed += 1
        if copied:
            print(f"REF: {copied} 张参考图复制进项目 media/<集>/（<场>_<序号>）")
        return changed

    def ref_image_pool(self, episode: str, current=None) -> list:
        """t410u: 选图翻页用：按场景顺序每一场的 ref_images，再接本集文件夹里还没出现过的图（编号页图、<场>_<序号>）。
        t442u: current = 当前场景 → 它的图（含共用的）连成一块放在它自己的位置。"""
        from utility import project_ref_images as pri

        return pri.image_pool(self.scenes, [self.episode_media_dir(episode)], current=current)

    def scene_number_in_episode(self, scene) -> int:
        """这一场是本集第几场（从 1 起）。找不到就当接在本集最后。"""
        episode = self.scene_group(scene)
        n = 0
        for s in self.scenes or []:
            if isinstance(s, dict) and self.scene_group(s) == episode:
                n += 1
                if s is scene:
                    return n
        return n + 1

    def add_scene_image_to_library(self, scene: dict, image_path: str, *, source: str = "drop") -> str:
        """t412u: 拖进 / 粘贴 / 换上的场景图另存一份到 media/<集>/<本集第几场>_<序号><扩展名>，
        序号 = 这一场已有序号的最大值 + 1；放到这一场 ref_images 最前面（就是现在的场景图）。

        不再写编号页图，清掉旧的 episode_page（场景图记在 ref_images 里）。返回新文件路径，没写成返回 ""。"""
        from utility import project_ref_images as pri

        if not isinstance(scene, dict) or not image_path or not os.path.isfile(image_path):
            return ""
        folder = self.episode_media_dir(self.scene_group(scene))
        os.makedirs(folder, exist_ok=True)
        ext = os.path.splitext(image_path)[1].lower() or ".webp"
        dest, _k = pri.next_scene_image_path(folder, self.scene_number_in_episode(scene), ext)
        shutil.copy2(image_path, dest)
        dest = os.path.abspath(dest)
        pri.select_ref_image(scene, dest, source=source)
        scene.pop("episode_page", None)
        return dest

    def scene_source_is_video(self) -> bool:
        """t411u: 这个项目的场景是按视频生成的（clip 是原视频切出来的）。"""
        try:
            kind, _path = self._story_scene_source()
        except Exception:  # noqa: BLE001
            kind = getattr(self, "_scene_source_kind", "") or ""
        return kind == project_manager.SCENE_SOURCE_VIDEO

    def select_scene_ref_image(self, scene: dict, path: str) -> int:
        """t410u: 选中这张图：放到这一场 ref_images 最前面并作 clip_image。不改名、不复制（别的场景的图也一样）。

        是本集图片库里的编号页图就记 episode_page，否则清掉旧页码（免得拷场时又拿旧页）。返回页码，0 = 不是编号页图。"""
        from utility import project_ref_images as pri

        if not isinstance(scene, dict) or not path or not os.path.isfile(path):
            raise FileNotFoundError(path or "")
        pri.select_ref_image(scene, path)
        ext = os.path.splitext(path)[1].lower() or ".webp"
        refresh_scene_media(scene, "clip_image", ext, path, True)
        episode = self.scene_group(scene)
        page = pri.page_number_in_folder(path, self.episode_media_dir(episode))
        if page:
            scene["episode"] = episode
            scene["episode_page"] = page
            if not scene.get("episode_pdf"):
                scene["episode_pdf"] = f"{episode}.pdf"
        else:
            scene.pop("episode_page", None)
        return page

    def _apply_cover_media_to_scenes(self, scene_list: list) -> None:
        """按记下的 scene_source 配图。文字 / 音频 / 视频不在这里改图。

        信息图：封面拷进每一场，不看场数。
        PDF（t271）：不在这里处理——视频生成窗口不再把 PDF 的页拆成场景图（预览窗口「场景生成」自动配图）。
        不再弹出「用封面还是 PDF」。
        """
        pc = project_manager.PROJECT_CONFIG
        if not isinstance(pc, dict):
            return
        from utility.program_media import get_program_media_list

        if not (project_manager.get_cover_images(pc) or get_program_media_list(pc, "slides") or pc.get("cover_video")):
            project_manager.hydrate_config_cover_media(pc)

        n_scenes = len([s for s in self.scenes if isinstance(s, dict)])
        if n_scenes <= 0:
            return
        kind = getattr(self, "_scene_source_kind", "") or project_manager.SCENE_SOURCE_TEXT
        path = getattr(self, "_scene_source_path", "") or ""
        self._seed_cover_override = ""

        if kind in (
            project_manager.SCENE_SOURCE_TEXT,
            project_manager.SCENE_SOURCE_AUDIO,
            project_manager.SCENE_SOURCE_VIDEO,
        ):
            print(f"SOURCE: {kind}，场景保留默认图片和 clip")
            return

        if kind == project_manager.SCENE_SOURCE_INFOGRAPHIC:
            if path and os.path.isfile(path):
                self._seed_cover_override = path
            if not self._seed_scenes_from_cover(pc, ignore_count=True):
                self._source_warning(
                    "信息图",
                    "这条场景来源是信息图，但没有可用的封面。\n各场先用默认图片。",
                )
            return

        # t271: PDF 来源——视频生成窗口不再把 PDF 的页拆成场景图。
        # 场景图在预览窗口「场景生成」（来源 PDF）之后自动配好，存在每一场的 ref_images 里；这里只提示，不动场景、不碰 PDF。
        print(
            f"SOURCE: {kind}，视频生成里不再按 PDF 拆页配图；"
            "场景图来自预览窗口「场景生成」后自动配的 ref_images，没有的场用默认图片"
        )
        return

    def _seed_cover_path(self, pc: dict) -> str:
        """建项目时给场景用的封面：用户选中的当前封面（cover_image[0] / 最新一张）。"""
        from utility.scene_image_slots import primary_cover_for_seeding

        override = getattr(self, "_seed_cover_override", "") or ""
        if override and os.path.isfile(override):
            return override
        covers = [c for c in (project_manager.get_cover_images(pc) or []) if isinstance(c, str) and os.path.isfile(c)]
        seed = primary_cover_for_seeding(covers)
        return seed if seed and os.path.isfile(seed) else ""

    @staticmethod
    def _has_own_clip_image(scene: dict) -> bool:
        """这一场已经有起始图文件。"""
        clip = get_file_path(scene, "clip_image")
        return bool(clip and os.path.isfile(clip))

    def _seed_scenes_from_cover(self, pc: dict, *, ignore_count: bool = False) -> bool:
        """封面独立拷进每一场的 clip_image、clip_image_last。已有起始图的场不动。
        没有封面时用项目默认图。不写 zero_image，也不把封面冻在 zero_image_last。
        来源已标明是信息图时 ignore_count=True，不再用「最多 6 场」决定要不要用封面。
        t172u: 拷进去以后记下 cover_seeded_path，魔法工作流窗口起来后自动从封面逐场提取第 N 步。"""
        from utility.scene_image_slots import seed_scene_images_from_cover

        cover = self._seed_cover_path(pc)
        if not cover:
            cover = self.background_image if self.background_image and os.path.isfile(self.background_image) else ""
        n = len(self.scenes)
        if not cover or n < 1:
            return False
        if not ignore_count and n > 6:
            return False
        done = 0
        for scene in self.scenes:
            if not isinstance(scene, dict) or self._has_own_clip_image(scene):
                continue
            try:
                seed_scene_images_from_cover(scene, cover)
                done += 1
            except Exception as e:  # noqa: BLE001
                print(f"⚠️ 封面写入场景四槽失败: {e}")
        print(f"✅ 封面 {os.path.basename(cover)} 已独立拷进 {done}/{len(self.scenes)} 场的起始图与结束图")
        if done:
            self.cover_seeded_path = cover
        return True

    def get_image_main_scenes(self):
        """获取所有标记为IMAGE_MAIN的场景，用于制作缩略图"""
        image_main_scenes = []
        for i, scene in enumerate(self.scenes):
            if scene.get("clip_animation", "") == "IMAGE_MAIN":
                image_main_scenes.append({
                    "index": i,
                    "scene": scene,
                    "image_path": scene.get("clip_image", "")
                })
        return image_main_scenes


    def make_conversation_srt(self, conversation_json, duration):
        content = []
        addup = 2
        for i, item in enumerate(conversation_json):
            #if (i+1) * duration + addup > video_duration:
            #    break
            addup = addup + 1

            content.append(str(i+1))

            start = i * duration + addup
            end = (i+1) * duration + addup
            content.append(f"{start} --> {end}")

            content.append(item["kernel"])
            content.append("\n")

        return config.chinese_convert('\n'.join(content), self.language)


    def calculate_speed_percentage(self, default_duration, actual_duration):
        if default_duration <= 0:
            return "+0%"
        
        # Calculate percentage: (default - actual) / default * 100
        percentage = ((default_duration - actual_duration) / default_duration) * 100
        
        # Round to nearest integer
        percentage = int(round(percentage))
        
        # Format as string with + or - sign
        if percentage > 0:
            return f"+{percentage}%"
        elif percentage < 0:
            return f"{percentage}%"  # negative sign is already included
        else:
            return "+0%"


    def _normalize_json_string_field(self, value):
        """规范化可能是字符串形式JSON的字段值，避免转义累积
        
        处理三种情况：
        1. 已经是字典/列表对象 -> 直接返回
        2. 是字符串形式的JSON -> 解析为对象
        3. 是多层转义的JSON字符串 -> 逐层解析直到得到对象
        """
        # 如果已经是字典或列表，直接返回
        if isinstance(value, (dict, list)):
            return value
        
        # 如果不是字符串，直接返回
        if not isinstance(value, str):
            return value
        
        # 如果是空字符串，直接返回
        if not value.strip():
            return value
        
        value_stripped = value.strip()
        
        # 如果字符串不像 JSON（不以 { 或 [ 或 " 开头），直接返回
        if not ((value_stripped.startswith('{') and value_stripped.endswith('}')) or 
                (value_stripped.startswith('[') and value_stripped.endswith(']')) or
                (value_stripped.startswith('"') and value_stripped.endswith('"'))):
            return value
        
        # 尝试逐层解析 JSON 字符串
        current_value = value_stripped
        max_iterations = 20  # 增加到20次，处理更深层的嵌套
        
        for iteration in range(max_iterations):
            try:
                # 尝试解析当前值
                parsed = json.loads(current_value)
                
                # 如果解析结果是字典或列表，返回它
                if isinstance(parsed, (dict, list)):
                    return parsed
                
                # 如果解析结果是字符串，检查它是否还是 JSON 格式
                if isinstance(parsed, str):
                    parsed_stripped = parsed.strip()
                    if ((parsed_stripped.startswith('{') and parsed_stripped.endswith('}')) or
                        (parsed_stripped.startswith('[') and parsed_stripped.endswith(']'))):
                        # 继续下一轮解析
                        current_value = parsed_stripped
                        continue
                    else:
                        # 不再是 JSON 格式的字符串，返回它
                        return parsed
                
                # 其他类型（数字、布尔等），返回它
                return parsed
                
            except json.JSONDecodeError as e:
                # 解析失败，尝试清理转义字符
                old_value = current_value
                
                # 先尝试移除最外层的引号对（如果有）
                if current_value.startswith('"""') and current_value.endswith('"""'):
                    current_value = current_value[3:-3]
                elif current_value.startswith('""') and current_value.endswith('""'):
                    current_value = current_value[2:-2]
                elif current_value.startswith('"') and current_value.endswith('"') and len(current_value) > 2:
                    current_value = current_value[1:-1]
                
                # 检查是否有转义引号或反斜杠
                if '\\"' in current_value:
                    # 移除转义引号
                    current_value = current_value.replace('\\"', '"')
                
                if '\\\\' in current_value:
                    # 移除转义反斜杠
                    current_value = current_value.replace('\\\\', '\\')
                
                # 如果清理后有变化，继续尝试
                if current_value != old_value:
                    continue
                
                # 无法继续清理，返回当前值
                return current_value
        
        # 达到最大迭代次数，返回当前值
        return current_value


    def save_scenes_to_json(self):
        # 只写这个项目的 scenes.json。故事 list_by_topic 里的 scene_content 是原稿，不在这里改。
        # config.clear_temp_files()
        try:
            # 在保存之前规范化可能包含JSON字符串的字段
            normalized_scenes = []
            json_string_fields = []  # 可能需要规范化的字段列表
            from utility.scene_shot import ensure_scene_shots

            ensure_scene_shots(self.scenes)  # t440u: 新加 / 新拆的场也都要有 shot（已有的不改）
            from utility.actor_version import assign_scene_versions

            assign_scene_versions(self.scenes)
            try:  # t280: 存的时候 actor 旧写法（人物N： / 讲员：）改成新写法（只改标签）
                import project_manager as _pm
                _pm.migrate_scene_actors(self.scenes)
            except Exception as _e:  # noqa: BLE001
                print(f"⚠️ actor 新写法迁移失败（照原样保存）：{_e}")
            
            for scene in self.scenes:
                normalized_scene = scene.copy()
                for field in json_string_fields:
                    if field in normalized_scene:
                        normalized_scene[field] = self._normalize_json_string_field(normalized_scene[field])
                normalized_scenes.append(normalized_scene)

            return save_scenes_text(config.get_scenes_path(self.pid), scenes_json_text(normalized_scenes))
        except Exception as e:
            print(f"❌ 保存scenes到JSON失败: {str(e)}")
            return False


    def scenes_in_story(self, scene):
        """同一 episode 的场景，按列表顺序。集数写在场景的 episode 上。"""
        if not self.scenes or not isinstance(scene, dict):
            return []
        name = self.scene_group(scene)
        if not name:
            return []
        return [
            s for s in self.scenes
            if isinstance(s, dict) and self.scene_group(s) == name
        ]


    def next_scene_of_story(self, scene):
        ss = self.scenes_in_story(scene)
        if len(ss) < 2:
            return None
        # get the index of scene in ss
        index = ss.index(scene)
        if index == len(ss) - 1:
            return None
        return ss[index + 1]


    def first_scene_of_story(self, scene):
        ss = self.scenes_in_story(scene)
        if len(ss) == 0:
            return True
        return ss[0] == scene


    def last_scene_of_story(self, scene):
        ss = self.scenes_in_story(scene)
        if len(ss) == 0:
            return True
        return ss[-1] == scene

    def get_scene_by_index(self, index):
        if not self.scenes or index < 0 or index >= len(self.scenes):
            return None
        return self.scenes[index]

    def get_previous_scene(self, index):
        if not self.scenes or index <= 0 or index >= len(self.scenes):
            return None
        return self.scenes[index - 1]

    def get_next_scene(self, index):
        if not self.scenes or index < 0 or index >= len(self.scenes) - 1:
            return None
        return self.scenes[index + 1]

    def get_previous_story_last_scene(self, index):
        if not self.scenes or index <= 0 or index >= len(self.scenes):
            return None
        current_group = self.scene_group(self.scenes[index])
        for i in range(index - 1, -1, -1):
            if self.scene_group(self.scenes[i]) != current_group:
                return self.scenes[i]
        return None

        
 
    def replace_scene_narration(self, current_scene, source_video_path, source_audio_path):
        oldv, narrationv = refresh_scene_media(current_scene, "narration", ".mp4", source_video_path)
        olda, narrationa = refresh_scene_media(current_scene, "narration_audio", ".wav", source_audio_path)

        for s in self.scenes_in_story(current_scene):
            s["narration"] = narrationv
            s["narration_audio"] = narrationa

        self.save_scenes_to_json()


    def is_last_scene(self, scene, scenes):
        if len(scenes) <= 1 or scene is scenes[-1]:
            return True
        try:
            next_scene = scenes[scenes.index(scene) + 1]
            return next_scene["main_audio"] != scene["main_audio"]
        except:
            return True


    def replace_scene_image(self, current_scene, source_image_path, vertical_line_position, target_field):
        oldi, image_path = refresh_scene_media(current_scene, target_field, ".webp", source_image_path)
        if target_field == "clip_image" and image_path:
            self.add_scene_image_to_library(current_scene, image_path)  # t412u

        current_scene[target_field + "_split"] = vertical_line_position
        from utility.scene_image_slots import is_frozen_zero_last_write
        last_field = target_field + "_last"
        clip_image_last = get_file_path(current_scene, last_field)
        if not clip_image_last and not is_frozen_zero_last_write(current_scene, last_field):
            current_scene[last_field] = image_path

        #self.ask_replace_scene_info_from_image(current_scene, image_path)
        self.save_scenes_to_json()


    def upload_video(
        self,
        youtube_title,
        publish_at=None,
        description=None,
        *,
        telegram_title: str | None = None,
        send_telegram: bool = True,
    ):
        """
        publish_at: None 表示立即按 privacy 上传（默认不公开列出）。
        若为 datetime（建议带本地时区），则使用 YouTube 定时公开（API 要求先 private + publishAt）。
        description: YouTube 描述；未提供时回退为首场景 voiceover（旧行为）。
        telegram_title: Telegram 通知用展示标题；默认与 youtube_title 相同。

        返回 Telegram 旁路状态行列表（与 downloader 发布一致）。
        同步版本 = upload_video_file（可放后台线程）+ finish_video_upload（要在主线程）。
        """
        up = self.upload_video_file(youtube_title, publish_at=publish_at, description=description)
        return self.finish_video_upload(
            up, publish_at=publish_at, telegram_title=telegram_title, send_telegram=send_telegram
        )

    def upload_video_file(
        self,
        youtube_title,
        publish_at=None,
        description=None,
        *,
        progress_cb=None,
        cancel_event=None,
    ) -> dict:
        """只做 YouTube 上传（可在后台线程跑）。返回 {video_id, summary, final_video_path, title}。"""
        final_video_path = config.publish_final_video_path(self.pid)
        if not os.path.isfile(final_video_path):
            raise FileNotFoundError(
                f"未找到成片：{final_video_path}\n请先使用「Video生成」导出。"
            )
        if description is not None:
            summary = config.chinese_convert(description, self.language)
        else:
            sc = project_manager.PROJECT_CONFIG.get("scene_content", [{"voiceover": ""}])
            if isinstance(sc, dict):
                summary = sc.get("voiceover", "")
            elif isinstance(sc, list) and sc:
                first = sc[0] if isinstance(sc[0], dict) else {}
                summary = first.get("voiceover", "")
            else:
                summary = ""
            summary = config.chinese_convert(summary, self.language)

        # thumbnail_path = f"{config.get_project_path(self.pid)}/thumbnail.png"
        thumbnail_path = None

        video_id, _published_iso = self.downloader.upload_video(
            final_video_path,
            thumbnail_path,
            title=youtube_title,
            description=summary,
            language=self.language,
            script_path=None,
            secret_key=config.get_channel_config(self.channel)["channel_key"],
            channel_id=self.channel,
            categoryId=config.get_channel_config(self.channel)["channel_category_id"],
            tags=[],
            privacy="unlisted",
            publish_at=publish_at,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )
        return {
            "video_id": video_id,
            "summary": summary,
            "final_video_path": final_video_path,
            "title": youtube_title,
        }

    def finish_video_upload(
        self, up: dict, publish_at=None, *, telegram_title: str | None = None, send_telegram: bool = True
    ):
        """上传完成后的收尾（主线程）：记 published_youtube_video_id、Telegram。返回 Telegram 状态行。"""
        video_id = up.get("video_id")
        summary = up.get("summary") or ""
        final_video_path = up.get("final_video_path") or config.publish_final_video_path(self.pid)
        youtube_title = up.get("title") or ""
        # 仅用 published_youtube_video_id 记录 YouTube 成片 id；不写入 pid / 列表行 id / project_profile.pid
        pc = project_manager.PROJECT_CONFIG
        if pc is not None:
            if video_id:
                pc["published_youtube_video_id"] = video_id
            else:
                pc.pop("published_youtube_video_id", None)
            pc.pop("video_id", None)
            if publish_at is not None:
                try:
                    pc["youtube_scheduled_publish_at"] = publish_at.isoformat()
                except Exception:
                    pc["youtube_scheduled_publish_at"] = str(publish_at)
            else:
                pc.pop("youtube_scheduled_publish_at", None)
            save_project_config()
            print(f"✅ Published YouTube video id saved to project config: {video_id}")
        else:
            print("⚠️ project_manager.PROJECT_CONFIG 未加载，无法将 published_youtube_video_id 写入项目配置")

        watch = ""
        vid_s = str(video_id).strip() if video_id is not None else ""
        if vid_s:
            watch = f"https://www.youtube.com/watch?v={vid_s}"

        # t99u: 把 unlisted 链接 + 标题/说明记到频道列表的这一项(「发布 Telegram」用)
        if pc is not None and watch:
            from datetime import datetime as _dt
            from utility.telegram_youtube_relay import AT_KEY, DESC_KEY, ID_KEY, TITLE_KEY, URL_KEY

            row_updates = {
                URL_KEY: watch,
                ID_KEY: vid_s,
                TITLE_KEY: (telegram_title or youtube_title or "").strip(),
                DESC_KEY: summary,
                AT_KEY: _dt.now().strftime("%Y-%m-%d %H:%M"),
            }
            ok_row, list_path, err_row = project_manager.save_list_row_fields_for_config(pc, row_updates)
            print(f"✓ YouTube 链接已写入列表: {list_path}" if ok_row else f"⚠ YouTube 链接未写入列表: {err_row} ({list_path})")
            up["watch_url"] = watch

        tg_lines: list[str] = []
        if not send_telegram:
            return tg_lines  # t98u: 只发布 YouTube
        try:
            from utility.telegram_notify import notify_youtube_publish_extras, telegram_publish_enabled

            if not telegram_publish_enabled():
                tg_lines = ["Telegram 未发送：未配置 TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_IDS（逗号分隔）（D:\\AIComposer\\.env）。"]
                for line in tg_lines:
                    print(line)
                return tg_lines
            tg_lines = notify_youtube_publish_extras(
                mp4_path=final_video_path,
                watch_url=watch,
                title_line=(telegram_title or youtube_title or "").strip(),
                summary=summary,
            )
        except Exception as e:
            tg_lines = [f"Telegram（旁路异常）: {e}"]
        for line in tg_lines:
            print(line)
        return tg_lines


    def rebuild_scene_video(self, scene, video_type, animate_mode, image_path, image_last_path, sound_path, next_sound_path, action_path, wan_prompt):
        if not sound_path or not image_path:
            return
        if not image_last_path:
            image_last_path = image_path

        #if animate_mode == "IMAGE":
        #    v = self.ffmpeg_processor.image_audio_to_video(image_path, sound_path, 1)
        #    refresh_scene_media(scene, video_type, ".mp4", v, True)

        if animate_mode in config_prompt.ANIMATE_I2V:
            file_prefix = build_scene_media_prefix(self.pid, scene["id"], video_type, "I2V", False)
            self.sd_processor.image_to_video( prompt=wan_prompt, file_prefix=file_prefix, image_path=image_path, sound_path=sound_path )

        elif animate_mode in config_prompt.ANIMATE_2I2V:
            file_prefix = build_scene_media_prefix(self.pid, scene["id"], video_type, "2I2V", False)
            self.sd_processor.two_image_to_video( prompt=wan_prompt, file_prefix=file_prefix, f1st_frame=image_path, last_frame=image_last_path, sound_path=sound_path )

        elif animate_mode in config_prompt.ANIMATE_S2V:
            file_prefix = build_scene_media_prefix(self.pid, scene["id"], video_type, "S2V", False)

            s2v_mode = "FS2V"
            for config in ["HS2V", "S2V", "FS2V"]:
                s2v_config = sd_image_processor.GEN_CONFIG[config].copy()
                original_duration = self.find_clip_duration(scene)
                section_duration = (s2v_config["max_frames"]-4) * 1.0 / s2v_config["frame_rate"]
                if original_duration - section_duration <= 0.0:
                    s2v_mode = config
                    break
            self.sd_processor.sound_to_video( 
                                  prompt=wan_prompt, file_prefix=file_prefix, image_path=image_path, 
                                  sound_path=sound_path, next_sound_path=next_sound_path, animate_mode=s2v_mode, silence=False 
                              )

        elif animate_mode in config_prompt.ANIMATE_AI2V:
            if not action_path:
                action_path = f"{config.DEFAULT_MEDIA_PATH}/default_action.mp4"
            file_prefix = build_scene_media_prefix(self.pid, scene["id"], video_type, "AI2V", False)
            self.sd_processor.action_transfer_video(prompt=wan_prompt, file_prefix=file_prefix, image_path=image_path, sound_path=sound_path, action_path=action_path)

        elif animate_mode in config_prompt.ANIMATE_WS2V:
            vertical_line_position = scene.get("clip_image_split", 0)
            if vertical_line_position == 0:
                return

            narrator = project_manager.project_narrator()
            narrator_position = scene.get("narrator_position", "")
            if not narrator or not narrator_position:
                return

            left_image, right_image = self.ffmpeg_processor.split_image(image_path, vertical_line_position)
            
            left_prompt = wan_prompt.copy()
            right_prompt = wan_prompt.copy()

            left_file_prefix = build_scene_media_prefix(self.pid, scene["id"], video_type, "WS2VL", False)
            right_file_prefix = build_scene_media_prefix(self.pid, scene["id"], video_type, "WS2VR", False)

            if narrator_position == "left":
                left_prompt.pop("LISTENING", None)
                right_prompt.pop("SPEAKING", None)
                self.sd_processor.sound_to_video(prompt=left_prompt, file_prefix=left_file_prefix, image_path=left_image, sound_path=sound_path, animate_mode=animate_mode, silence=False)
                self.sd_processor.sound_to_video(prompt=right_prompt, file_prefix=right_file_prefix, image_path=right_image, sound_path=sound_path, animate_mode=animate_mode, silence=True)
            elif narrator_position == "right":
                left_prompt.pop("SPEAKING", None)
                right_prompt.pop("LISTENING", None)
                self.sd_processor.sound_to_video(prompt=left_prompt, file_prefix=left_file_prefix, image_path=left_image, sound_path=sound_path, animate_mode=animate_mode, silence=True)
                self.sd_processor.sound_to_video(prompt=right_prompt, file_prefix=right_file_prefix, image_path=right_image, sound_path=sound_path, animate_mode=animate_mode, silence=False)


    def finalize_video(self, replace_final_audio_with_zero=False, scene_start=None, scene_end=None, speed=1.0):
        try:
            speed = float(speed or 1.0)
        except (TypeError, ValueError):
            speed = 1.0
        if speed <= 0:
            speed = 1.0
        scenes = self.scenes
        n_all = len(scenes)
        if scene_start is not None and scene_end is not None and n_all:
            a = max(0, min(int(scene_start), n_all - 1))
            b = max(0, min(int(scene_end), n_all - 1))
            if a > b:
                a, b = b, a
            scenes = scenes[a:b + 1]
        video_segments = []
        for s in scenes:
            #valid_narrator = None
            #if add_narration and "narration" in s and "narrator" in s and s["narration"] and s["narrator"]:
            #    valid_narrator = s["narrator"]

            from utility.scene_join import extension_value, join_kind

            v = self.ffmpeg_processor.add_audio_to_video(s["clip"], s["clip_audio"], True)
            # 先整体变速（画面和声音同步）。和下一场怎么接，看这一场的「延长」。
            if abs(speed - 1.0) > 0.001:
                sped = self.ffmpeg_processor.trim_video(v, speed=speed)
                if not sped:
                    raise RuntimeError(f"变速失败：{s.get('id', '')}")
                v = sped
            video_segments.append({"path": v, "join": join_kind(extension_value(s))})

            #if valid_narrator and (not "left" in valid_narrator):
            #    video_segments.append({"path":s["narration"], "transition":"fade", "duration":1.0, "extend":ext})
            #    #v = self.ffmpeg_processor.add_audio_to_video(s["narration"], s["narration_audio"], True)
            #    #video_segments.append({"path":v, "transition":"fade", "duration":1.0, "extend":0})

        final_video_dir = f"{self.publish_path}/{self.pid}"
        if not os.path.exists(final_video_dir):
            os.makedirs(final_video_dir)
        for file in os.listdir(final_video_dir):
            os.remove(os.path.join(final_video_dir, file))

        for i, v in enumerate(video_segments):
            video_path = f"{final_video_dir}/{i:04d}.mp4"
            safe_copy_overwrite(v["path"], video_path)
            video_segments[i]["path"] = video_path

        # 画面按每一场的「延长」接起来，先不带声音。
        kinds = [seg["join"] for seg in video_segments[:-1]]
        names = {
            "cut": "拼接",
            "fade": "停0.5秒再转场",
            "hold": "停0.72秒再转场",
            "black": "淡出到黑1.22秒",
            "white": "淡出到白1.22秒",
            "hold3": "停1秒再转场",
            "black3": "淡出到黑1.5秒",
            "white3": "淡出到白1.5秒",
        }
        print("场间接法：" + "，".join(names.get(kind, kind) for kind in kinds))
        video_temp = self.ffmpeg_processor.concat_by_scene_joins(
            [seg["path"] for seg in video_segments], kinds
        )

        from utility.scene_join import slot_extra

        extras = [
            slot_extra(seg["join"]) if i < len(video_segments) - 1 else 0.0
            for i, seg in enumerate(video_segments)
        ]
        if not replace_final_audio_with_zero:
            continuous_audio = self._build_continuous_scene_audio(video_segments, video_temp, extras)
            if continuous_audio:
                video_temp = self.ffmpeg_processor.add_audio_to_video(video_temp, continuous_audio)

        if replace_final_audio_with_zero:
            # 按时间线、连续同一 story（id 同一万档）分段。
            # 首场景有 zero_audio：用其铺满本 story 成片总时长（必要时裁切或循环）。
            # 否则：按场景顺序拼接本 story 内所有 clip_audio，再裁切/静音补齐到与本 story 成片总时长一致。
            # 最后再按 story 顺序 concat 成整条成片音轨。
            per_story_audios = []
            n = len(scenes)
            idx = 0
            aud = self.ffmpeg_audio_processor
            # Slots follow the joined video (transition overlaps included), so audio length == video length.
            slots = self._segment_slots([seg["path"] for seg in video_segments], video_temp, extras)
            sel_ids = {id(x) for x in scenes}
            while idx < n:
                scene0 = scenes[idx]
                root_id = int(scene0.get("id", 0) / 10000)
                story_dur = 0.0
                j = idx
                while j < n and int(scenes[j].get("id", 0) / 10000) == root_id:
                    story_dur += slots[j] if j < len(slots) else 0.0
                    j += 1

                za = get_file_path(scene0, "zero_audio")
                if za and os.path.isfile(za):
                    # When the range starts mid-story, skip (in source time) the part of earlier unselected scenes.
                    skip = 0.0
                    for s0 in self.scenes:
                        if id(s0) in sel_ids:
                            break
                        if int(s0.get("id", 0) / 10000) != root_id:
                            continue
                        cp = get_file_path(s0, "clip")
                        if cp and os.path.isfile(cp):
                            skip += self.ffmpeg_processor.get_duration(cp)
                    za_dur = aud.get_duration(za) or 0.0
                    if skip >= za_dur - 0.5:
                        skip = 0.0
                    rem = za_dur - skip
                    if skip > 0 and rem > 0:
                        za = aud.fit_audio_to_duration(za, rem, skip_sec=skip) or za
                    # Stretch the ZERO track to the real span it covers in the final video
                    # (speed, extensions and transitions included), so it neither loops nor ends early.
                    if rem > 0 and story_dur > 0:
                        tempo = max(0.5, min(2.0, rem / story_dur))
                        print(f"ZERO audio {rem:.2f}s -> {story_dur:.2f}s, atempo {tempo:.4f}")
                        if abs(tempo - 1.0) > 0.001:
                            za = aud.change_tempo(za, tempo) or za
                    # Trim or pad (only a few ms after stretching); never loop.
                    tiled = aud.fit_audio_to_duration(za, story_dur)
                else:
                    clip_paths = []
                    for k in range(idx, j):
                        ca = get_file_path(scenes[k], "clip_audio")
                        if ca and os.path.isfile(ca):
                            clip_paths.append(ca)
                    if not clip_paths:
                        tiled = aud.make_silence(story_dur)
                    else:
                        merged = aud.concat_audios(clip_paths)
                        if merged and abs(speed - 1.0) > 0.001:
                            merged = aud.change_tempo(merged, speed) or merged
                        tiled = aud.fit_audio_to_duration(merged, story_dur) if merged else None

                if not tiled:
                    tiled = aud.make_silence(story_dur)
                per_story_audios.append(tiled)

                idx = j

            full_story_audio = aud.concat_audios(per_story_audios) if per_story_audios else None
            if full_story_audio:
                video_temp = self.ffmpeg_processor.add_audio_to_video(video_temp, full_story_audio)

        # 原画质拷到 _final_original。日常用的 _final 再压到大约五分之一。临时成片随后删掉。
        nvenc = bool(self.ffmpeg_processor._check_nvenc_availability())
        from utility.final_publish import publish_original_and_small

        original_path, final_video_path = publish_original_and_small(video_temp, self.pid, nvenc=nvenc)
        config.clear_temp_files()

        # prepare final srt file
        #final_srt_path = f"{self.publish_path}/{title.replace(' ', '_')}_final.srt"
        #self.prepare_final_script(start, final_srt_path)
 
        # add subtitle to the final video
        # self.ffmpeg_processor.add_subtitle(final_video_path, mp4_path, final_srt_path)
        print(f"✅ 原画质成片已拷到: {original_path}")
        print(f"✅ 日常成片已压小: {final_video_path}")



    def _segment_slots(self, paths, joined_video, extras=None):
        """每场在成片时间线上的长度。extras 是这一场多出来的停顿（转场重叠不算）。"""
        fp = self.ffmpeg_processor
        extras = list(extras or [])
        slots = []
        for i, p in enumerate(paths):
            d = fp.get_video_stream_duration(p)
            extra = extras[i] if i < len(extras) else 0.0
            slots.append(max(0.0, d + extra))
        total = fp.get_video_stream_duration(joined_video) if joined_video else 0.0
        if slots and total and total > 0:
            slots[-1] = max(0.0, total - sum(slots[:-1]))
        return slots


    def _build_continuous_scene_audio(self, video_segments, joined_video, extras=None):
        """把每场（已变速）片段的声音按它在成片时间线上占的长度补齐/裁切成 WAV，
        再整条拼接成一条连续音轨。所有片段都没有声音时返回 None（保持原来无声）。"""
        fp = self.ffmpeg_processor
        aud = self.ffmpeg_audio_processor
        paths = [seg["path"] for seg in video_segments]
        if not paths:
            return None
        has_audio = [fp.has_audio_stream(p) for p in paths]
        if not any(has_audio):
            return None
        slots = self._segment_slots(paths, joined_video, extras)
        pieces = []
        for p, d, ha in zip(paths, slots, has_audio):
            if d <= 0:
                continue
            w = aud.fit_audio_to_duration(
                p if ha else None, d,
                fade_sec=0.01 if ha else 0.0,
                skip_sec=aud.av_start_offset(p) if ha else 0.0,
            )
            if not w:
                print(f"⚠️ 连续音轨生成失败：{p}")
                return None
            pieces.append(w)
        return aud.concat_audios(pieces) if pieces else None


    def make_background_audio(self):
        audio_segments = []
        started = None
        last_end = 0.0
        for s in self.scenes:
            duration = self.find_clip_duration(s)

            zero = get_file_path(s, "zero")
            zero_clip_position = s.get("zero_clip_position", -1.0)
            zero_volume = s.get("zero_clip_volume", None)
            zero_ending = s.get("zero_ending", False)
            zero_end = s.get("zero_end", None)

            if not zero_end or not zero_volume or zero_clip_position < 0.0 or zero_clip_position >= duration-0.1:
                audio_segments.append( self.ffmpeg_audio_processor.make_silence(duration) )
                continue

            if not started:
                started = s.get("zero_start", None)
                if zero_clip_position > 0.0:
                    audio_segments.append( self.ffmpeg_audio_processor.make_silence(zero_clip_position) )

            if started:
                if zero_ending:
                    audio_segments.append( self.ffmpeg_audio_processor.audio_cut_fade(zero, started, zero_end-started, 1.0, 1.0, zero_volume) )
                    started = None

            if not zero_end:
                last_end = 0.0
            else:
                last_end = zero_end

        audio_temp = self.ffmpeg_audio_processor.concat_audios(audio_segments)
        return audio_temp



    def swap_scene(self, current_index, next_index):
        if current_index < 0 or current_index >= len(self.scenes):
            return False
        if next_index < 0 or next_index >= len(self.scenes):
            return False
        self.scenes[current_index], self.scenes[next_index] = self.scenes[next_index], self.scenes[current_index]
        temp = self.scenes[current_index]["id"]
        self.scenes[current_index]["id"] = self.scenes[next_index]["id"]
        self.scenes[next_index]["id"] = temp
        self.save_scenes_to_json()
        return True



    def max_id(self, current_scene):
        if hasattr(current_scene, "id"):
            same_story_scenes = self.scenes_in_story(current_scene)
        elif isinstance(current_scene, dict) and current_scene.get("id", 0):
            same_story_scenes = self.scenes_in_story(current_scene)
        else:
            same_story_scenes = self.scenes

        if same_story_scenes is None or len(same_story_scenes) == 0:
            return 0

        max_id = 0
        for s in same_story_scenes:
            id = s.get("id", 0)
            if id > max_id:
                max_id = id
        return max_id



    def add_story_scene(self, story_index, story, story_level, is_append):
        self.background_image, self.background_video, background_music = config.make_backgroud_medias(self.pid, self.channel, self.ffmpeg_processor, self.ffmpeg_audio_processor)
        if not self.background_image or not self.background_video:
            raise FileNotFoundError(
                f"频道 {self.channel} 没有画面模板。请在 program/{self.channel}/clip 放入静帧和 MP4。"
            )

        if story_level:
            next_root_id = (int(self.max_id(story)/10000) + 1)*10000
        else:
            next_root_id = (int(self.max_id(story)/100) + 1)*100
            if next_root_id < 10000:
                next_root_id = 10000

        src_zero = get_file_path(story, "zero") if isinstance(story, dict) else ""
        src_zero_audio = get_file_path(story, "zero_audio") if isinstance(story, dict) else ""
        src_zero_image = get_file_path(story, "zero_image") if isinstance(story, dict) else ""
        src_zero_image_last = get_file_path(story, "zero_image_last") if isinstance(story, dict) else ""

        story = story.copy()
        from utility.scene_image_slots import COVER_ORIGIN_KEY, mark_cover_origin, scene_has_frozen_zero_last
        restore_cover_origin = scene_has_frozen_zero_last(story)
        story.pop(COVER_ORIGIN_KEY, None)
        story.pop("narrator", None)
        story["id"] = next_root_id
        story.pop("environment", None)
        story.pop("duration", None)
        if story_level:
            story["episode"] = self.next_group_name()
            story.pop("group", None)
            story.pop("episode_page", None)
            story.pop("episode_pdf", None)
            story.pop("group_page", None)
            story.pop("group_pdf", None)
        elif not str(story.get("episode") or "").strip():
            story["episode"] = "1"
            story.pop("group", None)

        oldv, zero = refresh_scene_media(story, "zero", ".mp4", self.background_video, True)
        zero_audio = self.ffmpeg_audio_processor.extract_audio_from_video(background_music)
        olda, zero_audio = refresh_scene_media(story, "zero_audio", ".wav", zero_audio, True)

        refresh_scene_media(story, "clip", ".mp4", zero, True)
        refresh_scene_media(story, "clip_audio", ".wav", zero_audio, True)
        refresh_scene_media(story, "clip_image", ".webp", self.background_image, True)

        # 从已有场景往里加时，ZERO 跟来源那场走，不用频道模板盖掉。
        if src_zero and os.path.isfile(src_zero):
            refresh_scene_media(story, "zero", ".mp4", src_zero, True)
        if src_zero_audio and os.path.isfile(src_zero_audio):
            refresh_scene_media(story, "zero_audio", ".wav", src_zero_audio, True)
        if src_zero_image and os.path.isfile(src_zero_image):
            refresh_scene_media(story, "zero_image", ".webp", src_zero_image, True)
        if src_zero_image_last and os.path.isfile(src_zero_image_last):
            refresh_scene_media(story, "zero_image_last", ".webp", src_zero_image_last, True)
        if restore_cover_origin:
            mark_cover_origin(story)


        if not self.scenes:
            self.scenes = [story]
        else:
            if is_append:
                self.scenes.insert(story_index+1, story)
            else:
                self.scenes.insert(story_index, story)


    def reapply_all_scenes_template_medias(self, video_width: int, video_height: int):
        """切换输出分辨率（横/竖屏）后，按 ``add_story_scene`` 同源逻辑批量重绑各场景的模板底稿。

        - 重建 ``ffmpeg_processor`` 以使 ``make_backgroud_medias`` 按宽高选择 169_ / 916_ 模板；
        - 对每个场景重写 zero / zero_image / zero_audio / clip / clip_audio / clip_image；
        - 结束时 ``save_scenes_to_json()``（无场景时仅更新处理器与模板路径缓存）。"""
        vw, vh = int(video_width), int(video_height)
        self.ffmpeg_processor = FfmpegProcessor(self.pid, self.language, vw, vh)

        # 列表上已有音频或视频时，clip / zero 来自这段媒体。
        # 不能再用频道默认图把已经切好的画面和首尾帧盖掉。
        if self.project_source_media_path() or self._row_media_path():
            print(f"SIZE: {vw}x{vh}, keep clip and zero from list media")
            return

        self.background_image, self.background_video, background_music = config.make_backgroud_medias(
            self.pid, self.channel, self.ffmpeg_processor, self.ffmpeg_audio_processor
        )
        if not self.background_video or not self.background_image:
            raise FileNotFoundError(
                f"未找到与 {vw}×{vh} 匹配的频道模板（clip/ 下的 169_ 或 916_ 静帧与 MP4），channel={self.channel}"
            )

        zero_audio_extracted = self.ffmpeg_audio_processor.extract_audio_from_video(background_music)
        if background_music and zero_audio_extracted is None:
            print("⚠️ clip 模板 MP4 未提取音轨成功，zero_audio / clip_audio 仍按既有流程写入路径")

        for story in self.scenes:
            oldv, zero = refresh_scene_media(story, "zero", ".mp4", self.background_video, True)
            olda, zero_audio = refresh_scene_media(story, "zero_audio", ".wav", zero_audio_extracted, True)
            refresh_scene_media(story, "clip", ".mp4", zero, True)
            refresh_scene_media(story, "clip_audio", ".wav", zero_audio, True)
            refresh_scene_media(story, "clip_image", ".webp", self.background_image, True)

        self.save_scenes_to_json()
