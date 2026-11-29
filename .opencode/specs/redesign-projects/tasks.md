# Implementation Plan: redesign-projects

Mode: строгая последовательность · Tests: mvp у каждой задачи · Tier T2

## Task Dependency Graph

{"waves": [
  {"id": 0, "tasks": ["1", "2"], "dependsOn": []},
  {"id": 1, "tasks": ["3", "4"], "dependsOn": [0]},
  {"id": 2, "tasks": ["5"], "dependsOn": [1]},
  {"id": 3, "tasks": ["6"], "dependsOn": [2]},
  {"id": 4, "tasks": ["7"], "dependsOn": [3]}
 ],
 "after": {"4": ["3"]}
}

План перестраивает `web/src/pages/projects/ProjectsPage.vue` (три адреса одной страницы: индекс `#/projects`, проект `#/projects/<repo>`, карточка спеки `#/projects/<repo>/spec/<name>`) по `requirements.md` (R10.1–R10.5) и `design.md`. Блоки `projects.list`, `overview.specs`, `tasks.rows`, `budget.summary`, расчёт бюджетных ячеек (`budgetCellsOf`, `ProjectsPage.vue:744`) и сервер не меняются (Non-Goal 2).

Зависимости внешние: `redesign-foundation` (`EmptyState`, `BlockError`, токены, `store.blockError`) и `redesign-format` (`compactNum` со словом-единицей, `DASH`). Обе спеки влиты (`5de45c9`, `dbb030a`). От `redesign-money` эта спека не зависит, но **владеет** хуками `data-project-*` и таблицей спек: `redesign-money` убирает со своей страницы `data-specs-table` (его задача 9), а единственный дом таблицы спек — эта страница (`requirements.md`, D-14).

**Факт по базе `8c6207d` (`fact`: `Get-ChildItem web/src/shared/ui -Recurse -File`).** Из оболочки foundation в коде есть `Chip`, `EmptyState`, `BlockError`, `StatusBanner`, `BaseChart`, навигация. Компонентов `Panel`, `KpiCard`, `ChartFrame`, `Segmented`, `TableShell` нет. Эта спека **не заводит новых shared-компонентов**: страница остаётся на своих классах. Сохраняются семейства классов, на которых стоят селекторы существующих тестов: `project-card`, `pc-head`, `pc-name`, `pc-go`, `pc-spend`, `pc-row`, `projects-grid`, `project-head`, `project-title`, `back-link`, `panel`, `panel-head`, `kpi-grid`, `kpi`, `kpi-label`, `kpi-value`, `kpi-sub`, `table-wrap`, `empty-cell`, `spec-card`, `spec-card__facts`, `spec-card__money`, `spec-markers`. Классы `projects__index-head`, `projects__title`, `project-card__*`, `project__*`, `Panel`, `KpiCard`, `TableShell`, `ChartFrame` из `design.md` не создаются.

**Волна 0 — две независимые правки.** Задача 1 — порядок индекса и строка сортировки; файл `ProjectsPage.vue`. Задача 2 — состояние `unavailable` у графика по дням; файл `widgets/money-charts/ProjectChart.vue`. Файлы разные, задачи параллельны.

**Волна 1 — карточка индекса и таблица спек.** Задача 3 — одно главное поле карточки, токены словом. Задача 4 — таблица «Спеки в ledger» в семь колонок и раскрытие строки. Оба в `ProjectsPage.vue` (индекс и страница проекта — разные области одного SFC), поэтому `after`: 4 после 3.

**Волна 2 — карточка спеки.** Задача 5 — три бюджетных значения всегда видны в карточке `#/projects/<repo>/spec/<name>`.

**Волна 3 — пустота и отказ.** Задача 6 — состояния секций страницы по таблице, включая `pending`, неизвестный репо, KPI без блока.

**Волна 4 — приёмка.** Задача 7 — сплошной прогон, чек-лист по таблице состояний.

Весь план идёт одним SFC, поэтому волны здесь — порядок, а не параллельность: независимы только задачи 1 и 2.

### Как таблица состояний ложится на задачи

