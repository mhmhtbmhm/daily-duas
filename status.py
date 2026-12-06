"""
status.py — لوحة تقدّم الختمات: يقرأ state.json ويكتب STATUS.md (نسبة الإنجاز لكل قارئ والموعد المتوقع للختمة).
يُستدعى تلقائيًا من publish.py بعد كل نشر ناجح، ويمكن تشغيله يدويًا:  python status.py
"""
import json
import os
from datetime import date, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
AYAH_COUNTS = [7, 286, 200, 176, 120, 165, 206, 75, 129, 109, 123, 111, 43, 52, 99, 128, 111, 110, 98, 135,
               112, 78, 118, 64, 77, 227, 93, 88, 69, 60, 34, 30, 73, 54, 45, 83, 182, 88, 75, 85, 54, 53,
               89, 59, 37, 35, 38, 29, 18, 45, 60, 49, 62, 55, 78, 96, 29, 22, 24, 13, 14, 11, 11, 18, 12,
               12, 30, 52, 52, 44, 28, 28, 20, 56, 40, 31, 50, 40, 46, 42, 29, 19, 36, 25, 22, 17, 19, 26,
               30, 20, 15, 21, 11, 8, 8, 19, 5, 8, 8, 11, 11, 8, 3, 9, 5, 4, 7, 3, 6, 3, 5, 4, 5, 6]
TOTAL = sum(AYAH_COUNTS)          # 6236
SLOTS = (("morning", "الصباح", "qseq_morning", "MORNING_RECITER", "husary"),
         ("afternoon", "الظهيرة", "qseq_afternoon", "AFTERNOON_RECITER", "minshawi"),
         ("evening", "المساء", "qseq", "EVENING_RECITER", "sudais"),
         ("night", "الليل", "qseq_night", "NIGHT_RECITER", "maher"))


def _names():
    try:
        from quran.seq_bg import RECITERS
        return {k: v[1] for k, v in RECITERS.items()}
    except Exception:  # noqa: BLE001
        return {}


def build_md(state, today=None):
    assert TOTAL == 6236, TOTAL
    today = today or date.today()
    names = _names()
    rows = []
    for slot, label, key, env, default in SLOTS:
        q = state.get(key)
        if not q and slot == "night":
            continue                                   # الفترة الرابعة اختيارية: لا تظهر قبل أن تُشغَّل
        if not q:
            rows.append(f"| {label} | {names.get(os.environ.get(env, default), default)} | لم يبدأ | 0% | 0 | — | — |")
            continue
        s, a, cyc = q["surah"], q["ayah"], q.get("cycle", 1)
        pos = sum(AYAH_COUNTS[:s - 1]) + (a - 1)
        done = max(q.get("done", 0), 1)
        per = max(pos / done, 1.0) if (cyc == 1 and q.get("done", 0) > 0) else 3.0
        left = TOTAL - pos
        eta_days = int(left / per + 0.999)
        eta = (today + timedelta(days=eta_days)).isoformat()
        rname = names.get(os.environ.get(env, default), os.environ.get(env, default))
        skipped = ", ".join(q.get("skipped_list", [])) or "—"
        rows.append(f"| {label} | {rname} | {s}:{a} (ختمة {cyc}) | {pos * 100 / TOTAL:.1f}% | {q.get('done', 0)} | "
                    f"~{eta} | {skipped} |")
    head = ("# لوحة تقدّم الختمات\n\n"
            "| الفترة | القارئ | المؤشر | الإنجاز | فيديوهات | الختمة المتوقعة* | آيات متخطّاة (أطول من 56ث) |\n"
            "|---|---|---|---|---|---|---|\n")
    return head + "\n".join(rows) + f"\n\n*بافتراض نشر فيديو واحد يوميًا لكل فترة. آخر تحديث: {today.isoformat()}\n"


def write(state, path=None):
    path = path or os.path.join(BASE, "STATUS.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(build_md(state))
    return path


if __name__ == "__main__":
    sp = os.path.join(BASE, "state.json")
    st = json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else {}
    print(build_md(st))
    write(st)
