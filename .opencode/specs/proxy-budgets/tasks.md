# Implementation Plan: proxy-budgets

Mode: stabilize

_Tests: mvp_

## Overview

Четыре волны. Волна 0 — фундамент: конфиг прокси с полосами (1), события журнала (2), `fx-config.py` (3) и запуск прокси как сервиса (4). Волна 1 — сторож с тестовыми параметрами и подкомандой `orca-orch.ps1 timeout` (5) и маршрут моделей через прокси (6). Волна 2 — документация (7). Волна 3 — ключи полос: развести секреты, выдать ключи идемпотентно, доказать подлинность и только потом включить маршрут (8). Волна 4 — потолок `plusvibe-daily-cap` на вызове `spec` (9): guard проверяет резолвленный id, а не аргумент (измерено 02.12.2026).

Порядок обязателен: конфиг (1) до `fx-config.py` (3), потому что скрипт пишет именно в этот файл, и до скрипта запуска (4), потому что он поднимает прокси с этим конфигом; `fx-config.py` (3) до сторожа (5), потому что сторож его запускает по суточному триггеру и держит в нём рублёвые цены; конфиг (1) до маршрута (6), потому что модели переводятся на прокси только тогда, когда он отвечает на запросы; маршрут (6) и прокси (4) до ключей (8), потому что активация конфига задачи 6 на живом прокси без proven-ключей кладёт все платные линии (замерено 01.12.2026).

Базовая ветка: `work/specs`. Тексты спеки коммитятся на ветке спеки, реализация — по задачам из `work/specs`.

## Tasks

- [x] 1. Конфиг LiteLLM: три полосы, период `1d`, USD-цены и бюджеты, виртуальные ключи
  - Файлы: `.opencode/specs/proxy-budgets/litellm.config.yaml` (новый, копия для ревью в папке спеки), `C:\Users\alex4\.config\opencode\scripts\litellm.config.yaml` (новый, рабочий конфиг вне git), `C:\Users\alex4\.config\opencode\secrets\litellm-deep.key`, `C:\Users\alex4\.config\opencode\secrets\litellm-flash.key`, `C:\Users\alex4\.config\opencode\secrets\litellm-bots.key` (новые, вне git).
  - Три полосы: `pv-deep` (модели `openai/claude-sonnet-5.5` **и** `openai/claude-opus-5.5`, `input_cost_per_token`/`output_cost_per_token` USD, `api_key = os.environ/LITELLM_DEEP_KEY` = ключ провайдера PlusVibe, `api_base = https://plusvibeapi.ru/v1`), `pv-flash` (`openai/deepseek-v4.1-flash-1017`), `bots` (`deepseek/deepseek-flash`, `api_base` DeepSeek); три элемента `budget` с `max_budget` (120 ₽ / 180 ₽ / `BOTS_MAX_BUDGET_RUB` = 20 ₽, переведённые в USD **без запаса**) и **обязательным** `budget_duration: "1d"`.
  - Ключ полосы — виртуальный ключ LiteLLM (`/key/generate` с `budget_id` и `models`), отличный от ключа провайдера; `database_url` (`sqlite:///<state>/litellm.db`) обязателен, иначе бюджетам негде жить. Каждый ключ пишется в `secrets/litellm-<lane>.key`.
  - Схему ключей LiteLLM (`budget` верхнего уровня vs `litellm_settings`, формат `/key/generate`) сверять по документации установленной версии; при расхождении — правка конфига, не смена семантики.
  - Приёмка: конфиг грузится установленной версией LiteLLM без ошибок (`python -c "import yaml; yaml.safe_load(open(...))"` и старт без ошибки конфигурации); у **каждой** полосы есть `budget_duration: "1d"`; `max_budget` полос соответствует 120 ₽ / 180 ₽ / 20 ₽ по текущему курсу (допуск 1 %); `pv-deep` + `pv-flash` = 300 ₽ в рублях; в `pv-deep` есть обе модели Sonnet и Opus; пробный запрос ключом `pv-flash` при `max_budget: 0.000001` возвращает HTTP `429` и оставляет в `state/litellm.log` строку с полосой, моделью, `spend` и `max_budget`, а бюджет `pv-deep` при этом не меняется.
  - _Type: backend_
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 3.1, 3.2, 3.3, 3.4, 3.5, 4.1, 4.3, 4.4, 4.5, 4.8_
  - _Tests: mvp_

- [x] 2. Журнал: два новых вида события — `killed` и `fx-refresh`
  - Файлы: `tests/test_harness_db.py`.
  - Использует существующий `append_event(conn, kind, task_key, payload)` (`harness/journal_writer/tables.py:169`) и существующий CLI `scripts/harness-db.py event --kind K [--task KEY] [--payload-json JSON]` (`scripts/harness-db.py:42`). **Кода в `harness/**` не меняется**, новых столбцов и таблиц нет.
  - Тест вызывает CLI дважды — `--kind killed` и `--kind fx-refresh` — и читает строки обратно из `events`, сверяя `task_key` и `payload` (`reason`, `threshold`, `dispatch` для `killed`; `date`, `rate`, `effectiveRate` для `fx-refresh`).
  - Приёмка: `py -3 -m pytest tests/test_harness_db.py` зелёный; оба события читаются обратно с валидным JSON; `PRAGMA table_info(events)` не изменился.
  - _Type: backend_
  - _Requirements: 6.3, 9.1, 9.2, 9.5_
  - _Tests: mvp_

