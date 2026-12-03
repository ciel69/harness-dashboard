# Design Document

Mode: stabilize · Tier: T3 · Транспорт: WebSocket (`GET /api/live`), потоки, только стандартная библиотека.

## Статус: второе издание реализовано

Этот документ — **первое издание**, написанное до кода; его текст описывает замысел, а не только
сегодняшнее состояние, и остаётся как есть везде, где он с реализацией совпал. Второе издание
**реализовано** (задачи 1–20 спеки слиты, задача 19 — SSE-канал — в работе на момент этой правки).
Изменения относительно первого издания, записанные здесь:

- **Реестр и сборка.** Таблицы «Реестр блоков», «Чтения: метка → отпечаток» и `DERIVED` действуют
  буквально и подтверждены паритетными тестами (`tests/test_blocks_*.py`); «ровно 14 блоков»
  закрепляет `tests/test_blocks_complete.py`. Аудит нечитаемых ключей (раздел «Не несёт ни один блок»)
  нашёл **ни одного читателя** в `web/src` для каждого из семи кандидатов — они удалены из живого
  пути задачей 18, как и планировалось; правок в таблице не потребовалось.
- **Протокол.** v2 реализован по разделу «Протокол (v2)»: `hello`/`block`/`error`/`ping`/`job`,
  идемпотентная подписка, `have`, 426 без апгрейда и на `HEAD`, лимиты 16/32/64 МиБ/4 МиБ/64 КиБ.
- **`--dump-state`.** Реализован как в «Удаление в конце»: слияние `data` всех блоков плюс
  `generatedAt`, `summary.generatedAt` и `warnings`, с `--blocks` и `--now`. `/api/state` и его
  `payload.py`/`service.py`/`sections.py` удалены (`harness/app/blocks/dump.py`).
- **Клиент.** `live-client.ts`, `applyBlock`/`applyBoot`, штампы `generatedAt` после слияния, boot до
  mount и баннер stale — по разделу «Клиент». Все страницы объявляют `route.blocks`; пул-путь
  `loadAll`/`refreshSections`/`state-client.ts` и `features/realtime` удалены задачей 20.
- **SSE ещё жив.** Раздел «Удаление в конце → Задача 19» ещё не выполнен: `handlers/events.py`,
  `realtime/{sse,watcher,bus}.py` и `legacy_job_sink` в `Hub`/`BlockRuntime`/`cli.py` на момент этой
  правки на месте; `job`-кадры уже идут по `/api/live` через `Hub.publish_job`. Задача 19 их снимет.

Следствие этого документа — README: он описывает уже реализованное состояние (см. `README.md`,
разделы *Run*, *The live channel - `/api/live`*, *Layout*), а не первое издание.

## Overview

Серверный `GET /api/state` заменяется реестром независимых блоков. Каждый блок собирается в фоне по изменению
отпечатка своего источника и рассылается по одному WebSocket на вкладку. Первая страница рисуется из JSON, вшитого
в `index.html`. REST остаётся для статики, `/health`, действий (`POST /api/eval-run`), `/api/otel/*` и `--selftest`.

Ключевые решения (и почему):

1. **Блок, а не секция.** Старый реестр `views/sections.py` описывал ключи документа и их «стоимость», но сборка шла целиком. Новый реестр описывает *источник*: что блок читает (`needs`), по чему видно изменение (отпечатки чтений + корзина часов), как собирается (`collector`). Читать дважды один файл блоки не должны — чтения общие (`Reads`).
2. **Потоки, не asyncio.** Сервер — `ThreadingHTTPServer`, `ws.py` — блокирующие сокеты, источники — блокирующий SQLite/файлы. Переписывать handshake и кадры ради asyncio нарушило бы «переиспользовать `ws.py`». Поток на соединение (писатель — поток обработчика, читатель — отдельный), один поток планировщика, пул сборщиков.
3. **Ревизия — хеш маскированного содержимого, всегда.** Как `revision_of` сегодня: одинаковые данные дают одну ревизию, в том числе после перезапуска; клиент с `have` не получает лишнего. Счётчик не годится: после перезапуска он совпал бы с чужим содержимым. Правило одно для всех блоков: **кадр уходит, только если изменилась ревизия маскированных данных**.
4. **Нет механизма «тик».** Единственная связь со временем — `clock` дескриптора (`day`/`minute`): смена корзины часов запускает пересборку блока, но пересборка без изменения ревизии кадра не даёт. Поля, которые маска исключает из ревизии (`claim.minutesSinceStart`), доезжают с ближайшим кадром блока — как доезжали с `invalidate` раньше.
5. **У соединения нет очереди кадров.** У сессии — словарь «последнее значение на блок». Медленный клиент получает актуальное и не копит backlog; память ограничена числом подписок.
6. **Данные кадра — фрагмент старого документа.** `data` блока имеет ту же форму путей, что `/api/state` (`{"summary": {"counts": …}}`), поэтому клиент вливает его существующим `mergeSections`, а страницы и виджеты, читающие `store.data.summary.*`, не меняются. Путь данных принадлежит ровно одному блоку, вложенные пути тоже не пересекаются. Исключение — штампы `generatedAt`: слияние пропускает их на любом уровне, поэтому их присваивает хранилище после слияния (см. «Разовые решения о владельцах путей»).
7. **Boot-блок из памяти, не с диска.** `index.html` остаётся статическим файлом; сервер подставляет JSON из `BlockStore` в момент ответа. Файл не пишется (дашборд read-only), а ответ не ждёт сборки.
8. **`/api/otel/*` не трогаем.** Observability, Agents и Session читают метрики через существующие маршруты; страницы лишь объявляют `route.blocks = []`. Серверный PromQL — последующая спека.

## Architecture

### Файлы, которые трогает спека (по слоям)

Новый код блоков — слой `app` (он вправе импортировать `sources`, `views`, `domain`; `tests/test_layering.py` остаётся зелёным). Каждый модуль ≤ 400 строк и ≤ 3 классов.

