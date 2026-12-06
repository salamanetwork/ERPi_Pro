# Release Notes — `v2.22.0` (2026-12-06)

- **Branch:** `master`
- **Release Tag:** `v2.22.0` (`dfcac28`, implementation `90c6d6d`)
- **Milestone:** Priority 10 — Fixed-Asset Disposal & Derecognition (`IAS 16.67–72`) and Fixed-Asset Register & Roll-Forward Schedule (`IAS 16.73(e)`)

## Highlights (English)
1. **Fixed-Asset Disposal & Derecognition (`assets.0007`, `accounting/depreciation.py`, `assets/views.py`):**
   - Extended `Asset` with `disposal_date`, `disposal_type` (`sale` / `scrap`), `disposal_proceeds`, `disposal_gain_loss`, `disposal_entry_id`, and `disposal_notes` (`0007_asset_disposal_fields`).
   - Implemented idempotent `POST /api/assets/<pk>/dispose` (`once()` + `revision` check) posting composite journal entries (`Entry.kind = "asset_disposal"`): debiting proceeds (`BANK` / cash) and `ACCUM-DEPR`, crediting historical cost (`FIXED-ASSETS`), recognizing net gain/loss in `ASSET-DISPOSAL-GAIN` or `ASSET-DISPOSAL-LOSS`, and transitioning `AssetProfile.state` to `"retired"`.
   - Enforced strict pre-disposal guardrails: blocking duplicate disposals (`409 asset_already_disposed`), validating dates and zero-proceeds rule for scrap (`400 invalid_disposal_proceeds`), and blocking disposal when prior ended periods have unposted depreciation (`409 finance_asset_unposted_depreciation_before_disposal`) unless explicitly overridden.
2. **Fixed-Asset Register & Roll-Forward Schedule (`accounting/depreciation.py`, `accounting/views.py`, `backbone/urls.py`):**
   - Added `GET /api/accounting/reports/asset-register` computing per-asset and grouped (`site` / `category` / `none`) roll-forward balances per **IAS 16.73(e)**: Opening Cost, Additions, Disposals Cost, Closing Cost, Opening Accumulated Depreciation, Period Depreciation, Disposals Accumulated Depreciation, Closing Accumulated Depreciation, and Closing Net Book Value (NBV).
   - Built automated General Ledger reconciliation comparing register closing totals against `FIXED-ASSETS` and `ACCUM-DEPR` balances (`is_reconciled`, variance detection) alongside `UTF-8-SIG` CSV export (`format=csv`).
3. **Frontend UI, 14-Locale Parity & Verification (`AssetDetailPage.vue`, `AccountingPage.vue`, `test_asset_disposal_and_register.py`):**
   - Added interactive asset disposal form with live NBV and gain/loss preview plus post-disposal summary card in `AssetDetailPage.vue`.
   - Added Fixed-Asset Register & Roll-Forward schedule view with GL reconciliation status badge and CSV export in `AccountingPage.vue`.
   - Synchronized `2,312` paired translation keys across all `14` locales and `src/errors.json` with clean `vite build`.

## أبرز التحسينات (العربية)
1. **استبعاد الأصول الثابتة وإلغاء الاعتراف المحاسبي وفق معيار IAS 16.67–72 (`assets.0007`):**
   - توسيع نموذج `Asset` بحقول الاستبعاد (`disposal_date`، `disposal_type`، `disposal_proceeds`، `disposal_gain_loss`، `disposal_entry_id`، `disposal_notes`).
   - إطلاق نقطة النهاية `POST /api/assets/<pk>/dispose` المحمية بمفتاح عدم التكرار (`Idempotency-Key`) والتحقق من `revision` لترحيل قيد استبعاد مركب (`Entry.kind = "asset_disposal"`) يصفّي مجمع الإهلاك (`ACCUM-DEPR`) والتكلفة التاريخية (`FIXED-ASSETS`)، ويثبت المتحصلات، ويعترف بالربح أو الخسارة في `ASSET-DISPOSAL-GAIN` أو `ASSET-DISPOSAL-LOSS`، مع تحديث حالة ملف الأصل إلى `retired`.
   - تطبيق ضوابط رقابية صارمة تمنع الاستبعاد المكرر، وتلزم بصفر متحصلات عند التخريد (`scrap`)، وتمنع الاستبعاد في حال وجود إهلاك غير مرحّل لفترات سابقة منتهية (`409 finance_asset_unposted_depreciation_before_disposal`).
2. **سجل الأصول الثابتة وجدول الحركة وفق معيار IAS 16.73(e):**
   - إطلاق `GET /api/accounting/reports/asset-register` لاحتساب أرصدة الحركة التفصيلية والمجمّعة (حسب الموقع أو التصنيف): التكلفة الافتتاحية، الإضافات، تكلفة الاستبعادات، التكلفة الختامية، مجمع الإهلاك الافتتاحي، إهلاك الفترة، مجمع إهلاك الاستبعادات، مجمع الإهلاك الختامي، وصافي القيمة الدفترية الختامية (`Closing NBV`).
   - مطابقة آلية مع أرصدة دفتر الأستاذ العام (`FIXED-ASSETS` و`ACCUM-DEPR`) مع كشف أي فروقات وتوفير تصدير مباشر بصيغة `CSV (UTF-8-SIG)`.
3. **الواجهة الأمامية والتعريب والاختبارات:**
   - إضافة نموذج استبعاد الأصل ومعاينة الربح/الخسارة الفورية في `AssetDetailPage.vue`، وتقرير سجل الأصول والمطابقة في `AccountingPage.vue` عبر `14` لغة (`2,312` مفتاحاً متطابقاً).

## Verification Summary
- Accounting, Assets, Sales & Contract Tests (`manage.py test accounting assets sales backbone.test_module_contract`): **86/86 tests passed (`OK`)**
- Module Contracts Audit (`manage.py audit_modules`): **32 contracts passed**
- Frontend Production Build (`npm run check:i18n && npx vue-tsc --noEmit && npm run build`): **2,312 paired keys across 14 locales**, clean production bundle
