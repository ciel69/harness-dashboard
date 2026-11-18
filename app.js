'use strict';

/* Harness dashboard client. No frameworks, no external assets: charts are hand-built SVG. */

const SVG_NS = 'http://www.w3.org/2000/svg';
const LANG_KEY = 'harness.lang';
const DENSITY_KEY = 'harness.density';

function readStored(key, allowed) {
  try {
    const value = window.localStorage.getItem(key);
    return allowed.includes(value) ? value : null;
  } catch (error) {
    return null;
  }
}

function writeStored(key, value) {
  try { window.localStorage.setItem(key, value); } catch (error) { /* private mode: keep the session choice */ }
}

function initialLang() {
  const stored = readStored(LANG_KEY, ['ru', 'en']);
  if (stored) return stored;
  const browser = (navigator.language || 'en').toLowerCase();
  return browser.indexOf('ru') === 0 ? 'ru' : 'en';
}

const state = {
  data: null,
  view: 'overview',
  grain: 'week',
  lang: initialLang(),
  density: readStored(DENSITY_KEY, ['compact', 'full']) || 'compact',
  filters: { q: '', repo: '', outcome: '', mode: '', runtime: '', minMax: '', maxMax: '' },
  sort: { key: 'createdAtParsed', dir: -1 },
  selected: null,
  pendingTask: null,
  loading: false,
};

const $ = (id) => document.getElementById(id);

/* ------------------------------------------------------------------ */
/* translations                                                        */
/* ------------------------------------------------------------------ */

/* Every user-facing string lives here. Technical identifiers (field names,
   rule ids, commands, agent names) stay untranslated on purpose: they are the
   vocabulary the ledger and the tooling use. */
