"""本场「延长」：这一场和下一场在成片里怎么接。

0   简单拼接。
1   末帧先多停 0.5 秒，再延长 0.5 秒用来转场。一共多出 1 秒。
2   末帧先多停 0.72 秒，再延长 0.5 秒用来转场。一共多出 1.22 秒。
2b  末帧用 0.61 秒淡出到黑，下一场第一帧再用 0.61 秒从黑淡入。一共多出 1.22 秒。
2w  末帧用 0.61 秒淡出到白，下一场第一帧再用 0.61 秒从白淡入。一共多出 1.22 秒。
3   末帧先多停 1 秒，再延长 0.5 秒用来转场。一共多出 1.5 秒。
3b  末帧用 0.75 秒淡出到黑，下一场第一帧再用 0.75 秒从黑淡入。一共多出 1.5 秒。
3w  末帧用 0.75 秒淡出到白，下一场第一帧再用 0.75 秒从白淡入。一共多出 1.5 秒。

没写过延长的场用 2w。选了 0 会记成 0，保持简单拼接。
以前的 0.4 / 0.5 / 0.6 / 0.8 不再当转场用，打开后按简单拼接。
"""

DEFAULT_EXTENSION = "2w"
_XFADE_SEC = 0.5


def join_kind(value) -> str:
    """返回 cut / fade / hold / black / white / hold3 / black3 / white3。认不出的值按简单拼接。"""
    text = str(value or "").strip().lower()
    if text in ("2b", "black"):
        return "black"
    if text in ("3b",):
        return "black3"
    if text in ("2w", "white"):
        return "white"
    if text in ("3w",):
        return "white3"
    try:
        number = float(text or 0)
    except (TypeError, ValueError):
        return "cut"
    if abs(number - 1.0) < 1e-3:
        return "fade"
    if abs(number - 2.0) < 1e-3:
        return "hold"
    if abs(number - 3.0) < 1e-3:
        return "hold3"
    return "cut"


def dip_fade_sec(kind: str) -> float:
    """黑场、白场单边淡入或淡出的秒数。2b/2w 是 0.61，3b/3w 是 0.75。"""
    if kind in ("black3", "white3"):
        return 0.75
    if kind in ("black", "white"):
        return 0.61
    return 0.0


def pad_and_fade(kind: str) -> tuple[float, float]:
    """(末帧延长秒数, 叠化转场秒数)。黑场、白场不在这里叠化。"""
    if kind == "hold3":
        return 1.5, _XFADE_SEC
    if kind == "hold":
        return 1.22, _XFADE_SEC
    if kind == "fade":
        return 1.0, _XFADE_SEC
    fade = dip_fade_sec(kind)
    if fade:
        return fade, 0.0
    return 0.0, 0.0


def dip_color(kind: str) -> str:
    """黑场、白场的颜色。其它接法返回空字符串。"""
    if kind in ("black", "black3"):
        return "black"
    if kind in ("white", "white3"):
        return "white"
    return ""


def slot_extra(kind: str) -> float:
    """这一场在成片时间线上比原片多出来的秒数。叠化那 0.5 秒进下一场，不算进这一场。"""
    if kind == "hold3":
        return 1.0
    if kind == "hold":
        return 0.72
    if kind == "fade":
        return 0.5
    fade = dip_fade_sec(kind)
    if fade:
        return round(fade * 2, 2)
    return 0.0


def extension_value(scene):
    """这一场实际用的延长。没写过的场用 2w；写了 0 仍是简单拼接。"""
    if isinstance(scene, dict):
        if "extension" not in scene or scene.get("extension") is None:
            return DEFAULT_EXTENSION
        return scene.get("extension")
    if scene is None or str(scene).strip() == "":
        return DEFAULT_EXTENSION
    return scene


def stored_extension(value):
    """写进场景的值。0 也要写上，空着的场才会保持默认 2w。2b / 2w / 3b / 3w 保持字符串。"""
    text = str(value or "").strip()
    low = text.lower()
    if low in ("2b", "2w", "3b", "3w"):
        return low
    try:
        number = float(text or 0)
    except (TypeError, ValueError):
        return 0
    if number <= 0:
        return 0
    if abs(number - round(number)) < 1e-6:
        return int(round(number))
    return number
