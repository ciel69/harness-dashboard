# Requirements: metrics-sections

Scope: одна единица — три новые секции payload (`summary.agents`, `summary.stall`, `summary.kiro`) в реестре, с бюджетом построения, слоистой чистотой и обновлением паритета.

## Goal

Потребитель (бот Harness Boss) читает только секции дашборда. Три среза — роли, простой, Kiro — не опубликованы, поэтому бот читает SQLite и стор Kiro четырьмя парсерами. Нужно: опубликовать их секциями с фиксированной формой, флагами и бюджетом, не нарушив слои и не переполнив модули.

## Non-Goals

- Правда в ingest (`reconcile`, Kiro-сессии, `caller`) — спеки `metrics-reconcile`, `metrics-kiro-ingest`, `metrics-caller`; секции читают журнал, а не стор.
- Реальное сокращение чтения при `--sections` (payload строится целиком): отдельная работа; здесь фиксируется только наблюдаемое — ответ содержит запрошенное.
- UI-отрисовка новых секций.
- Запись `harness-role-calls.jsonl` (отложенная спека `role-invocations`): `calls` публикуется пустым списком, если файла нет.

## Requirements

### Requirement 1: `summary.agents`

#### Acceptance Criteria

1. Секция перечисляет каждую роль из профилей и каждую роль из журнала; профили читаются из блока `agent` конфига `opencode.jsonc` (канонический ключ; в этом чекауте рядом есть блок `agents` с описаниями — он читается первым, если присутствует), из `~/.config/opencode/agents/*.md` и `~/.kiro/agents/*.json`; для каждой роли — источник, путь, модель, байты промпта, скиллы, описание.
2. Данные о вызывающем берутся из `session_facts` и `views/sessions.caller_of` (спека `metrics-caller`), а не из `snapshot.sessions`: там лежит денежное чтение, а `caller` в нём не существует. Строки журнала для резолва родителей и для Kiro приходят из `snapshot.journal_sessions`. Задача 2 этой спеки зависит от задачи 2 `metrics-caller`.
3. Для каждой роли публикуются `dispatches`, `failed`, `p50Minutes`, `p90Minutes`, `rub`, `credits`, `tasks`, `merged`, `gates` (`approved`/`total`/`verdicts`), `toolErrorsPerSession`, `lastUsed`, `models`.
4. В p50/p90 входят только диспатчи с реальным завершением (`finished_at` заполнен, `status` не `unknown`); строки `unknown` не участвуют. В `dispatches` они входят, в `failed` — нет: `failed` считает только явные провалы (`exit_code IS NOT NULL AND exit_code != 0`, или `status` из `failed`/`crashed`). Условие `IS NOT NULL` обязательно: в Python `None != 0` истинно, и все reconciled-строки с пустым `exit_code` попали бы в провалы.
5. Флаги: `F` провалы ≥20% при ≥5 диспатчах; `S` p90 > 30 мин при ≥5 диспатчах; `T` ≥0.5 tool-ошибок на сессию; `G` одобрений <50% при `total ≥ 1`; `H` промпт >24 КБ; `D` нет описания только у профилей-файлов (встроенные агенты конфига не флагуются); `M` нет модели в Kiro-профиле; `U` не использовалась дольше окна; к каждому флагу — `reason`.
6. `calls` — список по паре «модель × вызывающий» из `harness-role-calls.jsonl` (отдельная метка источника `roleCalls`); при отсутствии файла — пустой список без ошибки.
7. Окно по умолчанию — 30 дней; секция не `lazy`; добавка к построению payload на текущем сторе не больше 2.0 с (база: 19.7 с, 470 задач, 2976 сессий) и измеряется отдельной задачей.

### Requirement 2: `summary.stall`

#### Acceptance Criteria

