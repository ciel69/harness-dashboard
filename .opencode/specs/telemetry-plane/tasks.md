# Implementation Plan: telemetry-plane

Mode: stabilize

_Tests: yes_

## Overview

Сессии становятся корнем трассировки, рантаймы подключаются адаптерами с общим контрактом,
спаны хранятся в `harness.db` (schema v2), KPI агентов считаются по контракту владельца,
аномалии разбирает судья с бюджетом.

**Порядок: третья спека.** После `backend-structure` (куда кладётся код) и `money-truth` (деньги
в KPI должны быть верными до того, как их увидят агенты).

Половина задач — **доработки харнесса**, а не дашборда: без них трассировка формально работает, но
привязка сессии к диспатчу остаётся догадкой, спаны никто не пишет в журнал, а блок `METRICS:`
неоткуда прочитать.

## Task Dependency Graph

```
{
  "waves": [
    {
      "id": "T1",
      "tasks": [
        "1"
      ],
      "dependsOn": []
    },
    {
      "id": "T2",
      "tasks": [
        "2",
        "3",
        "4"
      ],
      "dependsOn": [
        "T1"
      ]
    },
    {
      "id": "T3",
      "tasks": [
        "5",
        "6"
      ],
      "dependsOn": [
        "T2"
      ]
    },
    {
      "id": "T4",
      "tasks": [
        "7",
        "8",
        "16"
      ],
      "dependsOn": [
        "T3"
      ]
    },
    {
      "id": "T5",
      "tasks": [
        "9",
        "17"
      ],
      "dependsOn": [
        "T4"
      ]
    },
    {
      "id": "T6",
      "tasks": [
        "10",
        "18"
      ],
      "dependsOn": [
        "T5"
      ]
    },
    {
      "id": "T7",
      "tasks": [
        "11",
        "14"
      ],
      "dependsOn": [
        "T6"
      ]
    },
    {
      "id": "T8",
      "tasks": [
        "12",
        "15"
      ],
      "dependsOn": [
        "T7"
      ]
    },
    {
      "id": "T9",
      "tasks": [
        "13",
        "19"
      ],
      "dependsOn": [
        "T8"
      ]
    },
    {
      "id": "T10",
      "tasks": [
        "20"
      ],
      "dependsOn": [
        "T9"
      ]
    }
  ]
}
```

1 и 2 — блокирующие: без писателя нет таблиц, без маркера нет точной привязки.
7 (плагин) идёт сразу после 6 (адаптер): живой слой даёт спаны инструментов и разрешений в
реальном времени, а история нужна для бэкфилла и денег — это разные вопросы, и порядок между ними
не случаен.
11–13 (эффективность: агрегация, матрица, версия v2) стоят сразу после экрана Agents: это его второй режим, а не отдельный экран.
15→18 — петля улучшения: логи дают материал, бандл его ограничивает, аналитик предлагает,
панель показывает. Порядок жёсткий: бандл без логов соберётся пустым, а аналитик без бандла
прочитает транскрипты и сожжёт больше, чем сэкономит.



## Tasks

- [ ] 1. Писатель: схема v2 и команды для спанов
  - Файлы: `scripts/harness-db.py` (или `harness/journal_writer.py` после W8),
    `tests/test_harness_db.py`, `tests/fixtures/spans/**`.
  - Миграция v1→v2 без потери данных: `sessions`, `spans`, `judgements`, `telemetry_meta`,
    колонки `dispatches.session_id/join_kind/capability`. Новые команды `session`, `span`,
    `judgement`, `telemetry-meta`; upsert по ключу; при недоступной базе — код 3 и outbox.
  - Приёмка: `init` на копии живой базы создаёт v2 и сохраняет все строки; повторный `span` не
    плодит строк; недоступная база даёт код 3 и запись в `harness-db-outbox.jsonl`; старые тесты
    `test_harness_db.py` зелёные без правок.
  - _Requirements: 2.1, 2.2, 7.4_

- [ ] 2. Маркер диспатча в лаунчере
  - Файлы: `C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1` (вне git; снимок фрагмента в
    `.opencode/specs/telemetry-plane/orca-marker-snippet.ps1`).
  - `start`: запись `.harness/dispatch.json` в worktree + `HARNESS_DISPATCH_ID` в окружение
    раннера; закрытие диспатча/задачи — удаление маркера. Ошибка записи не валит диспатч.
  - Приёмка: после `start` маркер существует и содержит `dispatchId`/`taskKey`; после `close`
    маркера нет; диспатч на 890 исторических задач не ломается (маркер пишется только при
    запуске); при read-only worktree — предупреждение и продолжение.
  - _Requirements: 7.1, 7.2, 4.4_