- [x] 3. `fx-config.py`: RUB → USD для цен и бюджетов, источник цен — лента `/v1/usage`
  - Файлы: `scripts/fx-config.py` (новый), `tests/test_fx_config.py` (новый). Цель записи — `C:\Users\alex4\.config\opencode\scripts\litellm.config.yaml` (данные, не diff; создан задачей 1), отметка `C:\Users\alex4\.config\opencode\state\fx-config.json` (создаётся при первом успешном прогоне; поля `lastRunAt`, `lastErrorAt`, `rubPrice.<model>.in|out`).
  - Курс ЦБ РФ: `https://www.cbr.ru/scripts/XML_daily.asp`, RUB за 1 USD. Рублёвые цены: `GET https://plusvibeapi.ru/v1/usage?from=..&to=..&limit=1000` с `Authorization: Bearer <plusvibe.key>`, окно 30 дней; `rub_per_1m = priceRub / (promptTokens + completionTokens + cacheReadTokens) * 1e6` по медиане строк модели (совпадение по `model` или `requestedModel`); `in` и `out` получают одну ставку, и это пишется в `payload.warnings`.
  - Пишет в конфиг прокси и `input_cost_per_token`/`output_cost_per_token`, и `max_budget` каждой полосы: цена — `rub_per_1m / rate / 1e6 * 1.03`, бюджет — `rub_per_day / rate` (**без** запаса и **без** деления на 1e6). Модель без строк в ленте — прежняя цена из отметки, цена `0` запрещена.
  - Пишет событие в журнал через CLI `scripts/harness-db.py event --kind fx-refresh --task harness-dashboard/proxy-budgets --payload-json '{"date":..,"rate":..,"effectiveRate":..}'`; при недоступном ЦБ — то же событие с `payload.error` не чаще раза в час (`lastErrorAt`), конфиг не тронут, `lastRunAt` не двигается.
  - Принимает `--config <path>` и `--state <path>`, чтобы тест не трогал живой конфиг (N6).
  - Приёмка: `py -3 -m pytest tests/test_fx_config.py` зелёный — запас 1,03 **есть** в `convert_price` и **отсутствует** в `convert_budget`; бюджеты без деления на 1e6; модель без строк ленты → прежняя цена и `payload.warnings`; ЦБ недоступен → конфиг байт-в-байт прежний, `lastRunAt` не изменён, в `events` строка `fx-refresh` с `payload.error`, а второй отказ в тот же час новой строки не даёт; при успехе `mtime` конфига меняется только если значения реально изменились.
  - _Type: backend_
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 3.3, 9.5_
  - _Tests: mvp_

- [x] 4. Запуск прокси как сервиса: `litellm-run.ps1` и журнал `state/litellm.log`
  - Файлы: `C:\Users\alex4\.config\opencode\scripts\litellm-run.ps1` (новый, вне git), `.opencode/specs/proxy-budgets/producer-litellm-run.ps1` (копия для ревью).
  - `start` запускает `litellm --config <litellm.config.yaml> --port 4000`, перенаправляет stdout и stderr в `C:\Users\alex4\.config\opencode\state\litellm.log`, пишет pid в `state/litellm.pid`; `stop` гасит процесс по pid; `status` печатает JSON `{"port":4000,"pid":<pid>,"healthy":true|false,"config":"<путь>"}` и выходит с кодом 1 при `healthy:false`.
  - Ключи `LITELLM_DEEP_KEY`/`LITELLM_FLASH_KEY`/`LITELLM_BOTS_KEY` загружаются из `secrets/litellm-<lane>.key` в окружение процесса до старта; конфиг секретов не содержит.
  - Здоровье — `GET http://127.0.0.1:4000/health/liveliness` (200), без обращения к модели.
  - Приёмка: `powershell -NoProfile -File litellm-run.ps1 start` поднимает процесс, `status` отвечает `healthy:true`, `state/litellm.log` существует и растёт при запросе; `stop` гасит процесс, повторный `status` — `healthy:false` и код 1; при отсутствии конфига `start` пишет причину в `state/litellm.log` и выходит с кодом 1. Контейнеры Docker не трогаются.
  - _Type: backend_
  - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5_
  - _Tests: mvp_

