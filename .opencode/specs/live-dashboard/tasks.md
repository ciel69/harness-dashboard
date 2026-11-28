# Implementation Plan: live-dashboard

Mode: stabilize · Tests: mvp у каждой задачи · Tier T3

## Task Dependency Graph

{"waves": [
  {"id": 0, "tasks": ["1", "2", "3"], "dependsOn": []},
  {"id": 1, "tasks": ["4"], "dependsOn": [0]},
  {"id": 2, "tasks": ["5"], "dependsOn": [1]},
  {"id": 3, "tasks": ["6", "7", "8", "9", "10"], "dependsOn": [2]},
  {"id": 4, "tasks": ["11", "12", "13", "14", "15", "16", "17"], "dependsOn": [3]},
  {"id": 5, "tasks": ["18", "19", "20"], "dependsOn": [4]},
  {"id": 6, "tasks": ["21"], "dependsOn": [5]}
 ],
 "after": {"19": ["18"]}
}

## Overview

План переводит дашборд с `GET /api/state` на независимые блоки по WebSocket (`/api/live`), с первой отрисовкой из boot-блока в `index.html`. Решения и таблица из 14 блоков — в `design.md`; формулировки и числа — в `requirements.md`. Страницы Observability, Agents и Session остаются на `/api/otel/*` (отдельная последующая спека, см. Non-Goals).

**Вертикальный срез — задачи 1–5, принят, когда слита задача 5.** Задачи 1, 2, 3 лежат в волне 0 как три параллельные части на непересекающихся поддеревьях (движок, содержание, клиентское ядро), задача 4 соединяет их в процесс, задача 5 переключает страницу `overview`. Части согласованы по контракту из `design.md`: задача 1 тестируется на подставных дескрипторах (`types.SimpleNamespace`), задача 2 — на подставном хранилище. До слияния задачи 5 `overview` ещё работает на старом пути; после него `overview` открывается без `/api/state`, а остальные страницы работают на старом пути без изменений. **Все остальные страницы мигрируют только после слияния задачи 5.**

Правила для исполнителей (из `AGENTS.md` оркестрации): один владеющий тест на поведение; контракт в брифе дословно; правка `tasks.md` и закрытие — только после слияния и снятия worktree; `orca-orch`, самопроверка и самогейт запрещены; красный тест проверяется в worktree и на базе.

## Tasks

- [x] 1. Срез A (backend): движок блоков — хранилище, планировщик, хаб, протокол, сокет `/api/live`
  - Файлы: `harness/app/blocks/__init__.py`, `store.py`, `revision.py` (перенос `revision_of` из `app/service.py` без удаления оригинала), `scheduler.py`, `hub.py`, `harness/app/realtime/live_protocol.py`, `harness/app/handlers/live.py`, `harness/app/realtime/ws.py` (только расширение из design), `harness/app/server.py` (маршрут `/api/live`, поле `ServerContext.blocks`, `ROUTES`).
  - Контракт: сигнатуры `BlockStore`, `Scheduler`, `Hub`, `Session`, функции `live_protocol` и кадры — дословно из `design.md`; ревизия — 53-битный хеш **маскированных** данных (`0 ≤ r < 2^53`), кадр только при её изменении; корзины часов `day`/`minute` лишь запускают пересборку; у соединения нет очереди кадров, только «последнее значение на блок»; в подписке нет `params`; лимиты 16/32/64 МиБ/4 МиБ/64 КиБ и срок записи 10 с из требований 2, 3 и 9.6; `job`-кадры идут **каждой** открытой сессии, `Hub.publish_job` не бросает и возвращает `True`/`False` по design; `Hub(legacy_job_sink=None)` пересылает конверт в шину, если приёмник задан.
  - `ws.py` сейчас ровно 400 строк (предел бюджета): расширение — запись через `sock.dup()` со своим сроком 10 с (объекты без `dup` пишут через тот же сокет) и `Connection.ping()` — оплачивается сокращением собственных docstring, итог ≤ 400 строк, новых классов нет. Кейсы `tests/test_ws.py`, перечисленные в design («`ws.py`: расширение и сохранение поведения»), проходят **без правки**; допустима единственная правка файла — один новый кейс на `socket.socketpair()`: кадр 2 МиБ целиком доходит до медленно читающего пира, пока читающий поток опрашивает `recv(idle_timeout=0.25)`.
  - Дескрипторы этой задачи — утиные (`id`, `needs`, `collector`, `clock`, `slow`, `warm`, `inline`, `deadline`); класс `BlockDescriptor` принадлежит задаче 2. Реестр в тестах — подставной объект с `get/ids/warm_ids`.
  - Владеющие тесты: `tests/test_blocks_store.py` (ревизия по маскированным данным, ограничение, вытеснение, inline-выборка), `tests/test_blocks_scheduler.py` (слияние изменений, две полосы, срок, повтор, смена корзины часов без кадра при неизменной ревизии), `tests/test_live_socket.py` (hello, subscribe/unsubscribe/have, неизвестный блок, запись с неизвестными ключами, две вкладки, ошибка сборщика, ping, bad request, `job` всем соединениям независимо от подписок, 426 на GET и HEAD без апгрейда, большой кадр) и один кейс в `tests/test_ws.py`.
  - SSE-канал (`/api/events`, `handlers/events.py`, `sse.py`, `watcher.py`, `bus.py`) **не меняет поведения** до задачи 19: `tests/test_realtime.py`, `tests/test_jobs_events.py` и `EndpointTests` в `tests/test_ws.py` проходят без правок.
  - Не трогать: `harness/app/jobs.py`, `harness/app/handlers/events.py`, `/api/state`, `/api/events`, `/api/otel/*`.
  - Гейт: глубокий (публичный протокол, конкурентность).
  - Приёмка: `py -3 -m unittest tests.test_blocks_store tests.test_blocks_scheduler tests.test_live_socket tests.test_ws tests.test_realtime tests.test_jobs_events tests.test_layering tests.test_module_budget`.
  - _Type: backend_
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 2.10, 2.11, 2.12, 2.13, 3.1, 3.2, 3.3, 3.4, 3.5, 3.7, 3.8, 9.6, 10.1, 10.2_
  - _Tests: mvp_

