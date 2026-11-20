# Плоскость телеметрии харнесса — целевая система

Статус: решения владельца приняты 20.11.2026 (раздел 17), документ готов к развороту в спеку.
Область: `E:\my-projects\harness-dashboard` (сервер + дашборд), `~/.config/opencode/scripts`
(продюсер, `harness-db.py`, `orca-orch.ps1`), локальные хранилища рантаймов.

**Деньги описаны отдельно и нормативно: `docs/money-rules.md`.** Он главнее этого документа во
всём, что касается сумм: валюта провайдера, сорт числа, формулы, обязательные сверки и запреты.
Здесь деньги упоминаются только там, где они пересекаются с телеметрией.

Документ отвечает на один вопрос: **какой системой сбора метрик мы должны стать**, чтобы
видеть не только задачу и её цену, но и то, что делают агенты внутри диспатча, — и чтобы это
работало для любого рантайма (opencode, kiro, claude, codex, hermes, что появится дальше), а
не только для того, что мы запускаем сегодня.

---

## 0. Короткая версия

Сейчас харнесс измеряет **конверт**: задача → диспатчи → гейты → рубли → кредиты → merged.
Всё, что внутри диспатча, — чёрный ящик: сколько ходов сделал агент, сколько раз дёрнул
инструмент, сколько ждал первого токена, где зациклился, сколько раз просил разрешение.

При этом сырьё для этого уже лежит на диске в четырёх разных форматах, и **3,9 ГБ** его уже
накоплено. Ничего не нужно инструментировать заново — нужен слой, который:

1. читает транскрипт каждого рантайма **его собственным адаптером**;
2. приводит его к одной канонической модели спанов (`session → turn → tool → interaction`);
3. считает по этой модели три уровня метрик и **отдельный набор KPI на каждого агента**;
4. хранит агрегаты в `harness.db` (schema v2), а сырьё не копирует — только ссылку;
5. показывает всё это в существующем read-only дашборде новым экраном **Agents + Sessions** и
   drill-down по сессии.

Пол — то, что работает всегда, для любого рантайма, включая тот, для которого адаптера ещё
нет: **конверт сессии** (кто, чем, когда, сколько, с каким вердиктом). Потолок — полные трейсы
с токенами, TTFT и ошибками инструментов. Матрица возможностей (раздел 4) говорит, где мы
между ними для каждого рантайма, и метрика, которой рантайм не даёт, печатается как «нет в
рантайме», **никогда как 0**.

Два следствия, которые задают всю конструкцию:

* **Корень трассировки — сессия, а не диспатч** (P9, раздел 3.3). Измерено: 2 270 сессий
  opencode против 674 диспатчей на нём, 432 kiro против 216. Работа владельца в чате —
  это тоже сессия с трейсом, токенами и деньгами, и именно её сегодня не видно.
* **Учёт владельца закрывается до адаптеров** (раздел 3.5): origin, repo, нормализация модели,
  четыре сорта денег и `liveness` считаются по `overhead` и журналу, которые уже читаются.
  Эта самая беседа сейчас видна как `interactive` в `harness-dashboard`: 146 ходов,
  158 вызовов инструментов, 18,4 млн blended-токенов, ≈ 4,78 ₽ **оценкой** — вместо `null`,
  который она даёт сегодня из-за суффикса `-think` в имени модели.


---

## 1. Инвентарь: что уже есть (измерено 20.11.2026)

### 1.1. Контур, который мы построили

| Источник | Путь | Объём | Что даёт |
|---|---|---|---|
| Журнал оркестратора | `~/.config/opencode/state/harness.db` | 324 задачи, 436 диспатчей, 53 гейта, 359 событий, 2 373 строки цен | жизненный цикл в момент события |
| Леджер | `harness-ledger.jsonl` | 325 КБ | деньги, токены, кредиты по задаче |
| Overhead | `harness-overhead.jsonl` | 985 КБ | сессии вне worktree + остаток провайдера |
| Правила | `harness-rules.jsonl` | 6 правил (1 active, 2 legacy, 3 proposed) | пороги и их проверка |
| Эвалы | `harness-lab/evals.jsonl` | baseline 18.11 | контроль/живой прогон/регресс |
| Состояние Орки | `orca-orch.json` | 323 задачи, **892 диспатча**, 402 гейта | полный конверт, включая старые |
| Цены Kiro | `harness-credits-pricing.json` | 1 044 Б | оценка кредитов в рублях |

Измеренные деньги и токены в журнале: **5 780,09 ₽** по 1 810 оценённым строкам,
**17 264,2 кредита**, токены 372,9 млн вход / 35,4 млн выход / **23,1 млрд cache read**.
Диспатчи по ролям: work 50 (26 завершены), gate:routine 36 (32), gate:deep 27 (22).
Вердикты гейтов: APPROVED 42, CHANGES REQUESTED 11. Длительность диспатча: средняя 4,8 мин,
максимум 27,8 мин (по 87 строкам с обоими штампами).

### 1.2. Сырьё рантаймов, которое уже лежит на диске

| Рантайм | Путь | Объём | Ключевые поля (проверено на живых файлах) |
|---|---|---|---|
| opencode | `~/.local/share/opencode/opencode.db` (SQLite) | 2 270 сессий, 134 503 сообщения v2, 54 799 сообщений v1, 253 297 частей, из них **75 155 tool** | на уровне сессии `session_v2` уже материализовано: `agent`, `model`, `cost`, `tokens_{input,output,reasoning,cache_read,cache_write}`, `parent_id` (**1 086 субагентских сессий**), `idle_outcome` (`succeeded` 1 109 / `failed` 47 / `interrupted` 13); на уровне хода `session_message.data.time.{created,firstToken,completed}`, `.model`, `.content[]` (reasoning/tool/text); `part` типа `step-finish` → `tokens.*` + `cost`; `part` типа `tool` → `tool`, `state.status`, `state.metadata.exit`, `state.time.{start,end}` |
| kiro | `~/.kiro/sessions/**/messages.jsonl` | 432 сессии, **263 МБ** | `turn_start`/`turn_end.stopReason`, `tool_call.{toolName,status}`, `tool_result.{success,durationMs}`, `usage_summary` (кредиты + `usedTools[]`), `pending_interaction` (запрос разрешения), `sub_agent_start/complete` |
| claude | `~/.claude/projects/**/<session>.jsonl` | 433 транскрипта, **1,86 ГБ** | `assistant.message.usage.{input_tokens,cache_creation_input_tokens,cache_read_input_tokens,output_tokens,output_tokens_details.thinking_tokens}`, `api-request.params.{model,output_config.effort}`, `tools-used`, `system/stop_hook_summary` |
| codex | `~/.codex/sessions/**/rollout-*.jsonl.zst` | 129 роллаутов, **1,78 ГБ** (zstd) | `event_msg/token_count.info.last_token_usage.{input_tokens,cached_input_tokens,cache_write_input_tokens,output_tokens,reasoning_output_tokens}`, `custom_tool_call`/`custom_tool_call_output`, `task_complete.{duration_ms,time_to_first_token_ms,error}`, `rate_limits` |
| hermes / новый | неизвестно | — | пока только конверт Орки |

Роллауты Codex читаются **стандартной библиотекой**: Python 3.14 даёт `compression.zstd`
(проверено на этой машине). Внешний `zstd` не нужен.

**`opencode` и `opencode2` — один рантайм, два лаунчера.** `opencode2` — это не второй агент
и не второй формат хранения: это `orca orchestration worker-start --agent opencode2`
(`orca-orch.ps1:1905`), который запускает тот же бинарь `opencode` и пишет в **ту же**
`opencode.db`. Разница только в месте и в привязке:

| Лаунчер | Где сессия | Что несёт диспатч | join |
|---|---|---|---|
| `-Launcher terminal` | в worktree задачи | `agentProfile: "none"` | `dir-window` (0.6) |
| `-Launcher auto` (по умолчанию) | `C:/Users/alex4/orca/workspaces/<repo>/<task>` | `agentProfile: "opencode2"`, `orcaDispatchId` | `hook` (0.9) → 1.0 с маркером |

Отсюда два следствия для реализации: адаптер **один** (`opencode`), а `agentProfile`
попадает в `attrs_json` спана как `launcher`, чтобы можно было сравнить два пути запуска
отдельно. И проверка «адаптер работает» обязана покрывать оба каталога — worktree задачи и
`orca/workspaces`, иначе половина истории opencode выпадет из покрытия.

### 1.3. Живые хуки, которые уже существуют

`~/.orca/agent-hooks/` содержит готовые обёртки `claude-hook.cmd`, `codex-hook.cmd`,
`kiro-hook.cmd`, `openclaude-hook.cmd` и бинарь `orca-agent-hook.exe`. Каждая обёртка делает
POST на `127.0.0.1:$ORCA_AGENT_HOOK_PORT/hook/<agent>` с `paneKey`, `tabId`, `worktreeId`,
`launchToken` и телом события. У claude в `settings.json` включены `UserPromptSubmit` и
`PreToolUse`, у codex в `config.toml` — `notify` и `plugin_hooks`.

Это готовый **рантайм-агностичный канал событий**: у него есть точная привязка к worktree и
pane, но нет персистентности — событие живёт, пока жив процесс Орки. Нам нужен второй
получатель, который пишет в спул-файл, не мешая первому.

### 1.4. Что из этого следует

* Сырьё **не надо копировать**. 3,9 ГБ уже лежат, рантаймы сами управляют своим retention.
  Наша копия была бы вторым источником правды и удвоением диска.
* Объём спанов мизерный. Один диспатч ≈ 55 ходов + 33 вызова инструмента (124 774 assistant
  сообщения на 2 270 сессий, 75 155 tool-частей). На все 892 диспатча истории это **≈ 80 тыс.
  спанов, ≈ 16 МБ**. ClickHouse-класс инфраструктуры для такого объёма — неоправдан.
* Инструментировать надо только то, чего нет: **привязку** транскрипта к диспатчу и
  **агрегацию**. Всё остальное уже пишется.
* Уровень «сессия» для opencode **не парсим вообще**: `session_v2` уже держит агента, модель,
  стоимость, все пять счётчиков токенов, признак субагента и `idle_outcome`. Адаптеру остаётся
  разобрать «ход» и «инструмент» — это снимает большую часть работы с самого объёмного
  источника и даёт бесплатный контроль: сумма спанов обязана сойтись с материализованным
  `cost`/`tokens` сессии, расхождение — дефект адаптера, а не данных.

---

## 2. Принципы (нарушение любого = дефект)

**P1. Метрика без источника — `null`, никогда `0`.**
Рантайм не отдаёт TTFT → в ячейке «нет в рантайме», а не «0 мс». Уже действует для денег
(`costReported === 0` = цена неизвестна) и для кредитов; распространяется на все новые поля.

**P2. Три числа не сливаются: measured / claimed / estimated.**
`measured` — прочитано из транскрипта или из журнала; `claimed` — то, что агент написал о
себе в отчёте; `estimated` — вывод судьи или прокси-формула (например, TTFT Kiro по разнице
штампов). Каждое несёт свой ярлык, как `estimate` у Kiro сегодня. Смешанное число запрещено.

