# Requirements: redesign-observability

Scope: Страница `#/observability` с влитыми «Агентами» и «Сессией»: один `OtelSessions`, читаемая ось времени, карточки Grafana, секция «Покрытие данных», список сессий (новый запрос `sum by (session_id)`), страница `#/session/:id` вне навигации.

Tests: mvp — решение владельца (D-18): существующие DOM/`data-*`-тесты, названные ниже, обновляются там, где меняется структура; новых фаззинг-тестов и golden-файлов нет.

Parent: `.opencode/specs/redesign-ui/requirements.md` — общая декомпозиция (инвентарь, W-n, D-n, глоссарий, целевая структура). Формулировки требований ниже скопированы из родителя дословно; при расхождении побеждает этот файл.

Depends on: `redesign-foundation` (редирект `#/agents`, правило пустой секции, убирает «Сессию» из навигации).

Gate: `spec-check` (Flash); если гейт ответит `ESCALATE: yes` из-за нового внешнего запроса — Opus.

Data impact: none. Новый запрос `sum by (session_id)` — чтение `/api/otel/*`, уже существующего прокси; новых блоков реестра, записи, миграций и серверных изменений нет (Non-Goal 1).

## Контекст

Метки достоверности те же, что в родителе: `fact` (увидено на странице `http://127.0.0.1:8787/` 28.11.2026 или прочитано в коде с `файл:строка`), `inference`, `assumption`.

### Слабые места, которые закрывает эта спека

| W-n | Куда | Чем закрывается |
|---|---|---|
| W-24 | Requirement 11.1, 11.2, 11.3, 11.4 | дата/время на оси; пустое состояние; легенда не перекрывает; причина на языке интерфейса |
| W-25 | Requirement 12.1 | панели заметок в UI нет |
| W-26 | Requirement 12.2 | ссылки Grafana — карточками, не URL |
| W-27 | Requirement 11.5, 12.2 | один виджет на одной странице; одно оформление ссылок |
| W-28 | Requirement 12.3, 12.5 | страница вне навигации; вход — список сессий в «Наблюдаемости» |
| W-29 | Requirement 12.4 | «Покрытие» отделено и подписано |

Наблюдения (дословно из §2 родителя; формат: маршрут · блок · наблюдение · метка):

- **W-24** — agents · `OtelSessions` · Ось X печатает epoch-миллисекунды (`1795876262000 …`). Корень найден: `to-option.ts:67` передаёт в `shortTime` число (`ts * 1000`), а `shortTime` (`format.ts:142-148`) распознаёт только ISO-строку и всё остальное отдаёт через `esc` как есть. График почти пуст (по брифу — два тонких столбца у левого края); легенда «kiro / opencode» налегает на подписи оси; переключатели измерений «агент» и «модель» подписаны «нет метки в каталоге» (`dimensionLabel` вернул `null`, `to-option.ts:22-30`) · fact (ось — корень в коде; подписи — DOM); fact (бриф: пустота, наложение легенды; мной не пересмотрено)
- **W-25** — agents · панель «Снято в этом выпуске» · Заметки для разработчика («что убрали и почему») показаны внутри продуктового интерфейса · fact
- **W-26** — agents · страница целиком · 973 знака: один график, одна панель с голым URL `http://127.0.0.1:3300/d/otel-tokens` в качестве текста ссылки, одна панель заметок; `blocks: []` — страница не использует `agents.summary` · fact
- **W-27** — agents, observability · `OtelSessions`, панели Grafana · Один и тот же виджет `OtelSessions` на двух страницах (`AgentsPage.vue:3`, `ObservabilityPage.vue:21`); ссылки в Grafana — на трёх (`agents`, `session`, `observability`) в трёх разных оформлениях · fact (код)
- **W-28** — session · вся страница · Без id — 83 знака и подсказка «откройте страницу с #/session/<id>» (синтаксис URL в интерфейсе); в UI нет ссылки на неё ни с одной страницы (`rg '#/session'` вне тестов: только `legacy-hash.ts`); при этом занимает вкладку навигации. Списка сессий в клиенте нет: `sessionsQuery` группирует только по `agent`/`model`/`runtime` (`queries.ts:96-108`), и ни один виджет не запрашивает `session_id`. Но данные для списка потенциально есть: каталог `ops/otel/series-map.json:64-73` объявляет у `sessionCount` метки `currency`, `is_subagent`, `project_id`, `session_id` (`state: "present"`). Зато `agent` и `model` в этом списке **нет** — отсюда «нет метки в каталоге» в W-24. Блок `sessions.summary` списка не даёт: он отдаёт только счётчики (`harness/views/sessions.py:50-105`: `count`, `byOrigin`, `byCaller`, `liveness`, `byRepo`) · fact (код + DOM + каталог); assumption (что живой Prometheus возвращает значения по `session_id` — не проверено, O-1)
- **W-29** — observability · панели, `OtelCoverage` · Страница из 7 заголовков: короткие метрические названия «TTFT», «Ретраи» без пояснения; панель «Покрытие» — диагностика полноты данных — стоит в одном ряду с деловыми графиками · fact (заголовки), assumption (что «Покрытие» — служебное)

