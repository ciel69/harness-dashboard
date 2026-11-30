# Implementation Plan: agents-live

Mode: stabilize

_Tests: mvp

## Overview

Три задачи, две волны. Волна 0 — бэкенд: блок `agents.presence`, собранный из журнала, и его регистрация (переменные пути в `VOLATILE`, золотой снимок, таблица блоков). Волна 1 — два независимых поддерева: страница `#/agents` с четырьмя секциями (`web/**`) и документация (`docs/**`).

Порядок задан данными: страница читает блок, поэтому бэкенд первым. Документация от блока не зависит и идёт параллельно странице: файлы не пересекаются.

Не входит ни в одну задачу: `harness/views/agents.py` (числа продуктивности — владение `summary.agents`, Non-Goal 4), `#/observability`, управление агентами из UI, страница «Задачи» (Non-Goals 1-7 в `requirements.md`).

## Tasks

- [ ] 1. Блок `agents.presence`: сессии, возраст, матрица «агент × проект»
  - Файлы: `harness/views/presence.py` (**новый**), `harness/app/blocks/collectors/presence.py` (**новый**), `harness/app/blocks/registry.py`, `harness/views/volatile.py`, `tests/test_views_presence.py` (**новый**), `tests/test_blocks_complete.py`, `tests/test_http.py`, `tests/fixtures/golden/state.json`, `tests/fixtures/golden/selftest.txt`, `.opencode/specs/live-dashboard/design.md`.
  - Шаг 1. Вид `presence.py`: из строк журнала за окно (все сессии, чей `last_event_at` известен, плюс живые) собрать `rows[]` по контракту `design.md` (`agent`, `role`, `runtime`, `models`, `repo` или `(catalog)`, `spec`, `taskKey`, `ageMinutes`, `active`, `subagent`, `parentSessionId`, `liveness`) и `matrix[]` (`agent`, `repo`, `sessions`, `live`). Возраст — из `last_event_at` и переданного `now`; порог — аргумент с дефолтом 10 (R2.2). Живость не пересчитывается: `liveness` печатается как есть (R2.6, D-2).
  - Шаг 2. Субагент: `parent_session_id` непустой → `subagent: true` и `parentSessionId`; в `matrix[]` он учитывается как обычная сессия, отдельной роли в продуктивности не появляется (R2.4, D-3).
  - Шаг 3. Порядок строк: `ageMinutes` по возрастанию, затем `agent`, затем `id` — детерминированный третий ключ, иначе строки прыгают (R2.7).
  - Шаг 4. Коллектор `collectors/presence.py` по образцу `collectors/tasks.py`: `BlockDescriptor(id="agents.presence", carries=("summary.agents.presence",), needs=("journal",), clock="minute")`; данные — `{"summary": {"agents": {"presence": {"thresholdMinutes", "rows", "matrix"}}}}`, предупреждения — `BlockResult.warnings`. `needs` только `journal`: на этом шаге других чтений нет (D-1).
  - Шаг 5. `views/volatile.py`: в `VOLATILE` добавить `summary.agents.presence.rows[].ageMinutes` (и признак, выведенный из него), потому что он зависит от `now` и ломает `304` и золотой снимок (D-8). `HASH_MASKS` не трогать: `mask_for_hash` применяет `VOLATILE` первым. Тест масок (`tests/test_http.py`) дополнить фикстурой с этим блоком и утверждением, что путь замаскирован.
  - Шаг 6. Реестр: `"presence"` в `COLLECTOR_MODULES` и `EXPECTED["presence"] = ("agents.presence",)` (`registry.py:37-58`) — на месте, соответствующем порядку строк таблицы `.opencode/specs/live-dashboard/design.md`, потому что `test_the_registry_is_exactly_the_design_list_in_order` сверяет `registry.ids()` с порядком таблицы. Перечень 20 → 21, столбцы `slow`/`inline`/`warm` той же строки сверяются (`test_blocks_complete.py:129-154`).
  - Шаг 7. Золотой снимок: `py -3 tests/fixtures/refresh_golden.py`, затем `py -3 tests/test_state_parity.py`; diff снимка в отчёт построчно (новый блок и его переменные пути — законное изменение; всё остальное — вопрос).
  - Шаг 8. Тесты `tests/test_views_presence.py`: сессия возрастом 9 минут `active: true`, 11 минут `active: false` при точном `ageMinutes: 11`; субагент помечен и несёт родителя; `repo` пуст → `(catalog)`; `ageMinutes` отсутствует → `null` и `active: false`; `matrix[]` совпадает с `rows[]` по счёту; два прогона с переставленным входом дают тот же порядок; ни одной сессии → пустой блок без исключения; `liveness` совпадает с журнальным значением, а не пересчитан (R6.5).
  - Проверки: `py -3 tests/test_views_presence.py`, `py -3 tests/test_blocks_registry.py`, `py -3 tests/test_blocks_complete.py`, `py -3 tests/test_http.py`, `py -3 tests/test_state_parity.py` — код 0; `py -3 -m harness --selftest` код 0.
  - Не делать: пересчёт продуктовых чисел роли, чтение Prometheus, новую колонку в `harness.db`, правку `views/agents.py`, правку `web/**`.
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 5.1, 5.2, 5.3, 6.1, 6.2, 7.1, 7.3, 7.4, 7.5_
  - _Type: backend_
  - _Tests: mvp_