**P3. Рантайм-агностичность — через два уровня, а не через общий формат.**
Конверт даёт Орка (она запускает процесс, ей всё равно, что внутри). Детали даёт адаптер
рантайма. Новый рантайм без адаптера обязан работать: он получает конверт и `capability:
"envelope"`, и ни одна метрика не падает, а честно показывает «нет в рантайме».

**P4. Сырьё не копируем: агрегат + локатор.**
Спан хранит `source_path` и `source_offset`, а не текст. Единственное исключение —
`evidence bundle` (раздел 8.4) для «интересных» диспатчей, 14 дней.

**P5. Читаем чужое, пишем только своё.**
`opencode.db`, `messages.jsonl`, `rollout-*.jsonl.zst`, `harness.db` открываются `mode=ro` /
`open(..., "r")`. Единственный писатель нашего журнала — `harness-db.py`. Дашборд по-прежнему
не имеет ни одного пути записи.

**P6. Имена — по OpenTelemetry, транспорт — свой.**
Поля называем `gen_ai.*`-совместимо (`gen_ai.request.model`, `gen_ai.usage.input_tokens`,
`gen_ai.usage.cache_read.input_tokens`, `gen_ai.tool.name`, `gen_ai.operation.name`), но
храним в своём SQLite. Причина: все `gen_ai.*` до сих пор в статусе **Development** (проверено
20.11.2026: в реестре нет ни одного Stable атрибута с префиксом `gen_ai.`), значит жёстко
зависеть от них нельзя — но и изобретать свои имена, когда стандарт уже есть, глупо.
Экспорт в OTLP остаётся односторонним адаптером (раздел 12, фаза P4).

**P7. Агент не судит сам себя.**
Судья (LLM-as-judge) не оценивает диспатч, который сам же произвёл, и не оценивает гейт,
который сам вынес вердикт. То же правило, по которому воркер не гейтит свою работу.

**P8. Метрика, которая ни на что не влияет, не заводится.**
Каждая новая метрика обязана иметь либо порог и правило в `harness-rules.jsonl`, либо явное
назначение «для drill-down». Иначе это шум, который съест внимание и деньги.

**P9. Корень трассировки — сессия, а не диспатч.**
Диспатч — частный случай сессии, порождённой Оркой. Работа владельца в чате, автоматизация и
субагенты — тоже сессии, у них нет `dispatch_id`, но есть трейс, токены и деньги. Модель,
которая начинается с диспатча, оставляет **больше половины работы** безымянной; проверено
измерением (2 270 сессий opencode против 674 диспатчей на нём; раздел 3.3).

---

## 3. Каноническая модель: сессия → ход → инструмент, плюс балл

```
session (root)                       одна сессия рантайма: dispatch | interactive | automation | subagent | probe
├── turn                             один вызов модели: модель, токены, TTFT, длительность
│   ├── tool                         один вызов инструмента: имя, статус, длительность
│   └── interaction                  запрос разрешения / вопрос / ожидание человека
└── judgement (score)                балл судьи по сессии или по ходу
```


### 3.1. Поля спана

| Поле | Тип | Правило |
|---|---|---|
| `span_id` | text | `<runtime>:<session_id>:<kind>:<ordinal>` — стабилен, идемпотентен |
| `session_id` | text | корень; для `kind=session` это и есть `span_id` |
| `origin` | text | `dispatch \| interactive \| automation \| subagent \| probe` |
| `dispatch_id` | text | ключ диспатча Орки, `null` у всего, что не порождено Оркой |
| `task_key`, `repo`, `spec` | text | `repo` — из каталога сессии; задача — из журнала |
| `runtime` | text | `opencode \| kiro \| claude \| codex \| other` |
| `agent` | text | метка рантайма (`build`, `backend`, …) — своя у каждой сессии |
| `role` | text | роль Орки; только у `origin=dispatch`, иначе `null` |
| `model` / `models[]` | text | у сессии — список: модель меняется внутри (в этой сессии 1 переключение) |
| `kind` | text | `session \| turn \| tool \| interaction` |
| `parent_span_id` | text | дерево |
| `started_at`, `ended_at`, `duration_ms` | | UTC ISO / мс; `null` если рантайм не даёт |
| `status` | text | `ok \| error \| running \| unknown` |
| `liveness` | text | `live \| stale \| ended \| unknown` — только у `kind=session` |
| `error_class` | text | `tool-error \| timeout \| usage-limit \| parse \| provider-5xx \| unknown` |
| `tokens_in/out/cache_read/cache_write/reasoning` | int | `null` если нет |
| `cost_rub` + `cost_kind`, `credits` + `credit_kind` | real | `measured \| estimate \| covered-by-residual \| unknown` — сорт обязателен |
| `ttft_ms` | int | `null` или `estimated` (см. матрицу) |
| `tool_name`, `tool_call_id`, `tool_ok` | | для `kind=tool` |
| `finish_reason` | text | `stop \| length \| tool_calls \| error` |
| `source_path`, `source_offset` | | локатор сырья (P4) |
| `join_kind` | text | `session-id \| hook \| dir-window \| dir \| none` |
| `join_confidence` | real | 1.0 / 0.9 / 0.6 / 0.5 / 0.0 |
| `capability` | text | `envelope \| transcript \| hook` |
| `attrs_json` | text | всё остальное как есть, без схемы |

### 3.2. Как транскрипт привязывается к диспатчу (join ladder)

Порядок попыток, каждая следующая слабее:

1. **`session-id`** (confidence 1.0) — лаунчер знает id сессии. Сегодня реально для kiro
   (хук несёт `paneKey`/`worktreeId`) и claude (хук несёт `session_id`).
2. **`hook`** (0.9) — событие хука с `worktreeId` + окно диспатча.
3. **`dir-window`** (0.6) — `directory` сессии равен worktree задачи **и** её создание попадает
   в окно `[startedAt − 60 с, finishedAt + 120 с]`. Работает для всех четырёх рантаймов, потому
   что все четыре хранят `cwd`/`workspacePaths`/`directory`. Так сегодня уже устроен
   `harness-ledger.ps1` (`Get-WorktreeSet`), и это единственный существующий механизм.
4. **`none`** (0.0) — сессия не привязана: она уходит в overhead, а не приписывается задаче.

`join_kind` печатается в панели диспатча. Метрика, посчитанная по `dir-window`, помечается
«привязка по каталогу и окну», и в KPI агентов не входит в красную/зелёную оценку, пока таких
строк больше 20 % — иначе один неверный join тихо перекосит сравнение агентов.

**Что добавить в лаунчер (дёшево, снимает всю неопределённость):** перед вызовом рантайма
`orca-orch.ps1 start` пишет в worktree `.harness/dispatch.json`
(`{dispatchId, taskKey, role, agent, runtime, model, startedAt}`) и ставит
`$env:HARNESS_DISPATCH_ID`. Адаптер, найдя маркер, повышает join до 1.0; рантаймы, которые
умеют принимать id сессии при старте, получают ещё и точный `session-id`. Маркер — обычный
файл, поэтому работает для hermes и любого будущего рантайма без правок адаптера.

### 3.3. Сессия — единица трассировки, диспатч — её частный случай

До этого места модель была устроена вокруг диспатча. Это неполно, и вот почему:

| Что | Сколько |
|---|---|
| сессий opencode в `opencode.db` | **2 270** |
| диспатчей Орки на opencode | **674** |
| сессий kiro | **432** |
| диспатчей Орки на kiro | **216** |

То есть **больше половины агентской работы не имеет записи диспатча вообще**. Если
трассировка начинается с диспатча, вся эта работа остаётся безымянным числом в
`overhead` — что и происходит сегодня (раздел 3.4 измеряет это на живой сессии).

Поэтому корневой спан — **сессия**, а диспатч — один из способов её породить:

| `origin` | Кто создал | `dispatch_id` | `task_key` | Чем интересна |
|---|---|---|---|---|
| `dispatch` | `orca-orch start` | да | да | роль, гейт, задача — обычный рабочий случай |
| `interactive` | владелец в чате | нет | нет, но есть `repo` | **эта сессия**; работа есть, учёта нет |
| `automation` | `spec-run`, `sync`, kiro automation | частично | частично | регулярная работа без человека |
| `subagent` | другая сессия (`parent_id`) | нет | наследует | 1 086 таких сессий в opencode |
| `probe` | ручные пробы и тесты | нет | нет | шум, который надо уметь отличать |

Правила:
* `spans.kind = "session"` — корень; `dispatch_id` **nullable**;
* `repo` выводится из каталога сессии (`session_v2.directory`, `workspacePaths`,
  `session_meta.cwd`) — поэтому интерактивная работа перестаёт быть безадресной;
* `role` у интерактивной сессии нет, и это `null`, а не выдуманная роль: KPI агента
  считается только по `origin = dispatch`;
* `attribution` для интерактивной сессии — `{kind: "interactive", purpose, confidence}`,
  где `purpose` берётся из заголовка сессии (`session_v2.title`), первого сообщения и
  ветки git. Заголовок нашей сессии — «Метрики агентской системы вокруг орки», этого
  достаточно, чтобы понять, на что ушли деньги, без чтения переписки.

Лестница привязки на уровне сессии (слабее диспатчевой, но обязана существовать):

| Ступень | Признак | confidence |
|---|---|---|
| `dispatch` | маркер `.harness/dispatch.json` или хук с `worktreeId` | 1.0 |
| `dir-window` | каталог = worktree задачи, время в окне | 0.8 |
| `dir` | каталог = репозиторий, задача неизвестна | 0.5 |
| `none` | каталог вне всех репозиториев | 0.0 |

### 3.4. Что система видит про этот самый разговор (измерено 20.11.2026)

Я взял собственную сессию `ses_e071be691ffeKQXizkB5v5HaQ2` — тот разговор, который мы ведём
прямо сейчас, — и посмотрел на неё всеми нашими источниками.

**Что видно (это уже работает):**

| Факт | Значение |
|---|---|
| сессия | `ses_e071be691ffeKQXizkB5v5HaQ2`, `agent: build`, `origin: interactive` |
| ходов | 146 assistant-сообщений |
| инструментов | **158** вызовов: `shell` 74, `read` 33, `edit` 29, `write` 18, `websearch` 2 |
| токены | 1,71 млн вход · 61,9 тыс выход · 16,7 млн cache read · 32,9 тыс reasoning |
| TTFT первого хода | 6 085 мс |
| модель | 142 хода `plusvibe/deepseek-v4.1-flash-1017-think` (cost **0,0**) + 4 хода `deepseek/deepseek-flash` (cost **$0,0385**), 1 переключение модели посреди сессии |
| в `overhead` | строка `session:ses_e071…`, `priced: false`, `unpricedReason: "covered-by-residual"` |
| в леджере | **0 упоминаний** |
| в диспатчах Орки | **нет** — каталог не является worktree задачи |

**Что не видно (это и есть дыра):**

