# فحص نسخة التطوير

من WSL داخل البيئة الافتراضية المفعلة، بعد اختيار [قاعدة البيانات](DATABASE_TOPOLOGY.md) الصحيحة.

```bash
cd /mnt/c/Users/SNW5578/Coding/ERPi_Pro/erp-backbone
python manage.py check
python manage.py migrate --check
python manage.py audit_modules
```

لبناء الواجهة في بيئة Node المعتمدة، من مجلد frontend شغّل `npm run check:i18n` ثم `npm run build`. سجّل النتيجة بعد آخر تعديل.

للتشغيل المباشر من مجلد Django بعد ضبط البيئة والتحقق من خلو المنفذ استخدم `python manage.py runserver 127.0.0.1:8001`.

لترقية النسخة الخاصة فقط، من جذر المشروع استخدم `ERP_WSL_PORT=8001 bash start_erp_wsl.sh --upgrade` بعد التحقق من متطلبات Redis 8 والنسخة الاحتياطية. قد تكتمل الترحيلات قبل توقف خدمات الإشعارات.