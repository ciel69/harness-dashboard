# Design: coverage-honest

## Overview

Панель «Покрытие данных» отвечает на один вопрос: **что из каталога метрик вообще раскладывается по рантаймам**. Сегодня она отвечает на него тридцатью шестью штриховками и одним закрашенным столбцом, а ещё молча теряет данные, чьё значение метки не совпало со словарём каталога.

Вторая поверхность этой спеки — панель «TTFT»: единственное место на странице, где печатается время до первого токена. Сегодня она печатает «Провайдер не отдаёт TTFT» и не делает ни одного запроса (`OtelTtft.vue:208-213`), хотя стор opencode несёт `time.firstToken` в 400 из 400 новейших сообщений. Спека делает эту фразу правдой ровно там, где она правда, и печатает измерение там, где оно есть — с сортом источника (R8).

Спека переставляет поверхности панели по важности и делает её ответ выводимым из каталога:

| Поверхность | Что отвечает | Источник |
|---|---|---|
| Блок ответа (новый) | сколько полей всего, сколько раскладывается, сколько нет, чего не хватает | `ops/otel/series-map.json` |
| Разрез (новый) | единственный раскладываемый разрез: вызовы спанов по рантаймам, с группой «без метки» | один мгновенный ответ стека |
| Матрица (существующая, свёрнутая) | состояние каждой клетки «рантайм × поле, у которого есть серия»: столбцов шесть (R5.7), строк — объединение R5.4, то есть на измеренном каталоге 8 × 6 = 48 клеток; фиксированного числа спека не обещает | каталог + тот же ответ |
| Строки TTFT (новые, в существующей панели `OtelTtft`) | time-to-first-token по рантаймам, у которых оно измерено, с сортом источника и мгновением пробы | `ops/otel/ttft-measured.json` (артефакт пробы) |

Требования: `.opencode/specs/coverage-honest/requirements.md` (R1–R7). Правило состояний клетки — `frontend-vue` Requirement 7.5; подпись и отделение панели — `redesign-observability` Requirement 12.4. Токены, `EmptyState`, `Panel`-подобная рамка (`section.panel`) — из базы: новых shared-компонентов спека не заводит.

## Решения

**D-1. Блок ответа и разрез первыми, матрица — свёрнутой деталью (закрывает вопрос владельца из наработки).** Наработка спрашивала, нужна ли матрица как второстепенная деталь. Ответ: да, но только внутри `<details>`. Так сохраняются все клетки (столбцов после R5.7 шесть, строк — сколько даёт объединение R5.4, поэтому число клеток выводится, а не фиксируется), R7.5 и его тесты, и панель перестаёт начинаться с тридцати штриховок. Отмена — одна правка `<details open>` в компоненте и одна строка здесь.

**D-2. Разрез печатает величину поля, а не число серий.** Запрос меняется с `count by (<label>) (<name>)` на `sum by (<label>) (<name>)`. Причина измерена 29.11.2026: `count by (harness_runtime) (traces_span_metrics_calls_total)` отвечает `opencode 163 / hermes 2 / kiro 2 / без метки 38` — это **серии**, то есть объём данных, а подпись «вызовы спанов» обещает количество вызовов; `sum by (…)` отвечает `781 / 41 535 / 2 / 34 802`. Это тот же класс ошибки, что «Сессии» печатали нулём 29.11.2026: подпись называла одно, запрос отвечал о другом. Число серий панель после правки не печатает нигде.

**D-3. Строки разреза — из ответа; строки матрицы — объединение.** Разрез показывает **факт**: группы, которые ответ нёс, и группу без метки. Матрица показывает **ожидание против факта**: значения `runtimes` каталога, значения из ответа и «без метки». Поэтому объявленный рантайм без данных (`claude-code`, `codex`, `kiro-cli`, `kiro-ide` — `fact` 29.11.2026) стоит в матрице как `no-data` и **не** стоит в разрезе пустой строкой.

**D-4. Значение вне словаря каталога показывается, а не теряется.** `fact`: стек отдаёт `harness_runtime="kiro"` (2 вызова), а каталог объявляет `kiro-cli` и `kiro-ide`. Сегодня эти две серии не видны нигде. После правки `kiro` получает строку и в разрезе, и в матрице, с меткой «вне каталога» (`obs.coverage.outsideCatalog`) и пояснением в `title`. Панель не чинит словарь (Non-Goal 1) — она перестаёт скрывать расхождение.

**D-5. «Без метки» — состояние, а не потеря.** Группа без значения метки печатается последней строкой разреза со своим числом (34 802) и отдельной строкой матрицы (`data-runtime=""`). Слово — «без метки», то же, что в списке сессий (`obs.sessions.unlabeled`), чтобы одно понятие не называлось двумя словами.

**D-6. Блок ответа выводится из каталога, никогда из литералов.** Группы считаются по `runtimeLabel` и `name` записи каталога, в этом порядке: `name === null` → «не пишется вовсе»; иначе `runtimeLabel !== null` → «раскладывается»; иначе → «не определяется по рантайму». Запись с обоими признаками (`name === null` и `runtimeLabel !== null`) попадает **только** в `absent`, потому что без имени запрос не строится (`coverageQueries` возвращает `null` ровно по тому же правилу), и счёт запросов совпадает со счётом «раскладывается». Имена полей приходят через `obs.coverage.field.<field>`, имя отсутствующей метки — из `runtimeLabel` раскладываемого поля. Литерала «harness_runtime» в компоненте нет.

**D-7. Счётчики в блоке ответа — без согласования по числу.** Русская подпись «1 поле / 5 полей» требует склонения по числу, а реализация этого не стоит. Строка счёта печатает пары «подпись: число» (`полей в каталоге: 7 · по рантайму раскладывается: 1 · не определяется по рантайму: 5 · не пишется вовсе: 1`) — форма подписи фиксирована, число подставляется.

**D-8. `agent` — роль, а не рантайм.** `fact`: значения `agent` у `cost` — `conductor`, `backend`, `build`, `architect`, `explore`, `reviewer`, `ui-polisher`; у спанов то же в `harness_agent`. Панель не подставляет их в разрез и не считает поле с `agent` раскладываемым (R3.4, R3.5).

**D-9. Мгновенный ответ, окно — повод перезапросить.** Запрос остаётся мгновенным (`otelQuery(expr)` без `time`, как в базе), подпись называет мгновение через `localClock` и говорит, что окно к разрезу не применяется. Арифметика окна (`increase`, `rate`, `offset`, `@`) в разрез не заводится.

**D-10. Стек недоступен — панель отвечает всё равно.** Блок ответа считается из каталога, поэтому остаётся на экране и при `unavailable`, и при `loading`; одной фразой заменяются только разрез и матрица (R6.2).

**D-11. Режим.** `Mode: stabilize`, `_Tests: mvp`: контракт уже выпущенной панели исправляется, по одному владеющему тесту на поведение, без фаззинга и golden-файлов.

**D-12. TTFT уходит из сетки и получает свою поверхность.** Состояние клетки отвечает на вопрос «раскладывается ли поле меткой рантайма», и для `ttft` ответ «нет» навсегда: у поля нет ни серии, ни метки. Измеренное число opencode привязано к рантайму **тождеством источника** (стор — это стор opencode), а не значением метки, то есть отвечает на другой вопрос. В одной клетке два вопроса не живут.

Отвергнутый вариант (b) «матрица сохраняет столбец, заполнены только измеренные клетки, каждая клетка называет источник»: клетке пришлось бы нести сорт, которого нет ни в `CoverageCellState` (четыре состояния, R7.5), ни в легенде; шесть клеток дали бы один число и пять «нельзя», то есть ту же доску плашек, ради устранения которой спека написана; а числу некуда положить мгновение пробы и размер выборки. Пятое состояние или поле `source` у `CoverageCell` покраснело бы на всех R7.5-тестах ради столбца, который на пять рантаймов из шести отвечает «нет».

