# Requirements: redesign-projects

Scope: Страницы `#/projects`, `#/projects/<repo>`, `#/projects/<repo>/spec/<name>`: индекс с заголовком и видимой сортировкой, ранжированная карточка, таблица «Спеки в ledger» не более 7 колонок.

Tests: mvp — решение владельца (D-18): существующие DOM/`data-*`-тесты, названные ниже, обновляются там, где меняется структура; новых фаззинг-тестов и golden-файлов нет.

Parent: `.opencode/specs/redesign-ui/requirements.md` — общая декомпозиция (инвентарь, W-n, D-n, глоссарий, целевая структура). Формулировки требований ниже скопированы из родителя дословно; при расхождении побеждает этот файл.

Depends on: `redesign-foundation`, `redesign-format` (слово-единица у токенов).

Gate: `spec-check` (Flash).

Data impact: none. Спека меняет разметку `web/src/pages/projects/ProjectsPage.vue`; `projects.list`, `overview.specs`, `tasks.rows`, `budget.summary` и сервер не меняются.

## Контекст

Метки достоверности те же, что в родителе: `fact` (увидено на странице `http://127.0.0.1:8787/` 28.11.2026 или прочитано в коде с `файл:строка`), `inference`, `assumption`.

### Слабые места, которые закрывает эта спека

| W-n | Куда | Чем закрывается |
|---|---|---|
| W-30 | Requirement 10.1 | заголовок + видимый порядок сортировки |
| W-31 | Requirement 10.2 | одно главное поле карточки |
| W-32 | Requirement 10.4 | ≤ 7 колонок, три в раскрытие |
| W-20 | Requirement 15.1, 15.2, 15.3, 10.3 | локаль, единый вид, слово-единица у токенов |

Наблюдения (дословно из §2 родителя; формат: маршрут · блок · наблюдение · метка):

- **W-30** — индекс · 44 карточки в одной сетке: нет `section`, нет группировки, нет поиска/сортировки, одна подпись-абзац; порядок и критерий сортировки в UI не объяснены · fact (44 карточки, 0 `section`), assumption (отсутствие сортировки: интерфейс её не содержит, порядок данных не проверялся)
- **W-31** — карточка проекта · Каждая карточка — шесть строк (имя, ≈ сумма, задачи, ₽ за слитую, цена известна, вне задач, спек, токены) без визуального ранга; «≈ 3610.34 ₽» и «11.35 ₽ вне задач» одного веса · fact
- **W-32** — страница проекта · Таблица спек в ledger — 10 колонок (3 из них только при наличии `budgetColumns`), плюс таблица спек на диске: две таблицы по спекам на одной странице; 10 колонок в 1 390 px читаются плохо · fact (код: `ProjectsPage.vue:124-135`, `:807`), assumption (визуальная перегруженность: не снимал)
- **W-20** — форматирование чисел · `shared/lib/format.ts:67,87,94,109`: `toFixed`, без разделителя тысяч, десятичная точка в русском интерфейсе; в KPI единица прижата к числу («37207.71₽»), в тексте — с пробелом («37207.71 ₽»); токены «5296.30M» на карточке проекта без слова-единицы; на `overview`, `money`, `projects` одна и та же конвенция · fact

### Решения владельца, на которые она опирается

| ID | Решение | Где в документе |
|---|---|---|
| D-9 | `ru-RU`, «₽» после неразрывного пробела, компактные токены словом; технические таблицы в той же локали | Requirement 15.1-15.3 |
| D-14 | Таблица спек остаётся на `#/projects`; `#/money` держит сводку и ссылку | Requirement 9 |

## Страница → секция → блок реестра

**`#/projects` и `#/projects/:repo` — Проекты**

| Секция | id блока(ов) | Виджет / что рисует |
|---|---|---|
| Индекс: карточки | `projects.list` | `summary.projects` → 44 карточки |
| Проект: KPI | `projects.list` | `summary.projects` по `repo` |
| Проект: карточка спеки | `projects.list`, `budget.summary` | `summary.specs` (строка по имени спеки, `ProjectsPage.vue:527`) + три бюджетные ячейки (полная цена, кондуктор, кредиты), которые по Requirement 10.4 уходят из таблицы в карточку/раскрытие (`summary.specBudget.items`, `:725`) |
| Проект: «Спеки в ledger» | `projects.list`, `budget.summary`, `tasks.rows` | `summary.specs` + три бюджетных ячейки (`:725`) + строки `ledger` этого репо (`:897`) |
| Проект: «Спеки на диске» | `overview.specs` | `summary.specsOnDisk.items` (`:407`) |
| Проект: график по дням | `tasks.rows` | `ProjectChart` по строкам `ledger` выбранного репо |

