# Design

## Overview

Третий источник борды — каталоги спек на диске. Сервер обходит известные репозитории, парсит `tasks.md` как текст (никакого исполнения), сопоставляет с ledger по имени каталога и отдаёт `summary.specsOnDisk`. Продюсер не меняется, запись не производится.

## Architecture

```
serve.py      load_orca_repos (уже есть путь к orca-orch.json), scan_specs, build_specs_on_disk, selftest
app.js        Overview: строка «спеки на диске», Projects: блок спек проекта, deep link
index.html    #overview-specs-line, #project-specs (внутри карточки/страницы проекта)
styles.css    .spec-chip, .spec-stale
README.md     контракт summary.specsOnDisk
tests/fixtures/specs/*/tasks.md   фикстура: обычная, пустая, сломанная
```

Поток: `orca-orch.json` (пути репозиториев) + `<repo>\.kiro\specs\*\tasks.md` + ledger `spec` → `summary.specsOnDisk` → UI.

## Components and Interfaces

### Сервер (serve.py)

```python
SPEC_TASK_LINE = re.compile(r"^- \[([ x~*])\]")
SPEC_DIRS = (".kiro/specs", ".opencode/specs")

def scan_spec_dir(repo, root, name) -> dict | None      # одна запись или None
def scan_specs(repos) -> tuple[list[dict], list[str]]   # (items, warnings)
def build_specs_on_disk(items, rows) -> dict            # summary.specsOnDisk
```

Запись:

```python
{
  "repo": str, "spec": str, "path": str, "mtime": "ISO" | None,
  "mode": str | None, "total": int, "open": int, "inProgress": int, "done": int,
  "optional": int, "ledgerRows": int, "dispatched": bool, "stale": bool
}
```

`summary.specsOnDisk`:

```python
{"items": [...], "count": int, "undispatched": int, "stale": int, "warnings": [str]}
```

Правила:
- `Mode:` ищется как строка, начинающаяся с `Mode:` в первых 40 строках файла; значение — остаток строки.
- `optional` — задачи, у которых после `- [ ]` стоит `*` или в тексте `(optional)`.
- `ledgerRows` — число строк ledger с `spec == имя каталога` (в ledger `spec` — путь; сопоставление по последнему сегменту каталога, как это уже делает `spec_name`).
- `stale` — `mtime` старше 30 суток и `dispatched == false`.
- Репозиторий берётся из `orca-orch.json` (`tasks[].path` → корень репозитория, дедупликация).

### UI (app.js)

| Место | Что появляется |
|---|---|
| `renderOverview` | строка под KPI: «спеки на диске: 4, из них без задач 1» + ссылка на Projects; скрыта при нуле |
| `renderProjects` / страница проекта | блок спек: имя, `done/total`, `Mode`, дата, метка «не диспатчена» / «устарела» |
| deep link | `#projects/<repo>/spec/<name>` подсвечивает строку и прокручивает к ней |

## Data Models

Ничего не пишется. Источник читается при каждом запросе с кэшем по `(mtime_ns, size)` на файл.

## Correctness Properties

### Property 1: Каждая спека на диске имеет запись

Для любого набора каталогов `specs/*/tasks.md` число записей равно числу таких каталогов (или меньше ровно на число записей с `spec-unreadable`, если файл не разобрался).

**Validates: Requirements 1.1, 1.2, 1.4**

### Property 2: Счётчики сходятся

`open + inProgress + done == total`, а `optional <= total`; для пустого `tasks.md` все счётчики нули и запись всё равно существует.

**Validates: Requirements 1.2, 1.4**

### Property 3: Недиспатченное видно

`dispatched == false` тогда и только тогда, когда в ledger нет строк с этим именем спеки; `undispatched` равно числу таких записей.

**Validates: Requirements 1.3, 2.1, 2.2**

### Property 4: Чтение не исполняет код

Сканер не вызывает ничего из файла и открывает его только на чтение; битый `tasks.md` даёт запись с нулями и warning, а не исключение.

**Validates: Requirements 3.1, 3.2, 1.4**

## Error Handling

| Отказ | Поведение |
|---|---|
| Каталога репозитория нет | пропуск + `repo-missing:<repo>` |
| `tasks.md` не читается | запись с `total = 0` + `spec-unreadable:<path>` |
| Нет `Mode:` | `mode = null`, не ошибка |
| Имя спеки с не-ASCII | UTF-8 чтение, имя как есть |
| Спека есть в ledger, нет на диске | показывается только из ledger (существующее поведение), в `specsOnDisk` не попадает |
| Два репозитория с одинаковым именем спеки | последний сегмент неуникален: `ledgerRows` и `dispatched` могут относиться к соседнему репозиторию; запись всё равно показывается + warning `spec-name-collision:<name>` |
| 30+ суток без диспатча | `stale = true`, UI помечает |

## Testing Strategy

`Mode: stabilize`, `_Tests: mvp`: проверки в серверной задаче — `--selftest` строка `specs-on-disk` на фикстуре из трёх каталогов (обычная спека с задачами, пустой `tasks.md`, битый файл) плюс свойства 1–4; UI проверяется на живом репозитории с уже существующей `v3-room-assault`.
