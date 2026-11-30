# Design: coverage-label-producer

## Overview

Эта спека — самая маленькая из трёх, на которые разбита наработка `coverage-live-labels` приказом владельца 30.11.2026. Она отвечает на один вопрос: **чем заставить продюсера положить `harness.runtime` на точку данных метрики**, и что при этом честно можно и нельзя обещать про `harness.agent`.

Она не меняет каталог (`ops/otel/series-map.json`), не пишет файл замера, не правит пробу, панель и веб. Её результат — факт: новые точки данных `claude_code.*` несут метку `harness_runtime=opencode`, а также запись решения о поверхности, чтобы к вопросу не возвращались. Спеке B (`coverage-catalog-measured`) этот факт нужен как вход: её проба меряет живые метки, и без метки на точке каталог честно останется `runtimeLabel: null`.

## Решения

**D-1. Точку данных получает только опция плагина; ресурсные атрибуты до неё не доезжают.**
Факты 30.11.2026. (1) `target_info` несёт `harness_runtime`, `harness_agent`, `harness_dispatch_id`, `harness_task_key` — и несёт почти всем процессам, которым лаунчер выставил переменную: `count by (job,harness_runtime) (target_info)` → `job="opencode"` 192 строки с `harness_runtime` и одна без, `job="orca-orch"` 204 `opencode` / 4 `kiro`, `job="hermes-gateway"` 2 `hermes`, `job="otelcol"` 1 без метки. Одинокая строка `opencode` без метки — сессия, запущенная без dispatch-окружения (TUI), то есть ровно тот трафик, который обязана закрыть опция. (2) `GET /api/v1/labels?match[]=claude_code_cost_usage_USD_total` → `__name__,agent,currency,job,model,project_id,session_id`: ни одной метки с префиксом `harness_` — даже у тех серий, чей ресурс её несёт.
Вывод (inference из двух фактов, совпадает с документацией плагина): Prometheus оставляет из ресурса только `job`/`instance`, остальное складывает в `target_info`, поэтому ресурсный путь для **точек данных** бесполезен независимо от того, доходит ли переменная до процесса — а доходит она не всегда. README 2.1.0, раздел Configuration: «`OPENCODE_RESOURCE_ATTRIBUTES` and `OPENCODE_SPAN_ATTRIBUTES` are independent: use `OPENCODE_RESOURCE_ATTRIBUTES` for producer metadata on the OTel Resource… use `OPENCODE_SPAN_ATTRIBUTES` for attributes that need to appear on each span, log event, and **metric data point**».
Следствие: **один источник** — `plugins[0].options.spanAttributes` в глобальном `~/.config/opencode/opencode.jsonc`.

**D-2. Контракт опции — строка, а не объект.**
Факт: README 2.1.0, таблица «Options» — `` | `spanAttributes` | `OPENCODE_SPAN_ATTRIBUTES` | ``; переменная описана как «Comma-separated `key=value` pairs», и опция принимает ту же строку. Значит значение — `"harness.runtime=opencode"`, а не `{"harness.runtime": "opencode"}`.
Почему это отдельное решение: `config-check.js` проверяет, что файл разбирается, а не типы значений. Объект вместо строки прошёл бы проверку и молча оставил телеметрию без атрибута — то есть дал бы ровно тот симптом, который R1.7 обязан отличить от «продюсер не умеет».

