"""Freesound 音效库：分类过滤、文件名、留下的路径。不访问网络。"""
import os
import tempfile
import unittest
from unittest.mock import patch

from utility.freesound_library import (
    FreesoundError,
    assign_refine,
    assign_small,
    collapse_small,
    fits_big,
    match_library_folder,
    rehome_folder,
    credit_text,
    download,
    filter_text,
    keep,
    kept_ids,
    kept_names,
    deleted_ids,
    known_ids,
    purge_small_folder,
    purge_sounds,
    load_catalog,
    mark_deleted,
    preview_mp3,
    refine_assignments,
    relocate_sound,
    remember,
    safe_name,
    search_request,
    sounds_from_response,
)


class FilterTest(unittest.TestCase):
    def test_quotes_names_that_contain_spaces(self):
        text = filter_text("Sound effects", "Human sounds and actions")
        self.assertEqual(text, 'category:"Sound effects" subcategory:"Human sounds and actions"')

    def test_open_search_has_no_filter(self):
        self.assertEqual(filter_text("", ""), "")

    def test_request_uses_the_word_and_the_category(self):
        request = search_request("secret-token", "cough", "Sound effects", "Human sounds and actions", 2)
        url = request.full_url
        self.assertIn("query=cough", url)
        self.assertIn("page=2", url)
        self.assertIn("token=secret-token", url)
        self.assertIn("Human+sounds+and+actions", url)


class FileNameTest(unittest.TestCase):
    def test_preview_prefers_the_clearer_mp3(self):
        sound = {"previews": {"preview-lq-mp3": "low", "preview-hq-mp3": "high"}}
        self.assertEqual(preview_mp3(sound), "high")
        self.assertEqual(preview_mp3({"previews": {"preview-lq-mp3": "low"}}), "low")
        self.assertEqual(preview_mp3({}), "")

    def test_illegal_characters_do_not_enter_the_file_name(self):
        self.assertEqual(safe_name('bird: call / night?'), "bird call night")

    def test_keep_writes_mp3_and_credit_under_the_category(self):
        sound = {
            "id": 42,
            "name": "Rain on roof",
            "username": "ada",
            "license": "Attribution",
            "previews": {"preview-hq-mp3": "https://example.test/rain.mp3"},
        }
        mp3_name, note_name = kept_names(sound)
        self.assertEqual(mp3_name, "42_Rain on roof.mp3")
        with tempfile.TemporaryDirectory() as folder:
            cache = os.path.join(folder, "_试听")
            os.makedirs(cache)
            with open(os.path.join(cache, "42.mp3"), "wb") as handle:
                handle.write(b"audio")
            with patch("utility.freesound_library.cache_preview", return_value=os.path.join(cache, "42.mp3")):
                dest = keep(folder, sound, "风声雨声水声")
            self.assertTrue(dest.endswith(os.path.join("风声雨声水声", mp3_name)))
            with open(dest, "rb") as handle:
                self.assertEqual(handle.read(), b"audio")
            note = os.path.join(os.path.dirname(dest), note_name)
            with open(note, encoding="utf-8") as handle:
                text = handle.read()
            self.assertIn("ada", text)
            self.assertIn("Attribution", text)
            self.assertIn("https://freesound.org/people/ada/sounds/42/", text)
            self.assertIn("Rain on roof", credit_text(sound))


