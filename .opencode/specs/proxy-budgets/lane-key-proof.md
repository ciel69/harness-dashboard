# Доказательства ключей полос — proxy-budgets, задача 8

**Когда:** 01.12.2026, 22:07–22:22 MSK. **Где:** эта машина, прокси `127.0.0.1:4000`
(LiteLLM 1.111.1, `state/litellm.log`), хранилище бюджета — контейнер `litellm-db`
(`postgresql://127.0.0.1:15440/litellm`, контейнеры не трогались).
**Итог:** все пять доказательств зелёные, выдача ключей идемпотентна, маршрут включён
**последним** шагом; прокси оставлен работающим (`healthy:true`).

Доказательства собраны одноразовым скриптом-харнессом, который делал только те HTTP-запросы,
что перечислены в каждом разделе (`Authorization: Bearer <litellm-master.key>` для админских
эндпоинтов, `Authorization: Bearer <ключ полосы>` для `/v1/chat/completions`). Ключевые значения
в отчёт не попадают: только алиасы, `budget_id`, модели, статусы и числа.

---

## 0. Что нашёл и что исправил: два секрета под одним именем

Причина отказа 01.12.2026 — **не** текст ошибки, а две строки кода:

| Где | Что делало | Что стало |
|---|---|---|
| `litellm-run.ps1:66-71` (до фикса) | `LITELLM_DEEP_KEY` / `LITELLM_FLASH_KEY` / `LITELLM_BOTS_KEY` ← `secrets/litellm-<lane>.key` (**виртуальные** ключи LiteLLM) | `LITELLM_DEEP_KEY` / `LITELLM_FLASH_KEY` ← `secrets/plusvibe.key`; `LITELLM_BOTS_KEY` ← `secrets/deepseek.key` |
| `litellm.config.yaml:53-54,65-66,77-78,89-90` | `api_key: os.environ/LITELLM_<LANE>_KEY` — это ключ **провайдера для апстрима** | не менялось: переменные по-прежнему уходят в PlusVibe/DeepSeek, но в них теперь лежит провайдерский ключ |

Виртуальный ключ полосы теперь читает **только клиент**: `opencode.jsonc`, провайдеры
`litellm-deep`/`litellm-flash`/`litellm-bots`, `apiKey: {file:~/.config/opencode/secrets/litellm-<lane>.key}`.
В окружение процесса прокси он не попадает ни одним путём (в скрипте нет ни одного имени
`litellm-<lane>.key`; это проверяет `tests/test_lane_keys.py`).

`secrets/deepseek.key` создан один раз из хранилища `opencode auth`
(`~/.local/share/opencode/auth.json`, запись `deepseek`), 35 символов, вне git.

Комментарий-долг в шапке `litellm.config.yaml:39-47` переписан: он утверждал, что переменные
несут ленивый ключ, и это больше не правда.

---

## 1. Выдача ключей идемпотентна

```
$ py -3 scripts/litellm-budget-sync.py --reissue-keys
pv-deep  updated max_budget max_budget=1.445060602229006 budget_duration=1d reset_at=2026-12-02T00:00:00Z
pv-flash updated max_budget max_budget=2.167590903343509 budget_duration=1d reset_at=2026-12-02T00:00:00Z
bots     updated max_budget max_budget=0.2408434337048343 budget_duration=1d reset_at=2026-12-02T00:00:00Z
pv-deep  key kept       C:\Users\alex4\.config\opencode\secrets\litellm-deep.key
pv-flash key kept       C:\Users\alex4\.config\opencode\secrets\litellm-flash.key
bots     key kept       C:\Users\alex4\.config\opencode\secrets\litellm-bots.key
ok: 3/3 lanes match C:\Users\alex4\.config\opencode\scripts\litellm.config.yaml (3 writes)
```

Второй прогон — ни одной записи, три `kept`, файлы не перезаписаны (сверены хэши до/после):

```
$ py -3 scripts/litellm-budget-sync.py --reissue-keys
pv-deep  unchanged  max_budget=1.445060602229006 budget_duration=1d reset_at=2026-12-02T00:00:00Z
pv-flash unchanged  max_budget=2.167590903343509 budget_duration=1d reset_at=2026-12-02T00:00:00Z
bots     unchanged  max_budget=0.2408434337048343 budget_duration=1d reset_at=2026-12-02T00:00:00Z
pv-deep  key kept       C:\Users\alex4\.config\opencode\secrets\litellm-deep.key
pv-flash key kept       C:\Users\alex4\.config\opencode\secrets\litellm-flash.key
bots     key kept       C:\Users\alex4\.config\opencode\secrets\litellm-bots.key
ok: 3/3 lanes match C:\Users\alex4\.config\opencode\scripts\litellm.config.yaml (0 writes)
```

