# -*- coding: utf-8 -*-
"""t481u: 音效窗口的「类型」和 Suno 风格选项（从旧「SUNO音乐提示词生成工具」并过来）。

t482u: 类型改成单选（下拉框，三选一）：环境音效（并入动物音效：风雨潮水、树叶沙沙、场景里的鸟马等动物、车马声）/
纯器乐 / 带人声歌曲；分析 JSON 里是 "type"（一个值）。旧的 "types" 列表迁移：有歌曲 → 歌曲，否则有纯器乐 → 纯器乐，
否则环境音效。
t485u: 下拉框合并、精简、统一顺序（类型 → 内容 → 气氛 → 旋律 → 律动 → 速度 → 结构 → 乐器 → 语言，标签一律两个字）：
- 气氛 = 原来的气氛 + 副气氛 + 氛围；旋律 / 律动 / 结构 / 乐器 = 原来的「X」+「X-」两级。每个合并后的列表是一份精选的
  有意义的组合（15–26 项，比原来任何一个下拉框都多，但远比两项相乘少），每一项带一句固定的提示模板句（SENTENCES）。
- 去掉强度（intensity）。歌词语言改叫「语言」。
- 旧记录迁移：mood / secondary_mood / atmosphere → 最接近的合并后气氛；X / X_style → 合并后的 X（normalize_choices）。
- 内容（content）不合并，仍是旧工具的 config_prompt.SUNO_CONTENT（读不到用简表）。
分析 JSON 的 "mood" 现在是合并后的气氛（如「Joyful & lively / 欢乐活泼」）；配乐表、BPM 默认、气氛发展用的
基本气氛键（joyful / calm …）用 mood_base() 从它求出来。
"""
import re

TYPE_AMBIENT = "ambient_sfx"
TYPE_INSTRUMENTAL = "instrumental"
TYPE_SONG = "song"
TYPE_ANIMAL = "animal_sfx"  # t482u: 只用来认旧数据，并进环境音效
TYPES = ((TYPE_AMBIENT, "环境音效"), (TYPE_INSTRUMENTAL, "纯器乐"), (TYPE_SONG, "带人声歌曲"))  # t482u: 三选一
TYPE_KEYS = tuple(k for k, _n in TYPES)
TYPE_NAMES = dict(TYPES)
TYPE_HINTS = {
    TYPE_AMBIENT: ("environmental sound effects only, no music: wind, rain, tide, rustling trees, crowd, the animals in "
                   "the scene (birds, horses, dogs, insects…), vehicles, carts and carriages"),
    TYPE_INSTRUMENTAL: "instrumental background music, no vocals (the scene's sounds may sit lightly underneath)",
    TYPE_SONG: "an atmospheric song with sung lyrics in the language of the region",
}
DEFAULT_TYPE = TYPE_INSTRUMENTAL  # 旧分析没有类型：以前的默认是「音效 + 纯器乐」→ 迁移规则下是纯器乐

# t485u: 窗口里的顺序（也是 Strata 一级一级推理的顺序）；标签一律两个字
FIELDS = (("type", "类型"), ("content", "内容"), ("mood", "气氛"), ("melody", "旋律"), ("rhythm", "律动"),
          ("tempo", "速度"), ("structure", "结构"), ("instruments", "乐器"), ("vocal_language", "语言"))
FIELD_KEYS = tuple(k for k, _l in FIELDS)
FIELD_LABELS = dict(FIELDS)
MERGED_KEYS = ("mood", "melody", "rhythm", "structure", "instruments")  # 合并后的下拉框
CHOICE_KEYS = ("content",) + MERGED_KEYS  # 从选项表里选的
MUSIC_KEYS = ("content", "melody", "rhythm", "tempo", "structure", "instruments")  # 环境音效用不到：变灰
OLD_KEYS = ("secondary_mood", "atmosphere", "intensity", "expression", "structure_style", "melody_style",
            "instruments_style", "rhythm_style")  # t485u: 旧记录里有，读的时候迁移 / 忽略，不再输出

TEMPOS = (("slow", "慢"), ("moderate", "中速"), ("fast", "快"))
TEMPO_BPM = {"slow": [56, 72], "moderate": [80, 100], "fast": [112, 136]}  # 改了速度：BPM 跟着换成这一档
VOCAL_LANGUAGES = ["Chinese (Mandarin)", "Cantonese", "Japanese", "Korean", "English", "Arabic", "French", "Spanish"]

