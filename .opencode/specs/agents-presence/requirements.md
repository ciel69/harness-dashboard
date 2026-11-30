# Requirements: agents-presence

Scope: один блок и его данные — `agents.presence` под путём `summary.presence`: строки сессий с точным возрастом последнего события и матрица «агент × проект». Страницы, маршрута и навигации в этой спеке нет: они в `agents-page`, которая потребляет этот блок.

Tests: `mvp` — один владеющий тест на поведение: граница «активен/простаивает», субагент, матрица, негативные случаи.

Tier: T2 — новый коллектор и аддитивный путь; схема БД не меняется (расширяется только список колонок существующего чтения), деньги не пересчитываются.

Parent: `.opencode/specs/metrics-sections/requirements.md` (`summary.agents` — владелец продуктовых чисел роли, здесь они не считаются), `.opencode/specs/sif-block/requirements.md` (общий реестр, `views/volatile.py`, `tests/test_blocks_complete.py`, `tests/test_http.py`, оба золотых файла и таблица блоков). Overlaps: **`agents-live`** остановлена владельцем и разбита на эту спеку и `agents-page` (`agents-live/tasks.md` → `Status: superseded`); задача 1 той спеки — эта задача, её содержимое не меняется, кроме источника строк (R2). **`board-readability`** уже разбита на `coverage-panel-surface` и `board-number-rule`. **`sif-block`** — по файлам: `registry.py`, `views/volatile.py`, `test_blocks_complete.py`, `test_http.py`, оба золотых файла, таблица блоков; порядок ревью — `sif-block` первым.

Data impact: аддитивно — новый путь `summary.presence`; `SESSION_COLUMNS` в `harness/sources/journal.py` расширяется шестью колонками, которые уже есть в таблице `sessions`; `Snapshot` не меняется; схема `harness.db` не трогается.

## Требования

### Requirement 1: Кто работает сейчас — по строке на сессию

#### Acceptance Criteria

1. `rows[]` — все строки чтения `journalSessions` с известным `last_event_at`, включая простаивающие, по одной на сессию, с полями `agent`, `role`, `runtime`, `models`, `repo` или `(catalog)`, `spec`, `taskKey`, `ageMinutes`, `active`, `subagent`, `parentSessionId`, `liveness`.
2. `ageMinutes` = `now − last_event_at` в целых минутах. Нет `last_event_at` — `ageMinutes: null` и `active: false`; метка впереди `now` (отрицательный возраст) — тоже `active: false` и прочерк вместо числа минут, а не «-5 мин»: будущее событие не доказывает, что работа идёт.
3. Единственное правило активности: `active = ageMinutes <= thresholdMinutes`, порог по умолчанию 10 минут (решение владельца) и отдаётся в данных как `thresholdMinutes`. Второго правила «активности» в спеке нет.
4. `liveness` берётся из журнала **как факт**: печатается как есть, на `active` не влияет и в вебе не пересчитывается по `last_event_at` — одно правило живости на проект уже есть.
5. Субагент (непустой `parent_session_id`) идёт **своей строкой** с `subagent: true` и `parentSessionId`; сворачивание в родителя запрещено — иначе работа `explore`/`reviewer` выглядела бы как работа того, кто его запустил.
6. Порядок детерминирован: `ageMinutes` по возрастанию (строки без возраста — последними), затем `agent`, затем `id` сессии, чтобы строки не прыгали между обновлениями.

### Requirement 2: Источник строк — узкое чтение, которое расширяется

#### Acceptance Criteria

1. Коллектор объявляет `needs=("journalSessions",)`: таблица `sessions` журнала читается под этой меткой (`harness/app/blocks/reads.py:50-53`; образец — `harness/app/blocks/collectors/sessions.py:29,38`), а `journal` — это диспатчи и гейты. Чтение вне замыкания `needs` бросает `UndeclaredRead` (`guarded.py:73-75`). Это же значение опубликовано в таблице блоков (`.opencode/specs/live-dashboard/design.md:148`), и `tests/test_blocks_complete.py:144` сверяет `list(descriptor.needs)` с ней **буквально**.
2. Шесть нужных полей в этом чтении сейчас отсутствуют: `SESSION_COLUMNS` (`harness/sources/journal.py:57-61`) выбирает `id`, `runtime`, `session_id`, `models_json`, `purpose`, `credits`, `credit_kind`, `started_at`, `ended_at`, `dispatch_id`, `agent`, `role`, `origin`, `attrs_json` — ни `last_event_at`, ни `liveness`, ни `repo`, ни `spec`, ни `task_key`, ни `parent_session_id`. Колонки в таблице **есть** (схема `harness/journal_writer/schema.py`, таблица `sessions`), поэтому задача расширяет `SESSION_COLUMNS` этими шестью именами, а `harness/sources/journal.py` входит в файлы задачи. Второго чтения той же таблицы не заводится.
3. `Snapshot` не расширяется: коллектор берёт данные как `ctx.reads.read("journalSessions").data` (`guarded.py:82-84`), то есть `{"sessions", "warnings"}`, и `harness/views/state.py` этой спекой не правится.

