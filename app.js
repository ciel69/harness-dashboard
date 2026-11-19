'use strict';

/* Harness dashboard client. No frameworks, no external assets: charts are hand-built SVG. */

const SVG_NS = 'http://www.w3.org/2000/svg';
const LANG_KEY = 'harness.lang';
const DENSITY_KEY = 'harness.density';
const METRIC_KEY = 'harness.metric';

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

const VIEWS = ['overview', 'tasks', 'money', 'projects', 'rules', 'evals', 'review'];

const state = {
  data: null,
  view: 'overview',
  grain: 'week',
  costGrain: 'day',
  lang: initialLang(),
  density: readStored(DENSITY_KEY, ['compact', 'full']) || 'compact',
  filters: { q: '', repo: '', outcome: '', mode: '', runtime: '', spec: '', minMax: '', maxMax: '' },
  sort: { key: 'createdAtParsed', dir: -1 },
  selected: null,
  pendingTask: null,
  loading: false,
};

const $ = (id) => document.getElementById(id);

/* Tip close is deferred so the pointer can travel from a chart band into the
   tip itself (it carries the copy button). */
let tipHideTimer = null;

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
    'app.renderWarn': 'Rendered with gaps \u2014 a section reported an error:\n{list}',
    'app.more': '\u2026 {n} more',
    'app.dot.ok': 'server ok',
    'app.dot.error': 'request failed',
    'app.dot.loading': 'loading',
    'app.dot.unknown': 'unknown',
    'app.copy': 'copy',
    'app.copied': 'copied',
    'app.selected': 'selected',
    'app.freshness.behind': 'snapshot is behind: Orca has {orcaTasks} tasks, snapshot has {ledgerRows}',
    'app.freshness.stale': 'snapshot from {ledgerAt}, Orca modified {orcaAt}',
    'app.freshness.unknown': 'snapshot not read',
    'build.stale': 'client bundle is out of date ({n} source file(s) changed) \u2014 run npm run build',
    'build.missing': 'client bundle is not built \u2014 run npm run build',

    'overview.specsOnDisk': 'specs on disk: {count}, undispatched {undispatched}',
    'overview.specsOnDiskStale': 'specs on disk: {count}, undispatched {undispatched}, stale {stale}',
    'overview.specsOnDiskHidden': 'no specs on disk',
    'overview.specsLink': 'see Projects',

    'projects.specsDiskHead': 'Specs on disk',
    'projects.colSpec': 'Spec',
    'projects.colProgress': 'Done/Total',
    'projects.colMode': 'Mode',
    'projects.colMtime': 'Modified',
    'projects.colStatus': 'Status',
    'projects.colSpent': 'Spent, \u20bd',
    'projects.specNotDispatched': 'not dispatched',
    'projects.specStale': 'stale',
    'projects.specInProgress': 'in progress',
    'projects.specNotFound': 'Spec "{name}" not found in this project',
    'projects.specsEmpty': 'No specs on disk for this project',

    'tab.overview': 'Overview',
    'tab.tasks': 'Tasks',
    'tab.money': 'Money',
    'tab.projects': 'Projects',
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
    'verdict.listWork': 'time per task {value} min vs a {limit} min target',
    'verdict.listFix': '{value}% of merged tasks came back vs an allowed {limit}%',
    'verdict.listViol': '{value} violation(s) vs a target of 0',
    'verdict.allOk': 'work p90, rework share and violations are all within their limits',
    'verdict.limitsNote': 'The limits come from the harness policy (AGENTS.md): {work} min of work per task, at most {fix}% of tasks sent back, no rule breaks at all. The same numbers colour the chips above.',
    'verdict.limitsSource': 'In code: serve.py WORK_LIMIT_MINUTES = {work}, FIX_SHARE_LIMIT_PCT = {fix}.',
    'legend.red': 'above the limit',
    'legend.yellow': 'near a limit, or fewer than 5 samples',
    'legend.green': 'within the limit',

    'overview.merged': 'Merged tasks',
    'overview.mergedSub': '{rows} rows: {merged} merged \u00b7 {active} in progress \u00b7 {closed} closed',
    'overview.mergedTitle': 'Tasks that reached the base branch. One row in the ledger is one task.',
    'overview.workP90': 'Time per task',
    'overview.workSub': '90% of tasks finished faster \u00b7 target {limit} min \u00b7 {n} of {rows} measured',
    'overview.workTitle': 'p90: nine tasks out of ten took less than this. Tasks with no recorded time are skipped, not counted as zero.',
    'overview.fixShare': 'Tasks that came back',
    'overview.fixSub': '{withFix} of {merged} merged came back for rework \u00b7 allowed {limit}%',
    'overview.fixTitle': 'A merged task that a review sent back and that needed another dispatch',
    'overview.violations': 'Rule breaks',
    'overview.violTitle': 'A task that broke a harness rule: ran too long, continued without a fresh brief, or waited too long for review',
    'overview.perMerge': 'Per merged task',
    'overview.perMergeSub': 'task bill over {n} merged task(s) with a price \u00b7 spend outside tasks excluded',
    'overview.perMergeTitle': 'Task bill divided by the merged tasks that have a price. Spend that no task record owns is not part of it.',
    'overview.period': 'Data covers {range}: {days} day(s), {rows} task(s). Every number above is for that whole window, not for today.',
    'overview.periodEmpty': 'No data yet: the ledger has no task with a date.',
    'kind.task-over-30min': 'worked over 30 min',
    'kind.continue-after-gate': 'continued without a review',
    'kind.over-90min-to-gate': 'waited over 90 min for review',
    'kind.experiment-no-tests': 'tests written in an experiment',

    'eff.title': 'Efficiency',
    'eff.medianShort': 'median {value}%',
    'eff.aboveMedian': 'above the median',
    'eff.belowMedian': 'below the median',
    'eff.medianLine': 'median {value}%',
    'eff.hoverHint': 'hover a day for its facts',
    'eff.vsMedian': 'vs the median',
    'eff.scale': 'How it is scored: 100% minus the penalties for rework, long work on a task, continuing without a review, breaking a rule, and waiting too long for review. Money and tokens stay out of the score - their coverage is partial - and live in the tip. Hover the caption for the exact weights.',
    'eff.scaleWeights': 'Weights: rework 40%, work time 25% (60 min is the zero point), continuations 15%, rule breaks 10%, review latency 10%. The work-time penalty needs at least five measured tasks in the day.',
    'eff.aria': 'Harness efficiency in percent per day',
    'eff.pointAria': '{date}: efficiency {value}%',
    'eff.notEnough': 'Fewer than two days carry enough data for an efficiency series.',
    'eff.statMedian': 'median efficiency',
    'eff.statMedianNote': 'over {n} day(s)',
    'eff.statLast': 'last day',
    'eff.statLastNote': '{sign}{value} p. vs the median',
    'eff.statRework': 'rework share',
    'eff.statReworkNote': 'limit {limit}%',
    'eff.statCostPerMerge': '\u20bd per merged task',
    'eff.statCostNote': 'over {n} merge(s) with a price',
    'eff.statPriced': 'price known',
    'eff.coverageNote': '{priced} of {rows} rows carry a price',
    'eff.points': 'p.',
    'eff.factorRework': 'rework',
    'eff.factorTime': 'work time',
    'eff.factorCont': 'continuations',
    'eff.factorViol': 'violations',
    'eff.factorGate': 'gate latency',
    'eff.factorTimeValue': '{n} min',
    'eff.factorsHead': 'what drags the day',
    'eff.detailMerged': 'merged / all rows',
    'eff.detailRework': 'rework',
    'eff.detailUnder30': 'mean work per task',
    'eff.detailCont': 'continuation after a gate',
    'eff.detailViol': 'rule violations',
    'eff.detailCost': 'cost',
    'eff.detailTokens': 'tokens',
    'eff.detailTokens': 'tokens',
    'eff.brief': 'Day {date}: efficiency {value}% (median {median}%). Merged {merged} of {total} rows, rework {fix}, work over 30 min {over30}, continuations after a gate {cont}. Cost {cost}, tokens {tokens}. Compare with the median day and name the friction that moved.',
    'eff.legendWork': 'work',
    'eff.legendGate': 'gates',
    'eff.legendLine': '\u20bd per merged task',
    'eff.caption': '{grain} \u00b7 bars are rubles spent, the line is what one merged task cost in that bucket \u00b7 {coverage}',
    'eff.captionBars': '{grain} \u00b7 bars are rubles spent in the bucket \u00b7 {coverage}',
    'eff.thin': 'thin sample: {tasks} priced task(s) in {buckets} bucket(s) \u2014 read it as a first data point, not a trend',
    'eff.noCost': 'No priced task yet: costReported is 0 everywhere, so there is nothing to plot.',
    'eff.aria': 'Spend in rubles and rubles per merged task, per {grain}',

    'money.empty': 'No prices collected yet',
    'money.emptyBody': 'Every row has costReported = 0, so the bill is unknown rather than zero. As soon as the ledger producer records billing, this view fills itself.',
    'money.chartTitle': 'Spend per period',
    'money.heroLabel': 'Total spent',
    'money.heroTitle': 'Measured provider bill: the task bill plus spend that no task record owns. The Kiro estimate is not part of this number.',
    'money.heroPartTasks': 'tasks',
    'money.unlinked': 'not linked to tasks',
    'money.heroTasks': '{label} {value} \u00b7 priced {priced} of {rows} rows',
    'money.heroOverhead': '{label} {value} \u00b7 {share} of the whole bill \u00b7 sessions {sessions}',
    'money.heroMissing': 'No data: {parts}',
    'money.rolesCaption': 'Task bill by role: {total} \u00b7 priced {priced} of {rows} ledger rows \u00b7 {unpriced} unpriced',
    'money.creditsNote': 'Kiro credits: {value} \u2014 a separate unit, never added to rubles.',
    'money.work': 'Worker time',
    'money.gateRoutine': 'Routine gates',
    'money.gateDeep': 'Deep gates',
    'money.deepSub': '{pct} of the bill',
    'money.foreignNone': 'no foreign requests dropped',
    'money.foreign': '{n} foreign request(s) dropped from dispatch windows',
    'money.unfilteredNote': 'The role split is approximate for {tasks} task(s): {req} request(s) carry no model.',
    'money.top': 'Most expensive tasks',
    'money.topCaption': 'Top 10 by rubles. A task without a price is not listed, never shown as 0.',
    'money.topCount': '{n} priced task(s)',
    'money.colTask': 'Task',
    'money.colRepo': 'Repo',
    'money.colOutcome': 'Outcome',
    'money.colTotal': 'Total \u20bd',
    'money.colWork': 'Work \u20bd',
    'money.colGate': 'Gates \u20bd',
    'money.colTokens': 'Tok in',
    'money.perMergeStat': '{value} per merge',
    'money.heroEstimate': 'Kiro \u2248 {value} \u00b7 estimate \u00b7 {estimated}/{credits} credits \u00b7 {estRows}/{rows} rows',
    'money.heroEstimateNone': 'Kiro: no estimate \u00b7 {credits} credits exist, but no rate covers their dates',
    'money.heroReason': '{reason}: {n} row(s)',
    'money.reason.no-pricing-period': 'no rate for the date',
    'money.reason.no-date': 'no date',
    'money.reason.no-credits': 'no credits',
    'money.detailSummary': 'Details',
    'money.detailRate': 'Rate {usd} USD/credit (from {tierDate}) \u00d7 FX {fx} RUB/USD (from {fxDate}) \u00b7 {credits} cr \u2192 {rub}',
    'money.detailUnpriced': 'Without a rate: {credits} cr in {n} row(s)',
    'money.valuationScopeShort': 'dispatches + Kiro outside tasks; hand-opened sessions in a worktree are not counted',
    'money.tipRate': '{usd} USD/credit from {tierDate} \u00b7 FX {fx} RUB/USD from {fxDate}',
    'money.valuationScope': 'Estimate scope: dispatches and Kiro sessions outside tasks. A Kiro session opened by hand inside a task worktree is not counted.',
    'money.valuationMissing': 'Pricing file not found: {path}',
    'money.valuationInvalid': 'Kiro: invalid pricing file {path}, field: {field}',
    'money.valuationInvalidNoField': 'Kiro: invalid pricing file {path}, the field is not named',
    'projects.caption': 'One card per project. Rubles come from priced rows only; a project with nothing priced shows a dash, never 0. Open a project for its own page with its specs and daily chart.',
    'projects.empty': 'No project in the ledger yet.',
    'projects.total': 'Spent in total',
    'projects.totalSubOne': 'the whole project \u00b7 {specs} spec(s)',
    'projects.missing': 'No project named {repo} in the ledger. Showing all projects.',
    'projects.perMerge': '\u20bd per merged task',
    'projects.perMergeSub': 'over {n} priced merge(s)',
    'projects.tasksKpi': 'Tasks',
    'projects.tasksSub': '{merged} merged \u00b7 {specs} spec(s)',
    'projects.pricedKpi': 'Price known',
    'projects.pricedSub': '{priced} of {tasks} task(s)',
    'projects.specsCount': 'specs: {n}',
    'projects.back': 'All projects',
    'projects.meta': '{tasks} task(s) \u00b7 {merged} merged \u00b7 {specs} spec(s)',
    'projects.specsHead': 'Specs in this project',
    'projects.chartHead': 'Merged tasks per day',
    'projects.chartEmpty': 'No dated task in this project.',
    'projects.chartAria': 'Merged tasks per day in {repo}',
    'projects.chartNote': '{n} day(s)',
    'projects.chartCaption': '{merged} of {tasks} tasks in this project are merged. Bars are merges per day; the tooltip carries that day\'s spend.',
    'projects.overhead': 'outside tasks: {rub} \u20bd \u00b7 {credits} cr \u00b7 {sessions} sessions',
    'projects.overheadNoData': 'outside tasks: no data',
    'projects.overheadLabel': 'outside tasks',
    'projects.sessions': 'sessions',
    'projects.overheadTitle': '{priced} of {sessions} priced',
    'money.specsTitle': 'Cost per spec',
    'money.specsCaption': 'A spec is a group of tasks from one spec file. Price is known for {priced} of {specs} spec(s); the average per priced spec is {avg}. A spec with no priced task shows a dash, never 0.',
    'money.specsCount': '{tasks} task(s) in {specs} spec(s)',
    'money.specsEmpty': 'No spec in the ledger yet.',
    'money.noSpec': '(no spec)',
    'money.colSpec': 'Spec',
    'money.colTasks': 'Tasks',
    'money.colMerged': 'Merged',
    'money.colPricedShort': 'Priced',
    'money.colSpent': 'Spent, \u20bd',
    'money.colPerMergeShort': '\u20bd / merge',
    'money.colTokensShort': 'Tokens',
    'money.overheadTitle': 'Sessions that no task record owns: almost all predate 2026-11-17, when per-task money and tokens were not recorded yet (measured 2026-11-18). Not a separate cost centre - the same work, without attribution.',
    'money.overheadEmpty': 'The producer did not collect overhead',
    'money.overheadEmptyCommand': 'Run: powershell -File %USERPROFILE%\\.config\\opencode\\scripts\\harness-ledger.ps1',
    'money.overheadNote': 'Residual measured for {priced} day(s).',
    'money.overheadAccount': 'Balance {balance} on {date} \u00b7 provider total {total} for the window',
    'money.topSessionsTitle': 'Top overhead sessions',
    'money.topSessionsCount': '{n} session(s)',
    'money.colDate': 'Date',
    'money.colAgent': 'Agent',
    'money.colModel': 'Model',
    'money.colTitle': 'Title',
    'money.colShare': 'Share',
    'money.tipPriceTitle': 'Price of this task',
    'money.tipExact': 'OpenCode, exact',
    'money.tipEstimate': 'Kiro, estimate',
    'money.tipNoEstimate': 'no estimate',
    'money.tipUnknownExact': 'not measured',
    'money.tipWork': 'worker time',
    'money.tipGates': 'gates',
    'money.heroTitleBoth': 'measured provider bill {measured} plus the Kiro estimate {estimated}',
    'unit.hour': 'h',
    'col.toGateTitle': 'time from the task start to the first gate',
    'col.priceTitleBoth': 'exact OpenCode price {exact} \u00b7 Kiro \u2248 {est} ({credits} credits, {ref})',
    'col.priceTitleEstimateOnly': 'only the Kiro estimate is known: \u2248 {est} ({credits} credits, {ref})',
    'money.colShareTitle': 'Share of the overhead sessions; the provider residual is not part of it',
    'money.coveredByResidual': 'in residual',
    'money.notMeasured': 'not measured',
    'money.hot': 'hot',
    'money.gapsTitle': 'Gaps: provider vs tasks',
    'money.gapsCount': '{n} day(s)',
    'money.colProvider': 'Provider',
    'money.colResidual': 'Residual',
    'money.overheadExcluded': 'Overhead not included',
    'money.overheadLegend': 'overhead',

    'value.notPriced': 'not priced',

    'chart.tasksTitle': 'Tasks merged vs tasks with a fix round',
    'chart.grain': 'Bucket size',
    'chart.weekly': 'Weekly',
    'chart.daily': 'Daily',
    'chart.aria': 'Tasks merged and tasks with a fix round, per {grain}',
    'chart.legendMerged': 'merged',
    'chart.legendFix': 'with a fix round',
    'chart.trimmed': '{shown} of {total} buckets shown, empty neighbours trimmed',
    'chart.buckets': '{n} buckets',
    'chart.noDated': 'no dated rows',
    'chart.rowsSub': '{n} row(s) in the ledger',
    'chart.mergedLegend': 'merged',
    'chart.fixLegend': 'with rework',
    'chart.pricedSub': '{priced} priced of {rows} row(s)',
    'viol.colRule': 'rule',
    'chart.rowsSub': 'строк в ledger: {n}',
    'chart.mergedLegend': 'слито',
    'chart.fixLegend': 'с переделкой',
    'chart.pricedSub': 'с ценой {priced} из {rows} строк',
    'viol.colRule': 'правило',
    'chart.caption': '{grain} \u00b7 {window} \u00b7 {span} \u00b7 merged {merged}, with a fix round {fix} (a task can be both)',

    'viol.title': 'Violations by rule',
    'viol.total': '{n} total',
    'viol.caption': 'Counts come from the ledger, not from the review file.',
    'viol.none': 'nothing recorded against a rule',
    'viol.noRegistry': 'no rules loaded',
    'viol.aria': 'Violations by rule',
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
    'filter.spec': 'Spec',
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
    'col.fixRounds': 'Reworks',
    'col.cost': 'Cost, \u20bd',
    'col.costWork': 'Work, \u20bd',
    'col.costGate': 'Gates, \u20bd',
    'col.credits': 'Kiro cr',
    'col.tokensIn': 'Tok in',
    'col.tokensOut': 'Tok out',
    'col.cache': 'Cache',
    'col.workMax': 'Longest attempt, min',
    'col.toGate': 'To first review, min',
    'col.total': 'Task lifetime, min',
    'col.verdict': 'Verdict',
    'col.created': 'Created',

    'panel.aria': 'Task detail',
    'panel.close': 'Close',
    'panel.noViolation': 'No rule violation recorded for this task.',
    'panel.breaks': 'Breaks: {kinds}',
    'panel.caption': 'Values are exactly what the ledger stores; an empty value is missing, not zero.',
    'panel.tzUnknown': 'timezone unknown',
    'panel.overCap': 'over the credit cap',
    'panel.unfilteredChip': 'role split is approximate: {n} dispatch(es) without a model',
    'panel.unfilteredTitle': 'These requests carry rubles but no model, so work and gate shares are approximate',

    'group.identity': 'Identity',
    'group.rounds': 'Rounds',
    'group.time': 'Time, min',
    'group.cost': 'Money, \u20bd',
    'group.tokens': 'Tokens',
    'group.credits': 'Kiro credits',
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
    'field.creditsTitle': 'a separate unit: Kiro credits, never rubles',
    'field.costRub': 'total',
    'field.costWorkRub': 'worker time',
    'field.costGateRoutineRub': 'routine gates',
    'field.costGateDeepRub': 'deep gates',
    'field.costReported': 'dispatches reported',
    'field.costPriced': 'priced dispatches',
    'field.costUnpriced': 'unpriced dispatches',
    'field.costForeign': 'foreign requests dropped',
    'field.costUnfiltered': 'requests without a model',
    'field.costCoverage': 'coverage',
    'field.costCoverageValue': '{priced} of {total} dispatches',
    'field.tokensMissing': 'not recorded',
    'field.tokensIn': 'input',
    'field.tokensOut': 'output',
    'field.cacheRead': 'cache read',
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

    'evals.runStart': 'Run',
    'evals.runControl': 'Control \u2014 free; proves the checks separate a reference solution from the untouched fixture',
    'evals.runLive': 'Live \u2014 paid; dispatches one worker to the fixture and records the run',
    'evals.runCheck': 'CheckResult \u2014 judges the worker worktree; tick Write to append the row',
    'evals.runCompare': 'Compare \u2014 reads history and flags a pass-to-fail change',
    'evals.runConfirm': 'Confirm: this spends money',
    'evals.runRunning': 'running\u2026',
    'evals.runTask': 'task',
    'evals.runRecord': 'write result',
    'evals.runArgv': 'ran {argv} \u00b7 {sec} s \u00b7 exit {code}',
    'evals.runWrote': 'The row was appended to evals.jsonl; the matrix reloads.',
    'evals.runFailed': 'the run did not start: {msg}',
    'evals.runSeconds': 's',
    'evals.runStop': 'Stop',
    'evals.spacesHead': 'Orca spaces of the fixture',
    'evals.spacesHint': 'A Live run creates an Orca workspace and never removes it. Close it here once the result is judged.',
    'evals.spacesEmpty': 'No Orca space for the fixture: nothing to clean up.',
    'evals.spaceTask': 'task',
    'evals.spaceStatus': 'status',
    'evals.spacePath': 'workspace',
    'evals.spaceGone': 'directory is gone',
    'evals.spaceClose': 'Close space',
    'evals.runLost': 'the job is gone: the server restarted while it ran',
    'evals.spacesStale': 'This page is newer than the running server: restart serve.py to see the Orca spaces.',
    'evals.spaceAfter': 'Orca: {key} is {status} \u00b7 {path}',
    'evals.spaceAfterNone': 'Orca: no space appeared for {task}. The run output above says why.',
    'evals.spaceClosedNote': 'Orca: the space for {task} is closed.',
    'evals.spaceStillOpen': 'Orca: the space for {task} is still open \u2014 the close reported a problem, see the output.',
    'evals.colDispatched': 'dispatched',
    'evals.colDispatchedSub': 'no result yet',
    'evals.dispatched': 'running',
    'evals.judge': 'Judge & write',
    'evals.dispatchHint': 'A Live run only dispatches a worker: nothing is written to evals.jsonl, so it has no column. Press Judge & write once the worker reports and the row lands in a real run.',
    'evals.dispatchLost': 'worktree lost',
    'evals.worktreeGone': 'The worker worktree this record points at was removed, so there is nothing to judge. Run Live for this task again - Orca will create a fresh worktree - then judge that one.',
    'evals.pickTest': 'Test',
    'evals.runOne': 'Run',
    'evals.runOneHint': 'One click: dispatch a worker, wait for it, judge the result and record it in evals.jsonl. Control and Compare stay in the section below for the terminal.',
    'evals.runOff': 'Runs are disabled: start serve.py without --no-run and on loopback.',
    'evals.more': 'Commands and Orca spaces',
    'evals.advControl': 'Check the checks themselves (free)',
    'evals.advCompare': 'Compare the recorded runs',
    'evals.advCheck': 'Judge the current worktree and record it',
    'evals.runHead': 'Regression check',
    'evals.runHint': 'A run executes run_eval.ps1 on this machine: Control is free, Live dispatches a paid worker, Compare only reads history. Runs are allowed only while the server is bound to loopback; --no-run turns them off.',
    'evals.runMeta': '{runs} run(s) recorded',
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
    'unit.credits': 'cr',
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
    'app.renderWarn': 'Отрисовано с пробелами \u2014 раздел сообщил об ошибке:\n{list}',
    'app.more': '\u2026 ещё {n}',
    'app.dot.ok': 'сервер отвечает',
    'app.dot.error': 'запрос не прошёл',
    'app.dot.loading': 'загрузка',
    'app.dot.unknown': 'неизвестно',
    'app.copy': 'копировать',
    'app.copied': 'скопировано',
    'app.selected': 'выделено',
    'app.freshness.behind': 'снимок отстаёт: в Orca {orcaTasks} задач, в снимке {ledgerRows}',
    'app.freshness.stale': 'снимок от {ledgerAt}, Orca менялась {orcaAt}',
    'app.freshness.unknown': 'снимок не прочитан',
    'build.stale': 'сборка клиента устарела (изменено файлов: {n}) \u2014 выполните npm run build',
    'build.missing': 'сборка клиента не найдена \u2014 выполните npm run build',

    'overview.specsOnDisk': 'спеки на диске: {count}, из них без задач {undispatched}',
    'overview.specsOnDiskStale': 'спеки на диске: {count}, из них без задач {undispatched}, из них устарели {stale}',
    'overview.specsOnDiskHidden': 'спек на диске нет',
    'overview.specsLink': 'см. Проекты',

    'projects.specsDiskHead': 'Спеки на диске',
    'projects.colSpec': 'Спека',
    'projects.colProgress': 'Готово/Всего',
    'projects.colMode': 'Режим',
    'projects.colMtime': 'Изменена',
    'projects.colStatus': 'Статус',
    'projects.colSpent': 'Потрачено, \u20bd',
    'projects.specNotDispatched': 'не диспатчена',
    'projects.specStale': 'устарела',
    'projects.specInProgress': 'в работе',
    'projects.specNotFound': 'Спека «{name}» не найдена в этом проекте',
    'projects.specsEmpty': 'Спек на диске для этого проекта нет',

    'tab.overview': 'Обзор',
    'tab.tasks': 'Задачи',
    'tab.money': 'Деньги',
    'tab.projects': 'Проекты',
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
    'verdict.listWork': 'время на задачу {value} мин при цели {limit} мин',
    'verdict.listFix': 'на доработку вернулось {value}% задач при допустимых {limit}%',
    'verdict.listViol': 'нарушений {value} при цели 0',
    'verdict.allOk': 'работа p90, доля переделок и нарушения — все в пределах лимитов',
    'verdict.limitsNote': 'Лимиты заданы политикой харнесса (AGENTS.md): {work} мин работы на задачу, не больше {fix}% задач на доработку, ноль нарушений. Те же числа подсвечивают чипы выше.',
    'verdict.limitsSource': 'В коде: serve.py WORK_LIMIT_MINUTES = {work}, FIX_SHARE_LIMIT_PCT = {fix}.',
    'legend.red': 'выше лимита',
    'legend.yellow': 'близко к лимиту или меньше 5 замеров',
    'legend.green': 'в норме',

    'overview.merged': 'Слитые задачи',
    'overview.mergedSub': 'всего строк {rows}: слито {merged} \u00b7 в работе {active} \u00b7 закрыто {closed}',
    'overview.mergedTitle': 'Задачи, доведённые до основной ветки. Одна строка в ledger — одна задача.',
    'overview.workP90': 'Время на задачу',
    'overview.workSub': '90% задач закрылись быстрее \u00b7 цель {limit} мин \u00b7 замерено {n} из {rows}',
    'overview.workTitle': 'p90: девять задач из десяти заняли меньше этого времени. Задачи без записанного времени пропускаются, а не считаются нулём.',
    'overview.fixShare': 'Задачи на переделку',
    'overview.fixSub': '{withFix} из {merged} слитых вернулись на доработку \u00b7 допустимо {limit}%',
    'overview.fixTitle': 'Слитая задача, которую ревью вернуло на доработку и потребовался ещё один прогон',
    'overview.violations': 'Нарушения правил',
    'overview.violTitle': 'Задача нарушила правило харнесса: слишком долго работала, продолжила без нового разбора или долго ждала ревью',
    'overview.perMerge': 'За слитую задачу',
    'overview.perMergeSub': 'счёт задач на {n} слитых задач с ценой \u00b7 траты вне задач не входят',
    'overview.perMergeTitle': 'Счёт задач, делённый на слитые задачи, у которых известна цена. Траты без привязки к задачам сюда не входят.',
    'overview.period': 'Данные за {range}: дней {days}, задач {rows}. Все числа выше — за это окно целиком, а не за сегодня.',
    'overview.periodEmpty': 'Данных пока нет: в ledger нет ни одной задачи с датой.',
    'kind.task-over-30min': 'работали дольше 30 мин',
    'kind.continue-after-gate': 'продолжили без разбора',
    'kind.over-90min-to-gate': 'ждали ревью дольше 90 мин',
    'kind.experiment-no-tests': 'тесты в эксперименте',

    'eff.title': 'Эффективность',
    'eff.medianShort': 'медиана {value}%',
    'eff.aboveMedian': 'выше медианы',
    'eff.belowMedian': 'ниже медианы',
    'eff.medianLine': 'медиана {value}%',
    'eff.hoverHint': 'наведите на день — появятся факты',
    'eff.vsMedian': 'к медиане',
    'eff.scale': 'Как считается: 100% минус штрафы за переделки, долгую работу над задачей, продолжение без разбора, нарушения правил и долгое ожидание ревью. Деньги и токены в оценку не входят — покрытие частичное, они в подсказке. Наведите на подпись — будут точные веса.',
    'eff.scaleWeights': 'Веса: переделки 40%, время работы 25% (ноль на 60 мин), продолжения 15%, нарушения 10%, ожидание ревью 10%. Штраф за время считается, если в дне есть хотя бы пять замеров.',
    'eff.aria': 'Эффективность харнесса в процентах по дням',
    'eff.pointAria': '{date}: эффективность {value}%',
    'eff.notEnough': 'Меньше двух дней несут достаточно данных для кривой эффективности.',
    'eff.statMedian': 'медиана эффективности',
    'eff.statMedianNote': 'за {n} дн.',
    'eff.statLast': 'последний день',
    'eff.statLastNote': '{sign}{value} п. к медиане',
    'eff.statRework': 'доля переделок',
    'eff.statReworkNote': 'лимит {limit}%',
    'eff.statCostPerMerge': '\u20bd за слитую задачу',
    'eff.statCostNote': 'по {n} слитым с ценой',
    'eff.statPriced': 'цена известна',
    'eff.coverageNote': 'цена есть у {priced} из {rows} строк',
    'eff.points': 'п.',
    'eff.factorRework': 'переделки',
    'eff.factorTime': 'работа',
    'eff.factorCont': 'продолжения',
    'eff.factorViol': 'нарушения',
    'eff.factorGate': 'до гейта',
    'eff.factorTimeValue': '{n} мин',
    'eff.factorsHead': 'что тянет день',
    'eff.detailMerged': 'слито / всего строк',
    'eff.detailRework': 'переделки',
    'eff.detailUnder30': 'средняя работа на задачу',
    'eff.detailCont': 'продолжение после гейта',
    'eff.detailViol': 'нарушения правил',
    'eff.detailCost': 'цена',
    'eff.detailTokens': 'токены',
    'eff.detailTokens': 'токены',
    'eff.brief': 'День {date}: эффективность {value}% (медиана {median}%). Слито {merged} из {total} строк, переделок {fix}, работа дольше 30 мин {over30}, продолжений после гейта {cont}. Цена {cost}, токены {tokens}. Сравни с медианным днём и назови трение, из-за которого день выбился.',
    'eff.legendWork': 'работа',
    'eff.legendGate': 'гейты',
    'eff.legendLine': '\u20bd за слитую задачу',
    'eff.caption': '{grain} \u00b7 столбики — потраченные рубли, линия — сколько стоила одна слитая задача в этом интервале \u00b7 {coverage}',
    'eff.captionBars': '{grain} \u00b7 столбики — потраченные рубли за интервал \u00b7 {coverage}',
    'eff.thin': 'мало данных: задач с ценой {tasks} в интервалах {buckets} — это первая точка, а не тренд',
    'eff.noCost': 'Задач с ценой пока нет: costReported везде 0, рисовать нечего.',
    'eff.aria': 'Затраты в рублях и рубли на слитую задачу по интервалам: {grain}',

    'money.empty': 'Цены ещё не собраны',
    'money.emptyBody': 'У всех строк costReported = 0, то есть счёт неизвестен, а не равен нулю. Как только ledger начнёт записывать биллинг, экран заполнится сам.',
    'money.chartTitle': 'Затраты по интервалам',
    'money.heroLabel': 'Всего потрачено',
    'money.heroTitle': 'Измеренный счёт провайдера: счёт задач плюс траты без привязки к задачам. Оценка Kiro в это число не входит.',
    'money.heroPartTasks': 'задачи',
    'money.unlinked': 'не привязано к задачам',
    'money.heroTasks': '{label} {value} \u00b7 цена у {priced} из {rows} строк',
    'money.heroOverhead': '{label} {value} \u00b7 {share} \u043e\u0431\u0449\u0435\u0433\u043e \u0441\u0447\u0451\u0442\u0430 \u00b7 сессии {sessions}',
    'money.heroMissing': 'Нет данных: {parts}',
    'money.rolesCaption': 'Счёт задач по ролям: {total} \u00b7 цена у {priced} из {rows} строк ledger \u00b7 без цены {unpriced}',
    'money.creditsNote': 'Кредиты Kiro: {value} \u2014 отдельная единица, с рублями не складываются.',
    'money.work': 'Работа воркеров',
    'money.gateRoutine': 'Рутинные гейты',
    'money.gateDeep': 'Глубокие гейты',
    'money.deepSub': '{pct} от счёта',
    'money.foreignNone': 'чужих запросов не отбрасывалось',
    'money.foreign': 'отброшено чужих запросов: {n}',
    'money.unfilteredNote': 'У {tasks} задач разбивка по роли приблизительна: {req} запросов без модели.',
    'money.top': 'Самые дорогие задачи',
    'money.topCaption': 'Топ-10 по рублям. Задача без цены сюда не попадает и уж точно не показывается как 0.',
    'money.topCount': 'задач с ценой {n}',
    'money.colTask': 'Задача',
    'money.colRepo': 'Репо',
    'money.colOutcome': 'Итог',
    'money.colTotal': 'Итого \u20bd',
    'money.colWork': 'Работа \u20bd',
    'money.colGate': 'Гейты \u20bd',
    'money.colTokens': 'Ток. вход',
    'money.perMergeStat': '{value} за слияние',
    'money.heroEstimate': 'Kiro \u2248 {value} \u00b7 оценка \u00b7 {estimated}/{credits} кредитов \u00b7 {estRows}/{rows} строк',
    'money.heroEstimateNone': 'Kiro: оценки нет \u00b7 кредиты есть ({credits}), но ни один тариф не покрывает их даты',
    'money.heroReason': '{reason}: {n} строк',
    'money.reason.no-pricing-period': 'нет тарифа на дату',
    'money.reason.no-date': 'нет даты',
    'money.reason.no-credits': 'кредитов нет',
    'money.detailSummary': 'Подробнее',
    'money.detailRate': 'Ставка {usd} USD/кредит (с {tierDate}) \u00d7 курс {fx} RUB/USD (с {fxDate}) \u00b7 {credits} кр. \u2192 {rub}',
    'money.detailUnpriced': 'Без тарифа: {credits} кр. в {n} строках',
    'money.valuationScopeShort': 'диспатчи + Kiro вне задач; сессии, открытые вручную в worktree, не входят',
    'money.tipRate': '{usd} USD/кредит с {tierDate} \u00b7 курс {fx} ₽/$ с {fxDate}',