# ---------------- 合并后的选项表 ----------------
# 气氛：(标签, 基本气氛键, 提示模板句, 迁移用的旧值：氛围 / 副气氛)
MOOD_ITEMS = (
    ("Calm & soothing / 舒缓宁静", "calm", "Mood: calm and soothing, a light, relaxing atmosphere.",
     ("Light & relaxing rhythm",)),
    ("Calm & healing / 舒缓治愈", "calm", "Mood: calm and healing, a gentle warmth that comforts.",
     ("Light & healing rhythm",)),
    ("Peaceful & hopeful / 平和希望", "bright", "Mood: peaceful and hopeful, quietly uplifting.",
     ("Peaceful & uplifting rhythm", "calm")),
    ("Fresh & bright / 清新明快", "bright", "Mood: fresh, bright and airy.", ("Light & upbeat rhythm",)),
    ("Warm & intimate / 温暖亲切", "romantic", "Mood: warm and intimate, close and heartfelt.",
     ("Uplifting & intimate rhythm",)),
    ("Joyful & celebratory / 欢乐喜庆", "joyful", "Mood: joyful and celebratory, festive and bright.",
     ("Joyful & uplifting rhythm", "heroic", "solemn")),
    ("Joyful & lively / 欢乐活泼", "joyful", "Mood: joyful and lively, cheerful with a spring in its step.",
     ("lively", "playful", "bright", "Light & upbeat rhythm")),
    ("Lively & bustling / 热闹喧腾", "lively", "Mood: lively and bustling, full of people and movement.",
     ("joyful", "Light & upbeat rhythm")),
    ("Playful & comic / 诙谐俏皮", "playful", "Mood: playful and comic, light-footed and witty.", ("lively",)),
    ("Romantic & tender / 浪漫温柔", "romantic", "Mood: romantic and tender, soft and affectionate.",
     ("Romantic & soothing atmosphere", "Romantic & gentle narrative", "calm")),
    ("Romantic & passionate / 浪漫炽热", "romantic", "Mood: romantic and passionate, warm and yearning.",
     ("Romantic & passionate atmosphere",)),
    ("Nostalgic & wistful / 怀旧惆怅", "nostalgic", "Mood: nostalgic and wistful, looking back with quiet longing.",
     ("Reflective & Nostalgic atmosphere", "sad")),
    ("Longing & hopeful / 思念期盼", "nostalgic", "Mood: longing yet hopeful, missing someone and waiting.",
     ("Longing & Hopeful atmosphere", "romantic", "bright")),
    ("Sad & sorrowful / 悲伤哀婉", "sad", "Mood: sad and sorrowful, slow and heavy-hearted.",
     ("Emotional progression", "nostalgic")),
    ("Tragic & heartbroken / 悲怆心碎", "sad", "Mood: tragic and heartbroken, a grief that swells.",
     ("Emotional twist atmosphere", "dangerous", "tense")),
    ("Solemn & ceremonial / 庄严隆重", "solemn", "Mood: solemn and ceremonial, dignified and measured.",
     ("Epic construction narrative", "joyful")),
    ("Sacred & spiritual / 神圣虔诚", "solemn", "Mood: sacred and spiritual, reverent and still.",
     ("calm", "mysterious")),
    ("Heroic & triumphant / 豪迈凯旋", "heroic", "Mood: heroic and triumphant, bold and victorious.",
     ("Epic Triumphant narrative", "joyful")),
    ("Epic & grand / 史诗宏大", "heroic", "Mood: epic and grand, wide and powerful.",
     ("Epic atmosphere", "Epic construction narrative", "solemn")),
    ("Mysterious & curious / 神秘好奇", "mysterious", "Mood: mysterious and curious, something hidden to discover.",
     ("Mysterious atmosphere", "playful")),
    ("Dreamlike & ethereal / 梦幻空灵", "mysterious", "Mood: dreamlike and ethereal, floating and unreal.",
     ("calm", "romantic", "bright")),
    ("Tense & suspenseful / 紧张悬疑", "tense", "Mood: tense and suspenseful, holding its breath.",
     ("mysterious",)),
    ("Uneasy & twisting / 不安转折", "tense", "Mood: uneasy, with an emotional twist and shifting ground.",
     ("Emotional twist atmosphere", "sad")),
    ("Dangerous & threatening / 危险逼近", "dangerous", "Mood: dangerous and threatening, danger closing in.",
     ("tense", "heroic")),
    ("Eerie & horror / 阴森恐怖", "horror", "Mood: eerie and frightening, cold and haunted.",
     ("mysterious", "dangerous")),
)

