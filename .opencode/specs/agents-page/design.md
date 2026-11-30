# Design: agents-page

## Overview

Страница «Агенты» сегодня — переадресация: запись маршрута объявляет `redirect: "/observability"` и `blocks: []`, а её содержимое растворилось в «Наблюдаемости». Владельцу нужен ответ «кто что делает, где и насколько продуктивно» — и данные для него уже есть в двух блоках: `summary.agents` (продуктивность роли за окно) и `summary.presence` (кто работает сейчас). Эта спека возвращает страницу и раскладывает эти данные, ничего не считая.

Требования: `.opencode/specs/agents-page/requirements.md` (R1–R7).

## Решения

**D-1. Одна страница, два блока, ноль новых источников.** `agents.summary` — агрегат по роли, `summary.presence` — по сессии; страница подписывается на оба и не сливает их. Своего запроса нет: данные приходят через общий канал (`/api/live`) в общее состояние, второй путь к тем же числам дал бы два ответа.

**D-2. Запись маршрута отдаёт компонент.** `collectRoutes` выбрасывает не-redirect страницу без `component` (`router.ts:196-197`), поэтому запись обязана экспортировать `component`, как все страницы (`pages/observability/index.ts:29`). Без этого `#/agents` молча уходит в catch-all `/overview`, и «страница вернулась» стало бы ложью при зелёном маршруте.

**D-3. Группа — `telemetry`, и это выбор, а не привычка.** Четыре допустимые группы заданы `NavGroupKey`; `observability` (order 80) уже в `telemetry`, поэтому вкладка с order 90 встаёт сразу за ней и ни один соседний пункт не сдвигается — иначе `app.test.ts:282-301` пришлось бы переписывать не по делу.

**D-4. Ключ навигации не переезжает.** `tab.agents` уже есть в `legacy.ru.json:585`, а `legacy.*.json` регистрируется в тот же живой словарь, что и слайсовые каталоги (`i18n-register.ts:41-56`). «Переезд» завёл бы второе место для одной подписи и покраснил `i18n-keys`/`i18n-parity`. Новые подписи страницы и виджетов живут в их собственных `i18n/{ru,en}.json` — так устроены все слайсы.

**D-5. Числа — по роду величины, и доля — подпись к паре.** Счётчики `int`, минуты/проценты `num`, деньги `money`/`moneyCell`/`moneyExact`; `exactNum` не используется (он округляет и превратил бы `0.43 ₽` в `0 ₽`). Доля — отношение двух чисел одного объекта роли, напечатанное рядом с парой, а не вместо неё: числа остаются авторитетными. Распределение функций закрепляет `board-number-rule`, страница его наследует и своего не заводит.

**D-6. Продуктивность не пересчитывается.** `summary.agents.roles[]` приходит готовым: `dispatches`, `failed`, `p50Minutes`, `p90Minutes`, `tasks`, `merged`, `rub`, `credits`, `gates{approved,total}`, `toolErrorsPerSession`, `lastUsed`, `models`, `profiles`. Сводного балла нет: веса — решение владельца.

**D-7. Позиция в графе.** Входящих рёбер два и оба по контракту: `agents-presence` (страница рисует `summary.presence`) и `coverage-panel-surface` (правит `docs/frontend.md` раздел 4, куда эта спека дописывает страницу). `board-number-rule` правит тот же файл позже и объявляет ребро со своей стороны; пока `agents-live` не была разбита, это ребро называло её, и после разбиения оно указывает на эту спеку. Порядок ревью: `agents-presence` → `coverage-panel-surface` → `agents-page`.

## Architecture

```
pages/agents/index.ts        component + blocks ["agents.summary", "agents.presence"] + group "telemetry"
        │
        ▼
entities/app-state ──► AgentsPage.vue ──┬── widgets/agents-presence   (rows[] из summary.presence)
                                        ├── widgets/agents-productivity (roles[] из summary.agents)
                                        └── widgets/agents-projects     (matrix[] из summary.presence)
```

### Где что лежит

```
web/src/pages/agents/index.ts                 маршрут: component, blocks, order, labelKey, group
web/src/pages/agents/AgentsPage.vue           четыре секции из общего состояния
web/src/pages/agents/AgentsPage.test.ts       секции из фикстур, подпись окна из windowDays
web/src/pages/agents/i18n/{ru,en}.json        подписи страницы
web/src/widgets/agents-presence/**            «сейчас работают»
web/src/widgets/agents-productivity/**        таблица продуктивности и профиль/факт
web/src/widgets/agents-projects/**            матрица агент × проект
web/src/app/app.test.ts                       вкладки, группа, отсутствие redirect, переход #/agents
docs/frontend.md                              раздел 4: страница, её блоки и правило чисел
```

## Error handling

| Ситуация | Поведение |
|---|---|
| в журнале нет ни одной сессии | секция «сейчас» печатает «журнал пуст», а не пустой список |
| `summary.agents` недоступен, `summary.presence` есть | секция продуктивности печатает «данных нет», «сейчас» работает |
| `rows[]` пуст, `matrix[]` пуст | обе секции в пустом состоянии; страница не падает |
| `ageMinutes` отсутствует | прочерк форматтера, подпись «простаивает» по `active` |
| ни одна роль не запускалась | нули и пометка «не использовалась» (R3.4) |
| модели профиля и факта расходятся | расхождение помечено; продуктивность не правится |
| `windowDays` отсутствует | окно не подписывается числом; «30 дней» литералом не пишется |

## Testing strategy

| Поведение | Владеющее свидетельство |
|---|---|
| вкладка есть, группа известна, редиректа нет, `#/agents` открывает страницу | `web/src/app/app.test.ts` |
| четыре секции рендерятся из фикстур, окно из `windowDays` | `web/src/pages/agents/AgentsPage.test.ts` |
| граница «работает/простаивает» со строкой форматтера, субагент, `(catalog)` | тест `widgets/agents-presence` |
| доля рядом с парой, нули и «не использовалась», пометка расхождения моделей | тест `widgets/agents-productivity` |
| клетка матрицы с `live > 0` | тест `widgets/agents-projects` |
| сборка и ключи i18n | `npm test`, `npm run typecheck`, `npm run check:fsd`, `npm run build`, `web/tests/i18n-keys.test.ts`, `i18n-parity.test.ts` |

## Границы

Присутствие, матрица и их маски — `agents-presence`. Продуктивность — `summary.agents`. `docs/frontend.md` делится с `coverage-panel-surface` и `board-number-rule` последовательно, не параллельно.
