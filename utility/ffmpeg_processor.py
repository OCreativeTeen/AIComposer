import os
import json
import subprocess
import shutil
import time
import uuid
from pathlib import Path

from config import FONT_0, FONT_1, FONT_3, FONT_4, FONT_7, FONT_8
import config
import random
import unicodedata


# Standardized framerate to prevent sync issues（单一来源：utility/video_standard.py，目前 48）
from utility.video_standard import STANDARD_FPS
from utility import rife_interpolator  # 20261209: 低帧率导入用 RIFE 补帧到 STANDARD_FPS
STANDARD_AUDIO_RATE = 44100
STANDARD_AUDIO_CHANNELS = 2

# 与目标分辨率相差在此像素内视为「同尺寸」，避免 int 舍入导致无意义重编码
DIMENSION_MATCH_TOLERANCE_PX = 2
# 20261209: 原来有个「帧率接近 STANDARD_FPS 就沿用源帧率」的容差规则（FPS_ENCODE_NEAR_STANDARD_TOLERANCE=10，
# 另外 15–120fps 的片源也沿用），导入后的片子会保持 24/30/50 等原帧率。现在统一重编码成 STANDARD_FPS，已删掉该规则。

# NVENC limitations
NVENC_MAX_WIDTH = 4096
NVENC_MAX_HEIGHT = 4096
NVENC_MAX_PIXELS = 8192 * 8192  # Maximum total pixels

ffmpeg_path = "ffmpeg" 
ffprobe_path = "ffprobe"


def repo_root() -> str:
    """AIComposer 仓库根目录（utility/ 的上级）。"""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def overlay_corner_opts(overlay_cfg: dict | None) -> dict:
    overlay_cfg = overlay_cfg if isinstance(overlay_cfg, dict) else {}
    return {
        "margin_x": int(overlay_cfg.get("margin_x", 20)),
        "margin_y": int(overlay_cfg.get("margin_y", 20)),
        "max_width": overlay_cfg.get("max_width"),
        "max_height": overlay_cfg.get("max_height"),
    }


def _find_overlay_png_file(
    rel: str,
    *,
    channel_dir: str | None = None,
) -> str | None:
    """仅在 ``program/<channel_id>/``（或绝对路径）查找角标/水印 PNG。"""
    rel = (rel or "").strip()
    if not rel:
        return None
    if os.path.isabs(rel):
        return rel if os.path.isfile(rel) else None
    if not channel_dir:
        return None
    norm_rel = config.normalize_channel_overlay_rel_path(rel)
    basename = os.path.basename(norm_rel.replace("\\", "/"))
    for candidate in (
        os.path.join(channel_dir, norm_rel),
        os.path.join(channel_dir, basename),
    ):
        if os.path.isfile(candidate):
            return candidate
    return None


def _channel_dir_for_key(channel_key: str | None) -> str | None:
    if not channel_key:
        return None
    try:
        ch_id = config.get_channel_id(channel_key)
        return config.get_channel_path(ch_id) if ch_id else None
    except Exception:
        return None


def resolve_watermark_for_channel(channel_key: str) -> tuple[str | None, dict]:
    """从频道配置解析右下角水印 PNG 与 opts（优先 ``program/<channel_id>/``）。"""
    try:
        ch_cfg = (
            config.get_channel_config(channel_key) if channel_key else None
        ) or {}
    except Exception:
        ch_cfg = {}
    wm = ch_cfg.get("watermark") if isinstance(ch_cfg, dict) else None
    wm = wm if isinstance(wm, dict) else {}
    rel = wm.get("path") or "watermark.png"
    path = _find_overlay_png_file(
        rel,
        channel_dir=_channel_dir_for_key(channel_key),
    )
    return (path, overlay_corner_opts(wm)) if path else (None, {})


def resolve_watermark_for_project(
    project_config: dict | None,
) -> tuple[str | None, dict]:
    """从 PROJECT_CONFIG 解析右下角水印 PNG 与 opts（``program/<channel_id>/``）。"""
    pc = project_config if isinstance(project_config, dict) else {}
    wm = pc.get("watermark") if isinstance(pc.get("watermark"), dict) else {}
    ch_key = pc.get("channel")
    ch_wm: dict = {}
    if ch_key:
        try:
            ch_wm = config.get_channel_config(ch_key).get("watermark") or {}
        except Exception:
            ch_wm = {}
    ch_wm = ch_wm if isinstance(ch_wm, dict) else {}
    merged_wm = {**ch_wm, **wm}
    rel = merged_wm.get("path") or "watermark.png"
    path = _find_overlay_png_file(
        rel,
        channel_dir=_channel_dir_for_key(ch_key),
    )
    return (path, overlay_corner_opts(merged_wm)) if path else (None, {})


def resolve_headmark_for_project(
    project_config: dict | None,
) -> tuple[str | None, dict]:
    """从项目 + 频道配置解析左上角角标 PNG 与 opts（``program/<channel_id>/``）。"""
    pc = project_config if isinstance(project_config, dict) else {}
    proj_hm = pc.get("headmark")
    proj_hm = proj_hm if isinstance(proj_hm, dict) else {}
    ch_key = pc.get("channel")
    ch_hm: dict = {}
    if ch_key:
        try:
            ch_hm = config.get_channel_config(ch_key).get("headmark") or {}
        except Exception:
            ch_hm = {}
    ch_hm = ch_hm if isinstance(ch_hm, dict) else {}
    hm = {**ch_hm, **proj_hm}
    rel = hm.get("path") or "headmark.png"
    path = _find_overlay_png_file(
        rel,
        channel_dir=_channel_dir_for_key(ch_key),
    )
    return (path, overlay_corner_opts(hm)) if path else (None, {})


