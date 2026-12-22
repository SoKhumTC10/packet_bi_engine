#!/usr/bin/env python3
"""
PacketBi 9:16 Motion Graphics Renderer (HTML5/CSS/SVG + Playwright + VieNeu-TTS + FFmpeg)
- Uses transparent PacketBi mascot PNGs from assets/packetbi/
- Real smooth 24fps animated scenes (NO Cloudflare screenshots, NO stiff Pillow stickman)
- Variable calm scene duration controlled by MIN_SCENE_SEC (default 7.5s)
"""
import base64
import json
import math
import os
import re
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

# ── Config (can be overridden by env vars in GitHub Actions) ──
WIDTH = 1080
HEIGHT = 1920
FPS = int(os.environ.get("RENDER_FPS", "24"))
MIN_SCENE_SEC = float(os.environ.get("MIN_SCENE_SEC", "7.5"))
MAX_SCENE_SEC = float(os.environ.get("MAX_SCENE_SEC", "16.0"))
TTS_VOICE = os.environ.get("TTS_VOICE", "")  # empty = default VieNeu voice
ASSETS_DIR = Path(os.environ.get("PACKETBI_ASSETS_DIR", "assets/packetbi"))
ROOT_DIR = Path(__file__).resolve().parent.parent


def clean_text(s: str) -> str:
    s = re.sub(r"[*_`#]+", "", s or "")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def split_sentences(text: str):
    text = clean_text(text)
    raw = re.split(r"(?<=[.!?…;])\s+", text)
    parts = [p.strip() for p in raw if p.strip()]
    if not parts and text:
        parts = [text]
    return parts


def group_scenes(sentences, target_min_words=18):
    """Group short sentences into calm, readable scenes so video doesn't cut frantically."""
    scenes = []
    buf = []
    wc = 0
    for s in sentences:
        n = len(s.split())
        buf.append(s)
        wc += n
        if wc >= target_min_words:
            scenes.append(" ".join(buf))
            buf = []
            wc = 0
    if buf:
        if scenes and wc < 10:
            scenes[-1] += " " + " ".join(buf)
        else:
            scenes.append(" ".join(buf))
    return scenes or ["PacketBi cảnh báo an ninh mạng hôm nay."]


def detect_scene_style(text: str, idx: int, total: int):
    t = text.lower()
    if idx == 0:
        if any(k in t for k in ["số lạ", "gọi", "cuộc gọi", "tin nhắn", "sms", "zalo", "ngân hàng"]):
            return {"pose": "shocked", "prop": "phone", "accent": "#ff4757", "badge": "CẢNH BÁO LỪA ĐẢO"}
        if any(k in t for k in ["cảnh báo", "tấn công", "hack", "lộ", "mã độc", "lỗ hổng", "nguy hiểm"]):
            return {"pose": "scared", "prop": "alert", "accent": "#ff4757", "badge": "CẢNH BÁO NÓNG"}
        return {"pose": "wave", "prop": "radar", "accent": "#00d4ff", "badge": "BẢN TIN PACKETBI"}

    if idx == total - 1:
        return {"pose": "ok", "prop": "shield", "accent": "#2ed573", "badge": "AN TOÀN LÀ TRÊN HẾT"}

    if any(k in t for k in ["số lạ", "gọi điện", "cuộc gọi", "nhắn tin", "sms", "zalo", "otp", "chuyển tiền"]):
        return {"pose": "shocked", "prop": "phone", "accent": "#ff6b6b", "badge": "CHIÊU TRÒ SỐ LẠ"}
    if any(k in t for k in ["phòng thủ", "bảo vệ", "chặn", "cập nhật", "bản vá", "xác thực", "2fa", "đừng", "không nên", "kiểm tra", "cách xử lý", "cách phòng"]):
        return {"pose": "ok", "prop": "shield", "accent": "#2ed573", "badge": "CÁCH PHÒNG VỆ"}
    if any(k in t for k in ["tấn công", "mã độc", "hacker", "lỗ hổng", "cve", "chiếm quyền", "đánh cắp", "lừa đảo", "ransom", "nguy hiểm", "rủi ro", "lộ dữ liệu"]):
        return {"pose": "scared", "prop": "alert", "accent": "#ff4757", "badge": "NGUY CƠ CAO"}
    if any(k in t for k in ["chạy ngay", "khẩn cấp", "nhanh chóng", "lập tức", "đổi mật khẩu", "gỡ bỏ", "tắt ngay"]):
        return {"pose": "run", "prop": "shield", "accent": "#ffa502", "badge": "HÀNH ĐỘNG NGAY"}
    if any(k in t for k in ["tại sao", "nguyên nhân", "cách thức", "thực tế", "tưởng tượng", "ví dụ", "phân tích", "chúng hoạt động"]):
        return {"pose": "think", "prop": "think", "accent": "#a55eea", "badge": "PHÂN TÍCH NHANH"}
    if any(k in t for k in ["hệ thống", "server", "máy chủ", "mạng", "dữ liệu", "tài khoản", "mật khẩu", "file", "link", "web", "ứng dụng", "app"]):
        return {"pose": "idle", "prop": "terminal", "accent": "#00d4ff", "badge": "CƠ CHẾ KỸ THUẬT"}

    fallback_cycle = [
        {"pose": "idle", "prop": "terminal", "accent": "#00d4ff", "badge": "PACKETBI EXPLAINS"},
        {"pose": "think", "prop": "think", "accent": "#ffa502", "badge": "LƯU Ý QUAN TRỌNG"},
        {"pose": "happy", "prop": "shield", "accent": "#2ed573", "badge": "KIẾN THỨC AN TOÀN"},
    ]
    return fallback_cycle[idx % len(fallback_cycle)]


