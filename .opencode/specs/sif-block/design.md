# Design: sif-block

## Overview

Страница «Задачи» отвечает на вопрос «что произошло», а не «что происходит». Блок «Спеки в работе» добавляет второй ответ рядом с первым: по каждой спеке с работой — её этап с доказательством, кто её двигает, что зависло и сколько прошло с последнего события. Блок только читает: ни одна кнопка здесь не запускает, не гейтит и не тикает.

Три слоя, и каждый стоит на уже существующем владельце:

| Слой | Владелец сегодня | Что добавляется |
|---|---|---|
| Счётчики спеки | `summary.specsOnDisk` (`harness/views/specs.py:22-69`) | аддитивно: три флага файлов, текущая волна, `openOptional`/`openRequired` |
| Вердикты | метка `roleCalls` из `sif-reader` | разбор вердиктов и атрибуция по паре (repo, spec) |
| Кто работает | `views/sync.py::running_dispatch_keys` + журнал `dispatches` | связь `spec → задачи → диспатчи` и `worker` |
| Кто завис | `views/stall.py::_stuck` | `stuck` на карточке |
| Простой | `views/stall.py` (`GAP_MIN_HOURS`, `:58`) | ни одного нового порога |

Требования: `.opencode/specs/sif-block/requirements.md` (R1–R5).

## Решения

**D-1. Предикат «живой» не переписывается, а вызывается.** Блок обязан отвечать на вопрос «идёт ли диспатч» так же, как синхронизация, иначе два блока дадут два ответа. Поэтому `worker` заполняется по `running_dispatch_keys(dispatches, rows, now)` (`views/sync.py:37-72`), где четыре условия: `status == "running"`, пустой `finished_at`, присутствующий `started_at` не старше `DISPATCH_AGE_SECONDS` (`harness/util/dispatch_age.py:14`, 3600 с), исход задачи не `merged`/`closed`. Две из четырёх ловят то, что видно только на живом журнале: строка без `started_at` не доказывает работу, а строки, влитые `INSERT OR IGNORE` и забытые `backfill._decision` (`journal_writer/backfill.py:511-533`), выглядят `running` вечно. Гейт раунда 2 поймал именно это: прежняя редакция объявляла предикат сама и расходилась с `sync`.

**D-2. «Завис» — не свойство живого диспатча, поэтому `stuck` живёт на карточке, а не в `worker`.** Прежняя редакция держала `worker.stuck` и одновременно утверждала, что `stuck` бывает только у живого (`worker` не `null`). Обе половины неверны: живой по D-1 ограничен 60 минутами, значит зависший (6 ч) живым быть не может по построению, и `worker.stuck` был бы всегда `false`. Поэтому два поля и два вопроса:
  * `worker` — кто двигает сейчас (D-1), всегда моложе часа;
  * `stuck` — `{count, oldestMinutes}` по правилу `stall._stuck` (`views/stall.py:329-343`): `running`, `started_at` есть, возраст больше `STUCK_HOURS`.
  `finished_at` в правиле зависания не участвует, и это согласовано с `stall`, а не выведено из него: `reconcile` намеренно оставляет `running` строке с заполненным `finished_at`, пока задача открыта (`backfill.py:51-63`: «печать есть, статус ещё говорит running», в живом журнале так было у `tp-19`, `final-proof`, `ld-1`). Одно предложение, которым это объясняется в спеке и в коде: **живой ограничен часом, зависший начинается после шести, поэтому они не пересекаются, и заполненный `finished_at` не отменяет зависание, потому что статус `running` при открытой задаче остаётся намеренно.**

**D-3. Атрибуция — только по паре (repo, spec), и репозиторий восстанавливает коллектор.** Поле `spec` — путь `…/.opencode/specs/<name>/tasks.md`, имени репозитория в строке нет. Имя спеки берётся из `spec`; репозиторий находится по двум свидетелям (`dir` и `spec`) приёмом `repo_root` (`sources/orca.py:131-155`): `.git` в каталоге, а если каталога уже нет — по выжившим соседям в контейнере, названном как репозиторий. Поэтому `close` + `worktree rm` атрибуцию не убивает (гейт раунда 2 поймал и это). Дешёвая первая проверка — путь внутри корня, известного из `repos`; найденный корень сверяется с `repos`, не совпал — запись называется в `BlockResult.warnings`; не уцелел ни один свидетель — `missing` и предупреждение с путём. Имя каталога над `.opencode` брать нельзя: у диспатча в ворктри это имя ворктри (`hd-spec-docs-inflight`), а `summary.specsOnDisk.items[].repo` из `orca-orch.json` равно `harness-dashboard`.

