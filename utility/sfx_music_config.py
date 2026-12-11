# -*- coding: utf-8 -*-
"""t470u: 「音效」按钮用的配置表：地域 × 气氛 → 主要乐器、风格、节奏。

改这里就行，也可以在同一目录放一个 sfx_music_table.json 覆盖 / 扩展（见 load_overrides）：
  {"moods": {"festive": {"zh": "喜庆", "en": "festive", "bpm": [100, 130], "intensity": 4}},
   "regions": {"china": {"festive": {"instruments": ["suona", "gongs"], "style": "...", "rhythm": "..."}}},
   "region_aliases": {"朝鲜": "china"}}

- MOODS：Strata 只能从这些气氛里选（key 用英文），每个带中文名、默认 BPM 范围和强度（1–5）。
- REGION_ALIASES：项目「地域」（故事窗口的 setting_region）→ 表里的地域；没有的一律 generic。
- TABLE[地域][气氛] = {"instruments": [...], "style": "...", "rhythm": "..."}；
  某地域缺某个气氛时用 generic 的那一格，再把这地域的 palette 放在乐器最前面。
- ERA_TWEAKS[地域][古代 / 近现代]：时代对乐器的增减和一句风格补充。
"""
import copy
import json
import os

MOODS = {
    "joyful": {"zh": "欢乐", "en": "joyful, celebratory", "bpm": [100, 128], "intensity": 4},
    "calm": {"zh": "舒缓", "en": "calm, soothing", "bpm": [60, 80], "intensity": 2},
    "tense": {"zh": "紧张", "en": "tense, suspenseful", "bpm": [96, 124], "intensity": 4},
    "dangerous": {"zh": "危险", "en": "dangerous, threatening", "bpm": [110, 140], "intensity": 5},
    "horror": {"zh": "恐怖", "en": "eerie, horror", "bpm": [50, 76], "intensity": 4},
    "sad": {"zh": "悲伤", "en": "sad, sorrowful", "bpm": [56, 76], "intensity": 2},
    "lively": {"zh": "活泼", "en": "lively, bustling", "bpm": [108, 132], "intensity": 3},
    "bright": {"zh": "清新", "en": "fresh, bright, airy", "bpm": [84, 108], "intensity": 2},
    "solemn": {"zh": "庄严", "en": "solemn, ceremonial", "bpm": [56, 76], "intensity": 3},
    "romantic": {"zh": "浪漫", "en": "romantic, tender", "bpm": [64, 88], "intensity": 2},
    "mysterious": {"zh": "神秘", "en": "mysterious, curious", "bpm": [64, 90], "intensity": 3},
    "heroic": {"zh": "豪迈", "en": "heroic, triumphant", "bpm": [100, 130], "intensity": 5},
    "nostalgic": {"zh": "怀旧", "en": "nostalgic, wistful", "bpm": [64, 84], "intensity": 2},
    "playful": {"zh": "诙谐", "en": "playful, comic", "bpm": [104, 132], "intensity": 3},
}