Отвергнутый вариант (c) «оставить столбец как `not-attributable` и переписать только фразу»: шесть штриховок, не говорящих ничего сверх пяти соседних столбцов, при том что единственное упоминание TTFT на странице остаётся словом «нет».

Поверхность — **существующая панель `OtelTtft`**, а не блок внутри «Покрытия»: блок внутри дал бы странице две поверхности TTFT, а правило «одна поверхность на состояние» именно этого и не разрешает.

**D-13. Механизм доставки числа — измеренный артефакт, а не маршрут и не блок.** Рассмотрены три пути. (i) Новый маршрут `/api/ttft` в `harness/app/handlers/`: HTTP-контракт над sqlite-файлом, при том что соседний модуль заявляет «opens no file by construction» (`harness/app/handlers/otel.py:38`); это новый контракт, то есть T3, и покупает он только свежесть. (ii) Блок реестра плюс коллектор на `/api/live` — канонично для происхождения (`harness/app/blocks/derived.py:42`), но делает `blocks: []` страницы (`web/src/pages/observability/index.ts:26`) ложью, добавляет запись в реестр и тянет правку уровня страницы. (iii) Измеренный артефакт `ops/otel/ttft-measured.json`, который клиент импортирует через `@ops/*` ровно так же, как каталог (`entities/otel/model/series-map.ts:13`, `web/tsconfig.json:21`), а пишет `scripts/otel-ttft-probe.py`.

Выбран (iii): ни одного нового контракта, ни одной правки сервера, у артефакта есть названный писатель и команда в документации, а устаревание подписано мгновением (D-17). Цена — свежесть; она записана открытым вопросом в `requirements.md`, а не замазана словом «живой».

**D-14. Сорт источника: слова P2 в артефакте, слова контракта в адаптере, связь — одной строкой.** `docs/telemetry-plane.md:137-140` (P2) называет качество доказательства `measured / claimed / estimated`; `:862` называет возможность адаптера `direct / estimated / none`. Оба словаря существуют и четвёртого не нужно: артефакт несёт `provenance: "measured"` (вопрос «какое это число»), адаптер несёт `capability: "direct"` (вопрос «как я его достаю»), панель печатает только `measured` и `estimated` — слова `direct` и `none` на экран не выходят.

Из трёх слов P2 к TTFT применимы два, и это не сокращение ради краткости: `claimed` — сорт для числа, которое **заявил исполнитель** (агент отчитывается о своих токенах и деньгах), а о своём TTFT агент не отчитывается вовсе, поэтому заявлять нечего; `none` — слово возможностей адаптера (`:862`), а не сорт доказательства, и «сорта нет» выражается отсутствием строки, а не третьим значением. Значит `TtftProvenance` — ровно `"measured" | "estimated"` (см. «Артефакт TTFT»), ключей `obs.ttft.kind.none` и `obs.ttft.kind.claimed` не существует и не заводится, а `ttftRows` отбрасывает строки без положительного `n` ещё до разметки, поэтому строка с неизвестным сортом до экрана не доходит.

Отвергнуто: переименовать значение возможности в `measured` — в одном словаре оказались бы два слова для одного качества (`tokens: "direct"` остался бы), и пришлось бы править словари трёх адаптеров без выгоды для читателя.

`direct` здесь SHALL NOT читаться как «провайдер сообщил»: `time.firstToken` — поле, которое opencode пишет у себя, а `firstToken − created` — арифметика над двумя штампами одной записи, то есть **наблюдение клиента**. Это говорят докстринг адаптера (R8.3) и `title` строки (R8.5), и это же — единственное, что отличает число от `estimated` у kiro и claude, где сравниваются штампы **разных** записей.

**D-15. Никакого числа «по рантаймам в целом».** Ни среднего, ни суммы, ни «TTFT в целом»: P2 прямо запрещает сливать сорта, а сложение `measured` с `estimated` — ещё и разные величины. Сегодня правило выполняется тривиально (одна строка), поэтому оно держится тестом на фикстуре из двух строк с разными сортами (R8.6): правило без теста — пожелание, а это написано ради дня, когда появится второй читатель.

**D-16. Каталог главнее артефакта.** Если у продьюсера когда-нибудь появится гистограмма TTFT, каталог объявит `name`, и прежний путь (график `histogram_quantile`) вернётся, а строки артефакта скроются. Приоритет — одно вычисляемое условие и тест (R8.7), а не порядок ветвей в шаблоне: порядок `v-if` контрактом не является.

**D-17. Артефакт — выборка по числу сообщений, а не окно.** Проба меряет N новейших ассистентских сообщений (по умолчанию 400) и записывает `limit` и `kept`; временного окна в числе нет. Поэтому период страницы его не фильтрует и не перезапрашивает, а подпись говорит «окно страницы не применяется» — та же форма фразы, что у подписи разреза (R6.4), потому что ситуация та же: мгновение, а не интервал. Альтернатива (окно) потребовала бы прогона пробы под каждый период страницы — это и есть живой путь из открытого вопроса. Разница с подписью разреза ровно одна и она о формате: у разреза `{at}` — `localClock` (`HH:MM`, потому что ответ получен сейчас, а опрос идёт раз в 30 с), у артефакта — `localDateTime` (`29.11 15:26`, потому что число может пролежать дни и «15:55» без даты неотличимо от сегодняшнего; `format.ts:258` против `:272`, `format.test.ts:142-155`).

**D-18. Каталог не получает записи TTFT; запись остаётся `absent-by-design`, и панель её не цитирует.** Контракт каталога — «одна запись = одно семейство серий Prometheus», и заполняет его `scripts/otel-series-probe.py --write`, который проставляет `labels` и `runtimeLabel` и **никогда** не трогает `state` (`ops/otel/series-map.json:13-15`: «`--write` never touches `state`»; `scripts/otel-series-probe.py:31,320`). Число из стора серией не является и `expr` не имеет: запись в каталоге дала бы пробе поле, которое она не может заполнить, а клиенту — `name`, по которому нельзя построить запрос. Владелец изменения — **контракт адаптера** (`docs/telemetry-plane.md` §4 `:385`, §8.2 `:862`), материализованный в `harness/sources/runtimes/opencode.py`, и **`docs/otel-stack.md:1118/1231`**, чьё `missing (doc says ✅ time.firstToken)` и есть то расхождение, которое спека закрывает.

`state` и `note` записи `ttft` устроены иначе, и это надо назвать точно: **автоматического писателя у них нет** — `--write` не трогает ни `state`, ни `note`, поэтому обе строки заполнены рукой (`fact`: `ops/otel/series-map.json:113-120`). Значит «её владелец — проба каталога» было бы неверно, а «панель перестаёт её цитировать» — неверно дважды: `note` до панели не доходит ещё и сегодня (`OtelTtft.vue:6-8`, владеющий тест `OtelTtft.test.ts:85`), то есть цитировать было нечего. Правка `note` — работа владельца каталога, не пробы и не этой спеки (Non-Goal 1). Рекомендация отдельной единицей: научить пробу владеть `state` и `note` — тогда расхождение между записью и измерением перестанет зависеть от памяти человека, а не от аккуратности правки.

## Architecture

### Каркас панели

