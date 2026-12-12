#!/usr/bin/env python3
"""Generate short AI clips locally with Motif-Video-2B (diffusers).

Jobs file: JSON list of {"name": "clip-01", "prompt": "...", "image": null}
(image set => image-to-video "edit/animate" job from that still frame).

    python gen_clips.py jobs.json --out out [--limit N]

Existing outputs are skipped, so re-runs resume. Each clip is exported at
640x360 and ffmpeg-compressed (crf 28) to keep the Pi's disk small.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import torch
from diffusers import MotifVideoImage2VideoPipeline, MotifVideoPipeline
from diffusers.utils import export_to_video, load_image

MODEL = "Motif-Technologies/Motif-Video-2B"
NEG = ("text overlay, graphic overlay, watermark, logo, subtitles, timestamp, "
       "broadcast graphics, UI elements, random letters, frozen pose, rigid, "
       "static expression, jerky motion, mechanical motion, discontinuous "
       "motion, flat framing, depthless, dull lighting, monotone, crushed "
       "shadows, blown-out highlights, shifting background, fading background, "
       "poor continuity, identity drift, deformation, flickering, ghosting, "
       "smearing, duplication, mutated proportions, inconsistent clothing")


def load_pipe(image):
    import os
    import time
    cls = MotifVideoImage2VideoPipeline if image else MotifVideoPipeline
    pipe, last = None, None
    for attempt in range(6):
        try:
            pipe = cls.from_pretrained(MODEL, torch_dtype=torch.bfloat16)
            break
        except Exception as e:
            last = e
            print("load attempt %d failed: %s" % (attempt + 1, str(e)[:200]),
                  flush=True)
            time.sleep(20 * (attempt + 1))
    if pipe is None:
        raise last
    if os.environ.get("GEN_DEVICE", "cuda") == "offload":
        pipe.enable_model_cpu_offload()
    else:
        pipe.to("cuda")
    return pipe


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("jobs")
    ap.add_argument("--out", default="out")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    jobs = json.loads(Path(args.jobs).read_text(encoding="utf-8"))
    if args.limit:
        jobs = jobs[:args.limit]
    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)

    pipes = {}
    for job in jobs:
        name = job["name"]
        final = outdir / (name + ".mp4")
        if final.exists():
            print("skip %s (exists)" % name, flush=True)
            continue
        image = job.get("image")
        kind = "i2v" if image else "t2v"
        if kind not in pipes:
            print("loading %s pipeline…" % kind, flush=True)
            pipes[kind] = load_pipe(image)
        pipe = pipes[kind]
        kw = dict(prompt=job["prompt"], negative_prompt=NEG,
                  height=360, width=640, num_frames=49,
                  num_inference_steps=30, frame_rate=24)
        if image:
            kw["image"] = load_image(image)
        t0 = time.time()
        print("generating %s (%s)…" % (name, kind), flush=True)
        output = pipe(**kw)
        raw = outdir / (name + "-raw.mp4")
        export_to_video(output.frames[0], str(raw), fps=24)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw),
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
                        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                        str(final)], check=True)
        raw.unlink(missing_ok=True)
        print("done %s in %.1fs -> %s (%.2f MB)"
              % (name, time.time() - t0, final, final.stat().st_size / 1e6),
              flush=True)


if __name__ == "__main__":
    main()