### Решения владельца, на которые она опирается

| ID | Решение | Где в документе |
|---|---|---|
| D-4 | `#/agents` сливается с `#/observability`; `#/agents` — редирект через `PageRoute.redirect` | Requirement 11.6, 1.6, Non-Goal 6 |
| D-5 | «Сессия» уходит из навигации; вход — список сессий в «Наблюдаемости» | Requirement 12.3, 12.5 |
| D-6 | Панель «Снято в этом выпуске» удаляется из UI, текст — в `docs/frontend.md` | Requirement 12.1 |

## Страница → секция → блок реестра

**`#/observability` — Наблюдаемость (включает «Агентов»)** · `blocks: []`, данные из `/api/otel/*`

| Секция | id блока(ов) | Виджет / что рисует |
|---|---|---|
| «Окно» | — | `MetricRange` → `Range` в каждый виджет |
| «Стоимость и задержки» | — | `OtelCost`, `OtelToolLatency`, `OtelRetries`, `OtelTtft` |
| «Сессии» (единственный экземпляр) | — | `OtelSessions` — стек по измерению `agent`/`model`/`runtime` |
| «Список сессий» | — | новый запрос `sum by (session_id)` по `sessionCount` (метка есть в каталоге, `series-map.json:64-73`); каждая строка — ссылка на `#/session/<id>` (Requirement 12.5); новый запрос в `entities/otel`, не новый блок реестра |
| «Покрытие данных» | — | `OtelCoverage` — матрица рантайм × поле |
| «Grafana» | — | один блок ссылок: токены, Prometheus, Tempo |

Бывшая страница `#/agents` целиком переезжает сюда: её `OtelSessions` — в секцию «Сессии», её панель Grafana — в «Grafana», панель «Снято в этом выпуске» — вон (Requirement 12.1).

**`#/session/:id` — Сессия** · `blocks: []`

| Секция | id блока(ов) | Виджет / что рисует |
|---|---|---|
| «Сессия» (единственная) | — | id из адреса → две ссылки Grafana через `tokensDashboardUrl` / `exploreUrl`; без id — пустое состояние осмысленным текстом; в боковой навигации отсутствует, входом служит список сессий |

## Термины

### 5.2 Агент и сессия

- **Сессия** — единица работы рантайма: один запуск CLI с одним id, один трейс, одна строка Grafana. Адрес — `#/session/<id>`. В данных: `summary.sessions` (`sessions.summary`), метрика `sessionCount`, один столбик на ось времени.
- **Агент** — метка рантайма внутри сессии (`kiro`, `opencode`), измерение графика (`dimensionLabel(map, "agent")`, `to-option.ts:22-30`). Агент не является страницей, сущностью или счётчиком сессий.
- Следствие: страница называется не «Агенты», а «Наблюдаемость», её секция — «Сессии», а «агент» — подпись одного из измерений (W-3, W-24).