```
section.panel.obs-page__coverage[data-coverage]            (страница, без правок)
└─ section[data-widget="otel-coverage"][data-coverage-state="loading|ready|unavailable"]
   ├─ h3.otel-coverage__title                              obs.coverage.title         (без правок)
   ├─ p.otel-coverage__subtitle                            obs.coverage.subtitle      (без правок)
   ├─ div.otel-coverage__answer[data-coverage-answer]                                 (новое, R1)
   │  ├─ p.otel-coverage__counts[data-coverage-counts]      obs.coverage.answerCounts
   │  ├─ p.otel-coverage__line[data-coverage-attributable]  obs.coverage.answerAttributable
   │  ├─ p.otel-coverage__line[data-coverage-missing]       obs.coverage.missingLabel  (только если метка есть)
   │  │  └─ code.otel-coverage__mono                        имя метки, R1.5; font-family: var(--mono)
   │  ├─ p.otel-coverage__line[data-coverage-not-attrib]    obs.coverage.answerNotAttributable
   │  │  └─ span.otel-coverage__field[data-field-title][title]  имя поля; title = obs.coverage.labelsTitle (R3.2)
   │  └─ p.otel-coverage__line[data-coverage-absent]        obs.coverage.answerAbsent
   ├─ div.otel-coverage__cut[data-coverage-cut]                                       (новое, R2)
   │  └─ table.otel-coverage__cut-table
   │     ├─ thead: obs.coverage.cutRuntime | obs.coverage.cutCalls
   │     └─ tbody: tr[data-cut-row][data-cut-runtime]
   │        │   data-cut-runtime   — на каждой строке, сырое значение метки ("" у группы без метки)
   │        │   data-cut-unlabeled — только у строки «без метки», значение ""
   │        │   data-cut-outside   — только у строки вне каталога, значение ""
   │        ├─ th[scope="row"]  значение метки | obs.coverage.unlabeled | span.otel-coverage__outside
   │        └─ td.otel-coverage__value  число (или 0)
   ├─ details.otel-coverage__matrix[data-coverage-matrix]                             (свёрнуто, R5)
   │  ├─ summary                                          obs.coverage.matrixSummary
   │  ├─ div.otel-coverage__scroll → table.otel-coverage__grid                        (без правок формы)
   │  └─ ul.otel-coverage__legend                          obs.coverage.legend        (без правок)
   └─ p.otel-coverage__caption                             obs.coverage.caption       (новое, R6.4)
```

Пустое состояние отказа (`unavailable`) и загрузки заменяет разрез и `details` **одним** `EmptyState`; блок ответа остаётся (D-10).

Столбцы матрицы — `fieldsOf(map)` без полей с `state: "absent-by-design"` (R5.7): сегодня шесть; строк на измеренном каталоге восемь (шесть объявленных, `kiro` из ответа и «без метки»), то есть 48 клеток и 40 штриховок. Число клеток — произведение строк (R5.4) и столбцов (R5.7), а не константа: оно меняется вместе с ответом стека. `seriesKeys` (`entities/otel/model/series-map.ts:21`) не меняется — это список полей каталога, а не список столбцов, и блок ответа по-прежнему считает семь.

**Комментарии, которые станут ложью.** `widgets/otel-coverage/model/grid.ts:65,75` (объяснения к `strengthOf` и к полю значения клетки) и `entities/otel/model/coverage.ts:20-28` (расчёт клетки) описывают **число серий** — после смены семантики это неверное описание кода. Задача 1 переписывает их под величину группы одной строкой каждый; оставлять комментарий, противоречащий коду, нельзя, потому что следующий читатель поверит комментарию, а не `git log`.

### Панель TTFT: каркас

```
section[data-widget="otel-ttft"]
├─ BaseChart                                          (сегодняшний путь; только когда каталог объявил серию, D-16)
└─ div[data-ttft-measured]                            (новое; только когда isAbsent, R8.4)
   ├─ ul[data-ttft-rows] → li[data-ttft-row][data-ttft-runtime][data-ttft-provenance]
   │  ├─ видимый текст                 obs.ttft.row: «{runtime} · {kind} · p50 {p50} мс · p90 {p90} мс · {n} сообщений»
   │  └─ title                         obs.ttft.mechanism (R8.5)
   ├─ p[data-ttft-not-measured]        obs.ttft.notMeasured (R8.10)
   └─ p[data-ttft-caption]             obs.ttft.caption (R8.9)
```

`data-ttft-provenance` — атрибут для теста, а не видимый текст: сорт различим в разметке и назван в строке **один раз** (`{kind}` внутри `obs.ttft.row`), потому что отдельный элемент рядом с той же строкой напечатал бы слово дважды. Порядок строк — по убыванию `p50`, при равенстве по имени рантайма, чтобы два прогона одной пробы печатали один порядок (то же правило, что у разреза, R2.5). Никакого итога под списком нет (D-15).

### Разрез: правила строк

Источник — единственный ответ раскладываемого поля (сегодня `spanCalls`). Ответ приходит как `OtelQueryResult` с `data.result[]`, у каждой серии `metric[<runtimeLabel>]` и `value[1]`.

| Правило | Значение |
|---|---|
| Группировка | по `metric[<runtimeLabel>]`: значение строкой, `undefined` → группа `""` |
| Значение группы | сумма `Number(value[1])` по её сериям; нечисловые значения пропускаются |
| Состав строк | только группы, которые ответ нёс (R2.2); группы `""` — отдельная строка «без метки» |
| Порядок | значение по убыванию, при равенстве — по строке метки (`localeCompare`), группа `""` — последняя |
| Вне каталога | `!declared.includes(value)` у непустой группы → `outsideCatalog: true` |
| Число | печатается всегда, включая `0` (R2.6) |
| Ноль групп | одна фраза `obs.coverage.cutEmpty` с именем метки (R2.7) |
| Атрибуты строки | `data-cut-runtime` — на каждой строке, сырое значение метки; `data-cut-unlabeled` — только у строки «без метки», значение `""`; `data-cut-outside` — только у строки вне каталога, значение `""`. Безусловных `data-cut-unlabeled`/`data-cut-outside` не бывает: на каждой строке они матчили бы весь `<tbody>` и R2.3/R2.4 стали бы непроверяемыми |
| Мгновение подписи | `receivedAt` — `Date.now()` в обработчике успешного ответа, в `localClock`; не `value[0]` и не `range.end` (R6.4). Печатается и при пустом ответе. Дату здесь не печатаем намеренно: разрез — ответ, полученный сейчас, а дата нужна там, где число живёт днями (D-17) |
| Отказ единственного поля (`status: "error"`) | таблицы нет, `[data-coverage-cut]` остаётся и печатает фразу `obs.coverage.unavailable` (R6.3); `cutEmpty` здесь не печатается |
| Два раскладываемых поля (сегодня невозможно) | у каждого своя таблица со своим `[data-coverage-cut]` и `data-coverage-cut-field="<field>"`; хуки не задваиваются, потому что адресуются по полю |

### Матрица: правила строк и клеток