**D-4. Волна: разбор графа здесь первый в репозитории, поэтому он обязан молчать, а не угадывать.** `## Task Dependency Graph` — JSON-блок в `tasks.md`; сегодня его не разбирает ни `harness/`, ни `web/src/`. Правило: JSON после заголовка до парной скобки, `waves[]`, волна с незакрытой задачей (по `spec_items.num`) отдаётся как `{id, numbers}`. Не разобралось, нет `waves`, нет незакрытых, **или один номер стоит в двух волнах** — `wave: null` и `stages[waves].state = missing`. Мусор никогда не исключение.

**D-5. Счётчики считает тот же код, а не вторая копия формулы.** `scan_spec_dir` (`sources/specs_on_disk.py:131`) и `build_specs_on_disk` (`views/specs.py:22`) — владельцы чисел; коллектор вызывает их поверх своего чтения `specs`, потому что `needs` — это метки чтений, а не готовые блоки. Порядок вызова важен: `done`/`inProgress` проставляет `apply_journal_markers` (`sources/specs_on_disk.py:236-274`) по `spec_items`, поэтому цепочка — `apply_journal_markers(items из чтения specs, journal.specItems)` → `build_specs_on_disk_block(...)` → карточки; прямой вызов вида без маркеров дал бы `inProgress == 0` у спек, по которым идёт работа.

**D-6. Маски: две группы, путь в одной.** `mask_for_hash` начинается с `normalize`, то есть применяет `VOLATILE` раньше `HASH_MASKS` (`views/volatile.py:220-230`), поэтому группа выбирается не «силой», а тем, маскируется ли значение в снимке. Группу решает воспроизводимость в фикстуре: `lastEventAt`/`idle.*` выведены из `mtime` (не воспроизводятся) → `VOLATILE`; `worker.minutes`, `stuck.count`, `stuck.oldestMinutes` считаются от `dispatches.started_at`, который журнал хранит, и при замороженном `now` воспроизводятся → `HASH_MASKS`. `stuck.count` там же: он переключается на границе шести часов без правки данных, ровно как `summary.sync.state`.

**D-7. `needs` объявляются по факту.** Коллектор читает `journal`, `roleCalls`, `repos`, `specs`; недекларированное чтение — `UndeclaredRead` (`app/blocks/guarded.py:39-49,73-75`). Метка `roleCalls` в `DEPENDS` не входит (читатель `repos` не читает), поэтому `repos` объявлен в `needs` отдельно — зависимость метки данные другой метки не приносит.

## Architecture

### Поток данных

```
tasks.md ── specs_on_disk (scan_spec_dir) ──► summary.specsOnDisk (+три флага, +wave, +openOptional/openRequired)
harness-role-calls.jsonl ── sif-reader ──► reads["roleCalls"]  {rows, warnings}
harness.db: tasks/dispatches/spec_items ──► reads["journal"]
orca-orch.json ──► reads["repos"]
                              │
                   collector specs.in-flight
                              │  карточки, этапы, worker, stuck, idle
                              ▼
                block data → /api/state + /api/live
```

### Форма блока (контракт)

Блок несёт один путь `summary.specsInFlight` и ровно два ключа. Предупреждения — `BlockResult.warnings`, не ключ данных. Всё, что не названо, воркеру не позволено придумывать.

