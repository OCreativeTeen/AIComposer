# -*- coding: utf-8 -*-
"""t518u: Story-level SUNO music style & lyrics generator (logic, mapping, prompts, persistence).

Lives in the story preview window (STORY | ...). Saves one set per story in
``video_detail["suno_music"]`` via ``_persist_video_detail_story()``; never
reads or writes global ``PROJECT_CONFIG``. Copy-only, no Suno automation.
"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
from datetime import datetime
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

SUNO_STORAGE_KEY = "suno_music"
SUNO_LLM_PREF_KEY = "story_suno_llm"
SUNO_LLM_MIGRATION_PREF_KEY = "story_suno_llm_migration"
SUNO_LLM_MIGRATION_VERSION = 1

STYLE_TARGET_MIN = 250
STYLE_TARGET_MAX = 450
STYLE_HARD_MAX = 1000
LYRICS_HARD_MAX = 5000

# Saved key 西洋古典 remains unchanged; only its displayed label is 欧洲古典.
REGION_GROUPS = {
    "东亚": [
        "中国",
        "中国江南",
        "港风",
        "日本",
        "韩国"
    ],
    "西部高原": [
        "西藏",
        "新疆",
        "蒙古"
    ],
    "亚洲与中东": [
        "泰国",
        "印度",
        "阿拉伯",
        "中东/波斯"
    ],
    "欧洲": [
        "西洋古典",
        "意大利",
        "西班牙",
        "爱尔兰/凯尔特"
    ],
    "美洲": [
        "美国",
        "南美"
    ],
    "海岛与非洲": [
        "夏威夷",
        "非洲"
    ],
    "通用": [
        "电影史诗",
        "通用现代"
    ]
}
REGION_OPTIONS: Tuple[str, ...] = tuple(r for regions in REGION_GROUPS.values() for r in regions)
REGION_LABELS = {
    r: group + "｜" + {"西洋古典": "欧洲古典", "南美": "南美（热情奔放）", "电影史诗": "电影史诗（宏大）"}.get(r, r)
    for group, regions in REGION_GROUPS.items() for r in regions
}
_REGION_ALIASES = {label: key for key, label in REGION_LABELS.items()}
_REGION_ALIASES.update({
    "欧洲古典": "西洋古典", "南美（热情奔放）": "南美", "电影史诗（宏大）": "电影史诗",
    "江南": "中国江南", "波斯": "中东/波斯", "凯尔特": "爱尔兰/凯尔特", "爱尔兰": "爱尔兰/凯尔特",
})

EMOTION_OPTIONS: Tuple[str, ...] = (
    "悲伤",
    "平静",
    "欢快",
    "悲伤→平静/安慰",
    "平静→力量爆发",
    "平静→喜乐爆发",
)

RHYTHM_OPTIONS: Tuple[str, ...] = (
    "舒缓",
    "活泼",
    "舞曲",
    "舒缓→活泼",
    "宏大→平静",
    "宏大→有动感",
)

VOCAL_OPTIONS: Tuple[str, ...] = (
    "自动",
    "男声",
    "女声",
    "男女对唱",
    "纯音乐",
)

LANGUAGE_OPTIONS: Tuple[str, ...] = (
    "中文",
    "English",
    "粤语",
    "日本語",
    "한국어",
    "Français",
    "Español",
    "العربية",
    "中英双语",
    "纯音乐",
)

LLM_OPTIONS: Tuple[Tuple[str, str], ...] = (
    ("manual", "手动窗口（免费）"),  # utility.llm_api.MANUAL
    ("gemini", "Gemini (API)"),
    ("grok", "Grok (网页)"),
    ("deepseek", "DeepSeek"),
    ("strata", "Strata (本机)"),
)
DEFAULT_LLM = "manual"
LLM_KEYS: Tuple[str, ...] = tuple(k for k, _ in LLM_OPTIONS)
LLM_KEY_TO_LABEL: Dict[str, str] = dict(LLM_OPTIONS)
LLM_LABEL_TO_KEY: Dict[str, str] = {v: k for k, v in LLM_OPTIONS}

ARRANGEMENT_FIELDS: Tuple[str, ...] = (
    "front_melody",
    "front_bpm",
    "front_rhythm",
    "front_instruments",
    "back_melody",
    "back_bpm",
    "back_rhythm",
    "back_instruments",
)
SEGMENT_AUX_FIELDS: Tuple[str, ...] = ("front_aux", "back_aux")
ALL_ARRANGEMENT_FIELDS: Tuple[str, ...] = ARRANGEMENT_FIELDS + SEGMENT_AUX_FIELDS

# ---------------- Region / Emotion / Rhythm deterministic mapping ----------------

_REGION_PROFILES: Dict[str, Dict[str, Any]] = {
    "中国": {
        "en_style": "poetic Chinese gufeng cinematic pop",
        "front_soft": ["piano", "delicate guzheng", "subtle erhu"],
        "front_grand": ["deep cellos", "solemn French horns", "low guzheng"],
        "back_soft": ["warm guzheng", "soft bamboo dizi flute", "warm strings"],
        "back_lively": ["bright guzheng", "dizi flute", "driving drums", "soaring strings"],
        "back_dance": ["dancing guzheng", "bright dizi flute", "punchy drums", "Chinese percussion"],
        "note": "",
    },
    "港风": {
        "en_style": "1980s and 1990s Hong Kong urban pop ballad with warm organic live concert band feel",
        "front_soft": ["vintage electric piano", "expressive solo violin", "warm muted trumpet"],
        "front_grand": ["lush concert strings", "soulful trumpet", "vintage electric piano"],
        "back_soft": ["vintage electric piano", "warm solo violin", "clean chorus guitar"],
        "back_lively": ["soulful trumpet", "soaring violin", "vintage electric piano", "steady live acoustic drums"],
        "back_dance": ["bright brass section", "clean chorus guitar", "melodic electric bass", "tight 80s live drums"],
        "note": "No traditional Chinese instruments.",
    },
    "日本": {
        "en_style": "modern Japanese melodic pop with refined East Asian sensibility",
        "front_soft": ["intimate piano", "delicate koto", "breathful shakuhachi"],
        "front_grand": ["cinematic strings", "deep taiko resonance", "koto"],
        "back_soft": ["warm piano", "gentle koto", "soft strings"],
        "back_lively": ["bright koto", "acoustic guitar", "crisp J-pop drums", "soaring strings"],
        "back_dance": ["energetic shamisen", "taiko accents", "synth bass", "driving four-on-the-floor drums"],
        "note": "",
    },
    "阿拉伯": {
        "en_style": "evocative Arabic Middle Eastern cinematic fusion",
        "front_soft": ["expressive oud", "haunting ney flute", "shimmering qanun"],
        "front_grand": ["dramatic Middle Eastern strings", "oud", "deep frame drum"],
        "back_soft": ["warm oud", "gentle ney flute", "soft daf pulse"],
        "back_lively": ["lively oud", "bright qanun", "darbuka", "Middle Eastern strings"],
        "back_dance": ["driving darbuka", "riq percussion", "rhythmic oud", "energetic Arabic strings"],
        "note": "",
    },
    "西洋古典": {
        "en_style": "expressive Western classical and symphonic crossover",
        "front_soft": ["solo piano", "expressive cello", "delicate violin"],
        "front_grand": ["full symphonic strings", "solemn French horns", "timpani"],
        "back_soft": ["warm chamber strings", "lyrical piano", "gentle woodwinds"],
        "back_lively": ["soaring orchestral strings", "bright brass", "concert piano", "dynamic timpani"],
        "back_dance": ["vivacious strings", "staccato woodwinds", "rhythmic harpsichord", "crisp orchestral percussion"],
        "note": "",
    },
    "通用现代": {
        "en_style": "modern cinematic pop with rich contemporary production",
        "front_soft": ["warm piano", "fingerpicked acoustic guitar", "atmospheric pads"],
        "front_grand": ["cinematic strings", "deep synth bass", "warm brass swells"],
        "back_soft": ["warm piano", "lush ambient pads", "subtle acoustic guitar"],
        "back_lively": ["driving live drums", "electric guitar", "piano", "soaring strings"],
        "back_dance": ["punchy synth bass", "bright arpeggiated synths", "crisp dance drums", "rhythmic guitar"],
        "note": "",
    },
    "中国江南": {
        "en_style": "elegant Jiangnan sizhu Chinese silk-and-bamboo chamber music",
        "front_soft": [
            "soft guqin",
            "airy xiao flute",
            "gentle yangqin"
        ],
        "front_grand": [
            "lyrical erhu",
            "flowing dizi flute",
            "resonant guzheng"
        ],
        "back_soft": [
            "warm pipa",
            "gentle erhu",
            "soft xiao flute"
        ],
        "back_lively": [
            "ornamental dizi",
            "rippling pipa",
            "sparkling yangqin",
            "lyrical erhu"
        ],
        "back_dance": [
            "lively pipa",
            "bright dizi",
            "yangqin",
            "light woodblock"
        ],
        "note": "",
        "region_melody": "Jiangnan pentatonic melodies with delicate flowing ornamentation",
        "rhythm_soft": "graceful heterophonic silk-and-bamboo flow",
        "rhythm_lively": "flowing 4/4 Jiangnan folk groove",
        "rhythm_dance": "nimble 2/4 folk rhythm with light woodblock",
        "vocabulary": "misty water-town elegance, refined chamber interplay, gentle melodic ornamentation"
    },
    "韩国": {
        "en_style": "cinematic Korean traditional fusion",
        "front_soft": [
            "expressive gayageum",
            "breathy daegeum",
            "soft janggu"
        ],
        "front_grand": [
            "resonant geomungo",
            "deep buk drums",
            "soaring daegeum"
        ],
        "back_soft": [
            "warm gayageum",
            "gentle haegeum",
            "soft strings"
        ],
        "back_lively": [
            "lively gayageum",
            "driving janggu",
            "bright piri",
            "deep buk drums"
        ],
        "back_dance": [
            "energetic haegeum",
            "syncopated janggu",
            "small kkwaenggwari gong",
            "driving buk"
        ],
        "note": "",
        "region_melody": "Korean pentatonic melodic lines with wide string bends and expressive vibrato",
        "rhythm_soft": "slow flexible janggu-inspired pulse",
        "rhythm_lively": "lilting samulnori-inspired 3+3 groove",
        "rhythm_dance": "energetic syncopated samulnori groove",
        "vocabulary": "han-infused emotional depth, bowed and plucked Korean textures, dynamic ensemble"
    },
    "西藏": {
        "en_style": "spiritual Tibetan highland folk with vast natural ambience",
        "front_soft": [
            "meditative singing bowls",
            "gentle dranyen lute",
            "airy lingbu flute"
        ],
        "front_grand": [
            "deep dungchen horns",
            "resonant gyaling",
            "powerful Tibetan nga drums"
        ],
        "back_soft": [
            "warm dranyen lute",
            "soft lingbu flute",
            "singing bowls"
        ],
        "back_lively": [
            "rhythmic dranyen",
            "bright gyaling",
            "steady nga drums",
            "tingsha cymbals"
        ],
        "back_dance": [
            "driving nga drums",
            "rhythmic dranyen",
            "bright gyaling",
            "cymbals"
        ],
        "note": "",
        "region_melody": "spacious pentatonic highland melodies over sustained drones",
        "rhythm_soft": "slow spacious drone with occasional bell resonance",
        "rhythm_lively": "steady circular Tibetan folk groove",
        "rhythm_dance": "energetic Tibetan dance rhythm with heavy downbeats",
        "vocabulary": "high plateau vastness, temple-like natural reverb, deep resonant drones"
    },
    "新疆": {
        "en_style": "vibrant Xinjiang Uyghur muqam folk music",
        "front_soft": [
            "mellow dutar",
            "lyrical ghijak",
            "soft dap hand drum"
        ],
        "front_grand": [
            "soaring ghijak",
            "resonant rawap",
            "powerful dap drums",
            "piercing sunay"
        ],
        "back_soft": [
            "warm dutar",
            "gentle tembur",
            "soft ghijak"
        ],
        "back_lively": [
            "bright rawap",
            "expressive ghijak",
            "driving dap hand drum",
            "tembur"
        ],
        "back_dance": [
            "virtuosic rawap",
            "sunay",
            "energetic dap hand drum",
            "lively ghijak"
        ],
        "note": "",
        "region_melody": "ornate muqam melodies with modal shifts and intricate trills",
        "rhythm_soft": "free-flowing muqam introduction over a light dap pulse",
        "rhythm_lively": "lilting 5/8 and 7/8 Uyghur folk groove",
        "rhythm_dance": "accelerating 2/4 Xinjiang dance rhythm",
        "vocabulary": "Silk Road warmth, lively hand percussion, richly ornamented melodies"
    },
    "蒙古": {
        "en_style": "epic Mongolian steppe folk music",
        "front_soft": [
            "soulful morin khuur",
            "airy Mongolian limbe",
            "soft frame drum"
        ],
        "front_grand": [
            "deep morin khuur",
            "booming frame drums",
            "resonant tovshuur"
        ],
        "back_soft": [
            "warm morin khuur",
            "gentle tovshuur",
            "soft limbe"
        ],
        "back_lively": [
            "galloping tovshuur",
            "bright limbe",
            "driving frame drum",
            "soaring morin khuur"
        ],
        "back_dance": [
            "galloping morin khuur",
            "energetic tovshuur",
            "strong frame drums",
            "limbe"
        ],
        "note": "",
        "region_melody": "wide open Mongolian pentatonic melodies with long sustained phrases",
        "rhythm_soft": "broad free long-song pacing",
        "rhythm_lively": "steady galloping steppe pulse",
        "rhythm_dance": "driving galloping 2/4 Mongolian dance rhythm",
        "vocabulary": "endless grassland, open-air drones, horse-like gallop"
    },
    "泰国": {
        "en_style": "traditional Thai piphat and contemporary Thai folk fusion",
        "front_soft": [
            "gentle khlui flute",
            "melodic saw duang",
            "soft ching cymbals"
        ],
        "front_grand": [
            "bright pi oboe",
            "resonant gong wong",
            "powerful Thai drums"
        ],
        "back_soft": [
            "warm saw duang",
            "soft khlui",
            "gentle ching"
        ],
        "back_lively": [
            "sparkling ranat",
            "melodic khim",
            "steady Thai drums",
            "ching cymbals"
        ],
        "back_dance": [
            "lively khaen",
            "rhythmic phin lute",
            "driving Thai drums",
            "bright ching"
        ],
        "note": "",
        "region_melody": "Thai seven-tone melodies with rapid interlocking ornamentation",
        "rhythm_soft": "floating layered melody with light ching cycles",
        "rhythm_lively": "interlocking steady Thai folk groove",
        "rhythm_dance": "lively syncopated molam-inspired dance groove",
        "vocabulary": "shimmering metallophones, warm tropical atmosphere, interlocking melodic patterns"
    },
    "印度": {
        "en_style": "expressive Indian classical and Bollywood fusion",
        "front_soft": [
            "meditative bansuri",
            "continuous tanpura drone",
            "delicate sarod"
        ],
        "front_grand": [
            "dramatic sitar",
            "sweeping strings",
            "resonant dhol"
        ],
        "back_soft": [
            "warm bansuri",
            "soft harmonium",
            "gentle tabla"
        ],
        "back_lively": [
            "bright sitar",
            "intricate tabla",
            "warm harmonium",
            "lush strings"
        ],
        "back_dance": [
            "driving dhol",
            "complex tabla",
            "virtuosic sitar",
            "bright harmonium"
        ],
        "note": "",
        "region_melody": "Indian raga melodies with expressive glides and microtonal ornament",
        "rhythm_soft": "free alap-like opening over tanpura drone",
        "rhythm_lively": "steady 16-beat teental cycles",
        "rhythm_dance": "syncopated energetic dhol dance rhythm",
        "vocabulary": "rich raga color, cyclical percussion, soulful cinematic expansion"
    },
    "中东/波斯": {
        "en_style": "poetic Persian classical fusion",
        "front_soft": [
            "tender setar",
            "breathy ney flute",
            "soft tombak"
        ],
        "front_grand": [
            "dramatic kamancheh",
            "shimmering santur",
            "deep daf drums"
        ],
        "back_soft": [
            "warm tar",
            "gentle ney",
            "soft kamancheh"
        ],
        "back_lively": [
            "sparkling santur",
            "expressive tar",
            "intricate tombak",
            "soaring kamancheh"
        ],
        "back_dance": [
            "driving tombak",
            "resonant daf",
            "rhythmic tar",
            "bright santur"
        ],
        "note": "",
        "region_melody": "Persian dastgah melodies with quarter-tone inflections and graceful improvisation",
        "rhythm_soft": "free improvisatory Persian avaz flow",
        "rhythm_lively": "lilting Persian 6/8 groove",
        "rhythm_dance": "energetic Persian 6/8 dance rhythm",
        "vocabulary": "refined Persian chamber sound, poetic restraint, delicate modal improvisation"
    },
    "意大利": {
        "en_style": "romantic Italian canzone and cinematic folk",
        "front_soft": [
            "intimate nylon-string guitar",
            "warm mandolin",
            "soft piano"
        ],
        "front_grand": [
            "dramatic orchestral strings",
            "heroic trumpet",
            "emphatic timpani"
        ],
        "back_soft": [
            "gentle accordion",
            "warm mandolin",
            "soft strings"
        ],
        "back_lively": [
            "bright mandolin",
            "lively accordion",
            "nylon guitar",
            "light orchestral percussion"
        ],
        "back_dance": [
            "fast mandolin",
            "tambourine",
            "rhythmic accordion",
            "spirited violin"
        ],
        "note": "",
        "region_melody": "lyrical Italian bel canto-style melodies with romantic major-minor harmony",
        "rhythm_soft": "tender rubato ballad pulse",
        "rhythm_lively": "swaying Italian waltz or light 4/4 groove",
        "rhythm_dance": "quick 6/8 tarantella rhythm",
        "vocabulary": "sunlit Mediterranean romance, passionate melodic phrasing, nostalgia"
    },
    "西班牙": {
        "en_style": "passionate Spanish flamenco and Iberian folk",
        "front_soft": [
            "intimate nylon flamenco guitar",
            "soft Spanish violin"
        ],
        "front_grand": [
            "dramatic flamenco guitar",
            "bold orchestral strings",
            "deep timbales"
        ],
        "back_soft": [
            "warm Spanish guitar",
            "gentle violin",
            "soft cajon"
        ],
        "back_lively": [
            "fiery flamenco guitar",
            "crisp palmas",
            "punchy cajon",
            "expressive violin"
        ],
        "back_dance": [
            "virtuosic flamenco guitar",
            "sharp palmas",
            "snapping castanets",
            "driving cajon"
        ],
        "note": "",
        "region_melody": "Phrygian dominant and Andalusian cadences with fiery ornamental guitar phrases",
        "rhythm_soft": "free expressive flamenco opening",
        "rhythm_lively": "rolling 12/8 flamenco compas",
        "rhythm_dance": "driving flamenco rumba or fast buleria groove",
        "vocabulary": "passionate duende, rhythmic foot-like accents, dramatic tension and release"
    },
    "爱尔兰/凯尔特": {
        "en_style": "lyrical Irish and Celtic folk music",
        "front_soft": [
            "gentle Celtic harp",
            "breathy tin whistle",
            "soft fiddle"
        ],
        "front_grand": [
            "sweeping uilleann pipes",
            "soaring fiddle",
            "deep bodhran"
        ],
        "back_soft": [
            "warm uilleann pipes",
            "gentle fiddle",
            "soft Celtic harp"
        ],
        "back_lively": [
            "lively fiddle",
            "bright tin whistle",
            "steady bodhran",
            "Irish bouzouki"
        ],
        "back_dance": [
            "fast fiddle",
            "accordion",
            "driving bodhran",
            "strummed Irish bouzouki"
        ],
        "note": "",
        "region_melody": "Dorian and Mixolydian Celtic melodies with cuts rolls and turns",
        "rhythm_soft": "free-flowing slow air pacing",
        "rhythm_lively": "lilting 6/8 Irish jig groove",
        "rhythm_dance": "energetic Celtic reel rhythm",
        "vocabulary": "misty green countryside, warm acoustic session, circling folk tunes"
    },
    "美国": {
        "en_style": "authentic American roots folk and country",
        "front_soft": [
            "intimate acoustic guitar",
            "warm blues harmonica",
            "soft piano"
        ],
        "front_grand": [
            "sweeping orchestral strings",
            "soulful brass",
            "powerful acoustic drums"
        ],
        "back_soft": [
            "warm acoustic guitar",
            "gentle pedal steel",
            "soft upright bass"
        ],
        "back_lively": [
            "bright banjo",
            "lively fiddle",
            "upright bass",
            "steady acoustic drums"
        ],
        "back_dance": [
            "twangy electric guitar",
            "driving snare drums",
            "boogie piano",
            "upright bass"
        ],
        "note": "",
        "region_melody": "American major and blues-inflected melodies with simple heartfelt hooks",
        "rhythm_soft": "relaxed acoustic fingerpicking pulse",
        "rhythm_lively": "steady American country train-beat groove",
        "rhythm_dance": "swinging blues and rockabilly backbeat",
        "vocabulary": "open-road Americana, warm organic recording, soulful storytelling"
    },
    "南美": {
        "en_style": "passionate vibrant South American Latin music",
        "front_soft": [
            "tender nylon guitar",
            "airy Andean quena",
            "soft cajon"
        ],
        "front_grand": [
            "passionate bandoneon",
            "dramatic strings",
            "powerful bombo leguero"
        ],
        "back_soft": [
            "warm charango",
            "gentle panpipes",
            "soft cajon"
        ],
        "back_lively": [
            "bright charango",
            "lively panpipes",
            "rhythmic congas",
            "pulsing bass"
        ],
        "back_dance": [
            "fiery brass section",
            "syncopated surdo",
            "lively congas",
            "rhythmic piano montuno"
        ],
        "note": "",
        "region_melody": "passionate Latin melodies blending Andean pentatonic motifs with rich minor and major harmony",
        "rhythm_soft": "slow sensual Latin sway",
        "rhythm_lively": "syncopated cumbia-inspired 2/4 groove",
        "rhythm_dance": "fiery samba and salsa syncopation",
        "vocabulary": "fervent passion, earthy Andean colors, celebratory South American energy"
    },
    "夏威夷": {
        "en_style": "warm relaxed Hawaiian island music",
        "front_soft": [
            "gentle ukulele",
            "slack-key acoustic guitar",
            "soft ipu gourd"
        ],
        "front_grand": [
            "soaring Hawaiian steel guitar",
            "warm strings",
            "deep pahu drum"
        ],
        "back_soft": [
            "mellow steel guitar",
            "soft ukulele",
            "gentle upright bass"
        ],
        "back_lively": [
            "bright ukulele",
            "expressive steel guitar",
            "walking upright bass",
            "light ipu"
        ],
        "back_dance": [
            "rhythmic ukulele",
            "playful steel guitar",
            "driving pahu drum",
            "bouncing upright bass"
        ],
        "note": "",
        "region_melody": "sunny major-key Hawaiian melodies with smooth sliding steel-guitar phrases",
        "rhythm_soft": "gentle swaying 4/4 island pulse",
        "rhythm_lively": "relaxed hula groove",
        "rhythm_dance": "bouncy Hawaiian swing dance groove",
        "vocabulary": "ocean breeze, warm analog island atmosphere, easygoing sunshine"
    },
    "非洲": {
        "en_style": "rich West African roots music",
        "front_soft": [
            "flowing kora",
            "gentle kalimba",
            "soft shekere"
        ],
        "front_grand": [
            "powerful djembe",
            "deep talking drum",
            "resonant balafon",
            "soaring kora"
        ],
        "back_soft": [
            "warm kora",
            "soft ngoni",
            "gentle djembe"
        ],
        "back_lively": [
            "bright balafon",
            "flowing kora",
            "polyrhythmic djembe",
            "warm bass"
        ],
        "back_dance": [
            "driving djembe",
            "talking drum",
            "rhythmic shekere",
            "energetic balafon"
        ],
        "note": "",
        "region_melody": "repetitive uplifting pentatonic motifs with call-and-response melodic phrasing",
        "rhythm_soft": "gentle rolling plucked ostinato",
        "rhythm_lively": "layered 12/8 West African polyrhythm",
        "rhythm_dance": "energetic interlocking Afrobeat and djembe grooves",
        "vocabulary": "organic communal groove, warm live percussion, joyful cyclical melodies"
    },
    "电影史诗": {
        "en_style": "grand epic cinematic orchestral film score",
        "front_soft": [
            "sparse emotive piano",
            "deep sustained cellos",
            "atmospheric synth pads"
        ],
        "front_grand": [
            "massive orchestral strings",
            "heroic French horns",
            "thunderous taiko drums",
            "deep cinematic brass"
        ],
        "back_soft": [
            "warm piano",
            "tender strings",
            "soft French horns"
        ],
        "back_lively": [
            "soaring orchestral strings",
            "heroic brass",
            "driving cinematic percussion",
            "piano ostinato"
        ],
        "back_dance": [
            "pulsing rhythmic strings",
            "hybrid electronic percussion",
            "powerful brass hits",
            "deep synth bass"
        ],
        "note": "",
        "region_melody": "memorable wide-ranging cinematic themes with gradual harmonic build-ups",
        "rhythm_soft": "slow spacious cinematic swell",
        "rhythm_lively": "driving ostinato-based cinematic pulse",
        "rhythm_dance": "powerful hybrid orchestral action rhythm",
        "vocabulary": "huge widescreen atmosphere, rising tension, triumphant heroic climax"
    }
}

_EMOTION_PROFILES: Dict[str, Dict[str, Any]] = {
    "悲伤": {
        "front_mood_en": "melancholic, tender sorrow",
        "back_mood_en": "deeply poignant, aching reflection",
        "bpm_delta_front": -6,
        "bpm_delta_back": -4,
        "back_intensity": "soft",
    },
    "平静": {
        "front_mood_en": "calm, intimate serenity",
        "back_mood_en": "warm, peaceful stillness",
        "bpm_delta_front": -4,
        "bpm_delta_back": -4,
        "back_intensity": "soft",
    },
    "欢快": {
        "front_mood_en": "bright, cheerful warmth",
        "back_mood_en": "joyful, uplifting celebration",
        "bpm_delta_front": 8,
        "bpm_delta_back": 10,
        "back_intensity": "lively",
    },
    "悲伤→平静/安慰": {
        "front_mood_en": "lonely trial, aching sorrow",
        "back_mood_en": "gentle healing, warm comfort and peace",
        "bpm_delta_front": -6,
        "bpm_delta_back": 0,
        "back_intensity": "soft",
    },
    "平静→力量爆发": {
        "front_mood_en": "quiet, grounded storytelling",
        "back_mood_en": "powerful, triumphant emotional surge",
        "bpm_delta_front": -2,
        "bpm_delta_back": 10,
        "back_intensity": "lively",
    },
    "平静→喜乐爆发": {
        "front_mood_en": "tender, reflective calm",
        "back_mood_en": "radiant, celebratory joyful breakthrough",
        "bpm_delta_front": -2,
        "bpm_delta_back": 12,
        "back_intensity": "lively",
    },
}

_RHYTHM_PROFILES: Dict[str, Dict[str, Any]] = {
    "舒缓": {
        "front_melody": "lyrical, gentle flowing melody",
        "back_melody": "warm, soaring legato melody",
        "front_bpm": (66, 76),
        "back_bpm": (70, 80),
        "front_rhythm": "sparse, unhurried pulse",
        "back_rhythm": "soft steady ballad groove",
        "front_pool": "front_soft",
        "back_pool": "back_soft",
    },
    "活泼": {
        "front_melody": "bright, bouncy melodic motif",
        "back_melody": "catchy, memorable uplifting hook",
        "front_bpm": (104, 114),
        "back_bpm": (110, 122),
        "front_rhythm": "light syncopated groove",
        "back_rhythm": "upbeat driving pop rhythm",
        "front_pool": "front_soft",
        "back_pool": "back_lively",
    },
    "舞曲": {
        "front_melody": "rhythmic, infectious groove motif",
        "back_melody": "euphoric, singable dance hook",
        "front_bpm": (116, 124),
        "back_bpm": (120, 128),
        "front_rhythm": "pulsing rhythmic beat",
        "back_rhythm": "driving danceable four-on-the-floor groove",
        "front_pool": "front_soft",
        "back_pool": "back_dance",
    },
    "舒缓→活泼": {
        "front_melody": "intimate, delicate storytelling melody",
        "back_melody": "catchy, rising joyful hook",
        "front_bpm": (68, 76),
        "back_bpm": (106, 118),
        "front_rhythm": "gentle rubato and light pulse",
        "back_rhythm": "lively upbeat driving drums",
        "front_pool": "front_soft",
        "back_pool": "back_lively",
    },
    "宏大→平静": {
        "front_melody": "sweeping, grand cinematic theme",
        "back_melody": "serene, intimate resolving melody",
        "front_bpm": (74, 84),
        "back_bpm": (64, 74),
        "front_rhythm": "majestic orchestral swells",
        "back_rhythm": "soft breathing acoustic pulse",
        "front_pool": "front_grand",
        "back_pool": "back_soft",
    },
    "宏大→有动感": {
        "front_melody": "grand, dramatic cinematic opening theme",
        "back_melody": "catchy, soaring triumphant hook",
        "front_bpm": (70, 80),
        "back_bpm": (108, 120),
        "front_rhythm": "solemn cinematic swells shifting into storytelling pulse",
        "back_rhythm": "driving energetic rhythm and lively percussion",
        "front_pool": "front_grand",
        "back_pool": "back_lively",
    },
}


def normalize_choice(value: Any, options: Tuple[str, ...], default: Optional[str] = None) -> str:
    raw = str(value or "").strip()
    if raw in options:
        return raw
    for opt in options:
        if raw.lower() == opt.lower():
            return opt
    return default if default is not None else options[0]


def normalize_region(value: Any, default: Optional[str] = None) -> str:
    """Resolve saved keys, display labels and aliases to the stable saved key."""
    raw = str(value or "").strip()
    if raw in REGION_OPTIONS:
        return raw
    if raw in _REGION_ALIASES:
        return _REGION_ALIASES[raw]
    return normalize_choice(raw, REGION_OPTIONS, default)


def _remembered_llm_key(value: Any) -> str:
    raw = str(value or "").strip()
    if raw in LLM_KEY_TO_LABEL:
        return raw
    if raw in LLM_LABEL_TO_KEY:
        return LLM_LABEL_TO_KEY[raw]
    low = raw.lower()
    for k in LLM_KEYS:
        if k in low:
            return k
    if "手动" in raw:
        return "manual"
    return ""


def normalize_llm_key(value: Any) -> str:
    return _remembered_llm_key(value) or DEFAULT_LLM


def is_instrumental(vocal: str, language: str) -> bool:
    return str(vocal or "").strip() == "纯音乐" or str(language or "").strip() == "纯音乐"


def _clamp_bpm(lo: int, hi: int, delta: int) -> str:
    a = max(52, min(145, lo + delta))
    b = max(a + 6, min(155, hi + delta))
    return f"{a}-{b}"


def compute_auto_arrangement(
    region: str,
    emotion: str,
    rhythm: str,
    vocal: str = "自动",
) -> Dict[str, str]:
    """Deterministically map (region, emotion, rhythm) to front/back arrangement."""
    reg = normalize_region(region)
    emo = normalize_choice(emotion, EMOTION_OPTIONS)
    rhy = normalize_choice(rhythm, RHYTHM_OPTIONS)

    rp = _REGION_PROFILES[reg]
    ep = _EMOTION_PROFILES[emo]
    rhp = _RHYTHM_PROFILES[rhy]

    front_insts = list(rp[rhp["front_pool"]])
    back_pool_key = rhp["back_pool"]
    if back_pool_key == "back_soft" and ep["back_intensity"] == "lively" and rhy != "宏大→平静":
        back_pool_key = "back_lively"
    back_insts = list(rp[back_pool_key])

    front_bpm = _clamp_bpm(rhp["front_bpm"][0], rhp["front_bpm"][1], ep["bpm_delta_front"])
    back_bpm = _clamp_bpm(rhp["back_bpm"][0], rhp["back_bpm"][1], ep["bpm_delta_back"])

    front_melody = f"{rhp['front_melody']} ({ep['front_mood_en']})"
    back_melody = f"{rhp['back_melody']} ({ep['back_mood_en']})"
    front_rhythm = rhp["front_rhythm"]
    back_rhythm = rhp["back_rhythm"]
    if rp.get("region_melody"):
        regional = rp["region_melody"]
        front_melody = f"{rhp['front_melody']}; {regional} ({ep['front_mood_en']})"
        back_melody = f"{rhp['back_melody']}; {regional} ({ep['back_mood_en']})"
        front_rhythm = rp["rhythm_lively"] if rhy in ("活泼", "舞曲") else rp["rhythm_soft"]
        if rhy == "舞曲":
            front_rhythm = rp["rhythm_dance"]
        dance_back = rhy == "舞曲"
        back_rhythm = rp["rhythm_dance"] if dance_back else (
            rp["rhythm_soft"] if back_pool_key == "back_soft" else rp["rhythm_lively"]
        )

    arr = {
        "front_melody": front_melody,
        "front_bpm": front_bpm,
        "front_rhythm": front_rhythm,
        "front_instruments": ", ".join(front_insts[:4]),
        "back_melody": back_melody,
        "back_bpm": back_bpm,
        "back_rhythm": back_rhythm,
        "back_instruments": ", ".join(back_insts[:4]),
    }
    arr["summary_zh"] = format_arrangement_summary(arr, reg, emo, rhy, vocal)
    return arr


def format_arrangement_summary(
    arr: Dict[str, str],
    region: str = "",
    emotion: str = "",
    rhythm: str = "",
    vocal: str = "自动",
) -> str:
    """Two-line Chinese summary shown above the fine-tune drawer."""
    lines = []
    for label, seg in (("前段", "front"), ("后段", "back")):
        main = str(arr.get(seg + "_instruments", "") or "")
        if seg + "_aux" in arr:
            inst = f"主要乐器 {instrument_display_zh(main) or '无'} · 烘托乐器 {instrument_display_zh(arr.get(seg + '_aux', '')) or '无'}"
        else:
            inst = f"乐器 {main}"
        lines.append(f"{label}：{arr.get(seg + '_bpm', '')} BPM · {inst} · 节奏 {arr.get(seg + '_rhythm', '')}")
    return "\n".join(lines)


def merge_manual_overrides(
    auto_arr: Dict[str, str],
    current_arr: Dict[str, str],
    manual_fields: Iterable[str],
) -> Dict[str, str]:
    """Keep user-edited fields while refreshing all non-manual fields from auto_arr."""
    manual_set = set(manual_fields or ())
    merged = dict(auto_arr)
    for k in ALL_ARRANGEMENT_FIELDS:
        if k in manual_set and k in current_arr:
            merged[k] = str(current_arr[k]).strip()
    merged["summary_zh"] = format_arrangement_summary(merged)
    return merged


# ---------------- t521u: two-level region -> style catalog ----------------
# Each style: (name, main instruments zh, main instruments en, auxiliary category, suggested rhythms, melody/scale en, vocabulary en, base vibe en)
# Rhythms are keys of RHYTHM_CATALOG.

STYLE_TREE: Dict[str, List[Tuple[str, str, str, str, Tuple[str, ...], str, str, str]]] = {
    "大陆": [
        ("中国传统", "古筝、竹笛、二胡", "guzheng, dizi bamboo flute, erhu", "弦乐组",
         ("自由散板", "五声民谣", "民歌小快板"), "Chinese pentatonic melodies with graceful ornamentation",
         "traditional Chinese folk, elegant pentatonic lines", "traditional Chinese folk music"),
        ("江南", "琵琶、箫、二胡、扬琴", "pipa, xiao flute, erhu, yangqin", "轻打击乐",
         ("丝竹行板", "自由散板", "五声民谣", "民歌小快板"), "Jiangnan pentatonic melodies with delicate flowing ornamentation",
         "misty water-town elegance, refined silk-and-bamboo interplay", "elegant Jiangnan sizhu silk-and-bamboo music"),
        ("西北", "梆笛、板胡、三弦、唢呐", "bangdi flute, banhu fiddle, sanxian, suona", "打击乐",
         ("自由散板", "信天游长句", "秧歌", "锣鼓快板"), "bold northern Shaanxi folk melodies with wide leaps, xintianyou style",
         "vast loess plateau, earthy northern folk", "northwestern Chinese loess-plateau folk with suona and waist drums"),
        ("云南少数民族", "葫芦丝、巴乌、月琴、芦笙", "hulusi, bawu, yueqin, lusheng", "轻打击乐",
         ("山歌自由板", "三拍摇曳", "民歌小快板", "圆圈舞"), "gentle Yunnan folk melodies with breathy reed tones",
         "lush southern mountains, colorful ethnic festivals", "Yunnan ethnic minority folk music"),
        ("新疆（大漠）", "都塔尔、热瓦普、艾捷克、手鼓", "dutar, rawap, ghijak, dap hand drum", "民族打击乐",
         ("木卡姆散板", "7/8 切分", "赛乃姆", "渐快歌舞"), "ornate Uyghur muqam melodies with modal shifts and intricate trills",
         "Silk Road desert, lively hand percussion", "Xinjiang Uyghur muqam folk music of the desert"),
        ("蒙古（草原）", "马头琴、蒙古笛、托布秀尔", "morin khuur, Mongolian limbe flute, tovshuur", "民族打击乐",
         ("长调自由板", "奔马节奏", "草原舞"), "wide open Mongolian pentatonic melodies with long sustained phrases",
         "endless grassland, horse-like gallop", "Mongolian steppe folk music"),
        ("东北", "唢呐、手风琴、二胡", "suona, accordion, erhu", "打击乐",
         ("二人转慢板", "东北秧歌", "锣鼓快板"), "lively northeastern Chinese folk tunes with bold suona lines",
         "festive northern village, comic folk opera", "northeastern Chinese errenzhuan and yangge folk music"),
        ("湖南小调", "竹笛、琵琶、二胡", "dizi bamboo flute, pipa, erhu", "轻打击乐",
         ("小调舒缓", "花鼓戏小调", "三拍摇曳"), "sweet Hunan folk-tune melodies with playful ornamentation",
         "Hunan flower-drum opera charm, riverside towns", "Hunan xiaodiao folk tunes and flower-drum opera style"),
        ("洞庭湖（湖泊）", "古筝、洞箫、古琴", "guzheng, dongxiao flute, guqin", "弦乐组",
         ("流水分解", "自由散板", "船歌", "号子节奏"), "calm pentatonic melodies like rippling lake water",
         "misty lake, fishing boats, gentle waves", "serene Dongting lake music with flowing plucked strings"),
        ("西藏", "札木聂、藏笛、颂钵", "dranyen lute, Tibetan lingbu flute, singing bowls", "民族打击乐",
         ("高原持续音", "锅庄慢舞", "藏族舞"), "spacious pentatonic highland melodies over sustained drones",
         "high plateau vastness, deep resonant drones", "spiritual Tibetan highland folk"),
        ("古风", "古琴、箫、琵琶、古筝", "guqin, xiao flute, pipa, guzheng", "弦乐组",
         ("自由散板", "丝竹行板", "五声民谣", "流水分解"), "elegant ancient Chinese pentatonic melodies with refined ornamentation",
         "ancient China, ink-wash landscapes, poetic classical elegance", "ancient-style Chinese guofeng music"),
        ("中国风", "钢琴、古筝、竹笛、二胡", "piano, guzheng, dizi bamboo flute, erhu", "弦乐组",
         ("流行抒情", "五声民谣", "流行 4/4", "民谣 6/8"), "modern pop melodies colored by Chinese pentatonic phrases",
         "modern Chinese pop with traditional colors, polished and melodic", "modern Chinese-style pop with traditional instruments"),
        ("戏腔·黄梅戏", "高胡、竹笛、琵琶、板鼓", "gaohu, dizi bamboo flute, pipa, ban drum", "轻打击乐",
         ("小调舒缓", "花鼓戏小调", "民歌小快板", "三拍摇曳"), "sweet Huangmei opera melodies with lyrical ornamented vocal lines",
         "Huangmei opera charm, graceful folk theatre", "Chinese Huangmei opera style with operatic vocal color"),
        ("戏腔·京剧", "京胡、板鼓、二胡、月琴", "jinghu, ban drum, erhu, yueqin", "民族打击乐",
         ("自由散板", "锣鼓快板", "武侠进行", "战鼓固定音型"), "dramatic Peking opera melodies with bold leaps and stylized phrasing",
         "Peking opera drama, stylized theatrical energy", "Chinese Peking opera style with jinghu and opera percussion"),
    ],
    "香港": [
        ("武侠音乐", "古琴、竹笛、琵琶、大鼓", "guqin, dizi bamboo flute, pipa, large drum", "弦乐组",
         ("江湖散板", "武侠进行", "奔马节奏", "战鼓固定音型"), "heroic Hong Kong wuxia pentatonic themes with dramatic leaps",
         "Hong Kong martial-arts cinema, chivalrous jianghu grandeur", "classic Hong Kong wuxia martial-arts film and TV orchestral theme"),
        ("港乐日流（日语翻唱）", "电钢琴、萨克斯、清音电吉他、贝斯", "vintage electric piano, saxophone, clean electric guitar, bass", "弦乐组",
         ("流行抒情", "港式八拍", "民谣 6/8", "八零年代合成律动"), "lush Japanese-derived Cantopop melodies with romantic nocturnal chord progressions",
         "1980s-90s Hong Kong Cantopop cover era, glossy urban warmth", "1980s-90s Japanese-influenced Hong Kong Cantopop ballad"),
        ("粤语励志/摇滚", "电吉他、贝斯、架子鼓、钢琴", "electric guitar, bass, drum kit, piano", "铜管组",
         ("港式八拍", "摇滚", "流行 4/4", "迪斯科四踩"), "driving uplifting Cantopop rock anthems with soaring sing-along hooks",
         "passionate Hong Kong band energy, rousing arena optimism", "rousing 1980s-90s Hong Kong Cantopop rock and inspirational anthem"),
        ("经典粤语情歌", "钢琴、电钢琴、萨克斯、清音电吉他", "piano, vintage electric piano, saxophone, clean electric guitar", "弦乐组",
         ("流行抒情", "港式八拍", "民谣 6/8", "八零年代合成律动"), "melodic Cantopop ballad lines with nostalgic major-minor harmony",
         "golden-era Hong Kong urban pop, warm analog studio romance", "classic 1980s-90s Hong Kong Cantopop urban love ballad"),
    ],
    "台湾": [
        ("台湾情感歌曲（含小调）", "钢琴、二胡、竹笛、木吉他", "piano, erhu, dizi bamboo flute, acoustic guitar", "弦乐组",
         ("小调舒缓", "流行抒情", "五声民谣", "民谣 6/8"), "gentle Taiwanese emotional melodies blending traditional Chinese xiaodiao with modern love ballad",
         "warm tender Taiwanese classic pop, graceful folk-infused intimacy", "classic Taiwanese emotional ballad blending gentle xiaodiao and modern love song"),
        ("都会叙事抒情（李宗盛流派）", "木吉他、钢琴、贝斯、架子鼓", "acoustic guitar, piano, bass, drum kit", "弦乐组",
         ("流行抒情", "指弹民谣", "民谣 6/8", "流行 4/4"), "conversational Taiwanese urban storytelling melodies with heartfelt lyrical hooks",
         "late-1980s to 1990s Taipei urban studio ballad, candid emotional depth", "1980s-90s Taiwanese urban narrative Mandopop ballad"),
        ("校园民歌", "木吉他、口琴、长笛、钢琴", "acoustic guitar, harmonica, flute, piano", "轻打击乐",
         ("指弹民谣", "轻扫弦", "五声民谣", "民谣 6/8"), "clear poetic 1970s-80s Taiwanese campus folk melodies with earnest acoustic strumming",
         "youthful nostalgic campus folk, literary sincerity and acoustic warmth", "1970s-80s Taiwanese campus folk song with acoustic guitar"),
    ],
    "日本": [
        ("日本传统/古风", "日本筝、尺八、三味线", "koto, shakuhachi, shamisen", "打击乐",
         ("自由散板", "能乐稀疏节拍", "盆舞", "太鼓固定音型"), "Japanese pentatonic scales (in and yo) with spacious phrasing",
         "ancient Japan, serene traditional atmosphere", "traditional Japanese classical and folk music"),
        ("昭和歌谣", "电钢琴、萨克斯、清音电吉他、贝斯", "electric piano, saxophone, clean electric guitar, bass", "铜管组",
         ("演歌抒情", "民谣 6/8", "流行抒情", "八零年代合成律动"), "nostalgic Showa-era kayokyoku and enka melodies with dramatic minor-key phrasing",
         "1970s-80s Showa Japanese pop and enka, lush studio brass and strings", "classic Showa-era Japanese kayokyoku and enka ballad"),
        ("青年励志/日系摇滚", "电吉他、木吉他、钢琴、架子鼓", "electric guitar, acoustic guitar, piano, drum kit", "弦乐组",
         ("摇滚", "J-Pop 八拍", "流行抒情", "动漫摇滚"), "passionate Japanese rock and inspirational ballad melodies with soaring anthemic choruses",
         "earnest rebellious Japanese youth rock and dramatic ballad intensity", "Japanese inspirational rock and dramatic arena ballad"),
        ("城市流行（City Pop）", "电钢琴、清音电吉他、贝斯、萨克斯", "electric piano, clean electric guitar, slap bass, saxophone", "铜管组",
         ("城市流行", "放克切分", "八零年代合成律动", "迪斯科四踩"), "breezy 1980s Tokyo city-pop melodies with jazzy seventh chords and funky groove",
         "retro 1980s Tokyo neon night drive, glossy sunny sophisti-pop", "1980s Japanese City Pop with electric piano and funky bass"),
        ("日本现代/动漫", "电吉他、钢琴、合成器、架子鼓", "electric guitar, piano, synthesizer, drum kit", "合成器铺底",
         ("流行抒情", "J-Pop 八拍", "动漫摇滚", "Lo-fi 慢摇"), "bright modern J-pop and anime melodies with dynamic key changes",
         "modern Japanese pop and anime energy", "modern J-pop and anime rock"),
    ],
    "韩国": [
        ("韩国传统", "伽倻琴、大琴、奚琴", "gayageum, daegeum, haegeum", "民族打击乐",
         ("缓板长鼓", "三拍摇曳", "四物游戏"), "Korean pentatonic lines with wide string bends and expressive vibrato",
         "han-infused emotional depth, dynamic Korean ensemble", "traditional Korean gugak music"),
        ("韩国演歌（Trot）", "手风琴、小号、电吉他、架子鼓", "accordion, trumpet, electric guitar, drum kit", "铜管组",
         ("演歌抒情", "流行 4/4", "三拍摇曳", "迪斯科四踩"), "bouncy duple-meter Korean trot melodies with expressive vocal bends and festive brass",
         "classic Korean trot, bittersweet joy and lively rhythm", "classic Korean trot song with expressive vocal ornamentation"),
        ("经典韩式抒情（80–90年代）", "钢琴、木吉他、大提琴、贝斯", "piano, acoustic guitar, cello, bass", "弦乐组",
         ("流行抒情", "民谣 6/8", "指弹民谣", "自由散板"), "poetic 1980s-90s Korean ballad melodies with tender piano and sweeping strings",
         "nostalgic Seoul autumn ballad, warm heartfelt acoustic elegance", "classic 1980s-90s Korean emotional pop ballad"),
        ("现代 K-Pop", "合成器、合成贝斯、电子鼓", "synthesizer, synth bass, electronic drums", "弦乐组",
         ("流行抒情", "K-Pop 切分", "K-R&B", "迪斯科四踩"), "polished K-pop hooks with sleek modern harmony",
         "sleek K-pop production, catchy dance hooks", "modern K-pop and Korean R&B"),
    ],
    "亚洲": [
        ("泰国", "兰纳木琴、泰国竹笛、泰国胡琴", "ranat ek xylophone, khlui flute, saw duang fiddle", "民族打击乐",
         ("泰国小钹循环", "泰国交错旋律", "莫拉姆切分"), "Thai seven-tone melodies with rapid interlocking ornamentation",
         "shimmering metallophones, warm tropical atmosphere", "traditional Thai piphat and molam folk"),
        ("印度", "西塔琴、塔布拉、班苏里笛", "sitar, tabla, bansuri flute", "弦乐组",
         ("阿拉普自由板", "凯赫尔瓦 8 拍", "廷塔尔 16 拍", "宝莱坞舞曲"), "Indian raga melodies with expressive glides and microtonal ornament",
         "rich raga color, cyclical percussion", "Indian classical and Bollywood fusion"),
        ("印尼/马来", "马来甘美兰、马来竹笛、马来小提琴", "Javanese gamelan metallophones, suling flute, violin", "民族打击乐",
         ("甘美兰慢板", "甘美兰交错音型", "马来民谣", "马来歌舞"), "Javanese pelog and slendro melodies with flowing suling lines",
         "tropical islands, shimmering bronze gamelan, Malay joget charm", "Indonesian gamelan and Malay folk music"),
        ("阿拉伯", "乌德琴、卡农琴、奈伊笛", "oud, qanun, ney flute", "民族打击乐",
         ("塔克西姆自由即兴", "阿以尤布", "马克苏姆", "达布卡"), "Arabic maqam melodies with quarter tones and ornate improvisation",
         "desert night, ornate Middle Eastern ornament", "Arabic maqam music"),
        ("波斯", "塔尔琴、桑图尔、卡曼恰", "tar, santur, kamancheh", "轻打击乐",
         ("波斯自由即兴", "波斯 6/8", "波斯 4/4"), "Persian dastgah melodies with quarter-tone inflections and graceful improvisation",
         "refined Persian chamber sound, poetic restraint", "poetic Persian classical music"),
    ],
    "欧洲": [
        ("俄罗斯", "巴扬手风琴、巴拉莱卡、小提琴", "bayan accordion, balalaika, violin", "弦乐组",
         ("俄罗斯谣曲", "三拍圆舞曲", "特列帕克"), "broad Russian folk melodies with minor-key longing",
         "snowy plains, soulful Russian folk", "Russian folk and romantic orchestral style"),
        ("意大利", "曼陀林、尼龙弦吉他、手风琴", "mandolin, nylon-string guitar, accordion", "弦乐组",
         ("意大利抒情自由板", "三拍圆舞曲", "意大利流行", "塔兰泰拉"), "lyrical Italian bel canto-style melodies with romantic harmony",
         "sunlit Mediterranean romance, passionate phrasing", "romantic Italian canzone and folk"),
        ("欧洲古典", "钢琴、小提琴、大提琴", "piano, violin, cello", "管弦乐队",
         ("古典柔板", "巴洛克", "三拍圆舞曲", "交响乐快板", "奏鸣式行板"), "classical European melodic development with rich functional harmony",
         "elegant concert hall, symphonic grandeur", "European classical and symphonic music"),
        ("西班牙", "弗拉门戈吉他、箱鼓、响板", "flamenco guitar, cajon, castanets", "打击乐",
         ("弗拉门戈自由板", "弗拉门戈 12 拍", "弗拉门戈伦巴", "布勒里亚"), "Phrygian dominant and Andalusian cadences with fiery guitar phrases",
         "passionate duende, dramatic tension and release", "passionate Spanish flamenco"),
        ("爱尔兰/凯尔特", "小提琴、锡哨、凯尔特竖琴", "fiddle, tin whistle, Celtic harp", "轻打击乐",
         ("爱尔兰慢曲", "爱尔兰吉格", "里尔"), "Dorian and Mixolydian Celtic melodies with cuts, rolls and turns",
         "misty green countryside, warm acoustic session", "Irish and Celtic folk music"),
    ],
    "非洲": [
        ("埃及", "乌德琴、卡农琴、奈伊笛、里格手鼓", "oud, qanun, ney flute, riq tambourine", "弦乐组",
         ("塔克西姆自由即兴", "瓦赫达", "马克苏姆", "赛迪节奏"), "Egyptian maqam melodies with ornamented oud and ney lines",
         "Nile river, ancient Egyptian mystique", "Egyptian Arabic classical and folk music"),
        ("非洲草原", "科拉琴、巴拉风、卡林巴、金贝鼓", "kora, balafon, kalimba, djembe", "轻打击乐",
         ("科拉循环拨弦", "西非 12/8", "非洲复节奏"), "repetitive uplifting pentatonic motifs with call-and-response phrasing",
         "savanna sunset, organic communal groove", "West African savanna roots music"),
    ],
    "美国": [
        ("美国民谣（综合）", "木吉他、班卓琴、小提琴", "acoustic guitar, banjo, fiddle", "轻打击乐",
         ("指弹民谣", "民谣 6/8", "轻扫弦", "乡村火车节奏"), "American major and blues-inflected melodies with simple heartfelt hooks",
         "open-road Americana, warm organic recording", "American roots folk and country"),
        ("美国西部牛仔", "木吉他、口琴、小提琴、班卓琴", "acoustic guitar, harmonica, fiddle, banjo", "弦乐组",
         ("西部民谣 3/4", "乡村火车节奏", "蓝草快板"), "wide-open western melodies with lonesome harmonica lines",
         "Wild West frontier, desert canyons, campfire", "American western cowboy folk"),
        ("美国爵士", "钢琴、萨克斯、低音提琴、爵士鼓", "piano, saxophone, upright bass, jazz drums", "铜管组",
         ("爵士慢歌", "布鲁斯", "摇摆爵士", "波普快板"), "jazz melodies with blue notes, extended chords and improvisation",
         "smoky jazz club, East Coast swing elegance", "American East Coast jazz"),
        ("夏威夷", "尤克里里、松弦吉他、夏威夷电吉他", "ukulele, slack-key guitar, Hawaiian steel guitar", "轻打击乐",
         ("草裙舞慢摇", "夏威夷华尔兹", "夏威夷摇摆"), "sunny major-key Hawaiian melodies with smooth sliding steel-guitar phrases",
         "ocean breeze, easygoing sunshine", "warm relaxed Hawaiian island music"),
    ],
    "中南美": [
        ("拉丁/加勒比", "钢琴、小号、康加鼓、低音提琴", "piano montuno, trumpet, congas, upright bass", "铜管组",
         ("波丽露", "昆比亚", "萨尔萨", "曼波", "卡吕普索"), "passionate Latin melodies with montuno patterns and bright brass",
         "Caribbean sunshine, festive Latin energy", "Latin and Caribbean salsa, cumbia and calypso"),
        ("巴西", "尼龙弦吉他、卡瓦基尼、潘代罗铃鼓", "nylon-string guitar, cavaquinho, pandeiro", "轻打击乐",
         ("Bossa Nova", "桑巴", "巴西抒情"), "Brazilian melodies with lush extended chords and syncopated phrasing",
         "Rio beach, warm bossa sway, carnival samba", "Brazilian bossa nova and samba"),
        ("阿根廷探戈", "班多钮手风琴、小提琴、钢琴", "bandoneon, violin, piano", "弦乐组",
         ("探戈抒情", "探戈", "米隆加"), "dramatic tango melodies with passionate minor-key lines",
         "Buenos Aires night, dramatic tango passion", "Argentine tango"),
        ("拉美民谣/新歌运动", "尼龙弦吉他、木吉他、低音提琴、手鼓", "nylon-string guitar, acoustic guitar, upright bass, hand percussion", "轻打击乐",
         ("指弹民谣", "民谣 6/8", "波丽露", "自由散板"), "earthy soulful Latin American acoustic folk melodies with poetic phrasing",
         "intimate Afro-Latin and Andean acoustic warmth, earthy percussion", "Latin American acoustic folk and nueva cancion"),
    ],
    "澳洲": [
        ("澳洲原住民", "迪吉里杜管、打击木棒、木吉他", "didgeridoo, clapsticks, acoustic guitar", "民族打击乐",
         ("原住民持续音", "澳洲民谣", "部落鼓点"), "earthy modal melodies over deep didgeridoo drones",
         "red outback, ancient dreamtime atmosphere", "Australian Aboriginal-inspired and outback folk music"),
        ("太平洋岛屿", "大溪地木鼓、尤克里里、木吉他", "Tahitian toere slit drum, pahu drum, ukulele, acoustic guitar", "民族打击乐",
         ("海岛自由板", "大溪地慢摇", "大溪地快舞"), "bright Polynesian melodies with chant-like phrases",
         "South Pacific lagoon, vibrant island drums", "Polynesian and Tahitian Pacific island music"),
    ],
    "电影/现代": [
        ("电影史诗", "小提琴、圆号、定音鼓、钢琴", "violins, French horns, timpani, piano", "打击乐",
         ("稀疏悬念脉冲", "弦乐固定音型", "英雄进行曲", "电影 6/8"), "memorable wide-ranging cinematic themes with gradual harmonic build-ups",
         "huge widescreen atmosphere, triumphant heroic climax", "grand epic cinematic orchestral film score"),
        ("风光/广阔自然", "钢琴、法国号、大提琴、长笛", "piano, French horn, cello, flute", "弦乐组",
         ("电影持续音", "电影 6/8", "弦乐固定音型"), "expansive lyrical themes with open harmonies",
         "breathtaking landscapes, sweeping aerial views", "sweeping cinematic nature and landscape score"),
        ("宇宙/科技感", "合成器铺底、琶音合成器、深沉低音", "synth pads, arpeggiated synths, deep synth bass", "弦乐组",
         ("太空无固定拍", "电子脉冲", "半速电子节拍"), "futuristic motifs with shimmering synth textures",
         "outer space, futuristic technology, wonder", "cosmic sci-fi electronic score"),
        ("电子/电音", "合成主音、合成贝斯、电子鼓", "lead synth, synth bass, electronic drums", "合成器铺底",
         ("氛围电子", "Synthwave", "House 四踩", "Trance 推进"), "catchy electronic hooks with bright synth leads",
         "neon lights, pulsing electronic energy", "modern electronic dance music"),
        ("人间烟火/日常细腻", "木吉他、钢琴、贝斯", "acoustic guitar, piano, bass", "轻打击乐",
         ("Lo-fi 慢摇", "指弹民谣", "轻扫弦", "爵士刷鼓"), "warm intimate melodies with simple heartfelt phrases",
         "everyday life, cozy streets, gentle details", "warm acoustic indie folk for everyday life"),
        ("Relax/休闲度假", "电钢琴、尤克里里、萨克斯", "electric piano, ukulele, saxophone", "合成器铺底",
         ("Bossa Nova", "Downtempo", "Lo-fi 慢摇", "热带 House"), "laid-back melodies with smooth jazzy chords",
         "vacation mood, sunny lounge, relaxed groove", "relaxing lounge and vacation music"),
        ("节日气氛", "钢琴、铃琴、手风琴、小提琴", "piano, glockenspiel, accordion, violin", "铜管组",
         ("音乐盒 3/4", "三拍圆舞曲", "节日摇摆", "节日进行曲"), "joyful festive melodies with bright bell tones",
         "celebration, festive lights, joyful gathering", "festive holiday celebration music"),
        ("激烈律动", "失真电吉他、合成贝斯、架子鼓", "distorted electric guitar, synth bass, drum kit", "铜管组",
         ("摇滚", "放克切分", "Drum & Bass", "House 四踩"), "driving riffs and punchy rhythmic hooks",
         "high energy, intense rhythmic drive", "intense energetic rock and electronic groove"),
        ("清新自然/小桥流水", "钢琴、木吉他、长笛、钟琴", "piano, acoustic guitar, flute, glockenspiel", "木管组",
         ("流水分解", "轻快 6/8", "轻扫弦", "指弹民谣"), "light flowing melodies with airy harmonies",
         "babbling brook, fresh morning, gentle nature", "fresh light acoustic music inspired by nature"),
        ("治愈/新世纪", "钢琴、竖琴、长笛", "piano, harp, flute", "合成器铺底",
         ("自由散板", "流水分解", "新世纪 6/8", "电影持续音"), "soothing consonant melodies with spacious harmonies",
         "healing calm, peaceful new age atmosphere", "healing new age music"),
        ("灵魂乐", "电钢琴、哈蒙德风琴、贝斯、萨克斯", "electric piano, Hammond organ, bass, saxophone", "铜管组",
         ("灵魂抒情", "灵魂慢摇", "摩城反拍", "放克切分"), "soulful melodies with gospel-tinged chords and expressive phrasing",
         "warm soul groove, heartfelt emotion", "classic soul music"),
        ("通用现代", "钢琴、电吉他、合成器、架子鼓", "piano, electric guitar, synthesizer, drums", "弦乐组",
         ("流行抒情", "流行 4/4", "迪斯科四踩"), "modern pop melodies with clear hooks",
         "contemporary polished production", "modern cinematic pop"),
    ],
}

# rhythm name -> (English description, tempo class: slow/mid/fast, bpm low, bpm high)
RHYTHM_CATALOG: Dict[str, Tuple[str, str, int, int]] = {
    "自由散板": ("free rubato pulse", "slow", 56, 68),
    "五声民谣": ("pentatonic folk 4/4", "mid", 80, 96),
    "民歌小快板": ("lively folk 2/4", "fast", 104, 120),
    "丝竹行板": ("graceful silk-and-bamboo andante", "slow", 62, 74),
    "流行抒情": ("pop ballad 4/4", "slow", 66, 78),
    "港式八拍": ("Hong Kong pop 8-beat groove", "mid", 92, 108),
    "八零年代合成律动": ("80s synth groove", "mid", 100, 116),
    "迪斯科四踩": ("disco four-on-the-floor", "fast", 116, 126),
    "信天游长句": ("xintianyou long-phrase folk pulse", "slow", 60, 74),
    "秧歌": ("yangge folk dance 2/4", "fast", 100, 116),
    "锣鼓快板": ("fast luogu percussion allegro", "fast", 112, 128),
    "山歌自由板": ("free mountain-song pacing", "slow", 56, 68),
    "三拍摇曳": ("lilting triple-meter sway", "mid", 84, 100),
    "圆圈舞": ("lively circle-dance rhythm", "fast", 104, 120),
    "木卡姆散板": ("free-flowing muqam introduction", "slow", 56, 68),
    "7/8 切分": ("lilting 7/8 syncopation", "mid", 88, 104),
    "赛乃姆": ("Xinjiang sanam dance 2/4", "fast", 100, 120),
    "渐快歌舞": ("accelerating folk dance rhythm", "fast", 104, 124),
    "长调自由板": ("broad free long-song pacing", "slow", 52, 64),
    "奔马节奏": ("galloping steppe pulse", "fast", 108, 124),
    "草原舞": ("steppe dance 4/4", "mid", 92, 108),
    "二人转慢板": ("errenzhuan slow folk pulse", "slow", 64, 76),
    "东北秧歌": ("northeastern yangge 2/4", "fast", 100, 116),
    "小调舒缓": ("gentle xiaodiao folk 4/4", "slow", 64, 76),
    "花鼓戏小调": ("Hunan flower-drum tune 2/4", "mid", 84, 100),
    "流水分解": ("flowing arpeggiated pattern", "slow", 60, 74),
    "船歌": ("barcarolle 6/8", "mid", 72, 88),
    "号子节奏": ("work-song call rhythm 2/4", "mid", 84, 100),
    "江湖散板": ("free wuxia rubato", "slow", 58, 70),
    "武侠进行": ("wuxia march 4/4", "mid", 92, 108),
    "战鼓固定音型": ("driving war-drum ostinato", "fast", 108, 124),
    "高原持续音": ("slow spacious drone", "slow", 52, 64),
    "锅庄慢舞": ("slow Tibetan guozhuang circle dance", "mid", 76, 90),
    "藏族舞": ("Tibetan dance 4/4", "fast", 96, 112),
    "能乐稀疏节拍": ("sparse noh-inspired pulse", "slow", 52, 64),
    "盆舞": ("bon dance 2/4", "mid", 88, 104),
    "太鼓固定音型": ("driving taiko ostinato", "fast", 108, 124),
    "缓板长鼓": ("slow flexible janggu pulse", "slow", 56, 68),
    "四物游戏": ("samulnori compound groove", "fast", 100, 118),
    "演歌抒情": ("enka ballad 4/4", "slow", 64, 76),
    "民谣 6/8": ("folk 6/8", "mid", 76, 92),
    "城市流行": ("city pop syncopation", "mid", 96, 112),
    "J-Pop 八拍": ("J-pop 8-beat", "fast", 112, 128),
    "动漫摇滚": ("anime rock 4/4", "fast", 120, 140),
    "Lo-fi 慢摇": ("lo-fi slow sway", "slow", 68, 84),
    "K-Pop 切分": ("K-pop syncopated groove", "fast", 104, 124),
    "K-R&B": ("smooth K-R&B groove", "mid", 80, 96),
    "泰国小钹循环": ("light Thai ching cymbal cycles", "slow", 64, 78),
    "泰国交错旋律": ("interlocking Thai folk groove", "mid", 88, 104),
    "莫拉姆切分": ("syncopated molam groove", "fast", 104, 120),
    "阿拉普自由板": ("free alap-like opening over drone", "slow", 52, 64),
    "凯赫尔瓦 8 拍": ("keherwa 8-beat cycle", "mid", 84, 100),
    "廷塔尔 16 拍": ("teental 16-beat cycle", "mid", 92, 108),
    "宝莱坞舞曲": ("Bollywood dance rhythm", "fast", 108, 124),
    "甘美兰慢板": ("slow gamelan pulse", "slow", 56, 68),
    "甘美兰交错音型": ("interlocking gamelan patterns", "mid", 84, 104),
    "马来民谣": ("Malay folk 4/4", "mid", 80, 96),
    "马来歌舞": ("Malay joget dance rhythm", "fast", 104, 120),
    "塔克西姆自由即兴": ("free taqsim improvisation", "slow", 52, 64),
    "阿以尤布": ("ayyub 2/4", "mid", 84, 100),
    "马克苏姆": ("maqsum rhythm", "mid", 92, 108),
    "达布卡": ("dabke dance rhythm", "fast", 108, 124),
    "波斯自由即兴": ("free Persian avaz flow", "slow", 52, 64),
    "波斯 6/8": ("Persian 6/8 groove", "mid", 84, 104),
    "波斯 4/4": ("Persian 4/4", "mid", 80, 96),
    "俄罗斯谣曲": ("Russian folk ballad pulse", "slow", 62, 76),
    "三拍圆舞曲": ("waltz 3/4", "mid", 84, 104),
    "特列帕克": ("trepak fast dance", "fast", 112, 132),
    "意大利抒情自由板": ("tender Italian rubato ballad", "slow", 60, 72),
    "意大利流行": ("Italian pop 4/4", "mid", 88, 104),
    "塔兰泰拉": ("tarantella 6/8", "fast", 112, 132),
    "古典柔板": ("classical adagio", "slow", 54, 66),
    "巴洛克": ("baroque 4/4", "mid", 84, 100),
    "交响乐快板": ("symphonic allegro", "fast", 112, 132),
    "奏鸣式行板": ("sonata-style andante", "mid", 72, 86),
    "弗拉门戈自由板": ("free expressive flamenco opening", "slow", 60, 72),
    "弗拉门戈 12 拍": ("flamenco 12-beat compas", "mid", 88, 108),
    "弗拉门戈伦巴": ("flamenco rumba", "fast", 100, 116),
    "布勒里亚": ("fast buleria", "fast", 120, 140),
    "爱尔兰慢曲": ("slow Irish air", "slow", 56, 68),
    "爱尔兰吉格": ("Irish jig 6/8", "fast", 104, 120),
    "里尔": ("Celtic reel 4/4", "fast", 112, 128),
    "瓦赫达": ("wahda slow rhythm", "slow", 60, 74),
    "赛迪节奏": ("saidi rhythm", "fast", 100, 116),
    "科拉循环拨弦": ("rolling kora ostinato", "slow", 64, 78),
    "西非 12/8": ("West African 12/8 polyrhythm", "mid", 84, 100),
    "非洲复节奏": ("interlocking African polyrhythm", "fast", 104, 120),
    "指弹民谣": ("fingerpicked folk 4/4", "slow", 66, 80),
    "轻扫弦": ("light strummed 4/4", "mid", 88, 104),
    "乡村火车节奏": ("country train beat", "fast", 108, 124),
    "西部民谣 3/4": ("western folk waltz 3/4", "slow", 66, 80),
    "蓝草快板": ("fast bluegrass", "fast", 120, 140),
    "爵士慢歌": ("jazz ballad", "slow", 58, 70),
    "布鲁斯": ("12-bar blues shuffle", "mid", 76, 92),
    "摇摆爵士": ("swing jazz", "mid", 100, 120),
    "波普快板": ("fast bebop", "fast", 140, 160),
    "草裙舞慢摇": ("gentle hula sway 4/4", "slow", 66, 80),
    "夏威夷华尔兹": ("Hawaiian waltz", "mid", 80, 96),
    "夏威夷摇摆": ("Hawaiian swing", "mid", 96, 112),
    "波丽露": ("bolero", "slow", 66, 80),
    "昆比亚": ("cumbia 2/4", "mid", 88, 100),
    "萨尔萨": ("salsa clave groove", "fast", 96, 112),
    "曼波": ("mambo", "fast", 100, 116),
    "卡吕普索": ("Caribbean calypso", "mid", 96, 112),
    "Bossa Nova": ("bossa nova", "mid", 76, 92),
    "桑巴": ("samba 2/4", "fast", 96, 112),
    "巴西抒情": ("Brazilian lyrical groove", "slow", 64, 78),
    "探戈抒情": ("lyrical tango", "slow", 62, 74),
    "探戈": ("tango 2/4", "mid", 84, 100),
    "米隆加": ("milonga", "fast", 100, 116),
    "原住民持续音": ("deep didgeridoo drone pulse", "slow", 52, 64),
    "澳洲民谣": ("Australian folk 4/4", "mid", 84, 100),
    "部落鼓点": ("tribal drum groove", "fast", 100, 116),
    "海岛自由板": ("free island pacing", "slow", 56, 68),
    "大溪地慢摇": ("Tahitian slow sway 4/4", "mid", 76, 90),
    "大溪地快舞": ("fast Tahitian drum dance", "fast", 112, 132),
    "稀疏悬念脉冲": ("sparse suspense pulse", "slow", 56, 68),
    "弦乐固定音型": ("driving string ostinato", "fast", 104, 124),
    "英雄进行曲": ("heroic march 4/4", "mid", 88, 104),
    "电影 6/8": ("cinematic 6/8", "mid", 72, 88),
    "电影持续音": ("slow cinematic drone", "slow", 52, 64),
    "太空无固定拍": ("beatless ambient space drift", "slow", 50, 62),
    "电子脉冲": ("pulsing electronic beat", "mid", 90, 108),
    "半速电子节拍": ("half-time electronic beat", "slow", 70, 84),
    "氛围电子": ("ambient electronic pulse", "slow", 64, 80),
    "Synthwave": ("synthwave 8th-note drive", "mid", 100, 116),
    "House 四踩": ("house four-on-the-floor", "fast", 118, 126),
    "Trance 推进": ("trance build", "fast", 128, 138),
    "爵士刷鼓": ("jazz brushed drums 4/4", "mid", 76, 92),
    "Downtempo": ("downtempo groove", "slow", 70, 86),
    "热带 House": ("tropical house", "mid", 104, 116),
    "音乐盒 3/4": ("music-box 3/4", "slow", 66, 80),
    "节日摇摆": ("festive swing", "mid", 100, 116),
    "节日进行曲": ("festive march", "fast", 108, 120),
    "摇滚": ("rock 4/4", "fast", 112, 132),
    "放克切分": ("funk syncopation", "mid", 96, 112),
    "Drum & Bass": ("drum and bass", "fast", 160, 174),
    "轻快 6/8": ("light 6/8", "mid", 76, 92),
    "新世纪 6/8": ("new age 6/8", "slow", 64, 78),
    "灵魂抒情": ("soul ballad 6/8", "slow", 60, 74),
    "灵魂慢摇": ("soul slow groove 4/4", "mid", 76, 90),
    "摩城反拍": ("Motown backbeat", "fast", 108, 124),
    "流行 4/4": ("modern pop 4/4", "mid", 96, 112),
}

AREA_OPTIONS: Tuple[str, ...] = tuple(STYLE_TREE.keys())
STYLE_OPTIONS: Tuple[str, ...] = tuple(s[0] for styles in STYLE_TREE.values() for s in styles)
STYLE_AREA: Dict[str, str] = {s[0]: area for area, styles in STYLE_TREE.items() for s in styles}
_STYLE_INFO: Dict[str, Dict[str, Any]] = {
    s[0]: {
        "area": area, "main_zh": s[1], "main_en": s[2], "aux": s[3], "rhythms": tuple(s[4]),
        "melody": s[5], "vocabulary": s[6], "en_style": s[7],
    }
    for area, styles in STYLE_TREE.items() for s in styles
}
RHYTHM_OPTIONS_V2: Tuple[str, ...] = tuple(
    dict.fromkeys([r for s in STYLE_OPTIONS for r in _STYLE_INFO[s]["rhythms"]] + list(RHYTHM_CATALOG.keys()))
)
# ---------------- t529u: 层次与表达方式 (lyric craft + musical layering) ----------------
LAYERING_CATALOG: Dict[str, Dict[str, str]] = {
    "故事情感": {
        "desc_zh": "情绪优先，片段意象与强烈情感词突出冲突，前抑后扬",
        "en_front": "restrained, emotionally vulnerable sparse opening",
        "en_back": "surging emotional clash and cathartic release in chorus and bridge",
        "en_structure": "restrained intimate opening building through emotional conflict into a soaring cathartic chorus and intense bridge",
        "lyric_instruction": (
            "Emotion-first lyric writing: lines may be fragmentary rather than strictly linear; "
            "lead with vivid, emotionally coloured concrete imagery and words that sharpen the inner conflict. "
            "Section plan: [Intro] -> [Verse 1] -> [Pre-Chorus] -> [Chorus] -> [Verse 2] -> [Chorus] -> [Bridge] -> [Final Chorus] -> [Outro]."
        ),
        "auto_vocal": "",
    },
    "故事叙事": {
        "desc_zh": "讲清故事核心脉络与起伏转折，高潮与副歌记忆点层层叠加",
        "en_front": "sparse narrative opening",
        "en_back": "gradually layering instruments with stacked repeated chorus hooks",
        "en_structure": "narrative verses layering instruments progressively toward a stacked, repeated anthemic chorus climax",
        "lyric_instruction": (
            "Narrative storytelling with clear turns and ups and downs (never flat or linear listing): "
            "trace the turning point of the story and let the climax/hook repeat and stack emotionally in the final choruses. "
            "Section plan: [Intro] -> [Verse 1] -> [Pre-Chorus] -> [Chorus] -> [Verse 2] -> [Pre-Chorus] -> [Chorus] -> [Bridge] -> [Final Chorus] -> [Outro]."
        ),
        "auto_vocal": "",
    },
    "平铺直叙→高潮": {
        "desc_zh": "前段明快平实地交代事情，中后段蓄力跃入情感高潮再回落",
        "en_front": "brisk, clear storytelling verses",
        "en_back": "strong lift into an emotional chorus climax, then calm return",
        "en_structure": "brisk plainspoken verses laying out the scene, rising sharply into a powerful emotional chorus climax and returning calmly",
        "lyric_instruction": (
            "Fast, plainspoken yet poetic narration in the verses that clearly lays out what happened, "
            "then erupts into a heartfelt emotional chorus climax before settling back in the outro. "
            "Section plan: [Intro] -> [Verse 1] -> [Verse 2] -> [Pre-Chorus] -> [Chorus] -> [Bridge] -> [Chorus] -> [Outro]."
        ),
        "auto_vocal": "",
    },
    "关怀问候": {
        "desc_zh": "温柔问候与倾听，帮听者看见核心困扰并自我觉察（适合心理/治愈）",
        "en_front": "warm, unhurried intimate opening",
        "en_back": "gentle comforting swell in chorus without harshness",
        "en_structure": "intimate warm accompaniment with gentle comforting swells, steady breathing space, and tender reassuring cadence",
        "lyric_instruction": (
            "Write as a caring, gentle voice greeting and asking the listener with warmth, "
            "softly naming their hidden burden and inviting self-reflection like a quiet counselling moment (never clinical or preachy). "
            "Section plan: [Intro] -> [Verse 1] -> [Chorus] -> [Verse 2] -> [Chorus] -> [Bridge] -> [Outro]."
        ),
        "auto_vocal": "",
    },
    "引导反思·对唱": {
        "desc_zh": "循循善诱引导对方吐露心结并反思，适合男女对唱（默认切男女对唱）",
        "en_front": "intimate conversational call-and-response opening",
        "en_back": "intertwining duet harmonies building toward heartfelt realization",
        "en_structure": "conversational call-and-response duet verses converging into warm intertwined chorus harmonies and reflective bridge",
        "lyric_instruction": (
            "Male-female dialogue/duet structure: one voice gently guides and questions while the other gradually opens up, "
            "voices their inner knot (心结), and arrives at reflection together in the chorus. Use [Male Vocal], [Female Vocal], [Duet] tags. "
            "Section plan: [Intro] -> [Verse 1] -> [Verse 2] -> [Chorus] -> [Bridge] -> [Final Chorus] -> [Outro]."
        ),
        "auto_vocal": "男女对唱",
    },
    "简单心情": {
        "desc_zh": "纯粹抒发一种轻松当下心境（如望海看天），内容简明、结构轻盈",
        "en_front": "light, steady breezy texture throughout",
        "en_back": "open, effortless steady groove with carefree warmth",
        "en_structure": "light breezy steady arrangement throughout, open airy phrasing and simple catchy refrain",
        "lyric_instruction": (
            "Capture one pure, carefree mood (like looking at open sea and blue sky) with crisp, light imagery and effortless singable lines; "
            "keep structure simple and uncluttered. "
            "Section plan: [Intro] -> [Verse 1] -> [Chorus] -> [Verse 2] -> [Chorus] -> [Outro]."
        ),
        "auto_vocal": "",
    },
    "励志呐喊": {
        "desc_zh": "逆风破局、热血点燃，副歌爆发力强且适合合唱（适合港乐/日系励志）",
        "en_front": "driving earnest verses building momentum",
        "en_back": "explosive anthemic sing-along chorus with soaring energy",
        "en_structure": "driving rhythmic verses accelerating into a huge anthemic sing-along chorus climax and triumphant bridge",
        "lyric_instruction": (
            "Rousing, defiant inspirational lyricism: turn struggle and wind-against-the-face into an unforgettable, punchy sing-along chorus hook. "
            "Section plan: [Intro] -> [Verse 1] -> [Pre-Chorus] -> [Chorus] -> [Verse 2] -> [Pre-Chorus] -> [Chorus] -> [Bridge] -> [Final Chorus] -> [Outro]."
        ),
        "auto_vocal": "",
    },
    "祷告/默想": {
        "desc_zh": "静谧虔诚、向内倾诉或仰望交托，由低语渐入笃定再归宁静",
        "en_front": "hushed reverent sparse opening",
        "en_back": "warm heartfelt middle swell dissolving into peaceful stillness",
        "en_structure": "hushed meditative opening, gentle reverent swell in middle chorus, settling back into peaceful quiet outro",
        "lyric_instruction": (
            "Quiet, reverent, inward prayer or meditation: honest whisper in the verses, warm trust and surrender in the chorus, peaceful stillness at the end. "
            "Section plan: [Intro] -> [Verse 1] -> [Chorus] -> [Verse 2] -> [Chorus] -> [Bridge] -> [Outro]."
        ),
        "auto_vocal": "",
    },
    "渐弱余韵": {
        "desc_zh": "中段饱满抒发后逐步抽离乐器与音量，留白收束、余味悠长",
        "en_front": "fuller expressive middle section",
        "en_back": "gradually thinning instruments and softening into a lingering fade",
        "en_structure": "full expressive body that gradually strips back instruments and softens into an intimate lingering outro",
        "lyric_instruction": (
            "Let the emotional center bloom in the middle, then gently pull back to sparse, lingering poetic lines that leave space and resonance at the end. "
            "Section plan: [Intro] -> [Verse 1] -> [Chorus] -> [Verse 2] -> [Chorus] -> [Outro]."
        ),
        "auto_vocal": "",
    },
    "唐诗体": {
        "desc_zh": "句式工整、对仗凝练、借景抒情（古风/中国风/中国传统优先）",
        "en_front": "restrained classical symmetrical phrasing",
        "en_back": "stately lyrical swell with poised classical cadence",
        "en_structure": "balanced symmetrical classical phrasing, spacious opening with graceful poetic swell in the refrain",
        "lyric_instruction": (
            "Tang-poetry inspired craft (唐诗体): regular, balanced line lengths (5- or 7-character cadence where natural), "
            "refined parallelism (对仗), crisp landscape imagery carrying deep emotion. "
            "Section plan: [Intro] -> [Verse 1] -> [Chorus] -> [Verse 2] -> [Chorus] -> [Bridge] -> [Outro]."
        ),
        "auto_vocal": "",
    },
    "宋词体": {
        "desc_zh": "长短句错落飘逸、意境流转、余韵悠长（古风/中国风/中国传统优先）",
        "en_front": "fluid asymmetrical rubato phrasing",
        "en_back": "graceful flowing rise with lingering poetic resonance",
        "en_structure": "flowing asymmetrical rubato phrasing, breathing instrumental interludes, graceful emotional rise and lingering fade",
        "lyric_instruction": (
            "Song-ci inspired craft (宋词体): graceful, flowing irregular long-and-short lines (长短句错落), "
            "evocative atmospheric imagery, delicate emotional turns and lingering resonance. "
            "Section plan: [Intro] -> [Verse 1] -> [Pre-Chorus] -> [Chorus] -> [Verse 2] -> [Bridge] -> [Chorus] -> [Outro]."
        ),
        "auto_vocal": "",
    },
}
LAYERING_OPTIONS: Tuple[str, ...] = tuple(LAYERING_CATALOG.keys())
LEGACY_LAYERING_MAP: Dict[str, str] = {
    "平稳贯穿": "简单心情",
    "逐层递进": "故事叙事",
    "渐强到副歌": "平铺直叙→高潮",
    "先抑后扬": "故事情感",
    "渐弱收尾": "渐弱余韵",
}
_POETIC_CHINESE_STYLES: Tuple[str, ...] = ("古风", "中国风", "中国传统")

# ---------------- t529u: 经典流派目录 (37 entries; Suno descriptors are artist-name-free) ----------------
CLASSIC_NONE = "自动/无"

CLASSIC_CATALOG: Tuple[Dict[str, str], ...] = (
    {
        "label": "港产武侠影视 · 豪情侠义",
        "region": "香港",
        "style": "武侠音乐",
        "singer": "罗文 / 甄妮 / 关正杰（黄霑、顾嘉煇作曲体系）",
        "songs": "《铁血丹心》(1983)、《世间始终你好》(1983)、《沧海一声笑》(1990)",
        "vocal": "浑厚亮堂、字正腔圆的粤语男中/高音与清亮穿透力女声对唱，气息饱满、咬字铿锵、极富侠气与戏剧张力。",
        "arrangement": "五声调式与西洋管弦交响结合，古筝/竹笛/琵琶领奏配定音鼓、铜管与弦乐齐奏，110–132 BPM。",
        "suno": "1980s Hong Kong wuxia TV theme vocal style, heroic resonant Cantonese male baritone and soaring bright female duet, crisp theatrical articulation, passionate chivalrous drama, vintage studio reverb",
        "lyric_craft": "短促铿锵的江湖豪情句式，善用山河、风雨、刀剑与知己意象，男女呼应或大合唱副歌一气呵成、朗朗上口。",
    },
    {
        "label": "玉置浩二脉络 · 深情柔韧",
        "region": "香港",
        "style": "港乐日流（日语翻唱）",
        "singer": "张学友 / 张国荣",
        "songs": "张学友《李香兰》(1990 ←《行かないで》)；张国荣《拒绝再玩》(1987 ←《じれったい》)",
        "vocal": "张学友中低音厚润、弱声气声细腻、高音胸声饱满且颤音宽缓深沉；张国荣慵懒磁性的男中低音、咬字带都市颓美与性感张力。",
        "arrangement": "1980s–90s 温暖模拟录音棚质感，慢板深情或中板摇滚律动，深夜怀旧与细腻深情。",
        "suno": "1980s-90s Japanese-influenced Cantopop ballad vocal feel, rich warm Cantonese male baritone-tenor with silky breathy soft verses, deep controlled vibrato, soaring heartfelt chorus, warm analog studio reverb",
        "lyric_craft": "善用深夜、微雨、回忆片段与克制深情的独白，前段轻声诉说、副歌以长音拉高情绪浓度，留白耐听。",
    },
    {
        "label": "桑田佳祐/德永英明脉络 · 苦情缠绵",
        "region": "香港",
        "style": "港乐日流（日语翻唱）",
        "singer": "张学友",
        "songs": "《每天爱你多一些》(1991 ←《真夏の果実》)、《蓝雨》(1986 ←《Rainy Blue》)",
        "vocal": "音域宽广、中低音醇厚、副歌高音带撕裂感真假声转换与克制哭腔，弱拍气声与强拍爆发反差极大。",
        "arrangement": "1980s–90s 港乐黄金期制作，72–86 BPM，由安静铺垫层层推进至大副歌，缠绵而痛彻心扉。",
        "suno": "Early 1990s Cantopop emotional power ballad vocal style, expressive Cantonese male tenor with tender breathy low verses and aching passionate high-register chorus, smooth falsetto turns, lush vintage studio warmth",
        "lyric_craft": "以天气、季节、日常瞬间映照深情执着，副歌核心短句反复回旋、逐次递进，唱出绵长而不直白的爱恋。",
    },
    {
        "label": "日流快板励志 · 疾走热血",
        "region": "香港",
        "style": "粤语励志/摇滚",
        "singer": "李克勤 / Beyond（黄家驹）",
        "songs": "李克勤《红日》(1992 ← 大事MAN《それが大事》)；Beyond《海阔天空》(1993)、《光辉岁月》(1990)",
        "vocal": "李克勤吐字疾速清晰、零瑕疵稳健高音、明亮昂扬；黄家驹沙哑粗砺却极富穿透力与呐喊感，尾音嘶哑真诚。",
        "arrangement": "1990s 港乐现场乐队与大合唱制作，120–145 BPM 疾走八拍或宏大摇滚慢板，鼓舞人心、热血无畏。",
        "suno": "Early 1990s uplifting Cantopop rock anthem vocal feel, bright crisp or passionately raspy Cantonese male lead vocal with soaring anthemic sing-along chorus, spirited stadium arena energy, vintage live band warmth",
        "lyric_craft": "直抒胸臆、节奏明快有力，前段写逆境与奔跑、副歌用简短铿锵的信念句反复叠唱，燃起共鸣与希望。",
    },
    {
        "label": "都市深情 · 华丽沧桑",
        "region": "香港",
        "style": "经典粤语情歌",
        "singer": "梅艳芳 / 陈百强 / 王菲（早期粤语）",
        "songs": "梅艳芳《似是故人来》(1991)；陈百强《一生何求》(1989)；王菲《容易受伤的女人》(1992)",
        "vocal": "梅艳芳醇厚磁性的极低女低音、带华丽烟熏感与沧桑韵味；陈百强温润忧郁的贵族男中音；王菲空灵飘逸的真假声。",
        "arrangement": "1980s–90s 香港都市模拟棚录质感，68–84 BPM，优雅、宿命感与都市孤独并存。",
        "suno": "Late 1980s Hong Kong urban Cantopop ballad vocal feel, sultry deep smoky female contralto or melancholic warm male baritone with poignant expressive vibrato, classy nostalgic analog studio atmosphere",
        "lyric_craft": "词风典雅含蓄、带都市宿命与人事沧桑感，善用精炼意象与今昔对照，情绪克制而余韵绵长。",
    },
    # t536u/t538u: additional detailed classic vocal analyses
    {
        "label": "张国荣系 · 魅力优雅戏剧感性男声",
        "region": "香港",
        "style": "经典粤语情歌",
        "singer": "张国荣（男）",
        "songs": "《Monica》(1984)、《风继续吹》(1983)、《沉默是金》(1987)、《今生今世》(1987)",
        "vocal": "默认人声：男声。张国荣是带磁性与柔美气质的男中音，音色温润、略带丝绒般的暗色和细微沙感，成熟、优雅、性感而富舞台魅力，柔情与戏剧张力并存。\n音域与声区：低音深沉私密，中音自然饱满，是主要表现区；向高音推进时仍保留胸声的厚度，再用混声把情绪推高，少量轻柔头声或假声用于脆弱、梦幻的句尾。\n颤音与转音：偏好连贯的长线，长音后半加入中速、优雅的颤音；用少量滑音、倚音和句尾弯音表现情绪，较少做大段花哨转音。\n咬字与发音：粤语字音讲究，能为旋律调整咬字而仍保持九声可辨；唇齿与送气音有亲近感，部分句子略带松弛的口语拖腔，关键语句会刻意放慢、加重。\n气息：气息深而稳定，强弱转换平滑；轻声贴近麦克风时带温热气声，戏剧性句子可闻深吸气，营造告白前的犹疑。\n动态：从私语般的弱声逐步推到热情的中强声，强弱像表演中的对白起伏；常用停顿和突然收敛制造张力。\n分段：主歌沉稳、贴近听众，如私下倾诉；预副歌加深情绪并拉长乐句，眼神般的期待渐强；副歌舒展而富感染力，唱出深情与不舍；桥段转为更戏剧化的表达或短暂脆弱停顿，最后以优雅克制的长音收束。",
        "arrangement": "1980年代香港粤语流行，抒情约68–90 BPM，舞曲约110–124 BPM；钢琴、弦乐组、萨克斯、清音或失真适量的电吉他、合成器、贝斯和带80年代混响的架子鼓；副歌加入和声与弦乐铺底，整体华丽而温暖。",
        "suno": "1980s classic Cantopop vocal style, charismatic warm velvety male baritone, elegant sensual low register, theatrical phrasing, smooth legato, graceful lingering vibrato, intimate breathy confession, lush vintage reverb",
        "lyric_craft": "用第二人称告白或内心独白，写执着、告别、孤独与深情；意象可用夜风、舞台灯光、海边夜色、雨中霓虹和旧日身影；粤语写作要注意平仄与九声旋律的配合，国语写作保持优雅长句；主歌铺陈场景，预副歌提出未说出口的问题，副歌用一句深情且可延展的告白，桥段以戏剧性转折揭示压抑的情绪。不要照搬原歌词。",
    },
    {
        "label": "张学友系 · 温暖深情力量抒情",
        "region": "香港",
        "style": "经典粤语情歌",
        "singer": "张学友（男）",
        "songs": "《吻别》(1993)、《每天爱你多一些》(1991)、《只想一生跟你走》(1989)",
        "vocal": "默认人声：男声。张学友是温暖、厚实、穿透力强的抒情男高音，音色圆润饱满，中低音有磁性，强声时带明亮的金属光泽和真挚的哭腔色彩，情感直接而极具感染力。\n音域与声区：音域宽，低音深沉稳重；主歌以饱满胸声为主，渐入高音时用有力的胸混声推进到高处，保持真声般的重量；较少依赖假声，只在脆弱段落用轻柔头声或短暂假声作对比。\n颤音与转音：中短音稳定清晰，长音常先保持直音，随后展开宽而深的颤音；句尾可用下行滑音和轻微哭腔装饰，转音简洁，服从旋律。\n咬字与发音：粤语和国语都咬字清楚、嘴形打开充分；强情处会加重关键词的辅音，元音延展圆润，情绪激动时仍保持歌词易懂。\n气息：气息量大、支撑深厚，长句能持续推进；弱起时有温暖的轻气声，高潮句前深吸气，尾音可从强渐弱而不散。\n动态：动态幅度大，从低声回忆层层累积到副歌全力倾诉，第二次副歌和最后高潮再加一层强度，避免一开始就唱满。\n分段：主歌温柔克制，像在回忆共同生活；预副歌逐步加强气息与重量，表达越来越难压抑；副歌全情释放，高音饱满而略带哽咽；桥段先降到脆弱的轻声，再蓄力推向最后副歌，尾声以渐弱长音留下余情。",
        "arrangement": "1980年代末至1990年代香港抒情流行，约64–88 BPM；钢琴、大提琴、弦乐组、清音或轻度过载电吉他、电贝斯与架子鼓；主歌较稀疏，副歌加入完整鼓组、弦乐高潮与多层和声，间奏常用器乐重复主旋律。",
        "suno": "Late-1980s to 1990s Cantopop power ballad vocal style, warm rich powerful male tenor, deep supported chest voice, soaring emotional belting, clear articulation, wide expressive vibrato, restrained verses into passionate climax",
        "lyric_craft": "围绕承诺、分离、守候和不舍，用朴素真挚的语言直说心意；先写具体回忆和共同经历，再逐步说出无法挽回的事实；主歌叙事，预副歌累积矛盾，副歌重复核心承诺或告别句，并使用开口元音承接长高音；桥段写出最后的领悟或恳求，最后副歌可改动一两个词形成情感升华。注意粤语声调与旋律一致，不要照搬原歌词。",
    },
    {
        "label": "陈慧娴系 · 甜美纯净温柔粤语情歌",
        "region": "香港",
        "style": "经典粤语情歌",
        "singer": "陈慧娴（女）",
        "songs": "《千千阙歌》(1989)、《秋色》(1986)、《人生何处不相逢》(1989)",
        "vocal": "默认人声：女声。陈慧娴的音色甜美、纯净、柔和，带少女般清澈和亲切感，声音边缘光滑，几乎没有粗粝沙感，温柔中仍有明亮的光泽。\n音域与声区：以轻柔抒情的女中高音为主；中音用轻胸声和柔和混声，较高音区自然转入清亮头声，偶尔使用轻盈假声，整体衔接平滑，不追求厚重的强声。\n颤音与转音：起音干净，短音多为直音，长音末端带细致轻柔的颤音；装饰很少，偶用自然的滑音或倚音，旋律以清晰的一字一音为主。\n咬字与发音：粤语发音柔和、清晰、圆润，辅音轻，元音甜美；句尾语气常轻轻收住，像温顺而真诚地表达心意。\n气息：气息均匀、轻盈，歌曲开头和弱句带少量清透气声；换气安静，乐句连绵，声音始终有稳定支撑而不虚浮。\n动态：多在弱到中强之间，抒情高潮可自然增强到明亮饱满，但仍保持甜美和克制。\n分段：主歌轻柔纯真，像低声诉说初恋或思念；预副歌逐渐加入头声亮度，情绪变得恳切；副歌舒展甜美，用更完整的声音唱出深情；桥段收回轻声，略带不舍或感伤，最后副歌温柔回归并留下清澈长音。",
        "arrangement": "1980年代末香港温柔粤语情歌，约66–92 BPM；钢琴、清音电吉他或木吉他、柔和弦乐组、合成器铺底、圆润贝斯和轻柔架子鼓；前奏常由钢琴或吉他奏出旋律，副歌加入轻柔和声，混响干净透明。",
        "suno": "Late-1980s gentle Cantopop love ballad vocal style, sweet pure gentle feminine vocal, innocent youthful warmth, soft light mixed voice, clear airy head tones, delicate late vibrato, tender restrained delivery, transparent reverb",
        "lyric_craft": "写纯真爱恋、温柔告别和含蓄思念；用秋风、街灯、车站、信封、红茶和午后等柔和意象；语气真诚、少用激烈措辞，以委婉表达代替直接冲突；主歌描写相遇或日常，预副歌写欲言又止，副歌用简洁柔美、重复出现的心愿句，桥段表达祝福或放下；选字适合连绵歌唱，注意粤语声调。不要照搬原歌词。",
    },
    {
        "label": "林忆莲系 · 都会气声与灵魂力量",
        "region": "香港",
        "style": "经典粤语情歌",
        "singer": "林忆莲（女）",
        "songs": "《依然》(1993)、《至少还有你》(2000)、《感情的分贝》",
        "vocal": "默认人声：女声。林忆莲是成熟、精致的都市女声，低中音带柔滑的烟熏感和慵懒气息，中高音明亮而有张力；兼具R&B、都市流行和爵士色彩，柔弱与力量反差鲜明。\n音域与声区：音域宽广，低音用松弛胸声，中音转成轻薄气声与混声；高音可从柔美头声切换到强劲混声和有控制的高声释放，假声轻飘透明，真假声衔接丝滑。\n颤音与转音：擅长细腻滑音、蓝调式倚音和流畅转音；弱句多用轻直音，长音后段加入细致颤音，高潮时可扩展为更明显的颤动，即兴句尾做柔和的连续转音。\n咬字与发音：粤语和国语都流畅自然，部分字会随着律动拉长或连读；辅音柔和不夸张，元音随情绪改变明暗，节奏上可略微滞后，带爵士式松弛感。\n气息：标志性的是贴近麦克风的绵密气声，弱声中气比声更明显但仍有音高核心；随情绪增强逐步减少漏气，转为坚实、集中的声音，句尾可化成叹息。\n动态：从近乎耳语到强烈爆发，层次丰富；同一长音内也能由弱渐强再收回，营造细腻的心理变化。\n分段：主歌慵懒低语，像深夜独白；预副歌增加胸声比例和节奏张力，暴露不安；副歌打开音量与音域，唱出强烈而优雅的情感；桥段可用轻盈假声或爵士式自由乐句留白，再进入最后副歌的力量高潮，结尾回到温柔气声。",
        "arrangement": "1990年代香港都会流行，融合R&B、城市流行与爵士，约70–100 BPM；电钢琴、爵士钢琴、无品或电贝斯、清音电吉他、合成器铺底、柔和鼓机或架子鼓，可加萨克斯或弱音小号；使用丰富的七和弦与九和弦，副歌叠加细腻和声。",
        "suno": "1990s sophisticated urban Cantopop R&B and jazz-pop vocal style, mature airy breathy female vocal, silky slides and soulful runs, laid-back phrasing, seamless falsetto, intimate whispers rising to powerful emotive choruses",
        "lyric_craft": "写成都市成年人的复杂感情：暧昧、依赖、独立、分离后的清醒；意象可用深夜公寓、出租车、城市灯火、咖啡杯、雨夜和未接通的电话；主歌用细腻感官细节和略带停顿的口语，预副歌揭示内心矛盾，副歌用一句克制却有力量的结论，桥段转变视角或自我反问；留出空隙给转音和呼吸，使用流动的长短句。不要照搬原歌词。",
    },
    {
        "label": "邓丽君脉络 · 小调温婉抒情",
        "region": "台湾",
        "style": "台湾情感歌曲（含小调）",
        "singer": "邓丽君",
        "songs": "《月亮代表我的心》(1977)、《小城故事》(1979)、《何日君再来》(1978 翻唱，原 1937)",
        "vocal": "清甜温润、如丝绸般顺滑的抒情女中/高音；气息均匀几乎不闻换气声，尾音极细密柔和的微颤音，咬字圆润亲切，兼具传统小调柔美与现代情歌亲密感。",
        "arrangement": "1970s–80s 台湾经典温暖棚录制作，72–92 BPM，温柔、体贴、明净而不甜腻。",
        "suno": "1970s-80s classic Taiwanese emotional ballad vocal feel blending gentle Chinese xiaodiao with modern love song, crystalline silky warm female vocal with delicate fine vibrato, effortless smooth phrasing, warm vintage analog glow",
        "lyric_craft": "语言清浅如话却意境温婉，将小城风物、明月微风融入柔情叮咛，句式平易圆润、副歌亲切易记。",
    },
    {
        "label": "李宗盛制作体系 · 都会女声自白",
        "region": "台湾",
        "style": "都会叙事抒情（李宗盛流派）",
        "singer": "陈淑桦 / 林忆莲（国语时期）",
        "songs": "陈淑桦《梦醒时分》(1989)、《滚滚红尘》(1990)；林忆莲《至少还有你》(2000)",
        "vocal": "陈淑桦干脆清亮、略带理性微冷的都会女声，咬字利落、气声克制，悲伤中透出独立与清醒；林忆莲气声绵密细腻、转音丝滑、情感层层渗透。",
        "arrangement": "1989–1995 台北滚石黄金期都会制作，78–92 BPM，细腻直白、一针见血的都市自省。",
        "suno": "Late-1980s to 1990s Taipei urban Mandopop ballad vocal style, clear poised conversational female vocal with crisp phrasing and understated wistful warmth, candid late-night studio intimacy",
        "lyric_craft": "白话却锋利的都市情感剖析，像老友深夜谈心，善用反转句式点破执念，副歌一句金句直抵痛处又给人清醒力量。",
    },
    {
        "label": "李宗盛制作体系 · 深情清亮与清冽男声",
        "region": "台湾",
        "style": "都会叙事抒情（李宗盛流派）",
        "singer": "张信哲 / 齐秦（李宗盛制作/创作体系）",
        "songs": "张信哲《爱如潮水》(1993)、《别怕我伤心》(1994)；齐秦《大约在冬季》(1987)、《夜夜夜夜》(1996)",
        "vocal": "张信哲清亮澄澈的高音男声，细腻脆弱又极具情感穿透力，弱声如丝、高音深情爆发；齐秦清冽微凉、带孤傲民谣摇滚质感的抒情男高音，尾音悠长克制。",
        "arrangement": "1980s 末至 1990s 台湾经典抒情棚录质感，74–90 BPM，克制铺陈后于副歌倾泻深情。",
        "suno": "1990s Taiwanese Mandopop emotional ballad vocal feel, crystalline soaring tender male tenor with aching fragility or cool lonely lyrical high register, delicate breathy verses lifting into deeply passionate chorus, warm analog studio polish",
        "lyric_craft": "以深夜、季节、等待与克制守候为意象，前段娓娓道来、副歌借清澈高音把压抑的思念与深情推向高潮。",
    },
    {
        "label": "罗大佑脉络 · 人文反思与时代民歌",
        "region": "台湾",
        "style": "校园民歌",
        "singer": "罗大佑 / 侯德健 / 齐豫",
        "songs": "罗大佑《童年》(1982)、《光阴的故事》(1982)、《恋曲1990》(1988)；齐豫《橄榄树》(1979)",
        "vocal": "罗大佑略带沙哑、咬字冷峻有力的知识分子叙事男声；齐豫如天籁般清亮宽广、带古典美声色彩的女高音，空灵飘逸。",
        "arrangement": "1970s 末至 1980s 台湾校园民歌与人文摇滚制作，88–118 BPM，青春纯真与时代思辨交织。",
        "suno": "1970s-80s Taiwanese campus folk vocal style, earnest slightly gritty intellectual male storyteller vocal or ethereal soaring soprano, crisp literary phrasing, nostalgic warm analog studio feel",
        "lyric_craft": "诗意与时代感并重，善用童年记忆、光阴流转与远方意象，既平实亲切又藏着对成长与生命的深刻叩问。",
    },
    # t536u/t538u: additional detailed classic vocal analyses
    {
        "label": "台式小清新（童趣调皮民谣流行）",
        "region": "台湾",
        "style": "校园民歌",
        "singer": "赵咏华（女）",
        "songs": "《早餐》(1994)、《100个求婚的理由》、《最浪漫的事》(1994)、《宠物》(1998)",
        "vocal": "默认人声：女声。赵咏华的声音清甜清澈，带温暖的木质感和一点软糯的奶甜，是成人女声里保留的天真与俏皮，不宜唱成刻意的婴儿音。\n音域与声区：低音柔和亲切，中音区最自然、最甜；主歌多用轻胸声，上行经平稳混声，副歌高处转为明亮的头混声，只在句尾偶尔点一下轻盈假声，声区转换不露痕迹。\n颤音与转音：多为直音或晚到的细小颤音，长音末尾轻轻收住；以一字一音为主，装饰只用短小的上滑音、倚音和轻快的跳音，极少使用连续炫技转音。\n咬字与发音：国语清晰、说话感强，带亲切的台湾国语柔和感，卷舌不过重；口语语气词轻快带过，双唇音和齿音俏皮但不刺耳，句尾有时微微上扬，像在逗对方。\n气息：中等偏轻的气息支撑，近距离收音时可听见少量柔和气声；起音柔，换气短而安静，偶尔把带笑意的轻吸气留在两句之间。\n动态：整体在弱到中强之间，强弱靠语气和微笑感变化，不靠大音量；调皮处突然收短，温柔处把长音慢慢放出。\n分段：主歌像早晨自言自语或跟恋人撒娇，轻声叙述；预副歌语气渐亮、节奏更弹跳，流露期待；副歌打开笑容，声音清亮饱满但仍甜美；桥段收回到贴近耳边的轻声，可带一点害羞停顿，最后再甜甜地回到副歌。",
        "arrangement": "1990年代台湾清新民谣流行，约88–112 BPM；钢弦或尼龙木吉他指弹与轻扫弦为主，搭配钢琴、尤克里里、口琴或长笛、轻巧的琴钟、贝斯和刷子鼓或铃鼓；前奏简短，副歌加入轻柔女声和声，整体明亮、干净、留白多。",
        "suno": "1990s Taiwanese folk-pop vocal feel, clear sweet playful female vocal, light chest voice, gentle head tones, smiling articulation, airy soft onsets, subtle vibrato, charming childlike warmth, clean warm studio sound",
        "lyric_craft": "用日常小事表达爱意：早餐、咖啡、拖鞋、宠物、厨房、窗边阳光和闹钟；第一人称口语叙述，像在跟对方聊天；用叠词、语气词和轻微拟声词增加童趣；主歌排列具体动作，预副歌写小心思或假装生气，副歌用一句简单重复、朗朗上口的甜蜜告白，桥段给出一个可爱的小转折或害羞的真心话。保持自然韵律，不照搬原歌词。",
    },
    {
        "label": "华语节奏蓝调 / 新灵魂（陶喆系）",
        "region": "台湾",
        "style": "都会叙事抒情（李宗盛流派）",
        "singer": "陶喆（男）",
        "songs": "《爱很简单》(1999)、《普通朋友》(1997)、《找自己》(1999)、《流沙》(1997)",
        "vocal": "默认人声：男声。陶喆是偏抒情的男高音，音色柔滑、略带鼻腔和甜美的慵懒感，既有浅浅的颗粒感，也能显得干净集中；声音位置靠前，蓝调与灵魂味来自松弛的节奏处理。\n音域与声区：音域宽，低中音用放松的胸声，高音区多用收紧而集中的混声；真声、混声和头声过渡流畅，假声清亮柔美，常在副歌句尾、桥段和即兴应答中突然翻到高八度。\n颤音与转音：乐句常用滑音进入，直音之后接细密而克制的颤音；允许短促的蓝调倚音和多音连续转音，但转音多放在句尾或空隙，主旋律仍清楚可唱。\n咬字与发音：国语带慵懒、口语化的欧美式演唱处理，元音常拉长、圆唇或变形，部分 i 韵母会向圆唇的 ü 靠近；辅音偏软，连读和拖拍明显，句子可落在反拍或拍点之后。\n气息：以气息包裹声音，近距离弱声有明显柔气；进入强句时气声减少、核心变实，句间保留空间，可用轻叹或哼唱填补。\n动态：整体克制而有弹性，弱句几乎耳语，强句提高声带张力而不必嘶吼；通过提前、滞后和休止制造律动上的强弱对比。\n分段：主歌松弛低声，像深夜在城市里对恋人说话；预副歌加强胸声并缩短停顿，情绪逐渐靠近；副歌旋律更开阔，以温暖饱满的混声唱出钩子，叠多层和声；桥段可转到假声或更有力量的真声，形成自我对话，结尾用即兴转音和哼唱渐弱。",
        "arrangement": "1990年代末至2000年代初华语R&B、新灵魂、放克与蓝调，约72–104 BPM；爵士电钢琴、合成器、清音电吉他切分、弹性贝斯、鼓机与慵懒切分鼓点为主，可加萨克斯或弱音小号；常用七和弦、九和弦，多层人声和声，段落之间留空。",
        "suno": "Late-1990s to early-2000s Mandarin R&B neo-soul vocal style, smooth relaxed male tenor, airy rounded vowels, laid-back syncopation, bluesy slides, soulful runs, effortless falsetto, lush stacked vocal harmonies, intimate",
        "lyric_craft": "写成年都市恋爱中的暧昧、等待、释然和自我确认，场景可用深夜街道、出租车、地铁、手机未读消息和雨后窗景；用简单直白的口语短句，不把每小节填满，给切分、拖音和即兴留空；长短句交错，加入内部韵和句尾开口元音，便于转音；副歌用简短、可反复的核心句，桥段转为反问或顿悟，结尾加入无意义的哼唱衬词。不要照搬原歌词。",
    },
    {
        "label": "少男少女偶像（小虎队年代）",
        "region": "台湾",
        "style": "台湾情感歌曲（含小调）",
        "singer": "小虎队（苏有朋、陈志朋、吴奇隆；另参考同期少女偶像风格）",
        "songs": "小虎队《青苹果乐园》(1989)、《蝴蝶飞呀》(1991)、《星星的约会》(1992)",
        "vocal": "默认人声：男声组合（三名或以上年轻男声），副歌也可加入明亮少女偶像和声形成混合合唱；整体为青春、阳光、真诚的1980年代末至1990年代初偶像流行。\n音色：主唱音色清亮、干净、略带少年感的柔嫩与鼻腔明亮度；不同成员分别偏明亮高音、温暖中音和较厚的中低音，齐唱时统一圆润，少女和声清甜轻盈。\n音域与声区：以中音到中高音为主，多用自然胸声和轻混声；高音副歌用明亮混声向上推，偶尔由高音成员加入轻柔假声或头声，不宜过度厚重或沙哑。\n颤音与转音：以直音和一字一音为主，长音末尾使用整齐、幅度不大的颤音；装饰限于简单倚音和上滑音，齐唱时尤其保持旋律统一。\n咬字与发音：国语发音清楚、端正、带亲切的台湾口音柔和感；舞曲段落咬字有弹性、节奏整齐，告白段落放软；个别句可由不同成员轮流领唱。\n气息：气息清新、支撑稳定，轻声段落带少量自然气声；快歌换气短促一致，慢歌保持连绵，避免过重的喘息或嘶喊。\n动态：单人领唱较轻柔，双人交接逐层增加，副歌全员齐唱达到最明亮的强度；通过人数和声部变化形成动态，而非只提高音量。\n分段：主歌由成员轮流演唱，像分享校园生活和心事；预副歌两三人交接或叠加，期待逐渐升高；副歌全员齐唱并加简单和声，热情开朗；桥段由一人唱出较认真或感伤的句子，其他成员以哼唱回应；最后副歌全员回归，结尾可用齐唱短句或渐弱和声。",
        "arrangement": "1988–1993年台湾青春偶像舞曲与流行抒情，快歌约112–128 BPM，慢歌约72–88 BPM；电子鼓、合成器、电吉他、合成贝斯或电贝斯、钢琴和明亮铜管合成音色，搭配拍手声；慢歌可用钢琴与弦乐，副歌加入多层青春合唱。",
        "suno": "Late-1980s to early-1990s Taiwanese youth idol pop vocal style, bright sincere young male vocal group, alternating solo leads, crisp unified unison chorus, simple sweet harmonies, optional bright female backing vocals, nostalgic",
        "lyric_craft": "写校园友情、青春梦想、纯真暗恋、约定和毕业离别；意象可用操场、单车、海边、星星、青苹果、夏天和纪念册；语言简单、积极、朗朗上口，副歌用短句重复，适合多人齐唱；主歌可分配给不同成员轮唱，使用呼应句和简短衬词；桥段可从欢快转向一段真诚的约定。保持健康青春感，不要照搬原歌词。",
    },
    {
        "label": "昭和偶像叙事 · 含蓄深沉女中音",
        "region": "日本",
        "style": "昭和歌谣",
        "singer": "山口百惠 / 中森明菜",
        "songs": "山口百惠《秋桜》(1977)、《さよならの向う側》(1980)；中森明菜《DESIRE》(1986)、《難破船》(1987)",
        "vocal": "山口百惠超龄沉稳的低沉女中音，音色厚实克制、几乎不刻意炫技，淡淡诉说中极具命运感与尊严；中森明菜中低音忧郁浓烈、尾音带招牌细密急颤音与戏剧破碎感。",
        "arrangement": "1977–1987 昭和黄金期模拟大棚制作，72–116 BPM，含蓄哀愁、宿命感与华丽戏剧性。",
        "suno": "1970s-80s Showa Japanese kayokyoku vocal feel, poised deep low-register female alto with understated dignity or dramatic melancholic vibrato, nostalgic minor-key emotional weight, warm analog tape studio glow",
        "lyric_craft": "善以日常细物（秋樱、离别车站、旧日信笺）寄托深沉告别与隐忍情意，克制含蓄却在副歌骤然涌出宿命哀愁。",
    },
    {
        "label": "演歌殿堂 · 沧桑人生大歌",
        "region": "日本",
        "style": "昭和歌谣",
        "singer": "美空ひばり（美空云雀）",
        "songs": "《川の流れのように（川流不息）》(1989)、《悲しい酒》(1966)",
        "vocal": "极具辨识度的日本国民级女中低音，擅长演歌「小节（こぶし）」装饰滑音、宽厚圆润的颤音与宽广动态，从低语叹息到苍茫高歌一气呵成。",
        "arrangement": "昭和末期宏大演歌棚录质感，64–78 BPM，如长河般豁达、沧桑且抚慰人心。",
        "suno": "Classic Showa Japanese enka ballad vocal style, deeply expressive warm female contralto with traditional kobushi vocal turns, wide soulful vibrato, poignant life-reflection warmth, classic orchestral studio reverb",
        "lyric_craft": "以长河、远路、四季流转喻人生起伏，句式宽舒大气，历经沧桑后归于从容接纳与温柔宽慰。",
    },
    {
        "label": "安全地带/玉置浩二 · 性感气声摇滚抒情",
        "region": "日本",
        "style": "青年励志/日系摇滚",
        "singer": "玉置浩二（安全地带）",
        "songs": "《ワインレッドの心》(1983)、《恋の予感》(1984)、《じれったい》(1987)、《行かないで》(1989)",
        "vocal": "日本乐坛公认顶级声线：气声与实声无缝切换，低音磁性低喃如耳畔倾诉，副歌骤然转为极具张力的假声与嘶哑呐喊，柔情与狂野并存。",
        "arrangement": "1980s 日本都市摇滚抒情制作，76–112 BPM，夜色迷离、性感张力与深情爆发。",
        "suno": "1980s Japanese rock ballad vocal style, velvety breathy male baritone-tenor shifting effortlessly between whispery low intimacy, soaring falsetto, and raw passionate cries, nocturnal romantic tension, warm analog production",
        "lyric_craft": "善用夜色、微光、心跳与克制渴望营造张力，短句留白多，在副歌以极简核心句拉长尾音释放炽烈情感。",
    },
    {
        "label": "中岛美雪 · 厚重叙事与励志人生",
        "region": "日本",
        "style": "青年励志/日系摇滚",
        "singer": "中岛美雪",
        "songs": "《時代》(1975)、《糸》(1992)、《銀の龍の背に乗って》(2003)",
        "vocal": "浑厚有力、带粗粝颗粒感与戏剧穿透力的女中低音；胸腔共鸣极强，低音沉静如大地，高音直白震撼、毫无矫饰，极具抚慰与鼓舞力量。",
        "arrangement": "1970s–2000s 日系民谣摇滚与宏大叙事制作，74–96 BPM，在苦难中望见微光与尊严。",
        "suno": "Japanese narrative folk-rock ballad vocal feel, powerful grounded earthy female alto with strong chest resonance, raw unvarnished sincerity, soaring inspiring chorus climax, timeless warm studio depth",
        "lyric_craft": "以朴素宏大的比喻（时代轮转、纵横丝线、银龙展翅）写尽人间悲欢，语言直白却直击灵魂，给跌倒者重新站起的力量。",
    },
    {
        "label": "长渕刚 & X JAPAN · 硬派叛逆与史诗摇滚",
        "region": "日本",
        "style": "青年励志/日系摇滚",
        "singer": "长渕刚 / X JAPAN",
        "songs": "长渕刚《乾杯》(1980)、《とんぼ》(1988)；X JAPAN《Endless Rain》(1989)、《Forever Love》(1996)",
        "vocal": "长渕刚嘶哑咆哮、带着汗水与反叛呐喊的民谣摇滚男声；X JAPAN 主唱高亢清亮、极具撕裂感与悲壮美学的金属高音。",
        "arrangement": "1980s–90s 日本硬派民谣摇滚与交响摇滚制作，72–140 BPM，不屈反叛、悲壮深情与彻底释放。",
        "suno": "1980s-90s Japanese rebellious rock and symphonic power ballad vocal feel, gritty roaring folk-rock male vocal or soaring high-register emotional rock tenor, huge dramatic arena intensity",
        "lyric_craft": "不加修饰的热血宣言与悲壮抒怀，将不甘、孤独、坚持化作极具冲击力的重复呐喊句，适合层层引爆情绪。",
    },
    {
        "label": "80年代东京霓虹 · 轻快律动都市",
        "region": "日本",
        "style": "城市流行（City Pop）",
        "singer": "山下达郎 / 竹内玛莉亚",
        "songs": "山下达郎《Ride on Time》(1980)；竹内玛莉亚《Plastic Love》(1984)",
        "vocal": "山下达郎清亮爽朗、富节奏弹性与多重和声叠录的高男声；竹内玛莉亚清脆微凉、略带都市疏离感与俏皮律动的中音女声。",
        "arrangement": "1980–1986 东京泡沫时代精致模拟棚录，102–118 BPM，晴朗海风、都市霓虹与轻盈微醺。",
        "suno": "1980s Tokyo City Pop vocal feel, breezy bright male tenor with lush layered vocal harmonies or cool crisp urban female alto, glossy retro analog studio sheen, sunlit nocturnal neon groove",
        "lyric_craft": "轻快时髦的都市夜游画面，带着微醺、海风与若即若离的浪漫心情，句式利落有弹性、不沉重。",
    },
    # t536u/t538u: additional detailed classic vocal analyses
    {
        "label": "昭和少女偶像",
        "region": "日本",
        "style": "昭和歌谣",
        "singer": "松田圣子（女）",
        "songs": "《赤いスイートピー（红色香豌豆）》(1982)、《チェリーブラッサム（樱花）》(1981)、《青い珊瑚礁（蓝色珊瑚礁）》(1980)",
        "vocal": "默认人声：女声。松田圣子早期声音甜美、明亮、清澈，带柔和的圆润感和略微靠前的鼻腔共鸣；表现出80年代清纯、乖巧、礼貌的少女偶像形象，健康纯真。\n音域与声区：以轻盈的女中高音为主；中低音柔软，主歌用轻胸声，旋律上行时平滑进入明亮的混声和头声；高音清亮不尖锐，少量假声用于轻柔尾音。\n颤音与转音：大多一字一音，旋律线条清楚；长音使用规律、细致的颤音，句尾偶有可爱的小上滑音或轻微转音，避免复杂的R&B花腔。\n咬字与发音：日语发音清晰端正、元音圆润，辅音轻巧；即使唱中文也保持柔和礼貌的语气，句尾可带一点俏皮上扬或含蓄停顿，不咬字过重。\n气息：气息干净、均匀，弱声带少量清新气声；起音柔和，乐句之间换气轻快，保持声音甜美而不显沉重。\n动态：整体明朗适中，主歌轻柔，副歌自然明亮地增强，情感高潮保持克制，以真诚而非强烈爆发取胜。\n分段：主歌像害羞地讲述校园或日常小事，声音轻巧；预副歌略带期待与忐忑，音调逐渐升高；副歌真诚敞开，甜美明亮地唱出心意；桥段短暂转成温柔、略带感伤的轻声，最后副歌恢复明朗，以柔和长音结束。",
        "arrangement": "1980年代日本昭和偶像流行，约84–128 BPM；电钢琴或钢琴、清音电吉他、明亮合成器、贝斯、架子鼓或电子鼓、手掌拍和温暖弦乐组；慢歌约70–88 BPM，旋律朗朗上口，副歌加入甜美和声，制作干净、富有怀旧感。",
        "suno": "Early-1980s Showa Japanese idol pop vocal style, sweet innocent gentle high female vocal, polite clear diction, light rounded tone, delicate regular vibrato, shy tender verses, bright cheerful sincere chorus, nostalgic warm reverb",
        "lyric_craft": "用清纯、含蓄的语气写初恋、暗恋、友情和季节记忆；意象可用樱花、海风、放学路、自行车、书信、窗边的花和夏日祭；第一人称简短直白，常用疑问句和欲言又止的表达；主歌写一个小场景，预副歌表达鼓起勇气的犹豫，副歌用简单重复的心意句，桥段写一点淡淡离愁或成长；保持健康纯真，不写成人化或性感描写。不要照搬原歌词。",
    },
    {
        "label": "经典韩式演歌 · 二拍律动与折音哭腔",
        "region": "韩国",
        "style": "韩国演歌（Trot）",
        "singer": "赵容弼（早期） / 罗勋儿",
        "songs": "赵容弼《돌아와요 부산항에（回到釜山港）》(1976)；罗勋儿《무시로》(1988)",
        "vocal": "极具辨识度的「꺾기（折音）」装饰与浓烈颤音，嗓音厚实略带沙哑，中低音醇沉、高音直冲，悲喜交加、市井烟火与「恨（한）」情绪浓烈。",
        "arrangement": "1970s–80s 韩国经典演歌棚录质感，108–126 BPM 标志性轻快二拍律动，悲中带乐、直爽接地气。",
        "suno": "Classic Korean trot vocal style, expressive resonant Korean male vocal with signature kkeokgi pitch-bend ornaments, rich vibrato, heartfelt bittersweet joy, vintage retro studio punch",
        "lyric_craft": "直爽接地气、带有强烈生活感与思念执念，节奏感鲜明的短句配叹息式副歌，唱出苦乐参半的人间滋味。",
    },
    {
        "label": "光化门诗意抒情 · 深情男声",
        "region": "韩国",
        "style": "经典韩式抒情（80–90年代）",
        "singer": "李文世 / 申昇勋",
        "songs": "李文世《광화문 연가（光化门恋歌）》(1988)、《옛사랑》(1991)；申昇勋《I Believe》(2001)",
        "vocal": "李文世温暖醇厚、像老友娓娓道来的叙述型男中音；申昇勋清澈柔润、气声与真声过渡如丝、高音细腻缠绵的抒情男高音。",
        "arrangement": "1988–2001 首尔经典抒情棚录质感，66–78 BPM，秋日诗意、怀旧而温柔。",
        "suno": "Late 1980s-90s classic Korean ballad vocal style, warm storytelling male baritone or silky crystalline emotional tenor with gentle breathy phrasing, poignant autumn nostalgia, refined acoustic studio warmth",
        "lyric_craft": "以首尔秋叶、旧街灯、往事余温勾勒细腻回忆，语调如轻声书信，在副歌悄然推开深情思念。",
    },
    {
        "label": "现代韩流制作 · 流行舞曲与精致气声抒情",
        "region": "韩国",
        "style": "现代 K-Pop",
        "singer": "IU / BTS / BLACKPINK 脉络",
        "songs": "IU《Through the Night（밤편지）》(2017)；现代 K-Pop 团体流行抒情与舞曲脉络",
        "vocal": "细腻气声、极高精度的三段高音与干净假声转换，或利落说唱与洗脑副歌和声交替，混音贴耳通透。",
        "arrangement": "当代首尔高完成度现代流行制作，70–128 BPM，精致、青春、情绪层次清晰。",
        "suno": "Modern Korean pop and intimate K-ballad vocal feel, crisp airy close-mic vocal delivery with effortless falsetto lifts and polished layered harmonies, sleek contemporary Seoul studio clarity",
        "lyric_craft": "画面感精致细腻，或如深夜写给所爱之人的轻声晚安信，或以抓耳短句与节奏变化制造鲜明记忆点。",
    },
    {
        "label": "秘鲁非裔拉美民谣 · 温润低沉律动",
        "region": "中南美",
        "style": "拉美民谣/新歌运动",
        "singer": "Susana Baca（秘鲁）",
        "songs": "《María Landó》(1995)",
        "vocal": "低沉温润、带丝绒质感的 Afro-Peruvian 女中低音，声线沉着松弛，律动中透着优雅、温暖与淡淡忧伤。",
        "arrangement": "私密原声拉美民谣棚录质感，84–100 BPM，温暖私密且富泥土律动。",
        "suno": "Afro-Peruvian acoustic folk vocal feel, velvety warm low female alto with relaxed hypnotic phrasing, intimate earthy soulfulness, organic warm studio room ambience",
        "lyric_craft": "语言如泥土般温厚、富诗意与生活呼吸感，善用重复叠句与舒缓律动，在平静诉说中流露深沉尊严与悲悯。",
    },
    {
        "label": "里约 Bossa Nova · 耳语慵懒海风",
        "region": "中南美",
        "style": "巴西",
        "singer": "João Gilberto / Astrud Gilberto / Antônio Carlos Jobim",
        "songs": "《The Girl from Ipanema》(1964)、《Desafinado》(1959)、《Águas de Março》(1972)",
        "vocal": "几乎无颤音的轻柔耳语式唱腔（whisper-soft），贴近麦克风、松弛微滞拍，清凉、优雅而带着淡淡的「Saudade（温柔惆怅）」。",
        "arrangement": "1960s 里约温暖模拟原声棚录，110–130 BPM 轻盈切分，松弛阳光又略带微醺忧郁。",
        "suno": "1960s Rio Bossa Nova vocal feel, whisper-soft vibrato-free intimate male or female vocal with relaxed behind-the-beat phrasing, breezy sunlit saudade mood, warm vintage analog clarity",
        "lyric_craft": "以阳光、海滩、细雨与日常微光写轻松带一丝惆怅的心境，句子轻盈短巧、自然随拍摇曳。",
    },
    {
        "label": "布宜诺斯艾利斯经典与新探戈",
        "region": "中南美",
        "style": "阿根廷探戈",
        "singer": "Carlos Gardel / Astor Piazzolla（器乐大师）",
        "songs": "Carlos Gardel《Por una Cabeza》(1935)；Astor Piazzolla《Libertango》(1974)、《Oblivion》(1982)",
        "vocal": "深沉浪漫、带戏剧化顿挫与颤音的经典探戈男中音（或纯器乐张力），咬字果决、充满命运与渴望。",
        "arrangement": "布宜诺斯艾利斯经典与新探戈室内乐质感，108–126 BPM 锐利切分或慢板哀婉，炽热、忧郁、优雅而危险。",
        "suno": "Classic Buenos Aires tango vocal feel, passionate dramatic male baritone with sharp theatrical phrasing and expressive vibrato, smoky nostalgic nocturnal elegance, intimate vintage chamber depth",
        "lyric_craft": "炽烈而克制的宿命感，善用午夜街灯、舞步、执念与回望，句式有顿挫张力、爱恨分明。",
    },
    {
        "label": "古巴 Son & 热带 Salsa · 炙热群舞",
        "region": "中南美",
        "style": "拉丁/加勒比",
        "singer": "Buena Vista Social Club / Celia Cruz",
        "songs": "Buena Vista Social Club《Chan Chan》(1997)；Celia Cruz《La Vida Es Un Carnaval》(1998)",
        "vocal": "醇厚沧桑的古巴老派男声呼应合唱，或高亢洪亮、充满生命力与欢呼感的拉丁女声，热情洋溢。",
        "arrangement": "哈瓦那复古温暖现场棚录质感，95–118 BPM 摇摆律动或炽热舞曲，温暖怀旧与狂欢生命力。",
        "suno": "Classic Cuban Son and tropical salsa vocal feel, soulful seasoned male call-and-response chorus or powerhouse jubilant female vocal, sunny Havana vintage live-room warmth, infectious celebration",
        "lyric_craft": "热情豁达、充满生命欢呼感，善用呼应式叠句与明朗生活意象，把烦恼化作起舞与欢笑。",
    },
    {
        "label": "圣雷莫黄金 Canzone · 阳光浪漫",
        "region": "欧洲",
        "style": "意大利",
        "singer": "Domenico Modugno / Adriano Celentano / Mina",
        "songs": "Modugno《Volare》(1958)；Celentano《Azzurro》(1968)；Mina《Se telefonando》(1966)",
        "vocal": "奔放明朗、胸腔宽阔的意式男中音，或音域极宽、技巧华丽、戏剧感强烈的意式女名伶，情感直率炽热。",
        "arrangement": "1950s–60s 意大利圣雷莫复古大棚制作，90–126 BPM，地中海阳光、浪漫与洒脱。",
        "suno": "1950s-60s golden-era Italian Sanremo canzone vocal feel, buoyant open-chested Italian baritone or dramatic soaring Italian diva soprano, joyful Mediterranean warmth, lush vintage analog reverb",
        "lyric_craft": "热情直率的地中海浪漫，善用蓝天、飞翔、夏日广场与炽烈告白，副歌敞亮舒展、一听即记。",
    },
    {
        "label": "歌剧流行（Operatic Pop）· 史诗美声跨界",
        "region": "欧洲",
        "style": "意大利",
        "singer": "Lucio Dalla / Andrea Bocelli / Luciano Pavarotti",
        "songs": "Lucio Dalla《Caruso》(1986)；Andrea Bocelli《Con te partirò》(1995)",
        "vocal": "宽广辉煌的意式美声男高音（bel canto），低音温暖抒情、副歌高音如金色光柱般穿透苍穹，颤音圆润饱满、极具史诗与神圣感。",
        "arrangement": "1980s–90s 意大利跨界交响流行大制作，66–80 BPM，从私密深情推向宏伟壮阔的终极高潮。",
        "suno": "Italian operatic pop vocal feel, soaring golden bel-canto male tenor with tender intimate opening rising into breathtaking full-voiced operatic climax, rich resonant vibrato, grand concert-hall depth",
        "lyric_craft": "气势恢宏却根植深情，善用大海、星空、远航与永恒誓言，前段轻诉、副歌层层托举至震撼高潮。",
    },
    {
        "label": "现代意式流行抒情",
        "region": "欧洲",
        "style": "意大利",
        "singer": "Laura Pausini",
        "songs": "《La solitudine》(1993)",
        "vocal": "温暖厚实、略带沙哑磁性的意式流行女中音，吐字极具情绪张力，副歌爆发力强、深情真诚。",
        "arrangement": "1990s 意大利现代流行抒情大制作，74–88 BPM，青春伤感、炽热深情与高辨识度副歌。",
        "suno": "1990s modern Italian pop ballad vocal feel, warm slightly husky passionate female mezzo-soprano with heartfelt emotional belt in the chorus, sincere nostalgic European studio polish",
        "lyric_craft": "真挚直白的青春与深情告白，善用车站、空位、独自归途等具象细节引发共鸣，副歌痛快抒发。",
    },
    {
        "label": "诗意国风 · 空灵戏韵与山水意境",
        "region": "大陆",
        "style": "古风",
        "singer": "周深 / 霍尊 脉络（当代古风代表声线）",
        "songs": "当代国风影视抒情代表脉络（空灵假声与戏腔点缀）",
        "vocal": "清澈空灵、游走于假声男高音与柔美戏韵之间的通透声线，气声轻盈如烟雨，高音澄澈不刺耳。",
        "arrangement": "当代中国古风影视大制作质感，68–84 BPM，水墨留白、幽远唯美。",
        "suno": "Modern Chinese guofeng ballad vocal feel, ethereal crystalline countertenor-like vocal with delicate breathy phrasing and subtle classical opera grace notes, misty ink-wash poetic ambience",
        "lyric_craft": "水墨丹青般的古典意象，善用烟雨、孤舟、青衫、月色，句式空灵含蓄、留白幽远。",
    },
    {
        "label": "京韵戏歌 · 铿锵板腔与现代融合",
        "region": "大陆",
        "style": "戏腔·京剧",
        "singer": "传统老生/青衣跨界戏歌脉络",
        "songs": "京剧戏歌跨界代表脉络",
        "vocal": "字正腔圆、韵味醇厚的京剧青衣纤细高挑唱腔或老生苍劲挺拔唱腔，与现代流行主歌交替呼应，戏剧张力极强。",
        "arrangement": "传统戏曲韵味与当代流行摇滚跨界制作，82–108 BPM，古今碰撞、荡气回肠。",
        "suno": "Chinese Peking opera crossover pop vocal feel, stylized theatrical Peking opera singing alternating with modern melodic verses, crisp dramatic enunciation, bold expressive leaps, rich contemporary studio depth",
        "lyric_craft": "现代叙事主歌与戏文韵白副歌交错呼应，善用史诗典故与人生戏台比喻，铿锵有韵、荡气回肠。",
    },
    {
        "label": "经典爵士女声 · 烟熏低沉与丝绒摇摆",
        "region": "美国",
        "style": "美国爵士",
        "singer": "Ella Fitzgerald / Nina Simone / Frank Sinatra 脉络",
        "songs": "经典爵士标准曲（Jazz Standards）黄金期脉络",
        "vocal": "低沉烟熏丝绒女低音或从容优雅的爵士男中音，微滞拍松弛摇摆（laid-back swing），咬字自然如深夜闲谈。",
        "arrangement": "1950s–60s 经典爵士俱乐部模拟录音，72–116 BPM，慵懒、温暖、微醺而优雅。",
        "suno": "1950s-60s classic American jazz vocal feel, smoky velvety low female contralto or suave relaxed crooner baritone with laid-back swing phrasing, intimate late-night jazz club analog warmth",
        "lyric_craft": "从容机智、带微醺夜色与自我调侃的爵士叙事，句式松弛自然、留出摇摆与呼吸空间。",
    },
    {
        "label": "好莱坞交响史诗 · 宏大递进",
        "region": "电影/现代",
        "style": "电影史诗",
        "singer": "纯器乐 / 无词史诗合唱脉络",
        "songs": "现代史诗配乐代表脉络",
        "vocal": "无词人声吟唱或宏大史诗混声合唱（wordless epic choir），从寂静低吟推进至排山倒海的高潮。",
        "arrangement": "当代好莱坞宽银幕交响大制作，70–130 BPM，史诗壮阔、命运感与英雄气概。",
        "suno": "Modern Hollywood epic film score vocal feel, haunting wordless soprano solo rising into massive heroic mixed choir, wide widescreen cinematic acoustics, breathtaking dynamic buildup",
        "lyric_craft": "史诗感强、简短凝练如铭文或无词吟唱，适合宏大时空跨度、英雄抉择与命运转折。",
    },
)

CLASSIC_BY_LABEL: Dict[str, Dict[str, str]] = {c["label"]: c for c in CLASSIC_CATALOG}

_SUNO_BLOCKED_NAMES: Tuple[str, ...] = (
    "Teresa Teng", "Deng Lijun", "Jacky Cheung", "Leslie Cheung", "Hacken Lee",
    "Faye Wong", "Anita Mui", "Danny Chan", "Roman Tam", "Jenny Tseng", "Michael Kwan",
    "Wong Jim", "Joseph Koo", "Wong Ka Kui", "Beyond",
    "Jonathan Lee", "Sarah Chen", "Sandy Lam", "Jeff Chang", "Chyi Chin", "Emil Chau", "Wakin Chau",
    "Lo Ta-yu", "Luo Dayou", "Hou Dejian", "Chyi Yu", "Zhou Shen", "Huo Zun",
    "邓丽君", "张学友", "张国荣", "李克勤", "王菲", "梅艳芳", "陈百强", "罗文", "甄妮", "关正杰",
    "黄霑", "顾嘉煇", "黄家驹", "李宗盛", "陈淑桦", "林忆莲", "张信哲", "齐秦", "周华健",
    "罗大佑", "侯德健", "齐豫", "周深", "霍尊",
    "Momoe Yamaguchi", "Akina Nakamori", "Hibari Misora", "Koji Tamaki", "Anzen Chitai",
    "Miyuki Nakajima", "Tsuyoshi Nagabuchi", "X Japan", "Tatsuro Yamashita", "Mariya Takeuchi",
    "Hideaki Tokunaga", "Keisuke Kuwata", "Southern All Stars", "Daiji Man",
    "山口百惠", "中森明菜", "美空ひばり", "美空云雀", "玉置浩二", "安全地带",
    "中岛美雪", "长渕刚", "山下达郎", "竹内玛莉亚", "德永英明", "桑田佳祐", "大事MAN",
    "Cho Yong-pil", "Na Hoon-a", "Lee Moon-sae", "Shin Seung-hun", "BTS", "BLACKPINK",
    "赵容弼", "罗勋儿", "李文世", "申昇勋",
    "Susana Baca", "Mercedes Sosa", "Chavela Vargas",
    "Joao Gilberto", "João Gilberto", "Astrud Gilberto", "Antonio Carlos Jobim", "Antônio Carlos Jobim",
    "Carlos Gardel", "Astor Piazzolla", "Buena Vista Social Club", "Celia Cruz",
    "Domenico Modugno", "Adriano Celentano", "Lucio Dalla", "Andrea Bocelli", "Luciano Pavarotti", "Laura Pausini",
    "Ella Fitzgerald", "Nina Simone", "Frank Sinatra",
    "The Girl from Ipanema", "Plastic Love", "Endless Rain", "Forever Love",
    "Por una Cabeza", "Libertango", "Chan Chan", "La Vida Es Un Carnaval",
    "Con te partiro", "Con te partirò", "La solitudine", "Maria Lando", "María Landó",
    "Ride on Time", "Through the Night",
    "Cyndi Chaw",
    "Cyndi Chao",
    "Cyndi Zhao",
    "Zhao Yonghua",
    "赵咏华",
    "趙詠華",
    "David Tao",
    "Tao Zhe",
    "陶喆",
    "陶吉吉",
    "Seiko Matsuda",
    "Matsuda Seiko",
    "松田圣子",
    "松田聖子",
    "Priscilla Chan",
    "陈慧娴",
    "陳慧嫻",
    "张国荣",
    "張國榮",
    "張學友",
    "林憶蓮",
    "The Little Tigers",
    "Little Tigers",
    "小虎队",
    "小虎隊",
    "苏有朋",
    "陈志朋",
    "吴奇隆",
    "100个求婚的理由",
    "一百个求婚的理由",
    "最浪漫的事",
    "爱很简单",
    "愛很簡單",
    "普通朋友",
    "找自己",
    "Monica",
    "风继续吹",
    "風繼續吹",
    "沉默是金",
    "吻别",
    "吻別",
    "每天爱你多一些",
    "只想一生跟你走",
    "千千阙歌",
    "千千闋歌",
    "感情的分贝",
    "至少还有你",
    "赤いスイートピー",
    "红色香豌豆",
    "紅色香豌豆",
    "Red Sweet Pea",
    "チェリーブラッサム",
    "青い珊瑚礁",
    "蓝色珊瑚礁",
    "青苹果乐园",
    "青蘋果樂園",
    "蝴蝶飞呀",
    "蝴蝶飛呀",
    "星星的约会",
    "早餐",
    "《早餐》",
    "《宠物》",
    "《依然》",
    "《秋色》",
    "《人生何处不相逢》",
)


def strip_artist_names_from_style(text: str) -> str:
    """Remove any real artist or song names from a Suno Style string (Suno forbids them)."""
    out = str(text or "")
    for name in sorted(_SUNO_BLOCKED_NAMES, key=len, reverse=True):
        esc = re.escape(name)
        is_ascii = all(ord(c) < 128 for c in name)
        if is_ascii:
            pat = rf"(?i)(?:in the style of\s+|inspired by\s+|reminiscent of\s+|similar to\s+|like\s+)?(?:\b{esc}\b)"
        else:
            pat = rf"(?:模仿|类似)?{esc}"
        out = re.sub(pat, "", out)
    out = re.sub(r"\(\s*\)", "", out)
    out = re.sub(r"\s*,\s*,+", ", ", out)
    out = re.sub(r"(?:^[\s,;:\-]+|[\s,;:\-]+$)", "", out)
    out = re.sub(r"\s{2,}", " ", out).strip()
    return out


def classics_for_style(style: str) -> List[str]:
    """Return classic dropdown choices for style (always starting with 自动/无)."""
    st = normalize_style(style)
    return [CLASSIC_NONE] + [c["label"] for c in CLASSIC_CATALOG if c["style"] == st]


def normalize_classic(value: Any, style: Optional[str] = None) -> str:
    raw = str(value or "").strip()
    if not raw or raw == CLASSIC_NONE:
        return CLASSIC_NONE
    info = CLASSIC_BY_LABEL.get(raw)
    if not info:
        return CLASSIC_NONE
    if style:
        st = normalize_style(style)
        if info["style"] != st:
            return CLASSIC_NONE
    return raw


def classic_info(label: str) -> Optional[Dict[str, str]]:
    return CLASSIC_BY_LABEL.get(str(label or "").strip())


def layering_choices_for_style(style: str) -> List[str]:
    """Put 唐诗体 & 宋词体 first for 古风/中国风/中国传统 styles."""
    st = normalize_style(style)
    if st in _POETIC_CHINESE_STYLES:
        return ["唐诗体", "宋词体"] + [x for x in LAYERING_OPTIONS if x not in ("唐诗体", "宋词体")]
    return list(LAYERING_OPTIONS)


def layering_info(layering: str) -> Dict[str, str]:
    return LAYERING_CATALOG[normalize_layering(layering)]


def layering_auto_vocal(layering: str) -> str:
    return LAYERING_CATALOG[normalize_layering(layering)].get("auto_vocal", "")
AUX_OPTIONS: Tuple[str, ...] = ("弦乐组", "打击乐", "轻打击乐", "民族打击乐", "合成器铺底", "铜管组", "木管组", "管弦乐队", "无")
AUX_EN: Dict[str, str] = {
    "弦乐组": "string section",
    "打击乐": "percussion",
    "轻打击乐": "light percussion",
    "民族打击乐": "ethnic hand percussion",
    "合成器铺底": "synth pads",
    "铜管组": "brass section",
    "木管组": "woodwinds",
    "管弦乐队": "full orchestra",
    "无": "no auxiliary instruments",
}
EMOTION_OPTIONS_V2: Tuple[str, ...] = (
    "平静", "温馨", "欢快", "浪漫", "怀念", "悲伤", "孤独", "神秘", "紧张", "庄严", "宏大", "激昂",
    "悲伤→安慰", "平静→喜乐爆发", "平静→力量爆发", "宏大→平静", "舒缓→活泼",
    "紧张→释然", "怀念→温暖", "压抑→希望", "神秘→壮阔", "欢快→感伤",
)


# ---------------- t521u options, normalization, migration ----------------

SUNO_SCHEMA_VERSION = 2
LEGACY_REGION_OPTIONS = REGION_OPTIONS
LEGACY_EMOTION_OPTIONS = EMOTION_OPTIONS
LEGACY_RHYTHM_OPTIONS = RHYTHM_OPTIONS

# Old saved style key -> (area, style)
LEGACY_STYLE_MAP: Dict[str, Tuple[str, str]] = {
    "中国": ("大陆", "中国传统"),
    "大陆": ("大陆", "中国传统"),
    "港风": ("香港", "经典粤语情歌"),
    "武侠（山川）": ("香港", "武侠音乐"),
    "日本": ("日本", "日本传统/古风"),
    "昭和": ("日本", "昭和歌谣"),
    "日本现代": ("日本", "日本现代/动漫"),
    "韩国": ("韩国", "韩国传统"),
    "韩国现代": ("韩国", "现代 K-Pop"),
    "阿拉伯": ("亚洲", "阿拉伯"),
    "西洋古典": ("欧洲", "欧洲古典"),
    "通用现代": ("电影/现代", "通用现代"),
    "中国江南": ("大陆", "江南"),
    "江南": ("大陆", "江南"),
    "西藏": ("大陆", "西藏"),
    "新疆": ("大陆", "新疆（大漠）"),
    "蒙古": ("大陆", "蒙古（草原）"),
    "泰国": ("亚洲", "泰国"),
    "印度": ("亚洲", "印度"),
    "中东/波斯": ("亚洲", "波斯"),
    "波斯": ("亚洲", "波斯"),
    "意大利": ("欧洲", "意大利"),
    "西班牙": ("欧洲", "西班牙"),
    "爱尔兰/凯尔特": ("欧洲", "爱尔兰/凯尔特"),
    "美国": ("美国", "美国民谣（综合）"),
    "南美": ("中南美", "拉丁/加勒比"),
    "夏威夷": ("美国", "夏威夷"),
    "非洲": ("非洲", "非洲草原"),
    "电影史诗": ("电影/现代", "电影史诗"),
    "欧洲古典": ("欧洲", "欧洲古典"),
}
for _label, _key in list(_REGION_ALIASES.items()):
    if _key in LEGACY_STYLE_MAP:
        LEGACY_STYLE_MAP.setdefault(_label, LEGACY_STYLE_MAP[_key])

AREA_ALIASES = {
    "中国": "大陆",
    "中国大陆": "大陆",
    "日韩": "日本",
    "港风": "香港",
    "美洲": "中南美",
    "南美": "中南美",
    "海岛": "美国",
    "奥州": "澳洲",
    "现代": "电影/现代",
    "电影": "电影/现代",
}

DEFAULT_AREA = "大陆"
DEFAULT_STYLE = "中国传统"
DEFAULT_EMOTION_V2 = "平静→喜乐爆发"
DEFAULT_LAYERING = "故事叙事"


def normalize_area(value: Any, default: str = DEFAULT_AREA) -> str:
    raw = str(value or "").strip()
    if raw in STYLE_TREE:
        return raw
    if raw in AREA_ALIASES:
        return AREA_ALIASES[raw]
    if raw in STYLE_AREA:
        return STYLE_AREA[raw]
    if raw in LEGACY_STYLE_MAP:
        return LEGACY_STYLE_MAP[raw][0]
    return default


def styles_of_area(area: str) -> Tuple[str, ...]:
    return tuple(s[0] for s in STYLE_TREE[normalize_area(area)])


def migrate_area_style(saved_region: Any, saved_style: Any) -> Tuple[str, str]:
    """Migrate old saved (region, music_style) pairs into the 12-region / 64-style tree."""
    raw_st = str(saved_style or "").strip()
    raw_reg = str(saved_region or "").strip()
    if raw_st in LEGACY_STYLE_MAP:
        return LEGACY_STYLE_MAP[raw_st]
    if raw_st in STYLE_AREA:
        return STYLE_AREA[raw_st], raw_st
    if raw_reg in LEGACY_STYLE_MAP and not raw_st:
        return LEGACY_STYLE_MAP[raw_reg]
    area = normalize_area(raw_reg, DEFAULT_AREA)
    style = normalize_style(raw_st, area)
    return area, style


def normalize_style(value: Any, area: Optional[str] = None, default: Optional[str] = None) -> str:
    """Resolve a style name (or an old saved style key) and keep it inside area when given."""
    raw = str(value or "").strip()
    style = raw if raw in STYLE_AREA else None
    if style is None and raw in LEGACY_STYLE_MAP:
        style = LEGACY_STYLE_MAP[raw][1]
    if area:
        area_n = normalize_area(area)
        if style is None or STYLE_AREA[style] != area_n:
            if default in STYLE_AREA and STYLE_AREA.get(default) == area_n:
                style = default
            else:
                style = styles_of_area(area_n)[0]
        return style
    if style is None:
        style = default if default in STYLE_AREA else DEFAULT_STYLE
    return style


def normalize_emotion_v2(value: Any, default: str = DEFAULT_EMOTION_V2) -> str:
    raw = str(value or "").strip()
    if raw == "悲伤→平静/安慰":
        return "悲伤→安慰"
    return normalize_choice(raw, EMOTION_OPTIONS_V2, default)


def normalize_rhythm_v2(value: Any, default: Optional[str] = None) -> str:
    raw = str(value or "").strip()
    if raw in RHYTHM_CATALOG:
        return raw
    return default if default in RHYTHM_CATALOG else RHYTHM_OPTIONS_V2[0]


def normalize_layering(value: Any, default: str = DEFAULT_LAYERING) -> str:
    raw = str(value or "").strip()
    if raw in LAYERING_CATALOG:
        return raw
    if raw in LEGACY_LAYERING_MAP:
        return LEGACY_LAYERING_MAP[raw]
    return default if default in LAYERING_CATALOG else DEFAULT_LAYERING


_EMOTION_V2: Dict[str, Tuple[str, str, int, int, str, str, bool]] = {
    "平静": ("calm, intimate serenity", "warm, peaceful stillness", -4, -4, "slow", "简单心情", False),
    "温馨": ("warm, gentle tenderness", "cozy, heartfelt warmth", -4, -2, "slow", "关怀问候", False),
    "欢快": ("bright, cheerful warmth", "joyful, uplifting celebration", 6, 8, "fast", "简单心情", False),
    "浪漫": ("tender, romantic longing", "sweet, affectionate glow", -2, 0, "mid", "简单心情", False),
    "怀念": ("nostalgic, wistful reflection", "warm, bittersweet memory", -4, -2, "slow", "故事情感", False),
    "悲伤": ("melancholic, tender sorrow", "deeply poignant, aching reflection", -6, -4, "slow", "故事情感", False),
    "孤独": ("lonely, distant solitude", "quiet, introspective solitude", -6, -4, "slow", "故事情感", False),
    "神秘": ("mysterious, enigmatic atmosphere", "curious, shadowy intrigue", -4, -2, "slow", "故事叙事", False),
    "紧张": ("tense, uneasy suspense", "urgent, gripping tension", 2, 6, "fast", "故事叙事", False),
    "庄严": ("solemn, reverent dignity", "majestic, ceremonial gravity", -4, -2, "slow", "祷告/默想", False),
    "宏大": ("grand, expansive awe", "epic, majestic grandeur", 0, 2, "mid", "故事叙事", False),
    "激昂": ("passionate, rising fervor", "exhilarating, fiery intensity", 6, 8, "fast", "励志呐喊", False),
    "悲伤→安慰": ("lonely trial, aching sorrow", "gentle healing, warm comfort and peace", -6, 0, "slow", "关怀问候", True),
    "平静→喜乐爆发": ("tender, reflective calm", "radiant, celebratory joyful breakthrough", -2, 10, "fast", "平铺直叙→高潮", True),
    "平静→力量爆发": ("quiet, grounded storytelling", "powerful, triumphant emotional surge", -2, 8, "fast", "故事情感", True),
    "宏大→平静": ("sweeping, grand opening", "serene, intimate resolution", 0, -6, "slow", "渐弱余韵", True),
    "舒缓→活泼": ("intimate, delicate storytelling", "catchy, rising joyful energy", -4, 8, "mid", "故事叙事", True),
    "紧张→释然": ("tense, anxious unease", "relieved, liberated calm", 2, -2, "mid", "故事情感", True),
    "怀念→温暖": ("wistful, distant memory", "warm, comforting embrace", -4, 0, "slow", "故事叙事", True),
    "压抑→希望": ("heavy, oppressed darkness", "hopeful, uplifting light", -4, 6, "mid", "故事情感", True),
    "神秘→壮阔": ("mysterious, veiled beginning", "vast, awe-inspiring grandeur", -2, 4, "mid", "故事叙事", True),
    "欢快→感伤": ("bright, carefree joy", "tender, bittersweet sentiment", 6, -4, "mid", "渐弱余韵", True),
}

_LAYERING_EN: Dict[str, Tuple[str, str]] = {
    k: (v["en_front"], v["en_back"]) for k, v in LAYERING_CATALOG.items()
}

_TEMPO_ORDER = {"slow": 0, "mid": 1, "fast": 2}


def style_rhythms(style: str) -> Tuple[str, ...]:
    return _STYLE_INFO[normalize_style(style)]["rhythms"]


def rhythm_choices_for_style(style: str) -> List[str]:
    """Suggested rhythms of the style first, then every other rhythm (cross-style choice allowed)."""
    sug = list(style_rhythms(style))
    return sug + [r for r in RHYTHM_OPTIONS_V2 if r not in sug]


def auto_rhythm_for(style: str, emotion: str) -> str:
    style = normalize_style(style)
    emo = normalize_emotion_v2(emotion)
    energy = _EMOTION_V2[emo][4]
    sug = list(style_rhythms(style))
    ranked = sorted(sug, key=lambda r: (_TEMPO_ORDER[RHYTHM_CATALOG[r][1]], sug.index(r)))
    if energy == "slow":
        return ranked[0]
    if energy == "fast":
        return ranked[-1]
    return ranked[len(ranked) // 2]


def auto_layering_for(emotion: str) -> str:
    return _EMOTION_V2[normalize_emotion_v2(emotion)][5]


def style_instruments(style: str) -> Tuple[str, str]:
    primary, secondary = style_default_instruments(style)
    return join_instruments(primary), join_instruments(secondary)


_INSTRUMENT_EN: Dict[str, str] = {}
for _s in STYLE_OPTIONS:
    _zh = [x.strip() for x in _STYLE_INFO[_s]["main_zh"].split("、")]
    _en = [x.strip() for x in _STYLE_INFO[_s]["main_en"].split(",")]
    if len(_zh) == len(_en):
        for _z, _e in zip(_zh, _en):
            _INSTRUMENT_EN.setdefault(_z, _e)


def instruments_to_english(text: str) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    return instruments_english_list(raw)


def _bpm_range(lo: int, hi: int, delta: int) -> str:
    a = max(44, min(180, lo + delta))
    b = max(a + 6, min(186, hi + delta))
    return f"{a}-{b}"


def compute_auto_arrangement_v2(
    style: str,
    emotion: str,
    rhythm: str,
    layering: str,
    main_instruments: str = "",
    aux: str = "",
    vocal: str = "自动",
    front_detail: str = "",
    back_detail: str = "",
) -> Dict[str, str]:
    """Compute front/back arrangement for any (style, emotion, rhythm, layering) combination."""
    st = normalize_style(style)
    info = _STYLE_INFO[st]
    emo = normalize_emotion_v2(emotion)
    ep = _EMOTION_V2[emo]
    rhy = normalize_rhythm_v2(rhythm, auto_rhythm_for(st, emo))
    lay = normalize_layering(layering, auto_layering_for(emo))
    d_main, d_aux = style_instruments(st)
    main = str(main_instruments or "").strip() or d_main
    aux_name = str(aux).strip() if aux is not None else d_aux
    _rdesc, _tempo, lo, hi = RHYTHM_CATALOG[rhy]
    d_front = str(front_detail or "").strip() or auto_detail_rhythm(rhy, lay, "front", st)
    d_back = str(back_detail or "").strip() or auto_detail_rhythm(rhy, lay, "back", st)

    front_main = split_instrument_text(main)
    back_main = list(front_main)
    support = split_instrument_text(aux_name)
    _building = ("故事情感", "故事叙事", "引导反思·对唱", "励志呐喊", "祷告/默想")
    _steady_or_fade = ("简单心情", "关怀问候", "渐弱余韵", "唐诗体", "宋词体")
    if lay in _building and len(front_main) > 2:
        front_main = front_main[:max(2, (len(front_main) + 1) // 2)]
    front_aux = [x for x in support if x not in front_main] if lay in _steady_or_fade else []
    back_aux = [x for x in support if x not in back_main] if lay != "渐弱余韵" else []
    front_inst = join_instruments(front_main)
    back_inst = join_instruments(back_main)

    if ep[6]:
        front_bpm = _bpm_range(lo, hi, ep[2] - 4)
        back_bpm = _bpm_range(lo, hi, ep[3] + 4)
    else:
        front_bpm = _bpm_range(lo, hi, ep[2])
        back_bpm = _bpm_range(lo, hi, ep[3])

    arr = {
        "front_melody": f"{info['melody']} ({ep[0]})",
        "front_bpm": front_bpm,
        "front_rhythm": d_front,
        "front_instruments": front_inst,
        "front_aux": join_instruments(front_aux),
        "back_melody": f"{info['melody']} ({ep[1]})",
        "back_bpm": back_bpm,
        "back_rhythm": d_back,
        "back_instruments": back_inst,
        "back_aux": join_instruments(back_aux),
    }
    arr["summary_zh"] = f"{info['area']} / {st} · {emo} · {rhy} · {lay}\n" + format_arrangement_summary(arr)
    return arr


def _migrate_legacy_rhythm(old_rhythm: str, old_emotion: str, style: str, emotion: str) -> Tuple[str, str, str]:
    """Return (emotion, rhythm, layering) for an old saved (emotion, 旋律/节奏) pair."""
    sug = list(style_rhythms(style))
    ranked = sorted(sug, key=lambda r: (_TEMPO_ORDER[RHYTHM_CATALOG[r][1]], sug.index(r)))
    slow, fast = ranked[0], ranked[-1]
    mid = ranked[len(ranked) // 2]
    emo = emotion
    single = old_emotion in ("悲伤", "平静", "欢快")
    if old_rhythm == "舒缓":
        return emo, slow, "简单心情"
    if old_rhythm == "活泼":
        return emo, (mid if _EMOTION_V2[emo][4] == "slow" else auto_rhythm_for(style, emo)), "简单心情"
    if old_rhythm == "舞曲":
        return emo, fast, "平铺直叙→高潮"
    if old_rhythm == "舒缓→活泼":
        return ("舒缓→活泼" if single else emo), mid, "故事叙事"
    if old_rhythm == "宏大→平静":
        return ("宏大→平静" if single else emo), slow, "渐弱余韵"
    if old_rhythm == "宏大→有动感":
        return ("平静→力量爆发" if single else emo), fast, "故事情感"
    return emo, auto_rhythm_for(style, emo), auto_layering_for(emo)



# ---------------- t525u: tagged instrument table ----------------
# (zh, en, role, tags)  role: primary / secondary / both
# tags: style names, area names, era tags (古代/近代/昭和/现代), or 通用.
# Tags are a preference for ordering, never a hard filter.

_CN_ALL = ("中国传统", "江南", "西北", "云南少数民族", "东北", "湖南小调", "洞庭湖（湖泊）",
           "武侠音乐", "古风", "中国风", "戏腔·黄梅戏", "戏腔·京剧")
_CN_CLASSIC = ("中国传统", "江南", "洞庭湖（湖泊）", "武侠音乐", "古风", "古代")
_CN_FOLK = ("中国传统", "西北", "东北", "湖南小调", "云南少数民族")

INSTRUMENT_TABLE: Tuple[Tuple[str, str, str, Tuple[str, ...]], ...] = (
    # ---- Chinese ----
    ("古筝", "guzheng", "primary", _CN_CLASSIC + ("中国风", "湖南小调")),
    ("古琴", "guqin", "primary", ("古风", "武侠音乐", "洞庭湖（湖泊）", "中国传统", "古代")),
    ("琵琶", "pipa", "primary", _CN_CLASSIC + ("湖南小调", "中国风", "戏腔·京剧", "戏腔·黄梅戏")),
    ("扬琴", "yangqin", "primary", ("江南", "中国传统", "湖南小调", "东北")),
    ("阮", "ruan lute", "primary", _CN_CLASSIC),
    ("中阮", "zhongruan", "primary", ("古风", "中国风", "中国传统")),
    ("柳琴", "liuqin", "primary", ("中国传统", "中国风", "东北")),
    ("三弦", "sanxian", "primary", ("西北", "东北", "中国传统", "戏腔·京剧")),
    ("月琴", "yueqin", "primary", ("戏腔·京剧", "云南少数民族", "中国传统")),
    ("箜篌", "konghou harp", "primary", ("古风", "中国风", "古代")),
    ("二胡", "erhu", "primary", ("中国传统", "江南", "东北", "湖南小调", "古风", "中国风", "戏腔·京剧", "戏腔·黄梅戏", "武侠音乐")),
    ("高胡", "gaohu", "primary", ("戏腔·黄梅戏", "江南", "中国风")),
    ("京胡", "jinghu", "primary", ("戏腔·京剧",)),
    ("京二胡", "jing erhu", "primary", ("戏腔·京剧",)),
    ("板胡", "banhu fiddle", "primary", ("西北", "东北", "中国传统")),
    ("中胡", "zhonghu", "secondary", _CN_CLASSIC + ("中国风",)),
    ("竹笛", "dizi bamboo flute", "primary", _CN_ALL),
    ("梆笛", "bangdi flute", "primary", ("西北", "东北", "中国传统")),
    ("曲笛", "qudi flute", "primary", ("江南", "古风", "戏腔·黄梅戏")),
    ("箫", "xiao flute", "primary", ("江南", "古风", "洞庭湖（湖泊）", "武侠音乐", "中国传统")),
    ("洞箫", "dongxiao flute", "primary", ("洞庭湖（湖泊）", "古风", "江南")),
    ("唢呐", "suona", "primary", ("西北", "东北", "中国传统", "节日气氛")),
    ("笙", "sheng mouth organ", "both", _CN_CLASSIC + ("中国风",)),
    ("葫芦丝", "hulusi", "primary", ("云南少数民族",)),
    ("巴乌", "bawu", "primary", ("云南少数民族",)),
    ("芦笙", "lusheng", "primary", ("云南少数民族",)),
    ("马头琴", "morin khuur", "primary", ("蒙古（草原）",)),
    ("蒙古笛", "Mongolian limbe flute", "primary", ("蒙古（草原）",)),
    ("托布秀尔", "tovshuur", "primary", ("蒙古（草原）",)),
    ("都塔尔", "dutar", "primary", ("新疆（大漠）",)),
    ("热瓦普", "rawap", "primary", ("新疆（大漠）",)),
    ("艾捷克", "ghijak", "primary", ("新疆（大漠）",)),
    ("札木聂", "dranyen lute", "primary", ("西藏",)),
    ("藏笛", "Tibetan lingbu flute", "primary", ("西藏",)),
    ("埙", "xun clay ocarina", "primary", ("古风", "中国传统", "古代")),
    ("编钟", "bianzhong bells", "secondary", ("古风", "古代", "中国传统")),
    ("板鼓", "ban drum", "both", ("戏腔·京剧", "戏腔·黄梅戏", "中国传统")),
    ("堂鼓", "tanggu drum", "secondary", ("中国传统", "武侠音乐", "戏腔·京剧", "节日气氛")),
    ("大鼓", "large drum", "secondary", ("武侠音乐", "中国传统", "电影史诗")),
    ("锣", "Chinese gong", "secondary", ("戏腔·京剧", "东北", "中国传统", "节日气氛")),
    ("钹", "Chinese cymbals", "secondary", ("戏腔·京剧", "戏腔·黄梅戏", "东北")),
    ("木鱼", "wooden fish", "secondary", ("中国传统", "古风")),
    ("碰铃", "pengling bells", "secondary", _CN_CLASSIC),
    ("手鼓", "dap hand drum", "both", ("新疆（大漠）", "蒙古（草原）")),
    # ---- Japan / Korea ----
    ("日本筝", "koto", "primary", ("日本传统/古风", "古代")),
    ("尺八", "shakuhachi", "primary", ("日本传统/古风", "古代")),
    ("三味线", "shamisen", "primary", ("日本传统/古风",)),
    ("篠笛", "shinobue flute", "primary", ("日本传统/古风",)),
    ("太鼓", "taiko drums", "secondary", ("日本传统/古风", "日韩")),
    ("伽倻琴", "gayageum", "primary", ("韩国传统",)),
    ("大琴", "daegeum", "primary", ("韩国传统",)),
    ("奚琴", "haegeum", "primary", ("韩国传统",)),
    ("长鼓", "janggu drum", "secondary", ("韩国传统",)),
    # ---- Asia / Middle East ----
    ("兰纳木琴", "ranat ek xylophone", "primary", ("泰国",)),
    ("泰国竹笛", "khlui flute", "primary", ("泰国",)),
    ("泰国胡琴", "saw duang fiddle", "primary", ("泰国",)),
    ("西塔琴", "sitar", "primary", ("印度",)),
    ("萨罗德琴", "sarod", "primary", ("印度",)),
    ("塔布拉", "tabla", "both", ("印度",)),
    ("班苏里笛", "bansuri flute", "primary", ("印度",)),
    ("桑图尔", "santur", "primary", ("波斯", "印度")),
    ("甘美兰", "gamelan metallophones", "both", ("印尼/马来",)),
    ("马来竹笛", "suling flute", "primary", ("印尼/马来",)),
    ("乌德琴", "oud", "primary", ("阿拉伯", "波斯", "埃及")),
    ("卡农琴", "qanun", "primary", ("阿拉伯", "埃及")),
    ("奈伊笛", "ney flute", "primary", ("阿拉伯", "波斯", "埃及")),
    ("塔尔琴", "tar", "primary", ("波斯",)),
    ("卡曼恰", "kamancheh", "primary", ("波斯",)),
    ("杜姆贝克鼓", "darbuka", "secondary", ("阿拉伯", "埃及", "波斯")),
    ("里格手鼓", "riq tambourine", "secondary", ("埃及", "阿拉伯")),
    ("达夫鼓", "daf frame drum", "secondary", ("波斯", "阿拉伯")),
    # ---- Europe ----
    ("巴扬手风琴", "bayan accordion", "primary", ("俄罗斯",)),
    ("巴拉莱卡", "balalaika", "primary", ("俄罗斯",)),
    ("曼陀林", "mandolin", "primary", ("意大利", "爱尔兰/凯尔特", "美国民谣（综合）")),
    ("尼龙弦吉他", "nylon-string guitar", "primary", ("意大利", "西班牙", "巴西", "拉丁/加勒比")),
    ("手风琴", "accordion", "primary", ("意大利", "东北", "法国", "节日气氛", "欧洲")),
    ("弗拉门戈吉他", "flamenco guitar", "primary", ("西班牙",)),
    ("响板", "castanets", "secondary", ("西班牙",)),
    ("箱鼓", "cajon", "secondary", ("西班牙", "拉丁/加勒比", "通用")),
    ("锡哨", "tin whistle", "primary", ("爱尔兰/凯尔特",)),
    ("爱尔兰哨笛", "Irish whistle", "primary", ("爱尔兰/凯尔特",)),
    ("凯尔特竖琴", "Celtic harp", "primary", ("爱尔兰/凯尔特",)),
    ("风笛", "bagpipes", "primary", ("爱尔兰/凯尔特",)),
    ("宝思兰鼓", "bodhran", "secondary", ("爱尔兰/凯尔特",)),
    ("羽管键琴", "harpsichord", "primary", ("欧洲古典", "古代")),
    ("管风琴", "pipe organ", "primary", ("欧洲古典",)),
    # ---- Africa / Oceania / islands ----
    ("科拉琴", "kora", "primary", ("非洲草原",)),
    ("巴拉风", "balafon", "primary", ("非洲草原",)),
    ("卡林巴", "kalimba", "primary", ("非洲草原", "治愈/新世纪")),
    ("金贝鼓", "djembe", "both", ("非洲草原",)),
    ("迪吉里杜管", "didgeridoo", "primary", ("澳洲原住民",)),
    ("打击木棒", "clapsticks", "secondary", ("澳洲原住民",)),
    ("大溪地木鼓", "Tahitian toere drum", "secondary", ("太平洋岛屿",)),
    ("尤克里里", "ukulele", "primary", ("夏威夷", "太平洋岛屿", "Relax/休闲度假", "清新自然/小桥流水")),
    ("夏威夷电吉他", "Hawaiian steel guitar", "primary", ("夏威夷",)),
    ("松弦吉他", "slack-key guitar", "primary", ("夏威夷",)),
    # ---- Americas ----
    ("班卓琴", "banjo", "primary", ("美国民谣（综合）", "美国西部牛仔")),
    ("口琴", "harmonica", "primary", ("美国西部牛仔", "美国民谣（综合）", "布鲁斯")),
    ("多布罗吉他", "dobro resonator guitar", "primary", ("美国西部牛仔",)),
    ("低音提琴", "upright bass", "both", ("美国爵士", "拉丁/加勒比", "阿根廷探戈")),
    ("爵士鼓", "jazz drum kit", "secondary", ("美国爵士",)),
    ("小号", "trumpet", "both", ("拉丁/加勒比", "美国爵士", "经典粤语情歌", "港乐日流（日语翻唱）", "粤语励志/摇滚", "电影史诗")),
    ("康加鼓", "congas", "secondary", ("拉丁/加勒比",)),
    ("邦戈鼓", "bongos", "secondary", ("拉丁/加勒比",)),
    ("天巴鼓", "timbales", "secondary", ("拉丁/加勒比",)),
    ("牛铃", "cowbell", "secondary", ("拉丁/加勒比",)),
    ("卡瓦基尼", "cavaquinho", "primary", ("巴西",)),
    ("潘代罗铃鼓", "pandeiro", "secondary", ("巴西",)),
    ("班多钮手风琴", "bandoneon", "primary", ("阿根廷探戈",)),
    ("钢鼓", "steel drums", "primary", ("拉丁/加勒比", "夏威夷")),
    # ---- Universal / modern ----
    ("钢琴", "piano", "primary", ("通用", "日本现代/动漫", "青年励志/日系摇滚", "现代 K-Pop", "经典韩式抒情（80–90年代）", "韩国演歌（Trot）", "通用现代")),
    ("电钢琴", "electric piano", "primary", ("通用", "经典粤语情歌", "港乐日流（日语翻唱）", "粤语励志/摇滚", "昭和歌谣", "城市流行（City Pop）", "灵魂乐", "Relax/休闲度假")),
    ("古典吉他", "classical guitar", "primary", ("通用",)),
    ("木吉他", "acoustic guitar", "primary", ("通用",)),
    ("电吉他", "electric guitar", "primary", ("通用", "现代", "日本现代/动漫", "青年励志/日系摇滚")),
    ("清音电吉他", "clean electric guitar", "primary", ("经典粤语情歌", "港乐日流（日语翻唱）", "粤语励志/摇滚", "昭和歌谣", "城市流行（City Pop）", "通用")),
    ("失真电吉他", "distorted electric guitar", "primary", ("激烈律动", "日本现代/动漫", "青年励志/日系摇滚", "现代")),
    ("贝斯", "bass guitar", "both", ("通用", "经典粤语情歌", "港乐日流（日语翻唱）", "粤语励志/摇滚", "日本现代/动漫", "青年励志/日系摇滚")),
    ("合成贝斯", "synth bass", "both", ("电子/电音", "现代 K-Pop", "经典韩式抒情（80–90年代）", "韩国演歌（Trot）", "激烈律动", "现代")),
    ("小提琴", "violin", "primary", ("通用", "欧洲古典", "电影史诗")),
    ("中提琴", "viola", "both", ("通用", "欧洲古典")),
    ("大提琴", "cello", "primary", ("通用", "欧洲古典", "电影史诗")),
    ("竖琴", "harp", "primary", ("通用", "治愈/新世纪", "欧洲古典")),
    ("长笛", "flute", "primary", ("通用",)),
    ("单簧管", "clarinet", "primary", ("通用", "美国爵士")),
    ("双簧管", "oboe", "primary", ("通用", "欧洲古典")),
    ("大管", "bassoon", "both", ("通用", "欧洲古典")),
    ("萨克斯", "saxophone", "primary", ("通用", "经典粤语情歌", "港乐日流（日语翻唱）", "粤语励志/摇滚", "昭和歌谣", "城市流行（City Pop）", "美国爵士", "灵魂乐")),
    ("圆号", "French horn", "both", ("通用", "电影史诗", "欧洲古典")),
    ("法国号", "French horn", "both", ("通用", "风光/广阔自然", "电影史诗")),
    ("长号", "trombone", "both", ("通用", "美国爵士")),
    ("大号", "tuba", "secondary", ("通用",)),
    ("管弦乐队", "full orchestra", "secondary", ("通用", "电影史诗", "欧洲古典")),
    ("弦乐组", "string section", "secondary", ("通用",)),
    ("铜管组", "brass section", "secondary", ("通用",)),
    ("木管组", "woodwinds", "secondary", ("通用",)),
    ("合成器", "synthesizer", "primary", ("通用", "现代", "电子/电音", "日本现代/动漫", "青年励志/日系摇滚", "现代 K-Pop", "经典韩式抒情（80–90年代）", "韩国演歌（Trot）", "通用现代")),
    ("合成器铺底", "synth pads", "secondary", ("通用",)),
    ("合成主音", "synth lead", "primary", ("电子/电音", "现代")),
    ("琶音合成器", "arpeggiated synth", "primary", ("宇宙/科技感", "电子/电音")),
    ("深沉低音", "deep sub bass", "secondary", ("宇宙/科技感", "电子/电音")),
    ("电子鼓", "electronic drums", "secondary", ("电子/电音", "现代 K-Pop", "经典韩式抒情（80–90年代）", "韩国演歌（Trot）", "现代")),
    ("电子节奏", "electronic beat", "secondary", ("电子/电音", "宇宙/科技感", "现代")),
    ("架子鼓", "drum kit", "secondary", ("通用", "日本现代/动漫", "青年励志/日系摇滚", "通用现代", "激烈律动")),
    ("打击乐", "percussion", "secondary", ("通用",)),
    ("轻打击乐", "light percussion", "secondary", ("通用",)),
    ("民族打击乐", "ethnic hand percussion", "secondary", ("通用",)),
    ("定音鼓", "timpani", "secondary", ("通用", "电影史诗", "欧洲古典")),
    ("钟琴", "glockenspiel", "both", ("通用", "清新自然/小桥流水")),
    ("铃琴", "celesta", "both", ("通用", "节日气氛")),
    ("颤音琴", "vibraphone", "both", ("通用", "美国爵士")),
    ("马林巴", "marimba", "both", ("通用",)),
    ("木琴", "xylophone", "both", ("通用",)),
    ("管钟", "tubular bells", "secondary", ("通用", "电影史诗")),
    ("颂钵", "singing bowls", "secondary", ("西藏", "治愈/新世纪")),
    ("风铃", "wind chimes", "secondary", ("通用",)),
    ("八音盒", "music box", "primary", ("通用", "节日气氛")),
    ("手风琴式风琴", "harmonium", "both", ("印度",)),
    ("哈蒙德风琴", "Hammond organ", "primary", ("灵魂乐", "通用")),
    ("管弦钟琴", "orchestral bells", "secondary", ("通用",)),
    ("合唱铺底", "choir pads", "secondary", ("通用", "电影史诗")),
    ("口哨", "whistling", "both", ("通用", "美国西部牛仔")),
)

INSTRUMENT_BY_ZH: Dict[str, Dict[str, Any]] = {}
for _zh, _en, _role, _tags in INSTRUMENT_TABLE:
    INSTRUMENT_BY_ZH[_zh] = {"zh": _zh, "en": _en, "role": _role, "tags": tuple(_tags)}

_INSTRUMENT_LOOKUP: Dict[str, str] = {}
for _zh, _en, _role, _tags in INSTRUMENT_TABLE:
    _INSTRUMENT_LOOKUP.setdefault(_zh.lower(), _zh)
    _INSTRUMENT_LOOKUP.setdefault(_en.lower(), _zh)

_INSTRUMENT_ALIASES = {
    "马来甘美兰": "甘美兰", "马来小提琴": "小提琴", "马来竹笛": "马来竹笛",
    "吉他": "木吉他", "民谣吉他": "木吉他", "acoustic guitar": "木吉他",
    "鼓": "架子鼓", "drums": "架子鼓", "爵士鼓组": "爵士鼓",
    "弦乐": "弦乐组", "strings": "弦乐组", "string section": "弦乐组",
    "合成器垫": "合成器铺底", "synth pad": "合成器铺底", "pads": "合成器铺底",
    "竖琴": "竖琴", "harp": "竖琴",
    "二胡琴": "二胡", "笛子": "竹笛", "箫笛": "箫",
    "法国号": "法国号", "圆号": "圆号",
    "无": "", "none": "",
}
for _a, _t in _INSTRUMENT_ALIASES.items():
    if _t:
        _INSTRUMENT_LOOKUP.setdefault(_a.lower(), _t)


def lookup_instrument(name: Any) -> str:
    """Return the table's Chinese name for a known instrument, or ''."""
    raw = str(name or "").strip()
    if not raw:
        return ""
    return _INSTRUMENT_LOOKUP.get(raw.lower(), "")