| Правило | Значение |
|---|---|
| Состав строк | `map.runtimes` ∪ значения метки из ответов полей с `runtimeLabel` ∪ `""`, если такая группа есть (R5.4) |
| Порядок строк | данные по убыванию значения → объявленные без данных (в порядке каталога) → `""` последней |
| Порядок при двух раскладываемых полях | значение строки — сумма по всем раскладываемым полям, убывание по этой сумме, при равенстве — по строке метки (`localeCompare`); строка без значения ни в одном поле уходит в «объявленные без данных». Решается один раз в `rowsOf`, а не в шаблоне |
| Подпись строки | сырое значение метки (как в базе); `""` → `obs.coverage.unlabeled`; вне каталога — плюс `span.otel-coverage__outside` |
| Столбцы | `fieldsOf(map)` — порядок `seriesKeys`, пересечённый с ключами каталога, **без полей с `state: "absent-by-design"`** (R5.7): сегодня шесть |
| Клетка `not-attributable` | у поля `runtimeLabel === null` (решает каталог, до ответа) |
| Клетка `unavailable` | `runtimeLabel` есть, но ответа нет или `status === "error"` |
| Клетка `data` | у поля `runtimeLabel` есть и в ответе нашлась хотя бы одна серия группы; `value` — сумма группы |
| Клетка `no-data` | `runtimeLabel` есть, ответ успешен, серий группы нет |
| Число в клетке | печатается только у `data` и только при `value > 0` (R4.4); `0` не печатается нигде |
| Текст клетки (`cellText`) | `data` при `value > 0` → `obs.coverage.data` с `{count: value}`; `data` при `value === 0` → `obs.coverage.dataNoCount` («данные» без числа), потому что «данные (0)» напечатало бы ноль; `no-data`/`not-attributable`/`unavailable` — свои ключи без подстановок |
| `title` нераскладываемого поля | живёт на `span.otel-coverage__field[data-field-title]` — имени поля внутри строки `[data-coverage-not-attrib]` (R3.2), а не на `p` строки: `{labels}` — `labels` **этого** поля через запятую, `{label}` — `answer.runtimeLabels.join(', ')`. Строка целиком `title` не несёт |
| `title` строки вне каталога | `obs.coverage.outsideCatalogTitle` с `{runtime}` = значением метки |
| Сила заливки | `strengthOf(value)` = `min(0.96, 0.6 + 0.12 * (max(value, 1) - 1))`; слагаемое — значение группы, а не число серий |

### Data Models

Контракты меняются в трёх модулях `entities/otel` и одном модели виджета. Всё — клиент, публичного API и сериализации нет.

```ts
// web/src/entities/otel/model/types.ts
export type CoverageCellState = "data" | "no-data" | "not-attributable" | "unavailable";

export type CoverageCell = {
  field: SeriesKey;
  runtime: string;            // "" — группа без значения метки
  state: CoverageCellState;
  value?: number | null;      // БЫЛО: series?: number — число серий (types.ts:50); СТАЛО: величина группы
                              // необязательное, потому что существующая ветка coverage.ts:62-63 отдаёт
                              // { field, runtime, state } без поля, а `"strict": true` (web/tsconfig.json:7)
                              // не даст присвоить такой литерал обязательному nullable-полю;
                              // coverageCell у `data` всегда пишет сумму группы, у остальных состояний — null
};

// новое
export type CoverageCutRow = {
  runtime: string;            // сырое значение метки, "" для группы без метки
  value: number;              // сумма группы
  unlabeled: boolean;         // runtime === ""
  outsideCatalog: boolean;    // значение есть в ответе, но не в каталоге
};
```

```ts
// web/src/entities/otel/model/queries.ts — сигнатура не меняется, меняется строка запроса
export function coverageQueries(map: SeriesMap): { field: string; runtime: string; expr: string | null }[];
// expr = runtimeLabel === null || entry.name === null ? null : `sum by (${runtimeLabel}) (${entry.name})`
// БЫЛО: `count by (${runtimeLabel}) (${entry.name})`

// web/src/entities/otel/model/coverage.ts — сигнатуры cellState/coverageCell не меняются
export function cellState(field: SeriesEntry, runtime: string, answer: OtelQueryResult | null): CoverageCellState;
export function coverageCell(field: SeriesEntry, fieldKey: SeriesKey, runtime: string, answer: OtelQueryResult | null): CoverageCell;
export function cutRows(field: SeriesEntry, answer: OtelQueryResult | null, declared: readonly string[]): CoverageCutRow[]; // новое

// web/src/entities/otel/index.ts — к экспорту добавляются cutRows и type CoverageCutRow
```

```ts
// web/src/widgets/otel-coverage/model/answer.ts — новый модуль, владеющий тест — answer.test.ts (R7.4)
export type CoverageAnswer = {
  fields: SeriesKey[];          // все поля панели в порядке seriesKeys
  attributable: SeriesKey[];    // name !== null && runtimeLabel !== null
  notAttributable: SeriesKey[]; // name !== null && runtimeLabel === null
  absent: SeriesKey[];          // name === null (проверяется первым: запрос по такому полю не строится)
  runtimeLabels: string[];      // уникальные непустые runtimeLabel, в порядке появления
};
export function coverageAnswerOf(map: SeriesMap): CoverageAnswer;

// web/src/widgets/otel-coverage/model/grid.ts
export type CoverageAnswers = Partial<Record<SeriesKey, OtelQueryResult | null>>;   // существующий тип, не меняется
export type CoverageGridCell = CoverageCell & {                       // существующий тип, поле `series` → `value`
  rowIndex: number; colIndex: number; mark: CoverageCellState; text: string; strength: number;
};
export type CoverageLegendEntry = { mark: CoverageCellState; text: string };        // существующий тип, не меняется
export function fieldsOf(map: SeriesMap): SeriesKey[];                              // сигнатура без изменений; тело — seriesKeys ∩ ключи каталога, минус записи со state === "absent-by-design"
export function rowsOf(map: SeriesMap, answers: CoverageAnswers): string[];         // новое, R5.4
export function buildCoverageGrid(map: SeriesMap, answers: CoverageAnswers): CoverageGridCell[];
export function coverageLegend(): CoverageLegendEntry[];                            // без изменений
export function cellText(cell: CoverageCell): string;                               // существующая функция
export function strengthOf(value: number): number;                                  // аргумент — величина группы
```

`cellText(cell)` — два случая для состояния `data`: `value > 0` печатает `obs.coverage.data` с `{ count: cell.value }`, `value === 0` печатает `obs.coverage.dataNoCount` («данные», без числа), потому что «данные (0)» напечатало бы ноль. Ключ `obs.coverage.data` и его плейсхолдер `{count}` заморожены (R7.2), меняется только то, что в него подставляется: величина группы вместо числа серий, и только когда она положительна. Для остальных состояний `cellText` возвращает `obs.coverage.noData` / `notAttributable` / `unavailable` без подстановок, как в базе.

### Артефакт TTFT

Форма файла — контракт между пробой и клиентом, поэтому она записана целиком, а не описана словами.

```ts
// ops/otel/ttft-measured.json — пишет scripts/otel-ttft-probe.py --write, читает клиент
export type TtftProvenance = "measured" | "estimated";   // два применимых слова P2 (docs/telemetry-plane.md:137-140);
                                                          // "claimed" к TTFT не относится, "none" — слово возможностей
                                                          // адаптера (:862), а не сорт, и значением не бывает (R8.1)

export type TtftMeasuredRow = {
  runtime: string;        // имя рантайма, чей это источник: "opencode"
  provenance: TtftProvenance;
  mechanism: string;      // "firstToken-created" — чем измерено (уходит в title строки)
  source: string;         // "store:opencode.db/session_message" — откуда прочитано
  n: number;              // сообщений в выборке; строка без сообщений не пишется вовсе
  p50: number;            // мс
  p90: number;            // мс
};

export type TtftMeasured = {
  measuredAt: string;     // UTC ISO — мгновение пробы, не окно
  sample: { kind: "newest-assistant-messages"; limit: number; kept: number };
  runtimes: TtftMeasuredRow[];
};
```

```ts
// web/src/entities/otel/model/ttft-measured.ts — новый модуль, зеркало series-map.ts
import raw from "@ops/otel/ttft-measured.json";
export const ttftMeasured: TtftMeasured = raw as TtftMeasured;
// `as` — утверждение для компилятора, а не проверка: пустой объект, частичный JSON и
// `runtimes: null` проходят его молча, поэтому защита живёт в ttftRows, а не в типе.
export function ttftRows(artifact: TtftMeasured): TtftMeasuredRow[] {
  const rows = Array.isArray(artifact?.runtimes) ? artifact.runtimes : [];
  return rows.filter((row) => row.n > 0).sort(/* по убыванию p50, затем по runtime */);
}
```

