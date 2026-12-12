#!/usr/bin/env python3
"""lightning_gen.py — AI video agents on a free T4 (Lightning AI or Colab).

Pipeline (all GPU-side; nothing runs on your home PC):
  1. PROMPT AGENT  — a small local LLM (LFM, 1.2-1.7B class) expands seed
     prompts, then unloads to free VRAM. Falls back to verbatim seeds.
  2. RENDER AGENT  — Motif-Video-2B (diffusers) renders each prompt.
  3. EDIT AGENT    — image-to-video continuations from middle frames.
  4. PUBLISH       — clips + manifest.json upload to your HF dataset repo;
     the Sakinah server then pulls them straight onto the Pi's SD card.

Run (Colab or Lightning): set HF_TOKEN (secret/env), then:

    python lightning_gen.py

Env knobs: HF_REPO_ID (default coderofpears/sakinah-ai-clips), N_CLIPS
(default 60), OUT_DIR (./clips_out), LFM_MODEL (override prompt-agent id).
"""

import json
import os
import subprocess
import time
from pathlib import Path

import torch
from diffusers import MotifVideoImage2VideoPipeline, MotifVideoPipeline
from diffusers.utils import export_to_video, load_image
from huggingface_hub import HfApi

MOTIF = "Motif-Technologies/Motif-Video-2B"
LFM_CANDIDATES = [
    os.environ.get("LFM_MODEL", ""),
    "LiquidAI/LFM3-1.7B",
    "LiquidAI/LFM2.5-1.2B-Instruct",
    "LiquidAI/LFM2-700M",
]
HF_REPO_ID = os.environ.get("HF_REPO_ID", "coderofpears/sakinah-ai-clips")
HF_TOKEN = os.environ.get("HF_TOKEN", "")
N_CLIPS = int(os.environ.get("N_CLIPS", "60"))
OUT = Path(os.environ.get("OUT_DIR", "clips_out"))
OUT.mkdir(parents=True, exist_ok=True)

NEG = ("text overlay, graphic overlay, watermark, logo, subtitles, timestamp, "
       "broadcast graphics, UI elements, random letters, frozen pose, rigid, "
       "static expression, jerky motion, mechanical motion, discontinuous "
       "motion, flat framing, depthless, dull lighting, monotone, crushed "
       "shadows, blown-out highlights, shifting background, fading background, "
       "poor continuity, identity drift, deformation, flickering, ghosting, "
       "smearing, duplication, mutated proportions, inconsistent clothing")

# (theme, seed prompt) pool — cycled with camera/light variations to reach N.
SEEDS = [
    ("repair", "Close-up of warm hands in a sunny workshop darning a navy jumper with bright blue yarn"),
    ("baking", "Close-up hands kneading soft pale dough on a floured wooden kitchen counter, dust in morning light"),
    ("garden", "Gentle sunlight on rows of small green seedlings in a community garden, morning mist"),
    ("sunrise", "Peaceful sunrise scene, a prayer mat laid by a bright window, soft golden morning light"),
    ("desk", "Calm home desk being organized in natural light, laptop opened, notebook and warm mug nearby"),
    ("park", "Warm morning documentary clip of neighbours of all ages joining a park cleanup, smiling, carrying bags"),
    ("stretch", "Morning stretch by a bright window in a calm home, comfortable clothes, slow breathing"),
    ("family", "Family baking together in a bright home kitchen, parents and children measuring flour"),
    ("sketch", "Close-up of hands sketching quickly in a small notebook on a morning train, pencil moving"),
    ("soup", "A large pot of vegetable and lentil soup simmering and steaming on a stovetop, ladle stirring"),
    ("reading", "Slow cinematic shot of a person reading a paperback by bright window light, steam rising from tea"),
    ("rain", "Soft rain falling on broad green leaves and ferns in an allotment garden, droplets sparkling"),
    ("birds", "Small birds hopping between garden branches at golden hour, leaves rustling gently"),
    ("hands", "Elderly hands pouring tea for guests at a wooden table, warm afternoon light, steam curling up"),
    ("street", "Quiet neighbourhood street at dawn, a baker opening shutters, warm light spilling out"),
    ("library", "A small free library box on a corner being filled with books by a neighbour, children watching"),
    ("tools", "A neighbour returning a borrowed ladder over a garden fence, both smiling, sunny morning"),
    ("cat", "A cat asleep on a folded laundry pile in soft window light, tail flicking slowly"),
    ("market", "Morning market stall piled with oranges and leafy greens, vendor arranging produce"),
    ("river", "A calm river at dawn with mist, a lone walker crossing a small wooden bridge"),
    ("workshop", "Wood shavings curling off a plane tool on a workbench, hands guiding it steadily"),
    ("mosque", "Quiet mosque courtyard in early light, fountain water sparkling, palm shadows moving"),
    ("kids", "Children flying a bright kite on a grassy hill, laughing, wind pulling the string taut"),
    ("window", "Rain running down a kitchen window while bread rises on the counter inside"),
]
VARIATIONS = ["", ", slow cinematic push-in", ", soft golden-hour light",
              ", gentle handheld sway", ", calm wide shot, slow drift"]


def log(msg):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