| Проблема | Измерение | Почему так |
|---|---|---|
| нет ни одного измеренного рубля | cost 0,0 у 142 из 146 ходов | PlusVibe не публикует цену запроса; деньги есть только как суточный остаток |
| оценка падает в `null` | `estimate_session_rub` → `None` | id модели в сессии `…-1017-think`, в леджере `…-1017`; ставка не находится по имени |
| сколько же это стоило | при нормализации id: **≈ 4,78 ₽** | 18,4 млн blended-токенов × 2,59e-07 ₽/токен |
| в этом каталоге | **47 сессий, ≈ 311 ₽** (9,1 млн in+out, 1,19 млрд cache read) | все 47 — `overhead`, ни одна не привязана к задаче |
| роль и задача | нет | интерактивная сессия не порождается Оркой |
| «кто работает сейчас» | в `orca-orch.json` **234 диспатча в статусе `running`**, из них **197 старше 24 ч**, самый старый — **6,8 суток** | статус пишется при старте и никогда не сверяется с реальностью |

Последняя строка — отдельный дефект, который бьёт по прозрачности сильнее остальных:
дашборд сегодня не может честно ответить «кто работает прямо сейчас», потому что «running»
означает «когда-то запускался».

### 3.5. Что чинится и чем именно

Четырнадцать правок. Тринадцать из них **не требуют адаптеров** — всё считается по тому, что
уже лежит в `overhead`, журнале, леджере, `orca-orch.json`, каталогах сессий и счетах
провайдеров, то есть попадает в P0.

| # | Что чиним | Как | Где |
|---|---|---|---|
| 1 | Сессия безымянна | `origin` + `repo` + `purpose` из `overhead` (там уже есть `agent`, `model`, `dir`, `tokens`) | `domain/sessions.py`, P0 |
| 2 | Модель не находится | нормализация id: суффиксы `-think`, `-vision`, `-exp`, `-preview`, провайдерский префикс и `,`-склейки в одной таблице `model-aliases.json`; `session.models[]` вместо одного `model` | `domain/models_alias.py`, P0 |
| 3 | Денег нет | четыре сорта на сессию: `measured` (провайдер дал цену), `estimate` (токены × ставка, помечено), `covered-by-residual` (в остатке), `unknown`; в сумму идут только measured | `domain/money.py`, P0 |
| 4 | `running` врёт | три подписи вместо одной: статус Орки, живость процесса, свежесть сессии (последнее сообщение < 5 мин). «Работает сейчас» = процесс жив **и** сессия свежая; иначе `stale-running` с возрастом | `views/sync.py`, P0 |
| 5 | Ставка одна на всё | разложить blended на три компоненты — `rub_in`, `rub_cache`, `rub_out` — решением линейной системы по ценам диспатчей (35 строк, 3 неизвестных), вместо деления общей суммы на общий счётчик. Доказано сверкой: у одной модели разброс $/M в 17 раз, и он весь объясняется долей кэша (8.6) | `domain/money.py`, P0 |
| 6 | Оракул не подключён | шаг `ccusage-diff` (8.7): сверка токенов и `estimate/oracle`, разряды `agree`/`token-drift`/`rate-drift`/`unpriced` | `sources/external/ccusage.py` + `selftest/telemetry.py`, P1 |
| 7 | Не видно в реальном времени | уведомление `sessions` в общем `Envelope`; на Overview строка «сейчас: N сессий, из них M интерактивных, ≈ X ₽» | `app/realtime`, W4 |
| 8 | Кредиты Kiro завышены в 6,4 раза | `usage_summary` — **накопительное** событие на сессию, а продюсер их суммирует. Брать финальное (последнее) значение, а не сумму. Измерено: 419 сессий дают 17 645 «суммой», 7 493 «максимумом» и **2 762 «финальным»** | `harness-ledger.ps1` `Get-KiroCredits`, P0 |
| 9 | Книга превышает счёт | `Σ cost_rub` за день сравнивается с `providerTotalRub` того же дня; превышение = violation `book-over-bill`. Измерено на 17–19 ноября: книга 1 844,78 ₽ против счёта 1 641,40 ₽ | `views/summary.py` + `harness-rules.jsonl`, P0 |
| 10 | Хранилища расходятся в 5,8 раза | violation `store-divergence`: сумма задач в леджере (1 008,86 ₽) обязана совпасть с журналом (5 878,09 ₽); расхождение — потерянная история леджера, а не «разные периоды» | `views/summary.py`, P0 |
| 11 | «Всего» не отвечает на свой вопрос | сумма задач берётся из журнала; под героем строка сверки: «подтверждено счётом X ₽ · счёт есть за N дней из M · до 2026-11-17 счёта нет»; при отсутствии счёта — `unknown`, а не ноль | `views/spend.py`, P0 |
| 12 | `ccusage` не знает валюты и подписывает сумму рублей и долларов как USD | валюта берётся у провайдера: RouterAI ₽ (счётчик `/api/v1/key`), DeepSeek $ (баланс), PlusVibe ₽ (`/v1/balance`). `ccusage.cost` — безразмерный вес, не деньги | `domain/money.py`, P0 |
| 13 | Траты по проекту считаются из задач, а не из сессий | источник — `sessions` (каталог + провайдер + цена), проект из каталога; задачи остаются для «цена на задачу» | `views/spend.py`, P0/P1 |
| 14 | Один счёт как арбитр для всей системы | арбитр — каждый провайдер по своему счётчику; что нечем сверить, помечается «измерено, выписки нет» | `views/spend.py`, P0 |
| 15 | PlusVibe не отдаёт цену запроса | его счёт раздаётся по весам `ccusage` между сессиями: `bill × weight / Σ weight`; сумма по сессиям равна счёту по построению | `domain/money.py`, P0 |

Полный свод — `docs/money-rules.md`: валюта провайдера, четыре сорта числа, формулы проекта и
итога, обязательные сверки и запреты, каждый из которых уже был нарушен на практике.






Вопросы владельца, на которые система обязана отвечать, и что для этого есть:

| Вопрос | Сегодня | После правок |
|---|---|---|
| Сколько стоил этот разговор? | `null` (или ничего) | ≈ 4,78 ₽ после разбивки ставки — `estimate`, покрытие названо |
| Сколько стоит репозиторий вместе с разговорами? | 698,87 ₽ — только задачи | 698,87 ₽ задачи + интерактив, **раздельно**, никогда одной суммой |
| Кто работает прямо сейчас? | 234 «running», из них 197 старше суток | N живых, 231 `stale-running` с возрастом |
| Что делалось в этом репо вчера и кем? | не видно, 47 сессий безымянны | 6 сессий: 2 `interactive`, 4 `dispatch`, с заголовками |
| Какой разговор был дорогим и почему? | не видно | топ сессий по стоимости + разбор по спанам |
| Какой агент дороже на задачу? | не считается | KPI по роли, только `origin = dispatch` |
| Мои оценки денег вообще правдоподобны? | не проверялось никогда | `tokenAgreement` 100 %, `rateCoverage` растёт с 1 %, `rate-drift` виден списком |


Ответы «сколько всего денег» и «сколько из них на задачи» **никогда не сливаются**: это разные
вопросы, и смешивание — ровно та ошибка, от которой защищает правило двух чисел в денежном
блоке.


---

## 4. Матрица возможностей рантаймов

`✅` — есть напрямую, `≈` — выводится как `estimated`, `⚠` — есть частично/через прокси,
`—` — нет (печатается «нет в рантайме»).

| Метрика | opencode | kiro | claude | codex | hermes / новый |
|---|---|---|---|---|---|
| конверт диспатча (роль, модель, длительность, exit) | ✅ Орка | ✅ | ✅ | ✅ | ✅ |
| число ходов | ✅ `session_message` | ✅ `turn_start` | ✅ `assistant` | ✅ `token_count` | — |
| TTFT | ✅ `time.firstToken` | ≈ разница `turn_start`→`assistant` | ≈ `api-request`→`assistant` | ✅ `time_to_first_token_ms` | — |
| токены in/out | ✅ `tokens.*` | — (только кредиты) | ✅ `usage.*` | ✅ `token_count.info` | — |
| cache read / write | ✅ | — | ✅ | ✅ | — |
| reasoning-токены | ✅ | — | ✅ `thinking_tokens` | ✅ | — |
| стоимость в рублях | ✅ `cost` (только там, где провайдер даёт цену) | — | — | — | — |
| кредиты | — | ✅ `usage_summary` | — | — (есть `rate_limits` в %) | — |
| вызовы инструментов + статус | ✅ `part.type=tool` | ✅ `tool_call`/`tool_result` | ✅ `content[].tool_use` | ✅ `custom_tool_call` | — |
| длительность инструмента | ✅ `state.time` | ✅ `durationMs` | — | — | — |
| ошибка инструмента | ✅ `state.status=error`, `metadata.exit` | ✅ `success:false` | ⚠ по результату | ⚠ по output | — |
| запросы разрешения (вмешательство человека) | ⚠ `session_inbox`, `permission` | ✅ `pending_interaction` | ⚠ `queue-operation`, `permission-mode` | ⚠ approvals | — |
| субагенты | ✅ `session.parent_id`, tool `task` | ✅ `sub_agent_start` | ✅ `isSidechain` | ⚠ | — |
| причина остановки | ✅ `finish`, `step-finish.reason` | ✅ `turn_end.stopReason` | ✅ `stop_reason` | ✅ `task_complete.error` | — |
| исход сессии | ✅ `session_v2.idle_outcome` | ⚠ `turn_end.stopReason` | — | ⚠ `task_complete.error` | — |
| текст промптов/ответов | ✅ | ✅ | ✅ | ✅ | — (и не храним, P4) |

Практический вывод: **opencode — самый богатый источник** (единственный, кто отдаёт рубли и
длительность инструмента), **kiro — единственный с кредитами**, **codex — единственный с
готовым TTFT**, **claude — самый полный по токенам на ход**. Поэтому сравнивать агентов
можно только по метрикам, у которых в матрице `✅` у обоих рантаймов; остальное — по колонке,
а не по строке.

Колонка `opencode` покрывает **оба лаунчера** (`terminal` и `opencode2`, см. 1.2): формат
хранения один, различается только путь сессии и `launcher` в `attrs_json`.


---

## 5. Метрики: три уровня

У каждой метрики обязательны `n` (по скольким спанам посчитано), `coverage` (доля диспатчей с
источником) и правило `null`. Порог зелёный/жёлтый/красный — как у существующего чипа:
красный выше лимита, жёлтый при ≥ 80 % лимита или при `n < 5`, серый «нет в рантайме».

### 5.1. Технические (стабильность и цена)

| id | Формула | Источник | Лимит |
|---|---|---|---|
| `ttft_p90` | p90 `ttft_ms` по `kind=turn` | адаптер | 8 с |
| `turn_duration_p90` | p90 `duration_ms` по `turn` | адаптер | 60 с |
| `tokens_per_turn` | `tokens_in / turns` | адаптер | — (наблюдение) |
| `cache_read_share` | `cache_read / (cache_read + tokens_in)` | адаптер | ≥ 50 % |
| `cost_per_dispatch` | `cost_rub` конверта | журнал | по роли |
| `tool_error_rate` | `tool_ok=0 / tool` | адаптер | 5 % |
| `error_class_share` | доля `error_class` по диспатчу | адаптер | — |
| `provider_5xx_per_1k` | 5xx / 1000 вызовов | адаптер + логи | 5 |

