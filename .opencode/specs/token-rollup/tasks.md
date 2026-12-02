# Implementation Plan: token-rollup

Mode: stabilize

_Tests: mvp_ — один owning-тест `tests/test_session_token_rollup.py` (задача 2) на шесть поведений R1–R6; задача 1 без тестов, её поведение проверяется приёмкой на копии живого журнала.

## Overview

Одна агрегация и один контракт: пять токен-колонок строки `sessions` становятся `SUM` по `turn`-спанам этой сессии. Пересчёт (замена значения, не приращение) живёт одной функцией в `harness/journal_writer/backfill.py` рядом с `reconcile`; живой проход ингеста просит его через тонкую обёртку `ingest_target.rollup` (`telemetry` слой не держит SQL), а `backfill.apply_plan` вызывает его без списка, чтобы тем же прогоном починить 1 779 исторических сессий.

Две волны: задача 1 — код (три файла одной цепочкой), задача 2 — owning-тест после неё. Файлы не пересекаются, но тест пишется против готового API, поэтому порядок последовательный.

**Зависимости от других спек — нет.** Ни одна незакрытая спека не правит `harness/journal_writer/backfill.py`, `harness/journal_writer/ingest_target.py`, `harness/telemetry/ingest.py` и `tests/test_session_token_rollup.py` (проверено по файловым спискам всех `tasks.md`; `metrics-kiro-ingest`, `metrics-reconcile`, `ttft-measured`, `telemetry-plane`, `otel-metrics` упоминают эти файлы, но все пять уже закрыты и слиты). `dependsOn: []` — спека ни от кого не ждёт.

**Потребитель, который ждёт эту спеку — не она.** Пункт 34 (цены и деньги) читает `sessions`; он зависит от этой спеки, а не наоборот, поэтому в граф не входит.

## Tasks