const I18N = {
  en: {
    'app.title': 'Harness dashboard',
    'app.loading': 'loading\u2026',
    'app.refresh': 'Refresh',
    'app.lang': 'Interface language',
    'app.views': 'Views',
    'app.generated': 'generated {time}Z',
    'app.sources': '{ledger} ledger rows \u00b7 {rules} rules \u00b7 {reviews} reviews \u00b7 evals {evals}',
    'app.evalsPresent': 'present',
    'app.evalsMissing': 'missing (empty state)',
    'app.loadError': 'Cannot load /api/state: {msg}',
    'app.warnBanner': 'Source warnings ({n}): {head}{more}',
    'app.more': '\u2026 {n} more',
    'app.dot.ok': 'server ok',
    'app.dot.error': 'request failed',
    'app.dot.loading': 'loading',
    'app.dot.unknown': 'unknown',
    'app.copy': 'copy',
    'app.copied': 'copied',
    'app.selected': 'selected',

    'tab.overview': 'Overview',
    'tab.tasks': 'Tasks',
    'tab.rules': 'Rules',
    'tab.evals': 'Evals',
    'tab.review': 'Review',

    'status.red': 'over limit',
    'status.yellow': 'watch',
    'status.green': 'within limit',
    'status.unknown': 'no data',
    'status.neutral': 'no limit',
    'status.none': 'none',

    'overview.verdict': 'Verdict',
    'verdict.red': 'degrading: a limit is exceeded',
    'verdict.yellow': 'watch: near a limit or on a thin sample',
    'verdict.green': 'healthy: every measured limit holds',
    'verdict.unknown': 'no data yet',
    'legend.red': 'above the limit',
    'legend.yellow': 'near a limit, or fewer than 5 samples',
    'legend.green': 'within the limit',

    'overview.merged': 'Merged tasks',
    'overview.mergedSub': 'rows {rows} \u00b7 active {active} \u00b7 closed {closed}',
    'overview.mergedTitle': 'Rows with outcome=merged in the ledger',
    'overview.workP90': 'Work p90',
    'overview.workSub': 'limit {limit} min \u00b7 measured {n} \u00b7 empty {missing}',
    'overview.workTitle': '90th percentile of work minutes per task. An empty value is unknown, never zero.',
    'overview.fixShare': 'Fix-round share',
    'overview.fixSub': '{withFix} of {merged} merged needed another round \u00b7 limit {limit}%',
    'overview.fixTitle': 'Merged tasks that came back after a verdict, divided by merged tasks',
    'overview.violations': 'Violations',
    'overview.violTitle': 'Sum of the rule kinds the ledger can compute',
    'overview.cost': 'Cost',
    'overview.costSub': '{n} tasks priced \u00b7 avg {avg} per merged',
    'overview.costTitle': 'Sum of credits in rubles. The ledger records no tokens, so none are shown.',

    'chart.tasksTitle': 'Tasks merged vs tasks with a fix round',
    'chart.grain': 'Bucket size',
    'chart.weekly': 'Weekly',
    'chart.daily': 'Daily',
    'chart.aria': 'Tasks merged and tasks with a fix round, per {grain}',
    'chart.legendMerged': 'merged',
    'chart.legendFix': 'with a fix round',
    'chart.mergedTip': '{key}: {n} merged',
    'chart.fixTip': '{key}: {n} with a fix round',
    'chart.trimmed': '{shown} of {total} buckets shown, empty neighbours trimmed',
    'chart.buckets': '{n} buckets',
    'chart.noDated': 'no dated rows',
    'chart.caption': '{grain} \u00b7 {window} \u00b7 {span} \u00b7 merged {merged}, with a fix round {fix} (a task can be both)',

    'viol.title': 'Violations by rule',
    'viol.total': '{n} total',
    'viol.caption': 'Counts come from the ledger, not from the review file.',
    'viol.none': 'nothing recorded against a rule',
    'viol.noRegistry': 'no rules loaded',
    'viol.aria': 'Violations by rule',
    'viol.tip': '{kind}: {n} task(s) \u00b7 {ownership}',
    'viol.ownerRule': 'rule {ids}',
    'viol.ownerNone': 'no rule owns this kind',
    'viol.nA': 'n/a',

    'tasks.title': 'Tasks',
    'tasks.columns': 'Columns',
    'tasks.compact': 'Compact',
    'tasks.full': 'All fields',
    'tasks.caption': 'Click a row for every field. A dash means nothing was recorded, never zero.',
    'tasks.count': '{shown} of {total} rows \u00b7 {violating} with a violation',
    'tasks.empty': 'No task matches these filters.',
    'tasks.sortBy': 'sort by {label}',

    'filter.search': 'Search',
    'filter.searchHint': 'task, key, spec, agent, run',
    'filter.repo': 'Repo',
    'filter.outcome': 'Outcome',
    'filter.mode': 'Mode',
    'filter.runtime': 'Runtime',
    'filter.workMin': 'Work \u2265',
    'filter.workMax': 'Work \u2264',
    'filter.all': 'all',
    'filter.reset': 'Reset',

    'col.task': 'Task',
    'col.taskNum': '#',
    'col.repo': 'Repo',
    'col.outcome': 'Outcome',
    'col.mode': 'Mode',
    'col.runtime': 'Runtime',
    'col.attempts': 'Att',
    'col.continuations': 'Cont',
    'col.gateRounds': 'Gates',
    'col.fixRounds': 'Fixes',
    'col.cost': 'Cost, \u20bd',
    'col.workMax': 'Work max',
    'col.toGate': '\u2192Gate',
    'col.total': 'Total',
    'col.verdict': 'Verdict',
    'col.created': 'Created',

    'panel.aria': 'Task detail',
    'panel.close': 'Close',
    'panel.noViolation': 'No rule violation recorded for this task.',
    'panel.breaks': 'Breaks: {kinds}',
    'panel.caption': 'Values are exactly what the ledger stores; an empty value is missing, not zero.',
    'panel.tzUnknown': 'timezone unknown',
    'panel.overCap': 'over the credit cap',

    'group.identity': 'Identity',
    'group.rounds': 'Rounds',
    'group.time': 'Time, min',
    'group.cost': 'Money, \u20bd',
    'group.runtime': 'Run',

    'field.key': 'key',
    'field.repo': 'repo',
    'field.task': 'task',
    'field.taskNum': 'number',
    'field.spec': 'spec',
    'field.base': 'base branch',
    'field.baseCommit': 'base commit',
    'field.mergeHead': 'merge head',
    'field.runId': 'run',
    'field.parent': 'parent',
    'field.outcome': 'outcome',
    'field.mode': 'mode',
    'field.attempts': 'attempts',
    'field.continuations': 'continuations',
    'field.workFailed': 'work failed',
    'field.workWithExit': 'work with exit',
    'field.gateRounds': 'gate rounds',
    'field.fixRounds': 'fix rounds',
    'field.deepGates': 'deep gates',
    'field.finalVerdict': 'final verdict',
    'field.minutesToFirstGate': 'to first gate',
    'field.minutesTotal': 'total',
    'field.workMinutesSum': 'work sum',
    'field.workMinutesMax': 'work max',
    'field.tzUnknown': 'timezone unknown',
    'field.credits': 'total',
    'field.creditsWork': 'work',
    'field.creditsGate': 'gate',
    'field.creditCap': 'cap',
    'field.overCap': 'over cap',
    'field.creditsTitle': 'credits in rubles, as the ledger stores them',
    'field.tokens': 'tokens',
    'field.tokensNotRecorded': 'not recorded \u2014 the ledger has no token field',
    'field.tokensNote': 'the ledger records money, not tokens',
    'field.missing': 'missing (null) - not zero',
    'field.runtime': 'runtime',
    'field.model': 'model',
    'field.agent': 'agent',
    'field.effort': 'effort',
    'field.createdAt': 'created',

    'rules.title': 'Rule registry',
    'rules.caption': 'Before \u2192 after comes from the latest review. The dashboard never changes a rule.',
    'rules.count': '{n} rules \u00b7 {by}',
    'rules.tailDecisions': ' \u00b7 decisions from {date}',
    'rules.tailNone': ' \u00b7 no review yet',
    'rules.empty': 'The rule registry is empty.',
    'rules.colRule': 'Rule',
    'rules.colStatus': 'Status',
    'rules.colMetric': 'Metric',
    'rules.colBeforeAfter': 'Before \u2192 after',
    'rules.colVerdict': 'Verdict',
    'rules.colCost': 'Cost/task',
    'rules.colWhere': 'Where & thresholds',
    'rules.colRevert': 'Revert',
    'rules.foot': 'A revert deletes the marked block in AGENTS.md: run the command on a red row and the block disappears.',
    'rules.inLedger': '{n} in ledger',
    'rules.fromLedgerNa': 'n/a from ledger',

    'evals.title': 'Eval matrix',
    'evals.caption': 'Rows are tasks, columns are runs in chronological order. A pass followed by a fail is a regression.',
    'evals.meta': '{runs} runs \u00b7 {rows} rows \u00b7 {tasks} tasks \u00b7 {reg}',
    'evals.noRegressions': 'no regressions',
    'evals.noRuns': 'no runs',
    'evals.regressions': '{n} regression(s)',
    'evals.passRate': '{n}% pass',
    'evals.emptyTitle': 'No eval runs recorded',
    'evals.emptyBody': 'The loop needs a baseline before it can show a regression. Until {file} holds two runs of the same task, the matrix stays empty by design \u2014 an empty state, not a failure.',
    'evals.emptyStep': 'Record one run from the lab, in one task, with the result written back:',
    'evals.emptyFoot': 'Then run -Control to prove the check still separates a reference solution from the untouched fixture.',
    'evals.regressionsHead': 'Regressions',
    'evals.colTask': 'Task',
    'evals.colRun': 'Run',
    'evals.colMinutes': 'Minutes',
    'evals.colCredits': 'Credits',
    'evals.legendPass': 'pass',
    'evals.legendFail': 'fail',
    'evals.legendRegression': 'regression (pass \u2192 fail on the same task)',
    'evals.cellTitle': '{task} @ {run}: {result}, {minutes}{credits}{regression}',
    'evals.minutesMissing': 'minutes missing',
    'evals.regressionNote': ' \u2014 regression (pass then fail)',

    'review.latest': 'Latest review \u2014 {date}',
    'review.undated': 'undated',
    'review.emptyTitle': 'No review file yet',
    'review.emptyBody': 'A review compares the rule registry with the ledger and writes keep / revert decisions with numbers behind them. The dashboard only renders that output; it never writes one.',
    'review.emptyFoot': 'The file lands in {dir} as JSON plus markdown.',
    'review.historyLine': 'Review history: {line}',
    'review.historyCaption': 'History numbers as written by the review. The Overview recomputes the same metrics from the ledger, so a difference after new rows land is expected.',
    'review.evalsAtReview': 'Evals at review time: {runs} run(s), {rows} row(s). Live now: {liveRuns} run(s), {liveRows} row(s).',
    'review.statMerged': 'Merged',
    'review.statWorkP90': 'Work p90',
    'review.statFix': 'Fix-round share',
    'review.statViol': 'Violations',
    'review.propose': 'Propose',
    'review.decide': 'Decide',
    'review.revert': 'Revert',
    'review.regressions': 'Regressions',
    'review.actions': 'Next actions',
    'review.nothingUncovered': 'Nothing uncovered \u2014 every recurring violation has a rule, or there are no violations.',
    'review.noDecisions': 'No decisions in this review.',
    'review.nothingToRevert': 'Nothing to revert.',
    'review.noRegressions': 'No eval regressions recorded.',
    'review.derived': 'derived from the registry and the ledger',
    'review.fromMarkdown': 'from the review markdown',
    'review.occurrences': '{n} occurrence(s)',
    'review.colRule': 'Rule',
    'review.colStatus': 'Status',
    'review.colBeforeAfter': 'Before \u2192 after',
    'review.colVerdict': 'Verdict',
    'review.colNAfter': 'n after',
    'review.colReason': 'Reason',
    'review.moreFiles': '{n} review files present; this is the newest ({date}).',

    'action.legacy': '{n} legacy rule(s) are in force without a probe: set watch_from and evidence, or demote them to memory.',
    'action.proposed': '{n} proposed rule(s) await a lab probe and an adoption date.',
    'action.noActive': 'No rule is active yet. One rule per cycle: fix its thresholds in the registry before the probe.',
    'action.noEvals': 'No eval baseline. Record one lab run with -Live -Record, then prove the check with -Control.',
    'action.workRed': 'Work p90 is {value} min against a 30 min limit: split the next task before dispatch instead of extending the box.',
    'action.fixRed': 'Fix-round share is {value}% against a 10% limit: the brief or the contract is incomplete, not the worker.',

    'unit.min': 'min',
    'unit.rub': '\u20bd',
    'bool.yes': 'yes',
    'bool.no': 'no',
  },

  ru: {
    'app.title': 'Дашборд харнесса',
    'app.loading': 'загрузка\u2026',
    'app.refresh': 'Обновить',
    'app.lang': 'Язык интерфейса',
    'app.views': 'Разделы',
    'app.generated': 'обновлено {time}Z',
    'app.sources': 'строк ledger: {ledger} \u00b7 правил: {rules} \u00b7 отчётов: {reviews} \u00b7 прогоны: {evals}',
    'app.evalsPresent': 'есть',
    'app.evalsMissing': 'нет (пусто)',
    'app.loadError': 'Не удалось загрузить /api/state: {msg}',
    'app.warnBanner': 'Предупреждения источников ({n}): {head}{more}',
    'app.more': '\u2026 ещё {n}',
    'app.dot.ok': 'сервер отвечает',
    'app.dot.error': 'запрос не прошёл',
    'app.dot.loading': 'загрузка',
    'app.dot.unknown': 'неизвестно',
    'app.copy': 'копировать',
    'app.copied': 'скопировано',
    'app.selected': 'выделено',

    'tab.overview': 'Обзор',
    'tab.tasks': 'Задачи',
    'tab.rules': 'Правила',
    'tab.evals': 'Прогоны',
    'tab.review': 'Отчёт',

    'status.red': 'выше лимита',
    'status.yellow': 'на грани',
    'status.green': 'в норме',
    'status.unknown': 'нет данных',
    'status.neutral': 'без лимита',
    'status.none': 'нет',

    'overview.verdict': 'Вердикт',
    'verdict.red': 'деградация: лимит превышен',
    'verdict.yellow': 'на грани: близко к лимиту или мало замеров',
    'verdict.green': 'здорово: все измеренные лимиты в норме',
    'verdict.unknown': 'данных пока нет',
    'legend.red': 'выше лимита',
    'legend.yellow': 'близко к лимиту или меньше 5 замеров',
    'legend.green': 'в норме',

    'overview.merged': 'Слито задач',
    'overview.mergedSub': 'строк {rows} \u00b7 в работе {active} \u00b7 закрыто {closed}',
    'overview.mergedTitle': 'Строки с outcome=merged в ledger',
    'overview.workP90': 'Работа, p90',
    'overview.workSub': 'лимит {limit} мин \u00b7 замеров {n} \u00b7 пусто {missing}',
    'overview.workTitle': '90-й перцентиль времени работы над задачей. Пустое значение неизвестно, а не ноль.',
    'overview.fixShare': 'Доля переделок',
    'overview.fixSub': '{withFix} из {merged} слитых потребовали ещё раунд \u00b7 лимит {limit}%',
    'overview.fixTitle': 'Слитые задачи, вернувшиеся после вердикта, делённые на все слитые',
    'overview.violations': 'Нарушения',
    'overview.violTitle': 'Сумма нарушений, которые ledger умеет считать',
    'overview.cost': 'Стоимость',
    'overview.costSub': 'задач с ценой {n} \u00b7 в среднем {avg} на слитую',
    'overview.costTitle': 'Сумма credits в рублях. Токены ledger не записывает, поэтому их здесь нет.',

    'chart.tasksTitle': 'Слито задач против задач с переделкой',
    'chart.grain': 'Шаг графика',
    'chart.weekly': 'Недели',
    'chart.daily': 'Дни',
    'chart.aria': 'Слитые задачи и задачи с переделкой по интервалам: {grain}',
    'chart.legendMerged': 'слито',
    'chart.legendFix': 'с переделкой',
    'chart.mergedTip': '{key}: слито {n}',
    'chart.fixTip': '{key}: с переделкой {n}',
    'chart.trimmed': 'показано {shown} из {total} интервалов, пустые края скрыты',
    'chart.buckets': 'интервалов {n}',
    'chart.noDated': 'нет строк с датой',
    'chart.caption': '{grain} \u00b7 {window} \u00b7 {span} \u00b7 слито {merged}, с переделкой {fix} (задача может быть в обоих)',

    'viol.title': 'Нарушения по правилам',
    'viol.total': 'всего {n}',
    'viol.caption': 'Счёт идёт по ledger, а не по файлу отчёта.',
    'viol.none': 'нарушений не записано',
    'viol.noRegistry': 'правила не загружены',
    'viol.aria': 'Нарушения по правилам',
    'viol.tip': '{kind}: задач {n} \u00b7 {ownership}',
    'viol.ownerRule': 'правило {ids}',
    'viol.ownerNone': 'этим нарушением никто не владеет',
    'viol.nA': 'нет',

    'tasks.title': 'Задачи',
    'tasks.columns': 'Колонки',
    'tasks.compact': 'Кратко',
    'tasks.full': 'Все поля',
    'tasks.caption': 'Клик по строке — все поля. Прочерк значит «не записано», а не ноль.',
    'tasks.count': 'строк {shown} из {total} \u00b7 с нарушением {violating}',
    'tasks.empty': 'Под эти фильтры не подходит ни одна задача.',
    'tasks.sortBy': 'сортировать по «{label}»',

    'filter.search': 'Поиск',
    'filter.searchHint': 'задача, ключ, спека, агент, прогон',
    'filter.repo': 'Репозиторий',
    'filter.outcome': 'Итог',
    'filter.mode': 'Режим',
    'filter.runtime': 'Среда',
    'filter.workMin': 'Работа \u2265',
    'filter.workMax': 'Работа \u2264',
    'filter.all': 'все',
    'filter.reset': 'Сбросить',

    'col.task': 'Задача',
    'col.taskNum': '№',
    'col.repo': 'Репо',
    'col.outcome': 'Итог',
    'col.mode': 'Режим',
    'col.runtime': 'Среда',
    'col.attempts': 'Поп',
    'col.continuations': 'Прод',
    'col.gateRounds': 'Ревью',
    'col.fixRounds': 'Переделки',
    'col.cost': 'Цена, \u20bd',
    'col.workMax': 'Работа макс',
    'col.toGate': '\u2192Ревью',
    'col.total': 'Всего',
    'col.verdict': 'Вердикт',
    'col.created': 'Создана',

    'panel.aria': 'Детали задачи',
    'panel.close': 'Закрыть',
    'panel.noViolation': 'Нарушений у этой задачи нет.',
    'panel.breaks': 'Нарушает: {kinds}',
    'panel.caption': 'Значения ровно такие, как в ledger. Пустое значит «не записано», а не ноль.',
    'panel.tzUnknown': 'таймзона неизвестна',
    'panel.overCap': 'выше потолка кредитов',

    'group.identity': 'Что это',
    'group.rounds': 'Раунды',
    'group.time': 'Время, мин',
    'group.cost': 'Деньги, \u20bd',
    'group.runtime': 'Запуск',

    'field.key': 'ключ',
    'field.repo': 'репозиторий',
    'field.task': 'задача',
    'field.taskNum': 'номер',
    'field.spec': 'спека',
    'field.base': 'базовая ветка',
    'field.baseCommit': 'базовый коммит',
    'field.mergeHead': 'коммит слияния',
    'field.runId': 'прогон',
    'field.parent': 'родитель',
    'field.outcome': 'итог',
    'field.mode': 'режим',
    'field.attempts': 'попытки',
    'field.continuations': 'продолжения',
    'field.workFailed': 'сбоев работы',
    'field.workWithExit': 'работ с кодом выхода',
    'field.gateRounds': 'раундов ревью',
    'field.fixRounds': 'переделок',
    'field.deepGates': 'глубоких ревью',
    'field.finalVerdict': 'итоговый вердикт',
    'field.minutesToFirstGate': 'до первого ревью',
    'field.minutesTotal': 'всего',
    'field.workMinutesSum': 'работа, сумма',
    'field.workMinutesMax': 'работа, макс',
    'field.tzUnknown': 'таймзона неизвестна',
    'field.credits': 'итого',
    'field.creditsWork': 'работа',
    'field.creditsGate': 'ревью',
    'field.creditCap': 'потолок',
    'field.overCap': 'выше потолка',
    'field.creditsTitle': 'credits в рублях, как их хранит ledger',
    'field.tokens': 'токены',
    'field.tokensNotRecorded': 'не записываются \u2014 в ledger нет поля токенов',
    'field.tokensNote': 'ledger хранит деньги, а не токены',
    'field.missing': 'не записано (null), а не ноль',
    'field.runtime': 'среда',
    'field.model': 'модель',
    'field.agent': 'агент',
    'field.effort': 'усилие',
    'field.createdAt': 'создана',

    'rules.title': 'Реестр правил',
    'rules.caption': 'Было \u2192 стало — из последнего отчёта. Дашборд правила не меняет.',
    'rules.count': 'правил {n} \u00b7 {by}',
    'rules.tailDecisions': ' \u00b7 решения от {date}',
    'rules.tailNone': ' \u00b7 отчёта ещё нет',
    'rules.empty': 'Реестр правил пуст.',
    'rules.colRule': 'Правило',
    'rules.colStatus': 'Статус',
    'rules.colMetric': 'Метрика',
    'rules.colBeforeAfter': 'Было \u2192 стало',
    'rules.colVerdict': 'Вердикт',
    'rules.colCost': 'Цена/задача',
    'rules.colWhere': 'Где и пороги',
    'rules.colRevert': 'Откат',
    'rules.foot': 'Откат удаляет помеченный блок в AGENTS.md: запустите команду в красной строке, и блок исчезнет.',
    'rules.inLedger': 'в ledger {n}',
    'rules.fromLedgerNa': 'ledger не считает',

    'evals.title': 'Матрица прогонов',
    'evals.caption': 'Строки — задачи, колонки — прогоны по времени. Успех, после которого провал, считается регрессией.',
    'evals.meta': 'прогонов {runs} \u00b7 строк {rows} \u00b7 задач {tasks} \u00b7 {reg}',
    'evals.noRegressions': 'регрессий нет',
    'evals.noRuns': 'прогонов нет',
    'evals.regressions': 'регрессий {n}',
    'evals.passRate': 'успех {n}%',
    'evals.emptyTitle': 'Прогонов пока нет',
    'evals.emptyBody': 'Чтобы увидеть регрессию, нужен базовый прогон. Пока в {file} нет двух прогонов одной задачи, матрица пуста — так и задумано, это не ошибка.',
    'evals.emptyStep': 'Запишите один прогон в лаборатории, по одной задаче:',
    'evals.emptyFoot': 'Затем запустите -Control: он покажет, что проверка по-прежнему отличает эталон от нетронутой заготовки.',
    'evals.regressionsHead': 'Регрессии',
    'evals.colTask': 'Задача',
    'evals.colRun': 'Прогон',
    'evals.colMinutes': 'Минуты',
    'evals.colCredits': 'Кредиты',
    'evals.legendPass': 'успех',
    'evals.legendFail': 'провал',
    'evals.legendRegression': 'регрессия (успех \u2192 провал на той же задаче)',
    'evals.cellTitle': '{task} @ {run}: {result}, {minutes}{credits}{regression}',
    'evals.minutesMissing': 'минуты не записаны',
    'evals.regressionNote': ' \u2014 регрессия (успех, затем провал)',

    'review.latest': 'Последний отчёт \u2014 {date}',
    'review.undated': 'без даты',
    'review.emptyTitle': 'Отчёта пока нет',
    'review.emptyBody': 'Отчёт сравнивает реестр правил с ledger и выносит решения keep / revert, подкреплённые числами. Дашборд только показывает результат и ничего не пишет.',
    'review.emptyFoot': 'Файл появится в {dir} в виде JSON и markdown.',
    'review.historyLine': 'История отчёта: {line}',
    'review.historyCaption': 'Цифры истории — как их записал отчёт. Обзор пересчитывает те же метрики по ledger, поэтому после новых строк они расходятся.',
    'review.evalsAtReview': 'Прогоны на момент отчёта: {runs} \u00b7 строк {rows}. Сейчас: {liveRuns} \u00b7 строк {liveRows}.',
    'review.statMerged': 'Слито',
    'review.statWorkP90': 'Работа p90',
    'review.statFix': 'Доля переделок',
    'review.statViol': 'Нарушения',
    'review.propose': 'Предложить',
    'review.decide': 'Решить',
    'review.revert': 'Откатить',
    'review.regressions': 'Регрессии',
    'review.actions': 'Что делать',
    'review.nothingUncovered': 'Непокрытого нет: у каждого повторяющегося нарушения есть правило, либо нарушений нет.',
    'review.noDecisions': 'В этом отчёте решений нет.',
    'review.nothingToRevert': 'Откатывать нечего.',
    'review.noRegressions': 'Регрессий не записано.',
    'review.derived': 'выведено из реестра и ledger',
    'review.fromMarkdown': 'из markdown-отчёта',
    'review.occurrences': 'случаев {n}',
    'review.colRule': 'Правило',
    'review.colStatus': 'Статус',
    'review.colBeforeAfter': 'Было \u2192 стало',
    'review.colVerdict': 'Вердикт',
    'review.colNAfter': 'n после',
    'review.colReason': 'Причина',
    'review.moreFiles': 'Файлов отчётов {n}; показан самый свежий ({date}).',

    'action.legacy': 'Правил без проверки: {n}. Задайте watch_from и evidence либо понизьте их до памяти.',
    'action.proposed': 'Предложенных правил в ожидании проверки: {n}.',
    'action.noActive': 'Активных правил пока нет. Одно правило за цикл: сначала пороги в реестре, потом проверка.',
    'action.noEvals': 'Базового прогона нет. Сделайте один -Live -Record, затем проверьте сам тест через -Control.',
    'action.workRed': 'Работа p90 — {value} мин при лимите 30: дробите следующую задачу до запуска, а не растягивайте окно.',
    'action.fixRed': 'Доля переделок {value}% при лимите 10%: неполный бриф или контракт, а не плохой исполнитель.',

    'unit.min': 'мин',
    'unit.rub': '\u20bd',
    'bool.yes': 'да',
    'bool.no': 'нет',
  },
};