class FfmpegProcessor:
    # Class-level cache for duration values (shared across all instances)
    _duration_cache = {}

    def __init__(self, pid, language, video_width=None, video_height=None):
        self.pid = pid
        # Get video dimensions from parameters or use defaults (1920x1080)
        self.width = int(video_width) if video_width else 1920
        self.height = int(video_height) if video_height else 1080
        # Calculate common overlay dimensions based on main dimensions
        self.overlay_width_large = self.width // 2  # For center video overlay
        self.overlay_height_large = self.height // 2
        self.overlay_width_small = int(self.width * 0.3)  # For sliding images
        self.overlay_height_small = int(self.height * 0.533)  # Maintain roughly square aspect
            
        self.language = language
        if language == "tw":
            self.font_video = FONT_7
            self.font_size = 16
            self.font_title = FONT_8
        else:
            self.font_video = FONT_4
            self.font_size = 16
            self.font_title = FONT_0
        
        # 验证并修复字体路径
        self._validate_and_fix_font_path()



    def run_ffmpeg_command(self, cmd):
        #print(f"------------\n{' '.join(cmd)}\n------------")
        result = subprocess.run(cmd, check=True, capture_output=True, text=True, encoding='utf-8', errors='ignore')
        return result



    nvenc_available = None
    def _check_nvenc_availability(self):
        if self.nvenc_available is not None:
            return self.nvenc_available

        try:
            cmd = [ffmpeg_path, "-encoders"]
            result = self.run_ffmpeg_command(cmd)
            self.nvenc_available = "h264_nvenc" in result.stdout
            return self.nvenc_available
        except Exception as e:
            print(f"⚠️  Could not check NVENC availability: {e}")
            self.nvenc_available = False
            return self.nvenc_available


    def _get_encoder_config(self):
        """Get encoder configuration based on resolution compatibility."""
        if self._check_nvenc_availability():
            return {
                "codec": "h264_nvenc",
                "preset": "fast",
                "quality": ["-cq", "18"],  # Use CQ for NVENC
                "hwaccel": ["-hwaccel", "cuda"]  # Specify GPU device
                #"hwaccel": ["-hwaccel_device", "0", "-hwaccel", "cuda"]  # Specify GPU device
            }
        else:
            return {
                "codec": "libx264",
                "preset": "medium",
                "quality": ["-crf", "18"],  # Use CRF for x264
                "hwaccel": []  # No hardware acceleration for software encoding
            }


    def _get_input_args(self):
        """Get input arguments (like hardware acceleration) based on resolution."""
        config = self._get_encoder_config()
        return config["hwaccel"]


    def _get_output_args(self):
        """Get output arguments (codec, preset, quality) based on resolution."""
        config = self._get_encoder_config()
        args = []
        
        # Add codec and quality settings
        args.extend(["-c:v", config["codec"]])
        args.extend(["-preset", config["preset"]])
        args.extend(config["quality"])
        
        return args


    def _build_encoder_args(self, width=None, height=None):
        """Build encoder arguments based on resolution - DEPRECATED, use _get_input_args and _get_output_args instead."""
        config = self._get_encoder_config(width, height)
        args = []
        
        # Add hardware acceleration if available
        args.extend(config["hwaccel"])
        
        # Add codec and quality settings
        args.extend(["-c:v", config["codec"]])
        args.extend(["-preset", config["preset"]])
        args.extend(config["quality"])
        
        return args

 
    def _get_scale_filter(self, width=None, height=None, fps=None):
        """Generate scale filter string with configurable dimensions and standardized fps"""
        if fps is None:
            fps = STANDARD_FPS
        if width is None:
            width = self.width
        if height is None:
            height = self.height
        return f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black,fps={fps}"


    def _get_simple_scale_filter(self, width=None, height=None, fps=None):
        """Generate simple scale filter string without padding but with standardized fps"""
        if fps is None:
            fps = STANDARD_FPS
        if width is None:
            width = self.width
        if height is None:
            height = self.height
        return f"scale={width}:{height},fps={fps}"

    
    def _ffmpeg_input_args(self, input, input2=None, input3=None):
        args = [
            ffmpeg_path, "-y",
        ]
        args.extend(self._get_input_args())
        args.extend([
            "-i", input
        ])
        if input2:
            args.extend([
                "-i", input2
            ])
        if input3:
            args.extend([
                "-i", input3
            ])
        return args


    def _get_audio_encode_args(self, bitrate="192k", sample_rate=None, channels=None, volume=None):
        if bitrate is None:
            return [ "-an" ]
        else:
            return [
                "-c:a", "aac",
                "-b:a", bitrate,
                "-ar", str(sample_rate or STANDARD_AUDIO_RATE),
                "-ac", str(channels or STANDARD_AUDIO_CHANNELS)
            ]
    
    
    def _get_video_output_args(self, fps=None, pix_fmt="yuv420p", keyframe_interval=True):
        args = [
            "-pix_fmt", pix_fmt,
            "-r", str(fps or STANDARD_FPS)
        ]
        args.extend(self._get_output_args())
        
        if keyframe_interval:
            fps_val = fps or STANDARD_FPS
            args.extend([
                "-g", str(fps_val),  # GOP size (keyframe interval)
                "-keyint_min", str(fps_val),  # Minimum keyframe interval
                "-sc_threshold", "0"  # Disable scene detection
            ])
        
        return args


    def _get_output_optimization_args(self, vsync=None, faststart=True, avoid_negative_ts=True):
        args = []
        
        if vsync:
            args.extend(["-vsync", vsync])
        
        if faststart:
            args.extend(["-movflags", "+faststart"])
        
        if avoid_negative_ts:
            args.extend(["-avoid_negative_ts", "make_zero"])
        
        return args
    

    def _validate_and_fix_font_path(self):
        """验证并修复字体路径，确保字体文件存在"""
        original_path = self.font_video["path"]
        
        # 尝试多种路径格式
        possible_paths = [
            original_path,  # 原始路径
            original_path.replace("/", "\\"),  # 转换为 Windows 路径
            os.path.abspath(original_path),  # 绝对路径
            os.path.abspath(original_path.replace("/", "\\")),  # Windows 绝对路径
        ]
        
        # 检查哪个路径是有效的
        for path in possible_paths:
            if os.path.exists(path):
                if path != original_path:
                    print(f"✅ 找到有效字体路径: {path}")
                    # 更新字体路径
                    self.font_video = {
                        "name": self.font_video["name"],
                        "path": path
                    }
                else:
                    print(f"✅ 原始字体路径有效: {path}")
                return
        
        print(f"⚠️  警告: 未找到字体文件，尝试的路径:")
        for path in possible_paths:
            print(f"  ❌ {path}")
        print(f"  将尝试使用系统默认字体")


    @property
    def temp_dir(self):
        """动态获取临时目录路径，确保使用最新的 pid"""
        return os.path.abspath(config.get_temp_path(self.pid))


    def convert_to_mp4(self, input_path):
        output_path = config.get_temp_file(self.pid, "mp4")
        """Converts a video file to MP4 format and resizes to configured dimensions."""
        try:
            cmd = self._ffmpeg_input_args(input_path)
            cmd.extend(self._get_video_output_args())
            cmd.extend(self._get_audio_encode_args())
            cmd.extend(self._get_output_optimization_args())
            cmd.extend([
                "-vf", self._get_scale_filter(),
                output_path
            ])
            
            print(f"🔄 Converting to MP4 and resizing to {self.width}x{self.height}: {input_path}")
            self.run_ffmpeg_command(cmd)
            print(f"✅ Successfully converted and resized: {output_path}")
        except subprocess.CalledProcessError as e:
            print(f"❌ FFmpeg Error converting to MP4: {e.stderr}")

        return output_path



    def refps_video(self, video_path:str, fps:int) -> str:
        try:
            output_path = config.get_temp_file(self.pid, "mp4")

            cmd = [
                ffmpeg_path,
                "-i", video_path,
                "-vf", "fps="+str(fps),
                "-c:v", "libx264",
                "-crf", "18",
                "-preset", "medium",
            ]
            cmd.extend(self._get_audio_encode_args())
            cmd.append(output_path)
            
            self.run_ffmpeg_command(cmd)
            return output_path
        except subprocess.CalledProcessError as e:
            print(f"FFmpeg Error 1: {e.stderr}")


    def resize_video(self, video_path, width, height, startx=None, starty=None, _probe=None):
        """将视频缩放到目标分辨率；若与目标同尺寸（允许少量像素容差）且无裁剪则直接返回原路径，避免整文件复制或重编码。

        _probe: 可选，为 probe_video_stream_basic 的返回值，避免与 GUI 重复 ffprobe。
        """
        try:
            if _probe is not None:
                crop_width = _probe.get("width")
                crop_height = _probe.get("height")
                src_fps = _probe.get("fps")
            else:
                crop_width, crop_height, src_fps = self._probe_video_size_and_fps(video_path)
                if crop_width is None or crop_height is None:
                    crop_width, crop_height = self.get_resolution(video_path)
                    if crop_width is None or crop_height is None:
                        return None
                if src_fps is None:
                    src_fps = self.get_video_fps(video_path)

            x_y_ratio = (float(crop_width) / float(crop_height))
            if x_y_ratio > 1.0:
                x_y_ratio = 16.0 / 9.0
            else:
                x_y_ratio = 9.0 / 16.0

            if height is None and width is None:
                height = crop_height
                width = crop_width
            elif width is None:
                width = int(height * x_y_ratio)
            elif height is None:
                height = int(width / x_y_ratio)

            need_crop = (startx is not None and startx != 0) or (starty is not None and starty != 0)
            tol = DIMENSION_MATCH_TOLERANCE_PX
            need_scale = (abs(crop_height - height) > tol or abs(crop_width - width) > tol)
            # 20261209: 帧率也要是 STANDARD_FPS（48）。尺寸对了但帧率不对（24/30/50/60…）也要重编码，
            # 这样导入进来的每个视频都是 标准分辨率 + STANDARD_FPS。读不出帧率时不强制重编码。
            need_fps = bool(src_fps) and int(src_fps) != STANDARD_FPS

            # 无需缩放、无需裁剪、帧率已是标准：直接沿用原文件（避免大文件 shutil.copy2）
            if not need_scale and not need_crop and not need_fps:
                print(
                    f"📋 No resize needed ({crop_width}x{crop_height} ≈ target {width}x{height}, {src_fps}fps), "
                    f"using original: {os.path.basename(video_path)}"
                )
                return video_path

            output_path = config.get_temp_file(self.pid, "mp4")

            # Normalize startx and starty (default to 0 if None)
            if startx is None:
                startx = 0
            if starty is None:
                starty = 0

            # 20261209: 源帧率 < 40（24/25/29.97/30…）时先用 RIFE AI 补帧到 STANDARD_FPS（48），画面更顺；
            # >= 40（50/59.94/60…）或补帧不可用 / 失败时，照旧用下面的 ffmpeg fps=/-r（只会重复或丢帧）。
            if need_fps and rife_interpolator.should_interpolate(src_fps):
                if self._resize_with_rife(video_path, output_path, width, height, startx, starty):
                    return output_path
                print(f"⚠️ RIFE 补帧没成功，退回 ffmpeg 直接转 {STANDARD_FPS} 帧（重复帧）：{os.path.basename(video_path)}")

            out_fps = self._output_fps_for_resize_encode(src_fps)
            cmd = self._build_resize_command(
                video_path, output_path, width, height, startx, starty, output_fps=out_fps
            )
            
            print(f"🔧 Executing FFmpeg command for resize_video: {' '.join(cmd)}")
            self.run_ffmpeg_command(cmd)
            return output_path
            
        except subprocess.CalledProcessError as e:
            print(f"❌ FFmpeg processing failed with exit code {e.returncode}: {e.stderr}")
            return None
        except Exception as e:
            print(f"❌ Error in resize_video: {e}")
            return None


    def trim_video(self, video_path, start_time=0, end_time=None, volume=1.0, speed=1.0):
        """
        裁剪视频片段；``speed`` 为播放倍率（0.7–1.2：>1 加速，<1 减速），音画同步变速。
        """
        try:
            speed = float(speed or 1.0)
            if speed <= 0:
                speed = 1.0
            duration = self.get_duration(video_path) or 0.0
            if end_time is None or end_time > duration:
                end_time = duration
            need_time_cut = (start_time > 0 or end_time < duration)
            need_speed = abs(speed - 1.0) > 0.001

            # t177u: 整段、不变速时也要是标准帧率；MiniMax 等 24fps 原片直接拷贝进项目会和标准帧率（STANDARD_FPS，现在 48）的轨道错位（播放加速 / 末尾定格）。
            same_fps = (self.get_video_fps(video_path) or 0) == STANDARD_FPS
            if not need_time_cut and not need_speed and volume == 1.0 and same_fps:
                output_path = config.get_temp_file(self.pid, "mp4")
                shutil.copy2(video_path, output_path)
                print(f"📋 No changes needed, copying file: {os.path.basename(video_path)}")
                return output_path

            output_path = config.get_temp_file(self.pid, "mp4")
            if need_speed:
                cmd = self._build_trim_speed_command(
                    video_path, output_path, start_time, end_time, volume, speed
                )
            else:
                cmd = self._build_trim_command(
                    video_path, output_path, start_time, end_time, volume
                )

            print(f"🔧 Executing FFmpeg command for trim_video: {' '.join(cmd)}")
            self.run_ffmpeg_command(cmd)
            return output_path

        except subprocess.CalledProcessError as e:
            print(f"❌ FFmpeg processing failed with exit code {e.returncode}: {e.stderr}")
            return None
        except Exception as e:
            print(f"❌ Error in trim_video: {e}")
            return None


    def _build_resize_command(self, video_path, output_path, target_width, target_height, startx=0, starty=0, output_fps=None):
        """Build FFmpeg command for video resizing with optional cropping."""
        cmd = self._ffmpeg_input_args(video_path)

        vf_filter = self._resize_vf_filter(video_path, target_width, target_height, startx, starty)

        out_fps = output_fps if output_fps is not None else STANDARD_FPS
        cmd.extend(self._get_video_output_args(keyframe_interval=False, fps=out_fps))

        if self.has_audio_stream(video_path):
            cmd.extend(self._get_audio_encode_args())

        cmd.extend(["-sc_threshold", "0"])
        cmd.extend(self._get_output_optimization_args())
        cmd.extend([
            "-vf", vf_filter,
            output_path
        ])

        return cmd


    def _resize_vf_filter(self, video_path, target_width, target_height, startx=0, starty=0):
        """resize 用的 -vf（可选裁剪 + 缩放）；ffmpeg 路径和 RIFE 补帧路径共用。"""
        startx = startx or 0
        starty = starty or 0
        if startx != 0 or starty != 0:
            original_width, original_height = self.get_resolution(video_path)
            crop_w = min(target_width, original_width - startx)
            crop_h = min(target_height, original_height - starty)
            return f"crop={crop_w}:{crop_h}:{startx}:{starty},scale={target_width}:{target_height}"
        return f"scale={target_width}:{target_height}"


    def _resize_with_rife(self, video_path, output_path, width, height, startx=0, starty=0):
        """20261209: RIFE 在源分辨率上补帧到 STANDARD_FPS，然后用和 ffmpeg 路径一样的滤镜缩放 / 裁剪、编码、带音轨。
        成功返回 True；失败返回 False（调用方退回 ffmpeg）。"""
        try:
            vf_filter = self._resize_vf_filter(video_path, width, height, startx, starty)
            has_audio = self.has_audio_stream(video_path)
            enc = list(self._get_video_output_args(keyframe_interval=False, fps=STANDARD_FPS))
            if has_audio:
                enc.extend(self._get_audio_encode_args())
            enc.extend(["-sc_threshold", "0"])
            enc.extend(self._get_output_optimization_args())
            res = rife_interpolator.interpolate_and_encode(
                video_path, output_path, STANDARD_FPS, vf_filter, enc, has_audio,
                ffmpeg=ffmpeg_path, ffprobe=ffprobe_path,
            )
            return bool(res)
        except Exception as e:
            print(f"⚠️ RIFE 补帧出错：{e}")
            return False


    def _build_trim_command(self, video_path, output_path, start_time, end_time, volume):
        cmd = self._ffmpeg_input_args(video_path)

        cmd.extend(self._get_video_output_args(keyframe_interval=False))
        
        if self.has_audio_stream(video_path) and volume > 0.0:
            if volume != 1.0:
                cmd.extend(["-af", f"volume={volume}"])
            cmd.extend(self._get_audio_encode_args())
        
        cmd.extend(self._get_output_optimization_args())
        #cmd.extend(["-sc_threshold", "0"])
        cmd.extend([
            "-ss", str(start_time), 
            "-to", str(end_time),
            output_path
            ])
        return cmd

    def _build_trim_speed_command(
        self, video_path, output_path, start_time, end_time, volume, speed
    ):
        """裁剪选中区间并按 ``speed`` 倍率同步变速（setpts + atempo）。"""
        speed = max(0.5, min(2.0, float(speed)))
        cmd = [
            ffmpeg_path, "-y",
            "-ss", str(start_time),
            "-to", str(end_time),
            "-i", video_path,
        ]
        has_audio = self.has_audio_stream(video_path) and volume > 0.0
        vf = f"setpts=PTS-STARTPTS,setpts=PTS/{speed:.6f}"
        if has_audio:
            af_parts = ["asetpts=PTS-STARTPTS", f"atempo={speed:.6f}"]
            if volume != 1.0:
                af_parts.append(f"volume={volume}")
            af = ",".join(af_parts)
            cmd.extend([
                "-filter_complex", f"[0:v]{vf}[v];[0:a]{af}[a]",
                "-map", "[v]", "-map", "[a]",
            ])
        else:
            cmd.extend(["-vf", vf])
        cmd.extend(self._get_video_output_args(keyframe_interval=False))
        if has_audio:
            cmd.extend(self._get_audio_encode_args())
        elif volume <= 0.0:
            cmd.append("-an")
        cmd.extend(self._get_output_optimization_args())
        cmd.append(output_path)
        return cmd


    def image_audio_to_video(self, image_path, audio_path, animation_choice=1):
        # create video from image and audio, and save to video_path, keep full duration of audio
        # animation_choice: 1=still, 2=move left, 3=move right
        try:
            video_path = config.get_temp_file(self.pid, "mp4")

            # 根据动画选择构建视频滤镜
            vf_filter = self._build_animation_filter(animation_choice)

            # -loop 1 必须作为图片的【输入选项】放在 -i image_path 前，否则图片只算一帧，-shortest 会按最短流截断导致输出只有一帧
            cmd = [
                ffmpeg_path, "-y",
            ]
            cmd.extend(self._get_input_args())
            cmd.extend([
                "-loop", "1",
                "-i", image_path,
                "-i", audio_path,
            ])
            cmd.extend(self._get_audio_encode_args())
            cmd.extend(self._get_video_output_args(keyframe_interval=True))
            cmd.extend(self._get_output_optimization_args())
            cmd.extend([
                "-shortest",  # 以音频时长为准截断（图片因 -loop 1 为“无限长”）
                "-vf", vf_filter,
                video_path
            ])

            self.run_ffmpeg_command(cmd)
        except subprocess.CalledProcessError as e:
            print(f"FFmpeg Error 1: {e.stderr}")

        return video_path
    

    def _build_animation_filter(self, animation_choice):
        """构建动画滤镜"""
        base_filter = self._get_scale_filter()
        
        if animation_choice == 1:  # 静止
            return base_filter
            
        elif animation_choice == 2:  # 向左移动
            # 创建图像放大并从右向左平移的效果
            return f"{base_filter},scale=iw*1.2:ih*1.2,crop={self.width}:{self.height}:(iw-ow)*(1-t/10):0"
            
        elif animation_choice == 3:  # 向右移动
            # 创建图像放大并从左向右平移的效果  
            return f"{base_filter},scale=iw*1.2:ih*1.2,crop={self.width}:{self.height}:(iw-ow)*(t/10):0"
            
        elif animation_choice == 4:  # 动画效果
            # 创建缓慢缩放效果
            return f"{base_filter},scale=iw*(1+0.1*sin(t*0.5)):ih*(1+0.1*sin(t*0.5))"
            
        else:  # 默认静止
            return base_filter


    def video_audio_mix(self, video_path, audio_path, volume=1.0, audio_mix_position=0.0, match_audio_length=False):
        try:
            output_path = config.get_temp_file(self.pid, "mp4")
            # Get durations to determine if we need to extend video
            video_duration = self.get_duration(video_path)
            audio_duration = self.get_duration(audio_path)
            
            # Check if video has audio stream
            has_audio = self.has_audio_stream(video_path)
            
            print(f"🎬 Video duration: {video_duration:.2f}s, Audio duration: {audio_duration:.2f}s")
            print(f"🔊 Video has audio: {has_audio}, Target volume: {volume}, Mix position: {audio_mix_position:.2f}s")
            
            # Special case: volume=0 means we want to keep only original video audio (mute the new audio)
            if volume == 0.0:
                if has_audio:
                    # Video has audio, volume=0 means don't add new audio at all, just copy video
                    print(f"⚠️  Volume is 0, copying video without adding new audio")
                    import shutil
                    shutil.copy2(video_path, output_path)
                    return output_path
                else:
                    # Video has no audio, volume=0 doesn't make sense, treat as volume=1.0
                    print(f"⚠️  Volume is 0 but video has no audio, treating as volume=1.0")
                    volume = 1.0
            
            if match_audio_length and audio_duration > video_duration:
                # Audio is longer, extend video to match audio duration
                self.extend_video_with_last_frame(video_path, audio_path, output_path)
            else:
                # Get dynamic encoder configuration
                cmd = self._ffmpeg_input_args(video_path, audio_path)
                
                if has_audio:
                    # Video has audio - mix both audio streams
                    if audio_mix_position != 0.0:
                        # Delay the new audio to start at audio_mix_position
                        delay_ms = int(audio_mix_position * 1000)
                        audio_filter = f"[0:a]volume=1.0[a0];[1:a]volume={volume},adelay={delay_ms}|{delay_ms}[a1];[a0][a1]amix=inputs=2:duration=first:dropout_transition=2"
                    else:
                        # No delay - mix from start
                        audio_filter = f"[0:a]volume=1.0[a0];[1:a]volume={volume}[a1];[a0][a1]amix=inputs=2:duration=first:dropout_transition=2"
                    
                    cmd.extend([
                        "-map", "0:v:0",      # Map video from first input
                        "-filter_complex", audio_filter,  # Mix audio streams
                    ])
                else:
                    # Video has no audio - add the audio with optional delay
                    if audio_mix_position != 0.0:
                        # Add audio from specified position
                        delay_ms = int(audio_mix_position * 1000)
                        if volume != 1.0:
                            audio_filter = f"[1:a]volume={volume},adelay={delay_ms}|{delay_ms}[a]"
                        else:
                            audio_filter = f"[1:a]adelay={delay_ms}|{delay_ms}[a]"
                        
                        cmd.extend([
                            "-map", "0:v:0",
                            "-filter_complex", audio_filter,
                            "-map", "[a]"
                        ])
                    else:
                        # No delay - add from start
                        if volume != 1.0:
                            cmd.extend([
                                "-map", "0:v:0",
                                "-filter:a", f"volume={volume}",
                                "-map", "1:a:0"
                            ])
                        else:
                            cmd.extend([
                                "-map", "0:v:0",
                                "-map", "1:a:0"
                            ])
                
                cmd.extend(self._get_audio_encode_args())
                cmd.extend(self._get_video_output_args(keyframe_interval=True))
                cmd.extend(self._get_output_optimization_args())
                cmd.extend([
                    "-shortest",
                    output_path
                ])
            
                self.run_ffmpeg_command(cmd)
            
            # Verify final duration
            final_duration = self.get_duration(output_path)
            print(f"✅ Video audio mix complete. Final duration: {final_duration:.2f}s")
            
        except subprocess.CalledProcessError as e:
            print(f"FFmpeg Error 2: {e.stderr}")
            return None

        return output_path


    def extract_audio_segment(
        self,
        audio_path,
        start_time,
        duration,
        fade_in_duration=0,
        fade_out_duration=0,
    ):
        """
        从音频文件中提取指定时间段，可选在开头淡入、末尾淡出（秒）。
        多段拼接时通常只在首段用 fade_in、末段用 fade_out，中间段两者均为 0。
        Returns: 临时 wav 路径，失败返回 None
        """
        try:
            if duration <= 0:
                return None
            output_path = config.get_temp_file(self.pid, "wav")
            fade_in = min(fade_in_duration, duration) if fade_in_duration > 0 else 0
            fade_out = min(fade_out_duration, duration) if fade_out_duration > 0 else 0
            if fade_in + fade_out > duration > 0:
                scale = duration / (fade_in + fade_out)
                fade_in *= scale
                fade_out *= scale
            fade_st = max(0.0, duration - fade_out)
            af_filter = (
                f"[0:a]atrim=start={start_time:.6f}:duration={duration:.6f},asetpts=PTS-STARTPTS"
            )
            if fade_in > 0.01:
                af_filter += f",afade=t=in:st=0:d={fade_in:.6f}"
            if fade_out > 0.01:
                af_filter += f",afade=t=out:st={fade_st:.6f}:d={fade_out:.6f}"
            af_filter += "[a]"
            cmd = [
                ffmpeg_path, "-y",
                "-i", audio_path,
                "-filter_complex", af_filter,
                "-map", "[a]",
                "-ac", "2",
                "-ar", str(STANDARD_AUDIO_RATE),
                output_path
            ]
            self.run_ffmpeg_command(cmd)
            return output_path
        except subprocess.CalledProcessError as e:
            print(f"extract_audio_segment 出错: {e.stderr}")
            return None


    def to_webp(self, image_path):
        output_path = config.get_temp_file(self.pid, "webp")
        self.run_ffmpeg_command([
            ffmpeg_path, "-y",
            "-i", image_path,
            output_path
        ])
        return output_path


    def extend_video(self, video_path, extend_duration):
        """
        用最后一帧克隆延长视频末尾 extend_duration 秒。
        Args:
            video_path: 输入视频路径
            extend_duration: 延长秒数 (<=0 则直接返回原路径)
        Returns:
            延长后的视频路径（临时文件），失败或 extend_duration<=0 则返回原路径
        """
        if not video_path or extend_duration <= 0:
            return video_path
        try:
            output_path = config.get_temp_file(self.pid, "mp4")
            cmd = self._ffmpeg_input_args(video_path)
            has_audio = self.has_audio_stream(video_path)
            if has_audio:
                cmd.extend(["-af", f"apad=pad_dur={extend_duration:.5f}"])
                cmd.extend(self._get_audio_encode_args())
            cmd.extend(self._get_video_output_args(keyframe_interval=True))
            cmd.extend(self._get_output_optimization_args())
            cmd.extend([
                "-vf", f"tpad=stop_duration={extend_duration:.5f}:stop_mode=clone",
                output_path
            ])
            self.run_ffmpeg_command(cmd)
            return output_path if os.path.exists(output_path) else video_path
        except Exception as e:
            print(f"❌ extend_video 出错: {e}")
            return video_path

    def extend_video_with_last_frame(self, video_path, audio_path, output_path):
        """
        Extend video by cloning the last frame to match audio duration.
        
        Args:
            video_path: Path to input video file
            audio_path: Path to input audio file
            output_path: Path to output video file
        """
        # Get durations
        video_duration = self.get_duration(video_path)
        audio_duration = self.get_duration(audio_path)
        
        # Audio is significantly longer, extend video to match audio duration
        print(f"🔄 Extending video to match audio length ({audio_duration:.2f}s)")
        
        # Use tpad filter to extend video with last frame (requires re-encode)
        video_extend_duration = audio_duration - video_duration
        video_filter = f"tpad=stop_duration={video_extend_duration:.5f}:stop_mode=clone"

        cmd = self._ffmpeg_input_args(video_path, audio_path)
        cmd.extend(self._get_audio_encode_args(channels=2, sample_rate=44100))
        cmd.extend(self._get_video_output_args(keyframe_interval=True))
        cmd.extend(self._get_output_optimization_args())
        cmd.extend([
            "-vf", video_filter,
            "-map", "0:v:0",
            "-map", "1:a:0",
            output_path
        ])
        
        self.run_ffmpeg_command(cmd)


    def add_left_right_picture_in_picture(self, background_video, overlay_video_left, overlay_video_right, ratio, delay_time, edge_blur=20):
        output_path = config.get_temp_file(self.pid, "mp4")
        
        # If both overlays are None, re-encode to ensure consistency
        if overlay_video_left is None and overlay_video_right is None:
            cmd = self._ffmpeg_input_args(background_video)
            cmd.extend(self._get_video_output_args(keyframe_interval=False))
            cmd.extend(self._get_audio_encode_args())
            self.run_ffmpeg_command(cmd)
            return output_path
        
        # Get background video dimensions and duration
        bg_width, bg_height = self.get_resolution(background_video)
        bg_duration = self.get_duration(background_video)
        
        # Calculate target height for overlays
        overlay_height = int(bg_height * ratio)
        
        cmd = self._ffmpeg_input_args(background_video)
        
        # Calculate overlay end time for display purposes
        overlay_end_time = bg_duration  # Default to background duration
        
        if overlay_video_left is not None and overlay_video_right is not None:
            # Both overlays present
            # Get overlay durations
            left_duration = self.get_duration(overlay_video_left)
            right_duration = self.get_duration(overlay_video_right)
            # Calculate how long each overlay should actually play
            left_play_duration = min(left_duration, bg_duration - delay_time)
            right_play_duration = min(right_duration, bg_duration - delay_time)
            overlay_end_time = min(delay_time + min(left_play_duration, right_play_duration), bg_duration)
            
            # CRITICAL: Use trim to cut overlay videos to exactly the duration they should play
            # This prevents FFmpeg from processing extra frames that cause speed issues
            # Add edge blur effect to overlay videos for smooth blending (using yuva444p for full chroma resolution)
            filter_complex = (
                f"[1:v]trim=duration={left_play_duration},setpts=PTS-STARTPTS+{delay_time}/TB,scale=-1:{overlay_height},"
                f"format=yuva444p,geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':"
                f"a='if(lt(X,{edge_blur}),255*X/{edge_blur},"
                f"if(lt(Y,{edge_blur}),255*Y/{edge_blur},"
                f"if(gt(X,W-{edge_blur}),255*(W-X)/{edge_blur},"
                f"if(gt(Y,H-{edge_blur}),255*(H-Y)/{edge_blur},255))))'[left];"
                f"[2:v]trim=duration={right_play_duration},setpts=PTS-STARTPTS+{delay_time}/TB,scale=-1:{overlay_height},"
                f"format=yuva444p,geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':"
                f"a='if(lt(X,{edge_blur}),255*X/{edge_blur},"
                f"if(lt(Y,{edge_blur}),255*Y/{edge_blur},"
                f"if(gt(X,W-{edge_blur}),255*(W-X)/{edge_blur},"
                f"if(gt(Y,H-{edge_blur}),255*(H-Y)/{edge_blur},255))))'[right];"
                f"[0:v][left]overlay=10:H-h-10[tmp];"
                f"[tmp][right]overlay=W-w-10:H-h-10[out]"
            )
            cmd.extend([
                "-i", overlay_video_left,
                "-i", overlay_video_right,
                "-filter_complex", filter_complex,
                "-map", "[out]",
                "-map", "0:a?",
            ])
        elif overlay_video_left is not None:
            # Only left overlay
            left_duration = self.get_duration(overlay_video_left)
            left_play_duration = min(left_duration, bg_duration - delay_time)
            overlay_end_time = delay_time + left_play_duration
            
            filter_complex = (
                f"[1:v]trim=duration={left_play_duration},setpts=PTS-STARTPTS+{delay_time}/TB,scale=-1:{overlay_height},"
                f"format=yuva444p,geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':"
                f"a='if(lt(X,{edge_blur}),255*X/{edge_blur},"
                f"if(lt(Y,{edge_blur}),255*Y/{edge_blur},"
                f"if(gt(X,W-{edge_blur}),255*(W-X)/{edge_blur},"
                f"if(gt(Y,H-{edge_blur}),255*(H-Y)/{edge_blur},255))))'[left];"
                f"[0:v][left]overlay=10:H-h-10[out]"
            )
            cmd.extend([
                "-i", overlay_video_left,
                "-filter_complex", filter_complex,
                "-map", "[out]",
                "-map", "0:a?",
            ])
        else:
            # Only right overlay
            right_duration = self.get_duration(overlay_video_right)
            right_play_duration = min(right_duration, bg_duration - delay_time)
            overlay_end_time = delay_time + right_play_duration
            
            filter_complex = (
                f"[1:v]trim=duration={right_play_duration},setpts=PTS-STARTPTS+{delay_time}/TB,scale=-1:{overlay_height},"
                f"format=yuva444p,geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':"
                f"a='if(lt(X,{edge_blur}),255*X/{edge_blur},"
                f"if(lt(Y,{edge_blur}),255*Y/{edge_blur},"
                f"if(gt(X,W-{edge_blur}),255*(W-X)/{edge_blur},"
                f"if(gt(Y,H-{edge_blur}),255*(H-Y)/{edge_blur},255))))'[right];"
                f"[0:v][right]overlay=W-w-10:H-h-10[out]"
            )
            cmd.extend([
                "-i", overlay_video_right,
                "-filter_complex", filter_complex,
                "-map", "[out]",
                "-map", "0:a?",
            ])
        
        # Use output parameters to handle frame rate conversion (not in filter chain)
        # This prevents speed issues and maintains proper sync
        cmd.extend(self._get_audio_encode_args())
        cmd.extend(self._get_video_output_args(keyframe_interval=False))
        cmd.extend(self._get_output_optimization_args())
        cmd.extend([
            "-t", str(bg_duration),  # CRITICAL: Limit output duration to background duration
            output_path
        ])
        
        # Print detailed debug information
        print(f"🖼️ Adding Left-Right Picture-in-Picture overlays:")
        print(f"   📹 Background: {bg_width}x{bg_height}, duration={bg_duration:.2f}s")
        print(f"   ✨ Edge blur: {edge_blur}px")
        
        if overlay_video_left is not None:
            left_w, left_h = self.get_resolution(overlay_video_left)
            left_dur = self.get_duration(overlay_video_left)
            left_actual = min(left_dur, bg_duration - delay_time)
            print(f"   ⬅️  Left overlay: {left_w}x{left_h}, original={left_dur:.2f}s → trimmed to {left_actual:.2f}s")
        
        if overlay_video_right is not None:
            right_w, right_h = self.get_resolution(overlay_video_right)
            right_dur = self.get_duration(overlay_video_right)
            right_actual = min(right_dur, bg_duration - delay_time)
            print(f"   ➡️  Right overlay: {right_w}x{right_h}, original={right_dur:.2f}s → trimmed to {right_actual:.2f}s")
        
        print(f"   ⏱️  Delay: {delay_time:.2f}s")
        print(f"   ⏹️  Overlay display: {delay_time:.2f}s to {overlay_end_time:.2f}s (duration: {overlay_end_time - delay_time:.2f}s)")
        print(f"   📐 Overlay height: {overlay_height}px ({ratio*100:.1f}% of background)")
        print(f"   🎯 Output duration: {bg_duration:.2f}s (forced with -t)")
        
        self.run_ffmpeg_command(cmd)
        return output_path

    # Composite overlap_video_path video onto main: main keeps its audio only; overlap contributes only video,
    # full length of overlap, from start_time until overlap ends. Main video is tpad-extended if needed so the overlay fits.
    def video_overlap(self, video_path, start_time, overlap_video_path):
        output_path = config.get_temp_file(self.pid, "mp4")
        main_duration = self.get_duration(video_path)
        overlap_duration = self.get_duration(overlap_video_path)
        start_time = float(start_time)

        if main_duration <= 0:
            print(f"video_overlap: invalid main duration for {video_path}")
            return None
        if overlap_duration <= 0:
            print(f"video_overlap: invalid overlap duration for {overlap_video_path}")
            return None
        if start_time < 0:
            print("video_overlap: start_time must be >= 0")
            return None
        if start_time >= main_duration:
            print(f"video_overlap: start_time {start_time}s beyond main duration {main_duration:.2f}s")
            return None

        out_duration = max(main_duration, start_time + overlap_duration)
        pad_main_video = max(0.0, out_duration - main_duration)
        bg_w, bg_h = self.get_resolution(video_path)
        has0a = self.has_audio_stream(video_path)

        filter_complex = (
            f"[0:v]tpad=stop_mode=clone:stop_duration={pad_main_video:.6f}[bg];"
            f"[1:v]trim=duration={overlap_duration},setpts=PTS-STARTPTS+{start_time}/TB,"
            f"scale={bg_w}:{bg_h}:force_original_aspect_ratio=decrease,"
            f"pad={bg_w}:{bg_h}:(ow-iw)/2:(oh-ih)/2,setsar=1[ov];"
            f"[bg][ov]overlay=0:0[outv]"
        )
        if has0a:
            filter_complex += f";[0:a]apad=whole_dur={out_duration:.6f}[outa]"

        cmd = self._ffmpeg_input_args(video_path, overlap_video_path)
        cmd.extend(["-filter_complex", filter_complex, "-map", "[outv]"])
        if has0a:
            cmd.extend(["-map", "[outa]"])
        else:
            cmd.append("-an")

        if has0a:
            cmd.extend(self._get_audio_encode_args())
        cmd.extend(self._get_video_output_args(keyframe_interval=False))
        cmd.extend(self._get_output_optimization_args())
        cmd.append(output_path)
        self.run_ffmpeg_command(cmd)
        return output_path


    def add_video_on_video(self, background_video, mix_video, start_time):
        """
        将 mix_video 全画幅叠在 background_video 之上：从 start_time 秒开始，持续到
        min(mix 时长, 背景剩余时长)；输出总时长与背景一致（不延长背景）。mix 更长则裁切。
        音频：背景与 mix 的音轨按时对齐混合（mix 从 start_time 起参与，时长与画面对齐）。
        """
        output_path = config.get_temp_file(self.pid, "mp4")
        bg_duration = self.get_duration(background_video)
        mix_duration = self.get_duration(mix_video)
        start_time = float(start_time)

        if bg_duration <= 0:
            print(f"add_video_on_video: invalid background duration for {background_video}")
            return None
        if mix_duration <= 0:
            print(f"add_video_on_video: invalid mix duration for {mix_video}")
            return None
        if start_time < 0:
            print("add_video_on_video: start_time must be >= 0")
            return None
        if start_time >= bg_duration:
            print(f"add_video_on_video: start_time {start_time}s beyond background duration {bg_duration:.2f}s")
            return None

        overlay_dur = min(mix_duration, bg_duration - start_time)
        if overlay_dur <= 0.001:
            print("add_video_on_video: overlay duration is zero")
            return None

        bg_w, bg_h = self.get_resolution(background_video)
        has0a = self.has_audio_stream(background_video)
        has1a = self.has_audio_stream(mix_video)
        delay_ms = max(0, int(round(start_time * 1000)))

        en_end = start_time + overlay_dur
        vf = (
            f"[0:v]setpts=PTS-STARTPTS[bgv];"
            f"[1:v]trim=duration={overlay_dur:.6f},setpts=PTS-STARTPTS+{start_time:.6f}/TB,"
            f"scale={bg_w}:{bg_h}:force_original_aspect_ratio=decrease,"
            f"pad={bg_w}:{bg_h}:(ow-iw)/2:(oh-ih)/2,setsar=1[ov];"
            f"[bgv][ov]overlay=0:0:enable='between(t,{start_time:.6f},{en_end:.6f})'[outv]"
        )

        cmd = self._ffmpeg_input_args(background_video, mix_video)
        if has0a and has1a:
            filter_complex = (
                vf
                + f";[0:a]volume=1.0[bgA];"
                f"[1:a]atrim=duration={overlay_dur:.6f},asetpts=PTS-STARTPTS,adelay={delay_ms}|{delay_ms}[mxA];"
                f"[bgA][mxA]amix=inputs=2:duration=first:dropout_transition=2[outa]"
            )
            cmd.extend(["-filter_complex", filter_complex, "-map", "[outv]", "-map", "[outa]"])
        elif has0a:
            cmd.extend(["-filter_complex", vf, "-map", "[outv]", "-map", "0:a:0"])
        elif has1a:
            filter_complex = (
                vf
                + f";anullsrc=r={STANDARD_AUDIO_RATE}:cl=stereo,atrim=duration={bg_duration:.6f},"
                f"asetpts=PTS-STARTPTS[bgA];"
                f"[1:a]atrim=duration={overlay_dur:.6f},asetpts=PTS-STARTPTS,adelay={delay_ms}|{delay_ms}[mxA];"
                f"[bgA][mxA]amix=inputs=2:duration=first:dropout_transition=2[outa]"
            )
            cmd.extend(["-filter_complex", filter_complex, "-map", "[outv]", "-map", "[outa]"])
        else:
            cmd.extend(["-filter_complex", vf, "-map", "[outv]", "-an"])

        if has0a or has1a:
            cmd.extend(self._get_audio_encode_args())

        cmd.extend(self._get_video_output_args(keyframe_interval=False))
        cmd.extend(self._get_output_optimization_args())
        cmd.extend(["-t", f"{bg_duration:.6f}", output_path])

        print(
            f"🎬 add_video_on_video: bg={bg_duration:.2f}s, mix={mix_duration:.2f}s, "
            f"start={start_time:.2f}s, overlay={overlay_dur:.2f}s → {output_path}"
        )
        self.run_ffmpeg_command(cmd)
        return output_path


    def add_audio_to_video(
        self,
        video_path,
        audio_path,
        match_audio_length=True,
        when_longer="speed",
    ):
        temp_file = config.get_temp_file(self.pid, "mp4")
        
        try:
            if not self.has_audio_stream(video_path):
                change_ratio_to_match_audio_length = True
                
            audio_duration = self.get_duration(audio_path)

            if match_audio_length:
                video_duration = self.get_video_stream_duration(video_path)
                duration_diff = audio_duration - video_duration

                if duration_diff > 0.1 or duration_diff < -0.1:
                    video_path = self.adjust_video_to_duration(
                        video_path, audio_duration, when_longer=when_longer
                    )
                    self.invalidate_duration_cache(video_path)

            cmd = self._ffmpeg_input_args(video_path, audio_path)

            cmd.extend(self._get_audio_encode_args())
            cmd.extend(self._get_video_output_args(keyframe_interval=False))
            cmd.extend(self._get_output_optimization_args())
            cmd.extend([
                "-map", "0:v:0",
                "-map", "1:a:0",
                "-t", str(audio_duration),  # 明确指定输出时长等于音频时长
                temp_file
            ])
            self.run_ffmpeg_command(cmd)
            
            # 检查生成的文件时长
            output_duration = self.get_duration(temp_file)
            print(f"🎬 生成文件时长: {output_duration:.2f}s (预期: 音频={audio_duration:.2f}s)")

        except subprocess.CalledProcessError as e:
            print(f"FFmpeg Error adding audio to video: {e.stderr}")

        return temp_file


    def has_audio_stream(self, video_path):
        """检测视频文件是否包含音频轨道"""
        try:
            result = self.run_ffmpeg_command([
                ffprobe_path,
                "-v", "error",
                "-select_streams", "a:0",
                "-show_entries", "stream=codec_type",
                "-of", "csv=p=0",
                video_path
            ])
            
            # 如果命令执行成功且输出包含"audio"，则认为有音频流
            has_audio = result.returncode == 0 and result.stdout.strip() == "audio"
            print(f"音频检测 - 文件: {video_path}, 有音频: {has_audio}, 输出: '{result.stdout.strip()}', 错误码: {result.returncode}")
            return has_audio
        except Exception as e:
            print(f"音频检测异常 - 文件: {video_path}, 错误: {e}")
            return False


    def get_video_fps(self, video_path: str) -> int:
        """Get the FPS of a video"""
        try:
            result = self.run_ffmpeg_command([
                ffprobe_path,
                "-v", "quiet",
                "-select_streams", "v",
                "-show_entries", "stream=r_frame_rate",
                "-of", "default=noprint_wrappers=1:nokey=1",
                video_path
            ])

            fps_str = result.stdout.strip()
            
            # Handle fractional FPS like "30000/1001"  
            # '24/1\n90000/1'
            if '\n' in fps_str:
                fps_str = fps_str.split('\n')[0]
            if '/' in fps_str:
                numerator, denominator = fps_str.split('/')
                fps = float(numerator) / float(denominator)
            else:
                fps = float(fps_str)
            
            return int(round(fps))
        except Exception as e:
            print(f"Error getting video FPS: {e}")
            return None


    # to fade the video with fade_in_length and fade_out_length, without aLpha channel
    def fade_video(self, video_path, fade_in_length, fade_out_length, audio_fade=True):
        output_path = config.get_temp_file(self.pid, "mp4")
        video_length = self.get_duration(video_path)
        has_audio = self.has_audio_stream(video_path)

        try:
            fade_out_start = max(0, video_length - fade_out_length)
            
            # 构建视频滤镜链 (不使用 alpha 通道)
            vf_parts = []
            
            # 添加淡入效果 (不使用 alpha 通道)
            if fade_in_length > 0:
                vf_parts.append(f"fade=t=in:st=0:d={fade_in_length}")
                print(f"🎬 添加淡入效果(无alpha通道): fade_in_length={fade_in_length}")
                
                # 检查fade参数是否合理
                if fade_in_length >= video_length / 2:
                    print(f"⚠️ 警告：fade_in_length ({fade_in_length}) 太长，可能覆盖整个视频!")
            
            # 添加淡出效果 (不使用 alpha 通道)
            if fade_out_length > 0:
                vf_parts.append(f"fade=t=out:st={fade_out_start}:d={fade_out_length}")
                print(f"🎬 添加淡出效果(无alpha通道): fade_out_length={fade_out_length}, fade_out_start={fade_out_start}, video_length={video_length}")
                
                # 检查fade参数是否合理
                if fade_out_start >= video_length:
                    print(f"⚠️ 警告：fade_out_start ({fade_out_start}) >= video_length ({video_length})，fade out可能不会生效!")
                if fade_out_length >= video_length / 2:
                    print(f"⚠️ 警告：fade_out_length ({fade_out_length}) 太长，可能覆盖整个视频!")
            
            cmd = [
                ffmpeg_path, "-y",
                "-hwaccel", "cuda",
                "-i", video_path
            ]
            
            # 只在有滤镜时添加 -vf 参数
            if vf_parts:
                cmd.extend(["-vf", ",".join(vf_parts)])
            
            # 音频处理逻辑 - 对音频同样应用淡入淡出效果
            if has_audio:
                if audio_fade and (float(fade_in_length or 0) > 0 or float(fade_out_length or 0) > 0):
                    audio_filters = []
                    if fade_in_length > 0:
                        audio_filters.append(f"afade=t=in:st=0:d={fade_in_length}")
                    if fade_out_length > 0:
                        audio_fade_out_start = max(0, video_length - fade_out_length)
                        audio_filters.append(f"afade=t=out:st={audio_fade_out_start}:d={fade_out_length}")
                    if audio_filters:
                        cmd.extend(["-af", ",".join(audio_filters)])
                        print(f"🔊 添加音频淡变滤镜: {','.join(audio_filters)}")
                    cmd.extend(self._get_audio_encode_args())
                else:
                    # 只淡画面：音轨原样重编码（配声模式或未勾选同时淡变声音）
                    cmd.extend(self._get_audio_encode_args())
                    print("🔊 保留原声音轨（不施加 afade）")

            cmd.extend([
                "-c:v", "libx264",
                "-crf", "23",
                "-preset", "medium",
            ])
            cmd.extend(self._get_output_optimization_args())
            cmd.append(output_path)

            print(f"🔧 FFmpeg命令: {' '.join(cmd)}")
            self.run_ffmpeg_command(cmd)
            
            audio_info = ""
            if has_audio:
                audio_info = f"，音频: 淡入淡出 (淡入: {fade_in_length}s, 淡出: {fade_out_length}s)"
            else:
                audio_info = "，音频: 无"
            print(f"✅ 成功添加视频淡入淡出效果(无alpha通道) (淡入: {fade_in_length}s, 淡出: {fade_out_length}s){audio_info}")
            
        except Exception as e:
            print(f"❌ fade_video出错: {e}")

        return output_path


    def extract_frame(self, video_path, first):
        frame_path = os.path.join(self.temp_dir, f"frame_{uuid.uuid4().hex[:8]}.webp")
        try:
            if first:
                self.run_ffmpeg_command([
                    ffmpeg_path, "-y",
                    "-i", video_path,
                    "-vframes", "1",  # 只提取一帧（第一帧）
                    "-c:v", "libwebp",  # 使用 WebP 编码器
                    "-compression_level", "4",  # 压缩级别 (0-6, 4为平衡速度和质量)
                    "-q:v", "75",  # 质量参数 (0-100, 75为高质量)
                    frame_path
                ])
            else:
                # 用 duration 计算最后一帧位置，避免 -sseof -0.1 在极短视频上失败
                duration = self.get_duration(video_path)
                if duration < 0.2:  # 视频极短，直接取第一帧
                    return self.extract_frame(video_path, True)
                seek_pos = max(0, duration - 0.15)  # 末尾前 0.15 秒
                self.run_ffmpeg_command([
                    ffmpeg_path, "-y",
                    "-ss", str(seek_pos),
                    "-i", video_path,
                    "-vframes", "1",  # 只提取一帧
                    "-c:v", "libwebp",  # 使用 WebP 编码器
                    "-compression_level", "4",  # 压缩级别 (0-6, 4为平衡速度和质量)
                    "-q:v", "75",  # 质量参数 (0-100, 75为高质量)
                    frame_path
                ])
            return frame_path
            
        except Exception as e:
            print(f"❌ Error extracting frame: {e}")
            return None

    def extract_frame_at(self, video_path, seconds):
        """取出视频在指定秒数的那一帧。

        秒数小于等于 0 取第一帧；大于等于视频长度取最后一帧。
        """
        try:
            stamp = float(seconds)
        except (TypeError, ValueError):
            stamp = 0.0
        duration = float(self.get_duration(video_path) or 0.0)
        if stamp <= 0:
            return self.extract_frame(video_path, True)
        if duration > 0 and stamp >= duration:
            return self.extract_frame(video_path, False)
        frame_path = os.path.join(self.temp_dir, f"frame_{uuid.uuid4().hex[:8]}.webp")
        try:
            self.run_ffmpeg_command([
                ffmpeg_path, "-y",
                "-ss", str(stamp),
                "-i", video_path,
                "-vframes", "1",
                "-c:v", "libwebp",
                "-compression_level", "4",
                "-q:v", "75",
                frame_path,
            ])
            return frame_path
        except Exception as e:
            print(f"❌ Error extracting frame at {stamp}: {e}")
            return None


    def video_fade(self, video_path, fade_in_length, fade_out_length, audio_fade):
        output_path = config.get_temp_file(self.pid, "mov")
        video_length = self.get_duration(video_path)
        has_audio = self.has_audio_stream(video_path)

        try:
            fade_out_start = max(0, video_length - fade_out_length)
            
            # 构建视频滤镜链
            vf_parts = ["format=rgba"]
            
            # 添加淡入效果
            if fade_in_length > 0:
                vf_parts.append(f"fade=t=in:st=0:d={fade_in_length}:alpha=1")
                print(f"🎬 添加淡入效果(alpha通道): fade_in_length={fade_in_length}")
                
                # 检查fade参数是否合理
                if fade_in_length >= video_length / 2:
                    print(f"⚠️ 警告：fade_in_length ({fade_in_length}) 太长，可能覆盖整个视频!")
            
            # 添加淡出效果
            if fade_out_length > 0:
                vf_parts.append(f"fade=t=out:st={fade_out_start}:d={fade_out_length}:alpha=1")
                print(f"🎬 添加淡出效果(alpha通道): fade_out_length={fade_out_length}, fade_out_start={fade_out_start}, video_length={video_length}")
                
                # 检查fade参数是否合理
                if fade_out_start >= video_length:
                    print(f"⚠️ 警告：fade_out_start ({fade_out_start}) >= video_length ({video_length})，fade out可能不会生效!")
                if fade_out_length >= video_length / 2:
                    print(f"⚠️ 警告：fade_out_length ({fade_out_length}) 太长，可能覆盖整个视频!")
            
            cmd = [
                ffmpeg_path, "-y",
                "-hwaccel", "cuda",
                "-i", video_path,
                "-vf", ",".join(vf_parts)
            ]
            
            # 音频处理逻辑
            if has_audio:
                if audio_fade:
                    # 对音频应用淡入淡出效果
                    audio_filters = []
                    if fade_in_length > 0:
                        audio_filters.append(f"afade=t=in:st=0:d={fade_in_length}")
                    if fade_out_length > 0:
                        audio_fade_out_start = max(0, video_length - fade_out_length)
                        audio_filters.append(f"afade=t=out:st={audio_fade_out_start}:d={fade_out_length}")
                    
                    if audio_filters:
                        cmd.extend(["-af", ",".join(audio_filters)])
                        print(f"🎵 添加音频淡入淡出效果: {','.join(audio_filters)}")
                    
                    cmd.extend(self._get_audio_encode_args())
                else:
                    # 保持原始音频不变 - 不应用任何淡入淡出效果
                    cmd.extend(self._get_audio_encode_args())
            
            # Use qtrle codec which supports alpha channel, in a .mov container
            cmd.extend(["-c:v", "qtrle"])
            cmd.extend(self._get_output_optimization_args())
            cmd.append(output_path)

            print(f"🔧 FFmpeg命令: {' '.join(cmd)}")
            self.run_ffmpeg_command(cmd)
            
            audio_info = ""
            if has_audio:
                if audio_fade:
                    audio_info = f"，音频: 淡入淡出 (淡入: {fade_in_length}s, 淡出: {fade_out_length}s)"
                else:
                    audio_info = "，音频: 保持原始(无淡入淡出)"
            else:
                audio_info = "，音频: 无"
            print(f"✅ 成功添加视频淡入淡出效果 (淡入: {fade_in_length}s, 淡出: {fade_out_length}s){audio_info}")
            
        except Exception as e:
            print(f"❌ video_fade出错: {e}")

        return output_path


    def check_video_size(self, video_path):
        try:
            # Get width
            width_result = self.run_ffmpeg_command([
                ffprobe_path,
                "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=width",
                "-of", "default=noprint_wrappers=1:nokey=1",
                video_path
            ])
            
            # Get height
            height_result = self.run_ffmpeg_command([
                ffprobe_path,
                "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=height",
                "-of", "default=noprint_wrappers=1:nokey=1",
                video_path
            ])
            
            width = int(width_result.stdout.strip())
            height = int(height_result.stdout.strip())
            
            return (width, height)
            
        except Exception as e:
            print(f"FFprobe Error getting video size: {e}")
            return (0, 0)


    def _analyze_audio_availability(self, video_segments):
        """
        Analyze audio availability across all video segments
        
        Returns:
            dict: Audio analysis information
        """
        audio_analysis = {
            'has_audio': [],
            'audio_count': 0,
            'no_audio_count': 0,
            'summary': '',
            'all_have_audio': True,
            'none_have_audio': True
        }
        
        for i, video_seg in enumerate(video_segments):
            has_audio = self.has_audio_stream(video_seg["path"])
            audio_analysis['has_audio'].append(has_audio)
            
            if has_audio:
                audio_analysis['audio_count'] += 1
                audio_analysis['none_have_audio'] = False
            else:
                audio_analysis['no_audio_count'] += 1
                audio_analysis['all_have_audio'] = False
            
            print(f"   Video {i+1}: {'🔊' if has_audio else '🔇'} {os.path.basename(video_seg['path'])}")
        
        # Generate summary
        if audio_analysis['all_have_audio']:
            audio_analysis['summary'] = f"All {len(video_segments)} videos have audio"
        elif audio_analysis['none_have_audio']:
            audio_analysis['summary'] = f"None of the {len(video_segments)} videos have audio"
        else:
            audio_analysis['summary'] = f"Mixed audio: {audio_analysis['audio_count']} with audio, {audio_analysis['no_audio_count']} without"
        
        return audio_analysis


    def _align_time_to_frame(self, time_sec, fps=STANDARD_FPS):
        """
        Align a time value to exact frame boundary to avoid floating point precision issues.
        This ensures xfade offsets are frame-accurate.
        """
        # Convert to frame count (round to nearest frame)
        frame_count = round(time_sec * fps)
        # Convert back to sec with exact precision
        aligned_time = frame_count / fps
        return aligned_time


    def _concat_videos_with_transitions(self, video_segments, frames_deduct, keep_audio_if_has):
        video_out_path = config.get_temp_file(self.pid, "mp4")

        n_videos = len(video_segments)
        
        # Smart frame deduction: handle fractional frames
        # Integer part: frames deducted for every transition
        # Fractional part: determines extra frame deduction interval
        # Example: 6.2 means 6 frames base + extra frames distributed across transitions
        frames_deduct_base = int(frames_deduct)  # Base frames to deduct
        frames_deduct_fraction = frames_deduct - frames_deduct_base  # Fractional part
        
        # For N transitions, fractional part means: add extra_frames over N transitions
        # Example: 26 transitions × 0.2 = 5.2 extra frames → 5 extra frames
        total_transitions = n_videos - 1
        extra_frames_total = int(round(frames_deduct_fraction * total_transitions))  # Total extra frames to distribute
        
        if extra_frames_total > 0:
            extra_frame_interval = total_transitions / extra_frames_total  # Spacing between extra frames
            print(f"   ⏱️  Smart frame deduction: {frames_deduct_base} base frames + {extra_frames_total} extra frames distributed across {total_transitions} transitions")
            print(f"      Average: {frames_deduct:.3f} frames per transition")
            print(f"      Total: base={frames_deduct_base * total_transitions} + extra={extra_frames_total} = {frames_deduct_base * total_transitions + extra_frames_total} frames")
        else:
            extra_frame_interval = 0
            print(f"   ⏱️  Frame deduction: {frames_deduct_base} frames per transition")
            print(f"      For {total_transitions} transitions: total {frames_deduct_base * total_transitions} frames")
        
        # NEW APPROACH: Extend videos AND standardize in one step using filter
        extended_video_paths = []
        temp_files_to_cleanup = []
        extended_durations = []
        
        try:
            print(f"   🔄 Extending and standardizing {n_videos} videos...")
            for i, video_seg in enumerate(video_segments):
                try:
                    original_duration = self.get_duration(video_seg["path"])
                    
                    # CRITICAL FIX: Each video needs to be extended by the NEXT transition duration
                    # video_segments[i]["duration"] is the transition TO this video (from previous)
                    # But we need to extend for the transition FROM this video (to next)
                    # "extend" = user's scene extension (clone last frame), applies to THIS video
                    seg_extend = float(video_seg.get("extend", 0) or 0)
                    if i < n_videos - 1:
                        # Not the last video - extend by next transition duration + this segment's extend
                        extension_needed = video_segments[i + 1]["duration"] + seg_extend
                    else:
                        # Last video - no transition overlap, but may need extend (clone last frame)
                        extension_needed = seg_extend
                    
                    temp_extended_path = os.path.join(self.temp_dir, f"ext_{i:03d}_{hash(video_seg['path']) % 10000}.mp4")
                    
                    print(f"      📹 Video {i+1}/{n_videos}: {original_duration:.2f}s + {extension_needed:.2f}s")
                    
                    # Extend AND standardize in one ffmpeg command
                    if extension_needed > 0:
                        # Need to extend video for transition (full extension, no deduction here)
                        success = self._extend_and_standardize_video(
                            video_seg["path"], 
                            extension_needed, 
                            temp_extended_path
                        )
                        
                        if not success:
                            raise RuntimeError(f"Failed to extend video {i+1}")
                    else:
                        # Last video - just standardize without extension
                        print(f"         (Last video - standardizing without extension)")
                        # Move to expected path
                        import shutil
                        shutil.copy2(video_seg["path"], temp_extended_path)
                    
                    # Verify extended video
                    if not os.path.exists(temp_extended_path):
                        raise RuntimeError(f"Extended video {i+1} was not created")
                    
                    verify_duration = self.get_duration(temp_extended_path)
                    if verify_duration <= 0:
                        raise RuntimeError(f"Extended video {i+1} has invalid duration: {verify_duration}")
                    
                    extended_video_paths.append(temp_extended_path)
                    temp_files_to_cleanup.append(temp_extended_path)
                    extended_durations.append(verify_duration)
                    
                    print(f"         ✅ Extended: {verify_duration:.2f}s")
                    
                except Exception as e:
                    print(f"❌ CRITICAL ERROR processing video {i+1}/{n_videos}: {str(e)}")
                    print(f"   Video path: {video_seg['path']}")
                    raise
            
            print(f"✅ All videos extended and standardized!")
            print(f"   Total videos: {len(extended_video_paths)} (expected: {n_videos})")
            
            # Verify we have all videos
            if len(extended_video_paths) != n_videos:
                raise RuntimeError(f"Video extension incomplete: got {len(extended_video_paths)} videos, expected {n_videos}")
            
            # Build input arguments using extended video paths
            input_args = []
            for video_path in extended_video_paths:
                input_args.extend(["-i", video_path])
            
            print(f"   Building FFmpeg command with {len(input_args)//2} input files...")
            
            # Build video filter chain - USE MINIMAL PROCESSING to preserve baked effects
            video_filters = []
            
            # CRITICAL: Apply both FPS and resolution standardization for xfade compatibility
            print(f"   📝 Building video scale filters for {n_videos} videos...")
            for i in range(n_videos):
                # xfade requires all videos to have the same resolution, so we must scale
                video_filters.append(f"[{i}:v]fps={STANDARD_FPS}:round=near,{self._get_simple_scale_filter(self.width, self.height)}[v{i}]")
            print(f"      ✅ Created {len(video_filters)} video scale filters")
            
            # Build audio filter chain if processing audio
            # CRITICAL: Audio must be trimmed to match video transitions
            audio_filters = []
            expected_audio_duration = 0  # Initialize
            if keep_audio_if_has:
                print(f"   📝 Building audio filters...")
                # Check which videos have audio streams
                has_audio = []
                for i, video_path in enumerate(extended_video_paths):
                    has_audio.append(self.has_audio_stream(video_path))
                
                audio_count = sum(has_audio)
                no_audio_count = len(has_audio) - audio_count
                print(f"      🔊 Audio analysis: {audio_count} videos with audio, {no_audio_count} without")
                
                # Process audio streams - TRIM to compensate for transitions
                # LOGIC: Each video was extended by NEXT transition duration
                #        So we trim by that same amount to get original audio length
                for i in range(n_videos):
                    if i < n_videos - 1:
                        # Not the last video - trim by the SAME amount it was extended
                        # Video i was extended by video_segments[i+1]["duration"]
                        # So we trim by video_segments[i+1]["duration"] to restore original length
                        transition_dur = video_segments[i + 1]["duration"]
                        audio_to_keep = extended_durations[i] - transition_dur
                    else:
                        # Last video - was not extended, keep all
                        audio_to_keep = extended_durations[i]
                    
                    if has_audio[i]:
                        # Video has audio - extract and trim
                        audio_filters.append(f"[{i}:a]aresample={STANDARD_AUDIO_RATE},aformat=sample_fmts=fltp:sample_rates={STANDARD_AUDIO_RATE}:channel_layouts=stereo,atrim=0:{audio_to_keep:.3f},asetpts=PTS-STARTPTS[a{i}]")
                    else:
                        # Video has no audio - create silent audio for trimmed duration
                        audio_filters.append(f"anullsrc=channel_layout=stereo:sample_rate={STANDARD_AUDIO_RATE}:duration={audio_to_keep:.3f}[a{i}]")
                    
                    print(f"         Audio {i}: keeping {audio_to_keep:.2f}s of {extended_durations[i]:.2f}s")
                
                # Concatenate all trimmed audio streams
                audio_inputs = "".join([f"[a{i}]" for i in range(n_videos)])
                audio_concat_filter = f"{audio_inputs}concat=n={n_videos}:v=0:a=1[audio_out]"
                audio_filters.append(audio_concat_filter)
                
                # Calculate expected audio duration
                expected_audio_duration = sum([
                    extended_durations[i] - (video_segments[i + 1]["duration"] if i < n_videos - 1 else 0)
                    for i in range(n_videos)
                ])
                print(f"      ✅ Created {len(audio_filters)} audio filters")
                print(f"      📊 Expected audio duration: {expected_audio_duration:.2f}s")
            
            # Chain xfade transitions with correct offset calculation using EXTENDED durations
            current_video_label = "v0"
            
            # Add detailed debugging for xfade chain construction
            print(f"   📝 Building xfade transition chain for {n_videos} videos...")
            print(f"      Extended video durations:")
            for i in range(n_videos):
                print(f"         Video {i}: {extended_durations[i]:.2f}s")
            
            xfade_count = 0
            # Calculate offset - for xfade, offset is in the first input stream's timeline
            # Use frame-accurate calculation to avoid floating point errors
            current_offset_frames = 0  # Track offset in frames for precision
            extra_frames_used = 0  # Track how many extra frames have been used
            
            for i in range(1, n_videos):
                video_seg = video_segments[i]
                transition_duration = video_seg["duration"]
                transition_effect = video_seg["transition"]
                
                # Calculate contribution in frames for precision
                prev_video_frames = round(extended_durations[i-1] * STANDARD_FPS)
                transition_frames = round(transition_duration * STANDARD_FPS)
                
                # Smart frame deduction: base frames + conditional extra frame
                transition_index = i - 1  # 0-based transition index (0, 1, 2, ...)
                frames_to_deduct = frames_deduct_base
                
                # Distribute extra frames evenly: use Bresenham-like algorithm
                # Determine if this transition should get an extra frame
                if extra_frames_total > 0:
                    # Ideal position for next extra frame: (extra_frames_used + 1) * interval
                    # Current position: transition_index + 1
                    next_extra_position = (extra_frames_used + 1) * extra_frame_interval
                    
                    # If we've reached or passed the position for the next extra frame
                    if (transition_index + 1) >= next_extra_position and extra_frames_used < extra_frames_total:
                        frames_to_deduct += 1
                        extra_frames_used += 1
                        extra_marker = " (+1 extra)"
                    else:
                        extra_marker = ""
                else:
                    extra_marker = ""
                
                # Current offset in frames = previous offset + (prev_video - transition - deduction)
                current_offset_frames += prev_video_frames - transition_frames - frames_to_deduct
                
                # Convert to sec with exact frame precision
                current_offset = current_offset_frames / STANDARD_FPS
                
                if transition_effect == "random":
                    effect_name = random.choice(config.TRANSITION_EFFECTS)
                else:
                    effect_name = transition_effect

                next_video_label = f"vx{i}"
                # Format offset with enough precision but frame-aligned
                offset_str = f"{current_offset:.10f}"  # High precision for FFmpeg
                xfade_filter = f"[{current_video_label}][v{i}]xfade=transition={effect_name}:duration={transition_duration}:offset={offset_str}[{next_video_label}]"
                video_filters.append(xfade_filter)
                xfade_count += 1
                
                # Show ALL transitions for debugging
                print(f"      🔗 Transition {transition_index}: {effect_name} at offset={current_offset:.6f}s (frame {current_offset_frames}, dur={transition_duration:.2f}s, deducted={frames_to_deduct}{extra_marker} frames)")
                print(f"         Mixing video {i-1} (ext={extended_durations[i-1]:.2f}s) with video {i} (ext={extended_durations[i]:.2f}s)")
                
                current_video_label = next_video_label
            
            print(f"      📊 Total extra frames used: {extra_frames_used}/{extra_frames_total}")
            
            # Calculate expected final duration using frame-accurate method
            last_video_frames = round(extended_durations[-1] * STANDARD_FPS)
            expected_final_frames = current_offset_frames + last_video_frames
            expected_final_duration = expected_final_frames / STANDARD_FPS
            print(f"      ✅ Created {xfade_count} xfade transitions")
            print(f"      📐 Expected video duration from xfade chain: {expected_final_duration:.6f}s ({expected_final_frames} frames)")
            
            # Verify audio and video durations match
            if keep_audio_if_has:
                duration_diff = abs(expected_final_duration - expected_audio_duration)
                if duration_diff > 0.5:
                    print(f"      ⚠️  WARNING: Audio/Video duration mismatch: {duration_diff:.2f}s difference!")
                    print(f"         Video: {expected_final_duration:.2f}s, Audio: {expected_audio_duration:.2f}s")
                else:
                    print(f"      ✅ Audio and Video durations match ({duration_diff:.2f}s diff)")
            
            # Combine all filters
            all_filters = video_filters + audio_filters
            filter_complex = ";".join(all_filters)
            
            print(f"   📊 Filter summary:")
            print(f"      Total filters: {len(all_filters)} ({len(video_filters)} video + {len(audio_filters)} audio)")
            print(f"      Filter complex length: {len(filter_complex)} characters")
            print(f"      Final video output: [{current_video_label}]")
            if keep_audio_if_has:
                print(f"      Final audio output: [audio_out]")
            
            # Build FFmpeg command with HIGH QUALITY settings
            cmd = [ffmpeg_path, "-y"] + input_args + [
                # NOTE: Removed "-hwaccel", "cuda" to avoid conflicts with filter_complex operations
                # GPU acceleration is still used via h264_nvenc encoder
                "-filter_complex", filter_complex,
                "-map", f"[{current_video_label}]"
            ]
            
            # Add audio mapping if processing audio
            if keep_audio_if_has:
                cmd.extend(["-map", "[audio_out]"])
                cmd.extend(self._get_audio_encode_args())
            
            # Use software encoding for complex filter operations to avoid hardware encoder issues
            # Hardware encoders can have problems with very long filter chains
            use_software_encoder = n_videos > 10  # Use software for >10 videos
            
            if use_software_encoder:
                print(f"      📝 Using software encoder (libx264) for {n_videos} videos to ensure stability")
                cmd.extend([
                    "-c:v", "libx264",
                    "-preset", "medium",
                    "-crf", "20",
                ])
                cmd.extend(self._get_video_output_args(keyframe_interval=False))
                cmd.extend(self._get_output_optimization_args())
                cmd.append(video_out_path)
            else:
                cmd.extend([
                    # HIGH QUALITY encoding to preserve baked effects
                    "-c:v", "h264_nvenc",
                    "-preset", "fast",
                    "-crf", "20",
                ])
                cmd.extend(self._get_video_output_args(keyframe_interval=False))
                cmd.extend(self._get_output_optimization_args())
                cmd.append(video_out_path)
            
            # Execute FFmpeg command
            print(f"   🎬 Executing FFmpeg concat with transitions...")
            print(f"      Input videos: {len(extended_video_paths)}")
            print(f"      Expected transitions: {n_videos - 1}")
            
            # Save filter_complex to file for debugging
            filter_debug_path = os.path.join(self.temp_dir, "filter_complex_debug.txt")
            with open(filter_debug_path, 'w', encoding='utf-8') as f:
                f.write(f"Number of videos: {n_videos}\n")
                f.write(f"Number of filters: {len(all_filters)}\n")
                f.write(f"Filter complex length: {len(filter_complex)} characters\n\n")
                f.write("Complete filter_complex:\n")
                f.write(filter_complex)
                f.write("\n\n")
                for i, filt in enumerate(all_filters):
                    f.write(f"Filter {i}: {filt}\n")
            print(f"      🔍 Filter complex saved to: {filter_debug_path}")
            
            result = self.run_ffmpeg_command(cmd)
            
            # Check if FFmpeg succeeded
            if result.returncode != 0:
                print(f"❌ FFmpeg failed with return code: {result.returncode}")
                print(f"❌ Error details:")
                # Try to find the actual error message
                if result.stderr:
                    stderr_lines = result.stderr.strip().split('\n')
                    # Look for error lines
                    for line in stderr_lines[-20:]:  # Check last 20 lines
                        if 'error' in line.lower() or 'fail' in line.lower() or 'invalid' in line.lower():
                            print(f"   {line}")
                print(f"❌ Full STDERR (first 2000 chars): {result.stderr[:2000]}")
                raise RuntimeError(f"FFmpeg concatenation failed: {result.stderr[:500]}")
            
            # Print FFmpeg output for debugging
            if result.stderr:
                # Show last few lines of stderr which usually contains progress info
                stderr_lines = result.stderr.strip().split('\n')
                if len(stderr_lines) > 5:
                    print(f"🔍 FFmpeg output (last 5 lines):")
                    for line in stderr_lines[-5:]:
                        print(f"   {line}")
            
            # Verify output file was created and has reasonable duration
            if not os.path.exists(video_out_path):
                raise RuntimeError(f"Output video was not created: {video_out_path}")
            
            final_duration = self.get_duration(video_out_path)
            if final_duration <= 0:
                raise RuntimeError(f"Output video has invalid duration: {final_duration}")
            
            # Calculate expected duration using smart frame deduction
            total_original_duration = sum([self.get_duration(video_seg["path"]) for video_seg in video_segments])
            total_transition_duration = sum([video_seg["duration"] for video_seg in video_segments[1:]])  # Exclude first video
            
            # Calculate total frames deducted using smart deduction logic
            # Recalculate to ensure consistency
            total_transitions = n_videos - 1
            base_frames_deducted = frames_deduct_base * total_transitions
            extra_frames_deducted = int(round(frames_deduct_fraction * total_transitions))
            total_frames_deducted = base_frames_deducted + extra_frames_deducted
            total_frames_deduction_sec = total_frames_deducted / STANDARD_FPS
            
            expected_duration = total_original_duration - total_transition_duration - total_frames_deduction_sec
            
            # Calculate frame difference for accuracy check
            final_duration_frames = round(final_duration * STANDARD_FPS)
            expected_duration_frames = round(expected_duration * STANDARD_FPS)
            frame_diff = abs(final_duration_frames - expected_duration_frames)
            
            # Check if duration is significantly shorter than expected
            duration_diff = abs(final_duration - expected_duration)
            print(f"   📊 Duration comparison:")
            print(f"      Original total: {total_original_duration:.2f}s")
            print(f"      Transitions: -{total_transition_duration:.2f}s")
            print(f"      Frames deduction: {base_frames_deducted} base + {extra_frames_deducted} extra = {total_frames_deducted} frames ({total_frames_deduction_sec:.6f}s)")
            print(f"      Expected: {expected_duration:.6f}s ({expected_duration_frames} frames)")
            print(f"      Actual: {final_duration:.6f}s ({final_duration_frames} frames)")
            print(f"      Difference: {duration_diff:.6f}s ({frame_diff} frames)")
            if duration_diff > 10.0:  # More than 10 sec difference
                print(f"   ⚠️  WARNING: Output duration differs from expected by {duration_diff:.2f}s!")
                print(f"      This suggests only partial videos were concatenated.")
                # Don't raise error, just warn for now
            
            # Verify audio stream exists if we expected it
            if keep_audio_if_has:
                output_has_audio = self.has_audio_stream(video_out_path)
                if output_has_audio:
                    print(f"      ✅ Output video contains audio stream")
                else:
                    print(f"      ⚠️  Warning: Output video has no audio stream (expected audio)")
            
            # Cleanup temporary extended videos
            for temp_file in temp_files_to_cleanup:
                if os.path.exists(temp_file):
                    os.remove(temp_file)
            print(f"🧹 Cleaned up {len(temp_files_to_cleanup)} temporary extended videos")
            
            return video_out_path
            
        except Exception as e:
            # Cleanup temporary files before raising
            for temp_file in temp_files_to_cleanup:
                if os.path.exists(temp_file):
                    os.remove(temp_file)
            raise RuntimeError(f"Transition-based concatenation failed: {e}") from e


    # split image into left and right from center
    def split_image(self, image_path, vertical_line_position):
        """Split an image into left and right parts at the specified vertical line position"""
        try:
            # Get image dimensions first
            probe_cmd = [
                ffprobe_path, "-v", "quiet", "-print_format", "json", "-show_streams", image_path
            ]
            result = self.run_ffmpeg_command(probe_cmd)
            
            if result.returncode != 0:
                print(f"❌ Error getting image dimensions: {result.stderr}")
                return None, None
            
            import json
            data = json.loads(result.stdout)
            width = data['streams'][0]['width']
            height = data['streams'][0]['height']
            
            # Validate vertical_line_position
            if vertical_line_position < 0 or vertical_line_position >= width:
                print(f"❌ Invalid vertical_line_position: {vertical_line_position}. Must be between 0 and {width-1}")
                return None, None
            
            # Calculate widths for left and right parts
            left_width = vertical_line_position
            right_width = width - vertical_line_position
            
            # Create temporary files for left and right images
            left_image = config.get_temp_file(self.pid, "png")
            right_image = config.get_temp_file(self.pid, "png")
            
            # Extract left part (from 0 to vertical_line_position)
            left_cmd = [
                ffmpeg_path, "-y",
                "-i", image_path,
                "-vf", f"crop={left_width}:{height}:0:0",
                left_image
            ]
            
            # Extract right part (from vertical_line_position to end)
            right_cmd = [
                ffmpeg_path, "-y",
                "-i", image_path,
                "-vf", f"crop={right_width}:{height}:{vertical_line_position}:0",
                right_image
            ]
            
            # Execute both commands
            left_result = self.run_ffmpeg_command(left_cmd)
            right_result = self.run_ffmpeg_command(right_cmd)
            
            return left_image, right_image
            
        except Exception as e:
            print(f"❌ Error splitting image: {str(e)}")
            return None, None

    @staticmethod
    def _concat_demuxer_path_line(video_path):
        """concat demuxer 的 file 行：路径中单引号必须写成 ''（FFmpeg 文档）。"""
        abs_path = os.path.abspath(video_path).replace("\\", "/").replace("'", "''")
        return f"file '{abs_path}'\n"


    def concat_videos(self, video_paths, keep_audio):
        if len(video_paths) == 0:
            return None

        video_out_path = config.get_temp_file(self.pid, "mp4")
        if len(video_paths) == 1:
            shutil.copy2(video_paths[0], video_out_path)
            return video_out_path
        
        try:
            concat_file_path = os.path.join(self.temp_dir, "chunk_concat_list.txt")
            with open(concat_file_path, "w", encoding="utf-8") as f:
                for video_path in video_paths:
                    f.write(self._concat_demuxer_path_line(video_path))
            
            # concat demuxer 必须全量重编码；此处固定 libx264（不用 NVENC），避免 Windows 上 0xC0000005 崩溃
            concat_cmd = [
                ffmpeg_path, "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", concat_file_path,
                "-c:v", "libx264",
                "-preset", "medium",
                "-crf", "18",
                "-pix_fmt", "yuv420p",
                "-r", str(STANDARD_FPS),
            ]

            if not keep_audio:
                concat_cmd.append("-an")  # drop audio completely
            else:
                # Re-encode audio to ensure consistency
                concat_cmd.extend(self._get_audio_encode_args())

            concat_cmd.extend(self._get_output_optimization_args())
            concat_cmd.append(video_out_path)
            
            print(f"🔨 Executing FFmpeg concat command...")
            result = self.run_ffmpeg_command(concat_cmd)
            
            final_duration = self.get_duration(video_out_path)
            print(f"✅ Successfully concatenated {len(video_paths)} chunks : {video_out_path}")
            print(f"   📐 Final duration: {final_duration:.2f}s")
            # Cleanup concat file
            if os.path.exists(concat_file_path):
                os.remove(concat_file_path)
            
            return video_out_path
            
        except Exception as e:
            print(f"❌ Simple demuxer concatenation error: {e}")
            # Cleanup concat file
            concat_file_path = os.path.join(self.temp_dir, "chunk_concat_list.txt")
            if os.path.exists(concat_file_path):
                os.remove(concat_file_path)
            raise RuntimeError(f"Simple demuxer concatenation failed: {e}") from e


    def _standardize_silent_clip(self, src, dst, extend_sec=0.0):
        """统一成分辨率和帧率、去掉声音。extend_sec > 0 时用末帧把这一场延长。"""
        w, h = self.width, self.height
        extend_sec = float(extend_sec or 0)
        fit = (
            f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps={STANDARD_FPS},format=yuv420p"
        )
        if extend_sec > 0:
            vf = f"tpad=stop_duration={extend_sec:.5f}:stop_mode=clone,{fit}"
        else:
            vf = fit
        cmd = [ffmpeg_path, "-y", "-i", src, "-an", "-vf", vf]
        cmd.extend(self._get_video_output_args(keyframe_interval=True))
        cmd.extend(self._get_output_optimization_args())
        cmd.append(dst)
        self.run_ffmpeg_command(cmd)
        if not os.path.isfile(dst):
            raise RuntimeError(f"标准化失败：{src}")

    def _join_pair(self, left, right, kind):
        """两场相接。cut 直接拼；fade / hold 叠化；black / white 先淡出再从该颜色淡入。"""
        from utility.scene_join import dip_color, dip_fade_sec, pad_and_fade

        color = dip_color(kind)
        extend_sec, transition_sec = pad_and_fade(kind)
        left_out = os.path.join(self.temp_dir, f"join_l_{uuid.uuid4().hex[:8]}.mp4")
        right_out = os.path.join(self.temp_dir, f"join_r_{uuid.uuid4().hex[:8]}.mp4")
        video_out_path = config.get_temp_file(self.pid, "mp4")
        try:
            self._standardize_silent_clip(left, left_out, extend_sec)
            self._standardize_silent_clip(right, right_out, 0)
            # 两场先收成同一宽高、像素宽高比和像素格式，concat / xfade 才不会因参数不一致退出。
            w, h = self.width, self.height
            fit = (
                f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps={STANDARD_FPS},format=yuv420p,setpts=PTS-STARTPTS"
            )
            if color:
                dur_l = self.get_duration(left_out)
                fade_sec = dip_fade_sec(kind)
                st = max(0.0, dur_l - fade_sec)
                fade = f"{fade_sec:.6f}"
                filt = (
                    f"[0:v]{fit},fade=t=out:st={st:.6f}:d={fade}:color={color}[vl];"
                    f"[1:v]{fit},tpad=start_duration={fade}:start_mode=clone,"
                    f"fade=t=in:st=0:d={fade}:color={color}[vr];"
                    f"[vl][vr]concat=n=2:v=1:a=0[vout]"
                )
            elif transition_sec > 0:
                dur_l = self.get_duration(left_out)
                off = self._align_time_to_frame(max(0.0, dur_l - transition_sec), STANDARD_FPS)
                filt = (
                    f"[0:v]{fit}[vl];[1:v]{fit}[vr];"
                    f"[vl][vr]xfade=transition=fade:duration={transition_sec:.6f}:offset={off:.6f}[vout]"
                )
            else:
                filt = f"[0:v]{fit}[vl];[1:v]{fit}[vr];[vl][vr]concat=n=2:v=1:a=0[vout]"
            # 缩放、拼接、转场这些滤镜留在 CPU。编码只用一套参数：有显卡就用 h264_nvenc。
            # 不要再在前面写 libx264 的 -crf，两套编码器叠在一起会直接退出。也不要加 -hwaccel cuda，滤镜吃不到显卡帧。
            cmd = [
                ffmpeg_path, "-y", "-i", left_out, "-i", right_out,
                "-filter_complex", filt, "-map", "[vout]", "-an",
            ]
            cmd.extend(self._get_video_output_args(keyframe_interval=False))
            cmd.extend(self._get_output_optimization_args())
            cmd.append(video_out_path)
            try:
                self.run_ffmpeg_command(cmd)
            except subprocess.CalledProcessError as exc:
                lines = (exc.stderr or exc.stdout or "").strip().splitlines()
                tail = "\n".join(lines[-8:])
                raise RuntimeError(f"两场拼接失败\n{tail}") from exc
            if not os.path.isfile(video_out_path):
                raise RuntimeError("两场拼接没有生成文件")
            return video_out_path
        finally:
            for path in (left_out, right_out):
                try:
                    if os.path.isfile(path):
                        os.remove(path)
                except OSError:
                    pass

    def _scene_join_fit_filter(self):
        """场间拼接前把画面收成项目宽高、48 帧和 yuv420p。"""
        w, h = self.width, self.height
        return (
            f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps={STANDARD_FPS},format=yuv420p,setpts=PTS-STARTPTS"
        )

    def _count_video_frames(self, filename):
        """数视频帧。场间接完后用它核对时长，避免转场错位。"""
        result = self.run_ffmpeg_command([
            ffprobe_path, "-v", "error", "-select_streams", "v:0",
            "-count_frames", "-show_entries", "stream=nb_read_frames",
            "-of", "default=noprint_wrappers=1:nokey=1", filename,
        ])
        text = (result.stdout or "").strip()
        if not text:
            raise RuntimeError(f"数不出帧数：{filename}")
        return int(float(text))

    def _count_standardized_frames(self, src, extend_sec=0.0):
        """按场间标准化滤镜解码一遍，得到接片要用的帧数。这里不另存中间文件。"""
        w, h = self.width, self.height
        extend_sec = float(extend_sec or 0)
        fit = (
            f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps={STANDARD_FPS},format=yuv420p"
        )
        vf = f"tpad=stop_duration={extend_sec:.5f}:stop_mode=clone,{fit}" if extend_sec > 0 else fit
        result = self.run_ffmpeg_command([ffmpeg_path, "-i", src, "-an", "-vf", vf, "-f", "null", "-"])
        text = (result.stderr or "").replace("\r", "\n")
        found = None
        for line in text.splitlines():
            marker = "frame="
            at = line.rfind(marker)
            if at >= 0:
                digits = line[at + len(marker):].strip().split(" ", 1)[0]
                if digits.isdigit():
                    found = int(digits)
        if not found:
            raise RuntimeError(f"数不出标准化帧数：{src}")
        return found

    def _concat_scene_joins_pairwise(self, paths, kinds):
        """逐场相接。一次接完失败时走这条，接法和逐场重编码都保持原样。"""
        current = paths[0]
        for index, right in enumerate(paths[1:]):
            kind = kinds[index] if index < len(kinds or []) else "cut"
            current = self._join_pair(current, right, kind)
            if not current:
                raise RuntimeError("场与场拼接失败")
        return current

    def _concat_scene_joins_once(self, paths, kinds):
        """每场仍做原来的标准化、停顿和转场，但一次接完，只编码成片这一遍。

        末帧停顿加在已经接好的画面末尾，和逐场拼接时的位置相同。
        不能先把停顿做进单场再接，那样补出来的帧数会和原来不一致。
        """
        from utility.scene_join import dip_color, dip_fade_sec, pad_and_fade

        kinds = list(kinds or [])
        fit = self._scene_join_fit_filter()
        first_extend, _ = pad_and_fade(kinds[0] if kinds else "cut")
        counts = [self._count_standardized_frames(paths[0], first_extend)]
        counts.extend(self._count_standardized_frames(src, 0) for src in paths[1:])

        if first_extend > 0:
            parts = [f"[0:v]tpad=stop_duration={first_extend:.5f}:stop_mode=clone,{fit}[s0]"]
        else:
            parts = [f"[0:v]{fit}[s0]"]
        for index in range(1, len(paths)):
            parts.append(f"[{index}:v]{fit}[s{index}]")

        current = "s0"
        left_frames = counts[0]
        for index in range(1, len(paths)):
            kind = kinds[index - 1] if index - 1 < len(kinds) else "cut"
            color = dip_color(kind)
            extend_sec, transition_sec = pad_and_fade(kind)
            left = current
            join_index = index - 1
            if join_index > 0 and extend_sec > 0:
                parts.append(
                    f"[{current}]tpad=stop_duration={extend_sec:.5f}:stop_mode=clone,{fit}[p{join_index}]"
                )
                left = f"p{join_index}"
                left_frames += int(round(extend_sec * STANDARD_FPS))
            elif join_index > 0:
                parts.append(f"[{current}]{fit}[p{join_index}]")
                left = f"p{join_index}"
            left_dur = left_frames / float(STANDARD_FPS)
            joined = f"j{join_index}"
            right_label = f"s{index}"
            if color:
                fade_sec = dip_fade_sec(kind)
                st = max(0.0, left_dur - fade_sec)
                fade = f"{fade_sec:.6f}"
                parts.append(
                    f"[{left}]fade=t=out:st={st:.6f}:d={fade}:color={color}[vl{join_index}];"
                    f"[{right_label}]tpad=start_duration={fade}:start_mode=clone,"
                    f"fade=t=in:st=0:d={fade}:color={color}[vr{join_index}];"
                    f"[vl{join_index}][vr{join_index}]concat=n=2:v=1:a=0[{joined}]"
                )
                left_frames += counts[index] + int(round(fade_sec * STANDARD_FPS))
                # concat 之后时间戳会断，下一处叠化会丢帧。按帧号重写时间戳，帧数不变。
                parts.append(f"[{joined}]setpts=N/{STANDARD_FPS}/TB[n{join_index}]")
                current = f"n{join_index}"
            elif transition_sec > 0:
                off = self._align_time_to_frame(max(0.0, left_dur - transition_sec), STANDARD_FPS)
                parts.append(
                    f"[{left}][{right_label}]xfade=transition=fade:duration={transition_sec:.6f}:offset={off:.6f}[{joined}]"
                )
                left_frames += counts[index] - int(round(transition_sec * STANDARD_FPS))
                current = joined
            else:
                parts.append(f"[{left}][{right_label}]concat=n=2:v=1:a=0[{joined}]")
                left_frames += counts[index]
                parts.append(f"[{joined}]setpts=N/{STANDARD_FPS}/TB[n{join_index}]")
                current = f"n{join_index}"

        video_out_path = config.get_temp_file(self.pid, "mp4")
        cmd = [ffmpeg_path, "-y"]
        for path in paths:
            cmd.extend(["-i", path])
        cmd.extend(["-filter_complex", ";".join(parts), "-map", f"[{current}]", "-an"])
        cmd.extend(self._get_video_output_args(keyframe_interval=False))
        cmd.extend(self._get_output_optimization_args())
        cmd.append(video_out_path)
        try:
            self.run_ffmpeg_command(cmd)
        except subprocess.CalledProcessError as exc:
            lines = (exc.stderr or exc.stdout or "").strip().splitlines()
            tail = "\n".join(lines[-8:])
            raise RuntimeError(f"场间一次拼接失败\n{tail}") from exc
        if not os.path.isfile(video_out_path):
            raise RuntimeError("场间一次拼接没有生成文件")
        got = self._count_video_frames(video_out_path)
        if got != left_frames:
            raise RuntimeError(f"场间一次拼接帧数不符：得到 {got}，预期 {left_frames}")
        return video_out_path

    def concat_by_scene_joins(self, paths, kinds):
        """按每一场自己的接法串成一条没有声音的画面。kinds[i] 是 paths[i] 和下一场的关系。"""
        paths = [p for p in (paths or []) if p]
        if not paths:
            return None
        if len(paths) == 1:
            out = config.get_temp_file(self.pid, "mp4")
            shutil.copy2(paths[0], out)
            return out
        codec = self._get_encoder_config()["codec"]
        print(f"场间接码：{codec}")
        print(f"场间接片：{len(paths)} 场一次接完")
        try:
            return self._concat_scene_joins_once(paths, kinds)
        except Exception as exc:
            print(f"场间接片一次接完没有完成，改回逐场拼接：{exc}")
            return self._concat_scene_joins_pairwise(paths, kinds)

    def concat_videos_with_transitions(self, video_segments, keep_audio_if_has=False, extend_sec=1.0, transition_sec=0.5):
        """将多段视频先各延长 extend_sec（末帧定格），再经 xfade 的 **fade** 过渡拼接。

        **稳定性说明**（相对其它过渡）：
        - `xfade=transition=fade` 是 FFmpeg 内置的最基础淡入淡出，文档与社区用例最多；分辨率与帧率一致时行为可预期。
        - 不使用 `fadeblack`/`slide*` 等依赖更多像素语义的效果，以减少边界问题。
        - 所有片段先 **统一分辨率 + fps**（scale+pad+fps），再进 xfade，与 `_concat_videos_with_transitions` 一致。
        - **filter_complex** 路径统一用 **libx264**（避免 NVENC 与长 filter 链的兼容问题）。

        **音频**：**不做** acrossfade / 音量过渡；每段末尾裁掉与 xfade 重叠的 ``transition_sec`` 秒（硬切），再 ``concat`` 成一条音轨，总时长与 ``[vout]`` 一致，WAV 听感为连续拼接、无衔接处“变小”。

        :param video_segments: list of dict，至少含 ``path`` 键
        :param extend_sec: 每段末尾延长秒数（末帧克隆），需 >= transition_sec
        :param transition_sec: 每处 xfade 过渡时长，应 < 每段延长后时长
        """
        if not video_segments:
            return None
        paths = []
        for seg in video_segments:
            p = seg.get("path") if isinstance(seg, dict) else seg
            if not p or not os.path.isfile(p):
                raise ValueError(f"Invalid video segment path: {p!r}")
            paths.append(p)

        transition_sec = float(transition_sec)
        extend_sec = float(extend_sec)
        if transition_sec <= 0 or extend_sec <= 0:
            raise ValueError("extend_sec and transition_sec must be positive")
        if transition_sec > extend_sec:
            transition_sec = extend_sec * 0.5
            print(f"⚠️ transition_sec capped to {transition_sec:.3f}s (<= extend_sec)")

        video_out_path = config.get_temp_file(self.pid, "mp4")
        n = len(paths)
        if n == 1:
            shutil.copy2(paths[0], video_out_path)
            return video_out_path

        temp_extended = []
        extended_durations = []
        try:
            # 1) 每段：末帧延长 + 统一输出分辨率与帧率（xfade 前提）
            for i, src in enumerate(paths):
                out_ext = os.path.join(self.temp_dir, f"simple_xfade_ext_{i:03d}_{uuid.uuid4().hex[:8]}.mp4")
                temp_extended.append(out_ext)
                w, h = self.width, self.height
                vf = (
                    f"tpad=stop_duration={extend_sec:.5f}:stop_mode=clone,"
                    f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
                    f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,fps={STANDARD_FPS}"
                )
                cmd = [ffmpeg_path, "-y", "-i", src]
                if self.has_audio_stream(src):
                    cmd.extend(["-af", f"apad=pad_dur={extend_sec:.5f}"])
                    cmd.extend(self._get_audio_encode_args())
                else:
                    cmd.append("-an")
                cmd.extend(self._get_video_output_args(keyframe_interval=True))
                cmd.extend(self._get_output_optimization_args())
                cmd.extend(["-vf", vf, out_ext])
                self.run_ffmpeg_command(cmd)
                if not os.path.exists(out_ext):
                    raise RuntimeError(f"Extended clip not created: {out_ext}")
                d = self.get_duration(out_ext)
                if d <= 0:
                    raise RuntimeError(f"Invalid duration after extend: {out_ext}")
                extended_durations.append(d)

            # 2) xfade 链：transition=fade（最常用、参数最少）
            input_args = []
            for p in temp_extended:
                input_args.extend(["-i", p])

            video_filters = []
            for i in range(n):
                # 已在临时文件中统一分辨率与 fps，此处仅重置时间戳
                video_filters.append(f"[{i}:v]setpts=PTS-STARTPTS[vv{i}]")

            cur_label = "vv0"
            for t in range(n - 1):
                off = sum(extended_durations[: t + 1]) - (t + 1) * transition_sec
                off = self._align_time_to_frame(off, STANDARD_FPS)
                next_in = f"vv{t + 1}"
                out_lab = f"vx{t + 1}" if t < n - 2 else "vout"
                video_filters.append(
                    f"[{cur_label}][{next_in}]xfade=transition=fade:duration={transition_sec:.6f}:offset={off:.6f}[{out_lab}]"
                )
                cur_label = out_lab

            if keep_audio_if_has:
                audio_filters = []
                td = transition_sec
                for i in range(n):
                    dur_i = extended_durations[i]
                    if i < n - 1:
                        cut_dur = max(0.05, dur_i - td)
                    else:
                        cut_dur = dur_i
                    if self.has_audio_stream(temp_extended[i]):
                        audio_filters.append(
                            f"[{i}:a]aresample={STANDARD_AUDIO_RATE},aformat=sample_fmts=fltp:sample_rates={STANDARD_AUDIO_RATE}:channel_layouts=stereo,"
                            f"atrim=start=0:end={cut_dur:.6f},asetpts=PTS-STARTPTS[pa{i}]"
                        )
                    else:
                        audio_filters.append(
                            f"anullsrc=channel_layout=stereo:sample_rate={STANDARD_AUDIO_RATE}:duration={cut_dur:.6f}[pa{i}]"
                        )
                concat_inputs = "".join(f"[pa{i}]" for i in range(n))
                audio_filters.append(
                    f"{concat_inputs}concat=n={n}:v=0:a=1[audio_out]"
                )
                filter_complex = ";".join(video_filters + audio_filters)
                cmd = [ffmpeg_path, "-y"] + input_args + [
                    "-filter_complex", filter_complex,
                    "-map", "[vout]", "-map", "[audio_out]",
                    "-c:v", "libx264",
                    "-preset", "medium",
                    "-crf", "18",
                ]
                cmd.extend(self._get_video_output_args(keyframe_interval=False))
                cmd.extend(self._get_audio_encode_args())
                cmd.extend(self._get_output_optimization_args())
                cmd.append(video_out_path)
            else:
                filter_complex = ";".join(video_filters)
                cmd = [ffmpeg_path, "-y"] + input_args + [
                    "-filter_complex", filter_complex,
                    "-map", "[vout]", "-an",
                    "-c:v", "libx264",
                    "-preset", "medium",
                    "-crf", "18",
                ]
                cmd.extend(self._get_video_output_args(keyframe_interval=False))
                cmd.extend(self._get_output_optimization_args())
                cmd.append(video_out_path)

            print(
                f"🔨 concat_videos_simple_transitions: {n} clips, extend={extend_sec}s, "
                f"video xfade={transition_sec}s; audio=hard-concat (no acrossfade)"
            )
            self.run_ffmpeg_command(cmd)

            if not os.path.exists(video_out_path):
                raise RuntimeError("Output not created")
            fd = self.get_duration(video_out_path)
            print(f"✅ simple xfade concat: {video_out_path} ({fd:.2f}s)")
            return video_out_path

        except Exception as e:
            print(f"❌ concat_videos_simple_transitions: {e}")
            raise

        finally:
            for p in temp_extended:
                try:
                    if p and os.path.isfile(p):
                        os.remove(p)
                except OSError:
                    pass

    def concat_videos_demuxer(self, video_segments, keep_audio_if_has=False):
        if len(video_segments) == 1:
            return video_segments[0]["path"]

        video_paths = [seg["path"] for seg in video_segments]

        video_out_path = config.get_temp_file(self.pid, "mp4")
        
        try:
            concat_file_path = os.path.join(self.temp_dir, "chunk_concat_list.txt")
            with open(concat_file_path, "w", encoding="utf-8") as f:
                for video_path in video_paths:
                    f.write(self._concat_demuxer_path_line(video_path))
            
            concat_cmd = [
                ffmpeg_path, "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", concat_file_path,
                "-c:v", "libx264",  # Re-encode video to ensure consistency
                "-preset", "medium",
                "-crf", "18",
            ]
            concat_cmd.extend(self._get_video_output_args(keyframe_interval=False))
            
            # Handle audio based on availability and settings
            if not keep_audio_if_has:
                concat_cmd.append("-an")  # Remove audio stream
            else:
                # Re-encode audio to ensure consistency
                concat_cmd.extend(self._get_audio_encode_args())
            
            concat_cmd.extend(self._get_output_optimization_args())
            concat_cmd.append(video_out_path)
            
            print(f"🔨 Executing FFmpeg concat command...")
            self.run_ffmpeg_command(concat_cmd)
            
            final_duration = self.get_duration(video_out_path)
            print(f"✅ Successfully concatenated {len(video_paths)} chunks using simple demuxer : {video_out_path}")
            print(f"   📐 Final duration: {final_duration:.2f}s")
            
            # Cleanup concat file
            if os.path.exists(concat_file_path):
                os.remove(concat_file_path)
            
            return video_out_path
            
        except Exception as e:
            print(f"❌ Simple demuxer concatenation error: {e}")
            # Cleanup concat file
            concat_file_path = os.path.join(self.temp_dir, "chunk_concat_list.txt")
            if os.path.exists(concat_file_path):
                os.remove(concat_file_path)
            raise RuntimeError(f"Simple demuxer concatenation failed: {e}") from e


    def build_video_on_segments(self, scenes):
        video_segments = []
        audio_segments = []
        raw_scene_index = 0
        for scene in scenes:
            if scene.get("effect_audio", None):
                if os.path.exists(scene["effect_audio"]):
                    audio_segments.append(scene)
            if raw_scene_index != scene["raw_scene_index"]:
                video_segments.append({"path":scene["video"], "transition":"random", "duration":1.0})
            else:
                video_segments.append({"path":scene["video"], "transition":"fade", "duration":1.0})
            raw_scene_index = scene["raw_scene_index"]

        # Step 2: Group video segments into smaller chunks for stable transition processing  
        # Reduce chunk size to 8 videos max - transitions become unstable with too many videos
        chunk_size = 8
        video_chunks = [video_segments[i:i + chunk_size] for i in range(0, len(video_segments), chunk_size)]
        
        print(f"🎬 Processing {len(video_segments)} videos in {len(video_chunks)} chunks of up to {chunk_size} videos each (with transitions)")
        
        # Step 3: Process each chunk separately
        chunk_segs = []
        temp_files_to_cleanup = []
        
        for i, chunk in enumerate(video_chunks):
            print(f"   📹 Processing chunk {i+1}/{len(video_chunks)} with {len(chunk)} videos...")
            try:
                chunk_output = self.concat_videos_demuxer(chunk)
                
                # Verify chunk was created successfully
                if not os.path.exists(chunk_output):
                    raise RuntimeError(f"Chunk output file was not created: {chunk_output}")
                
                chunk_duration = self.get_duration(chunk_output)
                if chunk_duration <= 0:
                    raise RuntimeError(f"Chunk has invalid duration: {chunk_duration}")
                
                chunk_segs.append({"path":chunk_output, "transition":"fade", "duration":1.0})
                temp_files_to_cleanup.append(chunk_output)
                print(f"   ✅ Chunk {i+1} processed successfully: {chunk_duration:.2f}s")
                
            except Exception as chunk_error:
                print(f"❌ Error processing chunk {i+1}: {chunk_error}")
                print(f"   📹 Chunk videos: {[seg['path'] for seg in chunk]}")
                # Don't fail completely - try to continue with remaining chunks
                # But warn about missing content
                print(f"⚠️  Chunk {i+1} will be skipped - this may result in missing video content!")
        
        # Step 4: Final concatenation of all chunk videos
        if len(chunk_segs) == 0:
            raise RuntimeError("No chunks were successfully processed! All video segments failed.")
        elif len(chunk_segs) == 1:
            # Only one chunk, just copy it
            print(f"✅ Single chunk processed, copied to final video")
            return chunk_segs[0]["path"]

        else:
            # Multiple chunks, concatenate them with shorter transitions between chunks
            print(f"🔗 Final concatenation of {len(chunk_segs)} chunk videos...")
            # Add debugging to show chunk details
            total_chunk_duration = 0
            for i, chunk_seg in enumerate(chunk_segs):
                chunk_duration = self.get_duration(chunk_seg["path"])
                total_chunk_duration += chunk_duration
                print(f"   📹 Chunk {i+1}: {chunk_duration:.2f}s - {chunk_seg['path']}")
            print(f"   📐 Total expected duration: {total_chunk_duration:.2f}s")
            
            return self.concat_videos_demuxer(chunk_segs)


    # cmd = f'..\ffmpeg\\bin\\ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 "{filename}"'
    def get_duration(self, filename):
        if not filename:
            return 0.0
        
        # Check cache first
        if filename in FfmpegProcessor._duration_cache:
            return FfmpegProcessor._duration_cache[filename]
        
        try:    
            result = self.run_ffmpeg_command([
                ffprobe_path,
                "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                filename
                ])
            
            if result.returncode == 0 and result.stdout.strip():
                duration = float(result.stdout.strip())
                # Save to cache
                FfmpegProcessor._duration_cache[filename] = duration
                return duration
            return 0.0
        except Exception as e:
            print(f"FFmpeg Error: {e}")
            return 0.0

    def get_video_stream_duration(self, filename):
        """视频流时长（忽略更长的音轨，避免 format duration 误判）。"""
        if not filename:
            return 0.0
        try:
            result = self.run_ffmpeg_command([
                ffprobe_path,
                "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                filename,
            ])
            if result.returncode == 0 and result.stdout.strip():
                duration = float(result.stdout.strip())
                if duration > 0:
                    return duration
        except Exception as e:
            print(f"FFmpeg video stream duration error: {e}")
        return self.get_duration(filename)

    @classmethod
    def clear_duration_cache(cls):
        """Clear all cached duration values"""
        cls._duration_cache.clear()

    @classmethod
    def invalidate_duration_cache(cls, filename):
        """Remove a specific file from the duration cache (use when file is modified)"""
        if filename in cls._duration_cache:
            del cls._duration_cache[filename]
        abs_name = os.path.abspath(filename) if filename else ""
        if abs_name and abs_name in cls._duration_cache:
            del cls._duration_cache[abs_name]

    def _ffprobe_stream_duration(self, filename: str, stream: str) -> float:
        if not filename:
            return 0.0
        try:
            result = self.run_ffmpeg_command([
                ffprobe_path,
                "-v", "error",
                "-select_streams", stream,
                "-show_entries", "stream=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                filename,
            ])
            if result.returncode == 0 and result.stdout.strip():
                duration = float(result.stdout.strip())
                if duration > 0:
                    return duration
        except Exception as e:
            print(f"FFmpeg stream duration error ({stream}): {e}")
        return 0.0

    def get_playback_duration(self, filename, *, fresh: bool = False) -> float:
        """UI 播放用时长：format / 视频流 / 音频流 取最大；``fresh=True`` 时先清缓存再探测。"""
        if not filename:
            return 0.0
        if fresh:
            self.invalidate_duration_cache(filename)
        fmt = float(self.get_duration(filename) or 0.0)
        vid = self._ffprobe_stream_duration(filename, "v:0")
        aud = self._ffprobe_stream_duration(filename, "a:0")
        return max(fmt, vid, aud, 0.0)

    def get_resolution(self, filename):
        """Get the resolution (width, height) of an image or video file"""
        try:
            result = self.run_ffmpeg_command([
                ffprobe_path,
                "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=width,height",
                "-of", "default=noprint_wrappers=1:nokey=1",
                filename
            ])
            
            if result.stdout.strip():
                lines = result.stdout.strip().split('\n')
                if len(lines) >= 2:
                    width = int(lines[0])
                    height = int(lines[1])
                    return width, height
            return None, None
        except Exception as e:
            print(f"FFmpeg Error getting resolution: {e}")
            return None, None

    def _probe_video_size_and_fps(self, filename):
        """一次 ffprobe 读取首路视频宽高与帧率，供 resize 与 GUI 复用，减少重复子进程。"""
        try:
            result = self.run_ffmpeg_command([
                ffprobe_path,
                "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=width,height,r_frame_rate",
                "-of", "json",
                filename,
            ])
            data = json.loads(result.stdout or "{}")
            streams = data.get("streams") or []
            if not streams:
                return None, None, None
            s = streams[0]
            w = int(s["width"]) if s.get("width") is not None else None
            h = int(s["height"]) if s.get("height") is not None else None
            r = (s.get("r_frame_rate") or "0/1").strip()
            if "/" in r:
                num, den = r.split("/", 1)
                fps_f = float(num) / float(den) if float(den) != 0 else 0.0
            else:
                fps_f = float(r) if r else 0.0
            fps_i = int(round(fps_f)) if fps_f > 0 else None
            return w, h, fps_i
        except Exception as e:
            print(f"ffprobe size/fps: {e}")
            return None, None, None

    def probe_video_stream_basic(self, video_path: str):
        """返回 {"width","height","fps"} 或 None（无视频轨时）。"""
        w, h, fps = self._probe_video_size_and_fps(video_path)
        if w is None or h is None:
            return None
        return {"width": w, "height": h, "fps": fps}

    def _output_fps_for_resize_encode(self, src_fps):
        """重编码缩放时输出帧率：永远是 STANDARD_FPS（48）。20261209 起不再沿用源帧率（src_fps 只保留为参数兼容）。
        注意 ffmpeg 的 -r / fps= 只会重复或丢帧，不做运动插值。"""
        return STANDARD_FPS


    def mirror_video(self, video_path):
        output_file = config.get_temp_file(self.pid, "mp4")
        cmd = self._ffmpeg_input_args(video_path)
        cmd.extend(self._get_video_output_args())
        cmd.extend(self._get_audio_encode_args(bitrate=None))
        cmd.extend(self._get_output_optimization_args())
        cmd.extend([
            "-vf", "hflip",
            output_file
        ])
        self.run_ffmpeg_command(cmd)
        print(f"✅ Video mirrored successfully: {output_file}")
        return output_file

    def _apply_corner_logo_to_video(self, src_video, dest_video, logo_path, opts, corner: str) -> bool:
        """
        在视频角落叠加 PNG（先 upscale：横屏 1920×1080 / 竖屏 1080×1920）。

        corner: ``br`` 右下角；``tl`` 左上角。
        opts: margin_x, margin_y, max_width, max_height（可选）

        叠加前将角标链路强制为 rgba，以保持透明 PNG 的 alpha，`overlay` 按透明度与底图混合，
        不会用整块不透明像素盖住下层视频。
        """
        corner = (corner or "br").lower()
        if corner not in ("br", "tl"):
            raise ValueError("corner must be 'br' or 'tl'")
        if not Path(logo_path).exists():
            return False
        dims = self.get_resolution(str(src_video))
        if dims and dims[0] is not None and dims[1] is not None:
            w, h = dims
            out_w, out_h = (1920, 1080) if w >= h else (1080, 1920)
            upscale = (
                f"[0:v]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease,"
                f"pad={out_w}:{out_h}:(ow-iw)/2:(oh-ih)/2[v_base]"
            )
            video_in = "[v_base]"
        else:
            upscale = ""
            video_in = "[0:v]"
        margin_x = opts.get("margin_x", 20)
        margin_y = opts.get("margin_y", 20)
        max_w = opts.get("max_width")
        max_h = opts.get("max_height")
        if dims and dims[0] is not None and dims[1] is not None:
            vw, vh = dims
            frame_w, frame_h = (1920, 1080) if vw >= vh else (1080, 1920)
            if max_w is not None and max_w >= frame_w:
                max_w = None
            if max_h is not None and max_h >= frame_h:
                max_h = None
        if max_w is not None and max_h is not None:
            max_w, max_h = int(max_w), int(max_h)
        if max_w is not None and max_h is not None:
            scl = (
                f"scale={max_w}:{max_h}:force_original_aspect_ratio=decrease,"
                f"format=rgba"
            )
        elif max_w is not None:
            scl = f"scale={int(max_w)}:-1,format=rgba"
        elif max_h is not None:
            scl = f"scale=-1:{int(max_h)},format=rgba"
        else:
            scl = None

        # 透明 PNG：先转 rgba（含调色板+tRNS），再 scale；最后再 rgba，避免某些版本 scale 丢弃 alpha，
        # 否则透明区会变成实色整块盖住底层视频。
        if scl:
            logo_chain = f"[1:v]format=rgba,{scl}[wm]"
        else:
            logo_chain = "[1:v]format=rgba[wm]"

        if corner == "br":
            overlay_expr = f"main_w-overlay_w-{margin_x}:main_h-overlay_h-{margin_y}"
        else:
            overlay_expr = f"{margin_x}:{margin_y}"
        overlay_part = f"{logo_chain};{video_in}[wm]overlay={overlay_expr}[v]"
        filt = f"{upscale};{overlay_part}" if upscale else overlay_part.replace(video_in, "[0:v]")
        cmd = [
            ffmpeg_path,
            "-y",
            "-i",
            str(src_video),
            "-i",
            str(logo_path),
            "-filter_complex",
            filt,
            "-map",
            "[v]",
            "-map",
            "0:a?",
            "-c:a",
            "copy",
            str(dest_video),
        ]
        try:
            subprocess.run(cmd, check=True, capture_output=True, timeout=600)
            return True
        except Exception as e:
            print(f"❌ Corner logo overlay failed ({corner}): {e}")
            return False

    def apply_watermark_to_flat_image(
        self,
        image_path: str,
        watermark_path: str,
        wm_opts: dict | None = None,
        *,
        output_path: str | None = None,
    ) -> str:
        """静态图右下角叠水印，输出 webp 路径（默认写入临时文件）。"""
        from PIL import Image

        opts = wm_opts or {}
        base = Image.open(image_path).convert("RGBA")
        wm = Image.open(watermark_path).convert("RGBA")
        bw, bh = base.size
        margin_x = int(opts.get("margin_x", 20))
        margin_y = int(opts.get("margin_y", 20))
        max_w = opts.get("max_width")
        max_h = opts.get("max_height")
        if max_w is not None and max_w >= bw:
            max_w = None
        if max_h is not None and max_h >= bh:
            max_h = None
        ww, wh = wm.size
        if max_w is not None and max_h is not None:
            wmc = wm.copy()
            wmc.thumbnail((int(max_w), int(max_h)), Image.Resampling.LANCZOS)
            wm = wmc
        elif max_w is not None:
            nw = int(max_w)
            wm = wm.resize((nw, max(1, int(wh * nw / max(1, ww)))), Image.Resampling.LANCZOS)
        elif max_h is not None:
            nh = int(max_h)
            wm = wm.resize((max(1, int(ww * nh / max(1, wh))), nh), Image.Resampling.LANCZOS)
        ww, wh = wm.size
        x = max(0, bw - ww - margin_x)
        y = max(0, bh - wh - margin_y)
        base.paste(wm, (x, y), wm)
        out = output_path or config.get_temp_file(self.pid or "img_wm", "webp")
        base.convert("RGB").save(out, "WEBP", quality=90, method=6)
        return out

    def apply_watermark_to_video(self, src_video, dest_video, watermark_path, opts):
        """
        对视频叠加水印（右下角），输出到 dest_video。
        加水印前先 upscale：横屏 -> 1920x1080，竖屏 -> 1080x1920（与 NotebookLM_Processor 一致）。
        opts: margin_x, margin_y, max_width, max_height（可选）
        """
        return self._apply_corner_logo_to_video(src_video, dest_video, watermark_path, opts, "br")

    def apply_headmark_to_video(self, src_video, dest_video, headmark_path, opts):
        """对视频叠加左上角 PNG 角标。opts 与 apply_watermark_to_video 相同。"""
        return self._apply_corner_logo_to_video(src_video, dest_video, headmark_path, opts, "tl")

    def watermark_clip_with_preprocess(self, src_video: str, dest_video: str, watermark_path, opts: dict) -> bool:
        """
        与 add_watermark_cli.process_video 一致：偏小分辨率先 resize，再叠加水印。
        """
        src_abs = os.path.abspath(src_video)
        vp = src_abs
        dims = self.get_resolution(vp)
        if not dims or dims[0] is None or dims[1] is None:
            print(f"❌ Watermark: cannot read resolution: {vp}")
            return False
        width, height = dims
        resized = None
        try:
            if width > height:
                if width < 1200:
                    resized = self.resize_video(vp, 1280, 720)
                    if resized:
                        vp = resized
            else:
                if width < 700:
                    resized = self.resize_video(vp, 720, 1280)
                    if resized:
                        vp = resized
            return self.apply_watermark_to_video(vp, dest_video, watermark_path, opts)
        finally:
            if vp != src_abs and os.path.isfile(vp):
                try:
                    os.remove(vp)
                except OSError:
                    pass

    def headmark_clip_with_preprocess(self, src_video: str, dest_video: str, headmark_path, opts: dict) -> bool:
        """偏小分辨率先 resize，再在左上角叠加 PNG 角标。"""
        src_abs = os.path.abspath(src_video)
        vp = src_abs
        dims = self.get_resolution(vp)
        if not dims or dims[0] is None or dims[1] is None:
            print(f"❌ Headmark: cannot read resolution: {vp}")
            return False
        width, height = dims
        try:
            if width > height:
                if width < 1200:
                    resized = self.resize_video(vp, 1280, 720)
                    if resized:
                        vp = resized
            else:
                if width < 700:
                    resized = self.resize_video(vp, 720, 1280)
                    if resized:
                        vp = resized
            return self.apply_headmark_to_video(vp, dest_video, headmark_path, opts)
        finally:
            if vp != src_abs and os.path.isfile(vp):
                try:
                    os.remove(vp)
                except OSError:
                    pass

    def reverse_video(self, video_path):
        output_file = config.get_temp_file(self.pid, "mp4")
        
        # Check if video has audio stream
        has_audio = self.has_audio_stream(video_path)
        
        try:
            cmd = self._ffmpeg_input_args(video_path)
            cmd.extend(self._get_video_output_args())
            if not has_audio:
                cmd.extend(self._get_audio_encode_args(bitrate=None))
            cmd.extend(self._get_output_optimization_args())
            cmd.extend([
                "-vf", "reverse",
                output_file
            ])

            print(f"🔄 Reversing video: {os.path.basename(video_path)} (audio: {'yes' if has_audio else 'no'})")
            self.run_ffmpeg_command(cmd)
            print(f"✅ Video reversed successfully: {output_file}")
            return output_file
            
        except subprocess.CalledProcessError as e:
            print(f"❌ FFmpeg Error reversing video: {e.stderr}")
    


    def _extend_and_standardize_video(self, input_video_path, extension_duration, output_path):
        try:
            # Get input video properties
            input_duration = self.get_duration(input_video_path)
            width, height = self.get_resolution(input_video_path)
            
            # Build ffmpeg command: tpad first (clone last frame) then scale/pad for standardization
            # Order matters: tpad on original preserves correct last frame; scale/pad can corrupt if done first
            cmd = self._ffmpeg_input_args(input_video_path)
            
            # Add audio parameters if video has audio
            if self.has_audio_stream(input_video_path):
                cmd.extend([
                    # Extend audio with silence to match video
                    "-af", f"apad=pad_dur={extension_duration:.5f}",
                ])
                cmd.extend(self._get_audio_encode_args())
            
            # Add standard output parameters
            cmd.extend(self._get_video_output_args(keyframe_interval=True))
            cmd.extend(self._get_output_optimization_args())
            # tpad=stop_duration:stop_mode=clone (match extend_video_with_last_frame)
            scale_pad = f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black"
            cmd.extend([
                "-vf", f"tpad=stop_duration={extension_duration:.5f}:stop_mode=clone,{scale_pad}",
                output_path
            ])
            
            # Execute command
            result = self.run_ffmpeg_command(cmd)
            
            if result.returncode != 0:
                print(f"❌ Extension failed: {result.stderr[:500]}")
                print(f"{' '.join(cmd)}")
                return False
            
            # Verify output
            if not os.path.exists(output_path):
                print(f"❌ Output file not created")
                return False
            
            output_duration = self.get_duration(output_path)
            expected_duration = input_duration + extension_duration
            
            # Allow some tolerance for rounding
            if abs(output_duration - expected_duration) > 0.2:
                print(f"⚠️ Duration mismatch: got {output_duration:.2f}s, expected {expected_duration:.2f}s")
                # Don't fail, but warn
            
            return True
            
        except Exception as e:
            print(f"❌ Error in _extend_and_standardize_video: {str(e)}")
            return False

    def extend_clip_end_with_last_frame(
        self,
        video_path: str,
        extension_sec: float,
        output_path: str | None = None,
    ) -> str | None:
        """在片段末尾克隆最后一帧延长 ``extension_sec`` 秒（音轨以静音补齐），用于拼接前定格。"""
        ext = float(extension_sec or 0)
        if ext <= 0:
            out = output_path or config.get_temp_file(self.pid, "mp4")
            shutil.copy2(video_path, out)
            return out
        out = output_path or config.get_temp_file(self.pid, "mp4")
        ok = self._extend_and_standardize_video(video_path, ext, out)
        return out if ok else None


    def extend_video_to_duration(self, input_video_path, target_duration, output_video_path):
        """
        Extend video to target duration by:
        1. Adding 1 sec of the first frame at the beginning
        2. If still need more duration, extend the end with the last frame (but 1 sec less than before)
        
        EFFECT-PRESERVING VERSION: Uses copy operations instead of filters
        """
        try:
            # Get the duration of the input video
            input_duration = self.get_duration(input_video_path)
            
            if input_duration > target_duration:
                raise ValueError(f"Input video duration ({input_duration:.2f}s) is longer than target duration ({target_duration:.2f}s)")
            
            # Calculate total extension needed
            total_extension_needed = target_duration - input_duration
            
            if abs(total_extension_needed) < 0.1:  # If extension needed is very small (within 0.1s)
                # Just copy the file if extension is minimal
                shutil.copy2(input_video_path, output_video_path)
                return True
            
            print(f"🎬 Extending video (EFFECT-PRESERVING): {input_duration:.2f}s → {target_duration:.2f}s")
            
            # Verify input video resolution before proceeding
            vid_width, vid_height = self.get_resolution(input_video_path)
            if not vid_width or not vid_height:
                print(f"⚠️  Warning: Could not detect resolution of {input_video_path}, proceeding with defaults")
            else:
                print(f"📐 Input video resolution: {vid_width}x{vid_height}")
            
            # EFFECT-PRESERVING APPROACH: Create extension segments and concatenate using demuxer
            return self._extend_video_effect_preserving(input_video_path, target_duration, output_video_path, total_extension_needed)
            
        except Exception as e:
            print(f"Error extending video: {str(e)}")
            return False


    def _extend_video_effect_preserving(self, input_video_path, target_duration, output_video_path, extension_needed):
        """
        Extend video while preserving effects using segment concatenation
        Simple approach: just extend at the end with last frame
        """
        temp_files = []
        
        try:
            os.makedirs(self.temp_dir, exist_ok=True)
            
            # Simplified approach: just extend at the end with the needed duration
            print(f"   🔧 Creating {extension_needed:.2f}s extension from last frame...")
            
            # Step 1: Extract last frame as image
            temp_last_image = os.path.join(self.temp_dir, f"last_frame_{hash(input_video_path) % 100000}.png")
            temp_files.append(temp_last_image)
            
            # Extract the actual last frame using a more robust approach
            # First get the video duration, then seek to a safe position near the end
            video_duration = self.get_duration(input_video_path)
            safe_seek_time = max(0, video_duration - 0.1)  # 0.1s from end, but not negative
            
            extract_cmd = self._ffmpeg_input_args(input_video_path)
            extract_cmd.extend([
                "-ss", str(safe_seek_time),  # Seek to 0.1s from end
                "-vframes", "1",      # Extract 1 frame
                "-q:v", "2",          # High quality
                "-update", "1",       # Update mode for single frame
                temp_last_image
            ])
            result = self.run_ffmpeg_command(extract_cmd)
            if result.returncode != 0:
                print(f"❌ Last frame extraction failed!")
                print(f"   Command: {' '.join(extract_cmd)}")
                print(f"   Stderr: {result.stderr}")
                print(f"   Input video: {input_video_path}")
                return False
            
            # Verify image was created
            if not os.path.exists(temp_last_image):
                print(f"❌ Last frame image was not created: {temp_last_image}")
                return False
            
            # Step 2: Create extension video from last frame
            temp_extension_video = os.path.join(self.temp_dir, f"extension_{hash(input_video_path) % 100000}.mp4")
            temp_files.append(temp_extension_video)
            
            # Ensure extension duration is valid (minimum 0.1 sec)
            actual_extension_duration = max(0.1, extension_needed)
            
            # Create extension video with same properties as input
            # Detect input video resolution for encoder selection
            vid_width, vid_height = self.get_resolution(input_video_path)
            if vid_width and vid_height:
                print(f"🎬 Input video resolution: {vid_width}x{vid_height}")
            else:
                # Fallback to default resolution if detection fails
                vid_width, vid_height = self.width, self.height
                print(f"⚠️  Could not detect video resolution, using default: {vid_width}x{vid_height}")
            
            extension_cmd = self._ffmpeg_input_args(temp_last_image)
            extension_cmd.extend(self._get_video_output_args())
            extension_cmd.extend(self._get_output_optimization_args())
            extension_cmd.extend([
                "-loop", "1",
                "-t", f"{actual_extension_duration:.3f}",
                "-vf", f"scale={vid_width}:{vid_height}:force_original_aspect_ratio=decrease,pad={vid_width}:{vid_height}:(ow-iw)/2:(oh-ih)/2:black",
                temp_extension_video
            ])
            
            print(f"   🎬 Creating extension video ({actual_extension_duration:.3f}s) with resolution {vid_width}x{vid_height}...")
            result = self.run_ffmpeg_command(extension_cmd)
            if result.returncode != 0:
                print(f"❌ Extension video creation failed!")
                print(f"   Command: {' '.join(extension_cmd)}")
                print(f"   Stderr: {result.stderr}")
                print(f"   Extension duration: {actual_extension_duration:.3f}s")
                print(f"   Target resolution: {vid_width}x{vid_height}")
                return False
            
            # Verify extension video was created
            if not os.path.exists(temp_extension_video):
                print(f"❌ Extension video was not created: {temp_extension_video}")
                return False
            
            # Step 3: Concatenate original + extension using demuxer
            concat_list_file = os.path.join(self.temp_dir, f"concat_list_{hash(input_video_path) % 100000}.txt")
            temp_files.append(concat_list_file)
            
            # Create concat list with absolute paths and proper escaping
            with open(concat_list_file, 'w', encoding='utf-8') as f:
                # Use forward slashes for cross-platform compatibility
                original_path = os.path.abspath(input_video_path).replace('\\', '/')
                extension_path = os.path.abspath(temp_extension_video).replace('\\', '/')
                f.write(f"file '{original_path}'\n")
                f.write(f"file '{extension_path}'\n")
            
            print(f"   🔗 Concatenating original + extension with re-encoding for consistency...")
            
            # Always re-encode to ensure consistency with other clips
            if True:
                # Re-encode with matching parameters
                concat_cmd_encode = self._ffmpeg_input_args(concat_list_file)
                concat_cmd_encode.extend(self._get_video_output_args(keyframe_interval=False))
                concat_cmd_encode.extend(self._get_output_optimization_args())
                concat_cmd_encode.extend([
                    "-f", "concat",
                    "-safe", "0",
                    output_video_path
                ])
                result = self.run_ffmpeg_command(concat_cmd_encode)
                if result.returncode != 0:
                    print(f"❌ Re-encode concat failed: {result.stderr}")
                    return False
            
            # Verify output video was created and has reasonable duration
            if not os.path.exists(output_video_path):
                print(f"❌ Output video was not created: {output_video_path}")
                return False
            
            final_duration = self.get_duration(output_video_path)
            if final_duration <= 0:
                print(f"❌ Output video has invalid duration: {final_duration}")
                return False
            
            # Verify duration is close to target (allow 0.2s tolerance for frame alignment)
            duration_diff = abs(final_duration - target_duration)
            if duration_diff > 0.2:  # More strict: only 0.2s tolerance
                print(f"❌ Extension failed: Final duration ({final_duration:.3f}s) differs from target ({target_duration:.3f}s) by {duration_diff:.3f}s")
                print(f"   This usually indicates codec mismatch in concat operation")
                # Don't cleanup - keep files for debugging
                return False
            
            # Cleanup temp files only on success
            for temp_file in temp_files:
                try:
                    if os.path.exists(temp_file):
                        os.remove(temp_file)
                except Exception as cleanup_error:
                    print(f"⚠️ Failed to cleanup temp file {temp_file}: {cleanup_error}")
            
            print(f"   ✅ Video extended successfully: {final_duration:.3f}s")
            return True
            
        except Exception as e:
            print(f"❌ Error in effect-preserving extension: {str(e)}")
            import traceback
            print(f"Full traceback: {traceback.format_exc()}")
            # Cleanup on failure
            for temp_file in temp_files:
                try:
                    if os.path.exists(temp_file):
                        os.remove(temp_file)
                except:
                    pass
            return False


    def image_to_webp(self, input_image):
        if input_image.endswith(".webp"):
            return input_image
            
        output_path = config.get_temp_file(self.pid, "webp")
        self.run_ffmpeg_command([
            ffmpeg_path, "-y",
            "-i", input_image,
            "-c:v", "libwebp",
            "-compression_level", "4",  # 压缩级别 (0-6, 4为平衡速度和质量)
            "-q:v", "75",  # 质量参数 (0-100, 75为高质量)
            output_path
        ])
        return output_path
        

    @staticmethod
    def prep_mosaic_source_layer(
        src_path: str,
        tw: int,
        sh: int,
        bottom_trim_px: int,
        *,
        fill_rgb: tuple[int, int, int] = (255, 255, 255),
        shift_x: int = 0,
    ):
        """单张横屏图源：cover 缩放至覆盖 ``tw×sh``，水平视窗相对居中偏移 ``shift_x``（像素，正右负左），裁底后得到与拼图条一致的一层。

        与 ``compose_landscape_vertical_mosaic_webp`` 中单层逻辑一致，供 GUI 预览与拼接共用。
        """
        from PIL import Image

        tw, sh = int(tw), int(sh)
        h_trimmed = sh - bottom_trim_px
        if h_trimmed <= 0:
            raise ValueError("bottom_trim_px 过大，裁剪后高度无效")
        fill = tuple(fill_rgb)

        img = Image.open(src_path)
        try:
            img.seek(0)
        except EOFError:
            pass
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGBA") if img.mode == "LA" else img.convert("RGB")
        w0, h0 = img.size
        scale = max(tw / w0, sh / h0)
        nw = max(1, int(round(w0 * scale)))
        nh = max(1, int(round(h0 * scale)))
        img = img.resize((nw, nh), Image.Resampling.LANCZOS)
        left_center = (nw - tw) // 2
        top_c = (nh - sh) // 2
        left = left_center + int(shift_x)
        max_left = max(0, nw - tw)
        left = max(0, min(left, max_left))
        img = img.crop((left, top_c, left + tw, top_c + sh))
        if img.mode == "RGBA":
            bg = Image.new("RGB", (tw, sh), fill)
            bg.paste(img, mask=img.split()[3])
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")
        return img.crop((0, 0, tw, h_trimmed))

    @staticmethod
    def mosaic_crop_shift_limits(src_path: str, tw: int, sh: int) -> tuple[int, int]:
        """相对「居中裁切」的水平偏移允许范围 ``[min_shift, max_shift]``（含端点）。正数往右、负数往左。"""
        from PIL import Image

        tw, sh = int(tw), int(sh)
        with Image.open(src_path) as im:
            w0, h0 = im.size
        scale = max(tw / w0, sh / h0)
        nw = max(1, int(round(w0 * scale)))
        if nw < tw:
            return 0, 0
        left_center = (nw - tw) // 2
        return (-left_center, (nw - tw) - left_center)

    @staticmethod
    def mosaic_viewport_shift_limits(stage_tw: int, viewport_w: int) -> tuple[int, int]:
        """在 ``stage_tw`` 宽的条带内取出 ``viewport_w`` 宽视窗时，相对「居中」的水平偏移允许范围（正=视窗右移）。"""
        st, ow = int(stage_tw), int(viewport_w)
        if st <= ow:
            return 0, 0
        c = (st - ow) // 2
        return (-c, (st - ow) - c)

    def compose_landscape_vertical_mosaic_webp(
        self,
        paths: list[str],
        *,
        stage_w: int,
        stage_h: int,
        bottom_trim_px: int,
        vertical_align: str = "center",
        vertical_gap_top_fraction: float | None = None,
        fill_rgb: tuple[int, int, int] = (255, 255, 255),
        horizontal_crop_shifts: list[int] | None = None,
        viewport_crop_shifts: list[int] | None = None,
    ) -> str:
        """2 或 3 张横屏图纵向拼接后置于竖版画布 ``self.width×self.height``（如 1080×1920）。

        每张图：按比例放大铺满 ``stage_w×stage_h`` 后居中裁剪（``horizontal_crop_shifts`` 在图源上平移视窗）；
        再在 **条带宽度** 内按 ``viewport_crop_shifts`` 取出 ``self.width`` 宽的一列（默认居中，等同原先整幅再左右裁）；
        再裁掉底部 ``bottom_trim_px`` 行；自上而下拼接。条带此时已为画布宽，不再做整幅横向居中裁。

        vertical_align:
          - ``center``：整块在画布垂直方向居中（双图默认）；若给出 ``vertical_gap_top_fraction`` 则按比例拆分上下留白
          - ``top``：靠上对齐，下部留白（便于叠水印）（三图流水线）

        vertical_gap_top_fraction:
          - 仅当拼接条高度小于画布、且 ``vertical_align`` 为 ``center`` 时生效；
          - 总纵向留白 ``gap`` 中，分配给「上方留白」的比例 ``∈ [0,1]``（如 ``2/3`` 表示上留白 : 下留白 = 2 : 1）。
        """
        from PIL import Image

        n = len(paths)
        if n not in (2, 3):
            raise ValueError("compose_landscape_vertical_mosaic_webp 仅支持 2 或 3 张图")
        vertical_a = vertical_align.strip().lower()
        if vertical_a not in ("center", "top"):
            raise ValueError("vertical_align 须为 center 或 top")

        tw, sh = int(stage_w), int(stage_h)
        h_trimmed = sh - bottom_trim_px
        if h_trimmed <= 0:
            raise ValueError("bottom_trim_px 过大，裁剪后高度无效")

        fill = tuple(fill_rgb)

        if horizontal_crop_shifts is None:
            hsh = [0] * n
        else:
            hsh = list(horizontal_crop_shifts)
            if len(hsh) != n:
                raise ValueError(
                    f"horizontal_crop_shifts 长度须为 {n}（当前 {len(hsh)}）"
                )

        if viewport_crop_shifts is None:
            vsh = [0] * n
        else:
            vsh = list(viewport_crop_shifts)
            if len(vsh) != n:
                raise ValueError(
                    f"viewport_crop_shifts 长度须为 {n}（当前 {len(vsh)}）"
                )

        out_w = int(self.width)
        out_h = int(self.height)

        layers_full = [
            self.prep_mosaic_source_layer(
                p,
                tw,
                sh,
                bottom_trim_px,
                fill_rgb=fill_rgb,
                shift_x=hsh[i],
            )
            for i, p in enumerate(paths)
        ]

        layers: list = []
        for i, lay in enumerate(layers_full):
            ttw, tth = lay.size
            if ttw < out_w:
                raise ValueError(f"条带宽 {ttw} 小于画布宽 {out_w}")
            x0 = (ttw - out_w) // 2 + int(vsh[i])
            x0 = max(0, min(x0, ttw - out_w))
            layers.append(lay.crop((x0, 0, x0 + out_w, tth)))

        stacked_h = h_trimmed * n
        stacked = Image.new("RGB", (out_w, stacked_h), fill)
        yp = 0
        for lay in layers:
            stacked.paste(lay, (0, yp))
            yp += h_trimmed

        stripe = stacked

        canvas = Image.new("RGB", (out_w, out_h), fill)
        sh_stripe = stripe.height

        if sh_stripe > out_h:
            if vertical_a == "top":
                stripe = stripe.crop((0, 0, out_w, out_h))
            else:
                cut = (sh_stripe - out_h) // 2
                stripe = stripe.crop((0, cut, out_w, cut + out_h))
            canvas.paste(stripe, (0, 0))
        elif vertical_a == "top":
            canvas.paste(stripe, (0, 0))
        else:
            gap = out_h - sh_stripe
            if vertical_gap_top_fraction is not None:
                frac = max(0.0, min(1.0, float(vertical_gap_top_fraction)))
                y0 = int(round(gap * frac))
            else:
                y0 = gap // 2
            canvas.paste(stripe, (0, y0))

        output_image = config.get_temp_file(self.pid, "webp")
        canvas.save(output_image, "WEBP", quality=90, method=6)
        return output_image

    def compose_dual_landscape_vertical_mosaic_webp(
        self,
        path_top: str,
        path_bottom: str,
        *,
        stage_w: int = 1440,
        stage_h: int = 810,
        bottom_trim_px: int = 25,
        fill_rgb: tuple[int, int, int] = (255, 255, 255),
        horizontal_crop_shifts: list[int] | None = None,
        viewport_crop_shifts: list[int] | None = None,
    ) -> str:
        """双横屏图：1440×810 → 裁底 25 → 纵向拼接；在 1080×1920 画布上上下留白按 2:1（上 2/3、下 1/3）。"""
        return self.compose_landscape_vertical_mosaic_webp(
            [path_top, path_bottom],
            stage_w=stage_w,
            stage_h=stage_h,
            bottom_trim_px=bottom_trim_px,
            vertical_align="center",
            vertical_gap_top_fraction=2.0 / 3.0,
            fill_rgb=fill_rgb,
            horizontal_crop_shifts=horizontal_crop_shifts,
            viewport_crop_shifts=viewport_crop_shifts,
        )

    def compose_triple_landscape_vertical_mosaic_webp(
        self,
        path_a: str,
        path_b: str,
        path_c: str,
        *,
        stage_w: int = 1152,
        stage_h: int = 648,
        bottom_trim_px: int = 20,
        fill_rgb: tuple[int, int, int] = (255, 255, 255),
        horizontal_crop_shifts: list[int] | None = None,
        viewport_crop_shifts: list[int] | None = None,
    ) -> str:
        """三横屏图：1152×648 → 裁底 20 → 高度 628，自上而下拼接；在竖版画布顶部对齐，底部留白叠水印。"""
        return self.compose_landscape_vertical_mosaic_webp(
            [path_a, path_b, path_c],
            stage_w=stage_w,
            stage_h=stage_h,
            bottom_trim_px=bottom_trim_px,
            vertical_align="top",
            fill_rgb=fill_rgb,
            horizontal_crop_shifts=horizontal_crop_shifts,
            viewport_crop_shifts=viewport_crop_shifts,
        )

    def resize_image_smart(self, input_image, width=None, height=None):
        if width is None:
            width = self.width
        if height is None:
            height = self.height

        output_image = config.get_temp_file(self.pid, "webp")

        from PIL import Image
        input_width, input_height = self.get_resolution(input_image)

        with Image.open(input_image) as img:
            # WEBP格式支持RGB和RGBA模式，只转换不支持的模式
            if img.mode not in ('RGB', 'RGBA'):
                # 对于LA模式（灰度+透明），转换为RGBA以保留透明信息
                if img.mode == 'LA':
                    img = img.convert('RGBA')
                else:
                    # 其他模式（如P模式、灰度图等）转换为RGB
                    img = img.convert('RGB')
            
            # 计算宽高比
            input_ratio = input_width / input_height
            target_ratio = width / height
            
            # 如果宽高比基本相同（误差小于1%），直接缩放
            if abs(input_ratio - target_ratio) < 0.01:
                img = img.resize((width, height), Image.Resampling.LANCZOS)
            else:
                # 宽高比不同，需要智能裁剪
                if input_ratio > target_ratio:
                    # 输入图像更宽，裁剪左右两侧，保留中间部分
                    new_width = int(input_height * target_ratio)
                    left = (input_width - new_width) // 2
                    img = img.crop((left, 0, left + new_width, input_height))
                else:
                    # 输入图像更高，裁剪上下两侧，保留中间部分
                    new_height = int(input_width / target_ratio)
                    top = (input_height - new_height) // 2
                    img = img.crop((0, top, input_width, top + new_height))
                
                # 裁剪后缩放到目标尺寸
                img = img.resize((width, height), Image.Resampling.LANCZOS)
            
            img.save(output_image, 'WEBP', quality=90, method=6)

        return output_image



    def countLineLength(self, line):
        sections = line.split(' ')
        total_length = 0
        
        for section in sections:
            if self.is_all_english(section):
                total_length += max(1, int(len(section) / 3))
            else:
                total_length += len(section)
        
        return total_length


    def is_all_english(self, text):
        if not text:
            return True
        return all(ord(char) < 128 for char in text)


    def add_script_to_video(self, input_video_path, content, font):
        position = "footer"
        font_size = 120
        if content.lower().startswith("h_"):
            position = "header"
            content = content[2:]   
        elif content.lower().startswith("b_"):
            position = "body"
            content = content[2:]
        elif content.lower().startswith("f_"):
            position = "footer"
            content = content[2:]
        elif content.lower().startswith("hm_"):
            position = "header"
            font_size = 90
            content = content[3:]
        elif content.lower().startswith("bm_"):
            position = "body"
            font_size = 90
            content = content[3:]
        elif content.lower().startswith("fm_"):
            position = "footer"
            font_size = 90
            font_size = 120
            content = content[3:]
        elif content.lower().startswith("hl_"):
            font_size = 150
            position = "header"
            content = content[3:]   
        elif content.lower().startswith("bl_"):
            font_size = 150
            position = "body"
            content = content[3:]
        elif content.lower().startswith("fl_"):
            font_size = 150
            position = "footer"
            content = content[3:]
        elif content.lower().startswith("hs_"):
            position = "header"
            font_size = 60
            content = content[3:]
        elif content.lower().startswith("bs_"):
            position = "body"
            font_size = 60
            content = content[3:]
        elif content.lower().startswith("fs_"):
            position = "footer"
            font_size = 60
            content = content[3:]

        content = content.replace("\r", "")
        total_length = len(content)
        lines = content.split("\n")
        
        start_pos = 0.0
        for line in lines:
            line_length = self.countLineLength(line)
            # separate the line by the space, if section is english, count length like : length = charaters / 3

            font_s = font_size
            if line_length > 20:
                font_s -= 20
            elif line_length > 15:
                font_s -= 15
            elif line_length > 10:
                font_s -= 10
            elif line_length > 6:
                font_s -= 5

            end_pos = start_pos + line_length / total_length
            if end_pos > 1.0:
                end_pos = 1.0
            input_video_path = self.add_title_to_video(input_video_path, line, font, font_s, (start_pos, end_pos), position)
            start_pos = end_pos

        return input_video_path



    def add_title_to_video(self, input_video_path, title, font, font_size, title_show_portion=(0.01, 0.99), position="header"):
        output_file = config.get_temp_file(self.pid, "mp4")
        
        lines = title.split("_")
        if len(lines) == 2:
            font_size = font_size - 15
        elif len(lines) == 3:
            font_size = font_size - 25
        elif len(lines) > 3:
            font_size = font_size - 35

        try:
            # Get video duration and dimensions
            video_duration = self.get_duration(input_video_path)
            video_width, video_height = self.check_video_size(input_video_path)
            
            if video_width == 0 or video_height == 0:
                # Fallback to default dimensions
                video_width, video_height = self.width, self.height
                print(f"⚠️  Could not detect video resolution, using default: {video_width}x{video_height}")
            
            print(f"🎬 Adding title to video: {video_width}x{video_height}, Duration: {video_duration:.2f}s")
            
            # Calculate fade times based on title_show_portion parameter
            start_portion, end_portion = title_show_portion
            fadein_start = start_portion * video_duration
            fadein_end = end_portion * video_duration
            
            # Calculate fade duration dynamically based on show duration (max 0.5s or 5% of show duration)
            show_duration = fadein_end - fadein_start
            fade_duration = min(0.5, show_duration * 0.05)  # Use 5% of show duration or max 0.5s
            fade_duration = max(0.1, fade_duration)  # Minimum 0.1s for smooth fade
            
            # Calculate actual fade start and end times
            fade_in_end_time = fadein_start + fade_duration
            fade_out_start_time = fadein_end - fade_duration
            
            print(f"   Title show portion: {start_portion:.2f} - {end_portion:.2f} ({show_duration:.2f}s)")
            print(f"   Fade duration: {fade_duration:.2f}s")
            print(f"   Fade in: {fadein_start:.2f}s - {fade_in_end_time:.2f}s")
            print(f"   Full display: {fade_in_end_time:.2f}s - {fade_out_start_time:.2f}s")
            print(f"   Fade out: {fade_out_start_time:.2f}s - {fadein_end:.2f}s")
            
            # Calculate available text width for wrapping based on video dimensions
            aspect_ratio = video_width / video_height
            if aspect_ratio < 1.0:
                available_width = int(video_width * 0.92)  # 90% of width for narrow screens
                #font_size = int(font_size * 0.7)
            else:
                available_width = int(video_width * 0.85)  # 75% of width for wider screens
            
            # Calculate text wrapping with language-aware character width estimation
            script_type, estimated_char_width = self._detect_script_and_estimate_char_width(title, font_size)
            chars_per_line = max(4, int(available_width / estimated_char_width))
            title = title.replace('#',' ')
            wrapped_title = self._wrap_text(title, chars_per_line)
            
            print(f"   Original title: '{title}'")
            print(f"   Wrapped title: '{wrapped_title}'")
            
            # 使用完整路径的中文字体文件
            font_path = os.path.abspath(font["path"]).replace('\\', '\\\\').replace(':', '\\:')
            
            # 创建临时文本文件以避免FFmpeg文本转义问题，使用wrapped文本
            text_file_path = config.get_temp_file(self.pid, f"txt_{self.pid}.txt")
            with open(text_file_path, "w", encoding="utf-8") as f:
                f.write(wrapped_title)
            
            escaped_text_file_path = text_file_path.replace('\\', '\\\\').replace(':', '\\:')
            
            # Set text position based on position parameter and aspect ratio
            position_lower = position.lower()
            if position_lower == "header":
                # Header position - top of video
                if aspect_ratio < 1.0:
                    text_y_pos = int(video_height * 0.06)  # Position text higher in portrait mode
                else:
                    text_y_pos = int(video_height * 0.12)  # Position text at 14% from top
            elif position_lower == "body":
                # Body position - center of video
                text_y_pos = "(h-text_h)/2"  # Center vertically
            elif position_lower == "footer":
                # Footer position - bottom of video
                if aspect_ratio < 1.0:
                    text_y_pos = f"h-text_h-{int(video_height * 0.06)}"  # 8% from bottom in portrait mode
                else:
                    text_y_pos = f"h-text_h-{int(video_height * 0.09)}"  # 14% from bottom in landscape mode
            else:
                # Default to header if position not recognized
                print(f"⚠️  Unrecognized position '{position}', using header position")
                if aspect_ratio < 1.0:
                    text_y_pos = int(video_height * 0.08)
                else:
                    text_y_pos = int(video_height * 0.14)
            
            # Calculate line spacing reduction for multi-line text
            # More aggressive reduction for portrait mode (9:16) to save vertical space
            if aspect_ratio < 1.0:
                # Portrait mode: reduce by 70% of font size for tighter spacing
                line_spacing_reduction = -int(font_size * 0.7)
            else:
                # Landscape mode: reduce by 50% of font size
                line_spacing_reduction = -int(font_size * 0.5)
            
            # Check if input video has audio
            has_audio = self.has_audio_stream(input_video_path)
            
            # Build drawtext filter for title overlay with fade effects and line spacing
            drawtext_filter = (
                f"drawtext=fontfile='{font_path}':textfile='{escaped_text_file_path}':"
                f"fontcolor=white:fontsize={font_size}:"
                f"line_spacing={line_spacing_reduction}:"  # Reduce spacing between lines
                f"x=(w-text_w)/2:y={text_y_pos}:"
                f"enable='between(t,{fadein_start},{fadein_end})':"
                f"alpha='if(lt(t,{fade_in_end_time}),(t-{fadein_start})/{fade_duration},"
                f"if(lt(t,{fade_out_start_time}),1,1-(t-{fade_out_start_time})/{fade_duration}))'"
            )
            
            spacing_percentage = 70 if aspect_ratio < 1.0 else 50
            print(f"📝 Line spacing reduced by {-line_spacing_reduction}px ({spacing_percentage}% of font size {font_size}px for {'portrait' if aspect_ratio < 1.0 else 'landscape'} mode)")
            
            cmd = self._ffmpeg_input_args(input_video_path)
            cmd.extend(self._get_video_output_args())
            # Handle audio - re-encode to ensure consistency
            if has_audio:
                cmd.extend(self._get_audio_encode_args())
            cmd.extend(self._get_output_optimization_args())
            cmd.extend([
                "-vf", drawtext_filter,
                output_file
            ])
            
            self.run_ffmpeg_command(cmd)
            
            print(f"✅ Title successfully added to video at {position} position: {output_file}")
            # Clean up temporary text file
            if os.path.exists(text_file_path):
                os.remove(text_file_path)
                
        except Exception as e:
            print(f"❌ Error adding title to video: {e}")
            # Clean up temporary text file on error
            text_file_path = os.path.join(self.temp_dir, "txt_title.txt")
            if os.path.exists(text_file_path):
                os.remove(text_file_path)
        
        return output_file


    def add_title_to_image(self, input_image_path, title, font, font_size, position, text_color, bold):
        output_file = config.get_temp_file(self.pid, "png")
        
        try:
            # Use default font if none specified
            if font is None:
                font = self.font_title
            
            # Get image dimensions
            img_width, img_height = self.get_resolution(input_image_path)
            
            if img_width is None or img_height is None:
                raise ValueError(f"Could not detect image dimensions for: {input_image_path}")
            
            print(f"🖼️  Adding title to image: {img_width}x{img_height}")
            
            # Auto-calculate font size if not provided
            if font_size is None:
                # Base font size on image dimensions - larger images get bigger text
                base_size = min(img_width, img_height)
                font_size = max(16, int(base_size / 25))  # Minimum 16px, scale with image size
                print(f"📝 Auto-calculated font size: {font_size}px")
            
            # Calculate available text width based on position (leave generous margins)
            # Use much more conservative approach to ensure text fits
            if position.lower() in ["top-left", "bottom-left", "top-right", "bottom-right"]:
                available_width = int(img_width * 0.8)  # 80% of image width for corner positions
            else:
                available_width = int(img_width * 0.75)  # 75% of image width for center positions to be safe
            
            # Wrap text with language-aware character width estimation
            script_type, estimated_char_width = self._detect_script_and_estimate_char_width(title, font_size)
            chars_per_line = max(4, int(available_width / estimated_char_width))
            wrapped_title = self._wrap_text(title, chars_per_line)
            
            # Prepare font path with proper escaping
            font_path = os.path.abspath(font["path"]).replace('\\', '\\\\').replace(':', '\\:')
            
            # Create temporary text file with wrapped text
            text_file_path = os.path.join(self.temp_dir, f"txt_{self.pid}.txt")
            with open(text_file_path, "w", encoding="utf-8") as f:
                f.write(wrapped_title)
            
            escaped_text_file_path = text_file_path.replace('\\', '\\\\').replace(':', '\\:')
            
            # Calculate text position based on position parameter
            if position.lower() == "center":
                x_pos = "(w-text_w)/2"
                y_pos = "(h-text_h)/2"
            elif position.lower() == "top":
                x_pos = "(w-text_w)/2"
                y_pos = f"{int(img_height * 0.1)}"  # 10% from top
            elif position.lower() == "bottom":
                x_pos = "(w-text_w)/2"
                y_pos = f"h-text_h-{int(img_height * 0.1)}"  # 10% from bottom, accounting for text height
            elif position.lower() == "top-left":
                x_pos = f"{int(img_width * 0.05)}"   # 5% from left
                y_pos = f"{int(img_height * 0.1)}"   # 10% from top
            elif position.lower() == "top-right":
                x_pos = f"w-text_w-{int(img_width * 0.05)}"  # 5% from right, accounting for text width
                y_pos = f"{int(img_height * 0.1)}"           # 10% from top
            elif position.lower() == "bottom-left":
                x_pos = f"{int(img_width * 0.05)}"              # 5% from left
                y_pos = f"h-text_h-{int(img_height * 0.1)}"     # 10% from bottom, accounting for text height
            elif position.lower() == "bottom-right":
                x_pos = f"w-text_w-{int(img_width * 0.05)}"     # 5% from right, accounting for text width
                y_pos = f"h-text_h-{int(img_height * 0.1)}"     # 10% from bottom, accounting for text height
            else:
                # Default to center if position not recognized
                x_pos = "(w-text_w)/2"
                y_pos = "(h-text_h)/2"
                print(f"⚠️  Unrecognized position '{position}', using center")
            
            # Build drawtext filter for title overlay with text wrapping support and tight line spacing
            # Reduce line spacing by 50% of font size to make lines much closer
            line_spacing_reduction = -int(font_size * 0.5)  # Negative value reduces default spacing
            
            # Add bold effect by drawing the text multiple times with slight offsets
            if bold:
                # Create multiple drawtext filters with small offsets for bold effect
                # Scale offset with font size but cap it for very large fonts
                bold_offset = min(3, max(1, int(font_size * 0.02)))  # Reduced from 0.03 to 0.02 and capped at 3
                drawtext_filters = []
                
                # Reduce the number of offset copies for large fonts
                # Use diagonal offsets only to maintain bold effect with fewer filters
                offsets = [(-bold_offset, -bold_offset), 
                         (bold_offset, -bold_offset),
                         (-bold_offset, bold_offset),
                         (bold_offset, bold_offset)]
                
                # Add the offset copies
                for x_offset, y_offset in offsets:
                    offset_x = f"({x_pos}+{x_offset})"
                    offset_y = f"({y_pos}+{y_offset})"
                    
                    filter_str = (
                        f"drawtext=fontfile='{font_path}':textfile='{escaped_text_file_path}':"
                        f"fontcolor={text_color}:fontsize={font_size}:"
                        f"line_spacing={line_spacing_reduction}:"
                        f"x={offset_x}:y={offset_y}:"
                        f"box=1:boxcolor=0x664d00@0.2:boxborderw=3"
                    )
                    drawtext_filters.append(filter_str)
                
                # Add the center text last
                drawtext_filters.append(
                    f"drawtext=fontfile='{font_path}':textfile='{escaped_text_file_path}':"
                    f"fontcolor={text_color}:fontsize={font_size}:"
                    f"line_spacing={line_spacing_reduction}:"
                    f"x={x_pos}:y={y_pos}:"
                    f"box=1:boxcolor=0x664d00@0.2:boxborderw=3"
                )
                
                # Combine all filters
                drawtext_filter = ','.join(drawtext_filters)
                
            else:
                # Original non-bold filter
                drawtext_filter = (
                    f"drawtext=fontfile='{font_path}':textfile='{escaped_text_file_path}':"
                    f"fontcolor={text_color}:fontsize={font_size}:"
                    f"line_spacing={line_spacing_reduction}:"
                    f"x={x_pos}:y={y_pos}:"
                    f"box=1:boxcolor=0x664d00@0.2:boxborderw=3"
                )
            
            print(f"📝 Line spacing reduced by {-line_spacing_reduction}px (50% of font size {font_size}px)")
            if bold:
                print(f"📝 Bold effect enabled with {bold_offset}px offset")
            
            # Build FFmpeg command
            cmd = [
                ffmpeg_path, "-y",
                "-i", input_image_path,
                "-vf", drawtext_filter,
                "-q:v", "2",  # High quality for images
                output_file
            ]
            
            self.run_ffmpeg_command(cmd)
            
            print(f"✅ Title successfully added to image: {output_file}")
            print(f"   📝 Text: '{wrapped_title}' at position '{position}' with font size {font_size}px")
            
            # Clean up temporary text file
            if os.path.exists(text_file_path):
                os.remove(text_file_path)
                
            return output_file
                
        except Exception as e:
            print(f"❌ Error adding title to image: {e}")
            # Clean up temporary text file on error
            text_file_path = os.path.join(self.temp_dir, f"txt_{self.pid}.txt")
            if os.path.exists(text_file_path):
                os.remove(text_file_path)
            return None


    def _detect_script_and_estimate_char_width(self, text, font_size):
        # Count characters by script type
        cjk_count = 0
        latin_count = 0
        arabic_count = 0
        thai_count = 0
        other_count = 0
        
        for char in text:
            if char.isspace():
                continue
                
            # Get Unicode script information
            try:
                script_name = unicodedata.name(char, '').upper()
                
                # CJK characters (Chinese, Japanese, Korean)
                if ('CJK' in script_name or 
                    'CHINESE' in script_name or 
                    'JAPANESE' in script_name or 
                    'KOREAN' in script_name or
                    '\u4e00' <= char <= '\u9fff' or  # CJK Unified Ideographs
                    '\u3400' <= char <= '\u4dbf' or  # CJK Extension A
                    '\u3040' <= char <= '\u309f' or  # Hiragana
                    '\u30a0' <= char <= '\u30ff'):   # Katakana
                    cjk_count += 1
                    
                # Arabic characters
                elif ('ARABIC' in script_name or 
                      '\u0600' <= char <= '\u06ff' or  # Arabic block
                      '\u0750' <= char <= '\u077f'):   # Arabic Supplement
                    arabic_count += 1
                    
                # Thai characters
                elif ('THAI' in script_name or 
                      '\u0e00' <= char <= '\u0e7f'):   # Thai block
                    thai_count += 1
                    
                # Latin characters (English, European languages)
                elif ('LATIN' in script_name or 
                      char.isascii() or
                      '\u0000' <= char <= '\u007f' or  # Basic Latin
                      '\u0080' <= char <= '\u00ff' or  # Latin-1 Supplement
                      '\u0100' <= char <= '\u017f' or  # Latin Extended-A
                      '\u0180' <= char <= '\u024f'):   # Latin Extended-B
                    latin_count += 1
                    
                else:
                    other_count += 1
                    
            except:
                # If we can't determine the script, assume it's other
                other_count += 1
        
        total_chars = cjk_count + latin_count + arabic_count + thai_count + other_count
        
        if total_chars == 0:
            return "latin", font_size * 0.6  # Default fallback
        
        # Determine primary script based on highest count
        script_counts = {
            'cjk': cjk_count,
            'latin': latin_count, 
            'arabic': arabic_count,
            'thai': thai_count,
            'other': other_count
        }
        
        primary_script = max(script_counts, key=script_counts.get)
        
        # Estimate character width based on primary script
        if primary_script == 'cjk':
            # CJK characters are typically full-width (close to font size)
            estimated_width = font_size * 1.1
        elif primary_script == 'latin':
            # Latin characters are typically half-width or less
            estimated_width = font_size * 0.5  # More conservative for English
        elif primary_script == 'arabic':
            # Arabic characters vary but are generally narrower than CJK
            estimated_width = font_size * 0.85
        elif primary_script == 'thai':
            # Thai characters are typically narrower than CJK
            estimated_width = font_size * 0.6
        else:
            # Default for other scripts
            estimated_width = font_size * 1.1
        
        print(f"📝 Script analysis: CJK={cjk_count}, Latin={latin_count}, Arabic={arabic_count}, Thai={thai_count}, Other={other_count}")
        print(f"📝 Primary script: {primary_script}, Estimated char width: {estimated_width:.1f}px (font size: {font_size}px)")
        
        return primary_script, estimated_width


    def _wrap_text(self, text, max_chars_per_line):
        # First normalize different newline types to a consistent format
        # Handle both Windows (\r\n) and Unix (\n) newlines
        normalized_text = text.replace('\r\n', '\n').replace('\r', '\n')
        
        # Split by newlines first to preserve original line structure
        original_lines = normalized_text.split('\n')
        all_processed_lines = []
        
        for line in original_lines:
            # Process each original line separately
            if not line.strip():  # Empty line - preserve it
                all_processed_lines.append("")
                continue
                
            # Split by underscores to create forced line breaks within this line
            segments = line.split('_')
            line_result = []
            
            for i, segment in enumerate(segments):
                # Skip empty segments (except the first one which might be intentionally empty)
                if not segment and i > 0:
                    continue
                    
                words = segment.split()
                current_line = ""
                
                for word in words:
                    # Check if adding this word would exceed the line limit
                    test_line = current_line + (" " if current_line else "") + word
                    
                    if len(test_line) <= max_chars_per_line:
                        current_line = test_line
                    else:
                        # If current line is not empty, finish it and start a new line
                        if current_line:
                            line_result.append(current_line)
                            current_line = word
                        else:
                            # Word itself is longer than max_chars_per_line, force break it
                            if len(word) > max_chars_per_line:
                                # Split long word
                                while len(word) > max_chars_per_line:
                                    line_result.append(word[:max_chars_per_line])
                                    word = word[max_chars_per_line:]
                                if word:
                                    current_line = word
                            else:
                                current_line = word
                
                # Add the last line of this segment if it exists
                if current_line:
                    line_result.append(current_line)
            
            # Add all processed lines from this original line
            all_processed_lines.extend(line_result)
        
        return "\n".join(all_processed_lines)  # Use actual newlines for text file


    def _copy_file_with_retry(self, src: str, dst: str, max_attempts: int = 12) -> None:
        """
        复制到新的临时路径。Windows 下预览等进程占用源文件时，os.replace 常报 WinError 32；
        以只读方式 copy2 并短暂重试通常可成功。
        """
        last_err = None
        for attempt in range(max_attempts):
            try:
                shutil.copy2(src, dst)
                return
            except OSError as e:
                last_err = e
                time.sleep(0.08 * (1 + attempt))
        if last_err is not None:
            raise last_err
        raise OSError("_copy_file_with_retry: no attempts made")


    def _speed_match_video_duration(
        self, input_video_path, output_video_path, target_duration, segment_duration=None
    ):
        """
        用 setpts 拉伸/压缩时间轴，使画面时长接近 target_duration（仅输出视频轨，不含音频）。
        """
        if segment_duration is None:
            segment_duration = self.get_video_stream_duration(input_video_path)
        if target_duration <= 0.0 or abs(segment_duration - target_duration) < 0.1:
            self._copy_file_with_retry(input_video_path, output_video_path)
            return True

        speed_factor = segment_duration / target_duration
        setpts_multiplier = 1.0 / speed_factor
        print(
            f"🎬 Speed match: {segment_duration:.3f}s → {target_duration:.3f}s "
            f"(factor {speed_factor:.3f}x, setpts {setpts_multiplier:.6f})"
        )
        vf = (
            f"setpts={setpts_multiplier:.9f}*PTS,"
            f"trim=duration={target_duration:.6f},"
            f"setpts=PTS-STARTPTS"
        )

        cmd = self._ffmpeg_input_args(input_video_path)
        cmd.extend(self._get_video_output_args(keyframe_interval=False))
        cmd.extend([
            "-map", "0:v:0",
            "-an",
            "-vf", vf,
            "-t", f"{target_duration:.6f}",
            output_video_path,
        ])

        print(f"🔧 FFmpeg command: {' '.join(cmd)}")
        self.run_ffmpeg_command(cmd)
        self.invalidate_duration_cache(output_video_path)
        return True

    def _extend_video_only_to_duration(self, input_video_path, target_duration, output_video_path):
        """视频短于目标：末帧 clone 延长到 target_duration（仅视频轨）。"""
        segment_duration = self.get_video_stream_duration(input_video_path)
        if target_duration <= 0.0 or abs(segment_duration - target_duration) < 0.1:
            self._copy_file_with_retry(input_video_path, output_video_path)
            return output_video_path

        extend_by = target_duration - segment_duration
        if extend_by <= 0.01:
            self._copy_file_with_retry(input_video_path, output_video_path)
            return output_video_path

        print(
            f"🎬 Extend video: {segment_duration:.3f}s → {target_duration:.3f}s "
            f"(tpad +{extend_by:.3f}s)"
        )
        cmd = self._ffmpeg_input_args(input_video_path)
        cmd.extend(self._get_video_output_args(keyframe_interval=True))
        cmd.extend([
            "-map", "0:v:0",
            "-an",
            "-vf", f"tpad=stop_duration={extend_by:.6f}:stop_mode=clone",
            "-t", f"{target_duration:.6f}",
            output_video_path,
        ])
        self.run_ffmpeg_command(cmd)
        self.invalidate_duration_cache(output_video_path)
        return output_video_path

    def _trim_video_only_to_duration(self, input_video_path, target_duration, output_video_path):
        """视频长于目标：裁剪到 target_duration（仅视频轨）。"""
        segment_duration = self.get_video_stream_duration(input_video_path)
        if target_duration <= 0.0 or abs(segment_duration - target_duration) < 0.1:
            self._copy_file_with_retry(input_video_path, output_video_path)
            return output_video_path

        if segment_duration <= target_duration + 0.05:
            self._copy_file_with_retry(input_video_path, output_video_path)
            return output_video_path

        print(
            f"🎬 Trim video: {segment_duration:.3f}s → {target_duration:.3f}s"
        )
        vf = f"trim=duration={target_duration:.6f},setpts=PTS-STARTPTS"
        cmd = self._ffmpeg_input_args(input_video_path)
        cmd.extend(self._get_video_output_args(keyframe_interval=False))
        cmd.extend([
            "-map", "0:v:0",
            "-an",
            "-vf", vf,
            "-t", f"{target_duration:.6f}",
            output_video_path,
        ])
        self.run_ffmpeg_command(cmd)
        self.invalidate_duration_cache(output_video_path)
        return output_video_path

    def adjust_video_to_duration(self, input_video_path, target_duration, when_longer="trim"):
        """
        将视频画面时长对齐到 target_duration（仅处理视频轨，输出无音频）。

        when_longer 作为对齐模式（不仅限于「更长」）:
            - "speed": 任意长短均用 setpts 变速对齐（慢放或加速）
            - "trim": 比目标长则裁剪；比目标短则末帧 clone 延长（tpad）
        """
        output_video_path = config.get_temp_file(self.pid, "mp4")

        segment_duration = self.get_video_stream_duration(input_video_path)
        if target_duration <= 0.0 or abs(segment_duration - target_duration) < 0.1:
            self._copy_file_with_retry(input_video_path, output_video_path)
            return output_video_path

        if when_longer == "speed":
            try:
                self._speed_match_video_duration(
                    input_video_path, output_video_path, target_duration, segment_duration
                )
                out_dur = self.get_video_stream_duration(output_video_path)
                if out_dur > target_duration + 0.15:
                    print(
                        f"⚠️ Speed match still long ({out_dur:.3f}s > {target_duration:.3f}s), trimming"
                    )
                    return self._trim_video_only_to_duration(
                        output_video_path, target_duration, config.get_temp_file(self.pid, "mp4")
                    )
                if out_dur < target_duration - 0.15:
                    print(
                        f"⚠️ Speed match still short ({out_dur:.3f}s < {target_duration:.3f}s), extending"
                    )
                    return self._extend_video_only_to_duration(
                        output_video_path, target_duration, config.get_temp_file(self.pid, "mp4")
                    )
                return output_video_path
            except Exception as e:
                print(f"❌ Speed adjustment failed: {e}")
                if segment_duration < target_duration:
                    return self._extend_video_only_to_duration(
                        input_video_path, target_duration, output_video_path
                    )
                return self._trim_video_only_to_duration(
                    input_video_path, target_duration, output_video_path
                )

        if segment_duration < target_duration:
            return self._extend_video_only_to_duration(
                input_video_path, target_duration, output_video_path
            )

        return self._trim_video_only_to_duration(
            input_video_path, target_duration, output_video_path
        )


    def add_subtitle(self, output_path, video_path, subtitle_path, font, font_size):
        subtitle_path = subtitle_path.replace("/", "\\")
        # 获取字体目录的绝对路径
        font_file_path = os.path.abspath(self.font_video["path"])
        font_dir = os.path.dirname(font_file_path)
        
        print(f"📝 字幕处理信息:")
        print(f"  字体名称: {font['name']}")
        print(f"  字体目录: {font_dir}")
        print(f"  字幕文件路径: {subtitle_path}")
        print(f"  字幕文件是否存在: {os.path.exists(subtitle_path)}")
        
        # 使用你之前工作的方法，但做适当的路径转义
        subtitle_path = subtitle_path.replace('\\', '\\\\').replace(':', '\\:')
        font_dir_escaped = font_dir.replace('\\', '\\\\').replace(':', '\\:')
        
        print(f"🔄 使用转义后的路径:")
        print(f"  字幕路径: {subtitle_path}")
        print(f"  字体目录: {font_dir_escaped}")
        
        try:
            # 使用你之前工作的滤镜格式
            vf_filter = (
                f"subtitles='{subtitle_path}':"
                f"fontsdir='{font_dir_escaped}':"
                f"force_style='FontName={font['name']},FontSize={font_size}'"
            )
            
            print(f"   滤镜: {vf_filter}")
            
            cmd = self._ffmpeg_input_args(video_path)
            cmd.extend(self._get_video_output_args())
            cmd.extend(self._get_audio_encode_args(bitrate=None))
            cmd.extend(self._get_output_optimization_args())
            cmd.extend([
                "-hwaccel", "cuda",
                "-vf", vf_filter,
                output_path
            ])
            self.run_ffmpeg_command(cmd)
            print(f"✅ 字幕添加成功: {output_path}")
            return
            
        except subprocess.CalledProcessError as e:
            print(f"❌ 字幕添加失败: {e.stderr}")
            return


    def add_picture_in_picture(self, background_video, slide_in_video, start_time=0, ratio=0.333, transition_duration=1.0, position="right", mask=None, edge_blur=20):
        try:
            # 计算小视频的尺寸，确保为偶数（FFmpeg要求）
            slide_in_width, slide_in_height = self.get_resolution(background_video)
            slide_in_width = int(slide_in_width * ratio)
            slide_in_height = int(slide_in_height * ratio)
            if slide_in_width % 2 != 0:
                slide_in_width -= 1
            if slide_in_height % 2 != 0:
                slide_in_height -= 1
            resized_video = self.resize_video(slide_in_video, width=slide_in_width, height=slide_in_height)
            
            # 添加淡入淡出效果和形状遮罩
            if transition_duration > 0:
                resized_video = self.video_fade(resized_video, transition_duration, transition_duration, False)
            
            # 生成输出文件路径
            output_path = config.get_temp_file(self.pid, "mp4")
            
            # 获取视频时长信息
            slide_in_duration = self.get_duration(slide_in_video)
            background_duration = self.get_duration(background_video)
            
            # 计算叠加位置
            if position == "right":
                # 右下角，距离边缘20像素
                overlay_position = f"W-w-20:H-h-20"
            elif position == "left":
                # 左下角，距离边缘20像素
                overlay_position = f"20:H-h-20"
            elif position == "center":
                # 中心位置
                overlay_position = f"(W-w)/2:(H-h)/2"
            else:
                # 默认右下角
                overlay_position = f"W-w-20:H-h-20"
            
            # 构建滤镜链
            filter_complex_parts = []
            
            # 计算PiP的结束时间
            pip_end_time = start_time + slide_in_duration
            
            # 确保PiP不超过背景视频的长度
            if pip_end_time > background_duration:
                pip_end_time = background_duration
                print(f"⚠️ PiP视频将在背景视频结束时停止 (背景时长: {background_duration}s)")
            
            # 处理PiP视频时间同步 - 关键修复
            # 使用setpts来延迟PiP视频的开始时间，让它与背景视频的时间轴同步
            pip_delay_filter = f"[1:v]setpts=PTS+{start_time}/TB[pip_delayed]"
            filter_complex_parts.append(pip_delay_filter)
            
            # 添加边缘虚化效果
            # 创建alpha遮罩：从边缘向内渐变
            edge_blur_size = edge_blur  # 边缘虚化的像素大小（可通过参数配置）
            
            # 使用geq滤镜创建边缘渐变遮罩
            # 计算每个像素到边缘的最小距离，然后根据距离设置alpha值
            # 使用 yuva444p 格式（全分辨率色度）避免边缘色彩失真
            edge_fade_filter = (
                f"[pip_delayed]format=yuva444p,"
                f"geq=lum='lum(X,Y)':"
                f"cb='cb(X,Y)':"
                f"cr='cr(X,Y)':"
                f"a='if(lt(X,{edge_blur_size}),255*X/{edge_blur_size},"
                f"if(lt(Y,{edge_blur_size}),255*Y/{edge_blur_size},"
                f"if(gt(X,W-{edge_blur_size}),255*(W-X)/{edge_blur_size},"
                f"if(gt(Y,H-{edge_blur_size}),255*(H-Y)/{edge_blur_size},255))))'[pip_edge_faded]"
            )
            filter_complex_parts.append(edge_fade_filter)
            
            # PiP视频已经添加了边缘虚化效果
            overlay_input = "[pip_edge_faded]"
            
            # 添加叠加滤镜 - 添加时间控制来防止静态图像残留
            enable_condition = f"between(t,{start_time},{pip_end_time})"
            filter_complex_parts.append(
                f"[0:v]{overlay_input}overlay={overlay_position}:enable='{enable_condition}'"
            )
            
            # 组合完整的滤镜链
            filter_complex = ";".join(filter_complex_parts)
            
            # 构建完整的ffmpeg命令
            cmd = self._ffmpeg_input_args(background_video, resized_video)
            cmd.extend(self._get_audio_encode_args())  # 音频重新编码以确保格式一致
            cmd.extend(self._get_video_output_args(keyframe_interval=False))
            cmd.extend([
                "-filter_complex", filter_complex,
                "-map", "0:a",   # 使用背景视频的音频
                output_path
            ])
            
            print(f"🎬 开始添加画中画效果...")
            print(f"📍 开始时间: {start_time}s, 结束时间: {pip_end_time}s")
            print(f"✨ 边缘虚化: {edge_blur_size}像素")
            print(f"🔧 FFmpeg命令: {' '.join(cmd)}")
            
            # 执行ffmpeg命令
            result = self.run_ffmpeg_command(cmd)
            print(f"----------\n{' '.join(cmd)}\n------------")
            if result.returncode == 0:
                print(f"✅ 画中画添加成功: {output_path}")
                return output_path
            else:
                print(f"❌ 画中画添加失败: {result.stderr}")
                return None

        except Exception as e:
            print(f"❌ 画中画添加出错: {e}")
            return None
    
    

    # ffmpeg -ss 00:00:01 -to 00:00:50 -i %1 -c:v libx264 -c:a aac %~n1_.mp4
    def split_video(self, original_clip, position):
        f1st = self.trim_video( original_clip, start_time=0, end_time=position)
        s2nd = self.trim_video( original_clip, start_time=position)
        return f1st, s2nd



    def _combine_left_right_videos(self, left_video_path: str, right_video_path: str, output_video_path: str, quality: int = 18) -> bool:
        """Combine left and right videos into a single video horizontally with smart audio handling"""
        try:
            left_has_audio = self.has_audio_stream(left_video_path)
            right_has_audio = self.has_audio_stream(right_video_path)
            
            # Build ffmpeg command based on audio situation
            if not left_has_audio and not right_has_audio:
                cmd = f'ffmpeg -y -i "{left_video_path}" -i "{right_video_path}" -filter_complex "[0:v][1:v]hstack=inputs=2:shortest=1[v]" -map "[v]" -c:v libx264 -pix_fmt yuv420p -crf 18 "{output_video_path}"'
                
            elif left_has_audio and not right_has_audio:
                cmd = f'ffmpeg -y -i "{left_video_path}" -i "{right_video_path}" -filter_complex "[0:v][1:v]hstack=inputs=2:shortest=1[v]" -map "[v]" -map "0:a" -c:v libx264 -c:a aac -pix_fmt yuv420p -crf {quality} "{output_video_path}"'
                
            elif not left_has_audio and right_has_audio:
                cmd = f'ffmpeg -y -i "{left_video_path}" -i "{right_video_path}" -filter_complex "[0:v][1:v]hstack=inputs=2:shortest=1[v]" -map "[v]" -map "1:a" -c:v libx264 -c:a aac -pix_fmt yuv420p -crf {quality} "{output_video_path}"'
                
            else:
                cmd = f'ffmpeg -y -i "{left_video_path}" -i "{right_video_path}" -filter_complex "[0:v][1:v]hstack=inputs=2:shortest=1[v];[0:a][1:a]amix=inputs=2:duration=shortest:dropout_transition=2:normalize=0[a]" -map "[v]" -map "[a]" -c:v libx264 -c:a aac -pix_fmt yuv420p -crf {quality} "{output_video_path}"'
            
            result = self.run_ffmpeg_command(cmd)
            print("Video combination completed successfully")
            return True
            
        except subprocess.CalledProcessError as e:
            print(f"Video combination failed, command: {cmd}")
            return False
        except Exception as e:
            print(f"Unexpected error combining left and right videos: {e}")
            return False