**D-3. `harness.agent` на точку данных не выносится: носитель уже есть и он точнее.**
Факты 30.11.2026. (1) `count by (agent) (claude_code_cost_usage_USD_total)` → 9 ролей: `build 40`, `reviewer 26`, `spec-check 24`, `architect 22`, `conductor 14`, `explore 6`, `spec-converge 4`, `backend 2`, `plan 1`. Роль уже на точке, и она у каждой точки своя, включая субагентские. (2) Значение опции — статичная строка (D-2), то есть одно на процесс. (3) `count by (harness_agent) (traces_span_metrics_calls_total)` → `backend 79 / reviewer 57 / ui-polisher 33 / reviewer-deep 25 / build 10 / cinder-visual 1 / без метки 44` — на **спанах** агент есть, и приходит он от лаунчера, а не от опции.
Вывод: постоянное значение процесса неверно для субагентских обращений внутри той же сессии, а метка `agent` уже даёт то, что хотел бы дать `harness.agent`, и с большей точностью. Поэтому `harness.agent` остаётся на спанах и в `target_info` (Non-Goal 1), а для точки данных агентский разрез — это `agent`.
Оговорка, которую обязан знать C: `agent` есть не у всех полей. Факты 30.11.2026: `claude_code_cost_usage_USD_total` → `__name__,agent,currency,job,model,project_id,session_id` и `claude_code_token_usage_tokens_total` → `__name__,agent,currency,job,model,project_id,session_id,type` метку несут, а `claude_code_session_count_total` → `__name__,currency,is_subagent,job,project_id,session_id` и `claude_code_tool_duration_milliseconds_count` → `__name__,currency,job,project_id,session_id,success,tool_name` — нет. Универсальным носителем роли `agent` не является; в спеке C это отдельное решение, и здесь оно не принимается.

**D-4. Лаунчеры — не поверхность для точки данных, и это записано, чтобы к ним не вернулись.**
Механизм, который выглядит рабочим: добавить `OPENCODE_SPAN_ATTRIBUTES=harness.runtime=opencode,harness.agent=<роль>` в dispatch-окружение. Разобрано и отвергнуто, три независимые причины:
1. **Опция старше переменной.** README 2.1.0: «an option wins over the matching environment variable» (два места, раздел про переменные и раздел про опции). С заданной опцией лаунчерная переменная молча игнорируется — то есть добавление переменной станет мёртвым кодом, который выглядит как работа.
2. **До процесса не доходит.** У `orca terminal create` (проверено `--help` 30.11.2026) есть `--command` и `--shell`, но нет `--env`; терминал спавнит приложение Orca, а обёртка `--command "…opencode"` лишает вкладку статуса агента, то есть покупает переменную ценой наблюдаемости. Значит без опции метку получили бы только диспатч-воркеры, а большая часть трафика осталась бы в группе «без метки» — на 30.11.2026 это `42` серии из `111` у `job="opencode"` (`69` с меткой + `42` без).
3. **Та же статика.** Одно значение на процесс, при том что роль меняется по точкам (D-3).
Что ломается, если сделать наоборот: два источника начинают спорить молча (опция перебивает переменную без предупреждения), а интерактивные сессии остаются без метки — «панель показывает неполную картину» возвращается в новом виде.

**D-5. Запись глобального конфига: копия, атомарная замена, `config-check.js`, сохранение формата.**
Факт: глобальный `opencode.jsonc` — 75 378 байт, UTF-8 **без BOM**, CRLF (579). Успешная правка — это **одна вставленная строка** в объекте `plugins[0].options`, без правки запятых у соседей: новый ключ ставится после последней строки с запятой (`"captureModelContext": false,`; на 30.11.2026 эта строка встречается в файле ровно один раз), поэтому построчное сравнение даёт одну добавленную строку и ни одной изменённой. Всё остальное (`model`, `agents`, MCP-серверы) остаётся байт в байт.
Риск, ради которого нужны все три шага: OpenCode игнорирует файл целиком, если строка содержит литеральный перевод строки, — и молча, без ошибки; вместе с файлом исчезают все агенты, MCP-серверы и пины моделей. Поэтому: копия с меткой времени → временный файл в том же каталоге (тем же форматом: `UTF8Encoding($false)`, CRLF) → `Move-Item -Force` → `config-check.js` код 0. Ненулевой код — восстановление копии, а не вторая попытка правки. Атомарная замена нужна потому, что падение посреди записи оставляет тот же неразбираемый файл, что и литеральный перевод строки.