function t(key, vars) {
  const table = I18N[state.lang] || I18N.en;
  let text = table[key];
  if (text === undefined) text = I18N.en[key];
  if (text === undefined) text = key;
  if (!vars) return text;
  return text.replace(/\{(\w+)\}/g, (match, name) => (vars[name] === undefined ? match : String(vars[name])));
}

function fieldLabel(key) {
  return t(`field.${key}`);
}

/* Static markup carries data-i18n keys, so a language switch is one pass. */
function applyStaticLang() {
  document.documentElement.lang = state.lang;
  document.title = t('app.title');
  document.querySelectorAll('[data-i18n]').forEach((node) => {
    node.textContent = t(node.dataset.i18n);
  });
  document.querySelectorAll('[data-i18n-aria]').forEach((node) => {
    node.setAttribute('aria-label', t(node.dataset.i18nAria));
  });
  document.querySelectorAll('#lang-switch button').forEach((button) => {
    button.setAttribute('aria-pressed', String(button.dataset.lang === state.lang));
  });
  const panel = $('task-panel');
  if (panel) panel.setAttribute('aria-label', t('panel.aria'));
}

/* ------------------------------------------------------------------ */
/* formatting helpers                                                  */
/* ------------------------------------------------------------------ */

const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

function esc(value) {
  return String(value).replace(/[&<>"']/g, (ch) => ESCAPES[ch]);
}

const DASH = '\u2014';

function num(value, digits = 1) {
  if (value === null || value === undefined) return DASH;
  const n = Number(value);
  if (!Number.isFinite(n)) return DASH;
  return n.toFixed(digits);
}

function int(value) {
  if (value === null || value === undefined) return DASH;
  const n = Number(value);
  if (!Number.isFinite(n)) return DASH;
  return String(Math.round(n));
}

/* Money is what the ledger calls credits, and it is denominated in rubles.
   Small amounts keep a third digit: 0.43 and 0.47 are different tasks. */
function money(value) {
  if (value === null || value === undefined) return DASH;
  const n = Number(value);
  if (!Number.isFinite(n)) return DASH;
  const digits = Math.abs(n) < 1 && n !== 0 ? 3 : 2;
  return `${n.toFixed(digits)} ${t('unit.rub')}`;
}

function moneyCell(value) {
  if (value === null || value === undefined) return DASH;
  const n = Number(value);
  if (!Number.isFinite(n)) return DASH;
  return n.toFixed(Math.abs(n) < 1 && n !== 0 ? 3 : 2);
}

function cellClass(...parts) {
  return parts.filter(Boolean).join(' ');
}

function shortTime(isoValue) {
  if (!isoValue) return DASH;
  const text = String(isoValue);
  const match = text.match(/^(\d{4})-(\d{2})-(\d{2})T?(\d{2}:\d{2})?/);
  if (!match) return esc(text);
  return match[4] ? `${match[1]}-${match[2]}-${match[3]} ${match[4]}` : `${match[1]}-${match[2]}-${match[3]}`;
}

function chip(status, label, title) {
  return `<span class="chip chip-${esc(status || 'neutral')}"${title ? ` title="${esc(title)}"` : ''}>${esc(label)}</span>`;
}

function statusWord(status) {
  return t(`status.${status || 'unknown'}`);
}

/* A green chip on every card is noise: the left border already carries the
   status, so only a problem or a missing number gets a word. */
function statusChip(status, label, title) {
  if (status === 'green' || status === 'neutral') return '';
  return chip(status, label || statusWord(status), title);
}

function warnMark(kinds) {
  if (!kinds || !kinds.length) return '';
  const text = kinds.join(', ');
  return `<svg class="warn-mark" width="10" height="10" viewBox="0 0 10 10" role="img" aria-label="${esc(text)}" style="vertical-align:baseline;margin-left:4px"><title>${esc(text)}</title><path d="M5 1 L9.4 9 L0.6 9 Z" fill="#e35b5f"/></svg>`;
}

function codeBlock(command) {
  return `<div class="code-block"><code>${esc(command)}</code>` +
    `<button type="button" class="copy-btn" data-copy="${esc(command)}">${esc(t('app.copy'))}</button></div>`;
}

/* ------------------------------------------------------------------ */
/* boot                                                                */
/* ------------------------------------------------------------------ */

function init() {
  applyStaticLang();

  document.querySelectorAll('.tabs button').forEach((button) => {
    button.addEventListener('click', () => setView(button.dataset.view));
  });
  $('refresh').addEventListener('click', () => loadData());

  $('lang-switch').addEventListener('click', (event) => {
    const button = event.target.closest('button[data-lang]');
    if (button) setLang(button.dataset.lang);
  });

  $('chart-grain').addEventListener('click', (event) => {
    const button = event.target.closest('button[data-grain]');
    if (!button) return;
    state.grain = button.dataset.grain;
    document.querySelectorAll('#chart-grain button').forEach((item) => {
      item.classList.toggle('on', item.dataset.grain === state.grain);
    });
    if (state.data) renderChart();
  });

  $('task-density').addEventListener('click', (event) => {
    const button = event.target.closest('button[data-density]');
    if (button) setDensity(button.dataset.density);
  });

  $('task-table-wrap').addEventListener('click', (event) => {
    const header = event.target.closest('th[data-sort]');
    if (header) {
      const key = header.dataset.sort;
      if (state.sort.key === key) state.sort.dir *= -1;
      else state.sort = { key, dir: key === 'createdAtParsed' || header.dataset.type === 'num' ? -1 : 1 };
      renderTaskTable();
      return;
    }
    const row = event.target.closest('tr[data-key]');
    if (row) openTask(row.dataset.key);
  });
  $('task-table-wrap').addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    const row = event.target.closest('tr[data-key]');
    if (!row) return;
    event.preventDefault();
    openTask(row.dataset.key);
  });

  $('task-filters').addEventListener('input', onFilterInput);
  $('task-filters').addEventListener('change', onFilterInput);
  $('task-filters').addEventListener('click', (event) => {
    if (event.target.closest('[data-reset]')) {
      state.filters = { q: '', repo: '', outcome: '', mode: '', runtime: '', minMax: '', maxMax: '' };
      renderTasks();
    }
  });

  $('scrim').addEventListener('click', closeTask);
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') closeTask();
  });
  document.addEventListener('click', async (event) => {
    const button = event.target.closest('[data-copy]');
    if (!button) return;
    const text = button.getAttribute('data-copy') || '';
    try {
      await navigator.clipboard.writeText(text);
      flash(button, t('app.copied'));
    } catch (err) {
      const code = button.parentElement && button.parentElement.querySelector('code');
      if (code) {
        const range = document.createRange();
        range.selectNodeContents(code);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        flash(button, t('app.selected'));
      }
    }
  });

  let resizeTimer = null;
  window.addEventListener('resize', () => {
    if (!state.data) return;
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => { renderChart(); renderViolationChart(); }, 120);
  });

  syncDensityButtons();
  $('generated').textContent = t('app.loading');

  const initial = (location.hash || '').replace('#', '');
  const [initialView, ...rest] = initial.split('/');
  if (initialView === 'tasks' && rest.length) {
    state.pendingTask = decodeURIComponent(rest.join('/'));
  }
  setView(['overview', 'tasks', 'rules', 'evals', 'review'].includes(initialView) ? initialView : 'overview', false);
  loadData();
}