## Требования

### Requirement 11: Читаемые оси и один экземпляр графика сессий (критерии 1-5 родителя; критерий 6 принадлежит `redesign-foundation`)

**User Story:** как владелец, я хочу видеть, когда шли сессии, а не 13-значные числа.

#### Acceptance Criteria

1. WHEN график сессий отображается THE ось времени SHALL показывать дату/время в человеческом виде, а не epoch-миллисекунды. Корень исправляется **на входе сборщика опций**: `to-option.ts:68-69` сейчас передаёт в `shortTime` число (`ts * 1000`, строка 68; `to-option.ts:47` — `import { shortTime }`), а `shortTime(isoValue: unknown)` по контракту принимает ISO-строку, распознаёт её регуляркой `ISO_PREFIX` и всё остальное отдаёт через `esc` как есть (`format.ts:139-148`); поэтому сборщик SHALL передавать `new Date(ts * 1000).toISOString()`. **Время — UTC**, как сегодня: `toISOString` всегда UTC, локальная зона не подставляется ни на одном шаге, иначе `OtelSessions.test.ts:177` перестанет совпадать на машине не в UTC. **Изменение контракта:** `option.xAxis.data` становится массивом ISO-производных строк (`"2020-11-28T21:04:22.000Z"` → после `shortTime` `"2020-11-28 21:04"`), а не пустых/числовых категорий; ожидание `opencode.data` (`[2, null, 5]`) по составу не меняется, меняется форма `xAxis.data`. Сигнатура и выход `shortTime` **не меняются** — функция заморожена `redesign-format` (Requirement 15.4), `format.test.ts:104-116` остаётся зелёным (закрывает W-24).
2. WHEN данных нет или их меньше одной точки THE виджет SHALL показывать пустое состояние по Requirement 17 с причиной, а не почти пустую диаграмму (закрывает W-24).
3. WHEN график отображается THE легенда SHALL не перекрывать подписи оси (закрывает W-24).
4. WHEN переключатель измерения недоступен THE подпись SHALL объяснять причину на языке интерфейса, а не словами каталога («нет метки в каталоге») (закрывает W-24).
5. WHEN `OtelSessions` включён в продукт THE он SHALL быть ровно на одной странице — «Наблюдаемость»; W-27 закрывается удалением второго экземпляра, а не переименованием (закрывает W-27).

### Requirement 12: Ни служебных заметок, ни сирот

**User Story:** как владелец, я не хочу видеть в продукте записки разработчика и пустые страницы.

#### Acceptance Criteria