Файла «нет вовсе» этот модуль не переживает и не должен: статический импорт — это решение TS-сборки, и отсутствующий `ops/otel/ttft-measured.json` роняет `npm run build`, а не ветку панели (R8.8). Поэтому артефакт коммитится вместе с пробой (задача 2), а панель защищается от **пустого** артефакта и от артефакта без массива: `Array.isArray` перед `filter` — единственное место, где форма проверяется в рантайме.

Путь чтения назван целиком, потому что три существующих помощника строк **не читают**: `resolve_store()` только находит путь (`harness/sources/sessions.py:56-71`), `message_times()` принимает уже декодированный `data` (`harness/sources/transcript.py:218-224`), `percentile()` считает квантиль (`harness/util/numbers.py:40-48`). Единственный существующий читатель строк — `read_transcript()` (`harness/sources/transcript.py:65-132`), и он читает **всю** таблицу `session_message` без сортировки и без лимита (`:111-115`, батчами по 20 000).

Поэтому проба делает так:

- **(а)** путь к стору — `resolve_store()`; соединение — `sqlite3.connect("file:<path>?mode=ro", uri=True)`, как в `read_transcript` (`:88-90`); строки — **один запрос**, а не второй читатель: `SELECT data FROM session_message WHERE type = 'assistant' ORDER BY rowid DESC LIMIT ?`. Имя колонки-роли (`type`) и форма `data` подтверждаются фикстурой `tests/fixtures/opencode_store.py:35` (`MESSAGE_COLUMNS = ("id", "session_id", "type", "seq", "time_created", "data")`) и `TRANSCRIPT_MESSAGE_COLUMNS` (`transcript.py:50`), а не догадкой; если живой стор покажет иное имя, побеждает стор, и это записывается в PR. `ORDER BY rowid DESC LIMIT ?` — это и есть «N новейших» из D-17, поэтому окно страницы в выборку не входит.
- **(б)** `message_times(json.loads(data))` разбирает `created` и `firstToken`; `percentile(values, 0.5)` / `percentile(values, 0.9)` считают p50 и p90.
- **(в)** новое — ровно три вещи: SELECT с лимитом и фильтром по роли, арифметика `firstToken − created` на одной записи и запись артефакта. Формула «новое — только арифметика и запись артефакта» неверна и убрана: выборка и фильтр тоже новы.

В артефакт p50 и p90 пишутся целыми миллисекундами (`round`): `percentile()` возвращает float с линейной интерполяцией, и хранить его как есть значило бы обещать точность, которой у 400 сообщений нет. В разметке число печатается как есть, без разделителя тысяч — как его печатает разрез. `sample.kept` — это число ассистентских сообщений, у которых нашлись **оба** штампа и которые вошли в перцентили; оно же печатается в подписи как `{n}` (R8.9), поэтому «выборка» и «строка» всегда говорят одно и то же число.

Строка `n = 0` не пишется (R8.1), отрицательная разница отбрасывается как дефект записи, а не как значение (измерено: 0 отрицательных из 400, но правило нужно на будущее — P1).

Клиент не строит ни одного запроса по этому файлу: артефакт — не серия, `expr` у него нет (D-18).

Порядок групп в `coverageAnswerOf` — не стилистика, а инвариант: проверка `name === null` идёт первой, иначе запись с обоими признаками попала бы и в `absent`, и в `attributable`, счёт перестал бы сходиться с R1.2 (`1 + 5 + 1 = 7`), а число запросов разошлось бы с R2.9.

Правило `cellState` для пустой метки: при `runtime === ""` клетка `data` тогда и только тогда, когда в ответе есть серия с `metric[label] == null`; её `value` — сумма таких серий. Это правило добавляется явно (сегодня `undefined === ""` ложно, и группа без метки не попала бы ни в одну клетку).

### Компонент

`OtelCoverage.vue` получает три изменения и ни одного нового пропа:

1. Блок ответа: `const answer = computed(() => coverageAnswerOf(seriesMap));` — пять строк, поля через `t('obs.coverage.field.' + field)`, метка через `answer.runtimeLabels.join(', ')` внутри `code.otel-coverage__mono` (R1.5).
2. Разрез: `const cut = computed(() => cutRows(entryOf(seriesMap, F), answers[F] ?? null, seriesMap.runtimes ?? []))`, где `F` — единственное поле с меткой (если их несколько, разрез рисуется для каждого отдельной таблицей со своим `data-coverage-cut-field`, сегодня таблица одна).
3. Матрица: `const rows = computed(() => rowsOf(seriesMap, answers));` вместо `map.runtimes`, и `buildCoverageGrid` берёт строки оттуда.

`title` собирается двумя ключами этой спеки: имя нераскладываемого поля — элемент `span.otel-coverage__field[data-field-title]` — несёт `obs.coverage.labelsTitle` (`{labels}` — `labels` этого поля через запятую, `{label}` — `answer.runtimeLabels.join(', ')`, та же строка, что у `missingLabel` в R1.5, а не её первый элемент), строка вне каталога — `obs.coverage.outsideCatalogTitle` (`{runtime}` — значение метки, R2.4). `title` на самой строке `[data-coverage-not-attrib]` не ставится: у пяти полей разные `labels`, и один атрибут не может нести пять разных строк. В состоянии, где `runtimeLabels` пуст (R1.6 и R3.2: каталог не объявляет метку ни у одного поля), `title` у имён **не печатается вовсе** — зеркально строке `missingLabel` в R1.6; подстановка пустого `{label}` дала бы «метки  нет». Семнадцатого ключа для этого случая нет и не заводится: набор R7.1 остаётся семнадцатью. Текст не собирается склейкой строк в коде: только `t(key, { … })`.

Это состояние проверяется на уровне модели, а не виджета: `OtelCoverage.vue` читает модульный `seriesMap` и новых пропов не получает (`OtelCoverage.vue:159`), поэтому синтетический каталог в виджет подать нечем — каталог подменяется только `vi.mock("@/entities/otel")`, а это подмена целого барреля ради одной строки. `coverageAnswerOf` живёт в `widgets/otel-coverage/model/answer.ts` и имеет свой владеющий тест `answer.test.ts` (R7.4), где каталог — обычный аргумент функции. Виджет проверяет только то, что выводится из модели: строка `missingLabel` печатается при непустом `answer.runtimeLabels` и отсутствует при пустом.

Запрос, опрос и жизненный цикл не меняются: `coverageQueries` → `otelQuery(expr)` без `time`, `usePolling(refresh, intervalMs ?? 30000)`, `inFlight`-защита, `watch(() => props.range.value, …, { deep: true })`, `polling.stop()` при размонтировании, чтение модульного измеренного `seriesMap`, а не пропа `catalog` (как в базе).

`OtelTtft.vue` получает одну ветвь и ни одного нового пропа:

- `measured = computed(() => ttftRows(ttftMeasured))` — строки из артефакта, уже отфильтрованные и упорядоченные моделью;
- `showMeasured = computed(() => isAbsent.value && measured.value.length > 0)` — каталог главнее артефакта (D-16), а пустой артефакт оставляет сегодняшнюю фразу (R8.8);
- `isAbsent` **не переписывается**: он по-прежнему значит «каталог не объявил серию», поэтому критерий 8 выполняется сам собой — без артефакта панель ведёт себя ровно как сегодня, и её существующий тест остаётся зелёным;
- `useRangeQuery` при `showMeasured` не запускается вовсе (сегодня он не запускается при `isAbsent`: `immediate: !isAbsent.value`, `OtelTtft.vue:242`), `refresh()` остаётся пустым — поэтому смена периода ничего не перезапрашивает (R8.9).

### Ключи

