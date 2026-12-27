"""
seq_bg.py — تلاوة متتابعة من أول المصحف: لكل فترة قارئ ومؤشر مستقل،
بنفس تصميم فيديو السديس (خلفية خضراء + إطار ذهبي + لوحة الآيات) أو فوق فيديو خلفية عشوائي.

  الصوت: everyayah.com      النص: api.alquran.cloud
  المؤشر في state:  qseq_<slot>  (والمساء يستعمل المؤشر القديم qseq إن شُغّل بهذا النمط)
  القارئ: <SLOT>_RECITER  (أو <SLOT>_RECITER_FOLDER + <SLOT>_RECITER_NAME لقارئ غير مدرج)
  الخلفية: backgrounds/*.mp4  (أو backgrounds/makki و backgrounds/madani حسب نوع السورة).
           إن لم توجد فيديوهات تُستعمل الخلفية الخضراء الثابتة كما في فيديو السديس.
  الآية الأطول من 56ث تُقسَّم إلى أجزاء (عند أقرب سكتة) بدل أن تُتخطّى؛ المؤشر يبقى عليها حتى آخر جزء.
  مصدر صوت احتياطي (islamic.network) إن تعطّل everyayah. ترجمة اختيارية: TRANSLATION=fr|en
"""
import glob
import math
import os
import random
import re
import subprocess
import time

import requests
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

_HERE = os.path.dirname(os.path.abspath(__file__))
def _repo_root():
    """جذر المستودع = المجلد الذي فيه publish.py (سواء وُضع هذا الملف في quran/ أو في الجذر)."""
    for c in (os.path.dirname(_HERE), _HERE, os.getcwd()):
        if os.path.isfile(os.path.join(c, "publish.py")):
            return c
    return os.path.dirname(_HERE)


BASE = _repo_root()
BG_DIR = os.path.join(BASE, "backgrounds")
NOTO = os.path.join(BASE, "assets", "NotoNaskhArabic-Bold.ttf")

W, H, FPS = 1080, 1920, 30
MAX_AUDIO = float((os.environ.get("MAX_SECONDS") or "58"))   # أقصى مدة صوت للفيديو (يبقى هامش ثانية تحت 59)
PAD_PER_AYAH = 0.03          # حشو ترميز الصوت عند ضمّ كل ملف آية (ثانية) يُحسب ضمن السقف
LONG_AYAH = (os.environ.get("LONG_AYAH") or "skip").strip().lower()   # skip (الافتراضي): آية أطول من الحد تُتخطّى ولا تُقطع | split: تُقسَّم إلى أجزاء
FADE = 0.35
ENTRANCE = 0.8     # مدة الظهور التدريجي للوحة والزخارف والنص الأول فوق الفيديو (الفيديو نفسه نقي من أول إطار)
GOLD = (226, 196, 128)
GREEN_TOP, GREEN_BOT = (15, 66, 59), (8, 40, 38)
# الضبابية تُحسب على نسخة بربع الدقة (sigma=4 ≈ 16 بكسل فعليًا). كلما زادت القيمة زادت الضبابية.
# لا توجد ضبابية للخلفية كلها: خارج الكتابة يظهر الفيديو بجودته الكاملة؛ الضبابية داخل لوحة الآيات فقط (GLASS_BLUR)
GLASS_BLUR = float((os.environ.get("GLASS_BLUR") or "12"))  # ضبابية إضافية خلف لوحة النص (GLASS=off للتعطيل)
BG_TINT = int((os.environ.get("BG_TINT") or "0"))     # صبغة خضراء فوق فيديو الخلفية (0 = شفاف تمامًا خارج الكتابة)
PANEL_ALPHA = int((os.environ.get("PANEL_ALPHA") or "150"))   # عتمة لوحة الآيات فوق الفيديو (0-255)؛ الأقل = أشفّ
LAST_BG = None       # آخر فيديو خلفية استُعمل في build (None = خلفية خضراء ثابتة)
FRAME_ON = os.environ.get("FRAME", "on").strip().lower() != "off"   # الإطار الذهبي الرفيع وزخارف الأركان
GLASS_DARK = float((os.environ.get("GLASS_DARK") or "0.30"))  # تعتيم الفيديو المموَّه خلف اللوحة (0-0.6)

# مجلدات القراء في everyayah.com
RECITERS = {
    "sudais":   ("Abdurrahmaan_As-Sudais_192kbps", "عبد الرحمن السديس"),
    "husary":   ("Husary_128kbps",                 "محمود خليل الحصري"),
    "minshawi": ("Minshawy_Murattal_128kbps",      "محمد صديق المنشاوي"),
    "alafasy":  ("Alafasy_128kbps",                "مشاري العفاسي"),
    "shuraym":  ("Saood_ash-Shuraym_128kbps",      "سعود الشريم"),
    "maher":    ("MaherAlMuaiqly128kbps",          "ماهر المعيقلي"),
    "ghamadi":  ("Ghamadi_40kbps",                 "سعد الغامدي"),
    "baset":    ("Abdul_Basit_Murattal_192kbps",   "عبد الباسط عبد الصمد"),
    "rifai":    ("Hani_Rifai_192kbps",             "هاني الرفاعي"),
    "hudhaify": ("Hudhaify_128kbps",               "علي الحذيفي"),
    "basfar":   ("Abdullah_Basfar_192kbps",        "عبد الله بصفر"),
    "ajamy":    ("ahmed_ibn_ali_al_ajamy_128kbps", "أحمد العجمي"),
    "shatri":   ("Abu_Bakr_Ash-Shaatree_128kbps",  "أبو بكر الشاطري"),
}
DEFAULT_RECITER = {"morning": "sudais", "afternoon": "sudais", "evening": "sudais", "night": "sudais"}

# مصدر صوت احتياطي (أسماء الإصدارات في cdn.islamic.network — غير مجرّبة هنا؛ تُستعمل فقط عند فشل everyayah)
MIRROR = {"sudais": "ar.abdurrahmaansudais", "husary": "ar.husary", "minshawi": "ar.minshawi",
          "alafasy": "ar.alafasy", "shuraym": "ar.saoodshuraym", "maher": "ar.mahermuaiqly",
          "baset": "ar.abdulbasitmurattal", "hudhaify": "ar.hudhaify", "ajamy": "ar.ahmedajamy",
          "shatri": "ar.shaatree", "rifai": "ar.hanirifai"}
TRANS_EDITIONS = {"fr": "fr.hamidullah", "en": "en.sahih"}


def _global_ayah(s, a):
    try:
        from status import AYAH_COUNTS
    except Exception:  # noqa: BLE001
        return None
    return sum(AYAH_COUNTS[:s - 1]) + a


def _mirror_url(rkey, s, a):
    ed, g = MIRROR.get(rkey), _global_ayah(s, a)
    return f"https://cdn.islamic.network/quran/audio/128/{ed}/{g}.mp3" if (ed and g) else None


# ---------------------------------------------------------------- خطوط
def _openable(path):
    """هل يفتح Pillow هذا الخط فعلًا؟ (يتجاوز الملفات المفقودة أو التالفة أو مؤشرات LFS)."""
    try:
        ImageFont.truetype(path, 20)
        return True
    except Exception:  # noqa: BLE001
        return False


def _all_fonts():
    files = []
    for d in (os.path.join(BASE, "quran"), os.path.join(BASE, "assets")):
        for ext in ("ttf", "otf"):
            files += glob.glob(os.path.join(d, "**", f"*.{ext}"), recursive=True)
    for ext in ("ttf", "otf"):                          # خطوط موضوعة في جذر المستودع نفسه
        files += glob.glob(os.path.join(BASE, f"*.{ext}"))
    seen, out = set(), []
    for f in sorted(files):
        if f not in seen:
            seen.add(f)
            out.append(f)
    return out


def _pick(env_name, keywords, exclude=()):
    """أول خط صالح: متغير البيئة ثم الملفات التي يطابق اسمها الكلمات بالترتيب."""
    env = os.environ.get(env_name, "").strip()
    if env and os.path.isfile(env) and _openable(env):
        return env
    files = _all_fonts()
    for kw in keywords:
        for f in files:
            n = os.path.basename(f).lower()
            if kw in n and not any(x in n for x in exclude) and _openable(f):
                return f
    return None


def _find_quran_font():
    """خط نص الآيات: QURAN_FONT ثم خط مصحفي في المستودع (Amiri Quran/Uthmanic/...) ثم أي خط عربي صالح."""
    f = _pick("QURAN_FONT", ("uthmanic", "hafs", "qpc", "kfgq", "mushaf", "amiriquran", "scheherazade", "quran", "amiri"))
    if f:
        return f
    f = _pick("QURAN_FONT", ("naskh", "noto", "arab", "kufi", "cairo", "tajawal", "scheherazade", "lateef"))
    if f:
        return f
    f = next((x for x in _all_fonts() if _openable(x)), None)
    if f:
        return f
    raise FileNotFoundError("لا يوجد أي خط صالح في المستودع (ضع خطًا عربيًا في assets/ أو quran/)")


def _find_head_font():
    """خط العناوين: HEAD_FONT ثم Noto Naskh Bold ثم أي خط عربي غامق/نسخ، وأخيرًا خط الآيات نفسه."""
    f = _pick("HEAD_FONT", ("arefruqaa", "reemkufi", "amiri-bold", "amiribold", "notonaskharabic-bold", "notonaskh", "noto", "naskh", "kufi", "cairo", "tajawal"))
    return f or _find_quran_font()


_FONT_CACHE = {}


def _head_embolden():
    """خط العناوين الخفيف (Regular) يُثخَّن بحبر إضافي 2px؛ أما الغامق أصلًا فلا."""
    name = os.path.basename(_fonts()[1]).lower()
    return 0 if any(k in name for k in ("bold", "black", "heavy", "semibold", "wght")) else 2


def _fonts():
    if "f" not in _FONT_CACHE:
        _FONT_CACHE["f"] = (_find_quran_font(), _find_head_font())
    return _FONT_CACHE["f"]


# ---------------------------------------------------------------- أدوات
_DIAC = re.compile("[\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")
BASMALA = "بِسْمِ ٱللَّهِ ٱلرَّحْمَـٰنِ ٱلرَّحِيمِ"


def _ar(n):
    return str(n).translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))


def _plain_surah(name):
    t = _DIAC.sub("", name).replace("ٱ", "ا").strip()
    return t[5:].strip() if t.startswith("سورة") else t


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
            if r.status_code == 404:                       # لا فائدة من إعادة المحاولة
                raise FileNotFoundError(f"404: {url}")
            r.raise_for_status()
            return r
        except FileNotFoundError:
            raise
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"   ↻ فشل ({i}/{tries}): {str(e)[:120]}")
            time.sleep(3 * i)
    raise last


def _surah(n):
    d = _get(f"https://api.alquran.cloud/v1/surah/{n}/quran-uthmani", 30).json()["data"]
    return d["name"], [a["text"] for a in d["ayahs"]], d.get("revelationType", "")


def _download(folder, s, a, tmp, mirror=None):
    p = os.path.join(tmp, f"{s:03d}{a:03d}.mp3")
    if os.path.exists(p):
        return p
    try:
        r = _get(f"https://everyayah.com/data/{folder}/{s:03d}{a:03d}.mp3", 60)
    except Exception as e:  # noqa: BLE001
        if not mirror:
            if isinstance(e, FileNotFoundError):
                raise RuntimeError(f"مجلد القارئ '{folder}' غير صحيح على everyayah.com ({e})") from e
            raise
        print(f"⚠️  everyayah فشل ({str(e)[:80]}) — المصدر الاحتياطي")
        r = _get(mirror, 60)
    with open(p, "wb") as f:
        f.write(r.content)
    return p


def _translation(surah):
    """ترجمة السورة (اختيارية، لا تُفشل البناء). يرجع قاموس {رقم الآية: النص} أو None."""
    code = os.environ.get("TRANSLATION", "").strip().lower()
    if code not in TRANS_EDITIONS:
        return None
    try:
        d = _get(f"https://api.alquran.cloud/v1/surah/{surah}/{TRANS_EDITIONS[code]}", 30).json()["data"]
        return {a["numberInSurah"]: a["text"].strip() for a in d["ayahs"]}
    except Exception as e:  # noqa: BLE001
        print("⚠️  الترجمة غير متاحة:", str(e)[:100])
        return None


