# -*- coding: utf-8 -*-
"""t470u: 本场内容「音效」—— 为当前场起 1–3 场做一段以音效 / 环境声为主的背景音乐（纯器乐，没有人声）。

1. plan_coverage：1 = 当前场全部；2 = 当前场全部 + 下一场前 4 秒；3 = 当前、下一场全部 + 第三场前 4 秒。
   t474u：最后那个部分场的秒数可调（partial_choices：1、2、3 … 到整秒，不是整秒再加「全场 X.X 秒」；默认 4 秒，
   不足 4 秒默认全场）。
   到了项目最后一场就少算几场（clamped），总长度用每一场已有的音频 / 视频长度。
2. analyze：用本机 Strata（和「精细提示词」同一个 Strata 接口）读 地域 / 时代 / 舞台 + 每一场的视觉和讲话动作，
   回一段 JSON（STRATA_JSON_SCHEMA）；Strata 不通就用关键字粗估（guess_analysis），并说明。
3. sfx_music_config 的配置表：地域 × 气氛 → 乐器、风格、节奏；时代调整。
4. build_suno_prompt：拼成给 Suno 的英文提示（纯器乐、没有人声、按总长度、跟着气氛发展）。
5. 存在起始场：scene["sfx_music"] 记提示、分析、覆盖范围和长度；导入的音频放 scene["sfx_music_audio"]。
t481u: 分析里加「类型」（环境音效 / 动物音效 / 纯器乐 / 带人声歌曲，可多选）和旧 SUNO 工具的风格选项
（内容、氛围、结构、旋律、乐器、律动，各带「-」子项），见 sfx_music_options。Strata 推荐，窗口里可改；
提示按分析 + 选项拼出来（带人声歌曲时用地域的语言唱词，不再写 no vocals）。记录里存 analysis_coverage
（分析是给哪几场做的），覆盖的场变了就算过期。
t482u: 类型单选（环境音效 / 纯器乐 / 带人声歌曲，sfx_music_options.normalize_type 迁移旧 types）；覆盖多一项「全集」
（count = ALL_SCENES：项目全部场，每场全长，Strata 读每场的压缩摘要）；提示按 PROMPT_MAP 的模板拼，音乐结构那段后
空一行写这段要烘托 / 表达的内容（expression），歌曲有歌词时写完整歌词；「生成歌词」用 write_lyrics。
t485u: 选项合并精简（sfx_music_options：类型 → 内容 → 气氛 → 旋律 → 律动 → 速度 → 结构 → 乐器 → 语言），去掉强度；
Strata 一次调用里按这个顺序一级一级推理（STRATA_SYSTEM），只能从选项表里选；加 summary（1–3 句英文：这几场要表达什么）。
提示每个选项一句固定模板（PROMPT_MAP），音乐结构那段之后空两行写 summary（What these sounds underscore / What the music
underscores / What the song expresses），有歌词时后面再接 Lyrics。「生成歌词」的输入含原始场景内容、summary 和全部选项。
"""
import json
import math
import re
import shutil
import time
from datetime import datetime

from utility import sfx_music_config as cfg
from utility import sfx_music_options as so

PARTIAL_SECONDS = 4.0
MAX_SCENES = 3
SFX_META_KEY = "sfx_music"
SFX_AUDIO_KEY = "sfx_music_audio"
SUNO_PROMPT_MAX = 1400  # Songs 提示的目标长度（Simple 描述框上限 3000，太长 Suno 反而抓不住重点）；t481u 加了风格选项 1000→1400
# t471u: Suno 两种生成方式：Songs · Simple（默认，Tom 指定）和 Sounds（短音效 / 环境声，描述框上限 500）
SUNO_MODE_SONGS = "songs"
SUNO_MODE_SOUNDS = "sounds"
SUNO_MODES = ((SUNO_MODE_SONGS, "Songs · Simple（配乐 + 音效）"), (SUNO_MODE_SOUNDS, "Sounds（短音效 / 环境声）"))
SUNO_LIMITS = {SUNO_MODE_SONGS: 3000, SUNO_MODE_SOUNDS: 500}
SUNO_CREATE_URL = "https://suno.com/create"
STRATA_TIMEOUT_S = 45.0
ALL_SCENES = 0  # t482u: 覆盖「全集」（项目全部场）
EPISODE_TEXT_BUDGET = 12000  # t482u: 全集时发给 Strata 的各场摘要总字数上限（每场 80–600 字）
EXPRESSION_MAX = 300
SUMMARY_MAX = 480  # t485u: summary 1–3 句

# ---------------- 1. 覆盖范围 ----------------


