<!-- SYNCED_WITH_V2_20_18 -->
> **تحديث المزامنة الرسمية (`v2.20.18` — 2026-12-05):**
> - **الإصدار الحالي المعتمد:** `v2.20.18` (Priority 7: Period Close Governance & Override KPI Dashboard) — GitHub Release: `https://github.com/salamanetwork/ERPi_Pro/releases/tag/v2.20.18`
> - **ملف تسليم الجلسة الحالي:** `docs/guides/SESSION_HANDOFF_V2_20_18.md`
> - **بوابات الجودة:** `manage.py check` (0 issues) | `32/32` module contracts | `295/295` Django tests (`OK`) | `2,233` i18n keys عبر 14 لغة | `vue-tsc` & `vite build` نظيف.
> - **المراجع الحية المعتمدة:** `AI_HANDOFF.md` | `docs/AI_HANDOFF.md` | `docs/checkpoints/CHECKPOINT_V2_20_18.md` | `docs/acceptance/ACCEPTANCE_V2_20_18_AR.md` | `docs/releases/RELEASE_NOTES_V2_20_18.md`

---

# ERPi Pro — Session Handoff (`v2.11.0`)

- **Date:** 2026-11-28
- **Release Tag:** `v2.11.0` (`master` synced with `origin/master` and `dev/v2.11`)
- **Primary Handoff Directory:** `ERPi_Pro_Handoff_Docs/`
- **Latest Checkpoint:** `CHECKPOINT_V2_11_0.md`

## Summary of State
- All **29 module contracts** are aligned to `RELEASE_VERSION = "2.11.0"` and pass `manage.py audit_modules`.
- Both UI (`1,988` paired keys) and printable templates (`backbone/print_i18n.py`) support all **9 locales** (`en, ar, ur, fa, fr, es, de, tr, hi`) with dynamic `RTL`/`LTR` directionality.
- Company identity metadata (TRN, Commercial Registration, default currency, address) is persisted in `CompanyProfile` and displayed on printable documents.
- Staging Docker stack (`erp-staging-*`) is stopped to keep local host RAM free for development.
