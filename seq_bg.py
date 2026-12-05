"""
seq_bg.py — تلاوة متتابعة من أول المصحف، لكل فترة قارئ ومؤشر مستقل،
على خلفية فيديو عشوائية (فيديو + نقطة بداية عشوائية) من مجلد backgrounds/.
الصوت: everyayah.com   —   النص: api.alquran.cloud
المؤشر في state:  qseq_<slot>  = {surah, ayah, cycle, done, skipped, skipped_list}
القارئ: متغير البيئة <SLOT>_RECITER (مثل MORNING_RECITER)
"""
import glob
import os
import random
import re
import subprocess
import time

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

_HERE = os.path.dirname(os.path.abspath(__file__))
# جذر المستودع: نفس المجلد إن كان فيه assets/ (رُفع في الجذر)، وإلا المجلد الأب (quran/)
BASE = _HERE if os.path.isdir(os.path.join(_HERE, "assets")) else os.path.dirname(_HERE)
FONT = os.environ.get("QURAN_FONT") or os.path.join(BASE, "assets", "NotoNaskhArabic-Bold.ttf")
GOLD = (245, 217, 139)
FADE = 0.35  # مدة الانتقال بين الآيات (ثانية)
BG_DIR = os.path.join(BASE, "backgrounds")
W, H, FPS = 1080, 1920, 30
MAX_AUDIO = 56.0

# أسماء المجلدات في everyayah.com — تأكد منها إن غيّرت القارئ
RECITERS = {
    "husary":   ("Husary_128kbps",                 "محمود خليل الحصري"),
    "minshawi": ("Minshawy_Murattal_128kbps",      "محمد صديق المنشاوي"),
    "alafasy":  ("Alafasy_128kbps",                "مشاري العفاسي"),
    "shuraym":  ("Saood_ash-Shuraym_128kbps",      "سعود الشريم"),
    "sudais":   ("Abdurrahmaan_As-Sudais_192kbps", "عبد الرحمن السديس"),
}
DEFAULT_RECITER = {"morning": "husary", "afternoon": "minshawi", "evening": "sudais"}


def _dur(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=noprint_wrappers=1:nokey=1", path],
                         capture_output=True, text=True, check=True).stdout
    return float(out.strip())


def _get(url, timeout, tries=4):
    last = None
    for i in range(1, tries + 1):
        try:
            r = requests.get(url, timeout=timeout)
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"   ↻ {url} فشل ({i}/{tries}): {str(e)[:120]}")
            time.sleep(3 * i)
    raise last


def _surah(n):
    r = _get(f"https://api.alquran.cloud/v1/surah/{n}/quran-uthmani", 30)
    d = r.json()["data"]
    return d["name"], [a["text"] for a in d["ayahs"]]


def _download(folder, s, a, tmp):
    p = os.path.join(tmp, f"{s:03d}{a:03d}.mp3")
    if not os.path.exists(p):
        r = _get(f"https://everyayah.com/data/{folder}/{s:03d}{a:03d}.mp3", 60)
        with open(p, "wb") as f:
            f.write(r.content)
    return p


def _wrap(draw, text, font, max_w):
    lines, cur = [], ""
    for w in text.split(" "):
        t = (cur + " " + w).strip()
        b = draw.textbbox((0, 0), t, font=font, direction="rtl")
        if b[2] - b[0] <= max_w:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


_DIAC = re.compile("[\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")
BASMALA = "بِسْمِ ٱللَّهِ ٱلرَّحْمَـٰنِ ٱلرَّحِيمِ"


def _clean_ayah(text, surah, ayah):
    """بعض نسخ النص تُلصق البسملة بأول آية من كل سورة (عدا الفاتحة)، والصوت لا يحتويها: نحذفها من النص."""
    if ayah == 1 and surah not in (1, 9):
        words = text.split(" ")
        if len(words) > 4 and _DIAC.sub("", words[0]).replace("ٱ", "ا") == "بسم":
            return " ".join(words[4:])
    return text


def _vgrad(w, h, a0, a1):
    """طبقة تدرّج عمودي أسود من شفافية a0 (أعلى) إلى a1 (أسفل)."""
    col = Image.linear_gradient("L").resize((w, h))          # 0 أعلى → 255 أسفل
    alpha = col.point(lambda v: int(a0 + (a1 - a0) * v / 255))
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    layer.putalpha(alpha)
    return layer


