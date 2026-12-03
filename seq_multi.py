"""
seq_multi.py — تلاوة متتابعة من أول المصحف، فيديو مستقل لكل قارئ، بخلفية عشوائية من فيديو طويل.

  • كل قارئ له مؤشره المستقل في state.json (السديس يواصل من `qseq` الحالي بلا أي تغيير).
  • كل فيديو: أكبر عدد ممكن من الآيات المتتالية بمجموع صوت ≤ AUDIO_MAX ثانية،
    ولا يتجاوز نهاية السورة. الآية الأولى إن كانت وحدها أطول من الحد تُتخطّى وتُسجَّل في skipped_list.
  • بعد سورة الناس تبدأ ختمة جديدة (cycle + 1).
  • النص يظهر آية بآية مع توقيت صوتها فوق الخلفية.
"""
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import time

import requests
from PIL import Image, ImageDraw, ImageFont

from . import background

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
W, H, FPS = 1080, 1920, 30
AUDIO_MAX = 56.0                       # سقف مجموع الصوت (والفيديو الفعلي ≤ 58.5)

# القارئ → (مجلد everyayah، الاسم المعروض، مفتاح المؤشر في state.json)
RECITERS = {
    "sudais":   ("Abdurrahmaan_As-Sudais_192kbps", "الشيخ عبد الرحمن السديس", "qseq"),   # المؤشر الحالي
    "husary":   ("Husary_128kbps",                 "الشيخ محمود خليل الحصري", "qseq_husary"),
    "minshawi": ("Minshawy_Murattal_128kbps",      "الشيخ محمد صديق المنشاوي", "qseq_minshawi"),
    "alafasy":  ("Alafasy_128kbps",                "الشيخ مشاري العفاسي", "qseq_alafasy"),
    "shuraym":  ("Saood_ash-Shuraym_128kbps",      "الشيخ سعود الشريم", "qseq_shuraym"),
}

QURAN_API = "https://api.alquran.cloud/v1/quran/quran-uthmani"
QURAN_CACHE = os.path.join(BASE_DIR, "quran", "quran_uthmani.json")
AUDIO_URL = "https://everyayah.com/data/{folder}/{s:03d}{a:03d}.mp3"

_BISMILLAH_WORDS = 4                   # بسم الله الرحمن الرحيم


# ---------------------------------------------------------------- بيانات المصحف
def load_quran():
    """يرجع {رقم_السورة: {"name": ..., "ayahs": [نصوص الآيات]}} (يخزَّن محليا بعد أول تنزيل)."""
    if os.path.isfile(QURAN_CACHE):
        with open(QURAN_CACHE, encoding="utf-8") as f:
            return {int(k): v for k, v in json.load(f).items()}
    last = None
    for i in range(1, 4):
        try:
            r = requests.get(QURAN_API, timeout=60)
            r.raise_for_status()
            surahs = r.json()["data"]["surahs"]
            break
        except Exception as e:                                   # noqa: BLE001
            last = e
            time.sleep(5 * i)
    else:
        raise RuntimeError(f"تعذّر تنزيل نص المصحف: {last}")
    data = {}
    for s in surahs:
        n = s["number"]
        ayahs = []
        for ay in s["ayahs"]:
            t = ay["text"].strip()
            # البسملة تأتي ملتصقة بالآية الأولى في هذه النسخة، وملف الصوت لا يحتويها → نحذفها (إلا الفاتحة)
            if ay["numberInSurah"] == 1 and n not in (1, 9):
                t = " ".join(t.split(" ")[_BISMILLAH_WORDS:])
            ayahs.append(t)
        data[n] = {"name": s["name"], "ayahs": ayahs}
    try:
        with open(QURAN_CACHE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except OSError:
        pass
    return data


# ---------------------------------------------------------------- صوت
def _probe(path):
    return background.probe_duration(path)


def fetch_ayah_audio(folder, s, a, workdir):
    path = os.path.join(workdir, f"{s:03d}{a:03d}.mp3")
    if not os.path.isfile(path):
        url = AUDIO_URL.format(folder=folder, s=s, a=a)
        last = None
        for i in range(1, 4):
            try:
                r = requests.get(url, timeout=60)
                r.raise_for_status()
                with open(path, "wb") as f:
                    f.write(r.content)
                break
            except Exception as e:                               # noqa: BLE001
                last = e
                time.sleep(4 * i)
        else:
            raise RuntimeError(f"تعذّر تنزيل {url}: {last}")
    return path, _probe(path)


# ---------------------------------------------------------------- رسم الإطار (نص شفاف فوق الفيديو)
def _font_path():
    p = os.path.join(BASE_DIR, "assets", "NotoNaskhArabic-Bold.ttf")
    if os.path.isfile(p):
        return p
    for cand in sorted(os.listdir(os.path.join(BASE_DIR, "quran"))):
        if cand.lower().endswith((".ttf", ".otf")):
            return os.path.join(BASE_DIR, "quran", cand)
    raise FileNotFoundError("لا يوجد خط عربي (assets/NotoNaskhArabic-Bold.ttf)")


def _ar_digits(n):
    return str(n).translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))


