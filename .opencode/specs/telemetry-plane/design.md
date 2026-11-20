# Design: telemetry-plane

## Решение

Четыре источника, три слоя и один корень. Источники — существующие хранилища рантаймов (ничего
не копируем). Слои — `sources/runtimes` (чтение конкретного формата), `telemetry` (привязка,
watermark, судья), `views` (форма ответа).

```
sources/runtimes/{opencode,kiro,claude,codex}.py   читают свой формат → sessions + spans
telemetry/{join,ingest,triggers,judge,redact}.py    рантайм-агностично
views/{agents,sessions}.py                          экран и drill-down
```

## Схема v2

```sql
CREATE TABLE sessions (
  id TEXT PRIMARY KEY,                 -- runtime:session_id
  runtime TEXT NOT NULL, session_id TEXT NOT NULL,
  origin TEXT NOT NULL,                -- dispatch|interactive|automation|subagent|probe
  dispatch_id TEXT, task_key TEXT, repo TEXT, spec TEXT,
  agent TEXT, role TEXT,               -- role только у dispatch
  models_json TEXT, provider TEXT, purpose TEXT, attribution_json TEXT,
  started_at TEXT, ended_at TEXT, last_event_at TEXT,
  turns INTEGER, tool_calls INTEGER, tool_errors INTEGER,
  tokens_in INTEGER, tokens_out INTEGER, cache_read INTEGER,
  cache_write INTEGER, reasoning_tokens INTEGER,
  cost_rub REAL, cost_kind TEXT, credits REAL, credit_kind TEXT,
  parent_session_id TEXT, join_kind TEXT, join_confidence REAL,
  liveness TEXT, capability TEXT NOT NULL, attrs_json TEXT, updated_at TEXT NOT NULL
);
CREATE INDEX sessions_origin_at ON sessions(origin, started_at);
CREATE INDEX sessions_dispatch ON sessions(dispatch_id);
CREATE INDEX sessions_live ON sessions(liveness, last_event_at);

CREATE TABLE spans (
  span_id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
  dispatch_id TEXT, task_key TEXT, repo TEXT, spec TEXT,
  runtime TEXT, agent TEXT, model TEXT, kind TEXT NOT NULL,     -- session|turn|tool|interaction
  ordinal INTEGER, parent_span_id TEXT,
  started_at TEXT, ended_at TEXT, duration_ms INTEGER,
  status TEXT, error_class TEXT, finish_reason TEXT,
  tokens_in INTEGER, tokens_out INTEGER, cache_read INTEGER,
  cache_write INTEGER, reasoning_tokens INTEGER,
  cost_rub REAL, credits REAL, ttft_ms INTEGER, ttft_kind TEXT,
  tool_name TEXT, tool_call_id TEXT, tool_ok INTEGER,
  source_path TEXT, source_offset INTEGER,
  join_kind TEXT, join_confidence REAL, capability TEXT NOT NULL,
  attrs_json TEXT, updated_at TEXT NOT NULL
);
CREATE INDEX spans_session ON spans(session_id);
CREATE INDEX spans_kind ON spans(kind);

CREATE TABLE judgements (
  id TEXT PRIMARY KEY, session_id TEXT, span_id TEXT,
  judge_model TEXT, rubric TEXT, rubric_version TEXT,
  score REAL, verdict TEXT, rationale TEXT,
  cost_rub REAL, evidence_path TEXT, created_at TEXT, updated_at TEXT NOT NULL
);

CREATE TABLE telemetry_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL);
```

## Контракт адаптера

```python
class Adapter(Protocol):
    name: str
    capability: dict            # {"ttft": "direct|estimated|none", "tokens": ..., "tools": ...}
    def probe(self) -> Probe: ...            # available, root, version, reason
    def sessions(self, since: str | None) -> list[RawSession]: ...
    def spans(self, session: RawSession) -> list[Span]: ...

REGISTRY: dict[str, Adapter] = {}

def adapter(cls):                            # декоратор регистрации
    REGISTRY[cls.name] = cls()
    return cls
```

`envelope` реализован первым и обязателен: сессия без спанов, `capability: "envelope"`, без
исключений. Заглушки `claude` и `codex` возвращают `available: false` и лежат в реестре, чтобы
появление настоящего адаптера было правкой одного файла.

## Привязка

| Ступень | Признак | confidence |
|---|---|---|
| `session-id` | `.harness/dispatch.json` в worktree или точный hook | 1.0 |
| `hook` | событие хука с `worktreeId` + окно | 0.9 |
| `dir-window` | каталог = worktree задачи + окно | 0.8 |
| `dir` | каталог = репозиторий | 0.5 |
| `none` | ничего не совпало | 0.0 |

## Метрики: что откуда

| Метрика | opencode | kiro | claude/codex (позже) |
|---|---|---|---|
| ходы | `session_message` | `turn_start` | `assistant` / `token_count` |
| TTFT | `time.firstToken` | оценка по штампам | `time_to_first_token_ms` |
| токены | `tokens.*` | — | `usage.*` / `token_count` |
| деньги | `cost` (валюта провайдера) | — | — |
| кредиты | — | `usage_summary` (финальное) | — |
| инструменты | `part.type=tool` | `tool_call`/`tool_result` | `custom_tool_call` |
| вмешательство | `session_inbox` | `pending_interaction` | approvals |

