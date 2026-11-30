# Design: sif-reader

## Overview

`harness-role-calls.jsonl` пишется машинно-глобальным скриптом (`orca-orch.ps1`), а читателя у него нет ни одного: `views/agents.py:39-44` прямо фиксирует, что читателем владеет отложенная спека `role-invocations`, и `app/blocks/reads.py` не знает метки для этого файла. Эта спека заводит **минимального** читателя: строка отдаётся целиком в каноне, который зафиксировал `sif-writer`, а толкование (какой вердикт к какой спеке) остаётся коллектору.

Требования: `.opencode/specs/sif-reader/requirements.md` (R1–R3).

## Решения

**D-1. Канон приходит сверху, читатель его не изобретает.** Форма строки зафиксирована в `sif-writer` R1.1 — тем, кто её пишет. Читатель нормализует к ней и ничего не добавляет: второе определение строки разошлось бы с писателем на первом же новом поле. Направление зависимости: эта спека зависит от `sif-writer`.

**D-2. Читатель отдаёт строку целиком, а не подмножество под свой блок.** Отброшенные поля — только те, что перечислены в R1.3 как не нужные никому в цепочке. Причина в том, что `role-invocations` (стоимость, латентность, распределение по моделям) наследует этого читателя и не заводит второго; узкая выборка «только вердикт» заставила бы её читать файл заново. При этом `caller` переносится **как записан** и не переводится: словарь у поля один — `owner | conductor | unknown | agent:<name>` (`sif-writer` R1.4, `orca-orch.ps1:3759`), — а `caller_of` (`views/sessions.py:165-187`) рисует `<agent> (role call)` для другого поля и в другой форме; перевод через него разошёлся бы с каноном и с `role-invocations/requirements.md:18-22`.

**D-3. Репозитория в читателе нет, и это не упущение.** Загрузчик в `_FILE_SOURCES` (`reads.py:386-405`) получает только кэш и путь, поэтому ни `repos`, ни корней репозиториев у него нет. Восстановление репозитория по `dir`/`spec` — работа коллектора (`sif-block`), у которого чтение `repos` объявлено в `needs`. Попытка сделать это здесь взяла бы имя каталога над `.opencode`, а у диспатча в ворктри это имя ворктри (`hd-spec-docs-inflight`), а не репозитория.

**D-3a. Значение доходит до потребителя двумя названными путями.** Подписки `reads["roleCalls"]` не существует: у `Reads` нет `__getitem__`, а `Reads.snapshot()` собирает `Snapshot` по фиксированному списку полей (`reads.py:353-377`), поэтому значение, прочитанное «через снимок», было бы молча выброшено — блок напечатал бы `missing`, и ни один тест не покраснел бы. Отсюда две поверхности, и обе исполняются:
  * **коллектор** читает `ctx.reads.read("roleCalls").data` (`guarded.py:82-84`), как `collectors/sessions.py:29` читает `journalSessions`;
  * **вид** получает поле `Snapshot.role_calls`, объявленное в `harness/views/state.py`, и заполняется оно в `Reads.snapshot()` — ровно по прецеденту `spec_runs` (`state.py:145-149` + `reads.py:376`).
  Оба пути ведут к одному чтению (кэш и отпечаток у метки одни), второй копии данных не появляется. Список полей `Snapshot` расширяется **одним** полем (Non-Goal 6).

**D-4. Одна метка, одно имя, один кэш.** Имя `roleCalls` уже требует `metrics-sections/requirements.md:27`; вторая метка на тот же файл была бы вторым способом прочитать его по-разному. Кэш — существующий `SourceCache.read_text` (`cache.py:90-102`, ключ `(mtime_ns, size)`), а не новое мемо: `load_spec_runs` (`spec_runs.py:85-108`) показывает нужный образец — он читает через кэш и сам ничего не кэширует.

## Architecture