def _txt(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()


def partial_choices(scene_seconds) -> list:
    """t474u: 最后那个部分场能选的秒数：1、2、3 … 到 floor(该场长度)；长度不是整秒再加一档「全场」= 该场长度。
    长度不知道（0）时给 1–4 秒。"""
    try:
        s = float(scene_seconds or 0.0)
    except (TypeError, ValueError):
        s = 0.0
    if s <= 0:
        return [float(k) for k in range(1, int(PARTIAL_SECONDS) + 1)]
    out = [float(k) for k in range(1, int(math.floor(s + 1e-9)) + 1) if abs(k - s) >= 0.05 or k == s]
    if not out or abs(out[-1] - s) >= 0.05:
        out.append(round(s, 2))
    elif out[-1] != s:
        out[-1] = round(s, 2)
    return out


def default_partial(scene_seconds) -> float:
    """默认 4 秒；这一场不到 4 秒就默认全场。"""
    choices = partial_choices(scene_seconds)
    fit = [c for c in choices if c <= PARTIAL_SECONDS + 0.05]
    return fit[-1] if fit else choices[0]


def clamp_partial(scene_seconds, value=None) -> float:
    """把 value 对到最近的一档（None → 默认值）。"""
    choices = partial_choices(scene_seconds)
    if value is None:
        return default_partial(scene_seconds)
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default_partial(scene_seconds)
    return min(choices, key=lambda c: (abs(c - v), c))


def step_partial(scene_seconds, value, delta: int) -> float:
    """按 − / + 走一档；到头就停（最少 1 秒，最多全场）。"""
    choices = partial_choices(scene_seconds)
    cur = clamp_partial(scene_seconds, value)
    i = choices.index(cur) + (1 if delta > 0 else -1 if delta < 0 else 0)
    return choices[max(0, min(len(choices) - 1, i))]


def is_whole(scene_seconds, value) -> bool:
    try:
        s = float(scene_seconds or 0.0)
        return s > 0 and abs(float(value) - s) < 0.01
    except (TypeError, ValueError):
        return False


def partial_label(scene_seconds, value) -> str:
    """下拉里显示的字：「前 4 秒」/「全场 5.6 秒」。"""
    if is_whole(scene_seconds, value):
        return f"全场 {float(scene_seconds):.1f} 秒"
    return f"前 {_fmt(float(value))} 秒"


def is_all_scenes(count) -> bool:
    return count is not None and not isinstance(count, bool) and (
        count == ALL_SCENES or str(count).strip().lower() in ("all", "全集"))


def plan_episode(scenes, start_index: int, duration_of) -> dict:
    """t482u: 覆盖「全集」：项目的全部场（从第 1 场起），每场全长，总长 = 各场之和；current = 当前场。"""
    scenes = list(scenes or [])
    segs, t, missing = [], 0.0, []
    for i, sc in enumerate(scenes):
        try:
            secs, src = duration_of(sc)
            secs = max(0.0, float(secs or 0.0))
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 音效：第 {i + 1} 场长度没读出来（{exc}）")
            secs, src = 0.0, ""
        if secs <= 0:
            missing.append(i)
        sc = sc if isinstance(sc, dict) else {}
        segs.append({"index": i, "id": sc.get("id"), "start": round(t, 2), "end": round(t + secs, 2),
                     "seconds": round(secs, 2), "scene_seconds": round(secs, 2), "full": True, "source": src or "",
                     "adjustable": False, "choices": [], "current": i == start_index,
                     "visual": _txt(sc.get("visual")), "speak_action": _txt(sc.get("speak_action"))})
        t += secs
    return {"start_index": max(0, int(start_index or 0)), "requested": ALL_SCENES, "count": len(segs),
            "clamped": False, "available": max(0, min(MAX_SCENES, len(scenes) - int(start_index or 0))),
            "segments": segs, "total": round(t, 2), "missing": missing, "partial_seconds": None, "episode": True}


def plan_coverage(scenes, start_index: int, count: int, duration_of, partial_seconds=None) -> dict:
    """duration_of(scene) -> (秒, 来源)；来源 "media" / "estimate" / ""。
    t474u: partial_seconds = 最后那个部分场用几秒（对到 partial_choices 的一档；None = 默认 4 秒 / 不足 4 秒全场）。
    它用了全场时 full=True（说明文字写「全部」）；adjustable=True 表示是可调的那一场。
    t482u: count = ALL_SCENES（0 / "all"）→ 全集（plan_episode）。"""
    if is_all_scenes(count):
        return plan_episode(scenes, start_index, duration_of)
    scenes = list(scenes or [])
    try:
        req = int(count or 1)
    except (TypeError, ValueError):
        req = 1
    req = max(1, min(MAX_SCENES, req))
    start_index = max(0, int(start_index or 0))
    n = max(0, min(req, len(scenes) - start_index))
    segs, t, missing = [], 0.0, []
    for k in range(n):
        sc = scenes[start_index + k]
        try:
            secs, src = duration_of(sc)
            secs = max(0.0, float(secs or 0.0))
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ 音效：第 {start_index + k + 1} 场长度没读出来（{exc}）")
            secs, src = 0.0, ""
        adjustable = not ((k < n - 1) or n == 1)
        full = not adjustable
        choices = []
        if full:
            use = secs
            if secs <= 0:
                missing.append(start_index + k)
        else:
            choices = partial_choices(secs)
            use = clamp_partial(secs, partial_seconds)
            full = is_whole(secs, use)
        sc = sc if isinstance(sc, dict) else {}
        segs.append({
            "index": start_index + k, "id": sc.get("id"), "start": round(t, 2), "end": round(t + use, 2),
            "seconds": round(use, 2), "scene_seconds": round(secs, 2), "full": full, "source": src or "",
            "adjustable": adjustable, "choices": choices,
            "visual": _txt(sc.get("visual")), "speak_action": _txt(sc.get("speak_action")),
        })
        t += use
    last = segs[-1] if segs and segs[-1].get("adjustable") else None
    return {"start_index": start_index, "requested": req, "count": n, "clamped": n < req,
            "available": max(0, min(MAX_SCENES, len(scenes) - start_index)),
            "segments": segs, "total": round(t, 2), "missing": missing,
            "partial_seconds": last["seconds"] if last else None}


def describe_coverage(plan: dict) -> str:
    segs = plan.get("segments") or []
    if not segs:
        return "没有场景"
    if plan.get("episode"):  # t482u
        est = sum(1 for s in segs if s.get("source") == "estimate")
        out = f"全集：第 1–{len(segs)} 场共 {len(segs)} 场，共 {plan.get('total', 0):.1f} 秒" + (
            f"（{est} 场是估算的长度）" if est else "")
        miss = plan.get("missing") or []
        if miss:
            out += "；" + "、".join(f"第 {i + 1} 场" for i in miss[:8]) + ("等" if len(miss) > 8 else "") + "没有音频 / 视频长度"
        return out
    parts = []
    for s in segs:
        tag = "（估算）" if s.get("source") == "estimate" else ""
        if s["full"]:
            parts.append(f"第 {s['index'] + 1} 场全部 {s['seconds']:.1f} 秒{tag}")
        else:
            parts.append(f"第 {s['index'] + 1} 场前 {_fmt(s['seconds'])} 秒")
    out = " + ".join(parts) + f"，共 {plan.get('total', 0):.1f} 秒"
    if plan.get("clamped"):
        out += f"（已到最后一场，只能覆盖 {plan['count']} 场）"
    if plan.get("missing"):
        out += "；" + "、".join(f"第 {i + 1} 场" for i in plan["missing"]) + "没有音频 / 视频长度"
    return out


# ---------------- 2. Strata 分析 ----------------

STRATA_JSON_SCHEMA = {
    # t485u: 键的顺序就是推理的顺序：类型 → 内容 → 气氛 → 旋律 → 律动 → 速度 → 结构 → 乐器 → 语言
    "type": "exactly one of: ambient_sfx, instrumental, song (step 1)",
    "content": "one allowed content value (step 2)",
    "mood": "one allowed mood value (step 3)",
    "melody": "one allowed melody value (step 4)",
    "rhythm": "one allowed rhythm value (step 5)",
    "tempo": "slow | moderate | fast (step 6)",
    "bpm": "[min, max] beats per minute, integers between 40 and 180, fitting the tempo",
    "structure": "one allowed structure value (step 7)",
    "instruments": "one allowed instruments value (step 8)",
    "vocal_language": "only when type is song: the language the lyrics are sung in (the region's language) (step 9)",
    "development": "list of {start, end, mood, note}: how the mood moves across the time ranges, seconds from 0 to "
                   "the total, in order, mood = one of the development mood keys, note = short English phrase",
    "sfx": "list of up to 8 short English sound-effect cues seen or implied in the scenes "
           "(crowd, wind, water, footsteps, temple bell, horse hooves...)",
    "ambience": "one short English phrase for the background ambience",
    "summary": "1 to 3 short English sentences: what these covered scenes express (the story content and feeling the "
               "piece must carry); for a song, the gist its lyrics should sing",
}

STRATA_SYSTEM = (
    "You are a film music supervisor. You read short scenes of a story and decide the background music and "
    "sound design for them: a background bed under the scenes that must leave room for the dialogue.\n"
    "Read the setting (region, era, story stage) and, in order, each scene's visual description and its "
    "speak_action (what people say and do, actions in parentheses), with the time range of each scene.\n"
    "Then decide step by step, in this fixed order, each step building on every choice made before it "
    "(reason through the steps in order inside this one answer):\n"
    "1. type, from the scene content: scenes with no dialogue or a weak atmosphere get ambient_sfx (environmental "
    "sound effects only: wind, rain, tide, rustling trees, crowd, the animals in the scene such as birds, horses and "
    "dogs, vehicles, carts and carriages); a strong atmosphere (e.g. horror, danger, grandeur) gets instrumental "
    "(background music, the scene's sounds may sit lightly underneath); choose song (an atmospheric song with sung "
    "lyrics in the language of the region) only when a sung song really fits the scenes. Without song there are "
    "no vocals, no singing, no lyrics, no narration.\n"
    "2. content: what the scenes are about, from the scene content and the type.\n"
    "3. mood: the feeling of the covered scenes, given the type and content.\n"
    "4. melody: the leading melody that carries that mood (e.g. soothing or tense, rising or falling).\n"
    "5. rhythm: the rhythm groove that fits the mood and the melody.\n"
    "6. tempo and bpm: how fast, fitting the mood, melody and rhythm.\n"
    "7. structure: how the piece develops over the time ranges, fitting everything above.\n"
    "8. instruments: fitting the region / era and everything above.\n"
    "9. vocal_language: only for song, the language of the region.\n"
    "Also give how the mood develops over the time ranges, the sound effects and ambience the pictures call for, "
    "and a summary of what these scenes express.\n"
    "For type, content, mood, melody, rhythm, tempo, structure and instruments use only the allowed values given by "
    "the user, copied exactly; never invent a value.\n"
    "Answer with one JSON object only, no markdown and no other text, with exactly these keys in this order:\n"
    + json.dumps(STRATA_JSON_SCHEMA, ensure_ascii=False, indent=1)
    + "\nUse only the development mood keys given by the user for development[].mood."
)


ANALYSIS_TEXT_MAX = 2000  # t479u: 每一场的 visual / speak_action 整段发（原来截 600 字）


def build_analysis_input(plan: dict, region: str = "", era: str = "", stage: dict | None = None,
                         region_en: str = "", era_en: str = "") -> str:
    stage = stage or {}
    lines = [
        "Setting region: " + (f"{region} ({region_en})" if region_en and region_en != region else (region or "(not set)")),
        "Era: " + (f"{era} ({era_en})" if era_en and era_en != era else (era or "(not set)")),
    ]
    if stage.get("stage"):
        st = str(stage.get("stage"))
        brief = _txt(stage.get("brief"))[:300]
        lines.append("Story stage: " + st + (f" — {brief}" if brief else ""))
    st_place = " / ".join(_txt(stage.get(k)) for k in ("region", "era") if _txt(stage.get(k)))
    if st_place:
        lines.append("Stage setting: " + st_place)
    segs = plan.get("segments") or []
    lines.append(f"Total length: {plan.get('total', 0):.1f} seconds")
    if plan.get("episode"):  # t482u: 全集：每场一行压缩摘要，总字数有上限
        lines.append(f"Scenes in order ({len(segs)} scenes = the whole episode; the music underscores the whole "
                     "story; compact summaries, visual | speak/action):")
        lines += _scene_digest(plan, EPISODE_TEXT_BUDGET)
        lines.append("For development use at most 8 ranges that follow the story arc.")
        lines.append("Development mood keys: " + ", ".join(cfg.MOODS.keys()))
        lines.append(so.strata_options_text())
        rk = cfg.region_key(region, (stage or {}).get("region") or "")
        lines.append(f"If you choose song, the lyrics are sung in: {so.REGION_LANGUAGE.get(rk, 'English')}")
        return "\n".join(lines)
    # t479u: 覆盖的每一场（选 2 = 本场 + 下一场，选 3 = 三场）的 visual 和 speak_action 都整段发给 Strata；
    # 最后一场只用前 N 秒时也写明，文字仍是整场的。
    lines.append(f"Scenes in order ({len(segs)} scene{'s' if len(segs) != 1 else ''}, all of them are covered by this music):")
    for k, s in enumerate(segs, 1):
        part = "whole scene" if s["full"] else f"only the first {s['seconds']:.1f} s of this scene"
        where = f"scene {int(s.get('index', k - 1)) + 1} of the story"
        if s.get("scene_seconds"):
            where += f", {float(s['scene_seconds']):.1f} s long"
        if not s["full"]:
            where += (f"; the visual and speak/action below are the whole scene, "
                      f"the music covers only its first {s['seconds']:.1f} s")
        lines.append(f"[{k}] {s['start']:.1f}–{s['end']:.1f} s ({part}) — {where}")
        lines.append("Visual: " + (s.get("visual") or "(none)")[:ANALYSIS_TEXT_MAX])
        lines.append("Speak/action: " + (s.get("speak_action") or "(none)")[:ANALYSIS_TEXT_MAX])
    lines.append("Development mood keys: " + ", ".join(cfg.MOODS.keys()))
    lines.append(so.strata_options_text())  # t481u；t485u: 按推理的顺序
    rk = cfg.region_key(region, (stage or {}).get("region") or "")
    lines.append(f"If you choose song, the lyrics are sung in: {so.REGION_LANGUAGE.get(rk, 'English')}")
    return "\n".join(lines)


def parse_json_reply(raw: str):
    """Strata 的回答 → dict；去掉 ```json 围栏，取第一个 {...}。读不出返回 None。"""
    s = str(raw or "").strip()
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s, flags=re.I).strip()
    try:
        data = json.loads(s)
        return data if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001
        pass
    a, b = s.find("{"), s.rfind("}")
    if a < 0 or b <= a:
        return None
    try:
        data = json.loads(s[a:b + 1])
        return data if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _int(v, lo, hi, default):
    try:
        return max(lo, min(hi, int(round(float(v)))))
    except (TypeError, ValueError):
        return default