## Требования

### Requirement 10: Индекс проектов с порядком и иерархией

**User Story:** как владелец, я хочу найти нужный из 44 проектов без прокрутки всей сетки.

#### Acceptance Criteria

1. WHEN индекс отображается THE у него SHALL быть заголовок страницы и видимый пользователю порядок сортировки (закрывает W-30). Порядок — **по убыванию значения, которое карточка печатает как «≈ сумма»**: функция `cardSpend` (`ProjectsPage.vue:385-402`) читает `item.totalRub`, и сортировка SHALL идти по тому же `item.totalRub`; WHERE `totalRub === null` THE карточка идёт в конец. При равенстве — по имени репо через `a.localeCompare(b, "ru")` (порядок **зависит от локали**, и это принято: имена репозиториев латинские, `ru` сортирует их по кодовой точке, что совпадает с сегодняшним порядком сервера). Надпись над сеткой — новый ключ `projects.sortSpend` (ru «По убыванию суммы проекта», en «Descending by project spend»). Сегодня порядок — порядок `summary.projects` как его отдал сервер (`ProjectsPage.vue:362-370`, «in the payload's own order»), сортировки в UI нет (`assumption` в W-30).
2. WHEN отображается карточка THE одно поле SHALL быть главным, остальные — вторичными по размеру и контрасту (закрывает W-31). Главное поле — **`item.totalRub`**, то же поле, по которому идёт сортировка (10.1) и которое `cardSpend` печатает в строке `.pc-spend` (`ProjectsPage.vue:398`); задачи, ₽ за слитую, цена известна, вне задач, спеки и токены — вторичные строки `.pc-row`.
3. WHEN токены показываются на карточке THE единица SHALL быть словом, а не суффиксом `M` (закрывает W-20 в части токенов): `compactNum` из `redesign-format` (Requirement 15.1, ветка «млн»/«млрд»/«тыс.»); вызовы `compactNum` — `ProjectsPage.vue:58,118,197`, ожидание `25.9k` в тесте меняет `redesign-format`.
4. WHEN открыта страница проекта THE таблица «Спеки в ledger» SHALL иметь ровно **7 колонок**: «Спека» (`projects.colSpec`), «Задач» (`money.colTasks`), «Слито» (`money.colMerged`), «С ценой» (`money.colPricedShort`), «Потрачено, ₽» (`projects.colSpent`), «₽ за слитую» (`money.colPerMergeShort`), «Токены» (`money.colTokensShort`). Три бюджетные — «полная цена ≈» (`projects.colFullPrice`), «кондуктор» (`projects.colConductor`), «кредиты» (`projects.colCredits` — ключ **существует** в `web/src/pages/projects/i18n/ru.json` со значением «кредиты» и в `en.json` со «credits»; в `shared/i18n/legacy.ru.json` его нет, потому что ключ принадлежит слайсу страницы) — SHALL уйти в раскрытие строки или в карточку спеки (закрывает W-32; сегодня колонок 10, из них 3 за `v-if="budgetColumns"`, `ProjectsPage.vue:146-158,807`). Итог: `<th>` из строк `ProjectsPage.vue:146,147,148,149,150,151,157` — семь заголовков.
5. WHEN проект не найден в ledger THE страница SHALL показывать пустое состояние по Requirement 17 с именем запрошенного репо (сегодня `data-projects-missing`, `ProjectsPage.test.ts:367-378`) и оставлять все карточки на экране.

## Пустота и отказ по секциям

Правило — `redesign-foundation` Requirement 17 (критерии 1, 3, 4). Сигналы: `store.has([id])` и `store.blockError(id)` (`store.ts:224-226,217-221`). Блоки страницы: `projects.list`, `overview.specs`, `tasks.rows`, `budget.summary`.

| Секция | Блок не пришёл | Кадр `error` | Ноль строк | Ровно одна строка |
|---|---|---|---|---|
| Индекс: сетка | `.empty-cell` с `projects.empty` («Проектов в ledger пока нет.», `ProjectsPage.vue:62`) — при `pending` выше стоит `data-projects-pending` (`ProjectsPage.test.ts:382-385`) | `.empty-cell` + `data-block-error` с кодом | тот же `projects.empty` — и есть ноль проектов | одна карточка; сегодняшний golden именно такой (`ProjectsPage.test.ts:376`) |
| Проект: KPI | четыре карточки с `DASH`, `data-project-kpis` остаётся | `DASH` + `data-block-error` | не применимо — четыре фиксированные карточки | обычная отрисовка |
| Проект: карточка спеки | блока нет — карточка скрыта (`v-if="specName"`, `ProjectsPage.vue:74`) | карточка есть + `data-block-error` | `projects.specNotFound` («Спека «{name}» не найдена в этом проекте», `:123`) | обычная карточка |
| Проект: «Спеки в ledger» | `.empty-cell` с `projects.specsEmpty` (`ProjectsPage.vue:202`) | `.empty-cell` + `data-block-error` | та же фраза; строк — ноль | одна строка таблицы (число колонок — Requirement 10.4) |
| Проект: «Спеки на диске» | панель скрыта (`v-if="diskRows.length"`, `:205`) | скрыта + `data-block-error` на предыдущей секции | скрыта (нулевой счётчик не печатается) | одна строка таблицы |
| Проект: график по дням | `.empty-state--empty` с `projects.chartEmpty` («В этом проекте нет задач с датой.», `ProjectChart.vue:98`) | `.empty-state--unavailable` с `chart.unavailable` (ключ вводит `redesign-money`; здесь цитируется) | тот же `projects.chartEmpty` | один столбик рисуется |
| Проект: неизвестный репо в адресе | `data-projects-missing` + `projects.missing` (`ProjectsPage.test.ts:371-373`) | то же + `data-block-error` | не применимо | не применимо |

Новых ключей эта спека не вводит, кроме `projects.sortSpend` (Requirement 10.1) — в оба каталога.

## Owner-тесты, которые эта спека ломает или обновляет

| Тест | Что держит | Какое требование ломает |
|---|---|---|
| `web/src/pages/projects/ProjectsPage.test.ts` (хуки `data-project-*`, `data-project-specs`, `data-project-specs-disk`, `data-budget-*`) | индекс, страница проекта, карточка спеки, таблица спек, график | Requirements 10.1-10.5; ожидания `25.9k` на `:200,:350` меняет `redesign-format` (Requirement 15.4), страница ребейзится на неё. `data-specs-table` **не принадлежит этой спеке**: этот хук стоит только в `MoneyPage.test.ts:230,266,320`, а `ProjectsPage.test.ts` его не упоминает — владелец `redesign-money` |
| `web/src/pages/projects/ProjectsPage.test.ts:239-305` | `data-project-specs`, `data-budget-total` и `title` бюджетной ячейки | Requirement 10.4: бюджетные ячейки уходят из таблицы в раскрытие/карточку — эти ожидания переезжают вместе с ними, остаются на тех же хуках |
| `web/src/pages/projects/ProjectsPage.test.ts:367-385` | пустой индекс, неизвестный репо, `pending` | Requirements 10.1, 10.5 |

`web/src/pages/money/MoneyPage.test.ts` эта спека **не трогает**: хуки `data-money-*` и `data-specs-table` на `/money` принадлежат `redesign-money`, а форматирование чисел здесь идёт через замороженный `compactNum` (`redesign-format`). Строки `:189-350` файла `ProjectsPage.test.ts`, где стоят `25.9k`, правит `redesign-format` (Requirement 15.4); строки `:239-305` с бюджетными ячейками — эта спека.

## Non-Goals

1. Сводка спек на `/money`: `redesign-money`.
2. Расчёт бюджетных колонок (`budget.summary`): не меняется; три колонки лишь переезжают в карточку или раскрытие.
3. Новые поля у проектов (поиск по полям, фильтры): не вводятся; сортировка — только видимый порядок и его переключение, если `design.md` его оправдает.
