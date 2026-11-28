# Implementation Plan: realtime

Status: superseded by `live-dashboard` — the SSE notice channel, `Watcher`, `Bus`, `sse.py` and
`/api/state|/api/events` were removed by `live-dashboard` 18–20; job frames now ride `/api/live`
(`harness/app/handlers/live.py`, `hub.publish_job`, `GET /api/eval-job/<id>`). The requirements and
design below describe the removed channel and are history, not a work item. Task 7 is implemented
through the new transport. Verified by the converge pass 2026-11-28: `GAPS 4` all attributed to this
supersession, no repair tasks added.

Mode: stabilize

_Tests: yes_

## Overview

Дашборд обновляется по событию: сокет несёт уведомление о `revision` и изменившихся секциях,
данные клиент догружает обычным `GET` с `If-None-Match`. Транспорт — общий протокол, SSE первым,
WebSocket вторым.

**Порядок: после `backend-structure` W4 (`StateService` + `SECTION_REGISTRY`) и после
`money-truth`.** Независимо от `telemetry-plane`: её секция добавляется в реестр, когда появится.

## Task Dependency Graph

```
{
  "waves": [
    {
      "id": "R1",
      "tasks": [
        "1"
      ],
      "dependsOn": [
        "backend-structure W4",
        "money-truth"
      ]
    },
    {
      "id": "R2",
      "tasks": [
        "2"
      ],
      "dependsOn": [
        "R1"
      ]
    },
    {
      "id": "R3",
      "tasks": [
        "3"
      ],
      "dependsOn": [
        "R2"
      ]
    },
    {
      "id": "R4",
      "tasks": [
        "4"
      ],
      "dependsOn": [
        "R3"
      ]
    },
    {
      "id": "R5",
      "tasks": [
        "5",
        "6"
      ],
      "dependsOn": [
        "R4"
      ]
    },
    {
      "id": "R6",
      "tasks": [
        "7"
      ],
      "dependsOn": [
        "R5"
      ]
    }
  ]
}
```

## Tasks

- [x] 1. R1: watcher и revision
  - Файлы: `harness/app/realtime/watcher.py`, `tests/test_watcher.py`.
  - Такт 1 с; `fingerprint = (MAX(events.id), {path: (mtime_ns, size)})`; деградация до mtime при
    недоступной базе; `journal: bool` для `hello`.
  - Приёмка: вставка строки в `events` поднимает `revision`; касание файла поднимает; без
    изменений — нет; недоступная база не валит watcher.
  - _Requirements: 2.1, 2.2, 2.3, 2.4_

- [x] 2. R2: шина и протокол
  - Файлы: `harness/app/realtime/protocol.py`, `harness/app/realtime/bus.py`,
    `tests/test_bus.py`.
  - `Envelope`, очередь на 8 сообщений, неблокирующая публикация, «перечитай всё» при
    переполнении, удаление подписчика при разрыве.
  - Приёмка: сообщение меньше 4 КБ; переполнение даёт одно сообщение и пустую очередь; счётчик
    подписчиков возвращается к нулю.
  - _Requirements: 1.2, 4.2, 4.3_

- [x] 3. R3: SSE-эндпоинт
  - Файлы: `harness/app/realtime/sse.py`, `harness/app/handlers/events.py`, `tests/test_realtime.py`.
  - `GET /api/events`, `text/event-stream`, `hello` первым, `ping` каждые 20 с, сброс буфера
    после кадра.
  - Приёмка: `curl` показывает `hello` и `invalidate` при изменении источника; поток не рвётся
    60 секунд; после закрытия подписчик исчезает.
  - _Requirements: 1.1, 1.3, 1.4, 4.1_

- [x] 4. R4: секции, `lazy` и `ETag`
  - Файлы: `harness/views/sections.py`, `harness/app/handlers/state.py`, `tests/test_sections.py`.
  - `?sections=`; `lazy`-секции отсутствуют без запроса; `ETag`/`If-None-Match` → 304.
  - Приёмка: `?sections=tasks` отдаёт только `tasks` + `revision`; `overhead` не входит в
    стартовый ответ; совпадающий `ETag` даёт 304 без тела; тест доказывает точность реестра
    (изменение одного источника → ровно ожидаемые секции).
  - _Requirements: 3.1, 3.2, 3.3, 3.4_

- [x] 5. R5: клиент на событиях
  - Файлы: `src/main.js`, `src/api.js` (новый, если удобнее), `src/state.js`.
  - `EventSource` вместо `setInterval`; `loadSections` с `If-None-Match`; старый таймер остаётся
    за флагом отката.
  - Приёмка: правка `tasks.md` в проекте меняет экран без нажатия Refresh в пределах 5 с; вкладка
    в фоне не грузит сеть; откат на таймер — одна константа.
  - _Requirements: 1.3, 5.1_

- [x] 6. R6: транспорт WebSocket
  - Файлы: `harness/app/realtime/ws.py`, `tests/test_ws.py`.
  - RFC 6455 без пакетов: рукопожатие, маскирование, длины 7/16/64, фрагментация, ping/pong, close;
    тот же `Envelope`.
  - Приёмка: те же сценарии, что у SSE, проходят по WS; сообщение 4 КБ и 70 КБ читаются корректно;
    close отвечает кодом и закрывает сокет; выбор транспорта — одна константа клиента.
  - _Requirements: 4.4, 4.5_
  - Отклонение (realtime 6): плотность тестов 754 строки на 652 строки продакшна — 1,16
    против потолка 0,8 режима `stabilize`. Снижать можно только удалением проверок, а это
    рукописный RFC 6455: границы длин 125/126/65535/65536, маскирование в обе стороны,
    фрагментация с вклинившимся control-кадром, пределы `MAX_FRAME`/`MAX_MESSAGE` с
    `close(1009)`, единый срок сообщения и закрытие с кодом — всё проверено по байтам на
    проводе, а не через собственные же хелперы. Принято с отклонением: настоящий тест
    важнее числа.

- [x] 7. R7: события фоновых заданий
  - Файлы: `harness/app/jobs.py`, `src/main.js`.
  - `job`-сообщения на старт, финиш и отмену; панель Evals обновляется без опроса.
  - Приёмка: запуск эвала даёт `job started` и затем `finished`; закрытие вкладки не убивает
    задание; результат доступен по `GET /api/eval-job/<id>`.
  - _Requirements: 5.1, 5.2_
  - _Запись кондуктора 2026-11-24:_ ворктри `rt-live` содержал два коммита (`8813480`, `d9a36f7`) о
    live-слое телеметрии — `harness/telemetry/live.py`, сниппет плагина и правку
    `scripts/harness-ingest.py`, — а не работу этой задачи. Спека `otel-metrics` закрыла этот слой
    иначе: задачи 16 и 17 **удалили** `telemetry/live.py`, собственный плагин и repair-скрипт, а их
    группы удаления проверены машиной гейтов (`deletion-proof` = 0). Поэтому ветка закрыта **без
    мержа** (коммиты остаются в `rt-live`, ворктри снят), а задача возвращена в работу: её собственное
    содержимое — события фоновых заданий в `harness/app/jobs.py` и `src/main.js` — не начиналось.
    Если из тех двух коммитов нужен `harness-ingest.py`, его надо переписать под удалённый live-слой,
    а не мержить как есть.
