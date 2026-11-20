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
2. WHEN запускается `py -3 serve.py --dump-state <dir> [--now <ISO8601>]` THE сервер SHALL
   напечатать в stdout ровно один JSON-объект — `json.dumps(state, sort_keys=True,
   ensure_ascii=False, indent=2)` плюс один завершающий перевод строки, кодировка UTF-8 —
   завершиться с кодом 0 и не открывать порт.
3. WHEN состояние зависит от текущего времени THE `build_state` SHALL принимать необязательный
   `now` и передавать его в `build_sync`, `build_summary`, `build_claims` и `build_specs_on_disk`
   (эти две последние читают часы внутри и обязаны получить параметр); при `now=None` поведение
   SHALL оставаться прежним (реальные UTC-часы). `now` принимается как `datetime`, `date` или
   ISO-8601 со суффиксом `Z`.
4. WHEN сравнивается новый код со старым THE `tests/test_state_parity.py` SHALL сравнивать
   вывод `--dump-state tests/fixtures/state-dir --now 2026-11-20T12:00:00Z` с
   `tests/fixtures/golden/state.json` после нормализации **только** полей из закрытого списка:
   `generatedAt`; `summary.build.*`; `summary.freshness.*`;
   `summary.specsOnDisk.items[].mtime`; `summary.specsOnDisk.items[].stale`;
   `summary.specsOnDisk.stale`. Golden хранит **нормализованный** дамп, а не сырой. Тест SHALL
   запускаться через `py -3 tests/test_state_parity.py` (unittest; pytest в окружении нет, а
   non-goals запрещают новые зависимости).
5. WHEN поле нормализуется THE каждая запись списка SHALL иметь причину; вайлдкард разрешён
   только для целого блока, который целиком производен от mtime (`summary.build.*`,
   `summary.freshness.*`), и считается одной записью. Тест SHALL падать, если список изменился
   без правки golden-файла, и SHALL проверять, что каждый перечисленный путь действительно
   заменён маркером в нормализованном выводе.
6. WHEN поведение изменяется намеренно THE golden-файл SHALL обновляться отдельным коммитом,
   который явно называет изменённые поля.
7. WHEN `--selftest` переносится в пакет (W5) THE его вывод на фикстуре SHALL сравниваться с
   `tests/fixtures/golden/selftest.txt`, снятым в W0 с того же кода, после замены абсолютного
   пути фикстуры на `<FIXTURE>` (иначе эталон машинно-зависим), и коды возврата SHALL совпадать.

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
   Дефекты закрепляются литеральными тестами **на коммитнутой фикстуре**, а не на живом
   `state-dir` (живой каталог растёт с каждой сессией, и литерал покраснеет сам): в фикстуре
   лежит образец накопительных `usage_summary` и пара строк леджера/журнала с известными
   числами. Спека `money-truth` — единственный владелец и паритета, и этих литералов: она
   обновляет и то, и другое одним коммитом, помечая каждое изменённое число как исправленный
   дефект.

2. WHEN переезжают источники THE каждый SHALL отдавать `SourceResult{data, problems, present}`
   и `fingerprint()` (mtime+size или `MAX(events.id)`), не меняя формата данных.
3. WHEN переезжают представления THE `build_summary` (374 строки) SHALL распасться на функции по
   блокам ответа, а `Snapshot` SHALL стать единственным входом представлений.
4. WHEN переезжает транспорт THE `StateService` SHALL держать мемо на 2 с и мьютекс; глобальные
   `DashboardHandler.paths/.cache/.allow_run` SHALL исчезнуть.
5. WHEN делится selftest THE `--selftest` на фикстуре SHALL печатать те же строки и возвращать
   те же коды, что до переезда, — сверка идёт с `tests/fixtures/golden/selftest.txt`, снятым в
   W0; появляется `--selftest-<group>`.
6. WHEN волна завершена THE старый код SHALL удаляться только после совпадения паритета.

### Requirement 5: Бюджет модуля

#### Acceptance Criteria

1. WHEN проверяется размер модуля THE `tests/test_module_budget.py` SHALL падать на любом
   модуле пакета длиннее 400 строк, которого нет в закрытом списке `ALLOWED` (модуль → причина
   и волна, в которой он делится).
2. WHEN модуль содержит больше трёх классов верхнего уровня THE тот же тест SHALL падать, если
   модуль не внесён в `ALLOWED` с причиной «один модуль, классы — части одного значения».
3. WHEN список `ALLOWED` меняется THE это SHALL быть видно в диффе приёмки: запись добавляется
   только вместе с причиной, а не молча.
4. WHEN волна завершена THE каждая запись `ALLOWED` для модулей этой волны SHALL исчезнуть.

### Requirement 6: Писатель журнала переезжает в пакет

#### Acceptance Criteria

1. WHEN переезжает `scripts/harness-db.py` THE код SHALL жить в `harness/journal_writer.py`, а
   `scripts/harness-db.py` SHALL остаться точкой входа на старом пути (тонкий шим с тем же CLI).
2. WHEN `orca-orch.ps1` вызывает писатель THE он SHALL продолжать работать без правок скрипта —
   путь, аргументы и вывод не меняются.
3. WHEN создаётся чистая база THE `harness-db.py init` SHALL создавать ту же схему, и
   `tests/test_harness_db.py` SHALL оставаться зелёным без правок.

## Non-Goals
- Не меняется контракт `/api/state` (кроме аддитивных полей, объявленных в спеке).
- Не меняются зависимости: только стандартная библиотека Python 3.
- Не переписывается клиент: `src/main.js` остаётся как есть (отдельная спека про Vue).
- Не меняется писатель журнала `scripts/harness-db.py` до волны 8.