- [x] 2. Срез B (backend): реестр, чтения, производные, сборщики `meta.shell` и `overview.*`, boot-блок
  - Файлы: `harness/app/blocks/descriptor.py`, `registry.py`, `reads.py`, `guarded.py`, `derived.py`, `collectors/__init__.py`, `collectors/meta.py`, `collectors/overview.py`, заглушки `collectors/{projects,tasks,money,rules,review,evals}.py` с `BLOCKS = ()` (чтобы последующие задачи не правили `registry.py`), `harness/app/inline.py`, `harness/app/handlers/static.py` (индекс через `inline.inject`), `index.html` (строка `MARKER`).
  - Контракт: `BlockDescriptor`/`BlockResult`/`BlockContext`, `Reads`/`ReadResult`, `GuardedReads`/`UndeclaredRead`, таблицы «Реестр блоков», «Чтения: метка → отпечаток» и `DERIVED` — дословно из `design.md`; бюджет классов по модулям — из таблицы «Бюджет классов» (3/2/2). `registry.py` держит `COLLECTOR_MODULES` и `BLOCKS` как объединение кортежей `BLOCKS` модулей; при импорте отказывает на дубль id, id вне грамматики и конфликт путей (равные или вложенные `carries`, между блоками и внутри блока). Пока модуль — заглушка, реестр содержит только блоки готовых модулей (после этой задачи — 7: `meta.shell` и `overview.*`); это допустимо: тест реестра требует, чтобы `BLOCKS` модуля был пуст либо равен ожидаемому списку модуля из design, а «ровно 14» вводит задача 18. `GuardedReads`: `read`/`derived`/`snapshot` в пределах замыкания `needs`; производное доступно, только если его `needs` ⊆ замыкания; иначе `UndeclaredRead` (`undeclared_read`) с недостающими метками.
  - Владельцы путей: `meta.shell` несёт `allowRun`, `sources` целиком (пути и флаги наличия — из чтения `paths`, `dbPresent` из `journal`, `accountPresent` из `account`) и `summary.build`; `summary.efficiency` не производится никем (пустое состояние виджета определяется его отсутствием); `overview.trend` несёт и `summary.days` (производное `frame`), и `summary.spend` (производное `spend`), его `needs` включают `rules` — проверить в паритетном тесте, что оба пути произведены; штампы `generatedAt` (корневой и `summary.generatedAt`) блоки не несут. Сборщики `overview.*` вызывают views-билдеры с тем же содержимым, что `assemble` в `app/payload.py` (`views/*` не менять); `overview.money`, `overview.trend`, `overview.activity` делят производное `spend`; `summary["violations"]` получает `add_stale_claims`, как в `assemble`.
  - Аудит нечитаемых ключей: поиском по `web/src` подтвердить кандидатов «Не несёт ни один блок» из `design.md` и записать итог строкой в эту задачу; найденный читатель — правка таблицы (ключ получает блок-владельца).
  - Решение по метке `specs`: дешёвый отпечаток каталогов спеков или корзина `minute` — записать в эту задачу строкой с измеренной ценой.
  - Владеющие тесты: `tests/test_blocks_registry.py` (грамматика, дубль, конфликт путей, в том числе `summary` против `summary.counts`, `undeclared_read` для чтения и для производного, состояние заглушек), `tests/test_blocks_reads.py` (single-flight, ключ по отпечатку, общее чтение двух блоков, производное, корзины часов), `tests/test_blocks_overview.py` (паритет `meta.shell` и `overview.*` со старым `build_payload` на фикстуре `tests/fixtures/state-dir`, `NOW=2026-11-20T12:00:00Z`; объединение `warnings` блоков равно старому списку как множество), `tests/test_inline_boot.py` (порядок, лимит 512 КиБ, stale у блока и у boot, экранирование, отказ без `MARKER`; на подставном хранилище).
  - Негативная проверка: сборщик `overview.kpi` не вызывает `read_sessions`/`read_session_facts`/`ccusage` (проверка счётчиком в `Reads`).
  - Гейт: рутинный.
  - Приёмка: `py -3 -m unittest tests.test_blocks_registry tests.test_blocks_reads tests.test_blocks_overview tests.test_inline_boot tests.test_state_parity tests.test_static_routes tests.test_layering tests.test_module_budget`.
  - _Type: backend_
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 3.6, 4.2, 4.3, 4.4, 6.1, 6.3, 7.5, 10.1, 10.2, 10.5_
  - _Tests: mvp_

