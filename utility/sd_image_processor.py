import json
from utility.zh_convert import to_simplified as _to_simplified  # t210u
import base64
import requests
from PIL import Image
from datetime import datetime
from io import BytesIO
from rembg import remove
import os
import config
from pathlib import Path
import threading
# VIDEO_WIDTH and VIDEO_HEIGHT are now obtained from project config via ffmpeg_processor
from typing import Dict, Any
import config_prompt
from . import llm_api
from .file_util import get_file_path, build_scene_media_prefix, safe_copy_overwrite
import subprocess


# DEPRECATED: I2V / 2I2V / S2V / WS2V / AI2V / INTP 和下面的 enhance_clip 已不从界面调用。
# 代码留在这里，免得以后想接回主动画、次动画、增主轨时找不到。
# 地址都来自 config「服务地址」段（.env 可改）；10.0.0.x 是不可达的占位地址。
GEN_CONFIG = {
        #"Story":{"url": "http://10.0.0.179:8188", "model": "banana", "seed": 1234567890, "steps": 4, "cfg": 1.0, "workflow":"\\\\10.0.0.179\\wan22\\ComfyUI\\user\\default\\workflows\\nano_banana.json"},
        #"Story":{"url": "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-image-preview:generateContent", "model": "banana", "seed": 1234567890, "steps": 4, "cfg": 1.0},
        "Story":{"url": config.COMFYUI_URL,                        "face": "flux","seed": 1234567890, "steps": 4, "cfg": 1.0, "workflow":os.path.join(config.COMFYUI_WORKFLOW_DIR, "flux_workflow.json")},
        "Host": {"url": config.COMFYUI_URL,                        "face": "flux","seed": 1234567890, "steps": 4, "cfg": 1.0, "workflow":os.path.join(config.COMFYUI_WORKFLOW_DIR, "flux_workflow_figure.json")},
        "SD":   {"url": config.SD_WEBUI_URL + "/sdapi/v1/txt2img",       "face": "sd",  "seed": 1234567890, "steps": 30,"cfg": 7.0},

        "I2V":    {"url": config.WAN_I2V_URL + "/wan/image2video",    "face": "66", "seed": 1234567890, "steps": 4, "cfg": 0.5, "motion_frame":16, "frame_rate":15, "max_frames":91,  "image_width":704, "image_height":400},
        "2I2V":   {"url": config.WAN_I2V_URL + "/wan/imagesss2video", "face": "66", "seed": 1234567890, "steps": 4, "cfg": 0.5, "motion_frame":4,  "frame_rate":15, "max_frames":91,  "image_width":704, "image_height":400},

        #"HS2V":   {"url": "http://10.0.0.222:9001/wan/infinite_s2v",   "face": "66", "seed": 1234567890, "steps": 4, "cfg": 0.5, "motion_frame":5,  "frame_rate":15, "max_frames":120, "image_width":922, "image_height":518},
        "HS2V":   {"url": config.WAN_S2V_URL + "/wan/infinite_s2v",   "face": "66", "seed": 1234567890, "steps": 4, "cfg": 0.5, "motion_frame":5,  "frame_rate":15, "max_frames":196, "image_width":720, "image_height":405},
        "S2V":    {"url": config.WAN_S2V_URL + "/wan/infinite_s2v",   "face": "66", "seed": 1234567890, "steps": 4, "cfg": 0.5, "motion_frame":5,  "frame_rate":15, "max_frames":226, "image_width":672, "image_height":378},
        "FS2V":   {"url": config.WAN_S2V_URL + "/wan/infinite_s2v",   "face": "66", "seed": 1234567890, "steps": 4, "cfg": 0.5, "motion_frame":4,  "frame_rate":15, "max_frames":335, "image_width":550, "image_height":310},
        "WS2V":   {"url": config.WAN_S2V_URL + "/wan/infinite_s2v",   "face": "66", "seed": 1234567890, "steps": 4, "cfg": 0.5, "motion_frame":5,  "frame_rate":15, "max_frames":91,  "image_width":468, "image_height":480},
        #"FS2V": {"url": "http://10.0.0.222:9001/wan/infinite_s2v",   "model": "wan", "seed": 1234567890, "steps": 4, "cfg": 1.0, "motion_frame":5,  "frame_rate":15, "max_frames":121, "image_width":683, "image_height":384},
        "AI2V":   {"url": config.WAN_I2V_URL + "/wan/action_transfer","face": "66", "seed": 1234567890, "steps": 4, "cfg": 0.5, "motion_frame":5,  "frame_rate":15, "max_frames":121, "image_width":853, "image_height":480},
        "INTP":   {"url": config.INTERP_URL + "/interpolate",        "face": "66", "seed": 1234567890, "steps": 4, "cfg": 0.5, "motion_frame":5,  "frame_rate":60, "max_frames":121, "image_width":853, "image_height":480}
}


