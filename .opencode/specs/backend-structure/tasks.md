# Implementation Plan: backend-structure

Mode: stabilize

_Tests: yes_

## Overview

Страглер-переезд `serve.py` в пакет `harness/`: восемь волн, каждая закрывается совпадением
`--dump-state` с golden-снимком. Поведение не меняется, клиент не трогается, старый код
удаляется только после паритета.

## Task Dependency Graph

```
{
  "waves": [
    {
      "id": "W0",
      "tasks": [
        "1"
      ],
      "dependsOn": []
    },
    {
      "id": "W1",
      "tasks": [
        "2"
      ],
      "dependsOn": [
        "W0"
      ]
    },
    {
      "id": "W2",
      "tasks": [
        "3"
      ],
      "dependsOn": [
        "W1"
      ]
    },
    {
      "id": "W3",
      "tasks": [
        "4"
      ],
      "dependsOn": [
        "W2"
      ]
    },
    {
      "id": "W4",
      "tasks": [
        "5"
      ],
      "dependsOn": [
        "W3"
      ]
    },
    {
      "id": "W5",
      "tasks": [
        "6"
      ],
      "dependsOn": [
        "W4"
      ]
    },
    {
      "id": "W8",
      "tasks": [
        "7"
      ],
      "dependsOn": [
        "W0"
      ]
    }
  ]
}
```

**Это первая спека в очереди.** Деньги и метрики переписываются поверх готовой структуры, а не в
`serve.py`: иначе один и тот же код пришлось бы править дважды.


## Tasks

- [x] 1. W0: каркас, шим, паритет-гейт
  - Файлы: `serve.py`, `_legacy/serve_core.py` (переезд `git mv`), `harness/__init__.py`,
    `harness/__main__.py`, `harness/app/cli.py`, `harness/config.py`,
    `tests/test_state_parity.py`, `tests/test_layering.py`, `tests/test_readonly.py`,
    `tests/test_module_budget.py`, `tests/fixtures/state-dir/**`,
    `tests/fixtures/golden/state.json`, `tests/fixtures/golden/selftest.txt`.
  - Три диспатча: W0a — `git mv serve.py _legacy/serve_core.py` без правок логики, шим на
    `sys.exit(main())`, `cli.py` (argv, `--dump-state`/`--now`, делегирование в
    `serve_core.main(argv)`, `allow_run=False` в дампе), проброс `now` из `build_state` в
    `build_sync`/`build_summary`/`build_claims`/`build_specs_on_disk`; W0b — фикстура
    `state-dir`, `normalize()`, `golden/state.json` (нормализованный), `test_state_parity`;
    W0c — `test_layering`, `test_readonly`, `test_module_budget` (self-test на tempfile,
    корень сканирования — параметр) и `golden/selftest.txt`.
  - Приёмка: `py -3 serve.py --dump-state tests/fixtures/state-dir --now 2026-11-20T12:00:00Z`
    совпадает с golden, второй прогон побайтово равен первому; каждый перечисленный в списке
    нормализации путь действительно заменён в выводе; `--selftest` на фикстуре совпадает с
    `golden/selftest.txt` после замены пути на `<FIXTURE>`; `test_layering`, `test_readonly` и
    `test_module_budget` зелёные и падают на подложенном нарушении во временном пакете; сервер
    поднимается и отдаёт `/api/state`; `serve.py` ≤ 25 строк; `_legacy/` вне `harness/`.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 2.1, 2.2, 2.3, 2.4, 2.5, 3.1, 3.2, 3.3, 5.1, 5.2, 5.3, 5.4_

- [x] 2. W1: `util` + `domain`
  - Файлы: `harness/util/*.py`, `harness/domain/*.py`, `tests/test_domain_*.py`,
    `tests/fixtures/credits-sample.jsonl` (образец накопительных `usage_summary`).
  - Перенос без правки логики; деньги и кредиты — с тестами на литералах фикстуры; лимиты в
    одном модуле.
  - Приёмка: паритет; юнит-тесты покрывают `money` (сорта, раздача, курс), `credits` (ставки,
    покрытие), `limits` (чипы), `violations` (вычисляемость); дефекты денег закреплены
    литералами на фикстуре (`usage_summary` суммируется, а не берётся финальное значение;
    строки леджера и журнала по одной задаче расходятся) — живые числа в тестах не
    используются; импортов `os`/`json`/`sqlite3` в `domain` нет.
  - _Requirements: 4.1, 2.2_

- [x] 3. W2: `sources`
  - Файлы: `harness/sources/*.py`, `tests/test_sources_*.py`.
  - Восемь источников, `SourceResult`, `fingerprint()` на каждый; каталог `sources/external/`
    не создаётся до `telemetry-plane`.
  - Приёмка: паритет; контрактный тест на каждый источник (поля, null-правила, битая строка →
    `Problem`, отсутствие файла → `present: false`); `fingerprint` меняется при правке файла и
    не меняется при повторном чтении.
  - _Requirements: 4.2_