**D-6. Значение постоянно по построению.**
`opencode` — имя продюсера, а не харнесса, не роли и не проекта. Оно верно для любой сессии этой машины и не зависит от того, кто её запустил, поэтому одна постоянная опция не требует ни шаблонов, ни подстановок. Если у владельца появится вторая установка плагина с другим `metricPrefix`, опция должна совпадать у обеих: расходящиеся настройки двух экземпляров в одном процессе ломают телеметрию целиком (README, раздел Configuration).

**D-7. Спановая сторона измеряется отдельно, а не считается следствием.**
Факты 30.11.2026: `count by (job,harness_runtime) (traces_span_metrics_calls_total)` → `job="opencode"` → `opencode 69 / без метки 42`; `job="orca-orch"` → `opencode 133 / kiro 3`; `job="hermes-gateway"` → `hermes 2`. То есть dispatch-спаны уже размечены (их атрибуты ставит сам харнесс), а спаны продюсера из сессий без dispatch-окружения — нет.
Опция прикрепляет атрибут к каждому спану, а коннектор `spanmetrics` уже объявляет `harness.runtime` измерением (`ops/otel/otelcol.yaml:94-103`, `dimensions: harness.runtime`, `harness.agent`, …), поэтому правки конвейера не требуется. Но «так будет» — это вывод, а не результат: критерий — пара снимков `rate(...{harness_runtime=""}[15m])` и `rate(...{harness_runtime="opencode"}[15m])` с разницей около 10 минут после правки, где неметлёная скорость не растёт. Историческая масса не переписывается, поэтому её скорость убывает, а не обнуляется.

**D-8. Границы: что эта спека не делает и что наследуют B и C.**
Правятся ровно два объекта: глобальный `C:\Users\alex4\.config\opencode\opencode.jsonc` (вне git, задача 1) и `docs/otel-stack.md` (задача 2). Не правятся: `ops/otel/series-map.json`, `ops/otel/runtimes.observed.json`, `scripts/otel-series-probe.py`, `tests/test_series_probe.py` (B); `web/**`, `queries.ts`, `coverageQueries`, `OtelCoverage.vue`, `ObservabilityPage.test.ts` (C); `ops/otel/otelcol.yaml`, `scripts/otel-accept.py`, проектный `opencode.json`; и лаунчеры `C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1`, `…\agent-session.ps1`, `…\orca-role.ps1` — они на машине, **вне** этого репозитория (`scripts/` ветки содержит только `harness-telemetry-check.ps1`), поэтому «не править `scripts/orca-orch.ps1`» означало бы искать несуществующий файл.
Наследство для B: метка появляется только на точках, выпущенных после правки, поэтому каталог обязан мерить, а не объявлять рукой. Наследство для C: наличие `harness_runtime` у поля не литерал — оно зависит от того, выпустила ли сессия точку после правки.

## Architecture

### Путь атрибута

```
opencode session
  └─ плагин @devtheops/opencode-plugin-otel
       options: metricPrefix="claude_code.", spanAttributes="harness.runtime=opencode"
       ├─ span             attributes: + harness.runtime
       ├─ log event        attributes: + harness.runtime
       └─ metric datapoint attributes: + harness.runtime      ← цель этой спеки
                    │
                    ▼ OTLP http/protobuf → otelcol :4318 (endpoint из options)
              receivers: otlp → processors: memory_limiter, transform/currency,
              transform/dropsession, batch        (ни один не трогает harness.*)
                    │
                    ▼ otlphttp → prometheus /api/v1/otlp
       Prometheus: метка harness_runtime на серии (точка → подчёркивание)
                    │
                    ▼ /api/v1/query
       count by (harness_runtime) (claude_code_cost_usage_USD_total)
```

### Поверхности: что доносит атрибут до чего