class SDProcessor:


    """
    图像处理流水线类，提供图像卡通化、背景移除等功能
    """
    def __init__(self, workflow):
        self.prompt_url = ""
        self.prompt_model = ""


        self.workflow = workflow
        # Get video dimensions from ffmpeg_processor (will be set after workflow initialization)
        # For now, use default values - they will be updated when workflow is created
        
        self.llm_api = llm_api.LLMApi()

        # Set default image dimensions to match video dimensions
        self.wan_vidoe_count = 0
        self.infinite_vidoe_count = 0


    def resize_image(self, image, width, height):
        """调整图像大小并处理EXIF方向"""
        # 首先将base64字符串解码为二进制数据
        if isinstance(image, str):
            # 如果是base64编码的字符串，先解码
            image_data = base64.b64decode(image)
        else:
            image_data = image
            
        # 打开图像
        img = Image.open(BytesIO(image_data))
        
        try:
            exif = img._getexif()
            if exif:
                # EXIF方向标签
                orientation_tag = 274  # 0x0112
                if orientation_tag in exif:
                    orientation = exif[orientation_tag]
                    # 根据不同的方向值旋转图像
                    if orientation == 3:
                        img = img.rotate(180, expand=True)
                    elif orientation == 6:
                        img = img.rotate(270, expand=True)
                    elif orientation == 8:
                        img = img.rotate(90, expand=True)
        except (AttributeError, KeyError, IndexError):
            pass
        
        # 转换为RGBA并调整大小
        img = img.convert("RGBA")
        resized_img = img.resize(
            (int(width), int(height)),
            Image.LANCZOS
        )
        return resized_img


    def cartoonizeImage(self, image_b64, image_dimen, description, denoising):
        """将图像卡通化处理"""
        if image_dimen[0] > image_dimen[1]:
            width = 512
            height = 512*image_dimen[1]/image_dimen[0]
        else:
            width = 512*image_dimen[0]/image_dimen[1]
            height = 512

        positive = "pixar art style \n\n---------------\n\n" + description
        negative = "worst quality, low quality, normal quality, lowres, low details, oversaturated, undersaturated, overexposed, underexposed, grayscale, bw, bad photo, bad photography, bad art:1.4), (watermark, signature, text font, username, error, logo, words, letters, digits, autograph, trademark, name)"
        payload = {
            "init_images": [image_b64],
            "prompt": positive,
            "negative_prompt": negative,
            "steps": 30,
            "denoising_strength": denoising,  # 0.3–0.7 is typical
            "cfg_scale": 7.0,
            "width": width,
            "height": height,
            "seed": 1234567890,
            "sampler_name": "Euler a"  #"DPM++ 2M" "DPM++ 2M SDE Heun" 
            #"sd_model_checkpoint": "cartoon_model.ckpt",  # Optional if already loaded
        }

        # Generate curl command for debugging
        self._save_curl_command(GEN_CONFIG['SD']['url'], payload, "img2img")
        
        # Send request to AUTOMATIC1111 API
        response = requests.post(GEN_CONFIG['SD']['url'], json=payload, timeout=60)

        # Get and decode result
        r = response.json()

        resized_img = self.resize_image(r['images'][0], image_dimen[0], image_dimen[1])

        buffer = BytesIO()
        resized_img.save(buffer, format="PNG")
        return buffer.getvalue()


    def text2Image_sd(self, positive, negative, url, cfg, seed, steps, width, height):
        print(f"🖼️ 准备发送到IMAGE服务器{url}的图像尺寸: {width}x{height}")
        
        # 如果 prompt 是字典，转换为 JSON 字符串
        if isinstance(positive, dict):
            import json
            positive = json.dumps(positive, ensure_ascii=False)
        if isinstance(negative, dict):
            import json
            negative = json.dumps(negative, ensure_ascii=False)
        
        payload = {
            "prompt": positive,
            "negative_prompt": negative,
            "cfg_scale": cfg,
            "width": width,
            "height": height,
            "steps": steps,
            "seed": seed,
            "sampler_name": "Euler a"
        }
        # Generate curl command for debugging
        self._save_curl_command(url, payload, "txt2img")

        try:
            response = requests.post(url, json=payload, timeout=90)
            # Get and decode result
            r = response.json()
            image_b64 = r['images'][0]
            # 解码base64图像数据
            print(f"🔍 开始解码base64图像数据，长度: {len(image_b64)}")
            return base64.b64decode(image_b64)
        except Exception as e:
            print(f"❌ 图像缩放失败: {str(e)}")
            return None

    
    def text2Image_banana(self, url, workflow, positive, negative, image_list=None, width=None, height=None, cfg=None, seed=None, steps=None):
        """使用 Banana 模型生成文本到图像
        Returns:
            bytes: 生成的图像数据，失败时返回 None
        """
        pass


    def png_to_base64(self, image_path):
        with open(image_path, "rb") as image_file:
            encoded_string = base64.b64encode(image_file.read()).decode('utf-8')
            return f"data:image/png;base64,{encoded_string}"


    def remove_background(self, image_data):
        """去除图像背景"""
        removed = remove(image_data)
        # reduce the size to get ride of empty top bottom left right 
        
        # 转换为PIL图像
        img = Image.open(BytesIO(removed))
        
        # 获取非透明区域的边界
        # 创建图像的alpha通道
        alpha = img.getchannel('A')
        
        # 找到非透明像素的边界
        bbox = alpha.getbbox()
        
        if bbox:
            # 裁剪图像，只保留非透明部分
            cropped_img = img.crop(bbox)
            
            # 将裁剪后的图像保存到内存中
            output = BytesIO()
            cropped_img.save(output, format='PNG')
            output.seek(0)
            
            return output.getvalue()
        
        # 如果没有找到非透明区域，则返回原始图像
        return removed


    def save_image(self, image, filename, format="WEBP"):
        if os.path.exists(filename):
            os.remove(filename)
        # if image instanceof Image, then save it
        if isinstance(image, Image.Image):
            image.save(filename, format=format)
            return filename
        
        img = Image.open(BytesIO(image))
        img.save(filename, format=format)
        return filename


    def read_image(self, image_path):
        with open(image_path, "rb") as input_file:
            return input_file.read()


    def add_image_to_image(self, top_image, background_image, position):
        try:
            from PIL import Image
            from io import BytesIO
            
            # Load both images
            bg_img = Image.open(BytesIO(background_image))
            top_img = Image.open(BytesIO(top_image))
            
            # Get background image dimensions
            bg_width, bg_height = bg_img.size
            
            # Calculate target height for top image (3/4 of background height)
            target_height = int(bg_height * 5 / 6)
            
            # Calculate target width to maintain aspect ratio
            top_original_width, top_original_height = top_img.size
            aspect_ratio = top_original_width / top_original_height
            target_width = int(target_height * aspect_ratio)
            
            # Convert top image to binary data for resize_image method
            top_buffer = BytesIO()
            top_img.save(top_buffer, format='PNG')
            top_buffer.seek(0)
            top_binary = top_buffer.getvalue()
            
            # Resize top image to 3/4 of background height while keeping aspect ratio
            top_img = self.resize_image(top_binary, target_width, target_height)
            
            # Convert background to RGBA if it's not already
            if bg_img.mode != 'RGBA':
                bg_img = bg_img.convert('RGBA')
            
            # Convert top image to RGBA if it's not already
            if top_img.mode != 'RGBA':
                top_img = top_img.convert('RGBA')
            
            # Get dimensions (top_img has already been resized)
            top_width, top_height = top_img.size
            
            # Calculate position
            if position.lower() == "right":
                x = bg_width - top_width - 20  # 20px margin from right edge
                y = (bg_height - top_height)  # Center vertically
            elif position.lower() == "left":
                x = 20  # 20px margin from left edge
                y = (bg_height - top_height)  # Center vertically
            elif position.lower() == "center":
                x = (bg_width - top_width) // 2  # Center horizontally
                y = (bg_height - top_height)  # Center vertically
            else:
                # Default to center if position is not recognized
                x = (bg_width - top_width) // 2
                y = (bg_height - top_height) // 2
            
            # Ensure the top image doesn't go outside the background bounds
            x = max(0, min(x, bg_width - top_width))
            y = max(0, min(y, bg_height - top_height))
            
            # Create a copy of the background image
            result_img = bg_img.copy()
            
            # Paste the top image onto the background
            result_img.paste(top_img, (x, y), top_img)
            
            # Convert to binary data
            output = BytesIO()
            result_img.save(output, format='PNG')
            output.seek(0)
            
            return output.getvalue()
            
        except Exception as e:
            print(f"❌ Error adding image to image: {str(e)}")
            # Return the background image if there's an error
            return background_image


    def _save_curl_command(self, url, payload, api_type):
        """生成并保存curl命令用于调试"""
        try:
            debug_dir = os.path.join(config.get_temp_path(self.workflow.pid), "debug_curls")
            os.makedirs(debug_dir, exist_ok=True)
            
            # 生成时间戳用于文件名
            from datetime import datetime
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]  # 毫秒精度
            
            # 生成curl命令 - 根据API类型选择格式
            if api_type == "txt2img" and isinstance(payload, dict) and "prompt" in payload:
                # flux API使用multipart/form-data格式
                curl_command = f'curl --location "{url}" \\\n'
                for key, value in payload.items():
                    curl_command += f'  --form \'{key}="{value}"\' \\\n'
                curl_command = curl_command.rstrip(' \\\n')  # 移除最后的反斜杠
            else:
                # 其他API使用JSON格式
                curl_command = f'curl -X POST "{url}" \\\n'
                curl_command += '  -H "Content-Type: application/json" \\\n'
                curl_command += f'  -d \'{json.dumps(payload, indent=2, ensure_ascii=False)}\''
            
            # 保存到文件
            filename = f"{api_type}_{timestamp}.txt"
            filepath = os.path.join(debug_dir, filename)
            
            with open(filepath, 'w', encoding='utf-8') as f:
                f.write(f"# Stable Diffusion API Debug - {api_type.upper()}\n")
                f.write(f"# Generated at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
                f.write(f"# URL: {url}\n\n")
                f.write("# CURL Command:\n")
                f.write(curl_command)
                if api_type == "txt2img" and isinstance(payload, dict) and "prompt" in payload:
                    f.write("\n\n# Form Data:\n")
                    for key, value in payload.items():
                        f.write(f"{key}: {value}\n")
                else:
                    f.write("\n\n# Payload JSON (formatted):\n")
                    f.write(json.dumps(payload, indent=2, ensure_ascii=False))
                
            print(f"🔧 调试curl命令已保存到: {filepath}")
            
        except Exception as e:
            print(f"⚠️ 保存curl命令时出错: {str(e)}")


    def two_image_to_video(self, prompt, file_prefix, first_frame, last_frame, sound_path) :
        prompt = _to_simplified(prompt)  # t210u: 送出前转简体
        server_config = GEN_CONFIG["2I2V"]
        num_frames = server_config["frame_rate"] * self.workflow.ffmpeg_audio_processor.get_duration(sound_path) + 1
        if num_frames > server_config["max_frames"]:
            num_frames = server_config["max_frames"]

        # 如果 prompt 是字典，转换为 JSON 字符串
        if isinstance(prompt, dict):
            import json
            prompt = json.dumps(prompt, ensure_ascii=False)

        data = {
            'prompt': prompt,
            "negative_prompt": "",
            'filename_prefix': file_prefix,

            'image_width': server_config["image_width"] if self.workflow.ffmpeg_processor.width > self.workflow.ffmpeg_processor.height else server_config["image_height"],
            'image_height': server_config["image_height"] if self.workflow.ffmpeg_processor.width > self.workflow.ffmpeg_processor.height else server_config["image_width"],

            "cfg_scale": server_config["cfg"],
            "steps": server_config["steps"],
            "seed": server_config["seed"],

            'motion_frame': server_config["motion_frame"],
            'frame_rate': server_config["frame_rate"],
            'num_frames': int(num_frames)
        }

        files = {
            'first_frame': first_frame,
            'last_frame': last_frame
        }
        self.post_multipart(
            data=data,
            files=files,
            full_url=server_config["url"]
        )
        self.wan_vidoe_count += 1


    def action_transfer_video(self, prompt, file_prefix, image_path, sound_path, action_path) :
        prompt = _to_simplified(prompt)  # t210u: 送出前转简体
        duration = self.workflow.ffmpeg_audio_processor.get_duration(sound_path)
        if duration <= 0.0:
            print(f"🔴 音频时长为0")
            return

        if isinstance(prompt, dict):
            import json
            prompt = json.dumps(prompt, ensure_ascii=False)

        server_config = GEN_CONFIG["AI2V"]
        fps = server_config["frame_rate"]

        action_path = self.workflow.ffmpeg_processor.refps_video(action_path, fps)

        num_frames = int(duration * fps)
        max_frames = server_config["max_frames"]
        if num_frames > max_frames:
            num_frames = max_frames

        data = {
            'prompt': prompt,
            "negative_prompt": "",
            'filename_prefix': file_prefix,

            'image_width': server_config["image_width"] if self.workflow.ffmpeg_processor.width > self.workflow.ffmpeg_processor.height else server_config["image_height"],
            'image_height': server_config["image_height"] if self.workflow.ffmpeg_processor.width > self.workflow.ffmpeg_processor.height else server_config["image_width"],

            "cfg_scale": server_config["cfg"],
            "steps": server_config["steps"],
            "seed": server_config["seed"],

            'motion_frame': server_config["motion_frame"],
            'frame_rate': fps,
            'num_frames': int(num_frames)
        }

        files = {
            'image': image_path,
            'action': action_path
        }
        self.post_multipart(
            data=data,
            files=files,
            full_url=server_config["url"]
        )
        self.infinite_vidoe_count += 1


    def sound_to_video(self, prompt, file_prefix, image_path, sound_path, next_sound_path, animate_mode, silence=False) :
        # 如果 prompt 是字典，转换为 JSON 字符串
        prompt = _to_simplified(prompt)  # t210u: 送出前转简体
        if isinstance(prompt, dict):
            import json
            prompt = json.dumps(prompt, ensure_ascii=False)

        server_config = GEN_CONFIG[animate_mode]

        if not silence:
            fps = server_config["frame_rate"]
            max_frames = server_config["max_frames"]
            duration = self.workflow.ffmpeg_audio_processor.get_duration(sound_path)

            if next_sound_path:
                batch_sec = (max_frames-3.0)/fps
                batches = int(duration/batch_sec)
                remind_sec = duration - batches*batch_sec
                add_sec = batch_sec - remind_sec - 0.15
                if add_sec > 0.0:
                    next_sound_path = self.workflow.ffmpeg_audio_processor.audio_cut_fade(next_sound_path, 0, add_sec)
                    sound_path = self.workflow.ffmpeg_audio_processor.concat_audios([sound_path, next_sound_path])
                    duration = self.workflow.ffmpeg_audio_processor.get_duration(sound_path)
            # if int(duration*fps)+1 <= max_frames:
            #    max_frames = int(duration*fps)+1
            #    if max_frames % fps == 0:
            #        max_frames += 1
        else:    
            fps = server_config["frame_rate"]//2
            max_frames = int(server_config["max_frames"]//2)
            if max_frames % 2 == 0:
                max_frames += 1
            duration = self.workflow.ffmpeg_audio_processor.get_duration(sound_path)
            sound_path = self.workflow.ffmpeg_audio_processor.make_silence(duration)

        #num_frames = int(duration * fps)
        #if num_frames % 2 == 0:
        #    num_frames += 1
        #if num_frames > max_frames:
        #    num_frames = max_frames

        data = {
            'prompt': prompt,
            "negative_prompt": "",
            'filename_prefix': file_prefix,

            'image_width': server_config["image_width"] if self.workflow.ffmpeg_processor.width > self.workflow.ffmpeg_processor.height else server_config["image_height"],
            'image_height': server_config["image_height"] if self.workflow.ffmpeg_processor.width > self.workflow.ffmpeg_processor.height else server_config["image_width"],

            "cfg_scale": server_config["cfg"],
            "steps": server_config["steps"],
            "seed": server_config["seed"],

            'motion_frame': server_config["motion_frame"],
            'frame_rate': fps,
            'num_frames': int(max_frames)
        }

        files = {
            'image': image_path,
            'sound': sound_path
        }
        self.post_multipart(
            data=data,
            files=files,
            full_url=server_config["url"]
        )
        self.infinite_vidoe_count += 1


    def image_to_video(self, prompt, file_prefix, image_path, sound_path) :
        prompt = _to_simplified(prompt)  # t210u: 送出前转简体
        server_config = GEN_CONFIG["I2V"]
        num_frames = server_config["frame_rate"] * self.workflow.ffmpeg_audio_processor.get_duration(sound_path) + 1
        if num_frames > server_config["max_frames"]:
            num_frames = server_config["max_frames"]
        
        # 如果 prompt 是字典，转换为 JSON 字符串
        if isinstance(prompt, dict):
            import json
            prompt = json.dumps(prompt, ensure_ascii=False)
        
        data = {
            'prompt': prompt,
            "negative_prompt": "",
            'filename_prefix': file_prefix,

            'image_width': server_config["image_width"] if self.workflow.ffmpeg_processor.width > self.workflow.ffmpeg_processor.height else server_config["image_height"],
            'image_height': server_config["image_height"] if self.workflow.ffmpeg_processor.width > self.workflow.ffmpeg_processor.height else server_config["image_width"],
            
            "cfg_scale": server_config["cfg"],
            "steps": server_config["steps"],
            "seed": server_config["seed"],
            
            'motion_frame': server_config["motion_frame"],
            'frame_rate': server_config["frame_rate"],
            'num_frames': int(num_frames)
        }
        files = {
            'first_frame': image_path
        }

        self.post_multipart(
            data=data,
            files=files,
            full_url=server_config["url"]
        )
        self.wan_vidoe_count += 1


    def enhance_clip(self, pid, scene, track, level:str):
        """DEPRECATED: 界面上的增主轨已拿掉。这段增强代码留着。"""
        status = scene.get(track + "_status", "")
        print(f"enhance_clip {track} status: {status}")
        if status == "ENH2":
            return

        fps = scene.get(track + "_fps", 15)
        if fps > 24:
            fps = 15

        animate_mode = scene.get(track + "_animation", "")

        if animate_mode in config_prompt.ANIMATE_WS2V:
            left_input = get_file_path(scene, track + "_left")
            right_input = get_file_path(scene, track + "_right")
            if left_input and right_input:
                left_input = self.workflow.ffmpeg_processor.refps_video(left_input, fps)
                right_input = self.workflow.ffmpeg_processor.refps_video(right_input, fps)
                enhance_left_input = build_scene_media_prefix(pid, scene["id"], track, "ENH", True)
                enhance_left_input = config.get_temp_file(self.pid, "mp4", enhance_left_input + "_" + level + "_")
                safe_copy_overwrite(left_input, enhance_left_input)
                self._enhance_video(enhance_left_input)

                enhance_right_input = build_scene_media_prefix(pid, scene["id"], track, "ENH", True)
                enhance_right_input = config.get_temp_file(self.pid, "mp4", enhance_right_input + "_" + level + "_")
                safe_copy_overwrite(right_input, enhance_right_input)
                self._enhance_video(enhance_right_input)
                scene[track + "_status"] = "ENH1"
        else:
            input = get_file_path(scene, track)
            if input:
                input = self.workflow.ffmpeg_processor.refps_video(input, fps)
                enhance_input = build_scene_media_prefix(pid, scene["id"], track, "ENH", True)
                enhance_input = config.get_temp_file(pid, "mp4", enhance_input+"_"+level+"_")
                safe_copy_overwrite(input, enhance_input)
                self._enhance_video(enhance_input)
                scene[track + "_status"] = "ENH1"

 
    ENHANCE_SERVERS = list(config.ENHANCE_SERVERS) or ["http://10.0.0.235:5000"]
    current_enhance_server = 0

    def _enhance_video(self, video_path):
        """调用 REST API 增强单个视频"""
        try: # clip_project_20251208_1710_10708_S2V_13225050_original.mp4
            url = self.ENHANCE_SERVERS[self.current_enhance_server] + "/enhance"
            self.current_enhance_server = (self.current_enhance_server + 1) % len(self.ENHANCE_SERVERS)
            
            with open(video_path, 'rb') as video_file:
                files = {'video': video_file}
                
                print(f"🚀 正在调用视频增强API: {url}")
                response = requests.post(url, files=files, timeout=300)
                
                if response.status_code >= 200 and response.status_code < 300:
                    print("✅ 单视频增强成功")
                    print(f"📄 响应: {response.text}")
                else:
                    print(f"❌ 单视频增强失败，状态码: {response.status_code}")
                    print(f"📄 错误信息: {response.text}")
                    
        except requests.exceptions.RequestException as e:
            print(f"❌ REST API 调用失败: {str(e)}")
        except Exception as e:
            print(f"❌ 增强单视频时出错: {str(e)}")


    def _enhance_image_in_bat(self, image_path, face_weight=0.3):
        # 获取当前脚本所在目录的父目录（项目根目录），然后拼接 Real-ESRGAN 子文件夹
        #project_root = Path("__file__").parent.parent
        enhancer_root = Path("/ImageEnhance")
        realesrgan_python = enhancer_root / "venv" / "Scripts" / "python.exe"

        temp_path = config.get_temp_path(self.workflow.pid)
        face_args = f"--face_enhance --face_enhance_weight {face_weight}"  if face_weight > 0.09 else ""
        # Use explicit Python path to ensure we use the correct version
        batch_content = f"""
cd {enhancer_root}
call venv\\Scripts\\activate.bat
{str(realesrgan_python)} inference_realesrgan.py -n RealESRGAN_x2plus -i {image_path} -o {temp_path} --suffix out  {face_args}
"""
        batch_file = config.get_temp_file(self.workflow.pid, "bat")
        with open(batch_file, 'w', encoding='utf-8') as f:
            f.write(batch_content)

        result = subprocess.run([str(batch_file)], shell=True, capture_output=True, text=True, check=False, encoding='utf-8', errors='ignore', cwd=str(enhancer_root))
        print(f"Real-ESRGAN batch script return code: {result.returncode}")

        temp_output = temp_path +"/" + Path(image_path).stem + "_out" + Path(image_path).suffix
        return self.workflow.ffmpeg_processor.resize_image_smart(temp_output)


    def _enhance_image_in_api(self, image_path, face_enhance_weight=0.3):
        output_path = config.get_temp_file(self.workflow.pid, "webp")
        #url = "http://10.0.0.216:5050/enhance"
        url = os.getenv("ENHANCE_API_URL", "")
        
        # 打开图片文件
        with open(image_path, 'rb') as f:
            files = {'image': f}
            data = {
                'face_enhance_weight': face_enhance_weight
            }
            
            # 发送请求
            response = requests.post(url, files=files, data=data)
        
        # 检查响应
        if response.status_code == 200:
            # 保存增强后的图片
            with open(output_path, 'wb') as f:
                f.write(response.content)
            
            print(f"✅ 图片增强成功！输出: {output_path}")
            return self.workflow.ffmpeg_processor.resize_image_smart(output_path)
        else:
            error_msg = response.json().get('error', 'Unknown error')
            print(f"❌ 错误: {error_msg}")
            return None


    def post_multipart(self, 
                      full_url: str, 
                      data: Dict[str, Any] = None,
                      files: Dict[str, str] = None) -> requests.Response:
        # Prepare form data
        form_data = data.copy() if data else {}
        
        # Prepare files for upload (keep file paths for curl dump)
        files_to_upload = {}
        file_paths_for_curl = {}  # field_name -> file_path
        if files:
            for field_name, file_path in files.items():
                if not os.path.exists(file_path):
                    raise FileNotFoundError(f"File not found: {file_path}")
                file_paths_for_curl[field_name] = file_path
                files_to_upload[field_name] = open(file_path, 'rb')

        # Write equivalent curl command to project temp folder for debugging
        try:
            temp_dir = config.get_temp_path(self.workflow.pid)
            curl_filename = datetime.now().strftime("%Y%m%d%H%M%S") + ".txt"
            curl_path = os.path.join(temp_dir, curl_filename)
            curl_parts = ["curl", "-X", "POST", "--timeout", "60"]
            for k, v in form_data.items():
                curl_parts.append("-F")
                v_esc = str(v).replace('\\', '\\\\').replace('"', '\\"')
                curl_parts.append(f'"{k}={v_esc}"')
            for field_name, path in file_paths_for_curl.items():
                curl_parts.append("-F")
                curl_parts.append(f'"{field_name}=@{path}"')
            curl_parts.append(f'"{full_url}"')
            with open(curl_path, "w", encoding="utf-8") as cf:
                cf.write(" ".join(curl_parts))
        except Exception as e:
            pass  # ignore curl dump errors

        try:
            response = requests.post(
                full_url,
                data=form_data,
                files=files_to_upload,
                timeout=60
            )

            return response

        finally:
            # Close all opened files
            for file_obj in files_to_upload.values():
                file_obj.close()


# ---------------------------------------------------------------------------
# t148u: ComfyUI HTTP API — MiniMax H3 图生视频（workflow/MiniMax_H3_api.json）
# ---------------------------------------------------------------------------
# API 格式的工作流来自 ComfyUI 里一次成功运行（/history），节点按 class_type 找，不靠写死的 id：
#   MiniMaxH3ImageToVideo : prompt / width / height / first_frame（新加的 LoadImage 接进来）
#   PrimitiveFloat        : 秒数（ComfyMathExpression 换算帧数：24fps，至少 5 帧，向上取到 17n+5）
#   RandomNoise           : noise_seed
#   CreateVideo           : fps（帧数公式按 24fps 写死，改 fps 只改播放速度和时长）
#   SaveVideo             : filename_prefix；结果从 /history 的 outputs 里取，/view 下载
# t155u: 可选 last_frame（结束图，新加 LoadImage）；可选配音：LoadAudio → PixaromaH3AudioSync（插在模型/latent 和
#   采样之间，用工作流里的音频 VAE），把真实录音放进 H3 的声音部分、画面跟着对口型；CreateVideo 用它输出的音轨。
MINIMAX_H3_API_WORKFLOW = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                       "workflow", "MiniMax_H3_api_5070.json")  # t188u: 默认 5070；按选项传 workflow_path
MINIMAX_H3_FPS = 24


def _align_h3_frames(n: int) -> int:
    """Next legal MiniMax H3 length: 17n+5, at least 5 frames (workflow ComfyMathExpression)."""
    n = max(5, int(n))
    return n + (5 - n % 17) % 17


def minimax_h3_frames(seconds: float, fps: int = MINIMAX_H3_FPS) -> int:
    """和工作流里 ComfyMathExpression 一样：max(5, round(s*fps)) 再向上取到 17n+5（模型要求的帧数）。"""
    return _align_h3_frames(max(5, int(round(float(seconds) * fps))))


def _find_nodes(prompt: Dict[str, Any], class_type: str) -> list:
    return [k for k, v in prompt.items() if v.get("class_type") == class_type]


def _one_node(prompt: Dict[str, Any], class_type: str) -> str:
    ids = _find_nodes(prompt, class_type)
    if len(ids) != 1:
        raise ValueError(f"MiniMax H3 工作流里 {class_type} 节点应有 1 个，实际 {len(ids)} 个")
    return ids[0]


def build_minimax_h3_prompt(workflow: Dict[str, Any], *, image_name: str, prompt: str, seconds: float,
                            width: int, height: int, seed: int, fps=None, filename_prefix: str = "video/MiniMax_H3",
                            negative=None, last_image_name=None, audio_name=None,
                            ref_image_names=None) -> Dict[str, Any]:
    """把 API 格式工作流复制一份并填入参数（纯函数，可离线测）。image_name 是 /upload/image 返回的文件名。
    t216u: 工作流里是 MiniMaxH3ReferenceToVideo（R2V）时：场景图 = ref_image_0（<Picture 1>），
    ref_image_names（人物肖像）依次接 ref_image_1..（<Picture 2>..），最多共 9 张；
    再用 MiniMaxH3AddGuide 把场景图钉在第 0 帧（有结束图就钉在最后一帧）。"""
    import copy

    wf = copy.deepcopy(workflow)
    if width % 32 or height % 32:
        raise ValueError(f"MiniMax H3 的宽高必须是 32 的倍数（给的是 {width}x{height}）")
    if _find_nodes(wf, "MiniMaxH3ReferenceToVideo"):
        return _build_minimax_h3_r2v(wf, image_name=image_name, prompt=prompt, seconds=seconds, width=width,
                                     height=height, seed=seed, fps=fps, filename_prefix=filename_prefix,
                                     last_image_name=last_image_name, audio_name=audio_name,
                                     ref_image_names=list(ref_image_names or []))
    i2v = _one_node(wf, "MiniMaxH3ImageToVideo")
    text = (prompt or "").strip()
    # t162u: H3 只有正面条件（BasicGuider，没有负面 / CFG），「Avoid: 字幕, 日夜变化」写进去反而会被画出来，所以不加
    if negative is not None:
        try:
            from config_prompt import with_h3_no_subtitle_negative

            negative = with_h3_no_subtitle_negative(negative)  # t238u
        except Exception:  # noqa: BLE001
            pass
        print("[ComfyUI H3] 没有负面提示词输入，negative 不使用（已并入字幕禁词备查）")
    # t165u: H3 首尾帧对齐行里的结束秒数按实际帧数改准（17n+5 帧 / 24fps）
    import re as _re

    _end = minimax_h3_frames(seconds) / float(MINIMAX_H3_FPS)
    text = _re.sub(r"(Picture 2 \(from Shot \d+\) aligns with the )[0-9.]+(-second mark)", lambda m: f"{m.group(1)}{_end:.2f}{m.group(2)}", text)
    wf[i2v]["inputs"].update({"prompt": text, "width": int(width), "height": int(height)})
    load_id = str(max(int(k) for k in wf if str(k).isdigit()) + 1)
    wf[load_id] = {"class_type": "LoadImage", "inputs": {"image": image_name}, "_meta": {"title": "first_frame"}}
    wf[i2v]["inputs"]["first_frame"] = [load_id, 0]
    wf[i2v]["inputs"].pop("last_frame", None)
    if last_image_name:  # t155u: 结束图接到 MiniMaxH3ImageToVideo 的可选 last_frame
        last_id = str(int(load_id) + 1)
        wf[last_id] = {"class_type": "LoadImage", "inputs": {"image": last_image_name}, "_meta": {"title": "last_frame"}}
        wf[i2v]["inputs"]["last_frame"] = [last_id, 0]
    if audio_name:  # t155u: 配音对口型
        audio_vae = wf[_one_node(wf, "VAEDecodeAudio")]["inputs"]["vae"]
        guider = _one_node(wf, "BasicGuider")
        sampler = _one_node(wf, "SamplerCustomAdvanced")
        nid = max(int(k) for k in wf if str(k).isdigit())
        la_id, sync_id = str(nid + 1), str(nid + 2)
        wf[la_id] = {"class_type": "LoadAudio", "inputs": {"audio": audio_name}, "_meta": {"title": "scene_audio"}}
        wf[sync_id] = {"class_type": "PixaromaH3AudioSync",
                       "inputs": {"model": wf[guider]["inputs"]["model"], "latent": [i2v, 1],
                                  "audio_vae": audio_vae, "track": [la_id, 0]},
                       "_meta": {"title": "lip sync"}}
        wf[guider]["inputs"]["model"] = [sync_id, 0]
        wf[sampler]["inputs"]["latent_image"] = [sync_id, 1]
        wf[_one_node(wf, "CreateVideo")]["inputs"]["audio"] = [sync_id, 2]
    wf[_one_node(wf, "PrimitiveFloat")]["inputs"]["value"] = float(seconds)
    wf[_one_node(wf, "RandomNoise")]["inputs"]["noise_seed"] = int(seed)
    if fps:
        wf[_one_node(wf, "CreateVideo")]["inputs"]["fps"] = float(fps)
    wf[_one_node(wf, "SaveVideo")]["inputs"]["filename_prefix"] = filename_prefix
    return wf


def video_size_for(orientation: str, long_side: int = 1024) -> tuple:
    """t152u: 方向 → (宽, 高)：长边 long_side，短边按 16:9 / 9:16 算再取 32 的倍数。portrait → 576x1024。"""
    short = max(32, int(round(long_side * 9 / 16 / 32.0)) * 32)
    return (short, long_side) if str(orientation or "").lower() == "portrait" else (long_side, short)


def _parse_size(text: str, fallback: tuple) -> tuple:
    try:
        a, b = (int(x) for x in str(text).lower().replace("×", "x").split("x"))
        a, b = max(a, b), min(a, b)
        if a % 32 or b % 32 or b < 32:
            raise ValueError
        return a, b
    except Exception:  # noqa: BLE001
        print(f"[ComfyUI H3] 分辨率设置不对（{text}），用 {fallback[0]}x{fallback[1]}")
        return fallback


MINIMAX_LENGTHS = (6, 9, 12)  # 旧 UI 三档名义秒；分辨率门槛仍按 158 / 226 / 294 帧
MINIMAX_MIN_NOMINAL = 5  # 工作流 PrimitiveFloat 默认 5.0 秒（不是产品里发明的更短下限）
# 最长一档必须落在 17n+5。328（13.67 秒）末尾几帧会散成彩块。
# t498u: 分辨率提高一档（最长档 1184x672），最长改成 277 帧（11.54 秒）；原来最长的 311 帧档去掉。
MINIMAX_MAX_FRAMES = 277


def minimax_exact_seconds(seconds) -> float:
    """名义秒数 → 实际生成的秒数（17k+5 帧 / 24fps）：5→5.167，6→6.583，9→9.417，12→12.25。"""
    return minimax_h3_frames(float(seconds)) / MINIMAX_H3_FPS


MINIMAX_MIN_FRAMES = minimax_h3_frames(MINIMAX_MIN_NOMINAL)  # 124 帧 = 5.167 秒
MINIMAX_MIN_SECONDS = minimax_exact_seconds(MINIMAX_MIN_NOMINAL)
MINIMAX_MAX_SECONDS = MINIMAX_MAX_FRAMES / MINIMAX_H3_FPS  # 277 帧 = 11.541… 秒
MINIMAX_AUDIO_MIN_SECONDS = 4.0  # 带场景音频时的现有下限（不是无声自动的 5 秒）
MINIMAX_AUDIO_MIN_FRAMES = minimax_h3_frames(MINIMAX_AUDIO_MIN_SECONDS)  # 107 帧 = 4.458 秒

# 2026-12-08d: 「MiniMax tela」上限放宽到 362 帧 = 15.083 秒（17*21+5）。只有 tela 路径传 max_frames=TELA_MAX_FRAMES，
#   ComfyUI 单机路径不传，仍是 277 帧。tela 从对话文字估算长度时前后各加 0.5 秒（共 1 秒）。
TELA_MAX_FRAMES = 362
TELA_MAX_SECONDS = TELA_MAX_FRAMES / MINIMAX_H3_FPS  # 15.0833 秒
TELA_TEXT_PAD_SECONDS = 1.0  # 前 0.5 + 后 0.5


def tela_frames_for_text_estimate(speech_seconds: float, pad: float = TELA_TEXT_PAD_SECONDS,
                                  min_frames: int | None = None, max_frames: int = TELA_MAX_FRAMES) -> int:
    """对话文字估算的秒数 s → 帧数：(s + pad) 秒 × 24 向上取整，再向上取到 17k+5 格，夹在 [124, 362]。
    没有额外的安全帧（那 1 秒就是余量）；s ≤ 0（没有讲话）→ 最短 124 帧。"""
    import math

    lo = MINIMAX_MIN_FRAMES if min_frames is None else int(min_frames)
    s = float(speech_seconds or 0)
    if s <= 0:
        return lo
    raw = math.ceil((s + float(pad)) * MINIMAX_H3_FPS - 1e-6)
    return max(lo, min(int(max_frames), _align_h3_frames(raw)))


def minimax_frames_for_speech(speech_seconds: float, fps: int = MINIMAX_H3_FPS,
                             min_frames: int | None = None, max_frames: int | None = None) -> int:
    """台词/目标秒数 → 提交帧数：ceil(s×fps)+1 安全帧，再向上对齐 17n+5。

    默认夹在无声自动的 124–277（5.17–11.54 秒）。带场景音频时传入 min_frames=107（4 秒档）。
    """
    import math

    lo = MINIMAX_MIN_FRAMES if min_frames is None else int(min_frames)
    hi = MINIMAX_MAX_FRAMES if max_frames is None else int(max_frames)
    s = float(speech_seconds or 0)
    if s <= 0:
        return lo
    raw = math.ceil(s * float(fps) - 1e-9) + 1
    return max(lo, min(hi, _align_h3_frames(raw)))


def minimax_seconds_from_frames(frames: int) -> float:
    return int(frames) / float(MINIMAX_H3_FPS)


def minimax_submit_seconds(duration, max_frames=None) -> float:
    """Parse extra['duration'] into PrimitiveFloat seconds (legal frames / 24).

    Does **not** snap to 6/9/12. Legacy bucket strings ('6s'/'9s'/'12s', plus
    old 7/10/15 mappings) become that bucket's exact frame length. Numeric
    values (including already-aligned 7.2916…) are aligned via 17n+5 and
    clamped to 124–277 frames so a later builder cannot round them back.
    t498u: legacy '12s' (294 frames) is clamped to the 277-frame max too.
    """
    raw = str(duration or "").strip()
    key = raw.lower()
    if key in ("6s", "7s", "9s", "10s", "12s", "15s"):
        return minimax_seconds_from_frames(min(MINIMAX_MAX_FRAMES, minimax_h3_frames(minimax_snap_seconds(key))))
    try:
        s = float(key.rstrip("s") or 0)
    except Exception:  # noqa: BLE001
        s = float(MINIMAX_MIN_NOMINAL)
    # 2026-12-08d: max_frames（tela = 362）只放宽数字写法的长度；旧的 6s / 9s / 12s 档照旧夹到 277
    frames = max(MINIMAX_MIN_FRAMES, min(int(max_frames or MINIMAX_MAX_FRAMES), minimax_h3_frames(s)))
    return minimax_seconds_from_frames(frames)


ACTION_CLIP_MIN_S = 1.5  # t463u: 拆出来的单独动作那一节 1.5–4.5 秒
ACTION_CLIP_MAX_S = 4.5


def minimax_action_clip_frame_options(fps: int = MINIMAX_H3_FPS) -> list:
    """t463u: H3 帧格（17n+5）里落在 1.5–4.5 秒之间的帧数：39 / 56 / 73 / 90 / 107
    （1.625 / 2.333 / 3.042 / 3.75 / 4.458 秒；36 帧 = 1.5 秒、108 帧 = 4.5 秒都不在格上）。"""
    lo, hi = ACTION_CLIP_MIN_S * fps, ACTION_CLIP_MAX_S * fps
    return [f for f in range(5, int(hi) + 1, 17) if lo - 1e-9 <= f <= hi + 1e-9]


def minimax_action_clip_frames(seconds, fps: int = MINIMAX_H3_FPS) -> int:
    """t463u: 目标秒数 → 1.5–4.5 秒之间最近的合法帧数（一样近取长的）；不受 124 帧（5.17 秒）的最短限制。"""
    try:
        s = float(seconds or 0)
    except (TypeError, ValueError):
        s = ACTION_CLIP_MIN_S
    s = max(ACTION_CLIP_MIN_S, min(ACTION_CLIP_MAX_S, s))
    opts = minimax_action_clip_frame_options(fps)
    return min(opts, key=lambda f: (abs(f - s * fps), -f))


def minimax_action_clip_seconds(seconds) -> float:
    """t457u / t463u: 拆出来的单独动作那一节的实际生成长度：对到 1.5–4.5 秒之间最近的 H3 帧格（17n+5）。
    工作流里的帧数公式只要求至少 5 帧，没有更高的硬下限。"""
    return minimax_seconds_from_frames(minimax_action_clip_frames(seconds))


def minimax_named_seconds(choice, *, tela: bool = False) -> float:
    """对话框的 5 / 10 / 15 秒 → 合法帧格上的秒数。5 秒用 124 帧（5.17 秒），不用 4 秒那一档。
    15 秒在 tela 上是 362 帧（15.08 秒），在 ComfyUI 上夹到 277 帧（11.54 秒）。"""
    nominal = {"5s": 5.0, "10s": 10.0, "15s": 15.0833333}.get(str(choice or "").strip().lower())
    if nominal is None:
        raise ValueError(choice)
    mf = TELA_MAX_FRAMES if tela else MINIMAX_MAX_FRAMES
    frames = max(MINIMAX_MIN_FRAMES, min(int(mf), minimax_h3_frames(nominal)))
    return minimax_seconds_from_frames(frames)


def minimax_snap_seconds(seconds) -> int:
    """t200u/t178u: 任意秒数（含 Grok 的 6 / 10 / 15）→ 最近的 6 / 9 / 12：旧 7→6，10→9，15→12（t179u）。

    只留给旧三档字符串的兼容；动态长度请用 minimax_submit_seconds / minimax_frames_for_speech。
    """
    try:
        s = float(str(seconds).strip().rstrip("sS") or 10)
    except Exception:  # noqa: BLE001
        s = 10.0
    return min(MINIMAX_LENGTHS, key=lambda x: (abs(x - s), x))


def minimax_audio_video_seconds(audio_seconds, max_frames=None) -> float:
    """有音频时的视频长度：跟音频走（至少 4 秒），ceil×24 +1 再对齐 17n+5，最长 11.54 秒（277 帧；tela 传 362 帧）。
    真实音频长度，不加前后 0.5 秒。"""
    mf = int(max_frames or MINIMAX_MAX_FRAMES)
    a = float(audio_seconds or 0)
    if a <= 0 or a > mf / MINIMAX_H3_FPS:
        return mf / MINIMAX_H3_FPS
    a = max(MINIMAX_AUDIO_MIN_SECONDS, a)
    frames = minimax_frames_for_speech(
        a, min_frames=MINIMAX_AUDIO_MIN_FRAMES, max_frames=mf,
    )
    return minimax_seconds_from_frames(frames)


# t498u: 分辨率按实际帧数（17n+5）分三档，宽高都是 32 的倍数，竖屏宽高对调：
#   帧数        秒数            横屏        设置名（config / .env）
#   ≤ 192      ≤ 8.00          1344x768    MINIMAX_SIZE_6S
#   193–209    8.71（209 帧）  1312x736    MINIMAX_SIZE_XLARGE
#   210–277    9.42–11.54      1184x672    MINIMAX_SIZE_LARGE（最长 277 帧）
MINIMAX_TIER_HI_FRAMES = 192
MINIMAX_TIER_MID_FRAMES = 209
MINIMAX_SIZE_TIERS = (
    (MINIMAX_TIER_HI_FRAMES, "MINIMAX_SIZE_6S", (1344, 768)),
    (MINIMAX_TIER_MID_FRAMES, "MINIMAX_SIZE_XLARGE", (1312, 736)),
    (MINIMAX_MAX_FRAMES, "MINIMAX_SIZE_LARGE", (1184, 672)),
)
MINIMAX_6S_MAX_SECONDS = MINIMAX_TIER_HI_FRAMES / MINIMAX_H3_FPS  # 192 帧 = 8.00 秒，到这为止用 1344x768
MINIMAX_HIRES_MAX_SECONDS = MINIMAX_TIER_MID_FRAMES / MINIMAX_H3_FPS  # 209 帧 = 8.708 秒，到这为止用 1312x736


def minimax_tier_size(frames: int) -> tuple:
    """t498u: 帧数 → (长边, 短边)。超过最长 277 帧也按最长档（上游会先夹到 277）。"""
    f = int(frames)
    for hi, name, fallback in MINIMAX_SIZE_TIERS:
        if f <= hi:
            return _parse_size(getattr(config, name, f"{fallback[0]}x{fallback[1]}"), fallback)
    hi, name, fallback = MINIMAX_SIZE_TIERS[-1]
    return _parse_size(getattr(config, name, f"{fallback[0]}x{fallback[1]}"), fallback)


def minimax_size_for(orientation: str, seconds: float, has_audio: bool, audio_seconds=None, max_frames=None,
                     tela: bool = False) -> tuple:
    """返回 (宽, 高, 说明)。t498u: 按实际视频帧数挑分辨率（表见上面 MINIMAX_SIZE_TIERS）：
    ≤ 192 帧（≤ 8 秒）1344x768，≤ 209 帧（8.71 秒）1312x736，210–277 帧（9.42–11.54 秒）1184x672；竖屏对调。
    有音频时长度 = 音频（最长 11.54 秒）。
    2026-12-08f: tela=True（MiniMax tela）任何长度（任何帧数）都不降分辨率，一律用最高档 MINIMAX_SIZE_6S
    （1344x768，竖屏 768x1344）。tela=False（ComfyUI 单机）照旧分档。"""
    if has_audio:
        a = float(audio_seconds or 0)
        what = f"音频 {a:.1f} 秒" if a > 0 else "音频时长读不到"
        _mf = int(max_frames or MINIMAX_MAX_FRAMES)
        if a <= 0 or a > _mf / MINIMAX_H3_FPS:
            what += f"，按 {_mf / MINIMAX_H3_FPS:.2f} 秒"
        real = minimax_audio_video_seconds(a, max_frames=max_frames)
    else:
        what = f"{int(round(float(seconds or 0)))}秒"
        real = minimax_exact_seconds(seconds or 0)
    # 2026-12-08f: tela 任何长度都用最高档（见下面 if tela）；ComfyUI 路径不传 max_frames，行为不变
    frames = min(int(max_frames or MINIMAX_MAX_FRAMES), minimax_h3_frames(real))
    if tela:
        _hi = MINIMAX_SIZE_TIERS[0]
        long_e, short_e = _parse_size(getattr(config, _hi[1], f"{_hi[2][0]}x{_hi[2][1]}"), _hi[2])
    else:
        long_e, short_e = minimax_tier_size(frames)
    why = what + f"（{frames} 帧），{long_e}x{short_e}" + ("，tela 不降分辨率" if tela else "")
    w, h = (short_e, long_e) if str(orientation or "").lower() == "portrait" else (long_e, short_e)
    return w, h, why


def crop_to_aspect(image_path: str, width: int, height: int, out_path: str) -> str:
    """t152u: 居中裁到 width:height 的比例再缩到 width x height（不拉伸），存成 PNG。返回 out_path。"""
    with Image.open(image_path) as im:
        im = im.convert("RGB")
        w, h = im.size
        want = width / float(height)
        if w / float(h) > want:  # 太宽：裁左右
            nw = int(round(h * want))
            box = ((w - nw) // 2, 0, (w - nw) // 2 + nw, h)
        else:  # 太高：裁上下
            nh = int(round(w / want))
            box = (0, (h - nh) // 2, w, (h - nh) // 2 + nh)
        tmp_out = out_path + ".part.png"
        im.crop(box).resize((int(width), int(height)), Image.LANCZOS).save(tmp_out, "PNG")
        os.replace(tmp_out, out_path)
    return out_path


def generate_video_comfy(image_path: str, prompt: str, seconds: float, width: int, height: int,
                         negative=None, seed=None, fps=None, output_path=None, server=None,
                         timeout_s: float = 3600.0, status=None, crop: bool = True,
                         audio_path=None, last_image_path=None, workflow_path=None, ref_image_paths=None) -> str:
    """ComfyUI（MiniMax H3）图生视频：上传起始图 → POST /prompt → 轮询 /history → /view 下载 mp4。返回本地路径。
    server 默认 config.COMFYUI_VIDEO_URL；宽高要是 32 的倍数；seed 不给就随机。"""
    try:  # t244: 最重要的禁字幕行必须是第一行（发送前最后一道保障）
        from config_prompt import ensure_video_no_subtitle_first_line
        prompt = ensure_video_no_subtitle_first_line(prompt)
        from config_prompt import prepare_h3_spoken_text
        prompt = prepare_h3_spoken_text(prompt)  # t336u: 台词只在 <d> 一处 +「Exact speech:」一句
        from config_prompt import ensure_portrait_reference_rule
        prompt = ensure_portrait_reference_rule(prompt)  # t340u: 肖像只认人，不切到肖像
    except Exception as _e:  # noqa: BLE001
        print(f"[ComfyUI H3] 禁字幕第一行注入跳过：{_e}")
    prompt = _to_simplified(prompt)  # t210u: 送出前转简体
    import random
    import time
    import uuid

    def say(msg):
        print(f"[ComfyUI H3] {msg}")
        if callable(status):
            try:
                status(msg)
            except Exception:
                pass

    base = (server or getattr(config, "COMFYUI_VIDEO_URL", "") or "").rstrip("/")
    if not base:
        raise RuntimeError("没有设置 ComfyUI 地址（config.COMFYUI_VIDEO_URL）")
    if not (image_path and os.path.isfile(image_path)):
        raise FileNotFoundError(f"起始图不存在：{image_path}")
    wf_file = workflow_path or MINIMAX_H3_API_WORKFLOW
    say(f"ComfyUI {base} · 工作流 {os.path.basename(wf_file)}")
    with open(wf_file, encoding="utf-8-sig") as f:
        workflow = json.load(f)
    seed = int(seed) if seed is not None else random.randint(1, 2**31 - 1)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    is_r2v = bool(_find_nodes(workflow, "MiniMaxH3ReferenceToVideo"))
    if is_r2v:  # t216u: 先确认这台机器有 Ref2VA 权重，没有就说清楚，不提交
        check_comfy_unet_available(base, workflow)

    upload_path = image_path
    if crop:  # t152u: 居中裁到目标比例并缩小，避免拉伸、减小上传
        import tempfile

        upload_path = crop_to_aspect(image_path, width, height,
                                     os.path.join(tempfile.gettempdir(), f"h3_{stamp}_first_frame.png"))
    def upload(path, name):
        # ComfyUI 的 /upload/image 只是把文件存进 input 目录，音频也能这样传（LoadAudio 从 input 目录选）
        with open(path, "rb") as f:
            r = requests.post(f"{base}/upload/image", files={"image": (name, f)},
                              data={"type": "input", "overwrite": "true"}, timeout=300)
        r.raise_for_status()
        up = r.json()
        return (up.get("subfolder") + "/" if up.get("subfolder") else "") + up["name"]

    import tempfile

    # t155u: 有场景音频时，视频长度跟音频走（夹在 4–11.54 秒），音频按这个长度截好转 wav 再上传
    audio_local = None
    if audio_path and os.path.isfile(audio_path):
        dur = h3_audio_seconds(audio_path)
        seconds = minimax_audio_video_seconds(dur)  # 跟音频（至少 4 秒），最长 11.54 秒（277 帧，1184x672）
        if dur > MINIMAX_MAX_SECONDS:
            say(f"场景音频 {dur:.1f} 秒，超过 {MINIMAX_MAX_SECONDS:.2f} 秒，只用前 {MINIMAX_MAX_SECONDS:.2f} 秒")
        audio_local = os.path.join(tempfile.gettempdir(), f"h3_{stamp}_audio.wav")
        # apad + -t：音频不够长就补静音，正好和视频一样长（后面换音轨用 -shortest 不会截掉画面）
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", audio_path, "-af", "apad", "-t", f"{float(seconds):.3f}",
                        "-ac", "2", "-ar", "48000", audio_local], check=True)
    elif audio_path:
        say(f"场景音频不存在，按无声处理：{audio_path}")

    say(f"上传起始图 {os.path.basename(image_path)} → {base}")
    image_name = upload(upload_path, f"h3_{stamp}_{os.path.basename(image_path)}")
    last_image_name = None
    if not last_image_path and getattr(config, "MINIMAX_LOCK_LAST_FRAME", False):
        last_image_path = image_path  # t162u: 单画面时把起始图也当结束图，锁住环境 / 光线（动作可能变少）
        say("结束图用起始图（MINIMAX_LOCK_LAST_FRAME）")
    if last_image_path and os.path.isfile(last_image_path):
        last_up = last_image_path
        if crop:
            last_up = crop_to_aspect(last_image_path, width, height,
                                     os.path.join(tempfile.gettempdir(), f"h3_{stamp}_last_frame.png"))
        say(f"上传结束图 {os.path.basename(last_image_path)}")
        last_image_name = upload(last_up, f"h3_{stamp}_last_{os.path.basename(last_image_path)}")
    ref_image_names = []
    if is_r2v:
        refs = [p for p in (ref_image_paths or []) if p and os.path.isfile(p)][:R2V_MAX_REFS - 1]
        for k, rp in enumerate(refs, 2):
            say(f"上传人物肖像 <Picture {k}> {os.path.basename(rp)}")
            ref_image_names.append(upload(rp, f"h3_{stamp}_ref{k}_{os.path.basename(rp)}"))
    elif ref_image_paths:
        say("原工作流没有参考图输入，人物肖像不使用")
    audio_name = None
    if audio_local:
        say(f"上传场景音频 {os.path.basename(audio_path)}（{float(seconds):.1f} 秒，对口型）")
        audio_name = upload(audio_local, f"h3_{stamp}_audio.wav")

    try:
        from config_prompt import ensure_video_no_subtitle_first_line, with_h3_no_subtitle_negative
        prompt = ensure_video_no_subtitle_first_line(prompt)  # t321u: 禁字幕只一句、在第一行（不再三遍）
        from config_prompt import prepare_h3_spoken_text
        prompt = prepare_h3_spoken_text(prompt)  # t336u
        from config_prompt import ensure_portrait_reference_rule
        prompt = ensure_portrait_reference_rule(prompt)  # t340u: 肖像只认人，不切到肖像
        negative = with_h3_no_subtitle_negative(negative)
    except Exception as _e:  # noqa: BLE001
        print(f"[ComfyUI H3] 禁字幕句核对跳过：{_e}")
    wf = build_minimax_h3_prompt(workflow, image_name=image_name, prompt=prompt, seconds=seconds, width=width,
                                 height=height, seed=seed, fps=fps, filename_prefix=f"video/H3_{stamp}",
                                 negative=negative, last_image_name=last_image_name, audio_name=audio_name,
                                 ref_image_names=ref_image_names)
    client_id = str(uuid.uuid4())
    r = requests.post(f"{base}/prompt", json={"prompt": wf, "client_id": client_id}, timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"ComfyUI /prompt HTTP {r.status_code}: {r.text[:800]}")
    prompt_id = r.json()["prompt_id"]
    say(f"已提交 prompt_id={prompt_id}（{seconds}s → {minimax_h3_frames(seconds)} 帧，{width}x{height}，seed={seed}）")

    started = time.monotonic()
    last_say = 0.0
    entry = None
    _net_fails = 0  # 2026-12-08g: 连续连不上 10 次（机器掉线）就报连不上，双机调度换另一台
    while time.monotonic() - started < timeout_s:
        try:
            h = requests.get(f"{base}/history/{prompt_id}", timeout=30).json()
            _net_fails = 0
        except requests.RequestException as e:
            h = {}
            print(f"[ComfyUI H3] /history 读取失败：{e}")
            if isinstance(e, (requests.ConnectionError, requests.Timeout)):
                _net_fails += 1
                if _net_fails >= 10:
                    raise requests.ConnectionError(f"ComfyUI {base} 连续 {_net_fails} 次连不上（任务 {prompt_id}）") from e
        entry = h.get(prompt_id)
        if entry and (entry.get("status") or {}).get("completed") is not None:
            st = entry.get("status") or {}
            if st.get("status_str") == "error":
                err = next((m[1] for m in st.get("messages", []) if m and m[0] == "execution_error"), {})
                raise RuntimeError(f"ComfyUI 运行出错（{err.get('node_type')}）：{str(err.get('exception_message'))[:500]}")
            if entry.get("outputs"):
                break
        elapsed = time.monotonic() - started
        if elapsed - last_say >= 30:
            say(f"生成中 … {int(elapsed)} 秒")
            last_say = elapsed
        time.sleep(3.0)
    else:
        raise RuntimeError(f"等了 {int(timeout_s)} 秒，ComfyUI 还没生成完（prompt_id={prompt_id}）")

    files = []
    for out in (entry.get("outputs") or {}).values():
        for key in ("images", "videos", "gifs"):
            files += [x for x in out.get(key) or [] if str(x.get("filename", "")).lower().endswith((".mp4", ".webm", ".mov", ".mkv"))]
    if not files:
        raise RuntimeError(f"ComfyUI 完成了但没有视频输出：{json.dumps(entry.get('outputs'), ensure_ascii=False)[:300]}")
    v = files[0]
    if not output_path:
        output_path = os.path.join(os.path.dirname(os.path.abspath(image_path)), v["filename"])
    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
    say(f"下载 {v['filename']} → {output_path}")
    _download_comfy_view(base, v, say=say, dest=output_path)
    try:  # t156u: 旁边记一份 prompt_id / 提示词 / 送进去的图（顺序 = Picture 1, 2, …）
        with open(output_path + ".h3.json", "w", encoding="utf-8") as f:
            json.dump({"prompt_id": prompt_id, "seed": seed, "seconds": seconds,
                       "images": [image_name] + list(ref_image_names or []), "prompt": prompt},
                      f, ensure_ascii=False, indent=1)
    except Exception as e:  # noqa: BLE001
        print(f"[ComfyUI H3] prompt_id 记录没写成：{e}")
    if audio_local:
        # t155u: 保险起见把原始场景音频（同样截好的）换进 mp4，画面不重编码；失败就保留 ComfyUI 的输出
        muxed = output_path + ".mux.mp4"
        try:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", output_path, "-i", audio_local, "-map", "0:v:0",
                            "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", muxed],
                           check=True)
            os.replace(muxed, output_path)
        except Exception as e:  # noqa: BLE001
            print(f"[ComfyUI H3] 换原始音轨失败，保留 ComfyUI 的音轨：{e}")
    return output_path