# 中文 / 英文的近义词 → MOODS 的 key（Strata 回了别的词时用）
MOOD_SYNONYMS = {
    "欢乐": "joyful", "喜悦": "joyful", "喜庆": "joyful", "高兴": "joyful", "happy": "joyful", "celebratory": "joyful",
    "festive": "joyful", "cheerful": "joyful", "joy": "joyful",
    "舒缓": "calm", "平静": "calm", "安静": "calm", "宁静": "calm", "soothing": "calm", "peaceful": "calm", "relaxed": "calm",
    "紧张": "tense", "悬疑": "tense", "suspense": "tense", "suspenseful": "tense", "anxious": "tense",
    "危险": "dangerous", "危急": "dangerous", "danger": "dangerous", "threatening": "dangerous", "action": "dangerous",
    "恐怖": "horror", "惊悚": "horror", "阴森": "horror", "eerie": "horror", "scary": "horror", "creepy": "horror",
    "悲伤": "sad", "哀伤": "sad", "伤感": "sad", "sorrowful": "sad", "melancholy": "sad", "melancholic": "sad", "grief": "sad",
    "活泼": "lively", "热闹": "lively", "活跃": "lively", "bustling": "lively", "energetic": "lively", "busy": "lively",
    "清新": "bright", "清爽": "bright", "明快": "bright", "fresh": "bright", "airy": "bright", "light": "bright",
    "庄严": "solemn", "肃穆": "solemn", "隆重": "solemn", "ceremonial": "solemn", "majestic": "solemn", "sacred": "solemn",
    "浪漫": "romantic", "温柔": "romantic", "温馨": "romantic", "tender": "romantic", "warm": "romantic", "love": "romantic",
    "神秘": "mysterious", "mystery": "mysterious", "curious": "mysterious", "magical": "mysterious",
    "豪迈": "heroic", "英雄": "heroic", "激昂": "heroic", "壮阔": "heroic", "triumphant": "heroic", "epic": "heroic",
    "怀旧": "nostalgic", "思念": "nostalgic", "wistful": "nostalgic", "reflective": "nostalgic",
    "诙谐": "playful", "滑稽": "playful", "俏皮": "playful", "comic": "playful", "funny": "playful", "humorous": "playful",
}

# 项目「地域」→ 表里的地域
REGION_ALIASES = {
    "中国": "china", "china": "china", "chinese": "china", "中国神话": "china",
    "日本": "japan", "japan": "japan", "japanese": "japan",
    "欧洲": "western", "美国": "western", "西方": "western", "西方神话": "western",
    "europe": "western", "the united states": "western",
    "america": "western", "western": "western",
    "中东": "middle_east", "阿拉伯": "middle_east", "埃及": "middle_east", "the middle east": "middle_east",
    "middle east": "middle_east", "arab": "middle_east", "egypt": "middle_east",
}

REGION_LABELS = {"china": "中国", "japan": "日本", "western": "西方", "middle_east": "中东 / 阿拉伯", "generic": "通用"}

# 地域的底色乐器（借用 generic 那一格时放在最前面）
PALETTES = {
    "china": ["guzheng", "dizi", "erhu"],
    "japan": ["koto", "shakuhachi", "shamisen"],
    "western": ["string ensemble", "piano"],
    "middle_east": ["oud", "ney", "qanun"],
    "generic": [],
}

