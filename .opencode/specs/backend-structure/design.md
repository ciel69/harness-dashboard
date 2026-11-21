# Design: backend-structure

## Решение

Страглер-переезд: `serve.py` остаётся точкой входа, код переезжает волнами, каждая волна
закрывается **совпадением паритета** `--dump-state` с golden-файлом. Старый код удаляется
только после совпадения.

Целевая структура повторяет `docs/backend-architecture.md`, раздел 3. Здесь — то, что нужно
для реализации.

## Дерево (после волны 5)

```
serve.py                     # 25 строк: from harness.app.cli import main; sys.exit(main())
_legacy/serve_core.py        # переходный носитель: git mv serve.py, живёт до W5, вне пакета
harness/
  config.py                  # Settings, resolve_paths
  util/       numbers.py timeutil.py paths.py jsonl.py
  domain/     models.py limits.py violations.py money.py credits.py account.py efficiency.py
  sources/    base.py cache.py ledger.py rules.py reviews.py evals.py overhead.py
              pricing.py account.py orca.py journal.py specs_on_disk.py
  views/      sections.py state.py summary.py spend.py activity.py projects.py
              overhead.py specs.py sync.py status.py freshness.py
  app/        cli.py container.py server.py jobs.py handlers/{state,static,health,eval_runs}.py
  selftest/   runner.py + по модулю на группу свойств
tests/
  test_layering.py test_readonly.py test_state_parity.py test_module_budget.py
  test_domain_*.py test_sources_*.py test_http.py
  fixtures/state-dir/ fixtures/golden/{state.json,selftest.txt}
```

**Носитель старого кода.** `serve.py` обязан стать шимом на 25 строк уже в W0, но 7 537 строк
никуда не денутся до W5. Решение: `git mv serve.py _legacy/serve_core.py` — код переезжает без
правок (перенос истории git, а не копия), а волны W1–W5 вырезают из него куски по карте переезда.

**Носитель лежит вне пакета, и это принципиально.** Если положить 7 537 строк внутрь `harness/`,
придётся внести файл в исключения `test_layering`, `test_readonly` и `test_module_budget` — и все
три теста на пять волн перестанут что-либо проверять, потому что весь живой код будет в
исключении. Поэтому `_legacy/` — каталог в корне репозитория: тесты сканируют только `harness/`,
исключений не нужно ни одного, а на W5 `_legacy/` удаляется целиком.

`harness/app/cli.py` разбирает argv, обслуживает `--dump-state`/`--now` и во всех остальных случаях
вызывает `serve_core.main(argv)` — то есть ровно тот `main`, что был в `serve.py`, включая
`--selftest` и запуск сервера.



## Паритет

```
py -3 serve.py --dump-state tests/fixtures/state-dir --now 2026-11-20T12:00:00Z > /tmp/now.json
py -3 tests/test_state_parity.py          # unittest, pytest в окружении нет
```

`--dump-state` печатает ровно один JSON-объект: `json.dumps(state, sort_keys=True,
ensure_ascii=False, indent=2)` плюс завершающий перевод строки, UTF-8, код возврата 0, порт не
открывается. Точка вставки — до `resolve_paths`/`serve_forever`, рядом с `--selftest`.
Перед сборкой состояния дамп выставляет `allow_run = False`: CLI — не сервер, и без этого поле
приходило бы из глобального атрибута обработчика (сегодня `False` случайно, после W4 — как
получится).

### Часы: инъекция вместо нормализации

Тест, который сравнивает два чтения реальных часов, падает на первом же прогоне в другой день.
Поэтому часы инжектируются, а нормализуется только то, что действительно происходит от mtime:

- `build_state(paths, cache=None, now=None)` передаёт `now` в `build_sync`, `build_summary`,
  `build_claims` и `build_specs_on_disk`. Первые три (кроме `build_claims`) уже принимают `now`;
  `build_claims(tasks, spec_map, starts=None)` и `build_specs_on_disk(items, rows, warnings=None)`
  читают часы внутри (проверено: `dt.datetime.now(dt.timezone.utc)` в теле обеих) и получают
  параметр `now=None` в этой же волне. При `now=None` поведение прежнее.
- Инъекция закрывает: `summary.activity.year`, `summary.days[]`, `summary.weeks[]`,
  `summary.spend.providers[]`, `summary.spend.unattributedTodayRub`,
  `claim.minutesSinceStart`, `claim.stale`, `summary.sync.stalledKeys`,
  `summary.sync.stallMinutes`, `summary.specsOnDisk.items[].stale`.