def h3_audio_seconds(path: str) -> float:
    """t155u: ffprobe 读音频时长（秒），读不到返回 0。"""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                              "default=noprint_wrappers=1:nokey=1", path], capture_output=True, text=True, timeout=60)
        return float((out.stdout or "").strip() or 0)
    except Exception:  # noqa: BLE001
        return 0.0


# ---------------------------------------------------------------------------
# t216u: MiniMax H3 参考图工作流（R2V，Ref2VA 权重）
R2V_MAX_REFS = 9  # MiniMaxH3ReferenceToVideo 的 ref_images 最多 9 张（场景图 + 8 张肖像）
# t395u: 原工作流（i2v）和完整参考图工作流（r2v，MiniMax_H3_R2V_5070.json）太慢，不再提供；只剩下面两个
# t228u: FastH3 OmniRef（FastVideo 8 步蒸馏的 Ref2VA，euler / simple，SigmaShift 12/3），参考图接法和 R2V 一样
MINIMAX_H3_FAST8_WORKFLOW = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                         "workflow", "MiniMax_H3_FastH3_8step_5070.json")
# Pika H3 Flex Ref2VA LoRA:6 步 lcm + ManualSigmas(基于 R2V 工作流)
MINIMAX_H3_PIKA6_WORKFLOW = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                         "workflow", "MiniMax_H3_R2V_Pika6_5070.json")
MINIMAX_MODEL_SOURCE_HINT = {  # 缺模型时提示：从 5070Ti（.36）这个位置拷
    "fasth3_omniref_qad_nvfp4_comfy.safetensors":
        r"D:\ComfyUI-Easy-Install\ComfyUI-Easy-Install\ComfyUI\models\diffusion_models\fasth3_omniref_qad_nvfp4_comfy.safetensors",
    "MiniMax-H3_Ref2VA-NVFP4.safetensors":
        r"D:\ComfyUI-Easy-Install\ComfyUI-Easy-Install\ComfyUI\models\diffusion_models\MiniMax-H3_Ref2VA-NVFP4.safetensors",
}


