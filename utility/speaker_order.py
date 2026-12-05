"""t490u（Tom）：讲话编号整理——讲话里第一个开口（或第一个动作）的人不是 <1> 时，把编号改成从 1 开始，
人物名单跟着对调。由程序做一次，直接存进场景数据（讲话、人物、speaking_timing、actor_before_remix 一起改），
幂等：已经从 <1> 开始的不动。保存前先把 scenes.json 备份成带时间戳的 .bak。

接入点（都不在 wf_scene_structure.py / wf_timeline.py 里）：
- 建项目 / 生成每场内容：gui/downloader.py（生成场景之后）、utility/scene_prep.py（整理 / 拆场之后）；
- 打开项目：magic_workflow.load_scenes（老项目里还没整理的场一次整理好）；
- 打开 / 切到某一场：gui/workflow/wf_scene_display._update_scene_display_impl（navigator 前后翻、跳集、
  场景加工 / 承接之后刷新都会走这里）。
生视频（gui/video_prompt_dialog.py）不再对调，只检查。
"""
from __future__ import annotations

import os
import shutil
import time


def normalize_scenes(scenes, log=print) -> list:
    """逐场整理（原地改）。返回 [(下标, {旧编号: 新编号}), ...]，只列改了的场。"""
    import config_prompt

    changed = []
    for i, sc in enumerate(scenes or []):
        if not isinstance(sc, dict):
            continue
        try:
            mapping = config_prompt.normalize_scene_speaker_order(sc)
        except Exception as exc:  # noqa: BLE001
            log(f"⚠️ 第{i + 1}场人物对位没做：{exc}")
            continue
        if mapping:
            changed.append((i, mapping))
    return changed


def backup_scenes_file(path: str, tag: str = "speaker_order") -> str:
    """scenes.json → scenes.json.speaker_order_YYYYmmdd_HHMMSS.bak（同一秒再有就加 _2、_3）。文件不在返回 ''。"""
    if not path or not os.path.isfile(path):
        return ""
    stamp = time.strftime("%Y%m%d_%H%M%S")
    dst = f"{path}.{tag}_{stamp}.bak"
    k = 2
    while os.path.exists(dst):
        dst = f"{path}.{tag}_{stamp}_{k}.bak"
        k += 1
    shutil.copy2(path, dst)
    return dst


def normalize_and_save(workflow, scenes=None, log=print) -> list:
    """整理 workflow 里的这些场（默认全部）；有改动就先备份 scenes.json 再保存。"""
    import config

    targets = workflow.scenes if scenes is None else scenes
    changed = normalize_scenes(targets, log)
    if not changed:
        return changed
    bak = ""
    try:
        bak = backup_scenes_file(config.get_scenes_path(workflow.pid))
    except Exception as exc:  # noqa: BLE001
        log(f"⚠️ scenes.json 时间戳备份没做成（仍会保存）：{exc}")
    workflow.save_scenes_to_json()
    log(f"人物对位：{len(changed)} 场已改成从 <1> 开始并存好" + (f"；原 scenes.json 备份在 {bak}" if bak else ""))
    return changed