# 旋律 / 律动 / 结构：(标签, 提示模板句, 迁移用的旧子项（X-）, 旧类别（X）的英文)
MELODY_ITEMS = (
    ("Ambient drone / 空灵铺陈", "Leading melody: an ambient, drone-based line that floats rather than sings.",
     ("Ambient", "Drone-based"), "Atmospheric"),
    ("Minimal motif / 极简动机", "Leading melody: a minimal, repeating motif with lots of space.",
     ("Minimal motif",), "Atmospheric"),
    ("Modal mystic / 调式神秘", "Leading melody: a modal, mystic line with an ancient colour.",
     ("Modal mystic",), "Atmospheric"),
    ("Ascending expressive / 上行抒情", "Leading melody: an expressive line that keeps rising, lyrical and flowing.",
     ("Ascending line",), "Expressive"),
    ("Lyrical & emotional / 抒情动人", "Leading melody: a lyrical, emotional, singing line.",
     ("Lyrical and emotional",), "Expressive"),
    ("Flowing arpeggios / 流动琶音", "Leading melody: flowing arpeggios rippling under a gentle tune.",
     ("Flowing arpeggio-based",), "Expressive"),
    ("Pentatonic folk tune / 五声民谣", "Leading melody: a simple pentatonic folk tune.", (), "Expressive"),
    ("Rhythmic & catchy / 律动上口", "Leading melody: a rhythmic, catchy tune that gets the body moving.",
     ("Rhythmic+ (gets body moving)",), "Expressive"),
    ("Hummable theme / 主题上口", "Leading melody: a strong, hummable theme that is easy to remember.",
     ("Strong melody (hummable)",), "Dramatic"),
    ("Call & answer / 一问一答", "Leading melody: two phrases calling and answering each other.",
     ("Call-and-answer",), "Dramatic"),
    ("Playful staccato / 俏皮跳音", "Leading melody: a playful, light staccato tune.", (), "Dramatic"),
    ("Fragmented tension / 碎片张力", "Leading melody: fragmented motifs that build tension.",
     ("Fragmented motif",), "Dramatic"),
    ("Descending lament / 下行哀叹", "Leading melody: a descending lament, sighing downward.",
     ("Descending lament",), "Dramatic"),
    ("Epic cinematic theme / 史诗主题", "Leading melody: a broad, epic cinematic theme.",
     ("Epic cinematic",), "Sacred & Cinematic"),
    ("Chant-like / 圣咏吟唱", "Leading melody: a chant-like line, plain and reverent.",
     ("Chant-like",), "Sacred & Cinematic"),
    ("Wide-leap heroic / 大跳英雄", "Leading melody: a heroic theme with wide leaps.",
     ("Wide-leap theme",), "Sacred & Cinematic"),
    ("Voice-led melody / 人声领唱", "Leading melody: led by the voice, the instruments following it.",
     ("Vocal-led melody",), "Sacred & Cinematic"),
    ("Instrument-led melody / 乐器领奏", "Leading melody: carried by one solo instrument.",
     ("Instrumental-led melody",), "Sacred & Cinematic"),
)
RHYTHM_ITEMS = (
    ("Free rubato / 自由散板", "Rhythm groove: free rubato, no steady beat.", (), "Serene"),
    ("Serene ambient pulse / 平静脉动", "Rhythm groove: a serene ambient pulse, barely there.",
     ("Ambient Pulse", "Lo-fi Chill Reggae", "Bossa Nova Whisper"), "Serene"),
    ("Drone & frame drum / 持续音手鼓", "Rhythm groove: a slow drone with a soft frame drum.",
     ("Drone + Frame Drum",), "Serene"),
    ("Slow waltz 3/4 / 慢板圆舞", "Rhythm groove: a slow, gentle 3/4 waltz.",
     ("Slow Classical Waltz", "Piano Waltz Minimal", "3/4 Chillhop Waltz"), "Serene"),
    ("Ballad heartbeat / 抒情心跳", "Rhythm groove: a gentle ballad pulse like a heartbeat.",
     ("Slow Pop Ballad", "Acoustic Heartbeat", "Lo-fi Love Loop"), "Love Whisper"),
    ("Sentimental 6/8 sway / 六八摇曳", "Rhythm groove: a sentimental, swaying 6/8 flow.",
     ("Sentimental 6/8 Flow", "Latin Bolero Flow"), "Love Whisper"),
    ("Soft jazz & soul / 柔和爵士", "Rhythm groove: soft brushed jazz and soul swing.",
     ("Soft Jazz Brush Swing", "Soul Lounge Groove", "R&B Slow Jam", "Neo-Soul Swing"), "Love Whisper"),
    ("Folk fingerpick flow / 民谣指弹", "Rhythm groove: a flowing folk fingerpicking pattern.",
     ("Folk Fingerpick Groove", "Pop Ballad 4/4"), "Flowing"),
    ("Cinematic undercurrent / 电影暗流", "Rhythm groove: a cinematic undercurrent that keeps moving underneath.",
     ("Cinematic Undercurrent", "World Chill Percussion"), "Flowing"),
    ("Modern folk groove / 现代民谣", "Rhythm groove: a modern folk groove, warm and steady.",
     ("Modern Folk Groove",), "Emotive Pulse"),
    ("Pop groove 4/4 / 流行律动", "Rhythm groove: a clear pop groove in 4/4.",
     ("Pop Groove 4/4", "R&B Backbeat"), "Emotive Pulse"),
    ("Dance pulse / 舞蹈节拍", "Rhythm groove: a lively dance pulse with an afrobeat or samba feel.",
     ("Afrobeat Pulse", "Samba Flow"), "Emotive Pulse"),
    ("Frame-drum procession / 手鼓行进", "Rhythm groove: a ritual frame-drum procession.",
     ("Frame Drum Procession", "Choral Percussion"), "Epic & Ritual"),
    ("Taiko & war drums / 太鼓战鼓", "Rhythm groove: thundering taiko and war drums.", ("Taiko Drums",),
     "Epic & Ritual"),
    ("Orchestral march / 管弦进行", "Rhythm groove: a steady orchestral march pulse.", ("Orchestral March Pulse",),
     "Epic & Ritual"),
    ("Clap & stomp / 拍手踏步", "Rhythm groove: communal claps and stomps.", ("Gospel Clap & Stomp",),
     "Epic & Ritual"),
    ("Dreamy triplet float / 梦幻三连", "Rhythm groove: a dreamy, floating triplet flow.",
     ("Ambient Triplet Flow", "Ethereal Folk Swing", "Downtempo Electronica"), "Dreamlike"),
    ("Regional folk cycle / 民族节拍", "Rhythm groove: a regional folk rhythm cycle that fits the setting.",
     ("Middle Eastern Maqsum", "Indian Tala Cycle", "Celtic Reels", "African Polyrhythm", "Tango Pulse"), "World"),
    ("Electronic drive / 电子动感", "Rhythm groove: a driving modern electronic beat.",
     ("House Beat", "Trap 808 Pulse", "Drum & Bass Flow", "Breakbeat Motion"), "Modern Energy"),
    ("Lo-fi hip-hop loop / 低保真循环", "Rhythm groove: a relaxed lo-fi hip-hop loop.", ("Lo-fi Hip-Hop Loop",),
     "Modern Energy"),
    ("Vintage swing shuffle / 复古摇摆", "Rhythm groove: a vintage swing shuffle.",
     ("Swing Jazz Shuffle", "Boogie Blues", "Retro Pop Shuffle", "Rhumba Swing"), "Swing & Vintage"),
    ("Funky soul groove / 灵魂放克", "Rhythm groove: a funky soul groove.", ("Soul Funk Groove",), "Swing & Vintage"),
    ("Odd-meter flow / 奇数拍", "Rhythm groove: an odd-meter flow in 5/4 or 7/8.",
     ("5/4 Dream Flow", "7/8 Eastern Groove", "Mixed Meter Folk", "Asymmetric Ambient Pulse",
      "Progressive Rock Oddbeat"), "Odd Meter"),
)
STRUCTURE_ITEMS = (
    ("Layer by layer / 层层递进", "Structure: builds layer by layer, adding one voice at a time.",
     ("Layer by layer",), "Build & Evolve"),
    ("Rising arc / 渐强上扬", "Structure: a rising arc that grows to a peak near the end.", ("Rising arc",),
     "Build & Evolve"),
    ("Evolving canon / 卡农演进", "Structure: an evolving canon, the theme echoed and varied.", ("Evolving canon",),
     "Build & Evolve"),
    ("Through-composed / 一气呵成", "Structure: through-composed, following the story without repeats.",
     ("Through-composed",), "Build & Evolve"),
    ("Major-minor contrast / 明暗对比", "Structure: contrasting major and minor sections.",
     ("Reverse (major & minor) contrast",), "Contrast & Duality"),
    ("Dual theme fusion / 双题交融", "Structure: two themes that meet and merge.", ("Dual theme fusion",),
     "Contrast & Duality"),
    ("Call & response / 呼应对答", "Structure: sections that call and respond to each other.",
     ("Call and response",), "Contrast & Duality"),
    ("Alternating pulse / 动静交替", "Structure: busy and still passages taking turns.", ("Alternating pulse",),
     "Contrast & Duality"),
    ("Verse & chorus / 主歌副歌", "Structure: verse and chorus, the chorus lifting the song.", (),
     "Contrast & Duality"),
    ("A-B-A return / 三段回归", "Structure: A-B-A, the opening idea returns at the end.", ("A-B-A",),
     "Resolution & Return"),
    ("Mirror form / 镜像回文", "Structure: a mirror form that retraces its steps.", ("Mirror form (palindromic)",),
     "Resolution & Return"),
    ("Circular reprise / 循环再现", "Structure: a circular reprise that loops back to its start.",
     ("Circular reprise",), "Resolution & Return"),
    ("Descend & dissolve / 下沉消散", "Structure: descends and dissolves into quiet.", ("Descent and dissolve",),
     "Resolution & Return"),
    ("Crescendo to silence / 渐强归寂", "Structure: a crescendo that breaks off into silence.",
     ("Crescendo to silence",), "Resolution & Return"),
    ("Steady loop bed / 平稳铺底", "Structure: a steady, even bed without big changes.", (), "Build & Evolve"),
)
# 乐器：(标签, 提示模板句, 迁移用的关键字（旧子项里出现就算）, 旧类别)
INSTRUMENT_ITEMS = (
    ("Chinese traditional / 中国民乐",
     "Leading instruments: Chinese traditional instruments (guzheng, erhu, pipa, dizi, sheng, yangqin).",
     ("Chinese Instruments",), "Traditional"),
    ("Guqin & xiao / 古琴洞箫", "Leading instruments: guqin and xiao flute, sparse and scholarly.",
     ("guqin", "xiao"), "Traditional"),
    ("Suona & gongs / 唢呐锣鼓", "Leading instruments: suona with gongs and drums, festive Chinese folk.",
     ("suona",), "Traditional"),
    ("Japanese traditional / 日本传统", "Leading instruments: koto, shakuhachi, shamisen, taiko and biwa.",
     ("Japanese",), "Traditional"),
    ("Korean traditional / 韩国传统", "Leading instruments: gayageum, daegeum, haegeum and janggu.",
     ("Korean",), "Traditional"),
    ("Mongolian & Tibetan / 蒙古藏地", "Leading instruments: morin khuur, yatga, dungchen and damaru.",
     ("Mongolian", "Tibetan"), "Traditional"),
    ("Indian classical / 印度古典", "Leading instruments: sitar, tabla, bansuri and shehnai.", ("Indian",),
     "Traditional"),
    ("Southeast Asian / 东南亚", "Leading instruments: gamelan, angklung, khaen and ranat.",
     ("Indonesian", "Thai", "Li ethnic", "Polynesian"), "Traditional"),
    ("Arabic & Middle Eastern / 阿拉伯中东", "Leading instruments: oud, qanun, ney, riq and darbuka.",
     ("Arabic", "Daf and Tombak", "bazaar"), "Traditional"),
    ("Persian & Turkish / 波斯土耳其", "Leading instruments: santur, tar, kamancheh, saz and kanun.",
     ("Persian", "Turkish", "Central Asian", "Santur or Qanun"), "Traditional"),
    ("Ancient Hebrew / 古希伯来", "Leading instruments: kinnor, nevel, tof and shofar.", ("Hebrew",), "Traditional"),
    ("Celtic & European folk / 欧洲民间", "Leading instruments: harp, bodhrán, uilleann pipes and hurdy-gurdy.",
     ("Celtic", "Western European"), "Traditional"),
    ("Russian & Eastern Europe / 俄罗斯东欧", "Leading instruments: balalaika, domra, cimbalom and pan flute.",
     ("Russian", "Eastern European"), "Traditional"),
    ("African / 非洲", "Leading instruments: kora, djembe, balafon and mbira.", ("African",), "Traditional"),
    ("Latin & Andean / 拉美安第斯", "Leading instruments: panpipes, charango, quena and berimbau.",
     ("Andean", "Brazilian", "Caribbean", "Native American"), "Traditional"),
    ("Solo piano / 钢琴独奏", "Leading instruments: solo piano, reverberant and sparse.", ("Piano (reverberant",),
     "Piano leading"),
    ("Piano & strings / 钢琴弦乐", "Leading instruments: piano with warm strings and acoustic guitar.",
     ("Strings layered with Piano", "Piano and Pads"), "String leading"),
    ("Violin & strings / 小提琴弦乐", "Leading instruments: violin over layered string sections.",
     ("Violin (layered", "Viola", "Violin duet"), "String leading"),
    ("Cello & low strings / 大提琴低音", "Leading instruments: cello and contrabass, deep and emotional.",
     ("Cello",), "String leading"),
    ("Full orchestra / 管弦全奏", "Leading instruments: full orchestra with heavy percussion and brass.",
     ("Full String Ensemble", "Heavy percussion", "Trumpet calls"), "String leading"),
    ("Acoustic guitar & percussion / 木吉他打击", "Leading instruments: acoustic guitar with light percussion.",
     ("Acoustic Guitar, Piano, Light Percussion",), "String leading"),
    ("Flutes & woodwinds / 笛箫木管", "Leading instruments: flute, clarinet and ney weaving over soft pads.",
     ("Ney flute weaving", "Clarinet", "Woodwinds blending"), "Woodwind leading"),
    ("Percussion-led / 打击乐主导", "Leading instruments: hand drums, marimba and frame drums in front.",
     ("Marimba", "Percussion mixed"), "Percussion leading"),
    ("Ambient pads & synth / 氛围合成", "Leading instruments: ambient pads and synth drones.",
     ("Synth Drones", "Ambient Pads"), "Electric leading"),
    ("Electric guitar & synth / 电吉他合成", "Leading instruments: electric guitar with piano, synth and light percussion.",
     ("Electric",), "Electric leading"),
)

