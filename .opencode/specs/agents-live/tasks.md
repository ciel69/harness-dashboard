# Implementation Plan: agents-live

Mode: stabilize

_Tests: mvp

Status: superseded by `agents-presence` / `agents-page` (owner order 2026-11-30) - the text held two independent units (a presence block and an agents page), the second gate round named that as a blocker, and the owner's rule is to cut rather than edit a third time. This file is history: no gate, no dispatch, no new tasks here. The one live thing it carried - task 1, already being executed as the presence block - lives on as `agents-presence` task 1, unchanged.

## Overview

Три задачи, две волны. Волна 0 — бэкенд: блок `agents.presence`, собранный из журнала, и его регистрация (переменные пути в `VOLATILE`, золотой снимок, таблица блоков). Волна 1 — два независимых поддерева: страница `#/agents` с четырьмя секциями (`web/**`) и документация (`docs/**`).

Порядок задан данными: страница читает блок, поэтому бэкенд первым. Документация от блока не зависит и идёт параллельно странице: файлы не пересекаются.

Не входит ни в одну задачу: `harness/views/agents.py` (числа продуктивности — владение `summary.agents`, Non-Goal 4), `#/observability`, управление агентами из UI, страница «Задачи» (Non-Goals 1-7 в `requirements.md`).

## Tasks

