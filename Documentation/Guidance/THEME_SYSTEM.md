# نظام المظهر الموحد (Unified Theme Engine)

## المعمارية ومصدر الحقيقة الواحد
تُدار ألوان الواجهة الأمامية لنظام ERPi Pro عبر متغيرات CSS دلالية مركزية في ملفين فقط:
- `erp-backbone/frontend/src/style.css`: التعريفات الأساسية لـ `:root` (الوضع الفاتح `Default`) و`:root[data-theme=dark]` (الوضع الداكن `Default`).
- `erp-backbone/frontend/src/appearance.css`: اللوحات الصريحة (`Snow`, `Midnight`, `Graphite`, `Ocean`, `Emerald`, `Executive`)، ألوان التمييز (`Accent`)، والكثافة (`Density`).
- `erp-backbone/frontend/src/appearance.ts`: تطبيق السمات `data-theme`, `data-palette`, `data-density`, `data-accent` و`color-scheme` على `<html>`، وعزل تفضيلات كل مستخدم تحت مفتاح `erpi:applications:v1:<username>` في `localStorage` مع إعادة التصفير عند تسجيل الخروج.

## قواعد الأولوية (CSS Specificity)
لتجاوز مشكلة تضارب ترتيب استيراد ملفات CSS:
- قاعدة الوضع الداكن الأساسية `:root[data-theme=dark]` تحمل أولوية `(0,2,0)`.
- جميع اللوحات الصريحة تستخدم `:root[data-theme][data-palette="..."]` بأولوية `(0,3,0)`، فتتجاوز دائماً القيم الافتراضية بغض النظر عن ترتيب الاستيراد.
- يُمنع استخدام `!important` الشامل على الألوان أو المتغيرات الذاتية المرجع.

## المتغيرات الدلالية المعتمدة
- **الخلفيات والأسطح:** `--canvas`, `--surface`, `--surface-elevated`, `--surface-nested`, `--subtle`, `--sidebar`, `--sidebar-text`, `--header`, `--footer`
- **النصوص والحدود:** `--ink`, `--ink-secondary`, `--muted`, `--border`, `--separator`, `--placeholder`
- **الحقول والأزرار والحالات:** `--field-bg`, `--field-border`, `--input-border`, `--input-border-hover`, `--input-border-focus`, `--primary`, `--primary-hover`, `--button-text`, `--hover`, `--selected`, `--current`, `--focus`, `--disabled-bg`, `--disabled-text`
- **الحدود الدلالية:** `--border`، `--border-subtle` (للبطاقات الزخرفية)، `--border-strong` (للفواصل البارزة)
- **الجداول والقوائم والنوافذ:** `--table-stripe`, `--table-hover`, `--dropdown-bg`, `--dialog-bg`, `--overlay`, `--tooltip-bg`, `--tooltip-text`
- **الحالات الدلالية والرسوم:** `--positive`, `--positive-bg`, `--warning`, `--warning-bg`, `--error`, `--error-bg`, `--info`, `--info-bg`, `--badge-bg`, `--badge-text`, `--chart-primary`, `--chart-secondary`, `--dashboard-welcome`, `--skeleton`, `--scrollbar-track`, `--scrollbar-thumb`
- **الظلال:** `--shadow-sm`, `--shadow-md`, `--shadow-lg`

## قواعد اللوحات والتباين (WCAG AA)
- الحد الأدنى للتباين: `4.5:1` للنصوص العادية، و`3:1` للنصوص الكبيرة والحدود التفاعلية (`--input-border` و`--input-border-hover` ضد `--field-bg`).
- تم التحقق آلياً (عبر سكريبت Python و`frontend/scripts/check-theme.mjs`) من جميع اللوحات الـ 7 (`Default`, `Snow`, `Midnight`, `Graphite`, `Ocean`, `Emerald`, `Executive`) في الوضعين الفاتح والداكن دون أي فشل تباين:
  - `--ink` / `--canvas`: `14.54:1` – `16.61:1`
  - `--ink` / `--surface`: `12.68:1` – `16.45:1`
  - `--muted` / `--surface`: `6.16:1` – `8.41:1`
  - `--button-text` / `--primary`: `7.32:1` – `11.95:1`
  - `--sidebar-text` / `--sidebar`: `12.66:1` – `15.47:1`
  - `--input-border` / `--field-bg`: `3.63:1` – `4.93:1` (hover: `5.74:1` – `7.22:1`)

## الاستثناءات المسموح بها
- **خلفيات الشعارات والطباعة (Class D):** `background: white;` في `.company-logo` و`.company-preview img` داخل `style.css` وإيصالات POS وتقارير الطباعة.
- **ألوان المستخدمين التجارية (Class C):** ألوان لوحات وتصنيفات المهام المختارة من المستخدم في `PlannerPage.vue`.
- **الألوان الدلالية الصريحة (Class B):** يجب استخدام `--positive/--warning/--error/--info` ومرادفاتها الخلفية `*-bg`.

## أنماط ممنوعة في الموديولات الجديدة
- تعريف لوحات فاتح/داكن محلية معزولة (مثل `.pl-root.pl-dark` بألوان Hex ثابتة).
- استخدام ألوان ثابتة مثل `#0f172a` أو `#131c31` أو `#fff` كخلفيات أسطح أو أزرار أو نصوص أساسية.
- استخدام متغيرات غير معرّفة على `:root` مثل `var(--line, ...)` أو `var(--panel, ...)` أو `var(--accent, ...)` دون ربطها بالمتغيرات الدلالية.

## قائمة التحقق البصري للقبول (Visual Acceptance Checklist)
- [ ] بناء الواجهة الأمامية في WSL2: `cd erp-backbone/frontend && npm run build` (يضم `check:i18n` و`vue-tsc --noEmit` و`vite build`).
- [ ] التبديل الحي بين جميع اللوحات (`Default`, `System`, `Midnight`, `Snow`, `Graphite`, `Ocean`, `Emerald`, `Executive`) دون إعادة تحميل الصفحة.
- [ ] اختبار الإلغاء (`Escape` / Cancel) واستعادة المظهر السابق، وحفظ التغييرات لكل مستخدم منفصلاً.
- [ ] مراجعة صفحات Planner وInternal Messaging وWork Groups وDashboard Charts وIAM وNotices في الوضعين العربي (`RTL`) والإنجليزي (`LTR`).
