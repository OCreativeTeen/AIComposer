import json
import re
import base64
from io import BytesIO
from typing import List, Dict, Union, Any, Generator, Optional, Tuple
from openai import OpenAI
import time
import os
import httpx
import threading
import queue
import config
import tkinter as tk
import tkinter.scrolledtext as scrolledtext
import tkinter.ttk as ttk
from tkinter import messagebox
from PIL import Image, ImageTk
from . import file_util


# 本机 Strata 上已加载的模型。/v1/models 的 id，上下文 128K，支持看图。
# 默认读 config.STRATA_MODEL（可用环境变量 STRATA_MODEL 覆盖）。
STRATA = (getattr(config, "STRATA_MODEL", "") or "qwen4-35b-a3b-ud-q5_k_xl").strip()

GEMINI = "gemini-helium"  # t533u: was gemini-3.5-flash-lite

# t121u: DeepSeek API（OpenAI 兼容），场景生成可直接调用，不开手动窗口。.env: DEEPSEEK_API_KEY（DEEPSEEK_MODEL 可改）
DEEPSEEK = "deepseek-flash"  # t532u: was deepseek-chat (DeepSeek V4.1 Flash)
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_MAX_TOKENS = 8192
DEEPSEEK_TIMEOUT_S = 600.0

MANUAL = "manual"

# 纯文字、不是手动窗口的调用都走这一台本机 Strata。带图片或附件的仍然先开手动窗口。
TEXT_MODEL = STRATA

# 难度分级：简单 -> Strata，难 -> 手动窗口，最难/带图 -> 手动窗口
MODEL_SIMPLE = STRATA
MODEL_HARD = MANUAL  # 不再用 DeepSeek，难任务也走手动窗口
MODEL_MANUAL = MANUAL
# 生成长度上限。模型总窗口是 128K，提示词也算在里面，所以回答不要占满。
STRATA_MAX_TOKENS = 32768
def cli_auto_allows_file(file_kind: str, backend: str, win_mode: str) -> bool:
    """t272: 「CLI自动」能不能带文件附件：没有文件 = 可以；PDF 只有 Gemini 网页可以（上传 PDF 再问）；
    音频 / 视频、Grok（grok.com 对话没有文件上传）带文件时不能自动，只能手动。
    以前：任何 PDF / 音频 / 视频附件都不自动，所以场景生成选 Gemini 也只停在手动窗口（模型按钮灰、不自动提交）。"""
    if not file_kind:
        return True
    return file_kind == "pdf" and str(backend or "").strip().lower() == "gemini" and win_mode == "file"


STRATA_SCENE_TIMEOUT_S = 900.0  # t122u: 场景生成直接调本机 Strata，长回答慢，给足时间

MODELS = {
    STRATA : {
        "url": config.STRATA_BASE_URL
    },
    GEMINI : {
        "url": "https://generativelanguage.googleapis.com/v1beta/openai/"
    },
    DEEPSEEK : {
        "url": DEEPSEEK_BASE_URL
    },
}


# 手动窗口打开后自动按「CLI自动」（文字，或以图生图）。全局开关存在 YT_tools_prefs.json 的
# ``llm_auto_cli``（默认开），手动窗口里的「自动 CLI」勾选框改的就是它。
LLM_AUTO_CLI_PREF = "llm_auto_cli"
AUTO_CLI_DELAY_MS = 300


# CLI自动 returns a file for these kinds (video = Grok Imagine; the rest = NotebookLM Studio).
STUDIO_CLI_KINDS = ("slides", "infographic", "audio_overview", "video_overview")
# t280: 文生图（没有输入图）：窗口显示提示词和「返回的图」区（可粘贴）；CLI自动 用 Grok / Gemini 文生图。
TEXT_IMAGE_CLI_KIND = "text_image"
# t471u: Suno（suno.com/create）生成音效 / 配乐：CLI自动 用 utility/suno_cdp.py，结果是几个 mp3（FileResult.paths）。
# ``extra={"suno_mode": "songs" | "sounds"}``；``file_dest_dir`` = mp3 存放目录。
SUNO_CLI_KIND = "suno"
FILE_CLI_KINDS = ("video",) + STUDIO_CLI_KINDS + (SUNO_CLI_KIND,)


class FileResult(str):
    """手动窗口的「文件」结果：就是一个文件路径（str 子类，老代码当字符串用也不出错）。
    例如 CLI自动 生成视频时返回下载好的 mp4 路径。用 ``isinstance(resp, FileResult)`` 区分。

    二次提交时 ``paths`` 含每一次生成的文件（生成顺序，第一次在前）；字符串本身是最新一次。
    """

    def __new__(cls, path, paths=None):
        obj = str.__new__(cls, path or "")
        if paths is None:
            obj.paths = [str(path)] if path else []
        else:
            obj.paths = [str(item) for item in paths if item]
        return obj

    @property
    def path(self) -> str:
        return str(self)


def suno_prompt_text(prompt: str) -> str:
    """t471u: 手动窗口拷贝的内容 = 提示 + 「----- user-promt ----」+ 用户提示；Suno 只要前面的提示（用户提示空时）。"""
    text = str(prompt or "")
    for mark in ("----- user-promt ----", "----- user-prompt ----"):
        if mark in text:
            head, tail = text.split(mark, 1)
            text = head if not tail.strip() else head.rstrip() + "\n\n" + tail.strip()
    return text.strip()


# ---- t484u:「继续」：自动那一步失败、人已经手动做完（下载好文件 / 把图拷到剪贴板）后，接着走和自动成功一样的后续 ----
# 文件类（Suno mp3、视频 mp4、NotebookLM 产物）：到浏览器「下载」（和这类自动下载的文件夹）里找窗口打开之后新下的、
# 扩展名对的完整文件（.crdownload / .tmp 等没下完的不算），按需要拷（不移）到 file_dest_dir，当作 CLI自动 的 FileResult 交回；
# 图片类：剪贴板里的图贴进「返回的图」再按确定（和双击粘贴同一个函数）；文字类：和「确定」一样直接交回。
# 调用方可以在 extra 里改：continue_exts（扩展名）、continue_count（要几个）、continue_dirs（找哪几个文件夹）、
# continue_copy_to（拷到哪；"" = 不拷，原地交回）。
CONTINUE_GRACE_S = 5  # 窗口打开前这几秒内下好的也算（时钟误差）
CONTINUE_MIN_BYTES = 10_000
CONTINUE_PARTIAL_EXTS = (".crdownload", ".tmp", ".part", ".partial", ".download", ".opdownload")
CONTINUE_EXTS = {
    "video": (".mp4", ".webm", ".mov"),
    SUNO_CLI_KIND: (".mp3", ".m4a", ".wav"),
    "slides": (".pdf", ".pptx"),
    "infographic": (".png", ".jpg", ".jpeg", ".webp"),
    "audio_overview": (".m4a", ".mp3", ".wav", ".aac", ".ogg"),
    "video_overview": (".mp4", ".webm", ".mov"),
}
CONTINUE_EXTRA_KEYS = ("continue_exts", "continue_count", "continue_dirs", "continue_copy_to")


def browser_downloads_dir() -> str:
    """浏览器（9222 Chrome）的「下载」文件夹：和 Suno 自动下载用的同一个（config.SUNO_DOWNLOADS_DIR 可改）。"""
    try:
        from utility import suno_cdp

        return suno_cdp.downloads_dir()
    except Exception:  # noqa: BLE001
        return os.path.join(os.path.expanduser("~"), "Downloads")


def continue_kind(cli_kind=None, win_mode: str = "text") -> str:
    """t484u: 「继续」按哪一类做：``"files"``（找下载好的文件）/ ``"image"``（取剪贴板的图）/ ``"text"``（同确定）。"""
    if cli_kind in FILE_CLI_KINDS:
        return "files"
    if win_mode == "image" or cli_kind == TEXT_IMAGE_CLI_KIND:
        return "image"
    return "text"


def continue_plan(cli_kind, file_dest_dir: str = "", extra=None) -> dict:
    """t484u: 文件类「继续」去哪找、找什么、要几个、拷到哪。返回 {"exts", "dirs", "count", "copy_to"}。

    Suno：只在「下载」里找最新 2 个（EXPECT_CLIPS），原地交回（音效窗口 attach_audios 会拷进项目 media 并改名）；
    视频 / NotebookLM：在「下载」和 file_dest_dir 里找，拷到 file_dest_dir（没有就 working），视频 1 个、NotebookLM 按生成次数。
    """
    extra = extra if isinstance(extra, dict) else {}
    downloads = browser_downloads_dir()
    dest = str(file_dest_dir or "").strip()
    if cli_kind == SUNO_CLI_KIND:
        try:
            from utility import suno_cdp

            count = int(suno_cdp.EXPECT_CLIPS)
        except Exception:  # noqa: BLE001
            count = 2
        dirs, copy_to = [downloads], ""
    elif cli_kind == "video":
        dest = dest or getattr(config, "WORKING_DIR", "")
        dirs, copy_to, count = [downloads, dest], dest, 1
    else:
        try:
            from utility.program_media import studio_times_from_extra

            count = studio_times_from_extra(extra)
        except Exception:  # noqa: BLE001
            count = 1
        dirs, copy_to = [downloads, dest], dest
    exts = CONTINUE_EXTS.get(cli_kind, (".mp4", ".webm", ".mov"))
    if extra.get("continue_exts"):
        exts = tuple(str(e).lower() if str(e).startswith(".") else "." + str(e).lower() for e in extra["continue_exts"])
    if extra.get("continue_count"):
        try:
            count = max(1, int(extra["continue_count"]))
        except (TypeError, ValueError):
            pass
    if extra.get("continue_dirs"):
        dirs = [str(d) for d in extra["continue_dirs"] if d]
    if "continue_copy_to" in extra:
        copy_to = str(extra.get("continue_copy_to") or "")
    seen, uniq = set(), []
    for d in dirs:
        d = str(d or "").strip()
        key = os.path.normcase(os.path.abspath(d)) if d else ""
        if d and key not in seen:
            seen.add(key)
            uniq.append(d)
    return {"exts": tuple(exts), "dirs": uniq, "count": max(1, int(count or 1)), "copy_to": copy_to}


def _continue_file_time(path: str) -> float:
    """下好的时间：修改时间和建立时间取晚的（资源管理器拷进来的文件保留旧的修改时间，但建立时间是新的）。"""
    try:
        return max(os.path.getmtime(path), os.path.getctime(path))
    except OSError:
        return 0.0


def find_continue_files(dirs, exts, since: float, count: int = 1, min_bytes: int = CONTINUE_MIN_BYTES,
                        time_of=None) -> list:
    """t484u: dirs 里 since 之后下好的、扩展名在 exts 里的完整文件，取最新的 count 个，按时间先后（旧的在前）返回。
    没下完的（.crdownload / .tmp / .part …，或者旁边还有同名的 .crdownload）和太小的不算。"""
    exts = tuple(str(e).lower() for e in (exts or ()))
    time_of = time_of or _continue_file_time
    hits, seen = [], set()
    for folder in dirs or []:
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        lower_names = {n.lower() for n in names}
        for name in names:
            low = name.lower()
            if low.endswith(CONTINUE_PARTIAL_EXTS) or not low.endswith(exts):
                continue
            if any((low + part) in lower_names for part in CONTINUE_PARTIAL_EXTS):
                continue
            full = os.path.join(folder, name)
            key = os.path.normcase(os.path.abspath(full))
            if key in seen or not os.path.isfile(full):
                continue
            try:
                if os.path.getsize(full) < min_bytes:
                    continue
            except OSError:
                continue
            t = time_of(full)
            if t < since:
                continue
            seen.add(key)
            hits.append((t, full))
    hits.sort(key=lambda item: item[0], reverse=True)
    picked = [p for _t, p in hits[:max(1, int(count or 1))]]
    picked.reverse()
    return picked


def copy_continue_files(paths, dest_dir: str = "") -> list:
    """t484u: 拷（不移）到 dest_dir，重名加 _1、_2…；已经在 dest_dir 里或 dest_dir 空时原样返回。"""
    import shutil

    out = []
    for path in paths or []:
        if not dest_dir or os.path.normcase(os.path.dirname(os.path.abspath(path))) == os.path.normcase(os.path.abspath(dest_dir)):
            out.append(path)
            continue
        os.makedirs(dest_dir, exist_ok=True)
        base, ext = os.path.splitext(os.path.basename(path))
        target = os.path.join(dest_dir, base + ext)
        n = 1
        while os.path.exists(target):
            target = os.path.join(dest_dir, f"{base}_{n}{ext}")
            n += 1
        shutil.copy2(path, target)
        out.append(target)
    return out


