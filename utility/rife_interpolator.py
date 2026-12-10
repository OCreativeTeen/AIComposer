"""20261209: 导入视频的 AI 补帧（RIFE 4.9，CUDA）。

FfmpegProcessor.resize_video 发现源视频帧率 < config.VIDEO_IMPORT_RIFE_MAX_SRC_FPS（40）时调用这里，
用 tools/rife/rife_interp.py（子进程，AIComposer 自己 venv 里的 torch cu128）按 48fps 的真实时间戳做任意时刻插值，
再按原来 resize 的滤镜缩放 / 裁剪、编码、带原音轨。任何一步失败都返回 False，调用方退回原来的 ffmpeg fps= 路径。
"""
import json
import os
import subprocess
import sys
import time

import config

_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _cfg(name, default):
    return getattr(config, name, default)


def rife_tool_dir() -> str:
    d = _cfg("RIFE_TOOL_DIR", "") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "rife")
    return os.path.normpath(d)


def rife_script() -> str:
    return os.path.join(rife_tool_dir(), "rife_interp.py")


def rife_ckpt() -> str:
    c = _cfg("RIFE_CKPT", "rife49.pth") or "rife49.pth"
    return c if os.path.isabs(c) else os.path.join(rife_tool_dir(), c)


def rife_python() -> str:
    p = (_cfg("RIFE_PYTHON", "") or "").strip()
    if p:
        return p
    exe = sys.executable or "python"
    # GUI 可能是 pythonw.exe 启动的；子进程用同目录的 python.exe 才能读 stdout
    base = os.path.basename(exe).lower()
    if base == "pythonw.exe":
        cand = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.exists(cand):
            return cand
    return exe


def should_interpolate(src_fps) -> bool:
    """源帧率低于阈值（默认 40）且开关打开时才补帧；读不出帧率不补。"""
    if not _cfg("VIDEO_IMPORT_RIFE_ENABLED", True):
        return False
    try:
        f = float(src_fps or 0)
    except (TypeError, ValueError):
        return False
    return 0 < f < float(_cfg("VIDEO_IMPORT_RIFE_MAX_SRC_FPS", 40))


def unavailable_reason():
    """返回 None 表示可用，否则返回中文原因。"""
    if not os.path.isfile(rife_script()):
        return f"找不到补帧脚本 {rife_script()}"
    if not os.path.isfile(rife_ckpt()):
        return f"找不到 RIFE 权重 {rife_ckpt()}"
    py = rife_python()
    if os.path.isabs(py) and not os.path.isfile(py):
        return f"找不到补帧用的 python {py}"
    return None


def interpolate_and_encode(video_path, output_path, fps, vf_filter, enc_args, has_audio,
                           ffmpeg="ffmpeg", ffprobe="ffprobe"):
    """补帧到 fps 并编码到 output_path。成功返回 dict（RESULT 统计），失败返回 None（已打印原因）。"""
    reason = unavailable_reason()
    if reason:
        print(f"⚠️ RIFE 补帧不可用：{reason}")
        return None
    cmd = [
        rife_python(), rife_script(),
        "--input", video_path, "--output", output_path,
        "--fps", str(int(fps)),
        "--vf", vf_filter or "",
        "--enc-args", json.dumps(list(enc_args or [])),
        "--audio", "1" if has_audio else "0",
        "--ffmpeg", ffmpeg, "--ffprobe", ffprobe,
        "--ckpt", rife_ckpt(),
        "--batch", str(int(_cfg("RIFE_BATCH", 4))),
    ]
    name = os.path.basename(video_path)
    print(f"🎞️ RIFE 补帧开始：{name} → {int(fps)} 帧/秒（AI 插中间帧，不是复制帧）")
    t0 = time.time()
    timeout = float(_cfg("RIFE_TIMEOUT_SEC", 1800))
    result = None
    tail = []
    try:
        env = dict(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             encoding="utf-8", errors="ignore", env=env, creationflags=_NOWIN)
        last_pct = -1
        for line in p.stdout:
            line = line.strip()
            if not line:
                continue
            if line.startswith("PROGRESS "):
                try:
                    done, total = (int(x) for x in line.split()[1:3])
                    pct = min(100, int(done * 100 / max(1, total)))
                except ValueError:
                    continue
                if pct // 25 > last_pct // 25 or last_pct < 0:
                    last_pct = pct
                    print(f"🎞️ RIFE 补帧中 {name}：{done}/{total} 帧（{pct}%）")
            elif line.startswith("RESULT "):
                try:
                    result = json.loads(line[len("RESULT "):])
                except ValueError:
                    result = None
            else:
                tail.append(line)
                tail = tail[-15:]
            if time.time() - t0 > timeout:
                p.kill()
                print(f"⚠️ RIFE 补帧超时（>{int(timeout)} 秒），已停止")
                return None
        rc = p.wait()
    except Exception as e:
        print(f"⚠️ RIFE 补帧启动失败：{e}")
        return None
    if rc != 0 or result is None:
        print(f"⚠️ RIFE 补帧失败（返回码 {rc}）：{' | '.join(tail[-5:])}")
        return None
    if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
        print("⚠️ RIFE 补帧没有生成输出文件")
        return None
    print(
        f"✅ RIFE 补帧完成：{name} {result.get('src_fps')}→{result.get('dst_fps')} 帧/秒，"
        f"{result.get('frames_in')}→{result.get('frames_out')} 帧（插出 {result.get('interpolated')} 帧），"
        f"用时 {time.time() - t0:.1f} 秒"
    )
    return result