_ITEMS = {"melody": MELODY_ITEMS, "rhythm": RHYTHM_ITEMS, "structure": STRUCTURE_ITEMS,
          "instruments": INSTRUMENT_ITEMS}
LISTS = {"mood": [i[0] for i in MOOD_ITEMS]}
LISTS.update({k: [i[0] for i in v] for k, v in _ITEMS.items()})
# 每一项固定的一句提示（sfx_music.PROMPT_MAP 用）
SENTENCES = {"mood": {i[0]: i[2] for i in MOOD_ITEMS}}
SENTENCES.update({k: {i[0]: i[1] for i in v} for k, v in _ITEMS.items()})
MOOD_BASE = {i[0]: i[1] for i in MOOD_ITEMS}
GROUP_OF = {k: {i[0]: i[3] for i in v} for k, v in _ITEMS.items()}  # 合并项 → 旧类别（结构的歌词段落用）

_FALLBACK_CONTENT = {
    "Love Story": "Romance, affection, heartbreak, Falling in love", "Friendship": "Celebrate bonds & loyalty",
    "Inspirational": "Motivate, encourage, uplift, Overcoming struggles",
    "Patriotic / Ceremonial": "Loyalty to homeland, Cultural rites, Weddings",
    "Prayer / Hymn / Psalm": "Meditation, Spiritual focus, Ritual chants",
    "Lively Interactions": "Driving, syncopated rhythm for lively interactions",
    "Allegorical": "Symbolic, metaphorical meaning Hidden message",
    "Ballad": "Lyrical narrative, Romantic or tragic story"}

