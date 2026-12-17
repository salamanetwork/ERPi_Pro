# سياسة Git

من جذر المشروع، افحص النسخة المحلية أولاً.

```bash
git status --short --branch
git rev-parse HEAD
git diff --stat
git diff --cached --stat
git ls-files --others --exclude-standard
```

- Gemini يعدّل ملفات العمل المصرّح بها فقط. يحتفظ أحمد بعمليات staging وcommit وpush والدمج والوسوم، أو يفوّض عملية محددة.
- للمقارنة مع GitHub، يحدّث أحمد المراجع عبر `git fetch origin` ثم يشغّل `git branch -vv` و`git log --left-right --oneline HEAD...@{upstream}` عند وجود فرع تتبع.
- افحص `git diff HEAD` والملفات الجديدة قبل مشاركة أي فرق. احذف الأسرار والبيانات الشخصية من مادة المراجعة.
- عند وجود تعديلات محلية، أوقف تبديل الفروع والسحب حتى يحفظ أحمد العمل. استخدم مجلد عمل مستقل للمراجعة عند الحاجة.
- طبّق حدود الوصول من إعدادات الأدوات وحسابات النظام. افصل بيانات اعتماد GitHub عن بيئة المنفّذ المحلي.