Таблица «Пустота и отказ по секциям» из `requirements.md` — четыре клетки на секцию (блок не пришёл · кадр `error` · ноль строк · ровно одна строка). Каждая клетка принадлежит ровно одной задаче; задача называет свои клетки в строке «Состояния».

| Секция | Задача | Клетки |
|---|---|---|
| Индекс: сетка | 1 (порядок, ноль и одна карточка) · 6 (не пришёл, `error`) | все четыре |
| Проект: KPI | 6 | не пришёл, `error`; «ноль» — не применимо (четыре фиксированные карточки); «одна» — обычная отрисовка, держит `ProjectsPage.test.ts:225-235` |
| Проект: карточка спеки | 5 (ноль, одна) · 6 (не пришёл, `error`) | все четыре |
| Проект: «Спеки в ledger» | 4 (ноль, одна, семь колонок) · 6 (не пришёл, `error`) | все четыре |
| Проект: «Спеки на диске» | 6 | все четыре (панель скрыта при нуле и без блока; код ошибки — на предыдущей секции) |
| Проект: график по дням | 2 (`unavailable`, ноль, одна) · 6 (передача `tasks.rows` в проп) | все четыре |
| Проект: неизвестный репо в адресе | 6 | не пришёл, `error`; две других — «не применимо» |
| Страница до первого блока (`data-projects-pending`) | 6 | не пришёл, `error` |

### Решения, которые план фиксирует, чтобы исполнитель их не придумывал

- **«Заголовок страницы» (R10.1) приходит из оболочки.** `fact`: `TopBar.vue:39` рисует `h2[data-view-title]` с названием страницы на каждом маршруте, а `App.vue:31` это подтверждает; тесты `app/app.test.ts:347,564,569` читают его. Поэтому страница **не** добавляет второй `h2.projects__title` с тем же словом (два заголовка «Проекты» подряд — шум для читателя с экранным диктором). Над сеткой остаются существующая подпись `p.caption` (`projects.caption`) и новая строка сортировки. Раздел «Архитектура» `design.md` («`h2.projects__title`») приводится в соответствие `architect`.
- **Строка сортировки — `p`, а не кнопка.** `p.projects-sort[data-projects-sort]` с ключом `projects.sortSpend` (ru «По убыванию суммы проекта», en «Descending by project spend»); переключать нечего (R10.1 фиксирует один порядок), `design.md` говорит то же. Порядок: `totalRub` по убыванию, `totalRub === null` в конец, при равенстве `a.repo.localeCompare(b.repo, "ru")`. `fact` (`ProjectsPage.vue:400`): карточка без `totalRub`, но с `costRub` печатает число без «≈», а сортировка по R10.1 ставит её в конец — это принятое следствие, а не дефект.
- **Хуки, которые план переименовывает или не вводит.** `design.md` называет сетку `data-project-grid`; в коде и в тестах она — `data-projects-grid` (`ProjectsPage.vue:33`; `ProjectsPage.test.ts:182,212,375,385,407`), поэтому **сохраняется `data-projects-grid`**. Новые хуки: `data-project-card` на каждой карточке индекса (`rg -F "data-project-card" web/src` — 0), `data-projects-sort` на строке сортировки, `data-spec-budget="total|conductor|credits"` в карточке спеки. Карточка спеки **не** переиспользует `data-budget-total|conductor|credits|loop`: эти имена принадлежат раскрытию строки таблицы (задача 4), и `wrapper.find("[data-budget-total]")` не должен находить карточку первой. `spec-row`, `spec-row__detail`, `projects-sort`, `data-spec-budget` свободны (`rg -F` по `web/src` — 0).
- **Главная цифра карточки — существующий `.pc-spend`.** `.pc-spend` печатает `≈ moneyCell(item.totalRub) ₽` (`ProjectsPage.vue:398,45`; тест `:189` держит `"≈ 10,06 ₽"`), как требует R10.2; отдельный `project-card__figure` не вводится. Остальные строки `.pc-row` — вторичные: задачи, ₽ за слитую, цена известна, «вне задач», спеки и токены; `design.md` рисует четыре из них, `requirements.md` (R10.2) называет все шесть — побеждает `requirements.md`.
- **Единица токенов — слово из `compactNum`.** `fact`: `shared/lib/format.ts:183-191` печатает «млрд», «млн», «тыс.» с U+00A0; вызовы на карточке и в таблице — `ProjectsPage.vue:58,118,197`; ожидание `"25,9\u00a0тыс."` уже стоит в `ProjectsPage.test.ts:200,350` (его вывод держит `redesign-format`). Этой спеке остаётся доказать, что на карточке нет суффикса `M`/`k`.
- **Таблица спек остаётся здесь**, семь колонок (`ProjectsPage.vue:146-151,157` — семь заголовков), три бюджетных уходят в раскрытие строки и в карточку спеки. Раскрытие — мгновенная смена `v-if`, без анимации высоты (`design.md`, «Движение»).
- **Каталог.** Единственный новый ключ — `projects.sortSpend`, он пишется в каталог слайса страницы `web/src/pages/projects/i18n/ru.json` и `en.json`, не в `legacy.*.json`. `fact`: `app/i18n-register.ts` регистрирует файлы по пути (`pages` < `shared` < `widgets`) и позднее значение побеждает; ключ, объявленный дважды, молча уступает `legacy`. `projects.colCredits` уже есть в слайсе (`pages/projects/i18n/ru.json:6`, «кредиты»; en — «credits»). **`chart.unavailable` не объявляется**: `fact` (`rg -F '"chart.unavailable"' web/src -g '*.json'`) — он уже стоит в `shared/i18n/legacy.ru.json:431` и `legacy.en.json:429` (его использует `OverviewPage.vue:131-162`); эта спека его только цитирует. `architect` сверяет: `redesign-money` (его задача 4) тоже собирается его «заводить» — второе объявление в тех же файлах дало бы дубль ключа JSON.
- **Тесты форматов (`25,9 тыс.`) не переписываются**: их вывод держит `redesign-format`. Строки `ProjectsPage.test.ts:239-313`, где стоят бюджетные ячейки, — эта спека.
- **Устаревшие цветовые классы вне объёма.** `fact`: в `app/styles/*.css` нет правил `.chip-*` (оттенки заданы только `.chip[data-tone]`), а страница по-прежнему печатает `spec-marker` и т. п.; эта спека их не переписывает.

