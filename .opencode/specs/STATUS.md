# Статусы спек - harness-dashboard

Обновлён 28.11.2026, после ночного закрытия spec-budget 5/5 и metrics-reconcile 7/7 и
прохода converge по семи последним спекам.

Правила:

- Источник истины для диспатча - первая строка блока `Status:` в `tasks.md` спеки.
  `Status: deferred` физически запрещает `orca-orch.ps1 start` и `converge` (код `spec-deferred`).
- Задача `- [ ]*` - необязательная: она не блокирует родителя и не мешает считать спеку закрытой.
- Спека со статусом `superseded` читается как история решений, а не как план работы.

Итог: **170 / 186 задач закрыто** в 24 спеках. Ни одной незакрытой задачи, кроме отложенных
и необязательных.

## Реестр

| Спека | Закрыто | Статус |
|---|---|---|
| `activity-year` | 2 / 2 | закрыта |
| `backend-structure` | 7 / 7 | закрыта |
| `credits-valuation` | 6 / 6 | закрыта |
| `frontend-build` | 3 / 3 | 1 optional |
| `frontend-vue` | 24 / 24 | закрыта |
| `harness-in-vm` | 0 / 12 | отложена (item 10) |
| `ledger-freshness` | 2 / 2 | закрыта |
| `live-dashboard` | 21 / 21 | закрыта |
| `live-sync` | 5 / 5 | закрыта |
| `metrics-caller` | 3 / 3 | закрыта |
| `metrics-kiro-ingest` | 4 / 4 | закрыта |
| `metrics-reconcile` | 7 / 7 | закрыта |
| `metrics-sections` | 5 / 5 | закрыта |
| `money-truth` | 8 / 8 | закрыта |
| `orchestrator-overhead` | 4 / 4 | закрыта |
| `otel-metrics` | 24 / 24 | закрыта |
| `pricing-backfill` | 2 / 2 | закрыта |
| `realtime` | 7 / 7 | superseded: `live-dashboard` |
| `role-invocations` | 0 / 4 | отложена (item 9) |
| `spec-budget` | 5 / 5 | закрыта |
| `spec-visibility` | 3 / 3 | закрыта |
| `spend-account` | 6 / 6 | закрыта |
| `spend-guards` | 3 / 3 | закрыта |
| `telemetry-plane` | 19 / 19 | закрыта; п.20 optional |

## Что осталось и почему это не работа

- `harness-in-vm` - 12 задач, отложена владельцем до конца стабилизации харнесса (item 10).
- `role-invocations` - 4 задачи, отложена владельцем (item 9): Kiro не оплачен, метрики ролей уже есть в боте.
- `telemetry-plane` п.20 - необязательный: хук-спул для claude/codex, 2 диспатча против 890 в Orca.
- `realtime` - вытеснена `live-dashboard` 18-20: SSE-канал, `/api/state` и `/api/events` удалены, кадры задачи идут через `/api/live`.

## Проверки, на которых это держится

- `node ~/.config/opencode/skills/kiro-specs/scripts/check-spec.mjs <spec>` - 24/24 без CRITICAL.
- `orca-orch.ps1 converge -Spec <tasks.md>` - 28.11: `spec-budget`, `metrics-reconcile`,
  `live-dashboard`, `otel-metrics`, `metrics-caller`, `metrics-kiro-ingest` - CONVERGED;
  `realtime` - GAPS 4, все объяснены вытеснением; `metrics-sections` - два прогона разошлись
  (GAPS 1 без сохранённой находки против CONVERGED), записано в её `tasks.md` как нерешённое.