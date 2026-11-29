# Implementation Plan: redesign-foundation

Mode: строгая последовательность · Tests: mvp у каждой задачи · Tier T3

## Task Dependency Graph

{"waves": [
  {"id": 0, "tasks": ["1", "2"], "dependsOn": []},
  {"id": 1, "tasks": ["3"], "dependsOn": [0]},
  {"id": 2, "tasks": ["4", "5", "6"], "dependsOn": [1]},
  {"id": 3, "tasks": ["7", "8", "9"], "dependsOn": [2]},
  {"id": 4, "tasks": ["10", "11"], "dependsOn": [3]},
  {"id": 5, "tasks": ["12"], "dependsOn": [4]}
 ],
 "after": {"2": ["1"], "4": ["3"], "5": ["4"], "6": ["5"], "8": ["7"], "9": ["8"], "11": ["10"]}
}

План поставляет то, на что опираются шесть страничных спек: токены, каркас, роутер, индикатор свежести, шкалу серьёзности, правило пустой секции. Экранов он не рисует.

Решения, численные значения и палитра с контрастами — в `design.md`. Границы и формулировки — в `requirements.md` (R1–R3, R11.6, R16, R17).

**Волна 0 — контракт и токены.** Задача 1 меняет контракт роутера (три поля `PageRoute`, `NAV_GROUPS`, `Tab.group`) и трогает только `router.ts` и его тест. Задача 2 добавляет недостающие токены в `tokens.css`, не меняя ни одного значения, кроме `--dim`. Обе независимы: файлы не пересекаются.

**Волна 1 — оболочка.** Задача 3 переписывает `App.vue` на новый каркас: это единственное место, где встречаются навигация, шапка и полоса состояния, поэтому она одна.

**Волна 2 — три независимые части оболочки.** Задача 4 — навигация (rail и полоса), задача 5 — шапка с индикатором свежести, задача 6 — полоса `warn`/`error`. Идут параллельно: разные компоненты, разные тесты.

**Волна 3 — шкала, пустота, палитра.** Задача 7 — шесть значений `data-status` в общем слое стилей и ключи `status.*`; задача 8 — компонент `EmptyState` и `BlockError` с сигнальной функцией; задача 9 — тест контраста палитры. Параллельны между собой.

**Волна 4 — страницы объявляют себя.** Задача 10 — `group`, `nav`, `redirect` в десяти `pages/*/index.ts`; задача 11 — обновление овнер-тестов `App.vue` под новый каркас.

**Волна 5 — приёмка.** Задача 12 — сплошной прогон и проверка, что ни одно правило не осталось необъявленным.

Правила для исполнителей: один овнер-тест на поведение; `h1` шапки не возвращается; `[data-boot-stale]` живёт только на индикаторе и означает boot-производное значение, а не состояние; слова «кэш» в интерфейсе нет; `orca-orch`, самопроверка и самогейт запрещены; красный тест проверяется в worktree и на базе.

## Tasks

- [x] 1. Контракт роутера: `group`, `nav`, `redirect`, `NAV_GROUPS`, `Tab.group`
  - Файлы: `web/src/app/router.ts`; `web/src/app/app.test.ts:214-217`.
  - Что сделать: добавить в `PageRoute` три необязательных поля — `group?: "overview" | "work" | "harness" | "telemetry"`, `nav?: boolean` (по умолчанию `true`), `redirect?: string`. Добавить экспортируемую константу `NAV_GROUPS` — четыре элемента в порядке «Обзор / Работа / Харнесс / Телеметрия» с `labelKey: "nav.group.*"`. `Tab` получает `group?`. `collectTabs` пропускает страницы с `nav === false` и с `redirect`. `collectRoutes` для страницы с `redirect` выпускает `{ path, name, redirect }` без проверки компонента и игнорирует `component`, если он есть.
  - Контракт: страница без `group` остаётся допустимой (её вкладка рисуется отдельным пунктом после групп); `fallbackPath` и catch-all не меняются; `legacy-hash.ts` не трогается.
  - Владеющие тесты: `app.test.ts:214-217` — существующие три синтетических модуля (без новых полей) остаются валидными; добавляются случаи: `nav: false` не даёт вкладки, `redirect` не даёт вкладки и даёт запись-редирект, `group` доезжает до `Tab`.
  - Приёмка: `npx vitest run src/app/app.test.ts` зелёный; `rg "NAV_GROUPS" web/src/app/router.ts` находит ровно одно объявление; ни один `pages/*/index.ts` ещё не изменён (`git diff --stat` показывает только `router.ts` и `app.test.ts`).
  - _Type: ui_
  - _Requirements: 1.2, 1.6, 11.6_
  - _Tests: mvp_

