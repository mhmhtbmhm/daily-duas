"""
background.py — خلفية فيديو عشوائية من فيديو طويل.

كل منشور يأخذ مقطعا عشوائيا (نقطة بداية عشوائية) من فيديو طويل، فلا تتشابه الخلفيات.
المصدر (بالترتيب):
  1) متغير البيئة BG_VIDEO_URL (رابط مباشر لفيديو طويل، مثلا Release asset) — يُنزَّل مرة واحدة ويُخزَّن مؤقتا.
  2) أي ملف فيديو داخل assets/bg/  (mp4, mov, mkv, webm) — يُختار عشوائيا إن تعدّدت.
  3) لا شيء متاح → يرجع None، ويستعمل المُولّد خلفية متدرّجة بدل الفشل.
"""
import glob
import os
import random
import subprocess
import tempfile

import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BG_DIR = os.path.join(BASE_DIR, "assets", "bg")
BG_EXTS = ("*.mp4", "*.mov", "*.mkv", "*.webm")


def _download(url):
    """ينزّل الفيديو الطويل مرة واحدة لكل تشغيل (بث مباشر للقرص، بلا تحميل كامل في الذاكرة)."""
    dest = os.path.join(tempfile.gettempdir(), "bg_long_video.mp4")
    if os.path.isfile(dest) and os.path.getsize(dest) > 1_000_000:
        return dest
    print(f"⬇️  تنزيل فيديو الخلفية: {url}")
    with requests.get(url, stream=True, timeout=60, allow_redirects=True) as r:
        r.raise_for_status()
        with open(dest + ".part", "wb") as f:
            for chunk in r.iter_content(1024 * 1024):
                f.write(chunk)
    os.replace(dest + ".part", dest)
    return dest


def pick_background():
    """يرجع مسار فيديو خلفية أو None."""
    url = os.environ.get("BG_VIDEO_URL", "").strip()
    if url:
        try:
            return _download(url)
        except Exception as e:                                   # noqa: BLE001
            print(f"⚠️  تعذّر تنزيل BG_VIDEO_URL: {e}")
    files = []
    for pat in BG_EXTS:
        files.extend(glob.glob(os.path.join(BG_DIR, pat)))
    return random.choice(sorted(files)) if files else None


def probe_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
         "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, text=True, check=True).stdout
    return float(out.strip())


def random_window(path, need_seconds):
    """
    يرجع (start, loop): نقطة بداية عشوائية تتّسع لـ need_seconds.
    إن كان الفيديو أقصر من المطلوب يُكرَّر (loop=True) بدءًا من الصفر.
    """
    dur = probe_duration(path)
    if dur <= need_seconds + 1:
        return 0.0, True
    return random.uniform(0, dur - need_seconds - 1), False