- [x] 3. Срез C (ui): живой клиент, хранилище блоков, boot-чтение, подписка по маршруту
  - Файлы: `web/src/shared/api/contracts.ts` (типы `BlockFrame`, `BlockError`, `Boot`, `LiveFrame`), `web/src/shared/api/live-client.ts` (`createLiveClient`, `subscribeJobs`), `web/src/shared/api/index.ts`, `web/src/entities/app-state/model/store.ts` (+ `applyBlock`, `applyBoot`, `blockState`, `has`, `warnings`, `bootAge`, присваивание штампов `generatedAt` после слияния), `web/src/entities/app-state/model/block-state.ts`, `web/src/entities/app-state/index.ts`, `web/src/features/live/` (`model/useLiveBlocks.ts`, `index.ts`), `web/src/app/boot.ts` (`readBoot`), `web/src/app/router.ts` (поле `PageRoute.blocks?: string[]`).
  - Контракт: интерфейсы клиента из `design.md`; ключ блока на клиенте — `id`; кадры блоков вливаются `mergeSections`; штампы `generatedAt` (корневой и `summary.generatedAt`) хранилище присваивает **после** возврата `mergeSections` (максимум `at` по применённым блокам, в `applyBlock` и `applyBoot`; новый корень и новый `summary`, `summary` не создаётся, если его нет) и не пропускает через слияние; `merge.ts` и `merge.test.ts` не меняются (слияние пропускает `generatedAt` на каждом уровне); переподключение 0,5→8 с с `have`; мёртвое соединение — 45 с без кадров; скрытая вкладка закрывает сокет; кадры `job` идут в `subscribeJobs` независимо от подписок на блоки, без изменения подписчиков `features/eval-run`; `readBoot` отдаёт `null` на `null`/невалидный JSON; у каждого блока boot поле `stale` обязательно.
  - Не менять: `App.vue`, `main.ts`, страницы, `features/realtime`, `state-client.ts`, `otel-client.ts` (старый путь жив до задачи 20, otel остаётся навсегда). FSD: `shared` не импортирует вверх; `features/live` не импортирует другие features.
  - Владеющие тесты: `web/src/shared/api/live-client.test.ts` (подписка идемпотентна, `have`, реконнект, watchdog, видимость, job), дополнение `web/src/entities/app-state/model/store.test.ts` (`applyBlock`, `applyBoot`, `has`, объединение `warnings`, штампы `generatedAt`: оба присвоены после слияния, оба двигаются при блоке другой страницы после boot, `summary` не создаётся из ничего), `web/src/features/live/model/useLiveBlocks.test.ts` (разность подписок при смене маршрута; общий блок не переподписывается; `[]` — только `meta.shell`), `web/src/app/boot.test.ts` (валидный, `null`, битый JSON).
  - Гейт: рутинный; роль `ui-polisher` по `dispatch.json` репозитория, без навыков анимации в брифе.
  - Приёмка: `npm test`, `npm run typecheck`, `npm run check:fsd`.
  - _Type: ui_
  - _Requirements: 5.1, 5.3, 5.4, 5.5, 5.6, 5.8, 10.3_
  - _Tests: mvp_

  - _Отклонение (принято кондуктором 2026-11-26):_ глубокий гейт шёл на `opencode-go/claude-haiku-5-5`,
    а не на Sonnet/Opus: Kiro в месячном лимите, бюджет PlusVibe — 33 ₽. Его три находки разобраны вручную:
    двойная регистрация `subscribeJobs` (и в сокет, и в SSE) — намеренный переходный мост, снимается задачей 20;
    `subscribe` при `CONNECTING` корректен (ранняя отправка идёт из `onopen` по `wanted`); `have`-семантика
    сверена с `live_protocol.py`. Оставшиеся замечания — микронит про `revisions` для отписанных id.
    Приёмка прогнана кондуктором: 442 теста, typecheck 0, check:fsd 0.