- [x] 2. Токены: палитра, типографика, отступы, радиусы, elevation
  - Файлы: `web/src/app/styles/tokens.css`.
  - Что сделать: добавить поверхности `--bg-rail`, `--panel-2`, `--raised`; смысловые `--ink`, `--muted`, `--gray`; сохранить алиасы `--text`, `--red`, `--yellow`, `--green`, `--blue`, `--amber`, `--overhead`, `--radius`, `--radius-sm`, `--ease-out`, `--ease-in-out`, `--dur-fast`, `--dur-enter`. Сменить значение `--dim` с `#7D8FA3` на `#7F91A5`. Удалить `--lift`. Добавить шкалу отступов (`--space-*`), радиус `--radius-pill: 999px`, типы (`--type-display`, `--type-figure-lg`, `--type-figure`, `--type-title`, `--type-panel`, `--type-body`, `--type-small`, `--type-micro`) и два уровня elevation (`--elevation-0` — граница без тени, `--elevation-1: 0 16px 40px rgba(0,0,0,.45)`).
  - Контракт: значения — из таблиц `design.md` («Токены», «Типографика», «Повышение») дословно; `color-scheme: dark` остаётся; ни один существующий токен, кроме `--dim`, не меняет значения.
  - Не трогать: `base.css`, `tables.css`, `app.css` — их правят задачи 3, 7, 9.
  - Владеющие тесты: `web/src/app/tokens.test.ts` (новый) — читает `tokens.css` и сверяет 12 пар контраста из таблицы палитры с допуском ±0.05; падает, если пара ниже 4.5 : 1. Одна проверка на существование каждого нового токена.
  - Приёмка: `npx vitest run src/app/tokens.test.ts` зелёный; `rg "\\-\\-lift" web/src` даёт 0 совпадений, кроме истории в комментарии.
  - _Type: ui_
  - _Requirements: 16.1, 16.2_
  - _Tests: mvp_

- [x] 3. Каркас `App.vue`: сетка, шапка, навигация, полоса
  - Файлы: `web/src/app/App.vue`, `web/src/app/styles/base.css`.
  - Что сделать: заменить сегодняшнюю разметку (`header.topbar` + `nav.tabs` + `main`) на `AppShell` с четырьмя слотами: `nav`, `header`, `status`, `default`. Завести области `aside.nav-rail` (224 / 56 / 0 px по ширинам из `design.md`), `header.top-bar` (sticky, 64 px), `main.content` (`max-width: 1240px`, `padding: 24px 24px 64px`), `nav.nav-strip` (< 1080 px). `h1` «Дашборд харнесса» убрать из разметки и перенести в `document.title` и `aria-label` шапки; на его месте — слот `title` под `h2[data-view-title]`.
  - Контракт: разрывы 1280 / 1080 / 640 px; `padding` контента — по таблице «Разрыв контента по ширине»; `z-index` шапки 20; навигация подставляется через слот, а не рисуется в `App.vue`.
  - Не трогать: `router.ts`, `main.ts`, `boot.ts`, `features/live`.
  - Владеющие тесты: `web/src/app/app.test.ts:262` и `web/src/app/main.test.ts:89` — ожидание `h1` = «Harness dashboard» заменяется на `document.title` и `aria-label`; новый кейс: на странице нет `h1`, есть `h2[data-view-title]`.
  - Приёмка: `npx vitest run src/app/app.test.ts src/app/main.test.ts` зелёный; `rg "<h1" web/src/app/App.vue` — 0 совпадений.
  - _Type: ui_
  - _Requirements: 1.3_
  - _Tests: mvp_

