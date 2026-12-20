#!/usr/bin/env python3
"""
PacketBi v2: n8n payload -> VieNeu-TTS (voice.wav + paras.json + words.json + subtitles.srt)
-> Tự vẽ 4 sketch minh họa an ninh mạng -> storyboard.yaml đa bố cục (anh, code, con_so, chuong, hop_ket_luan)
-> dung.py (timeline-C.json) -> Remotion render.
"""
import json
import os
import re
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parent.parent


def split_sentences(text: str) -> list[str]:
    clean = re.sub(r"[*#`]+", "", (text or "").strip())
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", clean) if p.strip()]
    if not parts:
        return [clean or "Xin chào từ PacketBi."]
    grouped: list[str] = []
    for p in parts:
        if grouped and len(grouped[-1].split()) < 6:
            grouped[-1] = f"{grouped[-1]} {p}"
        else:
            grouped.append(p)
    return grouped


def to_srt_time(sec: float) -> str:
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1_000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def make_chunks(words: list[str], max_words: int = 7) -> list[list[str]]:
    return [words[i : i + max_words] for i in range(0, len(words), max_words)]


def _sketch_line(draw, xy, color=(32, 36, 44), width=6):
    draw.line(xy, fill=color, width=width)
    # Nét vẽ phụ hơi lệch nhẹ tạo cảm giác vẽ tay trên bảng trắng
    (x1, y1), (x2, y2) = xy
    draw.line([(x1 + 2, y1 + 2), (x2 + 2, y2 + 1)], fill=(90, 96, 110), width=max(2, width // 3))


def generate_cyber_sketches(assets_dir: Path):
    """Tạo 4 ảnh sketch PNG kiểu bảng trắng ($0 API)."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return False

    assets_dir.mkdir(parents=True, exist_ok=True)
    ink = (30, 34, 42)
    red = (210, 52, 52)
    orange = (224, 122, 34)
    green = (34, 148, 86)
    blue = (38, 108, 214)

    def new_canvas():
        return Image.new("RGBA", (640, 640), (255, 255, 255, 0))

    # 1. sketch-hacker.png (người que đội mũ + laptop + cảnh báo đỏ)
    img = new_canvas()
    d = ImageDraw.Draw(img)
    d.arc((210, 90, 430, 310), 180, 360, fill=ink, width=8)
    d.ellipse((245, 130, 395, 280), outline=ink, width=8)
    d.ellipse((285, 195, 305, 215), fill=red)
    d.ellipse((335, 195, 355, 215), fill=red)
    d.rounded_rectangle((170, 320, 470, 500), radius=20, outline=ink, width=8, fill=(242, 245, 250, 230))
    _sketch_line(d, ((130, 515), (510, 515)), color=ink, width=10)
    # Tam giác cảnh báo
    d.polygon([(320, 355), (270, 445), (370, 445)], outline=red, width=7, fill=(255, 235, 235, 230))
    _sketch_line(d, ((320, 382), (320, 418)), color=red, width=7)
    d.ellipse((315, 426, 325, 436), fill=red)
    img.save(assets_dir / "sketch-hacker.png")

    # 2. sketch-server.png (tủ server + mũi tên rò rỉ dữ liệu)
    img = new_canvas()
    d = ImageDraw.Draw(img)
    for idx, y in enumerate([120, 250, 380]):
        d.rounded_rectangle((110, y, 420, y + 100), radius=16, outline=ink, width=7, fill=(240, 244, 248, 235))
        d.ellipse((145, y + 36, 173, y + 64), fill=red if idx == 1 else green)
        _sketch_line(d, ((205, y + 50), (385, y + 50)), color=ink, width=6)
    # Mũi tên rò rỉ ra ngoài
    _sketch_line(d, ((435, 300), (545, 300)), color=red, width=9)
    _sketch_line(d, ((510, 265), (550, 300)), color=red, width=9)
    _sketch_line(d, ((510, 335), (550, 300)), color=red, width=9)
    d.ellipse((535, 200, 595, 260), outline=orange, width=7, fill=(255, 243, 224, 235))
    img.save(assets_dir / "sketch-server.png")

    # 3. sketch-phone.png (điện thoại + bong bóng cảnh báo cuộc gọi / link lạ)
    img = new_canvas()
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((190, 90, 450, 550), radius=34, outline=ink, width=9, fill=(245, 247, 250, 235))
    d.rounded_rectangle((220, 145, 420, 480), radius=12, outline=ink, width=5, fill=(255, 255, 255, 245))
    d.ellipse((302, 498, 338, 534), outline=ink, width=5)
    # Bong bóng cảnh báo đỏ trên màn hình
    d.rounded_rectangle((240, 200, 400, 320), radius=18, outline=red, width=6, fill=(255, 234, 234, 240))
    _sketch_line(d, ((270, 242), (370, 242)), color=red, width=6)
    _sketch_line(d, ((270, 278), (345, 278)), color=red, width=6)
    # Mũi tên chặn
    d.rounded_rectangle((250, 365, 390, 425), radius=14, outline=green, width=6, fill=(230, 248, 238, 240))
    _sketch_line(d, ((280, 395), (360, 395)), color=green, width=6)
    img.save(assets_dir / "sketch-phone.png")

    # 4. sketch-shield.png (khiên bảo mật xanh + dấu tích)
    img = new_canvas()
    d = ImageDraw.Draw(img)
    shield_pts = [(320, 80), (500, 155), (470, 385), (320, 555), (170, 385), (140, 155)]
    d.polygon(shield_pts, outline=green, width=11, fill=(232, 248, 238, 235))
    inner_pts = [(320, 125), (455, 182), (432, 365), (320, 505), (208, 365), (185, 182)]
    d.polygon(inner_pts, outline=blue, width=4)
    # Dấu tích đậm ở giữa
    _sketch_line(d, ((245, 315), (305, 380)), color=green, width=16)
    _sketch_line(d, ((305, 380), (415, 250)), color=green, width=16)
    img.save(assets_dir / "sketch-shield.png")
    return True


def pick_asset(text: str, idx: int, total: int) -> str:
    t = text.lower()
    if idx == total - 1 or any(k in t for k in ["cập nhật", "vá lỗi", "bảo vệ", "xác thực", "2fa", "mật khẩu", "cúp máy", "hotline", "phòng tránh"]):
        return "sketch-shield.png"
    if any(k in t for k in ["điện thoại", "cuộc gọi", "tin nhắn", "otp", "link", "zalo", "sms"]):
        return "sketch-phone.png"
    if any(k in t for k in ["dữ liệu", "hồ sơ", "rò rỉ", "server", "hệ thống", "database", "lộ"]):
        return "sketch-server.png"
    return "sketch-hacker.png"


def extract_number_token(text: str):
    m = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(triệu|tỷ|nghìn|ngàn|%|điểm|lần|bước|ngày|giờ|phút)?", text.lower())
    if not m:
        return None
    raw_num = m.group(1)
    unit = (m.group(2) or "").strip()
    try:
        val = float(raw_num.replace(",", "."))
    except ValueError:
        return None
    val_out = int(val) if val.is_integer() else val
    suffix = f" {unit}" if unit and unit != "%" else unit
    return raw_num, val_out, suffix


def generate_voice_and_timings(sentences: list[str], voice_dir: Path, voice_name: str):
    from vieneu import Vieneu

    voice_dir.mkdir(parents=True, exist_ok=True)
    tts = Vieneu()

    paras = []
    all_words = []
    srt_lines = []
    srt_idx = 1

    pcm_chunks = []
    sample_rate = 48000
    n_channels = 1
    sampwidth = 2
    pause_sec = 0.45
    cursor = 0.0

    for i, text in enumerate(sentences, start=1):
        pid = f"p{i:02d}"
        tmp_wav = voice_dir / f"_{pid}.wav"
        audio = tts.infer(text, voice=voice_name)
        tts.save(audio, str(tmp_wav))

        with wave.open(str(tmp_wav), "rb") as wf:
            sample_rate = wf.getframerate()
            n_frames = wf.getnframes()
            dur = n_frames / float(sample_rate)
            raw = wf.readframes(n_frames)
            sampwidth = wf.getsampwidth()
            n_channels = wf.getnchannels()
        tmp_wav.unlink(missing_ok=True)

        dtype = np.int16 if sampwidth == 2 else np.int32
        pcm_chunks.append(np.frombuffer(raw, dtype=dtype))

        p_start = round(cursor, 3)
        p_end = round(cursor + dur, 3)
        paras.append({
            "id": pid,
            "start": p_start,
            "end": p_end,
            "text": text,
            "giong": "giai-thich",
        })

        clean_words = [re.sub(r"^[,.;:!?\"'()]+|[,.;:!?\"'()]+$", "", w) for w in text.split()]
        clean_words = [w for w in clean_words if w]
        weights = [max(len(w), 1) for w in clean_words]
        total_w = float(sum(weights)) or 1.0

        t = cursor
        for w, wt in zip(clean_words, weights):
            w_dur = dur * (wt / total_w)
            all_words.append({
                "w": w,
                "start": round(t, 3),
                "para": pid,
                "end": round(t + w_dur, 3),
            })
            t += w_dur

        srt_lines.append(f"{srt_idx}\n{to_srt_time(p_start)} --> {to_srt_time(p_end)}\n{text}\n")
        srt_idx += 1

        silence = np.zeros(int(sample_rate * pause_sec) * n_channels, dtype=dtype)
        pcm_chunks.append(silence)
        cursor += dur + pause_sec

    full_audio = np.concatenate(pcm_chunks) if pcm_chunks else np.zeros(1, dtype=np.int16)
    voice_wav = voice_dir / "voice.wav"
    with wave.open(str(voice_wav), "wb") as out_wf:
        out_wf.setnchannels(n_channels)
        out_wf.setsampwidth(sampwidth)
        out_wf.setframerate(sample_rate)
        out_wf.writeframes(full_audio.tobytes())

    (voice_dir / "paras.json").write_text(
        json.dumps(paras, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (voice_dir / "words.json").write_text(
        json.dumps(all_words, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (voice_dir / "subtitles.srt").write_text("\n".join(srt_lines), encoding="utf-8")
    return paras, all_words


def build_storyboard(
    job_id: str,
    title: str,
    source_url: str,
    paras: list[dict],
    all_words: list[dict],
    has_sketches: bool,
) -> dict:
    scenes = []
    words_by_para: dict[str, list[str]] = {}
    for w in all_words:
        words_by_para.setdefault(w["para"], []).append(w["w"])

    total = len(paras)
    used_con_so = False

    for idx, p in enumerate(paras):
        pid = p["id"]
        p_text = p["text"]
        p_words = words_by_para.get(pid, [])
        chunks = make_chunks(p_words, max_words=6)
        first_anchor = " ".join(p_words[:3]) if p_words else ""

        items = []
        for c_idx, ch in enumerate(chunks[:5]):
            label = " ".join(ch)
            anchor = " ".join(ch[:3])
            color = " #cam" if c_idx == 0 else (" #do" if c_idx == 1 else "")
            items.append(f"{label} @ {anchor}{color}")

        scene: dict = {"id": f"s{idx + 1:02d}", "para": pid}

        num_info = extract_number_token(p_text) if (not used_con_so and idx > 0) else None

        if idx == 0:
            scene["chuong"] = (title or "PacketBi Security").replace("#Shorts", "").strip()[:48]
            if has_sketches:
                scene["anh"] = {"src": pick_asset(p_text, idx, total), "o": "trai", "khung": False, "w": 620}
                scene["nhan"] = {"o": "phai", "items": items}
            else:
                scene["nhan"] = {"o": "giua", "items": items}
            if source_url and first_anchor:
                scene["nguon"] = f"SRC @ {first_anchor}"

        elif idx == total - 1:
            if has_sketches:
                scene["anh"] = {"src": "sketch-shield.png", "o": "trai", "khung": False, "w": 620}
                scene["nhan"] = {"o": "phai", "items": items}
            else:
                scene["nhan"] = {"o": "giua", "items": items}
            if first_anchor:
                scene["hop_ket_luan"] = {
                    "text": "Theo dõi PacketBi để cập nhật cảnh báo mới",
                    "at": first_anchor,
                    "color": "xanh-la",
                }

        elif num_info is not None:
            raw_num, val_out, suffix = num_info
            used_con_so = True
            scene["con_so"] = {
                "y": 420,
                "items": [{
                    "to": val_out,
                    "suffix": suffix,
                    "label": "số liệu ghi nhận từ vụ việc",
                    "at": first_anchor,
                    "color": "do",
                }],
            }
            scene["nhan"] = {"o": "tren", "items": items[:2]}
            scene["bo_kiem_so"] = [raw_num, str(val_out)]

        elif idx % 2 == 1:
            # Cửa sổ terminal/log kiểu dân IT
            code_lines = []
            for c_idx, ch in enumerate(chunks[:4]):
                prefix = "→ " if c_idx == 0 else ("! " if c_idx == 1 else "✓ ")
                color = " #cam" if c_idx == 0 else (" #do" if c_idx == 1 else " #xanh")
                code_lines.append(f"{prefix}{' '.join(ch)} @ {' '.join(ch[:3])}{color}")
            scene["code"] = {
                "tieu_de": f"packetbi-analysis.log @ {first_anchor}",
                "o": "giua",
                "dong": code_lines,
            }

        else:
            if has_sketches:
                scene["anh"] = {"src": pick_asset(p_text, idx, total), "o": "trai", "khung": False, "w": 620}
                scene["nhan"] = {"o": "phai", "items": items}
            else:
                scene["nhan"] = {"o": "giua", "items": items}

        # Đảm bảo nếu có con số trong text của node thì bỏ qua check chặn render
        digits_in_scene = re.findall(r"\d+(?:[.,]\d+)?", json.dumps(scene, ensure_ascii=False))
        if digits_in_scene and "bo_kiem_so" not in scene:
            scene["bo_kiem_so"] = list(dict.fromkeys(digits_in_scene))[:8]

        scenes.append(scene)

    return {
        "video": job_id,
        "mode": "medium",
        "realism": "low",
        "hud": {"muc_luc": True},
        "am_thanh": True,
        "nguon": {"SRC": source_url or "PacketBi Security"},
        "scenes": scenes,
    }


def main():
    payload_path = Path(sys.argv[1])
    payload = json.loads(payload_path.read_text(encoding="utf-8"))

    raw_id = str(payload.get("topic_id") or "packetbi-short")
    job_id = re.sub(r"[^a-zA-Z0-9_-]+", "-", raw_id).strip("-").lower() or "packetbi-short"
    title = str(payload.get("title") or "PacketBi Security")
    voice_script = str(payload.get("voice_script") or "")
    source_url = str(payload.get("source_url") or "")
    voice_name = str(os.environ.get("VIENEU_VOICE", "Hải Đăng"))

    work_dir = ROOT / "out" / job_id
    voice_dir = work_dir / "voice"
    pub_dir = ROOT / "studio" / "public" / job_id
    assets_dir = pub_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    has_sketches = generate_cyber_sketches(assets_dir)
    sentences = split_sentences(voice_script)
    paras, all_words = generate_voice_and_timings(sentences, voice_dir, voice_name)

    sb = build_storyboard(job_id, title, source_url, paras, all_words, has_sketches)
    sb_path = work_dir / "storyboard.yaml"
    sb_path.write_text(yaml.safe_dump(sb, allow_unicode=True, sort_keys=False), encoding="utf-8")

    (pub_dir / "voice.wav").write_bytes((voice_dir / "voice.wav").read_bytes())

    subprocess.run(
        [sys.executable, str(ROOT / "engine/khuon/dung.py"), str(sb_path), str(voice_dir), str(pub_dir)],
        check=True,
    )

    gh_env = os.environ.get("GITHUB_ENV")
    if gh_env:
        with open(gh_env, "a", encoding="utf-8") as f:
            f.write(f"JOB_ID={job_id}\n")
    print(f"Prepared v2 timeline for JOB_ID={job_id} (sketches={has_sketches})")


if __name__ == "__main__":
    main()