'money.valuationScope': 'Область оценки: диспатчи и Kiro-сессии вне задач. Kiro-сессия, открытая вручную внутри task worktree, не учитывается.',
    'money.valuationMissing': 'Файл тарифов не найден: {path}',
    'money.valuationInvalid': 'Kiro: невалидный файл тарифов {path}, поле: {field}',
    'money.valuationInvalidNoField': 'Kiro: невалидный файл тарифов {path}, поле не указано',
    'projects.caption': 'Одна карточка — один проект. Рубли — только по оценённым задачам; где цены нет, стоит прочерк, а не ноль. Откройте проект — у него своя страница со спеками и графиком по дням.',
    'projects.empty': 'Проектов в ledger пока нет.',
    'projects.total': 'Потрачено всего',
    'projects.totalSubOne': 'весь проект \u00b7 спек {specs}',
    'projects.missing': 'Проекта {repo} в ledger нет. Показаны все проекты.',
    'projects.perMerge': '\u20bd за слитую задачу',
    'projects.perMergeSub': 'по {n} слитым с ценой',
    'projects.tasksKpi': 'Задачи',
    'projects.tasksSub': 'слито {merged} \u00b7 спек {specs}',
    'projects.pricedKpi': 'Цена известна',
    'projects.pricedSub': '{priced} из {tasks} задач',
    'projects.specsCount': 'спек: {n}',
    'projects.back': 'Все проекты',
    'projects.meta': 'задач {tasks} \u00b7 слито {merged} \u00b7 спек {specs}',
    'projects.specsHead': 'Спеки проекта',
    'projects.chartHead': 'Слито задач по дням',
    'projects.chartEmpty': 'В этом проекте нет задач с датой.',
    'projects.chartAria': 'Слито задач по дням в {repo}',
    'projects.chartNote': 'дней {n}',
    'projects.chartCaption': 'Слито {merged} из {tasks} задач проекта. Столбики — слияния по дням; траты дня в подсказке.',
    'projects.overhead': 'вне задач: {rub} \u20bd \u00b7 {credits} кр. \u00b7 {sessions} сессий',
    'projects.overheadNoData': 'вне задач: нет данных',
    'projects.overheadLabel': 'вне задач',
    'projects.sessions': 'сессий',
    'projects.overheadTitle': '{priced} из {sessions} с ценой',
    'money.specsTitle': 'Стоимость по спекам',
    'money.specsCaption': 'Спека — это группа задач из одного файла спеки. Цена известна у {priced} из {specs} спек; в среднем на спеку с ценой — {avg}. У спеки без оценённых задач стоит прочерк, а не ноль.',
    'money.specsCount': 'задач {tasks} в {specs} спеках',
    'money.specsEmpty': 'Спек в ledger пока нет.',
    'money.noSpec': '(без спеки)',
    'money.colSpec': 'Спека',
    'money.colTasks': 'Задач',
    'money.colMerged': 'Слито',
    'money.colPricedShort': 'С ценой',
    'money.colSpent': 'Потрачено, \u20bd',
    'money.colPerMergeShort': '\u20bd за слитую',
    'money.colTokensShort': 'Токены',
    'money.overheadTitle': 'Сессии, которые не принадлежат ни одной задаче: почти все — до 17.11.2026, когда суммы и токены по спекам ещё не записывались (замер 18.11.2026). Это не отдельная статья расходов, а та же работа без привязки.',
    'money.overheadEmpty': 'Продюсер overhead не собирал',
    'money.overheadEmptyCommand': 'Запустите: powershell -File %USERPROFILE%\\.config\\opencode\\scripts\\harness-ledger.ps1',
    'money.overheadNote': 'Остаток измерен за {priced} сут.',
    'money.overheadAccount': 'Баланс {balance} на {date} \u00b7 провайдер за окно {total}',
    'money.topSessionsTitle': 'Топ сессий overhead',
    'money.topSessionsCount': 'сессий {n}',
    'money.colDate': 'Дата',
    'money.colAgent': 'Агент',
    'money.colModel': 'Модель',
    'money.colTitle': 'Название',
    'money.colShare': 'Доля',
    'money.tipPriceTitle': 'Цена этой задачи',
    'money.tipExact': 'OpenCode, точно',
    'money.tipEstimate': 'Kiro, оценка',
    'money.tipNoEstimate': 'нет оценки',
    'money.tipUnknownExact': 'не измерено',
    'money.tipWork': 'работа воркеров',
    'money.tipGates': 'гейты',
    'money.heroTitleBoth': 'измеренный счёт провайдера {measured} плюс оценка Kiro {estimated}',
    'unit.hour': 'ч',
    'col.toGateTitle': 'время от старта задачи до первого гейта',
    'col.priceTitleBoth': 'точная цена OpenCode {exact} \u00b7 Kiro \u2248 {est} ({credits} кр., {ref})',
    'col.priceTitleEstimateOnly': 'известна только оценка Kiro: \u2248 {est} ({credits} кр., {ref})',
    'money.colShareTitle': 'Доля от overhead-сессий; остаток провайдера в неё не входит',
    'money.coveredByResidual': 'в остатке',
    'money.notMeasured': 'не измерено',
    'money.hot': 'дорого',
    'money.gapsTitle': 'Разрывы: провайдер vs задачи',
    'money.gapsCount': 'дней {n}',
    'money.colProvider': 'Провайдер',
    'money.colResidual': 'Остаток',
    'money.overheadExcluded': 'overhead не входит',
    'money.overheadLegend': 'overhead',

    'value.notPriced': 'не оценено',

    'chart.tasksTitle': 'Слито задач против задач с переделкой',
    'chart.grain': 'Шаг графика',
    'chart.weekly': 'Недели',
    'chart.daily': 'Дни',
    'chart.aria': 'Слитые задачи и задачи с переделкой по интервалам: {grain}',
    'chart.legendMerged': 'слито',
    'chart.legendFix': 'с переделкой',
    'chart.trimmed': 'показано {shown} из {total} интервалов, пустые края скрыты',
    'chart.buckets': 'интервалов {n}',
    'chart.noDated': 'нет строк с датой',
    'chart.rowsSub': 'строк в ledger: {n}',
    'chart.mergedLegend': 'слито',
    'chart.fixLegend': 'с переделкой',
    'chart.pricedSub': 'с ценой {priced} из {rows} строк',
    'viol.colRule': 'правило',
    'chart.caption': '{grain} \u00b7 {window} \u00b7 {span} \u00b7 слито {merged}, с переделкой {fix} (задача может быть в обоих)',

    'viol.title': 'Нарушения по правилам',
    'viol.total': 'всего {n}',
    'viol.caption': 'Счёт идёт по ledger, а не по файлу отчёта.',
    'viol.none': 'нарушений не записано',
    'viol.noRegistry': 'правила не загружены',
    'viol.aria': 'Нарушения по правилам',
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
    'filter.spec': 'Спека',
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
    'col.costWork': 'Работа \u20bd',
    'col.costGate': 'Гейты \u20bd',
    'col.credits': 'Кр. Kiro',
    'col.tokensIn': 'Ток. вход',
    'col.tokensOut': 'Ток. выход',
    'col.cache': 'Кэш',
    'col.workMax': 'Самая долгая попытка, мин',
    'col.workMaxTitle': 'длительность самого долгого одного запуска воркера, не сумма запусков',
    'col.totalTitle': 'от создания задачи до её закрытия, включая ожидание',
    'col.toGate': 'До первого ревью, мин',
    'col.total': 'Жизнь задачи, мин',
    'col.verdict': 'Вердикт',
    'col.created': 'Создана',

    'panel.aria': 'Детали задачи',
    'panel.close': 'Закрыть',
    'panel.noViolation': 'Нарушений у этой задачи нет.',
    'panel.breaks': 'Нарушает: {kinds}',
    'panel.caption': 'Значения ровно такие, как в ledger. Пустое значит «не записано», а не ноль.',
    'panel.tzUnknown': 'таймзона неизвестна',
    'panel.overCap': 'выше потолка кредитов',
    'panel.unfilteredChip': 'разбивка по роли приблизительна: {n} диспатчей без модели',
    'panel.unfilteredTitle': 'В этих запросах есть рубли, но нет модели, поэтому доли работы и гейтов приблизительны',

    'group.identity': 'Что это',
    'group.rounds': 'Раунды',
    'group.time': 'Время, мин',
    'group.cost': 'Деньги, \u20bd',
    'group.tokens': 'Токены',
    'group.credits': 'Кредиты Kiro',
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
    'field.creditsTitle': 'отдельная единица: кредиты Kiro, а не рубли',
    'field.costRub': 'итого',
    'field.costWorkRub': 'работа воркеров',
    'field.costGateRoutineRub': 'рутинные гейты',
    'field.costGateDeepRub': 'глубокие гейты',
    'field.costReported': 'оценённых диспатчей',
    'field.costPriced': 'с ценой',
    'field.costUnpriced': 'без цены',
    'field.costForeign': 'отброшено чужих запросов',
    'field.costUnfiltered': 'запросов без модели',
    'field.costCoverage': 'покрытие',
    'field.costCoverageValue': '{priced} из {total} диспатчей',
    'field.tokensMissing': 'не записано',
    'field.tokensIn': 'вход',
    'field.tokensOut': 'выход',
    'field.cacheRead': 'чтение кэша',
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

        'evals.runStart': '\u0417\u0430\u043f\u0443\u0441\u0442\u0438\u0442\u044c',
    'evals.runControl': 'Control \u2014 \u0431\u0435\u0441\u043f\u043b\u0430\u0442\u043d\u043e; \u043f\u043e\u043a\u0430\u0437\u044b\u0432\u0430\u0435\u0442, \u0447\u0442\u043e \u0442\u0435\u0441\u0442\u044b \u043e\u0442\u043b\u0438\u0447\u0430\u044e\u0442 \u044d\u0442\u0430\u043b\u043e\u043d \u043e\u0442 \u043d\u0435\u0442\u0440\u043e\u043d\u0443\u0442\u043e\u0439 \u0437\u0430\u0433\u043e\u0442\u043e\u0432\u043a\u0438',
    'evals.runLive': 'Live \u2014 \u043f\u043b\u0430\u0442\u043d\u043e; \u0437\u0430\u043f\u0443\u0441\u043a\u0430\u0435\u0442 \u043e\u0434\u043d\u043e\u0433\u043e \u0432\u043e\u0440\u043a\u0435\u0440\u0430 \u043d\u0430 \u0437\u0430\u0433\u043e\u0442\u043e\u0432\u043a\u0435 \u0438 \u0437\u0430\u043f\u0438\u0441\u044b\u0432\u0430\u0435\u0442 \u043f\u0440\u043e\u0433\u043e\u043d',
    'evals.runCheck': 'CheckResult \u2014 \u0441\u0443\u0434\u0438\u0442 worktree \u0432\u043e\u0440\u043a\u0435\u0440\u0430; \u0433\u0430\u043b\u043a\u0430 \u00ab\u0437\u0430\u043f\u0438\u0441\u0430\u0442\u044c\u00bb \u0434\u043e\u0431\u0430\u0432\u0438\u0442 \u0441\u0442\u0440\u043e\u043a\u0443',
    'evals.runCompare': 'Compare \u2014 \u0447\u0438\u0442\u0430\u0435\u0442 \u0438\u0441\u0442\u043e\u0440\u0438\u044e \u0438 \u043f\u043e\u043a\u0430\u0437\u044b\u0432\u0430\u0435\u0442 \u043f\u0435\u0440\u0435\u0445\u043e\u0434 \u0443\u0441\u043f\u0435\u0445 \u2192 \u043f\u0440\u043e\u0432\u0430\u043b',
    'evals.runConfirm': '\u041f\u043e\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u0442\u0435: \u044d\u0442\u043e \u0441\u043f\u0438\u0448\u0435\u0442 \u0434\u0435\u043d\u044c\u0433\u0438',
    'evals.runRunning': '\u0432\u044b\u043f\u043e\u043b\u043d\u044f\u0435\u0442\u0441\u044f\u2026',
    'evals.runTask': '\u0437\u0430\u0434\u0430\u0447\u0430',
    'evals.runRecord': '\u0437\u0430\u043f\u0438\u0441\u0430\u0442\u044c \u0440\u0435\u0437\u0443\u043b\u044c\u0442\u0430\u0442',
    'evals.runArgv': '\u0432\u044b\u043f\u043e\u043b\u043d\u0435\u043d\u043e {argv} \u00b7 {sec} \u0441 \u00b7 \u043a\u043e\u0434 {code}',
    'evals.runWrote': '\u0421\u0442\u0440\u043e\u043a\u0430 \u0434\u043e\u0431\u0430\u0432\u043b\u0435\u043d\u0430 \u0432 evals.jsonl; \u043c\u0430\u0442\u0440\u0438\u0446\u0430 \u043f\u0435\u0440\u0435\u0437\u0430\u0433\u0440\u0443\u0436\u0435\u043d\u0430.',
    'evals.runFailed': '\u0437\u0430\u043f\u0443\u0441\u043a \u043d\u0435 \u0441\u0442\u0430\u0440\u0442\u043e\u0432\u0430\u043b: {msg}',
        'evals.runSeconds': '\u0441',
    'evals.runStop': '\u041e\u0441\u0442\u0430\u043d\u043e\u0432\u0438\u0442\u044c',
    'evals.spacesHead': '\u041f\u0440\u043e\u0441\u0442\u0440\u0430\u043d\u0441\u0442\u0432\u0430 Orca \u0434\u043b\u044f \u0437\u0430\u0433\u043e\u0442\u043e\u0432\u043a\u0438',
    'evals.spacesHint': 'Live \u0441\u043e\u0437\u0434\u0430\u0451\u0442 \u0440\u0430\u0431\u043e\u0447\u0435\u0435 \u043f\u0440\u043e\u0441\u0442\u0440\u0430\u043d\u0441\u0442\u0432\u043e Orca \u0438 \u0441\u0430\u043c \u0435\u0433\u043e \u043d\u0435 \u0443\u0431\u0438\u0440\u0430\u0435\u0442. \u0417\u0430\u043a\u0440\u043e\u0439\u0442\u0435 \u0435\u0433\u043e \u0437\u0434\u0435\u0441\u044c, \u043a\u043e\u0433\u0434\u0430 \u0440\u0435\u0437\u0443\u043b\u044c\u0442\u0430\u0442 \u0443\u0436\u0435 \u043e\u0446\u0435\u043d\u0451\u043d.',
    'evals.spacesEmpty': '\u041f\u0440\u043e\u0441\u0442\u0440\u0430\u043d\u0441\u0442\u0432 Orca \u0434\u043b\u044f \u0437\u0430\u0433\u043e\u0442\u043e\u0432\u043a\u0438 \u043d\u0435\u0442 \u2014 \u0443\u0431\u0438\u0440\u0430\u0442\u044c \u043d\u0435\u0447\u0435\u0433\u043e.',
    'evals.spaceTask': '\u0437\u0430\u0434\u0430\u0447\u0430',
    'evals.spaceStatus': '\u0441\u0442\u0430\u0442\u0443\u0441',
    'evals.spacePath': '\u043f\u0440\u043e\u0441\u0442\u0440\u0430\u043d\u0441\u0442\u0432\u043e',
    'evals.spaceGone': '\u043a\u0430\u0442\u0430\u043b\u043e\u0433 \u0443\u0436\u0435 \u0443\u0434\u0430\u043b\u0451\u043d',
    'evals.spaceClose': '\u0417\u0430\u043a\u0440\u044b\u0442\u044c \u043f\u0440\u043e\u0441\u0442\u0440\u0430\u043d\u0441\u0442\u0432\u043e',
    'evals.runLost': '\u0437\u0430\u0434\u0430\u0447\u0430 \u043f\u043e\u0442\u0435\u0440\u044f\u043d\u0430: \u0441\u0435\u0440\u0432\u0435\u0440 \u043f\u0435\u0440\u0435\u0437\u0430\u043f\u0443\u0441\u043a\u0430\u043b\u0441\u044f \u0432\u043e \u0432\u0440\u0435\u043c\u044f \u043f\u0440\u043e\u0433\u043e\u043d\u0430',
    'evals.spacesStale': '\u0421\u0442\u0440\u0430\u043d\u0438\u0446\u0430 \u043d\u043e\u0432\u0435\u0435 \u0437\u0430\u043f\u0443\u0449\u0435\u043d\u043d\u043e\u0433\u043e \u0441\u0435\u0440\u0432\u0435\u0440\u0430: \u043f\u0435\u0440\u0435\u0437\u0430\u043f\u0443\u0441\u0442\u0438\u0442\u0435 serve.py, \u0447\u0442\u043e\u0431\u044b \u0443\u0432\u0438\u0434\u0435\u0442\u044c \u043f\u0440\u043e\u0441\u0442\u0440\u0430\u043d\u0441\u0442\u0432\u0430 Orca.',
    'evals.spaceAfter': 'Orca: \u043f\u0440\u043e\u0441\u0442\u0440\u0430\u043d\u0441\u0442\u0432\u043e {key} \u2014 {status} \u00b7 {path}',
    'evals.spaceAfterNone': 'Orca: \u043f\u0440\u043e\u0441\u0442\u0440\u0430\u043d\u0441\u0442\u0432\u043e \u0434\u043b\u044f {task} \u043d\u0435 \u043f\u043e\u044f\u0432\u0438\u043b\u043e\u0441\u044c. \u041f\u0440\u0438\u0447\u0438\u043d\u0430 \u0432 \u0432\u044b\u0432\u043e\u0434\u0435 \u0432\u044b\u0448\u0435.',
    'evals.spaceClosedNote': 'Orca: \u043f\u0440\u043e\u0441\u0442\u0440\u0430\u043d\u0441\u0442\u0432\u043e \u0434\u043b\u044f {task} \u0437\u0430\u043a\u0440\u044b\u0442\u043e.',
    'evals.spaceStillOpen': 'Orca: \u043f\u0440\u043e\u0441\u0442\u0440\u0430\u043d\u0441\u0442\u0432\u043e \u0434\u043b\u044f {task} \u0432\u0441\u0451 \u0435\u0449\u0451 \u043e\u0442\u043a\u0440\u044b\u0442\u043e \u2014 \u0437\u0430\u043a\u0440\u044b\u0442\u0438\u0435 \u0441\u043e\u043e\u0431\u0449\u0438\u043b\u043e \u043e \u043f\u0440\u043e\u0431\u043b\u0435\u043c\u0435, \u0441\u043c. \u0432\u044b\u0432\u043e\u0434.',
    'evals.colDispatched': '\u0432 \u0440\u0430\u0431\u043e\u0442\u0435',
    'evals.colDispatchedSub': '\u0440\u0435\u0437\u0443\u043b\u044c\u0442\u0430\u0442\u0430 \u0435\u0449\u0451 \u043d\u0435\u0442',
    'evals.dispatched': '\u0440\u0430\u0437\u0432\u0451\u0440\u043d\u0443\u0442',
    'evals.judge': '\u041f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c \u0438 \u0437\u0430\u043f\u0438\u0441\u0430\u0442\u044c',
    'evals.dispatchHint': 'Live \u0442\u043e\u043b\u044c\u043a\u043e \u043e\u0442\u043f\u0440\u0430\u0432\u043b\u044f\u0435\u0442 \u0432\u043e\u0440\u043a\u0435\u0440\u0430: \u0432 evals.jsonl \u043d\u0438\u0447\u0435\u0433\u043e \u043d\u0435 \u043f\u0438\u0448\u0435\u0442\u0441\u044f, \u043f\u043e\u044d\u0442\u043e\u043c\u0443 \u0443 \u043d\u0435\u0433\u043e \u043d\u0435\u0442 \u043a\u043e\u043b\u043e\u043d\u043a\u0438. \u041d\u0430\u0436\u043c\u0438\u0442\u0435 \u00ab\u041f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c \u0438 \u0437\u0430\u043f\u0438\u0441\u0430\u0442\u044c\u00bb, \u043a\u043e\u0433\u0434\u0430 \u0432\u043e\u0440\u043a\u0435\u0440 \u043e\u0442\u0447\u0438\u0442\u0430\u0435\u0442\u0441\u044f, \u2014 \u0441\u0442\u0440\u043e\u043a\u0430 \u043f\u043e\u044f\u0432\u0438\u0442\u0441\u044f \u0432 \u0440\u0435\u0430\u043b\u044c\u043d\u043e\u043c \u043f\u0440\u043e\u0433\u043e\u043d\u0435.',
    'evals.dispatchLost': 'worktree \u043f\u043e\u0442\u0435\u0440\u044f\u043d',
    'evals.worktreeGone': 'Worktree \u0432\u043e\u0440\u043a\u0435\u0440\u0430, \u043d\u0430 \u043a\u043e\u0442\u043e\u0440\u044b\u0439 \u0441\u0441\u044b\u043b\u0430\u0435\u0442\u0441\u044f \u0437\u0430\u043f\u0438\u0441\u044c, \u0443\u0434\u0430\u043b\u0451\u043d \u2014 \u0441\u0443\u0434\u0438\u0442\u044c \u043d\u0435\u0447\u0435\u0433\u043e. \u0417\u0430\u043f\u0443\u0441\u0442\u0438\u0442\u0435 Live \u0434\u043b\u044f \u044d\u0442\u043e\u0439 \u0437\u0430\u0434\u0430\u0447\u0438 \u0437\u0430\u043d\u043e\u0432\u043e \u2014 Orca \u0441\u043e\u0437\u0434\u0430\u0441\u0442 \u0441\u0432\u0435\u0436\u0438\u0439 worktree \u2014 \u0438 \u0441\u0443\u0434\u0438\u0442\u0435 \u0443\u0436\u0435 \u0435\u0433\u043e.',
    'evals.pickTest': '\u0422\u0435\u0441\u0442',
    'evals.runOne': '\u0417\u0430\u043f\u0443\u0441\u0442\u0438\u0442\u044c',
    'evals.runOneHint': '\u041e\u0434\u0438\u043d \u043a\u043b\u0438\u043a: \u043e\u0442\u043f\u0440\u0430\u0432\u0438\u0442\u044c \u0432\u043e\u0440\u043a\u0435\u0440\u0430, \u0434\u043e\u0436\u0434\u0430\u0442\u044c\u0441\u044f \u0435\u0433\u043e, \u043f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c \u0440\u0435\u0437\u0443\u043b\u044c\u0442\u0430\u0442 \u0438 \u0437\u0430\u043f\u0438\u0441\u0430\u0442\u044c \u0435\u0433\u043e \u0432 evals.jsonl. Control \u0438 Compare \u043e\u0441\u0442\u0430\u043b\u0438\u0441\u044c \u0432 \u0441\u0435\u043a\u0446\u0438\u0438 \u043d\u0438\u0436\u0435 \u2014 \u0434\u043b\u044f \u0442\u0435\u0440\u043c\u0438\u043d\u0430\u043b\u0430.',
    'evals.runOff': '\u0417\u0430\u043f\u0443\u0441\u043a\u0438 \u0432\u044b\u043a\u043b\u044e\u0447\u0435\u043d\u044b: \u0437\u0430\u043f\u0443\u0441\u0442\u0438\u0442\u0435 serve.py \u0431\u0435\u0437 --no-run \u0438 \u043d\u0430 loopback.',
    'evals.more': '\u041a\u043e\u043c\u0430\u043d\u0434\u044b \u0438 \u043f\u0440\u043e\u0441\u0442\u0440\u0430\u043d\u0441\u0442\u0432\u0430 Orca',
    'evals.advControl': '\u041f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c \u0441\u0430\u043c\u0438 \u0442\u0435\u0441\u0442\u044b (\u0431\u0435\u0441\u043f\u043b\u0430\u0442\u043d\u043e)',
    'evals.advCompare': '\u0421\u0440\u0430\u0432\u043d\u0438\u0442\u044c \u0437\u0430\u043f\u0438\u0441\u0430\u043d\u043d\u044b\u0435 \u043f\u0440\u043e\u0433\u043e\u043d\u044b',
    'evals.advCheck': '\u041f\u0440\u043e\u0441\u0443\u0434\u0438\u0442\u044c \u0442\u0435\u043a\u0443\u0449\u0438\u0439 worktree \u0438 \u0437\u0430\u043f\u0438\u0441\u0430\u0442\u044c',