- [x] 4. W3: `views`
  - Файлы: `harness/views/*.py`, `tests/test_sections.py`.
  - `Snapshot`, `SnapshotBuilder`, `build_summary` разбит по блокам; `SECTION_REGISTRY`
    (секция → источники → стоимость → `lazy`); `?sections=` поддержан.
  - Ключ секции — это ключ payload: строки задач называются `ledger`, а не `tasks` (`tasks` —
    понятие экрана, в данных его нет). Выбор возвращает подмножество payload и никогда не
    переименовывает ключи.
  - `lazy` — **уровень ответа**, а не чтения: `?sections=ledger` возвращает только запрошенные
    секции, но снимок по-прежнему собирается целиком. Чтение по запросу появится в W4 вместе с
    `StateService` (мемо на 2 с), иначе `Snapshot` перестаёт быть единственным входом
    представлений. Отклонение зафиксировано здесь, а не в отчёте воркера.
  - Приёмка: паритет полного ответа; `?sections=ledger` отдаёт только `ledger` (без `revision`
    до W4); тест секций доказывает полноту реестра в обе стороны, достижимость каждой секции и
    то, что в узком ответе дорогих блоков нет — проверкой самого ответа, а не полей реестра.
  - _Requirements: 4.3_

- [x] 5. W4: `app`
  - Файлы: `harness/app/*.py`, `harness/app/handlers/*.py`, `tests/test_http.py`.
  - `StateService` с мемо и мьютексом; `ETag`/`If-None-Match`; глобальные атрибуты обработчика
    исчезают; `EvalJobs` переезжает в `app/jobs.py` без изменения поведения.
  - `revision` описывает **отдаваемый payload**, а не сырой снимок: он считается по
    нормализованному ответу через общий список волатильных путей
    (`harness/views/volatile.py`), который использует и паритет-тест. Иначе в хеш попадают
    метки времени (`ledgerAt`, `orcaAt`, `specsOnDisk.items[].mtime`) и `revision` меняется
    при каждом checkout. Отклонение от `design.md` (`snapshot() -> (Snapshot, revision)`):
    снимок остаётся снимком, `revision` считает сборка payload. Зафиксировано здесь.
  - Приёмка: паритет; `test_http` проверяет `/`, `/api/state`, `/health`, 304 на совпадающий
    `ETag`, отказ `POST /api/eval-run` при `--no-run`, отсутствие записи на диск.
  - Отклонение (W4a): плотность тестов волны 587 строк на ~280 строк продакшна — выше
    потолка 0,8 режима `stabilize`. После сжатия повествования отношение всё ещё выше;
    снижать его дальше можно только удалением проверок (17 тестов, 41 `assert` — все
    поведенческие: мемо, TTL, стабильность `revision`, мьютекс, кросс-процессное равенство).
    Принято с отклонением: настоящий тест важнее числа.
  - _Requirements: 4.4, 3.3_

- [x] 6. W5: `selftest` и удаление старого кода
  - Файлы: `harness/selftest/*.py`, `_legacy/serve_core.py` (удаление), `serve.py`,
    `tests/test_module_budget.py`.
  - 2 415 строк → модули по группам (`pricing`, `spend`, `sync`, `specs`, `account`, `overhead`,
    `freshness`, `status`); `--selftest-<group>`; `_legacy/` удаляется целиком.
  - **Разбито на два диспатча (замер 21.11.2026).** В носителе 73 определения: 32 побайтовых дубля
    того, что уже есть в `harness/` (1 500 строк), 23 с тем же именем и другим телом (239), 18 только
    в носителе (2 558 — десять самопроверок и восемь функций без дома в пакете). `payload.py` берёт
    из носителя 14 имён, поэтому удаление каталога до отвязки сломало бы сервер. Отсюда W5a
    (отвязать `app` от носителя, перенести восемь функций, удалить 55 дублей) и W5b (самопроверки,
    `_legacy/` целиком). Дополнительно: `selftest_spend` (523 строки) и `selftest_sync` (456)
    превышают бюджет модуля в 400 строк, поэтому при переносе их придётся делить — иначе
    `test_module_budget` не станет зелёным с пустым `ALLOWED`.
  - **Два вывода из гейта W5b (21.11.2026).** Первый: deep-гейт поставил блокер «группа `credit`
    есть в `GROUPS`, но `run_all` её не вызывает, значит `--selftest` молча пропускает проверки
    кредитов». Блокер опровергнут замером: `credit` вызывается **изнутри** `pricing` — так было и в
    носителе (строка 995 `selftest()`), и сейчас; прогон `--selftest` на фикстуре печатает ровно
    семь строк `credits-total`, столько же, сколько в `golden/selftest.txt`, и пять `build-status`.
    `--selftest-credit` — отдельный выключатель, дублирующий то, что `pricing` уже покрывает.
    Вердикт закрыт переопределением (`-Verdict APPROVED`), потому что единственный блокер ложен.
    Второй: после удаления `_legacy/` в существующих копиях остаётся каталог с `__pycache__`, и
    Python импортирует его как namespace-пакет — `test_selftest_groups` справедливо падает на
    «носитель больше не импортируется». Свежий клон не затронут; в рабочей копии каталог надо снести.
  - Приёмка: `--selftest` на фикстуре совпадает с `golden/selftest.txt` построчно и по кодам;
    каждая группа запускается отдельно; `serve.py` ≤ 25 строк; `_legacy/` больше нет; паритет
    зелёный; `test_module_budget` зелёный, `ALLOWED` пуст.
  - _Requirements: 4.5, 4.6, 5.4_

- [x] 7. W8: писатель журнала в пакет
  - Файлы: `harness/journal_writer.py`, `scripts/harness-db.py` (шим), `tests/test_harness_db.py`.
  - Код переезжает, скрипт остаётся точкой входа на старом пути.
  - Приёмка: `orca-orch.ps1` не меняется; `tests/test_harness_db.py` зелёный без правок;
    `harness-db.py init` на чистом файле создаёт схему; outbox работает.
  - _Requirements: 6.1, 6.2, 6.3_