# t395u: 生场视频窗口里的 MiniMax 工作流（第一个 = 默认）。旧项目记的 i2v / r2v / 没记过 → r2v_fast8。
MINIMAX_H3_WORKFLOW_OPTIONS = (("r2v_fast8", "参考图·8步快速（FastH3）"), ("r2v_pika6", "参考图·Pika 6步"))
MINIMAX_H3_WORKFLOW_DEFAULT = MINIMAX_H3_WORKFLOW_OPTIONS[0][0]


def normalize_h3_workflow(choice) -> str:
    """t395u: 记下的 h3_workflow → r2v_fast8 / r2v_pika6；别的（旧的 i2v / r2v、空）= 默认 8 步快速。"""
    v = str(choice or "").strip()
    return v if v in dict(MINIMAX_H3_WORKFLOW_OPTIONS) else MINIMAX_H3_WORKFLOW_DEFAULT


def minimax_workflow_for(choice: str) -> str:
    """t228u/t395u: h3_workflow 选项 → 工作流文件；旧值 / 没选 = 8 步快速（FastH3）。"""
    return {"r2v_fast8": MINIMAX_H3_FAST8_WORKFLOW,
            "r2v_pika6": MINIMAX_H3_PIKA6_WORKFLOW}[normalize_h3_workflow(choice)]


