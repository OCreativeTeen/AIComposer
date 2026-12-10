"""t356u: separate ComfyUI (MOSS / QN) image-edit prompts + negatives; Grok/Gemini prompts unchanged (offline)."""
from __future__ import annotations

import hashlib
import importlib
import json
import os
import sys
import tempfile
import types
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.test_video_speaker_semantics import _install_stubs  # noqa: E402

_install_stubs()


def _imp(name):
    """Import with throwaway stubs for heavy optional deps (rembg, dotenv, …)."""
    for _ in range(40):
        try:
            return importlib.import_module(name)
        except ModuleNotFoundError as e:
            miss = e.name
            if not miss or miss in sys.modules or miss.split(".")[0] in ("utility", "config", "config_prompt", "gui"):
                raise
            m = types.ModuleType(miss)
            m.__path__ = []
            m.__getattr__ = (lambda attr: (_ for _ in ()).throw(AttributeError(attr)) if attr.startswith("__")
                             else (lambda *a, **k: None))
            sys.modules[miss] = m
    raise RuntimeError("too many stubs")


cp = _imp("config_prompt")


def _load_sd_image_processor():
    """Load utility/sd_image_processor.py under a private name with temporary stubs (llm_api, rembg, config
    attributes), then put sys.modules back so other test modules see exactly what they saw before."""
    import importlib.util

    import utility  # noqa: F401

    saved = dict(sys.modules)
    base_cfg = sys.modules.get("config")

    class _Cfg(types.ModuleType):
        def __getattr__(self, name):
            if name.startswith("__"):
                raise AttributeError(name)
            return getattr(base_cfg, name, "") if base_cfg is not None else ""

    try:
        sys.modules["config"] = _Cfg("config")
        for name in ("utility.llm_api", "rembg"):
            if name not in sys.modules:
                m = types.ModuleType(name)
                m.remove = lambda *a, **k: None
                sys.modules[name] = m
        spec = importlib.util.spec_from_file_location("utility._t356u_sd_image_processor",
                                                      str(ROOT / "utility" / "sd_image_processor.py"))
        mod = importlib.util.module_from_spec(spec)
        mod.__package__ = "utility"
        for _ in range(20):
            try:
                spec.loader.exec_module(mod)
                break
            except ModuleNotFoundError as e:
                if not e.name or e.name in sys.modules or e.name.split(".")[0] in ("utility", "config_prompt"):
                    raise
                sys.modules[e.name] = types.ModuleType(e.name)
        return mod
    finally:
        for k in list(sys.modules):
            if k not in saved:
                del sys.modules[k]
        sys.modules.update(saved)


sdp = _load_sd_image_processor()
from utility import cover_panels  # noqa: E402

COVER = str(ROOT / "covers" / "cover1.png")
COVER3 = str(ROOT / "covers" / "cover3.png")
ROWS = [
    {"label": "人物1", "role": "person", "name": "woman/mature/chinese/封氏", "image": "/p/a.png", "image_no": 2},
    {"label": "人物2", "role": "person", "name": "man/youth/chinese/贾雨村", "image": "/p/b.png", "image_no": 3},
    {"label": "人物3", "role": "person", "name": "man/elder/chinese/甄士隐", "image": "/p/c.png", "image_no": 4},
    {"label": "人物4", "role": "person", "name": "girl/child/chinese/英莲", "image": "", "image_no": 0},
]
SCENE = {"caption": "雨夜狂奔", "visual": "雨夜的街上，封氏撑伞追赶贾雨村，甄士隐站在门口。",
         "speaking": "<1> 等一等！ <2> 我不回头了。", "actor": "人物1:woman/mature/chinese/封氏"}