- [x] 5. Сторож: тестовые параметры, убийство по лаунчеру, подкоманда `orca-orch.ps1 timeout`, суточный триггер FX
  - Файлы: `C:\Users\alex4\.config\opencode\scripts\harness-watchdog.ps1` (рабочий, вне git), `C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1` (рабочий, вне git — новая подкоманда `timeout` и её ключ в `switch ($Command)` рядом с `reconcile`, `:4738`), `.opencode/specs/proxy-budgets/producer-watchdog.ps1` (копия изменённого блока для ревью), `tests/test_watchdog_thresholds.py` (новый).
  - Параметры `-StatePath`, `-CfgPath`, `-DbPath`, `-DispatchRoot`, `-FxStatePath`, `-LogPath`, `-Now` (`harness-watchdog.ps1:18-28`); значения по умолчанию — прежние. `-DryRun` печатает решения и ничего не пишет (лог — только в `-LogPath`); `-DryRun` **не** запускает `fx-config.py`; запуск — отдельный `-FxRun`.
  - `Test-DispatchOverBudget($Dispatch, $Sessions, $Now)` — 40 мин / 60 ходов / 5 000 000 токенов, локальный кодер (`runtime = "local"`) — 25 мин, первый из. Ходы и токены — из таблицы `sessions` по `dispatch_id` (`harness/journal_writer/schema.py:81-83`): `turns` и сумма `tokens_in + tokens_out + cache_read + cache_write`. Нет строки `sessions` или БД недоступна → пороги `turns`/`tokens` пропускаются, остаются минуты.
  - `Stop-Dispatch($Dispatch, $TaskKey, $Reason, $Threshold)` убивает по лаунчеру: `launcher = "terminal"` → `orca terminal close --terminal <handle>` + маркер `exit-<dispatch>.txt = 137` в каталоге диспатча; `launcher = "worker"` → `orca orchestration worker-stop --dispatch <orcaDispatchId>`; отказ Orca → `payload.killError`, шаги ниже всё равно выполняются. Затем ровно два запроса к журналу: `scripts/harness-db.py event --kind killed ...` и `scripts/harness-db.py dispatch --id ... --status timeout --finished-at <ISO>`, и один вызов `orca-orch.ps1 timeout -Task <key> -Dispatch <id>` (не запись `orca-orch.json` напрямую).
  - Подкоманда `orca-orch.ps1 timeout -Task <key> -Dispatch <id>` под `Enter-StateLock`/`Update-State` ставит диспатчу `status = "timeout"` и `finishedAt`, печатает изменённую запись, отвечает `unknown-dispatch` на неизвестный id.
  - `$DoneStatuses` (`harness-watchdog.ps1:30`) получает `timeout`.
  - `Invoke-FxRefresh($Now)` — читает `state/fx-config.json`, и если файла нет или `now - lastRunAt >= 24h`, запускает `py -3 E:\my-projects\harness-dashboard\scripts\fx-config.py`; вызывается один раз за прогон, после `reconcile`. Логирует `fx: refresh` / `fx: fresh`.
  - Приёмка: `py -3 -m pytest tests/test_watchdog_thresholds.py` зелёный — тест подкладывает `-StatePath`/`-DbPath`/`-FxStatePath`/`-Now` и вызывает `powershell -NoProfile -File <harness-watchdog.ps1> -DryRun` на границах `40 / 60 / 5000000` и `25`, проверяет JSON-решение `{reason, threshold, action}`; ниже порога решения нет; на несуществующем `-DbPath` решение по минутам; `-DryRun` не убивает процессов, не пишет БД и не запускает `fx-config.py`; свежий `lastRunAt` даёт `fx: fresh`, старше 24 ч — `fx: refresh`. Интеграционно: `orca-orch.ps1 timeout` на тестовой записи состояния даёт `status = "timeout"`, а `orca-orch.ps1 status` больше не считает этот диспатч `running`.
  - _Type: backend_
  - _Requirements: 2.4, 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 9.1, 9.2, 9.3, 9.7_
  - _Tests: mvp_

- [x] 6. Маршрут моделей через прокси: `orca-orch.ps1 route`, перевод моделей в `opencode.jsonc`, тест отказа
  - Файлы: `C:\Users\alex4\.config\opencode\opencode.jsonc` (глобальный, вне git — правка с бэкапом `opencode.jsonc.bak-proxy-budgets-<yyyyMMdd-HHmm>`), `C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1` (рабочий, вне git — функция маршрута и подкоманда `route`), `tests/test_routing.py` (новый), `tests/test_providers_config.py` (новый).
  - Три провайдера `litellm-deep`, `litellm-flash`, `litellm-bots` (`npm: @ai-sdk/openai-compatible`, `baseURL: http://127.0.0.1:4000/v1`, ключи через `{file:~/.config/opencode/secrets/litellm-<lane>.key}`); `modelRouting: { "paid": "proxy" }` в корне конфига.
  - **Здесь же выполняется перевод моделей:** каждая строка `model`/`*_model`, называвшая `plusvibe/*` или `deepseek/*`, переписывается на соответствующий провайдер прокси (`litellm-deep` для Sonnet/Opus, `litellm-flash` для `deepseek-v4.1-flash-1017`, `litellm-bots` для `deepseek-flash`); `opencode-go/*` остаётся прямым; провайдеры `plusvibe` и `deepseek` остаются **объявленными** и без ссылок.
  - `orca-orch.ps1 route -Model <id>`: читает `modelRouting.paid` (перекрывается `ORCA_ORCH_MODEL_ROUTING`), печатает `{"in","out","lane","routing"}`; та же функция применяется в `Set-WorktreeModel` (`:2096`), в пути `-Launcher worker` (`:2286`) и в `--model` терминального лаунчера (`:2344`).
  - Приёмка: `node C:\Users\alex4\.config\opencode\scripts\config-check.js` код 0; `tests/test_providers_config.py` зелёный — три провайдера объявлены, у каждого свой ключ и `baseURL`, ни одной `plusvibe/*`/`deepseek/*` строки в `model`/`*_model` не осталось, `opencode-go/*` сохранены, `modelRouting.paid` присутствует; `tests/test_routing.py` зелёный **без сети** — при `proxy` пара «модель → полоса» совпадает с таблицей Requirement 4, при `direct` `out` равен `in`, провайдер `plusvibe` объявлен с `baseURL https://plusvibeapi.ru/v1`, а `Assert-PlusVibeBudget` отказывает с `plusvibe-daily-cap` при превышении счётчика.
  - _Type: backend_
  - _Requirements: 1.1, 1.6, 3.6, 3.7, 3.8, 4.2, 4.6, 4.7, 4.8_
  - _Tests: mvp_