def _build_minimax_h3_r2v(wf, *, image_name, prompt, seconds, width, height, seed, fps, filename_prefix,
                          last_image_name, audio_name, ref_image_names):
    r2v = _one_node(wf, "MiniMaxH3ReferenceToVideo")
    vae = wf[r2v]["inputs"].get("vae") or wf[_one_node(wf, "VAEDecode")]["inputs"]["vae"]
    wf[r2v]["inputs"].update({"prompt": (prompt or "").strip(), "width": int(width), "height": int(height)})
    for k in [k for k in wf[r2v]["inputs"] if k.startswith("ref_images.")]:
        wf[r2v]["inputs"].pop(k)
    nid = [max(int(k) for k in wf if str(k).isdigit())]

    def new(node):
        nid[0] += 1
        wf[str(nid[0])] = node
        return str(nid[0])

    names = [image_name]
    titles = ["scene (first frame) <Picture 1>"]
    if last_image_name:
        names.append(last_image_name)
        titles.append("closing frame <Picture 2>")
    for i, nm in enumerate(ref_image_names or [], 1):
        names.append(nm)
        titles.append(f"portrait <Picture {len(names)}>")
    if len(names) > R2V_MAX_REFS:
        print(f"[ComfyUI H3] 参考图 {len(names)} 张，只用前 {R2V_MAX_REFS} 张")
        names = names[:R2V_MAX_REFS]
        titles = titles[:R2V_MAX_REFS]
    first_id = None
    last_id = None
    for i, nm in enumerate(names):
        lid = new({"class_type": "LoadImage", "inputs": {"image": nm},
                   "_meta": {"title": titles[i]}})
        if i == 0:
            first_id = lid
        elif last_image_name and i == 1:
            last_id = lid
        wf[r2v]["inputs"][f"ref_images.ref_image_{i}"] = [lid, 0]
    # 场景图钉在第 0 帧（MiniMaxH3AddGuide 只改 positive，latent 照旧）
    pos = new({"class_type": "MiniMaxH3AddGuide",
               "inputs": {"positive": [r2v, 0], "latent": [r2v, 1], "frame_idx": 0, "vae": vae,
                          "image": [first_id, 0]}, "_meta": {"title": "anchor first frame"}})
    if last_id:
        pos = new({"class_type": "MiniMaxH3AddGuide",
                   "inputs": {"positive": [pos, 0], "latent": [r2v, 1], "frame_idx": -1, "vae": vae,
                              "image": [last_id, 0]}, "_meta": {"title": "anchor last frame"}})
    guider = _one_node(wf, "BasicGuider")
    # t221u: 工作流里有 purge_before_sampling 节点时，条件先经过它（文字编码器 / VAE 编码完、采样前清显存）
    purge = next((k for k, v in wf.items() if isinstance(v, dict) and (v.get("_meta") or {}).get("title") == "purge_before_sampling"), None)
    if purge:
        wf[purge]["inputs"]["anything"] = [pos, 0]
        pos = purge
    wf[guider]["inputs"]["conditioning"] = [pos, 0]
    if audio_name:  # 和原工作流一样：PixaromaH3AudioSync 插在模型 / latent 和采样之间
        audio_vae = wf[_one_node(wf, "VAEDecodeAudio")]["inputs"]["vae"]
        sampler = _one_node(wf, "SamplerCustomAdvanced")
        la_id = new({"class_type": "LoadAudio", "inputs": {"audio": audio_name}, "_meta": {"title": "scene_audio"}})
        sync_id = new({"class_type": "PixaromaH3AudioSync",
                       "inputs": {"model": wf[guider]["inputs"]["model"], "latent": [r2v, 1],
                                  "audio_vae": audio_vae, "track": [la_id, 0]}, "_meta": {"title": "lip sync"}})
        wf[guider]["inputs"]["model"] = [sync_id, 0]
        wf[sampler]["inputs"]["latent_image"] = [sync_id, 1]
        wf[_one_node(wf, "CreateVideo")]["inputs"]["audio"] = [sync_id, 2]
    wf[_one_node(wf, "PrimitiveFloat")]["inputs"]["value"] = float(seconds)
    wf[_one_node(wf, "RandomNoise")]["inputs"]["noise_seed"] = int(seed)
    if fps:
        wf[_one_node(wf, "CreateVideo")]["inputs"]["fps"] = float(fps)
    wf[_one_node(wf, "SaveVideo")]["inputs"]["filename_prefix"] = filename_prefix
    return wf


def workflow_unet_names(workflow) -> list:
    return [str(v["inputs"].get("unet_name")) for v in workflow.values()
            if isinstance(v, dict) and v.get("class_type") == "UNETLoader" and v.get("inputs", {}).get("unet_name")]


def check_comfy_unet_available(base: str, workflow, get=None) -> None:
    """t216u: GET /object_info/UNETLoader（只读），工作流要的模型这台没有就抛出清楚的错误。"""
    get = get or (lambda url: requests.get(url, timeout=30).json())
    try:
        info = get(f"{base}/object_info/UNETLoader")
        spec = info["UNETLoader"]["input"]["required"]["unet_name"]
        opts = spec[0] if isinstance(spec[0], list) else (spec[1] or {}).get("options", [])
    except Exception as e:  # noqa: BLE001
        print(f"[ComfyUI H3] 读不到 {base} 的模型列表，照常提交：{e}")
        return
    missing = [n for n in workflow_unet_names(workflow) if n not in opts]
    if missing:
        src = "；".join(f"{n}（5070Ti 上在 {MINIMAX_MODEL_SOURCE_HINT[n]}）" for n in missing if n in MINIMAX_MODEL_SOURCE_HINT)
        raise RuntimeError(
            f"这台 ComfyUI（{base}）没有这个工作流要的模型：{', '.join(missing)}。\n"
            "请把这个文件拷到这台服务器的 ComfyUI\\models\\diffusion_models\\ 文件夹（拷完在 ComfyUI 里刷新或重启）"
            + (f"。来源：{src}" if src else "")
            + "；或者在生场视频窗口换另一个 MiniMax 工作流（8步快速 / Pika 6步）/ 另一台机器。")

# ---------------------------------------------------------------------------
# t229u / t231u: MOSS 图片编辑（ComfyUI · workflow/moss_edit_3ref_api.json）
# ---------------------------------------------------------------------------
# API 工作流：LoadImage base（→ ImageScale 1.0MP）+ 可选 ref1..3（→ 0.3MP）
# → TextEncodeMOSSImageEdit（正面 / 负面；images 槽位可增减，最少 1 张）→ KSampler → SaveImage
# t231u: 没有参考图时只接底图一张——以前用底图垫满 4 路，封面提取会把同一张多格图喂 4 次，
# 模型容易画出嵌套/堆叠分镜。节点 images 是 growable（min1 max10），可以只留 image_0。
MOSS_EDIT_API_WORKFLOW = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "workflow", "moss_edit_3ref_api.json",
)
MOSS_EDIT_MAX_REFS = 3  # 最多再加 3 张参考（人物肖像等）；不够就不要垫底图
MOSS_EXTRACT_NEGATIVE = (
    "nsfw, worst quality, bad anatomy, watermark, jpeg artifact, "
    "multi-panel, collage, comic strip, storyboard, nested panels, stacked panels, "
    "grid layout, picture-in-picture, infographic layout, smaller frames inside the image"
)


def _moss_image_load_ids(workflow: Dict[str, Any]) -> list:
    """按正面 TextEncodeMOSSImageEdit 的 images.image_0.. 追到 LoadImage 节点 id。"""
    ks = _one_node(workflow, "KSampler")
    pos_id = str(workflow[ks]["inputs"]["positive"][0])
    enc = workflow[pos_id]["inputs"]
    out = []
    for i in range(1 + MOSS_EDIT_MAX_REFS):
        key = f"images.image_{i}"
        if key not in enc:
            if i == 0:
                raise ValueError(f"MOSS 工作流正面编码器没有 {key}")
            break
        scale_id = str(enc[key][0])
        load_id = str(workflow[scale_id]["inputs"]["image"][0])
        if workflow.get(load_id, {}).get("class_type") != "LoadImage":
            raise ValueError(f"MOSS 工作流 images.image_{i} 不是 LoadImage（{load_id}）")
        out.append(load_id)
    return out


def _moss_scale_ids_for_loads(workflow: Dict[str, Any], load_ids: list) -> list:
    """每个 LoadImage 对应的 ImageScaleToTotalPixels 节点 id（与 load_ids 对齐）。"""
    ks = _one_node(workflow, "KSampler")
    pos_id = str(workflow[ks]["inputs"]["positive"][0])
    enc = workflow[pos_id]["inputs"]
    out = []
    for i, _lid in enumerate(load_ids):
        key = f"images.image_{i}"
        out.append(str(enc[key][0]))
    return out


def _parse_extract_step_prompt(text: str):
    """Grok 向「extract step N」提示 → dict(step, caption, keep_style, visual_style, fyi, size)；不是返回 None。"""
    import re
    import config_prompt as cp

    m = re.search(r"extract\s+step\s+(\d+)", text or "", flags=re.I)
    if not m:
        return None
    k = max(1, int(m.group(1)))
    caption = "keep"
    for key, tmpl in cp._STEP_CAPTION_LINES.items():
        if tmpl.format(k=k) in text:
            caption = key
            break
    vs = ""
    mv = re.search(r"^\*\* Visual_Style:\s*(.+?)\. Redraw", text, flags=re.M)
    if mv:
        vs = mv.group(1).strip()
    mf = re.search(r"^Note:\s*(.+)$", text, flags=re.M)
    return {"step": k, "caption": caption, "keep_style": not vs, "visual_style": vs,
            "fyi": mf.group(1).strip() if mf else "", "size": _moss_latent_size_from_prompt(text) or ()}


def _adapt_extract_step(prompt: str, base_image: str = "", backend: str = "moss", crop: bool = False):
    """t356u: 「extract step N」→ ComfyUI 专用提示（config_prompt.build_comfy_cover_step_prompt）。

    看底图的分格布局（utility.cover_panels）：左右并排就说「从左数第 N 格」，上下叠放说「从上数」，
    看不出来说「按阅读顺序」。``crop`` 且布局确定 → 第 N 格裁出来当底图。
    返回 (prompt, negative, base_image_to_use)；不是 extract-step 返回 (原文, None, base_image)。
    """
    import config_prompt as cp

    text = (prompt or "").strip()
    info = _parse_extract_step_prompt(text)
    if not info:
        return text, None, base_image
    lay = {"layout": "", "count": 0, "image": base_image, "cropped": False}
    if base_image and os.path.isfile(base_image):
        from utility.cover_panels import prepare_cover_step_input

        lay = prepare_cover_step_input(base_image, info["step"], crop=crop)
    pos, neg = cp.build_comfy_cover_step_prompt(
        info["step"], backend=backend, layout=lay["layout"], count=lay["count"], cropped=lay["cropped"],
        caption=info["caption"], keep_style=info["keep_style"], visual_style=info["visual_style"],
        fyi=info["fyi"], size=info["size"],
    )
    return pos, neg, lay["image"]


def adapt_prompt_for_moss_edit(prompt: str, base_image: str = "") -> tuple:
    """把 Grok 向的图片提示改成 MOSS-Image-Edit 口吻（后备：调用方没给 ComfyUI 专用提示时用）。
    返回 (prompt, negative_or_None)。

    封面「extract step N」：换成 ComfyUI 专用的提取提示 + 反向提示；``base_image`` 给了就按它的分格布局说位置
    （t356u：以前一律说「从上数」，左右并排的封面就数错了）。其他提示原样返回（negative=None → 工作流默认负面）。
    """
    pos, neg, _img = _adapt_extract_step(prompt, base_image, "moss", crop=False)
    return pos, neg


def _moss_latent_size_from_prompt(prompt: str):
    """从 OUTPUT FORMAT / 输出比例 行读 9:16 或 16:9 → 约 1MP、16 倍数的宽高；读不到返回 None。"""
    t = prompt or ""
    if "9:16" in t:
        return 768, 1360
    if "16:9" in t:
        return 1360, 768
    return None


