import os
import json
from typing import Any, Dict, List, Optional

from . import llm_api
import config_prompt
from utility.ffmpeg_audio_processor import FfmpegAudioProcessor


def remove_transcribe_cache_for_audio_path(audio_path: str) -> None:
    """删除与音频同名的 .srt.json 缓存，便于强制重新转写。"""
    if not audio_path:
        return
    if audio_path.endswith(".mp3"):
        cache_file = audio_path.replace(".mp3", ".srt.json")
    elif audio_path.endswith(".wav"):
        cache_file = audio_path.replace(".wav", ".srt.json")
    else:
        return
    if os.path.exists(cache_file):
        try:
            os.remove(cache_file)
        except OSError:
            pass


class AudioTranscriber:

    def __init__(self, pid, model_size, device):
        self.pid = pid
        self.model_size = model_size
        self.device = device
        self.llm_api = llm_api.LLMApi(llm_api.TEXT_MODEL)
        self.ffmpeg_audio_processor = FfmpegAudioProcessor(pid)
        self._whisperx_engine: Optional[Any] = None
        self.last_error = ""  # 上一次 transcribe_with_whisper 的出错说明（如 CUDA out of memory），成功为空

    def _ensure_whisperx(self):
        if self._whisperx_engine is None:
            from utility.audio_transcriber_x import AudioTranscriberX

            dev = str(self.device or "cuda").lower()
            ct = "int8"
            self._whisperx_engine = AudioTranscriberX(
                model_size=self.model_size,
                device=self.device,
                compute_type=ct,
            )
        return self._whisperx_engine

    def transcribe_with_whisper(
        self,
        audio_path,
        language,
        diarize: bool,
        llm_punctuate: bool,
        nlp_resplit: bool,
        min_duration,
        max_duration,
    ) -> List[Dict[str, Any]]:
        """
        使用本地 WhisperX（``utility/audio_transcriber_x.AudioTranscriberX.transcribe``：
        对齐、可选 diarization、NLP 重切后再合并）。失败时返回空列表。
        """
        print(f"🔍 开始转录：{audio_path}")
        self.last_error = ""

        lang = language
        if lang == "zh-CN" or lang == "tw":
            lang = "zh"

        if audio_path.endswith(".mp3"):
            transcribe_file = audio_path.replace(".mp3", ".srt.json")
        elif audio_path.endswith(".wav"):
            transcribe_file = audio_path.replace(".wav", ".srt.json")
        else:
            print(f"❌ 音频文件格式不支持: {audio_path}")
            return []

        if os.path.exists(transcribe_file):
            with open(transcribe_file, "r", encoding="utf-8") as f:
                segments = json.load(f)
            return segments

        total_duration = self.ffmpeg_audio_processor.get_duration(audio_path)
        print(f"📝 音频总时长: {total_duration:.1f}s ({total_duration / 60:.1f} 分钟)")

        try:
            wx = self._ensure_whisperx()
            segments, _out_path = wx.transcribe(
                audio_path,
                lang,
                diarize,
                llm_punctuate,
                nlp_resplit,
                min_speakers=2,
                max_speakers=2,
                min_duration=float(min_duration),
                max_duration=float(max_duration),
            )
            if segments:
                print(f"✅ WhisperX 转录完成，共 {len(segments)} 个片段")
                return segments
            self.last_error = str(getattr(wx, "last_error", "") or "")
        except Exception as e:
            print(f"⚠️ WhisperX 转录失败：{type(e).__name__}: {e}")
            self.last_error = f"{type(e).__name__}: {e}"

        return []

    def aligned_words(self, audio_path, language) -> Dict[str, Any]:
        """词级时间，不走场变换那一步按最短场长合并。"""
        self.last_error = ""
        lang = language
        if lang in ("zh-CN", "tw", "zh-TW", "zh-tw"):
            lang = "zh"
        try:
            packed = self._ensure_whisperx().aligned_words(audio_path, lang or "zh")
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            return {"words": [], "segments": []}
        if not packed.get("words") and not packed.get("segments"):
            self.last_error = str(getattr(self._whisperx_engine, "last_error", "") or "")
        return packed

    def punctuate_segments(self, segments: List[Dict[str, Any]], language: str) -> List[Dict[str, Any]]:
        """用场变换同一条标点提示词，只改文字，不改时间。"""
        if not segments:
            return segments
        lang = language
        if lang in ("zh-CN", "tw", "zh-TW", "zh-tw"):
            lang = "zh"
        try:
            wx = self._ensure_whisperx()
            return wx._llm_punctuate_srt_segments(segments, wx._normalize_language(lang or "zh"))
        except Exception as exc:
            print(f"[WARN] 标点失败，保留原文：{type(exc).__name__}: {exc}")
            return segments