TABLE = {
    "china": {
        "joyful": {"instruments": ["Jiangnan sizhu ensemble (dizi, erhu, pipa, yangqin, sheng)", "light gongs and drums (luogu)"],
                   "style": "Jiangnan sizhu silk-and-bamboo music, festive and full of joy", "rhythm": "bouncy 2/4, bright lively pulse"},
        "calm": {"instruments": ["guqin", "xiao (vertical bamboo flute)", "soft guzheng"],
                 "style": "Chinese literati music, spacious and soothing", "rhythm": "free, slow flowing rubato"},
        "tense": {"instruments": ["pipa tremolo and rapid plucking", "tanggu drum", "low erhu"],
                  "style": "Chinese pipa suspense, taut and restless", "rhythm": "pulsing ostinato that tightens"},
        "dangerous": {"instruments": ["pipa sweeping strums (saoxian)", "big drum (dagu)", "gongs and cymbals", "suona stabs"],
                      "style": "Chinese martial danger, like the pipa piece Ambush from Ten Sides", "rhythm": "fast driving drums, sudden accents"},
        "horror": {"instruments": ["xun (clay ocarina)", "guqin harmonics", "bowed cymbal", "stone chime (qing)"],
                   "style": "eerie Chinese ghost-story atmosphere, sparse and cold", "rhythm": "very slow, irregular, long silences"},
        "sad": {"instruments": ["erhu solo", "soft guzheng", "xiao"],
                "style": "sorrowful Chinese erhu lament", "rhythm": "slow rubato, sighing phrases"},
        "lively": {"instruments": ["guzheng glissandi and fast plucking", "dizi", "small drums"],
                   "style": "lively Chinese guzheng folk music, sparkling", "rhythm": "quick, light, running notes"},
        "bright": {"instruments": ["yangqin (hammered dulcimer)", "dizi", "light pipa"],
                   "style": "fresh and bright Chinese yangqin melody, clear like morning air", "rhythm": "gentle, crisp moderate pulse"},
        "solemn": {"instruments": ["bianzhong bronze bells", "guqin", "sheng", "large temple drum"],
                   "style": "Chinese court ritual music (yayue), dignified", "rhythm": "slow, steady, ceremonial strokes"},
        "romantic": {"instruments": ["guzheng and xiao duet", "erhu"],
                     "style": "tender Chinese love theme", "rhythm": "slow, flowing, legato"},
        "mysterious": {"instruments": ["xun", "xiao", "guqin harmonics", "temple wind chimes"],
                       "style": "mysterious Chinese atmosphere, misty and curious", "rhythm": "slow, floating, open"},
        "heroic": {"instruments": ["suona", "big drums (dagu)", "pipa", "gongs"],
                   "style": "heroic Chinese martial music, broad and rousing", "rhythm": "strong march-like beat"},
        "nostalgic": {"instruments": ["erhu", "guzheng", "dizi"],
                      "style": "wistful Chinese folk melody", "rhythm": "slow, gently swaying"},
        "playful": {"instruments": ["dizi", "banhu", "woodblock (bangzi)", "small gong"],
                    "style": "playful Chinese folk opera flavour, light and comic", "rhythm": "hopping, syncopated"},
    },
    "japan": {
        "joyful": {"instruments": ["shinobue flute", "shamisen", "taiko", "chanchiki hand gong"],
                   "style": "Japanese matsuri festival music, celebratory", "rhythm": "bouncy festival beat"},
        "calm": {"instruments": ["shakuhachi", "koto"], "style": "Japanese zen music, calm and spacious",
                 "rhythm": "free, breath-paced"},
        "tense": {"instruments": ["shamisen tremolo", "taiko", "hyoshigi wooden clappers"],
                  "style": "Japanese kabuki-style suspense", "rhythm": "accelerating hyoshigi clicks and taiko"},
        "dangerous": {"instruments": ["odaiko big drums", "shakuhachi growls", "biwa strikes"],
                      "style": "Japanese samurai danger, aggressive", "rhythm": "fast thunderous taiko"},
        "horror": {"instruments": ["breathy shakuhachi", "biwa", "noh flute (nohkan)", "kotsuzumi drum"],
                   "style": "Japanese noh / kaidan ghost-story horror, cold and sparse", "rhythm": "very slow, irregular, long silences"},
        "sad": {"instruments": ["shakuhachi solo", "koto"], "style": "melancholic Japanese shakuhachi lament",
                "rhythm": "slow rubato"},
        "lively": {"instruments": ["tsugaru shamisen", "shinobue", "taiko"],
                   "style": "lively Japanese folk (min'yo), energetic", "rhythm": "quick driving strums"},
        "bright": {"instruments": ["koto", "shinobue", "furin wind chimes"],
                   "style": "fresh and bright Japanese spring melody", "rhythm": "gentle moderate pulse"},
        "solemn": {"instruments": ["gagaku ensemble (sho, hichiriki, ryuteki)", "temple bell (bonsho)"],
                   "style": "Japanese court gagaku, sacred and ceremonial", "rhythm": "very slow, stately"},
        "romantic": {"instruments": ["koto and shakuhachi duet"], "style": "tender Japanese love theme",
                     "rhythm": "slow, flowing"},
        "mysterious": {"instruments": ["sho mouth organ", "biwa", "shakuhachi"],
                       "style": "mysterious Japanese shrine atmosphere", "rhythm": "slow, floating"},
        "heroic": {"instruments": ["odaiko", "shinobue", "shamisen"], "style": "heroic Japanese taiko, rousing",
                   "rhythm": "strong pounding beat"},
        "nostalgic": {"instruments": ["koto", "shakuhachi"], "style": "wistful Japanese folk melody",
                      "rhythm": "slow, swaying"},
        "playful": {"instruments": ["shamisen", "shinobue", "woodblocks"], "style": "playful Japanese comic folk tune",
                    "rhythm": "hopping, light"},
    },
    "western": {
        "joyful": {"instruments": ["string ensemble", "woodwinds", "glockenspiel", "light brass"],
                   "style": "joyful orchestral film score", "rhythm": "bright 6/8 or 4/4, upbeat"},
        "calm": {"instruments": ["solo piano", "soft strings", "harp"], "style": "calm cinematic piano and strings",
                 "rhythm": "slow, legato"},
        "tense": {"instruments": ["staccato string ostinato", "low brass", "timpani"],
                  "style": "tense thriller film score", "rhythm": "driving ostinato that tightens"},
        "dangerous": {"instruments": ["low brass", "pounding cinematic drums", "aggressive strings"],
                      "style": "dangerous action film score", "rhythm": "fast, hard-hitting"},
        "horror": {"instruments": ["dissonant string clusters", "prepared piano", "dark drones"],
                   "style": "horror film score, eerie and unsettling", "rhythm": "slow, irregular, sudden stings"},
        "sad": {"instruments": ["cello solo", "piano", "soft strings"], "style": "sad cinematic elegy",
                "rhythm": "slow, sighing"},
        "lively": {"instruments": ["pizzicato strings", "woodwinds", "light percussion"],
                   "style": "lively orchestral scherzo", "rhythm": "quick, bouncy"},
        "bright": {"instruments": ["acoustic guitar", "piano", "flute", "light strings"],
                   "style": "fresh, bright, airy acoustic score", "rhythm": "gentle moderate pulse"},
        "solemn": {"instruments": ["pipe organ", "low strings", "French horns"], "style": "solemn ceremonial score",
                   "rhythm": "slow, stately"},
        "romantic": {"instruments": ["piano", "lush strings", "solo violin"], "style": "romantic film score",
                     "rhythm": "slow, flowing"},
        "mysterious": {"instruments": ["celesta", "harp", "muted strings", "ambient synth pad"],
                       "style": "mysterious magical score", "rhythm": "slow, floating"},
        "heroic": {"instruments": ["full brass", "strings", "big orchestral drums"], "style": "heroic epic orchestral score",
                   "rhythm": "strong march-like beat"},
        "nostalgic": {"instruments": ["piano", "strings", "acoustic guitar"], "style": "nostalgic warm score",
                      "rhythm": "slow, gently swaying"},
        "playful": {"instruments": ["pizzicato strings", "bassoon", "clarinet", "woodblock"],
                    "style": "playful comic score", "rhythm": "hopping, staccato"},
    },
    "middle_east": {
        "joyful": {"instruments": ["oud", "qanun", "darbuka", "riq tambourine"],
                   "style": "joyful Arabic celebration music in maqam Rast", "rhythm": "maqsum rhythm, festive"},
        "calm": {"instruments": ["ney flute", "oud", "soft qanun"], "style": "calm Arabic taqsim in maqam Bayati",
                 "rhythm": "free, slow improvisation"},
        "tense": {"instruments": ["oud tremolo", "darbuka", "frame drum (daf)"],
                  "style": "tense Middle Eastern suspense in maqam Hijaz", "rhythm": "tightening darbuka pulse"},
        "dangerous": {"instruments": ["mizmar", "large frame drums", "darbuka", "low oud"],
                      "style": "dangerous Middle Eastern battle music", "rhythm": "fast, driving"},
        "horror": {"instruments": ["breathy ney", "bowed kamancheh", "dark drone", "bendir"],
                   "style": "eerie desert night horror", "rhythm": "slow, irregular"},
        "sad": {"instruments": ["ney", "oud", "kamancheh"], "style": "sorrowful Arabic lament in maqam Saba",
                "rhythm": "slow rubato"},
        "lively": {"instruments": ["oud", "darbuka", "riq", "qanun runs"], "style": "lively Arabic bazaar music",
                   "rhythm": "quick baladi groove"},
        "bright": {"instruments": ["qanun", "santur", "ney"], "style": "fresh and bright Middle Eastern melody",
                   "rhythm": "gentle moderate pulse"},
        "solemn": {"instruments": ["ney", "low oud", "frame drum (daf)"], "style": "solemn Sufi-inspired music",
                   "rhythm": "slow, steady"},
        "romantic": {"instruments": ["oud", "qanun", "violin"], "style": "romantic Arabic melody in maqam Kurd",
                     "rhythm": "slow, flowing"},
        "mysterious": {"instruments": ["ney", "santur", "bendir"], "style": "mysterious desert atmosphere in maqam Hijaz",
                       "rhythm": "slow, floating"},
        "heroic": {"instruments": ["mizmar", "large frame drums", "oud"], "style": "heroic Arabian epic",
                   "rhythm": "strong, rousing"},
        "nostalgic": {"instruments": ["oud", "ney"], "style": "wistful Arabic melody", "rhythm": "slow, swaying"},
        "playful": {"instruments": ["oud", "riq", "darbuka"], "style": "playful Arabic folk tune", "rhythm": "hopping"},
    },
    "generic": {
        "joyful": {"instruments": ["acoustic ensemble", "light percussion"], "style": "joyful score", "rhythm": "upbeat"},
        "calm": {"instruments": ["soft piano", "ambient pad"], "style": "calm ambient score", "rhythm": "slow"},
        "tense": {"instruments": ["low strings ostinato", "pulsing percussion"], "style": "tense score", "rhythm": "tightening pulse"},
        "dangerous": {"instruments": ["heavy drums", "low brass"], "style": "dangerous action score", "rhythm": "fast, driving"},
        "horror": {"instruments": ["dark drones", "dissonant textures"], "style": "eerie horror ambience", "rhythm": "slow, irregular"},
        "sad": {"instruments": ["solo cello", "soft piano"], "style": "sad lament", "rhythm": "slow"},
        "lively": {"instruments": ["plucked strings", "hand percussion"], "style": "lively score", "rhythm": "quick"},
        "bright": {"instruments": ["acoustic guitar", "flute"], "style": "fresh bright score", "rhythm": "moderate"},
        "solemn": {"instruments": ["low strings", "bells"], "style": "solemn score", "rhythm": "slow, stately"},
        "romantic": {"instruments": ["piano", "strings"], "style": "romantic score", "rhythm": "slow, flowing"},
        "mysterious": {"instruments": ["bells", "ambient pad"], "style": "mysterious score", "rhythm": "slow, floating"},
        "heroic": {"instruments": ["brass", "big drums"], "style": "heroic score", "rhythm": "strong beat"},
        "nostalgic": {"instruments": ["piano", "strings"], "style": "nostalgic score", "rhythm": "slow, swaying"},
        "playful": {"instruments": ["pizzicato", "woodwinds"], "style": "playful score", "rhythm": "hopping"},
    },
}