```
harness/app/blocks/
  __init__.py
  descriptor.py        BlockDescriptor, BlockResult, BlockContext
  registry.py          COLLECTOR_MODULES, BLOCKS (объединение), get(), ids(), warm_ids(), inline_ids(); проверки импорта
  reads.py             Reads, ReadResult (чтения по меткам, отпечатки, корзины часов)
  guarded.py           GuardedReads, UndeclaredRead
  derived.py           DERIVED (имя -> needs, builder): rows, overhead_block, frame, spend, credits (функции)
  revision.py          revision_of (перенесён из app/service.py), canonical_bytes()
  store.py             BlockStore, BlockEntry (ограничение 64 МиБ, вытеснение)
  scheduler.py         Scheduler (опрос отпечатков, корзины часов, пулы, дедлайны, повтор)
  hub.py               Hub, Session (подписки, последнее-значение-на-блок, job-кадры всем соединениям)
  runtime.py           BlockRuntime (registry+reads+store+scheduler+hub для ServerContext)
  dump.py              dump_blocks() для --dump-state (задача 18)
  collectors/
    __init__.py
    meta.py            meta.shell
    overview.py        overview.{kpi,violations,money,specs,trend,activity}
    projects.py        projects.list
    tasks.py           tasks.rows
    money.py           money.by-project
    rules.py           rules.list
    review.py          review.list
    evals.py           evals.runs, evals.setup
harness/app/inline.py                    boot-блок: boot_for(ctx), inject(html, boot), MARKER
harness/app/realtime/live_protocol.py    кадры сервера (hello, block, error, ping), разбор клиентских сообщений, лимиты
harness/app/realtime/ws.py               расширение: запись через socket.dup(), Connection.ping(); файл уже 400 строк — расширение нейтрально по длине
harness/app/handlers/live.py             GET /api/live: апгрейд, читатель, писатель, 426 без апгрейда и на HEAD
harness/app/handlers/static.py           «/» и «/index.html» через inline.inject
harness/app/server.py                    маршрут /api/live; ServerContext.blocks; ROUTES
harness/app/cli.py                       server_context() собирает BlockRuntime; start/stop планировщика; --dump-state/--blocks (задача 18)
harness/app/jobs.py                      НЕ меняется (EvalJobs.attach получает hub.publish_job)
index.html                               <script id="harness-boot" type="application/json">null</script>
tests/test_blocks_complete.py            «ровно 14 блоков», вводится задачей 18
```

Удаляются (задачи 18–19): `harness/app/handlers/state.py`, `harness/app/payload.py`, `harness/views/sections.py`, `harness/app/service.py`, `harness/app/container.py` (если читателей нет), `SnapshotBuilder.build` из `harness/views/state.py` (датакласс `Snapshot` и экспорты констант остаются), `harness/app/handlers/events.py`, `harness/app/realtime/sse.py`, `harness/app/realtime/watcher.py` и `bus.py` (если читателей нет после переноса `job`). `harness/app/handlers/otel.py` и `/api/otel/*` не затрагиваются.

### Бюджет классов (`tests/test_module_budget.py`: ≤ 400 строк и ≤ 3 класса верхнего уровня)

| модуль | классы | число |
|---|---|---|
| `descriptor.py` | `BlockDescriptor`, `BlockResult`, `BlockContext` | 3 |
| `reads.py` | `Reads`, `ReadResult` | 2 |
| `guarded.py` | `GuardedReads`, `UndeclaredRead` | 2 |
| `store.py` | `BlockStore`, `BlockEntry` | 2 |
| `hub.py` | `Hub`, `Session` | 2 |
| `scheduler.py` | `Scheduler` | 1 |
| `runtime.py` | `BlockRuntime` | 1 |
| `handlers/live.py` | `LiveReader` | 1 |
| `ws.py` | существующие `_Timeout`, `_Deadline`, `Connection` — новых классов нет | 3 |

Остальные новые модули — функции без классов. Лишний класс в модуле — повод разнести файл, не запись в `ALLOWED`.

Клиент (`web/src`):

```
shared/api/contracts.ts           + LiveFrame, BlockFrame, BlockError, Boot
shared/api/live-client.ts         createLiveClient(), subscribeJobs() (перенос из events.ts)
shared/api/index.ts               экспорт
entities/app-state/model/store.ts + applyBlock(), applyBoot(), blockState, has(), warnings, bootAge; штампы generatedAt после merge (merge.ts не меняется)
entities/app-state/model/block-state.ts   чистые функции состояния блока (возраст, stale, объединение warnings)
features/live/                    useLiveBlocks(ids) — подписка по маршруту; features/realtime остаётся до задачи 20
app/App.vue                       подписка по route.blocks, баннер boot-stale, legacy loadAll() только для маршрутов без blocks
app/main.ts                       readBoot() → store.applyBoot() до mount
app/boot.ts                       readBoot(document): Boot | null (null на невалидный JSON)
app/router.ts                     PageRoute.blocks?: string[]
pages/<name>/index.ts             route.blocks по таблице «Миграция страниц»
```

### Реестр блоков (единственная таблица, из неё строится `registry.py`)

14 блоков. `carries` — пути документа, которые блок кладёт в `data`; пути не пересекаются и не вложены ни между блоками, ни внутри блока. Полнота списков `overview.*` выведена из чтения `OverviewPage.vue` и `widgets/overview-charts/*`; для остальных страниц строки уточняются задачей страницы (расхождение записывается в её строку `tasks.md`). `needs` — метки чтений в пределах замыкания (зависимости метки входят: `journal` ⊇ `ledger`, `orcaKeys`).

| id | carries | needs (метки чтений) | clock | slow | inline | подписчики |
|---|---|---|---|---|---|---|
| `meta.shell` | `allowRun`, `sources` (целиком), `summary.build` | paths, build-root, journal, account | none | нет | да | оболочка (всегда) |
| `overview.kpi` | `summary.window`, `summary.counts`, `summary.workP90`, `summary.fixShare`, `summary.limits` | ledger, journal, rules | day | нет | да | overview, review |
| `overview.violations` | `summary.violations` | ledger, journal, rules | day | нет | да | overview, rules |
| `overview.money` | `summary.money`, `summary.credits`, `summary.cost`, `summary.overhead` | ledger, journal, rules, overhead, dispatches, pricing, account | day | нет | да | overview, money |
| `overview.specs` | `summary.specsOnDisk` | repos, specs, journal, ledger | day | нет | да | overview, projects |
| `overview.trend` | `summary.days`, `summary.weeks`, `summary.spend` | ledger, journal, rules, overhead, dispatches, pricing, account | day | нет | да | overview, money |
| `overview.activity` | `summary.activity` | ledger, journal, rules, overhead, dispatches, pricing, account | day | нет | да (пока влезает в 512 КиБ) | overview |
| `projects.list` | `summary.specs`, `summary.projects` | ledger, journal, overhead, dispatches, pricing | day | нет | нет | projects, money |
| `tasks.rows` | `ledger` | ledger, journal, overhead, pricing | minute | нет | нет | tasks, money, projects |
| `specs.in-flight` | `summary.specsInFlight` | journal, roleCalls, repos, specs | minute | нет | нет | tasks |
| `money.by-project` | `summary.spendByProject` | sessions, pricing, account, ccusage, ledger, journal, rules, overhead, dispatches | day | **да** | нет | money |
| `rules.list` | `rules` | rules | none | нет | нет | rules, review |
| `review.list` | `reviews` | reviews | none | нет | нет | rules, review |
| `evals.runs` | `evals`, `summary.evals` | evals | none | нет | нет | evals, review |
| `evals.setup` | `evalTasks`, `orcaSpaces` | repos, eval-tasks | none | нет | нет | evals |
| `sessions.summary` | `summary.sessions` | sessionFacts, journalSessions | minute | нет | нет | tasks, projects |
| `agents.summary` | `summary.agents` | profiles, journal, sessionFacts, journalSessions | minute | нет | нет | agents |
| `agents.presence` | `summary.presence` | journalSessions, journal, presence | minute | нет | нет | agents |
| `stall.summary` | `summary.stall` | journal | minute | нет | нет | overview |
| `kiro.summary` | `summary.kiro` | journalSessions, journal, ledger, overhead, pricing | minute | нет | нет | agents |
| `budget.summary` | `summary.specBudget` | ledger, specRuns | minute | нет | нет | projects |

