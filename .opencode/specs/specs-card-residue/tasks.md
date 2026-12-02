# Implementation Plan: specs-card-residue

Mode: stabilize

_Tests: mvp_

## Overview

Две задачи, две волны. Обе — `ui` и обе против отгруженной поверхности: `#/specs` с блоком `specs.in-flight` живёт в дереве с 01.12.2026 (`88e80b5`, мерж `04f406c`), и здесь не перестраивается ничего, кроме трёх остатков.

Порядок задан файлами, а не вкусом: обе задачи правят `model/cards.ts`, `SpecsInFlight.vue`, оба каталога и `cards.test.ts`, поэтому идут последовательно, а не параллельно. Задача 1 — карточка (строка воркера, подпись зависания), задача 2 — переходы и фильтр на странице журнала.

Не входит ни в одну задачу: `harness/**` и форма `summary.specsInFlight` (владелец — `sif-block`, D-16), роутер и `web/src/shared/**`, второй фильтр, второй таймер, стоимость вызова (Non-Goals 1-6).

## Tasks

- [x] 1. Карточка: строка воркера, строка простоя, зависание своей подписью
  - Файлы: `web/src/widgets/specs-in-flight/model/cards.ts`, `web/src/widgets/specs-in-flight/SpecsInFlight.vue`, `web/src/widgets/specs-in-flight/i18n/ru.json`, `web/src/widgets/specs-in-flight/i18n/en.json`, `web/src/widgets/specs-in-flight/model/cards.test.ts`, `web/src/pages/specs/SpecsPage.test.ts`.
  - Шаг 1. `CardView` (`model/cards.ts:86-111`) получает три поля: `workerLine: string`, `stalled: boolean`, `stuck: string | null`. `cardOf` (`:436-471`) собирает первые два из `card["worker"]` и `card["idle"]`, третье — существующим `stuckLine(card["stuck"])` (`:311-318`): функция уже есть, её результат просто перестаёт уезжать в точки.
  - Шаг 2. Строка воркера (R1.1-R1.3, D-1, D-2). Части по порядку: `agent`, `role`, `runtime`, `model` (`text()` как есть), затем `t("sif.card.task", {n})` при `taskNum != null`, затем `t("sif.card.running", {m})` либо `t("sif.card.minutesMissing")` при `minutes == null`, последней — `t("sif.card.others", {k})` при `others > 0`. Пустые части отбрасываются, склейка — `" \u00b7 "`. Если после отбрасывания пустых осталась только часть про минуты, строка начинается с `t("sif.card.workerUnknown")` (см. краевые случаи в `design.md`). Все четыре идентичности пусты и `minutes` нет — строка равна `t("sif.card.workerUnknown")`.
  - Шаг 3. Строка простоя (R1.3-R1.4). `worker == null`: `idle.minutes == null` → `t("sif.card.idleMissing")`, иначе `t("sif.card.idle", {m})`; `stalled = idle.idle === true`. При `worker != null` строка простоя не собирается вовсе, а `stalled` принудительно `false` — флаг в данных не разрешение назвать работающую спеку простаивающей (D-2).
  - Шаг 4. Зависание переезжает на карточку (R2.1-R2.3, D-3). `MarkView.stuck` удаляется из интерфейса (`:77-78`), `markOf` теряет третий аргумент и строку `const hang = state === "blocked" ? stuck : null` (`:344`, `:351`), `fallbackMarks` — тоже (`:387,406`), `label` точки перестаёт включать `hang` (`:353`), `cardOf` перестаёт передавать `stuck` в `rows.map` (`:449`). `SpecsInFlight.vue:113` (строка `mark.stuck` в подсказке) удаляется.
  - Шаг 5. Разметка карточки (R1.7, R2.1). В `.sif-row`, после `.sif-row__spec` и до `.sif-row__line`, новый блок `.sif-row__state` с тремя элементами: `data-sif-worker` (строка воркера или простоя), `data-sif-stalled` (печатается только при `stalled`, текст `t("sif.card.stalled")`), `data-sif-stuck` (печатается только при `stuck != null`, текст — готовое значение `card.stuck`, классом `--warn` по образцу `.sif-tip__line--warn`). Обе подписи — обычный текст, не `title`: их надо читать, а не находить курсором. Стили — в `<style scoped>` виджета, цвета — токены, новых переменных не заводить.
  - Шаг 6. Каталог: девять ключей из таблицы `design.md` («Ключи каталога») в `ru.json` и `en.json` **одинаковым набором**; `sif.stuck` остаётся текстом подписи зависания и не переименовывается.
  - Шаг 7. Числа (R1.6, R2.4): `numberText` (`:182-184`) для `taskNum`, `minutes`, `others`, `count`, `oldestMinutes`; в шаблоне ни одного числа без форматтера. Тест утверждает `exactNum(<число>)` там, где число ≥ 1000, и не пишет разделитель литералом.
  - Шаг 8. Тесты (R1, R2). `cards.test.ts`: полная строка со всеми шестью частями и `others: 2`; `others: 0` не дописывает часть; `worker` с одним `minutes` даёт «исполнитель не записан · идёт 7 мин»; отсутствие `minutes` даёт «минуты не записаны»; `worker: null` даёт строку простоя и `stalled` по флагу; `worker` при `idle.idle: true` даёт `stalled: false`; `stuck` печатается карточкой при `worker: null` и рядом с простоем; `stuck: null` даёт `null`; у точки поля `stuck` больше нет (проверяется отсутствием ключа в объекте, а не его пустотой). Существующий тест «подпись зависания только у `blocked`-точки» заменяется этими утверждениями. `SpecsPage.test.ts`: отрендеренная карточка несёт `data-sif-worker` с текстом строки, `data-sif-stuck` при непустом `stuck`, и подсказка точки больше не содержит текста зависания (payload тот же, `stuck` вынесен на карточку).
  - Проверки: `npm test`, `npm run typecheck`, `npm run check:fsd`, `npm run build` — код 0. Измеренная база до правки: `model/cards.test.ts` — 20 passed, `SpecsPage.test.ts` зелёный; число тестов после правки называется в отчёте, а не подгоняется.
  - Не делать: правку `harness/**` и формы блока, чтение `dispatches`/`lastEventAt` для строки воркера, свой порог зависания в `web/**`, второй `stuck` на точке «для совместимости», новый ключ каталога для зависания.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 2.1, 2.2, 2.3, 2.4_
  - _Type: ui_
  - _Tests: mvp_