- [x] 4. Срез (backend): сборка процесса — `BlockRuntime`, проводка в `cli.py`, реальный сокет с реальным реестром, числа
  - Файлы: `harness/app/blocks/runtime.py` (`BlockRuntime`: registry + reads + store + scheduler + hub; принимает `legacy_job_sink`), `harness/app/cli.py` (`server_context` строит `BlockRuntime(legacy_job_sink=bus.publish)`, запускает планировщик до `serve_forever`, останавливает в `finally`; `evals.attach(runtime.hub.publish_job)` — **единственный издатель** `EvalJobs`, строка не меняется до конца спеки), `harness/app/server.py` (только `context_for(blocks=…)`, если не сделано в задаче 1), `tests/test_live_numbers.py`.
  - Решение по `cli.py`: файл правится дважды — здесь (добавляет `legacy_job_sink`) и в задаче 19 (убирает его вместе с шиной); `Hub.publish_job` сам пересылает конверт в шину до задачи 19.
  - Контракт: старые маршруты `/api/state`, `/api/events` работают как раньше (нет изменений поведения); `GET /` отдаёт boot из памяти без сборки; тёплое множество собирается на старте в фоне.
  - Владеющий тест: `tests/test_live_numbers.py` — запускает `make_server` на фикстуре с реальным реестром и обходит **весь реестр** (покрывает блоки будущих задач): (а) кадр блока после дозаписи в ledger ≤ 100 мс **в каждом из 10 прогонов** для блоков без `slow`; (б) 0 вызовов `read_sessions`/`read_session_facts`/`ccusage` при подписке на `overview.*`; (в) простой на фикстуре без изменения источников, одно соединение, подписка на все блоки реестра, 5 с: ≤ 25 опросов отпечатка в секунду на метку, 0 кадров блоков, 0 сборок при замороженных часах, а при часах, сдвинутых за минуту и сутки, допускаются пересборки блоков с `clock`, но кадров 0; `time.process_time()` за 5 с < 0,25 с; (г) `GET /` < 100 мс и без вызовов `Reads.read`; (д) `job`-кадр от `EvalJobs` доходит до сокета без подписок на блоки и до шины; (е) один сокет и одна подписка на блок для набора блоков `overview`.
  - Гейт: глубокий (конкурентность, процессная проводка).
  - Приёмка: `py -3 -m unittest tests.test_live_numbers tests.test_live_socket tests.test_inline_boot tests.test_http tests.test_realtime tests.test_jobs_events tests.test_ws tests.test_layering tests.test_module_budget`.
  - _Type: backend_
  - _Requirements: 2.11, 3.9, 4.1, 4.7, 6.6, 9.2, 9.3, 9.4, 9.5, 9.6, 10.1_
  - _Tests: mvp_

- [x] 5. Срез (ui): переключение `overview` на WS — оболочка подписывает блоки маршрута, boot до mount, баннер stale
  - Файлы: `web/src/app/App.vue` (подписка `meta.shell` + `route.blocks` через `useLiveBlocks`; `loadAll()` только для маршрутов без поля `blocks`; вид хранилища `{loadAll, refreshSections}` с пустыми операциями для `useRealtime` на маршрутах с `blocks`; баннер `app.bootStale`), `web/src/app/main.ts` (`readBoot` → `applyBoot` до `app.mount`; сокет открывается после первого коммита), `web/src/app/i18n-register.ts` и каталоги `app.*` (ключ `app.bootStale`, ru и en), `web/src/pages/overview/index.ts` (`route.blocks` — шесть блоков `overview.*`), `web/src/pages/overview/OverviewPage.vue` и `web/src/widgets/overview-charts/*.vue` (только `store.has` и пустые состояния вместо `store.data !== null`; `sources.pricing` по-прежнему читается из корня; разметка и тексты без изменений).
  - Контракт: на странице `overview` 0 запросов `/api/state`, 1 сокет, 7 подписок (6 блоков + `meta.shell`), по одной на блок; остальные страницы — прежний `loadAll()`; до первого коммита отрисовки нет `fetch` и `new WebSocket`.
  - Владеющие тесты: `web/src/app/main.test.ts` (boot читается до mount; ни `fetch`, ни `WebSocket` до коммита; замер `performance.now()` от начала до коммита отрисовки `OverviewPage` < 300 мс), `web/src/app/app.test.ts` (разность подписок, legacy-ветка для маршрута без `blocks`, баннер stale снимается живым кадром), `web/src/pages/overview/OverviewPage.test.ts` (рисуется из кадров блоков; без одного блока — пустое состояние, не падение).
  - Приёмка среза (для кондуктора после слияния): `py -3 serve.py --state-dir tests/fixtures/state-dir`, `curl http://127.0.0.1:8787/` содержит `harness-boot` с блоками `overview.*`; `py -3 -m unittest tests.test_live_numbers` зелёный; в сетевой панели страницы `overview` один сокет и ни одного `/api/state`.
  - Гейт: рутинный; роль `ui-polisher` по `dispatch.json`.
  - Приёмка: `npm test`, `npm run typecheck`, `npm run check:fsd`, `npm run build`.
  - _Type: ui_
  - _Requirements: 4.5, 4.6, 5.2, 5.7, 5.9, 6.1, 6.2, 6.4, 6.5, 9.1, 9.5_
  - _Tests: mvp_