- [x] 1. Блок `agents.presence`: сессии, возраст, матрица «агент × проект»
  - Файлы: `harness/views/presence.py` (**новый**), `harness/app/blocks/collectors/presence.py` (**новый**), `harness/app/blocks/registry.py`, `harness/views/volatile.py`, `tests/test_views_presence.py` (**новый**), `tests/test_blocks_complete.py`, `tests/test_http.py`, `tests/fixtures/golden/state.json`, `tests/fixtures/golden/selftest.txt`. Строка `agents.presence` в таблице `.opencode/specs/live-dashboard/design.md` в файлы задачи **не входит**: её пишет architect (pre-commit hook не пускает `design.md` под другой личностью), она уже лежит на ветке сразу после `agents.summary`, и здесь она — ожидание теста, а не место правки.
  - Шаг 1. Вид `presence.py`: из строк `journal.data["sessions"]` (широкое чтение, `SELECT *` — поля `last_event_at`, `liveness`, `repo`, `spec`, `task_key`, `parent_session_id` есть только там) собрать `rows[]` по контракту `design.md` (`agent`, `role`, `runtime`, `models`, `repo` или `(catalog)`, `spec`, `taskKey`, `ageMinutes`, `active`, `subagent`, `parentSessionId`, `liveness`) и `matrix[]` (`agent`, `repo`, `sessions`, `live`). Берутся все строки с известным `last_event_at`, включая простаивающие. Возраст — из `last_event_at` и переданного `now`; порог — аргумент с дефолтом 10 (R2.2). Живость не пересчитывается: `liveness` печатается как есть (R2.6, D-2). Отрицательный возраст (метка впереди `now`) даёт `active: false` и прочерк вместо минут, а не «-5 мин».
  - Шаг 2. Субагент: `parent_session_id` непустой → `subagent: true` и `parentSessionId`; в `matrix[]` он учитывается как обычная сессия, отдельной роли в продуктивности не появляется (R2.4, D-3).
  - Шаг 3. Порядок строк: `ageMinutes` по возрастанию, затем `agent`, затем `id` — детерминированный третий ключ, иначе строки прыгают (R2.7).
  - Шаг 4. Коллектор `collectors/presence.py` по образцу `collectors/tasks.py`: `BlockDescriptor(id="agents.presence", carries=("summary.presence",), needs=("journal",), clock="minute")`; данные — `{"summary": {"presence": {"thresholdMinutes", "rows", "matrix"}}}`, предупреждения — `BlockResult.warnings`. Путь — `summary.presence`, **не** `summary.agents.presence`: `summary.agents` принадлежит `agents.summary` (`collectors/agents.py:52`), вложенный путь — конфликт реестра (`registry.py:64-85`), и `build()` бросил бы `ValueError` на импорте (`tests/test_blocks_registry.py:98`). Чтение — **широкое `journal`**, и строки сессий берутся как `ctx.reads.read("journal").data["sessions"]` (`journal.py:268`, ключ `sessions` в возврате `:314-319`): метка `journalSessions` — узкая проекция `SESSION_COLUMNS` (`journal.py:57-61`), в которой нет ни `last_event_at`, ни `liveness`, ни `repo`, ни `spec`, ни `task_key`, ни `parent_session_id`, поэтому `needs=("journalSessions",)` уронил бы коллектор на первом построении; чтение вне `needs` — `UndeclaredRead` (`guarded.py:73-75`).
  - Шаг 5. `views/volatile.py`: в **`HASH_MASKS`** добавить три пути — `summary.presence.rows[].ageMinutes` (`now − last_event_at`), `summary.presence.rows[].active` (выведен из возраста и порога) и `summary.presence.matrix[].live` (счётчик активных, переключается на границе порога без правки данных). `VOLATILE` **не трогать**: это список золотого снимка, а снимок снимается с замороженным `--now` (`tests/test_state_parity.py:131`), поэтому такие поля в нём воспроизводятся и маскировать их там нельзя — значение навсегда осталось бы `<volatile>` (D-8). Прецеденты ровно такие же: `summary.sessions.detail.items[].liveness_age_minutes` (`volatile.py:106`) и `ledger[].claim.minutesSinceStart` (`:110`). `liveness` не маскируется. Тест масок (`tests/test_http.py`) дополнить фикстурой с этим блоком и утверждением, что каждый из трёх путей замаскирован.
  - Шаг 6. Реестр: `"presence"` в `COLLECTOR_MODULES` **сразу после `"agents"`** и `EXPECTED["presence"] = ("agents.presence",)` (`registry.py:37-58`) — на месте, соответствующем порядку строк таблицы `.opencode/specs/live-dashboard/design.md`, потому что `test_the_registry_is_exactly_the_design_list_in_order` сверяет `registry.ids()` с порядком таблицы. Строка `agents.presence` в таблице **уже стоит** сразу после `agents.summary` (её добавил architect в этом раунде) — переставлять её нельзя. Перечень 20 → 21 (20 зарегистрированных блоков после мержа `sif-block`, 21 строка в таблице после этой), столбцы `slow`/`inline`/`warm` той же строки сверяются (`test_blocks_complete.py:129-154`). Измеренная база ветки: `py -3 tests/test_blocks_complete.py` даёт `FAILED (failures=4)` — счёт строк, сверка порядка `registry.ids()` и два дескриптора (`specs.in-flight` от `sif-block` и `agents.presence`); задача обязана сделать их зелёными, а не подогнать таблицу под код.
  - Шаг 7. Золотой снимок: `py -3 tests/fixtures/refresh_golden.py`, затем `py -3 tests/test_state_parity.py`; diff снимка в отчёт построчно (новый блок и его переменные пути — законное изменение; всё остальное — вопрос).
  - Шаг 8. Тесты `tests/test_views_presence.py`: сессия возрастом 9 минут `active: true`, 11 минут `active: false` при точном `ageMinutes: 11`; субагент помечен и несёт родителя; `repo` пуст → `(catalog)`; `ageMinutes` отсутствует → `null` и `active: false`; `matrix[]` совпадает с `rows[]` по счёту; два прогона с переставленным входом дают тот же порядок; ни одной сессии → пустой блок без исключения; `liveness` совпадает с журнальным значением, а не пересчитан (R6.5).
  - Проверки: `py -3 tests/test_views_presence.py`, `py -3 tests/test_blocks_registry.py`, `py -3 tests/test_blocks_complete.py`, `py -3 tests/test_http.py`, `py -3 tests/test_state_parity.py` — код 0; `py -3 -m harness --selftest` код 0.
  - Не делать: пересчёт продуктовых чисел роли, чтение Prometheus, новую колонку в `harness.db`, правку `views/agents.py`, правку `web/**`.
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 5.1, 5.2, 5.3, 7.1, 7.3, 7.4, 7.5_
  - _Type: backend_
  - _Tests: mvp_