> Строка `budget.summary` добавлена спекой `spec-budget` (задача 2): полная цена спеки — задачи (`ledger`), параллельная оценка кредитов тех же строк и стоимость кондуктора из маркера прогона (`specRuns`, файл `harness-spec-runs.jsonl`, который пишет `spec-run`); три части разбивают непересекающиеся множества сессий, поэтому складываются, а не дублируются. Идентификатор блока — `budget.summary` (грамматика реестра допускает только `[a-z]+` в области), путь документа — `summary.specBudget`. `clock="minute"` — окно прогона и открытый маркер двигаются с часами.

> Строка `sessions.summary` добавлена спекой `metrics-sections` (задача 1) и `metrics-caller` (задачи 1-2): секция `summary.sessions` осталась без владельца после удаления снимка, и её публикует отдельный блок с двумя чтениями `sessionFacts`/`journalSessions`.

> Строка `agents.summary` добавлена спекой `metrics-sections` (задача 2): секция `summary.agents` (роли, их профили, флаги и `calls`) собирается из чтения `profiles`, диспатчей и гейтов журнала (`journal`) и тех же двух чтений сессий; `clock="minute"` — окно секции «сейчас минус 30 дней».

> Строка `stall.summary` добавлена спекой `metrics-sections` (задача 3): секция `summary.stall` (занятость/простой каждого репозитория и пять крупнейших провалов) собирается из одного чтения `journal` — диспатчи дают интервалы, задачи дают `openTasks`; `clock="minute"` — окно секции «сейчас минус 7 дней», и переход минуты двигает границу окна.

> Строка `kiro.summary` добавлена спекой `metrics-sections` (задача 4): секция `summary.kiro` (сессии Kiro за 30 дней, группы по виду вызова и модели, кредиты и их оценка в рублях) собирается из строк журнала `sessions` (`journalSessions`), диспатчей `journal` (ими решается `failed`) и денежной половины — `ledger`, `overhead`, `pricing`, — из которой берётся блок `credits` и его `valuation.rateRefs`; `clock="minute"` — окно «сейчас минус 30 дней». Блок `lazy` (читает таблицы журнала объёмом сопоставимо с `overhead`) в списке не значится: в дескрипторе `lazy` пока не заведён, поэтому строка несёт те же четыре политики, что и остальные, — `minute`, не `slow`, не `inline`.

> Строка `specs.in-flight` добавлена спекой `specs-in-flight` (её текст пишет architect, не воркер: pre-commit hook не пускает `design.md` под другой личностью): блок отвечает на «что идёт сейчас» по каждой незакрытой спеке — этапы с доказательством, идущий диспатч и простой. `needs` — `journal` (задачи и диспатчи), `roleCalls` (вердикты гейта и сверки, новый читатель `harness-role-calls.jsonl`), `repos` (репозиторий записи восстанавливается по нему, а не по имени каталога) и `specs` (счётчики спеки считаются теми же функциями, что у `summary.specsOnDisk`, — второй арифметики нет). Строка стоит сразу после `tasks.rows`, поэтому модуль `specs` идёт в `COLLECTOR_MODULES` сразу после `tasks`: `registry.ids()` сверяется с этим порядком построчно. `clock="minute"` — и минуты «идёт», и минуты простоя, и окно `closedLast24h` двигаются с часами; не `slow` и не `inline`: на странице `tasks` блок подписан отдельно от таблицы журнала.

> Строка `agents.presence` добавлена спекой `agents-live` (текст тоже пишет architect): блок отвечает на «кто работает сейчас» — строки сессий с точным возрастом последнего события и матрица «агент × проект». Путь — `summary.presence`, а **не** `summary.agents.presence`: `summary.agents` принадлежит `agents.summary`, а вложенный путь реестр считает конфликтом (`registry.py:64-85`) и бросает `ValueError` на импорте. Чтение одно — `journalSessions`: строки таблицы `sessions` отдаёт эта метка, а `journal` — диспатчи и гейты. `harness-in-vm` R4.9 добавляет в `needs` ещё две метки, `journal` (ключ `MAX(events.id)`) и `presence` (ключ `MAX(presence.received_at)`): ingest пишет журнал через HTTP, и блок должен сдвигать `revision` от вставки, а не только от файла. Строка стоит сразу после `agents.summary`, поэтому модуль `presence` идёт в `COLLECTOR_MODULES` сразу после `agents`. `clock="minute"` — возраст и порог двигаются с часами; не `slow` и не `inline`: на странице `agents` блок подписан отдельно от продуктивности.

Тёплое множество (собирается без подписчиков): `meta.shell` и `overview.*`. Страницы `observability`, `agents`, `session` блоков не подписывают (`route.blocks = []`).

Разовые решения о владельцах путей:

- **`sources.*`** — один владелец, `meta.shell`, целиком объект `sources`: `ledger`, `rules`, `reviews`, `evals`, `overhead`, `pricing`, `db`, `account` и флаги `evalsPresent`, `overheadPresent`, `pricingPresent` — из чтения `paths` (пути и наличие файлов, как в `assemble`); `dbPresent` — из `journal.info.present`, `accountPresent` — из чтения `account`. Отпечаток `paths` — кортеж наличия файлов. Страницы, читавшие `sources.pricing` (`OverviewPage.vue`, `MoneyPage.vue`), `sources.ledger`/`sources.reviews` (`ReviewPage.vue`), `sources.evals` (`EvalsPage.vue`), получают их из блока оболочки, подписанного всегда.
- **`summary.efficiency`** — пути нет ни у сервера, ни у блока: `views/summary.py` его не строит (docstring: «`efficiency` … deleted»). Пустое состояние `EfficiencyTrend.vue` определяется **отсутствием** этого пути (`efficiencyReadingOf` отдаёт `null`), и так останется: ничто его не производит. Ось и статистику виджет по-прежнему строит из `summary.spend` и `summary.days` (`efficiencyDaysOf`, `efficiencyStatsOf` вызываются страницей сегодня); оба пути несёт блок `overview.trend`: `summary.days` — производным `frame`, `summary.spend` — производным `spend` (его даты берутся из `frame.days`), оба `needs` входят в `needs` блока, включая `rules`. Паритет 6.3 покрывает оба пути.
- **Штампы `generatedAt`** (корневой и `summary.generatedAt`) читают `SpendChart.vue` (часы окна, корневой), `CostChart.vue` (корневой) и `entities/money/lib/provider-spend.ts` (`summary.generatedAt`, «сегодня» по часам снимка). Блоки их не несут. **Хранилище присваивает оба штампа после возврата `mergeSections`, а не через слияние:** `merge.ts` (`mergeValue`, `mergeSections`) пропускает ключ `generatedAt` на каждом уровне, и это закреплено тестом `merge.test.ts` («a key the answer does not carry cannot reach the board»), поэтому `merge.ts` и его тест **не меняются**. Порядок в `applyBlock`/`applyBoot`: `merged = mergeSections(data, fragment)`; `stamp = max(at)` по всем применённым блокам (строки ISO Z сравниваются лексикографически); результат — новый корень `{...merged, generatedAt: stamp}` и, если в `merged.summary` есть объект, новый `summary` `{...merged.summary, generatedAt: stamp}` (если `summary` ещё нет — присваивается только корневой штамп; `summary` не создаётся). Оба штампа равны друг другу, как в старом документе, и двигаются при каждом применённом блоке, в том числе при навигации со страницы, загруженной из boot ранее. Для `--dump-state` оба штампа пишет `dump_blocks` (часы дампа).

