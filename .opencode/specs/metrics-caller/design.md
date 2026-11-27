# Design: metrics-caller

## Где живёт

Один резолвер, одно место: `harness/views/sessions.py`. `sources/session_facts.py` не меняется — он отдаёт сырой `parent`, как сейчас. Второго пути (поле `parent_agent` в факте) нет: иначе правила для `subagent` пришлось бы писать дважды, а `origin` родителя в факте не лежит.

## Индекс

```python
by_full = {}      # "<runtime>:<id>" или "<id>" -> (agent, origin)
short = {}        # "<id>" -> set("<runtime>:<id>")
for fact in facts:                       # факты этого чтения
    by_full[fact["id"]] = (fact.get("agent"), fact.get("origin"))
    short.setdefault(short_of(fact["id"]), set()).add(fact["id"])
for row in journal_rows:                 # рантаймы вне стора (Kiro)
    by_full.setdefault(row["id"], (row.get("agent"), row.get("origin")))
```

`short_of` снимает префикс рантайма (`opencode:ses_x` → `ses_x`).

## Резолв

```python
def resolve_parent(raw, by_full, short, stats):
    if not raw:
        stats["missing"] += 1
        return None
    if raw in by_full:                    # полный id всегда выигрывает
        return by_full[raw]
    candidates = short.get(raw) or set()
    if len(candidates) > 1:
        stats["ambiguous"] += 1           # выбор первого запрещён
        return None
    if not candidates:
        stats["missing"] += 1
        return None
    return by_full[next(iter(candidates))]

def caller_of(fact, by_full, short, stats):
    origin = fact.get("origin")
    if origin == "interactive":
        return "owner"
    if origin == "dispatch":
        return "conductor"
    if origin == "subagent":
        parent = resolve_parent(fact.get("parent_session_id"), by_full, short, stats)
        if not parent or not parent[0]:
            return "unknown"
        return ("owner (via %s)" if parent[1] == "interactive" else "%s (role call)") % parent[0]
    if origin in ("automation", "probe"):
        return origin
    return "unknown"
```

`agent is None` у родителя — `unknown`, а не `None (role call)`. Поле факта называется `parent_session_id` (`sources/sessions.py:1316`), ключа `parent` в факте нет.

## Форма

```json
"summary.sessions": {
  "count": 2976,
  "byOrigin": {"dispatch": 9, "interactive": 1792, "subagent": 1175, "automation": 0, "probe": 0},
  "byCaller": {
    "owner": 1792,
    "owner (via build)": 431,
    "owner (via conductor)": 74,
    "conductor": 9,
    "conductor (role call)": 3,
    "automation": 0,
    "probe": 0,
    "unknown": 667
  },
  "callerStats": {"missing": 7, "ambiguous": 5},
  "byRepo": [], "liveness": {}, "capability": {}, "catalog": {}, "warnings": []
}
```

Сумма примера: 1792 + 431 + 74 + 9 + 3 + 0 + 0 + 667 = 2976, то есть `count`. Значения иллюстративные, но арифметика обязана сходиться в каждой фикстуре и в живом ответе.

Почему счётчики в `callerStats`, а не в `warnings`: `summary.sessions.warnings` — часть golden, и поток строк на каждую сессию сделал бы паритет нестабильным. Два числа в секции дают тот же сигнал и не трогают существующий ключ.

Нулевые `automation`/`probe`/`unknown` остаются в блоке всегда: отсутствующий ключ потребитель вынужден угадывать.

## Риски

- **Коллизия коротких id**: `short -> set` плюс `ambiguous`; при коллизии вызывающий `unknown`, а не «первый подходящий».
- **Чужие ключи**: добавлены ровно `byCaller` и `callerStats`; `byOrigin` и `warnings` не пересчитываются.
- **Read-only**: резолв только читает; `tests/test_readonly.py` остаётся сторожем.

## Проверка

1. Фикстура: `opencode:ses_a` с родителем `ses_b` (`agent='build'`, `origin='interactive'`) → `owner (via build)`; родитель `origin='dispatch'` → `<agent> (role call)`; родитель отсутствует → `unknown` и `callerStats.missing=1`.
2. Коллизия: два рантайма с коротким `ses_x` → `unknown`, `callerStats.ambiguous=1`, полный id всё равно резолвится.
3. Фикстура с `automation` и `probe` → оба ключа в `byCaller`, сумма равна `count`; `unknown` присутствует при нуле.
4. Родитель с `agent=None` → `unknown`, строки `None (role call)` нет.
5. `summary.sessions.byOrigin` и `warnings` побайтово равны старому golden.
