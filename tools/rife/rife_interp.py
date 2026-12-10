"""rife_interp.py — 把低帧率视频（24/25/29.97/30…）用 RIFE 4.9 补帧到目标帧率（默认 48），再缩放 / 编码 / 带原音轨。

由 AIComposer 的 FfmpegProcessor.resize_video 在导入时以子进程调用（utility/rife_interpolator.py）。
做法：ffmpeg 解码成 rgb24 原始帧 -> CUDA 上 RIFE 4.9（arch 4.7，fp16）按「输出帧的真实时间戳」做任意时刻插值
（输出第 j 帧 = 源时间 j/48 秒；落在两帧之间的位置 t∈(0,1) 直接用 RIFE timestep=t 生成，正好落在源帧上就原样输出），
所以 30->48、25->48 这种非整数倍也是一步到位，不用先 2x 再丢帧。最后用 ffmpeg 编码（-vf 由调用方给，比如 scale=1920:1080）。

stdout 每隔一段时间打印一行  PROGRESS <done> <total_est>，最后打印一行  RESULT <json>。
权重和网络结构来自 ComfyUI-Frame-Interpolation（rife49.pth + rife_arch.py，MIT），从 ASUS2060 拷贝过来。
"""
import argparse, json, os, queue, subprocess, sys, threading, time
from fractions import Fraction

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def probe(ffprobe, path):
    out = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height,r_frame_rate,avg_frame_rate,nb_frames:format=duration",
         "-of", "json", path],
        capture_output=True, text=True, check=True, creationflags=NOWIN).stdout
    d = json.loads(out)
    s = d["streams"][0]
    fps = Fraction(s.get("r_frame_rate") or "0/1")
    if fps <= 0:
        fps = Fraction(s.get("avg_frame_rate") or "0/1")
    nb = s.get("nb_frames")
    dur = float((d.get("format") or {}).get("duration") or 0)
    return int(s["width"]), int(s["height"]), fps, (int(nb) if nb and str(nb).isdigit() else None), dur


