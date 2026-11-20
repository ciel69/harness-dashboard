# Implementation Plan: telemetry-plane

Mode: feature

_Tests: yes_

## Overview

Сессии становятся корнем трассировки, рантаймы подключаются адаптерами с общим контрактом,
спаны хранятся в `harness.db` (schema v2), KPI агентов считаются по контракту владельца,
аномалии разбирает судья с бюджетом. Зависит от `money-truth` (деньги) и `backend-structure`
(куда кладётся код).

## Task Dependency Graph

```
backend-structure W5 ──> P0 (сессии) ──> P1a (контракт адаптера) ──> P1b (opencode) ──> P1c (kiro)
        │                        │                          │
        └──> money-truth ────────┴──> P1d (KPI + экран) <────┘
                                          │
                                          └──> P2 (судья) ──> P3 (drill-down)
```

**Порядок: третья спека.** После `backend-structure` (куда кладётся код) и `money-truth` (деньги
в KPI должны быть верными до того, как их увидят агенты).


## Tasks

- [ ] 1. P0: схема v2 и сессии из существующих данных
  - Файлы: `harness-db.py` (миграция v1→v2), `harness/sources/sessions.py`,
    `harness/views/sessions.py`, `tests/fixtures/spans/**`.
  - Таблицы `sessions`/`spans`/`judgements`/`telemetry_meta`; сессии собираются из `overhead` и
    журнала: `origin`, `repo`, `purpose`, `models[]`, `liveness`; деньги — по `money-rules`.
  - Приёмка: эта сессия (`ses_e071…`) видна как `interactive` в `harness-dashboard` с заголовком
    в `purpose`; 47 сессий каталога отдельной строкой; 234 «running» распадаются на живые и
    `stale`; миграция на копии живой базы проходит, старая схема читается.
  - _Requirements: 1.1–1.6, 2.1, 2.4_

- [ ] 2. P1a: контракт адаптера, реестр и `envelope`
  - Файлы: `harness/sources/runtimes/base.py`, `_stubs.py`, `tests/test_adapter_contract.py`.
  - `probe/sessions/spans/capability`, декоратор регистрации, `envelope`, заглушки claude и codex
    с `available: false`, фикстуры-образцы их транскриптов.
  - Приёмка: неизвестный рантайм даёт сессию без спанов и `capability: envelope`; AST-тест
    доказывает, что ядро не содержит имён рантаймов; заглушки возвращают `available: false`.
  - _Requirements: 3.1–3.3_

- [ ] 3. P1b: адаптер opencode и сверка `ccusage`
  - Файлы: `harness/sources/runtimes/opencode.py`, `harness/sources/external/ccusage.py`,
    `scripts/harness-telemetry-check.ps1`, `tests/test_adapter_opencode.py`.
  - Сессии из `opencode.db` (`session_v2` + `session_message` + `part`), спаны `turn`/`tool`;
    сверка токенов с материализованными агрегатами и с `ccusage`.
  - Приёмка: сумма спанов `turn` равна `session_v2.tokens_*`; `tokenAgreement` 100 % на 17
    сопоставимых сессиях; `token-drift` валит проверку с кодом 1; `rate-drift` печатается, но
    не валит.
  - _Requirements: 3.4, 2.2, 2.3_

- [ ] 4. P1c: адаптер Kiro
  - Файлы: `harness/sources/runtimes/kiro.py`, `tests/test_adapter_kiro.py`.
  - `messages.jsonl`: `turn_start`/`turn_end`, `tool_call`/`tool_result` (success, durationMs),
    `pending_interaction` → `interaction`, `usage_summary` → кредиты финальным значением.
  - Приёмка: спаны совпадают по числу с событиями в фикстуре; TTFT помечен `estimated`;
    `tool_error_rate` считается; кредиты берутся финальным значением.
  - _Requirements: 2.3, 3.2_

- [ ] 5. P1d: контракт KPI и экран Agents
  - Файлы: `harness/views/agents.py`, `harness-agents.jsonl` (образец в спеке),
    `src/main.js`, `src/i18n.js`, `styles.css`.
  - Чтение контракта, агрегация только по `origin = dispatch` и сильной привязке, строка
    «владелец», строка возможностей, «нет в рантайме», «KPI частичный».
  - Приёмка: агенты из файла видны с KPI; интерактивные сессии не входят в KPI; при отсутствии
    возможности ячейка говорит «нет в рантайме»; unknown-рантайм показывает конверт.
  - _Requirements: 5.1–5.5_

- [ ] 6. P2: судья
  - Файлы: `harness/telemetry/{triggers,judge}.py`, `tests/test_judge.py`.
  - Шесть триггеров + 10 % случайных; рубрика и версия; бюджет 100 ₽/мес; калибровка на 30
    сессиях; запрет самооценки.
  - Приёмка: триггеры срабатывают по фикстурам; превышение бюджета выключает судью с
    сообщением; самооценка отвергается; вердикт без калибровки помечается `uncalibrated`.
  - _Requirements: 6.1–6.5_

- [ ] 7. P3: drill-down по сессии
  - Файлы: `src/main.js`, `src/i18n.js`, `styles.css`.
  - Дерево `turn → tool`, TTFT, токены, ошибки инструментов, `interaction`, `join_kind`,
    `liveness`, блок `claimed` рядом с `measured`.
  - Приёмка: клик по сессии открывает дерево с числами, совпадающими со спан-таблицей;
    `claimed` визуально отделён; deep-link на сессию работает.
  - _Requirements: 1.2, 5.5_
