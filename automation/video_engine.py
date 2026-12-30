"""
Automated Video Production Engine for WhereMyDollarGo
Generates 1080x1920 vertical Shorts with voiceover (edge-tts), visual animated cards,
data breakdowns, and burned-in captions, then publishes/schedules to YouTube.
"""
import os
import sys
import json
import asyncio
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "renders"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Color Palette (WhereMyDollarGo Brand)
NAVY_BG = (11, 15, 25)
CARD_BG = (15, 23, 42)
TEAL_ACCENT = (16, 185, 129)
CYAN_ACCENT = (56, 189, 248)
GOLD_ACCENT = (245, 158, 11)
TEXT_WHITE = (248, 250, 252)
TEXT_MUTED = (148, 163, 184)

def get_font(size):
    font_candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/calibrib.ttf",
        "arialbd.ttf",
        "DejaVuSans-Bold.ttf",
    ]
    for p in font_candidates:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    try:
        return ImageFont.load_default()
    except Exception:
        return None

THEME_PALETTES = {
    "dark_xray": {
        "bg": (11, 15, 25),
        "card": (15, 23, 42),
        "accent": (245, 158, 11),
        "accent2": (56, 189, 248),
        "badge": "WHERE MY DOLLAR GO • WEALTH X-RAY",
    },
    "crimson_alert": {
        "bg": (17, 17, 19),
        "card": (28, 28, 34),
        "accent": (250, 204, 21),
        "accent2": (239, 68, 68),
        "badge": "WARNING: MONEY TRAP • @WHEREMYDOLLARGO",
    },
    "emerald_hack": {
        "bg": (6, 22, 18),
        "card": (11, 36, 30),
        "accent": (16, 185, 129),
        "accent2": (250, 204, 21),
        "badge": "DOLLAR HACK • @WHEREMYDOLLARGO",
    },
}

async def synthesize_voice(text, output_audio_path, voice="en-US-AndrewNeural", rate="+12%"):
    import edge_tts
    comm = edge_tts.Communicate(text, voice, rate=rate, pitch="-1Hz")
    await comm.save(str(output_audio_path))
    print(f"[VOICE] Synthesized audio ({voice}, {rate}) to {output_audio_path}")

def get_audio_duration(audio_path):
    cmd = [
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path)
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(res.stdout.strip())