- [x] 4. Навигация: `NavRail`, `NavGroup`, `NavItem`, `NavStrip`
  - Файлы: `web/src/shared/ui/nav/` (новый слайс: `NavRail.vue`, `NavGroup.vue`, `NavItem.vue`, `NavStrip.vue`, `index.ts`); `web/src/app/styles/nav.css` (новый, подключается из `base.css`).
  - Что сделать: `NavRail` — `aside.nav-rail` с четырьмя `NavGroup` в порядке `NAV_GROUPS`. `NavGroup` — `section.nav-group`, слоты `label` и `default`. `NavItem` — `a.nav-item`, props `path`, `labelKey`, `active`; слот `icon`; при ширине 1080–1279 px подпись скрыта, `title` её повторяет. `NavStrip` — `nav.nav-strip` для < 1080 px, тот же состав, горизонтальная прокрутка, разделители `span.nav-strip__sep`.
  - Контракт: размеры из таблицы `design.md` («Навигация») — высота пункта 32 px, `padding: 0 12px`, радиус 8 px, активный пункт `--raised` + полоска 2 px `--accent`. Поведение не зависит от `PageRoute`: компонент получает уже отфильтрованный список из `collectTabs`.
  - Владеющие тесты: `web/src/shared/ui/nav/nav.test.ts` (новый) — ровно 4 группы, порядок групп, порядок пунктов внутри группы, активный пункт помечен `aria-selected`, `nav: false` и `redirect` в списке отсутствуют (проверяется на подставном списке, не на роутере).
  - Приёмка: `npx vitest run src/shared/ui/nav` зелёный; `App.vue` подключает `NavRail` в слот, `NavStrip` — при узкой ширине.
  - _Type: ui_
  - _Requirements: 1.1, 1.2, 1.6, 1.8_
  - _Tests: mvp_

- [x] 5. `TopBar` и индикатор свежести с правилом 0,5 с
  - Файлы: `web/src/shared/ui/top-bar/` (новый слайс: `TopBar.vue`, `FreshnessBadge.vue`, `useFreshness.ts`, `index.ts`).
  - Что сделать: `TopBar` — `header.top-bar`, слоты `title`, `state`, `actions`. `FreshnessBadge` — `div.freshness[data-freshness]` с точкой 8 px, текстом 12 px и моментом 11 px mono; хук `[data-boot-stale]` ставится, пока значение boot-производное, в любом из трёх состояний. `useFreshness` — состояние транспорта по таблице `design.md` («Свежесть данных»): таймер 500 мс ставится один раз при монтировании и очищается в `onBeforeUnmount`, тик раз в секунду замечает закрытие сокета; момент данных — по цепочке «`boot.builtAt` → максимум `at` блоков → ничего» с проверкой `Date.parse(builtAt)`, печатается локальной парой `localClock`/`localDateTime`.
  - Контракт: три состояния `connecting` / `live` / `offline`; открытый сокет — `live` при любом `bootStale`; при `boot === null` в окне 500 мс — `connecting`, момента нет; закрытый дольше 500 мс — `offline` с фразой «снимок от»; время — в зоне браузера, `shortTime`/`shortDateTime` остаются замороженными и в подписях не используются.
  - Владеющие тесты: `web/src/entities/app-state/model/freshness.test.ts` — три состояния транспорта на фейковых часах и цепочка момента: открытый сокет → `live`; закрытый в окне → `connecting`; закрытый дольше 500 мс → `offline`; `boot === null` → `connecting` без момента; `builtAt: "not-a-date"` → момент по блокам, строка не печатается; `app.test.ts:342-365` сохраняется с учётом окна (`FakeSocket` открывается в пределах 500 мс).
  - Приёмка: `npx vitest run src/shared/ui/top-bar src/app/app.test.ts` зелёный.
  - _Type: ui_
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_
  - _Tests: mvp_