_cache = {}


def options(reload: bool = False) -> dict:
    """{"content": [...], "content_desc": {...}, "mood"/"melody"/"rhythm"/"structure"/"instruments": [标签…]}。
    内容先读 config_prompt.SUNO_CONTENT（旧工具同一份表），读不到用简表；合并后的列表是本模块的固定表。"""
    if _cache and not reload:
        return _cache
    content, origin = dict(_FALLBACK_CONTENT), "fallback"
    try:
        import config_prompt as cp

        content, origin = dict(cp.SUNO_CONTENT), "config_prompt"
    except Exception:  # noqa: BLE001  测试机没有 config_prompt 的依赖
        pass
    _cache.clear()
    _cache.update({"content": list(content.keys()),
                   "content_desc": {k: re.sub(r"\s+", " ", str(v)).strip() for k, v in content.items()},
                   "origin": origin})
    _cache.update({k: list(v) for k, v in LISTS.items()})
    return _cache


def values_for(key: str, data: dict | None = None, opts: dict | None = None) -> list:
    o = opts or options()
    return list(o.get(key) or []) if key in CHOICE_KEYS else []


def english(label: str) -> str:
    """「Build & Evolve / 递进层叠」→「Build & Evolve」（拼提示用英文那半）。"""
    s = str(label or "").strip()
    parts = [p.strip() for p in s.split(" / ")]
    if len(parts) == 2 and re.search(r"[\u4e00-\u9fff]", parts[1]) and not re.search(r"[\u4e00-\u9fff]", parts[0]):
        return parts[0]
    return s