# 时代：古代只用传统原声；近现代可以混一点现代乐器
ERA_TWEAKS = {
    "china": {
        "ancient": {"add": [], "style": "traditional acoustic Chinese instruments only, no synths, no drum kit"},
        "modern": {"add": ["soft piano", "string pad"], "style": "traditional instruments blended with a light modern film-score bed"},
    },
    "japan": {
        "ancient": {"add": [], "style": "traditional Japanese instruments only, no synths, no drum kit"},
        "modern": {"add": ["soft piano", "ambient pad"], "style": "traditional colour over a light modern bed"},
    },
    "western": {
        "ancient": {"add": ["lute", "harp", "recorder", "frame drum"],
                    "style": "period instruments, early-music colour, no synths, no electric instruments"},
        "modern": {"add": ["subtle synth pad"], "style": "modern cinematic production"},
    },
    "middle_east": {
        "ancient": {"add": [], "style": "traditional acoustic instruments only, no synths"},
        "modern": {"add": ["subtle electronic pad"], "style": "traditional instruments with a light modern bed"},
    },
    "generic": {"ancient": {"add": [], "style": "acoustic, no synths"}, "modern": {"add": [], "style": ""}},
}

# 时代名里有这些字 → 近现代（20 世纪起）；其余（朝代、古希腊、中世纪、19 世纪……）算古代；空 = 不调整
MODERN_ERA_MARKS = (
    "现代", "年代", "20世纪", "民国", "大正", "昭和", "平成", "二战", "modern", "present", "20th",
    "未来", "近未来", "月球", "火星", "深空", "平行", "科幻",
)

