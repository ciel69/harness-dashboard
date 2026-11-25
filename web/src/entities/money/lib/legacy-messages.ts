// The catalogue strings the `entities/money` owner tests need, copied verbatim
// from `web/src/shared/i18n/legacy.{en,ru}.json` (task 6's export of the legacy
// dictionary) for the keys the money views print.
//
// Why a fixture and not an import of the real table: a deep `legacy.*.json`
// import from `entities/` is a `DEEP-IMPORT` under the FSD check (a slice may
// not reach into another segment's files), and TypeScript rejects a JSON
// default import here (`esModuleInterop` is off, as the other suites showed).
// The strings themselves are still the legacy ones - a drifting sentence shows
// up as a failed exact-equality assertion in the tests that consume this file.

export const DEMO_EN: Record<string, string> = {
  "money.reconConfirmed": "confirmed by counters {value}",
  "money.reconEstimate": "estimate: {value}",
  "money.reconNoCounter": "no counter: {providers}",
  "money.reconNoData": "no data",
  "unit.rub": "\u20bd",
  "spend.notMeasured": "not measured",
  "spend.prov": "{name}: provider {total} \u00b7 attributed {measured} \u00b7 unattributed {gap}",
  "spend.provNoFigure":
    "{name}: attributed {measured} \u00b7 balance {balance} \u00b7 the provider does not publish a daily figure",
  "spend.total": "total: provider {total} \u00b7 attributed {measured} \u00b7 unattributed {gap}",
  "spend.totalNoFigure": "+ {n} without a daily figure",
  "spend.provider": "provider: {total} today \u00b7 attributed {measured} \u00b7 unattributed {gap}",
  "spend.providerUnknown": "provider: not measured",
  "spend.providerWhy":
    "provider total comes from /api/key/usage; attribution comes from session logs, so a running worker and sessions outside tasks land there only after they close; the DeepSeek balance comes from api.deepseek.com/user/balance, and its daily figure is derived from session logs because the provider publishes none; the total's provider figure cannot include a provider that publishes no daily spend, which is why the attributed sum can be larger",
  "spend.estimate":
    "\u2248 {rub} \u20bd across {n} sessions unattributed: rate derived from priced dispatches",
  "spend.estimateModel": "{model}: {rub} \u20bd over {tokens} tokens ({sessions} sessions, blended rate)",
  "spend.estimateWhy": "the estimate is an approximation and never enters a measured total",
};

export const DEMO_RU: Record<string, string> = {
  "money.reconConfirmed": "подтверждено счётчиками {value}",
  "money.reconEstimate": "оценка: {value}",
  "money.reconNoCounter": "нет счётчика: {providers}",
  "money.reconNoData": "нет данных",
  "unit.rub": "\u20bd",
  "spend.notMeasured": "не измерено",
  "spend.prov": "{name}: провайдер {total} \u00b7 распределено {measured} \u00b7 не отнесено {gap}",
  "spend.provNoFigure":
    "{name}: распределено {measured} \u00b7 баланс {balance} \u00b7 провайдер дневную сумму не отдаёт",
  "spend.total": "итого: провайдер {total} \u00b7 распределено {measured} \u00b7 не отнесено {gap}",
  "spend.totalNoFigure": "+ {n} без дневной цифры",
  "spend.provider": "провайдер: {total} сегодня \u00b7 распределено {measured} \u00b7 не отнесено {gap}",
  "spend.providerUnknown": "провайдер: не измерено",
  "spend.providerWhy":
    "сумма провайдера — из /api/key/usage; распределение — из логов сессий: работающий воркер и сессии вне задач попадают туда только после закрытия; баланс DeepSeek — из api.deepseek.com/user/balance, а дневная сумма считается по логам сессий, потому что провайдер её не публикует; сумма провайдера в итоге не может включать провайдера, который не публикует дневную трату, поэтому распределённое может оказаться больше",
  "spend.estimate": "\u2248 {rub} \u20bd в {n} сессиях не распределено: ставка выведена из оплаченных диспатчей",
  "spend.estimateModel": "{model}: {rub} \u20bd за {tokens} токенов ({sessions} сессий, смешанная ставка)",
  "spend.estimateWhy": "оценка приблизительна и никогда не входит в измеренный итог",
};