1. WHEN страница строится THE панели «Снято в этом выпуске» в UI SHALL не быть; её текст (три пункта `agents.retired.*`) переезжает в `docs/frontend.md` (D-6, закрывает W-25).
2. WHEN выводятся ссылки в Grafana THE они SHALL быть карточками с названием и пояснением, а не голым URL, в едином оформлении на всех страницах (закрывает W-26, W-27).
3. WHEN навигация отображается THE страницы «Сессия» в ней SHALL не быть (D-5); маршрут `#/session/:id?` и старая закладка `#session/<id>` продолжают работать. Без id страница SHALL показывать пустое состояние без синтаксиса `#/session/<id>` и вести к списку сессий (закрывает W-28).
4. WHEN на экране есть блок «Покрытие» THE он SHALL быть визуально отделён от деловых графиков и подписан как качество данных (закрывает W-29).
5. WHEN страница «Наблюдаемость» отображается THE в секции «Список сессий» SHALL быть список сессий окна из запроса `sum by (session_id)` по `sessionCount`, и каждая строка SHALL быть ссылкой на `#/session/<id>` (D-5, закрывает W-28). Запрос — новый вызов в `entities/otel` (`queries.ts`), не новый блок реестра. Метка `session_id` сегодня объявлена каталогом `ops/otel/series-map.json:64-73` (`state: "present"`). Секция SHALL различать четыре состояния `useRangeQuery` (`loading` / `ok` / `empty` / `unavailable`, `shared/lib/useRangeQuery.ts:30`) и три отдельных текста пустоты и отказа:
   - **метки нет в каталоге** (`labels` не содержит `session_id` или `state` не `present`) — «В каталоге метрик нет метки session_id; список сессий недоступен» (по образцу `isDimensionEnabled`, `to-option.ts:33-35`);
   - **нет серий за окно** (успешный ответ, `empty`) — «Нет сессий за окно {окно}» с названием окна (Requirement 17.1), а не «нет метки»;
   - **запрос завершился ошибкой** (`unavailable`: сеть, ответ `status !== "success"` или тело с ошибкой) — «Метрики недоступны» (существующий ключ `obs.sessions.unavailable` из каталога виджета `widgets/otel-sessions/i18n/ru.json:8`), без названия окна и без «нет данных». Источник состояния — `classifyAnswer` (`shared/lib/useRangeQuery.ts:74-80`: `status !== "success"` → `unavailable`) и `failureState` (`:68-71`, брошенное значение → `unavailable`).
   WHEN ответа нет совсем THE секция SHALL оставаться в `loading` («загрузка…», `obs.sessions.loading`): таймаута в клиенте нет и эта спека его не вводит (Non-Goal 2 этой спеки). Проба живого Prometheus и ограничение числа строк — O-1 родителя.
   WHEN ответ пришёл, но `data.result` пуст (успех без серий) THE это ветка «нет серий за окно», а не ошибка (`isRangeEmpty`, `shared/lib/useRangeQuery.ts:59-66`).
   WHEN строка списка пришла с пустым значением метки (`session_id` — пустая строка) THE она SHALL попадать под ключ `obs.sessions.unlabeled` («без метки») и SHALL NOT быть ссылкой на `#/session/` — пустой id не маршрут; порог и порядок строк задаёт `design.md` из O-1.
   WHEN конфиг Grafana не получен (`useGrafanaBase()` вернул `null`, `entities/grafana-link/model/useGrafanaBase.ts:24-40` — запрос падает или сервер молчит) THE карточки Grafana SHALL оставаться скрытыми, а на их месте — `data-grafana-down` с `obs.grafana.down` («Grafana недоступна», `ObservabilityPage.vue:85-87`); `OtelSessions` и остальные виджеты при этом рисуются как обычно: конфиг от них не зависит.

## Пустота и отказ по секциям

Страница не читает борд (`blocks: []`), поэтому «блок не пришёл» для неё означает **конфиг или ответ `/api/otel/*`**, а не `store.has`. Четыре состояния одного окна — `useRangeQuery` (`shared/lib/useRangeQuery.ts:30`): `loading`, `ok`, `empty`, `unavailable`. Правило текста одно (foundation Requirement 17.1): называть окно, а не печатать ноль.