Правила для исполнителей: Docker, `orca-orch`, самопроверка и самогейт запрещены; `exactNum` и форматтеры `shared/lib` не меняются; `MoneyPage.test.ts` и `MoneyPage.vue` не трогаются.

## Tasks

- [ ] 1. Индекс: порядок по `totalRub`, строка сортировки, `data-project-card`
  - Файлы: `web/src/pages/projects/ProjectsPage.vue` (интерфейс `ProjectCard` `:350-360`, `projectCards` `:422-455`, шаблон индекса `:29-63`, `<style scoped>`), `web/src/pages/projects/i18n/ru.json`, `en.json` (один новый ключ), `web/src/pages/projects/ProjectsPage.test.ts`.
  - Что сделать: в `ProjectCard` добавить поле `totalRub: number | null` (значение `asNumber(item["totalRub"])`); `projectCards` возвращает карточки, отсортированные по правилу из раздела «Решения» (убывание `totalRub`, `null` в конец, равенство — `localeCompare(..., "ru")`); сортируется только индексный список, `projects` и `project` (поиск по `repo`) остаются в порядке полезной нагрузки. Над сеткой, рядом с существующей `p.caption`, — `p.projects-sort[data-projects-sort]` с `t("projects.sortSpend")`. Каждый `RouterLink.project-card` получает `data-project-card`. Ключ `projects.sortSpend` — в оба каталога слайса. Второго `h2` нет (см. «Решения»).
  - Контракт: порядок — тот же `item.totalRub`, который печатает `.pc-spend`; `data-projects-grid` и `data-projects-index` не переименовываются; ссылка карточки — `#/projects/<repo>` с `encodeURIComponent(repo)` (`cardHref`, `:458-460`); строка сортировки — элемент `p`, не `button`.
  - Состояния (индекс: сетка): ноль проектов → существующий `p.empty-cell` `projects.empty` и ни сетки, ни строки сортировки; одна карточка → сетка из одной карточки (`auto-fill`, не `auto-fit`: карточка не растягивается), строка сортировки остаётся; клетки «не пришёл» и `error` принадлежат задаче 6.
  - Владеющие тесты: `ProjectsPage.test.ts:179-204` (одна карточка golden, `.pc-spend` `"≈ 10,06 ₽"`) проходит без правок и получает `[data-project-card]`; `:206-215` (ноль проектов) без правок; новые кейсы на синтетической копии golden с тремя проектами: порядок по убыванию `totalRub`, проект с `totalRub: null` последний, два проекта с равным `totalRub` встают по имени; `[data-projects-sort]` — элемент `p` с текстом `projects.sortSpend`.
  - Приёмка: `npx vitest run src/pages/projects` зелёный; `rg "\"projects\.sortSpend\"" web/src/pages/projects/i18n` — ровно 2 совпадения (ru, en).
  - _Type: ui_
  - _Requirements: 10.1_
  - _Tests: mvp_

