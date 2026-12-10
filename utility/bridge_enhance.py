"""t467u: 承接场（t464u「另加一场，承接上一场 / 承接下一场」）的首尾两张图，用之前先增强。

两张图是从邻场复制来的（承接上一场：起始图 = 上一场的结束图，结束图 = 这一场的起始图；
承接下一场：起始图 = 这一场的结束图，结束图 = 下一场的起始图），质量不知道。插入承接场后：

1. 复制来的原图先放在新场景的 clip_image / clip_image_last（马上能看到，和以前一样）；
2. 后台线程用和「提高分辨率 / 尾帧增强」同一套增强（``video_segments.enhance_segment_last_frame``：
   项目记下的「尾帧增强」MOSS / Qwen / Grok Image；选了「不增强」或没记过都用 Qwen，因为这两张图一定要修），
   提示词是 t462u 的忠实修复（保持原画风、修脸和人）；
3. 增强好了，而且那一格还是第 1 步放的那张原图，就换成增强后的图（另存新文件名）；
   增强失败：保留复制来的原图，打印原因。
4. 这期间这一场记为「增强中」（``is_pending``），生场视频窗口提交时等它好了再用这两张图
   （见 gui/video_prompt_dialog.py on_go）。超过 ``PENDING_MAX_SECONDS`` 还没好就不再等。

这里只放逻辑（可离线测）；增强器 / 写入 / 主线程调度都可注入。
"""
from __future__ import annotations

import os
import shutil
import tempfile
import threading
import time

BRIDGE_IMAGE_KEYS = ("clip_image", "clip_image_last")
PENDING_MAX_SECONDS = 900.0
_LOCK = threading.Lock()
_PENDING: dict = {}  # 场景 id → 开始时间


def _sid(scene) -> str:
    if not isinstance(scene, dict) or scene.get("id") is None:
        return ""
    return str(scene.get("id"))


def mark_pending(scene) -> None:
    sid = _sid(scene)
    if sid:
        with _LOCK:
            _PENDING[sid] = time.monotonic()


def clear_pending(scene) -> None:
    sid = _sid(scene)
    if sid:
        with _LOCK:
            _PENDING.pop(sid, None)


def is_pending(scene, max_age: float = PENDING_MAX_SECONDS) -> bool:
    """这一场的首尾图还在后台增强（超过 max_age 秒算放弃等待）。"""
    sid = _sid(scene)
    if not sid:
        return False
    with _LOCK:
        started = _PENDING.get(sid)
    return started is not None and (time.monotonic() - started) < float(max_age)


def bridge_enhance_mode(project_config=None) -> str:
    """项目记下的「尾帧增强」；选了「不增强」也用默认（2026-12-08: SeedVR2）：承接场的两张图一定要先修。"""
    from utility.last_frame_chain import saved_enhance_mode
    from utility.video_segments import LAST_FRAME_ENHANCE_DEFAULT

    mode = saved_enhance_mode(project_config)
    return LAST_FRAME_ENHANCE_DEFAULT if mode == "none" else mode


def _remove(path) -> None:
    try:
        if path and os.path.isfile(path):
            os.remove(path)
    except OSError:
        pass


def _default_replace(scene: dict, key: str, path: str) -> str:
    from project_manager import refresh_scene_media

    ext = os.path.splitext(path)[1].lower() or ".png"
    _old, new = refresh_scene_media(scene, key, ext, path, True)
    return new