- [ ] 1. Пересчёт токенов сессии из `turn`-спанов: одна функция, два вызова
  - _Type: backend_
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 3.1, 3.2, 3.3, 3.4, 4.1, 4.2, 4.3, 4.4, 5.1, 5.2, 5.3, 5.4, 6.1, 6.2, 6.3, 6.4, 6.5_
  - _Tests: no_
  - Файлы: `harness/journal_writer/backfill.py`, `harness/journal_writer/ingest_target.py`, `harness/telemetry/ingest.py`.
  - Что:
    - `backfill.rollup_tokens(conn, session_ids=None)` — **один** оператор, никаких временных таблиц и второго прохода по спанам:
      ```sql
      UPDATE sessions SET
        tokens_in        = (SELECT SUM(s.tokens_in)        FROM spans s WHERE s.session_id = sessions.id AND s.kind='turn'),
        tokens_out       = (SELECT SUM(s.tokens_out)       FROM spans s WHERE s.session_id = sessions.id AND s.kind='turn'),
        cache_read       = (SELECT SUM(s.cache_read)       FROM spans s WHERE s.session_id = sessions.id AND s.kind='turn'),
        cache_write      = (SELECT SUM(s.cache_write)      FROM spans s WHERE s.session_id = sessions.id AND s.kind='turn'),
        reasoning_tokens = (SELECT SUM(s.reasoning_tokens) FROM spans s WHERE s.session_id = sessions.id AND s.kind='turn'),
        updated_at       = :now
      WHERE EXISTS (SELECT 1 FROM spans s WHERE s.session_id = sessions.id AND s.kind='turn')
        [AND id IN (…)]
      ```
      Форма строки обязательна: `SUM` по одним NULL даёт NULL (R1.3, R4.2), а `WHERE EXISTS` не даёт пересчёту тронуть сессию без спанов (R4.1). `session_ids=None` — все сессии с `turn`-спанами (repair); список — только названные (живой проход). **Пустой список — не «все» и не `IN ()`:** `UPDATE` не выполняется вовсе, возврат `0`, `problem` не пишется — иначе каждый холостой 15-минутный тик (`fresh == []`) давал бы `sqlite3` syntax error и `rollup-failed` в `problems`, а `rolledUp` был бы `None`. Список связывается `", ".join("?" * len(ids))` в стиле `tables.py:149` / `backfill.py:219`. Возврат — `int` (`cursor.rowcount`) или `None` при `rowcount < 0`; «неизвестно» не выдаётся за `0`. `updated_at` — `journal_tables.now_iso()`, тот же, что в `_replace_span` (`backfill.py:220`; `tables` реэкспортирует `paths.now_iso`).
    - `backfill.apply_plan` вызывает `rollup_tokens(conn)` (без списка) внутри существующего `SAVEPOINT bf`, **до** `RELEASE bf` (`backfill.py:469-491`), чтобы repair откатился вместе с батчем (R2.4, R6.5). `Spool` не меняется: пересчёт не добавляет ключей, а `cmd_backfill` (`commands.py:280-284`) остаётся как есть — `commands.py` в файлы задачи **не входит**, счётчик repair'а даёт приёмка 3 ниже, а не отчёт команды.
    - `ingest_target.rollup(conn, session_ids, problems)` — тонкая обёртка в стиле `reconcile` (`ingest_target.py:107-128`): `try: return backfill.rollup_tokens(conn, session_ids)`, `except` → `problems.append("rollup-failed: <exc>")` и `None`; вызывается как `journal.rollup`. Значение — то же `int | None`. Экспорт в `__all__`.
    - `harness/telemetry/ingest.py::_pass` вставляет `rolled = journal.rollup(conn, [fact.get("id") for fact in fresh], problems)` **после** `_spans(...)` и **до** `journal.reconcile` (`ingest.py:118-131`); `_summary` несёт ключ `"rolledUp"` со значением `rolled` (число строк, изменённых `UPDATE`, или `None` при `rowcount < 0`) — не из счётчика байтов и не `0` вместо «неизвестно». Никакого SQL, никакого импорта `journal_writer` в этом файле.
    - `harness/sources/runtimes/opencode.py` **не меняется** (R2.7): `turn`-спан уже хранит приращение хода (`opencode.py:27-34`), и сумма по спанам равна счётчикам `session_v2` — это измеряет `scripts/harness-telemetry-check.py`. Если исполнителю покажется, что факту нужны числа, — **стоп и вопрос архитектору**, а не второй источник истины.
  - Приёмка:
    1. `py -3 -m pytest tests/ -q` — код 0, падений не больше, чем на базе (замерить базу первым).
    2. `py -3 -c "import harness.telemetry.ingest, harness.journal_writer.ingest_target, harness.journal_writer.backfill"` — код 0 (цикла импорта нет).
    3. Repair на **консистентной копии** живого журнала: копия делается `VACUUM INTO` (или `sqlite3.Connection.backup`) из `file:~/.config/opencode/state/harness.db?mode=ro`, **не** копированием файла с неслитым WAL. Временный пробник в `%TEMP%` (в коммит не входит) открывает копию, вызывает `backfill.rollup_tokens(conn)`, коммитит и печатает строку `ROLLUP <sessionsWithAnyToken>/<sessionsOwningTurnSpans> nullKept=<n> mismatches=<m> cacheRead=<sum>`. Ожидание на 02.12.2026: `1779/1779 nullKept=2893`, `mismatches=0`, `cacheRead` равен `SELECT SUM(cache_read) FROM spans WHERE kind='turn'` по той же копии (13 836 813 037 на момент замера — число запишется фактическое, потому что журнал растёт). `mismatches` — **построчное** сравнение, а не только итог: `SELECT COUNT(*) FROM sessions s WHERE EXISTS (SELECT 1 FROM spans p WHERE p.session_id=s.id AND p.kind='turn') AND (s.tokens_in IS NOT (SELECT SUM(p.tokens_in) FROM spans p WHERE p.session_id=s.id AND p.kind='turn') OR s.cache_read IS NOT (…) OR …)` по всем пяти колонкам (R6.2). Строку вывода — в отчёт.
    4. Повторный вызов пробника на той же копии — те же `sessionsWithAnyToken`, `mismatches=0` и `cacheRead`, строк не прибавилось (R3.1). `SELECT id, tokens_in, tokens_out, cache_read, cache_write, reasoning_tokens FROM sessions ORDER BY id` до и после второго вызова — побайтово равны, кроме `updated_at` (R3.2). Ручной `UPDATE sessions SET tokens_in = NULL … WHERE id = <одна сессия>` и повторный пересчёт — колонка возвращается к верной сумме (R3.4). **Холостой тик:** `ingest.ingest(..., since="9999-01-01T00:00:00Z")` на журнале копии (ни одного нового факта, `fresh == []`) — код 0, `problems` пуст, `rolledUp == 0`, ни одна строка не изменилась (R2.3).
    5. Тот же пробник печатает `typeof()` пяти колонок у сессии с токенами — все `integer` (R4.3); и `counts=before/after` для `costs`, `events`, `spans` — равны до и после пересчёта (R6.3).
    6. `rg -c "UPDATE sessions" harness/journal_writer/backfill.py` — ровно `1`; `rg -n "TEMP TABLE|CREATE TEMP" harness/journal_writer/backfill.py` — код 1 (R2.6). `rg -n "SUM\(|UPDATE sessions" harness/telemetry/ingest.py harness/journal_writer/ingest_target.py` — код 1 (R2.2 и вторая половина R2.5); `rg -n "ingest_target" harness/journal_writer/backfill.py` — код 1 (первая половина R2.5); `git diff --stat harness/views harness/sources/journal_rows.py harness/sources/runtimes/opencode.py` — пусто, и это покрывает R2.7.
    7. `py -3 scripts/harness-db.py backfill --ledger <копия ledger> --state <копия orca-orch.json> --db <копия журнала> --dry-run` — код 0, вывод `dryRun: true`, а пять токен-колонок копии до и после побайтово равны (R6.4: `apply_plan` в сухом прогоне не вызывается).
    8. **Отрицательный:** на копии вставить строку `sessions` без спанов (`id='test:none'`), прогнать `rollup_tokens` — строка остаётся с `tokens_in IS NULL`, `nullKept` не меняется, а `0` в ней не появляется (R4.1, R4.2). Строку удалить.
    9. `git status --short` — в диффе ровно три файла задачи (`commands.py` в список не входит), ни одного временного пробника.

