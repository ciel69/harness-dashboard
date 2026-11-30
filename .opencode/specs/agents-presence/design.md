# Design: agents-presence

## Overview

«Кто работает сейчас» — вопрос по сессии, а не по роли: `summary.agents` считает 30-дневный набор по роли и возраста сессии не знает. Эта спека добавляет один блок, который отвечает на вопрос по строкам журнала, и матрицу «агент × проект» из тех же строк. Страница и навигация — `agents-page`.

| Вопрос | Сегодня | Что добавляется |
|---|---|---|
| Кто работает сейчас и в каком проекте | `summary.sessions` даёт счётчики по репозиториям, без агента и возраста | строки сессий с точным возрастом |
| Карта «агент × проект» | нигде | агрегат из тех же строк |

Требования: `.opencode/specs/agents-presence/requirements.md` (R1–R5).

## Решения

**D-1. Два блока, а не один, и два независимых пути.** `summary.agents` — агрегат за 30 дней по роли; «сейчас» задаётся по сессии и требует `last_event_at`. Сложить их значило бы пересчитывать 30-дневные числа на каждом тике живости. Поэтому `agents.summary` не трогаем, новый блок живёт под **`summary.presence`**, а не внутри `summary.agents`: этим путём владеет `agents.summary` (`collectors/agents.py:52`), вложенность реестр считает конфликтом (`registry.py:64-85`) и бросает `ValueError` на импорте — не поднялся бы ни один блок (`tests/test_blocks_registry.py:98`).

**D-2. Чтение — `journalSessions`, и оно расширяется, а не подменяется широким.** Таблица `sessions` читается под меткой `journalSessions` (`reads.py:50-53`; образец — `collectors/sessions.py:29,38`), а `journal` — диспатчи и гейты; это же значение стоит в опубликованной таблице блоков (`live-dashboard/design.md:148`) и сверяется буквально (`tests/test_blocks_complete.py:144`). Но узкая проекция `SESSION_COLUMNS` (`journal.py:57-61`) не выбирает шесть нужных полей, хотя колонки в таблице есть. Выбор между «взять широкое `journal`» и «расширить узкое чтение» решён в пользу второго: `journal` — тяжёлое чтение ради одной таблицы, а расширение `SESSION_COLUMNS` — это выбор колонок, не миграция и не второй читатель. Поэтому задача правит `harness/sources/journal.py` и добавляет туда ровно шесть имён: `last_event_at`, `liveness`, `repo`, `spec`, `task_key`, `parent_session_id`.

**D-3. Живость — факт, порог — подпись.** `active = ageMinutes <= thresholdMinutes` — единственное правило активности; `liveness` журнала печатается как есть и на `active` не влияет. Смешивать их (как конъюнкцию) значит давать два ответа на один вопрос. Возраст печатается числом всегда, потому что «активен» без числа — догадка.

**D-4. Субагент — своя строка.** `parent_session_id` непустой → отдельная строка с пометкой и родителем. Сворачивание в родителя отвергнуто: вклад `explore`/`reviewer` — это реальная работа, и «свернуть» его значит показать чужую продуктивность как свою.

**D-5. Маски: три пути в `HASH_MASKS`, `VOLATILE` не трогается.** `ageMinutes` (`now − last_event_at`), `active` (выведен из возраста и порога) и `matrix[].live` (счётчик активных) двигаются вместе с часами без правки данных, но снимок снимается с замороженным `--now` (`tests/test_state_parity.py:131`), поэтому в снимке они воспроизводятся и в `VOLATILE` их место дало бы `<volatile>` навсегда. Прецеденты те же: `summary.sessions.detail.items[].liveness_age_minutes` (`volatile.py:106`), `ledger[].claim.minutesSinceStart` (`:110`).

**D-6. Негативные случаи названы до реализации.** `last_event_at` впереди `now` даёт отрицательный возраст; без правила `ageMinutes <= threshold` он стал бы `active: true` — поэтому отрицательный возраст это `active: false` и прочерк вместо числа. `agent`/`role` могут быть `null` (`role` есть только у диспатча, `journal_writer/schema.py:78`) — такая строка печатается прочерком и не ломается.

