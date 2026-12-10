tools\rife  -  导入视频 AI 补帧（RIFE 4.9，CUDA / RTX 5060 Ti）
======================================================
rife_interp.py   补帧脚本（AIComposer 的 utility\rife_interpolator.py 以子进程调用，用 venv 的 python / torch 2.11 cu128）
rife49.pth       RIFE 4.9 权重；rife_arch.py 网络结构  —— 都从 ASUS2060 的 ComfyUI-Frame-Interpolation 拷贝（MIT，见 LICENSE_ComfyUI-Frame-Interpolation.txt）
                 rife_arch.py 只改了一处：去掉 comfy.model_management 依赖。
做法：输出第 j 帧取源时间 j/48 秒，落在两帧之间就用 RIFE timestep=t 直接生成（30->48、25->48 不先 2x 再丢帧），在源分辨率上补帧，再缩放到 1920x1080 / 1080x1920。
开关（config.py / .env）：VIDEO_IMPORT_RIFE_ENABLED=1，VIDEO_IMPORT_RIFE_MAX_SRC_FPS=40，RIFE_BATCH=4，RIFE_PYTHON（空 = venv python）。
权重 rife49.pth（约 21 MB）不进 git（.gitignore 里 *.pth）。换机器时从 ASUS2060 拷贝：\\Asus2060\d\ComfyUI-Easy-Install\ComfyUI-Easy-Install\ComfyUI\custom_nodes\comfyui-frame-interpolation\ckpts\rife\rife49.pth，放到本目录。缺了它，导入会自动退回 ffmpeg 转 48 帧。