def plan_has_dialogue(plan: dict) -> bool:
    """t481u: 覆盖的场里有没有对白（去掉 (动作) [音效] <N> 之后还有字）。"""
    for s in plan.get("segments") or []:
        t = re.sub(r"\([^()]*\)|（[^（）]*）|\[[^\[\]]*\]|【[^【】]*】|<[^<>]*>|＜[^＜＞]*＞", " ", s.get("speak_action") or "")
        if re.search(r"[0-9A-Za-z\u4e00-\u9fff]", t):
            return True
    return False


def normalize_analysis(data, plan: dict, region: str = "", stage_region: str = "", guess: bool = False) -> dict:
    """任何回答都整理成同一个结构（缺的用默认值补）。
    t481u: 也整理类型和风格选项（对到选项表；缺的按气氛 / 地域给默认值）。region 空时用 data["region_key"]。
    t485u: 气氛是合并后的标签（旧的 mood / secondary_mood / atmosphere 迁移过来），旋律 / 律动 / 结构 / 乐器各一个值
    （旧的 X / X_style 迁移）；没有强度；summary（没有就用旧的 expression，再没有就用各场内容拼一句）。"""
    data = data if isinstance(data, dict) else {}
    total = float(plan.get("total") or 0.0)
    rk = cfg.region_key(region, stage_region) if (region or stage_region) else (
        data.get("region_key") if data.get("region_key") in cfg.REGION_LABELS else "generic")
    sfx, seen = [], set()
    for c in data.get("sfx") or []:
        c = _txt(c)[:60]
        if c and c.lower() not in seen:
            seen.add(c.lower())
            sfx.append(c)
        if len(sfx) >= 8:
            break
    choices = so.normalize_choices(data, mood=cfg.mood_key(data.get("mood")) or cfg.DEFAULT_MOOD, region_key=rk,
                                   sfx=sfx, has_dialogue=plan_has_dialogue(plan), guess=guess)
    mood = so.mood_base(choices["mood"])
    m = cfg.MOODS.get(mood) or cfg.MOODS[cfg.DEFAULT_MOOD]
    bpm = data.get("bpm")
    lo, hi = (m.get("bpm") or [70, 100])[:2]
    if isinstance(bpm, (list, tuple)) and len(bpm) >= 2:
        lo, hi = _int(bpm[0], 40, 180, lo), _int(bpm[1], 40, 180, hi)
    elif isinstance(bpm, (int, float, str)) and str(bpm).strip():
        nums = re.findall(r"\d+", str(bpm))
        if len(nums) >= 2:
            lo, hi = _int(nums[0], 40, 180, lo), _int(nums[1], 40, 180, hi)
        elif nums:
            lo = hi = _int(nums[0], 40, 180, lo)
    if lo > hi:
        lo, hi = hi, lo
    tempo = str(data.get("tempo") or "").strip().lower()
    if tempo not in ("slow", "moderate", "fast"):
        tempo = "slow" if hi <= 80 else ("fast" if lo >= 110 else "moderate")
    dev = []
    for d in data.get("development") or []:
        if not isinstance(d, dict):
            continue
        try:
            a, b = float(d.get("start")), float(d.get("end"))
        except (TypeError, ValueError):
            continue
        a, b = max(0.0, min(a, total)), max(0.0, min(b, total))
        if b <= a:
            continue
        dev.append({"start": round(a, 1), "end": round(b, 1), "mood": cfg.mood_key(d.get("mood")) or mood,
                    "note": _txt(d.get("note"))[:80]})
    dev.sort(key=lambda d: d["start"])
    if not dev:
        dev = [{"start": s["start"], "end": s["end"], "mood": mood, "note": ""}
               for s in plan.get("segments") or [] if s["end"] > s["start"]]
    out = {"type": choices["type"], "content": choices["content"], "mood": choices["mood"],
           "melody": choices["melody"], "rhythm": choices["rhythm"], "tempo": tempo, "bpm": [lo, hi],
           "structure": choices["structure"], "instruments": choices["instruments"],
           "vocal_language": choices["vocal_language"], "development": dev, "sfx": sfx,
           "ambience": _txt(data.get("ambience"))[:120]}
    out["summary"] = (_txt(data.get("summary"))[:SUMMARY_MAX] or _txt(data.get("expression"))[:SUMMARY_MAX]
                      or summary_of(out, plan))
    out["region_key"] = rk
    return out