- Нормализуются восемь записей. У каждой один источник изменчивости: mtime файла, наличие `dist/`
  или состояние **вне фикстуры** — то, что инжектировать значило бы инжектировать всю машину:

| Запись | Почему (и почему вайлдкард) |
|---|---|
| `generatedAt` | часы запроса; при `--now` фиксирован, но серверный путь идёт по реальным часам |
| `summary.build.*` | весь блок описывает `dist/`: `changed[]` зависит от mtime исходников против манифеста, `builtAt` — из манифеста, `status` — от наличия `dist/` (в свежем клоне его нет) |
| `summary.freshness.*` | весь блок производен от mtime файлов состояния |
| `summary.specsOnDisk.items[].mtime` | mtime `tasks.md` в клоне |
| `summary.specsOnDisk.items[].stale` | тот же mtime против «сегодня» |
| `summary.specsOnDisk.stale` | счётчик того же |
| `orcaSpaces` | читает машинный `ORCA_STATE` (`orca-orch.json`), а не файл фикстуры — на другой машине список другой |
| `evalTasks` | читает `tasks.json` харнесс-лабы, а не файл фикстуры |

Golden хранит **нормализованный** дамп: `normalize()` заменяет каждую перечисленную запись
литералом `<volatile>`, и тест падает, если в списке появился путь, который нормализация не
заменила. Любое другое поле — часть контракта: расхождение валит тест.

**Эталоны байт-стабильны, и это обеспечивается репозиторием, а не надеждой.** `core.autocrlf=true`
и отсутствие `.gitattributes` означают, что при checkout любой текстовый файл получит CRLF, а
`--selftest` печатает LF: сравнение построчно падает на ровном месте и только в свежем клоне.
Поэтому `tests/fixtures/**` помечается `-text` (git не трогает содержимое), а тест дополнительно
читает эталон с универсальными переводами строк, чтобы CRLF-версия тоже проходила.

Фикстура `state-dir`: леджер 6 строк, правила 3, отзыв 1, эвал 1, overhead 4 строки, журнал на 3
задачи, цена кредитов 1 тариф + 1 FX, две спеки на диске (одна битая). Рядом —
`tests/fixtures/golden/selftest.txt`: вывод `--selftest` на этой же фикстуре, снятый в W0 и
сверяемый в W5.


## Границы

`tests/test_layering.py` строит граф импортов из AST и сверяет с таблицей требований 2.1–2.4.
Проверяющая функция принимает **корень сканирования** параметром (`scan(root: Path)`), а не
жёстко зашитый `harness/`: иначе подложенный файл не подхватится. Тест обязан самопроверяться: во
временном каталоге (`tempfile.TemporaryDirectory`) создаётся пакет с `domain/x.py`, содержащим
`import os`, и тест на нём падает. То же для `test_readonly`: параметр `root` и temp-пакет с
`open(path, "w")` внутри `domain/`.

**Почему `views` читает `sources`, но только одним файлом.** Снимок собирается из источников, а
рендеринг обязан получать готовый `Snapshot` — иначе «единственный вход представлений» невозможно
проверить. Поэтому ребро `views → sources` открыто ровно для `views/state.py`, и требование 2.7
проверяет, что ни один другой модуль `views/` источники не трогает: читающая и рендерящая
половины различаются не на словах, а тестом.

`tests/test_module_budget.py` — реальный тест, а не пожелание: любой модуль `harness/` длиннее
400 строк или с более чем тремя классами верхнего уровня падает, если его нет в закрытом словаре
`ALLOWED` (путь → причина и волна, в которой он делится). Появляется в W0 вместе с пакетом: в W0
пакет пуст, `ALLOWED` пуст, тест зелёный — и остаётся зелёным на каждой волне. `_legacy/` вне
сканирования, поэтому исключение для носителя не нужно.


## Контракты, которые меняются

Не только переезд — три вещи чинятся по существу:

```python
@dataclass(frozen=True)
class SourceResult(Generic[T]):
    data: T
    problems: list[Problem]     # {code, source, detail}
    present: bool

@dataclass(frozen=True)
class Snapshot:
    generated_at: str
    ledger: list[LedgerRow]
    rules: list[Rule]
    reviews: list[Review]
    evals: list[EvalRun]
    overhead: list[OverheadRow]
    dispatches: list[Dispatch]
    journal: JournalState | None
    pricing: Pricing | None
    account: Account | None
    spec_items: list[SpecItem]
    problems: list[Problem]

class StateService:
    def __init__(self, builder, ttl_sec=2.0): ...
    def snapshot(self) -> tuple[Snapshot, int]: ...   # + revision для будущего realtime
    def revision(self) -> int: ...
```