class SmallCategoryTest(unittest.TestCase):
    def test_uses_an_existing_name_and_stops_getting_finer(self):
        existing = ["风", "雨", "水", "火", "雷", "浪", "冰", "其他"]
        self.assertEqual(assign_small("风", existing), "风")
        self.assertEqual(assign_small("小类：雨", existing), "雨")
        self.assertEqual(assign_small("沙漠里的微风", existing), "风")
        self.assertEqual(assign_small("钟声", existing), "其他")
        self.assertEqual(assign_small("鸟叫", ["鸟"]), "鸟")
        self.assertEqual(assign_small("马蹄", ["鸟"]), "马蹄")
        self.assertEqual(assign_small("", ["鸟"]), "其他")

    def test_rehome_splits_birds_voice_and_machines(self):
        self.assertEqual(rehome_folder("动物", "鸡"), ("鸟类", "鸡"))
        self.assertEqual(rehome_folder("动物", "犬"), ("其他动物", "犬"))
        self.assertEqual(rehome_folder("风声雨声水声", "人声"), ("人声", "人声"))
        self.assertEqual(rehome_folder("风声雨声水声", "机械声"), ("机器引擎", "机械声"))
        self.assertEqual(rehome_folder("风声雨声水声", "水声"), ("风声雨声水声", "水声"))
        self.assertEqual(rehome_folder("咳嗽脚步人声", "咳嗽"), ("人的环境音", "咳嗽"))
        self.assertEqual(rehome_folder("咳嗽脚步人声", "笑声"), ("人声", "笑声"))
        self.assertEqual(rehome_folder("咳嗽脚步人声", "脚步声"), ("人的环境音", "脚步声"))
        self.assertEqual(rehome_folder("车船飞机", "飞机引擎"), ("机器引擎", "飞机"))
        self.assertEqual(rehome_folder("车船飞机", "汽车"), ("机器引擎", "车船"))
        self.assertEqual(rehome_folder("屋里器物", "金属摩擦"), ("室内", "金属摩擦"))
        self.assertEqual(rehome_folder("室内环境", "环境音"), ("室内", "环境音"))
        self.assertEqual(rehome_folder("自然环境", "海鸥"), ("鸟类", "海鸥"))
        self.assertEqual(rehome_folder("自然环境", "森林环境"), ("自然环境", "森林环境"))
        folded = collapse_small([("其他动物", "狼")] * 4 + [("其他动物", "牛")] * 5)
        self.assertEqual(folded[:4], [("其他动物", "其他")] * 4)
        self.assertEqual(folded[4:], [("其他动物", "牛")] * 5)

    def test_match_library_folder_uses_existing_names(self):
        menu = {"鸟类": ["夜莺叫", "其他"], "其他动物": ["马", "其他"], "自然环境": ["森林环境", "其他"]}
        self.assertEqual(match_library_folder("鸟类 / 夜莺叫", menu), ("鸟类", "夜莺叫"))
        self.assertEqual(match_library_folder("其他动物 / 马", menu), ("其他动物", "马"))
        self.assertEqual(match_library_folder("自然环境 / 没有这个", menu), ("自然环境", "其他"))

    def test_download_keeps_birds_and_voice_apart(self):
        self.assertTrue(fits_big("鸟类", {"name": "rooster crowing", "tags": [], "description": ""}))
        self.assertFalse(fits_big("鸟类", {"name": "dog bark", "tags": [], "description": ""}))
        self.assertTrue(fits_big("其他动物", {"name": "dog bark", "tags": [], "description": ""}))
        self.assertTrue(fits_big("人声", {"name": "whisper conversation", "tags": [], "description": ""}))
        self.assertFalse(fits_big("人声", {"name": "footsteps on snow", "tags": [], "description": ""}))
        self.assertTrue(fits_big("人的环境音", {"name": "footsteps on snow", "tags": [], "description": ""}))

    def test_refine_splits_other_and_keeps_a_finer_name(self):
        existing = ["鸡", "猫", "其他"]
        self.assertEqual(assign_refine("鸡叫", existing, "其他"), "鸡")
        self.assertEqual(assign_refine("鸭", existing, "其他"), "鸭")
        self.assertEqual(assign_refine("家猫", ["猫"], "猫"), "家猫")
        plan = refine_assignments("7 鸡\n8 鸭\n9 其他\n10 不是编号", [7, 8, 9], existing, "其他")
        self.assertEqual(plan[7], "鸡")
        self.assertEqual(plan[8], "鸭")
        self.assertNotIn(9, plan)
        self.assertNotIn(10, plan)

    def test_relocate_moves_the_file_and_keeps_deleted(self):
        with tempfile.TemporaryDirectory() as folder:
            old = os.path.join(folder, "动物", "其他")
            os.makedirs(old)
            mp3 = os.path.join(old, "7_Duck.mp3")
            note = os.path.join(old, "7_Duck.txt")
            with open(mp3, "wb") as handle:
                handle.write(b"duck")
            with open(note, "w", encoding="utf-8") as handle:
                handle.write("duck\n")
            catalog = {
                "sounds": {
                    "7": {
                        "name": "Duck",
                        "big": "动物",
                        "small": "其他",
                        "file": os.path.join("动物", "其他", "7_Duck.mp3"),
                        "deleted": True,
                    }
                },
                "page": {},
            }
            dest = relocate_sound(folder, catalog, 7, "动物", "鸭")
            self.assertTrue(dest.endswith(os.path.join("动物", "鸭", "7_Duck.mp3")))
            self.assertTrue(os.path.isfile(dest))
            self.assertTrue(os.path.isfile(dest[:-4] + ".txt"))
            self.assertFalse(os.path.isdir(old))
            self.assertTrue(catalog["sounds"]["7"]["deleted"])
            self.assertEqual(catalog["sounds"]["7"]["small"], "鸭")
            self.assertEqual(catalog["sounds"]["7"]["origin_big"], "动物")
            self.assertEqual(catalog["sounds"]["7"]["origin_small"], "其他")
            self.assertNotIn("manual", catalog["sounds"]["7"])

    def test_manual_drop_keeps_the_original_category(self):
        with tempfile.TemporaryDirectory() as folder:
            old = os.path.join(folder, "动物", "鸡")
            os.makedirs(old)
            mp3 = os.path.join(old, "7_Cock.mp3")
            with open(mp3, "wb") as handle:
                handle.write(b"cock")
            catalog = {
                "sounds": {
                    "7": {
                        "name": "Cock",
                        "big": "动物",
                        "small": "鸡",
                        "file": os.path.join("动物", "鸡", "7_Cock.mp3"),
                        "origin_big": "动物",
                        "origin_small": "鸡",
                    }
                },
                "page": {},
            }
            sound = {"id": 7, "name": "Cock", "username": "ada", "license": "Attribution"}
            dest = relocate_sound(folder, catalog, 7, "动物", "鸟", manual=True)
            self.assertTrue(dest.endswith(os.path.join("动物", "鸟", "7_Cock.mp3")))
            self.assertTrue(catalog["sounds"]["7"]["manual"])
            self.assertEqual(catalog["sounds"]["7"]["origin_small"], "鸡")
            self.assertEqual(catalog["sounds"]["7"]["small"], "鸟")
            again = relocate_sound(folder, catalog, 7, "自然环境", "林", manual=True)
            self.assertTrue(again.endswith(os.path.join("自然环境", "林", "7_Cock.mp3")))
            self.assertEqual(catalog["sounds"]["7"]["origin_big"], "动物")
            self.assertEqual(catalog["sounds"]["7"]["origin_small"], "鸡")
            self.assertEqual(catalog["sounds"]["7"]["big"], "自然环境")
            remember(folder, catalog, sound, "动物", "鸡", mp3)
            self.assertEqual(catalog["sounds"]["7"]["big"], "自然环境")
            self.assertEqual(catalog["sounds"]["7"]["small"], "林")
            self.assertEqual(catalog["sounds"]["7"]["origin_big"], "动物")
            self.assertIn(7, known_ids(folder, catalog))

    def test_keep_puts_the_file_in_the_small_folder_and_records_it(self):
        sound = {
            "id": 7,
            "name": "Soft rain",
            "username": "ada",
            "license": "Attribution",
            "previews": {"preview-hq-mp3": "https://example.test/rain.mp3"},
        }
        with tempfile.TemporaryDirectory() as folder:
            cache = os.path.join(folder, "_试听", "7.mp3")
            os.makedirs(os.path.dirname(cache))
            with open(cache, "wb") as handle:
                handle.write(b"rain")
            with patch("utility.freesound_library.cache_preview", return_value=cache):
                dest = keep(folder, sound, "风声雨声水声", "雨")
            self.assertTrue(dest.endswith(os.path.join("风声雨声水声", "雨", "7_Soft rain.mp3")))
            self.assertEqual(kept_ids(folder), {7})
            catalog = {"sounds": {}, "page": {}}
            remember(folder, catalog, sound, "风声雨声水声", "雨", dest)
            loaded = load_catalog(folder)
            self.assertEqual(loaded["sounds"]["7"]["small"], "雨")
            with open(os.path.join(folder, "_目录.txt"), encoding="utf-8") as handle:
                self.assertIn("Soft rain", handle.read())