def grok_gemini_cases() -> list:
    """Every Grok / Gemini image-edit prompt builder touched by 图片修改, over a spread of options."""
    out = []
    for k in (1, 2, 4):
        for cap in ("keep", "erase", "keywords", "express"):
            for keep in (True, False):
                for ex in (True, False):
                    out.append(cp.build_step_image_clipbody(
                        k, visual_style="水彩", keep_style=keep, caption=cap, extract_only=ex,
                        fyi="多一点雨" if k == 2 else "", scene_caption="标题" if not ex else "",
                        scene_visual="画面" if not ex else "", main_character="封氏" if not ex else ""))
    for text in ("keep", "erase", "keywords", "express"):
        out.append(cp.build_cast_fix_prompt(SCENE, ROWS[:3], visual_style="水彩", fyi="主角换人", text=text))
    out.append(cp.build_cast_fix_prompt({}, ROWS[:1]))
    for mode in ("keep", "podcast", "story_speak", "story_act"):
        for text in ("keep", "erase", "keywords", "express"):
            prompt, _ = cp.build_picture_content_edit_prompt(
                SCENE, ROWS[:2], content_mode=mode, text=text, visual_style="水彩",
                fyi="把天空改成黄昏" if mode == "keep" else "",
            )
            out.append(prompt)
    out.append(cp.output_aspect_line("1920x1080") + "|" + cp.output_aspect_line("1080x1920"))
    out.append(cp.scene_cast_lock_line([SCENE], True, where="picture"))
    return out


# sha256 of "\n<<>>\n".join(grok_gemini_cases()).
# t373u: intentionally re-taken — every Grok / Gemini image-edit prompt now starts with the
# "ART STYLE LOCK (rule 1, most important):" line, and the people-extract wording keeps the picture's art style.
# (Before t373u: ba6d90e4d3be804a2cc4deae8aac0f0e307e8a8cdd81fca6ebf5517c64a68ec2, unchanged since pre-t356u.)
# (Before t280: 24d15f7b4f36112f4f554b2189cbee219b678e0dcb62ae40301abbe876ed04b8; t280 only rewords the ``Actors`` field
#  description for the new actor format: ``H <look>`` = 讲员, no 人物N labels.)
# (Before t281: a278196cbf3a83d95a9fe4b9afda9eb713abfad6c80e5e37fdd349630743dee6; t281 only renames the reference-portrait
#  people: ``人物1 = 封氏`` / ``人物1 (封氏)`` -> ``woman/mature/chinese/封氏 (actor position 1)``, 讲员 -> ``H <look>``.)
# The former keep/restyle/extract cases now use the four picture-content modes.
# Picture edit: a listed portrait matches one person by importance and does not delete the others.
GROK_GEMINI_DIGEST = "0636108ae5dbe58e3902e6a22c4d339a85bcfad728e84c9d473d3b412ed3d0b0"


def _body(prompt: str) -> str:
    """t373u: the prompt without its leading ART STYLE LOCK line (asserts the lock really is first)."""
    first, _, rest = prompt.partition("\n")
    assert first.startswith((cp.IMAGE_STYLE_LOCK_PREFIX, cp.UPSCALE_RESTORE_PREFIX)), first[:80]  # t377u: upscale
    return rest.lstrip("\n")


class GrokGeminiUnchangedTest(unittest.TestCase):
    def test_grok_gemini_prompts_byte_identical(self):
        got = hashlib.sha256("\n<<>>\n".join(grok_gemini_cases()).encode("utf-8")).hexdigest()
        self.assertEqual(got, GROK_GEMINI_DIGEST)

    def test_only_moss_qn_are_comfy(self):
        self.assertEqual(cp.comfy_backend("grok"), "")
        self.assertEqual(cp.comfy_backend("gemini"), "")
        self.assertEqual(cp.comfy_backend(""), "")
        self.assertEqual(cp.comfy_backend("MOSS"), "moss")
        self.assertEqual(cp.comfy_backend("qn"), "qn")

    def test_dialog_comfy_branches_are_gated(self):
        src = (ROOT / "gui" / "picture_prompt_dialog.py").read_text(encoding="utf-8")
        self.assertIn("comfy = config_prompt.comfy_backend(backend)", src)
        for call in ("build_comfy_cover_step_prompt", "build_picture_content_edit_prompt"):
            self.assertEqual(src.count(call + "("), 1, call)
        # every use of the comfy helpers sits under an ``if comfy`` guard
        self.assertEqual(src.count("_comfy_step_job(step_no") + src.count("_comfy_step_job(k,"), 2)
        self.assertGreaterEqual(src.count("if comfy:"), 4)
        # t461u: portrait extraction moved to the actor window (提取肖像), still Grok-only
        self.assertNotIn("def _run_portrait_extract", src)
        act = (ROOT / "gui" / "workflow" / "wf_actors.py").read_text(encoding="utf-8")
        run = act[act.index("def extract_portrait()"):act.index("def paste(")]
        self.assertNotIn("comfy", run)
        self.assertIn('fixed_backend="grok"', run)