- [ ] 3. Сессии из существующих данных
  - Файлы: `harness/sources/sessions.py`, `harness/views/sessions.py`,
    `tests/test_sessions_origin.py`.
  - `origin`, `repo`, `purpose`, `models[]`, `liveness` из `overhead` + журнала; деньги — по
    `money-rules` (сорта, а не одна колонка).
  - Приёмка: эта сессия (`ses_e071…`) видна как `interactive` в `harness-dashboard` с заголовком
    в `purpose`; 47 сессий каталога отдельной строкой; 234 «running» распадаются на живые и
    `stale`; сессии с `parent_id` — `subagent`.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 2.4_

- [ ] 4. Контракт адаптера, реестр и `envelope`
  - Файлы: `harness/sources/runtimes/base.py`, `_stubs.py`, `tests/test_adapter_contract.py`.
  - `probe/sessions/spans/capability`, декоратор регистрации, `envelope`, заглушки claude и codex
    с `available: false`, фикстуры-образцы их транскриптов.
  - Приёмка: неизвестный рантайм даёт сессию без спанов и `capability: envelope`; AST-тест
    доказывает, что ядро не содержит имён рантаймов; заглушки возвращают `available: false`.
  - _Requirements: 3.1, 3.2, 3.3_

- [ ] 5. Ingest и расписание
  - Файлы: `harness/telemetry/ingest.py`, `C:\Users\alex4\.config\opencode\scripts\harness-sync.ps1`
    (вне git; снимок в спеке), `tests/test_ingest.py`.
  - Чтение хвоста по `telemetry_meta`, запись через писатель, идемпотентность; вызов из
    `harness-sync.ps1` рядом с текущим продюсером; lock уже есть.
  - Приёмка: два прогона на одном окне не меняют число строк; новый диспатч появляется в `spans`
    в пределах одного такта синхронизации; при отсутствии `ccusage` или базы ingest не падает.
  - _Requirements: 7.5, 7.6, 2.2_

- [ ] 6. Адаптер opencode и сверка `ccusage`
  - Файлы: `harness/sources/runtimes/opencode.py`, `harness/sources/external/ccusage.py`,
    `scripts/harness-telemetry-check.ps1`, `tests/test_adapter_opencode.py`.
  - Сессии из `opencode.db`; спаны `turn`/`tool`; сверка токенов с `session_v2` и с `ccusage`.
  - Приёмка: сумма спанов `turn` равна `session_v2.tokens_*`; `tokenAgreement` 100 % на 17
    сопоставимых сессиях; `token-drift` валит проверку с кодом 1, `rate-drift` печатается, но не
    валит; маркер даёт `join_kind = session-id` на свежем диспатче.
  - _Requirements: 3.4, 2.2, 2.3, 4.1_

- [ ] 7. Плагин OpenCode (живой слой)
  - Файлы: `~/.config/opencode/plugins/harness-spans.js` (вне git; снимок в
    `.opencode/specs/telemetry-plane/opencode-plugin-snippet.js`), `harness/telemetry/live.py`
    (читатель спула), `tests/test_live_spans.py`.
  - Второй плагин рядом с `orca-opencode-status.js`, не заменяя его: подписка на
    `session.next.tool.called`, `session.next.tool.progress`, `message.updated`
    (`part.type="tool"`), `permission.asked`/`replied`, `question.*`, `session.idle`; запись
    спана одной строкой JSON в `state/harness-spans.jsonl`.
  - Приёмка: вызов `shell` в живой сессии даёт спан с `tool_name`, `status`, `duration_ms`;
    MCP-вызов даёт `mcp.server` и `mcp.tool` раздельно; `permission.asked` без ответа через
    10 минут закрывается `timeout`; плагин Орки продолжает работать (воркер по-прежнему
    сообщает `worker_done`); без плагина всё падает обратно на транскрипт.
  - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 4.1_

- [ ] 8. Адаптер Kiro
  - Файлы: `harness/sources/runtimes/kiro.py`, `tests/test_adapter_kiro.py`.
  - `turn_start`/`turn_end`, `tool_call`/`tool_result` (`success`, `durationMs`),
    `pending_interaction` → `interaction`, `usage_summary` → кредиты финальным значением.
  - Приёмка: число спанов совпадает с событиями фикстуры; TTFT помечен `estimated`;
    `tool_error_rate` считается; кредиты — финальные, не сумма.
  - _Requirements: 2.3, 3.2_