- [x] 7. Статус `timeout` у читателей и документация: путь отказа, вторая линия, наблюдение за сторожем
  - Файлы: `README.md`, `harness/views/agents.py` (`FAILED_STATUSES`, `:70`) и `harness/views/kiro.py` (`FAILED_STATUSES`, `:65`) — если `timeout` должен считаться проваленным, решение и его обоснование фиксируются в README; `tests/test_terminal_statuses.py` (новый).
  - Приёмка: `py -3 -m pytest tests/test_terminal_statuses.py` зелёный — `timeout` есть в `$DoneStatuses` (`harness-watchdog.ps1:30`) и в общем литерале статусов борда (`harness/views/agents.py:70` и `harness/views/kiro.py:65` для падений: `timeout` — падение, а не успех, и `tests/test_terminal_statuses.py` это фиксирует); в README есть раздел с путём отказа (`modelRouting.paid = "direct"` + `plusvibe-daily-cap`), порогами сторожа, командой чтения `killed`/`fx-refresh` (`scripts/harness-db.py query`) и фразой, что `mtime` — вспомогательный признак, а доказательство — строка `fx-refresh`; нет противоречий с Non-Goals (opencode-go и аудио RouterAI не проксируются).
  - _Type: docs_
  - _Requirements: 1.5, 2.5, 3.6, 6.5, 9.4, 9.5, 9.6, 8.1, 8.2, 8.3, 8.4_
  - _Tests: mvp_