### Requirement 3: Матрица «агент × проект»

#### Acceptance Criteria

1. `matrix[]` строится из того же массива строк, а не вторым проходом: `agent`, `repo`, `sessions` (число строк пары) и `live` (число строк с `active: true`, то есть того же единственного правила R1.3).
2. Каталог без проекта показывается отдельной строкой `(catalog)`, а не прячется.

### Requirement 4: Форма блока, регистрация и маски

#### Acceptance Criteria

1. Блок несёт ровно один путь `summary.presence` и ровно три ключа: `thresholdMinutes`, `rows`, `matrix`. Предупреждения идут через `BlockResult.warnings`, а не ключом данных. Путь — `summary.presence`, **не** `summary.agents.presence`: `summary.agents` принадлежит `agents.summary` (`collectors/agents.py:52`), а вложенный путь реестр считает конфликтом (`registry.py:64-85`) и бросает `ValueError` на импорте (`tests/test_blocks_registry.py:98`).
2. Блок зарегистрирован под идентификатором `agents.presence`; модуль `presence` стоит в `COLLECTOR_MODULES` **сразу после** `agents`, `EXPECTED["presence"] = ("agents.presence",)`. Строка `agents.presence` в таблице `.opencode/specs/live-dashboard/design.md` уже лежит на ветке в этой позиции — её пишет architect, задача её только читает как ожидание теста. Перечень 20 → 21 (20 зарегистрированных блоков после мержа `sif-block`), `carries`/`needs`/`clock`/`slow`/`inline` сверяются с таблицей.
3. Переменные величины не попадают в ревизию, но остаются в золотом снимке: снимок снимается с замороженным `--now` (`tests/test_state_parity.py:131`), поэтому три пути идут в `HASH_MASKS` — `summary.presence.rows[].ageMinutes`, `summary.presence.rows[].active`, `summary.presence.matrix[].live`. `VOLATILE` не трогается: там значение стало бы `<volatile>` навсегда. `liveness` не маскируется — это факт данных.
4. `py -3 -m harness --selftest` — код 0; золотой снимок пересобран через `refresh_golden.py` и сверен `test_state_parity.py`, diff приложен к отчёту.

### Requirement 5: Владеющие тесты

#### Acceptance Criteria

1. `tests/test_views_presence.py` утверждает: границу 9 минут → `active: true`, 11 минут → `active: false` при точном `ageMinutes`; субагента отдельной строкой с родителем; `repo` пуст → `(catalog)`; отсутствующий `last_event_at` → `null` и `active: false`; совпадение `matrix[]` с `rows[]` по счёту; детерминированный порядок при переставленном входе; пустой журнал → пустой блок без исключения; `liveness` равен журнальному значению, а не пересчитан.
2. Негативные случаи названы и покрыты: `agent`/`role` = `null` (журнал это допускает — `role` есть только у диспатча, `journal_writer/schema.py:78`) печатается прочерком и не ломает строку; метка `last_event_at` впереди `now` не делает строку активной (R1.2); пустой журнал не даёт ни одной строки и не падает.

## Glossary

- **Сессия** — строка `sessions` журнала: один процесс агента со своими агентом, ролью, проектом и живостью.
- **Активен** — `ageMinutes <= thresholdMinutes`; других определений нет.
- **Субагент** — сессия с непустым `parent_session_id`.

## Assumptions

1. Таблица `sessions` уже содержит все шесть полей, которых не хватает чтению; расширение `SESSION_COLUMNS` — выбор колонок, а не миграция.
2. Порог 10 минут — решение владельца; он не совпадает с `stall` (`GAP_MIN_HOURS = 0.5 ч`), потому что отвечает на другой вопрос (живость сессии, а не дыра в занятости репозитория).
3. Строки `sessions` приходят из того же журнала, который уже читают другие блоки; новых источников и внешних вызовов нет.

## Non-Goals

1. **Не рисовать страницу** и не заводить маршрут — это `agents-page`.
2. **Не считать продуктовые числа роли** — владелец `summary.agents`; здесь они не пересчитываются.
3. **Не пересчитывать `liveness`** в вебе или в коллекторе (R1.4).
4. **Не сворачивать субагентов** в родителя (R1.5).
5. **Не менять схему `harness.db`** и не добавлять чтение той же таблицы вторым способом (R2.2).