- [x] 6. Блок `tasks.rows` (backend)
  - Файлы: `harness/app/blocks/collectors/tasks.py` (заполнить `BLOCKS`), `tests/test_blocks_tasks.py`.
  - Контракт: `carries=("ledger",)`, `needs=(ledger, journal, overhead, pricing)`, `clock="minute"` (в строках `claim.minutesSinceStart` и клокозависимые флаги claim; маскированный счётчик минут доезжает с ближайшим кадром, отдельно не доставляется); данные — `rows` + `attach_credit_estimates`, как в `assemble`.
  - Владеющий тест: паритет `ledger` с `build_payload(...)["ledger"]` на фикстуре; изменение ledger → новая ревизия; сдвиг часов на минуту при неизменных файлах → пересборка и 0 кадров.
  - Приёмка: `py -3 -m unittest tests.test_blocks_tasks tests.test_layering tests.test_module_budget`.
  - _Type: backend_
  - _Requirements: 7.1, 7.3, 3.4_
  - _Tests: mvp_

- [x] 7. Блоки `rules.list` и `review.list` (backend)
  - Файлы: `harness/app/blocks/collectors/rules.py`, `harness/app/blocks/collectors/review.py`, `tests/test_blocks_rules.py`.
  - Контракт: `rules.list` — `carries=("rules",)`, `needs=(rules)`; `review.list` — `carries=("reviews",)`, `needs=(reviews)`; отпечаток `reviews` — каталог; `clock="none"`.
  - Владеющий тест: паритет `rules` и `reviews` со старой сборкой; новый файл в каталоге reviews меняет ревизию `review.list`, не меняя `rules.list`.
  - Приёмка: `py -3 -m unittest tests.test_blocks_rules tests.test_layering tests.test_module_budget`.
  - _Type: backend_
  - _Requirements: 7.1, 7.3_
  - _Tests: mvp_

- [x] 8. Блоки `evals.runs` и `evals.setup` (backend)
  - Файлы: `harness/app/blocks/collectors/evals.py`, `tests/test_blocks_evals.py`.
  - Контракт: `evals.runs` — `carries=("evals", "summary.evals")`, `needs=(evals)`, `summary.evals` берётся из `views.summary.build_frame` над пустыми строками и чтением `evals`; `evals.setup` — `carries=("evalTasks", "orcaSpaces")`, `needs=(repos, eval-tasks)`, `clock="none"`, отпечатки файлов (метка `eval-tasks` — файл, который читает `load_eval_tasks`; путь записывает эта задача).
  - Владеющий тест: паритет четырёх путей со старой сборкой на фикстуре (пути `orcaSpaces`/`evalTasks` — в маске `views.volatile`, сравнение после нормализации); изменение файла задач меняет ревизию `evals.setup`.
  - Приёмка: `py -3 -m unittest tests.test_blocks_evals tests.test_layering tests.test_module_budget`.
  - _Type: backend_
  - _Requirements: 7.1, 7.3_
  - _Tests: mvp_

- [x] 9. Блок `projects.list` (backend)
  - Файлы: `harness/app/blocks/collectors/projects.py`, `tests/test_blocks_projects.py`.
  - Контракт: `carries=("summary.specs", "summary.projects")`, `needs=(ledger, journal, overhead, dispatches, pricing)`; один вызов `projects_view.build_projects_block`, как в `build_summary`; производные `rows`/`overhead_block`/`credits` — общие из `derived.py`.
  - Владеющий тест: паритет `summary.specs` и `summary.projects` со старой сборкой.
  - Приёмка: `py -3 -m unittest tests.test_blocks_projects tests.test_layering tests.test_module_budget`.
  - _Type: backend_
  - _Requirements: 7.1, 7.3_
  - _Tests: mvp_

- [x] 10. Блок `money.by-project` (backend, медленная полоса)
  - Файлы: `harness/app/blocks/collectors/money.py`, `tests/test_blocks_money.py`.
  - Контракт: `carries=("summary.spendByProject",)`, `needs=(sessions, pricing, account, ccusage, ledger, journal, rules, overhead, dispatches)`, `slow=True`, `clock="day"`; `confirmedRub` берётся из производного `spend`/`money` той же сборки; отпечаток `sessions` — хранилище, `ccusage` — корзина 300 с; `read_session_facts` не вызывается нигде.
  - Владеющие тесты: паритет `summary.spendByProject`; блок `money.by-project` с замершим чтением `sessions` не задерживает кадры `overview.money` (две полосы).
  - Приёмка: `py -3 -m unittest tests.test_blocks_money tests.test_live_numbers tests.test_layering tests.test_module_budget`.
  - _Type: backend_
  - _Requirements: 3.3, 7.1, 7.3, 7.4, 7.5_
  - _Tests: mvp_

- [x] 11. Страница `tasks` на блоки (ui)
  - Файлы: `web/src/pages/tasks/index.ts` (`route.blocks = ["tasks.rows"]`), `web/src/pages/tasks/TasksPage.vue` (`board.has("tasks.rows")` вместо `board.data !== null`), `web/src/pages/tasks/TasksPage.test.ts`.
  - Контракт: разметка и тексты без изменений; ни одного `loadAll`/`fetchState` в странице и в её тесте.
  - Владеющий тест: страница рисует строки из кадра `tasks.rows`; без кадра — существующее пустое состояние.
  - Приёмка: `npm test`, `npm run typecheck`, `npm run check:fsd`.
  - _Type: ui_
  - _Requirements: 5.9, 7.1, 7.2, 7.6_
  - _Tests: mvp_