- [ ] 9. `reportTail` и разбор блока `METRICS:`
  - Файлы: `C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1` (вне git; снимок в спеке),
    `harness/telemetry/claims.py`, `tests/test_claims.py`.
  - На завершении диспатча — сохранить последние ≤8 КБ вывода в запись; парсер `METRICS:` →
    `capability: "claimed"`; отсутствие блока → `claim_missing` (если у агента не `report:false`).
  - Приёмка: диспатч с блоком даёт `claimed`-значения и `claim_accuracy`; без блока —
    `claim_missing`; отчёт в 20 КБ обрезается, не ломая запись; `orca-orch read` не меняется по
    форме.
  - _Requirements: 5.4, 5.5, 7.3_

- [ ] 10. Контракт KPI и экран Agents
  - Файлы: `harness/views/agents.py`, `harness-agents.jsonl` (образец в спеке), `src/main.js`,
    `src/i18n.js`, `styles.css`.
  - Чтение контракта; агрегация только по `origin = dispatch` и сильной привязке; строка
    «владелец», строка возможностей, «нет в рантайме», «KPI частичный».
  - Приёмка: агенты из файла видны с KPI; интерактивные сессии в KPI не входят; при отсутствии
    возможности ячейка говорит «нет в рантайме»; unknown-рантайм показывает конверт.
  - _Requirements: 5.1, 5.2, 5.3_

- [ ] 11. Эффективность: агрегация по (проект × агент)
  - Файлы: `harness/views/efficiency.py`, `tests/test_efficiency_group.py`.
  - Переиспользовать `bucket_efficiency` (пять трений, `EFF_WEIGHTS`, 0–100) с группой
    `(project, agent)` вместо дня; `rubPerMerge` с ярлыком сорта; `mergeShare`, `spendShare`,
    `efficiencyRatio = mergeShare/spendShare` — рядом, но вне оценки; строка `owner` отдельно.
  - Всё, что отдаётся, помечается версией `v1` (нынешние пять трений леджера).
  - Приёмка: инвариант «Σ по агентам = проект, Σ по проектам = харнесс» зелёный на фикстуре;
    группа с 4 задачами даёт `effScore: null`; группа без мержей даёт `rubPerMerge: null` и
    непустой `spendShare`; суммарная строка агента, работавшего в двух проектах, считается по
    всем строкам, а не как среднее; ни одно число не выводится без `effVersion`; цифры совпадают
    с существующим трендом эффективности на тех же данных.
  - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5, 9.6, 9.10, 9.11, 9.12, 9.15_

- [ ] 12. UI: матрица эффективности и блок проекта
  - Файлы: `src/main.js`, `src/i18n.js`, `styles.css`.
  - Переключатель «суммарно / по проектам»; матрица «агент × проект» с `effScore` и
    `rubPerMerge` в ячейке, строка и столбец «Всего»; на странице проекта — таблица агентов и
    строка `owner`; клик по ячейке открывает сессии пары; бейдж версии у каждого числа.
  - Приёмка: пустая ячейка — прочерк, не `0 %`; «мало данных» на группе меньше 5 задач; строка
    «Всего» совпадает с суммой ячеек; клик открывает список сессий ровно этой пары; бейдж
    `v1`/`v2` виден у каждого числа и в подсказке тренда.
  - _Requirements: 9.7, 9.8, 9.9, 9.12_

- [ ] 13. v2: веса, версия и разрыв тренда
  - Файлы: `harness/views/efficiency.py`, `harness-rules.jsonl` (запись весов),
    `src/main.js`, `tests/test_efficiency_v2.py`.
  - Второй набор трений из спанов и лога (`toolErrorRate`, `turns`, `interruptions`, `selfGate`,
    `retry`, `stalled`) с предварительными весами из раздела 5.6.1; `effVersion` в ответе;
    тренд рвётся на дате перехода с подписью; сравнение `v1` с `v2` блокируется.
  - Приёмка: на данных до появления спанов v2 не считается (нет источника → `null`, не ноль);
    после — обе версии видны; тренд разорван в дату перехода; попытка сравнить `v1` с `v2`
    возвращает отказ, а не разницу; веса зафиксированы в `harness-rules.jsonl` до замера.
  - _Requirements: 9.12, 9.13, 9.14, 9.15, 9.16_


- [ ] 14. Судья
  - Файлы: `harness/telemetry/{triggers,judge}.py`, `tests/test_judge.py`.
  - Шесть триггеров + 10 % случайных; рубрика и версия; бюджет 100 ₽/мес; калибровка на 30
    сессиях; запрет самооценки.
  - Приёмка: триггеры срабатывают по фикстурам; превышение бюджета выключает судью с сообщением;
    самооценка отвергается; вердикт без калибровки помечается `uncalibrated`.
  - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5_