**D-7. Позиция в графе.** Входящих зависимостей по файлам нет, кроме `sif-block` (общие `registry.py`, `views/volatile.py`, `test_blocks_complete.py`, `test_http.py`, золотые файлы и таблица блоков): порядок ревью — `sif-block`, затем эта спека. От этой спеки зависит `agents-page`: она рисует `summary.presence`.

## Architecture

```
journal.db: sessions ── journalSessions (SESSION_COLUMNS + 6 полей) ──► reads.read("journalSessions").data
                                                                              │
                                                          views/presence.py (rows[], matrix[])
                                                                              ▼
                                                     collector agents.presence → summary.presence
```

### Форма блока

```jsonc
{ "summary": { "presence": {
  "thresholdMinutes": 10,
  "rows": [
    { "agent": "architect", "role": "architect", "runtime": "opencode",
      "models": ["claude-sonnet-5.5"], "repo": "harness-dashboard",
      "spec": "agents-presence", "taskKey": null,
      "ageMinutes": 3, "active": true,
      "subagent": false, "parentSessionId": null, "liveness": "live" }
  ],
  "matrix": [ { "agent": "architect", "repo": "harness-dashboard", "sessions": 4, "live": 1 } ]
} } }
```

`rows[]` — все строки с известным `last_event_at`, включая простаивающие; порядок — `ageMinutes` по возрастанию (без возраста — последними), `agent`, `id`. `matrix[]` — агрегат по тем же строкам. Предупреждения — `BlockResult.warnings`.

### Где что лежит

```
harness/views/presence.py                    новый: rows[] и matrix[] из строк журнала
harness/app/blocks/collectors/presence.py     новый блок agents.presence, needs=("journalSessions",)
harness/sources/journal.py                    SESSION_COLUMNS += шесть полей (выбор колонок, не миграция)
harness/app/blocks/registry.py                "presence" после "agents" + EXPECTED
harness/views/volatile.py                     три пути в HASH_MASKS
tests/test_views_presence.py                  новый: граница, субагент, матрица, негативные случаи
tests/test_blocks_complete.py                 перечень 20 → 21
tests/test_http.py                            фикстура блока и утверждение о масках
tests/fixtures/golden/{state.json,selftest.txt}   снимок пересобран осознанно
```

## Error handling

| Ситуация | Поведение |
|---|---|
| ни одной сессии в журнале | пустой блок (`rows: []`, `matrix: []`), не ошибка и не нули по агентам |
| `last_event_at` отсутствует | `ageMinutes: null`, `active: false`, строка стоит последней |
| `last_event_at` впереди `now` | `active: false`, вместо минут прочерк форматтера; -5 мин не печатается |
| `agent` или `role` = `null` | прочерк в этой ячейке; строка остаётся и считается в `matrix[]` |
| `parent_session_id` указывает на сессию вне выборки | строка помечена «субагент», родитель печатается идентификатором без ссылки |
| `repo` пуст | строка `(catalog)`, как в `summary.sessions` |
| журнал версии 1 (нет таблицы `sessions`) | пустой список от чтения, блок отдаёт пустую коллекцию |

## Testing strategy

| Поведение | Владеющее свидетельство |
|---|---|
| граница 9/11 минут, точный `ageMinutes`, субагент, `(catalog)`, порядок | `tests/test_views_presence.py` |
| негативные случаи: нет метки, метка впереди `now`, `null`-агент, пустой журнал | он же |
| `matrix[]` совпадает с `rows[]` по счёту, `live` — по `active` | он же |
| три пути в `HASH_MASKS` | `tests/test_http.py` с фикстурой блока |
| регистрация и перечень | `tests/test_blocks_registry.py`, `tests/test_blocks_complete.py` |
| снимок и самопроверка | `tests/test_state_parity.py`, `py -3 -m harness --selftest` |

## Границы

Страница, маршрут, i18n и форматирование чисел — `agents-page`. Продуктовые числа роли не пересчитываются (Non-Goal 2). Схема `harness.db` не меняется: расширяется только список колонок существующего чтения.
