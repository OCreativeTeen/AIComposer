# -*- coding: utf-8 -*-
"""t531u offline tests: same-titled Suno clips are downloaded and attached by clip id."""
import contextlib
import hashlib
import io
import os
import tempfile
import unittest
from unittest import mock

from utility import story_suno as ss
from utility import story_suno_cdp as song
from utility import suno_cdp as base

ID1 = "964926fb-6bcb-4348-8acf-47510ebd6c96"
ID2 = "e506eb8a-77b5-4ebd-bb4d-9a7ca01c14a2"
TITLE = "鬆手之後"


def audio(cid="", marker=b"A"):
    data = b""
    if cid:
        tag = ("https://suno.com/song/" + cid).encode("ascii")
        size = len(tag)
        header = bytes([(size >> 21) & 127, (size >> 14) & 127, (size >> 7) & 127, size & 127])
        data = b"ID3\x04\x00\x00" + header + tag
    return data + marker * 12000


def digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += float(seconds)


class FakePage:
    def __init__(self):
        self.current = ""
        self.opened = []
        self.target = ""
        self.downloads = 0
        self.session_restores = 0
        self.expect_calls = 0
        self.on_confirm = lambda: None


class FakeDownload:
    def __init__(self, content, name=TITLE + ".mp3"):
        self.content = content
        self.suggested_filename = name
        self.saved = []

    def save_as(self, path):
        self.saved.append(path)
        with open(path, "wb") as f:
            f.write(self.content)


class StorySunoDownloadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dl = os.path.join(self.tmp.name, "Downloads")
        os.makedirs(self.dl)
        self.clock = Clock()
        self.page = FakePage()
        self.clips = [
            {"id": ID1, "title": TITLE, "duration": "4:55", "status": "complete"},
            {"id": ID2, "title": TITLE, "duration": "5:00", "status": "complete"},
        ]
        self.contents = {ID1: audio(ID1, b"A"), ID2: audio(ID2, b"B")}
        self.seen_before_next = []

    def write(self, path, content):
        with open(path, "wb") as f:
            f.write(content)

    def read(self, path):
        with open(path, "rb") as f:
            return f.read()

    @contextlib.contextmanager
    def fake_browser(self, cdp=True):
        page = self.page

        def arm(_page, directory):
            if not cdp:
                return None
            page.target = directory
            return object()

        def restore(_session):
            page.session_restores += 1

        def open_menu(_page, cid):
            # Both earlier clips must already have unique names before the next one starts.
            self.seen_before_next.append(sorted(os.listdir(self.dl)))
            page.opened.append(cid)
            page.current = cid
            return True

        def confirm(_page, **_kwargs):
            if not getattr(page, "delay_until_exit", False):
                page.on_confirm()
            return ["Download", "Download"]

        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(base, "arm_chrome_downloads", side_effect=arm))
            stack.enter_context(mock.patch.object(base, "restore_chrome_downloads", side_effect=restore))
            stack.enter_context(mock.patch.object(base, "_open_more_menu", side_effect=open_menu))
            stack.enter_context(mock.patch.object(base, "_menu_download_clicks", side_effect=confirm))
            stack.enter_context(mock.patch.object(base, "_close_menus", return_value=None))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            yield

    def run_downloads(self, clips=None):
        return song.download_story_clips(
            self.page, self.clips if clips is None else clips, self.dl,
            sleep=self.clock.sleep, now=self.clock.now,
        )

    def native_overwrite(self):
        # Chrome uses the same title for both clips, but each clip has its own directory.
        self.write(os.path.join(self.page.target, TITLE + ".mp3"), self.contents[self.page.current])

    def install_events(self, emit=True):
        page = self.page
        self.events = []
        test = self

        @contextlib.contextmanager
        def expect_download(timeout=0):
            page.expect_calls += 1
            state = {"download": None}
            old = page.on_confirm

            def confirm():
                if emit:
                    state["download"] = FakeDownload(test.contents[page.current])
                    test.events.append(state["download"])
                else:
                    old()

            page.on_confirm = confirm
            try:
                yield type("Info", (), {})()
                if state["download"] is None:
                    raise TimeoutError("no download event")
            finally:
                page.on_confirm = old

        class Manager:
            def __init__(self, timeout=0):
                self.timeout = timeout

            def __enter__(self):
                self.inner = expect_download(self.timeout)
                self.info = self.inner.__enter__()
                return self.info

            def __exit__(self, *args):
                result = self.inner.__exit__(*args)
                if args[0] is None:
                    self.info.value = test.events[-1]
                return result

        page.expect_download = Manager

    def test_native_chrome_same_titles_saved_separately_and_attached(self):
        existing = os.path.join(self.dl, TITLE + ".mp3")
        self.write(existing, b"user file" * 2000)
        self.page.on_confirm = self.native_overwrite
        targets = []
        original = self.page.on_confirm

        def record():
            targets.append(self.page.target)
            original()

        self.page.on_confirm = record
        with self.fake_browser(cdp=True):
            out = self.run_downloads()

        self.assertEqual(self.page.opened, [ID1, ID2])
        self.assertEqual(len(set(targets)), 2)
        self.assertEqual([c["id"] for c in out], [ID1, ID2])
        self.assertIn(ID1, os.path.basename(out[0]["path"]))
        self.assertIn(ID2, os.path.basename(out[1]["path"]))
        self.assertIn(os.path.basename(out[0]["path"]), self.seen_before_next[1])
        self.assertEqual(self.read(existing), b"user file" * 2000)
        self.assertEqual(self.page.session_restores, 2)
        self.assertFalse([n for n in os.listdir(self.dl) if os.path.isdir(os.path.join(self.dl, n))])

        story = {"title": TITLE}
        channel = os.path.join(self.tmp.name, "channel")
        attached = ss.attach_suno_clips_to_story(story, out, title=TITLE, channel_path=channel)
        expected = [
            os.path.abspath(os.path.join(channel, "Download", "media", f"{TITLE}_{i}.mp3"))
            for i in (1, 2)
        ]
        self.assertEqual([c["path"] for c in attached], expected)
        self.assertEqual([(c["id"], c["path"]) for c in story["suno_music"]["clips"]],
                         list(zip([ID1, ID2], expected)))
        self.assertEqual(story["suno_music"]["audio_files"], expected)
        self.assertEqual([self.read(p) for p in expected], [self.contents[ID1], self.contents[ID2]])

    def test_playwright_events_same_suggested_name_save_by_clip_id(self):
        self.install_events(emit=True)
        with self.fake_browser(cdp=False):
            out = self.run_downloads()
        self.assertEqual(self.page.expect_calls, 2)
        self.assertEqual(len(self.events), 2)
        self.assertNotEqual(self.events[0].saved, self.events[1].saved)
        for clip in out:
            self.assertIn(clip["id"], os.path.basename(clip["path"]))
            self.assertEqual(self.read(clip["path"]), self.contents[clip["id"]])

    def test_folder_fallback_ignores_old_files_and_accepts_chrome_suffix(self):
        old = os.path.join(self.dl, TITLE + ".mp3")
        self.write(old, audio("", b"O"))

        def numbered():
            name = TITLE + f" ({self.page.downloads + 1}).mp3"
            self.page.downloads += 1
            self.write(os.path.join(self.dl, name), self.contents[self.page.current])

        self.contents = {ID1: audio("", b"A"), ID2: audio("", b"B")}
        self.page.on_confirm = numbered
        self.install_events(emit=False)
        with self.fake_browser(cdp=False):
            out = self.run_downloads()
        self.assertEqual([self.read(c["path"]) for c in out], [self.contents[ID1], self.contents[ID2]])
        self.assertEqual(self.read(old), audio("", b"O"))
        self.assertEqual(
            sorted(os.listdir(self.dl)),
            sorted([TITLE + ".mp3", os.path.basename(out[0]["path"]), os.path.basename(out[1]["path"])]),
        )

    def test_no_new_download_does_not_reuse_existing_file(self):
        self.write(os.path.join(self.dl, TITLE + ".mp3"), self.contents[ID1])
        self.install_events(emit=False)
        self.page.on_confirm = lambda: None
        with self.fake_browser(cdp=False):
            with self.assertRaisesRegex(RuntimeError, "没有下载下来"):
                song.download_story_clip(
                    self.page, self.clips[0], self.dl, timeout_s=2,
                    sleep=self.clock.sleep, now=self.clock.now,
                )
        self.assertEqual(os.listdir(self.dl), [TITLE + ".mp3"])

    def test_claimed_file_is_not_accepted(self):
        path = os.path.join(self.dl, TITLE + ".mp3")
        self.write(path, audio("", b"A"))
        got = song._story_wait_audio(
            self.dl, {}, ID2, TITLE, TITLE, 0, self.clock.sleep, self.clock.now,
            claimed={os.path.normcase(os.path.abspath(path))},
        )
        self.assertEqual(got, "")

    def test_identical_content_raises_and_nothing_is_attached(self):
        self.contents = {ID1: audio("", b"X"), ID2: audio("", b"X")}
        self.page.on_confirm = self.native_overwrite
        with self.fake_browser(cdp=True):
            with self.assertRaisesRegex(RuntimeError, "内容重复"):
                self.run_downloads()

        paths = []
        for i, cid in enumerate([ID1, ID2]):
            p = os.path.join(self.tmp.name, f"dup{i}.mp3")
            self.write(p, audio("", b"X"))
            paths.append({"id": cid, "title": TITLE, "path": p})
        story = {"title": TITLE}
        channel = os.path.join(self.tmp.name, "channel")
        with self.assertRaisesRegex(RuntimeError, "内容重复"):
            ss.attach_suno_clips_to_story(story, paths, title=TITLE, channel_path=channel)
        self.assertNotIn("suno_music", story)
        self.assertFalse(os.path.exists(os.path.join(channel, "Download", "media")))

    def test_wrong_embedded_clip_id_is_rejected(self):
        self.contents[ID1] = audio(ID2, b"B")
        self.page.on_confirm = self.native_overwrite
        with self.fake_browser(cdp=True):
            with self.assertRaisesRegex(RuntimeError, "对不上"):
                song.download_story_clip(
                    self.page, self.clips[0], self.dl, timeout_s=2,
                    sleep=self.clock.sleep, now=self.clock.now,
                )
        self.assertEqual(os.listdir(self.dl), [])
        self.assertEqual(self.page.session_restores, 1)

    def test_empty_playwright_download_uses_folder_fallback(self):
        page = self.page
        test = self

        @contextlib.contextmanager
        def expect_download(timeout=0):
            info = type("Info", (), {})()
            yield info
            info.value = FakeDownload(b"")

        page.expect_download = expect_download
        page.on_confirm = lambda: test.write(
            os.path.join(test.dl, TITLE + ".mp3"), test.contents[page.current]
        )
        with self.fake_browser(cdp=False):
            out = self.run_downloads(self.clips[:1])
        self.assertEqual(self.read(out[0]["path"]), self.contents[ID1])

    def test_repeat_download_does_not_overwrite_previous_unique_file(self):
        self.page.on_confirm = self.native_overwrite
        with self.fake_browser(cdp=True):
            first = self.run_downloads(self.clips[:1])[0]["path"]
            second = self.run_downloads(self.clips[:1])[0]["path"]
        self.assertNotEqual(first, second)
        self.assertEqual(digest(first), digest(second))

    def test_generation_returns_matching_clip_ids(self):
        self.page.on_confirm = self.native_overwrite
        with self.fake_browser(cdp=True), \
             mock.patch.object(song, "_wait_song_ready"), \
             mock.patch.object(song, "select_advanced_mode"), \
             mock.patch.object(song, "fill_advanced_fields", return_value={}), \
             mock.patch.object(song, "_check_page_errors"), \
             mock.patch.object(song, "wait_list_loaded", return_value=[]), \
             mock.patch.object(song, "click_create"), \
             mock.patch.object(song, "wait_new_clips", return_value=self.clips):
            result = song.generate_song_on_page(
                self.page, style="folk", instrumental=True, title=TITLE, dest_dir=self.dl,
                sleep=self.clock.sleep, now=self.clock.now,
            )
        self.assertEqual([c["id"] for c in result["clips"]], [ID1, ID2])
        for c in result["clips"]:
            self.assertEqual(c["url"], f"https://suno.com/song/{c['id']}")
            self.assertEqual(song.embedded_clip_ids(c["path"]), {c["id"]})


if __name__ == "__main__":
    unittest.main()