`Problem.render()` возвращает ровно ту строку, которую клиент видит сегодня, поэтому `warnings`
не меняются.

## Карта переезда (что куда)

| Сейчас | Куда |
|---|---|
| константы, пути | `config.py`; лимиты — `domain/limits.py` |
| `parse_ts`, `as_num`, `round2/4`, `percentile` | `util/numbers.py`, `util/timeutil.py` |
| `row_violations`, `outcome_of`, `limit_status` | `domain/violations.py`, `domain/limits.py` |
| `load_*` (7 источников) | `sources/<имя>.py` |
| `rate_*`, `credit_*`, `build_valuation` | `domain/credits.py` |
| `spend_components`, `derive_model_rates`, `price_flag` | `domain/money.py` |
| `provider_entries`, `account_block` | `domain/account.py` |
| `build_summary`, `build_overhead` | `views/summary.py`, `views/overhead.py` |
| `scan_spec_*`, `repo_root`, `apply_journal_markers` | `sources/specs_on_disk.py` |
| `open_db`, `load_db_state`, `build_db_rows` | `sources/journal.py` |
| `build_sync`, `build_claims`, `stalled_*` | `views/sync.py` |
| `build_projects`, `build_activity*`, `build_spend` | `views/projects.py`, `views/activity.py`, `views/spend.py` |
| `DashboardHandler`, `DashboardServer` | `app/server.py`, `app/handlers/*` |
| `EvalJobs`, `kill_tree`, `eval_argv` | `app/jobs.py` |
| `selftest_*` (8 функций, 2 415 строк) | `selftest/*.py` |
| `build_state` | `views/state.py` (`SnapshotBuilder`) |

## Волны

| # | Волна | Гейт |
|---|---|---|
| W0 | `git mv serve.py → _legacy/serve_core.py` + шим, `--dump-state --now`, golden (state + selftest), `test_layering`, `test_readonly`, `test_module_budget` | снимок совпадает |
| W1 | `util` + `domain` — **переезд как есть**, дефекты денег сохраняются | юнит-тесты (литералы) + снимок |
| W2 | `sources` (8 источников, `fingerprint`, контракты) | снимок + контракты |
| W3 | `views` (`Snapshot`, `SourceResult`, `SECTION_REGISTRY`) | снимок |
| W4 | `app` (`StateService`, handlers, jobs) | снимок + `test_http` |
| W5 | `selftest` (2 415 → 9 модулей), удаление `_legacy/` | идентичный вывод и коды |
| W8 | писатель журнала в пакет + шим | `orca-orch.ps1` не меняется |

W0 распадается на три диспатча, потому что один воркер этого не вытянет (и это проверено гейтом):
**W0a** — носитель, шим, `cli.py`, `--dump-state`/`--now`, приёмка «дамп идемпотентен на живом
state-dir»; **W0b** — фикстура `state-dir` + `golden/state.json` + `normalize()` +
`test_state_parity`; **W0c** — `test_layering`, `test_readonly`, `test_module_budget`,
`golden/selftest.txt`. Файлы W0c не пересекаются с W0b, поэтому W0c идёт параллельно.

**После W5** выполняется спека `money-truth`: она меняет поведение денег уже в новой структуре и
обновляет golden-снимок отдельным коммитом. До неё числа остаются прежними — это осознанно:
переезд не должен смешивать «передвинул код» и «изменил сумму».


W1–W3 не пересекаются по файлам, но зависят по данным: `sources` нужен `models` из W1,
`views` — `Snapshot` из W1. Поэтому последовательны, а внутри волны модули независимы.

## Свойства, которые обязаны быть зелёными на каждой волне

1. `py -3 serve.py --selftest` на фикстуре — тот же вывод, что в `tests/fixtures/golden/selftest.txt`
   (после W5 — по группам).
2. `py -3 tests/test_state_parity.py` — совпадение с golden, два прогона подряд побайтово равны.
3. `py -3 tests/test_layering.py`, `py -3 tests/test_readonly.py`, `py -3 tests/test_module_budget.py`
   — зелёные.
4. `npm run build` — бандл собирается (клиент не трогаем, но он обязан собираться).
5. `py -3 serve.py --port 8787` — страница открывается, `GET /api/state` отдаёт JSON.