Существующие значения не меняются (R7.2): `obs.coverage.title` («Покрытие данных» / «Data coverage»), `subtitle` («Качество данных: рантайм × поле» / «Data quality: runtime × field»), `data` («данные ({count})» / «data ({count})»), `noData` («нет данных» / «no data»), `notAttributable` («не определяется по рантайму» / «not attributable by runtime»), `unavailable` («метрики недоступны» / «metrics unavailable»), `legend` («Состояние ячейки» / «Cell state»), `loading` («загрузка…» / «loading…»), `field.*` (семь пар, ru: «стоимость», «токены», «задержка инструментов», «сессии», «ретраи», «вызовы спанов», «TTFT»).

Новые ключи — семнадцать, в `widgets/otel-coverage/i18n/ru.json` и `en.json`:

| Ключ | ru | en |
|---|---|---|
| `obs.coverage.answerCounts` | `полей в каталоге: {fields} · по рантайму раскладывается: {attributable} · не определяется по рантайму: {notAttributable} · не объявлено в OTel: {absent}` | `fields in the catalogue: {fields} · attributable by runtime: {attributable} · not attributable by runtime: {notAttributable} · no series in OTel: {absent}` |
| `obs.coverage.answerAttributable` | `по рантайму раскладывается: {fields}` | `attributable by runtime: {fields}` |
| `obs.coverage.answerNotAttributable` | `не определяется по рантайму: {fields}` | `not attributable by runtime: {fields}` |
| `obs.coverage.answerAbsent` | `в OTel не объявлено ни одной серии: {fields}` | `no series in OTel: {fields}` |
| `obs.coverage.absentTitle` | `продьюсер OTel не несёт эти поля; отсутствие серии в OTel не значит, что измерения нет вовсе` | `the OTel producer does not carry these fields; no series in OTel does not mean no measurement exists` |
| `obs.coverage.missingLabel` | `у этих полей нет метки {label}` | `these fields carry no {label} label` |
| `obs.coverage.labelsTitle` | `несёт метки: {labels}; метки {label} нет` | `carries labels: {labels}; no {label} label` |
| `obs.coverage.none` | `нет ни одного` | `none` |
| `obs.coverage.unlabeled` | `без метки` | `unlabeled` |
| `obs.coverage.outsideCatalog` | `вне каталога` | `outside the catalog` |
| `obs.coverage.outsideCatalogTitle` | `{runtime} пришёл из данных; в каталоге этого рантайма нет` | `{runtime} comes from the data; the catalogue does not declare it` |
| `obs.coverage.cutRuntime` | `рантайм` | `runtime` |
| `obs.coverage.cutCalls` | `вызовов` | `calls` |
| `obs.coverage.cutEmpty` | `стек не отдал ни одной серии по {label}` | `the stack returned no series for {label}` |
| `obs.coverage.matrixSummary` | `все клетки: рантайм × поле` | `all cells: runtime × field` |
| `obs.coverage.caption` | `{at} · окно к разрезу не применяется` | `{at} · the window does not apply to the cut` |
| `obs.coverage.dataNoCount` | `данные` | `data` |

Паритет ru/en проверяет `web/tests/i18n-parity.test.ts`, наличие каждого ключа в `en` — `web/tests/i18n-keys.test.ts`.

Ключи панели TTFT — шесть, в `widgets/otel-ttft/i18n/ru.json` и `en.json`; существующие `obs.ttft.title`, `obs.ttft.absent`, `obs.ttft.noData`, `obs.ttft.unavailable`, `obs.ttft.loading` (`ru.json:2-6`) не меняются: критерий 8 печатает `absent`, а состояния загрузки и отказа — свои четыре ключа.

| Ключ | ru | en |
|---|---|---|
| `obs.ttft.row` | `{runtime} · {kind} · p50 {p50} мс · p90 {p90} мс · {n} сообщений` | `{runtime} · {kind} · p50 {p50} ms · p90 {p90} ms · {n} messages` |
| `obs.ttft.kind.measured` | `измерено` | `measured` |
| `obs.ttft.kind.estimated` | `оценка` | `estimated` |
| `obs.ttft.mechanism` | `механизм: {mechanism}; наблюдение клиента, а не отчёт провайдера` | `mechanism: {mechanism}; observed by the client, not reported by the provider` |
| `obs.ttft.caption` | `{at} · выборка: {n} новейших сообщений · окно страницы не применяется` | `{at} · sample: the newest {n} messages · the page window does not apply` |
| `obs.ttft.notMeasured` | `не измеряется в этой сборке: {runtimes}` | `not measured in this build: {runtimes}` |

Слово сорта живёт только в строке (критерий 5) и только в двух вариантах: `none` строкой не печатается никогда — рантайм без источника строки не получает (R8.1, R8.10). Подстановка `{at}` в `obs.ttft.caption` — из `localDateTime` (дата и время, `format.ts:258`), а не из `localClock`: см. D-17. Ключ по форме не меняется, меняется форматтер, поэтому паритет ru/en остаётся шестью ключами.

## Glossary

Термины этой спеки, чтобы одно понятие не называлось двумя словами (QB-09):

| Термин | Что это | Где живёт |
|---|---|---|
| **блок ответа** | пятистрочная сводка, посчитанная из каталога: счёт, раскладываемые, имя отсутствующей метки (условная строка), нераскладываемые, неписуемые | `[data-coverage-answer]`, R1 |
| **строка ответа** | одна из пяти строк блока ответа, в порядке каркаса | `[data-coverage-counts]`, `[data-coverage-attributable]`, `[data-coverage-missing]`, `[data-coverage-not-attrib]`, `[data-coverage-absent]` |
| **фраза** | **одно** предложение пустого состояния или отказа — `obs.coverage.loading`, `obs.coverage.unavailable`, `obs.coverage.cutEmpty`; словом «фраза» блок ответа не называется никогда | `EmptyState`, R2.7, R6.1, R6.2 |
| **разрез** | таблица «значение метки → вызовов» по единственному раскладываемому полю | `[data-coverage-cut]`, R2 |
| **матрица** | сетка «рантайм × поле» внутри `<details>`: столбцов шесть (R5.7), строк — объединение R5.4, поэтому число клеток выводится из каталога и ответа, а не фиксируется | `[data-coverage-matrix]`, R5 |
| **поле** | запись каталога (`cost`, `tokens`, `toolDuration`, `sessionCount`, `retryCount`, `spanCalls`, `ttft`); рисуется столбцом матрицы и строкой блока ответа | `ops/otel/series-map.json` |
| **группа** | набор серий ответа с одним значением метки рантайма | R2 |
| **без метки** | группа, у которой значение метки пустое (`runtime === ""`); состояние, а не потеря | R2.3, R4.5 |
| **вне каталога** | значение метки есть в ответе, но отсутствует в `seriesMap.runtimes` | R2.4 |
| **не определяется по рантайму** | свойство **поля** (у него нет `runtimeLabel`) и состояние его клетки; слова заморожены (R7.2) | R3.1, R4.2 |
| **не пишется вовсе** | свойство **поля** без имени (`name === null`): запрос по нему не строится, раскладывать нечего | R1.2, R3.3 |
| **нет данных** | состояние клетки: ответ пришёл, точек группы нет (`no-data`) | R4.2 |
| **сорт источника** | одно слово рядом с числом TTFT, отвечающее «какое это число» (`measured` / `estimated`); «как получено» отвечает отдельное поле `mechanism` | D-14, R8.5 |
| **измерено** | сорт `measured`: прочитано из собственной записи рантайма; у opencode — `firstToken − created` | R8.5 |
| **оценка** | сорт `estimated`: прокси по штампам **разных** записей (kiro, claude) | R8.5, `docs/otel-stack.md:1118` |
| **выборка** | N новейших ассистентских сообщений на мгновение пробы; не окно и не период | D-17, R8.9 |
| **мгновение пробы** | `measuredAt` в артефакте: когда проба читала стор | R8.9 |
| **мгновение ответа** | `receivedAt` — когда клиент получил последний успешный ответ на разрез (`Date.now()` в обработчике); это и печатает `obs.coverage.caption`, а не `value[0]` и не `range.end` | R6.4 |
| **механизм** | `firstToken − created`: чем именно измерено, уходит в `title` строки, а не в её видимый текст | R8.5 |