# Strata 不通时的粗估：关键字 → 气氛 / 音效
_GUESS_MOODS = [
    ("horror", ("鬼", "恐怖", "阴森", "尸", "诡异", "惊悚")),
    ("dangerous", ("杀", "刀", "剑", "追", "逃", "危险", "火光", "打斗", "厮杀", "血")),
    ("tense", ("紧张", "急", "慌", "怕", "担心", "不安", "屏息", "等待")),
    ("sad", ("哭", "泪", "悲", "伤心", "死", "别离", "叹", "哀")),
    ("joyful", ("喜", "笑", "欢", "庆", "中了", "高中", "放榜", "恭喜", "贺", "乐")),
    ("solemn", ("祭", "拜", "朝堂", "肃", "庙", "典礼", "跪")),
    ("romantic", ("情", "爱", "相思", "依偎", "温柔")),
    ("mysterious", ("神秘", "雾", "夜", "梦", "仙")),
    ("lively", ("热闹", "集市", "街", "人群", "围观", "喧")),
    ("heroic", ("战", "将军", "出征", "豪", "壮")),
    ("bright", ("清晨", "春", "阳光", "花", "溪")),
    ("playful", ("逗", "调皮", "嬉", "玩")),
]
_GUESS_SFX = [
    (("人群", "众人", "围观", "街", "集市", "百姓"), "crowd murmur"),
    (("欢呼", "喝彩", "叫好", "放榜", "恭喜"), "crowd cheering"),
    (("鞭炮", "爆竹"), "firecrackers"),
    (("锣", "鼓"), "gongs and drums"),
    (("风",), "wind"),
    (("下雨", "雨中", "大雨", "细雨", "小雨", "暴雨", "雨声"), "rain"),
    (("河", "水", "溪", "江", "湖"), "flowing water"),
    (("走", "步", "跑"), "footsteps"),
    (("钟", "寺", "庙"), "temple bell"),
    (("马蹄", "骑马", "马车", "策马", "战马", "快马"), "horse hooves"),
    (("鸟", "鹊", "燕子"), "birdsong"),
    (("门",), "door creak"),
    (("茶", "杯", "碗"), "teacups clinking"),
    (("纸", "榜", "书"), "paper rustle"),
    (("火", "烛"), "crackling fire"),
]


def guess_analysis(plan: dict, region: str = "", stage_region: str = "") -> dict:
    texts = [(s.get("visual") or "") + " " + (s.get("speak_action") or "") for s in plan.get("segments") or []]
    allt = " ".join(texts)

    def mood_of(t):
        best, hits = cfg.DEFAULT_MOOD, 0
        for key, words in _GUESS_MOODS:
            n = sum(t.count(w) for w in words)
            if n > hits:
                best, hits = key, n
        return best

    mood = mood_of(allt)
    m = cfg.MOODS[mood]
    dev = [{"start": s["start"], "end": s["end"], "mood": mood_of(t) if t.strip() else mood, "note": ""}
           for s, t in zip(plan.get("segments") or [], texts) if s["end"] > s["start"]]
    sfx = [cue for words, cue in _GUESS_SFX if any(w in allt for w in words)][:8]
    return normalize_analysis({"mood": mood, "bpm": m["bpm"], "development": dev,
                               "sfx": sfx, "ambience": "", "summary": ""}, plan, region, stage_region, guess=True)


def ask_strata(system: str, user: str, timeout_s: float = STRATA_TIMEOUT_S, max_tokens: int = 1024) -> str:
    """和「精细提示词」同一个 Strata：llm_api.STRATA + prompt_polish 的短超时客户端。"""
    from utility import llm_api
    from utility.prompt_polish import _clean, _strata_client

    api = llm_api.LLMApi(llm_api.STRATA)
    api.manual_fallback = False
    req = api._strata_request(llm_api.STRATA, [{"role": "system", "content": system},
                                                {"role": "user", "content": user}])
    req["max_tokens"] = max_tokens
    resp = _strata_client(timeout_s).chat.completions.create(**req)
    return _clean(resp.choices[0].message.content if resp and resp.choices else "")


def analyze(plan: dict, region: str = "", era: str = "", stage: dict | None = None, *,
            region_en: str = "", era_en: str = "", ask=None) -> tuple:
    """(分析, 说明, 用了 Strata 没有)。Strata 失败 / 回的不是 JSON → 关键字粗估。"""
    user = build_analysis_input(plan, region, era, stage, region_en, era_en)
    st_region = (stage or {}).get("region") or ""
    started = time.monotonic()
    try:
        raw = (ask or ask_strata)(STRATA_SYSTEM, user)
    except Exception as exc:  # noqa: BLE001
        why = f"Strata 分析失败（{type(exc).__name__}: {str(exc)[:120]}），改用关键字粗估"
        print(f"[Strata 音效] {why}")
        return guess_analysis(plan, region, st_region), why, False
    data = parse_json_reply(raw)
    if not data:
        why = "Strata 回的不是 JSON，改用关键字粗估"
        print(f"[Strata 音效] {why}：{str(raw)[:200]}")
        return guess_analysis(plan, region, st_region), why, False
    out = normalize_analysis(data, plan, region, st_region)
    missing = [k for k in ("type", "summary") + so.CHOICE_KEYS
               if not (data.get(k) or (k == "type" and data.get("types")))]
    if missing:
        print(f"[Strata 音效] 没给 {', '.join(missing)}，用默认值补")
    why = f"Strata 分析完成（{time.monotonic() - started:.1f} 秒）：{so.chinese(out['mood'])}"
    print(f"[Strata 音效] {why}")
    return out, why, True


def run_suno_pipeline(plan: dict, prompt: str, analysis, *, mode: str, analyze, build, generate,
                      status=None, on_prompt=None) -> dict:
    """t478u:「生成 (Suno)」一条龙（在工作线程里调，不碰 tk）。
    - 提示有字（手动做好的）：秒数校正后直接生成；
    - 提示空、分析 JSON 有：按分析重拼（build(analysis)）再生成；
    - 都空：analyze(plan) 走 Strata（失败时 analyze 自己用关键字粗估），build 出提示再生成。
    提示定了先 on_prompt(info)（窗口把 JSON / 提示填进框、存档），再 generate(prompt, mode, status) → mp3 路径。
    返回 info：step = manual / rebuild / strata / guess，analysis、why、source、prompt、fixed、paths。"""
    say = status or (lambda _m: None)
    total = float(plan.get("total") or 0.0)
    info = {"step": "manual", "analysis": None, "why": "", "source": "", "prompt": "", "fixed": 0, "paths": []}
    text = str(prompt or "").strip()
    if not text:
        if not (plan.get("segments") or []):
            raise ValueError("没有场景可覆盖")
        if isinstance(analysis, dict) and analysis:
            info.update(step="rebuild", analysis=normalize_analysis(analysis, plan), why="按现有分析拼了提示")
        else:
            say("正在用 Strata 分析…")
            a, why, ok = analyze(plan)
            info.update(step="strata" if ok else "guess", analysis=a, why=why, source="strata" if ok else "guess")
        text = str(build(info["analysis"]) or "").strip()
    text, info["fixed"] = sync_prompt_seconds(text, total)
    text = text.strip()
    if not text:
        raise ValueError("没拼出 Suno 提示")
    limit = SUNO_LIMITS[suno_mode(mode)]
    if len(text) > limit:
        raise ValueError(f"提示 {len(text)} 字，超过 Suno 上限 {limit} 字")
    info["prompt"] = text
    if on_prompt:
        on_prompt(info)
    lead = "" if info["step"] == "manual" else ((info["why"] + " → ") if info["step"] == "guess" else "") + "已出提示 → "
    say(f"{lead}正在调用 Suno…（共 {_fmt(total)} 秒）")
    info["paths"] = [p for p in (generate(text, mode, say) or []) if p]
    return info


# ---------------- 4. Suno 提示 ----------------

def _fmt(x: float) -> str:
    return f"{x:.1f}".rstrip("0").rstrip(".")


def suno_mode(mode) -> str:
    m = str(mode or "").strip().lower()
    return SUNO_MODE_SOUNDS if m.startswith("sound") else SUNO_MODE_SONGS


# t482u: 选项 → 提示里的句子。提示是按模板确定地拼出来的（不问 LLM）：每个下拉框只管它自己那一句，
# 改了哪个就只换那一句（窗口里改完重拼整段，别的句子拼出来还是一样的字）。
# t485u: 合并后的每一项都有自己固定的一句（sfx_music_options.SENTENCES）；顺序同窗口；去掉强度那句；
# 音乐结构那段之后空两行写 summary（SUMMARY_PHRASES），歌曲有歌词时再接 Lyrics。
SUMMARY_PHRASES = {so.TYPE_AMBIENT: "What these sounds underscore: {text}",
                   so.TYPE_INSTRUMENTAL: "What the music underscores: {text}",
                   so.TYPE_SONG: "What the song expresses: {text}"}