function setLang(lang) {
  if (lang !== 'ru' && lang !== 'en') return;
  if (lang === state.lang) return;
  state.lang = lang;
  writeStored(LANG_KEY, lang);
  applyStaticLang();
  if (state.data) renderAll();
  else $('generated').textContent = t('app.loading');
}

function setDensity(density) {
  if (density !== 'compact' && density !== 'full') return;
  if (density === state.density) return;
  state.density = density;
  writeStored(DENSITY_KEY, density);
  syncDensityButtons();
  if (state.data) renderTaskTable();
}

function syncDensityButtons() {
  document.querySelectorAll('#task-density button').forEach((button) => {
    button.classList.toggle('on', button.dataset.density === state.density);
    button.setAttribute('aria-pressed', String(button.dataset.density === state.density));
  });
}

function flash(button, text) {
  const original = button.textContent;
  button.textContent = text;
  setTimeout(() => { button.textContent = original; }, 1100);
}

function setView(view, push = true) {
  state.view = view;
  document.querySelectorAll('.tabs button').forEach((button) => {
    button.setAttribute('aria-selected', String(button.dataset.view === view));
  });
  document.querySelectorAll('.view').forEach((section) => {
    section.hidden = section.id !== `view-${view}`;
  });
  if (view !== 'tasks') hidePanel();
  if (push) history.replaceState(null, '', `#${view}`);
  if (view === 'overview' && state.data) {
    renderChart();
    renderViolationChart();
  }
}

async function loadData() {
  if (state.loading) return;
  state.loading = true;
  setStatusDot('loading');
  try {
    const response = await fetch('/api/state', { cache: 'no-store' });
    const body = await response.json();
    if (!response.ok) throw new Error(body.error || `HTTP ${response.status}`);
    state.data = body;
    hideBanner('error-banner');
    setStatusDot('ok');
    renderAll();
  } catch (error) {
    setStatusDot('error');
    showBanner('error-banner', t('app.loadError', { msg: error.message }));
  } finally {
    state.loading = false;
  }
}

function setStatusDot(status) {
  const dot = $('status-dot');
  dot.dataset.status = status;
  dot.title = t(`app.dot.${status}`) || status;
}

function showBanner(id, text) {
  const banner = $(id);
  banner.textContent = text;
  banner.hidden = false;
}

function hideBanner(id) {
  $(id).hidden = true;
}

/* ------------------------------------------------------------------ */
/* render orchestration                                                */
/* ------------------------------------------------------------------ */

function renderAll() {
  const data = state.data;
  $('generated').textContent = t('app.generated', { time: shortTime(data.generatedAt) });
  const sources = data.sources || {};
  const hint = $('source-hint');
  hint.textContent = t('app.sources', {
    ledger: data.ledger.length,
    rules: data.rules.length,
    reviews: data.reviews.length,
    evals: sources.evalsPresent ? t('app.evalsPresent') : t('app.evalsMissing'),
  });
  hint.title = sources.ledger || '';

  if (data.warnings && data.warnings.length) {
    const head = data.warnings.slice(0, 4).join('\n');
    const more = data.warnings.length > 4 ? `\n${t('app.more', { n: data.warnings.length - 4 })}` : '';
    showBanner('warn-banner', t('app.warnBanner', { n: data.warnings.length, head, more }));
  } else {
    hideBanner('warn-banner');
  }

  renderOverview();
  renderTasks();
  renderRules();
  renderEvals();
  renderReview();

  if (state.pendingTask) {
    const key = state.pendingTask;
    state.pendingTask = null;
    setView('tasks', false);
    if (data.ledger.some((row) => row.key === key)) openTask(key);
  } else if (state.selected) {
    /* A language or density change rebuilds the table; the open panel goes with it. */
    openTask(state.selected);
  }
}

/* ------------------------------------------------------------------ */
/* overview                                                            */
/* ------------------------------------------------------------------ */

function kpiCard(options) {
  return `<div class="kpi" data-status="${esc(options.status || 'neutral')}">
    <div class="kpi-head">
      <span class="kpi-label"${options.title ? ` title="${esc(options.title)}"` : ''}>${esc(options.label)}</span>
      ${statusChip(options.status || 'neutral', options.statusLabel, options.title)}
    </div>
    <div class="kpi-value">${options.value}${options.unit ? `<small>${esc(options.unit)}</small>` : ''}</div>
    <div class="kpi-sub">${options.sub || ''}</div>
  </div>`;
}

function renderOverview() {
  const s = state.data.summary;
  const counts = s.counts;
  const work = s.workP90;
  const fix = s.fixShare;
  const violations = s.violations;
  const credits = s.credits;

  const kinds = violations.byKind
    .filter((entry) => entry.count > 0)
    .sort((a, b) => b.count - a.count);
  const violationSub = kinds.length
    ? kinds.map((entry) => `${esc(entry.kind)} <span class="mono">${entry.count}</span>`).join(' \u00b7 ')
    : t('viol.none');

  const averageCost = counts.merged && credits.total !== null ? credits.total / counts.merged : null;

  const cards = [
    kpiCard({
      label: t('overview.merged'),
      value: int(counts.merged),
      status: 'neutral',
      sub: t('overview.mergedSub', { rows: counts.rows, active: counts.active, closed: counts.closed }),
      title: t('overview.mergedTitle'),
    }),
    kpiCard({
      label: t('overview.workP90'),
      value: num(work.value, 1),
      unit: t('unit.min'),
      status: work.status,
      sub: t('overview.workSub', { limit: num(work.limit, 0), n: work.n, missing: work.missing }),
      title: t('overview.workTitle'),
    }),
    kpiCard({
      label: t('overview.fixShare'),
      value: num(fix.value, 1),
      unit: '%',
      status: fix.status,
      sub: t('overview.fixSub', { withFix: fix.withFix, merged: fix.merged, limit: num(fix.limit, 0) }),
      title: t('overview.fixTitle'),
    }),
    kpiCard({
      label: t('overview.violations'),
      value: int(violations.total),
      status: violations.status,
      statusLabel: violations.total === 0 ? t('status.none') : statusWord(violations.status),
      sub: violationSub,
      title: t('overview.violTitle'),
    }),
    kpiCard({
      label: t('overview.cost'),
      value: num(credits.total, 2),
      unit: t('unit.rub'),
      status: 'neutral',
      sub: t('overview.costSub', { n: credits.tasksWithCredits, avg: money(averageCost) }),
      title: t('overview.costTitle'),
    }),
  ];
  $('kpis').innerHTML = cards.join('');

  const worst = [work.status, fix.status, violations.status].includes('red') ? 'red'
    : [work.status, fix.status, violations.status].includes('yellow') ? 'yellow' : 'green';
  $('verdict-line').innerHTML = chip(worst, t(`verdict.${worst}`));
  $('chip-legend').innerHTML = ['red', 'yellow', 'green'].map((status) =>
    `<span class="legend-item"><i class="swatch swatch-${status}"></i>${esc(t(`legend.${status}`))}</span>`).join('');

  renderChart();
  renderViolationChart();
}