Измеренная база для `tool_error_rate` уже есть: **1 220 ошибок на 75 155 вызовов = 1,6 %**.
Значит лимит 5 % — не выдуманный: он в три раза выше текущей нормы.

**Лимиты утверждены владельцем 20.11.2026** (`ttft_p90` 8 с, `turn_duration_p90` 60 с,
`cache_read_share` ≥ 50 %, `tool_error_rate` 5 %); они попадают в `harness-agents.jsonl` как
его числа, а не как догадка кондуктора. `cost_per_dispatch` лимитируется по роли отдельно:
это единственная метрика, у которой нет одного честного порога на всех.


### 5.2. Траектория (как агент идёт к цели)

| id | Формула | Зачем |
|---|---|---|
| `turns_per_dispatch` | `count(turn)` | длинные ходы = дорого и медленно |
| `tools_per_turn` | `count(tool) / count(turn)` | «думает без действий» против «долбит один инструмент» |
| `tool_repeat_max` | максимум повторов одной пары (tool, args-hash) подряд | ловит зацикливание; аргументы хэшируем, не храним |
| `context_growth` | `cache_read` последнего хода / первого | рост контекста = распухание брифа |
| `interventions_per_dispatch` | `count(interaction)` | сколько раз агент ждал человека |
| `subagents_per_dispatch` | `count(session.parent_id ≠ null)` | распараллеливание против линейной работы |
| `self_gate_suspected` | диспатч `role=work`, внутри которого вызван `orca-orch gate`/`reviewer` | нарушение правила «воркер не гейтит себя» — сейчас ловится только глазами |
| `test_runs_per_task` | число tool-вызовов, матчащих `test\|pytest\|npm test\|vitest` | цена проверки; в режиме experiment обязано быть 0 |
| `scope_outside_diff` | tool-вызовы `read`/`grep` по путям вне `git diff --stat` | дисциплина гейта (замерено: гейт читал посторонние файлы 34 мин) |

`tool_repeat_max` и `self_gate_suspected` — две метрики, которые прямо кодируют правила из
`AGENTS.md`, которые сегодня держатся только на дисциплине.

### 5.3. Результат (решена ли задача)

| id | Формула | Источник |
|---|---|---|
| `gate_first_pass` | доля гейтов с `APPROVED` с первой попытки | журнал (42 / 53 сегодня) |
| `fix_round_share` | задачи с `fixRounds > 0` / merged | журнал (лимит 10 %) |
| `merge_rate` | merged / dispatched | журнал |
| `rework_minutes` | минуты между первым CHANGES REQUESTED и APPROVED | журнал |
| `false_blocker_rate` | блокеры гейта, которые следующий гейт или человек не подтвердил | судья + журнал |
| `judge_score` | балл судьи 1–5 по рубрике | `judgements` (фаза P3) |
| `human_intervention_rate` | сессии с ≥ 1 `interaction` / все | адаптер |

### 5.4. Учёт сессий и владельца

Эти метрики отвечают на вопрос «куда уходит работа, у которой нет задачи», и ни одна из них не
входит в KPI агента.

| id | Формула | Зачем |
|---|---|---|
| `live_sessions` | `count(liveness = live)` | «кто работает прямо сейчас» — честный ответ |
| `stale_running` | `count(Orca status=running AND liveness ≠ live)` | сегодня 231 из 234; без этой метрики «running» врёт (раздел 3.4) |
| `interactive_share_pct` | `estimate_rub(origin=interactive) / (measured + estimate)` | сколько работы ушло в разговоры, а не в задачи |
| `unattributed_share_pct` | токены сессий с `join_kind = none` / все токены | цена слепой зоны; измеряется, а не замалчивается |
| `estimate_coverage_pct` | сессии с сортом `estimate` / сессии без `measured` | честность оценки: сколько из «без цены» мы вообще смогли оценить |
| `model_switch_count` | переключений модели внутри сессии | ломает построчную атрибуцию, если не считать |
| `session_tokens_blended` | `tokens_in + tokens_out + cache_read` | знаменатель blended-ставки |
| `tools_per_session` p90 | `count(tool)` | «агент долго думает» против «агент работает» |
| `session_age_hours` | `now − last_event_at` | отличает живую сессию от брошенной |

Правило «оценка не равна измерению» здесь важнее, чем где-либо: `interactive_share_pct`
считается по `estimate`, и на экране он всегда стоит рядом с покрытием — иначе доля выглядит
измеренной, а это домысел.


---

## 6. Метрики по каждому агенту

Требование «каждый агент ведёт свои метрики» реализуется **контрактом**, а не набором
хардкода в UI: файл `~/.config/opencode/state/harness-agents.jsonl`, по строке на агента.
Файл принадлежит владельцу, дашборд его только читает (как `harness-rules.jsonl`).

```json
{
  "agent": "backend",
  "class": "worker",
  "runtimes": ["opencode", "kiro"],
  "kpis": [
    { "id": "cost_per_merged", "metric": "cost_per_dispatch", "agg": "sum/merged",
      "target": 40, "limit": 60, "unit": "RUB", "direction": "lower" },
    { "id": "tool_error", "metric": "tool_error_rate", "agg": "mean",
      "target": 0.02, "limit": 0.05, "unit": "ratio", "direction": "lower" },
    { "id": "turns", "metric": "turns_per_dispatch", "agg": "p90",
      "target": 60, "limit": 90, "unit": "turns", "direction": "lower" },
    { "id": "tests", "metric": "test_runs_per_task", "agg": "p50",
      "target": 3, "limit": 8, "unit": "runs", "direction": "lower" }
  ]
}
```

### 6.1. Контракт по ролям (стартовый набор)

| Агент | Свои метрики (кроме общих технических) | Почему именно эти |
|---|---|---|
| `conductor` | `minutes_to_first_gate` p90, `idle_share` (доля времени без диспатча и без гейта при открытой задаче), `dispatch_failures`, `gate_rounds_per_task`, `budget_overrun_count` | кондуктор идлит не из-за работы; сейчас это видно только по часам |
| `architect` | `spec_first_pass` (доля спек, прошедших гейт с первого раза), `spec_rounds_to_approved`, `tasks_per_spec`, `context_bundle_complete` (claimed) | цена переписывания спеки — самый дорогой цикл |
| `backend` | `cost_per_merged`, `tool_error_rate`, `turns_per_dispatch`, `test_runs_per_task`, `fix_round_share` | основная работа: качество и цена кода |
| `ui-polisher` / `-pro` | `skills_loaded_compliance` (строка `SKILLS:` в отчёте — claimed, сверяется с хуком), `screenshot_evidence_rate`, `motion_gate_rejections`, `build_failures` | правило «без загруженных скиллов задание не принято» сегодня проверяется вручную |
| `reviewer` | `verdict_rate`, `first_pass_approve_rate`, `false_blocker_rate`, `minutes_per_gate`, `scope_outside_diff` | «гейт на flash не вынес вердикт» и «читал посторонние файлы» — измеряемые провалы |
| `reviewer-deep` | то же + `escalation_precision` (доля эскалаций, где глубокий гейт действительно нашёл блокер) | цена эскалации |
| `spec-check` | `escalate_rate`, `blockers_per_spec`, `false_escalations` | калибровка дешёвого гейта |
| `wiki-keeper` | `notes_touched_per_merge`, `wiki_stale_notes` | «после мержа wiki синхронизирована» |
| `composer` / `sfx-designer` | `cost_per_asset`, `request_failures`, `manifest_completeness` | деньги на ассеты |
| `explore` | `tokens_per_brief`, `cache_read_share`, `brief_reuse` | бриф — вход всех дорогих вызовов |
| `owner` (не агент, но субъект учёта) | `session_count`, `tokens_blended`, `estimate_rub`, `top_purpose`, `interactive_share` | это разговоры владельца с агентом; считаются отдельно от любой роли и не входят в KPI агентов |

### 6.2. Как считается

Агрегация `origin × agent × runtime × период` по спанам и журналу, на сервере, при чтении
(`serve.py`, как `summary.cost` сегодня). Ничего не материализуется, пока не станет медленно.

Правила:
* **KPI агента считается только по `origin = dispatch`.** Интерактивная сессия владельца не
  может улучшить или испортить метрику роли — она не выполняла бриф и не проходила гейт;
* метрика агента считается **только по строкам с `join_kind ∈ {session-id, hook}`**, если в
  контракте не сказано `"allow_dir_window": true`;
* если KPI опирается на возможность, которой нет у рантайма (например, TTFT у kiro), ячейка
  печатает «нет в рантайме», а строка агента получает пометку «KPI частичный: 3 из 4»;
* агент без единого диспатча в окне — не «зелёный», а «нет данных»;
* `owner` — отдельная строка экрана Agents, всегда с пометкой `estimate` и покрытием.


### 6.3. Самоотчёт агента: `claimed`, никогда не `measured`

**Блок обязателен** (решение владельца, 20.11.2026). Воркер заканчивает отчёт строкой:

```
METRICS: turns=41 tools=27 tests=4 gate_self_calls=0 skills=animate,impeccable
```

Сервер парсит блок в спаны с `capability: "claimed"` и показывает его **рядом**, отдельным
столбцом. Расхождение `claimed` против `measured` (например, воркер заявил 4 прогона тестов, а
в трейсе их 0) — самостоятельная метрика `claim_accuracy` и кандидат в правило. Это дешёвый
детектор отчётов, написанных «по памяти».

Поскольку блок обязателен, отсутствие строки — не «нет данных», а **дефект отчёта**:
диспатч получает `claim_missing` (violation kind), попадает в недельный review и в счётчик
агента. Это единственная новая проверка, которая вводится в `harness-rules.jsonl` сразу как
`proposed`, а не как наблюдение. Условия, при которых блок не требуется (диспатч без отчёта
вообще — например, гейт), описываются в контракте агента полем `"report": false`.


---

## 7. Хранение: `harness.db` schema v2

Дополняем существующую схему, не ломая её (v1 остаётся читаемой, `schema_meta.version = 2`).

