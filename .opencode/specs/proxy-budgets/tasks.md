# Implementation Plan: proxy-budgets

Mode: feature

_Tests: mvp_

## Overview

Три волны. Волна 0 — фундамент: конфиг прокси с полосами (1), события журнала (2) и `fx-config.py` (3). Волна 1 — сторож (4) и провайдеры OpenCode (5). Волна 2 — документация (6).

Порядок обязателен: конфиг (1) до `fx-config.py` (3), потому что скрипт пишет именно в этот файл; `fx-config.py` (3) до сторожа (4), потому что сторож его запускает по суточному триггеру; конфиг (1) до провайдеров (5), потому что модели переводятся на прокси только тогда, когда он отвечает на запросы.

Базовая ветка: `work/specs`. Тексты спеки коммитятся на ветке спеки, реализация — по задачам из `work/specs`.

## Tasks

- [ ] 1. Конфиг LiteLLM: три полосы, период `1d`, USD-цены и бюджеты
  - Файлы: `.opencode/specs/proxy-budgets/litellm.config.yaml` (новый, копия для ревью в папке спеки), `C:\Users\alex4\.config\opencode\scripts\litellm.config.yaml` (новый, рабочий конфиг вне git).
  - Три провайдера-полосы: `pv-deep` (`input_cost_per_token`/`output_cost_per_token` USD, `api_key = os.environ/LITELLM_DEEP_KEY`, `api_base = https://plusvibeapi.ru/v1`), `pv-flash`, `bots`; три элемента `budget` с `max_budget` (120 ₽ / 180 ₽ / `BOTS_MAX_BUDGET_RUB` = 20 ₽, переведённые в USD) и **обязательным** `budget_duration: "1d"`.
  - Схему ключей (`budget` vs `litellm_settings`, virtual keys) сверить по документации установленной версии LiteLLM; при расхождении — правка конфига, не смена семантики.
  - Приёмка: конфиг грузится установленной версией LiteLLM без ошибок; у **каждой** полосы есть `budget_duration: "1d"`; `max_budget` полос соответствует 120 ₽ / 180 ₽ / 20 ₽ по текущему курсу (допуск 1 %); `pv-deep` + `pv-flash` = 300 ₽ в рублях; на копии конфига с `max_budget: 0.000001` пробный запрос возвращает HTTP `429` и оставляет в журнале прокси строку с полосой, моделью, `spend` и `max_budget`.
  - _Type: backend_
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 3.1, 3.2, 3.3, 3.4, 3.5, 4.1_
  - _Tests: mvp_

- [ ] 2. Журнал: два новых вида события — `killed` и `fx-refresh`
  - Файлы: `tests/test_harness_db.py`.
  - Использует существующий `append_event(conn, kind, task_key, payload)` (`harness/journal_writer/tables.py:169`) и существующий CLI `scripts/harness-db.py event --kind K [--task KEY] [--payload-json JSON]` (`scripts/harness-db.py:42`). **Кода в `harness/**` не меняется**, новых столбцов и таблиц нет.
  - Тест вызывает CLI дважды — `--kind killed` и `--kind fx-refresh` — и читает строки обратно из `events`, сверяя `task_key` и `payload` (`reason`, `threshold`, `dispatch` для `killed`; `date`, `rate`, `effectiveRate` для `fx-refresh`).
  - Приёмка: `py -3 -m pytest tests/test_harness_db.py` зелёный; оба события читаются обратно с валидным JSON; `PRAGMA table_info(events)` не изменился.
  - _Type: backend_
  - _Requirements: 5.3, 6.1, 6.2, 6.5_
  - _Tests: mvp_

- [ ] 3. `fx-config.py`: RUB → USD для цен и бюджетов
  - Файлы: `scripts/fx-config.py` (новый), `tests/test_fx_config.py` (новый). Цель записи — `C:\Users\alex4\.config\opencode\scripts\litellm.config.yaml` (данные, не diff; создан задачей 1), отметка `C:\Users\alex4\.config\opencode\state\fx-config.json` (создаётся при первом успешном прогоне).
  - Читает рублёвые цены PlusVibe и курс ЦБ РФ (`https://www.cbr.ru/scripts/XML_daily.asp`, курс — RUB за 1 USD). Пишет в конфиг прокси и `input_cost_per_token`/`output_cost_per_token`, и `max_budget` каждой полосы, оба с запасом 1,03: цена — `rub/rate/1e6*1.03`, бюджет — `rub/rate*1.03` (**без** деления на 1e6).
  - Пишет событие в журнал через CLI `scripts/harness-db.py event --kind fx-refresh --task harness-dashboard/proxy-budgets --payload-json '{"date":..,"rate":..,"effectiveRate":..}'`; при недоступном ЦБ — то же событие с `payload.error`, конфиг не тронут, `lastRunAt` не двигается.
  - Приёмка: `py -3 -m pytest tests/test_fx_config.py` зелёный — запас 1,03 в обеих функциях; бюджеты **без** деления на 1e6; ЦБ недоступен → конфиг байт-в-байт прежний, `lastRunAt` не изменён, в `events` строка `fx-refresh` с `payload.error`; при успехе `mtime` конфига меняется только если значения реально изменились.
  - _Type: backend_
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 3.3, 6.5_
  - _Tests: mvp_