**Не несёт ни один блок** (кандидаты на удаление из живого пути; каждый подтверждается поиском читателя в `web/src` в задаче 2, итог записывается здесь строкой в задаче): `summary.sessions` (`read_session_facts`, 11,8 с), `summary.sync`, `summary.freshness`, `summary.tokens`, `summary.warnings`, верхний `overhead`, `revision`. Найденный читатель — правка таблицы выше (ключ получает блок-владельца) до задачи 18; задача 18 список не меняет.

### Чтения (`Reads`): метка → отпечаток

Метки повторяют метки `SnapshotBuilder` (`harness/views/state.py`), чтобы сборщики вызывали views-билдеры с тем же `Snapshot`-подобным содержимым, что `assemble` в `payload.py`.

| метка | отпечаток | источник |
|---|---|---|
| `ledger`, `rules`, `evals`, `overhead`, `pricing`, `account` | `file_fingerprint(path)` (`sources/base.py`) | файлы `state/` из `paths` |
| `reviews` | `directory_fingerprint(paths["reviews_dir"])` | каталог |
| `repos`, `dispatches`, `orcaKeys` | `file_fingerprint(paths["orca"])` | `orca-orch.json` |
| `eval-tasks` | `file_fingerprint` файла, который читает `load_eval_tasks` (путь определяет задача 8) | `sources/evals.py` |
| `specs` | отпечаток каталогов, которые обходит `scan_specs`, из `repos`; если дешёвого отпечатка нет — корзина `minute` (решение записывает задача 2) | `sources/specs_on_disk.py` |
| `journal` | `(journal.fingerprint(db), file_fingerprint(db))` + отпечатки `ledger`, `orcaKeys` | `sources/journal.py` |
| `sessions` | отпечаток файла/каталога хранилища, которое открывает `read_sessions` | `sources/sessions.py` |
| `ccusage` | корзина 300 с (подпроцесс; не на опросе отпечатков) | `sources/external/ccusage.py` |
| `paths` | кортеж наличия файлов `sources.*` | `config` |
| `build-root` | `stat` файлов `dist/` | `views/status.py` |

Метки `sessionFacts`, `agents`, `logs`, `proposals` в живом пути **не читаются**: ни один блок их не несёт, предупреждений от них сегодня нет (`views/state.py`, комментарий к `PROBLEM_ORDER`).

Ключ запоминания чтения: `(метка, отпечаток метки, отпечатки зависимостей, корзина часов)`; чтения, зависящие от «сейчас» (`journal`, `account`), ключуются корзиной `minute`. На метку действует один замок (single-flight): два блока, которым нужно одно чтение, ждут одно выполнение.

**Производные** (`derived.py`, таблица `DERIVED`: имя → `needs`, builder). Список `needs` — наилучшее известное, паритетные тесты (`tests/test_blocks_*.py`) закрепляют его: недостающая метка даёт расхождение с `build_payload`.

| производное | needs | что считает |
|---|---|---|
| `rows` | ledger, journal | аналог `payload.rows_of` |
| `overhead_block` | ledger, journal, overhead, dispatches, pricing | `build_overhead` + `spend_view.priced_kiro_repo_credits` |
| `frame` | ledger, journal, rules | `views.summary.build_frame` над `rows` |
| `spend` | ledger, journal, rules, overhead, dispatches, pricing, account | `spend_days_view.build_spend_block` над датами `frame.days` (поэтому `rules` — через `frame`) |
| `credits` | ledger, journal, overhead, pricing | `spend_view.build_credits_block` |

Сборщики `overview.money`, `overview.trend`, `overview.activity`, `money.by-project` делят `spend`, поэтому «деньги» не считаются несколько раз.

## Components and Interfaces

### Python

```python
# harness/app/blocks/descriptor.py
@dataclass(frozen=True)
class BlockDescriptor:
    id: str                              # "<area>.<name>", ^[a-z]+\.[a-z][a-z0-9-]*$
    carries: tuple[str, ...]             # пути документа, например "summary.counts", "ledger"
    needs: tuple[str, ...]               # метки чтений
    collector: Callable[["BlockContext"], "BlockResult"]
    clock: str = "none"                  # "none" | "day" | "minute": корзина часов в отпечатке блока
    slow: bool = False                   # медленная полоса; срок 120 с вместо 30 с
    inline: bool = False                 # вшивается в boot-блок
    warm: bool = False                   # собирается без подписчиков
    deadline: float | None = None        # переопределяет 30/120

@dataclass(frozen=True)
class BlockResult:
    data: dict                           # фрагмент документа по путям carries
    warnings: tuple[str, ...] = ()       # Problem.render() чтений блока

@dataclass(frozen=True)
class BlockContext:
    reads: "GuardedReads"                # только замыкание needs блока
    now: dt.datetime                     # ServerContext.clock()
    paths: Mapping[str, str]
    allow_run: bool
```

```python
# harness/app/blocks/reads.py
class Reads:
    def __init__(self, paths, cache, clock): ...
    def fingerprint(self, label: str): ...                    # хешируемое значение метки
    def read(self, label: str) -> "ReadResult": ...           # data + problems; single-flight; ключ по отпечатку
    def derived(self, name: str) -> Any: ...                  # DERIVED[name]; кеш по отпечаткам needs
    def snapshot(self, labels: tuple[str, ...]) -> "Snapshot": ...   # Snapshot из harness.views.state; не названные чтения — пустые
    def clock_bucket(self, kind: str): ...                    # "day" -> date, "minute" -> int(now // 60)
class ReadResult(NamedTuple): data: Any; problems: tuple[str, ...]

# harness/app/blocks/guarded.py
class UndeclaredRead(Exception):          # .code == "undeclared_read"; .labels — недостающие метки
    ...
class GuardedReads:
    def __init__(self, reads: Reads, needs: tuple[str, ...]): ...   # замыкание needs по зависимостям меток
    def read(self, label: str) -> ReadResult: ...        # label ∈ closure, иначе UndeclaredRead
    def derived(self, name: str) -> Any: ...             # DERIVED[name].needs ⊆ closure, иначе UndeclaredRead(labels=недостающие)
    def snapshot(self) -> Snapshot: ...                  # поля только для меток замыкания
```