- [x] 2. Переход в журнал с фильтром по спеке: ссылка карточки, ссылка точки, чтение `route.query`
  - Файлы: `web/src/widgets/specs-in-flight/model/cards.ts`, `web/src/widgets/specs-in-flight/SpecsInFlight.vue`, `web/src/widgets/specs-in-flight/i18n/ru.json`, `web/src/widgets/specs-in-flight/i18n/en.json`, `web/src/widgets/specs-in-flight/model/cards.test.ts`, `web/src/pages/specs/SpecsPage.test.ts`, `web/src/pages/tasks/TasksPage.vue`, `web/src/pages/tasks/TasksPage.test.ts`.
  - Шаг 1. Одна функция сборки адреса в слайсе: `ledgerHref(repoKey, specKey)` → `#/tasks?spec=<spec>&repo=<repo>` с `encodeURIComponent` на каждой части; `taskHref` (`cards.ts:296-299`) получает вторым аргументом эту пару и возвращает `#/tasks/<key>?spec=…&repo=…` при непустом ключе, иначе — адрес карточки (R3.1-R3.2, D-4). Пустые `spec`/`repo` не порождают пустого параметра: часть опускается.
  - Шаг 2. `CardView` получает `ledgerHref: string`; `markOf` берёт фильтр из карточки, а не из строки задачи, потому что `repo`/`spec` принадлежат карточке. `MarkView.href` становится `string` (не `null`) — случай «в журнале нет записи об этой задаче» заменён ссылкой без ключа.
  - Шаг 3. Разметка: в `.sif-row` ссылка карточки `data-sif-ledger` с текстом `t("sif.card.ledger")` и `href = card.ledgerHref`; в подсказке точки `v-else`-ветка `data-sif-nolink` (`SpecsInFlight.vue:117-119`) удаляется вместе с ключом `sif.tip.noLink` — ссылка есть всегда, и ярлык `sif.tip.link` («открыть задачу →») остаётся правдой. Новый ключ `sif.card.ledger` — в оба каталога.
  - Шаг 4. `TasksPage.vue`: после объявления `filters` (`:405-425`) однократное применение адреса — `route.query.spec`/`route.query.repo` строками (не-строка игнорируется) кладутся в `filters.spec`/`filters.repo`, если непусты; сравнение с данными делает существующий `filteredRows` по `row.specName`/`row.repo` (`:452-453`), второго предиката не заводится (R3.3, D-6). Никакого `watch` на `route.query`.
  - Шаг 5. `select()` (`:847-851`) и `clearSelection()` (`:853-856`) передают `query: route.query` в `router.replace` явно (R3.4, D-5): выбор задачи из отфильтрованной таблицы не стирает фильтр, принесённый ссылкой.
  - Шаг 6. Тесты (R3). `cards.test.ts`: `ledgerHref` карточки равен `#/tasks?spec=…&repo=…` с кодированием (спека с пробелом или кириллицей — через `encodeURIComponent`); точка с ключом даёт `#/tasks/<encoded key>?spec=…&repo=…` (заменяет утверждение `:197`); точка без ключа даёт адрес карточки (заменяет `:200` и `:231`). `SpecsPage.test.ts`: ссылка карточки несёт `?spec=`, ссылка точки несёт ключ и `?spec=` (заменяет `:340`). `TasksPage.test.ts`: переход по `#/tasks?spec=<specName>&repo=<repo>` показывает только строки этой спеки и этого репозитория; неизвестное значение даёт пустую таблицу с заполненным контролом; выбор задачи (`select`) оставляет `query.spec` в адресе.
  - Проверки: `npm test`, `npm run typecheck`, `npm run check:fsd`, `npm run build` — код 0.
  - Не делать: второй фильтр или второй предикат по `row.spec`, `watch` на `route.query`, правку роутера, правку `harness/**`, возврат блока на `#/tasks`.
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_
  - _Type: ui_
  - _Tests: mvp_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"], "dependsOn": ["specs-in-flight"] },
    { "id": 1, "tasks": ["2"], "dependsOn": [0] }
  ]
}
```

`dependsOn` волны 0 называет спеку `specs-in-flight` целиком и объявляет её **удовлетворённой**: та спека помечена `Status: superseded`, а поверхность, которую она описывала, отгружена другой веткой (`88e80b5`, мерж `04f406c`) и лежит в дереве. Это ребро — запись о перекрытии файлов, а не очередь: `web/src/widgets/specs-in-flight/**` правят только `specs-in-flight` (её задача 4, откуда эти три пункта и вырезаны) и `sif-cards` (закрытая задача 1, тоже `superseded`). Кондуктору ждать нечего, и ребро не должно держать волну — так же, как ребро `proxy-budgets` на `coverage-label-producer` после её мержа.

Вторая волна ждёт первую по файлам, а не по смыслу: обе задачи правят `model/cards.ts`, `SpecsInFlight.vue`, оба каталога и `cards.test.ts`, поэтому `dependsOn: [0]` — жёсткое требование, а не удобство.

### Зависимости от других спек

Пересечение проверено по перечням файлов всех `.opencode/specs/**/tasks.md` на ветке `work/specs`, а не по именам спек:

- **`web/src/pages/tasks/TasksPage.vue`** и его тест — пересечение с четырьмя спеками: `redesign-tasks` (7/7 `[x]`, закрыта), `board-number-rule` (3/3 `[x]`, закрыта), `live-dashboard` (21/21 `[x]`, закрыта) и `board-readability` (`0` закрыто, `Status: superseded` — работой не является). Все четыре ребра удовлетворены или мертвы; живых пересечений нет.
- **`web/src/widgets/specs-in-flight/**`** — `specs-in-flight` (задача 4) и `sif-cards` (задача 1, `[x]`, спека `superseded`). Объявлено волной 0.
- **`web/src/pages/specs/SpecsPage.test.ts`** — только `sif-cards`/`sifc-page` (отгружено), живых пересечений нет.

Порядок ревью: `specs-in-flight` (историческая, мержа не требует — её работа уже в дереве) → эта спека, волна 0 → волна 1. Внутри этой спеки порядок один и он же порядок файлов: карточка сначала, журнал потом.

## Notes

- **Спека — остаток, а не план.** Всё, что не названо в R1-R3, уже отгружено и не пересматривается: степпер, карточка, пустое состояние, живой канал, группировка по проектам, кап группы, форматтер. Доказательство отгрузки — `model/cards.test.ts` 20 passed и зелёный `SpecsPage.test.ts` на базе 01.12.2026; правка, которая переделывает эти части, выходит за задачу и возвращается гейтом.
- **Поля берутся у сервера, а не считаются заново.** `worker` = `{agent, role, runtime, model, taskNum, minutes, others}` (`harness/app/blocks/collectors/specs.py:300-316`), `idle` = `{minutes, idle}` (`:259-261`), `stuck` = `{count, oldestMinutes}` (`:258,319-335`). Ни одно из них не пересчитывается в `web/**`; расхождение с кодом — дефект этой спеки, а не повод править `harness/`.
- **Почему зависание не остаётся на точке.** `blocked` — состояние пункта `tasks.md`, `stuck` — диспатч старше `STUCK_HOURS` (6 ч, `harness/views/stall.py`); множества не совпадают, и связь двух фактов через `state === "blocked"` (`model/cards.ts:344`) прячет зависание на всех остальных карточках. Владелец увидел ровно это (D-16 родителя, R3.3): карточка говорила «идущих нет, последнее событие 41 мин назад» и молчала о «зависло 1, старейший 421 мин».
- **Почему ссылка точки сохраняет ключ.** Буквальная форма из остатка (`#/tasks?spec=…&repo=…` для обеих ссылок) выбрасывает отгруженный глубокий переход и три утверждения (`cards.test.ts:197,200`, `SpecsPage.test.ts:340`), а ярлык «открыть задачу →» становится ложью. Взята форма-надмножество: тот же фильтр плюс ключ; она записана в R3.2 и в D-4, чтобы расхождение с остатком было решением, а не опечаткой.
- **`query` в `select()` — часть требования, а не украшение.** `TasksPage.vue:847-856` передаёт только `params`; `query` сохраняется поведением роутера, которое в спеке не записано. После этой задачи оно записано и покрыто тестом: фильтр, принесённый ссылкой, живёт до первого выбора задачи.
- **Числа — только форматтер.** Строка воркера и подпись зависания печатают `taskNum`, `minutes`, `others`, `count`, `oldestMinutes`; каждое проходит через `numberText`/`exactNum` (`web/src/shared/lib/format.ts:206`), и тест утверждает результат форматтера, а не литерал (правило владельца 30.11.2026).
- **Базовая ветка.** Текст спеки коммитится на `work/specs`; ворктри режутся от неё, реализация — по задачам, каждая в своём worktree.