```
harness-role-calls.jsonl ──role_calls.read_role_calls(cache, path)──► reads.read("roleCalls").data
                                                                        │  {rows, warnings}
                                                                        ▼
                                              collector specs.in-flight (sif-block): вердикты + атрибуция
```

`SourceResult` прямого вызова `read_role_calls` несёт ещё `present`; через метку значение идёт как `ReadResult.data` (`_rendered`, `reads.py:97-102` отдаёт только `data` и `problems`), поэтому `present` в диаграмме не показан — потребитель различает «файла нет» по пустому списку строк.

### Где что лежит

```
harness/sources/role_calls.py       новый: ROLE_CALLS_FILE, load_role_calls (нормализация),
                                    read_role_calls (SourceResult), fingerprint
harness/app/blocks/reads.py         LABELS += "roleCalls"; resolved_paths() += ("roleCalls", ROLE_CALLS_FILE);
                                    _FILE_SOURCES += "roleCalls"; snapshot() += role_calls=data.get("roleCalls")
harness/views/state.py              + одно поле Snapshot.role_calls (прецедент spec_runs, :145-149)
tests/test_sources_role_calls.py    новый: нормализация, мусор, отсутствие файла, specName, GAPS,
                                    доставка по обеим поверхностям
```

Нормализованная запись (канон `sif-writer` R1.1 плюс `specName`):

```json
{ "at": "2026-11-30T09:41:12Z", "kind": "converge", "role": "spec-converge",
  "caller": "conductor", "spec": "…\\sif-block\\tasks.md", "specName": "sif-block",
  "verdict": "GAPS", "gaps": 2, "status": "ok", "exit": 0,
  "runtime": "opencode", "model": "…", "durationSec": 74, "dir": "…" }
```

`durationSec` — целое, как в каноне и как округляет писатель. `kind: "spec"` даёт `gaps: null`; строка без `spec` даёт `specName: null` и всё равно читается.

## Error handling

| Ситуация | Поведение |
|---|---|
| файла нет | пустой список, `present: false`, проблемы нет — это обычное состояние машины без гейтов |
| строка не парсится как JSON | пропуск + `problem` с номером строки; остальные строки читаются |
| строка — не объект | пропуск + `problem`; блок не падает |
| `spec` пуст или не заканчивается на `tasks.md` | `specName: null`, запись остаётся в списке (атрибуции нет — это дело коллектора) |
| незнакомый `kind` | запись читается как есть: читатель не знает словаря видов и не отбрасывает будущие |
| `caller` вне словаря `owner|conductor|unknown|agent:<name>` | значение сохраняется как записано (факт строки), а не переводится в `<name> (role call)` |

## Testing strategy

| Поведение | Владеющее свидетельство |
|---|---|
| нормализация известной строки, включая отброшенные поля | `tests/test_sources_role_calls.py` |
| мусорная строка не роняет загрузку | он же (строка в `problems`, остальные прочитаны) |
| отсутствующий файл = пустой список | он же (временный каталог без файла) |
| `specName` из `spec`, `null` при пустом `spec` | он же |
| `GAPS 3` → `verdict: "GAPS"`, `gaps: 3`; `kind: "spec"` → `gaps: null` | он же |
| незнакомый `kind` читается, а не отбрасывается | он же (`kind: "future"`) |
| `caller: "agent:backend"` доходит без изменений | он же |
| значение метки доходит до потребителя чтением, а не снимком | он же: `Reads.read("roleCalls").data` на фикстуре с файлом |
| метка зарегистрирована и блоки собираются | `py -3 -m harness --selftest`, `tests/test_blocks_registry.py` |

## Границы

Модуль только читает: ни записи в `harness-role-calls.jsonl`, ни правки `harness.db`, ни изменений в `views/`. Область `role-invocations` (стоимость вызова, латентность, распределение по моделям) и `calls` из `metrics-sections` этой спекой не реализуются (Non-Goals 2–3).
