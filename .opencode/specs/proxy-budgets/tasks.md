# Implementation Plan: proxy-budgets

Mode: feature

_Tests: mvp_

## Overview

Четыре волны. Сначала фундамент полос и событие журнала (волна 0, параллельно), затем цены и сторож (волна 1), затем подключение трёх провайдеров OpenCode (волна 2) и документация пути отказа (волна 3). Порядок обязателен: конфиг до `fx-config.py` (цель записи), `fx-config.py` до провайдеров (провайдеры читают пересчитанные цены), событие `killed` до сторожа (сторож его пишет).

Базовая ветка: `work/specs`. Тексты спеки коммитятся на ветке спеки, реализация — по задачам из `work/specs`.

## Tasks

- [ ] 1. Конфиг LiteLLM: три полосы и дневные бюджеты
  - Файлы: `.opencode/specs/proxy-budgets/litellm.config.yaml` (новый, копия для ревью в папке спеки), `~/.config/opencode/scripts/litellm.config.yaml` (рабочий конфиг).
  - Три провайдера-полосы: `pv-deep` (`input_cost_per_token`/`output_cost_per_token` USD, `api_key = LITELLM_DEEP_KEY`), `pv-flash`, `bots`; дневные бюджеты `pv-deep` = 120 ₽, `pv-flash` = 180 ₽, `bots` — копеечный, `local` — 0.
  - Приёмка: конфиг валиден для установленной версии LiteLLM (грузится без ошибок); бюджет задан на полосу; `pv-deep` + `pv-flash` не превышают 300 ₽ в сумме.
  - _Type: backend_
  - _Requirements: 1.1, 1.2, 3.1, 3.2, 4.1, 4.6_
  - _Tests: mvp_

- [ ] 2. Журнал: новый вид события `killed`
  - Файлы: `harness/journal_writer/tables.py`, `tests/test_harness_db.py`.
  - Использует существующий `append_event(conn, "killed", task_key, payload)`; нового столбца нет. Тест проверяет, что строка с `kind="killed"` пишется в `events` с валидным JSON-`payload` и связывается с `task_key`.
  - Приёмка: `py -3 -m pytest tests/test_harness_db.py` зелёный; новый тест читает событие `killed` обратно и сверяет `payload` (`reason`, `threshold`, `dispatch`).
  - _Type: backend_
  - _Requirements: 6.1, 6.2_
  - _Tests: mvp_

- [ ] 3. `fx-config.py`: RUB → USD, курс ЦБ + 3 %, раз в день
  - Файлы: `scripts/fx-config.py` (новый), `tests/test_fx_config.py` (новый), `.opencode/specs/proxy-budgets/litellm.config.yaml` (чтение/запись цен).
  - Читает рублёвые цены моделей PlusVibe и курс ЦБ РФ, пишет `input_cost_per_token`/`output_cost_per_token` в USD с запасом +3 %; пишет в журнал строку с датой, курсом ЦБ и курсом+3 %; при недоступности ЦБ сохраняет прежний курс и пишет ошибку.
  - Приёмка: `py -3 -m pytest tests/test_fx_config.py` зелёный; тест преобразования `rub -> usd_per_token` с 1.03; тест «ЦБ недоступен → нули не пишутся, прежний курс сохранён»; после прогона `mtime` конфига меняется только при реальном изменении.
  - _Type: backend_
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 3.4_
  - _Tests: mvp_

- [ ] 4. Сторож: убийство диспатча по первому порогу
  - Файлы: `~/.config/opencode/scripts/harness-watchdog.ps1` (рабочий), `.opencode/specs/proxy-budgets/producer-watchdog.ps1` (копия изменённого блока для ревью), `tests/test_watchdog_thresholds.py` (новый, для `Test-DispatchOverBudget`).
  - `Test-DispatchOverBudget` — 40 мин / 60 ходов / 5 000 000 токенов, локальный кодер — 25 мин, первый из. `Stop-Dispatch` убивает процесс/сессию, зовёт `append-event -Kind killed` с `reason`/`threshold`/`dispatch` и уводит `status` из `running`. Деградация: не читаются ходы/токены → остаётся таймаут.
  - Приёмка: тест границ порогов (40/60/5e6 и 25) зелёный; интеграционный прогон на тестовом диспатче — после срабатывания порога в `events` есть `killed` с причиной, `status` не `running`.
  - _Type: backend_
  - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 6.3_
  - _Tests: mvp_