def split_instrument_text(text: Any) -> List[str]:
    if isinstance(text, (list, tuple)):
        parts = [str(x).strip() for x in text]
    else:
        parts = [p.strip() for p in re.split(r"[、,，;；/|\n]+", str(text or ""))]
    return [p for p in parts if p]


def normalize_instrument_list(text: Any, limit: int = 4) -> List[str]:
    """Map names to table entries; keep unknown names as custom entries. Deduplicate, keep order."""
    out: List[str] = []
    for part in split_instrument_text(text):
        if part in ("无", "none", "None"):
            continue
        name = lookup_instrument(part) or part
        if name not in out:
            out.append(name)
        if limit and len(out) >= limit:
            break
    return out


def join_instruments(names: Iterable[str]) -> str:
    return "、".join(str(n).strip() for n in names if str(n).strip())


def instrument_english(name: str) -> str:
    info = INSTRUMENT_BY_ZH.get(name)
    if info:
        return info["en"]
    return _INSTRUMENT_EN.get(name, name)


def instruments_english_list(text: Any) -> str:
    return ", ".join(instrument_english(n) for n in split_instrument_text(text))


def _style_match_tags(style: str) -> Tuple[str, ...]:
    st = normalize_style(style)
    return (st, STYLE_AREA[st])


def instrument_matches_style(name: str, style: str) -> bool:
    info = INSTRUMENT_BY_ZH.get(name)
    if not info:
        return False
    tags = set(info["tags"])
    return bool(tags.intersection(_style_match_tags(style)))


