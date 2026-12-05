"""The Imagine wait must accept the Dec 2026 post page.

That page shows a finished /generated/ image and has no drop-ui, no Thumbnail
buttons, and no 复制图像 + 下载 row. The old check stayed on 「等待生成图片」.
"""
import unittest

from utility.grok_cdp import IMAGINE_STATE_JS, _imagine_result_ready

GEN = "https://assets.grok.com/users/u/generated/442af99e/image.jpg"


class ImagineReadyTest(unittest.TestCase):
    def test_new_page_without_action_row_is_done(self):
        st = {
            "src": GEN,
            "nw": 1792,
            "complete": True,
            "progress": False,
            "actionRow": False,
            "thumbCount": 0,
        }
        self.assertTrue(_imagine_result_ready(st, set()))

    def test_same_url_as_the_input_is_not_done(self):
        st = {"src": GEN, "nw": 1792, "complete": True, "progress": False, "actionRow": False, "thumbCount": 0}
        self.assertFalse(_imagine_result_ready(st, {GEN}))

    def test_progress_spinner_is_not_done(self):
        st = {"src": GEN, "nw": 1792, "complete": True, "progress": True, "actionRow": False, "thumbCount": 0}
        self.assertFalse(_imagine_result_ready(st, set()))

    def test_old_ui_input_canvas_is_not_done(self):
        st = {
            "src": "https://assets.grok.com/users/u/post/content",
            "nw": 1024,
            "complete": True,
            "progress": False,
            "actionRow": True,
            "thumbCount": 1,
        }
        self.assertFalse(_imagine_result_ready(st, set(), min_thumbs=1))

    def test_old_ui_new_thumbnail_with_action_row_is_done(self):
        st = {
            "src": "https://assets.grok.com/users/u/post/content",
            "nw": 1024,
            "complete": True,
            "progress": False,
            "actionRow": True,
            "thumbCount": 2,
        }
        self.assertTrue(_imagine_result_ready(st, set(), min_thumbs=1))

    def test_state_js_reads_generated_image_outside_drop_ui(self):
        self.assertIn("/generated/", IMAGINE_STATE_JS)
        self.assertIn("drop-ui", IMAGINE_STATE_JS)
        self.assertNotIn("document.body", IMAGINE_STATE_JS)


if __name__ == "__main__":
    unittest.main()