1. Для каждого репозитория с ≥3 диспатчами в окне публикуются `spanHours`, `busyHours`, `idleHours`, `busyPct`; окно по умолчанию — 7 дней.
2. Провал — разрыв ≥0.5 ч между объединёнными интервалами; публикуются пять крупнейших с `hours`, `from`, `to`, `openTasks`.
3. При равной длительности провалы упорядочиваются по началу по возрастанию.
4. `stuckRunning` — число диспатчей в `running` старше 6 часов и возраст самого старого в часах.
5. Интервал диспатча без `finished_at` ограничивается 15 минутами от `started_at`; то же ограничение применяется к строкам `status='unknown'`, чтобы reconcile-оценки не считались часами занятости.
6. Секция не `lazy`; значения на фикстуре совпадают с независимым пересчётом тех же правил.

### Requirement 3: `summary.kiro`

#### Acceptance Criteria

1. Секция читает **журнал** — `snapshot.journal_sessions` (метка `journalSessions`, читатель строк `sessions` из `harness/sources/journal.py`), а не `harness/sources` из `views`: слоистое правило запрещает импорт `harness.sources` во `views` (кроме `views/state.py`). Поле `journalSessions` добавляется в `Snapshot` в задаче 1 и используется также спекой `metrics-caller`.
2. Публикуются группы по виду (`spec` | `dispatch` | `other`), модели и дню: `sessions`, `failed`, `ungraded`, `credits`, `rubEstimated`. Вид определяется по `sessions.purpose` (ingest кладёт туда заголовок сессии): `dispatch[\\/]spec-` → `spec`, `dispatch[\\/].*brief-` → `dispatch`, иначе `other`; поле `method='purpose'`. Регулярка подтверждается на живых значениях `title`: минимум одна группа `spec` и одна `dispatch` в отчёте проверки.
3. `failed` в группе — сессии с `dispatch_id`, у которых соответствующий `dispatches` имеет `exit_code IS NOT NULL AND exit_code != 0` или `status` из `failed`/`crashed`; сессии без `dispatch_id` (интерактивные) в `failed` не попадают и считаются в `ungraded`.
4. Курс: `ratePerCredit = rub / credits` выбранного `rateRef` из `credits.valuation.rateRefs` (путь из payload `summary.credits`), выбирается `rateRef` с максимальным `credits`, при равенстве — по возрастанию `rateRef`. При отсутствии — константа 1.6446 с `estimated=true`.
5. Отсутствие Kiro-строк в журнале даёт пустые списки и warning `kiro-empty`; это не ошибка.
6. Кредиты Kiro в секции не складываются с `cost.creditsRub`: поле `note` содержит явный запрет такой интерпретации.
7. Секция `lazy`; `SectionSpec.sources` включает `ledger`, `journalSessions`, `dispatches`, `pricing`, `profiles`, `roleCalls`. Метка `journalSessions` — единственная для строк журнала `sessions`: `summary.sessions` тоже переходит на неё (`("sessionFacts", "journalSessions")`), чтобы реестр видел одно чтение, а не два.

### Requirement 4: Реестр и паритет

#### Acceptance Criteria

1. Все три секции присутствуют в `SECTION_REGISTRY` и в payload; `tests/test_sections.py` зелёный.
2. `--dump-state --sections summary.agents` возвращает только запрошенную секцию плюс `revision` и `generatedAt`.
3. Ни один существующий ключ payload не удаляется и не переименовывается.
4. Golden обновляется отдельной задачей; в отчёте перечислены добавленные ключи и их типы; отрицательный тест падает на старом golden.
5. `py -3 serve.py --selftest` зелёный и укладывается в 60 секунд на текущем сторе (база 21.9 с).

### Requirement 5: Бюджет модулей и слои

#### Acceptance Criteria

1. Каждый новый модуль не больше 400 строк.
2. `harness/views/summary.py` (399 строк) уменьшается: из него выносятся `_iso_week_start` и блок `limits`, результат ≤390 строк до добавления трёх ключей; после добавления — ≤400. Правки `metrics-caller` меняют в `summary.py` только существующую строку вызова и строк не добавляют, поэтому бюджет остаётся достижимым.
3. `views/*` не импортирует `harness.sources` (кроме `views/state.py`); профили читаются через размеченный источник `Snapshot`, добавленный в `SectionSpec.sources`.
4. `tests/test_module_budget.py`, `tests/test_layering.py` зелёные после каждой задачи.