def instrument_is_universal(name: str) -> bool:
    info = INSTRUMENT_BY_ZH.get(name)
    return bool(info and "通用" in info["tags"])


def instrument_choices(style: str, role: str) -> List[Tuple[str, List[str]]]:
    """Grouped picker entries: tag matches, then universal, then 其他. role: primary/secondary."""
    matched: List[str] = []
    universal: List[str] = []
    other: List[str] = []
    for zh, _en, r, _tags in INSTRUMENT_TABLE:
        if role == "primary" and r == "secondary":
            continue
        if role == "secondary" and r == "primary":
            continue
        if instrument_matches_style(zh, style):
            matched.append(zh)
        elif instrument_is_universal(zh):
            universal.append(zh)
        else:
            other.append(zh)
    groups = []
    if matched:
        groups.append(("适合当前风格", matched))
    if universal:
        groups.append(("通用", universal))
    if other:
        groups.append(("其他", other))
    return groups


def default_secondary_for_style(style: str) -> List[str]:
    aux = _STYLE_INFO[normalize_style(style)]["aux"]
    if aux == "无":
        return []
    name = lookup_instrument(aux) or aux
    return [name]


def style_default_instruments(style: str) -> Tuple[List[str], List[str]]:
    info = _STYLE_INFO[normalize_style(style)]
    primary = normalize_instrument_list(info["main_zh"], limit=4)
    return primary, default_secondary_for_style(style)