## Error Handling

| Ситуация | Что видно | Реализует |
|---|---|---|
| первый ответ не пришёл | блок ответа целиком + `obs.coverage.loading` вместо разреза и матрицы | R6.1 |
| стек ответил `5xx` или сеть мертва | блок ответа остаётся; один `EmptyState` `obs.coverage.unavailable`, `data-coverage-state="unavailable"`, таблицы нет | R6.2 |
| отказ одного поля (`status: "error"` при живом стеке) | столбец пунктирный (`unavailable`), остальные столбцы целы; отказало единственное раскладываемое поле — `[data-coverage-cut]` на месте с фразой `obs.coverage.unavailable` | R6.3 |
| ответ успешен, групп нет | одна фраза `obs.coverage.cutEmpty` с именем метки | R2.7 |
| группа со значением `0` | строка разреза с `0`; клетка матрицы — `data` без числа | R2.6, R4.4 |
| группа без значения метки | последняя строка «без метки» и строка матрицы `data-runtime=""` | R2.3, R4.5 |
| значение метки вне каталога | строка с пометкой `obs.coverage.outsideCatalog` и `title` | R2.4 |
| ни одного поля с `runtimeLabel` | строка ответа печатает `obs.coverage.none`, строка `missingLabel` не печатается, запросов нет | R1.4, R1.6 |
| каталог без полей | четыре нуля в строке счёта, пустой разрез — `cutEmpty`, матрица из одних заголовков | R1.2 |
| период страницы изменён | один перезапрос разреза, арифметики окна нет | R6.5 |
| артефакта TTFT нет, он пуст или без строк | сегодняшняя фраза `obs.ttft.absent`, ни прочерка, ни нуля | R8.8 |
| в артефакте два рантайма с разными сортами | две строки, каждое число со своим сортом, итога нет | R8.6 |
| каталог объявил серию `ttft` | сегодняшний график Prometheus, строки артефакта скрыты | R8.7 |
| период страницы изменён на панели TTFT | ничего не перезапрашивается, числа и подпись те же | R8.9 |
| в артефакте рантайм без сообщений | строки нет; рантайм назван в `notMeasured` вместе с остальными | R8.1, R8.10 |

## Testing Strategy

Режим `mvp`: один владеющий тест на поведение, границы перечислены поштучно. Запросов к живому Prometheus тесты не делают — `otelQuery` подменяется, как в базе.

| Проверка | Точка | Реализует |
|---|---|---|
| запрос — `sum by`, а не `count by` | `queries.test.ts` `describe("coverageQueries")`: точная строка `sum by (harness_runtime) (fixture_spans_total)`; `null` без метки сохраняется | R2.1 |
| блок ответа считает 7/1/5/1 из измеренного каталога | `OtelCoverage.test.ts`: `[data-coverage-counts]` содержит четыре числа, их сумма по трём группам равна числу полей | R1.2 |
| блок ответа называет поля именами из каталога | `OtelCoverage.test.ts`: строка `[data-coverage-not-attrib]` содержит пять `obs.coverage.field.*` и ни одного литерала имени | R1.3 |
| нет раскладываемых полей — «нет ни одного» | модель: `answer.test.ts` — каталог без `runtimeLabel` даёт `attributable: []` и `runtimeLabels: []`, порядок проверок не пускает запись с `name: null` в `attributable`; виджет: строка `missingLabel` печатается при непустом `runtimeLabels` и отсутствует при пустом (синтетический каталог в виджет не подаётся — он читает модульный `seriesMap`, `OtelCoverage.vue:159`) | R1.4, R1.6 |
| разрез: три группы + «без метки» последней | `OtelCoverage.test.ts`: фикстура с `opencode`/`hermes`/`kiro`/без метки — четыре строки, последняя `[data-cut-unlabeled]` | R2.2, R2.3 |
| разрез: значение — сумма, а не число серий | `coverage.test.ts` `describe("cutRows")`: две серии одной группы `1` и `2` дают значение `3` | R2.1 |
| разрез: вне каталога помечено | `cutRows` + виджет: значение `kiro` при `declared` без `kiro` → `outsideCatalog: true`, `[data-cut-outside]` | R2.4 |
| разрез: порядок и ноль | `cutRows`: `41535 · 781 · 2 · ""`; группа `0` печатается `0` | R2.5, R2.6 |
| разрез: пустой ответ — одна фраза | `OtelCoverage.test.ts`: `data.result` пуст → `obs.coverage.cutEmpty`, `table` нет | R2.7 |
| матрица: строки — объединение | `OtelCoverage.test.ts`: каталог с четырьмя объявленными без данных + ответ с `kiro` + без метки → строки `opencode`, `hermes`, `kiro`, четыре объявленных, «без метки» | R5.4 |
| матрица свёрнута по умолчанию | `OtelCoverage.test.ts`: `details` без атрибута `open`, `summary` печатает `obs.coverage.matrixSummary` | R5.1, R5.2 |
| клетка `data` печатает значение, `0` не печатается | `coverage.test.ts` + `OtelCoverage.test.ts`: `value: 3` → текст `3`; `value: 0` → видимого текста нет, а `cellText` даёт `obs.coverage.dataNoCount` («данные», без нуля в `title` и в доступном имени) | R4.4 |
| `title` нераскладываемого поля называет метки | `OtelCoverage.test.ts`: пара «имя поля → точная строка title» — `span[data-field-title]` поля `sessionCount` несёт `title` == `obs.coverage.labelsTitle` с `{labels}` = `currency, is_subagent, project_id, session_id` и `{label}` = `harness_runtime`; у `p[data-coverage-not-attrib]` атрибута `title` нет | R3.2 |
| `agent` не делает поле раскладываемым | `answer.test.ts`: каталог, где единственная метка — `agent`, даёт `attributable: []`; `cutRows` не принимает `agent` и не строит по нему строк | R3.4, R3.5 |
| колонки разреза подписаны «рантайм» / «вызовов» | `OtelCoverage.test.ts`: текст заголовков равен `obs.coverage.cutRuntime` и `obs.coverage.cutCalls`; `rg "серий" web/src/widgets/otel-coverage` — 0 совпадений (проверка текста, как в `tasks.md`) | R2.8 |
| опрос и размонтирование держатся базой | не меняются: `usePolling(refresh, 30000)`, пауза на скрытой вкладке и `polling.stop()` в `onBeforeUnmount` — существующий `OtelCoverage.test.ts` проходит без правок, новых утверждений задача не добавляет | R6.6 |
| `title` строки вне каталога | `OtelCoverage.test.ts`: `title` строки `[data-cut-outside]` содержит `obs.coverage.outsideCatalogTitle` с значением `kiro` | R2.4 |
| отказ единственного поля — фраза, а не `cutEmpty` | `OtelCoverage.test.ts`: ответ `status: "error"` → `[data-coverage-cut]` на месте с `obs.coverage.unavailable`, `obs.coverage.cutEmpty` не встречается | R6.3 |
| группа без метки — клетка `data` | `coverage.test.ts`: `cellState(entry, "", answer)` при серии без метки → `data`, `value` — сумма | R4.5 |
| слова состояния один раз в легенде | `OtelCoverage.test.ts`: внутри клетки видимого текста состояния нет, легенда печатает четыре слова | R4.3 |
| отказ: блок ответа остаётся, таблиц нет | `OtelCoverage.test.ts`: 502 → `[data-coverage-answer]` есть, `[data-coverage-cut]` нет, `.empty-state` один | R6.2 |
| подпись называет мгновение получения ответа | `OtelCoverage.test.ts` с закреплёнными часами — `process.env.TZ = "Europe/Moscow"` (как `OtelSessions.test.ts:54`) + `vi.setSystemTime(new Date("2026-11-29T12:55:00Z"))`: после ответа `obs.coverage.caption` содержит `15:55` и не содержит слова «окно»; тот же ответ без групп даёт `cutEmpty` и ту же подпись; при `loading` и при отказе подписи нет | R6.4 |
| комментарии, описывавшие число серий, переписаны | `rg "серий" web/src/entities/otel/model/coverage.ts web/src/widgets/otel-coverage/model/grid.ts` — 0 совпадений (`grid.ts:65,75`, `coverage.ts:20-28`) | R2.1 |
| повтор не возвращает в `loading` | `OtelCoverage.test.ts`: после успешного ответа второй запрос в полёте → строки разреза на месте, `.empty-state--loading` нет | R6.7 |
| страница: четыре мгновенных запроса | `ObservabilityPage.test.ts`: фикстура отвечает на маркер `sum by (harness_runtime)`, `otelQuery` вызван 4 раза | R7.5 |
| паритет ключей | `web/tests/i18n-keys.test.ts`, `web/tests/i18n-parity.test.ts` | R7.1, R7.3 |
| столбцов шесть, `ttft` вне сетки | `OtelCoverage.test.ts`: в `thead` шесть `th.otel-coverage__colhead`, среди них нет `obs.coverage.field.ttft` | R5.7 |
| строка `absent` говорит о OTel, `note` не печатается | `OtelCoverage.test.ts`: текст `[data-coverage-absent]` содержит «в OTel», подстроки «TTFT отсутствует» нет нигде на панели | R3.3 |
| проба: форма артефакта и только чтение | `tests/test_ttft_probe.py`: `--write` даёт файл с `measuredAt`/`sample`/`runtimes`; прогон без `--write` не пишет ничего; `ops/otel/series-map.json` не изменён (сравнение содержимого до/после) | R8.1, R8.2 |
| проба: строка без сообщений не пишется | `tests/test_ttft_probe.py` на фикстуре без `firstToken`: `runtimes` пуст, а не `p50: 0` | R8.1 |
| адаптер: `ttft` = `direct` | `tests/test_adapter_opencode.py:150-155` | R8.3 |
| TTFT: строка из артефакта, без чисел литералами | `OtelTtft.test.ts`: `[data-ttft-row]` печатает p50/p90/n из фикстуры | R8.4 |
| TTFT: сорт в строке, механизм в `title` | `OtelTtft.test.ts`: видимый текст `[data-ttft-row]` содержит «измерено» ровно один раз; `title` содержит `firstToken-created` и «наблюдение клиента» | R8.5 |
| TTFT: два сорта — две строки, итога нет | `OtelTtft.test.ts` на фикстуре из `measured` и `estimated`: два `[data-ttft-row]`, ни одного числа вне строк | R8.6 |
| TTFT: каталог главнее артефакта | `OtelTtft.test.ts`: каталог с `name` → `[data-ttft-measured]` нет, график есть | R8.7 |
| TTFT: пустой артефакт — сегодняшняя фраза | `OtelTtft.test.ts`, фикстура артефакта подаётся подменой модуля `vi.mock("@/entities/otel/model/ttft-measured")` (приём `ObservabilityPage.test.ts:45-50`), а не пропом: `{ runtimes: [] }` и `{ runtimes: null }` → `obs.ttft.absent`, `[data-ttft-measured]` отсутствует | R8.8 |
| TTFT: подпись — мгновение и выборка, период не перезапрашивает | `OtelTtft.test.ts` с `process.env.TZ = "Europe/Moscow"` и фикстурой артефакта `measuredAt: "2026-11-29T12:55:00Z"`: подпись содержит `29.11 15:55` (дату и время: `localDateTime`, а не `15:55` из `localClock`) и «выборка: 400 новейших сообщений», `otelQueryRange` вызван 0 раз | R8.9 |
| TTFT: остальные названы одной фразой | `OtelTtft.test.ts`: `[data-ttft-not-measured]` содержит пять имён и ни одного числа | R8.10 |
| ключи панели TTFT | `web/tests/i18n-keys.test.ts`, `web/tests/i18n-parity.test.ts` | R8.11 |

