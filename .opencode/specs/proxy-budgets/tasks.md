# Implementation Plan: proxy-budgets

Mode: feature

_Tests: mvp_

## Overview

Три волны. Волна 0 — фундамент: конфиг прокси с полосами (1), события журнала (2), `fx-config.py` (3) и запуск прокси как сервиса (4). Волна 1 — сторож с тестовыми параметрами и подкомандой `orca-orch.ps1 timeout` (5) и маршрут моделей через прокси (6). Волна 2 — документация (7).

Порядок обязателен: конфиг (1) до `fx-config.py` (3), потому что скрипт пишет именно в этот файл, и до скрипта запуска (4), потому что он поднимает прокси с этим конфигом; `fx-config.py` (3) до сторожа (5), потому что сторож его запускает по суточному триггеру и держит в нём рублёвые цены; конфиг (1) до маршрута (6), потому что модели переводятся на прокси только тогда, когда он отвечает на запросы.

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

- [~] 4. Запуск прокси как сервиса: `litellm-run.ps1` и журнал `state/litellm.log`
  - Файлы: `C:\Users\alex4\.config\opencode\scripts\litellm-run.ps1` (новый, вне git), `.opencode/specs/proxy-budgets/producer-litellm-run.ps1` (копия для ревью).
  - `start` запускает `litellm --config <litellm.config.yaml> --port 4000`, перенаправляет stdout и stderr в `C:\Users\alex4\.config\opencode\state\litellm.log`, пишет pid в `state/litellm.pid`; `stop` гасит процесс по pid; `status` печатает JSON `{"port":4000,"pid":<pid>,"healthy":true|false,"config":"<путь>"}` и выходит с кодом 1 при `healthy:false`.
  - Ключи `LITELLM_DEEP_KEY`/`LITELLM_FLASH_KEY`/`LITELLM_BOTS_KEY` загружаются из `secrets/litellm-<lane>.key` в окружение процесса до старта; конфиг секретов не содержит.
  - Здоровье — `GET http://127.0.0.1:4000/health/liveliness` (200), без обращения к модели.
  - Приёмка: `powershell -NoProfile -File litellm-run.ps1 start` поднимает процесс, `status` отвечает `healthy:true`, `state/litellm.log` существует и растёт при запросе; `stop` гасит процесс, повторный `status` — `healthy:false` и код 1; при отсутствии конфига `start` пишет причину в `state/litellm.log` и выходит с кодом 1. Контейнеры Docker не трогаются.
  - _Type: backend_
  - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5_
  - _Tests: mvp_

- [ ] 5. Сторож: тестовые параметры, убийство по лаунчеру, подкоманда `orca-orch.ps1 timeout`, суточный триггер FX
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

- [ ] 6. Маршрут моделей через прокси: `orca-orch.ps1 route`, перевод моделей в `opencode.jsonc`, тест отказа
  - Файлы: `C:\Users\alex4\.config\opencode\opencode.jsonc` (глобальный, вне git — правка с бэкапом `opencode.jsonc.bak-proxy-budgets-<yyyyMMdd-HHmm>`), `C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1` (рабочий, вне git — функция маршрута и подкоманда `route`), `tests/test_routing.py` (новый), `tests/test_providers_config.py` (новый).
  - Три провайдера `litellm-deep`, `litellm-flash`, `litellm-bots` (`npm: @ai-sdk/openai-compatible`, `baseURL: http://127.0.0.1:4000/v1`, ключи через `{file:~/.config/opencode/secrets/litellm-<lane>.key}`); `modelRouting: { "paid": "proxy" }` в корне конфига.
  - **Здесь же выполняется перевод моделей:** каждая строка `model`/`*_model`, называвшая `plusvibe/*` или `deepseek/*`, переписывается на соответствующий провайдер прокси (`litellm-deep` для Sonnet/Opus, `litellm-flash` для `deepseek-v4.1-flash-1017`, `litellm-bots` для `deepseek-flash`); `opencode-go/*` остаётся прямым; провайдеры `plusvibe` и `deepseek` остаются **объявленными** и без ссылок.
  - `orca-orch.ps1 route -Model <id>`: читает `modelRouting.paid` (перекрывается `ORCA_ORCH_MODEL_ROUTING`), печатает `{"in","out","lane","routing"}`; та же функция применяется в `Set-WorktreeModel` (`:2096`), в пути `-Launcher worker` (`:2286`) и в `--model` терминального лаунчера (`:2344`).
  - Приёмка: `node C:\Users\alex4\.config\opencode\scripts\config-check.js` код 0; `tests/test_providers_config.py` зелёный — три провайдера объявлены, у каждого свой ключ и `baseURL`, ни одной `plusvibe/*`/`deepseek/*` строки в `model`/`*_model` не осталось, `opencode-go/*` сохранены, `modelRouting.paid` присутствует; `tests/test_routing.py` зелёный **без сети** — при `proxy` пара «модель → полоса» совпадает с таблицей Requirement 4, при `direct` `out` равен `in`, провайдер `plusvibe` объявлен с `baseURL https://plusvibeapi.ru/v1`, а `Assert-PlusVibeBudget` отказывает с `plusvibe-daily-cap` при превышении счётчика.
  - _Type: backend_
  - _Requirements: 1.1, 1.6, 3.6, 3.7, 3.8, 4.2, 4.6, 4.7, 4.8_
  - _Tests: mvp_

