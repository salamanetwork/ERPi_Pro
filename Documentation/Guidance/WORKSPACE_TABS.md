# مساحة العمل متعددة التبويبات (Unified Multi-Tab Workspace) — دليل البنية والتكامل

## 1. النظرة العامة والمعمارية

تُدار البنية التحتية للتبويبات ضمن `erp-backbone/frontend/src/workspace/` باستخدام Vue 3 Composition API وTypeScript دون أي اعتمادات خارجية جديدة:

- `types.ts`: الأنواع المشتركة للتبويب ولقطة المسار وحالة التعديل وطلبات الإغلاق.
- `featureFlag.ts`: مفتاح التشغيل المركزي `workspaceTabsEnabled` (القيمة الافتراضية `false` خلال Phase 1).
- `tabIdentity.ts`: دوال نقية لحساب المفتاح الثابت للتبويب وتنقية الاستعلامات واستخراج `fromInbox` وأعلام الاستخدام لمرة واحدة (`appearance=1`).
- `workspaceRouteContext.ts`: عزل المسار عبر `provide/inject` (`provideTabRoute` / `useTabRoute` / `useTabContext` / `useIsTabActive`) مع رجوع تلقائي آمن إلى `useRoute()` خارج مضيف التبويبات.
- `useTabDirty.ts`: تتبّع التعديلات غير المحفوظة لعدة نماذج داخل التبويب نفسه باستخدام `dirtySources` وعداد مراجعة محلي (`revision`).
- `useWorkspaceTabs.ts`: محرك التبويبات في الذاكرة (القائمة المرتبة، `activeKey`، سجل MRU، حد 10 تبويبات، عزل المستخدم والموقع، التحقق من الصلاحيات، تنظيف الموارد).
- `WorkspaceTabBar.vue`: شريط تبويبات أفقي مدمج ومتجاوب بمتغيرات المظهر الدلالية مع دعم كامل لـ RTL/LTR ولوحة المفاتيح (`ArrowLeft`/`ArrowRight`, `Home`, `End`, `Delete`).
- `WorkspaceTabHost.vue`: حاوية `tabpanel` تعزل كل تبويب بسياق مسار مستقل وتحفظ وتستعيد موضع التمرير.

## 2. قواعد هوية التبويب (Tab Identity Rules)

- لا يُستخدم `route.fullPath` وحده كمفتاح للتبويب.
- شاشات القوائم تُجمع حسب `routeName` (مثال: `tab:purchaseOrders`).
- شاشات التفاصيل تفصل السجلات حسب معاملات الهوية (`id`, `kind`)، مثل `tab:purchaseOrder:id=12` و`tab:purchaseOrder:id=13`.
- تغيير الفلاتر يحدّث استعلام نفس التبويب دون إنشاء تبويب جديد.
- `fromInbox` و`fromTask` و`appearance=1` لا تدخل في مفتاح الهوية أبداً.

## 3. عزل المسار ودورة الحياة (Route Isolation & Lifecycle)

- لا يجوز تعديل Vue Router عالمياً أو استخدام monkey-patching.
- كل تبويب يتلقى `TabRouteSnapshot` مستقل عبر `provideTabRoute`.
- يوفّر السياق `isTabActive` و`onTabActivate` و`onTabDeactivate` و`onTabClose` و`registerAbortController` و`createRequestGuard` و`tabDomId`.
- عند انتقال التبويب إلى الخلفية، تُلغى `AbortController` المسجّلة بنطاق `deactivate` وتُستدعى خطافات الإيقاف المؤقت.
- عند الإغلاق الفعلي، تُلغى جميع الطلبات وتُستدعى خطافات التنظيف ويُتلف مثيل المكوّن.

## 4. عقد التعديلات غير المحفوظة (Dirty-State Contract)

- كل نموذج داخل التبويب يستخدم معرف `source` مستقلاً في `useTabDirty()`.
- نجاح حفظ نموذج لا يمسح علامة التعديل عن نموذج آخر داخل التبويب نفسه.
- `beginSave(source)` يلتقط رقم المراجعة الحالي؛ تمرير التوكن إلى `markSaved(token)` يتجاهل الاستجابات المتأخرة إذا طرأت تعديلات أحدث.
- فشل الحفظ (`markSaveFailed`) يُبقي علامة التعديل مفعّلة.
- عند إغلاق تبويب معدّل أو إغلاق جماعي (`closeOtherTabs` / `closeAllTabs`)، تُجمع جميع المسودات وتُعرض للمراجعة قبل أي إتلاف («متابعة التحرير» / «تجاهل التغييرات»).
- لا تُخزَّن المسودات أو المرفقات أو أسرار الجلسة في `localStorage`.

## 5. حدود الأمان والصلاحيات

