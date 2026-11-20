# Requirements: telemetry-plane

Scope: сбор и хранение телеметрии (сессии, спаны, KPI, эффективность, логи, аналитик) поверх `harness/`.

## Цель

Дашборд должен видеть работу агентов внутри сессии, а не только конверт задачи. Корень
трассировки — **сессия** (диспатч — её частный случай), потому что больше половины агентской
работы не имеет записи диспатча: 2 270 сессий opencode против 674 диспатчей на нём, 432 сессии
Kiro против 216.

Нормативные документы: `docs/telemetry-plane.md` (что собираем), `docs/money-rules.md` (деньги).

Основание: эта самая сессия видна в `overhead` как `session:ses_e071…`, без диспатча, без роли,
без задачи и без измеренного рубля; оценка падает в `null` из-за имени модели `…-1017-think`
против `…-1017` в леджере.

### Requirement 1: Сессия как корень трассировки

#### Acceptance Criteria

1. WHEN читается любая сессия рантайма THE она SHALL получить `origin` из множества
   `dispatch | interactive | automation | subagent | probe`.
2. WHEN у сессии есть `dispatch_id` THE `origin` SHALL быть `dispatch`, а `role` — из диспатча;
   WHEN диспатча нет THE `origin` SHALL определяться каталогом и родителем
   (`parent_id` → `subagent`, каталог вне worktree задачи и без родителя → `interactive`).
3. WHEN каталог сессии указывает на проект THE `repo` SHALL быть заполнен по правилу
   `money-truth` 2.1; неизвестный каталог → `null`, а не выдуманное имя.
4. WHEN у сессии есть заголовок (`session_v2.title`) THE `purpose` SHALL быть его нормализованным
   значением; WHEN заголовка нет — первый пользовательский текст, усечённый до 120 символов.
5. WHEN сессия меняет модель THE `models[]` SHALL содержать все модели, а `model` — последнюю.
6. WHEN статус задачи в Орке `running` THE `liveness` SHALL быть `live` только если процесс жив
   И последнее сообщение сессии свежее 5 минут; иначе `stale` с возрастом.

### Requirement 2: Хранение спанов

#### Acceptance Criteria

1. WHEN создаётся схема версии 2 THE `harness.db` SHALL получить таблицы `sessions`, `spans`,
   `judgements`, `telemetry_meta` и колонки `dispatches.session_id`, `join_kind`, `capability`,
   не ломая версию 1.
2. WHEN пишется спан THE ключ SHALL быть `<runtime>:<session_id>:<kind>:<ordinal>`; повторный
   разбор того же транскрипта SHALL NOT плодить строки.
3. WHEN рантайм не отдаёт величину (TTFT у Kiro, деньги у Claude) THE поле SHALL быть `null`,
   а не `0`.
4. WHEN считаются деньги сессии THE они SHALL подчиняться `money-rules`: `cost_rub` +
   `cost_kind` (`measured | estimate | covered-by-residual | unknown`).

### Requirement 3: Контракт адаптера

#### Acceptance Criteria

1. WHEN добавляется рантайм THE он SHALL реализовать `probe()`, `sessions(since)`,
   `spans(session)`, `capability` и зарегистрироваться одним декоратором; ядро SHALL NOT знать
   имён рантаймов.
2. WHEN рантайм неизвестен THE `envelope`-адаптер SHALL вернуть сессии без спанов,
   `capability: "envelope"`, и SHALL NOT бросать исключений.
3. WHEN `probe()` возвращает `available: false` THE дашборд SHALL показать «нет в рантайме», а
   не `0` и не ошибку.
4. WHEN адаптер opencode читает данные THE токены сессии SHALL совпадать с материализованными
   `session_v2.tokens_*`; расхождение — дефект адаптера.

### Requirement 4: Привязка сессии к диспатчу

#### Acceptance Criteria

1. WHEN привязка возможна THE порядок SHALL быть: `session-id` (1.0) → `hook` (0.9) →
   `dir-window` (0.8) → `dir` (0.5) → `none` (0.0), и `join_kind` попадает в строку.
2. WHEN привязка `dir-window` THE условие SHALL быть: каталог равен worktree задачи И создание
   сессии в окне `[startedAt−60 c, finishedAt+120 c]`.
3. WHEN привязка `none` THE сессия SHALL попадать в overhead и SHALL NOT приписываться задаче.
4. WHEN лаунчер пишет `.harness/dispatch.json` в worktree THE привязка SHALL быть `session-id` или
   `hook`; отсутствие маркера — предупреждение, а не догадка.

### Requirement 5: Метрики и контракт агентов

#### Acceptance Criteria

1. WHEN считается KPI агента THE выборка SHALL ограничиваться `origin = dispatch` и
   `join_kind ∈ {session-id, hook}`.
2. WHEN у рантайма нет возможности THE ячейка SHALL печатать «нет в рантайме», а строка агента —
   «KPI частичный: 3 из 4».