- [ ] 4. Сторож: убийство по первому порогу, терминальный статус и суточный триггер FX
  - Файлы: `C:\Users\alex4\.config\opencode\scripts\harness-watchdog.ps1` (рабочий, вне git), `.opencode/specs/proxy-budgets/producer-watchdog.ps1` (копия изменённого блока для ревью), `tests/test_watchdog_thresholds.py` (новый).
  - `Test-DispatchOverBudget($Dispatch, $Sessions, $Now)` — 40 мин / 60 ходов / 5 000 000 токенов, локальный кодер (`runtime = "local"`) — 25 мин, первый из. Ходы и токены — из таблицы `sessions` по `dispatch_id` (`harness/journal_writer/schema.py:81-83`): `turns` и сумма `tokens_in + tokens_out + cache_read + cache_write`. Нет строки `sessions` → пороги `turns`/`tokens` пропускаются, остаются минуты.
  - `Stop-Dispatch($Dispatch, $TaskKey, $Reason, $Threshold)` делает **ровно два** запроса к журналу: `scripts/harness-db.py event --kind killed --task <task_key> --payload-json '{"reason":..,"threshold":..,"dispatch":..}'` и `scripts/harness-db.py dispatch --id <id> --task <task_key> --status timeout --finished-at <ISO>`; затем в `C:\Users\alex4\.config\opencode\state\orca-orch.json` ставит `status = "timeout"` и `finishedAt` через `Save-State`.
  - `Invoke-FxRefresh($Now)` — читает `state/fx-config.json`, и если файла нет или `now - lastRunAt >= 24h`, запускает `py -3 E:\my-projects\harness-dashboard\scripts\fx-config.py`; вызывается один раз за прогон, после `reconcile`. Логирует `fx: refresh` / `fx: fresh` в `state/harness-watchdog.log`.
  - Приёмка: `py -3 -m pytest tests/test_watchdog_thresholds.py` зелёный — тест вызывает `powershell -NoProfile -File <harness-watchdog.ps1> -DryRun` на границах `40 / 60 / 5000000` и `25` и проверяет JSON-решение `{reason, threshold}`; ниже порога решения нет; `-DryRun` процессов не убивает и БД не пишет. Второй прогон `-DryRun` при свежем `lastRunAt` даёт `fx: fresh`, при `lastRunAt` старше 24 ч — `fx: refresh`. Интеграционный прогон на тестовом диспатче: в `events` есть `killed` с `reason`/`threshold`/`dispatch`, а `dispatches.status` и `orca-orch.json` показывают `timeout` (или `crashed` после `reconcile`).
  - _Type: backend_
  - _Requirements: 2.4, 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 6.1, 6.2, 6.3_
  - _Tests: mvp_

- [ ] 5. OpenCode: три провайдера прокси и перевод платных моделей на них
  - Файлы: `C:\Users\alex4\.config\opencode\opencode.jsonc` (глобальный, вне git — правка с бэкапом `opencode.jsonc.bak-proxy-budgets-<yyyyMMdd-HHmm>`), `tests/test_providers_config.py` (новый).
  - Три провайдера `litellm-deep`, `litellm-flash`, `litellm-bots` (`npm: @ai-sdk/openai-compatible`, `baseURL: http://127.0.0.1:4000/v1`, ключи через `{file:...}`); полоса выбирается `model id`.
  - **Здесь же выполняется перевод моделей:** каждая строка `model`/`*_model`, называвшая `plusvibe/*` или `deepseek/*`, переписывается на соответствующий провайдер прокси (`litellm-deep` для Sonnet/Opus, `litellm-flash` для `deepseek-v4.1-flash-1017`, `litellm-bots` для `deepseek-flash`); `opencode-go/*` остаётся прямым.
  - Приёмка: `node C:\Users\alex4\.config\opencode\scripts\config-check.js` код 0; `tests/test_providers_config.py` зелёный — три провайдера объявлены, у каждого свой ключ и `baseURL`, ни одной `plusvibe/*`/`deepseek/*` строки в `model`/`*_model` не осталось, `opencode-go/*` сохранены.
  - _Type: backend_
  - _Requirements: 1.1, 1.6, 4.1, 4.2, 4.3, 4.4, 4.5, 4.6_
  - _Tests: mvp_

