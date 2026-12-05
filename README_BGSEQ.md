# ترقية: قارئ مستقل لكل فترة + خلفية فيديو عشوائية

| الفترة | القارئ | المؤشر في state.json |
|---|---|---|
| morning | الحصري (MORNING_RECITER) | qseq_morning (يبدأ 1:1) |
| afternoon | المنشاوي (AFTERNOON_RECITER) | qseq_afternoon (يبدأ 1:1) |
| evening | السديس (كما هو) | qseq (يكمل من 2:93) |

## التركيب
1. انسخ الملفات فوق المستودع بنفس المسارات:
   - publish.py (استبدال)
   - .github/workflows/daily-duas.yml (استبدال)
   - quran/seq_bg.py (جديد)
   - backgrounds/ (جديد: ضع فيه فيديوهات .mp4)
2. لا تلمس state.json ولا quran/seq.py.
3. إن كانت MORNING_MODE أو AFTERNOON_MODE مضبوطة في Variables على dua أو word أو seq فاحذفها أو اجعلها bgseq.

## تجهيز الخلفية (أقل من 100MB لكل ملف)
ffmpeg -i in.mp4 -an -vf "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30" -c:v libx264 -crf 28 -preset slow bg1.mp4

## تجربة محلية
python publish.py --slot morning --dry --save-state

## قرآن فقط (محدَّث)
- لا يوجد دعاء احتياطي: عند الفشل يُعاد البناء مرتين ثم يفشل التشغيل ويصلك الخطأ على البريد.
- إن لم توجد فيديوهات في backgrounds/ تُستعمل خلفية لونية بدل الفشل.
- أي MORNING_MODE/AFTERNOON_MODE/EVENING_MODE مضبوطة على dua أو word تُتجاهل (احذفها من Variables للنظافة).
- للعودة للأدعية يوما ما: QURAN_ONLY=false.

## التصميم الاحترافي (محدَّث)
- انتقال ناعم (fade) بين الآيات، وظهور/اختفاء تدريجي لأول الفيديو وآخره.
- لوحة شفافة ناعمة خلف النص + تدرّج علوي وسفلي لوضوح القراءة فوق أي خلفية.
- عنوان ذهبي للسورة مع فاصل زخرفي، واسم القارئ، ونطاق الآيات في الأسفل.
- البسملة تظهر كعنوان عند أول آية من كل سورة (عدا الفاتحة والتوبة)، وتُحذف من نص الآية كي يطابق الصوت.
- تسوية مستوى الصوت (loudnorm) ليكون موحّدًا بين القراء.