/* ------------------------------------------------------------------ */
/* SVG charts                                                          */
/* ------------------------------------------------------------------ */

function svgEl(name, attrs, text) {
  const node = document.createElementNS(SVG_NS, name);
  if (attrs) {
    Object.keys(attrs).forEach((key) => node.setAttribute(key, attrs[key]));
  }
  if (text !== undefined) node.textContent = text;
  return node;
}

function niceStep(max) {
  const raw = Math.max(1, max) / 4;
  const power = Math.pow(10, Math.floor(Math.log10(raw)));
  const scaled = raw / power;
  const mult = scaled <= 1 ? 1 : scaled <= 2 ? 2 : scaled <= 5 ? 5 : 10;
  return Math.max(1, mult * power);
}

function hostWidth(host, fallback) {
  const width = host.clientWidth || fallback;
  return Math.max(280, width);
}

/* The summary always carries the full 12-week window. The chart trims leading
   and trailing empty buckets so a young ledger does not render as one bar in a
   field of nothing; the caption states how many buckets are shown. */
function visibleBuckets(buckets) {
  const first = buckets.findIndex((bucket) => bucket.total > 0);
  if (first === -1) return { buckets, from: 0, trimmed: false };
  let last = buckets.length - 1;
  while (last > 0 && buckets[last].total === 0) last -= 1;
  const from = Math.max(0, first - 1);
  const to = Math.min(buckets.length - 1, last + 1);
  return { buckets: buckets.slice(from, to + 1), from, trimmed: from > 0 || to < buckets.length - 1 };
}

function renderChart() {
  if (!state.data) return;
  const host = $('chart-tasks');
  host.innerHTML = '';
  const summary = state.data.summary;
  const allBuckets = state.grain === 'week' ? summary.weeks : summary.days;
  const windowed = visibleBuckets(allBuckets);
  const buckets = windowed.buckets;
  const grainLabel = state.grain === 'week' ? t('chart.weekly') : t('chart.daily');

  const W = hostWidth(host, 900);
  const M = { l: 34, r: 8, t: 10, b: 26 };
  const H = 216;
  const iw = W - M.l - M.r;
  const ih = H - M.t - M.b;
  const max = Math.max(1, ...buckets.map((b) => Math.max(b.merged, b.fix)));
  const step = niceStep(max);
  const yMax = step * Math.ceil(max / step);
  const y = (value) => M.t + ih - (value / yMax) * ih;

  const svg = svgEl('svg', {
    viewBox: `0 0 ${W} ${H}`, width: W, height: H,
    preserveAspectRatio: 'xMidYMid meet', role: 'img',
    'aria-label': t('chart.aria', { grain: grainLabel }),
  });

  for (let value = 0; value <= yMax + 1e-9; value += step) {
    const yy = y(value);
    svg.appendChild(svgEl('line', {
      class: value === 0 ? 'axis-line' : 'grid-line',
      x1: M.l, x2: W - M.r, y1: yy, y2: yy,
    }));
    svg.appendChild(svgEl('text', { x: M.l - 6, y: yy + 3.5, 'text-anchor': 'end' }, String(Math.round(value))));
  }

  const groupWidth = iw / buckets.length;
  const barWidth = Math.max(3, Math.min(16, groupWidth * 0.3));
  const gap = 1.5;

  buckets.forEach((bucket, index) => {
    const center = M.l + index * groupWidth + groupWidth / 2;
    const mergedX = center - barWidth - gap / 2;
    const fixX = center + gap / 2;

    if (bucket.merged === 0 && bucket.fix === 0) {
      svg.appendChild(svgEl('rect', {
        class: 'bar-empty', x: center - barWidth - gap / 2, y: M.t + ih - 1.5,
        width: barWidth * 2 + gap, height: 1.5, rx: 1,
      }));
    }
    const mergedHeight = Math.max(bucket.merged > 0 ? 1.5 : 0, (bucket.merged / yMax) * ih);
    if (mergedHeight > 0) {
      const rect = svgEl('rect', {
        class: 'bar-merged', x: mergedX, y: y(bucket.merged),
        width: barWidth, height: mergedHeight, rx: 1,
      });
      rect.appendChild(svgEl('title', {}, t('chart.mergedTip', { key: bucket.key, n: bucket.merged })));
      svg.appendChild(rect);
    }
    const fixHeight = Math.max(bucket.fix > 0 ? 1.5 : 0, (bucket.fix / yMax) * ih);
    if (fixHeight > 0) {
      const rect = svgEl('rect', {
        class: 'bar-fix', x: fixX, y: y(bucket.fix),
        width: barWidth, height: fixHeight, rx: 1,
      });
      rect.appendChild(svgEl('title', {}, t('chart.fixTip', { key: bucket.key, n: bucket.fix })));
      svg.appendChild(rect);
    }
    svg.appendChild(svgEl('text', {
      x: center, y: H - 8, 'text-anchor': 'middle', class: 'label',
    }, bucket.key));
  });

  host.appendChild(svg);

  $('chart-legend').innerHTML =
    `<span><i class="swatch swatch-merged"></i>${esc(t('chart.legendMerged'))}</span>` +
    `<span><i class="swatch swatch-fix"></i>${esc(t('chart.legendFix'))}</span>`;

  const withData = buckets.filter((bucket) => bucket.total > 0);
  const mergedSum = buckets.reduce((acc, bucket) => acc + bucket.merged, 0);
  const fixSum = buckets.reduce((acc, bucket) => acc + bucket.fix, 0);
  const span = withData.length
    ? `${withData[0].start} \u2192 ${withData[withData.length - 1].end || withData[withData.length - 1].start}`
    : t('chart.noDated');
  const windowNote = windowed.trimmed
    ? t('chart.trimmed', { shown: buckets.length, total: allBuckets.length })
    : t('chart.buckets', { n: buckets.length });
  $('chart-caption').innerHTML = esc(t('chart.caption', {
    grain: grainLabel,
    window: windowNote,
    span,
    merged: mergedSum,
    fix: fixSum,
  }));
}

function renderViolationChart() {
  if (!state.data) return;
  const host = $('chart-violations');
  host.innerHTML = '';
  const violations = state.data.summary.violations;

  const entries = [...violations.byKind].sort((a, b) => {
    if (a.computable !== b.computable) return a.computable ? -1 : 1;
    if (a.registered !== b.registered) return a.registered ? -1 : 1;
    return b.count - a.count;
  });

  $('viol-total').textContent = t('viol.total', { n: violations.total });

  const W = hostWidth(host, 460);
  const rowHeight = 27;
  const M = { l: Math.min(196, Math.max(120, W * 0.42)), r: 46, t: 4, b: 4 };
  const H = M.t + M.b + Math.max(1, entries.length) * rowHeight;
  const barSpace = Math.max(40, W - M.l - M.r);
  const max = Math.max(1, ...entries.map((entry) => entry.count));

  const svg = svgEl('svg', {
    viewBox: `0 0 ${W} ${H}`, width: W, height: H,
    preserveAspectRatio: 'xMidYMid meet', role: 'img', 'aria-label': t('viol.aria'),
  });

  if (!entries.length) {
    svg.appendChild(svgEl('text', { x: W / 2, y: H / 2, 'text-anchor': 'middle' }, t('viol.noRegistry')));
    host.appendChild(svg);
    return;
  }

  entries.forEach((entry, index) => {
    const rowY = M.t + index * rowHeight;
    const barY = rowY + 7;
    const barH = 12;
    const width = entry.computable ? Math.max(entry.count > 0 ? 2 : 0, (entry.count / max) * barSpace) : 0;

    svg.appendChild(svgEl('text', {
      x: 2, y: rowY + 16, class: 'label',
    }, entry.kind.length > 30 ? entry.kind.slice(0, 29) + '\u2026' : entry.kind));

    if (!entry.computable) {
      svg.appendChild(svgEl('rect', {
        class: 'bar-track', x: M.l, y: barY, width: barSpace, height: barH, rx: 2,
        fill: 'none', stroke: '#2b3a49', 'stroke-dasharray': '3 3',
      }));
      svg.appendChild(svgEl('text', {
        x: W - 4, y: rowY + 16, 'text-anchor': 'end', class: 'value dim',
      }, t('viol.nA')));
      return;
    }

    svg.appendChild(svgEl('rect', {
      class: 'bar-track', x: M.l, y: barY, width: barSpace, height: barH, rx: 2,
    }));

    const rect = svgEl('rect', {
      x: M.l,
      y: barY,
      width,
      height: barH,
      rx: 2,
      class: 'bar-viol' + (entry.registered ? '' : ' unregistered'),
    });
    const ownership = entry.ruleIds.length
      ? t('viol.ownerRule', { ids: entry.ruleIds.join(', ') })
      : t('viol.ownerNone');
    rect.appendChild(svgEl('title', {}, t('viol.tip', { kind: entry.kind, n: entry.count, ownership })));
    svg.appendChild(rect);

    svg.appendChild(svgEl('text', {
      x: W - 4, y: rowY + 16, 'text-anchor': 'end', class: 'value',
    }, String(entry.count)));
  });

  host.appendChild(svg);
}

/* ------------------------------------------------------------------ */
/* tasks                                                               */
/* ------------------------------------------------------------------ */

function costTitle(row) {
  const parts = [];
  if (row.creditsWork !== null && row.creditsWork !== undefined) {
    parts.push(`${fieldLabel('creditsWork')} ${money(row.creditsWork)}`);
  }
  if (row.creditsGate !== null && row.creditsGate !== undefined) {
    parts.push(`${fieldLabel('creditsGate')} ${money(row.creditsGate)}`);
  }
  return parts.length ? parts.join(' \u00b7 ') : t('field.creditsTitle');
}

/* Compact is the default: nine columns a human can scan. The rest of the
   ledger is one click away under "All fields", and every field is in the panel. */
