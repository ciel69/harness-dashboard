# Requirements: metrics-reconcile

Scope: одна единица — reconcile статусов диспатчей в журнале и одно число «живого» возраста, общее для reconcile и `summary.sync`.

## Goal

В журнале 80+ диспатчей `harness-dashboard` висят в `status='running'` до 183 часов, хотя их задачи `merged`. Вотчдоги и `summary.sync` читают этот статус, поэтому «живая работа» в дашборде не совпадает с реальностью. Нужно: закрывать такие строки в ingest по явным правилам, никогда не трогая настоящие завершения и никогда не изобретая `finished_at`, и держать одно число возраста в `views/sync.py` как единственный источник порога.

## Non-Goals

- Ingest Kiro-сессий — спека `metrics-kiro-ingest`.
- Резолв вызывающего — спека `metrics-caller`.
- Новые секции payload — спека `metrics-sections`.
- Изменение схемы `harness.db`: используются существующие колонки `status`, `finished_at`, `started_at`, таблицы `tasks` (`merged_at`, `closed_at`) и `events`.

## Requirements

### Requirement 1: Reconcile статусов

#### Acceptance Criteria

1. Reconcile переводит в `status='unknown'` диспатчи со `status='running'`, у которых задача в `merged` или `closed`; «успех» из одной лишь задачи не выводится — причина записывается в событие (`task-merged` / `task-closed`).
2. `finished_at` для таких строк вычисляется как `max(started_at, min(task.merged_at | task.closed_at, started_at + SYNC_LIVE_DISPATCH_AGE_SECONDS))`; если временной метки задачи нет, `finished_at` остаётся пустым. `max(started_at, ...)` обязателен: диспатч, начатый после слияния задачи (пост-мердж-запуск на том же ключе), иначе получил бы `finished_at` раньше `started_at` и отрицательную длительность в p50/p90.
3. Строка, у которой `finished_at` уже заполнен, пропускается целиком: настоящее завершение не переписывается, даже если статус `running`.
4. Правило по возрасту: диспатч в `running`, у которого `started_at` заполнен, `now - started_at > SYNC_LIVE_DISPATCH_AGE_SECONDS`, и чей id отсутствует в списке живых терминалов, переводится в `unknown` с `finished_at = started_at + SYNC_LIVE_DISPATCH_AGE_SECONDS`.
5. Строка без `started_at` не закрывается ни одним правилом.
6. На каждое изменение пишется одно событие `events.kind='dispatch-reconciled'` с `task_key`, а в `payload` — `dispatch`, `reason`, `before`, `after`.
7. Повторный полный прогон ingest на неизменённых данных не меняет ни одной строки и не пишет событий. Механизм: upsert диспатча в `tables.upsert` не перезаписывает сохранённый `status` из `unknown`/`merged`/`closed` обратно в `running` (страж в `tables.py`), иначе каждый ingest возвращал бы строку и reconcile писал бы событие на каждом прогоне.
8. Если список живых терминалов недоступен или не распознан, правило по возрасту не применяется; правила по задаче (1–3) работают.
9. Selftest-группа `reconcile` печатает `before/after` числа `running` по репозиториям и число закрытых по каждой причине (`task-merged`, `task-closed`, `stale`).

### Requirement 2: Единое число возраста

#### Acceptance Criteria

1. Порог — одно значение, которым владеет `harness/util/dispatch_age.py` (`DISPATCH_AGE_SECONDS = 3600`, секунды). `harness/views/sync.py` импортирует его и сохраняет публичное имя `SYNC_LIVE_DISPATCH_AGE_SECONDS` как реэкспорт (все существующие читатели и `summary.sync` не меняются); `harness/journal_writer/backfill.py` импортирует тот же объект из `harness/util/dispatch_age.py`, потому что `tests/test_layering.py` не даёт писателю импортировать `views`. Числового литерала возраста в писателе нет, второго числового определения возраста в репозитории не появляется.
2. Docstring `DISPATCH_AGE_SECONDS` в `harness/util/dispatch_age.py` называет единицы, значение и ссылку на эту спеку.
3. Четыре случая на границе заданы явно, и тест проверяет именно их:

   | возраст | терминал | reconcile | `summary.sync` |
   |---|---|---|---|
   | 59 мин | есть | `running` | 1 (живой) |
   | 59 мин | нет | `running` | 1 |
   | 61 мин | нет | `unknown` | 0 |
   | 61 мин | есть | `running` | 0 |

   Число `summary.sync` — это `running_dispatch_keys`, и он не знает про терминалы: расхождение в последней строке ожидаемо и зафиксировано контрактом. Согласие требуется в первых трёх случаях.
4. Изменение значения в `harness/util/dispatch_age.py` не требует правок ни в reconcile, ни в `views/sync.py`; граничный тест в `tests/test_dispatch_reconcile.py` проверяет, что реэкспорт `SYNC_LIVE_DISPATCH_AGE_SECONDS` равен единственному определению.

### Requirement 3: Источник «живых» терминалов

#### Acceptance Criteria

1. Список живых берётся из `orca terminal list --json` (`result.terminals`), как это делает `Get-Terminals` в `orca-orch.ps1`; id диспатча ищется в поле, которым лаунчер подписал терминал (`title`, по умолчанию — полный `dispatch id`).
2. Формат подписи проверяется один раз на живом запуске и фиксируется в design строкой-примером пары «title → dispatch id»; если формат не подтверждён, считается, что список не распознан (Requirement 1.8).
3. Kiro-диспатчи, запущенные терминальным лаунчером, входят в этот список по тому же правилу; отдельной ветки для Kiro нет.
4. Отсутствие `orca` в PATH, ошибка вызова или пустой список при непустом журнале `running` трактуются как «не распознан» и не закрывают строки.