- [x] 6. `StatusBanner` и полоса `warn`/`error`
  - Файлы: `web/src/shared/ui/status/` (новый слайс: `StatusBanner.vue`, `StatusStrip.vue`, `index.ts`).
  - Что сделать: `StatusBanner` — `div.status-banner[data-level]`, классы `.banner-warn` для `warn` и `.banner-error` для `error` сохраняются; слоты `default` и `action`. `StatusStrip` — `div.status-strip`, рендерит от нуля до трёх баннеров; при отсутствии сообщений элемента нет.
  - Контракт: `App.vue` подаёт в полосу только `warn` и `error`; `summary.build.status !== 'ok'` → `error` с текстами `build.missing` / `build.stale` без изменений; предупреждения источников → `warn`, до 4 строк + `app.more`.
  - Владеющие тесты: `web/src/app/app.test.ts:390-420` — не ломается (класс `.banner-warn` сохраняется), `:422-450` — тексты сборки через `wrapper.text()` не меняются.
  - Приёмка: `npx vitest run src/app/app.test.ts` зелёный; `rg "banner-warn" web/src` находит класс в компоненте баннера и в тесте.
  - _Type: ui_
  - _Requirements: 2.1, 2.2, 2.3_
  - _Tests: mvp_

- [x] 7. Шесть значений `data-status`: стили и тексты
  - Файлы: `web/src/app/styles/status.css` (новый, подключается из `base.css`); `web/src/shared/i18n/legacy.ru.json`, `legacy.en.json`; `web/src/shared/ui/status/Chip.vue` (слайс из задачи 6).
  - Что сделать: перенести правила шести `[data-status="…"]` из scoped-стилей `OverviewPage.vue` в общий слой; завести токены текстов чипов (`--chip-red-ink` и т.д.) и `Chip` с `data-tone` (`red`, `yellow`, `green`, `gray`). В каталогах: `status.yellow` ru «на грани» → «близко к лимиту», en «watch» → «near limit»; добавить `status.sparse` (ru «мало данных», en «few samples»).
  - Контракт: таблица `design.md` («Серьёзность») дословно — фоны, границы, тексты; левая цветная граница карточки не рисуется ни одним правилом этого файла.
  - Владеющие тесты: `web/src/shared/ui/status/status.test.ts` (новый) — шесть значений дают шесть разных `data-tone`, четыре тона (не шесть) и три серых различаются подписью; `web/tests/i18n-parity.test.ts` и `i18n-keys.test.ts` — ключи в обоих каталогах.
  - Приёмка: `npx vitest run src/shared/ui/status tests/i18n-parity.test.ts tests/i18n-keys.test.ts` зелёный; `rg "на грани|watch" web/src/shared/i18n` находит только `watch_from` и комментарии.
  - _Type: ui_
  - _Requirements: 16.1, 16.4_
  - _Tests: mvp_

- [x] 8. `EmptyState`, `BlockError`, сигнальная функция блока
  - Файлы: `web/src/shared/ui/empty/` (новый слайс: `EmptyState.vue`, `BlockError.vue`, `blockState.ts`, `index.ts`).
  - Что сделать: `EmptyState` — `div.empty-state.empty-state--{empty|unavailable|loading}[data-empty-for]`, слоты `title`, `body`, `action`; `min-height: 96px`, `padding: 32px 16px`. `BlockError` — `p.block-error[data-block-error="<code>"]`. `blockState(has, blockError)` — три состояния: `loading` (`has === false`, ошибки нет), `failed` (`has === false`, ошибка есть), `loaded` (`has === true`).
  - Контракт: алгоритм из четырёх шагов `design.md` («Пустая секция и ошибка блока»); «0 из N» — настоящий счётчик, `DASH` — когда блок не пришёл; `data-empty-for` — id блока или имя секции.
  - Владеющие тесты: `web/src/shared/ui/empty/block-state.test.ts` (новый) — три состояния на подставном хранилище, монтирование `BlockError` с кодом, `EmptyState` в трёх `kind` с разными классами.
  - Приёмка: `npx vitest run src/shared/ui/empty` зелёный; `EmptyState` не содержит собственных текстов (все через слоты).
  - _Type: ui_
  - _Requirements: 17.1, 17.3, 17.4, 17.6_
  - _Tests: mvp_