_SEGMENT_DESCRIPTORS = set("""
airy atmospheric bold booming bouncing breathful breathy bright cinematic crisp complex
dancing delicate dramatic driving dynamic emphatic energetic expressive fast fiery gentle heroic
intimate intricate lively lush lyrical massive meditative mellow melodic ornamental passionate
piercing playful polyrhythmic powerful pulsing punchy resonant rhythmic rippling sharp shimmering
soaring soft solemn solo soloistic soulful sparkling sparse spirited staccato steady strong subtle
sweeping swelling tender thunderous tight twangy virtuoso virtuosic vivacious walking warm
sustained muted emotive live orchestral fingerpicked strummed
""".split())


def _segment_instrument_name(part: str) -> str:
    raw = str(part or "").strip()
    if not raw:
        return ""
    hit = lookup_instrument(raw)
    if hit:
        return hit
    low = raw.lower()
    for zh, en in _INSTRUMENT_EN.items():
        if en.lower() == low:
            return lookup_instrument(zh) or zh
    extra = {
        "bass": "贝斯", "electric bass": "贝斯", "brass": "铜管组",
        "synth": "合成器", "pads": "合成器铺底", "dizi": "竹笛", "dizi flute": "竹笛",
        "bamboo dizi flute": "竹笛", "fiddle": "小提琴", "nylon guitar": "尼龙弦吉他",
        "guitar": "木吉他", "cymbals": "钹", "ney": "奈伊笛", "limbe": "蒙古笛",
        "lingbu flute": "藏笛", "khlui": "泰国竹笛", "saw duang": "泰国胡琴",
        "french horns": "圆号", "electric pianos": "电钢琴",
    }
    if extra.get(low):
        return extra[low]
    words = low.split()
    while len(words) > 1 and words[0] in _SEGMENT_DESCRIPTORS:
        words = words[1:]
        rest = " ".join(words)
        got = lookup_instrument(rest)
        if got:
            return got
        if extra.get(rest):
            return extra[rest]
    # Common English plurals, only when the singular is a table entry.
    base = " ".join(words)
    if base.endswith("s"):
        got = lookup_instrument(base[:-1])
        if got:
            return got
    if base != low:
        for zh, en in _INSTRUMENT_EN.items():
            if en.lower() == base:
                return lookup_instrument(zh) or zh
    return raw