- [ ] 15. Drill-down по сессии
  - Файлы: `src/main.js`, `src/i18n.js`, `styles.css`.
  - Дерево `turn → tool`, TTFT, токены, ошибки инструментов, `interaction`, `join_kind`,
    `liveness`, блок `claimed` рядом с `measured`.
  - Приёмка: числа в дереве совпадают со спанами; `claimed` визуально отделён; deep-link на
    сессию работает.
  - _Requirements: 1.2, 5.5_

- [ ] 16. Источник логов: ошибки и ретраи провайдера
  - Файлы: `harness/sources/logs.py`, `tests/test_logs.py`.
  - Разбор logfmt из `~/.local/share/opencode/log/opencode.log` и `~/.kiro/logs/*/kiro.log`;
    классификация `error_class` (`provider-5xx`, `usage-limit`, `timeout`, `transport`, `mcp`,
    `catalog`); строки без `directory`/`run` — без адреса, но в счётчике; `status` спана лог не
    переопределяет.
  - Приёмка: 48 МБ живого лога разбираются меньше чем за 2 с; `ECONNRESET` у MCP не попадает в
    `provider-5xx_per_1k`; `429` и `retrying` считаются отдельно; на экране есть «без сессии»
    вместо догадки по времени; при отсутствии каталога логов — пустое состояние, не ошибка.
  - _Requirements: 2.3, 8.4_

- [ ] 17. Бандл для аналитика
  - Файлы: `harness/telemetry/bundle.py`, `scripts/harness-bundle.ps1` (вне git; снимок в спеке),
    `tests/test_bundle.py`.
  - Пять частей (`scope`, `numbers`, `evidence`, `inventory`, `history`), детерминированный вывод,
    бюджет 60 тыс. токенов с урезанием только `evidence`; `inventory` — пути и `sha256`.
  - Приёмка: два прогона на одном окне дают побайтово одинаковый файл; бандл по агенту `reviewer`
    содержит ошибки инструментов, ретраи трёх уровней и топ-10 худших сессий; при превышении
    бюджета режется только `evidence`; в `inventory` нет содержимого файлов, только пути и хэши;
    бандл собирается без сети и без запуска моделей.
  - _Requirements: 10.2, 10.3, 10.4_

- [ ] 18. Агент-аналитик `harness-analyst`
  - Файлы: `~/.config/opencode/opencode.jsonc` (профиль агента, вне git), `docs/harness-improvement.md`,
    `state/harness-proposals/` (выход).
  - Роль read-only: читает бандл и репозиторий, пишет только предложения; формат предложения —
    наблюдение с числами, причина, правка (файл + что менять), ожидаемый эффект, способ замера;
    запуск не чаще раза в неделю со стоимостью в `costs`.
  - Приёмка: на реальном бандле агент выдаёт ≥ 3 предложения, у каждого есть числа и конкретный
    файл; попытка выдать предложение без чисел отклоняется приёмкой; агент не меняет ни одного
    файла правил, скиллов и скриптов (проверяется `git status` после прогона); стоимость прогона
    видна в `costs`.
  - _Requirements: 10.5, 10.6, 10.7, 10.8, 10.9, 10.10_

- [ ] 19. UI: панель логов и список предложений
  - Файлы: `src/main.js`, `src/i18n.js`, `styles.css`.
  - Панель логов по агенту (фильтр по агенту и окну, разбивка `error_class`, ретраи по уровням,
    «без сессии» отдельно, переход в сессию); список `harness-proposals` со статусом `proposed` и
    ссылкой на окно замера.
  - Приёмка: панель и бандл показывают одни и те же числа на одном окне; переход из строки лога
    открывает ровно ту сессию; предложение без принятия видно как `proposed`, после принятия
    `harness-review.ps1` — как `active` с датой.
  - _Requirements: 10.1, 10.8_

- [ ] 20. (отложено, P2) Спyл хуков для claude и codex
  - Файлы: `harness/telemetry/hooks.py`, `~/.config/opencode/hooks/*.cmd` (вне git).
  - Своя обёртка в цепочке хуков пишет событие в `state/harness-hooks.jsonl` и не мешает обёртке
    Орки. Сейчас не делается: в диспатчах Орки этих рантаймов 2 против 890.
  - Приёмка (когда возьмётся): хук даёт `join_kind = hook`; без спула привязка остаётся
    `dir-window` и это видно в строке.
  - _Requirements: 7.7_