```sql
CREATE TABLE sessions (                  -- корень трассировки: диспатч, чат, автоматизация
  id TEXT PRIMARY KEY,                  -- runtime:session_id
  runtime TEXT NOT NULL, session_id TEXT NOT NULL,
  origin TEXT NOT NULL,                 -- dispatch | interactive | automation | subagent | probe
  dispatch_id TEXT, task_key TEXT, repo TEXT, spec TEXT,
  agent TEXT, role TEXT,                -- role только у dispatch, иначе NULL
  models_json TEXT,                     -- список моделей сессии: она их меняет
  provider TEXT, purpose TEXT, attribution_json TEXT,
  started_at TEXT, ended_at TEXT, last_event_at TEXT,
  turns INTEGER, tool_calls INTEGER, tool_errors INTEGER,
  tokens_in INTEGER, tokens_out INTEGER, cache_read INTEGER,
  cache_write INTEGER, reasoning_tokens INTEGER,
  cost_rub REAL, cost_kind TEXT,        -- measured | estimate | covered-by-residual | unknown
  credits REAL, credit_kind TEXT,
  parent_session_id TEXT, join_kind TEXT, join_confidence REAL,
  liveness TEXT,                        -- live | stale | ended | unknown
  capability TEXT NOT NULL, attrs_json TEXT, updated_at TEXT NOT NULL
);
CREATE INDEX sessions_origin_at ON sessions(origin, started_at);
CREATE INDEX sessions_dispatch ON sessions(dispatch_id);
CREATE INDEX sessions_repo_at ON sessions(repo, started_at);
CREATE INDEX sessions_live ON sessions(liveness, last_event_at);

CREATE TABLE spans (
  span_id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,             -- spans.session_id -> sessions.id
  dispatch_id TEXT, task_key TEXT, repo TEXT, spec TEXT,
  runtime TEXT, agent TEXT, model TEXT, kind TEXT NOT NULL,  -- session|turn|tool|interaction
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
CREATE INDEX spans_dispatch ON spans(dispatch_id);
CREATE INDEX spans_task ON spans(task_key);
CREATE INDEX spans_runtime_at ON spans(runtime, started_at);
CREATE INDEX spans_agent_at ON spans(agent, started_at);
CREATE INDEX spans_kind ON spans(kind);

CREATE TABLE judgements (
  id TEXT PRIMARY KEY, session_id TEXT, span_id TEXT,
  judge_model TEXT, rubric TEXT, rubric_version TEXT,
  score REAL, verdict TEXT, rationale TEXT,
  cost_rub REAL, evidence_path TEXT, created_at TEXT, updated_at TEXT NOT NULL
);
CREATE INDEX judgements_session ON judgements(session_id);

CREATE TABLE telemetry_meta (            -- watermark чтения сырья
  key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL
);
```

Плюс три колонки к `dispatches`: `session_id`, `join_kind`, `capability` (ALTER TABLE, v2).

`model-aliases.json` — не таблица, а файл рядом с `harness-agents.jsonl`: карта
`сырое имя → каноническое имя` для нормализации ставок (раздел 3.5, правка 2). Он же чинит
`session.models[]` с несколькими моделями, чтобы оценка не падала в `null` из-за суффикса
`-think`.

Правила записи:
* `sessions` — upsert по `id`; `spans` — upsert по `span_id`; повторный разбор того же
  транскрипта не плодит строки;
* watermark `telemetry_meta['<runtime>:<path>'] = <offset|ordinal|mtime>` — читаем только
  хвост; полный переразбор доступен явной командой `backfill`;
* писатель один — `harness-db.py` (`span`, `session`, `judgement`, `telemetry-meta`), вызывается
  продюсером батчем и хуком точечно; при недоступной базе — в outbox, как сейчас.

Объём: ≈ 80 тыс. спанов за всю историю Орки, ≈ 16 МБ при `attrs_json` без текстов.
Агрегаты хранятся **бессрочно**; `evidence bundle` — 14 дней (раздел 8.4); сырьё не копируется.

---

## 8. Сбор

### 8.1. Три пути, все идемпотентные

| Путь | Когда | Что даёт | Цена |
|---|---|---|---|
| **A. Хук** | в момент события, во время работы | `interaction`, границы хода, точный join | 0 (локальный вызов) |
| **B. Батч-адаптер** | по расписанию (`harness-sync.ps1`, сейчас раз в N минут) | `turn`/`tool`/токены/TTFT по завершённым и идущим диспатчам | ~0, один проход по хвосту |
| **C. Backfill** | вручную/по требованию | история с 2026-09 | бесплатно, но долго (3,9 ГБ) |

`harness-sync.ps1` уже существует и держит лок, чтобы не пересекаться с ручным запуском —
новый шаг встраивается туда же, а не в отдельный планировщик.

### 8.2. Адаптер — это контракт, а не файл

```
адаптер(runtime) -> {
  probe():            {available, root, version}
  sessions(since):    [{session_id, dir, started_at, ended_at, model, source_path}]
  spans(session):     [span]            # turn | tool | interaction
  capability:         {ttft: "direct|estimated|none", tokens: ..., tools: ...}
}
```

Реализации: `opencode`, `kiro`, `claude`, `codex`, `envelope` (пустой, для неизвестных).
`envelope` обязателен: он делает новый рантайм рабочим в день появления.

### 8.3. Рантайм без адаптера

hermes (или что появится): `probe()` вернул `available: false` → диспатч получает только
конверт, `capability: "envelope"`, и на экране Agents его метрики показывают «нет в
рантайме» с подсказкой, какой адаптер нужен. Ни одна сводная цифра не падает и не врёт.
Стоимость и кредиты для него берутся из провайдера (как сегодня для PlusVibe residual).

### 8.4. Что не храним и как редактируем

* Тексты промптов, ответов и аргументов инструментов **не попадают в спаны**. Храним
  `prompt_len`, `prompt_sha256`, `args_sha256`.
* `evidence bundle` (`state/evidence/<dispatch>/`) пишется только для «интересных» диспатчей —
  ровно по шести условиям из раздела 9 плюс ручной запрос из UI — и живёт 14 дней:
  последовательность ходов и инструментов + строки ошибок + хвост вывода. Один список условий
  в одном месте (`harness-agents.jsonl` → `judge.triggers`), чтобы bundle и судья не разошлись.

* Перед записью bundle проходит маску: `sk-…`, `Bearer …`, `api[_-]?key`, содержимое
  `~/.config/opencode/secrets/*`, `password=`, приватные ключи. Маска — регекспы в одном
  месте (`scripts/harness-redact.py`), покрытие проверяется тестом на фикстурах.
* Содержимое секретов не читается вообще: адаптеры не открывают файлы из `secrets/`.

### 8.5. Внешний оракул: `ccusage` как независимая сверка

Прежде чем писать парсер, проверено, что уже существует. `ccusage` (MIT, 19,5k звёзд, 20
источников) читает локальные данные агентских CLI и отдаёт сессии с токенами и стоимостью.
Проверено на этой машине 20.11.2026: `npx ccusage@latest opencode session --json` отдаёт
**2 206 сессий**, `claude` — 83, `codex` — 139, `hermes` — 0 (нет данных).

Что это даёт и чего не даёт:

| Есть | Нет |
|---|---|
| обнаружение сессий в 20 рантаймах (claude, codex, opencode, hermes, goose, gemini, copilot, cline, amp, droid, kimi, qwen, zcode, …) | **kiro не поддерживается** — ни команды, ни источника |
| токены (input/output/cache read/cache creation) и стоимость в USD по LiteLLM-прайсу | спанов: ни ходов, ни инструментов, ни TTFT |
| `--json` со списком сессий и `modelBreakdowns[]` | наших сущностей: задач, гейтов, ролей, рублей, кредитов |
| сверка «наши цифры против чужих» бесплатно | реального времени и хранения в нашем журнале |

Отсюда роль в системе — **оракул, а не источник истины**:

1. **Сверка токенов.** Наши токены обязаны совпасть с `ccusage` по каждой сессии. Первый
   прогон: **17 из 17 сопоставимых сессий совпали в пределах 2 %** — значит конвейер токенов
   в продюсере верен, и это подтверждено независимой реализацией.
2. **Карта источников.** Для нового рантайма (`hermes`, `amp`, `goose`) сначала смотрим, как
   его читает `ccusage`, — это документация формата, написанная другими людьми.
3. **Запасной путь.** Рантайм, для которого у нас нет адаптера, но есть в `ccusage`, получает
   сессии/токены от него (`capability: "external"`), а спаны — нет.
4. **Деньги там, где их не отдаёт никто.** Для PlusVibe цена запроса не приходит, и
   `ccusage.totalCost` становится **весом** для раздачи счёта между сессиями (раздел 8.8).
   Для RouterAI, DeepSeek и OpenAI он не нужен как источник цены: провайдер отдаёт её сам, и
   `ccusage` сходится с ней до копейки.

### 8.6. Сверка нашла главное: ccusage не знает валюты

`ccusage` складывает все источники в одну колонку `cost` и подписывает её `USD`. На этой машине
это неправда, и это проверено у самих провайдеров:

| Провайдер | Валюта счёта | Чем подтверждено |
|---|---|---|
| **RouterAI** | **₽** | `/api/v1/key` → `usage: 4000.0066`, `credits: -0.0066`; наши сессии дают 3 655,91 ₽, расхождение −8,6 % (часть запросов вне сессий) |
| **PlusVibe** | **₽** | `/v1/balance` → 585,10 ₽, `spendMonthRub` 2 514,90 ₽ |
| **DeepSeek** | **$**, только оценка | баланс `$20,28`; **выписки нет**, а `cost` у него считает каталог opencode, а не провайдер |

Поэтому `ccusage`-итог **$4 050,08 — это не деньги**, а сумма рублей RouterAI и долларов
DeepSeek в одной колонке. Ровно та ошибка, которую нельзя допускать в нашей книге.

**Правило: валюта берётся у провайдера, никогда из `ccusage`.** У `ccusage` берём только
`totalCost` как **вес** и токены как **сверку** — обе величины безразмерны относительно валюты.
Полный свод правил — `docs/money-rules.md`.

Отдельно про DeepSeek: у него **нет помесячного счётчика**, а баланс в истории прыгнул
`$0,37 → $20,28` за 15 минут (пополнение), то есть аккаунт живёт на двадцатках. При таком
пополнении $324,41 за месяц выглядят подозрительно, и это **единственная незакрытая позиция**
в деньгах: её надо подтвердить выпиской, а не каталогом opencode.

### 8.7. Сколько потрачено на каждый проект (06.05–20.11.2026)

Счёт: цена сессии в валюте её провайдера, проект — из каталога сессии, PlusVibe (единственный
без цены запроса) раздаётся по весам `ccusage`.

| Проект | Сессий | Токенов | ₽ RouterAI | $ DeepSeek | PlusVibe ₽ | **Итого ₽** |
|---|---|---|---|---|---|---|
| cinderhold | 751 | 7,3 млрд | 3 328,07 | 201,22 | 1 281,50 | **21 155** |
| language-service | 531 | 8,0 млрд | 0,17 | 57,66 | 440,59 | **5 182** |
| kanji-flow | 444 | 4,1 млрд | 138,72 | 29,03 | — | **2 526** |
| harness-dashboard | 176 | 2,0 млрд | — | 5,52 | 788,45 | **1 242** |
| alex4 (домашний каталог) | 66 | 1,2 млрд | 110,96 | 8,36 | — | **799** |
| traider-bot | 17 | 1,8 млрд | — | 9,15 | — | **753** |
| admin-kanji | 88 | 0,4 млрд | — | 4,11 | — | **338** |
| Kanji Flow | 67 | 0,4 млрд | — | 3,92 | — | **322** |
| R4-exits | 21 | 0,6 млрд | — | 3,59 | — | **296** |
| kanji-flow-infra | 11 | 0,1 млрд | — | 0,68 | — | **56** |
| остальные | 6 | — | — | — | — | **78** |
| **Всего** | **2 278** | **26,2 млрд** | **3 655,91** | **324,41** | **2 514,90** | **32 846** |

