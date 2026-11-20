# Implementation Plan: backend-structure

Mode: refactor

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

- [ ] 1. W0: каркас, шим, паритет-гейт
  - Файлы: `serve.py`, `harness/__init__.py`, `harness/__main__.py`, `harness/app/cli.py`,
    `harness/config.py`, `tests/test_state_parity.py`, `tests/test_layering.py`,
    `tests/test_readonly.py`, `tests/fixtures/state-dir/**`, `tests/fixtures/golden/state.json`.
  - `--dump-state <dir>` печатает состояние и выходит; шим вызывает `harness.app.cli.main`;
    golden снят с текущего `serve.py`; список нормализуемых полей — в одном месте.
  - Приёмка: `py -3 serve.py --dump-state tests/fixtures/state-dir` совпадает с golden;
    `--selftest` зелёный; `test_layering` и `test_readonly` зелёные и падают на подложенном
    нарушении; сервер поднимается и отдаёт `/api/state`.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 2.1, 2.2, 2.3, 2.4, 2.5, 3.1, 3.2, 3.3_

- [ ] 2. W1: `util` + `domain`
  - Файлы: `harness/util/*.py`, `harness/domain/*.py`, `tests/test_domain_*.py`.
  - Перенос без правки логики; деньги и кредиты — с тестами на литералах; лимиты в одном модуле.
  - Приёмка: паритет; юнит-тесты покрывают `money` (сорта, раздача, курс), `credits` (ставки,
    покрытие), `limits` (чипы), `violations` (вычисляемость); импортов `os`/`json`/`sqlite3` в
    `domain` нет.
  - _Requirements: 4.1, 2.2_

- [ ] 3. W2: `sources`
  - Файлы: `harness/sources/*.py`, `tests/test_sources_*.py`.
  - Восемь источников, `SourceResult`, `fingerprint()` на каждый; `sources/external/` пока пуст
    (появится в `telemetry-plane`).
  - Приёмка: паритет; контрактный тест на каждый источник (поля, null-правила, битая строка →
    `Problem`, отсутствие файла → `present: false`); `fingerprint` меняется при правке файла и
    не меняется при повторном чтении.
  - _Requirements: 4.2_

- [ ] 4. W3: `views`
  - Файлы: `harness/views/*.py`, `tests/test_sections.py`.
  - `Snapshot`, `SnapshotBuilder`, `build_summary` разбит по блокам; `SECTION_REGISTRY`
    (секция → источники → стоимость → `lazy`); `?sections=` поддержан.
  - Приёмка: паритет полного ответа; `?sections=tasks` отдаёт только `tasks` + `revision`;
    тест секций доказывает полноту, достижимость и `lazy`.
  - _Requirements: 4.3_

- [ ] 5. W4: `app`
  - Файлы: `harness/app/*.py`, `harness/app/handlers/*.py`, `tests/test_http.py`.
  - `StateService` с мемо и мьютексом; `ETag`/`If-None-Match`; глобальные атрибуты обработчика
    исчезают; `EvalJobs` переезжает в `app/jobs.py` без изменения поведения.
  - Приёмка: паритет; `test_http` проверяет `/`, `/api/state`, `/health`, 304 на совпадающий
    `ETag`, отказ `POST /api/eval-run` при `--no-run`, отсутствие записи на диск.
  - _Requirements: 4.4, 3.3_

- [ ] 6. W5: `selftest` и удаление старого кода
  - Файлы: `harness/selftest/*.py`, `serve.py`.
  - 2 415 строк → модули по группам (`pricing`, `spend`, `sync`, `specs`, `account`, `overhead`,
    `freshness`, `status`); `--selftest-<group>`; старый `serve.py` удаляется.
  - Приёмка: `--selftest` печатает те же строки и возвращает те же коды; каждая группа
    запускается отдельно; `serve.py` ≤ 25 строк; паритет зелёный.
  - _Requirements: 4.5, 4.6, 5.1, 5.2_

- [ ] 7. W8: писатель журнала в пакет
  - Файлы: `harness/journal_writer.py`, `scripts/harness-db.py` (шим), `tests/test_harness_db.py`.
  - Код переезжает, скрипт остаётся точкой входа на старом пути.
  - Приёмка: `orca-orch.ps1` не меняется; `tests/test_harness_db.py` зелёный без правок;
    `harness-db.py init` на чистом файле создаёт схему; outbox работает.
  - _Requirements: 4.1_