| Секция | Ответа нет (`loading`) | Ошибка (`unavailable`) | Ноль данных (`empty`) | Ровно одна точка/строка |
|---|---|---|---|---|
| «Окно» (`MetricRange`) | **пустого состояния нет по построению**: это элемент управления из локального состояния, сетевых запросов он не делает (`features/metric-range/model/useMetricRange.ts`), поэтому четыре клетки для него не заполняются | — | — | — |
| «Стоимость и задержки» (`OtelCost`, `OtelToolLatency`, `OtelRetries`, `OtelTtft`) | `.empty-state--loading` с `obs.*.loading` («загрузка…») | `.empty-state--unavailable` с `obs.*.unavailable` («метрики недоступны»); у `OtelTtft` — `obs.ttft.absent` («Провайдер не отдаёт TTFT»), если продьюсер поля не отдаёт | `.empty-state--empty` со своим `obs.*.noData` / `empty` — одна фраза на все четыре виджета, **«За окно {window} данных нет»** (`.empty` у `OtelCost` и `OtelToolLatency`, `.noData` у `OtelRetries` и `OtelTtft`; имя окна приходит как `window-label` от `windowNameOf`) | график рисуется, `EmptyState` нет |
| «Сессии» (`OtelSessions`) | `.empty-state--loading`, `obs.sessions.loading` | `.empty-state--unavailable`, `obs.sessions.unavailable` | `obs.sessions.noData` («За окно {window} данных нет»); при выключенном измерении — причина из Requirement 11.4 | один столбик (`OtelSessions.test.ts:177`) |
| «Список сессий» | `.empty-state--loading`, `obs.sessions.loading` | `obs.sessions.unavailable` (Requirement 12.5) | «Нет сессий за окно {окно}» (Requirement 12.5, новый ключ `obs.sessions.emptyWindow`) | одна строка-ссылка; пустой `session_id` — не ссылка, подпись `obs.sessions.unlabeled` |
| «Покрытие данных» (`OtelCoverage`) | `obs.coverage.loading` | `obs.coverage.unavailable` | `obs.coverage.noData`; поле без метки рантайма — `obs.coverage.notAttributable` (третье состояние, не ноль) | одна ячейка матрицы со счётчиком |
| «Grafana» | карточки скрыты, `data-grafana-down` с `obs.grafana.down` («Grafana недоступна») | то же: конфиг не получен = `null` (`useGrafanaBase.ts:24-40`) | не применимо — фиксированные три ссылки | не применимо |
| `#/session/:id` | не применимо — данных не грузит | не применимо | без id — пустое состояние с новым ключом `session.pick` (ru «Выберите сессию из списка в «Наблюдаемости»», en «Pick a session from the list in Observability»); с id, но без конфига Grafana — существующий `obs.grafana.down` (**переиспользуется**, не создаётся; `session.grafanaUnavailable` из `pages/session/i18n/ru.json` остаётся, но спека его не требует) | две ссылки (токены, трейс) |

Новые ключи этой спеки — два: `obs.sessions.emptyWindow`, `session.pick` (оба в ru и en). `chart.unavailable` здесь только цитируется (владелец — `redesign-money`). `obs.grafana.down` — существующий ключ слайса `pages/observability/i18n`; `obs.sessions.unavailable` — существующий ключ **каталога виджета** `widgets/otel-sessions/i18n/ru.json:8` (en — `en.json:8`), страница его не заводит.

## Owner-тесты, которые эта спека ломает или обновляет

| Тест | Что держит | Какое требование ломает |
|---|---|---|
| `web/src/entities/otel/model/queries.test.ts` | запросы `entities/otel` | Requirement 12.5: один новый запрос `sum by (session_id)` — один тест на одно поведение (`mvp`) |
| `web/src/pages/agents/AgentsPage.test.ts:82` | текст «Снято в этом выпуске» на странице | Requirement 12.1 |
| `web/src/pages/session/SessionPage.test.ts:62,90` | «Сессия {id}» и «Сессия не выбрана» | Requirement 12.3 (формулировка пустого состояния) |
| `web/src/widgets/otel-sessions/OtelSessions.test.ts:177` — `it("stacks one bar per label value and keeps a missing point null, never a 0")` | стек по метке, `null` вместо 0, `null` вместо пустой оси; категории оси берутся из `shortTime(ts * 1000)` | Requirement 11.1: категории становятся ISO-строками, поэтому ожидание `opencode.data` (`[2, null, 5]`) и форма `option.xAxis.data` меняются вместе со сборщиком; `toSessionsOption([], …) === null` и `null`-точка — не меняются |

## Non-Goals

1. Новый блок реестра для сессий: не вводится; `sessions.summary` отдаёт только счётчики и не потребляется (D-17, Non-Goal 8 родителя).
2. Таймаут запросов к `/api/otel/*`: не вводится (Non-Goal 14 родителя; в клиенте его нет — `rg "timeout|AbortController|signal"` по `shared/api/http.ts` и `otel-client.ts` даёт 0 совпадений); запрос без ответа остаётся в `loading`.
3. Механизм редиректа `#/agents`: `redesign-foundation`.
4. Бэкенд и сам каталог `ops/otel/series-map.json`.