def _wrap(draw, text, font, max_w):
    lines, cur = [], ""
    for w in text.split(" "):
        trial = (cur + " " + w).strip()
        bb = draw.textbbox((0, 0), trial, font=font, direction="rtl")
        if bb[2] - bb[0] <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _centered(draw, y, text, font, fill=(255, 255, 255, 255), stroke=3):
    bb = draw.textbbox((0, 0), text, font=font, direction="rtl")
    draw.text(((W - (bb[2] - bb[0])) / 2, y), text, font=font, fill=fill, direction="rtl",
              stroke_width=stroke, stroke_fill=(0, 0, 0, 230))


def render_frame(text, ayah_no, surah_name, reciter_name, path):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    fp = _font_path()

    # الرأس: اسم السورة + رقم الآية
    f_title = ImageFont.truetype(fp, 70)
    _centered(d, int(H * 0.085), surah_name, f_title)
    f_sub = ImageFont.truetype(fp, 40)
    _centered(d, int(H * 0.085) + 105, f"الآية {_ar_digits(ayah_no)}", f_sub, (255, 224, 150, 255), 2)
    d.line([(W / 2 - 70, int(H * 0.085) + 175), (W / 2 + 70, int(H * 0.085) + 175)],
           fill=(255, 255, 255, 230), width=3)

    # الآية: أكبر خط يتّسع للمنطقة الوسطى
    zone_top, zone_bot, max_w = int(H * 0.24), int(H * 0.80), W - 150
    size = 88
    while True:
        font = ImageFont.truetype(fp, size)
        lines = _wrap(d, text, font, max_w)
        lh = int(size * 1.85)
        if lh * len(lines) <= zone_bot - zone_top or size <= 28:
            break
        size -= 2
    y = zone_top + ((zone_bot - zone_top) - lh * len(lines)) / 2
    for ln in lines:
        _centered(d, y, ln, font, stroke=4)
        y += lh

    # القارئ أسفل الإطار
    f_rec = ImageFont.truetype(fp, 44)
    _centered(d, int(H * 0.88), reciter_name, f_rec, (255, 255, 255, 235), 2)
    img.save(path, "PNG")


