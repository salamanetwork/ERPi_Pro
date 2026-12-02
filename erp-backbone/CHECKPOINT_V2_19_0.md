# Checkpoint — `v2.19.0` (IAS 21.16 Non-Monetary Prepayments & Credit Note FX Netting)

- **Release Tag:** `v2.19.0`
- **Date:** 2026-12-02
- **Quality Gates:**
  - `python manage.py audit_modules`: **29/29 module contracts passed**
  - `python manage.py test`: **444 / 444 backend tests passing**
  - `npm run check:i18n`: **2,047 paired translations across 9 locales (`en`, `ar`, `ur`, `fa`, `fr`, `es`, `de`, `tr`, `hi`)**
  - `npm run build`: **OK**

## Delivered Scope (`v2.19.0`)
1. **IAS 21.16 Non-Monetary Customer & Supplier Prepayments (`sales`, `accounting`):**
   - Customer prepayments (`Document.kind = "prepayment"` / `"prepay_apply"`) via `AR-PREPAY` at historical spot rate, applied to open invoices with zero realized FX.
   - Supplier prepayments (`SupplierPrepayment` / `SupplierPrepaymentApplication`, migration `0019_prepayments_ias21`) via `AP-PREPAY`, `GET/POST /api/ap/prepayments`, and `POST /api/ap/prepayments/<int:pk>/apply`.
   - Excluded from period-end unrealized FX revaluation (`IAS 21.23(a)`).
2. **Credit Note Realized FX Netting & Partial Receipt Clamping (`sales`, `accounting`):**
   - Customer and supplier foreign-currency credit notes compute and post realized FX (`FX-REALIZED`) when netted against invoices at differing exchange rates.
   - Partial foreign-currency customer receipts clamp the final settlement tranche to the remaining base balance when foreign balance reaches zero.
3. **Frontend & 9-Locale Support (`SalesPage.vue`, `PayablesPage.vue`):**
   - Customer prepayment creation & invoice application in `SalesPage.vue`.
   - Dedicated Supplier prepayments tab & settlement tracking in `PayablesPage.vue`.
