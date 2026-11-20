# Design: realtime

## Порядок

Выполняется **после `backend-structure` W4** (там появляются `StateService` с `revision` и
`SECTION_REGISTRY`) и **после `money-truth`** (иначе клиент будет живо показывать неверные суммы).
`telemetry-plane` не обязательна: её секции подключаются в реестр по мере появления.

## Решение

Сокет несёт **только уведомление**, данные остаются на `GET`. Протокол один, транспорт сменный:
SSE первым (стандартная библиотека, 40 строк), WebSocket вторым (RFC 6455 руками, ~300 строк,
без пакетов).

```
watcher  ──revision──>  bus  ──Envelope──>  sse.py | ws.py  ──>  EventSource | WebSocket
                                            ↑
                          StateService.revision()  +  SECTION_REGISTRY
```

## Протокол

```json
{"v":1,"type":"hello","revision":4711,"journal":true}
{"v":1,"type":"invalidate","revision":4712,"sections":["tasks","summary.spend"],"at":"…"}
{"v":1,"type":"job","jobId":"…","state":"started|finished|cancelled"}
{"v":1,"type":"ping","at":"…"}
```

Размер любого сообщения < 4 КБ. Клиент, пропустивший сообщение, восстанавливается сравнением
`revision` при следующем `GET` — потеря безопасна.

## Watcher

```python
class Watcher(threading.Thread):
    tick = 1.0                       # секунда, незаметно: один SELECT MAX(id) + os.stat×N
    def fingerprint(self) -> tuple:  # (max(events.id), {path: (mtime_ns, size)})
    def run(self):                   # изменился fingerprint -> revision += 1 -> bus.publish(...)
```

Источники изменения — уже существующие (правило A10): `harness.db.events` (append-only,
автоинкремент) и `(mtime_ns, size)` каждого файла-источника. Новый писатель не появляется.

`SECTION_REGISTRY` превращает «что-то изменилось» в адрес изменения:

```python
SECTION_REGISTRY = {
    "tasks":           Section(sources=("journal", "ledger"), cost="heavy"),
    "summary.spend":   Section(sources=("ledger", "overhead", "pricing", "account"), cost="medium"),
    "summary.credits": Section(sources=("ledger", "overhead", "pricing"), cost="medium"),
    "overhead":        Section(sources=("overhead",), cost="heavy", lazy=True),
    "agents":          Section(sources=("sessions", "spans", "agents_contract"), cost="medium"),
}
```

## Шина и подписчики

```python
class Bus:
    def subscribe(self) -> Subscriber:      # очередь maxsize=8
    def publish(self, envelope):            # неблокирующе; при переполнении -> "перечитай всё"
    def drop(self, sub):                    # при разрыве; счётчик подписчиков возвращается к нулю
```

Медленный клиент не копит память: при переполнении ему отправляется один `invalidate` без
`sections` (семантика «перечитай всё») и очередь очищается.

## Транспорты

**SSE** — `GET /api/events`, `Content-Type: text/event-stream`, кадр `data: <json>\n\n`,
`ping` каждые 20 с. Живёт в существующем `ThreadingHTTPServer`; требует, чтобы обработчик не
буферизовал ответ (сброс после кадра).

**WebSocket** — `app/realtime/ws.py`: рукопожатие (`Sec-WebSocket-Key` + GUID + SHA-1 + base64),
разбор кадров (7/16/64-битная длина, маскирование, фрагментация), ping/pong, close. Тот же
`Envelope`, тот же `bus`. Выбор транспорта — константа клиента.

## HTTP-часть

```
GET /api/state                     → полный ответ + revision + ETag
GET /api/state?sections=a,b        → только эти секции + revision
If-None-Match: "<revision>"        → 304 без тела
GET /api/events                    → поток (SSE)
GET /api/events?transport=ws       → апгрейд (когда есть ws.py)
```

## Клиент (минимальная правка)

`setInterval(loadData, 15s)` заменяется на `EventSource('/api/events')`:

```js
const es = new EventSource('/api/events');
es.addEventListener('message', (e) => {
  const msg = JSON.parse(e.data);
  if (msg.type === 'invalidate') loadSections(msg.sections);
  if (msg.type === 'job') updateJobPanel(msg);
});
```

`loadSections` запрашивает только изменившиеся секции с `If-None-Match`. Старый путь (`setInterval`)
остаётся за флагом, чтобы откат был одной строкой.

## Свойства selftest

1. `fingerprint` меняется при вставке строки в `events` и при касании файла; без изменений —
   не меняется.
2. `hello` приходит первым и несёт актуальный `revision`.
3. Изменение только `overhead` даёт `invalidate` ровно с `overhead` (и `summary.spend`, если реестр
   так говорит), без лишних секций.
4. `ETag` совпал → `304` без тела.
5. Переполнение очереди медленного подписчика → одно сообщение «перечитай всё», очередь пуста.
6. Разрыв соединения удаляет подписчика: число подписчиков возвращается к нулю.
7. `journal: false` в `hello`, когда база недоступна, и поток продолжает работать по mtime.
8. WS: рукопожатие, маскирование, длины 7/16/64, ping/pong, close — на том же наборе сценариев,
   что SSE.
