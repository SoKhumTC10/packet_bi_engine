#!/usr/bin/env python3
"""
Tự động chuyển payload từ n8n -> VieNeu-TTS (voice.wav + paras.json + words.json + subtitles.srt)
-> storyboard.yaml -> dung.py (timeline-C.json) -> sẵn sàng cho Remotion render.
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
    # Gom các câu quá ngắn (< 6 từ) để tránh cảnh quá ngắn hoặc giật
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


def make_chunks(words: list[str], max_words: int = 8) -> list[list[str]]:
    return [words[i : i + max_words] for i in range(0, len(words), max_words)]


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
        arr = np.frombuffer(raw, dtype=dtype)
        pcm_chunks.append(arr)

        p_start = round(cursor, 3)
        p_end = round(cursor + dur, 3)
        paras.append({
            "id": pid,
            "start": p_start,
            "end": p_end,
            "text": text,
            "giong": "giai-thich",
        })

        # Tách từ và phân bổ thời lượng theo số ký tự để neo "@ phrase" luôn khớp 100%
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

        # Chèn khoảng nghỉ ngắn giữa các đoạn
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


def build_storyboard(job_id: str, title: str, source_url: str, paras: list[dict], all_words: list[dict]) -> dict:
    scenes = []
    words_by_para: dict[str, list[str]] = {}
    for w in all_words:
        words_by_para.setdefault(w["para"], []).append(w["w"])

    for idx, p in enumerate(paras):
        pid = p["id"]
        p_words = words_by_para.get(pid, [])
        chunks = make_chunks(p_words, max_words=7)
        items = []
        for c_idx, ch in enumerate(chunks[:5]):
            label = " ".join(ch)
            anchor = " ".join(ch[:3])
            color = " #cam" if c_idx == 0 and idx == 0 else (" #do" if c_idx == 1 else "")
            items.append(f"{label} @ {anchor}{color}")

        scene = {
            "id": f"s{idx + 1:02d}",
            "para": pid,
            "nhan": {"o": "giua", "items": items},
        }
        if idx == 0:
            scene["chuong"] = (title or "PacketBi Security").replace("#Shorts", "").strip()[:48]
        if idx == len(paras) - 1:
            tail_anchor = " ".join(p_words[:3]) if p_words else ""
            if tail_anchor:
                scene["hop_ket_luan"] = {
                    "text": "Theo dõi PacketBi để cập nhật cảnh báo mới",
                    "at": tail_anchor,
                    "color": "xanh-la",
                }
        if source_url and idx == 0:
            first_anchor = " ".join(p_words[:3]) if p_words else ""
            if first_anchor:
                scene["nguon"] = f"SRC @ {first_anchor}"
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
    (pub_dir / "assets").mkdir(parents=True, exist_ok=True)

    sentences = split_sentences(voice_script)
    paras, all_words = generate_voice_and_timings(sentences, voice_dir, voice_name)

    sb = build_storyboard(job_id, title, source_url, paras, all_words)
    sb_path = work_dir / "storyboard.yaml"
    sb_path.write_text(yaml.safe_dump(sb, allow_unicode=True, sort_keys=False), encoding="utf-8")

    # Copy voice.wav vào thư mục public cho Remotion
    (pub_dir / "voice.wav").write_bytes((voice_dir / "voice.wav").read_bytes())

    # Gọi engine dung.py dựng timeline-C.json
    subprocess.run(
        [sys.executable, str(ROOT / "engine/khuon/dung.py"), str(sb_path), str(voice_dir), str(pub_dir)],
        check=True,
    )

    # Xuất job_id ra biến môi trường cho bước Remotion trong GitHub Actions
    gh_env = os.environ.get("GITHUB_ENV")
    if gh_env:
        with open(gh_env, "a", encoding="utf-8") as f:
            f.write(f"JOB_ID={job_id}\n")
    print(f"Prepared timeline for JOB_ID={job_id}")


if __name__ == "__main__":
    main()