def segment_instrument_list(text: Any) -> List[str]:
    """Convert saved segment text to table names without dropping unknown or excess items."""
    out: List[str] = []
    for part in split_instrument_text(text):
        if part.lower() in ("无", "none", "no auxiliary instruments"):
            continue
        name = _segment_instrument_name(part)
        if name and name not in out:
            out.append(name)
    return out


def instrument_display_zh(text: Any) -> str:
    return join_instruments(lookup_instrument(n) or n for n in split_instrument_text(text))


def segment_instruments_english(text: Any) -> str:
    out: List[str] = []
    for n in split_instrument_text(text):
        if n.lower() in ("无", "none"):
            continue
        known = lookup_instrument(n)
        en = instrument_english(known or n)
        if en not in out:
            out.append(en)
    return ", ".join(out)


def migrate_segment_instruments(text: Any, main_instruments: str = "", aux: str = "") -> Tuple[str, str]:
    """Split one legacy combined segment into (主要乐器, 烘托乐器)."""
    names = segment_instrument_list(text)
    top_main = set(normalize_instrument_list(main_instruments, limit=0))
    top_aux = set(normalize_instrument_list(aux, limit=0))
    primary: List[str] = []
    support: List[str] = []
    for n in names:
        info = INSTRUMENT_BY_ZH.get(n)
        if n in top_main:
            primary.append(n)
        elif n in top_aux:
            support.append(n)
        elif info and info["role"] == "secondary":
            support.append(n)
        else:
            primary.append(n)
    return join_instruments(primary), join_instruments(support)