def build_moss_edit_prompt(workflow: Dict[str, Any], *, base_name: str, ref_names: list,
                           prompt: str, seed: int,
                           filename_prefix: str = "moss_edit_3ref",
                           negative=None, width=None, height=None, init_denoise=None) -> Dict[str, Any]:
    """把 API 格式 MOSS 编辑工作流复制一份并填入参数（纯函数，可离线测）。

    base_name / ref_names：/upload/image 返回的文件名。只用「底图 + 真实参考图」，
    不再用底图垫满空槽；多余的 images.image_N 与对应 LoadImage/Scale 节点会删掉。
    prompt → 正面 TextEncodeMOSSImageEdit；negative 不给则保留工作流原负面词。
    width/height 若给，则 EmptyFlux2LatentImage 用固定尺寸（不再跟底图像素走）。
    t377u: ``init_denoise``（只给提高分辨率 / 忠实修复用）→ 采样从底图的 VAEEncode 开始，denoise=这个值。
    """
    import copy

    wf = copy.deepcopy(workflow)
    load_ids = _moss_image_load_ids(wf)
    scale_ids = _moss_scale_ids_for_loads(wf, load_ids)
    refs = [n for n in list(ref_names or []) if n][:MOSS_EDIT_MAX_REFS]
    names = [base_name] + refs  # t231u: 不垫底图
    n_use = len(names)
    for i, name in enumerate(names):
        wf[load_ids[i]]["inputs"]["image"] = name

    # 丢掉未用的 image 槽，并删掉对应 LoadImage / Scale，避免 Comfy 仍去跑它们
    for enc_id in _find_nodes(wf, "TextEncodeMOSSImageEdit"):
        inp = wf[enc_id]["inputs"]
        for i in range(n_use, len(load_ids)):
            inp.pop(f"images.image_{i}", None)
    for i in range(n_use, len(load_ids)):
        wf.pop(load_ids[i], None)
        wf.pop(scale_ids[i], None)

    ks = _one_node(wf, "KSampler")
    pos_id = str(wf[ks]["inputs"]["positive"][0])
    neg_id = str(wf[ks]["inputs"]["negative"][0])
    wf[pos_id]["inputs"]["prompt"] = (prompt or "").strip()
    if negative is not None:
        wf[neg_id]["inputs"]["prompt"] = (negative or "").strip()
    wf[ks]["inputs"]["seed"] = int(seed)
    if width and height:
        w, h = int(width), int(height)
        if w % 16 or h % 16:
            raise ValueError(f"MOSS 宽高必须是 16 的倍数（给的是 {w}x{h}）")
        latent_id = _one_node(wf, "EmptyFlux2LatentImage")
        wf[latent_id]["inputs"]["width"] = w
        wf[latent_id]["inputs"]["height"] = h
        if init_denoise is not None:  # t377u
            vae_ref = wf[pos_id]["inputs"].get("vae") or [_one_node(wf, "VAELoader"), 0]
            _init_latent_from_base(wf, ks, load_id=load_ids[0], vae_ref=vae_ref, width=w, height=h,
                                   denoise=init_denoise, tag="moss")
    elif init_denoise is not None:
        raise ValueError("MOSS init_denoise 需要固定画布宽高")
    save_ids = _find_nodes(wf, "SaveImage")
    if save_ids:
        wf[save_ids[0]]["inputs"]["filename_prefix"] = filename_prefix
    return wf


def _init_latent_from_base(wf: Dict[str, Any], ks: str, *, load_id: str, vae_ref, width: int, height: int,
                           denoise: float, tag: str) -> None:
    """t377u: 提高分辨率 / 忠实修复专用：采样不从空画布开始，而从「底图 Lanczos 缩到画布 → VAEEncode」开始，
    KSampler.denoise 设成 ``denoise``（<1，只重画细节，颜色 / 构图 / 画风强度都跟着原图走）。其他编辑模式不调用。"""
    d = float(denoise)
    if not 0.0 < d <= 1.0:
        raise ValueError(f"init denoise 必须在 (0, 1]（给的是 {denoise}）")
    scale_id, enc_id = f"{tag}_init_scale", f"{tag}_init_encode"
    wf[scale_id] = {"class_type": "ImageScale",
                    "inputs": {"image": [str(load_id), 0], "upscale_method": "lanczos",
                               "width": int(width), "height": int(height), "crop": "center"},
                    "_meta": {"title": f"{tag}_init_base_to_canvas"}}
    wf[enc_id] = {"class_type": "VAEEncode", "inputs": {"pixels": [scale_id, 0], "vae": list(vae_ref)},
                  "_meta": {"title": f"{tag}_init_latent"}}
    old = wf[ks]["inputs"].get("latent_image")
    wf[ks]["inputs"]["latent_image"] = [enc_id, 0]
    wf[ks]["inputs"]["denoise"] = round(d, 3)
    # 原来的空画布 / 尺寸节点没人用了就删掉（画布宽高已被改成数字时 GetImageSize 也成了孤点）
    drop = [str(old[0])] if isinstance(old, list) and old else []
    drop += [k for k, n in wf.items() if n.get("class_type") == "GetImageSize"]
    while drop:
        nid = drop.pop()
        if nid not in wf or nid in (scale_id, enc_id, str(load_id)):
            continue
        used = any(isinstance(v, list) and v and str(v[0]) == nid
                   for k2, n2 in wf.items() if k2 != nid for v in n2.get("inputs", {}).values())
        if used:
            continue
        ups = [str(v[0]) for v in wf[nid].get("inputs", {}).values() if isinstance(v, list) and v]
        cls = wf[nid].get("class_type", "")
        if cls in ("EmptyFlux2LatentImage", "EmptySD3LatentImage", "EmptyLatentImage", "GetImageSize", "VAEEncode"):
            wf.pop(nid, None)
            drop += ups


_COMFY_SERVER_LOCKS = {}
_COMFY_SERVER_LOCKS_GUARD = threading.Lock()
_VIEW_TRIES = 4
_VIEW_TIMEOUT = (30, 300)  # 连接 30 秒，读文件 300 秒。4MB 的图够用；断了再取，不靠一次死等。


def _comfy_server_lock(base: str) -> threading.RLock:
    """同一台 ComfyUI：上一张结果还在往回传时，不再提交下一张。"""
    key = str(base or "").rstrip("/")
    with _COMFY_SERVER_LOCKS_GUARD:
        lock = _COMFY_SERVER_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _COMFY_SERVER_LOCKS[key] = lock
        return lock


def _download_comfy_view(base: str, item: dict, *, say=None, dest: str = "") -> bytes:
    """结果已经在 ComfyUI 上写好了。往回传时 Windows 可能把连接掐掉，隔几秒再取，不重新跑。

    dest 给了就写到那个文件（先写 .part，齐了再换上）。没给就返回字节。"""
    import time

    params = {
        "filename": item.get("filename") or "",
        "subfolder": item.get("subfolder") or "",
        "type": item.get("type") or "output",
    }
    name = params["filename"] or "结果"
    last = None
    for attempt in range(1, _VIEW_TRIES + 1):
        part = (dest + ".part") if dest else ""
        try:
            if attempt > 1 and callable(say):
                say(f"下载中断，第 {attempt} 次再取 {name}")
            with requests.get(
                f"{str(base).rstrip('/')}/view", params=params, stream=True, timeout=_VIEW_TIMEOUT,
            ) as resp:
                resp.raise_for_status()
                if dest:
                    os.makedirs(os.path.dirname(os.path.abspath(dest)) or ".", exist_ok=True)
                    with open(part, "wb") as out:
                        for chunk in resp.iter_content(1 << 20):
                            if chunk:
                                out.write(chunk)
                    if os.path.getsize(part) <= 0:
                        raise RuntimeError("下载到的文件是空的")
                    os.replace(part, dest)
                    return b""
                chunks = [chunk for chunk in resp.iter_content(1 << 20) if chunk]
            data = b"".join(chunks)
            if not data:
                raise RuntimeError("下载到的文件是空的")
            return data
        except (requests.RequestException, OSError, RuntimeError) as exc:
            last = exc
            if part and os.path.isfile(part):
                try:
                    os.remove(part)
                except OSError:
                    pass
            print(f"[ComfyUI] 下载 {name} 第 {attempt}/{_VIEW_TRIES} 次没成功：{exc}")
            if attempt < _VIEW_TRIES:
                time.sleep(5 * attempt)
    raise RuntimeError(
        f"图已经在 ComfyUI 上生成好了，传回这台机器时连接断了（{last}）。已重试 {_VIEW_TRIES} 次，没有重新跑。"
    )


def generate_image_moss_edit(prompt: str, images, *, server=None, seed=None,
                             workflow_path=None, timeout_s: float = 1800.0,
                             status=None, negative=None, adapt: bool = True, width=None, height=None,
                             init_denoise=None):
    """ComfyUI 跑 MOSS 图片编辑。images[0]=底图，images[1:]=参考图（最多 3，可无）。

    返回 PIL.Image。server 默认 config.COMFYUI_MOSS_URL（192.168.1.x:8188，asus2060）。
    t231u: 送出前把「extract step」类提示改成 MOSS 口吻；无参考时只传 1 张底图。
    t356u: ``adapt=False`` = 调用方已经给了 ComfyUI 专用提示（config_prompt.build_comfy_*），原样送出；
    ``width``/``height`` 给了就用它当输出画布，否则从提示里的 16:9 / 9:16 读。
    """
    prompt = _to_simplified(prompt)  # t210u: 送出前转简体
    images = list(images or [])
    if adapt:
        size_hint = _moss_latent_size_from_prompt(prompt)
        adapted, adapt_neg, new_base = _adapt_extract_step(prompt, images[0] if images else "", "moss", crop=True)
        if new_base and images:
            images[0] = new_base
        prompt = adapted if adapt_neg else prompt
        if negative is None and adapt_neg:
            negative = adapt_neg
        if not (width and height) and size_hint:
            width, height = size_hint
    import io
    import random
    import time
    import uuid

    def say(msg):
        print(f"[ComfyUI MOSS] {msg}")
        if callable(status):
            try:
                status(msg)
            except Exception:
                pass

    paths = [p for p in list(images or []) if p and os.path.isfile(p)]
    if not paths:
        raise FileNotFoundError("MOSS 编辑需要至少一张底图")
    base = (server or getattr(config, "COMFYUI_MOSS_URL", "") or "").rstrip("/")
    if not base:
        raise RuntimeError("没有设置 ComfyUI 地址（config.COMFYUI_MOSS_URL）")
    wf_file = workflow_path or MOSS_EDIT_API_WORKFLOW
    if not os.path.isfile(wf_file):
        raise FileNotFoundError(f"MOSS 工作流不存在：{wf_file}")
    say(f"ComfyUI {base} · 工作流 {os.path.basename(wf_file)}")
    with open(wf_file, encoding="utf-8-sig") as f:
        workflow = json.load(f)
    seed = int(seed) if seed is not None else random.randint(1, 2**31 - 1)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    size = (int(width), int(height)) if (width and height) else _moss_latent_size_from_prompt(prompt)

    def upload(path, name):
        with open(path, "rb") as f:
            r = requests.post(
                f"{base}/upload/image",
                files={"image": (name, f)},
                data={"type": "input", "overwrite": "true"},
                timeout=300,
            )
        r.raise_for_status()
        up = r.json()
        return (up.get("subfolder") + "/" if up.get("subfolder") else "") + up["name"]

    say(f"上传底图 {os.path.basename(paths[0])}")
    base_name = upload(paths[0], f"moss_{stamp}_base_{os.path.basename(paths[0])}")
    ref_names = []
    for i, rp in enumerate(paths[1:1 + MOSS_EDIT_MAX_REFS], 1):
        say(f"上传参考图 {i} {os.path.basename(rp)}")
        ref_names.append(upload(rp, f"moss_{stamp}_ref{i}_{os.path.basename(rp)}"))
    if len(paths) - 1 > MOSS_EDIT_MAX_REFS:
        say(f"参考图超过 {MOSS_EDIT_MAX_REFS} 张，只用前 {MOSS_EDIT_MAX_REFS} 张")
    say(f"图像槽位：底图 + {len(ref_names)} 张参考（不垫空槽）")
    if size:
        say(f"输出画布固定 {size[0]}x{size[1]}（按提示词比例）")

    wf = build_moss_edit_prompt(
        workflow, base_name=base_name, ref_names=ref_names, prompt=prompt, seed=seed,
        filename_prefix=f"moss_edit_3ref_{stamp}", negative=negative,
        width=(size[0] if size else None), height=(size[1] if size else None),
        init_denoise=init_denoise,
    )
    if init_denoise is not None:
        say(f"忠实修复：从底图开始采样，denoise={float(init_denoise):.2f}")
    # 日志：实际进正面编码器的图槽
    ks = _one_node(wf, "KSampler")
    pos_id = str(wf[ks]["inputs"]["positive"][0])
    slot_keys = sorted(k for k in wf[pos_id]["inputs"] if k.startswith("images.image_"))
    say(f"正面提示词 {len(prompt)} 字；image slots={slot_keys}")
    print("[ComfyUI MOSS] positive prompt:\n" + prompt[:1200])

    lock = _comfy_server_lock(base)
    lock.acquire()
    try:
        client_id = str(uuid.uuid4())
        r = requests.post(f"{base}/prompt", json={"prompt": wf, "client_id": client_id}, timeout=60)
        if r.status_code != 200:
            raise RuntimeError(f"ComfyUI /prompt HTTP {r.status_code}: {r.text[:800]}")
        prompt_id = r.json()["prompt_id"]
        say(f"已提交 prompt_id={prompt_id}（seed={seed}，底图 + {len(ref_names)} 参考）")

        started = time.monotonic()
        last_say = 0.0
        entry = None
        while time.monotonic() - started < timeout_s:
            try:
                h = requests.get(f"{base}/history/{prompt_id}", timeout=30).json()
            except requests.RequestException as e:
                h = {}
                print(f"[ComfyUI MOSS] /history 读取失败：{e}")
            entry = h.get(prompt_id)
            if entry and (entry.get("status") or {}).get("completed") is not None:
                st = entry.get("status") or {}
                if st.get("status_str") == "error":
                    err = next((m[1] for m in st.get("messages", []) if m and m[0] == "execution_error"), {})
                    raise RuntimeError(
                        f"ComfyUI 运行出错（{err.get('node_type')}）：{str(err.get('exception_message'))[:500]}"
                    )
                if entry.get("outputs"):
                    break
            elapsed = time.monotonic() - started
            if elapsed - last_say >= 15:
                say(f"生成中 … {int(elapsed)} 秒")
                last_say = elapsed
            time.sleep(2.0)
        else:
            raise RuntimeError(f"等了 {int(timeout_s)} 秒，ComfyUI 还没生成完（prompt_id={prompt_id}）")

        imgs = []
        for out in (entry.get("outputs") or {}).values():
            imgs += [x for x in (out.get("images") or []) if x.get("filename")]
        if not imgs:
            raise RuntimeError(f"ComfyUI 完成了但没有图片输出：{json.dumps(entry.get('outputs'), ensure_ascii=False)[:300]}")
        v = imgs[0]
        say(f"下载 {v['filename']}")
        data = _download_comfy_view(base, v, say=say)
        return Image.open(io.BytesIO(data)).convert("RGB")
    finally:
        lock.release()


# ---------------------------------------------------------------------------
# t234u: Qwen(QN) 图片编辑（ComfyUI）
# 2026-12-08: 换成 Qwen-Image-Edit-2511（workflow/qwen2511_edit_3ref_api.json，8 步 Lightning LoRA）。
#   旧的 2509 工作流 qwen_edit_3ref_api.json 留着不删，但 ASUS2060 上 2509 模型已删，不再使用。
# ---------------------------------------------------------------------------
# 默认 config.COMFYUI_QN_URL（192.168.1.30:8188 = ASUS2060）。
# API 工作流：LoadImage base(8) → ImageScaleToTotalPixels 1MP(117，保持比例：1920x1080 → 1360x768，
#   不再用 FluxKontextImageScale 的 1392x752)
#   → TextEncodeQwenImageEditPlus 正面(39)/负面(36)：image1=缩放底图，image2/3=可选参考
#   → FluxKontextMultiReferenceLatentMethod(41/42，2511 要的 index_timestep_zero)
#   → VAEEncode(88) → KSampler(37，8 步 / CFG 1) → VAEDecode(38) → SaveImage(9)
# image2/image3 为 optional：无参考时删掉槽位与 LoadImage，绝不拿底图垫参考（同 t231 教训）。
_WORKFLOW_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "workflow")
QN_EDIT_API_WORKFLOW = os.path.join(_WORKFLOW_DIR, "qwen2511_edit_3ref_api.json")
QN_EDIT_2509_API_WORKFLOW = os.path.join(_WORKFLOW_DIR, "qwen_edit_3ref_api.json")  # 旧，不再使用
# 2026-12-08: SeedVR2 7B 增强 / 修复（原来的 MOSS 选项改成它），以及「先 Qwen 2511 改图，再 SeedVR2 增强修复」
SEEDVR2_API_WORKFLOW = os.path.join(_WORKFLOW_DIR, "seedvr2_enhance_api.json")
QN_SEEDVR2_API_WORKFLOW = os.path.join(_WORKFLOW_DIR, "qwen2511_seedvr2_edit_api.json")
SEEDVR2_LONG_SIDE = 1920  # SeedVR2 输出长边（按原图比例；16:9 / 9:16 正好 1920x1080 / 1080x1920）
QN_EDIT_MAX_REFS = 2  # 工作流只有 image2 / image3 两个参考槽