```python
# harness/app/blocks/store.py
class BlockStore:
    def get(self, block_id: str) -> "BlockEntry | None": ...
    def put(self, block_id: str, result: BlockResult) -> bool: ...        # True, если ревизия (по маскированным данным) изменилась
    def mark_error(self, block_id: str, code: str, message: str) -> bool: ...   # True при смене состояния
    def inline(self, ids, now, max_bytes=512 * 1024) -> dict: ...          # boot-блок, без сборки
    def evict_idle(self, now, keep: set[str]) -> int: ...                  # 600 с, не тёплые, без подписчиков
    @property
    def total_bytes(self) -> int: ...
class BlockEntry:   # revision:int(53 бита), data_bytes:bytes, warnings:tuple, built_at:float, at:str, error:dict|None
    ...
```

```python
# harness/app/blocks/scheduler.py
class Scheduler:
    def __init__(self, registry, reads, store, hub, *, clock, poll=0.05, idle_poll=1.0,
                 fast_workers=3, slow_workers=1): ...
    def start(self) -> None: ...        # поток block-scheduler (daemon) + пулы
    def stop(self) -> None: ...
    def tick(self) -> None: ...         # один проход; вызывается тестом без потока
    def want(self, block_id: str) -> None: ...   # подписка просит блок: собрать сейчас, если значения нет
```

```python
# harness/app/blocks/hub.py
class Hub:
    MAX_CONNECTIONS = 16
    MAX_SUBSCRIPTIONS = 32
    def __init__(self, legacy_job_sink=None): ...            # legacy_job_sink = bus.publish до задачи 19
    def open(self, label: str) -> "Session | None": ...      # None при лимите
    def subscribe(self, session, refs: list[dict]) -> list[dict]: ...    # refs: [{"id", "have"?}]; кадры-ошибки по записям
    def unsubscribe(self, session, refs: list[dict]) -> None: ...
    def publish(self, block_id, entry) -> int: ...           # кладёт «последнее значение» в сессии подписчиков
    def publish_error(self, block_id, code, message) -> int: ...
    def publish_job(self, envelope: dict) -> bool: ...       # job-кадр КАЖДОМУ открытому соединению; не бросает; True при принятии
    def drop(self, session) -> None: ...
    def count(self) -> int: ...
    def wanted(self) -> set[str]: ...                        # блоки с подписчиками
class Session:
    def take(self, timeout: float) -> list[bytes]: ...       # кадры, готовые к записи (pending по блокам + job)
    def close(self) -> None: ...
```

```python
# harness/app/realtime/live_protocol.py
PROTOCOL_VERSION = 2
MAX_CLIENT_MESSAGE = 64 * 1024
PING_SECONDS = 20.0
def hello(boot: str, ids: list[str], at: str) -> bytes: ...
def block_frame(block, revision, data_bytes, at, warnings=()) -> bytes: ...   # data_bytes уже сериализован
def error_frame(block, code, message) -> bytes: ...
def ping_frame(at) -> bytes: ...
def parse_client(raw: bytes) -> tuple[str, list[dict]]: ...    # ("subscribe"|"unsubscribe", refs); ValueError с code
```

```python
# harness/app/inline.py
MARKER = '<script id="harness-boot" type="application/json">null</script>'
def boot_for(ctx) -> dict: ...                       # из ctx.blocks.store; без сборки
def inject(html: bytes, boot: dict) -> bytes: ...    # экранирование </, U+2028/9; без MARKER — html как есть
```

**`ws.py`: расширение и сохранение поведения.** Файл сейчас ровно 400 строк (предел бюджета), поэтому расширение оплачивается сокращением собственных docstring: результат ≤ 400 строк, новых классов нет, записи в `ALLOWED` нет.

1. `Connection.__init__` берёт `self._wsock = sock.dup()` (если у объекта есть `dup`; иначе `self._wsock = sock`) и ставит ему `settimeout(WRITE_TIMEOUT=10.0)`. `send_bytes`, `close` и ответ на close пишут через `_wsock`; `recv` читает через исходный `sock` и по-прежнему вызывает его `settimeout` — таймаут чтения больше не действует на `sendall`. Срок 10 с — общий на кадр (`sendall` с таймаутом ограничивает всю отправку). `close()` закрывает оба дескриптора.
2. `Connection.ping(payload=b"")` отправляет PING (`send_bytes(payload, PING)`).
3. Кейсы `tests/test_ws.py` проходят **без правки**, потому что тестовый двойник `_Buffered` не имеет `dup` и пишет в тот же объект. Названные кейсы, которые обязаны оставаться зелёными: `FrameTests` — `test_payloads_of_every_length_form_round_trip`, `test_send_text_is_utf8_text`, `test_ping_is_answered_with_a_pong_carrying_its_payload`, `test_a_received_close_is_echoed_with_its_code_and_ends_the_loop`, `test_close_sends_a_frame_with_the_code`, `test_a_frame_over_max_frame_is_refused_without_reading_it`, `test_three_frames_over_max_message_are_refused`, `test_a_fin_zero_frame_then_silence_ends_at_the_deadline`, `test_an_idle_socket_is_none_and_a_closed_one_raises`, `test_two_header_bytes_then_silence_is_a_broken_connection`, `test_a_message_that_outlives_its_deadline_raises`, `test_fragments_inside_the_deadline_are_reassembled_though_slow`, `test_a_timeout_after_the_first_header_byte_is_a_disconnect`, `test_a_control_frame_then_silence_is_idle_not_a_disconnect`, `test_a_large_frame_dribbled_past_the_deadline_is_refused`; `ReaderTests.test_a_reader_over_a_stalled_frame_drops_its_subscriber`; `EndpointTests` целиком (SSE/WS-вариант `/api/events` не меняется до задачи 19). Единственная допустимая правка файла — один **новый** кейс на настоящем `socket.socketpair()`: кадр 2 МиБ доходит целиком до медленно читающего пира, пока читающий поток опрашивает `recv(idle_timeout=0.25)`.
4. Переход `settimeout` → `select` **не делается**: он потребовал бы реального дескриптора у `_Buffered` и ломал бы перечисленные кейсы.

**Job-кадры.** `EvalJobs.attach` получает ровно один издатель — `hub.publish_job` (одна строка в `cli.py`, не меняется после задачи 4). Пока жив SSE-канал, `Hub(legacy_job_sink=bus.publish)` пересылает тот же конверт в шину внутри `publish_job`; `legacy_job_sink` передаётся одним аргументом конструктора в `BlockRuntime`. Задача 19 удаляет шину и этот аргумент (правка `runtime.py` и одного вызова в `cli.py`); `evals.attach(hub.publish_job)` остаётся как есть. `publish_job` кладёт конверт в `job`-очередь **каждой** открытой сессии (не более 8 кадров на сессию, старейший вытесняется), независимо от подписок на блоки, поэтому `subscribeJobs` сохраняет смысл. Метод не бросает и возвращает `True`, когда конверт принят для рассылки (даже при нуле сессий — результат остаётся доступен через `GET /api/eval-job*`), `False` только для не-словаря; этого достаточно булеву контракту `EvalJobs._publish_job` (`True`, если издатель принял; поднявший исключение издатель — не заявка).