| Поверхность | Спан | Точка данных метрики | Меняется от диспатча к диспатчу | Чем держится |
|---|---|---|---|---|
| `OTEL_RESOURCE_ATTRIBUTES` / `OPENCODE_RESOURCE_ATTRIBUTES` (лаунчер, ресурс) | да | **нет** — уходит в `target_info` | да (`harness_agent`, `harness_dispatch_id`) | `target_info{job="opencode"}` несёт `harness_*`; `claude_code_*` — нет |
| `spanAttributes` в `plugins[0].options` (глобальный конфиг) | да | **да** | нет: одно значение на процесс | README 2.1.0, строки 153 и 240-243; критерий — R1.4 |
| `OPENCODE_SPAN_ATTRIBUTES` (лаунчер, спан-атрибуты) | да | да | да, но до процесса у терминалов Orca не доходит и молча проигрывается опцией | README 125 и 163; `orca terminal create` без `--env` |
| метка `agent`, которую продюсер уже шлёт | — | **да, уже сегодня** | да, на каждую точку | `count by (agent) (claude_code_cost_usage_USD_total)` → 9 ролей |

Отсюда ответ на вопрос о поверхности, в одном месте: **`harness.runtime` может нести только опция плагина** (единственная поверхность, которая доходит до точки данных и не зависит от диспатча); **`harness.agent` опция нести не может** (статична на процесс, роль у точки своя), и это не потеря, потому что агент уже на точке — меткой `agent`, а на спанах и в `target_info` — как `harness.agent`. Спека обещает ровно это: `harness_runtime=opencode` на новых точках данных и на новых спанах/логах, и ничего про `harness.agent` на точке.

## Замеры 30.11.2026 (основание решений)

Все запросы — `GET http://127.0.0.1:9090/api/v1/…`, сняты перед написанием спеки и перепроверены при её приёмке (30.11.2026, 10:56 и 11:13). Числа — снимок, и серии дрейфуют уже в пределах часа: спановый счёт был `201` в 10:56 и `202` в 11:13 при том, что разбиение по метке не изменилось. Поэтому критерий спеки — **разбиение и наличие метки**, а не сумма; приёмка перемеряет и цитирует свой замер.

