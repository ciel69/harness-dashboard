# Implementation Plan: spend-guards

Mode: stabilize

_Tests: mvp_

## Overview

Три волны: продюсер запрещает неоцениваемый запуск, сервер отдаёт траты вне задач по проекту, UI показывает строку и чип. Порядок обязателен: сервер читает поля, которые появляются в первой волне, UI — поля сервера.

## Tasks

- [ ] 1. `start`: `model-required`
  - Файлы: `C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1` (вне git) + `.opencode/specs/spend-guards/producer.ps1` (копия изменённого блока для ревью), `README.md`.
  - `Resolve-DispatchModel` по `design.md`; отказ до создания записей и терминалов; `-AllowNoModel` ставит `modelGap`; Kiro не затрагивается.
  - Приёмка: `start` без `-Model` и без конфига в worktree → `model-required`, в состоянии и терминалах ничего нового; с `-Model` → как раньше; с `-AllowNoModel` → запись с `modelGap = true`; Kiro-диспатч без модели проходит.
  - _Requirements: 1.1-1.5_

- [ ] 2. Сервер: `overhead*` в проектах
  - Файлы: `serve.py`.
  - `build_projects` получает `overheadRub`, `overheadCredits`, `overheadSessions`, `overheadPricedSessions` из `summary.overhead.perRepo`; отсутствие — `null`.
  - Приёмка: `py -3 serve.py --selftest` зелёный; свойство `Σ overheadRub = sessionRub` с точностью до копеек на живых данных; `costRub` и остальные поля проектов не изменились.
  - _Requirements: 2.1, 2.3, 2.4_

- [ ] 3. UI: строка трат вне задач и чип «цена неизмерима»
  - Файлы: `app.js`, `styles.css`.
  - Строка на странице проекта; при `null` — «не измерено»; кредиты отдельной единицей; чип `modelGap` в панели задачи.
  - Приёмка: `node --check app.js`; на живом `/api/state` строка cinderhold показывает ≈3 192 ₽ и 835 кр.; проект без сессий — «не измерено».
  - _Requirements: 2.2, 2.3, 2.4, 2.5_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2"] },
    { "id": 2, "tasks": ["3"] }
  ]
}
```

## Notes

- Требование 1.5 прямо про кондуктора: Hermes обязан передавать `-Model`, иначе его же запуск упадёт с `model-required`. Это намеренно — ошибка кондуктора должна быть видна сразу, а не через неделю в виде прочерка.
- Остаток провайдера в разбивку по проектам не входит: у него нет размерности репозитория.