```jsonc
{ "summary": { "specsInFlight": {
  "cards": [
    {
      "repo": "harness-dashboard", "spec": "sif-block",
      "mode": "stabilize", "done": 0, "total": 1,
      "open": 1, "optional": 0, "openRequired": 1, "openOptional": 0, "inProgress": 0,
      "wave": { "id": 0, "numbers": ["1"] },      // null: граф не разобран / волн не осталось / номер в двух волнах
      "stages": [
        { "id": "written",  "state": "proven",  "gaps": null },
        { "id": "gate",     "state": "missing", "gaps": null },   // state gaps = вердикт есть, не одобряет; поле gaps всегда null
        { "id": "waves",    "state": "proven",  "gaps": null },
        { "id": "converge", "state": "missing", "gaps": null }    // поле gaps: N из «GAPS N», 0 при CONVERGED, null у missing
      ],
      "verdicts": { "gate": null, "converge": null },  // текст вердикта, если он был
      "worker": { "agent": "backend", "role": "backend", "runtime": "opencode",
                  "model": "…", "taskNum": 1, "minutes": 7, "others": 1 },
                                                      // null, если живого диспатча нет (D-1)
      "stuck":  { "count": 1, "oldestMinutes": 421 }, // null, если зависших нет (D-2)
      "idle":   { "minutes": 41, "idle": true },      // приходит всегда (R3.4)
      "lastEventAt": "2026-11-30T09:12:00Z"
    }
  ],
  "closedLast24h": [
    { "repo": "harness-dashboard", "spec": "board-readability",
      "closedAt": "2026-11-30T04:58:00Z", "converged": true }
  ]
} } }
```

`stages[].state`: `proven` — доказательство есть; `missing` — доказательства нет и оно не появится задним числом; `gaps` — запись есть, но она говорит не «пройдено». Три состояния, а не два: «не одобрено» и «неизвестно» — разные вещи. Имя `gaps` используется дважды, и это разные вещи: **состояние** `gaps` бывает у `gate` и `converge` («запись есть, не одобряет»), а **поле** `stages[].gaps` — число, и оно принадлежит только `converge` (`0` при `CONVERGED`, `n` при `GAPS n`, `null` при `missing`); у `written`, `gate` и `waves` поле всегда `null`, потому что счёта у них нет. Неодобрение гейта читается по `state` и `verdicts.gate`, а не по числу.

`lastEventAt` — максимум из `dispatches.started_at` этой спеки, `spec_items.updated_at`, `tasks.closed_at`/`merged_at` и `mtime` из `specsOnDisk`; ни одного другого источника. Членство в `cards` решает сам блок по `openRequired > 0` или `inProgress > 0`; второго решения о том, «идёт ли спека», в вебе нет. Членство в `closedLast24h` — обратное тому же определению (`openRequired == 0` **и** `inProgress == 0`) плюс окно 24 часа по `closedAt`: журнальная метка сама по себе закрытия не доказывает, потому что `spec_items.updated_at` двигается и на `[~]`.

### Где что лежит

```
harness/sources/specs_on_disk.py         +hasRequirements/hasDesign/hasTasks, +wave, +openOptional/openRequired
harness/views/specs.py                   проксирует новые поля; счётчики не пересчитывает
harness/app/blocks/collectors/specs.py   новый: блок specs.in-flight (карточки, этапы, worker, stuck, idle, порядок)
harness/app/blocks/registry.py           +"specs" в COLLECTOR_MODULES сразу после "tasks" и в EXPECTED
harness/views/volatile.py                VOLATILE: три пути; HASH_MASKS: три пути (R4.4, D-6)
tests/test_views_specs_in_flight.py      новый: этапы, worker/stuck, простой, порядок, отсутствие второй арифметики
tests/test_blocks_complete.py            перечень 19 → 20, сверка с таблицей
tests/test_http.py                       фикстура с нагрузкой блока и утверждение о масках
tests/test_module_budget.py              бюджет модуля коллектора
tests/fixtures/golden/state.json         снимок пересобран осознанно
tests/fixtures/golden/selftest.txt       по той же причине
tests/fixtures/stamp_fixture.py          если понадобится привести mtime к известному
```

`.opencode/specs/live-dashboard/design.md` в файлы задачи **не входит**: строка `specs.in-flight` уже лежит на ветке (её пишет только architect), и она служит ожиданием теста, а не местом правки.

## Error handling