- [ ] 6. Документация: путь отказа, второй линии, наблюдение за сторожами
  - Файлы: `README.md`.
  - Документирует: прокси — первая линия; при падении прокси — «прямой провайдер + `plusvibe-daily-cap`»; пороги сторожа; как прочитать `killed` и `fx-refresh` в `events` (`scripts/harness-db.py query`); как проверить ежедневный пересчёт — по строке `fx-refresh` в журнале, `mtime` вспомогательно (ЦБ не публикует курс в выходные); полоса `local` — правило кондуктора, не прокси.
  - Приёмка: в README есть раздел с путём отказа и ссылкой на конфиг полос; нет противоречий с Non-Goals (opencode-go и аудио RouterAI не проксируются).
  - _Type: docs_
  - _Requirements: 1.5, 2.5, 3.6, 5.3, 6.4, 7.1, 7.2, 7.3, 7.4_
  - _Tests: no_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1", "2", "3"], "dependsOn": [] },
    { "id": 1, "tasks": ["4", "5"], "dependsOn": [0, "coverage-live-labels"] },
    { "id": 2, "tasks": ["6"], "dependsOn": [1] }
  ],
  "after": {
    "3": ["1"],
    "4": ["3"],
    "5": ["1"],
    "6": ["4", "5"]
  }
}
```

Волна 0: конфиг полос (1), события журнала (2) и `fx-config.py` (3) — три разных файла, параллельно. Единственное ребро внутри волны — `3 after 1`: `fx-config.py` пишет в файл, который создаёт задача 1.
Волна 1: сторож (4) после `fx-config.py` (3) — он его запускает; провайдеры (5) после конфига (1) — прокси должен отвечать на запросы, прежде чем на него переводятся модели. Задачи 4 и 5 правят разные файлы и идут параллельно.
Волна 2: документация (6) описывает итог всех предыдущих.

### Специи-зависимости

Пересечение файлов проверено `git grep` по всем `.opencode/specs/**` на ветке `work/specs`:

- **`harness-watchdog.ps1`** — упоминают только `proxy-budgets/design.md` и `proxy-budgets/tasks.md`. Других спек, которые правят этот файл, сейчас нет: `dependsOn` по нему пуст.
- **Глобальный `C:\Users\alex4\.config\opencode\opencode.jsonc`** — **есть пересечение с `coverage-live-labels`**: её открытая задача 1 правит этот же файл (`coverage-live-labels/tasks.md:19-21`, отметка `[ ]`). Поэтому волна 1 объявляет `dependsOn: ["coverage-live-labels"]`: ни одна задача волны 0 этот файл не трогает, а задача 5 волны 1 трогает. `coverage-label-producer` этот файл правил в уже слитой задаче — пересечения нет.
- **`README.md`** — пересечения нет: у `frontend-build` он есть только в закрытой задаче 1 и в optional задаче 4; у `harness-in-vm` он упомянут как копируемый в образ, а не правится.
- **`tests/test_harness_db.py`** — пересечения нет: `harness-in-vm` правит другие тесты.

**Порядок ревью по этим зависимостям:** `coverage-live-labels` задача 1 сливается **первой**, затем задача 5 этой спеки. Задача 5 читает актуальный `opencode.jsonc` и переписывает только строки `model`/`*_model`, поэтому правки соседней спеки не теряются. Если `coverage-live-labels` не слита, задача 5 не стартует.

## Notes

- **Порядок ревью:** волна 0 (1, 2, 3) → волна 1 (4, 5) → волна 2 (6). Задачи 1 и 2 независимы; задача 3 после 1; задача 4 после 3; задача 5 после 1 и после задачи 1 спеки `coverage-live-labels`.
- **Базовая ветка** реализации: `work/specs`. Текст спеки — на этой ветке, реализация — по задачам, каждая в своём worktree от `work/specs`.
- **Ключи полос** задаются через env (`LITELLM_DEEP_KEY`, `LITELLM_FLASH_KEY`, `LITELLM_BOTS_KEY`) — не в коммите. В `opencode.jsonc` ключи ссылаются на `{file:...}`, как принято в этом харнессе.
- **Планировщик FX:** `fx-config.py` не запускает себя сам. Триггер — `Invoke-FxRefresh` в `harness-watchdog.ps1` (задача 4), условие `now - lastRunAt >= 24h`. Это решение фикс-раунда 1 (см. `## Decisions from grilling`): отдельного Windows-планировщика для FX на машине нет, а сторож уже вызывается раз в 10 минут (`state/harness-watchdog.log`).
- **Число 300 ₽ — сумма полос**, а не отдельный лимит прокси: `pv-deep` 120 + `pv-flash` 180 = 300. Наш guard `plusvibe-daily-cap` считает по счётчику провайдера, независимо от прокси (две линии).
- **Бюджет полосы `bots`** — `20 ₽/день` по умолчанию (владелец сказал «копеечный», числа не назвал). Подтверждение — открытый вопрос Q1 в `.orca/QUESTIONS.md`. Критерии от этого числа не зависят.
- **Порог по токенам** считается как сумма `tokens_in + tokens_out + cache_read + cache_write`: в этом харнессе cache-read — основная статья расхода (порядка 10 М на задачу), и без него порог 5 М не сработал бы никогда.
- **Не-цель:** блок «Бюджеты» на борде отделён; `serve.py`, `app.js`, блоки `web/**` этой спекой не трогаются. Аудио-канал RouterAI — Non-Goal.