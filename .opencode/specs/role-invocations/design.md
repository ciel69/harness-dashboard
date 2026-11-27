# Design: role-invocations

## Контекст

Три разрыва, измеренные 27.11.2026:

1. `orca-orch.ps1 spec` вызывает только Kiro (`Get-KiroExe`, `kiro chat --no-interactive`) и печатает JSON в stdout, ничего не сохраняя.
2. Журнал (`harness.db`) вбирает только сессии OpenCode; `~/.kiro/sessions` за 30 дней — 352 сессии, 2550 кредитов, из них 16 spec-запусков.
3. Роль `architect` уже запускалась на `claude-sonnet-5.5`, `deepseek-v4.1-flash-1017` и `deepseek-flash` (24 сессии в журнале, вызывающие `build`, `conductor`, `owner`), но эти факты видны только в `sessions`, не в `dispatches`, и каждая сессия не несёт своего бриф-контекста.

Kiro сейчас не оплачен, поэтому ветка `runtime=kiro` должна уметь падать предсказуемо, а `runtime=auto` — уходить в OpenCode.

## Опорный контракт: запись вызова

Файл `~/.config/opencode/state/harness-role-calls.jsonl`, одна строка — один вызов:

```json
{"at":"2026-11-27T09:40:00.000Z","kind":"spec","role":"architect",
 "caller":"conductor","runtime":"opencode","model":"plusvibe/deepseek-v4.1-flash-1017",
 "dir":"E:\\my-projects\\harness-dashboard",
 "spec":"E:\\my-projects\\harness-dashboard\\.opencode\\specs\\role-invocations\\tasks.md",
 "exit":0,"verdict":"APPROVED","credits":null,"rub":12.4,
 "tokensIn":120000,"tokensOut":4000,"cacheRead":3000000,
 "durationSec":480,"sessionId":"ses_...","fallback":"kiro-unavailable"}
```

Правила:

- `credits` заполняется только для Kiro, `rub` — только для OpenCode; оба могут быть `null`, если цена не измерена.
- `fallback` присутствует, только если runtime выбран автоматически вместо недоступного.
- Ключ идемпотентности для ingest: `at + role + runtime + model` (`dispatches.id = "role:" + sha1(...)[0:16]`).
- `verdict` берётся из ответа модели (`APPROVED`/`CHANGES REQUESTED`/`null`), не из `exit`.

## CLI

```
orca-orch.ps1 spec -Brief @brief.md -Scope <dir>
  [-Role architect] [-Runtime auto|kiro|opencode] [-Model <id>]
  [-Caller owner|conductor|agent:<name>] [-Effort low|medium|high]
```

- `-Runtime auto` (по умолчанию): Kiro, если `Get-KiroExe` находит бинарник **и** последняя запись `harness-role-calls.jsonl` с `runtime=kiro` не несёт `kiro-unauthorized`; иначе OpenCode с `fallback=kiro-unavailable`.
- `-Runtime kiro` + недоступен → `exit 2`, код `runtime-unavailable`, подсказка `-Runtime opencode`; запись всё равно пишется (`exit=2`, `verdict=null`), чтобы провалы были видны в метриках.
- Модели по умолчанию: `kiro → claude-sonnet-5.5`, `opencode → plusvibe/deepseek-v4.1-flash-1017`. Явный `-Model` перекрывает.
- OpenCode-ветка запускает тот же профиль роли: `opencode run --agent <role> --model <id> --file <briefFile>` (флаги проверяются в задаче 1 на установленной версии; если `--agent` отсутствует — используется `--model` + профиль по умолчанию с warning `agent-flag-missing`, а не тихая подмена роли).

## Ingest

`harness/journal_writer/backfill.py` получает читатель `role-calls` (по образцу существующих читателей состояния):

- читает JSONL, маппит одну строку в `dispatches` (`role='spec'`, `agent=role`), `INSERT OR REPLACE` по ключу идемпотентности;
- пишет `events` (`kind='role-call'`) — для истории переходов runtime;
- считает `cost_rub` из `rub` и `credits` из `credits`, не пересчитывая одно в другое;
- схема `harness.db` не меняется: все колонки уже есть (`role`, `agent`, `runtime`, `model`, `started_at`, `finished_at`, `status`, `credits`, `cost_rub`).

## Метрики

`hbm matrix <role>` уже группирует сессии по `(role, model, caller)`; после ingest в ту же таблицу попадают spec-вызовы. `hbm agent <role>` дополняется строкой `calls by model/caller`, собранной из `harness-role-calls.jsonl` напрямую (работает даже до ingest).

`caller` для диспатчей остаётся `conductor` (роль `dispatches.role='work'|'gate:*'`), для интерактивных сессий — `owner`; `unknown` — это отдельная корзина, чтобы отсутствие вызывающего было видно, а не приписывалось кондуктору.

Метрика «роль в пайплайне» считается только по `conductor` и `agent:<name>`; строки `owner*` в неё не входят ни числом вызовов, ни стоимостью, ни токенами. Полный вывод `hbm matrix` показывает оба типа, но раздельными строками: собственные запуски владельца — это не эффективность роли, а её ручной режим.

## Риски

- **Двойной счёт**: если `spec` запускается из OpenCode-сессии, которая сама попадёт в `sessions`, стоимость окажется и в сессии, и в записи. Мера: `HARNESS_ROLE_CALLS` пишет `sessionId`, ingest помечает такие `dispatches` и `hbm cost` исключает их из «задач», оставляя в блоке вызовов ролей.
- **Разные версии opencode CLI**: флаг `--agent` может отсутствовать — падаем в warning, не в тихую подмену роли.
- **Kiro вернётся**: при оплате `auto` снова выбирает Kiro; критерий «последняя kiro-запись без `kiro-unauthorized`» не требует ручного переключения.

## Проверка

1. `orca-orch.ps1 spec -Runtime kiro` при отключённом Kiro → `exit 2`, код `runtime-unavailable`, строка в JSONL.
2. `orca-orch.ps1 spec -Runtime opencode -Caller owner` на фикстуре → строка с `runtime=opencode`, `rub` не `null` или осознанно `null`.
3. Ingest на фикстуре из трёх строк → ровно три строки `dispatches` с `role='spec'`; повторный ingest не меняет количество.
4. `hbm matrix architect` показывает группы `owner`, `conductor`, `unknown` раздельно.
5. `py -3 serve.py --selftest` остаётся зелёным.