def _latin_font():
    cands = [os.environ.get("TRANS_FONT", ""),
             "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
             "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
             "/usr/share/fonts/truetype/freefont/FreeSans.ttf"]
    return next((c for c in cands if c and os.path.isfile(c)), None)


# ---- تقسيم الآية الطويلة
def _silence_mids(path):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", path, "-af", "silencedetect=noise=-35dB:d=0.25",
                        "-f", "null", "-"], capture_output=True, text=True)
    st = [float(x) for x in re.findall(r"silence_start: ([0-9.]+)", r.stderr)]
    en = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", r.stderr)]
    return [(x + y) / 2 for x, y in zip(st, en)]


def _split_points(path, dur):
    """يقسم الصوت إلى أجزاء ≤ MAX_AUDIO بقصّ عند أقرب سكتة لنقاط التقسيم المتساوية."""
    n = max(2, math.ceil(dur / (MAX_AUDIO - 10)))
    mids = _silence_mids(path)
    cuts = []
    for k in range(1, n):
        t = dur * k / n
        prev = cuts[-1] if cuts else 0
        near = [m for m in mids if abs(m - t) <= 5 and m > prev + 8]
        cuts.append(min(near, key=lambda m: abs(m - t)) if near else t)
    pts = [0.0] + cuts + [dur]
    parts = list(zip(pts[:-1], pts[1:]))
    if any(e - s_ > MAX_AUDIO for s_, e in parts):
        parts = [(dur * k / n, dur * (k + 1) / n) for k in range(n)]
    return parts


def _clean_ayah(text, surah, ayah):
    """بعض النسخ تُلصق البسملة بأول آية من كل سورة (عدا الفاتحة)، والصوت لا يحتويها."""
    if ayah == 1 and surah not in (1, 9):
        words = text.split(" ")
        if len(words) > 4 and _DIAC.sub("", words[0]).replace("ٱ", "ا") == "بسم":
            return " ".join(words[4:])
    return text


def _wrap(draw, text, font, max_w, direction="rtl"):
    lines, cur = [], ""
    for w in text.split(" "):
        t = (cur + " " + w).strip()
        b = draw.textbbox((0, 0), t, font=font, direction=direction)
        if b[2] - b[0] <= max_w:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


# ---------------------------------------------------------------- الرسم
# المنطقة الآمنة لواجهة Shorts: عمود الأيقونات يمينًا (x>~950) والعنوان/الصوت في الأسفل (y>~1650)
PANEL = (96, 506, W - 96, 1446)          # لوحة الآيات
TEXT_PAD_X, TEXT_PAD_Y = 56, 50
PAGE_SIZE = 78                            # حجم الخط المرجعي للتقسيم إلى صفحات


def _gradient(alpha):
    top = Image.new("RGB", (W, H), GREEN_TOP)
    bot = Image.new("RGB", (W, H), GREEN_BOT)
    g = Image.composite(bot, top, Image.linear_gradient("L").resize((W, H))).convert("RGBA")
    g.putalpha(alpha)
    return g


def _star(d, cx, cy, r, fill=None, outline=None, width=2, inner=0.62):
    """نجمة ثمانية الرؤوس (خاتم سليماني) — زخرفة إسلامية كلاسيكية."""
    pts = []
    for k in range(16):
        ang = math.pi * k / 8 - math.pi / 2
        rad = r if k % 2 == 0 else r * inner
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    if fill:
        d.polygon(pts, fill=fill)
    if outline:
        d.line(pts + [pts[0]], fill=outline, width=width, joint="curve")


def _diamond(d, cx, cy, r, fill):
    d.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], fill=fill)


_GOLD_STOPS = ((0.0, (255, 243, 204)), (0.45, (238, 208, 134)), (1.0, (188, 142, 68)))   # فاتح → ذهبي → عتيق


def _gold_gradient(w, h):
    col = Image.new("RGB", (1, h))
    px = col.load()
    for yy in range(h):
        t = yy / max(1, h - 1)
        for (t0, c0), (t1, c1) in zip(_GOLD_STOPS, _GOLD_STOPS[1:]):
            if t0 <= t <= t1:
                k = (t - t0) / (t1 - t0)
                px[0, yy] = tuple(int(c0[i] + (c1[i] - c0[i]) * k) for i in range(3))
                break
    return col.resize((w, h))


def _gradient_text(img, text, font, x, y, outline=None):
    """نص بتدرّج ذهبي عمودي (لمعة في الأعلى وعمق في الأسفل) بدل اللون المسطّح."""
    probe = ImageDraw.Draw(Image.new("L", (10, 10)))
    b = probe.textbbox((0, 0), text, font=font, direction="rtl")
    emb = _head_embolden()
    outline = HEAD_OUTLINE if outline is None else outline
    if outline:                                         # حد داكن صلب حول الحروف: يضمن القراءة فوق أي خلفية
        om = Image.new("L", (W, H), 0)
        ImageDraw.Draw(om).text((x, y), text, font=font, fill=255, direction="rtl",
                                stroke_width=emb + outline, stroke_fill=255)
        ol = Image.new("RGBA", (W, H), OUTLINE + (0,))
        ol.putalpha(om.point(lambda v: int(v * 0.95)))
        img.alpha_composite(ol)
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).text((x, y), text, font=font, fill=255, direction="rtl", stroke_width=emb, stroke_fill=255)
    y0, y1 = max(0, int(y + b[1]) - 6 - emb), min(H, int(y + b[3]) + 6 + emb)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    layer.paste(_gold_gradient(W, max(1, y1 - y0)), (0, y0))
    layer.putalpha(m)
    img.alpha_composite(layer)


def _glow_text(img, text, font, y, color, blur=16, strength=0.8, shadow=True):
    """نص ذهبي بتوهج ناعم وظل خفيف، متمركز أفقيًا."""
    tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    b = tmp.textbbox((0, 0), text, font=font, direction="rtl")
    x = (W - (b[2] - b[0])) / 2
    if shadow:
        sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(sh).text((x, y + 5), text, font=font, fill=(0, 0, 0, 170), direction="rtl")
        img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(6)))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).text((x, y), text, font=font, fill=color + (int(255 * strength),), direction="rtl")
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(blur)))
    if color == GOLD:
        _gradient_text(img, text, font, x, y)
    else:
        ImageDraw.Draw(img).text((x, y), text, font=font, fill=color + (255,), direction="rtl")
    return b[2] - b[0]


def _corner(d, cx, cy, quad):
    """زخرفة ركن الإطار: أقواس متحدة المركز ونجمة صغيرة. quad: 0=أعلى-يسار 1=أعلى-يمين 2=أسفل-يمين 3=أسفل-يسار."""
    start = (0, 90, 180, 270)[quad]
    sx, sy = ((1, 1), (-1, 1), (-1, -1), (1, -1))[quad]
    for r, w, al in ((92, 3, 235), (68, 2, 170), (44, 2, 120)):
        d.arc([cx - r, cy - r, cx + r, cy + r], start, start + 90, fill=GOLD + (al,), width=w)
    _star(d, cx + sx * 30, cy + sy * 30, 11, fill=GOLD + (230,))


def _panel_mask(tmp, panel=None):
    """قناع اللوحة (أبيض داخل المستطيل المدوَّر) لتطبيق الضبابية على الفيديو خلفها فقط."""
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).rounded_rectangle(panel or PANEL, radius=56, fill=255)
    p = os.path.join(tmp, "panelmask.png")
    m.filter(ImageFilter.GaussianBlur(1.5)).save(p)
    return p