- [x] 12. Страница `rules` на блоки (ui)
  - Файлы: `web/src/pages/rules/index.ts` (`route.blocks = ["rules.list", "overview.violations", "review.list"]`), `web/src/pages/rules/RulesPage.vue`, `web/src/pages/rules/RulesPage.test.ts`.
  - Контракт: чтение `summary.violations.byRule` и `reviews` — из блоков; разметка без изменений.
  - Владеющий тест: рендер из кадров трёх блоков; отсутствие `review.list` не роняет страницу.
  - Приёмка: `npm test`, `npm run typecheck`, `npm run check:fsd`.
  - _Type: ui_
  - _Requirements: 5.9, 7.1, 7.2, 7.6_
  - _Tests: mvp_

- [x] 13. Страница `review` на блоки (ui)
  - Файлы: `web/src/pages/review/index.ts` (`route.blocks = ["review.list", "rules.list", "evals.runs", "overview.kpi"]`), `web/src/pages/review/ReviewPage.vue`, `web/src/pages/review/ReviewPage.test.ts`.
  - Контракт: пути `reviews`, `rules`, `summary.evals`, `summary.workP90`, `summary.fixShare` читаются из блоков; `sources.ledger`/`sources.reviews` — из корня `sources`, который несёт `meta.shell` (подписан оболочкой всегда); разметка без изменений.
  - Владеющий тест: рендер из кадров; отсутствие `evals.runs` — пустое состояние ветки «evals».
  - Приёмка: `npm test`, `npm run typecheck`, `npm run check:fsd`.
  - _Type: ui_
  - _Requirements: 5.9, 7.1, 7.2, 7.6_
  - _Tests: mvp_

- [x] 14. Страница `evals` на блоки (ui)
  - Файлы: `web/src/pages/evals/index.ts` (`route.blocks = ["evals.runs", "evals.setup"]`), `web/src/pages/evals/EvalsPage.vue`, `web/src/pages/evals/EvalsPage.test.ts`.
  - Контракт: `allowRun` и `sources.evals` из `meta.shell`; `POST /api/eval-run` и `job`-кадры (`features/eval-run`) без изменений.
  - Владеющий тест: рендер из кадров; кнопка запуска зависит от `allowRun` из кадра `meta.shell`.
  - Приёмка: `npm test`, `npm run typecheck`, `npm run check:fsd`.
  - _Type: ui_
  - _Requirements: 5.9, 7.1, 7.2, 7.6_
  - _Tests: mvp_

- [x] 15. Страница `projects` на блоки (ui)
  - Файлы: `web/src/pages/projects/index.ts` (`route.blocks = ["projects.list", "overview.specs", "tasks.rows"]`), `web/src/pages/projects/ProjectsPage.vue`, `web/src/pages/projects/ProjectsPage.test.ts`.
  - Контракт: `summary.projects`, `summary.specs`, `summary.specsOnDisk.items`, `ledger` по репозиторию читаются из блоков; разметка без изменений.
  - Владеющий тест: рендер из кадров; без `tasks.rows` список строк репозитория пуст, страница не падает.
  - Приёмка: `npm test`, `npm run typecheck`, `npm run check:fsd`.
  - _Type: ui_
  - _Requirements: 5.9, 7.1, 7.2, 7.6_
  - _Tests: mvp_

- [x] 16. Страница `money` на блоки (ui)
  - Файлы: `web/src/pages/money/index.ts` (`route.blocks = ["overview.money", "overview.trend", "projects.list", "money.by-project", "tasks.rows"]`), `web/src/pages/money/MoneyPage.vue`, `web/src/pages/money/MoneyPage.test.ts`, `web/src/widgets/money-charts/*.vue` (только источник данных и пустые состояния).
  - Контракт: медленный `money.by-project` приходит позже остальных; страница показывает остальное сразу, а блок `spendByProject` — своё пустое состояние до кадра; `sources.pricing` читается из корня (`meta.shell`).
  - Владеющий тест: рендер из кадров; без `money.by-project` блок проектов показывает пустое состояние, остальная страница рисуется.
  - Приёмка: `npm test`, `npm run typecheck`, `npm run check:fsd`.
  - _Type: ui_
  - _Requirements: 5.9, 7.1, 7.2, 7.4, 7.6_
  - _Tests: mvp_

