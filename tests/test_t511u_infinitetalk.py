"""t511u offline tests: InfiniteTalk as the second 「视频模型」 option, window chaining, fixed prompts, dispatch."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from PIL import Image

import config
from utility import infinitetalk_video as it
from utility import minimax_dual as mmd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _nodes(wf, cls):
    return [(k, v) for k, v in wf.items() if v.get("class_type") == cls]


class InfiniteTalkConfigTest(unittest.TestCase):
    def test_option_order_and_defaults(self):
        self.assertEqual(
            config.VIDEO_MODEL_OPTIONS,
            (("minimax", "MiniMax H3"), ("infinitetalk", "InfiniteTalk"), ("ltx", "LTX"), ("longcat", "LongCat")),
        )
        self.assertEqual(config.default_video_model("talk"), "ltx")
        for k in ("speak", "bg", "story_link", "story_chain", "story_fit"):
            self.assertEqual(config.default_video_model(k), "minimax")
        self.assertEqual(config.normalize_video_model("infinitetalk", video_kind="bg"), "infinitetalk")
        self.assertEqual(config.normalize_video_model("InfiniteTalk", video_kind="talk"), "infinitetalk")

    def test_routing(self):
        self.assertEqual(mmd.job_video_model({"video_model": "infinitetalk", "video_kind": "talk"}), "infinitetalk")
        self.assertEqual(mmd.job_video_model({}, config.INFINITETALK_SERVER_KEY), "infinitetalk")
        self.assertEqual(mmd.job_video_model({"use_infinitetalk": True}), "infinitetalk")
        self.assertEqual(mmd.job_video_model({"video_kind": "talk"}), "ltx")
        self.assertIn("192.168.1.185", mmd.server_url(config.INFINITETALK_SERVER_KEY))
        self.assertIn("InfiniteTalk", mmd.server_label(config.INFINITETALK_SERVER_KEY))

    def test_dispatch_requires_audio_and_calls_generator(self):
        with mock.patch("utility.infinitetalk_video.generate_infinitetalk_video", return_value="/tmp/it.mp4") as m:
            out = mmd.minimax_generate(
                "p", "img.png", ["img.png"],
                {"video_model": "infinitetalk", "video_kind": "bg", "scene_audio": "a.wav", "orientation": "portrait"},
                dest_dir=tempfile.gettempdir(), backend="minimax_5070ti",
            )
            self.assertEqual(out, "/tmp/it.mp4")
            self.assertEqual(m.call_args.kwargs["video_kind"], "bg")
            self.assertEqual(m.call_args.kwargs["orientation"], "portrait")
        with self.assertRaises(ValueError):
            mmd.minimax_generate("p", "img.png", ["img.png"], {"video_model": "infinitetalk"},
                                 dest_dir=tempfile.gettempdir(), backend="minimax_5070ti")


class InfiniteTalkWindowsTest(unittest.TestCase):
    def test_window_math_matches_tested_run(self):
        # asus-ai tested run: 5.94 s audio -> 149 frames, 2 windows
        p = it.plan_infinitetalk_windows(5.944)
        self.assertEqual((p["target_frames"], p["windows"]), (149, 2))
        self.assertEqual(it.plan_infinitetalk_windows(3.24)["windows"], 1)
        self.assertEqual(it.plan_infinitetalk_windows(3.28)["windows"], 2)
        self.assertEqual(it.plan_infinitetalk_windows(6.12)["windows"], 2)
        self.assertEqual(it.plan_infinitetalk_windows(6.16)["windows"], 3)
        p45 = it.plan_infinitetalk_windows(45.4)
        self.assertEqual(p45["windows"], 16)
        for d in (0.5, 2, 3.24, 5.944, 10, 20, 30, 45.4, 60):
            p = it.plan_infinitetalk_windows(d)
            self.assertGreaterEqual(p["capacity_frames"], p["target_frames"], d)
            if p["windows"] > 1:
                self.assertLess(p["capacity_frames"] - 72, p["target_frames"], d)

    def _check_graph(self, dur):
        p = it.plan_infinitetalk_windows(dur)
        wf = it.build_infinitetalk_workflow(image_name="first_frame.png", audio_name="scene_audio.wav", target_frames=p["target_frames"])
        its = _nodes(wf, "WanInfiniteTalkToVideo")
        self.assertEqual(len(its), p["windows"])
        self.assertNotIn("previous_frames", its[0][1]["inputs"])
        for k, v in its:
            self.assertEqual((v["inputs"]["width"], v["inputs"]["height"]), (832, 480))
            self.assertEqual(v["inputs"]["length"], 81)
            self.assertEqual(v["inputs"]["motion_frame_count"], 9)
            self.assertEqual(v["inputs"]["mode"], "single_speaker")
        for i in range(1, len(its)):
            prev = its[i][1]["inputs"]["previous_frames"]
            self.assertEqual(wf[prev[0]]["class_type"], "ImageBatch" if i > 1 else "VAEDecode")
        trims = [v for _, v in _nodes(wf, "ImageFromBatch") if v["inputs"]["batch_index"] != 0]
        self.assertEqual(len(trims), p["windows"] - 1)
        for v in trims:
            self.assertEqual(v["inputs"]["length"], 72)
            self.assertEqual(wf[v["inputs"]["batch_index"][0]]["class_type"], "WanInfiniteTalkToVideo")
            self.assertEqual(v["inputs"]["batch_index"][1], 4)
        final = [v for _, v in _nodes(wf, "ImageFromBatch") if v["inputs"]["batch_index"] == 0]
        self.assertEqual(len(final), 1)
        self.assertEqual(final[0]["inputs"]["length"], p["target_frames"])
        self.assertEqual(len(_nodes(wf, "PathchSageAttentionKJ")), 1)
        for _, v in _nodes(wf, "BasicScheduler"):
            self.assertEqual(v["inputs"]["steps"], 6)
        vsr = _nodes(wf, "RTXVideoSuperResolution")
        self.assertEqual(len(vsr), 1)
        cv = _nodes(wf, "CreateVideo")[0][1]["inputs"]
        self.assertEqual(cv["images"][0], vsr[0][0])
        aud = _nodes(wf, "LoadAudio")[0][0]
        self.assertEqual(cv["audio"], [aud, 0])
        self.assertEqual(cv["fps"], 25.0)
        return wf

    def test_graphs_for_short_and_long_audio(self):
        for d in (2.0, 5.944, 20.0, 45.4):
            self._check_graph(d)

    def test_saved_workflow_matches_builder(self):
        import json

        with open(os.path.join(ROOT, "workflow", "InfiniteTalk_832x480_6step_Sage_RTX_VSR_1080p_API.json"), encoding="utf-8") as f:
            saved = json.load(f)
        built = self._check_graph(5.944)
        self.assertEqual(saved, built)
        self.assertEqual(len(_nodes(saved, "WanInfiniteTalkToVideo")), 2)

    def test_portrait_dimensions(self):
        self.assertEqual(it.infinitetalk_dimensions("landscape"), (832, 480, 1920, 1080))
        self.assertEqual(it.infinitetalk_dimensions("portrait"), (480, 832, 1080, 1920))
        wf = it.build_infinitetalk_workflow(image_name="first_frame.png", audio_name="scene_audio.wav", target_frames=100,
                                            width=480, height=832, out_w=1080, out_h=1920)
        vsr = _nodes(wf, "RTXVideoSuperResolution")[0][1]["inputs"]
        self.assertEqual((vsr["resize_type.width"], vsr["resize_type.height"]), (1080, 1920))

    def test_drive_audio_keeps_attack_and_slows_release(self):
        import wave
        import numpy as np

        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "src.wav")
            dst = os.path.join(td, "drive.wav")
            rate = 16000
            tone = (0.4 * np.sin(2 * np.pi * 220 * np.arange(rate // 5) / rate)).astype(np.float32)
            samples = np.concatenate([tone, np.zeros(rate // 5, dtype=np.float32)])
            pcm = np.clip(samples * 32767, -32768, 32767).astype(np.int16)
            with wave.open(src, "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(rate)
                wav.writeframes(pcm.tobytes())
            it.smooth_infinitetalk_drive_audio(src, dst)
            with wave.open(dst, "rb") as wav:
                got = np.frombuffer(wav.readframes(wav.getnframes()), dtype=np.int16).astype(np.float32)
            split = len(tone)
            self.assertEqual(len(got), len(samples))
            # 开口这一段仍跟原声，张嘴不会被拖慢。
            self.assertGreater(float(np.max(np.abs(got[200:split - 200]))), 8000)
            # 原声已经静音后，驱动音频还留一小段尾巴，闭嘴就不会一下合上。
            tail = got[split: split + int(rate * 0.06)]
            self.assertGreater(float(np.max(np.abs(tail))), 500)
            self.assertLess(float(np.max(np.abs(got[-200:]))), 200)

    def test_fixed_prompts(self):
        leak = "The others keep their lips closed. <Picture 1> Exact speech: hello"
        import config_prompt

        self.assertEqual(it.build_infinitetalk_prompt_text(leak, video_kind="talk"), it.INFINITETALK_TESTED_PROMPT)
        self.assertEqual(it.INFINITETALK_PROMPT_TALK, it.INFINITETALK_TESTED_PROMPT)
        self.assertEqual(tuple(it.INFINITETALK_BG_KINDS), tuple(config_prompt.VIDEO_BG_KINDS))
        for k in config_prompt.VIDEO_BG_KINDS:
            self.assertEqual(it.build_infinitetalk_prompt_text(leak, video_kind=k), it.INFINITETALK_PROMPT_BG)
        for k in ("speak", "story_link", "story_chain", "story_fit"):
            text = it.build_infinitetalk_prompt_text(leak, video_kind=k)
            self.assertEqual(text, it.INFINITETALK_PROMPT_SPEAK)
            self.assertIn("speaking", text)
            self.assertIn("accurate lip sync", text)
            self.assertNotIn("<Picture 1>", text)
        for k in ("talk", "bg", "speak"):
            self.assertNotIn("lips closed", it.build_infinitetalk_prompt_text(leak, video_kind=k))

    def test_timeout_scales(self):
        self.assertEqual(it.infinitetalk_timeout_seconds(6.0), 2400.0)
        self.assertAlmostEqual(it.infinitetalk_timeout_seconds(45.4), 900 + 120 * 45.4)
        for d in (6.0, 45.4, 90.0):
            self.assertGreaterEqual(it.infinitetalk_timeout_seconds(d), 3 * 38.0 * d)

    def test_generate_uses_full_audio_and_lock(self):
        from utility import ltx25_video as ltx

        with tempfile.TemporaryDirectory() as td:
            img = os.path.join(td, "f.png")
            Image.new("RGB", (64, 36), (1, 2, 3)).save(img)
            aud = os.path.join(td, "a.wav")
            open(aud, "wb").write(b"RIFF")
            seen = {}

            def runner(**kw):
                seen.update(kw)
                seen["locked"] = ltx._ASUS_AI_GPU_LOCK.locked()
                return kw["output_path"]

            with mock.patch.object(ltx, "probe_audio_duration", return_value=45.4):
                it.generate_infinitetalk_video(img, aud, "p", output_path=os.path.join(td, "o.mp4"), job_runner=runner)
            self.assertEqual(seen["plan"]["windows"], 16)
            self.assertTrue(seen["locked"])
            self.assertEqual(len(_nodes(seen["workflow"], "WanInfiniteTalkToVideo")), 16)
            with self.assertRaises(ValueError):
                it.generate_infinitetalk_video(img, "", "p", job_runner=runner)


    def test_generation_and_vsr_are_separate_jobs(self):
        from utility import ltx25_video as ltx

        with tempfile.TemporaryDirectory() as td:
            img = os.path.join(td, "f.png")
            Image.new("RGB", (64, 36), (1, 2, 3)).save(img)
            aud = os.path.join(td, "a.wav")
            with open(aud, "wb") as f:
                f.write(b"RIFF")
            for dur, count in ((5.944, 1), (10.0, 1), (10.04, 2), (45.4, 5)):
                seen = {}

                def runner(**kw):
                    seen.update(kw)
                    return kw["output_path"]

                with mock.patch.object(ltx, "probe_audio_duration", return_value=dur):
                    it.generate_infinitetalk_video(img, aud, "p", output_path=os.path.join(td, "o.mp4"), job_runner=runner)
                gen, chains = seen["workflow"], seen["vsr_workflows"]
                self.assertEqual(_nodes(gen, "RTXVideoSuperResolution"), [])
                self.assertEqual(len(chains), count)
                ranges = []
                for vsr in chains:
                    self.assertEqual(_nodes(vsr, "WanInfiniteTalkToVideo"), [])
                    vsr_nodes = _nodes(vsr, "RTXVideoSuperResolution")
                    self.assertEqual(len(vsr_nodes), 1)
                    v = vsr_nodes[0][1]["inputs"]
                    self.assertEqual((v["resize_type.width"], v["resize_type.height"], v["quality"]), (1920, 1080, "ULTRA"))
                    cv = _nodes(vsr, "CreateVideo")[0][1]["inputs"]
                    self.assertEqual(cv["fps"], 25.0)
                    if count == 1:
                        aud_id = _nodes(vsr, "LoadAudio")[0][0]
                        self.assertEqual(cv["audio"], [aud_id, 0])
                        self.assertEqual(_nodes(vsr, "LoadAudio")[0][1]["inputs"]["audio"], aud)
                        self.assertEqual(_nodes(vsr, "ImageFromBatch"), [])
                    else:
                        self.assertNotIn("audio", cv)
                        self.assertEqual(_nodes(vsr, "LoadAudio"), [])
                        sl = _nodes(vsr, "ImageFromBatch")[0][1]["inputs"]
                        ranges.append((sl["batch_index"], sl["length"]))
                        self.assertLessEqual(sl["length"], 250)
                if count > 1:
                    pos = 0
                    for start, length in ranges:
                        self.assertEqual(start, pos)
                        pos += length
                    self.assertEqual(pos, it.plan_infinitetalk_windows(dur)["target_frames"])


def _ff(*args):
    from utility import ltx25_video as ltx
    return subprocess.run([ltx._ffmpeg_exe(), "-y", "-v", "error", *args], check=True, capture_output=True).stdout


def _probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-count_frames", "-show_entries",
         "stream=codec_type,nb_read_frames,duration,avg_frame_rate", "-of", "json", path],
        check=True, capture_output=True, text=True,
    ).stdout
    return json.loads(out)["streams"]


class InfiniteTalkPipelineTest(unittest.TestCase):
    """Real local ffmpeg on synthetic clips; ComfyUI calls are simulated."""

    def setUp(self):
        from utility import ltx25_video as ltx

        if not shutil.which(ltx._ffmpeg_exe()) or not shutil.which("ffprobe"):
            self.skipTest("ffmpeg/ffprobe not available")
        self.tmp = tempfile.TemporaryDirectory()
        self.td = self.tmp.name
        self.img = os.path.join(self.td, "f.png")
        Image.new("RGB", (64, 36), (1, 2, 3)).save(self.img)
        self.aud = os.path.join(self.td, "a's audio.wav")
        self.out = os.path.join(self.td, "out.mp4")
        self.events = []
        self.uploads = {}
        self.jobs = []
        self.chunks = []

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, frames, fail_at=None):
        from utility import ltx25_video as ltx

        _ff("-f", "lavfi", "-i", f"sine=frequency=440:duration={frames / 25.0}", "-c:a", "pcm_s16le", self.aud)

        def upload(base, path, name):
            self.uploads[name] = path
            if not path.startswith(self.td):
                kept = os.path.join(self.td, "up_" + name)
                shutil.copyfile(path, kept)
                self.uploads[name] = kept
            return name

        def free(base, status=None):
            self.events.append("free")
            return True

        def job(*, comfy_url, workflow, output_path, timeout_s, status=None):
            self.jobs.append(workflow)
            if _nodes(workflow, "WanInfiniteTalkToVideo"):
                self.events.append("gen")
                _ff("-f", "lavfi", "-i", "testsrc2=size=160x90:rate=25", "-frames:v", str(frames),
                    "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", output_path)
                return output_path
            idx = sum(1 for e in self.events if e == "vsr")
            self.events.append("vsr")
            if fail_at is not None and idx == fail_at:
                raise RuntimeError("simulated VSR failure")
            src = self.uploads[workflow["1"]["inputs"]["file"]]
            args = ["-i", src]
            slices = _nodes(workflow, "ImageFromBatch")
            if slices:
                s = slices[0][1]["inputs"]
                a, n = s["batch_index"], s["length"]
                args += ["-vf", f"trim=start_frame={a}:end_frame={a + n},setpts=PTS-STARTPTS"]
            if "5" in workflow:
                args += ["-i", self.uploads[workflow["5"]["inputs"]["audio"]], "-c:a", "aac"]
            _ff(*args, "-r", "25", "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", output_path)
            kept = os.path.join(self.td, f"chunk_{idx}.mp4")
            shutil.copyfile(output_path, kept)
            self.chunks.append(kept)
            return output_path

        with mock.patch.object(ltx, "probe_audio_duration", return_value=frames / 25.0), \
                mock.patch.object(it, "_upload", side_effect=upload), \
                mock.patch.object(it, "free_infinitetalk_models", side_effect=free), \
                mock.patch.object(it, "run_comfy_infinitetalk_job", side_effect=job):
            return it.generate_infinitetalk_video(
                self.img, self.aud, "p", output_path=self.out, status=lambda m: None,
            )

    def _natives(self):
        return [n for n in os.listdir(self.td) if "_native_" in n and n.startswith("infinitetalk_")]

    def test_long_video_chunked_lossless_concat_exact_frames(self):
        self._run(537)
        self.assertEqual(self.events, ["gen", "free", "vsr", "free", "vsr", "free", "vsr", "free"])
        self.assertEqual([it.count_infinitetalk_frames(c) for c in self.chunks], [250, 250, 37])
        streams = _probe(self.out)
        video = [s for s in streams if s["codec_type"] == "video"]
        audio = [s for s in streams if s["codec_type"] == "audio"]
        self.assertEqual(len(video), 1)
        self.assertEqual(len(audio), 1)
        self.assertEqual(int(video[0]["nb_read_frames"]), 537)
        self.assertEqual(video[0]["avg_frame_rate"], "25/1")
        self.assertAlmostEqual(float(video[0]["duration"]), 537 / 25.0, places=3)
        self.assertAlmostEqual(float(audio[0]["duration"]), 537 / 25.0, delta=0.05)

        def hashes(path):
            raw = _ff("-i", path, "-map", "0:v:0", "-f", "framemd5", "-").decode()
            return [line.split(",")[-1].strip() for line in raw.splitlines() if line and not line.startswith("#")]

        # Concatenation copies the encoded video: every decoded frame matches its chunk.
        self.assertEqual(hashes(self.out), [h for c in self.chunks for h in hashes(c)])
        self.assertEqual(self._natives(), [])

    def test_short_video_single_vsr_job(self):
        self._run(50)
        self.assertEqual(self.events, ["gen", "free", "vsr"])
        self.assertEqual(it.count_infinitetalk_frames(self.out), 50)
        self.assertEqual(self._natives(), [])

    def test_vsr_failure_keeps_native_video(self):
        for frames, fail_at in ((50, 0), (537, 1)):
            with self.subTest(frames=frames):
                self.events = []
                with self.assertRaises(RuntimeError) as cm:
                    self._run(frames, fail_at=fail_at)
                self.assertIn("simulated VSR failure", str(cm.exception))
                natives = [os.path.join(self.td, n) for n in os.listdir(self.td)
                           if n.startswith("infinitetalk_") and "_native_" in n]
                self.assertEqual(len(natives), 1)
                self.assertIn(natives[0], str(cm.exception))
                self.assertEqual(it.count_infinitetalk_frames(natives[0]), frames)
                os.remove(natives[0])

    def test_local_split_beyond_imagefrombatch_index_limit(self):
        with mock.patch.object(it, "INFINITETALK_BATCH_INDEX_MAX", 0):
            self._run(270)
        self.assertEqual(it.count_infinitetalk_frames(self.out), 270)
        second = [j for j in self.jobs if _nodes(j, "RTXVideoSuperResolution")][1]
        self.assertEqual(_nodes(second, "ImageFromBatch"), [])
        self.assertEqual([it.count_infinitetalk_frames(c) for c in self.chunks], [250, 20])


class InfiniteTalkHistoryTest(unittest.TestCase):
    def _run(self, entry):
        wf = it.build_infinitetalk_vsr_workflow(video_name="native.mp4", audio_name="a.wav")
        post = mock.Mock(status_code=200)
        post.json.return_value = {"prompt_id": "pid"}
        get = mock.Mock()
        get.json.return_value = {"pid": entry}
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.object(it.requests, "post", return_value=post), \
                mock.patch.object(it.requests, "get", return_value=get) as g, \
                mock.patch.object(it.time, "sleep", side_effect=AssertionError("should not keep polling")), \
                mock.patch("utility.sd_image_processor._download_comfy_view") as dl:
            try:
                it.run_comfy_infinitetalk_job(comfy_url="http://x", workflow=wf,
                                              output_path=os.path.join(td, "o.mp4"), status=lambda m: None)
            finally:
                self.polls = g.call_count
                self.downloaded = [c.args[1] for c in dl.call_args_list]

    def test_downloads_only_savevideo_output(self):
        preview = {"filename": "native.mp4", "subfolder": "", "type": "input"}
        saved = {"filename": "upscaled.mp4", "subfolder": "infinitetalk_run", "type": "output"}
        self._run({"status": {"status_str": "success", "completed": True},
                   "outputs": {"1": {"images": [preview]}, "7": {"images": [saved]}}})
        self.assertEqual(self.downloaded, [saved])
        with self.assertRaises(RuntimeError):
            self._run({"status": {"status_str": "success", "completed": True},
                       "outputs": {"1": {"images": [preview]}}})
        self.assertEqual(self.downloaded, [])

    def test_interrupted_and_error_fail_immediately(self):
        preview = {"filename": "native.mp4", "subfolder": "", "type": "input"}
        cases = [
            {"status": {"status_str": "error", "completed": False,
                        "messages": [["execution_interrupted", {"node_type": "RTXVideoSuperResolution"}]]},
             "outputs": {"1": {"images": [preview]}}},
            {"status": {"messages": [["execution_interrupted", {}]]}, "outputs": {}},
            {"status": {"status_str": "error",
                        "messages": [["execution_error", {"node_type": "VAEDecode", "exception_message": "boom"}]]}},
        ]
        for entry in cases:
            with self.subTest(entry=entry):
                with self.assertRaises(RuntimeError):
                    self._run(entry)
                self.assertEqual(self.polls, 1)
                self.assertEqual(self.downloaded, [])


class InfiniteTalkDialogWiringTest(unittest.TestCase):
    def test_dialog_branches(self):
        with open(os.path.join(ROOT, "gui", "video_prompt_dialog.py"), "rb") as f:
            raw = f.read()
        self.assertNotIn(b"\r\n", raw)
        src = raw.decode("utf-8")
        self.assertNotIn('("ltx", "longcat")', src)
        self.assertIn('_use_infinitetalk = bool(_cfg_mm.is_minimax(backend) and _selected_model in ("infinitetalk", "infinitetalk_4"))', src)
        self.assertIn("build_infinitetalk_prompt_text", src)
        self.assertIn("INFINITETALK_SERVER_KEY", src)
        self.assertIn('extra["use_infinitetalk"] = True', src)
        self.assertIn('"infinitetalk": bool(_use_infinitetalk)', src)


if __name__ == "__main__":
    unittest.main()