- [x] 2. Страница `#/agents`: маршрут, навигация, четыре секции
  - Файлы: `web/src/pages/agents/index.ts`, `web/src/pages/agents/AgentsPage.vue`, `web/src/pages/agents/AgentsPage.test.ts`, `web/src/pages/agents/i18n/ru.json`, `web/src/pages/agents/i18n/en.json`, `web/src/widgets/agents-presence/**` (**новый**), `web/src/widgets/agents-productivity/**` (**новый**), `web/src/widgets/agents-projects/**` (**новый**), `web/src/app/app.test.ts`. Общие каталоги `web/src/shared/i18n/**` **не правятся**: ключ `tab.agents` там уже есть, и второго дома для навигации не заводится (D-6). `web/src/widgets/agents-*/i18n/{ru,en}.json` входят в соответствующие `**`.
  - Шаг 1. Маршрут: убрать `redirect`, добавить **компонент** — `export { default as component } from "./AgentsPage.vue"`, как у остальных страниц (`pages/observability/index.ts:29`, `pages/session/index.ts:30`); без него `collectRoutes` выбрасывает не-redirect запись без компонента (`router.ts:196-197`) и `#/agents` падает в catch-all `/overview` (`:174-179`). Затем объявить `blocks: ["agents.summary", "agents.presence"]`, сохранить `path`, `name`, `order: 90`, `labelKey: "tab.agents"` и добавить `group: "telemetry"` (R1.1, D-6).
  - Шаг 2. Навигация и её владеющий тест: `tab.agents` **остаётся** в `web/src/shared/i18n/legacy.{ru,en}.json` — этот каталог регистрируется в тот же словарь, что и слайсовые (`app/i18n-register.ts:41-56`), ключ уже есть (`legacy.ru.json:585`), новый ключ не заводится (R1.2). `web/src/app/app.test.ts` обновляется вместе с маршрутом и утверждает четыре вещи: список вкладок с `agents` после `observability` (`:282-291`), `group: "telemetry"` в списке групп (`:292-301`) и прохождение сверки известных групп (`:304`), отсутствие `redirect` у записи `agents` (`:309-312` — там же было `toMatchObject({path, redirect})`), и переход `#/agents` на саму страницу, а не на `/observability` (`:315-319`). Без этой правки все четыре падают (R1.2, R7.5).
  - Шаг 3. Секция «Сейчас работают» (`widgets/agents-presence`): строки из `rows[]` — «агент · роль · рантайм · модель · проект · спека/задача · N мин»; `active` печатает «работает», иначе «простаивает N минут»; возраст — числом всегда (R2.1-R2.3); субагент помечен и показывает родителя (R2.4).
  - Шаг 4. Секция «Продуктивность» (`widgets/agents-productivity`): таблица по ролям из `summary.agents` — диспатчи, доля проваленных, p50/p90, задачи взято/слито, деньги и кредиты, доля гейтов, ошибки инструментов на сессию, последнее использование; подпись окна **значением `windowDays`**, а не строкой «30 дней»; роль без запусков — нули и «не использовалась» (R3.1-R3.5). Из вычислений разрешено ровно одно — отношение двух чисел, пришедших в том же объекте роли (`failed / dispatches`, `gates.approved / gates.total`) при ненулевом знаменателе; доля печатается рядом с парой («12 из 40 · 30 %»). Всё остальное — пересчёт: из сырых строк журнала ничего не считается, между ролями и блоками ничего не агрегируется (R3.2, D-4a).
  - Шаг 5. Секция «Профили и модели»: `models.profile` рядом с `models.used`, расхождение помечено, пути профилей и скиллы видны (R4.1-R4.3).
  - Шаг 6. Секция «Карта проектов» (`widgets/agents-projects`): матрица `matrix[]` с числом сессий и признаком живой активности в клетке; строка `(catalog)` на месте (R5.1, R5.2).
  - Шаг 7. Числа по роду величины (R6.1–R6.3, D-7): счётчики — `int`, минуты/проценты/`toolErrorsPerSession` — `num(value, digits)`, рубли и кредиты — `money`/`moneyCell`/`moneyExact`; прочерк для отсутствующего, измеренный `0` печатается нулём. `exactNum` **не** используется: он округляет и превратил бы `rub: 0.43` в `0 ₽`. Тесты утверждают строку форматтера с разделителем `\u00a0`.
  - Шаг 8. Живое обновление: подписка на оба блока через общий канал, своего fetch и таймера нет (R1.4).
  - Шаг 9. Тесты: `AgentsPage.test.ts` — четыре секции рендерятся из фикстур блоков, подпись окна берётся из `windowDays`; виджеты — граница «работает/простаивает» со строкой форматтера, субагент отдельной строкой, пометка расхождения моделей, клетка матрицы с живой активностью, доля рядом с парой (R4.4, R6.3, R7.5). Навигацию утверждает `web/src/app/app.test.ts` (шаг 2), а не эта страница: вкладка живёт в оболочке.
  - Проверки: `npm test`, `npm run typecheck`, `npm run check:fsd`, `npm run build` — код 0 (R7.2).
  - Не делать: правку `harness/**`, второго fetch, второго расчёта продуктивности, изменения порядка других пунктов меню, `it.skip`.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 2.1, 2.3, 2.4, 3.1, 3.2, 3.3, 3.4, 3.5, 4.1, 4.2, 4.3, 5.1, 5.2, 6.1, 6.2, 6.3, 7.2, 7.5_
  - _Type: ui_
  - _Tests: mvp_