```
litellm-deep.key rewritten=False
litellm-flash.key rewritten=False
litellm-bots.key rewritten=False
```

`key_alias = lane-<budget_id>`: под каждым алиасом ровно один ключ
(`/key/list?return_full_object=true&size=100` → `['lane-bots', 'lane-pv-deep', 'lane-pv-flash']`);
в git не попал ни один ключ (каталог `secrets/` вне репозитория, в коммите только тексты).

---

## 2. Доказательство (1): привязка к бюджету и моделям через `/key/info`

Запрос: `GET /key/info?key=<sha256 ключа полосы>`.

```
{"lane": "pv-deep", "http": 200, "key_alias": "lane-pv-deep", "budget_id": "pv-deep", "models": ["claude-sonnet-5.5", "claude-opus-5.5"], "status": "active"}
{"lane": "pv-flash", "http": 200, "key_alias": "lane-pv-flash", "budget_id": "pv-flash", "models": ["deepseek-v4.1-flash-1017"], "status": "active"}
{"lane": "bots", "http": 200, "key_alias": "lane-bots", "budget_id": "bots", "models": ["deepseek-flash"], "status": "active"}
```

`budget_id` совпадает с полосой, `models` — с моделями полосы в конфиге
(`pv-deep`: Sonnet + Opus; `pv-flash`: `deepseek-v4.1-flash-1017`; `bots`: `deepseek-flash`),
`status: active`.

## 3. Доказательство (2): реальный вызов `max_tokens: 1` отвечает 200 в каждой полосе

Запрос: `POST /v1/chat/completions` с ключом **своей** полосы и моделью **своей** полосы,
`{"messages":[{"role":"user","content":"ping"}],"max_tokens":1}`.

```
{"lane": "pv-deep", "model": "claude-sonnet-5.5", "http": 200, "finish_reason": "length", "prompt_tokens": 53, "completion_tokens": 1, "error": null}
{"lane": "pv-flash", "model": "deepseek-v4.1-flash-1017", "http": 200, "finish_reason": "length", "prompt_tokens": 44, "completion_tokens": 1, "error": null}
{"lane": "bots", "model": "deepseek-flash", "http": 200, "finish_reason": "length", "prompt_tokens": 31, "completion_tokens": 1, "error": null}
```

Это единственное доказательство, что приняты **оба** секрета: виртуальный ключ полосы (иначе
прокси ответил бы 401) и ключ провайдера в апстриме (иначе LiteLLM завернул бы
`AuthenticationError`). **Виноват был виртуальный ключ в переменной провайдера** — измерено
напрямую, в обход прокси:

```
{"sent": "lane key secrets/litellm-flash.key", "upstream": "https://plusvibeapi.ru/v1/models", "http": 401}
{"sent": "provider key secrets/plusvibe.key", "upstream": "https://plusvibeapi.ru/v1/models", "http": 200}
```

## 4. Доказательство (3): `spend` растёт только в своей полосе

Для каждой полосы: снимок `spend` всех трёх ключей → один вызов ключом этой полосы → ожидание
записи батчера → снимок. `spend` в LiteLLM 1.111.1 живёт в строке **ключа**, а не бюджета
(`/budget/info` поля `spend` не отдаёт; в нём `null` — сверено сырым ответом). Поэтому «трата
полосы» = `spend` её единственного клиентского ключа, а не `/budget/info`; семантика та же,
источник назван версией установленного LiteLLM.

```
{"lane_called": "pv-deep", "http": 200, "delta": {"pv-deep": 1.0268306e-05, "pv-flash": 0.0, "bots": 0.0}}
{"lane_called": "pv-flash", "http": 200, "delta": {"pv-deep": 0.0, "pv-flash": 6.785e-08, "bots": 0.0}}
{"lane_called": "bots", "http": 200, "delta": {"pv-deep": 0.0, "pv-flash": 0.0, "bots": 1.05e-05}}
```

Каждый вызов сдвинул трату **только** своей полосы; две другие остались байт-в-байт.

## 5. Доказательство (4): отказ по бюджету — 429 и строка в `state/litellm.log`

Одноразовый бюджет `pb-cap-20261201-221436` (`max_budget: 1e-6`, `budget_duration: "1d"`) и
ключ `lane-pb-cap-20261201-221436` на модели `deepseek-v4.1-flash-1017`, `max_tokens: 300`.
Пока трата ниже лимита — 200 (проверка идёт **перед** запросом, N7); как только `spend`
перешёл 1e-6 — 429:

```
{"step": "budget_new", "budget_id": "pb-cap-20261201-221436", "max_budget": 1e-06, "budget_duration": "1d", "http": 200}
{"step": "key_generate", "key_alias": "lane-pb-cap-20261201-221436", "budget_id": "pb-cap-20261201-221436", "key_issued": true}
{"attempt": 1, "max_tokens": 300, "http": 200, "spend": 0.0, "max_budget": 1e-06, "error": null}
{"attempt": 2, "max_tokens": 300, "http": 200, "spend": 1.432398759111228e-07, "max_budget": 1e-06, "error": null}
{"attempt": 3, "max_tokens": 300, "http": 200, "spend": 2.849719636547601e-07, "max_budget": 1e-06, "error": null}
{"attempt": 4, "max_tokens": 300, "http": 200, "spend": 4.221806868959409e-07, "max_budget": 1e-06, "error": null}
{"attempt": 5, "max_tokens": 300, "http": 200, "spend": 5.774828681469477e-07, "max_budget": 1e-06, "error": null}
{"attempt": 6, "max_tokens": 300, "http": 200, "spend": 7.10168226885672e-07, "max_budget": 1e-06, "error": null}
{"attempt": 7, "max_tokens": 300, "http": 200, "spend": 8.594392554667367e-07, "max_budget": 1e-06, "error": null}
{"attempt": 8, "max_tokens": 300, "http": 200, "spend": 9.770467325306058e-07, "max_budget": 1e-06, "error": null}
{"attempt": 9, "max_tokens": 300, "http": 429, "spend": 1.097669785929446e-06, "max_budget": 1e-06, "error": "Budget has been exceeded! Key=lane-pb-cap-20261201-221436 (sk-...9Xag) Current cost: 1.0976697859294464e-06, Max budget: 1e-06"}
{"chat_http_sequence": [200, 200, 200, 200, 200, 200, 200, 200, 429]}
```

Строка отказа (из `state/litellm.log`), дословно — полоса, модель, `spend`, `max_budget`, статус:

```
22:18:08 - LiteLLM Proxy:WARNING: litellm_budget_refusal.py:61 - PB budget refusal lane=pb-cap-20261201-221436 model=deepseek-v4.1-flash-1017 spend=1.0976697859294464e-06 max_budget=1e-06 status=429
```

Уборка и неприкосновенность трёх полос:

```
{"key_delete_http": 200, "budget_delete_http": 200}
{"keys_left_under_alias": 0, "budget_left_in_store": {}}
{"lane_max_budget_untouched": {"pv-deep": 1.445060602229006, "pv-flash": 2.167590903343509, "bots": 0.2408434337048343}, "equal_to_before": true}
```

## 6. Доказательство (5): `max_budget` и `budget_duration` из `/budget/info`

Запрос: `POST /budget/info {"budgets":["pv-deep","pv-flash","bots"]}`.

```
{"budget_id": "pv-deep", "max_budget": 1.445060602229006, "budget_duration": "1d", "budget_reset_at": "2026-12-02T00:00:00Z"}
{"budget_id": "pv-flash", "max_budget": 2.167590903343509, "budget_duration": "1d", "budget_reset_at": "2026-12-02T00:00:00Z"}
{"budget_id": "bots", "max_budget": 0.2408434337048343, "budget_duration": "1d", "budget_reset_at": "2026-12-02T00:00:00Z"}
```

Значения — ровно полосы конфига (`fx-config.py` пересчитал их по курсу ЦБ; сверка —
`litellm-budget-sync.py --check`, код 0). У всех трёх `budget_duration: "1d"`.

---

## 7. Порядок: ключи → доказательства → маршрут последним шагом