def chinese(label: str) -> str:
    s = str(label or "").strip()
    parts = [p.strip() for p in s.split(" / ")]
    return parts[-1] if len(parts) == 2 and re.search(r"[\u4e00-\u9fff]", parts[1]) else s


def _key(s: str) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", str(s or "").lower())


def match_exact(value, candidates) -> str:
    """t485u: 只认整个标签、或「/」任一半、或括号前那半（不分大小写、不管标点）。认不出返回 ''。"""
    v = str(value or "").strip()
    cands = [str(c) for c in candidates or []]
    if not v or not cands:
        return ""
    if v in cands:
        return v
    kv = _key(v)
    if not kv:
        return ""
    for c in cands:
        if _key(c) == kv:
            return c
    for c in cands:
        heads = [c.split(" (")[0]] + [p for p in c.split(" / ")]
        if any(_key(h) == kv for h in heads if _key(h)):
            return c
    return ""


def match(value, candidates) -> str:
    """Strata / 手改的值对到选项表：完全一样 → 不分大小写 → 括号前 / 「/」任一半 → 前缀包含。认不出返回 ''。"""
    hit = match_exact(value, candidates)
    if hit:
        return hit
    v = str(value or "").strip()
    kv = _key(v)
    if len(kv) < 4:
        return ""
    for c in [str(c) for c in candidates or []]:
        kc = _key(c)
        if kc.startswith(kv) or kv.startswith(_key(c.split(" (")[0]) or "\0"):
            return c
    return ""


def _moods() -> dict:
    from utility import sfx_music_config as cfg

    return cfg.MOODS


def _mood_key(word) -> str:
    try:
        from utility import sfx_music_config as cfg

        return cfg.mood_key(word)
    except Exception:  # noqa: BLE001
        w = str(word or "").strip().lower()
        return w if w in _moods() else ""


def mood_base(value) -> str:
    """t485u: 合并后的气氛标签（或分析 dict）→ 基本气氛键（配乐表 / BPM / 气氛发展用）。旧的基本键原样返回。"""
    if isinstance(value, dict):
        value = value.get("mood")
    label = match_exact(value, LISTS["mood"])
    if label:
        return MOOD_BASE[label]
    return _mood_key(value) or "calm"


def migrate_mood(mood="", secondary="", atmosphere="") -> str:
    """t485u: 旧的 气氛 / 副气氛 / 氛围 → 最接近的合并后气氛。已经是合并后的标签就原样返回。"""
    label = match_exact(mood, LISTS["mood"])
    if label:
        return label
    base = _mood_key(mood)
    sec = _mood_key(secondary)
    atm = _key(atmosphere)
    best, score = "", -1
    for lab, b, _s, tags in MOOD_ITEMS:
        n = 0
        if base and b == base:
            n += 4
        if sec and sec in tags:  # 副气氛比氛围更能区分
            n += 3
        if atm and atm in {_key(t) for t in tags}:
            n += 2
        if n > score:
            best, score = lab, n
    return best if score > 0 else ""


def migrate_choice(key: str, value="", style="") -> str:
    """t485u: 旧的两级 X / X_style → 合并后的 X。先按子项（X-）找，再按类别（X）找第一项；都认不出返回 ''。"""
    items = _ITEMS[key]
    labels = [i[0] for i in items]
    for raw in (value, style):
        hit = match_exact(raw, labels)
        if hit:
            return hit
    if style:
        ks = _key(style)
        for lab, _s, olds, _g in items:
            if any(_key(o) == ks for o in olds):
                return lab
        for lab, _s, olds, _g in items:  # 乐器：长名字里出现关键字就算
            if any(_key(o) and (_key(o) in ks) for o in olds):
                return lab
    if value:
        cat = _key(english(value))
        for lab, _s, _o, group in items:
            if cat and _key(group) == cat:
                return lab
        return match(value, labels)
    return ""