# --------------------------------------------------------------------------
# Agent 1: prompt agent (local LFM; expands, then unloads to free VRAM)
# --------------------------------------------------------------------------
class PromptAgent:
    def __init__(self):
        self.model = None
        self.tok = None
        from transformers import AutoModelForCausalLM, AutoTokenizer
        for mid in [m for m in LFM_CANDIDATES if m]:
            try:
                log("prompt agent: loading %s" % mid)
                self.tok = AutoTokenizer.from_pretrained(mid)
                self.model = AutoModelForCausalLM.from_pretrained(
                    mid, torch_dtype=torch.bfloat16, device_map="cuda")
                log("prompt agent ready (%s)" % mid)
                return
            except Exception as e:
                log("prompt agent: %s unavailable (%s)" % (mid, str(e)[:160]))
        log("prompt agent: no LFM available — using seed prompts verbatim")

    def expand(self, theme, seed):
        if self.model is None:
            return seed
        prompt = (
            "Rewrite this short video prompt as one vivid, detailed "
            "text-to-video prompt (camera movement, lighting, mood). "
            "Reply with the prompt only.\nTheme: %s\nSeed: %s\nPrompt:"
            % (theme, seed))
        try:
            text = self.tok.apply_chat_template(
                [{"role": "user", "content": prompt}], tokenize=False,
                add_generation_prompt=True)
        except Exception:
            text = prompt
        inputs = self.tok(text, return_tensors="pt").to("cuda")
        out = self.model.generate(
            **inputs, max_new_tokens=90, do_sample=True, temperature=0.8,
            top_p=0.92, pad_token_id=self.tok.eos_token_id)
        gen = self.tok.decode(out[0][inputs["input_ids"].shape[1]:],
                              skip_special_tokens=True).strip()
        gen = gen.split("\n")[0].strip()
        bad = ("we need", "rewrite", "sure", "here is", "the prompt", "given")
        if len(gen) > 20 and not gen.lower().startswith(bad):
            return gen
        return seed

    def unload(self):
        self.model = None
        self.tok = None
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


# --------------------------------------------------------------------------
# Agents 2+3: render + edit (Motif-Video-2B)
# --------------------------------------------------------------------------
def load_pipe(image):
    cls = MotifVideoImage2VideoPipeline if image else MotifVideoPipeline
    pipe = cls.from_pretrained(MOTIF, torch_dtype=torch.bfloat16)
    pipe.enable_model_cpu_offload()  # T4/16GB-safe at 640x360x49
    return pipe


def render(pipe, prompt, image, name):
    kw = dict(prompt=prompt, negative_prompt=NEG, height=360, width=640,
              num_frames=49, num_inference_steps=30)
    if image:
        kw["image"] = image
    frames = pipe(**kw).frames[0]
    raw = OUT / (name + "-raw.mp4")
    final = OUT / (name + ".mp4")
    export_to_video(frames, str(raw), fps=24)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw),
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
                    "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                    str(final)], check=True)
    raw.unlink(missing_ok=True)
    return final


def mid_frame(clip: Path):
    frame = OUT / (clip.stem + "-frame.jpg")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "1.2", "-i",
                    str(clip), "-frames:v", "1", str(frame)], check=True)
    return frame


def build_jobs(agent):
    """Expand prompts with the LFM (first cycle), then unload it."""
    jobs = []
    for i in range(N_CLIPS):
        theme, seed = SEEDS[i % len(SEEDS)]
        if i < len(SEEDS):
            prompt = agent.expand(theme, seed)
        else:
            prompt = seed + VARIATIONS[(i // len(SEEDS)) % len(VARIATIONS)]
        jobs.append((theme, prompt))
    return jobs


def main():
    t0 = time.time()
    agent = PromptAgent()
    jobs = build_jobs(agent)
    agent.unload()
    log("prompt agent done; %d jobs queued" % len(jobs))

    t2v = load_pipe(image=False)
    manifest, made = [], []
    for i, (theme, prompt) in enumerate(jobs, 1):
        name = "clip-%02d" % i
        final = OUT / (name + ".mp4")
        if final.exists():
            log("skip %s (exists)" % name)
            made.append((name, final))
            continue
        log("render %s [%s]: %s" % (name, theme, prompt[:90]))
        ts = time.time()
        render(t2v, prompt, None, name)
        log("  done in %.0fs" % (time.time() - ts))
        made.append((name, final))
        manifest.append({"file": final.name, "theme": theme,
                         "prompt": prompt, "kind": "t2v"})

    # Edit agent: extend the first four clips from their middle frames.
    i2v = load_pipe(image=True)
    for name, final in made[:4]:
        ename = name + "-ext"
        efile = OUT / (ename + ".mp4")
        if efile.exists():
            continue
        prompt = ("Continue the same scene smoothly: camera slowly pulls "
                  "back revealing more of the warm setting, gentle natural "
                  "motion, calm and peaceful")
        log("edit %s from %s frame" % (ename, name))
        render(i2v, prompt, load_image(str(mid_frame(final))), ename)
        manifest.append({"file": efile.name, "theme": "edit-of-" + name,
                         "prompt": prompt, "kind": "i2v"})

    (OUT / "manifest.json").write_text(
        json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")

    if HF_TOKEN:
        api = HfApi(token=HF_TOKEN)
        api.create_repo(HF_REPO_ID, repo_type="dataset", private=False,
                        exist_ok=True)
        for f in sorted(OUT.glob("*.mp4")):
            api.upload_file(path_or_fileobj=str(f),
                            path_in_repo="clips/" + f.name,
                            repo_id=HF_REPO_ID, repo_type="dataset")
            log("uploaded clips/%s" % f.name)
        api.upload_file(path_or_fileobj=str(OUT / "manifest.json"),
                        path_in_repo="manifest.json",
                        repo_id=HF_REPO_ID, repo_type="dataset")
        log("uploaded manifest.json")
    else:
        log("HF_TOKEN not set — clips are local in %s (upload skipped)" % OUT)

    log("finished in %.1f min — %d clips in %s"
        % ((time.time() - t0) / 60, len(list(OUT.glob('*.mp4'))), OUT))


if __name__ == "__main__":
    main()