| # | Команда | Ответ | Что доказывает |
|---|---|---|---|
| 1 | `labels?match[]=claude_code_cost_usage_USD_total` | `__name__,agent,currency,job,model,project_id,session_id` | на точке данных нет `harness_runtime` (D-1) |
| 2 | `labels?match[]=claude_code_session_count_total` | `__name__,currency,is_subagent,job,project_id,session_id` | `agent` есть не у всех полей — не универсальный носитель (D-3) |
| 2b | `labels?match[]=claude_code_token_usage_tokens_total` / `claude_code_tool_duration_milliseconds_count` | первая несёт `agent`, вторая — `__name__,currency,job,project_id,session_id,success,tool_name` | то же: носитель роли не универсален (D-3) |
| 3 | `count by (harness_runtime) (claude_code_cost_usage_USD_total)` | `{} 139` | ни одной серии с меткой; это базовая линия R1.4 |
| 4 | `count by (harness_runtime) (traces_span_metrics_calls_total)` | `opencode 202 / hermes 2 / kiro 3 / {} 42` — и `202 = 69 (job="opencode") + 133 (job="orca-orch")` | спановые серии метку несут; слагаемые видны в строке 5 |
| 5 | `count by (job,harness_runtime) (traces_span_metrics_calls_total)` | `opencode` → `opencode 69 / {} 42`; `orca-orch` → `opencode 133 / kiro 3`; `hermes-gateway` → `hermes 2` | dispatch-спаны размечены, спаны продюсера из сессий без окружения — нет (D-7) |
| 6 | `query=target_info` | `job="opencode"` → 192 строки с `harness_runtime` и одна без; `job="orca-orch"` → 204 `opencode` / 4 `kiro`; `job="hermes-gateway"` → 2 `hermes`; строки несут `harness_runtime`, `harness_agent`, `harness_dispatch_id`, `harness_task_key` | ресурсные атрибуты доезжают до коллектора и остаются в `target_info` — но только там (D-1) |
| 7 | `count by (agent) (claude_code_cost_usage_USD_total)` | `build 40 / reviewer 26 / spec-check 24 / architect 22 / conductor 14 / explore 6 / spec-converge 4 / backend 2 / plan 1` | роль уже на точке и своя у каждой (D-3) |
| 8 | `count by (harness_agent) (traces_span_metrics_calls_total)` | `backend 79 / reviewer 57 / ui-polisher 33 / reviewer-deep 25 / build 10 / cinder-visual 1 / {} 44` | на спанах агент есть, и он от лаунчера (D-3) |
| 9 | README плагина 2.1.0 в кеше установленной версии (`…\.cache\opencode\npm\@devtheops\opencode-plugin-otel@latest\…\README.md`) | строки 125, 153, 163, 202, 240-243 | контракт опции и приоритет над переменной (D-1, D-2, D-4) |
| 10 | `ops/otel/otelcol.yaml` | `:94-103` — коннектор `spanmetrics`, `dimensions` содержит `harness.runtime` и `harness.agent` | правки конвейера не нужны (D-7) |
| 11 | глобальный `opencode.jsonc` | `plugins[0].options`: `enabled`, `endpoint=http://127.0.0.1:4318`, `protocol=http/protobuf`, `metricsInterval=30000`, `logsInterval=5000`, `capturePromptInLogs=false`, `captureModelContext=false`, `metricPrefix=claude_code.` | `spanAttributes` не задан — это и есть дельта задачи 1 |
| 12 | файл конфига | 75 378 байт, первый байт `{` (BOM нет), 579 CRLF | формат, который обязан сохранить шаг записи (D-5) |
| 13 | глобальный `orca-orch.ps1:2243-2248` и `docs/otel-stack.md:804` | `run --standalone --agent …`: без флага CLI подключается к фоновому сервису, который прочитал окружение при **своём** старте (замерено 2026-11-23) | замер после правки обязан идти `--standalone`, иначе «продюсер не умеет» — ложный вывод (R1.4) |
| 14 | `orca terminal create --help` | `--command`, `--shell`, `--title`, `--worktree`…; `--env` нет | интерактивный терминал окружение диспатча не наследует (D-4) |
| 15 | `scripts/` репозитория | `harness-telemetry-check.ps1` и python-скрипты; `agent-session.ps1`, `orca-role.ps1`, `orca-orch.ps1` отсутствуют | пути лаунчеров абсолютные, они живут вне git (R3.3) |

## Error handling

| Ситуация | Поведение |
|---|---|
| `config-check.js` вернул не 0 после правки | восстановить копию, задача не выполнена, в отчёт — вывод проверки дословно |
| метки нет после правки | различать четыре причины по порядку стоимости: сессия стартовала **до** правки; сессия стартовала без `--standalone` и подключилась к фоновому сервису, прочитавшему конфиг при своём старте; продюсер не умеет (A/B из R1.7); запрос вообще не отвечает (Prometheus/коллектор) |
| сессия слишком короткая, точек ещё нет | `metricsInterval` = 30000 мс: выждать два интервала и переспросить, а не объявлять отсутствие метки |
| конкретная метрика молчит (`claude_code_retry_count_total`) | не дефект: счётчик `absent-until-event`, критерий действует при появлении первой точки |
| Prometheus недоступен | ошибка соединения в отчёте, а не вердикт о продюсере |
| файл конфига после записи не разбирается | восстановление копии; BOM/CRLF проверяются по самому результату сразу после записи (R1.2), потому что починка «на глаз» даёт тот же неразбираемый файл |
| A/B-подмена конфига прервана | конфиг восстанавливается из `opencode.jsonc.label-applied-<ts>`, затем `config-check.js` = 0 и `Compare-Object` с сохранённой копией пуст; отчёт называет окно подмены |
| заданы и опция, и переменная окружения | опция старше, переменная молча игнорируется — это ожидаемое поведение, а не два источника (D-4) |
| спановые серии получили метку, а точки данных нет (или наоборот) | отдельный вывод отчёта: «опция доехала не до всех сигналов», а не «частично готово» |