- جميع التبويبات معزولة بسياق `(username, siteId)`.
- تُحذف جميع التبويبات فوراً عند تسجيل الخروج (`signOut`) أو انتهاء الجلسة (`expired`) أو تغيير هوية المستخدم.
- تستدعي `App.vue` الدالة `reconcilePermissions()` عند تغيّر الصلاحيات أو الموديولات، فتُزال التبويبات غير المصرح بها فوراً.
- عند تبديل الموقع اختيارياً، تتحقق `checkSiteSwitch()` من المسودات غير المحفوظة قبل السماح بالتبديل.
- تظل صلاحيات الخادم هي المرجع الحاكم؛ إخفاء الواجهة لا يحل محل التحقق في الخادم.

## 6. كيفية ترحيل شاشة حالية (للمراحل القادمة)

1. استبدل `useRoute()` بـ `useTabRoute()` وتأكد من عدم الاعتماد على `route.fullPath` العالمي داخل `watch`.
2. سجّل حالة التعديل لكل نموذج باستخدام `useTabDirty()` واربطها بـ `workspaceTabs.setTabDirty(tabKey, dirty, sources)`.
3. اربط المؤقتات والـ polling ومستمعات لوحة المفاتيح بـ `onTabActivate` / `onTabDeactivate` / `onTabClose`.
4. لفّ طلبات القراءة غير المتزامنة بـ `registerAbortController` أو `createRequestGuard`.
5. استخدم `tabDomId('field-name')` لتجنب تكرار DOM IDs عند فتح سجلين متشابهين معاً.
6. أضف الشاشة إلى `componentMap` في `WorkspaceTabHost.vue` فقط بعد التحقق من جميع الخطوات أعلاه.

## 7. إجراء التراجع (Rollback Procedure)

- عطّل `workspaceTabsEnabled` عبر `setWorkspaceTabsEnabled(false)` (بعد حسم أي مسودات مفتوحة).
- يعود التطبيق فوراً إلى مسار العرض الأحادي الحالي دون أي تغييرات في قاعدة البيانات أو الخادم.

## 8. ??????? ??????? ?????? (Corrective Pass 02)

- **???? ?????? ?????? (`TAB-005`):** ????? `Workspace` ?? `erp-backbone/frontend/src/api.ts` ????? ??? ????? `sites: SiteEntry[]` ??? ????? ??? ??? ???? ????? ??? ????? ???? ???? `siteId: null` ?? `App.vue` ??? ????? ???? ?????? ???? ?????. `currentScope` ?? ?????? ?????? ??????? ????? ???????? ??????? ?????? ?? `input.scope` ?????.
- **???? ???? ????????? ??????? (`TAB-009`):** ?????? `WorkspaceTabHost.vue` ????? `v-show` ?? `aria-hidden` ?`inert` ?????? ????????? ??? ??????? ???? **?? ??? ???????? ??? `onActivated`/`onDeactivated` ?? Vue ?????**. ??? ??????? `onTabActivate` / `onTabDeactivate` / `onTabClose` ?`isTabActive` ?`createRequestGuard()` ?? `useTabContext()` ?????? ???????? ???? polling ???????? ???? ????????.
- **????? ??????? ??????? (`TAB-007`):** ????? ?? ??? ????? `instanceId` ?`dirtyRevision` ?`dirtySources` ??? ????? ??????? ??? ????? ?? ????? ?? ????? ??? ??? ?????? ??? ???????? ????? ???????? ?? ????? ??????? ??????.
- **أداة تنسيق التنقل الموحدة (`TAB-008` و`TAB-015`):** نُفّذت `workspaceNavigationCoordinator.ts` (`createWorkspaceNavigationCoordinator`) كمصدر واحد مشترك بين `App.vue` واختبارات `createMemoryHistory`. يلتقط التنسيق `prevKey` قبل أي تغيير، ويتحقق من الصلاحية، وينفّذ `router.push()` قبل تثبيت التبويب النشط، ويعالج الإلغاء/الأخطاء/التحويلات والتزامن عبر `navEpoch`، وينتقل إلى المسار المصرّح به (`getFallbackPath()`) عند إغلاق آخر تبويب.
- **سياسات هوية المسارات غير القياسية (`TAB-012`):** أُضيفت `RouteIdentityPolicy` و`ROUTE_IDENTITY_POLICIES` في `tabIdentity.ts` لتطابق مسارات `main.ts` (مثل `suppliers`, `customers`, `items` عبر `['entry', 'edit']`).
- **عزل مثيل المكوّن عند إعادة الفتح (`TAB-013`):** يربط `WorkspaceTabHost.vue` الحلقة `v-for` بـ `:key="tab.instanceId"` بدلاً من `tab.key`، مع بقاء `tab.key` للهوية المنطقية ومنع التكرار.
- **اعتماد صريح لتوافق الشاشات (`TAB-014`):** يرفض `useWorkspaceTabs.ts` فتح أي شاشة لا تحمل `tabCompatible: true` صراحةً (`incompatible_screen`).
- **حالة الاختبار:** `NOT_VERIFIED` — بانتظار تشغيل `node scripts/test-workspace-tabs.mjs` و`node scripts/check-theme.mjs` و`npm run build` في بيئة WSL2. تظل اختبارات قبول المتصفح (`Browser Acceptance`) بحالة `NOT_VERIFIED`.