def extract_headline(text: str, max_words=9) -> str:
    words = text.split()
    if len(words) <= max_words:
        return text.rstrip(".,;:!?")
    return " ".join(words[:max_words]).rstrip(".,;:!?") + "..."


def synthesize_tts(text: str, out_wav: Path):
    """Generate Vietnamese speech using VieNeu-TTS."""
    from vieneu import Vieneu

    tts = Vieneu()
    kwargs = {}
    if TTS_VOICE:
        kwargs["voice"] = TTS_VOICE
    try:
        audio = tts.infer(text=text, **kwargs)
    except TypeError:
        audio = tts.infer(text)
    tts.save(audio, str(out_wav))
    if not out_wav.exists() or out_wav.stat().st_size < 1000:
        raise RuntimeError(f"TTS output invalid: {out_wav}")


def read_wav_info(wav_path: Path):
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        nframes = wf.getnframes()
        nch = wf.getnchannels()
        sw = wf.getsampwidth()
        raw = wf.readframes(nframes)
    duration = nframes / float(sr)
    if sw == 2:
        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sw == 4:
        samples = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        samples = np.zeros(nframes, dtype=np.float32)
    if nch > 1:
        samples = samples.reshape(-1, nch).mean(axis=1)
    return sr, duration, samples


def concat_wavs(wav_paths, out_wav: Path, pause_sec=0.22):
    all_pcm = []
    sr_ref = None
    for idx, wp in enumerate(wav_paths):
        with wave.open(str(wp), "rb") as wf:
            sr = wf.getframerate()
            nch = wf.getnchannels()
            sw = wf.getsampwidth()
            raw = wf.readframes(wf.getnframes())
            if sw != 2:
                raise RuntimeError(f"Expected 16-bit WAV, got {sw*8}-bit")
            data = np.frombuffer(raw, dtype=np.int16)
            if nch > 1:
                data = data.reshape(-1, nch).mean(axis=1).astype(np.int16)
            if sr_ref is None:
                sr_ref = sr
            all_pcm.append(data)
            if idx < len(wav_paths) - 1:
                all_pcm.append(np.zeros(int(sr_ref * pause_sec), dtype=np.int16))
    merged = np.concatenate(all_pcm)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr_ref)
        wf.writeframes(merged.tobytes())
    return sr_ref, len(merged) / float(sr_ref), merged.astype(np.float32) / 32768.0