EXPRESSION_PHRASES = SUMMARY_PHRASES  # t482u 的旧名字
LYRICS_PHRASE = "Lyrics (sing these words in {lang}):\n{lyrics}"
CONTENT_PHRASE = "Content: {value}."
TEMPO_PHRASE = "Tempo: {tempo}, {lo}–{hi} BPM."
SUMMARY_GAP = "\n\n\n"  # 音乐结构那段之后空两行
PROMPT_MAP = {
    "type": "开头一句：a N-second sound-effect clip / instrumental clip / song with sung vocals (lyrics sung in {语言})",
    "content": CONTENT_PHRASE + "（括号里带旧工具里这个内容的说明）",
    "mood": so.SENTENCES["mood"],
    "melody": so.SENTENCES["melody"],
    "rhythm": so.SENTENCES["rhythm"],
    "tempo": TEMPO_PHRASE,
    "structure": so.SENTENCES["structure"],
    "instruments": so.SENTENCES["instruments"],
    "vocal_language": "歌曲开头一句里：lyrics sung in {vocal_language}",
    "development": "Mood development: a–b s mood (note) → …",
    "sfx, ambience": "环境音效：Sounds: …; ambience: …；纯器乐：Light scene sounds under the music: …",
    "summary": SUMMARY_PHRASES,
    "lyrics": LYRICS_PHRASE,
}


def choice_sentence(key: str, value) -> str:
    """t485u: 一个合并后的选项 → 它固定的那一句（不在表里的手写值：用通用模板）。"""
    table = so.SENTENCES.get(key) or {}
    label = so.match_exact(value, list(table)) if value else ""
    if label:
        return table[label]
    if not value:
        return ""
    generic = {"mood": "Mood: {v}.", "melody": "Leading melody: {v}.", "rhythm": "Rhythm groove: {v}.",
               "structure": "Structure: {v}.", "instruments": "Leading instruments: {v}."}
    return generic.get(key, "{v}.").format(v=so.english(value))


DEV_MAX_RANGES = 6  # 全集时场很多：气氛发展合并成最多 6 段


def compact_development(dev, max_n: int = DEV_MAX_RANGES) -> list:
    """t482u: 气氛发展太多段（全集）→ 相邻同气氛合并，还多就按时长取每组的主气氛，最多 max_n 段。少的不动。"""
    dev = [d for d in dev or [] if isinstance(d, dict)]
    if len(dev) <= max_n:
        return dev
    out = []
    for d in dev:
        if out and out[-1]["mood"] == d.get("mood"):
            out[-1] = dict(out[-1], end=d["end"])
        else:
            out.append(dict(d, note=""))
    if len(out) <= max_n:
        return out
    size = math.ceil(len(out) / max_n)
    res = []
    for i in range(0, len(out), size):
        g = out[i:i + size]
        w = {}
        for d in g:
            w[d["mood"]] = w.get(d["mood"], 0.0) + float(d["end"]) - float(d["start"])
        mood = max(w, key=w.get)
        item = {"start": g[0]["start"], "end": g[-1]["end"], "mood": mood, "note": ""}
        if res and res[-1]["mood"] == mood:
            res[-1]["end"] = item["end"]
        else:
            res.append(item)
    return res