## Контракт KPI агента

`~/.config/opencode/state/harness-agents.jsonl`, по строке на агента:

```json
{"agent": "backend", "class": "worker", "runtimes": ["opencode", "kiro"], "report": true,
 "kpis": [
   {"id": "cost_per_merged", "metric": "cost_per_dispatch", "agg": "sum/merged",
    "target": 40, "limit": 60, "unit": "RUB", "direction": "lower"},
   {"id": "tool_error", "metric": "tool_error_rate", "agg": "mean",
    "target": 0.02, "limit": 0.05, "unit": "ratio", "direction": "lower"},
   {"id": "turns", "metric": "turns_per_dispatch", "agg": "p90",
    "target": 60, "limit": 90, "unit": "turns", "direction": "lower"}]}
```

Заполняет владелец; дашборд читает. Лимиты из `docs/telemetry-plane.md` 5.1 приняты владельцем.

## Судья

Рубрика 1–5 из четырёх пунктов (бриф, инструменты, факты, лишнее). Модель
`plusvibe/deepseek-v4.1-flash-1017`, `reasoning_effort: none`, ≈0,2 ₽ за прогон, бюджет 100 ₽/мес
считается из `costs`. Калибровка — 30 вручную размеченных сессий, порог совпадения 80 %.
Запрет самооценки по модели и по гейту.

## Свойства selftest (python, без сети)

1. `envelope`: неизвестный рантайм даёт сессию без спанов и не падает.
2. Реестр: адаптер регистрируется декоратором, ядро не содержит имён рантаймов (AST-проверка).
3. Идемпотентность: двойной `spans(session)` даёт то же число строк.
4. OpenCode: сумма спанов `turn` совпадает с `session_v2.tokens_*` (допуск 0).
5. `origin`: сессия вне worktree без родителя → `interactive`; с `parent_id` → `subagent`;
   с диспатчем → `dispatch`.
6. `liveness`: `running` без свежего сообщения → `stale` с возрастом.
7. Кредиты: фикстура Kiro с 42 накопительными событиями → финальное значение.
8. KPI: сессия `origin=interactive` не входит в метрику агента.
9. `claim_missing`: отчёт без `METRICS:` даёт нарушение; с блоками — `capability: claimed`.
10. Судья: при расходе 100 ₽ выключается; при самооценке отказывается.

## Волны

| # | Задача | Цена | Харнесс? |
|---|---|---|---|
| P0a | писатель: схема v2, команды `session`/`span`/`judgement` | 0 ₽ | **да** (`harness-db.py`) |
| P0b | маркер `.harness/dispatch.json` в лаунчере | 0 ₽ | **да** (`orca-orch.ps1`) |
| P0c | сессии из `overhead` + журнала (origin, repo, purpose, models[], liveness) | 0 ₽ | нет |
| P1a | контракт адаптера + `envelope` + реестр + заглушки | 0 ₽ | нет |
| P1e | ingest + вызов из `harness-sync.ps1` | 0 ₽ | **да** |
| P1b | адаптер opencode + `ccusage-diff` | 0 ₽ | нет |
| **P1g** | **плагин OpenCode: живые спаны инструментов, MCP, разрешений** | 0 ₽ | **да** (`plugins/harness-spans.js`) |
| P1c | адаптер kiro | 0 ₽ | нет |
| P1f | `reportTail` + разбор `METRICS:` | 0 ₽ | **да** (`orca-orch.ps1`) |
| P1d | контракт KPI + экран Agents | 0 ₽ | нет |
| P2 | судья: триггеры, рубрика, бюджет, калибровка | ≤100 ₽/мес | нет |
| P3 | drill-down по сессии | 0 ₽ | нет |
| P2' | спул хуков claude/codex (отложено) | 0 ₽ | да |

**Половина ценности этой спеки — в харнессе, а не в дашборде.** Без маркера диспатча привязка
сессии остаётся `dir-window` (0.5–0.8), а KPI агентов считаются только по сильной привязке — то
есть половина работы не попадёт в метрики. Без ingest спаны не появляются в журнале вообще. Без
`reportTail` блок `METRICS:` неоткуда прочитать, и `claim_missing` превращается в шум.

**Живой слой (плагин) — не отложенный хвост, а источник первого класса.** Транскрипт даёт
деньги и историю, плагин — инструменты, MCP и разрешения в реальном времени. Именно плагин даёт
`tool_error_rate`, `interventions_per_session` и экран «сейчас работает» без лага в минуты.
Словарь спанов — `openinference.span.kind` (`LLM`, `TOOL`, `RETRIEVER`, `EMBEDDING`, `AGENT`,
`CHAIN`), чтобы будущий RAG был маппингом, а не переделкой схемы.

Порядок поэтому: **P0a и P0b первыми**, до любого экрана.