DEFAULT_MOOD = "calm"


def load_overrides(path: str = "") -> bool:
    """sfx_music_table.json（和本文件同一目录）存在就合并进来。返回是否合并了。"""
    path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "sfx_music_table.json")
    if not os.path.isfile(path):
        return False
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ 音效配置 {path} 没读出来：{exc}")
        return False
    if not isinstance(data, dict):
        return False
    for k, v in (data.get("moods") or {}).items():
        if isinstance(v, dict):
            MOODS[str(k)] = {**MOODS.get(str(k), {}), **v}
    for region, rows in (data.get("regions") or {}).items():
        if isinstance(rows, dict):
            TABLE.setdefault(str(region), {})
            for mood, cell in rows.items():
                if isinstance(cell, dict):
                    TABLE[str(region)][str(mood)] = {**TABLE[str(region)].get(str(mood), {}), **cell}
    for k, v in (data.get("region_aliases") or {}).items():
        REGION_ALIASES[str(k).strip().lower()] = str(v)
    for k, v in (data.get("mood_synonyms") or {}).items():
        MOOD_SYNONYMS[str(k).strip().lower()] = str(v)
    return True


def region_key(region: str, stage_region: str = "") -> str:
    """项目地域（或舞台带出的地域）→ 表里的地域；认不出就 generic。"""
    for r in (region, stage_region):
        k = REGION_ALIASES.get(str(r or "").strip().lower())
        if k and k in TABLE:
            return k
    return "generic"


