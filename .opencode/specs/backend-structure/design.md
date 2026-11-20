# Design: backend-structure

## Решение

Страглер-переезд: `serve.py` остаётся точкой входа, код переезжает волнами, каждая волна
закрывается **совпадением паритета** `--dump-state` с golden-файлом. Старый код удаляется
только после совпадения.

Целевая структура повторяет `docs/backend-architecture.md`, раздел 3. Здесь — то, что нужно
для реализации.

## Дерево (после волны 5)

```
serve.py                     # 20 строк: from harness.app.cli import main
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
  test_layering.py test_readonly.py test_state_parity.py
  test_domain_*.py test_sources_*.py test_http.py
  fixtures/state-dir/ fixtures/golden/state.json
```

## Паритет

```
py -3 serve.py --dump-state tests/fixtures/state-dir > /tmp/now.json
py -3 -m pytest tests/test_state_parity.py
```

Нормализация — только эти поля, каждое с причиной:

| Поле | Почему |
|---|---|
| `generatedAt` | время запроса |
| `summary.freshness.*` | производное от mtime фикстуры |
| `summary.build.mtime` | mtime бандла |
| `summary.sync.lagSeconds` | зависит от текущего времени |

Любое другое поле — часть контракта: расхождение валит тест.

Фикстура `state-dir`: леджер 6 строк, правила 3, отзыв 1, эвал 1, overhead 4 строки, журнал на 3
задачи, цена кредитов 1 тариф + 1 FX, две спеки на диске (одна битая).

## Границы

`tests/test_layering.py` строит граф импортов из AST и сверяет с таблицей требований 2.1–2.4.
Тест обязан самопроверяться: во временном пакете создаётся модуль `domain/x.py` с
`import os`, тест на него падает.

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
| W0 | пакет, шим, `--dump-state`, golden, `test_layering`, `test_readonly` | снимок совпадает |
| W1 | `util` + `domain` — **переезд как есть**, дефекты денег сохраняются | юнит-тесты + снимок |
| W2 | `sources` (8 источников, `fingerprint`, контракты) | снимок + контракты |
| W3 | `views` (`Snapshot`, `SourceResult`, `SECTION_REGISTRY`) | снимок |
| W4 | `app` (`StateService`, handlers, jobs) | снимок + `test_http` |
| W5 | `selftest` (2 415 → 9 модулей) | идентичный вывод и коды |
| W8 | писатель журнала в пакет + шим | `orca-orch.ps1` не меняется |

**После W5** выполняется спека `money-truth`: она меняет поведение денег уже в новой структуре и
обновляет golden-снимок отдельным коммитом. До неё числа остаются прежними — это осознанно:
переезд не должен смешивать «передвинул код» и «изменил сумму».


W1–W3 не пересекаются по файлам, но зависят по данным: `sources` нужен `models` из W1,
`views` — `Snapshot` из W1. Поэтому последовательны, а внутри волны модули независимы.

## Свойства, которые обязаны быть зелёными на каждой волне

1. `py -3 serve.py --selftest` — тот же вывод, что до волны (после W5 — по группам).
2. `tests/test_state_parity.py` — совпадение с golden.
3. `tests/test_layering.py`, `tests/test_readonly.py` — зелёные.
4. `npm run build` — бандл собирается (клиент не трогаем, но он обязан собираться).
5. `py -3 serve.py --port 8787` — страница открывается, `GET /api/state` отдаёт JSON.
