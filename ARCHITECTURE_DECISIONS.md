# v2.48.0 · قرار واجهة التطبيقات

يقرأ المشغّل سجل التنقل الحالي لمنع اختلاف الصلاحيات والأسماء بين القائمة والتطبيقات. تستخدم المفضلة معرفات الشاشات حتى يستمر ترتيبها عند تغيير اللغة. تُحفظ تفضيلات الجهاز محليًا على غرار تكبير الواجهة، وتبقى صلاحيات الخادم مرجع الوصول. [تفاصيل النطاق](docs/checkpoints/CHECKPOINT_V2_48_0.md)

# Architecture decisions · v2.47.1

- Report site selection narrows grants. Global accounting templates require global setup grants. Resolve the existing canonical active ledger (pk=1), reject mismatched labels. No reporting FX conversion.
- P&L-only templates use period credits minus debits, with income included in revenue filters. Other templates show debit-positive signed closing balances including opening. Cost center applies to both opening and movement. PDF uses Pillow/RAQM, system DejaVu Sans or the repository font. Output is raster, with repeated headings.
- Invoice.total already includes applied credits. Use Invoice.paid as maintained by billing_core. Return by_currency arrays and null legacy scalar totals for mixed currencies. Supplier total is posted invoice volume, not outstanding AP.
- Global subscriptions are privileged and may receive scoped events. Global events reach global subscriptions alone. Source BI objects and server-generated threshold keys are authoritative. Reject unsupported source topics until their producers declare scope resolvers. Manual triggers overwrite payload site.
- Use the dispatcher for durable retries. The retrying state plus next_retry_at represents a two-minute lease. Attempts fence stale completions. Delivery remains at least once. Receiver must deduplicate X-ERPi-Delivery across retries. Drain/review legacy pending deliveries before rollout, because old records have incomplete scope metadata.