- [ ] 2. График по дням: состояние `unavailable` и передача отказа
  - Файлы: `web/src/widgets/money-charts/ProjectChart.vue` (`ProjectChartProps` `:46-56`, `chartState` `:87`, шаблон `:16-33`), `web/src/pages/projects/ProjectsPage.test.ts` (кейсы про `[data-widget="money-project"]`).
  - Что сделать: в `ProjectChartProps` — необязательный `unavailable?: boolean` (по умолчанию `false`); `chartState` возвращает `"unavailable"`, когда он `true`, иначе прежнее `empty`/`ok`; в `BaseChart` передаётся `:unavailable-text="t('chart.unavailable')"` (ключ существует, см. «Решения», не объявляется). Страница передаёт проп в задаче 6. Состояния `empty` (текст `projects.chartEmpty`) и `ok` не меняются; при `unavailable` заголовок панели остаётся, подпись `data-project-caption` и заметка `data-project-note` не рисуются.
  - Контракт: виджет по-прежнему не читает хранилище; `chart.unavailable` в каталогах не добавляется; `ProjectChartProps` не получает обязательных полей.
  - Состояния (график по дням): блок `tasks.rows` не пришёл → `.empty-state--empty` с `projects.chartEmpty` (так сегодня, `:98`); кадр `error` → `.empty-state--unavailable` с `chart.unavailable`; ноль дней → `projects.chartEmpty`; один день → один столбик. Передачу отказа делает задача 6; здесь — само состояние виджета.
  - Владеющие тесты: `ProjectsPage.test.ts:275-291` и `:316-330` (`[data-widget="money-project"] .empty-state--empty`, `projects.chartEmpty`) без правок; новый кейс на монтировании `ProjectChart` с `unavailable: true`: `.empty-state--unavailable`, текст равен `chart.unavailable`, `[data-project-caption]` отсутствует.
  - Приёмка: `npx vitest run src/pages/projects src/widgets/money-charts` зелёный; `rg "chart.unavailable" web/src/widgets/money-charts` — одно вхождение (чтение), в `web/src/shared/i18n` по-прежнему ровно 2.
  - _Type: ui_
  - _Requirements: 10.4_
  - _Tests: mvp_

- [ ] 3. Карточка индекса: одно главное поле, остальное вторично, токены словом
  - Файлы: `web/src/pages/projects/ProjectsPage.vue` (карточка `:34-60`, `<style scoped>`: правила `.project-card`, `.pc-spend`, `.pc-row`), `web/src/pages/projects/ProjectsPage.test.ts`.
  - Что сделать: `.pc-spend` — единственное число крупного кегля (`font-size: var(--type-figure-lg-size); line-height: var(--type-figure-lg-line)`, шрифт mono); `.pc-row` — `font-size: var(--type-small-size)`, подпись `--muted`; шесть строк R10.2 (задачи, ₽ за слитую, цена известна, «вне задач», спеки, токены) остаются, порядок и тексты не меняются. Подписи у главной цифры нет (`projects.total` на карточке не печатается), расшифровка слагаемых остаётся в `title` (`spendTitle`). Токены остаются через `compactNum` (`:58`).
  - Контракт: в карточке ровно один `.pc-spend`; вторичные значения не имеют крупного кегля; на карточке нет суффиксов `M` и `k` у токенов — только «млрд», «млн», «тыс.» или целое; `cardSpend` (`:385-402`) и `spendTitle` не меняются.
  - Состояния (карточка): `totalRub === null` и нет `costRub` → `.pc-spend` печатает `DASH`, строки карточки живут; остальные клетки таблицы состояний индекса — задачи 1 и 6.
  - Владеющие тесты: `ProjectsPage.test.ts:179-204` (главная цифра `"≈ 10,06 ₽"`, `"25,9\u00a0тыс."`, `title` карточки) проходит без правок; новые кейсы: у карточки один `.pc-spend`, остальные числа лежат в `.pc-row`; на синтетическом проекте с `tokens: 5296300000` карточка содержит «млрд» и не совпадает с `/\d[kM]\b/`.
  - Приёмка: `npx vitest run src/pages/projects` зелёный; скриншот индекса на 1440 px приложен к отчёту (jsdom размеров не считает): главная цифра — единственная крупная на карточке.
  - _Type: ui_
  - _Requirements: 10.2, 10.3_
  - _Tests: mvp_