def summary_of(analysis: dict, plan: dict) -> str:
    """t485u: 这几场要表达的内容：Strata 的 summary → 没有就用旧的 expression → 再没有就用各场内容拼一句。"""
    a = analysis or {}
    for k in ("summary", "expression"):
        t = _txt(a.get(k))
        if t:
            return t[:SUMMARY_MAX]
    segs = (plan or {}).get("segments") or []
    per = 24 if len(segs) > 6 else max(24, 160 // max(1, len(segs)))
    bits = []
    for s in segs[:8]:
        v = _txt(s.get("visual") or s.get("speak_action"))
        if v:
            bits.append(v[:per])
    if not bits:
        return ""
    head = "the whole episode: " if (plan or {}).get("episode") else "the scenes: "
    return (head + "; ".join(bits))[:SUMMARY_MAX]


expression_of = summary_of  # t482u 的旧名字


def build_suno_prompt(analysis: dict, plan: dict, region: str = "", era: str = "", *,
                      region_en: str = "", era_en: str = "", stage_region: str = "",
                      limit: int = 0, mode: str = SUNO_MODE_SONGS, lyrics: str = "") -> str:
    """Strata 分析 + 配置表 + 窗口里的选项 → 给 Suno 的英文提示（按总长度、跟着气氛发展）。

    t471u: 第一句就说「Please generate a N-second …」。t481u: 按类型和风格选项拼。
    t482u: 类型单选（环境音效 / 纯器乐 / 带人声歌曲）；句子模板见 PROMPT_MAP；音乐结构那段之后空一行写
    「这段要烘托 / 表达什么」（expression）；带人声歌曲有歌词时换成完整歌词（Suno 的 Simple 描述框没有单独的歌词栏）。
    t485u: 每个选项一句固定模板（内容 → 气氛 → 旋律 → 律动 → 速度 → 结构 → 乐器），没有强度；音乐结构那段之后
    空两行写 summary（SUMMARY_PHRASES），歌曲有歌词时 summary 后面再接 Lyrics。"""
    mode = suno_mode(mode)
    if mode == SUNO_MODE_SOUNDS:
        return build_suno_sounds_prompt(analysis, plan, region, era, region_en=region_en, era_en=era_en,
                                        stage_region=stage_region, limit=limit or SUNO_LIMITS[mode])
    hard = SUNO_LIMITS[mode]
    a = analysis or {}
    kind = so.type_of(a)
    song = kind == so.TYPE_SONG
    music = song or kind == so.TYPE_INSTRUMENTAL
    lyrics = clean_lyrics(lyrics) if song else ""
    limit = min(limit or (hard if lyrics else SUNO_PROMPT_MAX), hard)
    spec = cfg.music_spec(region, so.mood_base(a), era, stage_region)  # t485u: 合并后的气氛 → 基本气氛
    total = float(plan.get("total") or 0.0)
    lo, hi = (a.get("bpm") or spec["bpm"])[:2]
    place = ", ".join(x for x in (region_en or region, era_en or era) if x)
    lang = a.get("vocal_language") or so.REGION_LANGUAGE.get(spec["region"], "English")
    end = f"Start straight away and end cleanly at {_fmt(total)} seconds."
    if song and lyrics:
        head = (f"Please generate a {_fmt(total)}-second song with sung vocals: an atmospheric song for a film scene, "
                f"lyrics sung in {lang} using exactly the lyrics given below, sung softly; no spoken words, "
                f"no narration. {end}")
    elif song:
        head = (f"Please generate a {_fmt(total)}-second song with sung vocals: an atmospheric song for a film scene, "
                f"lyrics sung in {lang} (few words, poetic, fitting the scene), sung softly; no spoken words, "
                f"no narration. {end}")
    elif music:
        head = (f"Please generate a {_fmt(total)}-second instrumental clip: background music for a film scene. "
                f"Instrumental only, no vocals: no singing, no humming, no choir, no lyrics, no spoken words. {end}")
    else:
        head = (f"Please generate a {_fmt(total)}-second sound-effect clip for a film scene: realistic environmental "
                "sounds only (nature, the animals and vehicles the scene calls for), no music, no melody, no vocals, "
                f"no spoken words. {end}")
    parts = [head]
    if place:
        parts.append(f"Setting: {place}.")

    def choice_line(full: bool) -> str:
        """t485u: 窗口里的选项，按窗口的顺序（内容 → 气氛 → 旋律 → 律动 → 速度 → 结构 → 乐器）每个一句固定模板。
        环境音效只写气氛那句。"""
        mood_s = choice_sentence("mood", a.get("mood"))
        if not music:
            return mood_s
        bits = []
        if a.get("content"):
            desc = so.options()["content_desc"].get(a["content"], "") if full else ""
            bits.append(CONTENT_PHRASE.format(value=a["content"] + (f" ({desc})" if desc else "")))
        bits.append(mood_s)
        bits.append(choice_sentence("melody", a.get("melody")))
        bits.append(choice_sentence("rhythm", a.get("rhythm")))
        bits.append(TEMPO_PHRASE.format(tempo=a.get("tempo") or "moderate", lo=lo, hi=hi))
        bits.append(choice_sentence("structure", a.get("structure")))
        bits.append(choice_sentence("instruments", a.get("instruments")))
        style = spec["style"] + (f"; {spec['era_style']}" if spec.get("era_style") else "")
        if full and style:
            bits.append(f"Style: {style}.")
        return " ".join(b for b in bits if b)

    dev = compact_development(a.get("development") or [])

    def dev_line(with_notes: bool) -> str:
        if len(dev) < 2 and not (dev and with_notes and dev[0].get("note")):
            return ""
        bits = []
        for d in dev:
            t = f"{_fmt(d['start'])}–{_fmt(d['end'])} s {cfg.MOODS.get(d['mood'], cfg.MOODS[spec['mood']])['en'].split(',')[0]}"
            if with_notes and d.get("note"):
                t += f" ({d['note']})"
            bits.append(t)
        return "Mood development: " + " → ".join(bits) + "."

    sfx = [] if song else list(a.get("sfx") or [])
    amb = "" if song else (a.get("ambience") or "")

    def sfx_line(n: int) -> str:
        cues = sfx[:n]
        if song:
            return ""
        if not music:
            if not cues and not amb:
                return "Let the scene's own natural ambience lead."
            out = "Sounds: " + (", ".join(cues) if cues else "natural ambience")
            return out + (f"; ambience: {amb}" if amb else "") + "."
        if not cues and not amb:
            return "Music only; keep any room tone very light."
        out = "Light scene sounds under the music"
        if cues:
            out += ": " + ", ".join(cues)
        if amb:
            out += f"; ambience: {amb}"
        return out + "."

    tail = ("Mixed like a film soundtrack bed, keeping the vocals soft and leaving room for dialogue." if song else
            "Mixed like a film soundtrack bed, leaving room for dialogue." if music else
            "Mixed as a film sound bed, leaving room for dialogue.")
    summ = summary_of(a, plan)  # t485u: 空两行写 summary；歌曲有歌词时后面再接 Lyrics
    summ_txt = (SUMMARY_GAP + SUMMARY_PHRASES[kind].format(text=summ)) if summ else ""
    if len(summ_txt) > 600:
        summ_txt = summ_txt[:600].rsplit(" ", 1)[0]
    if lyrics:
        room = max(0, hard - 900)
        if len(lyrics) > room:
            lyrics = lyrics[:room].rsplit("\n", 1)[0]
        extra = summ_txt + "\n\n" + LYRICS_PHRASE.format(lang=lang, lyrics=lyrics)
    else:
        extra = summ_txt
        if len(extra) > limit // 2:
            extra = extra[:limit // 2].rsplit(" ", 1)[0]
    text = ""
    for with_notes, n_sfx, full in ((True, 8, True), (False, 8, True), (False, 8, False), (False, 5, False),
                                    (False, 3, False), (False, 0, False)):
        body = parts + [x for x in (choice_line(full), dev_line(with_notes), sfx_line(n_sfx)) if x] + [tail]
        text = " ".join(body)
        if len(text) + len(extra) <= limit:
            return text + extra
    return text[:max(0, limit - len(extra))].rsplit(" ", 1)[0] + extra


# ---------------- 4b. 歌词（t482u「生成歌词」） ----------------

LYRICS_SYSTEM = (
    "You are a songwriter for film scenes. Write the complete lyrics of one short atmospheric song that underscores "
    "the given scenes, in the language you are told, with natural, singable, poetic lines that fit the setting and "
    "era. Base the words on the original scene content and the summary of what the scenes express. Shape the "
    "sections, line lengths, rhymes and phrasing to the chosen melody, rhythm groove, tempo and structure, and keep "
    "the chosen mood. Put each section tag in square brackets on its own line ([Intro], [Verse], [Pre-Chorus], "
    "[Chorus], [Bridge], [Outro]) and follow the given section order exactly. Keep to the given number of lines so "
    "the song fits its length. Answer with the lyrics only: no title, no notes, no translation, no markdown."
)
_SECTION_PLANS = (("build", ["Verse", "Pre-Chorus", "Chorus"]), ("contrast", ["Verse", "Chorus", "Bridge", "Chorus"]),
                  ("resolution", ["Verse", "Chorus", "Outro"]))
LYRICS_MAX = 1800


def lyrics_plan(analysis: dict, total) -> dict:
    """歌词的段落（按「结构」选项所属的大类）和长短（按总秒数）：段落标签、大约几行、大约几个音节（中文 / 日文 = 字数）。"""
    raw = (analysis or {}).get("structure") or ""
    label = so.match_exact(raw, so.LISTS["structure"])
    cat = (so.GROUP_OF["structure"].get(label) or so.english(raw)).lower()
    secs = next((v for k, v in _SECTION_PLANS if cat.startswith(k)), ["Verse", "Chorus"])
    total = float(total or 0.0)
    keep = 1 if total < 12 else 2 if total < 25 else 3 if total < 45 else len(secs)
    return {"sections": list(secs[:keep]), "lines": max(2, min(40, int(round(total / 4.5)))),
            "syllables": max(8, int(round(total * 2.2)))}


def _scene_digest(plan: dict, budget: int) -> list:
    segs = plan.get("segments") or []
    per = max(60, min(ANALYSIS_TEXT_MAX, budget // max(1, len(segs))))
    out = []
    for k, s in enumerate(segs, 1):
        text = _txt(s.get("visual")) + (" | " + _txt(s.get("speak_action")) if s.get("speak_action") else "")
        cur = " (current scene)" if s.get("current") else ""
        out.append(f"[{k}] {s['start']:.1f}–{s['end']:.1f} s{cur}: " + (text[:per] or "(none)"))
    return out


def build_lyrics_input(analysis: dict, plan: dict, region: str = "", era: str = "", stage: dict | None = None,
                       region_en: str = "", era_en: str = "") -> str:
    """t485u: 歌词的输入 = 地域 / 时代 / 舞台 + 全部选项（类型、内容、气氛、旋律、律动、速度、结构、乐器、语言）
    + summary + 段落和长短 + 原始场景内容（每场的视觉和讲话动作）。"""
    a = analysis or {}
    stage = stage or {}
    rk = a.get("region_key") or cfg.region_key(region, stage.get("region") or "")
    lang = a.get("vocal_language") or so.REGION_LANGUAGE.get(rk, "English")
    total = float(plan.get("total") or 0.0)
    lp = lyrics_plan(a, total)
    lo, hi = (a.get("bpm") or [0, 0])[:2]
    content = a.get("content") or ""
    desc = so.options()["content_desc"].get(content, "")
    lines = [
        "Setting region: " + (f"{region} ({region_en})" if region_en and region_en != region else (region or "(not set)")),
        "Era: " + (f"{era} ({era_en})" if era_en and era_en != era else (era or "(not set)")),
    ]
    if stage.get("stage"):
        lines.append("Story stage: " + str(stage.get("stage")))
    lines += [
        f"Type: {so.TYPE_NAMES.get(so.type_of(a), '')} ({so.type_of(a)})",
        "Content: " + content + (f" ({desc})" if desc else ""),
        "Mood: " + so.english(a.get("mood") or ""),
        "Melody: " + so.english(a.get("melody") or ""),
        "Rhythm groove: " + so.english(a.get("rhythm") or ""),
        f"Tempo: {a.get('tempo') or 'moderate'}" + (f", {lo}–{hi} BPM" if hi else ""),
        "Structure: " + so.english(a.get("structure") or ""),
        "Instruments: " + so.english(a.get("instruments") or ""),
        f"Language of the lyrics: {lang}",
        f"Song length: {_fmt(total)} seconds",
        "Summary (what the song expresses): " + summary_of(a, plan),
        "Sections in this order: " + " ".join(f"[{s}]" for s in lp["sections"]),
        f"Length: about {lp['lines']} sung lines in total, about {lp['syllables']} sung syllables "
        "(for Chinese or Japanese: characters), so it fits the song length.",
        "Original scene content (visual | speak/action):",
    ] + _scene_digest(plan, 6000)
    return "\n".join(lines)


def clean_lyrics(raw) -> str:
    """LLM 回的歌词 → 干净的文字（去掉 ``` 围栏、开头的「Lyrics:」、多余空行；太长按行截）。"""
    s = str(raw or "").replace("\r\n", "\n").strip()
    s = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", s).strip()
    s = re.sub(r"^(?:lyrics|歌词)\s*[:：]\s*", "", s, flags=re.I).strip()
    s = re.sub(r"[ \t]+\n", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    if len(s) > LYRICS_MAX:
        s = s[:LYRICS_MAX].rsplit("\n", 1)[0]
    return s


def write_lyrics(analysis: dict, plan: dict, region: str = "", era: str = "", stage: dict | None = None, *,
                 region_en: str = "", era_en: str = "", ask=None) -> tuple:
    """t482u:「生成歌词」：(歌词, 说明, 成功没有)。Strata 写；失败不编歌词，返回空。"""
    user = build_lyrics_input(analysis, plan, region, era, stage, region_en, era_en)
    started = time.monotonic()
    try:
        raw = (ask or (lambda s, u: ask_strata(s, u, timeout_s=STRATA_TIMEOUT_S * 2)))(LYRICS_SYSTEM, user)
    except Exception as exc:  # noqa: BLE001
        why = f"Strata 写歌词失败（{type(exc).__name__}: {str(exc)[:120]}）"
        print(f"[Strata 歌词] {why}")
        return "", why, False
    lyr = clean_lyrics(raw)
    if not re.search(r"\w", re.sub(r"\[[^\]\n]*\]", "", lyr)):
        return "", "Strata 没有写出歌词", False
    n = len([x for x in lyr.split("\n") if x.strip() and not re.fullmatch(r"\s*\[[^\]]*\]\s*", x)])
    why = f"Strata 写好歌词（{n} 行，{time.monotonic() - started:.1f} 秒）"
    print(f"[Strata 歌词] {why}")
    return lyr, why, True


def build_suno_sounds_prompt(analysis: dict, plan: dict, region: str = "", era: str = "", *,
                             region_en: str = "", era_en: str = "", stage_region: str = "",
                             limit: int = SUNO_LIMITS[SUNO_MODE_SOUNDS]) -> str:
    """t471u: Suno「Sounds」用的短提示（≤ 500 字）：先说音效和环境声，再带一点乐器和气氛。"""
    a = analysis or {}
    spec = cfg.music_spec(region, so.mood_base(a), era, stage_region)
    total = float(plan.get("total") or 0.0)
    mood = cfg.MOODS[spec["mood"]]["en"].split(",")[0]
    lo, hi = (a.get("bpm") or spec["bpm"])[:2]
    place = ", ".join(x for x in (region_en or region, era_en or era) if x)
    sfx = list(a.get("sfx") or [])
    amb = a.get("ambience") or ""
    for n_sfx, n_inst, with_place in ((6, 3, True), (4, 2, True), (3, 2, False), (2, 1, False), (1, 1, False)):
        cues = ", ".join(sfx[:n_sfx]) or "the scene's natural ambience"
        parts = [f"Please generate a {_fmt(total)}-second sound effect: {cues}"
                 + (f", over {amb}" if amb else "") + "."]
        if with_place and place:
            parts.append(f"Setting: {place}.")
        parts.append(f"Soft {', '.join(spec['instruments'][:n_inst])} underneath, {mood} mood, {lo}–{hi} BPM.")
        parts.append("No vocals, no singing, no speech.")
        text = " ".join(parts)
        if len(text) <= limit:
            return text
    return text[:limit].rsplit(" ", 1)[0]


def refit_analysis(analysis: dict, plan: dict) -> dict:
    """t474u: 最后一场秒数改了以后，把分析里的气氛发展对到新的总长度（超出的去掉，最后一段拉到结尾）。"""
    a = dict(analysis or {})
    total = float(plan.get("total") or 0.0)
    dev = []
    for d in a.get("development") or []:
        if not isinstance(d, dict):
            continue
        try:
            s0 = float(d.get("start"))
        except (TypeError, ValueError):
            continue
        if s0 >= total - 0.05:
            continue
        d = dict(d)
        d["end"] = round(min(float(d.get("end") or total), total), 1)
        dev.append(d)
    if dev:
        dev[-1]["end"] = round(total, 1)
    a["development"] = dev
    return normalize_analysis(a, plan)


def replace_prompt_seconds(text: str, old_total, new_total) -> tuple:
    """t474u: 用户改过的提示：只把总秒数换掉（"a 20.8-second"、"at 20.8 seconds"），别的字不动。返回 (新文字, 换了几处)。"""
    old_s, new_s = _fmt(float(old_total or 0.0)), _fmt(float(new_total or 0.0))
    if old_s == new_s:
        return text, 0
    pat = re.compile(rf"(?<![\d.]){re.escape(old_s)}(?=(?:\.0)?(?:-second|\s*-?\s*seconds?\b|\s*s\b|\s*秒))")
    return pat.subn(new_s, str(text or ""))


# t477u: 提示里实际写的总秒数（不假定是上一次的总长）
_TOTAL_RES = (re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)-second\b"),
              re.compile(r"end cleanly at (\d+(?:\.\d+)?)\s*seconds?\b", re.I))
_DEV_RE = re.compile(r"Mood development:.*?\.(?=\s|$)", re.S)
_RANGE_RE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)(\s*[–—-]\s*)(\d+(?:\.\d+)?)(\s*s\b)")


def prompt_total_seconds(text):
    """t477u: 提示里写的总秒数（"a 17-second …"、"end cleanly at 17 seconds"）；没写就 None。"""
    for pat in _TOTAL_RES:
        m = pat.search(str(text or ""))
        if m:
            return float(m.group(1))
    return None


def _scale_ranges(seg: str, total: float) -> tuple:
    """Mood development 里的「a–b s」按比例拉到 total（最后一段正好到 total）。"""
    ranges = list(_RANGE_RE.finditer(seg))
    if not ranges:
        return seg, 0
    last_end = float(ranges[-1].group(3))
    if last_end <= 0 or _fmt(last_end) == _fmt(total):
        return seg, 0
    r = total / last_end
    out, pos = [], 0
    for i, m in enumerate(ranges):
        a = _fmt(float(m.group(1)) * r)
        b = _fmt(total) if i == len(ranges) - 1 else _fmt(float(m.group(3)) * r)
        out.append(seg[pos:m.start()] + a + m.group(2) + b + m.group(4))
        pos = m.end()
    out.append(seg[pos:])
    return "".join(out), len(ranges)


def sync_prompt_seconds(text: str, total) -> tuple:
    """t477u: 提示里的总秒数（"a N-second"、"end cleanly at N seconds"）和 Mood development 的时间段
    都对到当前覆盖总长 total；用户改过的提示也一样（时间段按比例），别的字不动。返回 (新文字, 改了几处)。"""
    text = str(text or "")
    total = float(total or 0.0)
    if total <= 0 or not text:
        return text, 0
    m = _DEV_RE.search(text)
    head, dev, tail = (text[:m.start()], m.group(0), text[m.end():]) if m else (text, "", "")
    n = 0
    old = prompt_total_seconds(text)
    if old is not None and _fmt(old) != _fmt(total):
        head, a = replace_prompt_seconds(head, old, total)
        tail, b = replace_prompt_seconds(tail, old, total)
        n += a + b
    if dev:
        dev, c = _scale_ranges(dev, total)
        n += c
    return head + dev + tail, n


# ---------------- 5. 存档 ----------------

def coverage_key(plan_or_record) -> list:
    """t481u: 分析是给哪几场做的（场景 id 按顺序；只改最后一场秒数不算变）。plan 和存档记录都能用。"""
    segs = (plan_or_record or {}).get("segments") or (plan_or_record or {}).get("coverage") or []
    return [str(s.get("id") if s.get("id") is not None else f"#{s.get('index')}") for s in segs]


def analysis_coverage_of(record: dict) -> list:
    """存档里分析对应的覆盖：新记录有 analysis_coverage；旧记录按它的 coverage（当时就是按它分析的）。"""
    rec = record if isinstance(record, dict) else {}
    if isinstance(rec.get("analysis_coverage"), list):
        return [str(x) for x in rec["analysis_coverage"]]
    return coverage_key(rec) if rec.get("analysis") else []


def analysis_is_stale(analysis_cov, plan: dict) -> bool:
    """t481u: 分析对应的场和现在覆盖的场不一样 → 过期（要重新分析或问用户）。"""
    return list(analysis_cov or []) != coverage_key(plan)


def make_record(plan: dict, analysis: dict, prompt: str, *, region: str = "", era: str = "", stage: str = "",
                source: str = "strata", analysis_coverage=None, lyrics: str = "") -> dict:
    kind = so.type_of(analysis) if analysis else so.DEFAULT_TYPE
    return {
        "prompt": str(prompt or "").strip(),
        "analysis": analysis or {},
        "duration": float(plan.get("total") or 0.0),
        "count": int(plan.get("count") or 0),
        "requested": int(plan.get("requested") or 0),
        "coverage": [{"index": s["index"], "id": s.get("id"), "start": s["start"], "end": s["end"],
                      "seconds": s["seconds"], "full": s["full"]} for s in plan.get("segments") or []],
        "partial_seconds": plan.get("partial_seconds"),  # t474u: 最后那一场用了几秒
        "region": region or "", "era": era or "", "stage": stage or "",
        "analysis_source": source, "instrumental": kind != so.TYPE_SONG,
        "type": kind,  # t482u: 单选
        "lyrics": str(lyrics or "").strip(),  # t482u:「生成歌词」写的 / 手改的歌词
        "analysis_coverage": list(analysis_coverage) if analysis_coverage is not None else coverage_key(plan),
        "at": datetime.now().isoformat(timespec="seconds"),
    }


def save_record(scene: dict, record: dict) -> dict:
    """记在起始场；已有导入的音频（sfx_music_audio）不动，记录里保留它的路径。"""
    if not isinstance(scene, dict):
        raise TypeError("scene 必须是字典")
    old = scene.get(SFX_META_KEY) if isinstance(scene.get(SFX_META_KEY), dict) else {}
    rec = dict(record)
    if old.get("audio") and old.get("audio") == scene.get(SFX_AUDIO_KEY):
        rec.setdefault("previous_audio", old.get("audio"))
    scene[SFX_META_KEY] = rec
    return rec


SOUND_EFFECT_PREFIX = "soundeffect"  # t472u: 项目 media 里 Suno 音效的名字 soundeffect_<场景id>_<序号>.mp3


def _scene_tag(scene_or_id) -> str:
    sid = scene_or_id.get("id") if isinstance(scene_or_id, dict) else scene_or_id
    tag = re.sub(r"[^0-9A-Za-z_-]+", "_", str(sid if sid is not None else "").strip()).strip("_")
    return tag or "0"


def sound_effect_name(scene_or_id, number: int, ext: str = ".mp3") -> str:
    """t472u: soundeffect_<场景id>_<序号>.mp3（序号从 1 开始）。"""
    ext = ext if str(ext).startswith(".") else f".{ext}"
    return f"{SOUND_EFFECT_PREFIX}_{_scene_tag(scene_or_id)}_{int(number)}{ext.lower()}"


def _sound_effect_numbers(media_dir: str, scene_or_id) -> dict:
    """media_dir 里这一场已有的 soundeffect_<id>_<n>.*：{n: 文件名}。"""
    import os

    pat = re.compile(rf"^{SOUND_EFFECT_PREFIX}_{re.escape(_scene_tag(scene_or_id))}_(\d+)\.[A-Za-z0-9]+$")
    out = {}
    try:
        names = os.listdir(media_dir)
    except OSError:
        return out
    for name in names:
        m = pat.match(name)
        if m and os.path.isfile(os.path.join(media_dir, name)):
            out.setdefault(int(m.group(1)), name)
    return out


def next_sound_effect_paths(media_dir: str, scene_or_id, count: int, ext: str = ".mp3") -> list:
    """接着已有的最大序号往后排 count 个路径（不覆盖已有文件）。"""
    import os

    used = _sound_effect_numbers(media_dir, scene_or_id)
    n = max(used) if used else 0
    out = []
    while len(out) < count:
        n += 1
        path = os.path.join(media_dir, sound_effect_name(scene_or_id, n, ext))
        if not os.path.exists(path):
            out.append(path)
    return out


def scene_sound_effects(media_dir: str, scene: dict) -> list:
    """t472u:「编辑片段」的音频来源「音效」：这一场的 soundeffect_<id>_<n> 文件名，默认（sfx_music_audio）在最前，其余按序号。"""
    import os

    found = _sound_effect_numbers(media_dir, scene)
    names = [found[n] for n in sorted(found)]
    default = os.path.basename(str((scene or {}).get(SFX_AUDIO_KEY) or ""))
    if default in names:
        names.remove(default)
        names.insert(0, default)
    return names


def attach_audios(scene: dict, src_paths, record: dict, media_dir: str, seconds_of=None, *, mode: str = "") -> list:
    """t472u: Suno 下到 Windows「下载」的 mp3 → 拷贝进项目 media，改名 soundeffect_<场景id>_<序号>.mp3（序号接着排，不覆盖）。

    第一个是默认：scene["sfx_music_audio"]；这次的在 scene["sfx_music"]["audios"] 最前面（之前的留在后面）。
    「下载」里的原文件不动。返回新路径列表。"""
    import os

    srcs = [p for p in (src_paths or []) if p and os.path.isfile(p)]
    if not srcs:
        raise FileNotFoundError("没有可导入的音频")
    if not media_dir:
        raise ValueError("没有项目 media 文件夹")
    os.makedirs(media_dir, exist_ok=True)
    rec = dict(record or scene.get(SFX_META_KEY) or {})
    items, out = [], []
    for src in srcs:
        ext = os.path.splitext(src)[1].lower() or ".mp3"
        new = next_sound_effect_paths(media_dir, scene, 1, ext)[0]
        shutil.copy2(src, new)
        secs = 0.0
        if seconds_of:
            try:
                secs = float(seconds_of(new) or 0.0)
            except Exception:  # noqa: BLE001
                secs = 0.0
        base = os.path.basename(src)
        m = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", base)
        items.append({"path": new, "clip_id": m.group(1).lower() if m else "", "source": base,
                      "source_path": src, "seconds": round(secs, 2)})
        out.append(new)
    old = [i for i in (rec.get("audios") or []) if isinstance(i, dict) and i.get("path") not in out]
    rec["audios"] = items + old
    rec["audio"] = out[0]
    rec["audio_source"] = items[0]["source"]
    if items[0]["seconds"]:
        rec["audio_seconds"] = items[0]["seconds"]
    else:
        rec.pop("audio_seconds", None)
    if mode:
        rec["suno_mode"] = suno_mode(mode)
    scene[SFX_META_KEY] = rec
    scene[SFX_AUDIO_KEY] = out[0]
    return out


def set_default_audio(scene: dict, path: str) -> bool:
    """t471u: 把 audios 里的另一个设成默认（scene["sfx_music_audio"]）。"""
    rec = scene.get(SFX_META_KEY) if isinstance(scene.get(SFX_META_KEY), dict) else {}
    for item in rec.get("audios") or []:
        if item.get("path") == path:
            scene[SFX_AUDIO_KEY] = path
            rec["audio"] = path
            rec["audio_seconds"] = item.get("seconds") or rec.get("audio_seconds")
            return True
    return False


def attach_audio(scene: dict, src_path: str, record: dict, refresh, audio_seconds: float = 0.0) -> str:
    """Suno 生成的音频（下载的 mp3 / wav）存进项目：refresh_scene_media(scene, "sfx_music_audio", 后缀, 源文件, 保留源文件)。"""
    import os

    if not src_path or not os.path.isfile(src_path):
        raise FileNotFoundError(src_path)
    ext = os.path.splitext(src_path)[1].lower() or ".mp3"
    _old, new = refresh(scene, SFX_AUDIO_KEY, ext, src_path, True)
    rec = dict(record or scene.get(SFX_META_KEY) or {})
    rec["audio"] = new
    rec["audio_source"] = os.path.basename(src_path)
    if audio_seconds:
        rec["audio_seconds"] = round(float(audio_seconds), 2)
    scene[SFX_META_KEY] = rec
    return new