# ---------------------------------------------------------------- بناء الفيديو
def _compose(frames, durations, audio, total, out):
    """frames: PNGs شفافة (واحدة لكل آية) بمدد durations، فوق خلفية عشوائية من فيديو طويل."""
    work = os.path.dirname(audio)
    lst = os.path.join(work, "frames.txt")
    with open(lst, "w") as f:
        for p, dur in zip(frames, durations):
            f.write(f"file '{p}'\nduration {dur:.3f}\n")
        f.write(f"file '{frames[-1]}'\n")                       # مطلوب في concat لآخر صورة

    bg = background.pick_background()
    if bg:
        start, loop = background.random_window(bg, total)
        print(f"🎞️  الخلفية: {os.path.basename(bg)} من الثانية {start:.0f}" + (" (مُكرَّر)" if loop else ""))
        bg_in = (["-stream_loop", "-1"] if loop else ["-ss", f"{start:.2f}"]) + ["-i", bg]
        base = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                f"setsar=1,fps={FPS},")
    else:
        print("⚠️  لا فيديو خلفية (assets/bg أو BG_VIDEO_URL) — خلفية متدرّجة بديلة")
        bg_in = ["-f", "lavfi", "-i", f"color=c=0x123c32:s={W}x{H}:r={FPS}"]
        base = "[0:v]"
    fc = (f"{base}drawbox=x=0:y=0:w=iw:h=ih:color=black@0.45:t=fill[b];"
          f"[b][2:v]overlay=format=auto:eof_action=repeat,format=yuv420p[v]")
    cmd = ["ffmpeg", "-y", *bg_in, "-i", audio, "-f", "concat", "-safe", "0", "-i", lst,
           "-filter_complex", fc, "-map", "[v]", "-map", "1:a", "-t", f"{total:.3f}",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg فشل:\n" + r.stderr[-1500:])


def _advance(s, a, n_ayahs_of, qs):
    """المؤشر التالي بعد (s, a)؛ بعد آخر آية في المصحف تبدأ ختمة جديدة."""
    if a < n_ayahs_of(s):
        return s, a + 1
    if s < 114:
        return s + 1, 1
    qs["cycle"] = qs.get("cycle", 1) + 1
    return 1, 1


def build(st, posts_dir, reciter="sudais"):
    from quran.post import Post
    if reciter not in RECITERS:
        raise ValueError(f"قارئ غير معروف: {reciter} ({'/'.join(RECITERS)})")
    folder, rname, key = RECITERS[reciter]
    quran = load_quran()
    n_of = lambda s: len(quran[s]["ayahs"])                      # noqa: E731
    qs = st.setdefault(key, {"surah": 1, "ayah": 1, "cycle": 1, "done": 0, "skipped": 0, "skipped_list": []})
    qs.setdefault("skipped_list", [])
    s, a = qs["surah"], qs["ayah"]
    print(f"📖 {rname}: يبدأ من {s}:{a} (ختمة {qs.get('cycle', 1)})")

    work = tempfile.mkdtemp(prefix=f"seq_{reciter}_")
    try:
        group = []
        for _ in range(6):                                       # تخطّي آيات منفردة أطول من الحد
            path, dur = fetch_ayah_audio(folder, s, a, work)
            if dur > AUDIO_MAX:
                print(f"⏭️  {s}:{a} ({dur:.1f}ث) أطول من الحد — تُتخطّى نهائيا")
                qs["skipped"] = qs.get("skipped", 0) + 1
                qs["skipped_list"].append(f"{s}:{a}")
                s, a = _advance(s, a, n_of, qs)
                continue
            group, total = [(a, path, dur)], dur
            nxt = a + 1
            while nxt <= n_of(s):
                p2, d2 = fetch_ayah_audio(folder, s, nxt, work)
                if total + d2 > AUDIO_MAX:
                    break
                group.append((nxt, p2, d2))
                total += d2
                nxt += 1
            break
        if not group:
            raise RuntimeError("تعذّر إيجاد آية قابلة للنشر")

        first, last = group[0][0], group[-1][0]
        surah_name = quran[s]["name"]
        print(f"🎧 {surah_name} {first}-{last} ({total:.1f}ث، {len(group)} آية)")

        # صوت موحّد
        alist = os.path.join(work, "audio.txt")
        with open(alist, "w") as f:
            for _, p, _ in group:
                f.write(f"file '{p}'\n")
        audio = os.path.join(work, "audio.m4a")
        subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", alist,
                        "-c:a", "aac", "-b:a", "128k", audio], check=True, capture_output=True)

        # إطار لكل آية
        frames, durs = [], []
        for n, _, d in group:
            fp = os.path.join(work, f"f_{n:03d}.png")
            render_frame(quran[s]["ayahs"][n - 1], n, surah_name, rname, fp)
            frames.append(fp)
            durs.append(d)

        os.makedirs(posts_dir, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S", time.gmtime())
        out = os.path.join(posts_dir, f"seq_{reciter}_{stamp}.mp4")
        _compose(frames, durs, audio, total, out)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    # المؤشر الجديد (لا يُحفظ إلا بعد نجاح النشر — publish.py يعمل على نسخة من state)
    ns, na = _advance(s, last, n_of, qs)
    qs["surah"], qs["ayah"] = ns, na
    qs["done"] = qs.get("done", 0) + 1

    rng = f"الآية {first}" if first == last else f"الآيات {first}-{last}"
    title = f"{surah_name} | {rng} | {rname}"
    ayat_text = " ".join(quran[s]["ayahs"][n - 1] for n, _, _ in group)
    tags_line = "#قرآن #تلاوة #القرآن_الكريم #shorts"
    caption = f"{ayat_text}\n\n{title}\n\n{tags_line}"
    desc = f"{title}\n\n{ayat_text}\n\n{tags_line}"
    return Post(out, title, desc, caption, ["قرآن", "تلاوة", "القرآن الكريم", surah_name, "shorts"],
                f"seq {reciter} {s}:{first}-{last}")