- [x] 8. Ключи полос: развести секреты, выдать ключи идемпотентно, доказать подлинность — и включить маршрут **последним** шагом
  - Файлы: `C:\Users\alex4\.config\opencode\scripts\litellm-run.ps1` (рабочий, вне git — источник `LITELLM_*_KEY`), `.opencode/specs/proxy-budgets/producer-litellm-run.ps1` (копия для ревью, обновляется тем же содержимым), `C:\Users\alex4\.config\opencode\secrets\deepseek.key` (новый, вне git — ключ провайдера DeepSeek, снятый из хранилища `opencode auth`), `tests/test_lane_keys.py` (новый), `.opencode/specs/proxy-budgets/lane-key-proof.md` (новый — отчёт с командами и дословным выводом), `C:\Users\alex4\.config\opencode\opencode.jsonc` (активация маршрута задачи 6 — только последним шагом, с бэкапом `opencode.jsonc.bak-proxy-budgets-<yyyyMMdd-HHmm>`).
  - **Измерено 01.12.2026 (факт, отчёт кондуктора; вывод и имя бэкапа — оттуда).** С переписанным конфигом (`opencode.jsonc` из задачи 6) и живым прокси (`status` — `healthy:true`) первый же платный вызов упал: `litellm.AuthenticationError: Отсутствует или неверный API-ключ. LiteLLM: model group 'claude-sonnet-5.5' failed … No fallback was attempted.` Конфиг откатили на `opencode.jsonc.bak-proxy-budgets-20261201-2109`. Причина — **вывод из кода** (`file:line` ниже), а не из текста ошибки: `litellm-run.ps1:67-70` берёт `LITELLM_DEEP_KEY`/`LITELLM_FLASH_KEY`/`LITELLM_BOTS_KEY` из `secrets/litellm-<lane>.key`, то есть кладёт в окружение прокси **виртуальные** ключи LiteLLM (это записано самим скриптом, `litellm-run.ps1:31-36`), а конфиг прокси читает те же переменные как ключ **провайдера** для апстрима (`litellm.config.yaml:54,66,78,90`; долг записан там же, `:39-47`; `design.md:71` требует именно провайдерский ключ). Русский текст ошибки принадлежит апстриму (PlusVibe), а не прокси: с выводом это согласуется, но само по себе его не доказывает — какой из двух дефектов даёт отказ, решает пункт (2) ниже, и отчёт обязан назвать его явно. Вторая половина: файлы `secrets/litellm-<lane>.key` существуют (`sk-…`, 25 символов), но их подлинность и привязка к бюджету ни разу не проверены, а генерирующего шага нет ни в одной приёмке — `--reissue-keys` в задаче 1 написан, но в критерии не входил.
  - **Развести два секрета, и только так:** ключ провайдера идёт в окружение прокси — `LITELLM_DEEP_KEY` и `LITELLM_FLASH_KEY` из `secrets/plusvibe.key`, `LITELLM_BOTS_KEY` из `secrets/deepseek.key` (снимается один раз из хранилища `opencode auth`, запись `deepseek.key`; файл вне git), `LITELLM_MASTER_KEY` из `secrets/litellm-master.key` — как сейчас; виртуальный ключ полосы `secrets/litellm-<lane>.key` читает только клиент (`opencode.jsonc`, `{file:...}`) и в окружение прокси он не попадает.
  - **Выдача идемпотентна.** `py -3 scripts/litellm-budget-sync.py --reissue-keys` (машинерия уже есть: `/key/generate` с `key_alias = lane-<budget_id>`, `budget_id` и `models` полосы, плюс `/key/list`, `/key/delete`, `/key/info` — `scripts/litellm-budget-sync.py:307-341`, `:449-489`; офлайн-идемпотентность уже покрыта `tests/test_litellm_budget_sync.py:379-416`) выдаёт отсутствующий ключ, пишет его в `secrets/litellm-<lane>.key` и читает назад. Второй прогон печатает `kept` для всех трёх полос, под `key_alias` остаётся **один** ключ на полосу, файлы не перезаписываются. Ни один ключ не попадает в git.
  - **Пять доказательств на живой прокси, дословно в `lane-key-proof.md`:** (1) `POST /key/info` по sha256 каждого ключа возвращает `budget_id` своей полосы, `models`, равные моделям полосы в конфиге (`pv-deep`: `claude-sonnet-5.5`, `claude-opus-5.5`; `pv-flash`: `deepseek-v4.1-flash-1017`; `bots`: `deepseek-flash`), и `status: active`; (2) реальный вызов `/v1/chat/completions` этим ключом с `max_tokens: 1` на модель своей полосы отвечает HTTP `200` — единственное доказательство, что принят и виртуальный ключ, и ключ провайдера апстримом, и именно этот пункт называет, какой из двух секретов был виноват в отказе 01.12.2026; (3) `spend` вырос у бюджета **той** полосы, чьим ключом звали, и не изменился у двух других (`/budget/info`); (4) отказ: одноразовый ключ `lane-pb-cap-<ts>` с `max_budget: 1e-6` даёт HTTP `429` и строку `PB budget refusal lane=… model=… spend=… max_budget=… status=429` в `state/litellm.log`, после чего одноразовый ключ и его бюджет удалены, а `max_budget` трёх полос не тронуты; (5) `max_budget` и `budget_duration` каждого бюджета из `/budget/info` совпадают с полосами конфига, у всех трёх `budget_duration: "1d"`.
  - **Порядок — приёмочный критерий, а не примечание.** Замена моделей в `opencode.jsonc` на провайдеров прокси (работа задачи 6) применяется **только после** того, как пункты 1–5 зелёные в этом же прогоне; красный пункт → конфиг остаётся прежним, задача отчитывается отказом и называет пункт. Обратный порядок измерен сегодня: с переписанным конфигом и нерабочим ключом встал **каждый** платный агент, и конфиг откатывали вручную. Бэкап снимается перед активацией, команда отката — в отчёте.
  - Приёмка: `py -3 -m pytest tests/test_lane_keys.py` зелёный **без прокси и без сети** — инвариант «два секрета не склеиваются снова»: `LITELLM_DEEP_KEY` и `LITELLM_FLASH_KEY` читаются из `secrets/plusvibe.key`, `LITELLM_BOTS_KEY` — из `secrets/deepseek.key`, и ни один `LITELLM_*_KEY` не берётся из `litellm-<lane>.key`; в `litellm.config.yaml` у каждой полосы `api_key` — `os.environ/LITELLM_<LANE>_KEY`; в `opencode.jsonc` провайдер `litellm-<lane>` читает `{file:~/.config/opencode/secrets/litellm-<lane>.key}`; тест не дублирует офлайн-идемпотентность `--reissue-keys` — она уже у `tests/test_litellm_budget_sync.py`. Живая часть доказана `lane-key-proof.md`: пять пунктов с дословным выводом, три `kept` на втором прогоне, `node C:\Users\alex4\.config\opencode\scripts\config-check.js` код 0 после активации и строка о том, что активация была последним шагом.
  - _Type: backend_
  - _Requirements: 1.3, 1.4, 3.3, 3.5, 3.7, 4.1, 4.3, 4.4, 4.5, 5.4_
  - _Tests: mvp_