'evals.runHead': 'Проверка регрессии',
    'evals.runHint': 'Запуск выполняет run_eval.ps1 на этой машине: Control — бесплатно, Live — платный воркер, Compare — только чтение истории. Запуски разрешены только пока сервер слушает loopback; флаг --no-run их выключает.',
    'evals.runMeta': 'записано прогонов: {runs}',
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
    'unit.credits': 'кр.',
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

/* Rule kinds are internal ids ("task-over-30min"). A human reads the sentence;
   the id stays in the tooltip. */
function kindLabel(kind) {
  const key = `kind.${kind}`;
  const dict = I18N[state.lang] || I18N.en;
  return dict[key] || I18N.en[key] || kind;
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

/* Exact rubles for the detail panel: billing keeps four decimals, and the
   difference between 0.4 and 0.44 is a real one. */
function moneyExact(value) {
  if (value === null || value === undefined) return DASH;
  const n = Number(value);
  if (!Number.isFinite(n)) return DASH;
  return `${n.toFixed(4)} ${t('unit.rub')}`;
}

/* Tokens are read in millions; the exact figure lives in the task panel. */
function compactNum(value) {
  if (value === null || value === undefined) return DASH;
  const n = Number(value);
  if (!Number.isFinite(n)) return DASH;
  if (Math.abs(n) >= 1e6) return `${(n / 1e6).toFixed(2)}M`;
  if (Math.abs(n) >= 1e4) return `${(n / 1e3).toFixed(1)}k`;
  return String(Math.round(n));
}

function exactNum(value) {
  if (value === null || value === undefined) return DASH;
  const n = Number(value);
  if (!Number.isFinite(n)) return DASH;
  return String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, '\u2009');
}

function cellClass(...parts) {
  return parts.filter(Boolean).join(' ');
}

/* "2026-11-13" and "2026-11-18" -> "13.11 – 18.11.2026": the year once. */
function dayRange(from, to) {
  const a = String(from || '').split('-');
  const b = String(to || '').split('-');
  if (a.length !== 3 || b.length !== 3) return `${from || DASH} \u2013 ${to || DASH}`;
  const start = a[0] === b[0] ? `${a[2]}.${a[1]}` : `${a[2]}.${a[1]}.${a[0]}`;
  return `${start} \u2013 ${b[2]}.${b[1]}.${b[0]}`;
}

function shortTime(isoValue) {  if (!isoValue) return DASH;
  const text = String(isoValue);
  const match = text.match(/^(\d{4})-(\d{2})-(\d{2})T?(\d{2}:\d{2})?/);
  if (!match) return esc(text);
  return match[4] ? `${match[1]}-${match[2]}-${match[3]} ${match[4]}` : `${match[1]}-${match[2]}-${match[3]}`;
}

