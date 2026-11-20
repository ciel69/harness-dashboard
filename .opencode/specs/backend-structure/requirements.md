# Requirements: backend-structure

Scope: один серверный слой (`serve.py` → пакет `harness/`), поведение и контракт `/api/state` не меняются.

## Цель

`serve.py` — 7 537 строк и 134 top-level определения, из них 2 415 строк самопроверок; в нём
одновременно живут константы, парсинг, чтение семи источников, оценка кредитов, денежная
арифметика, скан спек, чтение SQLite, HTTP, фоновые задания и тесты. Плоскость телеметрии
добавит ещё 2–3 тысячи строк.

Цель: пакет `harness/` из ~50 модулей по 150–400 строк с четырьмя слоями и проверяемыми
границами, при **неизменном** поведении: клиент не переписывается, `/api/state` совпадает
байт-в-байт после нормализации волатильных полей.

Нормативный документ: `docs/backend-architecture.md`.

### Requirement 1: Пакет, шим и паритет

#### Acceptance Criteria

1. WHEN создаётся пакет THE `serve.py` SHALL остаться точкой входа не длиннее 25 строк и
   вызывать `harness.app.cli.main`, сохраняя `py -3 serve.py --port N --state-dir … --selftest`.
2. WHEN запускается `py -3 serve.py --dump-state <dir>` THE сервер SHALL напечатать JSON
   состояния в stdout и завершиться с кодом 0, не открывая порт.
3. WHEN сравнивается новый код со старым THE `tests/test_state_parity.py` SHALL сравнивать
   вывод `--dump-state` на фикстуре `tests/fixtures/state-dir/` с `tests/fixtures/golden/state.json`
   после нормализации только полей из явного списка (`generatedAt`, `freshness.*`, `build.mtime`).
4. WHEN поле нормализуется THE оно SHALL быть перечислено в одном списке с причиной; тест SHALL
   падать, если список изменился без правки golden-файла.
5. WHEN поведение изменяется намеренно THE golden-файл SHALL обновляться отдельным коммитом,
   который явно называет изменённые поля.

### Requirement 2: Границы слоёв

#### Acceptance Criteria

1. WHEN проверяется архитектура THE `tests/test_layering.py` SHALL разбирать AST и падать на
   импорте из запрещённого слоя по таблице: `domain → util, domain`; `sources → util,
   domain.models, sources`; `views → util, domain, views`; `telemetry → util, domain,
   sources.base, telemetry`; `app → всё`; `util → util`.
2. WHEN `domain` импортирует `os`, `json` или `sqlite3` THE тест SHALL падать.
3. WHEN что-то кроме `app` импортирует `http.server` THE тест SHALL падать.
4. WHEN `subprocess` встречается вне `app/jobs.py` и `sources/external/` THE тест SHALL падать.
5. WHEN тест проверяется на самом себе THE он SHALL ловить подложенный запрещённый импорт во
   временном файле (иначе это не тест, а пожелание).

### Requirement 3: Read-only как свойство конструкции

#### Acceptance Criteria

1. WHEN проверяется запись THE `tests/test_readonly.py` SHALL падать на `open(...)` с режимом
   записи, `os.remove`, `shutil.rmtree` и на `sqlite3.connect` без `mode=ro` в любом модуле
   пакета, кроме явного списка исключений.
2. WHEN исключение добавляется THE оно SHALL быть в одном списке с комментарием, почему.
3. WHEN сервер отвечает на `POST /api/eval-run` THE это SHALL оставаться единственным путём,
   который запускает процесс, и он SHALL быть выключен при `--no-run` и вне loopback.

### Requirement 4: Переезд без изменения поведения

#### Acceptance Criteria

1. WHEN переезжает `util` и `domain` THE функции SHALL переноситься без правки логики — **включая
   известные дефекты денег** (суммирование накопительных кредитов, траты по проекту из строк
   задач, отсутствие сортов): переезд сохраняет поведение, а не исправляет его. Исправление —
   спека `money-truth`, которая выполняется после волны 5 и обновляет паритет намеренно.

2. WHEN переезжают источники THE каждый SHALL отдавать `SourceResult{data, problems, present}`
   и `fingerprint()` (mtime+size или `MAX(events.id)`), не меняя формата данных.
3. WHEN переезжают представления THE `build_summary` (374 строки) SHALL распасться на функции по
   блокам ответа, а `Snapshot` SHALL стать единственным входом представлений.
4. WHEN переезжает транспорт THE `StateService` SHALL держать мемо на 2 с и мьютекс; глобальные
   `DashboardHandler.paths/.cache/.allow_run` SHALL исчезнуть.
5. WHEN делится selftest THE `--selftest` SHALL печатать те же строки и возвращать те же коды,
   что до переезда; появляется `--selftest-<group>`.
6. WHEN волна завершена THE старый код SHALL удаляться только после совпадения паритета.

### Requirement 5: Бюджет модуля

#### Acceptance Criteria

1. WHEN модуль превышает 400 строк THE гейт SHALL требовать обоснования или разбиения.
2. WHEN модуль содержит больше трёх классов THE это SHALL быть поводом проверить, не два ли
   модуля внутри.

## Non-Goals
- Не меняется контракт `/api/state` (кроме аддитивных полей, объявленных в спеке).
- Не меняются зависимости: только стандартная библиотека Python 3.
- Не переписывается клиент: `src/main.js` остаётся как есть (отдельная спека про Vue).
- Не меняется писатель журнала `scripts/harness-db.py` до волны 8.