# ---------------- t525u: 细致节奏 (per-segment detailed rhythm) ----------------
# zh label -> English prompt text
DETAIL_RHYTHM_CATALOG: Dict[str, str] = {
    "自由舒展": "free, unhurried rubato flow",
    "稀疏开场": "sparse opening with plenty of space",
    "轻柔铺陈": "gentle, spacious texture",
    "抒情慢板": "lyrical slow pulse",
    "平稳律动": "steady groove throughout",
    "轻快律动": "light, lively groove",
    "流动分解": "flowing arpeggiated pulse",
    "切分跳跃": "syncopated bounce",
    "进行曲步伐": "steady marching pulse",
    "驱动固定音型": "driving ostinato",
    "强烈律动": "strong driving groove",
    "舞曲推进": "dance-floor drive",
    "打击乐推进": "driving percussion pulse",
    "电子脉冲推进": "pulsing electronic beat",
    "克制留白": "restrained, spacious opening",
    "逐层加入": "gradually layering instruments",
    "渐强推进": "steadily building intensity",
    "副歌加强": "building stronger into the chorus",
    "后段扬起": "clear lift and intensification",
    "高潮爆发": "climactic surge",
    "中段饱满": "fuller, richer middle section",
    "渐弱收束": "gradually thinning and softening toward the ending",
    "安静收尾": "quiet, fading ending",
    "舒缓回落": "settling into a calm close",
}
DETAIL_RHYTHM_OPTIONS: Tuple[str, ...] = tuple(DETAIL_RHYTHM_CATALOG)
DETAIL_CUSTOM_PREFIX = "自定义："


def detail_rhythm_english(label: str) -> str:
    raw = str(label or "").strip()
    if raw in DETAIL_RHYTHM_CATALOG:
        return DETAIL_RHYTHM_CATALOG[raw]
    if raw.startswith(DETAIL_CUSTOM_PREFIX):
        return raw[len(DETAIL_CUSTOM_PREFIX):].strip()
    return raw