const TASK_COLUMNS = [
  { key: 'task', label: 'col.task', type: 'text', compact: true,
    cell: (row) => `<td class="strong">${esc(row.task)}${warnMark(row.violationKinds)}</td>` },
  { key: 'taskNum', label: 'col.taskNum', type: 'text',
    cell: (row) => `<td class="mono dim">${esc(row.taskNum || DASH)}</td>` },
  { key: 'repo', label: 'col.repo', type: 'text', compact: true,
    cell: (row) => `<td class="dim">${esc(row.repo)}</td>` },
  { key: 'outcome', label: 'col.outcome', type: 'text', compact: true,
    cell: (row) => `<td>${outcomeBadge(row.outcome)}</td>` },
  { key: 'mode', label: 'col.mode', type: 'text',
    cell: (row) => `<td class="dim">${esc(row.mode || DASH)}</td>` },
  { key: 'runtime', label: 'col.runtime', type: 'text',
    cell: (row) => `<td class="dim">${esc(row.runtime || DASH)}</td>` },
  { key: 'attempts', label: 'col.attempts', type: 'num',
    cell: (row) => `<td class="num">${int(row.attempts)}</td>` },
  { key: 'continuations', label: 'col.continuations', type: 'num',
    cell: (row) => `<td class="${cellClass('num', (row.continuations || 0) > 0 ? 'viol' : '')}">${int(row.continuations)}</td>` },
  { key: 'gateRounds', label: 'col.gateRounds', type: 'num',
    cell: (row) => `<td class="num">${int(row.gateRounds)}</td>` },
  { key: 'credits', label: 'col.cost', type: 'num', compact: true,
    cell: (row) => `<td class="${cellClass('num', row.credits === null ? 'dim' : '')}" title="${esc(costTitle(row))}">${moneyCell(row.credits)}</td>` },
  { key: 'workMinutesMax', label: 'col.workMax', type: 'num', compact: true,
    cell: (row) => `<td class="${cellClass('num', (row.workMinutesMax || 0) > 30 ? 'viol' : '')}">${num(row.workMinutesMax, 1)}</td>` },
  { key: 'minutesToFirstGate', label: 'col.toGate', type: 'num', compact: true,
    cell: (row) => `<td class="${cellClass('num', (row.minutesToFirstGate || 0) > 90 ? 'viol' : '')}">${num(row.minutesToFirstGate, 1)}</td>` },
  { key: 'fixRounds', label: 'col.fixRounds', type: 'num', compact: true,
    cell: (row) => `<td class="num">${int(row.fixRounds)}</td>` },
  { key: 'minutesTotal', label: 'col.total', type: 'num',
    cell: (row) => `<td class="num">${num(row.minutesTotal, 1)}</td>` },
  { key: 'finalVerdict', label: 'col.verdict', type: 'text', compact: true,
    cell: (row) => `<td>${verdictText(row.finalVerdict)}</td>` },
  { key: 'createdAtParsed', label: 'col.created', type: 'text', compact: true,
    cell: (row) => `<td class="mono dim">${shortTime(row.createdAtParsed)}</td>` },
];

function visibleColumns() {
  return state.density === 'full' ? TASK_COLUMNS : TASK_COLUMNS.filter((column) => column.compact);
}

function outcomeBadge(outcome) {
  const status = { merged: 'green', closed: 'neutral', active: 'blue', open: 'yellow' }[outcome] || 'neutral';
  return `<span class="chip chip-${status}">${esc(outcome || 'unknown')}</span>`;
}

function verdictText(verdict) {
  if (!verdict) return `<span class="dim">${DASH}</span>`;
  const status = verdict === 'APPROVED' ? 'green' : verdict === 'CHANGES REQUESTED' ? 'red' : 'neutral';
  return `<span class="chip chip-${status}">${esc(verdict)}</span>`;
}

function filteredRows() {
  const f = state.filters;
  const query = f.q.trim().toLowerCase();
  const minMax = f.minMax === '' ? null : Number(f.minMax);
  const maxMax = f.maxMax === '' ? null : Number(f.maxMax);
  return state.data.ledger.filter((row) => {
    if (f.repo && row.repo !== f.repo) return false;
    if (f.outcome && row.outcome !== f.outcome) return false;
    if (f.mode && row.mode !== f.mode) return false;
    if (f.runtime && row.runtime !== f.runtime) return false;
    if (minMax !== null && !(row.workMinutesMax !== null && row.workMinutesMax >= minMax)) return false;
    if (maxMax !== null && !(row.workMinutesMax !== null && row.workMinutesMax <= maxMax)) return false;
    if (query) {
      const haystack = [row.key, row.task, row.taskNum, row.spec, row.agent, row.model, row.runId, row.parent]
        .filter(Boolean).join(' ').toLowerCase();
      if (!haystack.includes(query)) return false;
    }
    return true;
  });
}

function sortRows(rows) {
  const { key, dir } = state.sort;
  return [...rows].sort((a, b) => {
    const av = a[key];
    const bv = b[key];
    const aMissing = av === null || av === undefined || av === '';
    const bMissing = bv === null || bv === undefined || bv === '';
    if (aMissing && bMissing) return 0;
    if (aMissing) return 1;
    if (bMissing) return -1;
    if (typeof av === 'number' && typeof bv === 'number') return (av - bv) * dir;
    return String(av).localeCompare(String(bv), undefined, { numeric: true }) * dir;
  });
}

function uniqueValues(key) {
  return [...new Set(state.data.ledger.map((row) => row[key]).filter((value) => value !== null && value !== ''))].sort();
}

function selectField(name, label, values) {
  const current = state.filters[name];
  return `<div class="field"><label for="f-${name}">${esc(label)}</label>
    <select id="f-${name}" data-filter="${name}">
      <option value="">${esc(t('filter.all'))}</option>
      ${values.map((value) => `<option value="${esc(value)}"${value === current ? ' selected' : ''}>${esc(value)}</option>`).join('')}
    </select></div>`;
}

function onFilterInput(event) {
  const input = event.target.closest('[data-filter]');
  if (!input) return;
  state.filters[input.dataset.filter] = input.value;
  renderTaskTable();
}

function renderTasks() {
  if (!state.data) return;
  renderTaskFilters();
  renderTaskTable();
}

function renderTaskFilters() {
  const repoValues = uniqueValues('repo');
  const outcomeValues = uniqueValues('outcome');
  const modeValues = uniqueValues('mode');
  const runtimeValues = uniqueValues('runtime');
  /* A select with no values is a dead control; the ledger simply has no such field filled. */
  $('task-filters').innerHTML = [
    `<div class="field grow"><label for="f-q">${esc(t('filter.search'))}</label><input id="f-q" data-filter="q" type="search" placeholder="${esc(t('filter.searchHint'))}" value="${esc(state.filters.q)}"></div>`,
    repoValues.length > 1 ? selectField('repo', t('filter.repo'), repoValues) : '',
    outcomeValues.length > 1 ? selectField('outcome', t('filter.outcome'), outcomeValues) : '',
    modeValues.length ? selectField('mode', t('filter.mode'), modeValues) : '',
    runtimeValues.length > 1 ? selectField('runtime', t('filter.runtime'), runtimeValues) : '',
    `<div class="field"><label for="f-minMax">${esc(t('filter.workMin'))}</label><input id="f-minMax" data-filter="minMax" type="number" step="1" min="0" value="${esc(state.filters.minMax)}"></div>`,
    `<div class="field"><label for="f-maxMax">${esc(t('filter.workMax'))}</label><input id="f-maxMax" data-filter="maxMax" type="number" step="1" min="0" value="${esc(state.filters.maxMax)}"></div>`,
    `<button type="button" class="btn reset" data-reset>${esc(t('filter.reset'))}</button>`,
  ].join('');
}

function renderTaskTable() {
  const wrap = $('task-table-wrap');
  const columns = visibleColumns();
  const rows = sortRows(filteredRows());
  const total = state.data.ledger.length;
  const violating = rows.filter((row) => (row.violationKinds || []).length).length;
  $('task-count').innerHTML = t('tasks.count', {
    shown: `<span class="mono">${rows.length}</span>`,
    total,
    violating: `<span class="mono">${violating}</span>`,
  });

  const head = columns.map((column) => {
    const active = state.sort.key === column.key;
    const arrow = active ? `<span class="arrow">${state.sort.dir === 1 ? '\u25b2' : '\u25bc'}</span>` : '';
    const label = t(column.label);
    return `<th class="sortable ${column.type === 'num' ? 'num' : ''}" data-sort="${column.key}" data-type="${column.type}"
      title="${esc(t('tasks.sortBy', { label }))}">${esc(label)}${arrow}</th>`;
  }).join('');

  const body = rows.length
    ? rows.map((row) => {
      const cells = columns.map((column) => column.cell(row)).join('');
      const selected = state.selected === row.key ? ' selected' : '';
      return `<tr data-key="${esc(row.key)}" tabindex="0" class="${selected.trim()}">${cells}</tr>`;
    }).join('')
    : `<tr><td colspan="${columns.length}" class="empty-cell">${esc(t('tasks.empty'))}</td></tr>`;

  wrap.innerHTML = `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;

  if (state.selected) {
    const stillThere = rows.some((row) => row.key === state.selected);
    if (!stillThere) closeTask();
  }
}

/* ------------------------------------------------------------------ */
/* task side panel                                                     */
/* ------------------------------------------------------------------ */

const PANEL_GROUPS = [
  ['group.identity', ['key', 'repo', 'task', 'taskNum', 'spec', 'base', 'baseCommit', 'mergeHead', 'runId', 'parent', 'outcome', 'mode']],
  ['group.rounds', ['attempts', 'continuations', 'workFailed', 'workWithExit', 'gateRounds', 'fixRounds', 'deepGates', 'finalVerdict']],
  ['group.time', ['minutesToFirstGate', 'minutesTotal', 'workMinutesSum', 'workMinutesMax', 'tzUnknown']],
  ['group.cost', ['credits', 'creditsWork', 'creditsGate', 'creditCap', 'overCap', 'tokens']],
  ['group.runtime', ['runtime', 'model', 'agent', 'effort', 'createdAt']],
];

const MINUTE_KEYS = new Set(['minutesToFirstGate', 'minutesTotal', 'workMinutesSum', 'workMinutesMax']);
const CREDIT_KEYS = new Set(['credits', 'creditsWork', 'creditsGate', 'creditCap']);

function fieldViolation(key, row) {
  if (key === 'workMinutesMax') return (row.workMinutesMax || 0) > 30;
  if (key === 'continuations') return (row.continuations || 0) > 0;
  if (key === 'minutesToFirstGate') return (row.minutesToFirstGate || 0) > 90;
  return false;
}

function fieldValue(key, row) {
  if (key === 'tokens') {
    return { html: `<span class="dim">${esc(t('field.tokensNotRecorded'))}</span>`, missing: true, title: t('field.tokensNote') };
  }
  const value = row[key];
  if (value === null || value === undefined || value === '') {
    return { html: DASH, missing: true, title: t('field.missing') };
  }
  if (typeof value === 'boolean') return { html: value ? t('bool.yes') : t('bool.no') };
  if (MINUTE_KEYS.has(key)) return { html: `${num(value, 1)} ${t('unit.min')}` };
  if (CREDIT_KEYS.has(key)) return { html: money(value), title: t('field.creditsTitle') };
  if (key === 'createdAt' || key === 'createdAtParsed') return { html: shortTime(value) };
  if (key === 'outcome') return { html: outcomeBadge(value) };
  if (key === 'finalVerdict') return { html: verdictText(value) };
  return { html: esc(value) };
}

function openTask(key) {
  const row = state.data.ledger.find((item) => item.key === key);
  if (!row) return;
  state.selected = key;
  document.querySelectorAll('#task-table-wrap tr[data-key]').forEach((tr) => {
    tr.classList.toggle('selected', tr.dataset.key === key);
  });
  history.replaceState(null, '', `#tasks/${encodeURIComponent(key)}`);

  const panel = $('task-panel');
  const kinds = row.violationKinds || [];
  const chips = [
    outcomeBadge(row.outcome),
    ...kinds.map((kind) => chip('red', kind)),
    row.tzUnknown ? chip('yellow', t('panel.tzUnknown')) : '',
    row.overCap ? chip('red', t('panel.overCap')) : '',
  ].filter(Boolean).join('');

  const groups = PANEL_GROUPS.map(([titleKey, keys]) => {
    const rowsHtml = keys.map((fieldKey) => {
      const value = fieldValue(fieldKey, row);
      const violating = fieldViolation(fieldKey, row);
      const cls = ['v', value.missing ? 'missing' : '', violating ? 'viol' : ''].filter(Boolean).join(' ');
      return `<div class="k" title="${esc(fieldKey)}">${esc(fieldLabel(fieldKey))}</div>
        <div class="${cls}"${value.title ? ` title="${esc(value.title)}"` : ''}>${value.html}</div>`;
    }).join('');
    return `<h3 class="group">${esc(t(titleKey))}</h3><div class="kv">${rowsHtml}</div>`;
  }).join('');

  const violationNote = kinds.length
    ? `<p class="revert-note">${esc(t('panel.breaks', { kinds: kinds.join(', ') }))}</p>`
    : `<p class="caption">${esc(t('panel.noViolation'))}</p>`;

  panel.innerHTML = `
    <div class="panel-head">
      <h2>${esc(row.task)} <span class="mono dim">${esc(row.repo)}</span></h2>
      <button type="button" class="btn" id="panel-close">${esc(t('panel.close'))}</button>
    </div>
    <div class="chips">${chips}</div>
    ${violationNote}
    <p class="caption">${esc(t('panel.caption'))}</p>
    ${groups}`;

  panel.hidden = false;
  $('scrim').hidden = false;
  const close = $('panel-close');
  if (close) close.addEventListener('click', closeTask);
  panel.scrollTop = 0;
}