Не тестируется (для режима `mvp` это допустимо и названо явно, чтобы исполнитель не заводил тестов на эти пункты): пиксельная высота панели, ширина колонок разреза, открытое состояние `details` после взаимодействия (проверяется глазами), поведение при 20+ значениях метки; **R5.5** (прокрутка и `position: sticky` при 390 px), **R5.6** (место секции на странице) и **R6.5**/**R6.6** (один перезапрос по смене периода, 30-секундный опрос, пауза на скрытой вкладке) владеющего теста не имеют — первые два держит глазами человек, последние два остаются за базовыми `usePolling`-тестами. **R6.7** («повтор не возвращает в `loading`») — заморозка: поведение уже в базе, задача его не переписывает и нового кода не добавляет, только не ломает существующим тестом.

## Риски и что их держит

1. **Порядок величин в разрезе читается как «hermes — самый нагруженный».** `fact`: 41 535 вызовов у `hermes` против 781 у `opencode` — так отвечает стек, и подпись называет мгновение, а не окно. Если владелец захочет окно, это отдельная единица (R6.5 Non-Goal).
2. **`sum by` по счётчику складывает разные наборы меток.** `inference`: `traces_span_metrics_calls_total` несёт `status_code`, `span_kind`, `service_name`, `gen_ai_operation_name`; сумма по рантайму — это все вызовы этого рантайма, что и обещает подпись «вызовов». Двойного счёта нет: каждая серия принадлежит одной комбинации меток.
3. **Словарь каталога и данные расходятся (`kiro` против `kiro-cli`/`kiro-ide`).** Панель показывает расхождение, но не чинит; починка — правка `ops/otel/series-map.json` через `scripts/otel-series-probe.py` (Non-Goal 1).
4. **Пересечение с `redesign-observability` задача 7** на файле `ObservabilityPage.test.ts`. Две спеки не идут одной волной; при параллельном запуске первым закрывается эта.
5. **`CoverageCell.series` → `CoverageCell.value`** — переименование поля типа, который экспортируется из `entities/otel`. Внутри клиента это один потребитель (виджет) и два теста; спека называет переименование дословно, чтобы исполнитель не придумывал своё.
6. **Артефакт TTFT устаревает.** `fact`: он снят на мгновение пробы, и страница его не обновляет (D-17). Держит подпись с мгновением и размером выборки (R8.9) плюс слово «выборка», а не «за последние N часов»: читатель видит, что это срез, а не поток. Живой TTFT — открытый вопрос в `requirements.md`, а не тихое расширение этой спеки.
7. **Измерение снято на конкретной машине и конкретном сторе.** `assumption`: артефакт описывает стор `C:\Users\alex4\.local\share\opencode\opencode.db` на 29.11.2026. После переноса стенда он стареет или отсутствует, и панель возвращается к `obs.ttft.absent` — это состояние, а не ошибка (R8.8).
8. **Слова `direct` (адаптер) и `measured` (артефакт) связаны вручную** (D-14): общего теста у двух словарей нет, дрейф увидит документация, а не сборка. Держит: R8.3 требует называть механизм рядом со значением, D-14 фиксирует связь, а задача 5 правит `docs/telemetry-plane.md` в той же волне, что меняет адаптер.
9. **p50/p90 по 400 сообщениям — статистика выборки, а не всей истории.** Это не дефект и не «приближение»: `sample.limit`/`kept` лежат в артефакте, `n` — в строке, поэтому читатель видит, по чему считано. Держит R8.1: выборка описана данными, а не прозой в подписи.