# 基本气氛 → 默认（内容、旋律、律动、结构）；值都是合并后的标签的英文那半
MOOD_DEFAULTS = {
    "calm": ("Ballad", "Ambient drone", "Serene ambient pulse", "Layer by layer"),
    "bright": ("Inspirational", "Flowing arpeggios", "Folk fingerpick flow", "Layer by layer"),
    "joyful": ("Lively Interactions", "Ascending expressive", "Modern folk groove", "Rising arc"),
    "lively": ("Lively Interactions", "Hummable theme", "Pop groove 4/4", "Alternating pulse"),
    "playful": ("Lively Interactions", "Playful staccato", "Vintage swing shuffle", "Call & response"),
    "romantic": ("Love Story", "Lyrical & emotional", "Ballad heartbeat", "Layer by layer"),
    "sad": ("Ballad", "Descending lament", "Slow waltz 3/4", "Descend & dissolve"),
    "nostalgic": ("Ballad", "Lyrical & emotional", "Slow waltz 3/4", "A-B-A return"),
    "solemn": ("Prayer / Hymn / Psalm", "Chant-like", "Frame-drum procession", "A-B-A return"),
    "heroic": ("Patriotic / Ceremonial", "Epic cinematic theme", "Orchestral march", "Rising arc"),
    "mysterious": ("Allegorical", "Modal mystic", "Dreamy triplet float", "Alternating pulse"),
    "tense": ("Allegorical", "Fragmented tension", "Cinematic undercurrent", "Major-minor contrast"),
    "dangerous": ("Allegorical", "Fragmented tension", "Taiko & war drums", "Major-minor contrast"),
    "horror": ("Allegorical", "Ambient drone", "Drone & frame drum", "Descend & dissolve"),
}
REGION_INSTRUMENTS = {"china": "Chinese traditional", "japan": "Japanese traditional",
                      "middle_east": "Arabic & Middle Eastern", "western": "Violin & strings",
                      "generic": "Solo piano"}
REGION_LANGUAGE = {"china": "Chinese (Mandarin)", "japan": "Japanese", "middle_east": "Arabic", "western": "English",
                   "generic": "English"}

_ANIMAL_WORDS = ("bird", "horse", "hoof", "hooves", "dog", "bark", "rooster", "cock", "crow", "cicada", "insect",
                 "frog", "cow", "sheep", "goat", "wolf", "howl", "neigh", "chirp", "owl", "duck", "goose", "cat",
                 "鸟", "马", "狗", "鸡", "蝉", "虫", "蛙", "牛", "羊", "狼", "猫", "鸭", "鹅")


def is_animal_cue(cue: str) -> bool:
    c = str(cue or "").lower()
    return any(w in c for w in _ANIMAL_WORDS)


_TYPE_ALIAS = {"ambient": TYPE_AMBIENT, "environment": TYPE_AMBIENT, "environmental": TYPE_AMBIENT,
               "sfx": TYPE_AMBIENT, "ambient_sfx": TYPE_AMBIENT, "sound_effects": TYPE_AMBIENT,
               "animal": TYPE_AMBIENT, "animals": TYPE_AMBIENT, "animal_sfx": TYPE_AMBIENT, "动物音效": TYPE_AMBIENT,
               "instrumental": TYPE_INSTRUMENTAL, "music": TYPE_INSTRUMENTAL, "纯音乐": TYPE_INSTRUMENTAL,
               "song": TYPE_SONG, "vocal": TYPE_SONG, "vocals": TYPE_SONG, "song_with_vocals": TYPE_SONG,
               "歌曲": TYPE_SONG}


def normalize_type(value, *, fallback=None) -> str:
    """t482u: 类型（单选）。value 可以是一个值、旧的 types 列表、逗号字符串或中文名。
    几个都有时（旧数据）：歌曲优先，其次纯器乐，否则环境音效（动物音效也算环境音效）。认不出就 fallback。"""
    if isinstance(value, str):
        value = re.split(r"[,，;；/+、\s]+", value)
    elif not isinstance(value, (list, tuple, set)):
        value = [value] if value else []
    names = {n: k for k, n in TYPES}
    got = set()
    for v in value or []:
        s = str(v or "").strip()
        k = names.get(s) or _TYPE_ALIAS.get(s) or _TYPE_ALIAS.get(s.lower()) or _TYPE_ALIAS.get(_key(s))
        if k:
            got.add(k)
    for k in (TYPE_SONG, TYPE_INSTRUMENTAL, TYPE_AMBIENT):
        if k in got:
            return k
    return fallback if fallback in TYPE_KEYS else DEFAULT_TYPE


def type_of(data) -> str:
    """分析 JSON 的类型：新的 "type"，没有就迁移旧的 "types"。"""
    d = data if isinstance(data, dict) else {}
    return normalize_type(d.get("type") or d.get("types"))


def guess_type(mood: str, sfx=(), has_dialogue: bool = True) -> str:
    """Strata 没给类型时（关键字粗估）：没有对白或气氛弱 → 环境音效；气氛强 → 纯器乐。不自动选歌曲。
    t485u: 没有强度了，强弱看基本气氛（配置表里的气氛强度）。"""
    base = mood_base(mood)
    level = int((_moods().get(base) or {}).get("intensity") or 3)
    strong = level >= 3 or base in ("horror", "tense", "dangerous", "heroic", "solemn")
    if strong and has_dialogue or level >= 4:
        return TYPE_INSTRUMENTAL
    return TYPE_AMBIENT


def display(key: str, value) -> str:
    """JSON 值 → 下拉框里显示的字（速度「慢 slow」、类型中文名；合并后的选项就是标签本身）。"""
    if key == "tempo":
        zh = dict(TEMPOS).get(str(value or ""))
        return f"{zh} {value}" if zh else str(value or "")
    if key == "type":
        return TYPE_NAMES.get(normalize_type(value), "")
    return str(value or "")