- [x] 9. Потолок PlusVibe на вызове `spec`: guard проверяет **резолвленный** id, а не аргумент
  - Файлы: `C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1` (живой, **вне git** — функция `Invoke-Spec`), `.opencode/specs/proxy-budgets/producer-route.ps1` (копия для ревью: блок `call-site: spec budget guard` и шапка, где этот путь назван непокрытым), `tests/test_routing.py` (перечни `CALL_SITES` и `GUARDS`, абзац о непокрытом пути), `tests/test_spec_cap_order.py` (новый).
  - **Дыра, которую закрывает задача (измерено 02.12.2026; факт, `file:line` живого файла).** `Invoke-Spec` начинается на `:4040`; `Assert-PlusVibeBudget ([string]$Model)` стоит на `:4161` — **до** ветки opencode; сама ветка (`:4197-4218`) присваивает `$modelId` на `:4198-4200`: пустой id становится `plusvibe/deepseek-v4.1-flash-1017`, беспрефиксный получает `plusvibe/`. `Assert-PlusVibeBudget` выходит первой строкой на всём, что не начинается с `plusvibe/` (`:2049`: `if (-not $ModelId -or $ModelId -notmatch '^plusvibe/') { return }`). Следствие: вызов `spec` без `-Model` или с `-Model deepseek-v4.1-flash-1017` уходит в PlusVibe, ни разу не проверив суточный потолок, — на самом дорогом вызове харнесса. Это тот же класс, что закрывает вся спека, и он же записан долгом в шапке `producer-route.ps1` («closing that is a follow-up, not part of this round») и в `tests/test_routing.py:38-44`. `Invoke-Start` этого класса не имеет — он проверяет и сырой аргумент (`:3313`), и резолвленный `$effectiveModel` (`:3361`).
  - Шаг 1. Резолв раньше проверки. `$modelId` ветки, которая может дать платный вызов (сегодня — ветка opencode), вычисляется **до** `Assert-PlusVibeBudget`, и guard получает `$modelId`, а не `$Model`. Guard стоит после резолва и **до любого побочного эффекта** ветки (создания `$DispatchRoot` и записи `$briefFile`): отказ по потолку не оставляет файл брифа, которого никто не прочтёт. Проверка на сырой `$Model` может остаться дополнительной, но единственной быть не может. Ветка Kiro платной линии PlusVibe не даёт (`claude-sonnet-4.5` — модель Kiro), поэтому её guard не касается: `Assert-PlusVibeBudget` сам пропускает не-`plusvibe/*`.
  - Шаг 2. Копия для ревью. `producer-route.ps1` — единственное свидетельство в git: живой скрипт лежит вне репозитория и в diff-гейт не попадает (то же соглашение, что в задаче 6, и там же оно уже применено к этому самому вызову). Блок `call-site: spec budget guard` (`producer-route.ps1:401-409`) переписывается на новый регион: он обязан начинаться **не позже** строки, где ветка присваивает `$modelId`, и содержать guard **после** присваивания. Строка-ориентир и утверждение в `CALL_SITES` (`tests/test_routing.py:92-99`) обновляются вместе с блоком; абзац шапки, называющий этот путь непокрытым, и абзац `tests/test_routing.py:38-44` переписываются на «покрыт, порядок проверяется».
  - Шаг 3. `GUARDS` (`tests/test_routing.py:105-109`) получает пару для `spec`: привязка — строки резолва (`$modelId = $Model` и префиксация `plusvibe/`), guard — вызов с `$modelId`. Тогда `test_a_guard_receives_the_id_it_exists_to_check` читает и этот путь как последовательность, а не как набор строк. `UNQUOTED_CALL` не расширяется: если правка добавляет второй вызов guard, он обязан попасть внутрь цитируемого блока, иначе `test_no_call_site_is_left_out_of_the_copy` назовёт его.
  - Шаг 4. Новый тест `tests/test_spec_cap_order.py` — **плоский скрипт**: `py -3 tests/test_spec_cap_order.py`, без импорта `pytest` (на этой машине тесты спеки запускаются так; `py -3 -c "import pytest"` печатает `9.2.0`, но зависимость от него не нужна и не заводится). Проверяет **копию**, а не живой файл, чтобы прогон не зависел от машины: (а) в блоке `call-site: spec budget guard` guard получает не `[string]$Model`; (б) дефолт `plusvibe/deepseek-v4.1-flash-1017` и префиксация `plusvibe/` стоят в блоке **выше** guard; (в) guard не ниже записи `$briefFile`. Сегодняшний текст копии валит (а) и (б) — это и есть «падает на текущем порядке». Сверку копии с живым скриптом тест не дублирует: она уже у `tests/test_routing.py`.
  - Приёмка: `py -3 tests/test_spec_cap_order.py` — код 0 после правки и код 1 на прежнем тексте, оба прогона дословно в отчёте; `py -3 -m pytest tests/test_routing.py -q` зелёный (сейчас `38 tests collected`, 38 passed после правки); `node ~/.config/opencode/scripts/config-check.js` не требуется — конфиг не правится. Живая проверка отказа: `orca-orch.ps1 spec -Brief <одна строка> -Runtime opencode -Model '' -Spec .opencode/specs/proxy-budgets/tasks.md` при `ORCA_ORCH_PLUSVIBE_DAILY_RUB=0.01` отвечает `plusvibe-daily-cap` и **не доходит до модели** (ответ дословно в отчёте; трат нет — guard отказывает до вызова).
  - **Свидетельство вне git.** Правка живого `orca-orch.ps1` не попадает ни в один `git diff` и не будет видна diff-гейту. Свидетельство — копия в папке спеки плюс тест дрейфа, как в задаче 6; в отчёте это пишется прямо, чтобы гейт не искал diff там, где его нет.
  - Не делать: второй guard «на всякий случай» с другим id, правку `Assert-PlusVibeBudget` (порог, счётчик и голос отказа не меняются), правку `route`, полос, `Invoke-Gate` и `Invoke-Start` (их порядок уже верен), любые `-Force`-обходы.
  - _Requirements: 3.4, 3.8, 3.9_
  - _Type: backend_
  - _Tests: mvp_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1", "2", "3", "4"], "dependsOn": [] },
    { "id": 1, "tasks": ["5", "6"], "dependsOn": [0, "coverage-label-producer"] },
    { "id": 2, "tasks": ["7"], "dependsOn": [1] },
    { "id": 3, "tasks": ["8"], "dependsOn": [0, 1, 2] },
    { "id": 4, "tasks": ["9"], "dependsOn": [1] }
  ],
  "after": {
    "3": ["1"],
    "4": ["1"],
    "5": ["3"],
    "6": ["1"],
    "7": ["5", "6"],
    "9": ["6"]
  },
  "specDependsOn": {
    "6": ["coverage-label-producer"]
  }
}
```

Волна 0: конфиг полос (1), события журнала (2), `fx-config.py` (3) и скрипт запуска прокси (4) — четыре независимых набора файлов, параллельно. Рёбра внутри волны: `3 after 1` — `fx-config.py` пишет в файл, который создаёт задача 1; `4 after 1` — `litellm-run.ps1` поднимает прокси именно с этим конфигом.
Волна 1: сторож (5) после `fx-config.py` (3) — он его запускает; маршрут (6) после конфига (1) — прокси должен отвечать на запросы, прежде чем на него переводятся модели. Задачи 5 и 6 правят **разные** файлы (`orca-orch.ps1` правит только задача 5; задачу 6 ведёт на `opencode.jsonc`) и идут параллельно — пересечения по файлам у них нет, только общий контракт `route`, который пишет задача 6.
Волна 2: документация (7) описывает итог всех предыдущих.
Волна 3: ключи (8) — одна задача, потому что её работа не пересекается ни с одной другой по файлам, но зависит от всех: без конфига (1) нечего выдавать, без `litellm-run.ps1` (4) некуда развести секреты, без провайдеров прокси из (6) нечего активировать, а без (7) нечего документировать. Задача 8 правит `litellm-run.ps1` (файл задачи 4) и `opencode.jsonc` (файл задачи 6) — поэтому она идёт последней волной, а не параллельно с ними: пересечение по файлам в одной волне недопустимо.
Волна 4: потолок на вызове `spec` (9) — отдельная волна, потому что задача правит копию и тест маршрута (`producer-route.ps1`, `tests/test_routing.py`), то есть **файлы задачи 6**, и `after: {"9": ["6"]}` повторяет это ребро. Ни с одной задачей волн 2-3 она по файлам не пересекается, поэтому ждёт только маршрут. Дыра измерена 02.12.2026 (guard на `:4161` стоит до резолва id на `:4198-4200`) и записана долгом в шапке копии задачи 6 — эта волна долг закрывает.

`dependsOn` волны 1 называет спеку `coverage-label-producer` целиком (`dependsOn` — валидный JSON-массив и ничего больше, поэтому в нём не может стоять `spec:task`). Задачный уровень несёт отдельный ключ `specDependsOn`: ограничение висит **на одной задаче** (`6`, которая правит общий глобальный `opencode.jsonc`). Кондуктор читает оба: волновой `dependsOn` держит порядок волны, а `specDependsOn` говорит, какую задачу какая спека блокирует; задача 5 от `coverage-label-producer` не зависит.

### Специи-зависимости

Пересечение файлов проверено `git grep` по всем `.opencode/specs/**` на ветке `work/specs`:

- **`harness-watchdog.ps1`** — упоминают только `proxy-budgets/design.md` и `proxy-budgets/tasks.md`. Других спек, которые правят этот файл, сейчас нет.
- **`orca-orch.ps1`** (задачи 5 и 6, вне git) — других спек, которые правят этот файл в этом цикле, нет; гейт раунда 2 проверил это и не нашёл пересечения.
- **Глобальный `C:\Users\alex4\.config\opencode\opencode.jsonc`** — **есть пересечение с `coverage-label-producer`**: её задача 1 правит этот же файл (`coverage-label-producer/tasks.md:19-20`) и **уже влита** — `"spanAttributes": "harness.runtime=opencode"` стоит в `opencode.jsonc:19`, отметка `[x]`. Зависимость объявлена **на уровне задачи 6** (`specDependsOn: {"6": ["coverage-label-producer"]}`), а волновой `dependsOn` называет ту же спеку: задачи 1–5 этот файл не трогают и от неё не зависят. Ребро **уже удовлетворено**, поэтому очередь волны 1 оно не держит и остаётся в графе записью о пересечении. До 01.12.2026 здесь стояла отменённая `coverage-live-labels` (её задача 1 — та же работа; разбиение записано в `coverage-live-labels/tasks.md:11-14`), и волна ждала бы спеку, которая не закроется никогда.
- **`README.md`** — пересечения нет: у `frontend-build` он есть только в закрытой задаче 1 и в optional задаче 4; у `harness-in-vm` он упомянут как копируемый в образ, а не правится.
- **`tests/test_harness_db.py`** — пересечения нет: `harness-in-vm` правит другие тесты.

**Порядок ревью по этим зависимостям:** задача 1 спеки `coverage-label-producer` **уже слита** (отметка `[x]`), поэтому ребро удовлетворено до начала волны 1 и задача 6 этой спеки стартует без ожидания. Задача 6 всё равно читает актуальный `opencode.jsonc` и переписывает только строки `model`/`*_model`, поэтому правки соседней спеки не теряются. Задачи 1–5 и 7 от этой спеки не зависят.

## Notes

- **Порядок ревью:** волна 0 (1, 2, 3, 4) → волна 1 (5, 6) → волна 2 (7) → волна 3 (8) → волна 4 (9). Задачи 1, 2 независимы; задачи 3 и 4 после 1; задача 5 после 3; задача 6 после 1 и после задачи 1 спеки `coverage-label-producer`, которая уже влита; задача 8 после всех — она пересекается по файлам с 4 (`litellm-run.ps1`) и 6 (`opencode.jsonc`); задача 9 после 6 — она правит копию и тест маршрута, то есть файлы задачи 6, а с волнами 2-3 по файлам не пересекается.
- **Две задачи — один живой конфиг (порядок закрытия).** Активацию маршрута в `opencode.jsonc` выполняет задача 8 последним шагом, потому что только она доказывает подлинность ключей. `tests/test_providers_config.py` (задача 6) читает этот же живой файл, поэтому становится зелёным **после** активации в 8. Порядок: 8 активирует → гейт 6 прогоняет `tests/test_routing.py` и `tests/test_providers_config.py` → 6 мержится → 7 документирует. Обратный порядок измерен 01.12.2026 и запрещён: переписанный конфиг при нерабочем ключе положил все платные линии.
- **Два разных секрета, одно имя переменной.** `LITELLM_DEEP_KEY`/`LITELLM_FLASH_KEY`/`LITELLM_BOTS_KEY` — ключи **провайдеров** (PlusVibe, DeepSeek) для апстрима; `secrets/litellm-<lane>.key` — **виртуальные** ключи LiteLLM для клиента. Склейка этих понятий и была отказом 01.12.2026; инвариант проверяется тестом задачи 8, а формулировка исправлена в Requirement 5.4 и `design.md`.
- **Базовая ветка** реализации: `work/specs`. Текст спеки — на этой ветке, реализация — по задачам, каждая в своём worktree от `work/specs`.
- **Ключи** нигде не в коммите: ключ провайдера — `secrets/plusvibe.key`, ключи полос — `secrets/litellm-<lane>.key`, в `opencode.jsonc` они ссылаются через `{file:...}`.
- **Запас +3 % стоит только в цене.** В бюджете его нет: иначе `×1,03` в цене и `×1,03` в бюджете сокращаются, и полоса отсекает ровно 120 ₽/180 ₽ без защиты. Проверяется задачей 3 в обе стороны.
- **`orca-orch.json` пишет только `orca-orch.ps1`.** Сторож меняет статус диспатча подкомандой `orca-orch.ps1 timeout`, а не записью файла: прямой запись из сторожа состязается с любым параллельным вызовом `orca-orch`.
- **Убийство по лаунчеру:** `orca terminal close --terminal <handle>` + маркер `137` для terminal-лаунчера; `orca orchestration worker-stop --dispatch <id>` для worker-лаунчера. «Как `worker-stop`» больше нигде не стоит: на терминальный лаунчер он не действует.
- **Планировщик FX:** `fx-config.py` не запускает себя сам. Триггер — `Invoke-FxRefresh` в `harness-watchdog.ps1` (задача 5), условие `now - lastRunAt >= 24h`, отдельный переключатель `-FxRun`. Это решение фикс-раунда 1.
- **Число 300 ₽ — сумма полос**, а не отдельный лимит прокси: `pv-deep` 120 + `pv-flash` 180 = 300. Наш guard `plusvibe-daily-cap` считает по счётчику провайдера, независимо от прокси (две линии).
- **Потолок проверяет id, которым платят.** Дыра, найденная на маршруте 02.12.2026: `Invoke-Spec` проверяет `-Model` как есть (`orca-orch.ps1:4161`), а `plusvibe/` даёт уже после (`:4198-4200`), поэтому `spec` без модели или с беспрефиксной моделью уходит в PlusVibe мимо потолка. `Invoke-Start` этого класса не имеет (сырой `:3313` и резолвленный `:3361`). Задача 9 переносит guard на резолвленный `$modelId`, до побочных эффектов ветки; доказательство — копия в папке спеки (живой скрипт вне git) плюс `tests/test_spec_cap_order.py` и сверка копии у `tests/test_routing.py`.
- **Бюджет полосы `bots`** — `20 ₽/день` по умолчанию (владелец сказал «копеечный», числа не назвал). Подтверждение — открытый вопрос Q1 в `.orca/QUESTIONS.md`. Критерии от этого числа не зависят.
- **Допуск одного запроса сверх бюджета (N7)** — владелец сказал «не может превысить 300 ₽», а прокси проверяет бюджет перед запросом и не отменяет уже летящий. Это вынесено владельцу на подтверждение (Q2 в `.orca/QUESTIONS.md`); спека допуск не расширяет.
- **Порог по токенам** считается как сумма `tokens_in + tokens_out + cache_read + cache_write`: в этом харнессе cache-read — основная статья расхода (порядка 10 М на задачу), и без него порог 5 М не сработал бы никогда.
- **Не-цель:** блок «Бюджеты» на борде отделён; `serve.py`, `app.js`, блоки `web/**` этой спекой не трогаются. Аудио-канал RouterAI — Non-Goal.