- [x] 3. Документация страницы и правило чисел
  - Файлы: `docs/frontend.md`, `README.md`.
  - Шаг 1. `docs/frontend.md`: описать маршрут `#/agents`, его два блока (`summary.agents` и `summary.presence`) и четыре секции; указать, что порог 10 минут — единственное определение «активен», а `liveness` журнала печатается отдельно (D-2), что доля — отношение двух уже пришедших чисел (D-4a) и что продуктивность не пересчитывается (R3.2).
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
    { "id": 0, "tasks": ["1"], "dependsOn": ["sif-block"] },
    { "id": 1, "tasks": ["2", "3"], "dependsOn": [0] }
  ]
}
```

`dependsOn` волны 0 называет спеку, а не волну (правило харнесса 30.11.2026). Зависимость от `sif-block` — по файлам и по контракту: обе спеки правят `harness/app/blocks/registry.py`, `harness/views/volatile.py`, `tests/test_blocks_complete.py`, `tests/test_http.py`, оба золотых файла и таблицу блоков `.opencode/specs/live-dashboard/design.md`, и обе кладут строку в одну таблицу, порядок которой сверяется построчно. Прежняя ссылка на `specs-in-flight` снята: та спека помечена `Status: superseded` и разбита на `sif-writer` / `sif-reader` / `sif-block` / `sif-cards`, и пересекается по файлам ровно `sif-block`.

## Notes

- **Позиция в графе спек.** Зависимость от `sif-block` подтверждена и остаётся: по файлам (обе правят `registry.py`, `views/volatile.py`, `tests/test_blocks_complete.py`, `tests/test_http.py`, оба золотых файла и таблицу блоков `live-dashboard/design.md`) и по контракту (обе кладут строку в одну таблицу, чей порядок сверяется построчно). Порядок ревью: `sif-block`, затем эта спека. Входящей цепочки больше нет: `specs-in-flight` остановлена владельцем и разбита на `sif-writer` / `sif-reader` / `sif-block` / `sif-cards` (её `tasks.md` помечен `Status: superseded`), а `coverage-live-labels` отменена и разбита на `coverage-label-producer` / `coverage-catalog-measured` / `coverage-panel-honest` — пересечений по файлам нет ни с одной из трёх. **Опубликовано на домашней ветке `work/specs`:** база задач этой спеки — `work/specs`, `feature/`-ветка не заводится; `board-readability` идёт следом.
- **Строка таблицы блоков — работа architect'а.** `.opencode/specs/live-dashboard/design.md` пишет только architect: pre-commit hook отказывает коммиту с `design.md` под любой другой личностью. Строка `agents.presence` уже лежит на ветке сразу после `agents.summary`, и в файлы задачи она не входит. Следствие, названное прямо: пока задача 1 не слита, `py -3 tests/test_blocks_complete.py` красный по построению (`FAILED (failures=4)`: счёт строк, сверка порядка `registry.ids()`, дескриптор `specs.in-flight` от `sif-block` и дескриптор `agents.presence`). Это измеренная база задачи, а не дефект: сделать тесты зелёными — её шаг 6, и подгонять таблицу под код запрещено.
- **Файлы задач перечислены точно.** Кондуктор строит граф перекрытий по этим строкам: недописанный файл делает две спеки «независимыми». Файлы, которые задачи только читают (например `harness/views/agents.py`, `web/src/shared/lib/format.ts`), в списки не входят и помечены в тексте как источник.
- **Бэкенд первым не потому, что «так принято».** Страница читает `agents.presence`; пока блока нет, её секции показали бы пустое состояние, и задача 2 стала бы непроверяемой. Документация при этом параллельна: она не зависит от блока.
- **Числа продуктивности не пересчитываются** и это проверяется: тест сравнивает то, что показывает виджет, с ответом `summary.agents` на той же фикстуре. Второй расчёт здесь был бы вторым ответом на один вопрос.
- **Золотой снимок пересобирается намеренно.** `--dump-state` сверяется побайтно (`tests/test_state_parity.py`), поэтому новый блок и его переменные пути меняют снимок; правильный порядок — `refresh_golden.py`, затем parity, и diff в отчёт. «Пересобрать, чтобы позеленело» без diff — подгонка.
- **Порог 10 минут не совпадает с `stall`.** `GAP_MIN_HOURS = 0.5 ч` отвечает на вопрос «была ли дыра в занятости репозитория», а этот порог — «жива ли сессия»; смешивать их значило бы отвечать одним числом на два разных вопроса (Assumption 3).
