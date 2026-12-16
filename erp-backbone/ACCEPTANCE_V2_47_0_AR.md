# وثيقة اعتماد الإصدار v2.47.0 — الأتمتة المجدولة والربط الخارجي وبوابة الخدمة الذاتية ومصمم التقارير المالية

**التاريخ:** ١٦ ديسمبر ٢٠٢٦
**المستودع:** salamanetwork/ERPi_Pro (erp-backbone)
**الفرع والوسم:** master | v2.47.0
**الحالة:** معتمد وجاهز للإنتاج (BUILD PASSED | 34 Module Contracts Verified)

---

## ١. نطاق التحديث والقدرات المنجزة
يُضيف الإصدار v2.47.0 أربعة محاور مؤسسية متكاملة عبر الواجهة الخلفية Django وواجهات REST وواجهات Vue 3:

1. **موزع الأتمتة الموجه بالأحداث والمهام المجدولة وتنبيهات ذكاء الأعمال الفورية:**
   - ربط موزع الأحداث (erp_dispatch_outbox) مع محرك قواعد الأتمتة لتنفيذ القواعد تلقائياً عند وقوع الأحداث التشغيلية أو تجاوز حدود مؤشرات BI.
   - إضافة نموذج ScheduledAutomationJob للجدولة الدورية (hourly / daily / weekly / monthly) مع نقاط النهاية /api/automation/schedules و/api/automation/schedules/run-due و/api/bi/thresholds/evaluate.
2. **الربط الخارجي عبر Webhooks الموقعة رقمياً (HMAC-SHA256) وقائمة الرسائل المتعثرة:**
   - نماذج WebhookSubscription وWebhookDeliveryLog لتوقيع الحمولات بترويسة X-ERPi-Signature (HMAC-SHA256) والتحقق الآمن من الوجهات.
   - دعم إعادة المحاولة الأسّية، تتبع حالة dead_letter، وإعادة الإرسال اليدوية عبر /api/automation/webhooks و/api/automation/webhooks/deliveries.
3. **بوابة الخدمة الذاتية الموحدة للعملاء والموردين والموظفين:**
   - توسيع بوابة الروابط الخارجية (/api/public/v1/records/<kind>) لتشمل كشف حساب العميل، أوامر الشراء، فواتير الموردين، والدفعات المقدمة للموردين.
   - إضافة واجهات الخدمة الذاتية للموظفين (/api/employee/v1/self-service/overview و/api/employee/v1/self-service/leave-request) ولوحة متكاملة في HrPage.vue لاستعراض الرصيد والرواتب وتقديم طلبات الإجازة.
4. **مصمم التقارير المالية المخصصة والتصدير متعدد الصيغ (JSON / CSV / XLSX / PDF):**
   - نموذج CustomReportTemplate (ترحيل 0055_customreporttemplate) لتعريف قوالب تقارير مالية مخصصة حسب نوع الحساب وبادئات أرقام الحسابات.
   - معاينة فورية وتصدير أصيل بصيغ JSON وCSV (UTF-8-SIG) وXLSX (OOXML) وPDF 1.4 عبر /api/accounting/reports/custom-templates ولوحة التصميم في ReportsPage.vue.

---

## ٢. التحقق من الجودة والاعتماد
- **فحص النظام والعقود البرمجية:** اجتياز manage.py check بدون ملاحظات، واجتياز ٣٤ عقداً برمجياً في manage.py audit_modules.
- **ترحيلات قاعدة البيانات:** تطبيق accounting.0055_customreporttemplate وautomation.0002_scheduledautomationjob_webhooksubscription_and_more بنجاح.
- **فحص الترجمة (npm run check:i18n):** تطابق ٢,٥٨١ مفتاح ترجمة عبر ١٤ لغة بدون أي مفاتيح مفقودة.
- **فحص الأنواع والبناء الإنتاجي:** اجتياز vue-tsc --noEmit بدون أخطاء، وتجميع ٩٠٢ وحدة في frontend/dist/.