function hidePanel() {
  const panel = $('task-panel');
  if (panel.hidden) return;
  panel.hidden = true;
  $('scrim').hidden = true;
  state.selected = null;
  document.querySelectorAll('#task-table-wrap tr.selected').forEach((tr) => tr.classList.remove('selected'));
}

function closeTask() {
  if ($('task-panel').hidden) return;
  hidePanel();
  if (state.view === 'tasks') history.replaceState(null, '', '#tasks');
}

/* ------------------------------------------------------------------ */
/* rules                                                               */
/* ------------------------------------------------------------------ */

const VERDICT_CLASS = {
  keep: 'green',
  revert: 'red',
  gathering: 'blue',
  unmeasured: 'neutral',
  'awaiting-probe': 'yellow',
  unknown: 'neutral',
};

function ruleVerdict(rule, decision) {
  if (rule.status === 'reverted') return 'revert';
  if (decision && decision.verdict) return decision.verdict;
  if (rule.status === 'active') return 'gathering';
  if (rule.status === 'legacy') return 'unmeasured';
  if (rule.status === 'proposed') return 'awaiting-probe';
  return 'unknown';
}

function decisionFor(id) {
  const reviews = state.data.reviews;
  for (let index = reviews.length - 1; index >= 0; index -= 1) {
    const found = (reviews[index].decide || []).find((entry) => entry.id === id);
    if (found) return found;
  }
  return null;
}

function renderRules() {
  if (!state.data) return;
  const rules = state.data.rules;
  const counts = state.data.summary.violations.byRule;
  const byRule = new Map(counts.map((entry) => [entry.id, entry]));
  const latest = state.data.reviews[state.data.reviews.length - 1];

  const byStatus = {};
  rules.forEach((rule) => { byStatus[rule.status] = (byStatus[rule.status] || 0) + 1; });
  $('rules-count').textContent = t('rules.count', {
    n: rules.length,
    by: Object.keys(byStatus).sort().map((key) => `${byStatus[key]} ${key}`).join(' \u00b7 ') || DASH,
  }) + (latest ? t('rules.tailDecisions', { date: latest.date }) : t('rules.tailNone'));

  if (!rules.length) {
    $('rules-body').innerHTML = `<p class="empty-cell">${esc(t('rules.empty'))}</p>`;
    return;
  }

  const body = rules.map((rule) => {
    const decision = decisionFor(rule.id);
    const verdict = ruleVerdict(rule, decision);
    const reverted = verdict === 'revert';
    const before = decision && decision.before !== null && decision.before !== undefined ? String(decision.before) : DASH;
    const after = decision && decision.after !== null && decision.after !== undefined ? String(decision.after) : DASH;
    const ledgerCount = byRule.get(rule.id);
    const measured = ledgerCount
      ? (ledgerCount.computable ? t('rules.inLedger', { n: ledgerCount.count }) : t('rules.fromLedgerNa'))
      : '';
    const thresholds = rule.thresholds || {};
    const thresholdText = [
      thresholds.min_tasks !== undefined ? `min_tasks ${thresholds.min_tasks}` : '',
      thresholds.min_drop !== undefined ? `min_drop ${thresholds.min_drop}` : '',
      thresholds.max_fix_rise !== undefined ? `max_fix_rise ${thresholds.max_fix_rise}` : '',
    ].filter(Boolean).join(' \u00b7 ');

    return `<tr class="${reverted ? 'row-revert' : ''}">
      <td style="white-space:normal;max-width:340px">
        <div class="mono strong">${esc(rule.id)}</div>
        <div class="muted" style="font-size:11px">${esc(rule.text || '')}</div>
      </td>
      <td>${chip(rule.status === 'active' ? 'green' : rule.status === 'legacy' ? 'neutral' : rule.status === 'reverted' ? 'red' : 'yellow', rule.status || 'unknown')}</td>
      <td class="mono" style="font-size:10.5px">${esc(rule.metric || DASH)}${measured ? `<div class="dim">${esc(measured)}</div>` : ''}</td>
      <td class="num">${esc(before)} <span class="dim">\u2192</span> ${esc(after)}${decision && decision.tasks_after !== undefined ? `<div class="dim" style="font-size:10px">n=${esc(decision.tasks_after)}</div>` : ''}</td>
      <td>${chip(VERDICT_CLASS[verdict] || 'neutral', verdict)}
        ${decision && decision.reason ? `<div class="dim" style="font-size:10.5px;white-space:normal;max-width:260px;margin-top:3px">${esc(decision.reason)}</div>` : ''}</td>
      <td class="num">${rule.costPerTaskMin === null ? DASH : `${num(rule.costPerTaskMin, 2)} ${esc(t('unit.rub'))}`}</td>
      <td class="dim mono" style="font-size:10px;white-space:normal;max-width:220px">${esc(rule.where || DASH)}${thresholdText ? `<div>${esc(thresholdText)}</div>` : ''}</td>
      <td>${reverted ? codeBlock(`harness-review.ps1 -Revoke ${rule.id} -Apply`) : ''}</td>
    </tr>`;
  }).join('');

  $('rules-body').innerHTML = `<table><thead><tr>
      <th>${esc(t('rules.colRule'))}</th><th>${esc(t('rules.colStatus'))}</th><th>${esc(t('rules.colMetric'))}</th>
      <th class="num">${esc(t('rules.colBeforeAfter'))}</th><th>${esc(t('rules.colVerdict'))}</th>
      <th class="num">${esc(t('rules.colCost'))}</th><th>${esc(t('rules.colWhere'))}</th><th>${esc(t('rules.colRevert'))}</th>
    </tr></thead><tbody>${body}</tbody></table>
    <p class="caption">${esc(t('rules.foot'))}</p>`;
}

/* ------------------------------------------------------------------ */
/* evals                                                               */
/* ------------------------------------------------------------------ */

function evalCommand() {
  return 'powershell -File E:\\my-projects\\harness-lab\\run_eval.ps1 -Live -Record';
}