def _qwen_encoder_id(workflow: Dict[str, Any], ks: str, key: str = "positive") -> str:
    """KSampler 的 positive / negative → TextEncodeQwenImageEditPlus 节点 id。
    2511 工作流中间隔着 FluxKontextMultiReferenceLatentMethod（只有 conditioning 一路），顺着追过去。"""
    nid = str(workflow[ks]["inputs"][key][0])
    seen = set()
    while nid and nid not in seen:
        seen.add(nid)
        node = workflow.get(nid) or {}
        if node.get("class_type") == "TextEncodeQwenImageEditPlus":
            return nid
        cond = (node.get("inputs") or {}).get("conditioning")
        if isinstance(cond, (list, tuple)) and cond:
            nid = str(cond[0])
            continue
        break
    return str(workflow[ks]["inputs"][key][0])


def _qwen_follow_to_loadimage(workflow: Dict[str, Any], start_id) -> str:
    """从编码器的 imageN 链路追到 LoadImage 节点 id。"""
    nid = str(start_id)
    seen = set()
    while nid and nid not in seen:
        seen.add(nid)
        node = workflow.get(nid) or {}
        if node.get("class_type") == "LoadImage":
            return nid
        img = (node.get("inputs") or {}).get("image")
        if isinstance(img, (list, tuple)) and img:
            nid = str(img[0])
            continue
        break
    raise ValueError(f"QN 工作流无法从节点 {start_id} 追到 LoadImage")


def _qwen_slot_load_ids(workflow: Dict[str, Any]) -> dict:
    """返回 {"image1": load_id, "image2": load_id|None, "image3": load_id|None}（按正面编码器）。"""
    ks = _one_node(workflow, "KSampler")
    pos_id = _qwen_encoder_id(workflow, ks, "positive")
    enc = workflow[pos_id]["inputs"]
    if "image1" not in enc:
        raise ValueError("QN 工作流正面编码器没有 image1（底图）")
    out = {"image1": _qwen_follow_to_loadimage(workflow, enc["image1"][0])}
    for key in ("image2", "image3"):
        if key in enc and isinstance(enc[key], (list, tuple)) and enc[key]:
            out[key] = _qwen_follow_to_loadimage(workflow, enc[key][0])
        else:
            out[key] = None
    return out


def adapt_prompt_for_qwen_edit(prompt: str, base_image: str = "") -> tuple:
    """封面 extract-step：同 MOSS 的后备改写，但图片叫 Picture 1（Qwen 的叫法）。"""
    pos, neg, _img = _adapt_extract_step(prompt, base_image, "qn", crop=False)
    return pos, neg


def build_qwen_edit_prompt(workflow: Dict[str, Any], *, base_name: str, ref_names: list,
                           prompt: str, seed: int,
                           filename_prefix: str = "qwen_edit",
                           negative=None, width=None, height=None, base_size=None,
                           init_denoise=None, quality_restyle: bool = False) -> Dict[str, Any]:
    """填 qwen_edit_3ref_api：底图 + 最多 2 张真实参考；空参考槽删除（不垫底图）。

    t356u: width/height 给了 → 采样用 EmptySD3LatentImage 固定画布（Qwen 以前跟着底图比例走，
    竖屏封面就出竖图）；原来的 VAEEncode 去掉（denoise=1，只提供尺寸）。
    ``base_size``（底图宽高）和画布比例差不到 5% 时（一般修改），底图的 FluxKontextImageScale 换成
    ImageScaleToTotalPixels（画布的像素量、16 的倍数），底图正好对齐画布（不然会错位重画、字会花）；
    比例差很多（封面裁出来的细长一格）仍用 FluxKontextImageScale（实测这样补成横图更好）。
    t377u: ``init_denoise``（只给提高分辨率 / 忠实修复用）→ 采样从底图的 VAEEncode 开始，denoise=这个值。
    """
    import copy

    if quality_restyle and init_denoise is not None:
        raise ValueError("QN 画风重绘不能与忠实修复一起使用")

    wf = copy.deepcopy(workflow)
    slots = _qwen_slot_load_ids(wf)
    refs = [n for n in list(ref_names or []) if n][:QN_EDIT_MAX_REFS]
    wf[slots["image1"]]["inputs"]["image"] = base_name
    ref_keys = ["image2", "image3"]
    used_keys = []
    for i, name in enumerate(refs):
        key = ref_keys[i]
        lid = slots.get(key)
        if not lid:
            raise ValueError(f"QN 工作流缺少 {key} 对应的 LoadImage")
        wf[lid]["inputs"]["image"] = name
        used_keys.append(key)

    # 未用参考：从正/负编码器去掉 imageN，并删除对应 LoadImage
    drop_keys = [k for k in ref_keys if k not in used_keys]
    for enc_id in _find_nodes(wf, "TextEncodeQwenImageEditPlus"):
        inp = wf[enc_id]["inputs"]
        for k in drop_keys:
            inp.pop(k, None)
    for k in drop_keys:
        lid = slots.get(k)
        if lid:
            wf.pop(lid, None)

    ks = _one_node(wf, "KSampler")
    pos_id = _qwen_encoder_id(wf, ks, "positive")
    neg_id = _qwen_encoder_id(wf, ks, "negative")
    wf[pos_id]["inputs"]["prompt"] = (prompt or "").strip()
    if negative is not None:
        wf[neg_id]["inputs"]["prompt"] = (negative or "").strip()
    wf[ks]["inputs"]["seed"] = int(seed)
    if quality_restyle:
        sampling = wf[_one_node(wf, "ModelSamplingAuraFlow")]["inputs"]
        model_node = str(sampling["model"][0])
        model = wf[model_node]
        if model.get("class_type") == "LoraLoaderModelOnly":
            sampling["model"] = model["inputs"]["model"]
            del wf[model_node]
        wf[ks]["inputs"].update(steps=20, cfg=2.5, denoise=1.0)
        wf[ks]["_meta"] = {"title": "Qwen full-quality restyle (20 steps / CFG 2.5)"}
    if width and height:
        w, h = int(width), int(height)
        if w % 16 or h % 16:
            raise ValueError(f"QN 宽高必须是 16 的倍数（给的是 {w}x{h}）")
        old = wf[ks]["inputs"].get("latent_image")
        latent_id = "qn_canvas"
        wf[latent_id] = {"class_type": "EmptySD3LatentImage",
                         "inputs": {"width": w, "height": h, "batch_size": 1},
                         "_meta": {"title": "qn_canvas"}}
        wf[ks]["inputs"]["latent_image"] = [latent_id, 0]
        if isinstance(old, list) and old and wf.get(str(old[0]), {}).get("class_type") == "VAEEncode":
            wf.pop(str(old[0]), None)
        # 底图缩放改成和画布同样的像素量（16 的倍数）：横屏底图正好落在 1360x768 上，和画布对齐；
        # FluxKontextImageScale 会缩到 1392x752，跟画布错位，整张图会被重画（字会花）。
        # 2511 工作流本来就是 ImageScaleToTotalPixels（1MP），这里只把像素量对齐到画布。
        img1 = wf[pos_id]["inputs"].get("image1")
        sid = str(img1[0]) if isinstance(img1, list) and img1 else ""
        same_aspect = False
        try:
            bw, bh = (int(v) for v in (base_size or ()))
            same_aspect = bw > 0 and bh > 0 and abs((bw / bh) / (w / h) - 1.0) < 0.05
        except (TypeError, ValueError):
            same_aspect = False
        if same_aspect and wf.get(sid, {}).get("class_type") in ("FluxKontextImageScale", "ImageScaleToTotalPixels"):
            wf[sid] = {"class_type": "ImageScaleToTotalPixels",
                       "inputs": {"image": wf[sid]["inputs"]["image"], "upscale_method": "lanczos",
                                  "megapixels": round(w * h / 1048576.0, 4), "resolution_steps": 16},
                       "_meta": {"title": "qn_base_to_canvas_pixels"}}
        if init_denoise is not None:  # t377u
            vae_ref = wf[pos_id]["inputs"].get("vae") or [_one_node(wf, "VAELoader"), 0]
            _init_latent_from_base(wf, ks, load_id=slots["image1"], vae_ref=vae_ref, width=w, height=h,
                                   denoise=init_denoise, tag="qn")
    elif init_denoise is not None:
        raise ValueError("QN init_denoise 需要固定画布宽高")
    save_ids = _find_nodes(wf, "SaveImage")
    if save_ids:
        wf[save_ids[0]]["inputs"]["filename_prefix"] = filename_prefix
    return wf


def generate_image_qwen_edit(prompt: str, images, *, server=None, seed=None,
                             workflow_path=None, timeout_s: float = 1800.0,
                             status=None, negative=None, adapt: bool = True, width=None, height=None,
                             init_denoise=None, quality_restyle: bool = False, then_seedvr2: bool = False):
    """ComfyUI 跑 Qwen(QN) 图片编辑（Qwen-Image-Edit-2511）。images[0]=底图，images[1:]=参考（最多 2，可无）。

    返回 PIL.Image。server 默认 config.COMFYUI_QN_URL（192.168.1.30:8188）。
    extract-step 提示走 adapt_prompt_for_qwen_edit（同 MOSS 防嵌套）。
    t356u: ``adapt=False`` = 已是 ComfyUI 专用提示；``width``/``height`` 或提示里的 16:9 / 9:16 → 固定输出画布。
    2026-12-08: ``then_seedvr2=True`` = 同一次提交里改完图再用 SeedVR2 增强修复
    （workflow/qwen2511_seedvr2_edit_api.json；输出长边 1920，按画布 / 底图比例）。
    """
    prompt = _to_simplified(prompt)
    images = list(images or [])
    if adapt:
        size_hint = _moss_latent_size_from_prompt(prompt)
        adapted, adapt_neg, new_base = _adapt_extract_step(prompt, images[0] if images else "", "qn", crop=True)
        if new_base and images:
            images[0] = new_base
        prompt = adapted if adapt_neg else prompt
        if negative is None and adapt_neg:
            negative = adapt_neg
        if not (width and height) and size_hint:
            width, height = size_hint
    size = (int(width), int(height)) if (width and height) else _moss_latent_size_from_prompt(prompt)
    import random

    def say(msg):
        print(f"[ComfyUI QN] {msg}")
        if callable(status):
            try:
                status(msg)
            except Exception:
                pass

    paths = [p for p in list(images or []) if p and os.path.isfile(p)]
    if not paths:
        raise FileNotFoundError("QN 编辑需要至少一张底图")
    base = (server or getattr(config, "COMFYUI_QN_URL", "")
            or getattr(config, "COMFYUI_MOSS_URL", "") or "").rstrip("/")
    if not base:
        raise RuntimeError("没有设置 ComfyUI 地址（config.COMFYUI_QN_URL）")
    wf_file = workflow_path or (QN_SEEDVR2_API_WORKFLOW if then_seedvr2 else QN_EDIT_API_WORKFLOW)
    if not os.path.isfile(wf_file):
        raise FileNotFoundError(f"QN 工作流不存在：{wf_file}")
    say(f"ComfyUI {base} · 工作流 {os.path.basename(wf_file)}")
    with open(wf_file, encoding="utf-8-sig") as f:
        workflow = json.load(f)
    seed = int(seed) if seed is not None else random.randint(1, 2**31 - 1)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    def upload(path, name):
        with open(path, "rb") as f:
            r = requests.post(
                f"{base}/upload/image",
                files={"image": (name, f)},
                data={"type": "input", "overwrite": "true"},
                timeout=300,
            )
        r.raise_for_status()
        up = r.json()
        return (up.get("subfolder") + "/" if up.get("subfolder") else "") + up["name"]

    say(f"上传底图 {os.path.basename(paths[0])}")
    base_name = upload(paths[0], f"qn_{stamp}_base_{os.path.basename(paths[0])}")
    ref_names = []
    for i, rp in enumerate(paths[1:1 + QN_EDIT_MAX_REFS], 1):
        say(f"上传参考图 {i} {os.path.basename(rp)}")
        ref_names.append(upload(rp, f"qn_{stamp}_ref{i}_{os.path.basename(rp)}"))
    if len(paths) - 1 > QN_EDIT_MAX_REFS:
        say(f"参考图超过 {QN_EDIT_MAX_REFS} 张，只用前 {QN_EDIT_MAX_REFS} 张")
    say(f"图像槽位：底图 + {len(ref_names)} 张参考（不垫空槽）")

    base_size = None
    if size:
        say(f"输出画布固定 {size[0]}x{size[1]}")
    try:
        with Image.open(paths[0]) as _im:
            base_size = _im.size
    except Exception:  # noqa: BLE001
        base_size = None
    if then_seedvr2:
        sv_target = seedvr2_target_size(size or base_size)
        if not sv_target:
            raise RuntimeError("读不出底图尺寸，没法定 SeedVR2 的输出尺寸")
        wf = build_qwen_seedvr2_prompt(
            workflow, base_name=base_name, ref_names=ref_names, prompt=prompt, seed=seed,
            filename_prefix=f"qwen2511_seedvr2_{stamp}", negative=negative,
            width=(size[0] if size else None), height=(size[1] if size else None), base_size=base_size,
            init_denoise=init_denoise, quality_restyle=quality_restyle,
            target_width=sv_target[0], target_height=sv_target[1],
        )
        say(f"改完再用 SeedVR2 增强修复，输出 {sv_target[0]}x{sv_target[1]}（保持比例）")
    else:
        wf = build_qwen_edit_prompt(
            workflow, base_name=base_name, ref_names=ref_names, prompt=prompt, seed=seed,
            filename_prefix=f"qwen_edit_{stamp}", negative=negative,
            width=(size[0] if size else None), height=(size[1] if size else None),
            base_size=(base_size if size else None),
            init_denoise=init_denoise, quality_restyle=quality_restyle,
        )
    if init_denoise is not None:
        say(f"忠实修复：从底图开始采样，denoise={float(init_denoise):.2f}")
    ks = _qwen_ksampler_id(wf)
    sampler = wf[ks]["inputs"]
    say(f"采样：{sampler['steps']} 步 / CFG {sampler['cfg']} / denoise {sampler['denoise']}")
    pos_id = _qwen_encoder_id(wf, ks, "positive")
    slot_keys = sorted(k for k in wf[pos_id]["inputs"] if k.startswith("image"))
    say(f"正面提示词 {len(prompt)} 字；image slots={slot_keys}")
    print("[ComfyUI QN] positive prompt:\n" + prompt[:1200])

    return _run_comfy_image_prompt(base, wf, timeout_s, say)


# ---------------------------------------------------------------------------
# 2026-12-08: SeedVR2 7B 增强 / 修复（ComfyUI · workflow/seedvr2_enhance_api.json）
# ---------------------------------------------------------------------------
# 和 Qwen 同一台：config.COMFYUI_SEEDVR2_URL（默认 = COMFYUI_QN_URL，192.168.1.30:8188 = ASUS2060）。
# LoadImage(1) → ResizeImageMaskNode(sv_resize：scale dimensions 到目标宽高，crop center)
#   → SeedVR2Preprocess → VAEEncodeTiled → SeedVR2Conditioning → KSampler(1 步) → VAEDecodeTiled
#   → SeedVR2PostProcessing(lab 颜色校正) → SaveImage(sv_save)
# SeedVR2 不看提示词也不看参考图：只按原图增强细节、修复模糊 / 压缩 / 失真。
# 组合工作流 qwen2511_seedvr2_edit_api.json = 上面的 Qwen 2511 编辑图（节点 id 不变，去掉它的 SaveImage）
#   + sv_* 这一串，sv_resize 接 Qwen 的 VAEDecode(38)。
_SEEDVR2_PREFIX = "sv_"


