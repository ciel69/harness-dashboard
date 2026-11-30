# Implementation Plan: sif-block

Mode: stabilize

_Tests: mvp

## Overview

Одна задача, одна волна. Задача заводит коллектор, аддитивные поля источника и вида, маски и тесты. Строка таблицы блоков уже на ветке — она ожидание, а не место правки. Читатель строк журнала (`sif-reader`) уже слит к началу этой задачи, поэтому метка `roleCalls` существует.

## Tasks

- [ ] 1. Блок `specs.in-flight`: этапы по доказательствам, живой диспатч, зависание, простой, порядок
  - Файлы: `harness/sources/specs_on_disk.py`, `harness/views/specs.py`, `harness/app/blocks/collectors/specs.py` (**новый**), `harness/app/blocks/registry.py`, `harness/views/volatile.py`, `tests/test_views_specs_in_flight.py` (**новый**), `tests/test_blocks_complete.py`, `tests/test_http.py`, `tests/test_module_budget.py`, `tests/fixtures/golden/state.json`, `tests/fixtures/golden/selftest.txt`, `tests/fixtures/stamp_fixture.py` (если понадобится привести mtime к известному). Строка таблицы блоков в `.opencode/specs/live-dashboard/design.md` в файлы **не входит**: она уже лежит на ветке, и здесь только читается как ожидание теста.
  - Шаг 1. Новые поля читаются через `.get()`: `build_specs_on_disk` вызывается и с пустыми словарями (`harness/selftest/specs.py:156-157`, `tests/test_views_blocks.py:201`), поэтому прямое обращение к новому ключу сломает `--selftest` на фикстурах. `sources/specs_on_disk.py:131-189` (`scan_spec_dir`): аддитивно к записи — `openOptional` (счётчик открытых пунктов **с** пометкой необязательности), `hasRequirements`/`hasDesign`/`hasTasks` (наличие файлов рядом с `tasks.md`), `wave` (`id` и номера незакрытых обязательных задач текущей волны; `null`, если граф не разобран, волн не осталось или номер задачи стоит в двух волнах) и выводимый `openRequired = open − openOptional`. Существующий `optional` для предиката не годится: он считает пометку в любом состоянии (`:174-176`), поэтому спека с 3 открытыми обязательными и 5 закрытыми необязательными выглядела бы закрытой. Разбор `## Task Dependency Graph` — первое такое место в репозитории: JSON после заголовка до парной скобки, `waves[]`, поиск волны по номерам незакрытых задач; мусор = `null`, никогда не исключение.
  - Шаг 2. `views/specs.py`: новые поля проксируются как есть, счётчики не пересчитываются (R4.1, R4.2).
  - Шаг 3. Коллектор `collectors/specs.py` по образцу `collectors/tasks.py`: `BLOCKS = (BlockDescriptor(id="specs.in-flight", carries=("summary.specsInFlight",), needs=("journal", "roleCalls", "repos", "specs"), clock="minute"),)`; данные — ровно два ключа `{"summary": {"specsInFlight": {"cards": [...], "closedLast24h": [...]}}}`, предупреждения через `BlockResult.warnings`. Идентификатор с дефисом (грамматика `registry.py:33` заглавных не допускает). `needs` — по факту: `roleCalls` приносит вердикты, `repos` — корни репозиториев для атрибуции (зависимость метки `roleCalls` данные `repos` не приносит), `journal` — задачи и диспатчи, `specs` — скан. Недекларированное чтение — `UndeclaredRead` (`guarded.py:39-49,73-75`), поэтому шаг заканчивается прогоном `tests/test_blocks_registry.py`.
  - Шаг 4. Атрибуция вердиктов (R2.6, D-3): имя спеки — каталог над `tasks.md` из поля `spec`; репозиторий — по двум свидетелям `dir`/`spec` функцией `repo_root` (`harness/sources/orca.py:131-155`), первая дешёвая проверка — путь внутри корня из `repos`; найденный корень сверяется с `repos`, неатрибутируемая запись уходит в `BlockResult.warnings` с путём, а не отбрасывается молча. Приём переживает `worktree rm` через выживших соседей, поэтому вердикт настоящего прогона не превращается в `missing`.
  - Шаг 5. Сборка карточки. Цепочка счётчиков: `apply_journal_markers(items из чтения specs, journal.specItems)` → `build_specs_on_disk_block(...)` (как в `collectors/overview.py:80-90`) → карточки; `build_specs_on_disk` не владеет `done`/`inProgress`, их проставляет `apply_journal_markers` (`sources/specs_on_disk.py:236-274`), и прямой вызов вида без маркеров выкинул бы из блока спеки, по которым идёт работа (R1.1, R4.1). `stages[]` с тремя состояниями; `verdicts.gate`/`verdicts.converge` несут текст; `closedLast24h` — `closedAt = max(tasks.closed_at, tasks.merged_at, spec_items.updated_at)`, без `mtime`, `null` → не в списке; `lastEventAt` — максимум из `dispatches.started_at`, `spec_items.updated_at`, `tasks.closed_at`/`merged_at` и `mtime`.
  - Шаг 6. Живой и зависший (R3.1–R3.4, D-1, D-2) — **не переписывать правила, а вызывать их**:
    * `worker` — по `views/sync.py::running_dispatch_keys(dispatches, rows, now)`: `status == "running"`, пустой `finished_at`, присутствующий `started_at` не старше `DISPATCH_AGE_SECONDS` (`harness/util/dispatch_age.py:14`), исход задачи не `merged`/`closed`. Новейший по `started_at` даёт поля `agent`, `role`, `runtime`, `model`, `taskNum`, `minutes = now − started_at`, `others` — число остальных живых. Живых нет — `worker: null`.
    * `stuck` — по правилу `views/stall.py::_stuck` (`:329-343`): `status == "running"`, `started_at` есть, возраст > `STUCK_HOURS`; `finished_at` **не** участвует (обоснование — `backfill.py:51-63`: `reconcile` оставляет `running` при заполненной печати, пока задача открыта). Поле — `{count, oldestMinutes}` или `null`.
    * `idle` — `{minutes: now − lastEventAt, idle: minutes > GAP_MIN_HOURS*60}` всегда; своего порога нет, в данных порога нет.
    * Один тест обязан утверждать обе границы на одной таблице строк: живой (30 мин) даёт `worker` и не даёт `stuck`; `running` с заполненным `finished_at` и возрастом 7 ч даёт `stuck` и **не** даёт `worker`; `crashed` и `active` не дают ни того, ни другого; строка без `started_at` не даёт `worker`.
  - Шаг 7. Порядок карточек (R1.3): сначала спеки с живым диспатчем (свежий `started_at` выше), затем по `lastEventAt`, затем остальные; при равенстве — по паре `repo/spec`, чтобы порядок не прыгал между обновлениями канала.
  - Шаг 8. `views/volatile.py` (R4.4, D-6), две группы и один путь в каждой: **`VOLATILE`** — `summary.specsInFlight.cards[].lastEventAt`, `…cards[].idle.minutes`, `…cards[].idle.idle` (выведены из `mtime`, в фикстуре не воспроизводятся); **`HASH_MASKS`** — `…cards[].worker.minutes`, `…cards[].stuck.count`, `…cards[].stuck.oldestMinutes` (считаются от `dispatches.started_at`, при замороженном `now` воспроизводятся; счётчик зависших тоже переключается на границе шести часов без правки данных). `closedLast24h[].closedAt` не маскируется — он из журнальных меток. Свидетельство: `tests/test_http.py` дополняется фикстурой с нагрузкой блока и утверждением, что каждый из шести путей замаскирован **своей** группой.
  - Шаг 9. Реестр (R5.1, R5.2): `specs` в `COLLECTOR_MODULES` **сразу после `tasks`** и `EXPECTED["specs"] = ("specs.in-flight",)`. Строка таблицы `.opencode/specs/live-dashboard/design.md` уже стоит в этой позиции; двигать её нельзя — `test_the_registry_is_exactly_the_design_list_in_order` сверяет `registry.ids()` с порядком строк. На базе ветки три теста модуля красные по построению (`test_the_design_table_has_nineteen_rows`, `test_the_registry_is_exactly_the_design_list_in_order`, `test_every_descriptor_matches_its_design_row[specs.in-flight]`, `FAILED (failures=3)`), и задача обязана сделать их зелёными, а не подогнать таблицу под код; перечень 19 → 20 пересчитывается осознанно.
  - Шаг 10. Тесты `tests/test_views_specs_in_flight.py`: этапы по доказательствам; запись без `spec` даёт `missing`; `CHANGES REQUESTED` даёт `gaps` с текстом, `status: "failed"`/`verdict: null` — `missing`; `GAPS 2` даёт `gaps: 2`, `CONVERGED` — `gaps: 0`; атрибуция переживает удаление каталога спеки; неатрибутируемая запись в `warnings`; спека с `openRequired == 0` не в `cards`; 3 открытых обязательных при 5 закрытых необязательных остаётся идущей (проверка, что `open − optional` не используется); простой от импортированного порога; оба правила R3 (шаг 6); два прогона с переставленным входом дают тот же порядок; `done/open/total/mode` равны `specsOnDisk`.
  - Проверки: `py -3 tests/test_views_specs_in_flight.py`, `py -3 tests/test_blocks_registry.py`, `py -3 tests/test_blocks_complete.py`, `py -3 tests/test_http.py`, `py -3 tests/test_module_budget.py` — код 0; `py -3 tests/fixtures/refresh_golden.py` затем `py -3 tests/test_state_parity.py` — код 0; `py -3 -m harness --selftest` код 0. Снимок пересобирается **осознанно**, его diff показывается в отчёте построчно: иначе ревью не отличит законное добавление от подгонки.
  - Не делать: вторую арифметику счётчиков; свой порог простоя, зависания или свежести; копию правил `running_dispatch_keys`/`_stuck` вместо вызова; правку `views/stall.py` и `views/sync.py`; запись в `tasks.md`; изменения `harness.db`; правку `web/**` (это `sif-cards`); правку таблицы блоков.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 3.1, 3.2, 3.3, 3.4, 4.1, 4.2, 4.3, 4.4, 5.1, 5.2, 5.3, 5.4_
  - _Type: backend_
  - _Tests: mvp_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"], "dependsOn": ["sif-reader"] }
  ]
}
```

`dependsOn` называет спеку, а не волну этого файла, и это ребро по контракту: блок читает метку `roleCalls`, которую заводит `sif-reader` (R3.1, Assumption 3), и строку в форме `sif-writer`. Файлы с читателем не пересекаются, но без метки коллектору нечего объявлять в `needs`.

## Notes

- **Опубликовано на домашней ветке `work/specs`.** Текст влит туда 30.11.2026, отдельного PR у текста нет.
- **База задач — `work/specs`.** Ворктри режется от головы `work/specs`; задача стартует только после мержа `sif-reader` — иначе метки `roleCalls` ещё нет.
- **Порядок ревью: `sif-writer` → `sif-reader` → `sif-block` → `sif-cards`.** Эта спека третья и обязана слиться раньше `agents-live`: пересечение с ней — семь файлов (`registry.py`, `views/volatile.py`, `test_blocks_complete.py`, `test_http.py`, оба золотых файла, таблица блоков `live-dashboard/design.md`), и её ребро уже объявлено с той стороны.
- **Один PR на всю пачку.** Четыре спеки вырезаны из `specs-in-flight`; ревью и мерж одной пачкой.
- **Два блокера раунда 2 закрыты здесь, а не унаследованы.** Предикат живого диспатча = `sync.running_dispatch_keys` (четыре условия, R3.1, D-1); зависание = `stall._stuck`, отдельным полем карточки, с явным объяснением про заполненный `finished_at` (R3.3, D-2). Второй редакции «своего мнения» о тех же двух вопросах в спеке нет.