def create_slide_image(title, subtitle, metric_label, metric_val, detail_lines, progress_pct, output_path, theme="dark_xray", takeaway_text=""):
    pal = THEME_PALETTES.get(theme, THEME_PALETTES["dark_xray"])
    bg_col = pal["bg"]
    card_col = pal["card"]
    acc1 = pal["accent"]
    acc2 = pal["accent2"]

    w, h = 1080, 1920
    im = Image.new("RGB", (w, h), color=bg_col)
    draw = ImageDraw.Draw(im)

    # Crisp top accent stripe (replaces solid blob that hid the header/progress bar)
    draw.rectangle([(0, 0), (w, 16)], fill=acc1)
    draw.rectangle([(0, 16), (w, 22)], fill=acc2)

    # Top brand header pill badge
    header_font = get_font(30)
    badge_txt = pal["badge"]
    draw.rounded_rectangle([(80, 68), (w - 80, 138)], radius=35, fill=card_col, outline=acc1, width=3)
    draw.text((w // 2, 103), badge_txt, fill=acc1, font=header_font, anchor="mm")

    # Progress bar
    bar_y = 175
    draw.line([(80, bar_y), (w - 80, bar_y)], fill=(30, 41, 59), width=10)
    fill_w = int(80 + (w - 160) * progress_pct)
    if fill_w > 80:
        draw.line([(80, bar_y), (fill_w, bar_y)], fill=acc1, width=10)

    # Title Card
    title_font = get_font(56)
    words = title.split()
    lines = []
    cur = []
    for wd in words:
        cur.append(wd)
        if len(" ".join(cur)) > 22:
            lines.append(" ".join(cur))
            cur = []
    if cur:
        lines.append(" ".join(cur))

    t_y = 285
    for l in lines:
        draw.text((w // 2, t_y), l, fill=TEXT_WHITE, font=title_font, anchor="mm")
        t_y += 72

    if subtitle:
        sub_font = get_font(34)
        draw.text((w // 2, t_y + 20), subtitle, fill=acc2, font=sub_font, anchor="mm")

    # Center Hero Metric Card
    card_top = 560
    card_bot = 1150
    draw.rounded_rectangle([(70, card_top), (w - 70, card_bot)], radius=32, fill=card_col, outline=acc1, width=4)

    label_font = get_font(32)
    draw.text((w // 2, card_top + 75), metric_label.upper(), fill=acc2, font=label_font, anchor="mm")

    val_font = get_font(92)
    draw.text((w // 2, card_top + 190), str(metric_val), fill=acc1, font=val_font, anchor="mm")

    # Details inside card
    det_font = get_font(35)
    d_y = card_top + 315
    for det in detail_lines[:3]:
        clean_det = str(det).lstrip("•- ").strip()
        draw.text((125, d_y), f"• {clean_det[:42]}", fill=(226, 232, 240), font=det_font)
        d_y += 68

    # Bottom Takeaway Card
    bot_card_top = 1220
    bot_card_bot = 1660
    draw.rounded_rectangle([(70, bot_card_top), (w - 70, bot_card_bot)], radius=24, fill=card_col, outline=(51, 65, 85), width=2)

    takeaway_header_font = get_font(30)
    draw.text((120, bot_card_top + 60), "BOTTOM LINE:", fill=acc2, font=takeaway_header_font)

    bot_text_font = get_font(34)
    tk_words = (takeaway_text or "Follow @WhereMyDollarGo for daily real-world dollar breakdowns.").split()
    tk_lines, cur = [], []
    for wd in tk_words:
        cur.append(wd)
        if len(" ".join(cur)) > 32:
            tk_lines.append(" ".join(cur))
            cur = []
    if cur:
        tk_lines.append(" ".join(cur))
    by = bot_card_top + 125
    for line in tk_lines[:4]:
        draw.text((120, by), line, fill=TEXT_WHITE, font=bot_text_font)
        by += 54

    # Bottom prompt
    call_font = get_font(36)
    draw.text((w // 2, 1775), "Subscribe • @WhereMyDollarGo", fill=acc1, font=call_font, anchor="mm")

    im.save(output_path, "PNG")

def render_short_video(topic_id, script_text, scenes_spec, output_mp4, theme="dark_xray", voice="en-US-AndrewNeural", rate="+12%", takeaway_text=""):
    work_dir = OUTPUT_DIR / topic_id
    work_dir.mkdir(parents=True, exist_ok=True)

    audio_path = work_dir / "voice.mp3"
    print(f"\n--- Generating Video: {topic_id} [theme={theme}, voice={voice}, rate={rate}] ---")
    asyncio.run(synthesize_voice(script_text, audio_path, voice=voice, rate=rate))

    total_duration = get_audio_duration(audio_path)
    print(f"Total audio duration: {total_duration:.2f} seconds")

    num_scenes = len(scenes_spec)
    scene_duration = total_duration / num_scenes

    concat_lines = []
    for i, spec in enumerate(scenes_spec):
        slide_img = work_dir / f"slide_{i}.png"
        pct = (i + 1) / num_scenes
        create_slide_image(
            title=spec["title"],
            subtitle=spec.get("subtitle", ""),
            metric_label=spec["metric_label"],
            metric_val=spec["metric_val"],
            detail_lines=spec["details"],
            progress_pct=pct,
            output_path=slide_img,
            theme=theme,
            takeaway_text=takeaway_text,
        )
        concat_lines.append(f"file '{slide_img.resolve().as_posix()}'")
        concat_lines.append(f"duration {scene_duration:.3f}")

    # Repeat last frame for ffmpeg concat demuxer quirk
    concat_lines.append(f"file '{work_dir.resolve().as_posix()}/slide_{num_scenes - 1}.png'")

    concat_file = work_dir / "concat.txt"
    with open(concat_file, "w", encoding="utf-8") as f:
        f.write("\n".join(concat_lines))

    # Stitch images with audio
    print(f"Rendering final MP4 to {output_mp4}...")
    cmd = [
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0", "-i", str(concat_file),
        "-i", str(audio_path),
        "-vf", "fps=30,format=yuv420p",
        "-c:v", "libx264", "-preset", "fast", "-crf", "22",
        "-c:a", "aac", "-b:a", "192k",
        "-shortest",
        str(output_mp4)
    ]
    subprocess.run(cmd, check=True)
    print(f"[SUCCESS] Video rendered: {output_mp4} ({os.path.getsize(output_mp4):,} bytes)")
    return output_mp4