- [x] 17. Страницы `observability`, `agents`, `session`: `route.blocks = []` (ui)
  - Файлы: `web/src/pages/observability/index.ts`, `web/src/pages/agents/index.ts`, `web/src/pages/session/index.ts` (добавить `blocks: []` в `route`), тест `web/src/app/app.test.ts` (дополнение одним кейсом).
  - Контракт: страницы продолжают читать `/api/otel/query`, `/query_range`, `/config` (`otel-client.ts`, `useRangeQuery`, `usePolling`, `useGrafanaBase`) без изменений; их разметка, виджеты и тесты не меняются. Оболочка на этих маршрутах подписывает только `meta.shell` и не вызывает `loadAll()`.
  - Владеющий тест: на маршруте с `blocks: []` оболочка подписана на `meta.shell` и не загружает снимок.
  - Приёмка: `npm test`, `npm run typecheck`, `npm run check:fsd`.
  - _Type: ui_
  - _Requirements: 7.2, 7.7_
  - _Tests: mvp_

- [x] 18. Удаление REST-снимка (backend)
  - Файлы: удалить `harness/app/handlers/state.py`, `harness/app/payload.py` (`build_payload`, `_MEMO`, `_content_stamps`), `harness/views/sections.py`, `harness/app/service.py`, `harness/app/container.py` (при отсутствии читателей), `SnapshotBuilder.build` в `harness/views/state.py`; править `harness/app/server.py` (маршрут `/api/state`, `ROUTES`), `harness/app/cli.py` (`--dump-state` через `harness/app/blocks/dump.py`, `--sections` → `--blocks`), `harness/selftest/support.py`, тесты, затронутые удалением; добавить `tests/test_blocks_complete.py` («ровно 14 блоков», перечень идентификаторов из design); обновить golden через `tests/fixtures/refresh_golden.py`.
  - **`--dump-state` — одна форма (новая):** слияние `data` всех блоков реестра, собранных один раз в память, плюс `generatedAt` и `summary.generatedAt` = часы дампа (`--now`), плюс `warnings` — объединение предупреждений блоков. Не воспроизведение `/api/state`. `tests/test_state_parity.py` сравнивает дамп с обновлённым golden; расхождение со старым golden — **только** по списку: `revision` удалён; удалены `summary.sessions`, `summary.sync`, `summary.freshness`, `summary.tokens`, `summary.warnings`, верхний `overhead`; `warnings` сравнивается как множество. Любое иное расхождение — дефект блока, а не правка golden; список этой задачей не меняется (его правит аудит задачи 2).
  - Каждый оставленный символ из удаляемого набора назван в отчёте вместе с читателем (требование 8.2).
  - Владеющие тесты: `tests/test_state_parity.py` переведён на дамп блоков против обновлённого golden; `tests/test_blocks_complete.py`; тесты, проверявшие удаляемое поведение (`test_sections.py`, `test_state_service.py`, `test_snapshot.py`, части `test_http.py`), удаляются вместе с поведением.
  - Негативная проверка: `rg "build_payload|select_sections|SECTION_REGISTRY|without_lazy|_MEMO" harness tests` — пусто либо только тесты-свидетели из отчёта; GET `/api/state` отвечает 404; `/api/otel/*` и `/api/events` отвечают как раньше.
  - Гейт: глубокий (удаление публичного маршрута).
  - Приёмка: `py -3 -m unittest discover -s tests`, `py -3 serve.py --selftest`.
  - _Type: backend_
  - _Requirements: 1.4, 1.7, 8.1, 8.2, 8.5, 8.6, 9.3, 10.4_
  - _Tests: mvp_

- [x] 19. Удаление SSE-канала (backend)
  - Файлы: удалить `harness/app/handlers/events.py`, `harness/app/realtime/sse.py`, `harness/app/realtime/watcher.py` и `bus.py` (после проверки читателей: `job` идёт через `Hub.publish_job`; убрать `legacy_job_sink` из `Hub`/`BlockRuntime` и из вызова в `cli.py`; строка `evals.attach(runtime.hub.publish_job)` остаётся), сократить `harness/app/realtime/protocol.py` до `job_envelope`/`MAX_BYTES`; править `harness/app/server.py` и `harness/app/cli.py` (после задачи 18: `ROUTES`, снятие `watcher`/`bus` из `ServerContext`, если читателей нет); тесты `tests/test_realtime.py`, `tests/test_watcher.py`, `tests/test_bus.py`, `tests/test_jobs_events.py` и `EndpointTests` в `tests/test_ws.py` обновляются по затронутому поведению. `harness/app/handlers/otel.py` и маршруты `/api/otel/*` не затрагиваются.
  - Контракт: `GET /api/events` — 404; `job`-кадры по `/api/live` и `POST /api/eval-run` не затронуты; `/api/otel/query`, `/query_range`, `/config` и прокси работают как раньше.
  - Владеющие тесты: один тест на поведение «`/api/events` отвечает 404, `/api/otel/*` жив» в `tests/test_static_routes.py`; `job`-кадр доходит до сокета без шины в `tests/test_live_socket.py`; тесты удалённого поведения уходят вместе с ним.
  - Гейт: глубокий (удаление публичного маршрута).
  - Приёмка: `py -3 -m unittest discover -s tests`, `py -3 tests/test_layering.py`, `py -3 tests/test_module_budget.py`.
  - _Type: backend_
  - _Requirements: 8.3, 8.6, 10.1_
  - _Tests: mvp_