function renderEvals() {
  if (!state.data) return;
  const evals = state.data.evals;
  const meta = $('evals-meta');
  const body = $('evals-body');
  const sources = state.data.sources || {};

  if (!evals.length) {
    meta.textContent = t('evals.noRuns');
    body.innerHTML = `<div class="empty-state">
      <h3>${esc(t('evals.emptyTitle'))}</h3>
      <p>${esc(t('evals.emptyBody', { file: sources.evals || 'evals.jsonl' }))}</p>
      <p>${esc(t('evals.emptyStep'))}</p>
      ${codeBlock(evalCommand())}
      <p class="caption">${esc(t('evals.emptyFoot'))}</p>
    </div>`;
    return;
  }

  const runInfo = new Map();
  evals.forEach((row) => {
    const at = row.atParsed || '';
    if (!runInfo.has(row.run)) {
      runInfo.set(row.run, { id: row.run, at, pass: 0, fail: 0, total: 0 });
    }
    const info = runInfo.get(row.run);
    info.total += 1;
    if (at && (!info.at || at < info.at)) info.at = at;
    if (row.result === 'pass') info.pass += 1;
    else if (row.result === 'fail') info.fail += 1;
  });
  const runs = [...runInfo.values()].sort((a, b) => (a.at || '').localeCompare(b.at || '') || a.id.localeCompare(b.id));
  const tasks = [...new Set(evals.map((row) => row.task))].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));

  const cellKey = (run, task) => `${run}\u0000${task}`;
  const cells = new Map();
  evals.forEach((row) => cells.set(cellKey(row.run, row.task), row));

  const regressions = [];
  const regressionCells = new Set();
  tasks.forEach((task) => {
    let previous = null;
    runs.forEach((run) => {
      const cell = cells.get(cellKey(run.id, task));
      if (!cell) return;
      if (previous && previous.result === 'pass' && cell.result === 'fail') {
        regressionCells.add(cellKey(run.id, task));
        regressions.push({ task, run: run.id, minutes: cell.minutes, credits: cell.credits, at: cell.atParsed });
      }
      previous = cell;
    });
  });

  meta.innerHTML = t('evals.meta', {
    runs: runs.length,
    rows: evals.length,
    tasks: tasks.length,
    reg: regressions.length
      ? `<span class="regression">${esc(t('evals.regressions', { n: regressions.length }))}</span>`
      : esc(t('evals.noRegressions')),
  });

  const head = `<th>${esc(t('evals.colTask'))}</th>` + runs.map((run) => {
    const rate = run.total ? Math.round((100 * run.pass) / run.total) : 0;
    return `<th class="run">${esc(run.id)}<span class="run-date">${esc(shortTime(run.at))} \u00b7 ${esc(t('evals.passRate', { n: rate }))}</span></th>`;
  }).join('');

  const rows = tasks.map((task) => {
    const cellsHtml = runs.map((run) => {
      const cell = cells.get(cellKey(run.id, task));
      if (!cell) return `<td class="dim">${DASH}</td>`;
      const key = cellKey(run.id, task);
      const isRegression = regressionCells.has(key);
      const cls = isRegression ? 'cell-regression' : cell.result === 'pass' ? 'cell-pass' : 'cell-fail';
      const title = t('evals.cellTitle', {
        task,
        run: run.id,
        result: cell.result,
        minutes: cell.minutes !== null ? `${num(cell.minutes, 1)} ${t('unit.min')}` : t('evals.minutesMissing'),
        credits: cell.credits !== null ? `, ${money(cell.credits)}` : '',
        regression: isRegression ? t('evals.regressionNote') : '',
      });
      return `<td class="${cls}" title="${esc(title)}"><span class="eval-pill">${isRegression ? '\u25bc ' : ''}${esc(cell.result || '?')}<span class="mins">${num(cell.minutes, 1)}m</span></span></td>`;
    }).join('');
    return `<tr><td class="task-name mono">${esc(task)}</td>${cellsHtml}</tr>`;
  }).join('');

  body.innerHTML = `<div class="table-wrap"><table class="matrix"><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>
    <div class="legend" style="margin-top:8px">
      <span><i class="swatch" style="background:#3fbf8f"></i>${esc(t('evals.legendPass'))}</span>
      <span><i class="swatch" style="background:#e35b5f"></i>${esc(t('evals.legendFail'))}</span>
      <span><i class="swatch" style="background:#6b333b"></i>${esc(t('evals.legendRegression'))}</span>
    </div>
    ${regressions.length ? `<h3 style="margin-top:14px">${esc(t('evals.regressionsHead'))}</h3><table><thead><tr>
        <th>${esc(t('evals.colTask'))}</th><th>${esc(t('evals.colRun'))}</th>
        <th class="num">${esc(t('evals.colMinutes'))}</th><th class="num">${esc(t('evals.colCredits'))}</th>
      </tr></thead><tbody>
      ${regressions.map((item) => `<tr><td class="mono">${esc(item.task)}</td><td class="mono">${esc(item.run)}</td>
        <td class="num">${num(item.minutes, 1)}</td><td class="num">${moneyCell(item.credits)}</td></tr>`).join('')}
      </tbody></table>` : ''}`;
}

/* ------------------------------------------------------------------ */
/* review                                                              */
/* ------------------------------------------------------------------ */

function reviewCommand() {
  const sources = (state.data && state.data.sources) || {};
  const ledger = sources.ledger || '';
  const stateDir = ledger.replace(/[\\/][^\\/]+$/, '');
  const opencode = stateDir.replace(/[\\/][^\\/]+$/, '');
  const script = opencode ? `${opencode}\\scripts\\harness-review.ps1` : 'harness-review.ps1';
  return `powershell -File ${script}`;
}

function derivedActions() {
  const actions = [];
  const rules = state.data.rules;
  const summary = state.data.summary;
  const legacy = rules.filter((rule) => rule.status === 'legacy').length;
  const proposed = rules.filter((rule) => rule.status === 'proposed').length;
  const active = rules.filter((rule) => rule.status === 'active').length;
  if (legacy) actions.push(t('action.legacy', { n: legacy }));
  if (proposed) actions.push(t('action.proposed', { n: proposed }));
  if (!active) actions.push(t('action.noActive'));
  if (summary.evals.runs === 0) actions.push(t('action.noEvals'));
  if (summary.workP90.status === 'red') actions.push(t('action.workRed', { value: num(summary.workP90.value, 1) }));
  if (summary.fixShare.status === 'red') actions.push(t('action.fixRed', { value: num(summary.fixShare.value, 1) }));
  return actions;
}

function renderReview() {
  if (!state.data) return;
  const host = $('review-body');
  const reviews = state.data.reviews;

  if (!reviews.length) {
    host.innerHTML = `<div class="panel empty-state">
      <h3>${esc(t('review.emptyTitle'))}</h3>
      <p>${esc(t('review.emptyBody'))}</p>
      ${codeBlock(reviewCommand())}
      <p class="caption">${esc(t('review.emptyFoot', { dir: state.data.sources.reviews }))}</p>
    </div>`;
    return;
  }

  const review = reviews[reviews.length - 1];
  const history = review.history || {};
  const parsed = review.parsed || null;
  const live = state.data.summary;
  const evals = review.evals || {};

  const stats = [
    [t('review.statMerged'), int(history.merged)],
    [t('review.statWorkP90'), `${num(history.workP90, 0)} ${t('unit.min')}`],
    [t('review.statFix'), `${num(history.fixShare, 0)}%`],
    [t('review.statViol'), int(history.violations)],
  ].map(([label, value]) => `<div class="stat"><div class="k">${esc(label)}</div><div class="v">${value}</div></div>`).join('');

  const propose = (review.propose || []).length
    ? `<ul>${review.propose.map((item) => `<li><span class="mono">${esc(item.rule || item.id || JSON.stringify(item))}</span>
        ${item.count !== undefined ? `<span class="dim">\u00b7 ${esc(t('review.occurrences', { n: item.count }))}</span>` : ''}</li>`).join('')}</ul>`
    : `<p class="nothing">${esc(t('review.nothingUncovered'))}</p>`;

  const decide = (review.decide || []).length
    ? `<div class="table-wrap"><table><thead><tr>
        <th>${esc(t('review.colRule'))}</th><th>${esc(t('review.colStatus'))}</th>
        <th class="num">${esc(t('review.colBeforeAfter'))}</th><th>${esc(t('review.colVerdict'))}</th>
        <th class="num">${esc(t('review.colNAfter'))}</th><th>${esc(t('review.colReason'))}</th>
      </tr></thead><tbody>
        ${review.decide.map((entry) => {
          const verdict = entry.verdict || 'unknown';
          const before = entry.before === null || entry.before === undefined ? DASH : esc(entry.before);
          const after = entry.after === null || entry.after === undefined ? DASH : esc(entry.after);
          return `<tr>
            <td class="mono strong">${esc(entry.id)}</td>
            <td class="dim">${esc(entry.status || DASH)}</td>
            <td class="num">${before} <span class="dim">\u2192</span> ${after}</td>
            <td>${chip(VERDICT_CLASS[verdict] || 'neutral', verdict)}</td>
            <td class="num">${entry.tasks_after === undefined ? DASH : esc(entry.tasks_after)}</td>
            <td class="muted" style="white-space:normal;max-width:420px">${esc(entry.reason || '')}</td>
          </tr>`;
        }).join('')}
      </tbody></table></div>`
    : `<p class="nothing">${esc(t('review.noDecisions'))}</p>`;

  const revert = (review.revert || []).length
    ? `<ul>${review.revert.map((item) => {
      const id = item.id || item.rule || String(item);
      return `<li><span class="mono">${esc(id)}</span>${item.reason ? ` \u2014 ${esc(item.reason)}` : ''}
        ${codeBlock(`harness-review.ps1 -Revoke ${id} -Apply`)}</li>`;
    }).join('')}</ul>`
    : `<p class="nothing">${esc(t('review.nothingToRevert'))}</p>`;

  const regressions = (review.regressions || []).length
    ? `<div class="table-wrap"><table><thead><tr>
        <th>${esc(t('evals.colTask'))}</th><th>${esc(t('evals.colRun'))}</th>
        <th class="num">${esc(t('evals.colMinutes'))}</th><th class="num">${esc(t('evals.colCredits'))}</th>
      </tr></thead><tbody>
        ${review.regressions.map((item) => `<tr><td class="mono">${esc(item.task || DASH)}</td><td class="mono">${esc(item.run || DASH)}</td>
          <td class="num">${num(item.minutes, 1)}</td><td class="num">${moneyCell(item.credits)}</td></tr>`).join('')}
      </tbody></table></div>`
    : `<p class="nothing">${esc(t('review.noRegressions'))}</p>`;

  const actions = (parsed && parsed.nextActions && parsed.nextActions.length) ? parsed.nextActions : derivedActions();
  const actionsSource = (parsed && parsed.nextActions && parsed.nextActions.length)
    ? t('review.fromMarkdown') : t('review.derived');

  host.innerHTML = `
    <div class="panel">
      <div class="panel-head">
        <h2>${esc(t('review.latest', { date: review.date || t('review.undated') }))}</h2>
        <span class="muted mono">${esc(review.file)}${review.markdown ? ` + ${esc(review.markdown.file)}` : ''}</span>
      </div>
      <div class="review-grid">${stats}</div>
      <p class="caption">${parsed && parsed.historyLine
        ? esc(t('review.historyLine', { line: parsed.historyLine }))
        : esc(t('review.historyCaption'))}</p>
      <p class="caption">${esc(t('review.evalsAtReview', {
        runs: evals.runs ?? 0,
        rows: evals.rows ?? 0,
        liveRuns: live.evals.runs,
        liveRows: live.evals.rows,
      }))}</p>
    </div>

    <div class="panel bucket">
      <h3>${esc(t('review.propose'))} <span class="chip chip-neutral">${(review.propose || []).length}</span></h3>
      ${propose}
    </div>

    <div class="panel bucket">
      <h3>${esc(t('review.decide'))} <span class="chip chip-neutral">${(review.decide || []).length}</span></h3>
      ${decide}
    </div>

    <div class="panel bucket">
      <h3>${esc(t('review.revert'))} <span class="chip ${(review.revert || []).length ? 'chip-red' : 'chip-neutral'}">${(review.revert || []).length}</span></h3>
      ${revert}
    </div>

    <div class="panel bucket">
      <h3>${esc(t('review.regressions'))} <span class="chip ${(review.regressions || []).length ? 'chip-red' : 'chip-neutral'}">${(review.regressions || []).length}</span></h3>
      ${regressions}
    </div>

    <div class="panel bucket">
      <h3>${esc(t('review.actions'))} <span class="chip chip-neutral">${esc(actionsSource)}</span></h3>
      <ol>${actions.map((action) => `<li>${esc(action)}</li>`).join('')}</ol>
      ${reviews.length > 1 ? `<p class="caption">${esc(t('review.moreFiles', { n: reviews.length, date: review.date }))}</p>` : ''}
    </div>`;
}

/* ------------------------------------------------------------------ */

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}
