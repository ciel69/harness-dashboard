# Requirements: frontend-build

## Цель

`app.js` — 4500 строк в одном файле, изменять его дальше дорого: любой новый экран
требует правки в общем полотне, а диф в гейте тонет в посторонних строках. Нужна
модульная структура исходников и сборщик, который отдаёт один артефакт браузеру.

Поведение дашборда не меняется ни на пиксель: это чистая перекладка кода плюс
инфраструктура сборки.

## Requirement 1: Сборка

**User Story:** как владелец, я хочу менять отдельные модули, а не один файл на
4500 строк, и получать готовый артефакт одной командой.

### Acceptance Criteria

1. WHEN выполняется `npm run build` THE скрипт SHALL собрать `src/main.js` и его
   зависимости в один `dist/app.js` (плюс `dist/app.js.map`) через esbuild.
2. WHEN сборка завершилась THE она SHALL записать `dist/build.json` с полями
   `builtAt`, `entry`, и списком `files: [{path, size, mtimeMs}]` по каждому
   исходнику, участвовавшему в сборке.
3. WHEN `npm install` не выполнялся THE `npm run build` SHALL завершаться с
   понятной ошибкой, называющей `npm install`, а не молча писать пустой файл.
4. WHEN запущен `npm run watch` THE esbuild SHALL пересобирать бандл на каждое
   изменение в `src/`.
5. WHEN в `package.json` THE зависимости SHALL ограничиваться esbuild как
   devDependency; никаких рантайм-зависимостей у страницы не появляется.

## Requirement 2: Отдача бандла сервером

**User Story:** как владелец, я хочу открывать страницу по-прежнему на `/app.js`,
чтобы сервер не менял контракт для браузера.

### Acceptance Criteria

1. WHEN браузер запрашивает `/app.js` THE сервер SHALL отдавать `dist/app.js`,
   а `/app.js.map` — `dist/app.js.map`, с `Content-Type` как сейчас и без кэша.
2. WHEN `dist/app.js` отсутствует THE сервер SHALL отвечать 503 с телом, которое
   называет команду `npm run build`, вместо пустого 404.
3. WHEN состояния сборки нет THE `/api/state` SHALL содержать
   `summary.build = {status: "missing", command: "npm run build"}`.
4. WHEN любой исходник в `src/` новее или другого размера, чем запись в
   `dist/build.json` THE `/api/state` SHALL содержать
   `summary.build = {status: "stale", changed: [<пути>], command: "npm run build"}`.
5. WHEN сборка свежая THE `summary.build.status` SHALL быть `"ok"`.
6. WHEN `summary.build.status != "ok"` THE страница SHALL показывать заметную
   строку «сборка устарела: `npm run build`» (или «сборка не найдена»), не
   блокируя остальные данные.

## Requirement 3: Модульная структура

**User Story:** как владелец, я хочу, чтобы новый экран жил в своём файле.

### Acceptance Criteria

1. WHEN перекладка завершена THE код клиента SHALL быть разложен по `src/`
   согласно карте модулей из `design.md`, один модуль — одна ответственность.
2. WHEN модулю нужна функция другого модуля THE она SHALL импортироваться явно;
   глобальных переменных между модулями не остаётся, кроме `state` и `$`.
3. WHEN перекладка завершена THE корневой `app.js` SHALL быть удалён: единственная
   точка входа — `src/main.js`, единственный артефакт — `dist/app.js`.
4. WHEN модуль импортирует другой модуль THE циклов импорта быть не должно:
   `charts/*` не импортируют `views/*`, `views/*` не импортируют `main.js`.
5. WHEN перекладка завершена THE разметка, `id`, CSS-классы, ключи i18n и
   контракт `/api/state` SHALL остаться прежними; меняется только расположение
   исходников.

## Requirement 4: Доказательство неизменности поведения

**User Story:** как владелец, я не хочу узнать о регрессии из сломанной кнопки.

### Acceptance Criteria

1. WHEN сравниваются старая и новая сборки THE для каждого вида (overview, tasks,
   money, projects, rules, evals, review) `innerText` панели SHALL совпадать
   посимвольно на одном и том же снимке `/api/state`.
2. WHEN сравниваются старая и новая сборки THE количество элементов с `id`,
   кнопок и строк таблиц SHALL совпадать.
3. WHEN открыта консоль THE ошибок JavaScript быть не должно.
4. WHEN поведение разошлось THE волна SHALL считаться проваленной, а расхождение —
   названным по виду и по первому различающемуся фрагменту.

## Requirement 5: Гигиена репозитория и документация

### Acceptance Criteria

1. WHEN коммит содержит изменения THE `node_modules/` и `dist/` SHALL быть в
   `.gitignore`; в git лежат только исходники, `package.json`, `package-lock.json`
   и скрипт сборки.
2. WHEN читается README THE он SHALL описывать `npm install`, `npm run build`,
   `npm run watch` и почему `dist/` не коммитится.
3. WHEN гейт смотрит диф THE он SHALL видеть только `src/**`, `scripts/build.mjs`,
   `package.json`, `serve.py`, `index.html`, `README.md`, `.gitignore`.

## Non-goals

- Никаких новых экранов, графиков и полей данных — это отдельная спека.
- Никакого фреймворка, никакой типизации, никакого Vite: сборщик только esbuild.
- Никакой миграции CSS в препроцессор.