def apply_bridge_results(scene: dict, raws: dict, results: dict, *, replace=None, still_valid=None) -> list:
    """增强结果写回：只在那一格还是插入时放的原图时才换。返回换了的格子名。"""
    if replace is None:
        replace = _default_replace
    done = []
    if callable(still_valid) and not still_valid():
        print("ℹ️ 承接场首尾图增强好了，但这一场已不在当前项目里，这次结果不用")
        return done
    for key in BRIDGE_IMAGE_KEYS:
        if key not in raws:
            continue
        path, enhanced, note = results.get(key) or ("", False, "没有结果")
        name = "起始图" if key == "clip_image" else "结束图"
        if not enhanced or not path or not os.path.isfile(path):
            print(f"⚠️ 承接场{name}增强没成（{note}），用复制来的原图")
            continue
        if str(scene.get(key) or "") != str(raws[key]):
            print(f"ℹ️ 承接场{name}增强好了，但这一格已经换过图，这次结果不用")
            continue
        try:
            new = replace(scene, key, path)
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 承接场{name}增强后没写进去（用复制来的原图）：{exc}")
            continue
        print(f"✨ 承接场（id={scene.get('id')}）{name}已增强：{os.path.basename(str(new or ''))}")
        from utility.image_hd import mark_image_hd

        mark_image_hd(scene, key, new or scene.get(key))
        done.append(key)
    return done


def start_bridge_enhance(scene: dict, *, mode=None, style: str = "", account: str = "", enhancer=None,
                         replace=None, dispatch=None, still_valid=None, on_done=None,
                         run_async: bool = True) -> bool:
    """后台增强承接场的 clip_image / clip_image_last（见模块说明）。开始了返回 True；没有图返回 False。

    ``enhancer(path) -> (图路径, 是否增强了, 说明)``，默认 = ``video_segments.enhance_segment_last_frame``。
    ``dispatch(fn)``：把写入放回主线程（GUI 传 ``root.after(0, fn)``）；不给就在工作线程里写。
    ``on_done(换了的格子名列表)``：写完（不管成没成）后调用，GUI 用来保存 + 刷新。
    """
    if not isinstance(scene, dict):
        return False
    raws = {k: str(scene.get(k)) for k in BRIDGE_IMAGE_KEYS if scene.get(k) and os.path.isfile(str(scene.get(k)))}
    if not raws:
        print("ℹ️ 承接场没有首尾图，不用增强")
        return False
    from utility import video_segments as vs

    m = vs.normalize_last_frame_enhance(mode if mode is not None else bridge_enhance_mode())
    if m == "none":
        m = vs.LAST_FRAME_ENHANCE_DEFAULT
    label = vs.last_frame_enhance_label(m)
    copies = {}
    for key, raw in raws.items():
        ext = os.path.splitext(raw)[1].lower() or ".webp"
        fd, src = tempfile.mkstemp(suffix=ext, prefix="bridge_img_")
        os.close(fd)
        shutil.copyfile(raw, src)  # 自己的一份：原图被换掉也不影响
        copies[key] = src

    if enhancer is None:
        def _status(msg) -> None:
            print(f"🎞️ 承接场首尾图增强（{label}）：{msg}")

        def enhancer(p):
            return vs.enhance_segment_last_frame(p, mode=m, style=style, status=_status, account=account)

    mark_pending(scene)

    def work() -> None:
        results = {}
        for key, src in copies.items():
            try:
                results[key] = enhancer(src)
            except Exception as exc:  # noqa: BLE001
                results[key] = ("", False, str(exc))

        def finish() -> None:
            done = []
            try:
                done = apply_bridge_results(scene, raws, results, replace=replace, still_valid=still_valid)
            finally:
                clear_pending(scene)
                for key, src in copies.items():
                    path = (results.get(key) or ("",))[0]
                    if path and path != src:
                        _remove(path)
                    _remove(src)
                if callable(on_done):
                    try:
                        on_done(done)
                    except Exception as exc:  # noqa: BLE001
                        print(f"⚠️ 承接场首尾图增强后保存 / 刷新失败：{exc}")

        if callable(dispatch):
            try:
                dispatch(finish)
                return
            except Exception as exc:  # noqa: BLE001
                print(f"⚠️ 承接场增强结果没能交回主线程，直接写：{exc}")
        finish()

    print(f"🔗 承接场先放复制来的首尾图；后台用「{label}」增强，好了自动换上（生场视频会等它）")
    if run_async:
        threading.Thread(target=work, daemon=True, name="bridge-enhance").start()
    else:
        work()
    return True
