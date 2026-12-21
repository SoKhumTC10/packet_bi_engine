#!/usr/bin/env python3
"""
PacketBi Stickman 2D Renderer (9:16 Vertical - 1080x1920, $0 API)
- VieNeu-TTS voiceover (CPU/ONNX)
- Real source webpage screenshot via Playwright (safe fallback)
- Smooth dynamic scene pacing (MIN_SCENE_SEC, no frantic cutting)
- Animated PacketBi stickman + live RMS waveform + Vietnamese karaoke subtitles
- Direct FFmpeg pipe -> out/<job_id>.mp4
"""
import json
import math
import os
import re
import subprocess
import sys
import textwrap
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
W, H = 1080, 1920
FPS = 15

# Palette - Dark Cyber PacketBi
BG = (11, 16, 32)
GRID = (22, 34, 58)
CARD_BG = (18, 27, 48, 235)
CYAN = (56, 189, 248)
CYAN_DIM = (24, 92, 130)
WHITE = (241, 245, 249)
MUTED = (148, 163, 184)
RED = (244, 63, 94)
GREEN = (34, 197, 94)
AMBER = (245, 158, 11)


def load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    candidates = [
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def split_into_scenes(text: str, min_words: int = 20) -> list[str]:
    clean = re.sub(r"[*#`]+", "", (text or "").strip())
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean) if s.strip()]
    if not sents:
        return [clean or "Cảnh báo bảo mật mới từ PacketBi."]
    scenes: list[str] = []
    for s in sents:
        if scenes and len(scenes[-1].split()) < min_words:
            scenes[-1] = f"{scenes[-1]} {s}"
        else:
            scenes.append(s)
    # Nếu cảnh cuối quá ngắn thì gộp vào cảnh trước để tránh giật cảnh cuối
    if len(scenes) > 1 and len(scenes[-1].split()) < 10:
        scenes[-2] = f"{scenes[-2]} {scenes[-1]}"
        scenes.pop()
    return scenes


def detect_mood(text: str, idx: int, total: int) -> str:
    t = text.lower()
    if idx == total - 1 or any(k in t for k in ["cập nhật", "vá", "bảo vệ", "xác thực", "2fa", "mật khẩu", "cúp máy", "hotline", "phòng", "an toàn"]):
        return "shield"
    if any(k in t for k in ["rò rỉ", "lộ", "tấn công", "hacker", "lừa đảo", "nguy hiểm", "cve", "mã độc", "lỗ hổng", "bị hack"]):
        return "alert"
    return "explain"