3. WHEN в контракте `harness-agents.jsonl` нет агента THE его KPI SHALL NOT считаться (файл
   принадлежит владельцу, дашборд только читает).
4. WHEN воркер закончил отчёт без блока `METRICS:` THE диспатч SHALL получить нарушение
   `claim_missing` (если у агента не `"report": false`).
5. WHEN блок `METRICS:` есть THE его значения SHALL храниться с `capability: "claimed"` и
   показываться отдельно от `measured`; расхождение даёт метрику `claim_accuracy`.

### Requirement 6: LLM-as-judge

#### Acceptance Criteria

1. WHEN сессия попадает в разбор THE условие SHALL быть одно из шести: провал гейта,
   `tool_error_rate > 5 %`, `tool_repeat_max > 10`, цена выше p90, `interventions > 0`,
   `error_class = usage-limit`; плюс 10 % случайных и ручная кнопка.
2. WHEN судья выносит вердикт THE он SHALL сохраняться в `judgements` с `rubric_version`,
   `rationale` (цитаты, не пересказ) и стоимостью прогона.
3. WHEN суммарная трата судьи достигает 100 ₽/мес THE он SHALL выключиться и сказать об этом.
4. WHEN ответы судьи расходятся с ручной разметкой больше чем на 20 % THE вердикты SHALL
   помечаться `uncalibrated` и не входить в KPI.
5. WHEN судья оценивает сессию той же модели, что он сам THE он SHALL отказаться (правило P7).

### Requirement 7: Доработки харнесса (без них трассировка неверна)

Дашборд может правильно показать только то, что харнесс правильно записал. Эти изменения
трогают `orca-orch.ps1`, `harness-sync.ps1` и `harness-db.py`, а не сервер.

#### Acceptance Criteria

1. WHEN `orca-orch start` создаёт диспатч THE он SHALL записать в worktree
   `.harness/dispatch.json` (`dispatchId, taskKey, role, agent, runtime, model, startedAt`) и
   выставить `HARNESS_DISPATCH_ID` в окружение рантайма; WHEN диспатч закрыт THE маркер SHALL
   быть удалён.
2. WHEN маркер найден адаптером THE привязка SHALL быть `session-id` (1.0); WHEN маркера нет THE
   привязка SHALL деградировать до `dir-window`/`dir` и SHALL NOT выдавать 1.0.
3. WHEN диспатч завершается THE `orca-orch` SHALL сохранить хвост вывода в запись диспатча
   (`reportTail`, не больше 8 КБ), чтобы блок `METRICS:` читался без живого терминала.
4. WHEN `harness-db.py` получает команды `session`, `span`, `judgement`, `telemetry-meta` THE он
   SHALL остаться **единственным писателем**; при недоступной базе — код 3 и строка в outbox, как
   для существующих команд.
5. WHEN `harness-sync.ps1` срабатывает по расписанию THE он SHALL вызывать ingest спанов, а
   ingest SHALL читать только хвост по watermark `telemetry_meta`.
6. WHEN ingest запускается дважды на одном окне THE число строк в `spans` SHALL NOT измениться.
7. WHEN рантайм пишет хук THE его события SHALL попадать в `state/harness-hooks.jsonl`
   (спул), даже если дашборд не запущен; WHEN спула нет THE `join_kind` SHALL быть `dir-window`,
   а не `hook`.

### Requirement 8: Живой слой (плагин и хуки)

Транскрипт отвечает «что было» и даёт деньги; живой слой отвечает «что происходит» и даёт
инструменты, MCP и разрешения. Это разные вопросы, и слои не заменяют друг друга.

#### Acceptance Criteria

1. WHEN установлен плагин OpenCode THE события `session.next.tool.called`,
   `session.next.tool.progress`, `message.updated` (`part.type = "tool"`), `permission.asked`,
   `question.asked`, `session.idle` SHALL попадать в `state/harness-spans.jsonl` в виде спанов,
   не мешая плагину Орки (`orca-opencode-status.js`) и не заменяя его.
2. WHEN инструмент завершился THE спан SHALL содержать `tool_name`, `tool_call_id`, `status`
   (`ok|error`), `duration_ms` и `parent_span_id` хода; WHEN вызов MCP THE — `mcp.server` и
   `mcp.tool` раздельно.
3. WHEN пришло `permission.asked` THE спан `interaction` SHALL быть закрыт только парным
   `permission.replied`; WHEN ответа нет дольше 10 минут — `status: "timeout"`.
4. WHEN записи плагина нет (рантайм без хука) THE работа SHALL продолжаться на транскрипте, а
   `join_kind` честно остаётся `dir-window`/`dir`.
5. WHEN спаны из плагина и из транскрипта описывают одно и то же THE ключ SHALL совпадать
   (`<runtime>:<session>:tool:<callID>`), и запись SHALL быть идемпотентной.
6. WHEN добавляется RAG любой формы (MCP-сервер, свой код, внешний сервис) THE спан SHALL
   использовать `kind = "retriever"` с атрибутами `retriever.top_k`, `retriever.returned`,
   `retriever.score_max` и без изменения схемы.