### Протокол (v2)

Клиент → сервер (JSON, текстовый кадр, ≤ 64 КиБ):

```json
{"op": "subscribe",   "blocks": [{"id": "overview.kpi", "have": 4503599627370495}, {"id": "tasks.rows"}]}
{"op": "unsubscribe", "blocks": [{"id": "overview.kpi"}, {"id": "tasks.rows"}]}
```

Сервер → клиент:

```json
{"type": "hello", "v": 2, "boot": "<id процесса>", "blocks": ["meta.shell", "overview.kpi", "..."], "limits": {"maxSubscriptions": 32, "pingSeconds": 20}}
{"type": "block", "block": "overview.kpi", "revision": 4503599627370495, "at": "2026-11-26T10:00:00Z", "data": {"summary": {"counts": {"rows": 40}}}, "warnings": ["..."]}
{"type": "error", "block": "money.by-project", "code": "collector_failed", "message": "OSError: ..."}
{"type": "error", "block": "nope.nope", "code": "unknown_block", "message": "unknown block: nope.nope"}
{"type": "ping", "at": "..."}
{"type": "job", "...": "protocol.job_envelope, без изменений"}
```

Владельческий контракт кадра — три ключа `block`, `revision`, `data`; `type`, `at`, `warnings` — дополнения. `revision` — целое `0 ≤ r < 2^53` (53 бита хеша, безопасно для JS) везде в спеке. Ключа `params` в протоколе v2 нет; запись подписки с неизвестными ключами получает `error/bad_request`.

Семантика:

- **Подписка идемпотентна.** Повторный `subscribe` того же `id` обновляет `have` и при расхождении ревизий шлёт кадр.
- **Неизвестный блок** → кадр `error/unknown_block` только на эту запись; остальные записи сообщения обслуживаются.
- **Две вкладки** → два соединения, общие сборка и хранилище; в сессии каждой — свои «последние значения».
- **Сборщик бросил исключение** → `BlockStore.mark_error`, кадр `error/collector_failed` подписчикам (один раз на смену состояния), последние данные остаются; повтор по изменению отпечатка или через 15 → 30 → 60 → 120 с. Поздний подписчик получает последнее удачное значение кадром блока и затем кадр ошибки.
- **Закрытие** — клиент: WS close; сервер: ответный close, `Hub.drop`. Соединение сверх 16-го получает close 1013.
- **Без апгрейда** — `GET` и `HEAD` на `/api/live` получают 426 (у HEAD без тела); `101` на HEAD не отправляется.
- **Размер**: сообщение клиента > 64 КиБ → close 1009.

### Планировщик

- **Опрос.** Поток `block-scheduler`: каждые `poll=0.05` с при `hub.count() > 0`, иначе `idle_poll=1.0` с. За опрос каждая метка чтения вычисляется один раз; блок считается изменившимся, если изменился кортеж отпечатков его `needs` (+ корзина часов дескриптора). Опрашиваются блоки из `hub.wanted() ∪ warm_ids()`.
- **Часы.** `clock=day` — смена календарного дня часов сервера, `clock=minute` — смена минуты. Это единственная связь с временем. Пересборка без изменения ревизии (маскированных данных) кадра не даёт; правило одно и то же для каждого блока (требования 3.4, 9.4).
- **Сборка.** Пул быстрой полосы — `ThreadPoolExecutor(3)`, медленной — `(1)`. На блок не более одной сборки; флаг `dirty` сливает изменения во время сборки в одну повторную. Сборка = `descriptor.collector(BlockContext)`; результат сериализуется один раз (`revision.canonical_bytes`), ревизия = 53-битный хеш маскированных (`views.volatile.mask_for_hash`) данных.
- **Кадр.** Если `BlockStore.put` вернул «ревизия изменилась» — `Hub.publish`. Иначе ничего не отправляется.
- **Срок.** Быстрая полоса 30 с, медленная 120 с. После срока блок получает `error/timeout` один раз; поток сборки не убивается (в Python это невозможно), его результат принимается, когда завершится. Медленный блок не занимает рабочих быстрой полосы.
- **GIL.** Сборщики — CPU-работа на Python; писатель сокета держит кадр заранее сериализованным и только пишет байты, поэтому остаётся достижимым при интервале переключения GIL 5 мс. `money.by-project` (`read_sessions` 7,2 с) может замедлять другие потоки, но не блокирует очередь быстрой полосы.
- **Память.** `BlockStore` ограничен 64 МиБ (вытеснение блоков без подписчиков по давности, затем не тёплых); кадр блока > 4 МиБ → `too_big`; соединений 16, подписок на соединение 32.
- **Простой.** Без изменений и с одним соединением за секунду: ≤ 20 опросов × число меток (≈ 14) `stat`/`SELECT MAX(id)`, 0 кадров блоков, один `ping` за 20 с; при замороженных часах 0 сборок. Проверяется на фикстуре без изменения источников для каждого блока реестра (требование 9.4).

### Первая отрисовка

1. Тёплое множество собирается планировщиком на старте процесса в фоне (сервер уже принимает соединения).
2. `GET /` → `static.handle` читает `index.html`, `inline.boot_for(ctx)` собирает из памяти `{"v":1,"builtAt","stale","blocks":{id:{revision,at,data,stale,warnings?}}}`, `inline.inject` подставляет JSON вместо `MARKER`. Блоки идут в порядке реестра с `inline=True`, пока размер ≤ 512 КиБ; блок старше 300 с получает `stale:true`; до первой сборки `blocks:{}` и `stale:true`.
3. `main.ts`: `readBoot(document)` → `useAppState(pinia).applyBoot(boot)` → `app.mount` → только после коммита первой отрисовки оболочка открывает сокет (`useLiveBlocks`); `fetch` и `new WebSocket` до этого не вызываются.
4. Оболочка показывает баннер `app.bootStale`, пока `bootAge > 300 с` или блок `stale`; первый живой кадр блока заменяет boot-версию (`blockState[id].source = "live"`, `stale=false`).
5. `GET /` не ждёт чтений: ответ собирается из уже сериализованных байтов хранилища.

### Клиент