В таблице суммы честные по валютам: RouterAI и PlusVibe в рублях, DeepSeek в долларах и
пересчитан по курсу 82,2281. Из 32 846 ₽ **6 170,81 ₽ подтверждены счётчиками провайдеров**,
остальное — оценка DeepSeek, у которого выписки нет.


Сверка с провайдерами (это и есть проверка метода, а не самоотчёт):

| Провайдер | Наши сессии | Счётчик провайдера | Статус |
|---|---|---|---|
| RouterAI | 3 655,91 ₽ | 4 000,01 ₽ | **расхождение −8,6 %** (запросы вне сессий, аккаунт с 11.11) |
| PlusVibe | 2 514,90 ₽ | 2 514,90 ₽ | **сходится** (счёт раздан по весам) |
| DeepSeek | $324,41 ≈ 26 676 ₽ | счётчика нет, только баланс $20,28 | **оценка, не подтверждено** |

Отсюда два числа, которые нельзя сливать:

| | Сумма | Что это |
|---|---|---|
| **Подтверждено счётчиками** | **6 170,81 ₽** | RouterAI + PlusVibe, обе позиции в рублях |
| Плюс оценка DeepSeek | + 26 675,52 ₽ | $324,41 по каталогу opencode, выписки нет |
| **Верхняя граница** | **32 846,33 ₽** | если DeepSeek действительно столько списал |


Что видно:

* **cinderhold — 21 155 ₽ (64 %)**: 3 328 ₽ на RouterAI, $201 на DeepSeek и 1 282 ₽ интерактива
  в PlusVibe.
* **language-service — 5 182 ₽, почти целиком DeepSeek** ($57,66 при 8,0 млрд токенов): дешёвая
  модель на огромном объёме.
* **harness-dashboard — 1 242 ₽**, из них 788 ₽ PlusVibe — это разговоры владельца; задачи
  репозитория стоят около 450 ₽.
* **Токены ≠ деньги:** language-service сжёг больше всех токенов, но стоил в 4 раза меньше
  cinderhold.

### 8.8. Что чинится по деньгам

| # | Что | Как | Где |
|---|---|---|---|
| 12 | ~~RouterAI считается в рублях~~ — **отменено**: рубль был верен, ошибался я, а не код | валюта берётся у провайдера и только у него: RouterAI ₽, DeepSeek $, PlusVibe ₽; `ccusage` валюты не знает и её не задаёт | `domain/money.py`, P0 |
| 13 | Траты по проекту считаются из задач, а не из сессий | источник — `sessions` (каталог + провайдер + цена), проект из каталога; задачи остаются для «цена на задачу» | `views/spend.py`, P0/P1 |
| 14 | Один счёт как арбитр для всей системы | арбитр — каждый провайдер по своему счётчику: RouterAI `/api/v1/key`, PlusVibe `/v1/balance`, DeepSeek — баланс в USD; что нечем сверить, помечается «измерено, выписки нет» | `views/spend.py`, P0 |
| 15 | `ccusage` называет сумму разных валют «USD» | его `cost` берём только как безразмерный вес и сверку токенов; в рублёвые суммы он не входит никогда | `sources/external/ccusage.py`, P1 |

Kiro остаётся отдельным: кредиты подписки, фиксированная цена, правка 8 (×6,4) в силе.
Codex — подписка $20/мес, заявлена в тарифах и считается долей месяца.


## 9. LLM-as-judge: когда и сколько

Судья нужен ровно там, где числа не отвечают на вопрос «а правильно ли агент поступил».

* **Что судим:** одна **сессия** = один вердикт по рубрике из 4 пунктов: (1) следовал ли
  брифу (для интерактивной — держался ли темы), (2) выбрал ли правильные инструменты, (3) не
  выдумал ли факты (сверка с выводом инструментов), (4) не сделал ли лишнего (scope creep).
* **Когда:** сессия попадает в разбор, если верно **хотя бы одно** из шести условий
  (утверждено владельцем 20.11.2026):

  | # | Условие | Что ловит |
  |---|---|---|
  | 1 | гейт вернул `CHANGES REQUESTED` | там всегда есть чему учиться |
  | 2 | `tool_error_rate` сессии > 5 % | агент тыкался вслепую |
  | 3 | `tool_repeat_max` > 10 | зацикливание |
  | 4 | `cost_rub`/`estimate_rub` выше p90 своей роли или `origin` | аномально дорого |
  | 5 | `interventions_per_session` > 0 | **агент ждал человека** — числа не объясняют, чего он не смог |
  | 6 | `error_class = usage-limit` | **упёрся в лимит провайдера** — провал не агента, но работа потеряна |


  Плюс 10 % случайных для калибровки (иначе судья видит только провалы и его балл перестаёт
  быть средним) и кнопка «разобрать» в UI. Условия 5 и 6 добавлены по решению владельца: это
  ровно те два случая, где метрики показывают симптом, а причину знает только разбор.

* **Чем:** `plusvibe/deepseek-v4.1-flash-1017`, `reasoning_effort: "none"`. Один прогон ≈ 0,2 ₽.
* **Бюджет:** ≤ 100 ₽/мес, считается из `costs` журнала (как любая другая трата), при
  превышении судья выключается и говорит об этом, а не «работает тихо».
* **Калибровка:** на золотом наборе (раздел 10) судья обязан совпадать с ручной оценкой на
  ≥ 80 % сессий; ниже — вердикты помечаются `uncalibrated` и в KPI не входят.
* **Запрет самооценки (P7):** судья не судит сессии той же модели, что и он сам, и не судит
  гейт, чей вердикт он же выносил.
* **Хранение:** `judgements` + `rationale`; `rationale` — цитаты из bundle, не пересказ.

Судья — это `estimated`, а не `measured`: числа в KPI он не подменяет, он живёт отдельным
столбцом, как `estimate` у Kiro.

---

## 10. Золотой набор и эвалы

`harness-lab` уже даёт нужную механику: `-Control` (бесплатно, доказывает, что проверка
отличает решение от пустой фикстуры и от правдоподобно неверного), `-Live` (один диспатч),
`-CheckResult`, `-Compare` (pass → fail = регресс), и `evals.jsonl` с
`run/task/result/minutes/credits/gateRounds/gateVerdict/gateFinding`.

Добавляем:
* **классы задач на агента**: по 3 задачи на роль (backend, ui, reviewer, docs) — сейчас в
  `tasks.json` 4 задачи, покрытие ролей частичное;
* **judge-поле** в строке эвала (`judgeScore`, `judgeVerdict`) — чтобы регресс качества был
  виден рядом с регрессом прохождения;
* **правило**: изменение промпта агента или смена модели = обязательный `-Control` перед
  `-Live` (дёшево и ловит сломанную проверку);
* **золотой набор для судьи**: 30 диспатчей с ручной оценкой владельца, размечаются один раз,
  используются для калибровки.

---

## 11. Что берём из готовых инструментов

| Фича | Откуда | Решение | Почему |
|---|---|---|---|
| Обнаружение сессий и токены/стоимость по 20 CLI | **`ccusage`** | **Берём как оракул** (раздел 8.5): сверка адаптеров, карта форматов, запасной путь для рантайма без адаптера | проверено на этой машине: 2 206 сессий opencode, 83 claude, 139 codex; kiro не поддерживается |
| Модель трейса (trace → span → attributes) | OTel | **Берём как модель данных** | протокол и модель стабильны; заново рисовать дерево спанов незачем |
| ОТel SDK для эмита спанов | OTel Python | **Не берём в сервер** | он для инструментирования кода, который мы контролируем; мы читаем чужие транскрипты. Плюс зависимость ломает «работает без установки» |
| OTel-семантика `gen_ai.*` | OTel GenAI SIG | **Берём как имена** | иначе наш словарь — остров; но все атрибуты пока Development, поэтому только имена |
| OTLP-экспорт | OTel | **Откладываем в P4** | страховка на будущее, отдельный модуль с зависимостью, сервер от него не зависит |
| Дерево трейса в UI (сессия → шаги → инструменты) | Langfuse, Phoenix | **Идею берём; инструмент — пересматриваем на P4** (см. 11.1) | самая полезная фича всех LLMOps, и самая дорогая часть нашей руки |
| LLM-as-judge, встроенный в UI | Langfuse | **Идею берём, менеджмент судьи — свой** (раздел 9) | нашему судье нужны шесть триггеров и бюджет в рублях, которых у Langfuse нет |

| Управление промптами | Langfuse, LangSmith | **Не берём** | наши промпты — брифы на диске под git; версия = коммит |
| Датасеты и эксперименты | LangSmith, Langfuse, promptfoo, DeepEval | **Не берём как инфраструктуру**: у нас `harness-lab` + `-Control` | своё уже работает, дешевле и тестирует живого воркера, а не мок |
| Прокси перед провайдером (Helicone) | Helicone | **Не берём** | второй хоп в критическом пути и точка отказа; деньги уже считаются из сессии и провайдера |
| ClickHouse / OLAP | Langfuse v3 | **Не берём** | ≈ 16 МБ спанов за всю историю; SQLite хватает на порядки |
| Prometheus + Grafana | стандарт | **Не берём** | pull-модель, отдельный контур; дашборд считает сам, и он read-only |
| Arize Phoenix (эмбеддинги, галлюцинации RAG) | Phoenix | **Не берём** | у нас нет RAG; галлюцинации ловим судьёй по сверке с выводом инструментов |

Итог по «велосипеду» — три разных вопроса, три разных ответа:

| Что | Изобретаем? | Чем закрыто |
|---|---|---|
| модель спанов, имена полей | **нет** | модель OTel + `gen_ai.*` |
| обнаружение сессий, токены, стоимость по рантаймам | **нет** | `ccusage` как оракул + запасной путь |
| хранение и запросы | **нет** | SQLite (тот же, что уже пишет журнал) |
| UI | **нет** | существующий дашборд, новый экран |
| чтение транскриптов в спаны (ходы, инструменты, TTFT) | **да, придётся** | библиотек нет: форматы приватные и меняются; kiro не покрыт ничем. Это ~200 строк на рантайм |
| сущности Орки (задача, гейт, роль, рубли, кредиты) | **да, придётся** | этого нет ни у кого: наш предметный слой |

Единственный кандидат на тяжёлый сторонний сервис — Langfuse, и он отклонён измерением: 16 МБ
спанов против минимума ~16 ГБ RAM на пять контейнеров, при том что ни один из них не знает про
задачи, гейты, рубли и кредиты Орки.

**Почему парсеры всё равно наши.** Все четыре рантайма пишут приватные форматы: SQLite-схема
`opencode.db`, `messages.jsonl` Kiro, `projects/*.jsonl` claude, `rollout-*.jsonl.zst` codex.
Инструментирование и прокси здесь не работают по определению: агенты — сторонние CLI, мы не
контролируем их код и не можем запретить им писать так, как они хотят. Единственный способ
получить *спаны* — прочитать то, что они уже записали. Именно этого `ccusage` не делает: он
останавливается на сессии.