def era_kind(era: str) -> str:
    """'ancient' / 'modern' / ''（没选时代）。"""
    e = str(era or "").strip()
    if not e:
        return ""
    low = e.lower()
    return "modern" if any(m in low for m in MODERN_ERA_MARKS) else "ancient"


def mood_key(word: str) -> str:
    """任意气氛词 → MOODS 的 key；认不出返回 ''。"""
    w = str(word or "").strip().lower().strip(" .,;:!，。；")
    if not w:
        return ""
    if w in MOODS:
        return w
    if w in MOOD_SYNONYMS:
        return MOOD_SYNONYMS[w]
    for k, v in MOODS.items():
        if w == v.get("zh"):
            return k
    for syn, k in MOOD_SYNONYMS.items():
        if syn in w:
            return k
    for k in MOODS:
        if k in w:
            return k
    return ""


def music_spec(region: str, mood: str, era: str = "", stage_region: str = "") -> dict:
    """地域 × 气氛（× 时代）→ {"region", "mood", "instruments", "style", "rhythm", "bpm", "era_kind", "era_style"}。"""
    rk = region_key(region, stage_region)
    mk = mood_key(mood) or DEFAULT_MOOD
    cell = TABLE.get(rk, {}).get(mk)
    instruments = []
    if cell is None:
        cell = TABLE["generic"].get(mk) or TABLE["generic"][DEFAULT_MOOD]
        instruments.extend(PALETTES.get(rk, []))
    instruments.extend(cell.get("instruments") or [])
    kind = era_kind(era)
    tweak = (ERA_TWEAKS.get(rk) or ERA_TWEAKS["generic"]).get(kind, {}) if kind else {}
    for extra in tweak.get("add") or []:
        if extra not in instruments:
            instruments.append(extra)
    seen, uniq = set(), []
    for i in instruments:
        if i not in seen:
            seen.add(i)
            uniq.append(i)
    m = MOODS.get(mk, MOODS[DEFAULT_MOOD])
    return {
        "region": rk, "mood": mk, "instruments": uniq, "style": cell.get("style", ""),
        "rhythm": cell.get("rhythm", ""), "bpm": list(m.get("bpm") or [70, 100]),
        "era_kind": kind, "era_style": tweak.get("style", ""),
    }


def table_copy() -> dict:
    return copy.deepcopy(TABLE)


load_overrides()
