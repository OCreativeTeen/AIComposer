"""视频内部标准（单一来源）：所有导入 / 中间重编码 / 成片都用这个帧率。

FfmpegProcessor（utility/ffmpeg_processor.py）和工作流界面（gui/workflow/wf_common.py）都从这里取值，
想改帧率只改这里的 STANDARD_FPS。分辨率不在这里：横屏 1920x1080 / 竖屏 1080x1920 由项目设置传给 FfmpegProcessor。
"""

STANDARD_FPS = 48