def from_display(key: str, label: str):
    """下拉框里显示的字 → JSON 值（display 的反过来）。"""
    s = str(label or "").strip()
    if key == "tempo":
        last = s.split(" ")[-1]
        return last if last in TEMPO_BPM else s
    if key == "type":
        return normalize_type(s)
    return s


def display_values(key: str, data: dict | None = None, opts: dict | None = None) -> list:
    """某个下拉框的全部选项（显示用的字）。"""
    if key in CHOICE_KEYS:
        return values_for(key, data, opts)
    if key == "tempo":
        return [display(key, k) for k, _z in TEMPOS]
    if key == "vocal_language":
        cur = str((data or {}).get("vocal_language") or "")
        return VOCAL_LANGUAGES + ([cur] if cur and cur not in VOCAL_LANGUAGES else [])
    if key == "type":
        return [n for _k, n in TYPES]
    return []


def default_choices(mood: str, region_key: str = "generic", opts: dict | None = None) -> dict:
    """基本气氛 + 地域 → 每个下拉框的默认值。"""
    o = opts or options()
    base = mood_base(mood)
    content, mel, rhy, struct = MOOD_DEFAULTS.get(base) or MOOD_DEFAULTS["calm"]
    inst = REGION_INSTRUMENTS.get(region_key) or REGION_INSTRUMENTS["generic"]
    out = {"content": match(content, o["content"]) or (o["content"][0] if o["content"] else ""),
           "mood": next(lab for lab, b, *_r in MOOD_ITEMS if b == base) if base in MOOD_BASE.values()
           else LISTS["mood"][0]}
    for key, want in (("melody", mel), ("rhythm", rhy), ("structure", struct), ("instruments", inst)):
        out[key] = match_exact(want, LISTS[key]) or LISTS[key][0]
    return out


def normalize_choices(data: dict, *, mood: str = "", region_key: str = "generic", sfx=(), has_dialogue: bool = True,
                      opts: dict | None = None, guess: bool = False, **_old) -> dict:
    """data（Strata 回的 / 手改的 / 旧记录的 JSON）→ 类型 + 内容 + 5 个合并后的选项 + 语言，都对到选项表；
    缺的、认不出的用默认值。旧记录：mood / secondary_mood / atmosphere → 气氛；X / X_style → X。"""
    o = opts or options()
    data = data if isinstance(data, dict) else {}
    out = {}
    mood_label = migrate_mood(data.get("mood") or mood, data.get("secondary_mood"), data.get("atmosphere"))
    if not mood_label:
        mood_label = default_choices(mood or "calm", region_key, o)["mood"]
    dflt = default_choices(MOOD_BASE[mood_label], region_key, o)
    fb = guess_type(mood_label, sfx, has_dialogue) if guess else DEFAULT_TYPE
    out["type"] = normalize_type(data.get("type") or data.get("types"), fallback=fb)  # t482u: 单选；旧 types 迁移
    out["content"] = match(data.get("content"), o["content"]) or dflt["content"]
    out["mood"] = mood_label
    for key in ("melody", "rhythm", "structure", "instruments"):
        out[key] = migrate_choice(key, data.get(key), data.get(key + "_style")) or dflt[key]
    lang = str(data.get("vocal_language") or "").strip()[:40]
    out["vocal_language"] = lang or REGION_LANGUAGE.get(region_key, "English")
    return out


def set_choice(analysis: dict, key: str, value, opts: dict | None = None) -> dict:
    """窗口里改了一个下拉框 → 改分析 JSON 的对应字段。返回新分析。
    类型单选（key="type"）；气氛改了，气氛发展里原来是旧基本气氛的段也换成新的；速度改了 BPM 换成那一档。"""
    a = dict(analysis or {})
    if key in ("type", "types"):
        a.pop("types", None)
        a["type"] = normalize_type(value)
        return a
    if key == "mood":
        old, new = mood_base(a.get("mood")), mood_base(value)
        a["development"] = [dict(d, mood=new) if isinstance(d, dict) and d.get("mood") == old else d
                            for d in a.get("development") or []]
    elif key == "tempo" and value in TEMPO_BPM:
        a["bpm"] = list(TEMPO_BPM[value])
    for k in OLD_KEYS:  # 旧字段不再留
        a.pop(k, None)
    a[key] = value
    return a


def strata_options_text(opts: dict | None = None) -> str:
    """给 Strata 的「可选值」说明，按推理的顺序（类型 → 内容 → 气氛 → 旋律 → 律动 → 速度 → 结构 → 乐器）。
    合并后的选项只给英文那半（回来时按两半都认）。"""
    o = opts or options()
    lines = ["Allowed type (choose exactly one): " + "; ".join(f"{k} = {TYPE_HINTS[k]}" for k in TYPE_KEYS),
             "Allowed content: " + " | ".join(o["content"])]
    for key in ("mood", "melody", "rhythm"):
        lines.append(f"Allowed {key}: " + " | ".join(english(x) for x in o[key]))
    lines.append("Allowed tempo: " + " | ".join(k for k, _z in TEMPOS))
    for key in ("structure", "instruments"):
        lines.append(f"Allowed {key}: " + " | ".join(english(x) for x in o[key]))
    return "\n".join(lines)