### 11.1. Langfuse: не сейчас, но пересматриваем на P4

Прежний отказ был сформулирован слишком категорично. Честный расклад:

| Что Langfuse даёт | Наша альтернатива | Кто выигрывает |
|---|---|---|
| готовое дерево трейса (сессия → шаги → инструменты, тайминги, фильтры, поиск, аннотации) | drill-down руками в `src/main.js` (3 685 строк) | **Langfuse**, и это самый сильный аргумент за него |
| экран «Sessions» с группировкой | наш экран Agents + Sessions | ничья |
| управление судьёй: оценщики, очереди аннотаций, аналитика баллов | свои шесть триггеров + бюджет в рублях | ничья по возможностям, но у Langfuse это готово |
| задачи, гейты, диспатчи, роли, рубли, кредиты Kiro, валюты провайдеров | наш журнал | **мы**: Langfuse этого не знает и не узнает |
| чтение транскриптов четырёх рантаймов | наши адаптеры | **мы**: у Langfuse нет адаптера ни под один из четырёх |
| read-only по конструкции | у нас сервер не имеет ни одного пути записи | **мы** |

Цена: пять контейнеров (web, worker, Postgres, ClickHouse, Redis) и минимум ~16 ГБ RAM — на той
же машине, где работают агенты. Объём спанов это не оправдывает: 2 278 сессий × ~90 спанов
≈ **200 тыс. строк**, ≈ 40 МБ. Но операционный вес — реальный.

**Решение.** Источник истины остаётся наш: деньги, задачи и роли в Langfuse не появятся никогда,
поэтому переносить туда учёт нельзя ни при каких условиях. Но **смотреть спаны** можно в нём — и
для этого спека `telemetry-plane` уже содержит P4 «OTLP-экспорт одной стороной».

Порядок действий:

1. **Сейчас** (P3) drill-down строим свой — он обязан показывать контекст, которого у Langfuse
   нет: задачу, роль, гейт, сорт денег и `join_kind`. Без этого экран бесполезен как инструмент
   харнесса.
2. **На P4** включаем OTLP-экспорт и смотрим на живые спаны глазами Langfuse, не удаляя свой.
3. **Тогда решаем по факту.** Если ручной drill-down окажется дорогим в поддержке, Langfuse
   становится просмотрщиком, а наш экран сокращается до «контекст задачи + ссылка в Langfuse».

**Что перевернуло бы решение раньше:**

- рантаймов станет больше пяти, и писать UI под каждый станет дороже, чем поднять пять
  контейнеров;
- судья начнёт итерироваться чаще раза в неделю (очереди аннотаций у Langfuse сильно лучше
  ручных);
- ручной drill-down уйдёт за оценку в ~600 строк и две недели поддержки.

### 8.10. Живой слой: плагин внутри агента, а не отчёт модели

Транскрипт отвечает на вопрос «что было», но не на вопрос «что происходит»: он появляется
дисками позже, теряет границы инструментов и ничего не знает про MCP и разрешения. Это чинится не
парсером, а **плагином внутри рантайма** — ровно так делают все крупные инструменты
(`openinference`, OpenLLMetry, Langfuse SDK): подменяют границу вызова, а не просят модель
отчитаться.

**Доказательство, что механизм работает у нас:** Орка уже ставит
`~/.config/opencode/plugins/orca-opencode-status.js` — 62 КБ, подписан на шину OpenCode и
отправляет статус воркера в Орку. Мы не изобретаем канал, а добавляем второй получатель.

Что видно из его подписок (проверено чтением кода плагина, не документации):

| Событие | Что даёт |
|---|---|
| `session.next.prompt.admitted` | граница хода, текст запроса |
| `session.next.step.started` | начало шага модели |
| `session.next.tool.called` | **имя инструмента**, `callID`, `messageID` |
| `session.next.tool.progress` | инструмент в работе |
| `message.updated` → `part.type = "tool"` | `part.tool`, `part.state.status` (`completed`/`error`) |
| `permission.asked` / `permission.replied` (и `v2`) | запрос разрешения — вмешательство человека |
| `question.asked` / `replied` / `rejected` | вопрос агенту |
| `session.idle` / `session.error` / `session.status` | завершение и сбой |

Отсюда три следствия для дизайна:

1. **Спаны инструментов и разрешений приходят живьём**, а не через минуты после конца диспатча.
   Это то, что нужно `tool_error_rate`, `interventions_per_session` и экрану «сейчас работает».
2. **MCP виден структурой, а не догадкой.** Даже без плагина MCP-вызовы различимы по префиксу
   имени (`mcp_codegraph_codegraph_explore` в Kiro, `mcp_*` в OpenCode), но плагин даёт
   `server`/`tool` раздельно и с таймингом.
3. **Транскрипт остаётся нужен** — для истории, для бэкфилла и для денег (токены и цены приходят
   только оттуда). Слои не заменяют, а дополняют друг друга:

| Вопрос | Кто отвечает |
|---|---|
| сколько токенов и денег | транскрипт (провайдерская цена) |
| что было три месяца назад | транскрипт (хуки не хранят историю) |
| какой инструмент вызван, с каким статусом, сколько шёл | **плагин** (и транскрипт — задним числом) |
| кто ждал разрешения человека | **плагин** (`permission.asked`) |
| что происходит прямо сейчас | **плагин** |

**Словарь спанов берём готовый, чтобы RAG не потребовал переделки.** `openinference.span.kind`
(его читают Phoenix и Langfuse) плюс наши `gen_ai.*`:

| kind | Что это | Наши сегодня | Будущий RAG |
|---|---|---|---|
| `LLM` | вызов модели | `turn` | — |
| `TOOL` | вызов инструмента | `tool` | — |
| `RETRIEVER` | поиск по базе знаний | — | **появится здесь** |
| `EMBEDDING` | векторизация | — | **появится здесь** |
| `AGENT` | вызов субагента | `subagent` | — |
| `CHAIN` | составной шаг | — | оркестратор RAG |
| `GUARDRAIL` | проверка/фильтр | — | фильтр контекста |

**Как RAG будет трассироваться, когда появится** — три формы, и все три уже покрыты:

1. **RAG как MCP-сервер** → это `TOOL`-спан с `mcp.server`, `mcp.tool`, `mcp.args_hash`;
   дополнительно `RETRIEVER`-атрибуты (`retriever.top_k`, `retriever.returned`,
   `retriever.score_max`), если сервер их отдаёт.
2. **RAG внутри нашего кода** (свой агент, свой скрипт) → там законно ставить OTel SDK: это код,
   который мы контролируем, и зависимость в отдельном процессе не нарушает «сервер без установки».
3. **RAG как внешний сервис** → читаем его собственный OTel/логи, а к нам приходит `RETRIEVER`-спан.

Ни в одном случае не нужна новая модель данных: тот же `spans` с другим `kind` и другим набором
`attrs_json`. Именно поэтому словарь берём сейчас, а не тогда, когда RAG появится.

### 8.11. Что это меняет в волнах

Плагин перестаёт быть отложенным хвостом (`P2'`) и становится источником первого класса:

| Было | Стало |
|---|---|
| `P2'` спул хуков claude/codex — отложено | **P1g** плагин OpenCode — в одной волне с адаптером opencode |
| хуки как «запасной путь» для join | хуки — **основной источник** спанов инструментов и разрешений; транскрипт — история, бэкфилл и деньги |
| kiro `pending_interaction` только из транскрипта | плюс хук Kiro (`~/.kiro/hooks/`, файл `orca-agent-status.json` уже есть) |

Порядок внутри P1: сначала плагин (живые спаны), потом адаптер (история) — потому что живой слой
даёт то, чего история не даёт вообще.

**Что не изменится никогда:** если Langfuse появится, то как **просмотрщик спанов**, а не как
источник истины и не как место, где считаются деньги. Экспорт — односторонний.

**Контракт экспорта (если P4 включится).** Отправляем спаны **с токенами и без цены**. Причина
прямая: Langfuse считает стоимость по своему каталогу моделей и подписывает её валютой, которую
не знает, — это ровно та ошибка, что дала «$4 050» у `ccusage` и «$29,2/M вместо 29,2 ₽/M» в
нашем первом разборе. Поэтому:

- `gen_ai.usage.*` — да; `cost` — нет (поле не отправляется, колонки стоимости в Langfuse
  игнорируются);
- валюта, счётчик провайдера и сорт числа остаются только в нашем журнале;
- `task_key`, `role`, `gate` уходят как атрибуты, чтобы по ним можно было фильтровать, но
  единственный экран, где эти числа складываются, — наш.




---

## 12. UI: что видно

Новый экран **Agents + Sessions** (в существующем навигационном паттерне, i18n ru/en, чипы и
null-правила как везде):

1. **Строка на агента**: имя, класс, рантаймы, диспатчи за окно, его KPI-карточки с
   зелёный/жёлтый/красный, «KPI частичный: 3 из 4», «нет данных».
2. **Строка «владелец»** — отдельно и всегда с пометкой `estimate`: сессий, blended-токенов,
   ≈ рублей, топ-3 темы по `purpose`. Она не входит ни в один KPI агента и не складывается с
   деньгами задач.
3. **Список сессий** (включая интерактивные и субагентские): время, `origin`, репозиторий,
   заголовок, ходы, инструменты, токены, деньги с сортом (`measured` / `estimate` / `в остатке` /
   `неизвестно`), `liveness`. Клик открывает drill-down.
4. **Строка возможностей** под таблицей: «opencode: полный · kiro: без токенов, с кредитами ·
   claude: без цены · codex: без цены, с TTFT · hermes: только конверт». Это и есть честная
   замена «у нас все метрики».
5. **Drill-down по сессии** (в панели Tasks и в Agents): дерево `turn → tool`, TTFT, токены,
   ошибки инструментов, `interaction`, `join_kind`, `liveness`, ссылка на `evidence bundle`,
   блок `claimed` рядом с `measured`.
6. **Overview**, три элемента без смешивания с деньгами задач: строка «сейчас: N сессий, из них
   M интерактивных, ≈ X ₽» (из реалтайма); карточка «телеметрия» — покрытие (сколько сессий с
   полным трейсом, сколько только конверт), `tool_error_rate`, `turns` p90, `interaction` rate;
   предупреждение `stale-running: 231 диспатч показывает running, старейший 6,8 сут` — пока
   такие строки есть, «кто работает сейчас» помечено как недостоверное.
7. **Правила**: новые kind'ы (`tool-error-rate`, `turn-loop`, `self-gate`, `claim-mismatch`,
   `stale-running`, `rate-divergence`) входят в существующий реестр и в недельный review — так
   метрика получает порог и последствие, а не остаётся украшением (P8).
