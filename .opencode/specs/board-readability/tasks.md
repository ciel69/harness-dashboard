# Implementation Plan: board-readability

Mode: stabilize

_Tests: mvp

Status: superseded by `coverage-panel-surface` / `board-number-rule` (owner order 2026-11-30) - the text held two independent units (one panel's surface, and a display-layer rule for every page), the first gate round named that as the blocker, and the owner's rule is to cut rather than edit a third time. This file is history: no gate, no dispatch, no new tasks here. All three items were closed 02.12.2026 - each names where its subject went, and `[x]*` means "handed to the successor", not "work happened here".

## Overview

Три задачи, две волны. Волна 0 — панель «Покрытие»: одна поверхность вместо трёх, клетка печатает форматтером. Волна 1 — два независимых поддерева: зачистка чисел по остальным страницам и виджетам (без файлов «Покрытия», они закрыты задачей 1) и правило в документации.

Порядок задан файлами: задача 2 сознательно **не** входит в `web/src/widgets/otel-coverage/**` и `web/src/entities/otel/**` — иначе две задачи правили бы одни файлы и граф перекрытий соврал бы.

Не входит ни в одну задачу: `ops/otel/**`, `harness/**`, `scripts/**`, каталог и проба (владение `coverage-live-labels`), четыре состояния клетки, состав полей матрицы, страница «Задачи» и «Агенты» (Non-Goals 1-6 в `requirements.md`).

## Tasks

- [x]* 1. (снято 02.12.2026) Панель «Покрытие»: одна поверхность, матрица открыта, клетка форматирует число — сделано в `coverage-panel-surface`, задача 1
  - **Куда ушло.** `coverage-panel-surface`, задача 1 (`[x]`, влита `d50a6ec`): разрез удалён вместе с опорой, матрица выведена из `<details>` в открытую `<section data-coverage-matrix>` (`web/src/widgets/otel-coverage/OtelCoverage.vue:106`), число клетки печатается через `int` (`model/grid.ts`). Одно расхождение с текстом ниже: поверхностей осталось две — блок ответа и матрица, — потому что третьей и был разрез. `[x]` здесь значит «сделано преемником», а не «работа велась здесь».
  - Файлы: `web/src/widgets/otel-coverage/OtelCoverage.vue`, `web/src/widgets/otel-coverage/OtelCoverage.test.ts`, `web/src/widgets/otel-coverage/model/grid.ts`, `web/src/widgets/otel-coverage/model/answer.ts`, `web/src/widgets/otel-coverage/i18n/ru.json`, `web/src/widgets/otel-coverage/i18n/en.json`, `web/src/entities/otel/model/coverage.ts`, `web/src/entities/otel/model/coverage.test.ts`, `web/src/entities/otel/index.ts`, `web/src/pages/observability/ObservabilityPage.test.ts`.
  - Шаг 1. Удалить разрез целиком: разметку `[data-coverage-cut]` и её computed'ы из `OtelCoverage.vue`, `cutRows` и `type CoverageCutRow` из `coverage.ts`, их реэкспорт из `entities/otel/index.ts`, ключи `obs.coverage.cut*`/`cutEmpty` из обоих i18n, тесты разреза из `coverage.test.ts` и `OtelCoverage.test.ts` (R1.2).
  - Шаг 2. Матрицу вывести из `<details>` в открытую секцию с прежними маркерами (`[data-coverage-matrix]`, `summary` → заголовок секции), сохранив все маркеры клеток, на которые опираются тесты (R1.3).
  - Шаг 3. Блок ответа не трогать по смыслу: он по-прежнему печатает счётчики из каталога (R1.4, D-3).
  - Шаг 4. Клетку матрицы с числом печатать через `exactNum` из `web/src/shared/lib/format.ts`, прочерк — тоже его; то же для значения в заголовке строки, если оно числовое (R1.5). `format.ts` этой задачей не правится.
  - Шаг 5. `isOutsideCatalog`: проверить, остаётся ли потребитель после удаления разреза (матрица ставит пометку «вне каталога» в `grid.ts`); если потребителя нет — удалить функцию и её тест, если есть — оставить и указать потребителя в отчёте (R1.6, `design.md`).
  - Шаг 6. `ObservabilityPage.test.ts`: пересчитать ожидания мгновенных запросов «Покрытия» из каталога (`coverageQueries(seriesMap)`), а не литералом; форму запроса различать по `sum by (`, чтобы не поймать запрос панели «Сессии» (R1.7, D-4).
  - Шаг 7. Тесты: панель не содержит `[data-coverage-cut]`; матрица видна без раскрытия; клетка с числом печатает строку форматтера; четыре состояния клетки не изменились (`coverage.test.ts` держит их как раньше) (R1.1-R1.6, R5.2б).
  - Проверки: `npm test`, `npm run typecheck`, `npm run check:fsd`, `npm run build` — код 0 (R5.1).
  - Не делать: правку `coverage.ts:cellState`, состава полей и запросов матрицы, `ops/otel/**`, `harness/**`, `format.ts`; удаление блока ответа.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 2.1, 2.2, 2.3, 4.2, 4.3, 5.1, 5.2_
  - _Type: ui_
  - _Tests: mvp_

- [x]* 2. (снято 02.12.2026) Числа на остальных страницах и виджетах: зачистка по таблице точек — сделано в `board-number-rule`, задачи 1–4
  - **Куда ушло.** `board-number-rule`, задача 1 (`[x]`, мерж `edc637d`) — таблица точек, форматтер по роду величины и утверждение строки форматтера на каждой затронутой странице; остаток волны дозакрыт там же задачами 2–4 (последний мерж `a461d67`), которые завёл `converge` той спеки. Перечень точек в преемнике шире этого текста (добавлены страницы `evals`, `review`, `rules`, `session`) — он и принят за приёмку. `[x]` здесь значит «сделано преемником», работа велась не в этой спеке.
  - Файлы: `web/src/pages/overview/OverviewPage.vue`, `web/src/pages/overview/OverviewPage.test.ts`, `web/src/pages/money/MoneyPage.vue`, `web/src/pages/money/MoneyPage.test.ts`, `web/src/pages/projects/ProjectsPage.vue`, `web/src/pages/projects/ProjectsPage.test.ts`, `web/src/pages/tasks/TasksPage.vue`, `web/src/pages/tasks/TasksPage.test.ts`, `web/src/widgets/overview-charts/**`, `web/src/widgets/money-*/**`, `web/src/widgets/otel-sessions/**`, `web/src/widgets/otel-tokens/**`, `web/src/widgets/otel-tool-latency/**`, `web/src/widgets/otel-ttft/**`, `web/src/widgets/task-panel/**`.
  - Шаг 1. Построить таблицу точек: обход `web/src/**` (страницы, виджеты, модели подсказок), строка на каждую точку отображения числа — файл, место, через что форматируется. Таблица прикладывается к отчёту и переносится в `design.md` (R5.2а, D-6).
  - Шаг 2. Заменить сырые подстановки на `exactNum`/`compactNum` из `web/src/shared/lib/format.ts`: значения, оси, подписи серий, подсказки `echarts` (собираются в модели, не в разметке) (R2.1, R2.2).
  - Шаг 3. Пропущенные значения — прочерк форматтера, не `undefined`/`null` (R2.3).
  - Шаг 4. Тест на каждую затронутую страницу и виджет: утверждает **строку форматтера** с его разделителями (`\u2009` у `exactNum`, `\u00a0` у `compactNum`), включая текст подсказки, где она затронута (R2.4, R5.3).
  - Шаг 5. Свести таблицу с кодом: каждая её строка имеет тест или явную пометку «проверено тестом страницы X»; строки, которых нет в коде, убираются (R5.2).
  - Шаг 6. Финальный поиск как наводка, а не приёмка: `rg -n "\{\{\s*[A-Za-z_.]*(value|count|total|minutes|rub|credits|p50|p90)[A-Za-z_.]*\s*\}\}" web/src` — ноль совпадений; в отчёте явно сказать, что это второй слой, а приёмка — таблица и тесты (R5.2в).
  - Проверки: `npm test`, `npm run typecheck`, `npm run check:fsd`, `npm run build` — код 0.
  - Не делать: правку `web/src/widgets/otel-coverage/**` и `web/src/entities/otel/**` (это задача 1), `web/src/shared/lib/format.ts` (источник), `harness/**`, `ops/**`; страницы, которых нет в таблице — они называются в отчёте как не затронутые (Non-Goal 6).
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 4.1, 5.1, 5.2, 5.3_
  - _Type: ui_
  - _Tests: mvp_

- [x]* 3. (снято 02.12.2026) Правило чисел в документации — сделано в `board-number-rule`, задача 1, шаг 7
  - **Куда ушло.** `board-number-rule`, задача 1, шаг 7: правило одной фразой, таблица восьми функций с родами величин и три запрета (сырая подстановка, повторное форматирование собранной строки, чужая функция для рода) легли в раздел 4 `docs/frontend.md`. Тот же файл правит `coverage-panel-surface`, шаг 9, — но только там, где он описывает панель, поэтому правила чисел она не касается и второй правки одного текста не было. `[x]` здесь значит «сделано преемником».
  - Файлы: `docs/frontend.md`.
  - Шаг 1. В раздел, который читает автор новой панели, добавить правило: числовое значение форматируется при отображении общим форматтером, строка из блока уже отформатирована строителем и повторно не форматируется; прочерк принадлежит форматтеру (R3.1, R3.2, D-5).
  - Шаг 2. Сослаться на `web/src/shared/lib/format.ts` и на страницу «Покрытие» как на образец применения.
  - Шаг 3. Перед правкой — `rg -n "форматтер|точность|знаков|format.ts" docs/frontend.md`, чтобы не переписать уже существующее верное утверждение.
  - Отчёт: строка до/после.
  - Не делать: переписывание разделов, которых правило не касается; правку `web/**`.
  - _Requirements: 3.1, 3.2_
  - _Type: docs_
  - _Tests: no_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"], "dependsOn": ["agents-live"] },
    { "id": 1, "tasks": ["2", "3"], "dependsOn": [0] }
  ]
}
```

`dependsOn` волны 0 называет спеку, а не волну (правило харнесса 30.11.2026). Зависимость от `agents-live` — по файлам (общий слой `web/src/pages/**`, общий i18n навигации, тесты страниц) и по контракту (порядок и подписи пунктов меню). От `coverage-live-labels` зависимости по файлам нет — она правит данные, эта отображение, — но её редакция каталога меняет число раскладываемых полей, поэтому числа в этой спеке не пишутся литералом.

## Notes

- **Позиция в графе спек.** Спека четвёртая и последняя: `coverage-live-labels` → `specs-in-flight` → `agents-live` → `board-readability`. Ветка режется от `feature/agents-live`; владелец открывает PR в том же порядке. С `agents-live` файлы общие (страницы, i18n), с `coverage-live-labels` — нет.
- **Задачи 1 и 2 не пересекаются по файлам, и это условие задачи, а не случайность.** Задача 1 владеет `web/src/widgets/otel-coverage/**` и `web/src/entities/otel/**`; задача 2 их не касается. Если обход покажет число внутри файлов задачи 1, оно правится в задаче 1, а не второй задачей: два воркера в одном файле — это конфликт, который граф перекрытий обязан был поймать.
- **Полнота зачистки — это таблица, а не grep.** Владелец сказал прямо: поиск сам по себе не доказательство. Приёмка задачи 2 — таблица точек, сведённая с кодом, плюс тест на каждую страницу; `rg` назван вторым слоем и в отчёте не выдаётся за приёмку (D-6).
- **Разрез удаляется вместе с типом и функцией.** Оставить `cutRows` «на всякий случай» — значит оставить API без потребителя и второй способ показать то же самое; `isOutsideCatalog` решается отдельно, потому что у него может остаться потребитель в матрице (шаг 5 задачи 1).
- **`format.ts` не правится.** Он источник правила; если в нём не хватает прочерка, это отдельное решение и отдельная строка в отчёте, а не правка «по пути».