- [ ] 4. «Спеки в ledger»: семь колонок и раскрытие строки с тремя бюджетными значениями
  - Файлы: `web/src/pages/projects/ProjectsPage.vue` (панель `:137-203`, `budgetColumns` `:807`, `specRows` `:809-856`, `<style scoped>`), `web/src/pages/projects/ProjectsPage.test.ts`.
  - Что сделать: в `thead` остаются семь заголовков (`:146-151` и `:157`: «Спека», «Задач», «Слито», «С ценой», «Потрачено, ₽», «₽ за слитую», «Токены»); блоки `v-if="budgetColumns"` (`:152-156`, `:170-196`) удаляются из строки. Строка `tr.spec-row` получает `tabindex="0"`, `:aria-expanded`, переключение по клику, `Enter` и `Space` (множество раскрытых имён в локальном `ref`); сразу под ней, только когда раскрыто и `row.budget !== null`, — `tr.spec-row__detail` с `td colspan="7"`, внутри три подписанных значения: `projects.colFullPrice` (`data-budget-total`, `title` = `row.budget.totalTitle`), `projects.colConductor` (`data-budget-conductor`, значок цикла `data-budget-loop` со `loopTitle` — `loopBadgeText`), `projects.colCredits` (`data-budget-credits`); значения и `title` берутся из `row.budget` без изменений (`budgetCellsOf`, `:744`). Панель «Спеки на диске» остаётся под таблицей спек, график — под ней (порядок уже такой, `:137` → `:205` → `:245`). Раскрытие — мгновенная смена `v-if`, без анимации высоты.
  - Контракт: `[data-project-specs] thead th` длиной ровно 7; закрытая строка не содержит ни одного `data-budget-*`; без блока `budget.summary` (все `row.budget === null`) раскрытия нет и `aria-expanded` не рисуется; `data-project-specs`, `data-project-specs-count`, `data-project-specs-disk`, `data-project-specs-disk-count` не переименовываются.
  - Состояния («Спеки в ledger»): ноль строк → `p.empty-cell` `projects.specsEmpty` (существующий), таблицы нет; одна строка → одна строка таблицы с семью ячейками и раскрытием; клетки «не пришёл» и `error` принадлежат задаче 6.
  - Владеющие тесты: `ProjectsPage.test.ts:239-246` (`data-project-specs-count`, первая строка) без правок; `:294-313` («prices a spec from budget.summary») — утверждения про `[data-budget-total]`, `[data-budget-conductor]`, `[data-budget-loop]`, `[data-budget-credits]` переезжают на раскрытую строку (клик по `tr.spec-row`, затем `.spec-row__detail`), числа и `title` остаются байт-в-байт, утверждение `bare` (без `budget.summary` — `[data-budget-total]` отсутствует) остаётся; новые кейсы: семь `<th>`; закрытая строка без `data-budget-*`, после клика — три значения; `Enter` раскрывает; «Спеки на диске» следует за ledger-таблицей (`compareDocumentPosition`).
  - Приёмка: `npx vitest run src/pages/projects` зелёный; `rg "budgetColumns" web/src/pages/projects` — 0 совпадений (имя заменено на `hasBudget`).
  - _Type: ui_
  - _Requirements: 10.4_
  - _Tests: mvp_