def _render_layers(surah_plain, reciter_name, rng, opaque, tmp, panel=None, meta=""):
    P = panel or PANEL                                  # مستطيل لوحة الرسم (قد يكون أصغر من منطقة النص الكاملة)
    """ثلاث طبقات: tint (الخلفية/الصبغة) + pattern (النقش المتحرك ببطء) + deco (الإطار والعناوين واللوحة والتذييل)."""
    quran_font, head_font = _fonts()
    dark = (6, 40, 34)
    fills = opaque or BACKDROP == "glass"                # هل تُرسم خلفيات (لوحة/كرتوش/كبسولة) خلف الكتابة؟

    # --- 1) الخلفية: تدرّج أخضر + توهج خلف الرأس + تعتيم الأطراف
    tint = _gradient(255 if opaque else BG_TINT)
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([W / 2 - 520, 120, W / 2 + 520, 620], fill=(60, 150, 125, 95 if opaque else 0))
    tint.alpha_composite(glow.filter(ImageFilter.GaussianBlur(120)))
    vig_mask = Image.radial_gradient("L").resize((W, H)).point(lambda v: max(0, int((v - 110) * (0.95 if opaque else 0))))
    vig = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    vig.putalpha(vig_mask)
    tint.alpha_composite(vig)
    tint_p = os.path.join(tmp, "tint.png")
    tint.save(tint_p)

    # --- 2) النقش: نجوم ثمانية في شبكة (أكبر من الإطار ليتحرك ببطء دون كشف الحواف)
    PW, PH = W + 160, H + 160
    pat = Image.new("RGBA", (PW, PH), (0, 0, 0, 0))
    pd = ImageDraw.Draw(pat)
    pf = 1.0 if opaque else 0.0                      # النقش أخفت فوق الفيديو
    cell = 150
    for j in range(-1, PH // cell + 2):
        for i in range(-1, PW // cell + 2):
            _star(pd, i * cell, j * cell, 50, outline=(255, 255, 255, int(16 * pf)), width=2)
            _star(pd, i * cell + cell / 2, j * cell + cell / 2, 22, outline=(255, 255, 255, int(12 * pf)), width=2)
    pat_p = os.path.join(tmp, "pattern.png")
    pat.save(pat_p)

    # --- 3) الزخارف والنصوص
    deco = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(deco)
    halo = Image.new("RGBA", (W, H), (0, 0, 0, 0))     # ظل محلي خلف الحروف فقط لوضوحها فوق فيديو شفّاف
    hd = ImageDraw.Draw(halo)
    if FRAME_ON or opaque:
        d.rounded_rectangle([20, 20, W - 20, H - 20], radius=44, outline=GOLD + (235,), width=3)
        d.rounded_rectangle([38, 38, W - 38, H - 38], radius=34, outline=GOLD + (140,), width=2)
        for quad, (cx, cy) in enumerate(((46, 46), (W - 46, 46), (W - 46, H - 46), (46, H - 46))):
            _corner(d, cx, cy, quad)
        _star(d, W / 2, H - 38, 16, fill=dark + (255,), outline=GOLD + (230,), width=2)     # نجمة منتصف الحد السفلي

    def center(t, font, y, fill=GOLD):
        b = d.textbbox((0, 0), t, font=font, direction="rtl")
        if not opaque:
            hd.text(((W - (b[2] - b[0])) / 2, y), t, font=font, fill=(0, 0, 0, 215), direction="rtl",
                    stroke_width=7, stroke_fill=(0, 0, 0, 215))
        if fill == GOLD:
            _gradient_text(deco, t, font, (W - (b[2] - b[0])) / 2, y)
        else:
            e1 = _head_embolden() // 2                   # تثخين بسيط للنص الأبيض مع الخط الخفيف
            xx = (W - (b[2] - b[0])) / 2
            d.text((xx, y), t, font=font, fill=OUTLINE + (255,), direction="rtl",       # حد داكن صلب
                   stroke_width=4 + e1, stroke_fill=OUTLINE + (255,))
            d.text((xx, y), t, font=font, fill=fill, direction="rtl", stroke_width=e1, stroke_fill=fill)
        return b[2] - b[0]

    # «القرآن الكريم» بين خطين بنقطة ومعين
    tw = center("القرآن الكريم", ImageFont.truetype(head_font, 64), 160)
    ly = 224
    for sgn in (-1, 1):
        x0 = W / 2 + sgn * (tw / 2 + 36)
        x1 = x0 + sgn * 220
        d.line([(x0, ly), (x1, ly)], fill=GOLD + (230,), width=3)
        _diamond(d, x1 + sgn * 14, ly, 8, GOLD + (255,))
        d.ellipse([x1 + sgn * 36 - 4, ly - 4, x1 + sgn * 36 + 4, ly + 4], fill=GOLD + (200,))
    # اسم السورة: توهج + ظل
    sfont = ImageFont.truetype(head_font, 124)
    banner_bottom = None
    if BANNER_ON:                                       # كرتوش كالمصحف: كبسولة بحدين ذهبيين ونجمتين عند الطرفين
        sbb = d.textbbox((0, 0), f"سورة {surah_plain}", font=sfont, direction="rtl")
        cyb = 272 + (sbb[1] + sbb[3]) / 2
        bw = min(W - 250, max((sbb[2] - sbb[0]) + 240, 620))
        bh = min(190, (sbb[3] - sbb[1]) + 54)
        bx0, bx1, by0, by1 = W / 2 - bw / 2, W / 2 + bw / 2, cyb - bh / 2, cyb + bh / 2
        cart = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        cd = ImageDraw.Draw(cart)
        cd.rounded_rectangle([bx0, by0, bx1, by1], radius=bh / 2, fill=(dark + ((70 if opaque else 55),)) if fills else None, outline=GOLD + (240,), width=3)
        cd.rounded_rectangle([bx0 + 11, by0 + 11, bx1 - 11, by1 - 11], radius=bh / 2 - 11, outline=GOLD + (110,), width=1)
        for cx in (bx0 - 34, bx1 + 34):
            _star(cd, cx, cyb, 19, fill=dark + (255,), outline=GOLD + (255,), width=2)
            _star(cd, cx, cyb, 7, fill=GOLD + (255,))
        deco.alpha_composite(cart)
        d = ImageDraw.Draw(deco)
        banner_bottom = by1
    if not opaque:                                      # ظل محلي خلف اسم السورة فوق الفيديو
        sb = d.textbbox((0, 0), f"سورة {surah_plain}", font=sfont, direction="rtl")
        hd.text(((W - (sb[2] - sb[0])) / 2, 272), f"سورة {surah_plain}", font=sfont, fill=(0, 0, 0, 225),
                direction="rtl", stroke_width=10, stroke_fill=(0, 0, 0, 225))
    _glow_text(deco, f"سورة {surah_plain}", sfont, 272, GOLD, strength=(0.8 if opaque else 0.0))
    d = ImageDraw.Draw(deco)

    if meta and META_ON:                                # «سورة مدنية • ٢٨٦ آية» بخط صغير هادئ إن اتسع المكان
        mfont = ImageFont.truetype(head_font, 30)
        mb = d.textbbox((0, 0), meta, font=mfont, direction="rtl")
        my = (banner_bottom + 12) if banner_bottom is not None else 466
        if my + (mb[3] - mb[1]) + 8 <= P[1]:
            mx = (W - (mb[2] - mb[0])) / 2
            if not opaque:
                hd.text((mx, my), meta, font=mfont, fill=(0, 0, 0, 200), direction="rtl", stroke_width=5, stroke_fill=(0, 0, 0, 200))
            d.text((mx, my), meta, font=mfont, fill=OUTLINE + (255,), direction="rtl", stroke_width=3, stroke_fill=OUTLINE + (255,))
            d.text((mx, my), meta, font=mfont, fill=(236, 240, 232), direction="rtl")

    # فاصل زخرفي تحت اسم السورة (يُستغنى عنه حين توجد لوحة الاسم)
    fy = 452
    for sgn in ((-1, 1) if banner_bottom is None else ()):
        d.line([(W / 2 + sgn * 38, fy), (W / 2 + sgn * 330, fy)], fill=GOLD + (200,), width=2)
        d.ellipse([W / 2 + sgn * 345 - 5, fy - 5, W / 2 + sgn * 345 + 5, fy + 5], fill=GOLD + (230,))
        d.ellipse([W / 2 + sgn * 100 - 4, fy - 12, W / 2 + sgn * 100 + 4, fy - 4], fill=GOLD + (160,))
    if banner_bottom is None:
        _star(d, W / 2, fy, 22, fill=dark + (255,), outline=GOLD + (255,), width=3)
        _star(d, W / 2, fy, 8, fill=GOLD + (255,))

    # لوحة الآيات: ظل ناعم + تعبئة + حد مزدوج + نجوم الأركان
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([P[0], P[1] + 14, P[2], P[3] + 14], radius=56, fill=(0, 0, 0, 150 if opaque else 0))
    deco.alpha_composite(sh.filter(ImageFilter.GaussianBlur(24)))
    d = ImageDraw.Draw(deco)
    if fills or PANEL_BORDER:                           # بلا تعبئة فوق الفيديو: حد رفيع فقط
        d.rounded_rectangle(P, radius=56, fill=(dark + ((PANEL_ALPHA if not opaque else 80),)) if fills else None,
                            outline=GOLD + (220,), width=3)
    if not opaque and fills:                            # لمعة زجاج ناعمة عند الحافة العليا فقط
        gh = int(min(170, P[3] - P[1]))
        ga = Image.linear_gradient("L").resize((P[2] - P[0], gh)).transpose(Image.FLIP_TOP_BOTTOM).point(lambda v: int(v * 34 / 255))
        sa = Image.new("L", (W, H), 0)
        sa.paste(ga, (P[0], P[1]))
        clip = Image.new("L", (W, H), 0)
        ImageDraw.Draw(clip).rounded_rectangle(P, radius=56, fill=255)
        sheen = Image.new("RGBA", (W, H), (255, 255, 255, 0))
        sheen.putalpha(ImageChops.multiply(sa, clip))
        deco.alpha_composite(sheen)
        d = ImageDraw.Draw(deco)
    if fills or PANEL_BORDER:
        d.rounded_rectangle([P[0] + 12, P[1] + 12, P[2] - 12, P[3] - 12], radius=44,
                            outline=GOLD + (80,), width=1)
        for cx, cy in ((P[0], P[1]), (P[2], P[1]), (P[0], P[3]), (P[2], P[3])):
            _star(d, cx, cy, 15, fill=dark + (255,), outline=GOLD + (240,), width=2)

    # التذييل: نطاق الآيات داخل كبسولة + اسم القارئ بين زخرفتين
    rf = ImageFont.truetype(head_font, 54)
    rw = d.textbbox((0, 0), rng, font=rf, direction="rtl")
    rw = rw[2] - rw[0]
    d.rounded_rectangle([W / 2 - rw / 2 - 64, 1486, W / 2 + rw / 2 + 64, 1580], radius=47,
                        fill=(dark + (150,)) if fills else None, outline=GOLD + (210,), width=2)
    center(rng, rf, 1497)
    nf = ImageFont.truetype(head_font, 42)
    nw = center(f"تلاوة {reciter_name}", nf, 1610, fill=(238, 238, 232))
    for sgn in (-1, 1):
        x0 = W / 2 + sgn * (nw / 2 + 28)
        d.line([(x0, 1636), (x0 + sgn * 90, 1636)], fill=GOLD + (170,), width=2)
        _diamond(d, x0 + sgn * 104, 1636, 6, GOLD + (230,))
    if not opaque:
        deco = Image.alpha_composite(halo.filter(ImageFilter.GaussianBlur(9)), deco)
    deco_p = os.path.join(tmp, "deco.png")
    deco.save(deco_p)
    return tint_p, pat_p, deco_p


def _norm(t):
    return " ".join(w for w in t.split(" ") if w)


def _body(items):
    """items = [(رقم الآية، النص، هل نضع علامة نهاية الآية)]"""
    return " ".join(f"{_norm(t)} ﴿{_ar(n)}﴾" if mk else _norm(t) for n, t, mk in items)


def _areas(has_trans):
    """ارتفاع منطقة الآيات ومنطقة الترجمة داخل اللوحة."""
    height = (PANEL[3] - PANEL[1]) - 2 * TEXT_PAD_Y
    return (int(height * 0.70), height - int(height * 0.70)) if has_trans else (height, 0)


TEXT_COLOR = (252, 248, 236)                                                # أبيض عاجي دافئ بدل الأبيض الصرف
TEXT_STROKE = {"regular": 0, "medium": 1, "bold": 2}.get((os.environ.get("TEXT_WEIGHT") or "bold").strip().lower(), 1)
BACKDROP = (os.environ.get("BACKDROP") or "none").strip().lower()                # none: الفيديو وحده خلف الكتابة | glass: زجاج ضبابي أسود خلف اللوحة
PANEL_BORDER = os.environ.get("PANEL_BORDER", "on").strip().lower() != "off"  # حد ذهبي رفيع حول الكتابة (خطّ فقط، ولا شيء خلفها)
OUTLINE = (3, 12, 10)                                                         # لون الحد الداكن حول الحروف
HEAD_OUTLINE = 4                                                              # سماكة الحد حول العناوين الذهبية (px)
DIM_COLOR = (158, 158, 150)                                                  # لون الآيات غير الجارية عند التركيز
FOCUS_ON = os.environ.get("FOCUS", "on").strip().lower() != "off"            # تركيز على الآية الجارية بتخفيت الباقيات
META_ON = os.environ.get("META_LINE", "on").strip().lower() != "off"         # سطر «مكية • عدد الآيات» تحت اسم السورة
BANNER_ON = os.environ.get("BANNER", "on").strip().lower() != "off"          # لوحة زخرفية لاسم السورة كالمصحف
JUSTIFY = os.environ.get("JUSTIFY", "on").strip().lower() != "off"          # محاذاة الأسطر للطرفين كالمصحف
MARKER_STYLE = (os.environ.get("MARKER") or "rosette").strip().lower()          # rosette (وردة مرسومة) | text (﴿٥﴾ من الخط)


def _tokens_of(items):
    """رموز الصفحة: (رقم الآية، الكلمة أو رقم الآية للعلامة، هل هي علامة نهاية الآية)."""
    toks = []
    for n, t, mk in items:
        toks += [(n, w, False) for w in _norm(t).split(" ") if w]
        if mk:
            toks.append((n, _ar(n), True))
    return toks


class _Metrics:
    """قياسات الكلمات والمسافات لخط وحجم معيّنين (مصدر واحد للتقسيم والرسم وإبراز الكلمات)."""

    def __init__(self, d, font):
        self.d, self.font, self.size = d, font, font.size
        self.sp = d.textlength(" ", font=font, direction="rtl") or font.size * 0.25
        self.mw = font.size * 1.04 if MARKER_STYLE == "rosette" else None      # قطر وردة الآية
        self.gm = font.size * 0.14                                              # المسافة بين الكلمة وعلامتها
        self._c = {}

    def w(self, tok):
        n, word, is_m = tok
        if is_m:
            return self.mw if self.mw else self.d.textlength(f"﴿{word}﴾", font=self.font, direction="rtl")
        if word not in self._c:
            self._c[word] = self.d.textlength(word, font=self.font, direction="rtl")
        return self._c[word]

    def gap(self, nxt):
        return self.gm if nxt[2] else self.sp


def _units(toks):
    """تُلصق علامة نهاية الآية بالكلمة التي قبلها فلا يفصل بينهما سطر جديد."""
    units = []
    for t in toks:
        if t[2] and units:
            units[-1].append(t)
        else:
            units.append([t])
    return units


def _unit_w(m, u):
    return sum(m.w(t) for t in u) + sum(m.gap(t) for t in u[1:])


def _greedy(m, units, max_w):
    lines, cur, cw = [], [], 0.0
    for u in units:
        uw = _unit_w(m, u)
        add = uw if not cur else m.sp + uw
        if cur and cw + add > max_w:
            lines.append(cur)
            cur, cw = [u], uw
        else:
            cur.append(u)
            cw += add
    if cur:
        lines.append(cur)
    return lines


def _lines(d, items, font, width):
    """أسطر متوازنة: نفس عدد الأسطر الجشع لكن بأقل عرض ممكن فلا تبقى كلمة يتيمة في آخر سطر."""
    m = _Metrics(d, font)
    units = _units(_tokens_of(items))
    lines = _greedy(m, units, width)
    n = len(lines)
    if n >= 2:
        lo, hi = width * 0.55, width
        for _ in range(14):
            mid = (lo + hi) / 2
            if len(_greedy(m, units, mid)) <= n:
                hi = mid
            else:
                lo = mid
        lines = _greedy(m, units, hi)
    return [[t for u in ln for t in u] for ln in lines]


def _line_boxes(m, line, target):
    """(x0, x1) لكل رمز في السطر بالترتيب المنطقي؛ إن أُعطي target تُوزَّع المسافات حتى يبلغ عرضه."""
    ws = [m.w(t) for t in line]
    gaps = [m.gap(t) for t in line[1:]]
    natural = sum(ws) + sum(gaps)
    extra = 0.0
    nsp = sum(1 for t in line[1:] if not t[2])
    if JUSTIFY and target and nsp and natural < target:
        extra = min((target - natural) / nsp, m.sp * 1.3)
    gaps = [g + (extra if not t[2] else 0.0) for g, t in zip(gaps, line[1:])]
    right = (W + sum(ws) + sum(gaps)) / 2
    out = []
    for i, w in enumerate(ws):
        out.append((right - w, right))
        if i < len(gaps):
            right = right - w - gaps[i]
    return out


def _place(m, lines):
    nat = [sum(m.w(t) for t in ln) + sum(m.gap(t) for t in ln[1:]) for ln in lines]
    target = max(nat[:-1]) if len(lines) > 1 else None
    res = []
    for i, ln in enumerate(lines):
        tg = target
        if i == len(lines) - 1 and (tg is None or nat[i] < 0.72 * tg):
            tg = None                                   # آخر سطر قصير يبقى كما هو (كالمصحف)
        res.append(_line_boxes(m, ln, tg))
    return res


_ROS_CACHE = {}


def _rosette(num_txt, D, font_path):
    """وردة نهاية الآية: حد ذهبي مفصّص، قلب داكن، حلقة داخلية، ورقم الآية بالهندية. تُرسم بدقة 4× ثم تُصغَّر."""
    key = (num_txt, int(D), font_path)
    if key in _ROS_CACHE:
        return _ROS_CACHE[key]
    S = 4
    R = D * S / 2
    side = int(2 * R + 10 * S)
    c = side / 2
    img = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    g = ImageDraw.Draw(img)

    def lobed(rad, lobes=16, depth=0.085):
        return [(c + rad * (1 + depth * math.cos(lobes * a)) * math.cos(a), c + rad * (1 + depth * math.cos(lobes * a)) * math.sin(a))
                for a in (2 * math.pi * k / 720 for k in range(720))]

    g.polygon(lobed(R * 1.0), fill=OUTLINE + (235,))         # حد داكن خارجي لتبرز فوق أي خلفية
    g.polygon(lobed(R * 0.92), fill=GOLD + (255,))
    g.polygon(lobed(R * 0.80), fill=(6, 38, 32, 245))
    g.ellipse([c - R * 0.60, c - R * 0.60, c + R * 0.60, c + R * 0.60], outline=GOLD + (210,), width=int(S * 1.3))
    fsz = int(D * S * (0.55 if len(num_txt) <= 2 else 0.41))
    g.text((c, c), num_txt, font=ImageFont.truetype(font_path, fsz), fill=GOLD + (255,), anchor="mm")
    out = img.resize((int(side / S), int(side / S)), Image.LANCZOS)
    _ROS_CACHE[key] = out
    return out


def _cy_off(d, font):
    """إزاحة مركز جسم الحروف العمودي عن أعلى السطر (لمحاذاة الوردة مع الكلمات)."""
    b = d.textbbox((0, 0), "الم", font=font, direction="rtl")
    return (b[1] + b[3]) / 2


def _layout(d, items, basmala, has_trans):
    """تخطيط الصفحة: يرجع (font, lines, lh, y_أول_سطر، ar_h). lines قوائم رموز؛ نفسه للرسم ولمواضع الكلمات."""
    quran_font, _ = _fonts()
    width = (PANEL[2] - PANEL[0]) - 2 * TEXT_PAD_X
    ar_h, _tr = _areas(has_trans)
    size = 84
    while True:
        font = ImageFont.truetype(quran_font, size)
        lines = _lines(d, items, font, width)
        lh = int(size * 1.78)
        total = lh * (len(lines) + (1 if basmala else 0))
        if total <= ar_h or size <= 36:
            break
        size -= 2
    y = PANEL[1] + TEXT_PAD_Y + (ar_h - total) / 2
    return font, lines, lh, y, ar_h


def _render_page(items, basmala, out, trans=None, active=None):
    """صفحة نص واحدة (شفافة) فوق اللوحة. trans = نص الترجمة أو None. active = رقم الآية الجارية (الباقيات تُخفَّت)."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    font, lines, lh, y, ar_h = _layout(d, items, basmala, bool(trans))
    width = (PANEL[2] - PANEL[0]) - 2 * TEXT_PAD_X
    _, tr_h = _areas(bool(trans))
    top = PANEL[1] + TEXT_PAD_Y
    quran_font, _ = _fonts()

    def center(t, f, yy, fill, direction="rtl", stroke=1):
        b = d.textbbox((0, 0), t, font=f, direction=direction)
        xx = (W - (b[2] - b[0])) / 2
        if fill == GOLD:
            _gradient_text(img, t, f, xx, yy)
        else:
            d.text((xx, yy), t, font=f, fill=OUTLINE + (255,), direction=direction, stroke_width=4, stroke_fill=OUTLINE + (255,))
            d.text((xx, yy), t, font=f, fill=fill, direction=direction)

    sh_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))     # ظل ناعم خلف الكلمات لعمق وقراءة أوضح
    shd = ImageDraw.Draw(sh_layer)
    if basmala:
        center(BASMALA, font, y, GOLD)
        y += lh
    m = _Metrics(d, font)
    off = _cy_off(d, font)
    ow = max(3, int(font.size * 0.04)) + TEXT_STROKE        # حد داكن ~3px خارج الحرف: يضمن القراءة دون أن يطغى على خطوطه الرفيعة
    todo = []
    for ln, boxes in zip(lines, _place(m, lines)):
        for (n, word, is_m), (x0, x1) in zip(ln, boxes):
            if is_m and m.mw:
                ros = _rosette(word, m.mw, quran_font)
                img.alpha_composite(ros, (int((x0 + x1) / 2 - ros.width / 2), int(y + off - ros.height / 2)))
            else:
                todo.append((x0, y, f"﴿{word}﴾" if is_m else word,
                             TEXT_COLOR if (active is None or n == active) else DIM_COLOR))
        y += lh
    for x0, yy, txt, col in todo:                       # ظل ناعم واسع (يخفف الخلفيات المزدحمة)
        shd.text((x0, yy + 2), txt, font=font, fill=(0, 0, 0, 120), direction="rtl",
                 stroke_width=ow + 1, stroke_fill=(0, 0, 0, 120))
    for x0, yy, txt, col in todo:                       # الحد الداكن الصلب لكل الكلمات أولًا
        d.text((x0, yy), txt, font=font, fill=OUTLINE + (255,), direction="rtl",
               stroke_width=ow, stroke_fill=OUTLINE + (255,))
    for x0, yy, txt, col in todo:                       # ثم حشو الحروف فوقها
        d.text((x0, yy), txt, font=font, fill=col, direction="rtl", stroke_width=TEXT_STROKE, stroke_fill=col)

    if trans:                                            # الترجمة: خط لاتيني أصغر تحت فاصل ذهبي
        lf_path = _latin_font()
        if lf_path:
            sep_y = top + ar_h + 4
            d.line([(PANEL[0] + 120, sep_y), (PANEL[2] - 120, sep_y)], fill=GOLD + (110,), width=2)
            tsize, tl = 32, []
            while True:
                tf = ImageFont.truetype(lf_path, tsize)
                tl = _wrap(d, trans, tf, width, direction="ltr")
                tlh = int(tsize * 1.35)
                if tlh * len(tl) <= tr_h - 14 or tsize <= 20:
                    break
                tsize -= 1
            maxl = max(1, (tr_h - 14) // tlh)
            if len(tl) > maxl:
                tl = tl[:maxl]
                tl[-1] = tl[-1].rstrip(" ,.;") + "…"
            ty = sep_y + 12
            for ln in tl:
                center(ln, tf, ty, (225, 235, 230), direction="ltr", stroke=0)
                ty += tlh
    img = Image.alpha_composite(sh_layer.filter(ImageFilter.GaussianBlur(4)), img)
    img.save(out)


def _word_boxes(items, basmala, has_trans):
    """مواضع كل كلمة في الصفحة (لإبراز الكلمة الجارية) من نفس التخطيط الذي يُرسم به النص."""
    d = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    font, lines, lh, y, _ = _layout(d, items, basmala, has_trans)
    if basmala:
        y += lh
    m = _Metrics(d, font)
    boxes = []
    for ln, bx in zip(lines, _place(m, lines)):
        for (n, word, is_m), (x0, x1) in zip(ln, bx):
            boxes.append({"ayah": n, "word": word, "marker": is_m, "y": y, "size": font.size, "x0": x0, "x1": x1})
        y += lh
    return boxes


def _word_times(boxes, starts, durs, offset=0.0):
    """يوزّع زمن كل آية على كلماتها بالتناسب مع عدد حروفها (تقدير تقريبي، لا توقيت حقيقي)."""
    by = {}
    for i, bx in enumerate(boxes):
        if not bx["marker"]:
            by.setdefault(bx["ayah"], []).append(i)
    for n, idx in by.items():
        w = [len(_DIAC.sub("", boxes[i]["word"])) + 1 for i in idx]
        tot, t = sum(w), starts[n]
        for i, wi in zip(idx, w):
            dd = durs[n] * wi / tot
            boxes[i]["t0"], boxes[i]["t1"] = max(t + offset, 0.0), max(t + dd + offset, 0.0)
            t += dd
    return boxes


def _highlight_chain(boxes, t_min=0.0):
    """مؤشر الكلمة الجارية. افتراضيًا خط ذهبي تحتها (بحدّ داكن) فلا يظهر شيء خلف الكتابة؛
    ومع BACKDROP=glass مستطيل ذهبي شفاف خلفها كما كان."""
    parts = []
    for bx in boxes:
        if bx["marker"] or "t0" not in bx:
            continue
        en = f"enable='between(t,{max(bx['t0'], t_min):.2f},{max(bx['t1'], t_min):.2f})'"
        if BACKDROP == "glass":
            x, y = int(bx["x0"] - 8), int(bx["y"] + bx["size"] * 0.12)
            w, h = int(bx["x1"] - bx["x0"] + 16), int(bx["size"] * 1.15)
            parts.append(f"drawbox=x={x}:y={y}:w={w}:h={h}:color=0xE2C480@0.34:t=fill:{en}")
        else:
            x, w = int(bx["x0"] - 2), int(bx["x1"] - bx["x0"] + 4)
            y = int(bx["y"] + bx["size"] * 1.22)
            th = max(5, int(bx["size"] * 0.07))
            parts.append(f"drawbox=x={x - 3}:y={y - 3}:w={w + 6}:h={th + 6}:color=0x030C0A@0.92:t=fill:{en}")   # حد داكن
            parts.append(f"drawbox=x={x}:y={y}:w={w}:h={th}:color=0xF0D890@1.0:t=fill:{en}")                    # الخط الذهبي
    return ",".join(parts)


def _fit_panel(pages, basmala_first, has_trans):
    """لوحة الرسم/الزجاج تتبع أطول صفحة نصًّا بدل المستطيل الكامل الثابت، فتزداد المساحة الشفافة (PANEL_FIT=off للتعطيل)."""
    if has_trans or os.environ.get("PANEL_FIT", "on").strip().lower() == "off":
        return PANEL
    d = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    tallest = 0
    for i, pg in enumerate(pages):
        bm = basmala_first and i == 0
        _f, lines, lh, _y, _ar = _layout(d, pg, bm, False)
        tallest = max(tallest, lh * (len(lines) + (1 if bm else 0)))
    full = PANEL[3] - PANEL[1]
    h = int(min(full, max(tallest + 2 * 78, 420)))
    cy = (PANEL[1] + PANEL[3]) / 2                       # نفس مركز كتلة النص في _layout
    return (PANEL[0], int(cy - h / 2), PANEL[2], int(cy + h / 2))


def _paginate(items, basmala_first, has_trans=False):
    """يقسّم الآيات إلى صفحات بحجم خط مريح بدل تصغيره حتى الاختفاء."""
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    quran_font, _ = _fonts()
    font = ImageFont.truetype(quran_font, PAGE_SIZE)
    width = (PANEL[2] - PANEL[0]) - 2 * TEXT_PAD_X
    ar_h, _ = _areas(has_trans)
    max_lines = max(1, int(ar_h // int(PAGE_SIZE * 1.78)))
    pages, cur = [], []
    for it in items:
        trial = cur + [it]
        limit = max_lines - (1 if (basmala_first and not pages) else 0)
        if len(_lines(probe, trial, font, width)) <= limit:
            cur = trial
        else:
            if cur:
                pages.append(cur)
            cur = [it]
    if cur:
        pages.append(cur)
    return pages


def _advance(cur, nxt_ayah, count):
    s, cycle = cur["surah"], cur["cycle"]
    if nxt_ayah > count:
        s, nxt_ayah = s + 1, 1
        if s > 114:
            s, cycle = 1, cycle + 1
    return s, nxt_ayah, cycle


def _pick_background(rev, last=None):
    """فيديو عشوائي من المجموعة، ويتفادى الفيديو الذي استُعمل في النشرة السابقة إن وُجد غيره."""
    pool = []
    sub = {"Meccan": "makki", "Medinan": "madani"}.get(rev, "")
    if sub:
        pool = glob.glob(os.path.join(BG_DIR, sub, "*.mp4"))
    if not pool:
        pool = glob.glob(os.path.join(BG_DIR, "*.mp4"))
    if not pool:
        pool = glob.glob(os.path.join(BG_DIR, "**", "*.mp4"), recursive=True)
    pool = sorted(pool)
    if last and len(pool) > 1:
        rest = [f for f in pool if os.path.relpath(f, BG_DIR) != last]
        pool = rest or pool
    return random.choice(pool) if pool else None


# ---------------------------------------------------------------- البناء
def _ffmpeg_cut(src, s_, e_, dst):
    subprocess.run(["ffmpeg", "-y", "-ss", f"{s_:.3f}", "-to", f"{e_:.3f}", "-i", src,
                    "-c:a", "aac", "-b:a", "160k", dst], check=True, capture_output=True)


# ---------------------------------------------------------------- العنوان والوصف والوسوم
SURAH_NAMES = ["الفاتحة", "البقرة", "آل عمران", "النساء", "المائدة", "الأنعام", "الأعراف", "الأنفال", "التوبة", "يونس",
               "هود", "يوسف", "الرعد", "إبراهيم", "الحجر", "النحل", "الإسراء", "الكهف", "مريم", "طه", "الأنبياء", "الحج",
               "المؤمنون", "النور", "الفرقان", "الشعراء", "النمل", "القصص", "العنكبوت", "الروم", "لقمان", "السجدة",
               "الأحزاب", "سبأ", "فاطر", "يس", "الصافات", "ص", "الزمر", "غافر", "فصلت", "الشورى", "الزخرف", "الدخان",
               "الجاثية", "الأحقاف", "محمد", "الفتح", "الحجرات", "ق", "الذاريات", "الطور", "النجم", "القمر", "الرحمن",
               "الواقعة", "الحديد", "المجادلة", "الحشر", "الممتحنة", "الصف", "الجمعة", "المنافقون", "التغابن", "الطلاق",
               "التحريم", "الملك", "القلم", "الحاقة", "المعارج", "نوح", "الجن", "المزمل", "المدثر", "القيامة", "الإنسان",
               "المرسلات", "النبأ", "النازعات", "عبس", "التكوير", "الانفطار", "المطففين", "الانشقاق", "البروج", "الطارق",
               "الأعلى", "الغاشية", "الفجر", "البلد", "الشمس", "الليل", "الضحى", "الشرح", "التين", "العلق", "القدر",
               "البينة", "الزلزلة", "العاديات", "القارعة", "التكاثر", "العصر", "الهمزة", "الفيل", "قريش", "الماعون",
               "الكوثر", "الكافرون", "النصر", "المسد", "الإخلاص", "الفلق", "الناس"]
# آيات معروفة بأسمائها (تُذكر في العنوان لتحسين البحث)
FAMOUS = {(2, 255): "آية الكرسي", (2, 285): "خواتيم سورة البقرة", (2, 286): "خواتيم سورة البقرة",
          (59, 22): "خواتيم سورة الحشر", (59, 23): "خواتيم سورة الحشر", (59, 24): "خواتيم سورة الحشر",
          (24, 35): "آية النور"}
RECITER_TAGS = {"sudais": ("السديس", "Abdul Rahman Al-Sudais"), "husary": ("الحصري", "Mahmoud Khalil Al-Husary"),
                "minshawi": ("المنشاوي", "Muhammad Siddiq Al-Minshawi"), "alafasy": ("العفاسي", "Mishary Alafasy"),
                "shuraym": ("الشريم", "Saud Al-Shuraim"), "maher": ("ماهر_المعيقلي", "Maher Al-Muaiqly"),
                "ghamadi": ("الغامدي", "Saad Al-Ghamdi"), "baset": ("عبد_الباسط", "Abdul Basit Abdus Samad"),
                "rifai": ("هاني_الرفاعي", "Hani Ar-Rifai"), "hudhaify": ("الحذيفي", "Ali Al-Hudhaify"),
                "basfar": ("بصفر", "Abdullah Basfar"), "ajamy": ("العجمي", "Ahmed Al-Ajmi"),
                "shatri": ("الشاطري", "Abu Bakr Al-Shatri")}


def _cut(text, n):
    """قصّ عند آخر مسافة قبل الحد (لا يقطع كلمة ولا وسمًا في المنتصف)."""
    if len(text) <= n:
        return text
    t = text[:n - 1].rsplit(" ", 1)[0].rstrip(" |—-,،")
    return t + "…"


# ---------------------------------------------------------------- لغات العنوان والوصف (الآيات بالعربية دائمًا)
SURAH_LAT = ["Al-Fatihah", "Al-Baqarah", "Ali 'Imran", "An-Nisa'", "Al-Ma'idah", "Al-An'am", "Al-A'raf", "Al-Anfal", "At-Tawbah",
             "Yunus", "Hud", "Yusuf", "Ar-Ra'd", "Ibrahim", "Al-Hijr", "An-Nahl", "Al-Isra'", "Al-Kahf", "Maryam", "Ta-Ha",
             "Al-Anbiya'", "Al-Hajj", "Al-Mu'minun", "An-Nur", "Al-Furqan", "Ash-Shu'ara'", "An-Naml", "Al-Qasas", "Al-'Ankabut",
             "Ar-Rum", "Luqman", "As-Sajdah", "Al-Ahzab", "Saba'", "Fatir", "Ya-Sin", "As-Saffat", "Sad", "Az-Zumar", "Ghafir",
             "Fussilat", "Ash-Shura", "Az-Zukhruf", "Ad-Dukhan", "Al-Jathiyah", "Al-Ahqaf", "Muhammad", "Al-Fath", "Al-Hujurat",
             "Qaf", "Adh-Dhariyat", "At-Tur", "An-Najm", "Al-Qamar", "Ar-Rahman", "Al-Waqi'ah", "Al-Hadid", "Al-Mujadilah",
             "Al-Hashr", "Al-Mumtahanah", "As-Saff", "Al-Jumu'ah", "Al-Munafiqun", "At-Taghabun", "At-Talaq", "At-Tahrim",
             "Al-Mulk", "Al-Qalam", "Al-Haqqah", "Al-Ma'arij", "Nuh", "Al-Jinn", "Al-Muzzammil", "Al-Muddaththir", "Al-Qiyamah",
             "Al-Insan", "Al-Mursalat", "An-Naba'", "An-Nazi'at", "'Abasa", "At-Takwir", "Al-Infitar", "Al-Mutaffifin",
             "Al-Inshiqaq", "Al-Buruj", "At-Tariq", "Al-A'la", "Al-Ghashiyah", "Al-Fajr", "Al-Balad", "Ash-Shams", "Al-Layl",
             "Ad-Duha", "Ash-Sharh", "At-Tin", "Al-'Alaq", "Al-Qadr", "Al-Bayyinah", "Az-Zalzalah", "Al-'Adiyat", "Al-Qari'ah",
             "At-Takathur", "Al-'Asr", "Al-Humazah", "Al-Fil", "Quraysh", "Al-Ma'un", "Al-Kawthar", "Al-Kafirun", "An-Nasr",
             "Al-Masad", "Al-Ikhlas", "Al-Falaq", "An-Nas"]
# اسم لاتيني ووسم لاتيني لكل قارئ (للغات غير العربية)
RECITER_LAT = {"sudais": ("Abdul Rahman Al-Sudais", "Sudais"), "husary": ("Mahmoud Khalil Al-Husary", "Husary"),
               "minshawi": ("Muhammad Siddiq Al-Minshawi", "Minshawi"), "alafasy": ("Mishary Alafasy", "Alafasy"),
               "shuraym": ("Saud Al-Shuraim", "Shuraim"), "maher": ("Maher Al-Muaiqly", "MaherAlMuaiqly"),
               "ghamadi": ("Saad Al-Ghamdi", "SaadAlGhamdi"), "baset": ("Abdul Basit Abdus Samad", "AbdulBasit"),
               "rifai": ("Hani Ar-Rifai", "HaniRifai"), "hudhaify": ("Ali Al-Hudhaify", "Hudhaify"),
               "basfar": ("Abdullah Basfar", "Basfar"), "ajamy": ("Ahmed Al-Ajmi", "AhmedAlAjmi"),
               "shatri": ("Abu Bakr Al-Shatri", "AlShatri")}
FAMOUS_LAT = {"آية الكرسي": "Ayat al-Kursi", "خواتيم سورة البقرة": "Khawatim Surat al-Baqarah",
              "خواتيم سورة الحشر": "Khawatim Surat al-Hashr", "آية النور": "Ayat an-Nur"}
# العناوين: {S} السورة، {W} نطاق الآيات، {SH} الشيخ، {REC} «تلاوة ...»، {e1}/{e2} رموز تعبيرية
LANG = {
    "en": dict(surah="Surah {lat} ({ar})", v_range="Verses {a}–{b}", v_one="Verse {a}", full="Complete", part="Part {p} of {n}",
               rec="Recitation by {sh}", sh="Sheikh {name}", meccan="Meccan", medinan="Medinan", info="{kind} Surah • {n} verses",
               text_hdr="Verses (Arabic text):", nxt="Next, God willing: {nx}", cont="Continuation of verse {a} (part {p} of {n})",
               prog="Episode {ep} — Khatm {cy} — {pct}% of the Quran completed", cta="Subscribe for the next part every day.",
               cta_ch="Subscribe to {ch} for the next part every day.", dec=".",
               seo="{S} {W}. {REC} — a calm, heartfelt Quran recitation in high quality",
               titles=["{S} | {W} | {REC} {e1}", "Beautiful Quran Recitation — {S} ({W}) — {SH}", "{SH} | {S} ({W}) | Peaceful Quran {e2}"],
               tags=["#Quran", "#QuranRecitation", "#IslamicReminder"], ytags=["Quran recitation", "beautiful Quran recitation", "relaxing Quran"]),
    "fr": dict(surah="Sourate {lat} ({ar})", v_range="Versets {a}–{b}", v_one="Verset {a}", full="complète", part="Partie {p} sur {n}",
               rec="Récitation du {sh}", sh="Cheikh {name}", meccan="mecquoise", medinan="médinoise", info="Sourate {kind} • {n} versets",
               text_hdr="Versets (texte arabe) :", nxt="Prochain, si Dieu le veut : {nx}", cont="Suite du verset {a} (partie {p} sur {n})",
               prog="Épisode {ep} — Khatm {cy} — {pct} % du Coran accompli", cta="Abonnez-vous pour la suite, chaque jour.",
               cta_ch="Abonnez-vous à {ch} pour la suite, chaque jour.", dec=",",
               seo="{S} {W}. {REC} — une belle récitation du Coran, apaisante, en haute qualité",
               titles=["{S} | {W} | {REC} {e1}", "Belle récitation du Coran — {S} ({W}) — {SH}", "{SH} | {S} ({W}) | Coran apaisant {e2}"],
               tags=["#Coran", "#RécitationDuCoran", "#RappelIslamique"], ytags=["récitation du Coran", "Coran apaisant", "Coran"]),
    "es": dict(surah="Sura {lat} ({ar})", v_range="Aleyas {a}–{b}", v_one="Aleya {a}", full="completa", part="Parte {p} de {n}",
               rec="Recitación de {sh}", sh="Sheij {name}", meccan="mequinense", medinan="medinense", info="Sura {kind} • {n} aleyas",
               text_hdr="Aleyas (texto árabe):", nxt="A continuación, si Dios quiere: {nx}", cont="Continuación de la aleya {a} (parte {p} de {n})",
               prog="Episodio {ep} — Jatma {cy} — {pct} % del Corán completado", cta="Suscríbete para recibir la siguiente parte cada día.",
               cta_ch="Suscríbete a {ch} para recibir la siguiente parte cada día.", dec=",",
               seo="{S} {W}. {REC} — una recitación del Corán serena y emotiva, en alta calidad",
               titles=["{S} | {W} | {REC} {e1}", "Hermosa recitación del Corán — {S} ({W}) — {SH}", "{SH} | {S} ({W}) | Corán relajante {e2}"],
               tags=["#Corán", "#RecitaciónDelCorán", "#RecordatorioIslámico"], ytags=["recitación del Corán", "Corán relajante", "Corán"]),
    "tr": dict(surah="{lat} Suresi ({ar})", v_range="{a}–{b}. âyetler", v_one="{a}. âyet", full="tamamı", part="{p}. bölüm / {n}",
               rec="{sh} tilaveti", sh="Şeyh {name}", meccan="Mekki", medinan="Medeni", info="{kind} sure • {n} âyet",
               text_hdr="Âyetler (Arapça metin):", nxt="Sıradaki, inşallah: {nx}", cont="{a}. âyetin devamı ({p}. bölüm / {n})",
               prog="Bölüm {ep} — Hatim {cy} — Kur'an'ın %{pct}'i tamamlandı", cta="Sıradaki bölüm için abone olun.",
               cta_ch="{ch} kanalına abone olun, sıradaki bölüm her gün sizinle.", dec=",",
               seo="{S} {W}. {REC} — huzur veren, etkileyici bir Kur'an tilaveti, yüksek kalitede",
               titles=["{S} | {W} | {REC} {e1}", "Huzur veren Kur'an tilaveti — {S} ({W}) — {SH}", "{SH} | {S} ({W}) | Dinlendirici Kur'an {e2}"],
               tags=["#KuranıKerim", "#KuranTilaveti", "#Hatim"], ytags=["Kuran tilaveti", "Kuran dinle", "huzur veren Kuran"]),
    "id": dict(surah="Surah {lat} ({ar})", v_range="Ayat {a}–{b}", v_one="Ayat {a}", full="lengkap", part="Bagian {p} dari {n}",
               rec="Murottal {sh}", sh="Syekh {name}", meccan="Makkiyah", medinan="Madaniyah", info="Surah {kind} • {n} ayat",
               text_hdr="Teks ayat (Arab):", nxt="Selanjutnya, insya Allah: {nx}", cont="Lanjutan ayat {a} (bagian {p} dari {n})",
               prog="Episode {ep} — Khatam {cy} — {pct}% Al-Qur'an telah selesai", cta="Subscribe untuk bagian berikutnya setiap hari.",
               cta_ch="Subscribe {ch} untuk bagian berikutnya setiap hari.", dec=",",
               seo="{S} {W}. {REC} — murottal Al-Qur'an yang menenangkan hati, kualitas tinggi",
               titles=["{S} | {W} | {REC} {e1}", "Murottal Al-Qur'an Merdu — {S} ({W}) — {SH}", "{SH} | {S} ({W}) | Al-Qur'an Penenang Hati {e2}"],
               tags=["#AlQuran", "#MurottalQuran", "#NasihatIslam"], ytags=["murottal Al-Quran", "Al-Quran merdu", "tilawah Al-Quran"]),
    "ur": dict(surah="سورۃ {ars} ({lat})", v_range="آیات {a}–{b}", v_one="آیت {a}", full="مکمل", part="حصہ {p} از {n}",
               rec="تلاوت: {sh}", sh="شیخ {name}", meccan="مکی", medinan="مدنی", info="{kind} سورت • {n} آیات",
               text_hdr="آیات (عربی متن):", nxt="اگلی تلاوت، ان شاء اللہ: {nx}", cont="آیت {a} کا اگلا حصہ ({p} از {n})",
               prog="قسط {ep} — ختم {cy} — قرآن کا {pct}٪ مکمل", cta="اگلا حصہ روزانہ سننے کے لیے سبسکرائب کریں۔",
               cta_ch="{ch} کو سبسکرائب کریں تاکہ اگلا حصہ روزانہ ملے۔", dec=".",
               seo="{S} {W}۔ {REC} — پُرسکون اور دل کو چھو لینے والی تلاوتِ قرآن، اعلیٰ معیار میں",
               titles=["{S} | {W} | {REC} {e1}", "دل کو سکون دینے والی تلاوتِ قرآن — {S} ({W}) — {SH}", "{SH} | {S} ({W}) | سکونِ قرآن {e2}"],
               tags=["#تلاوت_قرآن", "#قرآن_پاک", "#Quran"], ytags=["تلاوت قرآن", "قرآن پاک", "خوبصورت تلاوت"]),
    "de": dict(surah="Sure {lat} ({ar})", v_range="Verse {a}–{b}", v_one="Vers {a}", full="vollständig", part="Teil {p} von {n}",
               rec="Rezitation von {sh}", sh="Scheich {name}", meccan="mekkanische", medinan="medinensische", info="{kind} Sure • {n} Verse",
               text_hdr="Verse (arabischer Text):", nxt="Als Nächstes, so Gott will: {nx}", cont="Fortsetzung von Vers {a} (Teil {p} von {n})",
               prog="Folge {ep} — Khatm {cy} — {pct} % des Korans abgeschlossen", cta="Abonniere für den nächsten Teil – jeden Tag.",
               cta_ch="Abonniere {ch} für den nächsten Teil – jeden Tag.", dec=",",
               seo="{S} {W}. {REC} — eine ruhige, berührende Koranrezitation in hoher Qualität",
               titles=["{S} | {W} | {REC} {e1}", "Schöne Koranrezitation — {S} ({W}) — {SH}", "{SH} | {S} ({W}) | Beruhigender Koran {e2}"],
               tags=["#Koran", "#Koranrezitation", "#IslamischeErinnerung"], ytags=["Koranrezitation", "Koran hören", "schöner Koran"]),
    "ru": dict(surah="Сура {lat} ({ar})", v_range="Аяты {a}–{b}", v_one="Аят {a}", full="полностью", part="Часть {p} из {n}",
               rec="Чтение: {sh}", sh="шейх {name}", meccan="Мекканская", medinan="Мединская", info="{kind} сура • {n} аятов",
               text_hdr="Аяты (арабский текст):", nxt="Далее, иншаллах: {nx}", cont="Продолжение аята {a} (часть {p} из {n})",
               prog="Выпуск {ep} — Хатм {cy} — прочитано {pct}% Корана", cta="Подписывайтесь, чтобы слушать продолжение каждый день.",
               cta_ch="Подписывайтесь на {ch} — продолжение каждый день.", dec=",",
               seo="{S} {W}. {REC} — спокойное и проникновенное чтение Корана в высоком качестве",
               titles=["{S} | {W} | {REC} {e1}", "Красивое чтение Корана — {S} ({W}) — {SH}", "{SH} | {S} ({W}) | Успокаивающий Коран {e2}"],
               tags=["#Коран", "#ЧтениеКорана", "#Ислам"], ytags=["чтение Корана", "красивое чтение Корана", "Коран слушать"]),
}
LANG_DEFAULT_ORDER = "ar,en,fr,es,tr,id,ur,de,ru"


def _pick_lang(done):
    """لغة العنوان والوصف لهذا الفيديو: تتناوب بحسب رقم الحلقة (META_LANGS لتحديد القائمة، مثل ar أو ar,en)."""
    raw = os.environ.get("META_LANGS", "").strip() or LANG_DEFAULT_ORDER
    langs = [c.strip() for c in raw.split(",") if c.strip() == "ar" or c.strip() in LANG] or ["ar"]
    return langs[(max(done, 1) - 1) % len(langs)]


def _metadata_i18n(lang, sn, splain, rev, count, first, last, long_part, part, nparts, items, rkey, rname, done, cycle,
                   nxt_surah, nxt_ayah):
    P = LANG[lang]
    em = (lambda e: e) if os.environ.get("TITLE_EMOJI", "on").strip().lower() != "off" else (lambda e: "")
    channel = os.environ.get("CHANNEL_NAME", "").strip()
    lat_name, lat_tag = RECITER_LAT.get(rkey, ("", ""))
    name = rname if (lang == "ur" or not lat_name) else lat_name          # الأردية بالعربية؛ غيرها بالحروف اللاتينية
    sheikh = P["sh"].format(name=name) if rkey in RECITERS else name
    lat = SURAH_LAT[sn - 1] if 1 <= sn <= 114 else splain
    S = P["surah"].format(lat=lat, ar=f"سورة {splain}", ars=splain)       # اسم السورة بالعربية يظهر دائمًا
    full = (not long_part) and first == 1 and last == count
    if long_part:
        W = f"{P['v_one'].format(a=first)} — {P['part'].format(p=part + 1, n=nparts)}"
    elif full:
        W = P["full"]
    elif first == last:
        W = P["v_one"].format(a=first)
    else:
        W = P["v_range"].format(a=first, b=last)
    REC = P["rec"].format(sh=sheikh)
    famous = next((FAMOUS[(sn, a)] for a in range(first, last + 1) if (sn, a) in FAMOUS), "")

    fields = dict(S=S, W=W, SH=sheikh, REC=REC, e1=em("🎧"), e2=em("🤍"))
    variants = [t.format(**fields).replace("  ", " ").strip() for t in P["titles"]]
    title = variants[((max(done, 1) - 1) // len(_lang_list())) % len(variants)]
    if famous:
        fl = FAMOUS_LAT.get(famous, "")
        title = f"{(fl + ' (' + famous + ')') if fl else famous} | {title}"
    title = _cut(title, 98)

    words = (items[0][1] if items else "").split()
    snippet = " ".join(words[:11]) + (" …" if len(words) > 11 else "")
    hook = f"﴿ {snippet} ﴾" if snippet else ""                            # مقتطف الآية بالعربية دائمًا
    plain = _body(items)                                                   # نص الآيات بالعربية دائمًا
    if len(plain) > 3000:
        plain = plain[:3000].rsplit("﴾", 1)[0] + "﴾ …"

    kind = {"Meccan": P["meccan"], "Medinan": P["medinan"]}.get(rev, "")
    info = P["info"].format(kind=kind, n=count) if kind else ""
    g = _global_ayah(nxt_surah, nxt_ayah)
    pct = ""
    if g:
        pct = f"{(g - 1) * 100 / 6236:.1f}".replace(".", P["dec"])
    nxt = ""
    if 1 <= nxt_surah <= 114:
        nx = f"{SURAH_LAT[nxt_surah - 1]} ({SURAH_NAMES[nxt_surah - 1]}) — {P['v_one'].format(a=nxt_ayah)}"
        if long_part and part + 1 < nparts:
            nx = P["cont"].format(a=first, p=part + 2, n=nparts)
        nxt = P["nxt"].format(nx=nx)

    su = splain.replace(" ", "_")
    rtag_lat = f"#{lat_tag}" if lat_tag else "#" + rname.replace(" ", "_")
    tags_h = P["tags"][:3] + ["#القرآن_الكريم", f"#سورة_{su}", rtag_lat, "#Quran", "#shorts"]
    if famous:
        tags_h.insert(3, "#" + famous.replace(" ", "_"))
    tags_h = list(dict.fromkeys(tags_h))[:12]
    cap_h = [h for h in tags_h if h != "#shorts"][:8] + ["#reels"]

    lines = [P["seo"].format(**fields), hook, "",
             f"{em('📖 ')}{S} — {W}", f"{em('🎙️ ')}{REC}"]
    if info:
        lines.append(f"{em('🕌 ')}{info}")
    lines += ["", P["text_hdr"], plain, ""]
    if nxt:
        lines.append(f"{em('⏭️ ')}{nxt}")
    prog = P["prog"].format(ep=done, cy=cycle, pct=pct or "—")
    cta = P["cta_ch"].format(ch=channel) if channel else P["cta"]
    lines += [f"{em('📈 ')}{prog}", f"{em('🔔 ')}{cta}", "", " ".join(tags_h)]
    desc = "\n".join(l for i, l in enumerate(lines) if l or (i and lines[i - 1]))[:4900]

    cap_lines = [hook, f"{em('📖 ')}{S} | {W}", f"{em('🎙️ ')}{REC}", f"{em('🔔 ')}{cta}", "", " ".join(cap_h)]
    caption = "\n".join(l for i, l in enumerate(cap_lines) if l or (i and cap_lines[i - 1]))

    tags = ["قرآن", "القرآن الكريم", "تلاوة", "quran", "quran recitation", "shorts", f"سورة {splain}", splain, lat]
    tags += P["ytags"] + [name, lat_name, f"{lat_name} quran" if lat_name else ""]
    if famous:
        tags += [famous, FAMOUS_LAT.get(famous, "")]
    out, total = [], 0
    for t in dict.fromkeys(x for x in tags if x):
        if total + len(t) + 3 > 470:
            break
        out.append(t)
        total += len(t) + 3
    return title, desc, caption, out


def _lang_list():
    raw = os.environ.get("META_LANGS", "").strip() or LANG_DEFAULT_ORDER
    return [c.strip() for c in raw.split(",") if c.strip() == "ar" or c.strip() in LANG] or ["ar"]



def _metadata(sn, splain, rev, count, first, last, long_part, part, nparts, items, rkey, rname, done, cycle,
              nxt_surah, nxt_ayah, lang=None):
    lang = lang or _pick_lang(done)
    os.environ["LAST_META_LANG"] = lang                  # يقرؤها publish.py لضبط لغة الفيديو على يوتيوب
    if lang != "ar":
        return _metadata_i18n(lang, sn, splain, rev, count, first, last, long_part, part, nparts, items, rkey, rname,
                              done, cycle, nxt_surah, nxt_ayah)
    emoji = os.environ.get("TITLE_EMOJI", "on").strip().lower() != "off"
    em = (lambda e: e) if emoji else (lambda e: "")
    channel = os.environ.get("CHANNEL_NAME", "").strip()
    sheikh = f"الشيخ {rname}" if rkey in RECITERS else rname
    rtag, rlatin = RECITER_TAGS.get(rkey, (rname.replace(" ", "_"), ""))

    full = (not long_part) and first == 1 and last == count
    if long_part:
        where = f"الآية {_ar(first)} — الجزء {_ar(part + 1)} من {_ar(nparts)}"
    elif full:
        where = "كاملة"
    elif first == last:
        where = f"الآية {_ar(first)}"
    else:
        where = f"الآيات {_ar(first)}–{_ar(last)}"
    famous = next((FAMOUS[(sn, a)] for a in range(first, last + 1) if (sn, a) in FAMOUS), "")

    # ---- العنوان: قوالب تتناوب بحسب رقم الحلقة كي لا تتشابه العناوين
    subj = f"سورة {splain} {where}" if full else f"سورة {splain} ({where})"
    variants = [
        f"{famous} | {subj} | {sheikh}" if famous else f"{subj} | تلاوة {sheikh} {em('🎧')}",
        f"تلاوة خاشعة من سورة {splain} ({where}) — {sheikh}" if not full else f"سورة {splain} كاملة | تلاوة خاشعة — {sheikh}",
        f"{sheikh} | {subj} | راحة وسكينة {em('🤍')}",
        f"قرآن كريم | {subj} بصوت {sheikh}",
    ]
    title = _cut(variants[((max(done, 1) - 1) // len(_lang_list())) % len(variants)].replace("  ", " ").strip(), 98)

    # ---- مقتطف الافتتاح من الآية الأولى
    words = (items[0][1] if items else "").split()
    snippet = " ".join(words[:11]) + (" …" if len(words) > 11 else "")
    hook = f"﴿ {snippet} ﴾" if snippet else ""

    # ---- نص الآيات بلا قطع في منتصف آية
    plain = _body(items)
    if len(plain) > 3000:
        plain = plain[:3000].rsplit("﴾", 1)[0] + "﴾ …"

    kind = {"Meccan": "مكية", "Medinan": "مدنية"}.get(rev, "")
    info = f"{('سورة ' + kind) if kind else 'سورة'} • {_ar(count)} آية"
    g = _global_ayah(nxt_surah, nxt_ayah)
    pct = ""
    if g:
        v = (g - 1) * 100 / 6236
        pct = _ar(f"{v:.1f}".replace(".", "٫"))
    nxt = ""
    if 1 <= nxt_surah <= 114:
        nxt = f"{SURAH_NAMES[nxt_surah - 1]} — الآية {_ar(nxt_ayah)}"
        if long_part and part + 1 < nparts:
            nxt = f"تتمة الآية {_ar(first)} (الجزء {_ar(part + 2)} من {_ar(nparts)})"

    # ---- الوسوم
    su = splain.replace(" ", "_")
    tags_h = ["#القرآن_الكريم", f"#سورة_{su}", f"#{rtag}", "#تلاوة", "#قرآن", "#shorts", "#تلاوة_خاشعة", "#راحة_نفسية", "#quran"]
    if famous:
        tags_h.insert(2, "#" + famous.replace(" ", "_"))
    tags_h = list(dict.fromkeys(tags_h))[:12]
    cap_h = [h for h in tags_h if h != "#shorts"][:8] + ["#reels"]

    seo = f"سورة {splain} {where} بصوت {sheikh} — تلاوة خاشعة هادئة بجودة عالية"
    lines = [seo, hook, "",
             f"{em('📖 ')}سورة {splain} — {where}",
             f"{em('🎙️ ')}تلاوة {sheikh}",
             f"{em('🕌 ')}{info}", "",
             "نص الآيات:", plain, ""]
    if nxt:
        lines.append(f"{em('⏭️ ')}التالي إن شاء الله: {nxt}")
    prog = f"{em('📈 ')}الحلقة {_ar(done)} — الختمة {_ar(cycle)}" + (f" — أُنجز {pct}٪ من المصحف" if pct else "")
    lines += [prog,
              f"{em('🔔 ')}" + (f"اشترك في {channel}" if channel else "اشترك في القناة") + " ليصلك الجزء التالي يوميًا.", "",
              " ".join(tags_h)]
    desc = "\n".join(l for i, l in enumerate(lines) if l or (i and lines[i - 1]))[:4900]

    cap_lines = [hook, f"{em('📖 ')}سورة {splain} | {where}", f"{em('🎙️ ')}{sheikh}",
                 f"{em('🔔 ')}تابعنا ليصلك الجزء التالي", "", " ".join(cap_h)]
    caption = "\n".join(l for i, l in enumerate(cap_lines) if l or (i and cap_lines[i - 1]))

    tags = ["قرآن", "القرآن الكريم", "تلاوة", "تلاوة قرآن", "quran", "quran recitation", "shorts",
            f"سورة {splain}", splain, rname, sheikh]
    if rlatin:
        tags += [rlatin, f"{rlatin} quran"]
    if famous:
        tags.append(famous)
    out, total = [], 0
    for t in dict.fromkeys(tags):
        if total + len(t) + 3 > 470:
            break
        out.append(t)
        total += len(t) + 3
    return title, desc, caption, out


def build(st, slot, posts_dir):
    from quran.post import Post
    up = slot.upper()
    custom = os.environ.get(f"{up}_RECITER_FOLDER", "").strip()
    rkey = os.environ.get(f"{up}_RECITER", "").strip().lower() or DEFAULT_RECITER.get(slot, "sudais")
    # السديس له مؤشر واحد مشترك (qseq) بين كل الفترات فتتابع فيديوهاته بلا تكرار؛ لكل قارئ آخر مؤشر لفترته
    key = "qseq" if (slot == "evening" or (rkey == "sudais" and not custom)) else f"qseq_{slot}"
    cur = st.setdefault(key, {"surah": 1, "ayah": 1, "cycle": 1, "done": 0,
                              "skipped": 0, "skipped_list": []})
    if custom:
        folder, rname, rkey = custom, os.environ.get(f"{up}_RECITER_NAME", "").strip() or custom, ""
    else:
        if rkey not in RECITERS:
            raise ValueError(f"قارئ غير معروف: {rkey} (المتاح: {', '.join(RECITERS)})")
        folder, rname = RECITERS[rkey]
    print(f"📖 {slot}: القارئ {rname} — المؤشر {cur['surah']}:{cur['ayah']}"
          f"{' (جزء ' + str(cur.get('part', 0) + 1) + ')' if cur.get('part') else ''}"
          f" — الخطوط: آيات={os.path.basename(_fonts()[0])}، عناوين={os.path.basename(_fonts()[1])}")

    os.makedirs(posts_dir, exist_ok=True)
    tmp = os.path.join(posts_dir, f"_tmp_{slot}")
    os.makedirs(tmp, exist_ok=True)

    sn = cur["surah"]
    sname, texts, rev = _surah(sn)
    splain = _plain_surah(sname)
    count = len(texts)
    group, total, a, long_part = [], 0.0, cur["ayah"], None

    while a <= count:
        mp3 = _download(folder, sn, a, tmp, _mirror_url(rkey, sn, a))
        dur = _dur(mp3)
        if total + dur + PAD_PER_AYAH > MAX_AUDIO:
            if not group:                      # آية وحدها أطول من الحد
                if LONG_AYAH == "split":
                    long_part = (a, mp3, dur)
                else:                          # لا نقطع الآية: تُتخطّى وتُسجَّل، ويبدأ الفيديو من الآية التي بعدها
                    cur["skipped"] += 1
                    cur["skipped_list"].append(f"{sn}:{a}")
                    print(f"⏭️  تخطّي {sn}:{a} ({dur:.1f}ث أطول من {MAX_AUDIO:.0f}ث) — لا تُقطع الآية")
                    cur.pop("part", None)
                    cur["surah"], cur["ayah"], cur["cycle"] = _advance(cur, a + 1, count)
                    return build(st, slot, posts_dir)
            break                              # الآية التالية لا تتسع: تنتقل كاملةً إلى الفيديو الموالي
        group.append((a, mp3, dur))
        total += dur + PAD_PER_AYAH
        a += 1

    part = nparts = None
    if long_part:
        a0, mp3, dur = long_part
        bounds = _split_points(mp3, dur)
        nparts = len(bounds)
        part = min(cur.get("part", 0), nparts - 1)
        s_, e_ = bounds[part]
        cut = os.path.join(tmp, f"{sn:03d}{a0:03d}_p{part}.m4a")
        _ffmpeg_cut(mp3, s_, e_, cut)
        words = _clean_ayah(texts[a0 - 1], sn, a0).split(" ")
        i0 = 0 if part == 0 else round(len(words) * s_ / dur)
        i1 = len(words) if part == nparts - 1 else round(len(words) * e_ / dur)
        group = [(a0, cut, e_ - s_)]
        items = [(a0, " ".join(words[i0:i1]), part == nparts - 1)]
        print(f"✂️  آية طويلة {sn}:{a0} ({dur:.0f}ث) — الجزء {part + 1}/{nparts}")
    else:
        items = [(no, _clean_ayah(texts[no - 1], sn, no), True) for no, _, _ in group]

    first, last = group[0][0], group[-1][0]

    # صوت واحد بمستوى موحّد
    lst = os.path.join(tmp, "list.txt")
    with open(lst, "w") as f:
        for _, p, _ in group:
            f.write(f"file '{os.path.abspath(p)}'\n")
    audio = os.path.join(tmp, "audio.m4a")
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", lst,
                    "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "44100",
                    "-c:a", "aac", "-b:a", "160k", audio], check=True, capture_output=True)
    adur = _dur(audio)

    # الطبقة الثابتة + صفحات النص
    global LAST_BG
    bg = _pick_background(rev, st.get("bg_last"))
    LAST_BG = bg
    if long_part:
        rng = f"الآية {_ar(first)} — الجزء {_ar(part + 1)} من {_ar(nparts)}"
    elif first == last:
        rng = f"الآية {_ar(first)}"
    else:
        rng = f"الآيات {_ar(first)} – {_ar(last)}"

    tr = None if long_part else _translation(sn)
    if tr and not _latin_font():
        print("⚠️  لا يوجد خط لاتيني للترجمة — تُتجاهل (ثبّت fonts-dejavu-core أو حدّد TRANS_FONT)")
        tr = None
    starts, t = {}, 0.0
    for no, _, dur in group:
        starts[no] = t
        t += dur
    basmala_first = (first == 1 and sn not in (1, 9) and not (long_part and part > 0))
    pages = _paginate(items, basmala_first, bool(tr))
    panel_rect = _fit_panel(pages, basmala_first, bool(tr)) if bg else PANEL      # الخلفية الخضراء الثابتة: لوحة كاملة كلاسيكية
    if panel_rect != PANEL:
        print(f"🪟 لوحة متكيّفة مع الكتابة: ارتفاع {panel_rect[3] - panel_rect[1]} من {PANEL[3] - PANEL[1]}")
    kind = {"Meccan": "مكية", "Medinan": "مدنية"}.get(rev, "")
    meta_line = f"سورة {kind} • {_ar(count)} آية" if kind else ""
    tint_png, pat_png, deco_png = _render_layers(splain, rname, rng, opaque=(bg is None), tmp=tmp, panel=panel_rect, meta=meta_line)
    segs, hl = [], []
    highlight = os.environ.get("HIGHLIGHT", "").strip().lower() == "words"
    hl_off = float(os.environ.get("HIGHLIGHT_OFFSET", "0") or 0)
    durs = {no: dur for no, _, dur in group}
    for i, pg in enumerate(pages):
        p = os.path.join(tmp, f"page{i}.png")
        ptrans = None
        if tr:
            nums = [n for n, _, _ in pg]
            ptrans = tr.get(nums[0], "") if len(nums) == 1 else " ".join(f"({n}) {tr.get(n, '')}" for n in nums)
        nums = [n for n, _, _ in pg]
        s_ = 0.0 if i == 0 else starts[pg[0][0]]
        e_pg = adur + 1 if i + 1 >= len(pages) else starts[pages[i + 1][0][0]]
        if FOCUS_ON and len(nums) > 1:                  # نسخة من الصفحة لكل آية: الجارية بالعاجي والباقيات مخفّتة
            for j, n in enumerate(nums):
                pj = os.path.join(tmp, f"page{i}_{j}.png")
                _render_page(pg, basmala_first and i == 0, pj, ptrans, active=n)
                sj = s_ if j == 0 else starts[n]
                ej = e_pg if j == len(nums) - 1 else starts[nums[j + 1]]
                segs.append([pj, sj, ej, j == 0, j == len(nums) - 1])
        else:
            _render_page(pg, basmala_first and i == 0, p, ptrans)
            segs.append([p, s_, e_pg, True, True])
        hl.append(_highlight_chain(_word_times(_word_boxes(pg, basmala_first and i == 0, bool(ptrans)),
                                               starts, durs, hl_off),
                                    t_min=(ENTRANCE if bg else 0.0)) if highlight else "")

    # فيديو الخلفية العشوائي (أو خلفية خضراء ثابتة كما في فيديو السديس)
    if bg:
        bdur = _dur(bg)
        need = adur + 0.5
        # نقطة بداية عشوائية موحّدة على كامل مدة الفيديو (يتسع المقطع بالكامل قبل نهايته؛ والقصير يُكرَّر تلقائيًا)
        bname = os.path.relpath(bg, BG_DIR)
        recent = st.get("bg_recent", [])
        start = 0.0
        if bdur > need + 1:
            hi = bdur - need
            for _ in range(25):                 # عشوائي على كامل المدة، مع تفادي ما استُعمل حديثًا من الفيديو نفسه
                c = random.uniform(0, hi)
                start = c
                if all(not (n == bname and abs(c - s0) < need + 20) for n, s0 in recent):
                    break
        st["bg_last"] = bname
        st["bg_recent"] = (recent + [[bname, round(start, 1)]])[-40:]
        print(f"🎞️  الخلفية: {os.path.relpath(bg, BASE)} (مدته {bdur / 60:.1f} د) من الثانية {start:.0f}")
        bg_in = ["-ss", f"{start:.2f}", "-stream_loop", "-1", "-i", bg]
    else:
        print(f"⚠️  لا توجد فيديوهات خلفية في {BG_DIR} — خلفية خضراء ثابتة (لا شفافية). تأكد من إصدار backgrounds وخطوة التنزيل.")
        bg_in = ["-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:r={FPS}"]

    out = os.path.join(posts_dir, f"seq_{slot}_{sn}_{first}_{os.urandom(3).hex()}.mp4")
    # الطبقات الثابتة: إطار واحد يُخزَّن ويُكرَّر في الذاكرة (أسرع كثيرًا من -loop 1 الذي يفكّ PNG في كل إطار)
    layer = f"format=yuva420p,loop=loop=-1:size=1:start=0,setpts=N/({FPS}*TB)"
    vmode = bg is not None                           # وضع فيديو الخلفية: الفيديو يمرّ كما هو خارج مناطق الكتابة
    if vmode:                                        # لا صبغة ولا نقش: لا تُضاف طبقاتهما أصلًا (لا مجال لأي تأثير على الفيديو)
        extra = ["-i", deco_png]
        deco_i, page0 = 2, 3
    else:
        extra = ["-i", tint_png, "-i", pat_png, "-i", deco_png]
        tint_i, pat_i, deco_i, page0 = 2, 3, 4, 5
    cmd = ["ffmpeg", "-y", *bg_in, "-i", audio, *extra]
    for p, *_rest in segs:
        cmd += ["-i", p]
    # زجاج ضبابي أسود خلف لوحة النص فقط (القناع = مستطيل اللوحة)؛ ما عداها لا يُمسّ
    glass = vmode and BACKDROP == "glass" and os.environ.get("GLASS", "on").strip().lower() != "off"
    if glass:
        mi = page0 + len(segs)
        cmd += ["-i", _panel_mask(tmp, panel_rect)]
        v0 = (f"[vg];[vg]split=2[va][vb];"
              f"[vb]scale={W // 4}:{H // 4}:flags=bilinear,gblur=sigma={GLASS_BLUR}:steps=2,"
              f"scale={W}:{H}:flags=bicubic,eq=brightness=-{GLASS_DARK}:saturation=0.85[vbb];"
              f"[{mi}:v]format=gray,loop=loop=-1:size=1:start=0,setpts=N/({FPS}*TB)[mk];"
              f"[vbb][mk]alphamerge,fade=t=in:st=0:d={ENTRANCE}:alpha=1[vbm];[va][vbm]overlay=0:0:format=yuv420[v0];")
    else:
        v0 = "[v0];"
    # تحجيم عالي الجودة (lanczos) بلا أي معالجة لونية أو تعتيم على الفيديو في وضع الفيديو
    vpre = f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},fps={FPS}"
    vpre += ",format=yuv420p" if vmode else ",eq=brightness=-0.08:saturation=1.05,format=yuv420p"
    fc = vpre + v0
    if vmode:
        fc += (f"[{deco_i}:v]{layer},fade=t=in:st=0:d={ENTRANCE}:alpha=1[L{deco_i}];"
               f"[v0][L{deco_i}]overlay=0:0:format=yuv420[b0];")
    else:
        fc += (f"[{tint_i}:v]{layer}[L{tint_i}];[{pat_i}:v]{layer}[L{pat_i}];[{deco_i}:v]{layer}[L{deco_i}];"
               f"[v0][L{tint_i}]overlay=0:0:format=yuv420[t0];"
               f"[t0][L{pat_i}]overlay=x='-80+40*sin(t*0.4)':y='-80+40*cos(t*0.3)':format=yuv420[p0];"
               f"[p0][L{deco_i}]overlay=0:0:format=yuv420[b0];")
    src = "b0"
    hl_all = ",".join(h for h in hl if h)
    if hl_all:                                      # إبراز الكلمة يُرسم تحت النص
        fc += f"[b0]{hl_all}[hb];"
        src = "hb"
    parts = []
    for i, (_, s_, e_, f_in, f_out) in enumerate(segs):   # مقاطع النص متصلة زمنيًا: نضمّها في مسار واحد ثم نركّبها مرة واحدة
        seg = e_ - s_
        fin = min(ENTRANCE, seg) if (vmode and i == 0) else FADE        # النص الأول يظهر مع اللوحة لا قبلها
        eff = (f"fade=t=in:st=0:d={fin:.2f}:alpha=1," if f_in else "") + \
              (f"fade=t=out:st={max(seg - FADE, 0):.2f}:d={FADE}:alpha=1," if f_out else "")
        fc += f"[{page0 + i}:v]{layer},trim=duration={seg:.3f},{eff}setpts=PTS-STARTPTS[o{i}];"
        parts.append(f"[o{i}]")
    fc += "".join(parts) + f"concat=n={len(segs)}:v=1:a=0[txt];"
    fc += f"[{src}][txt]overlay=0:0:format=yuv420[b{len(segs)}];"
    if vmode:                                        # بلا تلاشٍ أسود: الفيديو يظهر كما هو من أول إطار
        fc += f"[b{len(segs)}]format=yuv420p[vout];"
    else:
        fc += f"[b{len(segs)}]fade=t=in:st=0:d=0.5,fade=t=out:st={max(adur - 0.6, 0):.2f}:d=0.6,format=yuv420p[vout];"
    fc += f"[1:a]afade=t=in:d=0.25,afade=t=out:st={max(adur - 0.6, 0):.2f}:d=0.6[aout]"
    preset, crf = ("medium", "16") if vmode else ("veryfast", "20")     # جودة أعلى لفيديو الخلفية
    cmd += ["-filter_complex", fc, "-map", "[vout]", "-map", "[aout]", "-t", f"{adur:.2f}",
            "-c:v", "libx264", "-preset", preset, "-crf", crf, "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg فشل: " + r.stderr[-600:])

    try:                                            # صورة مصغّرة: إطار من الفيديو نفسه (يُرفع إن أمكن)
        subprocess.run(["ffmpeg", "-y", "-ss", f"{min(2.0, adur / 2):.2f}", "-i", out, "-frames:v", "1",
                        "-q:v", "3", out[:-4] + ".jpg", "-loglevel", "error"], check=True)
    except Exception as e:  # noqa: BLE001
        print("⚠️  الصورة المصغّرة:", str(e)[:100])

    # تحديث المؤشر (لا يُحفظ إلا بعد نجاح النشر في publish.py)
    cycle_now = cur["cycle"]
    cur["done"] += 1
    if long_part and part + 1 < nparts:
        cur["part"] = part + 1                       # نبقى على نفس الآية للجزء التالي
    else:
        cur.pop("part", None)
        cur["surah"], cur["ayah"], cur["cycle"] = _advance(cur, last + 1, count)
        if long_part:
            cur["split"] = cur.get("split", 0) + 1
    for fn in glob.glob(os.path.join(tmp, "*")):
        os.remove(fn)
    os.rmdir(tmp)

    nxt_s, nxt_a = (sn, first) if (long_part and part + 1 < nparts) else (cur["surah"], cur["ayah"])
    title, desc, caption, tags = _metadata(sn, splain, rev, count, first, last, long_part, part, nparts, items,
                                           rkey, rname, cur["done"], cycle_now, nxt_s, nxt_a)
    return Post(out, title, desc, caption, tags,
                f"seqbg {slot} {sn}:{first}{'p' + str(part + 1) if long_part else '-' + str(last)}")