def capture_source_screenshot(source_url: str, out_path: Path) -> bool:
    if not source_url or not source_url.startswith(("http://", "https://")):
        return False
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            page.goto(source_url, wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(1500)
            page.screenshot(path=str(out_path), full_page=False)
            browser.close()
        return out_path.exists() and out_path.stat().st_size > 15_000
    except Exception as exc:
        print(f"[WARN] Playwright screenshot failed: {exc}")
        return False


def synthesize_scenes(scene_texts: list[str], voice_dir: Path, voice_name: str, min_scene_sec: float):
    from vieneu import Vieneu

    voice_dir.mkdir(parents=True, exist_ok=True)
    tts = Vieneu()

    scene_meta = []
    pcm_chunks = []
    sample_rate, n_channels, sampwidth = 48000, 1, 2
    pause_sec = 0.45
    cursor = 0.0

    for i, text in enumerate(scene_texts):
        tmp_wav = voice_dir / f"_s{i:02d}.wav"
        audio = tts.infer(text, voice=voice_name)
        tts.save(audio, str(tmp_wav))

        with wave.open(str(tmp_wav), "rb") as wf:
            sample_rate = wf.getframerate()
            n_frames = wf.getnframes()
            raw = wf.readframes(n_frames)
            sampwidth = wf.getsampwidth()
            n_channels = wf.getnchannels()
            dur = n_frames / float(sample_rate)
        tmp_wav.unlink(missing_ok=True)

        dtype = np.int16 if sampwidth == 2 else np.int32
        arr = np.frombuffer(raw, dtype=dtype)
        pcm_chunks.append(arr)

        # Đảm bảo mỗi khung hình không quá ngắn gây rối mắt (nếu câu ngắn thì giữ tĩnh thêm 1 chút)
        pad_tail = pause_sec + max(0.0, min_scene_sec - (dur + pause_sec)) if len(scene_texts) > 1 and i == 0 else pause_sec
        silence = np.zeros(int(sample_rate * pad_tail) * n_channels, dtype=dtype)
        pcm_chunks.append(silence)

        words = [w for w in text.split() if w.strip()]
        weights = [max(len(w), 1) for w in words]
        total_w = float(sum(weights)) or 1.0
        w_timings = []
        wt_cursor = cursor
        for w, wt in zip(words, weights):
            wd = dur * (wt / total_w)
            w_timings.append((w, wt_cursor, wt_cursor + wd))
            wt_cursor += wd

        scene_meta.append({
            "idx": i,
            "text": text,
            "start": cursor,
            "end": cursor + dur + pad_tail,
            "talk_end": cursor + dur,
            "mood": detect_mood(text, i, len(scene_texts)),
            "words": w_timings,
        })
        cursor += dur + pad_tail

    full_audio = np.concatenate(pcm_chunks)
    voice_wav = voice_dir / "voice.wav"
    with wave.open(str(voice_wav), "wb") as out_wf:
        out_wf.setnchannels(n_channels)
        out_wf.setsampwidth(sampwidth)
        out_wf.setframerate(sample_rate)
        out_wf.writeframes(full_audio.tobytes())

    # Tính RMS theo từng khung hình (FPS=15) để nhân vật & sóng âm nhảy đúng giọng thật
    mono = full_audio.astype(np.float32)
    if n_channels > 1:
        mono = mono.reshape(-1, n_channels).mean(axis=1)
    max_abs = float(np.max(np.abs(mono))) or 1.0
    mono /= max_abs

    total_frames = max(1, int(math.ceil(cursor * FPS)))
    samples_per_frame = max(1, int(sample_rate / FPS))
    rms = np.zeros(total_frames, dtype=np.float32)
    for f_idx in range(total_frames):
        s0 = f_idx * samples_per_frame
        s1 = min(len(mono), s0 + samples_per_frame)
        if s1 > s0:
            rms[f_idx] = float(np.sqrt(np.mean(mono[s0:s1] ** 2)))
    peak = float(np.percentile(rms, 95)) or 1.0
    rms = np.clip(rms / peak, 0.0, 1.0)

    return voice_wav, scene_meta, rms, total_frames


def make_base_bg() -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    # Lưới cyber tinh tế
    step = 72
    for x in range(0, W, step):
        d.line([(x, 0), (x, H)], fill=GRID, width=1)
    for y in range(0, H, step):
        d.line([(0, y), (W, y)], fill=GRID, width=1)
    # Điểm giao dấu cộng mờ
    for x in range(step, W, step * 2):
        for y in range(step, H, step * 2):
            d.line([(x - 6, y), (x + 6, y)], fill=(38, 60, 96), width=2)
            d.line([(x, y - 6), (x, y + 6)], fill=(38, 60, 96), width=2)
    return img


def draw_stickman(d: ImageDraw.ImageDraw, cx: int, cy: int, t: float, amp: float, mood: str):
    bob = int(math.sin(t * 2.8) * 6)
    head_y = cy - 170 + bob
    body_top = head_y + 72
    body_bot = body_top + 150

    accent = GREEN if mood == "shield" else (RED if mood == "alert" else CYAN)

    # Bóng mờ dưới chân
    d.ellipse((cx - 110, body_bot + 132, cx + 110, body_bot + 162), fill=(6, 10, 22))

    # Vòng sóng nói phát ra gần đầu
    if amp > 0.08:
        for r_idx in range(2):
            rad = 95 + r_idx * 28 + int(amp * 22)
            d.arc((cx - rad + 20, head_y - rad, cx + rad + 20, head_y + rad), -38, 38, fill=accent, width=4)

    # Chân
    d.line([(cx, body_bot), (cx - 64, body_bot + 145)], fill=WHITE, width=22)
    d.line([(cx, body_bot), (cx + 64, body_bot + 145)], fill=WHITE, width=22)
    d.ellipse((cx - 90, body_bot + 132, cx - 42, body_bot + 156), fill=WHITE)
    d.ellipse((cx + 42, body_bot + 132, cx + 90, body_bot + 156), fill=WHITE)

    # Thân
    d.line([(cx, body_top), (cx, body_bot)], fill=WHITE, width=28)
    # Huy hiệu PacketBi trên ngực
    d.rounded_rectangle((cx - 18, body_top + 38, cx + 18, body_top + 82), radius=8, fill=BG, outline=CYAN, width=3)

    # Tay trái (cử chỉ nhịp nói)
    wave_ang = math.sin(t * 3.4) * 18 + amp * 26
    lx = cx - 120
    ly = body_top + 18 - int(wave_ang)
    d.line([(cx, body_top + 12), (cx - 66, body_top + 52)], fill=WHITE, width=20)
    d.line([(cx - 66, body_top + 52), (lx, ly)], fill=WHITE, width=20)
    d.ellipse((lx - 14, ly - 14, lx + 14, ly + 14), fill=WHITE)

    # Tay phải + đạo cụ theo tâm trạng
    if mood == "shield":
        rx, ry = cx + 118, body_top + 46
        d.line([(cx, body_top + 12), (rx, ry)], fill=WHITE, width=20)
        # Khiên xanh bảo mật phát sáng
        sx, sy = cx + 150, body_top + 52
        pts = [(sx, sy - 86), (sx + 78, sy - 50), (sx + 66, sy + 42), (sx, sy + 102), (sx - 66, sy + 42), (sx - 78, sy - 50)]
        d.polygon(pts, fill=(14, 52, 38), outline=GREEN, width=8)
        d.line([(sx - 28, sy + 4), (sx - 6, sy + 28)], fill=GREEN, width=10)
        d.line([(sx - 6, sy + 28), (sx + 34, sy - 22)], fill=GREEN, width=10)
    elif mood == "alert":
        rx, ry = cx + 112, body_top - 36 - int(math.sin(t * 4.5) * 10)
        d.line([(cx, body_top + 12), (cx + 68, body_top + 28)], fill=WHITE, width=20)
        d.line([(cx + 68, body_top + 28), (rx, ry)], fill=WHITE, width=20)
        # Tam giác cảnh báo đỏ
        tx, ty = cx + 160, body_top - 78
        d.polygon([(tx, ty - 48), (tx - 46, ty + 32), (tx + 46, ty + 32)], fill=(70, 18, 28), outline=RED, width=6)
        d.line([(tx, ty - 22), (tx, ty + 8)], fill=WHITE, width=6)
        d.ellipse((tx - 4, ty + 16, tx + 4, ty + 24), fill=WHITE)
    else:
        rx, ry = cx + 124, body_top - 10 + int(math.sin(t * 2.5) * 16)
        d.line([(cx, body_top + 12), (cx + 66, body_top + 48)], fill=WHITE, width=20)
        d.line([(cx + 66, body_top + 48), (rx, ry)], fill=WHITE, width=20)
        d.ellipse((rx - 14, ry - 14, rx + 14, ry + 14), fill=WHITE)

    # Đầu (khối tròn trắng + kính đen + mắt cyan)
    d.ellipse((cx - 72, head_y - 72, cx + 72, head_y + 72), fill=WHITE, outline=accent, width=5)
    d.rounded_rectangle((cx - 50, head_y - 26, cx + 50, head_y + 18), radius=18, fill=(15, 23, 42))
    eye_h = 4 if int(t * 2.3) % 9 == 0 else 13
    d.rounded_rectangle((cx - 32, head_y - eye_h, cx - 10, head_y + eye_h - 4), radius=5, fill=CYAN)
    d.rounded_rectangle((cx + 10, head_y - eye_h, cx + 32, head_y + eye_h - 4), radius=5, fill=CYAN)
    # Miệng nhép theo độ lớn âm thanh thật
    mouth_h = 2 + int(amp * 12)
    d.rounded_rectangle((cx - 16, head_y + 32 - mouth_h // 2, cx + 16, head_y + 32 + mouth_h), radius=5, fill=accent)


def draw_waveform(d: ImageDraw.ImageDraw, y_mid: int, amp: float, t: float):
    n_bars = 34
    bar_w = 14
    gap = 12
    total_w = n_bars * bar_w + (n_bars - 1) * gap
    x0 = (W - total_w) // 2
    for i in range(n_bars):
        dist = abs(i - (n_bars - 1) / 2.0) / ((n_bars - 1) / 2.0)
        envelope = max(0.18, 1.0 - dist * 0.72)
        wave_mod = 0.55 + 0.45 * abs(math.sin(t * 6.5 + i * 0.55))
        h = int(12 + envelope * wave_mod * (24 + amp * 112))
        x = x0 + i * (bar_w + gap)
        color = CYAN if h > 36 else CYAN_DIM
        d.rounded_rectangle((x, y_mid - h // 2, x + bar_w, y_mid + h // 2), radius=7, fill=color)


def main():
    payload = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    raw_id = str(payload.get("topic_id") or "packetbi-short")
    job_id = re.sub(r"[^a-zA-Z0-9_-]+", "-", raw_id).strip("-").lower() or "packetbi-short"
    title = str(payload.get("title") or "Cảnh báo an ninh mạng").replace("#Shorts", "").strip()
    voice_script = str(payload.get("voice_script") or "")
    source_url = str(payload.get("source_url") or "")
    voice_name = str(os.environ.get("VIENEU_VOICE", "Hải Đăng"))
    min_scene_sec = float(os.environ.get("MIN_SCENE_SEC", "8.0"))

    out_dir = ROOT / "out"
    work_dir = out_dir / job_id
    voice_dir = work_dir / "voice"
    work_dir.mkdir(parents=True, exist_ok=True)

    shot_path = work_dir / "source_shot.png"
    shot_img = None
    if capture_source_screenshot(source_url, shot_path):
        raw_shot = Image.open(shot_path).convert("RGB")
        raw_shot.thumbnail((880, 420))
        shot_img = raw_shot

    scenes_text = split_into_scenes(voice_script, min_words=20)
    voice_wav, scene_meta, rms, total_frames = synthesize_scenes(
        scenes_text, voice_dir, voice_name, min_scene_sec
    )

    base_bg = make_base_bg()
    f_badge = load_font(30, bold=True)
    f_title = load_font(42, bold=True)
    f_body = load_font(34, bold=False)
    f_sub = load_font(44, bold=True)
    f_src = load_font(24, bold=False)

    out_mp4 = out_dir / f"{job_id}.mp4"
    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{W}x{H}",
        "-r", str(FPS),
        "-i", "-",
        "-i", str(voice_wav),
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
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    # Thanh tiêu đề kênh nhỏ ở trên cùng
    short_title = title[:52] + ("…" if len(title) > 52 else "")
    title_lines = textwrap.wrap(short_title, width=28)[:2]

    for f_idx in range(total_frames):
        t = f_idx / float(FPS)
        amp = float(rms[f_idx])
        sc = scene_meta[-1]
        for s in scene_meta:
            if s["start"] <= t < s["end"]:
                sc = s
                break

        mood = sc["mood"]
        accent = GREEN if mood == "shield" else (RED if mood == "alert" else CYAN)
        badge_txt = "PHÒNG THỦ · PACKETBI" if mood == "shield" else ("CẢNH BÁO · PACKETBI" if mood == "alert" else "PHÂN TÍCH · PACKETBI")

        frame = base_bg.copy()
        d = ImageDraw.Draw(frame, "RGBA")

        # 1. Thẻ thông tin / dẫn chứng phía trên (y: 90 -> 670)
        card_box = (64, 96, W - 64, 668)
        d.rounded_rectangle(card_box, radius=32, fill=CARD_BG, outline=accent, width=4)
        d.rounded_rectangle((96, 128, 490, 184), radius=18, fill=accent)
        d.text((120, 140), badge_txt, font=f_badge, fill=BG if mood != "alert" else WHITE)

        if sc["idx"] == 0 and shot_img is not None:
            sx = (W - shot_img.width) // 2
            frame.paste(shot_img, (sx, 206))
            d.rounded_rectangle((sx - 3, 203, sx + shot_img.width + 3, 206 + shot_img.height + 3), radius=10, outline=CYAN, width=3)
        else:
            ty = 216
            for line in title_lines:
                d.text((98, ty), line, font=f_title, fill=WHITE)
                ty += 56
            # Hiện 3 dòng ý chính trích từ đoạn hiện tại (sáng dần theo tiến độ cảnh)
            prog = (t - sc["start"]) / max(0.1, sc["talk_end"] - sc["start"])
            bullets = textwrap.wrap(sc["text"], width=38)[:4]
            by = max(ty + 18, 355)
            for b_idx, bl in enumerate(bullets):
                lit = prog >= (b_idx / max(1, len(bullets))) - 0.1
                col = WHITE if lit else MUTED
                d.ellipse((100, by + 13, 118, by + 31), fill=accent if lit else GRID)
                d.text((134, by), bl, font=f_body, fill=col)
                by += 62

        if source_url:
            src_label = f"Nguồn: {re.sub(r'^https?://', '', source_url)[:54]}"
            d.text((98, 620), src_label, font=f_src, fill=MUTED)

        # 2. Nhân vật người que PacketBi ở giữa
        draw_stickman(d, W // 2 - 14, 1020, t, amp, mood)

        # 3. Sóng âm thanh nhảy theo giọng thật
        draw_waveform(d, 1410, amp, t)

        # 4. Hộp phụ đề karaoke phía dưới (y: 1500 -> 1785)
        w_list = sc["words"]
        active_i = 0
        for wi, (_, ws, we) in enumerate(w_list):
            if t >= ws:
                active_i = wi
        group_sz = 7
        g_start = (active_i // group_sz) * group_sz
        g_words = w_list[g_start : g_start + group_sz]

        d.rounded_rectangle((56, 1500, W - 56, 1770), radius=34, fill=(10, 16, 30, 232), outline=CYAN_DIM, width=3)
        if g_words:
            # Đo độ rộng để căn giữa đẹp và tô màu từ đang đọc
            tokens = [(w, g_start + k == active_i) for k, (w, _, _) in enumerate(g_words)]
            lines_tok: list[list[tuple[str, bool]]] = [[]]
            cur_w = 0
            max_line_w = W - 180
            space_w = d.textlength(" ", font=f_sub)
            for tok in tokens:
                tw = d.textlength(tok[0], font=f_sub)
                if lines_tok[-1] and cur_w + space_w + tw > max_line_w:
                    lines_tok.append([tok])
                    cur_w = tw
                else:
                    lines_tok[-1].append(tok)
                    cur_w += (space_w if len(lines_tok[-1]) > 1 else 0) + tw
            total_h = len(lines_tok) * 62
            sy = 1635 - total_h // 2
            for lt in lines_tok:
                lw = sum(d.textlength(tok[0], font=f_sub) for tok in lt) + space_w * max(0, len(lt) - 1)
                sx = (W - lw) / 2
                for word, is_active in lt:
                    d.text((sx, sy), word, font=f_sub, fill=CYAN if is_active else WHITE)
                    sx += d.textlength(word, font=f_sub) + space_w
                sy += 62

        proc.stdin.write(frame.tobytes())

    proc.stdin.close()
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg failed with exit code {rc}")

    gh_env = os.environ.get("GITHUB_ENV")
    if gh_env:
        with open(gh_env, "a", encoding="utf-8") as f:
            f.write(f"JOB_ID={job_id}\n")
    print(f"Rendered 9:16 stickman video: {out_mp4} ({total_frames} frames)")


if __name__ == "__main__":
    main()
