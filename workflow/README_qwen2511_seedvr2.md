# Qwen-Image-Edit-2511 / SeedVR2 workflows (2026-12-08)

AIComposer submits these API-format workflows from this folder to the ComfyUI on
ASUS2060 (`config.COMFYUI_QN_URL` / `config.COMFYUI_SEEDVR2_URL`, default
`http://192.168.1.30:8188`). Models live on ASUS2060 (`D:\ComfyUI-Models`, loaded
through `extra_model_paths.yaml`).

| Option in 图片修改 | backend key | workflow file | what it does |
|---|---|---|---|
| Qwen | `qn` | `qwen2511_edit_3ref_api.json` | Qwen-Image-Edit-2511 int8 + Lightning 8-step LoRA; base + up to 2 portrait refs; edits by prompt |
| SeedVR2 | `seedvr2` (old saved `moss`) | `seedvr2_enhance_api.json` | SeedVR2 7B int8 one-step enhance / repair; prompt and refs ignored |
| Qwen + SeedVR2 | `qn_seedvr2` | `qwen2511_seedvr2_edit_api.json` | Qwen 2511 edit, then SeedVR2 enhance in the same submission |

Enhance / repair everywhere (提高分辨率, 尾帧增强, 承接场首尾图, 视频抽帧修复) uses SeedVR2.

Size rules:
- Qwen scales the base with `ImageScaleToTotalPixels` (keeps aspect ratio): 1920x1080 → 1360x768,
  never `FluxKontextImageScale`'s 1392x752.
- SeedVR2 output keeps the source aspect ratio with long side 1920 (`ResizeImageMaskNode`
  "scale dimensions", crop center): 16:9 → exactly 1920x1080, 9:16 → 1080x1920.

Code: `utility/sd_image_processor.py` (`generate_image_qwen_edit`, `generate_image_seedvr2_enhance`,
`generate_image_qwen_seedvr2_edit`, `generate_image_comfy`).
Node ids the code relies on: Qwen `8` base LoadImage, `50`/`51` refs, `117` base scale, `39`/`36`
encoders (found by following KSampler → FluxKontextMultiReferenceLatentMethod); SeedVR2 nodes are
prefixed `sv_` (`sv_resize`, `sv_ks`, `sv_save`).

Old files kept, no longer used: `qwen_edit_3ref_api.json` (2509), `moss_edit_3ref_api.json`,
`qwen_edit_api_client.py` (standalone 2509 CLI client).