```ts
// shared/api/contracts.ts
export interface BlockFrame { type: "block"; block: string; revision: number; at: string; data: Record<string, unknown>; warnings?: string[] }
export interface BlockError { type: "error"; block?: string; code: string; message: string }
export interface Boot { v: 1; builtAt: string; stale: boolean; blocks: Record<string, { revision: number; at: string; data: Record<string, unknown>; stale: boolean; warnings?: string[] }> }

// shared/api/live-client.ts
export interface LiveClient {
  subscribe(ids: readonly string[]): void;      // идемпотентно; шлёт have; ключ блока на клиенте — id
  unsubscribe(ids: readonly string[]): void;
  on(handler: (frame: LiveFrame) => void): () => void;
  close(): void;
}
export function createLiveClient(options: { url?: string; WebSocketCtor?: typeof WebSocket; document?: Document | null; backoff?: [number, number] }): LiveClient;
export function subscribeJobs(cb: (payload: unknown) => void): () => void;   // кадры job: приходят независимо от подписок на блоки

// features/live
export function useLiveBlocks(ids: () => readonly string[], options?): { isOpen(): boolean };
```

Поведение клиента: один сокет на вкладку; переподключение 0,5 → 8 с; повтор подписок с `have`; 45 с без кадров — мёртвое соединение; скрытая вкладка закрывает сокет, возврат открывает и шлёт подписки с `have`; кадры `job` уходят в `subscribeJobs` (подписчики `features/eval-run` не меняются).

Хранилище: `applyBlock(frame)` вливает `frame.data` через `mergeSections`, пишет `blockState[id]`, сохраняет `warnings` по блоку и **присваивает штампы `generatedAt` (корневой и `summary.generatedAt`) после возврата `mergeSections`**, максимум `at` по применённым блокам — не через слияние, потому что `merge.ts` пропускает `generatedAt` на каждом уровне (`merge.ts` и `merge.test.ts` не меняются; блоки штампов не несут); `applyBoot(boot)` делает то же для вшитых блоков. `warnings` оболочки — объединение предупреждений подписанных блоков; `has(...ids)` — признак «все блоки пришли (boot или live)».

Оболочка: `ids = [meta.shell, ...route.blocks]`; смена маршрута — разность множеств идентификаторов; маршрут без поля `blocks` → прежний `loadAll()` на входе (до задачи 20); `blocks: []` — только `meta.shell`, `loadAll()` не вызывается. `useRealtime` получает вид хранилища `{loadAll, refreshSections}` с пустыми операциями на любом маршруте, объявившем `blocks`.

### Миграция страниц (порядок и блоки)

| Страница (`route.blocks`) | Блоки | Серверная задача | UI-задача |
|---|---|---|---|
| overview | overview.kpi, .violations, .money, .specs, .trend, .activity | 1–2, 4 | 3, 5 (срез) |
| tasks | tasks.rows | 6 | 11 |
| rules | rules.list, overview.violations, review.list | 7 | 12 |
| review | review.list, rules.list, evals.runs, overview.kpi | 7, 8 | 13 |
| evals | evals.runs, evals.setup | 8 | 14 |
| projects | projects.list, overview.specs, tasks.rows | 9 | 15 |
| money | overview.money, overview.trend, projects.list, money.by-project, tasks.rows | 10 | 16 |
| observability, agents, session | `[]` (только `meta.shell`); данные — прежние `/api/otel/*` | — | 17 |

Мигрированная страница: объявляет `route.blocks`; заменяет `board.data !== null` на `board.has(...)`; её тест подаёт данные кадрами; она не вызывает `loadAll`. Разметка и тексты не меняются.

### Удаление в конце

- **Задача 18 (backend, REST-снимок):** маршрут `/api/state`, `handlers/state.py`, `payload.py` (`build_payload`, `_MEMO`, `_content_stamps`; `rows_of` уже в `blocks/derived.py`), `views/sections.py`, `without_lazy`/`?sections=`/`?include=`, `service.py`, `container.py`, `SnapshotBuilder.build` (при отсутствии читателей); `tests/test_blocks_complete.py` («ровно 14»).
  **`--dump-state` — одна форма:** `harness/app/blocks/dump.py::dump_blocks` собирает все блоки реестра один раз в память и печатает слияние их `data`, плюс `generatedAt` и `summary.generatedAt` (часы дампа, `--now`), плюс `warnings` (объединение предупреждений блоков); `--sections` → `--blocks a,b` по идентификаторам. Это новый документ, а не воспроизведение `/api/state`. `tests/test_state_parity.py` сравнивает дамп с golden `tests/fixtures/golden/state.json`, обновлённым `tests/fixtures/refresh_golden.py`; расхождение со старым golden — **только** по списку: `revision` удалён; удалены ключи без блока (`summary.sessions`, `summary.sync`, `summary.freshness`, `summary.tokens`, `summary.warnings`, верхний `overhead`); `warnings` сравнивается как множество. `generatedAt` и `summary.generatedAt` в golden остаются (их пишет дамп, значение — часы `--now`, маскируются `VOLATILE`, как раньше). Любое иное расхождение — дефект блока, а не правка golden. `selftest/support.py` вызывает `dump_blocks`.
- **Задача 19 (backend, SSE):** `/api/events`, `handlers/events.py`, `realtime/sse.py`, `realtime/watcher.py`, `realtime/bus.py` (после переноса `job` на `Hub.publish_job`: `legacy_job_sink` удаляется), `protocol.py` сокращается до `job_envelope`/`MAX_BYTES`; `ROUTES` обновляется. Выполняется после 18 (общие `server.py`, `cli.py`). `handlers/otel.py` не меняется.
- **Задача 20 (ui):** `loadAll`, `refreshSections`, `state-client.ts`, `events.ts`, `useRealtime`, `forgetTags`, ветка оболочки для маршрутов без `blocks`. Остаются `otel-client.ts`, `useRangeQuery.ts`, `usePolling.ts`, виджеты `otel-*`.
- **Задача 21 (docs):** `README.md`, комментарии/докстринги, упоминающие `/api/state` и SSE; финальный поиск из требования 8.7.

## Data Models

**Идентификатор блока:** `^[a-z]+\.[a-z][a-z0-9-]*$`. **Ключ в хранилище и на клиенте:** `id` (параметров подписки в v2 нет).

**Ревизия:** `int.from_bytes(sha256(canonical_bytes(masked)).digest()[:8], "big") >> 11` — 53 бита, `0 ≤ r < 2^53` (`Number.MAX_SAFE_INTEGER`). Маскирование — `views.volatile.mask_for_hash` по путям `data` (пути совпадают с путями старого документа, поэтому список масок общий). Корни проверки (`revision_roots`) складываются как в `revision_of`.

**Boot-блок:**

```json
{"v": 1, "builtAt": "2026-11-26T10:00:00Z", "stale": false,
 "blocks": {"meta.shell": {"revision": 1, "at": "...", "data": {}, "stale": false, "warnings": []}}}
```

**Состояние блока на клиенте:** `blockState[id] = {revision, at, source: "boot"|"live", stale: boolean, error: {code, message} | null}`.

## Correctness Properties

P1. Для любых двух путей `carries` в реестре (в одном блоке или в разных) пути не равны и ни один не является префиксом другого по границе точки (`summary` и `summary.counts` конфликтуют). **Validates: Requirements 1.2, 1.4, 1.8**

