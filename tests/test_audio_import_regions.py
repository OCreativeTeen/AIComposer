"""导入音频：静音之外的有声段。"""
import os
import tempfile
import unittest

from gui.audio_import_dialog import (
    lyric_grain,
    load_split_record,
    phrases_from_words,
    regions_from_lyrics,
    regions_from_silences,
    regions_in_window,
    save_split_record,
)


class RegionsFromSilencesTest(unittest.TestCase):
    def test_pauses_become_separate_pieces(self):
        regions = regions_from_silences(10.0, [(2.0, 2.5), (6.0, 6.4)])
        self.assertEqual(regions, [(0.0, 2.0), (2.5, 6.0), (6.4, 10.0)])

    def test_no_pause_is_one_piece(self):
        self.assertEqual(regions_from_silences(8.0, []), [(0.0, 8.0)])

    def test_short_blip_is_dropped(self):
        regions = regions_from_silences(5.0, [(0.1, 4.8)])
        self.assertEqual(regions, [(0.0, 5.0)])

    def test_silence_split_stays_inside_the_selection(self):
        regions = regions_in_window(10.0, 20.0, [(12.0, 12.6), (16.0, 16.5)])
        self.assertEqual(regions, [(10.0, 12.0), (12.6, 16.0), (16.5, 20.0)])

    def test_short_gaps_stay_inside_the_lyric_lines(self):
        regions = regions_from_lyrics(0.0, 10.0, [
            {"start": 1.0, "end": 2.0, "text": "第一句"},
            {"start": 2.1, "end": 3.0, "text": "还是这一句"},
            {"start": 6.0, "end": 7.0, "text": "第二句"},
        ])
        self.assertEqual(regions, [
            (0.0, 2.0, "歌词"),
            (2.0, 3.0, "歌词"),
            (3.0, 10.0, "歌词"),
        ])

    def test_bridge_only_when_accompaniment_is_at_least_ten_seconds(self):
        regions = regions_from_lyrics(0.0, 40.0, [
            {"start": 2.0, "end": 5.0, "text": "第一句"},
            {"start": 20.0, "end": 24.0, "text": "第二句"},
        ])
        self.assertEqual(regions, [
            (0.0, 5.0, "歌词"),
            (5.0, 20.0, "过门"),
            (20.0, 24.0, "歌词"),
            (24.0, 40.0, "过门"),
        ])

    def test_no_lyrics_keeps_the_whole_selection(self):
        self.assertEqual(regions_from_lyrics(2.0, 5.0, []), [(2.0, 5.0, "")])

    def test_touching_lyric_lines_stay_separate(self):
        regions = regions_from_lyrics(0.0, 30.0, [
            {"start": 0.0, "end": 10.0, "text": "第一句"},
            {"start": 10.0, "end": 20.0, "text": "第二句"},
            {"start": 20.0, "end": 25.0, "text": "第三句"},
        ])
        self.assertEqual(regions, [
            (0.0, 10.0, "歌词"),
            (10.0, 20.0, "歌词"),
            (20.0, 30.0, "歌词"),
        ])

    def test_pause_splits_words_into_lines(self):
        words = [
            {"word": "这", "start": 0.0, "end": 0.3},
            {"word": "一", "start": 0.3, "end": 0.6},
            {"word": "场", "start": 0.6, "end": 0.9},
            {"word": "大", "start": 1.6, "end": 1.9},
            {"word": "梦", "start": 1.9, "end": 2.2},
        ]
        phrases = phrases_from_words(words, pause=0.45, max_len=8.0, min_len=0.5)
        self.assertEqual([item["text"] for item in phrases], ["这一场", "大梦"])

    def test_long_phrase_is_cut_by_max_length(self):
        words = [{"word": "字", "start": i * 0.5, "end": i * 0.5 + 0.4} for i in range(30)]
        coarse = phrases_from_words(words, **{k: lyric_grain(0)[k] for k in ("pause", "max_len", "min_len", "soft")})
        fine = phrases_from_words(words, **{k: lyric_grain(2)[k] for k in ("pause", "max_len", "min_len", "soft")})
        self.assertGreater(len(fine), len(coarse))
        self.assertGreater(len(coarse), 1)

    def test_split_record_comes_back_for_the_same_file(self):
        with tempfile.TemporaryDirectory() as folder:
            src = os.path.join(folder, "song.mp3")
            with open(src, "wb") as handle:
                handle.write(b"audio-bytes")
            pieces = [
                {"start": 0.0, "end": 8.0, "label": "歌词", "depth": 1, "on": True},
                {"start": 8.0, "end": 20.0, "label": "过门", "depth": 1, "on": False},
            ]
            save_split_record(folder, src, 20.0, pieces)
            written = os.path.join(folder, "song_yrecord.json")
            self.assertTrue(os.path.isfile(written))
            loaded = load_split_record(folder, src, 20.0)
            self.assertEqual(loaded, pieces)
            with open(src, "wb") as handle:
                handle.write(b"audio-bytes-changed")
            self.assertIsNone(load_split_record(folder, src, 20.0))


if __name__ == "__main__":
    unittest.main()