- [ ] 5. Карточка спеки: три бюджетных значения всегда видны
  - Файлы: `web/src/pages/projects/ProjectsPage.vue` (интерфейс `SpecCard` и `specCard` `:496-567`, шаблон `:74-124`, `budgetItems` `:722`, `<style scoped>`), `web/src/pages/projects/ProjectsPage.test.ts`.
  - Что сделать: `specCard` получает `budget: SpecBudgetCells | null` (через `budgetKey(repo, name)` и `budgetCellsOf`, как у строки таблицы); в шаблоне под `.spec-card__money` — три пары «подпись — значение»: полная цена ≈, кондуктор, кредиты, с хуками `data-spec-budget="total|conductor|credits"` и теми же `title`, что у раскрытия строки. Карточка показывает их без клика: она и есть «раскрытие по умолчанию» для одной спеки. Факты (прогресс, режим, изменена) и таблица `.spec-card__money` с задачами/слито/с ценой/потрачено/токены не меняются.
  - Контракт: при `budget === null` (блок `budget.summary` не пришёл или спеки нет в нём) три пары не рисуются, факты остаются; значения — те же, что в раскрытии строки той же спеки; хуки `data-budget-*` в карточке не используются.
  - Состояния (карточка спеки): ноль строк (спеки нет на диске) → `projects.specNotFound` («Спека «{name}» не найдена в этом проекте»), существующее поведение; одна → обычная карточка с тремя значениями; клетки «не пришёл» и `error` принадлежат задаче 6.
  - Владеющие тесты: `ProjectsPage.test.ts:339-350` (`[data-spec-card]`, `data-spec-card-name`, `.spec-card__money`, `"25,9\u00a0тыс."`) без правок; `:358-365` (спека не найдена) без правок; новый кейс: при пришедшем `budget.summary` в `[data-spec-card]` есть три `[data-spec-budget]` с теми же числами, что в `[data-budget-total|conductor|credits]` раскрытой строки; без `budget.summary` их нет.
  - Приёмка: `npx vitest run src/pages/projects` зелёный; `rg "data-budget-" web/src/pages/projects/ProjectsPage.vue` — вхождения только в раскрытии строки (задача 4).
  - _Type: ui_
  - _Requirements: 10.4_
  - _Tests: mvp_