- [ ] 2. Страница `#/agents`: маршрут, навигация, четыре секции
  - Файлы: `web/src/pages/agents/index.ts`, `web/src/pages/agents/AgentsPage.vue`, `web/src/pages/agents/AgentsPage.test.ts`, `web/src/pages/agents/i18n/ru.json`, `web/src/pages/agents/i18n/en.json`, `web/src/widgets/agents-presence/**` (**новый**), `web/src/widgets/agents-productivity/**` (**новый**), `web/src/widgets/agents-projects/**` (**новый**), `web/src/shared/i18n/ru.json`, `web/src/shared/i18n/en.json`.
  - Шаг 1. Маршрут: убрать `redirect`, объявить `blocks: ["agents.summary", "agents.presence"]`, сохранить `path`, `name`, `order: 90`, `labelKey` (R1.1, D-6).
  - Шаг 2. Навигация: `tab.agents` переезжает из `legacy.*.json` в живой словарь навигации (оба языка); `collectTabs` даёт вкладку, порядок соседних пунктов не меняется (R1.2). Проверить, что `legacy.*.json` не остаётся единственным носителем ключа.
  - Шаг 3. Секция «Сейчас работают» (`widgets/agents-presence`): строки из `rows[]` — «агент · роль · рантайм · модель · проект · спека/задача · N мин»; `active` печатает «работает», иначе «простаивает N минут»; возраст — числом всегда (R2.1-R2.3); субагент помечен и показывает родителя (R2.4).
  - Шаг 4. Секция «Продуктивность» (`widgets/agents-productivity`): таблица по ролям из `summary.agents` — диспатчи, доля проваленных, p50/p90, задачи взято/слито, деньги и кредиты, доля гейтов, ошибки инструментов на сессию, последнее использование; подпись окна «30 дней»; роль без запусков — нули и «не использовалась» (R3.1-R3.5). Ни одного вычисления, кроме форматирования и деления `failed/dispatches` и `approved/total`, которые приходят готовыми парами: **если деление не приходит готовым, оно считается в вебе только как отношение двух уже пришедших чисел, а не из сырых строк** (D-4).
  - Шаг 5. Секция «Профили и модели»: `models.profile` рядом с `models.used`, расхождение помечено, пути профилей и скиллы видны (R4.1-R4.3).
  - Шаг 6. Секция «Карта проектов» (`widgets/agents-projects`): матрица `matrix[]` с числом сессий и признаком живой активности в клетке; строка `(catalog)` на месте (R5.1, R5.2).
  - Шаг 7. Числа: каждое значение через `exactNum`/`compactNum` из `web/src/shared/lib/format.ts`, прочерк для отсутствующего; тесты утверждают строку форматтера с его разделителями (R6.1-R6.3, D-7).
  - Шаг 8. Живое обновление: подписка на оба блока через общий канал, своего fetch и таймера нет (R1.4).
  - Шаг 9. Тесты: `AgentsPage.test.ts` — вкладка навигации есть, редиректа нет, четыре секции рендерятся из фикстур блоков; виджеты — граница «работает/простаивает» со строкой форматтера, субагент отдельной строкой, пометка расхождения моделей, клетка матрицы с живой активностью (R4.4, R6.3, R7.5).
  - Проверки: `npm test`, `npm run typecheck`, `npm run check:fsd`, `npm run build` — код 0 (R7.2).
  - Не делать: правку `harness/**`, второго fetch, второго расчёта продуктивности, изменения порядка других пунктов меню, `it.skip`.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 2.1, 2.3, 2.4, 3.1, 3.2, 3.3, 3.4, 3.5, 4.1, 4.2, 4.3, 5.1, 5.2, 6.1, 6.2, 6.3, 7.2, 7.5_
  - _Type: ui_
  - _Tests: mvp_