/* "2026-11-18T15:23" -> "18.11 15:23" */
function shortDateTime(isoValue) {
  if (!isoValue) return DASH;
  const text = String(isoValue);
  const match = text.match(/^(\d{4})-(\d{2})-(\d{2})T?(\d{2}:\d{2})?/);
  if (!match) return text;
  if (!match[4]) return `${match[3]}.${match[2]}`;
  return `${match[3]}.${match[2]} ${match[4]}`;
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
  const text = kinds.map((kind) => kindLabel(kind)).join(', ');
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

  ['cost-grain', 'money-grain'].forEach((id) => {
    const host = $(id);
    if (!host) return;
    host.addEventListener('click', (event) => {
      const button = event.target.closest('button[data-grain]');
      if (!button) return;
      state.costGrain = button.dataset.grain;
      syncCostGrain();
      if (state.data) {
        renderEfficiency();
        renderMoney();
      }
    });
  });

  $('money-top-table').addEventListener('click', (event) => {
    const row = event.target.closest('tr[data-key]');
    if (!row) return;
    setView('tasks');
    openTask(row.dataset.key);
  });

  const tip = $('chart-tip');
  if (tip) {
    tip.addEventListener('mouseenter', () => {
      if (tipHideTimer) {
        clearTimeout(tipHideTimer);
        tipHideTimer = null;
      }
    });
    tip.addEventListener('mouseleave', closeChartTip);
  }

  document.addEventListener('click', (event) => {
    if (!tip || tip.hidden) return;
    if (tip.contains(event.target)) return;
    if (event.target.closest && event.target.closest('.eff-band')) return;
    closeChartTip();
  });
  window.addEventListener('scroll', closeChartTip, { passive: true });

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
    const priceCell = event.target.closest('td.price-cell');
    if (priceCell) return; // price cell opens tip, not panel
    const row = event.target.closest('tr[data-key]');
    if (row) openTask(row.dataset.key);
  });
  $('task-table-wrap').addEventListener('mouseenter', (event) => {
    const priceCell = event.target.closest('td.price-cell');
    if (!priceCell) return;
    const key = priceCell.dataset.key;
    const row = state.data.ledger.find((r) => r.key === key);
    if (!row) return;
    openChartTip(priceTipCard(row), event.clientX, event.clientY);
  }, true);
  // mouseout, not mouseleave: leaving the cell for the tip itself must keep the card
  // open, and the pointer has to cross other cells to reach it.
  $('task-table-wrap').addEventListener('mouseout', (event) => {
    const priceCell = event.target.closest('td.price-cell');
    if (!priceCell) return;
    const to = event.relatedTarget;
    if (to && (to === priceCell || priceCell.contains(to))) return;
    if (to && to.closest && to.closest('#chart-tip')) return;
    scheduleChartTipClose();
  }, true);
  $('task-table-wrap').addEventListener('focusin', (event) => {
    const priceCell = event.target.closest('td.price-cell');
    if (!priceCell) return;
    const key = priceCell.dataset.key;
    const row = state.data.ledger.find((r) => r.key === key);
    if (!row) return;
    const rect = priceCell.getBoundingClientRect();
    openChartTip(priceTipCard(row), rect.left + rect.width / 2, rect.top + rect.height);
  });
  $('task-table-wrap').addEventListener('focusout', (event) => {
    const priceCell = event.target.closest('td.price-cell');
    if (priceCell) scheduleChartTipClose();
  });
  $('task-table-wrap').addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    const priceCell = event.target.closest('td.price-cell');
    if (priceCell) {
      event.preventDefault();
      return; // price cell doesn't open panel on Enter/Space
    }
    const row = event.target.closest('tr[data-key]');
    if (!row) return;
    event.preventDefault();
    openTask(row.dataset.key);
  });

  $('task-filters').addEventListener('input', onFilterInput);
  $('task-filters').addEventListener('change', onFilterInput);
  $('task-filters').addEventListener('click', (event) => {
    if (event.target.closest('[data-reset]')) {
      state.filters = { q: '', repo: '', outcome: '', mode: '', runtime: '', spec: '', minMax: '', maxMax: '' };
      renderTasks();
    }
  });

  $('scrim').addEventListener('click', closeTask);
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      closeChartTip();
      closeTask();
    }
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
    resizeTimer = setTimeout(() => {
      renderChart();
      renderViolationChart();
      renderEfficiency();
      renderMoney();
    }, 120);
  });

  syncDensityButtons();
  syncCostGrain();
  $('generated').textContent = t('app.loading');

  const initial = (location.hash || '').replace('#', '');
  const [initialView, ...rest] = initial.split('/');
  if (initialView === 'tasks' && rest.length) {
    state.pendingTask = decodeURIComponent(rest.join('/'));
  }
  // Same rule as the hashchange handler: `#projects/<repo>/spec/<name>` opens the
  // project, and a reload of that URL must not fall back to the index.
  if (initialView === 'projects' && rest.length >= 3 && rest[rest.length - 2] === 'spec') {
    state.project = decodeURIComponent(rest.slice(0, -2).join('/'));
  } else {
    state.project = initialView === 'projects' && rest.length ? decodeURIComponent(rest.join('/')) : null;
  }
  setView(VIEWS.includes(initialView) ? initialView : 'overview', false);
  /* A hash edited by hand (or a link pasted into the same tab) still switches
     the view instead of silently doing nothing. `#projects/<repo>` opens that
     project's page. */
  window.addEventListener('hashchange', () => {
    const raw = (location.hash || '').replace('#', '');
    const [view, ...parts] = raw.split('/');
    if (!VIEWS.includes(view)) return;
    
    /* Handle #projects/<repo>/spec/<name> */
    if (view === 'projects' && parts.length >= 3 && parts[parts.length - 2] === 'spec') {
      const repo = parts.slice(0, -2).join('/');
      state.project = decodeURIComponent(repo);
    } else {
      state.project = view === 'projects' && parts.length ? decodeURIComponent(parts.join('/')) : null;
    }
    
    setView(view, false);
  });
  loadData();
}

function syncCostGrain() {
  ['cost-grain', 'money-grain'].forEach((id) => {
    const host = $(id);
    if (!host) return;
    host.querySelectorAll('button[data-grain]').forEach((button) => {
      button.classList.toggle('on', button.dataset.grain === state.costGrain);
      button.setAttribute('aria-pressed', String(button.dataset.grain === state.costGrain));
    });
  });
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
  if (!state.data) return;
  if (view === 'overview') {
    renderChart();
    renderViolationChart();
    renderEfficiency();
  }
  if (view === 'money') renderMoney();
  if (view === 'projects') renderProjects();
}

async function loadData() {
  if (state.loading) return;
  state.loading = true;
  setStatusDot('loading');

  let body = null;
  try {
    const response = await fetch('/api/state', { cache: 'no-store' });
    body = await response.json();
    if (!response.ok) throw new Error(body.error || `HTTP ${response.status}`);
  } catch (error) {
    setStatusDot('error');
    showBanner('error-banner', t('app.loadError', { msg: error.message }));
    state.loading = false;
    return;
  }

  /* The payload is good from here on: a rendering problem must not be reported
     as a network failure, and one broken section must not blank the others. */
  state.data = body;
  decorateRows(body.ledger || []);
  hideBanner('error-banner');
  setStatusDot('ok');
  renderAll();
  /* The first setView ran before the payload existed and returned early, so the
     active view (a deep-linked project page, for instance) renders now. */
  setView(state.view, false);
  state.loading = false;
}

/* Old ledger rows carry no cost fields at all; a row without a priced billing
   is unknown, not free. Everything money-related hangs off this one flag. */
/* Same normalisation as serve.py: the ledger writes one spec three ways
   (`E:\\...\\specs\\x\\tasks.md`, `e:/x/tasks.md`, `.kiro/specs/x/tasks.md`), so
   the filter must group by the directory name, not the raw path. */
function specName(spec) {
  if (!spec) return '';
  const parts = String(spec).trim().split(/[\\/]+/).filter((part) => part && part !== '.');
  if (!parts.length) return '';
  if (parts[parts.length - 1].indexOf('.') !== -1) parts.pop();
  return parts.length ? parts[parts.length - 1] : '';
}

function decorateRows(rows) {
  rows.forEach((row) => {
    const priced = (row.costReported || 0) > 0;
    row.isPriced = priced;
    row.specName = specName(row.spec);
    row.costGateRub = priced
      ? (row.costGateRoutineRub || 0) + (row.costGateDeepRub || 0)
      : null;
  });
}

/* A server started before the billing fields existed returns no summary.cost.
   The view then shows dashes and an empty state instead of throwing. */
const EMPTY_COST = {
  totalRub: null, workRub: null, gateRoutineRub: null, gateDeepRub: null,
  pricedTasks: 0, rows: 0, unpricedTasks: 0, tasksWithCostField: 0,
  coveragePct: null, deepSharePct: null, foreignRequests: null,
  unfilteredTasks: 0, unfilteredRequests: null,
  pricedMergedTasks: 0, perMergedRub: null,
};

const EMPTY_TOKENS = {
  in: null, out: null, cache: null, total: null,
  tasksWithTokens: 0, tasksWithTokensMerged: 0, coveragePct: null, perMerged: null,
};

function summaryCost(summary) {
  return (summary && summary.cost) || EMPTY_COST;
}