def _render(text, ayah_no, surah_name, reciter_name, out, show_basmala=False, rng=""):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    # تدرّجات علوية وسفلية لقراءة العناوين فوق أي خلفية
    img.alpha_composite(_vgrad(W, 520, 170, 0), (0, 0))
    img.alpha_composite(_vgrad(W, 420, 0, 190), (0, H - 420))
    d = ImageDraw.Draw(img)

    def center(t, font, y, fill="white", stroke=3, dr=None):
        dr = dr or d
        b = dr.textbbox((0, 0), t, font=font, direction="rtl")
        dr.text(((W - (b[2] - b[0])) / 2, y), t, font=font, fill=fill, direction="rtl",
                stroke_width=stroke, stroke_fill=(0, 0, 0))

    # الرأس: اسم السورة + فاصل ذهبي + اسم القارئ
    center(surah_name, ImageFont.truetype(FONT, 72), 150, fill=GOLD, stroke=3)
    ly = 262
    d.line([(W / 2 - 220, ly), (W / 2 - 22, ly)], fill=GOLD, width=3)
    d.line([(W / 2 + 22, ly), (W / 2 + 220, ly)], fill=GOLD, width=3)
    d.polygon([(W / 2, ly - 11), (W / 2 + 11, ly), (W / 2, ly + 11), (W / 2 - 11, ly)], fill=GOLD)
    center(reciter_name, ImageFont.truetype(FONT, 42), 292, fill=(255, 255, 255), stroke=2)

    # نص الآية: نحسب أكبر حجم يناسب المساحة
    body = f"{text} ﴿{ayah_no}﴾"
    top, bottom = 470, 1560
    size = 84
    while True:
        font = ImageFont.truetype(FONT, size)
        lines = _wrap(d, body, font, W - 190)
        lh = int(size * 1.85)
        if lh * len(lines) <= bottom - top or size <= 32:
            break
        size -= 2
    block = lh * len(lines)
    y0 = top + ((bottom - top) - block) / 2

    # لوحة ناعمة خلف النص (تعتيم مع حواف مموّهة) لضمان الوضوح
    pad = 70
    panel = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(panel).rounded_rectangle([50, y0 - pad, W - 50, y0 + block + pad], radius=60, fill=(0, 0, 0, 120))
    panel = panel.filter(ImageFilter.GaussianBlur(28))
    img.alpha_composite(panel)
    d = ImageDraw.Draw(img)

    y = y0
    if show_basmala:
        center(BASMALA, ImageFont.truetype(FONT, 50), y0 - pad - 90, fill=GOLD, stroke=2)
    for ln in lines:
        center(ln, font, y, stroke=4)
        y += lh

    # التذييل: نطاق الآيات
    if rng:
        center(rng, ImageFont.truetype(FONT, 40), H - 230, fill=GOLD, stroke=2)
    img.save(out)


def _advance(cur, nxt_ayah, count):
    """يرجع (surah, ayah, cycle) التالية."""
    s, cycle = cur["surah"], cur["cycle"]
    if nxt_ayah > count:
        s, nxt_ayah = s + 1, 1
        if s > 114:
            s, cycle = 1, cycle + 1
    return s, nxt_ayah, cycle