def auto_detail_rhythm(rhythm: str, layering: str, segment: str, style: str = "") -> str:
    """Default 细致节奏 for one segment from the top-level rhythm and layering."""
    rhy = rhythm if rhythm in RHYTHM_CATALOG else auto_rhythm_for(style or DEFAULT_STYLE, DEFAULT_EMOTION_V2)
    lay = normalize_layering(layering)
    tempo = RHYTHM_CATALOG[rhy][1]
    desc = RHYTHM_CATALOG[rhy][0].lower()
    front = segment == "front"
    if lay == "简单心情":
        if "rubato" in desc or "free" in desc or "drone" in desc or "ambient" in desc:
            return "自由舒展" if tempo == "slow" else "平稳律动"
        return {"slow": "抒情慢板", "mid": "平稳律动", "fast": "轻快律动"}[tempo]
    if lay == "故事叙事":
        if front:
            return "稀疏开场"
        return "逐层加入" if tempo != "fast" else "渐强推进"
    if lay == "平铺直叙→高潮":
        if front:
            return "轻柔铺陈" if tempo == "slow" else "平稳律动"
        if tempo == "fast" and any(w in desc for w in ("dance", "disco", "house", "rock")):
            return "舞曲推进"
        return "副歌加强"
    if lay == "故事情感":
        if front:
            return "克制留白"
        return "后段扬起" if tempo != "fast" else "高潮爆发"
    if lay == "关怀问候":
        if front:
            return "轻柔铺陈"
        return "抒情慢板" if tempo == "slow" else "舒缓回落"
    if lay == "引导反思·对唱":
        if front:
            return "克制留白"
        return "逐层加入"
    if lay == "励志呐喊":
        if front:
            return "平稳律动"
        return "高潮爆发"
    if lay == "祷告/默想":
        if front:
            return "轻柔铺陈"
        return "渐弱收束" if tempo == "slow" else "舒缓回落"
    if lay == "渐弱余韵":
        if front:
            return "中段饱满"
        return "渐弱收束" if tempo != "slow" else "舒缓回落"
    if lay == "唐诗体":
        if front:
            return "自由舒展"
        return "逐层加入"
    if lay == "宋词体":
        if front:
            return "自由舒展"
        return "渐弱收束"
    return "平稳律动"


def nearest_detail_rhythm(text: str, rhythm: str, layering: str, segment: str, style: str = "") -> str:
    """Map old free-text segment rhythm to a catalog label, or keep it as custom."""
    import difflib

    raw = str(text or "").strip()
    if not raw:
        return auto_detail_rhythm(rhythm, layering, segment, style)
    if raw in DETAIL_RHYTHM_CATALOG or raw.startswith(DETAIL_CUSTOM_PREFIX):
        return raw
    best, score = "", 0.0
    low = raw.lower()
    for zh, en in DETAIL_RHYTHM_CATALOG.items():
        sc = max(
            difflib.SequenceMatcher(None, low, en.lower()).ratio(),
            difflib.SequenceMatcher(None, raw, zh).ratio(),
        )
        if en.lower() in low or low in en.lower():
            sc = max(sc, 0.72)
        if sc > score:
            best, score = zh, sc
    if score >= 0.55:
        return best
    return DETAIL_CUSTOM_PREFIX + raw


def detail_rhythm_choices(current: str = "") -> List[str]:
    items = list(DETAIL_RHYTHM_OPTIONS)
    cur = str(current or "").strip()
    if cur and cur not in items:
        items.append(cur)
    return items


# ---------------- Story helpers & persistence ----------------


def story_id_of(video_detail: Optional[Dict[str, Any]]) -> str:
    if not isinstance(video_detail, dict):
        return ""
    for k in ("story_id", "id", "url", "title"):
        v = str(video_detail.get(k) or "").strip()
        if v:
            return v
    return ""


def story_title_of(video_detail: Optional[Dict[str, Any]]) -> str:
    if not isinstance(video_detail, dict):
        return ""
    prof = video_detail.get("project_profile")
    if isinstance(prof, dict):
        vt = str(prof.get("video_title") or "").strip()
        if vt:
            return vt
    return str(video_detail.get("title") or video_detail.get("video_title") or "").strip()


def default_language_for_story(video_detail: Optional[Dict[str, Any]]) -> str:
    if not isinstance(video_detail, dict):
        return "中文"
    raw = str(
        video_detail.get("speech_language")
        or video_detail.get("language")
        or ""
    ).strip().lower()
    if not raw:
        return "中文"
    if raw in ("en", "eng", "english", "英文", "英语"):
        return "English"
    if raw in ("yue", "hk", "cantonese", "粤语", "粵語"):
        return "粤语"
    if raw in ("ja", "jp", "japanese", "日文", "日语", "日本語"):
        return "日本語"
    if raw in ("ko", "kr", "korean", "韩文", "韩语", "한국어"):
        return "한국어"
    if raw in ("fr", "french", "法语", "français"):
        return "Français"
    if raw in ("es", "spanish", "西班牙语", "español"):
        return "Español"
    if raw in ("ar", "arabic", "阿拉伯语", "العربية"):
        return "العربية"
    return "中文"


def _condense_scenes(scenes: Any, max_chars: int = 1200) -> str:
    if not isinstance(scenes, list):
        return ""
    parts: List[str] = []
    total = 0
    for idx, sc in enumerate(scenes, 1):
        if not isinstance(sc, dict):
            continue
        bits = []
        for k in ("title", "heart_message", "story", "speaking", "voiceover", "caption", "visual"):
            v = str(sc.get(k) or "").strip()
            if v:
                bits.append(v)
                if len(bits) >= 2:
                    break
        if not bits:
            continue
        line = f"场{idx}：" + " / ".join(bits)
        if total + len(line) > max_chars:
            break
        parts.append(line)
        total += len(line) + 1
    return "\n".join(parts)


def extract_story_content(video_detail: Optional[Dict[str, Any]], analysis_draft: str = "") -> str:
    """Prefill editable content box from story: summary -> analysis -> scenes -> story/poem -> title."""
    if not isinstance(video_detail, dict):
        return (analysis_draft or "").strip()
    summary = str(video_detail.get("summary") or "").strip()
    if summary:
        return summary
    draft = str(analysis_draft or "").strip()
    if draft:
        return draft[:1500]
    analyzed = video_detail.get("analyzed_content")
    if isinstance(analyzed, str) and analyzed.strip():
        return analyzed.strip()[:1500]
    if isinstance(analyzed, dict):
        for v in analyzed.values():
            if isinstance(v, str) and v.strip():
                return v.strip()[:1500]
    scenes_txt = _condense_scenes(video_detail.get("scene_content"))
    if scenes_txt:
        return scenes_txt
    for k in ("story", "poem", "raw_content"):
        v = str(video_detail.get(k) or "").strip()
        if v:
            return v[:1500]
    return story_title_of(video_detail)


MANUAL_KEYS_V2: Tuple[str, ...] = ALL_ARRANGEMENT_FIELDS + (
    "main_instruments", "aux", "region", "music_style", "classic", "vocal", "rhythm", "layering",
)


def _is_v2_saved(saved: Dict[str, Any]) -> bool:
    try:
        return int(saved.get("schema") or 0) >= SUNO_SCHEMA_VERSION
    except (TypeError, ValueError):
        return False


def load_story_suno(
    video_detail: Optional[Dict[str, Any]],
    analysis_draft: str = "",
) -> Dict[str, Any]:
    """Load saved video_detail['suno_music'] or build clean story-level defaults.

    Old (pre-t521u / pre-t529u) saves are migrated in memory only; the stored data is rewritten
    in the new format the next time the user saves.
    """
    saved = video_detail.get(SUNO_STORAGE_KEY) if isinstance(video_detail, dict) else None
    saved = saved if isinstance(saved, dict) else {}
    vocal = normalize_choice(saved.get("vocal"), VOCAL_OPTIONS, "自动")
    language = str(saved.get("language") or "").strip() or default_language_for_story(video_detail)
    saved_arr = saved.get("arrangement") if isinstance(saved.get("arrangement"), dict) else {}

    if _is_v2_saved(saved):
        area, style = migrate_area_style(saved.get("region"), saved.get("music_style"))
        classic = normalize_classic(saved.get("classic"), style)
        emotion = normalize_emotion_v2(saved.get("emotion"))
        rhythm = normalize_rhythm_v2(saved.get("rhythm"), auto_rhythm_for(style, emotion))
        layering = normalize_layering(saved.get("layering"), auto_layering_for(emotion))
        d_main, d_aux = style_instruments(style)
        main = join_instruments(normalize_instrument_list(saved.get("main_instruments"), limit=4)) or d_main
        if "aux" in saved:
            aux = join_instruments(normalize_instrument_list(saved.get("aux"), limit=3))
        else:
            aux = d_aux
        manual_fields = [k for k in (saved.get("manual_fields") or []) if k in MANUAL_KEYS_V2]
        legacy_region = str(saved.get("legacy_region") or "").strip()
    else:
        legacy_region = str(saved.get("region") or "").strip()
        if saved:
            area, style = LEGACY_STYLE_MAP.get(normalize_region(legacy_region, "中国"), (DEFAULT_AREA, DEFAULT_STYLE))
            if legacy_region and legacy_region not in LEGACY_STYLE_MAP and normalize_region(legacy_region, "") == "":
                area, style = DEFAULT_AREA, DEFAULT_STYLE
        else:
            area, style = DEFAULT_AREA, DEFAULT_STYLE
        classic = CLASSIC_NONE
        old_emotion_raw = str(saved.get("emotion") or "").strip()
        old_emotion = normalize_choice(old_emotion_raw, LEGACY_EMOTION_OPTIONS, "平静→喜乐爆发")
        old_rhythm = normalize_choice(saved.get("rhythm"), LEGACY_RHYTHM_OPTIONS, "舒缓→活泼")
        emotion = normalize_emotion_v2(old_emotion)
        if saved:
            emotion, rhythm, layering = _migrate_legacy_rhythm(old_rhythm, old_emotion, style, emotion)
        else:
            rhythm, layering = auto_rhythm_for(style, emotion), auto_layering_for(emotion)
        main, aux = style_instruments(style)
        manual_fields = [k for k in (saved.get("manual_fields") or []) if k in ARRANGEMENT_FIELDS]
        legacy_region = normalize_region(legacy_region, "中国") if saved else ""

    front_detail = ""
    back_detail = ""
    if str(saved_arr.get("front_rhythm") or "").strip():
        front_detail = nearest_detail_rhythm(saved_arr.get("front_rhythm", ""), rhythm, layering, "front", style)
    if str(saved_arr.get("back_rhythm") or "").strip():
        back_detail = nearest_detail_rhythm(saved_arr.get("back_rhythm", ""), rhythm, layering, "back", style)
    auto_arr = compute_auto_arrangement_v2(
        style, emotion, rhythm, layering, main, aux, vocal,
        front_detail=front_detail, back_detail=back_detail,
    )
    arrangement = merge_manual_overrides(auto_arr, saved_arr, manual_fields)
    if front_detail:
        arrangement["front_rhythm"] = front_detail
    if back_detail:
        arrangement["back_rhythm"] = back_detail
    for seg in ("front", "back"):
        key, aux_key = seg + "_instruments", seg + "_aux"
        if aux_key not in saved_arr:
            if key in manual_fields:
                primary, support = migrate_segment_instruments(saved_arr.get(key, ""), main, aux)
                arrangement[key] = primary
                arrangement[aux_key] = support
                manual_fields.append(aux_key)
        for k in (key, aux_key):
            if k in manual_fields:
                arrangement[k] = join_instruments(segment_instrument_list(arrangement.get(k, "")))

    content = str(saved.get("content") or "").strip()
    if not content:
        content = extract_story_content(video_detail, analysis_draft=analysis_draft)

    return {
        "schema": SUNO_SCHEMA_VERSION,
        "content": content,
        "region": area,
        "music_style": style,
        "classic": classic,
        "emotion": emotion,
        "rhythm": rhythm,
        "layering": layering,
        "main_instruments": main,
        "aux": aux,
        "language": language,
        "vocal": vocal,
        "arrangement": {k: arrangement.get(k, "") for k in ALL_ARRANGEMENT_FIELDS},
        "manual_fields": manual_fields,
        "legacy_region": legacy_region,
        "recommend_reason": str(saved.get("recommend_reason") or "").strip(),
        "title": str(saved.get("title") or "").strip(),
        "style": str(saved.get("style") or "").strip(),
        "lyrics": str(saved.get("lyrics") or ""),
    }


def save_story_suno(video_detail: Dict[str, Any], state: Dict[str, Any]) -> Dict[str, Any]:
    """Store one SUNO set directly on video_detail['suno_music']. Never touches PROJECT_CONFIG."""
    area, style = migrate_area_style(state.get("region"), state.get("music_style"))
    classic = normalize_classic(state.get("classic"), style)
    emotion = normalize_emotion_v2(state.get("emotion"))
    d_main, d_aux = style_instruments(style)
    clean = {
        "schema": SUNO_SCHEMA_VERSION,
        "content": str(state.get("content") or "").strip(),
        "region": area,
        "music_style": style,
        "classic": classic,
        "emotion": emotion,
        "rhythm": normalize_rhythm_v2(state.get("rhythm"), auto_rhythm_for(style, emotion)),
        "layering": normalize_layering(state.get("layering"), auto_layering_for(emotion)),
        "main_instruments": join_instruments(normalize_instrument_list(state.get("main_instruments"), limit=4)) or d_main,
        "aux": join_instruments(normalize_instrument_list(state.get("aux"), limit=3)) if "aux" in state else d_aux,
        "language": str(state.get("language") or "中文").strip(),
        "vocal": normalize_choice(state.get("vocal"), VOCAL_OPTIONS, "自动"),
        "arrangement": {
            k: (
                join_instruments(segment_instrument_list((state.get("arrangement") or {}).get(k, "")))
                if k in ("front_instruments", "back_instruments", "front_aux", "back_aux")
                else str((state.get("arrangement") or {}).get(k) or "").strip()
            )
            for k in ALL_ARRANGEMENT_FIELDS
            if not (k in SEGMENT_AUX_FIELDS and k not in (state.get("arrangement") or {}))
        },
        "manual_fields": [k for k in (state.get("manual_fields") or []) if k in MANUAL_KEYS_V2],
        "legacy_region": str(state.get("legacy_region") or "").strip(),
        "recommend_reason": str(state.get("recommend_reason") or "").strip(),
        "title": str(state.get("title") or "").strip(),
        "style": str(state.get("style") or "").strip(),
        "lyrics": str(state.get("lyrics") or ""),
    }
    previous = video_detail.get(SUNO_STORAGE_KEY)
    previous_llm = _story_llm_migrated(previous) if isinstance(previous, dict) else None
    llm = _remembered_llm_key(state.get("llm")) or _remembered_llm_key(previous_llm)
    if llm:
        clean["llm"] = llm
    clean["llm_migration"] = SUNO_LLM_MIGRATION_VERSION
    prev_clips = previous.get("clips") if isinstance(previous, dict) else None
    clips = state.get("clips") if isinstance(state.get("clips"), list) else prev_clips
    if isinstance(clips, list) and clips:
        clean["clips"] = copy.deepcopy(clips)
    prev_audio = previous.get("audio_files") if isinstance(previous, dict) else None
    audio_files = state.get("audio_files") if isinstance(state.get("audio_files"), list) else prev_audio
    if isinstance(audio_files, list) and audio_files:
        clean["audio_files"] = [str(x).strip() for x in audio_files if str(x or "").strip()]
    video_detail[SUNO_STORAGE_KEY] = copy.deepcopy(clean)
    return clean


# ---------------- LLM preference ----------------


def _llm_migrated(version: Any) -> bool:
    try:
        return int(version or 0) >= SUNO_LLM_MIGRATION_VERSION
    except (TypeError, ValueError):
        return False


def _story_llm_migrated(saved: Dict[str, Any]) -> Any:
    value = saved.get("llm")
    if not _llm_migrated(saved.get("llm_migration")) and _remembered_llm_key(value) == "gemini":
        return "manual"
    return value


def migrate_preferred_llm() -> str:
    """One-time switch of the remembered SUNO model to the free manual window."""
    try:
        import config

        prefs = config.load_yt_tools_prefs() or {}
        if _llm_migrated(prefs.get(SUNO_LLM_MIGRATION_PREF_KEY)):
            return normalize_llm_key(prefs.get(SUNO_LLM_PREF_KEY))
        if not prefs:
            # Nothing remembered: the default is already manual. save_preferred_llm
            # records the version when the user later chooses a model.
            return "manual"
        config.save_yt_tools_prefs({
            SUNO_LLM_PREF_KEY: "manual",
            SUNO_LLM_MIGRATION_PREF_KEY: SUNO_LLM_MIGRATION_VERSION,
        })
        return "manual"
    except Exception:
        return load_preferred_llm()


def load_preferred_llm() -> str:
    try:
        import config

        prefs = config.load_yt_tools_prefs() or {}
        if prefs.get(SUNO_LLM_PREF_KEY) and not _llm_migrated(prefs.get(SUNO_LLM_MIGRATION_PREF_KEY)):
            return "manual"
        return normalize_llm_key(prefs.get(SUNO_LLM_PREF_KEY))
    except Exception:
        return DEFAULT_LLM


def load_story_llm(video_detail: Optional[Dict[str, Any]]) -> str:
    """Story choice first, then the remembered preference, then the free manual window."""
    saved = video_detail.get(SUNO_STORAGE_KEY) if isinstance(video_detail, dict) else None
    if isinstance(saved, dict):
        key = _remembered_llm_key(_story_llm_migrated(saved))
        if key:
            return key
    return load_preferred_llm()


def save_preferred_llm(provider: str) -> str:
    key = normalize_llm_key(provider)
    try:
        import config

        config.save_yt_tools_prefs({
            SUNO_LLM_PREF_KEY: key,
            SUNO_LLM_MIGRATION_PREF_KEY: SUNO_LLM_MIGRATION_VERSION,
        })
    except Exception:
        pass
    return key


# ---------------- Few-shot reference examples (from Psalm 23) ----------------

_FEW_SHOT_EXAMPLES = """
=== Reference Example 1 (中国 / 平静→喜乐爆发 / 宏大→有动感 / 男女对唱) ===
Title: 幽谷生花 (诗篇23篇 · 男女对唱)
Style (594 chars):
Mandarin male and female duet, poetic Chinese gufeng cinematic pop. Opens with a grand Western symphonic orchestra intro—deep cellos, solemn French horns, misty dark valley tension—then softens into intimate piano, delicate guzheng, and subtle erhu as a warm humble male vocal tells of midnight trial and a luminous female vocal answers like breaking dawn. Builds seamlessly into an upbeat, joyful, triumphant rhythm with driving drums, lively percussion, bright dizi flute, dancing guzheng, and soaring strings. Catchy, memorable harmonized duet chorus radiating victory, feast, and peaceful Eden-like joy.
Lyrics excerpt:
[Intro - Grand Cinematic Symphonic Orchestra, Deep Cellos, French Horns, Dark Misty Valley]

[Verse 1 - Soft Piano & Delicate Guzheng, Subtle Erhu, Intimate Storytelling]
[Male Vocal]
寒灯孤影夜未央，冷雨叩轩窗
独行幽谷迷烟雾，前路尽苍茫
[Female Vocal - Warm Strings Swell, Dawn Light Breaking]
忽闻清音穿云落，牧杖引晨光

[Chorus - Upbeat Joyful Drums, Bright Guzheng, Dizi & Orchestra, Catchy Uplifting Hook]
[Duet - Male & Female Harmony]
牵手步出死荫谷，长风卷云开
群暗退散无所惧，佳席临敌摆

=== Reference Example 2 (港风 / 悲伤→平静/安慰 / 舒缓→活泼 / 男女对唱) ===
Title: 风过见光 (诗篇23篇 · 港风都市Live对唱)
Style (593 chars):
1980s and 1990s Hong Kong urban pop ballad, classic golden-era Hong Kong style Mandarin male and female duet, organic live concert band feel with warm analog richness. Features soulful trumpet fills and solos, expressive solo violin with lush strings, vintage electric piano, clean chorus guitar, and warm melodic bass. Moderate mid-tempo live acoustic drums with a steady tasteful groove, never overpowering. Intimate urban storytelling moving from rainy midnight city pressure to sunlit warmth, tender uplift, and a nostalgic, memorable duet chorus. No traditional Chinese instruments.
Lyrics excerpt:
[Intro - Warm Live Concert Hall Feel, Soulful Muted Trumpet & Solo Violin, Vintage Electric Piano]

[Verse 1 - Intimate Male Vocal, Warm Electric Piano, Soft Violin, Subtle Live Drums]
夜雨，霓虹，未熄的窗
人潮散尽，背影微凉

[Pre-Chorus - Female Vocal Enters Softly, Warm Violin Swell & Gentle Trumpet Response]
风起，云涌
寒意，漫过胸口
""".strip()


# ---------------- Prompt builders ----------------


def _region_english_name(region: str) -> str:
    return _REGION_PROFILES[normalize_region(region)]["en_style"]



SCENE_CONTEXT_MAX_CHARS = 6000
_SCENE_FIELD_GROUPS = (
    ("标题", ("caption", "title")),
    ("内容", ("content", "visual", "story", "story_content", "description")),
    ("讲话", ("speaking", "speak_action", "voiceover")),
    ("动作", ("action", "actions")),
    ("情绪", ("mood", "emotion", "atmosphere")),
    ("地点", ("location", "setting", "place")),
)


def _scene_list(video_detail: Optional[Dict[str, Any]]) -> List[Any]:
    if not isinstance(video_detail, dict):
        return []
    scenes = video_detail.get("scene_content")
    if isinstance(scenes, str) and scenes.strip():
        try:
            scenes = json.loads(scenes)
        except Exception:
            return []
    if isinstance(scenes, dict):
        for key in ("scenes", "scene_content", "items"):
            if isinstance(scenes.get(key), list):
                scenes = scenes[key]
                break
    return scenes if isinstance(scenes, list) else []


def condense_scene_json(video_detail: Optional[Dict[str, Any]], max_chars: int = SCENE_CONTEXT_MAX_CHARS) -> str:
    """Condensed scene JSON for recommendation: key fields only, capped in size."""
    scenes = _scene_list(video_detail)
    rows: List[Dict[str, str]] = []
    for idx, sc in enumerate(scenes, 1):
        if not isinstance(sc, dict):
            continue
        row: Dict[str, str] = {"scene": str(idx)}
        for label, keys in _SCENE_FIELD_GROUPS:
            for key in keys:
                value = sc.get(key)
                if isinstance(value, (list, tuple)):
                    value = " ".join(str(x).strip() for x in value if str(x).strip())
                text = re.sub(r"\s+", " ", str(value or "")).strip()
                if text:
                    row[label] = text[:400]
                    break
        if len(row) > 1:
            rows.append(row)
    if not rows:
        return ""

    def dump(items: List[Dict[str, str]]) -> str:
        return json.dumps(items, ensure_ascii=False, separators=(",", ":"))

    text = dump(rows)
    if len(text) <= max_chars:
        return text
    # Shorten long fields first, then drop scenes from the end if still too long.
    for limit in (220, 120, 70, 40):
        trimmed = []
        for row in rows:
            trimmed.append({k: (v if k == "scene" or len(v) <= limit else v[:limit] + "…") for k, v in row.items()})
        text = dump(trimmed)
        if len(text) <= max_chars:
            return text
        rows = trimmed
    while len(rows) > 1 and len(dump(rows)) > max_chars:
        rows.pop()
    text = dump(rows)
    return text[:max_chars]



def instrument_table_prompt() -> str:
    bits = []
    for zh, _en, role, tags in INSTRUMENT_TABLE:
        tag_txt = "/".join(t for t in tags if t != "通用") or "通用"
        bits.append(f"{zh}[{role}:{tag_txt}]")
    return "; ".join(bits)


GLOBAL_LYRIC_RULES = (
    "Global lyric rules (MUST follow): "
    "Use plain, concise yet poetic language that goes straight to the heart; "
    "use emotionally coloured, concrete imagery and words — NEVER evaluative, clinical, or analytical statements; "
    "avoid flat, list-like recounting; "
    "be plain but NEVER wordy or rambling: every narrative beat must be told in one or two lines, then move on — "
    "no padding, no repeating the same idea in different words within verses; "
    "each line short and singable; the chorus should be a short, memorable hook and MAY repeat "
    "(repeat the chorus and its key lines so the song is easy to sing along)."
)