- [ ] 6. Пустота и отказ по секциям: `pending`, `error`, KPI без блока, неизвестный репо
  - Файлы: `web/src/pages/projects/ProjectsPage.vue` (`pending` `:319`, шаблон `:24-253`, `kpiCards` `:600`), `web/src/pages/projects/ProjectsPage.test.ts`.
  - Что сделать: ошибка блока читается как `store.blockError(id)?.code ?? null` (так `OverviewPage.vue:249-251`) для `projects.list`, `overview.specs`, `tasks.rows`, `budget.summary`; код печатается в `BlockError :code` (слот по умолчанию — сам код, нового ключа нет). (а) `pending = !projectsCarried && blockError("projects.list") === null && repoName === ""`: «Читаем доску…» показывается только на индексе — детальный адрес при отсутствующем блоке рисует свою страницу в `DASH`, а не ждёт, и `error` не оставляет страницу на «Читаем доску…». (б) Индекс: блок не пришёл или `error` → под `data-projects-pending` (когда он есть) или вместо него — `p.empty-cell` `projects.empty`; при `error` ещё `BlockError`. (в) Детальный адрес — отдельный признак `isDetail = repoName !== "" && (project !== null || (!projectsCarried && blockError("projects.list") === null))`: найденный проект держит деталь и при пришедшем блоке, а без блока и без `error` детальный адрес всё равно рисуется — `data-project-kpis` с четырьмя карточками `data-status="unknown"` и `DASH` в значении; при `error` — то же + `BlockError`. Индексом страница остаётся ровно в одном случае — `repoName === ""`. (г) «Спеки в ledger»: ошибка `projects.list` или `budget.summary` → `BlockError` под заголовком панели (`.empty-cell` `projects.specsEmpty` остаётся, когда нет строк). (д) «Спеки на диске»: панель скрыта при нуле строк и без `overview.specs` (`v-if="diskRows.length"`, `:205`, нулевой счётчик не печатается); при `error` блока `overview.specs` код печатается `BlockError` внутри панели «Спеки в ledger», то есть «на предыдущей секции». (е) График: `:unavailable="blockError('tasks.rows') !== null"` (проп из задачи 2). (ж) Карточка спеки: `BlockError` для первого отказавшего из `projects.list`, `overview.specs`, `budget.summary`. (з) Неизвестный репо: существующие `data-projects-missing` и `projects.missing` остаются, все карточки на экране; при `error` блока `projects.list` — то же + `BlockError`.
  - Контракт: `pending` и `data-projects-pending` сохраняются с текстом `page.projects.pending`; `data-project-detail`, `data-project-title`, `data-project-meta`, `data-spec-card` не переименовываются; новых id блоков нет (`PROJECTS_BLOCKS`, `pages/projects/index.ts`, не меняется).
  - Состояния: см. таблицу «Как таблица состояний ложится на задачи» — здесь клетки «не пришёл» и `error` всех секций страницы и «неизвестный репо»; ноль и одна строка принадлежат задачам 1, 3, 4, 5 (клетка «одна строка» у индекса — `ProjectsPage.test.ts:179`).
  - Владеющие тесты: `ProjectsPage.test.ts:367-378` (`data-projects-missing`, все карточки на месте), `:381-409` (`data-projects-pending`, нет `data-projects-grid` — на индексе, `/projects`) без правок; `:316-330` (`tasks.rows` не пришёл: график `empty`, KPI, диск) без правок; новые кейсы с `store.applyError({type:"error", block, code, message})`: `projects.list` + индекс → `.empty-cell` `projects.empty` и `[data-block-error]` с кодом, без `data-projects-pending`; `projects.list` не пришёл + адрес `/projects/demo-showcase` → `[data-project-kpis]` с четырьмя `.kpi[data-status="unknown"]`; `tasks.rows` `error` → `[data-widget="money-project"] .empty-state--unavailable`; `budget.summary` `error` → `[data-spec-card] [data-block-error]`.
  - Приёмка: `npx vitest run src/pages/projects` зелёный; `rg "data-block-error|BlockError" web/src/pages/projects/ProjectsPage.vue` — вхождения в каждой из секций (а)–(з).
  - _Type: ui_
  - _Requirements: 10.1, 10.4, 10.5_
  - _Tests: mvp_

- [ ] 7. Приёмка страницы: сплошной прогон, чек-лист состояний
  - Файлы: отчёт задачи; правки — только найденные расхождения в `ProjectsPage.vue`, `ProjectChart.vue` и их тестах.
  - Что сделать: прогнать `npx vitest run` в `web/` целиком (красный тест сначала проверяется в worktree и на базе; форматтеры меняет `redesign-format`); пройти по таблице «Пустота и отказ по секциям» строкой на клетку; снять `/projects`, `/projects/<repo>`, `/projects/<repo>/spec/<name>` на 1440 и 390 px: сортировка видна, у карточки одна крупная цифра, таблица спек — семь колонок без горизонтальной прокрутки на 1440, три значения в раскрытии и в карточке спеки; проверить, что `data-specs-table` на этой странице не появился.
  - Контракт: `PROJECTS_BLOCKS` не изменился; единственный новый ключ — `projects.sortSpend`, он есть в обоих каталогах слайса; `chart.unavailable` по-прежнему ровно в двух файлах `legacy`; `MoneyPage.*` не тронуты.
  - Владеющие тесты: весь набор `web/`; `ProjectsPage.test.ts:367-385` (пустой индекс, неизвестный репо, `pending`) остаются зелёными.
  - Приёмка: `npx vitest run` зелёный; `rg "data-specs-table" web/src/pages/projects` — 0 совпадений; сетка четырёх KPI проекта (`kpi-grid kpi-grid-4`, `ProjectsPage.vue:126`) не входит в эту спеку и не меняется; чек-лист по клеткам приложен к отчёту построчно; расхождений не осталось.
  - _Type: ui_
  - _Requirements: 10.1, 10.4, 10.5_
  - _Tests: mvp_