P2. Ревизия блока — функция содержимого маскированных данных: два вызова сборщика над неизменёнными источниками дают равные ревизии, а изменение немаскированного значения по пути `carries` меняет ревизию. **Validates: Requirements 2.3, 3.4**

P3. Число сборок блока за N изменений источника не превышает N, а при изменениях во время сборки равно «одна сборка + одна повторная». **Validates: Requirements 3.2**

P4. Сессия хранит не более одного ожидающего значения на подписанный блок; память сессии ≤ `MAX_SUBSCRIPTIONS` значений плюс не более 8 `job`-кадров. **Validates: Requirements 2.5, 9.6**

P5. Ошибка или зависание сборщика одного блока не уменьшает число кадров другого блока и не закрывает соединений. **Validates: Requirements 2.7, 3.7**

P6. `GET /` не вызывает ни одного коллектора и ни одного чтения (число вызовов `Reads.read` до и после запроса равно). **Validates: Requirements 4.1, 4.7, 9.3**

P7. Подписка с `have`, равным текущей ревизии, не порождает кадра; с другой — порождает ровно один. **Validates: Requirements 2.3**

P8. Пока `build_payload` существует: для каждого блока и каждого пути из `carries` значение блока на фикстуре равно значению старого документа после нормализации. После удаления: дамп блоков равен обновлённому golden, а расхождение со старым golden исчерпывается списком из 8.5. **Validates: Requirements 6.3, 7.3, 8.5**

P9. Сборщик блока не читает источник и не берёт производное вне замыкания своего `needs`. **Validates: Requirements 1.5**

P10. Кадр блока размером до 4 МиБ доходит целиком при параллельном опросе чтения этого сокета читающим потоком; кейсы `tests/test_ws.py` остаются зелёными. **Validates: Requirements 2.13**

P11. Любое число сдвигов часов за границу минуты или дня при неизменных источниках даёт не более одной пересборки блока на корзину и 0 кадров. **Validates: Requirements 3.4, 9.4**

P12. `job`-кадр достигает каждой открытой сессии независимо от её подписок, а `publish_job` не бросает. **Validates: Requirements 2.11**

## Error Handling

| Ситуация | Поведение |
|---|---|
| Неизвестный блок / неизвестные ключи записи / лимит подписок | кадр `error` (`unknown_block`/`bad_request`/`limit`) на эту запись; остальные обслуживаются |
| Сборщик бросил исключение | `error/collector_failed` один раз, последние данные остаются, повтор 15→120 с или по отпечатку |
| Сборщик не уложился в срок | `error/timeout` один раз; поздний результат принимается |
| Кадр блока > 4 МиБ | `error/too_big`, значение не сохраняется |
| Сборщик обратился вне `needs` | `UndeclaredRead` (`undeclared_read`) → `collector_failed`; в тесте видна как ошибка |
| Невалидное сообщение клиента | `error/bad_request`, соединение живо; сообщение > 64 КиБ → close 1009 |
| Запись в сокет > 10 с | соединение закрывается, `Hub.drop` |
| Источник исчез | отпечаток `None`, блок пересобирается в пустое состояние |
| boot-блок невалиден | клиент работает по сокету |
| Больше 16 соединений | close 1013 |
| `GET`/`HEAD` `/api/live` без апгрейда | 426 (HEAD без тела) |

## Testing Strategy

`Mode: stabilize`, `_Tests: mvp`: один владеющий тест на поведение, перечисление границ, без fuzz и без новых golden-файлов. Чтения фикстур — `tests/fixtures/state-dir` с `NOW=2026-11-20T12:00:00Z` (как `tests/test_state_parity.py`).

| Поведение | Владеющий тест | Задача |
|---|---|---|
| реестр: грамматика, дубли, конфликт путей (в т.ч. вложенных), `undeclared_read` для чтения и производного, покрытие каждого модуля | `tests/test_blocks_registry.py` | 2 |
| `Reads`: single-flight, ключ по отпечатку, производные, общее чтение двух блоков, корзины часов | `tests/test_blocks_reads.py` | 2 |
| ревизия по маскированным данным, ограничение памяти, вытеснение, inline-выборка | `tests/test_blocks_store.py` | 1 |
| планировщик: слияние изменений, две полосы, срок, повтор, смена корзины часов без кадра | `tests/test_blocks_scheduler.py` | 1 |
| протокол и сокет: hello, subscribe/unsubscribe/have, неизвестный блок, две вкладки, ошибка сборщика, ping, bad request, job всем соединениям, 426 на GET и HEAD, большой кадр | `tests/test_live_socket.py` | 1 |
| расширение `ws.py` (запись через `dup`, `ping`, кадр 2 МиБ) | один новый кейс в `tests/test_ws.py`, остальные без правки | 1 |
| SSE не изменился до задачи 19 | `tests/test_realtime.py`, `tests/test_jobs_events.py`, `EndpointTests` в `tests/test_ws.py` (без правок) | 1, 4 |
| boot-блок: порядок, 512 КиБ, stale, экранирование, `GET /` без сборки | `tests/test_inline_boot.py` | 2, 4 |
| паритет `meta.shell` и `overview.*` со старым `build_payload` | `tests/test_blocks_overview.py` | 2 |
| паритет по странице: `tasks`, `rules`/`review`, `evals`, `projects`, `money` | `tests/test_blocks_<area>.py` | 6–10 |
| числа: кадр ≤ 100 мс во всех 10 прогонах, простой, 0 полных сборок, 1 сокет/1 подписка на блок | `tests/test_live_numbers.py` (обходит реестр целиком, покрывает будущие блоки) | 4 |
| «ровно 14 блоков» | `tests/test_blocks_complete.py` | 18 |
| клиент: `live-client` (подписка, have, реконнект, watchdog, видимость, job) | `web/src/shared/api/live-client.test.ts` | 3 |
| хранилище: `applyBlock`, `applyBoot`, `has`, `warnings`, штампы `generatedAt` (корневой и `summary.generatedAt`, после навигации со страницы из boot — новое значение) | `web/src/entities/app-state/model/store.test.ts` (дополнение) | 3 |
| оболочка: разность подписок, legacy-ветка, `blocks: []`, баннер stale, boot до mount | `web/src/app/app.test.ts`, `main.test.ts`, `web/src/features/live/model/useLiveBlocks.test.ts` | 3, 5, 17 |
| страница: пустое состояние без блока, данные кадрами | `*.Page.test.ts` каждой страницы | 5, 11–16 |

Приёмочные команды (английские, как их запускает исполнитель):

```
py -3 -m unittest discover -s tests
py -3 tests/test_layering.py
py -3 tests/test_module_budget.py
npm test
npm run typecheck
npm run check:fsd
npm run build
```

Измерение чисел (требование 9) — `tests/test_live_numbers.py`; он же запускается в задаче 21 как последний приёмочный прогон.