def _normalize_anchors(anchors: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """Normalize optional user-locked anchors for region / style / classic."""
    if not isinstance(anchors, dict):
        return {}
    out: Dict[str, str] = {}
    raw_reg = str(anchors.get("region") or "").strip()
    raw_st = str(anchors.get("style") or anchors.get("music_style") or "").strip()
    raw_cls = str(anchors.get("classic") or "").strip()
    if raw_reg:
        out["region"] = normalize_area(raw_reg)
    if raw_st:
        area_hint = out.get("region")
        st = normalize_style(raw_st, area_hint)
        out["style"] = st
        out["region"] = STYLE_AREA[st]
    if raw_cls and raw_cls != CLASSIC_NONE:
        st_hint = out.get("style")
        cls = normalize_classic(raw_cls, st_hint)
        if cls != CLASSIC_NONE:
            out["classic"] = cls
            ci = classic_info(cls)
            if ci:
                out["style"] = ci["style"]
                out["region"] = ci["region"]
    return out


def build_recommend_prompts(
    content_text: str,
    story_meta: Optional[Dict[str, Any]] = None,
    scene_context: str = "",
    *,
    anchors: Optional[Dict[str, Any]] = None,
) -> Tuple[str, str]:
    meta = story_meta or {}
    locked = _normalize_anchors(anchors)
    tree_lines = "".join(
        f"  {area}: " + "; ".join(
            f"{st} (rhythms: {', '.join(_STYLE_INFO[st]['rhythms'])}"
            + (
                f"; classics: {', '.join(c for c in classics_for_style(st) if c != CLASSIC_NONE)}"
                if len(classics_for_style(st)) > 1 else ""
            )
            + ")"
            for st in styles_of_area(area)
        ) + "\n"
        for area in AREA_OPTIONS
    )
    layering_lines = "; ".join(f"{k}（{v['desc_zh']}）" for k, v in LAYERING_CATALOG.items())
    anchor_rule = ""
    if locked:
        parts = []
        if "region" in locked:
            parts.append(f'region="{locked["region"]}"')
        if "style" in locked:
            parts.append(f'style="{locked["style"]}"')
        if "classic" in locked:
            parts.append(f'classic="{locked["classic"]}"')
        anchor_rule = (
            "- LOCKED USER ANCHORS (MUST keep these exact values UNCHANGED; choose every other field to fit them plus the story): "
            + ", ".join(parts) + "\n"
        )
    system_prompt = (
        "You are a music director helping pick Suno music settings for a story.\n"
        "You MUST return ONLY a valid JSON object with these exact keys:\n"
        '  {"region": "...", "style": "...", "classic": "...", "emotion": "...", "rhythm": "...", "layering": "...", '
        '"vocal": "...", "main_instruments": "...", "aux": "...", "front_detail": "...", "back_detail": "...", "reason": "..."}\n'
        "Rules:\n"
        + anchor_rule
        + "- region is the musical region and style is one style inside that region. Choose from this tree "
        "(return the Chinese names exactly):\n"
        + tree_lines
        + "Choose the most specific style matching the story's setting or desired musical character; "
        "choose 电影史诗 for grand cinematic scope and 通用现代 when no regional character is needed. "
        "If the user explicitly requests a style, follow that request.\n"
        f"- classic: either \"{CLASSIC_NONE}\" or one of the classics listed for the chosen style (only pick a specific classic if it strongly fits the story).\n"
        f"- emotion MUST be one of: {', '.join(EMOTION_OPTIONS_V2)}\n"
        "- rhythm: prefer one of the suggested rhythms listed for the chosen style; another rhythm from this list "
        f"is allowed only if it clearly fits the story: {', '.join(RHYTHM_OPTIONS_V2)}\n"
        f"- layering (层次与表达方式) MUST be one of: {layering_lines}. "
        "Pick the layering mode that best fits the story content (e.g. psychology/pathology/counseling -> 关怀问候 or 引导反思·对唱; "
        "ancient Chinese poetic -> 唐诗体 or 宋词体; rousing struggle -> 励志呐喊; simple carefree mood -> 简单心情).\n"
        f"- vocal MUST be one of: {', '.join(VOCAL_OPTIONS)} (if layering is 引导反思·对唱, prefer 男女对唱).\n"
        "- main_instruments: 2-4 primary instruments, Chinese names from the instrument table, separated by 、. "
        "Prefer names tagged for the chosen style; universal instruments are fine; avoid instruments of a conflicting style.\n"
        "- aux: 0-3 secondary/supporting instruments from the same table, Chinese names separated by 、 "
        "(broad categories such as 弦乐组, 打击乐, 电子节奏, 合成器铺底 are allowed).\n"
        f"- Instrument table (name: tags): {instrument_table_prompt()}\n"
        "- front_detail and back_detail: the detailed rhythm of the first and second half. "
        f"Choose each from: {', '.join(DETAIL_RHYTHM_OPTIONS)}. "
        "They should fit the chosen rhythm and layering.\n"
        "- reason: one short Chinese sentence explaining why.\n"
        "Output JSON only, no extra commentary."
    )
    meta_bits = []
    for k, label in (
        ("title", "标题"),
        ("topic_category", "主题"),
        ("setting_region", "故事地域"),
        ("setting_era", "时代"),
    ):
        v = str(meta.get(k) or "").strip()
        if v:
            meta_bits.append(f"{label}：{v}")
    header = ("\n".join(meta_bits) + "\n\n") if meta_bits else ""
    user_prompt = f"{header}想表达的内容：\n{str(content_text or '').strip()}"
    scenes = str(scene_context or "").strip()
    if scenes:
        user_prompt += f"\n\n场景内容（精简 JSON，供参考）：\n{scenes}"
    return system_prompt, user_prompt


def segment_prompt_instruments(arrangement: Dict[str, str], seg: str) -> str:
    """Render a segment's instruments in English; only the prompt uses English names."""
    main = segment_instruments_english(arrangement.get(seg + "_instruments", ""))
    aux_key = seg + "_aux"
    if aux_key not in arrangement:
        return f"乐器={main}"
    support = segment_instruments_english(arrangement.get(aux_key, ""))
    return f"主要乐器={main or 'none'}；烘托乐器={support or 'none'}"


def build_generate_prompts(
    content_text: str,
    region: str,
    emotion: str,
    rhythm: str,
    language: str,
    vocal: str,
    arrangement: Dict[str, str],
    extra_note: str = "",
    *,
    music_style: str = "",
    classic: str = "",
    layering: str = "",
    main_instruments: str = "",
    aux: str = "",
) -> Tuple[str, str]:
    if music_style or region in STYLE_TREE:
        area, st = migrate_area_style(region, music_style or region)
    else:
        area, st = LEGACY_STYLE_MAP.get(normalize_region(region), (DEFAULT_AREA, DEFAULT_STYLE))
    cls_label = normalize_classic(classic, st)
    cls_data = classic_info(cls_label) if cls_label != CLASSIC_NONE else None
    info = _STYLE_INFO[st]
    emo = normalize_emotion_v2(emotion)
    if rhythm in LEGACY_RHYTHM_OPTIONS and rhythm not in RHYTHM_CATALOG:
        _e, rhy, lay = _migrate_legacy_rhythm(rhythm, emotion, st, emo)
    else:
        rhy = normalize_rhythm_v2(rhythm, auto_rhythm_for(st, emo))
        lay = normalize_layering(layering, auto_layering_for(emo))
    if layering:
        lay = normalize_layering(layering, lay)
    voc = normalize_choice(vocal, VOCAL_OPTIONS)
    inst_only = is_instrumental(voc, language)
    d_main, d_aux = style_instruments(st)
    main = str(main_instruments or "").strip() or d_main
    aux_name = str(aux or "").strip() or d_aux
    rdesc = RHYTHM_CATALOG[rhy][0]
    lay_meta = LAYERING_CATALOG[lay]
    lay_front, lay_back = _LAYERING_EN[lay]

    if inst_only:
        vocal_rule = (
            "Instrumental ONLY: no vocals, no singing, no spoken words, no choir or chanting. "
            "State 'Instrumental, no vocals' explicitly in the style prompt. "
            "In the lyrics field, output ONLY square-bracketed English instrumental section cues "
            "(e.g. [Intro - ...], [Section A - ...], [Climax - ...], [Outro - ...]) with blank lines between sections."
        )
    else:
        classic_lyric_note = ""
        if cls_data:
            classic_lyric_note = (
                f" Reference classic school for lyric craft ({cls_data['label']}): {cls_data['lyric_craft']} "
                "(Use its phrasing, progression, and hook-building spirit; NEVER put artist or song names in the Suno style field.)"
            )
        vocal_rule = (
            f"Vocal arrangement: {voc}. Lyrics language: {language}. "
            f"{GLOBAL_LYRIC_RULES} "
            f"Layering & expression mode ({lay}): {lay_meta['lyric_instruction']}"
            f"{classic_lyric_note} "
            "Keep the per-section melody/emotion/rhythm progression consistent with the front/back arrangement plan. "
            "Use square-bracket English arrangement & vocal tags on their own lines (e.g. [Verse 1 - ...], [Pre-Chorus], [Chorus], [Bridge], [Male Vocal], [Duet]). "
            "Keep total lyrics around 800-1500 characters (strictly under 5000 characters)."
        )

    classic_style_rule = ""
    if cls_data:
        classic_style_rule = (
            f"- Incorporate this vocal & era descriptor into the English style prompt (WITHOUT changing the chosen instruments, "
            f"and WITHOUT mentioning any real artist or song names): {cls_data['suno']}\n"
        )

    aux_en = instruments_to_english(aux_name) if aux_name else "none"
    system_prompt = (
        "You are an expert Suno AI music producer and lyricist.\n"
        "Generate ONE matched set of song title, English Suno Styles prompt, and Lyrics.\n"
        "Return ONLY a valid JSON object with exact keys:\n"
        '  {"title": "...", "style": "...", "lyrics": "..."}\n'
        "Rules for style:\n"
        "- Must be written in natural, cohesive English (one paragraph, no bullet lists).\n"
        "- STRICTLY FORBIDDEN: NEVER include any real artist name, band name, composer name, or copyrighted song title in style.\n"
        f"- Target length: {STYLE_TARGET_MIN}-{STYLE_TARGET_MAX} characters; STRICT hard limit: <= {STYLE_HARD_MAX} characters.\n"
        "- Structure in chronological order: vocal & region/genre identity -> opening atmosphere & instruments -> "
        "middle transition -> climax/ending groove and hook.\n"
        f"- Reflect the musical layering & structure ({lay}): {lay_meta['en_structure']}.\n"
        + classic_style_rule
        + "- Use exact BPM ranges, instruments, and moods from the arrangement below.\n"
        "- Never mention any artist name or copyrighted song title.\n"
        "Rules for lyrics:\n"
        f"- {vocal_rule}\n"
        "Rules for title:\n"
        "- Short evocative title in the lyrics language (<= 24 chars).\n"
        "- Preserve line breaks using \\n inside the JSON string.\n\n"
        f"The music for this request is: {info['en_style']}. "
        "Reference examples below demonstrate structure and quality only; do not copy their regional instruments "
        "unless they match the requested style. The user's final arrangement, including manual edits, takes precedence.\n"
        "Study the quality, pacing, and section-tag style of these reference examples:\n"
        f"{_FEW_SHOT_EXAMPLES}"
    )

    arr = arrangement or {}
    classic_line = f"- 经典流派参考：{cls_label}（仅融入其声线与年代质感，不改乐器）\n" if cls_data else ""
    user_prompt = (
        f"想表达的内容：\n{str(content_text or '').strip()}\n\n"
        f"音乐方向：\n"
        f"地域：{area}\n"
        f"风格：{st} ({info['en_style']})\n"
        + classic_line
        + f"- 情绪：{emo}\n"
        f"- 节奏：{rhy}（{rdesc}）\n"
        f"层次：{lay}（{lay_meta['desc_zh']}；{lay_front} -> {lay_back}）\n"
        f"- 主要乐器：{instruments_to_english(main)}\n"
        f"- 烘托乐器：{aux_en}\n"
        f"- 演唱方式：{voc}\n"
        f"- 歌词语言：{language}\n\n"
        f"编排参数（严格遵守）：\n"
        f"- 前段：旋律={arr.get('front_melody', '')}；BPM={arr.get('front_bpm', '')}；"
        f"节奏={detail_rhythm_english(arr.get('front_rhythm', ''))}；{segment_prompt_instruments(arr, 'front')}\n"
        f"- 后段：旋律={arr.get('back_melody', '')}；BPM={arr.get('back_bpm', '')}；"
        f"节奏={detail_rhythm_english(arr.get('back_rhythm', ''))}；{segment_prompt_instruments(arr, 'back')}\n"
    )
    if (extra_note or "").strip():
        user_prompt += f"\n额外要求：{extra_note.strip()}\n"
    return system_prompt, user_prompt


def build_style_shorten_prompts(style_text: str) -> Tuple[str, str]:
    system_prompt = (
        "You are a concise Suno AI music prompt editor. "
        f"Rewrite the given English Suno Styles prompt to be strictly <= {STYLE_HARD_MAX} characters "
        f"(ideally {STYLE_TARGET_MIN}-{STYLE_TARGET_MAX} characters) while keeping region/genre, vocal, instruments, "
        "BPM progression, and front-to-back dynamic shift. NEVER include any real artist or song names. "
        "Output ONLY the rewritten English style text, no quotes or commentary."
    )
    return system_prompt, f"Original style ({len(style_text)} chars):\n{style_text}"


def build_rewrite_lyrics_prompts(
    content_text: str,
    style_text: str,
    current_lyrics: str,
    language: str,
    vocal: str,
    instruction: str = "",
    *,
    layering: str = "",
    classic: str = "",
) -> Tuple[str, str]:
    inst_only = is_instrumental(vocal, language)
    if inst_only:
        task_rule = (
            "Rewrite ONLY the instrumental section cues in square brackets ([Intro - ...], [Section A - ...], etc.) "
            "to match the Suno style prompt. No sung words."
        )
    else:
        lay_note = ""
        if layering:
            lay = normalize_layering(layering)
            lay_note = f" Layering & expression mode ({lay}): {LAYERING_CATALOG[lay]['lyric_instruction']}"
        cls_note = ""
        cls_data = classic_info(classic) if classic and classic != CLASSIC_NONE else None
        if cls_data:
            cls_note = f" Classic lyric-craft reference ({cls_data['label']}): {cls_data['lyric_craft']}"
        task_rule = (
            f"Rewrite ONLY the lyrics in {language} (vocal: {vocal}) to tightly match the Suno style prompt "
            f"and section progression. {GLOBAL_LYRIC_RULES}{lay_note}{cls_note} "
            "Keep square-bracket English section tags on their own lines, natural rhyme, "
            "and total length strictly under 5000 characters."
        )
    system_prompt = (
        "You are an expert lyricist for Suno AI.\n"
        f"{task_rule}\n"
        'Return ONLY a valid JSON object: {"lyrics": "..."} with \\n for line breaks.'
    )
    user_parts = [
        f"Suno 风格描述：\n{str(style_text or '').strip()}",
        f"想表达的内容：\n{str(content_text or '').strip()}",
    ]
    if (current_lyrics or "").strip():
        user_parts.append(f"当前歌词：\n{current_lyrics.strip()}")
    if (instruction or "").strip():
        user_parts.append(f"修改要求：{instruction.strip()}")
    return system_prompt, "\n\n".join(user_parts)


# ---------------- Robust JSON parsing (preserves newlines) ----------------


def _escape_raw_newlines_in_json_strings(text: str) -> str:
    """Fix literal newlines emitted inside JSON string literals without touching outside whitespace."""
    out: List[str] = []
    in_str = False
    escaped = False
    for ch in text:
        if escaped:
            out.append(ch)
            escaped = False
            continue
        if ch == "\\" and in_str:
            out.append(ch)
            escaped = True
            continue
        if ch == '"':
            in_str = not in_str
            out.append(ch)
            continue
        if in_str and ch == "\n":
            out.append("\\n")
            continue
        if in_str and ch == "\r":
            continue
        out.append(ch)
    return "".join(out)


def parse_json_preserve_newlines(raw_text: str) -> Dict[str, Any]:
    """Parse a JSON object from LLM text while preserving all \\n newlines inside string values."""
    text = str(raw_text or "").strip()
    if not text:
        raise ValueError("模型返回为空")

    candidates: List[str] = []
    fence_pat = "`" * 3 + r"(?:json)?\s*(\{.*?\})\s*" + "`" * 3
    m_fence = re.search(fence_pat, text, flags=re.S | re.I)
    if m_fence:
        candidates.append(m_fence.group(1).strip())
    first = text.find("{")
    last = text.rfind("}")
    if first != -1 and last > first:
        candidates.append(text[first : last + 1].strip())
    candidates.append(text)

    last_err: Optional[Exception] = None
    for cand in candidates:
        for variant in (cand, _escape_raw_newlines_in_json_strings(cand)):
            try:
                obj = json.loads(variant)
                if isinstance(obj, dict):
                    return obj
            except Exception as exc:
                last_err = exc
    obj = _fallback_parse_pasted_json(text)
    if obj is not None:
        return obj
    raise ValueError(f"无法解析模型返回的 JSON：{last_err}")


def _repair_pasted_json(text: str) -> str:
    """Repair common copy/paste problems without changing characters inside valid strings."""
    curly = bool(re.match(r"\s*\{\s*[“”]", text))
    out: List[str] = []
    in_str = False
    i = 0
    while i < len(text):
        ch = text[i]
        if curly and ch in ("“", "”"):
            ch = '"'
        if in_str:
            if ch == "\\" and i + 1 < len(text):
                nxt = text[i + 1]
                if nxt in '"\\/bfnrtu':
                    out.extend((ch, nxt))
                else:
                    out.extend(("\\\\", nxt))
                i += 2
                continue
            if ch == '"':
                in_str = False
                out.append(ch)
            elif ch == "\n":
                out.append("\\n")
            elif ch == "\r":
                pass
            elif ch == "\t":
                out.append("\\t")
            else:
                out.append(ch)
        else:
            if ch == '"':
                in_str = True
                out.append(ch)
            elif ch in "}]":
                j = len(out) - 1
                while j >= 0 and out[j].isspace():
                    j -= 1
                if j >= 0 and out[j] == ",":
                    del out[j]
                out.append(ch)
            else:
                out.append(ch)
        i += 1
    return "".join(out)


def _fallback_parse_pasted_json(text: str) -> Optional[Dict[str, Any]]:
    """Extract an object from text pasted back from a web chat."""
    import ast

    text = text.replace("\ufeff", "").replace("\u200b", "")
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S | re.I)
    decoder = json.JSONDecoder()
    for start, ch in enumerate(text):
        if ch != "{":
            continue
        tail = text[start:]
        curly = bool(re.match(r"\{\s*[“”]", tail))
        # Find the end of this balanced object, respecting quoted strings.
        depth = 0
        in_str = False
        escaped = False
        end = -1
        for i, c in enumerate(tail):
            if curly and c in ("“", "”"):
                c = '"'
            if in_str:
                if escaped:
                    escaped = False
                elif c == "\\":
                    escaped = True
                elif c == '"':
                    in_str = False
                continue
            if c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    end = i
                    break
        candidates = []
        try:
            obj, _ = decoder.raw_decode(tail)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
        if end >= 0:
            candidates.append(tail[: end + 1])
        for cand in candidates:
            for variant in (cand, _repair_pasted_json(cand)):
                try:
                    obj = json.loads(variant)
                    if isinstance(obj, dict):
                        return obj
                except Exception:
                    pass
            if re.match(r"\{\s*'", cand) or "True" in cand or "None" in cand:
                try:
                    obj = ast.literal_eval(cand)
                    if isinstance(obj, dict) and all(isinstance(k, str) for k in obj):
                        return obj
                except Exception:
                    pass
    return None


def parse_recommend_response(
    raw_text: str,
    *,
    anchors: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    obj = parse_json_preserve_newlines(raw_text)
    locked = _normalize_anchors(anchors)
    raw_area = str(obj.get("region") or "").strip()
    raw_style = str(obj.get("style") or obj.get("music_style") or "").strip()
    if raw_style or raw_area in STYLE_TREE:
        area, style = migrate_area_style(raw_area, raw_style)
    elif raw_area in LEGACY_STYLE_MAP:
        area, style = LEGACY_STYLE_MAP[raw_area]
    else:
        area = normalize_area(raw_area, DEFAULT_AREA)
        style = normalize_style(raw_style, area)

    if "region" in locked:
        area = locked["region"]
        if STYLE_AREA.get(style) != area:
            style = styles_of_area(area)[0]
    if "style" in locked:
        style = locked["style"]
        area = STYLE_AREA[style]

    if "classic" in locked:
        classic = locked["classic"]
    else:
        classic = normalize_classic(obj.get("classic"), style)

    emotion = normalize_emotion_v2(obj.get("emotion"))
    raw_rhy = str(obj.get("rhythm") or "").strip()
    if raw_rhy in RHYTHM_CATALOG:
        rhythm = raw_rhy
    elif raw_rhy in LEGACY_RHYTHM_OPTIONS:
        emotion, rhythm, _lay = _migrate_legacy_rhythm(raw_rhy, emotion, style, emotion)
    else:
        rhythm = auto_rhythm_for(style, emotion)
    layering = normalize_layering(obj.get("layering"), auto_layering_for(emotion))
    vocal = normalize_choice(obj.get("vocal"), VOCAL_OPTIONS, "自动")
    if vocal == "自动" and layering_auto_vocal(layering):
        vocal = layering_auto_vocal(layering)

    d_main, d_aux = style_instruments(style)
    raw_main = obj.get("main_instruments") or obj.get("instruments") or ""
    main_names = [n for n in normalize_instrument_list(raw_main, limit=6) if n in INSTRUMENT_BY_ZH]
    if len(main_names) < 2:
        for n in split_instrument_text(d_main):
            if n not in main_names:
                main_names.append(n)
    main = join_instruments(main_names[:4]) or d_main
    if "aux" in obj or "secondary_instruments" in obj:
        raw_aux = obj.get("aux", obj.get("secondary_instruments"))
        aux = join_instruments([n for n in normalize_instrument_list(raw_aux, limit=6) if n in INSTRUMENT_BY_ZH][:3])
    else:
        aux = d_aux
    front_detail = str(obj.get("front_detail") or "").strip()
    back_detail = str(obj.get("back_detail") or "").strip()
    if front_detail not in DETAIL_RHYTHM_CATALOG:
        front_detail = auto_detail_rhythm(rhythm, layering, "front", style)
    if back_detail not in DETAIL_RHYTHM_CATALOG:
        back_detail = auto_detail_rhythm(rhythm, layering, "back", style)
    return {
        "region": area,
        "music_style": style,
        "classic": classic,
        "emotion": emotion,
        "rhythm": rhythm,
        "layering": layering,
        "vocal": vocal,
        "main_instruments": main,
        "aux": aux,
        "front_detail": front_detail,
        "back_detail": back_detail,
        "reason": str(obj.get("reason") or "").strip(),
    }


def parse_generate_response(raw_text: str) -> Dict[str, str]:
    obj = parse_json_preserve_newlines(raw_text)
    style = re.sub(r"\s+", " ", str(obj.get("style") or "")).strip()
    lyrics = str(obj.get("lyrics") or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    title = str(obj.get("title") or "").strip()
    if not style:
        raise ValueError("模型返回的 JSON 缺少 style 字段")
    return {"title": title, "style": style, "lyrics": lyrics}


def parse_rewrite_lyrics_response(raw_text: str) -> str:
    text = str(raw_text or "").strip()
    if not text:
        raise ValueError("模型返回为空")
    try:
        obj = parse_json_preserve_newlines(text)
        lyr = str(obj.get("lyrics") or "").replace("\r\n", "\n").replace("\r", "\n").strip()
        if lyr:
            return lyr
    except ValueError:
        pass
    fence = "`" * 3
    cleaned = re.sub(rf"^{fence}[a-zA-Z]*\s*|\s*{fence}$", "", text).strip()
    return cleaned.replace("\r\n", "\n").replace("\r", "\n")


# ---------------- Unified LLM dispatch ----------------


class ManualCancelled(RuntimeError):
    """The user cancelled or closed the existing manual LLM window."""



def call_suno_llm(
    provider: str,
    system_prompt: str,
    user_prompt: str,
    *,
    llm_factory: Optional[Callable[[str], Any]] = None,
    grok_fn: Optional[Callable[[str], str]] = None,
) -> str:
    """Call the selected LLM backend synchronously (always invoke from a background thread)."""
    key = normalize_llm_key(provider)
    if key == "grok":
        combined = f"{system_prompt.strip()}\n\n---\n\n{user_prompt.strip()}"
        if grok_fn is not None:
            reply = grok_fn(combined)
        else:
            from utility import grok_cdp

            reply = grok_cdp.ask_text(combined)
        if not isinstance(reply, str) or not reply.strip():
            raise RuntimeError("Grok 网页没有返回有效内容")
        return reply

    from utility import llm_api as _llm_mod

    model_map = {
        "manual": _llm_mod.MANUAL,
        "gemini": _llm_mod.GEMINI,
        "deepseek": _llm_mod.DEEPSEEK,
        "strata": _llm_mod.STRATA,
    }
    model_id = model_map[key]
    if llm_factory is not None:
        api = llm_factory(model_id)
    else:
        api = _llm_mod.LLMApi(model=model_id)
        api.manual_fallback = False

    reply = api.generate_text(system_prompt, user_prompt)
    if key == "manual" and (not isinstance(reply, str) or not reply.strip()):
        if getattr(api, "_last_dialog_cancelled", False):
            raise ManualCancelled("已取消手动窗口，原内容未改动。")
        raise RuntimeError("手动窗口没有返回内容，请把网页模型的回答贴回手动窗口。")
    if not isinstance(reply, str) or not reply.strip():
        err = getattr(api, "last_error", "") or "未获得有效响应"
        raise RuntimeError(f"{LLM_KEY_TO_LABEL[key]} 调用失败：{err}")
    return reply


def generate_suno_pair(
    provider: str,
    content_text: str,
    region: str,
    emotion: str,
    rhythm: str,
    language: str,
    vocal: str,
    arrangement: Dict[str, str],
    extra_note: str = "",
    *,
    caller: Optional[Callable[[str, str, str], str]] = None,
    music_style: str = "",
    classic: str = "",
    layering: str = "",
    main_instruments: str = "",
    aux: str = "",
) -> Dict[str, Any]:
    invoke = caller or call_suno_llm
    sys_p, usr_p = build_generate_prompts(
        content_text, region, emotion, rhythm, language, vocal, arrangement, extra_note=extra_note,
        music_style=music_style, classic=classic, layering=layering, main_instruments=main_instruments, aux=aux,
    )
    raw = invoke(provider, sys_p, usr_p)
    res = parse_generate_response(raw)
    res["style"] = strip_artist_names_from_style(res["style"])

    rewritten_style = False
    if len(res["style"]) > STYLE_HARD_MAX:
        s_sys, s_usr = build_style_shorten_prompts(res["style"])
        short_raw = invoke(provider, s_sys, s_usr)
        if normalize_llm_key(provider) == "manual":
            try:
                short_obj = parse_json_preserve_newlines(str(short_raw or ""))
                if isinstance(short_obj.get("style"), str) and short_obj["style"].strip():
                    short_raw = short_obj["style"]
            except ValueError:
                pass
        fence = chr(96) * 3
        short_clean = re.sub(rf"^{fence}[a-zA-Z]*\s*|\s*{fence}$", "", str(short_raw or "").strip())
        short_clean = re.sub(r"\s+", " ", short_clean).strip().strip('"')
        short_clean = strip_artist_names_from_style(short_clean)
        if short_clean:
            res["style"] = short_clean
            rewritten_style = True

    if len(res["style"]) > STYLE_HARD_MAX:
        raise ValueError(
            f"风格描述精简后仍有 {len(res['style'])} 字符，超过 Suno 上限 {STYLE_HARD_MAX} 字符，请调整后重试。"
        )
    if len(res["lyrics"]) > LYRICS_HARD_MAX:
        raise ValueError(
            f"歌词共 {len(res['lyrics'])} 字符，超过 Suno 上限 {LYRICS_HARD_MAX} 字符，请点「仅重写歌词」精简。"
        )
    res["style_rewritten"] = rewritten_style
    return res


def recommend_suno_options(
    provider: str,
    content_text: str,
    story_meta: Optional[Dict[str, Any]] = None,
    *,
    caller: Optional[Callable[[str, str, str], str]] = None,
    scene_context: str = "",
    anchors: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    invoke = caller or call_suno_llm
    sys_p, usr_p = build_recommend_prompts(
        content_text, story_meta=story_meta, scene_context=scene_context, anchors=anchors,
    )
    raw = invoke(provider, sys_p, usr_p)
    if normalize_llm_key(provider) == "manual":
        obj = parse_json_preserve_newlines(raw)
        if not any(obj.get(k) for k in ("region", "style", "music_style", "emotion", "rhythm")):
            raise ValueError("手动窗口贴回的 JSON 没有推荐内容，请检查后重试。原内容未改动。")
    return parse_recommend_response(raw, anchors=anchors)


def rewrite_suno_lyrics(
    provider: str,
    content_text: str,
    style_text: str,
    current_lyrics: str,
    language: str,
    vocal: str,
    instruction: str = "",
    *,
    caller: Optional[Callable[[str, str, str], str]] = None,
    layering: str = "",
    classic: str = "",
) -> str:
    invoke = caller or call_suno_llm
    sys_p, usr_p = build_rewrite_lyrics_prompts(
        content_text, style_text, current_lyrics, language, vocal, instruction=instruction,
        layering=layering, classic=classic,
    )
    raw = invoke(provider, sys_p, usr_p)
    lyrics = parse_rewrite_lyrics_response(raw)
    if len(lyrics) > LYRICS_HARD_MAX:
        raise ValueError(f"重写后的歌词共 {len(lyrics)} 字符，超过 Suno 上限 {LYRICS_HARD_MAX} 字符。")
    return lyrics
# ---------------- t527u: attach downloaded Suno clips to story audio raw materials ----------------


def _same_path(a: str, b: str) -> bool:
    if not a or not b:
        return False
    try:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
    except (OSError, ValueError, TypeError):
        return str(a) == str(b)


def suno_audio_files_of(video_detail: Optional[Dict[str, Any]]) -> List[str]:
    """Return existing Suno-generated audio file paths attached to a story (deduplicated)."""
    if not isinstance(video_detail, dict):
        return []
    saved = video_detail.get(SUNO_STORAGE_KEY)
    if not isinstance(saved, dict):
        return []
    raw_paths: List[str] = []
    if isinstance(saved.get("audio_files"), list):
        raw_paths.extend(str(p or "").strip() for p in saved["audio_files"])
    if isinstance(saved.get("clips"), list):
        for clip in saved["clips"]:
            if isinstance(clip, dict):
                p = str(clip.get("path") or "").strip()
                if p:
                    raw_paths.append(p)
    out: List[str] = []
    seen = set()
    for p in raw_paths:
        if not p or not os.path.isfile(p):
            continue
        ap = os.path.abspath(p)
        key = os.path.normcase(ap)
        if key not in seen:
            seen.add(key)
            out.append(ap)
    return out


def remove_suno_audio_file(video_detail: Dict[str, Any], path: str) -> List[str]:
    """Detach one Suno audio file from video_detail['suno_music'] (file stays on disk)."""
    if not isinstance(video_detail, dict):
        return []
    saved = video_detail.get(SUNO_STORAGE_KEY)
    if not isinstance(saved, dict):
        return []
    audio_files = [
        p for p in (saved.get("audio_files") or [])
        if str(p or "").strip() and not _same_path(str(p), path)
    ]
    saved["audio_files"] = audio_files
    if isinstance(saved.get("clips"), list):
        for clip in saved["clips"]:
            if isinstance(clip, dict) and _same_path(str(clip.get("path") or ""), path):
                clip["path"] = ""
    return audio_files


def _safe_song_stem(title: str) -> str:
    raw = str(title or "").strip()
    try:
        from utility.file_util import make_safe_file_name

        stem = make_safe_file_name(raw, title_length=48)
    except Exception:
        stem = re.sub(r'[\\/:*?"<>|\r\n]+', "_", raw).strip(" ._")[:48]
    return stem or "suno_song"


def _unique_audio_dest(dest_dir: str, stem: str, index: int, ext: str) -> str:
    ext = ext if ext.startswith(".") else (f".{ext}" if ext else ".mp3")
    base = os.path.join(dest_dir, f"{stem}_{index}{ext.lower()}")
    if not os.path.exists(base):
        return os.path.abspath(base)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    for n in range(1, 100):
        suffix = "" if n == 1 else f"_{n}"
        cand = os.path.join(dest_dir, f"{stem}_{index}_{stamp}{suffix}{ext.lower()}")
        if not os.path.exists(cand):
            return os.path.abspath(cand)
    return os.path.abspath(os.path.join(dest_dir, f"{stem}_{index}_{stamp}.mp3"))


def attach_suno_clips_to_story(
    video_detail: Dict[str, Any],
    clips: Iterable[Dict[str, Any]],
    *,
    title: str = "",
    channel_path: str = "",
    dest_dir: str = "",
) -> List[Dict[str, Any]]:
    """Copy downloaded Suno clips into the story's audio raw-material folder and record them.

    - Target folder: dest_dir, or <channel_path>/Download/media (same as scene_editor._import_item_media),
      or config.WORKING_PATH as fallback.
    - File naming: <safe_title>_<index>.mp3 (never overwrites an existing file).
    - Records clip ids/urls/paths in video_detail['suno_music']['clips'] and ['audio_files'].
    - If video_detail has no STORY_MEDIA_KEY ('media') yet, points it to clip 1 so the story's
      audio section and caption recognize it immediately; never overwrites an existing 'media'.
    """
    if not isinstance(video_detail, dict):
        raise ValueError("video_detail must be a dict")
    clip_list = [dict(c) for c in (clips or []) if isinstance(c, dict)]
    if not clip_list:
        raise ValueError("没有可挂接的 Suno 音频")

    # t531u: 复制任何文件之前核对内容，避免把重复或错配的音频挂到故事。
    from utility.story_suno_cdp import verify_story_clips
    verify_story_clips(clip_list)

    target_dir = str(dest_dir or "").strip()
    if not target_dir and str(channel_path or "").strip():
        target_dir = os.path.join(str(channel_path).strip(), "Download", "media")
    if not target_dir:
        try:
            import config

            target_dir = str(getattr(config, "WORKING_PATH", "") or "").strip()
        except Exception:
            target_dir = ""
    if not target_dir:
        first_src = str(clip_list[0].get("path") or "").strip()
        target_dir = os.path.dirname(os.path.abspath(first_src)) if first_src else "."
    os.makedirs(target_dir, exist_ok=True)

    stem = _safe_song_stem(title or story_title_of(video_detail))
    attached: List[Dict[str, Any]] = []
    for idx, clip in enumerate(clip_list, 1):
        src = str(clip.get("path") or "").strip()
        if not src or not os.path.isfile(src):
            raise FileNotFoundError(f"下载的音频文件不存在：{src}")
        ext = os.path.splitext(src)[1] or ".mp3"
        dest = _unique_audio_dest(target_dir, stem, idx, ext)
        if not _same_path(src, dest):
            shutil.copy2(src, dest)
        cid = str(clip.get("id") or "").strip().lower()
        url = str(clip.get("url") or "").strip() or (f"https://suno.com/song/{cid}" if cid else "")
        attached.append({
            "id": cid,
            "url": url,
            "title": str(clip.get("title") or title or "").strip(),
            "duration": str(clip.get("duration") or "").strip(),
            "path": os.path.abspath(dest),
        })

    saved = video_detail.get(SUNO_STORAGE_KEY)
    if not isinstance(saved, dict):
        saved = {"schema": SUNO_SCHEMA_VERSION}
        video_detail[SUNO_STORAGE_KEY] = saved

    existing_clips = [c for c in (saved.get("clips") or []) if isinstance(c, dict)]
    new_ids = {c["id"] for c in attached if c.get("id")}
    new_paths = {os.path.normcase(c["path"]) for c in attached}
    merged_clips = list(attached)
    for old in existing_clips:
        oid = str(old.get("id") or "").strip().lower()
        opath = str(old.get("path") or "").strip()
        if (oid and oid in new_ids) or (opath and os.path.normcase(os.path.abspath(opath)) in new_paths):
            continue
        merged_clips.append(old)
    saved["clips"] = merged_clips

    existing_audio = [str(p).strip() for p in (saved.get("audio_files") or []) if str(p or "").strip()]
    merged_audio = [c["path"] for c in attached]
    for old_p in existing_audio:
        if not any(_same_path(old_p, np) for np in merged_audio):
            merged_audio.append(old_p)
    saved["audio_files"] = merged_audio

    # Populate single-slot 'media' only if empty / missing on disk, so we never clobber existing media.
    cur_media = str(video_detail.get("media") or "").strip()
    if not cur_media or not os.path.isfile(cur_media):
        video_detail["media"] = attached[0]["path"]

    return attached
