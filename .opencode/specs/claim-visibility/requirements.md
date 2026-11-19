# Requirements: claim-visibility

## Цель

Владелец должен видеть «взято в работу» без ручных действий: дашборд не имеет права
молча показывать четырёхчасовой снимок, а метка `[~]` из `tasks.md` обязана быть видна
рядом с задачей — сейчас она есть в файле и в Orca, но не доходит до экрана.

Основание (измерено 19 ноября): Hermes работал над `v3-strip-render-perf` с 12:06 до 13:53,
`tasks.md` нёс `[~]` на пунктах 1, 1.1, 2, 2.2, в Orca жили задачи `srp-1.1` и `srp-2.2`
с worktree и коммитами — а дашборд не показывал ничего, потому что последняя строка
леджера была `sa-5` от 09:48.

## Requirement 1: Снимок не имеет права отставать молча

### Acceptance Criteria

1. WHEN `/api/state` собирается THE сервер SHALL сравнить время последней строки леджера
   с временем последнего изменения `orca-orch.json` и с текущим временем.
2. WHEN леджер отстаёт (есть задачи в Orca новее последней строки леджера, или снимку
   больше 15 минут) THE сервер SHALL запустить продюсер (`harness-ledger.ps1`) в фоне,
   один раз, с кулдауном 10 минут, и отдать `summary.freshness.refreshing = true`.
3. WHEN продюсер завершился THE следующий `/api/state` SHALL вернуть свежие строки, а
   `refreshing` — `false`.
4. WHEN продюсер уже работает THE второй вызов `/api/state` SHALL НЕ запускать второй
   процесс (single-flight), а только сообщать `refreshing = true`.
5. WHEN продюсер упал THE `summary.freshness` SHALL содержать `lastError` с хвостом
   вывода, `refreshing = false`, и попытки не повторяются чаще кулдауна.
6. WHEN `--no-refresh` передан THE сервер SHALL только сообщать статус, ничего не запуская
   (для тестов и для `--selftest`).
7. WHEN запускается selftest THE он SHALL NOT запускать продюсер.

## Requirement 2: Метка «в работе» на экране

### Acceptance Criteria

1. WHEN сервер собирает строки задач THE каждая SHALL нести `claim`:
   `{ specMarker: " "/"~"/"x"|null, startedAt, minutesSinceStart, hasCommit, stale }`.
2. WHEN `specMarker` известен THE он SHALL читаться из текущего `tasks.md` этой спеки
   (живой файл), а не только из `specStatusAtDispatch` момента диспетча.
3. WHEN `specMarker = "~"` и с `startedAt` прошло больше 40 минут и коммита в ветке
   нет THE `claim.stale` SHALL быть `true`, и это SHALL попадать в
   `summary.violations` как `stale-claim`.
4. WHEN `startedAt` неизвестен THE `minutesSinceStart` SHALL быть `null`, а не 0.
5. WHEN UI показывает таблицу задач THE рядом с задачей SHALL быть маркер (`○` / `◐` /
   `●` → «не начата / в работе / сделана»), время с начала работы и признак «нет коммита»
   для `stale`.
6. WHEN UI видит `freshness.refreshing = true` THE он SHALL показывать «обновляю снимок…»
   и перезапрашивать `/api/state` до `refreshing = false`.
7. WHEN маркер `[~]` стоит, но задача в Orca не существует THE это SHALL быть видно как
   `claim: { orphan: true }` — заявка без записи.

## Non-goals

- Никакого демона и планировщика: обновление только по запросу страницы.
- Никакого переписывания `tasks.md` из дашборда: он читается, не пишется.