- [ ] 5. OpenCode: три провайдера по полосам
  - Файлы: `opencode.json`, `tests/test_providers_config.py` (новый), `~/.config/opencode/scripts/litellm.config.yaml` (ключи/env).
  - Три провайдера `litellm-deep`, `litellm-flash`, `litellm-bots` с разными ключами и base-URL прокси; полоса выбирается `model id`. `local` — бюджет 0, параллельность 1.
  - Приёмка: тест валидирует, что три провайдера объявлены, у каждого свой ключ, `model` маппится в соответствующую полосу; после правки конфига запускается `node C:\Users\alex4\.config\opencode\scripts\config-check.js` (если существует) и проходит.
  - _Type: backend_
  - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6_
  - _Tests: mvp_

- [ ] 6. Документация: путь отказа и второй линии
  - Файлы: `README.md`.
  - Документирует: прокси — первая линия; при падении прокси — «прямой провайдер + `plusvibe-daily-cap`»; как задать пороги сторожа; как прочитать `killed` в журнале; как наблюдать дневной пересчёт FX (`mtime` + строка журнала). `docs/drafts/proxy-budgets.md` не трогается.
  - Приёмка: в README есть раздел с путём отказа и ссылкой на конфиг полос; нет противоречий с Non-Goals (opencode-go не проксируется).
  - _Type: docs_
  - _Requirements: 1.5, 3.5, 5.3, 6.4_
  - _Tests: no_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1", "2"], "dependsOn": [] },
    { "id": 1, "tasks": ["3", "4"], "dependsOn": [0] },
    { "id": 2, "tasks": ["5"], "dependsOn": [1] },
    { "id": 3, "tasks": ["6"], "dependsOn": [1, 2] }
  ],
  "after": {
    "3": ["1"],
    "4": ["2"],
    "5": ["3"],
    "6": ["4", "5"]
  }
}
```

Волна 0: конфиг полос (1) и событие журнала (2) — разные файлы, параллельно.
Волна 1: `fx-config.py` (3) пишет в конфиг (1); сторож (4) пишет событие `killed` (2).
Волна 2: провайдеры (5) читают пересчитанные цены (3).
Волна 3: документация (6) описывает итог.

Специи-зависимости на уровне графа: эта спека **не зависит** от других спек в этом файле — пересечения файлов с текущими спеками (`spend-guards`, `money-truth`, `specs-in-flight`, `sif-*`) нет: она трогает `opencode.json`, `harness/journal_writer/tables.py` и новые файлы, а не `serve.py`/`app.js`/блоки борда. `spend-guards` уже слит и менял `orca-orch.ps1` и `serve.py` — наши задачи его не трогают.

## Notes

- **Порядок ревью:** волна 0 (1, 2) → волна 1 (3, 4) → волна 2 (5) → волна 3 (6). Задачи 1 и 2 независимы и ревьюятся в любом порядке; 3 и 4 — после своих предков.
- **Базовая ветка** реализации: `work/specs`. Текст спеки — на этой ветке, реализация — по задачам, каждая в своём worktree от `work/specs`.
- **Ключи полос** задаются через env (`LITELLM_DEEP_KEY`, `LITELLM_FLASH_KEY`, `LITELLM_BOTS_KEY`) — не в коммите. В `opencode.json` ключи ссылаются на `{file:...}`, как принято в этом харнессе.
- **Точная схема LiteLLM** (имена полей бюджета, virtual keys) сверяется по документации установленной версии при реализации задачи 1; если версия не поддерживает нужную семантику — это вопрос в `.orca/QUESTIONS.md`, а не повод менять Non-Goals.
- **`fx-config.py` не запускает себя сам**: триггер «раз в день» задаётся тем же планировщиком, что у `harness-watchdog`. Здесь — команда запуска и запись в журнал; планировщик именуется в задаче 3.
- **Число 300 ₽ — сумма полос**, а не отдельный лимит прокси: `pv-deep` 120 + `pv-flash` 180 = 300. Наш guard `plusvibe-daily-cap` считает по счётчику провайдера, независимо от прокси (две линии).
- **Не-цель:** блок «Бюджеты» на борде отделён; `serve.py`, `app.js`, блоки `web/**` этой спекой не трогаются.