def seedvr2_target_size(size, long_side: int = SEEDVR2_LONG_SIDE) -> tuple:
    """(宽, 高) → SeedVR2 输出尺寸：按这个比例、长边 ``long_side``；和 16:9 / 9:16 差不到 1% 就正好 1920x1080 / 1080x1920。
    读不到返回 ()。"""
    from utility.image_upscale import upscale_target_size

    try:
        w, h = (int(v) for v in (size or ()))
    except (TypeError, ValueError):
        return ()
    return upscale_target_size(w, h, long_side)


def _qwen_ksampler_id(wf: Dict[str, Any]) -> str:
    """Qwen 那一段的 KSampler（组合工作流里另有 SeedVR2 的 sv_ks）。"""
    ids = [k for k in _find_nodes(wf, "KSampler") if not str(k).startswith(_SEEDVR2_PREFIX)]
    if len(ids) != 1:
        raise ValueError(f"Qwen 工作流应该正好一个 KSampler，实际 {ids}")
    return ids[0]


def _set_seedvr2_target(wf: Dict[str, Any], *, width: int, height: int, seed: int, filename_prefix: str) -> None:
    """sv_* 节点：目标宽高（scale dimensions，crop center）、seed、输出文件名前缀。"""
    w, h = int(width), int(height)
    if w <= 0 or h <= 0:
        raise ValueError(f"SeedVR2 目标尺寸不对：{w}x{h}")
    rid = _SEEDVR2_PREFIX + "resize"
    if wf.get(rid, {}).get("class_type") != "ResizeImageMaskNode":
        raise ValueError("SeedVR2 工作流没有 sv_resize（ResizeImageMaskNode）")
    inp = wf[rid]["inputs"]
    for k in [k for k in inp if k.startswith("resize_type.")]:
        del inp[k]
    inp["resize_type"] = "scale dimensions"
    inp["resize_type.width"] = w
    inp["resize_type.height"] = h
    inp["resize_type.crop"] = "center"
    inp["scale_method"] = "lanczos"
    wf[_SEEDVR2_PREFIX + "ks"]["inputs"]["seed"] = int(seed)
    wf[_SEEDVR2_PREFIX + "save"]["inputs"]["filename_prefix"] = filename_prefix


def build_seedvr2_prompt(workflow: Dict[str, Any], *, base_name: str, width: int, height: int, seed: int,
                         filename_prefix: str = "seedvr2_enhance") -> Dict[str, Any]:
    """填 seedvr2_enhance_api：底图 + 输出宽高（纯函数，可离线测）。"""
    import copy

    wf = copy.deepcopy(workflow)
    loads = _find_nodes(wf, "LoadImage")
    if len(loads) != 1:
        raise ValueError(f"SeedVR2 工作流应该正好一个 LoadImage，实际 {loads}")
    wf[loads[0]]["inputs"]["image"] = base_name
    _set_seedvr2_target(wf, width=width, height=height, seed=seed, filename_prefix=filename_prefix)
    return wf


def build_qwen_seedvr2_prompt(workflow: Dict[str, Any], *, target_width: int, target_height: int,
                              filename_prefix: str = "qwen2511_seedvr2", **qwen_kwargs) -> Dict[str, Any]:
    """填 qwen2511_seedvr2_edit_api：Qwen 那一段照 build_qwen_edit_prompt 填，SeedVR2 那一段设目标宽高。"""
    qwen_part = {k: v for k, v in workflow.items() if not str(k).startswith(_SEEDVR2_PREFIX)}
    sv_part = {k: v for k, v in workflow.items() if str(k).startswith(_SEEDVR2_PREFIX)}
    if not sv_part:
        raise ValueError("组合工作流里没有 SeedVR2（sv_*）节点")
    wf = build_qwen_edit_prompt(qwen_part, filename_prefix=filename_prefix, **qwen_kwargs)
    import copy

    wf.update(copy.deepcopy(sv_part))
    # 只留最后的 SeedVR2 输出：结果取第一张图，Qwen 中间图不保存
    for sid in [k for k in _find_nodes(wf, "SaveImage") if not str(k).startswith(_SEEDVR2_PREFIX)]:
        wf.pop(sid, None)
    _set_seedvr2_target(wf, width=target_width, height=target_height,
                        seed=int(qwen_kwargs.get("seed") or 1), filename_prefix=filename_prefix)
    return wf


def generate_image_seedvr2_enhance(prompt: str = "", images=(), *, server=None, seed=None,
                                   workflow_path=None, timeout_s: float = 1800.0, status=None,
                                   width=None, height=None, long_side: int = SEEDVR2_LONG_SIDE, **_ignored):
    """ComfyUI 跑 SeedVR2 7B 增强 / 修复。只用 images[0]；``prompt``、参考图、negative / init_denoise 等都不用
    （留着参数是为了和 generate_image_qwen_edit 同一个调用方式）。

    输出尺寸 = 底图比例、长边 ``long_side``（1920x1080 → 1920x1080；1360x768 → 1920x1080；竖屏 → 1080x1920）。
    ``width``/``height``（调用方给 Qwen 的画布）不用：SeedVR2 不重新构图，不把图裁成别的比例。
    返回 PIL.Image。"""
    import random

    def say(msg):
        print(f"[ComfyUI SeedVR2] {msg}")
        if callable(status):
            try:
                status(msg)
            except Exception:
                pass

    paths = [p for p in list(images or []) if p and os.path.isfile(p)]
    if not paths:
        raise FileNotFoundError("SeedVR2 增强需要一张底图")
    base = (server or getattr(config, "COMFYUI_SEEDVR2_URL", "")
            or getattr(config, "COMFYUI_QN_URL", "") or "").rstrip("/")
    if not base:
        raise RuntimeError("没有设置 ComfyUI 地址（config.COMFYUI_SEEDVR2_URL / COMFYUI_QN_URL）")
    wf_file = workflow_path or SEEDVR2_API_WORKFLOW
    if not os.path.isfile(wf_file):
        raise FileNotFoundError(f"SeedVR2 工作流不存在：{wf_file}")
    with Image.open(paths[0]) as _im:
        base_size = _im.size
    # 输出永远按底图比例（SeedVR2 不会重新构图，按别的比例只能裁掉画面）；width / height 不用
    target = seedvr2_target_size(base_size, int(long_side))
    if not target:
        raise RuntimeError(f"读不出底图尺寸：{paths[0]}")
    say(f"ComfyUI {base} · 工作流 {os.path.basename(wf_file)} · {base_size[0]}x{base_size[1]} → {target[0]}x{target[1]}")
    if len(paths) > 1:
        say(f"SeedVR2 只增强底图，另外 {len(paths) - 1} 张参考图不用")
    with open(wf_file, encoding="utf-8-sig") as f:
        workflow = json.load(f)
    seed = int(seed) if seed is not None else random.randint(1, 2**31 - 1)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    with open(paths[0], "rb") as f:
        r = requests.post(f"{base}/upload/image",
                          files={"image": (f"sv_{stamp}_base_{os.path.basename(paths[0])}", f)},
                          data={"type": "input", "overwrite": "true"}, timeout=300)
    r.raise_for_status()
    up = r.json()
    base_name = (up.get("subfolder") + "/" if up.get("subfolder") else "") + up["name"]
    wf = build_seedvr2_prompt(workflow, base_name=base_name, width=target[0], height=target[1], seed=seed,
                              filename_prefix=f"seedvr2_enhance_{stamp}")
    return _run_comfy_image_prompt(base, wf, timeout_s, say)


def generate_image_qwen_seedvr2_edit(prompt: str, images, **kwargs):
    """2026-12-08: 先 Qwen 2511 按提示改图，再 SeedVR2 增强修复（一次提交，组合工作流）。参数同 generate_image_qwen_edit。"""
    kwargs["then_seedvr2"] = True
    return generate_image_qwen_edit(prompt, images, **kwargs)


# ---- 2026-12-08: ComfyUI 图片后端（图片修改窗口 / CLI自动 / 全集批量共用）----
COMFY_IMAGE_BACKENDS = ("qn", "seedvr2", "qn_seedvr2")
COMFY_IMAGE_BACKEND_LABELS = {"qn": "Qwen", "seedvr2": "SeedVR2", "qn_seedvr2": "Qwen + SeedVR2"}
_COMFY_IMAGE_ALIASES = {
    "moss": "seedvr2",  # 旧的 MOSS 选项 → SeedVR2
    "seedvr": "seedvr2", "seed_vr2": "seedvr2",
    "qwen": "qn", "qwen2511": "qn",
    "qn+seedvr2": "qn_seedvr2", "qwen+seedvr2": "qn_seedvr2", "qwen_seedvr2": "qn_seedvr2", "qnseedvr2": "qn_seedvr2",
}


def comfy_image_backend(value) -> str:
    """记下的 / 选中的后端 → qn / seedvr2 / qn_seedvr2；旧的 moss = seedvr2；不是 ComfyUI 后端返回 ""。"""
    b = str(value or "").strip().lower().replace(" ", "")
    b = _COMFY_IMAGE_ALIASES.get(b, b)
    return b if b in COMFY_IMAGE_BACKENDS else ""


def comfy_image_edit_func(backend):
    """后端 → 生成函数（签名同 generate_image_qwen_edit）。不是 ComfyUI 后端返回 None。"""
    b = comfy_image_backend(backend)
    if b == "qn":
        return generate_image_qwen_edit
    if b == "seedvr2":
        return generate_image_seedvr2_enhance
    if b == "qn_seedvr2":
        return generate_image_qwen_seedvr2_edit
    return None


def generate_image_comfy(backend, prompt: str, images, **kwargs):
    """按后端（qn / seedvr2 / qn_seedvr2，旧 moss = seedvr2）跑 ComfyUI。"""
    from utility.comfy_image_health import backend_available

    if not backend_available(backend):
        raise RuntimeError("图片处理的 ComfyUI 在启动自检里不可用，这一步不做。")
    fn = comfy_image_edit_func(backend)
    if fn is None:
        raise ValueError(f"不是 ComfyUI 图片后端：{backend}")
    if fn is generate_image_seedvr2_enhance:
        kwargs.pop("quality_restyle", None)
    return fn(prompt, images, **kwargs)


QN_PORTRAIT_API_WORKFLOW = Path(QN_EDIT_API_WORKFLOW).with_name("qwen_portrait_text_api.json")


def generate_image_moss_portrait(prompt: str, *, seed=None, timeout_s: float = 1800.0, status=None):
    """Use the installed MOSS model and a text-only conditioning graph."""
    import random

    base = (config.COMFYUI_MOSS_URL or "").rstrip("/")
    if not base:
        raise RuntimeError("没有设置 ComfyUI 地址（config.COMFYUI_MOSS_URL）")

    with open(MOSS_EDIT_API_WORKFLOW, encoding="utf-8-sig") as file:
        workflow = json.load(file)
    sampler = workflow[_one_node(workflow, "KSampler")]["inputs"]
    sampler["seed"] = int(seed) if seed is not None else random.randint(1, 2**31 - 1)
    clip = [_one_node(workflow, "CLIPLoader"), 0]
    for key, value in (("positive", prompt), ("negative", "")):
        workflow[sampler[key][0]] = {
            "class_type": "CLIPTextEncode",
            "inputs": {"clip": clip, "text": value},
        }
    width, height = _moss_latent_size_from_prompt(prompt) or (1024, 1024)
    workflow[sampler["latent_image"][0]]["inputs"].update(width=width, height=height)
    for node_id, node in list(workflow.items()):
        if node["class_type"] in {"LoadImage", "ImageScaleToTotalPixels", "GetImageSize"}:
            del workflow[node_id]

    def say(message):
        print(f"[ComfyUI MOSS 肖像] {message}")
        if callable(status):
            status(message)

    return _run_comfy_image_prompt(base, workflow, timeout_s, say)


def generate_image_qwen_portrait(prompt: str, *, seed=None, timeout_s: float = 1800.0, status=None):
    """Run the Qwen text-to-image graph on the configured Qwen ComfyUI server."""
    import random

    base = (config.COMFYUI_QN_URL or config.COMFYUI_MOSS_URL).rstrip("/")
    if not base:
        raise RuntimeError("没有设置 ComfyUI 地址（config.COMFYUI_QN_URL）")

    def say(message):
        print(f"[ComfyUI Qwen 肖像] {message}")
        if callable(status):
            status(message)

    with QN_PORTRAIT_API_WORKFLOW.open(encoding="utf-8") as file:
        workflow = json.load(file)
    sampler = workflow[_one_node(workflow, "KSampler")]["inputs"]
    sampler["seed"] = int(seed) if seed is not None else random.randint(1, 2**31 - 1)
    workflow[sampler["positive"][0]]["inputs"]["text"] = prompt
    size = _moss_latent_size_from_prompt(prompt)
    if size:
        latent = workflow[sampler["latent_image"][0]]["inputs"]
        latent.update(width=size[0], height=size[1])
    say(f"提交文生图（seed={sampler['seed']}）")
    return _run_comfy_image_prompt(base, workflow, timeout_s, say)


def _run_comfy_image_prompt(base, wf, timeout_s, say):
    """Submit an image graph, wait for its output, and return a detached PIL image."""
    import time
    import uuid

    with _comfy_server_lock(base):
        return _run_comfy_image_prompt_locked(base, wf, timeout_s, say, uuid, time)


def _run_comfy_image_prompt_locked(base, wf, timeout_s, say, uuid, time):
    client_id = str(uuid.uuid4())
    r = requests.post(f"{base}/prompt", json={"prompt": wf, "client_id": client_id}, timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"ComfyUI /prompt HTTP {r.status_code}: {r.text[:800]}")
    prompt_id = r.json()["prompt_id"]
    say(f"已提交 prompt_id={prompt_id}")

    started = time.monotonic()
    last_say = 0.0
    entry = None
    while time.monotonic() - started < timeout_s:
        try:
            h = requests.get(f"{base}/history/{prompt_id}", timeout=30).json()
        except requests.RequestException as e:
            h = {}
            print(f"[ComfyUI QN] /history 读取失败：{e}")
        entry = h.get(prompt_id)
        if entry and (entry.get("status") or {}).get("completed") is not None:
            st = entry.get("status") or {}
            if st.get("status_str") == "error":
                err = next((m[1] for m in st.get("messages", []) if m and m[0] == "execution_error"), {})
                raise RuntimeError(
                    f"ComfyUI 运行出错（{err.get('node_type')}）：{str(err.get('exception_message'))[:500]}"
                )
            if st.get("completed") or entry.get("outputs"):
                break
        elapsed = time.monotonic() - started
        if elapsed - last_say >= 15:
            say(f"生成中 … {int(elapsed)} 秒")
            last_say = elapsed
        time.sleep(2.0)
    else:
        raise RuntimeError(f"等了 {int(timeout_s)} 秒，ComfyUI 还没生成完（prompt_id={prompt_id}）")

    imgs = []
    for out in (entry.get("outputs") or {}).values():
        imgs += [x for x in (out.get("images") or []) if x.get("filename")]
    if not imgs:
        raise RuntimeError(f"ComfyUI 完成了但没有图片输出：{json.dumps(entry.get('outputs'), ensure_ascii=False)[:300]}")
    v = imgs[0]
    say(f"下载 {v['filename']}")
    data = _download_comfy_view(base, v, say=say)
    return Image.open(BytesIO(data)).convert("RGB")