8. **Строка сверки** под таблицей сессий: `сверка: сессий 1 553/1 621 · токены 100 % ·
   ставка покрывает 1 %` — три числа из `ccusage-diff` (8.7). Пока `rateCoverage` низкая, цена
   сессии помечена «оценки нет», а не нулём; `oracle` в этой строке никогда не складывается с
   рублями.



---

## 13. Фазы

| Фаза | Что делаем | Выход (проверяемо) | Цена |
|---|---|---|---|
| **P0. Сессии и контракт** | `sessions` в схеме v2 из `overhead` + журнала (origin, repo, purpose, `models[]`), `model-aliases.json`, **разбивка ставки на вход/кэш/выход**, четыре сорта денег, `liveness` (`running` vs `stale-running`), `harness-agents.jsonl` + KPI из журнала, экран Agents и строка «сейчас работает», маркер `.harness/dispatch.json` в лаунчере | эта сессия видна как `interactive` в `harness-dashboard` с оценкой вместо `null`; 47 сессий каталога отдельной строкой, не в сумме задач; 234 «running» распадаются на живые и 231 `stale-running`; `rateCoverage` растёт с 1 % за счёт нормализации имён; по 892 историческим диспатчам видны `cost_per_dispatch`, `gate_first_pass`, `fix_round_share`, `minutes_to_first_gate` | 0 ₽ |
| **P1. Адаптеры opencode + kiro** | адаптер-контракт, два адаптера, `spans` (turn/tool/interaction) для всех сессий, а не только диспатчей, батч в `harness-sync`, шаг `ccusage-diff` | ≥ 95 % сессий opencode и kiro имеют `turn`-спаны; **`tokenAgreement` с `ccusage` = 100 %** (`token-drift` падает с exit 1); `tool_error_rate` воспроизводит 1,6 % из сырья; `sessions.turns/tool_calls` совпадают с `session_v2` | 0 ₽ |
| **P2. claude + codex + хук-спул** | **отложена** (решение владельца 20.11.2026): в диспатчах Орки их 2 против 890. Контракт адаптера и `envelope`-заглушка делаются в P1, сами адаптеры — когда рантайм появится в Орке | новый рантайм уже работает через `envelope` («нет в рантайме», без падения); добавление адаптера — один файл и одна строка в реестре, без правок схемы, сервера и UI | 0 ₽ |
| **P3. Судья** | рубрика, калибровка на 30 сессиях, бюджет-стоп | ≥ 80 % совпадения с ручной оценкой; трата ≤ 100 ₽/мес видна в Money | ≤ 100 ₽/мес |
| **P4. Экспорт (опционально)** | OTLP-адаптер одной стороной | спаны уходят во внешний бэкенд без изменения схемы | 0 ₽ |

**Что значит «легко сделать в будущем» — это требование к P1, а не отговорка:**

1. Реестр адаптеров — один список в одном файле (`sources/runtimes/__init__.py`), адаптер
   регистрируется декоратором; ядро про конкретные рантаймы не знает ничего.
2. `envelope`-адаптер реализован в P1 и покрыт тестом: сессия неизвестного рантайма даёт
   конверт, `capability: "envelope"`, ни одного исключения.
3. Схема `sessions`/`spans` и `capability` не меняются при добавлении рантайма: новые поля
   идут в `attrs_json`, а не в колонки.
4. `--selftest` принимает фикстуру транскрипта на каждый адаптер; для claude и codex в P1
   кладутся **фикстуры-образцы** (2–3 файла, обрезанные) и тест, который проверяет, что
   адаптер-заглушка возвращает `available: false` — так появление адаптера не потребует
   переделки тестового каркаса.
5. Матрица возможностей (раздел 4) — данные, а не код: колонка нового рантайма добавляется
   строкой в `harness-runtimes.jsonl` (рядом с `harness-agents.jsonl`), и UI рисует её сам.

Порядок обязателен: P1 без P0 даст трейсы, которые некуда приложить (нет контракта KPI и нет
сессий), а P3 требует данных P1. P2 в критический путь не входит: без неё работает и P0, и
P1, и P3 — сужаясь до opencode и kiro, которые сегодня и есть весь объём.

Отдельно: **P0 закрывает учёт владельца без единого адаптера** — все пять правок из раздела 3.5
считаются по `overhead`, журналу и `orca-orch.json`, которые уже читаются. Поэтому «сколько
стоил этот разговор» становится отвечаемым раньше, чем появится первая строка парсера
транскриптов.


---

## 14. Не-цели

* Не заменяем Орку и не переносим её состояние: журнал остаётся источником жизненного цикла.
* Не храним тексты промптов и ответов в спанах.
* Не пушим полное состояние в сокет и не строим двусторонний протокол команд: реалтайм —
  это уведомление + догрузка, транспорт описан в `docs/backend-architecture.md` (раздел 4,
  волны W4 и W7). Здесь телеметрия только **публикует** событие изменения.
* Не считаем деньги заново: рубли и кредиты приходят из существующего контура, телеметрия их
  только раскладывает по ролям и агентам.
* Не делаем из метрик автоматические решения о мерже: гейт остаётся гейтом, телеметрия даёт
  ему факты.

* Не подключаем сторонние SaaS-бэкенды по умолчанию.

---

## 15. Риски и как ловим

| Риск | Проявление | Защита |
|---|---|---|
| Неверный join перекосит сравнение агентов | диспатч приписан чужой сессии | `join_kind`/`join_confidence` в каждой строке; KPI считаются только по `session-id`/`hook`, пока `dir-window` < 20 % |
| Формат рантайма изменится молча | адаптер вернёт 0 спанов | `probe()` + проверка «сегодня диспатчей N, спанов 0» → предупреждение в `warnings`, `--selftest` |
| Транскрипты содержат секреты | утечка в bundle | маска перед записью, тесты на фикстурах, `secrets/` не читается |
| Метрики станут самоцелью | агенты оптимизируют `turns`, а не результат | KPI всегда пара «технический + результат»; ни одна техническая метрика не входит в правило без пары |
| Стоимость судьи поползёт | тихая трата | бюджет-стоп в 100 ₽/мес, расход виден в Money, превышение = выключение с сообщением |
| Сырьё удалят (retention рантайма) | спаны остались, bundle нет | спаны самодостаточны; bundle помечается `missing-source`, а не ошибкой |
| Дорогой разбор 3,9 ГБ на каждой итерации | медленный sync | watermark; полный разбор — только явный `backfill` |

---

## 16. Решения, принятые за тебя (отменяй любое)

1. **Свой журнал вместо Langfuse.** Основание: 16 МБ спанов, пять контейнеров, и Langfuse не
   знает про задачи/гейты/рубли/кредиты. Отменяемо: если нужен готовый trace-UI «сегодня»,
   его можно поставить рядом и кормить через OTLP (P4) — схема не меняется.
2. **Сырьё не копируем, храним локатор + 14 дней evidence bundle.** Основание: 3,9 ГБ уже на
   диске, вторая копия = второй источник правды. Твоя формулировка «агрегаты + 14 дней сырья»
   выполнена в смысле «14 дней разбираемых доказательств», а не «14 дней копий транскриптов».
3. **Судья только выборочно, ≤ 100 ₽/мес.** Основание: провалы гейтов + шесть условий
   аномалии + 10 % случайных дают статистику за копейки.
4. **Орка + вспомогательные агенты в контракте, ручные сессии — вне.** Основание: ручные
   сессии не имеют диспатча и попадут в overhead, а не в KPI агента (это существующий
   известный пробел, и он остаётся пробелом).
5. **`gen_ai.*` как имена, SQLite как хранилище, OTLP — позже.** Основание: стандарт ещё
   Development, но словарь нужен один.

## 17. Решения владельца (20.11.2026)

Четыре вопроса были открыты в первой редакции, пятый добавился при проверке инструментов; все
закрыты. Они уже вписаны в тело документа, здесь — сводка, чтобы спека ссылалась на одно
место.

| # | Вопрос | Решение | Где в документе |
|---|---|---|---|
| 1 | Лимиты KPI | **Согласованы как предложены**: `ttft_p90` 8 с, `turn_duration_p90` 60 с, `cache_read_share` ≥ 50 %, `tool_error_rate` 5 %, `cost_per_dispatch` по роли. Входят в `harness-agents.jsonl` как числа владельца | 5.1 |
| 2 | Блок `METRICS:` в отчёте воркера | **Обязательный.** Отсутствие = violation `claim_missing` → недельный review и счётчик агента. Агенты без отчёта объявляются в контракте через `"report": false` | 6.3 |
| 3 | Фаза P2 (claude + codex) | **Отложена**, но с жёстким требованием «добавляется легко»: реестр адаптеров, `envelope` в P1, схема не меняется, фикстуры-образцы и `available: false` тест кладутся сразу, матрица возможностей — данные | 13 |
| 4 | Порог «интересного» диспатча | **Добавлены оба условия**: `interventions_per_session > 0` (ждал человека) и `error_class = usage-limit` (упёрся в лимит провайдера). Итого шесть условий + 10 % случайных + кнопка в UI | 9 |
| 5 | Библиотеки для трассировки | **Готовое берём там, где оно есть**: модель спанов и имена — OTel, обнаружение сессий и токены по 20 CLI — `ccusage`, хранилище — SQLite, UI — наш дашборд. Своими остаются парсеры транскриптов в спаны и предметный слой Орки. Важная поправка по итогам сверки: `ccusage` **не знает валюты** и подписывает сумму рублей и долларов как USD, поэтому его `cost` — безразмерный вес, а валюта берётся только у провайдера | 8.5–8.8, 11 |
| 6 | Сколько же потрачено | **32 846 ₽ за 6,5 месяца**: RouterAI 3 655,91 ₽ (счётчик 4 000,01 ₽, −8,6 %), DeepSeek $324,41 ≈ 26 676 ₽, PlusVibe 2 514,90 ₽ по счёту. По проектам: cinderhold 21 155 ₽ (64 %), language-service 5 182 ₽, kanji-flow 2 526 ₽, harness-dashboard 1 242 ₽, остальные ~2 500 ₽ | 8.6–8.7 |



Осталось открытым ровно одно, и оно не блокирует спеку: **порог `dir-window` в 20 %** (раздел
6.2). Если после P1 окажется, что привязка по каталогу и окну даёт больше 20 % строк, это не
повод ослабить порог — это повод сделать маркер `.harness/dispatch.json` обязательным в
лаунчере, что и так стоит в P0.

Второе, что выяснилось при проверке инструментов, **закрыто измерением** (раздел 8.6): общий
итог путался не из-за оценок, а из-за `ccusage`, который складывает рубли RouterAI и доллары
DeepSeek в одну колонку `USD`. После разбора по валютам провайдеров суммы сходятся с их
счётчиками: **32 846 ₽ за 6,5 месяца**, из них RouterAI 3 655,91 ₽ против счётчика 4 000,01 ₽
(−8,6 %). Что осталось открытым и решается цифрами на P1, — **доля кэша в разбивке ставки**:
пока ставка одна на вход, кэш и выход, оценка ошибается на сессиях с 0 % кэша в 17 раз сильнее,
чем на сессиях с 99 %. Это правка 5 в разделе 3.5, и она входит в P0.