1. `litellm-run.ps1` разведён (провайдерские ключи), прокси поднят: `{"port":4000,"pid":82828,"healthy":true,"config":"C:\\Users\\alex4\\.config\\opencode\\scripts\\litellm.config.yaml"}`.
2. `--reissue-keys`, 1 прогон обновлений + `kept`, второй — три `kept`, 0 записей.
3. Доказательства 1–5 выше — **все зелёные**.
4. **Только после этого** маршрут задачи 6 применён к живому `opencode.jsonc`:
   - бэкап: `C:\Users\alex4\.config\opencode\opencode.jsonc.bak-proxy-keys-20261201-2219` (81 711 байт);
   - атомарная запись: временный файл → `node config-check.js` код 0 → `Move-Item -Force`;
   - три провайдера `litellm-deep` / `litellm-flash` / `litellm-bots`
     (`npm: @ai-sdk/openai-compatible`, `baseURL: http://127.0.0.1:4000/v1`,
     `apiKey: {file:~/.config/opencode/secrets/litellm-<lane>.key}`);
   - `modelRouting: { "paid": "proxy" }` в корне;
   - 13 агентов `agent`: `deepseek/deepseek-flash` → `litellm-bots/deepseek-flash`;
     `spec-oracle`: `plusvibe/claude-opus-5.5` → `litellm-deep/claude-opus-5.5`;
     `ui-polisher-pro`: `plusvibe/google/gemini-4-carbon` → `litellm-deep/google/gemini-4-carbon`;
     `opencode-go/*` и прямые провайдерные строки в `system` не тронуты; `plusvibe` остаётся
     объявленным (на него больше нет ссылок в `model`/`*_model`).
5. Проверка маршрута и конфига:

```
$ node C:\Users\alex4\.config\opencode\scripts\config-check.js
JSON OK
agents: architect, conductor, spec-check, spec-analyze, spec-converge, spec-oracle, backend, reviewer, reviewer-deep, ui-polisher, composer, sfx-designer, ui-polisher-pro, wiki-keeper
mcp: kanji-kb, mcp-obsidian, repo-filesystem, godot, playwright, postgres-dev, serena, wiki, servers, codegraph
providers: plusvibe, routerai
(код 0)
```

```
$ powershell -NoProfile -File orca-orch.ps1 route -Model plusvibe/claude-opus-5.5
{ "in": "plusvibe/claude-opus-5.5", "out": "litellm-deep/claude-opus-5.5", "lane": "pv-deep", "routing": "proxy" }
$ ... -Model plusvibe/deepseek-v4.1-flash-1017
{ "in": "plusvibe/deepseek-v4.1-flash-1017", "out": "litellm-flash/deepseek-v4.1-flash-1017", "lane": "pv-flash", "routing": "proxy" }
$ ... -Model deepseek/deepseek-flash
{ "in": "deepseek/deepseek-flash", "out": "litellm-bots/deepseek-flash", "lane": "bots", "routing": "proxy" }
$ ... -Model opencode-go/deepseek-v4.1-flash
{ "in": "opencode-go/deepseek-v4.1-flash", "out": "opencode-go/deepseek-v4.1-flash", "lane": "", "routing": "proxy" }
```

Живой конфиг проходит и тест задачи 6 (`tests/test_providers_config.py`, `Ran 11 tests ... OK`),
и `tests/test_lane_keys.py` этой задачи.

**Откат** (если что-то пойдёт не так):

```
$ Copy-Item -Force "$env:USERPROFILE\.config\opencode\opencode.jsonc.bak-proxy-keys-20261201-2219" "$env:USERPROFILE\.config\opencode\opencode.jsonc"
$ node "$env:USERPROFILE\.config\opencode\scripts\config-check.js"
```

## 8. Состояние, оставленное на машине

```
$ powershell -NoProfile -File litellm-run.ps1 status
{"port":4000,"pid":82828,"healthy":true,"config":"C:\\Users\\alex4\\.config\\opencode\\scripts\\litellm.config.yaml"}
```

Прокси работает, три полосы отвечают 200 на реальный вызов своим ключом, маршрут включён.
Старые бэкапы не тронуты; предыдущий живой конфиг лежит в `opencode.jsonc.bak-proxy-budgets-20261201-2109`.

## 9. Остаточные риски (названы, не скрыты)

- **`google/gemini-4-carbon`** объявлен провайдером `litellm-deep` (так требует тест задачи 6 и
  строка `ui-polisher-pro`), но в `model_list` прокси этой модели нет, и ключ `pv-deep` ограничен
  Sonnet+Opus. Эскалация `ui-polisher-pro` получит отказ прокси, пока модель не заведена в полосу.
  Модели полосы менять нельзя: доказательство (1) требует ровно Sonnet+Opus.
- **`spend` в 1.111.1 — поле строки ключа**, поэтому доказательство (3) читает `/key/info` каждого
  единственного ключа полосы, а не `/budget/info`. Семантика та же; это расхождение версии, а не
  послабление.
- **Батчер `spend`** пишет трату с задержкой в десятки секунд: пока она не приземлилась, бюджет
  видит старое значение, поэтому отказа ждать пришлось девять вызовов (N7: проверка перед
  запросом, полёт не отменяется). Это не дефект, но объясняет последовательность 200…200, 429.