7. WHEN спаны экспортируются наружу THE `openinference.span.kind` SHALL быть заполнен из нашего
   `kind` по таблице соответствия, а `cost` SHALL NOT экспортироваться.

### Requirement 9: Эффективность по агентам и проектам

#### Acceptance Criteria

1. WHEN считается эффективность THE она SHALL использовать существующее определение
   `bucket_efficiency` (пять трений, веса `EFF_WEIGHTS`, 0–100) без второго процента; группы —
   `(project, agent)` вместо дня.
2. WHEN группа меньше 5 закрытых задач THE `effScore` SHALL быть `null` и «мало данных», а не
   число по двум точкам.
3. WHEN в группе нет merged-тасков THE `rubPerMerge` SHALL быть `null`, а `spendShare` SHALL всё
   равно считаться.
4. WHEN агент работал в нескольких проектах THE его суммарная строка SHALL считаться по всем его
   строкам, а НЕ как среднее проектов.
5. WHEN считаются итоги THE сумма по агентам SHALL равняться проекту, а сумма по проектам —
   харнессу; оба инварианта проверяются тестом.
6. WHEN в проекте есть интерактивные сессии THE они SHALL показываться строкой `owner` и SHALL
   NOT входить ни в один агент, ни в `effScore`.
7. WHEN экран открыт THE SHALL быть два режима — «суммарно» (строка на агента) и «по проектам»
   (матрица «агент × проект» со строкой и столбцом «Всего»).
8. WHEN ячейка пустая (агент в проекте не работал) THE вывод SHALL быть прочерк, а не `0 %`.
9. WHEN клик по ячейке THE SHALL открываться сессии этой пары «проект × агент» за окно.
10. WHEN считается `efficiencyRatio` THE он SHALL быть `mergeShare / spendShare` и SHALL NOT
    входить в `effScore`.
11. WHEN деньги в группе имеют сорт `estimate` THE `rubPerMerge` SHALL нести тот же ярлык, а
    `efficiencyRatio` SHALL быть помечен «по оценке».
12. WHEN показывается `effScore` THE рядом SHALL стоять версия (`v1` — пять трений леджера,
    `v2` — плюс шесть трений телеметрии); число без версии SHALL NOT выводиться.
13. WHEN рисуется тренд эффективности THE линия SHALL рваться на дате перехода v1 → v2 с подписью
    «сменилось определение»; SHALL NOT строиться непрерывная кривая через смену версии.
14. WHEN сравниваются два агента или две группы THE оба числа SHALL быть одной версии; сравнение
    `v1` с `v2` SHALL быть запрещено.
15. WHEN вводится v2 THE история v1 SHALL оставаться пересчитанной по старым весам; SHALL NOT
    пересчитываться новыми.
16. WHEN утверждаются веса v2 THE они SHALL быть зафиксированы до первого замера и записаны в
    `harness-rules.jsonl`.

### Requirement 10: Логи по агенту и цикл улучшения

#### Acceptance Criteria

1. WHEN открыт экран Agents THE SHALL быть панель логов по выбранному агенту и окну: разбивка
   `error_class`, ретраи по трём уровням (диспатч / ход / провайдер), TTFT p50/p90, инструменты
   по именам; строки без сессии показываются отдельно, а не приписываются по времени.
2. WHEN собирается бандл для аналитика THE он SHALL быть детерминированным (тот же вход → тот же
   файл) и состоять из пяти частей: `scope`, `numbers`, `evidence`, `inventory`, `history`.
3. WHEN бандл превышает бюджет THE урезание SHALL идти только за счёт `evidence`; `numbers`,
   `inventory` и `history` SHALL NOT урезаться.
4. WHEN бандл содержит `inventory` THE в нём SHALL быть только пути и `sha256` правил, скиллов,
   профилей агентов и скриптов — без содержимого.
5. WHEN работает агент `harness-analyst` THE он SHALL быть read-only и SHALL писать только в
   `state/harness-proposals/<date>-<agent>.md`.
6. WHEN предложение сформировано THE оно SHALL содержать наблюдение с числами, причину,
   конкретную правку (файл + что менять), ожидаемый эффект и способ замера на том же окне.
7. WHEN предложение приходит без числа-доказательства THE приёмка SHALL его отклонить.
8. WHEN предложение принимается THE оно SHALL попадать в реестр как `proposed`; `active`
   становится только после замера до/после.
9. WHEN аналитик оценивает правила THE модель аналитика SHALL NOT быть той моделью, чьи правила
   правятся, и аналитик SHALL NOT утверждать свои предложения.
10. WHEN цикл запускается THE он SHALL запускаться не чаще раза в неделю и записывать свою
    стоимость в `costs`.

## Non-Goals
- Не строим real-time (отдельная спека `realtime`).
- Не читаем claude и codex адаптерами (фаза P2 отложена; контракт и заглушки — здесь).
- Не заменяем Орку и не переносим её состояние.
- Не храним тексты промптов и ответов в спанах.