def build(st, slot, posts_dir):
    from quran.post import Post
    key = f"qseq_{slot}"
    cur = st.setdefault(key, {"surah": 1, "ayah": 1, "cycle": 1, "done": 0,
                              "skipped": 0, "skipped_list": []})
    rkey = os.environ.get(f"{slot.upper()}_RECITER", "").strip().lower() or DEFAULT_RECITER.get(slot, "husary")
    if rkey not in RECITERS:
        raise ValueError(f"قارئ غير معروف: {rkey} (المتاح: {', '.join(RECITERS)})")
    folder, rname = RECITERS[rkey]
    print(f"📖 {slot}: القارئ {rkey} — المؤشر {cur['surah']}:{cur['ayah']}")

    os.makedirs(posts_dir, exist_ok=True)
    tmp = os.path.join(posts_dir, f"_tmp_{slot}")
    os.makedirs(tmp, exist_ok=True)

    sname, texts = _surah(cur["surah"])
    count = len(texts)
    group, total, a = [], 0.0, cur["ayah"]

    while a <= count:
        mp3 = _download(folder, cur["surah"], a, tmp)
        dur = _dur(mp3)
        if total + dur > MAX_AUDIO:
            if not group:  # الآية وحدها أطول من الحد: تُتخطّى نهائيًا
                cur["skipped"] += 1
                cur["skipped_list"].append(f"{cur['surah']}:{a}")
                print(f"⏭️  تخطّي {cur['surah']}:{a} ({dur:.1f}ث)")
                cur["surah"], cur["ayah"], cur["cycle"] = _advance(cur, a + 1, count)
                return build(st, slot, posts_dir)
            break
        group.append((a, mp3, dur))
        total += dur
        a += 1

    # صوت واحد
    lst = os.path.join(tmp, "list.txt")
    with open(lst, "w") as f:
        for _, p, _ in group:
            f.write(f"file '{os.path.abspath(p)}'\n")
    audio = os.path.join(tmp, "audio.m4a")
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", lst,
                    "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "44100",
                    "-c:a", "aac", "-b:a", "160k", audio], check=True, capture_output=True)
    adur = _dur(audio)

    # صور الآيات (شفافة، فوق الخلفية)
    imgs, t = [], 0.0
    for no, _, dur in group:
        p = os.path.join(tmp, f"t{no}.png")
        _render(_clean_ayah(texts[no - 1], cur["surah"], no), no, sname, rname, p,
                show_basmala=(no == 1 and cur["surah"] not in (1, 9)),
                rng=f"الآيات {group[0][0]} – {group[-1][0]}")
        imgs.append((p, t, t + dur))
        t += dur
    imgs[-1] = (imgs[-1][0], imgs[-1][1], adur + 1)

    # الخلفية العشوائية
    bgs = sorted(glob.glob(os.path.join(BG_DIR, "*.mp4")))
    if bgs:
        bg = random.choice(bgs)
        bdur = _dur(bg)
        need = adur + 0.5
        start = random.uniform(0, bdur - need) if bdur > need + 1 else 0
        print(f"🎞️  الخلفية: {os.path.basename(bg)} من {start:.1f}ث")
        bg_in = ["-ss", f"{start:.2f}", "-stream_loop", "-1", "-i", bg]
    else:
        # لا فيديوهات في backgrounds/: خلفية لونية متدرجة بسيطة، فيبقى النشر قرآنيًا ولا ينقطع
        print(f"⚠️  لا توجد فيديوهات في {BG_DIR} — خلفية لونية احتياطية")
        c1, c2 = random.choice([("0x123c32", "0x2e7d64"), ("0x1b1b3c", "0x483d8b"), ("0x0b3a4a", "0x2b7a9a")])
        bg_in = ["-f", "lavfi", "-i", f"gradients=s={W}x{H}:c0={c1}:c1={c2}:x0=0:y0=0:x1=0:y1={H}:r={FPS}"]

    stamp = os.urandom(3).hex()
    out = os.path.join(posts_dir, f"seq_{slot}_{cur['surah']}_{group[0][0]}_{stamp}.mp4")
    cmd = ["ffmpeg", "-y", *bg_in, "-i", audio]
    for p, s_, e_ in imgs:
        cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{e_ - s_ + 0.1:.2f}", "-i", p]
    fc = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
          f"fps={FPS},eq=brightness=-0.10:saturation=1.1,vignette=PI/5,format=yuv420p[v0];")
    for i, (_, s_, e_) in enumerate(imgs):
        seg = e_ - s_
        fc += (f"[{i+2}:v]format=rgba,fade=t=in:st=0:d={FADE}:alpha=1,"
               f"fade=t=out:st={max(seg - FADE, 0):.2f}:d={FADE}:alpha=1,setpts=PTS+{s_:.2f}/TB[o{i}];")
        fc += f"[v{i}][o{i}]overlay=0:0:format=auto:enable='between(t,{s_:.2f},{e_:.2f})'[v{i+1}];"
    fc += (f"[v{len(imgs)}]fade=t=in:st=0:d=0.5,fade=t=out:st={max(adur - 0.6, 0):.2f}:d=0.6,format=yuv420p[vout];"
           f"[1:a]afade=t=in:d=0.25,afade=t=out:st={max(adur - 0.6, 0):.2f}:d=0.6[aout]")
    cmd += ["-filter_complex", fc, "-map", "[vout]", "-map", "[aout]",
            "-t", f"{adur:.2f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg فشل: " + r.stderr[-600:])

    first, last = group[0][0], group[-1][0]
    sn = cur["surah"]
    cur["done"] += 1
    cur["surah"], cur["ayah"], cur["cycle"] = _advance(cur, last + 1, count)

    for fn in glob.glob(os.path.join(tmp, "*")):
        os.remove(fn)
    os.rmdir(tmp)

    plain = "".join(texts[no - 1] + f" ﴿{no}﴾ " for no, _, _ in group).strip()
    title = f"{sname} الآيات {first}-{last} | {rname}"
    desc = f"{sname} ({first}–{last}) بصوت {rname}\n\n{plain[:3000]}\n\n#قرآن #تلاوة #shorts #القرآن_الكريم"
    caption = f"{sname} ({first}–{last}) — {rname}\n\n#قرآن #تلاوة #القرآن_الكريم #shorts"
    return Post(out, title, desc, caption, ["قرآن", "تلاوة", "shorts"], f"seqbg {slot} {sn}:{first}-{last}")
