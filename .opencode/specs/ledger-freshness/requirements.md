# Requirements Document

Scope: индикатор устаревания снимка ledger на борде.

## Introduction

Борда читает `harness-ledger.jsonl` — снимок, который продюсер пишет по запуску. Задачи создаются в Orca независимо, поэтому снимок отстаёт: 18.11 в файле было 4 задачи по `harness-dashboard`, в Orca — 19, и страница проекта показывала «спек: 2» и суммы из прошлой пересборки без единого признака, что данные старые. Владелец увидел это как «где спеки» и «траты неправильные».

Индикатор должен отвечать на один вопрос: **данные на экране описывают текущее состояние Orca или отставший снимок**, и если отставший — назвать, насколько, и дать команду.

## Glossary

- **Снимок** — `harness-ledger.jsonl`, файл ledger.
- **Источник задач** — `orca-orch.json`, живое состояние задач Orca.
- **Отставание** — снимок старше источника задач по mtime, либо в источнике больше задач, чем строк в снимке.

## Non-Goals

- **Пересборка из UI** — сервер остаётся read-only; кнопка запуска продюсера — отдельная единица.
- **Автоматический пересбор по таймеру** — решение владельца, не сервера.
- **Правка самих чисел** — индикатор ничего не пересчитывает.

## Requirements

### Requirement 1: Свежесть считается на сервере

**User Story:** как владелец, я хочу видеть, что смотрю на устаревший снимок, до того как поверю цифрам.

#### Acceptance Criteria

1. WHEN сервер собирает состояние THE `summary.freshness` SHALL содержать `status` (`fresh | stale | unknown`), `ledgerAt`, `orcaAt`, `ledgerRows`, `orcaTasks`, `behind` (целое: насколько задач в Orca больше; `null` при `unknown`), `stale` (bool) и `warnings[]`.
2. WHEN mtime снимка меньше mtime источника задач THE `stale` SHALL быть `true`.
3. WHEN `orcaTasks > ledgerRows` THE `stale` SHALL быть `true` независимо от mtime.
4. IF снимок отсутствует или нечитаем THEN `status = "unknown"`, `stale = true`, `behind = null`, а причина — в `warnings` (`ledger-missing` / `ledger-unreadable`): отсутствие данных SHALL NOT выглядеть как свежие данные.
5. IF источник задач отсутствует или нечитаем, а снимок читается THEN `status = "unknown"`, `stale = true`, причина в `warnings` (`orca-missing` / `orca-unreadable`).
6. WHEN `stale = true` THE `warnings` SHALL содержать `ledger-stale:<behind>` и `summary.freshness` SHALL нести команду пересборки в `command`.
7. WHEN `stale = false` THE `command` SHALL быть `null`.

### Requirement 2: Видно на экране

**User Story:** как владелец, я хочу видеть это там, где смотрю, а не в логах.

#### Acceptance Criteria

1. WHEN `stale = true` THE шапка страницы SHALL показывать строку «снимок отстаёт: в Orca {orcaTasks} задач, в снимке {ledgerRows}» рядом с датой генерации.
2. WHEN `stale = true` THE строка SHALL нести `title` с командой пересборки и делать её копируемой по клику.
3. WHEN `stale = false` THE UI SHALL NOT показывать эту строку.
4. WHEN пользователь переключает язык THE подписи SHALL быть в i18n RU/EN.
5. WHEN страница Projects/Money открыта THE индикатор SHALL быть виден на любой вкладке, потому что он относится к данным целиком.

### Requirement 3: Контракт

**User Story:** как сопровождающий, я хочу, чтобы это не ломало read-only.

#### Acceptance Criteria

1. WHEN сервер читает файлы для сравнения THE он SHALL открывать их только на чтение.
2. WHEN `--selftest` запущен THE он SHALL печатать строку `freshness` с mtime обоих файлов и `stale`.
3. WHEN источник задач новее снимка на минуты THE индикатор SHALL всё равно срабатывать (никаких порогов «5 минут»).