- [x] 20. Удаление клиентского пути «снимок + пулл» (ui)
  - Файлы: удалить `web/src/shared/api/state-client.ts`(+тест), `events.ts`(+тест), `web/src/features/realtime/`, `loadAll`/`refreshSections`/`forgetTags` в `store.ts`, ветку оболочки для маршрутов без поля `blocks` в `App.vue`; обновить `web/src/shared/api/index.ts`, `web/src/entities/app-state/index.ts` и их тесты. **Не удалять:** `otel-client.ts`, `useRangeQuery.ts`, `usePolling.ts`, виджеты `otel-*`.
  - Контракт: после удаления у каждой страницы есть `route.blocks`; `rg "fetchState|refreshSections|loadAll|openEventStream|useRealtime|/api/state|/api/events" web/src` пусто.
  - Владеющий тест: `web/src/app/app.test.ts` — оболочка не вызывает загрузку снимка ни на одном маршруте; тесты удалённых модулей удаляются вместе с ними.
  - Гейт: рутинный.
  - Приёмка: `npm test`, `npm run typecheck`, `npm run check:fsd`, `npm run build`.
  - _Type: ui_
  - _Requirements: 8.4_
  - _Tests: mvp_

- [x] 21. Документация и финальный поиск (docs)
  - Файлы: `README.md` (протокол `/api/live`, boot-блок, список остающегося REST включая `/api/otel/*`, `--dump-state --blocks`), докстринги и комментарии с упоминанием `/api/state`/SSE, `.opencode/specs/live-dashboard/design.md` (строка итога аудита нечитаемых ключей, если не записана задачей 2).
  - Контракт: финальный поиск `rg "build_payload|select_sections|SECTION_REGISTRY|without_lazy|fetchState|refreshSections|loadAll|openEventStream|/api/state|/api/events"` даёт только документацию-свидетель, перечисленную в отчёте; прогон `tests/test_live_numbers.py` — последний приёмочный.
  - Приёмка: `py -3 -m unittest tests.test_live_numbers`, `py -3 -m unittest discover -s tests`, `npm test`.
  - _Type: docs_
  - _Requirements: 8.6, 8.7, 9.1, 9.2, 9.3, 9.4_
  - _Tests: mvp_

## Notes

- **Гейты.** Глубокий диф-гейт на Claude-модели — задачи 1, 4, 18, 19 (публичный протокол, конкурентность, удаление публичных маршрутов). Остальные — рутинный; решение принимается до диспетча, а не после первого прохода.
- **Таймбокс.** 90 минут от диспетча до первого гейта на задачу. Задачи 1 и 2 — самые крупные: если за 25 минут нет коммита, кондуктор читает worktree и либо передаёт недостающий факт новым брифом, либо делает часть сам. Раунд исправления — свежий диспетч, не `-Continue`.
- **Параллельность.** Волна 0 — три исполнителя на непересекающихся поддеревьях (`blocks/{store,revision,scheduler,hub}`, `realtime/live_protocol.py`, `handlers/live.py`, `ws.py`, `server.py` ↔ `blocks/{descriptor,registry,reads,guarded,derived,collectors}`, `inline.py`, `handlers/static.py`, `index.html` ↔ `web/src`). Общий файл один: пустой `harness/app/blocks/__init__.py` создаёт задача 1. Волна 3 — пять серверных задач, каждая правит свой модуль сборщиков и свой тест (заглушки созданы задачей 2, `registry.py` не правится). Волна 4 — семь UI-задач в каталогах своих страниц; общих файлов нет, кроме `web/src/app/app.test.ts` у задачи 17. `19` после `18` (общие `server.py`, `cli.py`).
- **Контракт в брифе дословно.** Ключи кадров, имена полей дескриптора, лимиты и таблицы «Реестр блоков», «Чтения», `DERIVED` и «`ws.py`: расширение» копируются в бриф без пересказа.
- **Известные риски, названные заранее.** (а) `ws.py` сегодня вызывает `settimeout` из читающего потока, а файл на пределе бюджета — решение «запись через `dup`, без правки существующих кейсов» зафиксировано в design; (б) GIL: сборщики на Python делят интерпретатор с писателем сокета — числа проверяет `tests/test_live_numbers.py`; (в) `money.by-project` читает `sessions` (7,2 с) — медленная полоса не должна влиять на `overview.*`.
- **Последующая спека (не эта).** Серверный PromQL и блоки `obs.*`; до неё страницы Observability, Agents и Session читают `/api/otel/*`, а задачи 18–20 эти маршруты и клиентский otel-код не трогают.
- **Предупреждения оболочки.** Баннер показывает предупреждения блоков открытой страницы, а не всех источников (следствие «нет снимка»); на фикстуре объединение предупреждений всех блоков равно прежнему списку как множество — это проверяет `tests/test_blocks_overview.py`.
- **Закрытие.** `tasks.md` — источник истины: `[~]` при диспетче, `[x]` только после слияния и снятия worktree.

- Converge 2026-11-28: CONVERGED, 0 gaps (range base..master, spec-converge on Flash).