def load_rife(ckpt, device, dtype):
    import torch
    sys.path.insert(0, HERE)
    from rife_arch import IFNet
    net = IFNet(arch_ver="4.7")          # rife49.pth 用 4.7 结构
    net.load_state_dict(torch.load(ckpt, map_location="cpu", weights_only=False))
    return net.to(dtype).eval().to(device)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--fps", type=int, default=48)
    ap.add_argument("--vf", default="", help="编码前的滤镜，比如 scale=1920:1080（插值在源分辨率上做，之后再缩放）")
    ap.add_argument("--enc-args", default="[]", help="JSON 列表：视频/音频编码参数（-c:v … -pix_fmt … -c:a …）")
    ap.add_argument("--audio", type=int, default=1)
    ap.add_argument("--ffmpeg", default="ffmpeg")
    ap.add_argument("--ffprobe", default="ffprobe")
    ap.add_argument("--ckpt", default=os.path.join(HERE, "rife49.pth"))
    ap.add_argument("--batch", type=int, default=4)
    ap.add_argument("--scale", type=float, default=1.0, help="RIFE 光流尺度；1080p 以上大动作可用 0.5（更快）")
    ap.add_argument("--fp16", type=int, default=1)
    a = ap.parse_args()

    import torch
    if not torch.cuda.is_available():
        print("ERROR no CUDA", flush=True); sys.exit(3)
    dev = torch.device("cuda")
    dt = torch.float16 if a.fp16 else torch.float32
    T0 = time.time()

    W, H, src_fps, nb, dur = probe(a.ffprobe, a.input)
    if src_fps <= 0:
        print("ERROR bad fps", flush=True); sys.exit(4)
    dst_fps = Fraction(a.fps)
    step = src_fps / dst_fps                   # 每个输出帧在源帧序号上前进多少（30->48: 0.625）
    n_est = nb or max(1, int(round(dur * float(src_fps))))
    total_est = int(round(n_est / step))

    net = load_rife(a.ckpt, dev, dt)
    scale_list = [s / a.scale for s in (8, 4, 2, 1)]
    t_load = time.time() - T0

    dec = subprocess.Popen(
        [a.ffmpeg, "-v", "error", "-i", a.input, "-map", "0:v:0", "-fps_mode", "passthrough",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        stdout=subprocess.PIPE, creationflags=NOWIN, bufsize=W * H * 3 * 4)
    enc_cmd = [a.ffmpeg, "-y", "-v", "error",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(a.fps), "-i", "-"]
    if a.audio:
        enc_cmd += ["-i", a.input, "-map", "0:v:0", "-map", "1:a:0?"]
    enc_cmd += json.loads(a.enc_args)
    if a.vf:
        enc_cmd += ["-vf", a.vf]
    enc_cmd += [a.output]
    enc = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE, creationflags=NOWIN)

    fsize = W * H * 3
    rq = queue.Queue(maxsize=8)

    def reader():
        while True:
            b = dec.stdout.read(fsize)
            if not b or len(b) < fsize:
                rq.put(None); return
            rq.put(np.frombuffer(b, dtype=np.uint8).reshape(H, W, 3))
    threading.Thread(target=reader, daemon=True).start()

    wq = queue.Queue(maxsize=24)
    def writer():
        while True:
            b = wq.get()
            if b is None:
                return
            enc.stdin.write(b)
    wth = threading.Thread(target=writer, daemon=True); wth.start()

    def to_gpu(f):
        return (torch.from_numpy(f.copy()).to(dev, non_blocking=True).permute(2, 0, 1).unsqueeze(0).to(dt) / 255.0)

    def to_bytes(x):
        return (x.clamp(0, 1) * 255.0 + 0.5).to(torch.uint8).squeeze(0).permute(1, 2, 0).contiguous().cpu().numpy().tobytes()

    t_rife = 0.0
    n_interp = 0
    n_written = 0
    entries = []      # 按输出顺序：("raw", ndarray) 或 ("mid", k)
    pend = []         # (x0, x1, t)

    def flush():
        nonlocal t_rife, n_interp, n_written, entries, pend
        mids = None
        if pend:
            t0 = time.time()
            x0 = torch.cat([p[0] for p in pend]); x1 = torch.cat([p[1] for p in pend])
            ts = torch.tensor([p[2] for p in pend], device=dev, dtype=dt).view(-1, 1, 1, 1)
            with torch.inference_mode():
                mids = net(x0, x1, timestep=ts, scale_list=scale_list, training=False, fastmode=True, ensemble=False)
            mids = mids[:, :, :H, :W]
            torch.cuda.synchronize(); t_rife += time.time() - t0
            n_interp += len(pend)
        for kind, v in entries:
            wq.put(v.tobytes() if kind == "raw" else to_bytes(mids[v:v + 1]))
            n_written += 1
        entries = []; pend = []

    fa = rq.get()
    if fa is None:
        print("ERROR no frames", flush=True); sys.exit(5)
    ia = 0
    ga = None
    fb = rq.get(); gb = None
    j = 0
    last_p = 0.0
    while True:
        pos = j * step
        while fb is not None and pos >= ia + 1:
            fa, ga, ia = fb, gb, ia + 1
            fb = rq.get(); gb = None
        if fb is None:
            break
        frac = pos - ia
        if frac == 0:
            entries.append(("raw", fa))
        else:
            if ga is None: ga = to_gpu(fa)
            if gb is None: gb = to_gpu(fb)
            entries.append(("mid", len(pend)))
            pend.append((ga, gb, float(frac)))
            if len(pend) >= a.batch:
                flush()
        j += 1
        if time.time() - last_p > 2.0:
            last_p = time.time(); print(f"PROGRESS {j} {total_est}", flush=True)
    n_in = ia + 1
    n_out = int(round(n_in / step))           # 时长不变：n_out/48 == n_in/src_fps
    while j < n_out:                           # 最后一帧之后的位置：沿用最后一帧
        entries.append(("raw", fa)); j += 1
    flush()
    wq.put(None); wth.join()
    enc.stdin.close(); rc = enc.wait(); dec.wait()
    if rc != 0:
        print(f"ERROR encoder rc={rc}", flush=True); sys.exit(6)
    res = {"src_fps": str(src_fps), "dst_fps": a.fps, "src_size": f"{W}x{H}", "frames_in": n_in,
           "frames_out": n_written, "interpolated": n_interp, "rife_compute_s": round(t_rife, 2),
           "model_load_s": round(t_load, 2), "total_s": round(time.time() - T0, 2)}
    print("RESULT " + json.dumps(res), flush=True)


if __name__ == "__main__":
    main()