## Testing strategy

Обе задачи идут `_Tests: no`, и вот чем это не «без проверки».

- **Причина, а не удобство.** Изменяемый артефакт задачи 1 лежит вне git: глобальный конфиг принадлежит машине, а не репозиторию. Доказательство — живой ответ Prometheus, процитированный в отчёте: до (`{} 139`, метки нет) и после (`harness_runtime="opencode"` с ненулевым числом), плюс имя `ses_…`, породившей точки.
- **Детерминированное свидетельство живёт ниже по потоку.** Спека B мерит живые метки пробой и пишет `runtimeLabel` только тогда, когда метка есть в живом наборе. Значит «метки нет» не останется незамеченным: B без этой спеки получает `runtimeLabel: null` и красный тест каталога. A не «непроверенная», она проверяемая снаружи.
- **Почему не тест в репозитории.** Тест, читающий `%USERPROFILE%\.config\opencode\opencode.jsonc`, зеленел бы на машине автора и ничего не значил бы на любой другой, а репозиторий привязался бы к конфигу продюсера. Это дефект, а не страховка.
- **Команды приёмки задачи 1.** `node …\config-check.js` код 0 (дважды: сразу после записи и после возможной A/B-подмены); `curl.exe -sG --data-urlencode "query=…" http://127.0.0.1:9090/api/v1/query` для `count by (harness_runtime)` по четырём метрикам (R1.4, R1.5) и для `count by (harness_runtime, session_id)` (R1.6); пара `rate(…)` по спанам с разницей 10 минут (R2.2); `labels`/`target_info`/`count by (agent)` до и после (R3.1); `git status --porcelain` пуст (R3.3). Оба замера выполняются сессией `opencode run --standalone`, начатой после правки (R1.4).
- **Почему `--standalone` — часть приёмки, а не удобство.** Харнесс уже замерил (2026-11-23), что CLI без флага подключается к фоновому сервису, который прочитал окружение при своём старте, и тогда «сессия после правки» не читает ничего (`docs/otel-stack.md:804`, глобальный `orca-orch.ps1:2243-2248`). Без флага воркер получил бы «метки нет» при исправном конфиге и записал бы ложный вывод — то есть проверка ставила бы диагноз не тому.
- **Команда приёмки задачи 2.** `git diff --stat` — ровно один файл; `rg -n "^## Имена, которые плагин реально шлёт|^## Корреляция" docs/otel-stack.md` — по одному попаданию на заголовок.

## Риски

1. **README может быть неточен.** Если `spanAttributes` не доедет до точек данных, R1.7 различает причины, и решение переезжает на уровень конвейера — это другой тир, и спека останавливается с числами, а не переписывает критерий.
2. **Кардинальность.** Метка постоянна (одно значение), новых классов кардинальности нет: высококардинартный ключ `session_id` был и остаётся. Новые серии появляются там же, где появлялись.
3. **Логи.** Атрибут попадает и на события логов; `capturePromptInLogs` остаётся `false`, содержимое не меняется.
4. **Вторая установка плагина.** Если появится экземпляр с другим `metricPrefix`, опция у него должна совпадать (D-6); расхождение ломает телеметрию целиком.
5. **Общий файл документации.** `docs/otel-stack.md` правят ещё `harness-in-vm` (задачи 7 и 12) и, возможно, B и C; порядок объявлен в Notes `tasks.md`, а не выводится из имён файлов.