class CoverPanelLayoutTest(unittest.TestCase):
    def test_cover1_is_four_columns(self):
        lay = cover_panels.detect_panel_layout(COVER)
        self.assertEqual((lay["layout"], lay["count"]), ("columns", 4))
        self.assertEqual(cover_panels.detect_panel_layout(COVER, 4)["layout"], "columns")

    def test_irregular_cover_is_unknown(self):
        self.assertEqual(cover_panels.detect_panel_layout(COVER3)["layout"], "")

    def test_crop_second_panel(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as d:
            prep = cover_panels.prepare_cover_step_input(COVER, 2, out_dir=d)
            self.assertTrue(prep["cropped"])
            with Image.open(prep["image"]) as im:
                w, h = im.size
            self.assertEqual(h, 2752)
            self.assertTrue(360 <= w <= 410, w)  # one quarter of 1536

    def test_rows_and_out_of_range(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "rows.png")
            im = Image.new("RGB", (900, 1200), (250, 250, 250))
            for i, c in enumerate(((200, 30, 30), (30, 200, 30), (30, 30, 200))):
                im.paste(c, (0, i * 400, 900, (i + 1) * 400))
            im.save(p)
            lay = cover_panels.detect_panel_layout(p)
            self.assertEqual((lay["layout"], lay["count"]), ("rows", 3))
            self.assertLessEqual(abs(cover_panels.panel_box(lay, 3)[1] - 800), 8)
            self.assertIsNone(cover_panels.panel_box(lay, 4))
            self.assertEqual(cover_panels.prepare_cover_step_input(p, 5, out_dir=d)["cropped"], False)


class ComfyPromptTest(unittest.TestCase):
    def test_cover_step_cropped_moss_vs_qn(self):
        m, mn = cp.build_comfy_cover_step_prompt(2, backend="moss", layout="columns", count=4, cropped=True,
                                                 caption="erase", size=(1360, 768), scene_caption="雨夜狂奔")
        q, qn = cp.build_comfy_cover_step_prompt(2, backend="qn", layout="columns", count=4, cropped=True,
                                                 caption="erase", size=(1360, 768), scene_caption="雨夜狂奔")
        self.assertTrue(_body(m).startswith("image 1 is one panel cut out"))
        self.assertTrue(_body(q).startswith("Picture 1 is one panel cut out"))
        self.assertIn("wide 16:9 landscape", m)
        self.assertIn('title "雨夜狂奔"', m)
        self.assertEqual(mn, qn)
        for neg in ("collage", "split screen", "text", "watermark", "deformed face"):
            self.assertIn(neg, mn)
        self.assertNotIn("Do not", m)

    def test_cover_step_position_words(self):
        cols, _ = cp.build_comfy_cover_step_prompt(2, layout="columns", count=4)
        rows, _ = cp.build_comfy_cover_step_prompt(3, layout="rows", count=5)
        unk, _ = cp.build_comfy_cover_step_prompt(2)
        self.assertIn("side by side, read from left to right", cols)
        self.assertIn("2nd panel from the left (panel 2 of 4)", cols)
        self.assertIn("stacked from top to bottom", rows)
        self.assertIn("3rd panel from the top", rows)
        self.assertIn("reading order (left to right, then top to bottom)", unk)
        self.assertNotIn("counting from the top", cols)

    def test_cover_caption_keep_allows_text(self):
        pos, neg = cp.build_comfy_cover_step_prompt(2, cropped=True, caption="keep")
        self.assertIn("short title once, as a single caption line", pos)
        self.assertIn("duplicate title", neg)
        self.assertNotIn("letters", neg)
        pos, neg = cp.build_comfy_cover_step_prompt(2, cropped=True, caption="keywords")
        self.assertIn("key words", pos)
        self.assertNotIn("letters", neg)
        self.assertIn("speech bubble", neg)

    def test_cast_rows_respect_slot_limits(self):
        m_rows, m_paths = cp.comfy_cast_rows(ROWS, "moss")
        q_rows, q_paths = cp.comfy_cast_rows(ROWS, "qn")
        self.assertEqual(m_paths, ["/p/a.png", "/p/b.png", "/p/c.png"])
        self.assertEqual(q_paths, ["/p/a.png", "/p/b.png"])
        self.assertEqual([r["image_no"] for r in q_rows], [2, 3, 0, 0])
        pos, neg = cp.build_comfy_cast_fix_prompt(SCENE, q_rows, backend="qn", text="erase")
        self.assertIn("exactly 4 people", pos)
        self.assertIn("Picture 2 shows 封氏 (woman, mature, chinese)", pos)
        self.assertIn("Picture 3 shows 贾雨村", pos)
        self.assertIn("甄士隐 (man, elder, chinese) has no reference picture", pos)
        self.assertNotIn("Picture 4", pos)
        self.assertIn("extra people", neg)
        m_pos, _ = cp.build_comfy_cast_fix_prompt(SCENE, m_rows, backend="moss")
        self.assertIn("image 4 shows 甄士隐", m_pos)

    def test_general_edit_variants(self):
        pos, neg = cp.build_picture_content_edit_prompt(
            SCENE, [], backend="moss", content_mode="keep", text="keep", fyi="把天空改成黄昏",
            visual_style="水彩",
        )
        self.assertTrue(pos.startswith("把天空改成黄昏"))
        self.assertIn("Redraw image 1 in the project visual style", pos)
        self.assertIn("Keep the original content of image 1", pos)
        self.assertIn("extra people", neg)
        self.assertNotIn("caption", neg)

        pos, _ = cp.build_picture_content_edit_prompt(
            SCENE, [], backend="qn", content_mode="story_act", text="erase", visual_style="水彩",
        )
        self.assertIn("Redraw Picture 1 in the project visual style", pos)
        self.assertIn("Scene visual context: 雨夜的街上", pos)
        self.assertNotIn("Story_Scene_Content", pos)
        self.assertNotIn("Picture_choices", pos)

    def test_qwen_realistic_restyle_uses_full_sampling(self):
        workflow = json.loads((ROOT / "workflow" / "qwen_edit_3ref_api.json").read_text(encoding="utf-8"))
        prompt, negative = cp.build_picture_content_edit_prompt(
            SCENE, [], content_mode="keep", visual_style="写实 (Realistic)",
            scene_style="梦幻 (Dream)", text="erase", backend="qn",
        )
        self.assertIn("full-color photorealistic scene", prompt)
        self.assertIn("Scene style / 场景风格: Dream", prompt)
        self.assertIn("pencil sketch", negative)
        graph = sdp.build_qwen_edit_prompt(
            workflow, base_name="sketch.png", ref_names=[], prompt=prompt, seed=1,
            negative=negative, width=1360, height=768, quality_restyle=True,
        )
        sampler = graph["37"]["inputs"]
        self.assertEqual((sampler["steps"], sampler["cfg"], sampler["denoise"]), (20, 2.5, 1.0))
        self.assertEqual(graph["66"]["inputs"]["model"], ["30", 0])
        self.assertFalse(any(node["class_type"] == "LoraLoaderModelOnly" for node in graph.values()))
        self.assertEqual(graph[sampler["latent_image"][0]]["class_type"], "EmptySD3LatentImage")
        self.assertEqual(graph["39"]["inputs"]["image1"], ["117", 0])
        self.assertEqual(graph["8"]["inputs"]["image"], "sketch.png")
        self.assertEqual(graph["36"]["inputs"]["prompt"], negative)
        self.assertEqual(workflow["37"]["inputs"]["steps"], 4)
        self.assertIn("31", workflow)

    def test_canvas_size(self):
        self.assertEqual(cp.comfy_canvas_size("1920x1080"), (1360, 768))
        self.assertEqual(cp.comfy_canvas_size("1080x1920"), (768, 1360))
        self.assertEqual(cp.comfy_canvas_size(""), ())


class ComfyWorkflowTest(unittest.TestCase):
    def _qwf(self):
        with open(sdp.QN_EDIT_API_WORKFLOW, encoding="utf-8-sig") as f:
            return json.load(f)

    def test_qwen_canvas_override(self):
        wf = sdp.build_qwen_edit_prompt(self._qwf(), base_name="b.png", ref_names=[], prompt="p", seed=1,
                                        negative="n", width=1360, height=768, base_size=(1920, 1080))
        ks = sdp._one_node(wf, "KSampler")
        lat = wf[ks]["inputs"]["latent_image"][0]
        self.assertEqual(wf[lat]["class_type"], "EmptySD3LatentImage")
        self.assertEqual((wf[lat]["inputs"]["width"], wf[lat]["inputs"]["height"]), (1360, 768))
        self.assertFalse(sdp._find_nodes(wf, "VAEEncode"))
        self.assertEqual(wf["36"]["inputs"]["prompt"], "n")
        # the base still feeds the encoder as the reference picture, scaled to the canvas pixel count
        self.assertEqual(wf["39"]["inputs"]["image1"], ["117", 0])
        self.assertEqual(wf["117"]["class_type"], "ImageScaleToTotalPixels")
        self.assertEqual(wf["117"]["inputs"]["image"], ["8", 0])
        self.assertEqual(wf["117"]["inputs"]["resolution_steps"], 16)
        self.assertAlmostEqual(wf["117"]["inputs"]["megapixels"], 1360 * 768 / 1048576.0, places=3)

    def test_qwen_tall_crop_keeps_kontext_scale(self):
        wf = sdp.build_qwen_edit_prompt(self._qwf(), base_name="b.png", ref_names=[], prompt="p", seed=1,
                                        width=1360, height=768, base_size=(384, 2752))
        ks = sdp._one_node(wf, "KSampler")
        self.assertEqual(wf[wf[ks]["inputs"]["latent_image"][0]]["class_type"], "EmptySD3LatentImage")
        # 2026-12-08: 2511 工作流底图一律 ImageScaleToTotalPixels（保持比例）；比例差很多时保留 1MP，不对齐画布
        self.assertEqual(wf["117"]["class_type"], "ImageScaleToTotalPixels")
        self.assertEqual(wf["117"]["inputs"]["megapixels"], 1.0)
        wf = sdp.build_qwen_edit_prompt(self._qwf(), base_name="b.png", ref_names=[], prompt="p", seed=1,
                                        width=1360, height=768)
        self.assertEqual(wf["117"]["inputs"]["megapixels"], 1.0)

    def test_qwen_default_follows_base(self):
        wf = sdp.build_qwen_edit_prompt(self._qwf(), base_name="b.png", ref_names=[], prompt="p", seed=1)
        ks = sdp._one_node(wf, "KSampler")
        self.assertEqual(wf[wf[ks]["inputs"]["latent_image"][0]]["class_type"], "VAEEncode")
        self.assertEqual(wf["117"]["class_type"], "ImageScaleToTotalPixels")  # 2026-12-08: 不再 1392x752

    def test_fallback_adapt_uses_layout(self):
        grok = cp.output_aspect_line("1920x1080") + "\n\n" + cp.build_step_image_clipbody(
            2, extract_only=True, keep_style=True, caption="erase")
        pos, neg = sdp.adapt_prompt_for_moss_edit(grok, COVER)
        self.assertIn("2nd panel from the left (panel 2 of 4)", pos)
        self.assertNotIn("counting from the top", pos)
        self.assertIn("Remove all writing", pos)
        self.assertIn("collage", neg)
        q, _ = sdp.adapt_prompt_for_qwen_edit(grok, COVER)
        self.assertTrue(_body(q).startswith("Picture 1 is a story cover"))
        pos2, _ = sdp.adapt_prompt_for_moss_edit(grok)
        self.assertIn("reading order", pos2)
        self.assertEqual(sdp._parse_extract_step_prompt(grok)["size"], (1360, 768))

    def test_fallback_crop_and_passthrough(self):
        grok = cp.build_step_image_clipbody(2, extract_only=True)
        pos, neg, img = sdp._adapt_extract_step(grok, COVER, "moss", crop=True)
        self.assertTrue(_body(pos).startswith("image 1 is one panel cut out"))
        self.assertTrue(img.endswith("cover1_panel2of4.png"), img)
        other = "Make the sky orange."
        self.assertEqual(sdp.adapt_prompt_for_moss_edit(other), (other, None))

    def test_generators_accept_comfy_kwargs(self):
        import inspect

        for fn in (sdp.generate_image_moss_edit, sdp.generate_image_qwen_edit):
            params = inspect.signature(fn).parameters
            for name in ("negative", "adapt", "width", "height"):
                self.assertIn(name, params, (fn.__name__, name))


class ComfyViewDownloadTest(unittest.TestCase):
    def test_retries_when_the_connection_drops(self):
        import requests

        calls = {"n": 0}

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def raise_for_status(self):
                return None

            def iter_content(self, _size):
                return [b"png"]

        def get(*_args, **_kwargs):
            calls["n"] += 1
            if calls["n"] < 3:
                raise requests.ConnectionError("reset")
            return Resp()

        with unittest.mock.patch.object(sdp.requests, "get", get), unittest.mock.patch("time.sleep"):
            data = sdp._download_comfy_view("http://acer:8188", {"filename": "out.png"})
        self.assertEqual(data, b"png")
        self.assertEqual(calls["n"], 3)

    def test_same_server_shares_one_lock(self):
        self.assertIs(
            sdp._comfy_server_lock("http://acer:8188"),
            sdp._comfy_server_lock("http://acer:8188/"),
        )


class ComfyDispatchSourceTest(unittest.TestCase):
    def test_batch_workers_and_manual_window_pass_comfy_meta(self):
        flows = (ROOT / "gui" / "workflow" / "wf_prompt_flows.py").read_text(encoding="utf-8")
        # 2026-12-08: qn / seedvr2 / qn_seedvr2 都经 generate_image_comfy 分派（旧 MOSS 不再调用）
        self.assertIn("generate_image_comfy(comfy_b, prompt, list(images), status=scene_status(head),\n"
                      "                                               **comfy_kwargs(job))", flows)
        self.assertIn('extra["comfy_negative"]', flows)
        api = (ROOT / "utility" / "llm_api.py").read_text(encoding="utf-8")
        self.assertIn("generate_image_comfy(comfy_b, prompt, list(image_paths), status=_cli_set_status, **_cf)", api)
        # Grok / Gemini calls in the manual window are untouched
        self.assertIn("img = grok_cdp.make_image(prompt, list(image_paths), status=_cli_set_status)", api)
        self.assertIn("img = gemini_cdp.make_image(prompt, list(image_paths), status=_cli_set_status)", api)


if __name__ == "__main__":
    unittest.main()
