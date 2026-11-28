# -*- coding: utf-8 -*-
"""每一场的批处理勾选。没写过的场默认勾着；写成 false 的场，修图片 / 生视频的批量会跳过。"""


def is_marked(scene) -> bool:
    """这一场要不要进这一次的批处理。没有这个字段 = 要。"""
    return isinstance(scene, dict) and scene.get("batch") is not False


def set_marked(scene, on: bool) -> bool:
    """改勾选。已经是这个状态就不动，返回有没有改。"""
    if not isinstance(scene, dict):
        return False
    on = bool(on)
    if is_marked(scene) == on:
        return False
    scene["batch"] = on
    return True