def llm_auto_cli_enabled() -> bool:
    try:
        return bool(config.load_yt_tools_prefs().get(LLM_AUTO_CLI_PREF, True))
    except Exception:
        return True


def set_llm_auto_cli(enabled: bool) -> None:
    try:
        config.save_yt_tools_prefs({LLM_AUTO_CLI_PREF: bool(enabled)})
    except Exception as exc:
        print(f"⚠️ 自动 CLI 设置没有记下：{exc}")


class LLMApi:

    def __init__(self, model: str = None):
        self.model = model
        # 自动调用（Strata / Gemini）失败时，直接打开手动窗口。
        # 调用方自己有手动兜底时（如 media_transcript 的 ManualBridge）设成 False，避免开两次。
        self.manual_fallback = True
        self._last_source = ""
        self.last_error = ""

        self.strata_client = OpenAI(
            api_key = os.getenv("STRATA_API_KEY", ""),
            base_url = MODELS[STRATA]["url"],
            http_client = httpx.Client(timeout=httpx.Timeout(180.0))
        )
        self.google_client = OpenAI(
            api_key = os.getenv("GOOGLE_API_KEY", ""),
            base_url =  MODELS[GEMINI]["url"],
            http_client = httpx.Client(timeout=httpx.Timeout(180.0))
        )
    

    def parse_response(self, response: Any) -> str:
        try:
            if not response or not getattr(response, 'choices', None):
                print("⚠️ LLM 响应无 choices 字段")
                return None
            if not response.choices:
                print("⚠️ LLM 响应 choices 为空")
                return None
            content = response.choices[0].message.content
            if content is None or (isinstance(content, str) and not content.strip()):
                print("⚠️ LLM 响应 content 为空")
            return content
        except (AttributeError, IndexError) as e:
            print(f"⚠️ 解析 LLM 响应失败: {e}")
            return None
    

    def get_json_element(self, json_data: Union[Dict, List], 
                        path: str, 
                        default: Any = None) -> Any:
        """
        从JSON数据中获取指定路径的元素
        """
        try:
            current = json_data
            
            # 分割路径
            path_parts = path.split('.')
            
            for part in path_parts:
                if isinstance(current, dict):
                    current = current[part]
                elif isinstance(current, list):
                    # 尝试将路径部分转换为索引
                    try:
                        index = int(part)
                        current = current[index]
                    except (ValueError, IndexError):
                        return default
                else:
                    return default
            
            return current
            
        except (KeyError, TypeError, IndexError):
            return default
    

    def create_message(self, role: str, content: Union[str, List]) -> Dict[str, Union[str, List]]:
        """创建消息对象，支持文本（字符串）或包含图片的内容（列表）"""
        return {"role": role, "content": content}


    # { "topic_category": "心智成长与存在焦虑", "topic_subtype": "觉醒期与意义崩塌", "tags": "我开始怀疑以前相信的一切, 努力好像不一定 有回报, 我看清规则却更迷茫" }
    def generate_json(self, system_prompt, user_prompt, output_path=None, expect_list=True, *, images=None, attachment=None, extra=None) -> Union[Dict, List]:
        max_retries = 1
        for attempt in range(max_retries):
            try:
                content = self.generate_text(system_prompt, user_prompt, images=images, attachment=attachment, extra=extra)
                if not isinstance(content, str) or not content.strip():
                    return [] if expect_list else {}

                if content and content.strip():
                    # Step 1: Clean the response content
                    content_string = content.strip()
                    content_string = content_string.replace("```json", "").replace("```", "")
                    # 方法1：使用正则表达式一次性处理所有换行符
                    content_string = re.sub(r'\s+', ' ', content_string)  # 将所有连续空白字符替换为单个空格

                    # 方法2：处理所有类型的换行符
                    content_string = content_string.replace("\r\n", " ")  # 先处理Windows换行符
                    content_string = content_string.replace("\n", " ")    # 再处理Unix换行符
                    content_string = content_string.replace("\r", " ")    # 最后处理Mac换行符

                    # 方法3：使用字符串的splitlines()和join()方法
                    content_string = " ".join(content_string.splitlines())
                    # Step 2: Save cleaned content to file if path provided
                    if output_path:
                        try:
                            with open(output_path, "w", encoding="utf-8") as f:
                                f.write(content_string)
                        except Exception as e:
                            print(f"警告：无法保存JSON文件到 {output_path}: {e}")

                    return file_util.parse_json( content_string=content_string, expect_list=expect_list )

            except Exception as e:
                print(f"生成JSON失败: {str(e)}")
                if self._last_source not in ("", MANUAL) and self.manual_fallback:
                    # 模型回答了但不是可用的 JSON：同一个提示词转手动窗口一次
                    failed = self._last_source
                    manual = self._manual_fallback(system_prompt, user_prompt, images, attachment, failed)
                    if isinstance(manual, str) and manual.strip():
                        try:
                            cleaned = re.sub(r'\s+', ' ', manual.strip().replace("```json", "").replace("```", ""))
                            return file_util.parse_json(content_string=cleaned, expect_list=expect_list)
                        except Exception as e2:
                            print(f"手动结果也不是可用的 JSON: {e2}")
                    return [] if expect_list else {}
                # write content_string to file
                failed_file = config.get_temp_file("debug", "txt", "llm_api_generate_json_failed_content_string")
                with open(failed_file, "w", encoding="utf-8") as f:
                    f.write(content_string)

            if attempt < max_retries - 1:  # 不是最后一次尝试
                print(f"等待 7 秒后重试...")
                time.sleep(2)
            else:
                print("所有重试尝试已用尽")
                return [] if expect_list else {}

   
    def _get_dialog_parent(self):
        """选择一个可见的父窗口作为 Toplevel parent。"""
        parent = None
        try:
            parent = tk._default_root
        except Exception:
            parent = None
        try:
            if parent is not None:
                w = parent.focus_get()
                if w is not None:
                    parent = w.winfo_toplevel()
        except Exception:
            pass
        if parent is None:
            parent = tk.Tk()
            parent.withdraw()
        return parent


    def _image_path_to_data_url(self, image_path: str) -> str:
        image = Image.open(image_path)
        max_size = 1024
        if max(image.size) > max_size:
            image.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
        if image.mode == 'RGBA':
            background = Image.new('RGB', image.size, (255, 255, 255))
            background.paste(image, mask=image.split()[-1])
            image = background
        elif image.mode not in ('RGB',):
            image = image.convert('RGB')
        buffered = BytesIO()
        image.save(buffered, format="JPEG", quality=85)
        img_base64 = base64.b64encode(buffered.getvalue()).decode('utf-8')
        return f"data:image/jpeg;base64,{img_base64}"


    def _create_vision_messages(
        self, system_prompt: str, image_path: str, user_prompt: str = ""
    ) -> List[Dict]:
        """旧的看图请求。手动窗口现在只展示图片供复制，模型调用走文字。"""
        data_url = self._image_path_to_data_url(image_path)
        user_content: list[dict] = [
            {
                "type": "image_url",
                "image_url": {"url": data_url},
            }
        ]
        ut = (user_prompt or "").strip()
        if ut:
            user_content.append({"type": "text", "text": ut})
        return [
            self.create_message("system", system_prompt),
            self.create_message("user", user_content),
        ]


    @staticmethod
    def _image_from_clipboard():
        """从剪贴板取出一张图，返回独立的一份内存图像。剪贴板里没有图时返回 None。"""
        try:
            from PIL import ImageGrab
        except ImportError:
            return None
        try:
            clip = ImageGrab.grabclipboard()
        except Exception:
            return None
        if clip is None:
            return None
        try:
            if isinstance(clip, list):
                src = next((p for p in clip if isinstance(p, str) and p and os.path.isfile(p)), "")
                if not src:
                    return None
                with Image.open(src) as opened:
                    opened.load()
                    return opened.copy()
            if not hasattr(clip, "copy"):
                return None
            clip.load()
            return clip.copy()
        except Exception:
            return None

    @staticmethod
    def _copy_image_to_clipboard(image_path: str) -> bool:
        try:
            import win32clipboard  # type: ignore

            img = Image.open(image_path)
            if img.mode != 'RGB':
                img = img.convert('RGB')
            output = BytesIO()
            img.save(output, 'BMP')
            data = output.getvalue()[14:]
            output.close()
            win32clipboard.OpenClipboard()
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32clipboard.CF_DIB, data)
            win32clipboard.CloseClipboard()
            print(f"✅ 已复制图像到剪贴板: {os.path.basename(image_path)}")
            return True
        except ImportError:
            print("⚠️ 需要安装 pywin32 才能复制图像到剪贴板: pip install pywin32")
            return False
        except Exception as e:
            print(f"❌ 复制图像到剪贴板失败: {e}")
            return False


    def _strata_request(self, model: str, messages: List[Dict]) -> Dict:
        """本机 Strata（Qwen）的请求。关掉思考，否则回答会空着、只剩 reasoning。"""
        return {
            "model": model,
            "messages": messages,
            "max_tokens": STRATA_MAX_TOKENS,
            "stream": False,
            "extra_body": {"chat_template_kwargs": {"enable_thinking": False}},
        }

    def _chat_completions(self, model: str, messages: List[Dict]) -> Any:
        if model == STRATA:
            return self.strata_client.chat.completions.create(**self._strata_request(model, messages))
        if model == GEMINI:
            request_params = {
                "model": model,
                "messages": messages,
                "temperature": 0.5,
                "max_tokens": 65536,
                "stream": False,
            }
            return self.google_client.chat.completions.create(**request_params)
        if model == DEEPSEEK:
            key = os.getenv("DEEPSEEK_API_KEY", "")
            if not key:
                raise RuntimeError("没有找到 DeepSeek 密钥：请在 .env 里加一行 DEEPSEEK_API_KEY=你的密钥。")
            client = getattr(self, "_deepseek_client", None)
            if client is None:
                client = OpenAI(
                    api_key=key,
                    base_url=DEEPSEEK_BASE_URL,
                    http_client=httpx.Client(timeout=httpx.Timeout(DEEPSEEK_TIMEOUT_S)),
                )
                self._deepseek_client = client
            return client.chat.completions.create(
                model=(os.getenv("DEEPSEEK_MODEL") or DEEPSEEK).strip(),
                messages=messages,
                temperature=0.7,
                max_tokens=DEEPSEEK_MAX_TOKENS,
                stream=False,
            )
        raise ValueError(f"没有这个模型：{model}")


    def show_manual_window(
        self,
        system_prompt,
        user_prompt="",
        *,
        images=None,
        on_image_response=None,
        auto_cli=None,
        cli_kind=None,
        file_dest_dir=None,
        extra=None,
        on_file_response=None,
    ):
        """只打开手动窗口，用来复制提示词和图片。不调用模型。

        ``cli_kind="text_image"``（t280）：文生图。不需要输入图；CLI自动 用 Grok Imagine / Gemini 按提示词出图，
        也可以把图贴进「返回的图」区再按确定。结果是 PIL Image。
        ``cli_kind="video"``：CLI自动 用 Grok Imagine 把（第一张）图做成视频，下载到 ``file_dest_dir``，
        结果是 :class:`FileResult`（mp4 路径）；手动时也可以点「选视频文件…」交回一个文件。
        ``on_file_response(path)`` 在拿到文件结果时调用。
        ``extra``：不进提示词的参数字典，原样交给 CLI自动，窗口里只读显示。
        视频用 ``{"duration": "6s"|"10s"|"15s", "resolution": "480p"|"720p"|"1080p"}``。

        有返回图时得到内存里的 PIL Image。没有图、文字有内容时得到这段文字。
        两边都空时得到空字符串，和原来没有贴回时一样。

        ``on_image_response`` 是可选回调：``fn(pil_image) -> str | None``。
        当返回图片（PIL Image）时调用，返回保存后的路径或 None。
        """
        _model, response = self._show_model_dialog(
            system_prompt or "", user_prompt or "", image_paths=images, auto_cli=auto_cli,
            cli_kind=cli_kind, file_dest_dir=file_dest_dir, extra=extra,
        )
        if isinstance(response, FileResult) and callable(on_file_response):
            try:
                from utility.program_media import file_result_paths

                paths = file_result_paths(response) or [str(response)]
                try:
                    on_file_response(str(response), all_paths=paths)
                except TypeError:
                    for item in paths:
                        on_file_response(item)
            except Exception as exc:
                print(f"⚠️ on_file_response 回调失败: {exc}")
        if response is not None and callable(on_image_response) and hasattr(response, "save"):
            try:
                on_image_response(response)
            except Exception as exc:
                print(f"⚠️ on_image_response 回调失败: {exc}")
        return response

    def show_manual_workflow(
        self,
        steps,
        *,
        title: str = "手动流程",
        on_image_response=None,
        auto_cli=None,
    ) -> List[Dict[str, Any]]:
        """一连串的手动窗口（一个小小的提示词流程）。不调用任何模型。

        ``steps`` 是一个列表，每一步是下面两种之一：

        - 字典：``{"title": 步骤名, "system": 提示词, "user": 用户提示词（可省）, "images": [图片路径]（可省）,
          "attachment": PDF/音频/视频路径（可省）}``
        - 函数：``fn(results) -> 上面那种字典，或 None（跳过这一步）``。``results`` 是前面已经做完的各步结果，
          所以后面一步的提示词可以按前面一步的回答现拼。

        这是通用的：每一步的提示词和带的图 / 文件都由调用方一次写好传进来，这里不认识任何具体业务。
        每一步都打开同一个手动窗口（只有手动，没有选模型按钮）：提示词先自动拷到剪贴板；
        有 ``images`` 或 ``attachment`` 才显示；没有就不显示。
        不是最后一步时「确定」写成「下一步」。点「取消」或关窗就停下，后面的步骤不再打开。

        ``on_image_response`` 是可选回调：``fn(step_index, step_title, pil_image) -> str | None``。
        当某一步返回图片（PIL Image）时调用，返回保存后的路径或 None。

        返回已经做完的各步结果，每个是 ``{"title", "response", "cancelled", "saved_path"}``：
        ``response`` 是贴回的文字、贴回的图（PIL Image），或 None。取消的那一步 ``cancelled`` 为 True，是列表最后一个。
        ``saved_path`` 是 ``on_image_response`` 返回的路径（若有图片且回调返回了路径）。
        """
        results: List[Dict[str, Any]] = []
        total = len(steps or [])
        for index, raw in enumerate(steps or []):
            step = raw(results) if callable(raw) else raw
            if not isinstance(step, dict):
                continue
            name = str(step.get("title") or f"步骤 {index + 1}")
            is_last = index == total - 1
            window_title = f"{title} · 第 {index + 1} / {total} 步 · {name}"
            _model, response = self._show_model_dialog(
                step.get("system") or "",
                step.get("user") or "",
                image_paths=step.get("images"),
                attachment=step.get("attachment"),
                title=window_title,
                ok_text="完成" if is_last else "下一步 ▶",
                cancel_text="取消流程",
                manual_only=True,
                auto_cli=auto_cli,
            )
            cancelled = bool(getattr(self, "_last_dialog_cancelled", False))
            saved_path = None
            if not cancelled and response is not None and callable(on_image_response):
                if hasattr(response, "save"):
                    try:
                        saved_path = on_image_response(index, name, response)
                    except Exception as exc:
                        print(f"⚠️ on_image_response 回调失败: {exc}")
            result_entry = {
                "title": name,
                "response": None if cancelled else response,
                "cancelled": cancelled,
            }
            if saved_path:
                result_entry["saved_path"] = saved_path
            results.append(result_entry)
            if cancelled:
                break
        return results

    @staticmethod
    def _normalize_image_paths(images) -> list:
        """一张路径或一个列表，最多留 3 张存在的图。"""
        if not images:
            return []
        if isinstance(images, str):
            images = [images]
        kept = []
        for raw in images:
            path = (raw or "").strip() if isinstance(raw, str) else ""
            if not path or not os.path.isfile(path) or path in kept:
                continue
            kept.append(path)
            if len(kept) >= 5:  # Grok Imagine 编辑最多 5 张输入图
                break
        return kept


    def generate_text(self, system_prompt, user_prompt, *, images=None, attachment=None, _force_model=None, extra=None):
        """生成文字。

        - 指定了模型（不是 None、不是 MANUAL）：直接用它。
        - 没指定模型（LLMApi()）：
            * 纯文字（没有图片、没有要手动贴的音频/视频/PDF）：先自动用 TEXT_MODEL（本机 Strata），
              失败（报错或空回答）才打开手动窗口，让人处理。
            * 有图片或附件：直接打开手动窗口，和原来一样。
        - MANUAL：总是打开手动窗口。
        """
        user_prompt = user_prompt or "Continue."
        messages=[
            self.create_message("system", system_prompt),
            self.create_message("user", user_prompt)
        ]
        base_model = _force_model or self.model
        self._last_source = ""
        self.last_error = ""

        if base_model is None:
            has_media = bool(self._normalize_image_paths(images)) or bool(attachment)
            base_model = MANUAL if has_media else TEXT_MODEL

        if base_model == MANUAL:
            # 手动窗口（也可以在窗口里点选一个模型）
            model, manual_response = self._show_model_dialog(
                system_prompt, user_prompt, image_paths=images, attachment=attachment, extra=extra
            )
            if model == MANUAL:
                self._last_source = MANUAL
                return manual_response
        else:
            model = base_model

        answer = None
        try:
            answer = self.parse_response(self._chat_completions(model, messages))
        except Exception as e:
            self.last_error = f"{model}: {type(e).__name__}: {e}"
            print(f"❌ LLM API 调用失败（{model}）: {type(e).__name__}: {e}")
            import traceback
            traceback.print_exc()
        if isinstance(answer, str) and answer.strip():
            self._last_source = model
            return answer

        print(f"⚠️ 自动调用 {model} 没成功。")
        if model == STRATA and not os.getenv("STRATA_API_KEY"):
            print("⚠️ 没有找到 Strata 密钥：请在 .env 里加一行 STRATA_API_KEY=你的密钥。")
        return self._manual_fallback(system_prompt, user_prompt, images, attachment, model)

    def _manual_fallback(self, system_prompt, user_prompt, images, attachment, failed_model):
        """自动调用失败：直接打开手动窗口（只能手动，不再选模型，免得来回绕）。后台线程里会转到主线程。"""
        if not self.manual_fallback:
            return None
        print(f"⚠️ {failed_model} 失败，转到手动窗口。")
        _model, manual_response = self._show_model_dialog(
            system_prompt,
            user_prompt,
            image_paths=images,
            attachment=attachment,
            title=f"{failed_model} 没成功，请手动处理",
            manual_only=True,
        )
        self._last_source = MANUAL
        return manual_response


    @staticmethod
    def _attachment_kind(path: str) -> str:
        ext = os.path.splitext(path or "")[1].lower()
        if ext == ".pdf":
            return "pdf"
        if ext in (".mp3", ".wav", ".wave", ".m4a", ".aac", ".flac", ".ogg", ".oga", ".wma", ".opus", ".aiff", ".aif"):
            return "audio"
        if ext in (".mp4", ".m4v", ".mov", ".mkv", ".webm"):
            return "video"
        return ""

    @staticmethod
    def _format_duration(seconds: float) -> str:
        total = max(0, int(round(seconds)))
        return f"{total // 60}:{total % 60:02d}"

    def _probe_media_seconds(self, path: str) -> float:
        import shutil
        import subprocess

        ffprobe = shutil.which("ffprobe")
        if ffprobe:
            try:
                out = subprocess.run(
                    [
                        ffprobe, "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", path,
                    ],
                    capture_output=True, text=True, timeout=20,
                )
                return max(0.0, float((out.stdout or "").strip() or 0))
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        if self._attachment_kind(path) == "audio":
            try:
                import pygame

                if not pygame.mixer.get_init():
                    pygame.mixer.init()
                return float(pygame.mixer.Sound(path).get_length() or 0)
            except Exception:
                return 0.0
        return 0.0

    def _pdf_preview_image(self, path: str):
        try:
            import fitz
        except ImportError:
            return None, 0
        try:
            doc = fitz.open(path)
        except Exception:
            return None, 0
        try:
            pages = len(doc)
            if pages <= 0:
                return None, 0
            pix = doc[0].get_pixmap(matrix=fitz.Matrix(0.45, 0.45), alpha=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            return img, pages
        except Exception:
            return None, 0
        finally:
            try:
                doc.close()
            except Exception:
                pass

    def _video_preview_image(self, path: str):
        import shutil
        import subprocess
        import tempfile

        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            return None
        fd, out = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        try:
            subprocess.run(
                [ffmpeg, "-y", "-ss", "0.5", "-i", path, "-frames:v", "1", out],
                capture_output=True, timeout=30,
            )
            if not os.path.isfile(out) or os.path.getsize(out) <= 0:
                return None
            with Image.open(out) as img:
                img.load()
                return img.copy()
        except (OSError, subprocess.SubprocessError):
            return None
        finally:
            try:
                os.remove(out)
            except OSError:
                pass

    def _copy_path_to_clipboard(self, path: str) -> bool:
        import struct

        abs_path = os.path.normpath(os.path.abspath(path))
        try:
            import win32clipboard  # type: ignore

            payload = (abs_path + "\0\0").encode("utf-16-le")
            data = struct.pack("Iiiii", 20, 0, 0, 0, 1) + payload
            win32clipboard.OpenClipboard()
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32clipboard.CF_HDROP, data)
            win32clipboard.CloseClipboard()
            return True
        except Exception as exc:
            print(f"复制文件到剪贴板失败: {exc}")
            return False

    def _show_model_dialog_from_thread(
        self,
        system_prompt,
        user_prompt=None,
        *,
        image_paths=None,
        attachment=None,
        title: str = "",
        ok_text: str = "确定",
        cancel_text: str = "取消",
        manual_only: bool = False,
        auto_cli=None,
        cli_kind=None,
        file_dest_dir=None,
        extra=None,
    ) -> Tuple[str, Optional[str]]:
        """从后台线程安全地调用 _show_model_dialog。

        将对话框调度到主线程执行，并等待结果返回。
        """
        result_queue: queue.Queue = queue.Queue()

        def run_on_main_thread():
            try:
                result = self._show_model_dialog(
                    system_prompt,
                    user_prompt,
                    image_paths=image_paths,
                    attachment=attachment,
                    title=title,
                    ok_text=ok_text,
                    cancel_text=cancel_text,
                    manual_only=manual_only,
                    auto_cli=auto_cli,
                    cli_kind=cli_kind,
                    file_dest_dir=file_dest_dir,
                    extra=extra,
                )
                result_queue.put(("ok", result))
            except Exception as exc:
                result_queue.put(("error", exc))

        try:
            root = tk._default_root
            if root is None:
                self._last_dialog_cancelled = True
                return MANUAL, None
            root.after(0, run_on_main_thread)
        except Exception:
            self._last_dialog_cancelled = True
            return MANUAL, None

        try:
            # 视频生成要很久，等长一点。
            status, value = result_queue.get(timeout=(3000 if cli_kind in FILE_CLI_KINDS else 600))
            if status == "error":
                raise value
            return value
        except queue.Empty:
            self._last_dialog_cancelled = True
            return MANUAL, None

    def _show_model_dialog(
        self,
        system_prompt,
        user_prompt=None,
        *,
        image_paths=None,
        attachment=None,
        title: str = "",
        ok_text: str = "确定",
        cancel_text: str = "取消",
        manual_only: bool = False,
        auto_cli=None,
        cli_kind=None,
        file_dest_dir=None,
        extra=None,
    ) -> Tuple[str, Optional[str]]:
        """没有图时右栏是 User Prompt。有图时左栏是提示词和文字贴回，右栏上三分之二是输入图，下三分之一是贴回的图。带了 PDF、音频或视频时，右栏上方改成这个文件。

        ``title`` 改窗口标题；``ok_text`` / ``cancel_text`` 改两个按钮上的字；``manual_only`` 为真时不显示
        Strata / Gemini / Manual 三个选模型按钮，只能走手动（多步手动流程用）。
        关窗后 ``self._last_dialog_cancelled`` 记着这次是不是取消（点取消或直接关窗）。
        ``auto_cli``：True/False 强制开关这次的自动 CLI；None 用全局设置 ``llm_auto_cli``。
        ``cli_kind``：None 按有没有图自动（文字 / 以图生图）；"video" 时 CLI自动 以图生视频，
        mp4 下载到 ``file_dest_dir``，结果是 :class:`FileResult`。
        """
        if threading.current_thread() is not threading.main_thread():
            return self._show_model_dialog_from_thread(
                system_prompt,
                user_prompt,
                image_paths=image_paths,
                attachment=attachment,
                title=title,
                ok_text=ok_text,
                cancel_text=cancel_text,
                manual_only=manual_only,
                auto_cli=auto_cli,
                cli_kind=cli_kind,
                file_dest_dir=file_dest_dir,
                extra=extra,
            )
        self._last_dialog_cancelled = True
        image_paths = self._normalize_image_paths(image_paths)
        attachment = (attachment or "").strip()
        if attachment and not os.path.isfile(attachment):
            attachment = ""
        file_kind = self._attachment_kind(attachment) if attachment else ""
        is_image_mode = bool(image_paths) or bool(file_kind)
        dialog_w = dialog_h = 1000
        parent = self._get_dialog_parent()
        dialog = tk.Toplevel(parent)
        dialog.title(title or "选择 LLM 模型")
        dialog.geometry(f"{dialog_w}x{dialog_h}")
        dialog.minsize(900, 900)
        dialog.transient(parent)
        dialog.grab_set()
        dialog.update_idletasks()
        x = (dialog.winfo_screenwidth() - dialog_w) // 2
        y = (dialog.winfo_screenheight() - dialog_h) // 2
        dialog.geometry(f"{dialog_w}x{dialog_h}+{x}+{y}")
        try:
            dialog.lift()
            dialog.focus_force()
        except Exception:
            pass

        main_frame = ttk.Frame(dialog, padding=10)
        main_frame.pack(fill=tk.BOTH, expand=True)
        main_frame.columnconfigure(0, weight=1)
        main_frame.rowconfigure(1, weight=1)

        top_frame = ttk.Frame(main_frame)
        top_frame.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        top_frame.columnconfigure(0, weight=1)

        model_frame = ttk.LabelFrame(top_frame, text=(title or "选择 LLM 模型"), padding=8)
        model_frame.grid(row=0, column=0, sticky="ew")
        selected_model = tk.StringVar(value=MANUAL)
        if not manual_only:
            ttk.Label(model_frame, text="点击下方按钮选择模型，选中后就用这个模型生成：", font=("TkDefaultFont", 9)).pack(anchor=tk.W, pady=(0, 4))
        model_btn_row = ttk.Frame(model_frame)
        model_btn_row.pack(fill=tk.X)
        # t132u: 窗口用途：text（文字）/ image（图生图）/ video（视频）/ notebook（NotebookLM 产物）/ file（带 PDF·音视频附件）
        win_mode = (
            "notebook" if (cli_kind in STUDIO_CLI_KINDS or cli_kind == SUNO_CLI_KIND)  # t471u: Suno 同 NotebookLM（只有重试）
            else "video" if cli_kind == "video"
            else "file" if file_kind
            else "image" if (image_paths or cli_kind == TEXT_IMAGE_CLI_KIND)
            else "text"
        )
        model_btns = []
        # 文字：上面的模型按钮就是「换个模型重试」：API 模型（Strata / Gemini API / DeepSeek）点了直接用它跑；
        # 网页（Grok / Gemini 网页）点了用 CLI自动 在那个网页重跑；Manual 照旧切到手动。
        _model_list = [] if manual_only else [
            (STRATA, "Strata"),
            (GEMINI, "Gemini"),
            (DEEPSEEK, "DeepSeek"),
            ("web:grok", "Grok网页"),
            ("web:gemini", "Gemini网页"),
            (MANUAL, "Manual"),
        ]
        if win_mode != "text":
            _model_list = [m for m in _model_list if not m[0].startswith("web:") and m[0] != DEEPSEEK]
        for mid, btn_title in _model_list:
            _b = ttk.Button(
                model_btn_row,
                text=btn_title,
                command=lambda m=mid: _on_model_btn(m),
            )
            _b.pack(side=tk.LEFT, padx=(0, 6), pady=2)
            model_btns.append((mid, _b))
        model_status = ttk.Label(model_frame, text="", font=("TkDefaultFont", 9), foreground="gray30")
        model_status.pack(anchor=tk.W, pady=(6, 0))

        body = ttk.Frame(main_frame)
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=2, uniform="cols")
        body.columnconfigure(1, weight=3, uniform="cols")
        body.rowconfigure(0, weight=1)

        left_col = ttk.Frame(body, padding=(0, 4))
        left_col.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        left_col.columnconfigure(0, weight=1)
        response_row = 2 if is_image_mode else 1
        left_col.rowconfigure(0, weight=1)
        if is_image_mode:
            left_col.rowconfigure(1, weight=1)
        left_col.rowconfigure(response_row, weight=1)

        system_frame = ttk.LabelFrame(left_col, text="System Prompt", padding=8)
        system_frame.grid(row=0, column=0, sticky="nsew", pady=(0, 6))
        system_frame.rowconfigure(0, weight=1)
        system_frame.columnconfigure(0, weight=1)
        system_text = scrolledtext.ScrolledText(system_frame, wrap=tk.WORD, height=8)
        system_text.grid(row=0, column=0, sticky="nsew")
        if isinstance(system_prompt, str):
            system_text.insert("1.0", system_prompt)

        user_text = None
        if is_image_mode:
            user_frame = ttk.LabelFrame(left_col, text="User Prompt", padding=8)
            user_frame.grid(row=1, column=0, sticky="nsew", pady=(0, 6))
            user_frame.rowconfigure(0, weight=1)
            user_frame.columnconfigure(0, weight=1)
            user_text = scrolledtext.ScrolledText(user_frame, wrap=tk.WORD, height=8)
            user_text.grid(row=0, column=0, sticky="nsew")
            if isinstance(user_prompt, str):
                user_text.insert("1.0", user_prompt)

        response_frame = ttk.LabelFrame(left_col, text="响应 (Response) - 仅 Manual", padding=8)
        response_frame.grid(row=response_row, column=0, sticky="nsew")
        response_frame.rowconfigure(1, weight=1)
        response_frame.columnconfigure(0, weight=1)
        ttk.Label(response_frame, text="双击从剪贴板粘贴", font=("TkDefaultFont", 8)).grid(
            row=0, column=0, sticky="w", pady=(0, 4)
        )
        response_text = scrolledtext.ScrolledText(response_frame, wrap=tk.WORD, height=8)
        response_text.grid(row=1, column=0, sticky="nsew")

        right_col = ttk.Frame(body)
        right_col.grid(row=0, column=1, sticky="nsew")
        right_col.columnconfigure(0, weight=1)
        response_image = [None]
        paste_image_handler = [None]  # 当前窗口「返回的图」区的粘贴函数（附件 / 图片 / 纯文字三种布局都有）

        if file_kind:
            right_col.rowconfigure(0, weight=2)
            right_col.rowconfigure(1, weight=1)
            titles = {"pdf": "PDF", "audio": "音频", "video": "视频"}
            input_box = ttk.LabelFrame(right_col, text=titles.get(file_kind, "文件"), padding=8)
            input_box.grid(row=0, column=0, sticky="nsew", pady=(0, 6))
            name = os.path.basename(attachment)
            seconds = self._probe_media_seconds(attachment) if file_kind in ("audio", "video") else 0
            pages = 0
            preview = None
            if file_kind == "pdf":
                preview, pages = self._pdf_preview_image(attachment)
                detail = f"{name}\n{pages} 页" if pages else name
                hint_text = "单击或双击，把这份 PDF 拷到剪贴板"
            elif file_kind == "audio":
                length = self._format_duration(seconds) if seconds else "时长未知"
                detail = f"音频  {name}\n时长 {length}"
                hint_text = "单击拷贝。双击播放，再双击停止"
            else:
                preview = self._video_preview_image(attachment)
                length = self._format_duration(seconds) if seconds else "时长未知"
                detail = f"视频  {name}\n时长 {length}"
                hint_text = "单击拷贝。双击播放，再双击停止"
            info = ttk.Label(input_box, text=detail, font=("TkDefaultFont", 11, "bold"), justify=tk.LEFT)
            info.pack(anchor=tk.W, pady=(0, 6))
            hint = ttk.Label(input_box, text=hint_text, font=("TkDefaultFont", 9))
            hint.pack(anchor=tk.W, pady=(0, 6))
            photo_ref = []
            if preview is not None:
                preview.thumbnail((460, 280), Image.Resampling.LANCZOS)
                photo = ImageTk.PhotoImage(preview)
                photo_ref.append(photo)
                pic = ttk.Label(input_box, image=photo)
                pic.pack(anchor=tk.CENTER, expand=True)
            else:
                pic = ttk.Label(input_box, text="")
            play = {"on": False, "proc": None}

            def _stop_playback():
                play["on"] = False
                proc = play.get("proc")
                if proc is not None and proc.poll() is None:
                    try:
                        proc.kill()
                    except OSError:
                        pass
                play["proc"] = None
                try:
                    import pygame

                    if pygame.mixer.get_init():
                        pygame.mixer.music.stop()
                except Exception:
                    pass

            def _stop_attachment(_event=None):
                _stop_playback()
                try:
                    hint.config(text=hint_text)
                except tk.TclError:
                    pass

            def _on_dialog_destroy(event=None):
                if event is not None and getattr(event, "widget", None) is not dialog:
                    return
                _stop_playback()

            def _attachment_playing() -> bool:
                proc = play.get("proc")
                if proc is not None and proc.poll() is None:
                    return True
                try:
                    import pygame

                    if pygame.mixer.get_init() and pygame.mixer.music.get_busy():
                        return True
                except Exception:
                    pass
                return False

            def _start_attachment():
                if file_kind == "audio":
                    try:
                        import pygame

                        if not pygame.mixer.get_init():
                            pygame.mixer.init()
                        pygame.mixer.music.load(attachment)
                        pygame.mixer.music.play()
                        play["on"] = True
                        hint.config(text="正在播放。再双击停止")
                        return
                    except Exception:
                        pass
                import shutil
                import subprocess

                ffplay = shutil.which("ffplay")
                if not ffplay:
                    hint.config(text="没有找到播放器")
                    return
                cmd = [ffplay, "-autoexit", "-loglevel", "quiet"]
                if file_kind == "audio":
                    cmd.append("-nodisp")
                cmd.append(attachment)
                try:
                    play["proc"] = subprocess.Popen(cmd)
                    play["on"] = True
                    hint.config(text="正在播放。再双击停止")
                except OSError:
                    hint.config(text="没有找到播放器")

            transcript = {"path": "", "running": False}

            def _run_transcribe():
                """后台一段一段转录，再把带时间戳的文字文件放进剪贴板，换掉刚才拷的媒体。"""
                import threading

                import project_manager
                from utility import media_transcript

                engine = str(getattr(config, "TRANSCRIBE_ENGINE", "whisper") or "").strip().lower()
                if engine not in ("whisper", "voicebox"):
                    messagebox.showerror(
                        "转录",
                        f"config.py 里的 TRANSCRIBE_ENGINE 写的是 {engine!r}，只能是 \"whisper\" 或 \"voicebox\"。",
                        parent=dialog,
                    )
                    return
                cfg = project_manager.PROJECT_CONFIG if isinstance(project_manager.PROJECT_CONFIG, dict) else {}
                pid = str(cfg.get("pid") or getattr(project_manager, "pid", "") or "")
                language = str(cfg.get("language") or "zh")
                out_dir = None
                if pid:
                    try:
                        out_dir = config.get_temp_path(pid)
                    except Exception:  # noqa: BLE001
                        out_dir = None
                # 文字稿放在媒体旁边，文件名和媒体一样（只是扩展名 .txt）。媒体所在文件夹写不了才放临时目录。
                media_dir = os.path.dirname(os.path.abspath(attachment))
                if media_dir and os.access(media_dir, os.W_OK):
                    out_dir = media_dir

                state = {"done": False, "cancel": False, "error": "", "path": "", "message": "正在准备转录…",
                         "notes": []}
                # 转录里调用 LLM 失败一次，就转到手动模式：请这里（主线程）打开 LLM 手动窗口。
                bridge = media_transcript.ManualBridge(lambda: state["cancel"])
                prog = tk.Toplevel(dialog)
                prog.title("转录中")
                prog.transient(dialog)
                prog.resizable(False, False)
                body_box = ttk.Frame(prog, padding=14)
                body_box.pack(fill=tk.BOTH, expand=True)
                prog_label = ttk.Label(body_box, text=state["message"], width=44, justify=tk.LEFT)
                prog_label.pack(anchor=tk.W)
                bar = ttk.Progressbar(body_box, length=320, mode="determinate", maximum=1, value=0)
                bar.pack(fill=tk.X, pady=(8, 8))

                def _cancel():
                    state["cancel"] = True
                    prog_label.config(text="正在取消…")

                ttk.Button(body_box, text="取消", command=_cancel).pack(anchor=tk.E)
                prog.protocol("WM_DELETE_WINDOW", _cancel)
                prog.update_idletasks()
                try:
                    px = dialog.winfo_rootx() + (dialog.winfo_width() - prog.winfo_reqwidth()) // 2
                    py = dialog.winfo_rooty() + (dialog.winfo_height() - prog.winfo_reqheight()) // 3
                    prog.geometry(f"+{max(0, px)}+{max(0, py)}")
                except tk.TclError:
                    pass
                prog.grab_set()
                transcript["running"] = True

                def _progress(done: int, total: int, message: str):
                    if message:
                        state["message"] = message
                    state["ratio"] = (done / total) if total else 0.0

                def _work():
                    try:
                        state["path"] = media_transcript.transcribe_media_with_timestamps(
                            attachment,
                            engine=engine,
                            pid=pid,
                            language=language,
                            out_dir=out_dir,
                            progress=_progress,
                            cancelled=lambda: state["cancel"],
                            notes=state["notes"],
                            manual_llm=bridge.call,
                        )
                    except InterruptedError:
                        state["error"] = "cancelled"
                    except Exception as exc:  # noqa: BLE001
                        state["error"] = str(exc) or type(exc).__name__
                    state["done"] = True

                def _finish():
                    transcript["running"] = False
                    try:
                        prog.grab_release()
                        prog.destroy()
                    except tk.TclError:
                        pass
                    try:
                        dialog.grab_set()
                    except tk.TclError:
                        pass
                    if state["error"] == "cancelled":
                        hint.config(text="已取消转录。媒体还在剪贴板里")
                        return
                    if state["error"]:
                        hint.config(text="转录失败。媒体还在剪贴板里")
                        messagebox.showerror("转录", state["error"], parent=dialog)
                        return
                    transcript["path"] = state["path"]
                    if state["notes"]:
                        messagebox.showwarning(
                            "转录：有一部分没做好",
                            "文字稿已经写出来了，但是：\n\n" + "\n".join(state["notes"]),
                            parent=dialog,
                        )
                    if self._copy_path_to_clipboard(state["path"]):
                        hint.config(text=f"转录文字已拷到剪贴板：{os.path.basename(state['path'])}")
                        messagebox.showinfo(
                            "转录",
                            "转好了。剪贴板里现在是带时间戳的文字文件：\n"
                            + os.path.basename(state["path"]),
                            parent=dialog,
                        )
                    else:
                        hint.config(text="转录好了，但文字文件没能拷进剪贴板")

                def _poll():
                    try:
                        if not prog.winfo_exists():
                            return
                        prog_label.config(text=state["message"])
                        bar.config(value=float(state.get("ratio", 0.0)))
                    except tk.TclError:
                        return
                    if bridge.pending():
                        def _before_manual(what):
                            state["message"] = f"自动调用没成功（{what}），请在手动窗口里处理…"
                            try:
                                prog_label.config(text=state["message"])
                                prog.grab_release()
                            except tk.TclError:
                                pass

                        def _after_manual():
                            try:
                                prog.grab_set()
                            except tk.TclError:
                                pass

                        bridge.serve(_before_manual, _after_manual)
                    if state["done"]:
                        _finish()
                        return
                    dialog.after(200, _poll)

                threading.Thread(target=_work, daemon=True).start()
                dialog.after(200, _poll)

            def _offer_transcribe():
                if transcript["running"]:
                    return
                if not messagebox.askyesno(
                    "转录",
                    "媒体已经拷到剪贴板了。\n\n要不要进一步把里面的声音转成文字？\n"
                    "文字每一句前面带时间戳（精确到 0.1 秒）。转好以后，剪贴板里的内容会换成这份文字文件。",
                    parent=dialog,
                ):
                    return
                done_path = transcript.get("path") or ""
                if done_path and os.path.isfile(done_path):
                    if self._copy_path_to_clipboard(done_path):
                        hint.config(text=f"转录文字已拷到剪贴板：{os.path.basename(done_path)}")
                    return
                _run_transcribe()

            def _copy_attachment():
                if file_kind in ("audio", "video"):
                    from utility import media_transcript

                    existing = media_transcript.find_transcript_for_media(attachment)
                    if existing:
                        # 已经有文字稿：让用户选拷媒体还是拷文字稿，不再问要不要转录。
                        choice = media_transcript.ask_copy_choice(
                            dialog, os.path.basename(attachment), os.path.basename(existing)
                        )
                        if not choice:
                            return
                        target = existing if choice == "transcript" else attachment
                        if self._copy_path_to_clipboard(target):
                            what = "文字稿" if choice == "transcript" else "媒体"
                            hint.config(text=f"{what}已拷到剪贴板：{os.path.basename(target)}")
                        else:
                            hint.config(text="拷贝失败")
                        return
                if self._copy_path_to_clipboard(attachment):
                    hint.config(text="已拷到剪贴板。可以粘到别处")
                    if file_kind in ("audio", "video"):
                        dialog.after(30, _offer_transcribe)
                else:
                    hint.config(text="拷贝失败")

            click_wait = {"id": None}

            def _on_attachment_click(_event=None):
                if click_wait["id"] is not None:
                    try:
                        dialog.after_cancel(click_wait["id"])
                    except tk.TclError:
                        pass
                click_wait["id"] = dialog.after(280, _copy_attachment)

            def _on_attachment_double(_event=None):
                if click_wait["id"] is not None:
                    try:
                        dialog.after_cancel(click_wait["id"])
                    except tk.TclError:
                        pass
                    click_wait["id"] = None
                if file_kind == "pdf":
                    _copy_attachment()
                elif _attachment_playing():
                    _stop_attachment()
                else:
                    _start_attachment()
                return "break"

            for widget in (input_box, info, hint, pic):
                widget.bind("<Button-1>", _on_attachment_click)
                widget.bind("<Double-Button-1>", _on_attachment_double)
            dialog.bind("<Destroy>", _on_dialog_destroy, add="+")
            dialog._llm_dialog_photo_ref = photo_ref

            reply_box = ttk.LabelFrame(right_col, text="返回的图（双击从剪贴板粘贴）", padding=8)
            reply_box.grid(row=1, column=0, sticky="nsew")
            reply_hint = ttk.Label(reply_box, text="双击从剪贴板粘贴", font=("TkDefaultFont", 8))
            reply_hint.pack(anchor=tk.W, pady=(0, 4))
            reply_hit = tk.Frame(reply_box, height=160)
            reply_hit.pack(fill=tk.BOTH, expand=True)
            reply_pic = ttk.Label(reply_hit)
            reply_pic.pack(anchor=tk.CENTER, expand=True, fill=tk.BOTH)

            def paste_response_image(_event=None, img=None):
                if img is None:
                    img = self._image_from_clipboard()
                if img is None:
                    reply_hint.config(text="剪贴板里没有图片")
                    return "break"
                response_image[0] = img
                thumb = img.copy()
                thumb.thumbnail((400, 220), Image.Resampling.LANCZOS)
                if thumb.mode not in ("RGB", "RGBA"):
                    thumb = thumb.convert("RGBA")
                photo = ImageTk.PhotoImage(thumb)
                photo_ref.append(photo)
                reply_pic.configure(image=photo)
                reply_hint.config(text="已贴上返回的图")
                return "break"

            for widget in (reply_box, reply_hint, reply_hit, reply_pic):
                widget.bind("<Double-Button-1>", paste_response_image)
            paste_image_handler[0] = paste_response_image
        elif is_image_mode:
            right_col.rowconfigure(0, weight=2)
            right_col.rowconfigure(1, weight=1)
            input_box = ttk.LabelFrame(right_col, text="图片（双击复制这一张）", padding=8)
            input_box.grid(row=0, column=0, sticky="nsew", pady=(0, 6))
            input_box.columnconfigure(0, weight=1)
            photo_ref = []
            thumb_h = {1: 420, 2: 200, 3: 130, 4: 95, 5: 75}.get(len(image_paths), 75)
            for index, path in enumerate(image_paths):
                input_box.rowconfigure(index, weight=1)
                slot = ttk.Frame(input_box)
                slot.grid(row=index, column=0, sticky="nsew", pady=4)
                ttk.Label(slot, text=os.path.basename(path), font=("TkDefaultFont", 9, "bold")).pack(anchor=tk.W)
                try:
                    pil_img = Image.open(path)
                    pil_img.thumbnail((400, thumb_h), Image.Resampling.LANCZOS)
                    photo = ImageTk.PhotoImage(pil_img)
                    photo_ref.append(photo)
                    image_label = ttk.Label(slot, image=photo)
                    image_label.pack(anchor=tk.CENTER, expand=True)
                    image_label.bind(
                        "<Double-Button-1>",
                        lambda _e, one=path: self._copy_image_to_clipboard(one),
                    )
                except Exception as exc:
                    ttk.Label(slot, text=f"无法加载图片: {exc}").pack(anchor=tk.W)

            reply_box = ttk.LabelFrame(right_col, text="返回的图（双击从剪贴板粘贴）", padding=8)
            reply_box.grid(row=1, column=0, sticky="nsew")
            reply_hint = ttk.Label(reply_box, text="双击从剪贴板粘贴", font=("TkDefaultFont", 8))
            reply_hint.pack(anchor=tk.W, pady=(0, 4))
            reply_hit = tk.Frame(reply_box, height=160)
            reply_hit.pack(fill=tk.BOTH, expand=True)
            reply_pic = ttk.Label(reply_hit)
            reply_pic.pack(anchor=tk.CENTER, expand=True, fill=tk.BOTH)

            def paste_response_image(_event=None, img=None):
                if img is None:
                    img = self._image_from_clipboard()
                if img is None:
                    reply_hint.config(text="剪贴板里没有图片")
                    return "break"
                response_image[0] = img
                thumb = img.copy()
                thumb.thumbnail((400, 220), Image.Resampling.LANCZOS)
                if thumb.mode not in ("RGB", "RGBA"):
                    thumb = thumb.convert("RGBA")
                photo = ImageTk.PhotoImage(thumb)
                photo_ref.append(photo)
                reply_pic.configure(image=photo)
                reply_hint.config(text="已贴上返回的图")
                return "break"

            for widget in (reply_box, reply_hint, reply_hit, reply_pic):
                widget.bind("<Double-Button-1>", paste_response_image)
            dialog._llm_dialog_photo_ref = photo_ref
            paste_image_handler[0] = paste_response_image
        else:
            prompt_box = ttk.LabelFrame(right_col, text="User Prompt", padding=8)
            prompt_box.grid(row=0, column=0, sticky="nsew")
            right_col.rowconfigure(0, weight=1)
            prompt_box.columnconfigure(0, weight=1)
            prompt_box.rowconfigure(1, weight=1)
            ttk.Label(prompt_box, text="User Prompt:", font=("TkDefaultFont", 9, "bold")).grid(
                row=0, column=0, sticky="w", pady=(0, 4)
            )
            user_text = scrolledtext.ScrolledText(prompt_box, wrap=tk.WORD, height=20)
            user_text.grid(row=1, column=0, sticky="nsew")
            if isinstance(user_prompt, str):
                user_text.insert("1.0", user_prompt)

            # 纯文字窗口也能贴回一张图（与图片模式同样的「返回的图」区）。
            right_col.rowconfigure(0, weight=3)
            right_col.rowconfigure(1, weight=1)
            prompt_box.grid_configure(pady=(0, 6))
            photo_ref = []
            reply_box = ttk.LabelFrame(right_col, text="返回的图（双击或 Ctrl+V 从剪贴板粘贴）", padding=8)
            reply_box.grid(row=1, column=0, sticky="nsew")
            reply_hint = ttk.Label(reply_box, text="双击从剪贴板粘贴", font=("TkDefaultFont", 8))
            reply_hint.pack(anchor=tk.W, pady=(0, 4))
            reply_hit = tk.Frame(reply_box, height=120)
            reply_hit.pack(fill=tk.BOTH, expand=True)
            reply_pic = ttk.Label(reply_hit)
            reply_pic.pack(anchor=tk.CENTER, expand=True, fill=tk.BOTH)

            def paste_response_image(_event=None, img=None):
                if img is None:
                    img = self._image_from_clipboard()
                if img is None:
                    reply_hint.config(text="剪贴板里没有图片")
                    return "break"
                response_image[0] = img
                thumb = img.copy()
                thumb.thumbnail((400, 220), Image.Resampling.LANCZOS)
                if thumb.mode not in ("RGB", "RGBA"):
                    thumb = thumb.convert("RGBA")
                photo = ImageTk.PhotoImage(thumb)
                photo_ref.append(photo)
                reply_pic.configure(image=photo)
                reply_hint.config(text="已贴上返回的图")
                return "break"

            for widget in (reply_box, reply_hint, reply_hit, reply_pic):
                widget.bind("<Double-Button-1>", paste_response_image)
            dialog._llm_dialog_photo_ref = photo_ref
            paste_image_handler[0] = paste_response_image

        def _clipboard_has_text() -> bool:
            try:
                return bool((dialog.clipboard_get() or "").strip())
            except tk.TclError:
                return False

        def on_ctrl_v_image(_event=None):
            """Ctrl+V：剪贴板里是图片（没有文字）时贴到「返回的图」区；有文字时照常贴文字。

            绑定在对话框（toplevel 绑定标签）上，文本框自己的粘贴先执行；剪贴板只有图时那一步什么也不贴。
            """
            handler = paste_image_handler[0]
            if handler is None or _clipboard_has_text():
                return None
            if self._image_from_clipboard() is None:
                return None
            handler()
            return "break"

        dialog.bind("<Control-v>", on_ctrl_v_image, add="+")
        dialog.bind("<Control-V>", on_ctrl_v_image, add="+")

        def on_response_double_click_paste(_event):
            try:
                clipboard_content = file_util.safe_clipboard_json_copy(dialog.clipboard_get())
                if clipboard_content:
                    try:
                        sel_start = response_text.index(tk.SEL_FIRST)
                        sel_end = response_text.index(tk.SEL_LAST)
                        response_text.delete(sel_start, sel_end)
                        response_text.insert(sel_start, clipboard_content)
                    except tk.TclError:
                        response_text.insert(response_text.index(tk.INSERT), clipboard_content)
            except tk.TclError:
                pass

        response_text.bind('<Double-Button-1>', on_response_double_click_paste)

        result_model = [None]
        result_response = [None]
        cli_cancel = [False]
        studio_collected = []

        def get_request_copy_content() -> str:
            content = system_text.get('1.0', tk.END).strip()
            if is_image_mode and user_text is not None:
                ut = user_text.get("1.0", tk.END).strip()
                if ut:
                    content += "\n\n----- user-prompt ----\n\n" + ut
            elif not is_image_mode and user_text is not None:
                content += " \n\n ----- user-promt ----\n\n" + user_text.get('1.0', tk.END).strip()
            return content

        def update_response_visibility():
            if selected_model.get() == MANUAL:
                response_frame.grid(row=response_row, column=0, sticky="nsew", pady=(0, 6))
            else:
                response_frame.grid_remove()

        def sync_model_status(*_):
            model_status.config(text=f"当前模型: {selected_model.get()}")

        def on_model_changed(*_):
            update_response_visibility()
            sync_model_status()

        selected_model.trace("w", on_model_changed)
        on_model_changed()

        manual_since = [time.time()]  # 窗口打开 / CLI自动 开始的时间：手动下载的视频要比它新
        continue_since = time.time() - CONTINUE_GRACE_S  # t484u:「继续」只认窗口打开之后下好的文件

        def _newest_download_video():
            """working 和 Windows「下载」里最新的视频（mp4/webm/mov）。优先取 manual_since 之后的；没有就取最新的。
            返回 (路径, 是否是这次之后下载的)；一个都没有返回 ("", False)。"""
            folders = [config.WORKING_DIR, os.path.join(os.path.expanduser("~"), "Downloads")]
            files = []
            for folder in folders:
                try:
                    files.extend(
                        os.path.join(folder, n) for n in os.listdir(folder)
                        if n.lower().endswith((".mp4", ".webm", ".mov"))
                    )
                except OSError:
                    continue
            files = [f for f in files if os.path.isfile(f) and os.path.getsize(f) > 10_000]
            if not files:
                return "", False
            newest = max(files, key=os.path.getmtime)
            return newest, os.path.getmtime(newest) >= manual_since[0] - 5

        def _manual_video_on_ok() -> bool:
            """CLI自动 没成功、按「确定」：拿 working 或 Windows「下载」里最新的视频，不在 working 里就移过去。"""
            path, fresh = _newest_download_video()
            if not path:
                cli_status.config(text="working 和「下载」里都没有视频（mp4/webm/mov）。请先把视频下载下来，或用「选视频文件…」。",
                                  foreground="#c00000")
                return False
            if not fresh:
                cli_status.config(text=f"「下载」里没有这次之后的新视频，用最新的一个：{os.path.basename(path)}", foreground="#b36b00")
            else:
                cli_status.config(text=f"用「下载」里的视频：{os.path.basename(path)}", foreground="#1f7f1f")
            dialog.update_idletasks()
            target = path
            dest_dir = file_dest_dir or config.WORKING_DIR
            if os.path.normcase(os.path.dirname(os.path.abspath(path))) != os.path.normcase(os.path.abspath(dest_dir)):
                try:
                    import shutil

                    os.makedirs(dest_dir, exist_ok=True)
                    base, ext = os.path.splitext(os.path.basename(path))
                    target = os.path.join(dest_dir, base + ext)
                    n = 1
                    while os.path.exists(target):
                        target = os.path.join(dest_dir, f"{base}_{n}{ext}")
                        n += 1
                    shutil.move(path, target)
                except OSError as exc:
                    print(f"⚠️ 移动到 working 失败，直接用原文件：{exc}")
                    target = path
            print(f"[手动结果] 视频：{path} -> {target}")
            _finish_with_file(target)
            return True

        def on_ok():
            model = selected_model.get()
            if model == MANUAL and not cli_busy[0]:
                typed = response_text.get("1.0", tk.END).strip()
                # 视频：没贴文字时，从「下载」里取最新视频，走和自动成功一样的文件结果
                if cli_kind == "video" and not typed and response_image[0] is None:
                    _manual_video_on_ok()
                    return
                # 图片：「返回的图」还空着、也没贴文字 → 从剪贴板取图；取不到就提示并留着窗口
                if (paste_image_handler[0] is not None and response_image[0] is None and not typed
                        and (image_paths or cli_kind == TEXT_IMAGE_CLI_KIND)):
                    img = self._image_from_clipboard()
                    if img is None:
                        try:
                            cli_status.config(text="没有结果图：请把处理好的图复制到剪贴板（或贴到「返回的图」）再按确定。", foreground="#c00000")
                        except tk.TclError:
                            pass
                        return
                    paste_image_handler[0](img=img)
            result_model[0] = model
            if model == MANUAL:
                text = response_text.get("1.0", tk.END).strip()
                if response_image[0] is not None:
                    result_response[0] = response_image[0]
                else:
                    result_response[0] = text
                dialog.clipboard_clear()
                dialog.clipboard_append(get_request_copy_content())
                dialog.update()
            else:
                result_response[0] = None
            self._last_dialog_cancelled = False
            dialog.destroy()

        def on_cancel():
            cli_cancel[0] = True
            if studio_collected:
                # 第一次已完成：取消第二次，仍交回已有结果。
                result_model[0] = MANUAL
                result_response[0] = FileResult(studio_collected[-1], paths=list(studio_collected))
                self._last_dialog_cancelled = False
            else:
                self._last_dialog_cancelled = True
                result_model[0] = MANUAL
                result_response[0] = None
            dialog.destroy()

        def on_copy():
            dialog.clipboard_clear()
            dialog.clipboard_append(get_request_copy_content())
            dialog.update()

        # ---- CLI自动：通过 CDP 驱动 Chrome 里的 Grok，自动完成这次手动来回（utility/grok_cdp.py）----
        # ``extra``：不进提示词的参数（如 {"duration": "10s", "resolution": "720p"}），交给 CLI自动；只读显示。
        extra_params = dict(extra) if isinstance(extra, dict) else {}
        shown_params = {k: v for k, v in extra_params.items()
                        if k not in ("image_backend", "video_backend", "orientation", "text_backend", "portrait_refs", "chrome_account",
                                     "comfy_backend", "comfy_negative", "comfy_size", "comfy_init_denoise", "qn_quality_restyle")
                        + CONTINUE_EXTRA_KEYS
                        and v not in (None, "")}
        if shown_params:
            ttk.Label(
                model_frame,
                text="参数: " + " · ".join(str(v) for v in shown_params.values()),
                font=("TkDefaultFont", 9),
                foreground="gray35",
            ).pack(anchor=tk.W, pady=(2, 0))
        if str(extra_params.get("comfy_negative") or "").strip():  # t356u: ComfyUI 反向提示词（只读显示）
            ttk.Label(
                model_frame,
                text="反向提示词（ComfyUI）: " + str(extra_params.get("comfy_negative"))[:300],
                font=("TkDefaultFont", 9),
                foreground="gray35",
                wraplength=720,
                justify=tk.LEFT,
            ).pack(anchor=tk.W, pady=(2, 0))
        if str(extra_params.get("text_backend") or "").strip():
            ttk.Label(
                model_frame,
                text="文字生成：" + ("Gemini" if str(extra_params.get("text_backend")).strip().lower() == "gemini" else "Grok"),
                font=("TkDefaultFont", 9),
                foreground="gray35",
            ).pack(anchor=tk.W, pady=(2, 0))
        # t132u: 图片 / 视频：下面这一行选 Grok / Gemini（重试时用它）；文字 / NotebookLM：这一行灰掉。
        _bk_key = "image_backend" if win_mode == "image" else "video_backend"
        def _init_backend(raw: str) -> str:
            b = str(raw or "").strip().lower()
            if win_mode == "image":
                # t229u / t234u: 图片可选 grok / gemini / ComfyUI（2026-12-08: qn / seedvr2 / qn_seedvr2；旧 moss = seedvr2）
                from .sd_image_processor import comfy_image_backend

                return "gemini" if b == "gemini" else (comfy_image_backend(b) or "grok")
            if b == "gemini":
                return "gemini"
            return __import__("config").minimax_variant_key(b) or "grok"
        video_backend_var = tk.StringVar(
            master=dialog,
            value=_init_backend(extra_params.get(_bk_key)),
        )
        backend_radios = []
        if not manual_only:
            vb_row = ttk.Frame(model_frame)
            vb_row.pack(anchor=tk.W, pady=(2, 0))
            ttk.Label(vb_row, text=("图片生成：" if win_mode == "image" else "视频生成：")).pack(side=tk.LEFT)
            _bk_opts = (("grok", "Grok"), ("gemini", "Gemini"))
            if win_mode == "image":
                # t229u/t234u: ComfyUI（ASUS2060）；2026-12-08: Qwen 2511 / SeedVR2 / Qwen + SeedVR2
                _bk_opts += (("qn", "Qwen"), ("seedvr2", "SeedVR2"), ("qn_seedvr2", "Qwen+SeedVR2"))
            if cli_kind == "video":
                import config as _cfgv  # t188u: 两台 ComfyUI：MiniMax 5070Ti / MiniMax 5060（t194u）

                _bk_opts += _cfgv.minimax_backend_options()  # t190u: 加「MiniMax 双机」
            for _v, _t in _bk_opts:
                _rb = ttk.Radiobutton(vb_row, text=_t, value=_v, variable=video_backend_var)
                _rb.pack(side=tk.LEFT, padx=(0, 4))
                backend_radios.append(_rb)
            if win_mode not in ("image", "video"):
                for _rb in backend_radios:
                    _rb.state(["disabled"])
            if win_mode in ("image", "video", "notebook", "file"):
                for _mid, _b in model_btns:
                    if _mid != MANUAL or win_mode == "notebook":
                        _b.state(["disabled"])
            _orient = str(extra_params.get("orientation") or "").strip().lower() if cli_kind == "video" else ""
            if _orient:
                ttk.Label(
                    vb_row, text="  方向：" + ("纵向 9:16" if _orient == "portrait" else "横向 16:9"),
                    foreground="gray35",
                ).pack(side=tk.LEFT, padx=(8, 0))
        cli_status = ttk.Label(model_frame, text="", font=("TkDefaultFont", 9), foreground="#1f5fbf")
        cli_status.pack(anchor=tk.W, pady=(2, 0))
        cli_busy = [False]
        retry_btn_ref = [None]
        cli_btn_ref = [None]

        cli_queue: queue.Queue = queue.Queue()

        def _cli_ui(fn):
            """后台线程改界面一律交给主线程：只放进队列，由主线程定时取出来执行。
            （后台线程直接调 dialog.after 在主线程不在 mainloop 时会失败。）"""
            cli_queue.put(fn)

        def _cli_drain():
            try:
                if not dialog.winfo_exists():
                    return
            except tk.TclError:
                return
            while True:
                try:
                    fn = cli_queue.get_nowait()
                except queue.Empty:
                    break
                try:
                    fn()
                except tk.TclError:
                    pass
                try:
                    if not dialog.winfo_exists():
                        return
                except tk.TclError:
                    return
            dialog.after(100, _cli_drain)

        dialog.after(100, _cli_drain)

        def _cli_set_status(text, color="#1f5fbf"):
            _cli_ui(lambda: cli_status.config(text=text, foreground=color))

        def _cli_done_ui():
            cli_busy[0] = False
            _busy_widgets(False)

        def _busy_widgets(busy: bool) -> None:
            """跑的时候：CLI自动 / 重试 / 能用的模型按钮 / 后端选择都灰掉；跑完恢复（按窗口用途）。"""
            flag = ["disabled"] if busy else ["!disabled"]
            for b in (cli_btn_ref[0], retry_btn_ref[0]):
                if b is not None:
                    b.state(flag)
            if win_mode in ("image", "video"):
                for rb in backend_radios:
                    rb.state(flag)
            if win_mode == "text":
                for _mid, mb in model_btns:
                    mb.state(flag)

        def _prompt_pair():
            sys_p = system_text.get("1.0", tk.END).strip()
            usr_p = user_text.get("1.0", tk.END).strip() if user_text is not None else ""
            return sys_p, (usr_p or "Continue.")

        def _run_chosen_api(mid: str) -> None:
            """文字窗口里点了 Strata / Gemini / DeepSeek：就在这个窗口用这个模型生成，回答写进响应。"""
            label = {STRATA: "Strata", GEMINI: "Gemini", DEEPSEEK: "DeepSeek"}.get(mid, mid)
            sys_p, usr_p = _prompt_pair()
            selected_model.set(mid)
            cli_busy[0] = True
            _busy_widgets(True)
            cli_status.config(text=f"正在用 {label} 生成 …", foreground="#1f5fbf")

            def _work():
                try:
                    messages = [
                        self.create_message("system", sys_p),
                        self.create_message("user", usr_p),
                    ]
                    answer = self.parse_response(self._chat_completions(mid, messages))
                    if not isinstance(answer, str) or not answer.strip():
                        raise RuntimeError(f"{label} 返回了空回答")

                    def _apply():
                        _cli_done_ui()
                        response_text.delete("1.0", tk.END)
                        response_text.insert("1.0", answer.strip())
                        cli_status.config(text=f"{label} 完成", foreground="#1f7f1f")
                        selected_model.set(MANUAL)
                        on_ok()

                    _cli_ui(_apply)
                except Exception as exc:  # noqa: BLE001
                    msg = f"{label} 失败：{exc}"
                    print(f"❌ {msg}")

                    def _fail():
                        _cli_done_ui()
                        selected_model.set(MANUAL)
                        cli_status.config(text=msg + "。可以换一个模型，或自己粘贴回答。", foreground="#c00000")

                    _cli_ui(_fail)

            threading.Thread(target=_work, name="llm-manual-api", daemon=True).start()

        def _on_model_btn(mid: str) -> None:
            """t132u: 文字窗口里点模型 = 用这个模型生成；其他用途时模型按钮是灰的（Manual 除外）。"""
            if cli_busy[0]:
                return
            cli_status.config(text="", foreground="#1f5fbf")
            if mid == MANUAL:
                selected_model.set(MANUAL)
                return
            if mid.startswith("web:"):
                if win_mode != "text":
                    return
                on_cli_auto(mid.split(":", 1)[1])
                return
            if win_mode != "text":
                return
            _run_chosen_api(mid)

        def _auto_files_ok(backend: str = "") -> bool:
            """t272: 没有文件附件 = 可以自动；PDF 附件只有 Gemini 网页能自动（上传 PDF 再问）；音频 / 视频 / Grok 带文件仍手动。"""
            return cli_auto_allows_file(file_kind, backend or str(extra_params.get("text_backend") or ""), win_mode)

        def on_cli_auto(text_backend_override: str = ""):
            """有图：Grok Imagine 以图生图，结果进「返回的图」。没图：grok.com 对话，结果进「响应」。然后点完成。
            失败时只显示错误，窗口照旧可以手动粘贴。"""
            if cli_busy[0]:
                return
            if not _auto_files_ok(text_backend_override):
                cli_status.config(
                    text=("CLI自动 的 PDF 只支持 Gemini（Grok 网页不能上传文件），请选 Gemini 或手动操作"
                          if file_kind == "pdf" else "CLI自动 不支持音频 / 视频附件，请手动操作"),
                    foreground="#c00000",
                )
                return
            prompt = get_request_copy_content()
            image_path = image_paths[0] if image_paths else ""
            selected_model.set(MANUAL)
            cli_busy[0] = True
            _busy_widgets(True)
            cli_status.config(text="CLI自动 开始 …", foreground="#1f5fbf")
            manual_since[0] = time.time()
            video_backend = video_backend_var.get()  # 主线程里取，后台线程不碰 Tk 变量
            text_backend_now = (text_backend_override or str(extra_params.get("text_backend") or "")).strip().lower()

            def _work():
                try:
                    from . import grok_cdp

                    if cli_kind in STUDIO_CLI_KINDS:
                        from . import notebooklm_cdp
                        from utility.program_media import (
                            run_sequential_generations,
                            settle_generated_file,
                            studio_times_from_extra,
                        )

                        times = studio_times_from_extra(extra_params)

                        def _one_studio(index: int) -> str:
                            _cli_set_status(f"第 {index + 1}/{times} 次生成 …")
                            studio_file = notebooklm_cdp.make_studio(
                                cli_kind, prompt, dest_dir=file_dest_dir or "", status=_cli_set_status,
                                extra=extra_params,
                            )
                            settled = settle_generated_file(studio_file, file_dest_dir or "")
                            studio_collected.append(settled)
                            return settled

                        def _studio_status(n, total, ev):
                            if ev == "start":
                                _cli_set_status(f"第 {n}/{total} 次生成 …")
                            elif ev == "done":
                                _cli_set_status(f"第 {n}/{total} 次已完成")

                        paths, studio_err, studio_cancelled = run_sequential_generations(
                            _one_studio,
                            times,
                            should_cancel=lambda: bool(cli_cancel[0]),
                            on_status=_studio_status,
                        )

                        def _apply_studio_file():
                            try:
                                if paths:
                                    note = ""
                                    if studio_err:
                                        note = f"（后续失败：{studio_err}，已保留已完成的结果）"
                                    elif studio_cancelled and times > 1:
                                        note = "（已取消后续生成，保留已完成的结果）"
                                    names = "、".join(os.path.basename(p) for p in paths)
                                    cli_status.config(
                                        text=f"CLI自动 完成：{names}{note}",
                                        foreground="#1f7f1f",
                                    )
                            except tk.TclError:
                                pass
                            try:
                                _cli_done_ui()
                            except tk.TclError:
                                pass
                            if paths:
                                _finish_with_files(paths)
                                return
                            if studio_cancelled:
                                return
                            raise studio_err or RuntimeError("生成结果是空的")

                        if not paths and studio_err:
                            raise studio_err
                        _cli_ui(_apply_studio_file)
                    elif cli_kind == SUNO_CLI_KIND:
                        # t471u: Suno：9222 Chrome 里的 suno.com/create（ocreativeteen 账户）贴提示 → Create → 等 2 个 → 下载
                        from . import suno_cdp

                        suno_prompt = suno_prompt_text(prompt)
                        suno_only = bool(extra_params.get("suno_download_only"))  # t472u: 不生成，只下载最新 2 个
                        _cli_set_status(f"CLI自动：Suno {suno_cdp.MODE_LABELS[suno_cdp.normalize_mode(extra_params.get('suno_mode'))]}"
                                        + ("（只下载）" if suno_only else "") + " …")
                        # t472u: 下到 Windows「下载」文件夹（Suno 给的名字），音效窗口再拷进项目 media 改名
                        suno_paths = suno_cdp.make_sounds(
                            suno_prompt, suno_cdp.downloads_dir(), status=_cli_set_status,
                            mode=str(extra_params.get("suno_mode") or suno_cdp.DEFAULT_MODE),
                            download_only=suno_only,
                        )

                        def _apply_suno():
                            try:
                                _cli_done_ui()
                                cli_status.config(
                                    text="CLI自动 完成：" + "、".join(os.path.basename(p) for p in suno_paths),
                                    foreground="#1f7f1f",
                                )
                            except tk.TclError:
                                pass
                            _finish_with_files(suno_paths)

                        _cli_ui(_apply_suno)
                    elif cli_kind == "video":
                        if not image_path:
                            raise RuntimeError("生成视频需要一张起始图")
                        if str(video_backend).startswith("minimax"):
                            # t152u: 另一台机器上的 ComfyUI 跑 MiniMax H3：同样的提示词 + 起始图；长边 1024，按方向；
                            # 每次（含重试）新的随机 seed。下载到和 Grok / Gemini 视频同一个目录，交给同一个「完成」流程。
                            # 逻辑在 minimax_dual.minimax_generate（单场和双机全集共用）；双机按场轮流，拆开的几段留在同一台
                            from . import minimax_dual as _mmd

                            mp4 = _mmd.minimax_generate(
                                prompt, image_path, image_paths, extra_params,
                                file_dest_dir or config.WORKING_DIR,
                                video_backend, status=_cli_set_status,
                            )
                        elif video_backend == "gemini":
                            from . import gemini_cdp

                            _cli_set_status("CLI自动：Gemini 生成视频 …")
                            mp4 = gemini_cdp.make_video(
                                prompt, image_path, dest_dir=file_dest_dir or "", status=_cli_set_status,
                                orientation=str(extra_params.get("orientation") or "landscape"),
                            )
                        else:
                            # t123u: 有人物形象图时：场景图 + 形象图（按说话人顺序）一起贴进 Grok
                            n_refs = int(extra_params.get("portrait_refs") or 0)
                            grok_imgs = list(image_paths[: 1 + n_refs]) if n_refs > 0 else image_path
                            mp4 = grok_cdp.make_video(
                                prompt, grok_imgs, dest_dir=file_dest_dir or "", status=_cli_set_status,
                                resolution=str(extra_params.get("resolution") or "720p"),
                                duration=str(extra_params.get("duration") or "10s"),  # t209u
                                aspect=grok_cdp.aspect_for_size(  # t491u: 宽高比跟项目画面大小
                                    str(extra_params.get("video_size") or ""),
                                    str(extra_params.get("orientation") or "landscape")),
                            )

                        def _apply_file():
                            _cli_done_ui()
                            cli_status.config(text=f"CLI自动 完成：{os.path.basename(mp4)}", foreground="#1f7f1f")
                            _finish_with_file(mp4)

                        _cli_ui(_apply_file)
                    elif image_path or cli_kind == TEXT_IMAGE_CLI_KIND:
                        # 全部输入图按顺序贴（第一张基础图，后面是人物参考图）。t280: 文生图时一张都没有。
                        use_gemini = video_backend == "gemini"  # t132u: 下面一行选的后端（初值来自 image_backend）
                        # 2026-12-08: ComfyUI 后端 qn（Qwen 2511）/ seedvr2 / qn_seedvr2；旧 moss = seedvr2
                        from .sd_image_processor import COMFY_IMAGE_BACKEND_LABELS, comfy_image_backend

                        comfy_b = comfy_image_backend(video_backend)
                        use_qn = bool(comfy_b)
                        who = (
                            COMFY_IMAGE_BACKEND_LABELS[comfy_b] if comfy_b else
                            ("Gemini" if use_gemini else "Grok Imagine")
                        )
                        if not image_paths and use_qn:
                            raise RuntimeError(f"{who} 只能以图生图；文生图请选 Grok / Gemini，或手动把图贴进「返回的图」")
                        _cli_set_status(f"CLI自动：{who} 图生图（{len(image_paths)} 张）…" if image_paths
                                        else f"CLI自动：{who} 文生图 …")
                        print(f"[CLI自动] 发给 {who} 的图（{len(image_paths)} 张）: " + " | ".join(
                            f"{k}={os.path.basename(str(p))}" for k, p in enumerate(image_paths, 1)))
                        # t356u: 图片修改给 MOSS / QN 时已写好 ComfyUI 专用提示 + 反向提示 + 画布（extra 里 comfy_*），
                        # 原样送出（不再改写）；在窗口里换了别的 ComfyUI 后端也照用；没有就走后备改写。
                        _cf = {}
                        if use_qn and comfy_image_backend(extra_params.get("comfy_backend")):
                            _sz = extra_params.get("comfy_size") or ()
                            _cf = {"negative": extra_params.get("comfy_negative"), "adapt": False,
                                   "width": _sz[0] if len(_sz) == 2 else None,
                                   "height": _sz[1] if len(_sz) == 2 else None}
                            if extra_params.get("comfy_init_denoise") is not None:  # t377u: 提高分辨率
                                _cf["init_denoise"] = extra_params.get("comfy_init_denoise")
                        if use_qn:
                            from .sd_image_processor import generate_image_comfy
                            if extra_params.get("qn_quality_restyle") and comfy_b in ("qn", "qn_seedvr2"):
                                _cf["quality_restyle"] = True
                            img = generate_image_comfy(comfy_b, prompt, list(image_paths), status=_cli_set_status, **_cf)
                        else:
                            from . import chrome_account

                            acct = str(extra_params.get("chrome_account") or "")  # t129u: Chrome 账户（profile）
                            with chrome_account.use(acct):
                                if use_gemini:
                                    from . import gemini_cdp
                                    if image_paths:
                                        img = gemini_cdp.make_image(prompt, list(image_paths), status=_cli_set_status)
                                    else:  # t280: 文生图
                                        img = gemini_cdp.make_image(prompt, [], status=_cli_set_status, allow_text=True)
                                elif not image_paths:
                                    img = grok_cdp.make_image_from_text(prompt, status=_cli_set_status)
                                else:
                                    img = grok_cdp.make_image(prompt, list(image_paths), status=_cli_set_status)

                        def _apply_image():
                            _cli_done_ui()
                            handler = paste_image_handler[0]
                            if handler is not None:
                                handler(img=img)
                            else:
                                response_image[0] = img
                            cli_status.config(text="CLI自动 完成", foreground="#1f7f1f")
                            on_ok()

                        _cli_ui(_apply_image)
                    else:
                        # t119u: 文字可选 Gemini 网页（extra["text_backend"] == "gemini"），默认 Grok
                        if text_backend_now == "gemini":
                            from . import gemini_cdp

                            if file_kind == "pdf":  # t272: 选中页的 PDF 整份发给 Gemini（提示词里写了一页一场、共 n 场）
                                _cli_set_status("CLI自动：Gemini 读 PDF 生成文字 …")
                                text = gemini_cdp.ask_text_with_file(prompt, attachment, status=_cli_set_status)
                            else:
                                _cli_set_status("CLI自动：Gemini 生成文字 …")
                                text = gemini_cdp.ask_text(prompt, status=_cli_set_status)
                            who_text = "Gemini"
                        else:
                            text = grok_cdp.ask_text(prompt, status=_cli_set_status)
                            who_text = "Grok"
                        if not (text or "").strip():
                            raise RuntimeError(f"{who_text} 返回了空回答")

                        def _apply_text():
                            _cli_done_ui()
                            content = file_util.safe_clipboard_json_copy(text) or text
                            response_text.delete("1.0", tk.END)
                            response_text.insert("1.0", content)
                            cli_status.config(text="CLI自动 完成", foreground="#1f7f1f")
                            on_ok()

                        _cli_ui(_apply_text)
                except Exception as exc:
                    msg = f"CLI自动 失败：{exc}（可以继续手动粘贴）"
                    print(f"❌ {msg}")

                    def _fail():
                        _cli_done_ui()
                        auto_state["failed"] = True
                        cli_status.config(text=msg, foreground="#c00000")
                        _raise_for_manual()

                    _cli_ui(_fail)

            acct_now = str(extra_params.get("chrome_account") or "")

            def _work_in_account():
                from . import chrome_account

                with chrome_account.use(acct_now):  # t131u: 视频 / 文字也用选的 Chrome 账户
                    _work()

            threading.Thread(target=_work_in_account, name="grok-cli-auto", daemon=True).start()

        def _finish_with_files(paths) -> None:
            """文件结果：关窗，返回 FileResult（paths 为生成顺序，字符串是最新一次）。"""
            items = [str(p) for p in (paths or []) if p]
            if not items:
                return
            if result_response[0] is None:
                result_model[0] = MANUAL
                result_response[0] = FileResult(items[-1], paths=items)
                self._last_dialog_cancelled = False
            try:
                dialog.clipboard_clear()
                dialog.clipboard_append(get_request_copy_content())
            except tk.TclError:
                pass
            try:
                if dialog.winfo_exists():
                    dialog.destroy()
            except tk.TclError:
                pass

        def _finish_with_file(path: str) -> None:
            """文件结果：关窗，返回 FileResult(path)。"""
            _finish_with_files([path] if path else [])

        def _result_filetypes():
            kinds = {
                "slides": [("PDF", "*.pdf"), ("PowerPoint", "*.pptx")],
                "infographic": [("图片", "*.png *.jpg *.jpeg *.webp")],
                "audio_overview": [("音频", "*.m4a *.mp3 *.wav *.aac *.ogg")],
                SUNO_CLI_KIND: [("音频", "*.mp3 *.m4a *.wav")],  # t471u
            }
            return kinds.get(cli_kind, [("视频", "*.mp4 *.mov *.webm")]) + [("所有文件", "*.*")]

        def _pick_result_file() -> None:
            from tkinter import filedialog

            picked = filedialog.askopenfilename(
                parent=dialog,
                title="选择生成好的视频",
                initialdir=(file_dest_dir or None),
                filetypes=_result_filetypes(),
            )
            if picked:
                _finish_with_file(picked)

        def _continue_status(text: str, color: str) -> None:
            try:
                cli_status.config(text=text, foreground=color)
                dialog.update_idletasks()
            except tk.TclError:
                pass

        def on_continue() -> None:
            """t484u:「继续」：自动那一步失败、人已经手动做完了，按这个窗口的用途接着走自动成功时的后续。

            文件类（Suno / 视频 / NotebookLM）：到「下载」等文件夹找窗口打开之后新下的文件（Suno 最新 2 个），
            需要时拷（不移）到 file_dest_dir，当作 CLI自动 的结果交回（调用方照旧拷进项目、改名、挂到场景）；
            图片类：剪贴板里的图贴进「返回的图」再按确定（调用方照旧保存）；文字类：和「确定」一样。
            找不到就红字提示，窗口留着。"""
            kind = continue_kind(cli_kind, win_mode)
            if kind == "files":
                plan = continue_plan(cli_kind, file_dest_dir or "", extra_params)
                exts_txt = "/".join(e.lstrip(".") for e in plan["exts"])
                try:
                    found = find_continue_files(plan["dirs"], plan["exts"], continue_since, plan["count"])
                except OSError as exc:
                    found = []
                    print(f"⚠️ 继续：找文件出错：{exc}")
                if not found:
                    msg = (f"继续：{'、'.join(plan['dirs']) or '「下载」'} 里没有这个窗口打开之后下好的 {exts_txt} 文件"
                           "（没下完的 .crdownload / .tmp 不算）。请先下载好再按「继续」，或用「选结果文件…」。")
                    print(f"❌ {msg}")
                    _continue_status(msg, "#c00000")
                    return
                try:
                    picked = copy_continue_files(found, plan["copy_to"])
                except OSError as exc:
                    msg = f"继续：拷到 {plan['copy_to']} 失败：{exc}"
                    print(f"❌ {msg}")
                    _continue_status(msg, "#c00000")
                    return
                note = "" if len(found) >= plan["count"] else f"（要 {plan['count']} 个，只找到 {len(found)} 个）"
                names = "、".join(os.path.basename(p) for p in found)
                print("[继续] 用下载好的文件：" + " | ".join(
                    f"{a}" + (f" -> {b}" if b != a else "") for a, b in zip(found, picked)) + note)
                _continue_status(f"继续：用 {names}{note}", "#1f7f1f")
                cli_cancel[0] = True  # 还在跑的自动不再往下做
                _finish_with_files(picked)
                return
            if kind == "image":
                img = self._image_from_clipboard()
                if img is not None:
                    handler = paste_image_handler[0]
                    if handler is not None:
                        handler(img=img)
                    else:
                        response_image[0] = img
                if response_image[0] is None:
                    msg = "继续：剪贴板里没有图片。请先把生成好的图复制到剪贴板，再按「继续」。"
                    print(f"❌ {msg}")
                    _continue_status(msg, "#c00000")
                    return
                print("[继续] 用剪贴板里的图" if img is not None else "[继续] 用已经贴上的返回图")
                _continue_status("继续：用剪贴板里的图" if img is not None else "继续：用已经贴上的返回图", "#1f7f1f")
                cli_cancel[0] = True
                selected_model.set(MANUAL)
                on_ok()
                return
            cli_cancel[0] = True
            on_ok()  # 文字：没有下载 / 后续，和「确定」一样交回窗口里现有的内容

        action_box = ttk.Frame(model_btn_row)
        action_box.pack(side=tk.RIGHT)
        ttk.Button(action_box, text=ok_text, command=on_ok).pack(side=tk.RIGHT, padx=(6, 0), pady=2)
        ttk.Button(action_box, text=cancel_text, command=on_cancel).pack(side=tk.RIGHT, padx=(6, 0), pady=2)
        # t484u:「重新拷贝提示词」换成「继续」（窗口打开时和按确定时照旧自动拷提示词）
        ttk.Button(action_box, text="继续", command=on_continue).pack(side=tk.RIGHT, pady=2)
        if cli_kind in FILE_CLI_KINDS:
            ttk.Button(action_box, text=("选视频文件…" if cli_kind == "video" else "选结果文件…"), command=_pick_result_file).pack(side=tk.RIGHT, padx=(0, 6), pady=2)
        cli_btn = ttk.Button(action_box, text="CLI自动", command=on_cli_auto)
        cli_btn.pack(side=tk.RIGHT, padx=(0, 6), pady=2)
        cli_btn_ref[0] = cli_btn

        def on_retry():
            """t131u/t132u: 重试（图片 / 视频 / NotebookLM）：同一个窗口、同一个账户。图片 / 视频用下面一行选的
            Grok / Gemini；NotebookLM 重做同一种产物。重新找或开页面、重新贴图和提示词、提交并等结果。
            还在跑就不动（不会重复提交）。"""
            if cli_busy[0]:
                return
            cli_status.config(text="", foreground="#1f5fbf")
            auto_state["failed"] = False
            on_cli_auto()

        if win_mode in ("image", "video", "notebook"):  # 文字用上面的模型按钮重试
            retry_btn = ttk.Button(action_box, text="重试", command=on_retry)
            retry_btn.pack(side=tk.RIGHT, padx=(0, 6), pady=2)
            retry_btn_ref[0] = retry_btn
        auto_var = tk.BooleanVar(
            master=dialog, value=llm_auto_cli_enabled() if auto_cli is None else bool(auto_cli)
        )
        auto_state = {"started": False, "failed": False}

        def _on_auto_toggle():
            set_llm_auto_cli(bool(auto_var.get()))

        ttk.Checkbutton(
            action_box, text="自动 CLI", variable=auto_var, command=_on_auto_toggle
        ).pack(side=tk.RIGHT, padx=(0, 6), pady=2)

        def _raise_for_manual():
            """自动失败：窗口留着，提到最前并拿到焦点，方便手动接着做。"""
            try:
                dialog.deiconify()
                dialog.lift()
                dialog.attributes("-topmost", True)
                dialog.focus_force()
                dialog.after(1500, lambda: dialog.winfo_exists() and dialog.attributes("-topmost", False))
            except tk.TclError:
                pass

        def _auto_start():
            # 每个窗口最多自动一次；失败后不再自动。音频 / 视频不自动；PDF 只有选了 Gemini 才自动（t272）。
            if auto_state["started"] or auto_state["failed"] or cli_busy[0] or not _auto_files_ok():
                return
            if not auto_var.get():
                return
            try:
                if not dialog.winfo_exists():
                    return
            except tk.TclError:
                return
            auto_state["started"] = True
            on_cli_auto()

        # 手动文字窗口没有预先指定网页时，先列出模型，等用户点选。打开就自动 CLI 会直接走 Grok。
        _wait_for_model = win_mode == "text" and not str(extra_params.get("text_backend") or "").strip()
        if _wait_for_model:
            cli_status.config(text="请点一个模型：Strata、Gemini、DeepSeek、Grok网页或 Gemini网页", foreground="#1f5fbf")
        if auto_var.get() and _auto_files_ok() and not _wait_for_model:
            dialog.after(AUTO_CLI_DELAY_MS, _auto_start)
        ttk.Separator(model_btn_row, orient=tk.VERTICAL).pack(side=tk.RIGHT, fill=tk.Y, padx=48, pady=2)

        on_copy()
        try:
            if dialog.winfo_exists():
                dialog.wait_window()
        except tk.TclError:
            pass
        model = result_model[0] if result_model[0] is not None else GEMINI
        response = result_response[0] if result_response[0] is not None else None
        return model, response