class _Chunks:
    def __init__(self, payload: bytes):
        self.left = payload

    def read(self, size: int) -> bytes:
        chunk = self.left[:size]
        self.left = self.left[size:]
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> bool:
        return False


class DownloadLimitTest(unittest.TestCase):
    def test_a_small_file_is_written(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = os.path.join(folder, "a.mp3")
            with patch("utility.freesound_library.urllib.request.urlopen", return_value=_Chunks(b"x" * 50)):
                download("https://example.test/a.mp3", dest, max_bytes=100, max_seconds=5)
            with open(dest, "rb") as handle:
                self.assertEqual(handle.read(), b"x" * 50)

    def test_a_huge_file_is_dropped_so_the_next_one_can_start(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = os.path.join(folder, "a.mp3")
            with patch("utility.freesound_library.urllib.request.urlopen", return_value=_Chunks(b"x" * 300)):
                with self.assertRaises(FreesoundError):
                    download("https://example.test/a.mp3", dest, max_bytes=100, max_seconds=5)
            self.assertFalse(os.path.exists(dest))
            self.assertFalse(os.path.exists(dest + ".part"))

    def test_mark_deleted_keeps_the_file_and_the_flag(self):
        sound = {
            "id": 7,
            "name": "Soft rain",
            "username": "ada",
            "license": "Attribution",
            "previews": {"preview-hq-mp3": "https://example.test/rain.mp3"},
        }
        with tempfile.TemporaryDirectory() as folder:
            cache = os.path.join(folder, "_试听", "7.mp3")
            os.makedirs(os.path.dirname(cache))
            with open(cache, "wb") as handle:
                handle.write(b"rain")
            with patch("utility.freesound_library.cache_preview", return_value=cache):
                dest = keep(folder, sound, "风声雨声水声", "雨")
            catalog = {"sounds": {}, "page": {}}
            remember(folder, catalog, sound, "风声雨声水声", "雨", dest)
            mark_deleted(folder, catalog, 7)
            self.assertTrue(os.path.isfile(dest))
            loaded = load_catalog(folder)
            self.assertTrue(loaded["sounds"]["7"]["deleted"])
            self.assertEqual(loaded["sounds"]["7"]["file"], catalog["sounds"]["7"]["file"])
            self.assertEqual(deleted_ids(loaded), {7})
            self.assertIn(7, known_ids(folder, loaded))
            with open(os.path.join(folder, "_目录.txt"), encoding="utf-8") as handle:
                self.assertIn("deleted", handle.read())
            remember(folder, catalog, sound, "风声雨声水声", "雨", dest)
            self.assertTrue(load_catalog(folder)["sounds"]["7"]["deleted"])

    def test_purge_removes_the_file_and_blocks_a_new_download(self):
        with tempfile.TemporaryDirectory() as folder:
            small = os.path.join(folder, "风声雨声水声", "其他")
            os.makedirs(small)
            mp3 = os.path.join(small, "7_Rain.mp3")
            note = os.path.join(small, "7_Rain.txt")
            with open(mp3, "wb") as handle:
                handle.write(b"rain")
            with open(note, "w", encoding="utf-8") as handle:
                handle.write("rain\n")
            catalog = {"sounds": {"7": {"name": "Rain", "big": "风声雨声水声", "small": "其他", "file": "x"}}, "page": {}, "skip": {}}
            self.assertEqual(purge_sounds(folder, catalog, [mp3]), 1)
            self.assertFalse(os.path.isfile(mp3))
            self.assertFalse(os.path.isfile(note))
            self.assertNotIn("7", catalog["sounds"])
            self.assertEqual(catalog["skip"]["7"], "用户删除")
            self.assertIn(7, known_ids(folder, catalog))
            self.assertEqual(purge_small_folder(folder, catalog, "风声雨声水声", "其他"), 0)
            self.assertFalse(os.path.isdir(small))

    def test_skipped_ids_are_not_downloaded_again(self):
        with tempfile.TemporaryDirectory() as folder:
            catalog = {"sounds": {}, "page": {}, "skip": {"9": "太长", "10": "这一条下太久，先跳过。"}}
            self.assertIn(9, known_ids(folder, catalog))
            self.assertNotIn(10, known_ids(folder, catalog))


class ResponseTest(unittest.TestCase):
    def test_count_and_rows(self):
        rows, count = sounds_from_response({"count": 3, "results": [{"id": 1}, "nope", {"id": 2}]})
        self.assertEqual(count, 3)
        self.assertEqual([row["id"] for row in rows], [1, 2])


if __name__ == "__main__":
    unittest.main()