- [ ] 7. Статус `timeout` у читателей и документация: путь отказа, вторая линия, наблюдение за сторожем
  - Файлы: `README.md`, `harness/views/agents.py` (`FAILED_STATUSES`, `:70`) и `harness/views/kiro.py` (`FAILED_STATUSES`, `:65`) — если `timeout` должен считаться проваленным, решение и его обоснование фиксируются в README; `tests/test_terminal_statuses.py` (новый).
  - Приёмка: `py -3 -m pytest tests/test_terminal_statuses.py` зелёный — `timeout` есть в `$DoneStatuses` (`harness-watchdog.ps1:30`) и в общем литерале статусов борда (`harness/views/agents.py:70` и `harness/views/kiro.py:65` для падений: `timeout` — падение, а не успех, и `tests/test_terminal_statuses.py` это фиксирует); в README есть раздел с путём отказа (`modelRouting.paid = "direct"` + `plusvibe-daily-cap`), порогами сторожа, командой чтения `killed`/`fx-refresh` (`scripts/harness-db.py query`) и фразой, что `mtime` — вспомогательный признак, а доказательство — строка `fx-refresh`; нет противоречий с Non-Goals (opencode-go и аудио RouterAI не проксируются).
  - _Type: docs_
  - _Requirements: 1.5, 2.5, 3.6, 6.5, 9.4, 9.5, 9.6, 8.1, 8.2, 8.3, 8.4_
  - _Tests: mvp_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1", "2", "3", "4"], "dependsOn": [] },
    { "id": 1, "tasks": ["5", "6"], "dependsOn": [0, "coverage-label-producer"] },
    { "id": 2, "tasks": ["7"], "dependsOn": [1] }
  ],
  "after": {
    "3": ["1"],
    "4": ["1"],
    "5": ["3"],
    "6": ["1"],
    "7": ["5", "6"]
  },
  "specDependsOn": {
    "6": ["coverage-label-producer"]
  }
}
```

Волна 0: конфиг полос (1), события журнала (2), `fx-config.py` (3) и скрипт запуска прокси (4) — четыре независимых набора файлов, параллельно. Рёбра внутри волны: `3 after 1` — `fx-config.py` пишет в файл, который создаёт задача 1; `4 after 1` — `litellm-run.ps1` поднимает прокси именно с этим конфигом.
Волна 1: сторож (5) после `fx-config.py` (3) — он его запускает; маршрут (6) после конфига (1) — прокси должен отвечать на запросы, прежде чем на него переводятся модели. Задачи 5 и 6 правят **разные** файлы (`orca-orch.ps1` правит только задача 5; задачу 6 ведёт на `opencode.jsonc`) и идут параллельно — пересечения по файлам у них нет, только общий контракт `route`, который пишет задача 6.
Волна 2: документация (7) описывает итог всех предыдущих.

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

- **Порядок ревью:** волна 0 (1, 2, 3, 4) → волна 1 (5, 6) → волна 2 (7). Задачи 1, 2 независимы; задачи 3 и 4 после 1; задача 5 после 3; задача 6 после 1 и после задачи 1 спеки `coverage-label-producer`, которая уже влита.
- **Базовая ветка** реализации: `work/specs`. Текст спеки — на этой ветке, реализация — по задачам, каждая в своём worktree от `work/specs`.
- **Ключи** нигде не в коммите: ключ провайдера — `secrets/plusvibe.key`, ключи полос — `secrets/litellm-<lane>.key`, в `opencode.jsonc` они ссылаются через `{file:...}`.
- **Запас +3 % стоит только в цене.** В бюджете его нет: иначе `×1,03` в цене и `×1,03` в бюджете сокращаются, и полоса отсекает ровно 120 ₽/180 ₽ без защиты. Проверяется задачей 3 в обе стороны.
- **`orca-orch.json` пишет только `orca-orch.ps1`.** Сторож меняет статус диспатча подкомандой `orca-orch.ps1 timeout`, а не записью файла: прямой запись из сторожа состязается с любым параллельным вызовом `orca-orch`.
- **Убийство по лаунчеру:** `orca terminal close --terminal <handle>` + маркер `137` для terminal-лаунчера; `orca orchestration worker-stop --dispatch <id>` для worker-лаунчера. «Как `worker-stop`» больше нигде не стоит: на терминальный лаунчер он не действует.
- **Планировщик FX:** `fx-config.py` не запускает себя сам. Триггер — `Invoke-FxRefresh` в `harness-watchdog.ps1` (задача 5), условие `now - lastRunAt >= 24h`, отдельный переключатель `-FxRun`. Это решение фикс-раунда 1.
- **Число 300 ₽ — сумма полос**, а не отдельный лимит прокси: `pv-deep` 120 + `pv-flash` 180 = 300. Наш guard `plusvibe-daily-cap` считает по счётчику провайдера, независимо от прокси (две линии).
- **Бюджет полосы `bots`** — `20 ₽/день` по умолчанию (владелец сказал «копеечный», числа не назвал). Подтверждение — открытый вопрос Q1 в `.orca/QUESTIONS.md`. Критерии от этого числа не зависят.
- **Допуск одного запроса сверх бюджета (N7)** — владелец сказал «не может превысить 300 ₽», а прокси проверяет бюджет перед запросом и не отменяет уже летящий. Это вынесено владельцу на подтверждение (Q2 в `.orca/QUESTIONS.md`); спека допуск не расширяет.
- **Порог по токенам** считается как сумма `tokens_in + tokens_out + cache_read + cache_write`: в этом харнессе cache-read — основная статья расхода (порядка 10 М на задачу), и без него порог 5 М не сработал бы никогда.
- **Не-цель:** блок «Бюджеты» на борде отделён; `serve.py`, `app.js`, блоки `web/**` этой спекой не трогаются. Аудио-канал RouterAI — Non-Goal.