| Ситуация | Поведение |
|---|---|
| метки `roleCalls` нет в снимке | `{"rows": [], "warnings": []}`: этапы «гейт» и «converge» читаются как `missing`, блок не падает |
| запись без `spec` | не атрибутируется ни одной спеке; истории не переписываем |
| запись не сводится ни к одному известному `repos` | этап `missing` + предупреждение с путём записи; «одобрено» из неё не выводится (R2.6) |
| `## Task Dependency Graph` не разбирается, пуст или номер задачи в двух волнах | `wave: null`, `stages[waves].state = missing`, счётчики на месте |
| ни одной незакрытой задачи в графе | `wave: null` (волн больше нет), счётчики остаются источником |
| живых диспатчей нет (не было, завершился, устарел, задача `merged`/`closed`) | `worker: null`; `idle` всё равно приходит (R3.1, R3.4) |
| живой диспатч старше 60 минут | живым не считается: `worker: null`, а возраст уходит в `idle`; если он при этом старше шести часов — попадает в `stuck` (R3.3) |
| строка `running` с заполненным `finished_at`, возраст > 6 ч | `stuck` считает её, `worker` — нет (D-2); карточка показывает зависание, а не «идёт» |
| строка `status: "active"` (фантом прежнего писателя) | ни живой, ни зависший: `worker: null`, `stuck` её не считает — `_stuck` требует `running` |
| спека закрыта, журнальных меток нет | `closedAt: null`, в `closedLast24h` не попадает; дата не выдумывается (R1.4) |
| спека закрыта, записи converge нет | в `cards` её нет; она в `closedLast24h` с `converged: false` — при условии, что работы не осталось (R1.4) |
| открыты только необязательные пункты (`openRequired == 0`, `inProgress == 0`) | в карточки не попадает (R1.2), счётчики `open`/`optional` видны рядом; в `closedLast24h` — только при журнальной метке внутри 24 часов (R1.4) |
| работа идёт (`inProgress > 0`), но `spec_items.updated_at` свежая — маркер поставил `[~]` | в `closedLast24h` **не** попадает: метка двигается любой сменой маркера, а закрытие — это `openRequired == 0` **и** `inProgress == 0` (R1.4) |
| `specsOnDisk` пуст | блок отдаёт пустую коллекцию, страница показывает существующее пустое состояние |

## Testing strategy

| Поведение | Владеющее свидетельство |
|---|---|
| этапы по доказательствам, «не зафиксировано» у истории без `spec`, `gaps` у `GAPS n` | `tests/test_views_specs_in_flight.py` |
| `worker` = правило `running_dispatch_keys`: без `started_at` не живой, задача `merged`/`closed` не живая, старше часа не живая | он же: границы сверяются с импортированными `DISPATCH_AGE_SECONDS`/`RUNNING_STATUS` |
| `stuck` = правило `_stuck`: заполненный `finished_at` не отменяет, `crashed`/`active` не считаются | он же: число сверяется с импортированным `STUCK_HOURS`, отдельный кейс на `finished_at` |
| простой печатается точным числом, флаг — по `GAP_MIN_HOURS` | он же (порог импортирован, не переписан) |
| порядок карточек детерминирован | он же (два прогона с разным порядком входа дают тот же выход) |
| отсутствие второй арифметики | он же (`done/open/total/mode` равны значениям `specsOnDisk`) |
| маски: три пути в `VOLATILE`, три в `HASH_MASKS` | `tests/test_http.py` с фикстурой нагрузки блока |
| регистрация блока и перечень | `tests/test_blocks_registry.py`, `tests/test_blocks_complete.py` |
| снимок состояния и самопроверка | `tests/test_state_parity.py` после `refresh_golden.py`, `py -3 -m harness --selftest` |

## Границы

`harness-role-calls.jsonl` — писатель вне репозитория, здесь только читатель (`sif-reader`). `harness.db` не меняется: ни таблица, ни индекс; связь `spec → диспатчи` идёт через существующие `tasks.spec` и `dispatches.task_key`. `views/stall.py` и `views/sync.py` импортируются и не правятся. Виджет, клик по фильтру и форматирование чисел — `sif-cards` (Non-Goal 2).