function summaryTokens(summary) {
  return (summary && summary.tokens) || EMPTY_TOKENS;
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
/* freshness indicator (ledger vs Orca state) and build status         */
/* ------------------------------------------------------------------ */

/* The client is a generated bundle: say so when it is absent or older than
   its sources, and always with the command that fixes it. */
function renderBuildStatus(summary) {
  const banner = $('build-status');
  if (!banner) return;
  const build = summary && summary.build;
  if (build && build.status === 'ok') {
    banner.hidden = true;
    banner.textContent = '';
    return;
  }
  if (build && build.status === 'stale') {
    const changed = Array.isArray(build.changed) ? build.changed : [];
    banner.textContent = t('build.stale', { n: changed.length });
    banner.title = changed.join('\n');
    banner.hidden = false;
    return;
  }
  banner.textContent = t('build.missing');
  banner.title = (build && build.command) || 'npm run build';
  banner.hidden = false;
}

function renderFreshnessLine(summary) {
  const line = $('freshness-line');
  if (!summary || !summary.freshness) {
    line.hidden = true;
    return;
  }
  
  const fresh = summary.freshness;
  if (!fresh.stale) {
    line.hidden = true;
    return;
  }
  
  let text = '';
  let titleText = '';
  let severity = 'warn'; // 'warn' or 'quiet'
  
  if (fresh.status === 'unknown') {
    text = t('app.freshness.unknown');
    titleText = (fresh.warnings || []).join('; ');
    severity = 'warn';
  } else if (fresh.behind > 0) {
    text = t('app.freshness.behind', { 
      orcaTasks: fresh.orcaTasks, 
      ledgerRows: fresh.ledgerRows 
    });
    titleText = fresh.command || '';
    severity = 'warn';
  } else {
    text = t('app.freshness.stale', { 
      ledgerAt: shortDateTime(fresh.ledgerAt),
      orcaAt: shortDateTime(fresh.orcaAt)
    });
    titleText = fresh.command || '';
    severity = 'quiet';
  }
  
  line.textContent = text;
  line.title = titleText;
  line.className = 'freshness-line' + (severity === 'quiet' ? ' quiet' : '');
  
  if (fresh.command) {
    line.classList.add('clickable');
    line.dataset.copy = fresh.command;
    line.style.cursor = 'pointer';
  } else {
    line.classList.remove('clickable');
    delete line.dataset.copy;
    line.style.cursor = 'default';
  }
  
  line.hidden = false;
}

/* ------------------------------------------------------------------ */
/* render the overhead bucket (spend no task record owns)              */
/* ------------------------------------------------------------------ */

function renderAll() {
  const data = state.data;
  $('generated').textContent = t('app.generated', { time: shortTime(data.generatedAt) });
  
  /* Freshness indicator next to generated-at date */
  renderFreshnessLine(data.summary);
  renderBuildStatus(data.summary);
  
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

  /* One broken section reports itself and leaves the rest of the dashboard
     usable: a missing summary field must not cost the user the task table. */
  const failures = [];
  const guard = (name, fn) => {
    try {
      fn();
    } catch (error) {
      failures.push(`${name}: ${error.message}`);
    }
  };
  guard(t('tab.overview'), renderOverview);
  guard(t('tab.tasks'), renderTasks);
  guard(t('tab.money'), renderMoney);
  guard(t('tab.projects'), renderProjects);
  guard(t('tab.rules'), renderRules);
  guard(t('tab.evals'), renderEvals);
  guard(t('tab.review'), renderReview);

  if (failures.length) {
    const previous = data.warnings && data.warnings.length ? `${$('warn-banner').textContent}\n\n` : '';
    showBanner('warn-banner', previous + t('app.renderWarn', { list: failures.join('\n') }));
  }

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
  return `<div class="kpi" data-status="${esc(options.status || 'neutral')}"${options.valueTitle ? ` title="${esc(options.valueTitle)}"` : ''}>
    <div class="kpi-head">
      <span class="kpi-label"${options.title ? ` title="${esc(options.title)}"` : ''}>${esc(options.label)}</span>
      ${statusChip(options.status || 'neutral', options.statusLabel, options.title)}
    </div>
    <div class="kpi-value">${options.value}${options.unit ? `<small>${esc(options.unit)}</small>` : ''}</div>
    <div class="kpi-sub">${options.sub || ''}</div>
  </div>`;
}

/* ------------------------------------------------------------------ */
/* the money headline: one total, its split and the Kiro estimate      */
/* ------------------------------------------------------------------ */

const PRICING_FILE_HINT = '%USERPROFILE%\\.config\\opencode\\state\\harness-credits-pricing.json';
const PRICING_INVALID_PREFIX = 'credits-pricing-invalid:';

/* `credits-pricing-invalid:<field>` becomes { field }; the field is null when
   the warning carries none, and the whole result is null without the warning. */
function pricingInvalidWarning(warnings) {
  const hit = (Array.isArray(warnings) ? warnings : [])
    .find((item) => typeof item === 'string' && item.startsWith(PRICING_INVALID_PREFIX));
  if (hit === undefined) return null;
  return { field: hit.slice(PRICING_INVALID_PREFIX.length).trim() || null };
}

function unpricedReasonLabel(reason) {
  const key = `money.reason.${reason}`;
  const dict = I18N[state.lang] || I18N.en;
  return dict[key] || I18N.en[key] || String(reason);
}

/* "no rate for the date: 12 row(s), no date: 1 row(s)" from valuation.unpriced. */
function unpricedReasonList(valuation) {
  const counts = new Map();
  (valuation.unpriced || []).forEach((item) => {
    const reason = item.unpricedReason || 'unknown';
    counts.set(reason, (counts.get(reason) || 0) + 1);
  });
  return Array.from(counts, ([reason, n]) => t('money.heroReason', { reason: unpricedReasonLabel(reason), n }));
}

/* The estimate as the headline shows it. Everything it needs comes in as an
   argument: the credits block and the top-level warnings.
   Returns { line, kind, details }: `kind` is 'estimate' or 'problem' (or null
   when there is nothing to say), `details` goes into the expandable part. */
function valuationView(credits, warnings, pricingPath) {
  const path = pricingPath || PRICING_FILE_HINT;
  const status = (credits && credits.valuationStatus) || 'missing';
  const valuation = credits && credits.valuation;
  const view = { line: null, kind: null, details: [] };

  if (status === 'invalid') {
    const problem = pricingInvalidWarning(warnings);
    view.kind = 'problem';
    view.line = problem && problem.field
      ? t('money.valuationInvalid', { path, field: problem.field })
      : t('money.valuationInvalidNoField', { path });
    return view;
  }
  if (status !== 'ok') {
    // A missing price file is an empty state, not a fault, but the line must still
    // name the file the owner has to create.
    view.kind = 'estimate';
    view.line = t('money.valuationMissing', { path });
    return view;
  }
  if (!valuation || !(valuation.credits > 0)) return view;

  view.kind = 'estimate';
  view.details.push(t('money.valuationScope'));
  const scope = t('money.valuationScopeShort');
  const reasons = unpricedReasonList(valuation);

  if (!Number.isFinite(valuation.estimatedRub)) {
    view.line = t('money.heroEstimateNone', {
      credits: num(valuation.credits, 1), rows: int(valuation.rows),
    }) + ` \u00b7 ${scope}` + (reasons.length ? ` \u00b7 ${reasons.join(', ')}` : '');
    return view;
  }

  view.line = t('money.heroEstimate', {
    value: money(valuation.estimatedRub),
    estimated: num(valuation.estimatedCredits, 0),
    credits: num(valuation.credits, 1),
    estRows: int(valuation.estimatedRows),
    rows: int(valuation.rows),
  }) + ` \u00b7 ${scope}`;
  // Rates are shown only when the server sent them; nothing is reconstructed.
  const tooltip = [];
  (valuation.rateRefs || []).forEach((ref) => {
    if (!ref || !Number.isFinite(ref.usdPerCredit) || !Number.isFinite(ref.rubPerUsd)
      || !ref.tierValidFrom || !ref.fxValidFrom) return;
    view.details.push(t('money.detailRate', {
      usd: String(ref.usdPerCredit),
      tierDate: ref.tierValidFrom,
      fx: String(ref.rubPerUsd),
      fxDate: ref.fxValidFrom,
      credits: num(ref.credits, 0),
      rub: money(ref.rub),
    }));
    tooltip.push(`${ref.rateRef} \u00b7 ${t('money.tipRate', {
      usd: String(ref.usdPerCredit), tierDate: ref.tierValidFrom,
      fx: String(ref.rubPerUsd), fxDate: ref.fxValidFrom,
    })}`);
  });
  if (tooltip.length) view.title = tooltip.join(' | ');
  if (valuation.unpricedCredits > 0) {
    view.details.push(t('money.detailUnpriced', {
      credits: num(valuation.unpricedCredits, 0), n: (valuation.unpriced || []).length,
    }) + (reasons.length ? ` \u00b7 ${reasons.join(', ')}` : ''));
  }
  return view;
}

let heroDetailsOpen = false;
document.addEventListener('toggle', (event) => {
  const node = event.target;
  if (node && node.classList && node.classList.contains('kpi-detail')) heroDetailsOpen = node.open;
}, true);

/* One block for "how much was spent": the measured total (task bill plus spend
   no task record owns), its two parts and, apart and marked, the Kiro estimate.
   When an estimate exists, it is added to the hero value with ≈. */
function totalSpentCard(summary, warnings) {
  const cost = summaryCost(summary);
  const overhead = summary.overhead || {};
  // One pipeline for every "task bill" number on the page: the ledger rollup.
  // The server's overhead.taskBillRub is dispatch-window money and differs by
  // construction, so it is not used here.
  const taskRub = Number.isFinite(cost.totalRub) ? cost.totalRub : null;
  const unlinkedRub = overhead.totalRub ?? null;
  const measuredTotal = (taskRub === null && unlinkedRub === null)
    ? null
    : (taskRub || 0) + (unlinkedRub || 0);
  
  const measured = overhead.sessions - overhead.coveredSessions;
  const sessions = measured > 0 ? `${overhead.pricedSessions}/${measured}` : DASH;
  const pricingPath = (state.data && state.data.sources && state.data.sources.pricing) || PRICING_FILE_HINT;
  const view = valuationView(summary.credits, warnings, pricingPath);
  
  // Add Kiro estimate to hero value when it exists
  const valuation = summary.credits && summary.credits.valuation;
  const estimatedRub = (valuation && Number.isFinite(valuation.estimatedRub)) ? valuation.estimatedRub : null;
  const hasEstimate = estimatedRub !== null;
  const total = hasEstimate && measuredTotal !== null
    ? measuredTotal + estimatedRub
    : measuredTotal;
  const showApprox = hasEstimate;
  
  // The share is computed from the two numbers printed beside it, so the line
  // cannot contradict the hero it sits in.
  const sharePct = (measuredTotal && measuredTotal > 0 && unlinkedRub !== null)
    ? `${num((100 * unlinkedRub) / measuredTotal, 1)}%`
    : DASH;

  const missing = [];
  if (taskRub === null) missing.push(t('money.heroPartTasks'));
  if (unlinkedRub === null) missing.push(t('money.unlinked'));

  const lines = [
    ['', t('money.heroTasks', {
      label: t('money.heroPartTasks'), value: money(taskRub),
      priced: int(overhead.taskPricedRows), rows: int(overhead.taskRows),
    })],
    ['', t('money.heroOverhead', {
      label: t('money.unlinked'), value: money(unlinkedRub), sessions,
      share: sharePct,
    })],
  ];
  if (missing.length) lines.push(['is-missing', t('money.heroMissing', { parts: missing.join(', ') })]);
  if (view.line) lines.push([view.kind === 'problem' ? 'is-problem' : 'is-estimate', view.line, view.title || null]);

  const details = (unlinkedRub === null ? [] : [t('money.overheadTitle')]).concat(view.details);
  
  let heroTitle = t('money.heroTitle');
  if (hasEstimate && measuredTotal !== null) {
    heroTitle = t('money.heroTitleBoth', {
      measured: money(measuredTotal), estimated: money(estimatedRub),
    });
  }

  return `<div class="kpi kpi-hero" data-status="neutral">
    <div class="kpi-head">
      <span class="kpi-label" title="${esc(heroTitle)}">${esc(t('money.heroLabel'))}</span>
    </div>
    <div class="kpi-hero-body">
      <div class="kpi-value">${total === null ? DASH : `${showApprox ? '≈ ' : ''}${moneyCell(total)}<small>${esc(t('unit.rub'))}</small>`}</div>
      <ul class="kpi-lines">${lines.map(([cls, text, tip]) => `<li${cls ? ` class="${cls}"` : ''}${tip ? ` title="${esc(tip)}"` : ''}>${esc(text)}</li>`).join('')}</ul>
    </div>
    ${details.length ? `<details class="kpi-detail"${heroDetailsOpen ? ' open' : ''}>
      <summary>${esc(t('money.detailSummary'))}</summary>
      ${details.map((text) => `<p>${esc(text)}</p>`).join('')}
    </details>` : ''}
  </div>`;
}

function renderOverview() {
  const s = state.data.summary;
  const counts = s.counts;
  const work = s.workP90;
  const fix = s.fixShare;
  const violations = s.violations;
  const cost = summaryCost(s);

  const kinds = violations.byKind
    .filter((entry) => entry.count > 0)
    .sort((a, b) => b.count - a.count);
  const violationSub = kinds.length
    ? kinds.map((entry) => `${esc(kindLabel(entry.kind))} <span class="mono">${entry.count}</span>`).join(' \u00b7 ')
    : t('viol.none');

  const cards = [
    kpiCard({
      label: t('overview.merged'),
      value: int(counts.merged),
      status: 'neutral',
      sub: t('overview.mergedSub', {
        rows: counts.rows, merged: counts.merged, active: counts.active, closed: counts.closed,
      }),
      title: t('overview.mergedTitle'),
    }),
    kpiCard({
      label: t('overview.workP90'),
      value: num(work.value, 1),
      unit: t('unit.min'),
      status: work.status,
      sub: t('overview.workSub', { limit: num(work.limit, 0), n: work.n, rows: counts.rows }),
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
  ];

  /* The one money headline goes first and spans the row; the per-merge average
     stays a small card because it is a rate, not a second total. */
  cards.unshift(totalSpentCard(s, state.data.warnings));
  cards.push(kpiCard({
    label: t('overview.perMerge'),
    value: moneyCell(cost.perMergedRub),
    unit: t('unit.rub'),
    status: 'neutral',
    sub: t('overview.perMergeSub', { n: cost.pricedMergedTasks }),
    title: t('overview.perMergeTitle'),
  }));

  $('kpis').innerHTML = cards.join('');

  const window = s.window || {};
  const period = $('kpi-period');
  if (period) {
    period.textContent = window.from && window.to
      ? t('overview.period', {
        range: dayRange(window.from, window.to), days: window.days, rows: window.rows,
      })
      : t('overview.periodEmpty');
  }

  /* Specs on disk line */
  const specsOnDisk = s.specsOnDisk || {};
  const specsLine = $('overview-specs-line');
  if (specsLine) {
    if (specsOnDisk.count > 0) {
      specsLine.hidden = false;
      const key = specsOnDisk.stale > 0 ? 'overview.specsOnDiskStale' : 'overview.specsOnDisk';
      const params = { count: specsOnDisk.count, undispatched: specsOnDisk.undispatched };
      if (specsOnDisk.stale > 0) params.stale = specsOnDisk.stale;
      const statusClass = specsOnDisk.stale > 0 ? 'warn' : '';
      specsLine.innerHTML = `<span class="${statusClass}">${esc(t(key, params))}</span> <a href="#projects">${esc(t('overview.specsLink'))}</a>`;
    } else {
      specsLine.hidden = true;
    }
  }

  const worst = [work.status, fix.status, violations.status].includes('red') ? 'red'
    : [work.status, fix.status, violations.status].includes('yellow') ? 'yellow' : 'green';

  /* The verdict names the limit it is talking about: a bare "limit exceeded"
     sends the reader hunting through the cards for the number. */
  const checks = [
    { status: work.status, text: t('verdict.listWork', { value: num(work.value, 1), limit: num(work.limit, 0) }) },
    { status: fix.status, text: t('verdict.listFix', { value: num(fix.value, 1), limit: num(fix.limit, 0) }) },
    { status: violations.status, text: t('verdict.listViol', { value: int(violations.total) }) },
  ];
  const flagged = checks.filter((check) => check.status !== 'green');
  const detail = flagged.length
    ? flagged.map((check) => check.text).join(' \u00b7 ')
    : t('verdict.allOk');

  $('verdict-line').innerHTML = chip(worst, t(`verdict.${worst}`));
  $('verdict-detail').textContent = detail;
  $('verdict-limits').textContent = t('verdict.limitsNote', {
    work: num(work.limit, 0), fix: num(fix.limit, 0),
  });
  $('verdict-limits').title = t('verdict.limitsSource', {
    work: num(work.limit, 0), fix: num(fix.limit, 0),
  });
  $('chip-legend').innerHTML = ['red', 'yellow', 'green'].map((status) =>
    `<span class="legend-item"><i class="swatch swatch-${status}"></i>${esc(t(`legend.${status}`))}</span>`).join('');

  renderEfficiency();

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

function niceStep(max, floor = 1) {
  const raw = Math.max(floor, max) / 4;
  const power = Math.pow(10, Math.floor(Math.log10(raw)));
  const scaled = raw / power;
  const mult = scaled <= 1 ? 1 : scaled <= 2 ? 2 : scaled <= 5 ? 5 : 10;
  return Math.max(floor, mult * power);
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

    chartBand(svg, { x: M.l + index * groupWidth, y: M.t, width: groupWidth, height: ih },
      tipCard(bucket.key, String(bucket.merged), t('chart.rowsSub', { n: bucket.total }), [
        [t('chart.mergedLegend'), String(bucket.merged)],
        [t('chart.fixLegend'), String(bucket.fix)],
      ]));

    if (bucket.merged === 0 && bucket.fix === 0) {
      svg.appendChild(svgEl('rect', {
        class: 'bar-empty', x: center - barWidth - gap / 2, y: M.t + ih - 1.5,
        width: barWidth * 2 + gap, height: 1.5, rx: 1,
      }));
    }
    const mergedHeight = Math.max(bucket.merged > 0 ? 1.5 : 0, (bucket.merged / yMax) * ih);
    if (mergedHeight > 0) {
      svg.appendChild(svgEl('rect', {
        class: 'bar-merged', x: mergedX, y: y(bucket.merged),
        width: barWidth, height: mergedHeight, rx: 2,
      }));
    }
    const fixHeight = Math.max(bucket.fix > 0 ? 1.5 : 0, (bucket.fix / yMax) * ih);
    if (fixHeight > 0) {
      svg.appendChild(svgEl('rect', {
        class: 'bar-fix', x: fixX, y: y(bucket.fix),
        width: barWidth, height: fixHeight, rx: 2,
      }));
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

    const label = kindLabel(entry.kind);
    svg.appendChild(svgEl('text', {
      x: 2, y: rowY + 16, class: 'label',
    }, label.length > 32 ? label.slice(0, 31) + '\u2026' : label));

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

    chartBand(svg, { x: M.l, y: rowY, width: barSpace, height: rowHeight },
      tipCard(kindLabel(entry.kind), String(entry.count), null, [
        [t('viol.colRule'), entry.ruleIds.length ? entry.ruleIds.join(', ') : t('viol.ownerNone')],
      ]));

    svg.appendChild(svgEl('rect', {
      x: M.l,
      y: barY,
      width,
      height: barH,
      rx: 2,
      class: 'bar-viol' + (entry.registered ? '' : ' unregistered'),
    }));

    svg.appendChild(svgEl('text', {
      x: W - 4, y: rowY + 16, 'text-anchor': 'end', class: 'value',
    }, String(entry.count)));
  });

  host.appendChild(svg);
}

const MIN_COST_SAMPLE = 8;

/* ------------------------------------------------------------------ */
/* money: spend chart, efficiency block, Money view                    */
/* ------------------------------------------------------------------ */

/* Bars are rubles spent per bucket (work + gates stacked); the line is what a
   single merged task cost in that bucket. Money only ever comes from rows whose
   billing was priced, so the coverage travels with every caption. */
function renderCostChart(opts) {
  const host = $(opts.host);
  if (!host) return false;
  host.innerHTML = '';
  const all = state.costGrain === 'week' ? state.data.summary.weeks : state.data.summary.days;
  const windowed = visibleBuckets(all);
  const buckets = windowed.buckets;
  const grainLabel = state.costGrain === 'week' ? t('chart.weekly') : t('chart.daily');
  const legend = $(opts.legend);
  const caption = $(opts.caption);

  // Build overhead per bucket from perDay
  const overhead = state.data.summary.overhead;
  const overheadPerBucket = {};
  if (overhead && overhead.perDay && overhead.perDay.length > 0) {
    buckets.forEach((bucket) => {
      const bucketStart = bucket.start;
      const bucketEnd = bucket.end || bucket.start;
      const daysInBucket = overhead.perDay.filter((day) => {
        return day.at >= bucketStart && day.at <= bucketEnd;
      });
      const overheadSum = daysInBucket.reduce((sum, day) => {
        const sessionRub = day.sessionRub || 0;
        const residualRub = day.residualRub || 0;
        return sum + sessionRub + residualRub;
      }, 0);
      overheadPerBucket[bucket.key] = overheadSum;
    });
  }

  const hasAnyOverhead = Object.values(overheadPerBucket).some((val) => val > 0);
  const pricedBuckets = buckets.filter((bucket) => (bucket.cost || 0) > 0 || (overheadPerBucket[bucket.key] || 0) > 0);
  if (!pricedBuckets.length) {
    host.innerHTML = `<p class="chart-empty">${esc(t('eff.noCost'))}</p>`;
    if (legend) legend.innerHTML = '';
    if (caption) caption.textContent = '';
    return false;
  }

  const W = hostWidth(host, 720);
  const H = opts.height || 210;
  const M = { l: 48, r: 54, t: 10, b: 26 };
  const iw = W - M.l - M.r;
  const ih = H - M.t - M.b;

  const maxCost = Math.max(...pricedBuckets.map((bucket) => 
    (bucket.cost || 0) + (overheadPerBucket[bucket.key] || 0)));
  const costStep = niceStep(maxCost, 1);
  const costMax = costStep * Math.max(1, Math.ceil(maxCost / costStep));

  const perMerge = pricedBuckets.map((bucket) => (
    bucket.pricedMerged > 0 ? bucket.cost / bucket.pricedMerged : null));
  const perValues = perMerge.filter((value) => value !== null);
  const maxPer = perValues.length ? Math.max(...perValues) : 0;
  const perStep = niceStep(Math.max(maxPer, 0.0001), 0.01);
  const perMax = perStep * Math.max(1, Math.ceil(maxPer / perStep));

  const yCost = (value) => M.t + ih - (value / costMax) * ih;
  const yPer = (value) => M.t + ih - (value / perMax) * ih;

  const svg = svgEl('svg', {
    viewBox: `0 0 ${W} ${H}`, width: W, height: H,
    preserveAspectRatio: 'xMidYMid meet', role: 'img',
    'aria-label': t('eff.aria', { grain: grainLabel }),
  });

  for (let value = 0; value <= costMax + 1e-9; value += costStep) {
    const yy = yCost(value);
    svg.appendChild(svgEl('line', {
      class: value === 0 ? 'axis-line' : 'grid-line',
      x1: M.l, x2: W - M.r, y1: yy, y2: yy,
    }));
    svg.appendChild(svgEl('text', { x: M.l - 6, y: yy + 3.5, 'text-anchor': 'end' }, String(Math.round(value))));
  }

  const groupWidth = iw / pricedBuckets.length;
  const barWidth = Math.max(4, Math.min(26, groupWidth * 0.45));
  const baseY = M.t + ih;

  pricedBuckets.forEach((bucket, index) => {
    const center = M.l + index * groupWidth + groupWidth / 2;
    const work = bucket.costWork || 0;
    const gate = bucket.costGate || 0;
    const overheadCost = overheadPerBucket[bucket.key] || 0;

    const tipRows = [
      [t('eff.legendWork'), `${moneyCell(work)} ${t('unit.rub')}`],
      [t('eff.legendGate'), `${moneyCell(gate)} ${t('unit.rub')}`],
    ];
    
    if (overheadCost > 0) {
      tipRows.push([t('money.overheadLegend'), `${moneyCell(overheadCost)} ${t('unit.rub')}`]);
    }
    
    tipRows.push([t('money.colPerMergeShort'), bucket.pricedMerged ? `${moneyCell((bucket.cost || 0) / bucket.pricedMerged)} ${t('unit.rub')}` : DASH]);

    chartBand(svg, { x: M.l + index * groupWidth, y: M.t, width: groupWidth, height: ih },
      tipCard(bucket.key,
        bucket.priced ? `${moneyCell(bucket.cost || 0)} ${t('unit.rub')}` : DASH,
        t('chart.pricedSub', { priced: bucket.priced || 0, rows: bucket.total || 0 }), tipRows));

    if (work > 0) {
      const height = Math.max(1, (work / costMax) * ih);
      svg.appendChild(svgEl('rect', {
        class: 'bar-merged', x: center - barWidth / 2, y: baseY - height,
        width: barWidth, height, rx: 2,
      }));
    }
    if (gate > 0) {
      const height = Math.max(1, (gate / costMax) * ih);
      svg.appendChild(svgEl('rect', {
        class: 'bar-fix', x: center - barWidth / 2, y: baseY - (work / costMax) * ih - height,
        width: barWidth, height, rx: 2,
      }));
    }
    if (overheadCost > 0) {
      const stackedSoFar = (work + gate) / costMax * ih;
      const height = Math.max(1, (overheadCost / costMax) * ih);
      svg.appendChild(svgEl('rect', {
        class: 'bar-overhead', x: center - barWidth / 2, y: baseY - stackedSoFar - height,
        width: barWidth, height, rx: 2,
      }));
    }

    svg.appendChild(svgEl('text', {
      x: center, y: H - 8, 'text-anchor': 'middle', class: 'label',
    }, bucket.key));
  });

  const points = pricedBuckets
    .map((bucket, index) => ({ x: M.l + index * groupWidth + groupWidth / 2, value: perMerge[index] }))
    .filter((point) => point.value !== null);
  /* A single priced bucket is a number, not a trend: no line, no right axis. */
  const showLine = points.length > 1;

  if (showLine) {
    for (let value = 0; value <= perMax + 1e-9; value += perStep) {
      const yy = yPer(value);
      const label = value >= 10 ? String(Math.round(value)) : value.toFixed(2).replace(/0+$/, '').replace(/\.$/, '');
      svg.appendChild(svgEl('text', {
        x: W - M.r + 6, y: yy + 3.5, 'text-anchor': 'start', class: 'value dim',
      }, label));
    }
    svg.appendChild(svgEl('polyline', {
      class: 'cost-line',
      points: points.map((point) => `${point.x},${yPer(point.value)}`).join(' '),
    }));
    points.forEach((point, index) => {
      const bucket = pricedBuckets.filter((item, i) => perMerge[i] !== null)[index];
      const dot = svgEl('circle', { class: 'cost-dot', cx: point.x, cy: yPer(point.value), r: 2.6 });
      dot.appendChild(svgEl('title', {}, `${bucket.key}: ${num(point.value, 2)} ${t('unit.rub')} \u00b7 ${bucket.pricedMerged}/${bucket.merged}`));
      svg.appendChild(dot);
    });
  }

  host.appendChild(svg);

  if (legend) {
    legend.innerHTML =
      `<span><i class="swatch swatch-merged"></i>${esc(t('eff.legendWork'))}</span>` +
      `<span><i class="swatch swatch-fix"></i>${esc(t('eff.legendGate'))}</span>` +
      (hasAnyOverhead ? `<span><i class="swatch swatch-overhead"></i>${esc(t('money.overheadLegend'))}</span>` : '') +
      (showLine ? `<span><i class="swatch swatch-line"></i>${esc(t('eff.legendLine'))}</span>` : '');
  }

  const cost = summaryCost(state.data.summary);
  const coverage = t('eff.coverageNote', { priced: cost.pricedTasks, rows: cost.tasksWithCostField });
  const thin = cost.pricedTasks < MIN_COST_SAMPLE || pricedBuckets.length < 2
    ? ` \u00b7 ${t('eff.thin', { tasks: cost.pricedTasks, buckets: pricedBuckets.length })}`
    : '';
  if (caption) {
    const base = t(showLine ? 'eff.caption' : 'eff.captionBars', { grain: grainLabel, coverage });
    caption.innerHTML = esc(base) + esc(thin);
  }
  return true;
}

/* Efficiency as a percentage per day. The index is server-side (see
   bucket_efficiency): 100% minus the average of three frictions — rework share,
   share of tasks over the 30 min box, share with a continuation after a gate —
   each saturating at half the bucket. Money and tokens are partial-coverage
   data, so they ride in the tooltip and the day card instead of moving the
   score. The median is the reference: above it the day was better than typical. */
function medianOf(values) {
  const sorted = [...values].sort((a, b) => a - b);
  if (!sorted.length) return null;
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

function efficiencyDays() {
  return (state.data.summary.days || []).filter((bucket) => bucket.eff !== null && bucket.eff !== undefined);
}

function renderEfficiencyTrend() {
  const host = $('chart-cost');
  const legend = $('cost-legend');
  const scale = $('eff-scale');
  host.innerHTML = '';
  host.classList.remove('ready');

  const days = efficiencyDays();
  if (days.length < 2) {
    host.innerHTML = `<p class="chart-empty">${esc(t('eff.notEnough'))}</p>`;
    if (legend) legend.innerHTML = '';
    if (scale) scale.textContent = '';
    return;
  }

  const median = medianOf(days.map((bucket) => bucket.eff));
  $('eff-median').textContent = t('eff.medianShort', { value: num(median, 0) });

  const W = Math.max(320, host.clientWidth || 640);
  const H = 210;
  const M = { l: 42, r: 46, t: 14, b: 24 };
  const iw = W - M.l - M.r;
  const ih = H - M.t - M.b;

  /* Band of 45-75 on a 0-100 axis is a straight line; the window is padded and
     rounded so the shape reads, while labels keep real percentages. */
  const values = days.map((bucket) => bucket.eff);
  let lo = Math.max(0, Math.floor((Math.min(...values) - 8) / 10) * 10);
  let hi = Math.min(100, Math.ceil((Math.max(...values) + 8) / 10) * 10);
  if (hi - lo < 30) {
    const centre = (hi + lo) / 2;
    lo = Math.max(0, Math.round((centre - 15) / 5) * 5);
    hi = Math.min(100, lo + 30);
  }
  const y = (percent) => M.t + ih - ((percent - lo) / (hi - lo)) * ih;
  const zeroY = y(median);

  const svg = svgEl('svg', {
    width: W, height: H, viewBox: `0 0 ${W} ${H}`, class: 'svg',
    role: 'img', 'aria-label': t('eff.aria'),
  });

  const defs = svgEl('defs');
  const clipPos = svgEl('clipPath', { id: `eff-pos-${Math.random().toString(36).slice(2, 8)}` });
  clipPos.appendChild(svgEl('rect', { x: M.l, y: M.t, width: iw, height: Math.max(0, zeroY - M.t) }));
  const clipNeg = svgEl('clipPath', { id: `eff-neg-${Math.random().toString(36).slice(2, 8)}` });
  clipNeg.appendChild(svgEl('rect', {
    x: M.l, y: zeroY, width: iw, height: Math.max(0, M.t + ih - zeroY),
  }));
  defs.appendChild(clipPos);
  defs.appendChild(clipNeg);
  svg.appendChild(defs);

  const ticks = svgEl('g', { class: 'ticks series-in' });
  const tickStep = Math.max(5, Math.round((hi - lo) / 4 / 5) * 5);
  for (let tick = lo; tick <= hi + 1e-9; tick += tickStep) {
    const yy = y(tick);
    ticks.appendChild(svgEl('line', { class: 'grid-line', x1: M.l, x2: W - M.r, y1: yy, y2: yy }));
    ticks.appendChild(svgEl('text', {
      x: M.l - 8, y: yy, 'text-anchor': 'end', 'dominant-baseline': 'central', class: 'label',
    }, `${Math.round(tick)}%`));
  }
  svg.appendChild(ticks);

  const step = iw / Math.max(1, days.length - 1);
  const points = days.map((bucket, index) => ({
    bucket,
    x: M.l + index * step,
    y: y(bucket.eff),
  }));

  const series = svgEl('g', { class: 'series series-in' });
  /* Fill from the median up and down, so "better than typical" has a colour. */
  if (points.length > 1) {
    const base = points.map((point) => `${point.x},${point.y}`).join('L');
    const areaPath = `M${points[0].x},${zeroY}L${base}L${points[points.length - 1].x},${zeroY}Z`;
    const areaPos = svgEl('path', { class: 'eff-area pos', d: areaPath });
    areaPos.setAttribute('clip-path', `url(#${clipPos.getAttribute('id')})`);
    const areaNeg = svgEl('path', { class: 'eff-area neg', d: areaPath });
    areaNeg.setAttribute('clip-path', `url(#${clipNeg.getAttribute('id')})`);
    series.appendChild(areaPos);
    series.appendChild(areaNeg);
  }

  svg.appendChild(svgEl('line', {
    class: 'eff-zero', x1: M.l, x2: W - M.r, y1: zeroY, y2: zeroY,
  }));

  if (points.length > 1) {
    series.appendChild(svgEl('polyline', {
      class: 'eff-line',
      points: points.map((point) => `${point.x},${point.y}`).join(' '),
    }));
  }

  const last = points[points.length - 1];
  series.appendChild(svgEl('circle', { class: 'eff-last-ring', cx: last.x, cy: last.y, r: 5 }));
  series.appendChild(svgEl('circle', { class: 'eff-last-dot', cx: last.x, cy: last.y, r: 2.5 }));
  series.appendChild(svgEl('text', {
    class: 'eff-last-label', x: Math.min(W - M.r + 8, last.x + 10),
    y: Math.max(M.t + 8, last.y - 9), 'text-anchor': 'start',
  }, `${num(last.bucket.eff, 0)}%`));
  svg.appendChild(series);

  /* Crosshair: hairline + ring on the hovered day, keyboard included. */
  const cursor = svgEl('g', { class: 'cursor' });
  const curLine = svgEl('line', { class: 'cur-line', y1: M.t, y2: M.t + ih, x1: 0, x2: 0 });
  const curRing = svgEl('circle', { class: 'cur-ring', r: 5, cx: 0, cy: 0 });
  const curDot = svgEl('circle', { class: 'cur-dot', r: 2, cx: 0, cy: 0 });
  cursor.appendChild(curLine);
  cursor.appendChild(curRing);
  cursor.appendChild(curDot);
  svg.appendChild(cursor);

  function showCursor(point) {
    curLine.setAttribute('x1', point.x);
    curLine.setAttribute('x2', point.x);
    curRing.setAttribute('cx', point.x);
    curRing.setAttribute('cy', point.y);
    curDot.setAttribute('cx', point.x);
    curDot.setAttribute('cy', point.y);
    cursor.classList.add('show');
  }
  function hideCursor() {
    cursor.classList.remove('show');
  }

  const bandWidth = Math.max(20, step);
  points.forEach((point) => {
    const tip = dayTipHtml(point.bucket, median);

    const band = svgEl('rect', {
      class: 'eff-band',
      x: Math.max(M.l, point.x - bandWidth / 2), y: M.t,
      width: Math.min(bandWidth, W - M.r - Math.max(M.l, point.x - bandWidth / 2)),
      height: ih,
      'data-day': point.bucket.start,
    });
    band.addEventListener('mouseenter', (event) => {
      showCursor(point);
      openChartTip(tip, event.clientX, event.clientY);
    });
    band.addEventListener('mouseleave', () => {
      hideCursor();
      scheduleChartTipClose();
    });
    band.addEventListener('click', (event) => {
      showCursor(point);
      openChartTip(tip, event.clientX, event.clientY);
    });
    svg.appendChild(band);

    const group = svgEl('g', {
      class: 'eff-point',
      tabindex: '0',
      role: 'button',
      'aria-label': t('eff.pointAria', {
        date: point.bucket.start, value: num(point.bucket.eff, 1),
      }),
    });
    group.appendChild(svgEl('circle', {
      cx: point.x, cy: point.y, r: 3, class: 'eff-dot',
      fill: point.bucket.eff >= median ? 'var(--pos)' : 'var(--neg)',
    }));
    group.appendChild(svgEl('text', {
      x: point.x, y: H - 8, 'text-anchor': 'middle', class: 'label',
    }, point.bucket.key));
    group.addEventListener('focus', () => {
      showCursor(point);
      const box = band.getBoundingClientRect();
      openChartTip(tip, box.left + box.width / 2, box.top + 20);
    });
    group.addEventListener('blur', () => {
      hideCursor();
      closeChartTip();
    });
    svg.appendChild(group);
  });

  host.appendChild(svg);
  requestAnimationFrame(() => host.classList.add('ready'));

  if (legend) {
    legend.innerHTML =
      `<span><i class="swatch swatch-under"></i>${esc(t('eff.aboveMedian'))}</span>` +
      `<span><i class="swatch swatch-over"></i>${esc(t('eff.belowMedian'))}</span>` +
      `<span><i class="swatch swatch-line"></i>${esc(t('eff.medianLine', { value: num(median, 0) }))}</span>` +
      `<span class="legend-hint">${esc(t('eff.hoverHint'))}</span>`;
  }
  if (scale) {
    scale.innerHTML = esc(t('eff.scale'));
    scale.title = t('eff.scaleWeights');
  }
}

const FACTOR_LABEL = {
  rework: 'eff.factorRework',
  time: 'eff.factorTime',
  cont: 'eff.factorCont',
  viol: 'eff.factorViol',
  gate: 'eff.factorGate',
};

function factorValue(key, raw) {
  if (key === 'time') return t('eff.factorTimeValue', { n: num(raw, 0) });
  return `${Math.round(raw * 100)}%`;
}

/* Hover tip: the day's facts in one card, plus the sentence for an agent brief. */
function dayTipHtml(bucket, median) {
  const delta = median === null ? null : bucket.eff - median;
  const share = (part, whole) => (whole ? `${Math.round((100 * part) / whole)}%` : DASH);
  const factors = Object.entries(bucket.effFactors || {})
    .sort((a, b) => b[1].penalty - a[1].penalty);
  const facts = [
    [t('eff.detailMerged'), `${int(bucket.merged)} / ${int(bucket.total)}`],
    [t('eff.detailRework'), `${int(bucket.fix)} \u00b7 ${share(bucket.fix, bucket.total)}`],
    [t('eff.detailUnder30'), bucket.workCount >= 5 ? t('eff.factorTimeValue', { n: num(bucket.workSum / bucket.workCount, 0) }) : DASH],
    [t('eff.detailCont'), `${int(bucket.contTasks)} \u00b7 ${share(bucket.contTasks, bucket.total)}`],
    [t('eff.detailViol'), `${int(bucket.violationRows)} \u00b7 ${share(bucket.violationRows, bucket.total)}`],
    [t('eff.detailCost'), bucket.pricedMerged > 0 ? money(bucket.cost) : DASH],
    [t('eff.detailTokens'), bucket.tokensMerged > 0 ? compactNum(bucket.tokens) : DASH],
  ];
  const brief = t('eff.brief', {
    date: bucket.start,
    value: num(bucket.eff, 1),
    median: median === null ? DASH : num(median, 0),
    merged: int(bucket.merged),
    total: int(bucket.total),
    fix: int(bucket.fix),
    over30: int(bucket.workCount >= 5 ? Math.round(bucket.workSum / bucket.workCount) : 0),
    cont: int(bucket.contTasks),
    viol: int(bucket.violationRows),
    cost: bucket.pricedMerged > 0 ? money(bucket.cost) : DASH,
    tokens: bucket.tokensMerged > 0 ? compactNum(bucket.tokens) : DASH,
  });

  const bars = factors.map(([key, factor]) => `
    <div class="tip-factor">
      <span class="tf-label">${esc(t(FACTOR_LABEL[key] || key))}</span>
      <span class="tf-val mono">${esc(factorValue(key, factor.raw))}</span>
      <span class="tf-bar"><i style="width:${Math.round(factor.penalty * 100)}%"></i></span>
    </div>`).join('');

  return `<div class="tip-head">
      <span class="tip-date mono">${esc(bucket.start)}</span>
      <span class="tip-score mono">${num(bucket.eff, 1)}<small>%</small></span>
    </div>
    ${delta === null ? '' : `<div class="tip-delta ${delta >= 0 ? 'up' : 'down'}">${delta >= 0 ? '\u25b2' : '\u25bc'} ${num(Math.abs(delta), 1)} ${esc(t('eff.points'))} ${esc(t('eff.vsMedian'))}</div>`}
    <div class="tip-factors-head">${esc(t('eff.factorsHead'))}</div>
    <div class="tip-factors">${bars}</div>
    <dl class="tip-facts">
      ${facts.map(([label, value]) => `<div><dt>${esc(label)}</dt><dd class="mono">${value}</dd></div>`).join('')}
    </dl>
    <button type="button" class="copy-btn" data-copy="${esc(brief)}">${esc(t('app.copy'))}</button>`;
}

/* One tip shape for every chart: a head line, an optional value, and rows. */
function tipCard(title, value, sub, rows) {
  return `<div class="tip-head">
      <span class="tip-date mono">${esc(title)}</span>
      ${value ? `<span class="tip-score mono">${value}</span>` : ''}
    </div>
    ${sub ? `<div class="tip-delta">${esc(sub)}</div>` : ''}
    ${rows && rows.length ? `<dl class="tip-facts">
      ${rows.map(([label, text]) => `<div><dt>${esc(label)}</dt><dd class="mono">${text}</dd></div>`).join('')}
    </dl>` : ''}`;
}

/* Price cell tooltip: breaks down the combined ≈ total into OpenCode exact and
   Kiro estimate with rate ref, or shows the reason when one or both are missing. */
function priceTipCard(row) {
  const costRub = row.costRub || 0;
  const creditsRub = (row.creditsEstimate && row.creditsEstimate.rub) || 0;
  const total = costRub + creditsRub;
  const hasEstimate = row.creditsEstimate && row.creditsEstimate.rub !== null;
  const hasCost = row.isPriced;
  const hasReason = row.creditsEstimate && row.creditsEstimate.reason;
  const reasonText = (code) => t('money.reason.' + code);
  const rub = (value) => `${moneyCell(value)} ${t('unit.rub')}`;

  const rows = [];
  if (hasCost && hasEstimate) {
    rows.push(['', `\u2248 ${rub(total)}`]);
    rows.push([t('money.tipExact'), rub(costRub)]);
    rows.push([t('money.tipEstimate'), rub(creditsRub)]);
    rows.push(['', `${num(row.credits || 0, 2)} ${t('unit.credits')}, ${row.creditsEstimate.rateRef || ''}`]);
  } else if (hasCost) {
    rows.push([t('money.tipExact'), rub(costRub)]);
    rows.push([t('money.tipEstimate'), hasReason ? reasonText(row.creditsEstimate.reason) : t('money.tipNoEstimate')]);
  } else if (hasEstimate) {
    rows.push([t('money.tipExact'), t('money.tipUnknownExact')]);
    rows.push([t('money.tipEstimate'), rub(creditsRub)]);
    rows.push(['', `${num(row.credits || 0, 2)} ${t('unit.credits')}, ${row.creditsEstimate.rateRef || ''}`]);
  } else {
    rows.push(['', hasReason ? reasonText(row.creditsEstimate.reason) : t('value.notPriced')]);
  }

  // The native title used to carry the role split; the card carries it now.
  if (hasCost) {
    rows.push([t('money.tipWork'), rub(row.costWorkRub)]);
    rows.push([t('money.tipGates'), rub(row.costGateRub)]);
  }

  return tipCard(t('money.tipPriceTitle'), null, null, rows);
}


/* A column that carries a tip: the whole slice is the target, not the bar. The
   tip is pinned next to the pointer once, so it never chases the hand. */
function chartBand(svg, box, html) {
  const band = svgEl('rect', {
    class: 'col-hover',
    x: box.x, y: box.y, width: Math.max(8, box.width), height: Math.max(8, box.height),
  });
  const open = (event) => openChartTip(html, event.clientX, event.clientY);
  band.addEventListener('mouseenter', open);
  band.addEventListener('click', open);
  band.addEventListener('mouseleave', scheduleChartTipClose);
  svg.appendChild(band);
  return band;
}

/* The tip is pinned next to the pointer, not to the column: a card anchored to
   a wide band sits a whole column away from the hand, and the close delay runs
   out before the pointer arrives. 16px away is always one short move. */
function openChartTip(html, x, y) {
  if (tipHideTimer) {
    clearTimeout(tipHideTimer);
    tipHideTimer = null;
  }
  const tip = $('chart-tip');
  tip.innerHTML = html;
  tip.hidden = false;
  placeChartTip(x, y);
}

function placeChartTip(x, y) {
  const tip = $('chart-tip');
  if (tip.hidden) return;
  const box = tip.getBoundingClientRect();
  const gap = 16;
  let left = x + gap;
  let top = y + gap;
  if (left + box.width > window.innerWidth - 8) left = x - box.width - gap;
  if (top + box.height > window.innerHeight - 8) top = y - box.height - gap;
  tip.style.left = `${Math.round(Math.max(8, left))}px`;
  tip.style.top = `${Math.round(Math.max(8, top))}px`;
}

function closeChartTip() {
  if (tipHideTimer) {
    clearTimeout(tipHideTimer);
    tipHideTimer = null;
  }
  const tip = $('chart-tip');
  if (tip) tip.hidden = true;
}

/* The tip holds a copy button, so it must survive the trip from the band to the
   card: leaving a band schedules a close, entering the tip cancels it. */
function scheduleChartTipClose() {
  if (tipHideTimer) clearTimeout(tipHideTimer);
  tipHideTimer = setTimeout(closeChartTip, 260);
}

function renderEfficiency() {
  if (!state.data) return;
  const cost = summaryCost(state.data.summary);
  const tokens = summaryTokens(state.data.summary);
  const days = efficiencyDays();
  const median = medianOf(days.map((bucket) => bucket.eff));
  const last = days.length ? days[days.length - 1] : null;
  const delta = median !== null && last ? last.eff - median : null;

  const covered = cost.coveragePct === null ? DASH : `${num(cost.coveragePct, 0)}%`;
  const stats = [
    ['eff.statMedian', median === null ? DASH : `${num(median, 0)}%`,
      t('eff.statMedianNote', { n: days.length })],
    ['eff.statLast', last ? `${num(last.eff, 1)}%` : DASH,
      delta === null ? DASH : t('eff.statLastNote', {
        sign: delta >= 0 ? '+' : '\u2212', value: num(Math.abs(delta), 1),
      })],
    ['overview.fixShare', num(state.data.summary.fixShare.value, 0) + '%',
      t('eff.statReworkNote', { limit: num(state.data.summary.fixShare.limit, 0) })],
    ['eff.statCostPerMerge', money(cost.perMergedRub),
      t('eff.statCostNote', { n: cost.pricedMergedTasks })],
    ['eff.statPriced', covered,
      t('eff.coverageNote', { priced: cost.pricedTasks, rows: cost.tasksWithCostField })],
  ];

  $('eff-stats').innerHTML = stats.map(([label, value, note]) => `
    <div class="eff-stat">
      <div class="k">${esc(t(label))}</div>
      <div class="v">${value}</div>
      <div class="n">${esc(note)}</div>
    </div>`).join('');

  renderEfficiencyTrend();
}


/* Projects: an index of repositories and a page per repository. The route is
   #projects/<repo>, so a project can grow its own charts without touching the
   index. Money follows the same rules as everywhere: priced rows only, a dash
   where nothing was priced. */
function projectSpecs(repo) {
  return (state.data.summary.specs || []).filter((spec) => spec.repo === repo);
}

function projectRows(repo) {
  return state.data.ledger.filter((row) => row.repo === repo);
}

function projectTotals(project) {
  const hasTotal = project.totalRub !== null && project.totalRub !== undefined;
  const hasCost = project.costRub !== null && project.costRub !== undefined;
  const hasCredits = project.creditsRub !== null && project.creditsRub !== undefined;
  
  let spend, spendTitle;
  if (hasTotal) {
    spend = `≈ ${moneyCell(project.totalRub)}`;
    const parts = [
      hasCost
        ? `${'OpenCode'} ${moneyCell(project.costRub)} ${t('unit.rub')}`
        : `${'OpenCode'} ${t('money.notMeasured')}`,
      project.overheadRub !== null && project.overheadRub !== undefined
        ? `${t('projects.overheadLabel')} ${moneyCell(project.overheadRub)} ${t('unit.rub')}`
        : `${t('projects.overheadLabel')} ${t('money.notMeasured')}`,
      hasCredits
        ? `${'Kiro'} ≈ ${moneyCell(project.creditsRub)} ${t('unit.rub')}`
        : `${'Kiro'} ${t('money.notMeasured')}`,
    ];
    spendTitle = parts.join(' \u00b7 ');
  } else if (hasCost) {
    spend = moneyCell(project.costRub);
    spendTitle = undefined;
  } else {
    spend = null;
    spendTitle = undefined;
  }
  
  const hasPerMerge = project.perMergedRub !== null && project.perMergedRub !== undefined;
  const perMerge = hasPerMerge
    ? (hasCredits ? `≈ ${moneyCell(project.perMergedRub)}` : moneyCell(project.perMergedRub))
    : DASH;
  const perMergeTitle = hasPerMerge ? t('overview.perMergeTitle') : t('money.notMeasured');
  
  return [
    [t('projects.total'), spend, t('unit.rub'), t('projects.totalSubOne', { specs: project.specs }), spendTitle],
    [t('projects.perMerge'), perMerge, t('unit.rub'), t('projects.perMergeSub', { n: project.pricedMerged }), perMergeTitle],
    [t('projects.tasksKpi'), int(project.tasks), '', t('projects.tasksSub', { merged: project.merged, specs: project.specs }), undefined],
    [t('projects.pricedKpi'), int(project.priced), '', t('projects.pricedSub', { priced: project.priced, tasks: project.tasks }), undefined],
  ].map(([label, value, unit, sub, valueTitle]) => kpiCard({
    label, value, unit: unit || undefined, status: 'neutral', sub, valueTitle,
  })).join('');
}

function projectOverheadLine(project) {
  const hasSessions = project.overheadSessions !== null && project.overheadSessions !== undefined;
  const hasRub = project.overheadRub !== null && project.overheadRub !== undefined;
  const hasCredits = project.overheadCredits !== null && project.overheadCredits !== undefined;
  if (!hasSessions && !hasRub && !hasCredits) {
    return `<p class="project-overhead dim">${esc(t('projects.overheadNoData'))}</p>`;
  }
  const parts = [];
  if (hasRub) parts.push(`${moneyCell(project.overheadRub)} ${t('unit.rub')}`);
  if (hasCredits) parts.push(`${num(project.overheadCredits, 2)} ${t('unit.credits')}`);
  if (hasSessions) parts.push(`${int(project.overheadSessions)} ${t('projects.sessions')}`);
  const title = t('projects.overheadTitle', {
    priced: int(project.overheadPricedSessions),
    sessions: int(project.overheadSessions),
  });
  return `<p class="project-overhead" title="${esc(title)}">${esc(t('projects.overheadLabel'))}: ${esc(parts.join(' \u00b7 '))}</p>`;
}

function renderProjects() {
  if (!state.data) return;
  const projects = state.data.summary.projects || [];
  const index = $('projects-index');
  const detail = $('projects-detail');
  const grid = $('projects-grid');

  if (!projects.length) {
    index.hidden = false;
    detail.hidden = true;
    grid.innerHTML = `<p class="empty-cell">${esc(t('projects.empty'))}</p>`;
    return;
  }

  const repo = state.project;
  const project = repo ? projects.find((item) => item.repo === repo) : null;

  if (!project) {
    index.hidden = false;
    detail.hidden = true;
    const missing = repo
      ? `<p class="caption">${esc(t('projects.missing', { repo }))}</p>`
      : '';
    grid.innerHTML = missing + projects.map((item) => {
      const hasTotal = item.totalRub !== null && item.totalRub !== undefined;
      const hasCost = item.costRub !== null && item.costRub !== undefined;
      const hasCredits = item.creditsRub !== null && item.creditsRub !== undefined;
      
      let spend, spendTitle;
      if (hasTotal) {
        spend = `≈ ${moneyCell(item.totalRub)} ${t('unit.rub')}`;
        spendTitle = [
          hasCost
            ? `${'OpenCode'} ${moneyCell(item.costRub)} ${t('unit.rub')}`
            : `${'OpenCode'} ${t('money.notMeasured')}`,
          item.overheadRub !== null && item.overheadRub !== undefined
            ? `${t('projects.overheadLabel')} ${moneyCell(item.overheadRub)} ${t('unit.rub')}`
            : `${t('projects.overheadLabel')} ${t('money.notMeasured')}`,
          hasCredits
            ? `${'Kiro'} ≈ ${moneyCell(item.creditsRub)} ${t('unit.rub')}`
            : `${'Kiro'} ${t('money.notMeasured')}`,
        ].join(' · ');
      } else if (hasCost) {
        spend = `${moneyCell(item.costRub)} ${t('unit.rub')}`;
        spendTitle = '';
      } else {
        spend = DASH;
        spendTitle = '';
      }
      
      const hasPerMerge = item.perMergedRub !== null && item.perMergedRub !== undefined;
      const per = hasPerMerge && hasCredits ? `≈ ${moneyCell(item.perMergedRub)} ${t('unit.rub')}` : 
                  hasPerMerge ? `${moneyCell(item.perMergedRub)} ${t('unit.rub')}` : DASH;
      
      /* Count specs on disk for this project */
      const specsOnDisk = state.data?.summary?.specsOnDisk;
      const projectSpecs = specsOnDisk?.items?.filter((s) => s.repo === item.repo) || [];
      const specsDiskCount = projectSpecs.length;
      const undispatchedCount = projectSpecs.filter((s) => !s.dispatched).length;
      
      const specsInfo = specsDiskCount > 0 && undispatchedCount > 0
        ? ` (${undispatchedCount} ${t('projects.specNotDispatched').toLowerCase()})`
        : specsDiskCount > 0
        ? ` (${specsDiskCount})`
        : '';
      
      const hasRub = item.overheadRub !== null && item.overheadRub !== undefined;
      const hasCred = item.overheadCredits !== null && item.overheadCredits !== undefined;
      const overheadCompact = (hasRub || hasCred)
        ? `<div class="pc-row dim"><span>${esc(t('projects.overheadLabel'))}</span><span class="mono">${
          hasRub ? `${moneyCell(item.overheadRub)} ${t('unit.rub')}` : `${num(item.overheadCredits, 2)} ${t('unit.credits')}`
        }</span></div>`
        : '';
      
      return `<a class="project-card" href="#projects/${encodeURIComponent(item.repo)}" ${spendTitle ? `title="${esc(spendTitle)}"` : ''}>
        <div class="pc-head">
          <span class="pc-name">${esc(item.repo)}</span>
          <span class="pc-go" aria-hidden="true">→</span>
        </div>
        <div class="pc-spend">${spend}</div>
        <div class="pc-row"><span>${esc(t('projects.tasksKpi'))}</span><span class="mono">${int(item.tasks)}</span></div>
        <div class="pc-row"><span>${esc(t('projects.perMerge'))}</span><span class="mono">${per}</span></div>
        <div class="pc-row"><span>${esc(t('projects.pricedKpi'))}</span><span class="mono">${int(item.priced)} / ${int(item.tasks)}</span></div>
        ${overheadCompact}
        <div class="pc-row dim"><span>${esc(t('projects.specsCount', { n: item.specs }))}${specsInfo}</span><span class="mono">${item.tokens === null ? DASH : compactNum(item.tokens)}</span></div>
      </a>`;
    }).join('');
    return;
  }

  index.hidden = true;
  detail.hidden = false;
  $('project-title').textContent = project.repo;
  $('project-meta').textContent = t('projects.meta', {
    tasks: project.tasks, merged: project.merged, specs: project.specs,
  });
  $('project-kpis').innerHTML = projectTotals(project);
  $('project-overhead').innerHTML = projectOverheadLine(project);

  const specs = projectSpecs(project.repo);
  $('project-specs-count').textContent = t('projects.specsCount', { n: specs.length });
  $('project-specs').innerHTML = specs.length
    ? `<table><thead><tr>
        <th>${esc(t('money.colSpec'))}</th>
        <th class="num">${esc(t('money.colTasks'))}</th>
        <th class="num">${esc(t('money.colMerged'))}</th>
        <th class="num">${esc(t('money.colPricedShort'))}</th>
        <th class="num">${esc(t('projects.colSpent'))}</th>
        <th class="num">${esc(t('money.colPerMergeShort'))}</th>
        <th class="num">${esc(t('money.colTokensShort'))}</th>
      </tr></thead><tbody>
      ${specs.map((spec) => {
        const hasTotal = spec.totalRub !== null && spec.totalRub !== undefined;
        const hasCost = spec.costRub !== null && spec.costRub !== undefined;
        const hasCredits = spec.creditsRub !== null && spec.creditsRub !== undefined;
        
        let spent, spentTitle;
        if (hasTotal) {
          spent = `≈ ${moneyCell(spec.totalRub)}`;
          const parts = [];
          if (hasCost) parts.push(`OpenCode ${moneyCell(spec.costRub)} ₽`);
          if (hasCredits) parts.push(`Kiro ≈ ${moneyCell(spec.creditsRub)} ₽`);
          spentTitle = parts.join(' · ');
        } else if (hasCost) {
          spent = moneyCell(spec.costRub);
          spentTitle = '';
        } else {
          spent = `<span class="dim">${DASH}</span>`;
          spentTitle = '';
        }
        
        const hasPerMerge = spec.perMergedRub !== null && spec.perMergedRub !== undefined;
        const perMerge = hasPerMerge && hasCredits ? `≈ ${moneyCell(spec.perMergedRub)}` : 
                        hasPerMerge ? moneyCell(spec.perMergedRub) : `<span class="dim">${DASH}</span>`;
        
        return `<tr>
          <td class="strong">${esc(spec.name || t('money.noSpec'))}</td>
          <td class="num">${int(spec.tasks)}</td>
          <td class="num">${int(spec.merged)}</td>
          <td class="num ${spec.priced ? '' : 'dim'}">${int(spec.priced)}</td>
          <td class="num ${hasTotal || hasCost ? '' : 'dim'}" ${spentTitle ? `title="${esc(spentTitle)}"` : ''}>${spent}</td>
          <td class="num ${hasPerMerge ? '' : 'dim'}">${perMerge}</td>
          <td class="num dim">${spec.tokens === null ? DASH : compactNum(spec.tokens)}</td>
        </tr>`;
      }).join('')}
      </tbody></table>`
    : `<p class="empty-cell">${esc(t('money.specsEmpty'))}</p>`;

  renderProjectSpecsOnDisk(project.repo);
  renderProjectChart(project);
}

/* Render specs on disk table for a project page */
function renderProjectSpecsOnDisk(repo) {
  const container = $('project-specs-disk');
  if (!container) return;
  
  const specsOnDisk = state.data?.summary?.specsOnDisk;
  if (!specsOnDisk || !specsOnDisk.items) {
    container.hidden = true;
    return;
  }

  const projectSpecs = specsOnDisk.items.filter((item) => item.repo === repo);
  
  if (!projectSpecs.length) {
    container.hidden = true;
    return;
  }

  container.hidden = false;
  $('project-specs-disk-count').textContent = t('projects.specsCount', { n: projectSpecs.length });
  
  const hash = window.location.hash;
  const match = hash.match(/#projects\/([^/]+)\/spec\/(.+)$/);
  const highlightSpec = match && decodeURIComponent(match[2]);

  const tbody = projectSpecs.map((spec) => {
    const markers = [];
    if (!spec.dispatched) markers.push(`<span class="spec-marker not-dispatched">${esc(t('projects.specNotDispatched'))}</span>`);
    if (spec.stale) markers.push(`<span class="spec-marker stale">${esc(t('projects.specStale'))}</span>`);
    if (spec.inProgress > 0) markers.push(`<span class="spec-marker in-progress">${esc(t('projects.specInProgress'))}</span>`);
    
    const markersHtml = markers.length ? `<div class="spec-markers">${markers.join('')}</div>` : '';
    const progress = spec.inProgress > 0 ? `<strong>${spec.done}/${spec.total}</strong>` : `${spec.done}/${spec.total}`;
    const mtime = spec.mtime ? spec.mtime.slice(0, 10) : DASH;
    const rowClass = highlightSpec === spec.spec ? 'spec-row highlighted' : 'spec-row';
    const rowId = `spec-${spec.spec}`;

    return `<tr class="${rowClass}" id="${rowId}">
      <td class="strong">${esc(spec.spec)}</td>
      <td class="num">${progress}</td>
      <td>${esc(spec.mode || DASH)}</td>
      <td class="mono dim">${mtime}</td>
      <td>${markersHtml}</td>
    </tr>`;
  }).join('');

  $('project-specs-disk-table').innerHTML = `<table><thead><tr>
    <th>${esc(t('projects.colSpec'))}</th>
    <th class="num">${esc(t('projects.colProgress'))}</th>
    <th>${esc(t('projects.colMode'))}</th>
    <th>${esc(t('projects.colMtime'))}</th>
    <th>${esc(t('projects.colStatus'))}</th>
  </tr></thead><tbody>${tbody}</tbody></table>`;

  /* Scroll to highlighted spec after render */
  if (highlightSpec) {
    setTimeout(() => {
      const row = document.getElementById(`spec-${highlightSpec}`);
      if (row) {
        row.scrollIntoView({ behavior: 'smooth', block: 'center' });
      } else {
        /* Spec not found, show message */
        const msg = document.createElement('p');
        msg.className = 'caption';
        msg.style.color = 'var(--warn)';
        msg.textContent = t('projects.specNotFound', { name: highlightSpec });
        container.insertBefore(msg, container.firstChild);
      }
    }, 100);
  }
}

/* One chart per project page, computed from that project's own rows: merged
   tasks per day with the priced rubles of that day in the tooltip. */
function renderProjectChart(project) {
  const host = $('project-chart');
  const caption = $('project-chart-caption');
  const note = $('project-chart-note');
  if (!host) return;
  host.innerHTML = '';

  const rows = projectRows(project.repo);
  const byDay = new Map();
  rows.forEach((row) => {
    const day = (row.createdAtParsed || '').slice(0, 10);
    if (!day) return;
    const bucket = byDay.get(day) || { day, merged: 0, total: 0, cost: 0, priced: 0 };
    bucket.total += 1;
    if (row.outcome === 'merged') bucket.merged += 1;
    if (row.isPriced) {
      bucket.cost += row.costRub || 0;
      bucket.priced += 1;
    }
    byDay.set(day, bucket);
  });

  const days = [...byDay.values()].sort((a, b) => a.day.localeCompare(b.day)).slice(-14);
  if (!days.length) {
    host.innerHTML = `<p class="chart-empty">${esc(t('projects.chartEmpty'))}</p>`;
    if (caption) caption.textContent = '';
    if (note) note.textContent = '';
    return;
  }

  const W = Math.max(320, host.clientWidth || 640);
  const H = 180;
  const M = { l: 36, r: 12, t: 12, b: 24 };
  const iw = W - M.l - M.r;
  const ih = H - M.t - M.b;
  const max = Math.max(1, ...days.map((day) => day.merged));
  const step = niceStep(max, 1);
  const top = step * Math.ceil(max / step);
  const y = (value) => M.t + ih - (value / top) * ih;

  const svg = svgEl('svg', {
    width: W, height: H, viewBox: `0 0 ${W} ${H}`, class: 'svg', role: 'img',
    'aria-label': t('projects.chartAria', { repo: project.repo }),
  });

  for (let tick = 0; tick <= top + 1e-9; tick += step) {
    const yy = y(tick);
    svg.appendChild(svgEl('line', { class: 'grid-line', x1: M.l, x2: W - M.r, y1: yy, y2: yy }));
    svg.appendChild(svgEl('text', { x: M.l - 8, y: yy, 'text-anchor': 'end', 'dominant-baseline': 'central', class: 'label' }, String(Math.round(tick))));
  }

  const groupWidth = iw / days.length;
  const barWidth = Math.min(26, Math.max(4, groupWidth * 0.5));
  days.forEach((day, index) => {
    const center = M.l + index * groupWidth + groupWidth / 2;
    const height = Math.max(day.merged > 0 ? 2 : 0, (day.merged / top) * ih);
    chartBand(svg, { x: M.l + index * groupWidth, y: M.t, width: groupWidth, height: ih },
      tipCard(day.day, String(day.merged), null, [
        [t('money.colMerged'), `${int(day.merged)} / ${int(day.total)}`],
        [t('eff.detailCost'), day.priced ? money(day.cost) : DASH],
      ]));

    svg.appendChild(svgEl('rect', {
      class: 'bar-merged', x: center - barWidth / 2, y: M.t + ih - height,
      width: barWidth, height, rx: 2,
    }));
    svg.appendChild(svgEl('text', { x: center, y: H - 8, 'text-anchor': 'middle', class: 'label' }, day.day.slice(8)));
  });

  host.appendChild(svg);

  if (note) note.textContent = t('projects.chartNote', { n: days.length });
  if (caption) {
    caption.textContent = t('projects.chartCaption', {
      merged: project.merged, tasks: project.tasks,
    });
  }
}

function renderMoney() {
  if (!state.data) return;
  const summary = state.data.summary;
  const cost = summaryCost(summary);
  const credits = summary.credits || {};
  const overhead = summary.overhead || {};
  const kpis = $('money-kpis');
  const note = $('money-note');

  $('money-total').innerHTML = totalSpentCard(summary, state.data.warnings);

  if (!cost.pricedTasks) {
    $('money-roles-caption').textContent = '';
    kpis.innerHTML = `<div class="empty-state" style="grid-column:1/-1">
      <h3>${esc(t('money.empty'))}</h3>
      <p>${esc(t('money.emptyBody'))}</p>
    </div>`;
    $('money-chart').innerHTML = '';
    $('money-legend').innerHTML = '';
    $('money-caption').textContent = '';
    $('money-top-count').textContent = '';
    $('money-top-table').innerHTML = `<p class="empty-cell">${esc(t('money.empty'))}</p>`;
    note.textContent = '';
    renderOverhead();
    return;
  }

  const pct = (value, total) => (total ? `${num((100 * value) / total, 0)}%` : DASH);
  const total = cost.totalRub;

  /* The three role cards split the task part only. They sit under a caption that
     says so, and none of them is a total of its own. */
  $('money-roles-caption').textContent = t('money.rolesCaption', {
    total: money(total),
    priced: cost.pricedTasks,
    rows: cost.tasksWithCostField,
    unpriced: cost.unpricedTasks,
  });

  kpis.innerHTML = [
    kpiCard({
      label: t('money.work'),
      value: moneyCell(cost.workRub),
      unit: t('unit.rub'),
      status: 'neutral',
      sub: `${pct(cost.workRub || 0, total)} \u00b7 ${t('eff.legendWork')}`,
    }),
    kpiCard({
      label: t('money.gateRoutine'),
      value: moneyCell(cost.gateRoutineRub),
      unit: t('unit.rub'),
      status: 'neutral',
      sub: `${pct(cost.gateRoutineRub || 0, total)} \u00b7 ${t('eff.legendGate')}`,
    }),
    kpiCard({
      label: t('money.gateDeep'),
      value: moneyCell(cost.gateDeepRub),
      unit: t('unit.rub'),
      status: 'neutral',
      sub: t('money.deepSub', { pct: cost.deepSharePct === null ? DASH : `${num(cost.deepSharePct, 0)}%` }),
    }),
  ].join('');

  const noteItems = [
    credits.tasksWithCredits
      ? t('money.creditsNote', { value: `${num(credits.total, 2)} ${t('unit.credits')}` })
      : '',
    cost.unfilteredTasks
      ? t('money.unfilteredNote', {
        tasks: cost.unfilteredTasks,
        req: cost.unfilteredRequests === null ? DASH : int(cost.unfilteredRequests),
      })
      : '',
  ];

  // Overhead note
  if (overhead.pricedDays > 0) {
    noteItems.push(t('money.overheadNote', { priced: overhead.pricedDays }));
  }
  if (overhead.account) {
    noteItems.push(t('money.overheadAccount', {
      balance: moneyCell(overhead.account.balanceRub),
      date: overhead.account.at,
      total: moneyCell(overhead.account.providerTotalRub),
    }));
  }

  note.textContent = noteItems.filter(Boolean).join(' ');

  $('money-permerge').textContent = cost.perMergedRub === null
    ? ''
    : t('money.perMergeStat', { value: money(cost.perMergedRub) });

  renderCostChart({
    host: 'money-chart', legend: 'money-legend', caption: 'money-caption', height: 240,
  });

  const rows = state.data.ledger
    .filter((row) => row.isPriced)
    .sort((a, b) => (b.costRub || 0) - (a.costRub || 0))
    .slice(0, 10);

  $('money-top-count').textContent = t('money.topCount', { n: cost.pricedTasks });
  $('money-top-table').innerHTML = `<table><thead><tr>
      <th>${esc(t('money.colTask'))}</th><th>${esc(t('money.colRepo'))}</th><th>${esc(t('money.colOutcome'))}</th>
      <th class="num">${esc(t('money.colTotal'))}</th><th class="num">${esc(t('money.colWork'))}</th>
      <th class="num">${esc(t('money.colGate'))}</th><th class="num">${esc(t('money.colTokens'))}</th>
    </tr></thead><tbody>
    ${rows.map((row) => `<tr data-key="${esc(row.key)}" tabindex="0">
      <td class="strong">${esc(row.task)}</td>
      <td class="dim">${esc(row.repo)}</td>
      <td>${outcomeBadge(row.outcome)}</td>
      <td class="num" title="${esc(moneyExact(row.costRub))}">${moneyCell(row.costRub)}</td>
      <td class="num dim">${moneyCell(row.costWorkRub)}</td>
      <td class="num dim">${moneyCell(row.costGateRub)}</td>
      <td class="num dim">${compactNum(row.tokensIn)}</td>
    </tr>`).join('')}
    </tbody></table>`;

  $('money-caption').innerHTML += ` \u00b7 ${esc(cost.foreignRequests
    ? t('money.foreign', { n: cost.foreignRequests })
    : t('money.foreignNone'))}`;

  renderOverhead();
  renderSpecs();
}

/* Overhead: top sessions, gaps table. Shows empty state when no overhead data. */
function renderOverhead() {
  const overhead = state.data?.summary?.overhead;
  const overheadPanel = $('money-overhead-panel');
  const gapsPanel = $('money-gaps-panel');
  const overheadHost = $('money-overhead');
  const gapsHost = $('money-gaps');
  const overheadCount = $('money-overhead-count');
  const gapsCount = $('money-gaps-count');

  if (!overhead || (overhead.totalRub == null && (!overhead.topSessions || overhead.topSessions.length === 0))) {
    if (overheadPanel) overheadPanel.style.display = 'none';
    if (gapsPanel) gapsPanel.style.display = 'none';
    return;
  }

  // Show panels
  if (overheadPanel) overheadPanel.style.display = '';
  if (gapsPanel) gapsPanel.style.display = '';

  // Top sessions table
  if (overheadHost && overhead.topSessions && overhead.topSessions.length > 0) {
    const sessions = overhead.topSessions;
    if (overheadCount) {
      overheadCount.textContent = t('money.topSessionsCount', { n: overhead.sessions });
    }

    overheadHost.innerHTML = `<table><thead><tr>
        <th>${esc(t('money.colDate'))}</th>
        <th>${esc(t('money.colAgent'))}</th>
        <th>${esc(t('money.colModel'))}</th>
        <th>${esc(t('money.colRepo'))}</th>
        <th>${esc(t('money.colTitle'))}</th>
        <th class="num">${esc(t('money.colTotal'))}</th>
        <th class="num">${esc(t('col.tokensIn'))}</th>
        <th class="num">${esc(t('col.tokensOut'))}</th>
        <th class="num">${esc(t('col.cache'))}</th>
        <th class="num" title="${esc(t('money.colShareTitle'))}">${esc(t('money.colShare'))}</th>
      </tr></thead><tbody>
      ${sessions.map((row) => {
        const costDisplay = row.priced 
          ? moneyCell(row.costRub) 
          : (row.unpricedReason === 'covered-by-residual' 
            ? `<span class="dim" title="${esc(row.unpricedReason)}">${esc(t('money.coveredByResidual'))}</span>`
            : `<span class="dim" title="${esc(row.unpricedReason || '')}">${esc(t('money.notMeasured'))}</span>`);
        
        const share = row.priced && overhead.sessionRub && overhead.sessionRub > 0
          ? num((100 * row.costRub) / overhead.sessionRub, 1) + '%'
          : DASH;
        
        const modelDisplay = row.model ? esc(row.model) : DASH;
        const hotChip = row.hot ? ` <span class="chip chip-red hot">${esc(t('money.hot'))}</span>` : '';
        
        const tokensInDisplay = row.tokensIn === 0 && row.tokensOut > 0
          ? `<span class="dim" title="${esc(t('field.tokensMissing'))}">${esc(t('money.notMeasured'))}</span>`
          : (row.tokensIn !== null ? compactNum(row.tokensIn) : DASH);

        return `<tr>
          <td class="mono dim">${esc(row.at)}</td>
          <td class="dim">${esc(row.agent || DASH)}</td>
          <td class="dim">${modelDisplay}</td>
          <td class="dim">${esc(row.repo || DASH)}</td>
          <td style="max-width:300px;white-space:normal">${esc(row.title || DASH)}${hotChip}</td>
          <td class="num">${costDisplay}</td>
          <td class="num dim">${tokensInDisplay}</td>
          <td class="num dim">${row.tokensOut !== null ? compactNum(row.tokensOut) : DASH}</td>
          <td class="num dim">${row.cacheRead !== null ? compactNum(row.cacheRead) : DASH}</td>
          <td class="num dim">${share}</td>
        </tr>`;
      }).join('')}
      </tbody></table>`;
  } else if (overheadHost) {
    overheadHost.innerHTML = `<p class="empty-cell">${esc(t('money.overheadEmpty'))}</p>
      <pre class="empty-cell" style="font-size:11px;background:#f8f8f8;padding:8px;border-radius:4px;margin-top:8px">${esc(t('money.overheadEmptyCommand'))}</pre>`;
    if (overheadCount) overheadCount.textContent = '';
  }

  // Gaps table
  if (gapsHost && overhead.gaps && overhead.gaps.length > 0) {
    const gaps = overhead.gaps;
    if (gapsCount) {
      gapsCount.textContent = t('money.gapsCount', { n: gaps.length });
    }

    gapsHost.innerHTML = `<table><thead><tr>
        <th>${esc(t('money.colDate'))}</th>
        <th class="num">${esc(t('money.colProvider'))}</th>
        <th class="num">${esc(t('money.colTask'))}</th>
        <th class="num">${esc(t('money.colResidual'))}</th>
      </tr></thead><tbody>
      ${gaps.map((row) => `<tr>
        <td class="mono dim">${esc(row.at)}</td>
        <td class="num">${moneyCell(row.providerTotalRub)}</td>
        <td class="num dim">${moneyCell(row.taskRub)}</td>
        <td class="num ${(row.residualRub || 0) < 0 ? 'viol' : ''}">${moneyCell(row.residualRub)}</td>
      </tr>`).join('')}
      </tbody></table>`;
  } else if (gapsHost) {
    gapsHost.innerHTML = `<p class="empty-cell">${esc(t('money.overheadEmpty'))}</p>`;
    if (gapsCount) gapsCount.textContent = '';
  }
}

/* Cost per spec: the same honesty rules as the task list - sums only over priced
   rows, coverage in the header, a dash where nothing was priced. */
function renderSpecs() {
  const host = $('money-specs');
  if (!host) return;
  const specs = state.data.summary.specs || [];
  const count = $('money-specs-count');
  const note = $('money-specs-note');

  if (!specs.length) {
    host.innerHTML = `<p class="empty-cell">${esc(t('money.specsEmpty'))}</p>`;
    if (count) count.textContent = '';
    if (note) note.textContent = '';
    return;
  }

  const priced = specs.filter((spec) => spec.costRub !== null);
  const totalPriced = priced.reduce((sum, spec) => sum + spec.costRub, 0);
  const tasks = specs.reduce((sum, spec) => sum + spec.tasks, 0);

  if (count) count.textContent = t('money.specsCount', { tasks, specs: specs.length });
  if (note) {
    note.textContent = t('money.specsCaption', {
      priced: priced.length,
      specs: specs.length,
      avg: priced.length ? money(totalPriced / priced.length) : DASH,
    });
  }

  host.innerHTML = `<table><thead><tr>
      <th>${esc(t('money.colSpec'))}</th>
      <th class="num">${esc(t('money.colTasks'))}</th>
      <th class="num">${esc(t('money.colMerged'))}</th>
      <th class="num">${esc(t('money.colPricedShort'))}</th>
      <th class="num">${esc(t('money.colSpent'))}</th>
      <th class="num">${esc(t('money.colPerMergeShort'))}</th>
      <th class="num">${esc(t('money.colTokensShort'))}</th>
    </tr></thead><tbody>
    ${specs.map((spec) => {
    const name = spec.name || t('money.noSpec');
    const spent = spec.costRub === null ? `<span class="dim">${DASH}</span>` : moneyCell(spec.costRub);
    const perMerge = spec.perMergedRub === null ? `<span class="dim">${DASH}</span>` : moneyCell(spec.perMergedRub);
    return `<tr>
        <td class="strong" style="white-space:normal;max-width:340px">
          <div>${esc(name)}</div>
          <div class="dim" style="font-size:11px">${esc(spec.repo)}</div>
        </td>
        <td class="num">${int(spec.tasks)}</td>
        <td class="num">${int(spec.merged)}</td>
        <td class="num ${spec.priced ? '' : 'dim'}">${int(spec.priced)}</td>
        <td class="num" title="${esc(spec.costRub === null ? t('value.notPriced') : moneyExact(spec.costRub))}">${spent}</td>
        <td class="num ${spec.perMergedRub === null ? 'dim' : ''}" title="${esc(t('money.colPerMergeShort'))}">${perMerge}</td>
        <td class="num dim">${spec.tokens === null ? DASH : compactNum(spec.tokens)}</td>
      </tr>`;
  }).join('')}
    </tbody></table>`;
}

/* ------------------------------------------------------------------ */
/* tasks                                                               */
/* ------------------------------------------------------------------ */

function rubTitle(row) {
  if (!row.isPriced) return t('value.notPriced');
  const parts = [];
  if (row.costWorkRub !== null && row.costWorkRub !== undefined) {
    parts.push(`${fieldLabel('costWorkRub')} ${money(row.costWorkRub)}`);
  }
  if (row.costGateRub !== null && row.costGateRub !== undefined) {
    parts.push(`${fieldLabel('costGateRoutineRub')} + ${fieldLabel('costGateDeepRub')} ${money(row.costGateRub)}`);
  }
  return parts.length ? parts.join(' \u00b7 ') : t('value.notPriced');
}

function creditsTitle(row) {
  const parts = [];
  if (row.creditsWork !== null && row.creditsWork !== undefined) {
    parts.push(`${fieldLabel('creditsWork')} ${num(row.creditsWork, 3)} ${t('unit.credits')}`);
  }
  if (row.creditsGate !== null && row.creditsGate !== undefined) {
    parts.push(`${fieldLabel('creditsGate')} ${num(row.creditsGate, 3)} ${t('unit.credits')}`);
  }
  return parts.length ? parts.join(' \u00b7 ') : t('field.creditsTitle');
}

function unpricedTitle(row) {
  return row.isPriced ? '' : ` title="${esc(t('value.notPriced'))}"`;
}

function rubCell(row, value) {
  const shown = row.isPriced ? moneyCell(value) : DASH;
  return `<td class="${cellClass('num', row.isPriced ? '' : 'dim')}"${unpricedTitle(row)}>${shown}</td>`;
}

/* A dispatched task cannot have consumed zero input or output tokens: a stored
   zero there is the producer's "not collected", so it is shown as unknown. A
   zero cache read is real, and stays a zero. */
function tokenCell(row, key) {
  const value = row[key];
  const missing = value === null || value === undefined || (value === 0 && key !== 'cacheRead');
  return `<td class="${cellClass('num', missing ? 'dim' : '')}"${missing ? ` title="${esc(t('field.tokensMissing'))}"` : ''}>${missing ? DASH : compactNum(value)}</td>`;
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
  /* Rubles first: this is the bill. Kiro credits are a different unit and get
     their own column, never a ruble sign. */
  { key: 'costRub', label: 'col.cost', type: 'num', compact: true,
    cell: (row) => {
      const costRub = row.costRub || 0;
      const creditsRub = (row.creditsEstimate && row.creditsEstimate.rub) || 0;
      const total = costRub + creditsRub;
      const hasEstimate = row.creditsEstimate && row.creditsEstimate.rub !== null;
      const hasReason = row.creditsEstimate && row.creditsEstimate.reason;
      
      let displayed = DASH;
      let cls = 'num dim';
      
      if (row.isPriced && hasEstimate) {
        // Both known: show combined with ≈
        displayed = `≈ ${moneyCell(total)}`;
        cls = 'num';
      } else if (row.isPriced && !hasEstimate) {
        // Only measured known
        displayed = moneyCell(costRub);
        cls = 'num';
      } else if (!row.isPriced && hasEstimate) {
        // Only estimate known
        displayed = `≈ ${moneyCell(creditsRub)}`;
        cls = 'num estimate';
      }
      
      return `<td class="${cellClass(cls)} price-cell" data-key="${esc(row.key)}" tabindex="0">${displayed}</td>`;
    } },
  { key: 'costWorkRub', label: 'col.costWork', type: 'num',
    cell: (row) => rubCell(row, row.costWorkRub) },
  { key: 'costGateRub', label: 'col.costGate', type: 'num',
    cell: (row) => rubCell(row, row.costGateRub) },
  { key: 'credits', label: 'col.credits', type: 'num',
    cell: (row) => `<td class="${cellClass('num', row.credits === null ? 'dim' : '')}" title="${esc(creditsTitle(row))}">${row.credits === null ? DASH : num(row.credits, 2)}</td>` },
  { key: 'tokensIn', label: 'col.tokensIn', type: 'num',
    cell: (row) => tokenCell(row, 'tokensIn') },
  { key: 'tokensOut', label: 'col.tokensOut', type: 'num',
    cell: (row) => tokenCell(row, 'tokensOut') },
  { key: 'cacheRead', label: 'col.cache', type: 'num',
    cell: (row) => tokenCell(row, 'cacheRead') },
  { key: 'workMinutesMax', label: 'col.workMax', type: 'num', compact: false, title: 'col.workMaxTitle',
    cell: (row) => {
      const value = row.workMinutesMax;
      if (value === null || value === undefined) return `<td class="num dim">${DASH}</td>`;
      const hours = value >= 60 ? ` (${num(value / 60, 1)} ${t('unit.hour')})` : '';
      return `<td class="${cellClass('num', value > 30 ? 'viol' : '')}">${num(value, 1)} ${t('unit.min')}${hours}</td>`;
    } },
  { key: 'minutesToFirstGate', label: 'col.toGate', type: 'num', compact: false,
    cell: (row) => {
      const value = row.minutesToFirstGate;
      if (value === null || value === undefined) return `<td class="num dim">${DASH}</td>`;
      const hours = value >= 60 ? ` (${num(value / 60, 1)} ${t('unit.hour')})` : '';
      return `<td class="${cellClass('num', value > 90 ? 'viol' : '')}" title="Время от создания задачи до первого гейта">${num(value, 1)} ${t('unit.min')}${hours}</td>`;
    } },
  { key: 'fixRounds', label: 'col.fixRounds', type: 'num', compact: false,
    cell: (row) => `<td class="num">${int(row.fixRounds)}</td>` },
  { key: 'minutesTotal', label: 'col.total', type: 'num', title: 'col.totalTitle',
    cell: (row) => {
      const value = row.minutesTotal;
      if (value === null || value === undefined) return `<td class="num dim">${DASH}</td>`;
      const hours = value >= 60 ? ` (${num(value / 60, 1)} ${t('unit.hour')})` : '';
      return `<td class="num">${num(value, 1)} ${t('unit.min')}${hours}</td>`;
    } },
  { key: 'finalVerdict', label: 'col.verdict', type: 'text', compact: false,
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
    if (f.spec && row.specName !== f.spec) return false;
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
  const specValues = uniqueValues('specName');
  /* A select with no values is a dead control; the ledger simply has no such field filled. */
  $('task-filters').innerHTML = [
    `<div class="field grow"><label for="f-q">${esc(t('filter.search'))}</label><input id="f-q" data-filter="q" type="search" placeholder="${esc(t('filter.searchHint'))}" value="${esc(state.filters.q)}"></div>`,
    repoValues.length > 1 ? selectField('repo', t('filter.repo'), repoValues) : '',
    specValues.length ? selectField('spec', t('filter.spec'), specValues) : '',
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
    // A column may explain what it measures; the sort hint then follows it.
    // What the column measures, when it needs saying; otherwise the sort hint alone.
    const tip = column.title ? t(column.title) : t('tasks.sortBy', { label });
    return `<th class="sortable ${column.type === 'num' ? 'num' : ''}" data-sort="${column.key}" data-type="${column.type}"
      title="${esc(tip)}">${esc(label)}${arrow}</th>`;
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
  ['group.cost', ['costRub', 'costWorkRub', 'costGateRoutineRub', 'costGateDeepRub', 'costCoverage', 'costUnfiltered', 'costForeign']],
  ['group.tokens', ['tokensIn', 'tokensOut', 'cacheRead']],
  ['group.credits', ['credits', 'creditsWork', 'creditsGate', 'creditCap', 'overCap']],
  ['group.runtime', ['runtime', 'model', 'agent', 'effort', 'createdAt']],
];

const MINUTE_KEYS = new Set(['minutesToFirstGate', 'minutesTotal', 'workMinutesSum', 'workMinutesMax']);
const RUB_KEYS = new Set(['costRub', 'costWorkRub', 'costGateRoutineRub', 'costGateDeepRub']);
const CREDIT_KEYS = new Set(['credits', 'creditsWork', 'creditsGate', 'creditCap']);
const TOKEN_KEYS = new Set(['tokensIn', 'tokensOut', 'cacheRead']);

function fieldViolation(key, row) {
  if (key === 'workMinutesMax') return (row.workMinutesMax || 0) > 30;
  if (key === 'continuations') return (row.continuations || 0) > 0;
  if (key === 'minutesToFirstGate') return (row.minutesToFirstGate || 0) > 90;
  if (key === 'costRub') return row.costReported !== null && !row.isPriced;
  return false;
}

function coverageText(row) {
  const priced = row.costPriced;
  const unpriced = row.costUnpriced;
  if (priced === null && unpriced === null) {
    return { html: DASH, missing: true, title: t('value.notPriced') };
  }
  const known = (priced || 0) + (unpriced || 0);
  const html = t('field.costCoverageValue', { priced: int(priced || 0), total: int(known) });
  return { html, title: t('value.notPriced') };
}

function fieldValue(key, row) {
  if (key === 'costCoverage') return coverageText(row);
  const value = row[key];
  if (value === null || value === undefined || value === '') {
    const missingTitle = RUB_KEYS.has(key) || TOKEN_KEYS.has(key) ? t('value.notPriced') : t('field.missing');
    return { html: DASH, missing: true, title: missingTitle };
  }
  if (typeof value === 'boolean') return { html: value ? t('bool.yes') : t('bool.no') };
  if (MINUTE_KEYS.has(key)) return { html: `${num(value, 1)} ${t('unit.min')}` };
  if (RUB_KEYS.has(key)) return { html: moneyExact(value), title: t('field.creditsTitle') };
  /* Kiro credits are not rubles and never borrow the ruble sign. */
  if (CREDIT_KEYS.has(key)) return { html: `${num(value, 3)} ${t('unit.credits')}` };
  if (TOKEN_KEYS.has(key)) {
    if (value === 0 && key !== 'cacheRead') {
      return { html: DASH, missing: true, title: t('field.tokensMissing') };
    }
    return { html: exactNum(value) };
  }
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
    ...kinds.map((kind) => chip('red', kindLabel(kind), kind)),
    row.tzUnknown ? chip('yellow', t('panel.tzUnknown')) : '',
    row.overCap ? chip('red', t('panel.overCap')) : '',
    /* Rubles were counted but the model was unknown, so the work/gate split is
       a best effort and the task says so instead of looking exact. */
    (row.costUnfiltered || 0) > 0
      ? chip('yellow', t('panel.unfilteredChip', { n: row.costUnfiltered }), t('panel.unfilteredTitle'))
      : '',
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
    ? `<p class="revert-note">${esc(t('panel.breaks', { kinds: kinds.map(kindLabel).join(', ') }))}</p>`
    : `<p class="caption">${esc(t('panel.noViolation'))}</p>`;

  const overheadNote = row.isPriced
    ? `<p class="caption dim">${esc(t('money.overheadExcluded'))}</p>`
    : '';

  panel.innerHTML = `
    <div class="panel-head">
      <h2>${esc(row.task)} <span class="mono dim">${esc(row.repo)}</span></h2>
      <button type="button" class="btn" id="panel-close">${esc(t('panel.close'))}</button>
    </div>
    <div class="chips">${chips}</div>
    ${violationNote}
    ${overheadNote}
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

function evalCommand(flags) {
  const suffix = flags ? ` ${flags}` : ' -Live -Record';
  return `powershell -File E:\\my-projects\\harness-lab\\run_eval.ps1${suffix}`;
}

/* One button, one test. The server owns the cycle: dispatch, wait for the
   worker, judge, record. Modes, commands and Orca spaces live in "Advanced" so
   the panel stays a picker and a button. */
function evalArgv(mode, task) {
  const base = 'powershell -File E:\\my-projects\\harness-lab\\run_eval.ps1';
  if (mode === 'control') return `${base} -Control`;
  if (mode === 'compare') return `${base} -Compare`;
  return `${base} -CheckResult -Task ${task || '<task>'} -Record`;
}

function renderEvalsRun(runs) {
  const host = $('evals-run');
  if (!host) return;
  const tasks = state.data.evalTasks || [];
  const canRun = state.data.allowRun === true && tasks.length > 0;
  const options = tasks.map((id) => `<option value="${esc(id)}">${esc(id)}</option>`).join('');

  host.innerHTML = `<div class="run-simple">
      <select class="run-task" aria-label="${esc(t('evals.pickTest'))}">${options}</select>
      ${canRun
        ? `<button type="button" class="btn run-main" id="evals-run-main">${esc(t('evals.runOne'))}</button>`
        : ''}
    </div>
    <p class="caption">${esc(canRun ? t('evals.runOneHint') : t('evals.runOff'))}</p>`;

  const button = $('evals-run-main');
  const select = host.querySelector('.run-task');
  if (button && select) {
    button.addEventListener('click', () => onRunClick(button, select.value));
  }
  const meta = $('evals-run-meta');
  if (meta) meta.textContent = t('evals.runMeta', { runs });
  renderEvalSpaces();
  renderEvalAdvanced(tasks);
}

/* What a run leaves in Orca, inside the Advanced section: a task whose worktree
   still exists can be closed once its result is judged. */
function renderEvalSpaces() {
  const host = $('evals-spaces');
  if (!host) return;
  const spaces = state.data.orcaSpaces;
  if (!Array.isArray(spaces)) {
    host.innerHTML = `<p class="caption warn-line">${esc(t('evals.spacesStale'))}</p>`;
    return;
  }
  const open = spaces.filter((space) => space.status !== 'closed' || space.exists);
  if (!open.length) {
    host.innerHTML = `<p class="caption">${esc(t('evals.spacesEmpty'))}</p>`;
    return;
  }
  const canRun = state.data.allowRun === true;
  host.innerHTML = `<table class="spaces-table"><tbody>
    ${open.map((space) => `<tr class="${space.exists ? 'space-live' : ''}">
      <td class="mono strong">${esc(space.task || space.key)}</td>
      <td>${chip(space.status === 'closed' ? 'neutral' : 'blue', space.status || '?')}</td>
      <td class="mono dim" style="white-space:normal;max-width:380px">${esc(space.path || DASH)}${space.exists ? '' : ` <span class="dim">(${esc(t('evals.spaceGone'))})</span>`}</td>
      <td class="num">${canRun && space.status !== 'closed'
        ? `<button type="button" class="btn space-close" data-task="${esc(space.task)}">${esc(t('evals.spaceClose'))}</button>`
        : ''}</td>
    </tr>`).join('')}
    </tbody></table>`;
  host.querySelectorAll('.space-close').forEach((button) => {
    button.addEventListener('click', () => runEval('close', button.dataset.task, false, button));
  });
}

/* The old modes, kept as copyable commands for the terminal. */
function renderEvalAdvanced(tasks) {
  const host = $('evals-advanced');
  if (!host) return;
  const modes = [
    ['control', t('evals.advControl')],
    ['compare', t('evals.advCompare')],
    ['check', t('evals.advCheck')],
  ];
  host.innerHTML = modes.map(([mode, label]) => `<div class="run-row">
      <div class="run-label">${esc(label)}</div>
      <div class="run-actions">${codeBlock(evalArgv(mode, tasks[0]))}</div>
    </div>`).join('');
}

function onRunClick(button, task) {
  void runEval('run', task, true, button);
}

async function runEval(mode, task, record, button) {
  const result = $('evals-run-result');
  const label = button.textContent;
  button.disabled = true;
  button.textContent = t('evals.runRunning');
  if (result) {
    result.hidden = false;
    result.dataset.state = 'running';
    result.textContent = t('evals.runRunning');
  }
  const started = Date.now();
  try {
    const response = await fetch('/api/eval-run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode, task, record }),
    });
    const body = await response.json();
    if (!response.ok) throw new Error(body.error || `HTTP ${response.status}`);
    /* The run is a background job: the request only starts it, so a reload or a
       dropped connection cannot lose the result or kill the run. */
    const job = await pollEvalJob(body.jobId, started);
    if (result) {
      result.dataset.state = job.ok ? 'ok' : 'fail';
      const head = t('evals.runArgv', {
        argv: (job.argv || []).join(' '), sec: job.seconds || 0, code: job.code ?? '—',
      });
      const note = job.writes && job.ok ? `\n\n${t('evals.runWrote')}` : '';
      /* "worktree is gone" is the runner's way of saying the Orca record points at
         a directory that no longer exists: the run has nothing to judge. Say what
         to do instead of leaving the raw line as the answer. */
      const gone = /worktree is gone/i.test(job.output || '')
        ? `\n\n${t('evals.worktreeGone')}` : '';
      result.textContent = `${head}${note}${gone}\n\n${job.output || ''}`.trim();
    }
  } catch (error) {
    if (result) {
      result.dataset.state = 'fail';
      result.textContent = t('evals.runFailed', { msg: error.message });
    }
  } finally {
    button.disabled = false;
    button.textContent = label;
    if (state.data) {
      await loadData();
      noteSpaceOutcome(mode, task);
    }
  }
}

/* "Запустил — и ничего не появилось" is the question a Live run must answer by
   itself: name the Orca space of that task and its state after the run. */
function noteSpaceOutcome(mode, task) {
  const result = $('evals-run-result');
  if (!result || !task) return;
  const spaces = state.data.orcaSpaces;
  if (!Array.isArray(spaces)) {
    result.textContent += `\n\n${t('evals.spacesStale')}`;
    return;
  }
  const space = spaces.find((item) => item.task === task);
  if (mode === 'close') {
    result.textContent += `\n\n${space && space.status === 'closed'
      ? t('evals.spaceClosedNote', { task })
      : t('evals.spaceStillOpen', { task })}`;
    return;
  }
  if (mode !== 'live') return;
  result.textContent += `\n\n${space
    ? t('evals.spaceAfter', { key: space.key, status: space.status, path: space.path || DASH })
    : t('evals.spaceAfterNone', { task })}`;
}

async function pollEvalJob(jobId, started) {
  const result = $('evals-run-result');
  const stop = $('evals-run-stop');
  if (stop) {
    stop.hidden = false;
    stop.onclick = () => {
      stop.disabled = true;
      void fetch(`/api/eval-job/${jobId}/cancel`, { method: 'POST' });
    };
  }
  try {
    for (;;) {
      const response = await fetch(`/api/eval-job/${jobId}`, { cache: 'no-store' });
      const job = await response.json();
      /* Jobs live in memory: a server restart loses the id, and a page that keeps
         polling forever looks like a hang. Say so instead. */
      if (response.status === 404) throw new Error(t('evals.runLost'));
      if (!response.ok) throw new Error(job.error || `HTTP ${response.status}`);
      if (job.state === 'done') return job;
      if (result) {
        const seconds = Math.round((Date.now() - started) / 1000);
        result.textContent = `${t('evals.runRunning')} ${seconds} ${t('evals.runSeconds')}`;
      }
      await new Promise((resolve) => setTimeout(resolve, 1500));
    }
  } finally {
    if (stop) {
      stop.hidden = true;
      stop.disabled = false;
      stop.onclick = null;
    }
  }
}

function renderEvals() {
  if (!state.data) return;
  const evals = state.data.evals;
  const meta = $('evals-meta');
  const body = $('evals-body');
  const sources = state.data.sources || {};
  renderEvalsRun(evals.length ? new Set(evals.map((row) => row.run)).size : 0);

  if (!evals.length) {
    meta.textContent = t('evals.noRuns');
    body.innerHTML = `<div class="empty-state">
      <h3>${esc(t('evals.emptyTitle'))}</h3>
      <p>${esc(t('evals.emptyBody', { file: sources.evals || 'evals.jsonl' }))}</p>
      <p>${esc(t('evals.emptyStep'))}</p>
      ${codeBlock(evalCommand('-Live -Record'))}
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
  /* -Live only dispatches: it writes nothing to evals.jsonl, so a dispatched task
     has no column and used to vanish from this table. An open Orca space is the
     record of that dispatch, so it becomes a row. */
  const dispatched = new Map();
  (state.data.orcaSpaces || []).forEach((space) => {
    if (space.status !== 'closed' && space.task) dispatched.set(space.task, space);
  });
  const tasks = [...new Set([...evals.map((row) => row.task), ...dispatched.keys()])]
    .sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));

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
  }).join('') + (dispatched.size
    ? `<th class="run">${esc(t('evals.colDispatched'))}<span class="run-date">${esc(t('evals.colDispatchedSub'))}</span></th>`
    : '');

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
    const space = dispatched.get(task);
    /* A record whose worktree is gone cannot be judged: the runner would fail with
       "worktree is gone", so the table says it first instead of offering a button. */
    const dispatchCell = dispatched.size
      ? `<td class="dispatch-cell">${space
        ? (space.exists
          ? `<span class="chip chip-blue">${esc(t('evals.dispatched'))}</span>
             <button type="button" class="btn judge-btn" data-judge="${esc(task)}">${esc(t('evals.judge'))}</button>`
          : `<span class="chip chip-yellow">${esc(t('evals.dispatchLost'))}</span>`)
        : '<span class="dim">\u2014</span>'}</td>`
      : '';
    return `<tr><td class="task-name mono">${esc(task)}</td>${cellsHtml}${dispatchCell}</tr>`;
  }).join('');

  body.innerHTML = `<div class="table-wrap"><table class="matrix"><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>
    ${dispatched.size ? `<p class="caption">${esc(t('evals.dispatchHint'))}</p>` : ''}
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

  body.querySelectorAll('.judge-btn').forEach((button) => {
    button.addEventListener('click', () => runEval('check', button.dataset.judge, true, button));
  });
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