- [ ] 2. Owning-тест `tests/test_session_token_rollup.py`
  - _Type: backend_
  - _Requirements: 1.1, 1.3, 2.3, 3.1, 3.2, 3.3, 3.4, 4.2, 5.1, 5.2, 6.4_
  - _Tests: mvp_
  - Файлы: `tests/test_session_token_rollup.py` (новый).
  - Что: stdlib + `unittest`, как `tests/test_ingest.py` (временный каталог, фикстурный стор `session_v2`/`session_message`, настоящий `ingest_target`; сети нет). Шесть поведений, по одному тесту на каждое, без fuzz и golden-файлов:
    1. **R1** — сессия из трёх ходов: пять колонок равны суммам по её `turn`-спанам; `tool`/`interaction` спаны в сумму не входят.
    2. **R5** — две партии: сначала три хода и пересчёт, затем два и пересчёт; итог — сумма пяти. Там же: повторная запись тех же `span_id` сумму не меняет (R5.2).
    3. **R3** — два пересчёта подряд: пять колонок побайтово равны, `updated_at` может двигаться; пересчёт после правки спана даёт новую сумму, а не старую плюс новую; после ручного обнуления колонок сессии (`UPDATE sessions SET tokens_in = NULL …`) пересчёт ставит верную сумму, то есть значение не зависит от истории вызовов (R3.4).
    4. **R4** — сессия без `turn`-спанов остаётся `NULL` во всех пяти колонках; колонка, у которой все спаны NULL, остаётся NULL, а не `0`.
    5. **R2.3** — сквозной живой проход (`telemetry.ingest.ingest` с инъекцией `journal=ingest_target`, как в `test_ingest.py`) заполняет строку сессии, то есть вызов `journal.rollup` действительно стоит в `_pass`; без него тест падает. Там же: `summary["rolledUp"]` — целое число строк, не `None` на нормальном журнале.
    6. **R6.4** — `cmd_backfill` с `--dry-run` на журнале, где спаны уже лежат, не меняет ни одной токен-колонки: сухой прогон возвращает план и не вызывает `apply_plan`. Фикстура обязана дать хотя бы один из трёх источников — `cmd_backfill` без `--ledger/--overhead/--state` бросает `BadQuery` (`commands.py:268-269`), поэтому тест подаёт пустой JSONL-файл как `--ledger`, а не проверяет исключение.
  - Приёмка: `py -3 tests/test_session_token_rollup.py` — код 0; `py -3 -m pytest tests/test_session_token_rollup.py -q` — код 0; число тестовых функций 1–6; **отрицательный** (не в коммите): удалить вызов `journal.rollup(...)` в `harness/telemetry/ingest.py` — тест 5 валится; заменить `SUM` на `SUM(...) + 0`/`COALESCE(…, 0)` — тест 4 валится (0 вместо NULL); `py -3 -m pytest tests/ -q` — без новых падений относительно базы. `git status --short` — в диффе ровно один новый файл.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": "W1", "tasks": ["1"], "dependsOn": [] },
    { "id": "W2", "tasks": ["2"], "dependsOn": ["W1"] }
  ],
  "after": {
    "2": ["1"]
  }
}
```

## Notes

- **Порядок ревью:** W1 (задача 1) -> W2 (задача 2). Два гейта, два слияния. Задача 2 без задачи 1 не имеет API, поэтому единственный край `"2": ["1"]` и он же совпадает с волнами.
- **Почему одна спека и два файла, без `design.md`.** Решение, которое стоило аргумента, одно — где считается сумма (D1) — и оно уложилось в `R2` плюс строку D1 таблицы grilling. Второго решения такого веса нет: схема не меняется, адаптер не меняется, вью не меняются. `design.md` для одной агрегации — цена без выгоды.
- **Почему не вью.** Сумма во вью дала бы число одному экрану: контракт живёт на строке `sessions`, а её читают `harness-ledger.jsonl`, `costs` и `journal_rows.py`. Пять вью-модулей (`activity_buckets`, `summary`, `journal_rows`, …) считали бы свою сумму и разошлись бы; стоимость запроса переехала бы в каждый `/api/state`. Отклонено в D1.
- **Почему не адаптер.** `backfill` и конверт пишут сессии без адаптера, поэтому «для каждой сессии» не держалось бы. Кроме того, `turn`-спан уже несёт приращение, и его сумма — это и есть число сессии (§3 `scripts/harness-telemetry-check.py`: точное равенство суммы спанов сумме usage-строк из одного чтения, код 1 при расхождении); второй источник истины на факте только разошёлся бы с первым. Счётчик `session_v2` контрактом не объявлен: §4 скрипта сходится не для всех сессий и по своему докстрингу не фатален. Отклонено в D6.
- **Repair после слияния.** Историю чинит не отдельная команда, а ближайший `harness-db.py backfill`: его запускает продюсер ledger'а (`harness-ledger.ps1:962`), а сам продюсер адресует CLI в `E:\my-projects\harness-dashboard` (`harness-ledger.ps1:707`), то есть в основной чекаут. Пока слияние не доехало до этого чекаута, живой журнал остаётся как был — это порядок доставки, а не дефект спеки.
- **Страница Tasks этой спекой не наполняется.** `journal_rows.py:235` читает `costs.tokens_in`, а `costs` наполняется из `harness-ledger.jsonl` продюсером. Эта спека делает строку сессии правдивой; следующий шаг — пункт 34. Проверять спеку на экране Tasks бессмысленно: доказательство — `SELECT … FROM sessions`.
- **NULL против 0 — не стиль, а различие фактов.** `SUM` по пустому множеству и по одним NULL даёт NULL, и это ровно то, что нужно: пересчёт по построению не может записать `0` (R4.2). `COALESCE` в запросе — дефект, а не украшение; отрицательная проверка в задаче 2 ловит именно его.
- **`rowcount` после `UPDATE`.** `sqlite3` возвращает число изменённых строк; при `-1` (неизвестно) отчёт пишет `null`, а не `0`, иначе «неизвестно» прочитается как «ничего не сделано».
- **`updated_at` и кто его читает (проверено, не предположение).** Единственный читатель `sessions.updated_at` — `sources/session_rows.py:290-304` `newest_write(rows)`, то есть «когда ингест последний раз отвечал»; пересчёт двигает штамп внутри того же прохода ингеста, поэтому сигнал остаётся правдивым, а не превращается в ложную свежесть. Ссылка гейта на `harness/views/specs.py:202` к сессиям не относится: там фолбэк `started_at -> updated_at` у строк **гейтов** (`row.get("verdict")`). Поэтому `updated_at` двигается, как у любой записи.
- **Откат repair'а.** Отдельного отката не требуется: значения производные и пересчитываются из спанов, а спаны пересчёт не пишет и не удаляет (R6.3). Откат — откат коммита и повторный `backfill` после исправления; если менять контракт, то только через новую спеку, а не правкой чисел в журнале.
- **Пределы, которые не расширяются молча:** если сумма `turn`-спанов сессии не сходится с суммой её же usage-строк из **одного** чтения (§3 `scripts/harness-telemetry-check.py`, код 1 при расхождении), это дефект адаптера, а не повод ослабить контракт — стоп и вопрос архитектору со строкой расхождения. §4 того же скрипта (`store-token-gap`) — предупреждение («never fatal» по его собственному докстрингу) и стоп-условием не является. Если repair на копии даёт не 1 779 сессий, а другое число, — записать фактическое и объяснить разницу в отчёте, но не подгонять контракт.

## Gate record

- **Раунд 1** (`spec-check`, `opencode-go/deepseek-v4.1-flash`, runtime opencode, 02.12.2026): `CHANGES REQUESTED`, 4 блокера, 7 не-блокеров, `ESCALATE: no`. Закрыто: B1 — Q1 записан в `.orca/QUESTIONS.md` с рекомендованным ответом, спека не ждёт; B2 — `rollupSessions` из отчёта убран, `commands.py` в файлы не входит, тип `int | None` назван, R6.4 переписана под фактическое поведение `--dry-run`; B3 — R6.2 переехала в задачу 1 и проверяется **построчным** `IS NOT`-сравнением по пяти колонкам; B4 — свидетель `turn`-дельты это §3 `harness-telemetry-check.py`, §4 (`store-token-gap`) объявлена предупреждением, а `session_v2` контрактом не является. Из не-блокеров принято: N1 (соединение приходит из `journal.connect`), N2 (R2.6 получила свою проверку), N3 (R4.3/R6.3/R6.5/R3.4 получили владельцев), N4 (откат описан), N5 (тип назван), N6 (`journal_tables.now_iso`), N7 (отклонён с доказательством: единственный читатель `sessions.updated_at` — `session_rows.newest_write`, `views/specs.py:202` — это гейты).
- **Раунд 2** (тот же гейт, дельта; контракт раунда 1 подтверждён закрытым): `CHANGES REQUESTED`, 3 новых блокера, 6 не-блокеров, `ESCALATE: no`. Блокеры были узкие и все про неопровержимость: пустой список сессий (`IN ()` → syntax error на каждом холостом тике), вторая половина R2.5 без проверки, тривиальная клауза R6.4 про `plan`. **Исправлено после капа** (третьего раунда по правилу двух раундов нет, поэтому эти правки гейтом не подтверждены и считаются принятым долгом): R2.3 и задача 1 называют правило пустого списка (`UPDATE` не выполняется, возврат `0`, `problems` пуст) и получают приёмку холостого тика; `rg "SUM\(|UPDATE sessions"` распространён на `ingest_target.py`; клауза про `plan` из R6.4 удалена. Из не-блокеров принято: R1.5 переформулирована через «сессии с хотя бы одним непустым токеном» и оговорку о фактическом числе; R6.3 уточнена (стабильны **числа строк**; содержимое `costs`/`spans` двигает сам `apply_plan`); тест 6 назвал фикстуру `--ledger`; R5.2 назвала модуль `_write_one`; цитата `journal_rows.py:235` приведена дословно (`as_num(...)`).
- **Что осталось долгом:** подтверждение гейтом правок после капа (три блокера раунда 2 и шесть не-блокеров); `design.md` не пишется сознательно — одно решение уровня дизайна (D1) уложилось в R2 и таблицу grilling.
- **Тир:** T1. Публичного контракта, схемы, миграции, денег, auth, конкурентности и удаления данных нет; единственная запись в живой журнал — производные пересчитываемые колонки под R6.5. `ESCALATE: no` подтверждён дважды.
- **Стоимость:** два вызова на подписке `opencode-go`, `credits: null`, `rub: null` (подписка не тарифицируется по токенам); PlusVibe в этом раунде не вызывался — его дневной кап и биллинг не тронуты.