def build_rms_envelope(samples: np.ndarray, total_frames: int):
    if total_frames <= 0 or len(samples) == 0:
        return [0.0] * max(1, total_frames)
    hop = max(1, len(samples) // total_frames)
    env = []
    for i in range(total_frames):
        chunk = samples[i * hop : (i + 1) * hop]
        if len(chunk) == 0:
            env.append(0.0)
        else:
            env.append(float(np.sqrt(np.mean(chunk * chunk))))
    m = max(env) if env else 1.0
    if m < 1e-6:
        return [0.0] * total_frames
    return [round(min(1.0, v / (m * 0.85)), 3) for v in env]


def load_pose_data_uris():
    base_dir = ASSETS_DIR
    if not base_dir.is_absolute():
        base_dir = ROOT_DIR / ASSETS_DIR
    names = ["wave", "happy", "run", "idle", "shocked", "scared", "think", "ok"]
    uris = {}
    for n in names:
        p = base_dir / f"{n}.png"
        if p.exists():
            b64 = base64.b64encode(p.read_bytes()).decode("ascii")
            uris[n] = f"data:image/png;base64,{b64}"
    if not uris:
        print(f"WARNING: No PacketBi PNG assets found in {base_dir}. Will render SVG placeholder.")
    else:
        print(f"Loaded {len(uris)} PacketBi mascot poses from {base_dir}: {sorted(uris.keys())}")
    return uris


def build_scene_timeline(scene_texts, scene_durations, pause_sec=0.22):
    timeline = []
    cur = 0.0
    total = len(scene_texts)
    for i, (txt, dur) in enumerate(zip(scene_texts, scene_durations)):
        style = detect_scene_style(txt, i, total)
        words = txt.split()
        # Distribute words proportionally by character length for natural karaoke timing
        weights = [max(1, len(w)) for w in words]
        wsum = float(sum(weights))
        wt = cur
        word_items = []
        for w, wt_len in zip(words, weights):
            wd = dur * (wt_len / wsum)
            word_items.append({"w": w, "s": round(wt, 3), "e": round(wt + wd, 3)})
            wt += wd
        end = cur + dur + (pause_sec if i < total - 1 else 0.0)
        timeline.append({
            "idx": i,
            "start": round(cur, 3),
            "end": round(end, 3),
            "text": txt,
            "headline": extract_headline(txt),
            "pose": style["pose"],
            "prop": style["prop"],
            "accent": style["accent"],
            "badge": style["badge"],
            "words": word_items,
        })
        cur = end
    return timeline, cur


def build_html(title: str, source_label: str, timeline, total_dur: float, rms_env, pose_uris):
    data_json = json.dumps({
        "title": title,
        "source": source_label,
        "duration": round(total_dur, 3),
        "fps": FPS,
        "timeline": timeline,
        "rms": rms_env,
        "poses": pose_uris,
    }, ensure_ascii=False)

    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="UTF-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: {WIDTH}px;
    height: {HEIGHT}px;
    overflow: hidden;
    background: #070d1a;
    font-family: "Noto Sans", "DejaVu Sans", system-ui, sans-serif;
    color: #f8fafc;
  }}
  #stage {{
    position: relative;
    width: {WIDTH}px;
    height: {HEIGHT}px;
    overflow: hidden;
    background:
      radial-gradient(circle at 50% 24%, var(--glow, rgba(0,212,255,0.22)), transparent 54%),
      radial-gradient(circle at 80% 78%, rgba(16,185,129,0.10), transparent 45%),
      linear-gradient(180deg, #091326 0%, #050b16 60%, #081122 100%);
  }}
  .grid {{
    position: absolute;
    inset: -120px;
    background-image:
      linear-gradient(rgba(148, 163, 184, 0.08) 1px, transparent 1px),
      linear-gradient(90deg, rgba(148, 163, 184, 0.08) 1px, transparent 1px);
    background-size: 72px 72px;
    mask-image: radial-gradient(circle at 50% 42%, black 25%, transparent 78%);
  }}
  .particle {{
    position: absolute;
    border-radius: 50%;
    background: var(--accent, #00d4ff);
    opacity: 0.25;
    filter: blur(1px);
  }}
  /* Top bar */
  .progress-track {{
    position: absolute;
    top: 38px;
    left: 56px;
    right: 56px;
    height: 10px;
    border-radius: 99px;
    background: rgba(255,255,255,0.12);
    overflow: hidden;
    z-index: 20;
  }}
  .progress-fill {{
    height: 100%;
    width: 0%;
    border-radius: 99px;
    background: linear-gradient(90deg, #00d4ff, var(--accent, #00d4ff));
    box-shadow: 0 0 18px var(--accent, #00d4ff);
  }}
  .topbar {{
    position: absolute;
    top: 76px;
    left: 56px;
    right: 56px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    z-index: 20;
  }}
  .brand-pill {{
    display: flex;
    align-items: center;
    gap: 14px;
    padding: 14px 26px;
    border-radius: 99px;
    background: rgba(15, 23, 42, 0.80);
    border: 2px solid rgba(255,255,255,0.16);
    font-size: 28px;
    font-weight: 800;
    letter-spacing: 2px;
  }}
  .live-dot {{
    width: 16px;
    height: 16px;
    border-radius: 50%;
    background: var(--accent, #00d4ff);
    box-shadow: 0 0 16px var(--accent, #00d4ff);
  }}
  .scene-badge {{
    padding: 14px 26px;
    border-radius: 99px;
    background: var(--badge-bg, rgba(0,212,255,0.16));
    border: 2px solid var(--accent, #00d4ff);
    color: var(--accent, #00d4ff);
    font-size: 24px;
    font-weight: 800;
    letter-spacing: 1px;
  }}

  /* Headline Card */
  .headline-card {{
    position: absolute;
    top: 170px;
    left: 56px;
    right: 56px;
    padding: 30px 36px;
    border-radius: 32px;
    background: rgba(15, 25, 48, 0.78);
    border: 2px solid rgba(255,255,255,0.14);
    box-shadow: 0 22px 60px rgba(0,0,0,0.45);
    z-index: 15;
  }}
  .headline-title {{
    font-size: 46px;
    line-height: 1.24;
    font-weight: 900;
    color: #ffffff;
    text-wrap: balance;
  }}
  .headline-sub {{
    margin-top: 14px;
    font-size: 24px;
    color: #94a3b8;
    font-weight: 600;
  }}

  /* Animated Prop Stage */
  .prop-stage {{
    position: absolute;
    top: 420px;
    left: 60px;
    right: 60px;
    height: 440px;
    border-radius: 38px;
    background: rgba(8, 17, 34, 0.65);
    border: 2px solid rgba(255,255,255,0.10);
    display: flex;
    align-items: center;
    justify-content: center;
    overflow: hidden;
    z-index: 10;
  }}
  .prop-ring {{
    position: absolute;
    width: 320px;
    height: 320px;
    border-radius: 50%;
    border: 3px solid var(--accent, #00d4ff);
    opacity: 0;
  }}

  /* Mascot Zone */
  .mascot-zone {{
    position: absolute;
    top: 880px;
    left: 0;
    right: 0;
    height: 560px;
    display: flex;
    align-items: flex-end;
    justify-content: center;
    z-index: 16;
  }}
  .mascot-floor {{
    position: absolute;
    bottom: 24px;
    width: 340px;
    height: 46px;
    border-radius: 50%;
    background: radial-gradient(circle, rgba(0,212,255,0.34), rgba(0,0,0,0.0) 72%);
  }}
  #mascot-wrap {{
    position: relative;
    width: 520px;
    height: 520px;
    transform-origin: center bottom;
    display: flex;
    align-items: center;
    justify-content: center;
  }}
  #mascot-img {{
    width: 500px;
    height: 500px;
    object-fit: contain;
    /* Crisp light halo so dark navy limbs pop sharply on dark background */
    filter:
      drop-shadow(0 0 3px rgba(226,244,255,0.95))
      drop-shadow(0 0 12px var(--glow, rgba(0,212,255,0.38)))
      drop-shadow(0 24px 36px rgba(0,0,0,0.55));
  }}

  /* Waveform */
  .wave-wrap {{
    position: absolute;
    top: 1475px;
    left: 110px;
    right: 110px;
    height: 92px;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 10px;
    z-index: 18;
  }}
  .wbar {{
    width: 12px;
    min-height: 12px;
    border-radius: 99px;
    background: linear-gradient(180deg, #ffffff, var(--accent, #00d4ff));
    box-shadow: 0 0 14px var(--glow, rgba(0,212,255,0.35));
  }}

  /* Karaoke Subtitle Box */
  .sub-box {{
    position: absolute;
    top: 1595px;
    left: 52px;
    right: 52px;
    min-height: 220px;
    padding: 34px 40px;
    border-radius: 36px;
    background: rgba(11, 20, 38, 0.90);
    border: 2.5px solid var(--accent, #00d4ff);
    box-shadow: 0 20px 55px rgba(0,0,0,0.60), inset 0 0 30px rgba(0,212,255,0.08);
    display: flex;
    align-items: center;
    justify-content: center;
    text-align: center;
    z-index: 25;
  }}
  #sub-text {{
    font-size: 46px;
    line-height: 1.42;
    font-weight: 800;
    color: #e2e8f0;
  }}
  .word {{
    display: inline-block;
    margin: 0 7px;
    color: #cbd5e1;
    transition: none;
  }}
  .word.past {{
    color: #ffffff;
  }}
  .word.active {{
    color: #07101e;
    background: var(--accent, #00d4ff);
    padding: 2px 14px;
    border-radius: 14px;
    transform: scale(1.10);
    box-shadow: 0 0 22px var(--accent, #00d4ff);
  }}

  /* Terminal style */
  .term-box {{
    width: 820px;
    height: 330px;
    border-radius: 26px;
    background: #040914;
    border: 2px solid rgba(0,212,255,0.45);
    box-shadow: 0 18px 50px rgba(0,0,0,0.55);
    overflow: hidden;
    font-family: "DejaVu Sans Mono", monospace;
  }}
  .term-bar {{
    height: 48px;
    background: rgba(15, 23, 42, 0.95);
    display: flex;
    align-items: center;
    padding: 0 20px;
    gap: 12px;
    border-bottom: 1px solid rgba(255,255,255,0.08);
  }}
  .dot {{ width: 15px; height: 15px; border-radius: 50%; }}
  .term-body {{
    padding: 24px 28px;
    font-size: 27px;
    line-height: 1.65;
    color: #38bdf8;
    white-space: pre-wrap;
  }}
  .footer-tag {{
    position: absolute;
    bottom: 28px;
    left: 0;
    right: 0;
    text-align: center;
    font-size: 22px;
    color: rgba(148,163,184,0.75);
    letter-spacing: 1px;
  }}
</style>
</head>
<body>
<div id="stage">
  <div class="grid" id="grid"></div>
  <div id="particles"></div>

  <div class="progress-track"><div class="progress-fill" id="progress-fill"></div></div>

  <div class="topbar">
    <div class="brand-pill"><span class="live-dot" id="live-dot"></span>PACKETBI</div>
    <div class="scene-badge" id="scene-badge">AN NINH MẠNG</div>
  </div>

  <div class="headline-card" id="headline-card">
    <div class="headline-title" id="headline-title"></div>
    <div class="headline-sub" id="headline-sub"></div>
  </div>

  <div class="prop-stage" id="prop-stage">
    <div class="prop-ring" id="ring1"></div>
    <div class="prop-ring" id="ring2"></div>
    <div id="prop-content"></div>
  </div>

  <div class="mascot-zone">
    <div class="mascot-floor" id="mascot-floor"></div>
    <div id="mascot-wrap">
      <img id="mascot-img" alt="PacketBi" />
    </div>
  </div>

  <div class="wave-wrap" id="wave-wrap"></div>

  <div class="sub-box">
    <div id="sub-text"></div>
  </div>

  <div class="footer-tag" id="footer-tag"></div>
</div>

<script>
const DATA = {data_json};

// Create ambient floating particles once
const pBox = document.getElementById("particles");
const particles = [];
for (let i = 0; i < 24; i++) {{
  const el = document.createElement("div");
  el.className = "particle";
  const sz = 6 + (i % 5) * 4;
  el.style.width = sz + "px";
  el.style.height = sz + "px";
  pBox.appendChild(el);
  particles.push({{
    el,
    x0: ((i * 197) % 1020) + 30,
    y0: ((i * 311) % 1840) + 40,
    spd: 0.25 + (i % 4) * 0.14,
    phase: i * 1.13
  }});
}}

// Create 30 waveform bars
const wBox = document.getElementById("wave-wrap");
const wBars = [];
for (let i = 0; i < 30; i++) {{
  const b = document.createElement("div");
  b.className = "wbar";
  wBox.appendChild(b);
  wBars.push(b);
}}

function easeOutBack(x) {{
  const c1 = 1.70158;
  const c3 = c1 + 1;
  return 1 + c3 * Math.pow(x - 1, 3) + c1 * Math.pow(x - 1, 2);
}}

function hexToRgba(hex, a) {{
  const h = hex.replace("#", "");
  const r = parseInt(h.substring(0,2), 16);
  const g = parseInt(h.substring(2,4), 16);
  const b = parseInt(h.substring(4,6), 16);
  return `rgba(${{r}},${{g}},${{b}},${{a}})`;
}}

function renderProp(prop, accent, localT) {{
  if (prop === "phone") {{
    const shake = Math.sin(localT * 30) * 9 * (0.4 + 0.6 * Math.abs(Math.sin(localT * 3.5)));
    const rot = Math.sin(localT * 28) * 5;
    return `
      <div style="position:relative; display:flex; align-items:center; gap:48px;">
        <svg width="210" height="320" viewBox="0 0 210 320" style="transform: translateX(${{shake.toFixed(1)}}px) rotate(${{rot.toFixed(1)}}deg); filter: drop-shadow(0 0 26px ${{hexToRgba(accent,0.5)}});">
          <rect x="18" y="14" width="174" height="292" rx="34" fill="#0f172a" stroke="${{accent}}" stroke-width="8"/>
          <rect x="34" y="54" width="142" height="202" rx="18" fill="#1e293b"/>
          <circle cx="105" cy="126" r="36" fill="${{hexToRgba(accent,0.22)}}" stroke="${{accent}}" stroke-width="5"/>
          <text x="105" y="138" text-anchor="middle" fill="${{accent}}" font-size="42" font-weight="900">!</text>
          <text x="105" y="198" text-anchor="middle" fill="#fff" font-size="23" font-weight="800">SỐ LẠ</text>
          <text x="105" y="226" text-anchor="middle" fill="#fca5a5" font-size="18" font-weight="700">NGHI LỪA ĐẢO</text>
          <circle cx="105" cy="280" r="10" fill="#475569"/>
        </svg>
        <div style="background:rgba(255,71,87,0.16); border:2.5px solid ${{accent}}; border-radius:26px; padding:26px 32px; max-width:440px;">
          <div style="font-size:26px; font-weight:900; color:${{accent}}; letter-spacing:1px;">⚠ CUỘC GỌI ĐÁNG NGỜ</div>
          <div style="font-size:32px; font-weight:800; color:#fff; margin-top:12px;">Không đọc OTP • Không bấm link lạ</div>
        </div>
      </div>`;
  }}

  if (prop === "shield") {{
    const pulse = 1 + Math.sin(localT * 4.5) * 0.06;
    const dashOffset = Math.max(0, 120 - Math.min(1, localT * 1.4) * 120);
    return `
      <div style="display:flex; align-items:center; gap:50px;">
        <svg width="240" height="270" viewBox="0 0 240 270" style="transform:scale(${{pulse.toFixed(3)}}); filter: drop-shadow(0 0 32px ${{hexToRgba(accent,0.55)}});">
          <path d="M120 18 L210 54 V128 C210 188 170 232 120 254 C70 232 30 188 30 128 V54 Z" fill="${{hexToRgba(accent,0.18)}}" stroke="${{accent}}" stroke-width="10" stroke-linejoin="round"/>
          <path d="M78 134 L108 164 L166 102" fill="none" stroke="#ffffff" stroke-width="16" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="120" stroke-dashoffset="${{dashOffset.toFixed(1)}}"/>
        </svg>
        <div style="display:flex; flex-direction:column; gap:18px;">
          <div style="background:rgba(46,213,115,0.16); border:2px solid ${{accent}}; border-radius:20px; padding:16px 26px; font-size:28px; font-weight:800;">✓ Xác minh nguồn tin</div>
          <div style="background:rgba(46,213,115,0.16); border:2px solid ${{accent}}; border-radius:20px; padding:16px 26px; font-size:28px; font-weight:800;">✓ Bật bảo mật 2 lớp</div>
          <div style="background:rgba(46,213,115,0.16); border:2px solid ${{accent}}; border-radius:20px; padding:16px 26px; font-size:28px; font-weight:800;">✓ Cập nhật bản vá sớm</div>
        </div>
      </div>`;
  }}

  if (prop === "alert" || prop === "radar") {{
    const rot = (localT * 110) % 360;
    const blink = 0.65 + 0.35 * Math.sin(localT * 8);
    return `
      <div style="display:flex; align-items:center; gap:50px;">
        <svg width="290" height="290" viewBox="0 0 290 290">
          <circle cx="145" cy="145" r="122" fill="rgba(4,9,20,0.8)" stroke="${{hexToRgba(accent,0.45)}}" stroke-width="4"/>
          <circle cx="145" cy="145" r="82" fill="none" stroke="${{hexToRgba(accent,0.3)}}" stroke-width="3" stroke-dasharray="10 10"/>
          <circle cx="145" cy="145" r="42" fill="none" stroke="${{hexToRgba(accent,0.3)}}" stroke-width="3"/>
          <g transform="rotate(${{rot.toFixed(1)}} 145 145)">
            <path d="M145 145 L145 23 A122 122 0 0 1 240 72 Z" fill="${{hexToRgba(accent,0.28)}}"/>
            <line x1="145" y1="145" x2="145" y2="23" stroke="${{accent}}" stroke-width="5"/>
          </g>
          <polygon points="145,92 188,172 102,172" fill="${{hexToRgba(accent,0.9)}}" opacity="${{blink.toFixed(2)}}"/>
          <text x="145" y="164" text-anchor="middle" fill="#07101e" font-size="42" font-weight="900">!</text>
        </svg>
        <div style="max-width:440px;">
          <div style="font-size:28px; color:${{accent}}; font-weight:900; letter-spacing:2px;">PHÁT HIỆN RỦI RO</div>
          <div style="font-size:36px; font-weight:900; color:#fff; margin-top:14px; line-height:1.3;">Cảnh giác cao với lỗ hổng & kịch bản tấn công mới</div>
        </div>
      </div>`;
  }}

  if (prop === "terminal") {{
    const lines = [
      "> scanning network packets...",
      "> checking anomaly signatures...",
      "> status: MONITORING ACTIVE",
      "> firewall: SHIELD READY",
      "> packetbi.sec // verified"
    ];
    const chars = Math.floor(localT * 26);
    const full = lines.join("\\n");
    const shown = full.slice(0, chars % (full.length + 20));
    const cursor = (Math.floor(localT * 2.5) % 2 === 0) ? "█" : "";
    return `
      <div class="term-box">
        <div class="term-bar">
          <span class="dot" style="background:#ff5f56"></span>
          <span class="dot" style="background:#ffbd2e"></span>
          <span class="dot" style="background:#27c93f"></span>
          <span style="margin-left:14px; color:#94a3b8; font-size:22px;">packetbi-monitor.log</span>
        </div>
        <div class="term-body">${{shown}}${{cursor}}</div>
      </div>`;
  }}

  // think / node network
  const r = 1 + Math.sin(localT * 3) * 0.06;
  return `
    <div style="display:flex; align-items:center; gap:50px;">
      <svg width="260" height="260" viewBox="0 0 260 260" style="transform:scale(${{r.toFixed(3)}});">
        <line x1="60" y1="70" x2="190" y2="70" stroke="${{accent}}" stroke-width="5" opacity="0.6"/>
        <line x1="60" y1="70" x2="130" y2="190" stroke="${{accent}}" stroke-width="5" opacity="0.6"/>
        <line x1="190" y1="70" x2="130" y2="190" stroke="${{accent}}" stroke-width="5" opacity="0.6"/>
        <circle cx="60" cy="70" r="24" fill="#0f172a" stroke="${{accent}}" stroke-width="7"/>
        <circle cx="190" cy="70" r="24" fill="#0f172a" stroke="${{accent}}" stroke-width="7"/>
        <circle cx="130" cy="190" r="34" fill="${{hexToRgba(accent,0.22)}}" stroke="${{accent}}" stroke-width="8"/>
        <text x="130" y="203" text-anchor="middle" fill="#fff" font-size="38" font-weight="900">?</text>
      </svg>
      <div style="max-width:440px;">
        <div style="font-size:26px; color:${{accent}}; font-weight:900; letter-spacing:1.5px;">GÓC PHÂN TÍCH</div>
        <div style="font-size:36px; font-weight:800; color:#fff; margin-top:14px; line-height:1.3;">Hiểu đúng cơ chế để không mắc bẫy</div>
      </div>
    </div>`;
}}

let lastSceneIdx = -1;
let lastPose = "";

window.__setTime = function(t) {{
  const pct = Math.max(0, Math.min(100, (t / DATA.duration) * 100));
  document.getElementById("progress-fill").style.width = pct.toFixed(2) + "%";

  // Find active scene
  let sc = DATA.timeline[0];
  for (let i = 0; i < DATA.timeline.length; i++) {{
    if (t >= DATA.timeline[i].start && t <= DATA.timeline[i].end) {{
      sc = DATA.timeline[i];
      break;
    }}
    if (t > DATA.timeline[i].end) sc = DATA.timeline[i];
  }}

  const localT = Math.max(0, t - sc.start);
  const accent = sc.accent || "#00d4ff";
  const stage = document.getElementById("stage");
  stage.style.setProperty("--accent", accent);
  stage.style.setProperty("--glow", hexToRgba(accent, 0.30));
  stage.style.setProperty("--badge-bg", hexToRgba(accent, 0.16));

  // Slow ambient grid drift
  const grid = document.getElementById("grid");
  grid.style.transform = `translate(${{((t * 14) % 72).toFixed(1)}}px, ${{((t * 18) % 72).toFixed(1)}}px)`;

  // Ambient particles
  for (const p of particles) {{
    const py = (p.y0 - t * 40 * p.spd + 2000) % 1920;
    const px = p.x0 + Math.sin(t * p.spd + p.phase) * 28;
    p.el.style.transform = `translate(${{px.toFixed(1)}}px, ${{py.toFixed(1)}}px)`;
  }}

  // Expanding radar rings behind prop
  const r1p = (localT * 0.55) % 1;
  const r2p = ((localT * 0.55) + 0.5) % 1;
  const ring1 = document.getElementById("ring1");
  const ring2 = document.getElementById("ring2");
  ring1.style.transform = `scale(${{(0.45 + r1p * 1.45).toFixed(3)}})`;
  ring1.style.opacity = ((1 - r1p) * 0.32).toFixed(3);
  ring2.style.transform = `scale(${{(0.45 + r2p * 1.45).toFixed(3)}})`;
  ring2.style.opacity = ((1 - r2p) * 0.32).toFixed(3);

  // Scene entrance spring animation
  const enterP = Math.min(1, localT / 0.45);
  const enterScale = 0.88 + 0.12 * easeOutBack(enterP);

  if (sc.idx !== lastSceneIdx) {{
    lastSceneIdx = sc.idx;
    document.getElementById("scene-badge").textContent = sc.badge;
    document.getElementById("headline-title").textContent = DATA.title || sc.headline;
    document.getElementById("headline-sub").textContent = `${{sc.idx + 1}}/${{DATA.timeline.length}}  •  ${{DATA.source}}`;
    document.getElementById("footer-tag").textContent = `PACKETBI  •  AN NINH MẠNG DỄ HIỂU`;
  }}

  const hCard = document.getElementById("headline-card");
  hCard.style.transform = `translateY(${{((1 - enterP) * -22).toFixed(1)}}px)`;
  hCard.style.opacity = (0.45 + 0.55 * enterP).toFixed(3);

  // Update dynamic prop SVG
  document.getElementById("prop-content").innerHTML = renderProp(sc.prop, accent, localT);

  // Audio RMS energy at current frame
  const fi = Math.min(DATA.rms.length - 1, Math.max(0, Math.floor(t * DATA.fps)));
  const rms = DATA.rms[fi] || 0;

  // Update PacketBi mascot pose + expressive motion
  const poseKey = DATA.poses[sc.pose] ? sc.pose : (DATA.poses["idle"] ? "idle" : Object.keys(DATA.poses)[0]);
  if (poseKey && poseKey !== lastPose) {{
    lastPose = poseKey;
    document.getElementById("mascot-img").src = DATA.poses[poseKey];
  }}

  let mx = 0, my = 0, rot = 0, scX = 1, scY = 1;
  if (poseKey === "scared") {{
    mx = Math.sin(t * 36) * 10;
    my = Math.cos(t * 24) * 5;
    rot = Math.sin(t * 30) * 3;
  }} else if (poseKey === "run") {{
    mx = Math.sin(t * 4.5) * 34;
    my = -Math.abs(Math.sin(t * 11)) * 22;
    rot = 6 + Math.sin(t * 11) * 4;
  }} else if (poseKey === "shocked") {{
    my = -Math.abs(Math.sin(localT * 6)) * 18;
    const punch = 1 + Math.max(0, 1 - localT * 3) * 0.14;
    scX = punch; scY = punch;
  }} else if (poseKey === "happy" || poseKey === "wave") {{
    my = -Math.abs(Math.sin(t * 5.2)) * 18;
    rot = Math.sin(t * 3.8) * 5;
  }} else if (poseKey === "ok") {{
    my = Math.sin(t * 3.6) * 10;
    rot = Math.sin(t * 2.5) * 2.5;
  }} else if (poseKey === "think") {{
    my = Math.sin(t * 2.2) * 12;
    rot = -4 + Math.sin(t * 1.8) * 3;
  }} else {{
    my = Math.sin(t * 2.8) * 9;
  }}

  // Subtle voice-reactive squash & stretch!
  const vBounce = 1 + rms * 0.06;
  const wrap = document.getElementById("mascot-wrap");
  wrap.style.transform = `translate(${{mx.toFixed(1)}}px, ${{my.toFixed(1)}}px) rotate(${{rot.toFixed(2)}}deg) scale(${{(enterScale * scX * (1 / Math.sqrt(vBounce))).toFixed(3)}}, ${{(enterScale * scY * vBounce).toFixed(3)}})`;

  const floor = document.getElementById("mascot-floor");
  floor.style.transform = `translateX(${{mx.toFixed(1)}}px) scale(${{(0.92 + rms * 0.2).toFixed(3)}})`;

  // Update waveform bars
  for (let i = 0; i < wBars.length; i++) {{
    const center = 1 - Math.abs(i - 14.5) / 15.5;
    const wobble = 0.35 + 0.65 * Math.abs(Math.sin(t * 9.5 + i * 0.48));
    const h = 12 + (rms * 78 + 10) * center * wobble;
    wBars[i].style.height = h.toFixed(1) + "px";
  }}

  // Update karaoke subtitles (show window of ~10 words around active word)
  const words = sc.words || [];
  let activeIdx = 0;
  for (let i = 0; i < words.length; i++) {{
    if (t >= words[i].s && t <= words[i].e) {{ activeIdx = i; break; }}
    if (t > words[i].e) activeIdx = i;
  }}
  const winSize = 10;
  const chunkIdx = Math.floor(activeIdx / winSize);
  const sIdx = chunkIdx * winSize;
  const eIdx = Math.min(words.length, sIdx + winSize);
  let html = "";
  for (let i = sIdx; i < eIdx; i++) {{
    const cls = i === activeIdx ? "word active" : (i < activeIdx ? "word past" : "word");
    html += `<span class="${{cls}}">${{words[i].w}}</span> `;
  }}
  document.getElementById("sub-text").innerHTML = html;

  // Live dot pulse
  document.getElementById("live-dot").style.opacity = (0.45 + 0.55 * Math.abs(Math.sin(t * 4))).toFixed(2);
}};

// Initial frame
window.__setTime(0);
</script>
</body>
</html>
"""


def main():
    if len(sys.argv) < 2:
        print("Usage: python render_motion.py /tmp/payload.json")
        sys.exit(1)

    payload_path = Path(sys.argv[1])
    payload = json.loads(payload_path.read_text(encoding="utf-8"))

    topic_id = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(payload.get("topic_id", "packetbi-short"))).strip("-") or "packetbi-short"
    title = clean_text(payload.get("title", "Cảnh báo an ninh mạng hôm nay"))
    voice_script = clean_text(payload.get("voice_script", ""))
    source_url = str(payload.get("source_url", "PacketBi"))
    source_label = re.sub(r"^https?://(www\.)?", "", source_url).split("/")[0] or "PacketBi"

    if not voice_script:
        raise RuntimeError("voice_script is empty!")

    out_dir = ROOT_DIR / "out"
    work_dir = out_dir / f"work-{topic_id}"
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    out_mp4 = out_dir / f"{topic_id}.mp4"

    # 1. Group sentences into calm scenes
    sentences = split_sentences(voice_script)
    min_words = max(14, int(MIN_SCENE_SEC * 2.5))
    scene_texts = group_scenes(sentences, target_min_words=min_words)
    print(f"Prepared {len(scene_texts)} calm scenes (MIN_SCENE_SEC={MIN_SCENE_SEC}s)")

    # 2. Synthesize audio per scene with VieNeu-TTS
    wav_paths = []
    scene_durs = []
    for i, stxt in enumerate(scene_texts):
        wp = work_dir / f"scene_{i:02d}.wav"
        print(f"TTS scene {i+1}/{len(scene_texts)}: {stxt[:60]}...")
        synthesize_tts(stxt, wp)
        _, dur, _ = read_wav_info(wp)
        wav_paths.append(wp)
        scene_durs.append(dur)

    merged_wav = work_dir / "voice_full.wav"
    pause_sec = 0.22
    sr, total_dur, samples = concat_wavs(wav_paths, merged_wav, pause_sec=pause_sec)
    total_frames = int(math.ceil(total_dur * FPS))
    rms_env = build_rms_envelope(samples, total_frames)
    print(f"Merged audio: {total_dur:.2f}s ({total_frames} frames @ {FPS}fps)")

    # 3. Build timeline & HTML stage
    timeline, _ = build_scene_timeline(scene_texts, scene_durs, pause_sec=pause_sec)
    pose_uris = load_pose_data_uris()
    html = build_html(title, source_label, timeline, total_dur, rms_env, pose_uris)
    html_path = work_dir / "stage.html"
    html_path.write_text(html, encoding="utf-8")

    # 4. Launch FFmpeg pipe + Playwright Chromium frame capture
    ffmpeg_cmd = [
        "ffmpeg", "-y",
        "-f", "image2pipe",
        "-vcodec", "mjpeg",
        "-framerate", str(FPS),
        "-i", "-",
        "-i", str(merged_wav),
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-shortest",
        "-movflags", "+faststart",
        str(out_mp4),
    ]
    ff = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE)

    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=1)
        page.goto(html_path.resolve().as_uri(), wait_until="load")
        for f in range(total_frames):
            t = f / float(FPS)
            page.evaluate(f"window.__setTime({t:.4f})")
            jpg = page.screenshot(type="jpeg", quality=88)
            ff.stdin.write(jpg)
            if f % (FPS * 5) == 0:
                print(f"Rendered {f}/{total_frames} frames ({t:.1f}s / {total_dur:.1f}s)")
        browser.close()

    ff.stdin.close()
    rc = ff.wait()
    if rc != 0:
        raise RuntimeError(f"FFmpeg exited with code {rc}")

    print(f"DONE! Video written to {out_mp4} ({out_mp4.stat().st_size / 1024 / 1024:.2f} MB)")


if __name__ == "__main__":
    main()
