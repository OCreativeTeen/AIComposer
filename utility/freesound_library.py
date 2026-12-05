# -*- coding: utf-8 -*-
"""从 Freesound 按分类找音效，试听，再按分类存到本地。

搜索和试听用免费的 API 钥匙（https://freesound.org/apiv2/apply ）。
留下的是网站给出的 mp3 试听文件，旁边写上作者、许可和原页面。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://freesound.org/apiv2/search/"
TOKEN_NAME = "_freesound_token.txt"
CATALOG_NAME = "_目录.json"
CATALOG_TEXT = "_目录.txt"
DOWNLOAD_GAP_S = 10
SMALL_LIMIT = 8
# 超过这个时长的录音先跳过，避免一条夜里的长雨声把后面的队列卡住。
MAX_KEEP_S = 8 * 60
# 单条试听最多下这么多、最多等 5 分钟。到了才放弃这一条，继续下一条。
MAX_DOWNLOAD_BYTES = 64 * 1024 * 1024
MAX_DOWNLOAD_S = 5 * 60
SEARCH_FIELDS = "id,name,username,license,duration,previews,description,tags"

# 本地大类, Freesound 大类, 子类。本地文件夹不再跟网站一一对应。
# 鸟类和其他动物都从网站的 Animals 里扫，人声和人的环境音都从 Human sounds 里扫。
CATEGORIES = (
    ("风声雨声水声", "Sound effects", "Natural elements and explosions"),
    ("自然环境", "Soundscapes", "Nature"),
    ("鸟类", "Sound effects", "Animals"),
    ("其他动物", "Sound effects", "Animals"),
    ("人声", "Sound effects", "Human sounds and actions"),
    ("人的环境音", "Sound effects", "Human sounds and actions"),
    ("机器引擎", "Sound effects", "Other mechanisms, engines, machines"),
    ("室内", "Soundscapes", "Indoors"),
    ("街道城市", "Soundscapes", "Urban"),
    ("不限分类", "", ""),
)

# 一个本地大类还要再扫的网站分类。机器引擎含车辆，室内含屋里器物。
EXTRA_SOURCES = {
    "机器引擎": (("Sound effects", "Vehicles"),),
    "室内": (("Sound effects", "Objects / House appliances"),),
}

MIN_SMALL = 5

_BIRD_FOLDERS = {
    "乌鸫叫", "企鹅", "信天翁叫", "凤头鹦鹉叫", "啄木鸟", "喜鹊叫", "喜鹊", "夜莺叫",
    "天鹅叫", "孔雀叫", "寒鸦叫", "山雀叫", "松鸦叫", "椋鸟叫", "椋鸟群", "渡鸦叫",
    "燕子叫", "燕子", "猫头鹰", "百灵叫", "知更鸟叫", "笑翠鸟叫", "红嘴山鸦叫",
    "红衣主教鸟叫", "莺叫", "金丝雀叫", "鸟叫", "鸟鸣", "鸡", "鸡叫", "公鸡", "鸥叫",
    "鸦叫", "乌鸦", "鸫叫", "鸭", "鸭叫", "鸭飞", "鸸鹋叫", "鸽叫", "鸽子叫", "鹅叫",
    "鹤叫", "鹤飞", "鹦鹉叫", "鹪鹩叫", "鹭叫", "鹮叫", "鹰叫", "鹳叫", "麻雀叫",
    "水鸟", "海鸥", "湿地鸟类", "街道鸟鸣",
}
_VOICE_FOLDERS = {
    "人声", "低语声", "口哨声", "叹息声", "呻吟声", "哭泣声", "哼唱声", "呼麦",
    "婴儿咿呀", "尖叫", "感叹词", "笑声", "说话声", "欢呼声", "哈欠声", "惊吓音效",
    "俄语对话", "历史讲述", "祈祷声", "国歌", "人群",
}
_AIR_FOLDERS = {"飞机", "飞机引擎", "直升机", "无人机"}
_VEHICLE_FOLDERS = {
    "汽车", "汽车引擎", "摩托车", "火车", "电车", "巴士", "船", "自行车", "救护车",
    "消防车", "警车", "地铁", "车门", "车门撞击", "公路卡车", "火车车厢", "隧道交通",
}
_MACHINE_FOLDERS = {"引擎声", "机器声", "机械声", "枪声", "金属撞击"}
_INDOOR_FROM_WEATHER = {"烹饪声", "开罐声", "开关声", "餐具碰撞", "砍木声"}
_HUMAN_FROM_WEATHER = {"刷牙声", "脚步声", "排泄声"}

_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def category_by_label(label: str) -> tuple[str, str, str]:
    for item in CATEGORIES:
        if item[0] == label:
            return item
    return CATEGORIES[0]


def match_library_folder(reply: str, menu: dict) -> tuple[str, str]:
    """从 Strata 的一行回答里认出已有的大类和小类。"""
    text = (reply or "").strip().splitlines()[0] if (reply or "").strip() else ""
    bigs = [name for name in menu if name]
    big = next((name for name in sorted(bigs, key=len, reverse=True) if name in text), "")
    if not big:
        return "", ""
    rest = text.split(big, 1)[-1]
    smalls = [name for name in (menu.get(big) or []) if name]
    small = next((name for name in sorted(smalls, key=len, reverse=True) if name in rest), "")
    if not small and "其他" in smalls:
        small = "其他"
    return big, small


def sources_for(label: str) -> list[tuple[str, str]]:
    """这个本地大类要去网站上扫的分类。没有对应网站分类时为空。"""
    for item in CATEGORIES:
        if item[0] != label:
            continue
        sources = []
        if item[1]:
            sources.append((item[1], item[2]))
        for extra in EXTRA_SOURCES.get(label, ()):
            if extra not in sources:
                sources.append(extra)
        return sources
    return []


def _sound_text(sound: dict) -> str:
    tags = sound.get("tags") if isinstance(sound, dict) else None
    if not isinstance(tags, list):
        tags = []
    parts = [str((sound or {}).get("name") or ""), " ".join(str(tag) for tag in tags), str((sound or {}).get("description") or "")]
    return " ".join(parts).lower()


def _looks_like_bird(text: str) -> bool:
    words = ("鸟", "鸡", "鸭", "鹅", "鸽", "鸦", "鹰", "鸥", "雀", "鹤", "鹦", "鹭", "鹳", "owl", "crow", "eagle", "duck", "chicken", "rooster", "gull", "sparrow", "pigeon", "hawk", "penguin", "seagull", "bird")
    return any(word in text for word in words)


def _looks_like_voice(text: str) -> bool:
    words = ("人声", "说话", "笑声", "哭", "歌唱", "低语", "尖叫", "voice", "speech", "talk", "laugh", "cry", "scream", "whisper", "sing", "dialogue", "conversation")
    return any(word in text for word in words)


def fits_big(label: str, sound: dict) -> bool:
    """网站这一条该不该留进当前点开的本地大类。鸟和人声从同一个网站分类里分开留。"""
    text = _sound_text(sound)
    if label in {"鸟类", "其他动物"}:
        return _looks_like_bird(text) == (label == "鸟类")
    if label in {"人声", "人的环境音"}:
        return _looks_like_voice(text) == (label == "人声")
    if label == "风声雨声水声" and (_looks_like_bird(text) or _looks_like_voice(text)):
        return False
    return True


def rehome_folder(big: str, small: str) -> tuple[str, str]:
    """按现在的文件夹，决定它该去的大类和小类。不满 5 条的归并另做。"""
    small = small or "其他"
    if small in _BIRD_FOLDERS:
        return "鸟类", small
    if big == "动物":
        if small == "人体":
            return "人的环境音", small
        return "其他动物", small
    if big == "咳嗽脚步人声":
        if small in _VOICE_FOLDERS:
            return "人声", small
        if small == "动物":
            return "其他动物", "其他"
        return "人的环境音", small
    if big == "车船飞机":
        if small in _AIR_FOLDERS:
            return "机器引擎", "飞机"
        if small == "风声":
            return "风声雨声水声", "风声"
        if small == "引擎":
            return "机器引擎", "车船"
        if small in _VEHICLE_FOLDERS or small in {"其他"}:
            return "机器引擎", "车船"
        return "机器引擎", small
    if big == "机器引擎":
        if small in _VEHICLE_FOLDERS or small in _AIR_FOLDERS:
            return "机器引擎", "飞机" if small in _AIR_FOLDERS else "车船"
        return "机器引擎", small
    if big in {"屋里器物", "室内环境"}:
        if small in _VEHICLE_FOLDERS:
            return "机器引擎", "车船"
        if small == "马蹄":
            return "其他动物", "马"
        if small in _VOICE_FOLDERS:
            return "人声", small if small != "人群" else "人声"
        return "室内", small
    if big == "风声雨声水声":
        if small in _VOICE_FOLDERS:
            return "人声", small
        if small in _HUMAN_FROM_WEATHER:
            return "人的环境音", small
        if small == "动物叫声":
            return "其他动物", "其他"
        if small == "昆虫声":
            return "其他动物", "昆虫"
        if small in _MACHINE_FOLDERS:
            return "机器引擎", small
        if small in _INDOOR_FROM_WEATHER:
            return "室内", small
        return "风声雨声水声", small
    if big == "自然环境":
        if small in {"大象", "鹿鸣", "昆虫", "蟋蟀"}:
            return "其他动物", "昆虫" if small in {"昆虫", "蟋蟀"} else small
        if small in {"城市环境", "寺庙", "隧道"}:
            return "街道城市", small
        if small == "船":
            return "机器引擎", "车船"
        return "自然环境", small
    if big == "街道城市":
        if small in _VOICE_FOLDERS:
            return "人声", "人声" if small in {"俄语对话", "历史讲述", "祈祷声", "国歌"} else small
        if small in _AIR_FOLDERS:
            return "机器引擎", "飞机"
        if small in _VEHICLE_FOLDERS:
            return "机器引擎", "车船"
        return "街道城市", small
    return big, small


def collapse_small(planned: list[tuple[str, str]], minimum: int = MIN_SMALL) -> list[tuple[str, str]]:
    """同一大类里不足 minimum 条的小类，收进「其他」。"""
    counts: dict[tuple[str, str], int] = {}
    for item in planned:
        counts[item] = counts.get(item, 0) + 1
    folded = []
    for big, small in planned:
        if small != "其他" and counts[(big, small)] < minimum:
            folded.append((big, "其他"))
        else:
            folded.append((big, small))
    return folded


def filter_text(category: str, subcategory: str) -> str:
    parts = []
    if category:
        parts.append(f'category:"{category}"')
    if subcategory:
        parts.append(f'subcategory:"{subcategory}"')
    return " ".join(parts)


def safe_name(text: str, limit: int = 60) -> str:
    cleaned = _BAD.sub(" ", str(text or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return (cleaned[:limit].rstrip(" .") or "sound")


def preview_mp3(sound: dict) -> str:
    previews = sound.get("previews") if isinstance(sound, dict) else None
    if not isinstance(previews, dict):
        return ""
    return str(previews.get("preview-hq-mp3") or previews.get("preview-lq-mp3") or "")


def sound_page(sound: dict) -> str:
    username = str((sound or {}).get("username") or "").strip()
    sound_id = (sound or {}).get("id")
    if not username or sound_id in (None, ""):
        return ""
    return f"https://freesound.org/people/{urllib.parse.quote(username)}/sounds/{int(sound_id)}/"


def sound_id(sound: dict) -> int:
    try:
        return int((sound or {}).get("id") or 0)
    except (TypeError, ValueError):
        return 0


def sound_blurb(sound: dict) -> str:
    """给 Strata 看的名字、标签和说明。说明只留前一段。"""
    name = str((sound or {}).get("name") or "").strip()
    tags = (sound or {}).get("tags") or []
    if not isinstance(tags, list):
        tags = []
    tag_text = " ".join(str(tag) for tag in tags[:12])
    description = re.sub(r"<[^>]+>", " ", str((sound or {}).get("description") or ""))
    description = re.sub(r"\s+", " ", description).strip()[:400]
    return f"名字：{name}\n标签：{tag_text}\n说明：{description}"


def assign_small(reply: str, existing: list[str], limit: int = SMALL_LIMIT) -> str:
    """优先用已经有的小类。到了上限就放进「其他」，不再越分越细。"""
    raw = (reply or "").strip().splitlines()[0] if (reply or "").strip() else ""
    if "：" in raw:
        raw = raw.split("：", 1)[1]
    elif ":" in raw:
        raw = raw.split(":", 1)[1]
    piece = re.split(r"[。．.，,、]", raw)[0].strip()
    if not piece:
        return "其他"
    text = safe_name(piece, 8)
    have = [name for name in existing if name]
    matches = [name for name in have if name == text or (name and name in text)]
    if matches:
        return max(matches, key=len)
    if not text or len(have) >= limit:
        return "其他"
    return text


def assign_refine(reply: str, existing: list[str], current: str = "") -> str:
    """再分细时用的小类名。已有的同名优先；从「其他」里分时，能并进已有小类就并进去。"""
    raw = (reply or "").strip().splitlines()[0] if (reply or "").strip() else ""
    if "：" in raw:
        raw = raw.split("：", 1)[1]
    elif ":" in raw:
        raw = raw.split(":", 1)[1]
    piece = re.split(r"[。．.，,、]", raw)[0].strip()
    if not piece:
        return ""
    text = safe_name(piece, 8)
    if not text or text == "sound":
        return ""
    have = [name for name in existing if name and name != "其他"]
    if text in have or text == "其他":
        return text
    if current == "其他":
        matches = [name for name in have if name in text]
        if matches:
            return max(matches, key=len)
    return text


def refine_assignments(reply: str, numbers: list[int], existing: list[str], current: str) -> dict[int, str]:
    """把 Strata 的逐行回答收成「编号 → 新小类」。还留在当前小类的不返回。"""
    allowed = {int(number) for number in numbers}
    plan: dict[int, str] = {}
    for line in (reply or "").splitlines():
        line = re.sub(r"^\s*[-*•]\s*", "", line).strip()
        match = re.match(r"^(\d+)\s*[:：,，]?\s*(.+)$", line)
        if not match:
            continue
        number = int(match.group(1))
        if number not in allowed:
            continue
        name = assign_refine(match.group(2), existing, current)
        if not name or name == current:
            continue
        plan[number] = name
        if name not in existing:
            existing.append(name)
    return plan


def kept_names(sound: dict) -> tuple[str, str]:
    """留下的 mp3 和旁边的说明，用同一个主文件名。"""
    sound_id = int((sound or {}).get("id") or 0)
    stem = f"{sound_id}_{safe_name((sound or {}).get('name') or '')}"
    return stem + ".mp3", stem + ".txt"


def credit_text(sound: dict) -> str:
    name = str((sound or {}).get("name") or "").strip()
    user = str((sound or {}).get("username") or "").strip()
    license_name = str((sound or {}).get("license") or "").strip()
    page = sound_page(sound)
    return "\n".join([
        name,
        f"作者 {user}" if user else "",
        f"许可 {license_name}" if license_name else "",
        page,
        "来自 Freesound。使用前看这一条的许可。",
    ]).strip() + "\n"


def read_token(root: str) -> str:
    env = (os.environ.get("FREESOUND_API_KEY") or "").strip()
    if env:
        return env
    path = os.path.join(root, TOKEN_NAME)
    if not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8") as handle:
        return handle.read().strip()


def write_token(root: str, token: str) -> str:
    os.makedirs(root, exist_ok=True)
    path = os.path.join(root, TOKEN_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(token.strip() + "\n")
    return path


def search_request(token: str, query: str, category: str, subcategory: str, page: int) -> urllib.request.Request:
    text = (query or "").strip()
    filt = filter_text(category, subcategory)
    params = {
        "query": text,
        "fields": SEARCH_FIELDS,
        "sort": "score" if text else "rating_desc",
        "page": str(max(1, int(page))),
        "page_size": "20",
        "token": token,
    }
    if filt:
        params["filter"] = filt
    url = API + "?" + urllib.parse.urlencode(params)
    return urllib.request.Request(url, headers={"User-Agent": "AIComposer"})


def sounds_from_response(payload: dict) -> tuple[list, int]:
    if not isinstance(payload, dict):
        return [], 0
    rows = [row for row in (payload.get("results") or []) if isinstance(row, dict)]
    try:
        count = int(payload.get("count") or 0)
    except (TypeError, ValueError):
        count = 0
    return rows, count


class FreesoundError(RuntimeError):
    pass


def _read_json(request: urllib.request.Request, timeout: float = 30.0) -> dict:
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            body = json.loads(exc.read().decode("utf-8", errors="replace"))
            detail = str(body.get("detail") or body.get("error") or "")
        except Exception:
            detail = ""
        if exc.code in (401, 403):
            raise FreesoundError("钥匙不对，或还没有申请。") from exc
        if exc.code == 429:
            raise FreesoundError("找得太勤，等一会儿再试。") from exc
        raise FreesoundError(detail or f"Freesound 没有返回（{exc.code}）。") from exc
    except urllib.error.URLError as exc:
        raise FreesoundError(f"连不上 Freesound：{exc.reason}") from exc
    try:
        payload = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise FreesoundError("Freesound 返回的不是音效列表。") from exc
    if not isinstance(payload, dict):
        raise FreesoundError("Freesound 返回的不是音效列表。")
    return payload


def search(token: str, query: str, category: str, subcategory: str, page: int) -> tuple[list, int]:
    if not (token or "").strip():
        raise FreesoundError("还没有 Freesound 钥匙。")
    payload = _read_json(search_request(token.strip(), query, category, subcategory, page))
    return sounds_from_response(payload)


def sound_seconds(sound: dict) -> float:
    try:
        return float((sound or {}).get("duration") or 0)
    except (TypeError, ValueError):
        return 0.0


def download(
    url: str,
    dest: str,
    timeout: float = MAX_DOWNLOAD_S,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
    max_seconds: float = MAX_DOWNLOAD_S,
    on_progress=None,
) -> str:
    """边下边写入。太大或太久就停下，不把整段读进内存。"""
    if not url:
        raise FreesoundError("这一条没有可听的文件。")
    folder = os.path.dirname(dest)
    if folder:
        os.makedirs(folder, exist_ok=True)
    part = dest + ".part"
    request = urllib.request.Request(url, headers={"User-Agent": "AIComposer"})
    got = 0
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            with open(part, "wb") as handle:
                while True:
                    if time.monotonic() - started > max_seconds:
                        raise FreesoundError("这一条下太久，先跳过。")
                    chunk = response.read(64 * 1024)
                    if not chunk:
                        break
                    got += len(chunk)
                    if got > max_bytes:
                        raise FreesoundError("这一条太大，先跳过。")
                    handle.write(chunk)
                    if on_progress is not None:
                        on_progress(got)
    except FreesoundError:
        _drop(part)
        raise
    except urllib.error.URLError as exc:
        _drop(part)
        raise FreesoundError(f"声音没有下来：{exc.reason}") from exc
    except TimeoutError as exc:
        _drop(part)
        raise FreesoundError("声音没有下来：超时") from exc
    except OSError as exc:
        _drop(part)
        raise FreesoundError(f"声音没有下来：{exc}") from exc
    if got <= 0:
        _drop(part)
        raise FreesoundError("声音是空的。")
    os.replace(part, dest)
    return dest


def _drop(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def cache_preview(root: str, sound: dict, on_progress=None) -> str:
    number = int((sound or {}).get("id") or 0)
    dest = os.path.join(root, "_试听", f"{number}.mp3")
    if os.path.isfile(dest) and os.path.getsize(dest) > 0:
        return dest
    return download(preview_mp3(sound), dest, on_progress=on_progress)


def keep(root: str, sound: dict, folder_name: str, small: str = "", on_progress=None) -> str:
    parts = [root, safe_name(folder_name, 40)]
    if small:
        parts.append(safe_name(small, 8))
    folder = os.path.join(*parts)
    mp3_name, note_name = kept_names(sound)
    dest = os.path.join(folder, mp3_name)
    if not (os.path.isfile(dest) and os.path.getsize(dest) > 0):
        cached = cache_preview(root, sound, on_progress=on_progress)
        os.makedirs(folder, exist_ok=True)
        with open(cached, "rb") as source, open(dest, "wb") as target:
            target.write(source.read())
    with open(os.path.join(folder, note_name), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(credit_text(sound))
    return dest


def catalog_path(root: str) -> str:
    return os.path.join(root, CATALOG_NAME)


def load_catalog(root: str) -> dict:
    path = catalog_path(root)
    if not os.path.isfile(path):
        return {"sounds": {}, "page": {}}
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return {"sounds": {}, "page": {}}
    if not isinstance(payload, dict):
        return {"sounds": {}, "page": {}}
    sounds = payload.get("sounds") if isinstance(payload.get("sounds"), dict) else {}
    page = payload.get("page") if isinstance(payload.get("page"), dict) else {}
    return {"sounds": sounds, "page": page}


def _catalog_lines(catalog: dict) -> str:
    grouped: dict[str, dict[str, list]] = {}
    for item in (catalog.get("sounds") or {}).values():
        if not isinstance(item, dict):
            continue
        big = str(item.get("big") or "")
        small = str(item.get("small") or "其他")
        grouped.setdefault(big, {}).setdefault(small, []).append(item)
    lines = []
    for label, _category, _sub in CATEGORIES:
        if not _category:
            continue
        lines.append(label)
        smalls = grouped.get(label) or {}
        if not smalls:
            lines.append("  （还没有）")
            continue
        for small in sorted(smalls):
            lines.append(f"  {small}")
            for item in smalls[small]:
                filename = os.path.basename(str(item.get("file") or "")) or str(item.get("name") or "")
                mark = "\tdeleted" if item.get("deleted") else ""
                origin_big = str(item.get("origin_big") or "")
                origin_small = str(item.get("origin_small") or "")
                if item.get("manual") and (origin_big != big or origin_small != small):
                    mark += f"\torigin:{origin_big}/{origin_small}"
                lines.append(f"    {filename}{mark}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def save_catalog(root: str, catalog: dict) -> None:
    os.makedirs(root, exist_ok=True)
    text = json.dumps(catalog, ensure_ascii=False, indent=2)
    with open(catalog_path(root), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    with open(os.path.join(root, CATALOG_TEXT), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(_catalog_lines(catalog))


def remember(root: str, catalog: dict, sound: dict, big: str, small: str, dest: str) -> None:
    number = sound_id(sound)
    if not number:
        return
    sounds = catalog.setdefault("sounds", {})
    previous = sounds.get(str(number))
    if isinstance(previous, dict) and previous.get("manual"):
        if sound.get("name"):
            previous["name"] = str(sound.get("name"))
        sounds[str(number)] = previous
        save_catalog(root, catalog)
        return
    entry = {
        "name": str(sound.get("name") or ""),
        "big": big,
        "small": small,
        "file": os.path.relpath(dest, root),
        "origin_big": big,
        "origin_small": small,
    }
    if isinstance(previous, dict):
        if previous.get("origin_big"):
            entry["origin_big"] = previous.get("origin_big")
            entry["origin_small"] = previous.get("origin_small") or ""
        if previous.get("deleted"):
            entry["deleted"] = True
    sounds[str(number)] = entry
    save_catalog(root, catalog)


def deleted_ids(catalog: dict) -> set[int]:
    """用户标成不要了的编号。文件还在，只是列表里可以藏起来。"""
    found: set[int] = set()
    for key, item in (catalog.get("sounds") or {}).items():
        if not isinstance(item, dict) or not item.get("deleted"):
            continue
        try:
            found.add(int(key))
        except (TypeError, ValueError):
            continue
    return found


def mark_deleted(
    root: str,
    catalog: dict,
    number: int,
    name: str = "",
    big: str = "",
    small: str = "",
    path: str = "",
) -> None:
    """在目录上加 deleted，不删文件。"""
    if not number:
        return
    sounds = catalog.setdefault("sounds", {})
    item = sounds.get(str(number))
    if not isinstance(item, dict):
        rel = ""
        if path:
            try:
                rel = os.path.relpath(path, root)
            except ValueError:
                rel = path
        item = {"name": name, "big": big, "small": small, "file": rel}
    item["deleted"] = True
    sounds[str(number)] = item
    save_catalog(root, catalog)


def kept_ids(root: str) -> set[int]:
    """已经落在分类文件夹里的编号。试听缓存不算。"""
    found: set[int] = set()
    if not os.path.isdir(root):
        return found
    for dirpath, dirnames, files in os.walk(root):
        dirnames[:] = [name for name in dirnames if not name.startswith("_")]
        if os.path.abspath(dirpath) == os.path.abspath(root):
            continue
        for name in files:
            match = re.match(r"^(\d+)_.*\.mp3$", name, re.I)
            if match:
                found.add(int(match.group(1)))
    return found


def known_ids(root: str, catalog: dict | None = None) -> set[int]:
    catalog = catalog if catalog is not None else load_catalog(root)
    found = set(kept_ids(root))
    for key in (catalog.get("sounds") or {}):
        try:
            found.add(int(key))
        except (TypeError, ValueError):
            continue
    for key, reason in (catalog.get("skip") or {}).items():
        if "下太久" in str(reason):
            continue
        try:
            found.add(int(key))
        except (TypeError, ValueError):
            continue
    return found


def _inside(root: str, path: str) -> bool:
    root_abs = os.path.abspath(root)
    path_abs = os.path.abspath(path)
    try:
        return os.path.commonpath([root_abs, path_abs]) == root_abs
    except ValueError:
        return False


def purge_sounds(root: str, catalog: dict, paths: list[str]) -> int:
    """从磁盘删掉这些 mp3 和旁边的说明。编号记成用户删除，扫描时不再下载。"""
    sounds = catalog.setdefault("sounds", {})
    skip = catalog.setdefault("skip", {})
    removed = 0
    for path in paths:
        if not path or not _inside(root, path):
            continue
        abs_path = os.path.abspath(path)
        if os.path.basename(os.path.dirname(abs_path)).startswith("_"):
            continue
        if not os.path.isfile(abs_path):
            continue
        try:
            os.remove(abs_path)
        except OSError:
            continue
        removed += 1
        if abs_path.lower().endswith(".mp3"):
            note = abs_path[:-4] + ".txt"
            if os.path.isfile(note):
                try:
                    os.remove(note)
                except OSError:
                    pass
        match = re.match(r"^(\d+)_", os.path.basename(abs_path))
        if not match:
            continue
        number = match.group(1)
        sounds.pop(number, None)
        skip[number] = "用户删除"
    return removed


def purge_small_folder(root: str, catalog: dict, big: str, small: str) -> int:
    """删掉一个第二层小类文件夹和里面的声音。"""
    if not big or not small:
        return 0
    folder = os.path.join(root, safe_name(big, 40), safe_name(small, 8))
    if not _inside(root, folder) or os.path.abspath(folder) == os.path.abspath(root):
        return 0
    if not os.path.isdir(folder):
        return 0
    paths = [
        os.path.join(folder, name)
        for name in os.listdir(folder)
        if name.lower().endswith(".mp3")
    ]
    removed = purge_sounds(root, catalog, paths)
    shutil.rmtree(folder, ignore_errors=True)
    return removed


def remember_skip(root: str, catalog: dict, sound: dict, reason: str) -> None:
    """太长或下不下来的编号记下来，下次打开不再卡在同一条上。"""
    number = sound_id(sound)
    if not number:
        return
    catalog.setdefault("skip", {})[str(number)] = reason
    save_catalog(root, catalog)


def manual_ids(catalog: dict) -> set[int]:
    """用户拖进去的编号。显示按这个分类，原来的分类留在 origin_big / origin_small。"""
    found: set[int] = set()
    for key, item in (catalog.get("sounds") or {}).items():
        if not isinstance(item, dict) or not item.get("manual"):
            continue
        try:
            found.add(int(key))
        except (TypeError, ValueError):
            continue
    return found


def relocate_sound(root: str, catalog: dict, number: int, big: str, new_small: str, manual: bool = False) -> str:
    """把一条已留下的声音挪到第二层小类。原来的大类和小类留在 origin，不跟着改。"""
    if not number or not new_small:
        return ""
    sounds = catalog.setdefault("sounds", {})
    item = sounds.get(str(number))
    if not isinstance(item, dict):
        item = {"name": "", "big": "", "small": "", "file": ""}
    old_mp3 = ""
    recorded = str(item.get("file") or "")
    if recorded:
        candidate = os.path.join(root, recorded)
        if os.path.isfile(candidate):
            old_mp3 = candidate
    if not old_mp3:
        old_mp3 = _find_kept_mp3(root, big, number)
    if not old_mp3:
        return ""
    dest_dir = os.path.join(root, safe_name(big, 40), safe_name(new_small, 8))
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, os.path.basename(old_mp3))
    if os.path.abspath(dest) != os.path.abspath(old_mp3):
        if os.path.exists(dest):
            os.remove(dest)
        os.replace(old_mp3, dest)
        if old_mp3.lower().endswith(".mp3"):
            old_txt = old_mp3[:-4] + ".txt"
            new_txt = dest[:-4] + ".txt"
            if os.path.isfile(old_txt):
                if os.path.exists(new_txt):
                    os.remove(new_txt)
                os.replace(old_txt, new_txt)
        _remove_empty_dir(os.path.dirname(old_mp3))
    if "origin_big" not in item:
        src_big, src_small = _place_of(root, old_mp3)
        item["origin_big"] = str(item.get("big") or src_big)
        item["origin_small"] = str(item.get("small") or src_small)
    if manual:
        item["manual"] = True
    item["big"] = big
    item["small"] = new_small
    item["file"] = os.path.relpath(dest, root)
    if not item.get("name"):
        item["name"] = os.path.basename(dest)[:-4]
    sounds[str(number)] = item
    return dest


def _place_of(root: str, path: str) -> tuple[str, str]:
    rel = os.path.relpath(os.path.dirname(path), root)
    parts = [part for part in rel.split(os.sep) if part and part != "."]
    big = parts[0] if parts else ""
    small = parts[1] if len(parts) > 1 else ""
    return big, small


def _walk_mp3(base: str, number: int) -> str:
    if not os.path.isdir(base):
        return ""
    prefix = f"{int(number)}_"
    for dirpath, dirnames, files in os.walk(base):
        dirnames[:] = [name for name in dirnames if not name.startswith("_")]
        for name in files:
            if name.lower().endswith(".mp3") and name.startswith(prefix):
                return os.path.join(dirpath, name)
    return ""


def _find_kept_mp3(root: str, big: str, number: int) -> str:
    found = _walk_mp3(os.path.join(root, safe_name(big, 40)), number)
    if found or not os.path.isdir(root):
        return found
    for name in sorted(os.listdir(root)):
        if name.startswith("_"):
            continue
        found = _walk_mp3(os.path.join(root, name), number)
        if found:
            return found
    return ""


def _remove_empty_dir(path: str) -> None:
    try:
        if os.path.isdir(path) and not os.listdir(path):
            os.rmdir(path)
    except OSError:
        pass


def small_names(root: str, big: str) -> list[str]:
    path = os.path.join(root, safe_name(big, 40))
    if not os.path.isdir(path):
        return []
    names = []
    for name in sorted(os.listdir(path)):
        if name.startswith("_"):
            continue
        if os.path.isdir(os.path.join(path, name)):
            names.append(name)
    return names


def local_sounds(root: str, big: str, small: str = "") -> list[dict]:
    """这一层文件夹里的 mp3。small 空着就带上大类下面所有小类。"""
    base = os.path.join(root, safe_name(big, 40))
    if small:
        base = os.path.join(base, safe_name(small, 8))
    rows = []
    if not os.path.isdir(base):
        return rows
    for dirpath, dirnames, files in os.walk(base):
        dirnames[:] = [name for name in dirnames if not name.startswith("_")]
        for name in sorted(files):
            if not name.lower().endswith(".mp3"):
                continue
            path = os.path.join(dirpath, name)
            match = re.match(r"^(\d+)_", name)
            rows.append({
                "id": int(match.group(1)) if match else 0,
                "name": name[:-4],
                "path": path,
            })
    return rows


def _kept_rows(root: str) -> list[dict]:
    rows = []
    if not os.path.isdir(root):
        return rows
    for big_name in os.listdir(root):
        if big_name.startswith("_"):
            continue
        big_path = os.path.join(root, big_name)
        if not os.path.isdir(big_path):
            continue
        for dirpath, dirnames, files in os.walk(big_path):
            dirnames[:] = [name for name in dirnames if not name.startswith("_")]
            rel = os.path.relpath(dirpath, big_path)
            small = "" if rel == "." else rel.split(os.sep)[0]
            for name in files:
                if not name.lower().endswith(".mp3"):
                    continue
                match = re.match(r"^(\d+)_", name)
                rows.append({
                    "id": int(match.group(1)) if match else 0,
                    "big": big_name,
                    "small": small,
                    "path": os.path.join(dirpath, name),
                    "name": name,
                })
    return rows


def _move_pair(src: str, dest: str) -> bool:
    if os.path.abspath(src) == os.path.abspath(dest):
        return False
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if os.path.exists(dest):
        os.remove(dest)
    os.replace(src, dest)
    if src.lower().endswith(".mp3"):
        old_txt = src[:-4] + ".txt"
        new_txt = dest[:-4] + ".txt"
        if os.path.isfile(old_txt):
            if os.path.exists(new_txt):
                os.remove(new_txt)
            os.replace(old_txt, new_txt)
    return True


def _remove_empty_tree(root: str) -> None:
    for dirpath, _dirnames, _files in os.walk(root, topdown=False):
        if os.path.abspath(dirpath) == os.path.abspath(root):
            continue
        if os.path.basename(dirpath).startswith("_"):
            continue
        try:
            if os.path.isdir(dirpath) and not os.listdir(dirpath):
                os.rmdir(dirpath)
        except OSError:
            pass


def rehome_library(root: str) -> dict:
    """按新的大类挪动已经留下的声音，并改目录。原来的大类小类留在 origin。"""
    rows = _kept_rows(root)
    planned = [rehome_folder(row["big"], row["small"]) for row in rows]
    homes = collapse_small(planned)
    catalog = load_catalog(root)
    sounds = catalog.setdefault("sounds", {})
    moved = 0
    folded = 0
    for row, (new_big, new_small), (old_big_plan, old_small_plan) in zip(rows, homes, planned):
        if new_small == "其他" and old_small_plan != "其他":
            folded += 1
        dest_dir = os.path.join(root, safe_name(new_big, 40), safe_name(new_small, 8))
        dest = os.path.join(dest_dir, row["name"])
        if _move_pair(row["path"], dest):
            moved += 1
        number = row["id"]
        if not number:
            continue
        item = sounds.get(str(number))
        if not isinstance(item, dict):
            item = {"name": row["name"][:-4], "big": row["big"], "small": row["small"], "file": ""}
        if "origin_big" not in item:
            item["origin_big"] = row["big"]
            item["origin_small"] = row["small"] or "其他"
        item["big"] = new_big
        item["small"] = new_small
        item["file"] = os.path.relpath(dest, root)
        sounds[str(number)] = item
    save_catalog(root, catalog)
    _remove_empty_tree(root)
    counts: dict[str, int] = {}
    for new_big, _small in homes:
        counts[new_big] = counts.get(new_big, 0) + 1
    return {"files": len(rows), "moved": moved, "folded": folded, "counts": counts}