- [x] 9. Миграция страниц на общий слой стилей
  - Файлы: `web/src/pages/*/[A-Z]*Page.vue` — только блоки `<style scoped>`, где продублированы правила панели, карточки, чипа или пустого состояния; `web/src/app/styles/base.css`, `tables.css`.
  - Что сделать: убрать из scoped-стилей страниц правила, которые теперь общие: `.panel`, `.kpi`, `.chip-*`, `.empty-state`, границы и радиусы. Убрать у `.panel` и карточек `box-shadow: var(--lift)`. Таблицам задать `border: 1px solid var(--line-soft)` вместо `--line`.
  - Контракт: ни одно правило не дублируется между общим слоем и страницей (проверяется поиском класса в двух местах); `--lift` не упоминается; стили страницы описывают только её собственные классы (`money-*`, `project-*`, `tasks__*`, `obs-*`, `rules-*`, `review-*`, `evals-*`).
  - Владеющие тесты: существующие страничные тесты **не** ломаются (структурных правок в них нет); `npx vitest run` целиком.
  - Приёмка: `npx vitest run` в `web/` зелёный; `rg "var\\(--lift\\)" web/src` — 0 совпадений.
  - _Type: ui_
  - _Requirements: 16.2_
  - _Tests: mvp_

- [x] 10. Десять `pages/*/index.ts` объявляют `group`, `nav`, `redirect`
  - Файлы: `web/src/pages/overview/index.ts`, `tasks/index.ts`, `projects/index.ts`, `money/index.ts`, `rules/index.ts`, `review/index.ts`, `evals/index.ts`, `observability/index.ts`, `agents/index.ts`, `session/index.ts`.
  - Что сделать: проставить значения из таблицы `design.md` («Состав и порядок страниц»): `order` 10/20/30/40/50/60/70/80/90/100 и `group` overview/work/work/work/harness/harness/harness/telemetry/—/—; `agents` получает `redirect: "/observability"` и **не** получает `group`; `session` получает `nav: false` и **не** получает `group`. Существующие `blocks` не меняются.
  - Контракт: `order` Обзора — 10 и он первый; «Работа» = Задачи, Проекты, Деньги; «Харнесс» = Правила, Отчёт, Прогоны; «Телеметрия» = Наблюдаемость.
  - Владеющие тесты: `app.test.ts:214-217` — расширяется одним кейсом на порядок из настоящих модулей (`pageModules()`), `nav: false` и `redirect` в списке отсутствуют.
  - Приёмка: `npx vitest run src/app/app.test.ts` зелёный; `rg "redirect" web/src/pages` находит ровно одно объявление — в `agents`.
  - _Type: ui_
  - _Requirements: 1.1, 1.2, 1.4, 1.6, 11.6_
  - _Tests: mvp_

- [x] 11. Овнер-тесты оболочки под новый каркас
  - Файлы: `web/src/app/app.test.ts`.
  - Что сделать: обновить ожидания, которые зависели от старой разметки: наличие `nav.tabs` → `nav.rail`/`nav-strip` в зависимости от ширины (jsdom не считает медиазапросы — проверяется наличие обоих компонентов и то, что CSS прячет один); `h1` убран (задача 3); `[data-boot-stale]` на индикаторе (задача 5); `.banner-warn` и `.banner-error` (задача 6). Существующие кейсы `:266, :294` (навигация как разность подписок) сохраняются.
  - Контракт: ни один кейс не удаляется без замены; каждый новый кейс — один сценарий на поведение.
  - Владеющие тесты: `web/src/app/app.test.ts` целиком.
  - Приёмка: `npx vitest run src/app` зелёный; число кейсов в файле не уменьшилось.
  - _Type: ui_
  - _Requirements: 1.3, 2.1, 3.5_
  - _Tests: mvp_

- [x] 12. Приёмка оболочки: сплошной прогон и проверка правил
  - Файлы: отчёт задачи; правки — только найденные расхождения.
  - Что сделать: прогнать `npx vitest run` в `web/`; проверить вручную по чек-листу: шесть значений `data-status` объявлены в общем слое и ни в одном scoped-стиле; `--lift` отсутствует; `h1` в разметке отсутствует; `[data-boot-stale]` только на индикаторе; `nav: false` и `redirect` дают ноль вкладок; четыре группы навигации в порядке `NAV_GROUPS`; `EmptyState` и `BlockError` доступны из `shared/ui`.
  - Контракт: приёмка страниц этой спеки не касается — их секции проверяют их собственные спеки (Requirement 17.6).
  - Владеющие тесты: весь набор `web/`.
  - Приёмка: `npx vitest run` зелёный; чек-лист приложен к отчёту строкой на пункт; расхождений не осталось.
  - _Type: ui_
  - _Requirements: 17.6_
  - _Tests: mvp_