- [ ] 3. Документация страницы и правило чисел
  - Файлы: `docs/frontend.md`, `README.md`.
  - Шаг 1. `docs/frontend.md`: описать маршрут `#/agents`, его два блока и четыре секции; указать, что живость и порог 10 минут — разные вещи (D-2) и что продуктивность не пересчитывается (R3.2).
  - Шаг 2. Там же — правило чисел: каждое числовое значение на борде печатается общим форматтером, прочерк принадлежит ему (R6.1, D-7), со ссылкой на `web/src/shared/lib/format.ts`.
  - Шаг 3. `README.md`: в разделе о страницах добавить `#/agents` одной строкой, если раздел перечисляет маршруты; перед правкой — `rg -n "#/agents|Агенты" README.md docs/frontend.md`, чтобы не переписать верное.
  - Отчёт: список правленых строк с цитатами до/после.
  - Не делать: переписывание разделов, которых эта спека не касается; правку `web/**`, `harness/**`.
  - _Requirements: 1.1, 1.2, 3.2, 6.1, 6.2_
  - _Type: docs_
  - _Tests: no_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"], "dependsOn": ["specs-in-flight"] },
    { "id": 1, "tasks": ["2", "3"], "dependsOn": [0] }
  ]
}
```

`dependsOn` волны 0 называет спеку, а не волну (правило харнесса 30.11.2026). Зависимость от `specs-in-flight` — по файлам и по контракту: обе спеки правят реестр маршрутов `web/src/pages/*/index.ts`, общий i18n навигации, `tests/test_blocks_complete.py` и таблицу блоков `.opencode/specs/live-dashboard/design.md`; порядок вкладки и пункта меню зависит от того, какой набор маршрутов уже объявлен.

## Notes

- **Позиция в графе спек.** Зависимость от `specs-in-flight` подтверждена и остаётся: по файлам (общий реестр маршрутов `web/src/pages/*/index.ts`, общий i18n навигации, `tests/test_blocks_complete.py`, таблица блоков `.opencode/specs/live-dashboard/design.md`) и по контракту (порядок вкладки и пункта меню зависит от того, какой набор маршрутов уже объявлен). Входящей цепочки больше нет: `coverage-live-labels`, стоявшая в её начале, отменена 30.11.2026 и разбита на `coverage-label-producer` / `coverage-catalog-measured` / `coverage-panel-honest`, и ни одна из трёх этой спекой не потребляется — пересечений по файлам нет. **Опубликовано в master:** текст влит владельцем (merge `65786c7`, только текст), поэтому отдельного PR нет, база — `master`, и `feature/specs-in-flight` как база не используется; `board-readability` идёт следом и режется от master.
- **Файлы задач перечислены точно.** Кондуктор строит граф перекрытий по этим строкам: недописанный файл делает две спеки «независимыми». Файлы, которые задачи только читают (например `harness/views/agents.py`, `web/src/shared/lib/format.ts`), в списки не входят и помечены в тексте как источник.
- **Бэкенд первым не потому, что «так принято».** Страница читает `agents.presence`; пока блока нет, её секции показали бы пустое состояние, и задача 2 стала бы непроверяемой. Документация при этом параллельна: она не зависит от блока.
- **Числа продуктивности не пересчитываются** и это проверяется: тест сравнивает то, что показывает виджет, с ответом `summary.agents` на той же фикстуре. Второй расчёт здесь был бы вторым ответом на один вопрос.
- **Золотой снимок пересобирается намеренно.** `--dump-state` сверяется побайтно (`tests/test_state_parity.py`), поэтому новый блок и его переменные пути меняют снимок; правильный порядок — `refresh_golden.py`, затем parity, и diff в отчёт. «Пересобрать, чтобы позеленело» без diff — подгонка.
- **Порог 10 минут не совпадает с `stall`.** `GAP_MIN_HOURS = 0.5 ч` отвечает на вопрос «была ли дыра в занятости репозитория», а этот порог — «жива ли сессия»; смешивать их значило бы отвечать одним числом на два разных вопроса (Assumption 3).
