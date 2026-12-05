"""A finished Grok video must count as done even when the prompt contains "5%"."""
import unittest

from utility.grok_cdp import IMAGINE_VIDEO_STATE_JS, _video_result_ready

SRC = (
    "https://assets.grok.com/users/u/generated/ea12d4d6/"
    "generated_video.mp4?cache=1"
)


def _done(**over):
    st = {"src": SRC, "ready": True, "duration": 10.04, "vw": 1280, "progress": True}
    st.update(over)
    return st


class VideoReadyTest(unittest.TestCase):
    def test_finished_mp4_is_done_even_if_prompt_says_percent(self):
        self.assertTrue(_video_result_ready(_done(), {"src": ""}))

    def test_same_src_as_before_submit_is_not_done(self):
        self.assertFalse(_video_result_ready(_done(progress=False), {"src": SRC}))

    def test_unfinished_video_with_progress_is_not_done(self):
        st = _done(src="blob:https://grok.com/abc", progress=True)
        self.assertFalse(_video_result_ready(st, {"src": ""}))

    def test_playable_new_src_without_progress_is_done(self):
        st = _done(src="https://assets.grok.com/clip.mp4", progress=False)
        self.assertTrue(_video_result_ready(st, {"src": ""}))

    def test_state_js_does_not_read_the_whole_page(self):
        self.assertNotIn("|| document.body", IMAGINE_VIDEO_STATE_JS)
        self.assertIn("chat-input", IMAGINE_VIDEO_STATE_JS)


if __name__ == "__main__":
    unittest.main()
